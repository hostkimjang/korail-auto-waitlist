"""조회 제한율 추이 집계 스크립트의 닫힌 계약 테스트 (카드 t_cd054047 항목②).

`scripts/query_restriction_trend.py`는 앱 패키지와 별개인 독립 실행형 스크립트라
파일 경로로 로드한다(워크트리 루트 = 이 파일의 parents[3]). 마커 계약은
`scripts/query_restriction_scan.py`(t_80e34039 감시)의 `classify()`/상수를
재사용한다 — 같은 저장소·같은 픽스처 리터럴, 단일 소스 원칙.

집계 계약(카드 t_cd054047 항목②):
- 일간 행은 KST 서비스 날짜 기준, 에피소드 창은 감시 상태 파일의
  ``episode_first``~``resolved_at``(열려 있으면 ``now``) 경계다.
- 제한율 = restricted / (restricted + success) × 100. 베이스라인(기본 0.300%)
  의 배율(기본 5배 = 임계 1.500%) 도달 이상이면 WARN(종료코드 11).
- 최소 표본(기본 20건) 미만 창은 WARN을 부여하지 않는다(insufficient_sample).
- 로그 보존(회전) 한계로 커버리지 밖 날짜는 행을 내지으며(NO_DATA), 불완전
  일간(경계일)은 ``partial=yes``로 가시화한다.
- 에피소드 행 복구 필드는 상태 의존이다(카드 t_0ef714e6): 복구 완료면
  ``recovered_at``, 진행 중(미복구)이면 ``elapsed_min``(창 개시 이후 경과 분)
  이고 ``recovered_at`` 자리는 비운다 — '-' 자리표시자가 일일 점검 보고 행에서
  'RECOVERED(없음)'으로 오독되는 모순(t_32db4c06 §4)을 막는다.
- 읽기 전용: 상태 파일은 쓰지 않는다(바이트·mtime 불변 단언).

네트워크·도커·실계정 로그인 없이 단위 테스트한다. 출력에는 비민감 토큰
(횟수·비율·트리거 종류·시각)만 싣고 로그 원문 본문·provider_call_id는 싣지
않는다. 시간별 분해는 ``--json`` 문서에만 싣는다(텍스트 모드는 일간 행만).
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_DIR = Path(__file__).resolve().parents[3] / "scripts"
SCAN_SCRIPT_PATH = SCRIPT_DIR / "query_restriction_scan.py"
TREND_SCRIPT_PATH = SCRIPT_DIR / "query_restriction_trend.py"

KST = timezone(timedelta(hours=9))

# 모든 테스트의 고정 현재 시각 — 2026-12-21 16:00 KST (= 07:00 UTC).
NOW_KST = datetime(2026, 12, 21, 16, 0, tzinfo=KST)
NOW_ISO = NOW_KST.isoformat()


def load_script(module_name: str, script_path: Path) -> ModuleType:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # 문자열 애노테이션 + dataclass는 sys.modules[클래스의 모듈]을 조회한다 —
    # exec 전에 등록해야 한다(importlib 표준 레시피, query_restriction_scan
    # 테스트와 동일 패턴).
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def scan_mod() -> ModuleType:
    return load_script("query_restriction_scan_under_test", SCAN_SCRIPT_PATH)


@pytest.fixture()
def script(scan_mod: ModuleType) -> ModuleType:
    return load_script("query_restriction_trend_under_test", TREND_SCRIPT_PATH)


def utc_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def kst(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=KST)


SUCCESS_MARKER = (
    "KORAIL 운영사 조회를 마쳤습니다 event=provider_query_completed "
    "outcome=success train_count=3 provider_call_id=call-{n} elapsed_ms=100"
)
RESTRICTED_MARKER = (
    "KORAIL 운영사 조회를 중단합니다 event=provider_query_completed "
    "outcome=provider_access_restricted stage=read_result trigger={trigger} "
    "cooldown_seconds=900 provider_call_id=call-{n} elapsed_ms=80"
)


def log_line(moment: datetime, message: str, *, level: str = "INFO") -> str:
    record = {
        "timestamp": utc_iso(moment),
        "service": "korail-browser-adapter",
        "level": level,
        "logger": "korail_sidecar.search_coordinator",
        "message": message,
    }
    return json.dumps(record, ensure_ascii=False)


def success_line(moment: datetime, n: int = 0) -> str:
    return log_line(moment, SUCCESS_MARKER.format(n=n))


def restricted_line(moment: datetime, n: int = 0, trigger: str = "marker_code_8003") -> str:
    return log_line(moment, RESTRICTED_MARKER.format(n=n, trigger=trigger))


def write_log(tmp_path: Path, lines: list[str], name: str = "current.log") -> str:
    path = tmp_path / name
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return str(path)


def write_state(
    tmp_path: Path,
    *,
    episode_first: str = "",
    last_status: str = "OPEN",
    resolved_at: str = "",
    triggers: str = "marker_code_8003",
    observed_count: str = "3",
    name: str = "state.json",
) -> str:
    path = tmp_path / name
    document = {
        "QUERY_RESTRICTION": {
            "episode_first": episode_first,
            "last_event_ts": utc_iso(kst(21, 15, 30)),
            "last_report_ts": episode_first,
            "last_restriction_ts": utc_iso(kst(21, 15, 20)),
            "last_scan": utc_iso(NOW_KST),
            "last_status": last_status,
            "observed_count": observed_count,
            "reported_count": "1",
            "resolved_at": resolved_at,
            "triggers": triggers,
        }
    }
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def run_trend(
    script: ModuleType,
    tmp_path: Path,
    extra_argv: list[str] | None = None,
    *,
    lines: list[str] | None = None,
    log_name: str = "current.log",
) -> tuple[int, list[str], str]:
    """스크립트를 프로세스 안에서 실행하고 (종료코드, stdout 라인, stderr)를 반환."""

    argv = ["--now", NOW_ISO]
    if lines is not None:
        argv += ["--log-file", write_log(tmp_path, lines, name=log_name)]
    if extra_argv:
        argv += extra_argv
    returncode = call_main(script, argv)
    return returncode, _captured_out(), _captured_err()


_OUT: list[str] = []
_ERR: list[str] = []


class _ListSink:
    """sys.stdout/stderr 대체물 — 쓴 텍스트를 리스트로만 쌓는다."""

    def __init__(self, target: list[str]) -> None:
        self._target = target

    def write(self, text: str) -> int:
        self._target.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


@contextlib.contextmanager
def capture_streams() -> Iterator[None]:
    """호출 단계에서 스트림을 스왑하고 끝나면 복원한다.

    픽스처 수준 monkeypatch로 심으면 피스트의 캡처 장치가 콜 페이즈 진입 시
    자기 스트림 객체를 다시 심어 덮어쓴다 — 그래서 실행 직전(테스트 본문 안)에
    설치하고 실행 직후 제거한다(계약).
    """

    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = _ListSink(_OUT)  # type: ignore[assignment]
    sys.stderr = _ListSink(_ERR)  # type: ignore[assignment]
    try:
        yield
    finally:
        sys.stdout = old_out  # type: ignore[assignment]
        sys.stderr = old_err  # type: ignore[assignment]


def call_main(
    script: ModuleType,
    argv: list[str],
    command_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> int:
    """캡처를 심은 상태로 main()을 실행한다 — 이전 실행 출력은 비우고 시작."""

    _OUT.clear()
    _ERR.clear()
    with capture_streams():
        return script.main(argv, command_runner=command_runner)


def _captured_out() -> list[str]:
    return [chunk for chunk in "".join(_OUT).splitlines() if chunk]


def _captured_err() -> str:
    return "".join(_ERR)


def day_rows(stdout: list[str]) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for line in stdout:
        if line.startswith("TREND_DAY "):
            fields = dict(part.split("=", 1) for part in line.split()[1:])
            rows[fields["date"]] = fields
    return rows


def summary_fields(stdout: list[str]) -> dict[str, str]:
    for line in stdout:
        if line.startswith("SUMMARY "):
            return dict(part.split("=", 1) for part in line.split()[1:])
    raise AssertionError("SUMMARY line missing")


def header_fields(stdout: list[str]) -> dict[str, str]:
    for line in stdout:
        if line.startswith("TREND "):
            return dict(part.split("=", 1) for part in line.split()[1:])
    raise AssertionError("TREND header line missing")


def episode_fields(stdout: list[str]) -> dict[str, str] | None:
    for line in stdout:
        if line.startswith("TREND_EPISODE "):
            return dict(part.split("=", 1) for part in line.split()[1:])
    return None


# ---------------------------------------------------------------------------
# 일간 집계·판정 계약
# ---------------------------------------------------------------------------


def test_focus_day_warn_and_exact_row_contract(script: ModuleType, tmp_path: Path) -> None:
    """표본 충분 + 임계 도달 이상이면 WARN(exit 11)과 행 형식을 고정한다."""

    lines: list[str] = []
    # 포커스 일(12-21): 제한 10건 + 성공 90건 = 총 100건, 제한율 10% ≥ 1.5%
    for index in range(10):
        lines.append(restricted_line(kst(21, 9 + index % 6, 10), n=index))
    for index in range(90):
        lines.append(success_line(kst(21, 8, 20 + index % 40), n=100 + index))
    # 전일(12-20, 불완전): 제한 1건 + 성공 9건
    lines.append(restricted_line(kst(20, 18, 0), n=200))
    for index in range(9):
        lines.append(success_line(kst(20, 19, index), n=300 + index))

    code, out, _err = run_trend(script, tmp_path, lines=lines)

    assert code == 11
    assert out[-1] == "VERDICT=WARN"
    summary = summary_fields(out)
    assert summary["verdict"] == "WARN"
    assert summary["reason"] == "threshold_exceeded:daily"
    assert summary["focus_date"] == "2026-12-21"
    assert summary["focus_total"] == "100"
    assert summary["focus_rate_pct"] == "10.000"

    rows = day_rows(out)
    assert sorted(rows) == ["2026-12-20", "2026-12-21"]
    focus_row = rows["2026-12-21"]
    assert focus_row["restricted"] == "10"
    assert focus_row["success"] == "90"
    assert focus_row["total"] == "100"
    assert focus_row["rate_pct"] == "10.000"
    assert focus_row["ratio_x"] == "33.3"
    assert focus_row["warn"] == "yes"
    # 커버리지가 자정 전체를 덮지 않으므로 경계일 플래그가 선다.
    assert focus_row["partial"] == "yes"

    header = header_fields(out)
    assert header["signals"] == "110"  # 행 합계와 일치(100 + 10)
    assert header["days"] == "7"
    assert header["baseline_pct"] == "0.300"
    assert header["warn_multiplier"] == "5"
    assert header["warn_threshold_pct"] == "1.500"
    assert header["min_sample"] == "20"
    assert header["episode_source"] == "off"


def test_partial_flag_marks_only_incomplete_days(script: ModuleType, tmp_path: Path) -> None:
    """불완전 일간(커버리지 경계일)만 partial=yes — 완전자정은 no다."""

    lines = [
        # 12-20은 정오부터(불완전), 12-21은 자정부터 16시 현재(진행 중이나
        # 커버리지 종단이 그 날 안 → 진행 중 일간도 경계 플래그 대상).
        success_line(kst(20, 12, 0)),
        restricted_line(kst(20, 18, 0)),
        success_line(kst(21, 1, 0)),
        restricted_line(kst(21, 15, 0)),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    rows = day_rows(out)
    assert rows["2026-12-20"]["partial"] == "yes"
    assert rows["2026-12-21"]["partial"] == "yes"
    # 완전 중간일이 있을 때만 대조군이 성립한다 — 여기서는 커버리지 2일뿐.
    assert header_fields(out)["covered_days"] == "2"


def test_full_middle_day_is_not_partial(script: ModuleType, tmp_path: Path) -> None:
    """커버리지가 3일을 통째 덮으면 중간일은 partial=no다."""

    lines = [
        success_line(kst(19, 0, 30)),
        restricted_line(kst(19, 12, 0)),
        success_line(kst(20, 8, 0)),
        restricted_line(kst(20, 12, 0)),
        success_line(kst(21, 7, 0)),
        restricted_line(kst(21, 15, 0)),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=["--days", "3"])
    assert code == 0
    rows = day_rows(out)
    assert sorted(rows) == ["2026-12-19", "2026-12-20", "2026-12-21"]
    assert rows["2026-12-20"]["partial"] == "no"
    # 경계일(첫/막)은 여전히 플래그 대상이다.
    assert rows["2026-12-19"]["partial"] == "yes"
    assert rows["2026-12-21"]["partial"] == "yes"


def test_kst_service_day_boundary_grouping(script: ModuleType, tmp_path: Path) -> None:
    """KST 자정 경계 직전·직후 이벤트가 올바른 서비스 날짜로 그룹핑된다."""

    lines = [
        success_line(kst(20, 23, 59)),  # 12-20 KST
        restricted_line(kst(21, 0, 1)),  # 12-21 KST (UTC로는 12-20 15:01)
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    rows = day_rows(out)
    assert rows["2026-12-20"]["success"] == "1"
    assert rows["2026-12-20"]["restricted"] == "0"
    assert rows["2026-12-21"]["restricted"] == "1"
    assert rows["2026-12-21"]["success"] == "0"


def test_below_threshold_ok_exit_zero(script: ModuleType, tmp_path: Path) -> None:
    """표본 충분 + 임계 미만이면 OK(exit 0)·reason=below_threshold다."""

    lines: list[str] = []
    lines.append(restricted_line(kst(21, 10, 0)))
    for index in range(199):
        lines.append(success_line(kst(21, 8, 0), n=index))
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    assert out[-1] == "VERDICT=OK"
    summary = summary_fields(out)
    assert summary["verdict"] == "OK"
    assert summary["reason"] == "below_threshold"
    assert summary["focus_rate_pct"] == "0.500"
    row = day_rows(out)["2026-12-21"]
    assert row["warn"] == "no"
    assert row["total"] == "200"


def test_insufficient_sample_suppresses_warn(script: ModuleType, tmp_path: Path) -> None:
    """최소 표본 미만이면 높은 제한율도 WARN 미부여(reason=insufficient_sample)."""

    lines: list[str] = []
    for index in range(3):
        lines.append(restricted_line(kst(21, 10, index), n=index))
    for index in range(7):
        lines.append(success_line(kst(21, 9, index), n=50 + index))
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    summary = summary_fields(out)
    assert summary["verdict"] == "OK"
    assert summary["reason"] == "insufficient_sample"
    assert summary["focus_total"] == "10"
    # 표시된 제한율은 임계를 넘지만 행 플래그는 no다(판정 차단 가시화).
    row = day_rows(out)["2026-12-21"]
    assert row["rate_pct"] == "30.000"
    assert row["warn"] == "no"


def test_no_signal_is_no_data_verdict(script: ModuleType, tmp_path: Path) -> None:
    """신호가 아예 없으면 NO_DATA(exit 0) — 0% 제한율로 오인하지 않는다."""

    lines = [log_line(kst(21, 10, 0), "무관한 정보 라인 event=other")]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    assert out[-1] == "VERDICT=NO_DATA"
    summary = summary_fields(out)
    assert summary["reason"] == "no_signal"
    assert header_fields(out)["signals"] == "0"
    assert header_fields(out)["covered_days"] == "0"
    assert day_rows(out) == {}


def test_focus_day_absent_reason_is_pinned(script: ModuleType, tmp_path: Path) -> None:
    """포커스 일(오늘 KST)에 신호가 없고 에피소드도 없으면 no_focus_window다."""

    lines = [
        success_line(kst(20, 10, 0)),
        restricted_line(kst(20, 11, 0)),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    summary = summary_fields(out)
    assert summary["verdict"] == "OK"
    assert summary["reason"] == "no_focus_window"
    assert summary["focus_total"] == "0"
    assert summary["focus_rate_pct"] == "-"
    assert summary["focus_ratio_x"] == "-"
    # 전일 행은 표시되지만 판정 창이 아니다.
    assert "2026-12-20" in day_rows(out)


def test_threshold_boundary_is_inclusive(script: ModuleType, tmp_path: Path) -> None:
    """제한율이 임계(베이스라인×배율)에 정확히 같아도 WARN이다(≥ 계약)."""

    # 기본값: 임계 1.5%. 제한 3건/총 200건 = 1.500% 정확 일치.
    lines: list[str] = []
    for index in range(3):
        lines.append(restricted_line(kst(21, 10, index), n=index))
    for index in range(197):
        lines.append(success_line(kst(21, 8, 0), n=1000 + index))
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 11
    assert summary_fields(out)["reason"] == "threshold_exceeded:daily"
    assert day_rows(out)["2026-12-21"]["rate_pct"] == "1.500"


def test_custom_threshold_overrides(script: ModuleType, tmp_path: Path) -> None:
    """CLI 상수(--baseline-percent/--warn-multiplier)로 임계를 바꾼다."""

    lines: list[str] = []
    lines.append(restricted_line(kst(21, 10, 0)))
    for index in range(99):
        lines.append(success_line(kst(21, 8, 0), n=index))
    # 기본(0.3%×5=1.5%)으로는 1%가 미만 → OK. 배율 2(임계 0.6%)로는 WARN.
    code_default, out_default, _ = run_trend(script, tmp_path, lines=lines)
    assert code_default == 0
    assert summary_fields(out_default)["reason"] == "below_threshold"

    _OUT.clear()
    code_custom, out_custom, _ = run_trend(
        script, tmp_path, lines=lines, extra_argv=["--warn-multiplier", "2"]
    )
    assert code_custom == 11
    assert summary_fields(out_custom)["reason"] == "threshold_exceeded:daily"
    assert header_fields(out_custom)["warn_threshold_pct"] == "0.600"


# ---------------------------------------------------------------------------
# 트리거 분포·손상 라인 장식 계약
# ---------------------------------------------------------------------------


def test_trigger_distribution_line_is_closed_contract(script: ModuleType, tmp_path: Path) -> None:
    """트리거 분포 행은 알려진 종류 순·other 강등·0건 제외를 고정한다."""

    lines = [
        restricted_line(kst(21, 10, 0), n=0, trigger="marker_code_8003"),
        restricted_line(kst(21, 11, 0), n=1, trigger="marker_code_8003"),
        restricted_line(kst(21, 12, 0), n=2, trigger="marker_macro_err1"),
        restricted_line(kst(21, 13, 0), n=3, trigger="weird_new_trigger"),
        success_line(kst(21, 14, 0)),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    trigger_lines = [line for line in out if line.startswith("TREND_TRIGGERS ")]
    assert len(trigger_lines) == 1
    assert trigger_lines[0] == ("TREND_TRIGGERS marker_code_8003=2 marker_macro_err1=1 other=1")


def test_malformed_and_ignored_counters_pass_through(script: ModuleType, tmp_path: Path) -> None:
    """파싱 불가 라인은 장식으로 남기고 집계·판정에 섞지 않는다."""

    lines = [
        "",  # 빈 줄 → ignored_text
        "not json at all",  # 비 JSON → ignored_text
        "[1, 2, 3]",  # JSON이지만 레코드 아님 → malformed
        success_line(kst(21, 10, 0)),
        restricted_line(kst(21, 11, 0)),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    header = header_fields(out)
    assert header["ignored_text"] == "2"
    assert header["malformed"] == "1"
    assert header["signals"] == "2"
    rows = day_rows(out)
    assert rows["2026-12-21"]["restricted"] == "1"
    assert rows["2026-12-21"]["success"] == "1"


# ---------------------------------------------------------------------------
# 에피소드 창(상태 파일) 계약 — 읽기 전용
# ---------------------------------------------------------------------------


def test_episode_window_open_counts_and_warn(script: ModuleType, tmp_path: Path) -> None:
    """열린 에피소드 창(episode_first~now)내 집계와 WARN 판정을 고정한다.

    포커스 일행과 에피소드 창이 동시에 임계를 넘으면 정렬된 이름 조인
    (``threshold_exceeded:daily,episode``)이 계약이다. now 이후 이벤트는
    모든 창에서 제외된다(일간 총건수 5, 에피소드 제한 2건으로 고정).
    """

    lines = [
        # 에피소드 창(15:00 KST~) 밖 — 일간 행에는 잡히지만 에피소드에선 제외.
        restricted_line(kst(21, 9, 0), n=0),
        success_line(kst(21, 9, 30), n=1),
        # 에피소드 창 안
        restricted_line(kst(21, 15, 10), n=2),
        restricted_line(kst(21, 15, 20), n=3),
        success_line(kst(21, 15, 35), n=4),
        # now(16:00) 이후 — 수집 범위 밖으로 제외돼야 한다.
        restricted_line(kst(21, 16, 30), n=5),
    ]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 15, 0)), last_status="OPEN")
    code, out, _err = run_trend(
        script, tmp_path, lines=lines, extra_argv=["--state-file", state, "--min-sample", "2"]
    )
    assert code == 11
    summary = summary_fields(out)
    assert summary["reason"] == "threshold_exceeded:daily,episode"
    episode = episode_fields(out)
    assert episode is not None
    assert episode["status"] == "OPEN"
    assert episode["restricted"] == "2"
    assert episode["success"] == "1"
    assert episode["total"] == "3"
    assert episode["rate_pct"] == "66.667"
    assert episode["warn"] == "yes"
    # 진행 중 에피소드: 복구 자리표시자('-') 대신 경과 분이다(카드 t_0ef714e6).
    # 창 개시(15:00)~현재(16:00) = 60분.
    assert "recovered_at" not in episode
    assert episode["elapsed_min"] == "60"
    assert episode["triggers"] == "marker_code_8003"
    assert episode["first"] == kst(21, 15, 10).isoformat()
    assert episode["last"] == kst(21, 15, 20).isoformat()
    assert header_fields(out)["episode_source"] == "found"
    # 미래 이벤트 제외가 일간 행 총건수로 잡힌다(포함되면 6).
    focus_row = day_rows(out)["2026-12-21"]
    assert focus_row["restricted"] == "3"
    assert focus_row["success"] == "2"
    assert focus_row["total"] == "5"


def test_episode_recovered_isolates_verdict_from_quiet_focus_day(
    script: ModuleType, tmp_path: Path
) -> None:
    """닫힌 에피소드(resolved_at 경계)만 임계를 넘으면 reason이 episode 단독이다.

    전일 에피소드(12-20 15:00~15:40 KST)와 조용한 포커스 일(12-21, 성공 2건·
    제한 0건)로 판정 창을 분리한다. 12-21 16:30 제한(미래)과 12-20 15:50 성공
    (resolved_at 이후)이 모두 어느 창에도 섞이면 안 된다.
    """

    lines = [
        # 에피소드 창 안(15:00~15:40)
        restricted_line(kst(20, 15, 10), n=0),
        restricted_line(kst(20, 15, 20), n=1),
        success_line(kst(20, 15, 35), n=2),
        # 에피소드 창 밖(해제 후) — 전일 일간 행에는 잡힌다.
        success_line(kst(20, 15, 50), n=3),
        # 포커스 일 — 조용함(판정에서 아래로).
        success_line(kst(21, 10, 0), n=4),
        success_line(kst(21, 10, 5), n=5),
        # 미래 이벤트 — 제외되면 포커스 일행이 제한 0건으로 남는다.
        restricted_line(kst(21, 16, 30), n=6),
    ]
    state = write_state(
        tmp_path,
        episode_first=utc_iso(kst(20, 15, 0)),
        last_status="RECOVERED",
        resolved_at=utc_iso(kst(20, 15, 40)),
    )
    code, out, _err = run_trend(
        script, tmp_path, lines=lines, extra_argv=["--state-file", state, "--min-sample", "2"]
    )
    assert code == 11
    summary = summary_fields(out)
    assert summary["reason"] == "threshold_exceeded:episode"
    assert summary["focus_date"] == "2026-12-21"
    assert summary["focus_rate_pct"] == "0.000"
    episode = episode_fields(out)
    assert episode is not None
    assert episode["status"] == "RECOVERED"
    assert episode["restricted"] == "2"
    assert episode["success"] == "1"
    assert episode["total"] == "3"
    assert episode["rate_pct"] == "66.667"
    assert episode["warn"] == "yes"
    assert episode["recovered_at"] == kst(20, 15, 40).isoformat()
    rows = day_rows(out)
    assert rows["2026-12-20"]["restricted"] == "2"
    assert rows["2026-12-20"]["success"] == "2"
    assert rows["2026-12-21"]["restricted"] == "0"
    assert rows["2026-12-21"]["success"] == "2"


def test_episode_line_open_episode_reports_elapsed_not_recovered(
    script: ModuleType, tmp_path: Path
) -> None:
    """진행 중(미복구) 에피소드 행 전문 스냅샷 — 복구 자리표시자 대신 경과 분.

    카드 t_0ef714e6(t_32db4c06 §4): 에피소드 창 개시 후 성공 0건이면 제한율이
    정의상 100.000%로 고정되고, 구 계약의 ``recovered_at=-`` 병기가 일일 점검
    보고 행에서 '에피소드 RECOVERED(없음) 100.000%'로 오독됐다. 진행 중 행은
    복구 필드 자리에 창 개시 이후 경과 분(elapsed_min)을 싣는다. 판정·종료코드
    (임계 0/11/30/40 계약)는 불변이다.
    """

    lines = [
        restricted_line(kst(21, 15, 10), n=0),
        restricted_line(kst(21, 15, 20), n=1),
    ]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 14, 0)), last_status="OPEN")
    log_path = write_log(tmp_path, lines)
    common = ["--log-file", log_path, "--state-file", state, "--min-sample", "2"]

    code, out, _err = run_trend(script, tmp_path, extra_argv=common)
    assert code == 11
    episode = episode_fields(out)
    assert episode is not None
    # 행 전체가 닫힌 계약이다 — 필드 집합·철자·순서를 통째로 고정한다
    # (t_dc0a3a80 통합: 진행 중 행은 elapsed_min+state/recovered 마커를 싣고,
    # 성공 0 창은 수치 비율 대신 표본없음 마커를 단정한다).
    assert episode == {
        "status": "OPEN",
        "state": "open",
        "first": kst(21, 15, 10).isoformat(),
        "last": kst(21, 15, 20).isoformat(),
        "elapsed_min": "120",  # 개시(14:00)~현재(16:00)
        "recovered": "no",
        "restricted": "2",
        "success": "0",
        "total": "2",
        "rate_pct": "-",
        "ratio_x": "-",
        "sample": "표본없음(창내성공0)",
        "warn": "yes",
        "triggers": "marker_code_8003",
    }

    # JSON 문서도 같은 어휘다 — 진행 중 에피소드는 elapsed_min(정수)이고
    # recovered_at은 None이다('-' 자리표시자가 기계 가독 모드에도 없다).
    code_json, out_json, _err_json = run_trend(script, tmp_path, extra_argv=[*common, "--json"])
    assert code_json == 11
    document = json.loads(out_json[0])
    episode_json = document["trend"]["episode"]
    assert episode_json is not None
    assert episode_json["recovered_at"] is None
    assert episode_json["elapsed_min"] == 120


def test_episode_line_recovered_episode_keeps_recovered_at_snapshot(
    script: ModuleType, tmp_path: Path
) -> None:
    """복구 완료 에피소드 행 전문 스냅샷 — 진행 중 어휘와 갈라진다(양쪽 고정).

    카드 t_0ef714e6 완료 기준③: 진행 중/복구 완료 양쪽 출력 스냅샷이다. 복구
    완료 행은 기존 계약(``recovered_at=<KST ISO>``) 그대로이고 elapsed_min을
    싣지 않으며, 판정·종료코드도 불변이다.
    """

    lines = [
        restricted_line(kst(20, 15, 10), n=0),
        success_line(kst(20, 15, 35), n=1),
    ]
    state = write_state(
        tmp_path,
        episode_first=utc_iso(kst(20, 15, 0)),
        last_status="RECOVERED",
        resolved_at=utc_iso(kst(20, 15, 40)),
    )
    log_path = write_log(tmp_path, lines)
    common = ["--log-file", log_path, "--state-file", state, "--min-sample", "2"]

    code, out, _err = run_trend(script, tmp_path, extra_argv=common)
    assert code == 11
    episode = episode_fields(out)
    assert episode is not None
    assert episode == {
        "status": "RECOVERED",
        "state": "closed",
        "first": kst(20, 15, 10).isoformat(),
        "last": kst(20, 15, 10).isoformat(),  # 제한 관측 1건 — 첫/막이 동일
        "recovered_at": kst(20, 15, 40).isoformat(),
        "recovered": "yes",
        "restricted": "1",
        "success": "1",
        "total": "2",
        "rate_pct": "50.000",
        "ratio_x": "166.7",
        "warn": "yes",
        "triggers": "marker_code_8003",
    }

    code_json, out_json, _err_json = run_trend(script, tmp_path, extra_argv=[*common, "--json"])
    assert code_json == 11
    document = json.loads(out_json[0])
    episode_json = document["trend"]["episode"]
    assert episode_json is not None
    assert episode_json["recovered_at"] == kst(20, 15, 40).isoformat()
    assert episode_json["elapsed_min"] is None


def test_episode_state_missing_and_malformed_are_tolerated(
    script: ModuleType, tmp_path: Path
) -> None:
    """상태 파일 부재=off, 키 없음/파손=missing — 집계는 계속된다."""

    lines = [success_line(kst(21, 10, 0)), restricted_line(kst(21, 11, 0))]
    log_path_extra: list[str] = []

    # (a) --state-file 미지정 → episode_source=off, 에피소드 행 없음
    code, out, _err = run_trend(script, tmp_path, lines=lines)
    assert code == 0
    assert header_fields(out)["episode_source"] == "off"
    assert episode_fields(out) is None

    # (b) 상태 파일에 QUERY_RESTRICTION 키 없음 → missing
    empty_state = tmp_path / "empty-state.json"
    empty_state.write_text("{}", encoding="utf-8")
    code, out, _err = run_trend(
        script, tmp_path, lines=lines, extra_argv=["--state-file", str(empty_state)]
    )
    assert code == 0
    assert header_fields(out)["episode_source"] == "missing"
    assert episode_fields(out) is None

    # (c) 파손 JSON → stderr 경고 + missing (스캐너의 관대 동작 준용)
    broken_state = tmp_path / "broken-state.json"
    broken_state.write_text("{not json", encoding="utf-8")
    code, out, _err = run_trend(
        script, tmp_path, lines=lines, extra_argv=["--state-file", str(broken_state)]
    )
    assert code == 0
    assert header_fields(out)["episode_source"] == "missing"
    assert "state" in _err.lower()
    assert log_path_extra == []


def test_state_file_is_read_only(script: ModuleType, tmp_path: Path) -> None:
    """실행 전후 상태 파일의 바이트·mtime이 불변이다(읽기 전용 계약)."""

    lines = [success_line(kst(21, 10, 0)), restricted_line(kst(21, 11, 0))]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 10, 30)), last_status="OPEN")
    state_path = Path(state)
    before_bytes = state_path.read_bytes()
    before_mtime = state_path.stat().st_mtime_ns
    code, _out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=["--state-file", state])
    assert code == 0
    assert state_path.read_bytes() == before_bytes
    assert state_path.stat().st_mtime_ns == before_mtime


def test_episode_open_zero_success_shows_no_sample_marker(
    script: ModuleType, tmp_path: Path
) -> None:
    """성공 0인 OPEN 에피소드: 비율 대신 표본없음 마커 + 미복구·진행중 표기를 고정한다.

    카드 t_dc0a3a80 회귀 — 운영에서 진행 중 에피소드가 점검 행에서
    ``RECOVERED(없음) 100.000%``로 전사됐다. 성공 0 창의 제한율은 정의상
    100.000%로 고정되고 복구 필드는 ``-``이라 그 조합이 오인을 샀다. 수정 후
    텍스트 행은 ``state=open``·``recovered=no``·``sample=표본없음(창내성공0)``을
    싣고 수치 비율 자리를 비운다. WARN 판정은 원시 비율 그대로(불변).
    """

    lines = [
        # 에피소드 창(15:00 KST~now) 안: 거부만 존재 — 성공 0건(운영 사건 형태).
        restricted_line(kst(21, 15, 10), n=0),
        restricted_line(kst(21, 15, 20), n=1),
        # 에피소드 창 밖 성공 — 창 집계와 섞이면 안 된다.
        success_line(kst(21, 9, 30), n=2),
    ]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 15, 0)), last_status="OPEN")
    extra = ["--state-file", state, "--min-sample", "2"]
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=extra)
    assert code == 11  # 원시 비율 100% ≥ 임계 + 표본 충족 → WARN(판정 불변)
    episode = episode_fields(out)
    assert episode is not None
    assert episode["status"] == "OPEN"
    assert episode["state"] == "open"
    assert episode["recovered"] == "no"
    # 진행 중 행은 recovered_at 자리표시자를 내보내지 않는다(t_0ef714e6 계약
    # 통합 — 미복구 의미는 recovered=no 마커가 전달한다).
    assert "recovered_at" not in episode
    assert episode["restricted"] == "2"
    assert episode["success"] == "0"
    assert episode["total"] == "2"
    # 성공 0 창: 수치 비율·배율 자리에 표본없음 마커 — '100.000' 조합이 사라진다.
    assert episode["rate_pct"] == "-"
    assert episode["ratio_x"] == "-"
    assert episode["sample"] == "표본없음(창내성공0)"
    assert episode["warn"] == "yes"
    assert set(episode) == {
        "status",
        "state",
        "first",
        "last",
        "elapsed_min",
        "recovered",
        "restricted",
        "success",
        "total",
        "rate_pct",
        "ratio_x",
        "sample",
        "warn",
        "triggers",
    }
    assert "rate_pct=100.000" not in "\n".join(out)

    # JSON 문서는 원시 비율(100.0)을 그대로 싣고 상태 마커를 함께 제공한다.
    code_json, out_json, _ = run_trend(script, tmp_path, lines=lines, extra_argv=extra + ["--json"])
    assert code_json == 11
    document = json.loads(out_json[0])
    episode_json = document["trend"]["episode"]
    assert episode_json["state"] == "open"
    assert episode_json["recovered"] is False
    assert episode_json["success"] == 0
    assert episode_json["rate_pct"] == 100.0


def test_episode_open_with_success_keeps_numeric_rate(script: ModuleType, tmp_path: Path) -> None:
    """진행 중 에피소드라도 창 내 성공이 있으면 수치 비율을 그대로 싣는다.

    표본없음 마커는 성공 0 창에만 붙는다(과도 적용 금지). 상태 마커
    (state=open·recovered=no)는 성공 유무와 무관하게 싣는다.
    """

    lines = [
        restricted_line(kst(21, 15, 10), n=0),
        success_line(kst(21, 15, 20), n=1),
    ]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 15, 0)), last_status="OPEN")
    # 베이스라인을 60%로 올려 임계(300%) 미만 — 판정은 OK로 둔다(표시 계약만 검증).
    extra = ["--state-file", state, "--baseline-percent", "60"]
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=extra)
    assert code == 0
    episode = episode_fields(out)
    assert episode is not None
    assert episode["state"] == "open"
    assert episode["recovered"] == "no"
    assert episode["rate_pct"] == "50.000"
    assert episode["ratio_x"] == "0.8"
    assert episode["warn"] == "no"
    assert "sample" not in episode


def test_episode_recovered_line_format_is_preserved(script: ModuleType, tmp_path: Path) -> None:
    """복구 사례 행 형식(크론 프롬프트·과거 보고서가 의존)을 고정 피처스로 보존한다.

    행 예시 ``에피소드 RECOVERED(15:47~15:58) 16.129%``의 원천이 되는 수치
    (제한 10/총 62 = 16.129%)를 재현해 기존 필드 값·서식이 불변임을 박는다.
    추가된 상태 마커(state=closed·recovered=yes)는 추가 토큰일 뿐이고, 성공
    0이 아닌 복구 사례에는 표본없음 마커가 없다.
    """

    lines = [restricted_line(kst(20, 15, 47 + index), n=index) for index in range(10)]
    lines += [success_line(kst(20, 15, 47 + index % 11), n=100 + index) for index in range(52)]
    state = write_state(
        tmp_path,
        episode_first=utc_iso(kst(20, 15, 47)),
        last_status="RECOVERED",
        resolved_at=utc_iso(kst(20, 15, 58)),
    )
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=["--state-file", state])
    assert code == 11  # 에피소드 창 임계 초과(기존 판정 불변)
    episode = episode_fields(out)
    assert episode is not None
    assert episode["status"] == "RECOVERED"
    assert episode["state"] == "closed"
    assert episode["recovered"] == "yes"
    assert episode["first"] == kst(20, 15, 47).isoformat()
    assert episode["last"] == kst(20, 15, 56).isoformat()
    assert episode["recovered_at"] == kst(20, 15, 58).isoformat()
    assert episode["restricted"] == "10"
    assert episode["success"] == "52"
    assert episode["total"] == "62"
    assert episode["rate_pct"] == "16.129"
    assert episode["ratio_x"] == "53.8"
    assert episode["warn"] == "yes"
    assert "sample" not in episode
    assert set(episode) == {
        "status",
        "state",
        "first",
        "last",
        "recovered_at",
        "recovered",
        "restricted",
        "success",
        "total",
        "rate_pct",
        "ratio_x",
        "warn",
        "triggers",
    }


def test_episode_empty_window_reports_no_sample_marker(script: ModuleType, tmp_path: Path) -> None:
    """에피소드 창에 신호가 0건이어도(로그 회전 경계) 같은 표본없음 계약을 따른다."""

    lines = [
        success_line(kst(21, 9, 0), n=0),
        restricted_line(kst(21, 9, 30), n=1),
    ]
    state = write_state(tmp_path, episode_first=utc_iso(kst(21, 15, 0)), last_status="OPEN")
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=["--state-file", state])
    assert code == 0
    episode = episode_fields(out)
    assert episode is not None
    assert episode["state"] == "open"
    assert episode["recovered"] == "no"
    assert episode["restricted"] == "0"
    assert episode["success"] == "0"
    assert episode["total"] == "0"
    assert episode["rate_pct"] == "-"
    assert episode["ratio_x"] == "-"
    assert episode["sample"] == "표본없음(창내성공0)"
    assert episode["warn"] == "no"


# ---------------------------------------------------------------------------
# 입력 소스·CLI·JSON 계약
# ---------------------------------------------------------------------------


def test_multiple_log_files_merge_and_days_window_filters(
    script: ModuleType, tmp_path: Path
) -> None:
    """회전 파일 복수 병집계 + --days 창 밖 이벤트는 행에서 제외된다."""

    old_lines = [restricted_line(kst(15, 10, 0), n=0), success_line(kst(15, 11, 0), n=1)]
    recent_lines = [restricted_line(kst(21, 10, 0), n=2), success_line(kst(21, 11, 0), n=3)]
    old_path = write_log(tmp_path, old_lines, name="current.log.4")
    recent_path = write_log(tmp_path, recent_lines, name="current.log")

    code, out, _err = run_trend(
        script,
        tmp_path,
        extra_argv=["--log-file", old_path, "--log-file", recent_path, "--days", "3"],
    )
    assert code == 0
    header = header_fields(out)
    # 커버리지는 제공 로그 전체 범위(보존 한계)를 반영한다.
    assert header["coverage_start"].startswith("2026-12-15")
    # 행·신호는 --days 창 안(12-19~12-21)만 집계한다.
    assert header["signals"] == "2"
    assert sorted(day_rows(out)) == ["2026-12-21"]


def test_docker_mode_merges_stdout_stderr_and_honors_runner(
    script: ModuleType, tmp_path: Path
) -> None:
    """--docker-container는 stdout+stderr를 병합하고 실패는 원천 오류(40)다."""

    calls: list[list[str]] = []

    def fake_runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout=success_line(kst(21, 10, 0)) + "\n",
            stderr=restricted_line(kst(21, 11, 0)) + "\n",
        )

    argv = ["--now", NOW_ISO, "--docker-container", "railwait-x-adapter-1"]
    returncode = call_main(script, argv, command_runner=fake_runner)
    assert returncode == 0
    assert len(calls) == 1
    assert calls[0][:3] == ["docker", "logs", "--since"]
    assert calls[0][3] == "1440m"  # 기본.docker 수집창
    header = header_fields(_captured_out())
    assert header["signals"] == "2"

    def failing_runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")

    _OUT.clear()
    returncode = call_main(script, argv, command_runner=failing_runner)
    assert returncode == 40


def test_config_errors_exit_30(script: ModuleType, tmp_path: Path) -> None:
    """설정 오류는 종료코드 30 — 조용한 오집계보다 시끄러운 거부다."""

    good_log = write_log(tmp_path, [success_line(kst(21, 10, 0))])
    base = ["--now", NOW_ISO, "--log-file", good_log]
    cases = [
        ["--days", "0"],
        ["--days", "-1"],
        ["--baseline-percent", "0"],
        ["--warn-multiplier", "0"],
        ["--min-sample", "-1"],
        ["--now", "not-a-time"],
    ]
    for extra in cases:
        _OUT.clear()
        code = call_main(script, base + extra)
        assert code == 30, f"expected 30 for {extra}"
    # 소스 부재도 설정 오류다.
    _OUT.clear()
    assert call_main(script, ["--now", NOW_ISO]) == 30


def test_unreadable_log_file_exits_40(script: ModuleType, tmp_path: Path) -> None:
    """읽을 수 없는 로그 파일은 원천 오류(40)다."""

    missing = str(tmp_path / "does-not-exist.log")
    code = call_main(script, ["--now", NOW_ISO, "--log-file", missing])
    assert code == 40


def test_json_document_schema_and_text_parity(script: ModuleType, tmp_path: Path) -> None:
    """--json 문서는 텍스트 모드와 같은 판정을 싣고 시간별 분해를 제공한다."""

    lines = [
        restricted_line(kst(21, 9, 0), n=0),
        restricted_line(kst(21, 15, 0), n=1),
        success_line(kst(21, 10, 0), n=2),
        success_line(kst(21, 11, 0), n=3),
    ]
    code, out, _err = run_trend(script, tmp_path, lines=lines, extra_argv=["--json"])
    assert code == 0
    assert len(out) == 1
    document = json.loads(out[0])
    assert set(document) == {"trend"}
    trend = document["trend"]
    assert set(trend) >= {
        "now",
        "days",
        "baseline_pct",
        "warn_multiplier",
        "warn_threshold_pct",
        "min_sample",
        "coverage",
        "signals",
        "triggers",
        "first_restricted",
        "last_restricted",
        "day_rows",
        "episode",
        "episode_source",
        "verdict",
        "reason",
        "malformed",
        "ignored_text",
    }
    assert trend["verdict"] == "OK"
    assert trend["signals"]["restricted"] == 2
    assert trend["signals"]["success"] == 2
    # 시간별 분해는 JSON 전용 — 키는 KST 시각(2자리), 값은 카운트 쌍이다.
    day = next(item for item in trend["day_rows"] if item["date"] == "2026-12-21")
    assert day["hours"]["09"] == {"restricted": 1, "success": 0}
    assert day["hours"]["15"] == {"restricted": 1, "success": 0}
    assert day["hours"]["10"] == {"restricted": 0, "success": 1}
    assert trend["episode"] is None
    assert trend["episode_source"] == "off"


def test_marker_contract_is_shared_with_scanner(script: ModuleType, scan_mod: ModuleType) -> None:
    """마커 계약은 스캐너 모듈 재사용이다(복제 금지) — 심볼 동일성을 고정한다."""

    assert script._scan is scan_mod or script._scan.__file__ == scan_mod.__file__
    assert script.KNOWN_TRIGGERS == scan_mod.KNOWN_TRIGGERS
    assert script.SIGNAL_KINDS == scan_mod.SIGNAL_KINDS
    # 분류 동작도 동일 입력에 동일 출력 — 리터럴 드리프트 방지.
    sample = RESTRICTED_MARKER.format(n=9, trigger="marker_code_8003")
    assert script.classify(sample) == ("restricted", "marker_code_8003")
    assert scan_mod.classify(sample) == ("restricted", "marker_code_8003")
