"""보호 신호 수신 시 자동 요청 중단·재시도 제한 모의 회귀 (t_29351d94 완료 기준 ②).

목 업스트림 하네스: 신규 네트워크 접속 0회, 실계정 로그인 0회 — 스크립트된 응답과
호출 카운터만으로 어댑터 앞단의 코레일 응답을 대신한다. 모든 판정 지점은 제품
프리미티브를 그대로 통과하므로 이 파일이 고정하는 계약은 다음 네 경로의 회귀를 잡는다.

- 시도 전 게이트: ``MemoryProviderCooldown.check``(보호 홀드)와
  ``admit_login_submission``(제출 간격) — ``ProviderCooldownDeferred`` 로 중단.
- 응답 정책: ``classify_provider_failure`` 가 보호 신호(-8003 등)를
  ``AUTH_REQUIRED`` + 차단 쿨다운 + 공식 안내 handoff 로 변환.
- 페이지 수준 신호: ``protection_trigger_from_text`` 의 코드 문자열·모달 문구 마커 분류.
- 홀드 게시·승격: ``protection_detected`` 의 사다리(6h→12h→24h 캡)와
  ``authentication_succeeded`` 의 계단 초기화(현재 홀드는 유지).
- 개정 펜스: ``protection_halt_is_active`` 의 정지 쌍·대기 펜스가 계정 행 개정과
  일치하는 세대에만 게이트를 닫고, 인증 쓰기 회전에서 자체 만료.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from rail_waitlist.domain import WatchStatus
from rail_waitlist.korail_sidecar.browser_protection import protection_trigger_from_text
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.provider_account_management.models import (
    active_protection_halt_version,
    auth_revision_micros,
)
from rail_waitlist.provider_account_management.protection_gate import protection_halt_is_active
from rail_waitlist.watch_management.provider_failure_policy import (
    BLOCK_COOLDOWN,
    PROTECTION_SIGNALS,
    RATE_LIMIT_COOLDOWN,
    classify_provider_failure,
    cooldown_until,
)

FIXED_NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
CLOCK_START = 1_700_000_000.0

# 해부 조사(t_b10d1ab6)가 관측한 대표 봉투 형태를 흉내낸다 — 실제 응답 전문 아님.
PROTECTED_ENVELOPE = {"errCode": -8003, "errMsg": "simulated protection envelope"}
SUCC_RESPONSE = {"strResult": "SUCC", "trn_infos": {"trn_info": []}}


class _FakeClock:
    """결정론적 시간원 — MemoryProviderCooldown(clock=...) 에 주입된다."""

    def __init__(self, start: float = CLOCK_START) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _MockUpstream:
    """스크립트된 코레일 대역 — 소켓 없이 자동 시도를 전부 카운트한다."""

    def __init__(
        self,
        clock: _FakeClock,
        first_response: dict,
        subsequent_response: dict,
    ) -> None:
        self._clock = clock
        self._first_response = first_response
        self._subsequent_response = subsequent_response
        self.calls: list[float] = []

    async def fetch(self) -> dict:
        self.calls.append(self._clock.now)
        if len(self.calls) == 1:
            return self._first_response
        return self._subsequent_response


class _ProtectionStopSimulation:
    """자동 요청 루프 — 모든 결정이 제품 프리미티브를 통과한다.

    시임 매핑(각 결정의 근거 코드):
    - 시도 전 게이트: provider_cooldown.MemoryProviderCooldown.check /
      admit_login_submission (중단 시 ProviderCooldownDeferred, 재시도 없이 반환)
    - 응답 정책: watch_management.provider_failure_policy.classify_provider_failure
    - 페이지 신호: korail_sidecar.browser_protection.protection_trigger_from_text
    - 홀드 게시: MemoryProviderCooldown.protection_detected (계단 승격)
    - 간격 기록: MemoryProviderCooldown.record_login_submission
    """

    def __init__(
        self,
        clock: _FakeClock,
        cooldown: MemoryProviderCooldown,
        upstream: _MockUpstream,
        *,
        pace_submissions: bool,
    ) -> None:
        self._clock = clock
        self._cooldown = cooldown
        self._upstream = upstream
        self._pace_submissions = pace_submissions

    async def auto_attempt(self) -> str:
        await self._cooldown.check()
        if self._pace_submissions:
            await self._cooldown.admit_login_submission()
        payload = await self._upstream.fetch()
        raw_code = payload.get("errCode")
        policy = classify_provider_failure(
            raw_code if isinstance(raw_code, (int, str)) else "no_code",
            now=datetime.fromtimestamp(self._clock.now, timezone.utc),
        )
        text_trigger = protection_trigger_from_text(json.dumps(payload, ensure_ascii=False))
        if text_trigger is not None or policy.reason == "provider_block_or_challenge":
            await self._cooldown.protection_detected()
            return "protected"
        if self._pace_submissions:
            await self._cooldown.record_login_submission()
        return "ok"


def _simulation(
    clock: _FakeClock,
    *,
    first_response: dict,
    subsequent_response: dict,
    login_interval_seconds: int = 0,
    jitter_ratio: float = 0.0,
    pace_submissions: bool = False,
) -> tuple[_ProtectionStopSimulation, MemoryProviderCooldown, _MockUpstream]:
    cooldown = MemoryProviderCooldown(
        clock=clock,
        login_submission_min_interval_seconds=login_interval_seconds,
        login_submission_jitter_ratio=jitter_ratio,
        jitter_rng=lambda: 0.0,
    )
    upstream = _MockUpstream(clock, first_response, subsequent_response)
    sim = _ProtectionStopSimulation(clock, cooldown, upstream, pace_submissions=pace_submissions)
    return sim, cooldown, upstream


def test_policy_classification_pins_protection_stop_and_handoff_contract() -> None:
    # 보호 신호 표본 전부가 '중단 + 수동 재개 + 공식 안내 handoff' 계약으로 수렴한다.
    protection_codes = (
        "-8003",
        "code_-8003",
        "korail_-8003",
        "-8002",
        "korail_-8002",
        "macro_err1",
        "captcha",
        "netfunnel",
        "403",
        "abnormal_access",
        "bot_challenge",
        "queue_challenge",
    )
    assert {"-8003", "-8002", "macro_err1", "captcha", "netfunnel"} <= PROTECTION_SIGNALS
    for code in protection_codes:
        result = classify_provider_failure(code, now=FIXED_NOW)
        assert result.status is WatchStatus.AUTH_REQUIRED
        assert result.cooldown_seconds == int(BLOCK_COOLDOWN.total_seconds()) == 300
        assert result.requires_manual_resume is True
        assert result.official_handoff_required is True
        assert result.reason == "provider_block_or_challenge"
        assert cooldown_until(result, FIXED_NOW) == FIXED_NOW + timedelta(seconds=300)

    # 정규화(공백·대소문자) 후에도 같은 계약이다.
    assert classify_provider_failure(" Korail_-8003 ", now=FIXED_NOW).reason == (
        "provider_block_or_challenge"
    )

    # 대조군 1: 호출 제한(429)은 보호가 아닌 쿨다운 계약이다.
    rate_limited = classify_provider_failure(429, now=FIXED_NOW)
    assert rate_limited.status is WatchStatus.COOLDOWN
    assert rate_limited.cooldown_seconds == int(RATE_LIMIT_COOLDOWN.total_seconds()) == 1800
    assert rate_limited.requires_manual_resume is False
    assert rate_limited.official_handoff_required is False
    assert rate_limited.reason == "provider_rate_limited"

    # 대조군 2: 무관 코드는 보호로 승격되지 않고 수동 재개 대상 실패로 남는다.
    unrelated = classify_provider_failure("-9999", now=FIXED_NOW)
    assert unrelated.status is WatchStatus.FAILED
    assert unrelated.cooldown_seconds is None
    assert cooldown_until(unrelated, FIXED_NOW) is None
    assert unrelated.official_handoff_required is False
    assert unrelated.reason == "provider_request_failed"

    # 대조군 3: 인증 요구는 보호와 구분된다(쿨다운·handoff 없음).
    authentication = classify_provider_failure("401", now=FIXED_NOW)
    assert authentication.status is WatchStatus.AUTH_REQUIRED
    assert authentication.cooldown_seconds is None
    assert authentication.official_handoff_required is False
    assert authentication.reason == "provider_authentication_required"


def test_page_level_classifier_detects_envelope_and_modal_markers() -> None:
    # 페이지 수준 마커는 코드 필드 문자열과 모달 문구에서 발화한다.
    assert protection_trigger_from_text("errorCode: -8003") == "marker_code_8003"
    assert protection_trigger_from_text("code:-8003") == "marker_code_8003"
    assert protection_trigger_from_text("code: 8002") == "marker_code_8002"
    assert protection_trigger_from_text("CODE-1405") == "marker_code_1405"
    assert protection_trigger_from_text("macro_err1") == "marker_macro_err1"
    assert protection_trigger_from_text("비정상 접근") == "marker_abnormal_access"
    assert protection_trigger_from_text("미허가 도구") == "marker_unauthorized_tool"
    assert protection_trigger_from_text("captcha required") == "marker_captcha"
    assert protection_trigger_from_text("NetFunnel guard") == "marker_netfunnel"
    # 한계 명기: 봉투 JSON 텍스트는 키 따옴표가 코드 패턴을 끊어 페이지 마커에 걸리지
    # 않는다 — 봉투 코드는 필드 추출 후 분류하는 API 계층 계약이다(검색 응답 보호 테스트).
    assert protection_trigger_from_text(json.dumps(PROTECTED_ENVELOPE)) is None
    # 정상 응답과 빈 문장은 보호로 오분류되지 않는다.
    assert protection_trigger_from_text(json.dumps(SUCC_RESPONSE)) is None
    assert protection_trigger_from_text("") is None


async def test_protection_signal_stops_auto_requests_without_repetition() -> None:
    clock = _FakeClock()
    sim, cooldown, upstream = _simulation(
        clock,
        first_response=PROTECTED_ENVELOPE,
        subsequent_response=SUCC_RESPONSE,
    )

    # 첫 자동 시도가 보호 봉투를 받으면 즉시 중단되고 홀드(사다리 1단계 6시간)가 열린다.
    assert await sim.auto_attempt() == "protected"
    assert upstream.calls == [clock.now]
    assert cooldown.remaining() == 21_600

    # 홀드 안에서의 모든 자동 시도는 업스트림에 도달하기 전에 중단된다(반복 0회).
    clock.advance(21_599)
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await sim.auto_attempt()
    assert deferred.value.reason == "provider_access_restricted"
    assert deferred.value.retry_after_seconds == 1
    assert upstream.calls == [CLOCK_START]

    # 홀드 만료 후의 첫 시도는 정상 응답으로 복구하고, 보호 신호가 없는 응답은
    # 홀드를 다시 열지 않는다(SUCC 오탐 방지).
    clock.advance(1)
    assert await sim.auto_attempt() == "ok"
    assert len(upstream.calls) == 2
    assert cooldown.remaining() == 0


async def test_protection_ladder_escalates_caps_and_auth_reset_resumes_at_base() -> None:
    clock = _FakeClock()
    sim, cooldown, upstream = _simulation(
        clock,
        first_response=PROTECTED_ENVELOPE,
        subsequent_response=PROTECTED_ENVELOPE,
    )

    # 연속 보호 판정은 6h→12h→24h 사다리를 타고 86400초 캡에서 멈춘다.
    assert await sim.auto_attempt() == "protected"
    assert cooldown.remaining() == 21_600
    clock.advance(21_600)
    assert await sim.auto_attempt() == "protected"
    assert cooldown.remaining() == 43_200
    clock.advance(43_200)
    assert await sim.auto_attempt() == "protected"
    assert cooldown.remaining() == 86_400
    clock.advance(86_400)
    assert await sim.auto_attempt() == "protected"
    assert cooldown.remaining() == 86_400  # 캡 초과 승격 없음
    assert len(upstream.calls) == 4

    # 새 인증 증거는 계단을 1단으로 되돌리되 현재 홀드는 유지한다.
    before_reset = cooldown.remaining()
    await cooldown.authentication_succeeded()
    assert cooldown.remaining() == before_reset
    clock.advance(before_reset + 1)
    assert cooldown.remaining() == 0
    assert await sim.auto_attempt() == "protected"
    assert cooldown.remaining() == 21_600  # 재셋이 아닌 1단부터 다시 상승


async def test_login_submission_interval_gate_blocks_immediate_and_repeated_resubmission() -> None:
    clock = _FakeClock()
    cooldown = MemoryProviderCooldown(
        clock=clock,
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0.0,
        jitter_rng=lambda: 0.0,
    )
    await cooldown.record_login_submission()

    # 간격 내 즉시 재제출은 게이트에서 defer되고 재시도 시각을 반환한다.
    assert cooldown.login_submission_remaining() == 1800
    assert cooldown.effective_login_submission_interval() == 1800
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await cooldown.admit_login_submission()
    assert deferred.value.reason == "provider_access_restricted"
    assert deferred.value.retry_after_seconds == 1800

    clock.advance(1799)
    with pytest.raises(ProviderCooldownDeferred) as nearly:
        await cooldown.admit_login_submission()
    assert nearly.value.retry_after_seconds == 1
    clock.advance(1)
    await cooldown.admit_login_submission()  # 간격 만료 후 허용
    assert cooldown.login_submission_remaining() == 0

    # 지터는 하한을 늘리기만 한다(설정 최소 간격은 하드 플로어).
    jittered = MemoryProviderCooldown(
        clock=clock,
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0.2,
        jitter_rng=lambda: 1.0,
    )
    await jittered.record_login_submission()
    assert jittered.effective_login_submission_interval() == 2520
    assert jittered.effective_login_submission_interval() >= 1800


async def test_interval_gated_loop_never_bursts_submissions() -> None:
    # 간격 게이트가 붙은 자동 루프: 제출 1건마다 간격이 다시 열리고,
    # 간격 안의 추가 시도는 업스트림 호출 0회로 중단된다(반복 금지).
    clock = _FakeClock()
    sim, cooldown, upstream = _simulation(
        clock,
        first_response=SUCC_RESPONSE,
        subsequent_response=SUCC_RESPONSE,
        login_interval_seconds=1800,
        pace_submissions=True,
    )

    assert await sim.auto_attempt() == "ok"
    assert upstream.calls == [CLOCK_START]
    # t0 → +1799 구간: 세 번의 시도가 모두 게이트에서 중단된다(업스트림 호출 0회).
    clock.advance(1799)
    for _ in range(3):
        with pytest.raises(ProviderCooldownDeferred):
            await sim.auto_attempt()
    assert upstream.calls == [CLOCK_START]

    clock.advance(1)  # t0+1800
    assert await sim.auto_attempt() == "ok"
    assert upstream.calls == [CLOCK_START, CLOCK_START + 1800]
    # 두 번째 제출 이후에도 같은 간격이 다시 적용된다(버스트 없음).
    with pytest.raises(ProviderCooldownDeferred):
        await sim.auto_attempt()
    assert upstream.calls == [CLOCK_START, CLOCK_START + 1800]
    assert cooldown.login_submission_remaining() == 1800


def test_halt_pair_and_fence_close_gates_and_expire_on_rotation() -> None:
    # 정지 쌍·대기 펜스는 정확히 한 행 개정에 묶인다(protection_gate 계약).
    updated_at = FIXED_NOW
    revision = auth_revision_micros(updated_at)

    assert protection_halt_is_active(
        credential_version=7,
        updated_at=updated_at,
        halt_credential_version=7,
        halt_revision_micros=revision,
    )
    assert protection_halt_is_active(
        credential_version=7,
        updated_at=updated_at,
        halt_credential_version=None,
        halt_revision_micros=None,
        pending_credential_version=7,
        pending_revision_micros=revision,
    )

    # 자격 증명 버전 불일치·개정 불일치·정지 부재는 모두 게이트를 열려 둔다.
    assert (
        protection_halt_is_active(
            credential_version=7,
            updated_at=updated_at,
            halt_credential_version=6,
            halt_revision_micros=revision,
        )
        is False
    )
    assert (
        protection_halt_is_active(
            credential_version=7,
            updated_at=updated_at,
            halt_credential_version=7,
            halt_revision_micros=revision - 1_000_000,
        )
        is False
    )
    assert (
        protection_halt_is_active(
            credential_version=7,
            updated_at=updated_at,
            halt_credential_version=None,
            halt_revision_micros=None,
        )
        is False
    )

    # 더 최신 인증 쓰기가 행 개정을 회전시키면 쌍·펜스 모두 스스로 만료한다.
    rotated = updated_at + timedelta(seconds=1)
    assert (
        active_protection_halt_version(
            credential_version=7,
            updated_at=rotated,
            halt_credential_version=7,
            halt_revision_micros=revision,
        )
        is None
    )
    assert (
        protection_halt_is_active(
            credential_version=7,
            updated_at=rotated,
            halt_credential_version=7,
            halt_revision_micros=revision,
            pending_credential_version=7,
            pending_revision_micros=revision,
        )
        is False
    )

    # 개정 정체는 UTC 기준 마이크로초다(neive 입력은 UTC로 해석).
    naive = datetime(2026, 12, 16, 12, 0, 0)
    assert auth_revision_micros(naive) == revision
