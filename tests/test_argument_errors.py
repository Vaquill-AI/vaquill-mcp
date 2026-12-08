"""Bad arguments are answered in one actionable line (audit 2026-12-08, finding 5)."""

from __future__ import annotations

import httpx2
import pytest
from fastmcp import Client

from vaquill_mcp import ops_alerts, regulatory
from vaquill_mcp.argument_errors import describe


def _server():
    return regulatory.create_regulatory_server(httpx2.AsyncClient(base_url="https://api.invalid"))


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({"id": "abc"}, "`id`: input should be a valid integer"),
        ({}, "`id` is required."),
    ],
)
async def test_the_answer_names_the_argument_without_pydantic_noise(args, needle) -> None:
    async with Client(_server()) as client:
        result = await client.call_tool("get_regulatory_document", args, raise_on_error=False)
    text = result.content[0].text
    assert result.is_error
    assert needle in text
    assert "call get_regulatory_document again" in text
    for noise in ("errors.pydantic.dev", "validation error for", "input_type", "[type="):
        assert noise not in text, noise


async def test_the_alert_still_files_it_as_the_clients_mistake(monkeypatch) -> None:
    kinds: list[str] = []
    monkeypatch.setattr(ops_alerts, "report", lambda kind, key, summary: kinds.append(kind) or True)
    async with Client(_server()) as client:
        await client.call_tool("get_regulatory_document", {"id": "abc"}, raise_on_error=False)
    assert kinds == ["bad_arguments"]


def test_describe_covers_unknown_and_long_values() -> None:
    text = describe(
        "t",
        [
            {"type": "unexpected_keyword_argument", "loc": ("foo",), "msg": "x"},
            {"type": "string_too_long", "loc": ("q",), "msg": "String should have at most 5 characters", "input": "y" * 500},
        ],
    )
    assert "`foo` is not a parameter of this tool." in text
    assert "`q`: string should have at most 5 characters (got 'yyy" in text
    assert "y" * 100 not in text


@pytest.mark.parametrize(
    ("tool", "args", "needle"),
    [
        ("get_credit_usage", {"days": "lots"}, "`days`"),  # hand-written (us_tools.py)
        ("get_us_case", {}, "is required"),  # hand-written, missing argument
        ("count_statute_sections", {"unknownArg": 1}, "count_statute_sections"),  # generated
    ],
)
async def test_the_us_server_answers_the_same_way(monkeypatch, respx_mock, tool, args, needle) -> None:
    from tests.test_us_tools import _mount

    async with Client(_mount(monkeypatch, respx_mock)) as client:
        result = await client.call_tool(tool, args, raise_on_error=False)
    text = result.content[0].text
    assert result.is_error and needle in text and "errors.pydantic.dev" not in text
