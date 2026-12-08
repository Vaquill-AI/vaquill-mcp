"""Domain-verification route shared by every MCP host.

A directory that publishes MCP servers (the ChatGPT app directory) proves
control of the host before it will list a server, by fetching an exact token
from a fixed path on that host name. The path is set by the verifier and cannot
be renamed.

Every deployed host needs it, not only the US one: each listing verifies its
own host name (mcp, in-mcp, reg-mcp), and until 2026-12-08 only `remote_main`
declared the route, so the India and regulatory hosts answered 404 and could not
be submitted.

The token is served from an environment variable rather than a committed file
because it is issued per submission and rotates: a redeploy must be able to
answer a NEW challenge without a code change. Each host sets its own value.
"""

from __future__ import annotations

import os

from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

CHALLENGE_PATH = "/.well-known/openai-apps-challenge"
CHALLENGE_ENV = "OPENAI_APPS_CHALLENGE_TOKEN"


async def openai_apps_challenge(_request: Request) -> PlainTextResponse:
    """The configured token as text/plain, or 404 while none is set.

    404 while unset is the honest answer, and identical to the state before
    the route existed. text/plain because the value is a bare token, not JSON.
    """
    token = os.environ.get(CHALLENGE_ENV, "").strip()
    if not token:
        return PlainTextResponse("Not Found", status_code=404)
    return PlainTextResponse(token)


def challenge_routes() -> list[Route]:
    """The challenge route, to be declared BEFORE any root mount.

    A Mount("/") matches every path and Starlette never falls through to a
    later route, so a challenge route declared after it is unreachable.
    """
    return [Route(CHALLENGE_PATH, openai_apps_challenge)]
