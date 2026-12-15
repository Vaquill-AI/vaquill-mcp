"""Every deployed origin answers the directory's domain-verification challenge.

Until 2026-12-08 only `remote_main` (mcp.vaquill.ai) declared the route, so
in-mcp.vaquill.ai and reg-mcp.vaquill.ai answered 404 and could not be submitted
to the ChatGPT app directory. The route now lives in `domain_verification` and
every origin app declares it before its root mount.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from starlette.routing import Mount, Route

from tests.surface_helpers import mock_spec_fetches
from tests.test_remote_dual_mount import _BASE, _spec
from vaquill_mcp import origin
from vaquill_mcp.domain_verification import CHALLENGE_ENV, CHALLENGE_PATH


def _origin_app(slug: str, monkeypatch: pytest.MonkeyPatch, respx_mock: Any) -> Any:
    """Build an origin app with the cost fetch stubbed and the spec mocked.

    The India and GCC origins read their OpenAPI documents at build time; the regulatory
    origin declares its tools by hand and fetches nothing.
    """
    monkeypatch.setenv("VAQUILL_BASE_URL", _BASE)
    if slug == "india":
        mock_spec_fetches(respx_mock, _BASE, _spec, ["IN"])
        respx_mock.get(url__regex=rf"{_BASE}/api/v1(/in)?/api-credits/pricing$").mock(
            return_value=httpx.Response(200, json={"costs": []})
        )
    if slug == "gcc":
        # One document and one price list per live GCC country, merged at build time.
        mock_spec_fetches(respx_mock, _BASE, _spec, ["GCC"])
        respx_mock.get(url__regex=rf"{_BASE}/api/v1/ae/api-credits/pricing$").mock(
            return_value=httpx.Response(200, json={"costs": []})
        )
    real_resolve = origin._resolve

    def _resolve(o: origin.Origin) -> Any:
        factory, _ = real_resolve(o)
        return factory, lambda _base: {}

    monkeypatch.setattr(origin, "_resolve", _resolve)
    return origin.build_app(origin.ORIGINS[slug])


def _challenge_endpoint(app: Any) -> Any:
    """The challenge handler, asserting it precedes every Mount.

    A Mount matches on prefix and Starlette never falls through, so a route
    declared after Mount("/") is unreachable.
    """
    for route in app.routes:
        if isinstance(route, Mount):
            pytest.fail(f"{CHALLENGE_PATH} is declared after the mount {route.path!r}")
        if isinstance(route, Route) and route.path == CHALLENGE_PATH:
            return route.endpoint
    pytest.fail(f"{CHALLENGE_PATH} is not routed")


@pytest.mark.parametrize("slug", sorted(origin.ORIGINS))
def test_every_origin_routes_the_challenge_before_its_mounts(
    slug: str, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    _challenge_endpoint(_origin_app(slug, monkeypatch, respx_mock))


@pytest.mark.parametrize("slug", sorted(origin.ORIGINS))
async def test_every_origin_serves_its_own_token_and_404s_without_one(
    slug: str, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """Exact token as text/plain when set, 404 when unset.

    Called directly rather than through a TestClient so the origin's lifespan
    (which fetches the live spec) never runs.
    """
    endpoint = _challenge_endpoint(_origin_app(slug, monkeypatch, respx_mock))

    monkeypatch.delenv(CHALLENGE_ENV, raising=False)
    assert (await endpoint(None)).status_code == 404

    monkeypatch.setenv(CHALLENGE_ENV, f"tok-{slug}")
    response = await endpoint(None)
    assert response.status_code == 200
    assert response.body == f"tok-{slug}".encode()
    assert response.media_type == "text/plain"
