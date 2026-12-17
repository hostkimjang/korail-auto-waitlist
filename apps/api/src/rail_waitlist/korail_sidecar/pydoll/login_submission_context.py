"""Own temporary CDP listeners for the normal UI's single login submission."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any, Protocol
from urllib.parse import urlsplit

from ..browser_contracts import BrowserSourceUnavailable
from .chromium_lifecycle import finish_owned_cleanup
from .login_observation_cdp import await_with_caller_deadline, execute_observation_command
from .login_submission import PydollLoginSubmission
from .login_submission_pacing import current_submission_purpose
from .login_submission_raw_capture import (
    BUFFER_READ_TIMEOUT_SECONDS,
    MAX_CROSSCHECK_ROWS,
    PydollRawNetworkCapture,
    RawCaptureSummary,
    aggregate_endpoint_buckets,
    log_safe_token,
    open_raw_capture,
)

logger = logging.getLogger(__name__)

# Local CDP only. An unresponsive tab must not hold up a protection verdict
# or caller cancellation for the vendor's 60s timeout per release command.
_DOMAIN_RELEASE_SECONDS = 0.25


class LoginSubmissionObservationTab(Protocol):
    @property
    def network_events_enabled(self) -> bool: ...

    async def enable_network_events(self) -> object: ...

    async def disable_network_events(self) -> object: ...

    async def on(
        self,
        event: object,
        callback: Callable[[dict[str, Any]], object],
    ) -> int: ...

    async def remove_callback(self, callback_id: int) -> object: ...

    async def _execute_command(self, command: dict[str, object]) -> object: ...


class LoginSubmissionWarningLogger(Protocol):
    def warning(self, message: str) -> None: ...


def _submission_events() -> tuple[object, object, object, object]:
    # Importing the API or inspecting its contracts must not require Pydoll.
    from pydoll.protocol.network.events import NetworkEvent

    return (
        NetworkEvent.REQUEST_WILL_BE_SENT,
        NetworkEvent.RESPONSE_RECEIVED,
        NetworkEvent.LOADING_FINISHED,
        NetworkEvent.LOADING_FAILED,
    )


def _command_succeeded(response: object) -> bool:
    return isinstance(response, Mapping) and isinstance(response.get("result"), Mapping)


def _task_is_cancelling() -> bool:
    """True when the running task itself was handed a cancellation request.

    Review round 2 F2: ``asyncio.CancelledError`` is a ``BaseException``, so
    the fail-open ``except Exception`` boundaries cannot see it. The Python
    3.12 cancellation counter separates a genuine cancellation of this task
    (which must keep propagating to its caller) from a child-only
    cancellation raised inside an awaited call (which must demote and never
    abort the guaranteed cleanup).
    """

    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def _require_command(
    tab: LoginSubmissionObservationTab,
    method: str,
    params: dict[str, object] | None = None,
    *,
    budget_seconds: float | None = None,
) -> None:
    command: dict[str, object] = {"method": method}
    if params is not None:
        command["params"] = params
    response = await execute_observation_command(tab, command, budget_seconds=budget_seconds)
    if not _command_succeeded(response):
        raise RuntimeError("login observation command failed")


async def _release_owned_network(tab: LoginSubmissionObservationTab) -> None:
    # Pydoll 2.23.1's disable_network_events hides the command id, then flips
    # this local flag. Keep the command cancellable and restore the pre-window
    # gate even on disconnect, so the next owner must explicitly enable it.
    if hasattr(tab, "_network_events_enabled"):
        try:
            await _require_command(tab, "Network.disable", budget_seconds=_DOMAIN_RELEASE_SECONDS)
        finally:
            setattr(tab, "_network_events_enabled", False)
    else:
        await await_with_caller_deadline(tab.disable_network_events(), _DOMAIN_RELEASE_SECONDS)


def _stack_trace_id(value: object) -> dict[str, str] | None:
    if not isinstance(value, Mapping) or not set(value) <= {"id", "debuggerId"}:
        return None
    identifier = value.get("id")
    debugger_id = value.get("debuggerId")
    if (
        not isinstance(identifier, str)
        or not 0 < len(identifier) <= 256
        or any(ord(char) < 33 or ord(char) > 126 for char in identifier)
        or (
            debugger_id is not None
            and (
                not isinstance(debugger_id, str)
                or not 0 < len(debugger_id) <= 256
                or any(ord(char) < 33 or ord(char) > 126 for char in debugger_id)
            )
        )
    ):
        return None
    result = {"id": identifier}
    if isinstance(debugger_id, str):
        result["debuggerId"] = debugger_id
    return result


def _has_async_parent(stack: object) -> bool:
    seen: set[int] = set()
    for _ in range(8):
        if not isinstance(stack, Mapping) or id(stack) in seen:
            return False
        seen.add(id(stack))
        if stack.get("parentId") is not None:
            return True
        stack = stack.get("parent")
        if stack is None:
            return False
    return False


def _official_request_stack(event: object) -> Mapping[str, object] | None:
    if not isinstance(event, Mapping):
        return None
    params = event.get("params")
    if not isinstance(params, Mapping) or params.get("type") not in {"XHR", "Fetch"}:
        return None
    request = params.get("request")
    initiator = params.get("initiator")
    if not isinstance(request, Mapping) or not isinstance(initiator, Mapping):
        return None
    if request.get("method") not in {"GET", "POST"}:
        return None
    url = request.get("url")
    if not isinstance(url, str) or len(url) > 16384 or any(ord(char) < 33 for char in url):
        return None
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "www.korail.com"
            or parsed.port not in {None, 443}
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
    except ValueError:
        return None
    stack = initiator.get("stack")
    return stack if isinstance(stack, Mapping) and _has_async_parent(stack) else None


async def _materialize_async_stack(
    tab: LoginSubmissionObservationTab,
    stack: Mapping[str, object],
) -> dict[str, object] | None:
    """Resolve opaque async parents without retaining IDs or request material."""

    levels: list[list[object]] = []
    current: object = stack
    seen: set[int] = set()
    for _ in range(8):
        if not isinstance(current, Mapping) or id(current) in seen:
            return None
        seen.add(id(current))
        frames = current.get("callFrames")
        if not isinstance(frames, list):
            return None
        levels.append(frames)
        parent = current.get("parent")
        parent_id = current.get("parentId")
        if parent is not None and parent_id is not None:
            return None
        if parent is not None:
            current = parent
            continue
        if parent_id is None:
            materialized: dict[str, object] | None = None
            for level in reversed(levels):
                node: dict[str, object] = {"callFrames": level}
                if materialized is not None:
                    node["parent"] = materialized
                materialized = node
            return materialized
        identifier = _stack_trace_id(parent_id)
        if identifier is None:
            return None
        # Match Tab's 60s command limit without extending the observation window.
        # Budget mode isolates reconnect cancellation from the resolver that
        # cleanup joins, and reclaims only this command on its routed handler.
        response = await execute_observation_command(
            tab,
            {"method": "Debugger.getStackTrace", "params": {"stackTraceId": identifier}},
            budget_seconds=60.0,
        )
        result = response.get("result") if isinstance(response, Mapping) else None
        current = result.get("stackTrace") if isinstance(result, Mapping) else None
    return None


async def _resolve_async_initiator(
    tab: LoginSubmissionObservationTab,
    event: dict[str, Any],
    event_logger: LoginSubmissionWarningLogger,
) -> dict[str, Any]:
    stack = _official_request_stack(event)
    if stack is None:
        return event
    params = event["params"]
    initiator = params["initiator"]
    resolved = await _resolve_stack(tab, initiator, stack, event_logger)
    if resolved is initiator:
        return event
    return {**event, "params": {**params, "initiator": resolved}}


async def _resolve_stack(
    tab: LoginSubmissionObservationTab,
    initiator: Mapping[str, object],
    stack: Mapping[str, object],
    event_logger: LoginSubmissionWarningLogger,
) -> Mapping[str, object]:
    try:
        materialized = await _materialize_async_stack(tab, stack)
    except Exception:  # noqa: BLE001 -- diagnostic enrichment remains fail-closed.
        materialized = None
    if materialized is None:
        event_logger.warning("KORAIL login observation async stack resolution unavailable")
        return initiator
    return {"type": initiator.get("type"), "stack": materialized}


async def _cleanup_observation(
    tab: LoginSubmissionObservationTab,
    owner: PydollLoginSubmission,
    callback_ids: list[int],
    network_events_owned: bool,
    async_stack_owned: bool,
    debugger_owned: bool,
    event_logger: LoginSubmissionWarningLogger,
    buffer_snapshot: _BufferSnapshotBox | None = None,
    crosscheck_count: Callable[[], int] | None = None,
    capture: PydollRawNetworkCapture | None = None,
    raw_close_box: _RawCaptureCloseBox | None = None,
    resolutions: set[asyncio.Task[None]] | None = None,
) -> None:
    owner.close()
    if resolutions:
        for task in resolutions:
            task.cancel()
        await asyncio.gather(*resolutions, return_exceptions=True)
    if buffer_snapshot is not None:
        # Snapshot before teardown flips the vendor gate. Freeze the callback
        # count at this same boundary, not after the awaits for cleanup.
        await _snapshot_network_buffer(tab, buffer_snapshot)
        if crosscheck_count is not None:
            buffer_snapshot.observer_raw = crosscheck_count()
    if capture is not None and raw_close_box is not None:
        # Review round 2 F1: the ONLY release point of the private CDP
        # handler. It lives inside this guaranteed coroutine so the
        # re-raised cancellation of finish_owned_cleanup can no longer skip
        # it (one leaked socket and receive task per cancellation); the
        # summary is parked for the evidence line that runs afterwards. A
        # child-only cancellation demotes like every other step here, while
        # a genuine cancellation of this task still propagates.
        try:
            raw_close_box.summary = await capture.close()
        except asyncio.CancelledError:
            if _task_is_cancelling():
                raise
            raw_close_box.close_failed = True
        except Exception:  # noqa: BLE001 -- never expose browser error details.
            raw_close_box.close_failed = True
    # The original tab remains the resource owner even if the browser rotates.
    for callback_id in callback_ids:
        try:
            await tab.remove_callback(callback_id)
        except Exception:  # noqa: BLE001 -- never expose browser error details.
            event_logger.warning("KORAIL login observation callback cleanup failed")
    if async_stack_owned:
        try:
            await _require_command(
                tab,
                "Debugger.setAsyncCallStackDepth",
                {"maxDepth": 0},
                budget_seconds=_DOMAIN_RELEASE_SECONDS,
            )
        except Exception:  # noqa: BLE001 -- never expose browser error details.
            event_logger.warning("KORAIL login observation async stack cleanup failed")
    if debugger_owned:
        try:
            await _require_command(tab, "Debugger.disable", budget_seconds=_DOMAIN_RELEASE_SECONDS)
        except Exception:  # noqa: BLE001 -- preserve cleanup of every owned resource.
            event_logger.warning("KORAIL login observation debugger cleanup failed")
    if network_events_owned:
        try:
            await _release_owned_network(tab)
        except Exception:  # noqa: BLE001 -- preserve cleanup of every registered listener.
            event_logger.warning("KORAIL login observation network cleanup failed")


_PROFILE_MODE_TOKENS = frozenset({"ephemeral", "dedicated_auto", "dedicated_manual"})


def _execution_axis_labels() -> tuple[str, str]:
    """Return the sanitized (tz, profile-mode) axis pair for one attempt.

    Card t_f53ba897 item ⑥: the contradiction axis between the operating host
    (Asia/Seoul, dedicated profile) and lab reproductions (UTC, ephemeral).
    Both labels come from this process' own environment; only whitelisted or
    printable tokens are ever logged, never raw values.
    """

    tz_value = time.tzname[0] if time.tzname else ""
    raw_mode = os.environ.get("KORAIL_BROWSER_PROFILE_MODE", "")
    mode = raw_mode.strip().lower()
    if not mode:
        # Mirrors browser_profile_mode_setting()'s default without taking a
        # lifecycle-owner import edge just to read a log label.
        profile_token = "ephemeral"
    elif mode in _PROFILE_MODE_TOKENS:
        profile_token = mode
    else:
        profile_token = "other"
    return log_safe_token(tz_value, 16), profile_token


def _log_info(event_logger: object, message: str, *args: object) -> None:
    """Emit one INFO observation line when the injected logger supports it.

    The observer's contract type only promises ``warning``; the composition
    root passes a real logging Logger. Probing for ``info`` keeps warning-only
    fakes valid instead of failing an evidence line.
    """

    info = getattr(event_logger, "info", None)
    if callable(info):
        info(message, *args)


class _BufferSnapshotBox:
    """State slot for the closing cross-check: untouched/read/failed.

    Created only when the window-start length is known. The guaranteed
    cleanup coroutine fills it before any teardown step can flip the vendor
    gate (review round 1 D2: pydoll's ``get_network_logs`` raises
    ``NetworkEventsNotEnabled`` once network events are disabled), and the
    evidence line consumes it after the cleanup guarantees returned.
    """

    __slots__ = ("first", "logs", "observer_raw", "read_failed")

    def __init__(self) -> None:
        self.logs: list[object] | None = None
        self.read_failed = False
        # Review round 2 F3: the first buffered entry object is the non-log
        # baseline point — a bounded-deque rollover replaces it even when
        # the start/end length comparison cannot see the shift.
        self.first: object | None = None
        # Callback entries in the buffer slice's comparison interval, frozen
        # at the closing snapshot (separate from the window telemetry total).
        self.observer_raw: int | None = None


class _RawCaptureCloseBox:
    """Two-state slot for the raw capture close result (review round 2 F1).

    The private handler is released inside the guaranteed cleanup coroutine
    and the summary is parked here for the evidence line that runs after the
    guarantees — so a re-raised cancellation costs the line, never the
    socket. ``close_failed`` skips the raw line exactly like the old in-line
    failure path did.
    """

    __slots__ = ("close_failed", "summary")

    def __init__(self) -> None:
        self.summary: RawCaptureSummary | None = None
        self.close_failed = False


async def _snapshot_network_buffer(
    tab: LoginSubmissionObservationTab, box: _BufferSnapshotBox
) -> None:
    """Fill ``box`` from the vendor buffer within the bounded evidence budget.

    Review round 1 D3 wires ``BUFFER_READ_TIMEOUT_SECONDS`` here so neither
    the window-start snapshot nor the closing snapshot can stall the
    observation flow: a missing getter or a non-list payload leaves the box
    untouched (outcome=unavailable), while an exception or a budget timeout
    marks ``read_failed``. The list is copied because the vendor buffer keeps
    mutating after the read returns. Review round 2 F2 extends the boundary:
    a child-only ``CancelledError`` (a ``BaseException``) from the getter
    demotes to ``read_failed`` so the guaranteed cleanup continues, while a
    genuine cancellation of this task still propagates.
    """

    getter = getattr(tab, "get_network_logs", None)
    if not callable(getter):
        return
    try:
        logs = await asyncio.wait_for(getter(), timeout=BUFFER_READ_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        if _task_is_cancelling():
            raise
        box.read_failed = True
        return
    except Exception:  # noqa: BLE001 -- an unreadable buffer is a token too.
        box.read_failed = True
        return
    if isinstance(logs, list):
        box.logs = list(logs)
        box.first = logs[0] if logs else None


async def _network_buffer_baseline(
    tab: LoginSubmissionObservationTab,
) -> _BufferSnapshotBox | None:
    """Snapshot the vendor buffer at window start; None skips the cross-check.

    The returned box also carries the non-log baseline point (``first``)
    that review round 2 F3 needs to detect a bounded-deque rollover.
    """

    box = _BufferSnapshotBox()
    await _snapshot_network_buffer(tab, box)
    if box.read_failed or box.logs is None:
        return None
    return box


def _vendor_network_log_cap() -> int | None:
    """Resolve the locked vendor deque cap; None disables the saturation guard.

    The import stays function-local so importing this module never requires
    pydoll (review round 2 F3; the no-pydoll import contract is pinned by the
    test-suite).
    """

    try:
        from pydoll.connection.managers.events_manager import MAX_NETWORK_LOGS

        if (
            isinstance(MAX_NETWORK_LOGS, int)
            and not isinstance(MAX_NETWORK_LOGS, bool)
            and MAX_NETWORK_LOGS > 0
        ):
            return MAX_NETWORK_LOGS
    except Exception:  # noqa: BLE001 -- an unknown cap simply disables the guard.
        pass
    return None


def _buffer_boundary_unreliable(
    buffer_start: int,
    logs: list[object],
    buffer_start_first: object | None,
) -> bool:
    """True when deque rollover makes the length-slice comparison unsound.

    Review round 2 F3: a bounded ``deque(maxlen=N)`` that starts saturated
    keeps its length while shifting under new events, so
    ``len(end) >= len(start)`` proves nothing — the slice can read empty
    and record a false match exactly when the wire carried requests the
    observer missed. Two independent guards demote the comparison instead:

    * the non-log baseline point — the first buffered entry object from the
      window-start snapshot; a deque shift replaces it even when lengths lie;
    * saturation against the vendor cap — guard a full baseline, and a full
      closing buffer if the baseline was empty and left no head to check.
    """

    if buffer_start_first is not None and (not logs or logs[0] is not buffer_start_first):
        return True
    cap = _vendor_network_log_cap()
    return cap is not None and (buffer_start >= cap or (buffer_start == 0 and len(logs) >= cap))


async def _close_instrumentation(
    owner: PydollLoginSubmission,
    raw_close_box: _RawCaptureCloseBox | None,
    buffer_start: int | None,
    buffer_snapshot: _BufferSnapshotBox | None,
    event_logger: LoginSubmissionWarningLogger,
    *,
    buffer_start_first: object | None = None,
) -> None:
    """Log the two closing evidence lines after guaranteed cleanup; never raises.

    Runs only after ``finish_owned_cleanup`` returned, so listener removal,
    ``owner.close()`` and the raw handle release (review round 2 F1 — the
    release itself lives inside the guaranteed coroutine) already happened.
    The buffer side is the snapshot taken inside the cleanup before the
    vendor gate could close; every failure degrades to a token on the line
    itself (fail-open).
    """

    try:
        if raw_close_box is not None and not raw_close_box.close_failed:
            summary = raw_close_box.summary
            if summary is not None:
                _log_info(
                    event_logger,
                    "KORAIL login observation raw capture outcome=%s requests=%d "
                    "official_post=%d completed=%d latency_max_ms=%s buckets=%s "
                    "buckets_truncated=%s",
                    summary.outcome,
                    summary.requests,
                    summary.official_post,
                    summary.completed,
                    "-" if summary.latency_max_ms is None else str(summary.latency_max_ms),
                    json.dumps(
                        [dict(row) for row in summary.buckets],
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    str(summary.truncated).lower(),
                )
        telemetry = owner.observation_telemetry()
        observer_raw = telemetry.raw_requests
        if buffer_snapshot is not None and buffer_snapshot.observer_raw is not None:
            # Review round 2 non-blocking: the cross-check consumes the
            # observer count frozen at the snapshot point, not the live
            # counter that late dispatches can still move.
            observer_raw = buffer_snapshot.observer_raw
        outcome = "unavailable"
        buffer_requests = 0
        top_rows = "[]"
        discrepancy = "-"
        if buffer_start is not None and buffer_snapshot is not None:
            if buffer_snapshot.read_failed:
                outcome = "read_failed"
            elif buffer_snapshot.logs is not None:
                logs = buffer_snapshot.logs
                if len(logs) < buffer_start:
                    # The bounded vendor deque evicted older entries.
                    outcome = "evicted"
                elif _buffer_boundary_unreliable(buffer_start, logs, buffer_start_first):
                    # Review round 2 F3: rollover or start saturation makes
                    # the slice unsound — demote instead of recording a
                    # false match.
                    outcome = "evicted"
                else:
                    outcome = "compared"
                    total, rows, _truncated = aggregate_endpoint_buckets(
                        logs[buffer_start:],
                        max_rows=MAX_CROSSCHECK_ROWS,
                    )
                    buffer_requests = total
                    top_rows = json.dumps(
                        [dict(row) for row in rows],
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    # A small tail skew at close time is expected (the buffer
                    # appends before callbacks run and the snapshot precedes
                    # the teardown); the signal is dispatch death, i.e.
                    # buffer>0 vs observer==0.
                    discrepancy = str(total != observer_raw).lower()
        _log_info(
            event_logger,
            "KORAIL login observation buffer crosscheck outcome=%s observer_raw=%d "
            "buffer_requests=%d discrepancy=%s top=%s",
            outcome,
            observer_raw,
            buffer_requests,
            discrepancy,
            top_rows,
        )
    except Exception:  # noqa: BLE001 -- instrumentation never changes the verdict.
        pass


def _log_emission_evidence(
    owner: PydollLoginSubmission,
    raw_close_box: _RawCaptureCloseBox | None,
    event_logger: LoginSubmissionWarningLogger,
) -> None:
    try:
        if not owner.observation_telemetry().armed:
            return
        evidence = owner.emission_evidence()
        summary = (
            raw_close_box.summary
            if raw_close_box is not None and not raw_close_box.close_failed
            else None
        )
        # handler= is an observation-classification marker only: "unknown" means no
        # verified handler request was seen inside the armed window. It is NOT proof
        # that the handler never ran, nor evidence of site protection intervention
        # or a missed click — an invoked handler with zero requests reads the same.
        # Scope decision 2026-12-16 (lead, t_8f4c8c13): this marker records observed
        # requests only; distinguishing those cases is out of scope here.
        # Semantics contract: docs/OPERATIONS.md emission-evidence paragraph.
        _log_info(
            event_logger,
            "KORAIL login submission emission evidence flow=%s handler=%s "
            "verified_handler_requests=%d pinned_callsite_requests=%d "
            "classified_submission_requests=%d capture_requests=%s",
            current_submission_purpose(),
            "observed_in_request_stack" if evidence.verified_handler_requests else "unknown",
            evidence.verified_handler_requests,
            evidence.pinned_callsite_requests,
            evidence.classified_submission_requests,
            summary.requests if summary is not None and summary.outcome == "armed" else "-",
        )
    except Exception:  # noqa: BLE001 -- a lost marker cannot mask the login outcome.
        pass


@asynccontextmanager
async def observe_login_submission(
    tab: LoginSubmissionObservationTab,
    timeout_seconds: float,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    event_logger: LoginSubmissionWarningLogger = logger,
) -> AsyncIterator[PydollLoginSubmission]:
    """Attach an unarmed observer and release its listeners on every exit path."""

    owner = PydollLoginSubmission(timeout_seconds, monotonic=monotonic)
    callback_ids: list[int] = []
    network_events_owned = False
    debugger_owned = False
    async_stack_owned = False
    capture: PydollRawNetworkCapture | None = None
    buffer_start: int | None = None
    buffer_start_first: object | None = None
    baseline_entry_ids: set[int] = set()
    resolutions: set[asyncio.Task[None]] = set()
    crosscheck_requests = 0
    try:
        try:
            events = _submission_events()
            if not tab.network_events_enabled:
                # Own possible partial enablement too; the prior disabled state is known.
                network_events_owned = True
                await tab.enable_network_events()
            # CDP exposes Network.Initiator.stack only with the Debugger domain
            # enabled. Async parents preserve the public callApi site through the
            # official protection wrapper without reading request values.
            debugger_owned = True
            await _require_command(tab, "Debugger.enable")
            async_stack_owned = True
            await _require_command(
                tab,
                "Debugger.setAsyncCallStackDepth",
                {"maxDepth": 16},
            )

            async def resolve(
                pending: tuple[int, int],
                initiator: Mapping[str, object],
                stack: Mapping[str, object],
                emission_epoch: int | None,
            ) -> None:
                resolved = await _resolve_stack(tab, initiator, stack, event_logger)
                owner.resolve_initiator(pending, resolved, emission_epoch)

            def request_callback(event: dict[str, Any]) -> asyncio.Task[None] | None:
                nonlocal crosscheck_requests
                if buffer_start is not None and id(event) not in baseline_entry_ids:
                    crosscheck_requests += 1
                # Tab.on schedules coroutine callbacks but runs sync callbacks inline.
                # Register before the next message can deliver a response or 403/429.
                emission_epoch = owner.emission_window_for_request(event)
                stack = _official_request_stack(event)
                pending = owner.on_request_will_be_sent(
                    event, armed_window_epoch=emission_epoch, defer_initiator=stack is not None
                )
                if pending is None or stack is None:
                    return None
                # Never send a debugger command on the socket reader task. No request
                # body or headers are needed to classify the initiator.
                task = asyncio.create_task(
                    resolve(pending, event["params"]["initiator"], stack, emission_epoch)
                )
                resolutions.add(task)
                return task

            callbacks = (
                request_callback,
                owner.on_response_received,
                owner.on_loading_finished,
                owner.on_loading_failed,
            )
            for event, callback in zip(events, callbacks, strict=True):
                callback_ids.append(await tab.on(event, callback))
            # Parallel wire capture and buffer cross-check are evidence only.
            # Neither changes listener ownership or the login verdict.
            try:
                capture = open_raw_capture(tab)
                raw_capture_token = "unavailable" if capture is None else await capture.open()
                tz_token, profile_token = _execution_axis_labels()
                _log_info(
                    event_logger,
                    "KORAIL login observation armed callbacks=%d network_owned=%s "
                    "debugger_owned=%s async_stack_owned=%s window_seconds=%.3g "
                    "tz=%s profile_mode=%s raw_capture=%s",
                    len(callback_ids),
                    str(network_events_owned).lower(),
                    str(debugger_owned).lower(),
                    str(async_stack_owned).lower(),
                    timeout_seconds,
                    tz_token,
                    profile_token,
                    raw_capture_token,
                )
                baseline = await _network_buffer_baseline(tab)
                if baseline is not None and baseline.logs is not None:
                    # Pydoll buffers the dict before delivering the callback.
                    # A pre-baseline dict can reach the callback later; don't
                    # count it against the post-baseline slice. The deque keeps
                    # the entries alive as long as the rollover guard allows a
                    # comparison; the observer needn't retain their payloads.
                    baseline_entry_ids = {id(entry) for entry in baseline.logs}
                    buffer_start_first = baseline.first
                    buffer_start = len(baseline.logs)
                del baseline
            except Exception:  # noqa: BLE001 -- a lost marker must not break the observer.
                pass
        except Exception:
            raise BrowserSourceUnavailable("login_response") from None
        yield owner
    finally:
        # The cross-check box exists only when the window-start length is
        # known; the guaranteed cleanup fills it before the vendor gate can
        # close, and the evidence lines consume it afterwards. The raw close
        # box exists only when a capture handle did — its release runs
        # inside the guaranteed cleanup below (review round 2 F1).
        buffer_snapshot = _BufferSnapshotBox() if buffer_start is not None else None
        raw_close_box = _RawCaptureCloseBox() if capture is not None else None
        await finish_owned_cleanup(
            _cleanup_observation(
                tab,
                owner,
                callback_ids,
                network_events_owned,
                async_stack_owned,
                debugger_owned,
                event_logger,
                buffer_snapshot=buffer_snapshot,
                crosscheck_count=lambda: crosscheck_requests,
                capture=capture,
                raw_close_box=raw_close_box,
                resolutions=resolutions,
            )
        )
        # Evidence lines run only after the cleanup guarantees returned; a
        # re-raised cancellation skips them on purpose (guarantees win). The
        # skip now costs evidence lines only — the private handler was
        # already released inside the guaranteed coroutine (review round 2 F1).
        await _close_instrumentation(
            owner,
            raw_close_box,
            buffer_start,
            buffer_snapshot,
            event_logger,
            buffer_start_first=buffer_start_first,
        )
        _log_emission_evidence(owner, raw_close_box, event_logger)
