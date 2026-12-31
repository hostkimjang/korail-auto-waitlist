> **안내.** 원문은 영어로 작성했습니다. “the container -2000 was driven by the missing WebGL context”는 이 시험 조건 안의 결론입니다. 12월 29일에는 WebGL이 없는 조건에서도 열차가 한 번 표시됐습니다. 조사 당시의 기록입니다. 이후 확인된 내용과 최종 결론은 [연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를 따릅니다. 본문의 다른 문서 행 번호는 작성 당시 기준이며, `work/`와 `logs/` 경로는 공개하지 않은 로컬 자료입니다.

# Flow record: host vs container, Daejeon->Seoul 2026-12-31 11:00, 1 person

Date of runs: 2026-12-30 22:17-22:20 KST. One run each, host first, then
container. Probe: work/pair-20261229/flow_probe.py. Both exit codes 0.
Fresh ephemeral profiles both sides, native UA, TZ=Asia/Seoul on both.
Form readback identical: Daejeon, Seoul, 2026-12-31 11:00, total 1.
One submit each.

## Entry state (read immediately before the click, same run)

Identical on both sides: _dpon true, dpCnf present, dpCnf.x count 10,
key shapes [['u'], ['p','u']...], p values bt/web_r/web_s, the same 10
u prefixes, Symbol.for('_dp_') array of 3 functions, dp serial/submit
functions, XHR open/send and fetch wrapped with identical argc and source
lengths (618/285/49, native false), languages, visibility, focus,
webdriver false, dpr 1.

Differences: UA (Macintosh vs X11 Linux), platform (MacIntel vs
Linux x86_64), userAgentData platform (macOS vs Linux), full version
patch (159.0.8154.113 vs 159.0.8154.107), platformVersion (27.2.1 vs
empty), hardwareConcurrency (12 vs 4), window/screen sizes.

## Submit-phase network journal (post_submit only, sanitized)

Both sides: 23 vs 21 requestWillBeSent, all HTTP 200, no loadingFailed.
The pre-submit request path multiset was identical. The submit burst
order was the same on both: st_info fetch x2, biz POST, clearRunDt,
ebizweb/common GET, image fetches, ts.wseq (aid/opcode/sid), runDt,
st_info fetch, then /web_s/ POST with query key fle_, then ts.wseq
(key/opcode/sticky), biz POST. The container omitted one image fetch
and one st_info fetch relative to the host.

web_s request on both: XHR POST, header names identical, no
x-dynapath-deferred in the request header names or in the
requestWillBeSentExtraInfo header set (the extra-info set is the same
21-name set on both sides). Request bodies were not parsed because
Network.requestWillBeSent did not carry postData in this run, so
body field names are unrecorded. The response status was 200 on both.
The container response MIME was application/json; the host response
MIME was text/html.

## Body classification (production SearchResponseProtection)

Host: observed 10, completed_json 10, web_s_observed 1,
web_s_completed_json 1, macro_protection false. Final rows 10.
Container: observed 10, completed_json 5, web_s_observed 1,
web_s_completed_json 1, macro_protection true. Final rows 0, code
-2000, empty-list text, PydollProtectionBlock. The host web_s body
read as JSON but was not macro_err1. The container web_s body was
macro_err1.

## DOM transitions

Host: 0.137s empty list page, 0.773s rows 10. Container: 0.153s empty
list page, 0.463s rows 0 with -2000 and empty-list text. The -2000
dialog never appeared in any intermediate poll on either side. The
first observable divergence is the web_s response content class, not
the request construction: request order, method, path class, query
keys, header names, and extra-info header sets all matched.

## CDP method counts

Host total 860, container 853. DOM.describeNode 738 on both. The only
material difference is Network.getResponseBody 10 vs 5 (body reads
follow the response set, not the submit path).

## What this does and does not prove

Measured: same Python driver, same form state, same submit primitive,
same entry DP state, same request shape, different web_s body class.
Not proven: which input (UA, platform, build patch, CPU count,
window size, network path, session history, timing) caused the server
to answer macro_err1. The probe did not record header values, body
values, cookies, or the web_s body beyond the errCode class. No
production code change is justified by this run alone, and -2000 is
not resolved.

## Follow-up pair after the postData fix (22:35 KST)

The probe was fixed to parse multipart bodies by shape (the first
version expected a dict postData and returned opaque). One more host
and one more container run, both exit 0, reproduced the same split:
host rows 10, macro_protection false, web_s text/html; container
rows 0, CODE -2000, macro_protection true, web_s application/json.

Body field names now match exactly on both sides. Every POST carries
Device and Version. The /web_s/ POST carries the same 24 field names
on both sides (Device, Version, adjStnScdlOfrFlg, adjStnScdlOfrFlg2,
ebizCrossCheck, limitStartDate, nfKey, radJobId, rtYn, searchType,
spePersonnel, srtCheckYn, tkTripChgQryFlg, txtGoAbrdDt, txtGoEnd,
txtGoEndCode, txtGoHour, txtGoStart, txtGoStartCode, txtMenuId,
txtPsgFlg_1, txtSeatAttCd_4, txtTrainNm, txtTrnGpCd, txtWkndUseFlg).
Field values were not recorded. The entry-state difference set was
again only UA, platform, userAgentData, hardwareConcurrency, and
window/screen sizes. web_s timing was 0.304s (host) and 0.311s
(container) after the click. CDP totals were 864 and 853.

## Single-variable follow-ups (22:38-22:45 KST)

Three container-only runs, same condition, one submit each, all exit 0.

1. Window matched to host: FLOW_WINDOW_SIZE=1200,1289. Entry inner
   1200x1146, outer 1200x1289 (host values). Result: rows 0,
   CODE:-2000, macro_protection true. Window size alone does not
   move the outcome.

2. Fixed Mac UA (the production KORAIL_CHROMIUM_USER_AGENT string).
   Entry: UA Macintosh, platform MacIntel, userAgentData platform
   macOS, but high-entropy uaFullVersion empty, fullVersionList
   collapsed to 159.0.0.0, brands Not=A?Brand 59. Result: rows 0,
   CODE:-8003 (not -2000), macro_protection true. Changing the UA
   string changed the error code, not the success. A fixed UA string
   without the matching userAgentData high-entropy values is a
   distinct, internally inconsistent signal set.

3. Fixed Mac UA plus matched window: same -8003, rows 0. The
   high-entropy values stayed collapsed (uaFullVersion empty,
   fullVersionList 159.0.0.0, platformVersion 10.15.7 from the UA
   string). Window plus fixed UA still does not produce rows.

CPU could not be raised: the Lima host exposes 4 CPUs to Docker
(--cpus=12 is rejected). hardwareConcurrency stays 4 in the
container and 12 on the host. No flag in the probe changes the
reported concurrency; a value spoof would be a new signal, not a
measurement, and was not attempted.

Conclusion so far: matching window size does nothing; matching the
UA string changes the code from -2000 to -8003 and still yields 0
rows. The remaining untested entry differences are Chrome build
patch, platformVersion, CPU count, screen size, and network path.

## Deep signal diff and WebGL root cause (23:03-23:20 KST)

A deep entry-state block (41 fields) was added to the same probe and
run once on host and once in the container. Identical: dpCnf shape
and p/u sets, dp serial/submit, Symbol.for('_dp_') names J/N/O,
XHR/fetch wrapper prefixes and lengths, canvas sum, plugins,
mimeTypes, nf* globals, script sources, document, frame, storage,
userActivation, webdriver false. Differing: UA, platform,
userAgentData, hardwareConcurrency (12 vs 4), deviceMemory (32 vs
8), screen/window sizes, connection rtt/downlink, prefers-color-scheme
(host true, container false), and WebGL: host present with ANGLE
Metal renderer, container absent (no WebGL context).

Single-variable container test with --use-angle=swiftshader
--enable-unsafe-swiftshader: WebGL present (SwiftShader Vulkan).
Two runs both returned rows 10, macro_protection false, web_s
text/html. The production-path run after adding the flags to
configure_chromium_options (Linux only) also returned rows 10.
The host run after the same code change kept the real Metal
renderer and rows 10.

Conclusion: the container -2000 was driven by the missing WebGL
context, not by UA, window size, dpCnf, XHR/fetch wrapping, or
request construction. The fixed-Mac-UA runs changed the code to
-8003 because the UA string changed while userAgentData high-
entropy stayed collapsed; that was a secondary, inconsistent
signal set and is not needed. UA, platform, CPU count and screen
size differences remain but do not block the search once WebGL is
present in these runs.

Not resolved by this change: whether the same flags help login
flows, whether SwiftShader availability is guaranteed in the
production image, and whether -8003 has a separate cause. The
flags were not deployed to ../railwait; production code change is
in the worktree only.

## Login-entry WebGL check (00:31 KST, no credential, no submit)

A login-entry probe (work/pair-20261229/login_entry_probe.py) opened the
official page through the AUTH session factory (allow_dedicated_profile=
True) and read only WebGL presence. Host: WebGL present (ANGLE Metal).
Container: WebGL present (ANGLE SwiftShader Vulkan). Both exit 0, no
login submit, no search, no credential. The SwiftShader flag reaches
the authentication browser because configure_chromium_options applies
it for every Linux launch, not only the search browser. Whether WebGL
presence changes a login verdict is untested; login success was
recorded on 2026-12-29 with the native Linux UA and no WebGL flag.

## Production login submission (2026-12-31 02:09 KST, user-triggered account save)

After the adapter-only swap to `local-1.5.31-92cf66d` and install
re-registration, the user saved the KORAIL account once through the web UI.
That triggered exactly one `PUT /api/v1/provider-accounts/korail` and one
`verify_login` submission. The dedicated browser's launch record shows the
fixed Mac Chrome User-Agent on Linux and both SwiftShader options. At
02:09:01 KST the browser submitted the login. The HTTP 200 response carried
`dynaPathResultCode=-8003` and `macro_err1`. A protection dialog appeared. The API
reported `terminal_outcome=provider_blocked` and the PUT returned 503, so the
account was not saved. The protection ladder is at step 1 with a 6-hour hold
until 2026-12-31 08:09:04 KST (the application's hold deadline). This
submission was rejected with the graphics options enabled. WebGL availability
at submission and the cause of -8003 remain unknown.

## Login -8003 vs search rows, separation audit (2026-12-31 02:1x KST, read-only)

Static code comparison plus read-only log/Redis audit. No live KORAIL
calls, no restarts, no edits to ../railwait.

CONFIRMED code facts:
- Neither flow builds a web_s POST body or sets ts.wseq, dpCnf, or _dpon
  in Python. Both drive the page's own JS through a real UI click (search:
  the "열차 조회" button; login: the submit control). dp/dpCnf/_dpon are
  only probed, never set, in dynpath_install_forensics.py.
- SwiftShader flags are added identically for login and search on Linux
  (chromium_lifecycle.py configure_chromium_options). The 02:09 KST login
  argv carried both flags. No WebGL probe output exists for that login
  submit, so WebGL presence at login is unmeasured.
- The adapter launch record for 02:09 KST confirms that the 1.5.31 build
  used the fixed Mac Chrome User-Agent for both authentication and search
  on Linux. The earlier description of the default Linux User-Agent applied
  to the 1.5.30 authentication browser. The 02:09 login used a dedicated
  profile and was logged_out with no restored session.
- Login-only preflight exists: authenticated-header read, loginCheck
  session probe, main-page dwell 8-20s, pre-submit dwell 10-40s, tab
  activation, value attestation, humanized typing/click. Search has none
  of these (short sleeps, plain clicks).
- KORAIL_LOGIN_UNWRAP_TRANSPORT is false in production, so the login-only
  XHR unwrap was not active in the 02:09 run.
- Login and seat-query protection are NOT separate in the hold: one shared
  Redis admission key (rail-waitlist:korail:provider-admission:v1) and one
  escalation ladder (protection-escalation:v1) serve both. Login
  protection_detected writes the shared hold; search check_admission reads
  it; the worker defers before_query when it is active. Search-stage
  rejections are deliberately not promoted into the shared hold
  (search_actor.py comment, 12-19 policy). Login-only gates are submission
  pacing and seat-status stores; neither gates the other flow.

CONFIRMED live state after the 02:09 login: provider_access_restricted,
step 1, hold until 2026-12-31 08:09:04 KST. No seat-query attempts after
02:09 KST (only session-state/readyz polling). Last query completion was
00:12:46 KST with marker_code_8003 and cooldown_seconds=600. The current
seat-query restriction is therefore our own hold plus no attempts, not a
new KORAIL rejection.

UNKNOWN: the -8003 login cause. ts.wseq values, header values, raw
bodies, WebGL renderer for the login submit, and dp install state are
unmeasured. The 2026-12-30 fixed-Mac-UA search runs returned -8003 with
0 rows while native-UA SwiftShader runs returned rows; that is a search
observation, not a login finding.
