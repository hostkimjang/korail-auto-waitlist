#!/usr/bin/env python3
"""t_8c2a7283 B2 — 운영 프로필 볼륨 읽기 전용 스냅샷 진단 (볼륨 모드).

해부 보고서(t_b10d1ab6) §2.1D 저장소 키 인벤토리 전 키 + 번들 상수 테이블
(@51600-52200) 추가분을 대상으로 디스크 레벨 존재·구조·나이 증거를 수집한다.
값 원문(쿠키 값·스토리지 값)은 출력하지 않고 키 이름·구조 힌트·나이·개수만
기록한다. sid 나이는 base36 ms 해석 가능 토큰의 파생 나이일 분포만.

정정 반영: validateSessionId 유효창은 번들 원문 상수 15768e7 ms(=1,825일)·
864e5 ms(=1일)이다(@176384). 선행 카드 t_8b6d3cfb 방식 B 스크립트가 쓴
182.5일은 환산 오류(10배)이며 이 스크립트는 정정 값을 쓴다.

실행: 일회성 컨테이너, 볼륨은 :ro 마운트(/src), 네트워크 없음.
출력: stdout JSON 1건(호스트에서 리다이렉트 수집).
"""

import datetime as dt
import json
import os
import re
import sqlite3
import sys

SRC = os.environ.get("B2_SRC", "/src")
NOW = dt.datetime.now(dt.timezone.utc)
# Chrome epoch: 1601-01-01 UTC, microsecond 단위
CHROME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)

# 해부 보고서 §2.1D 행위 검사 표 전 키 (report_t_b10d1ab6.md :107-116)
INVENTORY_KEYS_D = [
    "BM-clickRate",
    "BM-clickRateSummary",
    "BM-clickTimes",
    "BM-lastClickTime",
    "bm_scraping_nav_history",
    "bm_scraping_prev_interaction",
    "bm-captcha",
    "bm_cap_ok",
    "BM-session-id",
    "bm_sid",
    "spf_sid_key",
    "BM-login-id",
    "BM-pending-post",
    "BM-sp-current",
    "BM-screen-urls",
    "nnbk_state",
]
# 번들 상수 테이블에서 추가 발견된 저장소 계열 키 (§2.1D 표에는 없으나
# 동일 에이전트가 선언·사용하는 키 — 위생 인벤토리에 포함)
INVENTORY_KEYS_BUNDLE_EXTRA = [
    "BM-agent-config",
    "BM-devtools-whitelist",
    "developer-tools",
    "BM-cookie-initialized",
    "x-botmanager-location",
    "BM-browser-agent-1.9.1",
]
# 2차 관찰(범위 외 — §2.2 DynaPath/지속 식별자 계열, 보고서 :219 인용):
# 접두 프리브만 수행하고 건수는 기록하되 키 나열은 제한한다.
PREFIX_PROBES = ["_dt", "dp_", "HOLIDAY"]

INVENTORY_ALL = INVENTORY_KEYS_D + INVENTORY_KEYS_BUNDLE_EXTRA

# 정정된 유효창 — 번들 원문: n < a-15768e7 || n > a+864e5 → 위반 (@176384)
SID_WINDOW_BACK_MS = 15768e7  # 1,825일
SID_WINDOW_FWD_MS = 864e5  # 1일
SID_WINDOW_BACK_DAYS = SID_WINDOW_BACK_MS / 86400000.0
SID_WINDOW_FWD_DAYS = SID_WINDOW_FWD_MS / 86400000.0

_ASCII_RUN = re.compile(rb"[\x20-\x7e]{4,}")
_B36_RE = re.compile("^[0-9a-z]{6,40}$")


def _chrome_ts_to_age_days(micros: int) -> float | None:
    if not micros:
        return None
    try:
        when = CHROME_EPOCH + dt.timedelta(microseconds=micros)
    except (OverflowError, ValueError):
        return None
    return round((NOW - when).total_seconds() / 86400.0, 2)


def _mtime_age_days(path: str) -> float | None:
    try:
        ts = os.path.getmtime(path)
        seconds = (NOW - dt.datetime.fromtimestamp(ts, dt.timezone.utc)).total_seconds()
        return round(seconds / 86400.0, 2)
    except OSError:
        return None


def inspect_cookies() -> dict:
    """쿠키 메타데이터만 — 값 원문·값 바이트 수 제외, 나이·플래그·이름만."""
    db_path = os.path.join(SRC, "Default", "Cookies")
    out: dict = {"path_exists": os.path.exists(db_path)}
    if not out["path_exists"]:
        return out
    out["size_bytes"] = os.path.getsize(db_path)
    out["mtime_age_days"] = _mtime_age_days(db_path)
    uri = "file:" + db_path + "?mode=ro&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        out["error"] = f"{type(exc).__name__}: opening immutable failed"
        return out
    try:
        cur = con.cursor()
        cols = [r[1] for r in cur.execute("PRAGMA table_info(cookies)").fetchall()]
        want = [
            "host_key", "name", "path", "expires_utc", "last_access_utc",
            "creation_utc", "is_secure", "is_httponly", "is_persistent",
            "source_scheme", "has_expires",
        ]
        have = [c for c in want if c in cols]
        sel = ", ".join(have)
        rows = cur.execute(f"SELECT {sel} FROM cookies").fetchall()
        recs = []
        for row in rows:
            rec = dict(zip(have, row))
            for ts_col in ("expires_utc", "last_access_utc", "creation_utc"):
                if ts_col in rec:
                    rec[ts_col + "_age_days"] = _chrome_ts_to_age_days(rec.pop(ts_col) or 0)
            recs.append(rec)
        out["cookie_count"] = len(recs)
        korail = [r for r in recs if "korail" in str(r.get("host_key", "")).lower()]
        others = [r for r in recs if r not in korail]
        out["korail_cookies"] = sorted(
            korail, key=lambda r: (str(r.get("host_key")), str(r.get("name")))
        )
        by_host: dict = {}
        for rec in others:
            by_host.setdefault(str(rec.get("host_key")), []).append(rec)
        out["other_hosts_summary"] = {
            host: {
                "count": len(items),
                "names": sorted(str(i.get("name")) for i in items),
                "max_creation_age": max((i.get("creation_utc_age_days") or 0) for i in items),
                # expired_count 규약: expires_utc_age_days 양수=지남(만료 경과)만 집계.
                # 음수=미래 만료(유효). 앵커: BM-session-id 수명 365.0일(문서 쿠키 수명 365일).
                "expired_count": sum(
                    1 for i in items
                    if i.get("expires_utc_age_days") is not None and i["expires_utc_age_days"] > 0
                ),
            }
            for host, items in sorted(by_host.items())
        }
        # 쿠키 이름 중 인벤토리 키 히트 (BM-* 계열은 JS에서 안 보이는 httpOnly 포함 전수)
        names = sorted({str(r.get("name")) for r in recs})
        out["inventory_key_cookie_hits"] = {k: (k in names) for k in INVENTORY_ALL}
    finally:
        con.close()
    return out


def scan_store(store_rel: str) -> dict:
    """LevelDB 저장소 디스크 스캔 — 키별 존재 매트릭스 + 파생 통계만."""
    base = os.path.join(SRC, *store_rel.split("/"))
    out: dict = {"store": store_rel, "files": [], "exists": os.path.isdir(base)}
    if not out["exists"]:
        return out
    key_ascii_hits: dict = {k: [] for k in INVENTORY_ALL}
    key_utf16_hits: dict = {k: [] for k in INVENTORY_ALL}
    prefix_counts = {p: 0 for p in PREFIX_PROBES}
    sid_candidates: list[float] = []
    korail_origin_hits = 0
    total_bytes = 0
    for name in sorted(os.listdir(base)):
        full = os.path.join(base, name)
        if not os.path.isfile(full):
            continue
        size = os.path.getsize(full)
        total_bytes += size
        out["files"].append({"name": name, "bytes": size, "mtime_age_days": _mtime_age_days(full)})
        if not name.endswith((".ldb", ".log")):
            continue
        with open(full, "rb") as fh:
            data = fh.read()
        for key in INVENTORY_ALL:
            if key.encode("ascii") in data:
                key_ascii_hits[key].append(name)
            if key.encode("utf-16-le") in data:
                key_utf16_hits[key].append(name)
        for probe in PREFIX_PROBES:
            prefix_counts[probe] += len(re.findall(re.escape(probe.encode("ascii")), data))
        for m in _ASCII_RUN.finditer(data):
            tok = m.group().decode("ascii")
            if "korail" in tok.lower():
                korail_origin_hits += 1
            if _B36_RE.match(tok):
                age = _plausible_sid_age_days(tok)
                if age is not None:
                    sid_candidates.append(age)
    matrix = {}
    for key in INVENTORY_ALL:
        matrix[key] = {
            "ascii_files": sorted(set(key_ascii_hits[key])),
            "utf16_files": sorted(set(key_utf16_hits[key])),
            "present_in_raw_bytes": bool(key_ascii_hits[key] or key_utf16_hits[key]),
        }
    sid_in_window = sum(
        1 for a in sid_candidates if -SID_WINDOW_FWD_DAYS <= a <= SID_WINDOW_BACK_DAYS
    )
    out["summary"] = {
        "total_bytes": total_bytes,
        "korail_origin_token_hits": korail_origin_hits,
        "key_matrix": matrix,
        "prefix_probe_counts": prefix_counts,
        "prefix_probe_note": "접두 부분 문자열 카운트 — 키 경계가 없어 개체 수는 아님(2차 관찰)",
        "sid_candidate_count": len(sid_candidates),
        "sid_candidates": {
            "age_days_min": min(sid_candidates) if sid_candidates else None,
            "age_days_max": max(sid_candidates) if sid_candidates else None,
            "within_validate_window_count": sid_in_window,
            "validate_window_days_corrected": [round(SID_WINDOW_BACK_DAYS, 1), SID_WINDOW_FWD_DAYS],
            "note": "원문 미보유 — base36 ms 해석 가능 토큰의 파생 나이일 분포만",
        },
        "blind_spot_note": (
            "레벨디비 압축 블록은 원시 바이트 스캔에 안 뜰 수 있다 — 부재 단정은 "
            "브라우저 모드(스토리지 API 직접 열람) 결과로만 확정한다"
        ),
    }
    return out


def _plausible_sid_age_days(token: str) -> float | None:
    """base36 정수를 ms 타임스탬프로 해석 가능한지 — 파생 나이일만 반환."""
    try:
        val = int(token, 36)
    except ValueError:
        return None
    if val <= 0:
        return None
    try:
        when = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=val)
    except (OverflowError, ValueError):
        return None
    age = (NOW - when).total_seconds() / 86400.0
    if 0 <= age < 6000:  # 2010년 이후로 떨어지는 값만 후보
        return round(age, 2)
    return None


def dir_size_bytes(rel: str) -> dict:
    """사본 계획용 디렉터리 크기 집계(파일 수·바이트·상위 mtime 나이)."""
    base = os.path.join(SRC, *rel.split("/"))
    if not os.path.isdir(base):
        return {"path": rel, "exists": False}
    total = 0
    count = 0
    newest_mtime = 0.0
    for root, _dirs, files in os.walk(base):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            total += st.st_size
            count += 1
            newest_mtime = max(newest_mtime, st.st_mtime)
    return {
        "path": rel,
        "exists": True,
        "file_count": count,
        "total_bytes": total,
        "newest_mtime_age_days": _mtime_age_days_from_ts(newest_mtime) if newest_mtime else None,
    }


def _mtime_age_days_from_ts(ts: float) -> float | None:
    try:
        seconds = (NOW - dt.datetime.fromtimestamp(ts, dt.timezone.utc)).total_seconds()
        return round(seconds / 86400.0, 2)
    except (OSError, ValueError, OverflowError):
        return None


def inspect_prefs_and_misc() -> dict:
    out: dict = {}
    for rel, whitelist in (
        (("Default", "Preferences"), ("browser", "profile", "session")),
        (("Local State",), ("os_crypt", "profile")),
    ):
        path = os.path.join(SRC, *rel)
        entry: dict = {"path_exists": os.path.exists(path)}
        if entry["path_exists"]:
            entry["size_bytes"] = os.path.getsize(path)
            entry["mtime_age_days"] = _mtime_age_days(path)
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                entry["root_key_count"] = len(data)
                if rel[-1] == "Preferences":
                    br = data.get("browser", {}) if isinstance(data.get("browser"), dict) else {}
                    prof = data.get("profile", {}) if isinstance(data.get("profile"), dict) else {}
                    sess = data.get("session", {}) if isinstance(data.get("session"), dict) else {}
                    entry["safe_flags"] = {
                        "browser_exit_type": br.get("exit_type"),
                        "browser_exited_cleanly": br.get("exited_cleanly"),
                        "profile_exited_cleanly": prof.get("exited_cleanly"),
                        "session_restore_on_startup": sess.get("restore_on_startup"),
                        "session_startup_urls_count": len(sess.get("startup_urls") or []),
                        "extensions_settings_count": len(
                            (prof.get("extensions") or {}).get("settings", {})
                            if isinstance(prof.get("extensions"), dict)
                            else {}
                        ),
                    }
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                entry["json_error"] = type(exc).__name__
        out["/".join(rel)] = entry
    # 세션 복원 흔적 + 잠금 파일 실재 여부
    for rel in ("Default/Sessions", "Default/Sessions_Encrypted"):
        path = os.path.join(SRC, *rel.split("/"))
        if os.path.isdir(path):
            names = sorted(os.listdir(path))
            out[rel] = {"child_count": len(names), "children_preview": names[:10]}
    locks = {}
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lp = os.path.join(SRC, lock_name)
        locks[lock_name] = os.path.lexists(lp)
    out["singleton_locks_present"] = locks
    out["marker_file_exists"] = os.path.exists(os.path.join(SRC, ".rail-waitlist-korail-profile"))
    return out


def main() -> None:
    sizes = [dir_size_bytes(rel) for rel in (
        "Default/Local Storage",
        "Default/Session Storage",
        "Default",
        "",
    )]
    result = {
        "card": "t_8c2a7283",
        "method": "B2_volume_snapshot_readonly",
        "generated_utc": NOW.isoformat(timespec="seconds"),
        "src": SRC,
        "inventory_scope": {
            "d_table_keys": INVENTORY_KEYS_D,
            "bundle_extra_keys": INVENTORY_KEYS_BUNDLE_EXTRA,
            "prefix_probes": PREFIX_PROBES,
            "validate_window_days_corrected": [SID_WINDOW_BACK_DAYS, SID_WINDOW_FWD_DAYS],
            "window_source": "botmanager-browser-agent.js @176384: n < a-15768e7 || n > a+864e5",
        },
        "cookies": inspect_cookies(),
        "local_storage": scan_store("Default/Local Storage/leveldb"),
        "session_storage": scan_store("Default/Session Storage"),
        "prefs_and_misc": inspect_prefs_and_misc(),
        "dir_sizes": sizes,
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1, default=str)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()