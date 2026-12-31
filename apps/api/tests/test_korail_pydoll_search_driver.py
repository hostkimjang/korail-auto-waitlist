from __future__ import annotations

import ast
import asyncio
import logging
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

import rail_waitlist.korail_pydoll_browser as browser_module
import rail_waitlist.korail_sidecar.pydoll.search_driver as search_driver_module
from rail_waitlist.korail_browser_automation import BrowserSourceUnavailable
from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_pydoll_contracts import PydollPageSnapshot, PydollTrainRow
from rail_waitlist.korail_sidecar.pydoll.page_contracts import PydollReservationListSnapshot
from rail_waitlist.korail_sidecar.pydoll.page_safety import classify_pydoll_page_block
from rail_waitlist.korail_sidecar.pydoll.search_notice import OBSERVE_NOTICE_SCRIPT
from rail_waitlist.korail_sidecar.pydoll.search_snapshot_policy import (
    snapshot_requires_expansion_stop,
)
from rail_waitlist.korail_sidecar.search_progress import SearchProgress, bind_search_progress


class _ClickControl:
    _object_id = "click-control-object"

    def __init__(self) -> None:
        self.clicks = 0

    @property
    async def bounds(self) -> list[float]:
        return [100.0, 50.0, 120.0, 50.0, 120.0, 70.0, 100.0, 70.0]

    async def click(self) -> None:
        self.clicks += 1


class _TextClickControl(_ClickControl):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.label = text

    @property
    async def text(self) -> str:
        return self.label


@pytest.mark.asyncio
async def test_search_driver_resolves_submit_seam_after_session_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    click_exact = AsyncMock()
    monkeypatch.setattr(session, "_click_exact_text", click_exact)

    await session.submit_once()

    with pytest.raises(BrowserSourceUnavailable) as exc_info:
        await session.submit_once()
    assert exc_info.value.stage == "submit_button"
    click_exact.assert_awaited_once_with("button", "열차 조회")


@pytest.mark.asyncio
async def test_search_driver_resolves_snapshot_and_readback_seams_after_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    snapshot = PydollPageSnapshot(body_text="KORAIL", rows=())
    snapshot_reader = AsyncMock(
        side_effect=[
            snapshot,
            PydollPageSnapshot(
                body_text="KORAIL",
                rows=(),
                network_responses=((403, "document"),),
            ),
        ]
    )
    evaluate_value = AsyncMock(
        side_effect=lambda selector: {
            "input[name='txtGoStart']": "대전",
            "#startDate": "2026-08-02(일) 06:00",
        }[selector]
    )
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)
    monkeypatch.setattr(session, "_evaluate_value", evaluate_value)

    assert await session.current_station("departure") == "대전"
    assert await session.current_schedule() == (date(2026, 8, 2), 6)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None
    result = await session.wait_for_result()

    assert result.network_responses == ((403, "document"),)
    assert snapshot_reader.await_count == 2


@pytest.mark.asyncio
async def test_search_driver_returns_maintenance_snapshot_without_waiting_for_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    outage = PydollPageSnapshot(
        body_text="점검 안내",
        rows=(),
        url="https://www.korail.com/rejectservice_job.html",
    )
    snapshot_reader = AsyncMock(return_value=outage)
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None

    assert await session.wait_for_result() == outage
    snapshot_reader.assert_awaited_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_partial_rows", [False, True])
async def test_wait_result_returns_business_failure_immediately_even_with_partial_rows(
    monkeypatch: pytest.MonkeyPatch, with_partial_rows: bool
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    row = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    failed = PydollPageSnapshot(
        "해당 스케줄에 운행하는 열차가 없습니다.",
        (row,) if with_partial_rows else (),
        network_responses=((500, "business_xhr"),),
    )
    reader = AsyncMock(return_value=failed)
    monkeypatch.setattr(session, "_snapshot", reader)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None
    session._search_driver._sleep = AsyncMock()

    assert await session.wait_for_result() == failed

    reader.assert_awaited_once_with()
    session._search_driver._sleep.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "network_failure", [(500, "business_xhr"), (429, "fetch"), (403, "document")]
)
async def test_confirmed_network_failure_preempts_official_connection_queue(
    monkeypatch: pytest.MonkeyPatch, network_failure: tuple[int, str]
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    failed = PydollPageSnapshot(
        "서비스 연결대기 중입니다", (), network_responses=(network_failure,)
    )
    reader = AsyncMock(return_value=failed)
    monkeypatch.setattr(session, "_snapshot", reader)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None
    session._search_driver._sleep = AsyncMock()
    progress: list[SearchProgress] = []

    with bind_search_progress(progress.append):
        assert await session.wait_for_result() == failed

    reader.assert_awaited_once_with()
    session._search_driver._sleep.assert_not_awaited()
    assert progress == []


@pytest.mark.asyncio
async def test_watch_completion_never_overrides_protection_on_the_last_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    last = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    initial = PydollPageSnapshot("조회 결과", (first,))
    denied = PydollPageSnapshot("CODE -8003", (first, last))
    more = _ClickControl()
    monkeypatch.setattr(session, "_find_exact_visible", AsyncMock(return_value=more))
    monkeypatch.setattr(session, "_wait_for_result_growth", AsyncMock(return_value=(denied, True)))
    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )
    attempted = []

    def complete(snapshot: PydollPageSnapshot) -> bool:
        attempted.append(snapshot.body_text)
        return last in snapshot.rows

    assert await session.expand_results(initial, 1, complete=complete) == denied
    assert more.clicks == 1
    assert attempted == ["조회 결과"]


@pytest.mark.asyncio
async def test_expand_results_stops_after_one_business_failure_with_partial_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    row = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    initial = PydollPageSnapshot("조회 결과", (row,))
    failed = PydollPageSnapshot("조회 결과", (row,), network_responses=((500, "business_xhr"),))
    more = _ClickControl()
    finder = AsyncMock(return_value=more)
    growth = AsyncMock(return_value=(failed, False))
    monkeypatch.setattr(session, "_find_exact_visible", finder)
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)
    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )

    assert await session.expand_results(initial, 19) == failed

    assert more.clicks == 1
    finder.assert_awaited_once()
    growth.assert_awaited_once()


@pytest.mark.asyncio
async def test_result_wait_reports_actual_queue_and_ignores_rows_behind_overlay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    row = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    waiting = PydollPageSnapshot("서비스 연결대기 중입니다", (row,))
    ready = PydollPageSnapshot("조회 결과", (row,))
    reader = AsyncMock(side_effect=[waiting, ready])
    monkeypatch.setattr(session, "_snapshot", reader)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None
    session._search_driver._sleep = AsyncMock()
    progress: list[SearchProgress] = []

    with bind_search_progress(progress.append):
        result = await session.wait_for_result()

    assert result == ready
    assert reader.await_count == 2
    assert progress == [SearchProgress(state="official_queue"), SearchProgress(state="searching")]


@pytest.mark.asyncio
async def test_session_open_returns_initial_maintenance_page_before_control_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    session._tab = SimpleNamespace(go_to=AsyncMock())
    outage = PydollPageSnapshot(
        body_text="점검 안내",
        rows=(),
        url="https://www.korail.com/rejectservice_job.html",
    )
    snapshot_reader = AsyncMock(return_value=outage)
    wait_for_control = AsyncMock()
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)
    monkeypatch.setattr(session, "_wait_for_exact_text", wait_for_control)

    assert await session.open() == outage
    wait_for_control.assert_not_awaited()


@pytest.mark.asyncio
async def test_session_open_classifies_maintenance_dom_after_load_signal_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page_load_timeout = type("PageLoadTimeout", (Exception,), {"__module__": "pydoll.exceptions"})
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    session._tab = SimpleNamespace(go_to=AsyncMock(side_effect=page_load_timeout()))
    outage = PydollPageSnapshot(
        body_text="점검 안내",
        rows=(),
        url="https://www.korail.com/rejectservice_job.html",
    )
    snapshot_reader = AsyncMock(return_value=outage)
    wait_for_control = AsyncMock()
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)
    monkeypatch.setattr(session, "_wait_for_exact_text", wait_for_control)

    assert await session.open() == outage
    snapshot_reader.assert_awaited_once_with()
    wait_for_control.assert_not_awaited()


@pytest.mark.asyncio
async def test_reservation_list_reader_waits_past_loading_until_explicit_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    session._tab = SimpleNamespace(go_to=AsyncMock())
    loading = PydollReservationListSnapshot(
        url="https://www.korail.com/ticket/reservation/list",
        page_marker_visible=True,
        explicit_empty_visible=True,
        loading_visible=True,
    )
    ready = PydollReservationListSnapshot(
        url="https://www.korail.com/ticket/reservation/list",
        page_marker_visible=True,
        explicit_empty_visible=True,
    )
    reader = AsyncMock(side_effect=[loading, ready, ready])
    monkeypatch.setattr(session._search_driver, "reservation_list_snapshot", reader)

    result = await session.read_reservation_list()

    assert result.stable_observation is True
    assert result.official_read_completed is True
    assert reader.await_count == 3
    session._tab.go_to.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_driver_resolves_station_helpers_after_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    trigger = _TextClickControl("출발역 선택")
    target = _ClickControl()
    dialog = SimpleNamespace(text=asyncio.sleep(0, result="기차역 조회"))
    find_exact = AsyncMock(return_value=target)
    # Trigger lookup, station dialog, then the readback poll sees it closed.
    visible_elements = AsyncMock(side_effect=[[trigger], [dialog], [], []])
    monkeypatch.setattr(session, "_find_exact_visible", find_exact)
    monkeypatch.setattr(session, "_visible_elements", visible_elements)
    monkeypatch.setattr(session, "_snapshot", AsyncMock(return_value=PydollPageSnapshot("", ())))
    monkeypatch.setattr(
        session._search_driver,
        "pre_submit_snapshot",
        AsyncMock(return_value=PydollPageSnapshot("", ())),
    )
    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )

    await session.choose_station("departure", "대전")

    assert trigger.clicks == 1
    assert target.clicks == 1
    find_exact.assert_awaited_once_with("a", "대전", scope=dialog)
    assert visible_elements.await_args_list[0].args == ("button, a",)
    assert visible_elements.await_args_list[1].args == ("[role='dialog']",)
    assert await session.current_station("departure") == "대전"


@pytest.mark.asyncio
async def test_search_driver_rejects_ambiguous_station_and_date_triggers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    station = _TextClickControl("출발역 선택")
    date_trigger = _ClickControl()
    visible = AsyncMock(side_effect=[[station, station], [date_trigger, date_trigger]])
    monkeypatch.setattr(session, "_visible_elements", visible)

    with pytest.raises(BrowserSourceUnavailable) as station_error:
        await session._search_driver._station_trigger("출발역 선택")
    with pytest.raises(BrowserSourceUnavailable) as date_error:
        await session._search_driver._date_trigger()

    assert station_error.value.stage == "station_trigger"
    assert date_error.value.stage == "departure_date_trigger_ambiguous"
    assert station.clicks == 0
    assert date_trigger.clicks == 0
    assert [call.args for call in visible.await_args_list] == [
        ("button, a",),
        ("button[title='출발일'], a[title='출발일']",),
    ]


@pytest.mark.asyncio
async def test_search_driver_resolves_result_growth_seam_after_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    grown = PydollPageSnapshot(body_text="조회 결과", rows=(first, second))
    more = _ClickControl()
    find_exact = AsyncMock(side_effect=[more, LookupError("더보기")])
    growth = AsyncMock(return_value=(grown, True))
    monkeypatch.setattr(session, "_find_exact_visible", find_exact)
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)

    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )
    result = await session.expand_results(initial, 19)

    assert result.rows == (first, second)
    assert more.clicks == 1
    assert find_exact.await_count == 2
    growth.assert_awaited_once_with({("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")})


@pytest.mark.asyncio
async def test_result_growth_evaluates_snapshot_read_at_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    snapshot_reader = AsyncMock(
        side_effect=[
            PydollPageSnapshot("A", (first,)),
            PydollPageSnapshot("A+B", (first, second)),
        ]
    )
    clock = {"now": 0.0}

    def advance_clock(_delay: float) -> None:
        clock["now"] = 1.0

    sleep = AsyncMock(side_effect=advance_clock)
    session._search_driver._monotonic = Mock(side_effect=lambda: clock["now"])
    session._search_driver._sleep = sleep
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)

    snapshot, progressed = await session._wait_for_result_growth(
        {("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")}
    )

    assert progressed is True
    assert snapshot.rows == (first, second)
    sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_result_growth_keeps_waiting_through_the_official_connection_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        30_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    waiting = PydollPageSnapshot(
        body_text="서비스 연결대기 중입니다 현재 사용자가 많아 대기 중이며",
        rows=(first,),
    )
    grown = PydollPageSnapshot(body_text="조회 결과", rows=(first, second))
    snapshot_reader = AsyncMock(side_effect=[waiting, waiting, grown])
    clock = {"now": 0.0}

    def advance_clock(_delay: float) -> None:
        clock["now"] += 12.0

    session._search_driver._monotonic = Mock(side_effect=lambda: clock["now"])
    session._search_driver._sleep = AsyncMock(side_effect=advance_clock)
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)

    snapshot, progressed = await session._wait_for_result_growth(
        {("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")}
    )

    assert progressed is True
    assert snapshot.rows == (first, second)


@pytest.mark.asyncio
async def test_result_growth_keeps_queue_budget_after_wait_message_disappears(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        25_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    waiting = PydollPageSnapshot("서비스 연결대기 중입니다", (first,))
    idle = PydollPageSnapshot("조회 결과", (first,))
    grown = PydollPageSnapshot("조회 결과", (first, second))
    clock = {"now": 0.0}

    def advance_clock(_delay: float) -> None:
        clock["now"] += 12.0

    session._search_driver._monotonic = Mock(side_effect=lambda: clock["now"])
    session._search_driver._sleep = AsyncMock(side_effect=advance_clock)
    monkeypatch.setattr(session, "_snapshot", AsyncMock(side_effect=[waiting, idle, idle, grown]))

    snapshot, progressed = await session._wait_for_result_growth(
        {("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")}
    )

    assert progressed is True
    assert snapshot.rows == (first, second)


@pytest.mark.asyncio
async def test_result_growth_stops_at_the_growth_budget_without_a_connection_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        30_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    idle = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    grown = PydollPageSnapshot(body_text="조회 결과", rows=(first, second))
    snapshot_reader = AsyncMock(side_effect=[idle, idle, grown])
    clock = {"now": 0.0}

    def advance_clock(_delay: float) -> None:
        clock["now"] += 22.0

    session._search_driver._monotonic = Mock(side_effect=lambda: clock["now"])
    session._search_driver._sleep = AsyncMock(side_effect=advance_clock)
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)

    snapshot, progressed = await session._wait_for_result_growth(
        {("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")}
    )

    assert progressed is False
    assert snapshot.rows == (first,)


@pytest.mark.asyncio
async def test_expand_results_reports_a_truncated_result_list(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="rail_waitlist.korail_pydoll_browser")
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    stalled = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    more = _ClickControl()
    monkeypatch.setattr(session, "_find_exact_visible", AsyncMock(return_value=more))
    monkeypatch.setattr(
        session,
        "_wait_for_result_growth",
        AsyncMock(return_value=(stalled, False)),
    )

    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )
    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.expand_results(initial, 19)

    assert raised.value.stage == "expand_results_incomplete"
    # 대기 안내에 가려 더보기 클릭이 먹히지 않으면 같은 목록이 그대로 돌아옵니다.
    assert "event=result_expansion_stopped reason=repeated_window actions=1 rows=1" in caplog.text


@pytest.mark.asyncio
async def test_search_driver_rejects_missing_more_control_during_connection_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        25_000,
        True,
    )
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    waiting = PydollPageSnapshot("서비스 연결대기 중입니다", (first,))
    monkeypatch.setattr(session, "_find_exact_visible", AsyncMock(side_effect=LookupError()))

    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )
    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.expand_results(waiting, 19)

    assert raised.value.stage == "expand_results_incomplete"


@pytest.mark.asyncio
async def test_search_driver_stops_repeated_window_after_merging_latest_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    original = PydollTrainRow(
        "KTX 1",
        "1",
        "서울 → 대전(06:00 ~ 07:00)",
        (),
        "old",
    )
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    updated = PydollTrainRow(
        "KTX 1",
        "1",
        "서울 → 대전(06:00 ~ 07:00)",
        (),
        "latest",
    )
    controls = [_ClickControl(), _ClickControl()]
    find_exact = AsyncMock(side_effect=controls)
    growth = AsyncMock(
        side_effect=[
            (PydollPageSnapshot("B", (second,)), True),
            (PydollPageSnapshot("A latest", (updated,)), False),
        ]
    )
    monkeypatch.setattr(session, "_find_exact_visible", find_exact)
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)

    session._tab = SimpleNamespace(
        execute_script=AsyncMock(return_value={"result": {"result": {"value": "absent"}}})
    )
    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.expand_results(PydollPageSnapshot("A", (original,)), 19)

    assert raised.value.stage == "expand_results_incomplete"
    assert [control.clicks for control in controls] == [1, 1]
    assert growth.await_args_list[0].args[0] == {("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)")}
    assert growth.await_args_list[1].args[0] == {
        ("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)"),
        ("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)"),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("max_actions", [0, -1])
async def test_search_driver_skips_dom_expansion_for_nonpositive_action_limit(
    monkeypatch: pytest.MonkeyPatch,
    max_actions: int,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    initial = PydollPageSnapshot(
        "A",
        (PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ()),),
    )
    find_exact = AsyncMock()
    growth = AsyncMock()
    monkeypatch.setattr(session, "_find_exact_visible", find_exact)
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)

    result = await session.expand_results(initial, max_actions)

    assert result == initial
    find_exact.assert_not_awaited()
    growth.assert_not_awaited()


_NOTICE_OBSERVATION = {
    "state": "public_search_notice",
    "key": "S:1:late-popup",
    "target": 1,
    "close_index": 0,
    "control_count": 1,
}


class _LatePopupWorld:
    """운영에서 관측된 경합을 스크립트한다: 프로모션 팝업이 행 렌더 뒤에 마운트된다.

    관찰 스크립트는 히트 테스트 호출이 한 번이라도 일어난 뒤에야 공지를 제공한다.
    수정 전 코드(가드 없음)에는 히트 테스트가 없어 공지가 전혀 등장하지 않고,
    운영 시그니처와 동일한 repeated_window(actions=1) 실패가 재현된다.
    히트 테스트 응답은 클릭 좌표 위 오버레이 가림을 나타낸다.
    """

    def __init__(
        self,
        *,
        hit_responses: list[object],
        gate_notice_on_hit: bool = True,
    ) -> None:
        self.hit_responses = list(hit_responses)
        self.gate_notice_on_hit = gate_notice_on_hit
        self.hit_calls = 0
        self.popup_closed = False
        self._notice_phase = 0

    async def execute_script(self, script: str, *, return_by_value: bool) -> object:
        if script == OBSERVE_NOTICE_SCRIPT:
            if self._notice_phase == 0:
                if not self.gate_notice_on_hit or self.hit_calls == 0:
                    value: object = "absent"
                else:
                    self._notice_phase = 1
                    value = dict(_NOTICE_OBSERVATION)
            elif self._notice_phase == 1:
                # 해제 검증 재관찰은 첫 관찰과 값이 같아야 한다(값 동등 dataclass).
                self._notice_phase = 2
                value = dict(_NOTICE_OBSERVATION)
            else:
                value = "absent"
            return {"result": {"result": {"value": value}}}
        if "elementFromPoint" in script and "더보기" in script:
            self.hit_calls += 1
            scripted = (
                self.hit_responses.pop(0)
                if self.hit_responses
                else {"found": True, "covered": False}
            )
            if isinstance(scripted, Exception):
                raise scripted
            return {"result": {"result": {"value": scripted}}}
        return {"result": {"result": {"value": "absent"}}}

    async def _execute_command(self, command: dict[str, object]) -> object:
        """DOM hit-test fake for ``_more_button_click_is_covered``.

        Consumes the same ``hit_responses`` queue as the legacy script fake:
        ``covered`` maps to a topmost overlay node (different backend id),
        otherwise the hit is the button itself.
        """

        method = command["method"]
        if method == "Page.getLayoutMetrics":
            return {"result": {"visualViewport": {"pageX": 0, "pageY": 0}}}
        if method == "DOM.getNodeForLocation":
            self.hit_calls += 1
            scripted = (
                self.hit_responses.pop(0)
                if self.hit_responses
                else {"found": True, "covered": False}
            )
            if isinstance(scripted, Exception):
                raise scripted
            assert isinstance(scripted, dict)
            self._hit_backend = 99 if scripted.get("covered") else 7
            return {"result": {"nodeId": 42}}
        if method == "DOM.describeNode":
            params = command["params"]
            if isinstance(params, dict) and params.get("nodeId") == 42:
                return {"result": {"node": {"nodeType": 1, "backendNodeId": self._hit_backend}}}
            return {"result": {"node": {"nodeType": 1, "backendNodeId": 7}}}
        raise AssertionError(f"unexpected command {method!r}")


def _late_popup_rows() -> tuple[PydollTrainRow, PydollTrainRow]:
    first = PydollTrainRow("KTX 1", "1", "서울 → 대전(06:00 ~ 07:00)", ())
    second = PydollTrainRow("KTX 2", "2", "서울 → 대전(07:00 ~ 08:00)", ())
    return first, second


@pytest.mark.asyncio
async def test_expand_results_dismisses_overlay_covering_the_more_button_before_clicking(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 회귀(t_e60e7b30): 팝업이 클릭 전에 마운트되면 히트 테스트가 가림을 보고
    # 공지 해제 후 버튼을 다시 찾아 클릭해야 한다. 수정 전에는 클릭이 그대로
    # 나갔다가 repeated_window(actions=1)로 실패했다.
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser")
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    first, second = _late_popup_rows()
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    stalled = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    grown = PydollPageSnapshot(body_text="조회 결과", rows=(first, second))
    world = _LatePopupWorld(hit_responses=[{"found": True, "covered": True}])
    more_first = _ClickControl()
    more_reloaded = _ClickControl()
    close_control = _ClickControl()

    async def close_popup() -> None:
        close_control.clicks += 1
        world.popup_closed = True

    close_control.click = close_popup
    growth_calls: list[set[tuple[str, str, str]]] = []

    async def growth(previous_rows: set[tuple[str, str, str]]) -> tuple[PydollPageSnapshot, bool]:
        growth_calls.append(set(previous_rows))
        if world.popup_closed:
            return grown, True
        return stalled, False

    monkeypatch.setattr(
        session,
        "_find_exact_visible",
        AsyncMock(side_effect=[more_first, more_reloaded, LookupError()]),
    )
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)
    monkeypatch.setattr(session, "_visible_elements", AsyncMock(return_value=[close_control]))
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(return_value=PydollPageSnapshot(body_text="조회 결과", rows=(first,))),
    )
    session._tab = SimpleNamespace(
        execute_script=world.execute_script, _execute_command=world._execute_command
    )

    result = await session.expand_results(initial, 19)

    assert len(result.rows) == 2
    assert close_control.clicks == 1
    assert more_first.clicks == 0
    assert more_reloaded.clicks == 1
    assert len(growth_calls) == 1
    assert "event=result_click_covered" in caplog.text


@pytest.mark.asyncio
async def test_expand_results_retries_once_when_overlay_mounts_after_the_hit_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 회귀(t_e60e7b30): 팝업이 히트 테스트 통과 후 클릭 dispatch 사이에 마운트되면
    # 클릭이 먹힌다. 성장 대기가 끝난 시점에는 팝업이 확정적으로 마운트된 상태이므로
    # 공지 해제 후 한 번 재시도해야 하고, 정책 판단(성장 없음→repeated_window)은
    # 그대로 유지되어야 한다.
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    first, second = _late_popup_rows()
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    stalled = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    grown = PydollPageSnapshot(body_text="조회 결과", rows=(first, second))
    world = _LatePopupWorld(hit_responses=[{"found": True, "covered": False}])
    more_first = _ClickControl()
    more_reloaded = _ClickControl()
    close_control = _ClickControl()

    async def close_popup() -> None:
        close_control.clicks += 1
        world.popup_closed = True

    close_control.click = close_popup
    growth_calls: list[set[tuple[str, str, str]]] = []

    async def growth(previous_rows: set[tuple[str, str, str]]) -> tuple[PydollPageSnapshot, bool]:
        growth_calls.append(set(previous_rows))
        if world.popup_closed:
            return grown, True
        return stalled, False

    monkeypatch.setattr(
        session,
        "_find_exact_visible",
        AsyncMock(side_effect=[more_first, more_reloaded, LookupError()]),
    )
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)
    monkeypatch.setattr(session, "_visible_elements", AsyncMock(return_value=[close_control]))
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(return_value=PydollPageSnapshot(body_text="조회 결과", rows=(first,))),
    )
    session._tab = SimpleNamespace(
        execute_script=world.execute_script, _execute_command=world._execute_command
    )

    result = await session.expand_results(initial, 19)

    assert len(result.rows) == 2
    assert close_control.clicks == 1
    assert more_first.clicks == 1
    assert more_reloaded.clicks == 1
    assert len(growth_calls) == 2


@pytest.mark.asyncio
async def test_expand_results_keeps_repeated_window_when_no_overlay_covers_the_button(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 가드가 개입하지 않는 정상 경로: 오버레이가 없고 성장이 없으면 기존
    # fail-closed(repeated_window)가 그대로 유지되어야 한다.
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    first, _second = _late_popup_rows()
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    stalled = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    world = _LatePopupWorld(hit_responses=[], gate_notice_on_hit=False)
    more_first = _ClickControl()
    close_control = _ClickControl()
    growth_calls: list[set[tuple[str, str, str]]] = []

    async def growth(previous_rows: set[tuple[str, str, str]]) -> tuple[PydollPageSnapshot, bool]:
        growth_calls.append(set(previous_rows))
        return stalled, False

    monkeypatch.setattr(
        session,
        "_find_exact_visible",
        AsyncMock(side_effect=[more_first, LookupError()]),
    )
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)
    monkeypatch.setattr(session, "_visible_elements", AsyncMock(return_value=[close_control]))
    session._tab = SimpleNamespace(
        execute_script=world.execute_script, _execute_command=world._execute_command
    )

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.expand_results(initial, 19)

    assert raised.value.stage == "expand_results_incomplete"
    assert more_first.clicks == 1
    assert close_control.clicks == 0
    assert len(growth_calls) == 1


@pytest.mark.asyncio
async def test_expand_results_proceeds_when_the_hit_test_script_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 히트 테스트 스크립트 자체가 실패해도 조회 결과를 바꾸지 않는다(fail-open).
    # 오버레이 가림이 실제로 없던 운영 상태와 동일한 결론(repeated_window)이 나와야 한다.
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    first, _second = _late_popup_rows()
    initial = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    stalled = PydollPageSnapshot(body_text="조회 결과", rows=(first,))
    world = _LatePopupWorld(
        hit_responses=[RuntimeError("cdp hit test unavailable")],
        gate_notice_on_hit=False,
    )
    more_first = _ClickControl()
    growth_calls: list[set[tuple[str, str, str]]] = []

    async def growth(previous_rows: set[tuple[str, str, str]]) -> tuple[PydollPageSnapshot, bool]:
        growth_calls.append(set(previous_rows))
        return stalled, False

    monkeypatch.setattr(
        session,
        "_find_exact_visible",
        AsyncMock(side_effect=[more_first, LookupError()]),
    )
    monkeypatch.setattr(session, "_wait_for_result_growth", growth)
    monkeypatch.setattr(session, "_visible_elements", AsyncMock(return_value=[]))
    session._tab = SimpleNamespace(
        execute_script=world.execute_script, _execute_command=world._execute_command
    )

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.expand_results(initial, 19)

    assert raised.value.stage == "expand_results_incomplete"
    assert more_first.clicks == 1
    assert len(growth_calls) == 1


def test_search_driver_keeps_hour_candidate_compatibility_identity() -> None:
    assert browser_module._HourCandidate is search_driver_module.SearchHourCandidate


def test_search_driver_has_no_browser_or_actor_dependencies() -> None:
    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_sidecar"
        / "pydoll"
        / "search_driver.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_roots.update(alias.name.rsplit(".", 1)[-1] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_roots.add(node.module.rsplit(".", 1)[-1])
            if node.module == "rail_waitlist":
                imported_roots.update(alias.name.rsplit(".", 1)[-1] for alias in node.names)

    assert imported_roots.isdisjoint(
        {
            "korail_pydoll_auth_actor",
            "korail_pydoll_browser",
            "korail_pydoll_login_driver",
            "korail_pydoll_reservation_actor",
            "korail_pydoll_reservation_driver",
            "korail_pydoll_search_actor",
        }
    )
    source = module_path.read_text(encoding="utf-8")
    assert "Input.dispatchMouseEvent" not in source
    assert "parse_official_train_type" not in source


def _make_search_driver(execute_command=None) -> search_driver_module.PydollSearchDomDriver:
    async def _unused(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("unused seam called")

    return search_driver_module.PydollSearchDomDriver(
        port=cast("search_driver_module.SearchDomCompatibilityPort", SimpleNamespace()),
        timeout_seconds=1.0,
        query=_unused,  # type: ignore[arg-type]
        execute_script=_unused,  # type: ignore[arg-type]
        evaluate_value=_unused,  # type: ignore[arg-type]
        evaluate_text=_unused,  # type: ignore[arg-type]
        is_submitted=lambda: False,
        mark_submitted=lambda: None,
        network_responses=lambda: (),
        deduplicate_snapshot=lambda snapshot: snapshot,
        merge_page_snapshots=lambda first, _second: first,
        snapshot_requires_expansion_stop=lambda _snapshot: False,
        train_row_identity=lambda _row: ("", "", ""),
        monotonic=lambda: 0.0,
        sleep=_unused,  # type: ignore[arg-type]
        protection_surface_selector="body",
        execute_command=execute_command,  # type: ignore[arg-type]
    )


class _FakeMoreButton:
    _object_id = "button-object-1"

    @property
    async def bounds(self) -> list[float]:
        # Quad: x1,y1,x2,y2,x3,y3,x4,y4 -> centre (110, 60) in document coords.
        return [100.0, 50.0, 120.0, 50.0, 120.0, 70.0, 100.0, 70.0]


def _hit_test_execute_command(
    *, hit_backend: int, hit_node_type: int, commands: list[dict[str, object]]
):
    async def execute_command(command: dict[str, object]) -> object:
        commands.append(command)
        method = command["method"]
        if method == "Page.getLayoutMetrics":
            return {"result": {"visualViewport": {"pageX": 10, "pageY": 20}}}
        if method == "DOM.getNodeForLocation":
            # Centre (110, 60) minus scroll (10, 20) -> viewport (100, 40).
            assert command["params"] == {"x": 100, "y": 40}
            return {"result": {"nodeId": 42}}
        if method == "DOM.describeNode":
            params = command["params"]
            if isinstance(params, dict) and params.get("nodeId") == 42:
                return {
                    "result": {"node": {"nodeType": hit_node_type, "backendNodeId": hit_backend}}
                }
            return {"result": {"node": {"nodeType": 1, "backendNodeId": 7}}}
        raise AssertionError(f"unexpected command {method!r}")

    return execute_command


@pytest.mark.asyncio
async def test_more_button_covered_uses_dom_hit_test_not_runtime() -> None:
    commands: list[dict[str, object]] = []
    driver = _make_search_driver(
        execute_command=_hit_test_execute_command(
            hit_backend=99, hit_node_type=1, commands=commands
        )
    )
    assert await driver._more_button_click_is_covered(_FakeMoreButton()) is True
    assert {command["method"] for command in commands} == {
        "Page.getLayoutMetrics",
        "DOM.getNodeForLocation",
        "DOM.describeNode",
    }
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)


@pytest.mark.asyncio
async def test_more_button_not_covered_when_hit_is_button_or_text() -> None:
    for hit_backend, hit_node_type in ((7, 1), (99, 3)):
        commands: list[dict[str, object]] = []
        driver = _make_search_driver(
            execute_command=_hit_test_execute_command(
                hit_backend=hit_backend, hit_node_type=hit_node_type, commands=commands
            )
        )
        assert await driver._more_button_click_is_covered(_FakeMoreButton()) is False


@pytest.mark.asyncio
async def test_more_button_covered_fails_open_on_command_error() -> None:
    async def failing_command(_command: dict[str, object]) -> object:
        raise RuntimeError("cdp down")

    driver = _make_search_driver(execute_command=failing_command)
    assert await driver._more_button_click_is_covered(_FakeMoreButton()) is False
    assert await _make_search_driver()._more_button_click_is_covered(_FakeMoreButton()) is False


@pytest.mark.asyncio
async def test_clear_search_input_uses_dom_focus_and_input_keys() -> None:
    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {}}

    driver = _make_search_driver(execute_command=execute_command)
    element = SimpleNamespace(_object_id="input-object-1")
    await driver._clear_search_input(element)

    assert commands[0] == {
        "method": "DOM.focus",
        "params": {"objectId": "input-object-1"},
    }
    key_events = commands[1:]
    assert [command["method"] for command in key_events] == ["Input.dispatchKeyEvent"] * 6
    keys = [
        command["params"]["key"] for command in key_events if isinstance(command["params"], dict)
    ]
    assert keys == [
        "Control",
        "a",
        "a",
        "Control",
        "Backspace",
        "Backspace",
    ]
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)


@pytest.mark.asyncio
async def test_driver_pre_submit_snapshot_uses_dom_commands_only() -> None:
    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {
                "result": {
                    "root": {
                        "nodeType": 9,
                        "nodeName": "#document",
                        "children": [
                            {
                                "nodeType": 1,
                                "nodeName": "BODY",
                                "children": [{"nodeType": 3, "nodeValue": "열차 조회"}],
                            }
                        ],
                    }
                }
            }
        return {"result": {"currentIndex": -1, "entries": []}}

    driver = _make_search_driver(execute_command=execute_command)
    snapshot = await driver.pre_submit_snapshot()

    assert snapshot.body_text == "열차 조회"
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)


def _dom_tree_with_body(body_text: str) -> dict[str, object]:
    return {
        "nodeType": 9,
        "nodeName": "#document",
        "children": [
            {
                "nodeType": 1,
                "nodeName": "BODY",
                "children": [{"nodeType": 3, "nodeValue": body_text}],
            }
        ],
    }


def _dom_execute_command(commands: list[dict[str, object]], body_text: str):
    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": _dom_tree_with_body(body_text)}}
        if command["method"] in {"CSS.enable", "CSS.disable"}:
            return {"result": {}}
        if command["method"] == "Page.getNavigationHistory":
            return {
                "result": {
                    "currentIndex": 0,
                    "entries": [{"url": "https://www.korail.com/ticket/search/list"}],
                }
            }
        raise AssertionError(command)

    return execute_command


@pytest.mark.asyncio
async def test_wait_result_dom_poll_detects_8003_without_runtime(
    caplog: pytest.LogCaptureFixture,
) -> None:
    commands: list[dict[str, object]] = []
    driver = _make_search_driver(execute_command=_dom_execute_command(commands, "code: -8003"))
    driver._snapshot_requires_expansion_stop = snapshot_requires_expansion_stop

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        snapshot = await driver.wait_for_result()

    assert "code: -8003" in snapshot.body_text
    assert snapshot.url == "https://www.korail.com/ticket/search/list"
    assert snapshot.marker_visibility == "unresolved"
    block = classify_pydoll_page_block(snapshot)
    assert block is not None and (block.kind, block.trigger) == (
        "protection",
        "marker_code_8003",
    )
    assert [command["method"] for command in commands] == [
        "DOM.getDocument",
        "CSS.enable",
        "CSS.disable",
        "Page.getNavigationHistory",
    ]
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)
    completed = [
        record.getMessage()
        for record in caplog.records
        if "event=wait_result_completed" in record.getMessage()
    ]
    assert len(completed) == 1
    assert "snapshot_kind=dom" in completed[0]


@pytest.mark.asyncio
async def test_wait_result_dom_poll_keeps_network_responses_from_refresh() -> None:
    order: list[str] = []
    commands: list[dict[str, object]] = []

    async def refresh() -> None:
        order.append("refresh")

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        order.append(str(command["method"]))
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": _dom_tree_with_body("조회 결과")}}
        return {
            "result": {
                "currentIndex": 0,
                "entries": [{"url": "https://www.korail.com/ticket/search/list"}],
            }
        }

    driver = _make_search_driver(execute_command=execute_command)
    driver._network_responses = lambda: ((403, "document"),)
    driver._refresh_network_responses = refresh

    snapshot = await driver.wait_for_result()

    assert snapshot.network_responses == ((403, "document"),)
    assert order == ["refresh", "DOM.getDocument", "Page.getNavigationHistory"]


@pytest.mark.asyncio
async def test_wait_result_dom_failure_is_fail_closed_without_script_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def failing_command(_command: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("cdp down SECRET_BODY")

    driver = _make_search_driver(execute_command=failing_command)

    with caplog.at_level(logging.WARNING, logger="rail_waitlist.korail_pydoll_browser"):
        with pytest.raises(BrowserSourceUnavailable) as exc_info:
            await driver.wait_for_result()

    assert exc_info.value.stage == "wait_result"
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "event=wait_result_dom_snapshot_failed error_type=RuntimeError" in message
        for message in messages
    )
    assert any(
        "event=wait_result_failed" in message
        and "snapshot_kind=dom" in message
        and "reason=dom_snapshot" in message
        for message in messages
    )
    assert all("SECRET_BODY" not in message for message in messages)


@pytest.mark.asyncio
async def test_direct_navigation_snapshot_uses_dom_commands_only_and_no_evaluate() -> None:
    order: list[str] = []
    commands: list[dict[str, object]] = []

    async def refresh() -> None:
        order.append("refresh")

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        order.append(str(command["method"]))
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": _dom_tree_with_body("code: -8003")}}
        if command["method"] in {"CSS.enable", "CSS.disable"}:
            return {"result": {}}
        return {
            "result": {
                "currentIndex": 0,
                "entries": [{"url": "https://www.korail.com/ticket/search/list"}],
            }
        }

    # The execute_script seam raises if called, so a script fallback fails here.
    driver = _make_search_driver(execute_command=execute_command)
    driver._network_responses = lambda: ((403, "document"),)
    driver._refresh_network_responses = refresh

    snapshot = await driver.direct_navigation_snapshot()

    assert "code: -8003" in snapshot.body_text
    assert snapshot.url == "https://www.korail.com/ticket/search/list"
    assert snapshot.network_responses == ((403, "document"),)
    assert snapshot.marker_visibility == "unresolved"
    block = classify_pydoll_page_block(snapshot)
    assert block is not None and block.kind == "protection"
    assert order == [
        "refresh",
        "DOM.getDocument",
        "CSS.enable",
        "CSS.disable",
        "Page.getNavigationHistory",
    ]
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)


@pytest.mark.asyncio
async def test_direct_navigation_snapshot_failure_is_fail_closed_without_script_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def failing_command(_command: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("cdp down SECRET_BODY")

    # The execute_script seam raises if called, so a script fallback fails here.
    driver = _make_search_driver(execute_command=failing_command)

    with caplog.at_level(logging.WARNING, logger="rail_waitlist.korail_pydoll_browser"):
        with pytest.raises(BrowserSourceUnavailable) as exc_info:
            await driver.direct_navigation_snapshot()

    assert exc_info.value.stage == "direct_navigation"
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "event=direct_navigation_dom_snapshot_failed error_type=RuntimeError" in message
        for message in messages
    )
    assert all("SECRET_BODY" not in message for message in messages)


@pytest.mark.asyncio
async def test_direct_navigation_makes_zero_evaluate_calls_before_wait_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract: ``navigate()`` must not evaluate any script before ``wait_result``.

    Distinct from the ``Runtime.enable`` absence test: this counts
    ``execute_script`` calls on the direct-navigation path itself. The fake
    script envelope is valid, so before the DOM-only conversion this test
    fails on the evaluate count and on the script body leaking into the
    returned snapshot, not on a parse error.
    """
    from datetime import time as clock_time

    from rail_waitlist.korail_search_bootstrap import KorailStationIdentity
    from rail_waitlist.provider_registry.korail_search_url_policy import (
        build_korail_general_search_url,
    )

    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": _dom_tree_with_body("code: -8003")}}
        if command["method"] in {"CSS.enable", "CSS.disable"}:
            return {"result": {}}
        if command["method"] == "Page.getNavigationHistory":
            return {
                "result": {
                    "currentIndex": 0,
                    "entries": [{"url": "https://www.korail.com/ticket/search/list"}],
                }
            }
        raise AssertionError(command)

    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    evaluate_calls = AsyncMock(
        return_value={
            "result": {
                "result": {
                    "value": {
                        "body": "script body",
                        "url": "https://www.korail.com/ticket/search/list",
                        "title": "",
                        "reservationRows": [],
                        "protectionTexts": [],
                        "rows": [],
                    }
                }
            }
        }
    )
    monkeypatch.setattr(
        session,
        "_tab",
        SimpleNamespace(
            go_to=AsyncMock(),
            _execute_command=execute_command,
            execute_script=evaluate_calls,
        ),
    )

    direct_url = build_korail_general_search_url(
        origin=KorailStationIdentity("0010", "대전"),
        destination=KorailStationIdentity("0001", "서울"),
        travel_date=date(2026, 8, 12),
        departure_time=clock_time(12, 15),
    )
    snapshot = await session.navigate(direct_url)

    assert evaluate_calls.await_count == 0
    assert "code: -8003" in snapshot.body_text
    assert snapshot.url == "https://www.korail.com/ticket/search/list"
    assert snapshot.marker_visibility == "unresolved"
    block = classify_pydoll_page_block(snapshot)
    assert block is not None and (block.kind, block.trigger) == (
        "protection",
        "marker_code_8003",
    )
    assert [command["method"] for command in commands] == [
        "DOM.getDocument",
        "CSS.enable",
        "CSS.disable",
        "Page.getNavigationHistory",
    ]


def test_pre_post_path_never_enables_runtime_domain() -> None:
    """Pre-POST search modules must not enable the Runtime domain.

    The provider's server-side detection criteria are not established. The
    converted seams read via ``DOM.*``/``Page.*``/``Input.*`` and
    ``Accessibility.*``; the only
    remaining script evaluation on the pre-POST path is the public-notice
    classifier in ``search_notice.py``, which evaluates without enabling
    the domain. Pydoll element query/click internals may still send
    ``Runtime.evaluate``/``callFunctionOn`` but never ``Runtime.enable``.

    DOM-first caveat: when a DOM read fails, the seams fall back to
    script reads -- ``pre_submit_snapshot`` degrades to
    ``_port._snapshot()`` and ``read_control_state`` falls back to
    ``element.execute_script`` -- so ``Runtime.evaluate`` may re-enter
    on the pre-POST path in that case. The fallback never sends
    ``Runtime.enable``; this test pins only the ``Runtime.enable``
    absence, not ``Runtime.evaluate`` absence.
    """

    source_root = Path(__file__).resolve().parents[1] / "src" / "rail_waitlist"
    pydoll_root = source_root / "korail_sidecar" / "pydoll"
    for name in (
        "dom_interaction.py",
        "dom_snapshot.py",
        "live_dom.py",
        "search_driver.py",
        "search_hour_carousel_input.py",
        "search_hour_carousel_observation.py",
    ):
        source = (pydoll_root / name).read_text(encoding="utf-8")
        assert "Runtime.enable" not in source, name
        assert "enable_runtime_events" not in source, name
    dom_snapshot_source = (pydoll_root / "dom_snapshot.py").read_text(encoding="utf-8")
    assert "Runtime." not in dom_snapshot_source
    assert "execute_script" not in dom_snapshot_source

    driver_path = pydoll_root / "search_driver.py"
    driver_source = driver_path.read_text(encoding="utf-8")
    tree = ast.parse(driver_source, filename=str(driver_path))
    methods = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for name in ("choose_station", "_wait_for_station_dialog"):
        segment = ast.get_source_segment(driver_source, methods[name])
        assert segment is not None
        assert "await self._port._snapshot()" not in segment, name
        assert "_pre_submit_snapshot_or_port" in segment, name
    dismiss_segment = ast.get_source_segment(driver_source, methods["dismiss_search_notice"])
    assert dismiss_segment is not None
    assert "pre_submit: bool = False" in dismiss_segment
    for name in (
        "_more_button_click_is_covered",
        "_clear_search_input",
        "current_station",
        "current_schedule",
        "current_passenger",
        "_accessible_input_value",
        "choose_station",
        "choose_schedule",
        "_wait_for_dialog_closed",
    ):
        segment = ast.get_source_segment(driver_source, methods[name])
        assert segment is not None
        assert "execute_script" not in segment, name
        assert "Runtime." not in segment, name
        assert "_wait_for_value" not in segment, name
        if name == "choose_schedule":
            assert "await self._port._wait_for_schedule(" in segment
            assert "await self._port._wait_for_schedule_date(" in segment
        else:
            assert "_wait_for_schedule" not in segment, name
    readback = ast.get_source_segment(driver_source, methods["_accessible_input_value"])
    assert readback is not None
    assert "Accessibility.getPartialAXTree" in readback
    assert not hasattr(search_driver_module, "_MORE_BUTTON_COVERED_JS")


# --- -8003 판별 계측 (t_2a6cf61f): 로그만으로 진입 경로와 폴링 형태를 가른다 ---


def _recorded_wait_result_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "rail_waitlist.korail_pydoll_browser"
        and "event=wait_result_" in record.getMessage()
    ]


@pytest.mark.asyncio
async def test_wait_result_logs_ui_panel_entry_and_poll_completion(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    monkeypatch.setattr(session, "_click_exact_text", AsyncMock())
    snapshot_reader = AsyncMock(
        side_effect=[
            PydollPageSnapshot(body_text="KORAIL", rows=()),
            PydollPageSnapshot(
                body_text="KORAIL",
                rows=(),
                network_responses=((403, "document"),),
            ),
        ]
    )
    monkeypatch.setattr(session, "_snapshot", snapshot_reader)
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None
    session._search_driver._sleep = AsyncMock()

    await session.submit_once()
    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        assert await session.wait_for_result() is not None

    logs = _recorded_wait_result_logs(caplog)
    assert any("event=wait_result_entry entry_path=ui_panel" in log for log in logs)
    completed = [log for log in logs if "event=wait_result_completed" in log]
    assert len(completed) == 1
    assert "snapshot_kind=script" in completed[0]
    assert "attempts=2" in completed[0]
    assert "elapsed_ms=" in completed[0]


@pytest.mark.asyncio
async def test_wait_result_logs_direct_navigation_entry(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from datetime import time as clock_time

    from rail_waitlist.korail_search_bootstrap import KorailStationIdentity
    from rail_waitlist.provider_registry.korail_search_url_policy import (
        build_korail_general_search_url,
    )

    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    outage = PydollPageSnapshot(
        body_text="점검 안내",
        rows=(),
        url="https://www.korail.com/rejectservice_job.html",
    )
    monkeypatch.setattr(session, "_tab", SimpleNamespace(go_to=AsyncMock()))
    monkeypatch.setattr(session, "_snapshot", AsyncMock(return_value=outage))
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None

    direct_url = build_korail_general_search_url(
        origin=KorailStationIdentity("0010", "대전"),
        destination=KorailStationIdentity("0001", "서울"),
        travel_date=date(2026, 8, 12),
        departure_time=clock_time(12, 15),
    )
    await session.navigate(direct_url)

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        assert await session.wait_for_result() == outage

    logs = _recorded_wait_result_logs(caplog)
    assert any("event=wait_result_entry entry_path=direct_navigation" in log for log in logs)
    assert any("event=wait_result_completed" in log for log in logs)


@pytest.mark.asyncio
async def test_wait_result_entry_path_is_closed_token(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 30_000, True)
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                body_text="점검 안내",
                rows=(),
                url="https://www.korail.com/rejectservice_job.html",
            )
        ),
    )
    # Polling logic is exercised through the port seam; the DOM CDP seam is off.
    session._search_driver._execute_command = None

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        await session._search_driver.wait_for_result(entry_path="page_text_payload")

    logs = _recorded_wait_result_logs(caplog)
    assert logs
    assert all("entry_path=unspecified" in log for log in logs)
    assert all("page_text_payload" not in log for log in logs)


@pytest.mark.asyncio
async def test_search_execute_script_logs_length_only_not_body(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    execute_script = AsyncMock(return_value={})
    monkeypatch.setattr(session, "_tab", SimpleNamespace(execute_script=execute_script))
    session._search_entry_path = "ui_panel"

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        await session._search_execute_script("SECRET_SCRIPT_BODY", return_by_value=True)

    execute_script.assert_awaited_once_with("SECRET_SCRIPT_BODY", return_by_value=True)
    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "rail_waitlist.korail_pydoll_browser"
    ]
    evaluate_logs = [message for message in messages if "event=cdp_evaluate_call" in message]
    assert len(evaluate_logs) == 1
    assert "call_site=_search_execute_script" in evaluate_logs[0]
    assert "entry_path=ui_panel" in evaluate_logs[0]
    assert "script_len=18" in evaluate_logs[0]
    assert all("SECRET_SCRIPT_BODY" not in message for message in messages)


@pytest.mark.asyncio
async def test_search_execute_command_logs_runtime_methods_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1_000, True)
    execute_command = AsyncMock(return_value={})
    monkeypatch.setattr(session, "_tab", SimpleNamespace(_execute_command=execute_command))
    session._search_entry_path = "direct_navigation"

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        await session._search_execute_command(
            {"method": "Runtime.evaluate", "params": {"expression": "SECRET_BODY"}}
        )
        await session._search_execute_command({"method": "DOM.getDocument", "params": {}})

    assert execute_command.await_count == 2
    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "rail_waitlist.korail_pydoll_browser"
    ]
    evaluate_logs = [message for message in messages if "event=cdp_evaluate_call" in message]
    assert len(evaluate_logs) == 1
    assert "call_site=_search_execute_command" in evaluate_logs[0]
    assert "method=Runtime.evaluate" in evaluate_logs[0]
    assert "entry_path=direct_navigation" in evaluate_logs[0]
    assert all("SECRET_BODY" not in message for message in messages)
