"""조회 제한 에피소드 감시 스크립트의 닫힌 계약 테스트 (t_80e34039).

`scripts/query_restriction_scan.py`는 앱 패키지와 별개인 독립 실행형 스크립트라
파일 경로로 로드한다(워크트리 루트 = 이 파일의 parents[3]). 픽스처는
`SafeJsonFormatter`가 쓰는 실제 로그 라인 형식(timestamp/service/level/logger/
message JSON 한 줄)을 모사하고, 마커 문자열은 프로덕션 소스의 리터럴과 동일하게
고정한다 — 발생 지점은 `korail_sidecar/search_coordinator.py`(조회 완료 마커)다.

에피소드 수명주기 계약(카드 t_80e34039):
- 시작 1회 발화(EPISODE_START), 재보고 최소 간격 30분 하드 게이트(EPISODE_RENEW),
- 복구(마지막 제한 이후 조회 성공 관측) 시 종결 1회(EPISODE_CLOSE RECOVERED).
- 복구 미관측 정리는 침묵 STALE_CLOSED(상태 파일에만 기록, 채널 보고 없음).
- 기존 로그인 감시(login_anomaly_scan.py)는 이 파일의 대상이 아니다 — 신호 분리.

네트워크·도커·실계정 로그인 없이 단위 테스트한다. 출력에는 비민감 토큰(트리거
종류·횟수·시각)만 싣고 로그 원문 본문·provider_call_id는 싣지 않는다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "query_restriction_scan.py"

NOW = datetime(2026, 12, 21, 5, 0, tzinfo=UTC)


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("query_restriction_scan_under_test", SCRIPT_PATH)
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
        "logger": "rail_waitlist.korail_sidecar.search_coordinator",
        "message": message,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


SECRET_CALL_ID = "deadbeefcafebabe1234567890ab"


def restricted_line(
    moment: datetime,
    *,
    trigger: str = "marker_code_8003",
    stage: str = "http_replay",
    call_id: str = SECRET_CALL_ID,
    level: str = "WARNING",
) -> str:
    message = (
        "KORAIL 운영사 조회를 중단합니다 event=provider_query_completed "
        f"outcome=provider_access_restricted stage={stage} trigger={trigger} "
        f"cooldown_seconds=60 provider_call_id={call_id} elapsed_ms=5964"
    )
    return log_line(moment, message, level=level)


def success_line(
    moment: datetime,
    *,
    call_id: str = "450ebea405514737ab656c60b35ef1f8",
    train_count: str = "84",
) -> str:
    message = (
        "KORAIL 운영사 조회를 마쳤습니다 event=provider_query_completed "
        f"outcome=success train_count={train_count} "
        f"provider_call_id={call_id} elapsed_ms=9292"
    )
    return log_line(moment, message)


def noise_line(moment: datetime, outcome: str = "rate_limited") -> str:
    message = (
        "KORAIL 운영사 조회를 중단합니다 event=provider_query_completed "
        f"outcome={outcome} stage=wait_result cooldown_seconds=30 "
        f"provider_call_id={SECRET_CALL_ID}"
    )
    return log_line(moment, message, level="WARNING")


def started_line(moment: datetime) -> str:
    message = (
        "KORAIL 운영사 조회를 시작합니다 event=provider_query_started "
        f"provider_call_id={SECRET_CALL_ID}"
    )
    return log_line(moment, message)


def config(script: ModuleType, **overrides: int) -> object:
    params: dict[str, int] = {"since_minutes": 120, "renew_minutes": 60, "stale_minutes": 180}
    params.update(overrides)
    return script.ScanConfig(**params)


def evaluate(
    script: ModuleType,
    lines: list[str],
    *,
    now: datetime = NOW,
    state: dict | None = None,
    cfg: object | None = None,
):
    parsed = script.parse_log_lines(lines)
    verdict = script.evaluate(
        parsed.events,
        now=now,
        config=cfg or config(script),
        state=state,
        malformed_total=parsed.malformed,
        ignored_text_total=parsed.ignored_text,
    )
    return verdict, parsed


class FakeCompleted:
    def __init__(self, stdout: str, returncode: int = 0, stderr: str = "") -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestParsing:
    def test_restriction_variants_classify_with_trigger_tokens(self, script: ModuleType) -> None:
        cases = [
            ("marker_code_8003", "http_replay", "marker_code_8003"),
            ("marker_macro_err1", "expand_results", "marker_macro_err1"),
            ("marker_code_8002", "expand_results", "marker_code_8002"),
            ("marker_future_kind", "http_replay", "other"),
        ]
        for trigger, stage, expected in cases:
            parsed = script.parse_log_lines([restricted_line(NOW, trigger=trigger, stage=stage)])
            assert len(parsed.events) == 1
            assert parsed.events[0].kind == "restricted"
            assert parsed.events[0].token == expected

    def test_success_classifies_and_other_outcomes_are_not_signals(
        self, script: ModuleType
    ) -> None:
        parsed = script.parse_log_lines(
            [
                success_line(NOW),
                noise_line(NOW, "rate_limited"),
                noise_line(NOW, "provider_unavailable"),
                noise_line(NOW, "source_unavailable"),
                started_line(NOW),
            ]
        )
        kinds = [(event.kind, event.token) for event in parsed.events]
        assert kinds.count(("success", "")) == 1
        assert ("restricted", "marker_code_8003") not in kinds
        # 신호가 아닌 라인은 판정 이벤트 집합에kind가 빈 문자열로 남을 수 있으나
        # 제한/성공으로 세어지지 않는다.
        signals = [event for event in parsed.events if event.kind in ("restricted", "success")]
        assert len(signals) == 1

    def test_restriction_requires_full_marker_shape(self, script: ModuleType) -> None:
        near_misses = [
            # event 토큰 누락
            log_line(
                NOW,
                "KORAIL 운영사 조회를 중단합니다 outcome=provider_access_restricted "
                "stage=http_replay trigger=marker_code_8003",
            ),
            # 다른 완료 이벤트 (조회 시작 라인은 완료 마커가 아니다)
            started_line(NOW),
            # 접두만 같고 운영사 조회 계열이 아닌 라인은 읽지 않는다
            log_line(NOW, "KORAIL 조회 결과를 캐시합니다 outcome=provider_access_restricted"),
        ]
        parsed = script.parse_log_lines(near_misses)
        signals = [event for event in parsed.events if event.kind in ("restricted", "success")]
        assert signals == []

    def test_decoration_counts_split_ignored_text_and_malformed(self, script: ModuleType) -> None:
        lines = [
            "",  # 빈 줄 — 장식
            "plain worker text",  # 비 JSON — ignored_text
            "{broken json",  # 잘림 — ignored_text
            json.dumps([1, 2]),  # JSON이지만 레코드 아님 — malformed
            json.dumps({"timestamp": "not-a-time", "message": "x"}),  # malformed
            restricted_line(NOW),
        ]
        parsed = script.parse_log_lines(lines)
        assert parsed.ignored_text == 3
        assert parsed.malformed == 2
        assert len(parsed.events) == 1

    def test_naive_timestamp_is_treated_as_utc(self, script: ModuleType) -> None:
        naive = "2026-12-21T05:00:00"
        message = (
            "KORAIL 운영사 조회를 중단합니다 event=provider_query_completed "
            "outcome=provider_access_restricted stage=http_replay trigger=marker_code_8003"
        )
        line = json.dumps(
            {"timestamp": naive, "service": "adapter", "level": "WARNING", "message": message},
            ensure_ascii=False,
        )
        parsed = script.parse_log_lines([line])
        assert parsed.malformed == 0
        assert len(parsed.events) == 1
        assert parsed.events[0].ts == NOW
        assert parsed.events[0].kind == "restricted"


class TestEpisodeStart:
    def test_first_restriction_fires_episode_start(self, script: ModuleType) -> None:
        lines = [
            restricted_line(minutes_ago(30)),
            restricted_line(minutes_ago(10), trigger="marker_macro_err1", stage="expand_results"),
        ]
        verdict, _ = evaluate(script, lines)
        assert len(verdict.reports) == 1
        report = verdict.reports[0]
        assert report["kind"] == "EPISODE_START"
        assert report["count"] == 2
        assert report["triggers"] == ["marker_code_8003", "marker_macro_err1"]
        assert verdict.summary["reason"] == "started"
        assert verdict.reportable is True
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"
        assert entry["observed_count"] == "2"
        assert entry["reported_count"] == "1"
        assert entry["last_report_ts"] != ""

    def test_quiet_run_without_episode_is_silent(self, script: ModuleType) -> None:
        verdict, _ = evaluate(script, [success_line(minutes_ago(5)), noise_line(minutes_ago(3))])
        assert verdict.reports == ()
        assert verdict.reportable is False
        assert verdict.summary["reason"] == "no_signal"
        assert verdict.new_state == {}

    def test_success_without_open_episode_does_nothing(self, script: ModuleType) -> None:
        verdict, _ = evaluate(script, [success_line(minutes_ago(5))])
        assert verdict.reports == ()
        assert verdict.new_state == {}


class TestRenewal:
    def _open_state(self, script: ModuleType, *, first: datetime, reported_at: datetime):
        return {
            script.STATE_KEY: {
                "episode_first": first.isoformat(),
                "last_event_ts": first.isoformat(),
                "last_restriction_ts": first.isoformat(),
                "last_report_ts": reported_at.isoformat(),
                "reported_count": "1",
                "observed_count": "1",
                "triggers": "marker_code_8003",
                "last_status": "OPEN",
                "last_scan": reported_at.isoformat(),
            }
        }

    def test_within_renew_window_suppresses(self, script: ModuleType) -> None:
        first = minutes_ago(100)
        reported_at = minutes_ago(30)
        state = self._open_state(script, first=first, reported_at=reported_at)
        lines = [restricted_line(minutes_ago(40))]
        verdict, _ = evaluate(script, lines, state=state)
        assert verdict.reports == ()
        assert verdict.summary["reason"] == "within_renew_window"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["observed_count"] == "2"
        assert entry["reported_count"] == "1"
        assert entry["last_report_ts"] == reported_at.isoformat()

    def test_renew_fires_when_due_and_new_restrictions_arrived(self, script: ModuleType) -> None:
        first = minutes_ago(100)
        reported_at = minutes_ago(95)
        state = self._open_state(script, first=first, reported_at=reported_at)
        lines = [restricted_line(minutes_ago(40)), restricted_line(minutes_ago(5))]
        verdict, _ = evaluate(script, lines, state=state)
        assert len(verdict.reports) == 1
        report = verdict.reports[0]
        assert report["kind"] == "EPISODE_RENEW"
        assert report["reported"] == 2
        assert report["count"] == 3
        assert verdict.summary["reason"] == "renewed"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_report_ts"] == NOW.isoformat()
        assert entry["reported_count"] == "2"

    def test_renewal_requires_new_restrictions_quiet_stays_quiet(self, script: ModuleType) -> None:
        # 재보고 만료 상태라도 새 제한 관측이 없으면 도배 방지로 알리지 않는다.
        # 무관 노이즈(재조회 흐름은 살지만 제한·성공 아님)만 있는 창으로 고정한다.
        first = minutes_ago(100)
        reported_at = minutes_ago(95)
        state = self._open_state(script, first=first, reported_at=reported_at)
        verdict, _ = evaluate(script, [noise_line(minutes_ago(50))], state=state)
        assert verdict.reports == ()
        assert verdict.summary["reason"] == "quiet"

    def test_quiet_open_episode_reports_nothing(self, script: ModuleType) -> None:
        first = minutes_ago(100)
        state = self._open_state(script, first=first, reported_at=first)
        lines = [noise_line(minutes_ago(30)), started_line(minutes_ago(20))]
        verdict, _ = evaluate(script, lines, state=state)
        assert verdict.reports == ()
        assert verdict.summary["reason"] == "quiet"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["observed_count"] == "1"

    def test_renew_boundary_is_inclusive(self, script: ModuleType) -> None:
        # 정확히 재보고 간격만큼 지났으면 발동한다(now - last_report == renew).
        first = minutes_ago(100)
        reported_at = minutes_ago(35)
        state = self._open_state(script, first=first, reported_at=reported_at)
        lines = [restricted_line(minutes_ago(5))]
        verdict, _ = evaluate(script, lines, state=state, cfg=config(script, renew_minutes=35))
        assert verdict.reports != ()
        assert verdict.reports[0]["kind"] == "EPISODE_RENEW"


class TestCloseAndReopen:
    def _open_state(
        self, script: ModuleType, *, first: datetime, reported_at: datetime | None = None
    ):
        reported = reported_at or first
        return {
            script.STATE_KEY: {
                "episode_first": first.isoformat(),
                "last_event_ts": first.isoformat(),
                "last_restriction_ts": first.isoformat(),
                "last_report_ts": reported.isoformat(),
                "reported_count": "1",
                "observed_count": "1",
                "triggers": "marker_code_8003",
                "last_status": "OPEN",
                "last_scan": reported.isoformat(),
            }
        }

    def test_success_after_last_restriction_closes_episode(self, script: ModuleType) -> None:
        first = minutes_ago(100)
        state = self._open_state(script, first=first)
        lines = [success_line(minutes_ago(10))]
        verdict, _ = evaluate(script, lines, state=state)
        assert len(verdict.reports) == 1
        report = verdict.reports[0]
        assert report["kind"] == "EPISODE_CLOSE"
        assert report["status"] == "RECOVERED"
        assert verdict.summary["reason"] == "closed_recovered"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "RECOVERED"
        assert entry["resolved_at"] != ""

    def test_success_before_last_restriction_does_not_close(self, script: ModuleType) -> None:
        # 교차 관측(성공 후 제한) — 제한이 최신이면 에피소드는 열려 있다(안티플래핑).
        first = minutes_ago(100)
        state = self._open_state(script, first=first)
        lines = [success_line(minutes_ago(50)), restricted_line(minutes_ago(40))]
        verdict, _ = evaluate(script, lines, state=state)
        kinds = [report["kind"] for report in verdict.reports]
        assert "EPISODE_CLOSE" not in kinds
        assert "EPISODE_START" not in kinds
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"
        assert entry["observed_count"] == "2"

    def test_restriction_after_closed_record_starts_new_episode(self, script: ModuleType) -> None:
        closed_at = minutes_ago(50)
        state = {
            script.STATE_KEY: {
                "episode_first": minutes_ago(200).isoformat(),
                "last_event_ts": minutes_ago(60).isoformat(),
                "last_restriction_ts": minutes_ago(60).isoformat(),
                "last_report_ts": minutes_ago(200).isoformat(),
                "reported_count": "1",
                "observed_count": "5",
                "triggers": "marker_code_8003",
                "last_status": "RECOVERED",
                "resolved_at": closed_at.isoformat(),
                "last_scan": closed_at.isoformat(),
            }
        }
        lines = [restricted_line(minutes_ago(10))]
        verdict, _ = evaluate(script, lines, state=state)
        assert len(verdict.reports) == 1
        assert verdict.reports[0]["kind"] == "EPISODE_START"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"
        assert entry["observed_count"] == "1"
        assert entry["episode_first"] == minutes_ago(10).isoformat()

    def test_stale_restriction_before_close_record_does_not_refire(
        self, script: ModuleType
    ) -> None:
        closed_at = minutes_ago(50)
        state = {
            script.STATE_KEY: {
                "episode_first": minutes_ago(200).isoformat(),
                "last_event_ts": minutes_ago(60).isoformat(),
                "last_restriction_ts": minutes_ago(60).isoformat(),
                "last_report_ts": minutes_ago(200).isoformat(),
                "reported_count": "1",
                "observed_count": "5",
                "triggers": "marker_code_8003",
                "last_status": "RECOVERED",
                "resolved_at": closed_at.isoformat(),
                "last_scan": closed_at.isoformat(),
            }
        }
        # 닫힘 기록보다 이전 시각의 제한(수집창 겹침)은 새 에피소드를 열지 않는다.
        lines = [restricted_line(minutes_ago(80))]
        verdict, _ = evaluate(script, lines, state=state)
        assert verdict.reports == ()
        assert verdict.summary["reason"] in ("no_signal", "quiet")

    def test_success_interleaved_keeps_episode_open_no_double_report(
        self, script: ModuleType
    ) -> None:
        # 안티플래핑 계약(카드 t_80e34039 설계 결정): 에피소드 진행 중 성공이 끼어들
        # 었다가 다시 제한이 관측되면 종결+재발동이 아니라 같은 에피소드의 지속으로
        # 남는다 — 12-19 에피소드에서 성공·제한이 교차 관측된 운영 실측이 근거다.
        # 최종 관측이 '마지막 제한 이후의 성공'이 아니면 닫지 않는다.
        first = minutes_ago(100)
        state = self._open_state(script, first=first, reported_at=minutes_ago(10))
        lines = [
            success_line(minutes_ago(50)),  # 중간 성공 — 마지막 제한(-100) 이후이지만
            restricted_line(minutes_ago(40)),  # 직후 제한 재관측 → 최종 관측은 제한
        ]
        verdict, _ = evaluate(script, lines, state=state)
        kinds = [report["kind"] for report in verdict.reports]
        assert "EPISODE_CLOSE" not in kinds
        assert "EPISODE_START" not in kinds
        assert verdict.summary["reason"] == "within_renew_window"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"
        assert entry["episode_first"] == first.isoformat()

    def test_silent_stale_close_without_report(self, script: ModuleType) -> None:
        first = minutes_ago(300)
        state = self._open_state(script, first=first)
        # 마지막 제한 이후 관측이 전혀 없고 임계(stale)를 넘겼다 — 침묵 정리.
        verdict, _ = evaluate(script, [], state=state, cfg=config(script, stale_minutes=180))
        assert verdict.reports == ()
        assert verdict.reportable is False
        assert verdict.summary["reason"] == "stale_closed"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "STALE_CLOSED"
        assert entry["resolved_at"] != ""

    def test_stale_not_triggered_within_threshold(self, script: ModuleType) -> None:
        first = minutes_ago(100)
        state = self._open_state(script, first=first)
        verdict, _ = evaluate(script, [], state=state, cfg=config(script, stale_minutes=180))
        assert verdict.reports == ()
        assert verdict.summary["reason"] == "quiet"
        entry = verdict.new_state[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"


class TestOverlapDedup:
    def test_same_events_in_overlapping_windows_count_once(self, script: ModuleType) -> None:
        # 크론 수집창이 겹쳐 같은 라인이 두 실행에 모두 잡혀도 중복 계산하지 않는다.
        lines = [restricted_line(minutes_ago(30)), restricted_line(minutes_ago(10))]
        verdict1, _ = evaluate(script, lines)
        entry = verdict1.new_state[script.STATE_KEY]
        assert entry["observed_count"] == "2"
        # 다음 실행: 같은 전체 로그 + 신규 없음 — 시작 재발동·카운트 증가 없어야 한다.
        verdict2, _ = evaluate(script, lines, state=verdict1.new_state)
        assert verdict2.reports == ()
        assert verdict2.summary["reason"] == "quiet"
        entry2 = verdict2.new_state[script.STATE_KEY]
        assert entry2["observed_count"] == "2"
        assert entry2["reported_count"] == "1"


class TestOutputContract:
    def test_rendered_lines_exclude_raw_bodies_and_call_ids(self, script: ModuleType) -> None:
        # 시작 발화 런
        verdict, parsed = evaluate(script, [restricted_line(minutes_ago(30))])
        text = "\n".join(script.render_lines(verdict))
        assert SECRET_CALL_ID not in text
        assert "provider_call_id" not in text
        assert "조회를 중단합니다" not in text
        # 종결 런(에피소드 연 상태에서 성공 관측)
        state = verdict.new_state
        verdict2, _ = evaluate(script, [success_line(minutes_ago(10))], state=state)
        text2 = "\n".join(script.render_lines(verdict2))
        assert SECRET_CALL_ID not in text2
        assert "EPISODE_CLOSE" in text2
        assert parsed.malformed == 0

    def test_summary_and_verdict_lines_present_every_run(self, script: ModuleType) -> None:
        verdict, _ = evaluate(script, [])
        text = script.render_lines(verdict)
        assert any(line.startswith("SCAN ") for line in text)
        assert any(line.startswith("SUMMARY rule=QUERY_RESTRICTION") for line in text)
        assert text[-1].startswith("VERDICT=OK")

    def test_report_lines_use_fixed_prefixes(self, script: ModuleType) -> None:
        verdict, _ = evaluate(script, [restricted_line(minutes_ago(5))])
        text = script.render_lines(verdict)
        starts = [line for line in text if line.startswith("EPISODE_START")]
        assert len(starts) == 1
        assert "rule=QUERY_RESTRICTION" in starts[0]
        assert text[-1] == "VERDICT=REPORT reportable=1"


class TestMainCli:
    def _write_logs(self, tmp_path: Path, lines: list[str]) -> Path:
        path = tmp_path / "adapter.log"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_quiet_run_exits_zero_and_silent_output(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [success_line(minutes_ago(5))])
        state_file = tmp_path / "state.json"
        rc = script.main(
            [
                "--log-file",
                str(log),
                "--state-file",
                str(state_file),
                "--now",
                NOW.isoformat(),
            ]
        )
        assert rc == script.EXIT_OK
        captured = capsys.readouterr()
        assert captured.out.strip() != ""  # SUMMARY/VERDICT는 남는다
        assert "VERDICT=OK" in captured.out
        assert not state_file.exists() or json.loads(state_file.read_text()) == {}

    def test_fire_run_exits_eleven_and_writes_state(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        state_file = tmp_path / "state.json"
        rc = script.main(
            [
                "--log-file",
                str(log),
                "--state-file",
                str(state_file),
                "--now",
                NOW.isoformat(),
            ]
        )
        assert rc == script.EXIT_REPORT
        out = capsys.readouterr().out
        assert "EPISODE_START" in out
        entry = json.loads(state_file.read_text())[script.STATE_KEY]
        assert entry["last_status"] == "OPEN"

    def test_second_run_same_window_is_suppressed(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        state_file = tmp_path / "state.json"
        base = ["--log-file", str(log), "--state-file", str(state_file)]
        rc1 = script.main(base + ["--now", NOW.isoformat()])
        capsys.readouterr()
        rc2 = script.main(base + ["--now", (NOW + timedelta(minutes=5)).isoformat()])
        out2 = capsys.readouterr().out
        assert rc1 == script.EXIT_REPORT
        assert rc2 == script.EXIT_OK
        assert "EPISODE_START" not in out2

    def test_missing_state_file_starts_empty(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        rc = script.main(
            [
                "--log-file",
                str(log),
                "--state-file",
                str(tmp_path / "absent" / "state.json"),
                "--now",
                NOW.isoformat(),
            ]
        )
        assert rc == script.EXIT_REPORT

    def test_corrupt_state_warns_and_continues(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        state_file = tmp_path / "state.json"
        state_file.write_text("{not json", encoding="utf-8")
        rc = script.main(
            ["--log-file", str(log), "--state-file", str(state_file), "--now", NOW.isoformat()]
        )
        captured = capsys.readouterr()
        assert rc == script.EXIT_REPORT
        assert "WARN" in captured.err

    def test_renew_below_hard_floor_is_config_error(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        rc = script.main(
            [
                "--log-file",
                str(log),
                "--renew-minutes",
                "29",
                "--now",
                NOW.isoformat(),
            ]
        )
        assert rc == script.EXIT_CONFIG
        assert "renew" in capsys.readouterr().err.lower()

    def test_renew_floor_boundary_accepted(self, script: ModuleType, tmp_path: Path) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        rc = script.main(
            [
                "--log-file",
                str(log),
                "--renew-minutes",
                "30",
                "--state-file",
                str(tmp_path / "state.json"),
                "--now",
                NOW.isoformat(),
            ]
        )
        assert rc == script.EXIT_REPORT

    def test_bad_since_or_stale_is_config_error(self, script: ModuleType, tmp_path: Path) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        assert script.main(["--log-file", str(log), "--since-minutes", "0"]) == script.EXIT_CONFIG
        assert script.main(["--log-file", str(log), "--stale-minutes", "0"]) == script.EXIT_CONFIG

    def test_no_source_is_config_error(self, script: ModuleType) -> None:
        assert script.main([]) == script.EXIT_CONFIG

    def test_unreadable_log_file_exits_forty(self, script: ModuleType, tmp_path: Path) -> None:
        rc = script.main(["--log-file", str(tmp_path / "absent.log")])
        assert rc == script.EXIT_SOURCE

    def test_docker_mode_merges_container_streams(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        state_file = tmp_path / "state.json"
        calls: list[list[str]] = []

        def runner(argv: list[str]):
            calls.append(list(argv))
            return FakeCompleted(stdout=restricted_line(minutes_ago(5)) + "\n", returncode=0)

        rc = script.main(
            [
                "--docker-container",
                "railwait-x-korail-browser-adapter-1",
                "--state-file",
                str(state_file),
                "--now",
                NOW.isoformat(),
            ],
            command_runner=runner,
        )
        assert rc == script.EXIT_REPORT
        assert calls and calls[0][:3] == ["docker", "logs", "--since"]
        assert "EPISODE_START" in capsys.readouterr().out

    def test_docker_mode_reads_stderr_stream_too(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        # 프로덕션 실측(12-21): 어댑터의 JSON 로그는 전부 stderr로 나간다.
        # stdout만 읽으면 창이 한산해 보여도 영구 무음이 된다 — 두 스트림 병합을 고정한다.
        def runner(argv: list[str]):
            return FakeCompleted(
                stdout="", stderr=restricted_line(minutes_ago(5)) + "\n", returncode=0
            )

        rc = script.main(
            [
                "--docker-container",
                "railwait-x-korail-browser-adapter-1",
                "--state-file",
                str(tmp_path / "state.json"),
                "--now",
                NOW.isoformat(),
            ],
            command_runner=runner,
        )
        assert rc == script.EXIT_REPORT
        assert "EPISODE_START" in capsys.readouterr().out

    def test_docker_failure_exits_forty(self, script: ModuleType) -> None:
        def runner(argv: list[str]):
            return FakeCompleted(stdout="", returncode=1, stderr="boom")

        rc = script.main(["--docker-container", "x"], command_runner=runner)
        assert rc == script.EXIT_SOURCE

    def test_json_mode_emits_machine_readable(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log = self._write_logs(tmp_path, [restricted_line(minutes_ago(5))])
        rc = script.main(["--log-file", str(log), "--json", "--now", NOW.isoformat()])
        assert rc == script.EXIT_REPORT
        document = json.loads(capsys.readouterr().out)
        assert document["verdict"] == "REPORT"
        assert document["reportable"] == 1
        assert document["reports"][0]["kind"] == "EPISODE_START"
        assert document["summary"]["rule"] == "QUERY_RESTRICTION"

    def test_state_roundtrip_across_runs_keeps_episode(
        self, script: ModuleType, tmp_path: Path, capsys
    ) -> None:
        log_a = self._write_logs(tmp_path, [restricted_line(minutes_ago(50))])
        state_file = tmp_path / "state.json"
        rc1 = script.main(
            ["--log-file", str(log_a), "--state-file", str(state_file), "--now", NOW.isoformat()]
        )
        capsys.readouterr()
        # 이후 런: 같은 로그 + 신규 제한 — 재보고 만료 전이므로 억제되어야 한다.
        log_b = tmp_path / "adapter2.log"
        log_b.write_text(
            restricted_line(minutes_ago(50)) + "\n" + restricted_line(minutes_ago(20)) + "\n",
            encoding="utf-8",
        )
        later = NOW + timedelta(minutes=30)
        rc2 = script.main(
            ["--log-file", str(log_b), "--state-file", str(state_file), "--now", later.isoformat()]
        )
        out2 = capsys.readouterr().out
        assert rc1 == script.EXIT_REPORT
        assert rc2 == script.EXIT_OK
        assert "EPISODE_START" not in out2
        entry = json.loads(state_file.read_text())[script.STATE_KEY]
        assert entry["observed_count"] == "2"
