#!/usr/bin/env python3
"""격리 컨테이너 매일 자동 예매 확인 시나리오 (C안: 미결제 예약 1건).

운영 `railwait-…`와 별도 기동된 compose.daily-check.yml 어댑터를 상대로
로그인 → 검색(공지 팝업 처리 포함) → 좌석 조회 → 미결제 예약 1건 생성 →
공식 미결제 목록에서 존재 확인 → 만료 판정까지를 한 번 수행한다.
각 단계는 닫힌 단계 코드로만 출력해 코레일 화면 변경이 어느 단계에서
잡혔는지 식별할 수 있게 한다. 결제·취소는 클릭하지 않으며 예약은 1건을
넘지 않는다. 비밀번호·로그인 전체·좌석번호 등 민감값은 마스킹해 출력한다.

만료 판정: 공식 결제기한이 예산(기본 45분) 안에 있으면 그 안에서 목록
재조회로 소멸을 확인하고, 넘으면 EXPIRY_PENDING으로 남긴 뒤 다음 날
`--mode recheck`에 목록 단계에서 기록된 표적(--train-number 등)을 줘
공식 목록 부재를 확인한다.

만료 확인 중 보호 응답·호출 제한(쿨다운)·읽기 실패·미분류 결과가 나오면
그 단계에서 닫힌 코드로 실패로 끝나고 자동 재시도하지 않는다
(docs/POLICY_AND_SAFETY.md의 보호 규칙). RUN_START에는 실제로 기동한
어댑터 이미지 참조가 함께 남는다.

exit code (닫힘):
  0  CHECK_PASS        전 단계 통과 (EXPIRY_PENDING 포함, 상세 참조)
  10 LOGIN_FAIL        11 SEARCH_FAIL      12 NO_CANDIDATE
  13 RESERVE_FAIL      14 LIST_FAIL        15 EXPIRY_FAIL
  16 RECHECK_STILL_PENDING
  20 READY_FAIL        30 CONFIG_FAIL      40 USAGE_FAIL
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, time as clock_time, timedelta, timezone

KST = timezone(timedelta(hours=9))

EXIT_PASS = 0
EXIT_LOGIN = 10
EXIT_SEARCH = 11
EXIT_NO_CANDIDATE = 12
EXIT_RESERVE = 13
EXIT_LIST = 14
EXIT_EXPIRY = 15
EXIT_RECHECK_PENDING = 16
EXIT_READY = 20
EXIT_CONFIG = 30

HTTP_TIMEOUT_BY_PATH = {
    "/v1/seat-snapshot": 650.0,
    "/v1/reserve-once": 660.0,
    "/v1/confirm-reservation": 330.0,
    "/v1/verify-login": 330.0,
    "/v1/prewarm-login": 330.0,
}
DEFAULT_HTTP_TIMEOUT = 15.0

# 좌석 조회에서 예매 대상으로 인정하는 닫힌 상태 집합. 입석 계열·대기·매진은
# 미결제 예약 생성 근거로 쓰지 않는다.
BOOKABLE_SEAT_STATUSES = frozenset({"available", "limited"})


class StageFailure(Exception):
    def __init__(self, stage: str, code: str, exit_code: int, detail: dict | None = None):
        super().__init__(f"{stage}:{code}")
        self.stage = stage
        self.code = code
        self.exit_code = exit_code
        self.detail = detail or {}


def emit(stage: str, status: str, code: str, **detail) -> None:
    event: dict = {
        "ts": datetime.now(KST).isoformat(timespec="seconds"),
        "stage": stage,
        "status": status,
        "code": code,
    }
    if detail:
        event["detail"] = detail
    print(json.dumps(event, ensure_ascii=False), flush=True)


def masked_login(login_id: str) -> str:
    return (login_id[:2] + "***") if len(login_id) > 2 else login_id[:1] + "***"


def masked_seats(seats: list) -> list:
    return [
        {"car": seat.get("car_number"), "seat": (seat.get("seat_number") or "")[:1] + "**"}
        for seat in seats
    ]


def _safe_json(raw: str) -> dict:
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {"raw": raw[:200]}


class AdapterUnreachable(Exception):
    pass


class AdapterHttpError(Exception):
    def __init__(self, status: int, payload: dict):
        self.status = status
        self.payload = payload
        super().__init__(f"http {status}")


class AdapterClient:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def get(self, path: str) -> dict:
        return self._request("GET", path)

    def post(self, path: str, body: dict) -> dict:
        return self._request("POST", path, body)

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        timeout = HTTP_TIMEOUT_BY_PATH.get(path, DEFAULT_HTTP_TIMEOUT)
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            raise AdapterHttpError(error.code, _safe_json(raw)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise AdapterUnreachable(str(getattr(error, "reason", error))[:120]) from None
        return _safe_json(raw)


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name) or ""
    value = value.strip()
    return value or default


def _clock(value: str) -> clock_time:
    return datetime.strptime(value, "%H:%M").time()


def _combine(day: date, moment: clock_time) -> datetime:
    return datetime.combine(day, moment, tzinfo=KST)


def resolve_config(args: argparse.Namespace) -> dict:
    token = _env("RAILWAIT_CHECK_TOKEN")
    login_id = _env("KORAIL_CHECK_LOGIN_ID")
    password = _env("KORAIL_CHECK_PASSWORD")
    version = _env("RAILWAIT_CHECK_CREDENTIAL_VERSION", "1")
    if len(token.encode("utf-8")) < 32:
        raise StageFailure("CONFIG", "CONFIG_MISSING_TOKEN", EXIT_CONFIG)
    if not login_id or not password:
        raise StageFailure("CONFIG", "CONFIG_MISSING_CREDENTIAL", EXIT_CONFIG)
    if not re.fullmatch(r"[0-9]+", version):
        # confirm-reservation은 세션 credential_version을 정수 문자열과 대조한다.
        raise StageFailure("CONFIG", "CONFIG_CREDENTIAL_VERSION_NOT_NUMERIC", EXIT_CONFIG)
    login_method = _env("KORAIL_CHECK_LOGIN_METHOD", "membership_number")
    if login_method not in {"membership_number", "email", "phone"}:
        raise StageFailure("CONFIG", "CONFIG_BAD_LOGIN_METHOD", EXIT_CONFIG)

    travel_value = _env("RAILWAIT_CHECK_TRAVEL_DATE") or (args.travel_date or "")
    if travel_value:
        travel_date = date.fromisoformat(travel_value)
    else:
        offset = int(_env("RAILWAIT_CHECK_TRAVEL_DATE_OFFSET_DAYS", "2"))
        travel_date = (datetime.now(KST) + timedelta(days=offset)).date()
    if travel_date < datetime.now(KST).date():
        raise StageFailure("CONFIG", "CONFIG_TRAVEL_DATE_IN_PAST", EXIT_CONFIG)

    prefer = _env("RAILWAIT_CHECK_PREFER_SEAT_CLASS", "standard")
    if prefer not in {"standard", "first"}:
        raise StageFailure("CONFIG", "CONFIG_BAD_PREFER_SEAT_CLASS", EXIT_CONFIG)
    return {
        "url": _env("RAILWAIT_CHECK_URL", "http://127.0.0.1:18001"),
        "token": token,
        "login_id": login_id,
        "password": password,
        "login_method": login_method,
        "version": version,
        "origin": _env("RAILWAIT_CHECK_ORIGIN", "서울"),
        "destination": _env("RAILWAIT_CHECK_DESTINATION", "천안아산"),
        "travel_date": travel_date,
        "departure_from": _clock(_env("RAILWAIT_CHECK_DEPARTURE_FROM", "11:00")),
        "departure_to": _clock(_env("RAILWAIT_CHECK_DEPARTURE_TO", "14:00")),
        "prefer": prefer,
        "expiry_budget_seconds": int(_env("RAILWAIT_CHECK_EXPIRY_BUDGET_SECONDS", "2700")),
        "expiry_poll_seconds": int(_env("RAILWAIT_CHECK_EXPIRY_POLL_SECONDS", "180")),
    }


def credential_body(config: dict) -> dict:
    return {
        "login_method": config["login_method"],
        "login_id": config["login_id"],
        "password": config["password"],
        "version": config["version"],
    }


def target_fields(config: dict, chosen: dict, run_id: str) -> dict:
    """confirm-reservation 표적. LIST 단계 출력을 그대로 재검증에 재사용한다."""
    return {
        "attempt_id": f"daily-check-{run_id}",
        "candidate_id": f"daily-check-{run_id}",
        "train_number": chosen["train_number"],
        "origin": config["origin"],
        "destination": config["destination"],
        "departure_at": chosen["departure"].isoformat(),
        "arrival_at": chosen["arrival"].isoformat(),
        "seat_class": chosen["seat_class"],
        "passenger_count": 1,
        "credential_version": int(config["version"]),
        "purpose": "initial",
    }


def confirm_once(client: AdapterClient, config: dict, chosen: dict, run_id: str) -> dict:
    return client.post("/v1/confirm-reservation", target_fields(config, chosen, run_id))


def stage_ready(client: AdapterClient) -> None:
    try:
        client.get("/healthz")
    except AdapterUnreachable as error:
        raise StageFailure("READY", "ADAPTER_UNREACHABLE", EXIT_READY,
                           {"error": str(error)[:120]}) from None
    deadline = time.monotonic() + 180
    last_error = "unknown"
    while time.monotonic() < deadline:
        try:
            body = client.get("/readyz")
            if body.get("status") == "ready":
                emit("READY", "ok", "ADAPTER_READY", url=client.base_url)
                return
            last_error = "not_ready"
        except AdapterUnreachable:
            last_error = "unreachable"
        except AdapterHttpError as error:
            last_error = f"http_{error.status}"
        time.sleep(5)
    raise StageFailure("READY", "ADAPTER_NOT_READY", EXIT_READY, {"last_error": last_error})


def stage_login(client: AdapterClient, config: dict) -> None:
    try:
        result = client.post("/v1/verify-login", {"credential": credential_body(config)})
    except (AdapterHttpError, AdapterUnreachable) as error:
        raise StageFailure("LOGIN", "LOGIN_TRANSPORT_FAIL", EXIT_LOGIN,
                           {"error": str(error)[:160]}) from None
    outcome = result.get("outcome")
    if outcome == "authenticated":
        emit("LOGIN", "ok", "LOGIN_OK", login=masked_login(config["login_id"]))
        return
    if outcome == "provider_blocked":
        raise StageFailure("LOGIN", "LOGIN_PROVIDER_BLOCKED", EXIT_LOGIN)
    if outcome == "failed" and result.get("failure_kind") == "provider_cooldown":
        raise StageFailure("LOGIN", "LOGIN_COOLDOWN", EXIT_LOGIN,
                           {"retry_after_seconds": result.get("retry_after_seconds"),
                            "cooldown_reason": result.get("cooldown_reason")})
    if outcome == "auth_required":
        raise StageFailure("LOGIN", "LOGIN_REJECTED", EXIT_LOGIN,
                           {"failure_kind": result.get("failure_kind")})
    raise StageFailure("LOGIN", "LOGIN_UNAVAILABLE", EXIT_LOGIN, {"outcome": str(outcome)})


def stage_search(client: AdapterClient, config: dict) -> list:
    body = {
        "origin": config["origin"],
        "destination": config["destination"],
        "travel_date": config["travel_date"].isoformat(),
        "departure_from": config["departure_from"].strftime("%H:%M"),
        "departure_to": config["departure_to"].strftime("%H:%M"),
        "passenger_count": 1,
    }
    try:
        result = client.post("/v1/seat-snapshot", body)
    except AdapterHttpError as error:
        reason = str(error.payload.get("reason") or error.payload.get("detail") or "")[:80]
        code = {
            "provider_access_restricted": "SEARCH_BLOCKED",
            "rate_limited": "SEARCH_RATE_LIMITED",
            "source_unavailable": "SEARCH_UNAVAILABLE",
        }.get(reason, "SEARCH_TRANSPORT_FAIL")
        raise StageFailure("SEARCH", code, EXIT_SEARCH,
                           {"http_status": error.status, "reason": reason}) from None
    except AdapterUnreachable as error:
        raise StageFailure("SEARCH", "SEARCH_UNAVAILABLE", EXIT_SEARCH,
                           {"error": str(error)[:120]}) from None
    trains = result.get("trains") or []
    emit("SEARCH", "ok", "SEARCH_OK", train_count=len(trains),
         source=result.get("source"), observed_at=result.get("observed_at"))
    return trains


def pick_candidate(trains: list, config: dict) -> dict:
    order = [config["prefer"]] + (["first"] if config["prefer"] == "standard" else ["standard"])
    class_to_reserve = {"standard": "general", "first": "special"}
    window_open = _combine(config["travel_date"], config["departure_from"])
    window_close = _combine(config["travel_date"], config["departure_to"])
    candidates = []
    for train in trains:
        try:
            departure = datetime.fromisoformat(train["departure_at"])
            arrival = datetime.fromisoformat(train["arrival_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (window_open <= departure < window_close and arrival > departure):
            continue
        for seat_class in order:
            status = train.get(seat_class)
            if status in BOOKABLE_SEAT_STATUSES:
                candidates.append({
                    "departure": departure,
                    "arrival": arrival,
                    "train_number": str(train["train_number"]),
                    "train_type": train.get("train_type"),
                    "seat_class": seat_class,
                    "reserve_seat_class": class_to_reserve[seat_class],
                    "seat_status": status,
                })
                break
    if not candidates:
        raise StageFailure("SEAT", "SEAT_NONE", EXIT_NO_CANDIDATE,
                           {"origin": config["origin"], "destination": config["destination"],
                            "travel_date": config["travel_date"].isoformat()})
    # 선호 등급 우선, 그다음 출발 시각 빠른 순. 만료 확인 대기 시간을 줄이려고
    # 이른 편을 고르며, 등급은 기본 standard(일반실)다.
    candidates.sort(key=lambda c: (order.index(c["seat_class"]), c["departure"]))
    chosen = candidates[0]
    emit("SEAT", "ok", "SEAT_PICKED",
         train_number=chosen["train_number"], train_type=chosen["train_type"],
         seat_class=chosen["seat_class"], seat_status=chosen["seat_status"],
         departure_at=chosen["departure"].isoformat(timespec="minutes"),
         arrival_at=chosen["arrival"].isoformat(timespec="minutes"))
    return chosen


def stage_reserve(client: AdapterClient, config: dict, chosen: dict, run_id: str) -> None:
    body = {
        "origin": config["origin"],
        "destination": config["destination"],
        "travel_date": config["travel_date"].isoformat(),
        "train_number": chosen["train_number"],
        "departure_time": chosen["departure"].strftime("%H:%M"),
        "arrival_time": chosen["arrival"].strftime("%H:%M"),
        "seat_class": chosen["reserve_seat_class"],
        "credential": credential_body(config),
    }
    if chosen.get("train_type"):
        body["train_type"] = chosen["train_type"]
    try:
        result = client.post("/v1/reserve-once", body)
    except AdapterHttpError as error:
        reason = str(error.payload.get("reason") or error.payload.get("detail") or "")[:80]
        raise StageFailure("RESERVE", "RESERVE_TRANSPORT_FAIL", EXIT_RESERVE,
                           {"http_status": error.status, "reason": reason}) from None
    except AdapterUnreachable as error:
        raise StageFailure("RESERVE", "RESERVE_UNAVAILABLE", EXIT_RESERVE,
                           {"error": str(error)[:120]}) from None
    outcome = result.get("outcome")
    detail = {
        "outcome": outcome,
        "reason": str(result.get("reason") or "")[:100],
        "seat_clicked": result.get("seat_clicked"),
        "reservation_clicked": result.get("reservation_clicked"),
        "reserved_seats": masked_seats(result.get("reserved_seats") or []),
    }
    if outcome == "payment_required":
        emit("RESERVE", "ok", "RESERVE_HELD", run_id=run_id, **detail)
        return
    code = {
        "auth_required": "RESERVE_AUTH_REQUIRED",
        "consent_required": "RESERVE_CONSENT_REQUIRED",
        "action_required": "RESERVE_ACTION_REQUIRED",
        "provider_blocked": "RESERVE_PROVIDER_BLOCKED",
        "unavailable": "RESERVE_UNAVAILABLE",
        "failed": "RESERVE_FAILED",
    }.get(str(outcome), "RESERVE_UNKNOWN_OUTCOME")
    if result.get("failure_kind") == "provider_cooldown":
        code = "RESERVE_COOLDOWN"
        detail["retry_after_seconds"] = result.get("retry_after_seconds")
    raise StageFailure("RESERVE", code, EXIT_RESERVE, detail)


def stage_list(client: AdapterClient, config: dict, chosen: dict,
               run_id: str) -> datetime | None:
    """공식 미결제 목록에서 예약 존재를 확인하고 결제기한을 반환한다."""
    attempt = 0
    while True:
        attempt += 1
        try:
            result = confirm_once(client, config, chosen, run_id)
        except AdapterHttpError as error:
            raise StageFailure("LIST", "LIST_TRANSPORT_FAIL", EXIT_LIST,
                               {"http_status": error.status,
                                "reason": str(error.payload)[:120]}) from None
        except AdapterUnreachable as error:
            raise StageFailure("LIST", "LIST_UNAVAILABLE", EXIT_LIST,
                               {"error": str(error)[:120]}) from None
        outcome = result.get("outcome")
        detail = {
            "outcome": outcome,
            "diagnostic_code": result.get("diagnostic_code"),
            "source": result.get("source"),
            "attempt": attempt,
            "target": {
                "travel_date": config["travel_date"].isoformat(),
                "train_number": chosen["train_number"],
                "seat_class": chosen["seat_class"],
            },
        }
        if outcome == "confirmed_payment_required":
            deadline = None
            deadline_raw = result.get("payment_deadline")
            if deadline_raw:
                deadline = datetime.fromisoformat(deadline_raw)
                detail["payment_deadline"] = deadline.isoformat(timespec="seconds")
            emit("LIST", "ok", "LIST_CONFIRMED", **detail)
            return deadline
        if outcome == "confirmed_paid":
            raise StageFailure("LIST", "LIST_ALREADY_PAID", EXIT_LIST, detail)
        if outcome in {"inconclusive", "auth_required"}:
            if attempt >= 2:
                code = ("LIST_INCONCLUSIVE" if outcome == "inconclusive"
                        else "LIST_AUTH_REQUIRED")
                raise StageFailure("LIST", code, EXIT_LIST, detail)
            # 세션 유실·일시 판독 실패는 1회 재로그인 뒤 다시 판독한다.
            emit("LIST", "retry", "LIST_RETRY_AFTER_RELOGIN", **detail)
            try:
                client.post("/v1/prewarm-login", {"credential": credential_body(config)})
            except (AdapterHttpError, AdapterUnreachable):
                pass
            continue
        if outcome == "not_found":
            raise StageFailure("LIST", "LIST_NOT_FOUND", EXIT_LIST, detail)
        if outcome == "provider_blocked":
            raise StageFailure("LIST", "LIST_PROVIDER_BLOCKED", EXIT_LIST, detail)
        raise StageFailure("LIST", "LIST_UNKNOWN_OUTCOME", EXIT_LIST, detail)


def _expiry_read_failure(error: AdapterHttpError) -> StageFailure:
    """목록 읽기 HTTP 실패를 닫힌 EXPIRY 코드로 번역한다.

    보호 규칙상 자동 재시도 없이 즉시 종료하는 변환만 담당한다.
    """
    payload = error.payload
    if error.status == 503 and payload.get("failure_kind") == "provider_cooldown":
        # 호출 제한(쿨다운)은 보호 규칙상 자동 재호출하지 않고 즉시 닫는다.
        return StageFailure(
            "EXPIRY",
            "EXPIRY_COOLDOWN",
            EXIT_EXPIRY,
            {"http_status": error.status, "reason": str(payload.get("reason") or "")[:80]},
        )
    return StageFailure(
        "EXPIRY",
        "EXPIRY_TRANSPORT_FAIL",
        EXIT_EXPIRY,
        {
            "http_status": error.status,
            "reason": str(payload.get("reason") or payload.get("detail") or "")[:80],
        },
    )


def stage_expiry(client: AdapterClient, config: dict, chosen: dict, run_id: str,
                 deadline: datetime | None, mode: str) -> int:
    """만료(목록 소멸)를 예산 안에서 확인한다. 초과하면 재확인 필요로 남긴다.

    보호 규칙(POLICY_AND_SAFETY): 보안문자·호출 제한·보호 응답이 나오면 확인은
    그 단계에서 닫힌 코드로 실패로 끝나고 자동 재시도를 하지 않는다. 목록 읽기
    실패(transport·쿨다운 포함)와 미분류 결과는 즉시 종료하며, 세션 유실
    가능성(inconclusive·auth_required)에만 재로그인 1회 한도를 준다(stage_list와
    같은 계약).
    """
    if mode == "recheck":
        try:
            result = confirm_once(client, config, chosen, run_id)
        except (AdapterHttpError, AdapterUnreachable) as error:
            raise StageFailure("EXPIRY", "RECHECK_READ_FAIL", EXIT_EXPIRY,
                               {"error": str(error)[:120]}) from None
        outcome = result.get("outcome")
        detail = {"outcome": outcome, "diagnostic_code": result.get("diagnostic_code")}
        if outcome == "not_found":
            emit("EXPIRY", "ok", "RECHECK_EXPIRED", **detail)
            return EXIT_PASS
        if outcome == "confirmed_payment_required":
            emit("EXPIRY", "pending", "RECHECK_STILL_HELD", **detail)
            return EXIT_RECHECK_PENDING
        emit("EXPIRY", "fail", "RECHECK_INCONCLUSIVE", **detail)
        return EXIT_EXPIRY

    poll_seconds = config["expiry_poll_seconds"]
    budget_until = time.monotonic() + config["expiry_budget_seconds"]
    relogin_used = False
    while True:
        try:
            result = confirm_once(client, config, chosen, run_id)
        except AdapterHttpError as error:
            raise _expiry_read_failure(error) from None
        except AdapterUnreachable as error:
            raise StageFailure("EXPIRY", "EXPIRY_UNAVAILABLE", EXIT_EXPIRY,
                               {"error": str(error)[:120]}) from None
        outcome = result.get("outcome")
        detail = {"outcome": outcome, "diagnostic_code": result.get("diagnostic_code")}
        if outcome == "not_found":
            emit("EXPIRY", "ok", "EXPIRED", **detail)
            return EXIT_PASS
        if outcome == "confirmed_payment_required":
            if deadline is not None and datetime.now(KST) >= deadline + timedelta(minutes=3):
                # 공식 결제기한 + 유예가 지났는데도 목록이 보류로 읽히면
                # 코레일 화면·판독 변경 신호다. 반복 클릭 없이 재확인 필요로 닫는다.
                emit("EXPIRY", "pending", "EXPIRY_PENDING_PAST_DEADLINE",
                     payment_deadline=deadline.isoformat(timespec="seconds"))
                return EXIT_PASS
            emit("EXPIRY", "waiting", "STILL_HELD", **detail)
        elif outcome in {"inconclusive", "auth_required"}:
            if relogin_used:
                code = ("EXPIRY_INCONCLUSIVE" if outcome == "inconclusive"
                        else "EXPIRY_AUTH_REQUIRED")
                raise StageFailure("EXPIRY", code, EXIT_EXPIRY, detail)
            # 세션 유실 가능성은 재로그인 1회 한도만 준다(stage_list와 동일 계약).
            relogin_used = True
            emit("EXPIRY", "retry", "EXPIRY_RETRY_AFTER_RELOGIN", **detail)
            try:
                client.post("/v1/prewarm-login", {"credential": credential_body(config)})
            except (AdapterHttpError, AdapterUnreachable):
                pass
        elif outcome == "provider_blocked":
            raise StageFailure("EXPIRY", "EXPIRY_PROVIDER_BLOCKED", EXIT_EXPIRY, detail)
        elif outcome == "confirmed_paid":
            emit("EXPIRY", "fail", "EXPIRY_UNEXPECTED_PAID", **detail)
            return EXIT_EXPIRY
        else:
            # 미분류 결과도 자동 재시도 없이 닫힌 코드로 실패로 끝낸다.
            raise StageFailure("EXPIRY", "EXPIRY_UNKNOWN_OUTCOME", EXIT_EXPIRY, detail)
        remaining = budget_until - time.monotonic()
        if remaining <= poll_seconds:
            emit("EXPIRY", "pending", "EXPIRY_PENDING",
                 payment_deadline=deadline.isoformat(timespec="seconds") if deadline else None,
                 note="예산 초과. 익일 --mode recheck로 공식 목록 부재를 확인해야 한다.")
            return EXIT_PASS
        time.sleep(min(poll_seconds, max(5.0, remaining - poll_seconds)))


def resolve_recheck_target(args: argparse.Namespace, config: dict) -> dict:
    train_number = _env("RAILWAIT_CHECK_RECHECK_TRAIN") or (args.train_number or "")
    departure_text = _env("RAILWAIT_CHECK_RECHECK_DEPARTURE") or (args.departure_at or "")
    arrival_text = _env("RAILWAIT_CHECK_RECHECK_ARRIVAL") or (args.arrival_at or "")
    seat_class = _env("RAILWAIT_CHECK_RECHECK_SEAT_CLASS") or (args.seat_class or "")
    if not (train_number and departure_text and arrival_text and seat_class):
        raise StageFailure("CONFIG", "CONFIG_RECHECK_TARGET_MISSING", EXIT_CONFIG,
                           {"note": "직전 실행 LIST_CONFIRMED의 target 값(--train-number "
                                    "--departure-at --arrival-at --seat-class)이 필요합니다."})
    if seat_class not in {"standard", "first"}:
        raise StageFailure("CONFIG", "CONFIG_RECHECK_SEAT_CLASS", EXIT_CONFIG)
    travel_date = config["travel_date"]
    return {
        "train_number": train_number,
        "departure": datetime.combine(travel_date, _clock(departure_text), tzinfo=KST),
        "arrival": datetime.combine(travel_date, _clock(arrival_text), tzinfo=KST),
        "seat_class": seat_class,
    }


def browser_image_reference() -> str:
    """RUN_START에 남기는 어댑터 이미지 참조(비밀이 아닌 태그·digest).

    래퍼가 `.env.daily-check`를 셸 환경으로 내보내므로 compose 보간과 같은
    값을 본다. 미설정 시 compose 기본값과 동일하게 로컬 빌드 태그를 적는다.
    """
    return _env("RAILWAIT_CHECK_BROWSER_IMAGE") or "rail-waitlist-korail-browser-adapter:local"


def emit_run_start(config: dict, mode: str, run_id: str) -> None:
    emit("RUN", "start", "RUN_START", mode=mode, run_id=run_id,
         route=f"{config['origin']}→{config['destination']}",
         travel_date=config["travel_date"].isoformat(),
         login=masked_login(config["login_id"]),
         image=browser_image_reference())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="격리 컨테이너 매일 자동 예매 확인")
    parser.add_argument("--mode", choices=["check", "recheck"], default="check")
    parser.add_argument("--travel-date", dest="travel_date", default=None,
                        help="YYYY-MM-DD (기본: 환경변수 또는 오늘+2)")
    parser.add_argument("--train-number", dest="train_number", default=None)
    parser.add_argument("--departure-at", dest="departure_at", default=None, help="HH:MM")
    parser.add_argument("--arrival-at", dest="arrival_at", default=None, help="HH:MM")
    parser.add_argument("--seat-class", dest="seat_class", default=None,
                        choices=["standard", "first"])
    args = parser.parse_args(argv)

    try:
        config = resolve_config(args)
    except StageFailure as failure:
        emit(failure.stage, "fail", failure.code, **failure.detail)
        return failure.exit_code
    except (ValueError, OSError) as error:
        emit("CONFIG", "fail", "CONFIG_BAD_VALUE", error=str(error)[:160])
        return EXIT_CONFIG

    if args.mode == "recheck" and not (args.travel_date or _env("RAILWAIT_CHECK_TRAVEL_DATE")):
        # 재확인 표적의 여행일은 직전 실행의 여행일이어야 한다. today+2 기본값은 오답이다.
        emit("CONFIG", "fail", "CONFIG_RECHECK_TARGET_MISSING",
             note="--travel-date(직전 실행의 여행일)가 필요합니다.")
        return EXIT_CONFIG

    client = AdapterClient(config["url"], config["token"])
    run_id = uuid.uuid4().hex[:8]
    emit_run_start(config, args.mode, run_id)
    try:
        stage_ready(client)
        stage_login(client, config)
        if args.mode == "recheck":
            # 재확인은 직전 실행이 예약한 표적을 그대로 공식 목록에서 확인한다.
            chosen = resolve_recheck_target(args, config)
            exit_code = stage_expiry(client, config, chosen, run_id, None, "recheck")
        else:
            trains = stage_search(client, config)
            chosen = pick_candidate(trains, config)
            stage_reserve(client, config, chosen, run_id)
            deadline = stage_list(client, config, chosen, run_id)
            exit_code = stage_expiry(client, config, chosen, run_id, deadline, "check")
    except StageFailure as failure:
        emit(failure.stage, "fail", failure.code, **failure.detail)
        print("CHECK_FAIL", flush=True)
        return failure.exit_code
    print("CHECK_PASS" if exit_code == EXIT_PASS else "CHECK_INCONCLUSIVE", flush=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
