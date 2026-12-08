"""`subscriptions/listen` stays off on every server (audit 2026-12-08, finding 12)."""

from __future__ import annotations

import fastmcp
import pytest

from vaquill_mcp import protocol_settings


def test_listen_is_off_after_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    if "enable_subscriptions_listen" not in type(fastmcp.settings).model_fields:
        pytest.skip("this fastmcp predates subscriptions/listen")
    monkeypatch.delenv("FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN", raising=False)
    monkeypatch.setattr(fastmcp.settings, "enable_subscriptions_listen", True)
    protocol_settings.apply()
    assert fastmcp.settings.enable_subscriptions_listen is False


def test_an_explicit_operator_value_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    if "enable_subscriptions_listen" not in type(fastmcp.settings).model_fields:
        pytest.skip("this fastmcp predates subscriptions/listen")
    monkeypatch.setenv("FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN", "true")
    monkeypatch.setattr(fastmcp.settings, "enable_subscriptions_listen", True)
    protocol_settings.apply()
    assert fastmcp.settings.enable_subscriptions_listen is True


async def test_a_built_server_does_not_serve_listen(monkeypatch, respx_mock) -> None:
    """Built the way production builds it: no listen handler on the low-level server."""
    if "enable_subscriptions_listen" not in type(fastmcp.settings).model_fields:
        pytest.skip("this fastmcp predates subscriptions/listen")
    monkeypatch.delenv("FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN", raising=False)
    from tests.test_us_tools import _mount

    server = _mount(monkeypatch, respx_mock)
    assert server._mcp_server.subscriptions is None
