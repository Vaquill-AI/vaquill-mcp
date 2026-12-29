"""The argument mistakes customers' agents made (2026-12-14 to 28) now succeed or say what to call."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from vaquill_mcp.argument_repairs import (
    MODE_LIMITS,
    ModelFriendlyArguments,
    next_step,
    normalise_pinpoint,
    repair,
)
from vaquill_mcp.server import error_hint_routes

_IN_SPEC = json.loads((Path(__file__).parent / "fixtures" / "openapi_in.json").read_text())


def test_mode_limits_match_what_the_india_api_publishes() -> None:
    params = _IN_SPEC["paths"]["/api/v1/in/cases/search"]["get"]["parameters"]
    text = next(p["description"] for p in params if p["name"] == "limit")
    assert [int(n) for n in re.findall(r"1 to (\d+)", text)] == list(MODE_LIMITS["search_india_cases"][1:])


@pytest.mark.parametrize(
    ("tool", "args", "limit"),
    [
        ("search_india_cases", {"q": "bail", "limit": 100}, 50),
        ("search_india_cases", {"limit": 100}, 100),
        ("search_acts", {"query": "bail", "limit": 80}, 50),
        ("anything", {"limit": 500}, 100),
    ],
)
def test_a_limit_above_the_cap_is_lowered_and_said(tool, args, limit) -> None:
    schema = {"properties": {"limit": {"maximum": 100}}}
    out, notes = repair(tool, args, schema)
    assert out["limit"] == limit
    assert bool(notes) == (limit != args["limit"])


@pytest.mark.parametrize(
    ("sent", "want"),
    [
        ("c", "(c)"),
        ("(c) (1)", "(c)(1)"),
        ("c(1)", "(c)(1)"),
        ("1983(b)(2)", "(b)(2)"),
        ("\u00a7 11-601(c)", "(c)"),
        ("d-1", "d-1"),
        ("subsection c", "subsection c"),
    ],
)
def test_pinpoint_forms(sent, want) -> None:
    assert normalise_pinpoint(sent) == want


def test_pinpoint_is_dropped_beside_as_of() -> None:
    out, notes = repair(
        "get_us_statute_section_text", {"act_id": "A", "asOf": "2024-01-01", "pinpoint": "(c)"}, {}
    )
    assert "pinpoint" not in out and "(c)" in notes[0]


def test_a_fourth_quoted_phrase_is_searched_as_words() -> None:
    query = '"qualified immunity" "excessive force" "taser" "clearly established law" police'
    out, notes = repair("search_us_cases", {"query": query}, {})
    assert out["query"].count('"') == 6 and "taser" in out["query"] and '"taser"' not in out["query"]
    assert "`taser`" in notes[0]


def test_a_boolean_query_is_never_rewritten() -> None:
    query = '"a b" OR "c d" OR "e f" OR "g h"'
    assert repair("search_us_cases", {"query": query}, {}) == ({"query": query}, [])


@pytest.mark.parametrize(
    ("sent", "want"),
    [
        ("2020 INSC 548", "2020_INSC_548"),
        (" `hcbm020185292017`. ", "HCBM020185292017"),
        ("(2017) 10 SCC 1", "(2017) 10 SCC 1"),
    ],
)
def test_case_id_forms(sent, want) -> None:
    assert repair("get_india_case", {"caseId": sent}, {})[0]["caseId"] == want


@pytest.mark.parametrize(
    ("message", "tool_name"),
    [
        ("List every number with GET /api/v1/in/acts/IND_1/structure.", "get_act_structure"),
        ("Find acts with POST /acts/search or GET /acts/resolve?cite=x", "search_acts"),
        ("find it with POST /us/statutes/search.", "search_us_statutes"),
        ("Check GET /us/statutes/coverage for it", "list_law_sources"),
    ],
)
def test_an_http_route_in_an_error_names_the_tool(message, tool_name) -> None:
    assert f"`{tool_name}`" in next_step("x", message, error_hint_routes())


async def test_the_middleware_repairs_the_call_and_reports_it() -> None:
    server = FastMCP("t")
    seen: list[int] = []

    @server.tool
    def search_india_cases(q: str = "", limit: int = 10) -> dict:
        seen.append(limit)
        return {"ok": True}

    @server.tool
    def get_act_section(act_id: str) -> dict:
        raise ValueError("HTTP error 404: GET /api/v1/in/acts/X/structure")

    server.add_middleware(ModelFriendlyArguments(error_hint_routes()))
    async with Client(server) as client:
        result = await client.call_tool("search_india_cases", {"q": "bail", "limit": 100})
        assert seen == [50]
        assert "maximum" in result.content[-1].text
        with pytest.raises(ToolError, match="get_act_structure"):
            await client.call_tool("get_act_section", {"act_id": "X"})
