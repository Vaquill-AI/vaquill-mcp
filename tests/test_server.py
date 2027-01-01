"""Tests for vaquill_mcp.server module."""

import pathlib
import re

import httpx  # respx builds mock RESPONSES from the old httpx types
import httpx2  # ...but the code under test raises and catches httpx2 ones
import pytest

from vaquill_mcp.descriptions import TOOL_DESCRIPTIONS
from vaquill_mcp.server import (
    _FUNC_OVERRIDES,
    _ROUTE_MAPS,
    US_TOOL_ROUTES,
    _build_tool_costs,
    _derive_mcp_names,
    _fetch_openapi_spec,
    _format_cost,
    _make_customize_component,
    _pricing_endpoint_for_route,
    create_server,
    is_excluded_route,
    published_tool_names,
)

# A synthetic OpenAPI spec exercising the real operationId shapes: FastAPI's
# verbose auto id, an explicit hand-set id, a cross-router collision, and the
# /us country-prefix migration.
_SAMPLE_SPEC = {
    "paths": {
        "/api/v1/us/statutes/coverage": {
            "get": {"operationId": "list_statutes_coverage_api_v1_us_statutes_coverage_get"}
        },
        "/api/v1/us/statutes/search": {
            "post": {"operationId": "search_statutes_api_v1_us_statutes_search_post"}
        },
        "/api/v1/us/statutes/resolve": {
            "get": {"operationId": "resolve_statute_citation"}  # explicit id, collision fix
        },
        "/api/v1/citations/resolve": {
            "get": {"operationId": "resolve_citation_api_v1_citations_resolve_get"}
        },
        "/api/v1/research/search": {
            "post": {"operationId": "external_search_api_v1_research_search_post"}
        },
    }
}

# A no-cost customizer for tests that only exercise description/tag rewriting.
_customize_component = _make_customize_component({})


# The production external surface, as operationId -> path. Mirrors
# GET https://api.vaquill.ai/external/openapi.json; refresh it when the API
# gains or loses an endpoint (the drift guards below will tell you).
def _load_prod_operations() -> dict[str, str]:
    """operationId -> path, READ FROM THE PUBLISHED DOCUMENT.

    This was a hand-written dict and it drifted, in both directions at once:
    it still listed `list_statutes_laws` (whose route is `include_in_schema=
    False` and so is not published) and had never gained
    `resolve_statute_citations_batch`. Both slipped through because the list
    was the thing every other check in this file measured against, so a
    mistake in it defined its own correctness.

    Regenerate `fixtures/openapi_us.json` from the backend when the published
    surface changes; see `test_derived_catalogue.py` for the command.
    """
    import json

    spec = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "openapi_us.json").read_text()
    )
    out: dict[str, str] = {}
    for path, item in spec["paths"].items():
        for op in item.values():
            if isinstance(op, dict) and (oid := op.get("operationId")):
                out[oid] = path
    return out


_PROD_OPERATIONS: dict[str, str] = _load_prod_operations()

def _prod_spec() -> dict:
    """The published US document itself, not a reconstruction of it.

    This used to rebuild a synthetic spec from `_PROD_OPERATIONS` plus a
    hand-kept `_METHOD_BY_OP`, and the reconstruction lost information: two
    operations share `/us/statutes/resolve` (GET resolve_statute_citation and
    POST resolve_statute_citations_batch), an operation missing from a hand-kept
    method map defaulted to "get", and the second one silently overwrote the
    first.
    Reading the real document removes both the second hand-kept list and the
    class of bug where the fixture disagrees with production.
    """
    import json

    return json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "openapi_us.json").read_text()
    )


def _production_tool_names() -> set[str]:
    """Tool names FastMCP will publish for the production spec.

    Routes `_ROUTE_MAPS` excludes (the law-change alert routes) are in the
    document but not in the catalogue, so they are not counted here.
    """
    return published_tool_names(_prod_spec())


def _india_tool_names() -> set[str]:
    """Tool names the India document publishes.

    Was `_remote_tool_names()`, which scraped `@mcp.tool` decorators out of
    remote.py. remote.py stopped declaring tools on 2026-09-01 and now derives
    them, so that regex matched nothing and every check built on it passed
    vacuously. The descriptions it was guarding are still real; they just come
    from the other jurisdiction's document now.
    """
    import json
    import pathlib

    spec = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "openapi_in.json").read_text()
    )
    return published_tool_names(spec)


def _gcc_tool_names() -> set[str]:
    """Tool names the GCC document publishes."""
    import json
    import pathlib

    spec = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "openapi_gcc.json").read_text()
    )
    return published_tool_names(spec)


# The production pricing matrix, as endpoint -> credits. Mirrors
# GET /api/v1/api-credits/pricing/all. Only the endpoint strings are
# load-bearing here; the numbers are illustrative and are NOT asserted against
# the backend (they are fetched live at runtime, which is the whole design).
_PROD_PRICING_ENDPOINTS = {
    "/us/statutes/search",
    "/us/statutes/section",
    "/us/statutes/sections",
    "/us/statutes/section/related",
    "/us/statutes/section/body",
    "/us/statutes/section/cited-by",
    "/us/statutes/section/definitions",
    "/us/statutes/section/cross-state",
    "/us/statutes/section/changes",
    "/us/statutes/resolve",
    "/us/statutes/divisions",
    "/us/statutes/coverage",
    "/us/statutes/laws",
    "/credits/balance",
    "/us/session-laws",
    "/us/session-laws/body",
    "/us/session-laws/list",
    "/us/session-laws/search",
    "/us/session-laws/batch",
    "/us/session-laws/changes",
    "/us/statutes/section/enactments",
    "/us/statutes/extract-citations",
    "/us/cases",
    "/us/cases/search",
    "/us/cases/resolve",
    "/us/cases/batch",
    "/us/cases/list",
    "/us/cases/citations",
    "/us/cases/parentheticals",
    "/us/opinions",
    "/us/opinions/batch",
    "/us/opinions/citations",
    "/us/courts",
    "/us/judges",
    "/us/dockets",
    "/us/dockets/list",
    "/us/dockets/entries",
}


class TestMCPNames:
    """Tool names are AUTO-DERIVED from the live OpenAPI, not hand-maintained."""

    def test_allow_listed_route_takes_its_catalogue_name(self) -> None:
        """A US route's tool name comes from US_TOOL_ROUTES, not from its operationId."""
        names = _derive_mcp_names(_SAMPLE_SPEC)
        assert (
            names["list_statutes_coverage_api_v1_us_statutes_coverage_get"]
            == "list_law_sources"
        )

    def test_no_verbose_suffix_leaks_into_names(self) -> None:
        for name in _derive_mcp_names(_SAMPLE_SPEC).values():
            assert "_api_v1_" not in name

    def test_semantic_override_applied(self) -> None:
        names = _derive_mcp_names(_SAMPLE_SPEC)
        assert names["search_statutes_api_v1_us_statutes_search_post"] == "search_us_statutes"
        # The `external_search` override went with the /research retirement, so
        # the operation now derives its name rather than being renamed.
        assert "search_legal_cases" not in names.values()

    def test_override_is_path_independent(self) -> None:
        """The /us country-prefix migration must not change tool names."""
        old = _derive_mcp_names(
            {
                "paths": {
                    "/api/v1/us/statutes/search": {
                        "post": {"operationId": "search_statutes_api_v1_statutes_search_post"}
                    }
                }
            }
        )
        new = _derive_mcp_names(
            {
                "paths": {
                    "/api/v1/us/statutes/search": {
                        "post": {"operationId": "search_statutes_api_v1_us_statutes_search_post"}
                    }
                }
            }
        )
        assert list(old.values()) == list(new.values()) == ["search_us_statutes"]

    def test_a_us_route_outside_the_allow_list_derives_no_name(self) -> None:
        """Only the allow-listed US routes are named; everything else is excluded."""
        names = _derive_mcp_names(_SAMPLE_SPEC)
        assert set(names.values()) <= set(US_TOOL_ROUTES.values()) | {
            n
            for n in names.values()
            if not n.startswith(("list_statutes", "resolve_statute"))
        }
        assert "resolve_statute_citation" not in names.values()

    def test_no_duplicate_names(self) -> None:
        names = _derive_mcp_names(_SAMPLE_SPEC)
        assert len(set(names.values())) == len(names)

    def test_semantic_overrides_are_clean(self) -> None:
        for func, name in _FUNC_OVERRIDES.items():
            assert func and name and "_api_v1_" not in name


class TestRouteExclusion:
    """Verify exactly the intended routes are excluded, and nothing else."""

    # The nine law-change alert operations, as (method, path). Written out on
    # purpose: the exclusion patterns are the thing under test, so deriving the
    # expectation from them would make this check agree with itself.
    _ALERT_ROUTES = {
        ("GET", "/api/v1/boards"),
        ("GET", "/api/v1/watches"),
        ("POST", "/api/v1/watches"),
        ("PATCH", "/api/v1/watches/{watch_id}"),
        ("DELETE", "/api/v1/watches/{watch_id}"),
        ("GET", "/api/v1/watches/{watch_id}/changes"),
        ("GET", "/api/v1/watches/{watch_id}/changes/{change_id}/diff"),
        ("GET", "/api/v1/watches/{watch_id}/deliveries"),
        ("POST", "/api/v1/watches/{watch_id}/test"),
    }

    # The case-law routes the catalogue drops, a product decision (2026-11-21) like
    # the alerts and not a technical limit. A single court by id (the list tool
    # returns every court record and filters), the change feed, oral arguments and
    # judges' disclosure reports. Written out, not derived, for the same reason as
    # the alerts.
    _CASE_LAW_EXCLUDED_ROUTES = {
        ("GET", "/api/v1/us/courts/{court_id}"),
        ("GET", "/api/v1/us/cases/changes"),
        ("GET", "/api/v1/us/oral-arguments/list"),
        ("GET", "/api/v1/us/oral-arguments/{argument_id}"),
        ("GET", "/api/v1/us/judges/{judge_id}/disclosures"),
    }

    # Docket entries are not held, so the backend unmounted the route (2026-11-22). The
    # exclusion must hold whether or not the fixture still carries it, so this set is
    # asserted directly and is never required to be in the document.
    _UNHELD_ROUTES = {("GET", "/api/v1/us/dockets/{docket_id}/entries")}

    # Keyless agent signup is how an agent gets a key, so never a tool.
    _AGENT_ROUTES = {
        ("POST", "/api/v1/agent/signup"),
        ("POST", "/api/v1/agent/verify"),
        ("POST", "/api/v1/agent/token"),
    }

    @staticmethod
    def _routes(jurisdiction: str) -> set[tuple[str, str]]:
        import json

        spec = json.loads(
            (
                pathlib.Path(__file__).parent
                / "fixtures"
                / f"openapi_{jurisdiction.lower()}.json"
            ).read_text()
        )
        return {
            (method.upper(), path)
            for path, item in spec["paths"].items()
            for method, op in item.items()
            if isinstance(op, dict) and op.get("operationId")
        }

    def test_ask_routes_excluded(self) -> None:
        assert is_excluded_route("POST", "/api/v1/ask/stream")
        assert is_excluded_route("POST", "/api/v1/ask")

    def test_agent_and_alert_routes_excluded(self) -> None:
        # Keyless key-acquisition routes: an MCP session already holds a key.
        for method, path in self._AGENT_ROUTES | self._ALERT_ROUTES:
            assert is_excluded_route(method, path), (method, path)
        assert is_excluded_route("POST", "/api/v1/agent/x402/credits")
        assert is_excluded_route("GET", "/api/v1/agent/keys")

    def test_route_maps_publish_the_allow_list_then_exclude(self) -> None:
        """TOOL maps come first and are exactly the allow-list; every later map excludes."""
        from fastmcp.server.providers.openapi import MCPType

        from vaquill_mcp.gcc import GCC_TOOL_ROUTES
        from vaquill_mcp.server import IN_TOOL_ROUTES

        tools = [m for m in _ROUTE_MAPS if m.mcp_type == MCPType.TOOL]
        assert len(tools) == len(US_TOOL_ROUTES) + len(IN_TOOL_ROUTES) + len(GCC_TOOL_ROUTES)
        assert _ROUTE_MAPS[: len(tools)] == tools
        for route_map in _ROUTE_MAPS[len(tools) :]:
            assert route_map.mcp_type == MCPType.EXCLUDE
            assert route_map.methods == "*"
            assert not route_map.tags

    def test_us_published_routes_are_exactly_the_allow_list(self) -> None:
        """Both directions against the real document: every allow-listed route exists and
        is published, and no other US route is."""
        routes = self._routes("US")
        allowed = set(US_TOOL_ROUTES)
        assert allowed <= routes, (
            f"allow-listed routes missing from the document: {sorted(allowed - routes)}"
        )
        published = {r for r in routes if not is_excluded_route(*r)}
        assert published == allowed, sorted(published ^ allowed)
        assert len(set(US_TOOL_ROUTES.values())) == len(US_TOOL_ROUTES)

    def test_a_new_us_route_is_excluded_by_default(self) -> None:
        """A route the backend adds is not published until someone allow-lists it."""
        for method, path in (
            ("GET", "/api/v1/us/cases/list"),
            ("GET", "/api/v1/us/judges"),
            ("GET", "/api/v1/us/statutes/new-thing"),
            ("POST", "/api/v1/us/whatever/search"),
            ("GET", "/api/v1/citations/resolve"),
        ):
            assert is_excluded_route(method, path), path

    def test_allow_list_patterns_are_anchored(self) -> None:
        """An allow-listed path does not publish its neighbours or longer paths."""
        assert not is_excluded_route("POST", "/api/v1/us/statutes/search")
        assert not is_excluded_route(
            "GET", "/api/v1/us/statutes/section/{act_id}/changes"
        )
        for method, path in (
            ("POST", "/api/v1/us/statutes/searchx"),
            ("POST", "/api/v1/us/statutes/search/extra"),
            ("GET", "/api/v1/us/statutes/search"),
            ("GET", "/api/v1/us/statutes/section/{act_id}/changes/x"),
        ):
            assert is_excluded_route(method, path), (method, path)

    def test_india_published_routes_are_exactly_the_allow_list(self) -> None:
        """Both directions against the real India document (0.9.0): every allow-listed
        route exists and is published, and nothing else is. Translation, regulatory
        publications, file routes (PDF bodies through a JSON-only tool path), pricing
        and bench lookups all fall to the India catch-all."""
        from vaquill_mcp.server import IN_TOOL_ROUTES

        routes = self._routes("IN")
        allowed = set(IN_TOOL_ROUTES)
        assert allowed <= routes, (
            f"allow-listed routes missing from the document: {sorted(allowed - routes)}"
        )
        published = {r for r in routes if not is_excluded_route(*r)}
        assert published == allowed, sorted(published ^ allowed)
        assert len(set(IN_TOOL_ROUTES.values())) == len(IN_TOOL_ROUTES)
        excluded = routes - published
        # Anti-vacuous: the live document is what makes these non-empty.
        assert any(p.startswith("/api/v1/in/translation") for _, p in excluded)
        assert any(p.startswith("/api/v1/in/reg") for _, p in excluded)
        assert any(p.endswith("/file") for _, p in excluded)

    def test_a_path_placeholder_never_matches_a_literal_sibling(self) -> None:
        """`GET /in/acts/{act_id}` once published `GET /in/acts/resolve` (and `/in/cases/{caseId}`
        published `/in/cases/resolve`) under raw API names, past the allow-list, because the
        placeholder pattern matched any segment. Route maps see the TEMPLATE, so a placeholder
        must match only another placeholder (2026-12-08)."""
        assert not is_excluded_route("GET", "/api/v1/in/acts/{act_id}")
        assert not is_excluded_route("GET", "/api/v1/in/acts/{id}")
        assert is_excluded_route("GET", "/api/v1/in/acts/resolve")
        assert is_excluded_route("GET", "/api/v1/in/cases/resolve")
        assert not is_excluded_route("POST", "/api/v1/in/acts/resolve")

    def test_the_india_file_routes_are_not_tools_and_their_neighbours_are(self) -> None:
        """A PDF body through fastmcp's OpenAPITool raises UnicodeDecodeError, which its
        `except json.JSONDecodeError` does not catch, after the route has charged."""
        names = _india_tool_names()
        for gone in (
            "get_india_case_file",
            "get_india_tribunal_matter_file",
            "get_india_tribunal_order_file",
        ):
            assert gone not in names, gone
        for kept in ("get_india_case", "get_india_tribunal_matter"):
            assert kept in names, kept


class TestDescriptions:
    """Verify all mapped tools have custom descriptions."""

    def test_all_tools_have_descriptions(self) -> None:
        # The US catalogue names its tools from US_TOOL_ROUTES (2026-12-07), so only the
        # renames that still reach a published tool are checked here.
        for tool_name in set(_FUNC_OVERRIDES.values()) & _production_tool_names():
            assert tool_name in TOOL_DESCRIPTIONS, (
                f"Tool '{tool_name}' is missing a description in descriptions.py"
            )

    def test_every_production_tool_has_a_description(self) -> None:
        """The real surface, not just the handful of semantic renames.

        The old version of this test walked ``_FUNC_OVERRIDES.values()``, which
        is five entries, so fifteen real tools could ship with the raw
        multi-paragraph OpenAPI description and nothing failed.
        """
        for name in sorted(_production_tool_names()):
            assert name in TOOL_DESCRIPTIONS, (
                f"Tool '{name}' exists in the API but has no description in "
                f"descriptions.py, so it ships the verbose OpenAPI prose"
            )

    def test_no_description_is_for_a_retired_tool(self) -> None:
        """A description for a route that no longer exists is dead weight.

        Every key must be reachable either from the OpenAPI surface (the stdio
        server) or from a hand-declared tool in remote.py (the hosted server).
        """
        known = _production_tool_names() | _india_tool_names() | _gcc_tool_names()
        orphans = sorted(set(TOOL_DESCRIPTIONS) - known)
        assert not orphans, (
            f"descriptions.py describes tools that no longer exist: {orphans}"
        )

    def test_only_india_tools_claim_india_coverage(self) -> None:
        """A description may mention India only if it describes an India tool.

        This used to forbid the word outright, which was right while the India
        corpus was retired and every mention was a stale claim. India came back
        on 2026-09-01 with its own document, so the rule inverts rather than
        disappears: the failure worth catching now is a US tool advertising a
        corpus its jurisdiction cannot reach.
        """
        india_tools = _india_tool_names()
        for name, desc in TOOL_DESCRIPTIONS.items():
            if "india" in desc.lower():
                assert name in india_tools, (
                    f"Description for '{name}' claims India coverage, but it is "
                    "not a tool the India document publishes"
                )

    def test_descriptions_are_concise(self) -> None:
        """Descriptions should be under 500 characters for efficient LLM context."""
        for name, desc in TOOL_DESCRIPTIONS.items():
            assert len(desc) < 500, (
                f"Description for '{name}' is {len(desc)} chars (max 500)"
            )

    def test_descriptions_are_non_empty(self) -> None:
        for name, desc in TOOL_DESCRIPTIONS.items():
            assert len(desc) > 20, f"Description for '{name}' is too short"

    def test_no_orphan_descriptions(self) -> None:
        """Every custom description keys a clean tool name (no verbose suffix)."""
        for desc_name in TOOL_DESCRIPTIONS:
            assert desc_name and "_api_v1_" not in desc_name, (
                f"Description key '{desc_name}' is not a clean tool name"
            )


class TestCustomizeComponent:
    """Verify the mcp_component_fn callback works correctly."""

    def test_overrides_description(self) -> None:
        """Component description should be replaced with our custom one."""

        class MockComponent:
            name = "search_us_statutes"
            description = "Original very long OpenAPI description..."

            def __init__(self):
                self.tags: set[str] = set()

        component = MockComponent()
        _customize_component(None, component)  # type: ignore[arg-type]

        assert component.description == TOOL_DESCRIPTIONS["search_us_statutes"]
        assert "legal-research" in component.tags
        assert "vaquill" in component.tags

    def test_unknown_tool_keeps_original_description(self) -> None:
        """Tools not in our descriptions dict keep their original description."""

        class MockComponent:
            name = "unknown_tool"
            description = "Original description"

            def __init__(self):
                self.tags: set[str] = set()

        component = MockComponent()
        _customize_component(None, component)  # type: ignore[arg-type]

        assert component.description == "Original description"
        assert "legal-research" in component.tags

    def test_adds_both_tags(self) -> None:
        """Both 'legal-research' and 'vaquill' tags should always be added."""

        class MockComponent:
            name = "get_pricing"
            description = "original"

            def __init__(self):
                self.tags: set[str] = set()

        component = MockComponent()
        _customize_component(None, component)  # type: ignore[arg-type]
        assert component.tags == {"legal-research", "vaquill"}


class TestCostInjection:
    """Verify credit costs are injected from the live API, never hardcoded."""

    def test_descriptions_have_no_hardcoded_credit_numbers(self) -> None:
        """No description may state a credit cost; costs are injected at boot.

        A hardcoded 'N credit(s)' string is exactly the drift bug this design
        removes: the number would go stale the next time backend pricing moves.

        get_pricing is exempt: its description states the fixed conversion peg
        ('1 credit = $0.005 USD'), which is a definitional rate, not a per-call
        cost that can drift.
        """
        for name, desc in TOOL_DESCRIPTIONS.items():
            if name == "get_pricing":
                continue
            assert not re.search(r"\d+\s*credit", desc, re.IGNORECASE), (
                f"Description for '{name}' hardcodes a credit cost; costs must "
                f"be injected from /api-credits/pricing/all, not written here"
            )

    def test_pricing_endpoint_derived_from_path(self) -> None:
        """The version prefix and every path parameter come off.

        These are the exact pairs the live API serves. Getting this wrong is
        silent: the cost line just never appears.
        """
        cases = {
            "/api/v1/us/statutes/search": "/us/statutes/search",
            "/api/v1/us/statutes/section/{act_id}": "/us/statutes/section",
            "/api/v1/us/statutes/section/{act_id}/body": "/us/statutes/section/body",
            "/api/v1/us/statutes/section/{act_id}/cited-by": "/us/statutes/section/cited-by",
            "/api/v1/us/statutes/section/{act_id}/changes": "/us/statutes/section/changes",
            "/api/v1/credits/balance": "/credits/balance",
            # The real route is /{session_law_id}/versions; the pricing row is
            # /us/session-laws/versions (path parameter stripped).
            "/api/v1/us/session-laws/{session_law_id}/versions": (
                "/us/session-laws/versions"
            ),
            "/api/v1/in/acts/{act_id}/sections/{section_number}/body": (
                "/in/acts/sections/body"
            ),
        }
        for path, expected in cases.items():
            assert _pricing_endpoint_for_route(path) == expected

    def test_every_priced_production_route_gets_a_cost_line(self) -> None:
        """The guard that would have caught the /us country-prefix break.

        For months every tool shipped with NO cost line: the hand-keyed map
        still said `/statutes/search` after pricing moved to
        `/us/statutes/search`, and a miss is silent by design. Deriving the
        endpoint from the path makes that impossible, and this asserts it.
        """
        spec = _prod_spec()
        entries = [
            {"endpoint": e, "operation": "X", "credits": 4, "regions": ["US"]}
            for e in _PROD_PRICING_ENDPOINTS
        ]
        costs = _build_tool_costs(spec, entries)

        priced_tools = {
            name
            for op_id, path in _PROD_OPERATIONS.items()
            if _pricing_endpoint_for_route(path) in _PROD_PRICING_ENDPOINTS
            for name in [_derive_mcp_names(spec).get(op_id, op_id)]
        } & _production_tool_names()
        missing = sorted(priced_tools - set(costs))
        assert not missing, f"priced routes with no injected cost line: {missing}"

    def test_a_priced_route_the_server_does_not_publish_gets_no_cost_line(self) -> None:
        """The alert routes are still priced by the API but are not MCP tools.

        A cost line keyed to an excluded operation would be a description for a
        tool that does not exist, so the builder must skip it rather than emit
        one under the raw operationId.
        """
        spec = _prod_spec()
        excluded_ops = {
            op_id
            for op_id, path in _PROD_OPERATIONS.items()
            for method, op in spec["paths"][path].items()
            if isinstance(op, dict)
            and op.get("operationId") == op_id
            and is_excluded_route(method, path)
        }
        assert excluded_ops, "the fixture no longer carries an excluded route"
        # An excluded route can share its pricing row with a published one (the
        # court by id and the courts list are one row), and that row then
        # rightly prices the published tool. Only a row nothing published reads
        # can prove the builder skips excluded operations.
        published_endpoints = {
            _pricing_endpoint_for_route(path)
            for op_id, path in _PROD_OPERATIONS.items()
            if op_id not in excluded_ops
        }
        excluded_ops = {
            op_id
            for op_id in excluded_ops
            if _pricing_endpoint_for_route(_PROD_OPERATIONS[op_id])
            not in published_endpoints
        }
        assert excluded_ops, "every excluded route shares a row with a published one"
        entries = [
            {
                "endpoint": _pricing_endpoint_for_route(_PROD_OPERATIONS[op_id]),
                "operation": "X",
                "credits": 4,
                "regions": ["US"],
            }
            for op_id in excluded_ops
        ]
        costs = _build_tool_costs(spec, entries)
        assert costs == {}, sorted(costs)

    def test_allow_listed_route_gets_its_cost(self) -> None:
        """A tool named by the US allow-list, not by its operationId, still gets its cost."""
        costs = _build_tool_costs(
            _prod_spec(),
            [
                {
                    "endpoint": "/us/statutes/extract-citations",
                    "operation": "Extract",
                    "credits": 2,
                    "regions": ["US"],
                }
            ],
        )
        assert costs["extract_citations"] == "Cost: 2 credits."

    def test_format_cost_single_tier(self) -> None:
        entries = [{"credits": 4, "operation": "US Statutes Search", "regions": ["US"]}]
        assert _format_cost(entries) == "Cost: 4 credits."

    def test_format_cost_multi_tier_labelled(self) -> None:
        entries = [
            {"credits": 15, "operation": "Ask (Standard)", "regions": ["US", "IN"]},
            {"credits": 30, "operation": "Ask (Deep)", "regions": ["US", "IN"]},
        ]
        assert _format_cost(entries) == (
            "Cost: 15 credits (standard), 30 credits (deep)."
        )

    def test_format_cost_renders_a_varying_price_as_a_range(self) -> None:
        # India case search is billed 1 credit to browse and 2 with `q`; the row says
        # credits=1, maximumCredits=2. Showing "1 credit" under-quoted every search.
        entries = [
            {"credits": 1, "maximumCredits": 2.0, "operation": "Indian Case Law Search"}
        ]
        assert _format_cost(entries) == "Cost: 1 to 2 credits."

    def test_format_cost_ignores_a_maximum_that_is_not_higher(self) -> None:
        entries = [{"credits": 2, "maximumCredits": 2, "operation": "X"}]
        assert _format_cost(entries) == "Cost: 2 credits."
        entries = [{"credits": 2, "maximumCredits": None, "operation": "X"}]
        assert _format_cost(entries) == "Cost: 2 credits."

    def test_format_cost_empty(self) -> None:
        assert _format_cost([]) == ""

    def test_build_tool_costs_maps_the_real_spellings(self) -> None:
        costs = _build_tool_costs(
            _prod_spec(),
            [
                {
                    "endpoint": "/us/statutes/search",
                    "operation": "US Statutes Search",
                    "credits": 4,
                    "regions": ["US"],
                },
                {
                    "endpoint": "/us/statutes/section/body",
                    "operation": "US Statute Section (Full Text)",
                    "credits": 6,
                    "regions": ["US"],
                },
            ],
        )
        assert costs["search_us_statutes"] == "Cost: 4 credits."
        assert costs["get_us_statute_section_text"] == "Cost: 6 credits."

    def test_build_tool_costs_ignores_a_stale_pricing_spelling(self) -> None:
        """The pre-/us spellings must resolve to nothing, not to a wrong tool."""
        costs = _build_tool_costs(
            _prod_spec(),
            [
                {
                    "endpoint": "/statutes/search",
                    "operation": "Old",
                    "credits": 99,
                    "regions": ["US"],
                }
            ],
        )
        assert costs == {}

    def test_build_tool_costs_empty_on_no_data(self) -> None:
        """A failed fetch (empty list) yields no cost lines, not wrong ones."""
        assert _build_tool_costs(_prod_spec(), []) == {}

    def test_free_endpoint_renders_as_free(self) -> None:
        assert _format_cost([{"credits": 0, "operation": "Coverage", "regions": ["US"]}]) == "Free."

    def test_injection_appends_cost_to_description(self) -> None:
        customize = _make_customize_component(
            {"search_us_statutes": "Cost: 4 credits."}
        )

        class MockComponent:
            name = "search_us_statutes"
            description = "orig"

            def __init__(self):
                self.tags: set[str] = set()

        component = MockComponent()
        customize(None, component)  # type: ignore[arg-type]
        assert component.description == (
            f"{TOOL_DESCRIPTIONS['search_us_statutes']} Cost: 4 credits."
        )


class TestFetchOpenAPISpec:
    """Verify OpenAPI spec fetching with retry logic."""

    def test_fetches_spec_successfully(self, respx_mock) -> None:
        """Should fetch and parse the OpenAPI JSON spec."""
        spec = {"openapi": "3.1.0", "info": {"title": "Test"}, "paths": {}}
        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            return_value=httpx.Response(200, json=spec)
        )

        result = _fetch_openapi_spec("https://api.vaquill.ai")
        assert result == spec

    def test_raises_on_http_error(self, respx_mock) -> None:
        """Should raise on non-2xx status (no retry for HTTP errors)."""
        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            return_value=httpx.Response(500, text="Internal Server Error")
        )

        with pytest.raises(httpx2.HTTPStatusError):
            _fetch_openapi_spec("https://api.vaquill.ai")

    def test_raises_on_connect_error_after_retries(self, respx_mock) -> None:
        """Should retry on ConnectError and raise after all attempts fail."""
        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            side_effect=httpx2.ConnectError("Connection refused")
        )

        with pytest.raises(httpx2.ConnectError):
            _fetch_openapi_spec("https://api.vaquill.ai")

    def test_raises_on_timeout_after_retries(self, respx_mock) -> None:
        """Should retry on TimeoutException and raise after all attempts fail."""
        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            side_effect=httpx2.ReadTimeout("Read timed out")
        )

        with pytest.raises(httpx2.TimeoutException):
            _fetch_openapi_spec("https://api.vaquill.ai")

    def test_raises_on_invalid_json(self, respx_mock) -> None:
        """Should raise ValueError when response is not valid JSON."""
        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            return_value=httpx.Response(200, text="<html>Not JSON</html>")
        )

        with pytest.raises(ValueError, match="Failed to parse OpenAPI spec"):
            _fetch_openapi_spec("https://api.vaquill.ai")

    def test_retries_on_transient_failure_then_succeeds(self, respx_mock) -> None:
        """Should succeed if a retry attempt works."""
        spec = {"openapi": "3.1.0", "info": {"title": "Test"}, "paths": {}}
        route = respx_mock.get("https://api.vaquill.ai/external/openapi.json")
        route.side_effect = [
            httpx2.ConnectError("Connection refused"),
            httpx.Response(200, json=spec),
        ]

        result = _fetch_openapi_spec("https://api.vaquill.ai")
        assert result == spec


class TestCreateServer:
    """Integration tests for the server factory."""

    def test_creates_server_with_correct_name(
        self, monkeypatch: pytest.MonkeyPatch, sample_openapi_spec: dict, respx_mock
    ) -> None:
        """Server should be created with the correct name and tools."""
        monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test123")
        monkeypatch.setenv("VAQUILL_BASE_URL", "https://api.vaquill.ai")

        respx_mock.get("https://api.vaquill.ai/external/openapi.json").mock(
            return_value=httpx.Response(200, json=sample_openapi_spec)
        )
        respx_mock.get(url__regex=r"https://api\.vaquill\.ai/api/v1(/in)?/api-credits/pricing/all$").mock(
            return_value=httpx.Response(200, json={"costs": []})
        )

        server = create_server()
        assert server.name == "Vaquill AI US Law"

    def test_raises_without_api_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should raise ValueError when API key is not set."""
        monkeypatch.delenv("VAQUILL_API_KEY", raising=False)

        with pytest.raises(ValueError, match="VAQUILL_API_KEY"):
            create_server()

    def test_raises_with_invalid_base_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should raise ValueError when base URL has invalid scheme."""
        monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test123")
        monkeypatch.setenv("VAQUILL_BASE_URL", "ftp://bad-scheme")

        with pytest.raises(ValueError, match="http:// or https://"):
            create_server()

    def test_raises_with_invalid_timeout(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should raise ValueError when timeout is not a valid number."""
        monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test123")
        monkeypatch.setenv("VAQUILL_TIMEOUT", "abc")

        with pytest.raises(ValueError, match="must be a number"):
            create_server()


class TestVersion:
    """Verify version is consistent and accessible."""

    def test_version_is_string(self) -> None:
        from vaquill_mcp import __version__

        assert isinstance(__version__, str)
        assert len(__version__) > 0

    def test_version_is_semver(self) -> None:
        from vaquill_mcp import __version__

        parts = __version__.split(".")
        assert len(parts) == 3
        assert all(part.isdigit() for part in parts)

    def test_public_api_exports(self) -> None:
        import vaquill_mcp

        assert hasattr(vaquill_mcp, "__version__")
        assert hasattr(vaquill_mcp, "create_server")
        assert callable(vaquill_mcp.create_server)


class TestMainEntryPoint:
    """Verify the __main__.py entry point."""

    def test_main_function_exists(self) -> None:
        from vaquill_mcp.__main__ import main

        assert callable(main)


class TestExtractCitationsDescription:
    def test_description_is_short_and_points_at_resolve(self) -> None:
        from vaquill_mcp.descriptions import TOOL_DESCRIPTIONS

        desc = TOOL_DESCRIPTIONS["extract_citations"]
        assert "resolve_citations" in desc
        assert not re.search(r"\d+\s*credit", desc, re.IGNORECASE)
        assert "India" not in desc


class TestSessionLawVersionsRouteIsPublished:
    def test_versions_route_exists_and_joins_a_price_endpoint(self) -> None:
        spec = _prod_spec()
        paths = set(spec["paths"])
        assert "/api/v1/us/session-laws/{session_law_id}/versions" in paths
        assert not any(p.endswith("/session-laws/versions") for p in paths)
