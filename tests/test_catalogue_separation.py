"""US, India and Indian regulatory stay apart (audit 2026-12-08, findings 10 and 11).

The model-facing goldens are regenerated with an env flag, so a regenerated
golden would accept an India word on the US server without a second look.
These guards fail on the leak itself, whatever the golden says.
"""

from __future__ import annotations

import json
import pathlib
import re

import httpx
import httpx2

from vaquill_mcp import regulatory

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

#: Words that never belong on the US server (US copy never names India or a supplier).
_NOT_ON_US = (
    "India",
    "Indian",
    "Bharatiya",
    "BNS",
    "IPC",
    "SEBI",
    "RBI",
    "CourtListener",
    "acts_india",
    "rupee",
    "₹",
    "/api/v1/in/",
)


def _leaks(text: str, words: tuple[str, ...]) -> list[str]:
    return [
        w
        for w in words
        if (w in text if not w[0].isalnum() else re.search(rf"\b{re.escape(w)}\b", text))
    ]


def test_no_india_or_supplier_word_reaches_the_us_server() -> None:
    us = json.dumps(json.loads((_FIXTURES / "model_facing_text.json").read_text())["US"])
    assert _leaks(us, _NOT_ON_US) == []


def test_the_us_test_inputs_name_no_india_word_either() -> None:
    """The ChatGPT listing for the US server is built from these files."""
    root = _FIXTURES.parent.parent
    for path in [root / "chatgpt-app-submission.json", *(root / "chatgpt-plugin" / "plugin").rglob("*")]:
        if path.is_file() and path.suffix in {".json", ".md"}:
            assert _leaks(path.read_text(), _NOT_ON_US) == [], path


def test_the_regulatory_routes_are_its_own_prefix_and_the_balance() -> None:
    assert set(regulatory.TOOL_ROUTES) == set(regulatory.TOOL_NAMES)
    for tool, route in regulatory.TOOL_ROUTES.items():
        assert route.startswith("/api/v1/in/reg/") or route == "/api/v1/in/credits/balance", tool


async def test_every_regulatory_tool_calls_only_its_own_routes(respx_mock) -> None:
    """Calls each tool with its required arguments and records every upstream path."""
    base = "https://api.vaquill.ai"
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"items": [], "hasMore": False})

    respx_mock.route(host="api.vaquill.ai").mock(side_effect=record)
    server = regulatory.create_regulatory_server(httpx2.AsyncClient(base_url=base))
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == set(regulatory.TOOL_NAMES)
    for name, tool in tools.items():
        required = tool.parameters.get("required", [])
        props = tool.parameters.get("properties", {})
        args = {k: 1 if "integer" in json.dumps(props.get(k, {})) else "x" for k in required}
        try:
            await server.call_tool(name, args)
        except Exception:  # noqa: BLE001 - a refused dummy argument is fine here
            pass
    assert len(set(seen)) == len(regulatory.TOOL_ROUTES), sorted(set(seen))
    stray = [
        p
        for p in seen
        if not (p.startswith("/api/v1/in/reg/") or p == "/api/v1/in/credits/balance")
    ]
    assert stray == []
