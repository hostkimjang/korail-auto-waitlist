"""격리 컨테이너 매일 자동 예매 확인 스크립트의 닫힌 계약 테스트.

`scripts/daily_booking_check.py`는 apps/api 패키지와 별개인 독립 실행형
스크립트라 파일 경로로 로드한다(워크트리 루트 = 이 파일의 parents[3]).
만료(EXPIRY) 단계는 POLICY_AND_SAFETY의 보호 규칙("보안문자·호출 제한·보호
응답이 나오면 확인은 그 단계에서 닫힌 코드로 실패로 끝나고 자동 재시도를
하지 않습니다")을 따르므로, 어댑터 응답을 큐로 고정한 가짜 클라이언트로
재시도·재로그인 한도를 고정한다. 네트워크도 실제 예매도 없는 단위 테스트다.
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "daily_booking_check.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("daily_booking_check_under_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def script() -> ModuleType:
    return load_script()


class FakeAdapter:
    """`/v1/confirm-reservation` 응답을 큐에서 꺼내는 가짜 어댑터.

    큐가 빈 상태에서 추가 호출이 나오면 AssertionError로 실패시켜 자동
    재시도·무제한 폴링이 새어 들어오는 것을 잡는다. prewarm-login은 별도
    카운트로 세고 응답 큐를 소비하지 않는다(스크립트는 그 결과를 무시한다).
    """

    def __init__(self, responses: list) -> None:
        self._responses = list(responses)
        self.confirm_calls = 0
        self.prewarm_calls = 0

    def post(self, path: str, body: dict) -> dict:
        if path == "/v1/prewarm-login":
            self.prewarm_calls += 1
            return {"outcome": "authenticated"}
        if path != "/v1/confirm-reservation":
            raise AssertionError(f"예상 밖 경로 호출: {path}")
        self.confirm_calls += 1
        if not self._responses:
            raise AssertionError("예상 밖 추가 확인 호출 — 자동 재시도가 새어 들어옴")
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def build_config(script: ModuleType, **overrides: object) -> dict:
    """stage_expiry·재로그인 본문이 읽는 키만 담은 최소 설정."""
    config: dict = {
        "url": "http://127.0.0.1:18001",
        "token": "t" * 32,
        "login_id": "18000000",
        "password": "***",
        "login_method": "membership_number",
        "version": "1",
        "origin": "서울",
        "destination": "천안아산",
        "travel_date": datetime.now(script.KST).date(),
        "expiry_budget_seconds": 2700,
        "expiry_poll_seconds": 180,
    }
    config.update(overrides)
    return config


def build_chosen() -> dict:
    departure = datetime.now().astimezone() + timedelta(days=2, hours=1)
    return {
        "train_number": "KTX123",
        "train_type": "KTX",
        "departure": departure,
        "arrival": departure + timedelta(minutes=90),
        "seat_class": "standard",
        "reserve_seat_class": "general",
        "seat_status": "available",
    }


def record_events(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    events: list[dict] = []

    def fake_emit(stage: str, status: str, code: str, **detail: object) -> None:
        events.append({"stage": stage, "status": status, "code": code, **detail})

    monkeypatch.setattr(script, "emit", fake_emit)
    return events


def silence_sleep(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    sleeps: list[float] = []
    monkeypatch.setattr(script.time, "sleep", lambda seconds: sleeps.append(seconds))
    return sleeps


def assert_no_retry_events(events: list[dict]) -> None:
    retries = [event for event in events if event.get("status") == "retry"]
    assert retries == []


def test_stage_expiry_provider_blocked_ends_closed_without_retry(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "provider_blocked", "diagnostic_code": "blocked"}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_PROVIDER_BLOCKED"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 1
    assert client.prewarm_calls == 0
    assert_no_retry_events(events)


def test_stage_expiry_cooldown_503_ends_closed_without_retry(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter(
        [script.AdapterHttpError(503, {"failure_kind": "provider_cooldown", "reason": "login"})]
    )
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_COOLDOWN"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert excinfo.value.detail.get("http_status") == 503
    assert client.confirm_calls == 1
    assert client.prewarm_calls == 0
    assert_no_retry_events(events)


def test_stage_expiry_http_error_ends_closed_without_retry(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([script.AdapterHttpError(500, {"reason": "boom"})])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_TRANSPORT_FAIL"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 1
    assert_no_retry_events(events)


def test_stage_expiry_unreachable_ends_closed_without_retry(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([script.AdapterUnreachable("connection refused")])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_UNAVAILABLE"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 1
    assert_no_retry_events(events)


def test_stage_expiry_unknown_outcome_ends_closed(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "future_screen_value", "diagnostic_code": None}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_UNKNOWN_OUTCOME"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 1
    assert client.prewarm_calls == 0
    assert_no_retry_events(events)


def test_stage_expiry_inconclusive_relogin_capped_at_once(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "inconclusive"}, {"outcome": "inconclusive"}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_INCONCLUSIVE"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 2
    assert client.prewarm_calls == 1
    assert [event["code"] for event in events] == ["EXPIRY_RETRY_AFTER_RELOGIN"]


def test_stage_expiry_auth_required_relogin_capped_at_once(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "auth_required"}, {"outcome": "auth_required"}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    with pytest.raises(script.StageFailure) as excinfo:
        script.stage_expiry(client, build_config(script), build_chosen(), "run1", None, "check")
    assert excinfo.value.code == "EXPIRY_AUTH_REQUIRED"
    assert excinfo.value.exit_code == script.EXIT_EXPIRY
    assert client.confirm_calls == 2
    assert client.prewarm_calls == 1
    assert [event["code"] for event in events] == ["EXPIRY_RETRY_AFTER_RELOGIN"]


def test_stage_expiry_held_then_expired_passes(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "confirmed_payment_required"}, {"outcome": "not_found"}])
    events = record_events(script, monkeypatch)
    sleeps = silence_sleep(script, monkeypatch)
    result = script.stage_expiry(
        client, build_config(script), build_chosen(), "run1", None, "check"
    )
    assert result == script.EXIT_PASS
    assert [event["code"] for event in events] == ["STILL_HELD", "EXPIRED"]
    assert events[-1]["status"] == "ok"
    assert len(sleeps) == 1


def test_stage_expiry_pending_when_budget_exhausted(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "confirmed_payment_required"}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    config = build_config(script, expiry_budget_seconds=1)
    result = script.stage_expiry(client, config, build_chosen(), "run1", None, "check")
    assert result == script.EXIT_PASS
    assert events[-1]["code"] == "EXPIRY_PENDING"
    assert client.confirm_calls == 1


def test_stage_expiry_past_deadline_hold_is_pending(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    past_deadline = datetime.now(script.KST) - timedelta(minutes=10)
    client = FakeAdapter([{"outcome": "confirmed_payment_required"}])
    events = record_events(script, monkeypatch)
    silence_sleep(script, monkeypatch)
    result = script.stage_expiry(
        client, build_config(script), build_chosen(), "run1", past_deadline, "check"
    )
    assert result == script.EXIT_PASS
    assert events[-1]["code"] == "EXPIRY_PENDING_PAST_DEADLINE"
    assert client.confirm_calls == 1


def test_stage_expiry_recheck_not_found_passes_without_relogin(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "not_found"}])
    events = record_events(script, monkeypatch)
    result = script.stage_expiry(
        client, build_config(script), build_chosen(), "run1", None, "recheck"
    )
    assert result == script.EXIT_PASS
    assert [event["code"] for event in events] == ["RECHECK_EXPIRED"]
    assert client.confirm_calls == 1
    assert client.prewarm_calls == 0


def test_stage_expiry_recheck_inconclusive_fails_without_relogin(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeAdapter([{"outcome": "inconclusive"}])
    record_events(script, monkeypatch)
    result = script.stage_expiry(
        client, build_config(script), build_chosen(), "run1", None, "recheck"
    )
    assert result == script.EXIT_EXPIRY
    assert client.confirm_calls == 1
    assert client.prewarm_calls == 0


def test_emit_run_start_records_pinned_browser_image(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = record_events(script, monkeypatch)
    monkeypatch.setenv(
        "RAILWAIT_CHECK_BROWSER_IMAGE", "rail-waitlist-korail-browser-adapter:v1.5.13"
    )
    config = build_config(script)
    script.emit_run_start(config, "check", "abcd1234")
    start = events[-1]
    assert start["code"] == "RUN_START"
    assert start["image"] == "rail-waitlist-korail-browser-adapter:v1.5.13"
    assert start["login"] == "18***"
    assert start["travel_date"] == config["travel_date"].isoformat()


def test_emit_run_start_defaults_to_local_build_tag(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = record_events(script, monkeypatch)
    monkeypatch.delenv("RAILWAIT_CHECK_BROWSER_IMAGE", raising=False)
    script.emit_run_start(build_config(script), "check", "abcd1234")
    assert events[-1]["image"] == "rail-waitlist-korail-browser-adapter:local"
