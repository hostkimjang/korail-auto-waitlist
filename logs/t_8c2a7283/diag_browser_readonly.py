#!/usr/bin/env python3
"""t_8c2a7283 B2 — 라이브 브라우저 1회 읽기 전용 진단 (브라우저 모드).

운영 프로필 사본을 user-data-dir로 하는 headless Chromium을 띄우고, 컨테이너
내 로컬 HTTPS 서버(자기서명 인증서)를 --host-resolver-rules로
www.korail.com→127.0.0.1에 매핑해 korail origin으로 로드한다. 코레일 실서버
접촉 0, 실계정 로그인 0 — 페이지는 인라인 스크립트 없는 정적 진단 HTML뿐이라
BotManager 에이전트가 로드되지 않고 저장소는 프로파일에 남은 상태 그대로이다.

수집(값 원문 0 — 키·구조·나이·플래그·불리언만):
- §2.1D 전 키 + 번들 추가분의 localStorage/sessionStorage 존재·구조·나이
- localStorage/sessionStorage 전체 키 이름 목록(잔존 키 발견용)
- JS 가시 쿠키 메타(이름·길이) — httpOnly는 볼륨 모드가 담당
- sid 파생 판정: validateSessionId 규칙(번들 @176384 미러 — 유효창
  15768e7/864e5 ms 정정값, 접미사 8자, base36 접두) 시뮬레이션
- 일관성 불리언: 쿠키 vs localStorage BM-session-id/BM-login-id 일치 여부

실행: 일회성 컨테이너(--network none), 인증서는 /tmp에 생성(비영구).
출력: stdout JSON 1건, 단계 로그는 stderr.
"""

import asyncio
import glob
import json
import os
import socket
import ssl
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PROFILE_DIR = os.environ["B2_PROFILE_DIR"]
SERVE_DIR = os.environ.get("B2_DIAG_SERVE", "/work/diag_serve")
KEY_PATH = os.environ.get("B2_CERT_KEY", "/tmp/b2_diag_key.pem")
CRT_PATH = os.environ.get("B2_CERT_CRT", "/tmp/b2_diag_cert.pem")
URL = "https://www.korail.com/__b2_diag.html"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class _QuietHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=SERVE_DIR, **kwargs)

    def log_message(self, format, *args):  # noqa: A002 — 접근 로그 숨김
        pass


def start_server() -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", 443), _QuietHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CRT_PATH, KEY_PATH)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def reserve_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def find_chrome() -> str | None:
    cands = sorted(glob.glob("/ms-playwright/chromium-*/chrome-linux/chrome"))
    return cands[-1] if cands else None


def unwrap(payload):
    """pydoll execute_script 응답 껍질을 재귀적으로 뚫고 최종 값을 추출한다.

    dict/pydantic 모델 모두 올 수 있고 값 경로가 result.value 또는
    result.result.value 중 어느 쪽인지 알 수 없으므로 중첩 value/result를
    반복 언랩한다(컨테이너 레시피 교훈 — 첫 판독이 빈 값이면 껍질을 잘못
    뜯은 것).
    """
    node = payload
    for _ in range(8):
        if isinstance(node, dict):
            if "value" in node:
                node = node["value"]
                continue
            if isinstance(node.get("result"), (dict, list, str)):
                node = node["result"]
                continue
            break
        break
    if isinstance(node, str):
        try:
            return json.loads(node)
        except json.JSONDecodeError:
            return {"_raw_str_len": len(node)}
    return node


COLLECT_JS = r"""
(() => {
  const INV = [
    "BM-clickRate","BM-clickRateSummary","BM-clickTimes","BM-lastClickTime",
    "bm_scraping_nav_history","bm_scraping_prev_interaction","bm-captcha","bm_cap_ok",
    "BM-session-id","bm_sid","spf_sid_key","BM-login-id","BM-pending-post",
    "BM-sp-current","BM-screen-urls","nnbk_state",
    "BM-agent-config","BM-devtools-whitelist","developer-tools",
    "BM-cookie-initialized","x-botmanager-location","BM-browser-agent-1.9.1"
  ];
  const out = {
    origin: location.origin,
    title: document.title,
    ua: navigator.userAgent,
    collected_at_epoch_ms: Date.now()
  };
  function decSafe(s) { try { return decodeURIComponent(s); } catch (e) { return s; } }

  // 전체 키 이름 목록 — 이름만(잔존 키 발견용, 값 없음)
  const lsKeys = [], ssKeys = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k !== null) lsKeys.push(k);
  }
  for (let i = 0; i < sessionStorage.length; i++) {
    const k = sessionStorage.key(i);
    if (k !== null) ssKeys.push(k);
  }
  out.localStorage_key_count = lsKeys.length;
  out.localStorage_keys = lsKeys.sort();
  out.sessionStorage_key_count = ssKeys.length;
  out.sessionStorage_keys = ssKeys.sort();

  const cookiePairs = (document.cookie || "").split(";")
    .map(s => s.trim()).filter(Boolean).map(s => {
    const ix = s.indexOf("=");
    return ix < 0 ? [s, ""] : [s.slice(0, ix), s.slice(ix + 1)];
  });
  out.cookie_names_js_visible = cookiePairs.map(p => p[0]).sort();
  out.cookie_value_char_lengths = {};
  cookiePairs.forEach(p => { out.cookie_value_char_lengths[p[0]] = p[1].length; });

  // 구조 힌트 — 최상위 종류·키 이름·배열 길이·타임스탬프 필드 나이일 범위만
  function shapeOf(v) {
    if (v === null || v === undefined) return null;
    let parsed;
    try { parsed = JSON.parse(v); } catch (e) {
      return { json: false, char_len: String(v).length };
    }
    if (Array.isArray(parsed)) {
      const s = { json: true, kind: "array", len: parsed.length };
      const itemKinds = {};
      parsed.slice(0, 50).forEach(it => {
        const t = Array.isArray(it) ? "array" : (it === null ? "null" : typeof it);
        itemKinds[t] = (itemKinds[t] || 0) + 1;
      });
      s.item_kinds_sample = itemKinds;
      if (parsed.length && parsed[0] && typeof parsed[0] === "object") {
        s.first_item_keys = Object.keys(parsed[0]).sort().slice(0, 20);
      }
      const tsVals = [];
      parsed.forEach(it => {
        if (it && typeof it === "object") {
          for (const f of ["ts", "timestamp", "time"]) {
            if (typeof it[f] === "number") { tsVals.push(it[f]); break; }
          }
        }
      });
      if (tsVals.length) {
        const now = Date.now();
        // 나이 규약(F5 정정): 최신 ts일수록 나이 작다 — min=최신 ts, max=오래된 ts
        s.ts_field_age_days = {
          min: +((now - Math.max.apply(null, tsVals)) / 86400000).toFixed(3),
          max: +((now - Math.min.apply(null, tsVals)) / 86400000).toFixed(3),
          count: tsVals.length
        };
      }
      return s;
    }
    if (parsed && typeof parsed === "object") {
      const keys = Object.keys(parsed);
      return {
        json: true, kind: "object",
        top_key_count: keys.length, top_keys: keys.sort().slice(0, 30)
      };
    }
    return { json: true, kind: typeof parsed };
  }

  out.inventory = {};
  for (const k of INV) {
    let ls = null, ss = null;
    try {
      const v = localStorage.getItem(k);
      ls = v === null ? { present: false }
        : { present: true, char_len: v.length, shape: shapeOf(v) };
    } catch (e) { ls = { error: String((e && e.name) || e) }; }
    try {
      const v = sessionStorage.getItem(k);
      ss = v === null ? { present: false }
        : { present: true, char_len: v.length, shape: shapeOf(v) };
    } catch (e) { ss = { error: String((e && e.name) || e) }; }
    out.inventory[k] = { localStorage: ls, sessionStorage: ss };
  }

  // 쿠키 메타 — JS 가시분만(httpOnly는 볼륨 모드 소관)
  function cookieMeta(name) {
    const p = cookiePairs.find(x => x[0] === name);
    if (!p) return { present_js: false };
    return { present_js: true, raw_len: p[1].length, decoded_len: decSafe(p[1]).length };
  }
  out.cookies_js = {};
  for (const k of [
    "BM-session-id", "BM-login-id", "bm_sid", "spf_sid_key",
    "BM-cookie-initialized", "x-botmanager-location"
  ]) {
    out.cookies_js[k] = cookieMeta(k);
  }

  // validateSessionId 규칙 시뮬레이션 — 번들 원문 미러(@176384):
  // split("-") 최소 2조각, 접두 /^[0-9a-z]+$/, parseInt(base36),
  // 유효창 n ∈ [now-15768e7, now+864e5], 접미사(parts[1]) 존재+길이>=8.
  const BACK_MS = 15768e7, FWD_MS = 864e5;
  function analyzeSid(label, val) {
    if (val === null || val === undefined || val === "") return { label: label, present: false };
    const s = String(val);
    const parts = s.split("-");
    const r = { label: label, present: true, total_len: s.length, hyphen_count: parts.length - 1 };
    if (parts.length < 2) { r.format_ok = false; r.reason = "no-hyphen-split-lt-2"; return r; }
    const pre = parts[0], suf = parts[1];
    r.prefix_base36 = /^[0-9a-z]+$/.test(pre);
    if (!r.prefix_base36) { r.format_ok = false; r.reason = "prefix-not-base36"; return r; }
    let n = NaN;
    try { n = parseInt(pre, 36); } catch (e) { n = NaN; }
    if (isNaN(n)) { r.format_ok = false; r.reason = "parse-nan"; return r; }
    const now = Date.now();
    r.embedded_age_days = +((now - n) / 86400000).toFixed(3);
    r.suffix_len = suf ? suf.length : 0;
    r.within_window = (n >= now - BACK_MS) && (n <= now + FWD_MS);
    r.window_days_corrected = [BACK_MS / 86400000, FWD_MS / 86400000];
    r.format_ok = Boolean(suf) && suf.length >= 8;
    r.validate_verdict = (r.within_window && r.format_ok) ? "PASS" : "SYNTHETIC_BLOCK_RISK";
    return r;
  }
  out.sid_analysis = [];
  const candCookie = cookiePairs.find(x => x[0] === "BM-session-id");
  if (candCookie) out.sid_analysis.push(analyzeSid("cookie:BM-session-id", decSafe(candCookie[1])));
  const storeCands = [
    ["localStorage:BM-session-id", localStorage, "BM-session-id"],
    ["sessionStorage:BM-session-id", sessionStorage, "BM-session-id"],
    ["localStorage:bm_sid", localStorage, "bm_sid"],
    ["localStorage:spf_sid_key", localStorage, "spf_sid_key"]
  ];
  for (const pair of storeCands) {
    let v = null;
    try { v = pair[1].getItem(pair[2]); } catch (e) {}
    if (v !== null) out.sid_analysis.push(analyzeSid(pair[0], v));
  }

  // 일관성 불리언 — 원문 비교는 페이지 메모리 내에서만, 결과는 boolean만
  function eqOrNull(a, b) {
    const au = (a === null || a === undefined), bu = (b === null || b === undefined);
    if (au || bu) return null;
    return a === b;
  }
  let ckSid = null, ckLogin = null, lsSid = null, lsLogin = null, lsBmSid = null, lsSpfSid = null;
  if (candCookie) ckSid = decSafe(candCookie[1]);
  const loginCookie = cookiePairs.find(x => x[0] === "BM-login-id");
  if (loginCookie) ckLogin = decSafe(loginCookie[1]);
  try { lsSid = localStorage.getItem("BM-session-id"); } catch (e) {}
  try { lsLogin = localStorage.getItem("BM-login-id"); } catch (e) {}
  try { lsBmSid = localStorage.getItem("bm_sid"); } catch (e) {}
  try { lsSpfSid = localStorage.getItem("spf_sid_key"); } catch (e) {}
  out.consistency = {
    cookie_vs_ls_BM_session_id: eqOrNull(ckSid, lsSid),
    cookie_vs_ls_BM_login_id: eqOrNull(ckLogin, lsLogin),
    ls_BM_session_id_eq_bm_sid: eqOrNull(lsSid, lsBmSid),
    ls_BM_session_id_eq_spf_sid_key: eqOrNull(lsSid, lsSpfSid),
    note: "비교는 페이지 메모리 내에서만 수행 — 원문은 반환하지 않음"
  };
  // 문자열로 직렬화해 반환: pydoll이 객체 결과를 CDP RemoteObject 서술자
  // (objectId)로 돌려주는 버전이 있어, 문자열이면 value 인라인 경로를탄다.
  return JSON.stringify(out);
})()
"""


async def run() -> int:
    if not os.path.isdir(PROFILE_DIR):
        log(f"phase error profile_dir_missing path={PROFILE_DIR}")
        return 1
    if not (os.path.exists(KEY_PATH) and os.path.exists(CRT_PATH)):
        log("phase error cert_missing (openssl로 /tmp 인증서 생성 필요)")
        return 1
    # 실패 시도 감사 교훈(t_8b6d3cfb SingletonLock + 본 카드 attempt2): 직전
    # 기동 실패가 사본에 잠금 파일을 남기면 다음 기동이 '다른 컴퓨터의 프로세스가
    # 사용 중' 오류(exit 21)로 막힌다 — 매 실행 시작 전 런타임 잠금 제거를 내장한다.
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_path = os.path.join(PROFILE_DIR, lock_name)
        try:
            if os.path.lexists(lock_path):
                os.remove(lock_path)
                log(f"phase removed_stale_lock name={lock_name}")
        except OSError as exc:
            log(f"phase lock_removal_failed name={lock_name} error={type(exc).__name__}")
    httpd = start_server()
    log(f"phase server_started port=443 serve={SERVE_DIR}")
    browser = None
    rc = 1
    try:
        from pydoll.browser import Chrome  # noqa: PLC0415
        from pydoll.browser.options import ChromiumOptions  # noqa: PLC0415

        chrome_bin = find_chrome()
        if not chrome_bin:
            log("phase error chromium_binary_not_found")
            return 1
        opts = ChromiumOptions()
        # 헤드리스는 기본(on): 풀 사본에선 SIGTRAP 즉사였으나 최소 사본(쿠키·LS·SS·
        # Preferences만 — Sessions/caches 제외, 실패 시도 감사 기록)에서는 기동
        # 확인됨. B2_HEADLESS=0이면 headed+Xvfb 경로로 전환한다.
        args = [
            f"--user-data-dir={PROFILE_DIR}",
            "--profile-directory=Default",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            # --no-first-run/--no-default-browser-check는 제거: pydoll
            # BrowserOptionsManager.add_default_arguments가 Chrome() 구성 시
            # 동일 인자를 주입해 ArgumentAlreadyExistsInOptions가 난다(실패 시도 감사 기록).
            "--disable-sync",
            "--disable-background-networking",
            "--disable-component-update",
            "--host-resolver-rules=MAP www.korail.com 127.0.0.1",
            "--ignore-certificate-errors",
            "--mute-audio",
        ]
        if os.environ.get("B2_HEADLESS", "1") == "1":
            args.append("--headless=new")
        for arg in args:
            opts.add_argument(arg)
        opts.binary_location = chrome_bin
        opts.start_timeout = 120  # Lima VM 콜드 스타트(529MB 프로필) 여유 — 기본값 초과 방지
        port = reserve_port()
        log(f"phase browser_start port={port} chrome={chrome_bin}")
        browser = Chrome(options=opts, connection_port=port)
        tab = await asyncio.wait_for(browser.start(), timeout=150)
        log("phase browser_started")
        await tab.go_to(URL)
        await asyncio.sleep(1.0)
        resp = await tab.execute_script(COLLECT_JS)
        data = unwrap(resp)
        meta = {
            "url_requested": URL,
            "chrome_binary": chrome_bin,
            "profile_dir": PROFILE_DIR,
            "profile_dir_basename": os.path.basename(PROFILE_DIR.rstrip("/")),
        }
        if not (isinstance(data, dict) and data.get("origin") == "https://www.korail.com"):
            meta["origin_mismatch"] = True
            meta["_raw_head"] = str(resp)[:300]
            rc = 2
        else:
            rc = 0
        if not isinstance(data, dict):
            data = {"_unexpected_payload_type": type(data).__name__}
        data["_meta"] = meta
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1, default=str)
        sys.stdout.write("\n")
        log(f"phase collect_done rc={rc}")
    except Exception as exc:  # noqa: BLE001 — 단계 로그로 원인 보존
        log(f"phase error {type(exc).__name__}: {str(exc)[:200]}")
        json.dump(
            {"_error": {"type": type(exc).__name__, "message": str(exc)[:400]}},
            sys.stdout,
            ensure_ascii=False,
        )
        sys.stdout.write("\n")
        rc = 1
    finally:
        if browser is not None:
            try:
                await browser.stop()
            except Exception as exc:  # noqa: BLE001
                log(f"teardown browser_stop_error={type(exc).__name__}")
        try:
            httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
        log("phase teardown_done")
    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))