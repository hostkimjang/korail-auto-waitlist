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
    events, malformed = script.parse_log_lines(lines)
    verdict = script.evaluate(events, now=now, config=script.ScanConfig(), state=None)
    return verdict, events, malformed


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
        events, malformed = script.parse_log_lines(lines)
        # 마지막 줄은 message가 없는 불완전 라인, 빈 줄까지 무시 대상 카운트에 포함.
        assert malformed == 3
        assert len(events) == 2
        assert events[0].ts <= events[1].ts  # 반환은 시각 오름차순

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
        events, _ = script.parse_log_lines([naive])
        assert len(events) == 1
        assert events[0].ts.tzinfo is not None
        assert events[0].ts.utcoffset() == timedelta(0)


class TestSubmissionFailureRule:
    def test_quiet_window_is_ok(self, script: ModuleType) -> None:
        lines = [
            probe_line(minutes_ago(1), "authenticated"),
            prewarm_line(minutes_ago(2), "authenticated"),
        ]
        verdict, _, _ = evaluate_lines(script, lines)
        assert not verdict.fired
        assert [rule.status for rule in verdict.rules] == [
            script.STATUS_OK,
            script.STATUS_OK,
            script.STATUS_OK,
        ]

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
        events, _ = script.parse_log_lines(first_lines)
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        # 30분 뒤에도 새 창 안에서 관측이 계속 logged_out이면 같은 에피소드로 억제된다.
        later_lines = first_lines + [probe_line(NOW + timedelta(minutes=10), "logged_out")]
        later_events, _ = script.parse_log_lines(later_lines)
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
        events, _ = script.parse_log_lines(lost)
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        healed_then_lost = lost + [
            probe_line(minutes_ago(12), "authenticated"),
            probe_line(minutes_ago(8), "logged_out"),
        ]
        events2, _ = script.parse_log_lines(healed_then_lost)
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
        events, _ = script.parse_log_lines(lines)
        config = script.ScanConfig(alert_cooldown_minutes=60)
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        # 쿨다운(60분)이 지나고 관측이 계속되면 재알림 1회(에피소드 시작은 유지).
        later_events, _ = script.parse_log_lines(
            lines + [probe_line(NOW + timedelta(minutes=40), "logged_out")]
        )
        after = script.evaluate(
            later_events,
            now=NOW + timedelta(minutes=61),
            config=config,
            state=first.new_state,
        )
        assert after.rule(script.RULE_SESSION_LOST).status == script.STATUS_FIRE

    def test_resolved_rule_drops_from_state(self, script: ModuleType) -> None:
        lines = [probe_line(minutes_ago(20), "logged_out")]
        events, _ = script.parse_log_lines(lines)
        config = script.ScanConfig()
        first = script.evaluate(events, now=NOW, config=config, state=None)
        assert first.fired
        recovered_lines = lines + [probe_line(minutes_ago(19), "authenticated")]
        recovered_events, _ = script.parse_log_lines(recovered_lines)
        recovered = script.evaluate(
            recovered_events,
            now=NOW,
            config=config,
            state=first.new_state,
        )
        assert not recovered.fired
        assert script.RULE_SESSION_LOST not in recovered.new_state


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
        events, _ = script.parse_log_lines(lines)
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
