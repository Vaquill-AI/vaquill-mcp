"""A refused credential (backend 401) answered in one sentence that says what to do.

Before this, a bad key came back as `HTTP error 401: Unauthorized - {problem JSON}`
from a generated tool on the India host and as a bare `401: ...` from a
hand-written US tool (audit 2026-12-08, finding 6). Neither told the user that
the key, not the question, was the problem.

It stays a TOOL error carrying text, never a transport 401: a transport 401 makes
Claude start a sign-in and ChatGPT read `www-authenticate`, which loops for a key
the user has to replace by hand (the regulatory server's docstring has the same
rule). The regulatory server keeps its own 401 text; this is for the US and
India servers.
"""

from __future__ import annotations

import re
from typing import Any

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

_STATUS_401 = re.compile(r"^(?:HTTP error )?401\b")

REMOTE_TEXT = (
    "Vaquill did not accept this connection's credentials (401), so nothing was looked "
    "up or charged. Do not retry. If the connector uses an API key, the key is wrong, "
    "revoked or expired: create one at https://vaquill.ai/developer and update the "
    "connector. If it signed in with a Vaquill account, disconnect it and connect again."
)
STDIO_TEXT = (
    "Vaquill did not accept the API key (401), so nothing was looked up or charged. "
    "Do not retry. Check VAQUILL_API_KEY in this MCP server's configuration; create a "
    "key at https://vaquill.ai/developer."
)


def _status(exc: BaseException) -> int | None:
    """The HTTP status behind `exc`, from a response on the chain or the message."""
    seen: set[int] = set()
    node: BaseException | None = exc
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        response = getattr(node, "response", None)
        code = getattr(response, "status_code", None)
        if isinstance(code, int):
            return code
        if _STATUS_401.match(str(node)):
            return 401
        node = node.__cause__ or node.__context__
    return None


class CredentialErrors(Middleware):
    def __init__(self, text: str = REMOTE_TEXT) -> None:
        self.text = text

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, Any],
    ) -> Any:
        try:
            return await call_next(context)
        except Exception as exc:
            if type(exc).__name__ != "MissingApiKey" and _status(exc) == 401:
                raise ToolError(self.text) from None
            raise
