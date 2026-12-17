"""로그인 동결 즉시 감지 마커 스캔 스크립트의 닫힌 계약 테스트 (t_787986bb).

`scripts/login_anomaly_scan.py`는 앱 패키지와 별개인 독립 실행형 스크립트라
파일 경로로 로드한다(워크트리 루트 = 이 파일의 parents[3]). 픽스처는
`SafeJsonFormatter`가 쓰는 실제 로그 라인 형식(timestamp/service/level/logger/
message JSON 한 줄)을 모사하고, 마커 문자열은 프로덕션 소스의 리터럴과 동일하게
고정한다 — 발생 지점은 `korail_sidecar/pydoll/login_driver.py`(제출 실패 관찰·
세션 프로브), `korail_sidecar/http.py`(사이드카 프리워밍),
`provider_account_management/runtime.py`(프로바이더 런타임 프리워밍)이다.
네트워크·도커·실계정 로그인 없이 단위 테스트한다. 원문 로그 본문은 판정 결과에
싣지 않는 계약(비민감 토큰만 출력)도 함께 고정한다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "login_anomaly_scan.py"
# 소견 ①②③(t_8886f5d9) 문서핀: 출력 계약 문서를 호스트에서 직접 읽어 고정한다.
# 컨테이너 이미지에는 문서가 마운트되지 않는다 — observability 계약 테스트와 동일한
# skipif 관례로 호스트 전용 계약을 표시한다.
DETECTION_DOC_PATH = Path(__file__).resolve().parents[3] / "docs" / "LOGIN_ANOMALY_DETECTION.md"

requires_detection_doc = pytest.mark.skipif(
    not DETECTION_DOC_PATH.exists(),
    reason="repository docs are not mounted in the API test image (host-only contract)",
)

# 12/15 사건 발생 시각(20:22 KST = 11:22 UTC)을 기준으로 삼는 결정론적 시계.
NOW = datetime(2026, 12, 15, 11, 22, tzinfo=UTC)


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("login_anomaly_scan_under_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # 문자열 애노테이션 + dataclass는 sys.modules[클래스의 모듈]을 조회한다 —
    # exec 전에 등록해야 한다(importlib 표준 레시피).
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def script() -> ModuleType:
    return load_script()


def minutes_ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


def log_line(
    moment: datetime,
    message: str,
    *,
    service: str = "adapter",
    level: str = "INFO",
    zulu: bool = False,
) -> str:
    """SafeJsonFormatter 출력 형식(컴팩트 JSON 한 줄)을 그대로 모사한다."""

    stamp = moment.astimezone(UTC)
    if zulu:
        text = stamp.isoformat().replace("+00:00", "Z")
    else:
        text = stamp.isoformat()
    payload = {
        "timestamp": text,
        "service": service,
        "level": level,
        "logger": "rail_waitlist.korail_sidecar.pydoll.login_driver",
        "message": message,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def submission_failure(moment: datetime, *, layer: str = "protection") -> str:
    return log_line(
        moment,
        "KORAIL login submission failure observation flow=background header=absent "
        f"failure_layer={layer} requests=[]",
    )


def probe_line(moment: datetime, outcome: str) -> str:
    return log_line(moment, f"KORAIL login session probe completed outcome={outcome}")


def prewarm_line(moment: datetime, outcome: str) -> str:
    return log_line(moment, f"KORAIL login prewarm completed outcome={outcome}")


def provider_prewarm_line(moment: datetime, outcome: str, *, service: str = "worker") -> str:
    return log_line(
        moment,
        f"Provider runtime prewarm completed provider=korail outcome={outcome}",
        service=service,
    )


def evaluate_lines(script: ModuleType, lines: list[str], *, now: datetime = NOW):
    parsed = script.parse_log_lines(lines)
    verdict = script.evaluate(parsed.events, now=now, config=script.ScanConfig(), state=None)
    return verdict, parsed.events, parsed.malformed


class FakeCompleted:
    def __init__(self, stdout: str, returncode: int = 0, stderr: str = "") -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestParsing:
    def test_accepts_formatter_shape_and_counts_malformed(self, script: ModuleType) -> None:
        good = probe_line(minutes_ago(1), "authenticated")
        zulu = log_line(minutes_ago(2), "noise", zulu=True)
        lines = [good, zulu, "not json", "", '{"timestamp":"2026-12-15T11:00:00+00:00"}']
        parsed = script.parse_log_lines(lines)
        # t_e0f58607 장식 분리 계약: JSON이 아닌 라인("not json"·빈 줄)은
        # ignored_text로, JSON이지만 레코드로 쓸 수 없는 마지막 줄만 malformed.
        assert parsed.malformed == 1
        assert parsed.ignored_text == 2
        assert len(parsed.events) == 2
        assert parsed.events[0].ts <= parsed.events[1].ts  # 반환은 시각 오름차순

    def test_naive_timestamp_is_treated_as_utc(self, script: ModuleType) -> None:
        naive = json.dumps(
            {
                "timestamp": "2026-12-15T11:20:00",
                "service": "adapter",
                "level": "INFO",
                "logger": "x",
                "message": "KORAIL login session probe completed outcome=authenticated",
            },
            separators=(",", ":"),
        )
        events = script.parse_log_lines([naive]).events
        assert len(events) == 1
        assert events[0].ts.tzinfo is not None
        assert events[0].ts.utcoffset() == timedelta(0)


OBSERVATION_ABORT = (
    "KORAIL login observation window flow=background "
    "result=aborted:BrowserSourceUnavailable ticks=212 probes=0 last_poll_state=failed"
)
COLD_SESSION = "Provider runtime cold session prolonged provider=KORAIL credential_generation=null"
REPLAY_RESTRICTED = (
    "KORAIL 운영사 조회를 중단합니다 event=provider_query_completed "
    "outcome=provider_access_restricted stage=http_replay trigger=marker_code_8003 "
    "cooldown_seconds=60 provider_call_id=sensitive"
)


@pytest.mark.parametrize(
    ("message", "rule", "cleared_by_login"),
    [
        (OBSERVATION_ABORT, "LOGIN_OBSERVATION_ABORTED", True),
        (COLD_SESSION, "COLD_SESSION_PROLONGED", True),
        (REPLAY_RESTRICTED, "HTTP_REPLAY_8003", False),
    ],
)
def test_container_markers_are_independent_and_redacted(
    script: ModuleType, message: str, rule: str, cleared_by_login: bool
) -> None:
    line = log_line(minutes_ago(4), message)
    events = script.parse_log_lines([line]).events
    config = script.ScanConfig()
    first = script.evaluate(events, now=NOW, config=config, state=None)
    assert first.fired
    assert first.rule(rule).status == "FIRE"
    assert first.rule(script.RULE_PREWARM).count == 0
    assert "sensitive" not in json.dumps(first.to_dict())
    assert "sensitive" not in json.dumps(first.new_state)
    repeat = script.evaluate(events, now=NOW, config=config, state=first.new_state)
    assert repeat.rule(rule).status == script.STATUS_SUPPRESSED
    recovered = script.parse_log_lines([line, probe_line(minutes_ago(1), "authenticated")])
    after = script.evaluate(recovered.events, now=NOW, config=config, state=None)
    assert after.fired is not cleared_by_login
    other = provider_prewarm_line(minutes_ago(1), "authenticated").replace("korail", "srt")
    mixed = script.parse_log_lines([line, other])
    assert script.evaluate(mixed.events, now=NOW, config=config, state=None).fired


def test_container_markers_reject_near_matches_and_stale_events(script: ModuleType) -> None:
    near = [
        REPLAY_RESTRICTED.replace("8003", "80030"),
        REPLAY_RESTRICTED.replace("http_replay", "login_response"),
        REPLAY_RESTRICTED.replace("provider_access_restricted", "success"),
        REPLAY_RESTRICTED.replace("KORAIL", "SRT"),
        COLD_SESSION.replace("null", "4"),
        OBSERVATION_ABORT.replace("Unavailable", "UnavailableOther"),
    ]
    parsed = script.parse_log_lines(
        [log_line(minutes_ago(1), msg) for msg in near]
        + [log_line(minutes_ago(16), REPLAY_RESTRICTED)]
    )
    verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
    assert not verdict.fired


def test_daily_query_summary_uses_kst_and_never_emits_raw_tokens(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    midnight = datetime(2026, 12, 14, 15, tzinfo=UTC)
    second = timedelta(seconds=1)
    success = "KORAIL 운영사 조회를 마쳤습니다 event=provider_query_completed outcome=success"
    records = [
        log_line(midnight - second, REPLAY_RESTRICTED),
        log_line(midnight, success),
        log_line(midnight + second, REPLAY_RESTRICTED),
        log_line(midnight + 2 * second, REPLAY_RESTRICTED.replace("8003", "sensitive")),
        log_line(midnight + 3 * second, REPLAY_RESTRICTED.replace("8003", "8002")),
        log_line(midnight + 4 * second, REPLAY_RESTRICTED.replace("http_replay", "other")),
        log_line(midnight + 5 * second, success.replace("KORAIL", "SRT")),
        log_line(midnight + 6 * second, success.replace("completed", "started")),
        log_line(
            midnight + 7 * second,
            REPLAY_RESTRICTED.replace("provider_access_restricted", "rate_limited"),
        ),
        log_line(midnight + timedelta(days=1), success),
    ]
    path = tmp_path / "current.log"
    path.write_text("\n".join(records), encoding="utf-8")
    args = ["--log-file", str(path), "--query-day", "2026-12-15"]
    assert script.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "day_kst": "2026-12-15",
        "completed": 6,
        "success": 1,
        "rate_limited": 1,
        "restricted": 4,
        "http_replay_8003": 1,
        "restriction_triggers": {"marker_code_8002": 1, "marker_code_8003": 2, "other": 1},
        "first_utc": midnight.isoformat(),
        "last_utc": (midnight + 7 * second).isoformat(),
        "malformed": 0,
        "ignored_text": 0,
    }
    assert script.main([*args, "--state-file", str(tmp_path / "state")]) == script.EXIT_CONFIG
    assert not (tmp_path / "state").exists()
    assert script.main([*args[:-1], "2026-02-29"]) == script.EXIT_CONFIG
    assert script.main([*args[:-1], "2026-12-18"]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["completed"] == 0 and empty["first_utc"] is None


class TestSubmissionFailureRule:
    def test_quiet_window_is_ok(self, script: ModuleType) -> None:
        lines = [
            probe_line(minutes_ago(1), "authenticated"),
            prewarm_line(minutes_ago(2), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired
        assert tuple(rule.rule for rule in verdict.rules) == script.RULE_ORDER
        assert [rule.status for rule in verdict.rules] == [script.STATUS_OK] * 7

    def test_single_failure_is_below_threshold(self, script: ModuleType) -> None:
        lines = [submission_failure(minutes_ago(5))]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_repeated_failures_fire(self, script: ModuleType) -> None:
        lines = [
            submission_failure(minutes_ago(6)),
            submission_failure(minutes_ago(3), layer="page_load_failed"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert verdict.fired
        rule = verdict.rule(script.RULE_SUBMISSION)
        assert rule.count == 2
        assert rule.first == minutes_ago(6)
        assert rule.last == minutes_ago(3)
        assert "protection" in rule.detail and "page_load_failed" in rule.detail

    def test_failures_outside_window_are_ignored(self, script: ModuleType) -> None:
        lines = [
            submission_failure(minutes_ago(40)),
            submission_failure(minutes_ago(30)),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_recovery_after_failures_silences(self, script: ModuleType) -> None:
        lines = [
            submission_failure(minutes_ago(8)),
            submission_failure(minutes_ago(6)),
            probe_line(minutes_ago(2), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_new_episode_after_recovery_refires(self, script: ModuleType) -> None:
        lines = [
            submission_failure(minutes_ago(14)),
            submission_failure(minutes_ago(12)),
            probe_line(minutes_ago(9), "authenticated"),
            submission_failure(minutes_ago(4)),
            submission_failure(minutes_ago(1)),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SUBMISSION)
        assert rule.status == script.STATUS_FIRE
        assert rule.first == minutes_ago(4)  # 복구 이후 에피소드만 센다


class TestPrewarmRule:
    def test_auth_required_prewarm_fires(self, script: ModuleType) -> None:
        lines = [prewarm_line(minutes_ago(3), "auth_required")]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_PREWARM)
        assert rule.status == script.STATUS_FIRE
        assert "auth_required" in rule.detail

    def test_request_id_suffix_on_marker_lines_keeps_parsing(self, script: ModuleType) -> None:
        # Review round 1 (item 4): adapter handler log lines now end with a
        # trailing request_id for sidecar correlation. The marker prefix must
        # stay byte-identical so the scanner counts suffixed lines exactly
        # like plain ones (append-only format change).
        moment = minutes_ago(3)
        sent_id = "42b41ae2322242b18e98ec989d09a994"
        suffixed = log_line(
            moment, f"KORAIL login prewarm completed outcome=auth_required request_id={sent_id}"
        )
        verdict, events, malformed = evaluate_lines(script, [suffixed])
        assert malformed == 0
        assert len(events) == 1
        rule = verdict.rule(script.RULE_PREWARM)
        assert rule.status == script.STATUS_FIRE
        assert "auth_required" in rule.detail

    def test_provider_runtime_prewarm_failed_marker_fires(self, script: ModuleType) -> None:
        line = log_line(
            minutes_ago(2),
            "Provider runtime prewarm failed provider=korail",
            service="worker",
            level="WARNING",
        )
        verdict, _, _ = evaluate_lines(script, [line])
        assert verdict.rule(script.RULE_PREWARM).status == script.STATUS_FIRE

    def test_prewarm_backend_error_marker_fires(self, script: ModuleType) -> None:
        line = log_line(
            minutes_ago(2),
            "KORAIL login prewarm failed with a redacted backend error",
            level="ERROR",
        )
        verdict, _, _ = evaluate_lines(script, [line])
        assert verdict.rule(script.RULE_PREWARM).status == script.STATUS_FIRE

    def test_prewarm_authenticated_is_silent(self, script: ModuleType) -> None:
        lines = [
            prewarm_line(minutes_ago(3), "authenticated"),
            provider_prewarm_line(minutes_ago(1), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_prewarm_bad_before_recovery_is_silent(self, script: ModuleType) -> None:
        lines = [
            prewarm_line(minutes_ago(10), "auth_required"),
            prewarm_line(minutes_ago(1), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired


class TestSessionLostRule:
    def test_persistent_logged_out_fires(self, script: ModuleType) -> None:
        lines = [probe_line(minutes_ago(20), "logged_out")]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_FIRE
        assert rule.first == minutes_ago(20)

    def test_recent_logged_out_waits_for_persistence(self, script: ModuleType) -> None:
        lines = [probe_line(minutes_ago(3), "logged_out")]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_logged_out_recovered_by_probe_is_silent(self, script: ModuleType) -> None:
        lines = [
            probe_line(minutes_ago(20), "logged_out"),
            probe_line(minutes_ago(5), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_logged_out_recovered_by_provider_prewarm_is_silent(self, script: ModuleType) -> None:
        lines = [
            probe_line(minutes_ago(20), "logged_out"),
            provider_prewarm_line(minutes_ago(4), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired

    def test_repeated_logged_out_keeps_first_bad_for_dedup(self, script: ModuleType) -> None:
        lines = [
            probe_line(minutes_ago(20), "logged_out"),
            probe_line(minutes_ago(15), "logged_out"),
            probe_line(minutes_ago(10), "logged_out"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_FIRE
        assert rule.first == minutes_ago(20)  # 에피소드 시작 = 최초 관측

    def test_probe_response_variant_is_not_double_counted(self, script: ModuleType) -> None:
        # errCode 응답 경고 라인과 완료 판정 라인이 같은 프로브를 두 번 세면 안 된다.
        lines = [
            log_line(
                minutes_ago(20),
                "KORAIL login session probe response outcome=logged_out login_err_codes=[]",
                level="WARNING",
            ),
            probe_line(minutes_ago(20), "logged_out"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_FIRE
        assert rule.count == 1

    def test_session_lost_detail_keeps_persist_and_oldest_tokens_intact(
        self, script: ModuleType
    ) -> None:
        # 라운드1 리뷰 회귀: 조건부가 문자열 시퀀스가 아니면 집합 리터럴의 `*`가
        # oldest_min 토큰을 문자 단위로 분해해 FIRE detail이 깨진다. 형식 고정을
        # 위한 회귀 핀이다(기존 테스트는 SUBMISSION/PREWARM detail만 단정했다).
        lines = [probe_line(minutes_ago(20), "logged_out")]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_FIRE
        assert rule.detail == "persist_min=10,oldest_min=20"

    def test_session_lost_detail_without_open_episode_is_plain(self, script: ModuleType) -> None:
        # 관찰 중(지속 임계 미도래)이면 detail은 지속 임계 토큰만 싣는다.
        lines = [probe_line(minutes_ago(3), "logged_out")]
        verdict, _, _ = evaluate_lines(script, lines)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_OK
        assert rule.detail == "persist_min=10"


class TestDedupState:
    def test_same_episode_within_cooldown_is_suppressed(self, script: ModuleType) -> None:
        first_lines = [probe_line(minutes_ago(20), "logged_out")]
        events = script.parse_log_lines(first_lines).events
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        # 30분 뒤에도 새 창 안에서 관측이 계속 logged_out이면 같은 에피소드로 억제된다.
        later_lines = first_lines + [probe_line(NOW + timedelta(minutes=10), "logged_out")]
        later_events = script.parse_log_lines(later_lines).events
        later = script.evaluate(
            later_events,
            now=NOW + timedelta(minutes=30),
            config=config,
            state=first.new_state,
        )
        rule = later.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_SUPPRESSED
        assert not later.fired

    def test_new_episode_after_observed_recovery_fires(self, script: ModuleType) -> None:
        lost = [probe_line(minutes_ago(20), "logged_out")]
        events = script.parse_log_lines(lost).events
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        healed_then_lost = lost + [
            probe_line(minutes_ago(12), "authenticated"),
            probe_line(minutes_ago(8), "logged_out"),
        ]
        events2 = script.parse_log_lines(healed_then_lost).events
        second = script.evaluate(
            events2,
            now=NOW + timedelta(minutes=12),
            config=config,
            state=first.new_state,
        )
        rule = second.rule(script.RULE_SESSION_LOST)
        # 관측 범위 안에서 복구가 확인됐으므로 새 에피소드로 보고 즉시 발동한다.
        assert rule.status == script.STATUS_FIRE
        assert rule.first == minutes_ago(8)

    def test_cooldown_expiry_reminds_again(self, script: ModuleType) -> None:
        lines = [probe_line(minutes_ago(20), "logged_out")]
        events = script.parse_log_lines(lines).events
        config = script.ScanConfig(alert_cooldown_minutes=60)
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        # 쿨다운(60분)이 지나고 관측이 계속되면 재알림 1회(에피소드 시작은 유지).
        later_events = script.parse_log_lines(
            lines + [probe_line(NOW + timedelta(minutes=40), "logged_out")]
        ).events
        after = script.evaluate(
            later_events,
            now=NOW + timedelta(minutes=61),
            config=config,
            state=first.new_state,
        )
        assert after.rule(script.RULE_SESSION_LOST).status == script.STATUS_FIRE

    def test_resolved_rule_keeps_closed_record(self, script: ModuleType) -> None:
        """t_e0f58607: 복구 확인 시 에피소드는 사라지지 않고 RECOVERED 닫힘 기록으로 남는다.

        판정 의미는 불변이다 — 닫힌 기록은 중복 방지의 열린 에피소드에서 제외되므로
        다음 나쁜 관측은 새 에피소드로 즉시 발동한다(별도 테스트가 고정).
        """
        lines = [probe_line(minutes_ago(20), "logged_out")]
        events = script.parse_log_lines(lines).events
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        recovered_lines = lines + [probe_line(minutes_ago(19), "authenticated")]
        recovered_events = script.parse_log_lines(recovered_lines).events
        recovered = script.evaluate(
            recovered_events,
            now=NOW,
            config=config,
            state=first.new_state,
        )
        assert not recovered.fired
        entry = recovered.new_state[script.RULE_SESSION_LOST]
        assert entry["last_status"] == script.LAST_STATUS_RECOVERED
        assert entry["resolved_at"]
        assert entry["episode_first"] == first.new_state[script.RULE_SESSION_LOST]["episode_first"]


class TestOutputContract:
    def test_rendered_output_has_no_raw_message_body(self, script: ModuleType) -> None:
        sensitive_tail = (
            ' requests=[{"request_role":"login_submission",'
            '"url":"https://internal.private.example/path?q=***"}]'
        )
        lines = [
            log_line(
                minutes_ago(5),
                "KORAIL login submission failure observation flow=background header=absent "
                f"failure_layer=protection{sensitive_tail}",
            ),
            log_line(
                minutes_ago(2),
                "KORAIL login submission failure observation flow=background header=absent "
                f"failure_layer=protection{sensitive_tail}",
            ),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        rendered = "\n".join(script.render_lines(verdict)) + json.dumps(
            verdict.to_dict(), ensure_ascii=False
        )
        assert verdict.fired
        assert "internal.private.example" not in rendered
        assert "request_role" not in rendered
        assert "protection" in rendered  # 비민감 분류 토큰만 남는다

    def test_state_roundtrip_via_files(self, script: ModuleType, tmp_path: Path) -> None:
        lines = [probe_line(minutes_ago(20), "logged_out")]
        events = script.parse_log_lines(lines).events
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        state_path = tmp_path / "state.json"
        script.save_state(state_path, first.new_state)
        loaded = script.load_state(state_path)
        assert loaded == first.new_state
        again = script.evaluate(events, now=NOW, config=config, state=loaded)
        assert again.rule(script.RULE_SESSION_LOST).status == script.STATUS_SUPPRESSED

    def test_missing_state_file_is_empty_state(self, script: ModuleType, tmp_path: Path) -> None:
        assert script.load_state(tmp_path / "absent.json") == {}


class TestMainContract:
    def _write(self, tmp_path: Path, name: str, lines: list[str]) -> Path:
        path = tmp_path / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_main_quiet_returns_zero(self, script: ModuleType, tmp_path: Path, capsys) -> None:
        log = self._write(tmp_path, "quiet.log", [probe_line(minutes_ago(1), "authenticated")])
        code = script.main(
            [
                "--log-file",
                str(log),
                "--now",
                NOW.isoformat(),
                "--state-file",
                str(tmp_path / "state.json"),
            ]
        )
        assert code == script.EXIT_OK
        assert "VERDICT=OK" in capsys.readouterr().out

    def test_main_fire_then_suppressed(self, script: ModuleType, tmp_path: Path, capsys) -> None:
        first_log = self._write(tmp_path, "lost.log", [probe_line(minutes_ago(20), "logged_out")])
        code = script.main(
            [
                "--log-file",
                str(first_log),
                "--now",
                NOW.isoformat(),
                "--state-file",
                str(tmp_path / "state.json"),
            ]
        )
        out = capsys.readouterr().out
        assert code == script.EXIT_ANOMALY
        assert "VERDICT=ANOMALY" in out
        assert script.RULE_SESSION_LOST in out
        # 10분 뒤 재실행: 같은 미복구 에피소드의 계속 관측 → 억제(exit 0).
        ongoing_log = self._write(
            tmp_path,
            "ongoing.log",
            [
                probe_line(
                    NOW - timedelta(minutes=14), "logged_out"
                ),  # 평가 시각 기준 계속 관측(창 안)
                probe_line(NOW - timedelta(minutes=2), "logged_out"),
            ],
        )
        code2 = script.main(
            [
                "--log-file",
                str(ongoing_log),
                "--now",
                (NOW + timedelta(minutes=10)).isoformat(),
                "--state-file",
                str(tmp_path / "state.json"),
            ]
        )
        out2 = capsys.readouterr().out
        assert code2 == script.EXIT_OK
        assert script.STATUS_SUPPRESSED in out2

    def test_main_missing_source_returns_forty(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        code = script.main(["--log-file", str(tmp_path / "absent.log"), "--now", NOW.isoformat()])
        assert code == script.EXIT_SOURCE
        assert "ERROR" in capsys.readouterr().err

    def test_main_bad_config_returns_thirty(self, script: ModuleType, capsys) -> None:
        code = script.main(["--window-minutes", "0"])
        assert code == script.EXIT_CONFIG
        assert "ERROR" in capsys.readouterr().err

    def test_docker_mode_merges_container_streams(self, script: ModuleType, tmp_path: Path) -> None:
        stdout_lines = [submission_failure(minutes_ago(5))]
        stderr_lines = [submission_failure(minutes_ago(2))]
        seen_argv: list[list[str]] = []

        def runner(argv: list[str]) -> FakeCompleted:
            seen_argv.append(argv)
            return FakeCompleted(
                stdout="\n".join(stdout_lines) + "\n",
                stderr="\n".join(stderr_lines) + "\n",
            )

        code = script.main(
            [
                "--docker-container",
                "railwait-example-korail-browser-adapter-1",
                "--now",
                NOW.isoformat(),
                "--state-file",
                str(tmp_path / "state.json"),
            ],
            command_runner=runner,
        )
        assert code == script.EXIT_ANOMALY
        assert seen_argv and seen_argv[0][:2] == ["docker", "logs"]
        assert any("--since" in item for item in seen_argv[0])

    def test_docker_failure_returns_forty(self, script: ModuleType, capsys) -> None:
        def runner(argv: list[str]) -> FakeCompleted:
            return FakeCompleted(stdout="", stderr="Error: no such container", returncode=1)

        code = script.main(["--docker-container", "ghost"], command_runner=runner)
        assert code == script.EXIT_SOURCE

    def test_json_mode_emits_machine_readable(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write(tmp_path, "lost.log", [probe_line(minutes_ago(20), "logged_out")])
        code = script.main(["--log-file", str(log), "--now", NOW.isoformat(), "--json"])
        out = capsys.readouterr().out
        assert code == script.EXIT_ANOMALY
        document = json.loads(out)
        assert document["verdict"] == "ANOMALY"
        fired = [rule for rule in document["rules"] if rule["status"] == "FIRE"]
        assert fired and fired[0]["rule"] == script.RULE_SESSION_LOST


# ---------------------------------------------------------------------------
# t_e0f58607: 무음 게이팅 가시화·게이트 홀드 신호·집계 장식 분리 계약
# ---------------------------------------------------------------------------


def at(minutes: float) -> datetime:
    """NOW 기준 분 오프셋 시각(음수=과거)."""
    return NOW + timedelta(minutes=minutes)


def gate_line(
    moment: datetime,
    marker: str,
    *,
    service: str = "worker",
    level: str = "INFO",
    gate: str = "provider_cooldown",
    reason: str = "protection_limit",
) -> str:
    """`Provider runtime login gate *` 마커의 와이어 형식 3종을 모사한다.

    발생 지점은 `provider_account_management/runtime.py`의 기각(상태 전환 1회),
    홀드 하트비트(지속 시 시간당 ≤1회), 아이들 시도의 defer 경로다.
    """
    if marker.endswith("deferred"):
        message = (
            f"{marker} provider=korail gate={gate} reason={reason} "
            "retry_after_seconds=3600 provider_call_id=0f9c1c5e-0000-4000-8000-000000000001"
        )
    else:
        message = f"{marker} provider=korail gate={gate} reason={reason} remaining_seconds=3600"
    return log_line(moment, message, service=service, level=level)


def evaluate_parsed(
    script: ModuleType,
    parsed,
    *,
    now: datetime = NOW,
    state: dict | None = None,
    config: object = None,
):
    return script.evaluate(
        parsed.events, now=now, config=config or script.ScanConfig(), state=state
    )


class TestIgnoredTextSplit:
    """할 일 3: 워커 플레인 텍스트는 malformed가 아니라 ignored_text로 분리 집계."""

    def test_worker_plaintext_lines_are_not_malformed(self, script: ModuleType) -> None:
        good = probe_line(minutes_ago(1), "authenticated")
        lines = [good, "celery@worker ready", "", "Traceback (most recent call last):"]
        parsed = script.parse_log_lines(lines)
        assert parsed.malformed == 0
        assert parsed.ignored_text == 3
        assert len(parsed.events) == 1

    def test_broken_json_record_still_malformed(self, script: ModuleType) -> None:
        lines = ['{"timestamp":"2026-12-15T11:00:00+00:00"}', '{"no_message": true}']
        parsed = script.parse_log_lines(lines)
        assert parsed.malformed == 2
        assert parsed.ignored_text == 0

    def test_truncated_json_counts_as_ignored_text(self, script: ModuleType) -> None:
        # 잘린 JSON은 평문과 구분 불가 — 장식 분리로 간주하고 문서에 한계로 남긴다.
        parsed = script.parse_log_lines(['{"timestamp": "2026-12-15T11:0'])
        assert parsed.malformed == 0
        assert parsed.ignored_text == 1


class TestQuietVisibility:
    """할 일 1: 미발화 스캔이 에피소드 기록을 소멸시키지 않는다(12-16 사건 회귀)."""

    def _fire_once(self, script: ModuleType) -> dict:
        parsed = script.parse_log_lines([probe_line(minutes_ago(20), "logged_out")])
        verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        assert verdict.fired
        assert script.RULE_SESSION_LOST in verdict.new_state
        return verdict.new_state

    def test_episode_record_survives_quiet_run(self, script: ModuleType) -> None:
        state = self._fire_once(script)
        # 공백 런: 창 안에 관측이 없다(게이트 홀드가 keepalive를 차단하던 패턴).
        gap = script.parse_log_lines([])
        later_now = at(30)
        mid = script.evaluate(gap.events, now=later_now, config=script.ScanConfig(), state=state)
        entry = mid.new_state[script.RULE_SESSION_LOST]
        assert entry["last_status"] == script.STATUS_OK
        assert entry["observed_count"] == "0"
        assert entry["episode_first"] == state[script.RULE_SESSION_LOST]["episode_first"]

    def test_observation_gap_keeps_episode_continuation(self, script: ModuleType) -> None:
        """12-16 재관측 혼선의 직접 회귀: 공백 후 재관측은 새 에피소드가 아닌 억제다."""
        state = self._fire_once(script)
        later_now = at(30)
        gap = script.parse_log_lines([])
        mid = script.evaluate(gap.events, now=later_now, config=script.ScanConfig(), state=state)
        assert script.RULE_SESSION_LOST in mid.new_state
        # 재관측(평가 시각 기준 지속 임계 안에 든 logged_out) → 같은 에피소드 억제.
        re_parsed = script.parse_log_lines([probe_line(at(10), "logged_out")])
        again = script.evaluate(
            re_parsed.events, now=later_now, config=script.ScanConfig(), state=mid.new_state
        )
        rule = again.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_SUPPRESSED
        assert not again.fired
        assert (
            again.new_state[script.RULE_SESSION_LOST]["episode_first"]
            == state[script.RULE_SESSION_LOST]["episode_first"]
        )
        assert again.new_state[script.RULE_SESSION_LOST]["suppressed_streak"] == "1"

    def test_recovery_leaves_closed_record(self, script: ModuleType) -> None:
        state = self._fire_once(script)
        recovered = script.parse_log_lines([probe_line(minutes_ago(2), "authenticated")])
        after = script.evaluate(
            recovered.events, now=at(2), config=script.ScanConfig(), state=state
        )
        assert not after.fired
        entry = after.new_state[script.RULE_SESSION_LOST]
        assert entry["last_status"] == script.LAST_STATUS_RECOVERED
        assert entry["resolved_at"]
        assert entry["episode_first"] == state[script.RULE_SESSION_LOST]["episode_first"]

    def test_new_bad_observation_after_recovery_fires_immediately(self, script: ModuleType) -> None:
        """닫힌(RECOVERED) 기록은 중복 방지의 열린 에피소드로 취급하지 않는다."""
        state = self._fire_once(script)
        recovered = script.parse_log_lines([probe_line(minutes_ago(2), "authenticated")])
        after = script.evaluate(
            recovered.events, now=at(2), config=script.ScanConfig(), state=state
        )
        session_entry = after.new_state[script.RULE_SESSION_LOST]
        assert session_entry["last_status"] == script.LAST_STATUS_RECOVERED
        # 복구 확인 이후 새 관측(지속 임계 도달) → 쿨다운 억제 없이 즉시 발동.
        fresh = script.parse_log_lines([probe_line(at(8), "logged_out")])
        verdict = script.evaluate(
            fresh.events, now=at(18), config=script.ScanConfig(), state=after.new_state
        )
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.status == script.STATUS_FIRE
        assert rule.first == at(8)


class TestGateHoldSignal:
    """신설 신호 GATE_HOLD_UNOBSERVED: 장시간 홀드 + 복구 마커 부재 경고."""

    def test_long_hold_without_recovery_fires_warning(self, script: ModuleType) -> None:
        cfg = script.ScanConfig()  # 기본 임계 120분
        # 런1 T0: 최초 홀드 근거 — 임계 미만이라 추적 시작(tracking)만.
        v1 = evaluate_parsed(
            script, script.parse_log_lines([gate_line(at(-5), script.MARKER_LOGIN_GATE_REJECTED)])
        )
        gate_rule = v1.rule(script.RULE_GATE_HOLD)
        assert gate_rule.status == script.STATUS_OK
        assert script.RULE_GATE_HOLD in v1.new_state
        assert v1.new_state[script.RULE_GATE_HOLD]["last_status"] == script.STATUS_OK
        assert v1.new_state[script.RULE_GATE_HOLD]["hold_count"] == "1"
        # 런2 T0+60: 시간당 하트비트가 이어지지만 아직 임계 미만.
        v2 = evaluate_parsed(
            script,
            script.parse_log_lines([gate_line(at(55), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT)]),
            now=at(60),
            state=v1.new_state,
            config=cfg,
        )
        assert v2.rule(script.RULE_GATE_HOLD).status == script.STATUS_OK
        assert v2.new_state[script.RULE_GATE_HOLD]["hold_count"] == "2"
        # 런3 T0+130: 임계(120분) 초과 + 복구 마커 없음 → 경고 발동.
        v3 = evaluate_parsed(
            script,
            script.parse_log_lines([gate_line(at(125), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT)]),
            now=at(130),
            state=v2.new_state,
            config=cfg,
        )
        fired_rule = v3.rule(script.RULE_GATE_HOLD)
        assert fired_rule.status == script.STATUS_FIRE
        assert v3.fired
        assert f"elapsed_min={130 + 5}" in fired_rule.detail
        assert "provider_cooldown" in fired_rule.detail
        # 런4 T0+140: 같은 에피소드 지속 → 쿨다운 억제.
        v4 = evaluate_parsed(
            script,
            script.parse_log_lines([gate_line(at(135), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT)]),
            now=at(140),
            state=v3.new_state,
            config=cfg,
        )
        assert v4.rule(script.RULE_GATE_HOLD).status == script.STATUS_SUPPRESSED
        assert not v4.fired

    def test_recovery_marker_closes_hold_episode(self, script: ModuleType) -> None:
        cfg = script.ScanConfig()
        v1 = evaluate_parsed(
            script, script.parse_log_lines([gate_line(at(-5), script.MARKER_LOGIN_GATE_REJECTED)])
        )
        # 임계를 넘을 시각에 복구(authenticated)가 관측되면 경고 대신 닫힌 기록만 남는다.
        v2 = evaluate_parsed(
            script,
            script.parse_log_lines(
                [
                    probe_line(at(125), "authenticated"),
                    gate_line(at(120), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT),
                ]
            ),
            now=at(130),
            state=v1.new_state,
            config=cfg,
        )
        assert not v2.fired
        entry = v2.new_state[script.RULE_GATE_HOLD]
        assert entry["last_status"] == script.LAST_STATUS_RECOVERED
        assert entry["resolved_at"]

    def test_stale_evidence_closes_episode_without_warning(self, script: ModuleType) -> None:
        """근거가 침묵 상태로 임계 스테일 창(90분)을 넘으면 무한 누적으로 경보를 내지 않는다."""
        cfg = script.ScanConfig()
        v1 = evaluate_parsed(
            script, script.parse_log_lines([gate_line(at(-5), script.MARKER_LOGIN_GATE_REJECTED)])
        )
        assert script.GATE_HOLD_STALE_MINUTES == 90
        # 근거 없이 200분 경과(임계 120분 초과) — 스테일 종결이라 발동하지 않는다.
        v2 = evaluate_parsed(
            script, script.parse_log_lines([]), now=at(195), state=v1.new_state, config=cfg
        )
        assert not v2.fired
        entry = v2.new_state[script.RULE_GATE_HOLD]
        assert entry["last_status"] == script.LAST_STATUS_STALE

    def test_stale_evidence_with_same_run_recovery_closes_recovered(
        self, script: ModuleType
    ) -> None:
        """소견 ③ 코너(t_8886f5d9): 근거 침묵과 복구 관측이 같은 런에 겹치면
        닫힘 레이블은 STALE_CLOSED가 아니라 RECOVERED여야 한다 — STALE_CLOSED는
        복구 확인 없는 침묵 종료 전용이다(문서 규칙 4 계약)."""
        cfg = script.ScanConfig()
        v1 = evaluate_parsed(
            script, script.parse_log_lines([gate_line(at(-5), script.MARKER_LOGIN_GATE_REJECTED)])
        )
        # 근거는 침묵(스테일 창 90분 초과)하지만 같은 런의 로그에 복구가 남아 있다
        # (크론 공백 후와 넓은 수집창으로 관측 가능한 희소 코너).
        v2 = evaluate_parsed(
            script,
            script.parse_log_lines([probe_line(at(50), "authenticated")]),
            now=at(195),
            state=v1.new_state,
            config=cfg,
        )
        assert not v2.fired
        gate_rule = v2.rule(script.RULE_GATE_HOLD)
        assert gate_rule.reason == "recovered"
        entry = v2.new_state[script.RULE_GATE_HOLD]
        assert entry["last_status"] == script.LAST_STATUS_RECOVERED
        assert entry["resolved_at"]

    def test_disabled_by_zero_threshold_never_tracks_or_fires(self, script: ModuleType) -> None:
        cfg = script.ScanConfig(gate_hold_alert_minutes=0)
        verdict = evaluate_parsed(
            script,
            script.parse_log_lines([gate_line(at(-200), script.MARKER_LOGIN_GATE_REJECTED)]),
            now=at(0),
            state=None,
            config=cfg,
        )
        assert not verdict.fired
        assert verdict.rule(script.RULE_GATE_HOLD).status == script.STATUS_OK
        assert script.RULE_GATE_HOLD not in verdict.new_state

    def test_gate_markers_do_not_touch_existing_rules(self, script: ModuleType) -> None:
        """게이트 마커는 기존 3룰의 나쁜 관측 집합에 합치지 않는다(판정 의미 불변)."""
        parsed = script.parse_log_lines(
            [
                gate_line(minutes_ago(5), script.MARKER_LOGIN_GATE_REJECTED),
                gate_line(minutes_ago(2), script.MARKER_LOGIN_GATE_DEFERRED),
            ]
        )
        verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        assert verdict.rule(script.RULE_SUBMISSION).count == 0
        assert verdict.rule(script.RULE_PREWARM).count == 0
        assert verdict.rule(script.RULE_SESSION_LOST).count == 0
        assert not verdict.fired
        assert [rule.status for rule in verdict.rules][:3] == [
            script.STATUS_OK,
            script.STATUS_OK,
            script.STATUS_OK,
        ]


class TestSilentSummaryLines:
    """할 일 2: 무음 런에도 요약줄(관측 건수·억제 사유·다음 발화 가능 창)이 남는다."""

    def test_quiet_run_renders_summary_with_reasons(self, script: ModuleType) -> None:
        parsed = script.parse_log_lines([probe_line(minutes_ago(1), "authenticated")])
        verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        rendered = "\n".join(script.render_lines(verdict))
        assert (
            "SUMMARY rule=SUBMISSION_FAILURE_REPEATED status=OK observed=0 reason=quiet "
            "next_fire=-" in rendered
        )
        gate_summary = (
            "SUMMARY rule=GATE_HOLD_UNOBSERVED status=OK observed=0 reason=quiet next_fire=-"
        )
        assert gate_summary in rendered
        assert "GATE_HOLD markers=" not in rendered
        assert "VERDICT=OK fired=0 suppressed=0" in rendered

    def test_suppressed_summary_carries_next_fire_window(self, script: ModuleType) -> None:
        first = evaluate_parsed(
            script, script.parse_log_lines([probe_line(minutes_ago(20), "logged_out")])
        )
        assert first.fired
        later = evaluate_parsed(
            script,
            script.parse_log_lines(
                [probe_line(minutes_ago(20), "logged_out"), probe_line(at(20), "logged_out")]
            ),
            now=at(30),
            state=first.new_state,
        )
        assert later.rule(script.RULE_SESSION_LOST).status == script.STATUS_SUPPRESSED
        rendered = "\n".join(script.render_lines(later))
        expected_next = (NOW + timedelta(minutes=360)).isoformat()  # 마지막 경고+쿨다운
        assert (
            f"SUMMARY rule=SESSION_LOST_PERSISTENT status=SUPPRESSED_ONGOING observed=1 "
            f"reason=cooldown next_fire={expected_next}" in rendered
        )

    def test_gate_hold_line_rendered_when_markers_present(self, script: ModuleType) -> None:
        parsed = script.parse_log_lines(
            [
                gate_line(minutes_ago(18), script.MARKER_LOGIN_GATE_REJECTED),
                gate_line(minutes_ago(2), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT),
            ]
        )
        verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        rendered = "\n".join(script.render_lines(verdict))
        assert "GATE_HOLD markers=2" in rendered
        assert "recovery_observed=no" in rendered


class TestGateOverlapRecording:
    """리드 12-17 확장: 관측 창과 게이트 홀드 근거의 겹침을 상태·요약에 기록."""

    def test_overlap_minutes_recorded_for_open_episode(self, script: ModuleType) -> None:
        # 룰 오픈 창 [NOW-20, NOW-15] × 게이트 구간 [NOW-18, NOW-2] → 교차 3분.
        parsed = script.parse_log_lines(
            [
                probe_line(minutes_ago(20), "logged_out"),
                probe_line(minutes_ago(15), "logged_out"),
                gate_line(minutes_ago(18), script.MARKER_LOGIN_GATE_REJECTED),
                gate_line(minutes_ago(2), script.MARKER_LOGIN_GATE_HOLD_HEARTBEAT),
            ]
        )
        verdict = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        rule = verdict.rule(script.RULE_SESSION_LOST)
        assert rule.gate_overlap_min == 3
        assert verdict.new_state[script.RULE_SESSION_LOST]["gate_overlap_min"] == "3"
        # 오픈 창이 없는 룰은 겹침 필드를 갖지 않는다.
        assert verdict.rule(script.RULE_SUBMISSION).gate_overlap_min is None
        # 게이트 룰 자기 자신과의 겹침은 싣지 않는다.
        assert verdict.rule(script.RULE_GATE_HOLD).gate_overlap_min is None


class TestDetectionDocOutputContract:
    """소견 ①②③(t_8886f5d9): 문서 출력 계약 문구가 실제 스크립트 출력·동작과 일치한다."""

    @requires_detection_doc
    def test_gate_hold_line_description_matches_rendered_fields(self) -> None:
        # ① 실제 GATE_HOLD 줄 필드: 마커 수(markers)·관측 구간(first/last)·
        # 경과 분(oldest_min)·복구 관측 여부(recovery_observed).
        text = DETECTION_DOC_PATH.read_text(encoding="utf-8")
        assert "마커 수·구간·경과 분·복구 관측 여부" in text
        assert "`markers`·`first`/`last`·`oldest_min`·`recovery_observed`" in text
        # 오기 잔여 방지: 출력에 없는 '마커 종류', 필드명이 아닌 '근무 시간'.
        assert "마커 종류" not in text
        assert "근무 시간" not in text

    @requires_detection_doc
    def test_gate_overlap_min_zero_recorded_without_crossing(self) -> None:
        # ② 실제 동작: 구간 교차가 없어도 0으로 기록된다
        # (_overlap_minutes의 end<=start → 0 분기).
        text = DETECTION_DOC_PATH.read_text(encoding="utf-8")
        assert "교차하지 않으면 `0`으로 기록" in text
        # 오기 잔여 방지: 기록 조건과 어긋나던 '관측 창 안에 있으면' 조건부 서술.
        assert "관측 창 안에 있으면 겹침 분" not in text

    @requires_detection_doc
    def test_stale_close_label_is_reserved_for_unconfirmed_silence(self) -> None:
        # ③ 닫힘 레이블 계약: 같은 런 복구 관측 시 RECOVERED,
        # STALE_CLOSED는 복구 확인 없는 침묵 종료 전용이다.
        text = DETECTION_DOC_PATH.read_text(encoding="utf-8")
        assert "`STALE_CLOSED`는 복구 확인 없는 침묵 종료 전용" in text


class TestStateFormatCompat:
    """상태 파일 포맷 하위/상위 호환: 구 포맷 로드, 확장 필드 보존, 왕복 동등."""

    def test_legacy_two_key_entry_loads_and_carries(
        self, script: ModuleType, tmp_path: Path
    ) -> None:
        legacy = {
            script.RULE_SESSION_LOST: {
                "episode_first": at(-20).isoformat(),
                "last_alert": at(-20).isoformat(),
            }
        }
        path = tmp_path / "legacy.json"
        path.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = script.load_state(path)
        assert loaded == legacy
        quiet = script.evaluate([], now=at(20), config=script.ScanConfig(), state=loaded)
        entry = quiet.new_state[script.RULE_SESSION_LOST]
        assert entry["episode_first"] == legacy[script.RULE_SESSION_LOST]["episode_first"]
        assert entry["last_status"] == script.STATUS_OK
        assert entry["observed_count"] == "0"

    def test_entry_without_last_alert_is_tolerated(
        self, script: ModuleType, tmp_path: Path
    ) -> None:
        # 추적 시작(미경보) 에피소드는 last_alert가 빈 문자열일 수 있다.
        path = tmp_path / "partial.json"
        path.write_text(
            json.dumps({script.RULE_GATE_HOLD: {"episode_first": at(-5).isoformat()}}),
            encoding="utf-8",
        )
        loaded = script.load_state(path)
        assert loaded[script.RULE_GATE_HOLD]["last_alert"] == ""

    def test_roundtrip_preserves_extension_fields(self, script: ModuleType, tmp_path: Path) -> None:
        parsed = script.parse_log_lines([probe_line(minutes_ago(20), "logged_out")])
        first = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=None)
        state_path = tmp_path / "state.json"
        script.save_state(state_path, first.new_state)
        loaded = script.load_state(state_path)
        assert loaded == first.new_state
        again = script.evaluate(parsed.events, now=NOW, config=script.ScanConfig(), state=loaded)
        assert again.rule(script.RULE_SESSION_LOST).status == script.STATUS_SUPPRESSED


class TestMainAdditions:
    """메인 계약: 신규 CLI·출력 필드·게이트 신호의 end-to-end 종료 코드."""

    def _write(self, tmp_path: Path, name: str, lines: list[str]) -> Path:
        path = tmp_path / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_main_fires_gate_warning_end_to_end(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        # 단일 런으로도 근거 시각이 임계를 넘으면 발동할 수 있다(크론 주기와 무관).
        log = self._write(
            tmp_path,
            "gate.log",
            [gate_line(at(-200), script.MARKER_LOGIN_GATE_REJECTED)],
        )
        code = script.main(["--log-file", str(log), "--now", at(0).isoformat(), "--json"])
        out = capsys.readouterr().out
        assert code == script.EXIT_ANOMALY
        document = json.loads(out)
        assert document["verdict"] == "ANOMALY"
        gate = [rule for rule in document["rules"] if rule["rule"] == script.RULE_GATE_HOLD]
        assert gate and gate[0]["status"] == "FIRE"
        assert document["gate_hold"]["markers"] == 1

    def test_main_zero_threshold_disables_gate_signal(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write(
            tmp_path,
            "gate.log",
            [gate_line(at(-200), script.MARKER_LOGIN_GATE_REJECTED)],
        )
        code = script.main(
            [
                "--log-file",
                str(log),
                "--now",
                at(0).isoformat(),
                "--gate-hold-alert-minutes",
                "0",
                "--json",
            ]
        )
        assert code == script.EXIT_OK
        document = json.loads(capsys.readouterr().out)
        assert document["verdict"] == "OK"

    def test_main_negative_threshold_is_config_error(self, script: ModuleType, capsys) -> None:
        code = script.main(["--window-minutes", "5", "--gate-hold-alert-minutes", "-1"])
        assert code == script.EXIT_CONFIG
        assert "ERROR" in capsys.readouterr().err

    def test_json_scan_reports_ignored_text_separately(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write(
            tmp_path,
            "mixed.log",
            [probe_line(minutes_ago(1), "authenticated"), "celery@worker: Ready."],
        )
        code = script.main(["--log-file", str(log), "--now", NOW.isoformat(), "--json"])
        assert code == script.EXIT_OK
        document = json.loads(capsys.readouterr().out)
        assert document["scan"]["ignored_text"] == 1
        assert document["scan"]["malformed"] == 0
        assert all("reason" in rule for rule in document["rules"])


# 수정 전 스크립트로 동일 픽스처를 실행해 캡처한 기준선 판정 매트릭스(스크래치 기록).
# 필드 meanings: statuses/counts/first/details는 룰 순서(제출·프리워밍·세션소실)별 값,
# fired는 발동 여부, events/malformed는 집계 장식, state_keys는 상태 파일 키.
BASELINE_VERDICTS = {
    "prewarm_auth_required": {
        "counts": [0, 1, 0],
        "details": ["layers=", "tokens=auth_required", "persist_min=10"],
        "events": 1,
        "fired": True,
        "first": [None, "2026-12-15T11:19:00+00:00", None],
        "malformed": 0,
        "state_keys": ["PREWARM_ANOMALY"],
        "statuses": ["OK", "FIRE", "OK"],
    },
    "prewarm_backend_error": {
        "counts": [0, 1, 0],
        "details": ["layers=", "tokens=backend_error", "persist_min=10"],
        "events": 1,
        "fired": True,
        "first": [None, "2026-12-15T11:20:00+00:00", None],
        "malformed": 0,
        "state_keys": ["PREWARM_ANOMALY"],
        "statuses": ["OK", "FIRE", "OK"],
    },
    "probe_response_variant": {
        "counts": [0, 0, 1],
        "details": ["layers=", "tokens=", "persist_min=10,oldest_min=20"],
        "events": 2,
        "fired": True,
        "first": [None, None, "2026-12-15T11:02:00+00:00"],
        "malformed": 0,
        "state_keys": ["SESSION_LOST_PERSISTENT"],
        "statuses": ["OK", "OK", "FIRE"],
    },
    "provider_prewarm_failed": {
        "counts": [0, 1, 0],
        "details": ["layers=", "tokens=failed", "persist_min=10"],
        "events": 1,
        "fired": True,
        "first": [None, "2026-12-15T11:20:00+00:00", None],
        "malformed": 0,
        "state_keys": ["PREWARM_ANOMALY"],
        "statuses": ["OK", "FIRE", "OK"],
    },
    "quiet": {
        "counts": [0, 0, 0],
        "details": ["layers=", "tokens=", "persist_min=10"],
        "events": 2,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "repeated_sub_fire": {
        "counts": [2, 0, 0],
        "details": ["layers=page_load_failed,protection", "tokens=", "persist_min=10"],
        "events": 2,
        "fired": True,
        "first": ["2026-12-15T11:16:00+00:00", None, None],
        "malformed": 0,
        "state_keys": ["SUBMISSION_FAILURE_REPEATED"],
        "statuses": ["FIRE", "OK", "OK"],
    },
    "resolved_chain": {"fired": False, "state_keys": [], "statuses": ["OK", "OK", "OK"]},
    "session_lost_fire": {
        "counts": [0, 0, 1],
        "details": ["layers=", "tokens=", "persist_min=10,oldest_min=20"],
        "events": 1,
        "fired": True,
        "first": [None, None, "2026-12-15T11:02:00+00:00"],
        "malformed": 0,
        "state_keys": ["SESSION_LOST_PERSISTENT"],
        "statuses": ["OK", "OK", "FIRE"],
    },
    "session_lost_recent": {
        "counts": [0, 0, 0],
        "details": ["layers=", "tokens=", "persist_min=10"],
        "events": 1,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "session_lost_recovered": {
        "counts": [0, 0, 0],
        "details": ["layers=", "tokens=", "persist_min=10"],
        "events": 2,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "session_lost_repeated": {
        "counts": [0, 0, 3],
        "details": ["layers=", "tokens=", "persist_min=10,oldest_min=20"],
        "events": 3,
        "fired": True,
        "first": [None, None, "2026-12-15T11:02:00+00:00"],
        "malformed": 0,
        "state_keys": ["SESSION_LOST_PERSISTENT"],
        "statuses": ["OK", "OK", "FIRE"],
    },
    "single_sub": {
        "counts": [1, 0, 0],
        "details": ["layers=protection", "tokens=", "persist_min=10"],
        "events": 1,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "sub_new_episode": {
        "counts": [2, 0, 0],
        "details": ["layers=protection", "tokens=", "persist_min=10"],
        "events": 5,
        "fired": True,
        "first": ["2026-12-15T11:18:00+00:00", None, None],
        "malformed": 0,
        "state_keys": ["SUBMISSION_FAILURE_REPEATED"],
        "statuses": ["FIRE", "OK", "OK"],
    },
    "sub_outside_window": {
        "counts": [0, 0, 0],
        "details": ["layers=", "tokens=", "persist_min=10"],
        "events": 2,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "sub_recovered": {
        "counts": [0, 0, 0],
        "details": ["layers=", "tokens=", "persist_min=10"],
        "events": 3,
        "fired": False,
        "first": [None, None, None],
        "malformed": 0,
        "state_keys": [],
        "statuses": ["OK", "OK", "OK"],
    },
    "suppressed_chain": {
        "fired": False,
        "state_keys": ["SESSION_LOST_PERSISTENT"],
        "statuses": ["OK", "OK", "SUPPRESSED_ONGOING"],
    },
}


class TestVerdictStabilityMatrix:
    """완료 기준 회귀: 동일 로그 픽스처의 전·후 발화/억제 판정 비교 고정(t_e0f58607).

    기존 3룰의 판정 의미(status/count/first/detail/발동/집계)는 개정 후에도
    불변이어야 한다. GATE_HOLD_UNOBSERVED는 추가된 4번째 룰로 이 픽스처 전부에서
    OK·관측 0이어야 한다(게이트 마커가 기존 룰의 관측 집합에 합치지 않음의 증명).
    유일한 의도적 변경: resolved_chain의 상태 키 — RECOVERED 닫힘 기록 보존으로
    빈 상태에서 세션소실 키 1개로 바뀐다(판정=status/fired는 동일). 따라서
    state_keys 고정은 resolved_chain에서만 제외한다.
    """

    RUNS: dict[str, list[list[str]]] = {
        "quiet": [
            [
                probe_line(minutes_ago(1), "authenticated"),
                prewarm_line(minutes_ago(2), "authenticated"),
            ]
        ],
        "single_sub": [[submission_failure(minutes_ago(5))]],
        "repeated_sub_fire": [
            [
                submission_failure(minutes_ago(6)),
                submission_failure(minutes_ago(3), layer="page_load_failed"),
            ]
        ],
        "sub_outside_window": [
            [submission_failure(minutes_ago(40)), submission_failure(minutes_ago(30))]
        ],
        "sub_recovered": [
            [
                submission_failure(minutes_ago(8)),
                submission_failure(minutes_ago(6)),
                probe_line(minutes_ago(2), "authenticated"),
            ]
        ],
        "sub_new_episode": [
            [
                submission_failure(minutes_ago(14)),
                submission_failure(minutes_ago(12)),
                probe_line(minutes_ago(9), "authenticated"),
                submission_failure(minutes_ago(4)),
                submission_failure(minutes_ago(1)),
            ]
        ],
        "prewarm_auth_required": [[prewarm_line(minutes_ago(3), "auth_required")]],
        "provider_prewarm_failed": [[provider_prewarm_line(minutes_ago(2), "failed")]],
        "prewarm_backend_error": [
            [log_line(minutes_ago(2), "KORAIL login prewarm failed with a redacted backend error")]
        ],
        "session_lost_fire": [[probe_line(minutes_ago(20), "logged_out")]],
        "session_lost_recent": [[probe_line(minutes_ago(5), "logged_out")]],
        "session_lost_recovered": [
            [
                probe_line(minutes_ago(20), "logged_out"),
                probe_line(minutes_ago(2), "authenticated"),
            ]
        ],
        "session_lost_repeated": [
            [
                probe_line(minutes_ago(20), "logged_out"),
                probe_line(minutes_ago(15), "logged_out"),
                probe_line(minutes_ago(12), "logged_out"),
            ]
        ],
        "probe_response_variant": [
            [
                probe_line(minutes_ago(20), "logged_out"),
                log_line(
                    minutes_ago(2), "KORAIL login session probe response errCode=variant_noise"
                ),
            ]
        ],
        # 체인 케이스: 런1 발동 → 런2에서 상태 이월(기존 중복 방지 계약과 동일 시나리오).
        "suppressed_chain": [
            [probe_line(minutes_ago(20), "logged_out")],
            [
                probe_line(minutes_ago(20), "logged_out"),
                probe_line(NOW + timedelta(minutes=10), "logged_out"),
            ],
        ],
        "resolved_chain": [
            [probe_line(minutes_ago(20), "logged_out")],
            [
                probe_line(minutes_ago(20), "logged_out"),
                probe_line(minutes_ago(19), "authenticated"),
            ],
        ],
    }
    NOW_OFFSETS: dict[str, list[int]] = {"suppressed_chain": [0, 30]}

    @pytest.mark.parametrize("case", sorted(RUNS))
    def test_matches_pre_change_baseline(self, script: ModuleType, case: str) -> None:
        baseline = BASELINE_VERDICTS[case]
        runs = self.RUNS[case]
        offsets = self.NOW_OFFSETS.get(case, [0] * len(runs))
        assert len(runs) == len(offsets)
        state = None
        for index, lines in enumerate(runs):
            parsed = script.parse_log_lines(lines)
            verdict = script.evaluate(
                parsed.events,
                now=NOW + timedelta(minutes=offsets[index]),
                config=script.ScanConfig(),
                state=state,
            )
            rules = verdict.rules
            assert len(rules) == 7
            assert all(rule.status == script.STATUS_OK and rule.count == 0 for rule in rules[4:])
            gate = rules[3]
            assert gate.rule == script.RULE_GATE_HOLD
            assert gate.status == script.STATUS_OK and gate.count == 0
            assert gate.reason == "quiet"
            if len(runs) > 1 and index < len(runs) - 1:
                # 체인 케이스의 기준선은 마지막 런(상태 이월 후) 판정이다.
                # 앞 런은 에피소드를 여는 발동 런이므로 발동 여부만 확인한다.
                assert verdict.fired
                state = verdict.new_state
                continue
            expected = baseline
            if "statuses" in expected:
                pinned = expected["statuses"]
                assert [rule.status for rule in rules][: len(pinned)] == pinned
            if "counts" in expected:
                assert [rule.count for rule in rules][:3] == expected["counts"]
            if "first" in expected:
                assert [None if rule.first is None else rule.first.isoformat() for rule in rules][
                    :3
                ] == expected["first"]
            if "details" in expected:
                assert [rule.detail for rule in rules][:3] == expected["details"]
            if "fired" in expected:
                assert verdict.fired is expected["fired"]
            if "malformed" in expected:
                assert verdict.malformed_total == expected["malformed"]
            if "events" in expected:
                assert verdict.events_total == expected["events"]
            if case != "resolved_chain" and "state_keys" in expected:
                assert sorted(verdict.new_state) == sorted(expected["state_keys"])
            state = verdict.new_state
