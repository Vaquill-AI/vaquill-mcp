"""observability.py: the per-call log line, what reaches Sentry, and what never does."""

from __future__ import annotations

import json
import logging
import sys
import types

import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from vaquill_mcp import __version__, observability
from vaquill_mcp.observability import (
    ToolCallLog,
    init_sentry,
    scrub_event,
    upstream_status,
)

_KEY = "vq_key_" + "A1b2C3d4E5f6G7h8"
_SECRET = "confidential merger of Acme"  # stands for a customer's research text
_QS = _SECRET.replace(" ", "+")  # as it appears inside a URL


# ---------------------------------------------------------------------------
# The tool-call log line
# ---------------------------------------------------------------------------


def _server(captured: list) -> FastMCP:
    mcp = FastMCP("Test")

    @mcp.tool
    def fine(query: str) -> str:
        return f"answer about {query}"

    @mcp.tool
    def bad_request(query: str) -> str:
        raise ToolError(f"HTTP error 422: matched too much text for '{query}'")

    @mcp.tool
    def upstream_down(query: str) -> str:
        raise ToolError(f"503: busy while searching {query}")

    @mcp.tool
    def crashes(query: str) -> str:
        raise RuntimeError(f"bug while handling {query}")

    mcp.add_middleware(ToolCallLog("Test"))
    return mcp


def _lines(caplog: pytest.LogCaptureFixture) -> list[dict]:
    return [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == "vaquill_mcp.tool_calls"
    ]


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list:
    calls: list = []
    monkeypatch.setattr(
        observability,
        "_capture",
        lambda exc, tool, status: calls.append((tool, status)),
    )
    return calls


async def test_one_line_per_call_with_outcome_and_status(caplog, captured) -> None:
    server = _server(captured)
    caplog.set_level(logging.INFO, logger="vaquill_mcp.tool_calls")
    await server.call_tool("fine", {"query": _SECRET})
    for name in ("bad_request", "upstream_down", "crashes"):
        with pytest.raises(Exception):
            await server.call_tool(name, {"query": _SECRET})
    lines = _lines(caplog)
    assert [(x["tool"], x["outcome"], x["upstream_status"]) for x in lines] == [
        ("fine", "ok", None),
        ("bad_request", "tool_error", 422),
        ("upstream_down", "tool_error", 503),
        ("crashes", "exception", None),
    ]
    for line in lines:
        assert line["server_version"] == __version__
        assert line["server"] == "Test"
        assert isinstance(line["duration_ms"], float)
        assert set(line) == {
            "event", "tool", "duration_ms", "outcome", "upstream_status", "client",
            "server", "server_version",
        }  # fmt: skip


async def test_the_log_never_carries_arguments_or_results(caplog, captured) -> None:
    server = _server(captured)
    caplog.set_level(logging.DEBUG, logger="vaquill_mcp")
    await server.call_tool("fine", {"query": _SECRET})
    with pytest.raises(Exception):
        await server.call_tool("bad_request", {"query": _SECRET})
    text = " ".join(
        r.getMessage() for r in caplog.records if r.name.startswith("vaquill_mcp")
    )
    assert "Acme" not in text and "answer about" not in text


async def test_only_exceptions_and_upstream_5xx_go_to_sentry(caplog, captured) -> None:
    server = _server(captured)
    await server.call_tool("fine", {"query": "x"})
    for name in ("bad_request", "upstream_down", "crashes"):
        with pytest.raises(Exception):
            await server.call_tool(name, {"query": "x"})
    assert captured == [("upstream_down", 503), ("crashes", None)]


def test_upstream_status_reads_both_error_shapes() -> None:
    assert upstream_status(ToolError("HTTP error 429: Too Many Requests")) == 429
    assert (
        upstream_status(ToolError("404: no Unified Agenda edition carries this RIN"))
        == 404
    )
    assert upstream_status(ToolError("Not a caseId: ['x']")) is None


# ---------------------------------------------------------------------------
# before_send
# ---------------------------------------------------------------------------


def _dirty_event() -> dict:
    return {
        "message": f"failed for https://api.vaquill.ai/api/v1/us/statutes/resolve?cite={_QS}",
        "request": {
            "method": "POST",
            "url": f"https://mcp.vaquill.ai/s/{_KEY}",
            "headers": {"Authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.payload.sig"},
            "cookies": {"session": "abc"},
            "query_string": f"q={_SECRET}",
            "data": {"query": _SECRET},
        },
        "extra": {"arguments": {"query": _SECRET}},
        "exception": {
            "values": [
                {
                    "type": "ToolError",
                    "value": f"HTTP error 422: matched too much text for {_SECRET}",
                    "stacktrace": {
                        "frames": [{"function": "f", "vars": {"query": _SECRET}}]
                    },
                }
            ]
        },
        "breadcrumbs": {
            "values": [
                {"message": "Authorization: Bearer abcdefghijklmnop0123"},
                {"category": "httpx", "data": {"url": f"https://x.test/a?q={_QS}"}},
                {"message": f"HTTP Request: GET https://x.test/b?cite={_QS}"},
            ]
        },
        "spans": [
            {"data": {"mcp.request.argument.query": _SECRET, "mcp.tool.name": "search"}}
        ],
        "contexts": {"runtime": {"name": "CPython"}},
    }


def test_before_send_leaves_no_key_token_or_research_text() -> None:
    out = scrub_event(_dirty_event())
    assert out is not None
    text = json.dumps(out)
    for leak in ("Acme", _KEY, "eyJhbGci", "abcdefghijklmnop0123", "session"):
        assert leak not in text, leak
    assert out["request"] == {
        "method": "POST",
        "url": "https://mcp.vaquill.ai/s/vq_key_[redacted]",
    }
    assert out["exception"]["values"][0]["type"] == "ToolError"  # what broke stays
    assert out["contexts"]["runtime"]["name"] == "CPython"


def test_before_send_drops_an_event_it_cannot_scrub(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(text: str) -> str:
        raise RuntimeError

    monkeypatch.setattr(observability, "scrub_text", boom)
    assert scrub_event(_dirty_event()) is None


# ---------------------------------------------------------------------------
# init_sentry
# ---------------------------------------------------------------------------


def test_no_dsn_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert init_sentry("stdio") is False


def test_a_dsn_without_the_sdk_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.example/1")
    monkeypatch.setitem(sys.modules, "sentry_sdk", None)
    assert init_sentry("stdio") is False


def _fake_sdk(monkeypatch: pytest.MonkeyPatch) -> dict:
    seen: dict = {}
    sdk = types.ModuleType("sentry_sdk")
    sdk.init = lambda **kw: seen.update(kw)  # type: ignore[attr-defined]
    sdk.set_tag = lambda k, v: seen.setdefault("tags", {}).update({k: v})  # type: ignore[attr-defined]
    integrations = types.ModuleType("sentry_sdk.integrations")
    logging_mod = types.ModuleType("sentry_sdk.integrations.logging")
    logging_mod.LoggingIntegration = lambda **kw: ("logging", kw)  # type: ignore[attr-defined]
    for name, mod in {
        "sentry_sdk": sdk,
        "sentry_sdk.integrations": integrations,
        "sentry_sdk.integrations.logging": logging_mod,
        "sentry_sdk.integrations.mcp": None,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(observability, "_sentry_on", False)
    return seen


def test_init_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _fake_sdk(monkeypatch)
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.example/1")
    monkeypatch.delenv("SENTRY_TRACES_SAMPLE_RATE", raising=False)
    assert init_sentry("remote") is True
    # Unset on purpose: off by default in every 2.x, and sentry-sdk 2.77 warns when it is
    # passed at all, which CI's -W error::DeprecationWarning turns into a failure.
    assert "send_default_pii" not in seen
    assert seen["traces_sample_rate"] == 0.1
    assert seen["release"] == f"vaquill-mcp@{__version__}"
    assert seen["before_send"] is scrub_event
    assert seen["include_local_variables"] is False
    assert seen["max_request_body_size"] == "never"
    # Log records stay breadcrumbs: FastMCP logs every 4xx tool error as an exception.
    assert seen["integrations"] == [
        ("logging", {"level": logging.INFO, "event_level": None})
    ]
    assert seen["tags"] == {"component": "remote"}


@pytest.mark.parametrize(
    ("raw", "rate"), [("0.5", 0.5), ("abc", 0.1), ("7", 1.0), ("", 0.1)]
)
def test_traces_rate_from_env(
    monkeypatch: pytest.MonkeyPatch, raw: str, rate: float
) -> None:
    seen = _fake_sdk(monkeypatch)
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.example/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", raw)
    init_sentry("stdio")
    assert seen["traces_sample_rate"] == rate


async def test_with_the_real_sdk_a_crash_arrives_scrubbed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end through sentry-sdk itself (skipped where it is not installed)."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from sentry_sdk.transport import Transport

    envelopes: list = []

    class Keep(Transport):
        def capture_envelope(self, envelope):  # noqa: ANN001
            envelopes.append(envelope)

    real_init = sentry_sdk.init
    monkeypatch.setattr(
        sentry_sdk, "init", lambda **kw: real_init(transport=Keep(), **kw)
    )
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.example/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0")
    try:
        assert init_sentry("stdio") is True
        server = _server([])
        with pytest.raises(Exception):
            await server.call_tool("crashes", {"query": _SECRET + " " + _KEY})
        sentry_sdk.flush()
    finally:
        monkeypatch.setattr(observability, "_sentry_on", False)
        sentry_sdk.init()  # an empty DSN switches the client off again
    events = [i.payload.json for e in envelopes for i in e.items if i.type == "event"]
    assert len(events) == 1
    text = json.dumps(events[0])
    assert "Acme" not in text and _KEY not in text
    assert events[0]["exception"]["values"][-1]["type"] == "RuntimeError"
    assert events[0]["tags"]["tool"] == "crashes"
