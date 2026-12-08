"""A refused key reads as one sentence on the US and India servers (audit 2026-12-08, finding 6)."""

from __future__ import annotations

import httpx
import pytest
from fastmcp import Client

from tests.test_remote_dual_mount import _live_api  # noqa: F401  (fixture)
from tests.test_us_tools import _mount
from vaquill_mcp.credential_errors import CredentialErrors, _status

_PROBLEM = {"detail": "Invalid API key", "status": 401, "requestId": "r1", "type": "https://e"}


@pytest.mark.parametrize(
    ("tool", "args", "route"),
    [
        ("get_us_case", {"case_ids": ["USCASE_1C4EE9310C9D69E89F2E"]}, "/api/v1/us/cases/USCASE_1C4EE9310C9D69E89F2E"),
        ("list_us_courts", {}, "/api/v1/us/courts"),
    ],
)
async def test_a_401_is_one_actionable_sentence(monkeypatch, respx_mock, tool, args, route) -> None:
    server = _mount(monkeypatch, respx_mock)
    respx_mock.route(host="api.vaquill.ai", path__startswith=route).mock(
        return_value=httpx.Response(401, json=_PROBLEM)
    )
    async with Client(server) as client:
        result = await client.call_tool(tool, args, raise_on_error=False)
    text = result.content[0].text
    assert result.is_error
    assert "(401)" in text and "VAQUILL_API_KEY" in text and "Do not retry" in text
    assert "requestId" not in text and "{" not in text


def test_other_statuses_are_left_alone() -> None:
    assert _status(RuntimeError("HTTP error 404: Not Found")) is None
    assert _status(RuntimeError("401: Invalid API key")) == 401
    assert CredentialErrors().text.startswith("Vaquill did not accept")


def test_the_remote_server_installs_both_error_layers_outside_the_alerts(_live_api) -> None:  # noqa: F811
    """Outside FailureAlerts, so the alert still sees each raw exception."""
    from vaquill_mcp import ops_alerts, remote
    from vaquill_mcp.argument_errors import ReadableArgumentErrors

    order = [type(m) for m in remote.create_remote_server("US").middleware]
    alerts = order.index(ops_alerts.FailureAlerts)
    assert order.index(ReadableArgumentErrors) < alerts
    assert order.index(CredentialErrors) < alerts
