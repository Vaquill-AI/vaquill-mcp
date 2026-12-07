"""Short, actionable error text for the case-law citation tools.

The generic upstream error is a status line plus up to 1000 characters of problem
JSON (request id, type URL). For the citation family the useful facts are few: a
503 or 504 on a heavily cited case means the database could not finish in time,
so repeating the same call at once only repeats the work, and the cure is to ask
for less. Nothing is charged on these failures. The text never carries a stack,
HTML or the upstream body.
"""

from __future__ import annotations

import json
import re
from typing import Any

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

CITATION_TOOLS = frozenset(
    {
        "get_case_citations",
        "get_opinion_citations",
        "get_case_parentheticals",
        "get_case_treatment",
        "get_case_statutes",
        "batch_case_status",
    }
)

_STATUS = re.compile(r"HTTP error (\d{3})")
_DETAIL = re.compile(r'"detail"\s*:\s*"((?:[^"\\]|\\.)*)"')

_BUSY = (
    "The case-law database could not answer this in time. Nothing was charged. "
    "A heavily cited case (a landmark decision with tens of thousands of citing "
    "cases) is the usual cause, and repeating the same call at once will fail the "
    "same way. Instead: use direction=cites (the cases this decision cites), or "
    "ask for a smaller limit, or try the cited-by list again in a few minutes."
)
_BUSY_SHORT = (
    "The case-law database is busy. Nothing was charged. Wait a minute, then retry "
    "once; if it fails again, ask for a smaller limit or use direction=cites."
)


def friendly_message(tool: str, text: str) -> str | None:
    """The replacement text for a failed citation-family call, or None to keep it."""
    if tool not in CITATION_TOOLS:
        return None
    match = _STATUS.search(text)
    if not match:
        return None
    status = int(match.group(1))
    if status in (503, 504):
        return (
            _BUSY
            if tool in {"get_case_citations", "get_opinion_citations"}
            else _BUSY_SHORT
        )
    if status == 429:
        return (
            "Rate limit reached. Nothing was charged. Wait a few seconds, then retry."
        )
    if status == 404:
        return "No case with that id. Nothing was charged. Find the id with search_us_cases or resolve_citations."
    if status in (400, 422):
        detail = _DETAIL.search(text)
        reason = detail.group(1)[:200] if detail else "a parameter was refused"
        return (
            f"The request was refused: {reason} Nothing was charged. "
            + (
                "direction takes cites or cited_by; limit is 1 to 100; offset is 0 to 10000."
                if tool in {"get_case_citations", "get_opinion_citations"}
                else "limit is 1 to 100; offset is 0 to 10000. Case ids come from search_us_cases."
            )
        )
    return None


class CaseLawErrorGuidance(Middleware):
    """Rewrites a failed citation-family call into `friendly_message`, same type."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        try:
            return await call_next(context)
        except Exception as exc:
            tool = str(getattr(context.message, "name", ""))
            text = str(exc)
            cause = exc.__cause__
            if cause is not None:
                text = f"{text} {cause}"
            message = friendly_message(tool, text)
            if message is None:
                raise
            raise ToolError(message) from None


_STALE_LINE = (
    "Note: this answer is a saved earlier result{when}, so it may be slightly "
    "behind the live data. It was not charged. Tell the user if freshness matters."
)


def _stale_when(payload: Any) -> str | None:
    """ "" when the payload is flagged stale with no time, " (computed <t>)" with one."""
    if not isinstance(payload, dict) or payload.get("stale") is not True:
        return None
    computed = payload.get("computedAt")
    if (
        isinstance(computed, str)
        and computed
        and len(computed) <= 40
        and "\n" not in computed
    ):
        return f" (computed {computed})"
    return ""


class StaleNotice(Middleware):
    """One short line after a result the backend flags `stale: true`.

    Read defensively: the field names may change, and a result that is not a JSON
    object, or has no such flag, passes through untouched.
    """

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        result = await call_next(context)
        try:
            payload = getattr(result, "structured_content", None)
            when = _stale_when(payload)
            if when is None:
                for block in getattr(result, "content", None) or []:
                    text = getattr(block, "text", None)
                    if isinstance(text, str) and '"stale"' in text:
                        when = _stale_when(json.loads(text))
                        if when is not None:
                            break
            if when is not None:
                result.content.append(
                    mt.TextContent(type="text", text=_STALE_LINE.format(when=when))
                )
        except Exception:
            return result
        return result
