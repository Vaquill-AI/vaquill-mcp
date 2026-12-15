"""The GCC origin: one MCP server over several per-country OpenAPI documents (2026-12-15).

WHY ONE SERVER FOR SEVERAL DOCUMENTS
====================================

The backend publishes one Data API per Gulf country, each with its own document, prefix and price
list: the UAE is `/ae/openapi.json`, `/api/v1/ae/*` and `/api/v1/ae/api-credits/pricing`, and
Saudi Arabia, Qatar, Oman, Bahrain and Kuwait are planned on the same pattern (`/sa/`, `/qa/` and
so on). Customers buy the region, not one country (the first one asked for the tax law of all
six), so the MCP side is one server at `gcc-mcp.vaquill.ai` whose catalogue is the union of the
live countries' documents.

Every other origin derives from exactly one document. This module is what lets the GCC one derive
from several without the rest of the package knowing: `merge_country_documents` turns the
per-country documents into one, and everything downstream (route maps, names, prices,
annotations) reads that one document as it reads the US or India one.

ADDING A COUNTRY
================

1. Its Data API is live and its document answers at `/<segment>/openapi.json`.
2. Add a `GccCountry` row to `GCC_COUNTRIES` with its allow-listed tools (name each route; a route
   not named is never a tool, as on the US and India servers).
3. Add a curated description and title for each tool in `descriptions.GCC_CATALOGUE_*`, and a
   committed fixture of its document for the tests.
4. Add its routes to the guide and the router sentence in `instructions.py`.

The account balance is ONE pool across every country and the US (measured 2026-12-15: the UAE and
US balance routes return the same number), so only the first country's balance route is a tool,
named `get_credit_balance`. A later country's balance route stays out of the catalogue.
"""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass, field

#: Every GCC country's URL segment, live or not. The US catch-all route map must never claim one
#: of these, and the GCC catch-all excludes every route under them that is not allow-listed. A
#: segment is reserved here before its country is live, so a backend that mounts `/api/v1/sa/`
#: early can never leak a Saudi route into the US catalogue.
GCC_SEGMENTS: tuple[str, ...] = ("ae", "sa", "qa", "om", "bh", "kw")


@dataclass(frozen=True)
class GccCountry:
    """One live GCC country Data API, and the tools the GCC server publishes from it."""

    #: ISO 3166 code, upper case (`AE`). Prefixes the country's schema names in the merged
    #: document, so two countries' `Legislation` schemas cannot collide.
    code: str
    #: The URL segment of its document and routes (`ae`).
    segment: str
    #: The country's name as customer copy writes it.
    name: str
    #: (method, path) -> tool name. The allow-list: a route not named here is never a tool.
    tools: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def spec_path(self) -> str:
        """The country's OpenAPI document, relative to the API base URL."""
        return f"/{self.segment}/openapi.json"

    @property
    def api_prefix(self) -> str:
        """The prefix every route of the country sits under."""
        return f"/api/v1/{self.segment}"

    @property
    def pricing_prefix(self) -> str:
        """Where the country's price list lives (`<prefix>/api-credits/pricing`)."""
        return self.api_prefix


UAE = GccCountry(
    code="AE",
    segment="ae",
    name="United Arab Emirates",
    tools={
        ("POST", "/api/v1/ae/legislation/search"): "search_uae_legislation",
        ("GET", "/api/v1/ae/legislation"): "list_uae_legislation",
        ("GET", "/api/v1/ae/legislation/{legislationId}"): "get_uae_legislation",
        ("GET", "/api/v1/ae/legislation/{legislationId}/provisions"): "list_uae_provisions",
        ("GET", "/api/v1/ae/provisions/{provisionId}"): "get_uae_provision",
        (
            "GET",
            "/api/v1/ae/legislation/{legislationId}/relations",
        ): "list_uae_related_legislation",
        ("POST", "/api/v1/ae/resolve"): "resolve_uae_citations",
        ("GET", "/api/v1/ae/coverage"): "get_uae_coverage",
        # The shared account balance. Named without the country: it is the same number on every
        # surface, and a later country's balance route is left out rather than published twice.
        ("GET", "/api/v1/ae/credits/balance"): "get_credit_balance",
        # Left out on purpose: `GET /api/v1/ae/api-credits/pricing` (each tool description
        # carries its own price line, as on the US and India servers).
    },
)

#: The live countries, in the order a reader meets them. A country joins when its Data API is
#: live in production; see "ADDING A COUNTRY" above.
GCC_COUNTRIES: tuple[GccCountry, ...] = (UAE,)

#: Every allow-listed GCC route, across the live countries.
GCC_TOOL_ROUTES: dict[tuple[str, str], str] = {
    route: name for country in GCC_COUNTRIES for route, name in country.tools.items()
}

#: POST routes that only read (search and resolve), as `server._READ_ONLY_POSTS` spells them:
#: the version prefix and every path parameter removed.
GCC_READ_ONLY_POSTS: frozenset[str] = frozenset(
    path.removeprefix("/api/v1")
    for (method, path) in GCC_TOOL_ROUTES
    if method == "POST"
)

# Component sections whose keys are referenced by `$ref` and therefore safe to rename. The
# security schemes are referenced by NAME from each operation's `security` list, not by `$ref`,
# so they are merged as they are (every country uses the same key forms).
_RENAMED_SECTIONS = (
    "schemas",
    "responses",
    "parameters",
    "examples",
    "requestBodies",
    "headers",
    "links",
    "callbacks",
    "pathItems",
)


def _rewrite_refs(node: object, renames: dict[str, str]) -> object:
    """`node` with every `$ref` in `renames` replaced. Never mutates its argument."""
    if isinstance(node, list):
        return [_rewrite_refs(v, renames) for v in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "$ref" and isinstance(value, str) and value in renames:
            out[key] = renames[value]
        else:
            out[key] = _rewrite_refs(value, renames)
    return out


def _prefixed(country: GccCountry, document: dict) -> dict:
    """One country's document with each component renamed `<CODE>_<name>` and refs following."""
    components = document.get("components") or {}
    renames: dict[str, str] = {}
    for section in _RENAMED_SECTIONS:
        for name in components.get(section) or {}:
            renames[f"#/components/{section}/{name}"] = (
                f"#/components/{section}/{country.code}_{name}"
            )
    rewritten = _rewrite_refs(copy.deepcopy(document), renames)
    assert isinstance(rewritten, dict)
    new_components = dict(rewritten.get("components") or {})
    for section in _RENAMED_SECTIONS:
        if section in new_components:
            new_components[section] = {
                f"{country.code}_{name}": value
                for name, value in new_components[section].items()
            }
    rewritten["components"] = new_components
    return rewritten


def merge_country_documents(documents: Sequence[tuple[GccCountry, dict]]) -> dict:
    """One OpenAPI document holding every live country's paths and components.

    Paths are taken as they are: each country's sit under its own `/api/v1/<segment>/` prefix,
    so they cannot collide, and a collision raises rather than letting one country's route
    silently replace another's. Component names are prefixed with the country code
    (`AE_Legislation`) and every `$ref` follows, so two countries may each publish a
    `Legislation` schema of a different shape. Security schemes and tags are unioned.
    """
    if not documents:
        raise ValueError("no GCC country document to merge")
    merged: dict = {
        "openapi": documents[0][1].get("openapi", "3.1.0"),
        "info": {
            "title": "Vaquill GCC API",
            "version": "+".join(
                f"{country.code}-{doc.get('info', {}).get('version', '')}"
                for country, doc in documents
            ),
        },
        "paths": {},
        "components": {},
    }
    tags: dict[str, dict] = {}
    for country, document in documents:
        prefixed = _prefixed(country, document)
        for path, item in (prefixed.get("paths") or {}).items():
            if not path.startswith(country.api_prefix + "/") and path != country.api_prefix:
                raise ValueError(
                    f"{country.code} document publishes {path!r} outside its own prefix "
                    f"{country.api_prefix!r}"
                )
            if path in merged["paths"]:
                raise ValueError(f"two GCC documents publish the path {path!r}")
            merged["paths"][path] = item
        for section, entries in (prefixed.get("components") or {}).items():
            target = merged["components"].setdefault(section, {})
            for name, value in (entries or {}).items():
                if name in target and target[name] != value:
                    raise ValueError(f"two GCC documents define components/{section}/{name}")
                target[name] = value
        for tag in prefixed.get("tags") or []:
            if isinstance(tag, dict) and tag.get("name"):
                tags.setdefault(tag["name"], tag)
        if "security" in prefixed and "security" not in merged:
            merged["security"] = prefixed["security"]
    if tags:
        merged["tags"] = list(tags.values())
    return merged
