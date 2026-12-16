"""OAuth for the hosted server, and the token -> `vq_key_` turn behind it.

WHY OAUTH AT ALL
================

A Cowork cloud session runs in an Anthropic container with no shell the user
owns and no user-settable environment, so `"Authorization": "Bearer
${VAQUILL_API_KEY}"` in a plugin's `.mcp.json` is sent LITERALLY and every tool
call 401s behind a connector that reports healthy. That is not a bug to work
around; from Anthropic's Cowork architecture overview: "Connector authorization
tokens never enter the sandbox; connector calls are made on the server side."
The credential was never going to live where an environment variable could reach
it. OAuth is the only path with first-party documentation and a working user
flow.

TWO CREDENTIAL SHAPES ON ONE ENDPOINT
=====================================

`/mcp` must accept BOTH:

* `Bearer vq_key_...`, which works today, is what the README recommends, is what
  the published plugin sends, and is what every existing Claude Code
  registration holds. Turning `/mcp` into an OAuth-only endpoint would break all
  of them on the day OAuth shipped.
* an OAuth access token, for Cowork and the Connectors Directory.

`_VaquillTokenVerifier` is that fork. A `vq_key_` is accepted OPAQUELY and
passed through unchanged, exactly as before: `api.vaquill.ai` remains the only
authority on whether a key is valid, so this introduces no second opinion that
could disagree with it and no extra round trip on the hot path. An OAuth token
is verified properly, by signature, against the upstream JWKS.

WHY THE OAUTH TOKEN IS NOT FORWARDED
====================================

The MCP specification is explicit: "The MCP server MUST NOT pass through the
token it received from the MCP client." So the verified `sub` is resolved,
server-side, to a `vq_key_` the product mints for this connection, through the
backend's internal resolution endpoint. Metering, credits, rate limits and
refund discipline are all untouched, because the API still receives a `vq_key_`
and cannot tell anything changed.

WHY NOT LAZY AUTHENTICATION
===========================

Anthropic documents "lazy" (mixed) auth as the pattern for a server with both
public and protected tools: let anyone connect, list tools and call the public
ones, and return the 401 only when a protected tool is invoked. It reads like
the more generous option, and it does not apply here.

There is no tool on this server a caller could usefully invoke without a
credential. Even the zero-credit ones -- `list_statutes_coverage`,
`get_pricing`, `get_coverage` -- are served by `api.vaquill.ai`, which
authenticates every request and answers 401 without a valid key (measured
2026-09-07 against production). A lazy gate would therefore let a caller
connect, list twenty-five tools, and have every single one of them fail at the
API. That is precisely the "connector reports healthy, nothing works" shape this
whole project exists to remove.

Gating the endpoint also ends the older version of the same problem: before
this, `/mcp` listed all twenty-five tools to a caller with NO credential at all,
so a green connection proved nothing and every verification that stopped at
"it connected" was worthless.

CONFIGURATION, AND WHY IT IS OFF BY DEFAULT
===========================================

Absent `VAQUILL_OAUTH_*`, `build_auth_provider()` returns None and the server
behaves exactly as it does today. OAuth is therefore deployable as a config
change rather than a release, and an environment that has not been given an
authorization server cannot half-enable it.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import os
import re
import time

import httpx2
from fastmcp.server.auth import AccessToken, TokenVerifier
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from vaquill_mcp import cimd_resilience
from vaquill_mcp.brand_assets import LOCKUP_URL
from vaquill_mcp.connector_channel import (
    TOKEN_REQUEST,
    classify_client,
    redirect_hosts,
    request_evidence,
    schedule_report,
    subject_from_access_token,
)

#: Collection holding the browser evidence of a sign-in until its code is
#: exchanged. In the same (encrypted, Redis-backed) store as the codes, because
#: `/auth/callback` and `/token` can land on different replicas.
_EVIDENCE_COLLECTION = "mcp-connect-evidence"
#: Longer than the 5-minute code lifetime, so evidence never expires first.
_EVIDENCE_TTL_SECONDS = 900


def _evidence_key(code: str) -> str:
    """Store key for a code's evidence. Hashed, so no live code sits in a key name."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _code_from_redirect(response: object) -> str | None:
    """The authorization code in a 302 to the client's redirect URI, or None."""
    from urllib.parse import parse_qs, urlparse

    try:
        if getattr(response, "status_code", None) != 302:
            return None
        location = response.headers.get("location") or ""  # type: ignore[attr-defined]
        codes = parse_qs(urlparse(location).query).get("code") or []
        return codes[0] if codes and codes[0] else None
    except Exception:
        return None

logger = logging.getLogger(__name__)

#: Prefix identifying a Vaquill API key. A token starting with this is a
#: first-party credential and never an OAuth token; the two namespaces cannot
#: collide because we mint the prefix.
_KEY_PREFIX = "vq_key_"

#: How long a resolved connector key is reused before being re-resolved.
#: Bounded, not indefinite: revoking a connection has to take effect without a
#: restart. The backend's own auth cache is 60s, so this is the longer of two
#: bounds and the one that decides how stale a disconnect can be.
_KEY_CACHE_TTL_SECONDS = 300.0

#: `client_id` reported for a raw-key caller. Not a real OAuth client; it exists
#: because `AccessToken` requires the field, and a value that reads as what it
#: is beats an empty string in a log line.
_RAW_KEY_CLIENT_ID = "vaquill-api-key"


def oauth_enabled() -> bool:
    """True when this deployment has been given an authorization server."""
    return bool(os.environ.get("VAQUILL_OAUTH_UPSTREAM_JWKS_URI", "").strip())


class ConnectorKeyResolver:
    """Turns a verified OAuth subject into the `vq_key_` to spend.

    Cached per subject, because this sits on the path of EVERY tool call and the
    answer changes only when a user connects or disconnects. Cache misses cost
    one request to the backend; without the cache every single tool call would
    pay for one.
    """

    def __init__(self, base_url: str, secret: str, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._secret = secret
        self._timeout = timeout
        self._cache: dict[str, tuple[str, float]] = {}

    def _cached(self, subject: str) -> str | None:
        hit = self._cache.get(subject)
        if not hit:
            return None
        key, expires_at = hit
        if expires_at <= time.monotonic():
            # Drop rather than leave: a subject that stops connecting should not
            # keep its entry alive in a long-running process.
            self._cache.pop(subject, None)
            return None
        return key

    async def resolve(self, subject: str) -> str:
        """The connector key for this subject. Raises on failure."""
        cached = self._cached(subject)
        if cached:
            return cached

        async with httpx2.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/api/v1/internal/connector-keys/resolve",
                json={"userId": subject, "connector": "mcp"},
                # Lowercase on purpose. Over HTTP/1.1 a header keeps the case it was
                # sent in, and a Cloudflare rule in front of this route once compared
                # the NAME case-sensitively, so "X-Vaquill-Internal" was blocked with a
                # 403 for a week (2026-10-14 to 2026-10-21) and every OAuth tool call
                # failed. HTTP/2 lowercases names, which is why curl never saw it.
                headers={"x-vaquill-internal": self._secret},
            )
        if response.status_code != 200:
            # Deliberately does NOT include the response body. This endpoint
            # returns a raw key on success, and an error path that echoed the
            # body would eventually echo one into a log or a tool error shown to
            # the model.
            raise ValueError(
                "Could not resolve a Vaquill API key for this account "
                f"(status {response.status_code}). Sign in again at "
                "https://www.vaquill.ai/developer, or contact support."
            )

        key = (response.json() or {}).get("apiKey", "")
        if not key.startswith(_KEY_PREFIX):
            raise ValueError("Connector key resolution returned an unusable credential")

        self._cache[subject] = (key, time.monotonic() + _KEY_CACHE_TTL_SECONDS)
        return key

    def forget(self, subject: str) -> None:
        """Drop a cached key, so the next call re-resolves it."""
        self._cache.pop(subject, None)


class RawApiKeyVerifier(TokenVerifier):
    """Accept a `vq_key_` as a bearer credential, opaquely.

    NOT validated here, on purpose. `api.vaquill.ai` is the single authority on
    whether a key is live, and asking a second system would add a round trip to
    every request plus a way for the two answers to disagree. An invalid key
    still fails, at the API call, with the API's own message -- exactly as it
    does today.

    This exists so that turning OAuth on does NOT break the credential shape
    that works today: `Bearer vq_key_...` is what the README recommends, what
    the published plugin sends, and what every existing Claude Code
    registration holds. Composed via `MultiAuth` rather than passed to
    `OAuthProxy(token_verifier=...)`, which would never see it: the proxy's
    verifier is called with the UPSTREAM token during its token swap, not with
    the credential the client presented.
    """

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token.startswith(_KEY_PREFIX):
            return None
        return AccessToken(
            token=token,
            client_id=_RAW_KEY_CLIENT_ID,
            scopes=[],
            subject=None,
        )


# ---------------------------------------------------------------------------
# Durable OAuth state
# ---------------------------------------------------------------------------

# What the proxy keeps in `client_storage` is not a cache. It holds the active
# authorization transactions, the issued authorization codes, the client
# registrations, the JTI mapping from a FastMCP token to its upstream one, and
# the refresh-token metadata. Lose it and every connected user is signed out
# with "Connection has expired"; SHARE it wrongly and OAuth breaks outright,
# because `/authorize` and `/oauth/callback` can land on different replicas and
# the callback cannot find the transaction the first one wrote.
#
# 🔴 The default is a local encrypted FileTreeStore under `settings.home`. That
# is documented by FastMCP as development-only, and on this image it is inside
# the container, so a REDEPLOY SIGNS EVERYONE OUT. Measured 2026-09-08: routine
# deploys for unrelated changes killed a live session twice in one afternoon.
#
# The second half is `jwt_signing_key`. Left unset, FastMCP derives it from
# `upstream_client_secret` via HKDF, and the storage encryption key (and so the
# storage DIRECTORY) is derived from that in turn. Rotating the Supabase client
# secret would therefore orphan the entire store and sign everyone out again,
# silently. An explicit key decouples the two, which is exactly why upstream
# documents the pair as one production setting rather than two.
#
# WHERE these point in production, and what changing any of them does to people
# who are already connected: `origin.py`'s docstring, "ADDING A CONNECTOR WHOSE
# USERS NEVER HAVE TO SIGN IN AGAIN" and "WHAT SIGNS EVERY CONNECTED USER OUT".
# In short: the Redis URL names the dedicated `mcp-oauth-redis-3pprj3` with one
# database per host, never the shared application Redis; the two keys are shared
# across hosts and rotating either signs everyone out.
_STORAGE_ENV = (
    "VAQUILL_OAUTH_REDIS_URL",
    "VAQUILL_OAUTH_JWT_SIGNING_KEY",
    "VAQUILL_OAUTH_STORAGE_ENCRYPTION_KEY",
)

# 🔴 "Half-configured raises" (below) does not cover NONE-configured, and that is
# the way a hosted deploy actually loses its sessions: an env edit that drops all
# three variables boots cleanly, logs one warning nobody reads, and signs every
# connected user out on that deploy and on every one after it. The hosted image
# therefore declares itself in the Dockerfile (reviewed code, not a Dokploy
# field), and a container that declares it REFUSES to serve OAuth on the
# ephemeral store. A local checkout, the stdio server and the test suite never
# set it, so they keep the development default.
_REQUIRE_DURABLE_ENV = "VAQUILL_REQUIRE_DURABLE_OAUTH"


def _durable_storage_required() -> bool:
    return os.environ.get(_REQUIRE_DURABLE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _durable_storage() -> tuple[object | None, str | None]:
    """Return `(client_storage, jwt_signing_key)` for a production deployment.

    `(None, None)` when none of the three variables is set, which keeps the
    development default: a local encrypted file store, ephemeral on this image.

    Configuring SOME of them raises. A half-configured store is worse than none,
    because it looks configured and still loses sessions on the one event it
    exists to survive.
    """
    values = {name: os.environ.get(name, "").strip() for name in _STORAGE_ENV}
    supplied = {name for name, value in values.items() if value}
    if not supplied:
        if _durable_storage_required():
            raise RuntimeError(
                "OAuth is enabled on a hosted image but none of "
                f"{', '.join(_STORAGE_ENV)} is set, so every redeploy would sign "
                "every connected user out. Refusing to start. Set all three, or "
                f"unset {_REQUIRE_DURABLE_ENV} to run on the ephemeral store on purpose."
            )
        logger.warning(
            "OAuth state is stored on local disk inside the container, so a "
            "redeploy will sign every connected user out. Set %s together for "
            "a durable store.",
            ", ".join(_STORAGE_ENV),
        )
        return None, None
    if supplied != set(_STORAGE_ENV):
        raise RuntimeError(
            "OAuth durable storage is half-configured. Set all of "
            f"{', '.join(_STORAGE_ENV)} or none of them; missing: "
            f"{', '.join(sorted(set(_STORAGE_ENV) - supplied))}"
        )

    from cryptography.fernet import Fernet
    from key_value.aio.stores.redis import RedisStore
    from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

    # Encrypted AT REST, not merely behind Redis auth. The upstream Supabase
    # access and refresh tokens live in these values; anyone who can read the
    # Redis keyspace would otherwise read them in plaintext.
    storage = FernetEncryptionWrapper(
        key_value=RedisStore(url=values["VAQUILL_OAUTH_REDIS_URL"]),
        fernet=Fernet(values["VAQUILL_OAUTH_STORAGE_ENCRYPTION_KEY"]),
    )
    logger.info("OAuth state persisted to Redis; sessions survive a redeploy")
    return storage, values["VAQUILL_OAUTH_JWT_SIGNING_KEY"]


_DAY = 86400


def _days_from_env(name: str, default: int, *, low: int, high: int) -> int:
    """A whole number of days from the environment, or `default` when unset.

    A bad value raises at start-up, like every other OAuth setting here: a typo
    that silently fell back to the default would be a lifetime nobody chose.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        days = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number of days, got {raw!r}") from None
    if not low <= days <= high:
        raise ValueError(f"{name} must be between {low} and {high} days, got {days}")
    return days


def refresh_token_seconds() -> int:
    """How long a connection survives without being used. Default 365 days.

    This is a SLIDING window, and that is not something FastMCP does for us.
    Supabase (GoTrue) answers a refresh with no `refresh_expires_in`, and
    `OAuthProxy.exchange_refresh_token` then takes its `elif` branch
    (fastmcp 4.0.1, oauth_proxy/proxy.py:1886-1890, "Keep existing expiry if
    upstream doesn't provide new one") and carries the ORIGINAL expiry forward
    on every rotation. The clock starts once, at authorization, and never
    resets: measured 2026-11-10 by running the real exchange against a
    GoTrue-shaped upstream, where a connection with 1 day left came out of a
    successful refresh with 1.00 day left. An earlier version of this docstring
    said "every refresh issues a fresh token, so a client in regular use never
    reaches the limit". It was false: the 30-day value shipped 2026-10-14 was a
    hard ceiling, and measured usage (average working session 23.8 days, 39 of
    133 past 30, longest 57) meant forced sign-outs from 2026-11-13.
    `VaquillOAuthProxy._slide_refresh_expiry` is what makes the window slide.

    Supabase imposes no cap of its own (0 of 2,909 sessions carry `not_after`,
    the longest has run 203.7 days), so this value is the only ceiling there is.
    365 is the most `_days_from_env` allows and FastMCP's own default. A stolen
    refresh token is bounded by `/revoke` and by rotation (each is single use),
    not by shortening the lifetime of everyone's session.
    """
    return _days_from_env("VAQUILL_OAUTH_REFRESH_TOKEN_DAYS", 365, low=1, high=365) * _DAY


def client_registration_seconds() -> int:
    """How long a dynamically registered client is kept. Default 730 days.

    Registration is open (the point of DCR), so without an expiry every
    registration lives forever. A record is renewed each time that client
    refreshes a token, so a client in use never loses it. Keep this longer than
    `refresh_token_seconds`, or an active session could outlive its client: the
    client lookup then fails and `/token` answers 401 `invalid_client` for a
    refresh token that is itself still good. 730 days is the ceiling
    `_days_from_env` allows and twice the refresh lifetime.
    """
    return _days_from_env("VAQUILL_OAUTH_CLIENT_REGISTRATION_DAYS", 730, low=1, high=730) * _DAY


def _token_fingerprint(token: object) -> str:
    """First 8 hex of the token's SHA-256: enough to match log lines, useless to replay.

    The same shape FastMCP prints in its own `token_hash=` warning, so a line
    from here and one from the library can be matched. NEVER log the token.
    """
    if not isinstance(token, str) or not token:
        return "none"
    return hashlib.sha256(token.encode()).hexdigest()[:8]


def _allowed_redirect_uris() -> list[str] | None:
    """Operator-set client redirect allowlist, or None (accept any, as before)."""
    raw = os.environ.get("VAQUILL_OAUTH_ALLOWED_REDIRECT_URIS", "")
    patterns = [p.strip() for p in raw.split(",") if p.strip()]
    return patterns or None


#: FastMCP's fixed refusal texts from `exchange_refresh_token` (4.0.1), mapped to a
#: reason we can log. Matched whole, so a reworded message degrades to
#: `error:invalid_grant` rather than to a wrong reason.
_FASTMCP_REFUSALS = {
    "Invalid refresh token": "jwt_invalid",
    "Refresh token mapping not found": "mapping_not_found",
    "Upstream token not found": "upstream_record_not_found",
    "Refresh not supported for this token": "no_upstream_refresh_token",
}


@functools.cache
def _refresh_safe_proxy_class():
    """`OAuthProxy` whose refused refresh is an OAuth error and not a crash.

    Observed in production 2026-10-02: `POST /token` answered
    `500 KeyError: 'access_token'` eight times in two hours, and each was followed
    within seconds by a burst of `401 invalid_token` on /mcp from the same client.

    After the upstream refresh FastMCP reads `token_response["access_token"]`
    unguarded. Supabase (GoTrue) refuses a refresh with
    `{"code", "error_code", "msg"}`, which has no `error` key, so the OAuth client
    library does not raise and hands back a dict with no token in it. The lookup
    then crashes. A 500 tells a client to retry, so it keeps presenting its dead
    access token (the `invalid_token` burst) and never re-authorizes.

    RFC 6749 section 5.2 says what to answer: `invalid_grant`, a 400, which tells
    the client to discard its credentials and authorize again. Only the missing
    `access_token` is translated; any other failure keeps its own shape, because
    a catch-all here would hide the next real bug behind a clean-looking error.

    Built lazily and cached: fastmcp is imported on first use so a stdio server
    with OAuth off never pays for it.
    """
    from fastmcp.server.auth import OAuthProxy
    from mcp.server.auth.provider import TokenError
    from mcp.server.auth.settings import RevocationOptions

    _REFUSED = "The refresh token is no longer valid. Authorize the connection again."

    class _UpstreamRefreshRefused(Exception):  # noqa: N818 - a signal, not an error type
        """The upstream refused a refresh. Becomes `TokenError` OUTSIDE fastmcp's block.

        🔴 Never raise `TokenError` from inside the upstream client. fastmcp calls
        it within `async with self._upstream_oauth_client()`, a contextlib
        context manager, and contextlib assigns `__traceback__` to an exception
        passing through it. mcp 2.3.0 made `TokenError` a FROZEN dataclass, so
        that assignment raises `FrozenInstanceError` and the refusal reaches the
        client as a 500 again: the exact bug this class exists to fix, brought
        back by a dependency release with no change on our side. An ordinary
        exception crosses the block safely; `exchange_refresh_token` below, which
        runs after the block has exited, does the translation.
        """

    class _RefusalAwareClient:
        """The upstream OAuth client, answering a refused refresh as `invalid_grant`.

        A refusal is detected where it happens: a refresh answer with no
        `access_token`. The upstream's `error_code` and `msg` are logged, because
        they are what separates a rotation race from a revoked grant, and nothing
        else from the body is: a refusal body is not trusted to be free of tokens.
        Every other attribute is the wrapped client's own.
        """

        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        async def refresh_token(self, *args, **kwargs):
            response = await self._inner.refresh_token(*args, **kwargs)
            if isinstance(response, dict) and "access_token" not in response:
                logger.warning(
                    "oauth_upstream_refresh_refused error_code=%s message=%s",
                    response.get("error_code") or response.get("error"),
                    response.get("msg") or response.get("error_description"),
                )
                raise _UpstreamRefreshRefused
            return response

    class VaquillOAuthProxy(OAuthProxy):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            # FastMCP publishes `/revoke` (RFC 7009) only when an UPSTREAM
            # revocation endpoint is configured, and Supabase has none for this
            # flow, so a client could never end a session. Local revocation is
            # what matters: it deletes the refresh token this server issued, so
            # it can no longer be exchanged. Upstream revocation stays unset, and
            # FastMCP skips it cleanly. An access token already issued is not
            # recalled; it lapses with its own lifetime (about an hour).
            self.revocation_options = RevocationOptions(enabled=True)

        async def _renew_client(self, client_id: str | None) -> None:
            """Reset a registered client's expiry. Never lets a failure reach the caller."""
            if not client_id:
                return
            try:
                client = await self._client_store.get(key=client_id)
                if client is not None:
                    await self._client_store.put(
                        key=client_id, value=client, ttl=client_registration_seconds()
                    )
            except Exception:
                logger.warning("oauth_client_renew_failed client_id=%s", client_id, exc_info=True)

        async def _slide_refresh_expiry(self, refresh_token) -> None:
            """Give the stored upstream record a FULL refresh lifetime, from now.

            Runs BEFORE `super().exchange_refresh_token`, which derives everything
            from `upstream_token_set.refresh_token_expires_at`: the new refresh
            JWT's `exp`, the TTL of the JTI mapping, of the refresh-token
            metadata and of the record itself. Resetting that one field therefore
            slides all four together, where patching them one by one afterwards
            would leave the JWT's `exp` at the old value. See
            `refresh_token_seconds` for the defect (Supabase sends no
            `refresh_expires_in`, so FastMCP preserves the original expiry).

            Only a refresh token this server signed and has not expired reaches
            the write, so it cannot revive a lapsed connection. If upstream then
            refuses the refresh the record stays extended, which is harmless: the
            old token is still the one that failed, and a transient upstream
            outage should not shorten a session either.

            Never raises. A fastmcp release that renames these internals degrades
            to the old hard ceiling, loudly, rather than breaking every refresh.
            """
            try:
                payload = self.jwt_issuer.verify_token(
                    refresh_token.token, expected_token_use="refresh"
                )
                mapping = await self._jti_mapping_store.get(key=payload["jti"])
                if mapping is None:
                    return
                record = await self._upstream_token_store.get(key=mapping.upstream_token_id)
                if record is None or not record.refresh_token:
                    return
                lifetime = refresh_token_seconds()
                record.refresh_token_expires_at = time.time() + lifetime
                await self._upstream_token_store.put(
                    key=record.upstream_token_id, value=record, ttl=lifetime
                )
            except Exception as exc:
                logger.warning(
                    "oauth_refresh_slide_skipped reason=%s client_id=%s token=%s",
                    type(exc).__name__,
                    getattr(refresh_token, "client_id", None),
                    _token_fingerprint(getattr(refresh_token, "token", None)),
                )

        async def get_client(self, client_id: str):
            client = await super().get_client(client_id)
            if client is None:
                # `/token` answers 401 `invalid_client` for this and says nothing
                # else. The usual cause is a registration that lapsed (see
                # `client_registration_seconds`) or a redeploy without durable storage.
                logger.warning("oauth_client_unknown client_id=%.120r", client_id)
            return client

        async def load_refresh_token(self, client, refresh_token):
            loaded = await super().load_refresh_token(client, refresh_token)
            if loaded is None:
                await self._log_refresh_rejected(client, refresh_token)
            return loaded

        async def _log_refresh_rejected(self, client, token: str) -> None:
            """Say WHICH client and token a refresh rejection was, and why. Hash prefix only."""
            try:
                jwt_valid = True
                try:
                    self.jwt_issuer.verify_token(token, expected_token_use="refresh")
                except Exception:
                    jwt_valid = False
                from fastmcp.server.auth.oauth_proxy.proxy import _hash_token

                stored = await self._refresh_token_store.get(key=_hash_token(token))
                if stored is None:
                    # With `jwt_valid=True` the token is ours and unexpired but the
                    # store has lost it: rotated already, revoked, or evicted. With
                    # `jwt_valid=False` it is expired or signed by a key this
                    # process no longer has (a redeploy without durable storage).
                    reason = "not_in_store"
                else:
                    reason = "client_mismatch"
                logger.warning(
                    "oauth_refresh_token_rejected client_id=%s token=%s reason=%s jwt_valid=%s",
                    getattr(client, "client_id", None),
                    _token_fingerprint(token),
                    reason,
                    jwt_valid,
                )
            except Exception:
                logger.warning(
                    "oauth_refresh_token_rejected client_id=%s token=%s reason=unclassified",
                    getattr(client, "client_id", None),
                    _token_fingerprint(token),
                )

        async def register_client(self, client_info):
            await super().register_client(client_info)
            await self._renew_client(client_info.client_id)

        async def _subject_for_code(self, code: str) -> str | None:
            """The Supabase user id behind an authorization code. Read-only; never raises."""
            try:
                code_model = await self._code_store.get(key=code)
                tokens = getattr(code_model, "idp_tokens", None) or {}
                return subject_from_access_token(tokens.get("access_token"))
            except Exception:
                return None

        async def _handle_idp_callback(self, request):
            """Keep the person's browser evidence against the code it is about to get.

            This is the step right after the person signs in on app.vaquill.ai,
            so the request comes from THEIR browser, where `/token` comes from
            the AI platform's servers. FastMCP mints the code inside this
            handler and only shows it in the 302 to the client, so it is read
            from there. Never fails the callback.
            """
            evidence = request_evidence(request.scope)
            response = await super()._handle_idp_callback(request)
            code = _code_from_redirect(response)
            if code and evidence:
                try:
                    await self._client_storage.put(
                        key=_evidence_key(code),
                        value=evidence,
                        collection=_EVIDENCE_COLLECTION,
                        ttl=_EVIDENCE_TTL_SECONDS,
                    )
                except Exception as exc:
                    logger.warning(
                        "oauth_connect_evidence_not_stored error_type=%s",
                        type(exc).__name__,
                    )
            return response

        async def _browser_evidence_for(self, code: str) -> dict | None:
            """Take (read and delete) a code's browser evidence. Never raises."""
            try:
                key = _evidence_key(code)
                evidence = await self._client_storage.get(key=key, collection=_EVIDENCE_COLLECTION)
                if evidence is not None:
                    await self._client_storage.delete(key=key, collection=_EVIDENCE_COLLECTION)
                return dict(evidence) if evidence else None
            except Exception:
                return None

        async def exchange_authorization_code(self, client, authorization_code):
            # Read the subject BEFORE super() runs: it deletes the one-time code.
            subject = await self._subject_for_code(authorization_code.code)
            platform = TOKEN_REQUEST.get()
            result = await super().exchange_authorization_code(client, authorization_code)
            # After the token is issued, so a failed exchange is never reported, and
            # fire-and-forget, so attribution can never slow or fail a sign-in.
            if subject:
                browser = await self._browser_evidence_for(authorization_code.code)
                client_name = str(getattr(client, "client_name", None) or "")[:200]
                schedule_report(
                    subject,
                    classify_client(
                        getattr(client, "client_id", None),
                        getattr(client, "client_name", None),
                        getattr(client, "redirect_uris", None),
                    ),
                    getattr(client, "client_id", None),
                    {
                        "clientName": client_name or None,
                        "redirectHosts": redirect_hosts(getattr(client, "redirect_uris", None)),
                        "browser": browser,
                        "platform": platform,
                    },
                )
            return result

        def _create_upstream_oauth_client(self):
            return _RefusalAwareClient(super()._create_upstream_oauth_client())

        async def _upstream_token_id_for(self, refresh_token) -> str | None:
            """The upstream record a presented refresh token points at. Read-only; never raises."""
            try:
                payload = self.jwt_issuer.verify_token(
                    refresh_token.token, expected_token_use="refresh"
                )
                mapping = await self._jti_mapping_store.get(key=payload["jti"])
                return mapping.upstream_token_id if mapping is not None else None
            except Exception:
                return None

        def _jwt_failure(self, token) -> str | None:
            """Why our own signature check rejects `token`, as an exception CLASS name."""
            try:
                self.jwt_issuer.verify_token(token, expected_token_use="refresh")
            except Exception as exc:
                return type(exc).__name__
            return None

        async def exchange_refresh_token(self, client, refresh_token, scopes):
            client_id = getattr(client, "client_id", None)
            token = getattr(refresh_token, "token", None)
            fingerprint = _token_fingerprint(token)

            # SHARE `load_access_token`'s per-record lock (fastmcp 4.0.1,
            # oauth_proxy/proxy.py:2217, `_get_refresh_lock`). Its transparent
            # refresh rotates the upstream refresh token under that lock while
            # this method, which takes none, reads the record and presents the
            # SAME upstream token to Supabase: two rotations of one token.
            # Serialising them makes the second read the rotation the first
            # wrote. The lock is per record, so one user's refresh never waits
            # on another's, and nothing called under it calls back into here.
            # PER PROCESS: sufficient for the one replica / one uvicorn worker
            # this runs as, and only narrows the race under more.
            # The fallback LOGS. Both halves of this override lean on private
            # fastmcp members, and a silent fallback is the same shape of defect
            # as the hard cap it replaced: the protection stops working while
            # every test still passes and nothing in production says so. The
            # slide already logs `oauth_refresh_slide_skipped`; without the line
            # below, a renamed `_get_refresh_lock` would reopen the rotation race
            # invisibly. Measured on fastmcp 4.0.1 and 4.1.7 (2026-11-10): the
            # member exists on both and the lock engages, so this is a guard
            # against a future release, not a live path.
            get_lock = getattr(self, "_get_refresh_lock", None)
            upstream_id = await self._upstream_token_id_for(refresh_token) if get_lock else None
            lock = get_lock(upstream_id) if (get_lock and upstream_id) else None
            if lock is None:
                logger.warning(
                    "oauth_refresh_lock_skipped reason=%s client_id=%s token=%s",
                    "no_lock_helper" if get_lock is None else "no_upstream_id",
                    client_id,
                    fingerprint,
                )
                return await self._exchange_refresh_token(client, refresh_token, scopes, client_id, fingerprint)
            async with lock:
                return await self._exchange_refresh_token(client, refresh_token, scopes, client_id, fingerprint)

        async def _exchange_refresh_token(self, client, refresh_token, scopes, client_id, fingerprint):
            await self._slide_refresh_expiry(refresh_token)
            try:
                result = await super().exchange_refresh_token(client, refresh_token, scopes)
                await self._renew_client(client_id)
                return result
            except _UpstreamRefreshRefused:
                logger.warning(
                    "oauth_refresh_refused client_id=%s token=%s reason=upstream_refused",
                    client_id,
                    fingerprint,
                )
                raise TokenError("invalid_grant", _REFUSED) from None
            except KeyError as exc:
                if exc.args != ("access_token",):
                    raise
                logger.warning(
                    "oauth_refresh_upstream_returned_no_access_token client_id=%s token=%s",
                    client_id,
                    fingerprint,
                )
                raise TokenError("invalid_grant", _REFUSED) from exc
            except TokenError as exc:
                # FastMCP's own refusals, which it logs at DEBUG (invisible in
                # production) or not at all. The reason is taken from its fixed
                # description strings only: the dynamic one ("Upstream refresh
                # failed: ...") carries the upstream's text and is replaced by
                # the cause's class. Never the description itself.
                description = getattr(exc, "error_description", "") or ""
                cause = exc.__cause__
                if isinstance(cause, _UpstreamRefreshRefused):
                    reason = "upstream_refused"
                elif description.startswith("Upstream refresh failed"):
                    reason = f"upstream_error:{type(cause).__name__}"
                elif description in _FASTMCP_REFUSALS:
                    reason = _FASTMCP_REFUSALS[description]
                else:
                    reason = f"error:{exc.error}"
                detail = ""
                if reason == "jwt_invalid":
                    detail = f" jwt_error={self._jwt_failure(getattr(refresh_token, 'token', None))}"
                logger.warning(
                    "oauth_refresh_refused client_id=%s token=%s reason=%s%s",
                    client_id,
                    fingerprint,
                    reason,
                    detail,
                )
                raise

    return VaquillOAuthProxy


def build_auth_provider():
    """The auth provider for the `/mcp` mounts, or None when unconfigured.

    Returns None absent `VAQUILL_OAUTH_*`, and that is the deployed default:
    the endpoint keeps behaving exactly as it does today, so OAuth arrives as a
    config change rather than a release, and an environment that has not been
    given an authorization server cannot half-enable it.

    WHY `OAuthProxy` RATHER THAN A BARE RESOURCE-SERVER PROVIDER
    ===========================================================

    Three reasons, each measured against the alternative of forwarding the
    upstream's own metadata:

    * CIMD. Claude selects Client ID Metadata Documents only when the metadata
      advertises BOTH `client_id_metadata_document_supported` and `"none"` in
      `token_endpoint_auth_methods_supported`. Miss either and it falls back to
      Dynamic Client Registration silently, with no error. `OAuthProxy` sets
      both together; a forwarding provider advertises whatever the upstream
      happens to say, which for Supabase today is neither.
    * Loopback redirect ports. The proxy registers ONE fixed redirect URI
      upstream and handles the client's ephemeral loopback port itself, which
      is how Claude Code authenticates (RFC 8252 section 7.3). The upstream
      never sees a loopback URI, so an upstream that mishandles them cannot
      break the flow.
    * Audience. The proxy issues its own tokens bound to this resource, which
      is the cross-server replay protection that RFC 8707 resource indicators
      would otherwise provide and Supabase does not support.

    `MultiAuth` then adds the raw-key verifier alongside it. Routes and OAuth
    metadata come from the proxy; the verifier only widens what counts as a
    valid credential.

    `require_authorization_consent=False` because the upstream authorization
    server already shows a consent screen we build and own. Leaving it on asks
    the same user the same question twice in one flow.
    """
    if not oauth_enabled():
        return None

    from fastmcp.server.auth import MultiAuth
    from fastmcp.server.auth.providers.jwt import JWTVerifier

    if client_registration_seconds() <= refresh_token_seconds():
        # Not fatal (a deployment that set only one of the two days would stop
        # starting), but it is the defect `client_registration_seconds` warns of.
        logger.warning(
            "VAQUILL_OAUTH_CLIENT_REGISTRATION_DAYS (%d) is not longer than "
            "VAQUILL_OAUTH_REFRESH_TOKEN_DAYS (%d): a session can outlive its client "
            "record, and /token then answers 401 invalid_client for a good refresh token.",
            client_registration_seconds() // _DAY,
            refresh_token_seconds() // _DAY,
        )

    required = {
        "VAQUILL_OAUTH_UPSTREAM_JWKS_URI": os.environ.get(
            "VAQUILL_OAUTH_UPSTREAM_JWKS_URI", ""
        ),
        "VAQUILL_OAUTH_UPSTREAM_ISSUER": os.environ.get(
            "VAQUILL_OAUTH_UPSTREAM_ISSUER", ""
        ),
        "VAQUILL_OAUTH_AUTHORIZE_URL": os.environ.get(
            "VAQUILL_OAUTH_AUTHORIZE_URL", ""
        ),
        "VAQUILL_OAUTH_TOKEN_URL": os.environ.get("VAQUILL_OAUTH_TOKEN_URL", ""),
        "VAQUILL_OAUTH_CLIENT_ID": os.environ.get("VAQUILL_OAUTH_CLIENT_ID", ""),
        "VAQUILL_OAUTH_CLIENT_SECRET": os.environ.get(
            "VAQUILL_OAUTH_CLIENT_SECRET", ""
        ),
        "VAQUILL_PUBLIC_URL": os.environ.get("VAQUILL_PUBLIC_URL", ""),
    }
    missing = sorted(name for name, value in required.items() if not value.strip())
    if missing:
        # Fail LOUDLY at startup rather than serving a half-configured OAuth
        # endpoint. Claude caches a discovery document globally by URL for about
        # five minutes, shared across all users, so a wrong one outlives the
        # misconfiguration that produced it.
        raise ValueError(
            "OAuth is enabled but incompletely configured. Missing: "
            + ", ".join(missing)
        )

    upstream_jwt = JWTVerifier(
        jwks_uri=required["VAQUILL_OAUTH_UPSTREAM_JWKS_URI"],
        issuer=required["VAQUILL_OAUTH_UPSTREAM_ISSUER"],
        algorithm=os.environ.get("VAQUILL_OAUTH_ALGORITHM", "ES256"),
        audience=os.environ.get("VAQUILL_OAUTH_AUDIENCE", "authenticated"),
    )

    client_storage, jwt_signing_key = _durable_storage()

    proxy = _refresh_safe_proxy_class()(
        # OPT-IN redirect allowlist, unset by default so no connecting client
        # changes behaviour. Comma-separated FastMCP patterns, e.g.
        # `https://claude.ai/api/mcp/auth_callback,http://localhost:*`.
        allowed_client_redirect_uris=_allowed_redirect_uris(),
        client_storage=client_storage,
        jwt_signing_key=jwt_signing_key,
        upstream_authorization_endpoint=required["VAQUILL_OAUTH_AUTHORIZE_URL"],
        upstream_token_endpoint=required["VAQUILL_OAUTH_TOKEN_URL"],
        upstream_client_id=required["VAQUILL_OAUTH_CLIENT_ID"],
        upstream_client_secret=required["VAQUILL_OAUTH_CLIENT_SECRET"],
        token_verifier=upstream_jwt,
        base_url=required["VAQUILL_PUBLIC_URL"],
        # `offline_access`, and ONLY that, for a measured reason.
        #
        # Claude requests whatever this server advertises in `scopes_supported`,
        # and the proxy forwards it upstream. Advertising nothing means Supabase
        # is asked for no refresh token, so when the upstream access token
        # expires (about an hour) the proxy has nothing to refresh with and the
        # connection dies with no way back except reconnecting by hand. Verified
        # 2026-09-07 that the upstream lists `offline_access` in its own
        # `scopes_supported`, so it will honour the request.
        #
        # `openid` is deliberately NOT requested. It makes Supabase mint an ID
        # token, and Supabase's own docs say ID token generation FAILS on a
        # symmetric HS256 project. We verify the access token against JWKS and
        # never read an ID token, so asking for one would buy a failure mode and
        # nothing else.
        valid_scopes=["offline_access"],
        # Our own refresh tokens expire (365 days by default) and the window slides on
        # every refresh; see `refresh_token_seconds` for why that needs our code.
        fallback_refresh_token_expiry_seconds=refresh_token_seconds(),
        enable_cimd=True,
        # "remember", NOT False, and not True either.
        #
        # There are two consent screens in this flow and neither is removable.
        # The upstream's is ours to build (Supabase Auth ships no hosted consent
        # UI, so the flow dead-ends without it) but it names the client
        # registered WITH Supabase, which is this proxy's single static OAuth
        # app -- "Vaquill AI MCP" regardless of who is really asking. Only the
        # proxy's screen names the ACTUAL downstream caller, which is what makes
        # it the defence against a confused deputy: a malicious client borrowing
        # our static upstream client_id to obtain a token the user never
        # knowingly granted. The MCP specification requires a proxy to keep a
        # per-user registry of approved client_ids for exactly this reason.
        #
        # "remember" keeps that protection where it matters and drops it where
        # it does not: the screen shows on the FIRST authorization for a given
        # (client_id, redirect_uri) in a browser, and cross-site navigations are
        # still prompted, so an attacker arriving from elsewhere cannot inherit
        # the silent approval. What it removes is the second and subsequent
        # prompt for a user reconnecting a client they have already vouched for.
        #
        # Never False. That is the setting FastMCP warns about, and the warning
        # is right.
        require_authorization_consent="remember",
    )
    # Retry a failed client-metadata fetch and fall back to the last good copy:
    # a one-off 302 from chatgpt.com showed "Client Not Registered" on
    # 2026-12-10. See cimd_resilience.py.
    cimd_resilience.install(proxy)
    # ChatGPT's portal client sends PKCE-only token requests; see cimd_resilience.py.
    cimd_resilience.install_public_cimd_token_auth()
    return MultiAuth(server=proxy, verifiers=[RawApiKeyVerifier()])


def build_connector_key_resolver() -> ConnectorKeyResolver | None:
    """The OAuth-subject -> `vq_key_` resolver, or None when unconfigured.

    Separate from `build_auth_provider` because the two fail independently and
    should be diagnosable independently: an authorization server with no
    resolution secret authenticates users and then cannot bill them, which is a
    different broken from not authenticating at all.

    Returns None when `VAQUILL_INTERNAL_SECRET` is unset, and an OAuth caller
    then gets the same "Missing API key" error a credential-less caller does.
    That is the honest failure: no secret means no way to resolve a key, and
    inventing one would be worse than saying so.
    """
    secret = os.environ.get("VAQUILL_INTERNAL_SECRET", "").strip()
    if not secret:
        if oauth_enabled():
            logger.warning(
                "OAuth is enabled but VAQUILL_INTERNAL_SECRET is unset: "
                "OAuth callers will authenticate and then fail at the first tool call"
            )
        return None
    from vaquill_mcp.config import get_upstream_url

    return ConnectorKeyResolver(get_upstream_url(), secret)


# ---------------------------------------------------------------------------
# Brand skin for the proxy's consent screen
# ---------------------------------------------------------------------------

#: Tokens copied from the product's own `globals.css`, so the screen a user
#: lands on mid-sign-in looks like the product they are signing in to. Values,
#: not variables, because this CSS is injected into a page that has none of the
#: app's stylesheets.
#:
#: WHY THERE IS NO WEBFONT HERE
#: ============================
#:
#: The consent page ships `default-src 'none'` with no `font-src`, so a
#: `@font-face` or a Google Fonts `@import` is blocked by the page's own CSP,
#: and `'none'` covers our own origin too. Loading the product's Fraunces and
#: Inter would mean widening that policy on the one page where a user hands
#: over access to their account, and paying for a third-party font round trip
#: mid-authorization. Both families are named first in the stack anyway, so a
#: visitor who has them installed gets them and everyone else gets the system
#: stack FastMCP already used.
_BRAND_CSS = """
:root {
    /* Inert, and the marker that says this page was skinned. Asserted by the
       tests and readable in devtools; the comments around it do not ship. */
    --vaquill-brand-skin: 1;
}

/* vaquill brand skin, appended after FastMCP's base styles so it wins on
   equal specificity. Every rule here is cosmetic: if FastMCP renames a class
   the rule stops matching and the page renders in its default styling rather
   than breaking. The selectors mirror `fastmcp.utilities.ui` (BASE_STYLES,
   BUTTON_STYLES, INFO_BOX_STYLES, REDIRECT_SECTION_STYLES, DETAILS_STYLES,
   DETAIL_BOX_STYLES and TOOLTIP_STYLES) plus the `.cimd-badge` block that
   `oauth_proxy/ui.py` appends inline. */

/* ---- page and card ---- */
body {
    background: #f4f1ec;
    color: #25211d;
    font-family: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto,
        'Helvetica Neue', Arial, sans-serif;
}
.container, .card {
    background: #ffffff;
    border-color: #dcd4c6;
    box-shadow: 0 4px 16px -4px rgba(37, 33, 29, 0.10),
        0 2px 4px -2px rgba(37, 33, 29, 0.06);
}
.logo {
    /* 3x FastMCP's 64px. The lockup is wordmark-plus-mark, so at 64px the
       word is unreadable and the screen reads as un-branded. */
    width: 192px;
    margin-bottom: 2rem;
}
h1, h2, h3 {
    color: #25211d;
    letter-spacing: -0.01em;
}
a {
    color: #6e3730;
}

/* ---- the intro box. `--info` in the product IS the primary maroon, so this
   is tinted maroon rather than the vendor's sky blue, and the emphasised
   client and server names follow it. Both need naming explicitly: FastMCP
   colours them through `.info-box strong` and `.info-box .server-name-link`,
   which outrank a bare `a` on specificity. ---- */
.info-box {
    background: rgba(110, 55, 48, 0.06);
    border-color: rgba(110, 55, 48, 0.22);
    color: #25211d;
}
.info-box strong,
.info-box .server-name-link {
    color: #6e3730;
}
.info-box.error {
    background: rgba(239, 68, 68, 0.06);
    border-color: rgba(239, 68, 68, 0.30);
    color: #25211d;
}

/* ---- verified-domain badge, deliberately still green. The product spends
   colour on semantic state and nothing else, and "this domain was verified"
   is exactly that, so the tokens become ours (`--success`) while the meaning
   stays put. ---- */
.cimd-badge {
    background: rgba(16, 185, 129, 0.08);
    border-color: rgba(16, 185, 129, 0.35);
    color: #1d5b48;
}
.cimd-check {
    color: #10b981;
}

/* ---- the callback address, which is the one thing on this page the user is
   actually asked to check. `--warm`, the product's amber accent, keeps it
   flagged without the vendor's lemon yellow. ---- */
.redirect-section {
    background: rgba(211, 127, 23, 0.08);
    border-color: rgba(211, 127, 23, 0.32);
}
.redirect-section .label {
    color: #655d54;
}
.redirect-section .value,
.detail-value {
    color: #25211d;
    font-family: 'JetBrains Mono', ui-monospace, 'SF Mono', Monaco, Consolas,
        'Courier New', monospace;
}

/* ---- advanced details ---- */
summary {
    color: #655d54;
}
summary:hover {
    background: #ece6db;
    color: #25211d;
}
.detail-box {
    background: #ece6db;
    border-color: #dcd4c6;
}
.detail-row {
    border-bottom-color: #dcd4c6;
}
.detail-label {
    color: #655d54;
}

/* ---- buttons. `--radius` is 8px, and Deny sits light-on-light here, so it
   needs the border the vendor's solid grey fill made unnecessary. ---- */
button {
    border-radius: 8px;
}
button:hover {
    box-shadow: 0 4px 10px -2px rgba(37, 33, 29, 0.18);
}
button:focus-visible {
    outline: 2px solid #6e3730;
    outline-offset: 2px;
}
.btn-approve, .btn-primary {
    background: #6e3730;
    color: #ffffff;
    border: 1px solid #6e3730;
}
.btn-approve:hover, .btn-primary:hover {
    background: #5a2d27;
    border-color: #5a2d27;
}
.btn-deny, .btn-secondary {
    background: #ece6db;
    color: #25211d;
    border: 1px solid #dcd4c6;
}
.btn-deny:hover, .btn-secondary:hover {
    background: #ddd4c4;
}

/* ---- the pinned help link and its tooltip ---- */
.help-link {
    color: #655d54;
    border-bottom-color: #b8ad9d;
}
.help-link:hover {
    color: #6e3730;
    border-bottom-color: #6e3730;
}
.tooltip {
    background: #25211d;
}
.tooltip::after {
    border-top-color: #25211d;
}
.tooltip-link {
    color: #e5c8a8;
}
"""

#: Layout for a page FastMCP hands us as a bare fragment, with no document and
#: no stylesheet of its own. Only what `_BRAND_CSS` assumes is already there:
#: it paints `body` and `.container` and expects something to have centred them.
_BARE_PAGE_STYLES = """
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
    min-height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1.5rem;
}
.container {
    border: 1px solid #dcd4c6;
    border-radius: 1rem;
    padding: 3rem 2.5rem;
    max-width: 36rem;
    width: 100%;
    text-align: center;
}
h1 {
    font-size: 1.5rem;
    font-weight: 600;
    margin-bottom: 1rem;
}
p {
    font-size: 0.9375rem;
    line-height: 1.5;
    color: #655d54;
}
"""


def _strip_css_comments(css: str) -> str:
    """Drop `/* ... */` from CSS on its way to the browser.

    The comments in `_BRAND_CSS` exist for whoever next reads this file, and
    they name FastMCP and its style constants because that is the only way to
    explain where a selector came from. None of that belongs in bytes we serve:
    it puts the vendor's name in view-source on the consent screen, which is
    exactly what the rest of this module works to keep off that page, and ships
    our own reasoning to anyone who looks.

    Safe as a plain scan because this stylesheet contains no `url()`, no quoted
    string and no `content:` value, so there is nowhere for `/*` to appear
    except as a comment. It is applied to OUR css only, never to FastMCP's.
    """
    without_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    # Collapse the runs of blank lines the removal leaves behind, so the served
    # stylesheet reads as something written rather than something processed.
    return re.sub(r"\n[ \t]*(?:\n[ \t]*)+", "\n\n", without_comments)


#: `_BRAND_CSS` as served. Built once: the source is authored for a reader and
#: this is what a browser gets.
_BRAND_CSS_WIRE = _strip_css_comments(_BRAND_CSS)

#: Present on every page this module has skinned, and on no other.
_SKIN_MARKER = "--vaquill-brand-skin"


def _inject_brand_css(html: str) -> str:
    """Append the brand skin to a FastMCP-rendered page.

    Inserted before `</style>` so it lands INSIDE the existing stylesheet and
    after the base rules, which is what makes it win without `!important` or a
    specificity fight. The page's CSP already allows inline styles
    (`style-src 'unsafe-inline'`), so this adds no new source.

    Returns the html untouched when there is no `</style>` to insert before, so
    an upstream template change degrades to "unstyled but working" rather than
    to a broken page mid-authorization.

    Idempotent, keyed off the `--vaquill-brand-skin` custom property the sheet
    declares. Nothing double-skins a response today, but the middleware is
    attached per app and a second pass would otherwise stack the whole sheet
    again: harmless to look at, and a silently growing page on the one route
    that must stay predictable.
    """
    if _SKIN_MARKER in html:
        return html
    marker = "</style>"
    if marker not in html:
        return html
    return html.replace(marker, _BRAND_CSS_WIRE + marker, 1)


#: What to do on FastMCP's bare error page. Every message it can put there
#: (`Invalid or expired consent token`, `... transaction`, `Invalid redirect
#: URI`, `Invalid action`, `Authorization session mismatch`) means the sign-in
#: this page belongs to is finished, typically a Back-button resubmit or a double
#: click, and the only way forward is a new one from the AI app. The page used to
#: say what failed and nothing about what to do, on the screen a person reaches
#: when they are least able to guess (observed 2026-10-02).
#:
#: STATIC on purpose: nothing from the fragment is echoed into it.
_ERROR_RECOVERY_HTML = (
    "<p>This sign-in link has expired or was already used, for example after "
    "pressing Back and submitting again. Close this tab, return to your AI app "
    "and start the connection again to begin a fresh sign-in.</p>"
)

#: The shape of every bare error FastMCP renders in this flow.
_ERROR_FRAGMENT_MARKER = "<h1>Error</h1>"


def _wrap_bare_fragment(fragment: str) -> str:
    """Put a document and a stylesheet around a fragment that has neither.

    Not every page in this flow goes through FastMCP's `create_page`. The
    consent POST handler answers a replayed or mismatched form with a literal
    `"<h1>Error</h1><p>...</p>"`, which a browser renders as unstyled Times New
    Roman on white: a page that reads as a crash rather than as a refusal, on
    the one screen a user reaches when their sign-in has already gone wrong.

    The fragment is inserted verbatim and its message is never altered. An error
    fragment also gets one STATIC paragraph saying how to recover
    (`_ERROR_RECOVERY_HTML`); any other fragment gets presentation only. It
    carries no CSP of its own because these responses ship none.
    """
    recovery = _ERROR_RECOVERY_HTML if _ERROR_FRAGMENT_MARKER in fragment else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8" />\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        "<title>Vaquill AI</title>\n"
        "<style>"
        + _BARE_PAGE_STYLES
        + _BRAND_CSS_WIRE
        + "</style>\n"
        "</head>\n"
        "<body>\n"
        f'<div class="container">{fragment}{recovery}</div>\n'
        "</body>\n"
        "</html>\n"
    )


#: FastMCP's help tooltip is the one block of copy on this page that is not
#: ours, and it names the vendor twice ("This FastMCP server requires your
#: consent", "Learn more about FastMCP security") over a link to gofastmcp.com,
#: on the screen where a user decides whether to trust US with their account.
#:
#: REPLACED RATHER THAN HIDDEN, and that is the whole judgement here. This
#: tooltip carries the only explanation on the page of why the screen exists at
#: all. A user who hesitates, looks for a reason and finds nothing is likelier
#: to click Allow on something they should have refused than one who reads it,
#: so deleting the block would trade a branding leak for a security regression.
#:
#: The confused-deputy link stays and still points at the MCP specification,
#: which is a standards document rather than anyone's marketing. Only the
#: second link, the vendor's own, becomes ours.
_HELP_LINK_OPEN = '<div class="help-link-container">'

_HELP_LINK_HTML = """<div class="help-link-container">
            <span class="help-link">
                Why am I seeing this?
                <span class="tooltip">
                    Vaquill asks before a new application may act on your
                    account. It is what protects you from <a
                    href="https://modelcontextprotocol.io/specification/2025-06-18/basic/security_best_practices#confused-deputy-problem"
                    target="_blank" rel="noopener noreferrer"
                    class="tooltip-link">confused deputy attacks</a>, where an
                    application you never authorised borrows this connection to
                    act as you.<br><br>
                    <a href="https://www.vaquill.ai/mcp" target="_blank"
                    rel="noopener noreferrer" class="tooltip-link">About the
                    Vaquill MCP server &#8594;</a>
                </span>
            </span>
        </div>"""


def _rebrand_help_link(html: str) -> str:
    """Swap FastMCP's self-naming help tooltip for our own copy.

    This is the one place the skin rewrites CONTENT rather than presentation,
    so it is deliberately the narrowest edit that can do the job: it finds one
    known container, checks the shape it is about to replace is the shape it
    understands, and substitutes a block carrying the same classes so every
    style rule above still applies.

    Returns the html untouched when the container is absent, unterminated, or
    holds nested markup this does not recognise. An upstream template change
    therefore degrades to the vendor's tooltip rather than to a page with a
    hole cut in it. Re-running it is a no-op on its own output.
    """
    start = html.find(_HELP_LINK_OPEN)
    if start == -1:
        return html
    end = html.find("</div>", start)
    if end == -1:
        return html
    if "<div" in html[start + len(_HELP_LINK_OPEN) : end]:
        return html
    return html[:start] + _HELP_LINK_HTML + html[end + len("</div>") :]


#: FastMCP's one logo image (`fastmcp.utilities.ui.create_logo`). Its `src` is
#: `icons[0]`, which is now the square icon (brand_assets.py), or FastMCP's own
#: logo on a page rendered with no server. The skin sizes `.logo` for the wide
#: lockup, so the page gets the lockup whatever src arrived.
_LOGO_IMG = re.compile(r'<img src="[^"]*"( alt="[^"]*" class="logo" />)')


def _use_lockup_logo(html: str) -> str:
    """Point the page's logo at the wide lockup. Untouched if there is none."""
    return _LOGO_IMG.sub(lambda m: f'<img src="{LOCKUP_URL}"{m.group(1)}', html, count=1)


def _skin_html(html: str) -> str:
    """Brand one HTML response, whichever of the two shapes it arrives in.

    A full FastMCP page carries its own stylesheet, so it has the brand CSS
    appended and its one block of vendor copy replaced. A bare fragment gets a
    document built around it. Anything that looks like a document we do not
    recognise, meaning it has an `<html>` but no stylesheet to extend, is left
    exactly as it is: guessing at its structure is how a cosmetic layer turns
    into a broken authorization.
    """
    if "</style>" in html:
        return _inject_brand_css(_rebrand_help_link(_use_lockup_logo(html)))
    if "<html" in html.lower():
        return html
    return _wrap_bare_fragment(html)


class BrandSkinMiddleware(BaseHTTPMiddleware):
    """Restyle FastMCP's own HTML pages on the way out.

    FastMCP renders the consent screen itself and exposes only `icons`,
    `website_url` and a CSP override; colours, sizing and layout are not
    configurable. Rather than fork a pinned dependency for a cosmetic change,
    the HTML is restyled in transit.

    Deliberately narrow, because this sits in front of the MCP endpoint itself:

    * only `text/html` is touched, so JSON-RPC, discovery documents and token
      responses pass through untouched;
    * streaming responses are passed through, since the MCP transport streams
      and buffering it would break the protocol;
    * it never raises. Any failure returns the original response, so the worst
      case is an unstyled page rather than a broken authorization.

    It is presentation-only with ONE deliberate exception, `_rebrand_help_link`,
    which replaces the vendor's help tooltip. That exception is bounded the same
    way: it rewrites one known container, bails on any shape it does not
    recognise, and keeps the security explanation the tooltip exists to give.
    Nothing here alters what a page states about the authorization itself.
    """

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if "text/html" not in (response.headers.get("content-type") or ""):
            return response
        try:
            body = b"".join([chunk async for chunk in response.body_iterator])
        except Exception:
            return response
        try:
            skinned = _skin_html(body.decode()).encode()
        except Exception:
            skinned = body

        # Rebuilt from `raw_headers`, NEVER from `dict(response.headers)`.
        # Headers are a multi-map and a dict keeps one value per name, so a
        # response that sets more than one cookie loses every cookie but the
        # first. That is not hypothetical here: the consent page sets the new
        # consent-state cookie and then expires the surplus older ones, so the
        # dict form silently discarded the eviction and let the browser's
        # consent cookies grow past `_MAX_CSRF_TOKENS`. Upstream reordering
        # those two writes turns the same bug into a DROPPED live cookie, which
        # fails the double-submit check as a 403 mid-authorization.
        #
        # `content-type` is carried over rather than re-declared, so the
        # original charset survives, and `content-length` is recomputed because
        # the body just changed size.
        skinned_response = Response(
            content=skinned, status_code=response.status_code
        )
        skinned_response.raw_headers = [
            (key, value)
            for key, value in response.raw_headers
            if key.lower() != b"content-length"
        ] + [(b"content-length", str(len(skinned)).encode())]
        skinned_response.background = response.background
        return skinned_response


#: `grant_type` values worth printing. The field is client-chosen text, so anything
#: else is logged as `other` rather than echoed into a log line.
_GRANT_TYPES = frozenset({"authorization_code", "refresh_token", "client_credentials"})


def _credential_kind(authorization: str | None) -> str:
    """What SHAPE of credential an Authorization header held, never the credential.

    `none` is the case the 2026-11 re-authorization investigation could not tell
    apart from the others: a client that went 401 -> discovery -> authorize
    without ever calling `/token` may have held nothing at all, or an expired
    token it then gave up on. The two need opposite fixes.
    """
    if not authorization:
        return "none"
    scheme, _, credential = authorization.partition(" ")
    credential = credential.strip()
    if scheme.lower() != "bearer" or not credential:
        return "other"
    if credential.startswith("vq_key_"):
        return "vq_key"
    return "jwt" if credential.count(".") == 2 else "other"


class AuthDiagnosticsMiddleware:
    """Log who a `/token` call was and what a `/mcp` 401 held. Never a value.

    Two unexplained 401s (2026-11-08 14:32:32 and 19:59:55) could not be tied to
    a client or a cause, because a `/token` 401 does not name the client, the
    grant, or the credential. This logs, per request:

    * `POST .../token`: the `grant_type` (from a fixed set) and the form's
      `client_id` when it sends one, with the response status. 4xx is a WARNING;
      anything else INFO. The form's `refresh_token`, `code`, `client_secret`
      and `code_verifier` are never read out of the buffer.
    * a `401` from `.../mcp`: whether an `Authorization` header was present and
      what shape it had (`none`, `vq_key`, `jwt`, `other`). Never the header.

    Pure ASGI and tee-only: it copies the first 8 KiB of a `/token` body as it
    flows past and replays nothing, so the application sees exactly what it
    would without this. It never raises; a failure to log is not a failure to
    serve. `/s/{api_key}` paths are not logged at all: the key is in the path.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = (scope.get("path") or "").rstrip("/")
        is_token = scope.get("method") == "POST" and path.endswith("/token")
        is_mcp = path == "/mcp" or path.endswith("/mcp")
        if not (is_token or is_mcp):
            return await self.app(scope, receive, send)

        status: list[int] = []
        body = bytearray()

        async def tee_receive():
            message = await receive()
            if is_token and message.get("type") == "http.request" and len(body) < 8192:
                body.extend(message.get("body", b"")[: 8192 - len(body)])
            return message

        async def tee_send(message):
            if message.get("type") == "http.response.start":
                status.append(message["status"])
            await send(message)

        # Who is exchanging a code, for `exchange_authorization_code`, which is
        # given no request. Set before the app runs, so child tasks inherit it.
        evidence_token = TOKEN_REQUEST.set(request_evidence(scope)) if is_token else None
        try:
            return await self.app(scope, tee_receive, tee_send)
        finally:
            if evidence_token is not None:
                TOKEN_REQUEST.reset(evidence_token)
            try:
                code = status[0] if status else None
                if is_token:
                    self._log_token(body, code)
                elif code == 401:
                    headers = dict(scope.get("headers") or [])
                    authorization = headers.get(b"authorization", b"").decode("latin-1")
                    logger.warning(
                        "mcp_unauthorized authorization_present=%s credential_kind=%s",
                        bool(authorization),
                        _credential_kind(authorization),
                    )
            except Exception:
                pass

    @staticmethod
    def _log_token(body: bytearray, code: int | None) -> None:
        from urllib.parse import parse_qs

        try:
            form = parse_qs(bytes(body).decode("utf-8", "replace"), keep_blank_values=True)
        except Exception:
            form = {}
        grant = (form.get("grant_type") or ["absent"])[0]
        if grant not in _GRANT_TYPES and grant != "absent":
            grant = "other"
        client_id = (form.get("client_id") or [None])[0]
        level = logging.WARNING if code is None or code >= 400 else logging.INFO
        logger.log(
            level,
            "oauth_token_request grant_type=%s client_id=%.120r status=%s",
            grant,
            client_id,
            code,
        )
