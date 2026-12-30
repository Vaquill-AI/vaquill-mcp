"""Slack alerts for MCP failures the backend never sees.

The backend logs every request that reaches it (`api_request_logs`), and a
database trigger posts each MCP error from there to Slack (backend migration
20261202130000_mcp_telemetry_slack_alerts.sql). Three kinds of failure never
reach that log, so this server reports them itself:

* the backend could not be reached at all, or did not answer in time;
* a 5xx answered by the edge rather than the backend (Traefik, or uvicorn
  shedding load), recognised by the missing `X-Request-ID` the backend's
  middleware puts on every answer it sends (why a 504 counts too, see
  `report_edge_status`);
* a tool that crashed inside this server, a call that arrived with no key, or a
  call whose arguments failed the tool's schema (FastMCP answers it before any
  request is built, so the backend never logs it).

Posting goes straight to Slack, not through the backend, because the backend
being down is one of the things to report.

The webhook is `VAQUILL_MCP_ALERT_WEBHOOK_URL`. Unset means off, which is the
state in every test and every local run. A test run is refused even when the
variable is set, because a developer's shell can carry the production webhook.

Each line names the failure, the backend path or the tool, the calling client
and the exception type. Never query text, arguments, a key or an exception
message: those can carry what the user typed.

Anyone can send this server calls that fail, so the channel is protected from a
flood: one line per key per window, `MAX_LINES_PER_KIND` lines of a kind per
window, and every alert held back is counted and the count posted.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from typing import Any

import httpx2
import mcp.types as mt
from fastmcp.exceptions import NotFoundError, ToolError, ValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

from vaquill_mcp.client_identity import calling_client
from vaquill_mcp.retired_tools import moved_message

logger = logging.getLogger(__name__)

WEBHOOK_ENV = "VAQUILL_MCP_ALERT_WEBHOOK_URL"

#: sha256 hex digests (comma-separated) of keys whose CLIENT mistakes are logged, not
#: posted: our own probe calls tools wrongly on purpose (10 alerts on 2026-12-08, audit
#: finding 14). A hash, so the key itself never sits in the deployment's settings.
#: Crashes, transport and edge failures are posted for every caller.
MUTED_KEYS_ENV = "VAQUILL_MCP_ALERT_MUTED_KEY_SHA256"

#: The alert kinds a muted caller does not post. All three are the caller's own doing.
_MUTABLE_KINDS = frozenset({"bad_arguments", "stale_tool_name", "missing_key"})

#: One line per key per window; the next line after it says how many were held.
WINDOW_S = 600.0
#: Lines of one kind per window, over all its keys. A key can carry an id (a backend
#: path), so throttling per key alone lets a flood post a line each. The cap is per
#: kind so that a flood of one kind cannot silence the others.
MAX_LINES_PER_KIND = 5
_POST_TIMEOUT_S = 5.0
_MAX_FIELD = 80

# "kind|key" -> when its line was sent; dropped once the window has passed.
_last_sent: dict[str, float] = {}
# "kind|key" -> repeats of a line still in its window; "kind|" -> every other one.
_held: dict[str, int] = {}
# kind -> the timer that posts the held count if no later line has carried it.
_summaries: dict[str, asyncio.TimerHandle] = {}
_pending: set[asyncio.Task[None]] = set()


def _webhook() -> str:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return ""
    return os.environ.get(WEBHOOK_ENV, "").strip()


def _muted_digests() -> set[str]:
    raw = os.environ.get(MUTED_KEYS_ENV, "")
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def caller_is_muted() -> bool:
    """True when this request's key (Bearer header or `/s/{key}`) is on the muted list.

    An OAuth caller presents a token, not a key, so it is never muted. Never raises.
    """
    digests = _muted_digests()
    if not digests:
        return False
    try:
        from fastmcp.server.dependencies import get_http_request

        request = get_http_request()
        header = request.headers.get("authorization", "")
        key = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
        key = key or request.path_params.get("api_key", "")
    except Exception:  # noqa: BLE001 - no HTTP request (stdio, tests): nothing to mute
        return False
    if not key:
        return False
    return hashlib.sha256(key.encode()).hexdigest() in digests


def _inert(value: object, limit: int = _MAX_FIELD) -> str:
    """Printable, short, and no Slack markup (`<!channel>`, `<url|text>`)."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(value))[:limit]
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _forget_expired(now: float) -> None:
    """Drop lines older than the window, keeping their held counts under the kind.

    This is what bounds both dicts: at most `MAX_LINES_PER_KIND` keys of a kind.
    """
    for slot, sent in list(_last_sent.items()):
        if now - sent < WINDOW_S:
            continue
        del _last_sent[slot]
        if count := _held.pop(slot, 0):
            rest = f"{slot.partition('|')[0]}|"
            _held[rest] = _held.get(rest, 0) + count


def _take(kind: str, key: str, now: float) -> tuple[bool, int]:
    """(send, held since the last line) for `key` of `kind`, and record the attempt."""
    _forget_expired(now)
    slot, rest = f"{kind}|{key}", f"{kind}|"
    repeat = slot in _last_sent
    if repeat or sum(s.startswith(rest) for s in _last_sent) >= MAX_LINES_PER_KIND:
        bucket = slot if repeat else rest
        _held[bucket] = _held.get(bucket, 0) + 1
        return False, 0
    _last_sent[slot] = now
    return True, _held.pop(rest, 0)


async def _post(webhook: str, text: str) -> None:
    try:
        async with httpx2.AsyncClient(timeout=_POST_TIMEOUT_S) as client:
            response = await client.post(webhook, json={"text": text})
        if response.status_code >= 300:
            logger.warning("MCP alert refused by Slack (HTTP %d)", response.status_code)
    except Exception as exc:
        # Type only: the message can embed the webhook URL, which is a secret.
        logger.warning("MCP alert not sent (%s)", type(exc).__name__)


def _queue(webhook: str, text: str) -> None:
    task = asyncio.get_running_loop().create_task(_post(webhook, text))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


def _post_held_count(webhook: str, kind: str) -> None:
    """Window over: post what was held, so a flood that stops is still counted."""
    _summaries.pop(kind, None)
    slots = [s for s in _held if s.startswith(f"{kind}|")]
    if count := sum(_held.pop(s) for s in slots):
        _queue(webhook, f"[MCP] {count} more `{kind}` alerts were held back")


def report(kind: str, key: str, summary: str) -> bool:
    """Queue one Slack line, throttled per key and per kind. Never raises, never blocks.

    Returns whether a line was queued, for tests and logs.
    """
    try:
        webhook = _webhook()
        if not webhook:
            return False
        send, held = _take(kind, key, time.monotonic())
        if not send:
            if kind not in _summaries:
                loop = asyncio.get_running_loop()
                _summaries[kind] = loop.call_later(WINDOW_S, _post_held_count, webhook, kind)
            return False
        client = calling_client()
        text = f"[MCP] {summary}"
        if client:
            text += f"\nClient: {_inert(client, 60)}"
        if held:
            text += f"\n({held} more like this were held back since the last line)"
        _queue(webhook, text)
        return True
    except Exception as exc:
        logger.warning("MCP alert skipped (%s)", type(exc).__name__)
        return False


def report_transport_failure(request: httpx2.Request, exc: BaseException) -> None:
    """The backend was not reached, or did not answer in time."""
    path = _inert(request.url.path)
    name = type(exc).__name__
    report(
        "backend_unreachable",
        f"{name}|{path}",
        f":rotating_light: *MCP could not reach the backend* ({name}) on {request.method} {path}",
    )


def report_edge_status(request: httpx2.Request, response: httpx2.Response) -> None:
    """A final 5xx with no X-Request-ID: the backend never answered, so it is in no log.

    Traefik or uvicorn answered instead (shedding load, or no healthy backend).

    A 504 needs one more fact to mean the same. Cloudflare, which fronts the API,
    replaces any origin 504 with its own page, dropping the app's JSON body and its
    X-Request-ID. Measured 2026-12-03 18:51Z: GET /api/v1/us/opinions/{id}/citations
    hit the case-law statement cap, the backend logged its own 504 and alerted, and
    this line arrived with no request id saying "not the app". The backend therefore
    answers its own timeouts (database caps, upstream calls) as 503 `upstream_timeout`
    on every route this server calls, which Cloudflare passes through intact. With
    that backend deployed, a 504 with no request id is Traefik timing out. Deploy the
    backend change BEFORE this line ships, or an app 504 is again labelled the edge.
    """
    if response.status_code < 500 or response.headers.get("x-request-id"):
        return
    path = _inert(request.url.path)
    if response.status_code == 504:
        report(
            "edge_5xx",
            f"504|{path}",
            f":rotating_light: *MCP got HTTP 504 from the edge* (an edge timeout; the app"
            f" answers its own timeouts as 503) on {request.method} {path}",
        )
        return
    report(
        "edge_5xx",
        f"{response.status_code}|{path}",
        f":rotating_light: *MCP got HTTP {response.status_code} from the edge*"
        f" (Traefik or uvicorn, not the app) on {request.method} {path}",
    )


class FailureAlerts(Middleware):
    """Posts a tool call that failed inside this server, then re-raises it.

    A `ToolError` is an answer, not a crash: the backend's own error messages
    arrive that way and the database trigger already reports those. The one
    exception is a call with no key, which the backend never sees.

    FastMCP's `ValidationError` is not a crash either. It is raised only for the
    CALLER's arguments (missing, unknown or mistyped; FastMCP's own comment in
    `function_tool` calls it "a client error rather than a server bug"), and the
    client receives the reason. Measured 2026-12-02: a probe calling
    `get_section_changes` and `get_section_neighbors` with no `act_id` posted
    "MCP tool crashed ... (ValidationError)" twice. It is still reported, as a
    warning, because the backend never sees such a call either.

    FastMCP's `NotFoundError` for an unknown tool name is not a crash either: it
    is a client calling from a tool list it cached before a rename (2026-12-08,
    `resolve_statute_citation` after the 0.8.0 redesign). A retired name is
    answered with a `ToolError` naming its replacement (see retired_tools.py),
    the MCP stand-in for a redirect; any unknown name is reported as a warning.
    """

    def __init__(self, catalogue: str = "US") -> None:
        # Which retired-name map answers a stale call: "US", "IN" or "REG".
        self.catalogue = catalogue

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        try:
            return await call_next(context)
        except NotFoundError as exc:
            raw_name = str(getattr(context.message, "name", ""))
            tool = _inert(raw_name or "unknown tool")
            moved = moved_message(raw_name, self.catalogue)
            _report_unless_muted(
                "stale_tool_name",
                # A made-up name is the caller's text: they all share one key.
                tool if moved else "unknown",
                f":warning: *MCP call to {'a retired' if moved else 'an unknown'} tool*"
                f" `{tool}` (the client's tool list is out of date; not a server fault)",
            )
            if moved:
                raise ToolError(moved) from exc
            raise
        except Exception as exc:
            tool = _inert(getattr(context.message, "name", "unknown tool"))
            if type(exc).__name__ == "MissingApiKey":
                _report_unless_muted(
                    "missing_key",
                    tool,
                    f":warning: *MCP call with no API key* on `{tool}`"
                    " (the client sent neither a sign-in nor a key)",
                )
            elif isinstance(exc, ValidationError):
                _report_unless_muted(
                    "bad_arguments",
                    tool,
                    f":warning: *MCP call with invalid arguments* on `{tool}`"
                    " (the client's mistake, answered with the reason; not a server fault)",
                )
            elif not isinstance(exc, ToolError):
                name = type(exc).__name__
                report(
                    "tool_crash",
                    f"{name}|{tool}",
                    f":rotating_light: *MCP tool crashed* `{tool}` ({name})",
                )
            raise


def _report_unless_muted(kind: str, key: str, summary: str) -> None:
    """`report`, except a muted caller's own mistake is logged instead (MUTED_KEYS_ENV)."""
    if kind in _MUTABLE_KINDS and caller_is_muted():
        logger.info("MCP alert muted for this caller (%s on %s)", kind, key)
        return
    report(kind, key, summary)
