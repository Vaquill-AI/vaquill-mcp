"""The regulatory server gets the retry transport and the Slack failure alerts."""

from __future__ import annotations

import asyncio

import httpx2
import pytest
from fastmcp import Client

from vaquill_mcp import ops_alerts, regulatory, remote
from vaquill_mcp.ordering import DeterministicToolOrder
from vaquill_mcp.regulatory import create_regulatory_server
from vaquill_mcp.remote import _RetryTransport

_HOOK = "https://hooks.example/mcp"


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    async def _post(webhook: str, text: str) -> None:
        assert webhook == _HOOK
        sent.append(text)

    monkeypatch.setenv(ops_alerts.WEBHOOK_ENV, _HOOK)
    monkeypatch.setattr(ops_alerts, "_webhook", lambda: _HOOK)
    monkeypatch.setattr(ops_alerts, "_post", _post)
    monkeypatch.setattr(ops_alerts, "_last_sent", {})
    monkeypatch.setattr(ops_alerts, "_held", {})
    return sent


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(remote.asyncio, "sleep", _sleep)


async def _drain() -> None:
    await asyncio.gather(*list(ops_alerts._pending))


def test_the_owned_client_uses_the_retry_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_key_test")
    seen: list[dict] = []
    real = httpx2.AsyncClient

    def _capture(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(regulatory.httpx2, "AsyncClient", _capture)
    create_regulatory_server()
    assert len(seen) == 1
    assert isinstance(getattr(seen[0]["transport"], "_inner", seen[0]["transport"]), _RetryTransport)


def test_the_server_has_failure_alerts_and_keeps_the_tool_order() -> None:
    server = create_regulatory_server(
        httpx2.AsyncClient(base_url="https://b.test")
    )
    kinds = [type(m) for m in server.middleware]
    assert ops_alerts.FailureAlerts in kinds
    assert DeterministicToolOrder in kinds


async def test_a_dead_backend_errors_and_alerts_once(
    posted: list[str], no_sleep: None
) -> None:
    def _down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    client = httpx2.AsyncClient(
        transport=_RetryTransport(httpx2.MockTransport(_down)),
        base_url="https://b.test",
    )
    server = create_regulatory_server(client)
    async with Client(server) as mcp_client:
        with pytest.raises(Exception):
            await mcp_client.call_tool(
                "get_regulatory_coverage", {}, raise_on_error=True
            )
    await _drain()
    assert len([line for line in posted if line.startswith("[MCP]")]) == 1
