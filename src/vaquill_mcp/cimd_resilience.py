"""Keep a sign-in alive when a client's metadata document has a bad moment.

WHY THIS EXISTS
===============

ChatGPT and Claude identify themselves with a Client ID Metadata Document
(CIMD): the `client_id` is a URL such as `https://chatgpt.com/oauth/client.json`,
and this server downloads that document during `/authorize` to learn the
client's name and redirect URIs. FastMCP fetches it once, never follows a
redirect (an SSRF guard, rightly), and on any failure treats the client as
unknown, so the user lands on "Client Not Registered".

Measured 2026-12-10 08:01:45Z on in-mcp: `CIMD fetch failed ... HTTP 302 fetching
https://chatgpt.com/oauth/client.json`, then the user's retry 14 seconds later
went through. Twelve fetches from the same container minutes later all answered
200 in about 0.1 s. Both documents (ChatGPT's and Claude's) are served with
`Cache-Control: public, max-age=300`, so FastMCP refetches every five minutes
and each refetch is a fresh chance for the publisher's edge to answer oddly.
Claude had 312 successful fetches and no failure in the same logs; it is exposed
the same way, it just has not been unlucky yet.

WHAT THIS CHANGES
=================

* A failed FETCH (network error, timeout, a status other than 200 or 304) is
  retried, twice, with a short pause, inside a small time budget so a slow
  publisher cannot hold the authorize request for long.
* If every attempt fails, the last document that was fetched AND validated for
  that exact URL is served, for up to `LAST_GOOD_WINDOW_S`. A redirect URI the
  client removed in the meantime could therefore still be honoured for that
  window, which is the trade made here: a day of staleness against a sign-in
  that fails whenever the publisher blips.
* A document that fetched but is INVALID (bad JSON, wrong `client_id`, an unsafe
  URL) is never retried and never answered from the last good copy: that is the
  publisher telling us something, not a blip.

Every retry and every fallback is logged with the client URL and the reason, so
the next incident shows what happened instead of one bare line.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastmcp.server.auth.cimd import CIMDDocument, CIMDFetcher, CIMDFetchError

logger = logging.getLogger(__name__)

#: Pauses before the second and third attempt.
RETRY_DELAYS_S: tuple[float, ...] = (0.25, 1.0)
#: No new attempt starts once this much time has gone since the first one.
RETRY_BUDGET_S = 6.0
#: How long the last validated document stays usable when every fetch fails.
LAST_GOOD_WINDOW_S = 24 * 3600
#: Distinct client URLs remembered; matches the order of FastMCP's own cache.
_MAX_LAST_GOOD = 256

# Indirections so tests can move the clocks without patching the `time` module
# the event loop itself reads.
_monotonic = time.monotonic
_wall = time.time


class ResilientCIMDFetcher(CIMDFetcher):
    """FastMCP's fetcher, plus retries and a last-good fallback for fetch failures."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._last_good: dict[str, tuple[CIMDDocument, float]] = {}

    async def fetch(self, client_id_url: str) -> CIMDDocument:
        started = _monotonic()
        failure: CIMDFetchError | None = None
        for attempt, delay in enumerate((0.0, *RETRY_DELAYS_S), start=1):
            if attempt > 1:
                if _monotonic() - started + delay > RETRY_BUDGET_S:
                    break
                await asyncio.sleep(delay)
            try:
                doc = await super().fetch(client_id_url)
            except CIMDFetchError as exc:
                failure = exc
                logger.warning(
                    "cimd_fetch_failed attempt=%d client_id=%.120r reason=%.200s",
                    attempt,
                    client_id_url,
                    str(exc),
                )
                continue
            self._remember(client_id_url, doc)
            if attempt > 1:
                logger.info(
                    "cimd_fetch_recovered attempt=%d client_id=%.120r", attempt, client_id_url
                )
            return doc

        kept = self._last_good.get(client_id_url)
        if kept is not None and _wall() - kept[1] < LAST_GOOD_WINDOW_S:
            logger.warning(
                "cimd_served_last_good client_id=%.120r age_s=%d",
                client_id_url,
                int(_wall() - kept[1]),
            )
            return kept[0]
        assert failure is not None  # the loop always runs at least once
        raise failure

    def _remember(self, client_id_url: str, doc: CIMDDocument) -> None:
        self._last_good.pop(client_id_url, None)
        self._last_good[client_id_url] = (doc, _wall())
        while len(self._last_good) > _MAX_LAST_GOOD:
            del self._last_good[next(iter(self._last_good))]


def install(proxy: Any) -> bool:
    """Swap the proxy's CIMD fetcher for the resilient one. Returns whether it did.

    FastMCP exposes no setting for this, so it reaches two private attributes:
    the proxy's `_cimd_manager` and that manager's `_fetcher`. Both exist in the
    pinned fastmcp (4.2.7). A test pins them, so an upgrade that renames either
    fails CI instead of silently dropping the retry.
    """
    manager = getattr(proxy, "_cimd_manager", None)
    current = getattr(manager, "_fetcher", None)
    if manager is None or not isinstance(current, CIMDFetcher):
        logger.warning("cimd_resilience_not_installed (fastmcp internals changed?)")
        return False
    if isinstance(current, ResilientCIMDFetcher):
        return True
    manager._fetcher = ResilientCIMDFetcher(timeout=current.timeout)
    return True
