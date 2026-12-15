#!/usr/bin/env python3
"""로그인 동결/이상 즉시 감지 — 운영 로그 마커 스캔 (t_787986bb 기준안).

배경:
    12/15 로그인 동결 사건은 발생 20:22(KST)부터 사용자 신고 23:26까지 미감지였다.
    일일 점검(09:00)과 매시 정체 감시 크론(435a48e9c4ee)은 '행 24시간 경과 정체'만
    판정하므로 밤사이 발생한 로그인 이상을 잡지 못한다. 이 스크립트는 기존 기준을
    바꾸지 않는 별개 신규 감지로, 분 단위로 운영 로그 마커를 스캔해 발동/무음
    판정을 낸다. 적용(크론 연결)과 운전은 리드가 owns하며, 이 스크립트는 읽기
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

룰 (기본값 — 전부 CLI로 조정):
    - SUBMISSION_FAILURE_REPEATED: 활동 윈도우(기본 15분) 내 제출 실패 관찰이
      임계(기본 2회) 이상, 그리고 마지막 복구(authenticated) 이후 것만 → 발동.
    - PREWARM_ANOMALY: 윈도우 내 나쁜 프리워밍 결과(auth_required/failed/
      provider_blocked/invalid_identifier·백엔드 오류·불가) 1건 이상, 복구 이후
      것만 → 발동.
    - SESSION_LOST_PERSISTENT: ``logged_out`` 프로브가 복구하고 나지 않은 채
      지속(기본 10분) → 발동. 관찰 창은 윈도우+지속(기본 25분)까지 거슬러 본다.

중복 방지 (상태 파일):
    에피소드 지문 = 룰별 최초 나쁜 관측 시각. 같은 에피소드는 쿨다운(기본 360분)
    내 재발동을 억제(SUPPRESSED_ONGOING)하고, 쿨다운 만료 후 재알림 1회를 허용한다.
    관측 범위 안에서 복구(authenticated)가 확인되면 상태가 사라지고 다음 나쁜
    관측은 새 에피소드로 즉시 발동한다. 크론이 놓친 실행은 재발동으로 이어질 수
    있다(조용히 넘어가는 것보다 안전).

출력 계약 (비민감 — 닫힌 토큰·횟수·시각만, 원문 로그 본문은 싣지 않는다):
    exit 0   OK           발동 없음(VERDICT=OK, 억제 줄은 남을 수 있음)
    exit 10  ANOMALY      발동 1건 이상(룰별 FIRE 줄 + VERDICT=ANOMALY)
    exit 30  CONFIG_ERROR 인수·임계값 오류
    exit 40  SOURCE_ERROR 로그 원본을 읽을 수 없음, docker 실패

사용 예 (리드 감시 크론 확장 — 컨테이너 이름은 설치별 해시를 포함하므로
`docker ps`로 확인해 주입한다):
    scripts/login_anomaly_scan.py \\
        --docker-container railwait-<hash>-korail-browser-adapter-1 \\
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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_ANOMALY = 10
EXIT_CONFIG = 30
EXIT_SOURCE = 40

RULE_SUBMISSION = "SUBMISSION_FAILURE_REPEATED"
RULE_PREWARM = "PREWARM_ANOMALY"
RULE_SESSION_LOST = "SESSION_LOST_PERSISTENT"
RULE_ORDER = (RULE_SUBMISSION, RULE_PREWARM, RULE_SESSION_LOST)

STATUS_FIRE = "FIRE"
STATUS_SUPPRESSED = "SUPPRESSED_ONGOING"
STATUS_OK = "OK"

MARKER_SUBMISSION_FAILURE = "KORAIL login submission failure observation"
MARKER_SESSION_PROBE_COMPLETED = "KORAIL login session probe completed outcome="
MARKER_LOGIN_PREWARM_COMPLETED = "KORAIL login prewarm completed outcome="
MARKER_LOGIN_PREWARM_UNAVAILABLE = "KORAIL login prewarm unavailable at stage="
MARKER_LOGIN_PREWARM_BACKEND_FAILED = (
    "KORAIL login prewarm failed with a redacted backend error"
)
MARKER_PROVIDER_PREWARM_COMPLETED = "Provider runtime prewarm completed provider="
MARKER_PROVIDER_PREWARM_PERSISTENCE_FAILED = (
    "Provider runtime prewarm persistence failed provider="
)
MARKER_PROVIDER_PREWARM_FAILED = "Provider runtime prewarm failed provider="

KIND_SUBMISSION = "submission_failure"
KIND_RECOVERY = "recovery"
KIND_PREWARM_BAD = "prewarm_bad"
KIND_PROBE_LOST = "session_probe_lost"
KIND_PROBE_OTHER = "session_probe_other"

RECOVERY_OUTCOME = "authenticated"
LOGGED_OUT_OUTCOME = "logged_out"

_OUTCOME = re.compile(r"outcome=([a-z_]+)")
_FAILURE_LAYER = re.compile(r"failure_layer=([a-z_]+)")
_STAGE = re.compile(r"stage=([a-z_]+)")


@dataclass(frozen=True)
class LogEvent:
    """파싱된 마커 라인 1건. 토큰은 닫힌 집합 값만 담는다(원문 본문 아님)."""

    ts: datetime
    kind: str
    token: str = ""
    service: str = ""


@dataclass(frozen=True)
class ScanConfig:
    window_minutes: int = 15
    submission_failure_threshold: int = 2
    logged_out_persist_minutes: int = 10
    alert_cooldown_minutes: int = 360


@dataclass(frozen=True)
class RuleVerdict:
    rule: str
    status: str
    count: int = 0
    first: datetime | None = None
    last: datetime | None = None
    detail: str = ""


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
                "now": self.now.astimezone(UTC).isoformat(),
                "events": self.events_total,
                "malformed": self.malformed_total,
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
                }
                for rule in self.rules
            ],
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

    if message.startswith(MARKER_SUBMISSION_FAILURE):
        layer = _FAILURE_LAYER.search(message)
        return KIND_SUBMISSION, layer.group(1) if layer else ""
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


def parse_log_lines(lines: Iterable[str]) -> tuple[list[LogEvent], int]:
    """JSON 라인들을 이벤트로 변환한다. 빈 줄·파손 라인은 무시 카운트에 포함."""

    events: list[LogEvent] = []
    malformed = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            malformed += 1
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            malformed += 1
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
        service = record.get("service")
        events.append(
            LogEvent(
                ts=timestamp,
                kind=classified[0] if classified else "",
                token=classified[1] if classified else "",
                service=service if isinstance(service, str) else "",
            )
        )
    events.sort(key=lambda event: event.ts)
    return events, malformed


def load_state(path: Path) -> dict[str, dict[str, str]]:
    """에피소드 상태 파일을 읽는다. 없으면 빈 상태, 깨졌으면 ValueError."""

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
        last_alert = entry.get("last_alert")
        if not isinstance(episode_first, str) or not isinstance(last_alert, str):
            raise ValueError(f"state entry for {rule} misses timestamps")
        state[rule] = {"episode_first": episode_first, "last_alert": last_alert}
    return state


def save_state(path: Path, state: dict[str, dict[str, str]]) -> None:
    """상태 파일을 원자적으로 쓴다(임시 파일 + replace)."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + "."
    )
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


def evaluate(
    events: list[LogEvent],
    *,
    now: datetime,
    config: ScanConfig,
    state: dict[str, dict[str, str]] | None,
    malformed_total: int = 0,
) -> ScanVerdict:
    """단일 스캔 판정. 상태(에피소드 지문·마지막 경고)를 반영해 중복을 억제한다."""

    act_start = now - timedelta(minutes=config.window_minutes)
    lost_start = now - timedelta(
        minutes=config.window_minutes + config.logged_out_persist_minutes
    )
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
    candidates = (
        _candidate(
            RULE_SUBMISSION,
            submissions,
            threshold=config.submission_failure_threshold,
            detail_prefix="layers",
            tokens={event.token for event in submissions if event.token},
            healed=_healed(previous.get(RULE_SUBMISSION), recovery_in_window),
        ),
        _candidate(
            RULE_PREWARM,
            prewarm_bad,
            threshold=1,
            detail_prefix="tokens",
            tokens={event.token for event in prewarm_bad if event.token},
            healed=_healed(previous.get(RULE_PREWARM), recovery_in_window),
        ),
        _candidate(
            RULE_SESSION_LOST,
            probe_lost,
            threshold=1,
            detail_prefix="persist_min",
            # 지속 임계 자체와 최초 관측 경과는 조사에 필요한 비민감 수치다.
            tokens={
                str(config.logged_out_persist_minutes),
                *(
                    f"oldest_min={int((now - probe_lost[0].ts).total_seconds() // 60)}"
                    if probe_lost
                    else ()
                ),
            },
            healed=_healed(previous.get(RULE_SESSION_LOST), recovery_after_lost),
        ),
    )

    rules: list[RuleVerdict] = []
    new_state: dict[str, dict[str, str]] = {}
    for candidate in candidates:
        verdict, entry = _apply_dedup(
            candidate, previous.get(candidate.rule), now, config
        )
        rules.append(verdict)
        if entry is not None:
            new_state[candidate.rule] = entry
    return ScanVerdict(
        now=now.astimezone(UTC),
        config=config,
        rules=tuple(rules),
        events_total=len(events),
        malformed_total=malformed_total,
        new_state=new_state,
    )


def _healed(
    previous_entry: dict[str, str] | None, recovery_ts: datetime | None
) -> bool:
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
            RuleVerdict(
                candidate.rule, STATUS_OK, candidate.count, None, None, candidate.detail
            ),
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
            "episode_first": _iso_or_none(candidate.first)
            or _iso_or_none(earliest)
            or "",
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
        f"malformed={verdict.malformed_total}"
    ]
    for rule in verdict.rules:
        if rule.status == STATUS_OK:
            continue
        lines.append(
            f"{rule.status} rule={rule.rule} count={rule.count} "
            f"first={_iso_or_none(rule.first) or '-'} last={_iso_or_none(rule.last) or '-'} "
            f"detail={rule.detail}"
        )
    fired = sum(1 for rule in verdict.rules if rule.status == STATUS_FIRE)
    suppressed = sum(1 for rule in verdict.rules if rule.status == STATUS_SUPPRESSED)
    lines.append(
        f"VERDICT={'ANOMALY' if fired else 'OK'} fired={fired} suppressed={suppressed}"
    )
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
    parser.add_argument(
        "--docker-container", action="append", default=[], metavar="NAME"
    )
    parser.add_argument("--since-minutes", type=int, default=None)
    parser.add_argument("--window-minutes", type=int, default=15)
    parser.add_argument("--submission-failure-threshold", type=int, default=2)
    parser.add_argument("--logged-out-persist-minutes", type=int, default=10)
    parser.add_argument("--alert-cooldown-minutes", type=int, default=360)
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

    lines: list[str] = []
    for file_text in args.log_file:
        path = Path(file_text)
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            print(f"ERROR unreadable log file {path}: {error}", file=sys.stderr)
            return EXIT_SOURCE
        lines.extend(content.splitlines())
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

    events, malformed = parse_log_lines(lines)
    config = ScanConfig(
        window_minutes=args.window_minutes,
        submission_failure_threshold=args.submission_failure_threshold,
        logged_out_persist_minutes=args.logged_out_persist_minutes,
        alert_cooldown_minutes=args.alert_cooldown_minutes,
    )
    state: dict[str, dict[str, str]] = {}
    if args.state_file:
        try:
            state = load_state(Path(args.state_file))
        except (OSError, ValueError) as error:
            print(
                f"WARN unreadable state file, starting empty: {error}", file=sys.stderr
            )
    verdict = evaluate(
        events, now=now, config=config, state=state, malformed_total=malformed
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
