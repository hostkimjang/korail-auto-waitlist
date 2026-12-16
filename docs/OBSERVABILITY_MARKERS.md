# 로그인 제출 관측 마커 카탈로그

카드 t_6af54778(t_a2165599 조사 보고서 §9 파생)이 구현한 로그인 제출 관측 마커의
형식·출처·판별 용도를 고정하는 문서다. 목적은 다음 운영 로그인 시도가 **판별
자료**로 남게 하는 것이다. 제품 동작(제출 로직·재시도 정책·어드미션 판단)은
바꾸지 않으며, 모든 마커는 관측 전용이다 — 프로브·스냅샷·재증빙이 실패해도
클릭 디스패치와 로그인 판정은 그대로 진행된다(fail-open).

소스 단일 창고: `apps/api/src/rail_waitlist/korail_sidecar/pydoll/login_click_observability.py`
(클릭 프로브·포스트 클릭 스냅샷·실패 시점 모달 프로브 스크립트·파서·상수). 관련 코드가
이 모듈 밖에서 같은 문자열을 중복 정의하지 않는다.

## 마커 카탈로그

모든 마커는 어댑터 파일 로그(`/logs/korail-browser-adapter/current.log*`)에
남는다. 값(입력값·비밀값)은 어떤 마커에도 싣지 않는다.

| 마커 형식 | 출력 지점 | 의미 | 판별 대상 |
| --- | --- | --- | --- |
| `KORAIL login click target check result=hit attempt=1\|2` | `pydoll/login_input_humanization.py::_confirm_click_target` | 디스패치 직전 `document.elementFromPoint`가 제출 버튼(또는 후손)임을 증명. `attempt=2`는 좌표 재조준 1회 후 적중 | H-B 반박 |
| `KORAIL login click target missed attempt=2 blocker_status=blocked\|empty blocker_tag=<토큰> blocker_id=<토큰> dispatched_at_reaimed_point=true\|false reaim_outcome=bounds_error\|dispatch_error\|probe_unreadable\|reprobed_missed` | 같은 곳 | 클릭 적중 실패 명시 관측. 재조준 후 그래도 어긋났는지, 디스패치가 어느 좌표에서 나갔는지 남긴다. `reaim_outcome`이 재조준 실패 유형을 가른다: `bounds_error`/`dispatch_error`는 원좌표를 유지하고 첫 프로브 증거를 싣는다 — `dispatch_error` 만료는 재조준 hover의 적용 미확정이다(디스패치가 나갔을 수 있음), `probe_unreadable`은 두 번째 프로브를 읽지 못해 첫 프로브 증거를 싣되 누르는 좌표는 재조준 지점이고, `reprobed_missed`는 두 번째 프로브 증거를 싣는다 | H-B 확정 |
| `KORAIL login click target probe skipped reason=no_script_boundary\|evaluation_error` | 같은 곳 | 프로브를 실행할 수 없었음(증빙 부재 구분 — 적증 아님) | 증거 공백 구분 |
| `KORAIL login pre-click value attestation field=identity\|password result=preserved\|cleared\|error` | `pydoll/login_driver.py::_reattest_input_before_click` | 프리 제출 드미션(10~40s) 직후·클릭 직전, 입력창 값 존재를 불리언으로 재증빙(값은 CDP 내부에서 비교만 하고, 값을 반환·기록하지 않음). `cleared`가 드미션 중 초기화 증명 — 판정은 비교가 실제로 실행된 경우만 `preserved`/`cleared`이고, CDP 오류 응답·필드당 예산(`PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS`, 2초) 초과·판독 불가 모양은 `error`로 분리된다(Card t_e12aa556: 프로토콜 실패가 H-C 증거로 오인되지 않는다) | H-C |
| `KORAIL login post-click DOM snapshot result=observed\|unreadable\|unavailable[ reason=timeout] form_present=<bool> error_text_present=<bool> dialog_present=<bool> overlay_present=<bool> active_element_tag=<토큰>` | `pydoll/login_driver.py::_observe_post_click_dom_snapshot` | 클릭 디스패치 1.5초 후 페이지 구조 상태. 4개 불리언과 활성 요소 태그만, 값 없음. 슬립+평가를 묶는 호출측 예산(`POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS`, 합계 2.5초) 초과 시 `unavailable reason=timeout`으로 강등된다 — 매달린 렌더러가 제출 반환을 붙잡지 못한다 | H-A(b)/H-D/H-E |
| `KORAIL login modal observation result=observed\|unreadable\|unavailable[ reason=timeout] modal_present=<bool> modal_family=guidance\|dialog\|none code_class=<토큰>` | `pydoll/login_driver.py::_observe_login_modal_dom`(스크립트·파서·상수는 위 단일 창고 모듈) | 제출 실패 관측 줄 직후 1회, 실패 시점 페이지의 모달 등가 상태. 고지 계층(`.layerWrap.emer_pop`)·역할 대화상자 셀렉터 계열의 가시 노드 유무와 그 텍스트에서 닫힌 사전을 훑은 거부 코드 등급만 — 모달 원문은 페이지 밖으로 내보내지 않는다. 호출측 예산(`MODAL_DOM_PROBE_BUDGET_SECONDS`, 합계 2.5초) 초과 시 `unavailable reason=timeout`으로 강등된다 | 모달 경로(-8003) 거절 vs 와이어 무음(α/β) |
| `Provider sidecar request started\|failed\|completed event=provider_sidecar_request_* provider=KORAIL operation=verify_login\|prewarm_login request_id=<id>` | `korail_sidecar/client.py::_login_request` | 사이드카 로그인 호출의 상관 시작/종료 각 1줄(`confirm_reservation`과 동일 패턴, `REQUEST_ID_HEADER` 전송 포함) | 관측 공백 봉인 |
| `KORAIL login input humanized chars=%d duration_ms=%d` | `pydoll/login_input_humanization.py` | 필드 단위 휴먼 리듬 타이핑 실측 — 글자 수와 총 소요 밀리초. 입력한 글자 자체는 남기지 않는다 | B1-b 입력 동급화 확인(t_7a94fc76) |
| `KORAIL login click humanized points=%d move_ms=%d` | 같은 곳 | 사람 손 클릭 궤적 실측 — 경유 점 개수와 이동 시간 밀리초 | B1-a 클릭 동급화 확인(t_7a94fc76) |

DOM 스냅샷·관측 스크린샷·클릭 타깃 프로브·프리 클릭 값 재증빙·실패 시점 모달 프로브의
CDP 평가는 호출측 시간 초과나 외부 취소 시 해당 명령 ID의 pydoll 대기 등록만 정리한다
(Card t_e12aa556: 클릭 프로브와 값 재증빙도 같은 정리 경계를 타며, 반복 미스 후에도
대기 등록 잔류는 0이다. 실패 시점 모달 프로브는 카드 t_a089ede3에서 같은 경계를 탄다).
늦은 응답은 무시하며 같은 연결의 다른 명령과 제출 창은 건드리지 않는다. 프로브와 재조준의
추가 관찰 호출은 호출측 예산(`CLICK_TARGET_PROBE_TIMEOUT_SECONDS`,
`CLICK_TARGET_REAIM_BUDGET_SECONDS`) 안에 묶인다. 그 상한은 호출측에서 강제된다 —
관측 명령은 독립 태스크로 분리되고 호출측은 예산 시점에서 더 이상 기다리지 않는다
(card t_e12aa556 리뷰 라운드 R1: pydoll 재연결 teardown이 취소를 삼켜도 상한이
무력화되지 않는다). 명령 발행 시점에 연결이 이미 건강하지 않으면 발행하지 않고
스킵·오류 토큰으로 즉시 강등한다.

기존 마커(이번 카드에서 추가 없음, 결정 테이블에서 참조만 함):

- `KORAIL login session marker stage=<stage> …` — 단계별 세션 상태 마커. 소스에서 대조한
  닫힌 어휘(2026-12-17, `pydoll/login_driver.py`): `restored_session`(시도 시작 시 전용
  프로필 세션 복원 상태 `present=true|false|unavailable`), `login_page`(로그인 페이지 도달
  `present=true|false`), `login_page_official_session`, `search_page`,
  `integration_failure_confirmation`. 수동 로그인은 접두가 다른
  `KORAIL manual login session marker stage=official_session present=…` 계열을 쓰고,
  로그인 방식 탭 확인은 `KORAIL login control marker stage=login_method_tab
  outcome=ready|ambiguous|timeout`(컨트롤 마커 계열)다.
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
| 재증빙 `cleared`(적어도 한 필드) | **H-C(드미션 중 입력 초기화)** — 클릭은 진행됐으므로 제출이 값 없이 나갔을 가능성. `cleared`는 비교가 실행되고 false로 평가된 경우만 가리키며, 프로토콜 실패·예산 초과는 `error`로 분리되어 이 행의 증거가 아니다(Card t_e12aa556) |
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
CDP `Page.captureScreenshot`으로 뷰포트만 PNG로 캡처한다. 디렉터리 확인부터 캡처, 디코딩,
저장, 보존 정리까지 시점별로 시도 타임아웃과 3초 중 짧은 시간을 기다린다. 파일 I/O는 이벤트
루프 밖의 전용 작업자 하나에 맡기며, 사용 중이면 다음 관측을 대기열에 넣지 않고 건너뛴다.
이미 시작된 파일 작업은 취소할 수 없으므로 시간 초과 마커 뒤에 파일이 남을 수 있다. 그러한
파일에는 `saved` 마커가 보장되지 않는다. 저장이 확인된 이미지는 폼·버튼 상태, 모달·오버레이,
챌린지 UI 및 문서 전환 흔적의 오프라인 판독에 사용한다.

- 스위치: `KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION`(정확히 true/false, 기본 off —
  꺼진 상태는 마커도 파일도 없이 비용 0). 저장 위치는 서비스 로그 바인드와 동일
  디렉터리(`APP_LOG_FILE` 파생, 보호 스크린샷 관례 미러). 보존 한도
  `KORAIL_BROWSER_LOGIN_SCREENSHOT_RETENTION`(기본 20, 상한 100, 오래된 것부터 정리).
- 파일명: `login-observation-<시점>-<KST타임스탬프>.png`, 비공개 쓰기(O_EXCL·0600),
  크기 8MiB 상한, PNG 매직 검증 실패는 부분 파일 없이 `failed`로 강등.
- 마커 행:

| 마커 | 출처 | 의미 |
|---|---|---|
| `KORAIL login screenshot observation moment=pre_input\|post_click\|give_up outcome=saved name=<파일> bytes=<n> sha256=<hex> path=<경로>` | `pydoll/login_screenshot_observability.py` | 시점별 증거 이미지 저장. **마커는** 파일 메타데이터만 기록한다 |
| 같은 앞부분에 `outcome=disabled reason=no_writable_log_dir` | 같은 곳 | 스위치는 켜졌으나 로그 바인드 사용 불가 |
| 같은 앞부분에 `outcome=failed reason=timeout` | 같은 곳 | 유한 예산 초과 강등 — 로그인 경로가 붙잡히지 않는다 |
| 같은 앞부분에 `outcome=failed reason=invalid_moment` | 같은 곳 | 프로그래밍 오류(닫힌 시점 어휘 밖) |
| 같은 앞부분에 `outcome=failed`(사유 없음) | 같은 곳 | 작업자 사용 중, 페이로드 또는 저장 실패 — 예외 원문은 기록하지 않는다 |

- 시점 어휘(닫힌 목록): `pre_input`=컨트롤 확인 후·입력 시작 전(기준 이미지),
  `post_click`=클릭 성공 후 지연된 DOM 스냅샷 평가 뒤(같은 정리 경계 안),
  `give_up`=정상 반환하는 종단 실패의 관측 로그 직전(성공 및 예외 종료는 제외).
- 판독: 하네스에서 이미지로 입력창·버튼과 페이지 상태를 비교한다. 입력의 실제 보존 여부는
  재증빙 마커가, 요청 발송은 제출 관측 마커가 판단한다. 이미지는 이 판정들을 대체하지 않는다.
- 전개: **마스킹하지 않은 이미지 픽셀에 로그인 식별자 등 화면에 보이는 민감정보가 남을 수
  있다.** `0600`은 파일 접근을 제한할 뿐이며 메타데이터 전용 로그도 픽셀을 가리지 않는다. 더미 계정의 격리
  컨테이너 하네스에서만 사용하며, 민감정보가 픽셀에 남지 않는 방법을 검증하고 별도 승인을
  받기 전에는 실계정 스크린샷은 켜지 않는다. 비밀이 들어 있는 이미지는 첨부하거나 공유하지
  않는다. 이 카드에서 운영 활성화나 호스트 Chromium 실행은 하지 않는다.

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

## 제출 실패 α/β 판별 — 모달 경로 거절 vs 와이어 무음 (해부 §9-1 B3, 카드 t_a089ede3)

운영 실패 관측 줄(`requests=[]` + `failure_layer=page_load_failed`) 하나만으로는 "제출
POST가 나가 서버가 거절했다"와 "요청이 애초에 나가지 않았다"를 가를 수 없다 — 해부
보고서 §4.2가 남긴 공백이고, 보존된 운영 로그(2026-12-15~16)의 실패 관측 행이 모두 이
한 줄뿐이라 사후 분리가 불가능했다. 계측① 원시 캡처(`98e7b2d`)·클릭 마커(t_6af54778)·
실패 시점 모달 마커(이 카드)가 같은 시도의 증거 축을 이룬다. 조인 기준은 위 결정
테이블과 동일하다 — 시도 축, 제출 시각 근접성, 어댑터 파일 로그 라인 순서.

판별은 항상 토큰 기준으로 내리고, 문자 별칭(해부 §4.2의 α=무발동/β=발동+거부, 카드
본문의 약칭)은 참조용으로만 쓴다:

| 관찰 조합 | 판정 |
| --- | --- |
| 모달 마커 `modal_present=true` + `code_class` ∈ {`err_8003`, `err_8002`, `err_1405`, `macro_err`, `captcha`, `netfunnel`}(가능하면 원시 캡처 `official_post>=1` 또는 발신 증거 `handler=observed_in_request_stack` 병행) | **모달 경로 거절(해부 §4.2 β)** — 서버 거부 안내가 화면에 떴고 와이어 증거도 있다 |
| 모달 마커 `code_class=other`, 또는 `modal_family=guidance`인데 코드 등급이 `none` | 모달 등가 관측 성공 — 코드 등급 공백은 안내 문구가 코드 문자열을 담지 않았다는 뜻이다. 원시 캡처의 공식 POST 수와 함께 읽는다 |
| 제출 창 생존(`window` 행 `ticks>0`) + 원시 캡처 `requests=0 official_post=0`(또는 발신 증거 `capture_requests=0`) + 모달 마커 `modal_present=false`(또는 증거 공백) | **와이어 무음(해부 §4.2 α)** — 하위 분기는 클릭 마커가 가른다: `click target missed` → H-B(클릭 어긋남), `check result=hit` → 핸들러 정체(H-A(b) 계열) |
| 모달 코드가 보이는데 와이어가 무음 | 상충 — 원시 캡처 토큰(armed 행의 `raw_capture=`)과 버퍼 크로스체크를 먼저 의심하고 미확정으로 남긴다 |
| 증거 행 자체가 없음(창 미등록·행 전부 결측) | H-E(캡처 사각지대) 잔여 — 이 카드가 메운 공백은 모달 등측뿐이다 |

거부 코드 등급 사전(닫힌 목록, 우선순위는 표기 순서이며 첫 일치에서 그친다): `none`
(모달 없음·코드 문구 없음), `err_8003`/`err_8002`/`err_1405`(고정 코드 — 독립 숫자
패턴에는 앞뒤 숫자 가드를 두어 가격·연도와 섞이지 않는다), `macro_err`(매크로 오류
계열 접두), `captcha`, `netfunnel`, `other`("code" 접두 숫자 토큰이 있는데 사전 밖).
보호 마커 분류기(`browser_protection.py`)와 같은 어휘 계열을 쓰되 모달 등가 판독은 그
분류기를 대체하지 않는다 — 보호 신호 판정은 기존 경로를 그대로 둔다. 모달 셀렉터는
아래 휴리스틱 면책과 같은 계열의 구조 추측이다.

## 제출 관측 창 필드·오류 봉투·공식 리드 확인 (사건 대응 기간 추가분, 2026-12-15~17)

로그인 사건(12-15 사이트 교체 후 봇 판정 차단 → 우회 1단계로 해결, 12-17 실계정 통과)
대응 중에 추가된 관측 자산을 여기에 등록한다. 전부 관측 전용이며 제품 동작을 바꾸지
않았다. 커밋 계보 `b46779e..9a387ad`, 행 번호는 같은 계보 기준이다.

### 제출 관측 창 필드

제출 종단 관측 줄(`KORAIL login submission terminal observation flow=… outcome=… requests=[…]`,
`pydoll/login_driver.py:766`)의 요청·응답 항목은 제출 관측 창(`pydoll/login_submission.py`)이
판별해 남긴다. 필드 어휘는 전부 닫힌 목록이다:

- `payload_role`: 요청 본문을 로그인 제출로 인식했는지 — `login_submission|unresolved`
  (`login_submission.py:36`).
- `request_payload_shape`: 요청 본문 모양 — `absent|invalid|unknown_shape|unrelated|partial_login|login_with_additions|exact_login`(로그인 제출 완전 일치)
  (`login_submission.py:37`).
- 응답 인증 결과(outcome 계열): `not_observed|accepted|rejected|challenge|protection|not_login_result|unavailable`
  (`LoginResponseAuthOutcome`).
- `err_codes`: 응답 본문 오류 코드를 새니타이즈한 튜플(`errCode`에 `sanitized_login_err_code` 적용).
- `dynaPathResultCode`: 감시 장비 결과 코드를 새니타이즈해 따로 기록
  (`sanitized_dyna_path_result_code`, `login_submission.py:571`).
- 종료 상태(`LoginRequestTerminal`): `completed|failed|incomplete`. 공개 호출 지점
  (`LoginPublicCallsite`): `login_bootstrap|login_submit|integration_check|unresolved|mixed`.
- 응답 매체·크기: `json|html|text|other|unknown`와 본문 길이만 — 본문 내용은 로그에 싣지 않는다.

### 오류 봉투 포착

- 서버 차단 봉투: 응답 판별 경로가 `challenge`·`protection` 결과로 가른다
  (`login_submission.py:616`·`:621`). 보호 신호 분류자 토큰은
  `korail_sidecar/browser_protection.py`에 있다(예: `marker_macro_err1` — `macro_err1`
  리터럴 정규식). `-8003`은 서버 쪽 판정이라 클라이언트 상수 생성 지점이 없다
  (`login_transport_unwrap.py:9` 주석, 해부 보고서 결론과 동일).
- 입력 단계 명령 실패와의 구분: `HumanizedInputCommandError`
  (`pydoll/login_input_humanization.py:155`)는 휴머나즈 입력 중 CDP 명령이 실패한 것
  (fail-closed)으로, 서버 봉투가 아니다 — 이 경우 제출 자체가 나가지 않는다.
- 모의 업스트림 하네스: `pydoll/login_upstream_harness.py`가 차단 봉투(`-8003`/`-4001`)와
  통과 봉투(`SUCC`)를 오프라인에서 재현한다 — 실계정 없이 우회(B1)의 통과·차단 전이를
  검증하는 용도다.

### 공식 리드 신원 확인

- 마커: `KORAIL session attested by official read source=%s`(`pydoll/auth_actor.py:699`).
- 경로: 정확 경로의 공식 예매 목록 조회로 신원을 확인하면 `attest_official_session_read`
  (`auth_actor.py:686`)가 재사용 증거 시각을 갱신한다 — 새 로그인 프로브를 띄우지 않는
  수동 확인 보강이다(호출 지점 `korail_pydoll_browser.py:613`의 passive attestation 분기).
- 프리워밍 계열 마커(`KORAIL login prewarm completed outcome=` 등)의 권위 있는 등재는
  `docs/LOGIN_ANOMALY_DETECTION.md` 마커 카탈로그가 맡는다 — 여기 중복 등록하지 않는다.

## 휴리스틱 면책

스냅샷의 오류 텍스트·다이얼로그·오버레이 셀렉터는 이 코드베이스가 이미 신뢰하는
셀렉터 계열(active tabpanel 경계, 공지 해제 `.layerWrap`, 하네스 검증
loading/spinner/dimmed/overlay 클래스 계열)을 재사용한 **구조 플래그 휴리스틱**이지
검증된 사이트 markup 계약이 아니다. 오탐·미탐이 가능하므로 다른 마커와
결합해 읽고, 단일 플래그만으로 가설을 확정하지 않는다. 실패 시점 모달 프로브의 고지
계층(`.layerWrap.emer_pop`)·역할 대화상자 셀렉터도 같은 계열의 구조 추측이다 — 모달
등가 판독은 와이어 증거 행과 결합해 읽고 `code_class` 단일 토큰만으로 거절 원인을
확정하지 않는다.
