# 공식 성공 조회의 인증 근거 갱신 참여 설계 (C안)

- 상태: 설계 문서. 코드 수정 없음. 반영 여부와 시점은 사용자 승인 후 결정 (카드 `t_8ba29cf0`).
- 기준 트리: `7d07b8a` (v1.5.8, A+B(`t_47c29c90`) 반영 후). 아래 파일/줄은 전부 이 트리에서 실측했다.
- 결정 필요 항목: 이 문서 7절의 권고안(A1~A3) 중 하나를 사용자가 선택한다.

## 1. 목적 · 범위 · 비목표

결제보류 후속 조회(payment_follow_up)처럼 이미 인증된 세션으로 공식 페이지를 성공적으로 읽은 사실은 "그 순간 세션이 서버에서 유효했다"는 근거가 되지만, 현재 이 성공은 인증 근거 시각(`last_verified_at`)을 갱신하지 않는다. 이 문서는 (a) 현재 근거 산출·소비 구조를 확정하고, (b) 공식 성공 조회를 근거 갱신에 참여시킬지의 정책(프로브와의 차등 포함)과 비용/영향을 정리하며, (c) 채택 시 구현 스케치를 제공한다.

비목표: 코드 수정(승인 후 별도 작업), 프로브·강등 로직 자체의 변경, SRT 세션 정책 변경, 실로그인·재배포·push.

## 2. 현재 구조 (실측)

### 2.1 `last_verified_at` 산출자 (korail auth actor)

| 사건 | `last_verified_at` | `last_used_at` | 위치 |
|---|---|---|---|
| 신규 로그인 성공 (액티브 세션 없음) | 갱신 | 갱신 | `auth_actor.py:366-370` |
| 재로그인 성공 (generation·지문 불일치 또는 fresh 증거 요구) | 갱신 | 갱신 | `auth_actor.py:394-399` |
| 공식 프로브 성공 (`/ebizweb/common/loginCheck` fetch, `cache: no-store`, `strResult=="SUCC"`·`h_msg_cd` 비어 있을 때만 성공) | 갱신 | 갱신 | `auth_actor.py:440-495`, `login_driver.py:1445-` |
| 세션 lease 재사용 (`acquire_session`) | 미갱신 | 갱신 | `auth_actor.py:330-345` |
| 인증 세션 재사용 분기 (`ensure_authenticated_session`) | 미갱신 | 갱신 | `auth_actor.py:377-386` |
| 결제보류 후속 공식 조회 (confirmation 읽기) | 미갱신 | **미갱신** | `korail_pydoll_browser.py:546-563` |

카드 전제 정정: 전제 조사(`t_75e68136`)에서는 결제보류 후속 조회가 "auth_actor.py:377-385에서 `last_used_at`만 갱신"한다고 보았으나, 실제 결제보류 후속 조회 경로(`read_reservation_detail`)는 `ensure_authenticated_session`을 거치지 않고 액티브 세션을 직접 읽어 **어떤 타임스탬프도 갱신하지 않는다**. `last_used_at`만 갱신되는 지점은 예약 흐름(프로브 직후의 재사용 분기)이며, 예약에서는 이미 직전 프로브가 `last_verified_at`을 갱신한 뒤라 근거 공백이 생기지 않는다. 즉, 문제는 카드가 가정했던 것보다 한 단계 더 약한 상태(무기록)다.

### 2.2 소비자 (KORAIL 근거 사슬)

- 어댑터 내부: 로컬 재사용 기한이 `last_verified_at + KORAIL_BROWSER_SESSION_REUSE_TTL_SECONDS`(기본 1800, `.env.example:140`) 기준(`auth_actor.py:253-260`)이며, 예열 시 프로브 여부도 같은 시각으로 판단한다(`auth_actor.py:613-646`).
- 사이드카 상태 스냅샷이 `last_verified_age_seconds`를 공개한다(`http.py:455-480`, `contracts.py:93-100`).
- API 세션 관리자(`provider_account_management/runtime.py`):
  - 현재 근거 인정: `READY` + 로컬 재사용 가능 + 경과 < `min(600초, KORAIL_SESSION_KEEPALIVE_SECONDS)` (기본 keepalive 300초, `config.py:80`·`runtime.py:81,216-225`).
  - 프로브 스케줄: 경과 ≥ keepalive 간격이면 도래한다(`runtime.py:200-214`).
  - 갱신 임계값: 재사용 창의 25%(최소 120, 최대 600, 창의 50% 이내)(`runtime.py:173-197`).
  - 근거 소멸 시 저장 상태 `authenticated` → `not_checked` 강등(`runtime.py:726-747`).
  - A+B(t_47c29c90): 수요가 없어도 설정 간격이 도래하면 프로브를 통과하며(A, `runtime.py:865-879`), 강등으로 인해 승격 근거가 소진되는 무한 루프를 '프로브 도래 시 수요 없는 재확인 진입'으로 차단한다(B, `runtime.py:749-796`).

### 2.3 결제보류 후속 조회의 실제 흐름

예약 성공 후 watch는 `PAYMENT_REQUIRED`가 되며, 이 상태는 keepalive 수요 집합에 없다(`session_keepalive.py:24-32`). 즉 결제보류 창은 정상적으로 수요가 0이며, 근거 유지는 A안(수요 무관 프로브)이 전담한다. 재확인 사다리는 30초/30초/2분/3분/5분 총 6회 상한이다(`reconciliation_policy.py:26-46`, v1.5.8 조정). 각 조회는 login-required 공식 페이지를 새로 탐색하며, 판독기가 경로와 인증 여부에 따라 증거를 확정한다.

- `/ticket/reservation/detail` (동일 세션 상세, `required_path_matched`) (`confirmation_reader.py:165-196`),
- `/ticket/reservation/list` + `official_read_completed` (`confirmation_reader.py:251-274`),
- `/ticket/myticket/list` (발권 목록. 경로가 `/ticket/login`이면 헤더 확인 후 인증 필요로 확정) (`confirmation_reader.py:351-400`).

경로가 `/ticket/login`이면 인증 필요 근거로 확정되며, 이 **부정** 근거는 이미 상태 강등 및 세션 폐기에 참여한다. 참여하지 않는 것은 **양성**(login-required 경로 성공) 쪽뿐이다.

## 3. C가 풀려는 문제와 A+B 이후 잔여 범위

A+B는 "유휴 시 근거가 노후화되어 강등된 뒤 아무도 재확인하지 않는다"는 사고(`2026-12-03`)를 방지한다. 남은 잔여 문제는 그보다 좁다.

1. **이중 비용**: 결제보류 창(약 10분)에서 프로브(loginCheck)와 공식 페이지 읽기가 동일한 사실을 각각 증거로 쌓는다. 읽기가 이미 세션 유효성을 증명함에도 불구하고, 프로브는 간격이 도래하면 별도의 요청을 보낸다(기본 300초 간격에서 약 11분 창당 최대 2회).
2. **프로브 공백 중 오강등**: 프로브가 백오프·tick 스킵(`AUTHENTICATING` 대기가드 등)으로 밀리는 동안, 읽기는 계속 login-required 페이지를 성공적으로 반환함에도 경과 시간이 300초를 넘어 `not_checked`로 강등되는 일시적 오분류가 가능하다. B안으로 자동 복구되지만 화면·점검에는 "미확인"이 잠시 나타난다. 백오프 값은 로컬 장애 시 5→60초, provider 판정 시 60→900초 상한(`runtime.py:76-85,328-341`), tick은 10초다.
3. **재사용 창 단절**: 서버는 유효한 세션이 로컬 재사용 기한(기본 1800초) 만료로 인해 폐기되거나 재로그인된다. 로그인 제출은 보호 간격(`macro_err1`)과 직결되는 문제이므로, 유효 증빙이 있음에도 기한이 늘어나지 않는 것은 로그인 제출을 불필요하게 앞당긴다.

서버 측 유휴 초기화는 `loginCheck`를 포함한 세션이 실린 요청이면 동일하게 작동하는 것으로 관측되었다(OPERATIONS.md 986행 부근, 11월 2일 실측). 페이지 읽기도 동일한 쿠키를 사용하므로 서버 세션은 읽기 성공으로 유지되지만, 로컬 근거만 이 사실을 알지 못한다.

## 4. 근거 강도: 프로브 vs 공식 성공 조회

| 축 | `loginCheck` 프로브 | login-required 페이지 읽기 성공 |
|---|---|---|
| 성격 | 능동·전용 엔드포인트 | 수동·부수적(조회 부수 효과) |
| 성공 판정 | 공식 JSON `strResult=="SUCC"`·`h_msg_cd` 비움. 403/429/파싱 실패는 성공 불인정 | exact 경로 일치(`detail`/`list`/`myticket`) + 인증 필요 판정 회피. `/ticket/login` 리다이렉트는 즉시 부정 |
| 위조 위험 | 거의 없음 (전용 부울) | 브라우저 캐시·SPA 잔존 화면으로 인증 필요 페이지를 읽을 위험이 있으나, 재탐색(`navigate_fresh`)과 exact 경로 검사로 완화. 예약 직후 동일 세션 상세는 예외적으로 컨텍스트가 확실함 |
| 요청 비용 | 세션당 시간당 약 12회(기본 300초) | 신규 요청 0 (이미 발생하는 조회) |
| 의미 | "서버가 인증 상태라고 답했다" | "서버가 로그인 요구 페이지를 로그인 없이 이 세션에 내주었다" |

강도 순서는 `능동 프로브 ≥ login-required 페이지 성공 > 페이지 미상관 이벤트`다. 두 양성 모두 서버가 동일한 세션 쿠키를 수락했다는 동일 종류·동일 시점의 증거이며, 약한 쪽이 강한 쪽의 용도(예: 예약 직전 신선도 확인)를 대체할 필요는 없다. 예약 직전 프로브는 어떤 채택안에서도 그대로 유지된다.

## 5. 옵션

| 안 | 내용 | 변경 표면 | 기대 효과 | 위험·비용 |
|---|---|---|---|---|
| C0 | 현상 유지. A+B가 사고는 차단했으며 잔여 문제는 일시적 오분류뿐임. 모니터링을 통해 재발 확인 시 승급 | 0 | 없음 | 3절 잔여 문제 그대로. 결제보류 창당 프로브 중복 유지 |
| C1 | **조건부 완전 참여**: 아래 6.1의 조건을 만족하는 confirmation 읽기 성공만 `last_verified_at`을 갱신(프로브와 동일 필드 사용, 프로브·로그인은 계속 독립 실행) | 어댑터 내부 + 근거 생성자 1곳. 사이드카→API 계약(필드)·스키마 변경 없음 | 3절 1~3번 전부 완화. 로그인 제출 감소(재사용 창이 유효 증빙 기준으로 늘어남) | "마지막 확인"의 의미가 '공식 검증'에서 '공식 증빙'으로 넓어짐 — 화면·문서 문구 동기화 필수. 증거 세탁(캐시 페이지) 리스크는 6.1 조건으로 제한 |
| C2 | 차등 참여: 별도 `last_attested_at`를 추가해 강등 억제에만 참여시키고, 재사용 창·프로브 스케줄은 프로브 기준 유지 | 사이드카 `contracts.py`·`http.py`·런타임 스냅샷·login_verification·고정 테스트 전체에 새 필드 관통 | C1과 억제 효과 유사 | 새 필드의 4중 계약(test_module_boundaries, schema contract 등) 대가. 이중 시계·강도 표기로 판정 로직이 늘고 신뢰할 근거가 갈라짐. 약한 근거를 위해 가장 비싼 선택 |
| C3 | API 런타임만 정지 감시: API 쪽이 확인 성공 사실을 받아 강등만 일시 보류 | 사이드카 모노토닉과 API 벽시계 도메인 불일치, API→레지스트리 새 경로 추가 | 강등 보류만 | 어댑터 재사용 창은 그대로라 3절 3번 미해결. 정본을 어댑터 밖으로 분리하는 첫 사례 |

## 6. C1 세부 설계 (채택 시)

### 6.1 증빙 조건 (fail-closed)

읽기 성공을 증빙으로 인정하는 조건은 판독기가 이미 확정한 사실만 재사용한다(새 판정 추가 없음):

1. 대상은 fresh 탐색된 목록 읽기로 한정: `/ticket/reservation/list` + `list_read_completed`(`confirmation_reader.py:260-274`) 또는 `/ticket/myticket/list` exact 경로 + `page_ready` + `malformed_card_count==0`(`confirmation_reader.py:386-397`).
2. 예약 직후 동일 세션 상세(`/ticket/reservation/detail`, `required_path_matched=True`)는 예약 흐름 직전 프로브가 이미 갱신하므로 **증빙에서 제외**(추가 효과가 없고 조건이 약함).
3. 인증 필요(`auth_required`)·불확실·보호 응답·로컬 read 거부는 어떤 경우에도 증빙이 아니다. 목록이 비어 있어도 경로는 login-required가 맞으므로 경로 조건이 우선한다(빈 목록 여부와 무관하게 증빙 인정).
4. 증빙 표시는 판독기가 증거 데이터클래스의 명시적 불리언(예: `session_attested: bool = False`)으로 전달한다(기본값 False, 생성 지점에서만 True). 어댑터 퍼사드(`read_reservation_detail`)가 True일 때만 auth actor의 새 메서드(예: `attest_official_session_read()`)를 호출해 `last_verified_at = last_used_at = now(monotonic)`로 갱신한다. 로그는 `KORAIL session attested by official read source=<상수>` 형태(경로 원문·쿠키·값 원문 미포함)로 남긴다.
5. `searches_started`는 올리지 않는다(목록 읽기는 조회 예산이 아니라 부수 효과임). 재사용 상한이 개수(기본 100, `.env.example:141`)에서 시간 중심으로 이동하는 것은 수용하되, 개수 상한은 그대로 유지한다.

### 6.2 반영 시 영향

- 강등: 결제보류 창에서 경과 시간이 읽기 성공으로 리셋되어 3절 (2)번의 일시적 오분류가 사라진다.
- 프로브: 창 안에서 간격 도래가 밀려 loginCheck가 창당 최대 2회 절감된다. 유휴 시 동작은 불변(읽기가 없으므로).
- 재사용 창: 앵커 이동으로 만료 450초 전 갱신 시점이 늦춰져 재로그인 제출 빈도가 감소한다. `session_refresh_threshold_seconds`의 창 추산(`age + remaining`)은 계속 자기 일관적이다(증거가 새로우면 창이 길게 측정되는 것이 옳다).
- 화면·점검: "마지막 확인" 시각이 수동 확인과 동일 필드에서 나오므로, 설정 화면 문구와 OPERATIONS 1040행 부근(현재 확인 근거 정의), 993행 부근(갱신 임계값 설명), POLICY_AND_SAFETY 40행 부근(상태의 근거)에 "login-required 공식 페이지 읽기 성공도 `last_verified_at`을 갱신한다"를 추가해야 한다(CHECKLIST 항목화). 문구는 반영 작업 시 docs 담당자와 다듬는다.

### 6.3 검증 계획 (반영 작업 시)

- 계약 테스트(RED 우선): (a) 목록 경로 성공 시 `last_verified_at`/`last_used_at` 갱신 및 snapshot age 리셋, (b) `auth_required`·불확실·로컬 거부·detail 경로에서 미갱신, (c) 어댑터 상태와 generation 불일치 시 미갱신, (d) 로그에 비밀값·경로 원문이 남지 않음.
- 회귀 테스트: `tests/test_provider_runtime.py`(강등/승격 시나리오), `test_korail_pydoll_confirmation_reader.py`, `test_korail_pydoll_browser_composition_shell.py`, `test_korail_sidecar_http.py`, `test_module_boundaries`(새 메서드 심볼 고정 대상 확인).
- 컨테이너 전체 스위트(`korail-test-container.sh`)와 ruff·ratchet·mypy 기준선 비교.
- 문서 동기화: OPERATIONS(2곳), POLICY_AND_SAFETY(1곳), CHECKLIST. 코드 수정 없이는 6.2 화면 문구를 변경할 필요가 없으므로 코드와 문서를 같은 커밋에 반영.

## 7. 권고와 판단 기준

현재 구조에서 A+B가 사고 경로를 차단했으며, 결제보류 창에서 어댑터가 살아 있는 한 근거를 유지하는 대책이 이미 존재한다. C의 가치는 사고 방지(필수)가 아니라 비용 절감과 일시적 오분류 제거(개선)에 있다.

- **A1 (권장)**: C1을 다음 기능 릴리스(1.5.9 이상)의 저우선 후보로 승인. 코드 수정 범위가 어댑터 내부 파일 2개, 계약 테스트, 문서 3곳이며, 신규 필드나 계약 추가가 없고 3절의 잔여 문제 3개를 모두 줄인다. 단, 아래 모니터링에서 일시적 오분류가 관측되지 않는다면 반영을 미루는 것도 합리적이다(우선순위: 낮음).
- **A2**: 모니터링 1회(아래 명령)를 실행하여 결제보류 창 안쪽에 강등 라인이 있으면 C1으로 승급하고, 없으면 C0로 종결한다. 카드 성격상 가장 비용이 적게 드는 결정이다.
- **A3**: C0로 확정 종결(모니터링 생략). 잔여 문제는 일시적 오분류뿐이며 B가 이를 자동 복구하므로 현상을 유지한다.

판단 기준 모니터링(배포 후 1~2주, 로그는 rotating `logs/api/current.log*` 전수 조사):

```bash
# 강등·프로브 시도/api 로그 — logs/api/current.log* 는 자동 회전 이력 포함
grep -c "Provider runtime session evidence expired" logs/api/current.log*
grep -c "Provider runtime session keepalive due provider=korail" logs/api/current.log*
# 프로브 성공/결과 분포는 어댑터 로그 (사이드카 프로세스)
grep -c "KORAIL login session probe completed" logs/korail-browser-adapter/current.log*
```

## 8. 비목표·컴플라이언스

- 이 문서를 기준으로 코드·Compose·문서를 변경하지 않았다(작업 브랜치 커밋은 문서 1건).
- 실제 철도 계정 로그인, 좌석 조회·예매·결제, 알림 발송을 수행하지 않았다.
- 이미지 재빌드·컨테이너 재생성·push를 하지 않았다. 검증은 파일 실측과 grep만 사용했다.