"""Turn a tool's argument-validation failure into text a model can act on.

FastMCP answers a bad argument with pydantic's own report: "1 validation error
for call[get_regulatory_document]", an indented block with `[type=int_parsing,
input_value=..., input_type=str]` and a link to errors.pydantic.dev. A model has
to parse that to find which argument was wrong (audit 2026-12-08, finding 5).

This rewrites it to one line per argument, naming the argument and what it
needs, and says to call again. Anything that is not a pydantic argument report
passes through untouched, as does every successful call.

Registered OUTSIDE `ops_alerts.FailureAlerts`, so the alert still sees the raw
`ValidationError` and files it as the client's mistake, not a crash.
"""

from __future__ import annotations

from typing import Any

import mcp.types as mt
from fastmcp.exceptions import ToolError, ValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

_MAX_SHOWN = 60
_MAX_ERRORS = 5


def _where(loc: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in loc) or "arguments"


def _shown(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= _MAX_SHOWN else text[: _MAX_SHOWN - 3] + "..."


def describe(tool: str, errors: list[dict[str, Any]]) -> str:
    """One readable sentence per pydantic error, then what to do."""
    lines: list[str] = []
    for error in errors[:_MAX_ERRORS]:
        kind = error.get("type", "")
        where = _where(tuple(error.get("loc", ())))
        if kind in {"missing", "missing_argument", "missing_keyword_only_argument"}:
            lines.append(f"`{where}` is required.")
        elif kind in {"unexpected_keyword_argument", "extra_forbidden"}:
            lines.append(f"`{where}` is not a parameter of this tool.")
        else:
            message = str(error.get("msg", "is not valid")).rstrip(".")
            message = message[0].lower() + message[1:] if message else "is not valid"
            got = f" (got {_shown(error['input'])})" if "input" in error else ""
            lines.append(f"`{where}`: {message}{got}.")
    if len(errors) > _MAX_ERRORS:
        lines.append(f"...and {len(errors) - _MAX_ERRORS} more.")
    return (
        f"Invalid arguments for {tool}: "
        + " ".join(lines)
        + f" Fix the arguments and call {tool} again; its input schema lists each parameter."
    )


class ReadableArgumentErrors(Middleware):
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        try:
            return await call_next(context)
        except ValidationError as exc:
            cause = exc.__cause__
            errors = getattr(cause, "errors", None)
            if not callable(errors):
                raise
            try:
                found = errors(include_url=False)
            except Exception:  # noqa: BLE001 - keep the original error
                raise exc from None
            tool = str(getattr(context.message, "name", "this tool"))
            raise ToolError(describe(tool, found)) from None
