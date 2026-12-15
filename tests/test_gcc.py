"""The GCC server: one MCP server over several countries' Data APIs, the UAE first.

Each GCC country is its own API pack with its own OpenAPI document
(`/ae/openapi.json`, later `/sa/openapi.json`, ...) and its own price list. The
server fetches every live country's document and merges them (`gcc.py`), so
these tests pin the three things that merge could get wrong without any other
test noticing:

* the merge itself: country-prefixed components, `$ref`s that follow, and a loud
  failure on a collision or a path outside the country's own prefix;
* catalogue separation: no US or India server ever publishes a GCC route, and a
  route under a reserved GCC segment never leaks into the US catalogue before
  its country is wired;
* the hand-written `search` / `fetch` aliases, which read the API directly.
"""

from __future__ import annotations

import copy
import json
import pathlib

import httpx
import pytest

from tests.test_resources_and_prompts import _BASE, _server
from vaquill_mcp.gcc import (
    GCC_COUNTRIES,
    GCC_READ_ONLY_POSTS,
    GCC_SEGMENTS,
    GCC_TOOL_ROUTES,
    UAE,
    GccCountry,
    merge_country_documents,
)
from vaquill_mcp.server import is_excluded_route, is_us_path, published_tool_names

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / name).read_text())


def _refs(node: object) -> set[str]:
    if isinstance(node, dict):
        out = {node["$ref"]} if isinstance(node.get("$ref"), str) else set()
        for value in node.values():
            out |= _refs(value)
        return out
    if isinstance(node, list):
        out: set[str] = set()
        for item in node:
            out |= _refs(item)
        return out
    return set()


def _as_country(document: dict, segment: str) -> dict:
    """The AE document moved under another segment, standing in for a second country."""
    return json.loads(json.dumps(document).replace("/api/v1/ae", f"/api/v1/{segment}"))


_SAUDI = GccCountry(code="SA", segment="sa", name="Saudi Arabia", tools={})


# ---------------------------------------------------------------------------
# The merge
# ---------------------------------------------------------------------------


def test_the_committed_gcc_fixture_is_the_merge_of_the_country_fixtures() -> None:
    """`openapi_gcc.json` is derived, never hand-edited: re-derive it when a country changes."""
    documents = [(c, _fixture(f"openapi_{c.segment}.json")) for c in GCC_COUNTRIES]
    assert merge_country_documents(documents) == _fixture("openapi_gcc.json")


def test_every_component_is_prefixed_and_every_ref_resolves() -> None:
    merged = merge_country_documents([(UAE, _fixture("openapi_ae.json"))])
    schemas = merged["components"]["schemas"]
    assert schemas and all(name.startswith("AE_") for name in schemas)
    # Security schemes are shared by name across countries, never renamed.
    assert set(merged["components"]["securitySchemes"]) == set(
        _fixture("openapi_ae.json")["components"]["securitySchemes"]
    )
    for ref in _refs(merged):
        section, name = ref.removeprefix("#/components/").split("/", 1)
        assert name in merged["components"][section], f"dangling {ref}"


def test_two_countries_with_the_same_schema_names_merge_side_by_side() -> None:
    """The reason for the prefix: every country pack calls its record `Legislation`."""
    ae = _fixture("openapi_ae.json")
    merged = merge_country_documents([(UAE, ae), (_SAUDI, _as_country(ae, "sa"))])
    schemas = merged["components"]["schemas"]
    assert "AE_Legislation" in schemas and "SA_Legislation" in schemas
    assert len(merged["paths"]) == 2 * len(ae["paths"])
    sa_refs = _refs(merged["paths"]["/api/v1/sa/resolve"])
    assert sa_refs and all("/SA_" in ref for ref in sa_refs)
    assert merged["info"]["version"].startswith("AE-") and "+SA-" in merged["info"]["version"]


def test_a_path_outside_the_country_prefix_is_refused() -> None:
    ae = _fixture("openapi_ae.json")
    stray = copy.deepcopy(ae)
    stray["paths"]["/api/v1/us/statutes/search"] = next(iter(ae["paths"].values()))
    with pytest.raises(ValueError, match="outside its own prefix"):
        merge_country_documents([(UAE, stray)])


def test_a_country_merged_twice_is_refused() -> None:
    ae = _fixture("openapi_ae.json")
    with pytest.raises(ValueError, match="two GCC documents publish the path"):
        merge_country_documents([(UAE, ae), (UAE, ae)])


def test_no_documents_is_refused() -> None:
    with pytest.raises(ValueError):
        merge_country_documents([])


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


def test_no_other_catalogue_publishes_a_gcc_route() -> None:
    us = published_tool_names(_fixture("openapi_us.json"))
    india = published_tool_names(_fixture("openapi_in.json"))
    assert not (set(GCC_TOOL_ROUTES.values()) & (us | india))


@pytest.mark.parametrize("segment", GCC_SEGMENTS)
def test_a_reserved_gcc_segment_never_reaches_the_us_catalogue(segment: str) -> None:
    """A country not wired yet must publish nothing, not fall into the US catch-all."""
    path = f"/api/v1/{segment}/legislation/search"
    assert not is_us_path(path)
    assert is_excluded_route("POST", path) or ("POST", path) in GCC_TOOL_ROUTES
    us = copy.deepcopy(_fixture("openapi_us.json"))
    us["paths"][f"/api/v1/{segment}/not-yet"] = {
        "get": {"operationId": f"{segment}_not_yet", "responses": {"200": {"description": "ok"}}}
    }
    assert f"{segment}_not_yet" not in published_tool_names(us)


def test_gcc_pricing_routes_are_the_live_countries_own() -> None:
    from vaquill_mcp.server import _pricing_urls

    urls = _pricing_urls(_BASE, "GCC", full=False)
    assert urls == tuple(
        f"{_BASE}/api/v1/{c.segment}/api-credits/pricing" for c in GCC_COUNTRIES
    )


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

_LEGISLATION = {
    "legislationId": "AE_UAELEG_1227",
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
    route = respx_mock.post(f"{_BASE}/api/v1/ae/legislation/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "provisionId": "AE_UAELEG_1227_M14036",
                        "number": "3",
                        "language": "en",
                        "excerpt": "Tax shall be imposed on every taxable supply ...",
                        "legislation": _LEGISLATION,
                    },
                    {"provisionId": None, "excerpt": "not addressable"},
                ]
            },
        )
    )
    result = await server.call_tool("search", {"query": "taxable supply"})
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"query": "taxable supply", "limit": 10}
    results = _payload(result)["results"]
    assert len(results) == 1, "a hit without a provisionId is not addressable"
    assert results[0]["id"] == "AE_UAELEG_1227_M14036"
    assert results[0]["title"].endswith(", Article 3")
    assert results[0]["title"].startswith("Federal Decree-Law No. 8 of 2017")
    assert results[0]["url"] == f"{_BASE}/api/v1/ae/provisions/AE_UAELEG_1227_M14036"


async def test_fetch_returns_arabic_first_and_labels_the_translation(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}/api/v1/ae/provisions/AE_UAELEG_1227_M14036").mock(
        return_value=httpx.Response(
            200,
            json={
                "legislation": _LEGISLATION,
                "provision": {
                    "provisionId": "AE_UAELEG_1227_M14036",
                    "number": "3",
                    "texts": [
                        {"language": "en", "binding": False, "ordinal": 3, "text": "English text"},
                        {"language": "ar", "binding": True, "ordinal": 3, "text": "النص العربي"},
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
    assert payload["metadata"]["legislationId"] == "AE_UAELEG_1227"


async def test_fetch_of_a_files_only_article_says_so(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/ae/provisions/AE_UAELEG_9_M1").mock(
        return_value=httpx.Response(
            200,
            json={
                "legislation": _LEGISLATION,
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


async def test_fetch_by_citation_resolves_first(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    resolve = respx_mock.post(f"{_BASE}/api/v1/ae/resolve").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "status": "resolved",
                        "legislation": _LEGISLATION,
                        "provision": {"provisionId": "AE_UAELEG_1227_M14036", "number": "3"},
                    }
                ]
            },
        )
    )
    respx_mock.get(f"{_BASE}/api/v1/ae/provisions/AE_UAELEG_1227_M14036").mock(
        return_value=httpx.Response(
            200,
            json={
                "legislation": _LEGISLATION,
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
    assert payload["url"] == f"{_BASE}/api/v1/ae/provisions/AE_UAELEG_1227_M14036"


async def test_fetch_of_an_instrument_points_at_its_articles(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/ae/legislation/AE_UAELEG_1227").mock(
        return_value=httpx.Response(
            200,
            json={
                "legislation": {
                    **_LEGISLATION,
                    "sourceUrl": "https://uaelegislation.gov.ae/en/legislations/1227",
                }
            },
        )
    )
    payload = _payload(
        await server.call_tool(
            "fetch", {"id": f"{_BASE}/api/v1/ae/legislation/AE_UAELEG_1227"}
        )
    )
    assert payload["id"] == "AE_UAELEG_1227"
    assert "list_uae_provisions" in payload["text"]
    assert payload["url"] == "https://uaelegislation.gov.ae/en/legislations/1227"


async def test_fetch_of_an_unresolvable_citation_says_what_to_pass(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    from fastmcp.exceptions import ToolError

    server = _server("GCC", monkeypatch, respx_mock)
    respx_mock.post(f"{_BASE}/api/v1/ae/resolve").mock(
        return_value=httpx.Response(200, json={"results": [{"status": "unparsed"}]})
    )
    with pytest.raises(ToolError, match="Could not resolve"):
        await server.call_tool("fetch", {"id": "the tax law"})
