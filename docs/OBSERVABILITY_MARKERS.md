# 로그인 세션과 제출 관측 마커 카탈로그

로그인이 멈췄을 때는 먼저 **세션 확인**, **입력과 클릭**, **제출 요청과 응답** 중 어디까지
기록이 남았는지 살핀다. 이 문서는 로그에서 찾을 문구와 필드의 의미를 설명한다.
경보가 울리는 조건은 [로그인 이상 감지 기준](LOGIN_ANOMALY_DETECTION.md)에서 확인할 수 있다.

소스 경로는 `apps/api/src/rail_waitlist/` 아래를 기준으로 썼다(커밋 `9a387ad`).
`pydoll/`은 `korail_sidecar/pydoll/`을 줄인 표기다. 클릭 대상과 화면 구조를 읽는
스크립트와 판독 기준은 `pydoll/login_click_observability.py`에 있다(t_6af54778).

## 마커 카탈로그

`KORAIL`로 시작하는 아래 마커는 브라우저 어댑터 로그(`/logs/korail-browser-adapter/current.log*`)에서
찾는다. `Provider sidecar request`는 어댑터를 호출한 쪽의 로그에 남는다. 마커에는 입력값이나
요청·응답 본문을 그대로 남기지 않는다.

| 마커 형식 | 출력 지점 | 의미 | 판별 대상 |
| --- | --- | --- | --- |
| `KORAIL login click target check result=hit attempt=1\|2` | `pydoll/login_input_humanization.py::_confirm_click_target` | 디스패치 직전 `document.elementFromPoint`가 제출 버튼(또는 후손)임을 증명. `attempt=2`는 좌표 재조준 1회 후 적중 | H-B 반박 |
| `KORAIL login click target missed attempt=2 blocker_status=blocked\|empty blocker_tag=<토큰> blocker_id=<토큰> dispatched_at_reaimed_point=true\|false reaim_outcome=bounds_error\|dispatch_error\|probe_unreadable\|reprobed_missed` | 같은 곳 | 클릭 적중 실패 명시 관측. 재조준 후 그래도 어긋났는지, 디스패치가 어느 좌표에서 나갔는지 남긴다. `reaim_outcome`이 재조준 실패 유형을 가른다: `bounds_error`/`dispatch_error`는 원좌표를 유지하고 첫 프로브 증거를 싣는다 — `dispatch_error` 만료는 재조준 hover의 적용 미확정이다(디스패치가 나갔을 수 있음), `probe_unreadable`은 두 번째 프로브를 읽지 못해 첫 프로브 증거를 싣되 누르는 좌표는 재조준 지점이고, `reprobed_missed`는 두 번째 프로브 증거를 싣는다 | H-B 확정 |
| `KORAIL login click target probe skipped reason=no_script_boundary\|evaluation_error` | 같은 곳 | 관측하지 못했다. 클릭이 빗나갔다는 뜻은 아니다. | 증거 공백 구분 |
| `KORAIL login pre-click value attestation field=identity\|password result=preserved\|cleared\|error` | `pydoll/login_driver.py::_reattest_input_before_click` | 클릭 직전에 입력값이 유지됐는지 비교한다(값을 반환·기록하지 않음). `preserved`는 유지, `cleared`는 초기화다. 명령 오류, 필드당 2초 제한(`PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS`) 초과, 판독 실패는 `error`로 구분한다(t_e12aa556). | H-C |
| `KORAIL login post-click DOM snapshot result=observed\|unreadable\|unavailable[ reason=timeout] form_present=<bool> error_text_present=<bool> dialog_present=<bool> overlay_present=<bool> active_element_tag=<토큰>` | `pydoll/login_driver.py::_observe_post_click_dom_snapshot` | 클릭 디스패치 1.5초 후 페이지 구조 상태. 4개 불리언과 활성 요소 태그만, 값 없음. 슬립+평가를 묶는 호출측 예산(`POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS`, 합계 2.5초) 초과 시 `unavailable reason=timeout`으로 강등된다 — 매달린 렌더러가 제출 반환을 붙잡지 못한다 | H-A(b)/H-D/H-E |
| `KORAIL login modal observation` | `pydoll/login_driver.py::_observe_login_modal_dom` | 제출 실패를 기록한 직후 화면에 안내창이 보이는지 한 번 확인한다. 결과별 필드는 아래 B3 절에서 설명한다. | 요청이 없었는지, 요청 후 거절됐는지 구분 |
| `Provider sidecar request started\|failed\|completed event=provider_sidecar_request_* provider=KORAIL operation=verify_login\|prewarm_login request_id=<id>` | `korail_sidecar/client.py::_login_request` | 사이드카 로그인 호출의 상관 시작/종료 각 1줄(`confirm_reservation`과 동일 패턴, `REQUEST_ID_HEADER` 전송 포함) | 관측 공백 봉인 |
| `KORAIL login input humanized chars=%d duration_ms=%d` | `pydoll/login_input_humanization.py::type_text` | 한 글자씩 입력한 뒤 `chars`에 글자 수를 남긴다. `duration_ms`는 글자 사이의 대기 시간과 각 키를 누르고 있는 시간을 밀리초로 합한 값이다. | B1-b 휴머나이즈 입력 |
| `KORAIL login click humanized points=%d move_ms=%d` | `pydoll/login_input_humanization.py::move_and_click` | 클릭한 뒤 포인터 이동 경로에 정해 둔 점의 수(`points`)와 이동 시간(`move_ms`, 밀리초)을 남긴다. | B1-a 클릭 |

`duration_ms`와 `move_ms`는 **실제 경과 시간을 잰 값이 아니다**. 예를 들어 `duration_ms`에는 브라우저가
명령에 응답할 때까지 기다린 시간이 포함되지 않는다. 한글이 들어 있으면 별도의 조합 입력을 거쳐
`input humanized`를 남기지 않고 끝난다. 이 줄이 없다고 해서 입력하지 않았다고 단정할 수는 없다
(`login_input_humanization.py:380~395, 530~559, 970~983`). 클릭 직전까지 값이 남아 있었는지는
`pre-click value attestation`에서 따로 확인한다.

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

## 세션 확인 시점과 결과

### 기동, 계정 저장, 공식 예매 목록 조회

- **서비스 기동 시**에는 저장된 계정의 세션을 미리 준비한다(예열, `prewarm_login`). 재사용할 수 있는
  세션이 있으면 먼저 공식 로그인 상태를 조회하고, 필요하면 로그인 검증을 거친다. 예열 결과는
  [감지 마커 표](LOGIN_ANOMALY_DETECTION.md#마커-카탈로그)의 `prewarm` 항목에서 찾는다
  (`provider_account_management/runtime.py:1375~1379`, `pydoll/auth_actor.py:626~657`).
- **계정 저장 시**에는 저장을 요청한 계정 정보로 먼저 로그인을 검증한다(`verify_login`). 검증이 정상적으로
  끝나면 어댑터의 `KORAIL login verification completed`에 `outcome=authenticated` 또는
  `outcome=auth_required`가 남는다. 이 기록은 로그인 검증 결과이지 저장 완료를 뜻하지 않는다
  (`provider_account_management/http.py:119~140`, `provider_account_management/login_verification.py:119~125`,
  `korail_sidecar/http.py:1001~1009`).
- **공식 예매 목록**(`/ticket/reservation/list`)을 끝까지 읽어도 세션 확인 기록이 항상 남는 것은 아니다.
  목록이 비어 있어도 세션을 확인할 수 있다. 반면 조건에 맞는 예매 내역이 중복돼 판단을 보류하면
  이 기록은 남지 않는다. 결제 후 빈 목록을 읽고도 발권 여부를 확정하지 못해 판단을 보류한 경우도 마찬가지다.
  최종 조회 결과에서 세션이 확인되고(내부 필드 `session_attested`가 참), 조회에 쓴 세션이 여전히
  활성 상태일 때만 마지막 확인 시각과 사용 시각을 갱신한다. 이때
  `KORAIL session attested by official read source=korail-reservation-list`가 남는다.
  별도 로그인 요청 없이 기존 세션을 확인했다는 뜻이지, 특정 예매를 찾았다는 뜻은 아니다.
  예열할 때마다 목록을 조회하지는 않는다
  (`pydoll/confirmation_reader.py:261~263, 286~344`, `reservations/provider_confirmation/korail.py:26, 57`,
  `korail_pydoll_browser.py:607~614`, `pydoll/auth_actor.py:686~700`).

### 공식 세션 조회 결과와 로그인 단계

공식 로그인 상태를 묻는 요청을 **세션 프로브**라고 한다. `KORAIL login session probe completed`의
`outcome=authenticated`는 로그인 상태를, `outcome=logged_out`은 로그아웃 상태를 확인했다는 뜻이다.
`source_unavailable`은 상태를 읽지 못한 경우다. `rate_limited`(요청 제한), `protected`(보호 조치),
`invalid`(알 수 없는 결과)도 로그아웃으로 세지 않는다(`pydoll/login_driver.py:1992~2019`).

반면 `KORAIL login session marker`의 `stage`는 **어느 단계에서 무엇을 확인했는지** 알려 준다.
아래 줄 번호는 `pydoll/login_driver.py` 기준이다.

| `stage` | 확인한 내용 | 소스 줄 |
| --- | --- | --- |
| `restored_session` | 로그인 정보를 다시 제출하기 전에 복원한 세션을 확인한다. `present=true`는 로그인 상태, `present=false`는 로그아웃 상태다. `outcome=unavailable`이면 어느 쪽인지 알 수 없다. | 921~937 |
| `login_page` | 제출 뒤 화면 상단에 로그인됐다는 표시가 나타나면 `present=true`, 기다리는 시간이 끝날 때까지 확인하지 못하면 `present=false`다. 페이지 도착 여부가 아니다. | 1701~1706, 1746~1748, 1801~1802 |
| `login_page_official_session` | 제출 결과를 기다리면서 공식 세션을 확인한다. `attempt=1 outcome=unavailable` 뒤에 `present=false`가 이어져도 로그아웃을 확인한 것은 아니다. | 1782~1799 |
| `official_session` | 일반 로그인에서 검색 화면으로 돌아온 뒤 공식 세션을 확인한다. 인증을 확인하면 `present=true`, 판독할 수 없으면 `outcome=unavailable`이 남는다. | 1889~1908 |
| `search_page` | 검색 화면에서 로그인 표시를 확인했는지 `present`에 남긴다. | 1909~1919 |
| `integration_failure_confirmation` | 연동 확인이 실패했지만 화면에는 로그인 표시가 있을 때(`header=true`) 공식 세션 조회 결과를 `official_session`에 남긴다. | 1739~1745 |

수동 로그인도 `stage=official_session`을 쓰지만 앞에 `KORAIL manual login session marker`가 붙는다.
조회 결과는 `present=true` 또는 `present=false`, 판독하지 못하면 `outcome=unavailable`이다(951~959행).
`KORAIL login control marker stage=login_method_tab`은 세션이 아니라 로그인 방식 탭을 확인한
결과다(`outcome=ready|ambiguous|timeout`, 2044~2054행).

## 분기 판별 결정 테이블

배경 시계선(카드 t_7359451a 규명, 어댑터 로그 `current.log:5914/:5957/:5958`):
마지막 인증 프로브 `20:17:24.601997Z`(전용 프로필 세션, 제출 없는 프로브) →
세션 소실 한정창 `(20:17:24.605, 20:22:25.172]` KST → 첫 `logged_out`
`20:22:25.172370Z` + 전용 재기동 `20:22:25.836853Z`(`--restore-last-session`
이나 `logged_out` 복원 실패). 다음 시도에서 마커 조합으로 분기를 가린다:

| 관찰 조합 | 판정 |
| --- | --- |
| `click target missed` 존재 | **H-B(클릭 어긋남) 확정** — 차단 요소 토큰(`blocker_tag`/`blocker_id`)이 무엇을 가렸는지 지정 |
| `check result=hit attempt=1` + 재증빙 `preserved`×2 + 스냅샷 `form_present=true error_text_present=false dialog_present=false` + terminal `requests=[]` | **H-A(b) 후보**. 입력값은 유지됐고 화면에는 오류나 대화상자가 보이지 않았다. 요청이 있었는지는 아래 B3 표로 확인한다. |
| 한 필드 이상 `cleared` | **H-C(클릭 전 입력 초기화)**. `error`는 비교 결과가 아니므로 값이 지워졌다고 판단하지 않는다. |
| 스냅샷 `form_present=false` 이거나 `result=unreadable\|unavailable` + 응답 마커·dynapath 증거 변화 | **H-D(사이트 채널/_markup 변경)** 스캔 대상 |
| 시작 시 `stage=restored_session present=false` | 복원한 세션이 로그아웃 상태였음을 확인했다. |
| 시작 시 `stage=restored_session outcome=unavailable` | 복원한 세션 상태를 읽지 못했다. 복원 실패나 로그아웃으로 단정하지 않는다. |
| 위 조합 모두 무마커(프로브 skip·스냅샷 unavailable 포함) | **H-E(캡처 사각지대) 잔여** — 관측 자체가 못 본 것. 이 경우에만 P0-2(아래) 발화 검토 |

호출한 쪽의 `provider_sidecar_request_*`와 어댑터의 검증·예열 결과는 `request_id`로 연결한다.
이 값이 없는 화면·제출 마커는 같은 시도의 `flow`, 기록 시각과 로그 순서를 함께 확인한다.

## 비밀값 계약

- 마커에 싣는 것은 불리언·카운트·닫힌 상태 토큰·새니타이즈된 식별자뿐이다.
- 새니타이저(`sanitize_log_token`): 소문자 영숫자·`_`·`-` 최대 40자만 통과,
  그 외는 `other`, 값 없음은 `none`으로 강등. 입력값·쿠키·토큰·URL 원문·쿼리는
  어떤 경로로도 남지 않는다.
- 스냅샷 파서는 엄격하다: 4개 플래그가 실제 불리언이 아니면 `unreadable`로
  판정하고 추측하지 않는다(값 노출 위험보다 증거 누락이 안전).

## 검색 wait_result 계측 마커 (-8003 판별, t_2a6cf61f)

`marker_code_8003`가 이미 화면에 있던 것인지, 폴링 스냅샷 평가가 유발한 것인지는
아래 마커의 순서와 필드로 가른다. 계측(t_2a6cf61f)은 로그만 추가했고, 폴링을
DOM 우선 판독으로 바꾼 뒤(t_53a227a0)에는 `snapshot_kind=dom`인 폴링에
`Runtime.evaluate`가 동반되지 않는지 같은 마커로 확인한다.

| 마커 형식 | 출력 지점 | 의미 |
| --- | --- | --- |
| `KORAIL search CDP evaluate event=cdp_evaluate_call call_site=_search_execute_script entry_path=<토큰> script_len=<n> return_by_value=<bool>` | `korail_pydoll_browser.py::_search_execute_script` | `Runtime.evaluate` 호출 1건. 스크립트 본문은 남기지 않고 길이와 플래그만 남긴다. |
| `KORAIL search CDP evaluate event=cdp_evaluate_call call_site=_search_execute_command entry_path=<토큰> method=<CDP 메서드>` | `korail_pydoll_browser.py::_search_execute_command` | 원시 CDP 명령 중 `Runtime.*` 호출만 기록한다. `params`는 남기지 않는다. |
| `KORAIL wait_result entered event=wait_result_entry entry_path=<토큰> snapshot_kind=dom\|script` | `pydoll/search_driver.py::wait_for_result` | 첫 스냅샷 판별 진입 전 기록. `entry_path`는 `ui_panel`(UI 패널 제출) 또는 `direct_navigation`(직접 이동)이며, 그 외 값은 `unspecified`로 강등한다. `snapshot_kind=dom`은 `DOM.getDocument` 폴링, `script`는 CDP seam이 없는 단위 테스트 드라이버의 포트 스냅샷이다. |
| `KORAIL wait_result completed event=wait_result_completed entry_path=<토큰> snapshot_kind=dom\|script attempts=<n> elapsed_ms=<n> rows=<n>` | 같은 곳 | 폴링 종료 시 스냅샷 방식과 시도 횟수·경과 시간·행 수를 남긴다. |
| `KORAIL wait_result stopped event=wait_result_failed entry_path=<토큰> snapshot_kind=dom\|script attempts=<n> elapsed_ms=<n> reason=no_result\|timeout\|dom_snapshot` | 같은 곳 | 결과 없음·기한 초과·DOM 스냅샷 실패로 중단될 때 같은 형태의 시도 기록을 남긴다. `dom_snapshot`은 script 폴백 없이 fail-closed로 중단한 경우이다. |
| `KORAIL wait_result DOM snapshot failed event=wait_result_dom_snapshot_failed error_type=<예외 클래스>` | `pydoll/search_driver.py::_wait_result_snapshot` | DOM 폴링 1회가 실패한 경우. 예외 메시지·페이지 본문·스크립트는 남기지 않고 클래스 이름만 남긴다. |
| `KORAIL direct navigation DOM snapshot failed event=direct_navigation_dom_snapshot_failed error_type=<예외 클래스>` | `pydoll/search_driver.py::direct_navigation_snapshot` | `navigate()`의 DOM-only 판독 1회가 실패한 경우. 스크립트 폴백 없이 `direct_navigation` 단계로 fail-closed 중단한다. 예외 메시지·페이지 본문·스크립트는 남기지 않고 클래스 이름만 남긴다. |

판별 요령: 마커가 보인 스냅샷 시도보다 먼저 같은 `entry_path`의
`cdp_evaluate_call`이 있으면 그 평가가 마커를 드러낸 것이고, 진입 로그 직후
첫 시도(`attempts=1`인 완료·중단 기록)에 이미 마커가 있었다면 선존재로 본다.
이 마커들은 스크립트 본문·페이지 텍스트·자격증명·쿠키를 어떤 형태로도 싣지 않는다.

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

- `KORAIL login observation armed`의 `raw_capture=armed`는 별도 캡처가 시작됐다는 뜻이다.
  `unavailable`이나 `connect_failed` 등은 요청이 없었다는 뜻이 아니다. 창이 닫힌 뒤에는
  `KORAIL login observation buffer crosscheck`의 `outcome`과 `discrepancy`로 관측 누락 여부를 살핀다.
- 집계 버킷에 호스트·메서드·타입·개수 외 값(URL 쿼리·본문·헤더·식별자)이
  없는지 마커 원문으로 재확인한다(위 비밀값 계약이 동일하게 적용된다).
- 원시 캡처가 제출 판정·어드미션·주입 시계 소비에 영향을 주지 않는지(증거 전용
  시계·제품 경로 불변) 계약 테스트와 운영 로그로 교차 확인한다.
- 관측기 커버리지와 무관한 와이어 요청 수 대조는 이 버킷 집계가 대신한다 —
  계측①의 드롭 요약(`dropped_type`/`dropped_host`/`dropped_method`)과 대조하면
  H-E(캡처 사각지대) 잔여를 가른다.

## 제출 실패 판별: 요청이 없었나, 요청 후 거절됐나 (B3)

`requests=[]`와 `failure_layer=page_load_failed`만으로는 두 경우를 구분할 수 없다.
`requests`는 관측 조건에 맞는 요청만 담기 때문이다. B3(t_a089ede3)는 실패를 기록한 직후
화면 구조(DOM)를 한 번 더 읽는다. 같은 시도의 요청 수와 화면에 나타난 안내창(모달)을 함께 확인한다.

`KORAIL login modal observation`의 `result=observed`는 화면을 읽었다는 뜻이다. 이때만
`modal_present`(안내창이 보이는지), `modal_family`(안내 레이어 `guidance`, 대화상자 `dialog`,
없음 `none`), `code_class`(안내 문구의 코드 분류)가 남는다. 문구 자체는 기록하지 않는다.
`unreadable`은 결과를 해석하지 못한 경우, `unavailable`은 관측할 수 없었던 경우다.
2.5초 안에 끝나지 않으면 `result=unavailable reason=timeout`으로 남는다. 관측할 수 없었다는
기록을 안내창이 없었다는 기록(`modal_present=false`)으로 해석하지 않는다
(`pydoll/login_driver.py:577~580, 1327~1371`).

| 같은 시도에서 확인한 기록 | 해석 |
| --- | --- |
| `KORAIL login observation window`의 `ticks`가 양수이고 `KORAIL login observation raw capture`에 `outcome=armed`, `requests=0`, `official_post=0`이 남았다. 화면에서도 `modal_present=false`다. | **α: 요청이 관측되지 않음(와이어 무음)**. 제출 요청이 나가지 않았을 가능성이 있다. 클릭이 빗나갔는지는 `click target missed`를 확인한다. |
| 로그인 제출 요청과 거절 응답을 확인했고, `modal_present=true`와 관련 `code_class`가 함께 남았다. | **β: 요청 후 거절(모달 경로)**. 화면 문구를 `err_8003`으로 분류했다면 같은 시도에 기록된 응답 코드와 대조한다. |
| 요청 수와 화면 기록이 서로 맞지 않거나, 캡처가 실패했거나, 필요한 기록이 없다. | 판단을 보류한다. `raw_capture`와 `buffer crosscheck`에서 캡처가 시작됐는지, 놓친 요청이 있는지 확인한다. |

`official_post`는 공식 호스트로 보낸 모든 POST의 수다. `KORAIL login submission emission evidence`의
`capture_requests`도 로그인 요청만 세지 않는다(`-`는 미측정). `handler=observed_in_request_stack`은
요청을 보낸 코드의 호출 기록에서 로그인 처리 함수를 확인했다는 뜻이다. 이 값이나 POST 수만으로 서버 거절을
확정할 수 없고, `handler=unknown`만으로 함수가 실행되지 않았다고 볼 수도 없다.

t_4f4bb04c부터 프로덕션 관찰 창은 관찰 대상 탭에 CDP 디버거 도메인을 물리지 않는다
(`pydoll/login_submission_context.py`). 공식 보호 래퍼를 경유한 호출의 발신 증빙은 비동기 부모
연결로 해석되지 않아 호출 지점이 `unresolved`로 읽히고 `handler=unknown`으로 남는 것이 정상이
됐고, 양성 증빙은 동기 호출 기록에서만 나온다. `unknown`의 의미는 기존과 같다 — 분류가 없다는
것이지, 함수가 실행되지 않았다는 증거는 아니다.

제출 판정 후보는 이 증빙이 아니라 와이어 내용 정체성(정확한 로그인 필드셋)으로 고른다 — 페이로드가
없는 부트스트랩 행(강등 포함)은 후보에서 빠지고, 확정 행이 유일할 때만 응답 본문 판독 경로가 열린다.
확정 행이 없는 창에서는 로그인 제출 형태일 수 있는 부분/확장 필드셋 행이 폴백 후보가 된다(깃 이슈
#16 — 부트스트랩·통합 확인·상충 행은 계속 제외, 후보 다수는 본문 판독 `unavailable` 유지).
후보가 하나도 없는 창은 미스(`missing`)로 남고 프로브 게이트는 닫힌 채 유지된다.

`code_class`는 `err_8003`, `err_8002`, `err_1405`, `macro_err`, `captcha`, `netfunnel` 등을
구분한다. `other`는 목록에 없는 숫자 코드, `none`은 안내창이 없거나 코드 문구를 찾지 못한 경우다.
화면의 코드 분류는 서버 응답 판정을 대신하지 않는다(`pydoll/login_click_observability.py:236~287`).

## 제출 관측 창의 요청과 응답

제출 버튼을 누르기 전에 관측을 시작해 결과를 기다리는 동안의 요청과 응답을 기록한다.
어댑터 로그에서 다음 두 마커를 찾는다(`pydoll/login_driver.py:567~576, 761~778`).

- `KORAIL login submission failure observation`: 실패를 관측한 시점의 `flow`(제출 목적),
  `header`(화면 상단의 로그인 표시), `failure_layer`(실패 유형), `requests`를 남긴다.
- `KORAIL login submission terminal observation`: 제출 관측 결과를 정리할 때 `flow`, `outcome`,
  `requests`를 남긴다. 이 줄의 `outcome=authenticated` 또는 `outcome=auth_required`는
  **시도 전체의 결과**다. 개별 요청의 응답 판정은 아래 `response_auth_outcome`을 본다.

### 요청별 로그 필드

실패와 종료 두 줄이 항상 함께 남는 것은 아니다. 두 마커 모두 `requests`에 요청별 기록을 JSON 배열로
담는다. `raw capture` 줄에서 같은 이름으로 기록하는 요청 수와 다르다.

| `requests` 안의 필드 | 뜻 |
| --- | --- |
| `payload_role` | 요청 본문을 로그인 제출로 식별하면 `login_submission`, 판단할 수 없으면 `unresolved`다. |
| `request_payload_shape` | `exact_login`은 본문의 **필드 이름 조합**이 로그인 형식과 정확히 맞았다는 뜻이다. 입력값이 맞거나 로그인에 성공했다는 뜻은 아니다. 나머지 분류는 `absent`, `invalid`, `unknown_shape`, `unrelated`, `partial_login`, `login_with_additions`다. |
| `public_callsite` | 요청을 시작한 코드의 위치를 `login_bootstrap`, `login_submit`, `integration_check`, `unresolved`, `mixed`로 구분한다. |
| `status` | 응답의 HTTP 상태 코드다. 유효한 상태 코드를 관측하지 못하면 `null`이다. HTTP 요청이 성공해도 로그인은 거절될 수 있다. |
| `terminal` | 요청이 완료됐는지(`completed`), 실패했는지(`failed`), 끝까지 확인하지 못했는지(`incomplete`) 나타낸다. |
| `response_auth_outcome` | 응답 본문에서 확인한 인증 결과다. `accepted`는 수락, `rejected`는 거절, `protection`은 보호 조치, `challenge`는 추가 확인이다. `not_observed`는 미관측, `not_login_result`는 로그인 결과가 아님, `unavailable`은 판독 불가다. |
| `response_err_codes` | 응답의 `errCode`가 정해진 형식인지 검사한 뒤 그 결과를 담은 JSON 배열이다. 코드를 얻지 못하면 `[]`다. |
| `response_dyna_path_result_code` | 응답의 `dynaPathResultCode`에서 읽은 짧은 숫자 코드를 문자열로 남긴다. `null`만으로는 응답에 코드가 없었는지, 본문을 읽지 못했는지 알 수 없다. |
| `response_media`, `response_body_length` | 응답 형식(`json`, `html`, `text`, `other`, `unknown`)과 본문 크기(바이트)다. |

`err_codes`는 코드 안에서 쓰는 변수명이다. 실제 로그에는 `LoginRequestDiagnostic`의 필드명이
남는다(`pydoll/login_submission.py:166~204, 497~511, 564~575, 1129~1136, 1351~1360`).
각 코드가 허용한 형식에 맞지 않으면 원문 대신 `<unrecognized>`를 기록한다(129~152행).

### 서버 응답과 브라우저 입력 오류 구분

- **보호 응답**: 서버가 `errCode=macro_err1`을 보내면 `response_auth_outcome`은 `protection`이다.
  `response_err_codes`에서 `macro_err1`을 확인한다. 함께 온 `dynaPathResultCode`가 `-8003`이라면
  `response_dyna_path_result_code`에 `-8003`이 남는다. 이 숫자만으로 보호 조치를 판정하지 않는다
  (`login_submission.py:571~572, 602~603`).
- **추가 확인**: 비밀번호 변경 등 추가 절차가 필요한 응답은 `challenge`로 분류한다.
  `macro_err1`에 따른 차단과 구분한다(`login_submission.py:615~621`).
- **입력 명령 실패**: `HumanizedInputCommandError`는 브라우저가 입력 명령에 오류를 돌려줬을 때
  발생하는 예외다. 실패한 명령을 성공으로 간주하지 않고 처리를 중단한다(fail-closed).
  서버의 거절 응답도, 요청이 전송됐는지 알려 주는 마커도 아니다(`login_input_humanization.py:155~180`).

보호 조치가 감지되면 **별도 경고 줄**에서도 코드를 찾을 수 있다. `KORAIL login protection response`는
`response_auth_outcome`과 `login_err_codes`를, `KORAIL login dynapath response evidence`는
`http_status`, `response_body_length`, `dyna_path_result_code`를 쓴다. 이 경고의 `dyna_path_result_code`가
`absent`면 본문을 읽었으나 코드가 없었고, `unavailable`이면 확인하지 못했다
(`pydoll/login_driver.py:685~728`). 세션 조회 중 나온 `KORAIL login session probe response`의
`login_err_codes`는 제출이 아니라 세션 조회에 대한 기록이다(1993~2001행).

`pydoll/login_upstream_harness.py`는 보호 응답과 성공 응답을 모의로 재현한다. 이때 확인하는 것은
응답에 따른 분류 결과이지 실제 계정의 로그인 성공 여부가 아니다.

## 재로그인과 조회 제한을 구분하는 법

로그인 관찰 창에서 `result=aborted:BrowserSourceUnavailable`이 나오면 먼저 `requests`와 `probes`를
확인한다. 요청 근거 없이 관찰 기한이 끝나면 `missing`은 `failed`로 바뀐다. 이때 `requests=[]`와 `probes=0`은
요청을 관찰하지 못했고 이 관찰 창에서는 공식 세션 확인도 시도하지 않았다는 뜻이다. 사이트의 로그인 거절이나 브라우저 종료를 입증하지 않는다.
`KORAIL login prewarm unavailable at stage=login_response`는 예열 결과를,
`KORAIL login verification unavailable at stage=login_response`는 수동 검증 결과를 확정하지 못했다는 신호다.

`result=deadline_reached`는 대기가 끝났다는 뜻이다. 기한 안에 확인한 로그아웃과 뒤늦게 도착한 공식 조회 결과를
구분하려면 같은 시도의 최종 응답도 확인한다. 진단용 본문 읽기가 늦어졌다는 이유만으로 `auth_required`가
`failed`로 바뀌지는 않는다.
같은 관찰자·창·요청 그룹이 `standard`를 유지하면 문서를 한 번 복구한 뒤 정상 페이지를 읽는 동안 기한이
지나도 기한 내에 확인한 로그아웃은 유효하다. 실제 페이지 읽기 오류나 기한이 지난 뒤 처음 받은 공식 확인은
이에 해당하지 않는다. 보호 응답과 호출 제한은 항상 우선한다.
같은 조건에서 공식 로그아웃을 확인한 뒤 진단을 시작하는 시점에 기한이 지나면 본문을 요청하지 않는다. 분류기는
`unavailable`을 반환하지만, 본문을 읽지 않은 요청의 `response_auth_outcome`은 `not_observed`로 남는다.

`ticks`는 인증 대기 루프에 진입한 횟수이고 `snapshot_reads`는 그중 페이지 스냅샷을 반환받은 횟수다.
제출 요청을 관찰한 뒤 문서의 실행 컨텍스트가 사라지면 같은 탭에서 한 번만 더 읽는다. 첫 읽기에 실패하고 다음 읽기에
성공하면 `ticks=2`, `snapshot_reads=1`일 수 있다. `raw_requests`에는 제출 창이 열리기 전에 받은 요청도 포함되지만
`accepted`에는 포함되지 않는다. `accepted`는 요청을 등록한 횟수이지 전송 완료나 인증 성공 횟수가 아니다.
`last_poll_state`와 `last_poll_failure`는 마지막으로 읽은 제출 상태와 실패 사유다. `last_poll_failure=missing`은
기한까지 제출 요청을 확인하지 못했다는 뜻이다. `probes`에는 클릭 전 복원 확인이 포함되지 않는다.
`KORAIL login observation armed`는 관찰자 등록을 알리는 로그다. 제출 관찰 기한은 등록 시점이 아니라
마지막 보호 확인을 통과한 뒤 전송 표시 직전에 정한다. 따라서 등록부터 종료까지의 시간은 `window_seconds`보다
길 수 있다. `duration_ms`는 클릭 후 인증 대기에 들어간 시점부터 측정한다.
문서가 바뀌었는지 판단할 때는 실패 시점의 문서 나이와 `login_page_navigate` 이후 경과 시간을 비교한다.

자동 예열과 필수 로그인은 제출 시각을 기록하기 직전과 직후에 공통 대기 상태를 확인한다. 첫 확인에서 보류되면 기록을 남기지 않는다.
기록 도중 대기가 시작되거나 기록 후 공통 상태를 읽을 수 없으면 이미 기록한 시각은 유지하되 전송 표시를 남기거나 버튼을 누르지 않는다.
이 시각은 다음 자동 제출 간격을 정하는 기준이지 실제 전송의 증거가 아니다. `provider_cooldown`으로 보류된 예열은 유휴 로그인 예산을
소모하지 않는다. 마지막 확인과 실제 클릭 사이에 새로 생긴 대기까지 막는 것은 아니다.

API가 같은 저장 버전의 KORAIL 세션을 10분 동안 계속 `cold`로 관찰하고 세대 값이 없으면
`Provider runtime cold session prolonged provider=KORAIL credential_generation=null`을
남긴다. 이 상태가 이어지면 다시 10분이 지난 뒤 첫 표본에서 기록한다. API가 알고 있는 로그인 대기나 보호 정지, 상태 조회 실패, 다른
상태, 세대 값 확인, 저장 버전 변경 또는 30초를 넘는 표본 간격은 연속 관찰을 끊는다. 경보 자체는 로그인이나 조회를 시작하지 않는다.

`event=provider_query_completed outcome=provider_access_restricted`에
`stage=http_replay trigger=marker_code_8003`이 함께 있으면 조회 제한으로 분류한다. 이때의
`cooldown_seconds`는 조회 경로의 값이며, 공통 보호 대기의 잔여 시간이나 사이트가 허용하는 호출 간격이 아니다.

## 휴리스틱 면책

스냅샷의 오류 텍스트·다이얼로그·오버레이 셀렉터는 이 코드베이스가 이미 신뢰하는
셀렉터 계열(active tabpanel 경계, 공지 해제 `.layerWrap`, 하네스 검증
loading/spinner/dimmed/overlay 클래스 계열)을 재사용한 **구조 플래그 휴리스틱**이지
검증된 사이트 markup 계약이 아니다. 오탐·미탐이 가능하므로 다른 마커와
결합해 읽고, 단일 플래그만으로 가설을 확정하지 않는다. 실패 시점 모달 프로브의 고지
계층(`.layerWrap.emer_pop`)·역할 대화상자 셀렉터도 같은 계열의 구조 추측이다 — 모달
등가 판독은 와이어 증거 행과 결합해 읽고 `code_class` 단일 토큰만으로 거절 원인을
확정하지 않는다.
