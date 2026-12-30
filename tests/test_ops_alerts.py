"""Slack alerts for MCP failures the backend never logs (ops_alerts.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx2
import pytest
from fastmcp.exceptions import NotFoundError, ToolError, ValidationError

from vaquill_mcp import ops_alerts, remote
from vaquill_mcp.remote import MissingApiKey, _RetryTransport
from tests.test_remote_dual_mount import _live_api  # noqa: F401  (fixture)

_HOOK = "https://hooks.example/mcp"


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sending switched on, the network replaced by a list, throttle state fresh."""
    sent: list[str] = []

    async def _post(webhook: str, text: str) -> None:
        assert webhook == _HOOK
        sent.append(text)

    monkeypatch.setenv(ops_alerts.WEBHOOK_ENV, _HOOK)
    monkeypatch.setattr(ops_alerts, "_webhook", lambda: _HOOK)
    monkeypatch.setattr(ops_alerts, "_post", _post)
    monkeypatch.setattr(ops_alerts, "_last_sent", {})
    monkeypatch.setattr(ops_alerts, "_held", {})
    monkeypatch.setattr(ops_alerts, "_summaries", {})
    return sent


async def _drain() -> None:
    # Await the queued posts directly: some tests replace asyncio.sleep.
    await asyncio.gather(*list(ops_alerts._pending))


async def test_nothing_is_sent_without_a_webhook(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ops_alerts.WEBHOOK_ENV, raising=False)
    assert ops_alerts.report("k", "x", "hello") is False


def test_a_test_run_never_posts_even_with_the_webhook_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A developer shell can carry the production webhook.
    monkeypatch.setenv(ops_alerts.WEBHOOK_ENV, _HOOK)
    assert ops_alerts._webhook() == ""


async def test_one_line_per_window_then_the_held_count(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(ops_alerts.time, "monotonic", lambda: clock[0])
    assert ops_alerts.report("k", "x", "first") is True
    assert ops_alerts.report("k", "x", "second") is False
    assert ops_alerts.report("k", "x", "third") is False
    assert ops_alerts.report("k", "other", "a different key") is True
    clock[0] += ops_alerts.WINDOW_S + 1
    assert ops_alerts.report("k", "x", "after") is True
    await _drain()
    assert posted[0] == "[MCP] first"
    assert posted[2].startswith("[MCP] after")
    assert "(2 more like this were held back since the last line)" in posted[2]


async def test_an_edge_5xx_is_reported_and_an_app_5xx_is_not(posted: list[str]) -> None:
    request = httpx2.Request("POST", "https://api.vaquill.ai/api/v1/us/statutes/search?q=secret")
    ops_alerts.report_edge_status(request, httpx2.Response(503))
    ops_alerts.report_edge_status(
        request, httpx2.Response(502, headers={"X-Request-ID": "abc"})
    )
    ops_alerts.report_edge_status(request, httpx2.Response(404))
    await _drain()
    assert len(posted) == 1
    assert "HTTP 503 from the edge" in posted[0]
    assert "/api/v1/us/statutes/search" in posted[0]
    # The query string can carry what the user typed: never in a line.
    assert "secret" not in posted[0]


async def test_a_504_without_a_request_id_is_an_edge_timeout(posted: list[str]) -> None:
    # 2026-12-03 18:51Z: the app's case-law timeout 504 reached the MCP as Cloudflare's
    # own page (no JSON, no X-Request-ID). The backend now answers its own timeouts as
    # 503, so a 504 with no request id is the edge, and the line says why.
    request = httpx2.Request("GET", "https://api.vaquill.ai/api/v1/us/opinions/USOP_X/citations")
    cloudflare_page = httpx2.Response(
        504,
        headers={"Content-Type": "text/html; charset=UTF-8", "Server": "cloudflare"},
        text="<html><title>api.vaquill.ai | 504: Gateway time-out</title></html>",
    )
    ops_alerts.report_edge_status(request, cloudflare_page)
    # The app's own timeout answer arrives intact with its request id: the backend's to report.
    app_answer = httpx2.Response(
        503,
        headers={"X-Request-ID": "rid-1"},
        json={"detail": "Query timeout: ...", "code": "upstream_timeout"},
    )
    ops_alerts.report_edge_status(request, app_answer)
    await _drain()
    assert len(posted) == 1
    line = posted[0]
    assert "HTTP 504 from the edge" in line
    assert "the app answers its own timeouts as 503" in line
    assert "/api/v1/us/opinions/USOP_X/citations" in line


def _client(handler) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=_RetryTransport(httpx2.MockTransport(handler)),
        base_url="https://b.test",
    )


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(remote.asyncio, "sleep", _sleep)


async def test_an_unreachable_backend_is_reported_once_after_the_retries(
    posted: list[str], no_sleep: None
) -> None:
    calls: list[int] = []

    def _down(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ConnectError("refused", request=request)

    with pytest.raises(httpx2.ConnectError):
        await _client(_down).post("/api/v1/us/cases/search", json={"query": "secret"})
    await _drain()
    assert len(calls) == 4
    assert len(posted) == 1
    assert "could not reach the backend* (ConnectError) on POST /api/v1/us/cases/search" in posted[0]
    assert "secret" not in posted[0]


async def test_a_read_timeout_is_reported(posted: list[str], no_sleep: None) -> None:
    def _slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    with pytest.raises(httpx2.ReadTimeout):
        await _client(_slow).get("/api/v1/us/statutes/body")
    await _drain()
    assert len(posted) == 1
    assert "(ReadTimeout)" in posted[0]


async def test_a_retried_503_that_recovers_is_not_reported(
    posted: list[str], no_sleep: None
) -> None:
    seen: list[int] = []

    def _flaky(_request: httpx2.Request) -> httpx2.Response:
        seen.append(1)
        return httpx2.Response(503) if len(seen) == 1 else httpx2.Response(200)

    response = await _client(_flaky).get("/x")
    await _drain()
    assert response.status_code == 200
    assert posted == []


def _context(name: str) -> SimpleNamespace:
    return SimpleNamespace(message=SimpleNamespace(name=name))


async def _raising(exc: BaseException):
    async def _call_next(_context):
        raise exc

    return _call_next


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (RuntimeError("boom with user text"), "MCP tool crashed* `search_us_statutes` (RuntimeError)"),
        (MissingApiKey("no key"), "MCP call with no API key* on `search_us_statutes`"),
        (ToolError("Section not found"), None),
        (
            ValidationError("Missing required arguments: act_id with user text"),
            "MCP call with invalid arguments* on `search_us_statutes`",
        ),
    ],
)
async def test_the_middleware_reports_crashes_missing_keys_and_bad_arguments_only(
    posted: list[str], exc: BaseException, expected: str | None
) -> None:
    middleware = ops_alerts.FailureAlerts()
    with pytest.raises(type(exc)):
        await middleware.on_call_tool(_context("search_us_statutes"), await _raising(exc))
    await _drain()
    if expected is None:
        assert posted == []
    else:
        assert len(posted) == 1
        assert expected in posted[0]
        assert "user text" not in posted[0]
        # A client's argument mistake must never read as a server crash.
        assert ("crashed" in posted[0]) == ("crashed" in expected)


async def test_slack_markup_in_a_name_is_inert(posted: list[str]) -> None:
    middleware = ops_alerts.FailureAlerts()
    with pytest.raises(RuntimeError):
        await middleware.on_call_tool(_context("<!channel>"), await _raising(RuntimeError()))
    await _drain()
    assert "<!channel>" not in posted[0]
    assert "&lt;!channel&gt;" in posted[0]


async def test_a_success_passes_through_untouched(posted: list[str]) -> None:
    async def _ok(_context):
        return "result"

    assert await ops_alerts.FailureAlerts().on_call_tool(_context("t"), _ok) == "result"
    assert posted == []


def test_the_remote_server_installs_the_middleware(_live_api: None) -> None:  # noqa: F811
    server = remote.create_remote_server("US")
    assert any(isinstance(m, ops_alerts.FailureAlerts) for m in server.middleware)


def _as_caller(monkeypatch: pytest.MonkeyPatch, key: str, *, muted: str) -> None:
    """This request carries `key` in its Bearer header; `muted` is the listed key."""
    import hashlib

    import fastmcp.server.dependencies as deps

    request = SimpleNamespace(headers={"authorization": f"Bearer {key}"}, path_params={})
    monkeypatch.setattr(deps, "get_http_request", lambda: request)
    monkeypatch.setenv(ops_alerts.MUTED_KEYS_ENV, hashlib.sha256(muted.encode()).hexdigest())


@pytest.mark.parametrize(
    "exc", [MissingApiKey("no key"), ValidationError("Missing required arguments: act_id")]
)
async def test_a_muted_callers_own_mistakes_are_not_posted(
    posted: list[str], monkeypatch: pytest.MonkeyPatch, exc: BaseException
) -> None:
    """Our probe calls tools wrongly on purpose (audit 2026-12-08, finding 14)."""
    _as_caller(monkeypatch, "vq_key_probe", muted="vq_key_probe")
    with pytest.raises(type(exc)):
        await ops_alerts.FailureAlerts().on_call_tool(_context("t"), await _raising(exc))
    await _drain()
    assert posted == []


async def test_a_muted_caller_still_posts_a_crash(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _as_caller(monkeypatch, "vq_key_probe", muted="vq_key_probe")
    with pytest.raises(RuntimeError):
        await ops_alerts.FailureAlerts().on_call_tool(_context("t"), await _raising(RuntimeError()))
    await _drain()
    assert len(posted) == 1 and "crashed" in posted[0]


async def test_another_caller_is_not_muted(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _as_caller(monkeypatch, "vq_key_customer", muted="vq_key_probe")
    with pytest.raises(ValidationError):
        await ops_alerts.FailureAlerts().on_call_tool(
            _context("t"), await _raising(ValidationError("bad"))
        )
    await _drain()
    assert len(posted) == 1


async def test_a_muted_caller_still_gets_the_retired_tool_redirect(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastmcp.exceptions import NotFoundError

    _as_caller(monkeypatch, "vq_key_probe", muted="vq_key_probe")
    with pytest.raises(ToolError, match="get_credit_usage"):
        await ops_alerts.FailureAlerts().on_call_tool(
            _context("get_pricing"), await _raising(NotFoundError("Unknown tool"))
        )
    await _drain()
    assert posted == []


# --- hostile traffic must not flood the channel --------------------------------


async def test_made_up_tool_names_post_one_line_and_keep_the_count(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(ops_alerts.time, "monotonic", lambda: clock[0])
    middleware = ops_alerts.FailureAlerts()

    async def _unknown(context: object) -> None:
        raise NotFoundError("Unknown tool")

    for i in range(200):
        context = SimpleNamespace(message=SimpleNamespace(name=f"made_up_{i}"))
        with pytest.raises(NotFoundError):
            await middleware.on_call_tool(context, _unknown)
    await _drain()
    assert len(posted) == 1
    assert "`made_up_0`" in posted[0]

    clock[0] += ops_alerts.WINDOW_S + 1
    context = SimpleNamespace(message=SimpleNamespace(name="made_up_later"))
    with pytest.raises(NotFoundError):
        await middleware.on_call_tool(context, _unknown)
    await _drain()
    assert "(199 more like this were held back since the last line)" in posted[1]


async def test_many_distinct_keys_of_one_kind_are_capped_per_window(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(ops_alerts.time, "monotonic", lambda: clock[0])
    for i in range(200):
        ops_alerts.report("edge_5xx", f"503|/opinions/{i}", f"line {i}")
    # A flood of one kind must not silence another kind.
    assert ops_alerts.report("tool_crash", "KeyError|search", "crash") is True
    await _drain()
    assert posted[0] == "[MCP] line 0"
    assert len(posted) == ops_alerts.MAX_LINES_PER_KIND + 1
    assert len(ops_alerts._last_sent) + len(ops_alerts._held) <= len(posted) + 1

    clock[0] += ops_alerts.WINDOW_S + 1
    ops_alerts.report("edge_5xx", "503|/opinions/later", "later")
    await _drain()
    held = 200 - ops_alerts.MAX_LINES_PER_KIND
    assert f"({held} more like this were held back since the last line)" in posted[-1]


async def test_the_held_count_is_posted_when_a_flood_stops(
    posted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ops_alerts, "WINDOW_S", 0.05)
    for _ in range(4):
        ops_alerts.report("edge_5xx", "503|/search", "first")
    await asyncio.sleep(0.15)
    await _drain()
    assert len(posted) == 2
    assert posted[1].startswith("[MCP] 3 more `edge_5xx` alerts were held back")
