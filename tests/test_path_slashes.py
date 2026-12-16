"""Ids with a "/" must reach the API (fastmcp 4.2.10 refuses them by default).

fastmcp 4.2.10 added a guard that raises "Path parameter ... cannot contain slashes" before any
request is sent, unless the OpenAPI provider is built with `allow_path_slashes=True`. Our ids
carry slashes (session laws, legislative-history documents, the bill ids users paste), so every
generated tool with such an id broke on a fresh install. Reported 2026-12-17 against 0.7.2.
"""

from __future__ import annotations

import ast
import inspect
import pathlib
from urllib.parse import unquote

import httpx
import pytest
from fastmcp.server.providers.openapi import OpenAPIProvider

from tests.test_resources_and_prompts import _BASE, _server
from vaquill_mcp.server import provider_path_options

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "vaquill_mcp"

_SESSION_LAW_ID = "us1:ca/2023/ch-12"


async def test_a_session_law_id_with_slashes_reaches_the_api(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    server = _server("US", monkeypatch, respx_mock)
    route = respx_mock.get(url__regex=rf"{_BASE}/api/v1/us/session-laws/.+/body").mock(
        return_value=httpx.Response(200, json={"sessionLawId": _SESSION_LAW_ID, "text": "An act"})
    )
    await server.call_tool("get_session_law_body", {"session_law_id": _SESSION_LAW_ID})
    assert route.called
    # Percent-encoded as one segment, exactly what fastmcp 4.2.7 sent; the backend decodes it.
    raw_path = route.calls.last.request.url.raw_path.decode()
    assert unquote(raw_path) == f"/api/v1/us/session-laws/{_SESSION_LAW_ID}/body"


def test_the_option_follows_the_installed_fastmcp() -> None:
    accepts = "allow_path_slashes" in inspect.signature(OpenAPIProvider).parameters
    assert provider_path_options() == ({"allow_path_slashes": True} if accepts else {})


def test_every_openapi_provider_passes_the_path_options() -> None:
    """The hosted servers build their own provider, so the flag must be on every build site."""
    sites: list[str] = []
    for path in sorted(_SRC.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "OpenAPIProvider"
            ):
                sites.append(path.name)
                spread = [
                    kw.value
                    for kw in node.keywords
                    if kw.arg is None
                    and isinstance(kw.value, ast.Call)
                    and isinstance(kw.value.func, ast.Name)
                    and kw.value.func.id == "provider_path_options"
                ]
                assert spread, f"{path.name}:{node.lineno} builds OpenAPIProvider without it"
    assert sorted(sites) == ["remote.py", "server.py"]
