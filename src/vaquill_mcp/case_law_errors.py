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
        refused = _refused(text)
        if refused:
            # Name what the API refused, and only the hints for those arguments: a bad
            # case id once came back as "limit is 1 to 100; offset is 0 to 10000"
            # (audit 2026-12-08, finding 4).
            named = "; ".join(f"`{field}`: {msg}" for field, msg in refused)
            hints = [h for field, _ in refused if (h := _FIELD_HINTS.get(field))]
            return " ".join(
                [f"The request was refused: {named}. Nothing was charged.", *dict.fromkeys(hints)]
            )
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


_CASE_ID_HINT = (
    "A case id is USCASE_ and 20 hex characters, from search_us_cases; "
    "for a citation call resolve_citations."
)
_FIELD_HINTS = {
    "case_id": _CASE_ID_HINT,
    "caseId": _CASE_ID_HINT,
    "caseIds": _CASE_ID_HINT,
    "opinion_id": "An opinion id is USOP_ and 20 hex characters, from get_us_case.",
    "limit": "limit is 1 to 100.",
    "offset": "offset is 0 to 10000.",
    "direction": "direction takes cites or cited_by.",
}
_SKIP_LOC = {"path", "query", "body"}


def _refused(text: str) -> list[tuple[str, str]]:
    """(argument, reason) for each entry of the problem body's `errors`, if any.

    The upstream error text is "HTTP error 422: ... - {json}"; anything that does
    not parse is ignored and the caller falls back to the generic text.
    """
    start = text.find("{")
    if start == -1:
        return []
    try:
        body, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return []
    errors = body.get("errors") if isinstance(body, dict) else None
    out: list[tuple[str, str]] = []
    for error in errors if isinstance(errors, list) else []:
        if not isinstance(error, dict):
            continue
        loc = [str(x) for x in error.get("loc") or [] if x not in _SKIP_LOC]
        if loc:
            out.append((".".join(loc)[:60], str(error.get("msg", "not valid"))[:160]))
    return out[:5]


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
