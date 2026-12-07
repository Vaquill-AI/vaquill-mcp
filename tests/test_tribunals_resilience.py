"""The hosted tribunals server shares the retry transport and Slack alerts."""

from __future__ import annotations

import httpx2
import pytest
from fastmcp import Client

from tests.test_ops_alerts import _drain, no_sleep, posted  # noqa: F401  (fixtures)
from vaquill_mcp import ops_alerts, remote, tribunals
from vaquill_mcp.ordering import DeterministicToolOrder
from vaquill_mcp.tribunals import create_tribunals_server


def test_the_owned_client_uses_the_retry_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test")
    captured: dict = {}
    real = httpx2.AsyncClient

    def _spy(*args, **kwargs):
        captured.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(tribunals.httpx2, "AsyncClient", _spy)
    create_tribunals_server()
    assert isinstance(getattr(captured["transport"], "_inner", captured["transport"]), remote._RetryTransport)
    assert captured["base_url"]
    assert captured["headers"]["User-Agent"].startswith("vaquill-mcp/")


def test_the_middleware_carries_alerts_and_the_tool_order() -> None:
    server = create_tribunals_server(httpx2.AsyncClient(base_url="https://b.test"))
    kinds = [type(m) for m in server.middleware]
    assert ops_alerts.FailureAlerts in kinds
    assert DeterministicToolOrder in kinds
    assert kinds.index(ops_alerts.FailureAlerts) > kinds.index(DeterministicToolOrder)


async def test_an_unreachable_backend_posts_exactly_one_line(
    posted: list[str], no_sleep: None  # noqa: F811
) -> None:
    calls: list[int] = []

    def _down(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ConnectError("refused", request=request)

    client = httpx2.AsyncClient(
        transport=remote._RetryTransport(httpx2.MockTransport(_down)),
        base_url="https://b.test",
    )
    server = create_tribunals_server(client)
    async with Client(server) as mcp_client:
        with pytest.raises(Exception):
            await mcp_client.call_tool("list_india_tribunal_forums", {})
    await _drain()
    assert len(calls) == 4
    assert len(posted) == 1
    assert "[MCP]" in posted[0]
    assert "ConnectError" in posted[0]
