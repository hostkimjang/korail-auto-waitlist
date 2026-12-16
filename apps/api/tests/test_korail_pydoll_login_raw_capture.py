"""Contract tests for the unfiltered parallel wire capture (card t_f53ba897 P0-2).

The capture is evidence only: these tests pin its fail-open tokens, its bounded
non-sensitive buckets (type/method/host/count/latency — never URLs, queries or
header material) and its lazy pydoll import contract.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pydoll.connection.connection_handler as connection_handler_module
import pytest

from rail_waitlist.korail_sidecar.pydoll import login_submission_raw_capture as raw_module
from rail_waitlist.korail_sidecar.pydoll.login_submission_raw_capture import (
    PydollRawNetworkCapture,
    RawCaptureSummary,
    RawCaptureTarget,
    aggregate_endpoint_buckets,
    log_safe_token,
    open_raw_capture,
    resolve_raw_capture_target,
)


class FakeHandler:
    """Stand-in for pydoll's ConnectionHandler on one private socket."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.commands: list[dict[str, Any]] = []
        self.callbacks: dict[str, Any] = {}
        self.closed = False
        self.enable_error: Exception | None = None

    async def execute_command(self, command: dict[str, Any]) -> dict[str, Any]:
        self.commands.append(command)
        if self.enable_error is not None:
            raise self.enable_error
        return {"result": {}}

    async def register_callback(self, name: str, callback: Any) -> int:
        self.callbacks[name] = callback
        return len(self.callbacks)

    async def close(self) -> None:
        # Coroutine pin (review round 1 D1): the vendor close is `async def`,
        # so a synchronous call site leaks the socket and drops the coroutine.
        # These tests must fail loudly when the capture does not await it.
        self.closed = True


@pytest.fixture
def handlers(monkeypatch: pytest.MonkeyPatch) -> list[FakeHandler]:
    created: list[FakeHandler] = []

    def factory(**kwargs: Any) -> FakeHandler:
        handler = FakeHandler(**kwargs)
        created.append(handler)
        return handler

    monkeypatch.setattr(connection_handler_module, "ConnectionHandler", factory)
    return created


def _request_event(
    request_id: str,
    *,
    url: str,
    method: str = "POST",
    resource_type: str = "XHR",
    timestamp: float = 1.0,
) -> dict[str, Any]:
    return {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": request_id,
            "type": resource_type,
            "timestamp": timestamp,
            "request": {"method": method, "url": url},
        },
    }


def _finished_event(request_id: str, *, timestamp: float) -> dict[str, Any]:
    return {
        "method": "Network.loadingFinished",
        "params": {"requestId": request_id, "timestamp": timestamp},
    }


class _Tab:
    def __init__(self, **attributes: Any) -> None:
        for name, value in attributes.items():
            setattr(self, name, value)


@pytest.mark.asyncio
async def test_open_enables_network_domain_and_registers_three_counters(
    handlers: list[FakeHandler],
) -> None:
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=9222, page_id="TARGET"))
    assert await capture.open() == "armed"
    handler = handlers[0]
    assert handler.kwargs == {"connection_port": 9222, "page_id": "TARGET"}
    assert handler.commands == [{"method": "Network.enable", "params": {}}]
    assert set(handler.callbacks) == {
        "Network.requestWillBeSent",
        "Network.loadingFinished",
        "Network.loadingFailed",
    }


@pytest.mark.asyncio
async def test_prefers_loopback_ws_address_and_falls_back_to_port_target() -> None:
    tab = _Tab(
        _ws_address="ws://localhost:9222/devtools/page/ABC", _connection_port=9222, _target_id="ABC"
    )
    target = resolve_raw_capture_target(tab)
    assert target == RawCaptureTarget(ws_address="ws://localhost:9222/devtools/page/ABC")

    remote = _Tab(_ws_address="wss://example.com/devtools/page/ABC")
    assert resolve_raw_capture_target(remote) is None

    port_only = _Tab(_connection_port=9222, _target_id="ABC")
    assert resolve_raw_capture_target(port_only) == RawCaptureTarget(
        connection_port=9222, page_id="ABC"
    )
    assert resolve_raw_capture_target(_Tab()) is None
    assert resolve_raw_capture_target(_Tab(_connection_port="9222", _target_id="ABC")) is None
    assert open_raw_capture(_Tab()) is None


@pytest.mark.asyncio
async def test_counts_buckets_official_posts_and_latency_without_url_material(
    handlers: list[FakeHandler],
) -> None:
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=9222, page_id="T"))
    await capture.open()
    handler = handlers[0]
    await handler.callbacks["Network.requestWillBeSent"](
        _request_event(
            "r1",
            url="https://www.korail.com/opaque-login?token=***",
        )
    )
    await handler.callbacks["Network.requestWillBeSent"](
        _request_event("r2", url="https://cdn.korail.com/bundle.js?v=1", resource_type="Fetch")
    )
    await handler.callbacks["Network.requestWillBeSent"](
        _request_event(
            "r3", url="https://www.korail.com/x.js", method="GET", resource_type="Script"
        )
    )
    await handler.callbacks["Network.loadingFinished"](_finished_event("r1", timestamp=1.25))
    summary = await capture.close()

    assert summary == RawCaptureSummary(
        outcome="armed",
        requests=3,
        official_post=1,
        completed=1,
        latency_max_ms=250,
        buckets=(
            {"type": "Fetch", "method": "POST", "host": "cdn.korail.com", "count": 1},
            {"type": "Script", "method": "GET", "host": "www.korail.com", "count": 1},
            {"type": "XHR", "method": "POST", "host": "www.korail.com", "count": 1},
        ),
        truncated=False,
    )
    assert handler.closed is True
    dumped = json.dumps([dict(row) for row in summary.buckets], sort_keys=True)
    assert "opaque-login" not in dumped
    assert "token" not in dumped
    assert "v=1" not in dumped


@pytest.mark.asyncio
async def test_close_is_idempotent_and_summary_survives_it(handlers: list[FakeHandler]) -> None:
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=9222, page_id="T"))
    await capture.open()
    first = await capture.close()
    second = await capture.close()
    assert first == second
    assert handlers[0].closed is True


@pytest.mark.asyncio
async def test_connect_failure_degrades_to_token(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_factory(**kwargs: Any) -> FakeHandler:
        raise RuntimeError("fixture-sensitive-browser-error")

    monkeypatch.setattr(connection_handler_module, "ConnectionHandler", broken_factory)
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=1, page_id="T"))
    assert await capture.open() == "connect_failed"
    assert (await capture.close()).outcome == "connect_failed"


@pytest.mark.asyncio
async def test_enable_failure_closes_handler_and_reports_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[FakeHandler] = []

    def broken_enable_factory(**kwargs: Any) -> FakeHandler:
        handler = FakeHandler(**kwargs)
        handler.enable_error = RuntimeError("fixture-sensitive-browser-error")
        created.append(handler)
        return handler

    monkeypatch.setattr(connection_handler_module, "ConnectionHandler", broken_enable_factory)
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=1, page_id="T"))
    assert await capture.open() == "enable_failed"
    summary = await capture.close()
    assert summary.outcome == "enable_failed"
    assert summary.requests == 0
    # Review round 1 D1: the failed open must release the private socket via
    # an awaited close, not a dropped coroutine.
    assert created[0].closed is True


@pytest.mark.asyncio
async def test_register_failure_closes_handler_and_reports_token(
    handlers: list[FakeHandler], monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[FakeHandler] = []

    class RegisterFailingHandler(FakeHandler):
        async def register_callback(self, name: str, callback: Any) -> int:
            raise RuntimeError("fixture-sensitive-browser-error")

    def failing_factory(**kwargs: Any) -> RegisterFailingHandler:
        handler = RegisterFailingHandler(**kwargs)
        created.append(handler)
        return handler

    monkeypatch.setattr(connection_handler_module, "ConnectionHandler", failing_factory)
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=1, page_id="T"))
    assert await capture.open() == "register_failed"
    assert capture.outcome == "register_failed"
    # Review round 1 D1: the same awaited-release guarantee on the register path.
    assert created[0].closed is True


@pytest.mark.asyncio
async def test_enable_error_envelope_is_promoted_to_enable_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review round 1 D4: pydoll's execute_command resolves CDP error
    # envelopes as parsed dicts (only timeouts and closed sockets raise),
    # so a rejected Network.enable must not be misrecorded as an armed
    # capture — the envelope check belongs to this module.
    created: list[FakeHandler] = []

    class ErrorEnvelopeHandler(FakeHandler):
        async def execute_command(self, command: dict[str, Any]) -> dict[str, Any]:
            self.commands.append(command)
            return {"id": len(self.commands), "error": {"code": -32000, "message": "rejected"}}

    def envelope_factory(**kwargs: Any) -> ErrorEnvelopeHandler:
        handler = ErrorEnvelopeHandler(**kwargs)
        created.append(handler)
        return handler

    monkeypatch.setattr(connection_handler_module, "ConnectionHandler", envelope_factory)
    capture = PydollRawNetworkCapture(RawCaptureTarget(connection_port=1, page_id="T"))
    assert await capture.open() == "enable_failed"
    assert capture.outcome == "enable_failed"
    assert created[0].closed is True
    assert (await capture.close()).requests == 0


@pytest.mark.asyncio
async def test_cancellation_during_settle_still_releases_handler(
    handlers: list[FakeHandler],
) -> None:
    capture = PydollRawNetworkCapture(
        RawCaptureTarget(connection_port=1, page_id="T"), settle_seconds=30.0
    )
    await capture.open()
    task = asyncio.create_task(capture.close())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert handlers[0].closed is True


def test_aggregate_endpoint_buckets_caps_rows_and_sanitizes_entries() -> None:
    entries: list[object] = [
        _request_event(f"r{index}", url=f"https://h{index}.example/{index}", timestamp=1.0)
        for index in range(5)
    ]
    entries.append("not-a-mapping")
    total, rows, truncated = aggregate_endpoint_buckets(entries, max_rows=2)
    assert total == 5
    assert len(rows) == 2
    assert truncated is True
    assert all(set(row) == {"type", "method", "host", "count"} for row in rows)
    dumped = json.dumps([dict(row) for row in rows], sort_keys=True)
    assert "?" not in dumped


def test_log_safe_token_rejects_non_printable_and_overlong_values() -> None:
    assert log_safe_token("KST", 16) == "KST"
    assert log_safe_token("fixture\nprivate", 16) == "-"
    assert log_safe_token("x" * 17, 16) == "-"
    assert log_safe_token(None, 16) == "-"
    assert log_safe_token(17, 16) == "-"


def test_module_import_does_not_load_optional_pydoll_runtime() -> None:
    source = Path(__file__).resolve().parents[1] / "src"
    script = (
        "import sys;"
        f"sys.path.insert(0, {str(source)!r});"
        "import rail_waitlist.korail_sidecar.pydoll.login_submission_raw_capture;"
        "assert not any(name == 'pydoll' or name.startswith('pydoll.') for name in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr.decode()


def test_raw_module_does_not_reference_browser_contract_or_lifecycle_owner_symbols() -> None:
    # Card t_f53ba897 boundary rule: the new leaf owner must stay outside the
    # browser-contract and chromium-lifecycle consumer sets pinned in
    # tests/test_module_boundaries.py.
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_sidecar"
        / "pydoll"
        / "login_submission_raw_capture.py"
    ).read_text(encoding="utf-8")
    for forbidden in (
        "browser_contracts",
        "BrowserSourceUnavailable",
        "chromium_lifecycle",
        "browser_profile_mode_setting",
        "finish_owned_cleanup",
    ):
        assert forbidden not in source


def test_capture_validates_constructor_budgets() -> None:
    with pytest.raises(ValueError, match="finite and positive"):
        PydollRawNetworkCapture(RawCaptureTarget(page_id="T"), connect_timeout=0.0)
    with pytest.raises(ValueError, match="finite and non-negative"):
        PydollRawNetworkCapture(RawCaptureTarget(page_id="T"), settle_seconds=-1.0)
    with pytest.raises(ValueError, match="finite and non-negative"):
        PydollRawNetworkCapture(RawCaptureTarget(page_id="T"), settle_seconds=float("nan"))


def test_summary_default_shape_is_empty_and_closed() -> None:
    summary = RawCaptureSummary(outcome="not_started")
    assert summary.requests == 0
    assert summary.buckets == ()
    assert summary.latency_max_ms is None
    assert summary.truncated is False
    assert raw_module.BUFFER_READ_TIMEOUT_SECONDS > 0
