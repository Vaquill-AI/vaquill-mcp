"""Retired tool names answer with their replacement and add nothing to the catalogue."""

from __future__ import annotations

import asyncio
import json
import pathlib

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from vaquill_mcp import ops_alerts
from vaquill_mcp.retired_tools import RETIRED_TOOLS, moved_message

_SURFACE = pathlib.Path(__file__).resolve().parent / "fixtures" / "server_surface.json"
_PUBLISHED = {t["name"] for t in json.loads(_SURFACE.read_text())["US"]["tools"]}


def test_every_replacement_is_a_published_tool() -> None:
    missing = {old: new for old, (new, _hint) in RETIRED_TOOLS.items() if new not in _PUBLISHED}
    assert missing == {}


def test_no_retired_name_is_still_published() -> None:
    # A live tool must run, never be answered with "retired".
    assert set(RETIRED_TOOLS) & _PUBLISHED == set()


def test_an_unknown_name_is_not_treated_as_retired() -> None:
    assert moved_message("search_us_statutes") is None
    assert moved_message("no_such_tool") is None


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []
    monkeypatch.setattr(
        ops_alerts, "report", lambda kind, key, text: sent.append(text) or True
    )
    return sent


def _server() -> FastMCP:
    server = FastMCP("t")

    @server.tool
    def resolve_citations(citations: list[str]) -> str:
        return "resolved " + ",".join(citations)

    server.add_middleware(ops_alerts.FailureAlerts())
    return server


async def test_a_retired_name_answers_with_its_replacement(posted: list[str]) -> None:
    async with Client(_server()) as client:
        with pytest.raises(ToolError) as caught:
            await client.call_tool("resolve_statute_citation", {"citation": "42 U.S.C. 1983"})
    text = str(caught.value)
    assert "`resolve_citations`" in text
    assert "retired" in text
    assert len(posted) == 1
    assert "retired tool" in posted[0]
    assert "crashed" not in posted[0]


async def test_an_unknown_name_is_a_warning_not_a_crash(posted: list[str]) -> None:
    async with Client(_server()) as client:
        with pytest.raises(ToolError):
            await client.call_tool("no_such_tool", {})
    assert len(posted) == 1
    assert "unknown tool" in posted[0]
    assert "crashed" not in posted[0]


async def test_the_catalogue_and_live_calls_are_unchanged(posted: list[str]) -> None:
    async with Client(_server()) as client:
        names = [t.name for t in await client.list_tools()]
        result = await client.call_tool("resolve_citations", {"citations": ["a"]})
    assert names == ["resolve_citations"]
    assert result.data == "resolved a"
    assert posted == []


def test_module_runs_without_an_event_loop() -> None:
    # moved_message is plain text building; it must not need asyncio.
    assert asyncio.iscoroutinefunction(moved_message) is False
