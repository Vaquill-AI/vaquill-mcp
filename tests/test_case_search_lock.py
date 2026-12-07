"""Parallel case-law searches on one API key are sent one at a time (case_search_lock.py).

27 live 429s ("most searches at once for this key") in the MCP log to 2026-12-07 came from
models fanning `search_us_cases` out in parallel.
"""

from __future__ import annotations

import asyncio

import httpx2

from vaquill_mcp.case_search_lock import (
    CASE_SEARCH_PATH,
    CaseSearchSerializingTransport,
)


class _Recorder(httpx2.AsyncBaseTransport):
    def __init__(self) -> None:
        self.running = 0
        self.peak: dict[str, int] = {}

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        key = request.headers.get("authorization", "") + request.url.path
        self.running += 1
        self.peak[key] = max(self.peak.get(key, 0), self.running)
        await asyncio.sleep(0.02)
        self.running -= 1
        return httpx2.Response(200, json={}, request=request)


async def _fire(path: str, keys: list[str]) -> _Recorder:
    inner = _Recorder()
    async with httpx2.AsyncClient(
        base_url="https://api.example", transport=CaseSearchSerializingTransport(inner)
    ) as client:
        await asyncio.gather(
            *(
                client.post(path, json={}, headers={"Authorization": f"Bearer {k}"})
                for k in keys
            )
        )
    return inner


async def test_one_key_searches_cases_one_at_a_time() -> None:
    rec = await _fire(CASE_SEARCH_PATH, ["vq_key_a"] * 4)
    assert rec.peak == {"Bearer vq_key_a" + CASE_SEARCH_PATH: 1}


async def test_two_keys_do_not_wait_for_each_other() -> None:
    rec = await _fire(CASE_SEARCH_PATH, ["vq_key_a", "vq_key_b"])
    assert max(rec.peak.values()) == 2


async def test_other_routes_are_not_serialized() -> None:
    rec = await _fire("/api/v1/us/statutes/search", ["vq_key_a"] * 3)
    assert max(rec.peak.values()) == 3
