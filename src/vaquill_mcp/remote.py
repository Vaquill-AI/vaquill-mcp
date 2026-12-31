"""Remote Vaquill MCP server for Claude.ai web integration.

Serves over Streamable HTTP with per-user API key authentication
via URL path: https://mcp.vaquill.ai/s/{api_key}

Users paste this URL into Claude.ai as an authless MCP integration.
The API key is extracted from the URL path on each request and used
for all Vaquill API calls, mapping credits 1:1 to the user's account.

Architecture:
    Claude.ai  --POST-->  /s/{api_key}  -->  FastMCP handler
                                                    |
                                             tool called
                                                    |
                                         get_http_request()
                                         -> path_params["api_key"]
                                                    |
                                         httpx -> api.vaquill.ai
                                         (Bearer {api_key})

THE CATALOGUE IS DERIVED, NOT DECLARED
======================================

Every tool comes from the published OpenAPI document, through the same
`OpenAPIProvider` the stdio server uses. This module contains no tool
definitions at all, and that is the point.

It used to declare 28 tools by hand, and hand-maintenance failed twice in a
month. It shipped 9 of 28 while `server.json` and the README pointed every
Claude.ai, Cursor and ChatGPT user at it (fixed 2026-08-31). Then five of the
remaining tools -- `search_legal_cases`, `quick_search`, `resolve_citation`,
`lookup_case`, `get_citation_network` -- kept calling `/research/*` and
`/citations/*` for a month after those routers were deleted, and every one of
them 404'd. Nothing failed in CI either time, because a hand-written catalogue
has nothing to be compared against.

Deriving removes the class rather than guarding it: a retired endpoint leaves
the document, so its tool cannot survive; a new endpoint appears without a
release.

ONE APP SERVES ONE JURISDICTION
===============================

Each server is built for exactly one jurisdiction and derives every tool from
that jurisdiction's OpenAPI document. The two documents are disjoint by
construction (see the backend's `test_jurisdiction_openapi_separation.py`), so
the US app cannot expose an Indian tool: there is no India path in the spec it
read. Nothing filters by jurisdiction, which is why nothing can be filtered
wrongly. (The one filter that does exist, `_ROUTE_MAPS` in server.py, drops
routes by PRODUCT decision, such as the law-change alert routes, and applies
identically to both jurisdictions and to the stdio server.)

`remote_main` mounts both apps in one process, at `/s/{api_key}` and
`/in/s/{api_key}`. That is a routing decision, not an isolation one: a caller
reaches one app or the other, and each app's catalogue was fixed when it was
built. The jurisdiction is a PARAMETER here, never an environment variable, so
running the pair needs no configuration at all.

Note: This module uses a module-level httpx client (`_client`) managed
by the FastMCP lifespan. This is safe because the server runs as a
single uvicorn process (no multi-worker). The orchestrator (Docker/K8s)
handles horizontal scaling.
"""

from __future__ import annotations

import asyncio
import contextlib
import email.utils
import logging
import os
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Generator
from typing import Any

# httpx2, not httpx. fastmcp 4 deprecated passing an `httpx.AsyncClient` to
# `OpenAPIProvider` ("temporarily accepted via duck typing... will be rejected in
# a future release") and ships httpx2 as a hard dependency. httpx2 is a drop-in
# fork with the same public API, so this is an import swap, not a rewrite.
import httpx2
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.providers.openapi import OpenAPIProvider
from fastmcp.exceptions import ToolError

from vaquill_mcp.argument_errors import ReadableArgumentErrors
from vaquill_mcp.argument_repairs import ModelFriendlyArguments
from vaquill_mcp.credential_errors import CredentialErrors
from vaquill_mcp import protocol_settings
from vaquill_mcp import __version__
from vaquill_mcp.aliases import register_aliases
from vaquill_mcp.us_tools import register_us_tools
from vaquill_mcp.brand_assets import server_icons
from vaquill_mcp.case_search_lock import CaseSearchSerializingTransport
from vaquill_mcp.observability import ToolCallLog
from vaquill_mcp.citation_links import CitationReadyResults
from vaquill_mcp.concise_results import ConciseResults
from vaquill_mcp.freshness_mask import FreshnessMask
from vaquill_mcp.client_identity import make_client_stamp
from vaquill_mcp import ops_alerts
from vaquill_mcp.case_law_errors import CaseLawErrorGuidance, StaleNotice
from vaquill_mcp.config import (
    _SPEC_PATHS,
    get_base_url,
    get_timeout,
    get_upstream_url,
)
from vaquill_mcp.instructions import instructions_for
from vaquill_mcp.oauth import ConnectorKeyResolver
from vaquill_mcp.ordering import DeterministicToolOrder
from vaquill_mcp.prompts import register_prompts
from vaquill_mcp.relay_headers import relay_headers
from vaquill_mcp.resources import register_resources
from vaquill_mcp.server import (
    _ROUTE_MAPS,
    _build_tool_costs,
    hand_written_costs,
    _derive_mcp_names,
    SERVER_NAMES,
    _fetch_openapi_spec,
    _fetch_public_costs,
    _make_customize_component,
    error_hint_routes,
    provider_path_options,
    published_tool_names,
    tool_price_map,
    without_deprecated_operations,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Per-request authentication
# ---------------------------------------------------------------------------


def _oauth_subject() -> str | None:
    """The verified OAuth subject for this request, or None.

    None covers three distinct cases that all mean "no OAuth identity here":
    the mount has no auth provider (`/s/{api_key}`), the credential was a raw
    `vq_key_` (`RawApiKeyVerifier` sets no subject, deliberately), or there is
    no HTTP context at all. Every one of them falls through to the header and
    path below, which is the pre-OAuth behaviour unchanged.
    """
    try:
        from fastmcp.server.dependencies import get_access_token

        token = get_access_token()
    except Exception:
        return None
    if token is None or token.token.startswith("vq_key_"):
        return None
    return token.subject


class MissingApiKey(ToolError, ValueError):
    """No credential reached the request: no bearer, and no usable `/s/{key}`.

    A ToolError so FastMCP logs one line at `log_level` WITHOUT a traceback and
    returns the message to the client even with error masking on. A ValueError
    too, because it replaced a bare ValueError that callers may still catch.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message, log_level=logging.WARNING)


def _missing_key_message() -> str:
    """What to do when a call carries no key, naming THIS host's key URL.

    The key URL is `<host>/s/<key>` with nothing after it: `/s/<key>/mcp`, which this
    text used to name, is a 404 (measured 2026-12-08), and the India host sent the
    US host's address.
    """
    base = os.environ.get("VAQUILL_PUBLIC_URL", "").strip().rstrip("/") or "https://mcp.vaquill.ai"
    return (
        "No Vaquill API key was sent with this request. Sign in through the "
        f"connector (OAuth), send the header 'Authorization: Bearer <your vq_key_>', "
        f"or use the URL {base}/s/<your vq_key_> with your key in place of "
        "<your vq_key_>. Get a key at https://vaquill.ai/developer."
    )


def _get_api_key() -> str:
    """Extract API key from Bearer header (preferred) or URL path ``/s/{api_key}``.

    Order:
        1. ``Authorization: Bearer <key>`` header
        2. URL path parameter ``/s/{api_key}`` (simple paste for Claude.ai)

    An OAuth caller has NEITHER, and is handled one level up in
    `_PerRequestBearerAuth.async_auth_flow`, because resolving an OAuth subject
    to a key is an awaitable round trip and this function is synchronous.
    """
    try:
        request = get_http_request()
    except Exception:
        raise MissingApiKey(
            "Cannot extract API key: not running in an HTTP context. "
            "The remote server requires Streamable HTTP transport. "
            + _missing_key_message()
        ) from None

    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.removeprefix("Bearer ").strip()
        if token:
            return token

    api_key: str = request.path_params.get("api_key", "")
    if api_key and api_key != "_":
        return api_key

    raise MissingApiKey(_missing_key_message())


# Backend statuses worth one more try. 504 is deliberately absent: the backend
# may have finished the work and charged for it, so a re-send could double bill.
_RETRY_STATUSES = frozenset({429, 502, 503})
_MAX_RETRIES = 3
_MIN_WAIT_S = 0.5
_MAX_WAIT_S = 8.0
_TOTAL_SLEEP_BUDGET_S = 20.0
# Wall clock for the whole call (attempts plus waits): past it nothing is retried.
_TOTAL_WALL_BUDGET_S = 12.0

# A 503 from these routes is the case-law database shedding load or hitting its
# statement timeout, and the body is the same text for both. Re-running a query
# that timed out only repeats the work on a struggling database, so it is never
# retried here; the caller gets the answer at once and the error text says what to do.
_NO_503_RETRY_PREFIXES = (
    "/api/v1/us/cases",
    "/api/v1/us/opinions",
    "/api/v1/us/dockets",
    "/api/v1/us/oral-arguments",
    "/api/v1/us/judges",
    "/api/v1/us/courts",
)
_TIMEOUT_WORDS = ("timed out", "timeout", "statement_timeout")


def _is_case_law_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _NO_503_RETRY_PREFIXES)

# One process serves every user, so the httpx defaults (100 connections, 20
# keepalive) would cap concurrent backend calls for all of them together.
_POOL_LIMITS = httpx2.Limits(
    max_connections=1000, max_keepalive_connections=200, keepalive_expiry=30.0
)


def _retry_after_seconds(response: httpx2.Response) -> float | None:
    """`Retry-After` as seconds: an integer, or an HTTP-date. None if absent or bad."""
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    raw = raw.strip()
    if raw.isdigit():
        return float(raw)
    try:
        when = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


class _RetryTransport(httpx2.AsyncBaseTransport):
    """Bounded retry around another transport.

    Retries a 429, 502 or 503 answer and a connect error or connect timeout (the
    request provably never reached the backend). Never a read timeout, never a 503
    from a case-law route, never a 503 whose body says the query timed out. At
    most `_MAX_RETRIES`, each wait clamped to [0.5, 8] s, and a `Retry-After`
    longer than 8 s is not waited out at all: the response is returned unchanged,
    as it is when the sleep or wall-clock budget would be exceeded. A request
    whose stream cannot be re-read is sent once.
    """

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        # One fresh key per tool call, set BEFORE the retry loop so every retry of this
        # request carries the same one (a retried charged POST replays, never re-bills).
        # Only POST: the backend's gate lives on charged POST routes. A key a caller
        # already put on the request is kept.
        if request.method == "POST" and "idempotency-key" not in request.headers:
            request.headers["Idempotency-Key"] = str(uuid.uuid4())
        # The FINAL outcome is reported, once, after the retries: a failure the
        # backend never logged has no other way to reach Slack (ops_alerts).
        try:
            response = await self._send(request)
        except httpx2.TransportError as exc:
            ops_alerts.report_transport_failure(request, exc)
            raise
        ops_alerts.report_edge_status(request, response)
        return response

    async def _send(self, request: httpx2.Request) -> httpx2.Response:
        replayable = isinstance(request.stream, httpx2.ByteStream)
        slept = 0.0
        attempt = 0
        started = time.monotonic()
        while True:
            try:
                response = await self._inner.handle_async_request(request)
            except (httpx2.ConnectError, httpx2.ConnectTimeout):
                if not replayable or attempt >= _MAX_RETRIES:
                    raise
                wait = self._wait(None, attempt)
                if (
                    slept + wait > _TOTAL_SLEEP_BUDGET_S
                    or time.monotonic() - started + wait > _TOTAL_WALL_BUDGET_S
                ):
                    raise
            else:
                if (
                    response.status_code not in _RETRY_STATUSES
                    or not replayable
                    or attempt >= _MAX_RETRIES
                ):
                    return response
                if response.status_code == 503 and await self._503_is_final(request, response):
                    return response
                retry_after = _retry_after_seconds(response)
                if retry_after is not None and retry_after > _MAX_WAIT_S:
                    return response
                wait = self._wait(retry_after, attempt)
                if (
                    slept + wait > _TOTAL_SLEEP_BUDGET_S
                    or time.monotonic() - started + wait > _TOTAL_WALL_BUDGET_S
                ):
                    return response
                await response.aclose()
            logger.info(
                "Retrying backend call (attempt %d, wait %.1fs)", attempt + 1, wait
            )
            await asyncio.sleep(wait)
            slept += wait
            attempt += 1

    @staticmethod
    async def _503_is_final(request: httpx2.Request, response: httpx2.Response) -> bool:
        """True when this 503 must reach the caller as it is, without a retry."""
        if _is_case_law_path(request.url.path):
            return True
        try:
            body = (await response.aread())[:2000].decode("utf-8", "replace").lower()
        except Exception:
            return False
        return any(word in body for word in _TIMEOUT_WORDS)

    @staticmethod
    def _wait(retry_after: float | None, attempt: int) -> float:
        base = retry_after if retry_after is not None else 0.5 * (2**attempt)
        return min(_MAX_WAIT_S, max(_MIN_WAIT_S, base))

    async def aclose(self) -> None:
        await self._inner.aclose()


def _build_transport() -> httpx2.AsyncBaseTransport:
    # Outermost, so a retried 429 still holds the per-key case-search lock.
    return CaseSearchSerializingTransport(
        _RetryTransport(httpx2.AsyncHTTPTransport(limits=_POOL_LIMITS))
    )


class _PerRequestBearerAuth(httpx2.Auth):
    """Attach the CALLER's API key to each outgoing request.

    The stdio server can put a fixed Authorization header on its client because
    one process serves one user. This one serves everybody, so the key has to be
    read at request time from the HTTP context and can never be cached on the
    client. Doing it as an `httpx2.Auth` rather than at the call site is what
    lets `OpenAPIProvider` own the requests: the provider builds and sends them,
    and the key still arrives.
    """

    def __init__(self, resolver: ConnectorKeyResolver | None = None) -> None:
        self._resolver = resolver

    def auth_flow(
        self, request: httpx2.Request
    ) -> Generator[httpx2.Request, None, None]:
        request.headers["Authorization"] = f"Bearer {_get_api_key()}"
        _set_relay_headers(request)
        yield request

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        """The OAuth-aware path, which is the one production actually takes.

        Overridden rather than left to the base class, which defers to the
        synchronous `auth_flow` in a way that cannot await anything: resolving
        an OAuth subject to a `vq_key_` is an HTTP call to the backend.

        The OAuth token itself is NEVER forwarded. The MCP specification says
        plainly that "the MCP server MUST NOT pass through the token it received
        from the MCP client", and resolving to our own key server-side is both
        the compliant shape and the one that leaves metering, credits, rate
        limits and refunds seeing exactly the credential they were built for.
        """
        subject = _oauth_subject()
        if subject and self._resolver is not None:
            key = await self._resolver.resolve(subject)
        else:
            key = _get_api_key()
        request.headers["Authorization"] = f"Bearer {key}"
        _set_relay_headers(request)
        yield request


def _set_relay_headers(request: httpx2.Request) -> None:
    """Name the caller's address for the backend (`relay_headers`). Never raises.

    Set, never appended, so a retry of the same request carries one copy. Outside an
    HTTP context (no caller) nothing is added.
    """
    try:
        scope = get_http_request().scope
    except Exception:
        return
    for name, value in relay_headers(scope).items():
        request.headers[name] = value


# ---------------------------------------------------------------------------
# Server construction
# ---------------------------------------------------------------------------


def create_remote_server(
    jurisdiction: str = "US",
    *,
    auth: object | None = None,
    resolver: ConnectorKeyResolver | None = None,
) -> FastMCP:
    """Build the remote server for ONE jurisdiction.

    Mirrors `server.create_server()` deliberately. The two entry points differ
    only in how the API key reaches the request; everything that decides WHICH
    tools exist is shared, so the hosted and stdio catalogues cannot diverge.

    `jurisdiction` is an argument rather than an environment read on purpose.
    The hosted deployment serves BOTH, so a process-wide env var could only
    describe one of them, and deploying the pair would need configuration that
    can be set wrong. The stdio server still reads `VAQUILL_JURISDICTION`,
    because there one process genuinely does serve one user.

    `auth` is per-SERVER because FastMCP reads `self.auth` when it builds each
    HTTP app, so a provider set here reaches every mount built from this
    instance. The OAuth mount and the path-key mount therefore cannot share one
    instance: `RequireAuthMiddleware` 401s a request carrying no Authorization
    header at all, which is exactly what a `/s/{api_key}` caller sends, so
    enabling OAuth on a shared instance would 401 every existing customer URL.
    `remote_main` builds one server per (jurisdiction, mount) for that reason.
    """
    # TWO addresses for the one backend. `upstream_url` is where requests GO (the
    # startup fetches and the shared client); it may be an internal address.
    # `base_url` is the PUBLIC address and is the only one a user or a model is
    # ever shown, so it is what the aliases build their canonical links from.
    base_url = get_base_url()
    upstream_url = get_upstream_url()
    timeout = get_timeout()
    if jurisdiction not in _SPEC_PATHS:
        raise ValueError(
            f"jurisdiction must be one of {sorted(_SPEC_PATHS)}, got {jurisdiction!r}"
        )

    # Same pruning as `create_server`: a deprecated alias is never a tool.
    openapi_spec = without_deprecated_operations(_fetch_openapi_spec(upstream_url, jurisdiction))
    # No API key at startup, so the public matrix is used. See
    # `_fetch_public_costs` for why that is complete rather than a compromise,
    # and why the jurisdiction has to be passed through to it explicitly.
    cost_entries = _fetch_public_costs(upstream_url, jurisdiction)
    tool_costs = _build_tool_costs(openapi_spec, cost_entries)

    # ONE client, built here because the provider needs it at construction
    # time, and closed by the lifespan below. An earlier draft built a second
    # one inside the lifespan, which left two alive and closed only one.
    user_agent = f"vaquill-mcp-remote/{__version__}"
    client = httpx2.AsyncClient(
        base_url=upstream_url,
        auth=_PerRequestBearerAuth(resolver),
        headers={
            "User-Agent": user_agent,
            "Accept": "application/json",
        },
        # Rewrites the agent per request to name the MCP client that caused it.
        # The header above is the fallback, and is what a request with no MCP
        # context (the startup fetches) still sends. See client_identity.py.
        event_hooks={"request": [make_client_stamp(user_agent)]},
        timeout=httpx2.Timeout(timeout, connect=10.0),
        transport=_build_transport(),
    )

    @contextlib.asynccontextmanager
    async def _lifespan(_server: FastMCP) -> AsyncIterator[None]:
        """Close the shared httpx client on shutdown."""
        logger.info(
            "Remote MCP server started (base_url=%s, upstream_url=%s, jurisdiction=%s)",
            base_url,
            upstream_url,
            jurisdiction,
        )
        try:
            yield
        finally:
            await client.aclose()
            logger.info("Remote MCP server stopped")

    name = SERVER_NAMES.get(jurisdiction, f"Vaquill Legal Research ({jurisdiction})")
    # `icons` and `website_url` are not decoration. FastMCP's OAuth consent
    # screen reads them off this object (`fastmcp.icons[0].src`,
    # `fastmcp.website_url`) to render the page a user sees mid-sign-in, and
    # without them it shows FastMCP's own logo and no link. That screen is the
    # one naming the ACTUAL calling client, so it is the one a user checks
    # before granting access to their account, and a generic vendor logo there
    # invites exactly the "is this real?" hesitation it exists to resolve.
    #
    # The square icon, on this host, comes FIRST: clients that take `icons[0]`
    # showed no logo while the off-host wide lockup led the list. The consent
    # screen still shows the lockup (oauth.py points its logo at it); see
    # brand_assets.py.
    protocol_settings.apply()
    server = FastMCP(
        name,
        version=__version__,
        instructions=instructions_for(jurisdiction),
        lifespan=_lifespan,
        auth=auth,
        icons=server_icons(),
        website_url="https://www.vaquill.ai",
    )

    @server.custom_route("/health", methods=["GET"])
    async def health_check(_request: Any) -> Any:
        """Health endpoint for Docker/load balancer probes."""
        from starlette.responses import JSONResponse

        return JSONResponse(
            {
                "status": "ok",
                "service": "vaquill-mcp",
                "version": __version__,
                "jurisdiction": jurisdiction,
            }
        )

    server.add_provider(
        OpenAPIProvider(
            openapi_spec=openapi_spec,
            client=client,
            mcp_names=_derive_mcp_names(openapi_spec),
            route_maps=_ROUTE_MAPS,
            mcp_component_fn=_make_customize_component(tool_costs),
            # Same reason as the stdio server: the live API is the source of
            # truth and some fields are nullable in practice but not declared.
            validate_output=False,
            **provider_path_options(),
        )
    )

    # Both mirror the stdio server deliberately, for the same reason the
    # provider config does: the hosted and stdio catalogues must not diverge.
    # Outermost, so FailureAlerts still sees the raw ValidationError. See argument_errors.py.
    server.add_middleware(ReadableArgumentErrors())
    server.add_middleware(ModelFriendlyArguments(error_hint_routes()))
    server.add_middleware(CredentialErrors())
    server.add_middleware(DeterministicToolOrder())
    server.add_middleware(ops_alerts.FailureAlerts(catalogue=jurisdiction))
    server.add_middleware(CaseLawErrorGuidance())
    server.add_middleware(StaleNotice())
    # Registered LAST so it is the innermost layer: it rebuilds the result from its
    # structured content, which would drop a line StaleNotice appends to `content`.
    if jurisdiction == "US":
        # Opt-in response_format=concise, inside StaleNotice for the same reason.
        server.add_middleware(ConciseResults())
        server.add_middleware(CitationReadyResults())
    # Drops our own refresh and measurement times from every result (freshness_mask.py).
    # Inside every layer that rebuilds a result, so they all see the masked form.
    server.add_middleware(FreshnessMask())
    # Innermost of all: one log line per call, and it sees upstream errors unrewritten. It
    # leaves the result alone, so CitationReadyResults' rebuild is unaffected.
    server.add_middleware(ToolCallLog(server.name))
    register_aliases(
        server, client, jurisdiction, base_url, published_tool_names(openapi_spec)
    )
    if jurisdiction == "US":
        register_us_tools(
            server,
            client,
            published_tool_names(openapi_spec),
            hand_written_costs(cost_entries),
            price_map=tool_price_map(openapi_spec),
        )
    register_resources(server, client, jurisdiction)
    register_prompts(server, jurisdiction)
    return server
