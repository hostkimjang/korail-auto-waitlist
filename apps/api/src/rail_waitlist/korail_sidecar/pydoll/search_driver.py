"""Drive one KORAIL timetable search form and its read-only result DOM."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date
from datetime import time as clock_time
from typing import Any, Literal, Protocol, cast

from ..browser_contracts import BrowserSourceUnavailable
from ..browser_protection import protection_trigger_from_text
from ..browser_service_availability import provider_unavailable_trigger_from_page
from ..search_progress import publish_search_progress
from .dom_snapshot import pre_submit_snapshot as _dom_pre_submit_snapshot
from .page_contracts import (
    PageContextLost,
    PydollIssuedTicketListSnapshot,
    PydollIssuedTicketSummary,
    PydollPageSnapshot,
    PydollReservationListSnapshot,
    PydollSeatBox,
    PydollTrainRow,
)
from .page_safety import assert_pydoll_response_allowed as _assert_pydoll_response_allowed
from .search_notice import NoticeReportSink, dismiss_public_search_notices
from .search_snapshot_policy import (
    SearchExpansionState,
    advance_search_expansion,
    begin_search_expansion,
)

logger = logging.getLogger("rail_waitlist.korail_pydoll_browser")


class _DomSnapshotUnavailable(RuntimeError):
    """A ``wait_result`` poll could not be read from the DOM tree."""


# 결과가 한 번 더 늘어나기를 기다리는 기본 예산입니다. 목록 끝에서는 더 기다려도
# 늘어나지 않으므로 전체 조회 예산보다 짧게 잡습니다.
_RESULT_GROWTH_TIMEOUT_SECONDS = 20.0
_OFFICIAL_CONNECTION_WAIT_TIMEOUT_SECONDS = 480.0
# KORAIL 공식 접속 대기 안내입니다. 보호조치나 점검이 아니라 줄을 서 있는 상태이므로
# 차단으로 분류하지 않고 기다려야 합니다.
_OFFICIAL_CONNECTION_WAIT = re.compile(
    r"서비스\s*연결\s*대기|사용자가\s*많아\s*대기|잠시\s*기다리시면\s*자동으로\s*연결"
)
# '더보기' 클릭 좌표의 실제 히트 테스트는 DOM/Input 도메인으로 수행합니다
# (``_more_button_click_is_covered``): 코레일 프로모션 팝업(ReactModal
# 오버레이, z-index 상시 상단)은 첫 행 렌더 직후 마운트되어 버튼 위를 덮치므로,
# 클릭 직전에 버튼 중심 좌표의 최상위 요소가 버튼(또는 그 자손)인지 확인합니다.
# Runtime.evaluate 기반 JS 히트 테스트를 쓰면 결과 수신 구간에도 Runtime
# 명령이 들어가므로 DOM.getNodeForLocation으로 대체했습니다.

__all__ = (
    "Any",
    "Awaitable",
    "BrowserSourceUnavailable",
    "Callable",
    "Collection",
    "EvaluateText",
    "EvaluateValue",
    "ExecuteScript",
    "Mapping",
    "Protocol",
    "PydollPageSnapshot",
    "PydollSearchDomDriver",
    "PydollSeatBox",
    "PydollTrainRow",
    "QueryElement",
    "SearchControlState",
    "SearchDomCompatibilityPort",
    "SearchHourCandidate",
    "SnapshotMerge",
    "SnapshotStop",
    "SnapshotTransform",
    "TrainRowIdentity",
    "advance_search_expansion",
    "annotations",
    "begin_search_expansion",
    "dataclass",
    "date",
    "protection_trigger_from_text",
    "re",
)


class SearchControlState(Protocol):
    enabled: bool
    aria_disabled: str
    disabled_attribute: bool
    classes: tuple[str, ...]
    container_classes: tuple[str, ...]
    slide_classes: tuple[str, ...]
    read_error: bool


@dataclass(frozen=True)
class SearchHourCandidate:
    element: Any
    hour: int
    state: SearchControlState


class SearchDomCompatibilityPort(Protocol):
    async def current_schedule(self) -> tuple[date, int]: ...

    async def _find_exact_visible(
        self,
        selector: str,
        text: str,
        *,
        scope: Any = None,
    ) -> Any: ...

    async def _wait_for_dialog(self, marker: str) -> Any: ...

    async def _visible_elements(self, selector: str, *, scope: Any = None) -> list[Any]: ...

    async def _wait_for_exact_text(
        self,
        selector: str,
        text: str,
        *,
        scope: Any = None,
    ) -> Any: ...

    async def _wait_for_value(
        self,
        selector: str,
        expected: str,
        *,
        contains: bool = False,
    ) -> None: ...

    async def _click_exact_text(self, selector: str, text: str) -> None: ...

    async def _wait_for_enabled_exact_text(
        self,
        selector: str,
        text: str,
        *,
        scope: Any,
        failure_stage: str,
        accepted_labels: tuple[str, ...] = (),
    ) -> Any: ...

    async def _wait_for_visible_elements(
        self,
        selector: str,
        *,
        scope: Any = None,
        failure_stage: str,
    ) -> list[Any]: ...

    async def _read_hour_candidates(
        self,
        selector: str,
        *,
        scope: Any,
        visible_only: bool = True,
    ) -> list[SearchHourCandidate]: ...

    def _current_hour_window(
        self,
        candidates: list[SearchHourCandidate],
    ) -> list[SearchHourCandidate]: ...

    def _hour_window_signature(
        self,
        candidates: list[SearchHourCandidate],
    ) -> tuple[object, ...]: ...

    def _is_exact_hour_catalog(self, candidates: list[SearchHourCandidate]) -> bool: ...

    def _is_soft_dom_hour(self, candidate: SearchHourCandidate) -> bool: ...

    def _is_soft_adjacent_hour(
        self,
        candidates: list[SearchHourCandidate],
        current_window: list[SearchHourCandidate],
        target: SearchHourCandidate,
    ) -> bool: ...

    async def _click_hour_and_confirm(self, candidate: SearchHourCandidate) -> bool: ...

    def _is_exact_selected_hour(
        self,
        candidates: list[SearchHourCandidate],
        target_elements: list[SearchHourCandidate],
        *,
        target_date_is_selected: bool,
        pre_picker_hour_matches: bool,
    ) -> bool: ...

    async def _find_hour_navigation_control(
        self,
        direction: str,
        *,
        scope: Any,
    ) -> Any | None: ...

    async def _wait_for_hour_window_change(
        self,
        dialog: Any,
        before: tuple[int, ...],
        direction: str,
        *,
        timeout_seconds: float | None = None,
    ) -> bool: ...

    async def _swipe_hour_carousel(self, dialog: Any, direction: str) -> None: ...

    async def _navigate_hour_carousel_by_keyboard(
        self,
        dialog: Any,
        direction: str,
    ) -> bool: ...

    async def _log_hour_window_navigation_failure(
        self,
        dialog: Any,
        before: tuple[int, ...],
    ) -> None: ...

    async def _wait_for_schedule_date(self, travel_date: date) -> None: ...

    async def _wait_for_schedule(self, travel_date: date, departure_hour: int) -> None: ...

    async def _snapshot(self) -> PydollPageSnapshot: ...

    async def _wait_for_result_growth(
        self,
        previous_rows: set[tuple[str, str, str]],
    ) -> tuple[PydollPageSnapshot, bool]: ...


class QueryElement(Protocol):
    def __call__(self, selector: str, **options: object) -> Awaitable[Any]: ...


class ExecuteScript(Protocol):
    def __call__(self, script: str, *, return_by_value: bool) -> Awaitable[object]: ...


class ExecuteCommand(Protocol):
    """Raw CDP command seam (``tab._execute_command``) for DOM/Input-only reads."""

    def __call__(self, command: dict[str, Any]) -> Awaitable[object]: ...


type EvaluateValue = Callable[[str], Awaitable[object]]
type EvaluateText = Callable[[str], Awaitable[str]]
type SnapshotTransform = Callable[[PydollPageSnapshot], PydollPageSnapshot]
type SnapshotMerge = Callable[[PydollPageSnapshot, PydollPageSnapshot], PydollPageSnapshot]
type SnapshotStop = Callable[[PydollPageSnapshot], bool]
type TrainRowIdentity = Callable[[PydollTrainRow], tuple[str, str, str]]


class PydollSearchDomDriver:
    """Own exact search-form state transitions and read-only result observation."""

    def __init__(
        self,
        *,
        port: SearchDomCompatibilityPort,
        timeout_seconds: float,
        query: QueryElement,
        execute_script: ExecuteScript,
        evaluate_value: EvaluateValue,
        evaluate_text: EvaluateText,
        is_submitted: Callable[[], bool],
        mark_submitted: Callable[[], None],
        network_responses: Callable[[], Collection[tuple[int, str]]],
        deduplicate_snapshot: SnapshotTransform,
        merge_page_snapshots: SnapshotMerge,
        snapshot_requires_expansion_stop: SnapshotStop,
        train_row_identity: TrainRowIdentity,
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
        protection_surface_selector: str,
        notice_report_sink: NoticeReportSink | None = None,
        execute_command: ExecuteCommand | None = None,
        refresh_network_responses: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._port = port
        self._timeout_seconds = timeout_seconds
        self._query = query
        self._execute_script = execute_script
        self._execute_command = execute_command
        self._evaluate_value = evaluate_value
        self._evaluate_text = evaluate_text
        self._is_submitted = is_submitted
        self._mark_submitted = mark_submitted
        self._network_responses = network_responses
        self._deduplicate_snapshot = deduplicate_snapshot
        self._merge_page_snapshots = merge_page_snapshots
        self._snapshot_requires_expansion_stop = snapshot_requires_expansion_stop
        self._train_row_identity = train_row_identity
        self._monotonic = monotonic
        self._sleep = sleep
        self._protection_surface_selector = protection_surface_selector
        self._notice_report_sink = notice_report_sink
        self._refresh_network_responses = refresh_network_responses
        # Unit-test ports without a browser retain the prior applied-state
        # fallback. Real Chrome reads the current input value from the
        # accessibility tree; a requested value must never prove itself.
        self._applied_stations: dict[str, str] = {}
        self._applied_schedule: tuple[date, int] | None = None

    async def pre_submit_snapshot(self) -> PydollPageSnapshot:
        """Read body text, URL and title via ``DOM.getDocument`` only.

        Pre-POST callers need only protection classification and the notice
        presence gate, so this avoids the script-based ``snapshot()`` (which
        collects train rows) and sends no ``Runtime.*`` command. Without the
        CDP seam (unit-test drivers) the port snapshot is used instead.
        """

        if self._execute_command is None:
            return await self._port._snapshot()
        execute_command = self._execute_command

        async def _send(command: dict[str, Any]) -> Mapping[str, Any]:
            response = await execute_command(command)
            if not isinstance(response, Mapping):
                raise ValueError("CDP command returned an invalid response")
            return response

        try:
            return await _dom_pre_submit_snapshot(
                _send, network_responses=tuple(self._network_responses())
            )
        except Exception:  # noqa: BLE001 -- DOM read failure degrades to full snapshot.
            return await self._port._snapshot()

    async def _pre_submit_snapshot_or_port(self) -> PydollPageSnapshot:
        return await self.pre_submit_snapshot()

    async def _station_trigger(self, label: str) -> Any:
        # The official form changed these controls from links to buttons. Keep
        # the older link shape, but never choose among duplicate visible labels.
        matches = [
            control
            for control in await self._port._visible_elements("button, a")
            if " ".join(str(await control.text).split()) == label
        ]
        if len(matches) != 1:
            raise BrowserSourceUnavailable("station_trigger")
        return matches[0]

    async def _date_trigger(self) -> Any:
        # Match the official button and the earlier link by the same stable
        # title. The control may mount after the initial form is ready.
        deadline = self._monotonic() + self._timeout_seconds
        while self._monotonic() < deadline:
            matches = await self._port._visible_elements(
                "button[title='출발일'], a[title='출발일']"
            )
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise BrowserSourceUnavailable("departure_date_trigger_ambiguous")
            await self._sleep(0.1)
        raise BrowserSourceUnavailable("departure_date_trigger")

    async def choose_station(self, kind: str, station: str) -> None:
        # The public announcement can arrive after open() returned. Observe its
        # existing shape at this control boundary before dispatching a station click.
        snapshot = await self._pre_submit_snapshot_or_port()
        _assert_pydoll_response_allowed(snapshot, "choose_station", event_logger=logger)
        snapshot = await self.dismiss_search_notice(snapshot, observe_current=True, pre_submit=True)
        _assert_pydoll_response_allowed(snapshot, "choose_station", event_logger=logger)
        station_triggers = {"departure": "출발역 선택", "arrival": "도착역 선택"}
        trigger = await self._station_trigger(station_triggers[kind])
        await trigger.click()
        dialog = await self._wait_for_station_dialog(station_triggers[kind])
        try:
            target = await self._port._find_exact_visible("a", station, scope=dialog)
        except LookupError:
            inputs = await self._port._visible_elements(
                "input[title='역명을 입력해주세요']",
                scope=dialog,
            )
            if len(inputs) != 1:
                raise BrowserSourceUnavailable("station_search_input") from None
            await self._clear_search_input(inputs[0])
            await inputs[0].type_text(station)
            search = await self._port._find_exact_visible("button", "검색", scope=dialog)
            await search.click()
            target = await self._port._wait_for_exact_text("a", station, scope=dialog)
        await target.click()
        await self._wait_for_dialog_closed("기차역 조회", failure_stage="input_readback")
        self._applied_stations[kind] = station

    async def _wait_for_dialog_closed(self, marker: str, *, failure_stage: str) -> None:
        """Wait until no visible dialog carries ``marker`` in its text.

        Closure only confirms that the picker completed. The live input value
        is checked separately through the accessibility tree before submit.
        """
        deadline = self._monotonic() + self._timeout_seconds
        while self._monotonic() < deadline:
            dialogs = await self._port._visible_elements("[role='dialog']")
            still_open = False
            for dialog in dialogs:
                try:
                    dialog_text = str(await dialog.text)
                except RuntimeError:
                    # Test doubles may expose ``text`` as a single-use
                    # coroutine already consumed by an earlier wait; real
                    # pydoll elements expose it as a re-awaitable property.
                    continue
                if marker in dialog_text:
                    still_open = True
                    break
            if not still_open:
                return
            await self._sleep(0.1)
        raise BrowserSourceUnavailable(failure_stage)

    async def _clear_search_input(self, element: Any) -> None:
        """Clear a station-search input via DOM.focus + Input key events.

        ``WebElement.clear()`` runs a script evaluation, which the
        search path must avoid before the POST. Focusing through the DOM
        domain and selecting/deleting through ``Input.dispatchKeyEvent``
        produces real input events, so framework state tracks the clear.
        Without the CDP seam (unit-test drivers) the previous behaviour is
        kept.
        """

        if self._execute_command is None or not hasattr(element, "_object_id"):
            await element.clear()
            return
        execute_command = self._execute_command
        await execute_command({"method": "DOM.focus", "params": {"objectId": element._object_id}})

        async def key_event(
            event_type: str, key: str, code: str, virtual_key_code: int, *, modifiers: int = 0
        ) -> None:
            params: dict[str, Any] = {
                "type": event_type,
                "key": key,
                "code": code,
                "windowsVirtualKeyCode": virtual_key_code,
                "nativeVirtualKeyCode": virtual_key_code,
            }
            if modifiers:
                params["modifiers"] = modifiers
            await execute_command({"method": "Input.dispatchKeyEvent", "params": params})

        await key_event("rawKeyDown", "Control", "ControlLeft", 17, modifiers=2)
        await key_event("rawKeyDown", "a", "KeyA", 65, modifiers=2)
        await key_event("keyUp", "a", "KeyA", 65, modifiers=2)
        await key_event("keyUp", "Control", "ControlLeft", 17)
        await key_event("keyDown", "Backspace", "Backspace", 8)
        await key_event("keyUp", "Backspace", "Backspace", 8)

    async def _wait_for_station_dialog(self, trigger_label: str) -> Any:
        deadline = self._monotonic() + self._timeout_seconds
        retried_after_notice = False
        while self._monotonic() < deadline:
            snapshot = await self._pre_submit_snapshot_or_port()
            _assert_pydoll_response_allowed(snapshot, "choose_station", event_logger=logger)
            dialogs = await self._port._visible_elements("[role='dialog']")
            station_dialogs = [dialog for dialog in dialogs if "기차역 조회" in await dialog.text]
            if station_dialogs:
                if len(dialogs) != 1 or len(station_dialogs) != 1:
                    raise BrowserSourceUnavailable("station_dialog_ambiguous")
                return station_dialogs[0]
            closed = await dismiss_public_search_notices(
                execute_script=self._execute_script,
                find_controls=lambda selector: self._port._visible_elements(selector),
                monotonic=self._monotonic,
                sleep=self._sleep,
                timeout_seconds=self._timeout_seconds,
                report_unrecognized=self._notice_report_sink,
            )
            if closed:
                snapshot = await self._pre_submit_snapshot_or_port()
                _assert_pydoll_response_allowed(snapshot, "choose_station", event_logger=logger)
                # A click may have opened the station dialog behind the announcement.
                # Inspect again after verified dismissal before considering another click.
                dialogs = await self._port._visible_elements("[role='dialog']")
                if any(["기차역 조회" in await dialog.text for dialog in dialogs]):
                    continue
                if dialogs:
                    raise BrowserSourceUnavailable("search_notice_unrecognized")
                if retried_after_notice:
                    raise BrowserSourceUnavailable("station_notice_action_limit")
                retried_after_notice = True
                trigger = await self._station_trigger(trigger_label)
                await trigger.click()
            await self._sleep(0.1)
        raise BrowserSourceUnavailable("dialog")

    async def choose_schedule(self, travel_date: date, departure_hour: int) -> None:
        applied_date, applied_hour = await self._port.current_schedule()
        target_date_was_selected = applied_date == travel_date
        pre_picker_hour_matches = applied_hour == departure_hour
        trigger = await self._date_trigger()
        await trigger.click()
        dialog = await self._port._wait_for_dialog("날짜 선택")
        target_month = f"{travel_date.year}. {travel_date.month:02d}."
        target_slide = None
        await self._port._wait_for_visible_elements(
            ".datepk_wrap .slick-slide.slick-active",
            scope=dialog,
            failure_stage="departure_date_controls",
        )
        for _ in range(25):
            active_slides = await self._port._visible_elements(
                ".datepk_wrap .slick-slide.slick-active",
                scope=dialog,
            )
            for slide in active_slides:
                label = await slide.query("p.date", raise_exc=False)
                if label is not None and (await label.text).strip() == target_month:
                    target_slide = slide
                    break
            if target_slide is not None:
                break
            current = await dialog.query(".datepk_wrap .slick-current p.date")
            current_match = re.fullmatch(r"(\d{4})\.\s*(\d{2})\.", (await current.text).strip())
            if current_match is None:
                raise BrowserSourceUnavailable("departure_month_navigate")
            current_month = (int(current_match.group(1)), int(current_match.group(2)))
            direction = (
                ".slick-next"
                if current_month < (travel_date.year, travel_date.month)
                else ".slick-prev"
            )
            arrow = await dialog.query(
                f".datepk_wrap button{direction}:not(.slick-disabled)",
                raise_exc=False,
            )
            if arrow is None:
                raise BrowserSourceUnavailable("departure_month_navigate")
            await arrow.click()
            await self._sleep(0.3)
        if target_slide is None:
            raise BrowserSourceUnavailable("departure_month_find")
        if not target_date_was_selected:
            try:
                day = await self._port._wait_for_enabled_exact_text(
                    ".datepicker a",
                    str(travel_date.day),
                    scope=target_slide,
                    failure_stage="departure_date_disabled",
                    accepted_labels=(
                        f"{travel_date.day}출발일",
                        f"{travel_date.day} 출발일",
                        f"{travel_date.day}오늘",
                    ),
                )
            except BrowserSourceUnavailable as error:
                if error.stage != "departure_date_disabled":
                    raise
                # The picker can omit today's day link entirely when the
                # date is already selected. That omission is DOM-visible;
                # a present-but-disabled link is not proof of selection.
                day_links = await target_slide.query(
                    ".datepicker a", find_all=True, raise_exc=False
                )
                if day_links is None:
                    day_links = []
                elif hasattr(day_links, "__aiter__"):
                    day_links = [link async for link in day_links]
                else:
                    day_links = list(day_links)
                accepted = {
                    str(travel_date.day),
                    f"{travel_date.day}출발일",
                    f"{travel_date.day} 출발일",
                    f"{travel_date.day}오늘",
                }
                has_day_link = False
                for link in day_links:
                    if str(await link.text).strip() in accepted:
                        has_day_link = True
                        break
                if has_day_link:
                    raise
                target_date_was_selected = True
                day = None
            if day is not None:
                await day.click()
                # The official picker can retain the previous service date's hour state.
                # Commit and verify only the date before reopening the hour controls.
                apply_button = await self._port._find_exact_visible("button", "적용", scope=dialog)
                await apply_button.click()
                await self._wait_for_dialog_closed(
                    "날짜 선택", failure_stage="departure_schedule_readback"
                )
                if self._has_live_cdp():
                    await self._port._wait_for_schedule_date(travel_date)
                # The date-only apply does not guarantee the previous hour;
                # the hour phase always re-selects it.
                pre_picker_hour_matches = False
                trigger = await self._date_trigger()
                await trigger.click()
                dialog = await self._port._wait_for_dialog("날짜 선택")
                target_date_was_selected = True

        seen_signatures: set[tuple[object, ...]] = set()
        await self._port._wait_for_visible_elements(
            ".slideWrap .slick-slide.slick-active :is(a, span.disabled)",
            scope=dialog,
            failure_stage="departure_hour_controls",
        )
        for _ in range(24):
            candidates = await self._port._read_hour_candidates(
                ".slideWrap .slick-slide.slick-active :is(a, span.disabled)",
                scope=dialog,
            )
            current_window = self._port._current_hour_window(candidates)
            signature = self._port._hour_window_signature(current_window)
            if not current_window or signature in seen_signatures:
                raise BrowserSourceUnavailable("departure_hour_navigate")
            seen_signatures.add(signature)

            active_targets = [
                candidate for candidate in candidates if candidate.hour == departure_hour
            ]
            current_targets = [
                candidate for candidate in current_window if candidate.hour == departure_hour
            ]
            # React Slick retains the complete hour catalog outside the clipped
            # viewport. Validate it, but click only after the target is active.
            if (
                len(active_targets) == 1
                and self._port._is_soft_adjacent_hour(
                    candidates,
                    current_window,
                    active_targets[0],
                )
                and await self._port._click_hour_and_confirm(active_targets[0])
            ):
                # KORAIL marks the adjacent active group with soft aria-disabled.
                # Accept it only when a live click produces the ``current`` marker.
                break
            for candidate in current_targets:
                if candidate.state.enabled:
                    if not await self._port._click_hour_and_confirm(candidate):
                        raise BrowserSourceUnavailable("departure_hour_navigate")
                    break
            else:
                already_selected = self._port._is_exact_selected_hour(
                    current_window,
                    current_targets,
                    target_date_is_selected=target_date_was_selected,
                    pre_picker_hour_matches=pre_picker_hour_matches,
                )
                if already_selected:
                    break
                current_hours = tuple(candidate.hour for candidate in current_window)
                if departure_hour < min(current_hours):
                    direction = ".slick-prev"
                elif departure_hour > max(current_hours):
                    direction = ".slick-next"
                else:
                    raise BrowserSourceUnavailable("departure_hour_disabled")
                arrow = await self._port._find_hour_navigation_control(direction, scope=dialog)
                if arrow is not None:
                    await arrow.click()
                    if await self._port._wait_for_hour_window_change(
                        dialog,
                        current_hours,
                        direction,
                        timeout_seconds=1,
                    ):
                        continue
                # Keep the date carousel out of this path. Reproduce a pointer drag
                # only inside the unique time viewport, with release owned by the
                # browser's low-level CDP primitive even under cancellation.
                await self._port._swipe_hour_carousel(dialog, direction)
                if await self._port._wait_for_hour_window_change(
                    dialog,
                    current_hours,
                    direction,
                ):
                    continue
                # Keyboard navigation is the final official-control path. It is not
                # a DOM mutation fallback and still requires live window readback.
                if await self._port._navigate_hour_carousel_by_keyboard(
                    dialog,
                    direction,
                ) and await self._port._wait_for_hour_window_change(
                    dialog,
                    current_hours,
                    direction,
                ):
                    continue
                await self._port._log_hour_window_navigation_failure(dialog, current_hours)
                raise BrowserSourceUnavailable("departure_hour_navigate")
            break
        else:
            raise BrowserSourceUnavailable("departure_hour_find")
        apply_button = await self._port._find_exact_visible("button", "적용", scope=dialog)
        await apply_button.click()
        await self._wait_for_dialog_closed("날짜 선택", failure_stage="departure_schedule_readback")
        self._applied_schedule = (travel_date, departure_hour)
        if self._has_live_cdp():
            await self._port._wait_for_schedule(travel_date, departure_hour)

    def _has_live_cdp(self) -> bool:
        tab = getattr(self._port, "_tab", None)
        return self._execute_command is not None and callable(
            getattr(tab, "_execute_command", None)
        )

    async def _accessible_input_value(self, selector: str, stage: str) -> str:
        """Read one live input value without evaluating page JavaScript.

        The DOM domain exposes the initial ``value`` attribute, which can be
        stale after picker JavaScript assigns ``input.value``. Chrome's AX
        textbox value reflects the current property. Require the AX node to
        identify the same unique DOM input, or fail closed.
        """

        execute_command = self._execute_command
        if execute_command is None:
            raise BrowserSourceUnavailable(stage)

        async def send(method: str, params: dict[str, object]) -> Mapping[str, object]:
            response = await execute_command({"method": method, "params": params})
            if not isinstance(response, Mapping) or "error" in response:
                raise ValueError("invalid CDP response")
            result = response.get("result")
            if not isinstance(result, Mapping):
                raise ValueError("missing CDP result")
            return result

        try:
            document = await send("DOM.getDocument", {"depth": 0, "pierce": True})
            root = document.get("root")
            if not isinstance(root, Mapping):
                raise ValueError("missing DOM root")
            root_id = root.get("nodeId")
            if type(root_id) is not int or root_id <= 0:
                raise ValueError("invalid DOM root")
            selected = await send("DOM.querySelectorAll", {"nodeId": root_id, "selector": selector})
            node_ids = selected.get("nodeIds")
            if not isinstance(node_ids, list) or len(node_ids) != 1:
                raise ValueError("input selector is not unique")
            node_id = node_ids[0]
            if type(node_id) is not int or node_id <= 0:
                raise ValueError("invalid input node")
            described = await send("DOM.describeNode", {"nodeId": node_id})
            node = described.get("node")
            if not isinstance(node, Mapping) or node.get("nodeName") != "INPUT":
                raise ValueError("control is not an input")
            backend_id = node.get("backendNodeId")
            if type(backend_id) is not int or backend_id <= 0:
                raise ValueError("invalid input backend ID")
            tree = await send(
                "Accessibility.getPartialAXTree", {"nodeId": node_id, "fetchRelatives": False}
            )
            ax_nodes = tree.get("nodes")
            if not isinstance(ax_nodes, list):
                raise ValueError("missing AX nodes")
            matching = [
                item
                for item in ax_nodes
                if isinstance(item, Mapping)
                and item.get("backendDOMNodeId") == backend_id
                and item.get("ignored") is False
                and isinstance(item.get("role"), Mapping)
                and item["role"].get("value") == "textbox"
            ]
            if len(matching) != 1:
                raise ValueError("AX input is not unique")
            value = matching[0].get("value")
            if not isinstance(value, Mapping) or value.get("type") != "string":
                raise ValueError("AX input has no string value")
            text = value.get("value")
            if not isinstance(text, str) or len(text) > 120:
                raise ValueError("invalid AX input value")
            return text
        except Exception:
            raise BrowserSourceUnavailable(stage) from None

    async def current_station(self, kind: str) -> str:
        station_names = {"departure": "txtGoStart", "arrival": "txtGoEnd"}
        selector = f"input[name='{station_names[kind]}']"
        if self._has_live_cdp():
            return (await self._accessible_input_value(selector, "station_readback")).strip()
        if kind in self._applied_stations:
            return self._applied_stations[kind]
        return str(await self._evaluate_value(selector)).strip()

    async def current_schedule(self) -> tuple[date, int]:
        if self._has_live_cdp():
            value = (
                await self._accessible_input_value("#startDate", "departure_current_date")
            ).strip()
        elif self._applied_schedule is not None:
            return self._applied_schedule
        else:
            value = str(await self._evaluate_value("#startDate")).strip()
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\([^)]*\)\s+(\d{2}):00", value)
        if match is None:
            raise BrowserSourceUnavailable("departure_current_date")
        try:
            service_date = date.fromisoformat(match.group(1))
            hour = int(match.group(2))
            if hour > 23:
                raise ValueError("invalid hour")
        except ValueError:
            raise BrowserSourceUnavailable("departure_current_date") from None
        return service_date, hour

    async def current_passenger(self) -> str:
        if self._has_live_cdp():
            controls = await self._port._visible_elements("a.data.btn_pop, button.data.btn_pop")
            if len(controls) == 1:
                return " ".join(str(await controls[0].text).split())
            if len(controls) > 1:
                raise BrowserSourceUnavailable("passenger_readback")
            value = await self._accessible_input_value(
                "#passenger, #labelple", "passenger_readback"
            )
            return " ".join(value.split())
        value = await self._evaluate_text("a.data.btn_pop")
        if not value:
            value = str(await self._evaluate_value("#passenger, #labelple"))
        return " ".join(value.split())

    async def submit_once(self) -> None:
        if self._is_submitted():
            raise BrowserSourceUnavailable("submit_button")
        # Latch before awaiting the click so an uncertain result cannot resubmit.
        self._mark_submitted()
        await self._port._click_exact_text("button", "열차 조회")

    async def _wait_result_snapshot(self) -> PydollPageSnapshot:
        """Read one ``wait_for_result`` poll from the DOM tree only.

        With the raw CDP seam, the poll uses ``DOM.getDocument`` (plus
        ``Page.getNavigationHistory`` for the URL) and sends no
        ``Runtime.*`` command. The network-evidence refresh runs first so
        ``protection_trigger_from_text`` and
        ``classify_pydoll_page_block`` keep receiving the same
        ``network_responses`` the script snapshot carried. A DOM failure
        is fail-closed: it is recorded by exception type only (never the
        page body or a script) and raised as ``_DomSnapshotUnavailable``
        instead of silently falling back to the script snapshot. Without
        the CDP seam (unit-test drivers) the port snapshot is used.
        """

        if self._execute_command is None:
            return await self._port._snapshot()
        if self._refresh_network_responses is not None:
            await self._refresh_network_responses()
        execute_command = self._execute_command

        async def _send(command: dict[str, Any]) -> Mapping[str, Any]:
            response = await execute_command(command)
            if not isinstance(response, Mapping):
                raise ValueError("CDP command returned an invalid response")
            return response

        try:
            return await _dom_pre_submit_snapshot(
                _send, network_responses=tuple(self._network_responses())
            )
        except Exception as exc:  # noqa: BLE001 -- DOM failure must not fall back to script.
            logger.warning(
                "KORAIL wait_result DOM snapshot failed "
                "event=wait_result_dom_snapshot_failed error_type=%s",
                type(exc).__name__,
            )
            raise _DomSnapshotUnavailable() from exc

    async def direct_navigation_snapshot(self) -> PydollPageSnapshot:
        """Read the post-navigation page from the DOM tree only.

        ``navigate()`` previously read this page through the script-based
        ``snapshot()``, leaving one ``Runtime.evaluate`` call on the
        ``direct_navigation`` path before ``wait_for_result``. This reader
        mirrors ``_wait_result_snapshot``: the network-evidence refresh runs
        first so ``protection_trigger_from_text`` and
        ``classify_pydoll_page_block`` keep receiving the same
        ``network_responses``, and the body text, URL, title and train rows
        come from ``DOM.getDocument`` plus ``Page.getNavigationHistory``.
        A DOM failure is fail-closed: it is recorded by exception type only
        (never the page body or a script) and raised as
        ``BrowserSourceUnavailable("direct_navigation")`` instead of falling
        back to the script snapshot. Without the CDP seam (unit-test drivers)
        the port snapshot is used, as in ``_wait_result_snapshot``.
        """

        if self._execute_command is None:
            return await self._port._snapshot()
        if self._refresh_network_responses is not None:
            await self._refresh_network_responses()
        execute_command = self._execute_command

        async def _send(command: dict[str, Any]) -> Mapping[str, Any]:
            response = await execute_command(command)
            if not isinstance(response, Mapping):
                raise ValueError("CDP command returned an invalid response")
            return response

        try:
            return await _dom_pre_submit_snapshot(
                _send, network_responses=tuple(self._network_responses())
            )
        except Exception as exc:  # noqa: BLE001 -- DOM failure must not fall back to script.
            logger.warning(
                "KORAIL direct navigation DOM snapshot failed "
                "event=direct_navigation_dom_snapshot_failed error_type=%s",
                type(exc).__name__,
            )
            raise BrowserSourceUnavailable("direct_navigation") from exc

    async def wait_for_result(self, *, entry_path: str = "unspecified") -> PydollPageSnapshot:
        # Instrumentation only: the entry path is a closed token so a
        # marker seen in a poll can be attributed to the UI panel submit
        # or to a direct navigation. No page values are recorded.
        entry_path = (
            entry_path if entry_path in ("ui_panel", "direct_navigation") else "unspecified"
        )
        started_at = self._monotonic()
        deadline = started_at + self._timeout_seconds
        official_wait_deadline = started_at + _OFFICIAL_CONNECTION_WAIT_TIMEOUT_SECONDS
        saw_official_wait = False
        snapshot_kind = "dom" if self._execute_command is not None else "script"

        def _complete(snapshot: PydollPageSnapshot) -> PydollPageSnapshot:
            logger.info(
                "KORAIL wait_result completed event=wait_result_completed "
                "entry_path=%s snapshot_kind=%s attempts=%d elapsed_ms=%d rows=%d",
                entry_path,
                snapshot_kind,
                attempts,
                int((self._monotonic() - started_at) * 1000),
                len(snapshot.rows),
            )
            return snapshot

        def _failed(reason: str) -> None:
            logger.warning(
                "KORAIL wait_result stopped event=wait_result_failed "
                "entry_path=%s snapshot_kind=%s attempts=%d elapsed_ms=%d reason=%s",
                entry_path,
                snapshot_kind,
                attempts,
                int((self._monotonic() - started_at) * 1000),
                reason,
            )

        async def _read_poll() -> PydollPageSnapshot:
            try:
                return await self._wait_result_snapshot()
            except _DomSnapshotUnavailable as exc:
                _failed("dom_snapshot")
                raise BrowserSourceUnavailable("wait_result") from exc

        logger.info(
            "KORAIL wait_result entered event=wait_result_entry entry_path=%s snapshot_kind=%s",
            entry_path,
            snapshot_kind,
        )
        attempts = 1
        last = await _read_poll()
        while True:
            if self._snapshot_requires_expansion_stop(last):
                return _complete(last)
            waiting_for_official_connection = bool(_OFFICIAL_CONNECTION_WAIT.search(last.body_text))
            if waiting_for_official_connection:
                saw_official_wait = True
                publish_search_progress("official_queue")
            trigger = protection_trigger_from_text(last.body_text)
            unavailable_trigger = provider_unavailable_trigger_from_page(
                last.url,
                last.body_text,
                has_result_rows=bool(last.rows),
            )
            if (
                trigger is not None
                or unavailable_trigger is not None
                or (not waiting_for_official_connection and (last.rows or last.network_responses))
            ):
                if last.rows and not waiting_for_official_connection:
                    publish_search_progress("searching")
                return _complete(last)
            if re.search(r"조회\s*결과(?:가)?\s*(?:없|0건)", last.body_text):
                _failed("no_result")
                raise BrowserSourceUnavailable("wait_result")
            active_deadline = official_wait_deadline if saw_official_wait else deadline
            if self._monotonic() >= active_deadline:
                if saw_official_wait:
                    logger.warning(
                        "KORAIL 공식 접속 대기가 끝나지 않았습니다 "
                        "event=official_connection_wait_timeout rows=0"
                    )
                _failed("timeout")
                raise BrowserSourceUnavailable("wait_result")
            await self._sleep(0.25)
            attempts += 1
            last = await _read_poll()

    async def dismiss_search_notice(
        self,
        snapshot: PydollPageSnapshot,
        *,
        observe_current: bool = False,
        pre_submit: bool = False,
    ) -> PydollPageSnapshot:
        if self._snapshot_requires_expansion_stop(snapshot):
            return snapshot
        if not observe_current and "닫기" not in snapshot.body_text:
            return snapshot
        closed = await dismiss_public_search_notices(
            execute_script=self._execute_script,
            find_controls=lambda selector: self._port._visible_elements(selector),
            monotonic=self._monotonic,
            sleep=self._sleep,
            timeout_seconds=self._timeout_seconds,
            report_unrecognized=self._notice_report_sink,
        )
        if pre_submit:
            return await self._pre_submit_snapshot_or_port() if closed else snapshot
        return await self._port._snapshot() if closed else snapshot

    async def expand_results(
        self,
        snapshot: PydollPageSnapshot,
        max_actions: int,
        *,
        complete: Callable[[PydollPageSnapshot], bool] | None = None,
    ) -> PydollPageSnapshot:
        if max_actions > 0:
            snapshot = await self.dismiss_search_notice(snapshot, observe_current=True)
        state = begin_search_expansion(
            snapshot,
            deduplicate_snapshot=self._deduplicate_snapshot,
            row_identity=self._train_row_identity,
        )
        for action in range(max(0, max_actions) + 1):
            if self._snapshot_requires_expansion_stop(state.accumulated):
                break
            if (
                complete is not None
                and not _OFFICIAL_CONNECTION_WAIT.search(state.accumulated.body_text)
                and complete(state.accumulated)
            ):
                logger.info(
                    "KORAIL event=watch_targets_observed actions=%d rows=%d",
                    action,
                    len(state.accumulated.rows),
                )
                return state.accumulated
            if action >= max_actions:
                if max_actions <= 0:
                    break
                logger.warning(
                    "KORAIL 결과 확장 횟수 상한에 도달했습니다 "
                    "event=result_expansion_stopped reason=action_limit actions=%d rows=%d",
                    max_actions,
                    len(state.accumulated.rows),
                )
                raise BrowserSourceUnavailable("expand_results_incomplete")
            try:
                more = await self._port._find_exact_visible("a", "더보기")
            except LookupError:
                # 더 불러올 목록이 없으면 KORAIL이 버튼 자체를 감춥니다. 정상 종료입니다.
                if _OFFICIAL_CONNECTION_WAIT.search(state.accumulated.body_text):
                    raise BrowserSourceUnavailable("expand_results_incomplete") from None
                break
            # A reused page can load the notice after its first train snapshot.
            # Observe the live dialog immediately before each list-expansion click.
            current = await self.dismiss_search_notice(state.accumulated, observe_current=True)
            if self._snapshot_requires_expansion_stop(current):
                return self._merge_page_snapshots(state.accumulated, current)
            if current is not state.accumulated:
                more = await self._port._find_exact_visible("a", "더보기")
            # 프로모션 팝업은 첫 행 렌더 직후 마운트되어 위 관찰과 이 클릭 사이에
            # 끼어들 수 있습니다. 클릭 직전 실제 좌표를 히트 테스트하고 오버레이에
            # 가려져 있으면 공지 해제를 한 번 더 시도한 뒤 버튼을 다시 찾습니다.
            for _ in range(2):
                if not await self._more_button_click_is_covered(more):
                    break
                logger.info(
                    "KORAIL '더보기' 클릭 좌표를 오버레이가 가려 검색 공지를 해제합니다 "
                    "event=result_click_covered",
                )
                current = await self.dismiss_search_notice(state.accumulated, observe_current=True)
                if self._snapshot_requires_expansion_stop(current):
                    return self._merge_page_snapshots(state.accumulated, current)
                if current is not state.accumulated:
                    more = await self._port._find_exact_visible("a", "더보기")
            await more.click()
            candidate, progressed = await self._port._wait_for_result_growth(
                set(state.seen_identities)
            )
            candidate, progressed = await self._retry_swallowed_more_click(
                state,
                candidate,
                progressed,
            )
            transition = advance_search_expansion(
                state,
                candidate,
                observed_growth=progressed,
                merge_snapshots=self._merge_page_snapshots,
                row_identity=self._train_row_identity,
                snapshot_requires_stop=self._snapshot_requires_expansion_stop,
            )
            state = transition.state
            if transition.stop_reason is not None:
                # 목록을 끝까지 펼치지 못한 채 끝났습니다. 호출자는 이 결과를 완전한
                # 목록처럼 다루므로 잘린 정황을 반드시 남깁니다.
                logger.warning(
                    "KORAIL 결과 목록을 끝까지 펼치지 못했습니다 "
                    "event=result_expansion_stopped reason=%s actions=%d rows=%d",
                    transition.stop_reason,
                    action + 1,
                    len(state.accumulated.rows),
                )
                if transition.stop_reason != "blocked":
                    raise BrowserSourceUnavailable("expand_results_incomplete")
                break
        return state.accumulated

    async def _more_button_click_is_covered(self, more: Any) -> bool:
        """Return True when an overlay covers the '더보기' click coordinates right now.

        DOM-only hit test (no script evaluation): the button's box model
        gives document coordinates, ``Page.getLayoutMetrics`` converts them to
        viewport coordinates, and ``DOM.getNodeForLocation`` returns the
        topmost node at the button centre. A hit on the button itself or on a
        text node inside it is not covered; any other element node is treated
        as covering (conservative, as before: the caller retries notice
        dismissal once and then clicks anyway). Any failure returns False to
        preserve the existing click behaviour (fail-open), since the growth
        wait / swallowed-click retry catches a click that really was eaten.
        """

        if self._execute_command is None:
            return False
        try:
            quad = await more.bounds
            points = [float(value) for value in quad]
            if len(points) != 8:
                return False
            centre_x = sum(points[0::2]) / 4
            centre_y = sum(points[1::2]) / 4
            scroll_x = 0.0
            scroll_y = 0.0
            metrics = await self._execute_command({"method": "Page.getLayoutMetrics", "params": {}})
            if isinstance(metrics, Mapping):
                viewport = metrics.get("result", {}).get("visualViewport", {})
                if isinstance(viewport, Mapping):
                    scroll_x = float(viewport.get("pageX", 0) or 0)
                    scroll_y = float(viewport.get("pageY", 0) or 0)
            hit = await self._execute_command(
                {
                    "method": "DOM.getNodeForLocation",
                    "params": {
                        "x": round(centre_x - scroll_x),
                        "y": round(centre_y - scroll_y),
                    },
                }
            )
            if not isinstance(hit, Mapping):
                return False
            hit_node_id = hit.get("result", {}).get("nodeId")
            if not isinstance(hit_node_id, int) or hit_node_id == 0:
                return False
            hit_description = await self._execute_command(
                {"method": "DOM.describeNode", "params": {"nodeId": hit_node_id}}
            )
            hit_node = (
                hit_description.get("result", {}).get("node", {})
                if isinstance(hit_description, Mapping)
                else {}
            )
            if not isinstance(hit_node, Mapping):
                return False
            if hit_node.get("nodeType") == 3:
                # Text inside the button itself.
                return False
            button_description = await self._execute_command(
                {
                    "method": "DOM.describeNode",
                    "params": {"objectId": more._object_id},
                }
            )
            button_node = (
                button_description.get("result", {}).get("node", {})
                if isinstance(button_description, Mapping)
                else {}
            )
            if not isinstance(button_node, Mapping):
                return False
            return hit_node.get("backendNodeId") != button_node.get("backendNodeId")
        except Exception:  # noqa: BLE001 -- 가드가 조회 결과를 바꾸지 않아야 합니다.
            return False

    async def _retry_swallowed_more_click(
        self,
        state: SearchExpansionState,
        candidate: PydollPageSnapshot,
        progressed: bool,
    ) -> tuple[PydollPageSnapshot, bool]:
        """Re-click '더보기' once when a late-mounted overlay swallowed the click.

        오버레이가 클릭 처리 직전에 마운트되면 클릭은 버튼이 아니라 오버레이에
        도달하고 목록은 늘어하지 않습니다. 성장 대기가 끝난 시점에는 오버레이가
        확정적으로 존재하므로 공지 해제를 한 번 시도하고, 해제한 공지와 버튼이
        남아 있을 때만 재클릭합니다. 해제가 없으면 원래 관측을 그대로 돌려보내
        기존 정책(repeated_window 등)이 계속 판단하게 합니다(fail-closed).
        """
        if progressed or self._snapshot_requires_expansion_stop(candidate):
            return candidate, progressed
        if _OFFICIAL_CONNECTION_WAIT.search(candidate.body_text):
            # 공식 접속 대기는 먹힌 클릭이 아니라 대기열입니다.
            return candidate, progressed
        refreshed = await self.dismiss_search_notice(state.accumulated, observe_current=True)
        if refreshed is state.accumulated:
            return candidate, progressed
        try:
            more = await self._port._find_exact_visible("a", "더보기")
        except LookupError:
            return candidate, progressed
        logger.info(
            "KORAIL 클릭이 오버레이에 먹힌 정황으로 목록 확장을 한 번 재시도합니다 "
            "event=result_expansion_retried rows=%d",
            len(state.accumulated.rows),
        )
        await more.click()
        return await self._port._wait_for_result_growth(set(state.seen_identities))

    async def wait_for_result_growth(
        self,
        previous_rows: set[tuple[str, str, str]],
    ) -> tuple[PydollPageSnapshot, bool]:
        started_at = self._monotonic()
        growth_deadline = started_at + min(self._timeout_seconds, _RESULT_GROWTH_TIMEOUT_SECONDS)
        # 공식 접속 대기 중에는 페이지가 멈춘 것이 아니라 줄을 서 있는 상태입니다. 짧은
        # 성장 대기로 끊으면 남은 열차를 통째로 잃은 목록이 완전한 결과처럼 반환됩니다.
        connection_wait_deadline = started_at + _OFFICIAL_CONNECTION_WAIT_TIMEOUT_SECONDS
        saw_official_wait = False
        last = await self._port._snapshot()
        while True:
            if self._snapshot_requires_expansion_stop(last):
                return last, False
            waiting_for_official_connection = bool(_OFFICIAL_CONNECTION_WAIT.search(last.body_text))
            if waiting_for_official_connection:
                saw_official_wait = True
                publish_search_progress("official_queue")
            current_rows = {self._train_row_identity(row) for row in last.rows}
            if current_rows - previous_rows and not waiting_for_official_connection:
                publish_search_progress("searching")
                return last, True
            deadline = connection_wait_deadline if saw_official_wait else growth_deadline
            if self._monotonic() >= deadline:
                if saw_official_wait:
                    logger.warning(
                        "KORAIL 공식 접속 대기가 조회 예산 안에 끝나지 않았습니다 "
                        "event=official_connection_wait_timeout rows=%d",
                        len(last.rows),
                    )
                return last, False
            await self._sleep(0.25)
            last = await self._port._snapshot()

    async def snapshot(self) -> PydollPageSnapshot:
        script = """
            (() => {
              const visible = (element) => {
                const style = getComputedStyle(element);
                const rect = element.getBoundingClientRect();
                return style.display !== 'none' && style.visibility !== 'hidden'
                  && rect.width > 0 && rect.height > 0;
              };
              return {
                body: document.body?.innerText || '',
                url: window.location.href,
                title: document.title || '',
                reservationRows: (() => {
                  const normalized = (value) => (value || '').replace(/\\s+/g, ' ').trim();
                  const action = Array.from(document.querySelectorAll('button,a'))
                    .filter(visible)
                    .filter((item) => normalized(item.innerText) === '결제/발권');
                  const rows = [];
                  for (const control of action) {
                    let current = control.parentElement;
                    let best = null;
                    for (let depth = 0; current && depth < 9; depth += 1) {
                      const text = current.innerText || '';
                      if (text.includes('예약취소') && text.includes('예약변경') &&
                          text.includes('결제/발권') && text.includes('→') &&
                          (text.match(/\\b\\d{2}:\\d{2}\\b/g) || []).length >= 2) {
                        best = current;
                        break;
                      }
                      current = current.parentElement;
                    }
                    if (best && !rows.includes(best)) rows.push(best);
                  }
                  return rows.map((row) => row.innerText || '');
                })(),
                protectionTexts: Array.from(document.querySelectorAll(
                  __PROTECTION_SURFACE_SELECTOR__
                )).filter(visible).map((item) => item.innerText),
                rows: Array.from(document.querySelectorAll('li.tckList')).filter(visible)
                  .map((row) => ({
                    kind: row.querySelector('.tck_inner .tit_box')?.innerText || '',
                    number: row.querySelector('.tck_inner .tit_box .num')?.innerText || '',
                    route: row.querySelector('.tck_inner .data_box.right')?.innerText || '',
                    fullText: row.innerText || '',
                    seats: Array.from(row.querySelectorAll('.tck_inner .price_box'))
                      .filter(visible).map((box) => ({
                        text: box.innerText,
                        classes: Array.from(new Set([
                          ...box.classList,
                          ...Array.from(box.querySelectorAll('.sold_out,.sold_out_soon'))
                            .flatMap((item) => Array.from(item.classList)),
                        ])),
                      })),
                  })),
              };
            })()
            """.replace(
            "__PROTECTION_SURFACE_SELECTOR__",
            repr(self._protection_surface_selector),
        )
        response = await self._execute_script(script, return_by_value=True)
        if not isinstance(response, Mapping):
            raise TypeError("script response is not a mapping")
        # Tab.execute_script can return an error envelope instead of raising.
        # Do not retain the CDP message or treat arbitrary failures as navigation.
        error = response.get("error")
        if (
            isinstance(error, Mapping)
            and error.get("code") == -32000
            and error.get("message")
            in (
                "Execution context was destroyed.",
                "Cannot find context with specified id",
            )
        ):
            raise PageContextLost()
        if "error" in response:
            raise ValueError("snapshot evaluation failed")
        value = response["result"]["result"]["value"]
        return PydollPageSnapshot(
            body_text=str(value["body"]),
            url=str(value["url"]),
            title=str(value["title"]),
            reservation_rows=tuple(str(item) for item in value["reservationRows"]),
            protection_texts=tuple(str(item) for item in value["protectionTexts"]),
            network_responses=tuple(self._network_responses()),
            rows=tuple(
                PydollTrainRow(
                    kind_text=str(row["kind"]),
                    train_number=str(row["number"]),
                    route_text=str(row["route"]),
                    seats=tuple(
                        PydollSeatBox(
                            text=str(box["text"]),
                            classes=frozenset(str(item) for item in box["classes"]),
                        )
                        for box in row["seats"]
                    ),
                    full_text=str(row["fullText"]),
                )
                for row in value["rows"]
            ),
        )

    async def issued_ticket_snapshot(self) -> PydollIssuedTicketListSnapshot:
        """Read only redacted, card-scoped MyTicket fields from the current page."""

        script = r"""
            (() => {
              const normalized = (value) => (value || '').replace(/\s+/g, ' ').trim();
              const visible = (element) => {
                if (!element) return false;
                const style = getComputedStyle(element);
                const rect = element.getBoundingClientRect();
                return style.display !== 'none' && style.visibility !== 'hidden'
                  && rect.width > 0 && rect.height > 0;
              };
              const serviceDate = (value) => {
                const match = normalized(value).match(
                  /(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일/
                );
                if (!match) return null;
                return `${match[1]}-${match[2].padStart(2, '0')}-${match[3].padStart(2, '0')}`;
              };
              const serviceTime = (value) => {
                const match = normalized(value).match(/(?:^|\s)(\d{1,2}):(\d{2})(?:\s|$)/);
                if (!match) return null;
                const hour = Number(match[1]);
                const minute = Number(match[2]);
                if (hour > 23 || minute > 59) return null;
                return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
              };
              const station = (element) => normalized(element?.innerText).replace(/역$/, '');
              const cards = Array.from(
                document.querySelectorAll('.tck_info-wrap.type_default')
              ).filter(visible);
              const tickets = cards.map((card) => {
                const journeys = Array.from(card.querySelectorAll('.train_list-wrap'))
                  .filter(visible);
                const seatLists = Array.from(card.querySelectorAll(
                  'ul.list-table[data-krl-name="ticketSeatInfo"]'
                )).filter(visible);
                if (journeys.length !== 1 || seatLists.length !== 1) return null;
                const journey = journeys[0];
                const trainText = normalized(
                  journey.querySelector('.my-ticket__trn-ticket-trn-name')?.innerText
                );
                const trainMatch = trainText.match(/\d{1,5}/);
                const seatText = normalized(seatLists[0].innerText);
                const carMatch = seatText.match(
                  /(?:호차번호|호차)\s*[:：]?\s*(\d{1,3})(?:\s*호차)?/
                ) || seatText.match(/(?:^|\s)(\d{1,3})\s*호차(?:\s|$)/);
                const seatMatch = seatText.match(
                  /(?:좌석번호|좌석)\s*[:：]?\s*(\d{1,3}\s*[A-D])(?:\s|$)/i
                );
                const ticketCountText = normalized(
                  card.querySelector('.my-ticket__trn-ticket-ticket-num .data')?.innerText
                );
                const groupText = normalized(
                  card.querySelector('.tck_group-count')?.innerText
                );
                const passengerMatch = ticketCountText.match(/^(\d{1,2})(?:\s*(?:명|매|석))?$/)
                  || groupText.match(/(\d{1,2})\s*(?:명|매|석)/);
                const routeText = normalized(
                  journey.querySelector('.route_wrap')?.innerText
                );
                const seatClass = routeText.includes('특실')
                  ? 'first'
                  : (routeText.includes('일반실') ? 'standard' : null);
                const cardText = normalized(card.innerText);
                const transferred = (
                  card.querySelector('.tit_wrap .gift') !== null
                  || /받은\s*승차권/.test(cardText)
                  || /(?:전송|전달)\s*(?:받은|된)\s*승차권/.test(cardText)
                  || /승차권을\s*(?:전송|전달)\s*받/.test(cardText)
                );
                return {
                  serviceDate: serviceDate(card.querySelector('.tit_wrap .date')?.innerText),
                  trainNumber: trainMatch ? trainMatch[0] : null,
                  origin: station(journey.querySelector('.top_box .st_box strong.name')),
                  destination: station(journey.querySelector('.top_box .en_box strong.name')),
                  departureTime: serviceTime(
                    journey.querySelector('.top_box .st_box strong.time')?.innerText
                  ),
                  arrivalTime: serviceTime(
                    journey.querySelector('.top_box .en_box strong.time')?.innerText
                  ),
                  seatClass,
                  passengerCount: passengerMatch ? Number(passengerMatch[1]) : null,
                  carNumber: carMatch ? carMatch[1] : null,
                  seatNumber: seatMatch ? seatMatch[1].replace(/\s+/g, '').toUpperCase() : null,
                  returned: /반환\s*완료/.test(cardText),
                  operationStopped: /운행\s*중지/.test(cardText),
                  transferred,
                };
              });
              const pageText = document.body?.innerText || '';
              const protectionDetected = (
                /code\s*:?\s*-?\s*(?:8002|8003|1405)|macro_err1|captcha|netfunnel/i.test(
                  pageText
                )
                || /비정상\s*접근|미허가\s*도구/i.test(pageText)
              );
              return {
                url: window.location.href,
                cardCount: cards.length,
                emptyStateVisible: Array.from(document.querySelectorAll(
                  '.tck_confirm_no-data .wrapTop .tit'
                )).filter(visible).some((item) => (
                  normalized(item.innerText) === '발권하신 승차권이 없습니다.'
                )),
                protectionDetected,
                tickets,
              };
            })()
        """
        response = await self._execute_script(script, return_by_value=True)
        return _issued_ticket_snapshot_from_script_response(
            response,
            network_responses=tuple(self._network_responses()),
        )

    async def reservation_list_snapshot(self) -> PydollReservationListSnapshot:
        """Read every visible reservation card through a redacted completeness boundary."""

        script = r"""
            (() => {
              const normalized = (value) => (value || '').replace(/\s+/g, ' ').trim();
              const visible = (element) => {
                if (!element) return false;
                const style = getComputedStyle(element);
                const rect = element.getBoundingClientRect();
                return style.display !== 'none' && style.visibility !== 'hidden'
                  && rect.width > 0 && rect.height > 0;
              };
              const identityBearing = (element) => {
                const text = normalized(element?.innerText);
                const controls = Array.from(element?.querySelectorAll?.('button,a') || [])
                  .filter(visible).map((item) => normalized(item.innerText));
                return /(?:→|->)/.test(text)
                  && /20\d{2}(?:년|[-./])/.test(text)
                  && (text.match(/(?<!\d)\d{1,2}:\d{2}(?!\d)/g) || []).length >= 2
                  && (
                    /(?:KTX(?:-[가-힣A-Za-z]+)?|ITX-[가-힣A-Za-z]+|새마을|무궁화|누리로)\s*0*\d{1,5}/i
                      .test(text)
                    || ['예약취소', '예약변경', '결제/발권']
                      .some((label) => controls.includes(label))
                  );
              };
              const allIdentityElements = Array.from(document.querySelectorAll(
                '.tck_info-wrap, li, article, [role="listitem"], section, div'
              )).filter(visible).filter(identityBearing);
              const seeds = allIdentityElements.filter((element) => (
                !allIdentityElements.some((candidate) => (
                  candidate !== element && element.contains(candidate)
                ))
              ));
              const cards = seeds.map((seed) => {
                let current = seed;
                for (let depth = 0; current?.parentElement && depth < 9; depth += 1) {
                  const parent = current.parentElement;
                  const containedSeedCount = seeds.filter((candidate) => (
                    parent.contains(candidate)
                  )).length;
                  if (containedSeedCount !== 1) break;
                  const controls = Array.from(parent.querySelectorAll('button,a'))
                    .filter(visible).map((item) => normalized(item.innerText));
                  if (identityBearing(parent) && ['예약취소', '예약변경', '결제/발권']
                    .every((label) => controls.includes(label))) {
                    current = parent;
                    break;
                  }
                  if (!identityBearing(parent)) break;
                  current = parent;
                }
                return current;
              }).filter((card, index, values) => values.indexOf(card) === index);
              const redact = (card) => {
                const text = normalized(card.innerText);
                const train = text.match(
                  /(?:KTX(?:-[가-힣A-Za-z]+)?|ITX-[가-힣A-Za-z]+|새마을|무궁화|누리로)\s*0*\d{1,5}/i
                );
                const route = text.match(
                  /([가-힣A-Za-z0-9().-]{1,30})역?\s*(?:→|->)\s*([가-힣A-Za-z0-9().-]{1,30})역?/
                );
                const serviceDate = text.match(
                  /20\d{2}(?:년\s*\d{1,2}월\s*\d{1,2}일|[-./]\s*\d{1,2}[-./]\s*\d{1,2})/
                );
                const times = text.match(/(?<!\d)\d{1,2}:\d{2}(?!\d)/g) || [];
                const passenger = text.match(/\d{1,2}\s*(?:명|매)/);
                if (!train || !route || !serviceDate || times.length < 2 || !passenger) {
                  return null;
                }
                const controls = Array.from(card.querySelectorAll('button,a'))
                  .filter(visible).map((item) => normalized(item.innerText));
                const actions = ['예약취소', '예약변경', '결제/발권']
                  .filter((label) => controls.includes(label));
                const deadline = text.match(
                  /결제\s*(?:기한|마감)\s*[:：]?\s*20\d{2}[-./년]\s*\d{1,2}[-./월]\s*\d{1,2}일?(?:\s*[.]\s*|\s+)\d{1,2}:\d{2}/
                );
                return [
                  train[0], `${route[1]} → ${route[2]}`, serviceDate[0],
                  `${times[0].trim()} → ${times[1].trim()}`, passenger[0],
                  ...actions, ...(deadline ? [deadline[0]] : []),
                ].join(' ');
              };
              const pageText = document.body?.innerText || '';
              const visibleTexts = Array.from(document.querySelectorAll('h1,h2,h3,p,div,li'))
                .filter(visible).map((item) => normalized(item.innerText));
              return {
                url: window.location.href,
                cardCount: cards.length,
                rows: cards.map(redact),
                pageMarkerVisible: visibleTexts.some((text) => (
                  /예약\s*승차권\s*조회|승차권\s*예약\s*조회/.test(text)
                )),
                explicitEmptyVisible: visibleTexts.some((text) => (
                  /예약(?:된|\s*승차권|\s*내역).{0,20}(?:없어요|없습니다|없음)|조회된\s*예약.{0,20}없/.test(text)
                )),
                loadingVisible: Array.from(document.querySelectorAll(
                  '[aria-busy="true"],[role="progressbar"],.loading,.spinner,.skeleton'
                )).some(visible),
                protectionDetected: (
                  /code\s*:?\s*-?\s*(?:8002|8003|1405)|macro_err1|captcha|netfunnel/i
                    .test(pageText)
                ),
              };
            })()
        """
        response = await self._execute_script(script, return_by_value=True)
        return _reservation_list_snapshot_from_script_response(
            response,
            network_responses=tuple(self._network_responses()),
        )


_ISSUED_TICKET_FIELDS = frozenset(
    {
        "serviceDate",
        "trainNumber",
        "origin",
        "destination",
        "departureTime",
        "arrivalTime",
        "seatClass",
        "passengerCount",
        "carNumber",
        "seatNumber",
        "returned",
        "operationStopped",
        "transferred",
    }
)
_REDACTED_RESERVATION_ROW = re.compile(
    r"^(?:KTX(?:-[가-힣A-Za-z]+)?|ITX-[가-힣A-Za-z]+|새마을|무궁화|누리로)\s*0*\d{1,5} "
    r"[가-힣A-Za-z0-9().-]{1,30}\s*→\s*[가-힣A-Za-z0-9().-]{1,30} "
    r"20\d{2}(?:년\s*\d{1,2}월\s*\d{1,2}일|[-./]\s*\d{1,2}[-./]\s*\d{1,2}) "
    r"\d{1,2}:\d{2}\s*→\s*\d{1,2}:\d{2} \d{1,2}\s*(?:명|매)"
    r"(?: 예약취소)?(?: 예약변경)?(?: 결제/발권)?"
    r"(?: 결제\s*(?:기한|마감)\s*[:：]?\s*20\d{2}[-./년]\s*\d{1,2}"
    r"[-./월]\s*\d{1,2}일?(?:\s*[.]\s*|\s+)\d{1,2}:\d{2})?$"
)


def _reservation_list_snapshot_from_script_response(
    response: object,
    *,
    network_responses: tuple[tuple[int, str], ...],
) -> PydollReservationListSnapshot:
    if not isinstance(response, Mapping):
        raise TypeError("reservation-list script response is not a mapping")
    try:
        value = response["result"]["result"]["value"]
    except (KeyError, TypeError) as error:
        raise TypeError("reservation-list script response has an invalid shape") from error
    if not isinstance(value, Mapping) or set(value) != {
        "url",
        "cardCount",
        "rows",
        "pageMarkerVisible",
        "explicitEmptyVisible",
        "loadingVisible",
        "protectionDetected",
    }:
        raise TypeError("reservation-list script value has an invalid shape")
    url = value.get("url")
    card_count = value.get("cardCount")
    raw_rows = value.get("rows")
    flags = tuple(
        value.get(name)
        for name in (
            "pageMarkerVisible",
            "explicitEmptyVisible",
            "loadingVisible",
            "protectionDetected",
        )
    )
    if not isinstance(url, str) or len(url) > 2048:
        raise TypeError("reservation-list URL is invalid")
    if isinstance(card_count, bool) or not isinstance(card_count, int) or card_count < 0:
        raise TypeError("reservation-list card count is invalid")
    if not isinstance(raw_rows, list) or len(raw_rows) != card_count:
        raise TypeError("reservation-list rows are invalid")
    if any(not isinstance(flag, bool) for flag in flags):
        raise TypeError("reservation-list page flags are invalid")
    rows = tuple(
        row
        for row in raw_rows
        if isinstance(row, str)
        and len(row) <= 500
        and _REDACTED_RESERVATION_ROW.fullmatch(row) is not None
    )
    malformed_card_count = card_count - len(rows)
    page_marker_visible, explicit_empty_visible, loading_visible, protection_detected = flags
    assert isinstance(page_marker_visible, bool)
    assert isinstance(explicit_empty_visible, bool)
    assert isinstance(loading_visible, bool)
    assert isinstance(protection_detected, bool)
    return PydollReservationListSnapshot(
        url=url,
        reservation_rows=rows,
        rendered_card_count=card_count,
        malformed_card_count=malformed_card_count,
        page_marker_visible=page_marker_visible,
        explicit_empty_visible=explicit_empty_visible,
        loading_visible=loading_visible,
        protection_detected=protection_detected,
        network_responses=network_responses,
    )


def _issued_ticket_snapshot_from_script_response(
    response: object,
    *,
    network_responses: tuple[tuple[int, str], ...],
) -> PydollIssuedTicketListSnapshot:
    if not isinstance(response, Mapping):
        raise TypeError("issued-ticket script response is not a mapping")
    outer = response.get("result")
    if not isinstance(outer, Mapping):
        raise TypeError("issued-ticket script result is not a mapping")
    inner = outer.get("result")
    if not isinstance(inner, Mapping):
        raise TypeError("issued-ticket script inner result is not a mapping")
    value = inner.get("value")
    if not isinstance(value, Mapping) or set(value) != {
        "url",
        "cardCount",
        "emptyStateVisible",
        "protectionDetected",
        "tickets",
    }:
        raise TypeError("issued-ticket script value has an invalid shape")

    url = value.get("url")
    card_count = value.get("cardCount")
    empty_state_visible = value.get("emptyStateVisible")
    protection_detected = value.get("protectionDetected")
    raw_tickets = value.get("tickets")
    if not isinstance(url, str) or len(url) > 2048:
        raise TypeError("issued-ticket URL is invalid")
    if isinstance(card_count, bool) or not isinstance(card_count, int) or card_count < 0:
        raise TypeError("issued-ticket card count is invalid")
    if not isinstance(empty_state_visible, bool) or not isinstance(protection_detected, bool):
        raise TypeError("issued-ticket page flags are invalid")
    if not isinstance(raw_tickets, list) or len(raw_tickets) != card_count:
        raise TypeError("issued-ticket cards are invalid")

    tickets: list[PydollIssuedTicketSummary] = []
    malformed_card_count = 0
    for item in raw_tickets:
        parsed = _issued_ticket_from_value(item)
        if parsed is None:
            malformed_card_count += 1
        else:
            tickets.append(parsed)
    if malformed_card_count:
        tickets = []
        malformed_card_count = card_count
    return PydollIssuedTicketListSnapshot(
        url=url,
        tickets=tuple(tickets),
        rendered_card_count=card_count,
        malformed_card_count=malformed_card_count,
        empty_state_visible=empty_state_visible,
        protection_detected=protection_detected,
        network_responses=network_responses,
    )


def _issued_ticket_from_value(value: object) -> PydollIssuedTicketSummary | None:
    if not isinstance(value, Mapping) or set(value) != _ISSUED_TICKET_FIELDS:
        return None
    string_fields = {
        name: value.get(name)
        for name in (
            "serviceDate",
            "trainNumber",
            "origin",
            "destination",
            "departureTime",
            "arrivalTime",
            "seatClass",
            "carNumber",
            "seatNumber",
        )
    }
    if any(not isinstance(field, str) for field in string_fields.values()):
        return None
    passenger_count = value.get("passengerCount")
    flags = (
        value.get("returned"),
        value.get("operationStopped"),
        value.get("transferred"),
    )
    if (
        isinstance(passenger_count, bool)
        or not isinstance(passenger_count, int)
        or any(not isinstance(flag, bool) for flag in flags)
    ):
        return None
    try:
        service_date_text = string_fields["serviceDate"]
        departure_time_text = string_fields["departureTime"]
        arrival_time_text = string_fields["arrivalTime"]
        train_number = string_fields["trainNumber"]
        origin = string_fields["origin"]
        destination = string_fields["destination"]
        seat_class = string_fields["seatClass"]
        car_number = string_fields["carNumber"]
        seat_number = string_fields["seatNumber"]
        assert isinstance(service_date_text, str)
        assert isinstance(departure_time_text, str)
        assert isinstance(arrival_time_text, str)
        assert isinstance(train_number, str)
        assert isinstance(origin, str)
        assert isinstance(destination, str)
        assert isinstance(seat_class, str)
        assert isinstance(car_number, str)
        assert isinstance(seat_number, str)
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", service_date_text) is None:
            return None
        if (
            re.fullmatch(r"\d{2}:\d{2}", departure_time_text) is None
            or re.fullmatch(r"\d{2}:\d{2}", arrival_time_text) is None
        ):
            return None
        if re.fullmatch(r"\d{1,5}", train_number) is None:
            return None
        if seat_class not in {"standard", "first"}:
            return None
        returned, operation_stopped, transferred = flags
        if (
            not isinstance(returned, bool)
            or not isinstance(operation_stopped, bool)
            or not isinstance(transferred, bool)
        ):
            return None
        return PydollIssuedTicketSummary(
            service_date=date.fromisoformat(service_date_text),
            train_number=train_number,
            origin=origin.strip(),
            destination=destination.strip(),
            departure_time=clock_time.fromisoformat(departure_time_text),
            arrival_time=clock_time.fromisoformat(arrival_time_text),
            seat_class=cast(Literal["standard", "first"], seat_class),
            passenger_count=passenger_count,
            car_number=car_number.strip(),
            seat_number=seat_number.strip().upper(),
            returned=returned,
            operation_stopped=operation_stopped,
            transferred=transferred,
        )
    except (TypeError, ValueError):
        return None
