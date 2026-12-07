"""Sentry (optional) and one structured log line per tool call.

SENTRY
======

`init_sentry` does nothing unless `SENTRY_DSN` is set, and nothing (with one warning) when
`sentry-sdk` is not installed, so the stdio package never needs it. When it runs:

- personal data off: `send_default_pii` is left unset, which is off in every sentry-sdk 2.x
  (2.77 deprecates the option and warns whenever it is passed, even as False); no request
  bodies, no local variables in frames;
- the logging integration keeps breadcrumbs but never turns a log record into an event: FastMCP
  logs every tool error with `logger.exception`, and an upstream 4xx is an answer, not a fault;
- `before_send` (`scrub_event`) runs the log redaction (`log_redaction.scrub_text`) over every
  string, replaces every exception message with `[message redacted]` (the message is where
  arguments live: an upstream 422 body echoes the query), and drops request headers, cookies,
  query strings, bodies and any MCP argument or result field. If scrubbing fails the event is
  dropped, never sent raw.

Settings (names only; values live in the deploy platform): `SENTRY_DSN`,
`SENTRY_TRACES_SAMPLE_RATE` (default 0.1), `SENTRY_ENVIRONMENT` (optional).

TOOL-CALL LOG
=============

`ToolCallLog` writes one JSON line per tool call on the `vaquill_mcp.tool_calls` logger: tool,
duration_ms, outcome (`ok`, `tool_error`, `exception`), the upstream HTTP status when there was
one, the calling client's family (from `client_identity`) and the server version. Never
arguments, never result text, never a token. An `exception` goes to Sentry; a `tool_error`
goes only when the upstream status is 5xx.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as ArgumentError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from pydantic import ValidationError

from vaquill_mcp import __version__
from vaquill_mcp.client_identity import calling_client
from vaquill_mcp.log_redaction import _MESSAGE_REDACTED, scrub_text

logger = logging.getLogger(__name__)
call_logger = logging.getLogger("vaquill_mcp.tool_calls")

_DEFAULT_TRACES_RATE = 0.1
_sentry_on = False

#: Fields that would carry a tool's arguments or its answer (Sentry's MCP integration names
#: them `mcp.request.argument.*` and `mcp.tool.result.*`).
_DROP_FIELD = re.compile(
    r"^(mcp\.request\.argument|mcp\.tool\.result|arguments$|data$)"
)
_REQUEST_KEEP = ("method", "url")
_TOOL_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_STATUS = re.compile(r"^(?:HTTP error )?([1-5]\d\d)\b")


def _traces_rate(raw: str | None) -> float:
    try:
        rate = float(raw) if raw not in (None, "") else _DEFAULT_TRACES_RATE
    except ValueError:
        return _DEFAULT_TRACES_RATE
    return min(1.0, max(0.0, rate))


def init_sentry(component: str) -> bool:
    """Start Sentry when `SENTRY_DSN` is set. True when it is now on."""
    global _sentry_on
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.logging import LoggingIntegration
    except ImportError:
        logger.warning(
            "SENTRY_DSN is set but sentry-sdk is not installed; Sentry is off"
        )
        return False
    disabled: list[Any] = []
    try:  # Records tool arguments as span data; never wanted here.
        from sentry_sdk.integrations.mcp import MCPIntegration

        disabled.append(MCPIntegration())
    except ImportError:
        pass
    sentry_sdk.init(
        dsn=dsn,
        release=f"vaquill-mcp@{__version__}",
        environment=os.environ.get("SENTRY_ENVIRONMENT") or None,
        traces_sample_rate=_traces_rate(os.environ.get("SENTRY_TRACES_SAMPLE_RATE")),
        max_request_body_size="never",
        include_local_variables=False,
        integrations=[LoggingIntegration(level=logging.INFO, event_level=None)],
        disabled_integrations=disabled,
        before_send=scrub_event,
        before_send_transaction=scrub_event,
        before_breadcrumb=scrub_breadcrumb,
    )
    sentry_sdk.set_tag("component", component)
    _sentry_on = True
    return True


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if not _DROP_FIELD.match(str(k))}
    return value


def scrub_event(event: dict[str, Any], hint: Any = None) -> dict[str, Any] | None:
    """A Sentry event with no key, token, query text or argument left in it (or None)."""
    try:
        event = dict(event)
        request = event.get("request")
        if isinstance(request, dict):
            event["request"] = {k: request[k] for k in _REQUEST_KEEP if k in request}
        event.pop("extra", None)
        for exc in (event.get("exception") or {}).get("values") or []:
            if isinstance(exc, dict):
                if exc.get("value"):
                    exc["value"] = _MESSAGE_REDACTED
                for frame in (exc.get("stacktrace") or {}).get("frames") or []:
                    if isinstance(frame, dict):
                        frame.pop("vars", None)
        crumbs = event.get("breadcrumbs")
        if isinstance(crumbs, dict) and isinstance(crumbs.get("values"), list):
            crumbs["values"] = [c for c in map(scrub_breadcrumb, crumbs["values"]) if c]
        return _scrub(event)
    except Exception:
        return None


def scrub_breadcrumb(crumb: dict[str, Any], hint: Any = None) -> dict[str, Any] | None:
    try:
        return _scrub(dict(crumb))
    except Exception:
        return None


def upstream_status(exc: BaseException) -> int | None:
    """The upstream HTTP status a tool error came from, when it says."""
    current: BaseException | None = exc
    while current is not None:
        response = getattr(current, "response", None)
        code = getattr(response, "status_code", None)
        if isinstance(code, int):
            return code
        current = current.__cause__
    match = _STATUS.match(str(exc))
    return int(match.group(1)) if match else None


def _is_timeout(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    return isinstance(exc, TimeoutError) or "timeout" in name


def classify(exc: BaseException) -> tuple[str, int | None]:
    """(outcome, upstream status) for a failed call.

    FastMCP re-raises a tool's own `ToolError` unchanged and wraps anything else as
    `ToolError(...) from exc`: an upstream HTTP error (its cause carries the response), a
    timeout, or a crash. Only the crash is an `exception`.
    """
    status = upstream_status(exc)
    if status is not None:
        return "tool_error", status
    if (
        isinstance(exc, (ArgumentError, ValidationError))
        or type(exc).__name__ == "MissingApiKey"
    ):
        return "tool_error", None
    if not isinstance(exc, ToolError):
        return "exception", None
    cause = exc.__cause__
    if cause is None or isinstance(cause, (ToolError, ArgumentError, ValidationError)):
        return "tool_error", None
    return ("tool_error", None) if _is_timeout(cause) else ("exception", None)


def client_family() -> str | None:
    """The calling client's name without its version (`claude-ai`, `chatgpt`...)."""
    client = calling_client()
    return client.split("/", 1)[0] if client else None


def _capture(exc: BaseException, tool: str, status: int | None) -> None:
    if not _sentry_on:
        return
    try:
        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag("tool", tool)
            if status is not None:
                scope.set_tag("upstream_status", str(status))
                scope.fingerprint = ["tool-upstream", tool, str(status)]
            sentry_sdk.capture_exception(exc)
    except Exception:  # Telemetry never fails a call.
        logger.debug("Sentry capture failed", exc_info=False)


class ToolCallLog(Middleware):
    """One structured log line per tool call; exceptions and upstream 5xx to Sentry.

    Registered LAST, so it is the innermost middleware and sees an upstream error as the tool
    raised it, before `CaseLawErrorGuidance` rewrites the text.
    """

    def __init__(self, server_name: str) -> None:
        self._server = server_name

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        raw = getattr(context.message, "name", "")
        tool = raw if isinstance(raw, str) and _TOOL_NAME.match(raw) else "unknown"
        started = time.perf_counter()
        outcome, status = "ok", None
        try:
            return await call_next(context)
        except Exception as exc:
            outcome, status = classify(exc)
            if outcome == "exception":
                # The crash itself, not FastMCP's ToolError wrapper: Sentry groups by it.
                _capture(exc.__cause__ or exc, tool, None)
            elif status is not None and status >= 500:
                _capture(exc, tool, status)
            raise
        finally:
            try:
                call_logger.info(
                    json.dumps(
                        {
                            "event": "tool_call",
                            "tool": tool,
                            "duration_ms": round(
                                (time.perf_counter() - started) * 1000, 1
                            ),
                            "outcome": outcome,
                            "upstream_status": status,
                            "client": client_family(),
                            "server": self._server,
                            "server_version": __version__,
                        },
                        separators=(",", ":"),
                    )
                )
            except Exception:
                pass
