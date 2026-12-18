"""Integration contract for passive submission evidence, with no browser or network."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from test_korail_pydoll_login_input_humanization import (
    _drain_reconnecting_world,
    _reconnecting_world,
    _silent_cdp_handler,
)
from test_korail_pydoll_login_submission_context import (
    _LOGIN_WIRE_BODY,
    Tab,
    _SocketlessVendorTab,
    invoke,
)

from rail_waitlist.korail_sidecar.pydoll import login_submission as submission
from rail_waitlist.korail_sidecar.pydoll import login_submission_context as context
from rail_waitlist.korail_sidecar.pydoll.login_submission_raw_capture import RawCaptureSummary

_MARKER = "KORAIL login submission emission evidence "
_PIN = "https://cdn.korail.com/bundle/bundle.fcfd32491c1f6e0b2541.js"


def _request_times(seconds: float) -> dict[str, float]:
    return {"timestamp": 1_000 + seconds, "wallTime": 1_800_000_000 + seconds}


@pytest.fixture
def emission_clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    clock = Mock(return_value=0.0)
    monkeypatch.setattr(
        submission,
        "time",
        SimpleNamespace(
            monotonic=lambda: _request_times(clock())["timestamp"],
            time=lambda: _request_times(clock())["wallTime"],
        ),
    )
    return clock


@pytest.mark.parametrize(
    ("sender", "source", "column", "wire", "handler", "callsite", "classified"),
    [
        (None, None, 0, 0, "unknown", 0, 0),
        (None, None, 0, 2, "unknown", 0, 0),
        (None, None, 0, None, "unknown", 0, 0),
        ("handleLogin", _PIN, 30620, 1, "observed_in_request_stack", 1, 1),
        ("handleLogin", _PIN, 30054, 1, "observed_in_request_stack", 1, 0),
        ("handleLogin", "https://example.invalid/private", 30620, None, "unknown", 0, 0),
        ("anonymous", _PIN, 30620, 1, "unknown", 1, 1),
    ],
)
async def test_submission_emission_separates_handler_from_request_observations(
    sender: str | None,
    source: str | None,
    column: int,
    wire: int | None,
    handler: str,
    callsite: int,
    classified: int,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    emission_clock: Mock,
) -> None:
    tab = Tab()
    caplog.set_level(logging.INFO)
    capture = (
        None
        if wire is None
        else Mock(
            open=AsyncMock(return_value="armed"),
            close=AsyncMock(return_value=RawCaptureSummary("armed", requests=wire)),
        )
    )
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: capture)
    async with context.observe_login_submission(tab, 10) as owner:
        owner.arm()
        if source is not None:
            emission_clock.return_value = 2.0
            await invoke(
                tab.callbacks[1],
                {
                    "params": {
                        **_request_times(1.0),
                        "requestId": "fixture-private-id",
                        "type": "XHR",
                        "request": {
                            "method": "POST",
                            "url": "https://www.korail.com/fixture-private",
                        },
                        "initiator": {
                            "type": "script",
                            "stack": {
                                "callFrames": [
                                    {
                                        "functionName": sender,
                                        "url": source,
                                        "lineNumber": 2,
                                        "columnNumber": column,
                                    }
                                ]
                            },
                        },
                    },
                },
            )
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith(_MARKER)]
    assert f"handler={handler} " in line
    assert f"pinned_callsite_requests={callsite} " in line
    assert f"classified_submission_requests={classified} " in line
    assert f"capture_requests={wire if wire is not None else '-'}" in line
    assert "fixture-private" not in line
    assert tab.callbacks == {}


async def test_unarmed_observer_does_not_emit_submission_evidence(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    async with context.observe_login_submission(Tab(), 10):
        pass
    assert _MARKER not in caplog.text


def _straddle_tab(monkeypatch: pytest.MonkeyPatch) -> tuple[Tab, asyncio.Event, asyncio.Event]:
    """Hold the async-stack resolution inside ``Debugger.getStackTrace``."""

    tab = Tab()
    entered = asyncio.Event()
    release = asyncio.Event()
    tab.stack_traces["fixture-pre"] = {
        "callFrames": [
            {
                "functionName": "handleLogin",
                "url": _PIN,
                "lineNumber": 2,
                "columnNumber": 30620,
            }
        ]
    }
    real_execute = tab._execute_command

    async def held_execute(command: dict[str, object]) -> object:
        if command.get("method") == "Debugger.getStackTrace":
            entered.set()
            await release.wait()
        return await real_execute(command)

    tab._execute_command = held_execute
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    return tab, entered, release


def _straddle_event(seconds: float) -> dict[str, object]:
    return {
        "params": {
            **_request_times(seconds),
            "requestId": "fixture-pre-arm",
            "type": "XHR",
            "request": {
                "method": "POST",
                "url": "https://www.korail.com/fixture-private",
            },
            "initiator": {
                "type": "script",
                "stack": {
                    "callFrames": [
                        {
                            "functionName": "(anonymous)",
                            "url": _PIN,
                            "lineNumber": 1,
                            "columnNumber": 1,
                        }
                    ],
                    "parentId": {"id": "fixture-pre"},
                },
            },
        }
    }


def _marker_line(caplog: pytest.LogCaptureFixture) -> str:
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith(_MARKER)]
    return line


async def test_pre_arm_callback_is_not_positive_evidence(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, emission_clock: Mock
) -> None:
    # The callback now rejects pre-arm requests before any stack lookup.
    tab, entered, release = _straddle_tab(monkeypatch)
    caplog.set_level(logging.INFO)
    async with context.observe_login_submission(tab, 10) as owner:
        assert tab.callbacks[1](_straddle_event(-2.0)) is None
        assert not owner.observation_telemetry().armed
        owner.arm()
        release.set()
        await asyncio.sleep(0)
        assert not entered.is_set()
        assert owner.observation_telemetry().raw_requests == 1
        assert owner.observation_telemetry().accepted == 0
        assert owner.diagnostics() == ()
        assert owner.snapshot().state == "missing"
    line = _marker_line(caplog)
    # handler=unknown is classification-absent, not proof of non-invocation or of
    # protection intervention (OPERATIONS.md emission-evidence paragraph).
    assert "handler=unknown " in line, line
    assert "verified_handler_requests=0 " in line, line
    assert "pinned_callsite_requests=0 " in line, line
    assert "classified_submission_requests=0 " in line, line
    assert "fixture-private" not in line


async def test_classification_cannot_cross_into_another_arm(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, emission_clock: Mock
) -> None:
    # Card t_4f4bb04c: the old straddle race (a held Debugger.getStackTrace
    # completing after close+arm) cannot exist once the production window stops
    # issuing debugger round-trips. The surviving isolation contract: a request
    # classified in one window never leaks its evidence into the next arm().
    tab, _entered, release = _straddle_tab(monkeypatch)
    caplog.set_level(logging.INFO)
    async with context.observe_login_submission(tab, 10) as owner:
        owner.arm()
        emission_clock.return_value = 2.0
        # Inline classification completes inside the invoking window now; the
        # old hold-gated straddle choreography has no suspension left to race.
        await invoke(tab.callbacks[1], _straddle_event(1.0))
        assert len(owner.diagnostics()) == 1
        owner.close()
        owner.arm()
        release.set()
        assert owner.diagnostics() == ()
        assert owner.snapshot().state == "missing"
    line = _marker_line(caplog)
    assert "handler=unknown " in line
    assert "verified_handler_requests=0 " in line
    assert "pinned_callsite_requests=0 " in line
    assert "classified_submission_requests=0 " in line


@pytest.mark.parametrize("already_enabled", [True, False])
async def test_stack_cleanup_never_reconnects_a_dead_shared_route(
    monkeypatch: pytest.MonkeyPatch, already_enabled: bool
) -> None:
    world = await _reconnecting_world(
        stall_seconds=0.1, reconnect_delay=0.55, answer=lambda _: {"result": {}}
    )
    tab = _SocketlessVendorTab()
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    monkeypatch.setattr(tab, "_network_events_enabled", already_enabled)
    monkeypatch.setattr(tab, "_routing_session_handler", world.handler, raising=False)
    monkeypatch.setattr(tab, "_routing_session_id", "fixture-route", raising=False)
    execute = tab._execute_command
    monkeypatch.setattr(tab, "_execute_command", AsyncMock(return_value={"result": {}}))
    try:
        async with context.observe_login_submission(tab.observation_tab(), 10) as owner:
            owner.arm()
            # The same failed transport carries the domain teardown; card
            # t_4f4bb04c removed the lookup round-trip from this path.
            monkeypatch.setattr(tab, "_execute_command", execute)
            await tab.emit({"method": "Network.requestWillBeSent", **_straddle_event(1.0)})
            await tab.emit(
                {
                    "method": "Network.responseReceived",
                    "params": {
                        "requestId": "fixture-pre-arm",
                        "type": "XHR",
                        "response": {"status": 403, "url": "https://www.korail.com/fixture"},
                    },
                }
            )
            assert owner.snapshot().status == 403
        assert not tab._connection_handler._events_handler._event_callbacks
        assert not world.reader.cancelling() and not world.reconnected
        assert not world.sent and not world.manager._pending_commands
        assert tab.network_events_enabled is already_enabled
    finally:
        await _drain_reconnecting_world(world)
        await world.handler.close()


@pytest.mark.parametrize("silent", [False, True])
async def test_stack_cleanup_on_open_route_preserves_other_commands(
    monkeypatch: pytest.MonkeyPatch, silent: bool
) -> None:
    handler, sent, manager = _silent_cdp_handler()
    tab = _SocketlessVendorTab()
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    monkeypatch.setattr(tab, "_routing_session_handler", handler, raising=False)
    sibling = {"method": "Page.getFrameTree"}
    other = manager.create_command_future(sibling)
    send = handler._ws_connection.send
    closing = False
    release = asyncio.Event()

    async def reply(message: str) -> None:
        await send(message)
        if closing and silent:
            await release.wait()
        manager.resolve_command(sent[-1]["id"], '{"result": {}}')

    handler._ws_connection.send = reply

    async def observe() -> None:
        nonlocal closing
        async with context.observe_login_submission(tab.observation_tab(), 10):
            assert tab.network_events_enabled
            sent.clear()
            closing = True

    task = asyncio.create_task(observe())
    try:
        done, _ = await asyncio.wait({task}, timeout=2)
        assert task in done
        await task
        # Card t_4f4bb04c: the network release is the only teardown command
        # left on the owned route — the debugger releases are gone with the
        # domain, and the sibling registration stays untouched.
        assert [row["method"] for row in sent] == ["Network.disable"]
        assert not tab.network_events_enabled
        assert not tab._connection_handler._events_handler._event_callbacks
        assert manager._pending_commands == {sibling["id"]: other} and not other.done()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        manager.resolve_command(sibling["id"], "ok")


async def test_inline_classification_does_not_hide_early_response(
    monkeypatch: pytest.MonkeyPatch, emission_clock: Mock
) -> None:
    # Card t_4f4bb04c counterpart: the response pair no longer races a
    # suspended stack lookup. A synchronous handleLogin frame pins the callsite
    # inline, so the early 200 completes the row without any debugger
    # round-trip in between.
    tab = Tab()
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    async with context.observe_login_submission(tab, 10) as owner:
        owner.arm()
        emission_clock.return_value = 2.0
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    **_request_times(1.0),
                    "requestId": "fixture-pre-arm",
                    "type": "XHR",
                    "request": {
                        "method": "POST",
                        "url": "https://www.korail.com/fixture-private",
                        "postData": _LOGIN_WIRE_BODY,
                    },
                    "initiator": {
                        "type": "script",
                        "stack": {
                            "callFrames": [
                                {
                                    "functionName": "handleLogin",
                                    "url": _PIN,
                                    "lineNumber": 2,
                                    "columnNumber": 30620,
                                }
                            ]
                        },
                    },
                }
            },
        )
        tab.callbacks[2](
            {
                "params": {
                    "requestId": "fixture-pre-arm",
                    "type": "XHR",
                    "response": {
                        "status": 200,
                        "url": "https://www.korail.com/fixture-private",
                    },
                }
            }
        )
        tab.callbacks[3]({"params": {"requestId": "fixture-pre-arm"}})
        assert owner.snapshot().safe_to_probe
        (row,) = owner.diagnostics()
        assert row.request_role == "login_submission"
        assert row.terminal == "completed" and row.status == 200
        assert owner.group_revision == 1


async def test_control_post_arm_callback_counts_as_positive_evidence(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, emission_clock: Mock
) -> None:
    # Card t_4f4bb04c: positive emission evidence comes from synchronous stack
    # frames alone. The production window issues no Debugger command even while
    # this positive flow runs — RED on the pre-patch line, where setup and
    # teardown debugger commands landed in the same event ledger.
    tab = Tab()
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    caplog.set_level(logging.INFO)
    async with context.observe_login_submission(tab, 10) as owner:
        owner.arm()
        emission_clock.return_value = 2.0
        await invoke(
            tab.callbacks[1],
            {
                "params": {
                    **_request_times(1.0),
                    "requestId": "fixture-post-arm",
                    "type": "XHR",
                    "request": {
                        "method": "POST",
                        "url": "https://www.korail.com/fixture-private",
                    },
                    "initiator": {
                        "type": "script",
                        "stack": {
                            "callFrames": [
                                {
                                    "functionName": "handleLogin",
                                    "url": _PIN,
                                    "lineNumber": 2,
                                    "columnNumber": 30620,
                                }
                            ]
                        },
                    },
                }
            },
        )
    line = _marker_line(caplog)
    assert "handler=observed_in_request_stack " in line, line
    assert "verified_handler_requests=1 " in line, line
    assert "pinned_callsite_requests=1 " in line, line
    assert "classified_submission_requests=1 " in line, line
    assert not any(name.startswith("command:Debugger") for name in tab.events)


@pytest.mark.parametrize(
    ("case", "expected"),
    [("pre-arm", 0), ("post-arm", 1), ("unmeasured", 0), ("clock-disagrees", 0)],
)
async def test_vendor_request_occurrence_controls_emission_evidence(
    case: str,
    expected: int,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    emission_clock: Mock,
) -> None:
    tab = _SocketlessVendorTab()
    monkeypatch.setattr(tab, "_execute_command", AsyncMock(return_value={"result": {}}))
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: None)
    caplog.set_level(logging.INFO)
    event = {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": "fixture-private-id",
            "type": "XHR",
            "request": {"method": "POST", "url": "https://www.korail.com/fixture-private"},
            "initiator": {
                "type": "script",
                "stack": {
                    "callFrames": [
                        {
                            "functionName": "handleLogin",
                            "url": _PIN,
                            "lineNumber": 2,
                            "columnNumber": 30620,
                        }
                    ],
                },
            },
        },
    }
    async with context.observe_login_submission(tab.observation_tab(), 10) as owner:
        if case == "pre-arm":
            event["params"].update(_request_times(-1.0))
            # No suspension between buffering, registration and arm().
            await tab.emit(event, let_callback_run=False)
            assert (await tab.get_network_logs())[-1] is event
            assert owner.observation_telemetry().raw_requests == 1
            assert owner.observation_telemetry().accepted == 0
        owner.arm()
        emission_clock.return_value = 2.0
        if case != "pre-arm":
            if case != "unmeasured":
                event["params"].update(_request_times(1.0))
            if case == "clock-disagrees":
                event["params"]["timestamp"] = _request_times(-1.0)["timestamp"]
            await tab.emit(event, let_callback_run=False)
        await asyncio.sleep(0)
        assert len(await tab.get_network_logs()) == 1  # no replacement or replay
        assert owner.observation_telemetry().raw_requests == 1
        if case == "pre-arm":
            assert owner.observation_telemetry().accepted == 0
            assert owner.diagnostics() == ()
            assert owner.snapshot().state == "missing"
        else:
            assert owner.observation_telemetry().accepted == 1
            (row,) = owner.diagnostics()
            assert row.request_role == "login_submission"
    line = _marker_line(caplog)
    handler = "observed_in_request_stack" if expected else "unknown"
    assert f"handler={handler} " in line, line
    assert f"verified_handler_requests={expected} " in line, line
    assert f"pinned_callsite_requests={expected} " in line, line
    assert f"classified_submission_requests={expected} " in line, line
    assert "fixture-private" not in line
