> **안내.** 원문은 영어로 작성했습니다. 조사 당시의 기록입니다. 이후 확인된 내용과 최종 결론은 [연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를 따릅니다. 본문의 다른 문서 행 번호는 작성 당시 기준이며, `work/`와 `logs/` 경로는 공개하지 않은 로컬 자료입니다.

# Launch / input path diff: host headed Chrome vs container Xvfb Chrome (12/31 pair)

Scope: code only. No new live KORAIL queries. No ../railwait changes.
Probe: `work/pair-20261229/pair_probe.py` (one submit, native-UA condition).

## What is identical in code

Both runs construct `_PydollSession(..., headless=False, auto_handle_dialogs=False,
manual_session_only=False, allow_dedicated_profile=False, humanized_login_input=False)`
(pair_probe.py:77-88) and replace `_chromium_lifecycle._options_configurer` with
`_native_ua_configurer`, which calls `configure_chromium_options(..., headless=headless,
allow_dedicated_profile=False)` then removes the fixed `--user-agent` argument
(pair_probe.py:90-101). The probe therefore shares the same session class, driver
sequence (open -> choose_station x2 -> choose_schedule -> readback -> submit_once
-> wait_for_result), and the same search-driver code paths on both sides.

`configure_chromium_options` (chromium_lifecycle.py:603-640) is the shared launch
contract: `headless` passthrough, browser_preferences disabling credential service /
password manager / leak detection, `--disable-save-password-bubble`,
`--disable-blink-features=AutomationControlled`, sandbox arguments from
`chromium_sandbox_arguments()` (chromium_launch.py), and `set_chromium_binary()`.
Because `allow_dedicated_profile=False`, the fixed Mac UA is added and then removed
by the probe, and no `--user-data-dir` / `--profile-directory` / `--disable-sync` /
`--restore-last-session` is added (chromium_lifecycle.py:626-638). Pydoll then uses
an ephemeral `railwait-korail-browser-*` temp profile (chromium_lifecycle.py:462-465,
create_browser). Tests assert exactly this contract
(tests/test_korail_pydoll_chromium_lifecycle.py:288-297, 353-378).

Input path is also shared code: station selection uses `WebElement.click()` via
`_find_exact_visible` (dom_interaction.py:264-274, click_exact_text:150-155) and
`choose_station` (search_driver.py:370-407); schedule uses `WebElement.click()` for
day/month arrows and the apply button, but CDP `DOM.*` + `Input.dispatchMouseEvent`
prime/press/release for hour selection (search_schedule_commit.py:44-155,
click_hour_and_confirm:204-280; _click_hour_and_confirm in
korail_pydoll_browser.py:1568-1595). The submit itself is one `WebElement.click()`
through `_click_exact_text("button", "열차 조회")` after latching `_submitted`
(search_driver.py:833-839; dom_interaction.py:150-155). Result polling uses
`DOM.getDocument` + `Page.getNavigationHistory` only, no `Runtime.*`
(search_driver.py:843-921; dom_snapshot.py:400-429).

## Differences that are in code / environment, not in the shared path

| Area | Host headed | Container Xvfb | Evidence | Status |
| --- | --- | --- | --- | --- |
| Display / window | Native macOS display, Chrome found via Pydoll default discovery (`set_chromium_binary` finds no `KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH`, no Playwright chromium -> leaves `binary_location` unset; chromium_lifecycle.py:587-600) | `DISPLAY=:99`, Xvfb `1440x1000x24 -nolisten tcp` (work/submit-flow-20261229/run_xvfb_submit.sh:6-8; same wrapper pattern used for pair runs) | code + wrapper | Measured (wrapper + prior probe logs) |
| Chrome binary / version | Host-installed Google Chrome (version not pinned in code) | Image installs `google-chrome-stable` from dl.google.com, `KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH=/usr/bin/google-chrome` (apps/api/Dockerfile.browser:17, 41-48) | Dockerfile | Measured (image) / version value not recorded in pair logs |
| OS / locale | macOS, host locale | Linux noble image, `LANGUAGE=ko_KR:ko` (Dockerfile.browser) | Dockerfile | Measured (image) |
| Sandbox flag | No `--no-sandbox` unless `KORAIL_BROWSER_DISABLE_SANDBOX=true` or test opt-in (chromium_launch.py) | Pair runs set `KORAIL_BROWSER_DISABLE_SANDBOX=true` (operator command, not in probe code) -> `--no-sandbox` emitted | chromium_launch.py + run command | Measured (command) |
| Timezone | Host system timezone (KST in practice) | Image default `Etc/UTC`; pair runs set `TZ=Asia/Seoul` (operator command). No TZ is set anywhere in Python code (grep: no `Asia/Seoul` in pydoll launch code) | operator command + prior TZ probes | Measured (prior probes) |
| UA after probe edit | Native Chrome UA (fixed Mac UA removed) | Native Linux Chrome UA (fixed Mac UA removed) | pair_probe.py:90-101 | Measured (code) |
| Profile | Fresh ephemeral temp profile per run | Fresh ephemeral temp profile per run | chromium_lifecycle.py:462-465 | Measured (code) |
| CDP sequence | Same `_execute_command` calls for hour prime, schedule readback (Accessibility), DOM snapshot | Same code; geometry/hit-test results can differ under Xvfb rendering | search_schedule_commit.py, search_driver.py:727+ | Inferred difference only via prior live measurements, not in this audit |
| Dialog handling | `auto_handle_dialogs=False` on both; no `bring_to_front` on search path (login-only seam, korail_pydoll_browser.py:872-875) | Same | code | Measured (code) |
| Network listener | `Network.responseReceived` attached before first tab commit (chromium_lifecycle.py:850-880) | Same | code | Measured (code) |

## What this audit does NOT show

- No code difference in the submit click itself: both sides click the same
  `button` text through the same `WebElement.click()` path. Any divergence after
  the click is page JS / server response, not a different submit primitive in
  this codebase.
- No `Runtime.evaluate` on the result-polling path for either side; both use the
  DOM snapshot reader. `Runtime.*` calls exist only in the hour prime
  (`DOM.*`/`Input.*`, not `Runtime.*`) and in notice dismissal / login paths.
- `KORAIL_BROWSER_LOGIN_DIAG` stealth probe is off by default and login-scoped
  (cdp_stealth.py:171-209); it does not run on the search path. Do not attribute
  the -2000 difference to it without new evidence.
- The container-only `--no-sandbox` (operator-set) and Xvfb display are the only
  launch differences that are actually present in the pair runs. Whether either
  causes the -2000 outcome is unmeasured here; the earlier -8002 comment in
  chromium_launch.py is a login A/B note, not a search verdict.

## Bottom line

Measured: shared Python launch/input code, identical flags except the
operator-set container `--no-sandbox`, Xvfb display, binary, OS/locale, and TZ
(default UTC vs host KST, corrected to Asia/Seoul for the 12/31 pair). The
submit primitive and polling path are identical in code. The remaining
difference is therefore in the browser runtime / page JS / server response
layer, which this code audit cannot separate.
