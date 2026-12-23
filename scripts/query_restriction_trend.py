#!/usr/bin/env python3
"""레일웨잇 조회 제한율 추이 집계 스크립트 (카드 t_cd054047 항목②).

배경
----
일일 점검에 어댑터 파일로그의 기존 데이터(비민감 집계)로 '조회 제한율 추이'
행을 추가한다(사용자·리드 승인 12-21, 카드 t_cd054047 항목②). 이 스크립트는
그 집계를 읽기 전용으로 수행한다 — 기존 점검 항목·크론 주기를 바꾸지 않고,
감시 상태 파일을 쓰지 않는다. 에피소드 수명주기 판정(시작/재보고/복구 종결)은
``query_restriction_scan.py``(t_80e34039)의 몫이고, 이 스크립트는 율·추이
집계와 감시 상태 파일의 최신 에피소드 창 정보를 표시하는 데 그친다.

데이터 계약
--------
- 신호 소: 브라우저 어댑터 로그의 조회 완료 마커 2종 —
  ``outcome=provider_access_restricted``(제한) / ``outcome=success``(성공).
  마커 분류는 ``query_restriction_scan.classify()``를 그대로 재사용한다
  (단일 소스 — 테스트가 두 모듈의 심볼 동일성을 고정한다).
- 일간 창: KST 서비스 날짜 기준. ``--days`` 창 안(포커스 일 포함 역방향 N일)
  에서 신호가 있는 날만 행을 낸다. 로그 보존(회전 약 1일) 한계로 커버리지 밖
  날짜는 행이 없다(NO_DATA semantics — 0건으로 오인하지 않는다). 불완전
  일간(커버리지 경계일)은 ``partial=yes``로 가시화한다.
- 제한율 = restricted / (restricted + success) × 100. 배율 = 제한율 ÷ 베이스라인.
- 판정 창: 포커스 일행(focus 일 = ``--now``의 KST 날짜)과 에피소드 창(상태
  파일에서 찾은 경우). 어느 창이든 제한율 ≥ 베이스라인×배율(기본 5배=1.500%)
  이고 창 합계가 최소 표본(기본 20건) 이상이면 WARN(exit 11). 최소 표본
  미만 창은 WARN을 부여하지 않는다(작은 분모 오탐 방지).
- 에피소드 행 상태 마커(카드 t_dc0a3a80): ``state=open|closed``·
  ``recovered=yes|no``를 항상 싣는다. 진행 중(OPEN) 에피소드는 점검 보고 행
  에서 ``OPEN``·미복구로 전사해야 하며(크론 프롬프트 행 예시 갱신은 후속
  사항), 성공 0 창은 제한율이 정의상 100.000%로 고정돼 측정값처럼 오인되므로
  수치 비율·배율 대신 ``sample=표본없음(창내성공0)`` 마커를 싣는다. WARN
  판정은 원시 비율 그대로이고 복구 사례 행 형식(RECOVERED·복구 시각·수치
  비율)은 불변이다.
- 종료코드: ``0`` OK/NO_DATA / ``11`` WARN / ``30`` 설정 오류 / ``40`` 원천
  오류(query_restriction_scan.py 관례 준용).
- 판정 reason 닫힌 어휘(테스트가 고정): ``no_signal`` / ``no_focus_window`` /
  ``below_threshold`` / ``insufficient_sample`` / ``threshold_exceeded:<창,...>``
  (창 이름은 사전순 조인: daily, episode).

읽기 전용 계약
--------
- 상태 파일은 읽기만 한다(에피소드 창 경계·상태 조회). 쓰기·교체 없음.
- 실계정 조회 유발 0, 네트워크 호출 없음(``--docker-container``의 docker logs
  읽기 제외), 컨테이너 재시작·배포 없음.

출력
----
텍스트 모드는 테스트가 고정한 닫힌 계약 라인이다(비민감 토큰만 — 로그 원문
본문·provider_call_id 싣지 않음)::

    TREND now=… days=… baseline_pct=… warn_multiplier=… warn_threshold_pct=…
        min_sample=… coverage_start=… coverage_end=… covered_days=… signals=…
        malformed=… ignored_text=… first_restricted=… last_restricted=…
        episode_source=off|missing|found
    TREND_TRIGGERS <토큰>=<건수> …    (제한>0일 때만; 알려진 종류 순, other 끝)
    TREND_DAY date=… restricted=… success=… total=… rate_pct=… ratio_x=…
        warn=yes|no partial=yes|no
    TREND_EPISODE status=… state=open|closed first=… last=… <복구 필드> recovered=yes|no
        restricted=… success=… total=… rate_pct=… ratio_x=…
        [sample=표본없음(창내성공0)] warn=yes|no triggers=…  (found일 때만)
        복구 필드: 복구 완료면 recovered_at=<KST ISO>, 진행 중(미복구)이면
        elapsed_min=<창 개시 이후 경과 분>다 — 진행 중 행은 recovered_at='-'
        자리표시자를 내보내지 않는다(카드 t_0ef714e6, t_32db4c06 §4: 일일 점검
        보고 행의 'RECOVERED(없음) 100.000%' 오독 차단). 성공 0 창은 수치
        비율·배율 자리에 '-'와 sample=표본없음(창내성공0) 마커를 싣는다
        (카드 t_dc0a3a80 — 성공 0이면 제한율이 정의상 100.000%로 고정돼
        측정값처럼 오인된다. WARN 판정은 원시 비율 그대로, 복구 행 형식 불변).
    SUMMARY focus_date=… focus_total=… focus_rate_pct=… focus_ratio_x=…
        verdict=… reason=…
    VERDICT=OK|WARN|NO_DATA

시각은 모두 KST(+09:00) ISO-8601로 출력하고, 값이 없으면 ``-`` 자리표시자를
쓴다. ``--json``이면 기계 가독 한 줄 JSON 문서를 낸다(시간별 분해 ``hours``는
JSON 전용 — 텍스트 모드는 일간 행만 싣는다).

사용 예::

    python scripts/query_restriction_trend.py \\
        --log-file "$HOME/Library/Application Support/MacMiniHomeServer/\\
services/railwait/logs/korail-browser-adapter/current.log" \\
        --state-file logs/query-restriction-scan/state.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

try:  # 독립 실행과 테스트 로더는 모두 scripts/ 디렉터리로 형제 모듈을 잡는다.
    import query_restriction_scan as _scan
except ModuleNotFoundError:  # pragma: no cover - 경로 미설정 로더 대비 폴백
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import query_restriction_scan as _scan

# 마커 계약 재사용 고정(단일 소스) — 테스트가 스캐너 모듈과의 동일성을 단정한다.
KNOWN_TRIGGERS = _scan.KNOWN_TRIGGERS
SIGNAL_KINDS = _scan.SIGNAL_KINDS
classify = _scan.classify
parse_log_lines = _scan.parse_log_lines

KST = timezone(timedelta(hours=9))

# 임계 상수 기본값(카드 t_cd054047 항목② — 리드 확정안). 전부 CLI 플래그로
# 노출하므로 이후 조정은 코드 수정 없이 가능하다.
DEFAULT_BASELINE_PERCENT = 0.3
DEFAULT_WARN_MULTIPLIER = 5.0
DEFAULT_MIN_SAMPLE = 20
DEFAULT_DAYS = 7
DEFAULT_DOCKER_SINCE_MINUTES = 1440

EXIT_OK = 0
EXIT_WARN = 11
EXIT_CONFIG = 30
EXIT_SOURCE = 40

VERDICT_OK = "OK"
VERDICT_WARN = "WARN"
VERDICT_NO_DATA = "NO_DATA"

WINDOW_DAILY = "daily"
WINDOW_EPISODE = "episode"

REASON_NO_SIGNAL = "no_signal"
REASON_THRESHOLD_EXCEEDED = "threshold_exceeded"
REASON_BELOW_THRESHOLD = "below_threshold"
REASON_INSUFFICIENT_SAMPLE = "insufficient_sample"
REASON_NO_FOCUS_WINDOW = "no_focus_window"

EPISODE_SOURCE_OFF = "off"
EPISODE_SOURCE_MISSING = "missing"
EPISODE_SOURCE_FOUND = "found"

# 에피소드 행 상태 마커(카드 t_dc0a3a80): 복구 완료(closed) vs 진행 중(open)
# 정규화. 상태 파일 어휘가 CLOSED_STATUSES에 있거나 복구 시각이 있으면 closed.
EPISODE_STATE_OPEN = "open"
EPISODE_STATE_CLOSED = "closed"

# 성공 0 창의 수치 비율 자리 마커(카드 t_dc0a3a80). 성공 0이면 제한율은
# 정의상 100.000%로 고정돼 측정값처럼 오인된다(점검 행 'RECOVERED(없음)
# 100.000%' 모순의 출력 측 원인) — 그래서 수치 대신 이 마커를 싣는다.
# 공백이 없어 key=value 공백 분리 라인 파싱 계약이 그대로 산다.
SAMPLE_NONE_ZERO_SUCCESS = "표본없음(창내성공0)"

MISSING = "-"


@dataclass(frozen=True)
class ThresholdConfig:
    """판정 임계 상수 묶음. 비율 비교는 반올림 전 원시값으로만 한다."""

    baseline_percent: float
    warn_multiplier: float
    min_sample: int
    days: int

    @property
    def warn_threshold_percent(self) -> float:
        return self.baseline_percent * self.warn_multiplier


@dataclass(frozen=True)
class WindowStats:
    """판정 창 1개(일간 행 또는 에피소드 창)의 집계 결과."""

    name: str
    restricted: int
    success: int
    partial: bool
    first_restricted: datetime | None
    last_restricted: datetime | None
    triggers: tuple[tuple[str, int], ...]  # 정렬된 (토큰, 건수), 0건 제외

    @property
    def total(self) -> int:
        return self.restricted + self.success

    @property
    def rate_percent(self) -> float | None:
        if self.total <= 0:
            return None
        return self.restricted / self.total * 100.0

    def ratio(self, cfg: ThresholdConfig) -> float | None:
        rate = self.rate_percent
        if rate is None:
            return None
        return rate / cfg.baseline_percent

    def warns(self, cfg: ThresholdConfig) -> bool:
        """최소 표본 충족 + 임계 도달 이상이면 True(경계 포함 ≥ 계약)."""

        rate = self.rate_percent
        if rate is None:
            return False
        return self.total >= cfg.min_sample and rate >= cfg.warn_threshold_percent


@dataclass(frozen=True)
class EpisodeWindow:
    """감시 상태 파일에서 복원한 에피소드 창 정보(읽기 전용)."""

    stats: WindowStats
    status: str
    recovered_at: datetime | None
    started_at: datetime  # 에피소드 창 시작 경계(episode_first 또는 마지막 제한 시각)


@dataclass
class DayAgg:
    """KST 서비스 날짜 1일의 누적 집계(시간별 분해 포함)."""

    day: date
    restricted: int = 0
    success: int = 0
    first_restricted: datetime | None = None
    last_restricted: datetime | None = None
    triggers: Counter[str] = field(default_factory=Counter)
    hours: dict[int, dict[str, int]] = field(default_factory=dict)


def _fmt_pct(value: float | None) -> str:
    return MISSING if value is None else f"{value:.3f}"


def _fmt_ratio(value: float | None) -> str:
    return MISSING if value is None else f"{value:.1f}"


def _fmt_multiplier(value: float) -> str:
    return f"{value:g}"


def _fmt_iso(moment: datetime | None) -> str:
    return MISSING if moment is None else moment.astimezone(KST).isoformat()


def _iso_or_none(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(KST).isoformat()


def _flag(value: bool) -> str:
    return "yes" if value else "no"


def coverage_range(events: list[_scan.LogEvent]) -> tuple[datetime | None, datetime | None]:
    """제공 로그 전체(신호 여부 무관)의 시각 범위 — 보존 한계 가시화용."""

    stamps = [event.ts for event in events]
    if not stamps:
        return None, None
    return min(stamps), max(stamps)


def signal_count(events: list[_scan.LogEvent], *, now: datetime) -> int:
    """NO_DATA 판정용 신호 총건수 — 창 무관, 기준시각 이하만 집계."""

    return sum(1 for event in events if event.kind in SIGNAL_KINDS and event.ts <= now)


def aggregate_days(
    events: list[_scan.LogEvent],
    *,
    focus_date: date,
    days: int,
    now: datetime,
) -> list[DayAgg]:
    """신호 이벤트를 KST 서비스 날짜로 그룹핑한다(날짜 오름차순).

    ``--days`` 창 밖(오래된 날)과 기준시각 이후(미래) 이벤트는 행에서 제외한다.
    """

    start_date = focus_date - timedelta(days=days - 1)
    buckets: dict[date, DayAgg] = {}
    for event in events:
        if event.kind not in SIGNAL_KINDS or event.ts > now:
            continue
        local = event.ts.astimezone(KST)
        if not start_date <= local.date() <= focus_date:
            continue
        agg = buckets.setdefault(local.date(), DayAgg(day=local.date()))
        hour_slot = agg.hours.setdefault(local.hour, {"restricted": 0, "success": 0})
        if event.kind == "restricted":
            agg.restricted += 1
            hour_slot["restricted"] += 1
            agg.triggers[event.token] += 1
            if agg.first_restricted is None or event.ts < agg.first_restricted:
                agg.first_restricted = event.ts
            if agg.last_restricted is None or event.ts > agg.last_restricted:
                agg.last_restricted = event.ts
        else:
            agg.success += 1
            hour_slot["success"] += 1
    return [buckets[key] for key in sorted(buckets)]


def is_partial_day(
    day: date,
    coverage_start: datetime | None,
    coverage_end: datetime | None,
) -> bool:
    """커버리지가 그 KST 일간을 통째 덮지 않으면(True) 경계일이다."""

    if coverage_start is None or coverage_end is None:
        return True
    day_start = datetime(day.year, day.month, day.day, tzinfo=KST)
    day_end = day_start + timedelta(days=1)
    return coverage_start > day_start or coverage_end < day_end


def load_episode_window(
    state_path: str,
    events: list[_scan.LogEvent],
    *,
    now: datetime,
) -> tuple[EpisodeWindow | None, str, str | None]:
    """상태 파일에서 에피소드 창을 복원한다. (창, 소스, 경고)를 반환.

    파일 부재·파손·경계 필드 없음은 모두 예외 대신 ``missing``으로 강등한다
    (스캐너의 관대 동작 준용 — 집계 자체가 죽지 않는다). 읽기만 한다.
    """

    try:
        state = _scan.load_state(state_path)
        entry = _scan._entry(state, _scan.STATE_KEY)
    except FileNotFoundError:
        return None, EPISODE_SOURCE_MISSING, None
    except (OSError, ValueError) as error:
        return (
            None,
            EPISODE_SOURCE_MISSING,
            f"WARN unreadable state file, episode window off: {error}",
        )
    if entry is None:
        return None, EPISODE_SOURCE_MISSING, None
    start = _scan._parse_iso(entry.get("episode_first")) or _scan._parse_iso(
        entry.get("last_restriction_ts")
    )
    if start is None:
        return None, EPISODE_SOURCE_MISSING, "WARN state entry lacks episode boundary"
    status = str(entry.get("last_status", "")) or "UNKNOWN"
    if status in _scan.CLOSED_STATUSES:
        end = _scan._parse_iso(entry.get("resolved_at"))
        if end is None:
            end = now
    else:
        end = now
    end = min(end, now)
    restricted = 0
    success = 0
    first_restricted: datetime | None = None
    last_restricted: datetime | None = None
    triggers: Counter[str] = Counter()
    for event in events:
        if event.kind not in SIGNAL_KINDS:
            continue
        if event.ts > now or not start <= event.ts <= end:
            continue
        if event.kind == "restricted":
            restricted += 1
            triggers[event.token] += 1
            if first_restricted is None or event.ts < first_restricted:
                first_restricted = event.ts
            if last_restricted is None or event.ts > last_restricted:
                last_restricted = event.ts
        else:
            success += 1
    stats = WindowStats(
        name=WINDOW_EPISODE,
        restricted=restricted,
        success=success,
        partial=False,
        first_restricted=first_restricted,
        last_restricted=last_restricted,
        triggers=tuple(sorted((token, count) for token, count in triggers.items() if count)),
    )
    recovered_at = _scan._parse_iso(entry.get("resolved_at"))
    return (
        EpisodeWindow(
            stats=stats,
            status=status,
            recovered_at=recovered_at,
            started_at=start,
        ),
        EPISODE_SOURCE_FOUND,
        None,
    )


def compute_verdict(
    *,
    daily: WindowStats | None,
    episode: WindowStats | None,
    cfg: ThresholdConfig,
) -> tuple[str, str]:
    """판정 창(포커스 일행·에피소드)으로 (verdict, reason)을 계산한다.

    우선순위: 임계 초과(WARN) > 표본 있음(미만) > 표본 부족. 창이 하나도
    없으면 ``no_focus_window``다(NO_DATA는 호출자가 신호 총건수로 먼저 갈른다).
    """

    windows = [window for window in (daily, episode) if window is not None and window.total > 0]
    if not windows:
        return VERDICT_OK, REASON_NO_FOCUS_WINDOW
    exceeded = sorted(window.name for window in windows if window.warns(cfg))
    if exceeded:
        return VERDICT_WARN, f"{REASON_THRESHOLD_EXCEEDED}:{','.join(exceeded)}"
    if any(window.total >= cfg.min_sample for window in windows):
        return VERDICT_OK, REASON_BELOW_THRESHOLD
    return VERDICT_OK, REASON_INSUFFICIENT_SAMPLE


def _trigger_line(triggers: Counter[str]) -> str | None:
    """TREND_TRIGGERS 행 — 알려진 종류 순, other 끝, 0건 제외. 제한 없으면 None."""

    parts = [
        f"{token}={triggers[token]}"
        for token in (*KNOWN_TRIGGERS, "other")
        if triggers.get(token, 0) > 0
    ]
    if not parts:
        return None
    return "TREND_TRIGGERS " + " ".join(parts)


def _day_line(agg: DayAgg, cfg: ThresholdConfig, partial: bool) -> str:
    total = agg.restricted + agg.success
    rate = agg.restricted / total * 100.0 if total else None
    ratio = rate / cfg.baseline_percent if rate is not None else None
    warns = total >= cfg.min_sample and rate is not None and rate >= cfg.warn_threshold_percent
    return (
        "TREND_DAY "
        f"date={agg.day.isoformat()} "
        f"restricted={agg.restricted} "
        f"success={agg.success} "
        f"total={total} "
        f"rate_pct={_fmt_pct(rate)} "
        f"ratio_x={_fmt_ratio(ratio)} "
        f"warn={_flag(warns)} "
        f"partial={_flag(partial)}"
    )


def _episode_is_open(episode: EpisodeWindow) -> bool:
    """에피소드가 진행 중(미복구)인지 — 복구 필드 어휘 결정의 단일 소스.

    복구 시각이 없고 상태도 닫힘(RECOVERED/STALE_CLOSED)이 아니면 진행 중으로
    본다. 알 수 없는 상태는 진행 측으로 강등한다(오독 방향 안전측).
    """

    return episode.recovered_at is None and episode.status not in _scan.CLOSED_STATUSES


def _elapsed_minutes(started_at: datetime, now: datetime) -> int:
    """에피소드 창 시작~기준시각 경과 분(내림; 시계 어긋남은 0으로 클램프)."""

    return max(0, int((now - started_at).total_seconds() // 60))


def _episode_state(episode: EpisodeWindow) -> str:
    """복구 완료(closed)인지 진행 중(open)인지 정규화한다(카드 t_dc0a3a80).

    진행 중 판정(_episode_is_open)의 단일 소스를 같은 분류로 재사용한다 —
    미확정 상태는 open 쪽으로 기운다(fail-safe).
    """

    return EPISODE_STATE_OPEN if _episode_is_open(episode) else EPISODE_STATE_CLOSED


def _episode_line(episode: EpisodeWindow, cfg: ThresholdConfig, *, now: datetime) -> str:
    stats = episode.stats
    triggers = ",".join(token for token, _count in stats.triggers) or MISSING
    # 성공 0 창은 수치 비율을 싣지 않는다(정의상 100.000% 고정 — 오인 방지).
    # 판정(warns)은 원시 비율 그대로이고 표시 자리만 마커로 대체한다.
    no_success_sample = stats.success == 0
    rate_text = MISSING if no_success_sample else _fmt_pct(stats.rate_percent)
    ratio_text = MISSING if no_success_sample else _fmt_ratio(stats.ratio(cfg))
    sample_field = f" sample={SAMPLE_NONE_ZERO_SUCCESS}" if no_success_sample else ""
    recovered_flag = "yes" if episode.recovered_at is not None else "no"
    if _episode_is_open(episode):
        # 진행 중 에피소드: recovered_at 자리표시자('-')를 내보내지 않는다 —
        # 일일 점검 보고 행에서 'RECOVERED(없음)'으로 오독됐다(카드 t_0ef714e6,
        # t_32db4c06 §4). 대신 창 개시 이후 경과 분을 싣는다.
        recovery_part = f"elapsed_min={_elapsed_minutes(episode.started_at, now)}"
    else:
        recovery_part = f"recovered_at={_fmt_iso(episode.recovered_at)}"
    return (
        "TREND_EPISODE "
        f"status={episode.status} "
        f"state={_episode_state(episode)} "
        f"first={_fmt_iso(stats.first_restricted)} "
        f"last={_fmt_iso(stats.last_restricted)} "
        f"{recovery_part} "
        f"recovered={recovered_flag} "
        f"restricted={stats.restricted} "
        f"success={stats.success} "
        f"total={stats.total} "
        f"rate_pct={rate_text} "
        f"ratio_x={ratio_text}"
        f"{sample_field} "
        f"warn={_flag(stats.warns(cfg))} "
        f"triggers={triggers}"
    )


def build_report(
    *,
    now: datetime,
    cfg: ThresholdConfig,
    parsed: _scan.ParsedLog,
    day_aggs: list[DayAgg],
    coverage: tuple[datetime | None, datetime | None],
    daily: WindowStats | None,
    episode: EpisodeWindow | None,
    episode_source: str,
    verdict: str,
    reason: str,
) -> tuple[list[str], dict[str, Any]]:
    """텍스트 라인(닫힌 계약)과 JSON 문서를 같은 판단에서 함께 만든다."""

    coverage_start, coverage_end = coverage
    focus_date = now.astimezone(KST).date()
    signals_restricted = sum(agg.restricted for agg in day_aggs)
    signals_success = sum(agg.success for agg in day_aggs)
    signals_total = signals_restricted + signals_success
    window_triggers: Counter[str] = Counter()
    first_restricted: datetime | None = None
    last_restricted: datetime | None = None
    for agg in day_aggs:
        window_triggers.update(agg.triggers)
        if agg.first_restricted is not None and (
            first_restricted is None or agg.first_restricted < first_restricted
        ):
            first_restricted = agg.first_restricted
        if agg.last_restricted is not None and (
            last_restricted is None or agg.last_restricted > last_restricted
        ):
            last_restricted = agg.last_restricted

    header = (
        "TREND "
        f"now={_fmt_iso(now)} "
        f"days={cfg.days} "
        f"baseline_pct={cfg.baseline_percent:.3f} "
        f"warn_multiplier={_fmt_multiplier(cfg.warn_multiplier)} "
        f"warn_threshold_pct={cfg.warn_threshold_percent:.3f} "
        f"min_sample={cfg.min_sample} "
        f"coverage_start={_fmt_iso(coverage_start)} "
        f"coverage_end={_fmt_iso(coverage_end)} "
        f"covered_days={len(day_aggs)} "
        f"signals={signals_total} "
        f"malformed={parsed.malformed} "
        f"ignored_text={parsed.ignored_text} "
        f"first_restricted={_fmt_iso(first_restricted)} "
        f"last_restricted={_fmt_iso(last_restricted)} "
        f"episode_source={episode_source}"
    )

    lines = [header]
    trigger_line = _trigger_line(window_triggers)
    if trigger_line is not None:
        lines.append(trigger_line)
    json_day_rows: list[dict[str, Any]] = []
    for agg in day_aggs:
        partial = is_partial_day(agg.day, coverage_start, coverage_end)
        lines.append(_day_line(agg, cfg, partial))
        total = agg.restricted + agg.success
        rate = agg.restricted / total * 100.0 if total else None
        json_day_rows.append(
            {
                "date": agg.day.isoformat(),
                "restricted": agg.restricted,
                "success": agg.success,
                "total": total,
                "rate_pct": rate,
                "ratio_x": rate / cfg.baseline_percent if rate is not None else None,
                "warn": bool(
                    total >= cfg.min_sample
                    and rate is not None
                    and rate >= cfg.warn_threshold_percent
                ),
                "partial": partial,
                "hours": {f"{hour:02d}": dict(slot) for hour, slot in sorted(agg.hours.items())},
            }
        )
    if episode is not None:
        lines.append(_episode_line(episode, cfg, now=now))
    focus_total = daily.total if daily is not None else 0
    summary = (
        "SUMMARY "
        f"focus_date={focus_date.isoformat()} "
        f"focus_total={focus_total} "
        f"focus_rate_pct={_fmt_pct(daily.rate_percent if daily else None)} "
        f"focus_ratio_x={_fmt_ratio(daily.ratio(cfg) if daily else None)} "
        f"verdict={verdict} "
        f"reason={reason}"
    )
    lines.append(summary)
    lines.append(f"VERDICT={verdict}")

    episode_json: dict[str, Any] | None = None
    if episode is not None:
        stats = episode.stats
        episode_json = {
            "status": episode.status,
            "state": _episode_state(episode),
            "first": _iso_or_none(stats.first_restricted),
            "last": _iso_or_none(stats.last_restricted),
            "recovered_at": _iso_or_none(episode.recovered_at),
            # 텍스트 모드와 같은 어휘 — 진행 중 에피소드는 elapsed_min(정수 분)을
            # 싣고 recovered_at은 None으로 둔다(카드 t_0ef714e6).
            "elapsed_min": _elapsed_minutes(episode.started_at, now)
            if _episode_is_open(episode)
            else None,
            # 텍스트 모드만 성공 0 창 수치를 마커로 대체한다 — 기계 소비자는
            # 원시 비율·카운트를 그대로 받는다(판정은 동일).
            "recovered": episode.recovered_at is not None,
            "restricted": stats.restricted,
            "success": stats.success,
            "total": stats.total,
            "rate_pct": stats.rate_percent,
            "ratio_x": stats.ratio(cfg),
            "warn": stats.warns(cfg),
            "triggers": [token for token, _count in stats.triggers],
        }
    document = {
        "trend": {
            "now": _fmt_iso(now),
            "days": cfg.days,
            "baseline_pct": cfg.baseline_percent,
            "warn_multiplier": cfg.warn_multiplier,
            "warn_threshold_pct": cfg.warn_threshold_percent,
            "min_sample": cfg.min_sample,
            "coverage": {
                "start": _iso_or_none(coverage_start),
                "end": _iso_or_none(coverage_end),
            },
            "signals": {
                "restricted": signals_restricted,
                "success": signals_success,
                "total": signals_total,
            },
            "triggers": {
                token: count for token, count in sorted(window_triggers.items()) if count > 0
            },
            "first_restricted": _iso_or_none(first_restricted),
            "last_restricted": _iso_or_none(last_restricted),
            "day_rows": json_day_rows,
            "episode": episode_json,
            "episode_source": episode_source,
            "verdict": verdict,
            "reason": reason,
            "malformed": parsed.malformed,
            "ignored_text": parsed.ignored_text,
        }
    }
    return lines, document


def _parse_now(raw: str | None) -> datetime | None:
    """기준시각 파싱. 오프셋 없으면 UTC로 간주한다(스캐너와 달리 naive 허용 모호성 제거)."""

    if raw is None:
        return datetime.now(UTC)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "코레일 조회 제한율 추이 집계(읽기 전용) — 일간 행·에피소드 창·"
            "임계 판정. 비민감 마커만 본다."
        ),
    )
    parser.add_argument("--log-file", action="append", default=[], help="읽을 파일 로그(반복)")
    parser.add_argument(
        "--docker-container", action="append", default=[], help="스캔할 컨테이너(반복)"
    )
    parser.add_argument(
        "--since-minutes",
        type=int,
        default=DEFAULT_DOCKER_SINCE_MINUTES,
        help="컨테이너 수집창(분)",
    )
    parser.add_argument("--state-file", help="감시 상태 파일(읽기 전용 — 에피소드 창 경계 조회)")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="일간 집계 창(일)")
    parser.add_argument(
        "--baseline-percent",
        type=float,
        default=DEFAULT_BASELINE_PERCENT,
        help="베이스라인 제한율(%)",
    )
    parser.add_argument(
        "--warn-multiplier",
        type=float,
        default=DEFAULT_WARN_MULTIPLIER,
        help="WARN 배율(베이스라인 대비)",
    )
    parser.add_argument(
        "--min-sample", type=int, default=DEFAULT_MIN_SAMPLE, help="최소 표본(창 합계 하한)"
    )
    parser.add_argument("--json", action="store_true", help="기계 가독 JSON 출력")
    parser.add_argument("--now", help="판정 기준 시각(KST 권장, ISO-8601)")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    command_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.days < 1:
        print("ERROR --days must be >= 1", file=sys.stderr)
        return EXIT_CONFIG
    if args.baseline_percent <= 0:
        print("ERROR --baseline-percent must be > 0", file=sys.stderr)
        return EXIT_CONFIG
    if args.warn_multiplier <= 0:
        print("ERROR --warn-multiplier must be > 0", file=sys.stderr)
        return EXIT_CONFIG
    if args.min_sample < 0:
        print("ERROR --min-sample must be >= 0", file=sys.stderr)
        return EXIT_CONFIG
    if args.since_minutes < 1:
        print("ERROR --since-minutes must be >= 1", file=sys.stderr)
        return EXIT_CONFIG
    if not args.log_file and not args.docker_container:
        print("ERROR no log source (--log-file/--docker-container)", file=sys.stderr)
        return EXIT_CONFIG
    now = _parse_now(args.now)
    if now is None:
        print(f"ERROR invalid --now: {args.now}", file=sys.stderr)
        return EXIT_CONFIG

    lines: list[str] = []
    for raw_path in args.log_file:
        try:
            content = Path(raw_path).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            print(f"ERROR unreadable log file: {error}", file=sys.stderr)
            return EXIT_SOURCE
        lines.extend(content.splitlines())
    runner = command_runner or (
        lambda argv_: subprocess.run(list(argv_), capture_output=True, text=True)
    )
    for container in args.docker_container:
        completed = runner(["docker", "logs", "--since", f"{args.since_minutes}m", container])
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip() or f"rc={completed.returncode}"
            print(f"ERROR docker logs failed for {container}: {detail}", file=sys.stderr)
            return EXIT_SOURCE
        # 어댑터 등 일부 이미지는 앱 JSON 로그를 stderr로 내보낸다 — 두 스트림을
        # 모두 병합한다(query_restriction_scan.py 선례).
        lines.extend((completed.stdout or "").splitlines())
        lines.extend((completed.stderr or "").splitlines())

    parsed = parse_log_lines(lines)
    cfg = ThresholdConfig(
        baseline_percent=args.baseline_percent,
        warn_multiplier=args.warn_multiplier,
        min_sample=args.min_sample,
        days=args.days,
    )
    focus_date = now.astimezone(KST).date()
    day_aggs = aggregate_days(parsed.events, focus_date=focus_date, days=args.days, now=now)
    coverage = coverage_range(parsed.events)

    episode: EpisodeWindow | None = None
    episode_source = EPISODE_SOURCE_OFF
    if args.state_file:
        episode, episode_source, warning = load_episode_window(
            args.state_file, parsed.events, now=now
        )
        if warning:
            print(warning, file=sys.stderr)

    daily: WindowStats | None = None
    for agg in day_aggs:
        if agg.day == focus_date:
            daily = WindowStats(
                name=WINDOW_DAILY,
                restricted=agg.restricted,
                success=agg.success,
                partial=is_partial_day(agg.day, coverage[0], coverage[1]),
                first_restricted=agg.first_restricted,
                last_restricted=agg.last_restricted,
                triggers=tuple(
                    sorted((token, count) for token, count in agg.triggers.items() if count)
                ),
            )
            break

    if signal_count(parsed.events, now=now) == 0:
        verdict, reason = VERDICT_NO_DATA, REASON_NO_SIGNAL
    else:
        verdict, reason = compute_verdict(
            daily=daily,
            episode=episode.stats if episode is not None else None,
            cfg=cfg,
        )

    report_lines, document = build_report(
        now=now,
        cfg=cfg,
        parsed=parsed,
        day_aggs=day_aggs,
        coverage=coverage,
        daily=daily,
        episode=episode,
        episode_source=episode_source,
        verdict=verdict,
        reason=reason,
    )
    if args.json:
        print(json.dumps(document, ensure_ascii=False))
    else:
        print("\n".join(report_lines))
    return EXIT_WARN if verdict == VERDICT_WARN else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
