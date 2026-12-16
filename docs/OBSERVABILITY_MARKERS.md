# 로그인 제출 관측 마커 카탈로그

카드 t_6af54778(t_a2165599 조사 보고서 §9 파생)이 구현한 로그인 제출 관측 마커의
형식·출처·판별 용도를 고정하는 문서다. 목적은 다음 운영 로그인 시도가 **판별
자료**로 남게 하는 것이다. 제품 동작(제출 로직·재시도 정책·어드미션 판단)은
바꾸지 않으며, 모든 마커는 관측 전용이다 — 프로브·스냅샷·재증빙이 실패해도
클릭 디스패치와 로그인 판정은 그대로 진행된다(fail-open).

소스 단일 창고: `apps/api/src/rail_waitlist/korail_sidecar/pydoll/login_click_observability.py`
(프로브/스냅샷 스크립트·파서·상수). 관련 코드가 이 모듈 밖에서 같은 문자열을
중복 정의하지 않는다.

## 마커 카탈로그

모든 마커는 어댑터 파일 로그(`/logs/korail-browser-adapter/current.log*`)에
남는다. 값(입력값·비밀값)은 어떤 마커에도 싣지 않는다.

| 마커 형식 | 출력 지점 | 의미 | 판별 대상 |
| --- | --- | --- | --- |
| `KORAIL login click target check result=hit attempt=1\|2` | `pydoll/login_input_humanization.py::_confirm_click_target` | 디스패치 직전 `document.elementFromPoint`가 제출 버튼(또는 후손)임을 증명. `attempt=2`는 좌표 재조준 1회 후 적중 | H-B 반박 |
| `KORAIL login click target missed attempt=2 blocker_status=blocked\|empty blocker_tag=<토큰> blocker_id=<토큰> dispatched_at_reaimed_point=true\|false reaim_outcome=bounds_error\|dispatch_error\|probe_unreadable\|reprobed_missed` | 같은 곳 | 클릭 적중 실패 명시 관측. 재조준 후 그래도 어긋났는지, 디스패치가 어느 좌표에서 나갔는지 남긴다. `reaim_outcome`이 재조준 실패 유형을 가른다: `bounds_error`/`dispatch_error`는 원좌표를 유지하고(디스패치 미전송) 첫 프로브 증거를 싣으며, `probe_unreadable`은 두 번째 프로브를 읽지 못해 첫 프로브 증거를 싣되 누르는 좌표는 재조준 지점이고, `reprobed_missed`는 두 번째 프로브 증거를 싣는다 | H-B 확정 |
| `KORAIL login click target probe skipped reason=no_script_boundary\|evaluation_error` | 같은 곳 | 프로브를 실행할 수 없었음(증빙 부재 구분 — 적증 아님) | 증거 공백 구분 |
| `KORAIL login pre-click value attestation field=identity\|password result=preserved\|cleared\|error` | `pydoll/login_driver.py::_reattest_input_before_click` | 프리 제출 드미션(10~40s) 직후·클릭 직전, 입력창 값 존재를 불리언으로 재증빙(값은 CDP 내부에서 비교만 하고, 값을 반환·기록하지 않음). `cleared`가 드미션 중 초기화 증명 | H-C |
| `KORAIL login post-click DOM snapshot result=observed\|unreadable\|unavailable[ reason=timeout] form_present=<bool> error_text_present=<bool> dialog_present=<bool> overlay_present=<bool> active_element_tag=<토큰>` | `pydoll/login_driver.py::_observe_post_click_dom_snapshot` | 클릭 디스패치 1.5초 후 페이지 구조 상태. 4개 불리언과 활성 요소 태그만, 값 없음. 슬립+평가를 묶는 호출측 예산(`POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS`, 합계 2.5초) 초과 시 `unavailable reason=timeout`으로 강등된다 — 매달린 렌더러가 제출 반환을 붙잡지 못한다 | H-A(b)/H-D/H-E |
| `Provider sidecar request started\|failed\|completed event=provider_sidecar_request_* provider=KORAIL operation=verify_login\|prewarm_login request_id=<id>` | `korail_sidecar/client.py::_login_request` | 사이드카 로그인 호출의 상관 시작/종료 각 1줄(`confirm_reservation`과 동일 패턴, `REQUEST_ID_HEADER` 전송 포함) | 관측 공백 봉인 |

기존 마커(이번 카드에서 추가 없음, 결정 테이블에서 참조만 함):

- `KORAIL login session marker stage=restored_session present=true|false|unavailable`
  — 시도 시작 시 전용 프로필 세션 복원 상태.
- terminal observation `requests=[…]` — 제출 창 공식 요청 관측(기존 계측① 계열).
- `KORAIL login protection response …` / `KORAIL login dynapath response evidence …` — 보호·dynapath 응답 증거.

## 분기 판별 결정 테이블

배경 시계선(카드 t_7359451a 규명, 어댑터 로그 `current.log:5914/:5957/:5958`):
마지막 인증 프로브 `20:17:24.601997Z`(전용 프로필 세션, 제출 없는 프로브) →
세션 소실 한정창 `(20:17:24.605, 20:22:25.172]` KST → 첫 `logged_out`
`20:22:25.172370Z` + 전용 재기동 `20:22:25.836853Z`(`--restore-last-session`
이나 `logged_out` 복원 실패). 다음 시도에서 마커 조합으로 분기를 가린다:

| 관찰 조합 | 판정 |
| --- | --- |
| `click target missed` 존재 | **H-B(클릭 어긋남) 확정** — 차단 요소 토큰(`blocker_tag`/`blocker_id`)이 무엇을 가렸는지 지정 |
| `check result=hit attempt=1` + 재증빙 `preserved`×2 + 스냅샷 `form_present=true error_text_present=false dialog_present=false` + terminal `requests=[]` | **H-A(b)(사이트 클라이언트 계층의 침묵 제출 차단)** — 맞는 대상·산 입력·무반응 페이지가 함께 선 경우에만 |
| 재증빙 `cleared`(적어도 한 필드) | **H-C(드미션 중 입력 초기화)** — 클릭은 진행됐으므로 제출이 값 없이 나갔을 가능성 |
| 스냅샷 `form_present=false` 이거나 `result=unreadable\|unavailable` + 응답 마커·dynapath 증거 변화 | **H-D(사이트 채널/_markup 변경)** 스캔 대상 |
| 시작 시 `session marker stage=restored_session present=false\|unavailable` | 시계선의 **복원 실패 분기** — 시도 시작부터 로그아웃된 탭에서 출발했음을 기존 마커로 확인(신규 계측 중복 없음) |
| 위 조합 모두 무마커(프로브 skip·스냅샷 unavailable 포함) | **H-E(캡처 사각지대) 잔여** — 관측 자체가 못 본 것. 이 경우에만 P0-2(아래) 발화 검토 |

조인 기준: API 측 `provider_sidecar_request_*` 줄과 어댑터 측 마커 줄은 **같은
시도 축**으로 읽는다 — 요청 축은 `request_id`다: 사이드카 클라이언트가 로그인 호출 양쪽에
`X-Rail-Request-ID`를 보내고, 어댑터 측 verify-login/prewarm-login 핸들러가 같은 헤더를
바인딩한다(응답 헤더 에코 + 핸들러 로그 줄에 `request_id` 첨부 — 형제 엔드포인트와 동일
패턴, 리뷰 라운드 1 항목 4). 시도는 제출 시각 근접성으로 잇는다(제출 간격 게이트 30분이므로
겹칠 일이 없다). 시계선 재구성 시 어댑터 줄번호 근거(t_7359451a 방식)와 함께 남긴다.

## 비밀값 계약

- 마커에 싣는 것은 불리언·카운트·닫힌 상태 토큰·새니타이즈된 식별자뿐이다.
- 새니타이저(`sanitize_log_token`): 소문자 영숫자·`_`·`-` 최대 40자만 통과,
  그 외는 `other`, 값 없음은 `none`으로 강등. 입력값·쿠키·토큰·URL 원문·쿼리는
  어떤 경로로도 남지 않는다.
- 스냅샷 파서는 엄격하다: 4개 플래그가 실제 불리언이 아니면 `unreadable`로
  판정하고 추측하지 않는다(값 노출 위험보다 증거 누락이 안전).

## 라운드 2 관측 스크린샷 — 게이트 기본 off (하네스 우선)

사용자 지시(12-16)에 따른 적극적 시각 관측이다. 로그인 시도의 고정 시점 3곳에서
CDP `Page.captureScreenshot`(PNG, 뷰포트만)을 유한 예산(상한 3초·시도 타임아웃과 최솟값)으로
캡처한다. 판독(폼 값 유지 여부·제출 버튼 활성/누른 흔적·모달/오버레이/챌린지 출현·
리다이렉트 흔적)은 저장된 이미지를 오프라인 비전/휴먼 패스로 읽고, 아래 마커가 어느
시점에 무엇이 저장되었음을 증명한다.

- 스위치: `KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION`(정확히 true/false, 기본 off —
  꺼진 상태는 마커도 파일도 없이 비용 0). 저장 위치는 서비스 로그 바인드와 동일
  디렉터리(`APP_LOG_FILE` 파생, 보호 스크린샷 관례 미러). 보존 한도
  `KORAIL_BROWSER_LOGIN_SCREENSHOT_RETENTION`(기본 20, 상한 100, 오래된 것부터 정리).
- 파일명: `login-observation-<시점>-<KST타임스탬프>.png`, 비공개 쓰기(O_EXCL·0600),
  크기 8MiB 상한, PNG 매직 검증 실패는 부분 파일 없이 `failed`로 강등.
- 마커 행:

| 마커 | 출처 | 의미 |
|---|---|---|
| `KORAIL login screenshot observation moment=pre_input\|post_click\|give_up outcome=saved name=<파일> bytes=<n> sha256=<hex> path=<경로>` | `pydoll/login_screenshot_observability.py` | 시점별 증거 이미지 저장. 메타만, 값·비밀 없음 |
| 같은 앞부분에 `outcome=disabled reason=no_writable_log_dir` | 같은 곳 | 스위치는 켜졌으나 로그 바인드 사용 불가 |
| 같은 앞부분에 `outcome=failed reason=timeout` | 같은 곳 | 유한 예산 초과 강등 — 로그인 경로가 붙잡히지 않는다 |
| 같은 앞부분에 `outcome=failed reason=invalid_moment` | 같은 곳 | 프로그래밍 오류(닫힌 시점 어휘 밖) |
| 같은 앞부분에 `outcome=failed`(사유 없음) | 같은 곳 | 페이로드·쓰기 실패 — 원문 예외는 로그에 올리지 않는다 |

- 시점 어휘(닫힌 목록): `pre_input`=컨트롤 확인 후·입력 시작 전(기준 이미지),
  `post_click`=클릭 디스패치 성공 직후(DOM 스냅샷 마커와 같은 정리 경계 안),
  `give_up`=종단 실패 관찰 직전(관찰 창 만료·응답 실패 포함, 성공 경로는 침묵).
- 판별 활용: 다음 운영 시도에서 H-C(드미션 중 입력 소실)는 pre_input과 post_click
  이미지 비교로, H-A(b)/H-D(무반응 페이지·사이트 채널 변경)는 post_click 이미지와
  정적 조합 시그니처로, H-E(캡처 사각지대)는 give_up 이미지로 교차 확인한다. 이미지
  판독은 결정 테이블의 마커 조합 판정을 대체하지 않고 보강한다(동일 원칙).
- 전개: 더미 자격 증명 하네스에서 먼저 검증하고(실계정 소진 0), 확신 생긴 것만 운영
  경로에 상시화한다. 라이브 발화·운영 상시화(compose 환경변수 추가·재배포)는 모두
  별도 승인 대상이며 이번 카드에서 발화시키지 않는다. 호스트 Chromium 금지, 컨테이너
  캡처 후 워크스페이스 회수 관례를 유지한다.

## P0-2 원시 CDP 병행 캡처 — 계측① 구현 기반, 라이브 발화 검증만 (별도 승인)

원시 CDP 병행 캡처의 **구현은 계측①(t_f53ba897, 커밋 `98e7b2d`)이 소유한다**:
`pydoll/login_submission_raw_capture.py`가 같은 페이지 타깃의 두 번째 CDP 연결을
 열어 무필터로 수집하고, 비민감 집계 버킷 키는 (CDP 타입, HTTP 메서드, 호스트,
개수)뿐이다. 열림/닫힘은 제출 관측 창(`observe_login_submission`)에 결박되고
armed 마커의 원시 캡처 토큰으로 남는다. 이 카드(t_6af54778)는 같은 기능을
다시 구현하지 않으며(중복 정렬 — 리드 2026-12-16), 남은 것은 계측① 코드를
기반한 **라이브 병행 발화 검증**이다. 발화 자체(운영 컨테이너 재생성)는 원래
대로 사용자 승인 대상이며, 승인 뒤 확인 할 일:

- 배포 뒤 첫 제출 시점에서 armed 마커의 `raw_capture=` 토큰(open·closed 또는
  `unavailable`)과 창 종료 후 버퍼 크로스체크 줄
  (`outcome=compared|evicted|read_failed|unavailable`, discrepancy 신호)이
  남는지 확인한다.
- 집계 버킷에 호스트·메서드·타입·개수 외 값(URL 쿼리·본문·헤더·식별자)이
  없는지 마커 원문으로 재확인한다(위 비밀값 계약이 동일하게 적용된다).
- 원시 캡처가 제출 판정·어드미션·주입 시계 소비에 영향을 주지 않는지(증거 전용
  시계·제품 경로 불변) 계약 테스트와 운영 로그로 교차 확인한다.
- 관측기 커버리지와 무관한 와이어 요청 수 대조는 이 버킷 집계가 대신한다 —
  계측①의 드롭 요약(`dropped_type`/`dropped_host`/`dropped_method`)과 대조하면
  H-E(캡처 사각지대) 잔여를 가른다.

## 휴리스틱 면책

스냅샷의 오류 텍스트·다이얼로그·오버레이 셀렉터는 이 코드베이스가 이미 신뢰하는
셀렉터 계열(active tabpanel 경계, 공지 해제 `.layerWrap`, 하네스 검증
loading/spinner/dimmed/overlay 클래스 계열)을 재사용한 **구조 플래그 휴리스틱**이지
검증된 사이트 markup 계약이 아니다. 오탐·미탐이 가능하므로 다른 마커와
결합해 읽고, 단일 플래그만으로 가설을 확정하지 않는다.
