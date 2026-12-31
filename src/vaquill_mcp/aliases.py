"""The generic `search` / `fetch` pair research-style clients require.

WHY A SERVER WITH 23 GOOD TOOLS IS UNUSABLE WITHOUT THESE TWO
=============================================================

ChatGPT's deep research and company-knowledge connectors match a corpus server
BY NAME AND SHAPE: exactly `search(query: str)` and `fetch(id: str)`, each taking
a single string. A server that does not publish both is listable there and then
refuses to work, with no error a user can act on.

`search_us_statutes` and `get_us_statute_section_text` are the same two
operations with better parameters, and that does not help: the interface is
matched on the name and the one-string signature, not on capability.

So both are published. The typed tools stay exactly as they were, and these two
say in their own descriptions that a client able to call the typed ones should.
The pair is deliberately thin: one string in, the documented envelope out, no
filters. Anything richer belongs on the tools that already have it.

THE TWO RULES THAT ARE EASY TO GET WRONG
========================================

**`url` must be a non-empty string or no citation is rendered.** ChatGPT creates
a citation only when the field is populated, so a result with a null
`externalUrl` silently becomes uncitable. Every result here therefore falls back
through the publisher link, then our own HTML link, then the canonical API URL
for the section, which always exists.

**`fetch` must be lenient about what it is handed.** Models pass back whatever
they saw: the citation URL from a previous result, a bare path with or without a
leading slash, or (on a legal corpus, most often) the human citation itself
rather than any id at all. Refusing those is technically correct and wastes a
turn, so `_coerce_act_id` unwraps URLs and paths, and a string that reads like a
citation rather than an act_id is resolved through the citation resolver first.
"""

from __future__ import annotations

import re
from typing import Annotated, Any
from urllib.parse import urlparse

# httpx2, not httpx. fastmcp 4 deprecated passing an `httpx.AsyncClient` to
# `OpenAPIProvider` ("temporarily accepted via duck typing... will be rejected in
# a future release") and ships httpx2 as a hard dependency. httpx2 is a drop-in
# fork with the same public API, so this is an import swap, not a rewrite.
import httpx2
from fastmcp import FastMCP
from pydantic import Field

from vaquill_mcp.descriptions import TOOL_TITLES

# An act_id is a single token of uppercase-prefixed, underscore-joined segments
# (`USC_T42_C21_S1983`, `STATE_TX_Cpr_C93_S93.005`, `IND_central_2065`). A
# Bluebook citation is prose with spaces and periods ("42 U.S.C. 1983"). The
# split is therefore whitespace: anything containing it cannot be an act_id, and
# is worth a trip through the resolver rather than a guaranteed 404.
_ACT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:_[A-Za-z0-9._-]+)+$")

# `.../section/USC_T42_C21_S1983` and `.../section/USC_T42_C21_S1983/body` both
# appear in text we hand back, so the id is the segment after `section/`.
_SECTION_PATH_RE = re.compile(r"/section/([^/?#]+)")
_ACTS_PATH_RE = re.compile(r"/acts/([^/?#]+)")

_SEARCH_LIMIT = 10

# Result fields the US search needs to build the envelope. Requested explicitly
# because a StatuteResult carries 100+ fields and the alias uses five of them.
_US_SEARCH_FIELDS = [
    "sectionTitle",
    "excerpt",
    "externalUrl",
    "htmlUrl",
    "stateHtmlUrl",
]


def _first_url(*candidates: Any) -> str | None:
    """The first candidate that is a non-empty string."""
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def _coerce_act_id(raw: str) -> tuple[str | None, str | None]:
    """Turn whatever the model passed into `(act_id, citation_to_resolve)`.

    Exactly one side is populated. A recognizable id (bare, or embedded in a URL
    or path we previously emitted) comes back as an act_id; anything else is
    returned as a citation for the resolver to try, because failing over to a
    resolve is strictly better than answering a 404 to a caller who handed us a
    perfectly good citation.
    """
    text = (raw or "").strip().strip("<>").strip()
    if not text:
        return None, None

    if text.startswith(("http://", "https://")):
        text = urlparse(text).path or text

    for pattern in (_SECTION_PATH_RE, _ACTS_PATH_RE):
        match = pattern.search(text)
        if match:
            return match.group(1), None

    if "/" in text:
        # A bare path with no marker segment: take the last meaningful segment.
        segments = [
            seg for seg in text.split("/") if seg and seg not in ("body", "text")
        ]
        text = segments[-1] if segments else text

    if _ACT_ID_RE.match(text):
        return text, None
    return None, text


def _register_us(mcp: FastMCP, client: httpx2.AsyncClient, base_url: str) -> None:
    """`search` / `fetch` over US statutes and regulations."""

    def _canonical_url(act_id: str) -> str:
        return f"{base_url.rstrip('/')}/api/v1/us/statutes/section/{act_id}"

    @mcp.tool(
        name="search",
        title=TOOL_TITLES["search"],
        description=(
            "Search US statutes, regulations and other enacted law, returning {id, title, url} "
            "records; read one with fetch. search_us_statutes adds filters; search_us_cases "
            "covers court decisions."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["search"]},
    )
    async def search(
        query: Annotated[str, Field(description="Words or a question about US law.")],
    ) -> dict[str, list[dict[str, str]]]:
        """Search US statutes, regulations, constitutions and court rules."""
        response = await client.post(
            "/api/v1/us/statutes/search",
            json={"query": query, "limit": _SEARCH_LIMIT, "fields": _US_SEARCH_FIELDS},
        )
        response.raise_for_status()
        results = []
        for hit in response.json().get("results") or []:
            act_id = hit.get("actId")
            if not act_id:
                continue
            results.append(
                {
                    "id": act_id,
                    "title": _first_url(hit.get("sectionTitle"), hit.get("citation"))
                    or act_id,
                    # Never null: a null url renders no citation at all.
                    "url": _first_url(
                        hit.get("externalUrl"),
                        hit.get("stateHtmlUrl"),
                        hit.get("htmlUrl"),
                    )
                    or _canonical_url(act_id),
                    "snippet": hit.get("excerpt") or "",
                }
            )
        return {"results": results}

    @mcp.tool(
        name="fetch",
        title=TOOL_TITLES["fetch"],
        description=(
            "The text of one US law section by the id from a search result, or by a citation "
            "('42 U.S.C. 1983'), as Markdown with tables and images where printed."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["fetch"]},
    )
    async def fetch(  # the spec names it `id`
        id: Annotated[
            str, Field(description="The id from a search result, or a citation.")
        ],  # noqa: A002
    ) -> dict[str, Any]:
        """Retrieve one US law section by act_id, URL, path or citation."""
        act_id, citation = _coerce_act_id(id)

        if act_id is None and citation:
            resolved = await client.get(
                "/api/v1/us/statutes/resolve", params={"cite": citation}
            )
            resolved.raise_for_status()
            payload = resolved.json()
            if payload.get("resolved"):
                act_id = (payload.get("section") or {}).get("actId")
        if not act_id:
            raise ValueError(
                f"Could not resolve {id!r} to a section. Pass an `id` from a "
                "`search` result, or a citation such as '42 U.S.C. 1983'."
            )

        meta_response = await client.get(f"/api/v1/us/statutes/section/{act_id}")
        meta_response.raise_for_status()
        section = meta_response.json().get("section") or {}

        # `format=markdown` returns ONE copy of the text: the Markdown, with
        # tables and images where the publisher printed them, on a section
        # with a structured rendering, and `plain` (with a `note`) on one
        # without. Same price as the default. Without it the default `both`
        # sent html and plain, `text` took plain, and an image reached the
        # model only as a `[Figure 1]` placeholder with no URL.
        body_response = await client.get(
            f"/api/v1/us/statutes/section/{act_id}/body",
            params={"format": "markdown"},
        )
        body_response.raise_for_status()
        body = body_response.json()

        return {
            "id": act_id,
            "title": _first_url(section.get("sectionTitle"), section.get("citation"))
            or act_id,
            "text": _first_url(
                body.get("markdown"), body.get("plain"), body.get("html")
            )
            or "",
            "url": _first_url(
                body.get("sourceUrl"),
                section.get("externalUrl"),
                section.get("stateHtmlUrl"),
                section.get("htmlUrl"),
            )
            or _canonical_url(act_id),
            "metadata": {
                key: str(value)
                for key, value in (
                    ("citation", section.get("citation")),
                    ("corpusType", section.get("corpusType")),
                    ("state", section.get("state")),
                    ("actStatus", section.get("actStatus")),
                    ("goodLawStatus", section.get("goodLawStatus")),
                )
                if value
            },
        }


def _register_in(mcp: FastMCP, client: httpx2.AsyncClient, base_url: str) -> None:
    """`search` / `fetch` over Indian legislation."""

    def _canonical_url(act_id: str) -> str:
        return f"{base_url.rstrip('/')}/api/v1/in/acts/{act_id}"

    @mcp.tool(
        name="search",
        title=TOOL_TITLES["search_in"],
        description=(
            "Generic corpus search over Indian Central and State legislation, "
            "returning `{id, title, url}` records for citation. Present so this "
            "server works in clients that require the standard search/fetch pair. "
            "Prefer `search_acts` if you can call it: it filters by category, "
            "state, year and status. Pair with `fetch` to read a result."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["search_in"]},
    )
    async def search(
        query: Annotated[
            str, Field(description="Words or a question about Indian law.")
        ],
    ) -> dict[str, list[dict[str, str]]]:
        """Search Indian legislation down to the individual section."""
        response = await client.post("/api/v1/in/acts/search", json={"query": query})
        response.raise_for_status()
        body = response.json()
        # The flat envelope (`results` at the top) since 0.9.0; the older
        # `{data: {results}}` shape is still read so a deploy in either order works.
        hits = body.get("results")
        if hits is None:
            hits = (body.get("data") or {}).get("results")
        results = []
        for hit in hits or []:
            act_id = hit.get("actId")
            if not act_id:
                continue
            results.append(
                {
                    "id": act_id,
                    "title": _first_url(
                        hit.get("sectionTitle"), hit.get("title"), hit.get("longTitle")
                    )
                    or act_id,
                    "url": _first_url(
                        hit.get("sourceUrl"), hit.get("textUrl"), hit.get("pdfUrl")
                    )
                    or _canonical_url(act_id),
                    "snippet": (hit.get("content") or "")[:800],
                }
            )
        return {"results": results}

    @mcp.tool(
        name="fetch",
        title=TOOL_TITLES["fetch_in"],
        description=(
            "Fetch one Indian enactment by the `id` from a `search` result, "
            "returning `{id, title, text, url, metadata}`. Also accepts a source "
            "URL or a bare path. NOTE: the India corpus serves an enactment as "
            "publisher links rather than inline text, so `text` carries the title "
            "and `metadata` carries the PDF, HTML and plain-text URLs to read. "
            "Prefer `india_act_record` if you can call it."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["fetch_in"]},
    )
    async def fetch(  # the spec names it `id`
        id: Annotated[
            str, Field(description="The id from a search result, or a citation.")
        ],  # noqa: A002
    ) -> dict[str, Any]:
        """Retrieve one Indian enactment's source links by act_id, URL or path."""
        act_id, fallback = _coerce_act_id(id)
        act_id = act_id or fallback
        if not act_id:
            raise ValueError(
                f"Could not resolve {id!r} to an enactment. Pass an `id` from a "
                "`search` result."
            )

        # `/acts/{id}/text` was removed (410): the act record carries the links.
        response = await client.get(f"/api/v1/in/acts/{act_id}")
        response.raise_for_status()
        body = response.json()
        act = body.get("act") or body
        links = act.get("links") or {}
        counts = act.get("counts") or {}
        title = _first_url(act.get("title")) or act_id
        return {
            "id": act_id,
            "title": title,
            # The endpoint returns links, not prose. Say so rather than
            # returning "" and looking like an empty document.
            "text": (
                f"{title}. Full text is published at the source links in "
                "`metadata`; this corpus serves enactments by reference."
            ),
            "url": _first_url(
                links.get("htmlUrl"),
                links.get("sourceUrl"),
                links.get("textUrl"),
                links.get("pdfUrl"),
            )
            or _canonical_url(act_id),
            "metadata": {
                key: str(value)
                for key, value in (
                    ("category", act.get("category")),
                    ("year", act.get("year")),
                    ("sectionCount", counts.get("sectionCount")),
                    ("pdfUrl", links.get("pdfUrl")),
                    ("textUrl", links.get("textUrl")),
                    ("htmlUrl", links.get("htmlUrl")),
                    ("sourceUrl", links.get("sourceUrl")),
                )
                if value
            },
        }


# A GCC id names its country first (`AE_UAELEG_1227`, or `GCC_` for a Gulf-wide instrument), then
# the source and the publisher's id.
# A provision id adds one more segment (`AE_UAELEG_1227_M14036`). Built from publisher ids,
# never minted, so the shape is stable (docs/uae/prd/PRD-02 in the backend repo).
_GCC_INSTRUMENT_ID_RE = re.compile(r"^([A-Z]{2,3})_[A-Z0-9]+_[A-Za-z0-9.-]+$")
_GCC_PROVISION_ID_RE = re.compile(r"^([A-Z]{2,3})_[A-Z0-9]+_[A-Za-z0-9.-]+_[A-Za-z0-9.-]+$")

_GCC_LANGUAGE_NAMES = {"ar": "Arabic", "en": "English"}


def _gcc_text_label(entry: dict[str, Any]) -> str:
    """How one text of an article is labelled: official only where the publisher says so."""
    language = _GCC_LANGUAGE_NAMES.get(entry.get("language") or "", entry.get("language") or "")
    if entry.get("official"):
        return f"{language}, official text"
    if entry.get("language") == "en" and not entry.get("binding"):
        return "English, the publisher's translation"
    return language


def _gcc_title(instrument: dict[str, Any], language: str | None, number: Any) -> str:
    """`<instrument name>, Article <n>` in the language of the text, else the other one."""
    names = (
        (instrument.get("nameAr"), instrument.get("nameEn"))
        if language == "ar"
        else (instrument.get("nameEn"), instrument.get("nameAr"))
    )
    name = _first_url(*names, instrument.get("numberText"), instrument.get("instrumentId"))
    if number:
        return f"{name}, Article {number}" if name else f"Article {number}"
    return name or ""


def _register_gcc(mcp: FastMCP, client: httpx2.AsyncClient, base_url: str) -> None:
    """`search` / `fetch` over GCC legislation, article by article, every country at once."""
    from vaquill_mcp.gcc import GCC_API_PREFIX as prefix

    def _canonical_url(path: str) -> str:
        return f"{base_url.rstrip('/')}{path}"

    @mcp.tool(
        name="search",
        title=TOOL_TITLES["search_gcc"],
        description=(
            "Search the article text of Gulf (GCC) legislation in Arabic or English, "
            "returning {id, title, url} records; read one with fetch. gcc_search adds "
            "filters, including country."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["search_gcc"]},
    )
    async def search(
        query: Annotated[
            str, Field(description="A question in plain words, in Arabic or English.")
        ],
    ) -> dict[str, list[dict[str, str]]]:
        """Search GCC legislation article text."""
        response = await client.post(
            f"{prefix}/search",
            # Named, so the answer does not change with the API's default.
            json={"query": query, "limit": _SEARCH_LIMIT, "matchType": "any"},
        )
        response.raise_for_status()
        body = response.json()
        results = []
        # `noGoodMatch` still lists the nearest articles. This result shape cannot say
        # so, so none are returned rather than have them read as an answer.
        hits = [] if body.get("noGoodMatch") else body.get("results") or []
        for hit in hits:
            provision_id = hit.get("provisionId")
            if not provision_id:
                continue
            instrument = hit.get("instrument") or {}
            results.append(
                {
                    "id": provision_id,
                    "title": _gcc_title(instrument, hit.get("language"), hit.get("number"))
                    or provision_id,
                    # Never null: a null url renders no citation at all.
                    "url": _canonical_url(f"{prefix}/provisions/{provision_id}"),
                    "snippet": hit.get("excerpt") or "",
                }
            )
        return {"results": results}

    @mcp.tool(
        name="fetch",
        title=TOOL_TITLES["fetch_gcc"],
        description=(
            "The text of one Gulf (GCC) article by the id from a search result, or by a "
            "citation ('Article 14 of Federal Decree-Law No. 8 of 2017'), in Arabic and "
            "English where published. Each text says whether it is the official text."
        ),
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "title": TOOL_TITLES["fetch_gcc"]},
    )
    async def fetch(  # the spec names it `id`
        id: Annotated[
            str, Field(description="The id from a search result, or a citation.")
        ],  # noqa: A002
    ) -> dict[str, Any]:
        """Retrieve one GCC article (or an instrument's record) by id, URL or citation."""
        text = (id or "").strip().strip("<>").strip()
        if text.startswith(("http://", "https://")):
            text = urlparse(text).path or text
        if "/" in text:
            text = next((seg for seg in reversed(text.split("/")) if seg), text)

        provision_id = text if _GCC_PROVISION_ID_RE.match(text) else None
        instrument_id = text if _GCC_INSTRUMENT_ID_RE.match(text) else None
        if provision_id is None and instrument_id is None and text:
            resolved = await client.post(f"{prefix}/resolve", json={"citations": [text]})
            resolved.raise_for_status()
            first = next(iter(resolved.json().get("results") or []), {})
            if first.get("status") == "resolved":
                provision_id = (first.get("provision") or {}).get("provisionId")
                instrument_id = (first.get("instrument") or {}).get("instrumentId")

        if not (provision_id or instrument_id):
            raise ValueError(
                f"Could not resolve {id!r} to a GCC article. Pass an `id` from a `search` "
                "result, or a citation such as 'Article 14 of Federal Decree-Law No. 8 of 2017'."
            )

        if provision_id:
            response = await client.get(
                f"{prefix}/provisions/{provision_id}", params={"language": "both"}
            )
            response.raise_for_status()
            body = response.json()
            provision = body.get("provision") or {}
            instrument = body.get("instrument") or {}
            texts = sorted(
                provision.get("texts") or [],
                key=lambda t: (t.get("language") != "ar", t.get("ordinal") or 0),
            )
            parts = []
            for entry in texts:
                if not entry.get("text"):
                    continue  # a language with no article text (published as a file only)
                label = _gcc_text_label(entry)
                heading = entry.get("heading") or ""
                parts.append(
                    "\n".join(p for p in (f"[{label}]", heading, entry.get("text") or "") if p)
                )
            return {
                "id": provision_id,
                "title": _gcc_title(instrument, "en", provision.get("number")) or provision_id,
                "text": "\n\n".join(parts)
                or (
                    "The publisher gives no article text for this provision. The instrument "
                    "is published as files; gcc_get_instrument lists them."
                ),
                "url": _first_url((body.get("provenance") or {}).get("sourceUrl"))
                or _canonical_url(f"{prefix}/provisions/{provision_id}"),
                "metadata": {
                    key: str(value)
                    for key, value in (
                        ("instrumentId", instrument.get("instrumentId")),
                        ("country", instrument.get("country")),
                        ("docType", instrument.get("docType")),
                        ("year", instrument.get("year")),
                        ("status", instrument.get("status")),
                        ("number", provision.get("number")),
                    )
                    if value
                },
            }

        response = await client.get(f"{prefix}/instruments/{instrument_id}")
        response.raise_for_status()
        body = response.json()
        record = body.get("instrument") or body
        title = _gcc_title(record, "en", None) or str(instrument_id)
        return {
            "id": instrument_id,
            "title": title,
            # A whole instrument has no single text: say where its articles are rather than
            # returning "" and looking like an empty document.
            "text": (
                f"{title}. This id names a whole instrument; its articles are listed by "
                "gcc_list_provisions, and each one is read with fetch on its provision id."
            ),
            "url": _first_url(
                record.get("sourceUrl"), (record.get("provenance") or {}).get("sourceUrl")
            )
            or _canonical_url(f"{prefix}/instruments/{instrument_id}"),
            "metadata": {
                key: str(value)
                for key, value in (
                    ("country", record.get("country")),
                    ("docType", record.get("docType")),
                    ("year", record.get("year")),
                    ("status", record.get("status")),
                )
                if value
            },
        }


_REGISTRARS = {"US": _register_us, "IN": _register_in, "GCC": _register_gcc}


def register_aliases(
    mcp: FastMCP,
    client: httpx2.AsyncClient,
    jurisdiction: str,
    base_url: str,
    existing: set[str],
) -> None:
    """Add the `search` / `fetch` pair for one jurisdiction.

    `existing` is the catalogue the OpenAPI provider already published. If the
    backend ever publishes an operation that derives to `search` or `fetch`, the
    alias is skipped rather than shadowing it: a real endpoint losing its tool to
    a convenience shim would be a silent regression in what the server can do.
    """
    registrar = _REGISTRARS.get(jurisdiction)
    if registrar is None:
        return
    if {"search", "fetch"} & existing:
        return
    registrar(mcp, client, base_url)
