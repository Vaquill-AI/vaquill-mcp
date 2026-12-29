"""The US case-law (court opinions) tools.

Since the 35-tool catalogue (2026-12-07) five of them are generated from the allow-list in
`server.US_TOOL_ROUTES` and four are hand-written in `us_tools.py` (one-or-many reads, the
citation graph of a case or an opinion, oral arguments, and citations of either kind through
`resolve_citations`). What needs pinning here:

* the catalogue carries exactly these case-law tools, and the retired ones are gone;
* every tool is read-only;
* the guidance between tools names only tools that exist;
* a cost line is injected from the pricing matrix and none is written into a description;
* nothing a model reads names a data source, a third-party company or India, and no description
  claims a citator verdict the v1 routes do not carry.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
from unittest.mock import patch

import pytest

from vaquill_mcp import server as server_module

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

CASE_TOOLS = {
    "search_us_cases",
    "get_us_case",
    "get_us_opinion",
    "get_case_citations",
    "get_case_parentheticals",
    "get_case_statutes",
    "list_us_courts",
    "get_us_oral_argument",
}

# Names the case-law routes had before 2026-12-07, or would get by default. None is a tool:
# the one-or-many tools replaced the batch tools, `get_case_citations` covers opinions, and
# `resolve_citations` resolves case and statute citations together.
NOT_TOOLS = {
    "resolve_case_citations",
    "get_us_cases_batch",
    "list_us_cases",
    "get_us_opinions_batch",
    "get_opinion_citations",
    "get_us_judge",
    "list_us_judges",
    "list_us_dockets",
    "get_us_docket",
    "get_court",
    "get_us_court",
    "list_case_changes",
    "list_judge_disclosures",
    "get_case_treatment",
    "get_statute_cases",
    "get_us_docket_entries",
    "get_docket_entries",
}

# The pricing rows the backend publishes for the case-law routes, as endpoint strings. The numbers
# are placeholders: only the injection is under test, and the live matrix is the source of truth.
_PRICING = [
    {"endpoint": e, "operation": op, "credits": c, "regions": ["US"]}
    for e, op, c in (
        ("/us/cases/search", "US Case Law (Search)", 4),
        ("/us/cases", "US Case (Metadata)", 2),
        ("/us/cases/citations", "US Case (Citations)", 1),
        ("/us/cases/parentheticals", "US Case (Parentheticals)", 1),
        ("/us/cases/statutes", "US Case (Statutes)", 1),
        ("/us/opinions", "US Opinion (Full Text)", 6),
        ("/us/courts", "US Courts (Registry and Coverage)", 0),
        ("/us/oral-arguments", "US Oral Argument", 1),
    )
]

_FORBIDDEN_WORDS = (
    "courtlistener",
    "free law",
    "midpage",
    "westlaw",
    "lexis",
    "harvard",
    "india",
    "caselaw access",
)


def _spec() -> dict:
    return json.loads((_FIXTURES / "openapi_us.json").read_text())


def _built():
    """The tools a real US server publishes, with costs injected from `_PRICING`."""
    with (
        patch.dict(os.environ, {"VAQUILL_API_KEY": "vq_key_test"}),
        patch.object(server_module, "_fetch_openapi_spec", return_value=_spec()),
        patch.object(server_module, "_fetch_full_costs", return_value=_PRICING),
    ):
        server = server_module.create_server("US")
    return {t.name: t for t in asyncio.run(server._list_tools())}


@pytest.fixture(scope="module")
def tools():
    return _built()


def test_the_catalogue_carries_exactly_the_case_tools(tools) -> None:
    present = {n for n in tools if n in CASE_TOOLS}
    assert present == CASE_TOOLS, sorted(CASE_TOOLS - present)


def test_the_retired_names_are_not_tools(tools) -> None:
    """They stay live in the REST API: the catalogue a model chooses from stays small."""
    assert not NOT_TOOLS & set(tools), sorted(NOT_TOOLS & set(tools))
    assert "list_us_courts" in tools


def test_no_generic_handler_name_leaks_as_a_tool_name(tools) -> None:
    """The backend's handler names (`get_case`, `search_cases`) read as any lawsuit."""
    for raw in (
        "search_cases",
        "get_case",
        "get_opinion",
        "batch_cases",
        "list_courts",
        "get_judge",
        "list_cases",
        "list_judges",
        "batch_opinions",
    ):
        assert raw not in tools, f"{raw} should be renamed"


@pytest.mark.parametrize("name", sorted(CASE_TOOLS))
def test_every_case_tool_is_read_only(tools, name: str) -> None:
    ann = tools[name].to_mcp_tool(name=name).annotations
    assert ann is not None
    assert ann.read_only_hint is True, f"{name} would ask for write approval"
    assert ann.destructive_hint is False
    assert ann.open_world_hint is False
    assert ann.title, f"{name} has no annotations.title"


@pytest.mark.parametrize("name", sorted(CASE_TOOLS))
def test_every_case_tool_has_a_curated_title(tools, name: str) -> None:
    title = tools[name].title
    assert title
    assert not {"Us", "Api"} & set(title.split()), title


@pytest.mark.parametrize("name", sorted(CASE_TOOLS))
def test_a_cost_line_is_injected(tools, name: str) -> None:
    description = tools[name].description or ""
    # A free row renders as "Free.", every other as "Cost: N credits."
    assert re.search(r"Cost: [^.]*\d+ credits?\.$|Free\.$", description), description[
        -120:
    ]
    # Exactly one cost sentence: none written into the curated text as well.
    assert len(re.findall(r"\d+\s*credit", description, re.IGNORECASE)) <= 2, (
        description
    )


def test_the_courts_list_is_free(tools) -> None:
    assert (tools["list_us_courts"].description or "").endswith("Free.")
    assert "charged" not in tools["list_us_courts"].description.lower()


def test_the_four_post_routes_are_search_resolve_and_the_two_batches() -> None:
    posts = {
        path
        for path, item in _spec()["paths"].items()
        if "post" in item
        and re.match(r"/api/v1/us/(cases|opinions|courts|judges|dockets)", path)
    }
    assert posts == {
        "/api/v1/us/cases/search",
        "/api/v1/us/cases/resolve",
        "/api/v1/us/cases/batch",
        "/api/v1/us/opinions/batch",
    }


@pytest.mark.parametrize("name", sorted(CASE_TOOLS))
def test_guidance_names_only_tools_that_exist(tools, name: str) -> None:
    """A model told to call a tool that is not there stops, or guesses."""
    mentioned = set(
        re.findall(
            r"\b((?:search|get|list|resolve|extract)_[a-z_]+)\b",
            tools[name].description,
        )
    )
    unknown = sorted(m for m in mentioned if m not in tools)
    assert not unknown, f"{name} points at tools the server does not publish: {unknown}"


def test_the_hops_between_tools_are_stated(tools) -> None:
    """Resolve a citation first, then read the case; court ids come from the courts list."""
    d = {n: t.description for n, t in tools.items()}
    assert "resolve_citations" in d["search_us_cases"]
    assert "list_us_courts" in d["search_us_cases"]
    assert "get_us_opinion" in d["get_us_case"]
    assert "search_us_cases" in d["list_us_courts"]


def test_the_graph_tool_claims_no_verdict(tools) -> None:
    """The graph lists citations. It never claims a case is good law."""
    assert "good law" not in tools["get_case_citations"].description


def test_inputs_for_switched_off_features_are_not_published(tools) -> None:
    """A model must not see, pay for or be refused an input that is not served."""
    props = tools["get_case_citations"].parameters["properties"]
    assert "category" not in props and "treatment" not in props
    assert "direction" in props
    assert "citations" in tools["resolve_citations"].parameters["properties"]


def test_no_case_law_text_advertises_a_switched_off_feature(tools) -> None:
    for name in CASE_TOOLS:
        text = (tools[name].description + json.dumps(tools[name].parameters)).lower()
        for word in ("treatment", "citator", "includestatus", "docket_entries", "docket entries"):
            assert word not in text, (name, word)


@pytest.mark.parametrize("name", sorted(CASE_TOOLS))
def test_nothing_a_model_reads_names_a_source_or_a_third_party(tools, name: str) -> None:
    text = json.dumps(
        {
            "description": tools[name].description,
            "title": tools[name].title,
            "parameters": tools[name].parameters,
        }
    ).lower()
    for word in _FORBIDDEN_WORDS:
        assert word not in text, f"{name} mentions {word!r}"


def test_the_opinion_tool_exposes_both_formats(tools) -> None:
    props = tools["get_us_opinion"].parameters["properties"]
    assert set(props["format"]["enum"]) == {"html", "text"}


def test_search_exposes_the_filters_a_model_needs(tools) -> None:
    props = set(tools["search_us_cases"].parameters["properties"])
    assert {
        "query",
        "courtIds",
        "state",
        "dateFrom",
        "dateTo",
        "publicationStatus",
        "judgeId",
        "limit",
        "cursor",
    } <= props


def test_the_case_query_states_the_rules_the_api_refuses_on(tools) -> None:
    """2026-12-28: the curated text replaced the API's and dropped its limits, and agents
    learned the phrase limit and the joined-word rule only from a 422."""
    text = tools["search_us_cases"].parameters["properties"]["query"]["description"]
    assert "3 quoted phrases" in text
    assert "u.s.c" in text
