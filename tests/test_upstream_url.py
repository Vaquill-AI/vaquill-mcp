"""VAQUILL_UPSTREAM_URL is where requests GO; VAQUILL_BASE_URL is what users SEE.

The hosted MCP servers share a Docker network with the backend, so they can call
it by its internal address and skip the public edge. That address means nothing
outside the deployment, so no link a user or a model reads may be built from it.
These tests pin both halves: requests go upstream, links stay public.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import httpx
import httpx2
import pytest

from vaquill_mcp import connector_channel, oauth, origin, remote
from vaquill_mcp.config import get_base_url, get_upstream_url

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
_PUBLIC = "https://api.vaquill.ai"
_UPSTREAM = "http://aws-backend-f6zdug:8000"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A known starting point: public URL set, no upstream, nothing inherited."""
    monkeypatch.setenv("VAQUILL_BASE_URL", _PUBLIC)
    monkeypatch.delenv("VAQUILL_UPSTREAM_URL", raising=False)
    monkeypatch.delenv("VAQUILL_PUBLIC_URL", raising=False)  # the icon origin reads it


def _origin_of(client: httpx2.AsyncClient) -> str:
    return str(client.base_url).rstrip("/")


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------


def test_the_upstream_falls_back_to_the_public_url() -> None:
    assert get_upstream_url() == get_base_url() == _PUBLIC


def test_the_upstream_falls_back_to_the_default_when_nothing_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("VAQUILL_BASE_URL")
    assert get_upstream_url() == "https://api.vaquill.ai"


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_upstream_is_treated_as_unset(
    monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", blank)
    assert get_upstream_url() == _PUBLIC


def test_the_upstream_wins_and_loses_its_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", f"{_UPSTREAM}/")
    assert get_upstream_url() == _UPSTREAM


def test_the_public_url_keeps_its_meaning_when_an_upstream_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    assert get_base_url() == _PUBLIC


@pytest.mark.parametrize(
    "bad", ["ftp://backend:8000", "aws-backend-f6zdug:8000", "//backend"]
)
def test_a_non_http_upstream_is_rejected(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", bad)
    with pytest.raises(ValueError, match="VAQUILL_UPSTREAM_URL must start with http"):
        get_upstream_url()


# ---------------------------------------------------------------------------
# the remote server: requests go upstream, links stay public
# ---------------------------------------------------------------------------


def test_the_remote_client_sends_upstream(
    monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    built: list[httpx2.AsyncClient] = []
    real = httpx2.AsyncClient

    class _Spy(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(remote.httpx2, "AsyncClient", _Spy)
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    spec = json.loads((_FIXTURES / "openapi_in.json").read_text())
    # The startup fetches go upstream too: a mock on the PUBLIC host would not
    # match, and an unmatched request fails the test.
    respx_mock.get(f"{_UPSTREAM}/in/openapi.json").mock(
        return_value=httpx.Response(200, json=spec)
    )
    respx_mock.get(f"{_UPSTREAM}/api/v1/in/api-credits/pricing").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )

    remote.create_remote_server("IN")

    shared = [c for c in built if isinstance(c.auth, remote._PerRequestBearerAuth)]
    assert len(shared) == 1
    assert _origin_of(shared[0]) == _UPSTREAM


async def test_search_calls_upstream_and_still_links_to_the_public_url(
    monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """The alias builds `url` from the public base, never from the client's."""
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    spec = json.loads((_FIXTURES / "openapi_us.json").read_text())
    respx_mock.get(f"{_UPSTREAM}/external/openapi.json").mock(
        return_value=httpx.Response(200, json=spec)
    )
    respx_mock.get(f"{_UPSTREAM}/api/v1/api-credits/pricing").mock(
        return_value=httpx.Response(200, json={"costs": []})
    )
    search = respx_mock.post(f"{_UPSTREAM}/api/v1/us/statutes/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "actId": "STATE_TX_Cpr_C93_S93.005",
                        "citation": "Tex. Prop. Code 93.005",
                        "externalUrl": None,
                        "htmlUrl": None,
                        "stateHtmlUrl": None,
                    }
                ]
            },
        )
    )

    class _Bearer:
        headers = {"authorization": "Bearer vq_key_test"}
        path_params: dict = {}

    monkeypatch.setattr(remote, "get_http_request", lambda: _Bearer())
    server = remote.create_remote_server("US")

    result = await server.call_tool("search", {"query": "owner duties"})

    assert search.called, "the request must go to the upstream host"
    payload = result.structured_content or json.loads(result.content[0].text)
    url = payload["results"][0]["url"]
    assert url == f"{_PUBLIC}/api/v1/us/statutes/section/STATE_TX_Cpr_C93_S93.005"
    assert "aws-backend" not in json.dumps(payload)


# ---------------------------------------------------------------------------
# the other request sites
# ---------------------------------------------------------------------------


def test_the_hosted_origin_sends_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`build_app` makes the one shared client and fetches the price matrix."""
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    built: list[httpx2.AsyncClient] = []
    real = httpx2.AsyncClient

    class _Spy(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(remote.httpx2, "AsyncClient", _Spy)
    asked: list[str] = []
    real_resolve = origin._resolve

    def _resolve(o: origin.Origin) -> Any:
        factory, _ = real_resolve(o)

        def _costs(base: str) -> dict[str, str]:
            asked.append(base)
            return {}

        return factory, _costs

    monkeypatch.setattr(origin, "_resolve", _resolve)

    origin.build_app(origin.ORIGINS["regulatory"])

    assert asked == [_UPSTREAM]
    shared = [c for c in built if isinstance(c.auth, remote._PerRequestBearerAuth)]
    assert len(shared) == 1
    assert _origin_of(shared[0]) == _UPSTREAM


def test_the_connector_key_resolver_sends_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAQUILL_INTERNAL_SECRET", "s3cret")
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    resolver = oauth.build_connector_key_resolver()
    assert resolver is not None
    assert resolver._base_url == _UPSTREAM


async def test_the_client_seen_report_sends_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAQUILL_INTERNAL_SECRET", "s3cret")
    monkeypatch.setenv("VAQUILL_UPSTREAM_URL", _UPSTREAM)
    sent: list[str] = []

    async def _report(base_url: str, *_args: Any, **_kwargs: Any) -> bool:
        sent.append(base_url)
        return True

    monkeypatch.setattr(connector_channel, "report_client_seen", _report)
    connector_channel.schedule_report("user-1", "claude", None)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert sent == [_UPSTREAM]
