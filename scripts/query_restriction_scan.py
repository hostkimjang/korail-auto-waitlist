#!/usr/bin/env python3
"""레일웨잇 코레일 조회 제한 에피소드 감시 스크립트 (카드 t_80e34039).

배경
----
코레일이 조회를 제한하면(`provider_access_restricted`) 어댑터가 조회 완료 마커를
WARNING으로 남긴다. 기존 로그인 이상 감시(`login_anomaly_scan.py`)는 이 신호를
룰 7로 일부 잡지만, 에피소드가 long-session 쿨다운(기본 360분)에 갇혀 시작 후
재보고·종결 보고가 없는 사각지대가 있었다(2026-12-21 사용자 지시: "조회 제한도
모니터링 했어야지"). 이 스크립트는 그 사각지대를 메우는 독립 스캐너다 — 로그인
감시와 신호·상태파일을 분리해 기존 발화·인계 동작을 건드리지 않는다.

에피소드 수명주기 계약(채널 보고)
--------------------------------
- 시작: 수집창 내 첫 제한 관측 → ``EPISODE_START`` 1회.
- 지속: 재보고 간격(기본 60분, 하한 30분 하드 게이트)이-flow고 **새 제한 관측이
  있을 때만** ``EPISODE_RENEW`` — 조용한 에피소드는 알리지 않는다(도배 방지).
- 복구: 마지막 제한 이후 조회 성공(``outcome=success``) 관측 → ``EPISODE_CLOSE
  status=RECOVERED`` 1회. 종결 후 새 제한은 새 에피소드로 즉시 시작한다.
- 안티플래핑: 에피소드 중 성공이 끼어들었다가 제한이 다시 관측되면(최종 관측이
  제한) 종결하지 않고 지속으로 처리한다 — 12-19 에피소드에서 성공·제한이 교차
  관측된 운영 실측이 근거다. 종결+재발동 도배를 막는다.
- 침묵 정리: 복구 미관측 채로 마지막 제한 관측이 ``stale-minutes``(기본 180분)
  를 넘으면 채널 보고 없이 상태 파일에만 ``STALE_CLOSED``로 정리한다.

마커 출처
--------
관측 소스는 브라우저 어댑터 로그 단일 소스다(12-21 실측: 제한 마커가 워커·API
로그에는 없음). 대상 라인 2종(출처: korail_sidecar/search_coordinator.py)::

    KORAIL 운영사 조회를 마쳤습니다 event=provider_query_completed
        outcome=success train_count=… provider_call_id=… elapsed_ms=…
    KORAIL 운영사 조회를 중단합니다 event=provider_query_completed
        outcome=provider_access_restricted stage=… trigger=… cooldown_seconds=…
        provider_call_id=… elapsed_ms=…

두 문구 모두 소스의 리터럴과 동일해야 한다 — 테스트 픽스처가 같은 문자열을
고정하고 있다. 시작 마커(`시작합니다`)·rate_limited·provider_unavailable·
source_unavailable 등 인접 결과는 이 스캐너의 신호가 아니다(노이즈로 집계만).

출력·상태 파일
--------------
기본 출력은 사람이 읽는 텍스트다(라인 형식은 테스트가 고정한 닫힌 계약)::

    SCAN since_min=… now=… events=… malformed=… ignored_text=…
    EPISODE_START|EPISODE_RENEW|EPISODE_CLOSE …   (발화가 있을 때만)
    SUMMARY rule=QUERY_RESTRICTION status=… observed=… reason=… next_renew=…
    VERDICT=REPORT reportable=N | VERDICT=OK

원문 로그 본문·provider_call_id 등 식별자는 싣지 않는다 — 비민감 토큰(트리거
종류·횟수·시각)만 출력한다. ``--json``이면 기계 가독 한 줄 JSON을 낸다.
발화·무음 판정은 종료코드로 내보낸다: ``0`` 무음 / ``11`` 보고 가능(에피소드
시작·재보고·복구 종결) / ``30`` 설정 오류 / ``40`` 로그 원천 오류.

상태 파일(``--state-file``, 선택)은 룰 하나의 에피소드 기억만 담는다 — 키
``QUERY_RESTRICTION`` 아래 문자열 필드(에피소드 최초/직접 관측 시각, 직전
보고 시각, 보고·관측 횟수, 트리거 집합, 상태 OPEN/RECOVERED/STALE_CLOSED,
정리 시각). 크론 수집창이 겹쳐 같은 라인이 두 실행에 잡혀도 직접 관측 시각
기준으로 중복 계산하지 않는다. 파싱 불가 라인은 무시하고 ``malformed``·
``ignored_text`` 장식으로 남긴다(원본 보존·조용한 손상 방지).

사용 예::

    python scripts/query_restriction_scan.py \
        --docker-container railwait-x-korail-browser-adapter-1 \
        --state-file logs/query-restriction-scan/state.json

매 5분 로그인 이상 감시 래퍼(`railwait-login-anomaly-cron.sh`)가 이 스크립트를
호출하는 체인으로 운영한다(래퍼: 리포 `scripts/railwait_query_restriction_watch.sh`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

RULE = "QUERY_RESTRICTION"
STATE_KEY = RULE

# 재보고 간격 하한 — 카드 계약 "최소 재보고 간격 30분 이상"의 구조적 강제.
# 값이 작아도 조용하지 않고 설정 오류(30)로 거부한다(도배 금지).
MIN_RENEW_MINUTES = 30

EXIT_OK = 0
EXIT_REPORT = 11
EXIT_CONFIG = 30
EXIT_SOURCE = 40

# 프로덕션 소스(korail_sidecar/search_coordinator.py)의 리터럴과 동일해야 한다.
_QUERY_PREFIX = "KORAIL 운영사 조회"
_COMPLETED_EVENT = "event=provider_query_completed"
_RESTRICTED_OUTCOME = "outcome=provider_access_restricted"
_SUCCESS_OUTCOME = "outcome=success"
# 알려진 트리거는 이름 그대로 싣고, 미지의 트리거는 "other"로 강등한다(닫힌 토큰).
KNOWN_TRIGGERS = ("marker_code_8002", "marker_code_8003", "marker_macro_err1")

SIGNAL_KINDS = frozenset({"restricted", "success"})
CLOSED_STATUSES = frozenset({"RECOVERED", "STALE_CLOSED"})
STATUS_OPEN = "OPEN"
STATUS_RECOVERED = "RECOVERED"
STATUS_STALE_CLOSED = "STALE_CLOSED"
STATUS_NONE = "NONE"

# SUMMARY reason 닫힌 어휘 — 테스트가 고정한다.
REASON_NO_SIGNAL = "no_signal"
REASON_STARTED = "started"
REASON_RENEWED = "renewed"
REASON_CLOSED = "closed_recovered"
REASON_WITHIN_RENEW_WINDOW = "within_renew_window"
REASON_QUIET = "quiet"
REASON_STALE_CLOSED = "stale_closed"


@dataclass(frozen=True)
class LogEvent:
    """판정에 쓰는 신호 1건. 시각은 UTC로 정규화한다."""

    ts: datetime
    kind: str  # "restricted" | "success" | ""(신호 아님)
    token: str  # 제한 트리거 이름(알려진 종류 외 "other"), 성공은 빈 문자열


@dataclass(frozen=True)
class ParsedLog:
    """로그 행 파싱 결과. 장식 카운터는 원본 손실·조용한 손상을 가시화한다."""

    events: list[LogEvent] = field(default_factory=list)
    malformed: int = 0
    ignored_text: int = 0


@dataclass(frozen=True)
class ScanConfig:
    since_minutes: int = 120
    renew_minutes: int = 60
    stale_minutes: int = 180


@dataclass(frozen=True)
class ScanVerdict:
    """한 회 실행의 결과. 렌더러·저장기가 함께 읽는 유일한 산출물이다."""

    now: datetime
    config: ScanConfig
    events_total: int
    malformed_total: int
    ignored_text_total: int
    reports: tuple[dict[str, Any], ...]
    summary: dict[str, Any]
    new_state: dict[str, dict[str, str]]

    @property
    def reportable(self) -> bool:
        return bool(self.reports)


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def classify(message: str) -> tuple[str, str] | None:
    """조회 마커 문구를 (종류, 트리거 토큰)으로 좁힌다. 신호 아니면 None.

    완전한 마커 형태(접두 + 이벤트 토큰 + 결과 토큰)만 인정한다 — 부분 일치나
    인접 결과(outcome=rate_limited/provider_unavailable/source_unavailable,
    시작 마커)는 이 스캐너의 신호가 아니다.
    """

    if not message.startswith(_QUERY_PREFIX):
        return None
    fields = message.split()
    if _COMPLETED_EVENT not in fields:
        return None
    if _RESTRICTED_OUTCOME in fields:
        for name in KNOWN_TRIGGERS:
            if f"trigger={name}" in fields:
                return "restricted", name
        return "restricted", "other"
    if _SUCCESS_OUTCOME in fields:
        return "success", ""
    return None


def parse_log_lines(lines: Iterable[str]) -> ParsedLog:
    """SafeJsonFormatter 출력 라인을 LogEvent로 바꾼다.

    한 행 = 한 레코드(JSON 객체) 계약이다. 빈 줄·비 JSON은 ``ignored_text``,
    JSON이지만 레코드로 쓸 수 없는 행(비객체·잘린 시각·비문자열 message)은
    ``malformed``로 세고 넘어간다 — 장식이 0이면 원본 손실·침묵 손상을 의심한다.
    """

    parsed_events: list[LogEvent] = []
    malformed = 0
    ignored_text = 0
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            ignored_text += 1
            continue
        if stripped[0] not in "[{":
            ignored_text += 1
            continue
        try:
            record = json.loads(stripped)
        except ValueError:
            ignored_text += 1
            continue
        if not isinstance(record, dict):
            malformed += 1
            continue
        timestamp = _parse_timestamp(record.get("timestamp"))
        message = record.get("message")
        if timestamp is None or not isinstance(message, str):
            malformed += 1
            continue
        classified = classify(message)
        kind, token = classified if classified is not None else ("", "")
        parsed_events.append(LogEvent(ts=timestamp, kind=kind, token=token))
    return ParsedLog(events=parsed_events, malformed=malformed, ignored_text=ignored_text)


def _entry(state: dict[str, Any] | None, key: str) -> dict[str, str] | None:
    if not state:
        return None
    entry = state.get(key)
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise ValueError(f"state entry for {key} must be an object")
    if not all(isinstance(value, str) for value in entry.values()):
        raise ValueError(f"state entry for {key} must have string values")
    return entry


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    return _parse_timestamp(value)


def _int_or_zero(value: object) -> int:
    try:
        return max(0, int(str(value)))
    except (TypeError, ValueError):
        return 0


def _minutes_between(start: datetime, end: datetime) -> int:
    return max(0, int((end - start).total_seconds() // 60))


def _entry_from(
    *,
    episode_first: datetime | None,
    last_event: datetime | None,
    last_restriction: datetime | None,
    last_report: datetime | None,
    reported_count: int,
    observed_count: int,
    triggers: set[str],
    status: str,
    resolved_at: datetime | None,
    now: datetime,
) -> dict[str, str]:
    """상태 파일을 위한 문자열 전용 엔트리(누락 필도는 빈 문자열로 맞춘다)."""

    def iso(moment: datetime | None) -> str:
        return moment.isoformat() if moment is not None else ""

    return {
        "episode_first": iso(episode_first),
        "last_event_ts": iso(last_event),
        "last_restriction_ts": iso(last_restriction),
        "last_report_ts": iso(last_report),
        "reported_count": str(reported_count),
        "observed_count": str(observed_count),
        "triggers": ",".join(sorted(triggers)),
        "last_status": status,
        "resolved_at": iso(resolved_at),
        "last_scan": now.isoformat(),
    }


def _start_report(candidates: list[LogEvent], triggers: set[str]) -> dict[str, Any]:
    return {
        "kind": "EPISODE_START",
        "rule": RULE,
        "count": len(candidates),
        "first": candidates[0].ts.isoformat(),
        "last": candidates[-1].ts.isoformat(),
        "triggers": sorted(triggers),
    }


def _renew_report(
    *,
    observed_count: int,
    reported_count: int,
    episode_first: datetime | None,
    last_restriction: datetime,
    now: datetime,
    triggers: set[str],
) -> dict[str, Any]:
    base = episode_first or last_restriction
    return {
        "kind": "EPISODE_RENEW",
        "rule": RULE,
        "count": observed_count,
        "reported": reported_count,
        "elapsed_min": _minutes_between(base, now),
        "last_restriction": last_restriction.isoformat(),
        "quiet_min": _minutes_between(last_restriction, now),
        "triggers": sorted(triggers),
    }


def _close_report(
    *,
    observed_count: int,
    episode_first: datetime | None,
    last_restriction: datetime,
    recovered_at: datetime,
    triggers: set[str],
) -> dict[str, Any]:
    base = episode_first or last_restriction
    return {
        "kind": "EPISODE_CLOSE",
        "rule": RULE,
        "status": STATUS_RECOVERED,
        "count": observed_count,
        "first": base.isoformat(),
        "last": last_restriction.isoformat(),
        "recovered_at": recovered_at.isoformat(),
        "duration_min": _minutes_between(base, recovered_at),
        "triggers": sorted(triggers),
    }


def evaluate(
    events: list[LogEvent],
    *,
    now: datetime,
    config: ScanConfig,
    state: dict[str, Any] | None,
    malformed_total: int = 0,
    ignored_text_total: int = 0,
) -> ScanVerdict:
    """에피소드 상태 머신을 1회 평가한다. 파일·네트워크 I/O 없다(순수 함수).

    우선순위: 복구 종결 > 침묵 정리(stale) > 재보고 > 억제. 종결이 stale보다
    앞선다 — 늦게 확인된 복구도 복구가 이기는 계약(GATE_HOLD 교훈 ③과 동형).
    """

    signals = sorted(
        (event for event in events if event.kind in SIGNAL_KINDS),
        key=lambda event: event.ts,
    )
    window = [
        event
        for event in signals
        if now - timedelta(minutes=config.since_minutes) <= event.ts <= now
    ]
    entry = _entry(state, STATE_KEY)
    status = str(entry.get("last_status", "")) if entry else ""
    is_open = entry is not None and status not in CLOSED_STATUSES

    reports: list[dict[str, Any]] = []
    new_state: dict[str, dict[str, str]] = {}

    if is_open:
        episode_first = _parse_iso(entry.get("episode_first"))
        last_event = _parse_iso(entry.get("last_event_ts"))
        last_restriction = _parse_iso(entry.get("last_restriction_ts"))
        last_report = _parse_iso(entry.get("last_report_ts"))
        reported_count = _int_or_zero(entry.get("reported_count"))
        observed_count = _int_or_zero(entry.get("observed_count"))
        triggers = {token for token in str(entry.get("triggers", "")).split(",") if token}
        resolved_at = _parse_iso(entry.get("resolved_at"))

        new_events = [event for event in window if last_event is None or event.ts > last_event]
        new_restrictions = [event for event in new_events if event.kind == "restricted"]
        new_successes = [event for event in new_events if event.kind == "success"]
        if new_events:
            newest = new_events[-1].ts
            last_event = newest if last_event is None else max(last_event, newest)
        if new_restrictions:
            newest = new_restrictions[-1].ts
            last_restriction = newest if last_restriction is None else max(last_restriction, newest)
            observed_count += len(new_restrictions)
            triggers.update(event.token for event in new_restrictions)

        # 복구: 마지막 제한 이후의 성공 관측이 있어야 닫는다(안티플래핑의 핵심 —
        # 중간 성공은 관측만 하고 에피소드를 열려 둔다).
        closing_success: datetime | None = None
        if last_restriction is not None:
            later = [event.ts for event in new_successes if event.ts > last_restriction]
            closing_success = max(later) if later else None

        if closing_success is not None and last_restriction is not None:
            reports.append(
                _close_report(
                    observed_count=observed_count,
                    episode_first=episode_first,
                    last_restriction=last_restriction,
                    recovered_at=closing_success,
                    triggers=triggers,
                )
            )
            status = STATUS_RECOVERED
            resolved_at = now
            reason = REASON_CLOSED
        elif last_restriction is not None and now - last_restriction > timedelta(
            minutes=config.stale_minutes
        ):
            # 복구 미관측 정리는 침묵이다 — 채널 보고 없음, 상태 파일에만 남긴다.
            status = STATUS_STALE_CLOSED
            resolved_at = now
            reason = REASON_STALE_CLOSED
        elif (
            new_restrictions
            and last_restriction is not None
            and last_report is not None
            and now - last_report >= timedelta(minutes=config.renew_minutes)
        ):
            reported_count += 1
            last_report = now
            reports.append(
                _renew_report(
                    observed_count=observed_count,
                    reported_count=reported_count,
                    episode_first=episode_first,
                    last_restriction=last_restriction,
                    now=now,
                    triggers=triggers,
                )
            )
            reason = REASON_RENEWED
        elif new_restrictions:
            reason = REASON_WITHIN_RENEW_WINDOW
        else:
            reason = REASON_QUIET

        if episode_first is None:
            # 구식·손상 엔트리 방어: 이번 실행의 최신 관측으로 에피소드 최초 시각을 보정한다.
            episode_first = last_restriction
        new_state[STATE_KEY] = _entry_from(
            episode_first=episode_first,
            last_event=last_event,
            last_restriction=last_restriction,
            last_report=last_report,
            reported_count=reported_count,
            observed_count=observed_count,
            triggers=triggers,
            status=status,
            resolved_at=resolved_at,
            now=now,
        )
        status_after = status if status in CLOSED_STATUSES else STATUS_OPEN
        observed_after = observed_count
        next_renew = (
            (last_report + timedelta(minutes=config.renew_minutes)).isoformat()
            if status_after == STATUS_OPEN and last_report is not None
            else None
        )
    else:
        # 열린 에피소드 없음 — 수집창의 제한 관측으로 시작할 수 있다.
        # 이미 닫힌 기록이 있으면 그 정리 이후의 관측만 새 에피소드로 친다
        # (크론 창 겹침 재발동·쿨다운 재발동 방지).
        cutoff = _parse_iso(entry.get("resolved_at")) if entry else None
        candidates = [
            event
            for event in window
            if event.kind == "restricted" and (cutoff is None or event.ts > cutoff)
        ]
        if candidates:
            triggers = {event.token for event in candidates}
            reports.append(_start_report(candidates, triggers))
            new_state[STATE_KEY] = _entry_from(
                episode_first=candidates[0].ts,
                last_event=candidates[-1].ts,
                last_restriction=candidates[-1].ts,
                last_report=now,
                reported_count=1,
                observed_count=len(candidates),
                triggers=triggers,
                status=STATUS_OPEN,
                resolved_at=None,
                now=now,
            )
            reason = REASON_STARTED
            status_after = STATUS_OPEN
            observed_after = len(candidates)
            next_renew = (now + timedelta(minutes=config.renew_minutes)).isoformat()
        else:
            reason = REASON_NO_SIGNAL
            status_after = status if status in CLOSED_STATUSES else STATUS_NONE
            observed_after = _int_or_zero(entry.get("observed_count")) if entry else 0
            next_renew = None
            if entry is not None:
                # 닫힌 기록은 보존한다(포렌식·재발동 기준 시각). last_scan만 갱신.
                preserved = dict(entry)
                preserved["last_scan"] = now.isoformat()
                new_state[STATE_KEY] = preserved

    summary = {
        "rule": RULE,
        "status": status_after,
        "observed": observed_after,
        "reason": reason,
        "next_renew": next_renew,
    }
    return ScanVerdict(
        now=now,
        config=config,
        events_total=len(events),
        malformed_total=malformed_total,
        ignored_text_total=ignored_text_total,
        reports=tuple(reports),
        summary=summary,
        new_state=new_state,
    )


def _render_report(report: dict[str, Any]) -> str:
    kind = str(report["kind"])
    parts = [kind, f"rule={RULE}"]
    if kind == "EPISODE_START":
        parts += [
            f"count={report['count']}",
            f"first={report['first']}",
            f"last={report['last']}",
            f"triggers={','.join(report['triggers'])}",
        ]
    elif kind == "EPISODE_RENEW":
        parts += [
            f"count={report['count']}",
            f"reported={report['reported']}",
            f"elapsed_min={report['elapsed_min']}",
            f"last_restriction={report['last_restriction']}",
            f"quiet_min={report['quiet_min']}",
            f"triggers={','.join(report['triggers'])}",
        ]
    elif kind == "EPISODE_CLOSE":
        parts += [
            f"status={report['status']}",
            f"count={report['count']}",
            f"first={report['first']}",
            f"last={report['last']}",
            f"recovered_at={report['recovered_at']}",
            f"duration_min={report['duration_min']}",
            f"triggers={','.join(report['triggers'])}",
        ]
    else:  # pragma: no cover - 방어: 알 수 없는 보고 종류는 조용하지 않는다
        parts.append(f"detail={json.dumps(report, ensure_ascii=False, sort_keys=True)}")
    return " ".join(parts)


def render_lines(verdict: ScanVerdict) -> list[str]:
    """채널게시용 텍스트 라인(닫힌 계약). 비민감 토큰만 싣는다."""

    lines = [
        "SCAN "
        f"since_min={verdict.config.since_minutes} "
        f"now={verdict.now.isoformat()} "
        f"events={verdict.events_total} "
        f"malformed={verdict.malformed_total} "
        f"ignored_text={verdict.ignored_text_total}"
    ]
    lines.extend(_render_report(report) for report in verdict.reports)
    summary = verdict.summary
    lines.append(
        "SUMMARY "
        f"rule={summary['rule']} "
        f"status={summary['status']} "
        f"observed={summary['observed']} "
        f"reason={summary['reason']} "
        f"next_renew={summary['next_renew'] or '-'}"
    )
    if verdict.reportable:
        lines.append(f"VERDICT=REPORT reportable={len(verdict.reports)}")
    else:
        lines.append("VERDICT=OK")
    return lines


def build_document(verdict: ScanVerdict) -> dict[str, Any]:
    """``--json`` 출력 문서. 텍스트 렌더와 같은 판단을 기계 가독으로 싣는다."""

    return {
        "scan": {
            "since_minutes": verdict.config.since_minutes,
            "renew_minutes": verdict.config.renew_minutes,
            "stale_minutes": verdict.config.stale_minutes,
            "now": verdict.now.isoformat(),
            "events": verdict.events_total,
            "malformed": verdict.malformed_total,
            "ignored_text": verdict.ignored_text_total,
        },
        "verdict": "REPORT" if verdict.reportable else "OK",
        "reportable": len(verdict.reports),
        "reports": [dict(report) for report in verdict.reports],
        "summary": dict(verdict.summary),
    }


def load_state(path: str | Path) -> dict[str, Any]:
    """상태 파일을 읽는다. 없으면 빈 상태, 형식 오류는 호출자가 경고 후 비운다."""

    file_path = Path(path)
    try:
        raw = file_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("state file must contain a JSON object")
    return document


def save_state(path: str | Path, state: dict[str, Any]) -> None:
    """임시 파일+교체로 원자적으로 저장한다(실행 중 읽기와 경합해도 안전)."""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=file_path.parent,
        prefix=f".{file_path.name}.",
        suffix=".tmp",
        delete=False,
    )
    try:
        with handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
        Path(handle.name).replace(file_path)
    except BaseException:
        try:
            Path(handle.name).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _parse_now(raw: str | None) -> datetime | None:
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
        return parsed.replace(tzinfo=UTC)
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="코레일 조회 제한 에피소드 감시(시작/재보고/복구 종결) — 비민감 마커만 본다.",
    )
    parser.add_argument("--log-file", action="append", default=[], help="읽을 파일 로그(반복)")
    parser.add_argument(
        "--docker-container", action="append", default=[], help="스캔할 컨테이너(반복)"
    )
    parser.add_argument("--since-minutes", type=int, default=120, help="최근 수집창(분)")
    parser.add_argument(
        "--renew-minutes",
        type=int,
        default=60,
        help=f"재보고 최소 간격(분, 하한 {MIN_RENEW_MINUTES})",
    )
    parser.add_argument("--stale-minutes", type=int, default=180, help="침묵 정리 임계(분)")
    parser.add_argument("--state-file", help="에피소드 상태 파일(없으면 매 실행 독립 판단)")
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
    if args.since_minutes < 1:
        print("ERROR --since-minutes must be >= 1", file=sys.stderr)
        return EXIT_CONFIG
    if args.renew_minutes < MIN_RENEW_MINUTES:
        print(
            f"ERROR --renew-minutes must be >= {MIN_RENEW_MINUTES} "
            "(도배 방지 하한 — 카드 t_80e34039 계약)",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    if args.stale_minutes < 1:
        print("ERROR --stale-minutes must be >= 1", file=sys.stderr)
        return EXIT_CONFIG
    if not args.log_file and not args.docker_container:
        print("ERROR no log source (--log-file/--docker-container)", file=sys.stderr)
        return EXIT_CONFIG
    now = _parse_now(args.now)
    if now is None:
        print(f"ERROR invalid --now: {args.now}", file=sys.stderr)
        return EXIT_CONFIG

    lines: list[str] = []
    try:
        for raw_path in args.log_file:
            lines.extend(Path(raw_path).read_text(encoding="utf-8").splitlines())
    except OSError as error:
        print(f"ERROR unreadable log file: {error}", file=sys.stderr)
        return EXIT_SOURCE
    runner = command_runner or (
        lambda argv_: subprocess.run(list(argv_), capture_output=True, text=True)
    )
    for container in args.docker_container:
        completed = runner(["docker", "logs", "--since", f"{args.since_minutes}m", container])
        if completed.returncode != 0:
            detail = completed.stderr.strip() or f"rc={completed.returncode}"
            print(f"ERROR docker logs failed for {container}: {detail}", file=sys.stderr)
            return EXIT_SOURCE
        # 어댑터 등 일부 이미지는 앱 JSON 로그를 stderr로 내보낸다 — 어느 스트림에
        # 있든 행을 놓치지 않게 두 스트림을 모두 병합한다(login_anomaly_scan.py 선례).
        lines.extend((completed.stdout or "").splitlines())
        lines.extend((completed.stderr or "").splitlines())

    parsed = parse_log_lines(lines)
    config = ScanConfig(
        since_minutes=args.since_minutes,
        renew_minutes=args.renew_minutes,
        stale_minutes=args.stale_minutes,
    )
    state: dict[str, Any] = {}
    if args.state_file:
        try:
            state = load_state(args.state_file)
        except (OSError, ValueError) as error:
            print(f"WARN unreadable state file, starting empty: {error}", file=sys.stderr)
    verdict = evaluate(
        parsed.events,
        now=now,
        config=config,
        state=state,
        malformed_total=parsed.malformed,
        ignored_text_total=parsed.ignored_text,
    )
    if args.state_file and verdict.new_state != state:
        try:
            save_state(args.state_file, verdict.new_state)
        except OSError as error:
            # 저장 실패가 감시 자체를 죽이지 않게 한다 — 다음 실행이 다시 쌓는다.
            print(f"WARN state file not saved: {error}", file=sys.stderr)

    if args.json:
        print(json.dumps(build_document(verdict), ensure_ascii=False))
    else:
        print("\n".join(render_lines(verdict)))
    return EXIT_REPORT if verdict.reportable else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
