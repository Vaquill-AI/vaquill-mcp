"""A client-metadata fetch that blips must not end a sign-in (cimd_resilience.py).

2026-12-10 08:01:45Z, in-mcp: one fetch of https://chatgpt.com/oauth/client.json
answered HTTP 302, FastMCP treated ChatGPT as unknown and the user saw "Client
Not Registered"; the retry 14 s later worked.
"""

from __future__ import annotations

import pytest
from fastmcp.server.auth.cimd import (
    CIMDDocument,
    CIMDFetcher,
    CIMDFetchError,
    CIMDValidationError,
)

from vaquill_mcp import cimd_resilience
from vaquill_mcp.cimd_resilience import ResilientCIMDFetcher
from tests.test_oauth import _provider

_URL = "https://chatgpt.com/oauth/client.json"
# The document chatgpt.com served on 2026-12-10, trimmed to what validation reads.
_DOC = CIMDDocument.model_validate(
    {
        "client_id": _URL,
        "client_name": "ChatGPT",
        "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
)


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Script FastMCP's own fetch: each call pops the next outcome (a doc or an exception)."""
    script: list[object] = []
    calls: list[int] = []

    async def _fetch(self, client_id_url: str) -> CIMDDocument:
        calls.append(1)
        outcome = script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome  # type: ignore[return-value]

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(CIMDFetcher, "fetch", _fetch)
    monkeypatch.setattr(cimd_resilience.asyncio, "sleep", _no_sleep)
    script.append(calls)  # type: ignore[arg-type]  # last item: the call log
    return script


def _calls(script: list[object]) -> list[int]:
    return script[-1]  # type: ignore[return-value]


def _queue(script: list[object], *outcomes: object) -> None:
    log = script.pop()
    script.extend(outcomes)
    script.append(log)


def _redirect() -> CIMDFetchError:
    return CIMDFetchError(f"HTTP 302 fetching {_URL}")


async def test_a_redirect_then_a_good_answer_signs_in(upstream: list[object]) -> None:
    _queue(upstream, _redirect(), _DOC)
    assert await ResilientCIMDFetcher().fetch(_URL) is _DOC
    assert len(_calls(upstream)) == 2


async def test_three_failures_with_no_earlier_copy_still_fail(upstream: list[object]) -> None:
    _queue(upstream, _redirect(), _redirect(), _redirect())
    with pytest.raises(CIMDFetchError):
        await ResilientCIMDFetcher().fetch(_URL)
    assert len(_calls(upstream)) == 3


async def test_three_failures_fall_back_to_the_last_good_document(
    upstream: list[object],
) -> None:
    fetcher = ResilientCIMDFetcher()
    _queue(upstream, _DOC, _redirect(), _redirect(), _redirect())
    assert await fetcher.fetch(_URL) is _DOC
    assert await fetcher.fetch(_URL) is _DOC


async def test_the_last_good_copy_expires(
    upstream: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = ResilientCIMDFetcher()
    _queue(upstream, _DOC, _redirect(), _redirect(), _redirect())
    await fetcher.fetch(_URL)
    later = cimd_resilience._wall() + cimd_resilience.LAST_GOOD_WINDOW_S + 1
    monkeypatch.setattr(cimd_resilience, "_wall", lambda: later)
    with pytest.raises(CIMDFetchError):
        await fetcher.fetch(_URL)


async def test_an_invalid_document_is_neither_retried_nor_masked(
    upstream: list[object],
) -> None:
    # A document that arrived but fails validation is the publisher's answer, not a blip.
    fetcher = ResilientCIMDFetcher()
    _queue(upstream, _DOC, CIMDValidationError("CIMD client_id mismatch"))
    await fetcher.fetch(_URL)
    with pytest.raises(CIMDValidationError):
        await fetcher.fetch(_URL)
    assert len(_calls(upstream)) == 2


async def test_retries_stop_at_the_time_budget(
    upstream: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A slow publisher must not hold the authorize request through every retry.
    clock = iter([0.0, cimd_resilience.RETRY_BUDGET_S + 1])
    monkeypatch.setattr(cimd_resilience, "_monotonic", lambda: next(clock))
    _queue(upstream, CIMDFetchError("timed out"), _DOC)
    with pytest.raises(CIMDFetchError):
        await ResilientCIMDFetcher().fetch(_URL)
    assert len(_calls(upstream)) == 1


def test_the_live_proxy_uses_the_resilient_fetcher(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pins the two private FastMCP attributes `install` reaches; an upgrade that
    # renames either must fail here, not silently drop the retry in production.
    proxy = _provider(monkeypatch)
    assert isinstance(proxy._cimd_manager._fetcher, ResilientCIMDFetcher)


def test_install_is_a_no_op_without_cimd() -> None:
    class _NoCimd:
        _cimd_manager = None

    assert cimd_resilience.install(_NoCimd()) is False
