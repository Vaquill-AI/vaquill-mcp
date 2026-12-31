"""Each backend call names the address the hosted server received it from (`relay_headers`).

2026-12-30: unverified agent trial keys are limited per network where they are used, and
every key used through this server reached the backend from the overlay address, so the
limit never saw them. The server now passes on what it received and the backend judges it.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx2
import pytest

from vaquill_mcp import remote
from vaquill_mcp.relay_headers import (
    RELAY_CF_CONNECTING_IP,
    RELAY_FORWARDED_FOR,
    relay_headers,
)

CLIENT = "198.51.100.7"
CF_EDGE = "172.71.10.5"
TRAEFIK = "10.0.1.9"


def _scope(headers: list[tuple[str, str]], client: str | None = TRAEFIK) -> dict:
    return {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode("latin-1")) for k, v in headers],
        "client": (client, 51234) if client else None,
    }


def test_the_chain_ends_with_the_peer_and_cloudflare_address_is_kept() -> None:
    scope = _scope(
        [("X-Forwarded-For", f"{CLIENT}, {CF_EDGE}"), ("CF-Connecting-IP", CLIENT)]
    )
    assert relay_headers(scope) == {
        RELAY_FORWARDED_FOR: f"{CLIENT}, {CF_EDGE}, {TRAEFIK}",
        RELAY_CF_CONNECTING_IP: CLIENT,
    }


def test_repeated_forwarded_headers_join_left_to_right() -> None:
    scope = _scope([("X-Forwarded-For", "6.6.6.6"), ("X-Forwarded-For", CF_EDGE)])
    assert relay_headers(scope)[RELAY_FORWARDED_FOR] == f"6.6.6.6, {CF_EDGE}, {TRAEFIK}"


def test_an_unfit_entry_is_sent_as_unknown_never_dropped() -> None:
    """Dropping it would let the client-chosen entries to its left be read instead."""
    scope = _scope([("X-Forwarded-For", f"6.6.6.6, {'x' * 80}, {CF_EDGE}")])
    assert (
        relay_headers(scope)[RELAY_FORWARDED_FOR]
        == f"6.6.6.6, unknown, {CF_EDGE}, {TRAEFIK}"
    )


def test_a_long_chain_keeps_its_rightmost_entries() -> None:
    padded = ", ".join(f"192.0.2.{i}" for i in range(100))
    chain = relay_headers(_scope([("X-Forwarded-For", padded)]))[RELAY_FORWARDED_FOR]
    entries = chain.split(", ")
    assert len(entries) == 32
    assert entries[-1] == TRAEFIK


def test_a_direct_caller_is_its_own_chain() -> None:
    assert relay_headers(_scope([], client=CLIENT)) == {RELAY_FORWARDED_FOR: CLIENT}


@pytest.mark.parametrize("scope", [{}, {"headers": None, "client": None}, object()])
def test_nothing_to_say_is_an_empty_dict_never_an_error(scope) -> None:
    assert relay_headers(scope) == {}


async def test_the_outgoing_backend_call_carries_the_relay_headers(monkeypatch) -> None:
    inbound = SimpleNamespace(
        scope=_scope(
            [("X-Forwarded-For", f"{CLIENT}, {CF_EDGE}"), ("CF-Connecting-IP", CLIENT)]
        )
    )
    monkeypatch.setattr(remote, "get_http_request", lambda: inbound)
    monkeypatch.setattr(remote, "_oauth_subject", lambda: None)
    monkeypatch.setattr(remote, "_get_api_key", lambda: "vq_key_test")
    auth = remote._PerRequestBearerAuth(None)
    request = httpx2.Request("GET", "http://backend/api/v1/credits/balance")
    flow = auth.async_auth_flow(request)
    sent = await flow.__anext__()
    await flow.aclose()
    assert sent.headers[RELAY_FORWARDED_FOR] == f"{CLIENT}, {CF_EDGE}, {TRAEFIK}"
    assert sent.headers[RELAY_CF_CONNECTING_IP] == CLIENT
    assert sent.headers["Authorization"] == "Bearer vq_key_test"


def _no_request():
    raise RuntimeError("no active HTTP request")


@pytest.mark.parametrize(
    "context", [_no_request, lambda: object()], ids=["none", "no-scope"]
)
def test_without_an_inbound_request_nothing_is_added(monkeypatch, context) -> None:
    monkeypatch.setattr(remote, "get_http_request", context)
    request = httpx2.Request("GET", "http://backend/api/v1/credits/balance")
    remote._set_relay_headers(request)
    assert RELAY_FORWARDED_FOR not in request.headers
