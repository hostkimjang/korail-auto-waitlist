"""조회 단계 제한 승격 분리 회귀 (t_3d9c9b56, 12-19 정책 개정).

코레일 조회/replay 단계의 제한 마커(-8003/http_replay 등)는 12-19 새벽 실측에서
인증 유지 세션(login_failures=0)인데도 계정 차원 동결로 승격됐다: 조회 단계
보호 신호가 공유 로그인 홀드(provider-admission)를 열어 보호 에스컬레이션 사다리
(step 1 = 수 시간)까지 올랐고, 관측 목표와 UI '자동 로그인 대기' 표시가 함께 밀렸다.

개정된 계약:
- 조회/replay 단계 제한 신호는 조회 쿨다운(프로세스 로컬 60초급)+재시도로만 처리한다.
  공유 로그인 홀드·에스컬레이션 사다리·계정 강등을 올리지 않는다.
- 로그인 홀드/에스컬레이션 승격은 로그인 제출 실패(login_failed) 또는 로그인 시도
  중 보호 신호(auth_actor/reservation_actor 경로)일 때만 유지한다.
- 조회 단계 제한이 반복되어도 계정이 동결되지 않고, 어댑터가 보고하는 60초급
  쿨다운 이후 재시도가 브라우저 조회에 그대로 성립한다(12-19 리드 추가 기준 ⑩).
- 12-23 포렌식 후속(t_935016a2): 연속 거부가 관측되면 조회 쿨다운이
  base×(1,2,5,10) 램프로 점진 확장(기본 60초면 60→120→300→600초 상한)되고,
  성공 관측 시 카운터를 리셋해 다음 거부는 다시 base부터 시작한다. '반복 무동결'
  계약은 그대로다 — 램프는 공유 로그인 홀드나 계정 강등을 열지 않으며, 홀드 만료
  후 재시도가 브라우저 조회에 도달하는 것(관측 루프의 빠른 복구 경로)을 보존한다.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from types import SimpleNamespace
from typing import cast

import pytest

from rail_waitlist.korail_browser_automation import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    BrowserTrainSnapshot,
    KorailBrowserAutomation,
)
from rail_waitlist.korail_http_replay import KorailHttpReplayPlan
from rail_waitlist.korail_pydoll_contracts import (
    PydollPageSnapshot,
    PydollSeatBox,
    PydollTrainRow,
)
from rail_waitlist.korail_sidecar import search_coordinator
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import admit_login_submission
from rail_waitlist.korail_sidecar.pydoll.search_actor import PydollReadOnlySearchActor


def request() -> BrowserSeatSearchRequest:
    return BrowserSeatSearchRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        departure_from=time(14),
        departure_to=time(18),
        passenger_count=1,
    )


def result() -> BrowserSeatSearchResult:
    return BrowserSeatSearchResult(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        passenger_count=1,
        observed_at=datetime(2026, 8, 1, 4, tzinfo=UTC),
        trains=[
            BrowserTrainSnapshot(
                train_number="43",
                train_type="KTX",
                departure_at=datetime.fromisoformat("2026-08-03T15:45:00+09:00"),
                arrival_at=datetime.fromisoformat("2026-08-03T18:30:00+09:00"),
                standard="standing_plus_seat",
                first="sold_out",
            ),
        ],
    )


class _Clock:
    """테스트가 앞당길 수 있는 단조 시계 — 쿨다운/홀드 만료 재현용."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FakeClient:
    def __init__(self, *, failure: Exception | None = None) -> None:
        self.calls = 0
        self.failure = failure

    async def search(self, data: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        self.calls += 1
        if self.failure is not None:
            raise self.failure
        return result()


async def assert_no_shared_hold(hold: MemoryProviderCooldown) -> None:
    """조회 단계 제한이 공유 로그인 홀드를 열지 않았는지 검증한다."""

    try:
        await hold.check("login")
    except ProviderCooldownDeferred as error:
        pytest.fail(
            "조회 단계 제한이 로그인 홀드를 열었다: "
            f"{error.reason} retry_after={error.retry_after_seconds}s"
        )
    assert hold.remaining("login") == 0
    # 계정 로그인 실패 누적과 로그인 보호 에스컬레이션 사다리도 움직이면 안 된다.
    assert hold._login_failures == 0
    assert hold._protection_steps["login"] == 0


async def test_query_stage_protection_does_not_open_shared_login_hold() -> None:
    # 12-19 실측 재현: 인증 유지 세션에서 조회 단계 marker_code_8003(stage=http_replay).
    clock = _Clock()
    client = FakeClient(failure=BrowserProtectionDetected("marker_code_8003", "http_replay"))
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)

    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())

    await assert_no_shared_hold(hold)


async def test_query_stage_protection_keeps_only_query_cooldown_and_retry_recovers() -> None:
    clock = _Clock()
    client = FakeClient(failure=BrowserProtectionDetected("marker_code_8003", "http_replay"))
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)

    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    assert client.calls == 1

    # 쿨다운 창 안의 재시도는 브라우저 두 번째 호출 없이 같은 제한으로 거절된다.
    # 보류는 재시작을 버티도록 공용 저장소의 조회 전용 항목에 있으므로 그 판정이 먼저 나온다.
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await automation.search(request())
    assert deferred.value.reason == "provider_access_restricted"
    assert client.calls == 1

    # 60초급 쿨다운 만료 후 재시도가 브라우저 조회에 그대로 성립해야 한다
    # (관측 목표가 수 시간으로 밀리지 않는 계약).
    clock.now = 61.0
    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    assert client.calls == 2


async def test_repeated_query_stage_restrictions_never_freeze_the_account() -> None:
    # 리드 추가 기준 ⑩: 조회 성공과 제한이 교대로 재발해도 계정 동결이 없어야 한다.
    # t_935016a2 램프: 연속 거부가 이어지면 쿨다운이 base×(1,2,5,10)로 넓어져
    # 600초에서 상한에 고정된다. 각 사이클은 확장된 홀드가 만료될 때까지 브라우저
    # 조회를 늘리지 않고, 만료 후 재시도가 그대로 성립한다 — 계정은 여전히 동결되지 않는다.
    clock = _Clock()
    client = FakeClient(failure=BrowserProtectionDetected("marker_code_8003", "http_replay"))
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)

    expected_holds = [60, 120, 300, 600, 600, 600]
    for cycle in range(6):
        with pytest.raises(BrowserProtectionDetected):
            await automation.search(request())
        await assert_no_shared_hold(hold)
        # 매 사이클 정확히 한 번의 브라우저 조회가 재시도 경로로 통과한다.
        assert client.calls == cycle + 1
        assert automation._cooldown is not None
        # 홀드 길이가 램프 단계와 일치한다(상한 도달 뒤에는 더 넓어지지 않는다).
        assert round(automation._cooldown.expires_at - clock.now) == expected_holds[cycle]
        # 홀드 안의 재시도는 Chromium에 도달하지 않는다 — 램프가 '거부 후 강제
        # 재시도'를 줄이는 동작 그 자체(버스트 방지).
        with pytest.raises(ProviderCooldownDeferred):
            await automation.search(request())
        assert client.calls == cycle + 1
        clock.now += float(expected_holds[cycle]) + 1.0


async def test_pending_search_ignores_a_new_login_hold_and_uses_query_flow() -> None:
    # 분리 후에는 로그인 제출이 열어도 대기 중인 열차 조회는 막히지 않는다.
    started = asyncio.Event()
    release = asyncio.Event()
    hold = MemoryProviderCooldown()
    client = FakeClient()
    automation = KorailBrowserAutomation(client, provider_cooldown=hold)

    async def prewarm() -> bool:
        started.set()
        await release.wait()
        await hold.protection_detected()
        return False

    async with asyncio.timeout(3):
        login = asyncio.create_task(automation.run_prewarm(prewarm))
        await started.wait()
        query = asyncio.create_task(automation.search(request()))
        while not automation._inflight:
            await asyncio.sleep(0)
        assert not query.done() and client.calls == 0
        release.set()
        assert not await login
        assert await query == result()
    assert client.calls == 1
    assert automation._consecutive_protection_failures == 0


async def test_long_search_defers_prewarm_without_spending_the_protection_ladder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_coordinator, "PREWARM_GATE_WAIT_SECONDS", 0.01)
    started = asyncio.Event()
    release = asyncio.Event()
    hold = MemoryProviderCooldown()
    checks = 0

    class SlowClient(FakeClient):
        async def search(self, data: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
            started.set()
            await release.wait()
            return await super().search(data)

    async def prewarm() -> bool:
        nonlocal checks
        checks += 1
        return True

    client = SlowClient()
    automation = KorailBrowserAutomation(client, provider_cooldown=hold)
    async with asyncio.timeout(3):
        query = asyncio.create_task(automation.search(request()))
        await started.wait()
        with pytest.raises(ProviderCooldownDeferred) as postponed:
            await automation.run_prewarm(prewarm)
        assert postponed.value.reason == "provider_unavailable"
        assert postponed.value.retry_after_seconds == 10
        assert checks == 0 and not query.done()
        release.set()
        assert await query == result()
        assert await automation.run_prewarm(prewarm)
    assert checks == client.calls == 1
    assert automation._consecutive_protection_failures == 0
    await assert_no_shared_hold(hold)


async def test_cancelled_or_failed_prewarm_releases_search_slot_without_faking_a_hold() -> None:
    hold = MemoryProviderCooldown()
    client = FakeClient()
    automation = KorailBrowserAutomation(client, provider_cooldown=hold)
    started = asyncio.Event()

    async def suspended() -> bool:
        started.set()
        await asyncio.Event().wait()
        return True

    async def dispatched() -> bool:
        raise TimeoutError("transport expired")

    async with asyncio.timeout(3):
        task = asyncio.create_task(automation.run_prewarm(suspended))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(TimeoutError, match="transport expired"):
            await automation.run_prewarm(dispatched)
        assert await automation.search(request()) == result()
    assert client.calls == 1
    await assert_no_shared_hold(hold)


@pytest.mark.parametrize(("api_hold", "expected"), [(None, 60), (3_000, 3_000)])
async def test_restricted_queries_keep_the_session_check_and_only_veto_a_new_login(
    api_hold: int | None, expected: int
) -> None:
    clock = _Clock()
    hold = MemoryProviderCooldown(clock=clock)
    client = FakeClient(failure=BrowserProtectionDetected("marker_macro_err1", "wait_result"))
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)
    checks: list[str] = []
    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())

    async def still_signed_in() -> bool:
        checks.append("checked")
        return True

    async def signed_out() -> bool:
        checks.append("checked")
        await admit_login_submission()
        checks.append("submitted")
        return True

    assert await automation.run_prewarm(still_signed_in, submission_hold_seconds=api_hold)
    with pytest.raises(ProviderCooldownDeferred) as vetoed:
        await automation.run_prewarm(signed_out, submission_hold_seconds=api_hold)
    assert vetoed.value.reason == "provider_access_restricted"
    assert vetoed.value.retry_after_seconds == expected
    assert checks == ["checked", "checked"]
    # The veto is not a login verdict and never reaches the account ladder.
    await assert_no_shared_hold(hold)

    clock.now = float(expected)
    assert await automation.run_prewarm(signed_out)
    assert checks[-1] == "submitted"
    # The guard never leaks into an explicit login outside the background check.
    await admit_login_submission()


async def test_query_outage_does_not_postpone_a_background_login() -> None:
    hold = MemoryProviderCooldown()
    await hold.query_failed(flow="query")
    automation = KorailBrowserAutomation(FakeClient(), provider_cooldown=hold)

    async def signed_out() -> bool:
        await admit_login_submission()
        return True

    assert await automation.run_prewarm(signed_out)


async def test_sidecar_starts_a_fresh_streak_after_the_same_quiet_window_as_redis() -> None:
    clock = _Clock()
    client = FakeClient(failure=BrowserProtectionDetected("marker_code_8003", "wait_result"))
    automation = KorailBrowserAutomation(client, monotonic=clock)
    for when, expected in [(0, 60), (61, 120), (1261, 60)]:
        clock.now = float(when)
        with pytest.raises(BrowserProtectionDetected):
            await automation.search(request())
        with pytest.raises(ProviderCooldownDeferred) as blocked:
            await automation.check_background_login()
        assert blocked.value.retry_after_seconds == expected
    assert client.calls == 3


async def test_query_success_resets_the_restriction_ramp() -> None:
    # t_935016a2 완료 기준 '성공 관측 시 정상 주기로 즉시 복귀': 거부 2회로 램프를
    # 2단계(120초)까지 올린 뒤 성공을 관측하면, 다음 거부는 다시 base(60초)부터
    # 시작한다 — 램프 잔존이 복구 경로를 느리게 하면 안 된다.
    clock = _Clock()
    failure = BrowserProtectionDetected("marker_code_8003", "http_replay")
    client = FakeClient(failure=failure)
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)

    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    clock.now = 61.0
    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    assert client.calls == 2
    assert automation._cooldown is not None
    assert round(automation._cooldown.expires_at - clock.now) == 120

    # 성공 관측 → 램프 리셋.
    client.failure = None
    clock.now = 182.0
    await automation.search(request())
    assert client.calls == 3

    # 다시 거부 → 다음 홀드는 base(60초). 램프가 남아 있었다면 120초라 아래
    # +61초 프로브가 Chromium에 도달하지 못했을 것이다.
    client.failure = failure
    clock.now = 183.0
    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    assert client.calls == 4
    assert automation._cooldown is not None
    assert round(automation._cooldown.expires_at - clock.now) == 60

    # base 홀드 만료 후 재시도가 그대로 성립한다(관측 루프의 빠른 복구 경로).
    clock.now = 244.0
    with pytest.raises(BrowserProtectionDetected):
        await automation.search(request())
    assert client.calls == 5


async def test_query_stage_rate_limit_does_not_open_shared_login_hold() -> None:
    clock = _Clock()
    client = FakeClient(failure=BrowserRateLimited())
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(
        client,
        provider_cooldown=hold,
        monotonic=clock,
        rate_limit_cooldown_seconds=300,
    )

    with pytest.raises(BrowserRateLimited):
        await automation.search(request())

    await assert_no_shared_hold(hold)
    with pytest.raises(BrowserRateLimited):
        await automation.search(request())
    assert client.calls == 1
    clock.now = 301.0
    with pytest.raises(BrowserRateLimited):
        await automation.search(request())
    assert client.calls == 2


async def test_login_hold_does_not_gate_queries_after_separation() -> None:
    # 분리 후에는 로그인 홀드가 열차 조회를 막지 않는다. 로그인 확인만 막는다.
    clock = _Clock()
    client = FakeClient()
    hold = MemoryProviderCooldown(clock=clock)
    automation = KorailBrowserAutomation(client, provider_cooldown=hold, monotonic=clock)

    await hold.login_failed(500, "http_error")
    assert await automation.search(request()) == result()
    assert client.calls == 1
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await hold.check("login")
    assert deferred.value.reason == "provider_unavailable"


# ---------------------------------------------------------------------------
# 액터(사이드카 내부 조회 경로) 수준 — 프로세스 로컬 게이트 앞단에서도
# 조회 단계 보호 신호가 공유 홀드를 올리지 않아야 한다.
# ---------------------------------------------------------------------------


@dataclass
class _ReadOnlySession:
    events: list[str] = field(default_factory=list)

    async def open(self) -> PydollPageSnapshot:
        self.events.append("open")
        return PydollPageSnapshot(body_text="KORAIL 열차 조회", rows=())

    async def navigate(self, _url: str) -> PydollPageSnapshot:
        raise AssertionError("direct navigation is not expected")

    async def navigate_fresh(self, _url: str) -> PydollPageSnapshot:
        raise AssertionError("direct navigation is not expected")

    async def choose_station(self, kind: str, station: str) -> None:
        self.events.append(f"station:{kind}:{station}")

    async def choose_schedule(self, travel_date: date, departure_hour: int) -> None:
        self.events.append(f"schedule:{travel_date.isoformat()}:{departure_hour}")

    async def current_station(self, kind: str) -> str:
        return ""

    async def current_schedule(self) -> tuple[date, int]:
        return date(2026, 8, 3), 14

    async def current_passenger(self) -> str:
        return "총 1명"

    def reset_search_state(self) -> None:
        return None

    def dynapath_asset_window(self) -> AbstractAsyncContextManager[None]:
        return nullcontext()

    async def capture_dynapath_install(self, *, include_env: bool) -> None:
        return None

    async def begin_http_replay_capture(self) -> None:
        raise AssertionError("reuse is disabled")

    async def export_http_replay_plan(self, **_kwargs: object) -> object:
        raise AssertionError("reuse is disabled")

    async def submit_once(self) -> None:
        self.events.append("submit")

    async def wait_for_result(self) -> PydollPageSnapshot:
        self.events.append("wait")
        raise AssertionError("result is not reached: the guard fires first")

    async def expand_results(
        self, snapshot: PydollPageSnapshot, _max_actions: int
    ) -> PydollPageSnapshot:
        return snapshot


class _SessionContext:
    def __init__(self, session: _ReadOnlySession) -> None:
        self.session = session

    async def __aenter__(self) -> _ReadOnlySession:
        self.session.events.append("enter")
        return self.session

    async def __aexit__(self, _exc_type, _exc_value, _traceback) -> None:
        self.session.events.append("exit")


async def _cleanup(awaitable) -> None:
    await awaitable


def _protection_guard(_snapshot: PydollPageSnapshot, _stage: str) -> None:
    raise BrowserProtectionDetected("marker_code_8003", "wait_result")


async def test_actor_query_stage_protection_does_not_promote_account_hold() -> None:
    hold = MemoryProviderCooldown(clock=lambda: 0)
    session = _ReadOnlySession()
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=0,
        session_reuse_max_searches=1,
        station_identity_resolver=None,
        monotonic=lambda: 0,
        cleanup=_cleanup,
        response_safety_guard=_protection_guard,
        http_replay_client_factory=lambda *_args, **_kwargs: object(),
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
        provider_cooldown=hold,
    )

    with pytest.raises(BrowserProtectionDetected):
        await actor.search(request())

    await assert_no_shared_hold(hold)
    # 세션 정리는 기존 계약을 유지한다.
    assert "exit" in session.events


# ---------------------------------------------------------------------------
# 리드 ②(12-19 05:05): 콜드 스타트 직후 첫 리플레이 지연 + 동일 경로 최소 간격
# 가드 — '동결 안 함'만이 아니라 '좌석 조회가 실제로 성공'하는 것까지 완료 기준.
# 페이싱은 리플레이 호출을 보류하고 호출자를 브라우저 흐름으로 폴백시킨다.
# ---------------------------------------------------------------------------


@dataclass
class _CapturingSuccessSession:
    """콜드 스타트 브라우저 조회가 성공하고 리플레이 캡처/설치가 가능한 세션 모의."""

    events: list[str] = field(default_factory=list)
    stations: dict[str, str] = field(default_factory=lambda: {"departure": "", "arrival": ""})
    schedule: tuple[date, int] = (date(2026, 8, 3), 14)
    submitted: bool = False

    async def open(self) -> PydollPageSnapshot:
        self.events.append("open")
        return PydollPageSnapshot(body_text="KORAIL 열차 조회", rows=())

    async def navigate(self, _url: str) -> PydollPageSnapshot:
        raise AssertionError("direct navigation is not expected")

    async def navigate_fresh(self, _url: str) -> PydollPageSnapshot:
        raise AssertionError("direct navigation is not expected")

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
        self.submitted = False

    def dynapath_asset_window(self) -> AbstractAsyncContextManager[None]:
        return nullcontext()

    async def capture_dynapath_install(self, *, include_env: bool) -> None:
        return None

    async def begin_http_replay_capture(self) -> None:
        self.events.append("capture_begin")

    async def export_http_replay_plan(self, **_kwargs: object) -> object:
        return cast(KorailHttpReplayPlan, SimpleNamespace(captured_request_count=1))

    async def submit_once(self) -> None:
        self.submitted = True
        self.events.append("submit")

    async def wait_for_result(self) -> PydollPageSnapshot:
        self.events.append("wait")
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

    async def expand_results(
        self, snapshot: PydollPageSnapshot, _max_actions: int
    ) -> PydollPageSnapshot:
        return snapshot


class _CountingReplayClient:
    def __init__(self) -> None:
        self.search_calls = 0

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        self.search_calls += 1
        return result()

    async def close(self) -> None:
        return None


async def test_actor_young_lease_paces_first_replay_and_still_succeeds_via_browser() -> None:
    clock = _Clock()
    clock.now = 1_000.0
    session = _CapturingSuccessSession()
    replay_client = _CountingReplayClient()
    hold = MemoryProviderCooldown(clock=clock)
    actor = PydollReadOnlySearchActor(
        page_url="https://www.korail.com/ticket/search/general",
        timeout_ms=1_000,
        headless=True,
        session_factory=lambda *_: _SessionContext(session),
        session_reuse_ttl_seconds=600,
        session_reuse_max_searches=10,
        station_identity_resolver=None,
        monotonic=clock,
        cleanup=_cleanup,
        response_safety_guard=lambda _snapshot, _stage: None,
        http_replay_client_factory=lambda *_args, **_kwargs: replay_client,
        http_replay_route_cache_size=4,
        event_logger=logging.getLogger(__name__),
        provider_cooldown=hold,
        http_replay_first_replay_min_age_seconds=30.0,
        http_replay_min_call_interval_seconds=10.0,
    )

    # 첫 조회: 콜드 스타트 브라우저 조회가 성공하고 리플레이 리스가 설치된다.
    first = await actor.search(request())
    assert [train.train_number for train in first.trains] == ["43"]
    assert len(actor.active_http_replays) == 1

    # 두 번째 조회(리스가 아직 얇음): 첫 리플레이는 페이싱되어 리플레이 호출 없이
    # 브라우저 흐름으로 통과하고 조회는 성공해야 한다 — '좌석 조회가 실제로 성공'.
    second = await actor.search(request())
    assert [train.train_number for train in second.trains] == ["43"]
    assert replay_client.search_calls == 0
    await assert_no_shared_hold(hold)
