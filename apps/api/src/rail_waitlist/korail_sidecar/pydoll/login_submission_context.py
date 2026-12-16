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
from .login_submission import PydollLoginSubmission
from .login_submission_raw_capture import (
    BUFFER_READ_TIMEOUT_SECONDS,
    MAX_CROSSCHECK_ROWS,
    PydollRawNetworkCapture,
    aggregate_endpoint_buckets,
    log_safe_token,
    open_raw_capture,
)

logger = logging.getLogger(__name__)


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


async def _require_command(
    tab: LoginSubmissionObservationTab,
    method: str,
    params: dict[str, object] | None = None,
) -> None:
    command: dict[str, object] = {"method": method}
    if params is not None:
        command["params"] = params
    if not _command_succeeded(await tab._execute_command(command)):
        raise RuntimeError("login observation command failed")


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
        response = await tab._execute_command(
            {"method": "Debugger.getStackTrace", "params": {"stackTraceId": identifier}}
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
    try:
        materialized = await _materialize_async_stack(tab, stack)
    except Exception:  # noqa: BLE001 -- diagnostic enrichment remains fail-closed.
        materialized = None
    if materialized is None:
        event_logger.warning("KORAIL login observation async stack resolution unavailable")
        return event
    params = event.get("params")
    assert isinstance(params, Mapping)
    initiator = params.get("initiator")
    assert isinstance(initiator, Mapping)
    resolved_initiator = dict(initiator)
    resolved_initiator["stack"] = materialized
    resolved_params = dict(params)
    resolved_params["initiator"] = resolved_initiator
    resolved_event = dict(event)
    resolved_event["params"] = resolved_params
    return resolved_event


async def _cleanup_observation(
    tab: LoginSubmissionObservationTab,
    owner: PydollLoginSubmission,
    callback_ids: list[int],
    network_events_owned: bool,
    async_stack_owned: bool,
    debugger_owned: bool,
    event_logger: LoginSubmissionWarningLogger,
    buffer_snapshot: _BufferSnapshotBox | None = None,
) -> None:
    owner.close()
    if buffer_snapshot is not None:
        # Review round 1 D2: the cross-check slice is taken here — after the
        # counters froze but before any teardown step can flip the vendor
        # gate — and the bounded read keeps the cleanup guarantee intact.
        await _snapshot_network_buffer(tab, buffer_snapshot)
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
            )
        except Exception:  # noqa: BLE001 -- never expose browser error details.
            event_logger.warning("KORAIL login observation async stack cleanup failed")
    if debugger_owned:
        try:
            await _require_command(tab, "Debugger.disable")
        except Exception:  # noqa: BLE001 -- preserve cleanup of every owned resource.
            event_logger.warning("KORAIL login observation debugger cleanup failed")
    if network_events_owned:
        try:
            await tab.disable_network_events()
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
    """Three-state slot for the closing cross-check: untouched/read/failed.

    Created only when the window-start length is known. The guaranteed
    cleanup coroutine fills it before any teardown step can flip the vendor
    gate (review round 1 D2: pydoll's ``get_network_logs`` raises
    ``NetworkEventsNotEnabled`` once network events are disabled), and the
    evidence line consumes it after the cleanup guarantees returned.
    """

    __slots__ = ("logs", "read_failed")

    def __init__(self) -> None:
        self.logs: list[object] | None = None
        self.read_failed = False


async def _snapshot_network_buffer(
    tab: LoginSubmissionObservationTab, box: _BufferSnapshotBox
) -> None:
    """Fill ``box`` from the vendor buffer within the bounded evidence budget.

    Review round 1 D3 wires ``BUFFER_READ_TIMEOUT_SECONDS`` here so neither
    the window-start snapshot nor the closing snapshot can stall the
    observation flow: a missing getter or a non-list payload leaves the box
    untouched (outcome=unavailable), while an exception or a budget timeout
    marks ``read_failed``. The list is copied because the vendor buffer keeps
    mutating after the read returns.
    """

    getter = getattr(tab, "get_network_logs", None)
    if not callable(getter):
        return
    try:
        logs = await asyncio.wait_for(getter(), timeout=BUFFER_READ_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 -- an unreadable buffer is a token too.
        box.read_failed = True
        return
    if isinstance(logs, list):
        box.logs = list(logs)


async def _read_network_buffer_start(tab: LoginSubmissionObservationTab) -> int | None:
    """Snapshot the pydoll request-buffer length at window start; None skips it."""

    box = _BufferSnapshotBox()
    await _snapshot_network_buffer(tab, box)
    if box.read_failed or box.logs is None:
        return None
    return len(box.logs)


async def _close_instrumentation(
    owner: PydollLoginSubmission,
    capture: PydollRawNetworkCapture | None,
    buffer_start: int | None,
    buffer_snapshot: _BufferSnapshotBox | None,
    event_logger: LoginSubmissionWarningLogger,
) -> None:
    """Log the two closing evidence lines after guaranteed cleanup; never raises.

    Runs only after ``finish_owned_cleanup`` returned, so listener removal and
    ``owner.close()`` already froze the counters. The buffer side is the
    snapshot taken inside the cleanup before the vendor gate could close;
    every failure degrades to a token on the line itself (fail-open).
    """

    try:
        if capture is not None:
            try:
                summary = await capture.close()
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
            except Exception:  # noqa: BLE001 -- the raw summary is optional evidence.
                pass
        telemetry = owner.observation_telemetry()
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
                    discrepancy = str(total != telemetry.raw_requests).lower()
        _log_info(
            event_logger,
            "KORAIL login observation buffer crosscheck outcome=%s observer_raw=%d "
            "buffer_requests=%d discrepancy=%s top=%s",
            outcome,
            telemetry.raw_requests,
            buffer_requests,
            discrepancy,
            top_rows,
        )
    except Exception:  # noqa: BLE001 -- instrumentation never changes the verdict.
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

            async def request_callback(event: dict[str, Any]) -> None:
                owner.on_request_will_be_sent(
                    await _resolve_async_initiator(tab, event, event_logger)
                )

            callbacks = (
                request_callback,
                owner.on_response_received,
                owner.on_loading_finished,
                owner.on_loading_failed,
            )
            for event, callback in zip(events, callbacks, strict=True):
                callback_ids.append(await tab.on(event, callback))
            # Card t_f53ba897 instrumentation: open the unfiltered wire counter
            # beside the owner observer, snapshot the vendor buffer start, then
            # leave one armed marker. All three fail open and none can change
            # the login verdict or the registration guarantees above.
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
                buffer_start = await _read_network_buffer_start(tab)
            except Exception:  # noqa: BLE001 -- a lost marker must not break the observer.
                pass
        except Exception:
            raise BrowserSourceUnavailable("login_response") from None
        yield owner
    finally:
        # The cross-check box exists only when the window-start length is
        # known; the guaranteed cleanup fills it before the vendor gate can
        # close, and the evidence lines consume it afterwards.
        buffer_snapshot = _BufferSnapshotBox() if buffer_start is not None else None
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
            )
        )
        # Evidence lines run only after the cleanup guarantees returned; a
        # re-raised cancellation skips them on purpose (guarantees win).
        await _close_instrumentation(owner, capture, buffer_start, buffer_snapshot, event_logger)
