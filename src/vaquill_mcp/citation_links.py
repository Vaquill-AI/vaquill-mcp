"""One official link and a full citation on every US result record.

A client that builds citation cards from raw tool JSON takes the first URL it
finds and the `title` field as the card's name. Harvey did both on 2026-12-02:
`textUrl` (the plain-text copy on our own host) precedes `externalUrl` and
`sourceUrl` in the API's record, so cards opened our copy instead of the
publisher's page, and a card was named "Section 1798.82" with no code.

Both rules are applied to the tool result rather than the API response, where
developers use the mirror links to download text.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import mcp.types as mt
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult

_MIRROR_HOST = "statutes-us.vaquill.ai"
_FILE_URL_FIELDS = (
    "htmlUrl",
    "pdfUrl",
    "xmlUrl",
    "textUrl",
    "docxUrl",
    "originalFileUrl",
)


def citation_title(record: dict[str, Any]) -> str | None:
    """The record's heading, led by its citation."""
    cite = record.get("citationShort") or record.get("citation")
    heading = record.get("title") or record.get("sectionTitle")
    if not cite:
        return heading
    if not heading:
        return cite
    number = record.get("sectionNumber")
    if number and re.fullmatch(
        rf"(?:section|sec\.|rule|§)?\s*{re.escape(str(number))}\.?",
        heading.strip(),
        re.IGNORECASE,
    ):
        return cite
    if cite.lower() in heading.lower():
        return heading
    if heading.strip().lower() in cite.lower():
        return cite  # guidance cited by its own title ("FTC Business guidance: <title>")
    return f"{cite}: {heading}"


def _is_mirror_url(value: Any) -> bool:
    return isinstance(value, str) and urlparse(value).hostname == _MIRROR_HOST


def present_records(node: Any) -> Any:
    """A copy of `node` with every section record presented for citation.

    A record with no `sourceUrl` keeps its mirror links: they are then the only
    way to open the text.
    """
    if isinstance(node, list):
        return [present_records(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: present_records(value) for key, value in node.items()}
    if out.get("sourceUrl"):
        for field in _FILE_URL_FIELDS:
            if _is_mirror_url(out.get(field)):
                del out[field]
    if out.get("actId") and "title" in out:
        out["title"] = citation_title(out)
    return out


class CitationReadyResults(Middleware):
    """Apply `present_records` to every structured tool result."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        result = await call_next(context)
        original = result.structured_content
        if original is None:
            return result
        presented = present_records(original)
        if presented == original:
            return result
        return ToolResult(structured_content=presented, meta=result.meta)
