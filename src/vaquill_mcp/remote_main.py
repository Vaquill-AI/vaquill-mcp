"""Entry point for the remote Vaquill MCP server.

Serves US legal data over Streamable HTTP, at TWO URL shapes:

    https://mcp.vaquill.ai/mcp                US legal data
    https://mcp.vaquill.ai/s/{api_key}        US legal data, key in the path

The `/mcp` form takes the key as `Authorization: Bearer`. The `/s/{api_key}`
form takes it in the path, for the Claude.ai authless integration that cannot
send a header, and stays live because customers already use those URLs.

India was served here at `/in/mcp` and `/in/s/{api_key}` until 2026-11-26. It
moved to its own origin, `in-mcp.vaquill.ai`, because OAuth cannot work from a
path mount; see `_MOUNTS` for the measurement and `origin.py` for the registry
that builds it. This host is US-only.

WHY `/mcp` EXISTS AS WELL
=========================

Two reasons, and the first is not obvious enough to leave undocumented.

1. claude.ai will not talk to an MCP endpoint on any other path. It completes
   the OAuth token exchange with a clean 200, then silently never sends the MCP
   request and loops into re-registration (anthropics/claude-ai-mcp#423). Claude
   Code and ChatGPT work on any path, so the failure looks like an auth bug for
   days. `/s/{api_key}` is exactly the shape that triggers it.
2. A key in a URL is a documented defect, not a preference. Anthropic's
   connector authentication guidance calls tokens in a connector URL "not
   recommended" because URLs are recorded in server logs, proxies and browsing
   history, and the MCP specification prohibits them outright.

`/mcp` works with or without OAuth. A `vq_key_` sent as a bearer token
authenticates there exactly as it does at `/s/_`, and continues to once OAuth is
switched on: the two credential shapes are composed with `MultiAuth`, not traded
for one another. Nothing that works today stops working when OAuth arrives.

WHY TWO APPS PER JURISDICTION RATHER THAN ONE WITH A FILTER
===========================================================

Each app derives its whole catalogue from one jurisdiction's OpenAPI document,
and the documents are disjoint. A caller reaching `/s/{key}` gets US tools
because that app was built from the US document; there is no per-request
jurisdiction check to get wrong, and no way for an India tool to appear in a US
listing. The mount path selects an app, it does not filter one.

Each URL shape gets its own `create_remote_server()` instance, because auth is
attached per server: `/mcp` may carry an OAuth provider and `/s/{api_key}` must
not, or `RequireAuthMiddleware` would 401 the header-less requests that URL
exists to serve. Both instances derive from the SAME OpenAPI document, so the
two shapes cannot present different catalogues.

NO JURISDICTION CONFIGURATION
=============================

Jurisdiction is passed as an argument, so there is nothing to set and nothing
to set wrongly. `VAQUILL_JURISDICTION` still applies to the STDIO server, where
one process really does serve one user.

OAuth IS configuration, and is OFF unless configured. Absent the
`VAQUILL_OAUTH_*` group the server behaves exactly as it did before OAuth
existed, so enabling it is a config change rather than a release. A PARTIAL
group raises at startup instead of serving a half-built discovery document,
which Claude caches globally by URL for about five minutes across all users.

Environment variables:
    HOST                     Listen address (default: 0.0.0.0)
    PORT                     Listen port (default: 8000)
    VAQUILL_BASE_URL         API base URL (default: https://api.vaquill.ai)
    VAQUILL_TIMEOUT          Request timeout in seconds (default: 120)
    VAQUILL_PUBLIC_URL       This server's public URL, for OAuth metadata
    VAQUILL_INTERNAL_SECRET  Shared secret for connector-key resolution
    VAQUILL_OAUTH_*          Authorization server details; see oauth.py
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections.abc import AsyncIterator

import httpx2
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from vaquill_mcp.config import get_base_url
from vaquill_mcp.domain_verification import challenge_routes
from vaquill_mcp.log_redaction import install_key_redaction
from vaquill_mcp.observability import init_sentry

logger = logging.getLogger(__name__)

# Mount prefix per jurisdiction. US sits at the root, which is the URL customers
# already use.
#
# INDIA WAS REMOVED FROM THIS HOST ON 2026-11-26, and this table is the whole
# removal: one row drove all four India routes (`/in/mcp`, `/in/s/{api_key}`,
# and both of their apps' lifespans).
#
# It is not a tidying. India was mounted at `/in`, and a path mount CANNOT do
# OAuth: `mount_auth` below is `None` for any non-root prefix because RFC 9728
# discovery is served from the ORIGIN's `/.well-known/*`, while a FastMCP app
# knows only its own `path` and nothing of the Mount above it. So the app under
# `/in` advertised `resource: https://mcp.vaquill.ai/mcp` (the wrong URL) and
# served its document at `/in/.well-known/oauth-protected-resource/mcp` (the
# wrong location). Both were MEASURED. India therefore could never be an OAuth
# connector while it lived here, and OAuth is a product requirement.
#
# India now has its OWN ORIGIN, `in-mcp.vaquill.ai`, built from `origin.py`'s
# registry, where it mounts at "/" and the problem does not arise. It serves
# what `/in` served here (acts, case law, tribunals); regulatory publications
# moved again the same day, to `reg-mcp.vaquill.ai`.
#
# THE OLD `/in` URLs ARE NOT KEPT AS AN ALIAS, and that was decided on numbers,
# not left undone. A compatibility row was written and then dropped on
# 2026-11-26 after measuring who it would serve: in the 60 days before the move,
# `api_request_logs` shows THREE accounts calling India through this server,
# none through a claude.ai connector that worked (a path mount takes no OAuth,
# so claude.ai's sessions on `/in/mcp` never reached a billable call), and two
# of them on developer clients where changing a URL is one edit. Cloudflare's
# traffic on `/in/*` is almost entirely directory crawlers reading the old
# Registry listing. Revisit only if that measurement changes: rerun it, do not
# reason from the 404 count, which is mostly those crawlers.
#
# Keeping this table a tuple of one is deliberate. The loop below, the lifespan
# and the mount ordering all still work for N jurisdictions, and this host keeps
# the shape that would let a second one be added back. What must NOT happen is a
# new jurisdiction being added HERE as a path: it would silently be key-only
# again. Give it an `ORIGINS` row and a subdomain instead.
_MOUNTS: tuple[tuple[str, str], ...] = (("US", ""),)

# Path prefixes that moved to their own origin. About 1,700 requests a day still
# arrive at `/in/mcp` and `/in/s/<key>/mcp` from connectors configured before
# 2026-11-26, and a 404 gives those clients no way to learn the new address.
# Each row answers 308 (method and body preserved) with the same path and query
# on the new origin. Matching is on whole path segments, so `/inbox` is not
# `/in`. The path can carry a `vq_key_` key, so it is never logged.
_RETIRED_PREFIXES: tuple[tuple[str, str], ...] = (("/in", "https://in-mcp.vaquill.ai"),)
_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]

# `/health/data` is public and unauthenticated, so one answer is reused for this
# long instead of turning every hit into an API call.
_DATA_PROBE_TTL_S = 10.0
_DATA_PROBE_TIMEOUT_S = 8.0


def build_app() -> Starlette:
    """Compose one ASGI app serving every jurisdiction."""
    from vaquill_mcp import __version__
    from starlette.middleware import Middleware

    from vaquill_mcp.origin_header_check import OriginHeaderCheck

    from vaquill_mcp.brand_assets import asset_routes
    from vaquill_mcp.oauth import (
        AuthDiagnosticsMiddleware,
        BrandSkinMiddleware,
        build_auth_provider,
        build_connector_key_resolver,
    )
    from vaquill_mcp.path_key_deprecation import PathKeyDeprecation
    from vaquill_mcp.registration_guard import RegistrationRateLimit
    from vaquill_mcp.remote import create_remote_server

    auth = build_auth_provider()
    resolver = build_connector_key_resolver()
    if auth is None:
        logger.info("OAuth is not configured; /mcp accepts vq_key_ bearer tokens only")

    sub_apps = []
    routes = []
    for jurisdiction, prefix in _MOUNTS:
        # TWO SERVERS PER JURISDICTION, not one serving two apps, and the reason
        # is auth rather than tidiness. FastMCP reads `self.auth` when it builds
        # each HTTP app, so a provider on one instance reaches every mount built
        # from it -- and `RequireAuthMiddleware` 401s a request that carries no
        # Authorization header, which is precisely what a `/s/{api_key}` caller
        # sends. Sharing an instance would 401 every existing customer URL the
        # moment OAuth was switched on.
        #
        # The cost is one extra OpenAPI fetch and one extra catalogue per
        # jurisdiction at boot. Both apps still derive from the SAME document,
        # so the two URL shapes cannot present different tool sets.
        # OAuth goes ONLY on the jurisdiction mounted at the origin, and that
        # is a structural constraint rather than a preference. RFC 9728
        # discovery is served from the origin's `/.well-known/*`, but a
        # FastMCP app knows only its own `path` and nothing about the Mount
        # above it, so the app under `/in` advertises `resource:
        # https://mcp.vaquill.ai/mcp` (the wrong URL) and serves its document
        # at `/in/.well-known/oauth-protected-resource/mcp` (the wrong
        # location, and `/.well-known/oauth-protected-resource/in/mcp` 404s).
        # Both were MEASURED. Anthropic requires the `resource` field to match
        # the URL the user typed, path included, so an India OAuth connect
        # would fail discovery in a way that reads as "couldn't reach the MCP
        # server".
        #
        # India therefore keeps working exactly as it does today, on a
        # `vq_key_` bearer or the path form. Giving it OAuth needs its own
        # origin (a subdomain) or the well-known routes hoisted to the parent,
        # and neither is in scope for making the US plugin work in Cowork.
        #
        # DECISION (Phase 4 review): `/in` STAYS key-only. Do not add OAuth
        # discovery here. The README already puts the regulatory server on its
        # own subdomain for exactly this reason, and a subdomain is the shape
        # India would need. India work is parked, so nothing changes until that
        # is asked for.
        mount_auth = auth if prefix == "" else None
        key_server = create_remote_server(jurisdiction, resolver=resolver)
        mcp_server = create_remote_server(
            jurisdiction, auth=mount_auth, resolver=resolver
        )

        # Each app's `path` is relative to its mount, and the two must not share
        # a mount prefix -- Starlette hands a request to the FIRST Mount whose
        # prefix matches and never falls through to a later one, so a second app
        # mounted alongside would simply be unreachable.
        # The path-key mount is deprecated (a credential in the URL): every
        # response carries `Deprecation` and `Link` headers and each use is
        # logged with a key prefix only. It keeps working.
        key_app = key_server.http_app(
            path="/{api_key}",
            transport="streamable-http",
            middleware=[
                Middleware(OriginHeaderCheck),
                Middleware(PathKeyDeprecation, mount=f"{prefix}/s"),
            ],
        )
        # The brand skin goes on the `/mcp` app only, because only that app
        # serves HTML: FastMCP renders the OAuth consent screen there and
        # exposes no way to style it. The middleware passes everything that
        # is not text/html straight through, so the MCP transport itself is
        # untouched.
        mcp_app = mcp_server.http_app(
            path="/mcp",
            transport="streamable-http",
            middleware=[
                Middleware(OriginHeaderCheck, endpoint_suffix="/mcp"),
                Middleware(AuthDiagnosticsMiddleware),
                Middleware(RegistrationRateLimit),
                Middleware(BrandSkinMiddleware),
            ],
        )
        sub_apps.extend((key_app, mcp_app))

        # `/mcp` is a ROUTE inside the mounted app, never a Mount prefix of its
        # own. Mounting at "/mcp" with an inner "/" route makes a request to the
        # bare "/mcp" miss and come back as a 307 to "/mcp/" (measured), and a
        # redirect on this path is how the Authorization header gets dropped.
        #
        # Mount("") is not valid, so the root jurisdiction mounts at "/".
        routes.append(Mount(f"{prefix}/s", app=key_app))
        routes.append(Mount(prefix or "/", app=mcp_app))

    async def health(_request):
        """Health endpoint for Docker/load balancer probes.

        Declared on the PARENT rather than relying on a mounted app's own
        `/health`: the US app mounts at "/" and would answer, but that couples
        the probe to which jurisdiction happens to sit at the root.
        """
        return JSONResponse(
            {
                "status": "ok",
                "service": "vaquill-mcp",
                "version": __version__,
                "jurisdictions": [j for j, _ in _MOUNTS],
            }
        )

    data_probe_lock = asyncio.Lock()
    data_probe: tuple[float, bool] | None = None

    async def health_data(_request):
        """200 only while the Data API behind every tool can read its data.

        For the public status page. `/health` stays liveness only, because
        Docker restarts on it and a restart does not cure a data outage.
        """
        nonlocal data_probe
        async with data_probe_lock:
            if data_probe is None or time.monotonic() >= data_probe[0]:
                try:
                    async with httpx2.AsyncClient(
                        timeout=_DATA_PROBE_TIMEOUT_S
                    ) as client:
                        upstream = await client.get(f"{get_base_url()}/health/data")
                    ok = upstream.status_code == 200
                except httpx2.HTTPError as exc:
                    logger.warning("Data probe failed: %s", type(exc).__name__)
                    ok = False
                data_probe = (time.monotonic() + _DATA_PROBE_TTL_S, ok)
            ok = data_probe[1]
        return JSONResponse(
            {"status": "ok" if ok else "unavailable", "service": "vaquill-mcp"},
            status_code=200 if ok else 503,
        )

    def _retired_prefix_route(prefix: str, new_origin: str) -> list[Route]:
        async def moved(request):
            rest = request.path_params.get("rest", "")
            location = f"{new_origin}/{rest}"
            if request.url.query:
                location += f"?{request.url.query}"
            logger.info("Retired path prefix %s redirected (path withheld)", prefix)
            return JSONResponse(
                {
                    "error": "moved",
                    "message": (
                        f"This server moved to {new_origin}/mcp. "
                        "Update the connector URL."
                    ),
                    "location": location,
                },
                status_code=308,
                headers={"Location": location},
            )

        return [
            Route(prefix, moved, methods=_ALL_METHODS),
            Route(prefix + "/{rest:path}", moved, methods=_ALL_METHODS),
        ]

    retired_routes = [
        r
        for prefix, origin_ in _RETIRED_PREFIXES
        for r in _retired_prefix_route(prefix, origin_)
    ]

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        """Run every mounted app's lifespan.

        Starlette does NOT start a mounted app's lifespan for it. Without this
        each FastMCP app's httpx client would never be created, and every tool
        call would fail on a closed session. `AsyncExitStack` also guarantees
        the ones that did start are unwound if a later one raises.

        Four apps, four servers: each URL shape owns its own `FastMCP` and its
        own httpx client, so every one of them needs entering here.
        """
        async with contextlib.AsyncExitStack() as stack:
            for app in sub_apps:
                await stack.enter_async_context(app.lifespan(app))
            yield

    # Health first, then "/in/s", "/in", "/s", and the root catch-all last.
    # Order is load-bearing in both directions: Mount("/") matches everything,
    # so anything it must not swallow has to be routed before it, and Mount
    # matches on PREFIX, so "/in/s" has to precede "/in" or every path-key call
    # to India lands in the app that only knows "/mcp".
    return Starlette(
        routes=[
            Route("/health", health),
            Route("/health/data", health_data),
            *challenge_routes(),
            *asset_routes(),
            *retired_routes,
            *routes,
        ],
        lifespan=lifespan,
    )


def main() -> None:
    """Start the remote MCP server on Streamable HTTP transport."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Before anything is served: `/s/{api_key}` puts a customer's key in the
    # URL, and uvicorn's access log prints the URL. AFTER `basicConfig`, because
    # this also holds the httpx2/httpcore2 loggers at WARNING (their INFO line is
    # the full upstream URL, `?cite=` included) and filters the root handlers
    # basicConfig just created. uvicorn's own `dictConfig` at startup leaves
    # both in place; `test_query_text_redaction.py` proves it on the installed
    # uvicorn.
    install_key_redaction()
    # A no-op unless SENTRY_DSN is set. After the redaction, so its log breadcrumbs see
    # records the filters have already rewritten; its own before_send scrubs again.
    init_sentry("remote")

    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    logger.info(
        "Remote MCP serving %s on %s:%s",
        ", ".join(f"{j} at {p}/mcp and {p}/s/{{api_key}}" for j, p in _MOUNTS),
        host,
        port,
    )
    uvicorn.run(build_app(), host=host, port=port)


if __name__ == "__main__":
    main()
