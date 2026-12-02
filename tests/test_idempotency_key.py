"""The server, not the model, owns `Idempotency-Key` (2026-11-16: a copied example key 422'd 29 calls)."""

from __future__ import annotations

import httpx2
import pytest

from vaquill_mcp import remote
from vaquill_mcp.remote import _RetryTransport
from vaquill_mcp.server import _hide_params


def test_schema_hides_the_key_on_every_tool() -> None:
    schema = {
        "properties": {"q": {"type": "string"}, "Idempotency-Key": {"example": "3f9c2a1e"}},
        "required": ["q", "Idempotency-Key"],
    }
    out = _hide_params("any_tool", schema)
    assert "Idempotency-Key" not in out["properties"]
    assert out["required"] == ["q"]
    assert "q" in out["properties"]


def _client(seen: list[httpx2.Request], statuses: list[int]) -> httpx2.AsyncClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(statuses[min(len(seen), len(statuses)) - 1])

    return httpx2.AsyncClient(
        transport=_RetryTransport(httpx2.MockTransport(handler)), base_url="https://b.test"
    )


@pytest.fixture(autouse=True)
def _nosleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(remote.asyncio, "sleep", _sleep)


async def test_two_calls_get_different_keys() -> None:
    seen: list[httpx2.Request] = []
    client = _client(seen, [200])
    await client.post("/a", json={"x": 1})
    await client.post("/b", json={"x": 2})
    keys = [r.headers["Idempotency-Key"] for r in seen]
    assert len(set(keys)) == 2
    assert all(16 <= len(k) <= 255 for k in keys)


async def test_a_retried_request_keeps_its_key() -> None:
    seen: list[httpx2.Request] = []
    client = _client(seen, [503, 503, 200])
    response = await client.post("/a", json={"x": 1})
    assert response.status_code == 200
    assert len(seen) == 3
    assert len({r.headers["Idempotency-Key"] for r in seen}) == 1


async def test_get_gets_no_key_and_an_explicit_key_is_kept() -> None:
    seen: list[httpx2.Request] = []
    client = _client(seen, [200])
    await client.get("/a")
    await client.post("/a", headers={"Idempotency-Key": "k" * 20}, json={})
    assert "Idempotency-Key" not in seen[0].headers
    assert seen[1].headers["Idempotency-Key"] == "k" * 20
