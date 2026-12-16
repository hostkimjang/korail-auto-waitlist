# 전용 프로필 위생 진단(B2) 보고서 — 읽기 전용 키·나이 리포트

- 카드: `t_8c2a7283` · 브랜치: `wt/t_8c2a7283` · 담당: maint-korail-api
- 측정 시각: 2026-12-16 20:43:32 KST(볼륨 스냅샷) / 20:58:06 KST(브라우저 수집)
- 대상: 운영 전용 브라우저 프로필 볼륨 `railwait-480d41e19c24db52761b7653_korail_browser_profile`
- 성격: 읽기 전용. 소스 코드 수정 0, 원본 볼륨 쓰기 0(`:ro`), 실계정 로그인 0, 코레일 실서버 접촉 0.

## 0. 결론 요약

- **위생 상태: 깨끗함.** 프로필에 남아 있는 BotManager 에이전트 키는 스크래핑 흔적 2종과 세션 식별자 2종뿐이며, 모두 최근 활동(최대 1.03일 전)의 결과물이다. 세대 간 나이 불일치가 없으며, 서로 모순되는 플래그도 발견되지 않았다.
- **`validateSessionId` 유효창 정정 확정:** 번들 원문 상수는 `15768e7`ms(=1,825일)와 `864e5`ms(=1일)다. 선결 카드 `t_8b6d3cfb` 방식B 스크립트가 기록한 182.5일은 환산 오류(10배 차이)였다. 해부 보고서 `t_b10d1ab6`의 정정값(창 ≈ 5년)이 코드 원문과 일치한다.
- **"낡은 sid의 합성 차단" 시나리오는 이번 배포에서 구조적으로 불가능하다.** 볼륨 초기일(2026-11-18) 기준 프로필 최대 나이는 약 28일로, 정정 전후 어느 유효창 하한(182.5일·1,825일)보다도 짧다. 실측 sid 나이도 1.025일로 두 창 모두 범위 내에 있으며, 판정 결과는 `PASS`다.
- **`BM-pending-post` 잔존 없음이 이중 확인되었다.** 볼륨 원시 바이트 스캔(아스키+UTF-16) 결과 0건이며, 브라우저 저장소 API 열람 결과(부재)와도 일치한다.
- **일관성:** 쿠키와 localStorage의 `BM-session-id` 값이 일치하며(`true`), `BM-login-id`는 양쪽 모두 빈 문자열이다(미로그인 상태와 정합). 세션 스토리지의 korail origin 키는 0개다.
- **추가 관찰:** §2.1D 표에 없던 사이트 계층 잔여 키 10종이 발견되었다(`deviceId`, `korail_client_secure_key`, base64(`www.korail.com`) origin 키, 32바이트 바이너리.blob 키 등). 상세 내용은 §5를 참조한다.
- **운영 활동 타임라인:** 12-15 20:2x KST에 sid가 생성된 후 12-16 10:53~10:56 KST에 재사용 활동(신규 `JSESSIONID`, 스크래핑 흔적 갱신)이 있었으며, 이후 변동은 없다. 세 번의 독립 측정에서 sid 생성 역산 시각이 7분 이내로 수렴한다(무회전 증거).

## 1. 방법 — 읽기 전용 2축 진단

### 축 1. 볼륨 모드 (`diag_volume_snapshot.py`)

일회성 컨테이너에 볼륨을 `:ro`로 마운트하고 `--network none`으로 실행한다. SQLite 쿠키 DB를 `mode=ro&immutable=1`로 열어 메타데이터만 조회하고(값은 길이만 확인), leveldb 원시 바이트에서 인벤토리 키의 존재를 아스키·UTF-16 양방향 인코딩으로 매트릭스화한다. 값 원문은 어떤 경로로도 출력하지 않는다.

### 축 2. 브라우저 모드 (`diag_browser_readonly.py`)

프로필 사본을 `--user-data-dir`로 사용하는 Chromium을 실행하고, 컨테이너 내부의 로컬 HTTPS 서버(자기서명 인증서)를 `--host-resolver-rules=MAP www.korail.com 127.0.0.1`로 매핑한다. 진단 페이지는 인라인 스크립트가 없는 정적 HTML로만 구성되어 BotManager 에이전트가 로드되지 않으며, 저장소는 프로필에 남은 상태 그대로 저장소 API를 통해 열람할 수 있다. 코레일 실서버에는 어떤 요청도 전송되지 않는다(`--network none` + 리졸버 매핑 + 외부 요청 0회인 정적 페이지).

### 비민감 규칙

키 이름·구조(최상위 종류·필드 이름·배열 길이)·길이(문자 수)·나이(일 단위 파생값)·플래그·불리언 정보만 기록한다. 쿠키·스토리지의 값 원문은 컨테이너 외부로 유출하지 않는다. sid 판정 시에도 원문이 아닌 파생값(base36 접두에서 역산한 나이일, 창 내외 여부, 접미사 길이)만 출력한다.

### 엔진 정체성

운영 환경과 동일한 이미지 `rail-waitlist-korail-browser-adapter:b46779e`를 사용했다. UA 실측값은 `HeadlessChrome/140.0.0.0`이다. 선결 카드 R1이 실험용 이미지 `v1.5.14`(Chrome 159)를 사용했던 것과 달리, 버전 교란 요인이 없다.

## 2. 정정 기록 — `validateSessionId` 유효창

번들 원문(`botmanager-browser-agent.js` @176384, 정적 분석 산출물)의 검증식은 다음과 같다.

```js
// 개략: 접두=base36 생성시각 parseInt(base36), 접미사=하이픈 뒤 두 번째 조각
!(n < a - 15768e7 || n > a + 864e5 || !o || o.length < 8)
// 위반 시 합성(synthetic) 판정: "Invalid session_id: timestamp out of range"
// + 리다이렉트 + throw. 초기화 체인(@204599)에서 sid 결손이면 검증 자체를 건너뛴다.
```

이를 환산하면 유효창은 `[now − 157,680,000,000 ms, now + 86,400,000 ms]` = **[now − 1,825일, now + 1일]**이다. `t_8b6d3cfb`의 `inspect_volume.py`가 상수화한 `SID_WINDOW_BACK_DAYS = 182.5`는 동일한 상수를 10배 작게 환산한 값이다(해당 스크립트 주석에도 "약 182.5일 전 ~ 1일 후"로 기록되어 있음). 해당 카드의 정성적 결론("내용 축적 Generation이 어떤 창에도 구조적으로 도달할 수 없음")은 정정 후에도 동일하게 유지되며, 수치적 근거는 본 정정값으로 대체한다. 해부 보고서 §2.1E의 정정(창 ≈ 5년)이 코드 원문과 일치함을 확인했다.

sid의 생성 규칙 또한 동일한 번들에서 확인했다. `Q()`는 `<Date.now().toString(36)>-<floor(1e3*performance.now()).toString(36)>+무작위 base36 12자` 형태를 생성하며, `F()`는 쿠키 우선 이중 저장소 리더(불일치 시 쿠키를 채택하고 localStorage를 갱신하며, 결손 시 상호 보완함. 쿠키 수명은 365일)다. 측정된 sid(총 25자, 하이픈 1개, 접미사 16자, 접두 base36)는 이 규칙과 구조적으로 일치한다.

## 3. 키 인벤토리 매트릭스 — §2.1D 전 키 + 번들 추가분

총 22개 키(§2.1D 표 16종 + 번들 상수 테이블에서 추가 확인된 6종)를 볼륨 원시 스캔과 브라우저 API 양쪽으로 대조했다. 아래 표에서 "원시"는 볼륨 leveldb 바이트 스캔을, "API"는 브라우저 저장소 열람 결과를 의미한다.

### 3-1. 실재 키 4종 (§2.1D 대비 전부 존재, 이중 확인 일치)

| 키 | 저장소 | 구조 | 나이(파생) | 비고 |
|---|---|---|---|---|
| `BM-session-id` | 쿠키+localStorage | 비JSON 원시 문자열 25자 | 임베디드 시각 나이 1.025일 | 양쪽 값 일치(`true`). 생성 추정 12-15 20:2x KST |
| `BM-login-id` | 쿠키+localStorage | 빈 문자열(0자) | 생성 1.01일 전 | 양쪽 모두 값 없음 — 미로그인 상태와 정합 |
| `bm_scraping_nav_history` | localStorage | JSON 배열 10건, 항목 `{timestamp,url}` | 항목 나이 0.418~0.419일 (최근 항목 ≈ 12-16 10:56 KST) | 스크래핑 흔적 — 가장 최근 운영 활동과 동시대 |
| `bm_scraping_prev_interaction` | localStorage | JSON 객체 9필드(`clickCount,deviceType,domTextLength,dwellTime,mousemoveCount,scrollCount,timestamp,touchCount,url`) | 미측정(단일 객체, 값 미출력 설계) | 직전 상호작용 요약 1세대 |

### 3-2. 부재 키 18종

다음 키들은 볼륨 원시 스캔과 브라우저 API 양쪽 모두에서 존재하지 않는 것으로 확인되었다(두 방식의 부재 판정이 일치함).

- 클릭 계열: `BM-clickRate`, `BM-clickRateSummary`, `BM-clickTimes`, `BM-lastClickTime` — R1의 "휴먼 클릭 행동 부재" 판정과 정합
- 캡차 계열: `bm-captcha`, `bm_cap_ok`
- 세션 별칭 계열: `bm_sid`, `spf_sid_key` (쿠키에도 없음)
- **`BM-pending-post`** — 카드 점검 항목. 잔여 없음(§4-2)
- 상태·설정 계열: `BM-sp-current`, `BM-screen-urls`, `nnbk_state`, `BM-agent-config`, `BM-devtools-whitelist`, `developer-tools`, `BM-cookie-initialized`, `x-botmanager-location`, `BM-browser-agent-1.9.1`

주석: 볼륨 원시 스캔만으로는 leveldb 압축 블록의 사각지대가 남을 수 있으므로, 위 부재 결론은 브라우저 API 열람 결과와 교차 확인하여 확정했다. 반대로 API상에는 없더라도 원시에 흔적이 남을 수 있는 케이스는 이번 데이터에서 발견되지 않았다(양측 모두 4개의 실재 키가 정확히 일치함).

## 4. 점검 항목별 판정

### 4-1. 낡은 sid → 합성 차단 회피 (`validateSessionId` 유효창)

**판정: 회피 확인 + 구조적 불가능성 입증.**

실측 데이터(sid_analysis, 파생값만 사용):

| 저장소 | 총 길이 | 하이픈 | 접두 base36 | 임베디드 나이 | 접미사 길이 | 창 내 여부 | 판정 |
|---|---|---|---|---|---|---|---|
| 쿠키 `BM-session-id` | 25자 | 1개 | 예 | 1.025일 | 16자 (요구 ≥8) | 내부 (`[−1825일, +1일]`) | `PASS` |
| localStorage `BM-session-id` | 25자 | 1개 | 예 | 1.025일 | 16자 | 내부 | `PASS` |

구조적 논증: 프로필 볼륨의 초기일은 2026-11-18(R1 관찰)이므로, 이번 배포의 sid가 가질 수 있는 최대 나이는 약 28일이다. 정정 전 유효창 하한(182.5일)조차 프로필 수명보다 6배 이상 길고, 정정값(1,825일)은 65배 이상 길다. 즉, 이번 배포에서 timestamp 창 위반은 정상적으로 생성된 sid로는 구조적으로 도달할 수 없으며, 합성 차단 분기는 수작업 주입이나 시계 이상 같은 비정상적인 경우에만 작동한다.

수명선 정합성(세 번의 독립 측정):

| 측정 | 시각(KST) | 출처 | sid 나이 | 생성 역산 |
|---|---|---|---|---|
| R1 볼륨 inspect | 12-16 18:15 | `t_8b6d3cfb` `volume_inspection_b1.json` | 0.91일 | 12-15 20:24:36 |
| B2 볼륨 스냅샷 | 12-16 20:43:32 | `volume_snapshot.json` | 1.01일 | 12-15 20:29:08 |
| B2 브라우저 수집 | 12-16 20:58:06 | `browser_readonly.json` | 1.025일 | 12-15 20:22:06 |

생성 역산 시각의 차이는 7.0분이다(반올림 및 측정 오차 범위 내). 이는 sid가 12-15 저녁 이후 한 번도 회전하지 않았다는 증거이며, 쿠키 생성 나이(1.01일)와 LS 임베디드 나이(1.025일) 사이의 0.015일 차이 또한 동일한 오차 범위 내에 있다.

### 4-2. `BM-pending-post` 잔존

**판정: 잔여 없음(이중 확인).**

- 볼륨 원시 스캔: 아스키·UTF-16 양방향 인코딩 모두 0건(인벤토리 매트릭스 전체에서 유일하게 양측 모두 흔적이 없는 위험 후보).
- 브라우저 API: `localStorage.getItem` 부재, 세션 스토리지 0개, 쿠키(JS 가시분 및 sqlite 전체 행 대상) 부재.

번들 정적 분석 결과 `BM-pending-post`는 localStorage JSON 키(쓰기 `H()`/읽기 `G()`, 파싱 실패 시 삭제)로 확인되므로, 이번 부재는 "대기 중인 POST 요청이 없다"는 것을 의미한다. 보고서를 읽는 이가 오해할 수 있는 지점이므로 명기한다.

### 4-3. 키 나이 불일치

**판정: 불일치 없음.** 실재하는 4종의 키가 모두 단일 세대(≤1.03일)에 속하며, 쿠키↔LS 쌍(`BM-session-id`, `BM-login-id`)의 값 일치 여부(불리언)가 모두 `true`다. 사이트 계층 쿠키(`WMONID` 16.08일, `_dts` 15.13일, `JSESSIONID` 0.41일=session)는 에이전트 계층과 수명 주기가 다른 별개의 계층이므로 혼동 대상이 아니다.

## 5. 추가 관찰 (카드 범위 외 — 기록 가치)

### 5-1. 사이트 계층 잔여 키 10종 (§2.1D 표에 없던 것)

브라우저 API 열람 결과 korail origin의 localStorage 전체 키 14개가 확인되었으며, 그중 에이전트 키 4개를 제외한 10개가 사이트 계층 잔여물이다.

| 키 | 구조 힌트(이름 메타) |
|---|---|
| `deviceId` | 이름만 기록(구조 미수집 — 한계 §8-1) |
| `korail_client_secure_key` | 이름만 기록 |
| `LS_TICKET_GENERAL` | 이름만 기록 — ticket 기능 상태 추정 |
| `loginSessionType` | 이름만 기록 |
| `recentlySearchList` | 이름만 기록 — 최근 검색 흔적(사용자 행동 잔여) |
| `cleared-000000` | 이름만 기록 — `cleared-` 접두 + 0 6개 |
| `d3d3LmtvcmFpbC5jb20` | base64 디코딩 시 정확히 `www.korail.com` — origin 인코딩 키 패턴 |
| `Q4a5LsP0pcFPgq5bIDWX7SErNwponRPyKfgGZteGdIA=` | base64 디코딩 시 32바이트 이진 데이터(텍스트 아님) — 키 이름 자체가 이진 블롭 |
| `뗵덓늳눣담록듕뭄뗤똩` (10음절) | 비ASCII 키. CP949 역인코딩(`8bf488f6...`, 16바이트) 후 UTF-8 디코딩 불가 — 인코딩 경로 미규명 |
| `뗵덓뎃딥뜧낤둊쀊` (8음절) | 동일 패턴(`8bf488f6b5ab...`, 8바이트) — 미규명 |

한글 음절 키 2종은 저위험 관찰 사항으로만 기록한다(저장된 키 이름의 인코딩 위생 문제일 가능성이 있으며, 값이나 기능에 미치는 영향은 확인되지 않음).

### 5-2. 세션 스토리지 확인

korail origin의 sessionStorage 키는 0개다. R1(`t_8b6d3cfb`)이 볼륨 스캔에서 기록한 SS "korail 히트 136건"은 `.letskorail.co` 도메인 문자열이 "korail" 부분 일치에 걸린 것으로, 해부 보고서가 이미 지적한 서브스트링 혼동과 같은 계열이다. 브라우저 API 열람을 통해 이 의심을 확정했다.

### 5-3. 프로필 기동 견고성 — 풀 사본 SIGTRAP

헤드리스 Chromium으로 풀 사본(529MB, 세션 복원 파일·캐시 포함)을 실행하면 즉시 종료(SIGTRAP, 코어 덤프)된다. 반면 최소 사본(`Local State`, `Default/Preferences`, `Default/Cookies*`, `Default/Local Storage`, `Default/Session Storage`만 포함 — 488KB)에서는 정상적으로 기동한다. 본 진단의 측정 대상(쿠키·localStorage·sessionStorage·Preferences)은 최소 사본에 모두 포함되므로 데이터 신뢰성에는 손실이 없다. 유발 디렉터리(세션 복원 파일 vs 캐시 계열)를 특정하지는 못했으나, 후속 조사 가치는 낮다(운영본은 운영 엔트리포인트 경로로 기동하므로 실험 사본 재현 전용 이슈임).

### 5-4. 운영 활동 타임라인

12-16 10:53 KST에 모든 쿠키의 최근 접근 시각이 동시에 갱신되었고(`last_access` 0.41일), 10:56:11 KST에 스크래핑 항적 최신 항목이 기록되었으며, 같은 날 아침에 `JSESSIONID`(session 쿠키)이 신규 생성되었다. 즉, 운영 어댑터가 12-16 오전에 브라우징 세션을 1회 실행했으며, 12-15 저녁에 생성된 sid를 회전 없이 재사용했다. 스냅샷(20:43)과 수집(20:58) 사이의 원본 볼륨은 변동이 없었다(localStorage leveldb 총 바이트 184,171B가 R1 측정값과 동일).

## 6. 예산 준수 감사

| 항목 | 실적 |
|---|---|
| 코레일 실서버 접촉 | 0회 — 전 컨테이너 `--network none`, 리졸버 매핑, 외부 요청 0인 정적 페이지 |
| 실계정 로그인 | 0회 |
| 원본 볼륨 쓰기 | 0회 — 전 볼륨 마운트 `:ro`, 사본은 호스트 측 `cp -a` |
| 운영 컨테이너 재시작 | 0회 — 일회성 컨테이너만 기동(총 12회: 스냅샷 1, 사본 1, 수동 프로브 4, pydoll 시도 6) |
| 시크릿 원문 출력 | 0회 — 값 길이·파생 나이·불리언만 출력 |
| 라이브 브라우저 | 성공 수집 1회(시도 6). 시도 1~5는 기동 및 직렬화 실패로 데이터를 수집하지 못했으며, 그중 시도 5만 인라인 스크립트 없는 진단 페이지를 로드했다(외부 요청 0, 에이전트 스크립트 0) |
| 스크린샷 비전 검사 | 해당 없음 — 본 진단은 텍스트 JSON이며 UI 관찰을 대상으로 하지 않음(R1 규범의 UI 항목과 무관) |

실패 시도 감사 체인은 부록 A에 모두 기록했다(원인·조치·잔재물 파일명 포함).

## 7. 산출물과 재현

워크트리 `logs/t_8c2a7283/`(gitignore 영역 — 커밋은 `git add -f`로 한정):

- 스크립트: `diag_volume_snapshot.py`, `diag_browser_readonly.py`, `diag_serve/__b2_diag.html`
- 증거: `volume_snapshot.json`, `browser_readonly.json`, 각 `.stderr.log`, `copy_run.log`, 실패 감사 5쌍(`browser_readonly_FAILED-attempt1~5-*`)
- 무결성: `SHA256SUMS`

재현 커맨드(최종 성공 체인, `$L` = 워크트리 `logs/t_8c2a7283`, `$REPO` = 저장소 루트):

```bash
# 1) 볼륨 스냅샷 (:ro, 네트워크 없음)
docker run --rm --network none \
  -v railwait-480d41e19c24db52761b7653_korail_browser_profile:/src:ro \
  -v "$L:/work" \
  --entrypoint /opt/venv/bin/python rail-waitlist-korail-browser-adapter:b46779e \
  /work/diag_volume_snapshot.py > "$L/volume_snapshot.json" 2> "$L/volume_snapshot.stderr.log"

# 2) 프로필 사본 + 최소 사본 (풀 사본은 헤드리스 SIGTRAP — §5-3)
docker run --rm --network none --user 0 \
  -v railwait-480d41e19c24db52761b7653_korail_browser_profile:/src:ro \
  -v "$L:/dst" \
  --entrypoint sh rail-waitlist-korail-browser-adapter:b46779e -c '
    set -e; mkdir -p /dst/profile_copy; cp -a /src/. /dst/profile_copy/
    rm -f /dst/profile_copy/SingletonLock /dst/profile_copy/SingletonCookie /dst/profile_copy/SingletonSocket'
mkdir -p "$L/profile_minimal/Default"
cd "$L/profile_copy"
cp -a "Local State" "$L/profile_minimal/"
cp -a Default/Preferences Default/Cookies Default/Cookies-journal "$L/profile_minimal/Default/" 2>/dev/null || true
cp -a "Default/Local Storage" "Default/Session Storage" "$L/profile_minimal/Default/"

# 3) 브라우저 수집 (로컬 HTTPS + 호스트 리졸버 — 코레일 실서버 접촉 0)
docker run --rm --init --shm-size=1g --network none --user 0 \
  --security-opt seccomp="$REPO/infra/docker/playwright-seccomp-v1.55.0.json" \
  -v "$L:/work" -e B2_PROFILE_DIR=/work/profile_minimal \
  --entrypoint sh rail-waitlist-korail-browser-adapter:b46779e -c '
    openssl req -x509 -newkey rsa:2048 -nodes \
      -keyout /tmp/b2_diag_key.pem -out /tmp/b2_diag_cert.pem -days 1 \
      -subj "/CN=www.korail.com" -addext "subjectAltName=DNS:www.korail.com" >/dev/null 2>&1 &&
    exec /opt/venv/bin/python /work/diag_browser_readonly.py \
      > /work/browser_readonly.json 2> /work/browser_readonly.stderr.log'
```

주의: 사본 기동 전 `Singleton*` 잠금 제거는 스크립트에 내장되어 있다(실패 시도가 잠금을 남기는 함정 — 부록 A 참조). 풀 사본(529MB)은 증거 추출 후 삭제하였고, 최소 사본(488KB)은 검토용으로 보존했다. 재현 시 2)의 복사 명령으로 다시 생성하면 된다.

## 8. 한계

1. **추가 키 10종의 구조·나이 미수집** — 인벤토리 열람 대상은 §2.1D+번들 추가분 22개로 고정하였으며, 사이트 계층 키는 이름 수준만 기록했다. 값 원문을 피하는 설계상 한 번의 열람으로 종료했다(라이브 브라우저 예산 준수).
2. **한글 음절 키의 인코딩 사고 경로 미규명** — CP949 역변환이 UTF-8로 성립하지 않아 이중 인코딩 가설도 배제되지 않았다. 기능적 영향은 확인되지 않았다.
3. **풀 사본 SIGTRAP의 유발 디렉터리 미특정** — 최소 사본을 통한 우회 진단은 완료되었다.
4. **단일 시점 관측** — 12-16 20:58 KST 기준 스냅샷이며, 이후의 프로필 변화는 관측하지 않았다.
5. **시도 4(headed+풀 사본)의 실패 원인 미규명** — 같은 시점에 수동 headed 프로브를 수행하지 않아 "profile 내용 × headed 상호작용"과 "CDP 계층"을 분리하지 못했다. 다만 이는 최종 성공 체인(최소 사본+헤드리스)에는 영향을 주지 않는다.

## 부록 A — 실패 시도 감사 체인 (브라우저 모드)

| 시도 | 구성 | 결과 | 원인 | 조치 |
|---|---|---|---|---|
| 1 | 헤드리스+풀 사본 | `ArgumentAlreadyExistsInOptions: --no-first-run` (기동 전) | pydoll `BrowserOptionsManager.add_default_arguments`가 `--no-first-run`·`--no-default-browser-check` 기본 주입 | 중복 인자 제거 |
| 2 | 헤드리스+풀 사본 | `FailedToStartBrowser` (기동 타임아웃) | 추정: 헤드리스×풀 사본 SIGTRAP 즉시 종료 — 직후 수동 프로브에서 시점 일치 잠금(`ef7a4f59ca97:10`) 발견 | 잠금 제거 내장 + `start_timeout=120` |
| 3 | 헤드리스+풀 사본 | `WebSocketConnectionClosed` | 잠금은 제거되었으나 동일한 즉시 종료 크래시 발생(수동 프로브 A/A2가 SIGTRAP+코어 덤프 확인) | 최소 사본 격리 실험 |
| 4 | headed+Xvfb+풀 사본 | `FailedToStartBrowser` (기동 타임아웃) | 미규명(§8-5) | 풀 사본 포기, 최소 사본 전환 |
| 5 | 헤드리스+최소 사본 | 수집 실행됨, `rc=2 origin_mismatch` | 페이지 로드 및 JS 실행은 성공했으나 pydoll이 객체 결과를 CDP RemoteObject 서술자(objectId)로 반환 | JS를 `JSON.stringify` 반환으로 전환 + 원본 응답 헤더 기록 |
| 6 | 헤드리스+최소 사본 | **성공 `rc=0`, origin `https://www.korail.com`** | — | 최종 증거 |

수동 Chromium 프로브 4회(저장소 열람 없음, `about:blank` 더미 출력만): 잠금 오류 확인(exit 21), SIGTRAP 채증(exit 133+코어 덤프), fresh 프로필 정상 확인, 최소 사본 정상 확인. 전부 `--network none`.

잔재물: `browser_readonly_FAILED-attempt1-args.*`(인자 충돌), `-attempt2-singleton.*`(잠금), `-attempt3-headless-ws.*`(크래시), `-attempt4-headed-timeout.*`(미규명), `-attempt5-remotedescriptor.*`(직렬화).

## 부록 B — 쿠키 인벤토리 메타 (12종 중 korail 5종 상세)

볼륨 스냅샷(20:43:32 KST) 기준. 값은 길이·나이·플래그만 표시.

만료(나이) 표기 규약: 원본 `expires_utc_age_days`는 음수=미래 만료(잔여 일수), 양수=지남(만료 경과)이며, 표는 잔여 일수를 양수(+N.N일)로 표시한다. 규약 앵커: `BM-session-id` 생성 1.01일 전 + 잔여 363.99일 = 수명 365.0일(번들 문서 쿠키 수명 365일과 일치).

| 호스트 | 이름 | 영속 | secure | httpOnly | 생성(나이) | 만료(나이) | 최근 접근 |
|---|---|---|---|---|---|---|---|
| `.korail.com` | `BM-session-id` | 예 | 예 | 아니오 | 1.01일 전 | +363.99일 | 0.41일 전 |
| `.korail.com` | `BM-login-id` | 예 | 예 | 아니오 | 1.01일 전 | +364.59일 | 0.41일 전 |
| `www.korail.com` | `JSESSIONID` | 아니요(session) | 아님 | 예 | 0.41일 전 | — | 0.41일 전 |
| `www.korail.com` | `WMONID` | 예 | 아님 | 아니오 | 16.08일 전 | +349.3일 | 0.41일 전 |
| `www.korail.com` | `_dts` | 아니요(session) | 아님 | 아니오 | 15.13일 전 | — | 0.41일 전 |

나머지 7종은 google(3)·youtube(4) 호스트의 서드파티 쿠키로, korail origin 판정에 영향을 주지 않는다(상세 메타는 `volume_snapshot.json`). `WMONID`는 만료까지 약 349.3일이 남은 유효 쿠키다. 수명 ≈365일(생성 16.08일 전 + 잔여 349.3일)로 번들 문서 쿠키 수명(365일)·전형적 Google 쿠키 수명과 일치하며, 사이트 계층 쿠키의 만료·수명 관리는 에이전트 위생 판정과는 무관하다(유효 쿠키라는 점이 `사이트 계층≠에이전트 위생` 논지를 오히려 강화한다).
