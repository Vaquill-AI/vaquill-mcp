"""Vaquill MCP Server - US legal data as MCP tools, plus Indian legislation.

Uses FastMCP with an OpenAPIProvider to auto-generate tools from the Vaquill
OpenAPI spec, with custom tool names and descriptions optimized for LLM agents.

The OpenAPI spec is fetched from the live API at startup, so tools automatically
reflect any API changes without a package update.
"""

import contextlib
import logging
import re
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator

# httpx2, not httpx. fastmcp 4 deprecated passing an `httpx.AsyncClient` to
# `OpenAPIProvider` ("temporarily accepted via duck typing... will be rejected in
# a future release") and ships httpx2 as a hard dependency. httpx2 is a drop-in
# fork with the same public API, so this is an import swap, not a rewrite.
import httpx2
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import (
    MCPType,
    OpenAPIProvider,
    OpenAPIResource,
    OpenAPIResourceTemplate,
    OpenAPITool,
    RouteMap,
)
from fastmcp.utilities.openapi.models import HTTPRoute
from mcp.types import ToolAnnotations

from vaquill_mcp.argument_errors import ReadableArgumentErrors
from vaquill_mcp.credential_errors import STDIO_TEXT, CredentialErrors
from vaquill_mcp import protocol_settings
from vaquill_mcp import __version__
from vaquill_mcp.aliases import register_aliases
from vaquill_mcp.case_search_lock import CaseSearchSerializingTransport
from vaquill_mcp.observability import ToolCallLog
from vaquill_mcp.citation_links import CitationReadyResults
from vaquill_mcp.concise_results import ConciseResults
from vaquill_mcp.client_identity import make_client_stamp
from vaquill_mcp.case_law_errors import CaseLawErrorGuidance, StaleNotice
from vaquill_mcp.config import (
    get_api_key,
    get_base_url,
    get_jurisdiction,
    get_spec_urls,
    get_timeout,
)
from vaquill_mcp.descriptions import TOOL_DESCRIPTIONS, TOOL_TITLES
from vaquill_mcp.gcc import (
    GCC_COUNTRIES,
    GCC_READ_ONLY_POSTS,
    GCC_SEGMENTS,
    GCC_TOOL_ROUTES,
    merge_country_documents,
)
from vaquill_mcp.instructions import instructions_for
from vaquill_mcp.ordering import DeterministicToolOrder
from vaquill_mcp.prompts import register_prompts
from vaquill_mcp.resources import register_resources
from vaquill_mcp.schema_compact import compact_us_schema
from vaquill_mcp.schema_slim import slim_input_schema
from vaquill_mcp.us_tools import US_TOOL_PRICED_ROUTES, register_us_tools

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# OpenAPI operationId -> desired MCP tool name
# ---------------------------------------------------------------------------
# These map the auto-generated operationIds from FastAPI (which include the
# full path) to clean, LLM-friendly tool names.

# Tool names are AUTO-DERIVED from the live OpenAPI (see _derive_mcp_names), so
# new/renamed/re-prefixed endpoints need no change here. This map is only the
# handful of SEMANTIC renames where the raw handler-function name is not the
# clearest tool name. Keyed on the FUNCTION NAME (the part of FastAPI's
# operationId before `_api_v1_`) so it survives path/prefix changes such as the
# `/us` country-prefix migration.
#
# Entries for retired surfaces were removed on 2026-08-20: `/acts/*` went with
# the India-market exit (router unmounted) and `/citations/cases/search` no
# longer exists. An override for a route the spec no longer carries is inert
# but misleading, and it makes the description drift-guard pass vacuously.
_FUNC_OVERRIDES: dict[str, str] = {
    # `external_search` -> search_legal_cases and `bot_search` -> quick_search
    # were removed on 2026-09-01. They renamed operations on /research/*, which
    # was retired and deleted with the case-law routers on 2026-08-31, so the
    # overrides could never fire against the live spec and their descriptions
    # were dead weight that `test_all_tools_have_descriptions` still demanded.
    "search_statutes": "search_us_statutes",
    "get_section": "get_us_statute_section",
    "get_section_body": "get_us_statute_section_text",
    # The rulemaking handlers are named for their route, not for the question a
    # model asks. The documents list is the documents OF A DOCKET, `by_rin`
    # reads as a filter, and `get_rin_agenda_history` is a list.
    "list_rulemaking_documents": "list_docket_documents",
    "get_rulemaking_by_rin": "get_rulemaking_rin",
    "get_rin_agenda_history": "list_rin_agenda",
    # The Rules Committee records handlers carry no "rulemaking" in their name,
    # so the tools are named for the family they sit in beside the dockets.
    "list_committee_records": "list_rulemaking_committee_records",
    "get_committee_record": "get_rulemaking_committee_record",
    # US case law (court opinions), added 2026-11-21. The handlers are named for
    # their route, and "case" alone reads as any lawsuit, so the single-record
    # tools say US. `get_case_citations` already reads well.
    "search_cases": "search_us_cases",
    "get_case": "get_us_case",
    "get_opinion": "get_us_opinion",
    "resolve_citations": "resolve_case_citations",
    "batch_cases": "get_us_cases_batch",
    "list_courts": "list_us_courts",
    "get_judge": "get_us_judge",
    "list_dockets": "list_us_dockets",
    "get_docket": "get_us_docket",
    "list_cases": "list_us_cases",
    "list_judges": "list_us_judges",
    "batch_opinions": "get_us_opinions_batch",
}


def _derive_mcp_names(spec: dict) -> dict[str, str]:
    """Map each operationId to a clean tool name, derived from the OpenAPI.

    FastAPI auto-generates operationIds as ``{func}_api_v1_{path}_{method}``, so
    the text before ``_api_v1_`` is the clean handler-function name -- that is
    the default tool name for every endpoint (turning the ugly
    ``list_statutes_coverage_api_v1_statutes_coverage_get`` into
    ``list_statutes_coverage``). ``_FUNC_OVERRIDES`` refines a few, and genuine
    cross-router name collisions (e.g. ``resolve_citation`` under both
    ``/citations`` and ``/statutes``) are disambiguated by the resource segment.

    Routes `_ROUTE_MAPS` excludes are skipped: they never become tools, so they
    must not take part in collision disambiguation either.
    """
    entries: list[tuple[str, str, str]] = []  # (operation_id, resource, base_name)
    names: dict[str, str] = {}
    for path, method, op in _published_operations(spec):
        # Both catalogues are allow-lists: their names are stated there, never derived.
        stated = _ALLOWED_TOOL_ROUTES.get((method.upper(), path))
        if stated and op.get("operationId"):
            names[op["operationId"]] = stated
            continue
        segs = [
            s
            for s in path.strip("/").split("/")
            if s not in ("api", "v1", "us") and "{" not in s
        ]
        resource = segs[0] if segs else ""
        op_id = op.get("operationId")
        if not op_id:
            continue
        if "_api_v1_" not in op_id:
            # The backend publishes the handler name itself as the operationId
            # (no path or method suffix), so the semantic renames must still
            # apply to it; any other marker-less id is used verbatim by FastMCP.
            if op_id in _FUNC_OVERRIDES:
                entries.append((op_id, resource, _FUNC_OVERRIDES[op_id]))
            continue
        func = op_id.split("_api_v1_", 1)[0]
        entries.append((op_id, resource, _FUNC_OVERRIDES.get(func, func)))
    counts = Counter(base for _, _, base in entries)
    for op_id, resource, base in entries:
        if counts[base] > 1 and resource and not base.startswith(f"{resource}_"):
            base = f"{resource}_{base}"
        names[op_id] = base
    return names


def published_tool_names(spec: dict) -> set[str]:
    """Every tool name the OpenAPI provider will publish for this document.

    Two sources, and the second is easy to forget: `_derive_mcp_names` returns
    RENAMES only. An operation carrying an explicit `operation_id` has no
    `_api_v1_` marker, is deliberately absent from that map, and FastMCP then
    uses the operationId verbatim as the tool name. Counting only the map
    under-reports the catalogue by exactly those tools
    (`resolve_statute_citation` and `resolve_statute_citations_batch` on the live
    US document).

    Routes `_ROUTE_MAPS` excludes are left out, because the provider never
    publishes them. Counting them here would make the alias stand-down check
    and every catalogue test measure a tool list the server does not serve.
    """
    mapped = _derive_mcp_names(spec)
    names = set(mapped.values())
    for _path, _method, op in _published_operations(spec):
        if (op_id := op.get("operationId")) and op_id not in mapped:
            names.add(op_id)
    return names


# ---------------------------------------------------------------------------
# Route exclusions
# ---------------------------------------------------------------------------
# The /ask/stream endpoint uses SSE streaming which MCP tools cannot support.
# Exclude it so only the synchronous /ask endpoint becomes a tool.
#
# Law-change alerts (boards and watches) are excluded as a PRODUCT decision
# taken 2026-09-29: the MCP server is a research surface, and subscription
# management is not something it publishes. The REST API and the web console
# keep every one of these routes; only the MCP catalogue drops them. That took
# the US catalogue from 27 tools to 18.
#
# Both patterns are anchored at the start AND the end and name the exact
# `/api/v1/` prefix the US document serves them under, so a future route that
# merely contains the word (say `/us/statutes/watchlist`) is not swallowed.
# `tests/test_server.py::TestRouteExclusion` asserts the exclusions match
# exactly the nine alert operations in the committed US document and nothing
# in either document besides them.

# ---------------------------------------------------------------------------
# US catalogue: an ALLOW-list (2026-12-07)
# ---------------------------------------------------------------------------
# Every US tool generated from the OpenAPI document is named here, by method and path. Anything
# else in the US document is excluded, so a new backend route NEVER becomes a tool by itself: it
# needs a curated name, description and a line here. Before this the US side was a deny-list, and
# each new backend route went live in the MCP with its raw API text on the next restart (bills,
# registers, local law and the dossier all did, 2026-12-07).
#
# The other 13 US tools are hand-written in `us_tools.py` (one-or-many reads, merged rulemaking,
# citations of either kind, credit usage) and in `aliases.py` (`search`, `fetch`).
US_TOOL_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/us/statutes/search"): "search_us_statutes",
    ("POST", "/api/v1/us/statutes/count"): "count_statute_sections",
    ("GET", "/api/v1/us/statutes/divisions"): "list_statute_divisions",
    ("GET", "/api/v1/us/statutes/coverage"): "list_law_sources",
    ("POST", "/api/v1/us/statutes/extract-citations"): "extract_citations",
    ("GET", "/api/v1/us/statutes/section/{act_id}/body"): "get_us_statute_section_text",
    ("GET", "/api/v1/us/statutes/section/{act_id}/dossier"): "get_section_dossier",
    (
        "GET",
        "/api/v1/us/statutes/section/{act_id}/cross-state",
    ): "get_section_cross_state",
    ("GET", "/api/v1/us/statutes/section/{act_id}/changes"): "get_section_changes",
    ("POST", "/api/v1/us/cases/search"): "search_us_cases",
    ("GET", "/api/v1/us/cases/{case_id}/parentheticals"): "get_case_parentheticals",
    ("GET", "/api/v1/us/cases/{case_id}/statutes"): "get_case_statutes",
    ("GET", "/api/v1/us/courts"): "list_us_courts",
    ("GET", "/api/v1/us/session-laws/list"): "list_session_laws",
    ("POST", "/api/v1/us/session-laws/search"): "search_session_laws",
    ("GET", "/api/v1/us/session-laws/{session_law_id}/body"): "get_session_law_body",
    ("POST", "/api/v1/us/registers/search"): "search_state_registers",
    ("POST", "/api/v1/us/bills/search"): "search_us_bills",
    ("POST", "/api/v1/us/local-law/search"): "search_local_law",
    ("GET", "/api/v1/us/local-law/sections"): "get_local_law_sections",
    ("POST", "/api/v1/us/legislative-history/search"): "search_legislative_history",
    (
        "GET",
        "/api/v1/us/legislative-history/documents/{source}/{doc_id}",
    ): "get_legislative_history_document",
}

_US_TOOL_NAMES: frozenset[str] = frozenset(US_TOOL_ROUTES.values())

# ---------------------------------------------------------------------------
# India catalogue: an ALLOW-list too (2026-12-08)
# ---------------------------------------------------------------------------
# The same rule as the US one above, for the in-mcp origin: every India tool generated from the
# India document is named here, and anything else under `/api/v1/in/` is excluded. Before this
# India was a deny-list of 33 tools, and the India API consolidation of 2026-12-08 (deprecated
# routes now answer 410 with a `replacement`) would have left tools calling removed routes.
#
# Names are the ones the tools already had wherever the route survived, so a client that kept its
# tool list keeps working. A tool whose route was removed is answered with its replacement by
# `retired_tools.RETIRED_TOOLS_BY_CATALOGUE["IN"]`. Left out on purpose: the file routes (PDF,
# not JSON; see `_ROUTE_MAPS`), translation (a REST product), regulatory publications (reg-mcp),
# the pricing route (every tool description carries its own price line) and the tribunal benches
# list (bench names are in each matter record).
IN_TOOL_ROUTES: dict[tuple[str, str], str] = {
    # Acts
    ("POST", "/api/v1/in/acts/search"): "search_acts",
    ("GET", "/api/v1/in/acts/coverage"): "get_coverage",
    ("POST", "/api/v1/in/acts/resolve"): "resolve_india_citations",
    ("GET", "/api/v1/in/acts/{act_id}"): "india_act_record",
    ("GET", "/api/v1/in/acts/{act_id}/sections/{section_number}"): "get_act_section",
    ("GET", "/api/v1/in/acts/{act_id}/structure"): "get_act_structure",
    ("GET", "/api/v1/in/acts/{act_id}/definitions"): "india_act_definitions",
    ("GET", "/api/v1/in/acts/{act_id}/cited-by"): "india_act_cited_by",
    ("GET", "/api/v1/in/acts/{act_id}/subordinate"): "india_act_subordinate",
    (
        "GET",
        "/api/v1/in/acts/corresponding-provisions/{act_code}",
    ): "get_corresponding_provisions",
    ("GET", "/api/v1/in/changes"): "get_changes",
    # Case law
    ("GET", "/api/v1/in/cases/search"): "search_india_cases",
    ("GET", "/api/v1/in/cases/{caseId}"): "get_india_case",
    ("GET", "/api/v1/in/cases/{caseId}/similar"): "get_india_similar_cases",
    ("POST", "/api/v1/in/cases/resolve"): "resolve_india_cases",
    ("GET", "/api/v1/in/courts"): "list_india_courts",
    # Tribunals, regulators and boards
    ("GET", "/api/v1/in/tribunals/forums"): "list_india_tribunal_forums",
    ("GET", "/api/v1/in/tribunals/matters"): "list_india_tribunal_matters",
    ("GET", "/api/v1/in/tribunals/matters/{tribunal}/{matterId}"): "get_india_tribunal_matter",
    # Account
    ("GET", "/api/v1/in/credits/balance"): "get_india_credit_balance",
}

_IN_TOOL_NAMES: frozenset[str] = frozenset(IN_TOOL_ROUTES.values())

# GCC catalogue: an allow-list per country (2026-12-15), declared beside each country in
# `gcc.GCC_COUNTRIES` so adding a country is one row there. Same rule as the two above.
_GCC_TOOL_NAMES: frozenset[str] = frozenset(GCC_TOOL_ROUTES.values())

#: Every allow-list, for the name lookup: the documents never share a path.
_ALLOWED_TOOL_ROUTES: dict[tuple[str, str], str] = {
    **US_TOOL_ROUTES,
    **IN_TOOL_ROUTES,
    **GCC_TOOL_ROUTES,
}

#: The allow-listed tools whose input schemas `compact_us_schema` compacts (all of them).
_COMPACTED_TOOL_NAMES: frozenset[str] = _US_TOOL_NAMES | _IN_TOOL_NAMES | _GCC_TOOL_NAMES

#: The display name of each jurisdiction's server, shared by the stdio and hosted entry points.
SERVER_NAMES: dict[str, str] = {
    "US": "Vaquill AI US Law",
    "IN": "Vaquill AI India Law",
    "GCC": "Vaquill AI GCC Law",
}

# `(?:ae|sa|...)`: every GCC segment, live or reserved. See `gcc.GCC_SEGMENTS`.
_GCC_SEGMENT_ALTERNATION = "|".join(GCC_SEGMENTS)


def _route_pattern(path: str) -> str:
    """An anchored regex for one OpenAPI path TEMPLATE, each `{param}` any placeholder.

    FastMCP matches route maps against the document's template (`/in/acts/{act_id}`), not a
    concrete URL. A placeholder therefore matches only another `{...}` segment, never a literal
    one: `[^/]+` let `GET /in/acts/{act_id}` publish its literal sibling `GET /in/acts/resolve`
    (and `/in/cases/{caseId}` publish `/in/cases/resolve`) under their API operation names, past
    the allow-list (2026-12-08). The parameter name is not compared, so a rename upstream still
    matches.
    """
    return "^" + re.sub(r"\\\{[^}]+\\\}", r"\\{[^/}]+\\}", re.escape(path)) + "$"


def is_us_path(path: str) -> bool:
    """Whether a path belongs to the US document: not India's `/api/v1/in/` or a GCC country's."""
    return re.match(rf"^/api/v1/(?:in|{_GCC_SEGMENT_ALTERNATION})/", path) is None


_ROUTE_MAPS: list[RouteMap] = [
    *(
        RouteMap(methods=[method], pattern=_route_pattern(path), mcp_type=MCPType.TOOL)
        for (method, path) in (*US_TOOL_ROUTES, *IN_TOOL_ROUTES, *GCC_TOOL_ROUTES)
    ),
    # Everything else in the US document. The negative lookahead keeps the India and GCC
    # documents' routes out of this rule; they have their own catch-alls below.
    RouteMap(
        pattern=rf"^/api/v1/(?!(?:in|{_GCC_SEGMENT_ALTERNATION})/)",
        mcp_type=MCPType.EXCLUDE,
    ),
    # Everything else in the India document (2026-12-08; a deny-list before). What it holds back,
    # and why, so nobody re-adds one of these by accident:
    #
    # - Translation (`/in/translation/*`): a REST product, not a tool, a product decision of
    #   2026-11-26 (billed in pages in INR; its definitions were API documentation).
    # - The file routes (`/in/cases/{id}/file`, `/in/tribunals/matters/{t}/{id}/file`): they
    #   return application/pdf, and fastmcp's generated tool is JSON-only (`response.json()`
    #   raises UnicodeDecodeError on a PDF after the route has charged). `hasFile` stays on the
    #   records; the REST routes stay live.
    # - Regulatory publications (`/in/reg/*`): they belong to `reg-mcp.vaquill.ai` (owner
    #   decision 2026-11-26). reg-mcp HAND-WRITES its tools in regulatory.py, so no RouteMap
    #   reaches them; if it is ever converted to spec generation this rule must be re-checked.
    # - Any route the backend adds later: it needs a curated name and description and a line in
    #   `IN_TOOL_ROUTES` first, which is what stopped the US surface publishing raw API text.
    RouteMap(pattern=r"^/api/v1/in/", mcp_type=MCPType.EXCLUDE),
    # Everything else in a GCC country's document (2026-12-15): the pricing route (each tool
    # description carries its own price line), a later country's balance route (one shared
    # pool, published once as `get_credit_balance`) and any route the backend adds before it is
    # named in `gcc.GCC_COUNTRIES`. Reserved segments are covered before their country is live.
    RouteMap(pattern=rf"^/api/v1/(?:{_GCC_SEGMENT_ALTERNATION})/", mcp_type=MCPType.EXCLUDE),
]

_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "patch", "head", "options", "trace"})


def is_excluded_route(method: str, path: str) -> bool:
    """Whether the OpenAPI provider drops this route instead of publishing it.

    Mirrors FastMCP's own `_determine_route_type` exactly: the FIRST route map
    whose methods and pattern match decides, and `re.search` is the matcher.
    Kept beside `_ROUTE_MAPS` so every helper that enumerates tools from the
    document (names, costs, the alias stand-down) agrees with the provider
    about which operations exist, rather than each re-deriving it.
    """
    upper = method.upper()
    for route_map in _ROUTE_MAPS:
        if route_map.methods != "*" and upper not in route_map.methods:
            continue
        if route_map.tags:
            # No tag-scoped map exists; treat one as non-matching rather than
            # guess at the route's tags, which this helper is not given.
            continue
        if re.search(route_map.pattern, path):
            return route_map.mcp_type == MCPType.EXCLUDE
    return False


def is_deprecated_operation(op: dict) -> bool:
    """Whether the API marks this operation `deprecated: true` in its document.

    A deprecated operation is a REST alias kept so existing callers do not
    break, and it is never published as a tool. The backend sets the flag with
    FastAPI's `deprecated=True` on the route decorator, so retiring a tool is a
    backend change and needs no edit here. The India acts consolidation of
    2026-11-27 relies on this: `/acts/{id}/status` and `/acts/{id}/text` became
    `GET /acts/{id}`, the section `history` and `references` routes became
    `include=` on the section route, `/acts/filters` became
    `coverage?include=filters`, and each old route stayed in the API as a
    deprecated alias that the MCP catalogue drops.

    Only the literal boolean `true` counts, so a malformed document does not
    silently remove tools.
    """
    return op.get("deprecated") is True


def without_deprecated_operations(spec: dict) -> dict:
    """A copy of the OpenAPI document with every deprecated operation removed.

    The provider is handed this copy rather than the fetched document, because
    `HTTPRoute` does not carry the `deprecated` flag and no `RouteMap` can match
    on it. `_published_operations` applies the same predicate, so the names,
    costs and alias helpers agree with the provider even when they are given the
    raw document (as the committed-fixture tests do). A path left with no
    operation is dropped too. Components are untouched: removing an operation
    never breaks a `$ref` another operation holds.
    """
    paths: dict = {}
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            paths[path] = item
            continue
        kept = {
            key: value
            for key, value in item.items()
            if not (
                key.lower() in _HTTP_METHODS
                and isinstance(value, dict)
                and is_deprecated_operation(value)
            )
        }
        if any(key.lower() in _HTTP_METHODS for key in kept):
            paths[path] = kept
    return {**spec, "paths": paths}


def _published_operations(spec: dict) -> Iterator[tuple[str, str, dict]]:
    """(path, method, operation) for every operation the provider publishes."""
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method.lower() not in _HTTP_METHODS or not isinstance(op, dict):
                continue
            if is_excluded_route(method, path) or is_deprecated_operation(op):
                continue
            yield path, method, op


# ---------------------------------------------------------------------------
# Credit-cost injection
# ---------------------------------------------------------------------------
# Credit costs are NEVER hardcoded in descriptions.py. Instead they are fetched
# once at startup from the live API (the same CREDIT_PRICING source of truth the
# billing system uses) and appended to each tool description. This makes it
# structurally impossible for the advertised cost to drift from the real charge.
#
# The tool -> pricing-endpoint link is DERIVED from the OpenAPI path, never
# hand-maintained. The pricing matrix names an endpoint as the routable path
# with the version prefix and every path parameter removed, so the mapping is a
# pure function of the spec (`_pricing_endpoint_for_route`) and a tool cannot
# drift away from its price by being renamed, re-prefixed or moved.
#
# It used to be a hand-keyed dict, and that is exactly how this broke: the
# 2026-08 `/us` country-prefix migration moved every statutes price from
# `/statutes/search` to `/us/statutes/search`, the dict still said the old
# spelling, and `_build_tool_costs` silently matched nothing. Combined with the
# India-market exit retiring the ask/acts/research/citations tools the dict was
# mostly built around, the result was that EVERY tool shipped with no cost line
# at all -- a "cannot drift" mechanism that had quietly stopped running.
#
# `descriptions.py` still may not state a credit number; see the drift guard in
# tests/test_server.py.

_PATH_PARAM_RE = re.compile(r"/\{[^}]+\}")
_VERSION_PREFIX_RE = re.compile(r"^/api/v\d+")


def _pricing_endpoint_for_route(path: str) -> str:
    """The pricing-matrix `endpoint` string for an OpenAPI path.

    `/api/v1/us/statutes/section/{act_id}/body` -> `/us/statutes/section/body`.

    This mirrors, deliberately, the same normalization the web console applies
    in `frontend/src/lib/playground/cost-endpoint.ts`. Both sides join prices to
    routes this way; keep them in step.
    """
    return _PATH_PARAM_RE.sub("", _VERSION_PREFIX_RE.sub("", path)).rstrip("/")


def _fmt_credits(credits: float) -> str:
    """Render a credit count without a trailing '.0' for whole numbers."""
    return str(int(credits)) if float(credits).is_integer() else str(credits)


def _credit_noun(credits_str: str) -> str:
    """'credit' for exactly one, 'credits' otherwise."""
    return "credit" if credits_str == "1" else "credits"


def _short_label(operation: str) -> str:
    """Extract the disambiguating tier label from a pricing operation name.

    'Ask (Standard)' -> 'standard'; 'US Case Law Search (21-50 results)' ->
    '21-50 results'; 'US Statutes Search' -> '' (no tier to disambiguate).
    """
    start = operation.rfind("(")
    end = operation.rfind(")")
    if start != -1 and end > start:
        return operation[start + 1 : end].strip().lower()
    return ""


def _format_cost(entries: list[dict]) -> str:
    """Build a 'Cost: ...' sentence from the pricing entries for one tool.

    Single price -> 'Cost: 4 credits.' Multiple tiers -> each tier labelled,
    e.g. 'Cost: 2 credits (1-20 results), 4 credits (21-50 results).'

    A priced-at-zero endpoint renders 'Free.' rather than 'Cost: 0 credits.'
    Several endpoints are deliberately free (coverage discovery, the credit
    balance), and an agent choosing between tools benefits more from knowing
    one is free than from parsing a zero.
    """
    tiers: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        credits = _fmt_credits(entry["credits"])
        label = _short_label(entry.get("operation", ""))
        key = (credits, label)
        if key in seen:
            continue
        seen.add(key)
        tiers.append((credits, label))

    if not tiers:
        return ""
    if len(tiers) == 1:
        credits = tiers[0][0]
        if credits == "0":
            return "Free."
        return f"Cost: {credits} {_credit_noun(credits)}."
    rendered = ", ".join(
        f"{credits} {_credit_noun(credits)} ({label})"
        if label
        else f"{credits} {_credit_noun(credits)}"
        for credits, label in tiers
    )
    return f"Cost: {rendered}."


def _build_tool_costs(spec: dict, cost_entries: list[dict]) -> dict[str, str]:
    """Map each MCP tool name to its injected 'Cost: ...' sentence.

    ``cost_entries`` is the ``costs`` array from the jurisdiction's own
    ``/api-credits/pricing/all`` (US: /api/v1/api-credits/pricing/all, India:
    /api/v1/in/api-credits/pricing/all).
    Both the tool name and the pricing endpoint are derived from the same
    OpenAPI operation, so they cannot fall out of step with each other.

    A tool whose route has no pricing row (``get_pricing``) or whose fetch
    failed is omitted, so it carries no cost line rather than a wrong one.
    """
    by_endpoint: dict[str, list[dict]] = {}
    for entry in cost_entries:
        endpoint = entry.get("endpoint")
        if endpoint:
            by_endpoint.setdefault(endpoint, []).append(entry)

    names = _derive_mcp_names(spec)
    tool_costs: dict[str, str] = {}
    # Excluded routes are skipped: a priced route the server does not publish
    # would otherwise leave a cost line keyed to a tool that does not exist.
    for path, _method, op in _published_operations(spec):
        matches = by_endpoint.get(_pricing_endpoint_for_route(path))
        if not matches:
            continue
        line = _format_cost(matches)
        if not line:
            continue
        op_id = op.get("operationId")
        if not op_id:
            continue
        # An explicit hand-set operation_id is not in `names` (it has no
        # `_api_v1_` marker); FastMCP uses it verbatim as the tool name.
        tool_costs[names.get(op_id, op_id)] = line
    return tool_costs


def hand_written_costs(cost_entries: list[dict]) -> dict[str, str]:
    """Cost lines for the hand-written US tools, from the pricing row of their route."""
    by_endpoint: dict[str, list[dict]] = {}
    for entry in cost_entries:
        if entry.get("endpoint"):
            by_endpoint.setdefault(entry["endpoint"], []).append(entry)
    out: dict[str, str] = {}
    for name, path in US_TOOL_PRICED_ROUTES.items():
        matches = by_endpoint.get(_pricing_endpoint_for_route(path))
        line = _format_cost(matches) if matches else ""
        if line:
            out[name] = line
    return out


def tool_price_map(spec: dict) -> Callable[[list[dict]], dict[str, str]]:
    """A function from a pricing matrix to each US tool's price, by tool name.

    `get_credit_usage` promises "the credit price of each tool" (the Harvey and
    Gemini listings repeat it). The raw matrix is 65 KB of per-endpoint prose;
    this keeps one short price per tool, built from the same rows and the same
    route-to-tool mapping that write each description's cost line, so the two
    cannot disagree.
    """

    def prices(entries: list[dict]) -> dict[str, str]:
        lines = {**_build_tool_costs(spec, entries), **hand_written_costs(entries)}
        out = {
            name: "free" if line == "Free." else line.removeprefix("Cost: ").rstrip(".")
            for name, line in lines.items()
        }
        out.update(_alias_prices(entries))
        return dict(sorted(out.items()))

    return prices


def _alias_prices(entries: list[dict]) -> dict[str, str]:
    """`search` and `fetch` (aliases.py) as the sum of the routes each one calls.

    `search` is one statutes search. `fetch` reads the section's metadata and its
    text, and first resolves the id when it is a citation. A route with tiered or
    missing pricing leaves the alias out rather than guessing.
    """
    single: dict[str, float] = {}
    tiered: set[str] = set()
    for entry in entries:
        endpoint = entry.get("endpoint")
        if not endpoint or not isinstance(entry.get("credits"), int | float):
            continue
        if endpoint in single and single[endpoint] != entry["credits"]:
            tiered.add(endpoint)
        single[endpoint] = float(entry["credits"])

    def credits(*routes: str) -> float | None:
        endpoints = [_pricing_endpoint_for_route(r) for r in routes]
        if any(e not in single or e in tiered for e in endpoints):
            return None
        return sum(single[e] for e in endpoints)

    def label(value: float) -> str:
        text = _fmt_credits(value)
        return f"{text} {_credit_noun(text)}"

    out: dict[str, str] = {}
    search = credits("/api/v1/us/statutes/search")
    if search is not None:
        out["search"] = label(search)
    fetch = credits(
        "/api/v1/us/statutes/section/{act_id}", "/api/v1/us/statutes/section/{act_id}/body"
    )
    resolve = credits("/api/v1/us/statutes/resolve")
    if fetch is not None:
        out["fetch"] = label(fetch) + (
            f" ({label(fetch + resolve)} with a citation)" if resolve else ""
        )
    return out


def _pricing_urls(base_url: str, jurisdiction: str, *, full: bool) -> tuple[str, ...]:
    """The pricing routes that belong to ONE jurisdiction, and only that one.

    US prices are read from `/api/v1/api-credits/pricing`, India prices from
    `/api/v1/in/api-credits/pricing`, and the GCC server reads one route per live
    country (`/api/v1/ae/api-credits/pricing`, ...), whose rows never overlap
    because each endpoint carries its country segment. Each route serves only its
    own country's rows, so a server never sees another jurisdiction's prices. No
    `region` query parameter is ever sent: the route is the jurisdiction. An
    unknown jurisdiction raises rather than defaulting to US, because a silent
    default is the exact mistake that labelled India tools with United States
    prices.
    """
    if jurisdiction == "US":
        prefixes: tuple[str, ...] = ("/api/v1",)
    elif jurisdiction == "IN":
        prefixes = ("/api/v1/in",)
    elif jurisdiction == "GCC":
        prefixes = tuple(country.pricing_prefix for country in GCC_COUNTRIES)
    else:
        raise ValueError(f"jurisdiction must be 'US', 'IN' or 'GCC', got {jurisdiction!r}")
    suffix = "/all" if full else ""
    return tuple(f"{base_url}{prefix}/api-credits/pricing{suffix}" for prefix in prefixes)


def _pricing_url(base_url: str, jurisdiction: str, *, full: bool) -> str:
    """The ONE pricing route of a single-document jurisdiction (US, IN)."""
    urls = _pricing_urls(base_url, jurisdiction, full=full)
    if len(urls) != 1:
        raise ValueError(f"jurisdiction {jurisdiction!r} has {len(urls)} pricing routes")
    return urls[0]


def _get_costs(url: str, headers: dict[str, str] | None = None) -> list[dict]:
    """The `costs` rows of one pricing route. Raises on any HTTP or JSON failure."""
    response = httpx2.get(url, headers=headers, timeout=15.0)
    response.raise_for_status()
    return response.json().get("costs", [])


def _fetch_public_costs(base_url: str, jurisdiction: str) -> list[dict]:
    """Fetch one jurisdiction's credit-cost matrix WITHOUT an API key.

    The remote server has no key at startup -- keys arrive per request -- so it
    cannot use the authenticated `/pricing/all` below. It does not need to:
    `PUBLIC_HIDDEN_CATEGORIES` is empty and is asserted empty by
    `test_all_matrix_equals_public_while_nothing_is_hidden` on the API side, so
    the public matrix and the full matrix are the same set for a jurisdiction.
    If that invariant ever breaks, this returns fewer rows and some tools lose a
    cost line; it cannot return a WRONG price, which is the failure that matters.

    🔴 `jurisdiction` is REQUIRED and selects the ROUTE: US reads
    `/api/v1/api-credits/pricing`, India reads `/api/v1/in/api-credits/pricing`.
    No cross-country `region` is ever sent, so a US server cannot see India
    prices and an India server cannot see US prices.
    """
    rows: list[dict] = []
    for url in _pricing_urls(base_url, jurisdiction, full=False):
        try:
            rows.extend(_get_costs(url))
        except (httpx2.HTTPError, ValueError) as exc:
            # One GCC country's price list failing leaves ITS tools without a cost line;
            # the other countries' rows are still right, so they are kept.
            logger.warning(
                "Could not fetch public credit pricing from %s; tool descriptions "
                "will omit those cost lines this session: %s",
                url,
                exc,
            )
    return rows


def _fetch_full_costs(base_url: str, api_key: str, jurisdiction: str) -> list[dict]:
    """Fetch one jurisdiction's full per-endpoint credit-cost matrix.

    Uses that jurisdiction's own authenticated `/pricing/all` (research:read
    scope), never the other country's. Best-effort: any failure returns an
    empty list, and tools then carry no cost line rather than a stale one.

    India and the GCC countries fall back to their own PUBLIC route when
    `/api-credits/pricing/all` fails for any reason (a 404 before the backend
    serves it, or any HTTP error). That is safe for the reason
    `_fetch_public_costs` gives: nothing is hidden, so the public and full
    matrices are the same set. The fallback never touches a US URL.
    """
    full_urls = _pricing_urls(base_url, jurisdiction, full=True)
    public_urls = _pricing_urls(base_url, jurisdiction, full=False)
    rows: list[dict] = []
    for url, public_url in zip(full_urls, public_urls, strict=True):
        try:
            rows.extend(_get_costs(url, headers={"Authorization": f"Bearer {api_key}"}))
            continue
        except (httpx2.HTTPError, ValueError) as exc:
            if jurisdiction == "US":
                logger.warning(
                    "Could not fetch credit pricing from %s; tool descriptions will "
                    "omit cost lines this session: %s",
                    url,
                    exc,
                )
                continue
            logger.info(
                "Full pricing at %s is unavailable (%s); reading the public route %s instead",
                url,
                exc,
                public_url,
            )
        try:
            rows.extend(_get_costs(public_url))
        except (httpx2.HTTPError, ValueError) as exc:
            logger.warning(
                "Could not fetch public credit pricing from %s; tool descriptions "
                "will omit those cost lines this session: %s",
                public_url,
                exc,
            )
    return rows


# ---------------------------------------------------------------------------
# Tool annotations (readOnlyHint / destructiveHint)
# ---------------------------------------------------------------------------
# Without these a client cannot tell a read from a write, so a user must either
# auto-approve everything including any delete or hand-approve every read.
#
# Every tool published today is a read. The last writes were the law-change
# alert tools (`create_watch`, `delete_watch` and friends), excluded from the
# catalogue on 2026-09-29. The classification below is KEPT anyway, because it
# is what makes the next non-GET route safe by default: without it a new write
# endpoint would arrive in the document and be published with whatever hints
# happened to be set, including none.
#
# WHY NOT JUST THE HTTP VERB. That was the obvious rule and it is wrong on this
# API. Three of the read tools are POST, because their input is too large for a
# query string:
#
#     POST /us/statutes/search      POST /us/statutes/sections
#     POST /us/statutes/resolve
#
# Deriving read-only from `method == "GET"` would mark all three as writes, and
# the most-used tool in the catalogue would lose auto-approval. Deriving it from
# `method != "GET"` being a write is equally wrong in the other direction.
#
# WHAT IS ACTUALLY DERIVABLE. Most of it:
#
#     GET              -> read
#     DELETE           -> write, destructive
#     PATCH / PUT      -> write, not destructive
#     POST with a 201  -> write, not destructive (it says it created something)
#
# POST without a 201 is genuinely ambiguous, and that ambiguity belongs to REST
# rather than to us. So it FAILS CLOSED: an unrecognized POST is treated as a
# write unless its path is on `_READ_ONLY_POSTS` below.
#
# That direction is the whole point. A stale allow-list costs a user one extra
# approval prompt on a read. The opposite default would auto-approve a write
# nobody classified. `test_every_post_route_is_classified` then makes even the
# cheap failure loud: a new POST that is neither 201 nor listed fails the suite
# until somebody decides which it is.

# Paths (path-parameters stripped, as `_pricing_endpoint_for_route` renders
# them) whose POST reads rather than writes. POST-as-query, never a mutation.
_READ_ONLY_POSTS: frozenset[str] = frozenset(
    {
        "/us/statutes/search",
        # Returns a COUNT for a scope and changes nothing. POST only because the
        # filter set is too large for a query string, the same reason /search is.
        # Absent here it fell to the write default, so a client that gates writes
        # asked for approval before counting rows.
        "/us/statutes/count",
        # The text-in counterpart of /resolve: extracts and resolves the
        # citations in a pasted document. The text is never stored.
        "/us/statutes/extract-citations",
        # Session laws, added 2026-10-05. POST-as-query keyword search (the batch
        # read moved to us_tools.py on 2026-12-07). Missing here, they shipped
        # with readOnlyHint false, because the fixture the classification
        # guard reads predated them.
        "/us/session-laws/search",
        # US case law, added 2026-11-21: POST-as-query, writes nothing. The resolve and
        # batch reads moved to hand-written tools (us_tools.py) on 2026-12-07.
        "/us/cases/search",
        # The 35-tool catalogue (2026-12-07) publishes four more POST-as-query searches.
        # They read and write nothing; absent here they shipped readOnlyHint false.
        "/us/bills/search",
        "/us/legislative-history/search",
        "/us/local-law/search",
        "/us/registers/search",
        "/in/acts/search",
        # POST-as-query: resolves a batch of citations and writes nothing.
        "/in/acts/resolve",
        # POST-as-query: the batch form of the case resolver. Absent here it fell to the
        # write default and shipped readOnlyHint false, because the fixture the guard
        # reads predated it.
        "/in/cases/resolve",
    }
    # The GCC countries' POST-as-query routes (legislation search and citation resolve).
    | GCC_READ_ONLY_POSTS
)

# POSTs that DO act but return 200 rather than 201, so the response-code rule
# cannot see them. EMPTY since 2026-09-29: its only entry was `/watches/test`,
# which sent a real signed delivery to a customer endpoint and left the MCP
# catalogue with the rest of the alert routes. The set stays, empty, because it
# is where the next such route has to be declared.
#
# The runtime does not consult this set -- fail-closed already treats these as
# writes -- and that is deliberate. It exists so the CLASSIFICATION is
# exhaustive: `test_every_post_route_is_classified` requires every published
# POST to be a 201, a listed read, or a listed write, so a new endpoint cannot
# arrive and quietly inherit a default nobody looked at.
_ACKNOWLEDGED_WRITE_POSTS: frozenset[str] = frozenset()

# `readOnlyHint` defaults to false and `destructiveHint` to TRUE in MCP, so a
# non-destructive write MUST say so explicitly or a client is entitled to treat
# a create as if it were a delete.
# snake_case because MCP SDK v2 (which fastmcp 4 depends on) renamed these
# fields; the camelCase spellings still work through a warning bridge. The WIRE
# format is unaffected and stays camelCase, as the MCP spec requires -- verified
# by `test_annotations_serialize_as_camel_case_on_the_wire`.
# `open_world_hint=False` on every tool, and it is a CLAIM about this server
# rather than a formality: each tool reads only inside Vaquill's own closed
# corpus and the caller's own account. Nothing reaches an open-ended external
# surface, so a client can reason about blast radius before calling.
#
# Emitted even though it is not MCP's default (the spec defaults it to TRUE, the
# cautious answer) because the honest value here is the narrower one. Directory
# clients that vet a server also expect all three hints present rather than
# inferred, and two of the three were already set, so leaving this one to its
# default understated the server on the one field it gets wrong by default.
# `destructive_hint=False` is EXPLICIT, not redundant. An unset hint is
# omitted from the wire payload entirely, and a client cannot tell "unset"
# from "checked, and false". The ChatGPT Apps review treats a missing or
# null hint as a submission blocker rather than a default, so all three are
# always emitted. Measured 2026-09-19: 22 of 27 tools were shipping with no
# destructiveHint at all.
_READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, open_world_hint=False
)
_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, open_world_hint=False
)
_DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, open_world_hint=False
)


def _is_read_only(route: HTTPRoute) -> bool:
    """Whether this route only reads. See the note above for why not the verb."""
    method = route.method.upper()
    if method == "GET":
        return True
    if method != "POST":
        return False
    if "201" in {str(code) for code in (route.responses or {})}:
        return False
    return _pricing_endpoint_for_route(route.path) in _READ_ONLY_POSTS


def _annotations_for(route: HTTPRoute, name: str | None = None) -> ToolAnnotations:
    """Derive the MCP tool annotations for one route.

    🔴 `title` goes HERE, inside the annotations, and not only on the tool's own
    `title` field. Both exist in the schema and they are not interchangeable:
    the Anthropic connector directory reads `annotations.title` and reports
    "Missing annotations: title" when only the top-level one is set, then falls
    back to a name-derived label. Measured 2026-09-08 against the live server,
    which was serving `Tool.title = "Credit Pricing"` while the submission
    portal displayed "Get Pricing" and flagged all 25 tools.

    Setting only `annotations.title` would be the mirror mistake for clients
    that read the newer top-level field, so `_customize_component` writes both.
    """
    if _is_read_only(route):
        base = _READ_ONLY
    elif route.method.upper() == "DELETE":
        base = _DESTRUCTIVE
    else:
        base = _WRITE
    title = TOOL_TITLES.get(name or "")
    return base.model_copy(update={"title": title}) if title else base


# ---------------------------------------------------------------------------
# Component customization
# ---------------------------------------------------------------------------


# Input parameters that exist only for a feature switched off in production (the citator and the
# status flags). The API publishes them ahead of what it serves and refuses a value with a 422,
# so a model has no reason to see them. Hidden from the published schema only: the route still
# accepts them. Safe against any document: a name the schema does not carry is skipped, so this
# is correct before and after the backend stops publishing them. Restore an entry's parameters by
# deleting it when the feature is switched on.
_HIDDEN_PARAMS: dict[str, frozenset[str]] = {
    "resolve_case_citations": frozenset({"includeStatus"}),
    "get_case_citations": frozenset({"category", "treatment"}),
    "get_opinion_citations": frozenset({"category", "treatment"}),
}


# Hidden on EVERY tool. `Idempotency-Key` is owned by the server, never the model: the backend's
# schema example is a fixed UUID that clients copy verbatim, so one key reached 28 different
# tools and every call after the first got a 422 (2026-11-16). The hosted transport sends its own
# fresh key per call (`remote._RetryTransport`). The local stdio client sends none, because it
# never retries (see the client built in `create_server`).
_ALWAYS_HIDDEN_PARAMS: frozenset[str] = frozenset({"Idempotency-Key"})


def _hide_params(tool_name: str, schema: dict) -> dict:
    """The input schema without the parameters hidden for this tool (and for all tools)."""
    hidden = _ALWAYS_HIDDEN_PARAMS | _HIDDEN_PARAMS.get(tool_name, frozenset())
    properties = schema.get("properties")
    if not hidden or not isinstance(properties, dict):
        return schema
    out = {**schema, "properties": {k: v for k, v in properties.items() if k not in hidden}}
    required = schema.get("required")
    if isinstance(required, list):
        out["required"] = [name for name in required if name not in hidden]
    return out


def _make_customize_component(tool_costs: dict[str, str]):
    """Build the FastMCP ``mcp_component_fn`` bound to a live cost map."""

    def _customize_component(
        route: HTTPRoute,
        component: OpenAPITool | OpenAPIResource | OpenAPIResourceTemplate,
    ) -> None:
        """Rewrite auto-generated descriptions to be concise and LLM-friendly,
        and append the live per-call credit cost.

        The OpenAPI spec descriptions are multi-paragraph markdown with tables,
        code examples, and SSE documentation -- far too verbose for an LLM tool
        description. We replace them with focused 50-100 word descriptions that
        tell the LLM WHEN to use the tool and WHAT it returns, then append the
        credit cost fetched from the live API at startup.

        Note: This callback mutates ``component`` in-place as required by
        FastMCP's ``mcp_component_fn`` contract.
        """
        if component.name in TOOL_DESCRIPTIONS:
            description = TOOL_DESCRIPTIONS[component.name]
            cost_line = tool_costs.get(component.name)
            if cost_line and cost_line not in description:
                description = f"{description} {cost_line}"
            component.description = description

        # A title is REQUIRED by the Anthropic connector directory and is what a
        # client shows in its tool list. Set before the OpenAPITool branch so a
        # resource gets one too.
        title = TOOL_TITLES.get(component.name)
        if title:
            component.title = title

        if isinstance(component, OpenAPITool):
            # The input schema, not the description, is where this catalogue's
            # tokens actually are: 86% of it against 12.8% for descriptions.
            # `slim_input_schema` is a pure function and returns a new schema, so
            # the in-place assignment here is the only mutation, as FastMCP's
            # contract requires. It rewrites annotations only; the arguments the
            # tool accepts are untouched, and `test_schema_slim.py` proves that
            # structurally against both published documents.
            component.parameters = _hide_params(
                component.name,
                slim_input_schema(component.name, component.parameters),
            )
            if component.name in _COMPACTED_TOOL_NAMES:
                component.parameters = compact_us_schema(
                    component.name, component.parameters
                )
            component.annotations = _annotations_for(route, component.name)

        # Tag all components for discoverability
        component.tags.add("legal-research")
        component.tags.add("vaquill")

    return _customize_component


# ---------------------------------------------------------------------------
# Spec fetching (with retry)
# ---------------------------------------------------------------------------

_MAX_RETRIES = 2


def _fetch_openapi_spec(base_url: str, jurisdiction: str | None = None) -> dict:
    """Fetch the OpenAPI document of a jurisdiction: one, or the GCC countries' merged.

    A jurisdiction built from several documents (GCC) fetches each and merges them with
    `gcc.merge_country_documents`. Any one failing fails the whole fetch, exactly as a single
    document failing does: a server missing a country would describe a region it does not serve.
    """
    jur = jurisdiction or get_jurisdiction()
    urls = get_spec_urls(base_url, jur)
    if jur != "GCC":
        return _fetch_one_document(urls[0])
    return merge_country_documents(
        [
            (country, _fetch_one_document(url))
            for country, url in zip(GCC_COUNTRIES, urls, strict=True)
        ]
    )


def _fetch_one_document(url: str) -> dict:
    """Fetch one OpenAPI document from the Vaquill API server.

    Retries up to 2 times with exponential backoff for transient network
    errors (connect failures, timeouts). This is intentionally synchronous
    because it runs during server initialization before the async event
    loop starts.

    Raises:
        httpx2.HTTPStatusError: If the API returns a non-2xx status.
        httpx2.ConnectError: If the API is unreachable after retries.
        httpx2.TimeoutException: If all attempts time out.
        ValueError: If the response is not valid JSON.
    """
    # The document, and therefore the entire tool catalogue, follows from the
    # jurisdiction. US derives from /external/openapi.json, India from
    # /in/openapi.json, the GCC from one document per country, and they are
    # disjoint, so a server cannot leak a tool from a jurisdiction it was not
    # configured for.
    last_error: Exception | None = None

    for attempt in range(_MAX_RETRIES + 1):
        try:
            response = httpx2.get(url, timeout=15.0)
            response.raise_for_status()
            try:
                return response.json()
            except ValueError as exc:
                raise ValueError(
                    f"Failed to parse OpenAPI spec from {url} -- "
                    f"expected JSON but got: {response.text[:200]}"
                ) from exc
        except (httpx2.ConnectError, httpx2.TimeoutException) as exc:
            last_error = exc
            if attempt < _MAX_RETRIES:
                delay = 2**attempt  # 1s, 2s
                logger.warning(
                    "OpenAPI spec fetch failed (attempt %d/%d), retrying in %ds: %s",
                    attempt + 1,
                    _MAX_RETRIES + 1,
                    delay,
                    exc,
                )
                time.sleep(delay)

    raise last_error  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Server factory
# ---------------------------------------------------------------------------


def create_server(jurisdiction: str | None = None) -> FastMCP:
    """Create and configure the Vaquill MCP server.

    Reads configuration from environment variables:
    - VAQUILL_API_KEY (required): API key for authentication
    - VAQUILL_BASE_URL (optional): API base URL (default: https://api.vaquill.ai)
    - VAQUILL_TIMEOUT (optional): Request timeout in seconds (default: 120)

    Returns:
        A configured FastMCP server ready to run.

    Raises:
        ValueError: If VAQUILL_API_KEY is not set.
        httpx2.HTTPError: If the OpenAPI spec cannot be fetched.
    """
    api_key = get_api_key()
    base_url = get_base_url()
    timeout = get_timeout()

    # Fetch OpenAPI spec from the live API for THIS server's jurisdiction.
    # An explicit argument (the `--jurisdiction` flag) beats the environment,
    # so a client config can select India without setting env vars at all.
    jurisdiction = jurisdiction or get_jurisdiction()
    # Deprecated aliases are dropped before anything reads the document, so the
    # provider, the names, the costs and the alias stand-down all see one list.
    openapi_spec = without_deprecated_operations(_fetch_openapi_spec(base_url, jurisdiction))

    # Fetch the live credit-cost matrix so each tool description carries an
    # accurate, never-drifting cost line (best-effort; empty on failure).
    cost_entries = _fetch_full_costs(base_url, api_key, jurisdiction)
    tool_costs = _build_tool_costs(openapi_spec, cost_entries)

    # Create authenticated HTTP client.
    # The auth header is set on the client so ALL requests carry it.
    # The pricing endpoint ignores the extra header (it's unauthenticated).
    # Timeout is generous (120s default) because /ask in deep mode can take 90s.
    user_agent = f"vaquill-mcp/{__version__}"
    client = httpx2.AsyncClient(
        base_url=base_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "User-Agent": user_agent,
        },
        # As on the remote server: name the MCP client on each outbound
        # request. One process serves one user here, but it still serves them
        # from whichever client they launched it in. See client_identity.py.
        event_hooks={"request": [make_client_stamp(user_agent)]},
        timeout=httpx2.Timeout(timeout, connect=10.0),
        # Parallel case-law searches on one key 429 at the backend; queue them here.
        transport=CaseSearchSerializingTransport(httpx2.AsyncHTTPTransport()),
        # This transport queues and never retries, so each charged POST is sent exactly
        # once and needs no `Idempotency-Key` (hidden from the model on every tool). If a
        # retry is ever added here, set one fresh key per request BEFORE its retry loop,
        # as `remote._RetryTransport` does, or a retried POST bills twice.
    )

    # Lifespan context manager to cleanly close the httpx client on shutdown.
    @contextlib.asynccontextmanager
    async def _lifespan(_server: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await client.aclose()

    # Build MCP server with lifespan for proper resource cleanup,
    # then add the OpenAPI provider for tool generation.
    # The name carries the jurisdiction so a user running both servers can
    # tell them apart in a client that lists them side by side.
    name = SERVER_NAMES.get(jurisdiction, f"Vaquill Legal Research ({jurisdiction})")
    protocol_settings.apply()
    mcp = FastMCP(
        name=name,
        version=__version__,
        instructions=instructions_for(jurisdiction),
        lifespan=_lifespan,
    )

    provider = OpenAPIProvider(
        openapi_spec=openapi_spec,
        client=client,
        mcp_names=_derive_mcp_names(openapi_spec),
        route_maps=_ROUTE_MAPS,
        mcp_component_fn=_make_customize_component(tool_costs),
        # Disable output validation. The live API is the source of truth.
        # Some fields (e.g., citation network treatmentType) can be null in
        # practice even though the OpenAPI enum doesn't declare it nullable.
        validate_output=False,
    )
    mcp.add_provider(provider)

    # Sorted `tools/list`, so the provider prompt-prefix cache survives. See
    # ordering.py: nothing sorted before this and the stability was accidental.
    # Outermost, so FailureAlerts still sees the raw ValidationError. See argument_errors.py.
    mcp.add_middleware(ReadableArgumentErrors())
    mcp.add_middleware(CredentialErrors(STDIO_TEXT))
    mcp.add_middleware(DeterministicToolOrder())
    mcp.add_middleware(CaseLawErrorGuidance())
    mcp.add_middleware(StaleNotice())
    # Registered LAST so it is the innermost layer: it rebuilds the result from its
    # structured content, which would drop a line StaleNotice appends to `content`.
    if jurisdiction == "US":
        # Opt-in response_format=concise, inside StaleNotice for the same reason.
        mcp.add_middleware(ConciseResults())
        mcp.add_middleware(CitationReadyResults())
    # Innermost of all: one log line per call, and it sees upstream errors unrewritten. It
    # leaves the result alone, so CitationReadyResults' rebuild is unaffected.
    mcp.add_middleware(ToolCallLog(mcp.name))

    # The generic search/fetch pair that research-style clients match on.
    # Additive: every typed tool above is untouched, and the aliases stand down
    # if the document ever publishes an operation of the same name. See
    # aliases.py.
    register_aliases(
        mcp,
        client,
        jurisdiction,
        base_url,
        published_tool_names(openapi_spec),
    )
    # The US tools that are not one route each (one-or-many reads, merged rulemaking,
    # citations of either kind, credit usage). See us_tools.py.
    if jurisdiction == "US":
        register_us_tools(
            mcp,
            client,
            published_tool_names(openapi_spec),
            hand_written_costs(cost_entries),
            price_map=tool_price_map(openapi_spec),
        )

    # The other two MCP primitives. `OpenAPIProvider` only ever emits tools, so
    # a server built purely from it publishes tools, 0 resources and 0
    # prompts -- which is what "thin wrapper" means in practice. Resources carry
    # the reference data and the corpus guide; prompts carry the workflows and
    # the traps. Neither rides in the per-turn tool budget.
    register_resources(mcp, client, jurisdiction)
    register_prompts(mcp, jurisdiction)

    return mcp
