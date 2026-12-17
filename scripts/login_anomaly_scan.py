#!/usr/bin/env python3
"""로그인 동결/이상 즉시 감지 — 운영 로그 마커 스캔 (t_787986bb 기준안).

배경:
    12/15 로그인 동결 사건은 발생 20:22(KST)부터 사용자 신고 23:26까지 미감지였다.
    일일 점검(09:00)과 매시 정체 감시 크론(435a48e9c4ee)은 '행 24시간 경과 정체'만
    판정하므로 밤사이 발생한 로그인 이상을 잡지 못한다. 이 스크립트는 기존 기준을
    바꾸지 않는 별개 신규 감지로, 분 단위로 운영 로그 마커를 스캔해 발동/무음
    판정을 낸다. --query-day는 파일에서 KST 일별 조회량과 제한 분포만 집계한다.
    크론 연결과 운영은 리드가 맡으며, 이 스크립트는 읽기
    전용이다 — 상태 파일(--state-file) 외에는 아무것도 쓰지 않는다.

마커 출처 (프로덕션 리터럴 — 기준안 문서는 docs/LOGIN_ANOMALY_DETECTION.md):
    - ``KORAIL login submission failure observation`` — korail_sidecar/pydoll/
      login_driver.py 제출 실패 관찰(INFO)
    - ``KORAIL login session probe completed outcome=`` — 같은 파일 세션 프로브
      판정(INFO). errCode 경고 라인(``session probe response``)는 같은 프로브의
      중복 관측이라 세지 않는다.
    - ``KORAIL login prewarm completed outcome=`` / ``unavailable at stage=`` /
      ``failed with a redacted backend error`` — korail_sidecar/http.py
    - ``Provider runtime prewarm completed provider=`` / ``failed`` /
      ``persistence failed`` — provider_account_management/runtime.py
    - ``Provider runtime login gate rejected/hold heartbeat/deferred`` — 같은
      파일의 로그인 게이트 홀드 근거(t_e0f58607 신설 신호 GATE_HOLD_UNOBSERVED)
    - 로그인 관찰 중단, 장기 cold/null, 조회 제한은 각각 login_driver.py,
      provider_account_management/runtime.py, search_coordinator.py에서 기록한다.

룰 (기본값):
    - LOGIN_OBSERVATION_ABORTED, COLD_SESSION_PROLONGED: 윈도우 안에서 마지막
      KORAIL 인증 이후 해당 마커가 1건 이상이면 발동한다.
    - HTTP_REPLAY_8003: 윈도우 내 해당 조회 제한 1건 이상. 로그인 성공과 별개다.
    - SUBMISSION_FAILURE_REPEATED: 활동 윈도우(기본 15분) 내 제출 실패 관찰이
      임계(기본 2회) 이상, 그리고 마지막 복구(authenticated) 이후 것만 → 발동.
    - PREWARM_ANOMALY: 윈도우 내 나쁜 프리워밍 결과(auth_required/failed/
      provider_blocked/invalid_identifier·백엔드 오류·불가) 1건 이상, 복구 이후
      것만 → 발동.
    - SESSION_LOST_PERSISTENT: ``logged_out`` 프로브가 복구하고 나지 않은 채
      지속(기본 10분) → 발동. 관찰 창은 윈도우+지속(기본 25분)까지 거슬러 본다.
    - GATE_HOLD_UNOBSERVED(t_e0f58607 신설): 로그인 게이트 홀드 근거 마커
      (``login gate rejected/hold heartbeat/deferred``)가 임계(기본 120분) 이상
      지속되고 에피소드 시작 이후 복구(authenticated) 마커가 없으면 경고 발동.
      홀드 지속 시간은 상태 파일에서 실행 간 누적한다(하트비트가 시간당 1회라
      단일 실행의 로그 창만으로는 임계를 관측할 수 없으므로). 근거가
      GATE_HOLD_STALE_MINUTES(90분) 동안 침묵하면 복구 확인 없이도 에피소드를
      닫는다(오탐 방지). 임계 0이면 비활성화. 사이트 접근 빈도는 늘리지 않는다.

중복 방지 (상태 파일):
    에피소드 지문 = 룰별 최초 나쁜 관측 시각. 같은 에피소드는 쿨다운(기본 360분)
    내 재발동을 억제(SUPPRESSED_ONGOING)하고, 쿨다운 만료 후 재알림 1회를 허용한다.
    관측 범위 안에서 복구(authenticated)가 확인되면 에피소드는 닫히고(last_status=
    RECOVERED 기록 보존), 다음 나쁜 관측은 새 에피소드로 즉시 발동한다. 크론이
    놓친 실행은 재발동으로 이어질 수 있다(조용히 넘어가는 것보다 안전).
    미발화 스캔도 열린 에피소드 기록을 보존한다(t_e0f58607, 무음 게이팅 가시화):
    항목에 last_status/last_scan/observed_count/suppressed_streak/
    gate_overlap_min 가시화 필드(모두 문자열)가 붙고, 관측 공백 후 재관측은
    소멸-재발동이 아니라 같은 에피소드의 지속(억제)으로 남는다. 게이트 홀드
    에피소드는 항목에 hold_last/hold_count/gate_tokens를 싣고 지속 시간을
    실행 간 누적한다. 구 포맷(2키) 상태 파일은 그대로 로드된다.

출력 계약 (비민감 — 닫힌 토큰·횟수·시각만, 원문 로그 본문은 싣지 않는다):
    텍스트 출력은 SCAN 줄 뒤 비정상 룰의 상태 줄(FIRE/SUPPRESSED_ONGOING),
    전 룰의 SUMMARY 줄(관측 건수·억제 사유·다음 발화 가능 창), 게이트 근거가
    있으면 GATE_HOLD 줄, VERDICT 줄을 찍는다(t_e0f58607 — 무음 런에도 사후
    복원 정보 확보). 집계 장식: JSON이 아닌 평문 라인(워커 컨테이너 플레인
    텍스트·빈 줄)은 ignored_text로, JSON이지만 로그 레코드로 쓸 수 없는 라인
    (비객체·필드 누락·잘못된 시각)은 malformed로 분리 집계한다.
    exit 0   OK           발동 없음(VERDICT=OK, 억제 줄은 남을 수 있음)
    exit 10  ANOMALY      발동 1건 이상(룰별 FIRE 줄 + VERDICT=ANOMALY)
    exit 30  CONFIG_ERROR 인수·임계값 오류
    exit 40  SOURCE_ERROR 로그 원본을 읽을 수 없음, docker 실패

사용 예 (리드 감시 크론 확장 — 컨테이너 이름은 설치별 해시를 포함하므로
`docker ps`로 확인해 주입한다):
    scripts/login_anomaly_scan.py \\
        --docker-container railwait-<hash>-korail-browser-adapter-1 \\
        --docker-container railwait-<hash>-api-1 \\
        --docker-container railwait-<hash>-worker-1 \\
        --state-file logs/login-anomaly-scan/state.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_ANOMALY = 10
EXIT_CONFIG = 30
EXIT_SOURCE = 40

RULE_SUBMISSION = "SUBMISSION_FAILURE_REPEATED"
RULE_PREWARM = "PREWARM_ANOMALY"
RULE_SESSION_LOST = "SESSION_LOST_PERSISTENT"
RULE_GATE_HOLD = "GATE_HOLD_UNOBSERVED"
RULE_OBSERVATION = "LOGIN_OBSERVATION_ABORTED"
RULE_COLD = "COLD_SESSION_PROLONGED"
RULE_REPLAY = "HTTP_REPLAY_8003"
CONTAINER_RULES = (RULE_OBSERVATION, RULE_COLD, RULE_REPLAY)
RULE_ORDER = (RULE_SUBMISSION, RULE_PREWARM, RULE_SESSION_LOST, RULE_GATE_HOLD, *CONTAINER_RULES)

STATUS_FIRE = "FIRE"
STATUS_SUPPRESSED = "SUPPRESSED_ONGOING"
STATUS_OK = "OK"
# 상태 파일 전용 가시화 상태(RuleVerdict의 status 폐쇄 집합은 바꾸지 않는다).
LAST_STATUS_RECOVERED = "RECOVERED"
LAST_STATUS_STALE = "STALE_CLOSED"
_CLOSED_STATUSES = (LAST_STATUS_RECOVERED, LAST_STATUS_STALE)

MARKER_SUBMISSION_FAILURE = "KORAIL login submission failure observation"
MARKER_SESSION_PROBE_COMPLETED = "KORAIL login session probe completed outcome="
MARKER_LOGIN_PREWARM_COMPLETED = "KORAIL login prewarm completed outcome="
MARKER_LOGIN_PREWARM_UNAVAILABLE = "KORAIL login prewarm unavailable at stage="
MARKER_LOGIN_PREWARM_BACKEND_FAILED = "KORAIL login prewarm failed with a redacted backend error"
MARKER_PROVIDER_PREWARM_COMPLETED = "Provider runtime prewarm completed provider="
MARKER_PROVIDER_PREWARM_PERSISTENCE_FAILED = "Provider runtime prewarm persistence failed provider="
MARKER_PROVIDER_PREWARM_FAILED = "Provider runtime prewarm failed provider="
# 로그인 게이트 홀드 근거 3종 — provider_account_management/runtime.py의
# 기각(상태 전환 1회)·홀드 하트비트(지속 시 시간당 ≤1회)·아이들 시도 defer 경로.
MARKER_LOGIN_GATE_REJECTED = "Provider runtime login gate rejected provider="
MARKER_LOGIN_GATE_HOLD_HEARTBEAT = "Provider runtime login gate hold heartbeat provider="
MARKER_LOGIN_GATE_DEFERRED = "Provider runtime login gate deferred provider="

KIND_SUBMISSION = "submission_failure"
KIND_RECOVERY = "recovery"
KIND_PREWARM_BAD = "prewarm_bad"
KIND_PROBE_LOST = "session_probe_lost"
KIND_PROBE_OTHER = "session_probe_other"
KIND_GATE_HOLD = "gate_hold"

RECOVERY_OUTCOME = "authenticated"
LOGGED_OUT_OUTCOME = "logged_out"

_OUTCOME = re.compile(r"outcome=([a-z_]+)")
_FAILURE_LAYER = re.compile(r"failure_layer=([a-z_]+)")
_STAGE = re.compile(r"stage=([a-z_]+)")
_GATE = re.compile(r"gate=([a-z_]+)")

# 게이트 홀드 근거가 이 분 동안 새로 없으면 에피소드를 닫는다(오탐 방지).
# 하트비트 주기가 시간당 1회(runtime의 PREWARM_HOLD_HEARTBEAT_INTERVAL_SECONDS)
# 라 1회 주기+안전 여백이다. 복구 확인 없이 근거만 마른 홀드는 지속 시간을
# 무한히 누적하지 않고 STALE_CLOSED로 종료한다 — 다음 근거는 새 에피소드로 시작.
GATE_HOLD_STALE_MINUTES = 90


@dataclass(frozen=True)
class LogEvent:
    """파싱된 마커 라인 1건. 토큰은 닫힌 집합 값만 담는다(원문 본문 아님)."""

    ts: datetime
    kind: str
    token: str = ""
    service: str = ""
    korail_recovery: bool = False


@dataclass(frozen=True)
class ScanConfig:
    window_minutes: int = 15
    submission_failure_threshold: int = 2
    logged_out_persist_minutes: int = 10
    alert_cooldown_minutes: int = 360
    gate_hold_alert_minutes: int = 120


@dataclass(frozen=True)
class RuleVerdict:
    rule: str
    status: str
    count: int = 0
    first: datetime | None = None
    last: datetime | None = None
    detail: str = ""
    # t_e0f58607 무음 요약 가시화: 사유(닫힌 토큰)·다음 발화 가능 시각·게이트 겹침 분.
    reason: str = ""
    next_fire: datetime | None = None
    gate_overlap_min: int | None = None


@dataclass(frozen=True)
class _Candidate:
    rule: str
    fired: bool
    count: int
    first: datetime | None
    last: datetime | None
    detail: str
    healed: bool


@dataclass(frozen=True)
class ScanVerdict:
    now: datetime
    config: ScanConfig
    rules: tuple[RuleVerdict, ...]
    events_total: int
    malformed_total: int
    new_state: dict[str, dict[str, str]]
    ignored_text_total: int = 0
    gate_hold: dict[str, Any] | None = None

    @property
    def fired(self) -> bool:
        return any(rule.status == STATUS_FIRE for rule in self.rules)

    def rule(self, name: str) -> RuleVerdict:
        return next(rule for rule in self.rules if rule.rule == name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan": {
                "window_minutes": self.config.window_minutes,
                "submission_threshold": self.config.submission_failure_threshold,
                "persist_minutes": self.config.logged_out_persist_minutes,
                "cooldown_minutes": self.config.alert_cooldown_minutes,
                "gate_hold_alert_minutes": self.config.gate_hold_alert_minutes,
                "now": self.now.astimezone(UTC).isoformat(),
                "events": self.events_total,
                "malformed": self.malformed_total,
                "ignored_text": self.ignored_text_total,
            },
            "verdict": "ANOMALY" if self.fired else "OK",
            "rules": [
                {
                    "rule": rule.rule,
                    "status": rule.status,
                    "count": rule.count,
                    "first": _iso_or_none(rule.first),
                    "last": _iso_or_none(rule.last),
                    "detail": rule.detail,
                    "reason": rule.reason,
                    "next_fire": _iso_or_none(rule.next_fire),
                    "gate_overlap_min": rule.gate_overlap_min,
                }
                for rule in self.rules
            ],
            "gate_hold": self.gate_hold
            or {
                "markers": 0,
                "first": None,
                "last": None,
                "oldest_min": None,
                "recovery_observed": None,
            },
        }


def _iso_or_none(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(UTC).isoformat()


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def classify(message: str) -> tuple[str, str] | None:
    """마커 라인면 (종류, 비민감 토큰)을, 무관 라면 None을 반환한다."""

    if message.startswith("KORAIL login observation window ") and (
        "result=aborted:BrowserSourceUnavailable" in message.split()
    ):
        return RULE_OBSERVATION, "BrowserSourceUnavailable"
    if message == (
        "Provider runtime cold session prolonged provider=KORAIL credential_generation=null"
    ):
        return RULE_COLD, "cold_unbound"
    if message.startswith("KORAIL 운영사 조회를 중단합니다 ") and {
        "event=provider_query_completed",
        "outcome=provider_access_restricted",
        "stage=http_replay",
        "trigger=marker_code_8003",
    }.issubset(message.split()):
        return RULE_REPLAY, "marker_code_8003"
    if message.startswith(MARKER_SUBMISSION_FAILURE):
        layer = _FAILURE_LAYER.search(message)
        return KIND_SUBMISSION, layer.group(1) if layer else ""
    if message.startswith(
        (
            MARKER_LOGIN_GATE_REJECTED,
            MARKER_LOGIN_GATE_HOLD_HEARTBEAT,
            MARKER_LOGIN_GATE_DEFERRED,
        )
    ):
        gate = _GATE.search(message)
        return KIND_GATE_HOLD, gate.group(1) if gate else ""
    if message.startswith(MARKER_PROVIDER_PREWARM_PERSISTENCE_FAILED):
        return KIND_PREWARM_BAD, "persistence_failed"
    if message.startswith(MARKER_PROVIDER_PREWARM_FAILED):
        return KIND_PREWARM_BAD, "failed"
    if message.startswith(MARKER_PROVIDER_PREWARM_COMPLETED):
        outcome = _OUTCOME.search(message)
        token = outcome.group(1) if outcome else ""
        if token == RECOVERY_OUTCOME:
            return KIND_RECOVERY, token
        return KIND_PREWARM_BAD, token or "unknown"
    if message.startswith(MARKER_SESSION_PROBE_COMPLETED):
        outcome = _OUTCOME.search(message)
        token = outcome.group(1) if outcome else ""
        if token == RECOVERY_OUTCOME:
            return KIND_RECOVERY, token
        if token == LOGGED_OUT_OUTCOME:
            return KIND_PROBE_LOST, token
        return KIND_PROBE_OTHER, token or "invalid"
    if message.startswith(MARKER_LOGIN_PREWARM_COMPLETED):
        outcome = _OUTCOME.search(message)
        token = outcome.group(1) if outcome else ""
        if token == RECOVERY_OUTCOME:
            return KIND_RECOVERY, token
        return KIND_PREWARM_BAD, token or "unknown"
    if message.startswith(MARKER_LOGIN_PREWARM_UNAVAILABLE):
        stage = _STAGE.search(message)
        return KIND_PREWARM_BAD, stage.group(1) if stage else "unavailable"
    if message.startswith(MARKER_LOGIN_PREWARM_BACKEND_FAILED):
        return KIND_PREWARM_BAD, "backend_error"
    return None


@dataclass(frozen=True)
class ParsedLog:
    """파싱 결과: 이벤트와 무시 라인의 2종 집계(t_e0f58607 장식 분리)."""

    events: list[LogEvent]
    malformed: int
    ignored_text: int


def _classify_query(message: str) -> tuple[str, str] | None:
    if not message.startswith("KORAIL 운영사 조회"):
        return None
    fields = message.split()
    if "event=provider_query_completed" not in fields:
        return None
    if "outcome=provider_access_restricted" in fields:
        trigger = next(
            (
                name
                for name in ("marker_code_8002", "marker_code_8003", "marker_macro_err1")
                if f"trigger={name}" in fields
            ),
            "other",
        )
        replay = classify(message) == (RULE_REPLAY, "marker_code_8003")
        return (RULE_REPLAY if replay else "restricted"), trigger
    if "outcome=success" in fields:
        return "success", ""
    if "outcome=rate_limited" in fields:
        return "rate_limited", ""
    return "other", ""


def _daily_query_report(parsed: ParsedLog, day: date) -> dict[str, Any]:
    kst = timezone(timedelta(hours=9))
    events = [event for event in parsed.events if event.ts.astimezone(kst).date() == day]
    triggers: dict[str, int] = {}
    for event in events:
        if event.kind in {RULE_REPLAY, "restricted"}:
            triggers[event.token] = triggers.get(event.token, 0) + 1
    return {
        "day_kst": day.isoformat(),
        "completed": len(events),
        "success": sum(event.kind == "success" for event in events),
        "rate_limited": sum(event.kind == "rate_limited" for event in events),
        "restricted": sum(triggers.values()),
        "http_replay_8003": sum(event.kind == RULE_REPLAY for event in events),
        "restriction_triggers": triggers,
        "first_utc": events[0].ts.isoformat() if events else None,
        "last_utc": events[-1].ts.isoformat() if events else None,
        "malformed": parsed.malformed,
        "ignored_text": parsed.ignored_text,
    }


def parse_log_lines(lines: Iterable[str], *, query_only: bool = False) -> ParsedLog:
    """JSON 라인들을 이벤트로 변환한다.

    집계 장식을 나눈다(t_e0f58607): 아예 JSON이 아닌 라인(워커 컨테이너 플레인
    텍스트·빈 줄·구분 불가 잘림)은 ``ignored_text``로, JSON이지만 로그 레코드로
    쓸 수 없는 라인(비객체·필드 누락·잘못된 시각)만 ``malformed``로 센다.
    운영 워커 로그의 플레인 텍스트가 malformed 장식을 키우던 문제를 막는다.
    """

    events: list[LogEvent] = []
    malformed = 0
    ignored_text = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            ignored_text += 1
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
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
        classified = classify(message) if not query_only else _classify_query(message)
        if query_only and classified is None:
            continue
        service = record.get("service")
        events.append(
            LogEvent(
                ts=timestamp,
                kind=classified[0] if classified else "",
                token=classified[1] if classified else "",
                service=service if isinstance(service, str) else "",
                korail_recovery=bool(
                    classified
                    and classified[0] == KIND_RECOVERY
                    and (
                        message.startswith("KORAIL ")
                        or "provider=korail" in message.lower().split()
                    )
                ),
            )
        )
    events.sort(key=lambda event: event.ts)
    return ParsedLog(events=events, malformed=malformed, ignored_text=ignored_text)


def load_state(path: Path) -> dict[str, dict[str, str]]:
    """에피소드 상태 파일을 읽는다. 없으면 빈 상태, 깨졌으면 ValueError.

    구 포맷({episode_first, last_alert} 2키)과 가시화 확장 필드가 붙은 신 포맷을
    모두 받는다(t_e0f58607): 문자열 값은 전부 보존하고, 마지막 알림 시각이 없는
    추적 중 에피소드는 빈 문자열로 둔다(경고 전이라 쿨다운 분기에서 자연히 제외).
    """

    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("state file must contain a JSON object")
    state: dict[str, dict[str, str]] = {}
    for rule, entry in document.items():
        if not isinstance(entry, dict):
            raise ValueError(f"state entry for {rule} must be an object")
        episode_first = entry.get("episode_first")
        last_alert = entry.get("last_alert", "")
        if not isinstance(episode_first, str):
            raise ValueError(f"state entry for {rule} misses timestamps")
        if not isinstance(last_alert, str):
            raise ValueError(f"state entry for {rule} has invalid timestamps")
        preserved = {key: value for key, value in entry.items() if isinstance(value, str)}
        preserved["episode_first"] = episode_first
        preserved["last_alert"] = last_alert
        state[rule] = preserved
    return state


def save_state(path: Path, state: dict[str, dict[str, str]]) -> None:
    """상태 파일을 원자적으로 쓴다(임시 파일 + replace)."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, sort_keys=True)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _candidate(
    rule: str,
    open_events: list[LogEvent],
    *,
    threshold: int,
    detail_prefix: str,
    tokens: set[str],
    healed: bool,
) -> _Candidate:
    fired = len(open_events) >= threshold
    ordered = sorted(tokens)
    detail = f"{detail_prefix}={','.join(ordered)}"
    return _Candidate(
        rule=rule,
        fired=fired,
        count=len(open_events),
        first=open_events[0].ts if open_events else None,
        last=open_events[-1].ts if open_events else None,
        detail=detail,
        healed=healed,
    )


def _int_field(entry: dict[str, str] | None, key: str) -> int:
    if not entry:
        return 0
    try:
        return int(entry.get(key, "") or 0)
    except ValueError:
        return 0


def _is_closed_entry(entry: dict[str, str]) -> bool:
    return entry.get("last_status") in _CLOSED_STATUSES


def _open_episodes(previous: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """중복 방지의 열린 에피소드에서 닫힌 기록(RECOVERED/STALE_CLOSED)을 제외한다."""

    return {rule: entry for rule, entry in previous.items() if not _is_closed_entry(entry)}


def _gate_span(events: list[LogEvent]) -> dict[str, Any] | None:
    """이번 관측 창의 게이트 홀드 근거 구간 요약(겹침 판정·요약 출력 전용)."""

    marks = [event for event in events if event.kind == KIND_GATE_HOLD]
    if not marks:
        return None
    first, last = marks[0].ts, marks[-1].ts
    return {
        "markers": len(marks),
        "first": first,
        "last": last,
        "recovery_observed": any(
            event.kind == KIND_RECOVERY and event.ts > first for event in events
        ),
    }


def _overlap_minutes(candidate: _Candidate, span: dict[str, Any] | None) -> int | None:
    """룰의 열린 관측 창과 게이트 근거 구간의 교차 분. 해당 없으면 None."""

    if span is None or candidate.rule == RULE_GATE_HOLD:
        return None
    if candidate.first is None or candidate.last is None:
        return None
    start = max(candidate.first, span["first"])
    end = min(candidate.last, span["last"])
    if end <= start:
        return 0
    return int((end - start).total_seconds() // 60)


@dataclass(frozen=True)
class _GateAssessment:
    candidate: _Candidate
    entry_patch: dict[str, str] | None
    force_close: str | None
    disabled: bool


def _gate_hold_assessment(
    events: list[LogEvent],
    recoveries: list[LogEvent],
    previous_raw: dict[str, str] | None,
    now: datetime,
    config: ScanConfig,
) -> _GateAssessment:
    """GATE_HOLD_UNOBSERVED 판정. 홀드 에피소드 지속은 상태를 통해 실행 간 누적된다.

    근거 중복 카운트 방지: 이전 실행의 hold_last 이후 시각의 마커만 더한다
    (크론 수집 창이 서로 겹쳐 같은 라인이 두 실행에 모두 잡히는 것을 막는다).
    """

    if config.gate_hold_alert_minutes < 1:
        return _GateAssessment(
            _Candidate(RULE_GATE_HOLD, False, 0, None, None, "disabled", False),
            None,
            None,
            True,
        )
    closed_history = previous_raw is not None and _is_closed_entry(previous_raw)
    open_entry = None if closed_history else previous_raw
    marks = [event for event in events if event.kind == KIND_GATE_HOLD]
    episode_first: datetime | None = None
    hold_last: datetime | None = None
    count = 0
    gate_tokens: set[str] = set()
    if open_entry is not None:
        episode_first = _parse_timestamp(open_entry.get("episode_first", ""))
        hold_last = _parse_timestamp(open_entry.get("hold_last", "")) or episode_first
        count = _int_field(open_entry, "hold_count")
        gate_tokens = {token for token in open_entry.get("gate_tokens", "").split(",") if token}
    if marks:
        gate_tokens |= {mark.token for mark in marks if mark.token}
    new_marks = [mark for mark in marks if hold_last is None or mark.ts > hold_last]
    if episode_first is None:
        if not marks:
            return _GateAssessment(
                _Candidate(RULE_GATE_HOLD, False, 0, None, None, "markers=0", False),
                None,
                None,
                False,
            )
        episode_first = marks[0].ts
        new_marks = marks
    # 소견 ③(t_8886f5d9): 복구 관측 여부를 스테일 분기보다 먼저 계산한다 — 근거가
    # 말라도 같은 런에서 복구가 관측됐으면 닫힘 레이블은 RECOVERED여야 한다.
    # STALE_CLOSED는 복구 확인 없는 침묵 종료 전용(문서 규칙 4 계약).
    recovered = (
        any(recovery.ts > episode_first for recovery in recoveries) if episode_first else False
    )
    if new_marks:
        hold_last = new_marks[-1].ts if hold_last is None else max(hold_last, new_marks[-1].ts)
        count += len(new_marks)
    elif (
        hold_last is not None
        and not recovered
        and now - hold_last > timedelta(minutes=GATE_HOLD_STALE_MINUTES)
    ):
        # 복구 확인 없이 근거가 말랐다: 에피소드를 닫는다(오탐 무한 누적 방지).
        elapsed = int((now - episode_first).total_seconds() // 60) if episode_first else 0
        return _GateAssessment(
            _Candidate(
                RULE_GATE_HOLD,
                False,
                count,
                episode_first,
                hold_last,
                f"gates={','.join(sorted(gate_tokens))},elapsed_min={elapsed}",
                False,
            ),
            None,
            LAST_STATUS_STALE,
            False,
        )
    elapsed_min = int((now - episode_first).total_seconds() // 60) if episode_first else 0
    detail = f"gates={','.join(sorted(gate_tokens))},elapsed_min={elapsed_min}"
    fired = (not recovered) and elapsed_min >= config.gate_hold_alert_minutes
    patch = {
        "episode_first": _iso_or_none(episode_first) or "",
        "hold_last": _iso_or_none(hold_last) or "",
        "hold_count": str(count),
        "gate_tokens": ",".join(sorted(gate_tokens)),
    }
    return _GateAssessment(
        _Candidate(
            RULE_GATE_HOLD, fired, count, episode_first, hold_last, detail, healed=recovered
        ),
        patch,
        LAST_STATUS_RECOVERED if (recovered and not fired) else None,
        False,
    )


def _decorate_verdict(
    verdict: RuleVerdict,
    candidate: _Candidate,
    previous_entry: dict[str, str] | None,
    config: ScanConfig,
    gate_span: dict[str, Any] | None,
    gate_assessment: _GateAssessment | None,
) -> RuleVerdict:
    """판정에 억제 사유·다음 발화 가능 시각·게이트 겹침을 붙인다(t_e0f58607)."""

    if gate_assessment is not None and gate_assessment.disabled:
        reason = "disabled"
    elif verdict.status == STATUS_FIRE:
        reason = "fired"
    elif verdict.status == STATUS_SUPPRESSED:
        reason = "cooldown"
    elif gate_assessment is not None and gate_assessment.force_close == LAST_STATUS_STALE:
        reason = "stale"
    elif candidate.healed:
        reason = "recovered"
    elif candidate.count == 0:
        reason = "quiet"
    elif candidate.rule == RULE_GATE_HOLD:
        reason = "tracking"
    elif candidate.rule == RULE_SESSION_LOST:
        reason = "persisting"
    else:
        reason = "below_threshold"
    next_fire: datetime | None = None
    if verdict.status == STATUS_SUPPRESSED and previous_entry is not None:
        last_alert = _parse_timestamp(previous_entry.get("last_alert", ""))
        if last_alert is not None and config.alert_cooldown_minutes >= 0:
            next_fire = last_alert + timedelta(minutes=config.alert_cooldown_minutes)
    return replace(
        verdict,
        reason=reason,
        next_fire=next_fire,
        gate_overlap_min=_overlap_minutes(candidate, gate_span),
    )


def _stamp_overlap(
    stored: dict[str, str], candidate: _Candidate, gate_span: dict[str, Any] | None
) -> None:
    if gate_span is None or candidate.rule == RULE_GATE_HOLD:
        return
    overlap = _overlap_minutes(candidate, gate_span)
    if overlap is not None:
        stored["gate_overlap_min"] = str(overlap)


def _compose_state_entry(
    candidate: _Candidate,
    verdict: RuleVerdict,
    entry: dict[str, str] | None,
    previous_raw: dict[str, str] | None,
    previous_open: dict[str, str] | None,
    now_iso: str,
    gate_span: dict[str, Any] | None,
    gate_assessment: _GateAssessment | None,
) -> dict[str, str] | None:
    """룰의 이번 실행 상태 항목을 조립한다. None이면 항목 없음(보존·신규 모두 없음)."""

    if candidate.rule == RULE_GATE_HOLD and gate_assessment is not None:
        return _compose_gate_entry(
            candidate, verdict, entry, previous_raw, gate_assessment, now_iso
        )
    if entry is not None:
        stored = dict(entry)
        streak = _int_field(previous_raw, "suppressed_streak")
        if verdict.status == STATUS_SUPPRESSED:
            stored["suppressed_streak"] = str(streak + 1)
        elif verdict.status == STATUS_FIRE:
            stored["suppressed_streak"] = "0"
        elif previous_raw is not None and "suppressed_streak" in previous_raw:
            stored["suppressed_streak"] = previous_raw["suppressed_streak"]
        stored["last_status"] = verdict.status
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        _stamp_overlap(stored, candidate, gate_span)
        return stored
    if previous_raw is not None:
        if _is_closed_entry(previous_raw):
            # 닫힌 이력 기록 — 새 에피소드가 덮을 때까지 그대로 둔다.
            return dict(previous_raw)
        # 미발화 — 기록을 보존한다(무음 게이팅 가시화, t_e0f58607).
        stored = dict(previous_raw)
        if candidate.healed and previous_open is not None:
            stored["last_status"] = LAST_STATUS_RECOVERED
            stored["resolved_at"] = now_iso
        else:
            stored["last_status"] = verdict.status
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        _stamp_overlap(stored, candidate, gate_span)
        return stored
    return None


def _compose_gate_entry(
    candidate: _Candidate,
    verdict: RuleVerdict,
    entry: dict[str, str] | None,
    previous_raw: dict[str, str] | None,
    assessment: _GateAssessment,
    now_iso: str,
) -> dict[str, str] | None:
    if assessment.disabled:
        # 신호 비활성: 기존 기록은 그대로 두고 새 기록도 만들지 않는다.
        return dict(previous_raw) if previous_raw is not None else None
    if assessment.force_close == LAST_STATUS_STALE:
        # 근거가 말라 복구를 확인하지 못한 채 에피소드를 닫는다.
        stored = dict(previous_raw) if previous_raw is not None else {}
        stored["last_status"] = LAST_STATUS_STALE
        stored["resolved_at"] = now_iso
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        return stored
    if entry is not None:
        # 발동/억제 — 중복 방지가 조립한 항목에 추적 필드를 합친다.
        stored = dict(entry)
        if assessment.entry_patch is not None:
            patch = dict(assessment.entry_patch)
            patch.pop("episode_first", None)  # 연속성 지문은 중복 방지 항목 값이 우선.
            stored.update(patch)
        streak = _int_field(previous_raw, "suppressed_streak")
        if verdict.status == STATUS_SUPPRESSED:
            stored["suppressed_streak"] = str(streak + 1)
        else:
            stored["suppressed_streak"] = "0"
        stored["last_status"] = verdict.status
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        return stored
    if assessment.force_close == LAST_STATUS_RECOVERED and previous_raw is not None:
        stored = dict(previous_raw)
        if assessment.entry_patch is not None:
            stored.update(assessment.entry_patch)
        stored["last_status"] = LAST_STATUS_RECOVERED
        stored["resolved_at"] = now_iso
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        return stored
    if assessment.entry_patch is not None:
        # 추적 시작/지속(임계 미만) — 에피소드를 보관해 실행 간 지속 시간을 누적한다.
        stored = dict(assessment.entry_patch)
        stored.setdefault("last_alert", "")
        if previous_raw is not None:
            stored["last_alert"] = previous_raw.get("last_alert", "")
        stored["last_status"] = verdict.status
        stored["last_scan"] = now_iso
        stored["observed_count"] = str(candidate.count)
        return stored
    return None


def _gate_hold_output(span: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    if span is None:
        return {
            "markers": 0,
            "first": None,
            "last": None,
            "oldest_min": None,
            "recovery_observed": None,
        }
    return {
        "markers": span["markers"],
        "first": span["first"].astimezone(UTC).isoformat(),
        "last": span["last"].astimezone(UTC).isoformat(),
        "oldest_min": int((now - span["first"]).total_seconds() // 60),
        "recovery_observed": bool(span["recovery_observed"]),
    }


def evaluate(
    events: list[LogEvent],
    *,
    now: datetime,
    config: ScanConfig,
    state: dict[str, dict[str, str]] | None,
    malformed_total: int = 0,
    ignored_text_total: int = 0,
) -> ScanVerdict:
    """단일 스캔 판정. 상태(에피소드 지문·마지막 경고)를 반영해 중복을 억제한다.

    미발화 스캔도 열린 에피소드 기록을 보존한다(t_e0f58607, 무음 게이팅 가시화):
    관측 공백 후에도 에피소드 연속성이 상태 파일에서 살펴이고, 복구 확인 시에는
    RECOVERED 닫힘 기록이 남는다. 로그인 게이트 홀드 에피소드(GATE_HOLD_UNOBSERVED)는
    상태를 통해 실행 간 지속 시간을 누적한다. 기존 3룰의 판정 의미는 불변이다.
    """

    act_start = now - timedelta(minutes=config.window_minutes)
    lost_start = now - timedelta(minutes=config.window_minutes + config.logged_out_persist_minutes)
    lost_window = [event for event in events if lost_start <= event.ts <= now]
    act_window = [event for event in events if act_start <= event.ts <= now]
    recovery_after_lost = max(
        (event.ts for event in lost_window if event.kind == KIND_RECOVERY), default=None
    )
    recovery_in_window = max(
        (event.ts for event in act_window if event.kind == KIND_RECOVERY), default=None
    )

    submissions = [
        event
        for event in events
        if act_start <= event.ts <= now
        and event.kind == KIND_SUBMISSION
        and (recovery_in_window is None or event.ts > recovery_in_window)
    ]
    prewarm_bad = [
        event
        for event in events
        if act_start <= event.ts <= now
        and event.kind == KIND_PREWARM_BAD
        and (recovery_in_window is None or event.ts > recovery_in_window)
    ]
    persist_deadline = now - timedelta(minutes=config.logged_out_persist_minutes)
    probe_lost = [
        event
        for event in events
        if lost_start <= event.ts <= persist_deadline
        and event.kind == KIND_PROBE_LOST
        and (recovery_after_lost is None or event.ts > recovery_after_lost)
    ]

    previous = state or {}
    effective_previous = _open_episodes(previous)
    candidates = [
        _candidate(
            RULE_SUBMISSION,
            submissions,
            threshold=config.submission_failure_threshold,
            detail_prefix="layers",
            tokens={event.token for event in submissions if event.token},
            healed=_healed(effective_previous.get(RULE_SUBMISSION), recovery_in_window),
        ),
        _candidate(
            RULE_PREWARM,
            prewarm_bad,
            threshold=1,
            detail_prefix="tokens",
            tokens={event.token for event in prewarm_bad if event.token},
            healed=_healed(effective_previous.get(RULE_PREWARM), recovery_in_window),
        ),
        _candidate(
            RULE_SESSION_LOST,
            probe_lost,
            threshold=1,
            detail_prefix="persist_min",
            # 지속 임계 자체와 최초 관측 경과는 조사에 필요한 비민감 수치다.
            tokens={
                str(config.logged_out_persist_minutes),
                # 조건부는 문자열 시퀀스여야 한다 — `*`가 문자열을 풀면 토큰이
                # 문자 단위로 분해돼 FIRE detail이 깨진다(라운드1 리뷰 회귀).
                *(
                    [f"oldest_min={int((now - probe_lost[0].ts).total_seconds() // 60)}"]
                    if probe_lost
                    else []
                ),
            },
            healed=_healed(effective_previous.get(RULE_SESSION_LOST), recovery_after_lost),
        ),
    ]
    gate_assessment = _gate_hold_assessment(
        events,
        [event for event in events if event.kind == KIND_RECOVERY],
        previous.get(RULE_GATE_HOLD),
        now,
        config,
    )
    candidates.append(gate_assessment.candidate)
    korail_recovery = max(
        (event.ts for event in act_window if event.korail_recovery),
        default=None,
    )
    for rule in CONTAINER_RULES:
        # A successful login cannot resolve a search restriction. Only a KORAIL
        # recovery counts for the KORAIL-specific login and cold markers.
        recovery = None if rule == RULE_REPLAY else korail_recovery
        matches = [
            event
            for event in act_window
            if event.kind == rule and (recovery is None or event.ts > recovery)
        ]
        candidate = _candidate(
            rule,
            matches,
            threshold=1,
            detail_prefix="marker",
            tokens={event.token for event in matches},
            healed=_healed(effective_previous.get(rule), recovery),
        )
        candidates.append(candidate)

    gate_span = _gate_span(events)
    now_iso = now.astimezone(UTC).isoformat()
    rules: list[RuleVerdict] = []
    new_state: dict[str, dict[str, str]] = {}
    for candidate in candidates:
        previous_open = effective_previous.get(candidate.rule)
        verdict, entry = _apply_dedup(candidate, previous_open, now, config)
        assessment = gate_assessment if candidate.rule == RULE_GATE_HOLD else None
        decorated = _decorate_verdict(
            verdict, candidate, previous_open, config, gate_span, assessment
        )
        rules.append(decorated)
        stored = _compose_state_entry(
            candidate,
            decorated,
            entry,
            previous.get(candidate.rule),
            previous_open,
            now_iso,
            gate_span,
            assessment,
        )
        if stored is not None:
            new_state[candidate.rule] = stored
    return ScanVerdict(
        now=now.astimezone(UTC),
        config=config,
        rules=tuple(rules),
        events_total=len(events),
        malformed_total=malformed_total,
        new_state=new_state,
        ignored_text_total=ignored_text_total,
        gate_hold=_gate_hold_output(gate_span, now),
    )


def _healed(previous_entry: dict[str, str] | None, recovery_ts: datetime | None) -> bool:
    """이전 에피소드 시작 이후 복구가 관측 범위에서 확인됐는지."""

    if previous_entry is None or recovery_ts is None:
        return False
    episode_first = _parse_timestamp(previous_entry["episode_first"])
    return episode_first is not None and recovery_ts > episode_first


def _apply_dedup(
    candidate: _Candidate,
    previous_entry: dict[str, str] | None,
    now: datetime,
    config: ScanConfig,
) -> tuple[RuleVerdict, dict[str, str] | None]:
    if not candidate.fired:
        return (
            RuleVerdict(candidate.rule, STATUS_OK, candidate.count, None, None, candidate.detail),
            None,
        )
    if previous_entry is None:
        entry = {
            "episode_first": _iso_or_none(candidate.first) or "",
            "last_alert": now.astimezone(UTC).isoformat(),
        }
        return (
            RuleVerdict(
                candidate.rule,
                STATUS_FIRE,
                candidate.count,
                candidate.first,
                candidate.last,
                candidate.detail,
            ),
            entry,
        )
    episode_first = _parse_timestamp(previous_entry["episode_first"])
    last_alert = _parse_timestamp(previous_entry["last_alert"])
    earliest = candidate.first
    if episode_first is not None and earliest is not None:
        earliest = min(episode_first, earliest)
    elif episode_first is not None:
        earliest = episode_first
    if candidate.healed:
        # 관측 범위 안에서 복원이 확인됨 — 새 에피소드로 즉시 발동한다.
        status = STATUS_FIRE
        entry = {
            "episode_first": _iso_or_none(candidate.first) or _iso_or_none(earliest) or "",
            "last_alert": now.astimezone(UTC).isoformat(),
        }
    elif (
        last_alert is not None
        and config.alert_cooldown_minutes >= 0
        and (now - last_alert) < timedelta(minutes=config.alert_cooldown_minutes)
    ):
        status = STATUS_SUPPRESSED
        entry = {
            "episode_first": _iso_or_none(earliest) or "",
            "last_alert": previous_entry["last_alert"],
        }
    else:
        # 쿨다운 만료 — 에피소드가 계속되는 동안 재알림 1회(지문은 최초 관측 유지).
        status = STATUS_FIRE
        entry = {
            "episode_first": _iso_or_none(earliest) or "",
            "last_alert": now.astimezone(UTC).isoformat(),
        }
    detail = candidate.detail
    if status == STATUS_SUPPRESSED:
        detail = (
            f"{candidate.detail} prev_episode_first={previous_entry['episode_first']} "
            f"last_alert={previous_entry['last_alert']}"
        )
    return (
        RuleVerdict(
            candidate.rule,
            status,
            candidate.count,
            candidate.first,
            candidate.last,
            detail,
        ),
        entry,
    )


def render_lines(verdict: ScanVerdict) -> list[str]:
    """비민감 사람 읽기 출력. 원문 로그 본문·계정 식별자는 싣지 않는다."""

    lines = [
        "SCAN "
        f"window_min={verdict.config.window_minutes} "
        f"now={verdict.now.isoformat()} "
        f"events={verdict.events_total} "
        f"malformed={verdict.malformed_total} "
        f"ignored_text={verdict.ignored_text_total}"
    ]
    for rule in verdict.rules:
        if rule.status == STATUS_OK:
            continue
        lines.append(
            f"{rule.status} rule={rule.rule} count={rule.count} "
            f"first={_iso_or_none(rule.first) or '-'} last={_iso_or_none(rule.last) or '-'} "
            f"detail={rule.detail}"
        )
    # 무음 요약(t_e0f58607): 룰별 관측 건수·억제 사유·다음 발화 가능 창을 남긴다.
    for rule in verdict.rules:
        summary = (
            f"SUMMARY rule={rule.rule} status={rule.status} observed={rule.count} "
            f"reason={rule.reason} next_fire={_iso_or_none(rule.next_fire) or '-'}"
        )
        if rule.gate_overlap_min is not None:
            summary += f" gate_overlap_min={rule.gate_overlap_min}"
        lines.append(summary)
    gate = verdict.gate_hold or {}
    if gate.get("markers"):
        lines.append(
            f"GATE_HOLD markers={gate['markers']} first={gate['first']} "
            f"last={gate['last']} oldest_min={gate['oldest_min']} "
            f"recovery_observed={'yes' if gate.get('recovery_observed') else 'no'}"
        )
    fired = sum(1 for rule in verdict.rules if rule.status == STATUS_FIRE)
    suppressed = sum(1 for rule in verdict.rules if rule.status == STATUS_SUPPRESSED)
    lines.append(f"VERDICT={'ANOMALY' if fired else 'OK'} fired={fired} suppressed={suppressed}")
    return lines


def _default_command_runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), capture_output=True, text=True)


def main(
    argv: Sequence[str] | None = None,
    *,
    command_runner: Callable[[list[str]], Any] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="login_anomaly_scan",
        description="로그인 동결/이상 즉시 감지 — 운영 로그 마커 스캔(읽기 전용)",
    )
    parser.add_argument("--log-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--docker-container", action="append", default=[], metavar="NAME")
    parser.add_argument("--since-minutes", type=int, default=None)
    parser.add_argument(
        "--query-day", metavar="YYYY-MM-DD", help="KST 일별 조회 통계 JSON (로그 파일 전용)"
    )
    parser.add_argument("--window-minutes", type=int, default=15)
    parser.add_argument("--submission-failure-threshold", type=int, default=2)
    parser.add_argument("--logged-out-persist-minutes", type=int, default=10)
    parser.add_argument("--alert-cooldown-minutes", type=int, default=360)
    parser.add_argument("--gate-hold-alert-minutes", type=int, default=120)
    parser.add_argument("--state-file", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--now", default=None)
    args = parser.parse_args(argv)
    runner = command_runner or _default_command_runner

    if (
        args.window_minutes < 1
        or args.submission_failure_threshold < 1
        or args.logged_out_persist_minutes < 1
        or args.alert_cooldown_minutes < 0
        or args.gate_hold_alert_minutes < 0
    ):
        print("ERROR invalid window/threshold/cooldown arguments", file=sys.stderr)
        return EXIT_CONFIG
    if not args.log_file and not args.docker_container:
        print(
            "ERROR no log source given (use --log-file/--docker-container)",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    now = datetime.now(UTC) if args.now is None else _parse_timestamp(args.now)
    if now is None:
        print("ERROR invalid --now timestamp", file=sys.stderr)
        return EXIT_CONFIG

    day = None
    if args.query_day is not None:
        try:
            day = date.fromisoformat(args.query_day)
        except ValueError:
            pass
        if (
            day is None
            or day.isoformat() != args.query_day
            or args.docker_container
            or args.state_file is not None
            or args.since_minutes is not None
            or args.now is not None
        ):
            print("ERROR --query-day requires YYYY-MM-DD and log files only", file=sys.stderr)
            return EXIT_CONFIG

    lines: list[str] = []
    for file_text in args.log_file:
        path = Path(file_text)
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            print(f"ERROR unreadable log file {path}: {error}", file=sys.stderr)
            return EXIT_SOURCE
        lines.extend(content.splitlines())
    if day is not None:
        report = _daily_query_report(parse_log_lines(lines, query_only=True), day)
        print(json.dumps(report, ensure_ascii=False))
        return EXIT_OK
    since_minutes = args.since_minutes
    if since_minutes is None:
        since_minutes = args.window_minutes + args.logged_out_persist_minutes + 5
    if since_minutes < 1:
        print("ERROR invalid --since-minutes", file=sys.stderr)
        return EXIT_CONFIG
    for container in args.docker_container:
        result = runner(["docker", "logs", "--since", f"{since_minutes}m", container])
        if getattr(result, "returncode", 0) != 0:
            print(f"ERROR docker logs failed for {container}", file=sys.stderr)
            return EXIT_SOURCE
        stdout = getattr(result, "stdout", "") or ""
        stderr = getattr(result, "stderr", "") or ""
        lines.extend(stdout.splitlines())
        lines.extend(stderr.splitlines())

    parsed = parse_log_lines(lines)
    config = ScanConfig(
        window_minutes=args.window_minutes,
        submission_failure_threshold=args.submission_failure_threshold,
        logged_out_persist_minutes=args.logged_out_persist_minutes,
        alert_cooldown_minutes=args.alert_cooldown_minutes,
        gate_hold_alert_minutes=args.gate_hold_alert_minutes,
    )
    state: dict[str, dict[str, str]] = {}
    if args.state_file:
        try:
            state = load_state(Path(args.state_file))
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
            save_state(Path(args.state_file), verdict.new_state)
        except OSError as error:
            print(f"WARN state file not saved: {error}", file=sys.stderr)

    if args.json:
        print(json.dumps(verdict.to_dict(), ensure_ascii=False))
    else:
        for line in render_lines(verdict):
            print(line)
    return EXIT_ANOMALY if verdict.fired else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
