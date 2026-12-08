"""Missing-key errors, bounded backend retry and the connection pool of remote.py."""

from __future__ import annotations

import email.utils
import time

import httpx2
import pytest
from fastmcp.exceptions import ToolError

from vaquill_mcp.case_search_lock import CaseSearchSerializingTransport
from vaquill_mcp import remote
from vaquill_mcp.remote import MissingApiKey, _RetryTransport


def _raise_no_context() -> None:
    raise RuntimeError("no request")


def test_missing_key_is_an_actionable_tool_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Req:
        headers: dict = {}
        path_params = {"api_key": "_"}

    monkeypatch.setattr(remote, "get_http_request", lambda: _Req())
    with pytest.raises(MissingApiKey) as info:
        remote._get_api_key()
    exc = info.value
    assert isinstance(exc, ToolError)
    assert isinstance(exc, ValueError)
    assert "https://vaquill.ai/developer" in str(exc)
    # `<host>/s/<key>` with nothing after it; `/s/<key>/mcp` is a 404 (2026-12-08).
    assert "/s/<your vq_key_> with" in str(exc) and "/s/<your vq_key_>/mcp" not in str(exc)
    # FastMCP logs a ToolError at its log_level without a traceback.
    import logging

    assert exc.log_level == logging.WARNING


def test_no_http_context_is_the_same_clean_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(remote, "get_http_request", _raise_no_context)
    with pytest.raises(MissingApiKey):
        remote._get_api_key()


def test_a_bearer_or_path_key_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Bearer:
        headers = {"authorization": "Bearer vq_key_h"}
        path_params: dict = {}

    class _Path:
        headers: dict = {}
        path_params = {"api_key": "vq_key_p"}

    monkeypatch.setattr(remote, "get_http_request", lambda: _Bearer())
    assert remote._get_api_key() == "vq_key_h"
    monkeypatch.setattr(remote, "get_http_request", lambda: _Path())
    assert remote._get_api_key() == "vq_key_p"


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []

    async def _sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(remote.asyncio, "sleep", _sleep)
    return recorded


def _client(handler) -> tuple[httpx2.AsyncClient, list[int]]:
    calls: list[int] = []

    def _wrapped(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return handler(request, len(calls))

    client = httpx2.AsyncClient(
        transport=_RetryTransport(httpx2.MockTransport(_wrapped)),
        base_url="https://b.test",
    )
    return client, calls


async def test_503_then_200_retries_once(sleeps: list[float]) -> None:
    client, calls = _client(
        lambda _r, n: httpx2.Response(503)
        if n == 1
        else httpx2.Response(200, json={"ok": 1})
    )
    response = await client.post("/x", json={"a": 1})
    assert response.status_code == 200
    assert len(calls) == 2
    assert len(sleeps) == 1


async def test_retry_after_seconds_is_honoured_and_a_long_one_is_returned(sleeps: list[float]) -> None:
    client, _ = _client(
        lambda _r, n: httpx2.Response(429, headers={"Retry-After": "1"})
        if n == 1
        else httpx2.Response(429, headers={"Retry-After": "999"})
        if n == 2
        else httpx2.Response(200)
    )
    response = await client.get("/x")
    # 1 s is waited out; 999 s is longer than the cap, so that 429 reaches the caller.
    assert response.status_code == 429
    assert sleeps == [1.0]


async def test_retry_after_http_date_is_parsed(sleeps: list[float]) -> None:
    when = email.utils.formatdate(time.time() + 3, usegmt=True)
    client, _ = _client(
        lambda _r, n: httpx2.Response(503, headers={"Retry-After": when})
        if n == 1
        else httpx2.Response(200)
    )
    await client.get("/x")
    assert 1.5 <= sleeps[0] <= 3.5


async def test_504_is_never_retried(sleeps: list[float]) -> None:
    client, calls = _client(lambda _r, _n: httpx2.Response(504))
    response = await client.get("/x")
    assert response.status_code == 504
    assert len(calls) == 1
    assert sleeps == []


async def test_persistent_503_stops_after_three_retries(sleeps: list[float]) -> None:
    client, calls = _client(lambda _r, _n: httpx2.Response(503))
    response = await client.get("/x")
    assert response.status_code == 503
    assert len(calls) == 4
    assert len(sleeps) == 3


async def test_total_sleep_budget_is_respected(
    sleeps: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote, "_TOTAL_SLEEP_BUDGET_S", 10.0)
    client, calls = _client(
        lambda _r, _n: httpx2.Response(503, headers={"Retry-After": "8"})
    )
    response = await client.get("/x")
    assert response.status_code == 503
    assert sleeps == [8.0]
    assert len(calls) == 2


async def test_connect_error_is_retried(sleeps: list[float]) -> None:
    def handler(request: httpx2.Request, n: int) -> httpx2.Response:
        if n == 1:
            raise httpx2.ConnectError("down", request=request)
        return httpx2.Response(200)

    client, calls = _client(handler)
    assert (await client.get("/x")).status_code == 200
    assert len(calls) == 2


async def test_read_timeout_is_not_retried(sleeps: list[float]) -> None:
    def handler(request: httpx2.Request, _n: int) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    client, calls = _client(handler)
    with pytest.raises(httpx2.ReadTimeout):
        await client.get("/x")
    assert len(calls) == 1


def test_the_pool_limits_are_explicit_and_generous() -> None:
    outer = remote._build_transport()
    # The per-key case-search lock wraps the retry layer (case_search_lock.py).
    assert isinstance(outer, CaseSearchSerializingTransport)
    transport = outer._inner
    assert isinstance(transport, _RetryTransport)
    pool = transport._inner._pool
    assert pool._max_connections == 1000
    assert pool._max_keepalive_connections == 200
    assert pool._keepalive_expiry == 30.0


_CASE = "/api/v1/us/cases/USCASE_X/citations"


async def test_case_law_503_is_never_retried(sleeps: list[float]) -> None:
    client, calls = _client(lambda _r, n: httpx2.Response(503, headers={"retry-after": "5"}))
    response = await client.get(_CASE)
    assert response.status_code == 503
    assert len(calls) == 1
    assert sleeps == []


async def test_503_saying_the_query_timed_out_is_not_retried(sleeps: list[float]) -> None:
    client, calls = _client(
        lambda _r, n: httpx2.Response(503, json={"detail": "The query timed out."})
    )
    response = await client.get("/api/v1/us/statutes/search")
    assert response.status_code == 503
    assert len(calls) == 1


async def test_other_503_still_retries(sleeps: list[float]) -> None:
    client, calls = _client(
        lambda _r, n: httpx2.Response(503) if n == 1 else httpx2.Response(200, json={})
    )
    response = await client.get("/api/v1/us/statutes/search")
    assert response.status_code == 200
    assert len(calls) == 2


async def test_long_retry_after_is_not_cut_short(sleeps: list[float]) -> None:
    client, calls = _client(lambda _r, n: httpx2.Response(429, headers={"retry-after": "60"}))
    response = await client.get("/api/v1/us/statutes/search")
    assert response.status_code == 429
    assert len(calls) == 1
    assert sleeps == []


async def test_edge_502_on_case_law_still_retries(sleeps: list[float]) -> None:
    client, calls = _client(
        lambda _r, n: httpx2.Response(502) if n == 1 else httpx2.Response(200, json={})
    )
    assert (await client.get(_CASE)).status_code == 200
    assert len(calls) == 2


def test_the_missing_key_text_names_this_hosts_key_url(monkeypatch) -> None:
    from vaquill_mcp import remote

    monkeypatch.setenv("VAQUILL_PUBLIC_URL", "https://in-mcp.vaquill.ai/")
    text = remote._missing_key_message()
    assert "https://in-mcp.vaquill.ai/s/<your vq_key_> " in text
    assert "mcp.vaquill.ai/s" not in text.replace("in-mcp.vaquill.ai/s", "")
