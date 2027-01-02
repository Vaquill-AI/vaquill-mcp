"""Our own refresh and measurement times never reach a model (owner, 2026-12-16).

The guard at the top reads every published OpenAPI fixture, so a new date-like
field fails here until someone decides whether it is our time (mask it) or the
law's own date (list it in `_KEPT` with the reason).
"""

from __future__ import annotations

import json
import pathlib
import re

import httpx
import httpx2
import pytest
from fastmcp import Client, FastMCP

from vaquill_mcp.freshness_mask import (
    MASKED_KEYS,
    STRING_ONLY_KEYS,
    FreshnessMask,
    mask,
    mask_schema,
)
from vaquill_mcp.config import _SPEC_PATHS
from vaquill_mcp.regulatory import create_regulatory_server
from vaquill_mcp.remote import create_remote_server
from vaquill_mcp.server import create_server

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
_SPECS = sorted(_FIXTURES.glob("openapi_*.json"))
_BASE = "https://api.vaquill.ai"

#: A property name that reads as a time or a run of ours.
_DATE_LIKE = re.compile(
    r"(At|On|AsOf|Date|Through|Year)$|^asOf$"
    r"|[Rr]efresh|[Cc]hecked|[Ff]etched|[Cc]ollected|[Ii]ngested|[Mm]easured|[Rr]etrieved"
)

#: Date-like names that stay, each because it is NOT a time of our collection work.
_KEPT: frozenset[str] = frozenset(
    {
        # The law's or the publisher's own dates.
        "actYear", "actionDate", "adoptedAfterCurrentThrough", "adoptedDate",
        "amendingActYear", "amendmentDate", "approvedDate", "crsVersionDate",
        "currencyYear", "currentThrough", "decisionDate", "docDate", "documentDate",
        "earliestApprovedDate", "earliestYear", "effectiveDate", "effectiveOn",
        "enactmentDate", "endDate", "expirationDate", "filedDate", "filedOn",
        "filingDate", "firstDecisionYear", "firstIssueDate", "firstPostedAt",
        "firstYear", "frCommentsCloseOn", "frEffectiveOn", "frPublicationDate",
        "hearingDate", "historyEffectiveDate", "introducedDate", "issueDate", "signedOn",
        "issuedOn", "issuedOnHijri", "hijriYear", "lastAmendedDate", "lastAmendedYear", "lastIssueDate",
        "lastModifiedAt", "lastYear", "latestActionDate", "latestApprovedDate",
        "latestPostedAt", "latestYear", "meetingDate", "modifyDate",
        "newestDecisionDate", "newestPublishedDate", "notifiedDate", "numberingYear",
        "oldestPublishedDate", "orderDate", "originalEnactmentDate", "postedAt",
        "printedOn", "publicationDate", "publishedDate", "publishedOn",
        "publisherUpdatedOn", "releaseDate", "repealedByYear", "reportYear",
        "reportedYear", "rescindedOn", "resolvedEditionYear", "reviewDate", "runDate",
        # The day the states signed a treaty.
        "signedOn",
        "scheduledEditionYear", "sessionLastYear", "signedDate", "signingDate",
        "sourceChangedOn", "sourcePublishedDate", "startDate", "statusAsOf",
        "statusDate", "versionDate", "voteDate", "withdrawnAt", "withdrawnDate",
        "commentEndAt", "commentOpenOn", "commentStartAt", "joinedDate", "degreeYear",
        "matchNoteYear", "byYear", "publishesSourceChangedOn",
        # A request field (the date the caller's conduct belongs to).
        "asAtDate",
        # The date of a change to the law, or the bound of the change record; a change
        # list without them cannot be read.
        "detectedAt", "captureBeganAt",
        # The caller's own objects: keys, watches, deliveries, uploads.
        "createdAt", "expiresAt", "lastNotifiedAt", "attemptedAt", "firedAt",
        "completedAt",
        # Not a date at all: counts, flags and ids whose names match the pattern.
        "collected", "collectedCount", "countsMeasured", "crossReferencesCfrChecked",
        "positionsCollected", "refreshLogId", "eventsWithDate",
    }
)


def _property_names(node: object, out: set[str]) -> set[str]:
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            out.update(props)
        for value in node.values():
            _property_names(value, out)
    elif isinstance(node, list):
        for value in node:
            _property_names(value, out)
    return out


def _published_names() -> set[str]:
    names: set[str] = set()
    for path in _SPECS:
        _property_names(json.loads(path.read_text()), names)
    return names


def test_every_date_like_field_is_decided() -> None:
    assert _SPECS, "no OpenAPI fixtures found"
    undecided = sorted(
        name
        for name in _published_names()
        if _DATE_LIKE.search(name) and name not in MASKED_KEYS | STRING_ONLY_KEYS | _KEPT
    )
    assert not undecided, (
        "date-like fields neither masked (freshness_mask.MASKED_KEYS) nor kept as the "
        f"law's own date (_KEPT here): {undecided}"
    )


def test_masked_and_kept_never_overlap() -> None:
    assert not (MASKED_KEYS | STRING_ONLY_KEYS) & _KEPT


def test_mask_drops_our_times_at_any_depth_and_keeps_the_law() -> None:
    payload = {
        "measuredAt": "2026-12-16T00:00:00Z",
        "asOf": "2026-12-16T00:00:00Z",
        "results": [
            {
                "id": "x",
                "updatedAt": "2026-12-15T00:00:00Z",
                "currentThrough": "2026 Regular Session",
                "statusAsOf": "2026-11-01",
                "provenance": {"collectedAt": "2026-12-15T00:00:00Z", "url": "u"},
            }
        ],
        "body": {"asOf": {"isBounded": True, "engine": "archive"}},
    }
    original = json.loads(json.dumps(payload))
    assert mask(payload) == {
        "results": [
            {
                "id": "x",
                "currentThrough": "2026 Regular Session",
                "statusAsOf": "2026-11-01",
                "provenance": {"url": "u"},
            }
        ],
        "body": {"asOf": {"isBounded": True, "engine": "archive"}},
    }
    assert payload == original


def test_mask_schema_drops_properties_and_required() -> None:
    schema = {
        "type": "object",
        "properties": {"id": {"type": "string"}, "measuredAt": {"type": "string"}},
        "required": ["id", "measuredAt"],
        "$defs": {"Row": {"properties": {"fetchedAt": {}, "name": {}}}},
    }
    assert mask_schema(schema) == {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
        "$defs": {"Row": {"properties": {"name": {}}}},
    }


def _toy() -> FastMCP:
    server = FastMCP("toy")

    @server.tool
    def coverage() -> dict:
        return {"total": 3, "measuredAt": "2026-12-16T00:00:00Z", "latestYear": 2026}

    @server.tool
    def plain() -> dict:
        return {"total": 3}

    server.add_middleware(FreshnessMask())
    return server


async def test_middleware_masks_structured_and_text() -> None:
    async with Client(_toy()) as client:
        result = await client.call_tool("coverage", {})
        untouched = await client.call_tool("plain", {})
    assert result.structured_content == {"total": 3, "latestYear": 2026}
    assert "measuredAt" not in result.content[0].text
    assert json.loads(result.content[0].text) == {"total": 3, "latestYear": 2026}
    assert untouched.structured_content == {"total": 3}


async def test_hosted_and_stdio_servers_mask_every_tool(monkeypatch, respx_mock) -> None:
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
    respx_mock.get(f"{_BASE}/api/v1/us/statutes/coverage").mock(
        return_value=httpx.Response(
            200,
            json={"measuredAt": "2026-12-16T00:00:00Z", "totalSections": 5},
        )
    )
    async with Client(create_server("US")) as client:
        tools = await client.list_tools()
        result = await client.call_tool("list_law_sources", {})
        resource = await client.read_resource("vaquill://us/coverage")
    for tool in tools:
        listed = json.dumps(tool.output_schema or {})
        assert not any(f'"{key}"' in listed for key in MASKED_KEYS), tool.name
    assert result.structured_content == {"totalSections": 5}
    assert json.loads(resource[0].text) == {"totalSections": 5}


_SPEC_FIXTURE = {"US": "openapi_us.json", "IN": "openapi_in.json", "GCC": "openapi_gcc.json"}


@pytest.mark.parametrize("jurisdiction", sorted(_SPEC_FIXTURE))
@pytest.mark.parametrize("build", [create_server, create_remote_server], ids=["stdio", "hosted"])
def test_every_server_registers_the_mask(build, jurisdiction, monkeypatch, respx_mock) -> None:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test")
    monkeypatch.setenv("VAQUILL_BASE_URL", _BASE)
    document = json.loads((_FIXTURES / _SPEC_FIXTURE[jurisdiction]).read_text())
    respx_mock.get(f"{_BASE}{_SPEC_PATHS[jurisdiction]}").mock(
        return_value=httpx.Response(200, json=document)
    )
    respx_mock.get(url__regex=rf"{_BASE}/api/v1(/in|/gcc)?/api-credits/pricing(/all)?$").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )
    server = build(jurisdiction)
    assert any(isinstance(m, FreshnessMask) for m in server.middleware)


def test_the_regulatory_server_registers_the_mask() -> None:
    server = create_regulatory_server(httpx2.AsyncClient(base_url=_BASE))
    assert any(isinstance(m, FreshnessMask) for m in server.middleware)
