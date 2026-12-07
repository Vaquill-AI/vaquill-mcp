"""in-mcp.vaquill.ai (VAQUILL_ORIGIN=india) gets the same resilience and alerting
wiring as the US server.

The India origin does not run `remote_main`; it runs `origin.build_app`, which
builds its two servers through `remote.create_remote_server("IN", ...)`. These
tests pin that every change made in `remote.py`, `ops_alerts.py` and
`registration_guard.py` reaches that path, so a future edit to `origin.py`
cannot quietly bypass it.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
import httpx2
import pytest
from fastmcp.exceptions import ToolError
from starlette.routing import Mount

from tests.surface_helpers import mock_spec_fetches
from tests.test_remote_dual_mount import _BASE, _spec
from vaquill_mcp import ops_alerts, origin, registration_guard, remote
from vaquill_mcp.remote import MissingApiKey, _RetryTransport


def _middleware_classes(app: Any) -> list[type]:
    """Every middleware class declared on an app and on any app mounted in it."""
    found: list[type] = [m.cls for m in getattr(app, "user_middleware", [])]
    for route in getattr(app, "routes", []):
        if isinstance(route, Mount):
            found.extend(_middleware_classes(route.app))
    return found


@pytest.fixture
def _live_india(monkeypatch: pytest.MonkeyPatch, respx_mock: Any) -> None:
    """Mock ONLY the India spec fetch.

    The shared `_live_api` fixture mocks the mounted (US) document, which an
    India-only build never fetches, and respx fails a test whose registered
    route was never called.
    """
    monkeypatch.setenv("VAQUILL_BASE_URL", _BASE)
    mock_spec_fetches(respx_mock, _BASE, _spec, ["IN"])
    respx_mock.get(url__regex=rf"{_BASE}/api/v1(/in)?/api-credits/pricing$").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> list[httpx2.AsyncClient]:
    """Record every AsyncClient `remote` builds."""
    built: list[httpx2.AsyncClient] = []
    real = httpx2.AsyncClient

    class _Spy(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(remote.httpx2, "AsyncClient", _Spy)
    return built


def test_both_india_servers_carry_the_failure_alerts(_live_india: None) -> None:
    for kwargs in ({}, {"auth": None}):
        server = remote.create_remote_server("IN", **kwargs)
        assert any(isinstance(m, ops_alerts.FailureAlerts) for m in server.middleware)


def test_the_india_backend_client_uses_the_retry_transport_and_big_pool(
    _live_india: None, clients: list[httpx2.AsyncClient]
) -> None:
    remote.create_remote_server("IN")
    backend = [c for c in clients if isinstance(getattr(c._transport, "_inner", c._transport), _RetryTransport)]
    assert backend, "no client with a _RetryTransport was built for IN"
    pool = getattr(backend[-1]._transport, "_inner", backend[-1]._transport)._inner._pool
    assert pool._max_connections == 1000
    assert pool._max_keepalive_connections == 200
    assert pool._keepalive_expiry == 30.0


def test_a_call_with_no_key_is_a_tool_error_for_india(
    _live_india: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_get_api_key` is module level, so the India server raises what US raises."""
    remote.create_remote_server("IN")

    class _Req:
        headers: dict = {}
        path_params = {"api_key": "_"}

    monkeypatch.setattr(remote, "get_http_request", lambda: _Req())
    with pytest.raises(MissingApiKey) as info:
        remote._get_api_key()
    assert isinstance(info.value, ToolError)
    assert info.value.log_level == logging.WARNING


def test_the_india_origin_app_rate_limits_registration_at_600(
    _live_india: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VAQUILL_OAUTH_REGISTER_LIMIT", raising=False)
    app = origin.build_app(origin.ORIGINS["india"])
    assert registration_guard.RegistrationRateLimit in _middleware_classes(app)
    assert registration_guard._DEFAULT_LIMIT == 600
    assert registration_guard.RegistrationRateLimit(None).limit == 600


@pytest.mark.parametrize("slug", ["regulatory", "tribunals"])
def test_the_hand_declared_origins_rate_limit_registration_at_600(
    slug: str, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """Built with the cost fetch stubbed, so no network is touched."""
    monkeypatch.delenv("VAQUILL_OAUTH_REGISTER_LIMIT", raising=False)
    monkeypatch.setenv("VAQUILL_BASE_URL", "https://api.vaquill.ai")
    real_resolve = origin._resolve

    def _resolve(o: origin.Origin) -> Any:
        factory, _ = real_resolve(o)
        return factory, lambda _base: {}

    monkeypatch.setattr(origin, "_resolve", _resolve)
    app = origin.build_app(origin.ORIGINS[slug])
    assert registration_guard.RegistrationRateLimit in _middleware_classes(app)
    assert registration_guard.RegistrationRateLimit(None).limit == 600


@pytest.mark.parametrize("slug", ["regulatory", "tribunals"])
def test_the_hosted_origin_client_retries_and_alerts(
    slug: str,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: Any,
    clients: list[httpx2.AsyncClient],
) -> None:
    """reg-mcp and tribunals-mcp serve through the client `build_app` makes.

    The factories build their own client only when handed none (local stdio),
    so the hosted servers get the retry transport only if this one has it.
    """
    monkeypatch.setenv("VAQUILL_BASE_URL", "https://api.vaquill.ai")
    real_resolve = origin._resolve

    def _resolve(o: origin.Origin) -> Any:
        factory, _ = real_resolve(o)
        return factory, lambda _base: {}

    monkeypatch.setattr(origin, "_resolve", _resolve)
    origin.build_app(origin.ORIGINS[slug])
    shared = [c for c in clients if isinstance(c.auth, remote._PerRequestBearerAuth)]
    assert len(shared) == 1, "build_app should make exactly one shared backend client"
    assert isinstance(getattr(shared[0]._transport, "_inner", shared[0]._transport), _RetryTransport)
    assert getattr(shared[0]._transport, "_inner", shared[0]._transport)._inner._pool._max_connections == 1000
