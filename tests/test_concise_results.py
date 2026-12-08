"""`response_format: "concise"` on the US list and search tools (audit 2026-12-08, finding 16).

The default must stay the answer every listed client was tested on, and the
parameter must never reach the backend (its unknown-field guard refuses a field
it does not know).
"""

from __future__ import annotations

import json
import pathlib

import httpx
import pytest
from fastmcp import Client, FastMCP

from vaquill_mcp.concise_results import CONCISE_TOOLS, PARAM, concise
from vaquill_mcp.server import US_TOOL_ROUTES, create_server

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
_BASE = "https://api.vaquill.ai"

_SNIPPET = "A landlord shall return the security deposit within 21 days."
_PAGE = {
    "results": [
        {
            "id": "CA_CIV_1950.5",
            "actId": "CA_CIV_1950.5",
            "citation": "Cal. Civ. Code 1950.5",
            "excerpt": _SNIPPET,
            "snippet": _SNIPPET,
            "sourceUrl": "https://leginfo.legislature.ca.gov/x",
            "externalUrl": "https://example.gov/x",
            "textUrl": "https://api.vaquill.ai/x/body",
            "history": [],
            "repealedAt": None,
            "note": "",
            "isCurrent": False,
            "score": 0,
            "breadcrumb": [{"name": "Civil Code", "parentId": None}],
        }
    ],
    "hasMore": False,
    "warnings": [],
    "nextOffset": None,
}


def test_concise_drops_empties_repeats_and_extra_links() -> None:
    record = concise(_PAGE)["results"][0]
    assert record == {
        "id": "CA_CIV_1950.5",
        "actId": "CA_CIV_1950.5",
        "citation": "Cal. Civ. Code 1950.5",
        "excerpt": _SNIPPET,
        "sourceUrl": "https://leginfo.legislature.ca.gov/x",
        "isCurrent": False,
        "score": 0,
        "breadcrumb": [{"name": "Civil Code", "parentId": None}],
    }


def test_concise_keeps_every_top_level_key_but_nulls() -> None:
    out = concise(_PAGE)
    assert out["hasMore"] is False
    assert out["warnings"] == []
    assert "nextOffset" not in out
    assert concise({"results": []}) == {"results": []}


def test_concise_does_not_mutate_its_input() -> None:
    before = json.dumps(_PAGE, sort_keys=True)
    concise(_PAGE)
    assert json.dumps(_PAGE, sort_keys=True) == before


def test_every_concise_tool_is_a_us_tool() -> None:
    assert CONCISE_TOOLS <= set(US_TOOL_ROUTES.values())


def _mount(monkeypatch: pytest.MonkeyPatch, respx_mock) -> FastMCP:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test")
    monkeypatch.setenv("VAQUILL_BASE_URL", _BASE)
    respx_mock.get(f"{_BASE}/external/openapi.json").mock(
        return_value=httpx.Response(
            200, json=json.loads((_FIXTURES / "openapi_us.json").read_text())
        )
    )
    respx_mock.get(url__regex=rf"{_BASE}/api/v1(/in)?/api-credits/pricing/all$").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )
    return create_server("US")


async def test_listed_only_on_the_chosen_tools(monkeypatch, respx_mock) -> None:
    async with Client(_mount(monkeypatch, respx_mock)) as client:
        tools = {t.name: t for t in await client.list_tools()}
    for name, tool in tools.items():
        has = PARAM in tool.input_schema.get("properties", {})
        assert has == (name in CONCISE_TOOLS), name
        if has:
            assert tool.input_schema["properties"][PARAM]["default"] == "detailed"
            assert PARAM not in tool.input_schema.get("required", [])


async def _search(monkeypatch, respx_mock, **extra):
    route = respx_mock.post(f"{_BASE}/api/v1/us/statutes/search").mock(
        return_value=httpx.Response(200, json=_PAGE)
    )
    async with Client(_mount(monkeypatch, respx_mock)) as client:
        result = await client.call_tool(
            "search_us_statutes", {"query": "security deposit", **extra}
        )
    sent = json.loads(route.calls.last.request.content)
    return result.structured_content, sent


async def test_default_answer_is_unchanged(monkeypatch, respx_mock) -> None:
    payload, sent = await _search(monkeypatch, respx_mock)
    assert payload["results"][0]["snippet"] == _SNIPPET
    assert payload["results"][0]["externalUrl"]
    assert PARAM not in sent


async def test_concise_is_trimmed_and_never_sent_upstream(
    monkeypatch, respx_mock
) -> None:
    payload, sent = await _search(monkeypatch, respx_mock, response_format="concise")
    record = payload["results"][0]
    assert "snippet" not in record and "externalUrl" not in record
    assert record["actId"] == "CA_CIV_1950.5"
    assert PARAM not in sent


async def test_detailed_is_sent_nowhere_and_changes_nothing(
    monkeypatch, respx_mock
) -> None:
    payload, sent = await _search(monkeypatch, respx_mock, response_format="detailed")
    assert payload["results"][0]["snippet"] == _SNIPPET
    assert PARAM not in sent


async def test_a_bad_value_is_a_readable_tool_error(monkeypatch, respx_mock) -> None:
    async with Client(_mount(monkeypatch, respx_mock)) as client:
        result = await client.call_tool(
            "search_us_statutes",
            {"query": "x", "response_format": "short"},
            raise_on_error=False,
        )
    assert result.is_error
    assert "`response_format` must be 'detailed' or 'concise'" in result.content[0].text
