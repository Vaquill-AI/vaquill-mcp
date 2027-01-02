"""The GCC server: one MCP server over the Gulf countries' Data API, the UAE first.

The backend publishes ONE document for the region (`/gcc/openapi.json`, every
route under `/api/v1/gcc/`) with a `country` filter, so a country joins with data,
not with tools. These tests pin what could go wrong without another test noticing:

* catalogue separation: no US or India server ever publishes a GCC route, and no
  GCC route ever falls into the US catch-all;
* the GCC catalogue is exactly the allow-list (`gcc.GCC_TOOL_ROUTES`);
* the hand-written `search` / `fetch` aliases, which read the API directly.
"""

from __future__ import annotations

import json
import pathlib

import httpx
import pytest

from tests.test_resources_and_prompts import _BASE, _server
from vaquill_mcp.gcc import GCC_API_PREFIX, GCC_COUNTRY_CODES, GCC_READ_ONLY_POSTS, GCC_TOOL_ROUTES
from vaquill_mcp.server import is_excluded_route, is_us_path, published_tool_names

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / name).read_text())


# ---------------------------------------------------------------------------
# Catalogue separation
# ---------------------------------------------------------------------------


def test_the_gcc_catalogue_is_exactly_the_allow_list() -> None:
    gcc = _fixture("openapi_gcc.json")
    assert published_tool_names(gcc) == set(GCC_TOOL_ROUTES.values())
    # Every allow-listed route exists in the document, so no name is published from nothing.
    published_routes = {
        (method.upper(), path)
        for path, item in gcc["paths"].items()
        for method in item
        if method in {"get", "post"}
    }
    assert set(GCC_TOOL_ROUTES) <= published_routes
    # Every path in the document is the region's, never a country's own prefix.
    assert all(path.startswith(f"{GCC_API_PREFIX}/") for path in gcc["paths"])


def test_the_document_offers_every_country_code_as_a_filter() -> None:
    """The `country` filter is the whole design: a drifted enum would hide a country."""
    gcc = _fixture("openapi_gcc.json")
    params = gcc["paths"][f"{GCC_API_PREFIX}/instruments"]["get"]["parameters"]
    assert any(p["name"] == "country" for p in params)
    assert "country" in gcc["components"]["schemas"]["SearchFilters"]["properties"]
    assert set(gcc["components"]["schemas"]["Country"]["enum"]) == set(GCC_COUNTRY_CODES)


def test_no_other_catalogue_publishes_a_gcc_route() -> None:
    us = published_tool_names(_fixture("openapi_us.json"))
    india = published_tool_names(_fixture("openapi_in.json"))
    assert not (set(GCC_TOOL_ROUTES.values()) & (us | india))


def test_a_gcc_route_never_reaches_the_us_catalogue() -> None:
    """A GCC route not on the allow-list publishes nothing, never through the US catch-all."""
    path = f"{GCC_API_PREFIX}/not-yet"
    assert not is_us_path(path)
    assert is_excluded_route("GET", path)
    us = _fixture("openapi_us.json")
    us["paths"][path] = {
        "get": {"operationId": "gcc_not_yet", "responses": {"200": {"description": "ok"}}}
    }
    assert "gcc_not_yet" not in published_tool_names(us)


def test_gcc_pricing_is_the_regions_own_route() -> None:
    from vaquill_mcp.server import _pricing_url

    assert _pricing_url(_BASE, "GCC", full=False) == f"{_BASE}{GCC_API_PREFIX}/api-credits/pricing"


def test_every_gcc_post_is_a_read() -> None:
    posts = {path for (method, path) in GCC_TOOL_ROUTES if method == "POST"}
    assert {p.removeprefix("/api/v1") for p in posts} == set(GCC_READ_ONLY_POSTS)


# ---------------------------------------------------------------------------
# The built server
# ---------------------------------------------------------------------------


async def test_the_gcc_server_publishes_reads_only_with_titles(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    tools = {tool.name: tool for tool in await server.list_tools()}
    assert set(tools) == set(GCC_TOOL_ROUTES.values()) | {"search", "fetch"}
    for name, tool in tools.items():
        assert tool.annotations is not None and tool.annotations.read_only_hint is True, name
        assert tool.annotations.destructive_hint is False, name
        assert tool.title, name
        assert tool.description and len(tool.description) <= 500, name
    assert server.name == "Vaquill AI GCC Law"


async def test_the_gcc_copy_names_no_other_jurisdiction(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    """GCC copy never names India, never claims emirate law or case law it does not hold."""
    server = _server("GCC", monkeypatch, respx_mock)
    texts = [server.instructions or ""]
    texts += [tool.description or "" for tool in await server.list_tools()]
    joined = "\n".join(texts).lower()
    for banned in ("india", "courtlistener", " real ", " actual ", "genuine", "counsel confirmed"):
        assert banned not in joined, banned
    assert "case law" not in joined
    assert "arabic" in joined and "official" in joined


# ---------------------------------------------------------------------------
# search / fetch
# ---------------------------------------------------------------------------

_INSTRUMENT = {
    "instrumentId": "AE_UAELEG_1227",
    "country": "ae",
    "nameEn": "Federal Decree-Law No. 8 of 2017 on Value Added Tax",
    "nameAr": "مرسوم بقانون اتحادي رقم 8 لسنة 2017 في شأن ضريبة القيمة المضافة",
    "numberText": "8/2017",
    "docType": "decree_law",
    "status": "in_force",
    "year": 2017,
}


def _payload(result) -> dict:
    return result.structured_content or json.loads(result.content[0].text)


async def test_search_returns_addressable_article_records(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    route = respx_mock.post(f"{_BASE}/api/v1/gcc/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "provisionId": "AE_UAELEG_1227_M14036",
                        "number": "3",
                        "language": "en",
                        "excerpt": "Tax shall be imposed on every taxable supply ...",
                        "instrument": _INSTRUMENT,
                    },
                    {"provisionId": None, "excerpt": "not addressable"},
                ]
            },
        )
    )
    result = await server.call_tool("search", {"query": "taxable supply"})
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"query": "taxable supply", "limit": 10, "matchType": "any"}
    results = _payload(result)["results"]
    assert len(results) == 1, "a hit without a provisionId is not addressable"
    assert results[0]["id"] == "AE_UAELEG_1227_M14036"
    assert results[0]["title"].endswith(", Article 3")
    assert results[0]["title"].startswith("Federal Decree-Law No. 8 of 2017")
    assert results[0]["url"] == f"{_BASE}/api/v1/gcc/provisions/AE_UAELEG_1227_M14036"


async def test_fetch_returns_arabic_first_and_labels_the_translation(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}/api/v1/gcc/provisions/AE_UAELEG_1227_M14036").mock(
        return_value=httpx.Response(
            200,
            json={
                "instrument": _INSTRUMENT,
                "provision": {
                    "provisionId": "AE_UAELEG_1227_M14036",
                    "number": "3",
                    "texts": [
                        {"language": "en", "binding": False, "official": False, "ordinal": 3, "text": "English text"},
                        {"language": "ar", "binding": True, "official": True, "ordinal": 3, "text": "النص العربي"},
                    ],
                },
                "provenance": {"sourceUrl": "https://uaelegislation.gov.ae/en/legislations/1227"},
            },
        )
    )
    payload = _payload(await server.call_tool("fetch", {"id": "AE_UAELEG_1227_M14036"}))
    assert route.calls.last.request.url.params.get("language") == "both"
    text = payload["text"]
    assert text.index("[Arabic, official text]") < text.index(
        "[English, the publisher's translation]"
    )
    assert payload["url"] == "https://uaelegislation.gov.ae/en/legislations/1227"
    assert payload["metadata"]["instrumentId"] == "AE_UAELEG_1227"
    assert payload["metadata"]["country"] == "ae"


async def test_fetch_of_a_files_only_article_says_so(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/gcc/provisions/AE_UAELEG_9_M1").mock(
        return_value=httpx.Response(
            200,
            json={
                "instrument": _INSTRUMENT,
                "provision": {
                    "provisionId": "AE_UAELEG_9_M1",
                    "texts": [{"language": "ar", "binding": True, "ordinal": 1, "text": None}],
                },
            },
        )
    )
    payload = _payload(await server.call_tool("fetch", {"id": "AE_UAELEG_9_M1"}))
    assert "no article text" in payload["text"]
    assert "[Arabic" not in payload["text"]


async def test_fetch_reads_a_gulf_wide_id_directly(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    """A `GCC_` id (three letters, a Gulf-wide instrument) is an id, never sent to resolve.

    No resolve route is mocked, so a call to it fails the test.
    """
    server = _server("GCC", monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}/api/v1/gcc/provisions/GCC_GCCSG_12_M1").mock(
        return_value=httpx.Response(
            200,
            json={
                "instrument": _INSTRUMENT,
                "provision": {
                    "provisionId": "GCC_GCCSG_12_M1",
                    "texts": [{"language": "ar", "binding": True, "ordinal": 1, "text": "نص"}],
                },
            },
        )
    )
    await server.call_tool("fetch", {"id": "GCC_GCCSG_12_M1"})
    assert route.called


async def test_fetch_by_citation_resolves_first(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    resolve = respx_mock.post(f"{_BASE}/api/v1/gcc/resolve").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "status": "resolved",
                        "instrument": _INSTRUMENT,
                        "provision": {"provisionId": "AE_UAELEG_1227_M14036", "number": "3"},
                    }
                ]
            },
        )
    )
    respx_mock.get(f"{_BASE}/api/v1/gcc/provisions/AE_UAELEG_1227_M14036").mock(
        return_value=httpx.Response(
            200,
            json={
                "instrument": _INSTRUMENT,
                "provision": {
                    "provisionId": "AE_UAELEG_1227_M14036",
                    "number": "3",
                    "texts": [{"language": "ar", "binding": True, "ordinal": 3, "text": "نص"}],
                },
            },
        )
    )
    citation = "Article 3 of Federal Decree-Law No. 8 of 2017"
    payload = _payload(await server.call_tool("fetch", {"id": citation}))
    assert json.loads(resolve.calls.last.request.content) == {"citations": [citation]}
    assert payload["id"] == "AE_UAELEG_1227_M14036"
    # No publisher link in the answer: the canonical API URL, never null.
    assert payload["url"] == f"{_BASE}/api/v1/gcc/provisions/AE_UAELEG_1227_M14036"


async def test_fetch_of_an_instrument_points_at_its_articles(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/gcc/instruments/AE_UAELEG_1227").mock(
        return_value=httpx.Response(
            200,
            json={
                "instrument": {
                    **_INSTRUMENT,
                    "sourceUrl": "https://uaelegislation.gov.ae/en/legislations/1227",
                }
            },
        )
    )
    payload = _payload(
        await server.call_tool(
            "fetch", {"id": f"{_BASE}/api/v1/gcc/instruments/AE_UAELEG_1227"}
        )
    )
    assert payload["id"] == "AE_UAELEG_1227"
    assert "gcc_list_provisions" in payload["text"]
    assert payload["url"] == "https://uaelegislation.gov.ae/en/legislations/1227"


async def test_fetch_of_an_unresolvable_citation_says_what_to_pass(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    from fastmcp.exceptions import ToolError

    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.post(f"{_BASE}/api/v1/gcc/resolve").mock(
        return_value=httpx.Response(200, json={"results": [{"status": "unparsed"}]})
    )
    with pytest.raises(ToolError, match="Could not resolve"):
        await server.call_tool("fetch", {"id": "the tax law"})


async def test_search_returns_nothing_when_no_article_answers(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.post(f"{_BASE}/api/v1/gcc/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "noGoodMatch": True,
                "results": [{"provisionId": "AE_UAELEG_1227_M14036", "instrument": _INSTRUMENT}],
            },
        )
    )
    result = await server.call_tool("search", {"query": "speed limit on the moon"})
    assert _payload(result) == {"results": []}


# ---------------------------------------------------------------------------
# The change feed
# ---------------------------------------------------------------------------


async def test_the_change_feed_takes_the_cursor_and_the_filters(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    """The cursor and every filter reach the API under the names the API reads."""
    server = _server("GCC", monkeypatch, respx_mock)
    tool = {t.name: t for t in await server.list_tools()}["gcc_list_changes"]
    assert {"sinceId", "country", "kind", "taxTopic", "limit"} <= set(tool.parameters["properties"])
    page = {
        "changes": [{"id": 12665, "kind": "renamed", "instrumentId": "QA_GTA_9"}],
        "count": 1,
        "cursor": 12665,
        "hasMore": False,
    }
    route = respx_mock.get(f"{_BASE}/api/v1/gcc/changes").mock(
        return_value=httpx.Response(200, json=page)
    )
    result = await server.call_tool(
        "gcc_list_changes",
        {"sinceId": 12000, "country": ["qa"], "kind": ["renamed", "added"], "limit": 5},
    )
    sent = route.calls.last.request.url.params
    assert sent["sinceId"] == "12000"
    assert sent["limit"] == "5"
    # Repeated or as a comma list: the API reads both.
    assert ",".join(sent.get_list("country")) == "qa"
    assert ",".join(sent.get_list("kind")) == "renamed,added"
    answer = _payload(result)
    assert answer["cursor"] == 12665
    assert answer["changes"][0]["instrumentId"] == "QA_GTA_9"


async def test_an_empty_change_page_keeps_its_null_cursor(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    """Nothing new is an answer: the model must see `cursor` null and keep the one it has."""
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/gcc/changes").mock(
        return_value=httpx.Response(
            200, json={"changes": [], "count": 0, "cursor": None, "hasMore": False}
        )
    )
    answer = _payload(await server.call_tool("gcc_list_changes", {"sinceId": 12665}))
    assert answer["changes"] == []
    assert answer["hasMore"] is False
    assert answer.get("cursor") is None
