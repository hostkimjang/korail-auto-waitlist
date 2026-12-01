#!/usr/bin/env python3
"""t_cf69fafb — one CloakBrowser KORAIL login with full traffic forensics.

Runs inside cloakhq/cloakbrowser (Linux, Xvfb headful — mirrors the prod
adapter's Xvfb headful shape). Login selectors/success signals are taken from
the production pydoll driver's contract (wt/t_4b23d091 lineage):
  tab button#memberNo, identity input#id[...], password input#password[...],
  submit = the active .tabPage.active[role='tabpanel'] button whose text is
  exactly '로그인'; authenticated = redirect off /ticket/login plus a visible
  logout control (a.btnGoLogout, button.logoutBtn).

Secrets: credentials arrive via a 0600 JSON file mounted read-only; the
plaintext is never printed. Header values (cookies, deferred tokens) are
written only to the out/ evidence files (gitignored).

Exit codes: 0 authenticated, 1 provider failure markers (macro_err1/-8002),
2 flow error/timeout/submit-guard, 3 CAPTCHA wall (collect-only, no solve).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import time

CREDS = os.environ.get("CLOAK_CREDS", "/secrets/creds.json")
OUT_DIR = os.environ.get("CLOAK_OUT", "/work_out")
PROXY = os.environ.get("CLOAK_PROXY", "")  # e.g. http://cloak-mitm:8080 ; empty = direct
LOGIN_URL = "https://www.korail.com/ticket/login"
DEFERRED = "x-dynapath-deferred"
MARKER_8002 = re.compile(r"code\s*:?\s*-\s*8002|(?<!\d)-8002(?!\d)")
MARKER_MACRO = re.compile(r"macro_err1", re.I)
CAPTCHA_RE = re.compile(r"captcha|recaptcha|hcaptcha|turnstile|cf-chl", re.I)
KORAIL_RE = re.compile(r"https?://([^/]*)korail\.com", re.I)

log_lines: list[str] = []


def log(msg: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    log_lines.append(line)
    print(line, flush=True)


def mask_token(value: str | None, keep: int = 12) -> dict:
    if value is None:
        return {"present": False}
    return {
        "present": True,
        "prefix": value[:keep],
        "length": len(value),
        "sha256_16": __import__("hashlib").sha256(value.encode()).hexdigest()[:16],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default=f"run-{secrets.token_hex(3)}")
    parser.add_argument("--settle-seconds", type=float, default=25.0)
    parser.add_argument("--submit-timeout", type=float, default=75.0)
    args = parser.parse_args()

    creds = json.load(open(CREDS))
    login_id = str(creds["login_id"])
    password = str(creds["password"])
    login_method = str(creds.get("login_method") or "membership_number")
    assert login_method == "membership_number", f"unsupported login_method {login_method!r}"
    masked_id = login_id[0] + "*" * max(len(login_id) - 2, 0) + (login_id[-1] if login_id else "")
    log(f"ACCOUNT login_id={masked_id} method={login_method}")

    from cloakbrowser import launch  # noqa: PLC0415 — import after env is known

    proxy = {"server": PROXY} if PROXY else None
    log(f"LAUNCH cloakbrowser headful(humanize=True) proxy={'mitm' if proxy else 'direct'}")
    t0 = time.time()
    browser = launch(headless=False, proxy=proxy, humanize=True, stealth_args=True)
    context = browser.new_context(
        ignore_https_errors=True,
        no_viewport=True,
        locale="ko-KR",
        timezone_id="Asia/Seoul",
    )
    page = context.new_page()

    observed: list[dict] = []
    post_responses: list = []

    def on_response(response):
        try:
            url = response.url
            if not KORAIL_RE.search(url):
                return
            host = KORAIL_RE.search(url).group(1)
            req = response.request
            entry = {
                "t_rel": round(time.time() - t0, 2),
                "method": req.method,
                "url": url,
                "host": host,
                "status": response.status,
                "request_deferred": mask_token(req.headers.get(DEFERRED)),
                "response_deferred": mask_token(response.headers.get(DEFERRED)),
                "resource_type": req.resource_type,
            }
            observed.append(entry)
            if req.method == "POST":
                post_responses.append(response)
        except Exception as exc:  # noqa: BLE001
            log(f"OBSERVE_ERR {type(exc).__name__}")

    page.on("response", on_response)

    rc = 2
    result = {"label": args.label, "proxy": bool(proxy)}
    try:
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
        log(f"GOTO ok url={page.url}")
        page.wait_for_selector("button#memberNo", state="visible", timeout=60_000)
        log("FORM button#memberNo visible")
        if args.settle_seconds > 0:
            log(f"SETTLE {args.settle_seconds:.0f}s (dynapath boot/heartbeat window)")
            time.sleep(args.settle_seconds)

        probe = page.evaluate(
            """() => {
              const out = {};
              out.webdriver = navigator.webdriver;
              out.has_chrome = typeof window.chrome === 'object';
              out.plugins = navigator.plugins.length;
              out.ua = navigator.userAgent;
              const stackHits = [];
              const e = new Error();
              Object.defineProperty(e, 'stack', { get: () => { stackHits.push(1); return ''; } });
              console.log(e);
              out.console_stack_hits = stackHits.length;
              out.dp_window_keys = Object.keys(window)
                  .filter(k => /^dp|dynapath/i.test(k)).slice(0, 20);
              return out;
            }"""
        )
        result["env_probe"] = probe
        log(
            "PROBE webdriver=%(webdriver)s chrome=%(has_chrome)s plugins=%(plugins)s "
            "console_stack_hits=%(console_stack_hits)s dp_keys=%(dp_window_keys)s" % probe
        )

        page.click("button#memberNo")
        page.wait_for_selector(
            ".tabPage.active[role='tabpanel'] input#password", state="visible", timeout=20_000
        )
        panel = ".tabPage.active[role='tabpanel']"
        id_loc = page.locator(f"{panel} input#id[name='id']").first
        pw_loc = page.locator(f"{panel} input#password[name='password']").first
        id_loc.click()
        page.keyboard.type(login_id, delay=110)
        pw_loc.click()
        page.keyboard.type(password, delay=90)
        sel_id = f"{panel} input#id[name='id']"
        sel_pw = f"{panel} input#password"
        got_id = page.evaluate(f"() => document.querySelector(\"{sel_id}\").value.length")
        got_pw = page.evaluate(f"() => document.querySelector(\"{sel_pw}\").value.length")
        log(f"INPUT lengths id={got_id}/{len(login_id)} pw={got_pw}/{len(password)}")
        if got_id != len(login_id) or got_pw != len(password):
            page.screenshot(path=f"{OUT_DIR}/{args.label}_input_mismatch.png")
            result["failure"] = "login_input_mismatch"
            raise SystemExit  # do NOT submit — no POST, no login budget spent
        page.screenshot(path=f"{OUT_DIR}/{args.label}_pre_submit.png")

        submit = page.locator(f"{panel} button", has_text=re.compile(r"^\s*로그인\s*$")).first
        submit.click()
        log("SUBMIT clicked login button")

        deadline = time.time() + args.submit_timeout
        outcome = "timeout"
        while time.time() < deadline:
            html = page.content()
            if CAPTCHA_RE.search(html) and page.locator("iframe").count() and any(
                CAPTCHA_RE.search(ifr.get_attribute("src") or "")
                for ifr in page.locator("iframe").all()[:10]
            ):
                outcome = "captcha"
                break
            if "/ticket/login" not in page.url:
                outcome = "redirected"
                break
            if MARKER_MACRO.search(html) or MARKER_8002.search(html):
                outcome = "failure_markers"
                break
            time.sleep(1.0)

        page.screenshot(path=f"{OUT_DIR}/{args.label}_after_submit.png")
        html = page.content()
        body_markers = {
            "macro_err1": bool(MARKER_MACRO.search(html)),
            "code_8002": bool(MARKER_8002.search(html)),
        }
        logout_visible = False
        try:
            logout_visible = bool(
                page.locator("a.btnGoLogout,button.logoutBtn").first.is_visible(timeout=3_000)
            )
        except Exception:  # noqa: BLE001
            pass
        result.update(
            {
                "final_url": page.url,
                "outcome": outcome,
                "body_markers": body_markers,
                "logout_visible": logout_visible,
            }
        )
        log(
            f"RESULT outcome={outcome} url={page.url} "
            f"markers={body_markers} logout={logout_visible}"
        )

        bodies = []
        for resp in post_responses:
            try:
                text = resp.text() or ""
            except Exception:  # noqa: BLE001
                text = ""
            bodies.append(
                {
                    "url": resp.url,
                    "status": resp.status,
                    "response_deferred": mask_token(resp.headers.get(DEFERRED)),
                    "request_deferred": mask_token(resp.request.headers.get(DEFERRED)),
                    "request_post_data_head": re.sub(
                        r"(password|pwd|passwd)=([^&]*)",
                        r"\1=***",
                        (resp.request.post_data or "")[:600],
                        flags=re.I,
                    ),
                    "body_head": re.sub(
                        r"(password|pwd|passwd)['\"]?[:=]([^,&\"']*)",
                        r"\1:***",
                        text[:800],
                        flags=re.I,
                    ),
                    "macro_err1": bool(MARKER_MACRO.search(text)),
                    "code_8002": bool(MARKER_8002.search(text)),
                }
            )
        result["post_bodies"] = bodies
        result["korail_responses"] = observed

        if outcome == "captcha":
            rc = 3
        elif outcome == "failure_markers" or any(body_markers.values()):
            rc = 1
        elif outcome == "redirected":
            rc = 0
        else:
            rc = 2
    except SystemExit:
        rc = 2
    except Exception as exc:  # noqa: BLE001
        result["exception"] = f"{type(exc).__name__}:{str(exc)[:200]}"
        log(f"EXC {result['exception']}")
        rc = 2
        try:
            page.screenshot(path=f"{OUT_DIR}/{args.label}_exception.png")
        except Exception:  # noqa: BLE001
            pass
    finally:
        result["log_lines"] = log_lines
        result["elapsed_s"] = round(time.time() - t0, 1)
        try:
            browser.close()
        except Exception:  # noqa: BLE001
            pass
        out_file = f"{OUT_DIR}/harness_{args.label}.json"
        with open(out_file, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
        log(f"EVIDENCE written {out_file}")
    print(f"HARNESS_RC={rc}", flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
