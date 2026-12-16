"""보호 신호 자동 중단 회귀 — 제품 자동 요청 진입점 기준 (카드 t_29351d94 완료 기준 ②).

리뷰어 라운드 3 지시(코멘트 #1009 2항)에 따라 시험 전용 판단 루프를 제거하고,
제품 코드가 보호를 판정·중단하는 경로를 그대로 호출한다. 외부 경계(브라우저
세션·응답 증거)만 모의로 대체하며 신규 네트워크 접속과 실계정 로그인은 0회다.

검증점(리뷰어 고정):
(a) 첫 보호 응답 이후 같은 호출 내 추가 업스트림 요청 0건 — 봉투(로그인 응답
    보호 판정)와 모달(페이지 문구) 각각에서 제품 진입점이 판정 후 홀드를 게시
    하고 호출을 끝내며 세션 경계 카운터가 동결된다.
(b) 대기 중 자동 틱(prewarm/verify 반복)이 보호 홀드 전 구간에 걸쳐도 업스트림
    호출 수 불변 — 게이트가 홀드 만료 전에 통과시키지 않는다.

설계 규칙:
- 보호 판정은 시험 코드가 하지 않는다. 모달 판정은 제품 응답 안전 가드가 목
  페이지 증거에서 직접 내며(classify_pydoll_page_block → 응답 가드 승격), 봉투
  판정 모양은 제품 로그인 드라이버의 발생 지점(본문 보호 분류 →
  marker_macro_err1/login_response)과 동일한 트리거·스테이지로 고정한다. 그
  트리거가 페이지 분류기의 봉투 증거 출력과 일치함은 별도 회귀로 묶는다.
- 시간·간격은 제품 seam으로만 통제한다: MemoryProviderCooldown(clock=...),
  클라이언트 monotonic=..., 로그인 제출 페이싱(login_driver가 부르는
  admit/record_login_submission 모듈 seam).
- 정상 응답 대조군(홀드 만료 후 복구)과 제출 간격 게이트(버스트 방지)를 함께
  고정한다. 정책 분류·마커 사전·정지 쌍/개정 펜스 프리미티브 pin은 유지한다.

출처: 완료 기준 재정의 ②(목 업스트림 하네스 개념은 t_f016a8ef에서 유래하되
라운드 3부터 제품 진입점 구동으로 대체). 정책 계약 pin은 t_60b1f709 판정
자료(PROTECTED_REJECT → AUTH_REQUIRED+300초+수동 재개+공식 안내 handoff).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from rail_waitlist.domain import WatchStatus
from rail_waitlist.korail_pydoll_auth_actor import BrowserProtectionDetected
from rail_waitlist.korail_pydoll_browser import (
    KorailCredentialInput,
    PydollKorailBrowserClient,
    PydollPageSnapshot,
)
from rail_waitlist.korail_sidecar.browser_protection import protection_trigger_from_text
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import (
    admit_login_submission,
    record_login_submission,
)
from rail_waitlist.korail_sidecar.pydoll.page_safety import (
    assert_pydoll_response_allowed,
    classify_pydoll_page_block,
)
from rail_waitlist.korail_sidecar.pydoll.search_response_protection import (
    SEARCH_RESPONSE_MACRO_PROTECTION,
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

# 제품 사다리 관측값(test_korail_provider_cooldown 회귀와 동일 계열): 단계별
# 홀드 6h→12h→24h, 캡 24h. 인증 증거_rot는 계단을 기본 단으로 되돌린다.
HOLD_STEP_SECONDS = (21_600, 43_200, 86_400)

# 로그인 응답 봉투 보호 판정 모양 — login_driver가 본문 보호 분류에서 올리는
# 예외와 동일(trigger/stage). 트리거 자체는 페이지 분류기 봉투 증거 pin과 묶인다.
ENVELOPE_VERDICT_TRIGGER = "marker_macro_err1"


class _FakeClock:
    """결정론적 시간원 — MemoryProviderCooldown(clock=...)·클라이언트 monotonic= 주입용."""

    def __init__(self, start: float = CLOCK_START) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class _AuthSession:
    """브라우저 세션 경계 모의 — 호출 횟수를 세고 스크립트된 판정을 낸다.

    authentication_count는 자격 증명 제출이 실제로 나간 횟수를 세므로 보호
    응답을 받은 제출도 1회로 계산한다(모달은 페이지 단계에서 차단되어 제출
    자체가 나가지 않는다).
    """

    def __init__(
        self,
        *,
        open_snapshot: PydollPageSnapshot | None = None,
        login_error: BaseException | None = None,
    ) -> None:
        self.open_count = 0
        self.authentication_count = 0
        self.probe_count = 0
        self.closed = 0
        self.open_snapshot = open_snapshot or PydollPageSnapshot("fixture login", ())
        self.login_error = login_error

    async def open(self) -> PydollPageSnapshot:
        self.open_count += 1
        return self.open_snapshot

    async def ensure_authenticated(self, credential: KorailCredentialInput) -> bool:
        assert credential.login_id == "fixture-account"
        # 나간 제출을 먼저 센다 — 보호 응답도 제출 1회로 계산한다(모달은 페이지
        # 단계에서 차단되어 이 메서드에 도달하지 않는다).
        self.authentication_count += 1
        if self.login_error is not None:
            raise self.login_error
        return True

    async def probe_authenticated_session(self) -> bool:
        self.probe_count += 1
        return True


class _PacedLoginSession(_AuthSession):
    """실제 로그인 드라이버와 동일한 두 제품 seam으로 제출 간격을 집행한다.

    login_driver는 자격 증명 제출 직전 admit_login_submission()을 부르고 제출
    시점에 record_login_submission()을 부른다(제출 경계 계약). 모의 세션도 같은
    경계를 타므로 간격 유보는 제품 게이트에서 나온다.
    """

    async def ensure_authenticated(self, credential: KorailCredentialInput) -> bool:
        assert credential.login_id == "fixture-account"
        await admit_login_submission()
        self.authentication_count += 1
        await record_login_submission()
        return True


class _AuthContext:
    def __init__(self, session: _AuthSession) -> None:
        self.session = session

    async def __aenter__(self) -> _AuthSession:
        return self.session

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: object,
    ) -> None:
        self.session.closed += 1


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput(
        login_id="fixture-account",
        password="fixture-password",
        version="credential-v1",
    )


def _build_client(
    session: _AuthSession,
    hold: MemoryProviderCooldown,
    clock: _FakeClock,
) -> PydollKorailBrowserClient:
    return PydollKorailBrowserClient(
        session_factory=lambda *_args: _AuthContext(session),  # type: ignore[arg-type]
        provider_cooldown=hold,
        monotonic=clock,
    )


# ── 제품 프리미티브 pin (기존 회귀 유지) ────────────────────────────────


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


def test_page_safety_guard_pins_envelope_and_modal_evidence_to_verdicts() -> None:
    """봉투·모달 증거가 제품 분류기에서 어떤 판정으로 승격되는지 고정한다.

    진입점 체인 테스트가 쓰는 판정 모양(trigger/stage)의 근거 계층 — 세션
    경계 아래(로그인 드라이버·페이지 안전 가드)의 제품 코드가 내는 출력과
    동일해야 진입점 검증이 성립한다.
    """
    logger = logging.getLogger("test-protection-stop-simulation")
    # 봉투: 공식 조회 JSON이 정확 보호 코드를 나른 증거(search_response_protection).
    envelope = PydollPageSnapshot(
        "조회 결과 없음",
        (),
        network_responses=((200, SEARCH_RESPONSE_MACRO_PROTECTION),),
    )
    envelope_block = classify_pydoll_page_block(envelope)
    assert envelope_block is not None
    assert (envelope_block.kind, envelope_block.trigger) == (
        "protection",
        ENVELOPE_VERDICT_TRIGGER,
    )
    # 모달: 페이지 문구 마저(일반 트리거는 빈 결과 행이면 차단).
    modal_block = classify_pydoll_page_block(PydollPageSnapshot("비정상 접근", ()))
    assert modal_block is not None
    assert modal_block.trigger == "marker_abnormal_access"
    unauthorized_block = classify_pydoll_page_block(PydollPageSnapshot("미허가 도구", ()))
    assert unauthorized_block is not None
    assert unauthorized_block.trigger == "marker_unauthorized_tool"
    # 코드 문자열 마저도 페이지 문구로 차단된다.
    code_block = classify_pydoll_page_block(PydollPageSnapshot("CODE -8003", ()))
    assert code_block is not None
    assert code_block.trigger == "marker_code_8003"
    # HTTP 봉투 대조군: 메인 문서 403만 차단, 서브리스소스 403는 통과.
    doc_403 = classify_pydoll_page_block(
        PydollPageSnapshot("조회 결과 없음", (), network_responses=((403, "document"),))
    )
    assert doc_403 is not None
    assert doc_403.trigger == "http_403_main"
    subresource_403 = PydollPageSnapshot(
        "조회 결과 없음",
        (),
        network_responses=((403, "xhr"),),
    )
    assert classify_pydoll_page_block(subresource_403) is None
    # 속도 제한 대조군: 429는 보호가 아니라 쿨다운 계열이다.
    rate_block = classify_pydoll_page_block(
        PydollPageSnapshot("조회 결과 없음", (), network_responses=((429, "fetch"),))
    )
    assert rate_block is not None
    assert rate_block.kind == "rate_limited"
    # 무관 스냅샷은 통과.
    benign = PydollPageSnapshot("fixture login", ())
    assert classify_pydoll_page_block(benign) is None
    # 가드는 트리거·스테이지를 그대로 싣는 제품 예외로 승격한다.
    with pytest.raises(BrowserProtectionDetected) as envelope_raise:
        assert_pydoll_response_allowed(envelope, "load_page", event_logger=logger)
    assert envelope_raise.value.trigger == ENVELOPE_VERDICT_TRIGGER
    assert envelope_raise.value.stage == "load_page"
    modal_snapshot = PydollPageSnapshot("비정상 접근", ())
    with pytest.raises(BrowserProtectionDetected) as modal_raise:
        assert_pydoll_response_allowed(modal_snapshot, "load_page", event_logger=logger)
    assert modal_raise.value.trigger == "marker_abnormal_access"
    # 대조군은 가드를 통과한다.
    assert_pydoll_response_allowed(benign, "load_page", event_logger=logger)
    assert_pydoll_response_allowed(subresource_403, "load_page", event_logger=logger)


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


# ── 검증점 (a)(b): 제품 자동 요청 진입점 구동 ──────────────────────────


@pytest.mark.asyncio
async def test_login_response_envelope_protection_stops_auto_requests_at_product_entry() -> None:
    """봉투(로그인 응답 보호) — 제품 진입점 1회 호출이 판정 후 멈추는지 확인한다."""
    clock = _FakeClock()
    hold = MemoryProviderCooldown(clock=clock)
    verdict = BrowserProtectionDetected(ENVELOPE_VERDICT_TRIGGER, "login_response")
    session = _AuthSession(login_error=verdict)
    client = _build_client(session, hold, clock)

    # 첫 보호 응답: 진입점은 예외를 전파하며 호출을 끝낸다 — 판정 후 추가 요청 0.
    with pytest.raises(BrowserProtectionDetected) as caught:
        await client.verify_credentials(_credential())
    assert caught.value.trigger == ENVELOPE_VERDICT_TRIGGER
    assert caught.value.stage == "login_response"
    frozen = (session.open_count, session.authentication_count, session.probe_count)
    assert frozen == (1, 1, 0)  # 페이지 1회 + 제출 1회(보호 응답 받음) + 프로브 0회

    # 홀드가 게시되고 사다리 1단(6h)이 열린다 — 한 작업당 한 칸만 상승.
    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await hold.check()
    assert deferred.value.reason == "provider_access_restricted"
    assert deferred.value.retry_after_seconds == HOLD_STEP_SECONDS[0]
    assert hold.remaining() == HOLD_STEP_SECONDS[0]

    # 검증점 (b): 대기 중 자동 틱 반복 — 홀드 만료 전 구간에서 경계 완전 동결.
    for _ in range(3):
        clock.advance(1_000)
        with pytest.raises(ProviderCooldownDeferred) as tick_prewarm:
            await client.prewarm_credentials(_credential())
        assert tick_prewarm.value.reason == "provider_access_restricted"
        with pytest.raises(ProviderCooldownDeferred):
            await client.verify_credentials(_credential())
        assert (session.open_count, session.authentication_count, session.probe_count) == frozen

    # 복구 대조군: 만료 후 정상 응답은 성공하고 새 홀드를 열지 않는다(SUCC 오탐 방지).
    session.login_error = None
    clock.advance(HOLD_STEP_SECONDS[0] + 1)
    assert await client.prewarm_credentials(_credential()) is True
    assert session.authentication_count == 2
    assert hold.remaining() == 0


@pytest.mark.asyncio
async def test_page_modal_protection_stops_auto_requests_at_product_entry() -> None:
    """모달(페이지 문구) — 판정 자체를 제품 가드가 내게 두고 중단 경로를 확인한다."""
    clock = _FakeClock()
    hold = MemoryProviderCooldown(clock=clock)
    # 모달 증거를 목 페이지에 싣기만 한다 — 차단 판정과 트리거 선택은 전부
    # 제품 응답 안전 가드(classify_pydoll_page_block)의 출력이다.
    session = _AuthSession(open_snapshot=PydollPageSnapshot("비정상 접근", ()))
    client = _build_client(session, hold, clock)

    with pytest.raises(BrowserProtectionDetected) as caught:
        await client.verify_credentials(_credential())
    # 트리거는 페이지 분류기의 모달 문구 출력과 동일해야 한다(위 pin과 결합).
    assert caught.value.trigger == "marker_abnormal_access"
    # 스테이지는 페이지 안전 가드가 open 스냅샷을 검사하는 지점이다.
    assert caught.value.stage == "load_page"
    frozen = (session.open_count, session.authentication_count, session.probe_count)
    assert frozen == (1, 0, 0)  # 페이지 1회 후 가드 차단 — 자격 증명 제출은 나가지 않음

    with pytest.raises(ProviderCooldownDeferred) as deferred:
        await hold.check()
    assert (deferred.value.reason, deferred.value.retry_after_seconds) == (
        "provider_access_restricted",
        HOLD_STEP_SECONDS[0],
    )

    # 검증점 (b): 대기 중 자동 틱 — 경계 카운터 완전 동결.
    for _ in range(3):
        clock.advance(1_000)
        with pytest.raises(ProviderCooldownDeferred):
            await client.prewarm_credentials(_credential())
        with pytest.raises(ProviderCooldownDeferred):
            await client.verify_credentials(_credential())
        assert (session.open_count, session.authentication_count, session.probe_count) == frozen

    # 모달 증거가 걷힌 정상 페이지로 바뀌면 동일 진입점에서 복구된다.
    session.open_snapshot = PydollPageSnapshot("fixture login", ())
    clock.advance(HOLD_STEP_SECONDS[0] + 1)
    assert await client.prewarm_credentials(_credential()) is True
    assert session.authentication_count == 1
    assert hold.remaining() == 0


@pytest.mark.asyncio
async def test_protection_ladder_through_product_entry_caps_and_reset_resumes_at_base() -> None:
    """연속 보호가 제품 진입점을 통해 사다리를 타되 캡을 넘지 않고, 인증 증거가
    리셋한 뒤에는 기본 단부터 다시 시작하는지 확인한다."""
    clock = _FakeClock()
    hold = MemoryProviderCooldown(clock=clock)
    verdict = BrowserProtectionDetected(ENVELOPE_VERDICT_TRIGGER, "login_response")
    session = _AuthSession(login_error=verdict)
    client = _build_client(session, hold, clock)

    # 보호 작업마다 사다리가 한 칸씩 오른다: 6h → 12h → 24h.
    submissions = 0
    for expected_hold in HOLD_STEP_SECONDS:
        with pytest.raises(BrowserProtectionDetected):
            await client.verify_credentials(_credential())
        submissions += 1
        assert session.authentication_count == submissions
        assert hold.remaining() == expected_hold
        clock.advance(expected_hold + 1)

    # 캡: 네 번째 보호도 24h를 넘기지 않는다(상승 초과 없음).
    with pytest.raises(BrowserProtectionDetected):
        await client.verify_credentials(_credential())
    submissions += 1
    assert session.authentication_count == submissions
    assert hold.remaining() == HOLD_STEP_SECONDS[-1]

    # 인증 증거 회전: 사다리가 기본 단으로 리셋되고 체인은 정상 동작으로 복구된다.
    session.login_error = None
    clock.advance(HOLD_STEP_SECONDS[-1] + 1)
    assert await client.verify_credentials(_credential()) is True
    submissions += 1
    assert session.authentication_count == submissions
    assert hold.remaining() == 0

    # 리셋 뒤 다음 보호는 캡이 아니라 기본 단(6h)부터 다시 시작한다.
    session.login_error = verdict
    with pytest.raises(BrowserProtectionDetected):
        await client.verify_credentials(_credential())
    submissions += 1
    assert session.authentication_count == submissions
    assert hold.remaining() == HOLD_STEP_SECONDS[0]


@pytest.mark.asyncio
async def test_interval_gated_prewarm_never_bursts_submissions() -> None:
    """제출 간격 게이트 — 제품 프리워밍 경로에서 버스트 없이 간격당 제출 1회."""
    clock = _FakeClock()
    hold = MemoryProviderCooldown(
        clock=clock,
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0.0,
        jitter_rng=lambda: 0.0,
    )
    session = _PacedLoginSession()
    client = _build_client(session, hold, clock)

    # 첫 배경 제출은 허용되고 기록된다.
    assert await client.prewarm_credentials(_credential()) is True
    assert session.authentication_count == 1
    assert hold.login_submission_remaining() == 1800

    # 간격 내 자동 틱: 제출 경계(제품 페이싱 seam)에서 유보 — 제출 횟수 불변.
    # 페이지 준비(open)는 선행할 수 있으나, 계약이 금지하는 것은 재제출이다.
    for advance_seconds, expected_retry in ((600, 1_200), (600, 600), (599, 1)):
        clock.advance(advance_seconds)
        with pytest.raises(ProviderCooldownDeferred) as deferred:
            await client.prewarm_credentials(_credential())
        assert deferred.value.reason == "provider_access_restricted"
        assert deferred.value.retry_after_seconds == expected_retry
        assert session.authentication_count == 1

    # 간격 만료: 다음 제출 1회가 허용되고 다시 기록된다 — 간격당 제출 1회.
    clock.advance(1)
    assert await client.prewarm_credentials(_credential()) is True
    assert session.authentication_count == 2
    assert hold.login_submission_remaining() == 1800
    with pytest.raises(ProviderCooldownDeferred):
        await client.prewarm_credentials(_credential())
    assert session.authentication_count == 2  # 버스트 없음
