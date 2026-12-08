"""A token one host issues is refused by another (audit 2026-12-08, finding 9).

mcp, in-mcp and reg-mcp sign with keys derived from the SAME upstream client,
so the signature alone does not tell them apart. The proxy binds each token to
its own resource (VAQUILL_PUBLIC_URL); that binding is the only thing stopping
a US connection's token from being replayed against India, and the reverse.
"""

from __future__ import annotations

import time

import pytest

from tests.test_oauth import _OAUTH_ENV
from vaquill_mcp.oauth import build_auth_provider

_HOSTS = ("https://mcp.vaquill.ai", "https://in-mcp.vaquill.ai", "https://reg-mcp.vaquill.ai")


def _proxy(monkeypatch: pytest.MonkeyPatch, public_url: str):
    for name, value in _OAUTH_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("VAQUILL_PUBLIC_URL", public_url)
    auth = build_auth_provider()
    assert auth is not None
    proxy = auth.server
    proxy.set_mcp_path("/mcp")
    return proxy


async def _grant(proxy, jti: str) -> str:
    """An access token as `proxy` issues it, with its upstream half stored and valid."""
    from fastmcp.server.auth.oauth_proxy.models import JTIMapping, UpstreamTokenSet

    now = time.time()
    await proxy._upstream_token_store.put(
        key="u1",
        value=UpstreamTokenSet(
            upstream_token_id="u1", access_token="up-at", refresh_token="up-rt",
            refresh_token_expires_at=now + 3600, expires_at=now + 3600, token_type="Bearer",
            scope="offline_access", client_id="c1", created_at=now,
        ),
        ttl=3600,
    )
    await proxy._jti_mapping_store.put(
        key=jti, value=JTIMapping(jti=jti, upstream_token_id="u1", created_at=now), ttl=3600
    )
    return proxy.jwt_issuer.issue_access_token(
        client_id="c1", scopes=["offline_access"], jti=jti, expires_in=3600,
        upstream_claims=None,
    )


@pytest.mark.parametrize("issuer_url", _HOSTS)
@pytest.mark.parametrize("verifier_url", _HOSTS)
async def test_a_token_is_accepted_only_by_the_host_that_issued_it(
    monkeypatch, issuer_url: str, verifier_url: str
) -> None:
    from mcp.server.auth.provider import AccessToken

    issuer = _proxy(monkeypatch, issuer_url)
    verifier = _proxy(monkeypatch, verifier_url)

    async def upstream_ok(token):
        return AccessToken(token=token, client_id="c1", scopes=["offline_access"])

    for proxy in (issuer, verifier):
        monkeypatch.setattr(proxy._token_validator, "verify_token", upstream_ok)

    token = await _grant(issuer, "j1")
    await _grant(verifier, "j1")  # same jti and upstream record on the other host too

    assert await issuer.load_access_token(token) is not None
    loaded = await verifier.load_access_token(token)
    if issuer_url == verifier_url:
        assert loaded is not None
    else:
        assert loaded is None, f"{verifier_url} accepted a token issued by {issuer_url}"
