"""Check the `Origin` header on the MCP endpoint (spec: servers MUST validate it).

The Streamable HTTP transport asks servers to validate `Origin` so a web page
cannot drive an MCP server from a visitor's browser (DNS rebinding). Every
hosted call here also needs a key or an OAuth token, so the exposure is small,
and a wrong refusal would break a listed connector. So the check starts in
REPORT mode: a foreign origin is logged and the request goes on. Switch to
`enforce` only after the logs show which origins the listed clients send.

Allowed without a word:

* no `Origin` at all: server-side clients (Claude, ChatGPT, Gemini, Harvey
  back ends, SDKs, curl) do not send one;
* loopback (`localhost`, `127.0.0.1`, `[::1]`), for the MCP Inspector;
* our own hosts (`vaquill.ai` and its subdomains);
* the web apps of the listed clients (`KNOWN_CLIENT_ORIGINS`);
* anything in `MCP_ALLOWED_ORIGINS` (comma-separated `scheme://host[:port]`).

`MCP_ORIGIN_CHECK` picks the mode: `report` (default), `enforce` (403) or `off`.
An unknown value is treated as `report`, never as `off`.

Applies to the MCP endpoint only (`/mcp`, `/s/{key}`), never to the OAuth pages:
a browser posting the consent form or a token request sends an Origin by design.

Pure ASGI. Fails OPEN in report mode: an error here is never a failed MCP call.
"""

from __future__ import annotations

import json
import logging
import os
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

MODE_ENV = "MCP_ORIGIN_CHECK"
EXTRA_ENV = "MCP_ALLOWED_ORIGINS"

#: Hosts whose own subdomains are allowed too.
_OWN_DOMAINS = ("vaquill.ai",)

#: Web apps of the clients we are listed in. A host here allows its subdomains.
KNOWN_CLIENT_ORIGINS = (
    "claude.ai",
    "anthropic.com",
    "chatgpt.com",
    "openai.com",
    "gemini.google.com",
    "vertexaisearch.cloud.google.com",
    "harvey.ai",
)

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def mode() -> str:
    value = os.environ.get(MODE_ENV, "report").strip().lower()
    return value if value in {"report", "enforce", "off"} else "report"


def _extra_origins() -> set[str]:
    raw = os.environ.get(EXTRA_ENV, "")
    return {o.strip().rstrip("/").lower() for o in raw.split(",") if o.strip()}


def _under(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def origin_allowed(origin: str | None) -> bool:
    """True when `origin` may call the MCP endpoint."""
    if origin is None:
        return True
    value = origin.strip().rstrip("/").lower()
    if value in _extra_origins():
        return True
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not host:
        return False  # includes the literal "null" a sandboxed page sends
    if host in _LOOPBACK:
        return True
    if parts.scheme != "https":
        return False
    return any(_under(host, d) for d in (*_OWN_DOMAINS, *KNOWN_CLIENT_ORIGINS))


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


class OriginHeaderCheck:
    """ASGI middleware. `endpoint_suffix=None` checks every request of the app
    (the `/s/{key}` app is all MCP endpoint); `"/mcp"` checks only that path."""

    def __init__(self, app, endpoint_suffix: str | None = None) -> None:
        self.app = app
        self.endpoint_suffix = endpoint_suffix

    def _applies(self, scope) -> bool:
        if self.endpoint_suffix is None:
            return True
        return scope.get("path", "").rstrip("/").endswith(self.endpoint_suffix)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        current = mode()
        if current == "off" or not self._applies(scope):
            return await self.app(scope, receive, send)
        try:
            origin = _header(scope, b"origin")
            allowed = origin_allowed(origin)
        except Exception:  # noqa: BLE001 - fail open, see module docstring
            logger.exception("origin_check_error")
            return await self.app(scope, receive, send)
        if allowed:
            return await self.app(scope, receive, send)

        shown = (origin or "")[:200]
        logger.warning(
            "origin_check_foreign mode=%s origin=%r method=%s",
            current,
            shown,
            scope.get("method"),
        )
        if current != "enforce":
            return await self.app(scope, receive, send)

        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {
                    "code": -32600,
                    "message": f"Origin {shown!r} may not call this MCP server.",
                },
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
