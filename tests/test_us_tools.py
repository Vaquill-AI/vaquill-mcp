"""The hand-written US tools (us_tools.py): which route each call reaches.

Each one merges routes the 53-tool catalogue published separately (2026-12-07), so the thing
to pin is the routing: one id is the single-record GET, several are the batch POST, a citation
goes to the statute or the case resolver by its shape, and a rulemaking id picks its record by
its form.
"""

from __future__ import annotations

import json
import pathlib

import httpx
import pytest
from fastmcp import FastMCP

from vaquill_mcp.server import create_server
from vaquill_mcp.us_tools import citation_kind, rulemaking_id_kind

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
_BASE = "https://api.vaquill.ai"


def _mount(monkeypatch: pytest.MonkeyPatch, respx_mock) -> FastMCP:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test")
    monkeypatch.setenv("VAQUILL_BASE_URL", _BASE)
    spec = json.loads((_FIXTURES / "openapi_us.json").read_text())
    respx_mock.get(f"{_BASE}/external/openapi.json").mock(
        return_value=httpx.Response(200, json=spec)
    )
    respx_mock.get(url__regex=rf"{_BASE}/api/v1(/in)?/api-credits/pricing/all$").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )
    return create_server("US")


@pytest.mark.parametrize(
    ("cite", "kind"),
    [
        ("42 U.S.C. 1983", "statute"),
        ("29 CFR 1910.95", "statute"),
        ("Cal. Civ. Code 1714", "statute"),
        ("410 U.S. 113", "case"),
        ("347 U.S. 483 (1954)", "case"),
        ("123 F.3d 456", "case"),
        ("1995-Ohio-259", "case"),
        ("2013-Ohio-4484, ¶ 12", "case"),
        ("2015-NMSC-012", "case"),
        ("2021-NCCOA-155", "case"),
        ("2019 IL App (1st) 180123-U", "case"),
        ("25 I. & N. Dec. 341", "case"),
        ("2060-AV16", "statute"),
        ("2151-414", "statute"),
        ("21 NYCRR 1401.5", "statute"),
        ("9 NYCRR Part 466", "statute"),
        ("9 N.Y.C.R.R. 466.1", "statute"),
        ("950 CMR 32.06", "statute"),
        ("950 C.M.R. 32.06", "statute"),
        ("10 CCR 2695.5", "statute"),
        ("6 CCR 1007-3", "statute"),
        ("405 IAC 5-3-1", "statute"),
        ("902 KAR 20:016", "statute"),
        ("7 AAC 12.345", "statute"),
        ("30 TAC 101.1", "statute"),
        ("22 VAC 40-72", "statute"),
        ("7 CSR 10-6", "statute"),
        ("29 DCMR 500", "statute"),
        ("12 RCNY 1-01", "statute"),
        ("175 NAC 1-001", "statute"),
        ("9 V.S.A. 2453", "statute"),
        ("42 Pa.C.S. 5524", "statute"),
        ("42 Pa. C.S.A. 5524", "statute"),
        ("40 P.S. 1171.5", "statute"),
        ("14 M.R.S. 752", "statute"),
        ("21 O.S. 701", "statute"),
        ("10 Del. C. 8119", "statute"),
        ("31 L.P.R.A. 5141", "statute"),
        ("9 GCA 19.60", "statute"),
        ("1 CMC 2501", "statute"),
        ("14 V.I.C. 922", "statute"),
        ("15 N.Y.3d 740", "case"),
        ("550 B.R. 123 (Bankr. D. Del. 2016)", "case"),
        ("42 Del. Ch. 28", "case"),
        ("2 Johns. Ch. 5", "case"),
        ("14 C.M.R. 3", "case"),
        ("10 U.S.C.M.A. 3", "case"),
        ("58 Cal. Comp. Cases 5", "case"),
        # Westlaw and Lexis numbers: seven or eight digits, and a court that reads like a code
        ("2024 WL 5705908", "case"),
        ("2003 WL 22234917", "case"),
        ("2014 WL 5100684", "case"),
        ("2003 WL 22234917 (Del. Ch. 2003)", "case"),
        ("2014 WL 5100684, at *3 (D.P.R. Oct. 10, 2014)", "case"),
        ("2019 U.S. Dist. LEXIS 4", "case"),
        ("2003 Del. Ch. LEXIS 12", "case"),
        # the closing court and year is not read as a statute, a code named there still is
        ("829 A.2d 143 (Del. Ch. 2003)", "case"),
        ("100 F. Supp. 3d 5 (D.P.R. 2015)", "case"),
        ("104 Stat 327 (codified at 42 U.S.C. 1983)", "statute"),
        ("42 U.S.C. 1983 (2018)", "statute"),
        ("Cal. Civ. Code 1714 (West 2020)", "statute"),
        ("Fed. R. Civ. P. 12 (2020)", "statute"),
    ],
)
def test_citation_kind(cite: str, kind: str) -> None:
    assert citation_kind(cite) == kind


@pytest.mark.parametrize(
    ("record_id", "kind"),
    [
        ("2060-AV16", "rin"),
        ("CFR_T40_C1_S60.1", "cfr_section"),
        ("rcr_0123456789abcdef01234567", "committee_record"),
        ("SREGISTER_TX_2025_1", "register_item"),
        ("EPA-HQ-OAR-2021-0317", "docket"),
    ],
)
def test_rulemaking_id_kind(record_id: str, kind: str) -> None:
    assert rulemaking_id_kind(record_id) == kind


_C1 = "USCASE_1C4EE9310C9D69E89F2E"
_C2 = "USCASE_00000000000000000001"


async def test_one_case_is_a_get_and_several_are_the_batch(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    one = respx_mock.get(f"{_BASE}/api/v1/us/cases/{_C1}").mock(
        return_value=httpx.Response(200, json={"caseId": _C1})
    )
    many = respx_mock.post(f"{_BASE}/api/v1/us/cases/batch").mock(
        return_value=httpx.Response(200, json={"cases": []})
    )
    await server.call_tool("get_us_case", {"case_ids": [_C1]})
    assert one.called and not many.called
    await server.call_tool("get_us_case", {"case_ids": [_C1, _C2]})
    assert json.loads(many.calls.last.request.content) == {"caseIds": [_C1, _C2]}


async def test_a_malformed_case_id_is_refused_before_any_call(
    monkeypatch, respx_mock
) -> None:
    """4 live 422s on path.case_id (MCP log to 2026-12-07): a citation sent as an id."""
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError, match="resolve_citations"):
        await server.call_tool("get_us_case", {"case_ids": ["410 U.S. 113"]})


@pytest.mark.parametrize("bad", ["2060-AV1", "2060AV16", "2060-A16"])
async def test_a_malformed_rin_is_refused_with_its_format(
    monkeypatch, respx_mock, bad
) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError, match="2060-AV16"):
        await server.call_tool("get_rulemaking_record", {"record_id": bad})


async def test_a_lower_case_rin_is_sent_upper_case(monkeypatch, respx_mock) -> None:
    server = _mount(monkeypatch, respx_mock)
    rin = respx_mock.get(f"{_BASE}/api/v1/us/rulemaking/rins/2060-AV16").mock(
        return_value=httpx.Response(200, json={"rin": "2060-AV16"})
    )
    await server.call_tool("get_rulemaking_record", {"record_id": "2060 av16"})
    assert rin.called


async def test_committee_doc_type_reaches_the_committee_list(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}/api/v1/us/rulemaking/committee-records/list").mock(
        return_value=httpx.Response(200, json={"records": []})
    )
    await server.call_tool(
        "search_federal_rulemaking", {"doc_type": "meeting_minutes", "rule_set": "FRCP"}
    )
    params = route.calls.last.request.url.params
    assert params["docType"] == "meeting_minutes" and params["ruleSet"] == "FRCP"


async def test_error_log_fixes_are_in_the_published_schemas(
    monkeypatch, respx_mock
) -> None:
    """Each live validation error of the MCP log to 2026-12-07 has its rule in the schema."""
    server = _mount(monkeypatch, respx_mock)
    tools = {t.name: t for t in await server.list_tools()}
    props = lambda name: tools[name].parameters["properties"]  # noqa: E731
    corpus = props("search_us_statutes")["corpusType"]
    assert "STATE_REGISTER" in corpus["items"]["enum"]
    assert {"publishedFrom", "publishedTo"}.isdisjoint(props("search_state_registers"))
    assert props("list_session_laws")["order"]["enum"] == ["asc", "desc"]
    assert "federal" in props("list_session_laws")["jurisdiction"]["description"]
    assert "1000" in props("search_us_cases")["query"]["description"]
    assert "never in parallel" in tools["search_us_cases"].description
    assert "USCASE_" in props("get_us_case")["case_ids"]["description"]
    assert props("resolve_citations")["citations"]["maxItems"] == 50
    assert len(props("search_federal_rulemaking")["doc_type"]["enum"]) == 14
    assert props("search_federal_rulemaking")["rule_set"]["enum"][0] == "FRCP"
    assert "normal result" in tools["get_rulemaking_record"].description


async def test_resolve_citations_splits_statutes_from_cases(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    statutes = respx_mock.post(f"{_BASE}/api/v1/us/statutes/resolve").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    cases = respx_mock.post(f"{_BASE}/api/v1/us/cases/resolve").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    result = await server.call_tool(
        "resolve_citations", {"citations": ["42 U.S.C. 1983", "410 U.S. 113"]}
    )
    assert json.loads(statutes.calls.last.request.content)["citations"] == [
        "42 U.S.C. 1983"
    ]
    assert json.loads(cases.calls.last.request.content)["citations"] == ["410 U.S. 113"]
    assert set(result.structured_content) >= {"statutes", "cases"}


async def test_credit_usage_tolerates_a_balance_without_usage(
    monkeypatch, respx_mock
) -> None:
    """The `usage` block is new on the backend; an older one answers without it."""
    server = _mount(monkeypatch, respx_mock)
    balance = respx_mock.get(f"{_BASE}/api/v1/credits/balance").mock(
        return_value=httpx.Response(200, json={"creditsRemaining": 10})
    )
    respx_mock.get(f"{_BASE}/api/v1/api-credits/pricing").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    result = await server.call_tool("get_credit_usage", {"days": 7})
    assert balance.calls.last.request.url.params["usageDays"] == "7"
    assert result.structured_content["creditsRemaining"] == 10
    assert "usage" not in result.structured_content


async def test_an_api_error_is_a_tool_error_with_its_status(
    monkeypatch, respx_mock
) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/us/opinions/o1").mock(
        return_value=httpx.Response(404, json={"detail": "not found"})
    )
    with pytest.raises(ToolError, match="404"):
        await server.call_tool("get_us_opinion", {"opinion_ids": ["o1"]})


async def test_credit_usage_gives_one_price_per_tool(monkeypatch, respx_mock) -> None:
    """The Harvey and Gemini listings promise "the credit price of each tool".

    The raw matrix was 65 KB of endpoint prose (audit 2026-12-08, finding 1), so the
    answer keys one short price by TOOL name, from the same rows the cost lines use.
    """
    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/credits/balance").mock(
        return_value=httpx.Response(200, json={"creditsRemaining": 10})
    )
    rows = [
        {"endpoint": "/us/statutes/section", "operation": "Section", "credits": 2.0,
         "description": "x" * 5000},
        {"endpoint": "/credits/balance", "operation": "Balance", "credits": 0.0},
    ]
    respx_mock.get(f"{_BASE}/api/v1/api-credits/pricing").mock(
        return_value=httpx.Response(200, json={"dollarPerCredit": 0.005, "costs": rows})
    )
    result = await server.call_tool("get_credit_usage", {"days": 7})
    prices = result.structured_content["prices"]
    assert prices["get_us_statute_section"] == "2 credits"
    assert prices["get_credit_usage"] == "free"
    assert result.structured_content["dollarPerCredit"] == 0.005
    assert "x" * 100 not in json.dumps(result.structured_content)


async def test_credit_usage_falls_back_to_the_matrix_when_no_row_matches(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/credits/balance").mock(
        return_value=httpx.Response(200, json={"creditsRemaining": 10})
    )
    matrix = {"costs": [{"endpoint": "/nowhere", "credits": 3.0}]}
    respx_mock.get(f"{_BASE}/api/v1/api-credits/pricing").mock(
        return_value=httpx.Response(200, json=matrix)
    )
    result = await server.call_tool("get_credit_usage", {"days": 7})
    assert result.structured_content["prices"] == matrix


def test_every_listed_us_tool_has_a_price() -> None:
    """A tool missing from the map would silently break "the credit price of each tool".

    Every row is priced at 1 credit here, so the check is the tool-to-route mapping,
    not the numbers.
    """
    from vaquill_mcp.server import (
        _pricing_endpoint_for_route,
        tool_price_map,
        without_deprecated_operations,
    )

    spec = without_deprecated_operations(json.loads((_FIXTURES / "openapi_us.json").read_text()))

    rows = [
        {"endpoint": _pricing_endpoint_for_route(path), "credits": 1.0}
        for path in spec["paths"]
    ] + [{"endpoint": "/credits/balance", "credits": 0.0}]
    prices = tool_price_map(spec)(rows)
    tools = set(json.loads((_FIXTURES / "model_facing_text.json").read_text())["US"]["tools"])
    assert tools - set(prices) == set()
    assert prices["fetch"] == "2 credits (3 credits with a citation)"


@pytest.mark.parametrize(
    "cite",
    [
        "49 TexReg 1234",
        "47 Ill. Reg. 1234",
        "54 Pa.B. 123",
        "58 N.J.R. 123(a)",
        "40:5 Va.R. 123",
        "51:5 Md. R. 123",
        "Va. Reg. 40:5",
        "N.Y. St. Reg. Jan. 3, 2024 at 5",
        "Wash. St. Reg. 24-01-005",
        "WSR 24-01-005",
        "28 A.A.R. 123",
        "71 DCR 123",
        "43 Kan. Reg. 123",
        "50 Ky.R. 123",
        "LR 50:123",
        "48 SR 123",
        "49 MoReg 123",
        "41 Ok Reg 123",
        "50 SDR 12",
        "46 Com. Reg. 123",
    ],
)
def test_every_documented_register_citation_goes_to_the_register_resolver(cite) -> None:
    assert citation_kind(cite) == "register"


@pytest.mark.parametrize(
    "cite", ["88 Fed. Reg. 1234", "123 N.Y. 45", "58 N.J. 123", "100 Va. 5", "50 So. 2d 12"]
)
def test_other_citations_are_not_read_as_state_registers(cite) -> None:
    assert citation_kind(cite) != "register"


async def test_a_register_citation_is_resolved(monkeypatch, respx_mock) -> None:
    server = _mount(monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}/api/v1/us/registers/resolve").mock(
        return_value=httpx.Response(200, json={"count": 1})
    )
    result = await server.call_tool("resolve_citations", {"citations": ["49 TexReg 1234"]})
    assert route.calls.last.request.url.params["citation"] == "49 TexReg 1234"
    assert result.structured_content["registers"] == [{"count": 1}]


async def test_a_missing_register_resolver_says_what_to_do(monkeypatch, respx_mock) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/us/registers/resolve").mock(
        return_value=httpx.Response(404, json={"detail": "Not Found"})
    )
    with pytest.raises(ToolError, match="not available on this API yet.*registerCite"):
        await server.call_tool("resolve_citations", {"citations": ["49 TexReg 1234"]})


async def test_a_missing_register_resolver_keeps_the_other_answers(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    respx_mock.post(f"{_BASE}/api/v1/us/statutes/resolve").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    respx_mock.get(f"{_BASE}/api/v1/us/registers/resolve").mock(
        return_value=httpx.Response(404, json={"detail": "Not Found"})
    )
    result = await server.call_tool(
        "resolve_citations", {"citations": ["42 U.S.C. 1983", "49 TexReg 1234"]}
    )
    assert result.structured_content["statutes"] == {"results": []}
    assert "not available" in result.structured_content["registers"]["error"]


async def test_a_list_of_register_ids_is_one_batch_read(monkeypatch, respx_mock) -> None:
    server = _mount(monkeypatch, respx_mock)
    ids = ["SREGISTER_TX_A", "SREGISTER_TX_B"]
    route = respx_mock.post(f"{_BASE}/api/v1/us/registers/items/batch").mock(
        return_value=httpx.Response(200, json={"count": 2})
    )
    await server.call_tool("get_rulemaking_record", {"record_id": ids})
    assert json.loads(route.calls.last.request.content) == {"actIds": ids}


@pytest.mark.parametrize("status", [404, 405])
async def test_a_missing_batch_route_says_to_read_one_at_a_time(
    monkeypatch, respx_mock, status
) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    respx_mock.post(f"{_BASE}/api/v1/us/registers/items/batch").mock(
        return_value=httpx.Response(status, json={"detail": "no"})
    )
    with pytest.raises(ToolError, match="once per SREGISTER_ id"):
        await server.call_tool(
            "get_rulemaking_record",
            {"record_id": ["SREGISTER_TX_A", "SREGISTER_TX_B"]},
        )


@pytest.mark.parametrize(
    "record_id",
    [[], ["SREGISTER_TX_A", "EPA-HQ-OAR-2021-0317"], ["SREGISTER_X"] * 21, "49 TexReg 1234"],
)
async def test_a_bad_register_read_is_refused_before_any_call(
    monkeypatch, respx_mock, record_id
) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError):
        await server.call_tool("get_rulemaking_record", {"record_id": record_id})


async def test_a_register_batch_is_capped_and_flags_what_it_cut(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    sizes = {"SREGISTER_TX_A": 1_000, "SREGISTER_TX_B": 200_000, "SREGISTER_TX_C": 90_000}
    items = [{"actId": i, "body": "x" * n} for i, n in sizes.items()]
    respx_mock.post(f"{_BASE}/api/v1/us/registers/items/batch").mock(
        return_value=httpx.Response(200, json={"items": items})
    )
    result = await server.call_tool("get_rulemaking_record", {"record_id": list(sizes)})
    short, long, medium = result.structured_content["items"]
    assert len(short["body"]) == 1_000 and "bodyTruncated" not in short
    assert len(long["body"]) == len(medium["body"]) == 59_500
    assert long["bodyTruncated"] and "SREGISTER_TX_B" in long["bodyNote"]


def test_the_register_price_comes_from_the_pricing_rows() -> None:
    from vaquill_mcp.server import _pricing_endpoint_for_route, hand_written_costs

    rows = [
        {"endpoint": _pricing_endpoint_for_route(route), "credits": credits}
        for route, credits in (
            ("/api/v1/us/statutes/resolve", 1),
            ("/api/v1/us/registers/resolve", 3),
        )
    ]
    assert hand_written_costs(rows)["resolve_citations"] == (
        "Cost: 1 credit. State register citation: 3 credits when found."
    )


def test_register_record_fields_are_described_and_published() -> None:
    """The newer register fields are named to the model and exist in the API document."""
    root = pathlib.Path(__file__).resolve().parent
    spec = json.loads((root / "fixtures" / "openapi_us.json").read_text())
    related = spec["components"]["schemas"]["RelatedNotice"]["properties"]
    fields = ("volume", "issue", "issueDatePrecision", "filingDate")
    assert set(fields) <= set(related)
    issues = spec["paths"]["/api/v1/us/registers/{state}/issues"]["get"]
    names = {p["name"] for p in issues["parameters"]}
    assert {"issueDateFrom", "issueDateTo"} <= names

    source = (root.parent / "src" / "vaquill_mcp" / "us_tools.py").read_text()
    for word in (*fields, "attachmentsReadByOcr"):
        assert word in source


# ---- rulemaking: every page and every filter is reachable (2026-12-15) ----


async def _rulemaking_call(monkeypatch, respx_mock, path, tool, args):
    server = _mount(monkeypatch, respx_mock)
    route = respx_mock.get(f"{_BASE}{path}").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    await server.call_tool(tool, args)
    return route.calls.last.request.url.params


async def test_cfr_part_rulemaking_sends_years_limit_and_cursor(
    monkeypatch, respx_mock
) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/statutes/part/40/60/rulemaking",
        "search_federal_rulemaking",
        {"cfr_title": 40, "cfr_part": "60", "years": 5, "limit": 10, "cursor": "abc"},
    )
    assert (params["years"], params["limit"], params["cursor"]) == ("5", "10", "abc")


@pytest.mark.parametrize(
    "args",
    [
        {"cfr_title": 40, "cfr_part": "60", "agency_id": "EPA"},
        {"cfr_title": 40, "cfr_part": "60", "rin": "2060-AV16"},
        {"cfr_title": 40, "cfr_part": "60", "docket_type": "Rulemaking"},
        {"committee": "Standing", "agency_id": "EPA"},
        {"agency_id": "EPA", "years": 3},
        {"agency_id": "EPA", "section": "1.1"},
    ],
)
async def test_a_filter_the_path_ignores_is_refused(monkeypatch, respx_mock, args):
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError, match="do not apply"):
        await server.call_tool("search_federal_rulemaking", args)


async def test_docket_list_sends_has_rin(monkeypatch, respx_mock) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/rulemaking/dockets/list",
        "search_federal_rulemaking",
        {"has_rin": False, "agency_id": "EPA"},
    )
    assert params["hasRin"] == "false" and params["agencyId"] == "EPA"


async def test_committee_list_sends_docket_id(monkeypatch, respx_mock) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/rulemaking/committee-records/list",
        "search_federal_rulemaking",
        {"docket_id": "USC-RULES-CV-2024-0001"},
    )
    assert params["docketId"] == "USC-RULES-CV-2024-0001"


async def test_lsa_mode_reaches_the_lsa_route(monkeypatch, respx_mock) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/rulemaking/lsa",
        "search_federal_rulemaking",
        {
            "mode": "lsa",
            "cfr_title": 21,
            "cfr_part": "314",
            "section": "314.93",
            "from_month": "2020-01",
            "to_month": "2026-09",
            "change_type": "amended",
            "cursor": "c1",
        },
    )
    assert params["cfrTitle"] == "21" and params["cfrPart"] == "314"
    assert params["section"] == "314.93" and params["changeType"] == "amended"
    assert params["fromMonth"] == "2020-01" and params["toMonth"] == "2026-09"
    assert params["cursor"] == "c1"


async def test_lsa_mode_needs_a_part(monkeypatch, respx_mock) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError, match="cfr_title"):
        await server.call_tool("search_federal_rulemaking", {"mode": "lsa"})


async def test_coverage_mode_reaches_coverage(monkeypatch, respx_mock) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/rulemaking/coverage",
        "search_federal_rulemaking",
        {"mode": "coverage", "include_agencies": True},
    )
    assert params["include"] == "agencies"


async def test_committee_record_pages_are_followable(monkeypatch, respx_mock) -> None:
    params = await _rulemaking_call(
        monkeypatch,
        respx_mock,
        "/api/v1/us/rulemaking/committee-records/rcr_abc",
        "get_rulemaking_record",
        {"record_id": "rcr_abc", "page_from": 51, "page_limit": 100},
    )
    assert params["pageFrom"] == "51" and params["pageLimit"] == "100"


async def test_docket_documents_take_filters_and_paging(monkeypatch, respx_mock) -> None:
    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/us/rulemaking/dockets/EPA-HQ-OAR-2020-0001").mock(
        return_value=httpx.Response(200, json={"docketId": "x"})
    )
    docs = respx_mock.get(
        f"{_BASE}/api/v1/us/rulemaking/dockets/EPA-HQ-OAR-2020-0001/documents"
    ).mock(return_value=httpx.Response(200, json={"items": []}))
    await server.call_tool(
        "get_rulemaking_record",
        {
            "record_id": "EPA-HQ-OAR-2020-0001",
            "include_documents": True,
            "document_type": "Proposed Rule",
            "open_for_comment": True,
            "posted_from": "2020-01-01T00:00:00Z",
            "posted_to": "2021-01-01T00:00:00Z",
            "limit": 25,
            "cursor": "n1",
        },
    )
    p = docs.calls.last.request.url.params
    assert p["documentType"] == "Proposed Rule" and p["openForComment"] == "true"
    assert p["postedFrom"] == "2020-01-01T00:00:00Z" and p["postedTo"].startswith("2021")
    assert p["limit"] == "25" and p["cursor"] == "n1"


async def test_rin_agenda_takes_range_and_paging(monkeypatch, respx_mock) -> None:
    server = _mount(monkeypatch, respx_mock)
    respx_mock.get(f"{_BASE}/api/v1/us/rulemaking/rins/2060-AV16").mock(
        return_value=httpx.Response(200, json={"rin": "2060-AV16"})
    )
    agenda = respx_mock.get(f"{_BASE}/api/v1/us/rulemaking/rins/2060-AV16/agenda").mock(
        return_value=httpx.Response(200, json={"editions": []})
    )
    await server.call_tool(
        "get_rulemaking_record",
        {
            "record_id": "2060-AV16",
            "include_agenda": True,
            "agenda_from": "202010",
            "agenda_to": "202510",
            "limit": 10,
            "cursor": "n2",
        },
    )
    p = agenda.calls.last.request.url.params
    assert (p["from"], p["to"], p["limit"], p["cursor"]) == ("202010", "202510", "10", "n2")


@pytest.mark.parametrize(
    "args",
    [
        {"record_id": "EPA-HQ-OAR-2020-0001", "document_type": "Rule"},
        {"record_id": "EPA-HQ-OAR-2020-0001", "page_from": 2},
        {"record_id": "2060-AV16", "agenda_from": "202010"},
        {"record_id": "rcr_abc", "limit": 5},
        {"record_id": "EPA-HQ-OAR-2020-0001", "include_documents": True, "agenda_to": "2025"},
    ],
)
async def test_a_record_argument_that_would_be_ignored_is_refused(
    monkeypatch, respx_mock, args
) -> None:
    from fastmcp.exceptions import ToolError

    server = _mount(monkeypatch, respx_mock)
    with pytest.raises(ToolError, match="ignore"):
        await server.call_tool("get_rulemaking_record", args)


async def test_the_cfr_part_description_names_federal_register_documents(
    monkeypatch, respx_mock
) -> None:
    server = _mount(monkeypatch, respx_mock)
    tool = await server.get_tool("search_federal_rulemaking")
    assert "Federal Register documents" in tool.description
    assert "all activity" not in tool.description
