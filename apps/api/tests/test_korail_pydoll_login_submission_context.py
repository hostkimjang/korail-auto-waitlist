from __future__ import annotations

import asyncio
import inspect
import json
import logging
import subprocess
import sys
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from pydoll.browser.tab import Tab as VendorTab
from pydoll.connection.connection_handler import ConnectionHandler
from pydoll.exceptions import NetworkEventsNotEnabled
from pydoll.protocol.network.events import NetworkEvent

import rail_waitlist.korail_sidecar.pydoll.login_submission_context as context_module
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll.login_submission_context import (
    LoginSubmissionObservationTab,
    observe_login_submission,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_raw_capture import RawCaptureSummary

if TYPE_CHECKING:
    from pydoll.protocol.base import CDPEvent


# Exact closed wire field set. Since card t_4f4bb04c review round this content identity
# (not a removed callsite fingerprint) is what marks a request as the login submission.
_LOGIN_WIRE_BODY = json.dumps(
    {
        "UserId": "fixture-account",
        "selInputFlg": "2",
        "hidMemberFlg": "1",
        "txtDv": "2",
        "encUserId": "fixture-encrypted-account",
        "keyname": "fixture-key",
        "encUserPwd": "fixture-encrypted-password",
        "useKeySec": "N",
        "deviceId": "fixture-device",
    }
)


class Tab:
    def __init__(self, *, enabled: bool = False) -> None:
        self.network_events_enabled = enabled
        self.callbacks: dict[int, Callable[[dict[str, Any]], object]] = {}
        self.events: list[str] = []
        self.fail_on: int | None = None
        self.enable_error = False
        self.remove_error: int | None = None
        self.disable_error = False
        self.command_errors: set[str] = set()
        self.command_invalid: set[str] = set()
        self.stack_traces: dict[str, dict[str, object]] = {}
        self.remove_started: asyncio.Event | None = None
        self.remove_continue: asyncio.Event | None = None

    async def enable_network_events(self) -> None:
        self.events.append("enable")
        self.network_events_enabled = True
        if self.enable_error:
            raise RuntimeError("fixture-sensitive-browser-error")

    async def disable_network_events(self) -> None:
        self.events.append("disable")
        self.network_events_enabled = False
        if self.disable_error:
            raise RuntimeError("fixture-sensitive-browser-error")

    async def on(self, event: object, callback: Callable[[dict[str, Any]], object]) -> int:
        callback_id = len(self.callbacks) + 1
        event_name = event.value if isinstance(event, NetworkEvent) else event
        self.events.append(f"attach:{event_name}")
        if callback_id == self.fail_on:
            raise RuntimeError("fixture-sensitive-browser-error")
        self.callbacks[callback_id] = callback
        return callback_id

    async def remove_callback(self, callback_id: int) -> None:
        self.events.append(f"remove:{callback_id}")
        if self.remove_started is not None and self.remove_continue is not None:
            self.remove_started.set()
            await self.remove_continue.wait()
        if callback_id == self.remove_error:
            raise RuntimeError("fixture-sensitive-browser-error")
        del self.callbacks[callback_id]

    async def _execute_command(self, command: dict[str, object]) -> object:
        method = command.get("method")
        params = command.get("params")
        depth = params.get("maxDepth") if isinstance(params, dict) else None
        stack_trace_id = params.get("stackTraceId") if isinstance(params, dict) else None
        identifier = stack_trace_id.get("id") if isinstance(stack_trace_id, dict) else None
        label = (
            f"{method}:{depth}"
            if depth is not None
            else f"{method}:{identifier}"
            if identifier is not None
            else str(method)
        )
        self.events.append(f"command:{label}")
        if label in self.command_errors:
            raise RuntimeError("fixture-sensitive-browser-error")
        if label in self.command_invalid:
            return {"error": {"message": "fixture-sensitive-browser-error"}}
        if method == "Debugger.getStackTrace":
            stack = self.stack_traces.get(str(identifier))
            return {"result": {"stackTrace": stack}} if stack is not None else {"result": {}}
        return {"result": {}}


async def invoke(callback: Callable[[dict[str, Any]], object], event: dict[str, Any]) -> None:
    result = callback(event)
    if inspect.isawaitable(result):
        await result


@pytest.mark.parametrize("enabled", [False, True])
async def test_observer_is_unarmed_and_releases_only_its_network_ownership(enabled: bool) -> None:
    tab = Tab(enabled=enabled)
    async with observe_login_submission(tab, 10) as owner:
        assert len(tab.callbacks) == 4
        assert owner.snapshot().state == "missing"
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "ignored",
                    "type": "XHR",
                    "request": {"method": "POST", "url": "https://www.korail.com/opaque-login"},
                }
            },
        )
        assert owner.snapshot().state == "missing"
        owner.arm()
    assert owner.snapshot().failure == "missing"
    assert tab.callbacks == {}
    assert tab.network_events_enabled is enabled
    assert ("enable" in tab.events) is not enabled
    assert ("disable" in tab.events) is not enabled


async def test_callbacks_observe_completion_without_sending_requests() -> None:
    tab = Tab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "login",
                    "type": "XHR",
                    "request": {
                        "method": "POST",
                        "url": "https://www.korail.com/opaque-login",
                        "postData": _LOGIN_WIRE_BODY,
                    },
                }
            },
        )
        tab.callbacks[2](
            {
                "params": {
                    "requestId": "login",
                    "type": "XHR",
                    "response": {"status": 200, "url": "https://www.korail.com/opaque-login"},
                }
            }
        )
        assert owner.snapshot().safe_to_probe is False
        tab.callbacks[3]({"params": {"requestId": "login"}})
        assert owner.snapshot().safe_to_probe is True
    assert owner.snapshot().safe_to_probe is True
    assert tab.callbacks == {}


async def test_observer_window_issues_no_debugger_domain_commands() -> None:
    # Card t_4f4bb04c: the production observer must not put the renderer under
    # a CDP debugger across the post-submission navigation window — passive
    # Network ownership stays and every Debugger command is gone from both
    # ends of the window. RED on the pre-patch line: setup issued
    # Debugger.enable + setAsyncCallStackDepth:16, an async-parent request
    # queued a getStackTrace round-trip, and cleanup released :0 + disable.
    tab = Tab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "login",
                    "type": "XHR",
                    "request": {"method": "POST", "url": "https://www.korail.com/opaque-login"},
                    "initiator": {
                        "type": "script",
                        "stack": {
                            "callFrames": [
                                {
                                    "functionName": "callApi",
                                    "url": "https://www.korail.com/runtime.js",
                                    "lineNumber": 0,
                                    "columnNumber": 1,
                                }
                            ],
                            "parentId": {"id": "fixture-never-resolved"},
                        },
                    },
                }
            },
        )
        assert not any(name.startswith("command:Debugger") for name in tab.events)
        assert tab.events[:5] == [
            "enable",
            "attach:Network.requestWillBeSent",
            "attach:Network.responseReceived",
            "attach:Network.loadingFinished",
            "attach:Network.loadingFailed",
        ]
    assert not any(name.startswith("command:Debugger") for name in tab.events)
    assert tab.events[-5:] == [
        "remove:1",
        "remove:2",
        "remove:3",
        "remove:4",
        "disable",
    ]


async def test_request_callback_degrades_unresolved_async_parent_to_incomplete_evidence() -> None:
    # Card t_4f4bb04c counterpart of the old deferred-resolution contract: with
    # the Debugger domain gone, an async-parent link that arrives anyway stays
    # fail-closed incomplete evidence. Even a resolvable registered trace is
    # never consumed — no stack round-trip, no identifier leak, and the row
    # reads parent_id/unresolved with only the synchronous frames counted.
    tab = Tab()
    tab.stack_traces["fixture-parent-1"] = {
        "callFrames": [
            {
                "functionName": "wrapper",
                "url": "https://www.korail.com/wrapper.js",
                "lineNumber": 0,
                "columnNumber": 1,
            }
        ],
        "parentId": {"id": "fixture-parent-2", "debuggerId": "fixture-debugger"},
    }
    tab.stack_traces["fixture-parent-2"] = {
        "callFrames": [
            {
                "functionName": "submitLogin",
                "url": ("https://cdn.korail.com/bundle/bundle.fcfd32491c1f6e0b2541.js?v=1.0.221"),
                "lineNumber": 2,
                "columnNumber": 30620,
            }
        ]
    }
    event = {
        "params": {
            "requestId": "login",
            "type": "XHR",
            "request": {"method": "POST", "url": "https://www.korail.com/opaque-login"},
            "initiator": {
                "type": "script",
                "stack": {
                    "callFrames": [
                        {
                            "functionName": "callApi",
                            "url": "https://www.korail.com/runtime.js",
                            "lineNumber": 0,
                            "columnNumber": 1,
                        }
                    ],
                    "parentId": {"id": "fixture-parent-1"},
                },
            },
        }
    }
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(tab.callbacks[1], event)
        row = owner.diagnostics()[0]
        assert row.initiator_complete is False
        assert row.initiator_completion_reason == "parent_id"
        assert row.public_callsite == "unresolved"
        assert row.initiator_frame_count == 1
        assert not any(name.startswith("command:Debugger") for name in tab.events)
        assert "fixture-parent" not in repr(owner)


@pytest.mark.parametrize(
    "parent_id",
    [
        {"id": "fixture-missing"},
        {"id": "fixture-private\ninvalid"},
        {"debuggerId": "fixture-debugger"},
    ],
)
async def test_unavailable_async_parent_remains_closed_and_logs_no_identifier(
    parent_id: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    tab = Tab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "login",
                    "type": "XHR",
                    "request": {
                        "method": "POST",
                        "url": "https://www.korail.com/opaque-login",
                    },
                    "initiator": {
                        "type": "script",
                        "stack": {"callFrames": [], "parentId": parent_id},
                    },
                }
            },
        )
        row = owner.diagnostics()[0]
        assert row.initiator_complete is False
        assert row.initiator_completion_reason == "parent_id"
        assert row.public_callsite == "unresolved"
        # Card t_4f4bb04c: the production path never attempts a stack lookup,
        # so no Debugger command is issued and no resolution warning is logged.
        assert not any(name.startswith("command:Debugger") for name in tab.events)
    assert "async stack resolution unavailable" not in caplog.text
    assert "fixture-missing" not in caplog.text
    assert "fixture-private" not in caplog.text
    assert "fixture-debugger" not in caplog.text


@pytest.mark.parametrize("fail_on", [1, 2, 3, 4])
async def test_partial_attachment_failure_is_closed_and_secret_safe(fail_on: int) -> None:
    tab = Tab()
    tab.fail_on = fail_on
    with pytest.raises(BrowserSourceUnavailable) as error:
        async with observe_login_submission(tab, 10):
            pytest.fail("An incompletely attached observer must not be yielded")
    assert error.value.stage == "login_response"
    assert error.value.__cause__ is None
    assert str(error.value) == "source_unavailable"
    assert tab.callbacks == {}
    assert tab.network_events_enabled is False


async def test_partial_network_enable_failure_restores_previous_disabled_state() -> None:
    tab = Tab()
    tab.enable_error = True
    with pytest.raises(BrowserSourceUnavailable, match="source_unavailable"):
        async with observe_login_submission(tab, 10):
            pytest.fail("Enable failure must not yield an observer")
    assert tab.events == ["enable", "disable"]
    assert tab.network_events_enabled is False


async def test_cancellation_during_attachment_releases_registered_callbacks() -> None:
    attaching = asyncio.Event()

    class AttachingTab(Tab):
        async def on(self, event: object, callback: Callable[[dict[str, Any]], None]) -> int:
            if len(self.callbacks) == 2:
                attaching.set()
                await asyncio.Event().wait()
            return await super().on(event, callback)

    tab = AttachingTab()

    async def operation() -> None:
        async with observe_login_submission(tab, 10):
            pytest.fail("Attachment cancellation must not yield the observer")

    task = asyncio.create_task(operation())
    await attaching.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tab.callbacks == {}
    assert tab.network_events_enabled is False
    assert "remove:1" in tab.events and "remove:2" in tab.events


async def test_body_failure_releases_original_tab_even_if_caller_rotates() -> None:
    original = Tab(enabled=True)
    rotated = Tab(enabled=True)
    selected = original
    with pytest.raises(ValueError, match="body failure"):
        async with observe_login_submission(selected, 10) as owner:
            owner.arm()
            selected = rotated
            raise ValueError("body failure")
    assert original.callbacks == {}
    assert original.network_events_enabled is True
    assert rotated.events == []
    assert owner.snapshot().state == "failed"


async def test_repeated_cancellation_finishes_cleanup_before_propagating() -> None:
    tab = Tab()
    tab.remove_started = asyncio.Event()
    tab.remove_continue = asyncio.Event()
    entered = asyncio.Event()
    owners = []

    async def operation() -> None:
        async with observe_login_submission(tab, 10) as owner:
            owners.append(owner)
            owner.arm()
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(operation())
    await entered.wait()
    task.cancel()
    await tab.remove_started.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    tab.remove_continue.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tab.callbacks == {}
    assert tab.network_events_enabled is False
    assert owners[0].snapshot().state == "failed"


async def test_cleanup_failures_do_not_skip_other_callbacks_or_expose_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tab = Tab()
    tab.remove_error = 2
    tab.disable_error = True
    async with observe_login_submission(tab, 10) as owner:
        pass
    assert all(f"remove:{index}" in tab.events for index in range(1, 5))
    assert "disable" in tab.events
    # The armed/crosscheck evidence lines log at INFO through the same module
    # logger; a co-scheduled test can leave the effective level below WARNING,
    # which would pull those INFO rows into caplog. The contract counts its own
    # WARNING channel instead of the raw record list (fragility reproduced on
    # the unchanged base too — card t_7a94fc76).
    cleanup_warnings = [row for row in caplog.records if row.levelno >= logging.WARNING]
    assert len(cleanup_warnings) == 2
    assert "fixture-sensitive-browser-error" not in caplog.text
    assert "login observation callback cleanup failed" in caplog.text
    assert "login observation network cleanup failed" in caplog.text
    # A listener that the backend failed to remove is still inert after owner close.
    tab.callbacks[2]({"params": {"requestId": "late", "type": "XHR", "response": {"status": 200}}})
    assert owner.snapshot().state == "failed"


def test_module_import_does_not_load_optional_pydoll_runtime() -> None:
    source = Path(__file__).resolve().parents[1] / "src"
    script = (
        "import sys;"
        f"sys.path.insert(0, {str(source)!r});"
        "import rail_waitlist.korail_sidecar.pydoll.login_submission_context;"
        "assert not any(name == 'pydoll' or name.startswith('pydoll.') for name in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr.decode()


# --- card t_f53ba897: armed marker + closing evidence lines -------------------


class _BufferedTab(Tab):
    """A tab with a fabricable vendor request buffer for the cross-check line."""

    def __init__(self, *, enabled: bool = False) -> None:
        super().__init__(enabled=enabled)
        self.buffer: list[dict[str, Any]] = []

    async def get_network_logs(self) -> list[dict[str, Any]]:
        return self.buffer


class _VendorGatedBufferedTab(_BufferedTab):
    """Mimics the locked vendor gate (pydoll 2.23.1, review round 1 D2).

    The vendor Tab flips ``network_events_enabled`` off in
    ``disable_network_events`` and ``get_network_logs`` raises
    ``NetworkEventsNotEnabled`` once disabled, so an evidence line that reads
    the buffer only after cleanup deterministically loses the cross-check on
    the owned path.
    """

    async def get_network_logs(self) -> list[dict[str, Any]]:
        if not self.network_events_enabled:
            raise NetworkEventsNotEnabled("Network events must be enabled to get network logs")
        return self.buffer


def _observation_lines(caplog: pytest.LogCaptureFixture, marker: str) -> list[str]:
    return [
        row.getMessage()
        for row in caplog.records
        if "KORAIL login observation" in row.getMessage() and marker in row.getMessage()
    ]


def _request_entry(request_id: str, url: str, *, post_data: str | None = None) -> dict[str, Any]:
    request: dict[str, str] = {"method": "POST", "url": url}
    if post_data is not None:
        request["postData"] = post_data
    return {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": request_id,
            "type": "XHR",
            "request": request,
        },
    }


class _SocketlessVendorTab(VendorTab):
    """Exercise real vendor callback scheduling, buffering and the getter without I/O."""

    def __init__(self) -> None:
        super().__init__(
            browser=Mock(), target_id="synthetic", connection_handler=ConnectionHandler()
        )

    async def emit(self, event: dict[str, Any], *, let_callback_run: bool = True) -> None:
        await self._connection_handler._events_handler.process_event(cast("CDPEvent[Any]", event))
        # Tab.on schedules the async callback as its own task.
        if let_callback_run:
            await asyncio.sleep(0)

    def observation_tab(self) -> LoginSubmissionObservationTab:
        # The protocol types event names broadly for test doubles; this
        # context only supplies the NetworkEvent values accepted by VendorTab.
        return cast(LoginSubmissionObservationTab, self)


@pytest.fixture
def socketless_vendor_tab(monkeypatch: pytest.MonkeyPatch) -> _SocketlessVendorTab:
    tab = _SocketlessVendorTab()
    monkeypatch.setattr(tab, "_execute_command", AsyncMock(return_value={"result": {}}))
    monkeypatch.setattr(context_module, "open_raw_capture", lambda _tab: None)
    return tab


@pytest.mark.parametrize("status", [200, 403, 429, None])
async def test_vendor_burst_keeps_each_terminal_event(
    socketless_vendor_tab: _SocketlessVendorTab, status: int | None
) -> None:
    tab = socketless_vendor_tab
    url = "https://www.korail.com/opaque-login"
    async with observe_login_submission(tab.observation_tab(), 10) as owner:
        owner.arm()
        await tab.emit(
            _request_entry("r1", url, post_data=_LOGIN_WIRE_BODY), let_callback_run=False
        )
        if status is not None:
            await tab.emit(
                {
                    "method": "Network.responseReceived",
                    "params": {
                        "requestId": "r1",
                        "type": "XHR",
                        "response": {"status": status, "url": url},
                    },
                },
                let_callback_run=False,
            )
        terminal = "Network.loadingFailed" if status is None else "Network.loadingFinished"
        await tab.emit({"method": terminal, "params": {"requestId": "r1"}}, let_callback_run=False)
        await asyncio.sleep(0)
        assert owner.observation_telemetry().accepted == 1
        result = owner.snapshot()
        assert result.status == status
        assert result.safe_to_probe is (status == 200)
        if status is None:
            assert result.failure == "network_error"
        elif status != 200:
            assert result.failure == "http_error"


@pytest.mark.parametrize("include_request", [True, False], ids=["paired", "orphan"])
async def test_crosscheck_vendor_extra_info_is_not_a_request(
    socketless_vendor_tab: _SocketlessVendorTab,
    caplog: pytest.LogCaptureFixture,
    include_request: bool,
) -> None:
    tab = socketless_vendor_tab
    caplog.set_level("INFO", logger=context_module.__name__)
    async with observe_login_submission(tab.observation_tab(), 10) as owner:
        owner.arm()
        if include_request:
            await tab.emit(_request_entry("r1", "https://example.invalid/synthetic"))
        extra = {"method": "Network.requestWillBeSentExtraInfo", "params": {"requestId": "r1"}}
        await tab.emit(extra)
        assert (await tab.get_network_logs())[-1] is extra  # vendor really buffers ExtraInfo

    (line,) = _observation_lines(caplog, "buffer crosscheck")
    count = int(include_request)
    expected_top = '[{"count":1,"host":"example.invalid","method":"POST","type":"XHR"}]'
    assert line.endswith(
        f"outcome=compared observer_raw={count} buffer_requests={count} discrepancy=false "
        f"top={expected_top if include_request else '[]'}"
    )
    assert "synthetic" not in line


async def test_crosscheck_vendor_request_missing_from_observer_is_still_a_discrepancy(
    socketless_vendor_tab: _SocketlessVendorTab,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tab = socketless_vendor_tab
    caplog.set_level("INFO", logger=context_module.__name__)
    async with observe_login_submission(tab.observation_tab(), 10) as owner:
        owner.arm()
        await tab.clear_callbacks()
        await tab.emit(_request_entry("r1", "https://example.invalid/synthetic"))

    (line,) = _observation_lines(caplog, "buffer crosscheck")
    assert "outcome=compared observer_raw=0 buffer_requests=1 discrepancy=true " in line


async def test_crosscheck_vendor_extra_info_can_hide_rollover_from_empty_baseline(
    socketless_vendor_tab: _SocketlessVendorTab,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tab = socketless_vendor_tab
    manager = tab._connection_handler._events_handler
    monkeypatch.setattr(manager, "network_logs", deque(maxlen=2))
    monkeypatch.setattr(context_module, "_vendor_network_log_cap", lambda: 2)
    caplog.set_level("INFO", logger=context_module.__name__)
    async with observe_login_submission(tab.observation_tab(), 10) as owner:
        owner.arm()
        await tab.clear_callbacks()
        await tab.emit(_request_entry("evicted", "https://example.invalid/synthetic"))
        for request_id in ("extra1", "extra2"):
            await tab.emit(
                {
                    "method": "Network.requestWillBeSentExtraInfo",
                    "params": {"requestId": request_id},
                }
            )

    (line,) = _observation_lines(caplog, "buffer crosscheck")
    assert "outcome=evicted observer_raw=0 buffer_requests=0 discrepancy=- top=[]" in line


@pytest.mark.parametrize(
    ("let_callback_run", "window_requests"),
    [(True, 0), (True, 1), (False, 1)],
    ids=["setup-only", "with-window-request", "setup-without-yield"],
)
async def test_crosscheck_excludes_requests_during_raw_capture_open(
    socketless_vendor_tab: _SocketlessVendorTab,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    let_callback_run: bool,
    window_requests: int,
) -> None:
    tab = socketless_vendor_tab

    class Capture:
        async def open(self) -> str:
            await tab.emit(
                _request_entry("setup", "https://setup.invalid/synthetic"),
                let_callback_run=let_callback_run,
            )
            return "armed"

        async def close(self) -> RawCaptureSummary:
            return RawCaptureSummary(outcome="armed")

    monkeypatch.setattr(context_module, "open_raw_capture", lambda _tab: Capture())
    caplog.set_level("INFO", logger=context_module.__name__)
    async with observe_login_submission(tab.observation_tab(), 10) as owner:
        # Setup is counted inline regardless of whether the event loop yielded.
        # It belongs neither to this submission nor to the later buffer slice.
        assert owner.observation_telemetry().raw_requests == 1
        assert owner.observation_telemetry().accepted == 0
        await asyncio.sleep(0)
        assert owner.observation_telemetry().raw_requests == 1
        owner.arm()
        if window_requests:
            await tab.emit(_request_entry("in-window", "https://example.invalid/synthetic"))
        assert owner.observation_telemetry().raw_requests == 1 + window_requests

    (line,) = _observation_lines(caplog, "buffer crosscheck")
    assert (
        f"outcome=compared observer_raw={window_requests} buffer_requests={window_requests} "
        "discrepancy=false " in line
    )
    assert "setup.invalid" not in line


@pytest.mark.asyncio
async def test_armed_marker_reports_ownership_axes_and_capture_skip(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A tab without CDP addressing must degrade the wire capture to a token,
    # never fail the observer registration.
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    caplog.set_level("INFO")
    tab = Tab()
    async with observe_login_submission(tab, 10):
        pass
    lines = _observation_lines(caplog, "armed")
    assert len(lines) == 1
    assert "callbacks=4" in lines[0]
    assert "network_owned=true" in lines[0]
    # Card t_4f4bb04c: the debugger ownership axes stay on the marker line as
    # permanent invariant witnesses — the production observer never owns the
    # CDP debugger, so a true value here would mean the contract regressed.
    assert "debugger_owned=false" in lines[0]
    assert "async_stack_owned=false" in lines[0]
    assert "window_seconds=10" in lines[0]
    assert "tz=" in lines[0]
    assert "profile_mode=ephemeral" in lines[0]
    assert "raw_capture=unavailable" in lines[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("env_value", "expected_token"),
    [
        ("dedicated_auto", "dedicated_auto"),
        ("DEDICATED_MANUAL", "dedicated_manual"),
        ("weird value!", "other"),
    ],
)
async def test_armed_marker_records_profile_mode_axis(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    env_value: str,
    expected_token: str,
) -> None:
    # Card item ⑥: the operating host runs dedicated profiles while lab reruns
    # use ephemeral ones; the mode axis must be readable from the marker alone.
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", env_value)
    caplog.set_level("INFO")
    async with observe_login_submission(Tab(), 10):
        pass
    assert any(
        f"profile_mode={expected_token}" in line for line in _observation_lines(caplog, "armed")
    )


@pytest.mark.asyncio
async def test_crosscheck_compares_observer_counters_with_vendor_buffer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    tab = _BufferedTab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "r1",
                    "type": "XHR",
                    "request": {"method": "POST", "url": "https://www.korail.com/opaque"},
                }
            },
        )
        tab.buffer.append(_request_entry("r1", "https://www.korail.com/opaque"))
    lines = _observation_lines(caplog, "buffer crosscheck")
    assert len(lines) == 1
    assert "outcome=compared" in lines[0]
    assert "observer_raw=1" in lines[0]
    assert "buffer_requests=1" in lines[0]
    assert "discrepancy=false" in lines[0]
    # Non-sensitive tokens only: no URL material leaves the observer.
    assert "opaque" not in lines[0]
    assert "www.korail.com" in lines[0]


@pytest.mark.asyncio
async def test_crosscheck_signals_discrepancy_when_counts_diverge(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    tab = _BufferedTab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "r1",
                    "type": "XHR",
                    "request": {"method": "POST", "url": "https://www.korail.com/opaque"},
                }
            },
        )
        # Two wire events arrived, but the owner filter dropped one: the exact
        # contradiction signature the card must expose in a single log line.
        tab.buffer.append(_request_entry("r1", "https://www.korail.com/opaque"))
        tab.buffer.append(_request_entry("r2", "https://cdn.korail.com/bundle.js"))
    line = _observation_lines(caplog, "buffer crosscheck")[0]
    assert "observer_raw=1" in line
    assert "buffer_requests=2" in line
    assert "discrepancy=true" in line


@pytest.mark.asyncio
async def test_crosscheck_reports_evicted_buffer_and_unavailable_fallbacks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    tab = _BufferedTab()
    tab.buffer.extend(
        [_request_entry(f"old{index}", f"https://cdn.korail.com/a{index}.js") for index in range(3)]
    )
    async with observe_login_submission(tab, 10):
        # The bounded vendor deque shrank below the window-start snapshot.
        tab.buffer[:] = tab.buffer[:1]
    assert any(
        "outcome=evicted" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )

    caplog.clear()
    async with observe_login_submission(Tab(), 10):
        pass
    assert any(
        "outcome=unavailable" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )


@pytest.mark.asyncio
async def test_crosscheck_survives_the_vendor_gate_on_the_owned_path(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 1 D2: the operating default path owns the network events
    # (enabled=False at entry) and cleanup disables them before the evidence
    # line runs. The buffer slice must be snapshotted inside the guaranteed
    # cleanup — before the gate flips — or the outcome collapses to
    # read_failed and the contradiction signal dies on the default path.
    caplog.set_level("INFO")
    tab = _VendorGatedBufferedTab()
    async with observe_login_submission(tab, 10) as owner:
        owner.arm()
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    "requestId": "r1",
                    "type": "XHR",
                    "request": {"method": "POST", "url": "https://www.korail.com/opaque"},
                }
            },
        )
        tab.buffer.append(_request_entry("r1", "https://www.korail.com/opaque"))
    lines = _observation_lines(caplog, "buffer crosscheck")
    assert len(lines) == 1
    assert "outcome=compared" in lines[0]
    assert "observer_raw=1" in lines[0]
    assert "buffer_requests=1" in lines[0]
    assert "discrepancy=false" in lines[0]


@pytest.mark.asyncio
async def test_crosscheck_read_failed_survives_the_snapshot_refactor(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Characterization: the read_failed token mapping is preserved — a
    # successful window-start read followed by a failing cleanup-time read.
    caplog.set_level("INFO")

    class FlakyBufferTab(Tab):
        def __init__(self) -> None:
            super().__init__()
            self.buffer: list[dict[str, Any]] = [
                _request_entry("r1", "https://www.korail.com/opaque")
            ]
            self.reads = 0

        async def get_network_logs(self) -> list[dict[str, Any]]:
            self.reads += 1
            if self.reads > 1:
                raise RuntimeError("fixture-sensitive-browser-error")
            return self.buffer

    tab = FlakyBufferTab()
    async with observe_login_submission(tab, 10):
        pass
    assert any(
        "outcome=read_failed" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )


@pytest.mark.asyncio
async def test_buffer_reads_stay_within_the_evidence_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review round 1 D3: BUFFER_READ_TIMEOUT_SECONDS must actually bound the
    # vendor buffer wait. A hung getter degrades the window-start snapshot to
    # "skip" instead of stalling the observation flow; the test-side bound
    # keeps this RED-safe on code without the wiring. Review round 2
    # non-blocking: the outer bound sits strictly between the patched budget
    # (0.05s) and the module default (1.0s), so the test proves the call-time
    # binding — an unpatched default would trip the outer bound first.
    class HangingBufferTab(Tab):
        async def get_network_logs(self) -> list[dict[str, Any]]:
            await asyncio.sleep(30)
            return []

    monkeypatch.setattr(context_module, "BUFFER_READ_TIMEOUT_SECONDS", 0.05, raising=False)
    result = await asyncio.wait_for(
        context_module._network_buffer_baseline(HangingBufferTab()), timeout=0.5
    )
    assert result is None


@pytest.mark.asyncio
async def test_registration_failure_still_leaves_unavailable_crosscheck_without_raw_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    tab = Tab()
    tab.fail_on = 1
    with pytest.raises(BrowserSourceUnavailable):
        async with observe_login_submission(tab, 10):
            pass
    assert any(
        "outcome=unavailable" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )
    assert not _observation_lines(caplog, "raw capture")


@pytest.mark.asyncio
async def test_raw_capture_handle_tokens_flow_into_marker_and_close_lines(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FakeHandle:
        def __init__(self) -> None:
            self.opened = False
            self.closed = False

        async def open(self) -> str:
            self.opened = True
            return "armed"

        async def close(self) -> RawCaptureSummary:
            self.closed = True
            return RawCaptureSummary(
                outcome="armed",
                requests=5,
                official_post=1,
                completed=4,
                latency_max_ms=250,
                buckets=({"type": "XHR", "method": "POST", "host": "www.korail.com", "count": 1},),
                truncated=False,
            )

    handle = FakeHandle()
    monkeypatch.setattr(context_module, "open_raw_capture", lambda _tab: handle)
    caplog.set_level("INFO")
    async with observe_login_submission(Tab(), 10):
        pass
    assert handle.opened is True
    assert handle.closed is True
    assert any("raw_capture=armed" in line for line in _observation_lines(caplog, "armed"))
    raw_lines = _observation_lines(caplog, "raw capture")
    assert len(raw_lines) == 1
    assert "outcome=armed" in raw_lines[0]
    assert "requests=5" in raw_lines[0]
    assert "official_post=1" in raw_lines[0]
    assert "completed=4" in raw_lines[0]
    assert "latency_max_ms=250" in raw_lines[0]
    assert "buckets_truncated=false" in raw_lines[0]
    assert '"host":"www.korail.com"' in raw_lines[0]


# --- card t_f53ba897 review round 2: F1~F3 + non-blocking dispositions -------


@pytest.mark.asyncio
async def test_repeated_cancellation_releases_raw_handle_inside_guaranteed_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 F1 (+ the mandatory cancellation-injection regression):
    # a client abort landing mid-cleanup makes finish_owned_cleanup re-raise
    # the pending cancellation, and the old placement of capture.close()
    # inside _close_instrumentation was skipped wholesale — one private CDP
    # socket and receive task leaked per cancellation. The handle release now
    # lives inside the guaranteed coroutine; the evidence lines stay skippable
    # (guarantees win over lines).
    class ReleaseRecordingHandle:
        def __init__(self) -> None:
            self.opened = False
            self.close_calls = 0

        async def open(self) -> str:
            self.opened = True
            return "armed"

        async def close(self) -> RawCaptureSummary:
            self.close_calls += 1
            return RawCaptureSummary(outcome="armed")

    handle = ReleaseRecordingHandle()
    monkeypatch.setattr(context_module, "open_raw_capture", lambda _tab: handle)
    tab = Tab()
    tab.remove_started = asyncio.Event()
    tab.remove_continue = asyncio.Event()
    entered = asyncio.Event()
    owners: list[Any] = []
    caplog.set_level("INFO")

    async def operation() -> None:
        async with observe_login_submission(tab, 10) as owner:
            owners.append(owner)
            owner.arm()
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(operation())
    await entered.wait()
    task.cancel()  # client abort #1 lands in the window body
    await tab.remove_started.wait()  # guaranteed cleanup runs, gated at removal
    task.cancel()  # client abort #2 lands on the shield await
    await asyncio.sleep(0)
    task.cancel()  # repeated cancellations must not cut the cleanup short
    tab.remove_continue.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Both sides of the guarantee complete under repeated cancellation.
    assert handle.opened is True
    assert handle.close_calls == 1  # RED before the fix: 0 (release skipped)
    assert tab.callbacks == {}
    assert tab.network_events_enabled is False
    assert owners[0].snapshot().state == "failed"
    # The evidence-line skip design is preserved: guarantees win over lines.
    assert not _observation_lines(caplog, "raw capture")
    assert not _observation_lines(caplog, "buffer crosscheck")


@pytest.mark.asyncio
async def test_child_cancelled_buffer_read_demotes_to_read_failed_and_cleanup_completes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 F2: a child-only CancelledError from the vendor getter
    # (a BaseException) punched through the fail-open ``except Exception``
    # boundary, aborted the guaranteed cleanup (callbacks remained, network
    # stayed enabled) and delivered a cancellation nobody had requested to
    # the caller. It must demote to read_failed and let cleanup continue.
    class ChildCancelBufferTab(_BufferedTab):
        def __init__(self) -> None:
            super().__init__()
            self.reads = 0

        async def get_network_logs(self) -> list[dict[str, Any]]:
            self.reads += 1
            if self.reads > 1:
                raise asyncio.CancelledError
            return self.buffer

    tab = ChildCancelBufferTab()
    caplog.set_level("INFO")
    async with observe_login_submission(tab, 10) as owner:  # RED: CancelledError here
        owner.arm()
        await asyncio.sleep(0)
    assert tab.reads == 2
    assert tab.callbacks == {}  # RED: 4 remain (cleanup aborted)
    assert tab.network_events_enabled is False  # RED: still enabled
    assert any(
        "outcome=read_failed" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )


@pytest.mark.asyncio
async def test_child_cancelled_raw_close_stays_inside_the_cleanup_boundary(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 F2 (close side): a child-originated CancelledError from
    # capture.close() must not propagate into the login flow — the raw summary
    # line degrades to a skip while every other cleanup step completes.
    class ChildCancelClosingHandle:
        def __init__(self) -> None:
            self.close_calls = 0

        async def open(self) -> str:
            return "armed"

        async def close(self) -> RawCaptureSummary:
            self.close_calls += 1
            raise asyncio.CancelledError

    handle = ChildCancelClosingHandle()
    monkeypatch.setattr(context_module, "open_raw_capture", lambda _tab: handle)
    tab = Tab()
    caplog.set_level("INFO")
    async with observe_login_submission(tab, 10):  # RED: CancelledError here
        pass
    assert handle.close_calls == 1
    assert tab.callbacks == {}
    assert tab.network_events_enabled is False
    assert not _observation_lines(caplog, "raw capture")  # degraded: line skipped
    assert any(
        "outcome=unavailable" in line for line in _observation_lines(caplog, "buffer crosscheck")
    )


@pytest.mark.asyncio
async def test_crosscheck_saturated_buffer_rollover_is_not_recorded_as_false_match(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 F3: a bounded deque(maxlen=10000) saturated at window
    # start keeps its length while shifting under new events, so the old
    # start/end length comparison read the slice as empty and recorded
    # ``outcome=compared ... discrepancy=false`` exactly when the wire
    # carried requests the observer missed. Length-invariant at the cap: the
    # demotion must fire with no shrinkage to lean on.
    from rail_waitlist.korail_sidecar.pydoll.login_submission import PydollLoginSubmission

    owner = PydollLoginSubmission(10.0)
    box = context_module._BufferSnapshotBox()
    box.logs = [{"placeholder": index} for index in range(10_000)]
    caplog.set_level("INFO")
    await context_module._close_instrumentation(owner, None, 10_000, box, context_module.logger)
    assert len(box.logs) == 10_000  # invariant: no shrinkage to lean on
    lines = _observation_lines(caplog, "buffer crosscheck")
    assert len(lines) == 1
    assert "outcome=evicted" in lines[0]  # RED: outcome=compared
    assert "discrepancy=-" in lines[0]  # RED: discrepancy=false


@pytest.mark.asyncio
async def test_crosscheck_detects_deque_shift_via_non_log_baseline_point(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 F3 (production-grade guard): the first buffered entry
    # object taken at window start is the non-log baseline point — replacing
    # it proves an eviction/shift happened even when both lengths look sane.
    from rail_waitlist.korail_sidecar.pydoll.login_submission import PydollLoginSubmission

    caplog.set_level("INFO")
    first = {"baseline": "start"}
    owner = PydollLoginSubmission(10.0)
    box = context_module._BufferSnapshotBox()
    box.logs = [{"rolled": "over"}, _request_entry("r1", "https://www.korail.com/opaque")]
    await context_module._close_instrumentation(
        owner,
        None,
        1,
        box,
        context_module.logger,
        buffer_start_first=first,
    )
    lines = _observation_lines(caplog, "buffer crosscheck")
    assert len(lines) == 1
    assert "outcome=evicted" in lines[0]
    assert "discrepancy=-" in lines[0]

    # Control: an intact head keeps the comparison alive (the slice sees the
    # one new entry and the frozen observer count agrees).
    caplog.clear()
    intact_owner = PydollLoginSubmission(10.0)
    intact_owner.on_request_will_be_sent(
        {
            "params": {
                "requestId": "r1",
                "type": "XHR",
                "request": {"method": "POST", "url": "https://www.korail.com/opaque"},
            }
        }
    )
    intact_box = context_module._BufferSnapshotBox()
    intact_box.logs = [first, _request_entry("r1", "https://www.korail.com/opaque")]
    await context_module._close_instrumentation(
        intact_owner,
        None,
        1,
        intact_box,
        context_module.logger,
        buffer_start_first=first,
    )
    control = _observation_lines(caplog, "buffer crosscheck")
    assert len(control) == 1
    assert "outcome=compared" in control[0]
    assert "observer_raw=1" in control[0]
    assert "buffer_requests=1" in control[0]
    assert "discrepancy=false" in control[0]


@pytest.mark.asyncio
async def test_crosscheck_freezes_observer_count_at_the_snapshot_point(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 2 non-blocking disposition: a late dispatch landing
    # between the buffer snapshot and callback removal used to inflate the
    # live observer count and fabricate ``discrepancy=true``. The comparison
    # now consumes an observer count frozen at the same synchronous point as
    # the buffer read.
    tab = _BufferedTab()
    tab.remove_started = asyncio.Event()
    tab.remove_continue = asyncio.Event()
    entered = asyncio.Event()
    closing = asyncio.Event()
    owners: list[Any] = []
    caplog.set_level("INFO")

    async def operation() -> None:
        async with observe_login_submission(tab, 10) as owner:
            owners.append(owner)
            owner.arm()
            entered.set()
            await closing.wait()

    task = asyncio.create_task(operation())
    await entered.wait()
    # One consistent wire pair observed during the window.
    await invoke(
        tab.callbacks[1],
        {
            "params": {
                "requestId": "r1",
                "type": "XHR",
                "request": {"method": "POST", "url": "https://www.korail.com/opaque"},
            }
        },
    )
    tab.buffer.append(_request_entry("r1", "https://www.korail.com/opaque"))
    closing.set()  # normal close — cleanup starts
    await tab.remove_started.wait()
    # Late dispatch while the removal is gated: the live counter moves after
    # the slice froze; the crosscheck line must not see it.
    await invoke(
        tab.callbacks[1],
        {
            "params": {
                "requestId": "late",
                "type": "XHR",
                "request": {"method": "POST", "url": "https://www.korail.com/late"},
            }
        },
    )
    tab.remove_continue.set()
    await task
    lines = _observation_lines(caplog, "buffer crosscheck")
    assert len(lines) == 1
    assert "outcome=compared" in lines[0]
    assert "observer_raw=1" in lines[0]  # RED: observer_raw=2 (live count)
    assert "buffer_requests=1" in lines[0]
    assert "discrepancy=false" in lines[0]  # RED: discrepancy=true (false alarm)
