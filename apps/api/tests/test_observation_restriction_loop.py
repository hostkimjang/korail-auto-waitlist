"""출처 모듈(관측 그룹) 조회 제한 서리·백오프 통합 회귀 (카드 t_11786671).

에피소드 포렌식(2026-12-23/24, 24시간+ 조회 차단): 어댑터가 코레일 조회를
``macro_err1``로 거부하는 동안 워커의 ``process_due_watches`` 비트가 활성 워치
만료마다 재조회했다. 거부마다 갱신된 공유 홀드(``seat-status:cooldown:korail-browser``,
TTL 60초)가 만료되는 순간에 워치가 다시 만료돼 게이트가 해지되고, 처리 오버헤드
(~4초)만큼 늦은 재호출이 사이트를 다시 때렸다 — 어댑터 로그 거부 728건의 간격
중앙값 64.1초가 그 루프다.

출처 모듈의 유예 계약(``observations/group_application.py``): 관측 결과가 ERROR이면
소유자(어댑터·쿼리 런타임 카운터 램프, t_935016a2)가 쓴 공유 홀드의 지평선인
``observation_deferred_until()``을 그대로 읽어 ``cooldown_until == next_check_at``으로
박는다. 따라서 홀드가 base×(1,2,5,10) 램프로 확장되면 워치 재시도 간격이 자동으로
함께 늘어나고, 성공 관측이 소유자 카운터를 리셋하면 관리자 관측 인터벌로 돌아간다.

이 파일은 그 계약을 관측 그룹 계층에서 처음 고정한다:
- 연속 거부 → 유예(재시도) 간격 램프 확장·상한,
- 성공 관측 → 기본 페스로 복구 + 다음 거부는 다시 베이스부터(소유자 리셋 계약),
- 에피소드 중 게이트 해지 전 사이트 재호출 차단(그룹 시작 pre-check 유예),
- 유예 결정의 구조화 로그 마커(``event=observation_group_deferred``) — 포렌식이
  Redis TTL·DB 필드 역산 없이도 워치 수준 서리를 보이게 한다.

KORAIL 소유자 쪽 램프 배선 자체는 ``test_korail_browser_seat_source.py``와
``test_korail_query_stage_restriction_policy.py``가 고정한다. 이 파일은 프로바이더
중립인 관측 그룹의 유예 메커니즘을 실제 램프 정책 함수로 구동해 확인한다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest

from rail_waitlist.domain import (
    Provider,
    ReservationPolicy,
    SeatClass,
    SeatObservationStatus,
    WatchStatus,
)
from rail_waitlist.korail_sidecar.protection_backoff import protection_backoff_seconds
from rail_waitlist.models import Watch, WatchCandidate
from rail_waitlist.observations.group_application import (
    WATCH_DEFERRAL_JITTER_MAX_RATIO,
    ObservationGroupDependencies,
    ObservationTarget,
    process_watch_group_observation,
    watch_deferral_jitter_seconds,
)
from rail_waitlist.reservations.attempt_policy import (
    is_unresolved_unknown_manual_rearm_source,
)
from rail_waitlist.schemas import ProviderCapabilities, SeatObservationResult
from rail_waitlist.services import (
    add_outbox_event,
    apply_watch_transition,
    finish_observation_cycle,
    get_or_create_provider_circuit,
    is_confirmed_absent_retry_source,
    is_payment_hold_ended,
    latest_observation_fingerprint,
    record_seat_observation,
)

DEFER_LOG_MARKER = "event=observation_group_deferred"
BASE_COOLDOWN_SECONDS = 60
ADMIN_DEFAULT_OBSERVATION_INTERVAL_SECONDS = 5


def dependencies(session_factory, reserved: list[ObservationTarget]):
    async def lease_is_current(_grant: object, *, now: datetime) -> bool:
        assert now.tzinfo is not None
        return True

    async def lease_is_current_in_session(_session, _grant, *, now: datetime) -> bool:
        assert now.tzinfo is not None
        return True

    async def reserve_winner(target: ObservationTarget) -> None:
        reserved.append(target)

    return ObservationGroupDependencies(
        session_factory=session_factory,
        apply_watch_transition=apply_watch_transition,
        add_outbox_event=add_outbox_event,
        get_or_create_provider_circuit=get_or_create_provider_circuit,
        latest_observation_fingerprint=latest_observation_fingerprint,
        record_seat_observation=record_seat_observation,
        finish_observation_cycle=finish_observation_cycle,
        is_confirmed_absent_retry_source=is_confirmed_absent_retry_source,
        is_unresolved_unknown_manual_rearm_source=is_unresolved_unknown_manual_rearm_source,
        is_payment_hold_ended=is_payment_hold_ended,
        reserve_winner=reserve_winner,
        lease_is_current=lease_is_current,
        lease_is_current_in_session=lease_is_current_in_session,
        provider_call_errors=(RuntimeError, ValueError),
    )


async def persist_due_watch(session_factory, *, dedupe_key: str, now: datetime) -> str:
    async with session_factory() as session:
        watch = Watch(
            provider=Provider.MOCK,
            origin="서울",
            origin_node_id="MOCK-SEOUL",
            destination="부산",
            destination_node_id="MOCK-BUSAN",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(8),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
            status=WatchStatus.SCHEDULED,
            dedupe_key=dedupe_key,
            next_check_at=now - timedelta(seconds=1),
        )
        watch.candidates.append(
            WatchCandidate(
                train_number="MOCK-001",
                departure_at=now + timedelta(days=1),
                arrival_at=now + timedelta(days=1, hours=2),
                seat_class=SeatClass.STANDARD,
                priority=1,
                state="active",
            )
        )
        session.add(watch)
        await session.commit()
        return watch.id


class RampingRestrictionAdapter:
    """공유 홀드를 쓰는 소유자 측 행동을 재현하는 테스트 어댑터.

    ERROR 관측 1건마다 연속 거부 카운터를 올리고 홀드를 램프 값
    (``protection_backoff_seconds(base, count)``)만큼 잡아 둔다 — 운영에서는
    어댑터 코디네이터·쿼리 런타임이 Redis 홀드에 쓰는 것과 같은 계약이다.
    성공 관측은 카운터를 리셋하고 홀드를 내린다(소유자 리셋 계약).
    """

    provider = Provider.MOCK

    def __init__(self, *, clock: list[datetime], failing: bool = True) -> None:
        self._clock = clock
        self.failing = failing
        self.rejections = 0
        self.observe_calls = 0
        self.hold_until: datetime | None = None

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.provider,
            timetable=False,
            official_booking_link=True,
            official_waitlist_link=False,
            seat_monitoring=True,
            reservation_once=False,
        )

    async def observation_deferred_until(self) -> datetime | None:
        return self.hold_until

    async def observe_seats(self, request) -> list[SeatObservationResult]:
        self.observe_calls += 1
        observed_at = self._clock[0]
        seat_class = request.seat_class
        if self.failing:
            self.rejections += 1
            self.hold_until = observed_at + timedelta(
                seconds=protection_backoff_seconds(BASE_COOLDOWN_SECONDS, self.rejections)
            )
            return [
                SeatObservationResult(
                    seat_class=seat_class,
                    status=SeatObservationStatus.ERROR,
                    source="mock",
                    observed_at=observed_at,
                    fresh_until=observed_at,
                    error_category="provider_unavailable",
                )
            ]
        self.rejections = 0
        self.hold_until = None
        return [
            SeatObservationResult(
                seat_class=seat_class,
                status=SeatObservationStatus.SOLD_OUT,
                source="mock",
                observed_at=observed_at,
                fresh_until=observed_at + timedelta(minutes=5),
            )
        ]


def utc(value: datetime | None) -> datetime:
    assert value is not None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def load_watch(session_factory, watch_id: str) -> Watch:
    async with session_factory() as session:
        watch = await session.get(Watch, watch_id)
        assert watch is not None
        return watch


async def test_consecutive_rejections_expand_the_watch_deferral_along_the_ladder(app) -> None:
    session_factory = app.state.test_session_factory
    start = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    clock = [start]
    watch_id = await persist_due_watch(
        session_factory,
        dedupe_key="restriction-loop-ladder",
        now=start,
    )
    adapter = RampingRestrictionAdapter(clock=clock)
    group_dependencies = dependencies(session_factory, [])
    expected_ladder = [
        protection_backoff_seconds(BASE_COOLDOWN_SECONDS, rejection) for rejection in range(1, 6)
    ]
    assert expected_ladder == [60, 120, 300, 600, 600]

    cycle_time = start
    for index, expected_seconds in enumerate(expected_ladder, start=1):
        clock[0] = cycle_time
        await process_watch_group_observation(
            [watch_id],
            cycle_time,
            provider=Provider.MOCK,
            adapter=adapter,
            lease_grant=None,
            dependencies=group_dependencies,
        )
        watch = await load_watch(session_factory, watch_id)
        deferred_until = cycle_time + timedelta(seconds=expected_seconds)
        # 유예는 공유 홀드 지평선을 그대로 따르고, 다음 확인 시각과 쿨다운이 함께 늘어난다.
        assert utc(watch.next_check_at) == deferred_until
        assert utc(watch.cooldown_until) == deferred_until
        assert watch.observation_in_flight_until is None
        assert watch.status == WatchStatus.WATCHING
        assert adapter.observe_calls == index
        # 다음 시도는 홀드 만료 순간에 다시 만료된다 — 운영 루프의 재현 조건.
        cycle_time = deferred_until

    # 램프가 상한에 닿으면 이후 거부는 상한 간격을 유지한다(무한 확장이 아닌 상한 서리).
    assert expected_ladder[-2:] == [600, 600]


async def test_successful_observation_restores_the_base_pace_and_resets_the_ladder(app) -> None:
    session_factory = app.state.test_session_factory
    start = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    clock = [start]
    watch_id = await persist_due_watch(
        session_factory,
        dedupe_key="restriction-loop-recovery",
        now=start,
    )
    adapter = RampingRestrictionAdapter(clock=clock)
    group_dependencies = dependencies(session_factory, [])

    cycle_time = start
    for _ in range(3):
        clock[0] = cycle_time
        await process_watch_group_observation(
            [watch_id],
            cycle_time,
            provider=Provider.MOCK,
            adapter=adapter,
            lease_grant=None,
            dependencies=group_dependencies,
        )
        watch = await load_watch(session_factory, watch_id)
        cycle_time = utc(watch.next_check_at)
    assert adapter.rejections == 3

    # 성공 관측: 소유자 카운터 리셋 + 관리자 기본 인터벌(행 없음 → 5초)로 복구.
    adapter.failing = False
    clock[0] = cycle_time
    await process_watch_group_observation(
        [watch_id],
        cycle_time,
        provider=Provider.MOCK,
        adapter=adapter,
        lease_grant=None,
        dependencies=group_dependencies,
    )
    watch = await load_watch(session_factory, watch_id)
    recovered_next_check = utc(watch.next_check_at)
    assert recovered_next_check == cycle_time + timedelta(
        seconds=ADMIN_DEFAULT_OBSERVATION_INTERVAL_SECONDS
    )
    # 복구 페스는 에피소드 중 서리(300초)보다 현저히 빠르다.
    assert (recovered_next_check - cycle_time) < timedelta(minutes=5)

    # 복구 뒤 첫 거부는 다시 베이스(60초)부터 — 성공 리셋 계약의 관측 그룹 단면.
    adapter.failing = True
    cycle_time = recovered_next_check
    clock[0] = cycle_time
    await process_watch_group_observation(
        [watch_id],
        cycle_time,
        provider=Provider.MOCK,
        adapter=adapter,
        lease_grant=None,
        dependencies=group_dependencies,
    )
    watch = await load_watch(session_factory, watch_id)
    assert utc(watch.next_check_at) == cycle_time + timedelta(seconds=60)
    assert adapter.rejections == 1


async def test_group_start_defers_without_querying_while_the_restriction_hold_is_active(
    app,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session_factory = app.state.test_session_factory
    start = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    clock = [start]
    watch_id = await persist_due_watch(
        session_factory,
        dedupe_key="restriction-loop-precheck",
        now=start,
    )
    adapter = RampingRestrictionAdapter(clock=clock)
    # 이전 사이클이 열어 둔 홀드가 아직 살아 있는 상태를 재현한다.
    adapter.hold_until = start + timedelta(minutes=10)
    group_dependencies = dependencies(session_factory, [])
    caplog.set_level(logging.INFO, logger="rail_waitlist.observations.group_application")

    await process_watch_group_observation(
        [watch_id],
        start,
        provider=Provider.MOCK,
        adapter=adapter,
        lease_grant=None,
        dependencies=group_dependencies,
    )

    # 에피소드 중 강제 재시도 금지: 게이트 해지 전에는 사이트를 다시 호출하지 않는다.
    assert adapter.observe_calls == 0
    watch = await load_watch(session_factory, watch_id)
    assert utc(watch.next_check_at) == start + timedelta(minutes=10)
    assert utc(watch.cooldown_until) == start + timedelta(minutes=10)
    assert watch.observation_in_flight_until is None
    # 유예 결정이 출처 모듈 로그에 남는다 — 포렌식이 Redis·DB 역산 없이 가능하도록.
    assert DEFER_LOG_MARKER in caplog.text
    assert "stage=before_query" in caplog.text
    assert "defer_seconds=600" in caplog.text


async def test_post_error_deferral_logs_the_restriction_horizon(
    app,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session_factory = app.state.test_session_factory
    start = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    clock = [start]
    watch_id = await persist_due_watch(
        session_factory,
        dedupe_key="restriction-loop-post-error",
        now=start,
    )
    adapter = RampingRestrictionAdapter(clock=clock)
    group_dependencies = dependencies(session_factory, [])
    caplog.set_level(logging.INFO, logger="rail_waitlist.observations.group_application")

    await process_watch_group_observation(
        [watch_id],
        start,
        provider=Provider.MOCK,
        adapter=adapter,
        lease_grant=None,
        dependencies=group_dependencies,
    )

    assert adapter.observe_calls == 1
    watch = await load_watch(session_factory, watch_id)
    assert utc(watch.next_check_at) == start + timedelta(seconds=60)
    assert DEFER_LOG_MARKER in caplog.text
    assert "stage=after_error" in caplog.text
    assert "watch_count=1" in caplog.text
    assert "defer_seconds=60" in caplog.text


def test_watch_deferral_jitter_is_deterministic_and_capped_by_policy() -> None:
    # 카드 t_ebeebe7f ①: 지터는 워치 ID 해시 기반 결정론 함수다 — 재기동·다수
    # 프로세스에서 동일 워치가 같은 오프셋을 유지하고, 유예 시간의 10% 상한을
    # 넘지 않으며, 해시 분산으로 동시 깨어남이 나뉜다.
    span = 600
    cap = int(span * WATCH_DEFERRAL_JITTER_MAX_RATIO)
    assert cap == 60
    sample_ids = [f"jitter-sample-{index}" for index in range(50)]
    values = [
        watch_deferral_jitter_seconds(watch_id, span, WATCH_DEFERRAL_JITTER_MAX_RATIO)
        for watch_id in sample_ids
    ]
    assert all(0 <= value <= cap for value in values)
    # 분산 실증: 서로 다른 워치 ID가 서로 다른 기상 오프셋을 만든다(전원 동일 아님).
    assert len(set(values)) >= 2
    # 결정론: 동일 입력은 동일 출력 — 실행·재기동 간 드리프트가 없다.
    assert values == [
        watch_deferral_jitter_seconds(watch_id, span, WATCH_DEFERRAL_JITTER_MAX_RATIO)
        for watch_id in sample_ids
    ]
    # 비율 방어: 기본 0·음수는 무지터, 상한 초과 비율은 클램프 — 실패 시 안전 방향.
    assert watch_deferral_jitter_seconds(sample_ids[0], span, 0.0) == 0
    assert watch_deferral_jitter_seconds(sample_ids[0], span, -1.0) == 0
    assert watch_deferral_jitter_seconds(sample_ids[0], span, 1.0) <= cap
    # 짧은 유예는 정수 초 캡이 0 — 지터 없이 지평선을 그대로 따른다.
    assert watch_deferral_jitter_seconds(sample_ids[0], 5, WATCH_DEFERRAL_JITTER_MAX_RATIO) == 0
    assert watch_deferral_jitter_seconds(sample_ids[0], 0, WATCH_DEFERRAL_JITTER_MAX_RATIO) == 0
    assert watch_deferral_jitter_seconds(sample_ids[0], -5, WATCH_DEFERRAL_JITTER_MAX_RATIO) == 0


async def test_watch_deferral_jitter_spreads_wakes_without_touching_markers_or_contract(
    app,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 카드 t_ebeebe7f ①: 지터 활성 조성에서 워치 기상 시각만 나뉜다 — 그룹 마커는
    # 비지터 지평선을 그대로 기록하고, 워치 유예 계약(cooldown_until ==
    # next_check_at)과 지평선 하한(공유 홀드 만료 전에 깨어나지 않음)은 보존된다.
    session_factory = app.state.test_session_factory
    start = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    clock = [start]
    watch_ids = [
        await persist_due_watch(
            session_factory,
            dedupe_key=f"restriction-jitter-{index}",
            now=start,
        )
        for index in range(3)
    ]
    adapter = RampingRestrictionAdapter(clock=clock)
    adapter.hold_until = start + timedelta(minutes=10)
    group_dependencies = replace(
        dependencies(session_factory, []),
        watch_deferral_jitter_ratio=WATCH_DEFERRAL_JITTER_MAX_RATIO,
    )
    caplog.set_level(logging.INFO, logger="rail_waitlist.observations.group_application")

    await process_watch_group_observation(
        watch_ids,
        start,
        provider=Provider.MOCK,
        adapter=adapter,
        lease_grant=None,
        dependencies=group_dependencies,
    )

    # 마커 불변: 지터와 무관하게 그룹 지평선(비지터)·리터럴 필드를 그대로 남긴다.
    assert DEFER_LOG_MARKER in caplog.text
    assert "stage=before_query" in caplog.text
    assert "defer_seconds=600" in caplog.text
    assert adapter.observe_calls == 0
    horizon = start + timedelta(minutes=10)
    span_seconds = 600
    for watch_id in watch_ids:
        watch = await load_watch(session_factory, watch_id)
        expected_jitter = watch_deferral_jitter_seconds(
            watch_id,
            span_seconds,
            WATCH_DEFERRAL_JITTER_MAX_RATIO,
        )
        assert expected_jitter <= int(span_seconds * WATCH_DEFERRAL_JITTER_MAX_RATIO)
        # 워치 유예 계약: 두 필드는 항상 같은(지터 포함) 시각을 가리킨다.
        assert utc(watch.cooldown_until) == utc(watch.next_check_at)
        # 지터는 지평선에 더하는 방향만 — 홀드 만료 전에 깨어나지 않는다(안전 방향).
        assert utc(watch.next_check_at) == horizon + timedelta(seconds=expected_jitter)
        assert utc(watch.next_check_at) >= horizon
        assert watch.observation_in_flight_until is None
