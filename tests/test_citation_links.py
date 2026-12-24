"""Citation cards must open the publisher's page and carry the full citation."""

from __future__ import annotations

from fastmcp import FastMCP

from vaquill_mcp.citation_links import CitationReadyResults, present_records

_MIRROR = "https://statutes-us.vaquill.ai/state/ca/sections/X.txt"
_OFFICIAL = "https://leginfo.legislature.ca.gov/x"


def _record(**overrides):
    return {
        "actId": "STATE_CA_X",
        "citationShort": "Cal. Civ. Code § 1798.82",
        "title": "Section 1798.82",
        "sectionNumber": "1798.82",
        "textUrl": _MIRROR,
        "externalUrl": _OFFICIAL,
        "sourceUrl": _OFFICIAL,
        **overrides,
    }


def test_mirror_link_is_dropped_when_an_official_one_exists() -> None:
    out = present_records({"results": [{"section": _record()}]})
    section = out["results"][0]["section"]
    assert "textUrl" not in section
    assert section["sourceUrl"] == _OFFICIAL


def test_mirror_link_stays_when_it_is_the_only_one() -> None:
    assert present_records(_record(sourceUrl=None))["textUrl"] == _MIRROR


def test_publisher_file_links_are_kept() -> None:
    pdf = "https://www.govinfo.gov/x.pdf"
    assert present_records(_record(pdfUrl=pdf))["pdfUrl"] == pdf


def test_bare_section_title_becomes_the_citation() -> None:
    assert present_records(_record())["title"] == "Cal. Civ. Code § 1798.82"


def test_heading_is_led_by_the_citation_and_the_rule_is_idempotent() -> None:
    once = present_records(_record(title="Notification"))
    assert once["title"] == "Cal. Civ. Code § 1798.82: Notification"
    assert present_records(once) == once


def test_a_document_cited_by_its_own_title_is_not_named_twice() -> None:
    title = "Health Breach Notification Rule: The Basics for Business"
    cite = f"FTC Business guidance: {title}"
    assert present_records(_record(citationShort=cite, title=title))["title"] == cite


async def test_middleware_rewrites_structured_and_text_content() -> None:
    server = FastMCP("t")
    server.add_middleware(CitationReadyResults())

    @server.tool
    def lookup() -> dict:
        return {"section": _record()}

    result = await server.call_tool("lookup", {})
    assert "textUrl" not in result.structured_content["section"]
    assert _MIRROR not in result.content[0].text


async def test_a_stale_line_survives_when_the_middleware_is_innermost() -> None:
    # The servers register CitationReadyResults AFTER StaleNotice, which makes it the
    # inner layer: it rewrites the tool's own result first, then StaleNotice appends
    # its line. Registered the other way round, the rebuilt result would drop it.
    from vaquill_mcp.case_law_errors import StaleNotice

    server = FastMCP("t")
    server.add_middleware(StaleNotice())
    server.add_middleware(CitationReadyResults())

    @server.tool
    def lookup() -> dict:
        return {"section": _record(), "stale": True, "asOf": "2026-12-01T00:00:00Z"}

    result = await server.call_tool("lookup", {})
    assert "textUrl" not in result.structured_content["section"]
    assert len(result.content) == 2, [c.text[:80] for c in result.content]


def test_both_servers_register_the_middleware_after_stale_notice() -> None:
    import inspect

    from vaquill_mcp import remote, server

    for module in (server, remote):
        source = inspect.getsource(module)
        assert source.index("CitationReadyResults())") > source.index("StaleNotice())"), module
