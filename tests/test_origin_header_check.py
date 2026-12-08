"""The MCP endpoint's Origin check (audit 2026-12-08, finding 2).

The listed connectors (Claude, ChatGPT, Gemini, Harvey) call from their back
ends without an Origin, so the default must never refuse them: report mode
logs a foreign origin and lets it through; only `enforce` answers 403.
"""

from __future__ import annotations

import logging

import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from vaquill_mcp.origin_header_check import (
    EXTRA_ENV,
    MODE_ENV,
    OriginHeaderCheck,
    origin_allowed,
)


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "http://localhost:6274",
        "http://127.0.0.1:3000",
        "http://[::1]:8080",
        "https://mcp.vaquill.ai",
        "https://claude.ai",
        "https://chatgpt.com",
        "https://vertexaisearch.cloud.google.com",
        "https://app.harvey.ai",
    ],
)
def test_allowed_origins(origin) -> None:
    assert origin_allowed(origin)


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "http://claude.ai",  # plain http is not the Claude web app
        "https://claude.ai.evil.example",
        "https://notvaquill.ai",
        "file://",
    ],
)
def test_refused_origins(origin) -> None:
    assert not origin_allowed(origin)


def test_extra_origins_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv(EXTRA_ENV, "https://tools.partner.example, https://x.example:8443/")
    assert origin_allowed("https://tools.partner.example")
    assert origin_allowed("https://x.example:8443")
    assert not origin_allowed("https://other.partner.example")


def _client(suffix: str | None) -> TestClient:
    async def ok(_request):
        return PlainTextResponse("ok")

    app = Starlette(
        routes=[Route("/mcp", ok, methods=["GET", "POST"]), Route("/token", ok, methods=["POST"])],
        middleware=[Middleware(OriginHeaderCheck, endpoint_suffix=suffix)],
    )
    return TestClient(app)


def test_report_mode_is_the_default_and_lets_a_foreign_origin_through(
    monkeypatch, caplog
) -> None:
    monkeypatch.delenv(MODE_ENV, raising=False)
    with caplog.at_level(logging.WARNING):
        response = _client("/mcp").post("/mcp", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "origin_check_foreign" in caplog.text


def test_an_unknown_mode_is_report_not_off(monkeypatch, caplog) -> None:
    monkeypatch.setenv(MODE_ENV, "enforcing")
    with caplog.at_level(logging.WARNING):
        response = _client("/mcp").post("/mcp", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "origin_check_foreign" in caplog.text


def test_enforce_refuses_a_foreign_origin_with_a_json_rpc_error(monkeypatch) -> None:
    monkeypatch.setenv(MODE_ENV, "enforce")
    response = _client("/mcp").post("/mcp", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == -32600


def test_enforce_still_serves_a_call_without_origin(monkeypatch) -> None:
    monkeypatch.setenv(MODE_ENV, "enforce")
    assert _client("/mcp").post("/mcp").status_code == 200


def test_the_oauth_routes_are_not_checked(monkeypatch) -> None:
    """A browser posting the consent form or a token request sends an Origin."""
    monkeypatch.setenv(MODE_ENV, "enforce")
    response = _client("/mcp").post("/token", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200


def test_off_skips_the_check(monkeypatch) -> None:
    monkeypatch.setenv(MODE_ENV, "off")
    response = _client(None).post("/mcp", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
