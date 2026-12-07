"""Case-law searches for one API key go out one at a time.

The backend caps concurrent case-law searches per key and answers the excess with a 429
("most searches at once for this key"). Models fan tool calls out in parallel, so the live
MCP log for the 14 days to 2026-12-07 held 27 of those 429s on `search_us_cases`. This
transport wrapper holds a per-key lock around `POST /api/v1/us/cases/search`, so parallel
calls queue here instead of failing there. Every other route passes straight through.

The key is read from the request's Authorization header, which is set before the transport
runs on both mounts (a fixed header on stdio, `_PerRequestBearerAuth` on the remote server).
Only its SHA-256 is kept, and only while a lock for it is alive.
"""

from __future__ import annotations

import asyncio
import hashlib
import weakref

import httpx2

CASE_SEARCH_PATH = "/api/v1/us/cases/search"


class CaseSearchSerializingTransport(httpx2.AsyncBaseTransport):
    """Serialize case-law search requests per API key; pass everything else through."""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self._inner = inner
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )

    def _lock_for(self, request: httpx2.Request) -> asyncio.Lock:
        auth = request.headers.get("authorization", "")
        key = hashlib.sha256(auth.encode("utf-8")).hexdigest()
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method != "POST" or request.url.path != CASE_SEARCH_PATH:
            return await self._inner.handle_async_request(request)
        lock = self._lock_for(request)
        async with lock:
            response = await self._inner.handle_async_request(request)
            # Read the body inside the lock: the backend counts a search as running until
            # its answer has been sent.
            await response.aread()
            return response

    async def aclose(self) -> None:
        await self._inner.aclose()
