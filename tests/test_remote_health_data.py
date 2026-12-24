"""`/health/data` answers 200 only while the Data API can read its data.

The public status page calls it. `/health` must stay liveness only: Docker
restarts on it, and restarting this server does not cure a data outage.
"""

from __future__ import annotations

import httpx
import httpx2
import pytest

from tests.test_remote_mcp_path import _BASE, _live_api, _live_us, _serving  # noqa: F401

_UPSTREAM = f"{_BASE}/health/data"


async def _get(app: object, path: str) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport, base_url="https://mcp.test"
    ) as raw:
        return await raw.get(path)


@pytest.mark.parametrize(
    ("upstream", "expected"),
    [
        ({"return_value": httpx.Response(200, json={"status": "healthy"})}, 200),
        ({"return_value": httpx.Response(503, json={"status": "unhealthy"})}, 503),
        ({"side_effect": httpx2.ConnectError("refused")}, 503),
    ],
    ids=["data-readable", "data-unreadable", "api-unreachable"],
)
async def test_data_health_follows_the_api(
    _live_api: None,  # noqa: F811 - fixture imported above
    respx_mock,
    upstream: dict,
    expected: int,
) -> None:
    route = respx_mock.get(_UPSTREAM).mock(**upstream)

    async with _serving() as app:
        first = await _get(app, "/health/data")
        second = await _get(app, "/health/data")
        liveness = await _get(app, "/health")

    assert (first.status_code, second.status_code) == (expected, expected)
    assert liveness.status_code == 200
    # The second hit is served from the cached answer.
    assert route.call_count == 1
