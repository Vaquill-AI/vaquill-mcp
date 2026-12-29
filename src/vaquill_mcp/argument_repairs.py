"""Fix the argument mistakes models keep making, and name the tool an error points at.

Each rule here answers a refusal that several customers' agents hit (2026-12-14
to 28). A repair is only made when the intent is unambiguous and the answer says
what was changed; anything else goes to the API untouched. Nothing here changes a
price: a repaired call is billed as the same call made correctly.

* a `limit` above the maximum is lowered to it,
* `pinpoint` is normalised to `(c)(1)` and dropped beside `asOf`,
* a case search with more than three quoted phrases keeps three,
* an India judgment id written as `2020 INSC 548` becomes `2020_INSC_548`,
* an error that names an HTTP route also names the tool that serves it.
"""

from __future__ import annotations

import contextlib
import re
from typing import Any

import mcp.types as mt
from fastmcp.exceptions import NotFoundError, ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

#: Page caps the India API sets by mode, which a schema `maximum` cannot say:
#: tool -> (query argument, cap with a query, cap when browsing).
MODE_LIMITS = {"search_india_cases": ("q", 50, 100), "search_acts": ("query", 50, 100)}
MAX_QUOTED_PHRASES = 3
_CASE_ID_TOOLS = frozenset({"get_india_case", "get_india_similar_cases"})
_CASE_ID = re.compile(r"[A-Z]{2,8}[0-9]{8,14}|[0-9]{4}_INSC_[0-9]{1,5}")
_NEUTRAL = re.compile(r"(\d{4})[ _-]*INSC[ _-]*(\d{1,5})", re.IGNORECASE)
_PHRASE = re.compile(r'"([^"]*)"')
_CURLY = str.maketrans({"\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"'})
#: A terms-and-connectors query: unquoting part of one would change what it means.
_OPERATOR = re.compile(r"(?<!\S)(?:OR|NOT|AND|(?i:near|w)/\w+|/[ps])(?!\S)|\*|(?<!\S)-\w")
_ROUTE_MENTION = re.compile(r"\b(GET|POST) (/[A-Za-z0-9_{}<>/.-]+)")


def _fit_limit(tool: str, args: dict[str, Any], schema: dict[str, Any], notes: list[str]) -> None:
    limit = args.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool):
        return
    caps = []
    declared = (schema.get("properties") or {}).get("limit") or {}
    if isinstance(declared.get("maximum"), int):
        caps.append(declared["maximum"])
    if tool in MODE_LIMITS:
        query, ranked, browse = MODE_LIMITS[tool]
        caps.append(ranked if str(args.get(query) or "").strip() else browse)
    if caps and limit > min(caps):
        args["limit"] = min(caps)
        notes.append(
            f"`limit` {limit} is above the maximum for this call, so {min(caps)} was used. "
            "Page with the cursor or offset for more."
        )


def normalise_pinpoint(value: str) -> str:
    """`c`, `c(1)`, `(c) (1)` and `11-601(c)` as `(c)` / `(c)(1)`; anything unclear is kept."""
    text = re.sub(r"\s+", "", value)
    head, paren, rest = text.partition("(")
    if not head:
        return text
    section = "\u00a7" in head or len(re.sub(r"\D", "", head)) >= 3
    if paren:
        if section:
            return f"({rest}"
        return f"({head})({rest}" if re.fullmatch(r"[A-Za-z]{1,2}|\d{1,2}", head) else value
    return f"({head})" if re.fullmatch(r"[A-Za-z]{1,2}|\d{1,2}", head) else value


def _fix_pinpoint(args: dict[str, Any], notes: list[str]) -> None:
    pinpoint = args.get("pinpoint")
    if not isinstance(pinpoint, str) or not pinpoint.strip():
        return
    if args.get("asOf"):
        del args["pinpoint"]
        notes.append(
            "A historical text has no subsection outline, so `pinpoint` was not sent: this "
            f"is the whole section as of {args['asOf']}. Find {pinpoint} in the body."
        )
        return
    args["pinpoint"] = normalise_pinpoint(pinpoint)


def _fix_phrases(args: dict[str, Any], notes: list[str]) -> None:
    query = args.get("query")
    if not isinstance(query, str):
        return
    text = query.translate(_CURLY)
    if text.count('"') % 2 or _OPERATOR.search(_PHRASE.sub(" ", text)):
        return
    found = [m for m in _PHRASE.finditer(text) if re.search(r"\w", m.group(1))]
    surplus = len(found) - MAX_QUOTED_PHRASES
    if surplus <= 0:
        return
    # Single words first (quoting one adds almost nothing), then the shortest phrases.
    loose = sorted(found, key=lambda m: (len(m.group(1).split()), len(m.group(1))))[:surplus]
    for match in sorted(loose, key=lambda m: m.start(), reverse=True):
        text = f"{text[: match.start()]} {match.group(1)} {text[match.end() :]}"
    args["query"] = " ".join(text.split())
    names = ", ".join(f"`{m.group(1)}`" for m in loose)
    notes.append(
        f"Case search takes at most {MAX_QUOTED_PHRASES} quoted phrases, so {names} "
        "was searched as plain words (every word must still appear)."
    )


def _fix_case_id(args: dict[str, Any]) -> None:
    raw = args.get("caseId")
    if not isinstance(raw, str):
        return
    text = raw.strip().strip("`'\" .,")
    neutral = _NEUTRAL.fullmatch(text)
    fixed = f"{neutral.group(1)}_INSC_{neutral.group(2)}" if neutral else text.upper()
    if _CASE_ID.fullmatch(fixed):
        args["caseId"] = fixed


def repair(
    tool: str, arguments: dict[str, Any], schema: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """The arguments to send and one sentence per change worth telling the model."""
    args, notes = dict(arguments), []
    _fit_limit(tool, args, schema, notes)
    if tool == "get_us_statute_section_text":
        _fix_pinpoint(args, notes)
    elif tool == "search_us_cases":
        _fix_phrases(args, notes)
    elif tool in _CASE_ID_TOOLS:
        _fix_case_id(args)
    return args, notes


def _tool_for(method: str, path: str, routes: dict[tuple[str, str], str]) -> str | None:
    """The tool serving a route as an error writes it (`/api/v1` and `/in` may be left out)."""
    wanted = path.rstrip("./").removeprefix("/api/v1")
    hits = []
    for (verb, route), name in routes.items():
        short = route.removeprefix("/api/v1")
        pattern = re.sub(r"\\\{[^/]*?\\\}", "[^/]+", re.escape(short))
        pattern = re.sub(r"^/(in|us)(?=/)", r"(?:/\1)?", pattern)
        if re.fullmatch(pattern, wanted):
            # A literal path beats a placeholder (`/acts/resolve` is not an act id).
            hits.append((route.count("{"), verb != method, name))
    return min(hits)[2] if hits else None


def next_step(tool: str, message: str, routes: dict[tuple[str, str], str]) -> str:
    """What to call next, for an error that only an HTTP client could act on."""
    out: list[str] = []
    for method, path in _ROUTE_MENTION.findall(message):
        name = _tool_for(method, path, routes)
        line = f"`{method} {path.rstrip('.')}` is the `{name}` tool here."
        if name and line not in out:
            out.append(line)
    if tool in _CASE_ID_TOOLS and re.search(r"resource_not_found|recognised judgment id", message):
        out.append(
            "`caseId` is the id a search result carries. For a citation or a case number "
            "call resolve_india_cases, then pass the caseId it returns."
        )
    if "HTTP error 429" in message:
        out.append(
            "Too many calls in a minute. Wait for the time given, then make one call at a "
            "time instead of several in parallel."
        )
    return " ".join(out)


class ModelFriendlyArguments(Middleware):
    """Repair arguments before the call; point an error at the tool to use."""

    def __init__(self, routes: dict[tuple[str, str], str]) -> None:
        self.routes = routes

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        tool = context.message.name
        arguments = context.message.arguments or {}
        schema: dict[str, Any] = {}
        if "limit" in arguments and context.fastmcp_context is not None:
            # A retired or unknown name keeps its own answer further in.
            with contextlib.suppress(NotFoundError):
                found = await context.fastmcp_context.fastmcp.get_tool(tool)
                schema = found.parameters if found is not None else {}
        repaired, notes = repair(tool, arguments, schema)
        if repaired != arguments:
            context = context.copy(
                message=context.message.model_copy(update={"arguments": repaired})
            )
        try:
            result = await call_next(context)
        except Exception as exc:
            hint = next_step(tool, str(exc), self.routes)
            if not hint:
                raise
            raise ToolError(f"{exc} {hint}") from exc
        if notes:
            result.content.append(mt.TextContent(type="text", text=" ".join(notes)))
        return result
