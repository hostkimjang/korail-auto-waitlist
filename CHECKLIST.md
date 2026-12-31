# 프로젝트 상태 체크리스트

현재 구현과 앞으로 확인할 일을 간단히 정리합니다. 날짜별 개발 기록과 테스트 횟수는 이 문서에 누적하지 않습니다.

## 현재 우선순위

- [x] 조회 중 같은 작업에 합류한 요청과 대기 중 생략한 요청을 실제 운영사 거절과 구분합니다. 다른 날짜의 대기열도 실행 직전에 다시 확인하며, 좌석 보호 중 자동 로그인 예열을 보류합니다.
- [x] 새 대기에서 가장 늦게 끝나는 유효 대기의 범위와 한국 시간 예상 종료 시각을 표시합니다. 서버가 종료를 확인한 뒤에만 제한됐던 운영사의 수동 재조회를 허용합니다. 미확인 좌석의 예매·등록은 계속 차단합니다.
- [x] 관리형 설치 1.5.27에서 서비스 정상 기동과 대기 보존을 확인했습니다. 맥 Chrome에서 연 레일웨잇의 12월 30일 대전→서울 화면에서 TAGO 시간표 28편, 좌석 등급 56개 미확인, 공통 대기 종료 예상을 확인했습니다.
- [x] 코레일 자동 대기는 대상 열차가 있는 시간대부터 조회하고 모두 확인하면 더보기를 멈춥니다. 같은 출발 시각의 다른 열차, 지연 표시 중복, 대기 종료 직전과 직후, 전체 시간표와의 분리를 격리 검증했습니다.
- [x] 관리형 설치 1.5.28의 웹·API·작업자·브라우저 어댑터를 함께 갱신하고 기존 대기와 관측 간격, 공통 보호 만료 시각이 유지되는지 확인했습니다.
- [x] 코레일 좌석 조회와 백그라운드 로그인 확인을 순서대로 실행합니다. 조회 종료 전 보호 감지, 반대 순서, 대기 시간 초과와 취소를 격리 검증했습니다.
- [x] 관리형 설치 1.5.29의 전체 서비스 재생성과 정상 기동, 유지보수 해제, 기존 관측 설정과 보호 대기 유지, 시작 직후 새 운영사 요청이 없음을 확인했습니다.
- [x] [운영 적용 후 확인](docs/INCIDENTS.md#운영-적용-후-확인)에서 로그인 거절로 생긴 공통 대기와 작업자의 다음 확인 시각을 대조하고, 기존 대기의 인증 성공·재거절·계정 보호 시 처리 차이를 격리 검증했습니다.
- [x] 운영에서 로그인 보류 기한 뒤 인증 결과와 기존 대기 1건의 상태 전환을 각각 확인했습니다. 03시 23분에 이미 `AUTH_REQUIRED`로 바뀌어 04시 32분 인증 직후 조회가 재개됐습니다.
- [x] [공식 조회 화면 비교](docs/INCIDENTS.md#맥윈도우리눅스-chrome-비교)에서 12월 30일 11시 대전→서울 편도 1명으로 맥 Chrome 직접 조회 시 좌석 표시, 맥 Chrome 도구 조작 시 `-8003`, 컨테이너 GUI Chrome에서 `-2000`을 확인했습니다. 거절 원인은 미확인입니다.
- [x] 서울→부산 공식 조회 [전체 화면](docs/INCIDENTS.md#브라우저의-경고-표시와-판독-근거)을 비교했습니다. 연구 컨테이너에서 직접 누른 경우와 도구로 조회한 경우 모두 중앙의 `-2000` 거절 안내와 배경의 ‘해당 스케줄에 운행하는 열차가 없습니다.’가 함께 표시됐습니다. 직접 조회 캡처는 출발 시각이 가려져 두 조회의 조건 일치는 미확인입니다.
- [x] 서울→부산 WebKit 직접 조회 두 건과 Muse 자동 조회 두 건의 출발 조건·결과를 구분하고, 연구 컨테이너가 [자원 한도에 처음 걸린 시각](docs/INCIDENTS.md#자원-한도에-처음-걸린-시각)을 확인했습니다. Chrome의 `-2000`은 그보다 앞섰습니다. Firefox의 `-8001` 한 건과 한도 도달의 인과관계는 미확인입니다.
- [x] [환경·브라우저·라이브러리·자동화 표시](docs/INCIDENTS.md#환경브라우저라이브러리자동화-표시-비교)를 열 가지 실행 방식으로 로컬 측정해 기록된 조회 결과와 대조했습니다. 단일 원인은 확인되지 않았습니다.
- [x] 리눅스 Chrome [직접 조회의 `-2000`](docs/INCIDENTS.md#리눅스-chrome-직접-조회의--2000)과 [맥 표시를 적용한 운영 조회의 `-8003`](docs/INCIDENTS.md#맥-표시와-운영-조회의--8003)을 기존 기록과 외부 연결이 없는 로컬 시험으로 비교했습니다. 두 코드의 정확한 판정 기준은 미확인입니다.
- [x] [0시 검색과 반복 조회](docs/INCIDENTS.md#0시-검색과-반복-조회의-구분)가 거절에 미친 영향을 기존 기록으로 나눠 확인했습니다. 0시 시작만으로는 설명되지 않습니다. 1.5.26 기간의 운영 조회 10회는 두 요인을 구분할 수 없습니다.
- [x] 1.5.26 기간의 운영 조회 10회와 성공한 격리 조회의 [실행 환경 차이](docs/INCIDENTS.md#운영-실행-환경과-격리-시험의-차이)를 실제 컨테이너 설정으로 측정했습니다. 실행 환경만으로는 거절을 설명하기 어렵고 정확한 원인은 미확인입니다.
- [x] [맥 표시와 운영 컨테이너의 조합, 코레일 공개 파일의 변경 시점](docs/INCIDENTS.md#맥-표시와-컨테이너의-조합-코레일-쪽-변경-시점)을 따로 확인했습니다. 두 후보 모두 12월 27일 운영과 격리의 차이를 충분히 설명하지 못합니다. 12월 22일 보호 스크립트 교체와 23일 연속 거절의 인과관계는 미확인입니다.
- [x] [로그인과 조회의 요청](docs/INCIDENTS.md#로그인과-조회의-요청-비교)을 외부와 끊긴 모의 서버에서 비교했습니다. 전송 형식은 같고 맥 표시가 헤더 3개와 페이지 값을 바꿉니다. 맥 표시 로그인은 서로 다른 두 환경에서 6회 모두 `-8003`이었습니다. 코레일이 검사하는 항목과 서버 규칙 변경 여부는 미확인입니다.
- [x] 1.5.30에서 로그인용 Chrome만 실제 리눅스 표시로 되돌렸습니다. 수정 전 실패와 수정 후 통과를 회귀 시험으로 확인했고, 배포 이미지를 외부와 끊긴 모의 서버에 실행해 로그인 요청은 리눅스 표시, 조회 요청은 기존 맥 표시로 나가는지 확인했습니다.
- [x] [12월 29일 운영 기록](docs/INCIDENTS.md#12월-29일-인증과-열차-조회-결과)에서 어댑터만 1.5.30인 구간과 전체 1.5.30인 구간 모두 로그인 성공 후 열차 조회가 `-8003`으로 거절됐음을 확인했습니다. 새 공식 좌석 확인은 여전히 미완료입니다.
- [x] 1.5.33에서 로그인용과 조회용 Chrome 모두 [맥 표시를 빼고](docs/INCIDENTS.md#12월-31일-두-chrome의-맥-표시-제거) 소프트웨어 WebGL을 유지했습니다. 1.5.31·1.5.32에서 빠진 1.5.27~1.5.30 수정도 합쳤습니다. 외부와 끊긴 모의 서버에서 두 요청이 리눅스 표시로 나가고 WebGL이 켜지는 것을 확인했습니다.
- [x] 관리형 설치 1.5.33의 전체 서비스를 교체한 뒤 [로그인과 공식 열차 조회가 각각 1회 성공](docs/INCIDENTS.md#12월-31일-두-chrome의-맥-표시-제거)했습니다. 조회 결과에는 공식 좌석 근거가 있습니다.
- [x] 1.5.34에서 좌석 조회 대기 중에도 로그인 세션 확인과 예매 뒤 결제 상태 확인을 계속하고, 새 로그인 제출만 미루도록 고쳤습니다. 1.5.27부터 좌석 조회 대기 중에는 이 확인이 멈췄습니다. 새 회귀 테스트가 수정 전 코드에서 실패하고 수정 후 통과하는 것을 확인했습니다. 전체 API 테스트 7,674건(8건 건너뜀)과 웹 테스트 1,224건이 통과했습니다.
- [x] 관리형 설치의 전체 서비스를 1.5.34로 교체했습니다. 12개 서비스가 `healthy`이고 저장된 로그인이 새 제출 없이 확인됐습니다.
- [x] 1.5.34에서 좌석 조회가 제한된 동안 로그인 확인이 계속 성공하고 새 로그인이 제출되지 않는 것을 1월 1일 00시 1분과 53분 거절에서 확인했습니다.
- [x] 1.5.35에서 새 대기 화면의 연속 조회가 저장한 요청을 바로 다시 보내 [`-8003`으로 거절되던 문제](docs/INCIDENTS.md#12월-23일부터-31일까지의-경과와-결론)를 고쳤습니다. 다시 보내는 기능을 기본으로 끄고 시각 계산을 고쳤습니다. 모의 시험에서 1.5.33과 1.5.34는 같은 문제가 재현됐고 수정본은 다시 보내지 않았습니다. 전체 API 테스트 7,676건(8건 건너뜀)과 웹 테스트 1,224건이 통과했습니다.
- [ ] 1.5.35에서 새 대기 화면의 연속 조회 결과를 확인합니다. [1월 1일 01:35까지의 운영 기록](docs/korail-restriction/production-verification-2026-12-31.md#1월-1일-조회-제한-중-로그인-확인)에는 교체 후 조회 성공 한 건만 있습니다.
- [x] 1.5.36의 [조회 타이머 리셋](docs/USAGE.md#새-대기-만들기)은 앱이 정한 코레일 조회 대기만 종료합니다. 격리 Redis에서 두 창의 동시 요청, 이전 대기와 새 대기의 구분, 로그인·SRT 대기와 연속 거절 횟수 보존을 확인했습니다. 모바일 너비의 브라우저와 격리 서버를 연결해 직접 재조회할 때만 좌석을 요청하는 것도 확인했습니다.
- [ ] 운영에서 1.5.36 적용 후 실제 앱 대기가 생기면 리셋 표시와 수동 재조회 동작을 확인합니다. 확인을 위해 열차 조회나 거절을 유도하지 않습니다.
- [x] REA로 세 가지 브라우저 실행 환경에서 [경고가 보이는 경우와 숨은 문구가 남는 경우](docs/INCIDENTS.md#브라우저의-경고-표시와-판독-근거)를 구분하고 운영 로그에서 확인 가능한 범위를 기록했습니다.
- [ ] `CODE : -2000` 안내를 보호 거절로 분류하는 연구안은 숨은 문구를 잘못 분류할 수 있어 반영하지 않았습니다. 1.5.33은 이 안내가 있으면 보호 대기 없이 확인 불가로만 끝냅니다. [비교 결과와 한계](docs/INCIDENTS.md#새로-관측한-안내의-판독-검증)를 참고하세요.
- [x] [늦게 도착한 저장 결과](docs/INCIDENTS.md#같은-여정에서-늦게-도착한-저장-결과)가 같은 여정의 새 좌석이나 거절을 덮는 현상을 재현하고, 웹과 API의 수정본을 격리 검증했습니다. 운영 1.5.29에는 포함되지 않습니다.
- [x] 운영과 같은 이미지의 격리 Redis에서 공통 보호가 만료되면 기록이 남아 있어도 조회 보류가 끝나고, 새 거절은 다른 프로세스에 반영되는지 확인했습니다.
- [x] [일반 오류의 대기 중복 집계](docs/INCIDENTS.md#같은-조건의-일반-조회-오류가-여러-번-집계된-경우)를 격리 재현하고 수정본을 검증했습니다. 실제 운영사 거절의 원인으로 확인되지 않아 운영 반영은 보류했습니다.
- [ ] [KORAIL 조회 제한](docs/INCIDENTS.md#2026년-12월-28일--시간표가-보이지만-korail-좌석-조회가-계속-제한됨)의 실제 운영 복구를 새 공식 조회 성공과 좌석 근거로 확인합니다. 서비스 정상 기동이나 보호 대기 만료만으로 이 항목을 완료하지 않습니다. 1.5.33에서 확인 조회, 등록한 대기의 반복 조회, 예매 1건의 결제 대기 확인까지 성공했습니다. 로그인은 재로그인 없이 유지됐지만, 반복 조회는 3,789회 성공한 뒤 12월 31일 17시 47분과 17시 59분에 다시 거절됐습니다. 관측 간격을 늘렸을 때 거절이 줄어드는지 확인해야 합니다.

- [x] 전용 프로필 기동 전 Singleton 정리 + 제출 전 로컬 실패 예산 환불 (t_14adcc7c): 전용 프로필 소유 기동은 시작 전에 `SingletonLock` 소유 프로세스 생존과 해당 `--user-data-dir`를 사용하는 Chrome 프로세스를 확인해 미점유로 판정된 경우에만 잔존 `Singleton*` 심링크를 정리하고, 점유 중이거나 판정할 수 없으면 파일을 건드리지 않고 기존 경로로 기동한다(main 점유 가드 `cleanup_dedicated_profile_singletons_before_launch` 기준). 기동 실패 로그에 프로세스 생존·디버그 포트 응답 상태를 남긴다. `browser_launch` 실패는 `browser_launch_failed` 마커를 사이드카 계약→투영→runtime까지 전파해 자동 로그인 롤링 예산(3회/24h)과 유휴 예산에서 반환하며, 제출 후 실패는 기존대로 차감한다. 검증: 카드 검증 기록 참조.

- [x] prewarm loginCheck 프로브 네비게이션+Network 캡처 하이브리드 전환 (t_901a47a9): prewarm·재사용 세션 프로브(`probe_reused_authenticated_session` → `probe_authenticated_session`)는 페이지 내 fetch(`Runtime.evaluate`) 대신 검색 페이지 네비게이션 중 사이트 자체 `loginCheck` XHR을 `Network.responseReceived`·`loadingFinished`·`getResponseBody`로 캡처한다(`pydoll/login_check_capture.py`). 429→호출 제한, 403→보호, 비-200·캐시 적중·비-JSON·shape 불일치는 판독 불가이며, 본문 판정(mime `application/json`/`text/html`, `strResult`/`h_msg_cd`, `errCode` 위생 로그)은 기존 프로브와 동일하다. 캡처 누락·타임아웃은 `BrowserSourceUnavailable`로 fail-closed하고 헤더 양성이 승격하지 않는다. 복원·수동·사후 확인 경로는 기존 `probe_official_authenticated_session`을 유지한다. `has_authenticated_header_dom`은 `DOM.getDocument` 전용 보조 판독이다. 검증: 목 CDP 하네스 36건(무관 후속 요청 무시·네비게이션 예외 후 verdict 유지 회귀 포함) + 카드 기준 파일 컨테이너 검증(검증 기록 참조), ruff·ratchet·mypy exit 0. 네비게이션 중 `loginCheck` 실제 발행 보장은 라이브 실측이 별도 승인 게이트로 남았다.

- [x] prewarm 제출 여부 관측성과 중복 가드(t_32e6e75b): 하루 289건(300초 keepalive, `session_keepalive_due` 기본 300초·범위 300~3600, `config.py:120-148`) 패턴은 이 변경으로 그대로다 — 루트 원인 수정이 아니다. 어댑터 prewarm은 로컬 근거가 유효하면 이미 `loginCheck`로 먼저 확인하고, 공식 확인 성공 시 자격증명 제출 없이 끝났다. 여기에 마지막으로 성공한 예열(공식 확인 또는 로그인)이 시작된 뒤 10초 이내의 중복 예열은 로컬 근거만으로 성공 처리해 `loginCheck`와 로그인 제출을 모두 생략하도록 했다(단축이 앵커를 갱신하지 않고, 세션 세대가 폐기되면 앵커도 비워 새 세대는 첫 예열에서 다시 공식 확인). 로그아웃·판독 불가·로컬 근거 소실 시에만 기존 경로대로 1회 로그인한다. 세 계층에 제출 여부를 남긴다: 어댑터 `KORAIL login prewarm decision session_valid=... login_required=...`(필요 표기, 실제 제출 여부는 다음 두 필드로 판단), 사이드카 `KORAIL login prewarm completed ... submission_dispatched=...`, API `Provider runtime prewarm completed ... submission_state=...`. 간격 상향·loginCheck DOM-only 전환은 후속 설계 카드 t_771604d8(blocked, needs_input)에서 별도 결정한다. 검증: 신규 회귀(신선도 단축·TTL 소실 1회 로그인·세대 폐기 후 재프로브) 포함 타깃·완료 기준 파일 컨테이너 검증은 카드 검증 기록 참조. 운영 실측(하루 로그인 횟수)은 재배포 후 별도 확인.
- [x] direct_navigation 잔존 evaluate 1건 DOM-only 전환 (t_507a22e8): v1.5.25 배포 후 실제 조회 2건 모두 `wait_result` 진입 직전 `script_len=2991` 평가 1건이 남는 것을 계측으로 확인했다. 호출 지점은 `navigate()` → `_snapshot()` → 드라이버 스크립트 `snapshot()`이며, 이를 `direct_navigation_snapshot()`(`DOM.getDocument` + `Page.getNavigationHistory`)으로 바꿔 `wait_result` 진입 전 evaluate 호출 0건을 계약 테스트로 고정했다. 네트워크 증거 갱신 순서·본문·URL·행 판독 입력은 `wait_result` DOM 폴링과 같고, 마커 판정 정규식과 보호 분류기는 바꾸지 않았다. DOM 판독 실패 시에는 스크립트 폴백 없이 `direct_navigation` 단계로 fail-closed 중단한다. 검증: 명령·종료코드는 카드 검증 기록 참조.
- [x] 조회 제한 관련 브라우저 변경 적용(운영 거절 지속, 단독 원인 미확정) — 검색 경로 Runtime 회피 + Mac UA 기동 플래그(t_6714fc94): 크롬 기동에 Macintosh Chrome 158 `--user-agent`를 고정하고(판별에 사용한 값과 동일), 열차 조회 폼 상호작용(역·날짜·인원 설정, 조회 클릭)은 조회 POST 이전 구간에 `Runtime.enable`을 보내지 않도록 폼 값 읽기를 `DOM.getDocument`/`DOM.querySelector`/`DOM.getAttributes`/`DOM.getOuterHTML`로, 더보기 히트 테스트를 `Page.getLayoutMetrics`+`DOM.getNodeForLocation`으로, 입력 지우기를 `Input.dispatchKeyEvent`로, pre-POST 스냅샷·시간 캐러셀 상태 읽기를 DOM/Input 도메인으로 교체했다. 다만 DOM 읽기 실패 시에는 script 폴백으로 강등된다(`pre_submit_snapshot`→`_port._snapshot`, `read_control_state`→`execute_script`) — 폴백에서도 `Runtime.enable`은 미발송이지만 `Runtime.evaluate`가 재유입될 수 있다. 판별 근거는 `Runtime.enable` 감지뿐이므로, 공지 분류기(`search_notice`)의 `Runtime.evaluate`와 pydoll 요소 조회·클릭 내부의 `Runtime.evaluate`/`callFunctionOn`은 잔존한다(도메인 enable 없음). JS가 프로퍼티로만 설정하는 입력값은 DOM 속성으로 읽을 수 없으므로 적용 확인은 다이얼로그 닫힘으로 하고 적용한 값은 드라이버가 기록한다 — 프로퍼티 전용 불일치는 더 이상 검출하지 못하는 트레이드오프(관련 실브라우저 테스트 5건이 새 계약에 맞게 갱신됨). 로그인·예매 경로는 변경하지 않았다. 검증: 단위 122 passed, 격리 컨테이너 실브라우저 `test_korail_pydoll_browser.py` 71 passed(exit 0), ruff(E,F,I)·mypy exit 0. `test_korail_browser_automation.py` 컨테이너 실행과 전체 스위트는 카드 검증 기록 참조.
- [x] 백업 복구키 검증의 age 1.4 PQ 키 오거부 수정(t_87edc965): railwait CLI 설치·업데이트 흐름(`ensureBackupKey`)이 컨테이너 age-keygen(v1.4.0+, 기본 시크릿이 포스트양자 혼합 ML-KEM-768+X25519으로 변경)이 만든 `AGE-SECRET-KEY-PQ-1…`을 고전 프리픽스 `AGE-SECRET-KEY-1` 부분일치로만 인정해 "백업 복구키 생성 결과가 잘못되었습니다"로 거부하던 결함(신규 사용자 설치 블로커)을 수정했다. 검증은 행 단위 `AGE-SECRET-KEY-` 패밀리 프리픽스 계약(scripts/test-backup-restore.sh의 기존 sed 계약과 동일 기준)으로 바꿔 고전·PQ·미래 패밀리 변형을 모두 받고 무관 출력·8192바이트 초과는 계속 거부한다(행 중간 프리픽스는 거부로 강화, fail-closed 유지). 수신자 쪽(`age1` 접두·`^age1[a-z0-9]+$`)은 PQ 공개키(`age1pq1…`)가 이미 통과함을 공식 문서(age-encryption.org/pq-warning·v1.4.0 릴리스 노트 2026-12-01)+컨테이너 실측(postgres:16-alpine의 Alpine 3.25 community age v1.4.0-r0)으로 확인·고정했다. 체인 일관성: 공개키 파생(`age-keygen -y`)·암호화·복호화가 모두 동일 backup 이미지 내 age 버전으로 동작하고 이미지 내 체인은 age≥1.3.0이면 PQ stanza를 복호할 수 있다(공식); 기존 고전 키·백업은 1.4 이미지에서도 복호 가능(경고만). 검증: 신규 계약 테스트 4종(PQ 수용 RED→GREEN, 고전 무손상, 비정상 출력 거부, 사전 배치 파일 양 형식 재사용) — 명령·종료코드는 카드 검증 기록 참조. 임시 우회: 고전 형식 `.railwait/backup.env` 사전 배치 시 생성 경로를 건너뛴다(테스트로 고정).
- [x] 조회 제한 추이 보고 동기화 (커밋 ce738bd, t_cd054047 항목②, 리드 적용)
- [x] 조회 제한 트렌드 스크립트 진행 중 에피소드 오표기 수정(t_dc0a3a80): 점검 행이 OPEN 에피소드를 `RECOVERED(없음) 100.000%`로 전사하던 모순 — `TREND_EPISODE` 행에 `state=open|closed`·`recovered=yes|no` 마커를 추가하고 성공 0 창은 수치 비율 대신 `표본없음(창내성공0)`을 싣는다(WARN 판정·복구 사례 행 형식 불변). 검증: 계약 테스트 4종 RED→GREEN(기존 22건 무손상) + 읽기 전용 운영 재실행 대조(명령·종료코드는 카드 검증 기록 참조). 후속: 점검 크론 프롬프트 행 예시 갱신(리드).
- [ ] 내일 첫 점검 보고 행 실관측 결과 확인 (조회 제한 추이 보고)
- [x] 조회 제한 추이 행 어휘 결함 수정(t_0ef714e6): 진행 중(미복구) 에피소드의 `TREND_EPISODE` 행이 `recovered_at=-` 자리표시자 대신 경과 분(`elapsed_min=…`)을 내보내도록 바꿔 일일 점검 보고 행의 '에피소드 RECOVERED(없음) 100.000%' 모순 표시(t_32db4c06 §4)를 차단했다. 판정 로직·임계값·종료코드(0/11/30/40)·복구 완료 행 형식은 불변이고 출력 표기만 바꿨다(JSON 에피소드 객체도 같은 어휘 — 진행 중이면 `elapsed_min` 정수, 복구 완료면 `null`). 계약 테스트는 진행 중/복구 완료 양쪽 행 스냅샷+JSON 패리티로 고정했다(대상 24건 — 명령·종료코드는 카드 검증 기록 참조). 크론 점검 프롬프트 보고 행 예시 교체 문안은 카드 코멘트에 인계(리드 적용).

- [x] 관리자 SSO는 기본적으로 꺼져 있습니다. 격리한 Compose 환경에서 웹의 연결 설정, SSO 켜기와 끄기, 최초 로컬 비밀번호 설정, 전환 실패 시 기존 로그인 유지, 서버 터미널 복구를 확인했습니다.
- [x] OIDC Discovery와 ES512 검증을 적용했습니다. 테스트 공급자로 다른 발급자 경로와 잘못된 메타데이터 거부를 검증했습니다. Keycloak 26.8.2에서 지정한 단일 관리자와 최상위 그룹 확인, 로컬 로그인 차단, 백채널 로그아웃과 그룹 제거 후 5분 내 API·SSE 접근 차단을 확인했습니다.
- [x] 격리한 HTTPS 환경에서 OIDC 콜백 중복 요청 방지, 클라이언트 교체와 관리자 전환을 확인했습니다. 자동 테스트로 로그아웃·서버 복구 전에 시작한 로그인 차단과 갱신 작업 간의 경합을 확인했습니다.
- [ ] 운영 공급자의 서명 키와 그룹 매핑, 실제 HTTPS 콜백 및 백채널 경로, 그룹 회수 시간을 [배포 절차](docs/OIDC.md)에 따라 확인합니다.

- [x] C1 패시브 세션 어테스테이션 (t_5de77557, 설계 A1 — docs/PASSIVE_SESSION_ATTESTATION_DESIGN.md): 결제보류 재확인 등에서 공식 목록 읽기(예약 목록·발권 목록 exact 경로 완결 판독)가 성공하면 동일 세대의 재사용 근거(`last_verified_at`·`last_used_at`)를 갱신해 창당 loginCheck 중복(최대 2회), 백오프 중 일시적 `not_checked` 오판, 유효 세션 조기 재로그인을 줄인다. 판독기가 목록 양성·목표부재(완결 판독)·발권 정확 매치에 내부 불리언 `session_attested`를 세운다(기본 False — 상세 경로 전용 읽기·불확실·인증 필요·보호 응답·로컬 거부·애매는 미갱신, 신규 외부 필드·계약 0). 어댑터 퍼사드가 활성 세션 일치 시에만 액터 `attest_official_session_read()`를 호출해 타임스탬프를 갱신하고 `source=<상수>` 로그만 남긴다 — 재기동·재인증·`searches_started` 증가 없음. OPERATIONS 2곳·POLICY_AND_SAFETY "상태의 근거" 1곳 동기화. 검증: 신규 회귀 6건(함수 5 + 오너 파라미터 케이스 1) 포함 타깃 9파일 `1083 passed`(exit 0), 격리 컨테이너 전체 스위트 `6349 passed`(exit 0, 직전 앵커 6338 이상), ruff·format ratchet·mypy(187 files)·`uv lock --check` exit 0.
- [x] 유휴(cold) 계정 유한 예산 자동 로그인(t_b74b7077, 옵션 B): KORAIL에서 `not_checked`이고 어댑터에 READY 증거가 없으며 같은 계정 연결(행 식별자+크리덴셜 버전)로 최근 24시간 안에 수요를 실측했을 때, 기존 보호 게이트를 지키며 무수요 제출을 한 번 허용한다. 사이드카 요청 전에 Redis 예산을 선점한다. 제출했거나 제출 여부가 불확실하면 차감하고, 423·defer·확인된 제출 전 실패만 반환한다. 증거 기반 승격은 수요로 기록하지 않는다. 격리 회귀 및 표면 계약 검증을 완료했다(명령·범위·수치는 카드 검증 기록 참조). [정책](docs/POLICY_AND_SAFETY.md)과 [운영 절차](docs/OPERATIONS.md) 참조. 24시간 수요 조건은 t_258a204a에서 완화됨(아래 항목).
- [x] 유휴 예산 수요 조건 완화와 근거 소실 해제(t_258a204a): cold+`not_checked`에서 최근 24시간 수요 이력을 요구하지 않는다. 관찰 마커는 정체 판독에만 사용한다. 근거 소실 시 종전 마커 해제 조건과 일일 상한은 아래 항목을 따른다.
- [x] KORAIL 자동 복구(t_c86ed0e1): `not_checked`와 공식 근거가 만료된 `READY`를 정기 확인 기한까지 방치하지 않는다. 보호 대기 후 1회 시도, 같은 세대의 뒤늦은 인증 근거 반영, 성공 후 중복 방지, 수요 없는 콜드 에피소드당 1회, 수요 전환·재시작을 합쳐 계정 행별 최근 24시간 3회, 소유자 경합과 실패 백오프를 격리 검증했다. 재연결한 행은 이전 행의 일일 대기를 잇지 않는다. 예산 선점 후 호출 직전과 인증 저장 시 계정 행·버전을 확인한다. 강등 후 소유자 조회·정산 오류나 취소가 발생해도 확인된 요청만 한 번 정산하며, 교체·불명 마커는 유지한다. 최초 예열과 정기 점검에서 강등·정산·선점 후 계정 확인 중 일시적인 DB 오류가 발생해도 같은 관리자가 정상화 후 한 번만 복구하는지 격리 검증했다. 정산 중 종료 요청과 커밋 오류가 겹쳐도 추가 조회나 예열 없이 종료하며, 남은 대기 기록은 다음 관리자가 한 번만 처리한다. [운영 절차](docs/OPERATIONS.md#korail-로그인-미확인-시-자동-복구) 참조.
- [x] `not_checked` 정체 감시 크론 경고 확장(t_99e1a451 — 같은 21분 정체 사건 후속, 옵션B 뒤속): 감시 크론(435a48e9c4ee, 매 60분)이 계정별 `not_checked` 정체를 판정한다 — `not_checked` + 행 개정 경과(`updated_at` 기준) 24시간 초과 + 수요 0(keepalive 수요 게이트와 동일 정의) + 옵션B 지출 마커 부재 → 경고 1줄(`⚠️ [정체] not_checked 정체 — 경과 <시간>h, 수요 0, 예산 마커 부재` — 계정 식별자·로그 원문 미포함, 마스킹 규칙). 임계 24시간은 수요 관찰 마커 TTL·보호 계단 캡과 같은 기준(t_258a204a 이전에는 복구 경로 셋이 닫힌 상태였음 — 이후엔 수요 이력이 없어도 유휴 예산이 열려 정체가 대부분 다음 콜드 틱에서 자동 재구축되고, 크론은 읽기 전용 안전망으로 남음). 판정은 읽기 전용 스크립트 `scripts/check-provider-stagnation.sh`(psql/redis-cli 값을 인자로 받고 쓰기는 하지 않으며 `STAGNANT <시간>`/`OK` 출력), 계약 회귀는 `scripts/test-check-provider-stagnation.sh`(mock 런타임 상태 10건, `make verify-ops` 연결). 기존 동결 재발 판정(15분 신선도) 무손상 유지. 검증: 신규 테스트 `10 passed`(exit 0), 기존 `test-backup-restore.sh` exit 0·`test-ops.sh`는 베이스라인과 동일한 exit 1(macOS GNU stat 한계 — 기존), 라이브 채증(21:31 KST — `not_checked` 7분+수요 0+마커 부재 → `OK`, mock 25시간 → `STAGNANT 25.0`), 크론 프롬프트 갱신·재개. 판정 기준 문서화는 docs/OPERATIONS.md 수요 게이트 단락
- [x] 정체 크론 마커 판정 공백 보강 + 유휴 예산 주석 용어 통일(t_881ea5e1 — t_258a204a 리뷰 라운드 2 비차단 nit 후속): 정체 판정 스크립트(`scripts/check-provider-stagnation.sh`)가 임계 초과 정체가 확정된 뒤 예산 마커로 경고 종류를 나눈다 — 마커 부재는 기존 `STAGNANT <시간>`, 마커 잔존(불확실 제출(전송 실패·응답 소실·취소)이 남긴 지출 클레임이 자동 재구축을 봉인한 정체)은 `STAGNANT-BUDGET-SPENT <시간>`으로 명시 판정한다(변경 전에는 마커가 남아 있으면 24시간 초과 정체라도 경고 없이 OK로 통과하던 공백 — 변경 전부터 존재). 마커 입력은 0|1만 받고 그 외는 명시적으로 거부한다. 계약 회귀는 `scripts/test-check-provider-stagnation.sh` 15건으로 고정(마커 잔존 정체·경계 초과·수요 존재·음수 경과·오류 입력; RED 단계에서 신규/갱신 케이스 3건 실패 확인). `runtime.py` 유휴 예산 필드 주석을 문서 용어와 같은 "콜드 에피소드(근거 소실·어댑터 재시작)당 1회" 계약 단위로 통일하고 소스 주석 계약 테스트를 추가했다. 감시 크론 프롬프트(435a48e9c4ee)의 인라인 판정 규칙(마커 0 조건)과 같은 기준 갱신은 후속 운영 단계로 남는다. 검증: 정체 계약 15 passed(exit 0), 타깃 pytest 143 passed(exit 0, 주석 계약 테스트는 구 주석 복원 시 1 failed로 RED 확인), ruff `E,F,I`·format ratchet·mypy(188 files)·`uv lock --check`·`git diff --check` exit 0. 명령·수치는 카드 검증 기록 참조.
- [x] 로그인 이상 즉시 감시 크론 적용(t_787986bb — 12/15 동결 사건 사후): 매 5분 읽기 전용 스캔(cron 13003fce9af9, LLM 없음 래퍼)이 제출 실패·세션 소실 미복구 마커를 감지해 exit 10 시 조사 개시(에피소드 쿨다운 360분 중복 방지, 비민감 토큰만) — 평시 무음/FIRE·억제 양 경로 실증(2026-12-15, 첫 발화 실증(에피소드 쿨다운 억제 포함)으로 양 경로 확인). 기준안 `docs/LOGIN_ANOMALY_DETECTION.md`, 계약 테스트 포함. 기존 정체·신선도 기준 불변.
- [x] 로그인 이상 스캔 관측성 개정(t_e0f58607, 12-16 동결 재관측 파생 + 12-17 스코프 확장 — 스캔 파이프라인 계층만, 제품 동작 불변): 무음 게이팅을 가시화하고 로그인 게이트 홀드 경보를 신설한다. 상태 파일이 미발화 런에도 열린 에피소드 기록을 보존(`last_status`/`last_scan`/`observed_count`/`suppressed_streak`/`resolved_at` 문자열 필드, 구 2키 포맷 호환)하고 복구는 삭제 대신 `RECOVERED` 닫힘 기록으로 남기며(닫힌 기록은 중복 방지 오픈 에피소드에서 제외 — 판정 의미 불변), 매 런 룰별 `SUMMARY` 줄(관측 건수·억제 사유·다음 발화 가능 창)과 게이트 근거 줄(`GATE_HOLD`)을 추가했다 — 크론 래퍼 필터에는 무영향. 신규 신호 `GATE_HOLD_UNOBSERVED`(RULE_ORDER 끝): 게이트 마커 3종(`login gate rejected`/`hold heartbeat`/`deferred`)이 임계(기본 120분 — `--gate-hold-alert-minutes`, 0=비활성) 이상 지속되고 복구 마커가 없으면 exit 10, 홀드 지속은 상태 파일 크로스 런 누적·근거 90분 침묵 시 `STALE_CLOSED` 오탐 차단. 기존 3룰 판정·순서 불변 — 수정 전 기준선으로 캡처한 픽스처 매트릭스(16종 내장)로 전·후 판정 비교 회귀를 고정했다. 집계 장식 분리: 비JSON·빈 줄은 `ignored_text`, JSON 손실만 `malformed`(워커 플레인 텍스트가 손상으로 오인되던 문제). 저주기 캐너리 프로브 설계안은 문서로만 제안(docs/IDLE_COLD_LOGIN_RECOVERY_DESIGN.md §9 — 코드 적용·크론 주기 변경은 별도 승인). 문서 동기화: LOGIN_ANOMALY_DETECTION(카탈로그·신호·상태 구조·출력 계약)·IDLE_COLD §3 한 줄·OPERATIONS 스캔 단락(같은 커밋). 검증 수치·명령은 카드 검증 기록 참조.
- [x] 자동 예열과 필수 로그인 모두 제출 기록 전후에 공통 대기 상태를 확인한다. 예매 중 재인증이 보류되면 진행 기록을 보존하고 세션을 폐기한다.
- [x] 마지막 보호 확인이 끝나면 클릭 직전에 제출 관찰을 시작한다. 저장소 응답이 늦어져도 기한 안에 받은 `403`과 `429`를 각각 보호 응답과 호출 제한으로 처리한다.
- [x] 로그인 관찰 중단, 세대 없는 `cold` 장기화, 조회 제한(`http_replay`의 `8003`)을 따로 감지한다. `--query-day`로 한국 날짜별 조회량과 제한 분포를 집계한다.
- [x] 로그인 대기 중 페이지 읽기 실패와 제출 요청 미관찰을 `snapshot_reads`와 `last_poll_failure`로 구분한다. 두 신호만으로는 인증을 확정하거나 자동으로 재제출하지 않는다.
- [x] 제출 요청을 관찰한 뒤 문서 실행 컨텍스트가 사라지면 같은 탭에서 기존 기한 안에 한 번만 더 읽는다. 클릭 명령이 거부돼도 재제출하지 않는다.
- [x] 발신 스택을 확인하는 동안에도 응답과 전송 완료·실패를 기록한다. 클릭 오류나 대기 기한 만료보다 이미 관찰한 403·429를 우선한다.
- [x] 관찰 창이 닫히거나 제출 요청 그룹이 바뀐 뒤에 도착한 결과로 인증 성공이나 거절을 확정하지 않는다.
- [x] 같은 관찰 창과 요청 그룹에서 기한 내에 공식 로그아웃을 확인한 뒤, 진단용 본문 읽기가 늦어지거나 시간 초과로 끝나도 로그인 확인과 예열 모두 `auth_required`를 유지한다.
- [x] 위 조건에서 정상 페이지를 읽는 도중이나 읽기 전후에 기한이 지나도 문서 복구 여부와 관계없이 로그인 확인과 예열 모두 `auth_required`를 유지하며 `Retry-After`를 보내지 않는다.
- [x] 같은 조건에서 공식 로그아웃을 확인한 직후 진단을 시작하는 시점에 기한이 지나면 응답 본문을 요청하지 않는다. 로그인 확인과 예열 모두 `Retry-After` 없이 `auth_required`를 유지한다.
- [ ] 운영 반영 후 별도 승인된 수동 저장 1회에서 공식 인증과 계정 저장 성공을 확인한다. 폼을 제출했다면 `snapshot_reads>0`과 요청 관찰 결과도 확인한다. 복원만으로 끝나면 폼 경로는 미검증으로 남긴다. 보호 신호가 있으면 즉시 중단한다.
- [ ] 운영 반영 후 API 로그 수집과 일일 집계 보관 범위를 확인한다. 수동 조치와 구분해 대기 종료 후 자동 예열과 조회 재개 여부를 기록한다.
- [ ] 재배포 뒤 운영 확인: 스캔 스크립트 개정 반영(머지·배포) 뒤 평시 런에서 `SUMMARY` 7줄(게이트·신규 규칙 포함)과 상태 파일 에피소드 보존이 보이는지, 게이트 홀드 구간에서 `GATE_HOLD` 줄·`gate_overlap_min` 기록이 생기는지 확인한다. `GATE_HOLD_UNOBSERVED` 첫 발화 후 임계(기본 120분)는 운영 데이터 관측으로 조정 가능 — 배포는 사용자 승인 게이트.
- [x] 로그인 제출 전송 경로 복원(t_879c514e, 12/15 사이트 재배포 사건 대응): 제출이 `open()` 뒤에서 정체하던 결함을 전송 경로에서 복구한다. 메커니즘 귀속 정정(t_b10d1ab6 해부): 기존 기록의 "사이트 BotManager 에이전트가 dynaPath 판정(-8003) 중 POST를 XHR send 계층에서 보류"는 현 세대(BM-browser-agent-1.9.1) 정적 분석으로 반증됐다 — send 래퍼 전 단계(미준비·세트 없음·비보호·에이전트 없음·서명 성공)가 네이티브 전송 1회로 수렴(fail-open)하고, -8003 판정 지점은 서버이며(클라이언트에 -8003 상수 부재), 관측상의 두 분기 갈라짐(요청 무음·서버 거부)은 관측 계층(옵저버의 비동기 기원 스택 조건 XHR 드롭) 사각지대로 설명된다. 언랩 효과(와이어 복원)는 최상위 래퍼(dp.helper 교체 클래스) 제거로도 설명되며, 재발 시 남는 dp.helper 게이트 후보는 강한 가설로만 기록된다(해부 보고서 §5-2). 격리 하네스 5회 실행(v5~v9, 동일 이미지·seccomp·Xvfb·프로덕션 입력 클래스)에서 래핑 체인 복구 시 사이트 흐름의 `loginProcess` 네이티브 POST가 와이어로 나가고 서버 응답을 받음을 실측했다 — 서버 판정(-8003/-4001)은 지문·참조자·워밍업 축을 모두 바꿔도 불변이라 전송 경로 복원의 한계를 카드 보고에 기록했다. 복원 방식: 클릭 직전 현재 문서에 숨김 iframe 레짐의 XHR 참조를 회수·대입(사이트 봇 관리 에이전트 래핑 우회)하고 항등 검증 후 진행(순수 `execute_script` 경로, 문서 시작 주입 없음 — POLICY_AND_SAFETY "현재 문서에만 적용" 원칙 정합), 실패 시 페이지를 그대로 둔 채 수정 전 경로로 진행하는 fail-open, 로그인 판정 무변경. `KORAIL_LOGIN_UNWRAP_TRANSPORT`(기본 꺼짐 — 2026-12-16 t_c20a47ed에서 반전, `true`는 수정 후 언랩 경로 사용 — compose 어댑터 섹션 패스스루, 환경변수 변경은 컨테이너 재생성 뒤 반영). 계약 회귀: 신규 `tests/test_korail_login_transport_unwrap.py`(JS 원천 계약·분류·fail-open·배선 순서/서명) — 검증 수치는 카드 검증 기록 참조. OPERATIONS·.env.example 동기화. 리뷰 라운드 2 동봉: 컴포즈 킬스위치 패스스루+핀 계약 테스트, JS send 가드(병적 레짐 위양성 차단), 문서 문구 메커니즘 정정, 타임아웃 한계 기록.
- [x] 로그인 제출 관측 보강(t_6af54778, t_a2165599 보고서 §9 파생 — 코드 계측만, 제품 동작 불변): 클릭 적중 검증 이식(디스패치 직전 `elementFromPoint` 프로브·좌표 재조준 1회·`click_target_missed` 명시 관측 — 와이어 도달을 증빙한 하네스 v9 방식), 클릭 1.5초 후 DOM 구조 스냅샷(4개 불리언+활성 요소 태그만, 값·비밀 없음, 독립 증거 슬립이라 기존 틱 캘리브레이션 슬립 미소비), 클릭 직전 입력 재증빙(`preserved|cleared|error` — 관측 전용, 어떤 결과든 클릭은 진행), 사이드카 `_login_request` 상관 시작/종료 로그(`provider_sidecar_request_*` + `REQUEST_ID_HEADER`, `confirm_reservation` 미러 패턴 — 리뷰 라운드 1에서 어댑터 측 verify-login/prewarm-login 핸들러도 같은 헤더를 바인딩하도록 확장: 응답 에코 + 핸들러 로그줄 `request_id`)를 추가했다. 어드미션 배선(P1-2)은 `requests=[]` 실패-type이 `login_failed` 증가 지점을 우회하는 사실을 의도적 우회로 문서화(드라이버·엔드포인트 주석 + OPERATIONS 독해 가이드; 배선은 쿨다운 억제 위험으로 판별 뒤 후속 후보). 원시 CDP 병행 캡처(P0-2)는 설계만 기록(미발화·별도 승인). 마커 카탈로그·분기 판별 결정 테이블 신규 작성(`docs/OBSERVABILITY_MARKERS.md`, t_7359451a 시계선 배경 포함 — H-A(b)/H-B/H-C/H-D/복원실패 분기 판별 기준). 리뷰 라운드 1 수정분 반영: 스냅샷 관측 호출측 예산 상한(합계 2.5초·`reason=timeout` 강등)과 취소 정리 경계 정합, 재조준 디스패치 예외 포획(`reaim_outcome` 닫힌 토큰), 관측 재증빙의 포렌식 슬롯 보존(capture=False 미기록), 카탈로그 문구(비밀값 계약·종결 어미) 교정. 라운드 2(사용자 지시 12-16): 스크린샷 관측 게이트(`KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION`, 기본 off) — 로그인 시도의 pre_input/post_click/give_up 시점 CDP 스크린샷을 로그 바인드 디렉터리에 비공개 저장, 마커는 메타만. 더미 하네스 전용. 라운드 3: 파일 작업을 단일 전용 작업자로 옮기고 캡처와 합산해 상한을 적용했다. DOM·스크린샷 CDP 호출 취소 시 해당 대기 등록만 정리한다. 검증 수치는 카드 검증 기록 참조.
- [ ] 재배포 뒤 운영 확인: 배포 승인·컨테이너 재생성 뒤 다음 운영 로그인 시도의 어댑터 파일 로그에서 마커 배열(`click target check|missed` / `pre-click value attestation` / `post-click DOM snapshot` / `provider_sidecar_request_*`)이 남는지 확인하고, `docs/OBSERVABILITY_MARKERS.md` 결정 테이블대로 가설(H-A(b) 클라이언트 차단 vs H-B 클릭 어긋남 vs H-C 입력 소실 vs H-D 채널 변경)을 1차 판별한다. 마커 줄에 입력값·비밀값이 없는지(불리언·토큰만) 재확인한다. 실계정 시도는 사용자 승인 창에서 별도 진행한다. 이미지 픽셀에 로그인 식별자 등 민감정보가 남을 수 있으므로, 픽셀 노출 방지책 검증과 별도 승인 전에는 실계정 스크린샷은 켜지 않는다.
- [ ] 재배포 뒤 운영 확인: 새 플래그 반영 뒤(플래그를 켠 환경 기준 — 기본은 꺼짐, t_c20a47ed에서 반전) 자격 증명 클릭 전에 어댑터 로그 `KORAIL login transport unwrap stage=pre_submit outcome=restored`가 남고 로그인 제출 요청(loginProcess POST)이 와이어에서 관측되는지 확인한다. `outcome=not_restored`로 남으면 fail-open으로 기존 실패 단계 판정(페이지 계층 등)이 그대로인지 확인한다. 실계정 종단 인증 확인(1회, 보호 신호 시 즉시 중단·재시도 금지)은 리뷰 승인 뒤 사용자 승인 창에서 별도 진행한다. 환경변수 값 변경은 어댑터 컨테이너 재생성 뒤에만 프로세스에 전달된다.
- [ ] t_c86ed0e1·t_2104272e 배포 후 다음 날 평시 사용에서 저장 없이 `로그인 확인됨`으로 돌아오는지 확인한다. 상태 소실 또는 모든 제한이 풀린 시각부터 1~2분 안의 첫 자동 시도와 다음 주기 같은 세대의 인증 근거를 대조한다. `Provider runtime idle login admitted`는 선점이지 제출이 아니다. 응답 유실 시 유휴 마커 유지, 보호 보류 시 미제출, 성공 후 중복 없음, 최근 24시간 상한을 확인한다. 자연 소실이 없으면 미검증으로 남기고 강제로 로그아웃하거나 보호를 초기화하지 않는다.

- [x] 로그인 제출 계측 ① 관측 창 생존 카운터·필터 드롭 요약·버퍼 교차검증·원시 캡처(t_f53ba897, t_a2165b6e §10-1 파생 — 계측 전용, 리드 병합 P0-2 포함): 다음 로그인 제출 실패에서 "요청이 와이어에 나갔나, 나갔지만 관찰자 필터 밖인가"를 포렌식 수작업 없이 한 번의 로그로 가른다. 마커 4종(모두 INFO·신규 라인, 기존 고정 로그 라인 무수정·전부 fail-open): ① `KORAIL login observation armed ...` 등록 시점 소유권 축·창·TZ·프로필 모드 토큰+원시 캡처 오픈 토큰 ② `... window ...` 인증 대기 창 생존 카운터(ticks·probes·duration_ms·last_poll_state)와 옵저버 필터 드롭 요약(raw/accepted/dropped_type/host/method/excluded_other — 필터 게이트 이전 총계라 지각 이벤트 차이도 노출) ③ `... raw capture ...` 같은 페이지 타깃의 두 번째 CDP 연결 무필터 병행 캡처 요약(총 요청·공식 POST·완료·지연 최대·비민감 엔드포인트 버킷 ≤24행) ④ `... buffer crosscheck ...` 정리 보장 뒤 옵저버 카운트 vs pydoll 내부 버퍼 불일치 신호(discrepancy·상위 버킷 ≤8행). 버킷 키는 (CDP 타입, HTTP 메서드, 호스트, 개수)뿐 — 경로·query·본문·비밀값 미탑재. 제품 동작 변경 0(제출 로직·재시도 정책·판정·주입 클럭 소비 불변). 검증: 신규 회귀 26건(raw 캡처 14·컨텍스트 마커 9·드라이버 창 3) — RED는 베이스 코드에서 신규 타깃 `3 failed`+`9 failed`(마커 부재로 판별 불가 재현), GREEN 타깃 4파일 `495 passed`(Python 3.12.16, exit 0), 핀 계약 스위트 6파일 `878 passed`+기저 환경 실패 1건(playwright Chromium 호스트 미설치 — 격리 컨테이너에서 통과 확인), 격리 컨테이너 전체 스위트 `6703 passed`(exit 0, 실패 0), ruff `E,F,I`·format ratchet·mypy(200 files)·`uv lock --check` 전부 exit 0. 문서 동기화: OPERATIONS.md 로그인 제출 관측 단락에 마커 4종 명세 추가(같은 커밋). 판별 규칙·필드 상세는 OPERATIONS 참조
- [ ] 재배포 뒤 운영 확인: 차기 로그인 제출(성공·실패 불문)에서 어댑터 로그에 관측 마커 4종이 남는지(`armed`는 시도마다 1회, `window`는 대기 종료 시 1회), 실패 1건에서 `window` 줄만으로 필터 밖 드롭(`dropped_*`>0)과 와이어 무음(`raw_requests=0`+`ticks` 양수)의 후보 분류가 가능한지(확정 판별은 원시 캡처 요약·버퍼 크로스체크와 함께 — OPERATIONS 판별 규칙) 확인한다. 원시 캡처가 켜진 시도(`raw_capture=armed`)에서 `raw capture` 요약과 `buffer crosscheck discrepancy`가 같은 시도의 와이어 실측과 어긋나지 않는지 대조하고, 비밀값·URL 원문이 네 줄 어디에도 없는지 재확인한다. 배포는 사용자 승인 게이트
- [x] 로그인 제출 계측① 리뷰 라운드1 수정(t_f53ba897, D1~D4 — 계측 전용 유지, 제품 동작 변경 0): 리뷰 판정(차단 D1·D2, 경량 D3·D4)을 후속 커밋으로 수정. D1 원시 캡처 클로즈를 비동기 대기로 전환 — 벤더 `ConnectionHandler.close`가 `async def`인데 동기 호출하던 자리에서 시도마다 프라이빗 CDP 소켓·수신 태스크가 누수되던 결함(라운드1 컨테이너 게이트의 유이한 경고 `coroutine ... never awaited`로 런타임 포착)을 해소하고, 클로즈는 취소에도 완주하는 shield 드레인 형태로 고정 — 테스트 대역도 코러터핀으로 교체해 같은 결함을 스위트로 못 잡던 공백을 메움. D2 버퍼 크로스체크 스냅샷을 정리 보장 코루틴 안·네트워크 이벤트 정리 전 시점으로 이동 — 운영 기본 경로(`network_owned=true`)에서 벤더 `NetworkEventsNotEnabled` 게이트가 마커④를 `read_failed`로 확정 사멸시키던 결함 해소(라인은 정리 보장 뒤 발행 설계 유지). D3 `BUFFER_READ_TIMEOUT_SECONDS`(1초)를 창 시작·종결 버퍼 읽기에 배선 — 무한 대기 해소. D4 원시 캡처 `Network.enable`의 CDP 오류 봉투(`error` 키)를 `enable_failed`로 승격 — armed 오기록 방지. 마커 4종 서식·토큰 사전 무변경(문서는 스냅샷 시점·판별 규칙 보강만, 추가 전용). 검증: 회귀 신규 4건+코러터핀 강화 5건 — RED는 수정 전 코드에서 결함별 재현(`8 failed`: 대역 미대기 경고 5·게이트 사멸 1·무예산 1·오류 봉투 오기록 1), GREEN 호스트 타깃 5파일 `500 passed`·핀 계약 6파일 `878 passed, 1 deselected`(실렌더러 스모크는 컨테이너에서 통과 확인)·격리 컨테이너 지적파일 `50 passed`(미대기 코루틴 경고 0)·격리 컨테이너 전체 스위트 `6707 passed`(exit 0, 경고 0 — 라운드1 앵커 6703+신규 회귀 4)·ruff `E,F,I`·format ratchet·mypy(200 files)·`uv lock --check` 전부 exit 0. 재검증은 리뷰 라운드2에서 진행
- [x] 로그인 제출 계측① 리뷰 라운드2 수정(t_f53ba897, F1~F3 — 계측 전용 유지, 제품 동작 변경 0): sol 2차 검토가 제기한 차단 3건(리뷰 세션 2곳 프로브 독립 재현)을 후속 커밋으로 수정. F1 원시 캡처 핸들의 유일 해제 지점(capture.close())을 정리 보장 코루틴 안으로 이동 — 클라이언트 중단처럼 호출자 취소가 정리에 들어와 finish_owned_cleanup이 취소를 재발생시켜도 프라이빗 CDP 소켓·수신 태스크가 누수되던 결함 해소(반복 취소 회귀: 탭·원시 핸들 양쪽 정리 완주 단언, 증거 라인 스킵 설계 유지). F2 버퍼 게터·원시 클로즈의 자식 전용 CancelledError(BaseException이라 except Exception 경계 관통)를 Task.cancelling() 판별자로 분리 — 자식 취소는 read_failed 강등 후 정리 계속·라인 스킵, 진짜 호출자 취소만 전파(무취소 호출자에게 취소 도달 차단). F3 포화 deque 롤오버 감지 — 시작 길이가 벤더 상한(MAX_NETWORK_LOGS, 지연 임포트) 이상이거나 비로그 기준점(창 시작 첫 항목 객체)이 교체되면 경계 불신으로 evicted/discrepancy=- 강등(시작·종결 길이 비교의 거짓 일치 차단, 새 토큰 0). 비블로킹 2건 동봉: observer_raw를 스냅샷 시점에 동결(지각 이벤트 거짓 불일치 제거)·문서 정합 3소(CHECKLIST 어휘 정렬, 1초 예산=wait_for 취소 요청 예산 명시, 예산 테스트 외부 한계를 패치값 0.05s와 기본값 1.0s 사이로 조여 호출 시점 바인딩 고정). 마커 4종 서식·토큰 사전 무변경. 검증: 신규 회귀 6건 RED(수정 전 코드 결함별 재현: 반복 취소 핸들 미해제 1·자식 취소 관통 2·포화 거짓 일치 1·기준점 파라미터 부재 1·동결 창 오탐 1)→GREEN 호스트 타깃 5파일 `506 passed`·핀 계약 6파일 `878 passed, 1 deselected`·격리 컨테이너 전체 스위트 `6713 passed`(exit 0)·ruff `E,F,I`·format ratchet·mypy(200 files)·`uv lock --check` 전부 exit 0. 재검증은 리뷰 라운드3에서 진행(고정 SHA 게이트 재실행+공유 프로브 재현)
- [x] 로그인 제출 계측 ① 리뷰 라운드 3 수정: 버퍼의 `Network.requestWillBeSentExtraInfo`를 요청 수에서 제외하고, 교차검증 시 콜백과 버퍼를 동일한 스냅샷 구간에서 집계합니다. 실제 pydoll을 소켓 없이 구동한 회귀 테스트로 보조 이벤트 제외, 캡처 준비 중에 발생한 요청과 늦게 시작한 콜백의 제외, 실제 콜백 누락 시의 불일치 신호를 확인했습니다. `window.raw_requests`와 마커 서식, 제출 및 재시도 정책은 그대로 유지합니다.
- [x] 로그인 제출 계측 ①: 클릭 오류나 호출자 취소로 인증 대기에 들어가지 못해도 관찰자 정리 전에 `window`를 한 줄 기록합니다. `aborted:<예외종류>`와 0인 대기 카운터를 남기고, 이미 관측한 필터 드롭 건수는 보존합니다. 합성 회귀 테스트로 클릭 1회, 원래 예외 전파, 관찰자 정리, 정상 클릭 뒤 요약 중복 없음까지 확인했습니다.

- [x] 관찰 소스 사망 상류 차단(`t_4f4bb04c`): 프로덕션 로그인 관찰 창의 CDP 디버거 도메인 제거
  (`Debugger.enable`·`setAsyncCallStackDepth(16)`·요청별 발신 스택 조회·정리 시 디버거 해제) —
  제출 후 내비게이션 창에서 디버거 첨부 중 관찰 소스가 사망하던 서명(`aborted:BrowserSourceUnavailable`
  ticks≈210·probes=0·`last_poll_failure=missing`)의 현장 재현 4건(12-17~18, 제4건 v1.5.16에서
  armed 행 `debugger_owned=true` 활성 채증)에 대한 상류 원인 차단. 발신 증빙은 인라인 분류로
  전환 — 공식 보호 래퍼 경유 호출은 `unresolved`/`handler=unknown` 강등이 정상 독법이고 동기
  스택 증빙·정확 로그인 필드셋 본문 판독 경로는 보존. 오너측 세대·행렬 가드(`t_2104272e`)는
  무수정(보완 관계), armed 마커의 `debugger_owned`/`async_stack_owned`는 영구 `false` 불변
  증거로 상주(`true` 재출현 = 계약 회귀 신호). 테스트: 은퇴 6함수+재계약 1(드라이버 지문 단정 —
  디버거 도입과 동일 커밋 `6252b15` 동승)+신규 2+이름 변경 2, 적녹 직접 대조(컨텍스트/방출
  구본드 9F/58P exit 1→신본드 동일 2파일 67P, 하네스 포함 3파일 109P, 전부 exit 0 / 드라이버
  구본드 1F exit 1→1P exit 0). 검증: 격리
  컨테이너 전체 스위트 7299 passed·8 skipped exit 0(822s), 호스트 문서핀 계약 32 passed, 포맷
  레칫·`ruff check`(E,F,I)·mypy 기본(200파일)·mypy `--strict`(변경 src 2파일) 전부 exit 0.
  문서: OBSERVABILITY_MARKERS 방출 증빙 열화 계약 단락, OPERATIONS 등록 로그·관찰 창 동작·
  발신 카운터·`handler=unknown` 독법 4곳 갱신. 배포 후 확인(v1.5.17, 리드 릴리스): armed 행
  디버거 필드 `false` 유지, 관찰 창 abort 서명 부재, 래퍼 경유 제출의 호출지점 `unresolved`
  정상화(결함 아님).
  리뷰 라운드 1 수정(리뷰 판정 #1442 → 리드 결정 #1443 옵션 (b)): 파생 결함 D1(래퍼 경유 확정 행의
  본문 보호 검출 유실)·D2(부트스트랩-only 코너 프로브 게이트 개방)를 차단했다 — 정책 후보 선택을
  역할 제외 규칙에서 와이어 내용 정체성(확정 로그인 필드셋 유일 행)으로 바꿔 `_refresh`·분류 가드·
  재확인이 공통으로 소비하는 `_policy_request_ids` 한 곳에 고정했고, 페이로드 없는 행은 후보에서
  빠진다(부트스트랩-only 창은 미스(`missing`) 유지로 프로브 게이트가 봉쇄되고, 확정 행이 둘 이상인
  모호한 흐름은 `unavailable` 유지 — fail-closed). 회귀 신규 5건(소유자 3+드라이버 시나리오 A/B)
  적녹 직접 대조(구본드 4F/1P exit 1→신본드 5P exit 0, 리뷰어 제로 상태 독립 재유도 일치), 피계
  fixture 적응 오너 배터리 42함수+통합 하네스 2파일 11함수 16노드(reserve_once·스크린샷 관측 —
  로그인형 방출에 정확한 필드셋 부여, 비로그인 방출·메커니즘 테스트는 무변경), 호스트 5파일
  배터리 780 passed·하네스 2파일 146 passed 전부 exit 0. 문서:
  OPERATIONS 제출 후보 독법 갱신, MARKERS 내용 정체성 단락 보강, 본 항목 RED 수치 보정(10F/57P→
  9F/58P, #1435 합의)·오타 2건 수정(`(E,F$I)`→`(E,F,I)`). 정적 검사 재실행 전부 exit 0(uv lock --check·`ruff check`(E,F,I) 전체·포맷 레칫·mypy 기본
  200파일·mypy `--strict`(변경 src)). 격리 컨테이너 전체 스위트 재실행: 수정 전 트리에서 러너
  1회 7288P/16F/8S(exit 1 — 실패=set 예측 일치, 외부 파일 0, 원인은 위 통합 하네스 2파일) →
  하네스 수정 커밋 이후 최종 런 7304 passed·8 skipped·0 failed exit 0(기저 7299P/8S+신규 회귀
  5 산술과 정확 일치). 문서핀 계약 편집 후 재실행 32 passed exit 0.
- [x] 로그인 정책 후보 폴백 복구(깃 이슈 #16, 외부 제보 zeroday0619 — 공식 릴리스 v1.5.18 재보): `t_4f4bb04c` 리뷰 라운드 1의 내용 정체성 후보 선택(`e4e6f885`)이 실운영 코레일 DynaPath 로그인 POST를 정책 후보에서 영구 유출시키던 결함을 수정했다 — 실제 로그인 POST가 정확한 필드셋 대신 부분/확장 필드셋으로만 관측되면(`partial_login`/`login_with_additions`) 확정 시퀀스가 비어 관측 창이 `missing`에서 타임아웃했고, 실제 로그인은 성공했는데도 시도가 HTTP 503 `stage=login_response`로 끝나며 보호 봉투(`macro_err1`) 검출도 함께 죽는 부수 영향이 있었다. 수정: `_policy_request_ids`에 폴백을 추가했다 — 확정(`exact_login`) 행이 없을 때만 로그인 제출 형태일 수 있는 행(역할 `unresolved`/`login_submission`이고 페이로드 형태 `partial_login`/`login_with_additions`)을 후보로 선택한다. 정확한 필드셋은 계속 우선하고, 부트스트랩·통합 확인·상충 증빙 행은 계속 제외되며, 폴백 후보가 둘 이상이면 본문 판독 가드는 확정 행 다건과 동일하게 `unavailable`(fail-closed)로 남는다. 회귀 신규 6건(소유자 재현 1+우선순위 1+다중 폴백 1+역할 제외 파라미터 3)+드라이버 시나리오 1건(제보자 로그 패턴 재현 — 수정 전 `BrowserSourceUnavailable`, 수정 후 `marker_macro_err1` 보호 감지): RED 소유자 2F/4P+드라이버 1F(exit 1)→GREEN 대상 2파일 688 passed·로그인 계열 9파일 463 passed(exit 0). 문서: OPERATIONS 제출 후보 독법·MARKERS 내용 정체성 단락에 폴백 규칙 동봉. 배포 후 확인은 아래 운영 확인 항목 참조.
- [ ] 재배포 뒤 운영 확인: 차기 로그인 시도에서 관측 창 줄이 `last_poll_state=missing` 타임아웃(HTTP 503 `stage=login_response`) 없이 끝는지, 부분 필드셋 로그인 POST가 관측되는 환경에서 인증 저장까지 성공하는지(제보자 프로덕션 패치 로그와 대조), 폴백 후보 선택이 `sequence` 단독 후보로 기록되는지 확인한다. 배포는 사용자 승인 게이트.
- [x] 로그인 제출 계측 ②(`t_8f4c8c13`): 기존 요청 스택에서 확인한 핸들러와 분류된 제출 요청 수를 별도로 기록합니다. 로그인 페이지 로드 시 기존 설치 프로브에 공개 CDN 자산의 제한된 지문을 추가합니다. 클릭 적중·입력 유지·클릭 후 DOM은 `t_6af54778`에서 다룹니다.
- [ ] 로그인 제출 계측 ② 잔여: 요청을 전혀 내지 않은 핸들러의 실행 여부는 수동 요청 관측으로 판별할 수 없습니다. 운영에서 새 마커와 클릭·DOM 기록을 같은 시도에서 대조하는 검증은 별도 승인 범위입니다.
- [x] 로그인 제출 계측 ② 리뷰 라운드 1 수정(`t_8f4c8c13`): 발신 마커의 사전-arm 위양성을 차단하고 지문 경로의 변형 CDP 봉투를 막았습니다. 요청 콜백은 비동기 스택 해석 대기 전에 무장 창 신원을 스냅샷하고, `arm()`이 그 사이에 새 창을 열면 발신 카운터가 귀속을 거부합니다(진단 적재·기존 요청 분류는 불변). 지문은 평탄화 봉투·원격 타입 불일치 응답을 엄격 검증을 통과 못 해 미측정(`null`)으로 강등하며 설치 프로브의 관대 파싱은 그대로입니다. 회귀 5건(사전-arm(straddle)·사후-arm 대조군, 변형 봉투 2종·정격 제어서 응답 대조군) RED 3 failed/2 passed(exit 1)→GREEN 5 passed, 포커스 컨테이너 게이트 802 passed(exit 0). 문서 동기화: OPERATIONS.md에 발신 카운터 창 계약과 `truncated` 의미·엄격 봉투 강등 1줄씩 추가.
- [x] 로그인 제출 계측 ② 리뷰 라운드 2 수정(`t_8f4c8c13`): 발신 증거는 CDP 발생 시각이 현재 제출 창에 속할 때만 집계합니다. 소켓 없이 실제 pydoll 콜백을 실행해 늦게 처리된 사전 요청, 시각 누락·불일치, 정상 창을 대조했습니다. 지문은 원격 타입 `object`가 명시된 경우에만 기록하며, 타입 생략·`null` 응답은 미측정으로 남깁니다. 기존 진단·분류·설치 판독은 그대로입니다.

- [x] 로그인 제출 관측 보정 B3(t_a089ede3, 해부 보고서 §8 B3·§9-1 파생 — 계측 전용, 제품 동작 변경 0): 제출 실패 관측 줄(`requests=[]`+`page_load_failed`) 직후 시도마다 `_observe_login_modal_dom` 1회 발화(전 레이어)로 실패 지점의 모달 등가 상태를 남긴다 — 다음 운영 실패 1건이 "제출 POST가 나가 서버가 거절(모달 경로)"과 "요청이 애초에 안 나감(와이어 무음)" 중 어느 길인지 한 시도 축에서 가른다. 할 일 1 확인: 운영 로그 전수 (`services/railwait/logs/*`, 스캔 2026-12-16 KST)에서 원시 캡처 마커(`raw capture outcome=`) 0건 — 배포 빌드 `b46779e`(릴리스 1.5.14)에 계측① 모듈 미포함, 도입 커밋 `98e7b2d`가 배포 이후라 미반영 확정(운영 반영은 차기 재배포 게이트). 마커 명세: 고지 계층(`.layerWrap.emer_pop`)·역할 대화상자 셀렉터 계열의 가시 노드 유무와 닫힌 어휘 토큰의 거부 코드 등급 (`err_8003/err_8002/err_1405/macro_err/captcha/netfunnel/other/none`, 우선순위 고정·첫 일치)만 반환하고 모달 원문은 페이지 밖으로 내보내지 않는다. 호출측 예산 합계 2.5초(`MODAL_DOM_PROBE_BUDGET_SECONDS`)·평가 상한 2초, 초과·모양 드리프트는 각각 `unavailable reason=timeout`/`unreadable`로 강등(판정·재시도 간격·보호 분류·오너 수명주기에 영향 0 — 포스트 클릭 스냅샷과 동일 규율). 할 일 3: 클릭 마커(t_6af54778)·원시 캡처(계측①)·모달 마커의 시도 축 조인 기준과 α/β 판별 규칙을 `docs/OBSERVABILITY_MARKERS.md` 카탈로그 행+전용 섹션("제출 실패 α/β 판별")으로 고정 — 문자 별칭(해부 §4.2 α=무발동/β=발동+거부)은 참조용이고 판별은 토큰 기준; OPERATIONS.md 실패 관측 단락·관측 공백 메움 단락에 포인터 동봉. 할 일 4(필터 조건 4 완화 실험)는 목 업스트림 하네스 카드 (우회 1단계 t_7a94fc76의 1번 단계가 흡수) 연계로 이월 — 본 카드 범위 밖. 검증: 신규 회귀 RED 7 failed(마커 부재 재현)→GREEN, 호스트 관련 4파일 `301 passed`(exit 0), 격리 컨테이너 관련 게이트 `296 passed, 5 skipped`(문서핀 스킵 관례, exit 0), 격리 컨테이너 전체 스위트 내 트리 `6851 passed, 1 failed, 5 skipped` — 실패 1건은 무변경 베이스(93f8df0)에서도 동일 테스트가 동일하게 실패하는 기존 결함(`6829 passed, 1 failed, 5 skipped`; 워커 공유 로거 레벨 오염×정확 카운트 단정, 본 변경 무관, passed 증가분 +22는 신규 테스트 수와 정확히 일치), 포렌식스 하니스 6건은 본 작업이 발견·수정(명령 시퀀스 단정을 모달 프로브 제외 필터로 의도 보존), ruff(E,F,I)·format ratchet·mypy(200 files) exit 0
- [ ] 재배포 뒤 운영 확인: 차기 제출 실패 1건에서 실패 관측 줄 직후 `KORAIL login modal observation` 행이 남는지, 카탈로그 판별 표로 모달 경로(코드 등급 관측)와 와이어 무음(창 생존+캡처 공식 요청 0+모달 없음) 분리가 성립하는지, 행에 모달 원문·비밀값이 없는지 확인한다. 원시 캡처(`raw capture outcome=`, 계측①) 첫 발화와 같은 재배포 창에서 대조하며, 배포는 사용자 승인 게이트

- [x] 어드미션 게이트 관측성(t_8754df0e, 옵션 A — 부하·정책 무변경): provider 쿨다운이 백그라운드 예열·keepalive를 defer할 때 차단 사유(`gate`·`reason`·`retry_after_seconds`·`provider_call_id`)를 1줄 남기고, 예열 진입 거부(쿨다운 홀드·백오프·in-flight)는 상태 전환당 1회 `login gate rejected` 로그를 남긴다(10초 틱 반복 침묵). 관리자 전용 `provider-runtime-status`에 `login_gate`(게이트·사유·재시도까지 초수·`provider_call_id`, 게이트 열림 시 `null`, 어댑터 장애 시에도 유지)를 추가하고, maintain 루프에 1시간 주기 하트비트를 넣었다. 제공자 요청 증가 0, 판정 기준 변경 0, 비밀값 원문 미적재. mock 회귀: defer 로그·진입 거부 남발 방지·`login_gate` 노출·하트비트 남발 방지 계약으로 신규 6건 포함 타깃/스키마/경계 스위트 통과(`tests/test_provider_runtime.py` 등, 실행 수치 완료 보고 참조)
- [ ] 재배포 뒤 운영 확인: 실제 provider 쿨다운 defer에서 api 로그 `Provider runtime login gate deferred ... provider_call_id=...`와 runtime-status `login_gate`가 같은 사유·시각으로 관측되는지, 하트비트가 1시간 주기로 도는지 확인한다(12-04 동결 재발 시 원인을 배포 없이 구분하는 것이 목적)
- [x] 쿨다운 홀드 잔류 하트비트(t_f6bce164, t_8754df0e 잔여 gap 후속 — 관측 전용·저위험): 같은 홀드의 반복 거부가 첫 1줄 이후 침묵하던 구간(t_8754df0e의 "상태 전이당 1줄" 관례는 유지)에 시간당 1회 `Provider runtime login gate hold heartbeat provider=... gate=... reason=... remaining_seconds=N`를 추가했다 — 24h 홀드처럼 긴 홀드 잔류 중에도 "아직 차단 중"과 갱신된 잔여 시간이 로그로 남는다(12-04의 7.3h 무음 구간 재발 시 관측 가능). 홀드가 열릴 때(첫 거부 라인과 함께) 1시간 마커를 시작하고 매 시간 1줄, 홀드 만료·인증 복원(`finish_prewarm` authenticated)·계정 제거(`forget_provider`) 때 마커를 함께 비운다. 제공자 요청 증가 0, 판정 기준 변경 0, 게이트 이름·닫힌 사유 토큰·정수 초만 싣고 비밀값·`provider_call_id`는 싣지 않는다. 검증: 회귀 2건(시간당 주기 고정 단위 테스트 + 24h 재현 테스트 패턴 재사용 통합 테스트) 포함 4파일 `856 passed`(exit 0), 격리 컨테이너 전체 스위트 `6405 passed`(exit 0, 직전 앵커 6403+신규 2), ruff(E,F,I)·format ratchet·mypy(188 files)·`uv lock --check` exit 0. 문서 동기화: docs/OPERATIONS.md 로그 관례 단락에 하트비트 1줄 명세 추가, CHANGELOG는 다음 정형 릴리스 묶음 편입(t_e2dc8d7a 관행)
- [ ] 재배포 뒤 운영 확인: 긴 쿨다운 홀드(예: 보호 계단 24h) 잔류 창에서 api 파일 로그에 `login gate hold heartbeat`가 시간당 최대 1회 남는지, 홀드 만료 후 첫 재시도에서 `login gate rejected` 라인이 다시 1회 남는지 확인한다(비밀값 노출 없음 재확인 포함)
- [x] 보호 계단 ACL 드리프트 복구와 이벤트당 1단계 고정(t_cedde08c, 2026-12-04 단발 macro_err1 +24h admission 홀드 사고 후속): `infra/redis/provider-admission-entrypoint.sh`의 `korail-cooldown` ACL에 보호 승격 단계 key `~rail-waitlist:korail:protection-escalation:v1`과 계정 언링크 시 3 key 일괄 삭제(`+del`)를 추가했다 — 12-03 배포부터 bump/reset EVAL이 패턴 누락으로 100% `NoPermissionError`로 거부되고 무음 삼켜져 계단이 프로세스 메모리로만 동작했고, 단일 이벤트의 3중 판정(어댑터 액터 + coordinator inner/outer)이 6h→12h→24h를 1ms 안에 올라 단발 사건에 +24h admission 홀드가 열렸다. 이제 보호·레이트리밋 판정은 `provider_call_id`당 정확히 1회 공유 게이트에 게시된다(coordinator inner/outer 이중 게시는 플래그로 건너뛰고, 게이트 소유자에 중복 도달 시에도 계단을 다시 올리지 않고 더 긴 대기 시간만 병합). 계단 상승·초기화 저장 실패는 `event=provider_protection_escalation_denied`/`provider_protection_escalation_reset_denied` 경고로 오류 유형을 남긴다. 회귀: entrypoint에서 파싱한 실제 ACL 규칙을 fake 수송에 재상영하는 계약 테스트 신규(패턴 누락 시 NoPermission+로컬 사다리+경고 재현, 규칙 하에서 bump/reset/unlink DEL 왕복 확인) 포함 — 타깃 `tests/test_korail_provider_cooldown.py` `59 passed`(컨테이너 exit 0, 수정 전 RED `5 failed`), coordinator dedupe 3건 `3 passed`(컨테이너 exit 0, 수정 전 RED), 격리 컨테이너 전체 스위트 `6332 passed`(exit 0, 실패 0, 본 작업 신규 8건 포함), 호스트 관련 스위트 `753 passed`·`391 passed`(exit 0), ruff·format ratchet·mypy exit 0, `docker compose config --quiet` exit 0(더미 env, 값 미출력). ACL은 Redis 시작 때만 재생성되므로 운영 반영은 승인된 재배포 창(리드 코멘트의 베이스 경로 드리프트 해소와 동시)에서 처리한다.
- [x] 보호 계단 라운드 2 수정(t_0f1be09a, t_cedde08c 리뷰 수정요청 후속): ① 중복 게시는 현재 계단값을 fallback(0)이 아닌 인스턴스 실값에서 읽어 이미 상승한 계단(12h/24h)에서 중복 판정이 도달해도 6h 하한으로 강등되지 않는다(회귀: Redis·memory 경로별 duplicate 유지 검증 2건, base `7d07b8a`에서 RED `assert 3 == 2`·`86400 == 43200`). ② auth 진입점 `verify_credentials`/`prewarm_credentials`와 예약 진입점 `reserve_once`가 운영사 호출 한 건마다 `provider_call_id`를 바인딩해 한 예약 안의 인증 probe 재게시와 예약 시도 게시가 같은 계단을 공유한다(수정 전 RED 3건 `43200 != 21600` — 단발 operation의 6h→12h 이중 승격 실재 확인). ③ ARCHITECTURE·OPERATIONS·POLICY_AND_SAFETY의 dedupe 보장 문구를 search 한정 표현에서 전 진입점 바인딩 보장으로 바로잡고 운영 확인에 중복 판정 계단 유지 항목을 추가했다. 검증: 타깃 컨테이너 7파일 `266 passed`·boundaries `741 passed`(exit 0), 격리 컨테이너 전체 스위트 `6337 passed`(exit 0, 직전 앵커 `6332`+신규 5), ruff·format ratchet·mypy exit 0, `docker compose config --quiet` exit 0(더미 env, 값 미출력).
- [ ] 재배포 뒤 운영 확인: 새 배포 창에서 Redis 재생성(AOF·volume 보존, `down -v` 금지) 뒤 단일 보호 이벤트가 `rail-waitlist:korail:protection-escalation:v1`에 단계를 남기고 공통 대기 6시간 홀드로 끝나며 어댑터 로그에 `event=provider_protection_escalation_denied`가 없음을 확인한다. 계정 언링크에서 3 key 삭제가 성공(`KORAIL provider gate reset failed after unlink` 로그 미발생)함도 확인한다. 한 번 상승한 뒤 같은 `provider_call_id`의 중복 판정(예: 예약 한 건 안에서 인증 probe와 예약 시도가 같은 판정을 재게시)이 도달해도 계단 `step`이 유지되고(승격도 강등도 없음) 홀드만 더 긴 값으로 병합됨을 확인한다.
  - 채증 노트(12-06 v1.5.9 재apply, 카드 t_886852a8): Redis 재생성(AOF·volume 보존) 후 `ACL LIST`에 `~rail-waitlist:korail:protection-escalation:v1` 패턴과 `+del` 반영 확인, api/worker/adapter 로그에서 `provider_protection_escalation_denied` 0건 실측. 단일 보호 이벤트의 계단 기록·6시간 홀드·언링크 3 key 삭제는 다음 보호 이벤트 발생 시 확인한다(실행 스택 라벨 `releases/1.5.9` 기준).
  - 개정 노트(12-19, t_3d9c9b56): 위 운영 확인의 "단일 보호 이벤트"는 이제 로그인 제출 실패·로그인 시도 중 보호 신호·예약 경로 판정에만 해당한다. 조회/replay 단계 제한(-8003/http_replay)은 공유 계단·공통 대기를 전혀 만지지 않으므로 조회 이벤트로 이 검증을 수행하지 말 것(상세: 문서 끝 t_3d9c9b56 절과 docs/OPERATIONS.md '인증·조회·예약의 공통 대기').
  - 채증 노트(12-07 v1.5.10 재apply, 카드 t_cef11acc): 태그 `v1.5.10`(`16817c5`)·게시 워크플로 run 47682256544 success·자산 19개 검사 exit 0. 운영 전체 재적용: 사전 백업(`pre-v1.5.10-20261207-0258.dump`, 329,207,895B, `-- PostgreSQL database dump complete` 무결 확인) 후 migration `0043_protection_halt_fence`→`0044_webpush_consecutive_cleanup` exit 0, 컨테이너 13개 전부 healthy, 라벨 `releases/1.5.10`+오버레이 2종으로 갱신. Redis 재생성 후 `ACL LIST`에 `+del`·보호 계단 패턴 유지 확인(엔트리포인트 반영). 호환성: v1.5.9 manifest `database_revision=0043`과 대조 탈락 → `compatible_from` 빈 값(신규 설치 전용), 기존 1.5.9 설치의 자동 업데이트는 차단됨(수동 재적용으로 반영 완료). 사용자 사용성 직접 테스트(리드 지시): 대시보드 렌더(푸터 v1.5.10 표시), 좌석 조회 서울→부산 15개 열차·30개 좌석 등급 공식 관측, 웹푸시 시험 발송 202→outbox `SENT`(이벤트 `ab87667d`, attempts 1, 오류 없음) — 스크린샷 3종 카드 첨부. 어댑터 오버레이 기본값 `KORAIL_BROWSER_INPUT_HUMANIZED`를 `1`→`true`로 교정(릴리스 compose와 정합, 재시작 루프 해소).
- [x] 유휴 계정 keepalive probe 수요 분리와 `not_checked` 강등 고착 회복(t_47c29c90, 2026-12-03 사고 후속): 저장 자격증명이 있고 보호 정지가 아닌 KORAIL 계정은 watch 수요 0이어도 `KORAIL_SESSION_KEEPALIVE_SECONDS` 간격으로 `loginCheck`를 재실행한다(같은 세대의 재사용 가능 `READY` 세션 한정, 새 로그인 제출 아님, SRT 불변). 근거 만료로 `not_checked`에 강등돼도 확인 간격 도래 시 수요·기존 근거 없이 재확인해 성공 시 `authenticated`로 복원하며 실패 백오프는 유지된다(무승인 즉시승격 금지와 t_31836f42 증거 예외는 그대로). 강등·재시도·복원 3종 로그(`evidence expired` / `keepalive due ... demand=...` / `session recovered`)는 운영사와 경과 시간만 싣고 비밀값을 싣지 않는다. 간격당 1회 확인은 수요 존재 시 기존 동작의 재개라 "과잉 반복" 여지를 줄이지 않는다. mock 회귀: 수정 전 RED(`5 failed, 85 passed`) → 수정 후 타깃 `90 passed`(컨테이너 exit 0), 격리 컨테이너 전체 스위트 `6319 passed`(exit 0, 직전 앵커 `6317`+신규 2)로 고정한 계약으로 승인했다.
- [ ] 재배포 후 운영 실측: 유휴 계정(demand 0)에서 api 로그 `Provider runtime session keepalive due ... demand=False`와 adapter `loginCheck`이 설정 간격대로 도는지, 강등 시 `session recovered ... stored_status=not_checked`로 `authenticated` 복원까지 확인한다(리드 재검증 기준 ④, 비밀값 노출 없음 재확인 포함).
  - 채증 위치 각주(t_90f4decc): 위 "api 로그"의 세션 가드 3종(`keepalive due`/`evidence expired`/`recovered`)은 컨테이너 안 파일 로그 `/logs/api/current.log*`에만 있고 `docker logs` stdout에는 없다(2026-12-04 실측: 파일 로그 1709/212/7건, stdout grep 0건). 채증은 `docker exec <api 컨테이너> sh -c 'grep -h "<패턴>" /logs/*/current.log*'`로 회전 백업(`.1`~`.4`, 파일당 5MB)까지 포함해 하고, stdout 0건을 갭 재발로 판정하지 않는다(상세: docs/OPERATIONS.md '로그와 상태 확인').
- [x] DynaPath 응답 결과코드 값 보존(t_808380fb): 팝업의 `CODE : -8002`가 채증된 어댑터 로그 어디에도
  응답 필드 값으로 남아 있지 않아 서버 산출 여부를 검증할 수 없었다. 로그인 보호 판정에서 이미 받은 응답
  본문의 최상위 `dynaPathResultCode` 값을 닫힌 토큰으로 보존해 진단 필드 `response_dyna_path_result_code`와
  디코딩 본문 길이 `response_body_length`를 `requests=[…]` JSON에 남기고, 전용 1줄
  `KORAIL login dynapath response evidence stage=... http_status=... response_body_length=...
  dyna_path_result_code=...`(필드 부재는 `absent`, 본문 미읽기는 `unavailable`)을 기록한다. 보존 로직 예외는
  로그인 흐름과 보호 판정을 바꾸지 않는다. 관련 회귀 테스트 신규·기존 계약 갱신 통과
- [ ] 재배포 뒤 운영 확인: 같은 보호 이벤트의 팝업과 응답을 대조해 `-8002`가 응답에 담겼는지 확인한다. `absent`는 관측한 응답에 해당 필드가 없다는 뜻이며, `unavailable`은 미관측이다.
- [ ] 리뷰 대상 HEAD 실측(해시 인용), 컨테이너 인자 계약(API 루트 상대), 커밋 메시지 내 근거 기록(Git 이력 재작성 아님) 확인
- [x] 격리 컨테이너 매일 자동 예매 확인(C안: 미결제 예약 1건 생성·만료 판정) 구현: `compose.daily-check.yml`과
  `scripts/daily-booking-check.sh`로 운영과 격리된 `railwait-daily-check` 프로젝트를 기동·철거하고,
  `scripts/daily_booking_check.py`가 로그인·공지 팝업·검색·좌석·미결제 예약·공식 목록·만료를 닫힌 단계 코드로
  검증한다. `config --quiet` 통과, 격리 어댑터 `readyz` 200과 browser probe 통과를 확인했고 확인 전후로 운영
  `railwait-` 컨테이너가 전부 무변경인지 확인했다. 첫 실실행(11월 28일)은 로그인 단계에서 코레일 로그인 보호응답
  (`marker_code_8002`/`macro_err1`)으로 실패했고, 보호 해제를 확인한 뒤 12월 10일 재실행 1회가 전 단계
  (`LOGIN_OK`→`SEARCH_OK`→`SEAT_PICKED`→`RESERVE_HELD`→`LIST_CONFIRMED`→`EXPIRED`)를 통과했다. 미결제
  예약 1건 생성(좌석 마스킹)→공식 미결제 목록 확인(결제기한 포함)→결제기한 경과 후 공식 목록 소멸까지
  확인했고, 확인 전후로 운영 컨테이너 무변경과 운영 어댑터 세션 정상(보호 응답 0, 프로브 지속)을
  다시 확인했다.
  만료(`EXPIRY`) 확인은 보호 응답·호출 제한·읽기 실패·미분류 결과에서 자동 재시도 없이
  닫힌 코드로 실패로 끝나고(가짜 어댑터 계약 테스트로 고정), 실행 로그의 `RUN_START`에
  기동 이미지 참조가 남는다.

- [x] 감시 중 `운행·예매 상태 관측 오류 · 재시도 예정`이 계속 남던 원인 수정: 11월 7일(토) 대전→서울 하루 KTX 계열
  107편이 결과 모델의 100편 상한에 걸려 replay 조회가 매번 `unexpected_backend_error`로 끝남(성공 조회 5,637건의
  최대 편수 97). 상한을 300편으로 올리고, 분류되지 않은 예외는 클래스 이름만 `error_type`으로 남김. 관련 회귀 테스트 통과
- [x] 1.2.20 재배포 뒤 운영 확인(11월 3일 00:21 KST): 11월 7일 대전→서울 조회가 `outcome=success train_count=105`로
  끝났고, 감시 두 건이 00:22부터 공식 `SOLD_OUT` 관측(오류 없음)을 받음. 수정 전 24시간 동안 두 감시의 관측 오류는
  각각 7,027건과 7,492건이었음
- [x] 예약 결과 확인 복구: 예약이 있는 공식 미결제 목록 응답을 `SUCC`·객체 배열·빈 코드 또는 정보성 성공
  코드(`I`와 영문 2자·숫자 6자리)일 때 `nonempty`로 인정하고, 본문 계약 위반은
  `reservation_list_response_rejected`에 닫힌 사유·투영만 기록. 빈 목록의 부재 조건은 유지. 관련 회귀 테스트 통과
- [x] 재배포 뒤 실제 예약 목록 판독 확인(11월 2일 13:13 KST): 항목 있는 성공 응답은 `msg_code=IRR000001`,
  안내 문구 있음, 예약 1건이었고 `reservation_list_response_accepted`로 수용돼 새 예약이
  `CONFIRMED_PAYMENT_REQUIRED`(호차·좌석·결제기한 포함)로 확인됨
- [x] 간격 기반 차단 대응: 코레일 탐지가 로그인 제출 간격으로 차단한다는 adapter 로그 실측(약 23분 주기
  재로그인 10회 중 5회 `macro_err1`, 2시간 이상 간격 4회 모두 통과)에 맞춰 계정 보호 backoff를
  900→1800→3600→7200초로 올리고 `KORAIL_BROWSER_SESSION_REUSE_TTL_SECONDS` 상한을 7200초로 확장(기본 1800초
  유지, 7200초면 keepalive 로그인 약 110분 간격). 로그인 보호 판정에서 화면 마커가 먼저 걸려도 응답의
  `errCode`만 `login_err_codes`로 기록하고 `loginCheck` probe에도 같은 값을 남김. 관련 회귀 테스트 통과
- [x] 재배포·`.env` TTL 7200초 적용 뒤 운영 로그 확인(11월 1일 20시~2일 12시 KST): keepalive 로그인 간격은
  1시간 56~58분이고 그 사이 추가 로그인은 없었음. 차단 5건 모두 `login_err_codes=('macro_err1',)`로 기록.
  약 2시간 간격 로그인 6회 중 2회가 여전히 차단됐고, 차단 뒤 900초 재시도는 2회 모두 재차단·1800초 재시도는 2회 모두 통과
- [x] 차단 뒤 첫 재시도 간격 상향: 보호 뒤 900초 재시도가 3회 중 2회 재차단, 1800초는 2회 모두 통과한 실측에
  맞춰 계정 보호 backoff를 1800→3600→7200초로 변경(최대 7200초 유지). 관련 회귀 테스트 통과
- [x] adapter 재시작 직후 재로그인 축소: 원인은 `dedicated_auto` cold start가 즉시 DOM 헤더만 보고 음성이면
  공식 `loginCheck` 없이 자격증명을 제출한 것(11월 1~2일 adapter 시작 6회 모두 바로 제출). 영속 profile에서는
  제출 전에 `loginCheck`로 복원 세션을 재사용하고, 시작 예열·keepalive 로그인은 Redis에 남긴 직전 공식 제출
  시각 뒤 `KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS`(기본 1800초) 안이면 fail-closed로 미룸. 예약·직접 계정
  확인 로그인은 미루지 않고 기록만 함. Redis ACL에 제출 시각 key 추가. 관련 회귀 테스트와 임시 Redis 7.4
  컨테이너의 ACL·Lua 실행 확인 통과
- [x] 1.2.18 재배포(11월 2일 14:50 KST, Redis 포함 재생성) 직후 확인: 재시작 뒤 자격증명 제출 전에 `loginCheck`를
  먼저 호출했고 `outcome=logged_out`(`restored_session present=false`)이었음. 직전 로그인 13:09:51 뒤 약 1시간 반
  미사용 세션이 서버에서 만료된 표본. 제출 기록이 아직 없어 한 번 제출했고 14:50:16 차단 없이 인증됐으며, Redis
  제출 시각 key 생성(ACL 정상)을 확인
- [x] 간격 미달 미룸과 보호 뒤 재시도 확인(11월 2일): 17:51:25 재시작 직후 `login submission deferred
  retry_after_seconds=145` 뒤 17:54:18에 한 번만 제출했고, 16:50:44 차단 뒤 첫 재시도는 1800초 이상 지난 17:23:46
  (인증 성공)이었음
- [x] 1.2.19 재배포(11월 2일 17:50 KST): PR #2(HTTPX2, Pydoll 빈 loopback 포트 선택)를 합친 통합 소스(전체 pytest
  5495 passed)로 experimental-rail 전체를 build하고 `scripts/ops.ps1 experimental`의 단계적 종료 뒤 재생성.
  migration·log-init 종료 0, 장기 서비스 12개 healthy, 웹 번들 1.2.19 확인. 재시작 직후 복원 세션은 17:23:51 로그인
  뒤 27분 유휴로 `logged_out`이었고, 30분 하한 뒤 제출한 17:54:21 로그인이 `macro_err1`로 차단돼 감시 3건이 다시
  계정 확인 대기로 바뀜(keepalive가 없던 1.2.18 세션이라 재시작 로그인은 피할 수 없었음)
- [x] 재시작 직후 세션 이어받기 확인(11월 3일 00:21 KST 1.2.20 재배포): keepalive가 유지하던 세션이 adapter 재시작
  뒤 `login session probe completed outcome=authenticated`로 바로 확인됐고 로그인 제출은 없었음
- [x] 11월 2일 12:23 예약의 새 로그인 원인 조사(Qwen 협업): keepalive 세션은 로컬 기준 재사용 가능했고, 예약 actor의
  공식 세션 확인이 재사용을 거부해 세션을 폐기한 뒤 새 Chrome에서 로그인함. 거부가 서버 측 유휴 만료인지 판독 불가인지는
  정상 확인 결과가 로그에 남지 않아 미확정이라, 모든 확인 결과를 `login session probe completed outcome=...`로 기록하도록 보완
- [x] 예약 16초 뒤 두 번째 로그인 원인 조사: 공식 확인 판독 실패(1.2.17에서 고친 목록 판독 거부) 때 확인 경로가 방금
  인증한 세션을 폐기했고 세션 관리자가 다시 로그인함
- [x] 공식 확인 실패 중 운영사 근거가 없는 로컬 판독 거부에서는 인증 세션을 보존하도록 폐기 범위 축소:
  `BrowserLocalReadRejected`(`body_contract_rejected`·`body_unavailable`·`dom_response_conflict`)만
  세션을 유지하고 `confirmation_session_preserved` 한 줄을 남김. 인증 만료·HTTP·네트워크·timeout·navigation·
  중복·탭 변경·보호·호출 제한, 비JSON·실패 결과·크기 상한 초과 본문과 앞 단계 실패가 겹친 경우는 기존처럼 폐기.
  관련 회귀 테스트 통과
- [ ] 재배포 뒤 운영 확인: 로컬 판독 거부가 자연 발생하면 `confirmation_session_preserved` 뒤 새 로그인 제출 없이
  다음 공식 확인이 같은 세션으로 진행되는지 adapter 로그로 확인
- [x] `login session probe completed outcome=logged_out`으로 서버 측 유휴 만료가 확인되면 예약 직전 재로그인을 줄이는 방안 검토:
  API 세션 관리자가 KORAIL `READY` session의 마지막 공식 확인 뒤 `KORAIL_SESSION_KEEPALIVE_SECONDS`(기본 300초,
  0 또는 300~3600)가 지나면 자격증명 제출 없이 `loginCheck`로 확인해 세션을 유지. 자동 예약 감시가 활성일 때만
  확인하고(감시 조회 실패 때는 그 tick만 건너뛰고 앞선 실패의 재시도 대기 유지), 로그아웃이면 기존처럼 제출 간격
  하한을 지키는 BACKGROUND 로그인으로 교체. 판독 불가 시 세션 보존은
  예약 경로와 갱신 경로의 구분 계약이 없어 이번에는 구현하지 않음. 관련 회귀 테스트 통과
- [x] 11월 2일 16:50 재로그인 차단 조사: 14:50 로그인 뒤 약 2시간 유휴로 `loginCheck`가 `logged_out`이었고, 이어진
  BACKGROUND 로그인이 `macro_err1`로 차단돼 감시 3건이 계정 확인 대기로 바뀜. 하루 동안 차단 7회 중 3회가 약 2시간
  주기 자동 갱신, 2회가 차단 15~17분 뒤 재시도에서 남. 레츠코레일 안내의 10분 무입력 로그아웃과 현재 예매 번들에
  클라이언트 자동 로그아웃 타이머가 없다는 점을 근거로 keepalive 기본값을 900초에서 300초로 낮춤
- [x] keepalive 운영 확인(11월 2일 1.2.19): 18:27:35 로그인 뒤 api `session keepalive due ...
  last_verified_age_seconds=301` 다음 adapter `probe completed outcome=authenticated`가 18:33~19:12에 약 5분 30초
  간격으로 8회 연속 이어졌고 그동안 로그인 제출은 없었음. `loginCheck`만으로 44분 넘게 세션이 유지돼, 같은 날
  1시간 48분 유휴 세션의 `logged_out`과 대비됨
- [x] 예약 직전 새 로그인 감소 확인(11월 2일 23:52): KTX-산천 260 자동 예약이 keepalive로 유지된 세션의
  `probe completed outcome=authenticated` 뒤 새 로그인 없이 3초 만에 `payment_required`로 끝났고, 공식 확인도
  `confirmed_payment_required`였음. 18:27:35 로그인 뒤 다음 날 00:09까지 keepalive가 5분 30초 간격으로 계속 성공했고
  로그인 제출은 0회(이전에는 약 2시간마다 제출)
- [ ] 계속 볼 항목: 300초에서도 `outcome=logged_out`이 반복되면 `loginCheck`가 세션을 연장하지 않는 것이므로 0으로
  끄고 원인 확인
- [x] 조회 제한 대기 단축: KORAIL 공통 대기의 보호·호출 제한 900초 하한을 없애고
  `SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS`(기본 60초)·`SEAT_STATUS_RATE_LIMIT_COOLDOWN_SECONDS`(기본 300초)를
  sidecar·API·예약 실행 경로에 같은 값으로 연결. 계정 보호 정지는 무기한 중단 대신 60→120→240→300초
  간격의 자동 재로그인으로 바꾸고, 재시작 직후 첫 대기·재시도 성공 시 정지 해제와 watch 재개를 회귀로 확인
- [x] 같은 변경의 로컬 `experimental-rail` 전체 재빌드·강제 재생성에서 migration 0 종료와 12개 healthy를
  확인. 저장돼 있던 KORAIL 보호 정지가 API 시작 뒤 첫 60초를 기다린 다음 자동 재로그인 `authenticated`로
  풀리는 것을 DB와 sidecar 로그로 확인(활성 감시 0건이라 watch 재개는 회귀 테스트 근거만 있음)
- [x] 인증 예열에서 확인된 실제 보호 판정을 과거 로그인 이력과 분리해 영속화하고 인증 관리자·관측
  worker가 공유하도록 보강. 정지는 계정 revision(자격 증명 generation과 인증 시각 micros)에 결린
  compare-and-swap 컬럼 쌍으로 저장하고, 재시작 후 최초 예열은 정지된 revision에 로그인을 다시 쓰지
  않으며 공식 양성 세션이 해제와 watch 재개를 같은 트랜잭션으로 수행. 세대 재사용·행 revision 회전
  만료·저장 실패 fail-closed·계정 삭제 후 재등록(새 행) 경계를 회귀 테스트로 확인. 실제 재시작
  경로는 현재 `blocked` 상태 보존 재배포 검증으로 확정
- [x] SRT 조회 0편을 실제 운행 없음으로 단정하지 않는 문구로 화면을 보완(시간표·서버 좌석 패널)하고,
  공식 앱·홈페이지 확인을 함께 안내. 미지원 코드 `0A`의 제공원 이관·종료는 공식 근거에 따른
  별도 정책으로 남김
- [x] 2026년 11월 1일 로컬 보호 판정·상주 세션 차단과 저장된 과거 인증 성공의 차이, 활성 감시 0건을
  확인. 공통 대기 만료 후 실행한 공개 조회 1회는 안전 원칙과 충돌했으며 인증·지속 감시 복구로 보지 않음
- [x] 운영 서버의 기존 공통 대기 자연 만료 뒤 공식 읽기 조회 1회 검증. 31.45초 뒤
  `source_unavailable/wait_result`·HTTP 503이고 같은 시간대 자동 로그인도 보호 응답으로 끝남을 확인
- [ ] 운영 서버에서 예매 가능·매진을 포함한 공식 좌석 상태 복구. 시간표 fallback이나 healthy 상태만으로
  완료 처리하지 않으며, 현재 공통 보호 대기를 그대로 유지
- [x] 운영 컨테이너 Chrome의 실제 검색 전·후 화면을 캡처해 비전으로 확인. 공식 팝업의 VPN·데이터센터
  제한 `CODE: -8202`를 직접 확인하고, 뒤의 빈 열차 목록과 HTTP 200 `macro_err1`을 정상 결과로 오인하지 않음
- [x] 서버의 proxy 환경변수·Tailscale exit node 부재, 핵심 스크립트의 로드 완료와 실행 오류를 대조.
  서버 회선 제한과 부합하는 근거를 남기고 Chrome 버전 차이·입력 방식은 미입증 원인으로 구분
- [ ] 현재 서버 회선의 공식 접근 허용 또는 별도로 허용된 연동 경로 확인. IP·프록시 교체로 제한을
  회피하지 않으며, 허용 확인 후 실제 좌석 응답으로 자동 수집을 검증
- [x] 집컴 로컬의 현재 실행 12개 healthy·계정 세대 3 ready와 실제 공식 좌석 수집 양성 확인.
  조회 성공 41편과 DB의 `korail-official-page-browser` 출처 예매 가능·매진임박·매진을 읽기 대조
- [x] 로컬도 v1.2.14 전체 프로필 재빌드·재생성. DB 백업·이전 이미지·기존 설정·volume·전용 profile 보존,
  장기 서비스 12개 healthy·초기화 종료 0·스키마 0041과 양쪽 API·KORAIL adapter 각각 301개 소스 일치 확인
- [x] 최신 로컬의 실제 새 대기 조회에서 47편·좌석 등급 94개의 공식 예매 가능·매진임박·매진·입석+좌석 확인.
  같은 소스인 Oracle의 기존 공식 네트워크 제한과 구분하며 동시 신규 조회 실험이나 원격 복구로 표현하지 않음
- [x] 비교 중 중지한 작업자 다섯 개 재개와 오늘 대기 6건의 실제 관측 시각 전진 확인. 과거 날짜의 비종단
  대기·5분 초과 진행 중 예약·활성 대기의 만료된 관측 잠금·실제 알림 발송 대기 0건, 이력·fence 보존
- [x] 322편의 기존 결과 불명을 공식 내역 연속 부재로 해소. 원본 UNKNOWN은 감사 이력으로 보존하고 재예약하지 않음
- [x] 346·348편의 실제 공식 예약 목록 화면과 자연 응답을 대조해 완료 이벤트 시각의 414.301ms 역전을
  정상 응답 거부 원인으로 확인. 잘못된 시각 비교를 수정하고 현 요청·계정·완료·본문·DOM·부재 확정 검증 유지
- [x] 완료 이벤트 시각 수정의 로컬 전체 프로필 재배포·설치 소스 일치·감시 재개 확인. 346편은 정상
  재확인의 연속 NOT_FOUND로 CONFIRMED_ABSENT 해소, 원본 UNKNOWN 감사 이력·재제출 차단 보존
- [ ] 재개된 사용자 자동 예매에서 새로 발생한 오늘 348편 일반실의 결과 불명을 공식 근거로 확정.
  당시 새 배정 좌석 상관 정보 부재와 안내창 뒤 결과 미확정을 확인. 현재 공식 근거 부족이며,
  사용자 결제·전달 여부와 안전한 추가 근거 확인 전 부재 확정·재예약 금지, 중복 재제출 차단 유지
- [x] 사용자 정상 Chrome의 비인증 공식 결과 60행을 읽기 확인하고 실제 DOM 3행을 기존 파서에 대입해
  `sold_out/limited/available` 변환을 검증. 로그인·별도 API 권한을 익명 조회의 필수 조건으로 단정하지 않음
- [x] 사용자 정상 화면과 동일 구간·날짜·시각·인원 조건을 운영 sidecar의 실제 조회 경로로 단회 대조.
  `wait_result/marker_macro_err1`·HTTP 423으로 실패한 사실을 실제 자동 수집 복구와 구분
- [x] 결과 URL 직접 이동과 정상 검색 폼의 단회 읽기를 구분해 원인 확인. 정상 검색 폼에서도 HTTP 200 JSON
  `errCode=macro_err1`, 결과 행 0건이 확인돼 URL shortcut만의 결함이나 실제 운행 없음으로 단정하지 않음
- [x] 조회 HTTP 200 JSON의 exact 보호 오류를 판독하고 일반 설정 문자열·미완료 응답·다음 검색의 오래된
  근거를 배제하는 회귀 추가. 실제 좌석 수집 복구와 보호 판독 수정은 별도로 관리
- [x] 후속 수정의 전체 API·웹 회귀와 v1.2.14 Oracle 전체 프로필 재배포, 설치 소스 일치·health·데이터 보존 확인
- [x] 과거 `authenticated` 계정의 실제 keepalive 보호 응답이 900초마다 로그인·검색 공통 대기를 다시
  열던 반복 경로 수정과 회귀 검증. 같은 auth revision의 자동 재제출은 멈추고 새 revision·공식 양성
  세션의 복구 및 일반 실패 재시도는 유지


최근 채팅의 결론과 근거, 개발 순서는 [이슈 분석·개발 계획](docs/DEVELOPMENT_PLAN.md)에 통합합니다.
과거 배포·CI 성공과 현재 철도사 기능 복구를 구분하고, 아래 항목은 해당 근거가 있을 때만 완료합니다.

- [x] 로컬 최신 작업 트리와 전용 profile·무인 로그인 개선을 Oracle에 반영하고 양쪽 전체 프로필 재빌드·재생성, 서비스 12개 healthy, migration·log-init 종료 0과 API·KORAIL adapter의 설치 파일 300개씩 일치를 확인. 로컬은 검증 후 volume을 보존하며 전체 중지. [최근 운영 서버 배포 확인](docs/OPERATIONS.md#최근-운영-서버-배포-확인) 참조
- [x] 중지된 프록시 때문에 발생한 Tailnet HTTPS 502를 재배포로 해소하고 웹·health·인증 상태 API·배포 JS의 HTTP 200과 Chrome 관리자 로그인 화면 확인
- [x] 11월 3일 Oracle을 로컬과 같은 1.3.0 작업 트리로 `experimental-rail` 프로필 전체 재빌드·재생성: 정규화 트리 해시 일치, 서비스 12개 healthy, migration·log-init 종료 0, 스키마 `0042_protection_halt`, API·KORAIL adapter 설치 Python 파일 303개 일치, Tailnet HTTPS 200. `.env` 세션 재사용 창은 로컬 운영값 7200초로 정렬. [최근 운영 서버 배포 확인](docs/OPERATIONS.md#최근-운영-서버-배포-확인) 참조
- [ ] Oracle KORAIL 계정 세대 4의 공식 인증 복구. 11월 3일 1.3.0 재생성 직후 자동 로그인도 `macro_err1`로 차단돼 1800→3600→7200초 간격으로 재시도 중이며, 과거 저장된 로그인 성공 이력과 서비스 health로 완료 처리하지 않음
- [x] 최근 로그인·열차 조회 채팅과 장애 기록을 대조해 해결한 결함과 원인 미확정 항목 분리
- [x] 저장된 로그인 확인 이력과 상주 세션의 표시 구분, KORAIL·SRT 회귀와 웹 품질 검사
- [x] 데이터·외부 통신을 격리한 검증 프로젝트에서 전체 프로필 빌드·재생성·health 확인, 기존 로컬 중지 상태 보존
- [x] 10월 5일의 비밀값 없는 관측 자료와 현재 observer·driver를 대조해 공식 POST 500·전송 완료·HTML은
  확인하고, 실제 로그인/회원 통합/기타 보조 요청 역할과 오류 생성 계층은 미확정으로 분리
- [x] 상주 세션 controller에 명시적 조회 상태·최신 request revision·account/runtime 세대 일치 계약을
  적용하고 실패·역순 완료·교체·삭제·reset·unmount·polling 중단·후속 정상 복구 회귀 통과
- [x] 공개 번들의 로그인 bootstrap·submit 호출 위치와 비동기 initiator stack을 비밀값 없는 닫힌 진단으로
  연결하고, 실제 로그인 제출 역할을 단 한 번의 운영 표본에서 확인
- [x] 공식 로그인 제출의 HTTP 200 JSON `macro_err1`을 보호 응답으로 분류하고
  `provider_access_restricted` 공유 900초 대기와 외부 호출 경로 즉시 중단 확인 (공식 인증 결과 반영)
- [x] 같은 서버·adapter 이미지·Xvfb·headed Chrome 151에서 컨트롤러만 Playwright로 바꾼 비교 2회를
  5분 이상 간격으로 수행. 입력 일치와 UI 클릭은 확인했지만 인증은 0회였고, 두 번째 표본의 공식 POST
  1건은 2xx·`other`로만 닫혀 DynaPath 로그인 역할을 배제하지 못함. 조회·예약 0회와 소유 자원 정리 뒤
  보호 대기 900초를 다시 열고 Firefox·WebKit·표식 은폐·사용자 profile 재사용은 실행하지 않음
- [x] 1.2.22에서 브라우저 이미지에 `fonts-noto-cjk`와 `LANGUAGE=ko_KR:ko`를 추가하고 이미지 계약
  테스트를 넣었다. 실측: 컨테이너는 한글 폰트(WenQuanYi)만, `navigator.languages`가 en-US였고 호스트
  Chrome은 ko-KR·맑은 고딕이었다. 로그인 driver의 type_text·click에 Pydoll humanize를 적용해 클릭 전
  mousemove 0회·고정 54ms 키 간격(실측)을 궤적 이동·지터가 있는 입력으로 교체했다. 관련 pytest 542건·
  ruff·mypy 통과, 배포 후 실제 로그인 표본 확인은 미완료
- [x] KORAIL 보호 거절에서 입력칸을 가린 PNG 저장·경로 기록, Chromium 실제 인자 마스킹, 실패 계층 분류를
  모의 테스트로 확인. letsKorail SPA multipart 본문은 필드 집합만 분류하며 제출·보호 판정은 그대로 유지
- [x] 채증 분류기에 DynaPath 경로군(`dyna_wrapper`)과 미지 본문 형식(`unknown_shape`)을 추가해 정상 로그인
  POST의 `invalid` 오탐을 분리하고, 번들 pin 불일치를 불리언 경보로, `m-token` 계열 header 이름 존재 여부만
  값 없이 채증하도록 했다. pin 좌표 무력화 시 역할은 완결된 initiator의 `handleLogin`과 정확 로그인 필드
  집합이 함께 있을 때만 복원하며, 관련 pytest 292건·ruff·ratchet 통과
- [ ] 분류기 pin 번들(`fcfd32491c1f6e0b2541`)과 라이브 번들(`4faff098392f70fa629a`)의 callsite 좌표 재도출,
  실제 보호 거절 채증에서의 `unknown_shape`·header 실재 여부 확인은 운영 표본 대기
- [ ] 운영 컨테이너에서 공개 화면의 수동 진단과 실제 보호 거절 시 로그 바인드의 마스킹된 PNG 생성 확인.
  이 확인을 위해 철도 계정 로그인을 새로 시도하지 않음
- [x] Windows 호스트 Chrome 154의 새 임시 profile에서 앞선 actionability 시간 초과를 CDP
  `Debugger.enable` 계측 충돌로 분리. 계측 제거 뒤 문자별 키 입력·exact 값·버튼 actionability·일반 클릭과
  공식 제출까지 통과했지만 HTTP 200 JSON `macro_err1` 보호 응답으로 끝남. 조회·예약 0회, 공유 대기
  900초, 소유 Chrome 프로세스 0개 확인
- [x] 사용자 소유 일반 Chrome의 비밀번호 관리자 자동입력 성공 보고와 현재 `로그아웃` control을
  읽기 전용으로 대조. 자격증명·쿠키·profile은 읽거나 복사하지 않았고, Docker 격리·아이디/비밀번호 입력
  방식을 원인에서 제외. production Pydoll의 기존 문자별 key event·제출 전 exact 값 검증 유지
- [x] 공개 승차권 API가 승차 후 진위 확인용이고 실시간 로그인·좌석·예약 API가 아님을 확인하고,
  철도회원 안내의 반복 자동명령 이용 제한 근거에 따라 Selenium·BiDi·Puppeteer·Firefox 순차 전환과
  사용자 profile 복사·automation 표식 은폐를 복구안에서 제외
- [x] 일반 Chrome profile을 복사하지 않는 앱 전용 `dedicated_manual` profile과 live adapter 인계를 구현.
  one-shot bootstrap은 network 없이 marker·권한만 만들고, runtime owner lock이 동시 실행을 막음. 첫
  `auth_required`에서 같은 credential generation의 Chrome과 보유 탭을 유지하고, 다음 확인은 사용자 로그인이
  새 탭에서 끝나 보유 탭 DOM이 낡았어도 같은 browser context의 공식 세션을 검사. 다른 자격증명 지문은 대기
  session을 폐기하고 readiness·공개 검색은 임시 profile로 분리
- [x] 최초 수동 인증 뒤 세션 갱신은 자동으로 수행. 같은 자격증명 지문이면 30분 TTL 만료와 계정 세대 갱신
  뒤에도 기존 live Chrome을 fresh 공식 확인으로 다시 결합하고, 다른 지문이면 기존 세션을 폐기하는 회귀를
  추가. adapter 단독 진단에는 API session manager가 없으므로 장기 자동 유지 완료로 오인하지 않음
- [x] 무인 서버용 `dedicated_auto`에서 앱 전용 영속 profile과 저장 계정의 기존 자동 로그인 driver를 검증.
  noVNC를 끈 adapter·API 재생성 뒤 계정 세대 3이 `authenticated`·`ready`·재사용 가능으로 전환됐고,
  adapter 단독 재시작 뒤에도 약 12초 안에 공식 세션을 자동 확인. 일반 Chrome profile·쿠키·비밀번호
  저장소·표식 은폐는 사용하지 않았고, 전체 프로필 재생성 뒤 장기 서비스 12개 healthy·migration/log-init
  종료 0·VNC 공개 포트 없음·활성 작업 및 진행 중 예약 0건을 확인. 좌석 조회·예약은 실행하지 않음
- [x] Chrome 154의 외부 통신 없는 가짜 session cookie를 전용 임시 profile에 넣어 정상 종료·재시작 비교.
  기본 실행은 1→0, `--restore-last-session` 적용은 1→1이었으나 이를 실제 KORAIL 인증 근거로 사용하지 않음
- [x] 같은 loopback fixture profile을 Playwright Chrome→production Pydoll Chrome 순서로 교차 실행해 가짜
  session cookie 존재 확인. 실제 constructor에서 발견한 Pydoll 기본 인자 중복을 제거하고 회귀로 고정
- [x] 앱 전용 Docker Chrome에서 사용자 직접 로그인과 `로그아웃` 표시를 확인한 뒤 정상 종료·재실행.
  이 초기 표본은 Pydoll `auth_required`, 같은 profile의 일반 Chrome도 `로그인` 표시였으므로 profile 복원을
  성공 조건으로 삼지 않기로 함. cookie 이름·값·자격증명은 읽거나 복사하지 않음
- [x] 운영 서버에 최신 화면·로그인 진단을 설치하고 실행 소스 일치, 계정 세대 4, 진행 중 예약 0건 확인
- [x] 확인된 보호 판정의 900초 배포 안전 대기 아래 서버 전체 프로필을 강제 재생성해 12개 healthy,
  migration·log-init 종료 0, 소스·웹 smoke 일치와 새 adapter 로그인 요청 0건을 확인한 뒤 외부 호출 경로 중지
- [x] 현재 KORAIL `UNKNOWN` 99건을 읽기 전용 집계해 완료 4건·만료 95건임을 확인하고, 전체 후보 감사에서
  미래 KORAIL 후보·fresh 좌석 관측·미래 후보 예약 시도가 모두 0건임을 확인. 상태 변경·재제출 없이 보존
- [ ] 실제 사용 기기에서 철도 계정의 `서버 로그인` 상태 표시와 장시간 사용 후 정기 조회 복구 확인
- [x] 수정 전 로컬 adapter가 첫 `auth_required` 뒤 유지한 live Chrome에서 사용자가 직접 로그인하고, 같은
  PID·계정 세대의 보유 탭 공식 `loginCheck`가 성공하는데도 낡은 DOM 때문에 실패하던 현상을 재현. 수동으로
  보유 탭을 갱신했을 때 `authenticated`·`ready`·재사용 가능으로 전환됨을 확인
- [x] 위 실제 탭 분기 회귀를 코드에 고정. 수동 모드는 인증 header가 없을 때 읽기 전용 공식 세션 확인을
  한 번 수행하고, 양성이면 검색 화면 확인으로 승격하며 비인증·확인 불가는 `auth_required`로 유지. 보호·
  호출 제한은 그대로 전파하고 저장 자격증명 자동 제출은 계속 금지
- [x] 새 이미지에서 같은 계정 세대의 2차 확인이 수동 탭 새로고침 없이 HTTP 200 `authenticated`, session
  `ready`, generation 일치, 재사용 가능으로 전환되고 두 page target이 `/ticket/search/general`인지 확인.
  대기 시간이 30분 재사용 창을 넘어 확인 전에 PID가 교체된 사실도 발견해, 같은 세대의 `auth_required`
  수동 인계는 TTL·횟수 제한보다 현재 live Chrome을 먼저 검사하는 회귀 추가. 자격증명·쿠키 원문, 좌석 조회,
  예약 요청은 사용하지 않음. 보완 이미지를 다시 빌드·재생성한 뒤 adapter healthy, 같은 세대
  `authenticated`·`ready`·재사용 가능, 조회 탭 2개, 자격증명 제출 로그 0건을 재확인
- [ ] 보호 대기 만료만으로 재시도하지 않고, 운영사 응답 상태 변화나 승인된 지원 조건이 확인된 뒤
  현재 계정의 공식 인증 성공 확인
- [ ] 공식 인증 복구 뒤 필요한 과거 기록만 공식 예약·발권 내역과 대조. 인증 실패나 빈 목록으로 부재 확정 금지
- [ ] 아직 출발하지 않은 새 검증 대상을 승인하고 fresh 공식 좌석 관측부터 결제 전 단회 예약까지 확인
- [x] 로그인 행동 휴먼화(t_1b26de04 macro_err1 감사 근거): 로그인 진입이 URL 직행 대신 메인 화면을 먼저
  읽고 8~20초 랜덤으로 체류한 뒤 로그인 레이어로 이동하고, 자격증명 입력을 마친 뒤 제출 클릭 전에
  10~40초 균등 랜덤으로 대기합니다. 대기는 실제 대기이고 타임아웃 계약은 그대로이며, 상한·하한은
  모듈 상수로 문서화했습니다. 신규 회귀 테스트(내비게이션 순서 main→login, 체류 구간 랜덤 주입,
  제출 대기 선후 순서)를 추가했고 전체 pytest 컨테이너 러너 6052건 통과로 검증했습니다
- [ ] 재배포 뒤 운영 로그에서 로그인 제출 첫 시도 지연이 수 초~수십 초임을 확인하고 보호 응답
  (-8002·macro_err1) 증가가 없는지 관찰
- [x] 로그인 입력 pointermove 밀도 상향(t_4b23d091, t_0252daec 계측 근거): 벤더 게이트의 요소별 입력
  카운터는 pointermove 밀도로 성장하므로(무입력 1항→휴먼 스트림 214항), raw CDP 입력 층의 전이를
  22~32포인트 곡선 경로로 조밀화하고 필드 입력 전 앰비언트 드리프트(클릭 없는 정차)를 추가했습니다.
  전체 흐름 `mouseMoved` 4~5회→73~83회, 41P 아티팩트 211→214항으로 pydoll 휴먼 베이스라인과 일치.
  pressure·포인터 페어링은 양측 동일 값이라 의도적으로 미채택. mock CDP 계약 49건, 관련 컨테이너 스위트
  491건 통과와 컨테이너 A/B 하네스(`logs/t_4b23d091-density/`)로 검증했고, 사용자 승인 뒤 이 모듈을
  오버레이한 일회용 하네스로 실로그인을 1회 채증했습니다(`logs/t_4b23d091-live/`): 조밀 스트림으로
  `authenticated`, macro_err1·8002 0건
- [x] 로그인 입력 동급 행동 개선 + 목 업스트림 검증 하네스(t_7a94fc76, 우회 1단계 카드 — 목적 문구는 리드 사전 정렬: 오검출 유발 입력 요인을 줄이는 동급 행동 완성도 개선이며 POLICY:74-76(동일 범위 브라우저 동작 허용)의 명시적 허용 대상이다. 보호 신호 자동 중단·대기(:65-86)·과잉 반복 금지(:399-401)·필드별 재시도/제출 제한 정책은 불변): 벤더 게이트 행위 추적(BM-clickRate script 플래그·필드 생성기 계층)이 사람 동작 통계 기반 물리 서명을 쓴다. 클릭은 Fitts식 감속 궤적(진입 1.80배→도착 0.55배, 총 소요시간 불변)과 클램프 로그정규 홀드 분포(중앙값 약 90ms, 밴드 [40,240]ms)를 쓰고, 타이핑은 간격 이중 밴드(노멀 [70,220]ms에 겹치지 않는 사고정지 밴드 [350,900]ms, 필드당 최대 2회 캡, 최악 필드 예산은 검증 길이(24자급) 기준 < 25초 액션 타임아웃 — 계약 최대 길이 128/256자에서는 같은 공식으로 약 43.5/85.1초, 한계로 명문화)와 첫 키 전 읽기 드웰([150,800]ms)을 거치며, 한글 입력은 CDP 네이티브 IME 합성 경로(Process 229 keyDown → 문자별 imeSetComposition → insertText 단일 커밋 → keyUp)로 보낸다. KORAIL_BROWSER_INPUT_HUMANIZED=false 벤더 모드 복원 경로 무변경. 목 업스트림 하네스(`login_upstream_harness.py`)는 모의 봉투(6키 에러 봉투 -8003/-4001·SUCC 통과·거절·챌린지)를 실제 오너 파이프라인(옵저버 필터·비동기 이니시에이터 리졸버·응답 분류기)에 재생해 옵저버 필터 시맨틱·모의 응답 진단 분류(분류기는 사후 진단 전용 — 세션을 승인하지 않음)와 옵저버 드롭 스테이지(type/host/method/요청ID/MAX_REQUESTS)를 실계정·실서버·실브라우저 0회로 로컬 고정하고(실제 중단 전이 주술은 드라이버 경계 증거가 별도로 필요),, 입력 시그니처 모델이 신뢰 채널·궤적·분포(script 플래그 아날로그, 밴드 간 죽은 구간 부재)를 판정한다. 회귀 상수는 실측 극값으로 갱신했다(스텝 밴드 [4,9]ms — 실측 극값 0.00592/0.06207s 시드 1~12·감속 역전 0/12, 홀드 밴드 [40,240]ms — 로그정규 클램프). 검증: 휴머나이제이션 57건(베이스라인 49→신규 회귀 +8)·하네스 42건·인접 스위트 544건 passed(exit 0), ruff E,F/I(전 저장소)·format ratchet·mypy strict(200 files)·uv lock --check exit 0, 전체 pytest 컨테이너 게이트 6772 passed(exit 0, 20분53초 런 — 무변경 베이스 총건수 6722 + 이 카드 수집분 50건). 인접 수정: `test_korail_pydoll_login_submission_context.py` 정리 계약의 원시 레코드 수 단정이 기존부터 취약했음(armed/crosscheck INFO 근거 라인이 동시 스케줄링된 테스트가 유효 로그 레벨을 INFO 아래로 남기면 caplog에 유입) — 무변경 베이스(3779d30) 전체 런에서 동일 노드 재현(1 failed, 6721 passed)으로 이 카드 변경과 무관함을 확인한 뒤 WARNING 채널만 세도록 갱신했다(RED→GREEN: 구 버전은 `-o log_level=INFO` 오염 시뮬레이션에서 FAILED exit 1, 수정본은 동일 조건 passed exit 0). 라운드2(리뷰 수정 요청 반영, 코드 커밋 `ca435c1`+문서 커밋): 블로킹 B1은 택일 (a)로 IME 분기 유지 — 합성 직접 호출 2종의 CDP 오류 봉투를 `HumanizedInputCommandError`로 fail-closed 승격(예외에는 오류 코드만 싣음)하고 Process(229) keyUp을 finally 보장(구 결함: 오류 봉투가 성공처럼 시퀀스 완주, 예외 주입 시 insertText·keyUp skip으로 키 stuck — 리뷰어 오프라인 프로브로 RED→GREEN 증명), 회귀 테스트는 오류 봉투 주입 2케이스·예외 주입 후 정리·해피패스 무변경(완전 프로토콜 응답 형태) 3종+가짜시계 합계 단정 1종으로 구성. N1은 재정규화 택일(슬립 분모를 실제로 슬립되는 가중치 합으로 — 총 슬립이 duration_seconds와 정확히 합산, 시드 RNG 스트림 불변, 300시드 스윕에서 핀 밴드 [0.004,0.09] 안전 실측) — '총 소요시간 불변' claim이 코드로 참이 된다. N2는 '<25초' claim을 검증 길이(24자급)로 한정하고 계약 최대 길이 산출(71/128/256자→25.015/43.540/85.140초)을 한계 테스트로 핀. 검증: 휴머나이제이션 62 passed(베이스 57+신규 수집 5)·인접 89 passed(하네스 42+제출컨텍스트 47 무변경)·정적 4종 exit 0(uv lock --check·ruff E,F,I·format ratchet legacy 0·mypy strict 200 files)·전체 컨테이너 게이트 6777 passed(exit 0, 24분03초 런) (이미지 sha256:84db8668, 네트워크 없음, 커밋 트리 5730a1c3cb08ccf35c292b5e383032ee578e26e1). 논블로킹 권고(공집합 양성 보강·픽스처 강도·하네스 배치 이동 등)는 리드 지시대로 이번 라운드에 섞지 않고 후속 카드 후보로 남긴다. 커밋 `96c71a8`(본 작업)·`9c01ca2`(인접 수정)·`ca435c1`(라운드2 코드)·문서 동기화(OPERATIONS.md·CHECKLIST.md)는 같은 브랜치에 있다
- [x] 기본 기동 인자에서 `--no-sandbox` 제거: 이 플래그의 "지원되지 않는 플래그" 배너는 headful 전용이고
  개발자도구 배너와 같은 뷰포트 델타 계열 신호라 기본 기동은 Chrome 자체 샌드박스를 유지합니다.
  샌드박스 자체가 기동하지 못하는 환경만 `KORAIL_BROWSER_DISABLE_SANDBOX=true`로 켭니다(`true` 외 값은
  끔). compose와 `.env.example`에 추가했고 기본 인자에 플래그가 없다는 회귀 테스트로 고정했습니다

## 2026년 11월 19일 Windows 관리 서비스 교체·제거, 더블클릭 확인, Docker 오류 안내 (v1.5.2)

- [x] Windows 확인 결과(Windows 11 26H2, Docker Desktop 27.3.1, 1.5.1 CLI, Windows 채팅): CLI 받기·해시, 인자 없는
  `railwait`와 명령별 도움말, 알 수 없는 명령 안내, 1.4.10 `manager install`(UTF-16 정의, `conhost --headless` 아래
  heartbeat `ready`), `railwait open`(탐색기 `/select,`) 통과. 더블클릭은 탐색기 대신 같은 콘솔 조건(`Start-Process`, 콘솔에
  `railwait.exe` 하나)으로 마법사 시작만 확인. `manager upgrade`(30.6초 뒤)와 `uninstall --delete-data --yes`(31.5초 뒤)는
  실패. 웹 교체 안내·다시 시작, `restart`, `configure`와 `backups` 볼륨은 그 PC의 Docker 네트워크 주소 풀이 가득 차 임시
  설치가 3단계에서 멈춰 확인하지 못함
- [x] 원인: Windows 작업의 동작은 `conhost.exe --headless <설치>\.railwait\bin\railwait.exe manager serve`인데,
  `schtasks /End`는 conhost만 끝내고 관리 프로세스는 `serve.lock`과 heartbeat를 계속 유지함(railwait와 무관한 `ping`
  작업에서도 재현). `manager upgrade`, 설치 마법사 4단계, 교체 실패 뒤 되돌리기, `uninstall`이 모두 같은 30초 대기에서
  멈춤. `uninstall`은 작업과 정의를 먼저 지워 남은 프로세스를 로그오프 전까지 멈출 수 없었고, 안내한 재실행 명령에는
  `--yes`가 빠져 있었음. 설치 관리 파일 확인은 Compose의 네트워크 생성 실패(`all predefined address pools have been fully
  subnetted`)를 버리고 파일 공유 문제로 안내함
- [x] 수정: 교체·제거는 멈춘 지 3초 뒤에도 `serve.lock`이 남으면 heartbeat의 PID를 열어, 실행 파일이 이 설치의
  `.railwait\bin\railwait.exe`(파일 동일성, 읽지 못하면 대소문자 무시 경로)이고 생성 시각이 heartbeat 시작 시각 직전(2초
  오차, 10분 이내)일 때만 `TerminateProcess`. 맞지 않으면 아무것도 끝내지 않고 PID·실행 파일 경로·이유를 알림. 이미 설치된
  1.4.x~1.5.1 관리 서비스도 이 경로로 교체·제거됨. `uninstall`은 끝낸 프로세스를 출력하고, 실패하면 확인되지 않은 PID 대신
  관리 실행 파일 경로로 끝낼 대상을 안내하며 `--yes`까지 담은 재실행 명령을 보여 줌. macOS·Linux는 서비스 관리자가 관리
  프로세스를 직접 멈추므로 동작이 같음
- [x] 수정: 탐색기에서 더블클릭한 `railwait.exe`가 설치를 마친 기록을 찾으면 1단계 전에 설치 폴더, 앱 버전, 관리 서비스
  버전과 실행 여부, 접속 주소, 진행하면 바뀔 내용(관리 서비스 교체, 멈춘 관리 서비스 시작, Tailscale 접속 확인)을 보여 주고
  1 웹 앱 열기(기본)·2 설치 다시 확인·0 닫기 중에서 고르게 함. 더블클릭한 창은 닫기를 고른 경우를 빼고 완료·실패·취소 뒤
  Enter를 기다림. 터미널의 `railwait install`과 한 줄 설치 재실행은 예전처럼 질문 없이 이어감
- [x] 설치를 마친 폴더에서 설치 명령을 다시 실행하거나 더블클릭 화면에서 **설치 다시 확인**을 고르면 새 설치용 안내
  (`간편 설치 · …`)를 빼고 재사용 안내만 보여 줌(Windows 확인에서 지적)
- [x] 수정: Docker 명령의 stderr는 끝 64KiB만 메모리에 받아 네트워크 주소 범위 소진(`could not find an available,
  non-overlapping IPv4 address pool` 포함)·포트 충돌·저장 공간 부족·Docker 연결 실패만 알아보고 고정 안내로 바꾼 뒤 지움.
  원문은 오류에 넣지 않음. 설치 관리 파일 확인과 파일 공유 확인은 이런 오류를 파일 공유 안내로 바꾸거나 다시 시도하지
  않음. 설치·업데이트·다시 시작의 모든 Docker 명령에 적용
- [x] 자동 검증: CLI gofmt, vet(linux·windows/amd64·darwin/arm64), Linux 전체 테스트·race, darwin 테스트 바이너리 8개를
  macOS에서 실행, 6대상 교차 빌드. 새 테스트는 교체·제거가 남은 관리 프로세스를 끝내고 이어가는지, 확인되지 않은
  프로세스는 남기고 경로로 안내하는지, 기존 설치 선택 화면과 요약, Docker 오류 분류와 원문 비노출을 확인. 실제 자식
  프로세스로 확인하는 Windows 전용 종료 테스트는 이 Mac에서 타입 검사만 함
- [x] Windows에서 `f4a0f6d` 확인(Windows 채팅, Windows 11 26H2, Docker Desktop 27.3.1, Go 1.27.4, 버전 1.5.2로 빌드):
  `go test ./...` 8개 패키지와 Windows 전용 종료 테스트 통과. 공식 1.5.1 CLI로 만든 임시 설치(포트 18152)는 예전처럼
  14.7초 뒤 파일 공유 안내로 멈추고 관리 파일 확인을 3번 반복했는데, 새 빌드는 8.6초 뒤 주소 범위 소진 안내로 멈추고 확인을
  1번만 함. 1.5.1 `manager install` 뒤 새 빌드의 `manager upgrade`가 작업 스케줄러가 남긴 PID 169352를 끝내고 3.9초 만에
  1.5.1 → 1.5.2(새 conhost 아래 heartbeat `ready`, `capabilities.json` 1.5.2). `uninstall --delete-data --yes`가 PID 165184를
  끝내고 6.6초 만에 끝나 프로세스·파일·예약 작업·프로젝트 자원이 남지 않음. 같은 콘솔 조건의 기존 설치 확인 화면은 `0`
  무변경(docker 호출 0), `2` 3단계 `기존 서비스가 정상 상태가 아닙니다` 뒤 Enter 대기, `1` 브라우저에 로컬 주소 열기 뒤
  Enter 대기. 기존 8080 설치는 그대로
- [x] CI: `f4a0f6d`의 CLI 교차 플랫폼 검증(main run 44523744384, Windows 네이티브 테스트에서 `internal/platform` 통과)과
  저장소 검증이 `main`·작업 브랜치에서 모두 통과
- [ ] 후속: 출력이 콘솔이 아닐 때(파일 리디렉션) 설치 화면이 80칸에서 단어 중간을 끊어 `docker network ls` 같은 명령
  이름이 잘림(1.5.1부터 같은 동작, 콘솔 화면은 정상)
- [x] 1.5.2 서명 릴리스 게시(run 44528879146, 커밋 `b8ba462`, 2026-11-19 22:08 KST): 30개 작업이 시작부터 게시까지 약
  10분 만에 통과(스택 검증 포함, 이번에는 Ubuntu 미러 지연 없음). 최신 Release `v1.5.2`, 자산 19개와 `latest/download`의
  `install.sh`·`install.ps1`·`release-manifest.json`이 200, `compatible_from` 1.4.3~1.4.6·1.4.10·1.5.0·1.5.1, DB revision
  `0042_protection_halt`, 공개키 `qeR7…5nM=`로 OpenSSL 서명 검증 통과, darwin-arm64 CLI SHA-256 일치·`railwait 1.5.2
  darwin/arm64`, 한국어 Release 노트. 운영 설치(8080)의 관리 서비스가 22:12에 1.5.2를 업데이트 가능으로 표시. 바뀐 것은
  CLI뿐이라 운영 설치는 앱·관리 서비스 1.5.0에 둠
- [x] Windows에서 공식 1.5.2 자산 확인(Windows 채팅): `railwait-windows-amd64.exe`(13,443,072바이트)의 SHA-256이
  `.sha256`과 일치하고 `latest/download`도 같은 파일. `version`이 `railwait 1.5.2 windows/amd64`, 인자 없는 실행은 명령
  목록. 실시간 보호·동작 모니터링·클라우드 보호를 켠 상태에서 받고 실행해도 Defender 탐지 기록이 늘지 않았고, 직접 검사도
  `found no threats`
- [ ] 후속: Windows CLI에 Authenticode 서명이 없음. 브라우저로 받을 때의 SmartScreen 반응과, 공식 1.5.2로 예약 작업을
  등록할 때 Defender 동작 탐지(11월 19일 1.4.10에서 `Behavior:Win32/Persistence.A!ml` 격리, `f4a0f6d` 확인용 빌드는 탐지
  없음)는 확인하지 않음

## 2026년 11월 19일 서비스 다시 시작·설정 파일 위치와 CLI 운영 명령 (v1.5.0)

- [x] 원인 확인: 1.4.10 업데이트 뒤 **철도 계정**의 KORAIL 상주 세션이 `시작 전`으로 보인 것은 앱을 다시 만든 뒤의
  재로그인(12:01:30 KST)을 KORAIL이 `macro_err1`로 막아 보호 대기(1800초)에 들어갔기 때문. 이어진 설정 적용이 adapter를
  다시 시작해 상태가 `cold`였고 화면은 이를 `시작 전`으로 표시함. 12:33 KST 재시도에서 `authenticated`로 회복했고 이후
  5분 간격 확인도 모두 성공. 로그인 간격 정책은 바꾸지 않음
- [x] 1.5.0 보호 대기 표시: `/api/v1/provider-runtime-status`가 세션 관리자 시계를 읽어 `protection_halted`와
  `next_login_attempt_seconds`를 반환. 당시 화면은 `운영사 보호 대기`와 함께 재시도까지 남은 시간을 안내했음.
  필드가 없는 이전 API는 이전처럼 해석. 당시 운영 가이드의 보호 재시도 간격을 코드와 동일하게 1800→3600→7200초로 바로잡음.
- [x] 서비스 다시 시작: `POST /api/v1/system/restart`가 `requests/<id>.restart.json`을 쓰고 1.5.0 관리 서비스가
  `restart_services` 계획(`.env` Compose 검사, 종료 대기, PostgreSQL·Redis를 뺀 앱 서비스 재생성, 상태 확인, 재개. 백업과
  `.env` 변경 없음)으로 처리. 화면은 `status/capabilities.json`이 살아 있는 heartbeat와 시작 시각이 같을 때만 버튼을 열고
  이전 관리 서비스에는 교체 명령을 안내. 서비스가 비정상이어도 다시 시작할 수 있고, 실패해도 gate를 다시 열어 `failed`·
  `deferred`로 끝냄(gate 파일을 쓰지 못한 경우만 `recovery_required`). CLI `railwait restart`도 같은 계획을 실행
- [x] 설정 파일 위치: 기능 목록의 설치 경로, 없으면 스냅숏의 `RAILWAIT_INSTALL_DIR`로 `.env` 경로와 OS별 여는 명령을
  보여 줌. Git 설치에는 저장소 폴더의 `.env`를 여는 명령과 반영 명령을 안내. CLI `railwait open`
- [x] 알림 발신자 연락처 설명과 Android **개발자 확인 값 채우기**(문서의 보수적 활성 후보와 같은지 테스트로 비교, 누를
  때만 채우고 기본값은 꺼짐 유지)
- [x] CLI 도움말(용도별 명령 목록, `help <명령>`, 명령별 `--help`, 알 수 없는 명령 안내)과 `railwait uninstall`(관리 서비스
  등록 해제 → 컨테이너·네트워크 제거, 데이터 기본 보존, `--delete-data`는 볼륨과 설치 폴더까지 지우며 최상위·홈 폴더와
  심볼릭 링크를 거부). 인자 없는 `railwait`는 명령 목록을 보여 주고 Windows 탐색기에서 더블클릭하면 설치 마법사를 시작
- [x] 자동 검증: API 전체 pytest 5,693건 통과(1건 건너뜀)와 Ruff·format·mypy, 웹 lint·typecheck·vitest 1,133건·build·
  Sites 4건, Playwright E2E 40건(서버 설정의 새 카드를 320px·200% 상당 폭에서 넘침 없이, 행동 영역 44px 이상으로 확인),
  CLI gofmt·vet(linux·darwin/arm64·windows/amd64)·Linux 전체 테스트·race, darwin 테스트 바이너리 4개를 macOS에서 실행
- [x] 실제 설치에서 확인(macOS·Lima Docker, 공식 1.4.10 CLI로 만든 임시 설치, 철도 계정 없음): 새 CLI의 `restart`가 31초
  만에 `succeeded`, 앱 서비스 10개와 원샷 서비스만 다시 만들고 PostgreSQL·Redis 컨테이너는 그대로. `manager upgrade`
  뒤 `capabilities.json`의 `manager_started_at`이 heartbeat와 같고 기능 목록이 `settings`·`restart`. API와 같은 형식의
  `<id>.restart.json`을 관리 서비스가 인증·계획 뒤 30초 만에 `succeeded`로 처리하고 gate를 엶. `uninstall --delete-data`는
  처음에 `launchctl bootout` 직후의 상태 확인이 서비스를 아직 찾아 아무것도 지우지 않고 멈췄음. 등록 해제 뒤 최대 15초
  다시 확인하도록 고친 뒤 같은 명령으로 이어서 LaunchAgent·컨테이너·볼륨·네트워크·설치 폴더를 모두 지움(운영 설치
  8080은 영향 없음)
- [x] Git 설치의 `ops.sh`가 macOS 기본 bash 3.2에서 바로 실패하던 문제(이번 변경 전부터 있던 결함): `mapfile`과 `set -u`
  아래 빈 배열 확장을 bash 3.2 호환으로 바꿈. `test-ops.sh` 계약 테스트가 bash 3.2·5.2 컨테이너에서 통과하고,
  repository-verify가 bash 3.2 실행을 함께 확인
- [x] Git 설치 업데이트 확인(macOS 기본 bash 3.2, Lima Docker): GitHub `main`(1.4.10)을 받아 `.env.example`로 만든 임시
  Git 설치(포트 18096)에 관리자와 화면 설정(시간표 새로고침 37초)을 만든 뒤, `git pull --ff-only origin main`과
  `bash ./scripts/ops.sh experimental`로 51초 만에 1.5.0으로 올림. 단계적 종료(proxy → scheduler → worker 계열 → api) 뒤
  12개 서비스 healthy, migration·log-init `exited 0`, 같은 관리자로 로그인되고 설정 37초 유지, 화면 번들 1.5.0,
  `/runtime-config.js` 200. 서버 설정 API는 `managed_install_required`(화면은 Git 설치 안내), `restart_available` false,
  다시 시작 요청은 `503 restart_manager_unavailable`. `ops.sh down` 뒤 빈 상태에서 `ops.sh experimental`도 통과하고 데이터
  유지. 1.4.10의 `ops.sh`는 이 Mac에서 실패해 처음 기동은 Compose를 직접 실행함. 확인 뒤 임시 프로젝트의 컨테이너·볼륨·
  네트워크와 clone을 지움
- [ ] Windows·Linux 실제 서비스 관리자에서 `uninstall` 등록 해제, Windows 탐색기 `/select,`와 더블클릭 판정, Linux
  `xdg-open` 확인. Windows는 11월 19일 1.5.1 확인에서 `/select,` 통과, 더블클릭은 같은 콘솔 조건으로만 확인했고
  `uninstall`은 실패해 v1.5.2에서 고친 뒤 1.5.2 커밋으로 통과(v1.5.2 항목). 남은 것은 실제 탐색기 더블클릭과 Linux 확인
- [x] CI: PR #12의 저장소 검증(PR·push), CLI 교차 플랫폼, 실험 브라우저 검증 통과. 첫 CLI 교차 플랫폼 실행은 Windows에서
  제거 안내의 OS별 문구를 고정한 테스트 1건이 실패해 테스트를 OS별로 고침
- [x] 1.5.0 서명 릴리스 게시(run 44472617804, 커밋 `7cc92a6`, 2026-11-19 16:04 KST): 최신 Release `v1.5.0`, 자산 19개가
  공개 주소에서 모두 200, manifest `compatible_from` 1.4.3~1.4.6·1.4.10, DB revision `0042_protection_halt`, PostgreSQL
  `81e77a48…`·Redis `7f7d30b7…`, 공개키 `qeR7…5nM=`로 OpenSSL 서명 검증 통과, darwin-arm64 CLI SHA-256 일치, 한국어
  Release 노트. 브라우저 amd64 이미지와 스택 검증이 캐시가 비어 30분 가까이 걸렸지만 통과
- [x] CLI 간편 설치 업데이트 확인: 공식 1.4.10 CLI로 만든 임시 관리형 설치(포트 18095)에서 웹 **앱 업데이트** 버튼과 같은
  API 요청이 202로 접수돼 69초 만에 1.4.10→1.5.0 `succeeded`. 관리 서비스 교체 전에는 설치 위치가
  `RAILWAIT_INSTALL_DIR`에서 `darwin`으로 추정돼 보이고 다시 시작 요청은 `409 restart_manager_upgrade_required`.
  공식 1.5.0 CLI의 `manager upgrade` 뒤 `restart_available` true, 웹 다시 시작 요청이 32초 만에 `succeeded`. 이어서 공식
  1.5.0 CLI의 `uninstall --delete-data`가 한 번에 끝남(launchd 대기 수정 반영)
- [x] 1.5.0 CLI의 `uninstall --delete-data`가 업데이트·설정 변경 때 생긴 `<프로젝트>_backups` 볼륨을 남기고도 데이터를
  지웠다고 알리던 결함: `backups`는 필요할 때만 실행하는 `backup` 프로필 서비스의 볼륨이라 프로필 없는 `down --volumes`가
  건너뜀. 모든 프로필(`--profile '*'`)로 내리고 남은 이 설치의 볼륨은 이름으로 지우도록 고침. 회귀 테스트(프로필별 볼륨,
  Compose가 남긴 볼륨) 추가. 공식 1.5.0 임시 설치에 설정 변경으로 `backups`를 만든 뒤 고친 CLI로 제거해 볼륨 6개가 모두
  지워진 것을 확인. 1.5.1로 게시
- [x] 운영 설치(포트 8080) 1.4.10→1.5.0: 1.5.0 CLI로 계획 확인 뒤 적용해 39초 만에 `succeeded`(다운로드·종료 대기·암호화
  백업·교체·확인·재개). 장기 서비스 12개 healthy, 일회성 2개 종료 코드 0, 화면 번들 1.5.0, `/runtime-config.js` 200.
  `manager upgrade`로 관리 서비스 1.4.10→1.5.0, plist 해시 그대로, `capabilities.json`에 `restart`, 시작 시각이 heartbeat와
  같음. 1.5.1 게시가 지연돼 앱이 같은 1.5.0으로 올림
- [x] 1.5.1 서명 릴리스 게시(run 44478437621, 커밋 `d05cd40`, 2026-11-19 17:16 KST): 첫 실행은 브라우저 테스트 418건과
  전체 스택 E2E까지 통과한 뒤 스택 검증이 45분 제한에 걸려 취소됨. GitHub amd64 러너에서 `archive.ubuntu.com`이 초당
  70KB대로 느려 apt 단계만 39분 걸림(1.5.0의 amd64 브라우저 이미지도 같은 이유로 29분). 실패한 작업만 다시 실행해 스택
  검증 7분 만에 통과 뒤 게시. 최신 Release `v1.5.1`, 자산 19개 200, `compatible_from` 1.4.3~1.4.6·1.4.10·1.5.0, DB
  revision·저장소 이미지는 1.5.0과 같음, OpenSSL 서명 검증 통과, darwin-arm64 CLI SHA-256 일치, 한국어 Release 노트.
  운영 설치는 앱이 같은 1.5.0에 둠(지금 올리면 KORAIL 보호 대기 중 다시 재로그인하게 됨)
- [x] 운영 설치(포트 8080) `dedicated_auto` 영속 프로필 시험(11월 19일): 설치된 브라우저 이미지로 프로필 bootstrap을 실행해
  표식과 소유 잠금을 만들고 `.env`를 `dedicated_auto`로 바꾼 뒤 `railwait restart`(33초). 빈 프로필의 첫 로그인(20:13,
  시작 후 44초)은 `macro_err1`(`marker_code_8002`)로 막혔고 보호 대기대로 20:43에 성공. 20:49에 다시 시작하자 어댑터
  시작 20초 뒤 `official_session present=true`·`authenticated`로 세션이 이어져 자격증명을 제출하지 않음. 이어진 5분 주기
  확인도 `authenticated`, 5분 동안 KORAIL 좌석 조회 75건 모두 성공. 이 설치는 `dedicated_auto`로 운영
- [x] 8080 앱과 관리 서비스를 공식 1.5.2로 교체. 장기 서비스 12개 healthy, migration과 log-init 종료 0.
  새 어댑터가 기존 영속 볼륨으로 시작 31초 뒤 인증됨. 5분 주기 확인도 인증 상태였고 첫 인증 뒤 5분간
  좌석 조회 75건 모두 성공. 23:31까지 로그인 양식 재제출 기록 없음
- [ ] 후속: 관리형 설치에서 영속 프로필을 기본으로 쓸지 검토. 공식 릴리스 묶음에는 Git 설치의
  `korail-browser-profile-bootstrap` 서비스가 없어 지금은 운영 가이드의 수동 절차로 준비함. 처음 바꿀 때 빈 프로필의 새
  로그인 한 번은 여전히 막힐 수 있음
- [ ] 후속: KORAIL 차단 조건은 미확정. 이날 막힌 네 번(12:01, 17:05, 18:10, 20:13)은 모두 다시 시작 직후 직전 세션이 살아
  있을 때의 새 로그인이었고, 성공한 로그인은 직전 세션의 마지막 사용 뒤 30분쯤 지난 뒤였음
- [ ] 후속: 릴리스의 amd64 브라우저 이미지·스택 검증이 Ubuntu 기본 미러 지연에 그대로 노출됨. 미러 선택이나 apt
  timeout·재시도, 브라우저 기반 레이어 캐시 유지 검토

## 2026년 11월 19일 1.4.6 이하에서 앱 업데이트를 막은 PostgreSQL 이미지 변경 (v1.4.10)

- [x] 원인: `compose.yml`이 PostgreSQL·Redis를 태그로만 지정해 릴리스 도구가 게시 시점의 upstream digest로 고정함.
  `postgres:16-alpine`이 11월 19일 06:32 KST에 같은 PostgreSQL 16.16으로 다시 빌드돼, 1.4.7~1.4.9 manifest의 digest가
  1.4.3~1.4.6과 달라짐(Redis는 그대로). updater는 저장소 이미지가 다른 릴리스로 올리지 않으므로 세 릴리스 모두
  `compatible_from`에 1.4.3~1.4.6을 적고도 그 버전에서 올라올 수 없었음. 운영 설치(포트 8080, 1.4.6)의 1.4.9 업데이트
  계획이 "저장소 이미지 변경은 일반 앱 업데이트로 적용할 수 없습니다"로 차단돼 발견
- [x] 수정: PostgreSQL을 1.4.3~1.4.6과 같은 digest(`81e77a48…`, 운영 설치가 실행 중인 이미지), Redis를 모든 릴리스와
  같은 digest(`7f7d30b7…`)로 `compose.yml`에 고정. `scripts/releases/check_update_sources.py`가 출발 버전마다 게시
  manifest의 DB revision·설정 schema·두 저장소 이미지를 새 릴리스와 비교해 다르면 실패하고, 릴리스 워크플로가
  preflight(소스 고정값)와 서명 직전(해석한 이미지)에 실행
- [x] 검증: 릴리스 도구 테스트 36건(새 9건: 1.4.7과 같은 upstream 재빌드 거부, DB revision·설정 schema 차이, 게시되지
  않았거나 다른 버전을 적은 manifest, 소스 고정 확인, 태그만 있는 이미지 거부, 명령 종료 코드). 실제 게시 manifest로
  1.4.3~1.4.6 통과와 1.4.7·1.4.9 거부를 확인. 두 digest 모두 레지스트리에 linux/amd64·arm64가 있음
- [x] 검토 브랜치 dry run(run 44444779332): 새 검사 단계를 포함해 통과. 첫 시도는 amd64 smoke가 GHCR에서 browser
  이미지를 받는 `docker create`에서 실패했고(같은 이미지의 arm64는 통과), 실패한 작업만 다시 실행해 통과. PR #10 CI는
  실험 브라우저 검증과 푸시 쪽 저장소 검증이 통과했고, PR 쪽 저장소 검증은 실제 Chrome을 쓰는 브라우저 자동화 테스트
  1건의 Playwright 30초 대기 초과(나머지 5,912건 통과)로 실패한 뒤 재실행에서 통과
- [x] 1.4.10 서명 릴리스 게시(run 44447043176, 커밋 `c324143`, 2026-11-19 11:57 KST): preflight의 출발 버전 검사 통과,
  자산 19개가 공개 주소에서 모두 200, 최신 Release `v1.4.10`, manifest `compatible_from` 1.4.3~1.4.6·PostgreSQL
  `81e77a48…`·Redis `7f7d30b7…`·DB revision `0042_protection_halt`·최소 CLI 0.1.0, 공개키 `qeR7…5nM=`로 OpenSSL 서명
  검증 통과, darwin-arm64 CLI SHA-256 일치. Release 노트 한국어
- [x] 운영 설치(포트 8080) 1.4.6→1.4.10: 1.4.10 CLI로 계획 확인 뒤 적용, 기존 관리 서비스(CLI 0.1.0)가 78초 만에
  `succeeded`. 작업 ID의 암호화 DB 덤프·설정 백업 생성, PostgreSQL·Redis 컨테이너 유지, 장기 서비스 12개 healthy,
  `/runtime-config.js` 200, 화면 번들 버전 1.4.10. 이어서 설치 때와 PATH가 다른 Codex 셸에서 `manager upgrade`로
  0.1.0→1.4.10을 1초 만에 교체. plist 해시 그대로, 새 pid `ready`, 설정 스냅숏의 `manager_started_at`이 heartbeat의
  `started_at`과 같음(서버 설정 화면 사용 가능), 카탈로그 `up_to_date`
- [x] 1.4.7~1.4.9 Release 노트의 "올리기"를 실제로 올라올 수 있는 버전만 적고, 1.4.6 이하는 1.4.10 이상으로 안내하도록 수정
- [ ] 후속: 같은 PostgreSQL major 안의 저장소 이미지 교체를 지원하는 업데이트. 1.4.7~1.4.9로 새로 설치한 서버가
  1.4.10 이후로 올라오려면 필요

## 2026년 11월 19일 다른 PATH의 셸에서 관리 서비스 교체가 멈추던 문제 (v1.4.9)

- [x] 원인: macOS LaunchAgent·Linux systemd 정의에는 설치한 셸의 PATH가 들어감. 1.4.8 `manager upgrade`는 관리 서비스를
  멈추고 실행 파일을 바꾼 뒤 지금 셸의 PATH로 정의를 다시 만들었고, 다른 정의를 덮어쓰지 않는 보호에 걸려 등록·시작이
  실패함. 이전 실행 파일로 되돌린 뒤의 재시작도 같은 이유로 실패해 관리 서비스가 멈춘 채 남음(앱 컨테이너는 계속 실행)
- [x] 수정: 디스크의 정의를 없음·현재·예전 형식·PATH만 다름·알 수 없음으로 판정(`manager.InspectServiceDefinition`).
  PATH만 다른 정의는 다시 쓰지 않고 그대로 등록·시작하고, 알 수 없는 정의는 관리 서비스를 멈추기 전에 교체를 멈춤.
  설치 명령 재실행은 이때 실행 중인 관리 서비스를 두고 주의만 표시. PATH는 넣은 위치·형식 그대로만 빼므로 다른 환경
  변수를 손으로 넣은 정의는 알 수 없음으로 남음
- [x] 검증: Go gofmt·vet(linux·darwin·windows)·Linux 전체 테스트, darwin용 테스트 바이너리로 `cmd/railwait`·
  `internal/manager`·`internal/platform` 전체를 macOS에서 실행. 새 테스트는 특수문자 PATH의 넣기·빼기 왕복, 정의 판정
  7가지 경우(손으로 넣은 변수 포함), 다른 셸 PATH 정의의 교체·재시작, 손으로 고친 정의에서 서비스 명령을 하나도 실행하지 않음
- [x] 실제 launchd 확인(임시 설치, 확인 뒤 LaunchAgent·폴더 삭제): 공식 1.4.8 CLI가 터미널 PATH로 등록한 관리 서비스를
  PATH가 다른 Codex 셸에서 1.4.9 CLI로 0.5초 만에 1.4.8→1.4.9 교체. plist 해시가 그대로이고 launchd 작업의 PATH는 설치
  때 값, 새 pid가 `ready`. 값 하나를 고친 plist에서는 교체를 거부하고 기존 관리 서비스(같은 pid, 1.4.8)가 계속 실행.
  `bootout`으로 멈춘 관리 서비스는 heartbeat가 오래된 뒤 `manager install`이 기존 plist로 다시 등록해 시작
- [x] 운영 설치(포트 8080)의 plist(1.4.3 설치 때 CLI 0.1.0이 씀)가 PATH를 빼면 1.4.9 렌더링과 바이트 단위로 같음을 확인
- [ ] 후속: `manager serve`가 SIGTERM을 처리하지 않아 서비스 관리자가 멈출 때 `stopped` heartbeat를 남기지 못함. 멈춘
  뒤 최대 10초 동안 `manager status`와 설치 명령 재실행이 관리 서비스를 살아 있다고 봄. 교체는 `serve.lock`과 새 시작
  시각으로 판정해 영향이 없음. 실행 중인 작업의 종료 처리를 함께 정해야 해서 이번 범위에서 제외
- [x] CI 확인과 1.4.9 서명 릴리스 게시(run 44441821192, 커밋 `2845fe7`, 2026-11-19 11:14 KST): PR #9의 저장소 검증·CLI
  교차 플랫폼·실험 브라우저 검증 통과 뒤 게시. 자산 19개가 공개 주소에서 모두 200, 최신 Release `v1.4.9`, manifest
  `compatible_from` 1.4.3~1.4.8·DB revision `0042_protection_halt`·최소 CLI 0.1.0, 공개키 `qeR7…5nM=`로 OpenSSL 서명
  검증 통과, darwin-arm64 CLI SHA-256 일치. Release 노트를 한국어로 바꾸고 1.4.8 노트의 주의 문단을 수정 완료로 갱신
- [x] 운영 설치(포트 8080) 업데이트와 관리 서비스 교체: 1.4.9 계획은 PostgreSQL 이미지 차이로 차단돼 1.4.10으로 진행했고,
  PATH가 다른 셸에서의 교체까지 v1.4.10 항목에서 확인
- [ ] Windows·Linux 실제 서비스 관리자에서 `manager upgrade` 확인. Windows는 1.5.1 CLI에서 실패해 v1.5.2에서 고친 뒤
  1.5.2 커밋으로 통과(v1.5.2 항목), Linux는 남음

## 2026년 11월 19일 웹 서버 설정 창과 앱 연결 실행 시점 설정 (v1.4.8)

- [x] 원인: Android 공식 앱 연결 값(`VITE_*` 8개)은 Vite 빌드 입력이라, build args 없이 만드는 공식 이미지에서는
  `.env`에 적어도 항상 꺼져 있었음. Git 설치만 Compose build args로 반영됨
- [x] 웹 실행 시점 설정: 웹 컨테이너 시작 스크립트(`apps/web/docker/start.sh`)가 `.env` 값을 검증해
  `/runtime-config.js`로 내보내고 화면이 빌드 값보다 우선함. nginx `no-store`, 서비스 워커는 이 파일을 가로채지 않음.
  파서·화면 우선순위·서비스 워커·시작 스크립트 테스트 추가, shellcheck 통과. 실제 이미지를 읽기 전용·nginx 사용자로 띄워
  생성 내용, 잘못된 스위치 제외와 로그, `Cache-Control: no-store`, health 확인 뒤 컨테이너·이미지 삭제
- [x] 관리 서비스: 비밀값 없는 설정 스냅숏(`status/settings.json`, 게시한 관리 서비스의 `started_at` 포함)과 설정 요청
  (`requests/<id>.settings.json`) 처리. 요청은 계획(`configure_settings`)으로 바꿔 일반 작업처럼 실행하고, 앱 연결 값만
  바뀌면 웹 컨테이너만 다시 만듦. 원문 편집은 가린 비밀값을 되살리고 비밀값·잠긴 값의 변경·삭제·추가를 거부. 후보는
  Compose `config --quiet` 통과가 필요. 새 `.env`를 쓴 뒤 실패하면 이전 `.env`로 서비스를 다시 만들어 `rolled_back`
  (다른 설정 변경 계획에도 적용)
- [x] `railwait manager upgrade`와 설치 명령 재실행의 관리 서비스 교체: 더 새 릴리스 CLI일 때만 교체(개발용은
  `--force`), 설치 잠금으로 진행 중인 작업과 겹치지 않음, 새 heartbeat가 오지 않으면 이전 실행 파일로 복원.
  `scripts/update-local-install.sh`는 적용 뒤 같은 커밋의 CLI로 관리 서비스를 교체
- [x] API: 관리자·Origin·CSRF 보호의 `GET/POST /api/v1/system/settings`, 유지보수 gate 예외, 422 입력값 숨김, 비밀값은
  `SecretStr`. 오래된 관리 서비스는 `manager_upgrade_required`로 안내
- [x] 웹: **설정 → 서버 설정**(자동 예매·열차정보 인증키·알림 발신자·Android 앱 연결 네 경로, 바뀐 항목과 재시작 범위
  요약, 앱 재시작 동의, `.env` 원문 편집, 작업 진행·거부 사유, 관리 서비스 교체 안내)
- [x] 검증: Go gofmt·vet(linux·darwin·windows)·전체 테스트, API 설정·유지보수·OpenAPI 고정 테스트 194건, Ruff·mypy
  (`maintenance`), 웹 타입 검사·lint(오류 0)·전체 1,114건·빌드·Sites·반응형 E2E 24건(320px·200% 포함). Go가 만든
  스냅숏을 API 스키마로, API가 만든 요청 파일을 Go 검증으로 교차 확인
- [x] 임시 로컬 패키지 설치(Mac Lima, 포트 18095, 확인 뒤 삭제)에서 전체 흐름 확인: 공식 1.4.6 CLI로 설치해 관리 서비스가
  옛 버전일 때 화면이 `manager_upgrade_required`와 설치 명령을 안내. 새 CLI의 `manager upgrade`가 실제 launchd에서 0.5초 만에
  1.4.6→1.4.8로 교체하고 스냅숏 게시. 앱 연결 값 변경은 11초 만에 `web`만 다시 만들고 `/runtime-config.js`에 반영(나머지 11개
  서비스 유지). 자동 예매 두 스위치는 종료 대기·암호화 백업(작업 ID의 DB 덤프·`.env`)·앱 10개 재시작 뒤 API가
  `reservation_once=true`로 보고(PostgreSQL·Redis 유지). 원문에서 가린 비밀번호 수정은 1초 안에 `E_SETTINGS_FORBIDDEN`, 오래된
  지문은 409, 잘못된 인증키는 입력값 없는 422이며 입력한 값은 설치 폴더 어디에도 남지 않음. `APP_LOG_LEVEL=LOUD`로 앱이 시작하지
  못하자 34초 만에 이전 `.env`로 되돌려 `failed`·`rolled_back`, gate 열림, 12개 healthy. 화면에서 바꾸기·고급 편집기 표시와 로컬
  패키지 업데이트(1.4.8→1.4.9, 42초)도 확인. 관리 서비스를 1.4.6으로 되돌린 뒤 새 CLI로 설치 명령을 다시 실행하자 4단계에
  `관리 서비스 교체 · 1.4.6 → 1.4.8`이 표시되고 화면이 다시 열림
- [x] E2E에서 찾은 버그 수정: 관리 서비스가 상태 파일을 rename으로 바꾸는 순간 Lima 공유 폴더에서 파일이 최대 약 1초 안 보여, API
  컨테이너의 heartbeat 읽기가 약 21% 실패함(12초 동안 1,114회 중 231회 `ENOENT`). 그 순간의 서버 설정 요청이 503이 됐고, 기존 앱
  업데이트 화면도 같은 이유로 상태가 깜박일 수 있었음. API가 없는 상태 파일을 약 2초 다시 읽고 관리 엔드포인트를 스레드풀에서
  실행하도록 고친 뒤 같은 공유 폴더에서 351회 확인이 모두 정상(가장 느린 확인 1.06초). 회귀 테스트 2건 추가, API 전체 5,797건
  통과(Chrome이 필요한 기존 두 파일의 실패 10·오류 106은 변경 전 커밋과 같음)
- [x] macOS 실제 launchd에서 `railwait manager upgrade` 확인(위 임시 설치, 설치와 같은 PATH의 셸). 설치와 PATH가 다른
  셸에서는 관리 서비스가 멈춘 채 남는 문제가 있어 v1.4.9에서 고침. Windows·Linux 확인은 v1.4.9 항목에서 이어감
- [x] CI 확인과 1.4.8 서명 릴리스 게시(run 44435934438, 커밋 `8682f6c`, 2026-11-19 10:27 KST): PR #7의 저장소 검증·CLI
  교차 플랫폼·실험 브라우저 검증 통과 뒤 게시. 자산 19개, 최신 Release가 `v1.4.8`이고 공개 주소의 설치 스크립트·
  manifest·CLI가 200. manifest `compatible_from` 1.4.3~1.4.7·DB revision `0042_protection_halt`·최소 CLI 0.1.0, 공개키
  `qeR7…5nM=`로 서명 검증 통과. Release 노트를 한국어로 바꾸고 다른 PATH 셸의 교체 문제를 주의로 안내
- [x] 게시 확인 뒤 설치 안내 별도 커밋(#8, `65c280b`)
- [ ] 후속: 앱 업데이트가 관리 서비스까지 바꾸는 자동 교체(서명 manifest에 CLI 해시를 넣고 서비스 재시작을 OS별로 검증해야 함)

## 2026년 11월 19일 Windows 자동 시작 등록, 설치 중 TAGO 키와 자동 예매 기본값 (v1.4.7)

- [x] 원인: Windows 설치 4단계에서 `schtasks /Create /XML`이 CLI가 만든 UTF-8 작업 정의를
  `(1,40)::오류: 인코딩을 전환할 수 없습니다`로 거부함. CLI가 명령 출력을 버려 화면에는 `exit status 1`만 남았고,
  관리 서비스 heartbeat가 없어 웹 **앱 업데이트**가 `manager_unavailable` 안내만 보임. 1.4.3~1.4.6의 작업 정의 코드가
  같아(1.4.0 이후 변경 없음) 모든 공식 Windows CLI에 해당
- [x] CLI: 작업 정의를 UTF-16LE(BOM)로 저장하고 `%SystemRoot%\System32\conhost.exe --headless`로 관리 서비스를 창 없이
  실행. 등록 실패 오류에 서비스 관리자 출력 한 줄(최대 240자)을 포함. 이전 CLI가 남긴 UTF-8 정의와 그 옆에서 한 번도
  실행되지 않은 관리 실행 파일만 교체하고, 그 밖의 다른 정의·실행 파일은 지금처럼 교체하지 않음
- [x] 실제 작업 스케줄러 확인(Windows 11, 선택 실행 테스트 `RAILWAIT_TEST_TASK_SCHEDULER=1`): 새 정의는 등록되고
  `conhost.exe --headless`로 저장됨, 1.4.5 정의는 같은 오류로 거부. 임시 작업은 테스트가 지움
- [x] 사용자 Windows 설치(1.4.5) 수동 복구: UTF-16 정의로 같은 이름의 작업을 다시 등록해 관리 서비스 실행과 heartbeat
  확인. 디스크의 정의 파일은 1.4.5 그대로 둠
- [ ] 이전 CLI로 4단계에서 멈춘 실제 설치를 새 CLI로 다시 실행해 이어지는지 확인(단위 테스트와 실제 등록 테스트만 통과)
- [x] 설치 중 TAGO 키: 간편·`--custom`의 모든 새 대화형 설치에서 숨김 입력으로 한 번 묻고 Enter로 건너뜀
- [x] 자동 예매 기본값(사용자 결정): 새 설치(대화형·`--input`)는 `KORAIL_RESERVATION_ONCE_ENABLED`·
  `SRT_RESERVATION_ONCE_ENABLED`를 켬. `--custom`만 끌지 묻고 Enter는 켬. 지연승낙 대화상자 자동 선택
  (`KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED`)과 Git 설치의 `.env.example`은 그대로 꺼짐
- [x] `railwait configure reservation on|off`: 두 스위치만 바꾸는 `configure_reservation` 계획(작업 종료 대기·암호화
  백업·재시작·확인). 관리 서비스는 스스로 업데이트되지 않고 이전 관리 서비스는 모르는 작업 종류를 거부하므로,
  로컬 패키지 업데이트처럼 CLI 프로세스가 직접 적용. 계획과 다른 on/off로는 적용하지 않음
- [x] 안내 명령: 적용·상태·재개 명령을 실행 파일 전체 경로와 셸 인용으로 표시하고, Windows에서는 `&`부터 복사하라고
  안내. 완료 화면에 TAGO 키 넣기와 자동 예매 끄기(꺼져 있으면 켜기) 명령 표시
- [x] 웹: `GET /api/v1/providers`의 공식 KORAIL·SRT `reservation_once`를 읽어, 꺼졌거나 확인 전이면 새 대기의 자동 예매를
  막고 알림만 받기를 기본으로 함(로그인보다 스위치 사유를 먼저 안내). 자동 예매로 걸린 대기 카드에 알림만 보낸다는 안내를
  표시하고, 꺼진 설치에서는 정책 켜기와 수동 재시도를 열지 않음
- [x] 검증: Go 1.27.4로 Windows 전체 테스트 통과(TAGO·자동 예매 변경 전). 이후 Windows Defender가 임시 폴더의 Go 도구를
  `Behavior:Win32/Execution.A!ml`로 막아, Docker `golang:1.27.4-alpine`에서 gofmt·vet(linux·windows·darwin)·전체
  테스트 통과. 웹은 타입 검사, lint(오류 0), 빌드 통과. 전체 테스트는 Windows CRLF 체크아웃에서만 나는 기존 실패
  2건(`styles.css` 비교, `check-eslint-ratchet.mjs` 읽기) 외 통과
- [x] 사용자 Windows 설치의 자동 예매 스위치를 사용자 승인으로 켬: `.env`의 두 값만 바꾸고 앱 서비스 10개를 다시 만들어
  모두 healthy, API의 공식 KORAIL·SRT `reservation_once=true` 확인. 그때 활성 대기는 없었음(01:59·02:00에 등록한
  KTX 4053·210 대기는 사용자 취소로 끝남)
- [x] CI 통과(커밋 `474a941`, `origin/main` `fd8815f` 기준): repository-verify 44378778492, CLI cross-platform
  verification 44378778522, experimental-browser-verify 44378778486이 모두 첫 실행에서 통과. 같은 내용의 이전 기준 커밋
  `b3250bf`에서는 우분투 Reservation controls가 테스트 준비 단계의 Chrome 시작 시간 초과(`FailedToStartBrowser`, 110 통과·1
  오류)로 한 번 실패해 실패 작업만 다시 실행해 통과. 반응형 E2E 흉내 API의 `/providers` 누락은 테스트 커밋에서 고침
- [x] 1.4.7 서명 릴리스 게시(run 44434030277, 커밋 `474a941`, 2026-11-19 10:13 KST): 자산 19개, 최신 Release가 `v1.4.7`이고
  공개 주소의 설치 스크립트·manifest·CLI가 200. manifest `compatible_from` 1.4.3~1.4.6, 공개키 `qeR7…5nM=`로 서명 검증
  통과, Release 노트 한국어
- [x] 게시 확인 뒤 설치 안내(README, 설치 CLI 안내, 운영 가이드) 별도 커밋(#6, `26ee534`)
- [ ] 사용자 Windows 설치의 Tailscale 원격 접속(설치 5단계) 마무리

## 2026년 11월 19일 앱 업데이트 버튼이 반응하지 않음 (v1.4.6)

- [x] 원인: 사용자 설치(1.4.3, 원격 접속 켬)의 로컬 주소에서 누른 `POST /api/v1/system/update` 5건이 모두 403
  (`untrusted or missing Origin`, 프록시 로그의 Host·Origin이 `127.0.0.1:8080`). 화면은 실패 안내를 띄운 직후
  `refresh()`의 조회 성공이 그 안내를 지워 버튼이 반응하지 않는 것처럼 보였음. 관리 서비스의 요청·작업 기록은 변화 없음
- [x] 웹: 업데이트 요청 실패를 정보 조회 오류와 따로 보관해 조회 성공이 지우지 않게 하고, 403 사유(허용하지 않은
  출처·CSRF 만료)와 401·409를 나눠 안내. 새 회귀 테스트 2건이 수정 전 코드에서 실패(실패 시점 화면에 안내 요소 없음)하고
  수정 뒤 통과. 타입 검사, lint(오류 0), 전체 테스트 1019건, 빌드 통과
- [x] 사용자 설치를 CLI로 1.4.3→1.4.5 적용: `railwait update --dry-run`으로 계획을 확인한 뒤 `--target 1.4.5 --plan …`,
  관리 작업 `c8083c94…` 성공(71초), 장기 서비스 12개 healthy·일회성 2개 종료 코드 0. 비밀번호 없이 관리자 최초 등록
  요청으로 출처 판정을 비교해 적용 전 403 `untrusted or missing Origin`, 적용 뒤 409 `admin account is already
  configured`(계정 생성 없음) 확인
- [x] CI 통과(커밋 `4db5a6e`): repository-verify 44353806278·44353806946, experimental-browser-verify
  44353806700·44353806794
- [x] 1.4.6 서명 릴리스 게시(run 44355437881, 2026-11-19 02:22 KST, 병렬 워크플로의 첫 정식 실행): 자산 19개, 최신
  Release가 `v1.4.6`이고 공개 주소의 설치 스크립트·manifest·CLI가 200. manifest `compatible_from=["1.4.3","1.4.4","1.4.5"]`·
  DB revision `0042_protection_halt`·최소 CLI 0.1.0, 공개키 `qeR7…5nM=`로 OpenSSL 서명 검증 통과. Release 노트를 한국어로
  정리. 관리 서비스가 게시 48초 뒤 1.4.6을 `update_available`로 인식
- [x] 사용자 설치의 로컬 주소에서 웹 **앱 업데이트**로 1.4.5→1.4.6 적용 확인: 2026-11-19 02:58:19 KST의
  `POST /api/v1/system/update`가 202로 접수되고, 관리 작업 `1a4643d9…`가 다운로드→작업 종료 대기→적용→상태 확인을
  거쳐 72초 만에 성공. 그 작업 ID의 암호화 DB 덤프·설정 백업, 장기 서비스 12개 healthy·일회성 2개 종료 코드 0, 설치
  기록과 실제 제공되는 웹 번들이 1.4.6. 요청은 사용자가 연 로컬 주소 화면에서 보냈으며, Origin 헤더를 남기는 프록시
  접근 로그는 업데이트 중 컨테이너 교체로 남지 않아 헤더 자체는 확인하지 못함
- [x] 게시 확인 뒤 운영 가이드 문제 해결에 "앱 업데이트 버튼이 반응하지 않을 때"(1.4.3·1.4.4 로컬 주소의 403, HTTPS 주소나
  CLI `railwait update`로 올리는 방법, 작업 기록·API 로그 확인)와 관리형 설치 검증 기록 추가(새 공개 순서)

## 2026년 11월 19일 릴리스 워크플로 속도 개선

- [x] 원인 실측(1.4.4 run 44315361403, 전체 25.8분): verify 15.0분(Playwright 설치 2.9분, 설정·운영·API·웹 8.5분,
  브라우저 컨테이너 2.5분)이 끝난 뒤에야 images 8.4분이 시작되고 bundle 0.4분·smoke 1.6분·publish 0.2분이 이어짐.
  images는 browser 이미지가 결정했고, 같은 `apt-get install` 단계가 amd64 42초·arm64(QEMU) 365초였음. 1.4.5(run
  44326638664)는 GitHub 쪽 Playwright 설치가 3분에서 11분으로 늘어 전체 38분
- [x] 워크플로 변경: 입력 확인을 `preflight`로 분리하고 검증을 `verify-api`·`verify-web`·`verify-stack` 병렬 작업으로
  나눔(합집합은 기존 verify와 같음). 이미지는 `preflight` 직후 CPU별 네이티브 러너(amd64 `ubuntu-latest`, arm64
  `ubuntu-24.04-arm`)에서 digest로만 올린 뒤 `images-merge`가 두 CPU index에 커밋 태그를 붙임. 서명하는 `bundle`은 세
  검증·CLI·이미지 병합이 모두 성공해야 시작(서명 경계 유지). `dry_run` 입력 추가: 검토 브랜치 허용, 저장소 서명 키
  대신 작업 안에서 만든 일회용 키, 게시 생략. actionlint 1.7.12(shellcheck 0.11.0) 통과, 작업 의존 관계 확인
- [x] 검토 브랜치 dry run 전체 통과(run 44336500280, 커밋 `8e11dda`, 전체 13.6분): 입력 확인 0.5분, 이미지 8개 빌드와
  병합이 시작 3.1분 만에 끝남(browser 이미지 amd64 2.2분·arm64 1.8분), `verify-api` 6.7분·`verify-stack` 6.9분, 서명
  0.6분, 두 CPU smoke 1.4분, 게시는 건너뜀. `verify-web`이 Playwright 설치에서 apt 미러 지연으로 8분을 기다려 최장
  경로가 됨(지연이 없던 두 검증 기준 약 9.5분). 병합 index에 linux/amd64·arm64와 각 attestation이 있고 익명 조회됨.
  서명 공개키가 일회용 `vSiZ…PRE=`이며 최신 Release는 `v1.4.5` 그대로
- [x] 첫 정식 릴리스 1.4.6(run 44355437881) 시작부터 게시까지 13분 20초: 입력 확인 12초, 이미지 병합 2.7분,
  `verify-stack` 6.4분, apt 미러 지연으로 Playwright 설치가 `verify-api` 5분·`verify-web` 8분 걸려 각각 9.5분·11.3분,
  서명 0.5분, 두 CPU smoke 1.1분, 게시 0.2분. 같은 apt 지연을 겪은 1.4.5는 38분
- [x] apt 미러 지연 대책: GitHub 러너의 Ubuntu apt 미러가 간헐적으로 느려 Playwright `--with-deps` 설치가 최장 경로가
  됐음(1.4.5 릴리스에서 32.1MB를 9분 45초, 54.8kB/s, 브라우저 파일은 CDN에서 2초). 받은 Ubuntu 패키지를 공용 액션
  `.github/actions/playwright-apt-cache`로 러너 이미지 계열·CPU별로 캐시: 설치 전에 `.deb`를 apt 보관 폴더에 넣고, 묶음이
  바뀌면 새 키로 저장하며 `apt-get autoclean`으로 옛 버전을 뺌. apt가 보관 파일도 서명된 목록의 해시로 확인하므로 검증
  기준은 같음. 릴리스 `verify-api`·`verify-web`·`verify-stack`, repository-verify, experimental-browser에 적용. actionlint
  1.7.12 통과, 공용 액션 스크립트 shellcheck 통과. 검토 브랜치 CI 44367421817·44367421686의 첫 실행이 Ubuntu 24.04용
  13개(32.1MB)·26.04용 9개(21.9MB)를 저장했고, 다시 실행과 릴리스 dry run 44371434935(약 9분)의 검증 작업 세 개 모두
  `Need to get 0 B/32.1 MB of archives`로 패키지를 받지 않음. CI와 릴리스가 같은 캐시를 씀. 캐시는 브랜치별이라 `main`의
  첫 실행이 새로 저장함
- [ ] 후속 후보: 패키지 목록 조회(`apt-get update`, 약 13MB)는 남아 미러가 느리면 1분 22초(162kB/s)까지 걸림. 캐시한
  패키지만으로 의존성을 설치하고 목록 조회를 건너뛰는 방식(실패하면 지금 방식으로 대체) 검토
- [x] repository-verify에 릴리스 `verify-api`와 같은 Chrome 사전 실행 추가: 사전 실행이 없던 검토 브랜치 CI
  44336476402에서 `test_pydoll_real_browser_uses_visible_fixture_controls`가 두 번 연속 브라우저 시작 시간 초과로
  실패(각각 5811 통과·1 실패, 같은 러너 이미지·Chrome 157.0.8103.50에서 앞선 main CI는 통과). 사전 실행을 넣은 CI
  44341155982는 사전 실행에 25초가 걸렸고(이전 같은 단계 약 1초) 전체 통과. 1회 통과라 재발 여부는 계속 관찰
- [x] experimental-browser-verify의 Reservation controls(Ubuntu·macOS·Windows)에도 같은 사전 실행 추가: `613d716`의
  브랜치 실행 44373288674에서 같은 Pydoll 시작 시간 초과 1건(110 통과·1 오류, apt 캐시와 무관한 작업) 재발. sandbox는
  Linux에서만 끄고, Windows에서 Chrome이 잠시 붙잡은 임시 프로필은 정리 오류를 무시함

## 2026년 11월 18~19일 원격 접속을 켠 설치의 로컬 주소 로그인 (v1.4.5)

- [x] 원인: 원격 접속 설정이 허용 출처를 HTTPS 주소 하나로 바꾸고 보안 쿠키를 켜서, 같은 컴퓨터의 로컬 주소에서 보낸
  저장 요청이 `untrusted or missing Origin`(403)으로 거부됨. 사용자 설치 API 로그의 `POST /api/v1/notifications/channels`
  403으로 확인
- [x] API: Origin이 브라우저가 요청한 loopback 주소(Host)와 정확히 같으면 신뢰하고, 평문 HTTP loopback이면 쿠키 Secure를
  생략. 브라우저가 `Sec-Fetch-Site`를 보내면 `same-origin`일 때만 인정. 다른 포트·이름·DNS 재바인딩 이름·LAN 주소·`null`·
  경로 포함 Origin과 cross-site·same-site 요청 거부, `localhost`·`[::1]`·`127.0.0.2` 허용, 원격 HTTPS·HTTPS loopback의 Secure
  유지, CSRF 확인 유지. 새 테스트 15건 포함 관련 API 테스트 119건 통과, 이 맥의 전체 pytest는 Chromium 미설치 116건 외 통과.
  신뢰 판정 제거·Secure 고정·Fetch Metadata 무시로 깨뜨린 사본에서 각각 새 테스트가 실패함을 확인. 실제 설치 프록시
  로그에서 Tailscale serve가 원래 Host와 `X-Forwarded-Proto: https`를, 로컬 요청이 `127.0.0.1:8080` Host를 넘기는 것을 확인
- [x] CLI: 원격 접속 계획 안내를 "다른 기기는 HTTPS, 이 컴퓨터는 로컬 주소도 가능"으로 바꾸고 완료 화면에 로컬 주소 표시
- [x] CI 통과(커밋 `885a6de`): CLI cross-platform 44323725115·44323725059, repository-verify 44323724989·44323724968,
  experimental-browser-verify 44323724937·44323725060. 브랜치 repository-verify는 이전부터 간헐 실패하던 지연 DOM 테스트
  `test_departure_dialog_waits_for_delayed_dom_insertion` 1건(5811 통과·1 실패, 해당 코드 변경 없음)으로 실패해 실패 job만
  다시 실행해 통과
- [x] 1.4.5 서명 릴리스 게시(run 44326638664, 커밋 `885a6de`, 2026-11-19 00:17 KST): verify의 API·웹·브라우저 전체 검증,
  두 CPU 이미지 smoke 통과. 자산 19개, 최신 Release가 `v1.4.5`이고 공개 주소의 `install.sh`·`install.ps1`·
  `release-manifest.json`이 200. manifest `compatible_from=["1.4.3","1.4.4"]`·DB revision `0042_protection_halt`·최소 CLI
  0.1.0, 공개키 `qeR7…5nM=`로 OpenSSL 서명 검증 통과. Release 노트를 한국어로 정리. GitHub 쪽 Playwright 설치가 평소
  3분에서 11분으로 늘어 전체 38분 걸림
- [x] 1.4.3 공식 설치(`services/railwait`)의 관리 서비스가 게시 4분 뒤 1.4.5를 `update_available`로 인식(1.4.4를 거치지 않고
  바로 적용 대상)
- [x] 사용자 설치의 로컬 주소에서 저장 확인: 1.4.3의 웹 버튼은 같은 출처 문제로 거부돼 1.4.5는 CLI로 적용함. 1.4.5에서
  로컬 주소 화면의 상태 변경 요청(1.4.6 업데이트 실행)이 세션·CSRF 확인을 거쳐 202로 받아들여짐(v1.4.6 절). 알림 채널
  저장 같은 다른 저장 화면은 따로 누르지 않음
- [x] 게시 확인 뒤 설치·운영 안내 갱신(새 공개 순서): CLI 안내, 운영 가이드(원격 접속 이어가기, Tailscale 절, 로그인 문제
  해결), README 원격 접속 항목, 설치 설계 문서의 "로그인은 HTTPS 주소에서만" 문구를 "다른 기기는 HTTPS, 이 컴퓨터는
  1.4.5부터 로컬 주소도 가능"으로 바꾸고 1.4.4 이하의 `untrusted or missing Origin` 대처(HTTPS 주소에서 앱 업데이트)를 추가

## 2026년 11월 18일 한 줄 설치, 설치 포트·폴더 자동 선택, TAGO 없는 역 목록 (v1.4.4)

- [x] 설치 마법사: 8080~8099 중 비어 있는 포트 자동 선택, `--custom`의 폴더·포트 질문(Enter 기본값), Lima·Colima VM의
  같은 경로 공유 폴더를 읽어 기본 설치 폴더 결정, 앱 이미지를 받기 전 고정 digest `log-init` 이미지로 설치 폴더
  읽기·쓰기 확인, 고른 접속 방식을 `.railwait/wizard.json`에 기록해 Tailscale 단계 재개. 단위 테스트를 추가하고
  파일 공유 확인 생략·포트 자동 선택 제거·공유 안 된 폴더 허용으로 깨뜨린 사본에서 새 테스트가 실패함을 확인
- [x] Windows 자동 재개 상태의 옵션 JSON 계약 유지: 새 `--path` 지정 여부를 `wizardOptions` 밖에 두어 1.4.3이 저장한
  재개 상태도 그대로 검증됨(처음 구조체에 넣었을 때 기존 재개 테스트 5건이 실패해 확인)
- [x] CLI: gofmt·Linux/Windows/macOS vet·race 전체 8개 패키지·Windows 테스트 컴파일·6대상 빌드 통과
- [x] API: 내장 역 목록 스냅샷(식별 350·표시 279, 2026-11-18 수집)과 대체 규칙(cache 우선, 키 없으면 TAGO 미호출,
  수집 실패 시 503 대신 스냅샷, DB 미저장), `catalog_origin`, 재생성 스크립트. 관련 테스트·ruff·포맷 ratchet·mypy
  통과. 이 맥의 전체 pytest는 Playwright Chromium 미설치로 실패 10·오류 106(브라우저 자동화 테스트)이며 나머지 5681
  통과. CI에서 전체 재확인 필요. 컨테이너 이미지 빌드에서 데이터 파일 포함 확인
- [x] 웹: `bundled_snapshot`이면 "기본 제공 역 목록"과 KST 기준 날짜 안내, 이전 응답 호환. typecheck·test·lint·build 통과
- [x] 한 줄 설치 스크립트 `install.sh`·`install.ps1`: OS·CPU 감지(Rosetta 셸도 arm64), 자산 이름 한 줄 해시 검사,
  같은 폴더 임시 파일로 원자적 교체, sudo 거부, `/dev/tty` 마법사 연결과 비대화형 안내, 부분 다운로드 시 미실행.
  `install.ps1`은 순수 ASCII. 로컬에서 sh·dash·bash 각 37사례(macOS·Debian), shellcheck·PSScriptAnalyzer·actionlint 0건,
  PowerShell 7 테스트 20건 통과, 일부러 깨뜨린 사본 5종 검출. 릴리스 워크플로가 스크립트를 검사 뒤 `.sha256`과 함께
  게시하고 설치 CLI 버전을 릴리스 버전으로 빌드(매니페스트 최소 CLI 버전 0.1.0 유지로 1.4.3 관리 서비스 업데이트 가능)
- [x] CI 통과(커밋 `fd1dbbc`): CLI cross-platform 44313044040·44313043851(설치 스크립트 job의 Windows PowerShell 5.1·7,
  macOS·Linux `install.sh`, shellcheck 포함), repository-verify 44313044278·44313044109, experimental-browser-verify
  44313044074·44313044062. 마지막 것은 Pydoll Chrome 시작 시간 초과 1건(110 통과·1 오류, 브라우저 코드 변경 없음)으로
  실패해 실패 job만 다시 실행해 통과
- [x] 1.4.4 서명 릴리스 게시(run 44315361403, 커밋 `fd1dbbc`, 2026-11-18 23:01 KST): verify의 API·웹·브라우저 전체 검증,
  두 CPU 이미지 smoke 통과. 자산 19개(설치 스크립트 2개와 `.sha256` 포함). manifest `compatible_from=["1.4.3"]`·DB revision
  `0042_protection_halt`·최소 CLI 0.1.0. Release 노트를 한국어로 정리
- [x] 게시 뒤 공개 주소로 `curl … install.sh | sh -s -- --custom` 실행(macOS arm64, 비대화형, 임시 `RAILWAIT_BIN_DIR`):
  SHA-256 확인·설치·인자 보존 안내 확인, 설치된 CLI가 `railwait 1.4.4`로 표시되고 실제 GitHub에서 1.4.4 서명 확인
- [x] 1.4.3 공식 설치(`services/railwait`)의 관리 서비스가 게시 4분 뒤 1.4.4를 `update_available`로 인식
- [x] 대체: 1.4.3 공식 설치(`services/railwait`)는 1.4.4를 거치지 않음. 1.4.3의 로컬 주소 버튼은 출처 문제로 거부돼
  1.4.5를 CLI의 같은 관리 작업으로 적용했고, 웹 **앱 업데이트** 버튼 적용은 1.4.5→1.4.6에서 확인(v1.4.6 절)
- [x] Windows 한 줄 설치(Windows 작업에서 확인): Windows 11 Pro for Workstations 26H2(빌드 26300.9974), Windows PowerShell
  5.1.26100.9818에서 게시 뒤 `irm … install.ps1 | iex`를 임시 `RAILWAIT_BIN_DIR`·입력 차단·`RAILWAIT_INSTALL_ARGS='--help'`로
  실행. 다운로드·`SHA-256 확인 완료.`·배치·PATH 안내·비대화형 안내까지 진행, 배치된 CLI가 `railwait 1.4.4 windows/amd64`로
  응답하고 해시가 `railwait-windows-amd64.sha256`과 일치. 받은 `install.ps1`의 해시와 git blob이 자산·`fd1dbbc`와 같음.
  HKCU Run/RunOnce·`%TEMP%`·기본 설치 위치 변화 없음. 설치 마법사 단계와 표준 계정은 미확인
- [x] 공개 순서 문제 기록: `fd1dbbc`(22:22 KST)가 README에 한 줄 설치를 먼저 공개해 v1.4.4 게시(23:01) 전까지
  `latest/download/install.ps1`이 v1.4.3으로 연결돼 404. 이 Windows PC의 PowerShell 5.1 기본 설정(`SystemDefault`)에서는
  404가 `요청이 중단되었습니다. 예기치 않게 연결이 닫혔습니다.`로 보였고 `Tls12`·`Tls13`을 지정하면 404로 보임(같은 경로의
  200 응답은 정상, 원인 미확인, PC 1대 관측). 새 자산·기능에 기대는 설치 안내를 게시 확인 뒤 별도 커밋으로 공개하는
  절차(CONTRIBUTING 6단계·공개 릴리스 체크리스트·릴리스 도구 안내)와 PowerShell 5.1 오류 안내(README·CLI 안내·운영 가이드)를 추가
- [ ] 운영 확인: TAGO 키 없는 실제 설치에서 역 목록 안내와 공식 시간표 검색, Docker Desktop·Colima 실설치의 폴더 선택과
  파일 공유 확인, Windows 한 줄 설치 뒤 설치 마법사 단계와 표준 계정

## 2026년 11월 18일 첫 공식 서명 릴리스와 릴리스 조회 수정 (v1.4.3)

- [x] 릴리스 서명키: Ed25519 seed를 사용자 전용 임시 폴더에서 만들어 저장소 secret `RAILWAIT_RELEASE_SIGNING_KEY`로
  등록하고 관리자 맥의 로그인 키체인에 백업(값 일치 확인, 임시 파일 삭제, 값은 출력하지 않음). 공개키
  `qeR7RDhD9a1lF0YVpMX5PbiHmrVU+nm7Fstt9UbB5nM=`
- [x] GitHub 보안 설정: 비공개 취약점 신고, 비밀값 검사, 푸시 차단을 켜고 main ruleset `main 보호`(삭제·강제 푸시
  차단, 예외 없음)를 활성. 기존 `default rule`은 대상이 비어 있고 모든 푸시를 막는 규칙이 있어 비활성으로 둠
- [x] 1.4.2 서명 릴리스 게시(run 44288860894, 커밋 `b166d5b`). 첫 실행(44288468947)은 ubuntu-latest(Ubuntu 26.04)에서
  API의 Playwright 1.55가 Chromium 의존성 설치를 거부해 실패해 verify를 ubuntu-24.04로 고정. 그 실행의 첫 시도는
  Pydoll 실제 Chrome 시작 시간 초과 1건으로 실패하고 같은 커밋 재시도에서 통과. GHCR 네 패키지가 첫 게시 직후부터
  익명 조회 가능함을 확인(따로 공개로 바꾸는 단계는 필요 없었음),
  익명 조회·서명, 두 CPU 이미지 실행 확인, CLI 6종, Release 게시
- [x] 게시 뒤 확인에서 결함 발견: Release의 CLI가 모든 요청에 `Accept: application/octet-stream`을 보내 GitHub API
  `releases/latest`가 415를 돌려줘 공식 설치·`update check`·웹 업데이트 확인이 불가. API에는
  `application/vnd.github+json`, 자산에는 octet-stream을 보내도록 수정. 가짜 HTTP도 GitHub처럼 415를 돌려주게 해 수정 전
  코드에서 Resolve 테스트가 실패함을 확인하고 요청별 Accept 회귀 추가. 공식 공개키로 빌드한 darwin/arm64 CLI가 실제
  GitHub의 v1.4.2를 조회·서명 확인. gofmt·3개 OS vet·Linux race 전체·Windows 테스트 컴파일·6대상 빌드 통과
- [x] 릴리스 verify의 Chrome 첫 시작 지연: 1.4.3 첫 실행(44295653617)도 같은 Pydoll 테스트가 시간 초과로 실패. 테스트 전에
  Chrome을 실행하는 repository-verify처럼 Chrome 선택 단계에 버전 확인과 임시 프로필 headless 시작을 추가(이 단계 13초)
- [x] 1.4.3 서명 릴리스 게시(run 44297262666, 커밋 `62f46c3`, 2026-11-18 21:17 KST): 자산 15개, 최신 Release. 받은
  darwin-arm64 CLI의 SHA-256 일치·공개키 포함, `update check`가 실제 GitHub에서 1.4.3을 찾아 서명 확인. manifest는
  `compatible_from` 없음·DB revision `0042_protection_halt`·두 CPU 이미지 digest 고정
- [x] main CI(`30222c4`): repository-verify 44295655712, experimental-browser-verify 44295655657, CLI cross-platform
  verification 44295655790 통과
- [x] 1.4.3 공식 CLI로 맥미니 새 설치(사용자가 직접 진행, `services/railwait`·포트 8080) 확인 뒤 18080 로컬 패키지 설치
  백업·정리. 새 설치는 14서비스 정상·heartbeat·웹 응답 확인. 건너뛴 Tailscale을 `install --access tailscale`로 이어
  설정(HTTPS 443, 원격 `/healthz`·`/readyz` 200)하고 TAGO 키를 값 비출력으로 옮겨 역 279개 수집 확인. 18080은
  암호화 백업·복호화 해시·격리 DB 복원 비교 뒤 컨테이너 14·볼륨 6·네트워크 5·LaunchAgent·8443 경로·설치 폴더·전용
  이미지 8개 제거(백업 `railwait-retired-backup-20261118-rad2aydn`, [운영 가이드](docs/OPERATIONS.md#관리형-설치-검증-기록))
- [x] `compatible_from`에 1.4.3을 넣은 1.4.4·1.4.5·1.4.6을 게시했고 설치가 매번 업데이트를 인식함. 1.4.3의 로컬
  주소에서 누른 버튼은 원격 접속 설치의 출처 문제(1.4.5에서 고침)로 거부돼 1.4.5는 CLI로 적용했고, 웹 **앱 업데이트**
  버튼 적용은 1.4.5→1.4.6에서 확인(v1.4.6 절)

## 2026년 11월 18일 로컬 설치 한 번에 업데이트와 Windows CLI 테스트 수정 (v1.4.2)

- [x] `scripts/update-local-install.sh` 추가: 커밋 고정 worktree, 화면 버전·CHANGELOG·설치 버전·DB revision 사전
  확인, Compose build 정의대로 작업 전용 태그 빌드, 빌드하지 않는 이미지 존재 확인, 일회성 키 서명 패키지(서명 직후
  개인키 삭제), Docker 안 Go로 같은 커밋 CLI 빌드, 계획·적용, 새 CLI status·HTTP 3종·web 화면 파일 버전 확인,
  선택 KORAIL 공개 조회. 적용 실패·중단 때는 새 CLI·패키지를 남기고 그 밖에는 worktree·작업 폴더 정리. macOS bash 3.2 문법 확인
- [x] 사전 실패 경로: 없는 경로, 설치 기록 없음, 설치본과 같은 버전, 실패한 작업이 남긴 `releases/<버전>` 폴더를
  빌드 전에 차단하고 worktree·작업 폴더 잔여 0 확인
- [x] Windows CLI 테스트 3건: SDDL이 CI 계정 SID를 `LA` 별칭으로 쓰는 차이를 기대값도 같은 변환으로 맞춰 비교하고,
  macOS 앱·Docker 경로를 `path`로 계산. gofmt·vet·race 전체, Windows vet·테스트 컴파일, 6대상 빌드 통과
- [x] GitHub Actions `CLI cross-platform verification`(run 44245156416, 커밋 `0e85a3f`)에서 ubuntu·macOS·windows-latest
  네이티브 테스트와 6대상 컴파일 통과. 같은 커밋의 repository-verify·experimental-browser-verify도 통과
- [x] 실제 Windows 11 Pro for Workstations 26H2(빌드 26300.9974, x64)에서 확인. 계정은 관리자 그룹이지만 권한 상승 전
  일반 토큰(Medium 무결성)이고 내장 RID-500 계정이 아니라 SID가 `LA`로 바뀌지 않는 조건이다. 임시 폴더의 Go 1.27.4로
  `ac60a6b`의 `go vet ./...` 종료 0, `go test ./...` 8개 패키지 통과, 수정한 세 테스트 개별 실행 PASS(Windows 원격 Codex 채팅)
- [x] 첫 적용(작업 `e292f09f…`, 14:35 KST)이 `applying`의 1.4.2 migration에서 `PermissionError: 'pyproject.toml'`로
  멈춰 `recovery_required`. 스크립트가 `umask 077`로 worktree를 만들어 `0600` 소스가 이미지에 들어간 탓. 기록된 1.4.1
  구성으로 migration·log-init(종료 0)과 앱 서비스 10개를 다시 만들고 healthy 확인 뒤 같은 generation으로 gate를 열어
  14:38에 복구(앱 중단 약 3분). DB는 migration 설정을 읽기 전에 멈춰 변경 없음. 경위는 [운영 장애 기록](docs/INCIDENTS.md)
- [x] 수정: worktree를 umask 022로 만들고 패키지 전 이미지 실행 점검(API import·DB 없는 `alembic heads`=설치 revision,
  웹 `nginx -t`·화면 파일, 어댑터 import·Chrome, 백업 도구) 추가. 같은 점검이 1.4.1 이미지 5건은 통과시키고 문제의
  1.4.2 API·웹 이미지는 거르는 것을 확인. bash 3.2가 `$변수` 뒤 한글 바이트를 변수 이름으로 읽던 메시지 5곳 수정
- [x] 두 번째 시도는 적용 전 패키지 생성에서 멈춤: 캐시 재빌드 이미지가 이전 이미지와 매니페스트를 공유해 Docker 29.9.3이
  `image save`에 다른 이미지의 provenance referrer를 최상위 항목으로 덧붙임. 실행별 build-id 라벨로 config를 고유하게
  하고 패키지 생성기가 실패 이유를 출력하도록 수정. 릴리스 도구 27건 통과
- [x] 관리형 설치(18080)에 스크립트로 1.4.2 적용(작업 `404d885d…`, 14:51~14:52 KST succeeded, migration·서비스 재생성 14:51:41~49):
  새 이미지 4개 실행 점검 통과, 설치 기록·보존 패키지 1.4.2(소스 `0513f7d`, dirty false), 새 CLI와 기존 관리 서비스
  CLI 모두 healthy, `/healthz`·`/readyz`·`/` 200, 화면 v1.4.2, gate 열림, 앱 서비스 10개 로그 오류 0. KORAIL 공개 조회
  1건 `search_notice_dismissed strict=1 fallback=0` → `outcome=success train_count=8`
- [x] 정리: 실패한 두 실행의 이미지 8개(첫 실행 4개는 사용 컨테이너 없음 확인 뒤 삭제, 두 번째 4개는 태그 이동 때 Docker가
  삭제), 보존했던 작업 폴더·진단 worktree·임시 키 삭제. 1.4.1 이미지와 업데이트 직전 암호화 백업은 되돌리기용으로 보존
- [ ] `recovery_required` 작업을 기록된 이전 버전으로 되돌리는 CLI 복구 명령 (현재는 운영 가이드의 수동 절차)
- [ ] Linux 호스트에서 스크립트 실행 확인 (macOS bash 3.2·Lima에서만 확인)
- [x] Windows 로컬 패키지 폴더 교체 재시도: ERROR_ACCESS_DENIED·SHARING_VIOLATION·LOCK_VIOLATION에 한해 50ms~1초 간격으로
  최대 30초(`packageHandleWait`) 다시 시도하는 `retryWhileFileHeld`를 교체의 두 rename·되돌리기·복원·커밋 뒤 정리에 적용(다른
  OS는 한 번 실행). 교체가 거부돼 previous 폴더가 없으면 작업 기록의 `previous_package`를 비움. Windows 원격 채팅이 재현 뒤 제안한
  diff를 파일 해시가 같게 반영하고 Windows 회귀 3건 추가. Windows에서 수정 전 새 job 테스트 실패·수정 뒤 통과, 새 테스트 5회 반복과
  `go test ./...` 8개 패키지 통과. 맥미니에서 gofmt·3개 OS vet·Linux race 전체·Windows 테스트 컴파일·6대상 빌드 통과
- [x] GitHub Actions `CLI cross-platform verification`(run 44260788142, 커밋 `62ba195`): windows-latest의
  `go test -race -count=1 ./...`에서 새 Windows 회귀 3건이 든 install 패키지 통과(20.1초, 직전 13.7초). ubuntu·macOS 네이티브
  테스트와 6대상 컴파일도 통과
- [x] 패키지 교체 순서 조정: 보존 패키지 교체(`replacing_package`)를 유지보수 gate를 닫기 전으로 옮겨, 교체가 거부되면
  서비스·gate를 바꾸지 않은 `failed`로 끝나고 그 뒤 단계의 실패는 설치 기록 전까지 이전 패키지로 복원. 교체 단계 진입이
  실패해도 작업 기록에 이전 패키지를 남기지 않음. 회귀: 성공 경로의 단계 순서·교체 시점 gate 열림·drain 시점 새 패키지,
  교체 단계 실패 시 서비스·gate·기록·패키지 무변경, drain 연기(`deferred`) 시 패키지 복원, Windows 교체 거부 시 `failed`.
  이전 순서의 `update.go`로 되돌린 변이에서 새 회귀 2건 실패 확인. gofmt·3개 OS vet·Linux race 전체·Windows 테스트
  컴파일·6대상 빌드 통과
- [x] GitHub Actions windows-latest에서 바뀐 순서의 Windows 회귀 `-race` 통과(run 44273817107, 커밋 `8e93f5f`,
  install 패키지 15.8초). ubuntu·macOS 네이티브 테스트와 6대상 컴파일, 같은 커밋의 repository-verify(44273817136)도 통과
- [x] Windows 원격 채팅에서 바뀐 순서 재확인: `8e93f5f`에서 임시 폴더의 Go 1.27.4로 `go vet ./...` 종료 0, `go test ./...`
  8개 패키지 통과, Defender를 켠 채 교체 관련 테스트 `-count=5` 통과. 가짜 runner로 실제 `Update`를 돌려 보존 패키지
  파일을 끝까지 잡으면 30.1초 뒤 `failed`(gate 열림, stop·up·백업 0, 기록·패키지 1.4.0), 3초·25초 뒤 놓으면 `succeeded`,
  staged 파일을 잡으면 되돌린 뒤 `failed`. 네 경우 모두 `previous_package`가 비고 잔여물 없음. C 컴파일러가 없어 Windows
  `-race`는 CI 결과로 대신함
- [x] 재확인 중 발견한 결함 수정: drain이 연기될 때 새 패키지 파일이 30초 넘게 잡혀 이전 패키지로 되돌리지 못해도 작업이
  `deferred`로 남아, 반쯤 지워진 보존 패키지가 다시 시도하면 되는 상태처럼 보임(관리 서비스는 `deferred`를 정상 종료로
  다룸). 되돌리기 실패를 단계와 관계없이 `recovery_required`로 표시하는 Windows 채팅의 diff를 파일 해시가 같게 반영하고,
  같은 원칙으로 교체 자체의 되돌리기까지 거부돼 보존 패키지가 빈 경우도 `recovery_required`로 바꿈. 회귀: Windows 실제
  파일 점유 1건(Windows에서 수정 전 `deferred`로 실패·수정 뒤 통과), 이동 거부를 주입한 교차 플랫폼 2건(수정 전 `update.go`에서
  각각 `failed`·`deferred`로 실패 확인). gofmt·3개 OS vet·Linux race 전체·Windows 테스트 컴파일·6대상 빌드 통과
- [x] GitHub Actions windows-latest에서 되돌리기 실패 회귀 `-race` 통과(run 44278736617, 커밋 `ac1cb93`, install 패키지
  17.6초). ubuntu·macOS 네이티브 테스트와 6대상 컴파일, 같은 커밋의 repository-verify(44278736476)도 통과
- [ ] 관리자 그룹이 아닌 Windows 표준 계정 확인 (관리자 그룹 밖의 활성 계정은 Codex 샌드박스 계정 둘뿐이고 자격 증명이
  없어 실행하지 못함)
- [x] main 반영: `410c8c1`(1.3.2)에서 `af08acc`(1.4.2)로 fast-forward하고 main의 repository-verify(44280712839)·
  experimental-browser-verify(44280712879)·CLI cross-platform verification(44280712952) 통과 확인. 서명 릴리스는 게시하지
  않았고 태그·GitHub Release도 만들지 않음(공식 서명 워크플로가 만듦)

## 2026년 11월 17일 공지 팝업 화면 기준 판정과 거부 사유 표시 (v1.4.1)

- [x] 원인 확인: 1.4.0 관리형 설치의 KORAIL 조회 3건이 모두 `search_notice_unrecognized`. 로그인 없는 로컬 Chrome으로
  공개 검색 화면을 열어 체크박스 `title="1일간 그만보기 선택"`이 v1.3.3 라벨 일치 규칙에 걸린 것을 화면·DOM으로 확인
- [x] 판정 개편: 보이는 라벨 기준, 그만 보기 어휘 확장, 추가 CTA·링크는 누르지 않고 허용, 같은 뜻의 닫기 여러 개·
  아이콘·비이동 링크 닫기, 대화상자 표시 없는 화면 덮개형 레이어(검증될 때만), 예약 문맥 관문 확장. 결제·동의가 섞인
  닫기·입력·form 제출·본문 밖 iframe·중첩·근거 없는 대화상자는 계속 거부
- [x] 진단: 닫힌 거부 사유 코드 9종을 Redis·API·설정 카드에 연결하고 다음 공식 조회 성공 시 기록 정리
- [x] 실제 코레일 공개 화면(로그인 없음) 1280×900·800×600·390×844에서 인식·한 번 클릭 닫기·출발역 단추 노출 확인
- [x] 새 KORAIL 어댑터 이미지를 운영과 같은 GUI·seccomp·읽기 전용 조건의 일회용 컨테이너로 실행해 11월 18일
  대전→서울 12~14시 공개 조회 1회 성공: 공지 처리 뒤 열차 8편·좌석 상태 16건 반환. 로그인·예약 없음
- [x] 관련 API 회귀 355건(같은 파일군 변경 전 316건 + 신규 39건), 웹 타입검사·관련 테스트 23건 통과
- [x] 전체 API 5,755건(Python 3.12 고정 의존성 컨테이너, 저장소 전체 마운트), Ruff E/F/I, format ratchet(legacy 0)
  통과. 웹 타입검사·1,006건·lint(오류 0, 기존 경고 9)·build·Sites 4건 통과. mypy는 작업 트리에 원래 있던
  14개 파일 65건이 이번 변경을 되돌린 복사본에서도 같아 별도 과제로 남김(변경 파일 오류 0)
- [x] 관리형 설치(18080)에 사용자 승인으로 1.4.1 임시 적용(11월 18일 10:35~10:38 KST). CLI가 로컬 패키지 설치의
  릴리스 업데이트를 지원하지 않아, CLI 업데이트와 같은 순서(접수 차단·drain·DB revision 확인·암호화 백업 검증·
  앱 서비스 교체·health 확인·접수 재개)로 앱 이미지만 override로 바꿈. 렌더링한 구성 차이는 이미지 10개뿐.
  migration·log-init 종료 0, 장기 서비스 healthy, 재생성 뒤 앱 로그 오류 0. 운영 어댑터의 공개 조회 1건이
  `search_notice_dismissed strict=1` 뒤 `outcome=success train_count=8`로 끝나고 닫지 못한 팝업 기록이 정리됨.
  웹은 1.4.1 번들 제공. `railwait status`는 이미지가 서명 패키지와 달라 healthy=false로 표시(예상)
- [x] 로컬 패키지 설치 업데이트(CLI): `railwait update --package --trust-key` 계획·적용, 서명 manifest·공개키 바인딩,
  관리 서비스 경로 거부, 더 높은 버전·동일 DB revision·설정 schema·저장소 이미지·서비스 구성 조건, gate 전 이미지
  load, 새 서비스 확인 직전 보존 패키지 교체와 실패 시 복원, 교체 전 작업 기록에 이전 패키지 위치 기록,
  `status --job`의 CLI 작업 기록 조회, 터미널 끊김 무시·SIGTERM 취소, 계획 단계 패키지 공간 검사, dry-run 공개키 표시.
  독립 리뷰(높음 0건) 지적을 반영하고 Go 회귀 10건 추가. 사본 공개키 검사를 끈 변이에서 회귀가 실패하는 것 확인.
  gofmt·go vet·race 전체와 6개 OS/CPU vet·빌드 통과
- [x] Windows 실기기에서 백신·색인 프로그램이 보존 패키지 폴더를 잡고 있을 때의 폴더 교체 확인(11월 18일, Windows 원격 Codex, Defender
  실시간 보호 기본 상태). 실제 설치가 아닌 `%TEMP%`의 같은 이름 패키지에 별도 프로세스가 handle을 잡은 채 원본 함수를 호출했다.
  보존 패키지 안 파일이 열려 있으면 공유 모드(RWD·RW·R)와 관계없이 첫 rename이 errno 5로 거부되고 보존 패키지·staged는 제자리,
  staged 안 파일이면 두 번째 rename 거부 뒤 되돌리기 성공. 폴더 자체 handle은 막지 않고 다른 프로세스의 작업 폴더면 errno 32.
  복원·커밋 뒤 정리는 RW 열기에 errno 32로 실패하지만 이전 패키지는 `.local-package-previous-<job>`에 남고 안내도 정확했다. 방금 쓴
  2×32MiB 패키지 교체·정리 20회는 실패 0. 가짜 runner로 돌린 `Update`에서는 교체 거부가 새 서비스 교체 뒤 `recovery_required`로
  이어지고 작업 기록이 만들어지지 않은 previous 폴더를 가리키는 것을 확인해 v1.4.2에서 재시도와 기록 수정을 넣음
- [x] `apps/api/.dockerignore`의 `__pycache__/`·`*.pyc`가 빌드 컨텍스트 루트에만 적용돼 작업 트리에서 빌드한 API·KORAIL
  어댑터 이미지에 오래된 bytecode(`__pycache__` 25개)가 섞이던 문제를 `**/` 패턴으로 수정. 하위 `__pycache__`가 있는
  작업 트리에서 다시 빌드한 두 이미지에 `__pycache__` 0개, 깨끗한 커밋 빌드(정식 1.4.1 이미지)와 레이어·실행 설정 동일 확인
- [x] 임시 적용을 정식 경로로 대체(11월 18일): 커밋 `b653546`의 깨끗한 worktree에서 API·KORAIL 어댑터·웹 이미지를
  빌드하고(작업 트리의 `__pycache__`가 섞인 핫픽스 이미지와 달리 소스만 포함, Chrome·Playwright·pydoll 버전 동일),
  일회성 키로 서명한 1.4.1 로컬 패키지(`source_dirty: false`)를 생성. 12:21쯤 핫픽스 기록의 되돌리기 절차로 기록된
  1.4.0 이미지를 띄워 `railwait status` healthy를 맞춘 뒤 12:23~12:24 KST에 `railwait update --package --trust-key`로
  적용(작업 `c0d80a9e7b616aff9e5a2df305b5d4dc` succeeded). 설치 기록·보존 패키지 1.4.1, 새 CLI와 기존 관리 서비스 CLI
  모두 healthy, 장기 서비스 12개 healthy·migration/log-init 종료 0, PostgreSQL·Redis 유지, 공개 조회
  `strict=1 fallback=0` → `outcome=success train_count=8`, 웹 1.4.1, 앱 로그 오류 0, 닫지 못한 팝업 기록 없음,
  관리 서비스 catalog 1.4.1. 설치 폴더의 핫픽스 기록·스크립트와 핫픽스 이미지 3개 정리, 1.4.0 이미지·암호화 백업 보존
- [ ] 예약 문맥의 늦은 공지 자연 발생 확인. 실예약·결제로 대체하지 않음

## 2026년 11월 11일 공지 창 완화 인식·닫지 못한 팝업 구조 관측 (v1.3.2)

- [x] 공지 창 완화 인식: 기존 검증이 실패하면 입력 요소가 없는 aria-modal/native dialog 중 닫기 문구
  (창닫기·닫기·close·X) 단추가 정확히 1개인 창을 그 단추로 닫고, 대화형 컨트롤이 전혀 없는 단일 모달에만
  Esc를 한 번 보내 페이지 자신의 닫기(native dialog는 close() 직접 호출)를 화면에서 확인한 뒤 다음 동작을
  진행. 닫기 단추 2개 이상·입력 혼재·숨겨진 닫기·Esc 무응답은 fail-closed. 실제 Chromium 회귀 10종 신규
  (닫기 단추 클릭·제외 버튼 미클릭·마킹 셀렉터·겹친 폴백·혼합 순서·복수 닫기 차단·숨긴 닫기 차단·
  native dialog close·페이지 Esc 처리·Esc 무응답 persisted·report sink 전파)
- [x] 닫지 못한 창 구조 관측 배선: dismiss 실패 보고 → adapter(KORAIL_NOTICE_OBSERVATION_REDIS_URL,
  Compose 기본값 redis://redis:6379/0, .env로 덮어씀) → Redis key(TTL 48시간, 원문·링크·쿠키 제외,
  구조 요약 200자/API 상한 400자) → API 요약 unresolved_notice+제약 → 설정 닫지 못한 팝업 카드
  (단계·닫기 시도 방법·시도 횟수·관측 시각). OpenAPI 스키마 80개·길이 93,254·SHA-256
  a04ffb74…088abbe로 갱신(2건), 웹 계약은 stage/attempts/shape 실패 시 누락(fail-closed)이며
  하픈·공백 치환 보존과 제어문자 제거 회귀 포함
- [x] 정책 반영: 완화 단계의 Esc/close()는 확인된 닫기 버튼 클릭보다 넓은 공식 화면 조작임을
  POLICY_AND_SAFETY에 명시하고, 원문 미저장·48시간 만료 경계와 기본 Redis 계정 사용 이유(전용 ACL
  대신 단순함 우선)를 OPERATIONS에 기록
- [x] pytest 병렬화: make verify-api(CI web-journey 동일 호출)에 -n auto --dist loadfile 적용,
  pytest-xdist 의존성·uv.lock 반영. 로컬 12워커 첫 실행에서 신규 생성자 파라미터·셸 표면 가드
  11건 실패 → 가드·fake 갱신 후 해당 파일군 통과, 전체 재실행 결과를 아래에 기록
- [ ] 로컬 experimental-rail 전체 재빌드·재생성 후 확인: 설정 로그·진행 상태에 닫지 못한 팝업 카드
  없음(관측 없는 정상 상태), 새 대기 화면에서 공지 존재 시 조회 성공과 어댑터
  event=search_notice_dismissed strict=N fallback=M 로그, Redis 관측 key 미생성 확인
- [ ] Oracle 배포(사용자 승인 시) 후 같은 확인과 어댑터 환경변수 반영 확인

## 2026년 11월 10일 작업 처리 heartbeat와 설문형 공지 인식 (v1.3.1)

- [x] `작업 처리`·`일정 실행` 확인 불가 고정 제거: worker는 태스크 전후, beat는 tick마다 Redis key(TTL 120초)에
  heartbeat를 남기고 API 요약이 이를 읽어 정상/지연/확인 불가로 표시. 기록 실패가 처리를 멈추지 않고 조회 실패는
  확인 불가로 fail-closed. `test_heartbeat.py` 9건·`test_operations.py` 회귀 갱신·웹 계약/대시보드 테스트 포함
  API·웹 전체 통과, 타입검사 통과
- [x] 설문형 공지(`설문 참여하기`+`창닫기`+`1일간 그만보기`) 인식 최소 완화와 실측 Chromium 회귀: 닫기만 클릭하고
  CTA는 미클릭, 체크박스 없는 2버튼 창은 계속 거부. adapter 컨테이너에서 실제 코레일 DOM 캡처로 원인 확인
  (INCIDENTS 11월 10일 항목)
- [x] 전체 pytest 회귀 정비: 1.2.22의 `humanize` 전달(`e1e8d00`)에서 갱신하지 않아 `TypeError`로 실패하던
  `test_korail_reserve_once.py` fake의 `type_text` 시그니처를 `click`과 같은 `**_kwargs` 허용으로 수정(8건),
  heartbeat 스키마 추가로 바뀐 OpenAPI 계약 지문을 길이 92,353·SHA-256 `b74e829c…207af`로 갱신(2건). 세 파일
  182건 통과 뒤 전체 재실행에서 5,510건 통과·5건 스킵·실패 0(11월 10일 23:41~11월 11일 00:01). 중간 실행 하나에서
  `test_korail_browser_automation`의 `drain_pending_calls` busy-loop이 풀슈트 타이밍에 정체되는 것을 관찰했으나
  단독 99건 통과와 최종 전체 재실행 통과로 재현되지 않음
- [x] v1.3.1 로컬 `experimental-rail` 프로필 전체 재빌드·재생성(22:23) 뒤 `로그·진행 상태`에서 `작업 처리`·
  `일정 실행`이 heartbeat 기준으로 `정상`과 기록 시각을 표시하고 좌석 관측·예약·상태 변경·알림 집계가 `최신`으로
  전환됨을 확인. 재생성 1분 안에 Redis heartbeat key 2개가 TTL 120으로 갱신되는 것도 확인. 같은 화면 실조작으로
  대전→서울 공식 조회가 설문형 공지를 `search_notice_dismissed count=1`로 닫고 열차 7편·좌석 14개를 반환,
  228편 일반실 `자동 예매` 등록 뒤 6초 만에 `PAYMENT_REQUIRED`·`confirmed_payment_required` 완료, 결제 없이
  22:46에 결제보류 자동 만료 뒤 `WATCHING` 복구까지 확인. 서비스 12개 healthy·migration 종료 0
- [x] Oracle 배포(11월 11일 00:25~00:37 KST): 커밋 `3ad7d6b` push 뒤 서버 checkout을 fast-forward하고
  `ops.sh experimental`로 프로필 전체 재빌드·재생성. 12개 healthy·migration 종료 0·`/healthz` 200·Redis
  heartbeat key 2개 TTL 갱신·API에 heartbeat 모듈 설치 확인. 배포 전 stash·patch·HEAD archive·`.env`·DB dump를
  `~/deploy-snapshots/20261110T152518Z`에 보존하고 이전 이미지에 `before-1.3.1-20261111` 태그. KORAIL은 11월 3일과
  같은 보호 정지(세대 4) 유지·재생성 직후 새 로그인 제출 없음, SRT는 `authenticated` 갱신

## 구현됨

- [x] 알림 채널 헬스 읽기 전용 점검 `scripts/ops-notification-channel-health.sh`: DB에서 채널별 최근 24시간
  발송 실패 건수·마지막 오류 분류·마지막 실패 시각(KST)을 나열하고, 활성 채널의 누적 실패 50건 초과 또는
  재시도로 회복되지 않는 오류 분류(VAPID 인증 등) 5건 이상 반복을 WARN으로 표시한다. DB 쓰기·실발송이 없고
  WARN에서도 종료 코드 0이며 임계값은 `NOTIFY_FAIL_WARN_COUNT`·`NOTIFY_PERSIST_WARN_COUNT`·
  `NOTIFY_FAIL_WINDOW_HOURS`로 조정한다
- [x] API 전체 pytest를 검증 전용 컨테이너 러너로 실행(`make verify-api-container`): `apps/api/Dockerfile.test`가
  `test`·`browser` extra와 `uv.lock`이 잠근 Playwright Chromium을 이미지에 넣어 호스트 의존 0으로 전체 스위트를 돌리고,
  네트워크 없이 띄워 철도 실계정에 접촉하지 않는다. 운영 이미지 레이어는 그대로이며 ruff·mypy는 호스트
  `make verify-api` 경로 유지. 호스트 uv pytest는 Chromium 미설치 호스트에서 브라우저 테스트군을 검증하지 못하므로
  부분 검증으로 취급한다
- [x] 모바일·데스크톱 반응형 웹과 PWA
- [x] 모든 화면 푸터의 릴리스 버전·업데이트 날짜(요일) 표시와 저장소 `CHANGELOG.md` 맨 위 항목 일치 회귀
- [x] 가상 키보드 가용 높이를 반영하는 모바일·터치 태블릿 전용 역 선택 화면
- [x] 실제 modal의 중첩 안전한 문서 스크롤 잠금과 원래 위치 복원
- [x] 새 대기의 ‘가는 날’ 달력에서 낮은 데스크톱 창으로 마지막 주까지 스크롤해 날짜 선택, 320px에서 날짜 버튼 44px 확보, 닫은 뒤 초점 복귀 확인 (#4)
- [x] 접속 중 알림센터가 페이지 스크롤과 현재 작업을 막지 않는 비차단 동작
- [x] 모바일 상단 종 버튼의 canonical 실시간 알림센터 열기·닫기, 건수 배지·빈 상태·접근성 상태 계약
- [x] 단일 관리자 등록·로그인·세션 관리
- [x] KTX·SRT 여정 검색과 좌석 등급 표시
- [x] KORAIL 표시명·역 코드와 TAGO 조회 identity 전수 대조, `울산(통도사)`·`진부(오대산)` 이름 대응, 역 목록에서만 빠진 `평택지제=NATH30536/0553`·`군위=NAT023073/0548` 실조회 보정, 충돌 거절과 cache v4 무효화 회귀
- [x] KORAIL 순수 입석을 `입석만 가능`으로 보존하고 입석+좌석·매진과 구분하며, 공식 인계·취소 좌석 감시는 허용하되 좌석 발견·자동 예매에서는 제외하는 전체 계약
- [x] SRT 역 query-code roster의 정규화 충돌 거절과 시간표 fallback·예약 미호출 fail-closed 처리
- [x] TAGO 응답 envelope·pagination·row 타입 검증과 malformed page 미캐시·fail-closed 처리
- [x] TAGO 검증 raw 시간표 행의 provider·KST 시각·범위·운임·unknown 좌석 순수 projection 기능 owner 분리
- [x] 새벽 `00:00–09:00`·저녁 `18:00–00:00` 시간 프리셋과 서비스 날짜 종료 경계 구분
- [x] 새 대기 가는 날·출발 시간 범위의 KST 시각 기준 기본값(오늘은 다음 30분 경계부터 6시간·자정 상한, 23시 이후는 내일 12:00–18:00)과 시각별 경계 회귀
- [x] 새 대기 상단 3단계 진행 표시의 wizard 카드 중앙 정렬과 1440·768·320px·200% 확대 반응형 회귀
- [x] 일반실·특실별 대기 등록과 취소
- [x] 홈의 감시·좌석 발견·결제 필요·인증 필요 상태
- [x] pause·resume·cancel·정책 변경과 교차한 이전 목록 응답 폐기, mutation 후 canonical 재조회와 삭제 tombstone
- [x] 홈 대기 취소와 예약 claim의 row-lock 직렬화, 관찰 중 취소 fence와 예매·결제 시작 뒤 409·공식 확인 보존
- [x] 대기 후보에 시간표의 실제 열차 종류를 보존하고 `GET /watches`로 전달해 홈에서 열차번호와 함께 표시
- [x] 공식 예약 결과에서 확인한 호차·좌석번호를 예약 시도에 보존하고 결제 필요 카드·실시간 알림에만 fail-closed 표시(KORAIL은 예약 성공 `reservation.jrny_infos`의 단일 여정·단일 좌석만 허용하고 검색 입력·전체 본문 추출 금지)
- [x] 같은 가용성 구간의 자동 예매 1회 DB fence와 판매 불가→재가용 관측 뒤에만 여는 다음 에피소드
- [x] 예약 목록 부재와 공식 결제기한 경과 뒤 감시 복귀, 무승인 자동 재예매 차단, 해당 보류에 대한 새 승인을
  API·웹 회귀 테스트로 확인. 이전 보류의 확인과 같은 확인의 중복 제출도 검증. 격리 Compose 브라우저 시나리오 통과
- [x] 공식 1.5.3 게시와 8080 운영 적용. 서명 워크플로 30개 작업 통과, 앱과 관리 서비스가 1.5.3,
  장기 서비스 12개 healthy와 일회성 작업 2개 종료 코드 0 확인
- [x] 8080의 1.5.3 업데이트 뒤 `dedicated_auto` 검증. 기존 볼륨으로 시작 21초 뒤 인증됐고 이후 5분간 좌석 조회
  135건 모두 성공. 다음 주기 인증 확인 성공, 01:30까지 로그인 재제출 기록 없음
- [x] 8080의 기존 미결제 종료 대기에서 새 공식 좌석 관측과 예매 시도 수 유지 확인. 동일한 과거 공식 좌석 관측으로
  1.5.2의 재예매 허용과 1.5.3의 승인 전 차단을 읽기 전용으로 대조. 자동 예매가 켜진 조건은 격리 worker 테스트에서
  먼저 확인. 운영 배포 직후에는 자동 예매가 꺼진 상태에서 기존 대기와 관측 기록을 확인
- [x] 11월 20일 01:47 KORAIL 자동 예매를 켠 8080에서 공식 확인에 따른 결제 대기 2건의 감시 복귀 확인. 기존 만료
  건까지 3건에서 01:52까지 공식 좌석 관측 98건, 신규 예매·사용자 승인 0건. 기록된 공식 `LIMITED`에서도 승인 전
  차단 확인. `dedicated_auto` 세션 유지와 첫 5분 KORAIL 좌석 조회 127건 성공
- [ ] 자동 예매를 켠 운영 관찰 구간에는 만료 대기의 새 `AVAILABLE`·`LIMITED`가 없었음. 새 가용 전이는 격리
  worker 테스트에서 확인
- [x] 결제보류 종료 뒤 사용자 확인으로 공식 좌석을 즉시 다시 관측하고, 새 행동 가능 관측에서만 한 번 여는 자동 예매 재시작 계약
- [x] 1.5.5 검증: 화면과 정책 판정에서 저장된 `authenticated` 이력보다 운영사 보호 대기를 우선합니다. 당시 설정의
  계정 카드 상단은 보호 대기와 로그인 확인 보류를 배지 하나로 표시했습니다. 새 대기 화면은 자동 예매를 막고
  알림만 받는 정책으로 제한합니다. 현재 계정 세대의 신선한 공식 세션을 서버가 확인해 보호를 해제해야 이 제한을
  풉니다. 로컬 재사용 가능 표시만으로는 해제하지 않습니다. 보호를 관측한 뒤 상태 조회에 실패하면 마지막 보호
  상태를 유지합니다. 새 대기 화면은 진입할 때와 열린 동안 서버 상태를 읽습니다. 탭을 숨기면 조회를 멈추고 돌아오면
  즉시 확인합니다. `shared/lib/providerProtection.ts`의 공통 판정을 쓰는 등록 가드(`registrationPolicyForProtection`)는
  보호 중 처음 등록할 때와 좌석 근거를 갱신해 다시 제출할 때 모두 `notify_only`를 보냅니다. 서버의 예약
  게이트(t_0f1b1e08)는 보호 정지가 유효하면 `notify_only` 등록 요청도 409로 거부합니다.

  화면 문구 참고(`060b6f9` 소스 기준, 1.5.5 배포 검증과 별도): 보호 정지 중에는 연결된 계정의 카드 상단에
  `로그인 확인 보류`, 아래 `서버 로그인`에 `운영사 보호 대기`가 표시됩니다. 보호 해제를 확인하지 못하면
  상단은 그대로 두고 아래에 `보호 해제 미확인`을 표시합니다. 로그인 확인을 보류하지 않을 때는
  `재사용 가능`과 `자동 로그인 대기: 약 5분 남음`이 함께 표시될 수 있습니다. 대기 시간은 재시도 일정이 아닙니다.
- [x] 불확실·좌석 미확보 결과의 자동 반복 차단과 공식 확인·감시 복귀 외부 알림
- [x] 결제 필요 상태의 bounded 공식 내역 재확인, 확정 결제 완료의 `COMPLETED` 전이·결제 안내 종료와 완료 알림의 과거 결제기한 제거, stale `payment_required` 화면의 `confirmed_paid` 긴급 결제 CTA 억제
- [x] SRT의 유일 exact paid 예약과 KORAIL 동일 세션의 유일 발권 승차권 결제완료 계약: KORAIL은 persisted 호차·좌석 exact 일치를 필수로 하고 무좌석 기존 시도·중복·malformed를 fail-closed
- [x] 화면 갱신 초 설정 제거, 중요 SSE·Push·수동 갱신 즉시 반영, 반복 `watch.seat_observed` 무효화의 고정 5초 합치기, 전역 좌석 관측 1~600초 저장 계약
- [x] 좌석 관측 1초 목표 하한과 실제 provider I/O가 worker·단일 실행 gate·cache·backoff·cooldown에 따라 늦어질 수 있는 비보장 계약
- [x] 홈의 다음 좌석 관측 목표와 내부 실행 claim 분리, 실제 관측 중 상태의 명시적 표시
- [x] 운행·예매 projection 유무·freshness와 독립된 활성 오류·cooldown·30초 초과 지연 판정, 정상 관측 숨김, 비활성 경고 제거와 종단 사실 보존, 홈 최근 확인 초 단위 표시
- [x] 최근 진행 기록에서 반복 정상 좌석 관측을 제외하고 조회 오류·확인 불가·자료 만료, 인증·보호 상태와 상태 전이·예매·알림·결제보류 종료·결제완료 활동을 최신 20건으로 표시하며 전체 관측 집계는 유지
- [x] hidden 탭의 SSE별 snapshot 투영 생략과 갱신 요청 단일 pending 접기, 결제기한·철도계정 polling 중단·복귀 즉시 갱신
- [x] 홈·새 대기·설정의 live 목록과 내 예약 전체 이력 분리, 24시간 종단 전이 복구 창과 오래된 일반 만료 이력 제외, 최신 미해소 `UNKNOWN`·보호 수동 확인과 `exhausted_unresolved` 보존, `confirmed_paid`·`confirmed_absent` 해소 이력 제외
- [x] 성공한 canonical live 응답에서 사라진 이전 watch subject의 sticky 알림만 현재 세션에서 정리하며 종단 결과를 추정하거나 사용자 dismissal ledger에 기록하지 않는 계약
- [x] 브라우저 푸시·Telegram·Discord·Webhook 설정 화면
- [x] 브라우저·설치 PWA별 Web Push 구독 저장과 모든 활성 기기 동시 발송, 현재 기기 연결·해제 계약
- [x] 설정 화면 밖 전역 OS 알림 연결 CTA와 직접 사용자 행동 권한 요청, 명시적 기기 해제 뒤 재안내 억제
- [x] 만료된 Web Push 구독만 비활성화하고 다른 활성 기기의 발송을 유지하는 실패 격리
- [x] Web Push의 접속 중 상태 갱신 힌트와 알림 클릭 시 PWA focus·navigate 뒤 visible 재확인·`openWindow` 복구 계약
- [x] PWA 온라인 navigation의 현재 문서 우선·오프라인 shell fallback, 이전 해시 asset 404와 navigation preload 계약
- [x] 중요 상태·시험 Web Push의 높은 전달 우선순위와 진동 힌트, `reserving` 긴급 갱신 계약
- [x] Discord 웹훅 채널 선택 멘션 대상: `<@id>` 멘션 prepend와 `allowed_mentions` 1인 제한, 멘션 ID는 17~20자리 ASCII 숫자·uint64 최대값 이하만 저장, 저장 시 잘못된 ID 거부, 저장된 잘못된 값은 평문 강등, 미설정 시 와이어 형식 무변경, 웹훅 `wait=true`와 응답 메시지 ID로 저장 확인 후 미확인 시 실패 기록
- [x] 시간 민감 상태(공식 예약대기(`official_waitlist`)·좌석 발견·예매 진행·결제 필요·인증 필요) 알림의 채널 전달 실패 시 다른 활성 채널로의 멱등 즉시 폴백 큐잉, 같은 전이 그룹핑, 폴백 사본 재전파 금지, 백오프 원본은 중복 사본 대신 재스케줄, 전달 가능 원본이 있으면 폴백 생략, 다른 워커와의 dedupe 경합은 세이브포인트로 배치 세션 보존, 채널 전송은 독립 동시 진행, 실패 사유는 outbox `last_error`만 기록
- [x] 상태 전이 알림의 실제 후보 열차·운행일·출도착시각·좌석등급·인원과 예약 단계 구조화, 근거 없는 후보 추정 금지
- [x] Android·Apple 공통 foreground 8초 상단 간략 알림과 비차단 접힘·펼침 동작
- [x] 접힌 실시간 알림센터의 벨·건수·짧은 peek만 유지하고 상세 group·`AppToast` DOM은 펼칠 때만 마운트하는 성능 경계
- [x] foreground 미리보기 X와 카드·그룹 닫기의 실제 알림 제거, 같은 origin 재접속의 동일·과거 sticky revision 억제와 새 revision 허용, 동일 시각·같은 lifecycle의 visible 진단 revision 교체와 닫힌 알림 미복원
- [x] 재접속 시 canonical 예매 진행·결제·인증 상태 복원과 진행 카드의 결과 revision 전 유지
- [x] terminal SSE 유실과 동일 `WATCHING` 상태에서도 완료된 canonical attempt로 진행 카드를 결과로 교체하고, 신규 SSE는 outbox tail에서 시작하는 복구 계약
- [x] SSE 진행 시각과 미래 REST 관측·다른 attempt 혼합 방지, 역순 단계 fail-closed 처리
- [x] 실제 좌석 감지→예매 시작 시각만 사용하는 대기시간과 감지시각 누락 시 합성 0초 금지, 공식 확인 재투영 뒤에도 provider 단계 시각 보존·이전 단계 대비·전체 처리시간 회고 표시
- [x] KORAIL 실제 브라우저 단계의 인증된 NDJSON 진행 스트림, 단계별 durable outbox·누적 SSE 갱신, 최종 결과 우선과 stream 불확실 종료의 무재전송·`UNKNOWN` 처리
- [x] KORAIL 예약 click 성공 뒤에만 요청 완료 단계를 기록하고, 비밀값 없는 stream terminal·공식 확인 결과 로그로 불확실 분기를 사후 구분
- [x] 예매 시도의 provider 원문 reason을 API·SSE·DB에서 제외하고 닫힌 `result_reason_code`와 공식 확인 outcome·시각, 재확인 횟수·다음 시각을 REST와 `watch.reservation_result`·`watch.reservation_reconciled`에 동일하게 노출하며, 재확인 SSE의 적용 후 outcome·결제 가능성·유효 기한과 exact attempt 단계·좌석을 다른 attempt 혼합 없이 보존하고 watch/aggregate/등록 후보 identity가 맞지 않으면 UI에서 fail-closed
- [x] 공식 확인 `INCONCLUSIVE`를 조회 불가·계정 맥락 불일치·대상 기록 모호·근거 부족·과거 미분류의 닫힌 진단으로 DB·REST·SSE·알림·운영 요약에 보존하고, main/sidecar의 같은 `request_id`에 phase·재확인 회차를 비밀값 없이 구조화하며 같은 outcome·관측 시각의 진단 변경도 visible 알림의 새 UI revision으로 반영하고 닫힌 알림은 재개방하지 않음
- [x] 2026년 8월 13일 KORAIL 86편 운영 사례에서 `reservation_requested` 뒤 terminal source 불가와 최초·후속 공식 확인 6회가 모두 `INCONCLUSIVE`임을 DB·outbox·sidecar 로그로 확인하고, `UNKNOWN`·수동 확인·감시 복귀·무재시도와 결제 근거 없음으로 판정
- [x] 2026년 8월 15일 KORAIL 223편 특실 운영 사례에서 공식 `LIMITED` 관측이 여러 구간 정상 갱신됐지만 최초 click 뒤 progress/terminal 불일치로 `UNKNOWN`, 공식 확인 6회 `INCONCLUSIVE`가 되어 후속 재가용에도 추가 attempt가 없었고 확인 전용 좌석 상관 근거가 없는 과거 행이라 직접 결제완료 대상이 아님을 DB·로그·시간표 snapshot으로 확인
- [x] KORAIL 예약 terminal·공식 확인의 transient 로그인 경로에서 공통 session 인증 정책을 사용하고, 공식 probe 불확실성 뒤 정확한 인증 header 양성만 허용하며 bounded backoff 읽기 중 추가 예약 동작 금지, 공식 비인증 응답+header 부재의 인증 필요 판정, 보호·호출 제한의 `provider_blocked` 분류와 click 후 source 불가의 `UNKNOWN / provider_unavailable` 원인 구분을 보존
- [x] KORAIL 예약 actor가 외부 callback 유무와 관계없이 내부 진행 시각·click 사실을 누적하고 source 불가 terminal에 검증된 내부 stage를 보존하며, 예약·공식 확인의 임시 `request_id`로 main·sidecar terminal을 비밀값 없이 연결하고 비인증+invalid body는 validation보다 `401/unauthorized`로 우선 분류
- [x] 2026년 8월 16일 Oracle KORAIL 67편 사례에서 공식 시간표 12건 조회 성공과 예약 뒤 `session_keepalive`·공식 확인 실패를 분리하고, `last_used_at` 연장·무probe fast path·불확실 session 미폐기의 false `READY` 재사용 결함을 확인한 뒤 scheduler와 `experimental-rail`을 queue 0에서 정상 정지하며 DB·volume을 보존
- [ ] 실제 KORAIL 자연 재발에서 transient 로그인 경로의 공통 인증 판정과 내부 stage·진행 시각 보존을 확인하되 외부 장애를 인위적으로 반복 유도하지 않음
- [x] `UNKNOWN`의 최초 공식 확인 뒤 최소 30초 reconciliation에서도 대상 부재를 확인하고 새 공식 `AVAILABLE`·`LIMITED` 관측 뒤 단 한 번만 복구하는 DB episode fence
- [x] `UNKNOWN` 재확인의 `confirmed_absent`·`exhausted_unresolved` 영속 해소 상태, 세 번째 `INCONCLUSIVE`부터의 정확한 공식 예약 상태 사용자 확인, watch 전체 미해소 `UNKNOWN`·exact 결제 근거의 후보 간 우회 차단, 유일한 원본 attempt의 후보 context와 승인 뒤 새 공식 `AVAILABLE`·`LIMITED`에서만 실행되는 child lineage 1회 수동 복구, 계정 generation·경합·child `UNKNOWN` 재귀 차단, `reservation_requested` 전 인증 실패만의 `auth:` episode와 그 단계 뒤 인증·보호 신호의 `UNKNOWN` 보존·동일 generation read-only 복구·새 reserve 0건, watch 삭제 경합에서도 provider-global 계정 gate 영속, late exact paid의 절대 fence와 보존 상태의 `watch.reservation_reconciled` 전용 갱신·완료 알림 억제, 출발 직전 최종 차단 계약
- [x] 2026년 8월 13일 240편 운영 사례에서 새 배포 뒤 복구 episode 1회만 실행, `action_required/official_action_required + NOT_FOUND` 구조화 로그와 3차 시도 차단 확인
- [x] KORAIL `official_action_required` 대화상자의 공식 번들 기반 닫힌 유형 fixture, 기본 허용 목록의 정확한 단일 `확인`과 명시적 운영 동의가 필요한 공식 구조 단일 `확인`·정확한 예약 `이용안내/네`·지연승낙 `네`의 예매 전후 단계·유형별 1회 처리와 최신 화면 재판정, 비활성 버튼·기존예약 선택·다중·구조불명 대화상자 무클릭 및 비밀값 없는 유형 로그
- [x] KORAIL 공식 안내 조치를 `delay_consent_required`·`existing_reservation_action_required`·`provider_notice_action_required`로 분리해 provider-neutral attempt/API에 보존하고, 유형별 사용자 안내와 알 수 없는 코드의 수동 확인 fail-closed 처리
- [x] 예매 진행 카드의 확인된 단계만 실시간 표시, progressed 이벤트의 전체 대기 재조회 생략, 활성 spinner 반복과 reduced-motion 정지
- [x] provider·알림 worker 중단과 독립된 전용 maintenance stale recovery, 표준 수동 확인 result, 새로고침·동일 상태 갱신의 누적 단계·실제 후보·만료 상태 복원, terminal 이후 늦은 progress 차단
- [x] 단일 `rail` provider 작업이 멈춰도 30초마다 `maintenance` 큐에서 실행되는 DB 전용 watch 만료 sweep과 기존 rail due sweep 시작 단계의 만료 fast path를 함께 유지하는 구현·로컬 회귀 검증
- [x] SRT 단발 예약 직후 승객 수만큼의 완전한 호차·좌석 식별이 없으면 `PAYMENT_REQUIRED` 소유권을 주장하지 않고 `UNKNOWN / provider_response_invalid`로 닫는 fail-closed 구현·로컬 회귀 검증
- [x] SRT `PAYMENT_FOLLOW_UP`에서 저장 좌석 전체 집합과 공식 기록 좌석 전체 집합이 정확히 일치할 때만 paid·unpaid 양성 결과를 허용하고 누락·추가·불일치를 `INCONCLUSIVE`로 강등하는 구현·로컬 회귀 검증
- [x] 결제기한 없는 `PAYMENT_REQUIRED`에 기한을 합성하지 않고 최대 6회 bounded read-only 재확인을 수행하며 과거 count 3 행을 남은 횟수부터 재개하는 구현·로컬 회귀 검증
- [x] 결제보류 후속 재확인 간격 표를 30초/30초/2분/5분/10분에서 30초/30초/2분/3분/5분으로 재조정(읽기 6회 총량 유지). 실측 결제기한이 완료 후 약 10분인데 초기 3회 조회가 소진된 뒤 5분·10분 공백으로 결제완료 관측이 기한까지 지연된(22:32 완료→22:42 paid) 체감 지연 개선. due 절 SQL 폴백 사다리와 표를 동기화하는 회귀 테스트 추가·로컬 검증
- [x] iOS·iPadOS 홈 화면 PWA의 사용자 행동 안에서 시작하는 Web Push 권한 요청 계약
- [x] 일반·마스커블·Apple Touch·브라우저 탭 16·32px favicon·알림 배지 아이콘 자산 분리
- [x] 예매 단계와 결제·예약 확인 단계를 구분한 KORAIL·SRT 고정 HTTPS 새 창 인계
- [x] 앱 버전 기록이 없으면 닫히는 코레일+ `booking`·`ticket`, SRT `main`·`ticket` 경로별 기능 플래그와 미검증 스킴 금지
- [x] Android intent 미연결 시 PWA를 교체하지 않고 외부 Custom Tab에서 고정 HTTPS fallback을 여는 사용자 클릭 계약
- [x] 별도 APK 없이 PWA Web Push와 접속 중 `실시간 알림`만 사용하는 모바일 알림 범위
- [x] PostgreSQL·Redis·Celery·FastAPI 기반 백엔드
- [x] Docker Compose 실행과 health check
- [x] `.env.example` 기반 KORAIL·SRT 좌석 조회·감시 기본 활성화, 예약 gate 분리, 300초 호출 제한·60초 보호 cooldown과 숫자형 설정 범위 문서화
- [x] SRT 공식 접속 대기 진입·통과와 caller timeout 뒤 provider 종료를 구분하고, KORAIL 실제 조회 시작·성공·보호·호출 제한·source 실패를 분류하는 secret-free 구조화 로그
- [x] SRT·KORAIL 읽기 조회의 gate 포함 내부 deadline, caller가 사라진 미시작 작업 폐기, deadline 비-cooldown 분류와 request/provider-call UUID correlation 회귀 및 experimental profile 재빌드·healthy 재생성
- [x] notification worker의 `httpx`·`httpcore` 원시 URL 로그를 파일·container console에서 차단하고 애플리케이션 소유의 닫힌 전달 결과 로그만 유지
- [ ] 2026년 8월 9~14일 notification 로그에 노출됐을 수 있는 Telegram·Discord·일반 webhook 자격정보 회전과 로컬·Docker·외부 수집기·백업 사본 정리
- [x] SRT sidecar 읽기 호출의 인증 사전 등록·tri-state terminal 확인, status 장애 fail-closed 재시도와 취소 중 execution lease 조기 해제 방지 회귀
- [x] SRT read-only call-status polling을 300초 deadline으로 제한하고 미확정이면 secret-free 사건 기록·client 전체 요청 fence·task 실패로 닫아 단일 rail worker의 무기한 점유를 막는 구현·로컬 회귀 검증
- [x] 2026년 8월 13일 KORAIL 정기점검 중 `source_unavailable` 관측을 좌석 발견으로 오인하지 않고 01:30~02:17 KST 신규 예약 시도 0건으로 닫은 fail-closed 운영 확인
- [x] KORAIL `rejectservice_job.html`·서비스 중단 HTML을 내부 전용 상태로 분류하고 Pydoll·Playwright·HTTP replay, 서로 다른 queued query·이전 좌석 cache와 API Redis hold까지 provider-wide cooldown으로 차단하는 fixture·경쟁조건 회귀 및 experimental profile 재배포
- [ ] KORAIL 점검 종료와 기존 cooldown 해제 뒤 읽기 조회 1회에서 fresh `official_provider` 관측·성공 lifecycle·신규 예약 시도 0건 확인
- [x] KORAIL Chromium 이미지의 `linux/amd64`·`linux/arm64`별 Chrome 패키지 선택과 미지원 아키텍처 fail-fast 빌드 계약
- [x] OCI ARM64 네이티브 환경의 KORAIL Chromium 이미지 빌드와 외부 요청 없는 151개 fixture 검증
- [x] OCI ARM64 첫 전체 배포의 전체 이미지 빌드·migration 성공과 seccomp 사용자 네임스페이스 거부에 따른 adapter readiness 실패 확인
- [x] Linux Bash 운영 진입점, 무파괴 stop·복구·profile·복원 계약 테스트와 WSL2 Ubuntu 전체 프로필 재빌드·재생성·health 확인
- [x] production Alpine backup 이미지에서 BusyBox 호환 복원 임시 파일 생성과 일회용 PostgreSQL 16·age 암호화 backup/restore 실제 round-trip 자동 검증
- [ ] 이전 schema 백업을 복원할 때 dump에 없는 더 최신 객체가 남지 않도록 빈 데이터베이스·schema 재생성 경계와 회귀 검증 추가
- [ ] Windows PowerShell 복원 경로를 Linux와 같은 복호화·경로·동시 실행 사전검사, 단계적 drain, 실패 시 자동 재시작 계약으로 정렬
- [ ] OCI 운영 서버의 제한적 `umask`에서도 Git 갱신 파일을 비루트 컨테이너가 읽도록 배포 전 tracked 권한 자동 정규화
- [x] API 검증 진입점의 Python 3.12·고정 lock·test/browser 의존성 고정과 Make·Bash·PowerShell 품질 gate 일치
- [x] Windows PowerShell 5.1 호환 필수 비밀값 생성 절차에서 다섯 값의 이름·고유성·48바이트 길이 검증
- [x] Web Push VAPID 키 관리(생성·보존·교체): 시크릿 재생성(재설치·복구·회전) 시 전 구독 무효화 및 재구독 필요성 명시, 증상(webpush_vapid_auth_failed 반복) 및 조치(대시보드 재연결) 절차 확인. HTTPS 조건 포함.
- [x] 효과 없는 KORAIL accountless 설정·앱 조립 제거와 browser sidecar HTTP client 기능 owner 분리
- [x] KORAIL browser adapter service의 route/runtime 정책 분리 완료와 top-level ASGI composition root·Docker entrypoint 유지 계약 고정
- [x] KORAIL browser companion HTTP/UoW와 read-only snapshot overlay owner 분리, canonical consumer·legacy import/pickle 호환 보존
- [x] KORAIL browser companion snapshot 422 응답에서 거절된 입력값을 제외하는 고정 validation detail redaction
- [x] KORAIL browser 요청·결과·오류 계약과 Playwright·Pydoll·HTTP replay 공통 보호 판정 leaf owner 분리
- [x] KORAIL browser 검색 coordinator·공유 page 계약·Playwright direct-CDP/DOM owner 분리와 top-level exact facade 보존
- [x] KORAIL Playwright 결과 row·좌석 snapshot reader 분리와 client private wrapper·legacy exact alias 보존
- [x] KORAIL Playwright 검색 form·날짜/시간 navigation·CDP mouse cleanup owner 분리와 17개 client wrapper 보존
- [x] KORAIL 검색 결과의 열차 종류·요금·지연·자정 교차 시각·좌석 상태 순수 policy owner 분리와 legacy exact alias 보존
- [x] KORAIL core HTTP replay capture 검증·bounded pagination·lease·보호/세션 실패 owner 분리와 legacy import·pickle 호환 보존
- [x] KORAIL Pydoll 검색 snapshot 행 집계·중복 제거·더보기 중단 순수 정책 owner 분리
- [x] KORAIL Pydoll 시간 picker window·disabled·선택 완료 순수 상태 policy owner 분리와 browser private alias·pickle 보존
- [x] KORAIL Pydoll visible element 수집·live DOM control 상태 owner 분리와 browser alias·pickle·late wrapper 보존
- [x] KORAIL Pydoll current-tab value/text·exact/visible/dialog polling DOM interaction owner 분리와 secret-free 실패 로그·wrapper·pickle 보존
- [x] KORAIL Pydoll 알 수 없는 `aria-disabled` 값을 enabled로 해석하지 않는 fail-closed 판정과 예약 dialog 이중 차단
- [x] KORAIL Pydoll 시간 carousel mouse/CDP·keyboard input owner 분리와 browser wrapper·pickle·현재 tab 조회 보존
- [x] KORAIL Pydoll 시간 carousel candidate·window 안정화·animation·bounded diagnostic observation owner 분리와 wrapper·pickle 보존
- [x] KORAIL Pydoll 날짜·시간 선택 commit readback owner 분리와 exact marker·timeout·wrapper·pickle 보존
- [x] KORAIL Pydoll carousel mouse release가 반복 취소 중에도 완료되도록 cancellation-resilient cleanup 보강.
  해제 지연 시 무기한 대기를 피하고 세션을 안전하게 폐기하는 경계까지 함께 검증. release는 shield로
  취소 유실을 막고 2초 유예시간을 두어 CDP 정지 시 `departure_hour_navigate` fail-closed 신호로
  전환하도록 하고, 회귀 테스트로 유예시간 경계와 세션 폐기 유도를 확인
- [x] KORAIL Pydoll 검색 form·결과 DOM driver canonical owner 이동과 browser direct consumer·legacy exact facade 보존
- [x] KORAIL Pydoll read-only 검색 actor canonical owner 이동과 replay-first·direct/UI·취소 안전 cleanup·legacy exact facade 보존
- [x] KORAIL Pydoll credential-bound 인증 session actor canonical owner 이동과 secret-free fingerprint·TTL/횟수·취소 안전 cleanup·legacy exact facade 보존
- [x] 활성 철도 계정의 시작 예열과 30초 sanitized telemetry 점검, 동일 generation `READY` 생략·120초 전 bounded 재예열, KORAIL 인증 JSON positive-only probe·최초 로그인 DOM fallback·keepalive fail-closed, 403/429 보호 유지, 60~900초 backoff와 auth revision fence 계약
- [x] KORAIL 세션 확인의 실제 `text/html` JSON 응답을 지원하고 본문·필드·기존 성공 조건을 검증하며, HTML 오류·잘못된 JSON·403·429·5xx를 성공과 구분하는 회귀
- [x] 첫 화면 이후·첫 역 클릭 직후의 공식 검색 공지를 구조로 확인하고, 검증된 닫기 뒤 검색창 부재가 재확인된 경우에만 역 버튼을 한 번 추가 클릭하는 회귀. 불확실 닫기·단순 시간 초과·보호·업무 오류에는 재클릭하지 않고 조회 제출은 반복하지 않음
- [x] KORAIL 인증 session 재사용 TTL을 `last_verified_at` 절대 기준으로 고정하고 검색·예약·실패의 `last_used_at` 갱신으로 연장하지 않는 계약
- [x] 재사용 KORAIL session의 예약 직전 공식 probe, 로그아웃·source 불가 session 선폐기와 fresh 로그인 정확히 1회, 새 인증 실패의 click 전 중단, 보호·rate-limit·취소 시 무복구, click 뒤 불명확 session 폐기·동일 session 신규 예약 차단·fresh read-only reconciliation 계약
- [x] 현재 adapter가 명시적으로 반환한 pre-dispatch `FAILED/provider_unavailable`만 수동 공식 확인에서 제외하고, 웹이 `예약 요청`·`공식 결과 확인`을 합성하지 않는 진실한 실패 표시, 기존 외부 provider의 모호한 동일 행은 `0040_legacy_failed_unknown`으로 `UNKNOWN`·즉시 재확인에 보수 정규화
- [x] KORAIL·SRT 외부 예약 호출에서 timeout·transport·5xx·응답 검증 예외가 탈출하면 전달 전 실패로 단정하지 않고 `UNKNOWN`·공식 확인으로 잠그며, KORAIL 부분 click 근거도 같은 무재전송 fence로 보존하는 계약
- [x] confirmed-absent 자동 복구 child가 다시 공식 부재로 닫힌 경우 raw episode lineage 없이 닫힌 `confirmed_absent_recovery_consumed` 사유로 추가 자동 예매 차단을 REST·재확인 SSE·웹에 표시
- [x] `confirmed_absent` 해소 뒤 수동 확인 경고·오래된 live 보존을 끝내고, REST·재확인 SSE·활동 행·알림이 자동 복구 소진 사유를 동일하게 표시하는 계약
- [x] 실제 `provider_blocked` 계정의 좌석 관측 provider I/O 차단과 인증 성공 뒤 즉시 감시 재스케줄 계약
- [x] KORAIL Pydoll 단일 예약 actor canonical owner 이동과 exact identity·bounded expansion·1회 예약·취소/보호 cleanup·legacy exact facade 보존
- [x] KORAIL Pydoll 로그인 DOM driver canonical owner 이동과 유일 method tab·active panel·공식 session 확인·secret-free stage·legacy exact facade 보존
- [x] KORAIL Pydoll 예약 DOM driver canonical owner 이동과 동일 열차·좌석·1회 예매·결제 전 중단 안전 계약 보존
- [x] 내부 `seat_selected`를 물리 좌석 선택이 아닌 일반실·특실 운임 control 선택으로 유지하고 웹 진행 문구를 `객실 등급 선택`으로 정정하며 실제 호차·좌석번호는 KORAIL 자동 배정 공식 결과에서만 표시하는 계약
- [x] KORAIL Pydoll 더보기의 누적 반복 window 중단·최신 snapshot envelope 보존·page-safety 차단 판정 단일화
- [x] KORAIL Pydoll Chromium launch·tab/listener·cleanup lifecycle owner 분리와 optional import·취소 중 cleanup 보존
- [x] KORAIL Pydoll 동일 세션 예약 확인 read-only 정책 owner 분리와 기존 import·pickle 호환 facade 보존
- [x] 현재 미결제 목록의 자연 발생 공식 GET 완료·정상 빈 배열과 안정된 DOM을 함께 검증하는 판독. 실제 오류·인증 만료·중복·미완료 응답을 빈 화면 문구로도 부재 처리하지 않는 회귀와 기존 UNKNOWN fence 보존
- [x] KORAIL Pydoll HTTP replay route lease·TTL·횟수·LRU·cleanup manager owner 분리와 로그·pickle 호환 보존
- [x] KORAIL Pydoll browser를 concrete client/session composition shell로 동결하고 HTTP의 canonical contract 직행·정책 재유입 금지 고정
- [x] KORAIL browser 검색 결과의 primary timetable·batch exact overlay·좌석 순수 projection 기능 owner 분리
- [x] KORAIL browser query cache·singleflight·provider/query cooldown·drain runtime 기능 owner 분리
- [x] KORAIL browser login verify/prewarm credential·결과 순수 auth policy owner 분리와 SecretStr·late failure seam 보존
- [x] KORAIL browser KST 조회 시작 시간창 순수 policy owner 분리와 기존 picker method·clock late-dispatch 보존
- [x] KORAIL browser 관측 request·정확 열차/시각 결과 순수 policy owner 분리와 source late-dispatch 보존
- [x] KORAIL browser 예약 request/result 순수 policy owner 분리와 source late-dispatch 호환 wrapper 보존
- [x] KORAIL 예약 진행·완료의 프로세스 간 wall-clock 역행 정규화, 기존 행 `0034` 보정과 대기 목록 500 회귀 검증
- [x] KORAIL browser source를 stateful provider composition shell로 동결하고 strict typing·canonical owner 단방향 의존 고정
- [x] 중앙 `services.py`를 production consumer·직접 SQL/UoW 없는 14-wrapper compatibility composition facade로 동결하고 strict typing 고정
- [x] 철도 provider account 암복호화·CRUD·generation CAS·watch 재개 UoW를 feature application owner로 이동하고 legacy import·pickle 호환 보존
- [x] 철도 provider login verify/prewarm·session telemetry를 feature owner로 이동하고 sanitized 결과·legacy pickle 호환 보존
- [x] 철도 provider session prewarm·generation fence·재사용 session 복구 UoW를 feature runtime owner로 이동하고 legacy pickle 호환 보존
- [x] 로그인 session keepalive가 불확실할 때 같은 호출에서 즉시 재로그인하고, KORAIL 전용 재사용 창 비례 갱신 임계값·원인별 backoff 분리·revision당 bounded 복구로 만료 뒤 재확인 지연 제거
- [x] 백그라운드 예열의 만료 전 갱신·세션 복구 경로에 세션 수요 게이트 적용(복구 정합성 처리도 수요 확인 후에만 진행, 수요 정의는 자동 예약 감시 또는 `auth_required` 대기 감시). KORAIL의 확인된 백그라운드 제출 보호에만 2h → 6h → 12h 적용, 재시작 시 DB 보호 정지 복원. 만료·미확인 세션의 `not_checked` 전이와 화면 표시는 fixture로 검증. 단 stored 상태가 `not_checked`인 동안 세대 일치 `READY` 어댑터 근거가 서 있으면 수요 없이 DB를 `authenticated`로 승격(제출·예산 소진 없음) — 근거 소실 시 수요 없이도 `not_checked` 강등 유지, recoverable 상태는 수요 게이트 유지(t_31836f42 회귀 3건: 수요 없는 승격/세대 불일치 게이트/승격 후 강등).
- [ ] 배포 후 KORAIL 자동 예약 수요가 없을 때 백그라운드 로그인 제출이 멈추는지, 수요가 생긴 뒤 관리 루프가 다음 주기에 예열을 허용하는지 운영 로그로 확인.
- [x] 재사용된 browser session이 이전 조회의 submit latch 때문에 HTTP replay capture를 영구히 거부하던 문제를 search actor의 `reset_search_state` 선행 초기화로 수정하고 회귀 테스트 추가
- [x] replay `source_unavailable`에 URL·쿠키·본문 없는 운영 진단 분류(`detail`)를 추가하고 `cold_reinit` 로그에 노출
- [x] 브라우저 전용 관측의 실측 비용을 반영해 `관측 지연` 안내 유예를 30초에서 300초로 조정
- [x] 공식 페이지에 도달하지 못한 `official_read_unavailable` 확인이 제한된 재확인 횟수를 소비하지 않도록 수정하고 회귀 테스트 추가
- [x] `official_read_unavailable` 재확인 뒤 `next_reconcile_at`이 비어 관측 주기마다 공식 목록 읽기를 즉시 반복하던 문제(11월 2일 KORAIL 시도 8분간 confirm 59회)를 시도 경과 시간 기반 backoff(30초~15분, 간격표·결제기한 규칙 유지)로 수정. 미재확인 시도만 즉시 due로 보고 과거 미예약 행은 마지막 확인 기준으로 페이싱. `UNKNOWN`·결제 대기·SQL 선택 회귀 테스트 통과
- [x] 끝난 KORAIL 결제보류 attempt가 재시작 뒤 같은 여정의 새 보류를 자기 것으로 덮어쓰던 문제(11월 2일 23:52, 13:23에 끝난 보류가 새 보류의 기한 00:02로 되살아남)를 수정. 기한 전 확인은 attempt 자신의 보류가 끝나지 않고 기한이 남은 경우에만 SQL·잠금 재검사에서 선택하고, KORAIL 미결제 목록 보류는 기록된 결제기한과 같을 때만 확정하며 다르면 `official_record_ambiguous`로 강등. 재현·회귀 테스트 통과
- [ ] 이미 오염된 11월 2일 KORAIL attempt(`e53756fb`) 한 건의 결제기한·확인 결과를 원래 보류 종료 상태로 되돌리는 데이터 보정(운영 DB 변경이라 별도 승인 필요)
- [x] 재배포 뒤 운영 확인(11월 2일): 세션 없는 12:57:24 재확인은 confirm 1회 뒤 다음 시각을 15분 뒤(13:12:24)로 정했고 반복하지 않음. 임시로 미뤄 둔 시도는 13:12 재개돼 연속 `NOT_FOUND`로 `CONFIRMED_ABSENT` 처리됨
- [x] 운영사 응답에 감시 좌석 등급이 없는 경우를 `provider_result_incomplete`로 분리해 공식 출처 장애와 구분하고 화면 문구를 `목록 불완전`으로 표시
- [ ] 활성 그룹 수와 최근 조회 비용에서 관측 목표(`next_check_at`)를 계산해 달성 가능한 값으로 만들기. 현재는 관리자 설정 주기를 그대로 써서 목표 자체가 달성 불가능하고, 지연 유예 상수로만 보정하고 있음
- [ ] SRT 갱신 창도 앞당길지 결정. SRT는 재사용 기한이 `last_used_at` 기준이고 재사용 prewarm이 `last_verified_at`을 갱신하지 않아 telemetry 역산이 매 주기 예열을 유발하므로, sidecar session 계약에 재사용 창 길이를 명시적 필드로 노출하는 선행 작업이 필요함
- [x] `worker.py`를 직접 SQL·provider I/O·비밀값 정책 없는 Celery composition root로 동결하고 strict typing 고정
- [x] 중앙 `schemas.py` 76개 alias·`models.py` 24개 alias metadata registry를 exact compatibility hub로 동결
- [x] test-only SRT fullstack transport fixture를 provider adapter owner로 이동하고 legacy import·pickle 호환 보존
- [x] KORAIL sidecar 예약 확인 요청 생성·실패·wire 결과 정규화 read-only runtime 기능 owner 분리
- [x] 재배포 시 ingress·scheduler를 먼저 차단하고 Celery worker/API를 sidecar보다 먼저 drain하는 단계적 종료와 5분 유예
- [ ] `scripts/ops.ps1 experimental`에 noVNC 화면 진단 override 선택 경로를 추가해 수동 adapter 재생성을 제거
- [x] 외부 요청 없는 데모 모드와 자동 테스트
- [x] 결제정보 미저장과 자동 결제 금지
- [x] 보호 응답과 호출 제한을 우선하는 중단 정책
- [x] 검증되지 않은 `Tailscale 보호됨` 상시 배지 제거와 운영 경계 문서화
- [x] 익일 도착 열차의 aware 후보 시각 보존과 서비스 날짜 종료 watch window payload 회귀 검증

## CLI 설치와 웹 업데이트 개선

설치 CLI와 웹 업데이트의 목표 계약은 [개선 설계](docs/INSTALL_UPDATE_DESIGN.md)를 따릅니다.
Windows·macOS·Linux를 함께 구현했으며, 실제 OS 지원 검증과 공개 배포는 별도다.

- [x] 서명 manifest·digest 이미지·배포 Compose 생성과 검증, bundle 계약 15건 통과
- [x] CLI 설치·진단·비밀값 생성·비공개 관리자 생성·재개·TAGO 설정, OS별 서비스 정의 구현
- [x] 공유 유지보수 gate·thread/background drain·암호화 DB/설정 백업·영속 update job 구현
- [x] CLI와 같은 manager 요청을 사용하는 웹 업데이트·명시 확인·재연결 화면 구현
- [x] macOS CLI race·vet, Linux ARM CLI 테스트, Windows/macOS/Linux 두 CPU 교차 컴파일 통과
- [x] 실제 PostgreSQL 업데이트 백업 복호화·전체 archive 검증·복원 round-trip와 자원 정리 확인
- [x] API 전체 5,715건·strict mypy 183파일·Ruff·format·lock 검사, 웹 1,004건·lint·typecheck·build·Sites 4건 통과
- [x] 업데이트 확인 UI의 1440·768·320px·200% 상당 폭·키보드·44px 행동 영역 검증 4건 통과
- [x] Mac Lima 실제 2컨테이너 공유 잠금과 API 관리자·CSRF 요청→호스트 Go manager→API 작업 조회 통합 통과. 공유경로 제한·약 1초 rename 지연을 mount 사전검사·bounded retry에 반영
- [x] API/browser uv.lock 기반 이미지 빌드, 고정 uv digest, Linux ARM browser fixture 415건·이미지 계약 4건·운영 스크립트 통과
- [ ] 기존 설치의 설정·프로필·volume·암호화키를 보존하는 `adopt`와 DB 변경 update·자동 rollback (초기 구현 제외)
- [x] 실행 시점 웹 딥링크 설정 제공: 1.4.8부터 웹 컨테이너가 시작할 때 `.env`에서 읽음(위 v1.4.8 절). 공통 이미지의 기본값은 계속 꺼짐
- [ ] Windows·macOS Docker Desktop 새 설치·실제 서비스 등록·로그인/재부팅·실패 복구 검증
- [ ] Linux 두 CPU의 실제 공개 릴리스 설치·업데이트 통합 검증과 원격 CI 성공
- [x] 서명 secret·공개 GHCR·정식 CLI 6종·안정 릴리스 게시 (2026-11-18 1.4.3, 위 v1.4.3 절)
- [x] 공식 릴리스로 설치한 구버전에서 웹 **앱 업데이트** 버튼으로 새 버전 적용 확인: 2026-11-19 1.4.5→1.4.6(관리 작업
  `1a4643d9…`, 72초, 백업·서비스 상태·화면 버전 확인, v1.4.6 절). 로컬 패키지 설치는 이 버튼을 의도적으로 막는다
- [x] 현재 experimental-rail 전체 프로필 최종 재빌드·강제 재생성, 12서비스 healthy·migration/log-init exit 0·실행 이미지/최종 API 소스 일치·시작 traceback 0 확인
- [x] 작업용 Go SDK·테스트 바이너리·IPC 임시 상태·백업 테스트 컨테이너/볼륨/네트워크/이미지·검증 서버 정리 및 잔여 없음 확인
- [x] CLI README·운영 가이드·아키텍처·설계 문서에 현재 구현과 남은 제약 구분

2026-11-17 로컬 패키지 설치 경로:

- [x] 별도 서명키·명시적 공개키로 로컬 패키지를 검증하고 보존·재개하는 CLI 경로 구현.
  공식 설치 검증을 유지하고 로컬 설치의 정식 업데이트 적용은 차단
- [x] classic Docker 및 실제 containerd OCI index → CPU manifest → config 식별자 검증,
  태그 없는 이미지 적재와 Compose 고정 자원·외부 자원 차단 회귀 테스트
- [x] 릴리스 도구 27건·CLI 5개 패키지 race 테스트·vet·6대상 교차 빌드 통과.
  실제 ARM 패키지 19서비스·11이미지의 서명·전체 archive 해시를 새 CLI로 검증
- [x] macOS Lima의 별도 경로·18080 포트에서 새 CLI로 대화형 설치 완료. 관리자 생성·LaunchAgent
  실행·12서비스 healthy·migration/log-init exit 0·웹/healthz/readyz 200·시작 traceback 0 확인.
  기존 8080 서비스 12개 healthy와 가동 기간 유지. Docker Desktop·Windows 실설치 및 재부팅 검증과 구분
- [x] 이번 로컬 설치 검증용 SDK·임시 스크립트·archive·일회성 서명키 정리 확인.
  새 설치·서명된 원본 패키지·설치 내부 재개용 보존본·LaunchAgent·실행 서비스는 사용자 설치 결과로 유지

2026-11-17 설치 화면·올인원 준비 흐름:

- [x] Opus 설계 검토를 반영한 한국어 5단계 CLI, 실제 경과 시간·숨김 입력·재사용/건너뜀 안내,
  40열·비TTY·NO_COLOR·TERM=dumb·Windows VT 미지원 fallback와 읽기 전용 preview 구현
- [x] OS별 Docker/Tailscale 실행 파일 탐색, 기존 Docker 환경 보존, 공식 준비 안내·명시적 Desktop 시작·
  준비 상태 재확인 연결. 설치·약관·OS 승인·SSO를 무인으로 끝냈다고 표시하지 않음
- [x] 기존 관리자·API 키 유지, Tailscale HTTPS 포트 선택·충돌/Funnel 차단·기존 경로 보존,
  허용 origin·보안 쿠키 변경을 암호화 백업·drain·재시작 절차와 연결
- [x] CLI 8개 패키지 race 테스트, vet와 6대상 교차 빌드 통과. 실제 40열 PTY에서 숨김 입력의
  비밀값 비출력, 한글·bracketed paste 입력, Ctrl+C·SIGINT 종료 130, echo 복구,
  중단 전 설치 자원 미생성 확인
- [x] 새 설치의 실제 HTTPS 8443 연결·웹/관리자 상태 API 200·12서비스 healthy·자동 시작 heartbeat·
  maintenance gate 재개 확인. 기존 HTTPS 443·SSH 22와 운영 컨테이너 ID 유지
- [x] 최종 CLI로 같은 설치를 재실행해 관리자 입력 생략·동일 HTTPS 포트 재사용·Serve 설정 및
  서비스 컨테이너 ID 유지 확인. 적용한 설정 후보 파일 0개와 백업 복구키 0600 확인
- [x] 로컬 패키지의 새 CLI·SHA-256 파일과 사용법·운영·설계·변경 기록 반영.
  테스트 SDK·교차 빌드·Opus 검토 임시 자료·일회성 스크립트 정리와 실행 중 임시 프로세스 0 확인.
  새 HTTPS 연결·설치 데이터·암호화 백업·복구키·사용자 관리 서비스는 실제 설치 결과로 보존

2026-11-17 필수 프로그램 자동 설치·키 준비·기존 설치 정리:

- [x] Windows·macOS 공식 Docker/Tailscale 다운로드, 사용자 전용 임시 폴더, 제조사 서명 검증 후
  네이티브 설치 연결. Windows WSL 설치·업데이트·재부팅 필요 상태와 취소를 구분
- [x] 실제 macOS Docker DMG의 앱·설치 프로그램 서명·Gatekeeper 및 Tailscale standalone PKG
  배포자·Gatekeeper 검증. 호스트 재설치 없이 읽기 전용 검증 마운트·다운로드 정리 확인
- [x] 보안키 6종·VAPID 자동 생성/직접 입력, 보호된 JSON 입력과 기존 키 교체 거부 구현.
  기존 raw·DER·PEM P-256 키 보존 및 발송 라이브러리와 호환되는 subject 처리
- [x] 현재 관리형 설치에 누락된 VAPID 키·subject를 암호화 백업·작업 종료 대기·재생성으로 적용.
  실제 API handler의 공개키·비밀키 일치 및 py_vapid 서명 성공, 세션·암호화키 유지,
  12서비스 healthy·migration/log-init exit 0·maintenance 재개·후보 파일 0 확인
- [x] 사용자 선택에 따른 기존 프로젝트 암호화 백업, 격리 PostgreSQL 실제 복원·행 수·시퀀스 비교,
  원본 DDL 재파싱 후 전체 스키마 일치와 5볼륨·소스·설정·로그의 전체 복호화·해시 검증
- [x] 기존 컨테이너 14개·전용 볼륨 5개·네트워크 5개·HTTPS 443 경로 제거.
  소스 저장소·새 설치·공유 이미지·Lima·Tailscale·SSH 22·HTTPS 8443 보존, 복구 안내 작성
- [x] CLI 8개 패키지 race 테스트·vet·6대상 최종 교차 빌드 통과. OS I/O를 주입한 미설치→첫 로그인,
  HTTPS 승인·거부·취소·시간 초과 회귀와 일회용 URL 비노출·공유 포트 rollback 보호 확인
- [x] 최신 로컬 패키지 CLI와 SHA-256 교체 후 실제 macOS 터미널 재실행 exit 0.
  기존 컨테이너 ID·Serve 경로·키 유지, 주요 서비스 시작 traceback 0 확인
- [x] 작업용 SDK·모듈 캐시·교차 빌드·일회성 스크립트와 검증용 Docker 자원·마운트 정리 확인.
  임시 프로세스는 없으며 새 설치·CLI 패키지·암호화 복구 백업·설치 터미널은 보존
- [ ] 깨끗한 Windows·macOS에서 Docker/Tailscale 최초 설치·OS 권한·SSO·HTTPS 최초 승인·재부팅 실검증
- [ ] 이번 설치의 실제 브라우저·OS 알림 권한 허용과 실기기 Push 수신 확인

2026-11-17 간편 설치 기본값·준비 자동 대기·Windows 일회 재개 후속:

- [x] 새 대화형 설치의 Tailscale HTTPS·내부 키/VAPID 자동 생성·완료 브라우저 열기,
  `--custom`의 접속·키·TAGO·계획 질문 분리. 기존 설치·비대화형 기본값 보존
- [x] Docker 최초 실행 최대 5분 자동 확인, 자동 선택한 최초 `default`에서만 `desktop-linux` 전환.
  사용자 CLI 경로·사용자 소켓 탐색과 기존 context/endpoint 보존 회귀 확인
- [x] Tailscale 초기 daemon·NoState·Starting·기기 승인·오프라인 상태 최대 5분 재확인,
  검증한 공식 `/a/` 첫 로그인 페이지 1회 열기·원문 비출력·기존 프로필 보존
- [x] Windows HKCU `Run` 일회 재개와 보호된 옵션 파일, 원본 파일 경로·`--custom` 등 옵션 보존,
  stdin·UTF-16 260단위 초과 명령·32KiB 초과 상태 거절. 공유 잠금·취소 정리·다른 등록 보존·
  일치 등록 선소비·손상 상태 보존 회귀 구현
- [x] 최종 payload 제한·취소 테스트를 포함한 `go test -race ./cmd/railwait`,
  `go vet ./cmd/railwait` 및 Docker 경로 확인용 `internal/setup` race 통과.
  Go 1.27.4·CGO 비활성·`-trimpath`로 Windows/macOS/Linux amd64·arm64 6종 빌드 통과
- [x] 최신 macOS ARM CLI의 version/help/preview와 기존 ARM 로컬 패키지 서명·전체 archive 검증 exit 0.
  지속 패키지의 CLI·SHA-256 교체 및 `cli-builds/`에 6종·검증 지문 보존.
  앱 패키지는 `linux/arm64` 전용이며 Windows amd64 앱 패키지로 간주하지 않음
- [x] 후속 검증 SDK·캐시·복구 원본·임시 빌드는 지속 패키지 6종의 SHA 일치·사용 프로세스 없음
  확인 후 전용 임시 디렉터리와 함께 제거하고 잔여 없음 확인. 전달용 `cli-builds/`는 보존
- [ ] 깨끗한 Windows·macOS의 최초 설치·OS 승인·SSO·HTTPS 승인·재부팅 후 일회 재개 실검증.
  교차 빌드·가짜 OS 회귀로 대체하지 않음. 2026-11-17 사용자 결정에 따라 Windows를 우선하고
  Mac 실검증은 보류하며 미완료로 유지. Windows는 관리자 실행 취소로 VM 시작 자체가 미실행이고,
  실제 UAC 재승인·현장 조작에 관한 사용자 응답을 계속 기다림. 패키지 준비 검증 완료와 별도 관리
- [x] Linux amd64 앱 이미지의 별도 로컬 서명 패키지 제작·Windows 현지 전달/해시 확인.
  기존 ARM 앱 패키지와 새 CLI 지문은 별도 관리하며 공개 릴리스는 게시하지 않음
  기존 SSH는 호스트 키 확인 후 인증 실패(exit 255)하여 Tailscale 파일 전송으로 변경.
  별도 서버·Serve 변경 없이 소스·CLI를 전달하고 새 amd64 앱 패키지는 Windows에서 제작·보존
- [x] 기존 Windows checkout 대신 사용할 현재 소스 1,142개와 CLI·manifest·빌드 안내 전달 입력 제작.
  실제 `.env`·운영 로그·캐시를 제외하고 필수 템플릿·미추적 신규 모듈 포함 확인.
  원래 HEAD 한 개만 담은 shallow Git을 보존하고 새 커밋·푸시 없이 소스별 SHA 기록
- [x] v2 archive의 원본 1,142개 bytes 전수 SHA·Git fsck·단일 commit·remote/reflog 부재 검증.
  첫 archive의 remote 삭제 뒤 남은 dangling symbolic ref를 v2에서 제거했으며 첫 archive 사용 보류 전달
- [x] 총괄의 v2 archive 경로·중복·링크·소스 SHA·Git metadata 독립 검증 통과 확인.
  사용 프로세스·소유권을 확인한 뒤 본 작업의 snapshot 임시 폴더와 대체된 v1 archive·SHA·안내만
  제거하고 부재 확인. v2 archive·SHA·소스 manifest·빌드 안내는 전달 결과물로 보존
- [x] 첫 archive의 Windows 수신·전체 파일 SHA 일치 확인. v2 archive·SHA·새 빌드 안내는
  기존 Tailscale wrapper의 stdin 파일 전송으로 송신 종료 0 확인. 서버·운영 설정 변경 없음
- [x] Windows Downloads의 v2 archive 48,441,094bytes와 빌드 안내 존재를 원격 읽기 전용으로 직접 확인,
  두 파일의 SHA-256을 현지 계산해 전달값과 일치 확인
- [x] Windows의 v2 새 폴더 추출·1,142개 소스 SHA·Git fsck exit 0·단일 HEAD·remote 0·
  freeze 소스 지문 확인. `source-verification-v2.json`에서 정확한 archive·추출 경로와 지문 대조
- [x] 격리 태그/builder로 linux/amd64 API·웹·브라우저·백업 4종 빌드·네트워크 없는 runtime smoke,
  Python 3.12 패키지 계약 27건 통과. 동일 bytes의 앱 빌드는 v2 패키징에서 재사용
- [x] Windows의 `amd64-local-package-v2`를 새 키로 서명하고 최신 Windows CLI로 검증.
  CLI 통합 담당도 원격 Windows의 실제 `package verify`를 직접 실행해 종료 0 확인:
  v1.4.0·19서비스·11고유 이미지·archive 2,115,412,992바이트, SHA-256
  `5ee6fabfe393a9945ab1d4fcb2f22426bcfdd27fb23b524a1f124ccaccdb9ab9`.
  source 지문은 freeze 스냅샷 `0caa1554ea733c30a95bfca10094396b54fe2ec4ae2390798580e98024d12f7f`와 일치
- [x] 새 테스트 서명키는 Windows 사용자 전용 ACL로 보호·사용한 뒤 키·전용 폴더 삭제 기록 확인,
  호스트 간 private 키 전송 없음. 공개키·서명 패키지·v2 소스·CLI·검증 기록은 결과물로 보존
- [x] Windows 작업 태그 4개·builder·smoke 컨테이너·일회 파일 정리 기록 확인.
  통합 담당의 읽기 전용 재검사에서 기존 37컨테이너 ID·이름·이미지와 216태그 유지,
  작업 태그·컨테이너 잔여 0 확인. 다른 프로젝트 3개는 기준 시점 이후 running→exited 관찰로
  모든 컨테이너 상태 불변으로 기록하지 않음. 패키징과의 인과는 미확정이며 변경·복구하지 않음

## 공개 저장소 준비

- [x] README와 핵심 문서의 공개용 정보구조 정리
- [x] 실제 데이터와 분리된 데모·소개 영상 제작
- [x] Git 이력과 공개 후보 파일의 비밀값 검사
- [x] 기여 가이드와 보안 정책 작성
- [x] MIT 라이선스와 패키지 메타데이터 반영
- [x] `docs/research/`와 `docs/design/`을 현재 공개 후보에서 제거
- [x] 공개 제외 자료를 로컬·원격 브랜치와 태그의 전체 Git 이력에서 제거
- [x] GitHub 비공개 취약점 신고 기능 활성화 (2026-11-18. 비밀값 검사·푸시 차단과 main 보호 ruleset도 켬)
- [x] README를 설치 방법 세 가지와 방법별 업데이트 중심으로 재구성하고, 문서 목록·시작하기·기여 가이드·공개 릴리스
  체크리스트·보안 정책을 현재 공개 상태와 설치 CLI에 맞게 갱신(2026-11-18). 바꾼 문서의 상대 링크·앵커 145개 확인
- [x] 커밋 `fe4b364`의 OCI Ubuntu 20.04 ARM64 clean clone에서 운영 `.env`를 별도 프로젝트·포트로 격리한 뒤 README 최초 설치 절차 재검증
- [ ] 네이티브 Ubuntu `linux/amd64` Docker Engine clean clone에서 기본 build·migration·장기 서비스 health·로컬 접속 확인
- [x] OCI ARM64 clean clone의 전체 프로필 최초 기동, migration·log-init `exited 0`, 11개 장기 서비스 `healthy`, 웹 200과 최초 관리자 등록·등록 잠금·새 세션 로그인 확인
- [x] `repository-verify`가 발견한 공식 페이지 확인의 동시 멱등성 201/409 경쟁 조건 수정 및 로컬 회귀 검증
- [x] 알림 채널 편집기의 지연 초점 이동이 빠른 입력을 중단하던 CI 경쟁 조건 수정 및 회귀 검증
- [x] 격리 fullstack E2E가 등록 근거와 최신 관측의 fresh·만료 전이를 분리하도록 시간 경쟁 제거
- [x] GitHub Actions의 핵심 검증과 실험 Chromium 검증 분리 후 원격 실행 확인
- [x] GitHub Actions에서 Web(Node)과 API(Python)의 Playwright Chromium·OS 의존성을 각각 설치하고 host loopback API fixture에만 test sandbox opt-in 적용
- [x] Ubuntu Chromium에서 긴 운행 상태가 320px 가로 넘침을 만들지 않고 768px 세로 태블릿의 마지막 행동이 고정 하단 메뉴에 가리지 않는 반응형 회귀 검증

상세한 공개 전 점검은 [공개 릴리스 체크리스트](docs/PUBLIC_RELEASE_CHECKLIST.md)에서 관리합니다.

## 로그인 진단 정리 회귀 검증

- [x] 환경변수 제거(t_9a0dacd9): 폐기한 문서 시작 스위치가 예시 설정과 Compose에 없으며, 환경에 남아
  있어도 무시하는 계약을 확인했습니다.
- [x] 문서 시작 등록 동작 비활성 고정(t_9a0dacd9): 탭 시작·교체·종료 때 등록·회수 명령을 보내지 않으며,
  탭별 등록 식별자를 추적하지 않습니다.
- [x] `KORAIL_BROWSER_INPUT_HUMANIZED`의 기본값과 입력 경로 복귀, `KORAIL_BROWSER_LOGIN_DIAG`의 기본값과
  켜고 끌 때의 동작, 보호 응답 뒤 추가 제출 금지를 부모 작업의 격리 테스트에서 확인했습니다.
  기존 페이지 환경·설치 프로브, 자산·탐색 저널, 헤더·응답 분류와 로그 마스킹은 유지했습니다.

설정과 탭·입력 계약을 선별 검증하려면 저장소 루트에서 다음 명령을 사용합니다. 전체 검증은
`make verify-api-container`를 사용합니다. 두 명령 모두 실제 철도 계정과 운영 서비스를 사용하지 않습니다.

```bash
~/.hermes/scripts/korail-test-container.sh --worktree "$PWD" \
  tests/test_korail_pydoll_chromium_lifecycle.py \
  tests/test_korail_pydoll_cdp_stealth_contract.py \
  tests/test_korail_pydoll_login_driver.py \
  tests/test_korail_pydoll_login_input_humanization.py \
  tests/test_korail_sidecar_runtime.py -q
```

## 운영 환경에서 확인할 항목

- [x] 1.5.5는 2026-12-02(KST)에 배포했습니다. 태그 `v1.5.5` = 커밋 `d4dd3e6`이고, 배포 런 실측으로 운영 서비스
  12개가 `healthy` 상태·DB 마이그레이션 `0043_protection_halt_fence (head)` 적용을 확인했으며, t_0146bef8에서
  운영 API `/openapi.json` → `info.version` = `1.5.5`를 재확인했습니다.
- [ ] 1.5.5 배포 뒤 기존 보호·대기 정책은 일일 점검 기준으로 확인합니다. 이 변경으로 실제 로그인을 검증하지
  않았으며, 점검만을 위한 추가 로그인·좌석 요청은 보내지 않습니다.
- [x] `ccf3120` 강등 계열(`2cef47f`~`ff43356`)은 1.5.5에 포함(`v1.5.5` 태그 조상 확인)되어 2026-12-02 배포로
  함께 운영에 올라갔습니다(t_0146bef8). 실제 동작 확인은 아래 항목에 남깁니다.
- [ ] 실제 운영 환경에서 DB 내의 세션 상태(status)가 강등(downgrade) 조건(예: inactivity, error) 충족 시, 의도한 상태로 정확히 변경되는지 확인.
- [ ] TAGO 조회 identity를 확인하지 못한 인천공항T1·T2의 여정 노출 범위를 공식 운행 자료로 재검토 (t_30e6a971: 검증 근거 없는 체크를 복원 — 재검토 수행 시 근거 커밋과 함께 다시 [x])

- [ ] 공개 또는 Tailscale HTTPS 환경에서 로그인·로그아웃 확인
- [x] 배포 뒤 API `/openapi.json` → `info.version` = `1.5.5`를 확인하고, 운영 웹 번들(`/assets/index-5yfRdYrl.js`)에
  `version:"1.5.5"`, `releasedOn:"2026-12-02"`가 박혀 있는 것을 grep으로 실측했습니다(t_0146bef8, 2026-12-02)
- [ ] 브라우저·설치형 PWA의 푸터에 1.5.5가 표시되는지 실기기 관측으로 확인(t_0146bef8 시점에서는 번들 수준
  확인만 수행, 실브라우저 관측 미수행)
- [x] Android PWA 설치와 Web Push 알림창 수신 확인
- [x] Android 16/API 36 에뮬레이터에서 다른 앱 사용 중 서비스 워커 알림 클릭으로 기존 설치형 PWA 전면 복귀 확인
- [ ] 같은 계정의 Windows Chrome·Edge·Android PWA를 각각 연결한 뒤 한 상태 알림의 동시 수신과 활성 기기 수 확인
- [ ] Android PWA 재설치 후 런처 마스커블 아이콘의 여백과 이전 아이콘 캐시 확인
- [ ] Android 화면 위 팝업 알림의 기기별 중요도·방해 금지·쿨다운 확인
- [ ] 알림 클릭의 실행 중 PWA 포커스, 종료된 PWA 열기와 캐시된 첫 화면 표시 시간 실기기 확인
- [ ] 홈 화면·다른 앱 사용 중(백그라운드 PWA) 알림 클릭의 navigate 복구와 `navigate-existing` 전면 전환 실기기 확인(갤럭시 폴드7 등 Android 15)
- [ ] Android·iPhone·iPad 앱 사용 중 Push 뒤 8초 상단 간략 알림과 비차단 스크롤 실기기 확인
- [x] Android Studio·API 36 Google Play 에뮬레이터와 코레일+·SRT 경로별 ADB 검증 스크립트 준비
- [x] 코레일+ 7.0.0 `booking`·`ticket`·`bookedTicket` BROWSABLE resolver와 예매 화면 확인
- [x] 코레일+ `view=ticket`의 `나의 티켓` 오인계를 분리하고 `view=bookedTicket`이 `예약 승차권 조회 · 취소` 화면을 여는지 API 36에서 확인
- [ ] 실제 결제 직전 예약이 있는 상태에서 코레일+ `bookedTicket` 첫 화면에 해당 예약이 표시되는지 확인
- [ ] 실제 KORAIL·SRT 결제 대기 예약에서 레일웨잇의 호차·좌석번호가 공식 예약 내역과 일치하는지 확인
- [x] 실제 로그인된 KORAIL `/ticket/myticket/list`에서 일반 승차권 수·여정·객실·호차·좌석·받은 승차권 DOM selector를 민감정보 원문 수집 없이 확인
- [ ] 실제 KORAIL 결제·발권 1건에서 결제완료 전이와 결제 필요 카드 자동 종료, 승차권번호·PNR·QR 비수집을 끝까지 확인
- [ ] 구 판정기로 재확인 한도를 소진했거나 이미 `WATCHING`으로 복귀한 KORAIL 결제 건을 fresh 발권 근거가 있을 때만 1회 보정하는 잠금·후속 예약 차단·멱등 전이 경로
- [ ] 실제 SRT 결제 1건에서 유일 exact paid 예약이 결제완료로 전이되고 결제 필요 카드가 자동 종료되는지 확인
- [ ] 실제 KORAIL·SRT 결제보류 종료 건에서 사용자 확인 재시작이 공식 좌석 재관측 뒤 한 번만 예매하고, 중복 클릭·매진 관측에서는 호출하지 않는지 확인
- [ ] 실제 KORAIL 자연 결제에서 재조정된 결제보류 재확인 간격(30초/30초/2분/3분/5분)으로 결제완료 관측이 실제 결제 후 약 3분 안에 확인되는지, 읽기 6회 소진 뒤 기한 전 공백이 새 문제를 만들지 운영 로그(`watch.reservation_reconciled`의 `reconciliation_attempt_count`·`next_reconcile_at`)로 확인
- [ ] 실제 KORAIL·SRT `UNKNOWN/INCONCLUSIVE` 자연 발생에서 세 번째 재확인부터 출발 전에 사용자 확인 버튼이 표시되고, 더 늦은 다른 후보 attempt가 있어도 유일한 원본 후보·필수 확인란을 사용하며 복수 권한은 숨기는지 확인. 다른 후보의 새 공식 좌석 관측으로 watch 전체 fence를 우회하지 않고 원본 후보의 새 관측에서만 child 1회 실행하며, 병행 reconciliation의 결제보류 또는 허용된 정확한 결제완료 근거 발견 시 실행 차단·child `UNKNOWN` 재귀 차단이 동작하는지 확인
- [ ] 실제 KORAIL 예약 요청 뒤 불명확 결과에서 비공개 좌석 상관 근거가 정확히 저장된 경우에만 `unknown_result_follow_up`의 유일한 발권 카드 일치가 완료로 전이되고 미결제 목록은 보류를 확정하지 않는지 확인. 실제 SRT에서는 단발 예약 결과의 정확한 승객별 호차·좌석이 보존된 경우에만 exact 공식 record가 결제 완료 또는 사용 가능한 미결제 보류로 전이되는지 확인. 좌석 상관 근거가 없는 KORAIL·SRT `UNKNOWN`도 같은 purpose의 음성 전용 확인만 수행하고 paid·unpaid 양성 응답은 `INCONCLUSIVE`로 닫는지, 보류 확정 전 상관 근거는 공개 REST·SSE·UI에 노출되거나 예약 좌석으로 표시되지 않다가 exact 보류 확정 뒤에만 `reserved_seats`로 승격되고 비공개 값은 지워지는지 확인
- [ ] 배포 뒤 실제 KORAIL 순수 입석 자연 관측이 `입석만 가능`으로 표시되고 자동 예매를 시작하지 않으며, 이후 착석 좌석 재가용 전이에서만 취소 좌석 대기가 반응하는지 확인
- [ ] 실제 KORAIL 예매의 자연 재발에서 기본 허용 목록의 `이용안내/확인`·`안내메세지/확인`과 전역 운영 동의를 켠 공식 구조 단일 `확인`·정확한 `이용안내/네`·지연승낙 `네`를 예매 전후 단계·유형별 한 번만 처리하고 결제 상세 또는 공식 목록 결과로 닫히는지, 동의를 끈 경우의 추가 유형과 비활성 버튼·기존예약 선택·다중·구조불명 대화상자에서는 자동 동작하지 않는지 확인
- [ ] 실제 KORAIL 계정에서 보호 응답 뒤 공통 대기(기본 60초)와 60~300초 재로그인 간격 밖의 로그인·좌석 관측 provider 요청이 0건이고, 자동 재로그인 성공 뒤 감시가 자동 재개되는지 확인
- [x] SRT 2.0.41 매니페스트의 `srapp://main` BROWSABLE resolver와 실제 승차권 예매 홈 확인
- [x] SRT 2.0.41 설치 APK의 고정 문자열 extra `btnNo=2` 처리와 실제 `승차권 확인`·비로그인 안내 화면 확인
- [x] SRT ticket 웜 실행의 목록 미갱신 재현과 결제 카드의 하단 `승차권 확인` 재선택 안내
- [x] Chrome 설치형 PWA 사용자 클릭에서 코레일+ booking과 SRT ticket 앱 전환, 시험용 미설치 package의 외부 Custom Tab fallback과 PWA 보존 확인
- [x] Android 16/API 36 일반 Chrome의 실제 SRT `공식 결제 열기`와 기존 코레일 사용자 클릭이 설치 앱으로 전환되는지 확인
- [x] Android 16/API 36 일반 Chrome·설치형 WebAPK에서 `bookedTicket` 동일 anchor가 코레일+ `예약 승차권 조회 · 취소` 화면을 여는지 확인
- [ ] Android 16/API 36 일반 Chrome·설치형 PWA의 실제 코레일 `공식 결제 열기`가 `bookedTicket`의 `예약 승차권 조회 · 취소` 화면을 여는지 확인
- [x] 로컬 QA 딥링크 enabled·검증 버전을 `.env`에 지속하고 effective Compose build args·배포 번들을 함께 확인하며, 안전 기본값과 네 경로 전체 QA 설정을 README·QA 문서에 구분해 기록
- [ ] SRT main 웜 실행이 기존 앱 화면을 유지하는 제한을 해소하거나 예매 홈 목적 화면을 보장할 수 없음을 제품 UI에 반영
- [ ] 코레일+·SRT 설치·미설치 각각에서 Chrome·삼성 인터넷의 브라우저 탭·설치형 PWA 사용자 클릭, fallback 외부 창과 뒤로가기 확인
- [ ] SRT ticket intent의 삼성 인터넷 `btnNo=2`, 실제 앱 제거 상태의 발권·취소 조회 외부 창과 갤럭시 폴드7 동작 확인
- [ ] SRT 앱 업데이트마다 ticket intent 첫 표시와 하단 `승차권 확인` 재선택 뒤 방금 예약 목록 갱신 차이 확인
- [ ] Telegram·Discord·Webhook 실제 전송 확인
- [ ] 별도 인스턴스에서 암호화 백업 복원 확인
- [ ] iOS PWA 설치와 알림 확인
- [ ] 운영사별 실험 기능의 장시간 안정성 확인
- [x] 2026년 8월 31일 Oracle에 maintenance 만료 sweep·SRT 좌석 상관·결제기한 없는 재확인 변경을 전체 profile로 재배포하고 migration·장기 서비스 12개의 `healthy`, `maintenance` 큐 0건과 31만여 건까지 누적됐던 `rail` 큐의 정상 주기 작업 수준 회복을 확인
- [x] 2026년 8월 31일 Oracle의 기존 8월 29일 SRT 대기 9건이 maintenance sweep으로 모두 만료되고, KORAIL 활성 대기 11건의 공식 관측·`next_check_at`이 다시 전진하며 `운행·예매 상태 관측 지연`이 해소됨을 확인
- [x] 2026년 9월 17일 Oracle 좌석 관측 오류율 93.6%(오류 33,437건 / 전체 35,733건)의 원인을 KORAIL HTTP replay lease 재생 불가로 분리 확인. 전체 브라우저 조회는 `train_count=97`로 성공하지만 직후 replay가 `stage=http_replay`로 실패해 30초 backoff 동안 약 28건이 오류 관측이 되며, 마지막 정상 replay는 9월 12일 01:45(UTC)
- [x] 2026년 9월 17일 로컬 브라우저 어댑터 이미지에서 계정 로그인 없이 같은 실패를 재현하고, 캡처한 `/web_s/<무작위 경로>?_qzj=<일회성 토큰>` 요청을 브라우저 밖에서 재생하면 HTTP 500과 KORAIL 오류 페이지가 오는 것을 확인
- [x] 2026년 9월 17일 Oracle에 replay fallback 변경을 `experimental-rail` 프로필 전체로 재빌드·재생성하고 migration 정상 종료와 장기 서비스 12개 `healthy`를 확인. 배포 직후 replay 실패는 `event=cold_reinit source=http_replay reason=source_unavailable`로 회복되고 연속 3회 뒤 `event=capture_suspended`가 열렸으며, 최근 10분 좌석 관측 352건이 모두 정상이고 오류 0건, 어댑터 조회 23건 전부 `outcome=success`
- [x] 2026년 9월 17일 로컬 Compose `experimental-rail` 프로필을 같은 커밋으로 재빌드·재생성하고 장기 서비스 12개 `healthy`를 확인. sidecar `/v1/seat-snapshot` 연속 호출이 모두 200과 31편을 돌려주고, lease 생성 뒤 다음 호출이 `cold_reinit`으로 회복해 `outcome=success`로 끝나는 것을 확인
- [ ] Oracle 재배포 뒤 좌석 관측 오류율 24시간 지표가 실제 운영 표본에서 정상 범위로 내려가는지 확인. 배포 직후 표본만으로는 24시간 누적 93.6% 지표가 아직 회복되지 않았음
- [x] 2026년 9월 17일 KORAIL 접속 대기 중 `더보기` 확장이 10초 성장 예산에서 끊겨 잘린 열차 목록이 완전한 결과처럼 반환되던 경로를 확인하고, 접속 대기 중에는 조회 예산까지 기다리도록 바꾼 뒤 잘린 정황을 `event=result_expansion_stopped`로 남기도록 수정
- [x] 2026년 9월 17일 정상 상태의 실제 KORAIL 조회에서 대전→서울 09:00~18:00이 8회 확장으로 85행을 모두 불러오고 `더보기`가 사라진 뒤 창 안 42편으로 정리되어, 화면의 42편이 잘린 값이 아님을 확인
- [x] 2026년 9월 17일 접속 대기 확장 수정을 Oracle에 `experimental-rail` 프로필 전체로 재빌드·재생성하고 migration 정상 종료와 장기 서비스 12개 `healthy`를 확인. 배포 직후 10분 동안 `event=result_expansion_stopped`·`event=official_connection_wait_timeout` 없이 조회가 성공
- [x] 2026년 9월 23일 Oracle의 서울→부산 9월 26일 오전 읽기 조회에서 실제 `서비스 연결대기` 상태가 여러 차례 감지된 뒤 약 54초에 공식 열차 4편을 반환하고 `result_expansion_stopped`·`official_connection_wait_timeout`이 남지 않음을 확인
- [x] 2026년 9월 23일 Oracle KORAIL sidecar의 `browser_launch` 실패와 며칠째 남은 Chrome 인스턴스를 확인하고, 활성 조회가 없는 상태에서 sidecar를 정상 재시작해 로그인 예열 `authenticated`와 서울→부산 9월 26일 오전 열차 4편의 HTTP 200 읽기 조회를 확인
- [x] 2026년 9월 23일 Oracle 읽기 조회의 `result_expansion_stopped reason=repeated_window actions=2 rows=20` 직후 열차 4편이 성공 반환된 부분 목록 위험을 확인하고, 미완료 확장을 공식 조회 실패로 닫아 TAGO 시간표로 넘기는 회귀 계약을 추가
- [x] Pydoll 종료 뒤 소유한 Chrome 프로세스가 살아 있는 경로에 종료 보강을 추가하고, 접속 대기 안내가 사라져도 대기 예산을 유지하는 회귀 계약을 추가
- [x] 2026년 9월 23일 첫 재배포 뒤 서울→부산 9월 26일 공식 조회가 약 75초 deadline으로 504가 되고 TAGO도 0건임을 확인. 사용자 시간표는 최대 580초, 백그라운드 좌석 관측은 80초로 분리하고 실제 공식 대기 감지 상태를 화면에 전달하며 두 출처 모두 실패하면 503으로 닫는 계약을 추가
- [x] 2026년 9월 23일 Chrome 종료·목록 완전성·긴 조회 예산·접속 대기 표시를 Oracle 전체 `experimental-rail` 프로필에 재배포하고 migration·log-init 종료 코드 0, 장기 서비스 12개 `healthy`, 명절 날짜 실제 대기 통과 뒤 조회 성공을 확인
- [x] 타입 경계 보강 뒤 Oracle 전체 프로필을 재생성하고, API 컨테이너의 실제 코레일 시간표 조회에서 `official_queue` 상태 전달과 약 63초 뒤 열차 4편 반환을 확인
- [x] 2026년 9월 23일 Oracle 공식 접속 대기 화면을 180초 동안 21회 관측해 순번·대기 인원·예상 시간·진행률 숫자가 없음을 확인. 공식 수치 표시는 현재 미지원이며 앱 측정 경과 시간만 안내
- [x] 2026년 9월 23일 앱 측정 접속 대기 경과 시간 표시를 Oracle 전체 `experimental-rail` 프로필에 재빌드·재생성. migration·log-init 종료 코드 0과 장기 서비스 12개 `healthy`를 확인하고, API 컨테이너의 읽기 조회에서 `official_queue` 경과 시간 1·2초, 열차 4편 HTTP 200, 종료 뒤 `idle`을 확인
- [ ] 접속 대기 상태와 앱 측정 경과 시간이 로그인한 사용자 브라우저에 표시되고, 대기 종료·새 조회 뒤 이전 경과 시간이 남지 않는지 확인
- [x] 2026년 9월 30일 Oracle의 10월 1일 대전→서울 12:00~18:00 조회 실패를 약 24.9초에 재현하고, 설정·health·로그인은 정상인 가운데 공식 `승차권 예매기간 확대` 안내 팝업의 이미지가 `더보기` 클릭 위치를 덮어 `repeated_window actions=1 rows=10`과 `expand_results_incomplete`를 만드는 직접 원인을 DOM으로 확인. 상세 근거는 `docs/INCIDENTS.md`에 기록
- [x] 공식 읽기 조회에서 확인된 안내 팝업의 유일한 `창닫기`만 한 번 처리하는 구조 계약과 보호·변형 안내 거부 회귀 테스트를 추가. Oracle 임시 source의 로그인 없는 조회에서 10월 1일 대전→서울 열차 53편과 오후 27편의 공식 좌석 상태를 약 13.4초에 반환해 목록 확장 회복을 확인
- [x] 공식 조회 실패 뒤 TAGO의 미관측 좌석에 실패 사유를 전달하고, 실제 미설정·조회 실패·보호·인원 미지원·알 수 없는 오류를 구분하는 API 회귀 테스트와 등록 행동 제한을 확인
- [x] v1.2.1을 서버와 로컬 전체 프로필로 재빌드·재생성하고 migration·log-init 정상 종료와 장기 서비스 12개 health를 확인. 두 환경의 실제 HTTP·연속 사용자 화면 조회에서 10월 1일 대전→서울 오후 27편·공식 좌석 54개를 확인하고, 로컬 전체를 중지해 서버만 상시 운영
- [x] 9월 30일 04:45 KORAIL 394편의 예매 요청 전 안내창 중단과 공식 내역 정보 부족을 서버 DB·로그로 확인. 로그인 없는 동일 날짜·구간 재현에서 초기 대상 열차와 예매기간 확대 안내가 함께 존재해 더보기 생략 경로의 누락을 확인
- [x] v1.2.2의 첫 목록 예매 경로를 포함한 API 회귀 342건·웹 965건·타입검사·빌드를 확인하고, 서버·로컬 전체 프로필 재빌드·재생성 후 12개 health·migration 정상 종료·readyz 200을 확인. 양쪽 공개 DOM에서 안내 제거 뒤 정확한 대상 행과 일반실 control이 가려지지 않음을 확인하고 로컬 전체를 중지
- [x] 9월 30일 10:46 KST에 기존 KORAIL 4건의 요청 단계·좌석 상관 부재와 6회 재확인 뒤 `exhausted_unresolved`를 읽기 전용 DB 조회로 확인. 요청 전 안내 중단도 `UNKNOWN`이 되고 좌석 근거 없는 후속 확인은 정상 빈 목록에서도 `inconclusive`가 되는 연결을 가짜 세션으로 재현하고 관련 기존 API 테스트 215건 통과. v1.2.2 이후 새 예매 시도는 없었음
- [ ] 요청 전 안내 중단과 요청 후 결과 불명의 상태·재확인 목적을 구분하고, 클릭 전송을 객실 선택 완료로 표시하는 진행 문구를 보완. 불확실한 최종 클릭·기존 예약·동의 경계의 자동 재제출 금지와 공식 확정 근거를 보존하며 연결된 사용자 흐름 회귀 검증 추가
- [ ] v1.2.2 배포 뒤 자연 발생 예매가 공개 안내 제거→객실 선택→예약 요청→공식 예약 내역 확정까지 끝나는지 확인. 394편의 기존 보류 건은 객차·좌석 근거가 없어 자동으로 재제출하지 않음
- [x] v1.2.3의 내용에 의존하지 않는 공개 공지 처리와 겹침·연속 갱신·긴 공지·확인 및 입력 창 제외의 실제 Chromium 회귀를 포함한 API 322건, 웹 965건·타입검사·빌드 확인. 서버·로컬 전체 프로필 재빌드·재생성과 12개 health·migration 정상 종료·readyz 200, 배포 코드 hash 일치, 양쪽 실제 공개 공지 닫기를 확인하고 로컬 전체 중지
- [ ] v1.2.3 서버의 공식 열차 조회가 다시 열차·좌석 목록을 반환하는지 확인. 9월 30일 오후 공개 직접 검색과 정상 검색 폼에서 공지를 닫아도 열차 행 0개와 `wait_result` 실패가 남았고, 공식 화면의 운행 열차 없음 표시를 확인. 같은 10월 1일 대전→수서 공개 조회의 브라우저 통신은 로컬 HTTP 200·정상 결과 10개, 서버 HTTP 500·비JSON 응답·결과 0개로 달랐음. 공지 닫기 성공을 서버 조회 복구로 기록하지 않음
- [x] v1.2.4의 공식 business XHR·Fetch 500~599 분류, 부분 결과 거부, 보호·점검 우선순위, 접속 대기와 오류 동시 관측 시 즉시 중단, 다른 검색 조건과 cache까지 기본 300초 대기 및 예약 재제출 금지 회귀 검증. 관련 API 270건과 보완 검증 118건, 웹 965건·타입검사·빌드 통과
- [x] v1.2.4의 모듈 표면·canonical owner 계약 보완 후 관련 composition 파일 40건·module boundary 파일 전체 737건 통과. 보완 전 전체 API 4,564건 통과·7건 계약 실패·4건 skip과 최종 재검증 범위를 장애 기록에 구분
- [x] v1.2.4 서버·로컬 전체 프로필 config 검사·빌드·강제 재생성, 양쪽 장기 서비스 12개 `healthy`·migration/log-init 종료 코드 0·readyz 200·source 5개 hash·웹 버전 일치 확인. 로컬 실제 조회 27편·공식 좌석 상태 54개와 drain 전 항목 0건을 확인해 중지하고 서버만 운영
- [x] 로그인·감시 없는 서버 공개 조회에서 공식 HTTP 500을 `business_server_error`로 약 4초에 판정하고 503·Retry-After 300으로 반환, 다른 구간 조회의 외부 호출 없이 즉시 대기 확인. 서버 전체를 약 20분 중지해도 오류가 남았으며 새 예약 시도 0건임
- [x] 서버·로컬의 실제 공개 조회에서 공통 필드 `Device=BH`·`Version=999999999`, Origin·Referer·Fetch metadata, 쿠키 4개의 전송 허용·저장 거절 없음, 초기화 응답의 닫힌 결과 코드를 비교. 10월 2일 대전→서울 22시에서도 로컬 200·초기 열차 10개, 서버 500·오류 HTML·열차 0개를 확인하고 접속 제한·내부 장애로 단정하지 않음
- [x] v1.2.5 예약 진행 표시에서 객실 클릭을 선택 시도로 표현하고 안내 중단·요청 전후 결과 불명과 실제 공식 확인을 분리. 공식 확인 시각의 시작·현재 갱신 경계와 timezone을 검증하고 기존 `UNKNOWN` fence·API progress 이름을 보존. 최종 웹 전체 977건·관련 105건·타입 검사·빌드와 예약 재승인·단일 실행·공식 확인 API 177건 검증
- [x] v1.2.5 서버·로컬 전체 프로필 config 검사·빌드·강제 재생성, 양쪽 서비스 12개 `healthy`·migration/log-init 종료 코드 0·readyz 200·최종 진행 문구·버전 확인. 로컬 실제 조회 12편·공식 좌석 상태 24개와 114편 일반실 예약 가능을 확인하고 drain 전 항목 0건 뒤 중지. 서버만 운영하도록 복원했으며 서버의 공식 조회 500과 신규 예약 0건을 다시 확인
- [ ] 10월 2일 대전→서울 114편 22:42 일반실 성인 1명의 현재 공식 예약·발권 내역 확인, 기존 대기의 승인된 rearm과 새 공식 좌석 관측 뒤 단일 child 예약, `confirmed_payment_required`·`payment_required` 저장까지 검증. 서버의 공식 조회 500이 남아 있어 실행하지 않았으며 결제는 진행하지 않음
- [x] 10월 1일 동일 저장 계정의 서버·로컬 Docker·Windows Chrome 로그인 입력 일치와 control 가림 없음, 제출 직후 공식 POST 500·통신 오류 안내·25초 뒤 미인증 상태를 CDP와 가린 화면으로 확인. Windows의 입력 불일치·POST 미발생 표본은 제외하고 정상 CDP 입력으로 재검증. Windows의 자격증명 없는 공개 조회는 HTTP 200·열차 10편을 확인했으며 예약·결제 요청은 0건
- [x] 추가 `loginCheck` 없이 정상 Windows Chrome 로그인 1회를 관측하고 필수 필드 단일성·비어 있지 않음·입력 일치·RSA 형식·직전 공개 키 연결을 확인. 보안 키보드 준비 누락과 동시 확인 가설을 배제했지만 실제 POST 500은 남음. 서버·Windows의 helper·동적 초기화·앱 및 외부 스크립트 200과 전송 실패 없음도 확인
- [x] v1.2.6 단일 로그인 제출의 완료 전 추가 인증 확인 금지와 HTTP 오류·전송 실패·관측 불명 분리, 실패·취소·탭 교체 시 callback 정리를 관련 회귀로 검증. 실제 제출 실패는 최소 300초·반복 시 최대 900초 간격을 전달하고 같은 generation의 첫 복구도 이를 건너뛰지 않는 계약을 확인
- [x] v1.2.6 웹 전체 977건·타입 검사·빌드, 로그인·예약 관련 API 242건과 transport 33건·provider 중립 계약 86건·추가 runtime 36건 검증. 작업트리 전체 API 4,691건 통과·모듈 경계 목록 누락 2건 실패·4건 skip을 확인한 뒤 기대 목록 경로만 등록하고 해당 파일 전체 737건 통과. 교정 뒤 전체 API 재실행으로 표시하지 않음
- [x] v1.2.6 서버·로컬 전체 프로필 config 검사·빌드·강제 재생성, 양쪽 장기 서비스 12개 `healthy`·migration/log-init 종료 코드 0·readyz 200·변경 Python 9개 hash·웹 버전 일치 확인. 로컬 실제 조회 12편·공식 좌석 24개와 114편 일반실 예약 가능을 확인하고 진행·예약·큐 0건 뒤 전체 중지. 서버 공식 검색 500·열차 0개와 양쪽 로그인 제출 실패가 남고 기존 `UNKNOWN` 4건·재제출 차단 4건·새 예약 0건임을 구분해 기록
- [x] v1.2.6 서버 재기동 뒤 첫 두 로그인 제출 실패 종료 로그가 10:56:49→11:01:58 KST로 약 309초 간격임을 확인. 종료 시각을 실제 제출 시작이나 정확한 registry deadline으로 보고하지 않음
- [ ] 실제 운영 표본에서 반복 실패의 600~900초 대기와 callback 누수 없는 장시간 실행을 확인. 정확한 예열 대기 잔여 시간은 현재 관리자 API·로그에 노출되지 않음
- [x] KORAIL 제출 실패의 관측 상태·닫힌 사유·HTTP 상태 로그를 추가하고 관련 261건·최종 제출 및 transport 72건, source 3개 strict mypy·Ruff E/F/I·format 검증. 로컬 전체 최신 이미지 재생성, 장기 서비스 12개 healthy와 migration/log-init 종료 0·변경 source 3개 일치 확인 뒤 10월 1일 18:42:58 자연 발생 실패의 `failed/http_error/500`을 확인
- [x] 서버 철도 호출 중지 상태에서 위 로컬 진단을 수행하고 scheduler 중지 후 active·reserved·scheduled·rail queue·실행 중 예약 모두 0 확인, 데이터 volume을 보존한 전체 정상 종료와 빈 줄을 제외한 실행 서비스 0개 확인. 후속 수동 비교와 서버 단독 재배포를 기존 작업에 인계
- [ ] 같은 비밀번호로 직접 로그인에 성공하는 입력·클릭 경로와 자동 제출 HTTP 500의 차이를 특정. 앱 전용
  live Chrome의 수동 인증 인계는 확인했지만 자동 제출 실패의 근본 원인으로 소급하지 않음. 18:32~18:33
  로컬 설정 저장 503 세 건은 `login_response` 단계까지만 확인됐으며 새 예열 표본의 HTTP 500을 과거 요청의
  상세 사유로 소급하지 않음
- [x] v1.2.8 서버·로컬 전체 이미지 빌드·컨테이너 재생성, 자료 서비스와 두 adapter health·migration 및 log-init 종료 0, API·KORAIL adapter 관련 소스 12개 일치·화면 버전·HTTP 200을 확인. 자동 로그인 없는 최신 로컬 조회에서 12개 열차·공식 좌석 상태 24개를 읽었으며 검증 뒤 로컬 전체를 중지. 서버 동일 조회는 공식 업무 XHR HTTP 500으로 실패했고 기존 UNKNOWN 4건의 차단과 새 예약 0건을 보존
- [ ] 같은 비밀번호를 사용한 수동 로그인과 서버 자동 로그인 결과의 차이 및 진단 연결 없는 직접 조회 결과를 확인하고, 서버 로그인·실제 조회·공식 예약 내역·승인된 자동 예약을 다시 검증. v1.2.8 계정 비교 당시의 제한 가동과 이후 v1.2.9 전체 서비스 복구는 장애 기록에서 구분하며, 별도 사용자 브라우저의 로그인이나 서버 서비스 health를 서버 인증 성공으로 해석하지 않음. 서버 IP 문제나 저장 비밀번호의 불일치를 원인으로 확정하지 않음
- [x] v1.2.9 미결제 빈 목록의 정확한 `SUCC/P100`·공개 문구·빈 배열 조합을 판독하고 다른 코드·문구·실패 결과·비어 있지 않은 배열을 거부. 판독 112건·관련 확인 경로 264건과 Ruff·format·strict mypy 확인, 기존 UNKNOWN 상관 근거와 재제출 차단 유지
- [x] 사용자가 직접 로그인한 공홈의 현재 로그인 상태, 미결제 자연 발생 GET의 HTTP 200·정확한 `SUCC/P100` 빈 응답·발권 내역 없음 확인. 같은 세션의 10월 2일 대전→서울 22시 성인 1명 조회는 공식 업무 XHR HTTP 500으로 실패했으며 새 예약·결제는 실행하지 않음
- [x] 검증용 달력의 KST 현재 날짜·월말·연말·월 이동 교정과 브라우저 fixture 파일 70건(실제 Chrome 27건·단위 검증 43건), 동일 좌석 근거를 갖춘 SRT 확인 32건, 격리 fullstack 브라우저 1건·DB 상태 검증 확인. 격리 예약 시도 0건이며 실제 예약 성공으로 기록하지 않음
- [x] Pydoll 별도 Chrome에서 사용자 직접 입력 뒤 공식 로그인 상태 확인. 관측한 공식 POST 2개는 모두 HTTP 200이지만 요청별 역할은 미분류이며 로그인 2회로 기록하지 않음. 자동 로그인·조회·예약은 0회이며 저장 비밀번호와의 동일성은 다음 사용자 비교로 별도 확인
- [x] 사용자가 숨김 입력 비교 도구의 `true` 결과로 성공한 입력과 저장된 비밀번호의 동일성 확인. 계정 generation 4를 읽기 전용으로 비교하고 저장·교체하지 않았으며 분석 과정에 비밀번호 원문이나 자동 입력을 제공하지 않음
- [x] 공식 React 입력 구조의 로컬 재현에서 가상 비밀번호 4개·초기값 2개·입력 방식 2개의 16개 조합이 현재 production 제출 코드의 DOM·React 제출 상태와 일치함을 확인. 실제 철도사 요청 0회이며 입력 방식 변경을 원인 해결로 기록하지 않음
- [x] v1.2.9 전체 API 실행의 4,851건 통과·2건 실패·4건 skip을 확인하고 고정 날짜 fixture 실패 두 건의 조건 교정 뒤 해당 두 건을 재검증. 전체 Ruff E/F/I·format ratchet·strict mypy 171개 파일과 웹 977건·타입 검사·빌드 통과. formatter 대상 25개 경로의 적용 전후 AST 동일 및 allowlist 유지 확인
- [x] v1.2.9 서버·로컬 전체 이미지 빌드와 서버의 사전조건 검사·백업·관련 파일 12개 일치 설치 확인. 실행 이미지 최종 일치나 전체 서비스 정상 가동 완료로 해석하지 않음
- [x] 고정 날짜 교정 뒤 Playwright·Pydoll 두 테스트 파일 묶음 164건 통과·실패 및 skip 0건 확인. 실제 loopback 브라우저 37건을 포함하며 교정 후 전체 API 재실행의 성공으로 기록하지 않음
- [x] 연결 안내 보완 전 v1.2.9 첫 로컬 배포의 전체 프로필 강제 재생성, migration·log-init 종료 0·장기 서비스 12개 healthy·API/adapter 관련 소스 14개 일치·readyz와 웹 및 JS HTTP 200·푸터 1.2.9 확인. 10월 2일 대전→서울 22시 읽기 조회 12개 열차·공식 좌석 24개와 유일한 114편 일반실 available·특실 sold_out 확인. 새 예약 0건, active·reserved·scheduled·철도 큐·pending 모두 0 뒤 로컬 전체 정상 종료·실행 컨테이너 0개 확인
- [x] 연결 안내 보완 전 v1.2.9 첫 서버 배포의 전체 프로필 강제 재생성·종료 코드 0, 장기 서비스 12개 healthy·migration 및 log-init 종료 0·API/adapter 관련 소스 14개 일치·readyz와 웹 및 JS HTTP 200·푸터 1.2.9 확인 후 상시 운영 복구. 기존 UNKNOWN 시도와 차단 각 4건·새 예약 시도 및 pending 0건 보존
- [x] 서버 정상 provider session manager의 저장 계정 로그인에서 10월 1일 17:57 KST `login_response`·제출 실패 재현 확인. 계정 generation은 변경하지 않았으며 현재 인증 READY나 예약 성공으로 기록하지 않음
- [x] 배포된 v1.2.9 서버의 새 대기 화면에서 10월 2일 대전→서울 18시~다음 자정 성인 1명 일반실 조건으로 조회만 수행. 시간표 카드 40개와 114편 22:42~23:50 표시를 확인했지만 일반실·특실은 조회 지연·좌석 미확인이고 서버 공식 업무 XHR은 18:03:24 KST HTTP 500·열차 행 0개. 기존 UNKNOWN 차단 4건·새 예약 시도 및 pending 0건 재확인
- [x] 기본 HTML의 연결 안내·JavaScript 없는 동일 주소 재접속·외부 스타일 없는 표시와 React 정상 시작 시 교체를 구현. 회귀 3건 포함 최신 웹 100개 파일 980건·타입 검사·빌드·Sites 4건 통과, 격리 Chrome의 JS/CSS 차단에서 Tab 초점·Enter 재접속·44px·320px·CSS 200% 확대·가로 넘침 없음 확인. 서버를 시작하거나 캐시·인증·서비스 워커를 삭제하지 않으며 시간표·좌석 조회 성공을 합성하지 않음
- [x] 새 기본 HTML을 포함한 로컬 전체 프로필 빌드·강제 재생성, 장기 서비스 12개 healthy·migration 및 log-init 종료 0·API/adapter 관련 소스 14개 일치·readyz와 웹 및 JS HTTP 200·푸터 1.2.9 확인. 제공 HTML과 빌드 HTML의 줄바꿈 정규화 후 hash 일치 및 연결 안내 포함 확인. 실제 Chrome의 새 127.0.0.1 화면에서 앱·푸터·현재 JS와 React의 기본 안내 교체를 확인하고 active·reserved·scheduled·철도 큐·pending 모두 0건 확인
- [x] 새 기본 HTML을 포함한 서버 관련 파일 13개의 사전조건 검사·백업·일치 설치와 전체 이미지 10개 빌드 확인. 직접 로그인 비교 격리 중 핵심 서비스 4개만 실행하며 최신 이미지 전체 가동이나 철도사 인증 성공으로 기록하지 않음
- [x] 연결 안내와 후속 로그인 진단을 포함한 최신 로컬 검증 뒤 scheduler 중지·active·reserved·scheduled·철도 큐·pending 0을 확인하고 전체 stop 종료 0·빈 줄을 제외한 실행 서비스 0개 재확인. 로컬 중지 뒤 새 Chrome 탭의 캐시된 현재 앱은 흰 화면 없이 `서버 연결을 확인해 주세요`와 재확인 버튼 표시. 조회·예약·계정 조작 없이 접속 상태만 확인
- [x] 최신 선택 소스 17개를 서버에 사전조건 검사·백업 후 일치 설치하고 양쪽 전체 빌드·재생성·장기 서비스 12개 healthy·일회성 서비스 성공 종료·관련 소스와 실제 화면 일치 확인. 상세 근거는 [장애 기록](docs/INCIDENTS.md) 참고
- [x] 로컬 검증 후 작업·철도 큐·pending 0건과 전체 stop 명령 성공·실행 서비스 0개 확인. 개별 프로세스 종료와 명령 성공을 구분하고 당시 서버만 상시 운영 복구
- [x] 서버 복원 후 기존 UNKNOWN·재제출 차단 각각 4건·새 예약 시도 및 pending 0건 보존, 자연 발생 공식 로그인·조회 HTTP 500 확인. 배포 성공과 실제 인증 복구를 구분
- [x] v1.2.9 변경 main 커밋 `7d28f2a` push 및 해당 SHA의 브라우저 CI run `36842821221` 성공 확인. `verify-browser` 191건·fullstack 1건과 저장소 CI run `36842820988`의 PostgreSQL 경합 job 통과
- [x] `7d28f2a` 저장소 CI run `36842820988`의 전체 API 4,857건·약 682.61초 통과, Ruff E/F/I·format ratchet·strict mypy 171개 파일과 PostgreSQL job `110305887080` 성공 확인. 앞선 관련 164건 재검증과 구분한 해당 커밋의 전체 API 성공이며 후속 로그인 진단 변경까지 검증한 결과는 아님
- [x] `7d28f2a` 저장소 CI run `36842820988`의 웹 lint 실패가 `useTimetableSearch.ts:249`의 `react-hooks/set-state-in-effect` 오류 1개임을 확인하고 hook·기존 테스트 최소 수정. 진행 상태의 검색 조건·표시·활성 문맥과 조건부 렌더 초기화·idle 파생, cleanup의 타이머·늦은 응답 취소를 적용하고 500ms·3초·query key stale 차단과 실제 공식 요청 수 유지
- [x] 회귀 2건 포함 전체 웹 Vitest 100개 파일 982건·67.52초, lint 오류 0개·기존 경고 9개, 타입 검사·빌드 9.76초·Sites 4건·diff 검사 통과. 새 JS `index-B_4sht5k.js`·CSS 동일 확인
- [x] `f149fba` 저장소·브라우저 CI 전체 성공 확인. 전체 API 4,869건·웹 982건·브라우저 191건·격리 fullstack 1건과 lint·타입 검사·빌드·E2E·Sites·PostgreSQL 검증 통과. 앞선 `7d28f2a` 실패와 별도 결과이며 실계정 성공을 뜻하지 않음
- [x] 사용자 직접 입력 로그인 성공과 자동 입력 경로의 공식 POST 500 비교 확인. 입력 경로 비교가 인증을 복구하지 못했으며 운영 코드에는 적용하지 않음
- [x] 입력 유지 시간·초점 동작 비교의 제출 전 입력 불일치 차단과 가상 HTML 입력 검증 확인. 공식 HTTP 실패·인증 복구로 해석하지 않으며 운영 코드에는 적용하지 않음
- [x] 빈 공식 폼의 공개 가상 키보드 접근성 라벨을 후속 점검에서 실제 관측하고 소유 Chrome 정리 확인. 공식 POST·자격증명 입력·로그인·조회·예약은 0회이며 실제 가상 키보드 인증은 미검증
- [ ] 가상 키보드 입력의 실제 인증 동작을 확인. 빈 폼 표시와 라벨 관측만으로 로그인 성공을 완료 처리하지 않음
- [x] 후속 진단 전 서버 호출 서비스 중지·작업과 철도 큐 0건을 확인하고 핵심 네 서비스만 실행하는 임시 격리·로컬 실행 서비스 0개 유지
- [x] 개별 입력 비교 뒤 서버 전체 프로필을 강제 재생성해 12개 장기 서비스 health·준비 상태·최신 소스 14개와 웹 응답을 확인하고 서버만 상시 운영 재개. 철도사 기능 복구와 구분함
- [x] 사용자 직접 입력과 새 임시 자동화 profile의 차이를 단일 보호 요소로 추정하지 않고, 앱 전용 영속
  profile의 `dedicated_auto`로 무인 자동 로그인 READY를 확인. 현재 계정 generation과 재제출 차단을 보존하고
  adapter 재시작 뒤 공식 세션 자동 복구까지 검증. 세부 근거는 [장애 기록](docs/INCIDENTS.md) 참고
- [x] 인증용 영속 profile과 읽기 검색 profile의 충돌을 수정하고 두 자동·수동 모드 회귀를 추가. 전체 재배포
  뒤 무인 자동 로그인 READY 상태를 유지하며 서울→부산 열차 16편을 7.4초에 공식 조회하고, 조회 Chrome
  종료 뒤 계정 세대 3의 인증 세션이 계속 재사용 가능한 것을 확인
- [ ] 현재 공식 내역·기존 계정 generation·정상 rearm 조건을 충족한 승인 대상만 1회 자동 예약과 공식
  결제 필요 상태까지 검증. 수동 브라우저의 빈 내역만으로 재제출 fence를 해제하지 않음
- [ ] 2026년 9월 1일 고속철도 통합 이후의 SRT provider 정책 결정. 현재 SRTrain 2.6.7 조회는 수서→부산
  공식 원시 34편 중 새 코드 `0A` 13편과 KTX 계열을 SRT로 인정하지 않아 0편을 반환함. `0A`를 임의로
  매핑하지 말고 새 서비스 날짜를 KORAIL provider로 이관할지 SRT provider를 종료할지 정한 뒤 구현·검증
- [ ] 코레일이 공지 modal·content·닫기 버튼 구조 자체를 변경할 때 구조 미확인 상태로 중단하고 닫힌 진단만 남는지 자연 발생 표본에서 확인. 내용 갱신만으로 재설정을 요구하지 않음
- [ ] 배포 뒤 여러 날의 Chrome 프로세스 수와 로그인한 사용자 브라우저의 접속 대기 상태 표시를 확인. 배포 직후 읽기 조회 1건 뒤 sidecar는 약 700MiB·116개 작업 단위였음
- [ ] 출발 시각이 지난 활성 대기가 `provider_unavailable` 오류를 반복하지 않고 경과 상태로 정리되는지 확인. 2026년 9월 17일 19시 표본에서 이미 출발한 KTX 60 특실 1건이 잔여 오류를 전부 차지했음
- [ ] 잘린 열차 목록을 화면에서도 알 수 있도록 API 응답에 목록 완전성을 싣고 `일부 열차를 불러오지 못했습니다` 안내를 표시하는 후속 작업
- [ ] 브라우저 전용 관측으로 전환된 상태에서 같은 route·날짜 활성 대기가 coordinator 단일 실행을 공유해 `next_check_at`이 계속 전진하고, 관측 주기 지연이 알림 적시성을 해치지 않는지 실제 운영 표본에서 확인
- [ ] Oracle에서 결제기한 없는 활성 SRT `PAYMENT_REQUIRED`가 4~6회 읽기 전용 확인으로 재개되고, 정확한 전체 좌석 상관 없이는 paid·unpaid로 잘못 확정되지 않는지 확인. 기존 count 3 표본은 배포 직후 과거 watch 만료가 먼저 적용되어 활성 운영 표본으로 검증할 수 없었음
- [ ] 실제 철도사 계정에서 TTL을 넘는 장시간 로그인 session 유지와 sidecar 재시작 뒤 자동 재예열 확인
- [ ] 실제 KORAIL 계정에서 로그인 session 만료 순간의 즉시 재로그인과, `korail-browser-adapter`를 정지했다가 다시 올렸을 때 5~60초 backoff로 1분 안에 재인증되는지 확인
- [ ] 자격증명 거부가 실제로 반복될 때 revision당 5회에서 자동 복구가 멈추고 계정 잠금이나 보호 응답으로 악화되지 않는지 운영 표본에서 확인
- [ ] Oracle 재가동 전에 같은 KORAIL 계정을 사용하는 로컬 scheduler·worker를 drain한 뒤 API provider session manager·sidecar를 포함한 Compose profile 전체를 volume 보존 상태로 정지하고 단일 활성 배포를 유지하며, hotfix 배포 뒤 자연 발생 예약에서 예약 직전 probe·필요 시 fresh login·불확실 session 폐기·fresh reconciliation과 공식 자동 배정 좌석 표시를 끝까지 확인. 11월 3일 Oracle 재배포는 사용자 결정으로 로컬을 멈추지 않고 두 환경 모두 자동 로그인을 켠 채 진행해 단일 활성 배포 조건은 충족하지 않음
- [x] 2026년 8월 17일 Oracle 00:56 KORAIL 70편과 로컬 01:00 KORAIL 107편에서 `session_keepalive`가 예약 control 전 0.5초 안에 실패하고 progress·click이 없음을 분리 확인했으며, 중간의 로컬 fresh 예매 성공과 Oracle 재로그인 뒤 로컬 session 무효화로 동일 계정 이중 실행 충돌을 확인하고 로컬 전체 Compose profile을 queue 0·volume 보존 상태로 정지
- [ ] 실제 SRT 혼잡 시간대에 접속 대기 진입→통과→조회 재개 또는 caller timeout→late 종료 로그 순서와 비밀값 미노출 확인
- [ ] 새 60/90초 timeout과 UUID correlation 배포 뒤 실제 SRT 혼잡 시간대에서 조기 caller 실패 감소, queue→query→late 종료의 동일 `provider_call_id`와 secret-free 로그 확인
- [x] Playwright v1.55.0 Chromium seccomp 프로필과 최소 `SYS_CHROOT` capability를 KORAIL adapter에만 적용하고 `pwuser`·읽기 전용 루트·`cap_drop: ALL`·`no-new-privileges`를 보존한 재배포 확인
- [x] Chromium 기동 인자에서 `--no-sandbox` 기본 제거(코레일 -8002 거부 실측 대응): canonical gate와 직접 CDP가
  `KORAIL_BROWSER_DISABLE_SANDBOX`·격리 테스트 env가 정확한 `true`일 때만 플래그를 1회 추가하고 argv 마스킹
  allowlist에 `--disable-blink-features=AutomationControlled`·`--no-first-run`·`--no-default-browser-check`를
  추가. launch·lifecycle·direct CDP·모듈 경계 스위트 800건 exit 0
- [x] OCI ARM64 네이티브 환경에서 KORAIL sidecar `/readyz`와 보호 응답 뒤 HTTP 423 cooldown·fail-closed 동작 확인
- [x] OCI ARM64 네이티브 환경의 Pydoll GUI/non-headless 1회 읽기 조회에서 서울→부산 열차 13개와 좌석 상태 판독, page·desktop 캡처 확인
- [x] 기본 배포를 noVNC listener 없는 내부 Xvfb Pydoll non-headless 모드로 전환하고 전체 재배포 뒤 sidecar HTTP 경계의 서울→부산 열차 13개·좌석 상태 판독 확인
- [x] 격리된 OCI ARM64 clean clone의 빈 DB 최초 설치에서 KORAIL 서울→부산 13개와 SRT 수서→부산 12개 읽기 조회를 각각 1회 확인
- [ ] 선택 가능한 headless KORAIL sidecar가 보호 신호 없이 안정적으로 성공하는 환경과 GUI 실행의 응답 차이 판정
- [ ] 실제 KORAIL·SRT 예매 진행 중 단계적 재배포에서 작업 완료 또는 안전한 재조정과 상태 연속성 확인
- [ ] 네이티브 Ubuntu에서 단계적 재배포의 drain·실패 복구와 재부팅 뒤 볼륨·로그 권한·데이터 유지 확인
- [ ] Linux 별도 인스턴스에서 암호화 백업 생성과 복원 round-trip 확인
- [ ] 보호 응답과 호출 제한 뒤 정상 복구 확인
- [ ] 자동화 은닉 플래그(`--disable-blink-features=AutomationControlled`)와 보호 승격 대기(6h→12h→24시간)
  배포 뒤 실 로그에서 `macro_err1` 발생 감소와 `navigator.webdriver` 미노출 확인(운영 관측 전, 미검증)
- [ ] `--no-sandbox` 기본 제거 배포 뒤 `KORAIL Chromium launch argv` 로그에 `--no-sandbox` 없이 기동하는지,
  같은 로그에 신규 allowlist 플래그들이 마스킹 없이 나타나는지, 코레일 자동 로그인이 `-8002/macro_err1`
  없이 통과하는지 실 로그로 확인(어댑터 이미지 재빌드·GUI 모드 실검증은 리드 계획, 미검증)
- [ ] 철도 계정 연결 해제 뒤 게이트 초기화 실환경 확인: 대시보드 연결 해제 후 새 로그인이 대기·승격
  단계·제출 마커 만료를 기다리지 않고 즉시 저장 통과, 재보호 시 새 세대로서 다시 백오프 누적으로
  저장되는지 확인(운영 관측 전, 미검증)

## 2026년 10월 1일 로그인 후속 수정

- [x] 서버 caller·API·adapter를 중지하고 작업·철도 큐·pending 0과 로컬 전체 중지를 확인한 뒤 저장 계정 세대 4의 선택된 탭·빈 칸 유지 비교 수행. 공식 XHR 두 건의 HTTP 200·완료와 후속 공개 로그인 표시를 확인하고 소유 Chrome 종료
- [x] 입력 준비·제출 전 일치 가드 회귀 23건과 여러 요청 완료·인증·콜백 정리 138건, strict mypy 171개 파일·전체 API Ruff 확인. await 중 완료된 뒤늦은 요청도 내부 그룹 revision으로 식별해 과거 인증 양성·음성을 버리고 1회 세션 확인·기존 세대·예약 차단 유지
- [x] 최신 로컬 전체 배포의 운영 Chromium에서 입력 대체 없이 기존 휴대전화 세대 3 자동 인증·실제 sidecar READY·세대 일치·재사용 가능 확인. 서버의 회원번호 세대 4와 구분함
- [x] 후속 Windows 원본 입력 표본의 현재 요소·초점·빈 값과 소유 이벤트 수집기 boolean을 함께 확인. 타이핑 뒤에도 두 칸이 비어 있어 POST 전에 차단됐으며 입력 대체·강제 제출·예약을 하지 않고 소유 Chrome 종료
- [x] v1.2.10 커밋 5ee11a4의 저장소 CI 전체 성공: API 4,926건·웹 982건·브라우저 여정 16건, strict mypy 171개 파일·Ruff·format ratchet·웹 typecheck·build 및 PostgreSQL fencing 확인. 실제 서버 인증·조회·예약 복구와 구분
- [x] v1.2.10 로컬 전체 config·build·강제 재생성·12개 healthy·migration/log-init 종료 0·API와 adapter 소스 14개·웹/JS/readyz HTTP 200·화면 버전 확인. 실제 공식 열차 12개·좌석 24개·114편 일반실 available 및 큐·작업·pending 0 확인 후 전체 중지
- [x] v1.2.10 서버 전체 config·build·강제 재생성·12개 healthy·migration/log-init 종료 0·API와 adapter 소스 14개·웹/JS/readyz HTTP 200·화면 버전 확인. 현재 세대 4 actor stale와 공식 조회·로그인 HTTP 500을 기능 미복구로 구분하고 UNKNOWN 4건·차단 4건·새 예약 및 pending 0 보존
- [x] 060703f 브라우저 CI 191건과 격리 fullstack 1건 통과. 저장소 CI와 실패 작업 재실행은 각각 API 4,925건 통과·첫 Chromium 기동 실패 1건. DOM 접근 전 시작 실패를 확인했고 호스트의 Chrome fallback 선택은 소스·환경에 따른 추론이며 실제 실행 경로는 미확인. 설치된 fixture Chromium 경로를 CI에 명시했고 수정 후 전체 성공은 별도 검증으로 유지
- [x] 다른 서버 철도 호출을 중지하고 오류 후 300초 이상 기다린 세대 4 로그인 1회 비교에서 두 필드의 현재 요소·저장값 일치, 키 명령 정상 응답, 신뢰된 입력·제출 이벤트와 버튼 가림 없음 확인. 공식 POST 200 완료·500 완료와 제출 실패를 확인하고 소유 자원 종료·서버 12개 healthy 복원·기존 차단 및 새 예약 0 보존
- [x] 서버의 별도 Chrome에서 직접 회원번호·비밀번호 입력 후 로그인 버튼을 눌렀고 통신 오류였다는 사용자 최종 확인과 공식 POST HTTP 500 완료 확인. 자동 입력·클릭·자격증명 판독 0, 소유 자원 종료·서버 12개 healthy 복원·로컬 전체 중지. PC 직접 로그인 성공과 구분
- [x] 로컬에서 실제 READY였던 휴대전화 세대 3을 서버 임시 Chrome에서 현재 입력 경로로 1회 비교. 입력 일치·신뢰된 입력/제출·POST 200 완료와 500 완료·페이지 준비 단계 예외 수신 확인. 계정·운영 세대 4·registry·예약 차단 변경 없이 자원 종료·서버 12개 healthy·UNKNOWN 및 차단 각 4·새 예약/pending 0·로컬 전체 중지 확인
- [ ] 서버의 현재 세대 인증·공식 좌석 조회·예약 내역 확인 후 원래 승인 대기를 정상 rearm하고 114편 일반실 1명 결제 전 자동 예약 확인. 로컬은 검증 후 전체 중지하고 서버 상시 운영 복구

## 2026년 10월 2일 로그인 페이지 초기화 관측

- [x] 서버의 다른 철도 호출을 중지하고 큐·pending 0과 오류 후 300초를 확인한 뒤 계정 입력 없는 공식 로그인 페이지 1회·최대 20초 관측. 자연 발생 POST 200 완료 한 건과 종류 미확정 예외 이벤트를 기록하고 실제 인증 성공·HTTP 500 원인으로 올리지 않음
- [x] 같은 로컬 수집은 페이지 이동 중 전송 오류로 중단돼 비교 불가로 기록. 두 수집의 소유 Chrome·프로세스·컨테이너 종료, 서버 12개 healthy 복원과 로컬 전체 중지 확인
- [x] 전송 오류 시 중단 정책 `stop_all_unchanged`를 유지한 후속 로컬 1회·최대 20초 관측 완료. 계정 판독·입력·로그인 클릭·인증 헤더 확인·열차 조회·예약 0, 자연 발생 POST 200 완료 1건·전송 실패 0건 확인. 예외 이벤트의 큰 분류는 서버와 같지만 객체·종류 미확정으로 같은 예외나 HTTP 500 원인으로 단정하지 않음. 소유 Chrome·프로세스·컨테이너 종료와 로컬 실행 서비스 0개 확인
- [x] 공식 요청·계정 판독 없는 실행 환경 확인에서 서버 aarch64·로컬 x86_64와 설정된 Chrome 경로 `/usr/bin/google-chrome`, Google Chrome 151.0.7922.108·Python 3.12.3·Pydoll 2.23.1의 일치 확인. 로컬 메타데이터 컨테이너는 네트워크 없이 실행 후 종료하고 정상 서비스 0개 유지. 버전 표시의 일치를 아키텍처 원인 확정이나 인증 복구로 해석하지 않음
- [x] 설치 Pydoll 이벤트·응답 wrapper와 CDP의 선택 예외 객체 계약을 코드·가짜 이벤트로 대조. wrapper 오류를 찾지 못했고 예외 객체 없는 적법 이벤트도 같은 미확정 분류를 재현함. 실제 철도사·브라우저 호출 0
- [ ] 코레일에 서버 직접 로그인 HTTP 500의 오류 시각·환경을 전달하고 오류 원인 및 지원 조건 확인. 문의 초안 준비·사용자 확인 요청만 완료했으며 전달·회신은 미확인
- [ ] 재현되지 않은 최초 로컬 전송 오류의 자원 종류·원인 확인 및 서버의 현재 세대 인증·공식 좌석 조회·원래 승인 대기의 결제 전 자동 예약 검증

## 2026년 10월 2일 21시 30분 오프라인 표준 브라우저 기능 확인

- [x] 서버 ARM64·로컬 AMD64의 현재 운영 이미지와 GUI·샌드박스 계약을 유지한 network-none 소유 컨테이너에서 컨테이너 내부 로컬 테스트 페이지의 보안 컨텍스트와 공개 SHA-256 알려진 값·AES-128-GCM 알려진 값 및 복호화·WASM compile/instantiate/함수 결과 42 확인. 공식 요청·계정 및 저장소 판독·입력·조회·예약 0
- [x] 두 표본의 브라우저 cleanup 세 boolean, 소유 컨테이너 정지·삭제와 정상 서비스 목록 보존 확인. 서버 첫 준비의 `CAP_SYS_CHROOT`/`SYS_CHROOT` 표기 차이만 진단 controller에서 두 단일 목록으로 허용했고 Chrome 시작 전 가드 실패와 실제 검사 성공을 구분. 운영 설정·권한·보호 코드 변경 0
- [x] 21:30:48 KST 읽기 전용 재검증에서 서버 12개 healthy·migration/log-init 종료 0·로컬 실행 0과 UNKNOWN 및 차단 각 4·pending/새 시도 0 확인. 기존 재시도 대기 정책에 따른 로그의 인증 21:18:35·조회 21:28:11 HTTP 500과 현재 세대 4 stale·재사용 불가를 기록하고 표준 기능 성공을 인증·조회 복구로 올리지 않음
- [ ] 현재 세대 4 인증·공식 좌석 조회·공식 예약 부재 확인 뒤 정상 rearm과 승인된 114편 일반실 성인 1명 결제 전 자동 예약 검증. 문의 전달·회신은 미확인이며 문의가 어렵다는 사용자 판단을 존중
- 21:43 KST 재점검에서도 현재 세대 4 stale·재사용 불가와 공식 로그인·조회 HTTP 500이 지속됐습니다. 현재 근거로 적용할 추가 수정안은 찾지 못해 복구 목표는 차단 상태입니다. 공식 오류 원인 정보나 응답 상태 변화 뒤 위 미완료 검증을 재개합니다.
- 22:47 KST에는 승인된 114편 22:42 출발 시각이 경과해 새 예약 검증 대상을 요청했습니다. 서버의 인증·조회 500과 세대 4 stale, 기존 차단 각 4건·새 시도/pending 0은 유지됐습니다. 로컬 Docker 엔진·Desktop/backend는 현재 관측되지 않아 앞서 검증한 실행 0과 이번 조회 불가를 구분합니다.

## 2026년 10월 2일 07시 서버 컨테이너 Chrome 환경 비교

- [x] 계정 판독·입력·로그인·좌석 조회·예약 없이 서버의 공개 로그인 페이지 한 번·최대 20초 관측. 보안 컨텍스트·Crypto/Web Crypto·WASM·WebSocket·storage API 존재와 쿠키 활성·visible·입력 전 초점 false·locale/timezone/viewport 확인. 자연 발생 POST 200 완료 1건·전송 실패 0건과 소유 자원 정리·서버 12개 healthy 복원 확인. API 존재와 실제 기능 동작을 구분
- [x] 같은 로컬 환경 비교의 공식 사이트 밖 Document canceled·aborted와 기존 중단 정책 유지 확인. 환경 RPC 미관측으로 기준선 비교 미완료 기록, POST 200 완료 1건과 소유 Chrome·프로세스·컨테이너 종료·로컬 정상 서비스 0개 확인. 과거 00시 전송 실패의 원인으로 소급하지 않음
- [x] 다른 초기 Document를 분리하는 새 소유 `about:blank` 탭의 로컬 후속 관측 1회 완료. 교체한 기존 탭 잔존 차단과 전송 오류 시 중단 정책을 유지한 채 환경 RPC·서버와 같은 15개 필드·POST 200 완료 1건·전송 실패 0건·소유 자원 종료·로컬 정상 서비스 0개 확인. 서버 초기 탭과 준비 조건이 달라 필드값 일치만 비교하고 최초 취소·과거 00시 오류 원인으로 소급하지 않음
- [ ] 현재 계정 세대 4 인증·공식 좌석 조회·공식 예약 부재 확인 후 정상 rearm과 114편 일반실 성인 1명 결제 전 자동 예약 검증. 문의 전달·공식 회신도 미확인

## 2026년 10월 3일 DAYBREAK 독립 분석

- [x] 실제 DAYBREAK 모델의 최신 독립 검토와 기록 대조 완료. 서버 환경의 공식 실패·비밀번호 단독 원인 가설·게스트 부팅과 Docker 대기 실패를 구분하며 CPU·IP와 근본 원인은 미확정
- [x] 별도 소스 검토로 인증과 조회의 대기 정책이 각각 존재하지만 교차 차단하지 않는 결함 확인. 약 20분 전체 중지 후에도 fresh 500이 남아 이 결함을 근본 원인으로 단정하지 않음
- [x] 초기 서버 에뮬레이션 준비를 읽기 전용 확인: 당시 aarch64·x86 QEMU 미등록·확인된 Buildx 플랫폼 arm64. 이 첫 확인에서는 호스트 binfmt 등록·AMD64 Chrome 실행·platform 변경을 하지 않았으며 후속 격리 준비와 구분
- [x] 최초 local 준비 abort·server 관측 한도 종료를 비교 불완료로 보존하고, 양쪽 새 소유 about:blank 탭·이전 탭 잔존 0·관측 한도 보완·300초 대기 뒤 같은 10월 3일 대전→서울 22시 익명 UI 조회를 각각 1회 비교. 서버 공식 업무 500 완료·0행, 로컬 200 완료·열차 10개 확인
- [x] 후속 업무 응답의 HTTP/1.1·TLS 1.2·AES-CBC 계열·IPv4·연결 재사용·cache/SW 미사용 일치와 고정 header 이름 차이 관측. 요청 header·endpoint 동일성·ClientHello·cookie 연속성은 미관측이며 근본 원인 확정으로 올리지 않음. 계정·로그인·예약·본문·화면 캡처 0과 양쪽 소유 브라우저·컨테이너 정리 확인
- [x] 후속 표본을 DAYBREAK로 다시 독립 검토하고 서버 profile 복원·12개 healthy·migration/log-init 종료 0·운영 소스 14개·웹/JS/readyz 200·로컬 정상 서비스 0 확인. 현재 세대 4 stale와 01:59:06 일반 예열 HTTP 500, 기존 차단 각 4·pending/새 시도 0을 기능 미복구로 구분
- [x] AMD64 오프라인 진단 뒤 수동 운영 복원에서 최근 운영 인증 5xx의 900초와 이전 소유 조회 5xx의 300초 중 가장 늦은 재개 시각을 충족한 뒤 시작. 앞선 전송 비교 복원에서는 추가 대기를 하지 않았던 기록과 구분하며 자동 공통 대기 구현 완료로 올리지 않음
- [x] 로컬 실제 조회에 사용한 AMD64 이미지의 태그 없는 archive에서 OCI root→실행 manifest→config/layers 원문 지문·크기·호환 목록 연결, 서버 전송 지문과 overlay2 load의 고정 config ID 확인. 운영 이미지·platform 변경 없음
- [x] 같은 서버의 네트워크 없는 소유 컨테이너에서 실행 아키텍처·Chrome/Python/Pydoll 버전·소스 14개 일치 확인. 브라우저 시작 실패와 표준 연산 미관측으로 공식 조회 조건을 충족하지 못한 결과, 소유 브라우저·컨테이너 정리와 서비스 목록 보존 확인. 공식 요청·로그인·예약 0
- [x] 소유 QEMU 등록만 해제하고 기존 Python 등록·전역 binfmt 상태를 정확히 복원해 전후 기준선 지문 일치 확인. 서버 진단 이미지·새 installer 참조·원격 및 로컬 archive 정리, 로컬 원래 이미지 보존 확인
- [x] 최종 서버 12개 healthy·migration/log-init 종료 0·운영 소스 14개·웹/JS 200·v1.2.10 일치·로컬 실행 0, 현재 세대 4 STALE·재사용 불가와 UNKNOWN/차단 각 4·pending/새 시도 0 확인. 복원 뒤 02:36:48 KST 예열 HTTP 500으로 기능 미복구 유지
- [x] 인증·조회가 서로의 대기를 확인하지 않는 결함의 공통 provider 대기 구현과 관련 회귀 완료. 아래 v1.2.11 검증을 참고하며 전체 배포·공식 기능 복구는 별도 미완료로 유지
- [ ] 같은 서버·egress의 ARM64/AMD64 공식 업무 비교. AMD64 오프라인 브라우저 시작 실패로 선행 검증을 통과하지 못해 공식 조회는 미실행이며 원인 확정·배제와 구분. 에뮬레이션·패키지 차이도 고려
- [ ] 새 예약 검증 대상 확정과 서버 현재 세대 4 인증·공식 좌석 조회·공식 미결제 및 발권 부재 확인 뒤 정상 rearm·결제 전 자동 예약 검증. 이전 10월 2일 114편 22:42 승인은 출발 시각 경과로 실행하지 않음

## 2026년 10월 3일 KORAIL 공통 대기 보강 (v1.2.11)

- [x] API·worker·공유 브라우저에 인증값 없는 고정 Redis key의 공통 대기 연결. cache 이전과 잠금·gate 이후 재확인, 실제 로그인 5xx 300→600→900초·조회 5xx 최소 300초·보호 최소 900초의 최댓값 보존 구현
- [x] 실제 제출 실패와 실행 전 생략의 별도 DTO·예외·재시도 시간 계약 및 저장소 오류 시 공식 호출 차단 회귀. 계정 세대 변경·조회 성공으로 대기 삭제하지 않으며 새 공식 인증 성공은 실패 횟수만 초기화
- [x] 제한 Redis 계정·내부 provider-state 망·브라우저 PostgreSQL 망 미연결·tmpfs ACL 재생성 설정. 격리 Redis에서 실제 Lua 정책·AOF 재시작 대기 보존·제한 계정 재생성과 다른 key 접근 거부 확인. 운영 데이터·공식 철도 요청 0 및 소유 fixture 자원 정리
- [x] sidecar /readyz의 매 요청 공통 대기 저장소 검사. 정상 장애/보호 대기는 준비 상태 200, 저장소/ACL/인증 설정 오류는 no-store 503 not_ready 및 복구 재검사 회귀 5건 포함 HTTP/core/runtime 46건 통과. 비실험 구성의 선택 설정과 experimental-rail의 필수 비밀값 구분
- [x] 저장 실패의 프로세스 내 관측을 다음 접근 전에 max로 복구 저장하는 회귀와, 저장 확정 전 프로세스 재시작의 미저장 관측 유실 한계 문서화
- [x] 진행·클릭 근거 없는 이번 최신 PENDING 등록만 같은 계정 세대·작업·대상·시도에서 되돌리는 회귀. 기존 UNKNOWN·재제출 차단 보존, 대기 후 새 좌석 조회 필수, 최초 확인 생략은 UNKNOWN 유지·후속 확인 생략은 횟수 예산 미소모
- [x] 코어 회귀 258건(기존 fullstack 조건 1건 제외)·owner/저장소 묶음 80건·예약 실행/worker 46건·Main/worker 조립 및 API 86건 통과. 서로 겹치는 묶음은 합산하지 않음
- [x] 프로젝트 고정 Ruff 0.12.12 전체 API 검사·기존 형식 예외 25개를 보존한 format ratchet·strict mypy 171개 파일 통과
- [x] 업데이트 노트와 화면의 v1.2.11·2026-10-03(토) 일치 및 appRelease 회귀 7건 통과
- [x] DAYBREAK 실제 모델 분석과 새 로컬·서버 egress 교차 진단의 loopback fixture 검증. 이 준비 검증의 공식 요청 0이며 실제 비교·원인 확정과 구분
- [x] 전체 API 첫 실행의 구조 계약 회귀 11건을 수정하고 후속 전체 실행 5,035건 통과·4건 skip·경고 1건 확인. 전체 실행은 최종 readyz 코드 수정 전 수집한 범위이며 마지막 변경은 별도 HTTP/core/runtime 46건(준비 상태 회귀 5건 포함)으로 검증
- [x] 커밋 `712dffcbf8d5a6ad32787bfed6b3a4a344bf9f93`의 [저장소 CI](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37054493027)·[브라우저 CI](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37054493135) 성공 확인. 전체 API 5,044건·경고 1건(620.58초), Ruff·mypy 171개 파일·웹 100개 파일/982건·웹 E2E 16건·PostgreSQL fencing과 fixture 브라우저 194건·경고 1건·fullstack E2E 1건 통과. 로컬 5,035건의 수집 시점과 구분하며 실제 공식 로그인·좌석·예약 성공으로 기록하지 않음
- [x] 웹 typecheck·982건 테스트·build·Sites 4건과 Compose 구성 검사 통과. 고정 Ruff 전체·format ratchet·strict mypy 재확인 통과
- [x] 로컬 AMD64를 같은 서버 browser-egress 망으로 연결한 익명 실제 비교 1회와 소유 자원 정리. 일반 페이지 GET 200·완료 뒤 외부 리소스 두 건 실패로 open_general 중단, 조회 제출·업무 POST·로그인·예약·계정 판독 0. 조건 비교 불가로 원인 확정·배제하지 않음
- [x] 실행문 전 파싱 오류의 첫 진단은 공식 요청 0으로 별도 보존하고 loopback 준비 검증과 실제 비교를 구분. 진단 당시 서버 네 서비스 격리·로컬 전체 중지·계정 세대 4와 기존 UNKNOWN/차단 각 4건 보존 확인
- [x] v1.2.11 최신 소스로 양쪽 사용 프로필 전체 build 종료 0·강제 재생성·장기 12개 healthy·migration/log-init 종료 0·실행 소스 30개 hash·푸터 버전 일치·제한 Redis 계정 실측 확인. startup 오류 없음, 로컬 세대 3·서버 세대 4·기존 UNKNOWN/차단과 새 예약 시도 0 보존. 검증 후 로컬 전체 중지 0·서버 12개 상시 운영
- [x] 서버 기존 일반 안내 허용 정책의 auto_action을 정규화된 true로 적용 확인. 전체 프로필 config·build 종료 0·강제 재생성·장기 12개 healthy·일회성 작업 종료 0·소스 30개/푸터/제한 Redis 계정과 기존 차단 4·새 시도 0 재확인. startup의 traceback/Redis ACL/browser readiness 오류 없음·로컬 실행 0 유지
- [x] 현재 ARM64 이미지와 9월 23일·8월 9일 이미지 후보의 오프라인 선택 메타데이터 비교. 실제 Chrome binary·OpenSSL ssl/crypto·NSS·NSPR·glibc 파일 hash와 관측 패키지 5개 버전 일치, 선택 범위 완료 receipt 3개 확인. 초기 package 파서 오류의 부분 결과와 구분하며 과거 성공 image ID 증명은 없음
- [x] 위 비교의 immutable·네트워크 없음·비루트·읽기 전용·Python entrypoint·healthcheck 없음·환경값 복제 없음 경계와 Chrome 실행/공식 요청/계정 판독 0·임시 컨테이너 정리 확인. 서버 12개/로컬 0 유지 및 stdout/stderr 합친 closed startup 오류 재검사 0
- [x] 추가 공식 요청 없이 정상 예열 로그에서 10월 3일 04:24:07 KST의 자연 발생 로그인 http_error 500 재발 확인. 제한 Redis 계정의 고정 key 읽기로 provider_unavailable·실패 횟수 3회·남은 대기 810초를 확인하고 기존 UNKNOWN/차단 각 4건·새 시도/진행 중 등록 0·서버 서비스 12개·로컬 0 재확인. 공통 900초 대기의 작동을 실제 기능 복구로 기록하지 않음
- [x] DAYBREAK 후속 검토에서 서로 다른 로컬 실패와 자동 POST 두 건 200·공식 로그인 표시 양성 표본을 분리하고 서버 수동/회원번호/휴대전화 500을 재확인. 입력 드라이버 단독 원인·전면 ARM 암호화 고장·이미지 업데이트 원인으로 단정하지 않음
- [x] 정상 예열의 04:39:17·04:54:25 공식 HTTP 500과 04:56 제한 Redis의 실패 횟수 3회·남은 대기 794초를 읽기 전용으로 확인. 계정 세대 4·기존 UNKNOWN/차단 각 4·새 시도/PENDING 0·서버 12개/로컬 0 보존
- [x] 자연 요청 관측의 `no_target`을 미관측으로 보존하고, 서버 공개 Chrome wrapper의 실행 이름 보존과 진단 파서의 `google-chrome` 누락을 확인·순수 회귀 수정. 연결·CDP 명령·입력·탐색·브라우저 실행·본문 읽기·예약 제출 0이며 공식 HTTP 500 원인과 구분
- [x] 진단 도구 보완 뒤 정상 예열의 공식 POST가 같은 기준 frame/loader에서 HTTP 500 응답·전송 완료된 것을 실제 관측. 자체 소켓 명령 3회 외 입력·탐색·실행·본문 읽기·닫기·재연결 0이며 이전 빈 기록과 구분. 상세 근거는 [장애 기록](docs/INCIDENTS.md#입력-없이-관측한-공식-post-완료) 참조
- [x] 최신 문서 커밋 `10e1478d8bd75fd3a7544241eb2a43acd7e7f47c`의 [저장소 CI 37057525861](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37057525861) 성공 확인. 앞선 `712dffc` 기능 커밋의 두 CI 성공을 보존하며 실제 공식 기능 복구와 구분
- [x] QEMU 비교 준비에서 서명된 Ubuntu 파일의 다운로드·해시 검증과 helper 순수 테스트 10건 통과. 실제 VM·Chrome 실행과 구분
- [x] V2 자연 요청의 같은 기준 frame/loader·POST 500 전송 완료와 기본 header 이름·사용자 활성화 표시 관측. 값·본문·호출 스택은 읽지 않았으며 현재 문맥과 실제 사람 클릭 입증은 아님
- [x] QEMU 비교 이미지 재빌드와 초기화 schema·ISO·overlay·고정 SSH 지문 확인, 소유 준비 컨테이너 정리. 초기 schema 실패와 보완 근거는 [장애 기록](docs/INCIDENTS.md#최신-ci와-qemu-비교-준비-범위) 참조
- [x] 후속 진단 전 strict drain의 active/reserved/scheduled/철도 큐/pending 모두 0과 소스 30개·계정 세대 4·기존 차단 보존 확인. caller 8개 중지 후 서버 핵심 4개·로컬 0
- [x] 소유 QEMU VM의 x86 Ubuntu 24·cloud-init·Docker 29.1.3 준비와 binfmt 미사용 확인. 정상 종료·재사용 검증 실패를 별도 보존하고 소유 외부 컨테이너 정리 확인; Chrome·철도 요청 0
- [ ] 현재 frame/loader/context와 역할·단계 확인. V2에서도 기준 frame/loader와 전송 완료만 확인됐으며 현재 문맥은 UNKNOWN
- [x] 진단 종료 후 서버 12개 healthy·소스 30개·readyz/웹 JS/푸터 v1.2.11·migration/log-init 종료 0과 로컬 0 확인. 세대 4·기존 UNKNOWN/차단 각 4·새 시도/PENDING 0을 보존하고 대기 상태는 읽기만 수행
- [x] 최신 로컬 AMD64 `cff272`·소스 30개로 10월 3일 대전→서울 22시 익명 조회 1회에서 업무 200·완료·열차 10개·오류 0과 소유 Chrome/컨테이너 정리 확인. 인증·예약·계정 판독 0이며 서버 로그인 500과 같은 업무 비교는 아님
- [x] 위 최신 이미지 export의 root→manifest→config·layer/rootfs 연결과 전체 blob hash·크기·runtime env·태그 부재 검증. 상세 지문과 archive 근거는 [장애 기록](docs/INCIDENTS.md#최신-ci와-qemu-비교-준비-범위) 참조
- [x] 최신 AMD64 archive 12개 layer의 독립 diffID·새 OCI descriptor 일치와 압축 확장 합계 3,617,283,072바이트 검증. 저장 공간 예산의 필요 여유 12,064,241,470바이트를 계산했으며 파일시스템 추출·Docker·SSH·Chrome·공식 요청 0
- [x] 공통 대기 0초·실패 횟수 3회 확인 뒤 현재 서버 ARM64·소스 30개로 같은 helper·정규화기·공개 조건의 익명 UI 조회 1회 실행. 공식 업무 500·전송 완료·0행, POST 9건 중 최근 8건의 투영과 전송 실패 목록 없음 확인. 최신 로컬 200·10행과 약 34분 차이로 대조하되 요청 누락·아키텍처·egress 원인 확정과 구분; 계정 판독·로그인·예약·본문·화면 캡처·대기 쓰기 0과 소유 Chrome/컨테이너 정리
- [x] 위 조회 후 기존 deadline과 최댓값을 보존해 대기 300초를 병합하고 실패 횟수 3회 유지. 서버 12개 healthy·API/adapter 소스 30개·readyz/웹/JS 200·v1.2.11·migration/log-init 종료 0·로컬 0과 동일 caller 8개·세대 4·기존 UNKNOWN/차단 각 4·새 시도/PENDING 0 확인. 최종 대기 275초이며 복원 helper의 공식 요청·계정 복호화·volume 삭제·counter 초기화 0
- [x] 실제 DAYBREAK 후속 검토로 계정 입력 없는 조회의 업무 POST 500과 로컬 200을 같은 업무의 환경 연관으로 분리. 입력·자동 클릭 단독 가설은 약해졌지만 근본 원인·새 제품 수정 근거는 미확정이며 POST 수 차이를 누락으로 판정하지 않음
- [x] 후속 문서 커밋 `a01f239`의 [저장소 CI](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37063329433) 재실행 결과 확인. 최초 API 5,042건 통과·2건 실패·경고 1건(1,220.65초), 두 loopback fixture의 `Page.navigate` 60초 timeout으로 날짜·시간 선택 전 실패 확인. 로컬 Python 3.12.6·bundled Chromium의 해당 2건+기준 1건은 3건 통과(26.84초)·fixture 정리 완료이며 공식 요청·코드/Compose 변경 0. 동일 커밋의 실패 job 1회 재실행에서 API 5,044건 통과·경고 1건(673.81초), Ruff·format ratchet·mypy 171개 파일, 웹 lint·typecheck·982건 테스트·E2E 16건·build·Sites 4건과 전체 CI 성공 확인. 최초 fixture timeout 재발 0; 최초 API 실패 이후 Ruff·mypy·웹 검증 미실행과 PostgreSQL fencing 성공을 분리. Runner·Chromium 환경 원인은 미확정이고 앞선 `712dffc`·`10e1478` 성공 기록·운영 소스 30개 보존
- [x] 최신 문서 커밋 `eced226`의 [저장소 CI](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37068904050) 성공 확인. API 5,044건 통과·경고 1건(692.01초), Ruff·format ratchet의 기존 예외 25개 보존·strict mypy 171개 파일, 웹 lint·typecheck·100개 파일/982건·E2E 16건·build·Sites 4건과 PostgreSQL fencing 통과. `a01f239` 재실행 성공을 보존하며 최초 fixture 탐색 timeout 재발 0; 공식 서버 HTTP 500 복구와 구분
- [x] 새 QEMU v4 준비의 서명된 base 복사·공개 파일 4개·새 임시 키 2쌍 준비와 이미지 build 단계 실패 확인. 실패 overlay 재사용·운영 키 판독·VM·Chrome·공식 요청 0, 서버 12개/로컬 0·기존 자원 보존. 실제 build 원인은 raw log 미확보로 확정하지 않음
- [x] 후속 v5 준비에서 기존 소유 toolchain 이미지의 QEMU 8.2.2 binary·BIOS 지문 일치와 공개 패키지 7개 버전 관측. 소유 컨테이너 정리·서버 12개 동일 ID/로컬 0 유지, VM·공식 요청 0
- [x] v5 새 진단 이미지 build와 cloud-init schema·seed ISO·고정 SSH host key 준비 완료. 검증한 기존 immutable toolchain에서 APT·외부 pull 없이 공개 파일 4개를 복사하고 서명된 base의 새 복사본·임시 키 2쌍 사용; 실행 QEMU·BIOS·패키지 지문 일치·비밀번호 로그인 false 확인. 준비 컨테이너 정리·OOM false·서버 12개 ID/시작 시각·로컬 0 보존, build/prepare의 VM·Chrome·공식 요청 0
- [x] 06:37 KST의 소유 v5 게스트 정적 probe 1회에서 Ubuntu 24.04 x86·cloud-init 완료·instance 일치·커널 6.8.0-142-generic과 binfmt 없음 확인. Docker 준비 false·정상 종료 미검증, 브라우저·공식 요청·계정 판독 0·서버 12개 동일 ID/이미지/시작 시각·로컬 0 보존; bootstrap 완료와 구분
- [x] 06:44 KST의 새 v5 bootstrap 완료: Ubuntu 24.04 x86·cloud-init·Docker 29.1.3 준비, 여유 17,324,032,000바이트·Docker/root 동일 장치, sync·poweroff 승인·QEMU 자연 종료 0·강제 terminate/kill false·overlay 재사용 가능 판정 확인. 소유 컨테이너 제거·OOM false·서버 12개 동일 ID/이미지/시작 시각·로컬 0 보존, 브라우저·공식 요청·이미지 import 0
- [x] 첫 실제 QEMU 이미지 가져오기 전에 게스트 여유 17,316,556,800바이트·필요 여유 12,064,241,470바이트와 원본 전체 검증 통과를 재확인. `stdin_import` 실패·import/동일성/암호화 fixture 미검증과 실패 세부 원인 미관측을 기록. sync·poweroff 승인·65.481초의 자연 종료 0·강제 종료 없음·OOM false·소유 컨테이너 제거, 서버 12개 동일 서비스·로컬 0·Chrome/공식 요청 0 보존 확인. 실패한 `cfe546` overlay의 재사용 불가 판정 유지
- [x] 후속 순수 검토에서 아직 실행하지 않은 fixture의 `ENV_NAMES`와 실제 export·정적 검증·수신기의 7개 환경변수 키 불일치 확인. 첫 수신기의 키는 같았으므로 이번 가져오기 실패 원인으로 연결하지 않음; 진단 코드 수정·실행 검증 완료와 구분
- [x] 후속 암호화 fixture의 환경변수 목록을 실제 export 기준으로 맞춘 뒤 순수 회귀 18건 통과 확인. 실제 fixture 실행 0과 첫 수신기의 기존 7개 키 일치를 보존하며 첫 가져오기 실패 원인으로 연결하지 않음
- [x] 실패 overlay를 재사용하지 않은 새 소유 `a4c311` 환경의 build·prepare를 07:17:16·07:18:22 KST에 완료. 공개 파일 4개·서명된 base 새 복사본·seed ISO·고정 SSH host key·cloud-init schema와 소유 컨테이너 정리·OOM false·서버 12개 보존·로컬 0 확인. build/prepare의 VM·Chrome·공식 요청 0
- [x] build·prepare 기록 당시 진행 중이던 새 소유 `a4c311` 환경의 bootstrap을 07:38:28 KST에 완료. Ubuntu 24.04 x86·cloud-init·Docker 29.1.3, 실제 여유 17,324,036,096바이트·용량 19,682,557,952바이트·Docker/root 동일 장치 확인. sync·poweroff 승인 뒤 66.984초 자연 종료 0·강제 종료 없음·소유 컨테이너 제거·OOM false·동일 서버 12개 보존·로컬 0 확인. 이 초기화의 Chrome·공식 요청·이미지 import 0
- [x] 진단 v2의 receiver·outer driver·최종 caller 세 경계에서 관측 손실을 보완하고 v3의 승인 타이머·동일 600초 절대기한·실패 정리 순서 최소 수정을 순수 검증. Root가 v3 회귀 20건·Ruff 0.16.10 API config PASS 확인. v2 실제 실행 0과 기존 fixture/query 기본 E/F 검사와 v2·fixture·query·새 freeze·testfreeze 전체의 API config 확장 검사 51건 실패를 구분하며 전체 strict Ruff PASS로 올리지 않음
- [x] 새 `a4c311` 실제 v3 가져오기의 `storage_recheck` 실패 결과 확인. 결과 파일 수정 시각 07:51:19.103169 KST이며 완료 시각 필드 없음. 실제 여유 17,316,532,224바이트≥필요 12,064,241,470바이트·원본 전체 검증 통과, import/동일성/crypto/overlay 재사용 false·진단 목록 비어 있음 확인. sync·poweroff 수락·64.903초 자연 종료 0·강제 종료 없음·소유 컨테이너 제거·OOM false·동일 서버 12개/로컬 0·Chrome/공식 요청 0 보존. 실패 overlay 재사용 0이며 세부 오류·시간초과·CPU/IP 원인 미확정; 순수 회귀·Ruff 통과를 실제 가져오기 성공으로 올리지 않음
- [ ] 새 clean 환경에서 이미지 가져오기·동일성·오프라인 Chrome 및 암호화 fixture·공식 비교 검증. 첫 `stdin_import` 및 후속 `storage_recheck` 실패 원인과 진단 수정의 연결은 미확정. 실패 overlay는 재사용하지 않으며 준비·자연 종료·공간 검증을 공식 조회 성공으로 판정하지 않음
- [x] 문서 커밋 `190e65ef170cc8d49154171e3751fe8d716edfd2`의 [저장소 CI 37072308911](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37072308911) 최종 성공 확인. API 5,044건·경고 1건(501.68초), Ruff·기존 예외 25개 보존 format ratchet·mypy 171개 파일, 웹 lint·typecheck·100개 파일/982건·E2E 16건(58.6초)·build(3.02초)·Sites 4건·PostgreSQL fencing 통과. `eced226`·`a01f239` 기존 성공 기록과 공식 기능 복구 미검증을 보존
- [x] 새 `84bdd4` build·prepare·bootstrap을 07:57:01·07:58:09·08:17:36 KST에 완료. Ubuntu 24.04 x86·cloud-init·Docker 29.1.3, 실제 여유 17,324,027,904바이트·용량 19,682,557,952바이트, sync·poweroff 수락 뒤 64.210초 자연 종료 0·강제 종료 없음·소유 컨테이너 제거·OOM false·동일 서버 12개·로컬 0·초기화 단계 Chrome/공식 요청/import 0 확인
- [x] Root의 v4 전체 검토·순수 회귀 51건·Ruff 0.16.10 API config·고정 지문 7개 일치 확인. 실제 v4는 공간 재조회 SSH 20초 제한 만료로 `storage_recheck` 실패; 작업 경과 20,000ms·ready 이후 56,727ms, full gate 36,671ms 통과와 실제 여유 17,316,515,840바이트≥필요 12,064,241,470바이트 확인. 공개 archive 복사/소유 컨테이너 부재 검증 true·최종 승인/load/Chrome/공식 요청 미도달, sync·poweroff 수락·64.248초 자연 종료 0·강제 종료 없음·소유 자원 정리·OOM false·동일 서버 12개·로컬 0 보존. `84bdd4` 실패 overlay 재사용 0, 과거 `a4c311`/`cfe546` 및 코레일 500 원인 소급 0
- [x] 새 `37b928` build·prepare에 이어 bootstrap을 10월 2일 23:48:33.703590 UTC에 성공 완료. bootstrap 영수증 SHA `41959e190a675138e61a7f5fa5acbd9f04ecda06b3acb64412ec680b62402a29` 확인. 이 준비 성공을 후속 이미지 import 성공으로 표시하지 않음
- [x] v6 Root 전체 변경·57개 순수 회귀·Ruff 0.16.10 API config·지문 7개 검토 뒤 실제 `37b928` import 실패 확인. 공간 SSH success 8,159/24,136/7,297ms·전체 검증 36,827ms, 전송 600,014ms timeout·570,040ms 시점 939,524,096/1,341,095,839바이트. Docker load 시작 true·완료 false·이미지 연결 검증 false이며 시작만으로 가져오기 성공 판정하지 않음. 결과 파일 수정 시각 10월 3일 00:08:43.9007701 UTC·완료 필드 없음·영수증 SHA `b3d990e061a3f22fbc75eaf8a8874ad8290c823168ba593cc66c3c26d3092806`. sync·poweroff 수락·69.412초 자연 종료 0·강제 종료 없음·소유 정리·OOM false·동일 서버 12개/로컬 0·Chrome/공식 요청 0·overlay 재사용 false 보존. 과거 실패와 공식 HTTP 500의 원인으로 소급하지 않음
- [x] 실측 근거로 오프라인 import만 1200초로 조정한 v7 준비와 Root 순수 회귀 68건·Ruff 0.16.10·지문 9개·전체 변경 검토 완료. Root 대기 1225초·외부 컨테이너 2900초·닫힌 경과 한도 1,230,000ms·자체 policy 1200초 명시와 기존 boot/공간/정상 종료/provider 보호 계약 보존. 준비 검증과 아래 실제 실패를 구분
- [x] fixture v2의 공간 SSH 60초·ready 680초·닫힌 관측·절대 대기 기한·초기 실패 최종 기록 회귀 준비. Root 순수 회귀 26건(0.188초)·Ruff 0.16.10·지문 5개·최종 변경 검토 통과, 실제 실행 0. 기존 상속 host_storage 초기화가 있어 기록 소실 우려는 철회; 원본 기록 소실 수정 주장 없음. 실제 import 성공·정상 종료 필수 gate로 `37b928` 실패 영수증 거부
- [x] 새 `d9da25` build·prepare와 10월 3일 00:31:06.720963 UTC bootstrap 성공 확인. bootstrap SHA `e19a8fa359df174f8ee808beedc0822dd55865d7e3b4c429ce81b06d9ed34c3e`, 77.000초 자연 종료 0·소유 정리·OOM false·동일 서버 12개/로컬 0 보존; 준비 성공을 import 성공으로 올리지 않음
- [x] 실제 d9 v7 import의 전체 1,341,095,839바이트 수신·SHA 검증 780,656ms와 Docker 대기 시작 780,662ms, 1,200,105ms transport timeout·load 완료/이미지 연결 false 확인. receipt SHA `9d856701bbce6fd6014f24014fbe93a1c2aa28fa1e1ae046f2e2274be05f1b2`, 파일 수정 01:01:18.1134633 UTC·완료 필드 없음. sync·poweroff 수락·89.461초 자연 종료 0·강제 종료 없음·소유 제거·OOM false·동일 서버 12개/로컬 0·Chrome/공식 요청 0; 실패 overlay 재사용 금지·Dockerwait 내부 원인/SSH 병목/과거 실패/공식500 인과 미확정
- [x] 로컬 Docker 27.3.1 overlayfs의 같은 공개 archive cache load에서 cff/AMD64/Linux 확인. receipt SHA `298d71ea4d7040d536944decabc24233780555a28c98d777215deb8abe5e51e6`, uncached/경과 시간 미검증·게스트29.1.3 성능 인과 증명 없음·로컬 서비스 0/서버 12개 healthy 보존
- [x] Root의 v8 단일 readonly raw block·원본 길이/SHA/97바이트 zero 패딩·동일 1200초 안 잔여 기한 감소와 정리/결과 전달 60초 예약·닫힌 Docker 대기 관측·d9 실패 owner 거부의 전체 검토, 순수 회귀 97건(0.151초)·strict API Ruff 0.16.10·지문 12개 검증. 준비 검증과 아래 실제 진행·Chrome/공식 0·기존 보호를 구분
- [x] 새 `fdf165` build·prepare와 10월 3일 01:26:00.742700 UTC bootstrap 성공 확인. bootstrap SHA `16113ebabfecb741651d32e2c578a83c103b0255a658bdc4ec966e38eb94b3fe`, Ubuntu 24 x86/Docker 29.1.3·여유 17,319,514,112바이트·용량 19,682,557,952바이트·sync/poweroff 수락·66.612초 자연 종료 0·강제 종료 없음·소유 정리·OOM false·동일 서버 12개/로컬 0·Chrome/공식 0
- [x] 실제 `fdf165` v8 실패 확인. readonly block/장치 분리/원본 SHA/97바이트 패딩 검증 통과, 전체 1,341,095,839바이트 수신·SHA 검증 640,014ms 뒤 Docker 대기. 게스트 기한 1131초·최종 deadline 관측 1,132,921ms·정리 후 CLI exit 143, load 완료/이미지 연결 false·receiver_nonzero 1. receipt SHA `896da2b3e0c9a60bdb5c372cfa1a5f442d8f2ea7e7261816448c4ca862deb034`, 파일 수정 01:55:03.378953 UTC·완료 필드 없음. sync/poweroff 수락·79.581초 자연 종료 0·강제 종료 없음·소유 제거·outer OOM false·서버 12개 동일/로컬 0·Chrome/공식 0; 실패 환경 후속 쓰기/실행 대상 금지, CPU/IP·SSH 단독 병목·Docker 내부 원인·공식 500 인과 미확정
- [x] v8 실패 후 운영 서버의 source 30개 해시·release 1.2.11·readyz/웹/JS HTTP 200·푸터 일치 확인. 서버 12개 healthy·로컬 0·fdf 소유 컨테이너 부재·계정/공식 판독 0·재시작 0 보존, 예약 fences 최신 조회는 수행하지 않음
- [ ] 실제 import 성공 영수증·정상 종료 뒤 게스트 source30·Chrome·암호화 fixture·공식 조회·로그인·새 승인 예약 검증. 실패한 `fdf165` 환경 재사용 금지, 기능 복구 미완료
- [x] 문서 커밋 `998ca5d0dde12ebce2ccd3b6bb1832a7da8b662c`의 [CI 37075519192](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37075519192) 성공과 08:17:47 KST 저장소 job 완료 확인. API 5,044건·경고 1건·웹 100개 파일/982건·E2E 16건·Sites 4건·PostgreSQL fencing 3종·lint/typecheck/build 통과; 기존 실패와 실제 공식 기능 복구 미완료 보존
- [x] 문서 커밋 `48085c5e639c8d899bbeaff0911b99b72e681eca`의 [CI 37079032655](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37079032655) 첫 검증 job `111075251687`의 10월 3일 00:01:23 UTC 실패 종료 확인. API 5,043건 통과·1건 실패·경고 1건(887.54초)·PostgreSQL 통과·웹 미실행. loopback `Page.navigate` 60초·load_page timeout은 달력 전 실패이며 해당 한 테스트의 로컬 통과 9.41초와 Python 환경 차이를 별도 기록; 원인 미확정
- [x] 같은 CI 두 번째 실행을 한 번 요청하고 10월 3일 00:07:03 UTC에 재실행 확인
- [x] 해당 CI 두 번째 검증 job `111080229445`의 10월 3일 00:22:35 UTC 실패 종료 확인. API 5,043건 통과·1건 실패·경고 1건(862.62초), `test_pydoll_real_browser_selects_fixture_tomorrow_across_month_boundaries[2026-10-01]`의 달력 선택 전 loopback `Page.navigate` 60초·load_page timeout. 웹/E2E/Sites/typecheck/build 미실행, API Ruff/mypy 통과로 표시하지 않음. PostgreSQL fencing 3종 성공 재사용·Bash 구성/운영 스크립트 검사 성공, 1회 재실행 뒤 추가 요청 0; 앞선 CI 성공과 실제 공식 HTTP 500 복구를 구분
- [ ] `48085c5e`의 두 loopback 탐색 timeout 원인 확인. fixture는 이미 ThreadingHTTPServer여서 단일 thread 가설은 기각됐고 브라우저 startup/cleanup의 실제 인과는 미확정. 로컬 한 테스트 통과나 후속 head CI 성공을 원격 원인 해결로 올리지 않음
- [x] 새 head `418a226b939705a1b2b1bb142f2d63dfde44a1bb`의 [CI 37082307887](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37082307887) 검증 job `111085281724` 10월 3일 00:46:30 UTC SUCCESS 확인. API 5,044건·경고 1건·688.49초/Ruff 0.12.12/mypy 171개 파일/웹 100개 파일 982건/E2E 16건·1.3분/build 4.84초/Sites 4/4·PostgreSQL fencing 3종 PASS. 이전 두 실패 원인과 실제 인증·좌석 조회·예약 복구는 미완료
- [x] exact head `085a95eb311ee5980e4ce87aebbd3594b909be7c`의 [CI 37086328099](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37086328099) attempt 1·검증 job `111097300141` 10월 3일 01:47:12 UTC SUCCESS. API 5,044건·경고 1건·677.52초/Ruff 0.12.12·format ratchet/mypy 171개 파일/웹 100개 파일 982건/E2E 16건·1.3분/build 4.75초/Sites 4/4·lint/typecheck PASS. PostgreSQL job `111097299929` 01:31:01 UTC 완료·fencing 3종 PASS. 재실행 0, 이전 loopback 원인 해결·철도사 기능 복구로 올리지 않음
- [x] [코레일 외부 네트워크 연결 안내](https://www.korail.com/public/info/urlList.html)와 probe 관측 한계 기록. failures=[]는 해당 target/관측 구간의 loadingFailed 부재이며 외부 리소스 HTTP 오류 부재·정상 응답 보장 아님
- [ ] Dockerfile의 비고정 stable_current 설치를 고정해 빌드 재현성을 높이는 후속 개선 검토. 이번 작업에서 Dockerfile·기능 코드를 바꾸지 않았으며 HTTP 500 복구로 판정하지 않음
- [ ] 실제 예약 흐름에서 기존 일반 안내 정책의 자동 처리 검증. 운영 설정 true·서비스 health를 실제 안내 처리 성공으로 올리지 않음
- [x] 격리 진단 v6의 relay 실행·상태 수집·정리와 서버 전체 운영 복원 확인. Windows 명령 길이를 줄인 경로에서 helper는 시작됐지만 리소스 `invalid_event`·이벤트 3건·요청/응답 수 0으로 검색 UI·업무 POST·고정 철도사 대상 연결은 0이며 실제 비교는 불성립. 별도 복원에서 소유 clone/relay/SSH 부재·동일 서버 12개 healthy·소스 30개·로컬 0·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0·대기 쓰기/초기화 0 확인. 준비 중 callback 순서로 같은 실패를 재현했지만 실제 이벤트 종류·시점은 미관측이며 공식 HTTP 500 원인·기능 복구로 판정하지 않음
- [x] 문서 커밋 `7e02c35`의 [CI 37095551185](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37095551185) 성공: API 5,044건·웹 982건·E2E 16건·Sites 4건·PostgreSQL fencing 3종·Ruff·mypy 171개 파일·build 통과. 직전 로컬 fixture CDP 탐색 timeout은 미재발이며 원인 해결·실제 철도사 기능 복구와 구분
- [x] 격리 진단 v7에서 준비 `invalid_event` 없이 일반 조회 Document 200 관측. 요청 7건·응답 1건·이벤트 8건 뒤 허용 목록 밖 Script 두 건으로 중단돼 문서 완료 false·UI/업무 POST/결과 행 0·비교 INVALID 유지. 고정 CONNECT/tunnel 완료 각 5건·개별 거절 14건·소유 네 범주 정리 확인; 기존 업무 500의 새 근거로 올리지 않음
- [x] v7 복원에서 같은 ID/이미지의 서버 12개 healthy·핵심 서비스 시작 시각·소스 30개·readyz/웹/JS 200·푸터 1.2.11·로컬 0·소유 임시 자원 부재 확인. 세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0·실패 횟수 3회·대기 쓰기/초기화 0 보존. 운영 재개 후 대기 897→886초 관측을 새 HTTP 500 증거로 판정하지 않음
- [x] 공개 HTML의 Script 선언 11개에서 `static.nid.naver.com`·`cert.mobile-ok.com`의 진단 경로 허용 목록 누락 확인. 실제 v7 차단 두 건과 동일한지는 미관측이며 제품 브라우저의 원래 HTTP 500 원인으로 연결하지 않음. 두 호스트의 HTTPS 443만 추가한 v8 후보 순수 회귀 70건·API Ruff·prepare와 Root/독립 검토 통과; 실제 비교·기능 복구와 구분
- [x] DAYBREAK 후속 모델 검토와 Root 근거 대조 완료. v5 OS 오류·v6 callback 인과·v7 차단 SDK 동일성을 확정하지 않으며 UI 제출 1회와 POST 수를 구분. 정상 익명 UI 조회 후 업무 200/500/리소스 실패를 나눠 해석하는 권고 확인; CPU·IP·근본 원인 미확정 유지
- [x] 첫 v8 격리 준비에서 대기 16→890초·실패 횟수 3회 관측 후 실행 없이 준비 폐기와 운영 복원 확인. UI/공식/새 시도 0·증가 원인 미관측 유지. 임시 x86 전용 검사 적용의 ARM runtime AssertionError 원기록을 보존하고 후속 읽기 전용 검증에서 동일 서버 12개 healthy·CORE 시작 시각·API/ARM adapter 소스 30개·readyz/웹/JS 200·푸터 1.2.11·로컬 0·임시 자원 부재·UNKNOWN/차단 각 4건·PENDING/큐 0 확인. 대기 505초·횟수 3회·Root 쓰기/초기화 0 보존
- [x] 새 v8 준비에서 대기140→104·횟수3·drain5필드0과 자연58→22→0 gate를 확인한 뒤 익명 UI 제출1회·조건 일치 관측. 공식 POST8건은 전부 official_other 200·통신 완료이고 선택 열차 검색 응답 없음·행0. 리소스 요청79/응답70/완료70/이벤트219·통신 실패/redirect0, 네이버/휴대전화 SDK Script 각각2건 200·완료 뒤 불허 Fetch1로 중단. Fetch scheme/호스트/역할 미관측·관측 incomplete·비교 INVALID·원래500 새 표본 아님 유지
- [x] v8 소유 자원 네 범주 정리와 05:08:23.986607 UTC 운영 복원 확인. 같은 서버12 ID/이미지·CORE 시작 시각·healthy·소스30·readyz/웹/JS200·푸터1.2.11·로컬0·임시자원 부재·세대4·UNKNOWN/차단4·새 시도/PENDING/큐0·횟수3·Root 대기 쓰기/초기화0 보존. 운영 재개 후 대기0→897·최종887초를 별도 새500 증거로 판정하지 않음
- [x] 기존 native Chrome의 자연 로그인 구간을 CDP 명령 3개만으로 관측해 기준 frame·loader와 같은 POST XHR/Fetch 한 건의 HTTP 500·loadingFinished·has_gesture true와 관측 연결 종료 확인. 새 로그인 생성/UI/탐색/브라우저/본문 읽기/target 닫기 0, 전후 서버 서비스 12개·로컬 0·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING 0 보존. 최초 불허 Fetch null은 조회 경로의 특정 Fetch 원인 배제 근거가 아니며 현재 실행 문맥·업무 역할 unknown·근본 원인 미확정 유지
- [x] 문서 커밋 `72ed92296917fcbe1cc2fb875932de91900647b6`의 [CI 37099077091](https://github.com/hostkimjang/korail-auto-waitlist/actions/runs/37099077091) 05:29:05 UTC 성공과 정확한 head 확인. API 5,044건·웹 982건·E2E 16건·Sites 4건·PostgreSQL fencing 3종·Ruff·strict mypy 171개 파일·typecheck·build 통과. 이전 `7e02c35` CI와 구분하며 실제 공식 기능 복구의 근거로 올리지 않음
- [x] 외부 통신 없는 내부 Fetch 진단 v1·v2의 실패와 전체 정리 기록 확인. v1은 시작 완료 전 종료했고 v2는 시작 완료 뒤 빈 페이지 조건에서 중단했으며 둘 다 Fetch/CDP 0. 소스의 callback 없는 탭 교체 조합 결함과 단일 초기 탭·전체 타깃 조건의 계약 차이를 확인하되 실제 세부 실패나 제품 HTTP 500 원인으로 확정하지 않음. 소스 30개·동일 서버 12개/데이터·로컬 0·공식/자격증명/대기 쓰기 0 보존
- [x] 내부 Fetch 진단 v3의 닫힌 타깃 실패 판정과 v4의 실제 준비·정리 확인. v4는 순수 회귀 17건·Ruff·독립 검토 뒤 06:06:53.468940 UTC 완료; 새 빈 탭·준비 callback/Network 해제·fixture 4개 등록/enable·전체 cleanup·소스 30개·동일 서버 12개/데이터·로컬 0 보존. blob 요청→응답 200→완료와 data 두 건의 JS 200/CDP unknown, 이벤트 9·nonfixture 2·unmatched 4를 구분하고 전체 내부 scheme 분류 활성화 0 유지
- [x] v9 첫 불허 Fetch의 scheme·범위·호스트 지문 관측. HTTPS·길이 1~1,024·outside_fixed_public_scope·hostname SHA `7d34cb19c214fcbaae3a7af9e2d1992371c1f34b04650da75de30137e8e8bb50`; 이번 차단의 data/blob 가설 기각. UI 1회·공식 POST 8건 전부 official_other 200·완료/선택 business 0/행 0, 요청 79·응답/완료 각 69·이벤트 217·통신 실패/redirect 0 뒤 중단으로 비교 INVALID·원래 500의 새 표본 아님 유지
- [x] v9 준비의 실제 대기 52→16→자연 0·drain 5필드 0과 소유 자원 네 범주 정리·06:11:05.237460 UTC 복원 확인. 권장 150초 준비 시점보다 늦은 실제값을 보존하며 동일 서버 12개 ID/이미지·핵심 시작 시각·healthy·소스 30개·readyz/웹/JS 200·푸터 1.2.11·로컬 0·임시 자원 부재·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0·횟수 3·Root 대기 쓰기/초기화 0 보존. 운영 재개 후 대기 0→897·최종 886초를 별도 HTTP 500 증거로 올리지 않음
- [x] 현재 공식 HTML에 선언된 NetFunnel skin의 `nf.letskorail.com` literal와 v9 첫 HTTPS Fetch 호스트 SHA `7d34cb19…`의 정확한 일치 확인. 진단 허용 목록의 누락 대상 귀속이며 제품 ARM HTTP 500 원인·해결이나 호스트 완료 필요성은 미확정. 현재/과거 번들 바이트 차이 기록을 보존하고 data/blob는 이번 첫 차단 설명에서 제외; 오프라인 v5 준비 보류·제품 변경/내부 scheme 활성화 없음
- [x] 최신 DAYBREAK 대기열 호스트 분석 종료 0·도구 0과 Root/독립 근거 검토 확인. 두 공개 선언은 CSS 이미지 참조이며 실제 Fetch path/역할·완료 필요성과 제품 ARM 500 인과는 미확정. 업무 200의 해석은 AMD64+relay 조건에 한정하고 500/리소스 실패를 구분; 공인 IP·세션·시간 동등성 미확인·설정/priority 경고 3건 보존
- [x] v10 후보 순수 회귀 84건·복원 20건·Ruff·Root/독립 prepare 검증 확인. 첫 실제 준비 `1a7598…`에서 사전 대기 0 뒤 운영 대기 768→732·횟수 3 관측으로 UI/공식 호출 없이 폐기. 동일 ID 복원에서 서버 12개 healthy·CORE 시작 시각·소스 30개·readyz/웹/JS 200·푸터 1.2.11·로컬 0·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0 보존; 대기 627→604·최종 598·횟수 3·Root 쓰기/초기화 0, 새 500 증거로 올리지 않음
- [x] v10의 정상 UI 1회·조건 일치 뒤 선택 업무 XHR HTTP 500·finished와 행 0 관측. nf exact Fetch 200·finished, 리소스 요청/응답/완료 각 81·이벤트 243·failed/redirect/불허/보호/overflow 0·incomplete false. 공식 POST 9건/표시 기록 8건 truncation을 구분하며 진단 누락 해소 뒤 완결된 업무 500 표본으로 기록; 기능 복구·ARM 단독/IP 원인 확정으로 올리지 않음
- [x] v10 조회 후 06:43:17.489712 UTC 동일 ID 운영 복원·닫힌 결과 확인. route_probe_valid true/route_successful false, 서버 12개 동일 ID/이미지·CORE 시작 시각·healthy·ARM 소스 30개·readyz/웹/JS 200·푸터 1.2.11·로컬 0·모든 임시 자원 부재·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0 보존. 완료된 공식 업무 500 근거로 Root 대기 병합 1회 0→300(count 인자 0), 복원 297→274·최종 264초·기존 실패 횟수 3·초기화 false·새 인증/예약 0; 앞선 v9의 대기 쓰기 0과 구분
- [x] 같은 조건의 로컬 AMD64 직접 경로 대조 완료. 정상 UI 1회·공식 POST 10건·선택 업무 200/finished·열차 10행, 리소스 86건 완료·실패 없음·공개 대기열 SDK Fetch 200/완료 2건·소스 30개 전후 일치·소유 clone 정리 확인. 약 22분 전 Oracle 경유 AMD64 업무 500과 시간/경로/새 세션 차이를 보존하고 CPU·IP 단독 원인으로 판정하지 않음
- [x] 직접 조회 후 07:05:04 UTC 같은 ID의 서버 12개 healthy·소스 30개·웹 1.2.11·로컬 0·세대 4·UNKNOWN/차단 각 4건·새 시도/PENDING/큐 0 복원 확인. Root 대기 쓰기 0·기존 실패 횟수 3 보존, 운영 재개 후 대기 0→897·최종 890초의 원인은 미관측이며 새 500 증거로 올리지 않음
- [x] 정확한 커밋 `272e09fb45f293bc1125db1f051d2d4a61b8f75a`와 CI `37104235715` attempt 1의 성공·두 job checkout SHA 일치 확인. API 5,044건·웹 100개 파일/982건·E2E 16건·Sites 4건·PostgreSQL fencing 3종·Ruff·mypy 171개 파일·typecheck·build 통과; 이전 `72ed922` 결과와 구분
- [x] 직접 조회 이후 DAYBREAK 한 번 실행과 Root 근거 검토 확인. 07:08:33→07:09:14 UTC·종료 0·답변 1개·도구 0·입력 20,349/출력 977 tokens·설정/priority 경고 3건. 경로·세션 연관성과 CPU 단독 가설 약화를 자문으로 기록하되 시간·새 세션·공인 IP 한계 보존; 미보존 개별 요청 시각/initiator 비교는 완료로 표시하지 않고 새 요청 없이 집계·제한된 응답 자료만 검토
- [x] 07:33 UTC 입력 없는 관측의 `no_target`·CDP 0·서비스 running 12개·로컬 0·기존 차단 보존 확인. 대상 부재를 사이트 활동 부재로 해석하지 않음
- [x] 07:45:18 UTC 내부 세션 GET 1회의 세대 4 관측/일치·stale·재사용 불가 확인. 검증 시각/재사용 잔여 null·생성/마지막 사용 약 610.765초를 현재 lease 존재나 지속 실패 기간으로 확대하지 않음. 동일 서버 12개 ID/이미지/시작 시각·healthy·ARM 소스 30개·세대 4·기존 차단 4건·새 PENDING/큐 0·로컬 0 보존, 관측의 공식/DOM/로그인/예약/대기 쓰기 0
- [x] 제한된 sidecar 소유 로그에서 07:35:14.303714 UTC의 login_response/failed/http_error/HTTP 500 한 건 확인. API 로그는 해당 읽기에서 unavailable이며 전체 로그 부재를 뜻하지 않음. 앞선 읽기 실패는 원인 근거에서 제외하고 현재 stale·대기와의 요청 상관은 미확정으로 유지
- [x] 정확한 커밋 `f39d852f66a46aa41a835c8d62f35abb149df767`의 CI `37105926731` attempt 1·07:34:43 UTC 성공과 두 job checkout SHA 일치 확인. API 5,044건·웹 982건·E2E 16건·Sites 4건·PostgreSQL fencing 3종·Ruff·mypy·typecheck·build 통과, 실제 기능 복구와 구분
- [ ] 로컬 직접 200과 Oracle 경유 AMD64 500의 접속 경로·새 세션·시간 교란을 구분해 근본 원인 확인. 두 표본의 완료와 로컬 익명 조회 성공을 서버 인증·좌석·예약 복구로 올리지 않음
- [ ] 서버 현재 계정 세대 인증·공식 좌석 조회·공식 미결제/발권 내역 확인과 새 승인 대상 정상 rearm·결제 전 자동 예약 검증. 현재 KORAIL `UNKNOWN` 99건은 모두 과거 출발이며 공식 근거 없이 상태를 바꾸거나 재제출하지 않음

## 실제 예약 검증 재개 조건

아래 10/5~10/11 조건은 이전 채팅의 검증 계획입니다. 2026-10-10 기준 일부 날짜는 이미 지났으며,
실행 시 미래의 출발 시각과 정확한 열차·좌석 조건을 다시 확인합니다. 과거의 상대 날짜를 자동 재사용하지 않습니다.

- [x] 공개 번들의 로그인 제출·성공 뒤 조건부 회원 통합 확인 연결과 정확한 호출 위치, 공개 SDK의 원래 XHR/fetch 보관·송신 연결을 정적으로 검증. 공개 논리 endpoint와 실제 동적 요청 역할을 구분
- [x] 요청별 순번·상태·전송 완료·공개 호출 위치·initiator 출처·응답 형식의 닫힌 진단과 실패 뒤 로그아웃 표시 관측. 공개 번들 query 차이를 허용하고 원문 URL·requestId·본문·header·쿠키는 진단에서 제외
- [x] 진단 회귀·정적 검사와 독립 검토로 원래 실패·보호·호출 제한·재제출 금지·취소/cleanup 계약 보존 확인. 정상 재시도의 공식 POST 오류·전송 완료·HTML 응답·로그아웃 표시 부재를 확인하되 업무 역할과 근본 원인은 미확정
- [x] 별도 일회성 관측으로 정규 시도의 완료된 HTML 오류 본문 표지를 한 번 확인하고 소켓·메모리 상한과 관측 연결 정리 검증. 원문 저장·추가 공식 요청 없이 오류 생성 계층은 미확정으로 유지
- [x] 서버·로컬 전체 프로필 재빌드·강제 재생성 후 health·일회성 작업 정상 종료·변경 모듈 일치 확인. 로컬은 자동 예열을 막은 검증 뒤 전체 중지하고 서버 단독 운영과 사용자 환경설정 보존

관측 시각·테스트 범위·CI 결과·배포 근거는 [운영 장애 기록](docs/INCIDENTS.md)에 남깁니다.

- [x] PC 직접 로그인과 자동 경로의 입력·제출 관측·loginCheck·검색 복귀·공통 재시도 대기 및 변경 커밋 비교. 기존 PC의 200·인증 헤더 true를 ambiguous로 오판한 사례와 현재 관측 범위가 일반 /web_s/ 장애 분류보다 넓은 사실 확인
- [x] 합성 로그인 200 뒤 같은 origin 보조 POST 500이 인증 헤더/probe 호출 전에 실패시키는 오프라인 처리 순서 재현. 공식 요청·예약·제품 코드 변경 0
- [x] 현재 공개 번들의 검증된 비동기 stack으로 실제 서버 표본의 `login_submit`·`login_submission` 역할 확인. 이번 HTTP 200 JSON 보호 응답을 10월 5일 역할 미확정 HTML 500에 소급 적용하지 않음
- [x] 10/3 19:54 KST 현재 저장 계정 세대 4로 로그인 경로를 단회 호출하고 `failed / provider_submission_failed` 및 뒤이은 `stale`·재사용 불가 확인. 호출 1회는 공식 POST 총량을 뜻하지 않음
- [x] 해당 검증 후 진단 컨테이너 제거·동일 ID/이미지의 서버 12개 healthy·로컬 0·기존 UNKNOWN/차단 각 4건·새 예약/큐 0 확인
- [ ] 공식 인증 복구 뒤 필요한 과거 결과 불명 기록을 공식 예약·발권 내역과 대조. 현재 99건은 모두 과거 출발이므로 로그인 실패나 목록 읽기 실패를 예약 없음 또는 재예약 근거로 판정하지 않음
- [ ] 과거 10/5~10/11 계획을 재사용하지 않고 미래 출발의 새 여정·열차·좌석등급을 승인한 뒤, 현재 인증·fresh 공식 좌석·결제 전 단회 예약·공식 상세를 순서대로 확인

## 유지 원칙

- 완료한 검증만 `[x]`로 표시합니다.
- 외부 서비스나 실기기에서 확인하지 않은 항목은 운영 확인으로 남깁니다.
- 기능, 상태, 환경변수, 운영 절차 또는 안전 경계가 바뀌면 관련 문서도 함께 고칩니다.


## HTTPX2 마이그레이션

- [x] API 소유 HTTP client·transport·예외·공개 모듈 속성과 테스트를 HTTPX2 이름으로 통일
- [x] HTTPX2·HTTPCore2 로그를 기존 transport 로그 차단 정책에 포함하고 회귀 테스트 추가
- [x] Python 3.12.12·HTTPX2 2.16.0에서 관련 회귀 테스트 1,145건, strict mypy 171개 파일, Ruff 0.12.12 E/F/I, format ratchet, lock 일관성과 diff 공백 검사 통과
- [x] PR 통합 CI에서 드러난 기존 로그인 JSON 깊이 판정의 환경 차이를 명시적 64단계 상한으로 제거.
  요청·응답의 64/65단계 경계, 문자열의 괄호·이스케이프와 비밀값 비보존을 Windows·Linux 관련 테스트
  253건씩으로 검증하고 최신 main 통합 뒤 strict mypy 172개 파일·Ruff·format·lock 검사를 통과
- [x] Pydoll의 미소비 출력 pipe 포화로 실제 Chromium 검색이 멈추고 동일 검색의 출력 배출만으로
  복구되는 경로 재현. 브라우저별 stdout·stderr를 `DEVNULL`로 연결하고 Windows lifecycle·composition·
  모듈 경계 765건, Linux 기존 실패 3건·대량 출력 회귀 1건과 strict mypy 172개 파일 통과
- [x] 같은 CDP 포트를 고른 두 Pydoll 인스턴스가 다른 브라우저에 연결·종료하는 결함을 실제 Chromium으로
  재현. OS의 빈 loopback 포트를 명시하고 Windows 관련 766건·strict mypy 172개 파일 및 Linux의
  점유 포트 회피 계약 검증 통과. 실제 Chromium 2개의 PID·포트·target 분리와 한쪽 종료 후 다른 쪽의
  CDP 응답 유지, 최종 프로세스·listener 정리 확인. CI 시간 초과와의 직접 인과관계는 미확정
- [x] 문서 시작 스크립트 등록과 후속 진단(t_58223c04, t_79b108be): 당시에는 격리 테스트로 검증했습니다.
  이후 문서 시작 등록·회수 기능은 폐기했고, 선택형 진단은 현재 문서에만 적용합니다.
  현행 설정과 계약은 [로그인 진단 정리 회귀 검증](#로그인-진단-정리-회귀-검증)을 참고하세요.
- [x] 로그인 페이지 리로드 채증(t_fe9a7c4b): 배포본 prewarm-login의 `login_input_mismatch`/
  `page_load_failed` 반복(로그인 탭 준비 후 ~29초, marker 8002 없음, POST 없음) 원인을 구분할 채증으로
  `failure_layer=page_load_failed`일 때만 남는 `KORAIL login page load forensics` 로그 1줄 추가(채증 전용,
  운영 코드 판정·제어 흐름 변경 없음). payload는 닫힌 형태만 남긴다 — 페이지 URL(scheme+host+path,
  query·fragment는 존재 불리언), readyState, 현재 문서의 탐색 유형·경과 시간·가시성,
  `Page.getNavigationHistory`의 이동 이력과 reload 항목 수, 입력 검증 실패 시 대상 입력 재읽기(값 원문
  대신 길이·불리언). 수동적 읽기 `Runtime.evaluate`·`Page.getNavigationHistory` 각 최대 1회, Page domain
  미사용·리스너 미등록, 읽기 실패는 `capture_errors` 닫힌 token으로 강등. mock 회귀 18건('입력 후 제출
  전 프레임 이동' 시나리오의 채증 필드 계약 포함, 철도 무접촉)과 로그인 계열 538건·경계/전송/런타임
  1,039건, strict mypy 185개 파일, Ruff 0.12.12 E/F/I, format ratchet 통과. 실채증 결과 해석과
  ~29초 주기 원인 판단은 배포 후 리드 진행(아래 후속 항목과 함께 관리)
- [x] 로그인 채증 확장 — 리드 교차 지시(t_81565dc5 RE 반영): ① 포렌식 payload에 `issued_by_us`
  네비게이션 저널 추가(이 드라이버가 issued한 go_to만 레이블·정규화 경로·경과 ms로 나열, 최근 10건)로
  관찰된 프레임 이동의 기원이 우리 코드인지 페이지 자체인지 구분 가능하게 했다. 저널은 주입된 대기용
  monotonic을 소모하지 않는 별도 증거 시계를 쓴다(기존 tick 보정 픽스처 무영향). ② 요청·응답
  진단에 `x-dynapath-deferred` 헤더 분류 추가 — 숫자 실값은 `numeric:<숫자>`로 보존(RE에서 확인된
  날짜 비교 형태), 그 외에는 `opaque:<길이>`만 남기고 토큰 원문은 보존하지 않으며 부재(`missing`)와
  수집 불가(`null`)를 구분. 채증 전용(판정·제어 흐름 변경 없음). mock 회귀: 저널 3건(기원 대조·
  빈 저널·10건 상한, 주입 시계 비소모 포함) + 헤더 분류 10건, 로그인 11개 파일 654건·경계/런타임
  1,039건·컨테이너 전체 스위트 통과, strict mypy·Ruff·format ratchet 통과
- [x] 로그인 탭 활성화 계약(t_f1dcf1fe): t_fe9a7c4b 실채증(02978ff 실장 후 첫 실패, 1건)이
  `login_input_mismatch` 지점에서 `visibility=hidden` + 입력 핸들 생존·값만 소실(리로드 이력 없음)을
  보여 백그라운드 탭의 폼 재렌더 가설을 지지했다. 제출 경로에 계약을 추가: pydoll 공개
  `Tab.bring_to_front`(`Page.bringToFront`의 소유자는 pydoll이며 어댑터가 명령을 재구현하지 않음)을
  컨트롤 탐색 직전과 입력값 검증 직전에 각 1회 활성화한다. 활성화는 채증을 겸한다: 지점마다
  `KORAIL login tab activation observation` 로그 1줄(관찰 지점, `activated/failed/timed_out/no_seam`
  닫힌 token, 직전·직후 재측정 `document.visibilityState`와 `hidden_to_visible` 불리언)이 남고, 해당
  제출의 활성화 집합은 `page_load_failed` 채증 payload의 `tab_activation` 필드로 병합된다. 중간 리뷰
  지적 3건(카드 t_c49fbbe9)으로 계약을 보강했다: pydoll은 CDP error 응답을 예외 없이 반환하므로
  `bring_to_front` 반환값을 검사해 `error` 필드·비정상 반환을 `failed`로 기록하고, 활성화 미확신
  (`failed`/`timed_out`, 또는 재측정이 읽히면서 여전히 `hidden`)이면 POST·클릭을 건너뛰며 기존
  `login_method_tab`/`login_input_mismatch` stage로만 기록한다(새 stage 코드·입력 재실행·강제 재시도
  없음, `visible→visible`과 측정 불가 `None`은 실패 근거 아님). 활성화 관측은 시도 단위로
  격리·정리되고 가시성 프롭은 error/exceptionDetails 동반 응답을 측정 불가로 강등한다(입력
  방식·재시도 정책·게이트 불변). RED→GREEN mock 회귀 순증 17건(활성화 파일 10건: 반환값
  판정 4·제출 생략 4·시도 격리 2, 포렌식 파일 7건: error 응답 파싱 6·측정 1)과 기존
  실패 경로 테스트 2건을 새 계약으로 다시 고정했으며(철도 무접촉), 로그인/포렌식/스텔스/composition/
  경계/런타임 계열 19개 스위트, strict mypy 185개 파일, Ruff 0.12.12 E/F/I, format ratchet
  통과. 배포 후 실로그인에서 활성화 후 입력값 보존(`fresh_value_length>0`)과 `login_input_mismatch`
  미반복 여부는 아래 운영 확인 항목으로 남긴다(배포 후 리드 재실행·해석)
- [x] 로그인 자격증명 1자 유실 복구(t_f7be51dd): 탭 활성화(t_f1dcf1fe) 배포(4a2f5b3) 후 2026-12-01
  03:44 실측에서 활성화 자체는 성공(`hidden_to_visible=true`)했으나 `login_input_mismatch`가
  `fresh_value_length=9`(회원번호 `maxlength='10'` 중 1자 유실)로 재현됐다 — 리로드가 아니라 라이브러리
  humanize 경로(pydoll `_type_text_humanized`의 오타 주입+백스페이스 복구)에서의 키 이벤트 유실이다.
  입력 계층 복구 계약 추가: 필드별 값 검증 게이트가 불일치를 찾으면 그 필드만 클리어 후 1회 재입력하고
  게이트를 다시 통과시킨다(제출 재시도 아니고 필드 재입력 1회 한도, 재입력 후에도 불일치하면 기존
  stage 코드 `login_input_mismatch`·`login_identity_clear`·`login_password_clear` 그대로
  fail-closed, 자격증명 POST 1회 정책과 제출·활성화 지점 불변). 클리어도 입력과 같은 서명으로 보낸다 —
  기본(owner) 경로는 Ctrl+A·Backspace raw 키 이벤트, 라이브러리 경로는 pydoll `clear()`, 어느 쪽도
  클리어 후 같은 검증 JS로 실제로 비었음을 확인한다. 포렌식 확장: 입력 상태 probe가 기대 길이를
  페이지 안에서만 써서 `expected_value_length`·`mismatch_position_count`(회원번호 필드 한정 위치별
  불일치 개수, 비밀번호는 길이만·원문과 위치 개수 미채증)를 payload에 추가하고, 복구 결과를
  `KORAIL login input retype field=… outcome=…`(고정 어휘 recovered/clear_failed/still_mismatch)
  로그 1줄과 `page_load_failed` 채증 payload의 `input.retype`로 남긴다. 오타 주입 정책 근거 문서화:
  주입 확률은 pydoll 모듈 상수(~2%)로 인스턴스 설정이 없고 우리 층 humanize(기본
  `KORAIL_BROWSER_INPUT_HUMANIZED=true`)는 오타를 심지 않으며, 사람이 오타를 내면 눈으로 확인한 뒤
  고치지만 매크로 자기 오타 복구는 제출 전 확인 단계가 없고 복구 자체가 유실 위험을 가진다는 차이가
  OPERATIONS/.env.example에 기록돼 있다. mock 회귀: 신규 recovery 7건(1자 유실→재입력→통과,
  재입력 후 불일치→fail-closed, 비밀번호 원문·길이 외 미노출, 위치 개수는 id 필드 한정 등) +
  clear 서명/클리어-확인 계약 4건 + 게이트 재실행 무영향 계약 1건 + 기존 로그인 계열 mock 갱신,
  로그인/포렌식/스텔스/composition/경계/런타임/reserve_once 18개 스위트 1,641건 exit 0, strict mypy
  185개 파일, Ruff 0.12.12 E/F/I, format ratchet, 컨테이너 전체 스위트(`make verify-api-container`)
  6,179건 exit 0, `docker compose config --quiet`(dummy 값) 통과. 실재 로그인에서 재입력 복구 성공
  여부는 아래 운영 확인 항목
- [ ] 후속 확인(t_f7be51dd): 배포 후 실로그인에서 1자 유실 발생 시 `KORAIL login input retype
  … outcome=recovered`로 1회 재입력에 recovering 되는지, 재입력으로도 복구 실패 시
  `outcome=still_mismatch`/`clear_failed`와 `expected_value_length` 대비 `fresh_value_length`·
  `mismatch_position_count` 패턴이 남는지 운영 로그로 확인(리드 진행)
- [x] DynaPath 랩퍼 설치 상태 채증(t_b439f1cc): 운영 A/B(12-01 03:31, 배포 d3210e6-clean)에서
  스텔스=false·DIAG=false인데도 로그인 POST request/response 모두 `x-dynapath-deferred: missing` +
  marker_code_8002/macro_err1이라 '스텔스 삽입 탓' 가설이 기각됐고, 같은 프로필에서 사람 입력은
  인증 성공(12-01 00:53 DB)이므로 남은 갈림길은 ① 랩퍼 미설치 ② 설치됐으나 장식 조건 미통과 둘뿐이다.
  동작 변경 없는 채증 전용으로 로그인 경로에 두 로그를 추가: 두 로그인 내비게이션 동안만
  `Network.requestWillBeSent`를 수동 청취해 경로에 `dyna`가 포함된 요청을 host·경로만(query는
  `query_present` 불리언, 도착 순서)으로 남기는 자산 저널 1줄 + `window.dp` typeof, XHR `open`/`send`와
  `window.fetch`의 네이티브 대 랩 여부와 길이(함수 원문 미기록), `window`의 `dyna*`/`dp*` 키 이름만으로
  남기는 설치 프로브 1줄. 로더 파일명은 세대에 따라 로테이션(t_0252daec ④: `…41P.js` → `…Y1BB.js`,
  동일 세대 내 고정)되므로 필터는 파일명 없이 경로 `dyna` 포함만으로 걸쇠 — 로테이션에 깨지지 않음을
  파라미터화 테스트로 고정. 두 로그와 제출 관찰·종관 측 채증 줄에 제출 목적 token
  (`background`/`required`/`unknown`)을 붙여 prewarm과 저장(verify-login) 표본의 장식 분기 대조가
  가능하다(t_fe9a7c4b의 `request_dynapath_deferred` 분류와 결합). mock 회귀 신규 35건(설치 프로브
  페이로드 닫힌 계약, dyna 저널 경로 필터·query 마스킹·로테이션 URL, 순서·무예외·Network enable
  소유 계약, 드라이버 배선 통합: 로더 기록→저널→프로브 순서와 flow token) + 드라이버 리스너 장부
  갱신, 로그인 계열 669건·ripples(경계/composition/auth/browser) 946건 exit 0, strict mypy 185개 파일,
  Ruff 0.12.12 E/F/I, format ratchet 통과. 컨테이너 전체 스위트는 리드 실행. ①/② 실채증 판정은
  배포 후 prewarm 재실행으로 리드 진행(아래 운영 확인 항목)
- [ ] 후속 확인(t_b439f1cc): 배포 후 prewarm 재실행에서 `KORAIL dynapath asset journal`의 자산 목록에
  로더 항목이 있는지(없으면 분기 ①: 로더 미로드), 자산 항목이 있는데 `KORAIL dynapath install probe`의
  `native`가 모두 true면 분기 ①의 설치 실패, 어느 하나 false면 분기 ②(장식 조건 미통과)로 판정하고,
  `flow=required`(저장 성공 표본)와의 `request_dynapath_deferred` 대조로 제출 경로 차이를 확정
  (리드 진행)
- [x] 브라우저 환경 기준선(t_d4c8a242): 네트워크가 연결되지 않은 테스트 컨테이너의 빈 페이지에서
  포커스·가시성, 2초간 rAF 콜백 횟수와 간격의 평균·최댓값, 500ms 타이머 4회의 실제 간격을 검증했다.
  측정 실패 시 `null`로 처리한다. 운영 로그인 코드는 변경하지 않았다.
- [x] 설치 프로브 환경 측정 배선(t_d4c8a242): 로그인 내비게이션 직후의
  `KORAIL dynapath install probe` 줄이 `env` 필드로 포커스·가시성 불리언, 2초간 rAF 콜백 수와
  평균·최대 간격, 513ms 타이머 4회의 실제 간격을 함께 기록한다. 숫자·불리언만 담고 비밀값은 없으며,
  측정 실패 시 `env: null` + `env_probe_unreadable` token으로 설치 증거와 독립적으로 무영향이다.
  mock 회귀 13건과 격리 Chromium 프로브 소스 스모크로 검증했고(타깃 mock+login 계열 exit 0),
  컨테이너 전체 스위트는 리드 수행.
- [x] 예산 분리 회귀(t_d4c8a242 리뷰): 환경 측정의 8초 예산을 설치 프로브의 ≤2초 예산과 분리해
  호출 지점에서 명시적으로 전달한다. 4×513ms 사슬 때문에 프로브는 빨라야 2.052초에 끝나므로 두 예산을
  합치면 매 로그인에서 `env`가 `null`이 된다. 2.1초 실지연 재현 회귀 2건(호출 함수·드라이버 전체 경로)으로
  고정했고, 예산을 합친 변형에서는 두 테스트가 실패하는 것을 확인했다.
- [ ] 운영 로그인 페이지 실측(t_d4c8a242): 수행하지 않았다. 배포 후 리드가 prewarm을 재실행해 `env`
  필드 값을 채증하고 '수정 방향(제출 직전 포커스·가시성 확보, rAF 드레인 대기)' vs '휴먼 대조 채증
  대기'를 판단한다. 빈 페이지 기준선만으로 실제 로그인 환경이나 보호 응답의 원인을 판단하지 않는다.
- [ ] POLICY 개정 문구(문서 카드 t_fb19d3ae 진행 중, '사용자와 같은 행동은 허용' 원칙) 확정 전 이 스텔스 계열
  병합·배포 금지(확정·동기화 후 이 항목 체크)
- [ ] 후속: 스텔스 배포 뒤 실제 자동 로그인에서 marker_code_8002/macro_err1 회피 여부 확인
  (배포 후 리드 실로그인 실험. mock 계약만으로는 실로그인 성공을 주장하지 않음)

- [x] Kanban 카드 승인 근거 기록 규칙 적용 (t_ebccac67): 워커의 "승인 대기" 재차 block 방지를 위해 모든 승인 근거(예: 채팅 코멘트 번호 또는 @멘션)를 Kanban 카드 코멘트로 남겨야 함.

Pydoll CI는 운영 이미지와 같은 Google Chrome stable을 사용합니다. 이전 bundled Chromium 140의
간헐적 초기 navigation 정지는 해당 PID·포트 일치, CDP reader 연결 유지, fixture HTTP 요청 0건까지
관측했으며 원인은 미확정입니다. 동일 Pydoll fixture 전체와 Python Playwright의 직접 CDP 검증은 유지합니다.

## 서버 측 보호 대기 예약 게이트 (2026-11-30)

- [x] 결함 확인(t_630068c3 리뷰): 보호 정지 중에도 서버는 관측만 멈추고 예약 생성·제출은 통과함.
  정지 상태는 `provider_account_management` 내부에서만 참조돼 예약 경로와 연결이 없었음
- [x] 새 예약 생성 fail-closed: 현재 계정 revision에 보호 정지가 유효하면 공식 운영사 새 대기를
  409(`provider_protection_conflict` / `protection_halted`)로 bookkeeping 전에 거부하고 정지 기록을
  남기지 않아 해제 후 재시도 가능. mock 여정은 게이트를 조회하지 않음
- [x] 예약 제출 fail-closed: 계정 행 lock 안에서 정지가 확인되면 운영사 어댑터를 dispatch하지 않고
  대기를 `auth_required`(reason=`provider_protection_halted_before_reservation`)로 대기시키며
  attempt를 만들지 않음. 검증된 재로그인 뒤 인증 복구로 자동 재개되는 것을 계약 테스트로 확인
- [x] 생성 경로 HTTP 번역(403/409/422)을 공용 모듈로 옮겨 라우터와 composition facade가 같은
  계약을 공유하도록 하고, 두 모듈의 import 경계·facade 서명 계약을 갱신
- [x] 문서 동기화: `docs/POLICY_AND_SAFETY.md`(자동화와 보호 조치), `docs/OPERATIONS.md`(보호 정지
  운영 절차)에 서버 측 게이트 동작과 자동 재개 근거를 기록
- [ ] 배포 후 실 운영사에서 보호 정지 계정에 409 응답과 보호 해제 뒤 자동 재개가 실제로 동작하는지
  운영 확인(로그인·예매를 건드리지 않는 범위에서)

## 보호 정지 커밋 창 프로세스 간 차단 (2026-12-02, REPORT #270 관점 1)

- [x] 결함 확인(리드 최종 판정): 정지 판정 후 쌍 커밋 성공 전 창에서 DB만 읽는 다른 프로세스의
  생성·claim이 열려 있었고(커밋 전 행은 `authenticated` 잔존), 메모리 폴백은 판정 프로세스만 막았음
- [x] 두 커밋 계약 구현: 보호 판정 직후 `protection_halt_pending_*`(선행 울음표)를 먼저 커밋해
  모든 프로세스의 생성·claim 게이트를 DB만으로 닫고, `record_provider_protection_halt`의 쌍
  문장이 같은 UPDATE에서 울음표 지움을 제거해 두 쓰기 사이 창을 차단. CAS miss는 어느 단계에서든
  판정 만료로 확정(`provider_account_management/application.py`, `runtime.py`, `protection_gate.py`)
- [x] claim 게이트 보강: 잠긴 계정 읽기가 울음표 지움을 함께 평가(`reservations/execution_application.py`).
  울음표만 커밋된 창(행은 `authenticated`)의 fixture에서 어댑터 호출 0·attempt 없음·
  `provider_protection_halted_before_reservation` 파킹을 계약 테스트로 고정
  (`tests/test_reservation_execution_application.py::test_pending_halt_fence_closes_claim_with_zero_dispatch`)
- [x] 쓰기 실패을 정상 무정지로 읽지 않음: 울음표·쌍 동시 실패 시 판정은 pending 유지(판정 프로세스는
  메모리로 fail-closed), 복구 틱이 수요·어댑터 호출 없이 재시도, 울음표 커밋 성공 순간부터 전 프로세스
  게이트 닫힘, 쌍 확정 후 울음표 소거까지의 수렴을 테스트로 고정
  (`tests/test_provider_runtime.py::test_halt_pending_fence_failure_keeps_verdict_unsettled_until_both_writes_succeed`)
- [x] 보존 검증: revision 회전 시 울음표도 쌍처럼 자동 만료(구 세대의 울음표는 새 세대를 fence하지
  않음), 같은 세대 명시적 해제·검증 로그인은 울음표 지움도 함께 제거, 무수요 자동 재로그인 금지 계약
  유지(회전/회피 케이스 테스트 갱신)
- [x] 마이그레이션 `0043_protection_halt_fence`(컬럼 2개 + null-페어 CHECK)과 upgrade/downgrade·
  제약·null 기본·기존 halt 행 데이터 보존 왕복 계약 테스트(`tests/test_migration_0043.py`),
  스키마 컬럼 집합 단정 갱신
- [x] 영구 차단 방지(해제 조건) 고정: 울음표만 남은 크래시 창에서 쌍 전용 명시 해제는 no-op
  (fail-closed)이고, authenticated 쓰기(프리웜 AUTHENTICATED 판정·설정 화면 검증 로그인)가
  울음표 지움을 제거하며, 어떤 auth 회전도 울음표를 자연 만료시킴
  (`tests/test_provider_protection_reservation_gate.py::test_fence_only_crash_state_releases_only_through_auth_writes`)
- [x] 문서 동기화: `docs/POLICY_AND_SAFETY.md`(두 커밋 계약 문단), `docs/OPERATIONS.md`(울음표 운영
  절차·생성 쿼리 무잠금 경계) 갱신
- [ ] 배포 후 실 운영 확인: 실제 보호 판정에서 울음표→쌍 수렴 로그(정지 커밋 실패 시 재Persist가
  울음표로 다른 프로세스를 닫는 창)가 운영 로그에서 관측되는지 확인(t_0146bef8 시점 미관측 — 운영 확인 항목으로 유지)

## 설치 등록 수동 재등록 (v1.5.3→v1.5.8, 2026-12-04)

- [x] 재등록 필요 확인: mac 운영 설치(공식 1.5.3 계보)에 overlay 수동 배포로 v1.5.8이 돌지만
  설치 기록과 `railwait status`·관리 화면은 1.5.3을 표시했다. 정식 경로 3종이 모두 막힌 것을
  CLI 소스로 확인했다 — 공식 앱 업데이트(1.5.8 서명 번들에 1.5.3 `compatible_from` 없음, 서명
  번들 DB revision 0042 vs 실행 DB 0043), 로컬 패키지 업데이트(`release_source`가
  `local_package` 아님 + postgres·redis 이미지 문자열·DB revision 동일성 요구), 서비스 구성
  비교(`expected_images`가 ghcr 1.5.3 기준으로 실행 중인 로컬 빌드 이미지와 불일치)
- [x] 재등록 실행(컨테이너 재시작 없음·데이터 무변경): `install.json`의 `release`를 1.5.8로,
  `expected_images`를 실행 컨테이너의 `Config.Image` 문자열 exact로, `database_revision`을
  실행 값 `0043_protection_halt_fence`으로, `compose_file`을
  `releases/1.5.8/compose.release.yml`(실행 스택 렌더 결과, 권한 600, infra·`.env.example`는
  1.5.3에서 복사)로 맞추고 `bundle_hashes`를 실제 해시로 갱신했다. 백업:
  `.railwait/install.json.bak-pre158-20261204-0102`
- [x] 재등록 후 확인: `railwait status --path <설치 폴더>`가 `릴리스: 1.5.8 · 설치 단계: complete ·
  healthy: true`를 14개 서비스 전체에서 출력(exit 0. 2026-12-04 문서 개정 때 재확인 — 실행 중
  컨테이너 14/14의 `Config.Image`가 `expected_images`와 exact 일치, `compose.release.yml`의
  sha256이 `bundle_hashes`와 일치)
- [ ] 사용자 승인 대기: 호스트 관리 CLI 바이너리 교체. `.railwait/bin/railwait`는 여전히
  1.5.3이다(실측: `railwait --version` → `railwait 1.5.3 darwin/arm64`).
  `railwait manager upgrade --path <설치 폴더>`로 1.5.8 CLI를 교체하기 전까지는 CLI 버전 출력만
  1.5.3으로 보인다(교체는 배포 변경이라 승인 후 별도 실행)
- [ ] 운영 확인: 재등록된 `compose.release.yml`에 `.env`·시크릿 값이 베이크돼 있으므로 `.env`
  값을 바꾸면 그 파일을 `docker compose config`로 재렌더하고 `bundle_hashes` 해시를 함께
  갱신한다

## 웹푸시 연속 실패 단계적 자동 정리 (t_25aaa462, 2026-12-06)

- [x] 마이그레이션 `0044_webpush_consecutive_cleanup`(`0043_protection_halt_fence` 다음 헤드):
  `notification_channels`에 `consecutive_failures`(NOT NULL, 앱 소유 기본값)·`disabled_reason`
  (NULL=관리자 수동 비활성) 컬럼 추가. 서버 기본값은 추가 시 `0`으로 주고 두 번째 배치 블록에서
  제거하며, 기존 행은 0을 보존한다. upgrade/downgrade 왕복·레거시 행 보존·스키마 컬럼 집합
  단정 테스트(`tests/test_migration_0044.py`), 헤드 단정 16개 파일 갱신, 리비전 길이 관례
  (`<= 32`) 확인
- [x] 발송 루프 단계적 정리: 401/403(`webpush_vapid_auth_failed`)은 한 번의 실패로 비활성화하지
  않고, 채널별 연속 실패가 10회(`WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT`)에 도달하면 자동
  비활성화+사유 기록+이벤트 즉시 FAILED. 성공 시 카운터 리셋, 새 구독 재등록·관리자 재활성화·
  중복 채널 병합 시에도 카운터 초기화. 404/410·400 즉각 비활성화(사유 기록)는 불변
- [x] 같은 배치 발송 결과 보존: 발송 여부를 사전 sendable 스냅샷으로 인덱스별 적용
  (`results_by_index`) — 같은 배치에서 임계 도달로 채널이 비활성화되어도 이미 성공한 발송이
  미시도 실패(`channel_missing_or_disabled`)로 덮어써지지 않는다. 성공 시 재활성화는 자동
  비활성 사유(`webpush_vapid_auth_failed`)만 되돌리고 404/410·400·관리자 비활성은 보존한다.
  재등록 뒤 도착한 낡은 결과는 `_channel_row_moved_during_send`가 감지해 새 구독의 스트릭·
  상태에 영향을 주지 않는다
  (`tests/test_notification_delivery.py` 회귀 12건: 한도 도달 자동 비활성화, 중간 성공 리셋,
  비활성화 후 재시도 0건, 같은 배치 성공+401 보존·재활성화, 성공 리셋의 실패 집계 선행,
  만료 채널 뒤이은 성공 보존, 재등록 뒤 낡은 실패(401) 무영향, 어드민 비활성 경쟁 성공 보존,
  재등록 뒤 낡은 만료(404) 무영향, 임계 뒤 영구 실패(404) 사유 승격, 임계 뒤 영구 실패(400)
  사유 승격, 조회~쓰기 창 안 재등록이 새 구독 보존)
- [x] 임계 도달 뒤 영구 실패의 사유 승격: 같은 배치에서 임계 자동 비활성 뒤 404/410·400 영구
  실패가 도착하면 `disabled_reason`을 영구 카테고리로 승격하고 비활성을 유지한다 — 뒤이은
  성공은 SENT/attempts=1을 보존하되 되살리지 않고, 다음 배치에서 전송 0건
  (`channel_missing_or_disabled`). 영구 실패 분기(`error.disable_channel`)가 비활성 재확인
  (`not channel.enabled`) 앞에 와야 배치 내 선후와 무관하게 승격된다
- [x] 별도 세션 경합 창 직렬화(#553): 비교 조회(`_channel_row_moved_during_send`, 행 잠금 없음)가
  일치한 뒤~채널 상태 쓰기 전에 재등록이 커밋되면 PK만 쓰는 절대값 UPDATE가 구 구독의
  `enabled=false`·스트릭·사유를 새 구독 식별자 위에 그대로 찍는다(격리 PostgreSQL 16 두 세션
  재현). 채널 상태 쓰기 전부(임계 비활성·영구 사유 승격·성공 리셋/재활성화)를 조건부 갱신
  `_apply_channel_state`(WHERE 식별자 컬럼 쌍 `web_push_device_key`+`config_ciphertext`)로
  직렬화해 창 안에서 0행 no-op으로 만들고, 이벤트 결과 기록(attempts·last_error·SENT/FAILED)은
  무관하게 보존한다. 결정적 검증: `tests/test_reread_race.py`(리드 #542 재현, 회귀로 커밋) +
  `test_reregister_between_read_and_write_keeps_new_subscription`(SQLite 창 회귀) + 격리 PG
  두 세션 시나리오(조건부 갱신 0행 vs 구 코드 PK-only 1행, 임시 DB)
- [x] 어드민 계약: 채널 조회 응답에 `consecutive_failures`·`disabled_reason` 노출
  (`NotificationChannelRead`), 모델 컬럼 화이트리스트·기본값 단정 갱신
  (`tests/test_notification_channel_model_contract.py`)
- [x] 문서 동기화: `docs/OPERATIONS.md` 알림 채널 섹션에 "401/403 단계적 정리 기준" 문단 추가
- [x] `0044` 격리 PostgreSQL 검증: 전용 DB(`rail_waitlist_acceptance_*`)에서 전체 체인
  0040→0043 업그레이드 후 두 컬럼 부재 확인 → 0044 업그레이드 후 `consecutive_failures`
  (NOT NULL·서버 기본값 없음)·`disabled_reason` NULL 가능 확인 → 0043 복귀 후 컬럼 제거·
  `alembic current`=0043 확인 (테스트 이미지 컨테이너에서 실행, 검증 후 DB 드롭)
- [x] 배포 순서: migration 서비스가 `alembic upgrade head`로 먼저 실행되고 api·worker가
  `service_completed_successfully`로 뒤따른다(compose `depends_on`) — OPERATIONS의 "기동 시
  자동 적용" 문구와 업데이트 절차(전체 서비스를 같은 revision으로 재생성)와 정합
- [x] 구버전 쓰기 호환성(왕복 항목과 분리): 0044 창(컬럼 추가 후 서버 기본값 제거 상태)에서
  구버전 코드의 채널 INSERT는 `consecutive_failures`의 NOT NULL·서버 기본값 부재로 실패한다 —
  마이그레이션과 코드 갱신을 한 번의 배포로 끝내고, 복귀 시에는 이전 리비전 전체 서비스를
  재생성해야 한다(마이그레이션만 0043으로 되돌리고 신버전 코드를 유지하는 부분 복귀 불가)
- [ ] 배포 후 실 운영 확인: 기존에 401/403이 반복되던 실패 구독이 연속 10회 후 자동
  비활성화되고 `disabled_reason`=`webpush_vapid_auth_failed`로 남는지 운영 로그에서 확인
  (t_25aaa462 시점 미관측 — 운영 확인 항목으로 유지)
- [x] 2026년 12월 8일 KORAIL 좌석 조회 `expand_results_incomplete` 재발(설 연휴 프로모션 팝업이 첫 행
  렌더 직후 마운트되며 `더보기` 클릭을 가로챔, 관측-마운트 경합)을 어댑터 컨테이너 CDP 포렌식으로
  확정하고, 클릭 직전 히트 테스트 가드(`event=result_click_covered`)와 무성장 시 공지 해제 후 재클릭
  1회(`event=result_expansion_retried`) 복구 계약을 추가 — 수정 전 RED·수정 후 GREEN, 컨테이너 전체
  스위트 6477건 통과(t_e60e7b30)
- [ ] 배포 후 실 운영 확인: 설 연휴 팝업 조건에서 `event=result_click_covered`·
  `event=result_expansion_retried` 관측과 10행 초과 조회의 성공 반환(HTTP 200·trains>0)을 운영 로그에서
  확인(t_e60e7b30 — 배포와 실조회 확인은 리드 몫)

## 보호 신호 자동 중단 모의 회귀·공식 앱·웹 안내 (t_29351d94 완료 기준 재정의 ②③, 2026-12-16)

- [x] 완료 기준 재정의 ②(보호 신호 자동 중단 모의 회귀): 신규 테스트
  `apps/api/tests/test_korail_protection_signal_stop_simulation.py` — 라운드 3 재작성(`daf7c91`):
  시험 전용 판단 루프를 제거하고 제품 자동 요청 진입점(`PydollKorailBrowserClient.verify_credentials/
  prewarm_credentials`)을 직접 구동하되 브라우저 세션 경계만 모의로 대체(신규 네트워크 접속 0회·실계정
  로그인 0회)해 다음을 계약 고정: 봉투·모달 각각 첫 보호 응답 이후 같은 호출 내 추가 업스트림 요청 0건
  (세션 경계 카운터 동결), 보호 홀드 대기 중 자동 틱 반복에도 업스트림 호출 수 불변, 정상 응답 대조군
  (홀드 만료 후 복구), 제출 간격 게이트(간격당 제출 1회·지터는 플로어 상향만), 정책 분류(-8003 등 보호
  신호 → AUTH_REQUIRED+300초+수동 재개+공식 안내 handoff, 429/무관 코드 대조군), 페이지 마커 분류(코드
  문자열·모달 문구 발화, 봉투 JSON 따옴표 한계 명기), 보호 홀드 사다리(6h→12h→24h 캡, 인증 증거로 계단
  초기화하되 현재 홀드 유지), 정지 쌍·개정 펜스(행 개정 일치 세대에서만 게이트 종료, 최신 인증 쓰기
  회전에서 자체 만료) — 컨테이너 러너로 신규 9건+인접 쿨다운 회귀 61건 합 70건 통과(exit 0).
  명령(저장소 루트에서 복사해 실행, 파일명 분절 없음):

  ```
  ~/.hermes/scripts/korail-test-container.sh --worktree .worktrees/t_29351d94 tests/test_korail_protection_signal_stop_simulation.py tests/test_korail_provider_cooldown.py -q
  ```

  제품 경로 대조(인증 액터·봉투 증거·좌석 소스·브라우저 자동화 파일 4종) 200건 통과(exit 0) — 두 실행
  모두 `network=none`(코레일 호출 0)
- [x] 완료 기준 재정의 ③(공식 앱·웹 안내): `docs/OPERATIONS.md` '보호 안내 또는 호출 제한' 절에 공식
  앱·웹 이용 안내 문안 추가 — POLICY_AND_SAFETY '자동화와 보호 조치'("다시 확인이 필요하면 공식 앱이나
  홈페이지를 이용하세요")와 동일 지침이며, 이 확인이 어댑터의 자동 요청 예산과 무관하고 보호 대기 중
  자동 재시도 간격을 앞당기거나 대체하지 않음을 명문화
- [x] 보고서 후처리(라운드 2 통과 판정 후속): 목적 재정의 3항목·정책 준수 절·정정 대조표 §7-9 수록,
  행 66~67 엔드포인트 µs 정밀도 통일(리뷰 비차단 노트①), 전체 이력 diff 검사 갈음 노트(리뷰어 코멘트
  987 기술 노트 처리)


## 조회 단계 제한 승격 분리 — 로그인 홀드와 조회 쿨다운 (t_3d9c9b56, 2026-12-19)

- [x] 승격 분리 수정(12-17 '차단 메커니즘 확정 수용'의 부분 개정): 조회/replay 단계의 -8003/http_replay 계열 제한 마커가 인증 유지 세션(login_failures=0)에서 공유 로그인 홀드(`provider-admission`)+보호 에스컬레이션 사다리(스텝1=6시간)까지 승격되어 관측 목표·UI '자동 로그인 대기'가 수 시간 밀리던 버그를 수정했다(12-19 새벽 실측 04:26:41·04:41:40 재발 포함). `korail_sidecar/search_coordinator.py`가 조회 보호·레이트리밋 판정의 공유 게이트 게시를 제거하고 브라우저 게이트 해제 전 프로세스 로컬 조회 쿨다운 선택(오픈)(버스트 방지 유지), `korail_sidecar/pydoll/search_actor.py`의 조회 경로(replay 패스·브라우저 루프)가 `observe_provider_protection()` 호출을 제거했다(세션 정리·재발생 유지). 공유 승격은 로그인 제출 실패(5xx 300→600→900초)·로그인 시도 중 보호 신호·예약 흐름 보호 판정·장애 홀드(`query_failed` 최소 300초)가 전담하며 이 계약들은 그대로 보존한다. 조회 제한으로 관측 목표가 수 시간 밀리지 않고(공유 홀드 미개화 → `observation_deferred_until`이 60초급 조회 쿨다운 키만 반영), UI '자동 로그인 대기' 매핑(`providerRuntime.ts`의 `login_gate` 파생)은 실제 로그인 홀드가 있을 때만 발화한다.
- [x] RED→GREEN 회귀: 신규 `apps/api/tests/test_korail_query_stage_restriction_policy.py` 6건 — 실측 재현(인증 유지 세션 + 조회 단계 `marker_code_8003`/stage=`http_replay`)으로 홀드 미생성·조회 쿨다운 전용·쿨다운 만료 후 재시도 성립·제한 반복 무동결(리드 추가 기준 ⑩)·레이트리밋 변형·로그인 홀드 특성 가드·액터 수준 비승격을 고정. 수정 전 RED `5 failed, 1 passed`(exit 1, 실패 메시지 `provider_access_restricted retry_after=21600s` = +6시간 승격 실재 재현) → 수정 후 `6 passed`(exit 0). 구 계약 테스트 4건을 승격 0회 계약으로 갱신·개명(테스트 수 불변): `test_korail_browser_automation.py`의 단일 게시 계열 3건(`..._does_not_publish_a_shared_hold` 2건, `..._does_not_escalate_the_ladder` 1건 — t_cedde08c 이중 승격 방지 계약은 게시 0회로 대체되어 구조적으로 소멸)과 `test_korail_pydoll_browser.py::test_direct_search_macro_json_protection_without_shared_hold_or_ui_fallback`(구 `..._without_retry_or_ui_fallback` — 첫 번째 전체 스위트에서 실패 관측 후 개정 계약으로 갱신, 재실행 통과).
- [x] 검증(워크트리, 컨테이너 러너 `network=none`, 워크트리 마운트 헤더 대조): 전체 컨테이너 스위트 `7371 passed, 8 skipped`(exit 0 — 첫 실행은 구 계약 테스트 1건 실패 관측 → 갱신 후 클린), 컨테이너 타깃 `tests/test_korail_browser_automation.py` `104 passed`(exit 0), 호스트 신규+액터+오너 `80 passed`·인접 7파일 `1287 passed`·`test_korail_pydoll_browser.py` `71 passed`(모두 exit 0), ruff(E,F,I)·format ratchet·mypy(200 files)·`uv lock --check` 전부 exit 0, `git diff --check` 클린. 실계정 로그인·예매·결제·알림 발송 호출 0(mock/피처스처만), 비밀값 원문 미적재.
- [ ] 재배포 뒤 운영 확인: 어댑터 로그에서 `outcome=provider_access_restricted stage=http_replay` 발생 시에도 `rail-waitlist:korail:provider-admission:v1` 해시가 생성되지 않는지(redis EXISTS 확인), `protection-escalation:v1` 스텝이 움직이지 않는지, 설정 화면에 '자동 로그인 대기'가 뜨지 않는지, 좌석 조회가 약 60초 후 재시도로 정상 관측되는지 확인한다. 12-19 리드의 수동 DEL(04:38·04:42)은 구 행동의 긴급 해제이며 수정 배포 후에는 조회 제한에 대한 수동 해지가 불필요하다(운영 가드 2분 자동 해제 크론은 리드가 제거 시점 결정 — 05:05 메모).
- [x] 리플레이 페이싱 가드(리드 ②, 12-19 05:05 범위 흡수): 비브라우저 HTTP 리플레이 단축 경로에 ① 리스 설치(콜드 스타트 브라우저 조회 성공) 이후 첫 리플레이 최소 연령(`KORAIL_BROWSER_REPLAY_FIRST_SEARCH_MIN_AGE_SECONDS`, 기본 30초)·② 동일 경로 직전 리플레이 대비 최소 간격(`KORAIL_BROWSER_REPLAY_MIN_CALL_INTERVAL_SECONDS`, 기본 10초)을 넣고, 미달 시 리플레이 호출을 보류해 `event=replay_paced reason=first_replay_too_early|call_interval`를 남긴 뒤 같은 요청 안에서 사용자 동급의 브라우저 조회로 폴백시킨다 — 조회는 성공하고 계정은 동결되지 않는다('좌석 조회가 실제로 성공' 완료 기준). 12-19 포렌식의 교차 패턴(형태 A: 설치 후 2~9초 첫 리플레이 -8003, 형태 B: ~2초 간격 연쇄 중 1건 제한) 대응이며 사용자 지시 "시간 단위 스로틀은 우리 지침의 지향성이 아니다"를 OPERATIONS/POLICY 문구에 반영했다. 매니저 기본값 0(비활성)이라 기존 테스트 계약은 불변이고 운영 값만 사이드카 런타임 환경변수 배선이 주입한다(.env.example 형식 기록). 회귀: 매니저 3건(첫 리플레이 페이싱→연령 경과 후 수행·리스 보존, 최소 간격 미달 보류→경과 후 수행, 비활성 시 즉시 재사용 보존)+액터 1건(얇은 리스에서 조회가 브라우저 흐름으로 성공·리플레이 호출 0회·공유 홀드 없음) — RED `4 failed`(신규 파라미터 부재 TypeError) → GREEN 인접 2파일 `17 passed`(exit 0).
- [ ] 배포 뒤 페이싱 실증 확인: 콜드 스타트 직후 조회에서 `event=replay_paced reason=first_replay_too_early`가 관측되고 같은 호출이 브라우저 조회로 성공하며, 이후 동일 경로의 `-8003(stage=http_replay)` 발생 빈도가 줄어드는지 어댑터 로그로 확인한다(사용자 12-19 13:49 열차 실사용 — '동결 안 함'만이 아니라 조회 성공이 완료 기준). 가드는 두 환경변수(0=끄기)로 조정·해제 가능하다.
- [x] 리플레이 패스치 부활 — 리스 앵커 의미 수정(카드 t_353ee16f, 사용자 승인 12-21 «응 승인해볼겡», t_1da64f8d 보고서 §4 제안 A): 관측 루프가 공식 조회를 반복할 때마다 리스를 새 앵커로 재설치해 첫 리플레이 연령 가드(`KORAIL_BROWSER_REPLAY_FIRST_SEARCH_MIN_AGE_SECONDS`, 기본 30초)가 영구 미달되던 구조 결함(24.4시간 관측 `search_succeeded` 0건·`replay_paced reason=first_replay_too_early` 6,497건·`lease_created` 6,517건≈호출 수 1:1)을 수정한다. 이제 유효한 기존 리스(TTL·사용 잔여 모두 남은) 위의 재설치가 원 캡처 시각 앵커(`created_at`)·직전 호출 시각(`last_call_at`)·사용 회수(`searches_started`/`replay_calls`)를 보존하고 `event=lease_anchor_preserved`를 남기며, 캡처 자료만 새 공식 조회 것으로 갱신된다. TTL 만료·사용 한계 도달 시에는 기존대로 새 세대가 시작되고 가드 값(30초/10초)·TTL·한계는 불변이다. 회귀: 매니저 계약 테스트 4건(연속 재설치 속 원 앵커 기준 리플레이 재개·잔여 예산 보존(한계 도달 시 `search_limit` 퇴역)·만료 리스는 보존 없이 새 세대·재설치 후 최소 간격 앵커 연속성(`reason=call_interval` 유지)) — RED `3 failed`(기존 10건 통과, 실패 로그에서 `wait_seconds=28` 데스스크루 서명 확인) → GREEN 인접 4파일 `51 passed`(exit 0) + ruff/format-ratchet/mypy(200 files)/`uv lock --check` 전부 exit 0. 문서 동기화: OPERATIONS.md(앵커 보존 단락)·.env.example·compose.yml 주석. 효과 수치(게이트 사용률·조회 주기 단축)는 보고서대로 전부 추정 — 스테이징 A/B(어댑터 로그에서 `search_succeeded`>0 확인 후 게이트 사용률·elapsed 분포 비교) 실측으로 대체하며, 배포·운영 재시작은 별도 사용자 승인 영역이다.

## 코레일 조회 제한 에피소드 감시 (t_80e34039, 2026-12-21)

- [ ] 운영 반영 뒤 [조회 제한 감시](docs/QUERY_RESTRICTION_MONITORING.md)가 실제 브라우저 어댑터 컨테이너의 로그를 읽고 상태를 이어가는지 확인한다. 자연 발생한 에피소드에서 시작·지속 보고·복구 종결이 `#유지보수`에 전달되고, 시작에만 리드 멘션이 붙는지 확인한다. 검증을 위해 조회를 추가로 요청하거나 상태 파일을 초기화하지 않는다.

## 조회 제한 에피소드 완화 — 거부 후 점진 백오프·쿨다운 램프 (t_935016a2, 2026-12-23)

- [x] 백오프 램프 도입: 12-22/23 조회 제한 에피소드(13시간+ OPEN·성공 0건)에서 코레일이 조회에 HTTP 200 + `{"errCode":"macro_err1"}`로 거부하는 동안 고정 60초 쿨다운 재시도(~56건/시간)가 제한 창을 유지해 POLICY_AND_SAFETY '과잉 반복·거부 후 강제 재시도' 금지 원칙과 충돌하던 문제를, 연속 거부 관측 수에 비례해 조회 쿨다운을 base×(1,2,5,10) 램프로 점진 확장(기본값 60초면 60→120→300→600초 상한)하고 성공 관측 시 리셋해 base부터 다시 시작하는 방식으로 해결한다(관측 루프의 빠른 복구 경로 보존). 순수 정책 모듈 `korail_sidecar/protection_backoff.py` 신설(카운터·저장소·로그는 소유자 보유), 어댑터 코디네이터(`search_coordinator.py` — 카운터 증가는 게이트 핸들러 1회만, 외부 핸들러는 값 재계산이라 이중 증가 없음)와 API 쿼리 런타임(`korail_browser_query_runtime.py` — 공유 홀드 `korail-browser` 키가 같은 사다리를 쓰고 관측 지연 `observation_deferred_until`에 그대로 반영) 양쪽에 배선한다. `outcome=provider_access_restricted` 로그의 `cooldown_seconds=` 값은 지금 단계 램프 값이 되며 마커 리터럴은 불변이라 `query_restriction_scan.py` 감시 계약이 보존된다. 불변: rate_limited(429)·source_unavailable·장애 홀드 경로, 공유 로그인 홀드·보호 에스컬레이션 사다리 미개화(12-19 개정), 예약 1회 제약. korail2 계정소스(`KorailLiveSeatSource`)는 src 내 생성 지점이 없어(테스트·경계 핀에만 존재) 프로덕션 조회 경로는 브라우저 어댑터 램프가 전량 커버한다.
- [x] RED→GREEN 회귀: 신규 `apps/api/tests/test_korail_protection_backoff_policy.py` 4건(사다리 형상·상한 고정·base 비례 확장·비정상 카운터 방어) + `test_korail_query_stage_restriction_policy.py` 갱신 — 기존 무동결 테스트를 램프 값 직접 검증(6사이클 60/120/300/600/600/600, 홀드 중 프로브가 Chromium에 도달하지 않음)으로 확장하고 성공 리셋 테스트(거부 2회로 2단계까지 올린 뒤 성공 관측 시 다음 거부가 base)를 신설, `test_korail_browser_seat_source.py`에 API 공유 홀드 2건(확장 300/600/1500/3000/3000 + 성공 후 base 리셋 — 리셋 확인은 캐시를 우회하는 다른 출발 시간대 키로 수행)을 추가했다. RED: 수정된 src 2파일을 스태시한 구 코드에서 `2 failed, 6 passed`(exit 1 — 실패 로그에서 고정 `cooldown_seconds=60` 재시도 확인) → GREEN 호스트 `14 passed`(exit 0), 컨테이너 타깃 `tests/test_korail_browser_seat_source.py tests/test_korail_browser_automation.py` `134 passed`(exit 0, 워크트리 마운트 헤더 대조). 기존 단일 거부 계약(`cooldown_seconds=60` 리터럴 핀)은 첫 거부가 base를 유지하므로 달라 없어 그대로 통과한다.
- [x] 검증(워크트리, 컨테이너 러너 `network=none`, 마운트 헤더 대조): 전체 컨테이너 스위트 `7472 passed, 8 skipped`(exit 0, 3분 43초), `uv lock --check`·ruff(E,F,I)·format ratchet·mypy(200 files) 전부 exit 0, `git diff --check` 클린. 실계정 로그인·예매·결제·알림 발송 호출 0(mock/피처스처만), 비밀값 원문 미적재. 문서 동기화: OPERATIONS.md('보호 표면' 단락 램프 계약 + `ProviderCooldown` 불릿 교차참조), POLICY_AND_SAFETY.md(조회 단계 제한 단락 램프 조항), .env.example(`SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS`가 램프 기준값임을 주석 기록 — 키·값 행은 불변).
- [ ] 배포 뒤 운영 확인: 자연 발생한 에피소드에서 어댑터 로그 `outcome=provider_access_restricted ... cooldown_seconds=` 값이 연속 거부에 따라 60→120→300→600으로 넓어지고 에피소드 중 조회 빈도가 종전 ~56건/시간에서 크게 낮아지며, 복구 관측 뒤 다음 거부가 base로 되돌아가는지 확인한다(배포·컨테이너 재생성은 사용자 승인 영역). UI 배너 문구는 후속 카드 t_92c0e47c에서 '조회 대기 시간에는 서버가 운영사에 대한 재시도 간격을 점차 넓혀 나갑니다'(뒤의 미확인 유지·행동 미 제공 문장 유지)로 개정해 램프 실동작(쿨다운 창 안에서는 무재요청, 창 사이에는 간격이 벌어지며 재시도)과 정합시켰다 — 배포 뒤 배너 노출과 어댑터 로그의 램프 확장·복구 리셋을 함께 확인한다.
## 조회 차단 에피소드 재시도 루프 출처 특명과 워치 서리 계약 고정 (t_11786671, 2026-12-24)

- [x] 출처 특정(읽기 전용 포렌식): 에피소드 중 ~64초 주기 seat-snapshot 강제 재시도 호출자는 API 컨테이너가 아니라 **워커**다 — 어댑터 접근로그 클라이언트 172.18.0.9를 `docker inspect`로 대조(api=172.18.0.8, worker=172.18.0.9), 셀러리 비트 태스크 `rail_waitlist.worker.process_due_watches`(1초 주기, 활성 워치 1건 `1df85b09` OFFICIAL_WAITLIST). 체인: 만료 워치 관측 → `observe_seats` → 어댑터 `POST /v1/seat-snapshot` → `macro_err1` 거부 423 → ERROR 관측 결과 → `observation_deferred_until()`가 공유 홀드(`rail-waitlist:seat-status:cooldown:korail-browser`, 당시 TTL 60초) 만료 지점을 읽어 `defer_watch_group_observation`으로 유예(`cooldown_until == next_check_at`, DB 실측: 다음 확인 == 갱신시각+60초) → 만료 순간 재조회 + 처리 오버헤드 ~4초 ≈ 64.1초(어댑터 로그 거부 728건, 이벤트 간격 중앙값 64.1초·n=727). 무관 확인: 조회 제한 감시 스캔 루프(로그 판독 전용), 프리워밍(로그인 경로), 스케줄러 인큐 자체(만료 워치 없으면 0.025초 내 종료).
- [x] 정책 제안 문서화: POLICY_AND_SAFETY.md 조회 단계 제한 단락에 워치 유예-램프 연동 계약, 재개 조건(TTL 경과 후 단발 저주기 프로브), 종료 판정 기준(마지막 제한 이후의 조회 성공 = 감시 스캐너 `EPISODE_CLOSE RECOVERED`, 안티플래핑), 알려진 한계(프로세스 메모리 카운터 리셋 — 워커 스윕별 리셋이 정상 케이스이고 소유자 재시작 리셋은 특수 사례, 동일 만료 지점 다중 워치 동시 기상)와 지터 상한안(유예 시간의 0~10%, 워치 유예 계층에만 적용해 어댑터 `cooldown_seconds=` 마커 리터럴 불변)를 **미구현 제안**으로 기록. OPERATIONS.md 보호 표면 단락에 출처 특정 결론과 워커 로그 마커 `event=observation_group_deferred`(`stage=before_query|after_error`, `defer_seconds=`, `watch_count=`) 설명을 동기화.
- [x] RED→GREEN 회귀: 신규 `apps/api/tests/test_observation_restriction_loop.py` 4건 — 연속 거부 5사이클 유예 램프 확장 고정(60→120→300→600→600 상한, `cooldown_until == next_check_at` 불변, 만료 순간 재만료 재현), 성공 관측 → 관리자 기본 인터벌(행 없음 5초) 복구 + 다음 거부 베이스 리셋(소유자 리셋 계약의 관측 그룹 단면), 에피소드 중 사이트 재호출 차단(pre-check 유예로 observe_calls=0), 유예 로그 마커 필드 단정. RED: 마커 테스트 2건 failed(호스트) — 나머지 계약 고정 2건은 즉시 통과로, 출처 모듈의 유예-램프 연동 계약이 기존 구현(`ec3aa58`, 미배포)에서 이미 충족함을 증명하는 근거 → GREEN 호스트 4 passed(exit 0)·컨테이너 타깃 `4 passed`(exit 0, 마운트 헤더 `code=...t_11786671` 대조). 구현 diff는 `observations/group_application.py` 구조화 로그 추가(헬퍼 `_log_group_deferred` + 호출 2곳)뿐 — 동작 불변, 관측 가능성만 보강.
- [x] 검증(워크트리, 컨테이너 러너 `network=none`, 마운트 헤더 `code=...t_11786671` 대조): 대상 컨테이너 `tests/test_observation_restriction_loop.py` `4 passed`(exit 0), 관련 회귀 `test_observation_group_application.py`+`test_worker.py` 호스트 `117 passed`(exit 0), ruff(E,F,I)·format ratchet exit 0, mypy 신규 오류 0(HEAD 베이스라인 스태시 대조 — 기존 5건 동일 집합), `git diff --check` 클린. 전체 컨테이너 스윕 1회차 `7475 passed, 8 skipped, 1 failed`(exit 1, 3분 18초) — 실패 `test_provider_runtime.py::test_session_manager_shutdown_during_idle_settlement[success-pending]`는 베이스라인 플래키: 12-24 점검 컨테이너 검증에서 동일 실패가 이미 기록돼 있고(형제 카드 t_0ce18d99 — 본 변경 이전, 7471 passed/1 failed AssertionError), 해당 테스트는 단독 실행에서(본 변경 스태시 상태 포함) 12 passed이며, 본 diff(관측 그룹 로그 추가)는 해당 모듈과 무관하다. 2회차(깨끗한 재실행) `7476 passed, 8 skipped`(exit 0, 3분 17초) — 총계 7484가 1회차와 일치(베이스라인 7480+신규 4)하고 플래키 테스트는 재실행에 통과했다. 실계정 조회·로그인·예매·알림 발송 호출 0건(mock만), 비밀값 원문 미적재.
- [ ] 배포 뒤 운영 확인: 자연 발생한 에피소드에서 워커 경로에서 관측 가능한 기대만 확인한다 — 워커 로그 `event=observation_group_deferred`의 `defer_seconds`가 60→120→300→600으로 넓어지는 것은 기대값이 아니다(구조적 미달성: 셀러리 스윕마다 새 쿼리 런타임이 생겨 카운터가 0부터 시작하고 `provider_adapters/korail_browser_query_runtime.py:85`, 스윕당 첫 거부만 base×1=60초 공유 홀드를 무조건 덮어씀 `:366-375`·`:394` — 워커 유예는 베이스 60초에 고정). 실제 기대: 에피소드 중 `defer_seconds`≈60 유지, 공유 홀드(`rail-waitlist:seat-status:cooldown:korail-browser`) TTL 60초 갱신(어댑터 로그 `cooldown_seconds=60` 리터럴), 복구 관측 전까지 워커 ~64초 주기 지속, 복구 관측(마지막 제한 이후의 조회 성공 — 감시 스캐너 `EPISODE_CLOSE RECOVERED`) 뒤 `process_due_watches` 주기가 관리자 관측 인터벌로 복귀. 마커 의미 주의: `watch_count`는 유예 시점 후보 워치 수(DB 쓰기 완료 전 기록 — `observations/group_application.py:1010-1011`·`:1094-1100`), `defer_seconds`는 그룹 시작 기준 정수 초(`:267`)로 Redis TTL·램프 단계 증거나 아님 — 정확한 값을 램프 증거로 쓰지 말 것. 램프가 워커 재시도 간격까지 실제 전달되려면 카운터 영속화(Redis 등재)·공유 홀드 전파 후속 구현이 필요했는데, 이는 t_a7df7e15(아래 절)에서 완료되었다. 배포·컨테이너 재생성은 사용자 승인 영역(리드 보고 게이트). 본 카드 검증은 mock만 사용했고 실계정 조회·로그인·예매·알림 호출은 0건이다. (사후 개정(t_a7df7e15): 이 행의 '기대값이 아니다'·'워커 유예는 베이스 60초에 고정' 서술은 본 카드 구현·배포 이전 기준이다 — 거부 카운터 영속화(Redis 등재)·공유 홀드 전파가 아래 t_a7df7e15 절에서 구현되었으므로, 두 카드가 모두 배포된 뒤에는 에피소드 중 `defer_seconds`·공유 홀드 TTL의 램프 확장(60→120→300→600)과 복구 리셋이 기대값이 된다.)

## 조회 제한 램프 워커 경로 실효화 — 거부 카운터 영속화·공유 홀드 전파 (t_a7df7e15, 2026-12-24)

- [x] 구현 (t_11786671 인계 ② — 리뷰 라운드 2 정정 D1~D4가 분리한 구조 수정): 워커(`process_due_watches`) 경로의 조회 제한 백오프 램프 적산 실효화. 근본 원인은 공유 홀드 전파가 아니라 카운터 출처였다: 워커는 셀러리 스윕마다 새 `KorailBrowserQueryRuntime`을 만들어 프로세스 메모리 카운터가 매 스윕 0으로 리셋되고, 스윕당 첫 거부만 base×1(기본 60초) 공유 홀드를 덮어써 램프(60→120→300→600)가 워커 유예에 도달하지 못 했다(f5f972d 포렌식: 거부 728건 간격 중앙값 64.1초). 수정: 연속 거부 카운터를 영속 스토어로 이전 — `seat_status_cooldown.py`에 `ProtectionStreakStore` 계약과 `Memory`/`RedisProtectionStreakStore`(키 `rail-waitlist:seat-status:protection-streak:korail-browser`, 정수 값, 거부마다 갱신되는 TTL 창 = 상한 홀드×2 — `korail_sidecar/protection_backoff.py:43` 순수 정책) 신설. Redis 오류 시 프로세스 로컬 미러가 카운팅을 이어가고(장애 창 과잉 조회 회귀 방지), 해석 불가 값은 0으로 강등(fail-closed 베이스). API 쿼리 런타임은 거부 시 영속 카운터 증가→램프 단계 계산→공유 홀드 기록(`provider_adapters/korail_browser_query_runtime.py:388-391`·`:410`), 성공 관측 시 리셋(`:346`). 유예 소비 체인(`observation_deferred_until`→그룹 유예)은 무수정이다 — 홀드 만료 지점을 그대로 읽으므로 홀드 값만 정확해지면 램프가 종단 전파된다. 배선: 워커 팩토리(`provider_adapters/korail_execution.py:163`, 홀드와 동일 Redis 클라이언트)·API 상주 시트 소스(`main.py:182`). 어댑터 코디네이터(사이드카)는 장수 프로세스 내 버스트 가드라 프로세스 로컬 유지 — 공유 홀드 기재자가 아니라 스윕 횡단 리셋 절단점이 아니다. 불변 계약: 마커 리터럴(`cooldown_seconds=`)과 `scripts/query_restriction_scan.py` 감시 계약 무접촉, 조회 단계 제한의 공유 로그인 홀드 미개화(12-19 개정), 예약 1회 제약, rate_limited/source_unavailable/장애 홀드 경로.
- [x] RED→GREEN 회귀 (신규 테스트 8건): `test_korail_browser_seat_source.py` 스윕 횡단 램프 적산(스윕마다 새 소스·공유 영속 스토어로 5단계 사다리 300/600/1500/3000/3000 적산 + 홀드 만료 후 새 스윕에서 사이트 재접근 실측 1회)·인스턴스 경계 횡단 성공 리셋(리셋 뒤 첫 거부 베이스), `test_seat_status_cooldown.py` 카운터 스토어 5건(인스턴스 간 가시성·리셋·Redis 장애 미러 카운팅·오염 값 0 강등·메모리 TTL 만료), `test_korail_execution_owner.py` 워커 배선 1건(영속 스토어가 홀드와 동일 Redis 클라이언트로 배선). RED: 구 코드에서 신규 심볼 ImportError 재현(호스트+컨테이너 로그, 마운트 헤더 대조). GREEN: 호스트 대상·회귀·경계핀 5파일 `760 passed`(exit 0) — 기존 단일 인스턴스 램프 계약 테스트는 무수정 통과. 전체 스윕 1차가 잡은 핀 카운트 파손 4건(`test_source_keeps_*_owner_identity_and_exact_legacy_surface`: 시트 소스 공개 네임스페이스 56 고정 — 신규 import 추가로 57)은 같은 커밋에서 핀 4파일 갱신(public 57/private 10 실측), 갱신 후 컨테이너 타깃 7파일 `155 passed`(exit 0).
- [x] 검증: 컨테이너 게이트 `korail-test-container.sh --worktree`(network=none, 마운트 헤더 대조) — 전체 스윕 최종 `7484 passed, 8 skipped`(exit 0, 459초 — 핀 갱신 후 재실행, 1차 스윕의 핀 카운트 파손 4건은 같은 커밋 갱신으로 해소; 베이스라인 7476+신규 8=총계 7492 대조). ruff(E,F,I) exit 0, format ratchet exit 0, mypy 동결 목록(200 files) exit 0, 비동결 파일 단독 `--strict` 신규 블록 오류 0(seat_status_cooldown 기존 2건·main.py 기존 3건은 베이스라인). 문서 오염 스캔(CHECKLIST/OPERATIONS/POLICY) CLEAN, `git diff --check` 클린. 실계정 조회·로그인·예매·알림 발송 호출 0건(mock/fake만 — Redis 대체는 가짜 저장소), 비밀값 원문 미적재. 문서 동기화: POLICY_AND_SAFETY.md(구조적 한계 해소 기술+잔여 한계·사이드카 경계), OPERATIONS.md(워커 유예 단락 개정+카운터 진단 키), CHECKLIST.md(t_11786671 운영 행에 사후 개정 표시). 환경 이벤트: 검증 중 Lima VM 정지(트리프와이어 심링크 소실) 발견·복구(심링크 재생성+`limactl start`) — 운영 컨테이너는 재기동 정책으로 자동 복구, 이미지·compose 변경 없음(Discord 릴레이 id=1585569894479700050).
- [ ] 배포 뒤 운영 확인: 자연 발생한 에피소드에서 워커 로그 `event=observation_group_deferred`의 `defer_seconds`와 공유 홀드 TTL이 연속 거부에 따라 60→120→300→600으로 넓어지고(카운터 키 `rail-waitlist:seat-status:protection-streak:korail-browser` 값과 대조), 에피소드 중 조회 빈도가 종전 ~56건/시간에서 낮아지며, 복구 관측(마지막 제한 이후의 조회 성공 — 감시 스캐너 `EPISODE_CLOSE RECOVERED`) 뒤 다음 거부가 베이스로 리셋되는지 확인한다. 어댑터 로그 `cooldown_seconds=` 램프 확장(t_935016a2 행)은 별개 표면(사이드카 프로세스 로컬 카운터)이라 그대로 유지. 배포·컨테이너 재생성은 사용자 승인 영역(리드 보고 게이트).

## 조회 제한 램프 워커 경로 잔여 균열 — 워치 유예 지터·베이스 복원 회귀 고정 (t_ebeebe7f, 2026-12-24)

- [x] 구현 (리드 범위 수렴 12-24: 카드 본문 옵션 1·2는 형제 카드 t_a7df7e15(거부 카운터 영속화·공유 홀드 전파, 리뷰 라운드 1 승인)·t_54fd4716(F1 키 리터럴 오타)에서 해소 — 중복 스토어 구현 없이 잔여 균열만 수렴): ① 워치 유예 지터 — `observations/group_application.py`에 결정론적 지터 정책 신설: 상한 `WATCH_DEFERRAL_JITTER_MAX_RATIO=0.1`(POLICY_AND_SAFETY 대역: 유예 시간의 0~10%) + 순수 함수 `watch_deferral_jitter_seconds(watch_id, defer_seconds, ratio)`(워치 ID SHA-256 해시 → 유예 시간×ratio 이내 정수 초 오프셋, 비율 클램프·음수 유예 방어). `defer_watch_group_observation`이 워치별 기상 시각을 지평선에 '더하는' 방향만으로 나눈다 — 워치 유예 계약(`cooldown_until == next_check_at` 상호 일치, 지평선 하한=공유 홀드 만료 후 기상)과 그룹 마커(`event=observation_group_deferred`의 `defer_seconds`=비지터 지평선) 불변, 어댑터 `cooldown_seconds=` 리터럴 무접촉(POLICY_AND_SAFETY.md:109-112 대역 제안 반영). 재기동·다수 프로세스에서 동일 워치 동일 오프셋(해시 결정론 — 드리프트·비결정성 없음). 배선: `ObservationGroupDependencies.watch_deferral_jitter_ratio` 기본 0(비활성)으로 기존 계약 테스트(f5f972d 계열 4건)의 지평선 정확 일치를 보존하고, 운영 배선(워커 팩토리 `worker.py::_observation_group_dependencies`)만 상한 비율을 주입한다(배선 핀 테스트). ② 베이스 복원 회귀 확인(리드 #1754 요청, 코드 점검+캐릭터라이제이션 테스트 수준): 베이스는 거부마다 현재 설정에서 계산되는 순수 함수 체인(`config.py:109` → 소스 생성 인자 → `protection_backoff_seconds(base, count)`)이라 어디에도 베이스가 영속되지 않고, 쿨다운 노브를 600→60으로 되돌리는 즉시(컨테이너 재생성 포함) 사다리가 설계값 60→120→300→600으로 회귀함을 테스트로 고정 — 고베이스 시기 적산(홀드 600/1200·카운터 2) 직후 복원(60)하면 잔여 카운터가 새 사다리 3단계(300초)에서 이어지고(안전 방향 — 조회를 더 줄이는 쪽) TTL 창이 복원 베이스 기준(1200초)으로 수축하며, 창 만료 후 첫 거부가 설계값(60초)으로 회귀. 관찰 사항(코드 분석, 미구현): 혼합 신호 경로(rate_limited 고정 300초 쓰기)가 진행 중 긴 홀드를 수축시킬 수 있는 좁은 경쟁 창은 남아 있으나, 카운터 영속화 이후 에피소드 중 공유 홀드 값은 단조 증가라 정상 경로에서는 발생하지 않는다.
- [x] RED→GREEN 회귀: 신규 테스트 4건 + 기존 테스트 3건 갱신 — `test_observation_restriction_loop.py` 지터 2건(순수 함수: 결정론·상한 클램프(유예×10%)/비율 방어(>1 클램프·음수 0)/다양성, 통합: 지터 활성 조성의 워치별 오프셋이 순수 함수와 교차 검증되고 마커 리터럴(`outcome=provider_access_restricted ... cooldown_seconds=60`)·`defer_seconds=600` 비지터 기록·`cooldown_until == next_check_at`·지평선 하한이 모두 불변), `test_worker.py` 워커 배선 핀 1건(팩토리가 상한 비율을 주입), `test_korail_browser_seat_source.py` 베이스 복원 캐릭터라이제이션 1건(위 ② 절단). 기존 테스트 갱신: 워커 유예 테스트 2건(`test_provider_source_cooldown_defers_due_watch_without_error_observation[srt|korail]`)은 운영 배선이 지터를 켜면서 '비지터 지평선 ≤ 기상 시각 ≤ 지평선+유예×10%' 밴드 계약 + 필드 상호 일치로 갱신(정확 일치는 단위 조성(비율 0)에서 유지) — 동작 변경의 정직한 반영이고 테스트 수는 불변. 합성루트 핀 1건(`test_worker_composition_root.py::test_worker_has_exact_dependency_object_wiring`)은 워커 팩토리의 새 키워드(`watch_deferral_jitter_ratio`)를 `DEPENDENCY_WIRING`에 수록 — 형제 카드(t_a7df7e15)의 '핀 파손은 같은 커밋에서 갱신' 선례. f5f972d 계열 루프 계약 4건은 무수정 통과(기본 비율 0). RED: 신규 심볼 부재 ImportError 재현 — 수정 전 소스에서 호스트 수집 단계 실패(exit 2, `cannot import name 'WATCH_DEFERRAL_JITTER_MAX_RATIO'`, 루프·시트소스 파일; 워커 파일도 동일 심볼을 import하므로 같은 원인). GREEN: 호스트 루프+워커 2파일 `102 passed`(exit 0).
- [x] 검증(워크트리, 컨테이너 러너 `network=none`, 마운트 헤더 `code=...t_ebeebe7f` 대조): 전체 컨테이너 스윕 최종 `7490 passed, 8 skipped`(exit 0, 3분 54초 — 총계 7498건이 1·2·3차 스윕 동일 집합). 스윕 이력: 1차 `1 failed, 7489 passed, 8 skipped` — 실패는 합성루트 배선 핀 1건(`test_worker_has_exact_dependency_object_wiring`, 새 키워드 미수록)으로 형제 카드 선례대로 같은 커밋에서 핀 갱신(호스트 `5 passed`)으로 해소. 2차 `1 failed, 7489 passed, 8 skipped` — 실패는 무관 플래키: `test_korail_browser_automation.py::test_duplicate_async_station_results_fail_before_search_click`의 `browser_launch` 단계 Chromium 기동 실패(t_91600210 오탐 판례 계열)로, 동일 테스트가 1차 스윕에서 통과했고 단독 실행에서도 `1 passed`(exit 0, 1.69초)이며 본 diff는 브라우저 어댑터 경로를 무접촉. 3차 클린 재실행이 최종. 호스트 게이트: 브라우저 계열 파일을 제외한 대상 부분 검증(루프+워커 `102 passed`, 합성루트 핀 `5 passed`, exit 0) — 브라우저 계열 파일은 컨테이너 게이트로만 검증(호스트 deny). 정적 검사 전부 exit 0: 전체트리 ruff(E,F,I, 0.12.12 고정)·format ratchet(legacy 0)·mypy(200 files)·`uv lock --check`. 컨테이너 타깃 7파일(`test_korail_protection_backoff_policy.py`·`test_korail_query_stage_restriction_policy.py`·`test_observation_restriction_loop.py`·`test_korail_browser_seat_source.py`·`test_worker.py`·`test_seat_status_cooldown.py`·`test_observation_group_application.py`) `180 passed`(exit 0). `git diff --check` 클린, 문서 오염 스캔(CHECKLIST/OPERATIONS/POLICY) CLEAN. 실계정 조회·로그인·예매·알림 발송 호출 0건(mock/fake만), 비밀값 원문 미적재. 문서 동기화: POLICY_AND_SAFETY.md(지터 미구현 제안→구현 기술+잔여 한계 갱신), OPERATIONS.md(지터·베이스 복원 의미 단락 신설).
- [ ] 배포 뒤 운영 확인: 배포(사용자 승인 영역) 뒤 자연 발생한 에피소드에서 워커 로그 `event=observation_group_deferred`의 `defer_seconds`(비지터 그룹 지평선)와 DB `next_check_at`/`cooldown_until`이 최대 유예 시간의 10%만큼 벌어져 기록되는지 확인하고(지터 적용 증거), 동일 만료 지점의 워치들이 관측 주기에서 흩어지는지(프로브 동시화 감소)를 본다. 에피소드 중 어댑터 로그 `cooldown_seconds=` 램프 확장(60→120→300→600)은 t_a7df7e15 배포 확인 항목과 동일 표면을 공유한다. 쿨다운 베이스 노브를 낮춰 복원하는 운영 변경 시(예: 즉시 완화용 600 제거) 위 복원 회귀와 같은 방향(잔여 카운터 중간 단계 → 설계값 회귀)으로 동작함을 운영 로그로 확인한다. 본 카드 검증은 mock만 사용했고 실계정 조회·로그인·예매·알림 발송 호출은 0건이다.

## 전용 프로필 기동 전 Singleton 정리 — SIGKILL 후 기동 정지 방지 (t_26387074, 2026-12-28)

- [x] 구현 (t_fa6334e1 후속): `chromium_lifecycle.py`에 기동 전 정리 `cleanup_dedicated_profile_singletons_before_launch` 신설 — `PydollChromiumLifecycle.start()`에서 전용 프로필 소유 세션(`owns_dedicated_profile=True`)만, 런타임 로드 전에 호출한다. `SingletonLock` PID 생존 여부(`/proc` 뷰 우선, 없으면 `os.kill(pid, 0)`)와 해당 `--user-data-dir`를 정확히 사용하는 Chrome-like 프로세스(`/proc/*/cmdline`)를 둘 다 확인해, 미점유로 판정된 경우에만 `SingletonLock`·`SingletonSocket`·`SingletonCookie` symlink를 제거한다. 점유 중(`lock_pid_alive`·`chrome_process_found`)·판정 불가(`occupancy_unknown`)·비-symlink 항목(`non_symlink_singleton_preserved`)이면 파일을 건드리지 않고 기존 경로로 기동한다. 로그는 `event=dedicated_singleton_prelaunch_cleaned|skipped|checked`와 `reason=` 코드·제거한 파일명만 남기고 PID·호스트명·profile 경로는 기록하지 않는다. 기동 타임아웃·재시도 정책과 종료 후 정리는 변경하지 않았다.
- [x] RED→GREEN 회귀: 신규 계약 테스트 11건(`test_korail_pydoll_chromium_lifecycle.py`) — 미점유(락 소유자 사망·락 부재) 제거, 점유(락 PID 생존·Chrome 프로세스 사용·다른 프로필 Chrome은 무관) 보존, 판정 불가 fail-closed, 비-symlink 보존, ephemeral no-op, `start()` 통합(미점유 제거 후 기동·점유 시 보존), probe(`owns_dedicated_profile=False`) 비정리. 모듈 경계 핀(`test_module_boundaries.py`)에 신규 심볼 3건 갱신. RED: 신규 함수 부재로 8건 AttributeError(exit 1). GREEN: 호스트·컨테이너 타깃 793 passed(exit 0).
- [x] 검증: 컨테이너 러너(`network=none`, 헤더 `code=...t_26387074` 대조) 타깃 2파일 793 passed(exit 0). 전체 컨테이너 스윕 7564 passed, 8 skipped, 1 failed(exit 1) — 실패 1건(`test_korail_pydoll_dom_interaction.py::test_dom_interaction_owner_has_exact_surface_and_dependency_boundary`, `has_authenticated_header_dom` 핀 불일치)은 무변경 베이스라인 HEAD `930d4c3`에서도 동일 실패(호스트 단독 재실행 exit 1)로 본 변경과 무관함을 확인했다. 정적 검사: `uvx ruff==0.12.12 check --select E,F,I` exit 0, `ruff format` 적용, format ratchet exit 0, `mypy --strict` 대상 파일 exit 0. 실계정 로그인·조회·예매 호출 0건(fake 브라우저만), 비밀값 원문 미적재. 문서 동기화: `docs/OPERATIONS.md`(기동 정지 대응 절차), `docs/ARCHITECTURE.md`(전용 profile 정리 계약).
- [ ] 배포 뒤 운영 확인: SIGKILL·강제 종료 후 다음 전용 프로필 기동에서 로그 `event=dedicated_singleton_prelaunch_cleaned`가 남고 기동이 정상 완료되는지, 점유 중 세션에서는 `reason=lock_pid_alive`/`chrome_process_found`로 건드려지지 않는지 확인한다. 배포·컨테이너 재생성은 사용자 승인 영역이다.

## 2026-12-29 KORAIL 로그인·열차 조회 브라우저·JavaScript 원인 조사

- [x] 환경 차이 조사 계획(로컬 보관)에 호스트·컨테이너, 브라우저 엔진, 직접·도구 조작, GUI/headless, UA, 프로필·세션, JS 다운로드·실행, 요청·업무 응답을 시도별 열로 고정하고 반례·연관·미판정의 기준과 완료 조건을 명시했다. 서버 판정 연결은 현재 증거에 없어 미완료로 남겼다.
- [x] 로그인과 열차 조회를 별도 업무로 재분류했다. Linux 표시 자동 로그인 성공과 Mac 표시 `-8003` 거절은 여러 표본에서 연관됐지만 동시·동일 프로필 비교가 아니어서 UA 인과는 미확정이다. 보존 기록에 로그인 `-2000`은 없으며 29일 로그인 성공 직후의 조회는 별도 `-8003` 로컬 판정으로 끝났다. 12월 호스트 직접·컨테이너 자동 로그인 대응 쌍도 없다.
- [x] ChromeDriver `cdc_` 이름 부재(로컬 진단 10방식)와 CDP `Runtime` 계측의 맥 조회 2회 `-8003`·비계측 3회 화면 표시를 분리했다. 후자는 조건과 업무 본문이 통제되지 않은 연관 표본으로 표시하고, 과거 디버거 연결의 로컬 관측 정체를 공식 거절과 구분했다. 코레일 서버가 CDP 계측을 감지했다는 결론은 미확정이다.
- [x] `-2000`의 사람 직접 조회 반례를 별도 비교했다. 대전→서울 12월 30일 11시 조건의 맥 호스트 직접 Chrome은 화면 9행·좌석 표시, Linux 컨테이너 정식 Chrome의 디버깅 연결 없는 폼 제출은 `-2000`이었다. 서울→부산 컨테이너에서는 도구/사람 noVNC 직접 조작 모두 `-2000`이 나왔다. 도구 연결은 `-2000`의 필요조건이 아니지만 직접 표본의 완료 업무 본문·시각·세션·전송값이 맞지 않아 호스트 차이의 원인은 미확정이다.
- [x] `work/engine-diff-20261228/`의 엔진 로그를 재판독해 기존 표본의 빈칸을 계획표에 반영했다. 호스트 Chrome 첫 무코드 기록은 `/ticket/main`·0행이라 정상 조회가 아니고, 엔진 로그의 클릭 성공은 요청 전송을 입증하지 않는다. Firefox 직접 실행은 자동화용 빌드여서 일반 Firefox와 동일시하지 않았다.
- [x] 비식별 조사 보고서(로컬 보관)에 기존 REA·브라우저 환경, 로컬 모의 서버와 실제 요청의 헤더 근거, 공식 JavaScript와 레일웨잇 백엔드 경로, 소거 가설을 분리해 기록했다. 별도 임시 프로필의 단발 직접 조회에서 Linux(15:55)와 맥(16:00) 모두 공식 `/web_s/` HTTP 200 본문 최상위 `macro_err1`을 확인했다. 운영 프로세스의 앞선 DOM 마커 표본에는 업무 본문이 없어 같은 오류로 소급하지 않았다.
- [x] Muse·REA의 두 코드 무관측 사례를 저장된 여섯 submit-flow 로그와 참조 대화에서 재분류했다. 컨테이너 GUI 기본 UA의 10행은 화면 목록 표시이고 `/web_s/` 업무 본문·공식 좌석 provenance는 미보존이다. 헤드리스 기본 UA의 `-4003`, Firefox의 `-8001`, REA 검색 제출 전 무코드 상태와 결과 URL이 `/ticket/main`인 0행을 성공에서 제외했다. 비교 표본은 각각 1회·별도 프로필이라 서버 감지식은 미확정이다.
- [x] 호스트/컨테이너와 직접/도구 조작을 분리해 기존 Muse·REA 결과를 교차 비교했다. 호스트 헤드리스 자동 조회의 거절과 컨테이너 GUI 자동 조회의 10행 표시가 있어 실행 위치 단독설명을 배제했다. 같은 이미지의 UA 변경은 결과와 연관됐지만 각 1회·별도 프로필이고 업무 본문이 없어 인과로 확정하지 않았다. JS 동적 다운로드 경로는 여섯 시도에서 같았고, 실제 검색 헤더 값·TLS/접속 경로·JS 실행값은 비교 자료가 없다.
- [x] 저장된 JS·네트워크 자료를 로드→진입 텔레메트리→검색 업무 응답→화면 결과 순으로 대조했다. 보호 스크립트 HTTP 200 로드, 진입 단계의 별도 요청, 조회 `/web_s/` HTTP 200과 화면 결과 차이까지 확인했다. 텔레메트리 본문·검색 헤더 값·서버 판정 로그가 없어 개별 브라우저 신호의 서버 사용과 감지식을 확정하지 않았다.
- [x] 후속 보관본에서 12월 1일 동적 JS 모듈 원본과 오프라인 VM 계측 기록을 찾아 조사 보고서의 “사본 없음” 설명을 정정했다. 원본 크기·SHA-256은 당시 기록과 일치한다. 12월 29일 검색 로그에는 동적 `.js` 다운로드가 있지만 12월 1일 사본과 일치하는 식별자·해시·실행 이벤트가 없어 그날의 실행 버전과 서버 판정의 연결은 미확인이다.
- [x] 저장된 여섯 조회 시도를 독립 재파싱해 각 시도의 동적 CDN `.js` XHR 200·검색 `/web_s/` XHR 200과 마지막 화면(10행/0행·코드)을 연결했다. 동적 `.js`의 URL 경로는 여섯 시도에서 같았으나 업무 본문·스크립트 바이트·실행 이벤트는 없어 다운로드를 실행·조회 성공으로 승격하지 않았다. 로컬 Chromium의 동적 로드→모의 업무 응답→DOM 3조건과 다운로드만 된 JS 음성 대조 1조건은 `test_local_dynamic_browser_trace.py`에서 4건 통과했고 공식 호출은 없었다.
- [x] 검색 응답의 완료 JSON·판독 불가·미완료·보호 양성·후보 포화를 닫힌 시도별 카운터로 남기고 결과 대기 종료에 1회 기록했다. 세대가 바뀌면 이전 대기는 `stale_generation`만 남긴다. 기존 보호 판정·쿨다운은 유지한다. 탭 교체 뒤 이전 탭의 늦은 callback이 새 조회에 섞이던 결함은 로컬 RED→GREEN으로 수정했다. 관련 회귀 125건, Ruff E/F/I·format, strict mypy를 통과했다. 전체 API 실행은 7,654건 통과·1건 건너뜀·정적 소유자 목록 1건 실패였고, 새 helper 사용처를 목록에 반영한 뒤 해당 경계를 포함한 125건을 재실행해 통과했다. 목록 수정 뒤 전체 suite는 다시 실행하지 않았다. 운영 이미지와 공식 조회 성공은 미검증이다.
- [x] `CODE : -2000`과 과거 열차 행이 공존할 때 좌석 결과를 통과시키던 로컬 회귀를 재현하고 Pydoll·Playwright 조회를 `source_unavailable`로 닫았다. DOM 문구만으로 새 보호 쿨다운을 만들지 않고 무해한 숫자 2000은 통과시킨다. 로컬 조회·경계 테스트 898건, 전체 API 테스트 7,647건 통과·1건 건너뜀, strict mypy·Ruff를 확인했다.
- [x] 공식 UI의 역·날짜 컨트롤이 링크에서 버튼으로 바뀐 것을 실제 DOM에서 확인하고, `search_driver.py`에서 버튼과 이전 링크를 유일한 가시 컨트롤로만 선택하도록 보완했다. 완료된 `/web_s/` 보호 본문이 부트스트랩 응답 뒤에서 밀리지 않도록 `search_response_protection.py`의 제한된 읽기 순서를 조정했다. 시간 링크에는 실제 Pydoll 클릭과 같은 중심 좌표의 hit 확인 뒤 native `mouseMoved` 한 번을 보내고 선택 `current`를 검증한다. 공식 사이트의 시각 선택은 같은 방식 3회 중 1회만 성공해 복구 확정이 아니다.
- [x] Playwright의 별도 날짜 선택 경로도 정확한 `출발일 선택` 이름의 보이는 링크·버튼 하나만 선택하도록 보완했다. 다른 조상 링크 추정 클릭을 제거하고 모호·비활성·부재 상태를 실패 처리한다. 로컬 Chrome에서 링크·버튼·숨은 링크+버튼·모호·비활성·부재 6건과 브라우저 자동화 테스트 파일 114건을 통과했다. macOS 키체인 알림은 이 파일의 임시 프로필 테스트에만 옵션을 주입해 회피했으며 운영 브라우저 인자는 변경하지 않았다.
- [x] 로컬 Chrome에서 날짜·시각 요청값 캐시가 실제 입력 불일치를 숨긴 사례 등 5건을 RED→GREEN으로 재현했다. 실제 CDP 세션의 역·날짜·시각은 유일한 입력 DOM 노드와 연결된 접근성 트리 현재 값으로 읽고, 적용 뒤와 제출 전에 독립 확인한다. 승객 가시 컨트롤이 복수면 실패한다. 제출 후 폼이 사라진 fixture는 결과 캐시로 통과하지 않고 `departure_current_date`로 닫힌다. UI 실Chrome 31건·관련 비Chrome 111건을 통과했다. 공식 결과 페이지의 폼·접근성 구조는 미검증이다.
- [x] CSS 스타일시트에 숨은 `-8003`의 로컬 보호 오분류 가능성을 보존 판정과 분리해 `marker_visibility=visible|css_hidden|unresolved` 닫힌 진단으로 기록한다. 보호 판정·쿨다운은 바꾸지 않는다. 로컬 Chrome fixture 포함 관련 95건을 통과했다. 운영 1.5.30 이미지에는 이 진단과 UI 보완이 아직 없다.
- [x] 관련 조회 테스트 214건·공지 처리 140건·브라우저 자동화 파일 114건, Ruff format·E/F/I, 수정 소스 7개 strict mypy, `git diff --check`, `docker compose config --quiet`를 통과했다. 첫 전체 API 실행의 브라우저 의존 실패를 해소한 뒤 재실행은 7,640 통과·1 실패·1 건너뜀이었다. 유일한 실패는 새 날짜 컨트롤 함수의 정적 소유자 기대값 누락으로, 목록 수정 후 그 테스트를 포함한 소유자·모듈 경계 742건이 통과했다. 마지막 목록 수정 뒤 전체 7,642건 재실행은 하지 않았다.
- [x] 실험용으로 연장한 Redis 보호 홀드를 17:10에 값 비교 후 삭제하고, 그 영향으로 미뤄진 감시 1건의 시각을 복원했다. 직후 worker의 정상 조회 1회는 `wait_result`의 `marker_code_8003`으로 종료됐다. 현재 약 6,000초 보호 대기는 이 새 거절로 제품이 생성한 상태다.
- [ ] 공식 UI에서 목표 출발 시각을 선택해 단발 조회를 제출하고, 업무 응답과 정확한 시간표·좌석 provenance를 확인한다. v6은 클릭/적용 뒤 DOM `value` 속성 시각이 불일치했다. v7의 `mouseMoved` 뒤에는 `current`와 시각 속성이 일치했지만 제출 직전 신원 검증에서 중단됐고, 같은 입력 절차를 반복한 v8 두 건은 다시 시각 선택에 실패했다. v9 Enter 입력은 링크 주소 안전 검사에서 차단돼 실제 전송하지 않았다. 공식 UI의 검색 POST는 아직 0건이다. 코레일 서버 내부 감지 규칙은 미확정이다.
- [ ] 수정본의 운영 반영 뒤 Compose 구성·전체 이미지 빌드·서비스 재생성, migration·health 및 실제 조회를 검증한다. 활성 관리형 설치는 미게시 1.5.30 로컬 이미지 태그를 사용하고 Compose에 `build` 대상이 없다. 저장소 `HEAD`는 1.5.26이고 1.5.30까지의 변경도 미커밋이라 작업 트리 수정만으로 운영 이미지가 바뀌지 않는다. 선택 변경의 소유권·검증·릴리스 경로를 분리해 확정해야 한다.
