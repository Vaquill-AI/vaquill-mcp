"""An opt-in `response_format: "concise"` for the US list and search tools.

The US tools return the Data API's JSON as is (audit 2026-12-08, finding 16). A
statutes search page of five results measured 12,956 characters, of which about
40 percent was empty fields (3,264), a `snippet` that repeats `excerpt` word for
word, and four link fields per record. A model reading several pages spends its
context on that.

`concise` removes exactly that and nothing a later call needs:

* `None` and `""` anywhere; `[]` and `{}` below the top level (a top-level key
  such as `results` always stays, so an empty page still reads as empty);
* a string of 20 characters or more that repeats a value already kept in the
  same record (`snippet` after `excerpt`);
* link fields named `*Url` other than `sourceUrl` (the official source stays).

Ids (`id`, `*Id`, `*Ids`), numbers and booleans are never touched, so every
call-next argument survives.

The default stays `detailed`, byte for byte the answer every listed client (Claude,
ChatGPT, Gemini, Harvey) was tested on: the parameter is additive and optional.
It is removed from the arguments before the tool runs, so the backend never sees it
and its unknown-field guard never refuses it.

US host only, and only for the tools in `CONCISE_TOOLS`. Registered just outside
`CitationReadyResults` (it rebuilds the result from structured content, like that
layer) and inside `StaleNotice`, so a stale-catalogue line appended there survives.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import Tool, ToolResult

PARAM = "response_format"
MODES = ("detailed", "concise")

#: Tools whose answers are pages of records. Text readers (section, opinion and
#: session-law bodies) are left out: there is nothing to trim but the text.
CONCISE_TOOLS: frozenset[str] = frozenset(
    {
        "search_us_statutes",
        "search_us_cases",
        "search_session_laws",
        "list_session_laws",
        "search_state_registers",
        "search_us_bills",
        "search_local_law",
        "search_legislative_history",
        "get_section_dossier",
        "get_section_changes",
        "get_section_cross_state",
        "get_case_statutes",
        "get_case_parentheticals",
        "list_us_courts",
    }
)

PARAM_SCHEMA: dict[str, Any] = {
    "type": "string",
    "enum": list(MODES),
    "default": "detailed",
    "description": "concise drops empty fields, repeated text and extra links; ids stay.",
}

_MIN_REPEAT = 20
_KEPT_URL = "sourceUrl"


def _is_id(key: str) -> bool:
    return key == "id" or key.endswith(("Id", "Ids"))


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _concise_value(value: Any) -> Any:
    if isinstance(value, list):
        return [_concise_value(item) for item in value]
    if isinstance(value, dict):
        return _concise_record(value, top=False)
    return value


def _concise_record(record: dict[str, Any], *, top: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    seen: set[str] = set()
    for key, raw in record.items():
        if _is_id(key):
            out[key] = raw
            continue
        if key.endswith("Url") and key != _KEPT_URL:
            continue
        value = _concise_value(raw)
        if raw is None or raw == "":
            continue
        if not top and _empty(value):
            continue
        if isinstance(value, str) and len(value) >= _MIN_REPEAT:
            if value in seen:
                continue
            seen.add(value)
        out[key] = value
    return out


def concise(payload: Any) -> Any:
    """The concise form of a structured tool result (a copy; the input is untouched)."""
    if isinstance(payload, dict):
        return _concise_record(payload, top=True)
    return _concise_value(payload)


class ConciseResults(Middleware):
    def __init__(self, tools: frozenset[str] = CONCISE_TOOLS) -> None:
        self.tools = tools

    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        listed = await call_next(context)
        out: list[Tool] = []
        for tool in listed:
            props = (tool.parameters or {}).get("properties")
            if (
                tool.name not in self.tools
                or not isinstance(props, dict)
                or PARAM in props
            ):
                out.append(tool)
                continue
            parameters = {
                **tool.parameters,
                "properties": {**props, PARAM: PARAM_SCHEMA},
            }
            out.append(tool.model_copy(update={"parameters": parameters}))
        return out

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        message = context.message
        arguments = message.arguments or {}
        if message.name not in self.tools or PARAM not in arguments:
            return await call_next(context)

        mode = arguments.get(PARAM)
        if mode is None:
            mode = "detailed"
        if mode not in MODES:
            raise ToolError(
                f"Invalid arguments for {message.name}: `{PARAM}` must be 'detailed' or "
                f"'concise' (got {mode!r}). Fix the arguments and call {message.name} again."
            )
        rest = {k: v for k, v in arguments.items() if k != PARAM}
        stripped = message.model_copy(update={"arguments": rest})
        result = await call_next(context.copy(message=stripped))
        if mode == "detailed" or result.structured_content is None:
            return result
        return ToolResult(
            structured_content=concise(result.structured_content), meta=result.meta
        )
