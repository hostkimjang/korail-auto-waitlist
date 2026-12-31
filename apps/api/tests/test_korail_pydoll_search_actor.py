from __future__ import annotations

import ast
import logging
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_browser_automation import BrowserSeatSearchRequest
from rail_waitlist.korail_pydoll_contracts import PydollPageSnapshot, PydollSeatBox, PydollTrainRow
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.browser_service_availability import (
    BrowserProviderUnavailable,
)
from rail_waitlist.korail_sidecar.http_replay import HttpReplayInvalidCapture
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.korail_sidecar.pydoll.page_safety import assert_pydoll_response_allowed
from rail_waitlist.korail_sidecar.pydoll.search_actor import (
    KorailPydollReadOnlySearchSession,
    PydollReadOnlySearchActor,
)
from rail_waitlist.provider_adapters.korail_search_bootstrap import KorailStationIdentityResolver


def _request() -> BrowserSeatSearchRequest:
    return BrowserSeatSearchRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        departure_from=time(14),
        departure_to=time(18),
        passenger_count=1,
    )


def _snapshot() -> PydollPageSnapshot:
    return PydollPageSnapshot(
        body_text="KORAIL 열차 조회 결과",
        rows=(
            PydollTrainRow(
                kind_text="KTX 43",
                train_number="0043",
                route_text="서울 → 부산(14:30 ~ 17:00)",
                seats=(
                    PydollSeatBox("예약 가능", frozenset()),
                    PydollSeatBox("매진", frozenset()),
                ),
            ),
        ),
    )


@dataclass
class _ReadOnlySession:
    snapshot: PydollPageSnapshot
    events: list[str] = field(default_factory=list)
    stations: dict[str, str] = field(default_factory=lambda: {"departure": "", "arrival": ""})
    schedule: tuple[date, int] = (date(2026, 8, 3), 14)
    expanded_snapshot: PydollPageSnapshot | None = None

    async def open(self) -> PydollPageSnapshot:
        self.events.append("open")
        return PydollPageSnapshot(body_text="KORAIL 열차 조회", rows=())

    async def navigate(self, _url: str) -> PydollPageSnapshot:
        raise AssertionError("direct navigation is not expected")

    async def navigate_fresh(self, _url: str) -> PydollPageSnapshot:
        self.events.append("navigate_fresh")
        return self.snapshot

    async def choose_station(self, kind: str, station: str) -> None:
        self.events.append(f"station:{kind}:{station}")
        self.stations[kind] = station

    async def choose_schedule(self, travel_date: date, departure_hour: int) -> None:
        self.events.append(f"schedule:{travel_date.isoformat()}:{departure_hour}")
        self.schedule = travel_date, departure_hour

    async def current_station(self, kind: str) -> str:
        return self.stations[kind]

    async def current_schedule(self) -> tuple[date, int]:
        return self.schedule

    async def current_passenger(self) -> str:
        return "총 1명"

    def reset_search_state(self) -> None:
        return None

    def dynapath_asset_window(self):
        import contextlib

        return contextlib.nullcontext(None)

    async def capture_dynapath_install(self, *, include_env: bool) -> None:
        self.events.append(f"dynapath_probe:{include_env}")

    async def begin_http_replay_capture(self) -> None:
        raise AssertionError("reuse is disabled")

    async def export_http_replay_plan(self, **_kwargs: object) -> object:
        raise AssertionError("reuse is disabled")

    async def submit_once(self) -> None:
        self.events.append("submit")

    async def wait_for_result(self) -> PydollPageSnapshot:
        self.events.append("wait")
        return self.snapshot

    async def expand_results(
        self,
        snapshot: PydollPageSnapshot,
        _max_actions: int,
    ) -> PydollPageSnapshot:
        self.events.append("expand")
        return self.expanded_snapshot or snapshot


class _SessionContext:
    def __init__(
        self,
        session: _ReadOnlySession,
        *,
        fail_on_clean_exit: bool = False,
    ) -> None:
        self.session = session
        self.fail_on_clean_exit = fail_on_clean_exit
        self.exit_exc_type: type[BaseException] | None = None

    async def __aenter__(self) -> _ReadOnlySession:
        self.session.events.append("enter")
        return self.session

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: object,
    ) -> None:
        self.exit_exc_type = _exc_type
        self.session.events.append("exit")
        if self.fail_on_clean_exit and _exc_type is None:
            raise BrowserSourceUnavailable("browser_close")


async def _cleanup(awaitable: Awaitable[object]) -> None:
    await awaitable


@dataclass
class _LatchedCaptureSession(_ReadOnlySession):
    """Model the real page contract: a finished lookup latches the page against capture."""

    submitted: bool = False
    capture_calls: list[str] = field(default_factory=list)

    async def begin_http_replay_capture(self) -> None:
        if self.submitted:
            self.capture_calls.append("rejected")
            raise HttpReplayInvalidCapture()
        self.capture_calls.append("started")

    async def export_http_replay_plan(self, **_kwargs: object) -> object:
        # Keep the session persistent by refusing the export, so the next search has to
        # reuse this page instead of getting a fresh one.
        raise HttpReplayInvalidCapture()

    async def submit_once(self) -> None:
        self.submitted = True
        self.events.append("submit")

    def reset_search_state(self) -> None:
        self.submitted = False


@pytest.mark.asyncio
async def test_reused_search_session_can_still_open_a_replay_capture_window() -> None:
    session = _LatchedCaptureSession(snapshot=_snapshot())
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=600,
        session_reuse_max_searches=10,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )

    await actor.search(_request())
    await actor.search(_request())

    # Without clearing the previous lookup's latch the second capture is rejected, and the
    # replay fast path can never be reinstalled for the lifetime of the reused session.
    assert session.capture_calls == ["started", "started"]
    assert actor.active_session is not None


@pytest.mark.asyncio
async def test_search_actor_uses_only_the_read_only_session_protocol() -> None:
    request = _request()
    concrete_session = _ReadOnlySession(_snapshot())
    session: KorailPydollReadOnlySearchSession = concrete_session
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(concrete_session),
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )

    result = await actor.search(request)

    assert [train.train_number for train in result.trains] == ["43"]
    assert actor.active_session is None
    assert session is concrete_session
    assert concrete_session.events == [
        "enter",
        "open",
        "station:departure:서울",
        "station:arrival:부산",
        "schedule:2026-08-03:14",
        "dynapath_probe:True",
        "submit",
        "wait",
        "expand",
        "exit",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_phase", ["wait_result", "expand_results"])
async def test_warm_business_5xx_does_not_cold_retry_or_resubmit_partial_result(
    failure_phase: str, caplog: pytest.LogCaptureFixture
) -> None:
    event_logger = logging.getLogger(__name__)
    caplog.set_level(logging.INFO, logger=event_logger.name)
    session = _LatchedCaptureSession(snapshot=_snapshot())
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=600,
        session_reuse_max_searches=10,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda snapshot, stage: assert_pydoll_response_allowed(
            snapshot, stage, event_logger=event_logger
        ),
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=event_logger,
    )
    await actor.search(_request())
    failed = PydollPageSnapshot(
        "일부 열차", _snapshot().rows, network_responses=((500, "business_xhr"),)
    )
    if failure_phase == "wait_result":
        session.snapshot = failed
    else:
        session.expanded_snapshot = failed

    with pytest.raises(BrowserProviderUnavailable) as raised:
        await actor.search(_request())

    assert raised.value.trigger == "business_server_error"
    assert raised.value.stage == "business_response"
    assert session.events.count("submit") == 2
    assert session.events.count("enter") == 1
    assert session.events.count("exit") == 1
    assert session.events.count("expand") == (1 if failure_phase == "wait_result" else 2)
    assert actor.active_session is None
    assert "source=browser reason=warm_pre_submit_state" not in caplog.text


def test_search_actor_does_not_reverse_depend_on_pydoll_browser_facade() -> None:
    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_sidecar"
        / "pydoll"
        / "search_actor.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert "korail_pydoll_browser" not in imported_modules


@pytest.mark.asyncio
async def test_search_actor_passes_the_primary_error_to_context_cleanup() -> None:
    concrete_session = _ReadOnlySession(_snapshot())
    context = _SessionContext(concrete_session, fail_on_clean_exit=True)

    def reject_loaded_page(_snapshot: PydollPageSnapshot, stage: str) -> None:
        if stage == "load_page":
            raise BrowserSourceUnavailable(stage)

    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: context,
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=reject_loaded_page,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await actor.search(_request())

    assert raised.value.stage == "load_page"
    assert context.exit_exc_type is BrowserSourceUnavailable


@pytest.mark.asyncio
async def test_reused_search_session_does_not_cold_retry_explicit_provider_outage() -> None:
    concrete_session = _ReadOnlySession(_snapshot())
    context = _SessionContext(concrete_session)
    load_checks = 0

    def reject_second_loaded_page(_snapshot: PydollPageSnapshot, stage: str) -> None:
        nonlocal load_checks
        if stage != "load_page":
            return
        load_checks += 1
        if load_checks == 2:
            raise BrowserProviderUnavailable("maintenance_page", stage)

    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: context,
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=3,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=reject_second_loaded_page,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )

    await actor.search(_request())
    with pytest.raises(BrowserProviderUnavailable) as raised:
        await actor.search(_request())

    assert raised.value.trigger == "maintenance_page"
    assert concrete_session.events.count("open") == 2
    assert actor.active_session is None


@pytest.mark.asyncio
@pytest.mark.parametrize("entry_point", ["direct_url", "search"])
async def test_direct_url_provider_outage_records_once_and_defers_before_browser(
    entry_point: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolver = KorailStationIdentityResolver()
    outage = BrowserProviderUnavailable("business_server_error", "station_identity")
    resolve_pair = AsyncMock(side_effect=outage)
    monkeypatch.setattr(resolver, "resolve_pair", resolve_pair)
    hold = MemoryProviderCooldown(clock=lambda: 0)
    query_failed = AsyncMock(wraps=hold.query_failed)
    monkeypatch.setattr(hold, "query_failed", query_failed)
    session = _ReadOnlySession(_snapshot())
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=resolver,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
        provider_cooldown=hold,
    )
    request = _request()

    async def run() -> object:
        if entry_point == "search":
            return await actor.search(request)
        return await actor.direct_search_url(
            request.origin, request.destination, request.travel_date, request.departure_from
        )

    with pytest.raises(BrowserProviderUnavailable) as failed:
        await run()
    assert failed.value is outage
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await run()

    assert deferred.value.reason == "provider_unavailable"
    assert deferred.value.retry_after_seconds == 300
    assert resolve_pair.await_count == 1
    assert query_failed.await_count == 1
    assert session.events == []


def _route_snapshot(route_text: str) -> PydollPageSnapshot:
    return PydollPageSnapshot(
        body_text="KORAIL 열차 조회 결과",
        rows=(
            PydollTrainRow(
                kind_text="KTX 43",
                train_number="0043",
                route_text=route_text,
                seats=(
                    PydollSeatBox("예약 가능", frozenset()),
                    PydollSeatBox("매진", frozenset()),
                ),
            ),
        ),
    )


def test_read_result_accepts_per_station_route_heading() -> None:
    # 코레일이 2026-12부터 목록의 시각을 각 역에 첨부한다: "서울(14:30) → 부산(17:00)".
    result = PydollReadOnlySearchActor.read_result(
        _route_snapshot("서울(14:30) → 부산(17:00) 소요시간: 2시간 30분"),
        _request(),
    )

    assert [
        (
            train.train_number,
            train.departure_at.strftime("%H:%M"),
            train.arrival_at.strftime("%H:%M"),
        )
        for train in result.trains
    ] == [("43", "14:30", "17:00")]


def test_read_result_accepts_per_station_route_heading_without_duration_suffix() -> None:
    result = PydollReadOnlySearchActor.read_result(
        _route_snapshot("서울(14:30) → 부산(17:00)"),
        _request(),
    )

    assert [
        (train.departure_at.strftime("%H:%M"), train.arrival_at.strftime("%H:%M"))
        for train in result.trains
    ] == [("14:30", "17:00")]


def test_read_result_keeps_accepting_legacy_combined_route_heading() -> None:
    # 구 형식 "서울 → 부산(14:30 ~ 17:00)"은 형식 공존 기간에도 계속 파싱해야 한다.
    result = PydollReadOnlySearchActor.read_result(
        _route_snapshot("서울 → 부산(14:30 ~ 17:00) 소요시간: 2시간 30분"),
        _request(),
    )

    assert [
        (train.departure_at.strftime("%H:%M"), train.arrival_at.strftime("%H:%M"))
        for train in result.trains
    ] == [("14:30", "17:00")]


def test_read_result_rejects_unparseable_route_heading() -> None:
    # fail-closed: 알 수 없는 머리글 형식은 조용히 건너뛰지 않고 오류로 올려야 한다.
    with pytest.raises(BrowserSourceUnavailable):
        PydollReadOnlySearchActor.read_result(_route_snapshot("서울 부산"), _request())


class _FakeResolver:
    async def resolve_pair(self, origin: str, destination: str):
        from rail_waitlist.provider_adapters.korail_search_bootstrap import (
            KorailStationIdentity,
        )

        return (
            KorailStationIdentity("0001", origin),
            KorailStationIdentity("0020", destination),
        )


@pytest.mark.asyncio
async def test_direct_navigation_search_captures_dynapath_evidence_around_navigation() -> None:
    session = _ReadOnlySession(_snapshot())
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=_FakeResolver(),
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )

    result = await actor.search(_request())

    assert [train.train_number for train in result.trains] == ["43"]
    # The install probe runs after the navigation (the lookup already started),
    # install-only, and no UI form steps are taken on this path.
    assert session.events == [
        "enter",
        "navigate_fresh",
        "dynapath_probe:False",
        "wait",
        "expand",
        "exit",
    ]


@pytest.mark.asyncio
async def test_direct_navigation_protection_falls_back_to_ui_form_next_search() -> None:
    session = _ReadOnlySession(_snapshot())
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=_FakeResolver(),
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
    )
    # First search goes through the direct-navigation entry and is rejected.
    from rail_waitlist.korail_sidecar.browser_contracts import BrowserProtectionDetected

    class _ProtectedDirectSession(_ReadOnlySession):
        async def navigate_fresh(self, _url: str) -> PydollPageSnapshot:
            self.events.append("navigate_fresh")
            raise BrowserProtectionDetected("marker_code_8003", "direct_navigation")

    protected = _ProtectedDirectSession(_snapshot())
    actor._session_factory = lambda *_: _SessionContext(protected)
    with pytest.raises(BrowserProtectionDetected):
        await actor.search(_request())
    assert actor._direct_navigation_protected is True
    # The next search must use the UI form path even though a resolver is present.
    actor._session_factory = lambda *_: _SessionContext(session)
    result = await actor.search(_request())
    assert [train.train_number for train in result.trains] == ["43"]
    assert "navigate_fresh" not in session.events
    assert "submit" in session.events
    assert result.official_search_url is None
