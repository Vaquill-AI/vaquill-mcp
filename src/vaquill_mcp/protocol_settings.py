"""FastMCP settings every server here is built with.

`subscriptions/listen` (fastmcp 4.2.5 and later serve it by default): OFF.
Every catalogue here is fixed for the life of the process (tools, prompts and
resources are built once at start-up), so there is never a change to announce.
Serving it would advertise `listChanged` and `resources.subscribe` and invite each
client to hold an idle stream open on the hosted servers, for nothing. Off is also
exactly how 4.2.4 behaved, which is what the Claude, ChatGPT, Gemini and Harvey
listings were tested against (audit 2026-12-08, finding 12).

An operator who sets `FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN` explicitly keeps their
value. Called before each `FastMCP(...)`, because fastmcp reads the setting when a
server is created.
"""

from __future__ import annotations

import os

_LISTEN_ENV = "FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN"


def apply() -> None:
    import fastmcp

    settings = fastmcp.settings
    if "enable_subscriptions_listen" not in type(settings).model_fields:
        return  # a fastmcp before 4.2.5: nothing to turn off
    if os.environ.get(_LISTEN_ENV) is not None:
        return
    settings.enable_subscriptions_listen = False
