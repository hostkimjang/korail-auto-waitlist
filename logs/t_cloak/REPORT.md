# t_cf69fafb — CloakBrowser(C++ 스텔스 Chromium) KORAIL 로그인 A/B 채증 리포트

- 실행자: Korail-API (maint-korail-api) / 2026-12-01(KST)
- 제품 코드·Compose·운영 배포 변경 없음. 철도 계정 로그인 사용: **2/2회** (r1 15:24, r2 15:42 — 모두 성공으로 종료, 예산 소진·추가 시도 없음). 후속 ⑤ 반영(t_4d278e12, 12-04)은 로그인 0회 — 로그·크론 산출물 재판독만 수행.
- 하네스: 같은 디렉터리(`logs/t_cloak/`), 커밋 a40f9ba + 본 커밋의 readiness 수정.
- r1 실행(KST 15:23:31~15:24:20)은 키 저장(claim_poll 15:21) 직후 maint-korail-api 세션이 수행했고, 15:31 claim된 본 run이 증거 파일(harness_r1.json, mitm_r1.jsonl, 스크린샷, run_r1.log)을 독립 재판독해 이 리포트에 인용한다. 근거 파일 sha256은 §5에 고정.

## 1. 라이선스·이용조건 판정 (실행 전 게이트)

판정: **무료 키로 진행 적합** (결제 불요). 근거는 전문(全文) 주석으로 아래 URL에 존재함:

| 항목 | 근거 |
|---|---|
| 무료 키: 최신 v156 빌드, 동시 1세션, 카드 불요, 이메일만 입력 | https://cloakbrowser.dev/#pricing "Get a free key: the latest browser build, one session at a time, no card required"; GitHub README FAQ "The latest build is free with your email at one concurrent session" |
| 바이너리 라이선스 v1.3: personal/commercial/internal 사용 허용, 재분배·번들 금지(OEM 별도) | https://github.com/CloakHQ/CloakBrowser/blob/main/BINARY-LICENSE.md "Grant of Use"/"Restrictions" |
| 래퍼 소스(Python/JS/.NET): MIT | 같은 저장소 LICENSE, PyPI metadata "License: MIT" |
| 허용 사용: 자기 계정·자기 데이터·공개 사이트. 금지: 계정 생성, credential stuffing, restricted financial/government targets | https://cloakbrowser.dev/legal §7 Acceptable Use; 홈페이지 FAQ "Legitimate automation only: your own accounts… Not account creation, credential abuse, or restricted financial or government targets" |
| 최신 major 바이너리는 유료 티어 요구 조항 | BINARY-LICENSE.md "Version-Specific Terms" — 단 홈페이지/README는 최신 빌드를 무료 키(1세션)로 제공한다고 명시. 문장 충돌 여지는 남아 있으며, 무료 키 실제 발급·동작으로만 확인 가능(본 실험에서 확인 대상). |

우리 사용 형태(자기 철도 계정 1계정, 로그인 1~2회, 자체 인프라, 재분배 없음)는 위 조항들에 부합.
**미확인**: "restricted … government targets" 해석 — KORAIL은 공기업이지만 홈페이지 FAQ의 "your own accounts" 항목이 우선 적용된다고 판단(판정 근거: 같은 FAQ 문장에서 공개 사이트+자기 계정을 명시). 법률 자문 아님.

실측 보정(§2): 무료 키로 발급된 바이너리가 표기 v156이 아니라 **v158 pro 채널**로 다운로드됨(런처 배너 "CloakBrowser free: 1 concurrent session."은 무료 세션 제한 그대로 적용). "최신 major 유료" 조항과 실제 동작의 충돌 여부는 벤더 해석 문제으로 남기고, 본 실험 범위(1회 사용)에서는 결제 요구가 없었음으로만 채증.

## 2. 설치·버전

- 이미지: `cloakhq/cloakbrowser:0.7.3` (digest sha256:77bdb67e…, linux/arm64 — 호스트가 Apple Silicon/arm64이므로 카드의 "Linux x64" 대신 **ARM64 네이티브** 사용. 편차 기록: 아키텍처만 상이)
- Python 래퍼: cloakbrowser 0.7.3 (PyPI, MIT), playwright 동봉
- Chromium 바이너리(실측): `cloakhome/chromium-158.0.8127.36.1-pro` — **빌드 158.0.8127.36.1 (pro 채널)**. 페이지 UA는 `Chrome/158.0.0.0 (Windows NT 10.0)`, sec-ch-ua는 `"Chromium";v="158", "Google Chrome";v="158"`로 관측(mitm 원문). 운영 배포 Chrome 157.0.8127.3… 대비 1 mayor 위.
- 옵서버: `mitmproxy/mitmproxy:latest` (linux/arm64), 인라인(addon) 모드

## 3. 방법론

1. 크리덴셜: 운영 postgres `rail_provider_accounts`(KORAIL, credential_version=1) Fernet 암호문 → `SECRET_ENCRYPTION_KEY` 파생 키로 복호화(읽기 전용 SELECT, 원문 출력 없음) → 0600 파일로 컨테이너에 마운트.
2. 브라우저: `launch(headless=False, humanize=True)` — 이미지 기본 Xvfb headful(운영 스택과 동일 형태). 프록시 `http://cloak-mitm:8080`.
3. 트래픽: mitmproxy가 *.korail.com TLS를 종료하고 요청/응답 헤더 JSONL 적층 — **브라우저 밖 독립 옵서버**(카드의 squid 요지 대체; squid는 스택 어디에도 존재하지 않음 grep 0건). TLS MITM으로 KORAIL 기원지 관점 TLS 지문은 mitmproxy 것(한계).
4. 로그인 흐름: `/ticket/login` → `button#memberNo` 탭 → `input#id`/`input#password` 타이핑 → 정확히 `로그인`인 버튼 클릭. 선택자·성공 신호는 운영 pydoll 드라이버 계약과 동일 소스.
5. x-dynapath-deferred: 정적 RE(t_51af8011) 확정 — dp.helper가 보호 URL **요청**에 하드코딩 `'1'`을 주입. 응답 헤더는 애초에 존재하지 않을 수 있어 판독 초차는 요청 헤더.

## 4. 비교표 (5열 — 리드 지시 12-01 15:31 반영; ⑤열은 후속 t_4d278e12(12-04) 추가)

| 항목 | ① pydoll 구밀도 (배포 어댑터) | ② pydoll 신밀도 (t_4b23d091 overlay) | ③ CloakBrowser (본 실험 r1·r2) | ④ 사람 세션 | ⑤ 운영 경로 신밀도 실측 (12-01 야간 cron, 후속 t_4d278e12) |
|---|---|---|---|---|---|
| 관측 시각(KST) | 12-01 11:08:10 (prewarm background) | 12-01 12:54~12:58 (attempt3, 격리 하네스) | r1 15:23:31~15:24:20 / r2 15:41:36~15:42:13 (격리 하네스 headful, 2회 모두 성공) | 미확인 — 보존 채증 0건(어댑터 로테이션 로그 foreground 로그인 없음) | 12-01 23:15~23:17 — cron `korail-cooldown-expiry-prewarm` 실행 확정(`jobs.json` id `3e2b535d9c77`, `last_run_at=2026-12-01T23:17:08+09:00`, `last_status=ok`). 운영 배포 = `wt/deploy-login-fix` tip `e161c2b` 신밀도; 재시작 갭 api 로그 실측(shutdown 18:48:54 → startup 18:54:06, §5-1)이고 cron의 23:17 'Up 4h' 관측과 정합 |
| 근거 파일 | 배포 `logs/korail-browser-adapter/current.log.1` L24630~24633 | `logs/t_4b23d091-live/run_live_153_attempt3.log` L53~55, L62 | `logs/t_cloak/out/{harness_r1.json, mitm_r1.jsonl, harness_r2.json, mitm_r2.jsonl}` + `work/run_r{1,2}.log` | — | `logs/t_cloak/followup_t_4d278e12/cron_korail-cooldown-expiry-prewarm_2026-12-01_23-17-08.md`(cron 보존 원문, sha256 `3398f966…`) + `api_current.log.1_excerpt.txt`(api current.log.1 L11707~11708 = KST 23:15:17) + `adapter_retention_probe.txt`(로테이션 경계 실측). 어댑터 12-01 원문은 로테이션 소실(보존 시작 12-04 11:21) |
| login POST 식별 | `request_role=login_submission` (L24633 requests[1]) | requests 3건 `initiator_handle_login=true` | mitm [57] `POST /dynaPath/<2-segment>?_s=<token>` (URL 레벨 DynaPath rewrite 활성), form: UserId/selInputFlg/hidMemberFlg/txtDv/encUserId/keyname/useKeySec/encUserPwd | 미확인 | 미관측 — 어댑터 login_forensics 원문 로테이션 소실(보존 current.log* 5개에서 `2026-12-01` 언급 0건 실측). 크론 당시 grep 기록의 23:15/23:16 `authenticated` 4건(probe+prewarm)은 미보존 관측 |
| 요청 `x-dynapath-deferred` | `missing` (L24633) | `missing` (전 3건) | **부재** — r1/r2 양 런에서 요청 헤더 중 없음(원문 §5), 98개 전 flow ×2에서 헤더명 출현 0 | 미확인 | 재검증 불가 — 원문 로테이션 소실. 크론 당시 기록: current.log 전체에서 deferred 필드명 출현 0건(미보존 관측) |
| 응답 `x-dynapath-deferred` | `missing` (L24633) | `missing` (전 3건) | **부재** — 응답 헤더 4개: connection/content-type/date/transfer-encoding | 미확인 | 재검증 불가 — 원문 로테이션 소실. 크론 당시 기록: current.log 전체에서 deferred 필드명 출현 0건(미보존 관측) |
| 매크로/마커 | `login_err_codes=('macro_err1',)`, `trigger=marker_code_8002` (L24630~24632) | `macro_err1_lines=0`, `marker_8002_lines=0` (L62) | 없음 — 응답 본문 `strResult="SUCC"`, `h_msg_txt="로그인 성공."`, addon 스캔 `macro_err1=False, code_8002=False` | 미확인 | 크론 당시 기록: current.log 전체 `macro_err1` 0건·`marker_code_8002` 0건(미보존 관측). 현행 보존 범위(12-04 11:21~) 어댑터 전수: macro_err1 2건 = 12-04 13:24 **조회 흐름**(`trigger=marker_macro_err1`, current.log.1 L417/L419) — 로그인 submission 아님, 귀속 조사 t_61d7122e |
| 최종 결과 | `failure_layer=server_rejection`, `response_auth_outcome=protection` | `outcome=authenticated` | `outcome=redirected` → `/ticket/main`, 로그아웃 버튼 관측(`logout=True`) | 미확인 | `outcome=authenticated` 확정(HTTP 계층) — cron 원문 `prewarm http 200 {"outcome":"authenticated"}`(보존 사본 위) + api L11708 `prewarm completed … outcome=authenticated`(23:15:17). 단 신규 로그인 POST vs 세션 재사용 구분은 불가(어댑터 원문 소실; api keepalive 라인은 당일 보존 구간 5분 주기 전부 authenticated — 쿨다운 기간 포함) → '로그인 submission 미확정' 한도로 유지 |

비고:
- ①②는 어댑터 관측(payload에 URL 미기록, role만 기록)이라 URL 레벨 장식 여부는 ③만 직접 관측(성공). ③에서 로더는 운영과 같은 11-24 세대 `PiLU4BWTxwqd4llgXCxccuOh6CduY1BB.js`(mitm [10])를 로드했고 `window.dp`/`dpCnf` 설치 확인(PROBE dp_keys=['dpCnf','dp']).
- ③ mitm 원문에서 `bundle…js` 응답 본문에 `macro_err1` 문자열이 포함(mitm [9])되지만 이는 SPA 번들 내 에러 문자열 정의이며, 로그인 POST 응답 본문 스캔은 False(§5). 판정에 사용해야 할 스캔은 POST 응답 기준.
- 41P 아티팩트 항목 수(t_0252daec closure probe)는 CloakBrowser 런에서 미채증 — 해당 probe는 pydoll+patched 로더 전용이고 cloakbrowser 실행 1회 예산과 양립 불가. **미확인**으로 남긴다.
- ⑤(후속 12-04 추가)는 운영 cron의 HTTP 계층 관측이다. '로그인 submission 확정'(신규 로그인 POST 여부, 요청/응답 deferred, response_err_codes)에 필요한 어댑터 원문은 후속 카드 착수일(12-04) 전에 로테이션으로 소실됐음이 실측으로 확정됐다(어댑터 current.log* 5개=5×5MB 크기 회전, 보존 시작 12-04 11:21 KST, 12-01 언급 0건 — `followup_t_4d278e12/adapter_retention_probe.txt`). 따라서 ⑤는 '②의 두 번째 신규로그인+성공 확정'이 아니라 **운영 런타임 authenticated + 당시 매크로/마커/deferred 0건(크론 기록 등급)** 의 방면 근거로만 쓴다.
- ⑤는 macro_err1 완전 해소 주장의 근거가 아니다: 보존 범위 내 12-04 13:24 조회 흐름 단발 macro_err1이 실재하며(current.log.1 L417/L419, 로그인 아님) 귀속은 t_61d7122e 조사 대기. 로그인 흐름 재발 관측은 보존 범위 내 0건.

## 5. 실행 기록 (r1, r2)

- 명령: `bash logs/t_cloak/run_cloak_login.sh r1` → `RUN_RC=0`, `HARNESS_RC=0` (work/run_r1.log 발췌)
- 타임라인(run_r1.log 원문, KST): 15:23:31 LAUNCH(headful humanize=True proxy=mitm) → 15:23:45 GOTO/FORM → 15:24:10 PROBE `webdriver=False chrome=True plugins=5 console_stack_hits=0 dp_keys=['dpCnf','dp']` → 15:24:16 INPUT id=10/10 pw=14/14 → 15:24:18 SUBMIT → 15:24:19 RESULT `outcome=redirected url=/ticket/main markers={'macro_err1': False, 'code_8002': False} logout=True`. elapsed 48.5s.
- mitm 채증: 98 flow. 로그인 POST(mitm [57], ts=1796106258.361=KST 15:24:18.4) 원문 발췌(마스킹 후):
  - 요청 헤더(19, Cookie 마스킹): accept, accept-encoding, accept-language, access-control-allow-methods, access-control-allow-origin, connection, content-length: 1535, content-type: multipart/form-data, cookie: *(masked:117B), host, origin, referer: /ticket/login, sec-ch-ua("Chromium";v="158"…), sec-ch-ua-mobile: ?0, sec-ch-ua-platform: "Windows", sec-fetch-dest/mode/site, user-agent: Chrome/158 Windows — **`x-dynapath-deferred` 없음**. (access-control-*이 요청에 관측되는 것은 mitm이 본 그대로이며 deferred 판정과 무관)
  - 요청 본문(multipart, 마스킹): `UserId=1********0`, `encUserId=***(256B hex)`, `encUserPwd=***(256B hex)`, `selInputFlg=2`, `hidMemberFlg=1`, `txtDv=2`, `keyname=63`, `useKeySec=N`, `Device=BH`, `Version=999999999`
  - 응답: `200`, 헤더 4개에 deferred 없음, 본문 앞부분 `{"s_chkauth_yn":"N", "strResult":"SUCC", "h_msg_txt":"로그인 성공.", …}` — PII(strCustNm/strCustNo/strMbCrdNo)는 원본에 존재하나 본 리포트에서 마스킹.
  - 전수 검사: `deferred_in_request`/`deferred_in_response` null 98/98, JSONL 원문에서 `x-dynapath-deferred` 문자열 출현 0건.
- 스크린샷( gitignored out/에 보존, 미첨부 — 계정번호/회원으로딩 화면): `r1_pre_submit.png`(sha256 68e871e4…), `r1_after_submit.png`(sha256 3efe7ffd…).
- 증거 무결성 sha256: `mitm_r1.jsonl` 3599b634…, `harness_r1.json` ea79acb6….
- r2(원인 확인용 2회차, 리드 지시대로 -8002 미발생 시에도 반복 재시도 금지 범위 안에서 1회만 수행): `bash logs/t_cloak/run_cloak_login.sh r2` → `RUN_RC=0`, `HARNESS_RC=0`. 타임라인(work/run_r2.log 원문, KST): 15:41:38 GOTO → 15:42:03 PROBE `webdriver=False chrome=True plugins=5 console_stack_hits=0 dp_keys=['dpCnf','dp']` → 15:42:09 INPUT id=10/10 pw=14/14 → 15:42:11 SUBMIT → 15:42:13 RESULT `outcome=redirected url=/ticket/main markers={'macro_err1': False, 'code_8002': False} logout=True`. elapsed 37.1s. mitm 98 flow 전수에서 deferred 출현 0, 로그인 POST 응답 `strResult="SUCC"`. 스크린샷은 r1과 바이트 동일(cmp 확인 — 동일한 로그인 성공 화면).
- 증거 무결성 sha256(r2): `mitm_r2.jsonl` 5d75264b…, `harness_r2.json` 30a6729c….
- 스크립트 수정(본 커밋): mitm readiness 판정을 `docker logs | grep`에서 `docker exec … socket.create_connection` 프로브로 교체(이미지 배너 문구 차이로 기존 판정이 타임아웃되던 것 실측 수정). `bash -n` 통과.
- 로그인 사용 횟수: **2회**(r1 15:24 + r2 15:42, 카드 예산 2회 소진). -8002 미발생으로 추가 재시도 없음.

### 5-1. 후속 ⑤ 채증 (t_4d278e12, 12-04, 로그인 0회 — 로그·크론 산출물 재판독만)

- 크론 실행 확정: `~/.hermes/profiles/maint-korail/cron/jobs.json` id `3e2b535d9c77` — `last_run_at=2026-12-01T23:17:08+09:00`, `last_status=ok`, 1/1 완료(`repeat.completed=1`). Discord 전달 원문: message_id `1577327644331221110`.
- 보존 원문(재현: 본 브랜치 `logs/t_cloak/followup_t_4d278e12/cron_korail-cooldown-expiry-prewarm_2026-12-01_23-17-08.md`에 대해 `shasum -a 256` → `3398f966c06da5536ce0ec3ff74754f86f779c185af66e6bc1a321c288f84a23`): `prewarm http 200 {"outcome":"authenticated"}` — 쿨다운(≈23:07 KST 만료) 후 첫 시도 통과, 재시도 0, 12/12 healthy + api healthz 200.
- api 순환 라인: 같은 디렉터리 `api_current.log.1_excerpt.txt`의 `[L11708]` = 2026-12-01T14:15:17.569586 UTC(KST 23:15:17) `Provider runtime prewarm completed provider=korail outcome=authenticated`. 단 같은 라인이 13:50~14:10 UTC(쿨다운 기간 포함) 5분 keepalive 전부에도 기록돼 있어(발췌 `[L11647]`~`[L11696]`) 이 라인 종류 자체는 23:15 특유의 로그인 확정 근거가 아니다.
- 어댑터 원문 소실 실측: 보존 파일별 최_old 라인 12-04(가장 오래된 current.log.4 최_old `2026-12-04T02:21:39+00:00`), current.log* 5개에서 `2026-12-01` 언급 0건. 크론이 당시 관측한 23:15/23:16 `authenticated` 4건과 'deferred/macro_err1/marker_code_8002 전수 0건'은 원문 재검증 불가 → **미보존 관측** 등급(크론 보고서에만 보존).
- 배포 계보: api 로그 `[L10982]`/`[L10985]`(shutdown 12-01 18:48:54 → startup 18:54:06 KST)가 야간 배포 재시작이며(cron 'Up 4h' 관측과 정합), 배포 내용은 `wt/deploy-login-fix` tip `e161c2b`(신밀도) — 크론 과업 전제·리드 지시 기준. 12-01 시점의 실행 이미지 digest는 로그에 보존되지 않아 단정하지 않는다.
- 로그인 사용: 본 후속 **추가 0회**(누적 r1+r2 = 2/2 유지, 잔여 0).

## 6. 판정

1. **`x-dynapath-deferred` 장식 가설: 기각 방향.** 4개 관측(①실패 ②성공 ③r1·r2 성공) 전부에서 요청 헤더가 부재한데 결과는 갈린다. 즉 서버 거부의 필요조건은 deferred 헤더 부재가 아니며(②③이 missing+성공), CloakBrowser는 pydoll과 동일하게 deferred 헤더 없이 로그인 POST를 전송했다(성공함에도 장식 없음 — dp.helper가 URL rewrite(`POST /dynaPath/…?_s=…`)와 페이지 내 설치(`window.dp`)는 수행했으나 요청 헤더 주입은 정적 RE(t_51af8011) 기대와 달리 어떤 암에서도 관측되지 않았다).
2. **실패/성공의 실제 분별 변수는 입력 밀도.** ①(구밀도, CDP+스텔스) 실패 ↔ ②(신밀도, 동일 드라이버) 성공 — t_4b23d091이 단일 변수로 확증. CloakBrowser(③)은 신밀도급 humanize로 성공.
3. **CDP 누수 가설은 본 A/B로 검증 불가(미결).** ①vs③은 드라이버와 밀도가 동시에 달라 교란되고, 밀도를 고정한 ①vs② 비교는 CDP 접속 조건이 동일해 CloakBrowser가 개입할 여지가 없다. CloakBrowser 쪽 CDP 무누수 정황은 약한 대리 측정만 확보(navigator.webdriver=False, console_stack 훅 0건) — 벤더의 isAutomatedWithCDP 계열 주장급 검증(BrowserScan/CreepJS 재채증)은 본 런에서 미실시(**미확인**).
4. **운영 이식 가치: 현재 없음(저).** 근거: (a) 운영 결함(macro_err1/-8002)은 밀도 수정(커밋 9a04c42)으로 해소 방향이고 deferred 대비 이식이 필요하지 않으며, (b) CloakBrowser는 이 카드 동기 결함에 대해 관측된 이점 없음(2회 관측 모두 성공이지만 deferred 헤더는 성공 시에도 부재 — ②와 구분되는 지점 없음), (c) 이식 비용/리스크: 무료 키 동시 1세션·v158 pro 채널 정책 모호성·ARM64/x64 편차·운영 Chrome 157 대비 mayor 1 위·CAPTCHA 미해결(벤더 명시).
5. **유지 제안:** pydoll+밀도 상향 유지. CloakBrowser는 "밀도를 충분히 올려도 macro_err1/-8002가 재발할 경우의 예비 후보"로만 카드 기록을 남긴다(그때는 신밀도 pydoll vs CloakBrowser 단일 변수 A/B로 재개).

## 7. 한계·리스크

- TLS MITM 대체 경로(한계 3번). 브라우저 내장 채증은 CDP 왕복을 유발하므로 보조 증거.
- CloakBrowser은 CAPTCHA를 해결하지 않음(벤더 명시). CAPTCHA 발생 시 1회 채증 후 중단. (r1·r2에서 미발생)
- 무료 키 동시 1세션: 실험 중 다른 세션 띄우면 실패.
- 배포본과 워크트리 코드 계보 상이(HEAD 0ea79b2 vs 배포 2583ca3). 인용 로그는 배포본 기준이며 하네스는 제품 코드를 불러오지 않아 영향 없음. 인용한 배포 로그는 15:05 로테이션으로 `current.log → current.log.1`에 보존되어 있음(구 REPORT 초안의 L24632-24633 인용은 로테이션 후에도 같은 번호로 유효함을 재확인).
- ③은 단 2회 관측(r1·r2) — 성공률·CAPTCHA 발생률 통계 주장 불가.
- 41P 아티팩트 항목 수 채증은 미수행(§4 비고).
- r1 실행 주체와 검증 주체가 다른 run(§5 상단) — 증거는 무결성 해시로 고정해 인계.
- 후속 반영 완료(12-04 카드 t_4d278e12, 리드 12-01 15:50 지시 이행): 23:15 크론 `korail-cooldown-expiry-prewarm`의 운영 경로 실측을 §4 ⑤열·§5-1로 추가했다. outcome=authenticated는 크론 보존 원문으로 확정이나, 로그인 submission 수준 필드(deferred/err_codes)와 신규로그인/세션재사용 구분이 어댑터 원문 로테이션 소실로 재검증 불가해 '크론 당시 기록' 등급으로 남는다(§4 비고). §6 판정은 불변.

## 8. 비밀값·예산 준수

- 비밀번호·쿠키·토큰 원문: stdout/커밋물/카드 코멘트 미포함(마스킹 규칙 자동화). 회원번호는 `1********0`, 회원 이름/고객번호는 원본 보존(gitignored)·리포트 마스킹. 라이선스 키(`cb_5f6…`, 0600, gitignored cloakhome/license.key) 원문 출력 없음.
- 철도 계정 로그인: 카드 예산 2회 이내 — **2회 소진(r1·r2), 잔여 0**. -8002 미발생으로 재시도 없음.
