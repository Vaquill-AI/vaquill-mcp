"""The GCC origin: one MCP server over the Gulf Data API (2026-12-15).

WHAT IT SERVES
==============

The backend publishes the six Gulf Cooperation Council countries as ONE Data API: one document
(`/gcc/openapi.json`), one prefix (`/api/v1/gcc/*`), one price list
(`/api/v1/gcc/api-credits/pricing`), and a `country` filter (lower-case ISO codes `ae`, `sa`, `qa`,
`om`, `bh`, `kw`) on the routes that list or search. Customers buy the region, not one country,
so the MCP side is one server at `gcc-mcp.vaquill.ai` that derives from that one document exactly
as the US and India servers derive from theirs.

A country joins in the DATA, not here: all six are served since 2026-12-24, and `gcc_get_coverage`
says what each one has. Nothing in this package changes.

ADDING A TOOL
=============

Name the route in `GCC_TOOL_ROUTES` (a route not named is never a tool, as on the US and India
servers), then give it a curated description and title in `descriptions.GCC_CATALOGUE_*`.
"""

from __future__ import annotations

#: The country codes the backend's `country` filter accepts, in the order the coverage route
#: lists them: the six member states, then `gcc` for Gulf-wide instruments. Copy and tests read
#: this; the backend's 422 is the authority.
GCC_COUNTRY_CODES: tuple[str, ...] = ("ae", "sa", "qa", "om", "bh", "kw", "gcc")

#: Where every GCC route sits.
GCC_API_PREFIX = "/api/v1/gcc"

#: (method, path) -> tool name. The allow-list: a route not named here is never a tool. Each name
#: is the route's backend operation id, so the REST reference and the tool list read the same.
GCC_TOOL_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/gcc/resolve"): "gcc_resolve_citations",
    ("POST", "/api/v1/gcc/search"): "gcc_search",
    ("GET", "/api/v1/gcc/instruments"): "gcc_list_instruments",
    ("GET", "/api/v1/gcc/instruments/{instrumentId}"): "gcc_get_instrument",
    ("GET", "/api/v1/gcc/instruments/{instrumentId}/provisions"): "gcc_list_provisions",
    ("GET", "/api/v1/gcc/provisions/{provisionId}"): "gcc_get_provision",
    ("GET", "/api/v1/gcc/instruments/{instrumentId}/relations"): "gcc_list_relations",
    ("GET", "/api/v1/gcc/changes"): "gcc_list_changes",
    ("GET", "/api/v1/gcc/coverage"): "gcc_get_coverage",
    # The account balance: one pool shared by every Vaquill API, so it keeps the name it has on
    # every surface rather than a GCC one.
    ("GET", "/api/v1/gcc/credits/balance"): "get_credit_balance",
    # Left out on purpose: `GET /api/v1/gcc/api-credits/pricing`. Each tool description carries
    # its own price line, and the resource `vaquill://pricing` serves the whole table.
}

#: POST routes that only read (search and resolve), as `server._READ_ONLY_POSTS` spells them:
#: the version prefix removed.
GCC_READ_ONLY_POSTS: frozenset[str] = frozenset(
    path.removeprefix("/api/v1") for (method, path) in GCC_TOOL_ROUTES if method == "POST"
)
