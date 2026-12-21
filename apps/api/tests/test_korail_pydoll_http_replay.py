from __future__ import annotations

import ast
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from rail_waitlist.korail_browser_automation import (
    BrowserProtectionDetected,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
)
from rail_waitlist.korail_http_replay import (
    HttpReplayProtectionDetected,
    HttpReplayProviderUnavailable,
    HttpReplaySourceUnavailable,
    KorailHttpReplayPlan,
)
from rail_waitlist.korail_pydoll_http_replay import (
    KorailHttpReplayCaptureSession,
    PydollHttpReplayManager,
)
from rail_waitlist.korail_sidecar.browser_service_availability import (
    BrowserProviderUnavailable,
)


def _request(origin: str = "서울", destination: str = "부산") -> BrowserSeatSearchRequest:
    return BrowserSeatSearchRequest(
        origin=origin,
        destination=destination,
        travel_date=date(2026, 8, 3),
        departure_from=time(14),
        departure_to=time(18),
        passenger_count=1,
    )


def _result(request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
    return BrowserSeatSearchResult(
        origin=request.origin,
        destination=request.destination,
        travel_date=request.travel_date,
        passenger_count=request.passenger_count,
        observed_at=datetime(2026, 8, 3, tzinfo=UTC),
        trains=[],
    )


@dataclass
class _CaptureSession:
    captures_started: int = 0
    captured_arguments: tuple[str, str, date] | None = None

    async def begin_http_replay_capture(self) -> None:
        self.captures_started += 1

    async def export_http_replay_plan(
        self,
        *,
        origin: str,
        destination: str,
        captured_date: date,
    ) -> KorailHttpReplayPlan:
        self.captured_arguments = origin, destination, captured_date
        return cast(KorailHttpReplayPlan, SimpleNamespace(captured_request_count=1))


class _ReplayClient:
    def __init__(self, result: BrowserSeatSearchResult, failure: Exception | None = None) -> None:
        self.result = result
        self.failure = failure
        self.requests: list[BrowserSeatSearchRequest] = []
        self.closed = 0

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        self.requests.append(request)
        if self.failure is not None:
            raise self.failure
        return self.result

    async def close(self) -> None:
        self.closed += 1


async def _cleanup(awaitable):
    await awaitable


def _manager(
    *,
    factory,
    monotonic=lambda: 0.0,
    route_cache_size: int = 4,
    capture_suspension_threshold: int = 3,
    capture_suspension_seconds: float = 900.0,
) -> PydollHttpReplayManager:
    return PydollHttpReplayManager(
        timeout_seconds=25,
        reuse_ttl_seconds=60,
        reuse_max_searches=3,
        route_cache_size=route_cache_size,
        monotonic=monotonic,
        client_factory=factory,
        cleanup=_cleanup,
        capture_suspension_threshold=capture_suspension_threshold,
        capture_suspension_seconds=capture_suspension_seconds,
    )


@pytest.mark.asyncio
async def test_manager_uses_only_capture_protocol_and_exposes_read_only_lease_inspection() -> None:
    request = _request()
    session: KorailHttpReplayCaptureSession = _CaptureSession()
    replay = _ReplayClient(_result(request))
    manager = _manager(factory=lambda *_args, **_kwargs: replay)

    assert await manager.begin_capture(session) is True
    assert (
        await manager.install_capture(
            session=session,
            request=request,
            created_at=0,
            searches_started=1,
        )
        is True
    )
    assert cast(_CaptureSession, session).captures_started == 1
    assert cast(_CaptureSession, session).captured_arguments == ("서울", "부산", date(2026, 8, 3))
    assert await manager.try_search(request) == _result(request)
    assert replay.requests == [request]
    assert len(manager.active_leases) == 1
    with pytest.raises(TypeError):
        manager.active_leases[("서울", "부산")] = object()  # type: ignore[index]


@pytest.mark.asyncio
async def test_manager_retires_only_failed_route_and_maps_the_existing_protection_trigger() -> None:
    first = _request("서울", "부산")
    second = _request("서울", "대전")
    clients = [
        _ReplayClient(_result(first), HttpReplayProtectionDetected("code_8003")),
        _ReplayClient(_result(second)),
    ]
    manager = _manager(factory=lambda *_args, **_kwargs: clients.pop(0))

    for request in (first, second):
        session = _CaptureSession()
        assert await manager.begin_capture(session) is True
        assert (
            await manager.install_capture(
                session=session,
                request=request,
                created_at=0,
                searches_started=1,
            )
            is True
        )

    with pytest.raises(BrowserProtectionDetected) as raised:
        await manager.try_search(first)

    assert raised.value.trigger == "marker_code_8003"
    assert len(manager.active_leases) == 1
    assert manager.route_key(second) in manager.active_leases
    assert await manager.try_search(second) == _result(second)


@pytest.mark.asyncio
async def test_manager_maps_provider_outage_without_falling_back_to_browser() -> None:
    request = _request()
    replay = _ReplayClient(
        _result(request),
        HttpReplayProviderUnavailable("maintenance_page"),
    )
    manager = _manager(factory=lambda *_args, **_kwargs: replay)
    session = _CaptureSession()
    assert await manager.begin_capture(session) is True
    assert await manager.install_capture(
        session=session,
        request=request,
        created_at=0,
        searches_started=1,
    )

    with pytest.raises(BrowserProviderUnavailable) as raised:
        await manager.try_search(request)

    assert raised.value.trigger == "maintenance_page"
    assert raised.value.stage == "http_replay"
    assert manager.active_leases == {}


@pytest.mark.asyncio
async def test_manager_recovers_through_a_browser_search_when_a_lease_stops_replaying(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_http_replay")
    request = _request()
    replay = _ReplayClient(_result(request), HttpReplaySourceUnavailable())
    manager = _manager(factory=lambda *_args, **_kwargs: replay)
    session = _CaptureSession()
    assert await manager.begin_capture(session) is True
    assert await manager.install_capture(
        session=session,
        request=request,
        created_at=0,
        searches_started=1,
    )

    assert await manager.try_search(request) is None

    assert manager.active_leases == {}
    assert replay.closed == 1
    assert "event=cold_reinit source=http_replay reason=source_unavailable" in caplog.text


@pytest.mark.asyncio
async def test_manager_stops_capturing_leases_after_repeated_replay_failures() -> None:
    request = _request()
    now = 0.0

    def monotonic() -> float:
        return now

    manager = _manager(
        factory=lambda *_args, **_kwargs: _ReplayClient(
            _result(request), HttpReplaySourceUnavailable()
        ),
        monotonic=monotonic,
        capture_suspension_threshold=2,
        capture_suspension_seconds=300,
    )

    for _ in range(2):
        session = _CaptureSession()
        assert await manager.begin_capture(session) is True
        assert await manager.install_capture(
            session=session,
            request=request,
            created_at=now,
            searches_started=1,
        )
        assert await manager.try_search(request) is None

    assert await manager.begin_capture(_CaptureSession()) is False

    now = 300.0
    assert await manager.begin_capture(_CaptureSession()) is True


@pytest.mark.asyncio
async def test_manager_defers_lru_eviction_until_facade_finalizes_a_successful_install() -> None:
    first = _request("서울", "부산")
    second = _request("서울", "대전")
    clients = [_ReplayClient(_result(first)), _ReplayClient(_result(second))]
    manager = _manager(factory=lambda *_args, **_kwargs: clients.pop(0), route_cache_size=1)

    for request in (first, second):
        session = _CaptureSession()
        assert await manager.begin_capture(session) is True
        assert (
            await manager.install_capture(
                session=session,
                request=request,
                created_at=0,
                searches_started=1,
            )
            is True
        )

    assert set(manager.active_leases) == {manager.route_key(first), manager.route_key(second)}
    await manager.finalize_install(second)

    assert set(manager.active_leases) == {manager.route_key(second)}


def test_manager_does_not_reverse_depend_on_pydoll_browser_facade() -> None:
    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_pydoll_http_replay.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert "korail_pydoll_browser" not in imported_modules


class _MutableClock:
    """테스트가 당길 수 있는 단조 시계 — 리플레이 페이싱 가드 검증용."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _paced_manager(
    *,
    clock: _MutableClock,
    factory,
    first_replay_min_age_seconds: float,
    min_call_interval_seconds: float,
    reuse_ttl_seconds: float = 60.0,
    reuse_max_searches: int = 3,
) -> PydollHttpReplayManager:
    return PydollHttpReplayManager(
        timeout_seconds=25,
        reuse_ttl_seconds=reuse_ttl_seconds,
        reuse_max_searches=reuse_max_searches,
        route_cache_size=4,
        monotonic=clock,
        client_factory=factory,
        cleanup=_cleanup,
        first_replay_min_age_seconds=first_replay_min_age_seconds,
        min_call_interval_seconds=min_call_interval_seconds,
    )


async def _install_lease(
    manager: PydollHttpReplayManager,
    session: KorailHttpReplayCaptureSession,
    request: BrowserSeatSearchRequest,
    *,
    created_at: float,
) -> None:
    assert await manager.begin_capture(session) is True
    assert (
        await manager.install_capture(
            session=session,
            request=request,
            created_at=created_at,
            searches_started=0,
        )
        is True
    )


@pytest.mark.asyncio
async def test_first_replay_after_cold_start_install_is_paced_to_the_browser_flow(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 형태 A(12-19 포렌식): 콜드 스타트 브라우저 조회가 성공하고 리스가 설치된 직후
    # 2~9초 뒤 첫 비브라우저 리플레이가 -8003으로 제한되던 패턴. 가드는 첫 리플레이를
    # 최소 연령 이후로 지연하고, 그 전에는 리플레이 호출 없이 None을 반환해 호출자
    # (액터)가 사용자 동급의 브라우저 흐름으로 폴백하게 한다 — 계정은 동결되지 않는다.
    request = _request()
    session: KorailHttpReplayCaptureSession = _CaptureSession()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
    )
    caplog.set_level(logging.INFO)
    await _install_lease(manager, session, request, created_at=clock.now)

    assert await manager.try_search(request) is None
    assert replay.requests == []
    assert "event=replay_paced" in caplog.text
    assert len(manager.active_leases) == 1  # 페이싱은 리스를 보존한다

    clock.advance(30.0)
    assert await manager.try_search(request) == _result(request)
    assert len(replay.requests) == 1


@pytest.mark.asyncio
async def test_consecutive_replays_on_the_same_route_respect_the_minimum_interval(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 형태 B(12-19 포렌식): 동일 리스 위 ~2초 간격 연쇄 조회 중 간격이 좁은 호출이
    # 간헐적으로 -8003에 걸리던 패턴. 직전 호출 대비 최소 간격 미달 시 리플레이를
    # 보류하고 브라우저 폴백을 허용한다.
    request = _request()
    session: KorailHttpReplayCaptureSession = _CaptureSession()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
    )
    caplog.set_level(logging.INFO)
    await _install_lease(manager, session, request, created_at=clock.now)

    clock.advance(30.0)
    assert await manager.try_search(request) == _result(request)
    assert len(replay.requests) == 1

    # 직전 리플레이 직후 재시도: 최소 간격(10초) 미달 → 페이싱, 리플레이 미호출.
    assert await manager.try_search(request) is None
    assert len(replay.requests) == 1
    assert "event=replay_paced" in caplog.text

    clock.advance(10.0)
    assert await manager.try_search(request) == _result(request)
    assert len(replay.requests) == 2


@pytest.mark.asyncio
async def test_replay_pacing_guards_disabled_preserve_immediate_reuse() -> None:
    # 가드를 0으로 끄면 기존 즉시 재사용 동작이 그대로다(운영 기본값 30/10초는
    # 런타임 환경변수 배선이 담당 — 매니저 기본은 비활성이라 기존 테스트 계약 불변).
    request = _request()
    session: KorailHttpReplayCaptureSession = _CaptureSession()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=0.0,
        min_call_interval_seconds=0.0,
    )
    await _install_lease(manager, session, request, created_at=clock.now)

    assert await manager.try_search(request) == _result(request)
    clock.advance(1.0)
    assert await manager.try_search(request) == _result(request)
    assert len(replay.requests) == 2


@pytest.mark.asyncio
async def test_repeated_reinstall_preserves_the_anchor_so_replay_survives_continuous_queries(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # t_353ee16f(12-21, t_1da64f8d 보고서 §4 제안 A): 프로덕션 데스스크루 재현 — 관측
    # 루프가 공식 조회를 반복할 때마다 리스가 새 앵커로 재설치되어 첫 리플레이 연령
    # 가드(기본 30초)가 영구 미달이던 구조(24.4시간 관측 리플레이 성공 0건). 유효한
    # 기존 리스가 있는 재설치는 원 캡처 시각 앵커와 사용 회수를 보존해야 한다.
    request = _request()
    clock = _MutableClock()

    class _TimestampedReplay(_ReplayClient):
        def __init__(self) -> None:
            super().__init__(_result(request))
            self.moments: list[float] = []

        async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
            self.moments.append(clock.now)
            return await super().search(request)

    replay = _TimestampedReplay()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
        reuse_ttl_seconds=300.0,
        reuse_max_searches=100,
    )
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_http_replay")
    start = clock.now

    for _ in range(5):  # 원 앵커 연령 30초 미만: 리플레이는 아직 발화하면 안 된다.
        session: KorailHttpReplayCaptureSession = _CaptureSession()
        await _install_lease(manager, session, request, created_at=clock.now)
        await manager.try_search(request)
        clock.advance(7.0)
    assert replay.requests == []

    for _ in range(55):  # 관측 주기 약 7초의 연속 공식 조회 루프.
        session: KorailHttpReplayCaptureSession = _CaptureSession()
        await _install_lease(manager, session, request, created_at=clock.now)
        await manager.try_search(request)
        clock.advance(7.0)

    # 원 캡처 세대 앵커 기준 30초가 지난 뒤부터 리플레이가 재개되고 보존 마커가 남는다.
    assert len(replay.requests) >= 5
    assert all(moment - start >= 30.0 for moment in replay.moments)
    assert "event=lease_anchor_preserved" in caplog.text


@pytest.mark.asyncio
async def test_reinstall_over_a_valid_lease_preserves_its_remaining_replay_budget(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 사용잔량 보존 계약: 유효 리스 위 재설치는 이전 리스의 사용 회수를 이어받아
    # 잔여 예산이 재설치마다 초기화되지 않는다. 한계 도달 시 기존대로 search_limit로
    # 퇴역한다(예산 갱신으로 무한 재사용 방지). 전달된 새 세션 카운트는 보존을 덮어쓰지 않는다.
    request = _request()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
        reuse_ttl_seconds=300.0,
        reuse_max_searches=3,
    )
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_http_replay")
    await _install_lease(manager, _CaptureSession(), request, created_at=clock.now)

    clock.advance(30.0)
    assert await manager.try_search(request) == _result(request)  # 사용 1회.
    clock.advance(10.0)
    assert await manager.try_search(request) == _result(request)  # 사용 2회.
    clock.advance(5.0)

    # 공식 조회가 다시 성공해 재설치를 시도한다 — 세션 카운트(7)는 전달되지만
    # 유효 리스의 잔여 예산(한계 3 중 2 사용)과 원 앵커를 보존해야 한다.
    session: KorailHttpReplayCaptureSession = _CaptureSession()
    assert await manager.begin_capture(session) is True
    assert (
        await manager.install_capture(
            session=session,
            request=request,
            created_at=clock.now,
            searches_started=7,
        )
        is True
    )
    lease = cast(Any, manager.active_leases[manager.route_key(request)])
    assert lease.created_at == 1_000.0  # 원 캡처 시각 앵커 유지.
    assert lease.searches_started == 2  # 잔여 예산 보존(전달 세션 카운트 아님).

    clock.advance(10.0)
    assert await manager.try_search(request) == _result(request)  # 마지막 잔여 예산 사용.
    clock.advance(5.0)
    assert await manager.try_search(request) is None  # 한계 도달 → search_limit 퇴역.
    assert "reason=search_limit" in caplog.text
    assert manager.active_leases == {}


@pytest.mark.asyncio
async def test_reinstall_over_an_expired_lease_starts_a_fresh_generation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # TTL 경계 가드: 앵커 보존은 '유효' 리스 한정이다. 만료된 리스 위 재설치는 원
    # 앵커를 물려받지 않고 새 세대를 시작하며, 새 세대는 설치 시각부터 연령 가드를
    # 다시 통과한 뒤 리플레이한다(기존 TTL 수명 계약 불변).
    request = _request()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
    )
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_http_replay")
    await _install_lease(manager, _CaptureSession(), request, created_at=clock.now)

    clock.advance(70.0)  # reuse_ttl_seconds=60 초과 — 이전 세대는 만료 상태.
    await _install_lease(manager, _CaptureSession(), request, created_at=clock.now)
    lease = cast(Any, manager.active_leases[manager.route_key(request)])
    assert lease.created_at == clock.now  # 보존 대신 새 설치 시각으로 갱신.
    assert "event=lease_anchor_preserved" not in caplog.text

    clock.advance(30.0)
    assert await manager.try_search(request) == _result(request)


@pytest.mark.asyncio
async def test_reinstall_over_a_valid_lease_keeps_the_minimum_call_interval_anchor(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 형태 B 보호 연속성: 재설치는 직전 리플레이 시각 앵커(last_call_at)까지 보존해야
    # 재설치 직후 조회가 최소 간격(10초) 가드를 우회하지 않는다. 페이싱 사유도
    # call_interval 이어야 하며, 신설시로 보이면 first_replay_too_early로 위장된다.
    request = _request()
    replay = _ReplayClient(_result(request))
    clock = _MutableClock()
    manager = _paced_manager(
        clock=clock,
        factory=lambda *_args, **_kwargs: replay,
        first_replay_min_age_seconds=30.0,
        min_call_interval_seconds=10.0,
        reuse_ttl_seconds=300.0,
        reuse_max_searches=100,
    )
    caplog.set_level(logging.INFO, logger="rail_waitlist.korail_pydoll_http_replay")
    await _install_lease(manager, _CaptureSession(), request, created_at=clock.now)
    clock.advance(30.0)
    assert await manager.try_search(request) == _result(request)  # 첫 리플레이.
    clock.advance(5.0)
    # 유효 리스 위 재설치(관측 루프의 공식 조회 성공).
    await _install_lease(manager, _CaptureSession(), request, created_at=clock.now)

    clock.advance(2.0)
    assert await manager.try_search(request) is None  # 직전 호출 7초 — 간격 미달.
    assert len(replay.requests) == 1
    assert "reason=call_interval" in caplog.text

    clock.advance(8.0)
    assert await manager.try_search(request) == _result(request)  # 간격 15초 — 통과.
    assert len(replay.requests) == 2
