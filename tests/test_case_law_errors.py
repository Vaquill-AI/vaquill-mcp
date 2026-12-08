"""Error text of the case-law citation tools: short, accurate, says what to do next."""

from __future__ import annotations

import json

import pytest
from fastmcp.exceptions import ToolError

from vaquill_mcp.case_law_errors import CaseLawErrorGuidance, friendly_message

_503 = 'HTTP error 503: Service Unavailable - {"detail":"x","requestId":"abc","type":"https://e"}'


def test_503_on_citations_points_to_direction_and_limit() -> None:
    text = friendly_message("get_case_citations", _503)
    assert text and "direction=cites" in text and "smaller limit" in text
    assert "Nothing was charged" in text
    assert "requestId" not in text and "<" not in text


def test_422_quotes_the_detail_and_the_allowed_values() -> None:
    raw = 'HTTP error 422: Unprocessable - {"detail":"direction must be cites or cited_by."}'
    text = friendly_message("get_case_citations", raw)
    assert (
        text
        and "direction must be cites or cited_by." in text
        and "limit is 1 to 100" in text
    )


def test_other_tools_and_statuses_are_left_alone() -> None:
    assert friendly_message("search_us_cases", _503) is None
    assert friendly_message("get_case_citations", "HTTP error 500: x") is None


class _Ctx:
    class message:  # noqa: N801
        name = "get_case_citations"


async def test_middleware_rewrites_and_other_errors_pass_through() -> None:
    async def _fail(_c):
        raise ToolError(_503)

    with pytest.raises(ToolError) as info:
        await CaseLawErrorGuidance().on_call_tool(_Ctx(), _fail)  # type: ignore[arg-type]
    assert "direction=cites" in str(info.value)

    async def _other(_c):
        raise ToolError("something else")

    with pytest.raises(ToolError, match="something else"):
        await CaseLawErrorGuidance().on_call_tool(_Ctx(), _other)  # type: ignore[arg-type]


async def test_stale_result_gets_one_short_line() -> None:
    import json

    import mcp.types as mt

    from vaquill_mcp.case_law_errors import StaleNotice

    class _Result:
        structured_content = None
        content = [
            mt.TextContent(
                type="text",
                text=json.dumps({"stale": True, "computedAt": "2026-12-02T08:00:00Z"}),
            )
        ]

    async def _ok(_c):
        return _Result

    out = await StaleNotice().on_call_tool(_Ctx(), _ok)  # type: ignore[arg-type]
    assert len(out.content) == 2 and "2026-12-02T08:00:00Z" in out.content[1].text
    assert "not charged" in out.content[1].text

    class _Fresh:
        structured_content = {"stale": False}
        content = [mt.TextContent(type="text", text="plain text")]

    async def _fresh(_c):
        return _Fresh

    assert len((await StaleNotice().on_call_tool(_Ctx(), _fresh)).content) == 1  # type: ignore[arg-type]


def test_read_timeout_has_a_floor_above_the_slowest_backend_answer(monkeypatch) -> None:
    from vaquill_mcp.config import get_timeout

    monkeypatch.setenv("VAQUILL_TIMEOUT", "5")
    assert get_timeout() >= 30
    monkeypatch.delenv("VAQUILL_TIMEOUT")
    assert get_timeout() >= 30


def test_422_names_the_refused_argument_not_limit_and_offset() -> None:
    """Audit 2026-12-08, finding 4: a bad case id read as a limit/offset problem."""
    body = {
        "detail": "Invalid request parameters",
        "errors": [
            {
                "loc": ["path", "case_id"],
                "msg": "String should match pattern '^USCASE_[0-9A-F]{20}$'",
                "type": "string_pattern_mismatch",
            }
        ],
        "status": 422,
    }
    text = "HTTP error 422: Unprocessable Entity - " + json.dumps(body)
    message = friendly_message("get_case_parentheticals", text)
    assert message is not None
    assert "`case_id`" in message and "USCASE_" in message and "search_us_cases" in message
    assert "limit" not in message and "offset" not in message


def test_422_on_limit_still_gives_the_limit_range() -> None:
    body = {"errors": [{"loc": ["query", "limit"], "msg": "Input should be less than or equal to 100"}]}
    message = friendly_message(
        "get_case_citations", "HTTP error 422: Unprocessable Entity - " + json.dumps(body)
    )
    assert message is not None
    assert "`limit`" in message and "limit is 1 to 100." in message
    assert "case id" not in message
