# 시스템 구조

이 문서는 레일웨잇의 전체 구성과 각 구성 요소의 책임을 설명합니다.

## 설계 목표

레일웨잇은 한 명의 관리자가 직접 운영하는 개인용 서비스입니다. 설계에서 우선하는 기준은 다음과 같습니다.

- 확인하지 못한 좌석 상태를 추정하지 않습니다.
- 같은 작업이 중복 실행되어도 예약 요청이 반복되지 않도록 막습니다.
- 시간표, 좌석 관측, 예약 결과를 서로 다른 정보로 다룹니다.
- 결제정보를 저장하거나 결제를 자동화하지 않습니다.
- 외부 서비스가 느리거나 차단되어도 마지막으로 확인된 데이터와 실패 원인을 구분합니다.

## 전체 구성

```mermaid
flowchart LR
  Browser["웹 브라우저"] --> Proxy["Caddy"]
  Proxy --> Web["React 웹 앱"]
  Proxy --> API["FastAPI"]
  API --> DB[("PostgreSQL")]
  API --> Redis[("Redis")]
  Scheduler["주기 작업 스케줄러"] --> Redis
  Worker["좌석 확인 작업자"] --> Redis
  Notify["알림 작업자"] --> Redis
  Worker --> DB
  Notify --> DB
  API --> Providers["시간표·좌석 연동 모듈"]
  Worker --> Providers
```

Docker Compose는 위 서비스를 하나의 배포 단위로 실행합니다. 웹과 API만 외부 요청을 받고, 데이터베이스와 작업 큐는 내부 네트워크에 둡니다.

## 관리형 설치의 업데이트 경계

CLI의 `internal/terminal`은 한국어 단계·입력 안내·실제 경과 시간과 일반 텍스트 출력을 담당한다.
`internal/setup`은 OS별 도구 탐색·기존 Docker 환경 재사용·공식 패키지 다운로드·서명 검증·네이티브 설치와
Windows WSL 준비를, `internal/access`는 Tailscale 연결 계획·기존 경로 보존·부분 실패 확인을 맡는다.
명령의 마법사는 이 경계를 조합하며
비밀 입력과 설치 정책을 렌더러에 전달하지 않는다. HTTPS 접속 설정 변경은 릴리스 변경과 같은
백업·유지보수 gate·재시작 절차를 사용하되 허용 origin·보안 쿠키 세 항목만 변경한다.

필수 도구 설치는 `DependencyPlan`의 고정 공식 HTTPS 주소와 예상 배포자를 사용한다. `InstallDependency`는
현재 사용자 전용 임시 폴더에서 파일을 받고 macOS 코드·패키지 서명 또는 Windows Authenticode를 검증한 뒤
OS 설치 창을 호출한다. 기존 설치가 발견되면 덮어쓰지 않는다. `InstallResult`의 `Installed`,
`RebootRequired`, `NeedsUserAction`은 설치 종료·재부팅·권한 또는 로그인 조치를 구분하며 실제 준비 상태는
별도로 다시 검사한다. 시스템 설치가 시작된 후 취소되면 해당 프로세스 종료까지 기다려 설치 파일을 유지하고,
DMG 연결 해제가 실패하면 경로를 보존해 보고한다. Linux·비대화형 실행에는 공식 준비 안내를 제공한다.

정상 Lima·Colima 등 기존 로컬 Docker의 context·socket을 재사용하고 전역 context를 변경하지 않는다.
설치별 프로젝트·볼륨·포트를 분리하며 Tailscale도 기존 노드와 관련 없는 Serve·TCP 경로를 보존한다.
Tailscale의 `NeedsLogin` 상태에서만 옵션 없는 `up`을 실행해 기존 프로필을 유지한다. `login`으로 프로필을
전환하거나 이미 연결된 노드에 `up`을 재실행하지 않으며 초기화·오프라인 상태는 재확인·연결 복구로 처리한다.
첫 Serve 설정의 HTTPS 승인 요구는 해당 적용 명령의 제한된 출력에서 공식 `/f/serve` 주소만 식별한다.
일회용 주소를 오류 문자열·JSON·상태 파일로 내보내지 않고 대화형 브라우저 인계에만 사용한다.
기존 경로가 바뀌지 않았고 생성 결과도 불명확하지 않을 때에만 최대 5분간 같은 계획을 재검증하며 대기한다.
필수 도구의 OS 서명 검증과 Railwait 배포 묶음의 Ed25519 검증은 별도 신뢰 경계다.

첫 로그인은 `tailscale up`의 stdout·stderr를 제한된 메모리 버퍼에서 처리하며 공식 `/a/…` HTTPS 주소만
검증해 브라우저로 한 번 인계한다. 원문 출력은 전달하지 않는다. 초기화·기기 승인·일시 오프라인은 5분의
deadline 안에서 상태만 확인하며 기존 노드의 인증을 다시 시작하지 않는다. Docker도 최초 실행 뒤 최대
5분 확인하고 초기 기본 context에서 Docker Desktop으로 준비된 경우만 탐색 결과 전환을 허용한다.

Windows 재부팅 재개는 현재 사용자의 HKCU `Run`과 비밀값 없는 보호된 옵션 파일을 사용한다.
표준 사용자에게도 적용되도록 `RunOnce`에 의존하지 않으며, 자기 명령과 일치하는 등록은 소비 시 한 번
제거한다. `resume.lock` 커널 잠금으로 등록·소비를 직렬화하고 기존 기록·다른 등록은 검증 없이 덮어쓰지
않는다. 취소·등록 실패는 이번 시도에서 만든 자원만 정리한다. 잠금 파일은 다음 실행의 동기화용으로
보존하며 관리자 입력은 원문을 복사하지 않고 기존 보호 파일 경로만 보존한다.
등록 전에 명령의 UTF-16 260단위와 옵션 JSON의 32KiB 제한을 검사한다. 소비 시 자기 명령의 등록을
먼저 제거하므로 손상된 상태가 로그인마다 반복 실행되지 않으며, 손상된 원본 파일은 복구용으로 보존한다.

초기 키 준비는 `internal/install/initial_secrets.go`와 `push_config.go`가 소유한다. 내부 키 6종은 기본적으로
각각 별도 난수를 생성하며, 보호된 JSON의 `app_secrets` 또는 마법사의 숨김 입력으로 직접 지정할 수도 있다.
허용 이름은 `POSTGRES_PASSWORD`, `SECRET_ENCRYPTION_KEY`, `AUTH_SESSION_SECRET`,
`KORAIL_BROWSER_ADAPTER_TOKEN`, `SRT_PROVIDER_ADAPTER_TOKEN`, `KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD`이며
직접 입력은 URL-safe 영문·숫자·`-`·`_` 32~1024자로 제한한다. VAPID는 JSON `webpush`의
`public_key`·`private_key`·`subject`를 받거나 P-256 키 쌍을 자동 생성한다. raw 키의 base64url 형식,
유효한 32바이트 비밀키와 대응 공개점의 일치, 호스트만 담은 HTTPS 또는 mailto subject를 검증한다.
새 설치의 자동 subject는 계획된 HTTPS 주소에서 포트·경로를 제외한 호스트 주소이며 로컬 전용이면
`https://github.com`이다. 실제 운영자 연락처는 수동으로 지정할 수 있다. 기존 PEM·DER 키도 표현을
보존하고 subject 호환성만 보완한다. 외부 TAGO 키는 발급하지 않는다.

재개는 기존 내부 키와 VAPID 키를 유지하며 회전 요청은 거절한다. 기존 설치에 누락된 VAPID 설정은
`configure_push` 후보를 보호된 파일에 보존하고 기존 계획·drain·암호화 백업·재생성·health 경계로 적용한다.
후보는 VAPID 세 항목 외의 변경을 거절하고 이미 존재하는 키 쌍도 교체하지 않는다. 기존 키가 한쪽만 있거나
손상됐으면 자동 복구로 덮어쓰지 않는다. 키 준비와 브라우저·OS 알림 권한, 실제 전달 결과는 별도 상태다.

재개 명령은 `wizard_resume.go`가 실제 실행 파일과 설치 옵션에서 구성한다. 파일 인자는 절대경로로
유지하고 POSIX·PowerShell별로 문자열을 인용한다. 입력 JSON의 경로만 보존하며 내용은 명령에 넣지 않는다.
앱 설치 기록 전에는 상태 조회 명령을 생략하고 stdin JSON은 다시 전달하도록 안내한다.

CLI와 호스트 관리 프로세스는 Go 단일 바이너리의 별도 모드다. 웹 API는 Docker socket·shell에 접근하지
않고, 고정 DTO의 업데이트 요청 파일만 쓰며 관리자 인증·CSRF를 적용한다. 관리 프로세스는 서명된
릴리스·호환성·만료된 계획 여부를 다시 검사한다. 배포 묶음은 Compose의 build를 제거하고 이미지 digest를
고정한다. API만 요청 디렉터리와 인증 파일을 받고, 작업자는 maintenance control·operation lock만 읽는다.

로컬 패키지는 공식 릴리스와 별도 형식·검증키를 사용한다. 사용자가 지정한 공개키로 manifest와
이미지 archive를 검증하고 Docker에 태그 없이 적재하며, Compose는 서명된 이미지 식별자와
`pull_policy: never`를 사용한다. 설치 원본과 키를 보존해 재개할 수 있지만 공식 업데이트로
전환하지는 않는다. 소스 작업 트리의 해시와 dirty 여부는 패키지 생성 시점의 출처이며,
기존 이미지가 그 소스에서 빌드됐다는 증명과 구분한다.

공유 Linux `flock`은 입장한 HTTP·worker·sidecar·background 작업의 수명 동안 유지된다. 업데이트는
새 작업을 막은 뒤 같은 파일에서 배타 잠금을 획득할 수 있는지 확인하며, async 취소 후 살아 있는
동기 thread·브라우저 작업도 종료 전까지 drain되지 않는다. 저장소·UNKNOWN·cooldown 기록은 초기화하지 않는다.
자세한 목표 설계와 현재 한계는 [설치·업데이트 설계](INSTALL_UPDATE_DESIGN.md)를 따른다.

## 구성 요소

### 웹 앱

`apps/web`은 React와 TypeScript로 작성된 반응형 PWA입니다.

- 여정과 시간 범위 입력
- 가상 키보드의 실제 가용 높이를 반영하는 모바일·터치 태블릿 전용 역 선택
- 중첩 modal에 적용하는 참조 카운트 기반 문서 스크롤 잠금과 원래 위치 복원. 접속 중 알림센터는 페이지 사용을 막지 않는 비차단 surface로 유지하고, 달력은 알림센터보다 위, 공식 인계·좌석 입력·역 선택 dialog보다 아래에 표시합니다.
- 새 대기의 ‘가는 날’ 달력은 761px 이상에서 화면 중앙에, 더 좁은 화면에서는 하단 시트로 표시합니다. 창 높이가 낮아도 달력 안에서 마지막 주까지 스크롤해 선택할 수 있습니다.
- 열차와 좌석 등급 선택
- 감시 중인 대기와 결제 필요 항목 표시
- 알림·철도 계정·화면 설정
- 공식 앱 또는 홈페이지로 이동하기 전 안내

알림 채널 편집기는 렌더링 직후 제목에 초점을 두고, 지연 callback으로 이미 시작된 사용자 입력의 초점을
빼앗지 않습니다. 비밀 입력값은 실패 시 재시도할 수 있도록 유지하고 취소·성공 뒤에만 비웁니다.

화면은 API 응답을 그대로 표시하지 않습니다. 외부 응답을 검증한 뒤 화면에 필요한 형태로 바꾸며, 출처가 불명확한 좌석은 `확인 필요`로 표시합니다.

시간표 검색 hook의 진행 상태는 `queryForm`·`loadProgress`·`enabled` 문맥에 속합니다. 이 문맥이
바뀌면 조건부 렌더 갱신으로 이전 진행 상태를 초기화하고, 검색이 비활성일 때의 `idle` 표시는 현재
문맥에서 파생합니다. effect는 진행 타이머와 비동기 조회를 관리하며 cleanup은 타이머와 늦은 응답을
취소합니다. 진행 갱신 500ms, 3초 지연 안내와 query key의 stale response 차단을 유지하며, 이 진행
표시 변경으로 실제 공식 요청을 추가하지 않습니다.

UI preference API와 DB는 구버전 호환을 위해 `timetable_refresh_interval_seconds` 1~300초 필드를 계속 읽고 반환하지만, 현행 웹은 이를 사용자 설정이나 런타임 주기로 사용하지 않고 응답 경계에서 유효성만 확인합니다. 중요 상태·예약 SSE와 Push·수동 갱신은 canonical 재조회를 즉시 요청합니다. 반복되는 `watch.seat_observed`도 SSE 수신은 유지하지만 목록 무효화는 다음 내부 고정 5초 복구 조회에 합쳐, 관측 이벤트가 많아도 canonical GET을 5초보다 자주 시작하지 않습니다. 새 대기 3단계도 같은 고정 5초마다 서버의 마지막 정상 query snapshot만 동기화합니다. 설정에는 이를 읽기 전용 `실시간` 상태로 표시하고 초 입력을 노출하지 않습니다. 사용자가 저장하는 전역 좌석 관측 목표는 `observation_interval_seconds` 1~600초 단일 DTO 필드입니다. 좌석 관측의 1초는 scheduler 목표 하한이지 provider I/O의 주기 보장이 아니며, 운영사별 단일 실행 gate, worker 처리량, cache, timeout, 실패 backoff와 보호 cooldown이 우선합니다. 기본 5초는 보호 응답 위험과 freshness 사이의 운영 기본값으로 유지합니다. 브라우저 문서가 숨겨지면 정기 목록 조회와 SSE별 lifecycle snapshot 투영을 생략하고 무효화만 한 건으로 접은 뒤, 다시 보일 때 한 번 최신 목록을 읽습니다. 결제기한 시계와 철도 계정 런타임 조회도 같은 가시성 경계를 지킵니다.

`GET /api/v1/watches`와 명시적인 `view=all`은 기존 전체 이력을 반환합니다. `view=live`는 SQL 조회 단계에서 최근 24시간 안에 갱신된 작업을 상태와 무관하게 남기고, 그보다 오래된 작업은 watch 전체에 exact `CONFIRMED_PAID` 근거가 없으면서 비종단이거나 후보별 최신 예약 시도의 outcome이 수동 확인을 요구할 때만 남깁니다. 따라서 결제 완료 적용 경합으로 `PAUSED`·`AUTH_REQUIRED`·`COOLDOWN`에 보존된 watch도 exact paid 근거가 있으면 24시간 창이 지난 뒤 live 목록에서 제외합니다. `confirmed_absent`로 정확히 해소된 최신 `UNKNOWN`도 수동 확인이 끝난 이력으로 제외하지만, `exhausted_unresolved`는 공식 성공·부재를 확정하지 못했으므로 계속 보존합니다. 선택적인 `status`는 이 조건과 AND로 조합합니다. 웹은 홈·새 대기·설정에서 `view=live`, `내 예약`에서 `view=all`을 사용합니다. 따라서 오래된 일반 만료 이력은 5초 동기화 payload에서 제외하면서 완료·실패·결제보류 종료 같은 최근 종단 전이는 SSE 누락 뒤에도 복구합니다. exact paid 근거가 없는 경우에는 24시간 창이 지나도 만료된 미해소 `UNKNOWN`·`PROVIDER_BLOCKED` 최신 시도를 수동 확인이 끝나지 않은 canonical 상태로 보존합니다.

성공한 `view=live` canonical 응답을 수용할 때는 직전 snapshot에만 남아 있고 새 응답에서 사라진 watch subject의 sticky 알림만 현재 브라우저 세션에서 제거합니다. 이 정리는 종단 상태나 예약 결과를 추정하지 않으며 사용자의 명시적 dismissal로 취급하지 않으므로 dismissal ledger에도 기록하지 않습니다.

좌석 관측의 사용자용 목표 시각 `next_check_at`과 watch별 중복 실행 방지 만료 시각 `observation_in_flight_until`은 별도 필드입니다. 작업자는 관측 준비 시 내부 만료 시각만 설정하고, 정상 완료나 명시적 cooldown 전환에서 이를 지웁니다. 예상하지 못한 provider·저장 실패에서는 만료까지 유지해 중복 호출을 막고, 만료 뒤 due selector가 다시 처리합니다. `GET /watches`는 내부 만료 시각을 노출하지 않고 `observation_execution_state`를 `idle | in_progress`로 투영합니다. 웹은 이 값을 `unknown` 경계에서 fail-closed로 검증하고 `in_progress`일 때 `next_check_at`보다 `좌석 관측 중`을 우선 표시합니다.

운행·예매 projection의 freshness가 끝나면 웹은 `예매창 열림` 같은 현재형 표현을 즉시 숨깁니다. 같은 후보의 동시각 또는 더 최신인 provenance-valid 성공 좌석 관측, `observation_execution_state=in_progress`, 미래 또는 30초 grace 이내의 `next_check_at`은 정상 관측 흐름으로 보고 stale chip을 만들지 않습니다. 활성 감시의 동시각 또는 더 최신인 `error`·`unknown`·`stale`은 projection이 아직 없거나 freshness가 남아 있어도 각각 오류·확인 필요·자료 만료 재시도 안내로 우선 표시합니다. 미래 `cooldown_until`은 재개 목표 안내로, 활성 watch가 유휴 상태에서 목표보다 30초 넘게 늦으면 마지막 성공 상태와 무관한 응답 지연 안내로 분리합니다. 최신 관측의 source·provider·aware timestamp·error category가 공개 계약과 다르거나 객체 자체가 손상되면 정상으로 추정하지 않고 `확인 필요`로 강등합니다. 확정적인 `standing_only`·`sold_out`·`unavailable`·`not_enough_seats`·`not_offered`·`departed`·`out_of_service` 관측은 scheduler가 정상일 때 오래된 비종단 projection의 수명을 끝내며 좌석 매진을 예매창 종료로 허위 투영하지 않습니다. 일시정지·결제·완료·만료 등 비활성 watch에는 보존된 오류·cooldown을 현재 경고로 재사용하지 않습니다. `cancelled`·`departed_origin`·`closed`·실제 출발시각 같은 종단 사실은 generic 재확인 문구로 덮지 않고 최종 사실을 보존합니다. 홈의 watch `last_checked_at`은 KST `HH:mm:ss`로 표시하지만 출도착·좌석 근거 시각의 분 단위 계약은 바꾸지 않습니다.

관리자 전용 `GET /operations/summary`는 좌석 관측, 예약 시도, watch 전이, 알림 전달과 provider circuit의 최근 24시간 자료를 요약합니다. 처리량·오류율·source freshness에는 모든 좌석 관측을 반영하지만, `recent_entries`의 좌석 관측은 `ERROR`·`UNKNOWN`·`STALE`만 허용해 반복적인 매진·가용·잔여석 부족 관측이 상태 전이·예매·알림·보호 사건을 밀어내지 않게 합니다. 서버는 source별 후보를 합친 최신 40건을 반환하고 웹은 20건을 표시합니다. 예약·관측 행은 후보를 연결해 제어문자를 거른 열차번호, KST 운행일·출발시각과 좌석등급만 공개합니다. 예약 outcome과 결제보류 종료·결제완료는 closed `reason_code`로 전달하며, 과거 보류 종료가 이후 변경된 현재 예약 정책에 따라 바뀌지 않도록 저장된 transition reason과 `to_status`를 사용합니다. 내부 ID, 노선, provider 원문 오류·transition reason, outbox payload는 계약에서 제외합니다.

공식 채널 인계는 provider payload의 임의 URI를 실행하지 않고 코드에 고정한 HTTPS 주소로 정규화합니다. 예매 단계는 운영사 예매 페이지, `payment_required`·완료 확인 단계는 예약·승차권 조회 페이지를 선택하며 HTTPS는 항상 새 브라우저 창으로 엽니다. 순수 PWA에는 Android `PackageManager` 권한이 없어 package 실행이나 설치 조회를 하지 않습니다. 코레일+는 예매에 `korailtalk://navigation?view=booking`, 예약 확인에 `korailtalk://navigation?view=bookedTicket`을 사용합니다. 후자는 하단 `나의 티켓`이 아니라 `전체메뉴 → 예약 승차권 조회 · 취소`와 같은 화면으로 이동합니다. SRT는 BROWSABLE `srapp://main`을 예매 홈에 사용하고, 같은 진입점에 앱이 명시적으로 읽는 고정 문자열 extra `btnNo=2`를 전달해 승차권 확인으로 이동합니다. 검증된 intent도 사용자 클릭 안에서 `target="_blank"` anchor로 실행해 설치 앱은 그대로 열고 미설치 HTTPS fallback은 외부 Custom Tab에 격리합니다. 코레일 booking·ticket과 SRT main·ticket은 서로 독립된 검증 버전·기능 플래그를 가지며, 사용자·여정·인증 데이터는 intent에 넣지 않습니다. 기본 빌드는 모든 앱 경로를 끕니다. 세부 QA 계약은 [Android 공식 앱 인계 검증](ANDROID_APP_HANDOFF_QA.md)에 있습니다.

### API

`apps/api`의 FastAPI 서비스는 다음 책임을 가집니다.

- 관리자 인증과 세션
- 입력값 검증
- 대기 작업 생성·수정·취소
- 시간표와 좌석 정보 조회
- 알림 채널 설정
- 작업 상태와 이벤트 제공

경로 함수는 인증, 요청·응답 검증, 트랜잭션 경계를 담당합니다. 좌석 판단, 예약 시도, 알림 전달 같은 정책은 별도 서비스 모듈에 둡니다.

서비스 health transport 계약은 `health/schemas.py`의 `HealthResponse`가 canonical owner입니다.
`main.py`의 `/health`는 owner를 직접 사용하고, 중앙 `schemas.py`는 기존 import·pickle 호환을 위해 같은
Pydantic class 객체를 exact alias로만 노출합니다. `/healthz`·`/readyz`의 응답 형식과 readiness 판단은 이번
구조 이동에서 바꾸지 않았습니다. 이 이동으로 중앙 `schemas.py`에는 실제 Pydantic class 선언이 남지 않으며,
각 기능의 transport owner를 모아 보여 주는 classless compatibility facade 역할만 합니다.
production `src`와 PostgreSQL 운영 검증 script도 이 facade를 내부 의존으로 사용하지 않습니다. provider 계정·
runtime·예약 실행은 `provider_account_management/schemas.py`, 관찰·capability·예약 계약은 각각
`observations/contracts.py`·`provider_registry/contracts.py`·`reservations/contracts.py`를 직접 사용합니다.
중앙 facade의 direct·wildcard·module/package attribute·alias·동적 import 재유입은 source와 script 양쪽에서
경계 테스트로 차단하며, 기존 외부 import·pickle 호환을 위한 exact alias 표면은 유지합니다.
중앙 `schemas.py`는 local definition 없이 canonical schema·contract 76개를 exact alias하고, 중앙
`models.py`는 ORM mapper 23개와 `utcnow`를 exact alias하는 eager metadata registry입니다.
`admin_auth/models.py`의 `AdminLogout`은 이 모듈을 불러올 때 함께 등록됩니다. 전체 mapper는 24개이며
기존 import 경로가 없는 `AdminLogout`은 중앙 모듈에서 다시 노출하지 않습니다. schema hub의
production·script consumer는 0이며 model hub는 전체 metadata bootstrap을 위한 `main.py`와 Alembic
`migrations/env.py`만 소비합니다. 새 feature code는 두 hub를 거치지 않고 기능 owner를 직접 사용합니다.

### 작업 처리

Celery 작업은 역할별 큐로 나뉩니다.

- 좌석 확인과 상태 전이
- 알림 전송과 재시도
- 주기 작업 예약
- 선택적인 철도사 연동 작업

좌석 확인과 알림 전송을 분리해 느린 외부 알림이 좌석 확인을 막지 않도록 합니다. 같은 운영사에 대한 동시 실행은 제한합니다.
운행이 끝난 대기의 만료 처리는 provider I/O가 없는 DB 전용 작업으로도 30초마다 `maintenance` 큐에서
실행합니다. 따라서 단일 `rail` worker가 운영사 호출이나 sidecar lifecycle 정리에 오래 머물러도 만료 가능한
과거 대기가 그 작업과 함께 멈추지 않습니다. 기존 `rail` due sweep의 시작 단계에서도 같은 만료 처리를 계속
실행해 정상 경로의 즉시 정리와 새 독립 복구 경로를 함께 유지합니다.

동기 Celery task shell이 만든 작업별 event loop 안에서 비동기 작업과 DB engine 정리를 끝내는 순서는
`worker_task_runtime.py`가 소유합니다. owner는 DB·Celery를 직접 import하지 않고 작업 awaitable과
`dispose_engine` callback만 받아 작업 성공·실패·취소 뒤에도 `finally`로 정리를 한 번 실행합니다. `worker.py`의
기존 `_run_isolated` wrapper는 호출 시점의 `engine.dispose`를 주입하고, `asyncio.run`·공개 Celery task 이름·
성공/실패 metric은 계속 composition shell에 남습니다. 작업과 정리가 모두 실패할 때 정리 예외가 최종 예외가
되는 기존 Python `finally` 우선순위도 구조 이동에서 바꾸지 않았습니다.
`worker.py`는 application/runtime owner와 역할별 Celery task를 연결하는 얇은 composition root입니다. 직접
SQL·transaction·FastAPI route·provider adapter method·credential/secret 처리는
소유하지 않으며 canonical application/runtime과 task별 engine cleanup을 조립합니다. 새 정책·UoW를 이 root에
추가하지 않고 기능 owner와 typed dependency bundle로 둡니다.

### 데이터 저장소

PostgreSQL에는 관리자, 대기 작업, 열차 후보, 좌석 관측, 예약 시도, 알림 전송 이력을 저장합니다.

Redis는 작업 큐, 짧은 캐시, 중복 실행 방지 잠금과 호출 제한 상태에 사용합니다. 비밀번호, 쿠키, 브라우저 저장 상태를 Redis에 보관하지 않습니다.

### 철도사 연동

철도사별 연동 코드는 공통 계약을 구현합니다.

- 시간표를 조회할 수 있는가
- 좌석 상태를 확인할 수 있는가
- 대기 등록에 쓸 수 있는 근거가 있는가
- 제한적인 예매 시도를 지원하는가

기능이 구현되어 있고 운영자가 필요한 설정을 모두 켠 경우에만 사용할 수 있습니다. 설정이나 근거가 부족하면 해당 기능을 사용할 수 없도록 막습니다.

KORAIL 로그인 DOM 드라이버는 입력과 화면 전이를, `pydoll/login_submission.py`는 정상 제출 요청의
완료 판정을, `login_submission_context.py`는 임시 CDP callback의 생명주기를 맡습니다. 요청 식별자만
메모리에 보관하고 동적 주소·본문·쿠키는 저장하지 않습니다. 버튼 한 번의 제출 창에서 공식 업무 POST를
최대 8건까지 구분하며 모두 정상 응답과 `loadingFinished`를 확인하기 전에는 추가 인증 확인을
보내지 않으며, 실제 제출 뒤 실패와 자체 관측 준비 실패를 구분합니다.
제출 진단용 JSON 요청과 완료 응답은 64 KiB와 중첩 64단계를 상한으로 파싱합니다. 문자열 안의 괄호와
이스케이프는 중첩으로 세지 않으며, Python·OS별 JSON 파서의 재귀 허용량에 의존하지 않습니다.
깊이 초과는 요청의 `invalid`, 응답의 `unavailable`로 닫고 원문 값은 보관하지 않습니다.
SPA multipart는 경계 사이 각 헤더의 필드 이름만 확인해 본문 형태를 판정합니다. 추가 형태 인식은
실제 요청이나 응답 판정에 사용하지 않습니다.
헤더·공식 세션 응답을 기다리는 동안 요청 그룹이 바뀌면 내부 revision으로 이전 결과를 폐기합니다.
추가 요청이 해당 await 안에서 완료돼도 이전 양성·음성을 재사용하지 않으며 세션 확인 1회 제한을
유지합니다. revision은 로그나 공개 응답에 내보내지 않습니다.
내부 로그인 확인 응답의 `failure_kind=provider_submission_failed`·`retry_after_seconds`는 provider 중립 계약으로 전달돼
같은 계정 generation의 300~900초 재시도 간격에 사용됩니다. 실제 제출되지 않은 로컬 장애의 빠른 복구와
명시적인 자격증명 거절·보호 응답의 기존 제한은 각각 유지합니다.

로그인 제출 실패의 내부 진단은 관측 상태(`state`), 닫힌 실패 사유(`failure`), HTTP 상태(`status`)와
실패 계층(`failure_layer`)을 sidecar 로그에 남깁니다. 이 값으로 실제 HTTP 오류, 응답 시간 초과, 여러 공식 POST가 관측된 불확실성을
구분하며 URL·본문·쿠키·입력값·요청 식별자는 기록하지 않습니다. 여러 POST 자체는 실패가 아니며,
미완료 요청은 대기하고 식별자 누락·관측 상한 초과는 불명으로 중단합니다. 공개 API의 실패 응답과 재시도 간격은
그대로 유지하며, 진단 필드를 추가했다는 사실을 실제 로그인 복구로 해석하지 않습니다.

입력값과 DOM·React 상태의 일치, 공식 HTTP 요청의 완료, 공식 인증 상태는 각각 확인합니다.
입력값이 같거나 HTTP 200이 반환됐다는 사실만으로 인증을 완료 처리하지 않으며, HTTP 500이나
관측 불명도 자격증명 오류로 단정하지 않습니다. 수동 브라우저의 성공은 서버 session의 `READY`나
공식 좌석·예약 성공의 근거로 투영하지 않습니다.

Pydoll 어댑터는 탭의 문서 시작 스크립트를 등록하거나 회수하지 않으며 등록 식별자도 추적하지 않습니다.
선택형 로그인 진단을 켜면 해당 시점의 현재 문서에 추가 진단을 적용합니다. 이 진단은 인증 판정이나
보호 응답 이후의 대기·재시도 규칙을 바꾸지 않습니다. 설정의 기본값과 적용 범위는
[운영 안내의 KORAIL 로그인 설정](OPERATIONS.md#korail-로그인-설정)을 참고하세요.

로그인 DOM 드라이버는 현재 활성 패널의 요청한 방식과 유일한 입력칸·버튼을 확인해 이미 선택된 탭의
재클릭을 생략합니다. 현재 입력칸의 연결·표시·입력 가능 상태와 빈 값을 boolean으로 확인하고
초기화 없이 원래 타이핑을 사용합니다. 예상과 다른 기존 값이나 제출 전 입력 불일치는 요청 전에 중단합니다.
비밀번호 원문이나 실제 입력값을 진단 결과로 반환하지 않습니다.

진단 표본과 운영 환경의 검증을 구분합니다. 계정 generation, 단일 제출의
완료 판정과 callback 정리, 실제 제출 실패의 300~900초 재시도 간격을 유지합니다. 기존 `UNKNOWN`의
재제출 차단은 정확한 공식 내역·같은 generation·정상 rearm 조건을 충족하기 전까지 보존합니다.
개별 브라우저 진단도 같은 계정의 서버 호출을 격리한 상태에서 진행하며 이 재시도·차단 계약을 지킵니다.
상세 비교와 검증 근거는 [장애 기록](INCIDENTS.md)에 정리합니다.

provider 기능 표면의 transport 계약은 `provider_registry/contracts.py`의 `ProviderCapabilities`가 canonical
owner입니다. 공통 provider protocol·adapter와 registry application·HTTP는 이 leaf contract를 직접 사용하고,
중앙 `schemas.py`와 top-level `providers.py`는 기존 import·pickle 호환을 위한 같은 class 객체의 exact alias만
노출합니다. owner는 `Provider` enum과 공통 Pydantic base 외에 adapter·설정·registry application을 역참조하지
않습니다. capability의 기본값과 공개 OpenAPI component는 이동 전과 같으며, 실제 기능·설정·승인 근거의
교집합보다 넓은 값을 만들지 않는 정책도 그대로입니다.

KORAIL Chromium과 SRT 연동 모듈은 `experimental-rail` 프로필에서 실행됩니다. `.env.example`은 이 프로필과 운영사별 좌석 조회·감시 gate를 켜 두며, 환경변수가 누락된 직접 실행은 fail-closed합니다. 계정 기반 예매 시도 gate는 좌석 감시와 분리해 기본적으로 꺼 둡니다.

## 주요 흐름

### 열차 검색

1. 사용자가 출발역, 도착역, 날짜와 시간 범위를 입력합니다.
2. API가 역 식별자와 입력값을 확인합니다.
3. 운영사별 시간표를 조회합니다.
4. 한 운영사가 실패해도 다른 운영사의 정상 결과는 유지합니다.
5. 좌석 상태를 뒷받침할 근거가 없으면 시간표만 표시하고 좌석 관련 작업은 제공하지 않습니다.

새 대기 화면은 `provider_access_restricted`가 남은 운영사에 한해 서버의 대기 상태를 확인합니다.
화면을 유지하는 동안 60초 또는 더 이른 대기 종료 시점에 상태만 다시 읽습니다. 대기 종료는 수동
조회 허용의 근거이며 좌석 관측이나 예약 가능 판정의 근거가 아닙니다. 공식 사이트 링크에는 여정이나
회원 정보가 들어가지 않습니다.

KORAIL 검색의 공개 공지는 `korail_sidecar/pydoll/search_notice.py`가 구조와 닫기 행동을 소유합니다.
v1.2.3부터 공지 제목·본문·이미지 대체 텍스트에 의존하지 않고 공식 HTTPS 검색 폼
`/ticket/search/general`과 결과 목록 `/ticket/search/list`의
`ReactModal__Content[role=dialog][aria-modal=true]`와 `.layerWrap.emer_pop`, `.pop_content`,
단일 `창닫기/닫기` 버튼을 검증합니다. 검색 driver는 공개 검색 폼과 결과 목록 확장 전에 공지를 닫고
최신 snapshot을 읽습니다. 재사용 브라우저에서 결과보다 늦게 뜨는 안내도 처리하도록 각 `더보기` 클릭
직전에 현재 modal을 다시 관측합니다. v1.2.7부터 첫 화면이 열린 뒤 늦게 나타나는 공지도 역 선택
직전에 현재 snapshot으로 관측합니다. v1.2.8은 첫 역 클릭 뒤에 나타난 공지도 역 검색창 대기 중
관측합니다. 검증된 공지를 닫고 검색창이 아직 없음을 재확인한 경우에만 역 버튼을 한 번 더 누릅니다.
이미 검색창이 열렸거나 단순 시간 초과·불확실 닫기·보호·업무 오류이면 재클릭하지 않습니다.
조회 제출은 반복하지 않습니다.
겹친 창은 실제 닫기 위치의 hit test로 누를 수 있는 창을 찾고,
긴 공지는 닫기 버튼까지 스크롤합니다. DOM identity와 콘텐츠 fingerprint를 메모리에서만 사용해 창당
한 번 닫으며 새 공지가 같은 modal에 교체돼도 구분합니다. 한 호출은 최대 5개·5초이며 체크박스는
변경하지 않고 공지 본문 링크도 누르지 않습니다. v1.4.1부터 판정은 화면에 그려진 창을 기준으로 합니다.
같은 모듈의 브라우저 스크립트가 대화상자와, 대화상자 표시 없이 화면 가운데 영역을 덮는 고정 레이어에서 공지
근거(코레일 공지 틀 또는 그만 보기 체크박스·단추)를 찾고, 보이는 이름이 정확한 닫기 어휘인 단추만 누릅니다.
접근성 이름은 같은 뜻이나 장식만 허용합니다. 추가 CTA·링크·체크박스는 누르지 않으므로 판정을 막지 않으며,
입력·form 제출·본문 밖 iframe·중첩 대화상자·모호한 닫기·근거 없는 대화상자는 닫힌 거부 사유 코드와 함께 조회
실패로 끝납니다. 대화상자로 표시되지 않은 레이어는 검증될 때만 닫고 그 밖에는 호출자 흐름에 맡깁니다. 기존 공지
틀은 고정 selector(strict)로, 그 밖의 변형은 스크립트가 표시한 닫기 단추(fallback)로 누릅니다. 거부 사유와
구조 요약은 `notice_observations.py`가 Redis에 보관하고, `search_coordinator.py`가 공식 조회 성공 뒤 같은
writer로 지웁니다. 보호 신호와 불확실한 닫기는 계속 조회 실패로 끝납니다.
시간표 application은 공식 조회 실패 뒤 TAGO의 미관측 좌석에 닫힌 실패 사유를 전달합니다. 실제
설정 누락·제공원 실패·보호 응답을 구분하고, 이후 검증된 공식 근거의 overlay와 등록 제한은 유지합니다.

### 대기 등록

1. 사용자가 열차와 좌석 등급을 선택합니다.
2. API가 최근 좌석 관측과 등록 가능 여부를 다시 확인합니다.
3. 열차와 좌석 등급마다 독립된 대기 작업을 만듭니다.
4. 화면에 대기 등록 결과를 표시합니다.

API에서는 `watch_management/create_application.py`가 등록 근거의 exact identity·만료 검증, 작업과 후보
aggregate 생성, idempotency·`watch.created` outbox와 commit을 하나의 생성 transaction으로 소유합니다.
`watch_management/command_runtime.py`는 생성·수정 application에 필요한 idempotency·outbox·provider URL·
설정 gate·채널 및 집중 관찰 검증·dedupe·clock을 호출 시점에 조립합니다. runtime은 FastAPI나
`commit`·`rollback`·`refresh`를 알지 않고, watch HTTP가 application 오류만 기존 403·404·409·422 응답으로
변환합니다. 중앙 `services.py`의 create/update wrapper는 기존 import와 호출 시점 monkeypatch 호환만
유지하며 production HTTP는 canonical runtime을 직접 사용합니다.

중앙 `services.py`는 local wrapper 14개만 남은 frozen compatibility composition facade입니다. production
source는 이 허브를 import하지 않고 각 feature application/runtime을 직접 사용하며, PostgreSQL fencing 검증용
운영 script 두 곳만 기존 이름을 사용합니다. facade는 호출 시점 dependency bundle 조립과 application 오류의
기존 403·404·409·422 `HTTPException` 변환만 유지하고 직접 SQL·row lock·commit·rollback·flush·refresh,
provider transport를 소유하지 않습니다. 새 정책·UoW를 이 파일에 다시 추가하지 않습니다.

만료된 등록 근거의 409 detail 계약은 `watch_management/schemas.py`의
`RegistrationEvidenceConflictDetail`이 canonical owner입니다. 중앙 `schemas.py`는 기존 import 호환을 위해
같은 Pydantic class 객체만 alias로 노출하고, `services.create_watch`는 feature owner를 직접 사용해
`code`·`reason`·`message` dict를 기존처럼 한 번만 FastAPI detail로 감쌉니다. 이 model은 현재 OpenAPI response
component로 공개되지 않으며, 구조 이동과 409 문서화 개선은 별도 변경으로 유지합니다.

대기 작업의 부분 수정 요청 계약은 같은 `watch_management/schemas.py`의 `WatchUpdate`가 canonical
owner입니다. watch HTTP, update application과 중앙 `services.update_watch` 호환 wrapper는 이 owner를 직접
사용하고, 중앙 `schemas.py`는 기존 import 호환을 위해 같은 Pydantic class 객체만 alias로 제공합니다. 생략한
필드와 전달한 필드는 `model_fields_set`·`exclude_unset=True`로 구분하며 빈 `{}` 요청도 schema 단계에서는
유효합니다. 반면 JSON dict에 명시한 `null`은 알려지지 않은 필드를 포함해 모두 거절하고, 결제 기한은 timezone이
있는 값만 받아 UTC로 정규화합니다. OpenAPI의 nullable 표현과 실제 명시적 `null` 거절 사이의 기존 차이,
활성 작업의 수정 가능 필드·후보 일치·집중 관찰 용량 정책은 이번 구조 이동에서 바꾸지 않았습니다.

대기 작업 생성 요청과 중첩 후보 계약도 `watch_management/schemas.py`의 `WatchCreate`·
`WatchCandidateCreate`가 함께 소유합니다. watch HTTP, create application과 중앙 `services.create_watch` 호환
wrapper는 `WatchCreate` owner를 직접 사용하고, 중앙 `schemas.py`는 두 canonical class 객체의 exact alias만
제공합니다. 후보의 timezone 필수·열차 번호 trim·도착 순서와 watch의 KST 서비스 날짜·역 node ID·시간 범위·
후보 identity·연속 우선순위·좌석 등급·열차 집합 검증을 그대로 유지합니다. 공식 provider의 등록 근거 확인,
experimental gate, 채널 존재 여부와 transaction은 schema가 아니라 create application 책임입니다. 따라서
빈 후보 목록, MOCK의 같은 node ID, 순서가 뒤바뀐 연속 우선순위와 일부 느슨한 list item 입력도 물리 이동
단계에서는 기존 계약대로 유지합니다.

대기 작업 조회 응답 aggregate도 `watch_management/schemas.py`가 소유합니다.
`WatchRead`·`WatchCandidateRead`와 후보의 최신 관찰·예약 시도 read schema를 함께 두어 중첩 annotation과
forward reference identity를 한 owner에서 유지합니다. 후보의 등록 근거는
`timetable_management/schemas.py`의 `TimetableSeatEvidenceRead`, 최신 관찰 오류 분류는
`observations/contracts.py`의 `ObservationErrorCategory`를 직접 참조합니다. watch HTTP와 read model은
canonical `WatchRead`를 사용하고 중앙 `schemas.py`는 기존 import·pickle 호환을 위한 네 객체의 exact alias만
노출합니다. 조회 시간대 정규화·운행 provenance 완전성·예약 시도 시간 순서·공식 HTTPS URL과 기존 OpenAPI
component는 바꾸지 않습니다.

### 좌석 변화 확인

1. 스케줄러가 확인할 작업을 큐에 넣습니다.
2. 작업자가 같은 운영사의 중복 실행과 호출 제한을 확인합니다. 계정에 실제 `provider_blocked`가
   저장되어 있으면 provider I/O를 만들지 않고 작업을 인증 대기로 전환합니다.
3. 새로운 관측값을 저장합니다.
4. 이전 상태와 비교해 의미 있는 변화만 작업 상태와 알림으로 만듭니다.
5. 확인이 불완전하면 좌석을 찾은 것으로 처리하지 않습니다.

API에서는 `observations/recording_application.py`가 한 관측의 운영 투영, 관측 저장, 후보 상태,
outbox와 선택적 작업 상태 전이를 같은 호출자 소유 트랜잭션 안에서 처리합니다. 관측 그룹 application은
잠금, 여러 후보의 요약과 최종 commit을 소유하므로 개별 관측 owner가 별도 commit·rollback을 하지 않습니다.

좌석 발견과 실행 가능 여부의 공통 분류는 순수 `observations/status_policy.py`가 소유합니다. 일반 좌석
발견은 `AVAILABLE`·`LIMITED`·`STANDING_PLUS_SEAT`, 실행 가능 상태는 이 세 값과
`WAITLIST_AVAILABLE`로 고정합니다. `STANDING_ONLY`는 착석 좌석을 포함하지 않는 확정 비가용 상태로서
공식 예매 인계와 취소 좌석 감시 등록은 허용하지만 좌석 발견·자동 예매 집합에는 넣지 않습니다. 단일 관측
기록, 관찰 그룹 요약과 예약 시도 claim 조립은 같은 frozenset 객체를 사용하며 provider·DB·runtime에
의존하지 않습니다.

provider 실패 코드를 legacy watch 상태·수동 재개·공식 인계 결정으로 투영하는 정책은
`watch_management/provider_failure_policy.py`가 소유합니다. `ErrorPolicyResult`, 429·보호 응답 cooldown,
보호 신호 집합과 분류·종료 시각 계산을 한 leaf에 두고 provider circuit·HTTP·DB를 참조하지 않습니다.
현재 production operational consumer는 없으며 top-level `policy.py`와 중앙 `schemas.py`는 기존 import·pickle
호환을 위해 canonical class·함수·상수의 exact alias만 노출합니다. dedupe key와 전역 관찰 cadence는 서로
다른 변경 이유이므로 top-level `policy.py`에 그대로 남습니다.

provider 좌석 관찰의 입출력 계약은 `observations/contracts.py`의 `ObservationErrorCategory`·
`SeatObservationRequest`·`SeatObservationResult`가 canonical owner입니다. 관찰 application, 공통 provider
contract, KORAIL/SRT source·adapter와 `services.py`·`worker.py`를 포함한 production consumer 17개는 이 owner를
직접 사용합니다. 중앙 `schemas.py`는 기존 import·pickle·`ReservationRequest` 상속과 read model annotation
호환을 위해 같은 세 객체의 exact alias만 노출합니다. request의 식별자·역·aware 출발 시각·구체 좌석 등급·
승객 수, result의 source·aware freshness·오류 category·지연 시간 검증과 `extra="forbid"`는 이동 전과 같고,
canonical 계약만 import한 process에는 중앙 schema hub가 로딩되지 않습니다.

provider 단발 예약의 입력·진행 근거·정규화 결과 계약은 `reservations/contracts.py`의
`ReservationRequest`·`ReservationProgressStageName`·`ReservationProgressStage`·`ReservationResult`가
canonical owner입니다. 예약 application, 공통 provider 계약, KORAIL/SRT adapter·executor와 watch HTTP를
포함한 production consumer 15개는 이 owner를 직접 사용합니다. `ReservationRequest`는 canonical 관찰 request를
직접 상속하며, 결과의 공식 handoff URL은 provider-neutral 공식 URL 정책을 직접 참조합니다. 중앙
`schemas.py`는 기존 import·pickle 호환을 위해 네 객체의 exact alias만 유지합니다. 중앙 compatibility alias의
URL 정책 속성을 재할당해도 canonical validator에는 전달되지 않으며 allowlist 검증을 약화하지 않는
fail-closed import-only 경계입니다. request·stage·result의 Pydantic 검증, 중첩 stage identity와 OpenAPI wire는
이동 전과 같습니다.

실행 adapter가 좌석 감시 capability를 제공하기 시작할 때 기존 공식 watch의 다음 확인 시각을 재무장하는
UoW는 `watch_management/arming_application.py`가 소유합니다. KORAIL·SRT만 대상으로 동일 provider·official
mode·허용 상태·`next_check_at IS NULL` 행을 `FOR UPDATE SKIP LOCKED`로 잠그고, 행이 있을 때만 전달받은
시각으로 갱신해 commit합니다. due pipeline은 provider I/O와 무관한 expiry·stale recovery를 먼저 끝낸 뒤
task-scoped adapter를 생성하고, 이 application에 현재 session factory와 provider resolver를 주입합니다.
arming은 실제 due 조회보다 먼저 실행하며 adapter lifecycle은 기존 due pipeline이 계속 소유합니다.

due sweep 전에 arming을 시작할 provider 순서는 순수 `observations/due_provider_policy.py`가 소유합니다.
SRT를 항상 첫 대상으로 둔 새 list를 반환하고, KORAIL background 3중 opt-in 결과가 참일 때만 KORAIL을 두
번째에 추가합니다. 이 목록은 due watch 전체의 처리 allowlist가 아니며 capability 판정, DB 조회, adapter
생명주기를 소유하지 않습니다. 한 번의 sweep에서 enablement gate를 평가하고 provider arm 대상을 선택한 뒤
due pipeline dependency를 만들고 실행하며, 성공한 group 수만 metric에 기록하는 순서는
`observations/due_runtime.py`가 소유합니다. 실패 예외는 변환하지 않고 metric도 기록하지 않습니다. worker는
매 호출 시점의 settings·selector·pipeline·metric을 dependency bundle로 조립하는 호환 wrapper만 유지하므로
기존 monkeypatch seam과 Celery task 이름·queue·beat 계약은 바뀌지 않습니다.

한 watch group의 provider 판정과 execution lease·adapter 생명주기는
`observations/group_runtime.py`가 소유합니다. provider가 전달되지 않은 단건 실행만 canonical group query로
provider를 확인하고, KORAIL·SRT는 adapter 생성 전에 anonymous/public execution lease를 획득합니다. lease를
얻지 못하면 provider I/O와 adapter 정리를 시작하지 않습니다. 상위 due pipeline이 공유 adapter를 전달한
경우 group runtime은 관찰 뒤 drain과 lease release만 수행하고, 직접 만든 adapter만 drain 뒤 close한 다음
lease를 release합니다. 관찰·drain·close 실패에도 뒤쪽 정리가 실행되는 중첩 `finally` 순서를 유지합니다.
adapter의 drain·close 일반 예외를 흡수하고 provider 식별자만 categorical warning으로 남기는 정책은
`provider_execution/lifecycle_runtime.py`가 소유합니다. upstream 예외 원문이나 credential은 로그에 전달하지
않으며 `CancelledError`는 계속 전파합니다. worker는 호출 시점의 logger와 adapter/provider를 주입하는 얇은
wrapper만 유지하므로 group·due pipeline의 기존 cleanup/lease release 순서는 바뀌지 않습니다.
KORAIL task-local 관측 source의 조립과 소유권은 `provider_adapters/korail_execution.py`가 canonical
owner입니다. 실험 기능·browser adapter·seat monitoring의 세 설정이 모두 켜진 경우에만 source와 Redis
cooldown client를 만들고, 호출마다 현재 Celery task event loop가 소유하는 새 인스턴스를 반환합니다. 소유한
source를 닫은 뒤 Redis client를 닫으며 source 종료가 실패해도 Redis 종료는 `finally`로 보장합니다. 외부에서
주입한 source는 adapter가 닫지 않습니다. top-level `korail_execution.py`는 기존 5개 공개 심볼의 exact alias
facade이고 worker도 canonical enablement policy를 직접 사용합니다.
SRT task-local source의 local·sidecar·고정 fullstack fixture 선택은
`provider_adapters/srt_source_runtime.py`가 canonical owner입니다. 실험 기능·request-time seat status·
background monitoring의 세 설정이 모두 켜져야 source를 만들며 sidecar 설정이 켜지면 정확한 내부
URL·timeout·token으로 client를 만들고 local Redis/source는 만들지 않습니다. local 경로는 호출마다 새 Redis
cooldown client와 source를 만들고, test 환경의 고정 fixture URL이 명시된 경우에만 fixture client factory와
별도 source 이름을 주입합니다. 소유 source drain이 실패해도 Redis 종료는 `finally`로 보장합니다. top-level
`srt_execution.py`는 기존 5개 공개 심볼의 exact alias facade이고 canonical execution adapter는 sibling source
runtime을 직접 사용합니다.
고정 test origin의 JSON 응답을 SRTrain 모양으로 투영하는 fixture transport는
`provider_adapters/srt_fullstack_fixture.py`가 소유합니다. `main.py`와 SRT source runtime만 canonical owner를
소비하고 top-level `fullstack_srt_fixture.py`는 기존 public 9개·private 0개와 구형 pickle 3개를 유지하는
one-way compatibility facade입니다. URL opener 재할당은 canonical owner에서만 test dependency로 사용합니다.
worker의 `_process_watch_group`은 호출 시점의 session factory, provider resolver, lease·adapter·관찰 callback을
dependency bundle로 조립하는 호환 wrapper만 남고, 잠금·관측 저장·상태 전이·commit은 기존
`observations/group_application.py`가 계속 소유합니다.

### 알림

상태 변화는 먼저 발송 대기함에 기록한 뒤 별도 작업자가 전달합니다. 같은 사건이 반복 처리되어도 같은 알림이 계속 만들어지지 않도록 중복 방지 키를 사용합니다.

외부 채널 발송 payload는 상태 문자열만 전달하지 않습니다. 전이를 만든 좌석 관측을 우선하고, 예약 전이는 같은 작업의 최신 예약 시도에 연결된 후보를 사용해 운영사·열차번호·날짜·구간·실제 출도착 시각·좌석 등급·인원과 시도 순서·시작/종료 시각·다음 재시도 조건을 비밀값 없이 구성합니다. 정확한 후보 근거가 없으면 임의 우선순위 후보를 고르지 않고 노선 중심 메시지로 강등합니다. 결제보류 종료 전이가 watch의 현재 결제기한을 지운 뒤 발생하더라도 해당 예약 시도에 보존된 공식 기한을 발송 payload에 유지합니다. 단, 공식 결제 완료로 `COMPLETED`가 된 전이는 과거 attempt의 기한을 fallback하지 않아 완료 알림에 활성 결제기한이 함께 실리지 않습니다.

Web Push는 단일 전역 구독을 마지막 브라우저의 값으로 덮어쓰지 않습니다. 브라우저와 설치된 PWA가 만든 push endpoint에서 외부에 노출하지 않는 기기 식별자를 만들고, 기기별 채널 행을 upsert합니다. 상태가 바뀌면 현재 활성 상태인 모든 알림 채널을 조회해 각 Web Push 기기에도 독립된 outbox event를 만들므로 Chrome·Edge·모바일을 함께 연결할 수 있습니다. 현재 기기가 미연결이면 설정 화면과 무관하게 전역 비차단 CTA를 표시하고, 해당 버튼의 직접 사용자 행동 안에서 권한 요청부터 구독과 서버 저장을 시작합니다. 브라우저가 직접 사용자 행동을 요구하므로 mount나 load에서 권한창을 강제하지 않으며, 브라우저 차단 상태는 사이트 권한 변경을 안내합니다. 사용자가 현재 기기 채널을 끄면 origin-local 억제 상태를 함께 저장해 전역 CTA가 즉시 다시 나타나지 않게 합니다. 설정 화면의 연결·해제와 시험 전송은 현재 브라우저 구독에 대응하는 행만 대상으로 합니다. Push service가 한 구독의 만료를 영구 응답으로 알리면 그 기기 채널만 비활성화하고 다른 활성 기기의 전달은 계속합니다.

Web Push payload의 기본 클릭 목적지는 동일 출처의 PWA입니다. 서비스 워커는 같은 대기의 OS 알림을 안정적인 tag로 갱신하고, 알림을 누르면 PWA 범위의 기존 window client를 찾아 최소한의 이동 힌트를 전달한 뒤 focus합니다. 일부 Android 빌드는 백그라운드 PWA의 focus가 성공 응답 뒤에도 전면 전환을 만들지 못하므로, focus 결과가 제한 시간 안에 visible client로 확인되지 않으면 같은 client를 PWA 범위 내부 URL로 navigate한 뒤 다시 focus합니다. navigate가 성공했더라도 재초점 결과가 visible이 아니면 전면 전환 성공으로 간주하지 않고 PWA 범위의 내부 URL을 `openWindow`로 엽니다. 실행 중인 창이 없거나 focus·navigate가 실패한 경우도 같은 복구 경로를 사용합니다. 새 window는 `openWindow` 자체의 표시 동작을 사용하며 불필요한 두 번째 focus를 기다리지 않습니다. manifest `launch_handler.client_mode`는 같은 회귀를 피하기 위해 `navigate-existing`을 사용합니다. 외부 철도사 URL은 알림의 기본 클릭 목적지로 사용하지 않습니다.

종료된 PWA의 콜드 오픈에서는 navigation preload와 network-first 문서 요청으로 현재 배포의 `index.html`을 우선 사용합니다. 네트워크가 실제로 실패할 때만 캐시된 app shell로 복구하며, 같은 출처의 정적 script·style·image·font는 해시 URL별 캐시를 사용할 수 있습니다. Nginx는 `/assets/`의 존재하지 않는 이전 해시를 SPA 문서로 fallback하지 않고 404로 반환하고, `index.html`·`sw.js`는 재검증하도록 해 구 index와 삭제된 bundle이 섞인 흰 화면을 막습니다. 인증 API와 대기 목록 API는 캐시하지 않으므로 화면 뼈대가 보여도 로그인 상태와 최신 데이터는 서버 응답을 기다립니다.

`index.html`의 React root에는 앱 시작 전 연결 안내를 기본 HTML로 넣습니다. 제목을 가진 `main`,
JavaScript 없이 현재 주소를 다시 여는 링크, 외부 CSS에 의존하지 않는 범위 제한 인라인 스타일을
사용하며 정상 React 렌더가 이 안내를 교체합니다. 안내는 서버 상태·로그인·좌석 재고를 추정하지 않고
인증이나 서비스 워커 캐시를 삭제하지 않습니다. 아직 이 HTML을 받지 못한 이전 캐시 문서에는 안내가
없으므로 네트워크 우선 요청으로 새 HTML을 한 번 받은 뒤에만 이 복구 표시가 적용됩니다.

Web Push 전달 경계는 `official_waitlist`, `seat_found`, `reserving`, `payment_required`, `auth_required`처럼 허용된 중요 `status`에만 `Urgency: high`를 붙입니다. 시험 알림도 별도 모양을 높은 우선순위로 예외 처리하지 않고 실제 중요 상태와 같은 `status: seat_found` envelope를 사용합니다. 알 수 없는 상태나 시험 알림과 닮은 임의 payload는 기본 우선순위를 유지하는 fail-closed 계약입니다. 서비스 워커는 이 중요 상태와 시험 알림에 `vibrate`·`requireInteraction` 힌트를 요청하고, `reserving`도 좌석 발견의 긴급 연속 상태로 처리합니다. 다만 웹은 알림 소리를 직접 지정하지 않으며 Web Push urgency와 Notification API 옵션도 Android 알림 채널의 중요도·소리·진동·화면 위 팝업을 보장하지 않습니다.

Chrome Android의 origin별 사이트 알림 채널은 브라우저가 소유합니다. Web Push `Urgency`는 push service 전달 우선순위이고 Android 채널 중요도에는 전달되지 않으므로, PWA 경계 안에서는 heads-up에 필요한 높은 중요도를 선택하거나 화면 위 팝업을 보장할 수 없습니다. 레일웨잇의 모바일 알림 범위는 별도 네이티브 앱 없이 Web Push와 접속 중 `실시간 알림`으로 한정하며, 최종 표시는 사용자 알림 설정·방해 금지·Focus와 운영체제 정책을 따릅니다.

접속 중인 앱에는 서비스 워커가 `watch_id`, 상태 같은 비밀값 없는 힌트만 전달합니다. React 앱은 이 값을 좌석 근거로 직접 표시하지 않고, 기존 REST/SSE 갱신 경계에서 최신 대기 상태를 다시 읽은 뒤 알림 센터의 subject·revision 중복 제거 계약으로 합칩니다. 최초 canonical REST snapshot은 좌석 발견을 새 사건으로 알리지 않지만 이미 진행·결제·인증 상태인 작업은 재접속 뒤 복원합니다. 현재 예매 진행 카드는 같은 watch의 결과 revision이나 사용자의 명시적 닫기 전까지 유지합니다. 모바일 상단 종 버튼도 이 canonical 알림센터를 제어하며 별도 서버 알림 저장소를 만들지 않습니다. 명시적으로 닫은 sticky notice만 `{subject, revision, revisionAt, lifecyclePhase}` 형태의 versioned·bounded origin-local ledger에 저장하고, 같은 브라우저의 remount·재접속 뒤 exact·older revision을 억제합니다. 표시만 했거나 자동 종료된 timed notice는 ledger에 넣지 않고 더 최신 revision은 다시 표시합니다. 같은 `revisionAt`·lifecycle phase라도 진단 코드처럼 revision key가 달라진 현재 표시 알림은 새 내용으로 교체하지만, 이미 닫혀 watermark만 남은 subject는 같은 시각 revision으로 다시 열지 않습니다. 외부 JSON과 localStorage는 `unknown`에서 검증하며 malformed·다른 버전 자료는 무시합니다. 건수 배지와 빈 상태를 제공하되 페이지를 막는 modal로 바꾸지 않습니다. SSE 진행 시각은 event payload만 사용하고 미래 REST 관측 또는 다른 attempt와 섞지 않으며, 역순·범위 밖 시각은 표시하지 않습니다. 좌석 발견부터 자동 예매 요청 시작까지의 시간은 같은 후보의 실제 `seat_detected_at`과 `attempt_started_at`이 모두 유효할 때만 표시하고, 감지 시각이 없으면 0초를 합성하지 않습니다.

예약 attempt에는 확인된 누적 provider 단계와 원래 시각을 함께 저장합니다. 따라서 새로고침 뒤에도 현재 진행 카드의 세부 단계가 시작 단계 하나로 축소되지 않으며, `UNKNOWN` 수동 확인 상태도 같은 watch의 진행 카드를 교체해 복원됩니다. status 문자열이 그대로여도 REST의 새 진행 단계나 완료된 `NOT_AVAILABLE`·`FAILED`·`UNKNOWN` 결과가 생기면 후보·시작·종료·결과로 terminal revision을 식별해 같은 subject에 반영합니다. 따라서 최종 SSE를 놓치고 watch가 `WATCHING`으로 복귀한 뒤에도 visible 탭의 canonical 조회가 진행 spinner를 결과 카드로 교체합니다. 다중 후보에서는 화면 표시 우선순위와 별개로 가장 최근 attempt의 candidate ID와 provider가 모두 정확히 일치하는 후보 context만 상세 원인에 사용합니다. 다만 서버가 watch 전체에서 정확히 하나의 수동 재개 권한을 더 오래된 `UNKNOWN` 원본 attempt에 투영하면 그 attempt와 후보 context를 행동 문맥으로 우선합니다. 수동 권한 owner가 둘 이상이거나 context가 없거나 provider·candidate가 불일치하면 현재 선택된 우선순위 열차로 보충하지 않고 수동 재개 행동과 상세 예매 대상·원인 문구를 숨깁니다.

KORAIL 예약은 기존 단일 JSON 명령과 호환되는 별도의 인증된 NDJSON 스트림을 사용합니다. sidecar가 실제 브라우저 단계에서 `authenticated_session_ready → target_rechecked → seat_selected → reservation_requested` 시각을 내보내면 main API는 진행 단계마다 짧은 트랜잭션으로 누적 `watch.reservation_progressed` outbox를 커밋하고, `/events` SSE가 같은 watch의 sticky 진행 카드를 갱신합니다. sidecar와 main API는 서로 다른 프로세스의 wall clock을 사용하므로 운영체제 시각 보정 중에는 완료 시각이 직전에 받은 진행 시각보다 잠시 앞설 수 있습니다. 완료 결과와 영속 attempt의 `finished_at`은 수락한 모든 진행 시각의 최댓값 이상으로 정규화하며, canonical watch 읽기도 같은 규칙으로 기존 행을 안전하게 투영합니다. 마이그레이션 `0034_progress_terminal_time`은 이미 저장된 terminal-before-progress 행을 같은 방식으로 보정합니다. `reservation_requested`는 예약 버튼 click promise가 정상 반환된 뒤에만 기록하며, click 예외는 공식 전달 여부가 불명확한 `UNKNOWN`으로 닫되 전달 완료 단계는 만들지 않습니다. cursor 없는 새 SSE 연결은 연결 시점의 outbox tail을 기준선으로 삼아 오래된 durable history를 wire로 재생하지 않고 그 뒤의 새 event만 전달합니다. 브라우저가 유효한 `Last-Event-ID`로 재연결하면 해당 event 뒤부터 이어서 전달하며, 알 수 없는 cursor는 현재 tail로 복구합니다. 이미 후보 context가 있는 화면은 전체 대기 목록을 다시 읽지 않고 진행 event를 반영합니다. 초기 또는 오래된 snapshot 때문에 event를 매핑할 수 없으면 event를 queue에 보존하고 canonical 목록을 한 번 갱신한 뒤 재투영합니다. 아직 발생하지 않은 단계나 완료시간은 추정하지 않으며, 최종 `watch.reservation_result`가 진행 snapshot의 authoritative superset으로 카드를 교체합니다. 예약 전이 SSE는 payload의 `watch_id`가 `aggregate_id`와 같고 `candidate_id`가 canonical watch에 등록된 후보로 확인될 때만 화면 알림으로 투영합니다. 세 값이 누락되거나 서로 맞지 않으면 현재 선택된 watch·후보 문맥으로 보충하지 않습니다. 두 event의 `created_at`이 같아도 terminal lifecycle이 reserving보다 우선하고, 이미 표시한 terminal을 늦은 progress가 되돌리지 못합니다. 사용자가 terminal 카드를 명시적으로 닫으면 origin-local dismissal ledger의 subject watermark가 더 오래된 진행 revision이 카드를 다시 열지 못하게 합니다. 공식 confirmation이 결과를 재투영해도 원래 stage timestamp를 보존하고 화면은 각 이전 단계 대비 시간과 전체 `finished-started` 시간을 함께 표시합니다. `target_rechecked` 구간은 direct URL 이동·결과 렌더링·정확 열차 확인을 포함합니다. 스트림 연결이 끊겨도 이미 시작한 예약 명령은 sidecar에서 취소하거나 재전송하지 않으며, terminal 결과를 확인하지 못한 main API는 `UNKNOWN`으로 닫아 자동 재예매를 차단하고 공식 reconciliation 대상으로 남깁니다. sidecar는 예약 terminal의 닫힌 outcome/reason과 공식 확인 purpose/outcome/source만 비밀값 없이 구조화해 기록합니다. 활성 단계 spinner는 결과 또는 다음 상태가 올 때까지 회전하고 `prefers-reduced-motion` 환경에서는 정지합니다. 새 revision은 Android·Apple 공통으로 같은 `실시간 알림` surface의 8초 간략 미리보기에 표시되고, 이후 접힌 건수 header에 남습니다. 8초 경과는 미리보기만 숨기며, 미리보기 X는 해당 sticky notice의 명시적 닫기로 처리합니다. 이 미리보기는 별도 live region을 만들지 않으며 문서 스크롤·입력·초점을 잠그지 않습니다. `실시간 알림` surface가 접혀 있을 때는 벨·건수 header·짧은 peek만 마운트하며, 상세 group과 `AppToast` DOM은 사용자가 펼친 동안에만 마운트합니다.

Pydoll 예약 actor는 내부 진행 callback을 항상 감싸 `target_rechecked`, `seat_selected`,
`reservation_requested`의 시각과 click 사실을 자체 누적합니다. 내부 `BrowserSourceUnavailable`이 발생해도
검증된 `error.stage`를 바깥 `reserve_once`로 덮어쓰지 않으며, terminal은 이미 발행한 진행 event와
모순되지 않아야 합니다. 재사용한 인증 lease는 예약 driver에 들어가기 전에 공식 session probe를 반드시
통과합니다. 명확한 로그아웃이거나 source 불가로 판정할 수 없으면 기존 session을 먼저 닫고 fresh login을
정확히 한 번만 시도합니다. 새 인증도 확인되지 않으면 예약 control을 누르기 전에 중단하고 원래 source stage를
보존하며, 보호·rate-limit·취소에는 이 복구를 적용하지 않습니다. 예약 동작이 시작된 뒤 transient
`/ticket/login` terminal과 공식 확인은 같은 인증 판정 정책을 사용하되, 공식 양성 응답이나 정확한 인증 header
어느 쪽도 양성이 아니면 예약 버튼을 새로 누르지 않습니다. 객실 등급 또는 예약 click 뒤 결과가 불명확하면
비공개 상관 근거를 제한적으로 수집한 뒤 session을 폐기하고, fresh login 뒤 bounded 읽기 전용 확인만 이어갑니다.
공식 확인도 상세·발권·예약 목록의 정확한 양성 또는 완전한 부재 근거가 없으면 typed source 오류를 일반
`INCONCLUSIVE`로 삼키지 않으며, 보호·호출 제한은 즉시 전파합니다. 공식 비인증 응답과 header 부재가 함께
확인된 경우만 인증 필요로 닫습니다. main과 sidecar의 예약·공식 확인 로그는 호출별 임시 UUIDv4
`request_id`만 공유하며 사용자·여정·영속 attempt 식별자를 이 값으로 재사용하지 않습니다. body·header
validation이 실패해도 bearer 인증을 먼저 판정해 비인증 요청은 `401/unauthorized`로 닫고, 인증된 잘못된
요청만 `422/request_validation`으로 기록합니다.

공식 확인의 `INCONCLUSIVE`에는 결과 정책과 분리된 closed `confirmation_diagnostic_code`가 붙습니다.
`official_read_unavailable`은 transport·공식 source 읽기 미완료, `credential_context_mismatch`는 시도와 확인의
계정 generation 불일치, `official_record_ambiguous`는 중복·과거 결제 기록처럼 하나의 시도에 귀속할 수 없는
공식 행, `official_evidence_insufficient`는 목록은 읽었지만 로딩·필수 marker·식별 근거가 부족한 경우입니다.
`unspecified`는 배포 전 이력과 알 수 없는 미래 코드의 호환 sink로만 사용합니다. 이 진단은 자동 재시도,
결제 가능성, `NOT_FOUND` 판정을 바꾸지 않습니다. main worker는 attempt ID, provider, purpose, outcome, diagnostic,
source, 재확인 회차와 `initial_confirmation|worker_reconciliation` phase를 기록합니다. sidecar는 같은 임시
`request_id`에 KORAIL의 `official_read|evidence_normalization` phase와 안전한 `stage`, 또는 SRT의
`reservation_list` phase와 닫힌 `transport|provider_library|response_validation` failure stage를 연결합니다.
두 경계 모두 예외 문자열·DOM·URL·응답 본문을 기록하지 않습니다.
마이그레이션 `0036_confirmation_diagnostic`은 기존 `INCONCLUSIVE` 행을 `unspecified`로 보정하고 새 진단
컬럼의 허용값과 `INCONCLUSIVE` 전용 제약을 추가합니다. rolling 배포 중 구버전 writer를 허용하기 위해 컬럼은
nullable이며, 읽기 경계는 `INCONCLUSIVE`의 빈 값을 `unspecified`로 정규화합니다.

Pydoll이 direct navigation에서 `LOAD_EVENT_FIRED`를 제한 시간 안에 받지 못했더라도 현재 DOM은 이미 결과 화면일 수 있습니다. 이 경우 sidecar는 페이지를 즉시 실패로 버리지 않고 기존 보호 화면 검사, 결과 존재 확인, 정확 열차·좌석 검증을 그대로 통과한 경우에만 예약 흐름을 이어갑니다.

iOS·iPadOS 16.4 이상은 홈 화면에 설치한 Web App에서 표준 Web Push를 지원합니다. 권한 요청은 사용자 행동 안에서 즉시 실행해야 하므로 공개키 조회나 service worker 대기보다 먼저 수행합니다. Apple의 banner·Focus·Time Sensitive 표시와 Android의 heads-up 채널 등급은 PWA가 선택할 수 없으며, 앱 사용 중 확실한 표시는 위 foreground 미리보기가 담당합니다.

### 제한적인 예매 시도

이 기능은 운영사별 설정, 로그인 확인, 작업별 선택이 모두 갖춰진 경우에만 실행됩니다.

- 같은 좌석 가용 상태가 이어지는 동안 최대 한 번만 시도합니다.
- 결과가 불확실하면 같은 요청을 즉시 자동 반복하지 않습니다. read-only reconciliation에서 대상 부재가 연속 두 번 확인되면 `confirmed_absent`로 닫고, 그 확인보다 새로운 공식 `AVAILABLE`·`LIMITED` 관측이 생긴 경우에만 별도 복구 episode를 한 번 허용합니다. 이 해소 상태는 수동 공식 확인 필요 상태가 아니며 오래된 terminal 작업을 live 목록에 붙잡지 않습니다. 그 복구 결과가 다시 불명확해도 연쇄 재시도하지 않습니다. 최신 attempt가 이 복구 episode 자체를 소비한 뒤 다시 `confirmed_absent`가 되면 REST와 reconciliation SSE는 raw episode key 대신 닫힌 `automatic_reservation_retry_fence_reason=confirmed_absent_recovery_consumed`만 공개해 추가 자동 예매 차단 근거를 표시합니다.
- 미해소 `UNKNOWN`과 정확한 결제 완료 근거의 fence는 후보별이 아니라 watch 전체의 모든 attempt를 대상으로 계산합니다. 한 후보에 active 미해소 `UNKNOWN`이 있으면 다른 후보의 더 늦은 시도나 새 공식 가용 관측도 우회 예약을 열지 못하고, 정확한 결제 완료 근거가 하나라도 있으면 모든 후속 예약을 막습니다. 원본이 `CONFIRMED_ABSENT`로 해소되면 이 watch-global fence도 끝나므로 다른 후보 B의 fresh 가용성은 정상 최초 episode를 열 수 있고, 원본 A 자체만 confirmed-absent 복구 episode를 한 번 사용합니다. 수동 복구는 유일한 원본 attempt를 가리키는 child lineage로 한 번만 소비하며, 그 child가 다시 `UNKNOWN`이 되어도 같은 예외를 재귀 적용하지 않습니다.
- `UNKNOWN`의 공식 확인이 계속 `INCONCLUSIVE`이면 최초 확인과 별도로 최대 6회까지 30초, 30초, 30초, 5분, 15분, 60분 간격으로 확인합니다. 세 번째 재확인부터는 자동 확인을 계속하면서도 사용자가 공식 예약 내역을 직접 확인해 제한적인 1회 재개를 승인할 수 있습니다. 여섯 번째까지 결론이 없거나 마지막 한 번만 `NOT_FOUND`인 경우는 `exhausted_unresolved`로 닫아 더 이상 무한 재확인하지 않습니다. 단 공식 페이지에 도달조차 못한 `official_read_unavailable`은 이 횟수를 소비하지 않습니다. 인증된 session이 없는 순간의 확인은 운영사에게 아무것도 묻지 못한 상태이므로, 살아 있는 예약을 근거 없이 미해결로 닫지 않습니다. 이 상태는 불명확한 예약 결과가 session을 폐기한 직후에 자주 발생합니다. 횟수를 아끼는 대신 다음 확인은 `UNKNOWN`과 결제 대기 모두 시도 시작 뒤 경과 시간만큼(최소 30초, 최대 15분) 미루며, 횟수 간격표가 더 길면 그 값을, 결제기한이 더 이르면 기한을 씁니다. 그래서 읽기 불가가 이어져도 같은 공식 목록 읽기를 관측 주기마다 즉시 반복하지 않습니다. 즉시 확인은 아직 한 번도 재확인하지 않은(`last_reconciled_at` 없음) 시도에만 적용합니다.
- 인증 필요·운영사 보호 신호는 예약 명령 경계를 기준으로 분리합니다. 영속된 `reservation_requested` 전에 끝난 시도만 `AUTH_REQUIRED`·`PROVIDER_BLOCKED`와 재인증 뒤 `auth:` 예약 episode를 가질 수 있습니다. 그 단계 뒤의 terminal 또는 최초 공식 확인에서 같은 신호가 나오면 명령 결과를 `UNKNOWN`으로 보존하고 계정·watch만 `auth_required`로 멈추며, 같은 credential generation을 다시 인증해도 새 예약 없이 read-only reconciliation만 재개합니다. 단, 같은 최초 확인에서 provider별 exact `CONFIRMED_PAYMENT_REQUIRED`·`CONFIRMED_PAID` 양성 근거를 얻었다면 그 근거가 terminal의 인증·보호 신호보다 우선합니다. 재확인 중의 인증·보호 신호는 6회 evidence 횟수를 소비하지 않고 기존 수동 승인 marker를 지우며, 새 generation은 과거 시도의 예약 상태를 자동으로 이어서 판단하지 않습니다. legacy `AUTH_REQUIRED`·`PROVIDER_BLOCKED` 행도 `reservation_requested`가 남아 있으면 재인증 시 `UNKNOWN`으로 정규화하고 예약 claim을 허용하지 않습니다. 인증·보호 근거는 해당 provider와 credential generation의 계정 행에 먼저 적용합니다. 외부 I/O 중 watch 삭제가 이긴 경합에서는 존재하지 않는 watch 전이·outbox를 만들지 않지만 계정 강등만 커밋해 provider-global 호출 gate가 삭제된 aggregate와 함께 사라지지 않게 합니다.
- `NOT_AVAILABLE` 뒤에는 확정적인 판매 불가 관측과 그 이후의 새 행동 가능 관측이 모두 있어야 다음 가용성 에피소드를 엽니다. 연속 행동 가능 관측만으로 즉시 재시도하지 않습니다.
- adapter가 정상 반환한 `FAILED`는 예약 명령 전달 전 종료가 확인된 결과이므로 공식 예약 내역 수동 확인을 요구하지 않습니다. 반대로 KORAIL·SRT 외부 호출 경계를 탈출한 timeout·transport·5xx·응답 검증 예외는 명령 전달 여부를 증명할 수 없으므로 `UNKNOWN`으로 보존해 공식 확인과 재조정으로 보냅니다. KORAIL은 예약 click 사실이나 `reservation_requested` 시각 중 하나만 남은 부분 증거도 전달 가능성으로 간주해 `UNKNOWN`으로 잠급니다. `0040_legacy_failed_unknown`은 이 구분을 영속하기 전 외부 provider가 남긴 `FAILED/PROVIDER_UNAVAILABLE` 중 확인·재조정 근거가 없는 완료 행을 배포 시 한 번 `UNKNOWN`으로 보수 정규화하고 즉시 읽기 전용 재확인을 예약합니다. 이 데이터 fence는 downgrade로 되돌리지 않으며, 구버전으로 복귀해야 하면 업그레이드 전 검증 백업을 복원합니다. 보호 응답과 공식 부재가 두 번 확인되지 않은 `UNKNOWN`은 자동으로 새 시도를 열지 않고 공식 예약 내역 확인 또는 계정·운영 상태 확인을 안내합니다.
- 공식 확인에서 미결제 보류 종료가 확정되면 좌석 감시는 재개하고 작업 전체의 자동 예매는 사용자 승인까지
  멈춥니다. 예약 목록의 대상 부재와 결제기한 경과에 같은 정책을 적용합니다. 다른 후보에 새 좌석이 나오거나
  같은 좌석이 매진 뒤 다시 열려도 승인 전에는 예매하지 않습니다. 이전 정책이 발행한 자동 재예매 키도 실행 단계에서
  차단합니다. 결제보류 종료 이벤트는 이벤트 종류와 `status`로 감시 재개를, `automatic_reservation_retry=false`로
  자동 예매 중단을 각각 나타냅니다. 보류별 `manual_rearm_revision`을 확인 요청과 대조해 이미 다른 보류로
  바뀐 작업에 오래된 대화상자의 승인이 적용되지 않게 합니다.
- 미래 결제기한이 있는 `PAYMENT_REQUIRED`는 최초 공식 확인과 별도로 기한 전 후속 read-only reconciliation을 최대 6회 실행합니다. 첫 후속 확인은 즉시 실행하고, 완료된 후속 확인 횟수 기준 다음 간격은 30초, 30초, 2분, 3분, 5분이며 여섯 번째 뒤에는 추가 기한 전 확인을 예약하지 않습니다. 기한 경계에서는 기존 post-deadline final read를 별도로 한 번 수행할 수 있습니다. 기한 전 확인은 attempt 자신의 보류가 아직 끝나지 않았고(`post_deadline_reconciled_at` 없음) 자신의 결제기한도 지나지 않은 경우에만 선택합니다. 종료된 보류 뒤 재시작으로 새 attempt가 watch를 다시 `PAYMENT_REQUIRED`로 만들어도 이전 attempt는 watch의 새 기한을 근거로 다시 확인하지 않습니다. KORAIL 미결제 목록은 좌석을 주지 않으므로 결제기한이 기록된 attempt는 그 기한과 정확히 같은 보류만 결제보류로 확정하고, 기한이 다르거나 없는 보류는 같은 여정의 다른 예약으로 보고 `official_record_ambiguous`의 `INCONCLUSIVE`로 강등합니다. 인증 필요·운영사 보호 신호는 이 evidence 횟수를 소비하지 않고 계정 자동 호출을 멈추지만, 기존 결제기한·후보·공식 인계 CTA는 보존합니다. 동일 credential generation이 다시 인증된 뒤에만 결제 상태 읽기를 재개합니다. 정확한 `CONFIRMED_PAID` 양성 근거는 `PAYMENT_REQUIRED`를 `COMPLETED`로 해소합니다. 모든 `UNKNOWN` 공식 확인은 `unknown_result_follow_up`을 사용합니다. 예약 요청 뒤 영속되고 현재 승객 수와 정확히 일치하는 신뢰 가능한 비공개 `confirmation_correlation_seats`가 있는 경우에만 양성 결과를 허용합니다. 상관 좌석이 없으면 예약 상태 근거로 `NOT_FOUND`·`INCONCLUSIVE`만 수용하며 provider가 반환한 결제완료·결제보류는 공용 경계에서 `INCONCLUSIVE`로 강등합니다. KORAIL은 이 purpose에서 상관 좌석과 유일한 공식 발권 카드가 정확히 일치한 `CONFIRMED_PAID`만 허용하며, 좌석등급·호차·좌석을 제공하지 않는 미결제 목록으로 보류를 확정하지 않습니다. SRT는 provider가 반환한 공식 예약 결과에서 모든 승객의 정규화된 호차·좌석을 확보한 채 `UNKNOWN` fence로 이동한 경우에만, 공식 record의 여정·객실·인원·좌석 집합까지 유일하게 일치한 미결제 보류 또는 결제 완료를 허용합니다. `confirmation_correlation_seats`는 불확실한 동안 공개 REST·SSE·UI에 노출하거나 `reserved_seats`로 투영하지 않습니다. 단, SRT의 exact 공식 미결제 보류가 확인되면 그때 상관 좌석을 확정 `reserved_seats`로 승격하고 비공개 필드를 비웁니다. 결제 완료에서는 원래 attempt의 outcome·reason을 감사 근거로 보존하고, watch의 결제기한·공식 인계 URL·다음 관측을 지우며, 모든 나머지 후보를 종료합니다. active pre-reservation 상태인 `SCHEDULED`·`OFFICIAL_WAITLIST`·`SEAT_FOUND`·`RESERVING`은 먼저 `WATCHING`으로 정규화하고, 기존 `WATCHING`·`PAYMENT_REQUIRED`를 포함해 실제 `COMPLETED`로 전이한 경우에만 결제 완료 outbox를 attempt별로 한 번 생성합니다. provider I/O 동안 watch가 `PAUSED`·`AUTH_REQUIRED`·`COOLDOWN`으로 바뀐 보존 경합에서는 기존 watch 상태를 유지하되 exact paid 근거를 절대 fence로 남기고 결제·관측·재시도 상태와 모든 후보의 수동 승인 marker를 닫은 뒤 `confirmed_paid`의 `watch.reservation_reconciled`만 발행합니다. 이때 `watch.payment_completed`나 수동 확인 알림을 합성하지 않으며 비공개 상관 좌석은 REST·SSE·UI에 노출하지 않습니다. 해당 confirmation이 attempt에 투영된 뒤에는 바깥 watch 상태 전이가 아직 반영되지 않았어도 웹의 긴급 결제 카드·공식 결제 CTA·수동 재시도 안내를 숨깁니다. 부재·불명확 결과를 결제 완료로 추정하지 않습니다.
- `watch.payment_completed` SSE는 event type과 aggregate/watch/candidate identity, terminal, `payment_required | watching → completed`, exact `reason=confirmed_paid`, `automatic_reservation_retry=false`의 닫힌 필드만 검증하고 payload의 raw message를 UI 근거로 사용하지 않습니다. 같은 `watch:{id}` subject의 sticky 결제 안내나 `UNKNOWN` 수동 확인 안내를 timed 성공 알림으로 교체하며, event가 유실돼도 canonical 목록의 exact `CONFIRMED_PAID` 근거와 완료 edge가 같은 복구를 수행합니다. `watch.reservation_reconciled`의 다른 outcome이나 불완전한 후보 문맥만으로 완료 알림을 합성하지 않습니다. timed 완료 알림의 닫기는 dismissal ledger에 저장하지 않습니다.
- 사용자가 홈의 확인 대화상자에서 명시적으로 동의하면 `POST /watches/{watch_id}/reservation-rearm`이 종료된 결제보류 또는 반복해서 결론을 내지 못한 유일한 `UNKNOWN` 원본 시도와 승인 시각을 후보에 저장하고 즉시 일반 관측 작업만 예약합니다. `UNKNOWN`에서는 정확한 열차·운행일·출발시각·좌석등급의 예약이 공식 앱·홈페이지에 없음을 확인하는 필수 동의를 받습니다. 명령 자체는 운영사를 호출하거나 예약하지 않습니다. 승인 뒤 같은 원본 후보에서 더 늦게 생성된 운영사 공식 `AVAILABLE`·`LIMITED` 관측만 source attempt를 가리키는 별도 child episode를 열며, DB의 고유 episode fence가 provider 호출을 한 번으로 제한합니다. claim 시점에는 watch 전체의 미해소 `UNKNOWN`·정확한 결제 근거, 현재 계정 generation, source attempt와 confirmation 상태, 관측 출처·시각을 다시 확인하므로 다른 후보의 새 가용성도 fence를 우회하지 못하고 그 사이 결제보류·결제완료·인증 오류·공식 부재 확정으로 바뀌면 실행하지 않습니다. 매진·입석·불확실 관측은 승인을 소비하지 않고, 진행 중 예약·미종료 보류·출발 경과·미인증 계정과 수동 child가 만든 두 번째 `UNKNOWN`의 연쇄 재개는 거절합니다.
- 좌석 관측이 출발 전에 시작됐더라도 느린 공식 응답이 돌아오는 동안 실제·추정·예정 출발시각을 지날 수 있습니다. provider 예약 attempt를 claim하기 직전의 잠긴 watch·candidate 경계에서 현재 시각과 최신 출발 근거를 다시 검사하고, 그 검사 시점에 이미 출발한 후보는 attempt를 만들거나 provider를 호출하지 않습니다.
- 예약 결과는 공식 예약 내역에서 다시 확인할 수 있도록 안내합니다.
- 결제 단계 전에 멈춥니다.

운영사가 결제기한을 제공하지 않은 `PAYMENT_REQUIRED`도 가짜 기한을 합성하지 않고 같은 최대 6회의 bounded
read-only reconciliation을 적용합니다. 과거 3회 한도에서 멈춘 기한 없는 행은 네 번째 확인부터 재개하며,
여섯 번째 뒤에는 추가 확인을 예약하지 않습니다. 미래 기한이 있는 행의 기한 전 확인과 post-deadline final
read 계약은 그대로 유지합니다.

예약 진단은 provider 내부 구현을 그대로 노출하지 않는 닫힌 projection입니다. DB attempt와 공개 REST의
`candidates[].latest_reservation_attempt`, SSE `watch.reservation_result`·`watch.reservation_reconciled`는
`result_reason_code`, `confirmation_outcome`, `confirmation_diagnostic_code`, `confirmation_observed_at`,
`reconciliation_attempt_count`, `reconciliation_resolution`, `next_reconcile_at`,
`manual_check_required`를 같은 의미로 전달합니다. REST는 여기에 서버가 판정한
`manual_rearm_reason`을 함께 전달하고, REST와 `watch.reservation_reconciled`는 confirmed-absent 복구
child까지 닫힌 경우에만 `automatic_reservation_retry_fence_reason`을 전달합니다. 마이그레이션
`0038_reconciliation_resolution`은 기존 확정 부재와 한도 소진 불명확 행을 두 resolution으로 분리하고,
과거 count 6의 단일 `NOT_FOUND`에 남아 있던 실행 불가능한 다음 확인 시각을 제거합니다. 첫 필드는 다음 값만
허용합니다.

`watch.reservation_reconciled`는 적용 후 attempt `outcome`과 서버가 판정한 `payment_actionable`, 유효
`payment_deadline`도 전달합니다. 결제 가능 여부는 outcome만 보지 않고 해당 후보가 결제 상태인지, 보류 종료
표식이 없는지, 알려진 기한이 지나지 않았는지를 함께 확인합니다. 기한이 제공되지 않은 공식 결제보류는 결제
안내를 유지하지만, 명시적으로 지난 최신 기한은 과거에 저장된 미래 기한보다 우선합니다. 같은 후보의 더 최신
attempt를 섞지 않도록 재확인 대상 attempt의 시작·종료 시각, 진행 단계, 확인된 좌석도 event 자체에 포함하며,
저장된 시각은 UTC offset이 있는 ISO 형식으로 정규화합니다. 웹은 이 exact context가 없는 과거 event에 다른
attempt의 단계나 좌석을 추정해 채우지 않습니다.

`reservation_pending`, `payment_hold_created`, `target_not_available`, `target_ambiguous`,
`seat_not_available`, `reservation_control_unavailable`, `seat_selection_lost`,
`delay_consent_required`, `existing_reservation_action_required`,
`provider_notice_action_required`, `authentication_required`, `provider_blocked`,
`provider_unavailable`, `provider_response_invalid`, `reservation_request_result_unknown`,
`reservation_failed`.

provider별 원시 reason·예외 문자열은 이 projection과 outbox payload에 저장하지 않습니다. sidecar 경계는
비밀값·응답 원문을 제거한 내부 진단을 서비스 로그에만 남기고, provider adapter가 위 코드로 정규화합니다.
예매 click 뒤 terminal이 닫힌 `source_unavailable:*`·`browser_error:*` 또는
`reservation_backend_error`이면 outcome과 수동 확인 fence는 `UNKNOWN`으로 유지하되 원인 코드는
`provider_unavailable`로 구분합니다. 그 밖의 click 뒤 결과 불명확은
`reservation_request_result_unknown`으로 남깁니다.
공식 안내창도 하나의 포괄적인 action code로 뭉개지 않고 지연 동의, 기존 예약 선택, 그 밖의 공식 안내 조치로
나눕니다. UI는 닫힌 코드를 사용자 행동 안내로 변환하며 알 수 없는 값은 결과 확인 필요로 fail-closed합니다.

`reservation_requested` 진행 단계는 provider control click의 반환만 증명하고 예약 성립을 증명하지 않습니다.
결제 필요와 결제 완료는 각각 읽기 전용 공식 확인의 `CONFIRMED_PAYMENT_REQUIRED`, `CONFIRMED_PAID` 양성
근거가 있을 때만 표시합니다. `INCONCLUSIVE`와 단일 `NOT_FOUND`는 예매 실패나 결제 실패로 투영하지 않습니다.
`UNKNOWN`은 최초 확인 뒤 최대 6회의 read-only reconciliation을 30초, 30초, 30초, 5분, 15분, 60분 간격으로
예약하며, `reconciliation_attempt_count`는 예매 명령 재실행 횟수가 아니라 완료된 후속 확인 횟수입니다.
여섯 번째 불명확 확인 뒤에는 `next_reconcile_at`을 비우고 수동 확인 fence를 유지합니다.

예약 시도 claim과 provider 결과 반영의 production dependency 조립은
`reservations/attempt_runtime.py`가 소유합니다. claim은 외부 호출 전에 durable no-retry fence를 만들고
호출자가 별도로 commit하며, 결과 반영은 provider 호출 뒤 새 transaction에서 account → watch → candidate →
attempt 잠금 순서를 유지합니다. runtime은 transition·outbox·예약 정책·clock·confirmation recorder를
조립하고 commit·rollback·refresh 또는 FastAPI 오류를 알지 못합니다. worker와 watch HTTP는 canonical
runtime을 직접 사용하고,
watch read model은 결과 정책을 `reservations/domain.py`에서 직접 읽습니다. HTTP의 이미 완료된 attempt와
transition 거절 409 변환은 route 경계에 남고, 중앙 `services.py` wrapper는 기존 외부 import와 호출 시점
monkeypatch 호환만 유지합니다.

예약 확인 결과를 watch·candidate·attempt 상태에 반영하는 production dependency 조립과 transport-free
호출은 `reservations/reconciliation_state_runtime.py`가 소유합니다. runtime은 transition·outbox·confirmation
recorder·UTC 변환을 호출 시점에 조립하고 caller-owned transaction을 commit·rollback·refresh하지 않습니다.
worker reconciliation은 현재 worker module-global을 factory override로 넘기는 thin callback을 주입하며,
provider I/O 뒤의 lock·fencing·commit은 기존 `reconciliation_application.py`가 계속 소유합니다. 중앙
`services.py`도 현재 module-global dependency를 runtime factory에 override하고 기존 application alias를
호출하므로 양쪽의 호출 시점 monkeypatch와 not-eligible 409 변환 계약을 유지합니다.

provider 공통 공식 host allowlist와 URL 판정은
`provider_registry/official_url_policy.py`가 canonical owner입니다. 중앙 `schemas.py`는 기존 import와
Pydantic validator 호환을 위해 같은 roots dict와 host 함수 객체만 exact alias로 노출합니다. confirmation의
credential-free HTTPS handoff 검증도 이 owner를 직접 사용하며 KORAIL·SRT·MOCK의 기존 root, apex·subdomain·
대소문자·trailing-dot 판정과 오류 문구를 바꾸지 않습니다.

provider 공통 예약 확인 계약은 `reservations/provider_confirmation/contracts.py`가 소유합니다.
`ReservationConfirmationOutcome`·`ReservationConfirmationTarget`·`ReservationConfirmationResult`·read-only
`ReservationConfirmationAdapter`가 같은 owner에 있고, watch persistence·예약/reconciliation 정책과
KORAIL/SRT consumer가 이를 직접 사용합니다. top-level `reservation_confirmation.py`는 목적·persisted 좌석을
포함한 여섯 semantic 심볼과 handoff validator의 exact alias, 기존 wildcard로 보이던 dependency attribute를 포함한 공개 표면만
호환합니다. 이 facade는 import-only 경계이므로 attribute 재할당을 canonical Result의 dependency injection으로
전달하지 않으며, 공식 URL 검증은 계속 fail-closed입니다. legacy class·enum pickle 경로는 same-name alias로
복원됩니다. canonical 계약과 KORAIL/SRT owner를 단독 import해도 중앙 `schemas.py`를 로딩하지 않습니다.
여섯 enum member의 이름·값·순서와 SQLAlchemy non-native 대문자 이름 저장, 기존 enum type name도 이동 전과
같습니다.

KORAIL의 읽기 전용 예약 근거 정규화는
`reservations/provider_confirmation/korail.py`가 canonical owner입니다. 같은 인증 세션의 상세 화면을
먼저 사용하고, 상세 화면만으로 확정하지 못한 경우에만 공식 예약 목록의 유일한 identity 일치·부재 근거를
받습니다. 보호 응답, 인증 필요, credential generation 불일치, 결제 대기 확정, 검증된 공식 목록 부재,
불충분한 근거 순으로 fail-closed 분기를 적용하며 결제·취소·추가 예약 동작은 수행하지 않습니다. 상세 snapshot의
일반 오류도 즉시 끝내지 않고 인증된 예약 목록 fallback을 계속 읽으며, 정확한 유일 보류나 완전한 목록 부재가
확인되면 각각 결제 필요·대상 없음으로 닫습니다. 도착시각처럼 exact identity에 필요한 target 값이 없으면 완전한
목록에서도 부재로 승격하지 않습니다. Pydoll
browser·confirmation reader와 sidecar HTTP는 이 owner를 직접 사용하고, top-level
`korail_reservation_confirmation.py`는 발권 목록 source를 포함한 8개 공개 심볼의 exact alias facade만 유지합니다. KORAIL이 아닌
target은 먼저 거절하며, 같은 탭 상세 화면의 단순 부재나 완료되지 않은 목록 조회는 공식 부재 근거로 승격하지
않고 `INCONCLUSIVE`로 닫습니다.

KORAIL은 `payment_follow_up`과 모든 `unknown_result_follow_up`에서 동일 credential generation의
`/ticket/myticket/list`를 읽고, 최초 비-`UNKNOWN` 예약 확인에서는 이 목록을 호출하지 않습니다. 서비스일·
열차번호·출도착역 순서·출도착시각·객실등급·승객 수 1명이 일치하는 정상 발권 카드를 찾습니다.
`payment_follow_up`은 확정 결제보류에 저장한 단일 `reserved_seats`와, `unknown_result_follow_up`은
`reservation_requested` 뒤 브라우저 보존 상태에서 여정·객실·호차·좌석을 다시 검증해 별도로 저장한 단일
`confirmation_correlation_seats`와 정확히 일치하는 유일 카드만 `CONFIRMED_PAID`로 인정합니다. KORAIL 미결제
예약 목록은 좌석등급·호차·좌석을 제공하지 않으므로 `unknown_result_follow_up`의 exact 상관 검사를 통과하거나
확정 보류로 승격할 수 없습니다. 상관 좌석은 확인용 비공개 근거이지 예약 성공이나 좌석 확보를 뜻하지 않으며
불확실한 동안 공개 REST·SSE·UI에 노출하거나 예약 좌석으로 투영하지 않습니다.
상관 좌석을 확보하지 못한 기존 `UNKNOWN` attempt는 과거의 동일 여정 승차권과 현재 attempt를 구분할 근거가
없으므로, 유일한 발권 카드와 미결제 목록의 대상 부재가 함께 보여도 결제 완료로 승격하지 않고
`INCONCLUSIVE`로 닫습니다. exact pending row가 남아 있더라도 KORAIL의 `unknown_result_follow_up`에서는 좌석
상관을 검증할 수 없어 결제 필요로 승격하지 않습니다. purpose enum은 provider-neutral 계약이며 모든
`UNKNOWN`에 사용합니다. 상관 좌석이 없으면 읽기 전용 음성 판정만 허용하고 양성 결과는 공용 경계에서도
`INCONCLUSIVE`로 강등합니다. SRT는 단발 예약 결과가 반환한 모든 승객의 정규화된 호차·좌석이 `UNKNOWN` fence에
비공개로 보존된 경우에만 양성 분기를 엽니다. 이후 공식 record가 같은 여정·객실·인원·좌석 집합과 유일하게
일치하면 paid는 완료로, 사용 가능한 unpaid는 결제 필요로 확정합니다. unpaid 확정 시에만 상관 좌석을 공개
가능한 `reserved_seats`로 승격하고 비공개 필드를 비웁니다. 좌석 상관을 만들지 못한 일반 SRT `UNKNOWN`과
미래 provider도 같은 purpose로 읽되 `NOT_FOUND`·`INCONCLUSIVE`만 예약 상태 근거로 수용하고 양성 결과는
fail-closed 방식으로 거절합니다. 마이그레이션
`0039_confirmation_corr_seats`는 이 비공개 상관값을 `reservation_attempts`의 기본 빈 JSON 배열로 추가하며,
공개 read model이나 event 계약에는 필드를 추가하지 않습니다.

일반 승차권 수는 공식 카드의 `.my-ticket__trn-ticket-ticket-num .data`에서 읽고, 단체 카드는
`.tck_group-count`의 `명`·`매`·`석` 표기를 보조로 사용합니다. `.tit_wrap .gift` 또는 받은 승차권 표시는
다른 사용자가 전달한 승차권으로 분류해 결제 근거에서 제외합니다. 반환완료·운행중지·전송 승차권,
중복·malformed 카드, 빈 목록·로딩·경로 불일치·인증/보호 응답은 결제 완료로 승격하지 않습니다. 브라우저
경계는 카드 본문 대신 제한된 구조 필드와 상태 boolean만 전달하며 승차권번호·PNR·QR을 snapshot·결과·로그에
포함하지 않습니다. `/ticket/mypage/ticketinfo/history`는 결제수단별 발권·반환 거래 이력이므로 현재 유효
승차권의 결제완료 판정에는 사용하지 않습니다. 발권 목록의 부재만으로 결제 실패나 취소를 단정하지 않습니다.

KORAIL browser sidecar의 credential·login verification·session state·단발 예약·예약 확인 wire 계약은
`korail_sidecar/contracts.py`가 canonical owner입니다. Literal 계약 5개와 `extra="forbid"` Pydantic 모델
8개를 sidecar HTTP, KORAIL browser seat source와 provider login verification이 직접 사용합니다. top-level
`korail_reservation_contract.py`는 기존 13개 의미 심볼과 wildcard import로 노출되던 dependency attribute를
같은 객체로 유지하는 exact alias facade입니다. 이 facade는 기존 import 호환 경계이며 속성 재할당을 runtime
dependency injection으로 전달하지 않습니다. `SecretStr` redaction, aware datetime, 서로 다른 역·시각,
confirmation handoff shape와 예약 진행 순서 validator는 이동 전과 같습니다.

KORAIL browser source의 login verify·prewarm credential request와 결과 순수 정책은
`provider_adapters/korail_browser_auth_policy.py`가 소유합니다. provider credential을 method·identifier·password·
문자열 generation을 가진 sidecar request로 만들면서 identifier와 password를 `SecretStr` 경계에 넣고, 검증된
wire 결과와 code-owned invalid/blocked/failed 분류를 provider-neutral login outcome으로 투영합니다. 실제
verify/prewarm transport await, request/transport `ValueError`·Pydantic validation 분류와 호출 시점
`_AdapterFailure` protection/rate 판정은 top-level `KorailBrowserSeatSource` wrapper에 남습니다. request builder는
기존 transport `try` 안에서, 성공 projection은 그 밖에서 호출하며 disabled 상태에서는 credential을 읽지 않습니다.
7줄 session-state passthrough/fallback은 별도 순수 정책이 없어 source에 유지합니다.

KORAIL browser source가 시간표·관측·호환 overlay 조회의 시작 시각을 고르는 순수 KST 시간창 정책은
`provider_adapters/korail_browser_window_policy.py`가 소유합니다. 미래 service date는 요청 시각과 무관하게
00:00부터, 오늘은 요청 시작과 현재 KST 정각 중 늦은 시각부터 조회하며, 과거 날짜·이미 끝난 창은 조회하지
않습니다. 시작과 종료가 같은 경계 시각은 기존처럼 포함합니다. top-level
`KorailBrowserSeatSource._browser_departure_from`은 기존 method 경로를 유지한 채 호출 시점의 clock과 KST
timezone을 순수 owner에 주입하는 호환 wrapper입니다. 따라서 관측 policy의 picker late-dispatch, overlay의
조회 불가 reason을 위한 별도 두 번째 clock 읽기, transport·cache·cooldown 책임은 source에 그대로 남습니다.

KORAIL browser source의 좌석 관측 조회·성공 결과 순수 정책은
`provider_adapters/korail_browser_observation_policy.py`가 소유합니다. KORAIL·1명·일반실/특실 요청만
허용하고, 출발 시각을 KST service date와 정각 window로 바꾼 뒤 호출 시점에 주입된 picker가 선택한 시각부터
23:59:59까지 한 번 조회하도록 wire request를 만듭니다. 성공 결과는 정규화한 열차 번호와 KST 초 단위 출발
시각이 처음으로 정확히 일치하는 snapshot만 좌석 등급별 상태·관측 시각·최대 30초 freshness·지연 정보로
투영합니다. I/O·singleflight·cooldown·검색 예외 분류·실패 관측의 UTC clock은 계속 top-level
`KorailBrowserSeatSource.observe` wrapper가 맡으며, 현재 picker·검색·normalizer를 호출 시점에 해석합니다.

KORAIL browser source의 단발 예약 입력·결과 순수 정책은
`provider_adapters/korail_browser_reservation_policy.py`가 소유합니다. KORAIL·도착 시각·1명·지원 좌석 등급을
확인한 뒤 주입된 열차 번호 normalizer와 KST service date로 wire request를 만들고, credential은 `SecretStr`로
경계화합니다. sidecar failure와 payment/auth/manual action/provider block/unavailable/post-click 결과 및 실제
진행 시각을 provider-neutral `ReservationResult`로 투영하지만 I/O·재시도·cooldown·로그·결제는 수행하지
않습니다. top-level `KorailBrowserSeatSource.reserve_once`는 현재 transport와 module-global normalizer·failure
type을 호출 시점에 해석하는 호환 wrapper로 남습니다. 이 late-dispatch 계약 때문에 source class를 단순 alias
facade로 바꾸지 않고, 독립 정책을 먼저 추출합니다.

KORAIL Pydoll 예약 팝업의 닫힌 분류는
`korail_sidecar/pydoll/reservation_dialog_policy.py`가 소유합니다. 공식 `role=dialog` 안의 유일한 제목·본문과
visible control label을 메모리에서만 정규화하며, 예약 callback의 `이용안내/확인`과 예약 결과의
`안내메세지/확인`이라는 공식 단일 안내 구조만 각 유형에서 최대 한 번 닫을 수 있습니다. 닫은 뒤에는 같은
예약 action을 다시 보내지 않고 fresh snapshot의 exact 결제 상세를 다시 판정합니다. 운영자가 별도
`KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED=true`로 공식 예약 안내의 자동 처리를 명시적으로 허용한 경우에는
공식 구조의 단일 `확인`을 한 번 닫고, 예매 control click 뒤 나타난 정확한 `이용안내`·`지연승낙 안내`와
유일한 `네/아니오` control 중 `네`만 유형별 한 번 누릅니다.
기존 예약 경계의 `예약내역확인/다른여정예약`, 다중·추가 control·구조 또는 문구가 달라진 dialog는 어떤
버튼도 누르지 않고 manual-action 결과와 읽기 전용 공식 예약 목록 확인으로 넘깁니다. 로그에는
원문 제목·본문·URL 대신 phase·닫힌 kind·control shape·dialog count·action enum만 기록합니다.

KORAIL browser sidecar의 process-local HTTP client는 `korail_sidecar/client.py`가 canonical owner입니다. 정확한
내부 origin 또는 test fixture origin만 허용하고 redirect·proxy 환경 상속을 끈 채 search·login·session·예약·
예약 확인 wire 응답을 검증합니다. credential의 `SecretStr`는 login·reserve 요청을 전송하는 wire 경계에서만
원문으로 변환하고 429와 403/423을 각각 rate-limit·보호 근거로 정규화합니다. 단, session-state의 모든 non-200은
기존과 같이 일반 source failure로 닫습니다. `korail_browser_seat_source.py`는 transport protocol·HTTP client·
내부 failure를 같은 canonical 객체의 alias로 유지하며 source 생성 시점의 module-global transport 교체 seam도
보존합니다.

top-level `korail_browser_adapter_service.py`는 추가 이동 대상이 아니라 KORAIL sidecar의 배포 composition
root입니다. Docker Uvicorn target인 이 모듈은 import-time file logging과 비밀값 정제 package console logging,
호출 시점의 canonical HTTP/runtime
dependency 조립, 전역 `app` 생성만 맡습니다. route·lifespan·내부 bearer·redaction·DTO는
`korail_sidecar/http.py`, engine 설정·browser factory·readiness는 `korail_sidecar/runtime.py`가 소유합니다.
로컬 함수는 `create_adapter_app` 하나이고 class·async 함수·route decorator가 없으며, `app = create_adapter_app()`과
Docker CMD를 경계 테스트로 고정합니다. 이 경로를 다시 facade와 새 owner로 나누면 배포 import와 호출 시점
monkeypatch seam만 중복되므로 top-level composition root로 유지합니다.

KORAIL browser 검색의 transport-neutral 요청·열차 snapshot·결과·오류·client protocol은
`korail_sidecar/browser_contracts.py`, HTTP·DOM text와 HTTP replay 응답의 보호 판정은
`korail_sidecar/browser_protection.py`가 canonical owner입니다. 정기점검·서비스 중단 페이지의 고신뢰 판정과
내부 typed 오류는 `korail_sidecar/browser_service_availability.py`가 별도로 소유합니다. 공식 HTTPS KORAIL
host의 `rejectservice_job.html` basename은 단독 근거로, 공식 페이지의 `서비스 일시중지`와 `승차권 예약 및
발매서비스` 문구는 결과 행이 없을 때만 묶음 근거로 인정합니다. 점검 종료시각 문구는 파싱하지 않으며,
Playwright·Pydoll·HTTP replay가 같은 순수 판정을 사용합니다. 외부 좌석 provenance와 cooldown cause는 기존
`source_unavailable`을 유지하고 내부에서 `maintenance_page`, `service_outage_page`,
`business_server_error`를 구분합니다. 마지막 분류는 Pydoll의 실제 공식 검색 XHR·Fetch에서 확인한
HTTP 500~599이며 페이지 본문만으로 만드는 점검 판정과 구분합니다. `pydoll/network_evidence.py`는
공식 HTTPS host와 business 경로·resource·정수 상태 코드를 검증해 상태와 닫힌 종류만 보존합니다.
네트워크 응답의 URL·본문·인증값은 snapshot이나 로그에 싣지 않고, 이미지·폰트·외부 분석 요청의
오류는 제외합니다. page safety는 호출 제한·보호·명시적 점검을 먼저 검사한 뒤 이 근거가 있으면 일부
결과가 남아 있어도 검색을 중단합니다. 기존 callback의 상태 정규화도 이 owner로 이동하며 facade는
수집 위임만 유지합니다.
HTTP 200으로 반환된 조회 보호 오류는 `pydoll/search_response_protection.py`가 보완합니다. 단회 검색이
시작된 뒤 공식 HTTPS host의 XHR·Fetch만 최대 64건 관측하며, 한 snapshot에서 최대 4건·본문당 256KiB·
읽기당 2초로 제한합니다. 미완료 응답은 뒤로 보내 완결된 업무 응답을 가리지 않게 하며, 최상위 JSON
`errCode`가 정확히 `macro_err1`일 때만 코드 소유의 보호 근거를 반환합니다. 일반 설정 JSON의 NetFunnel
문자열이나 HTML의 자유 텍스트는 이 근거가 아닙니다. 본문·주소·requestId는 메모리에서만 처리하고
탭 교체·검색 초기화·예약·내역 조회·종료 경계에서 폐기합니다. 기존 typed 보호 오류와 공통 보호 대기를
사용하고 다른 경로로 재조회하지 않습니다.
검색 결과 대기가 끝날 때 `pydoll/search_response_diagnostic.py`는 같은 검색 세대의
공식 2xx XHR·Fetch 응답 후보 수, JSON 본문 판독 완료·판독 불가·미완료 수와 `/web_s/`
부분집합, 보호 양성 여부, 후보 64건 포화 여부, 반환 시점의 DOM 행 수를 닫힌 값으로
한 번 기록합니다. 검색 세대가 바뀌면 이전 대기의 수치를 새 검색에 붙이지 않고
`stale_generation`만 기록합니다. 이 진단은 검색 판정에 사용되지 않으며 `completed_json`은
정상 업무 성공이나 좌석 확인을 의미하지 않습니다. 후보 필터 밖 응답과 동적 JS 실행,
서버 내부 판정은 이 기록으로 확인할 수 없습니다.
탭 교체 후 지연 전달된 이전 탭의 `Network.responseReceived` 콜백은 lifecycle이 현재
탭 객체와 소유권을 대조해 버립니다. 이 검사는 새 탭의 응답이 이전 시도에 섞이지 않도록
관측 경계를 보완하며 공식 요청·결과 판정은 바꾸지 않습니다.
공식 업무 응답으로 연결되지 않은 DOM `CODE : -2000`은 Pydoll·Playwright 조회에서
`source_unavailable`로 닫아 잔존 열차 행을 사용하지 않습니다. 이 문구만으로 보호 판정이나
새 쿨다운을 확정하지 않습니다.
Playwright·Pydoll·sidecar·projection·query runtime consumer는 이 leaf owner들을 직접 사용합니다. Pydoll
page-safety도 이 leaf를 직접 참조하므로 top-level automation으로 역의존하지 않습니다. 보호 문구는 모든
browser 경로에서 같은 sanitized trigger로 닫고,
structured replay에서만 bare provider code와 기존 `이용 제한`·`미허가` 문맥을 추가로 인정합니다. replay의
primary business POST 403은 `http_403_business`로 기록하며 unknown legacy trigger는
`marker_abnormal_access`로 fail-closed 정규화합니다. 이에 따라 HTTP replay 보호 근거도 일반 source failure로
강등되지 않고 기존 provider-wide protection cooldown과 no-retry 경계를 사용합니다.

KORAIL browser adapter의 engine-neutral 검색 상태는 `korail_sidecar/search_coordinator.py`가 canonical
owner입니다. 동일 query singleflight·짧은 결과 cache, browser 전체 직렬 gate, rate-limit·보호의 전역
cooldown, 명시적 점검 페이지·실제 business 서버 오류의 기본 300초 전역 cooldown, 일반 source failure의 query별 30~300초 backoff와
취소 중 bounded drain·client close 순서를 한 aggregate로 소유합니다. 이 owner는 Playwright·Pydoll·DOM·HTTP를
모르고 `BrowserClient` protocol만 사용합니다.
백그라운드 좌석 관측의 전체 budget은 80초, 사용자 시간표 조회는 최대 580초이며 browser gate 대기를 포함합니다. 각 caller waiter와 실제 browser
작업을 분리해 추적하고, 마지막 waiter가 사라졌거나 deadline이 지난 queued 작업은 browser I/O 전에
폐기합니다. 이미 시작한 읽기 검색에는 sidecar 5초·main 1초 이내의 취소 정리 여유를 두어 정상적인 정리가
각 호출의 HTTP timeout보다 먼저 끝나게 합니다. 외부 browser 작업이 취소에 응답하지 않더라도 caller는 정해진
deadline에서 종료하되, 실제 작업은 기존 inflight owner와 shutdown drain이 terminal까지 계속 소유하고 deadline
뒤의 늦은 성공은 cache로 채택하지 않습니다. deadline·caller 취소는 provider 장애 근거가 아니므로 query
backoff나 provider-wide cooldown을 열지 않습니다.
전역 cooldown은 cache보다 먼저 판정하므로, 한 query에서 점검·보호 근거가 열린 뒤 다른 query의 이전 좌석
snapshot을 행동 가능한 상태로 다시 내보내지 않습니다.
실제 browser gate를 획득한 cache-miss 작업만 secret-free `provider_query_started`·`provider_query_completed`
lifecycle을 남깁니다. 보호 표면은 대기열 통과를 시도하지 않고 `provider_access_restricted`로 중단해 전역
cooldown을 엽니다. 점검 페이지와 실제 business 서버 오류는 `provider_unavailable`로 즉시 중단하며 이미 gate에 기다리던 다른 query도
실제 browser 호출 직전에 전역 cooldown을 다시 확인합니다. sidecar HTTP는 이 typed 오류에만 기존 호환 503
`source_unavailable` body와 bounded `Retry-After`를 함께 보냅니다. cache hit와 동일-query singleflight 참여자는
별도 INFO 시작 로그를 만들지 않습니다.
진행 상태 조회는 같은 query의 기존 작업을 읽으며 KORAIL 요청을 새로 시작하지 않습니다. 공식 접속 대기가
확인되면 상태와 앱에서 측정한 대기 시작 후 경과 시간을 화면에 표시합니다. 이 시간은 공식 화면이 제공하는
예상 대기 시간이나 순번이 아닙니다. 2026년 9월 23일 Oracle의 실제 공식 대기 화면을 180초 동안 21회
관측했을 때 순번·대기 인원·예상 시간·진행률 숫자는 없었습니다. 현재 계약에는 공식 수치 표시를 포함하지
않으며, 좌석 상태·시간표 결과와도 별도로 취급합니다. 대기열 token·쿠키·응답 원문은 진행 상태 응답이나
로그에 넣지 않습니다.
main query runtime이 만든 남은 deadline은 내부 `X-Rail-Timeout-Ms`로 sidecar에 전달하고 sidecar는 자체
590초 상한과 더 짧은 값을 사용합니다. 따라서 main gate에서 오래 기다린 요청이 sidecar에서 새 budget을
다시 얻지 않습니다. 이 헤더는 인증된 내부 읽기 요청에서만 제한된 양의 정수로 해석하며 로그에 원문을 남기지
않습니다.
두 engine과 sidecar HTTP·runtime·시간표 projection이 공유하는 공식 검색 form URL과 격리 fullstack fixture URL은
4줄 `korail_sidecar/browser_page_contracts.py`가 소유합니다.

#### KORAIL 인증·조회·예약의 공통 대기

`GET /api/v1/seat-status/status`는 검색과 같은 Redis 조회 대기와 좌석 상태 저장소를 확인합니다. 조회 대기가
좌석 전용 키에 없더라도 조회 진입 단계에 남아 있으면 `cooldown`과 남은 시간을 반환합니다. 저장소 판정이 불가능하면
`source_unavailable` 대기로 닫고, 여러 대기의 남은 시간이 같으면 보호 사유를 우선합니다. 상태 조회는
공식 로그인·검색을 실행하거나 대기 종료 시각을 갱신하지 않습니다. `ready`는 활성 대기가 없다는 뜻이며
현재 인증이나 좌석 조회 성공을 보장하지 않습니다.

응답의 `cooldown_scope`는 유효한 대기가 있을 때만 반환합니다. 1.5.32부터 로그인과 조회의 대기를 따로 저장하므로
조회 거절이나 조회 장애로 생긴 대기는 `seat_query`입니다. `shared`는 대기 저장소를 읽을 수 없어 로그인과 조회를 모두
미룰 때만 반환합니다. 1.5.34까지는 조회 대기도 `shared`로 반환해 화면에 로그인까지 막힌 것처럼 표시됐습니다. 남은 시간은
초 단위로 올림하며 여러 대기가 겹치면 가장 긴 대기 하나를 선택합니다. 범위로 최초 거절 단계나 계정 상태를
추정하지 않습니다.

1.5.36부터 브라우저가 별도 대기 지시 없는 조회 응답을 확인하고 앱이 대기 시간을 정한 경우에만
어댑터가 새로 기록한 대기의 만료 시각을 내부 응답에 포함합니다. API나 작업자는 좌석 대기와 같은 수명을 가진
임시 기록에 그 시각과 이번 대기를 구분하는 임의의 값을 보관합니다. 이전 버전의 대기, 호출 제한, 겹친 대기,
저장소 오류에는 이 값을 발급하지 않습니다. 로그인 대기와 거절 횟수는 별도 상태로 유지합니다.

상태 응답의 선택 필드 `reset_revision`은 코레일의 `seat_query` 대기 하나만 가리킵니다.
관리자 세션과 CSRF 검사를 거친 `POST /api/v1/seat-status/korail/reset-timer`는 요청 본문의 `revision`이
현재 값과 같아야 합니다. Redis가 좌석 대기의 사유와 만료 시각, 조회 대기의 만료 시각, 장애 유무를 한 번에
확인하고 일치하면 해당 두 대기만 끝냅니다. 어댑터는 다음 조회 전에 명시적인 종료 기록을 확인했을 때만
같은 앱 대기의 메모리 사본을 버립니다. 키가 없거나 저장소를 읽지 못한 경우에는 사본을 유지합니다.
성공은 204, 만료나 변경은 409, 저장소 확인 실패는 503입니다. 웹은 응답이 유실돼도 해제를 반복하지 않고
현재 상태를 다시 읽습니다. `ready`인 운영사만 수동 재조회 대상에 넣습니다.

KORAIL API와 작업자는 실제 조회 직전에 공통 대기와 좌석 대기를 다시 확인합니다.
같은 조회에 합류한 요청 수와 무관하게 조회를 수행한 작업이 실제 거절을 한 번만 기록합니다.
어댑터가 공유한 요청에서 첫 유효 응답은 보호 423 또는 호출 제한 429입니다. 나머지 합류 요청과
대기 중 생략한 요청은 `503 provider_cooldown`과 `Retry-After`를 돌려주며 새 거절로 세지 않습니다.
자동 로그인 확인을 시작하기 전에 API는 로그인 대기를 확인합니다. 로그인 대기가 있으면 어댑터를 호출하지 않습니다.
좌석 대기만 있으면 남은 시간을 `submission_hold_seconds`로 어댑터에 전달합니다. 어댑터는 로그인 상태를 읽고, 새 로그인이
필요하면 제출 직전에 이 값과 아직 Redis에 기록되지 않은 로컬 대기를 함께 확인합니다.

KORAIL 어댑터의 `run_prewarm`과 좌석 검색은 같은 브라우저 실행 슬롯을 사용합니다. 검색은
보호 판정을 기록한 후 슬롯을 반납합니다. 자동 로그인 확인은 슬롯을 얻은 후 로그인 대기를 다시
확인합니다. `guard_login_submission`은 좌석 대기를 로그인 폼을 열기 전과 제출 버튼을 누르기 직전에 확인하고, 대기 중이면
제출하지 않은 채 `provider_cooldown`으로 끝냅니다. 5초 제한은 슬롯을 얻는 단계에만 적용하며 이미 시작한 인증의
시간 제한과 구분합니다. 취소되거나 확인 중 예외가 발생해도 획득한 슬롯은 반납합니다.

v1.2.11의 `korail_sidecar/provider_cooldown.py`는 위 검색 전용 정책과 인증·예약 호출 사이의 공통
진입 판정을 소유합니다. production은 Redis를 사용하며, 명시적으로 주입하는 `MemoryProviderCooldown`은
테스트용입니다. Redis URL이 없으면 자동 메모리 대체로 공식 요청을 허용하지 않습니다. sidecar runtime은
대기 저장소를 한 번 만들어 공유 브라우저와 검색 coordinator에 주입합니다. Main API·worker는 같은 key를
기존 Redis client로 확인하고, 빌린 client의 종료 책임은 기존 owner에 남깁니다.

production sidecar의 `/readyz`는 브라우저 준비 상태뿐 아니라 공통 저장소를 매 요청 확인합니다.
정상 record의 장애·보호 대기는 준비 상태 200을 유지하고, 저장소 연결·ACL·인증 설정이나 record
오류는 no-store 503 `not_ready`로 닫습니다. 브라우저 준비 성공을 캐시했어도 저장소 검사는 생략하지
않으며 복구 후 다음 검사에서 다시 판정합니다. 설정 비밀값은 experimental-rail에서 필수이고
실험 프로필을 실행하지 않는 구성에서는 선택 항목입니다. 전역 Compose 필수 치환으로 기본 구성을 막지 않습니다.

고정 key `rail-waitlist:korail:provider-admission:v1`에는 계정 정보 없이 닫힌 이유·UTC 종료 시각·실제
로그인 5xx 횟수를 저장합니다. Lua는 Redis `TIME`으로 읽고 원자적으로 가장 늦은 종료 시각을 보존하며,
같은 시각에는 보호 이유를 우선합니다. 실제 로그인 5xx는 최대 세 단계 300→600→900초, 조회의 공식
서버 오류는 최소 300초입니다. 보호 응답은 `SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS`(기본·최소 60초)로 시작하되
KORAIL 공통 대기(로그인·조회·예약 공유)의 보호·레이트리밋 판정마다 6시간→12시간→24시간 상승 하한을
적용합니다. 로그인·조회·예약 진입점은 운영사 호출 한 건마다 `provider_call_id`를 각각 바인딩하므로 같은
호출에 도달하는 중복 판정은 최대 한 단계만 상승하고 이미 상승한 단계를 내리지 않으며, `provider_call_id`
dedupe로 더 긴 대기 시간만 병합합니다. 승격 단계는 고정 key `rail-waitlist:korail:protection-escalation:v1`(TTL 7일)에 영속돼 재시작을
견디고, 새 공식 인증 성공만 리셋합니다(조회 성공은 리셋하지 않습니다). 호출
제한은 `SEAT_STATUS_RATE_LIMIT_COOLDOWN_SECONDS`(기본 300초)를 적용하며 기존의 더 긴 대기를 줄이지
않습니다. 예전의 900초 하한은 사용하지 않습니다. 새 공식
인증 성공은 횟수와 승격 단계를 초기화하고 대기는 남깁니다. 조회 성공·계정 세대 변경은 둘 다 초기화하지 않습니다.
철도 계정 연결 해제(DELETE)는 admission 대기·승격 단계·제출 마커를 함께 삭제해 새 크리덴셜 등록이
이전 백오프에 막히지 않습니다(리셋 실패는 언링크를 되돌리지 않고 로그만 남깁니다).
실제 갱신 뒤 hash TTL은 1일이며 읽기는 갱신하지 않습니다.

실제 예열에서 `last_auth_status=authenticated` 상태의 계정이 `provider_blocked`를 받으면 session manager는
provider·credential generation·저장 auth revision을 기록하고 같은 쓰기로 저장 행의 상태를
`provider_blocked`로 강등합니다. 마지막 성공 인증 기록인 `last_authenticated_at`은 유지되고 강등은
`updated_at`을 회전시키지 않으므로 정지는 결려 있던 revision을 그대로 유지합니다. 같은 revision의 다음
로그인은 보호 backoff(1800초에서 시작해 반복마다 두 배, 최대 7200초)가 지난 뒤에만 제출합니다. 강등된
상태는 자동 예매 게이트를 닫으므로 그동안 새 예매는 배정되지 않고 좌석 관측은 인증 대기로 멈춥니다. 자동
재시도가 성공해 `authenticated`를 다시 쓰거나 새로운 저장 revision·계정 세대 또는 재사용 가능한 같은
세대의 공식 양성 session이 확인되면 이 중단을 벗어납니다. 공통 대기를 삭제하지 않습니다.
이 중단은 `rail_provider_accounts`의 halt 컬럼 쌍(정지된 credential generation과 중단 당시 revision의
micros)으로 저장되어 API 재시작을 견디며, 재시작 후 최초 예열은 정지를 복원해 첫 보호 backoff를 먼저
기다립니다. 정지는 저장된 행의 revision과 정확히 일치할 때만 유효하므로, 어떤 인증 쓰기든 `updated_at`을
회전시키면 정지가 자동 만료됩니다. 공식 양성 session이 정지를 해제할 때는 정지 제거와 watch 재개가
같은 트랜잭션에서 커밋되고, 계정 삭제 후 재등록은 새 행이므로 처음부터 무정지 상태입니다.

Main query와 sidecar는 cache 이전과 실행 gate 이후에 확인하고, 인증 actor는 auth lock 이후·세션 probe
실패 후 재인증 이전에 재확인합니다. 예약과 공식 내역 읽기도 실행 경계에서 확인합니다. 동시성은 기존
singleflight·cache·auth lock·replay owner가 유지하며 저장 I/O를 위해 별도의 긴 전역 잠금을 만들지
않습니다. `ProviderCooldownDeferred`는 실제 제출 실패·`BrowserSourceUnavailable`과 다른 계약입니다.
닫힌 세 이유와 1~86400초만 전파하며 저장 불가도 공식 호출 생략으로 닫습니다. 실제 제출 뒤 실패는
기존 제출 근거를 보존합니다. 인증값·DOM·로컬 시작 오류와 caller 취소는 실제 로그인 5xx 횟수로 세지 않습니다.

예약 execution의 이번 등록은 진행·클릭 근거 없이 생략됐을 때만
`reservations/admission_deferral_application.py`가 같은 계정 세대·작업·candidate·episode·최신 attempt를
정상 잠금 순서로 확인해 해당 `PENDING`을 되돌립니다. 기존 시도 이력은 남기고 candidate를 새 좌석
관측 경로로 돌려 대기 후 예전 좌석을 재사용하지 않습니다. 계정·작업·시도의 식별 정보가 바뀌거나 진행 근거가 있으면 UNKNOWN
fence를 보존합니다. 최초 확인 생략도 UNKNOWN을 유지하며 후속 reconciliation 생략은 횟수를 늘리거나
공식 내역 근거를 확정하지 않고 다음 확인 시각만 늦춥니다. 기존 UNKNOWN 4건은 이 경로의 해제 대상이 아닙니다.

Compose의 내부 `provider-state` 망은 Redis와 KORAIL adapter를 연결하고 PostgreSQL 망과 분리합니다.
`KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD`는 URL-safe 무작위 32바이트 이상 `.env` 비밀값이며,
Redis entrypoint는 매 시작마다 tmpfs에 hash ACL을 만들어 고정 key와 필요한 명령만 제한 계정에 허용합니다.
확인된 저장은 AOF 재시작에 보존됩니다. 저장 실패의 관측은 프로세스 내 최소 대기로 보존해 다음 접근 전에
최댓값으로 복구 저장하지만, 저장 확정 전 재시작은 이 미저장 관측을 잃을 수 있습니다. 저장소 검증 실패 시
다음 공식 호출을 생략하는 계약과 영속성의 한계를 구분합니다.

교차 호출 회귀와 격리 Redis의 실제 Lua·AOF·ACL 검증은 완료했으며 운영 데이터·공식 호출은 없었습니다.
Pydoll의 공통 대기 판정·공식 오류 기록은 검색 actor가 소유하고 browser 조립 파일은 위임합니다.
기존 공개 범위·모듈 경계 회귀와 오류 한 번 기록·후속 진입 생략 검증을 통과했습니다. 웹 검증과 고정
Ruff·format ratchet·strict mypy도 통과했습니다. 후속 전체 API 실행은 5,035건 통과·4건 skip이며
최종 readyz 코드 수정 전 수집한 범위입니다. 마지막 준비 상태 변경은 오류·복구 회귀 5건을 포함한
HTTP/core/runtime 46건으로 따로 검증했습니다.
최신 소스를 서버·로컬 사용 프로필 전체로 재빌드·강제 재생성해 양쪽 12개 서비스 health·일회성 작업
종료 0·실행 소스 30개 hash·화면 v1.2.11과 제한 Redis 계정을 확인했습니다. 로컬은 검증 후 전체
중지하고 서버만 12개 서비스를 운영합니다. 계정 세대와 기존 예약 차단은 보존합니다.
기존 일반 안내 허용 정책은 서버에서 정규화된 auto_action true로 적용하고 전체 재배포·실행 설정을
다시 확인했습니다. 정책 범위를 넓히거나 예약 차단을 해제한 변경은 없으며 실제 예약 안내 처리 검증은
미완료입니다. 서버 HTTP 500의 근본 원인과 실제 인증·좌석 조회·자동 예약 복구도 미완료입니다.
같은 서버 egress에 연결한 로컬 AMD64 비교도 일반 페이지 GET 뒤 외부 리소스 실패로
검색 전에 중단돼 CPU·egress·보호 처리의 인과를 판단할 수 없습니다.

Playwright direct-CDP client 조립점은 `korail_sidecar/playwright/client.py`가 canonical owner입니다. client는
loopback CDP browser lifecycle, 허용된 공식/test URL과 HTTP·표면 보호 판정을 소유합니다. 역·날짜·시간 form
navigation, submit 전 exact identity 확인과 취소 중에도 완료하는 CDP mouse release/detach는
`korail_sidecar/playwright/search_form.py`에 위임합니다. form owner는 host protocol로 기존 client 메서드를 다시
호출해 class/instance monkeypatch와 단계별 오류 이름을 보존하며 client를 역참조하지 않습니다. 검색 날짜
컨트롤은 정확한 `출발일 선택` 이름의 보이는 링크 또는 버튼이 하나일 때만 클릭하고, 복수·부재·비활성
상태에서는 제출 전에 실패합니다. 다른 조상 링크로 추정해 클릭하지 않습니다. 결과 row·좌석 column의
fail-closed snapshot 변환은
`korail_sidecar/playwright/result_reader.py`에 위임합니다. reader는 host protocol로 현재 인원·출발 입력과 좌석
helper만 받아 client를 역참조하지 않으며, client의 기존 `_read_result`·`_seat_boxes`·`_read_seat_status` 메서드는
직접 호출과 monkeypatch 호환을 위한 얇은 wrapper로 유지합니다. form의 기존 private 메서드 17개도 같은 이유로
client에 얇은 wrapper로 남습니다. Playwright import는 probe·실제 search 또는 `TYPE_CHECKING` 경계로 제한합니다.
production consumer는 coordinator·page contract·Playwright owner를 직접 사용하며 top-level
`korail_browser_automation.py`는 정의 0개의 import-only compatibility facade입니다. 기존 public 64개·private
4개, wildcard와 pickle global, `rail_waitlist.korail_browser_automation` logger 이름은 canonical 객체 그대로
보존됩니다.

검증된 KORAIL browser 검색 결과를 시간표·좌석 표시 계약으로 바꾸는 순수 projection은
`timetable_management/korail_browser_projection.py`가 canonical owner입니다. 열차번호 정규화, 좌석 등급별
action·공식 provenance·요금, 기존 시간표 항목 overlay와 `not_observed` 갱신, 공식 검색 결과의 시간 범위 투영을
소유합니다. Batch overlay는 모든 snapshot을 먼저 `정규화 열차번호 + KST 초 단위 출발 시각`으로 색인하고,
동일 identity가 중복되면 기존 dict 계약대로 마지막 snapshot을 사용합니다. 입력 item 순서는 유지하며 일치하지
않는 항목에만 `no_exact_match`를 적용하고 이미 관측된 좌석 근거는 덮지 않습니다. top-level browser source는
기존 module helper와 class static helper를 같은 canonical 함수의 alias로 유지하고, 이동 전 wildcard surface였던
검색 URL·browser snapshot·시간표 좌석 schema 6개도 같은 객체로 재노출합니다. primary timetable과 기존 item
overlay 모두 호출 시점의 정규화·좌석·item·not-observed projector seam을 보존하고, I/O·request·cooldown은
source/query runtime 경계에 남습니다.
KST picker의 시작 시각 결정은 `provider_adapters/korail_browser_window_policy.py`가 맡습니다. 호출 시점
clock·timezone 주입과 search request, transport, 오류 변환, cache·cooldown·singleflight는 이 projection
owner로 이동하지 않고 source에 남습니다.

KORAIL browser source의 API process 내부 query 조정은
`provider_adapters/korail_browser_query_runtime.py`가 canonical owner입니다. 동일 query key의 TTL cache·
singleflight, 서로 다른 query도 직렬화하는 provider gate, query-local 30~300초 backoff, 명시적인 provider
보호·rate-limit의 공유 cooldown, 명시적 KORAIL 점검의 별도 `korail-browser-outage` Redis hold, inflight identity
cleanup과 shutdown drain을 소유합니다. runtime은 transport를 생성하거나 닫지 않고 호출 시점에 source가 빌려
주는 search·clock·cooldown store·설정 getter만 사용합니다.
top-level source는 기존 `_search`, `_load`, `_open_cooldown`, public drain/deferred method를 thin wrapper로 유지하고
transport는 provider gate를 얻은 뒤 outage hold를 다시 조회합니다. 첫 typed 장애는 gate를 놓기 전에 Redis에
기록하므로 이미 기다리던 서로 다른 query도 sidecar를 추가 호출하지 않습니다. worker의 기존 preflight·관측 후
defer 경계는 이 hold가 끝날 때까지 오류 관측이나 예약 후보를 만들지 않습니다. legacy
`korail-browser/source_unavailable`은 계속 query-local 의미로 무시하고, 별도 outage key만 전역 중단 근거로
사용합니다. 이 provider-wide hold도 TTL cache보다 먼저 적용되어 장애 인지 전에 저장한 가용 좌석을 재사용하지
않습니다. private state type 3개·300초 상수·기존 dependency
attribute와 pickle 경로도 compatibility alias/wrapper로 보존하며, source가 runtime drain을 마친 뒤 transport를
닫는 lifecycle 순서는 이전과 같습니다.

top-level `korail_browser_seat_source.py`는 더 이동할 순수 상태 owner가 아니라 API와 Celery 조립점이 생성하는
stateful provider adapter composition shell 겸 기존 import 호환 경계로 유지합니다. transport·cooldown store·
query runtime 조립, canonical auth·관측·예약·시간창·projection·confirmation 정책의 호출 순서, provider별
오류 변환과 drain 뒤 transport close를 맡습니다. mutable cache·singleflight·failure counter는 query runtime에만
있고 순수 결정은 각 owner에 있으므로, 7줄 session-state passthrough나 서로 다른 반환 계약의 overlay·primary
timetable wrapper를 줄 수만을 위해 다시 나누지 않습니다. 기존 module-global transport·failure·normalizer·
seat projector·timezone late-dispatch와 class method 경로도 이 shell에서 보존합니다.

KORAIL sidecar의 예약 확인 wire 응답을 provider-neutral 결과로 바꾸는 read-only runtime은
`reservations/provider_confirmation/korail_sidecar_runtime.py`가 canonical owner입니다. 정확한 attempt·candidate·
열차·구간·시간·좌석·인원·credential generation으로 wire request를 만들고, protection·rate-limit만
`PROVIDER_BLOCKED`로 승격하며 일반 transport 실패·잘못된 요청 또는 응답은 `INCONCLUSIVE`로 닫습니다. 이
runtime은 재시도·cooldown·예약·결제·transport 종료를 수행하지 않습니다. top-level browser source의
`confirm_reservation`은 기존 signature·pickle 경로와 호출 시점 transport·normalizer·failure type·clock seam을
유지하는 thin wrapper이며 query drain 뒤 transport를 닫는 source lifecycle도 바뀌지 않습니다.

KORAIL Pydoll 내부의 인증 값, 공용 페이지 snapshot·정규화, 예약 값 계약은 각각
`korail_sidecar/pydoll/auth_contracts.py`, `page_contracts.py`, `reservation_contracts.py`가 canonical
owner입니다. browser·인증/예약 actor·DOM driver·page safety·읽기 전용 검색 consumer는 이 owner를 직접
사용하고, reservation 계약만 sibling auth 계약을 단방향으로 참조합니다. `pydoll/__init__.py`는 아무것도
재노출하지 않는 passive namespace입니다. top-level `korail_pydoll_auth_contracts.py`,
`korail_pydoll_contracts.py`, `korail_pydoll_reservation_contracts.py`는 기존 암묵적 wildcard dependency
attribute까지 같은 객체로 유지하는 assignment-only facade입니다. 기존 pickle global은 facade를 통해 새
owner로 복원되며, credential과 reservation request의 secret-free repr 계약도 이동 전과 같습니다.

Pydoll의 credential-bound 인증 session lifecycle은 `korail_sidecar/pydoll/auth_actor.py`가 canonical
owner입니다. 단일 auth lock 아래 credential version과 원문을 보관하지 않는 fingerprint를 함께 비교하고,
인증 상태를 `COLD`·`AUTHENTICATING`·`READY`·`STALE`·`AUTH_REQUIRED`·`BLOCKED`로 명시합니다. persistent
session은 마지막 공식 인증 확인 시각 `last_verified_at`에서 시작하는 절대 TTL과 검색 시작 횟수 상한을 모두
지킵니다. 검색·예약 시각을 기록하는 `last_used_at`은 telemetry일 뿐 TTL을 연장하지 않습니다. 만료·자격증명
변경·취소·보호 응답
경로에서는 active pointer를 먼저 비운 뒤 주입된 cancellation-safe cleanup으로 폐기합니다. browser와 reservation
actor만 이 owner를 직접 사용하고 역으로 조립 모듈을 참조하지 않습니다. top-level
`korail_pydoll_auth_actor.py`는 기존 공개 30개·private 0개, legacy `__all__` 부재와 구형 pickle global 9개 및
runtime Callable alias 3개를 같은 객체로 복원하는 definition-free compatibility facade입니다. canonical·legacy·
browser·reservation actor import 순서와 optional Pydoll backend의 지연 import 계약도 유지합니다.

API의 provider session manager는 시작 시와 10초 주기마다 세션 상태를 확인합니다. 갱신 임계값 이하인 READY 세션,
COLD·STALE 세션, 계정 세대 불일치, 그리고 KORAIL keepalive 기한이 된 세션은 예열 후보입니다. 관리자는 예열 직전에
같은 운영사의 세션 수요를 확인합니다. 자동 예약 감시와 `auth_required` 상태의 감시가 수요에 해당합니다. 수요 조회에
실패한 주기에는 예열하지 않습니다. REQUIRED 요청은 이 게이트의 대상이 아닙니다.

KORAIL은 수요가 없어도 `not_checked` 상태에서 같은 세대의 유효한 `READY` 근거를 제출 없이 반영합니다.
근거가 사라지면 기존 관리자가 세션을 복구합니다. 유휴 확인이 켜져 있으면 정기 확인 기한보다 먼저 근거가
만료된 `READY`도 재확인합니다. 로그인으로 이어질 수 있는 모든 KORAIL 자동 예열은 Redis 서버 시각 기준으로
계정 행별 최근 24시간 3회 한도를 공유합니다. 수요가 없으면 콜드 에피소드당 제출 1회 한도도 적용합니다.
자동 시도는 정렬 집합에 기록하고 300초 임대 키로 동시 실행을 제한합니다. 인증에 성공했지만 제출하지 않았거나
공통 대기 때문에 보류한 경우 해당 요청의 예산만 반환합니다. 다음 주기에 이미 확보한 근거를 반영할 때는 한도를 사용하지 않습니다.
예열 호출 직전과 인증 성공 저장 시 활성 계정 행의 ID와 자격증명 버전을 대조합니다. 유휴 예열의 선점 ID는 인증 성공과
함께 저장하고, 근거가 사라지면 강등과 같은 트랜잭션에서 정산 대기로 옮깁니다. 정산은 계정 행·버전·선점 ID를 모두
대조해 대기 기록을 한 번만 소비한 뒤 Redis에서 같은 소유자의 마커만 해제합니다.

KORAIL 예열은 먼저 같은 세션의 공식 `loginCheck`를 실행합니다. 공식 양성은 검증 시각과 로컬 재사용 기한을 갱신합니다.
만료·미확인 상태는 인증 성공으로 표시하지 않고 `not_checked`로 전이하며, 이전 성공 시각과 계정 보호 revision은 보존합니다.
실제 BACKGROUND 로그인 제출이 관측된 보호 실패에만 별도 2h → 6h → 12h 계단을 적용합니다. API 관리자는 이 계단과
다음 예열 시점을, 사이드카는 공통 보호와 제출 간격 하한을 관리합니다. 공식 성공으로 계단을 초기화하며, API 재시작 시
DB 보호 정지만 복구해 첫 구간부터 다시 기다립니다. 자세한 운영 기준은 [운영 가이드](OPERATIONS.md)를 참고하세요.

adapter 재시작이나 TTL 만료로 메모리 session이 없을 때 `dedicated_auto` 영속 profile은 로그인 화면으로 가기
전에 공식 `loginCheck`를 한 번 호출합니다. 헤더는 이 응답으로 비동기 hydration되므로 cold start 직후의 즉시
읽기로는 복원된 세션을 놓칠 수 있습니다. 양성이면 자격증명 제출 없이 그 세션을 채택하고, 음성·판독 불가면
기존 로그인으로 진행하며, 403·429는 그대로 보호·호출 제한입니다. 임시 profile은 쿠키가 없으므로 이 확인을
하지 않습니다. 실제 로그인 버튼 클릭 직전에는 성공·차단과 무관하게 제출 시각을 Redis 고정 key
`rail-waitlist:korail:login-submission:v1`(계정 정보 없음, TTL 1일)에 기록합니다. 시작 예열·keepalive 같은
비필수 로그인은 로그인 화면으로 가기 전에 이 시각을 읽어 `KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS`(기본
1800초, 0이면 끔) 안이면 기존 `provider_cooldown` 생략(`provider_access_restricted`, 남은 초)으로 미루고 actor는
미인증 브라우저를 폐기해 `stale`로 둡니다. session manager는 이 생략을 복구 예산 없이 다음 tick으로 미룹니다.
저장소를 읽지 못하면 `cooldown_store_unavailable`로 닫습니다. 예약 실행과 사용자가 직접 요청한 계정 확인
로그인은 미루지 않고 기록만 합니다. 공유 `ensure_authenticated(credential)` session 계약을 바꾸지 않도록 이
목적은 context-local 범위(`pydoll/login_submission_pacing.py`)로 actor에서 login driver로 전달합니다.

갱신 임계값은 provider마다 다릅니다. KORAIL은 재사용 기한이 `last_verified_at` 기준이고 성공한 prewarm이 그
시각을 항상 갱신하므로, `last_verified_age + local_reuse_remaining`으로 재사용 창을 정확히 역산할 수 있습니다.
그 창의 25%를 임계값으로 쓰되 최소 120초, 최대 600초, 그리고 창의 50%를 넘지 않도록 제한합니다. 기본 설정인
1800초 창에서는 만료 450초 전부터 갱신을 시작하므로 한 번 실패해도 만료 전에 다시 시도할 여유가 남습니다.
`KORAIL_BROWSER_SESSION_REUSE_TTL_SECONDS` 상한인 7200초 창에서는 600초 전부터 갱신해 keepalive 로그인
간격이 약 110분이 됩니다.
SRT는 재사용 기한이 `last_used_at` 기준이고 session을 재사용하는 prewarm이 `last_verified_at`을 갱신하지 않아
같은 역산이 매 tick 커집니다. 그대로 두면 예열과 DB 쓰기가 주기마다 반복되므로 SRT는 120초 고정 창을
유지합니다. SRT까지 앞당기려면 sidecar 계약에 재사용 창 길이를 명시적 필드로 노출하는 선행 작업이 필요합니다.
KORAIL `loginCheck`는 `application/json` 또는 실제 공식 응답의 `text/html`에서 파싱한 JSON만 읽습니다.
본문은 객체이고 `strResult`는 문자열이어야 하며, `h_msg_cd`는 없거나 null·문자열만 허용합니다.
기존 공식 조건인 `strResult=SUCC`와 비어 있는 `h_msg_cd`에서만 인증 양성으로 처리합니다.
403·429는 보호·호출 제한으로 즉시 중단하고, HTML 오류·JSON 파싱 실패·잘못된 필드처럼 상태를
확정할 수 없는 응답은 keepalive에서 재사용 기한을 연장하지 않습니다.
prewarm·재사용 세션 프로브는 페이지 내 fetch(`Runtime.evaluate`) 대신 검색 페이지 네비게이션 중
사이트 자체 `loginCheck` XHR을 Network 도메인(`responseReceived`·`loadingFinished`·
`getResponseBody`)으로 캡처합니다(`pydoll/login_check_capture.py`). 복원·수동·사후 확인 경로는
기존 `probe_official_authenticated_session`을 유지합니다. 캡처 누락·타임아웃·캐시 적중은 판독
불가로 fail-closed하며 헤더 양성이 프로브를 양성으로 승격하지 않습니다.
`has_authenticated_header_dom`은 `DOM.getDocument` 전용 보조 판독으로 판정 근거가 아닙니다.
네비게이션 중 `loginCheck` 실제 발행 보장은 목 CDP 하네스 검증만으로 확인했고, 라이브 실측은
별도 승인 게이트입니다.
단, 자격증명을 제출한 새 로그인 흐름에서는 이 불확실 응답만으로 보호를 단정하지 않고
제한된 시간 동안 실제 로그아웃 버튼 DOM을 확인합니다. DOM과 공식 응답 어느 쪽에도 양성 근거가 없으면 인증
성공으로 처리하지 않습니다.

Pydoll의 인증된 단일 예약 시도 orchestration은 `korail_sidecar/pydoll/reservation_actor.py`가 canonical
owner입니다. public direct URL 계산은 auth lock 밖에서 끝내고, credential 변경 폐기부터 lease·인증·검색·예약·
non-persistent context 종료까지는 같은 auth lock 안에서 직렬화합니다. 사전 form identity는 출발/도착역·날짜·
출발 시·1명 승객을 모두 확인하고, 결과 snapshot은 열차 번호·선택적 종류·경로·출도착 시각이 정확히 하나인
경우에만 더보기를 생략합니다. 목록 확장 여부와 관계없이 좌석 선택 직전 `dismiss_search_notice`로 현재
공개 안내를 관측합니다. 구조가 검증된 공지를 닫으면 최신 snapshot의 보호 신호를 다시 검증하고,
예매 driver가 열차·객실을 다시 확인합니다. 확정할 수 없으면 bounded expansion 뒤 DOM 예약을 한 번만 호출하며, 좌석 또는
예약 click 이후 불확실한 결과를 재시도하지 않습니다. 이미 인증된 lease를 재사용할 때도 예약 화면에 들어가기
직전 공식 same-origin probe를 수행합니다. 명확한 로그아웃이거나 source 불가로 판정할 수 없는 응답이면 기존
session을 먼저 닫고 새 session에서 로그인을 최대 한 번만 수행합니다. 새 인증도 끝내 확인되지 않으면 객실 등급
control을 누르기 전에 중단하며, 보호·rate-limit·취소에는 새 로그인을 시작하지 않습니다. 객실 등급
또는 예약 click 뒤 source 불가·일반 오류·취소로 결과를 확정하지 못하면 비공개 상관 근거 수집을 제한적으로
시도한 뒤 active session을 폐기하여 같은 session으로 새 예약을 시작하지 못하게 합니다. 최초 공식 확인이
불명확하면 새로 검증한 session의 bounded read-only reconciliation만 이어갑니다. 취소는 session을 `STALE`,
보호·rate-limit은 `BLOCKED`로 폐기하고 원취소 또는 정적 결과를 전달합니다. top-level
`korail_pydoll_reservation_actor.py`는 기존 공개 37개·
private 0개, 좁은 `__all__` 8개와 구형 pickle global 12개를 같은 객체로 복원하는 definition-free compatibility
facade입니다. browser만 canonical owner를 직접 사용하고 optional Pydoll backend의 지연 import도 유지합니다.

Pydoll login 페이지의 bounded navigation·method tab·active panel·identifier/password/submit control과 공식 session
확인을 수행하는 DOM driver는 `korail_sidecar/pydoll/login_driver.py`가 canonical owner입니다. login method tab과
active panel 안의 세 control은 각각 정확히 하나일 때만 입력·click하며, 중복·불일치·timeout은 credential을
입력하지 않고 fail-closed 됩니다. protection·rate-limit·source 예외와 취소는 그대로 전파하고 일반 browser
오류만 credential 값이 없는 고정 stage로 바꿉니다. 이 owner는 session lifecycle을 소유하지 않으며 browser
composition shell이 `port=self`와 호출 시점 callback을 주입해 기존 instance/class monkeypatch seam을 유지합니다.
top-level `korail_pydoll_login_driver.py`는 기존 공개 25개·private 1개와 구형 pickle global 12개를 같은 객체로
복원하는 definition-free compatibility facade입니다. legacy `__all__` 부재와 canonical·legacy·browser import
순서, optional Pydoll backend의 지연 import 계약도 바뀌지 않습니다.

Pydoll의 인증된 같은 세션에서 예약 상세를 먼저 읽고, 근거가 부족할 때만 공식 예약 목록의 유일한 일치 행을
확인하는 read-only 정책은 `korail_sidecar/pydoll/confirmation_reader.py`가 canonical owner입니다. 이 owner는
좁은 snapshot/session Protocol과 KST 날짜·열차·구간·출도착 시각·좌석·인원·결제 대기 표식의 exact matching,
인증 필요·보호 응답·목록 부재·중복의 fail-closed 판독만 소유하고 예약·취소·결제 동작과 browser lifecycle은
참조하지 않습니다. browser composition shell은 canonical 함수와 결제기한 parser를 직접 import하면서 기존
module-global monkeypatch seam을 유지합니다. top-level `korail_pydoll_confirmation_reader.py`는 기존 공개 22개와
비공개 13개 심볼을 같은 객체로 노출하는 assignment-only compatibility facade이며, 기존 import·wildcard·pickle
global은 canonical owner로 복원됩니다.

현재 공식 미결제 목록은 정상 빈 배열과 요청 실패를 같은 빈 화면으로 표시할 수 있습니다.
`korail_sidecar/pydoll/reservation_list_response.py`는 현재 목록 화면이 자연스럽게 보낸 공식 GET의
완료 응답만 읽는 owner입니다. 현재 main frame·새 문서 loader·목록 경로·단일 요청을 연결한 뒤,
`strResult=SUCC`인 JSON의 `jrny_infos.jrny_info` 빈 배열만 닫힌 `official_response` 근거로 남깁니다.
빈 목록의 성공 조건은 `h_msg_cd`·`h_msg_txt`가 모두 누락 또는 빈 값인 기존 응답, 또는 정확히
`h_msg_cd=P100`·`h_msg_txt=검색된 데이터가 없습니다.`인 응답입니다. `P100`이라도 문구가 다르거나
여정 배열이 비어 있지 않으면 인정하지 않으며, 다른 코드나 실패 결과를 빈 목록으로 바꾸지 않습니다.
예약이 있는 목록은 `jrny_info`가 객체 배열이고 `h_msg_cd`가 누락·빈 값이거나 정보성 성공 코드
(`I`와 영문 2자·숫자 6자리, 예: 시간표 조회 성공의 `IRG000000`)일 때만 `nonempty`로 인정하며, 안내 문구는
문자열이면 허용합니다. 기존 조건은 항목이 있는 목록에도 빈 코드·빈 문구를 요구해서, 2026년 11월 2일 실제 예약
직후 처음 들어온 항목 있는 응답을 `invalid_response`로 거부했습니다. 당시 어느 본문 조건에서 거부됐는지는
기록되지 않아 확정하지 못했습니다. `nonempty`는 부재 근거를 만들지 않고, 예약 일치는 계속 렌더링된 공식
카드로만 판단합니다.
요청 주소·인증 자료·응답 본문은 snapshot에 저장하지 않으며 별도 목록 요청을 만들지 않습니다.
이 근거도 목록 제목, 로딩 없음, 카드·변형 카드 0개와 연속 두 번 안정된 DOM 확인이 함께 있어야
목록 조회 완료로 수용합니다. 인증 만료, HTTP 오류, 중복·불완전·이전 문서 응답은 빈 목록이 아닙니다.
이는 목록 완료 판독의 보완이며, 기존 UNKNOWN의 좌석 상관 조건이나 예약 재제출 fence를 바꾸지 않습니다.

완료 검증은 현재 요청 ID와 요청 시작 이후의 유한한 시각, 먼저 검증된 응답 헤더, 실제
`loadingFinished` 이벤트를 함께 요구합니다. 완료 이벤트의 시각이 `responseReceived` 시각 이상이라는
추가 조건은 두지 않습니다. 실제 Chrome 표본에서 callback은 헤더→완료 순서인데 완료 시각이
414.301ms 앞선 정상 응답이 확인됐기 때문입니다. 헤더보다 먼저 처리된 완료나 요청 시작 이전의
완료는 계속 거부합니다. 실패 진단은 `reservation_list_read_diagnostic`의 닫힌 boundary·state·failure와
요청 관측·헤더/완료 검증·DOM 상태 boolean만 기록하고 본문·URL·request ID·계정은 포함하지 않습니다.
본문 계약 위반의 원인은 INFO 이벤트 `reservation_list_response_rejected`가 닫힌 사유(`body_shape`,
`payload_not_object`, `result_not_success`, `rows_not_list`, `rows_malformed`, `message_contract`)와
결과값·형식이 맞는 메시지 코드·문구 유무·행 형태와 개수만 기록합니다. 코드나 문구가 붙은 항목 목록을
받아들일 때는 같은 투영을 `reservation_list_response_accepted`로 남겨 실제 성공 코드를 확인할 수 있게 합니다.

목록 판독 실패가 운영사 신호 없이 우리 판독 계약에서만 났다면 `read_reservation_detail`은 방금 인증한
세션을 폐기하지 않습니다. 이 경우만 `BrowserSourceUnavailable`의 하위 타입 `BrowserLocalReadRejected`로
올리며 닫힌 사유는 세 가지입니다. `body_contract_rejected`는 `strResult=SUCC`인 본문의 행·메시지 계약
위반(`rows_not_list`, `rows_malformed`, `message_contract`)입니다. `SUCC`는 인증된 요청에만 오므로 세션
문제의 근거가 아닙니다. `body_unavailable`은 CDP 본문 읽기·전송 디코딩 실패나 CDP 결과 형식 오류
(`body_shape`), `dom_response_conflict`는 성공 응답의 항목과 빈 목록 DOM의 불일치입니다. 인증
만료(`P058`), `strResult`가 성공이 아닌 본문, JSON이 아니거나 객체가 아닌 본문, 크기 상한을 넘는
본문(내용을 읽지 않으므로 큰 로그아웃·점검 화면일 수 있음), HTTP·네트워크 오류, timeout, 예상 밖
navigation·redirect·응답 형식, 중복 요청, 탭 변경·종료, 보호·호출 제한은 운영사 쪽 신호일 수 있어 기존처럼
세션을 폐기합니다. 관측기 등록 실패는 요청 관측
자체가 없어 예외 없이 DOM 판독으로 넘어가므로 이 집합에 넣지 않습니다. 사유는 실패와 같은 불변
snapshot에 함께 저장되어 뒤이은 탭 변경·종료·timeout이 오면 함께 지워집니다. 같은 확인의 앞 단계(상세
snapshot, 발권 목록, 인증 probe)가 이미 실패했다면 세션이 정상이라는 근거가 없으므로 같은 stage의 일반
source 오류로 바꿔 폐기합니다. 보존해도 공개 결과는 기존과 같은 `INCONCLUSIVE / official_read_unavailable`이며
공급자 장애 쿨다운도 열지 않습니다. 보존 사실은 `event=confirmation_session_preserved reason=...` 한 줄로만
남기고 본문·URL·식별자는 기록하지 않습니다. 예약 실행 경로와 세션 재사용 확인 probe의 fail-closed 폐기는
바뀌지 않습니다.

계정 저장과 동일 세대의 세션 재인증은 별도 계약입니다. 관리자 계정 PUT는 입력이 기존 값과 같아도
성공한 저장마다 `credential_version`을 하나 증가시킵니다. 기존 세대를 유지하는 재인증은 정상
provider session manager가 저장된 자격증명을 내부에서 사용하고 같은 세대의 인증 메타데이터만
갱신하는 경로입니다. 관리자 응답은 마스킹된 계정과 세션 상태만 보여 주며 비밀번호 조회나 세대 유지
수동 재검증 API를 제공하지 않습니다. 사용자 직접 로그인한 별도 브라우저를 저장 계정의 세션으로
추정하거나 세대를 바꾼 UNKNOWN을 과거 시도의 공식 확인·재승인에 연결하지 않습니다.

Pydoll 검색이 읽기 전용 browser session에서 캡처한 HTTP replay plan을 route별로 임대·재사용·폐기하는
process-local manager는 `korail_sidecar/pydoll/http_replay.py`가 canonical owner입니다. 이 owner는 exact
출발·도착 route key, TTL·최대 검색 횟수, bounded LRU, capture/install/finalize 순서와 replay client cleanup만
소유하며 browser/tab lifecycle이나 인증 session state를 참조하지 않습니다. 보호·rate-limit은 기존 typed
browser 결과로 fail-closed 변환합니다. session invalid와 invalid capture·invalid response·lease invalid·일반
source unavailable은 공식 출처가 아니라 임대한 replay 재료만 못 쓰게 된 상태로 보고, route lease를 폐기한 뒤
`None`을 돌려 caller가 같은 호출에서 cold browser 검색으로 관측을 끝내게 합니다. KORAIL이 캡처한 business
URL을 그 URL을 만든 브라우저 페이지에 묶어두면 replay는 재생 자체가 불가능해지므로, 이 fallback이 연속
기준 횟수만큼 반복되면 capture를 정해진 시간 동안 중단해 재생할 수 없는 lease를 다시 만들지 않습니다.
capture window는 페이지의 조회 latch와 묶여 있습니다. `begin_http_replay_capture`는 이미 공식 업무 조회를
끝낸 페이지를 거부하므로, 재사용된 session으로 새 조회를 시작할 때는 search actor가 먼저
`reset_search_state`로 이전 조회의 latch를 지웁니다. 이 초기화가 없으면 session이 한 번이라도 조회를 마치고
살아남는 순간부터 capture가 계속 거부되어 replay가 다시 설치되지 않고, 모든 관측이 브라우저 조회로만
처리됩니다.
점검 redirect·HTML은 전용 typed browser outage로 바꾸고 route lease를 폐기한 뒤 UI browser fallback을 하지
않습니다. 전체 폐기에서는 모든 client close를 시도한 뒤 첫 cleanup 오류를 전달합니다. browser composition shell과
`korail_sidecar/pydoll/search_actor.py`는 canonical owner를 직접 사용합니다. top-level
`korail_pydoll_http_replay.py`는 기존 공개 31개와 private 2개 심볼을 같은 객체로
노출하는 assignment-only compatibility facade이며, 기존 import·wildcard·pickle global과
`rail_waitlist.korail_pydoll_http_replay` 로그 분류명을 유지합니다.

Pydoll 응답의 보호·rate-limit·명시적 서비스 장애 판정은 `korail_sidecar/pydoll/page_safety.py`가 canonical owner입니다.
순수 `classify_pydoll_page_block`은 network evidence의 기존 순서대로 각 응답의 rate-limit을 먼저, main-document
403을 다음으로 판정하고 body evidence는 그 뒤에 적용합니다. non-generic marker는 즉시 차단하고, 일반적인
보호 문구는 결과 행이 없거나 실제 보호 surface에서도 관찰될 때만 차단합니다. 공식 점검 URL·본문도 같은
결과행 경계로 typed outage가 되며, 초기 검색 페이지와 결과 대기 loop에서 control timeout 전에 즉시 반환됩니다.
read-only actor는 이 오류에서 warm session을 폐기하되 cold reinitialize를 하지 않습니다. 이 결과를 effect 경계가
기존 sanitized 로그와 typed 예외로 변환하고 search snapshot 확장 정책도 같은 분류 결과로 중단하므로 두 안전
판정이 갈라지지 않습니다. browser는 assertion owner를, search snapshot policy는 순수 classifier를 직접 사용하고
top-level `korail_pydoll_page_safety.py`는 기존 공개 11개·비공개 1개 심볼을 같은 객체로 유지하는 assignment-only
compatibility facade입니다.

KORAIL 공식 검색 결과에서 열차 종류·단일 성인 운임·지연 예상·KST 자정 교차 시각·좌석 상태와 표시된 출발
날짜·시간 identity를 판독하는
순수 정책은 `korail_sidecar/search_result_policy.py`가 canonical owner입니다. Playwright browser shell,
Pydoll read-only search actor, core HTTP replay와 예약 control은 필요한 정책을 이 owner에서 직접 가져옵니다.
좌석 판독은 `입석+좌석` 혼합 상품을 generic 매진 class보다 먼저 구분하고, 순수 `입석`은
`STANDING_ONLY`로 보존합니다. 두 상태를 `SOLD_OUT`이나 서로의 상태로 축약하지 않습니다.
`korail_browser_automation.py`는 기존 암묵적 wildcard 표면과 import 경로를 깨지 않도록 옮긴 상수 4개와 함수
7개를 같은 객체로 재노출하며, DOM navigation·polling·browser lifecycle은 이 순수 owner에 들어오지 않습니다.

KORAIL browser가 캡처한 공식 business request를 검증·materialize하고 같은 세션 cookie로 제한적으로 재생하는
core는 `korail_sidecar/http_replay.py`가 canonical owner입니다. 이 owner는 same-origin URL과 multipart
route·passenger·날짜·시간 검증, request별 lease 확인, 20페이지·2 MiB 상한, 공식 JSON row의 fail-closed
파싱과 protection·rate-limit·session·invalid response 오류 분류를 소유합니다. 공식 점검 redirect의 Location과
200·503 HTML body는 JSON 파싱 전에 typed service outage로 분류합니다. marker가 없는 503은 기존 일반
source failure를 유지합니다. browser composition shell,
`korail_sidecar/pydoll/search_actor.py`와 replay manager는 canonical owner를 직접 사용합니다. top-level
`korail_http_replay.py`는
기존 공개 62개와 private 34개를 같은 객체로 노출하는 assignment-only compatibility facade이므로 기존
import·wildcard·pickle global은 복원되고, 실제 구현은 sidecar에서만 정의됩니다. HTTP transport의 secret-bearing
URL이 INFO 로그에 남지 않게 하는 logger 억제와 취소 중 client cleanup 계약도 이동 전과 같습니다.

Pydoll 검색 결과 snapshot의 행 identity·중복 제거·페이지 병합과 더보기 확장 중단 정책은
`korail_sidecar/pydoll/search_snapshot_policy.py`가 canonical owner입니다. 행 identity는 열차 종류·번호·경로의
공백만 정규화하고, 같은 identity는 첫 위치를 유지하면서 가장 최근 candidate 행으로 교체합니다. body는 최신
candidate의 body·URL·title·reservation row envelope를 한 묶음으로 보존하고, 보호 surface는 최초 등장 순서의
합집합, network evidence는 최초 관찰 순서를 유지한 합집합을 사용합니다. 더보기 상태는 누적 row identity와 이미 본 window를
명시적으로 보관합니다. candidate를 먼저 누적 snapshot에 병합한 뒤 차단 근거·반복 window·전역 신규 identity
부재 순으로 중단하므로 A→B→A처럼 화면이 반복되어도 재클릭하지 않으면서 마지막 A의 좌석 갱신과 보호 근거는
잃지 않습니다. 역·날짜·시간 form 조작, 결과 polling, 보호 판정과 더보기 19회 상한을 집행하는 DOM driver는
`korail_sidecar/pydoll/search_driver.py`가 canonical owner입니다. top-level `korail_pydoll_browser.py`는 이
owner를 직접 import해 기존 private 함수 4개의 exact alias와 session 생성 시점 callback 주입을 유지하고,
`korail_pydoll_search_driver.py`는 기존 공개 29개·private 0개의 wildcard·pickle global을 같은 객체로 보존하는
definition-free compatibility facade입니다.

KORAIL 대기 관측은 같은 작업 묶음 안에서 출발역·도착역(역 이름과 식별자), 한국 출발일, 인원 수가
일치하는 대상을 모읍니다. `GroupedSeatObservationRequest.departures`는 작업자 안에서만 쓰고, 브라우저
어댑터에는 정규화한 열차 번호와 한국 출발 시각의 쌍을 `watch_targets`로 보냅니다. 이 목록은 철도사로
전송하지 않습니다. 대상의 가장 이른 출발 시간대부터 찾되 당일 선택 가능한 시간보다 앞당기지 않습니다.
숫자형 번호와 분 단위 시간으로 범위를 한정할 수 없는 경우 기존 검색 방식을 유지합니다.

API와 어댑터 모두 이 목록을 캐시와 진행 중인 검색의 키에 포함합니다. 대기 관측은 전체 시간표용
재사용 계획을 읽거나 만들지 않습니다. 보호 신호를 먼저 확인하고, 같은 구간의 모든 대상에서 열차
번호·출발 시각과 두 좌석 등급을 읽었을 때만 더보기를 일찍 끝냅니다. 날짜·시간·인원 검증을 통과한
대상만 반환하며, 목록 끝까지 없는 편의 좌석을 추정하지 않습니다. 시간표 검색은 전체 목록을 확인합니다.

이 driver는 더보기 뒤 목록이 늘어나기를 기다릴 때 KORAIL의 `서비스 연결대기` 안내를 따로 인식합니다.
보호조치가 아니라 기다리면 풀리는 줄서기이므로 안내가 한 번 보이면 최대 480초까지 기다리되 전체 조회
deadline을 넘기지 않습니다. 일반 결과 성장 대기는 20초입니다. `더보기`가 사라져 목록 끝을 확인하기 전에
확장이 멈추면 `event=result_expansion_stopped`를 남기고 부분 목록을 공식 조회 성공으로 반환하지 않습니다.
API는 이 실패에 TAGO 시간표 fallback을 적용하며, 그 결과의 좌석은 공식 관측으로 표시하지 않습니다.

시간 picker candidate의 현재 5개 window·서명, soft ARIA/DOM disabled, 정확한 24시간 catalog·5+5 인접
window·선택 완료와 control log 상태를 판정하는 동기 순수 정책은
`korail_sidecar/pydoll/search_hour_policy.py`가 소유합니다. owner는 `search_driver`의 candidate/control
contract만 읽고 element click·CDP·clock·sleep·logger·network·credential을 다루지 않습니다. browser의
`_PydollSession`은 기존 private callable 8개와 module helper 하나를 canonical 함수의 exact alias로 유지해
search driver의 `port=self` 경로와 legacy pickle lookup을 보존합니다. 실제 carousel 탐색·click/readback과
fallback 순서 결정은 계속 search driver와 browser DOM port에 남습니다.

Pydoll element query 결과를 list·비동기 iterable로 정규화해 visible element만 모으고, control의 live
`aria-disabled`·`disabled`·자기/상위/slide class를 읽어 bounded 상태로 투영하는 경계는
`korail_sidecar/pydoll/live_dom.py`가 소유합니다. 알 수 없는 `aria-disabled` 값은 enabled로 추정하지 않고
예약 dialog action 경계에서도 다시 거절합니다. 판독 실패는 `read_error` 상태로 닫고 CSS class metadata는
최대 8개·각 40자로 제한하되 `CancelledError`는 그대로 전파합니다. owner는 DOM element의 최소 query·script
port, search/reservation control contract와 기존 hour disabled-class 정책만 읽으며 tab·clock·sleep·network·credential·browser cleanup을
소유하지 않습니다. browser는 기존 `_ControlState`·module sanitizer·session reader를 canonical 객체의 exact
alias로 유지하고 `_visible_elements` thin wrapper가 호출 시점 tab을 주입하므로 search/login/reservation
driver의 `port=self`와 legacy pickle·monkeypatch seam이 유지됩니다.

Pydoll의 current-tab value/text 읽기, visible 순서의 exact text 탐색·click, value·exact·enabled·dialog·visible
control의 bounded polling과 code-owned 실패 stage는 `korail_sidecar/pydoll/dom_interaction.py`가 소유합니다.
disabled clone이 enabled control보다 먼저 나타날 수 있으므로 accepted label과 일치하는 모든 visible control의
live 상태를 읽고 첫 enabled control만 반환합니다. timeout 로그에는 stage·개수·bounded structural state만 남기고
selector·label·actual value는 넣지 않습니다. 일반 DOM/backend 오류와 `CancelledError`는 각 기존 경로대로
전파하며, `has_exact_visible`만 detached node의 일반 text 오류를 건너뜁니다. `live_dom.py`는 polling·logger·실패
stage를 모르는 one-shot visible/control 판독 leaf로 유지됩니다. browser의 기존 열 메서드는 같은
module·qualname의 wrapper로 남아 현재 tab·timeout getter·clock·sleep·logger·source 오류 타입과 `port=self`를
호출 시점에 주입하고, `_visible_elements`는 scope 또는 현재 tab을 `live_dom.visible_elements`에 연결합니다.

시간 carousel의 unique viewport drag와 keyboard fallback에 필요한 저수준 CDP input은
`korail_sidecar/pydoll/search_hour_carousel_input.py`가 소유합니다. mouse 경로는 bounds를 검증하고
move→press→10회 move→release 순서를 지키며 press 이후 오류·취소에서는 기존 `asyncio.shield` release를
수행합니다. keyboard 경로는 focus가 정확히 확인된 경우에만 left/right key down·up을 보내고 일반 backend
오류는 `False`, `CancelledError`는 그대로 전파합니다. owner는 매 호출 browser port의 현재 visible helper,
mouse dispatcher와 tab을 읽고 tab lifecycle·URL·page text·network/cookie·credential·logger를 소유하지
않습니다. browser의 기존 세 메서드는 같은 module·qualname의 wrapper로 남아 구형 pickle과 호출 시점
monkeypatch를 보존하고, search driver는 arrow→drag→keyboard→실패와 live window readback 순서를 계속
소유합니다.

시간 carousel의 visible/raw candidate 수집, window 진행 안정화와 animation settle, arrow 판독과 실패 시
bounded diagnostic metadata는 `korail_sidecar/pydoll/search_hour_carousel_observation.py`가 소유합니다.
candidate는 DOM 순서와 중복을 보존하면서 정확한 `NN시`만 읽고, 이동 완료는 방향에 맞게 진행한 같은
window가 두 번 연속 관찰된 뒤 animation 결과까지 일치할 때만 승인합니다. diagnostic은 tag·relation·class를
제한된 길이와 개수로만 남기며 URL·page text·credential·cookie·network를 읽지 않습니다. browser의 기존
여섯 메서드는 같은 module·qualname의 wrapper로 남아 logger·monotonic clock·sleep·sanitizer와 `port=self`를
호출 시점에 주입하고 구형 pickle·monkeypatch seam을 보존합니다. arrow→drag→keyboard fallback 순서와
날짜·시간 picker orchestration은 계속 search driver와 browser DOM port가 소유합니다.

날짜·시간 picker의 적용 또는 시간 후보 click 뒤 공식 화면이 실제 선택을 반영했는지 확인하는 commit readback은
`korail_sidecar/pydoll/search_schedule_commit.py`가 소유합니다. 전체 일정은 `(서비스 날짜, 출발 시)`가 모두
일치할 때, 날짜-only 적용은 서비스 날짜가 일치할 때만 완료하며 일시적인 source read 오류만 bounded polling
안에서 다시 읽습니다. 시간 후보는 대상 중심의 DOM hit를 확인하고 native pointer move 한 번 뒤
한 번 click한 다음 같은 element의 live container에 정확한 `current` marker가 생긴 경우만 승인합니다.
공식 사이트에서 pointer move만으로 선택이 안정화되지는 않아 marker가 없으면 계속 실패합니다.
실제 Chrome의 역·날짜·시각 확인은 요청값 캐시가 아니라 유일한 DOM input에 연결된 접근성 트리의
현재 값을 읽어 수행합니다. 접근성 값이 없거나 다르면 제출 전 실패합니다. 일반 오류와
`CancelledError`는 전파하고, 일정 readback timeout은 고정
`departure_schedule_readback`, 시간 marker timeout은 `False`로 닫습니다. browser의 기존 세 메서드는 같은
module·qualname의 wrapper로 남아 현재 clock·sleep·timeout getter·source 오류 타입과 `port=self`를 호출 시점에
주입합니다. 날짜·시간 picker orchestration과 적용 click 순서, `#startDate` parsing은 계속 search driver가
소유합니다.

Pydoll read-only 검색의 lock과 persistent session lease, replay-first 선택, direct/UI 검색 경로와 capture·install·
discard·finalize 순서를 조율하는 actor는 `korail_sidecar/pydoll/search_actor.py`가 canonical owner입니다. warm
session의 submit 전 단계가 실패한 경우에만 cold session으로 한 번 재시도하며, submit 이후 보호·rate-limit·
source 오류와 취소에서는 재시도하지 않고 persistent browser를 폐기합니다. non-persistent context의 exception
metadata 전달, 반복 취소 중 cleanup과 close 시 replay manager를 active browser보다 먼저 폐기하는 순서도 같은
owner가 유지합니다.

예외적으로 `KORAIL_BROWSER_PROFILE_MODE=dedicated_manual`은 자동 재로그인 대신 adapter가 소유한 live
Chrome에서 사용자가 직접 만든 공식 세션만 사용합니다. 현재 보유 탭에 정확한 인증 header가 없으면 같은
browser context의 읽기 전용 공식 `loginCheck`를 한 번 확인합니다. 양성이면 그 공식 근거를 유지한 채 검색
화면으로 복귀하고, 비인증이거나 확인할 수 없으면 로그인 페이지 이동·입력·제출 없이
`manual_login_required`를 내부 상태로 반환합니다. sidecar HTTP 경계는 이를 기존 `auth_required`로 투영합니다.
이때 인증 actor는 같은 credential generation의 브라우저와 보유 탭을 폐기하지 않습니다. 공식 로그인 화면이
사용자 동작으로 새 탭을 열어도 세션은 같은 browser context에서 확인하되, adapter 자체는 새 로그인 탭이나
새 프로세스를 만들지 않습니다. 수동 인계 상태에서는 일반 authenticated session의 TTL·최대 사용 횟수가
지났더라도 현재 live browser를 먼저 검사합니다. generation이 바뀌면 대기 중 session을 먼저 폐기합니다.
일반 Chrome 프로필·쿠키 import와는 별도 경계이며, 기본값 `ephemeral`의 기존 자동 로그인 동작은 바뀌지
않습니다.
`korail_pydoll_browser.py`는 이 owner를 직접 사용하고, top-level `korail_pydoll_search_actor.py`는 기존 공개
40개·private 3개와 구형 pickle global을 같은 객체로 보존하는 definition-free compatibility facade입니다.
canonical·legacy·browser import 순서와 optional Pydoll backend의 지연 import 계약도 바뀌지 않습니다.

Pydoll Chromium의 실행·현재 tab·network listener와 정리는
`korail_sidecar/pydoll/chromium_lifecycle.py`가 canonical owner입니다. Pydoll runtime과 response event는 owner
module을 import할 때가 아니라 probe 또는 실제 session 진입 시점에만 선택적으로 불러옵니다. 같은 owner가
GUI/headless 값을 그대로 options에 적용하고, 명시적·번들 Chromium binary와 password-manager 비활성화,
격리 test container의 명시적 sandbox opt-in을 probe와 실제 session에 공통 적용합니다. 실제 session은 첫
tab과 listener가 모두 준비된 뒤 `READY`가 되고, tab 교체도 새 listener까지 준비한 뒤 원자적으로 바꿉니다.
부착 실패 시 새 tab만 회수하고 기존 tab을 보존하며, close는 반복 취소에도 listener 제거와 자신이 켠 network
event 해제, browser `__aexit__` → `stop` → `close` fallback을 한 번 끝냅니다. 교체 뒤 닫히지 않은 tab은 owner가
보관해 session close에서 다시 회수하고, browser fallback이 모두 실패하면 거짓 `CLOSED`로 지우지 않고
`FAILED`와 handle을 보존합니다. 한 번의 production close에서 전체 fallback을 한 차례 더 재시도하고도 실패하면
정상 종료로 숨기지 않고 sanitized `browser_close` 오류를 냅니다. 이미 본문 또는 launch 오류를 처리 중인
경로에서는 actor가 현재 exception metadata를 context exit에 전달해 같은 정리를 끝내되 cleanup 오류가 원래
오류·취소를 덮지 않습니다. client 전체 close는 read-only search와 authenticated owner 중 하나가 실패해도
두 정리를 모두 cancellation-safe하게 끝낸 뒤 첫 오류를 다시 전달합니다.

브라우저별 process manager는 Chromium의 미사용 stdout·stderr를 `DEVNULL`에 연결합니다. Pydoll의
기본 미소비 pipe에 출력이 쌓여 브라우저와 CDP 응답이 함께 멈추는 일을 방지하며, 원문 브라우저 출력을
로그로 남기지 않습니다. 실행 인자·PID와 기존 종료 소유권은 유지하고 앱의 닫힌 진단은 계속 사용합니다.
CDP 포트는 고정된 좁은 범위에서 무작위로 고르지 않고, 브라우저 생성 시 OS가 선택한 빈 loopback 포트를
명시합니다. 확인용 socket은 Chrome 시작 전에 닫으므로 확인과 실제 bind 사이를 독점 예약하지는 않습니다.

구체 `_PydollSession`·`_PydollSessionContext`, session/context Protocol, 기본 factory와 DOM actor/driver 인스턴스 조립은
기존 `korail_pydoll_browser.py` composition shell에 남습니다. `_browser`·assignable `_tab`·callback id와 network
event ownership은 호환 property가 lifecycle owner에 위임하고, `_replace_tab`·listener·close private method도
같은 owner를 호출합니다. 기존 `_configure_chromium_options`, `_set_chromium_binary`, `_finish_owned_cleanup`,
`probe_pydoll_chromium` 이름은 canonical 객체의 exact alias입니다. production consumer는 이 browser shell과
launch-only readiness probe를 lazy 선택하는 `korail_sidecar/runtime.py` 두 곳입니다. readiness probe는 외부
navigation과 network listener를 만들지 않고 같은 options·browser start·cleanup 경로로 Chromium 실행 가능성만
확인하며, 실제 listener import·부착 실패는 session의 `browser_launch` 경계에서 fail-closed 됩니다.
재사용 direct 검색은 기존 tab에서 capture를 시작했더라도 fresh tab 교체 직후 새 network-log 길이로 capture
offset을 다시 잡은 다음 한 번만 navigation하므로 이전 tab의 offset으로 첫 business request를 건너뛰지 않습니다.

프로필 기본값은 Pydoll이 소유하는 임시 `user-data-dir`이고, 그 정리는 모든 close 경로에서 앱이 보장합니다.
Pydoll 2.23.1의 `__aexit__`은 CDP ping이 실패하면 `stop()`을 건너뛰고 임시 프로필 회수는 `stop()` 안에만
있기 때문에, Chrome이 먼저 종료했거나 stop이 예외·시간 초과로 실패하거나 프로세스 핸들이 없어도
lifecycle fallback이 프로필 삭제로 마칩니다(GitHub 이슈 #3: 미정리 프로필이 컨테이너 `/tmp` 한도를 채워
adapter가 반복 eviction되던 결함). 임시 프로필 디렉터리에는 앱 전용 `railwait-korail-browser-` 접두사를
붙이고, 어댑터 시작 시에는 이 접두사의 5분 이상 지난 디렉터리 중에서만 잔여물을 회수합니다(소유자
`SingletonLock`의 PID가 없으면 즉시, 불명이면 24시간이 지난 것만 삭제하고 PID가 살아 있으면 보존).
`dedicated_auto`와
`dedicated_manual`은 같은 앱 전용 영속 profile 경계를 사용합니다. `chromium_lifecycle.py`가 절대 경로,
전용 marker, symlink 부재, 읽기·쓰기 권한과 Linux의 `0700` 경계를 확인한 뒤 `--user-data-dir`을 추가합니다.
일회성 bootstrap은 브라우저를 실행하지 않고 named volume과 marker를 초기화합니다. runtime entrypoint가
non-blocking owner lock을 adapter 수명 동안 보유하고, 자신이 정상 종료한 Chrome의 `Singleton*` symlink만
정리합니다. 강제 종료로 종료 후 정리가 건너뛴 경우도 기동 전 `SingletonLock` PID 생존 여부와 해당
`--user-data-dir`를 사용하는 Chrome 프로세스를 확인해 미점유로 판정된 경우에만 같은 symlink를 제거합니다.
점유 중이거나 판정 불가이면 제거하지 않습니다. readiness probe와 공개 읽기 검색은 별도 임시 profile을 사용해 live 인증 profile을 잠그거나
탭을 교체하지 않습니다.

`dedicated_auto`는 서버에 저장된 계정으로 기존 Pydoll 로그인 driver를 실행하되, 임시 profile 대신 앱 전용
profile을 계속 사용합니다. 비밀번호 관리자를 읽거나 일반 Chrome profile을 가져오지 않고, 보호 응답은 기존
Redis provider cooldown으로 전파합니다. `dedicated_manual`만 자동 자격증명 제출을 비활성화하고 noVNC 수동
인계 상태를 유지합니다.

noVNC는 기본 view-only이며 `KORAIL_NOVNC_INPUT_ENABLED=true`를 명시한 `dedicated_manual` 인계에서만
adapter 화면 입력을 허용합니다. host loopback·비밀번호·clipboard 차단 경계는 그대로 유지합니다. 실제
KORAIL 세션은 정상 Chrome 종료·재시작 뒤 사라진 표본과 유지된 표본이 모두 있으므로 profile 복원을 계약으로
삼지 않습니다. 기본 인증 계약은 같은 adapter의 live browser 연속 수명이며, 프로세스 재시작 뒤에는 공식
세션 확인을 새로 통과해야 합니다.

`dedicated_manual`의 수동 범위는 최초 공식 로그인뿐입니다. 인증 승격 뒤 API session manager는 재사용 기한이
가까워지면 기존 live Chrome의 공식 세션을 자동으로 재확인합니다. 자격증명 지문이 같으면 로컬 TTL이 이미
지났거나 저장 계정 세대가 갱신됐어도 browser를 닫지 않고 fresh evidence를 받은 뒤 새 세대에 결합합니다.
자격증명 지문이 달라지거나 공식 확인이 음성이면 기존 세션을 재사용하지 않습니다. API가 중지된 adapter 단독
진단에서는 이 주기 관리자가 실행되지 않으므로 장기 자동 유지 상태로 해석하지 않습니다.

`korail_pydoll_browser.py`는 여기서 더 작은 정책 owner로 분해하지 않는 frozen concrete composition shell입니다.
client는 인증·읽기 전용 검색·예약 actor를, session은 Chromium lifecycle과 로그인·검색·예약 DOM driver를
조립하고, canonical owner가 요구하는 `port=self`와 호출 시점 callback을 연결합니다. session에 남은 mutable
값은 제출 여부, URL·body·header를 제외한 `(status, resource_type)` network evidence, 최초 open 여부와 HTTP
capture offset뿐입니다. `_on_response_received`는 이 sanitized evidence를 최초 관찰 순서로 중복 없이 저장하는
lifecycle callback adapter이므로 별도 정책 owner로 쪼개지 않습니다. production에서 shell을 직접 import하는
곳은 engine 선택 시 client를 지연 생성하는 `korail_sidecar/runtime.py`와 operational smoke entrypoint뿐입니다.
`korail_sidecar/http.py`는 credential·예약 내부 요청을 각각 canonical `pydoll/auth_contracts.py`와
`pydoll/reservation_contracts.py`에서 직접 만들며 shell의 compatibility alias를 역참조하지 않습니다. 새 순수
판정·DOM 정책·상태 전이가 필요하면 이 파일에 추가하지 않고 별도 canonical owner와 port 계약으로 둡니다.

KORAIL sidecar가 직접 실행한 Chromium process와 임시 profile의 수명주기는
`korail_sidecar/direct_cdp.py`가 canonical owner입니다. 새 profile, loopback CDP, 허용 목록 기반 process
환경, debugging port 검증과 취소 중에도 완료하는 browser·process·profile 정리를 함께 소유합니다. 격리
browser-test container에서만 Chromium sandbox를 끄는 정확한 opt-in은
`korail_sidecar/chromium_launch.py`가 소유하며 기본 실행에서는 sandbox를 유지합니다.
`korail_browser_automation.py`는 direct-CDP owner를 직접 사용하고, top-level
`korail_direct_cdp.py`와 `korail_chromium_launch.py`는 기존 import·wildcard 표면을 같은 객체로 유지하는
compatibility facade입니다. 실행 인자·환경변수 이름과 의미, cleanup 실패 우선순위와 호출자 예외·취소
전파는 이동 전과 같습니다. 이 direct-CDP process/profile owner와 Pydoll의 in-process browser/tab owner는
서로 대체하지 않는 별도 수명주기 경계입니다.

provider 공통 credential leaf는 `provider_account_management/contracts.py`가 `ProviderCredentials`와
`RailLoginMethod`를 소유합니다. 암복호화와 redacted read projection, 계정 CRUD, row-lock credential
generation CAS, 인증 성공 뒤 watch 재개와 commit의 원자적 UoW는
`provider_account_management/application.py`가 소유합니다. top-level `provider_accounts.py`는 기존
public 28개·private 5개 wildcard 표면과 local callable/class 14개의 구형 pickle lookup을 canonical 객체로
유지하는 one-way compatibility facade입니다. production과 PostgreSQL fencing script는 canonical
application을 직접 사용하며 facade attribute 재할당을 dependency injection으로 사용하지 않습니다.
provider-neutral 로그인 결과·KORAIL/SRT 단발 verify/prewarm dispatch와 secret-free session telemetry projection은
`provider_account_management/login_verification.py`가 소유합니다. KORAIL은 sidecar 결과를 한 번 위임하고,
SRT는 identifier·인증·NetFunnel·provider 오류를 고정된 sanitized outcome으로 닫으며 재시도하지 않습니다.
원격 SRT status를 우선하고 process-local snapshot을 쓰는 경우에만 monotonic clock 한 번으로 age와 재사용
잔여 시간을 계산합니다. top-level `provider_login_verification.py`는 기존 public 21개·private 0개 표면과
class 7개의 구형 pickle lookup을 같은 canonical 객체로 유지하는 one-way compatibility facade입니다.
enabled account의 row lock·credential generation 재확인, provider I/O 전 transaction rollback, startup
prewarm과 recoverable revision별 bounded 복구, 재사용 가능한 session의 인증 상태 복원과 watch 재개 commit은
`provider_account_management/runtime.py`가 소유합니다. registry에는 provider별 sanitized outcome과
credential 없는 revision tuple·시도 횟수·완료 여부만 남기며 provider·persistence 오류 본문은 로그에 넣지
않습니다. 시도 횟수는 시작한 시도와 운영사 판정을 분리해 세므로, 어댑터 장애 재시도가 revision의 복구
예산을 소모하지 않으면서도 첫 즉시 재시도 이후에는 backoff를 따르게 합니다.
실제 `provider_blocked`가 저장된 동안, 그리고 keepalive 보호 판정이 만들어 현재 revision에 결린 영속
halt가 살아 있는 동안 관측 worker도 같은 운영사의 좌석 provider I/O를 만들지 않습니다. 인증 이력이
`authenticated`로 남아 있어도 halt가 유효하면 관측은 같은 AUTH_REQUIRED 대기를 유지하므로, 재시작이
보호 판정 뒤 좌석 조회를 한 번 더 새는 구실이 되지 않습니다. 로그인 manager가 보호 backoff 뒤 현재
credential generation을 인증하고 복구 전이를 commit하면 해당 watch를 즉시 다시 스케줄합니다. 단순
`auth_required`는 로그인 없는 공개 좌석 관측까지 막는 provider-wide 보호 신호로 사용하지 않습니다.
top-level `provider_runtime.py`는 기존 public 29개·private 6개 표면과 local class/function 11개의 구형
pickle lookup을 같은 canonical 객체로 유지하는 one-way compatibility facade입니다. `main.py`는 canonical
runtime을 직접 조립하고 production code는 legacy facade를 다시 소비하지 않습니다.
SRT sidecar의 session actor 상태·snapshot, Pydantic wire 계약, 내부 HTTP client는 각각
`srt_sidecar/session_contract.py`, `srt_sidecar/contracts.py`, `srt_sidecar/client.py`가 소유합니다.
top-level `srt_provider_adapter_contract.py`, `srt_provider_adapter.py`도 기존 import·wildcard·pickle 경로를
같은 canonical 객체로 유지하는 호환 경계입니다.

main-side SRT client는 사전 등록한 read-only call의 terminal 또는 sidecar instance 변경을 50ms 간격으로
확인하되 전체 drain을 300초로 제한합니다. 그 안에 종료를 증명하지 못하면 pending call을 성공으로 지우지 않고
client 전체를 fence해 이후 관측·예약·확인 요청을 모두 거절하며, secret-free deadline 사건을 남기고 현재 task를
실패로 닫습니다. 다음 Celery task만 새 client로 다시 시작할 수 있어 한 client의 call-status polling이 단일
`rail` worker를 무기한 점유하지 않습니다.

SRT sidecar 서비스에서는 `srt_sidecar/application.py`가 typed provider port와 session/login 조립을,
`srt_sidecar/runtime.py`가 환경값·Redis cooldown·live source 조립을, `srt_sidecar/http.py`가 인증·검증
redaction·lifespan·9개 FastAPI route를 소유합니다. `srt_sidecar/read_only_lifecycle.py`는 읽기 호출의 사전 등록,
handler 실행, provider terminal, bounded tombstone 상태를 소유합니다. top-level
`srt_provider_adapter_service.py`는 기존 Compose entrypoint를 유지하고 wire compatibility facade에는 새 lifecycle
계약을 exact alias로 추가합니다. 기존 좌석 관측·시간표·예약·확인 payload 의미는 바꾸지 않았습니다.

SRT의 인증 세션 actor와 로그인 단발 검증·열차 재확인·단발 예약·읽기 전용 예약 확인 구현은
`srt_sidecar/reservation.py`가 canonical owner입니다. credential fingerprint와 generation, process-local
lock, 마지막 사용 시점 기준 session reuse, 조회 중 인증 만료 시 새 client로 검색만 한 번 재시도하고 예약
요청 자체는 반복하지 않는 fail-closed 계약을 함께 소유합니다. 단발 예약 반환 직후에는 요청 승객 수만큼의
중복 없는 호차·좌석번호를 모두 확인한 경우에만 `PAYMENT_REQUIRED`를 반환합니다. 같은 여정의 기존 예약과
이번 호출의 결과를 구분할 완전한 좌석 식별이 없으면 결제보류 소유권을 주장하지 않고
`UNKNOWN / provider_response_invalid`로 보존해 읽기 전용 확인으로 넘깁니다. top-level `srt_reservation.py`는 기존 공개
49개 이름과 구형 pickle global을 같은 객체로 유지하며 default executor도 canonical owner의 process singleton을
공유합니다. 호환 facade의 dependency attribute 재할당은 canonical actor에 주입되지 않습니다.

SRT의 예약 결과·읽기 전용 예약 목록 정규화는 같은 bounded context의
`reservations/provider_confirmation/srt.py`가 canonical owner입니다. 이미 반환된 예약 결과는 추가 provider
호출 없이 같은 normalizer를 사용하고, `PAYMENT_FOLLOW_UP` 공식 목록 확인은 provider 차단·인증 필요·credential
generation 불일치 뒤 열차·날짜·시각·역·좌석 등급·승객 수가 정확히 일치하는 미결제 1건만 결제 필요로 확정합니다.
결제 필요 상태의 `PAYMENT_FOLLOW_UP`은 저장된 승객별 좌석 전체 집합과 공식 record의 좌석 전체 집합이
승객 수·호차·좌석번호까지 정확히 같을 때만 `paid=true`를 결제 완료로, 사용 가능한 unpaid를 결제 필요 유지로
확정합니다. 일부 좌석 누락·추가·중복·불일치는 두 양성 결과 모두 `INCONCLUSIVE`로 강등합니다. 최초 예약 직후 확인에서는 과거 결제 record를 현재 시도의 완료 근거로 사용하지 않으며, 중복
exact record도 결과를 추정하지 않고 `INCONCLUSIVE`로 닫습니다. 모든 SRT `UNKNOWN` 공식 확인은
`UNKNOWN_RESULT_FOLLOW_UP`을 사용합니다. 신뢰 가능한 비공개 상관 좌석이 없으면 공식 목록을 읽더라도
`NOT_FOUND`·`INCONCLUSIVE`만 예약 상태 근거로 수용하고, provider normalizer가 반환한 paid·unpaid 양성 결과는
공용 safety 경계에서 `INCONCLUSIVE`로 강등합니다. 단발 예약 결과에서 검증해 비공개로 보존한 승객 수만큼의
고유 호차·좌석 집합과 공식 record의 좌석 집합이 정확히 일치할 때만 양성 분기를 허용합니다. 일치하고 사용
가능한 unpaid record는 상관 좌석을 확정 예약 좌석으로 승격하고, paid record는 완료로 닫습니다. 좌석
누락·중복·불일치는 양성 근거로 사용하지 않습니다.
top-level `srt_reservation_confirmation.py`는 confirmation 공개 심볼 9개의 exact alias facade이며, 이전에
module attribute로 노출되던 SRT identity formatter 3개도 호환 alias로 유지합니다. 현행 evidence에는 공식
목록 조회 완료를 별도로 증명하는 필드가 없어 credential이 일치하는 빈 records를 `NOT_FOUND`로 보는 기존
계약이 남아 있습니다. 이 의미를 강화하는 변경은 중복 예약 재무장 정책과 함께 별도 안전 슬라이스로 다룹니다.

정확한 사용 범위는 [안전 원칙과 사용 범위](POLICY_AND_SAFETY.md)를 따릅니다.

## 상태와 데이터의 구분

레일웨잇은 다음 정보를 섞지 않습니다.

- 시간표: 열차가 언제 어디로 운행하는지
- 좌석 관측: 특정 시점에 좌석 상태를 어떻게 확인했는지
- 대기 작업: 사용자가 어떤 열차와 좌석을 지켜보는지
- 예약 시도: 어떤 근거로 한 번의 요청이 실행됐는지
- 결제 필요: 예매 시도 결과 사용자가 공식 채널에서 예약 내역과 결제를 확인해야 하는 상태

화면에 표시하는 현재 좌석은 가장 최근의 유효한 관측을 사용합니다. 대기 등록 당시 정보는 변경 이력을 확인하기 위한 기록으로만 남깁니다.

대기 등록 근거는 시간표가 제공한 실제 `train_type`을 함께 보존하고 `GET /watches`의 nullable
`candidate.train_type`으로 투영합니다. migration 이전 등록 근거나 근거 없는 후보는 `null`이며 열차번호에서
종류를 추정하지 않습니다.

예약 결과·최신 예약 시도의 provider-neutral 좌석 계약은
`reserved_seats: Array<{car_number: string; seat_number: string}>`입니다. 웹은 `unknown` 응답 경계에서 이를
검증해 camelCase 화면 모델로 바꾸고, 각 좌석의 호차와 좌석번호가 모두 확인된 경우에만 결제 필요 카드와
실시간 알림에 표시합니다. SRT는 검증된 예약 객체의 ticket car/seat만 사용하고, KORAIL은 공식 예약 성공
응답이 결제 상세로 전달한 `history.state.state.reservation.jrny_infos.jrny_info`에서 여정 1건·좌석 1건을 먼저
확정한 뒤 열차·날짜·구간·시각·좌석 등급이 요청과 모두 일치하는 단일 `호차 + 좌석번호`만 사용합니다. 검색
선택 입력인 `reservedTrainList`나 페이지 전체 본문에서는 좌석을 추출하지 않습니다. 구조 경로 변경,
배열로 바뀐 객체, 문자열이 아닌 공식 `h_*` 필드, 누락·부분값·중복값·알 수 없는 provider 응답은 빈 목록으로
강등하되 확인된 결제 보류 상태 자체는 유지합니다.
비행동 결과의 좌석과 중복 좌석은 공통
`ReservationResult` 경계에서 거절하며, 확인된 목록은 예약 시도 JSON, `GET /watches`, 예약 결과 outbox에 같은
구조로 전달합니다.

## 중복과 장애를 다루는 방법

- 상태 변경 요청은 같은 요청 키로 다시 들어오면 기존 결과를 재사용합니다.
- 웹의 start 요청은 서로 다른 최초 시작·재개 에피소드마다 새 멱등 키를 만들고, 한 HTTP 호출 내부의
  transport 재시도만 같은 키를 재사용합니다. 따라서 일시정지 전 start 결과가 이후 resume을 가로막지 않습니다.
- pause·resume·cancel·정책 변경과 교차한 이전 웹 목록 응답은 mutation epoch로 폐기하고, 성공 응답을 반영한
  뒤 canonical 목록을 다시 읽습니다. 기록 삭제 항목은 서버 목록에서 실제 부재가 확인될 때까지 tombstone으로
  유지해 늦은 SSE 무효화가 화면에 되살리지 못하게 합니다.
- 홈의 대기 취소는 watch row lock 아래 예약 claim과 직렬화합니다. 취소가 먼저면 `EXPIRED`가 이후 관측 저장과
  예약 claim을 막고, `RESERVING`·`PAYMENT_REQUIRED`가 먼저면 취소를 409로 거절해 이미 시작된 외부 요청이나
  임시 예약을 삭제 성공처럼 숨기지 않습니다. 종료 기록 DELETE는 활성 대기를 거절하는 기존 경계를 유지합니다.
- 작업자는 중복 실행 방지 잠금을 얻은 작업만 처리합니다.
- 오래 걸린 과거 응답이 최신 상태를 덮지 못하도록 갱신 순서를 확인합니다.
- 외부 호출이 실패하면 재시도 간격을 점차 늘리고 운영사별 중단 시간을 적용합니다.
- 보호 응답과 호출 제한은 일반 오류보다 우선합니다.
- 마지막 정상 데이터가 있더라도 오래되면 현재 상태처럼 표현하지 않습니다.

SSE event payload 계약은 `event_stream/schemas.py`의 `EventRead`가 소유하고 event HTTP가 이를 직접
사용합니다. 멱등 처리의 persistence mapper는 `idempotency/models.py`의 `IdempotencyRecord`가 소유하며
idempotency application이 feature-local mapper를 직접 사용합니다. 중앙 `schemas.py`와 `models.py`는 두
canonical class와 동일한 객체만 기존 import 호환용으로 다시 노출합니다. `IdempotencyRecord`는 전체 ORM
metadata bootstrap 때 중앙 `models.py`를 통해서도 한 번만 등록됩니다.

KORAIL browser companion의 transport schema 12개와 snapshot·pairing·credential·challenge persistence
mapper 5개는 각각 `browser_companion/schemas.py`와 `browser_companion/models.py`가 canonical owner입니다.
bridge의 admin·public router, extension-origin credential 검증, one-time pairing·body-bound challenge,
credential별 budget과 snapshot 저장 UoW는 `browser_companion/http.py`가 소유합니다. 시간표 조회에 최신의
exact route·passenger·열차·시각·좌석 snapshot만 합성하는 read-only 정책은
`browser_companion/snapshot_overlay.py`가 소유하며, 이미 관측된 좌석을 덮지 않고 freshness가 정확히
끝난 snapshot도 제외합니다. `main.py`는 canonical HTTP router를, timetable application은 canonical
overlay를 직접 사용합니다. top-level `korail_browser_bridge.py`는 기존 public 77개·private 7개,
`__all__` 부재와 과거 pickle global 16개를 같은 객체로 보존하는 definition-free compatibility facade입니다.
provider 공용 strict Pydantic base는 `provider_schema_base.py`, 보호 표식과 공식 열차 번호 정규화는 side
effect가 없는 `official_rail_identity.py`가 소유합니다. browser bridge와 공식 근거 HTTP는 feature owner를
직접 사용하고, 중앙 `schemas.py`·`models.py`는 기존 import 호환을 위해 같은 class·Table·mapper 객체만
다시 노출합니다. 전체 ORM metadata bootstrap은 중앙 `models.py`를 먼저 import하는 기존 계약을 유지하며,
별도 실행 서비스인 `korail_sidecar`와 이 bounded context를 합치지 않습니다.

KORAIL responsive 결과 행에서 실제 예약 가능한 좌석 control을 고르는 순수 정책은
`provider_adapters/korail_reservation_controls.py`가 canonical owner입니다. owning `.price_box`를 좌석 등급의
권위로 사용하고, control과 box 양쪽의 명시적 원화 가격 및 공식 seat-box classifier의 `available`·`limited`
근거가 모두 있을 때만 normalized control key를 반환합니다. 예약대기·입석·매진·미제공·미확인 상태는
fail-closed로 거절합니다. 정확한 열차 row·좌석 control·로그인 뒤 선택 보존·예매 1회 latch와 결제 전 terminal
판독을 맡는 `korail_sidecar/pydoll/reservation_driver.py`가 이 정책을 직접 사용하는 canonical DOM owner입니다.
browser composition shell은 canonical driver를 직접 조립하고, top-level `korail_pydoll_reservation_driver.py`는
기존 공개 34개·private 4개와 pickle global을 같은 객체로 보존하는 definition-free compatibility facade입니다.
`korail_reservation_controls.py`도 기존 import 경로를 위한 exact alias facade만 유지합니다. driver의 실제
예매 동작은 요청한 객실 등급의 운임 control 선택과 예매 요청 두 곳뿐입니다. 내부 event 이름
`seat_selected`는 호차·좌석번호 선택이 아니라 일반실·특실 control 선택을 뜻하며, 웹에는 `객실 등급 선택`으로
표시합니다. 실제 호차·좌석번호는 KORAIL이 자동 배정하고 공식 예약 결과에서 확인된 값만 별도 근거로
사용합니다. `korail_sidecar/pydoll/reservation_dialog_policy.py`가
공식 예약 대화상자의 닫힌 분류와 허용 동작을 소유합니다. 정확한 `이용안내/확인`과 예약 결과의
`안내메세지/확인`은 기본 허용 목록으로 닫고, 개인 운영 인스턴스에서 전역 동의를 명시적으로 켠 경우에만
공식 구조의 다른 단일 확인과 예매 버튼을 누른 뒤 나타난 정확한 `이용안내`·지연승낙의 `네`를
예매 전후 단계·유형별 한 번 처리합니다. 매 동작 뒤 최신 DOM을 다시 판정하며 예매 버튼은 다시 누르지
않습니다. 기존예약 선택·다중·구조불명·결제·취소·재예약 버튼은 누르지 않고, `결제하기`는 예약 성립의
읽기 전용 표식으로만 사용합니다.

KORAIL 공식 검색 bootstrap은 의존 방향에 따라 세 owner로 나뉩니다. 역 code·name 값 객체는 runtime을 모르는
`provider_registry/korail_search_contracts.py`, 정확한 25-key 검색 URL 생성·검증은 순수
`provider_registry/korail_search_url_policy.py`, 공식 역 JSON fetch·schema 검증·TTL cache·single-flight와
HTTP client 수명주기는 `provider_adapters/korail_search_bootstrap.py`가 소유합니다. transport schema는 URL
policy만, provider adapter는 contract leaf만 참조하므로 schema→adapter와 adapter→registry runtime 역의존을
만들지 않습니다. 브라우저·sidecar production consumer는 필요한 canonical owner를 직접 사용하고, top-level
`korail_search_bootstrap.py`는 기존 import·pickle 호환을 위해 세 owner의 12개 지원 심볼을 exact alias로만
조립합니다. HTTPS·정확한 KORAIL host/path·userinfo/port/fragment 금지, 중복 없는 25개 query key와 고정값,
ASCII 4자리 역 code·실제 날짜·정시 형식, 역 roster 250~400개·sentinel·중복 거절, timeout·redirect 금지와
성공 결과만 cache하는 fail-closed 계약은 구조 이동 전과 같습니다.

TAGO JSON envelope·pagination·row 검증의 canonical owner는
`provider_adapters/tago_response.py`입니다. parser는 외부 값을 `object`로 받은 뒤 문자열 키 JSON object인지
단계별로 좁히고, city-code operation에만 pagination metadata 생략을 허용합니다. `items.item`의 단일 object와
list를 같은 page row 목록으로 정규화하되, list 안에 object가 아닌 값이 하나라도 있으면 `totalCount`와 page
완전성을 신뢰할 수 없으므로 일부 행을 건너뛰지 않고 page 전체를 `ProviderUnavailable`로 거절합니다. 실패한
city catalog와 raw timetable page는 L1 cache에 저장되지 않아 다음 정상 호출이 다시 upstream을 조회합니다.
`provider_adapters/tago.py`는 HTTP·pagination·cache runtime에서 canonical parser의 exact alias를 사용하고,
중앙 `providers.py`도 기존 import 호환을 위해 같은 `TagoPage`·`response_page` 객체만 다시 노출합니다.

검증이 끝난 TAGO raw-day 시간표 행을 transport aggregate로 바꾸는 순수 projection은
`timetable_management/tago_timetable_projection.py`가 canonical owner입니다. KORAIL/KTX·SRT 등급 필터,
KST 운행시각 파싱, inclusive 출발 범위, 운임 정규화와 `TimetableItem` 생성을 소유하되 TAGO 시간표를 좌석
관측으로 승격하지 않고 일반실·특실을 `unknown/not_observed(source_not_configured)`로 유지합니다. 검증된 dict
안의 잘못된 출발·도착 시각은 해당 열차만 제외하고 잘못된 운임은 `None`으로 닫지만, object가 아닌 row가 섞인
page는 이 owner에 도달하기 전에 parser가 page 전체를 거절하므로 일부 정상 행을 사용하거나 cache하지 않습니다.
`TagoClient.timetable`은 역·날짜 검증, HTTP·pagination, raw-day cache·singleflight와 기존 signature·pickle을
계속 소유하며 호출 시점의 timezone·좌석 projector와 canonical projection 함수를 주입하는 thin orchestration
경계로 남습니다.

TAGO 기반 역 카탈로그의 transport aggregate `StationItem`·`StationCatalog`는
`timetable_management/schemas.py`, persistence mapper는 `timetable_management/models.py`, repository·refresh
application service는 `timetable_management/catalog_application.py`가 canonical owner입니다. model owner는
`StationCatalogCache`와 등록 시각표 근거 `TimetableSeatEvidence`를 함께 소유합니다. 전자는 canonical 단일 행,
payload schema version, refresh lease·owner와 last-known-good freshness를 저장하고, 후자는 provider·열차·좌석
identity, provenance와 등록 유효 시간을 보존합니다. transport는 역 식별자·도시 정보와 catalog scope·provider
membership·수집 시각의 기존 wire 계약을 유지하고,
application service는 visibility 교집합·DB lease fencing·singleflight·stale-while-refresh·shutdown을
소유합니다. `timetable_management/contracts.py`는 HTTP가 쓰는 read-only catalog port와 시간표 조립이 쓰는
KORAIL/SRT source port를 분리하여 FastAPI `app.state`의 동적 객체가 application 내부로 퍼지지 않게 합니다.
동일 feature의 좌석 상태 재조회 요청 `SeatStatusRefreshRequest`도 `timetable_management/schemas.py`가
canonical owner입니다. timetable HTTP는 owner를 직접 사용하고, 중앙 `schemas.py`는 기존 transport import
호환을 위해 같은 Pydantic class 객체만 alias로 노출합니다. 이 이동은 provider·역·시간 범위·승객 수·node ID
검증과 OpenAPI component를 바꾸지 않습니다.
시간표 행과 좌석 가용성 transport aggregate도 같은 owner가 소유합니다. `TimetableItem`과
`TimetableSeatEvidenceRead`, 좌석 상태·미관측 사유 type alias, 가용성·provenance·action·등급별 가용성 schema를
`timetable_management/schemas.py`에 원자적으로 둡니다. `TimetableItem.availability`의 default factory와 중첩
좌석 schema identity를 분리하지 않으며, provider adapter·KORAIL/SRT source·시간표 application·등록 정책은
canonical owner를 직접 사용합니다. 중앙 `schemas.py`는 기존 import와 pickle 호환을 위한 같은 객체의 exact
alias만 제공합니다. 공식 host·KORAIL 검색 URL, aware evidence time, `unknown/not_observed`, 좌석 등급·상태·근거
조합의 fail-closed 검증과 기존 OpenAPI component는 그대로 유지합니다.
좌석 source의 현재 ready/cooldown 운영 응답은 `seat_status_operations/schemas.py`의
`SeatStatusSourceStatus`가 canonical owner입니다. feature HTTP는 sibling schema를 직접 사용하고 중앙
`schemas.py`는 cooldown cause type과 response class를 exact alias로만 노출합니다. 이 schema는 Redis의 짧은
source hold를 worker provider circuit과 구분하며, ready일 때 cooldown detail 금지, cooldown일 때 cause·양의
retry 필수라는 기존 상태 조합과 OpenAPI component를 유지합니다. provider/source 조합 일치나 strict 숫자
입력은 이번 물리 이동에서 새로 강제하지 않습니다.
KORAIL 공개 역 목록을 검증해 TAGO 역과 discoverability 교집합을 만드는 정책은
`timetable_management/station_visibility.py`가 canonical owner입니다. 이 목록은 운영사 소속·특정 날짜 운행·
정차 근거가 아니며, 공식 URL·bounded roster·sentinel·alias·통근역 제외가 모두 유효할 때만 표시 목록으로
사용합니다. 검증된 roster는 정규화한 이름별 KORAIL 역 코드도 보존합니다. 두 원천의 이름 등가는
`timetable_management/station_names.py`의 공개 근거가 있는 명시적
mapping만 사용합니다. 현재 TAGO `울산`·`진부` identity에는 KORAIL 표시명 `울산(통도사)`·`진부(오대산)`을
투영하되 TAGO `node_id`와 원본 identity 목록은 바꾸지 않습니다. 괄호를 일반적으로 제거하지 않아
`판교(경기)`와 `판교(충남)` 같은 서로 다른 역을 합치지 않습니다. 표시명 정책이 바뀌면 station catalog
schema version을 올려 fresh 여부와 무관하게 이전 display snapshot을 무효화합니다.

TAGO 도시별 역 목록에서만 빠졌지만 시간표 operation에서 현재 조회 identity로 작동하는 역의 제한된 보정은
`timetable_management/station_catalog_supplements.py`가 소유합니다. 2026-09-02 실조회와 현재 공식 자료로
확인한 값은 `평택지제=NATH30536 ↔ KORAIL 0553`, `군위=NAT023073 ↔ KORAIL 0548`입니다. application은
TAGO 원본 수집 뒤 현재 KORAIL 이름·코드가 모두 일치할 때 이 identity를 합치고, 그 결과를 visibility 필터,
DB cache, `TagoClient` 검증 cache에 동일하게 사용합니다. 상류가 같은 이름의 다른 ID, 같은 ID의 다른 이름,
변경된 KORAIL 코드를 반환하면 추측하지 않고 갱신을 실패시켜 마지막 정상 snapshot을 유지합니다. cache schema
v4와 migration `0041_station_cache_v4`는 보정 전 v2/v3 snapshot을 stale로 남겨 재수집하게 하며 기존 payload의
version을 데이터 migration으로 올리지 않습니다. KORAIL 4자리 역 코드는 TAGO node ID로 변환하지 않습니다.

릴리스에 포함하는 역 목록 스냅샷은 `timetable_management/bundled_station_catalog.py`가 소유합니다. 데이터 파일
`timetable_management/data/bundled_station_catalog.json`은 실제 설치의 DB cache payload에서
`apps/api/scripts/build_bundled_station_catalog.py`로 만들고, 출처(TAGO·코레일 역 안내 URL)·수집 시각·catalog
schema version을 함께 기록합니다. 로더는 형식·schema version·출처·노드 ID 중복·표시 역 ⊆ 식별 역을 검증하고,
어기면 스냅샷을 쓰지 않습니다. application은 유효한 DB cache를 항상 우선합니다. TAGO 키가 없으면 수집·lease·실패
기록 없이 스냅샷을 바로 돌려주고, 키가 있는데 cache가 없고 수집이 실패하거나 시간을 넘기면 503 대신 스냅샷을
돌려줍니다. 스냅샷은 DB cache에 저장하지 않으므로 키를 설정한 뒤에는 기존 수집 경로가 곧바로 최신 목록을
받습니다. `TagoClient` 검증 cache도 스냅샷으로 채우지 않아, 공식 조회 실패 때의 TAGO 대체 시간표에는 여전히
실제 TAGO 키가 필요합니다. 응답의 `catalog_origin`(`collected`·`bundled_snapshot`·`mock`, 기본값 `collected`)이
이 구분을 전달하고, `retrieved_at`은 스냅샷의 원래 수집 시각입니다. catalog schema version을 올리면 스냅샷도
다시 만들어야 하며 계약 테스트가 이를 강제합니다.
웹의
`features/new-wait/stationSearch.ts`는 같은 명시적 대응의 현재·이전 이름을 검색 alias로 유지하되, 선택값과
API 요청에는 서버가 반환한 현재 표시명과 TAGO `node_id`를 그대로 사용합니다.
SRT sidecar의 strict 열차 행을 `TimetableItem`으로 투영하는 순수 정책은
`timetable_management/srt_live_timetable.py`가 canonical owner입니다. 일반실 운임만 관측된 값으로 유지하고,
일반실·특실 좌석 상태 5종과 provenance·공식 URL·fail-closed action을 기존 계약 그대로 조립합니다.
시간표 application은 이 owner를 직접 사용하며, top-level `srt_live_timetable.py`는 기존 import 경로를 위한
exact alias facade만 유지합니다.
SRT 열차 번호·날짜·시각의 공통 문자열 정규화는 `provider_adapters/srt_identity.py`가 canonical owner입니다.
좌석 source, 예약 대상 매칭과 예약 확인이 같은 세 함수 객체를 사용하며, 이 함수들은 provider 값을 검증하는 경계가 아니라
숫자 문자 추출·zero padding·길이 절단을 수행하는 기존의 관대한 포맷터입니다. Unicode 숫자, 유효하지 않은
날짜·시각과 빈 입력을 거절하는 정책 강화는 물리 이동에 섞지 않았습니다.
KORAIL의 accountless `korail2` 좌석 overlay는 `provider_adapters/korail_seat_source.py`가 canonical
owner이지만 production 조립에서는 제거됐습니다. 효과가 없던 accountless 전용 설정 세 개와
`app.state.korail_seat_source` 생성도 제거했으며, 이전 환경변수가 `.env`에 남아 있어도 `extra="ignore"` 설정으로
무시합니다. 실제 request-time·background KORAIL 조회는 browser source·execution 경계만 사용합니다. owner와
top-level `korail_seat_source.py`의 public 34개·private 6개 exact facade·구형 pickle 호환은 유지하되 운영 좌석
근거로 해석하지 않습니다. 이 source를 다시 조립하려면 timeout 뒤에도 끝나지 않은 provider thread의
drain·close 소유권을 먼저 별도 설계해야 합니다.
SRT의 accountless 좌석 관찰·공식 시간표 source는 `provider_adapters/srt_seat_source.py`가 canonical
owner입니다. main, worker source runtime, SRT sidecar runtime과 timetable application은 이 owner를 직접
사용합니다. 동일 query key의 singleflight·TTL cache, 서로 다른 window도 한 번에 하나만 호출하는 provider
gate, timeout 뒤에도 실제 thread가 끝날 때까지 소유하는 drain, 성공 시 failure reset과 보호·429·일반 실패별
cooldown, 공식 역 code와 NetFunnel cache를 사용하는 기본 client 계약은 이동 전과 같습니다. top-level
`srt_seat_source.py`는 기존 public 38개·private 13개 attribute와 구형 pickle global을 같은 객체로 유지하는
assignment-only facade이며, facade dependency 재할당은 canonical source에 전파되지 않습니다.
project-owned `provider_adapters/srt_netfunnel_logging.py` helper는 accountless 조회와 인증 예약 client에
주입되어 공식 접속 대기의 진입과 NetFunnel 완료 통지 뒤 통과를 각각 한 번 기록합니다. 대기 인원은 숫자만,
실제 변화만 INFO로 기록하며 key·응답 원문·IP는 기록하지 않습니다. accountless 읽기 조회는 각 caller의
`request_id`와 실제 SRTrain 작업 후보의 `provider_call_id`를 분리하고, singleflight 참여 event로 다대일 관계를
연결합니다. 같은 `provider_call_id`는 조회 시작·공식 queue 진입/변화/통과·caller timeout·late 종료 전 구간에
유지됩니다. 인증 예약 queue는 이 read-only correlation 범위에 포함하지 않습니다.
UUID는 task·watch·lease·NetFunnel 식별자와 독립된 임시 난수입니다.
caller timeout은 이미 시작한 provider thread를 취소하지 않으므로 `provider_call_timed_out`와 이후
`provider_call_finished_after_timeout`을 분리합니다. 실제 작업은 완료될 때까지 singleflight owner에 남아 늦은
정상 결과도 짧은 cache에 저장하며, 그 사이 같은 query의 새 caller는 같은 작업에 참여할 수 있습니다. 반면
provider gate에서 budget이 끝났거나 waiter가 모두 사라진 읽기 작업은 SRTrain I/O 전에 폐기합니다. caller
deadline 자체는 provider 장애가 아니므로 source cooldown을 열지 않습니다. 기본 budget은 공식 queue와 gate를
포함한 60초이고 sidecar HTTP 기본 90초보다 짧으며, 실제 운영사 I/O 진입은 별도
`provider_query_started` event로만 판단합니다.
sidecar client는 `observe`·`timetable-overlay`·`timetable-search`만 원 요청 전에 임시 `read_only_call_id`로
인증된 사전 등록을 완료합니다. 이 ID는 여러 endpoint에서 재사용될 수 있는 `request_id`와 분리됩니다. sidecar는
handler 진입 전 등록을 consume하고, handler가 끝난 뒤 같은 `request_id`에 연결된 모든 provider call이 실제로
끝났을 때만 `terminal` tombstone을 남깁니다. 상태 RPC는 `pending | terminal | unknown`을 반환하며 미등록·만료
tombstone, 전송·5xx·schema 실패를 terminal로 해석하지 않습니다. client의 task-local drain은 자기 호출만 poll해
다른 sidecar 작업을 기다리지 않고, 취소도 terminal 확인 뒤 다시 전파하므로 group runtime이 provider thread보다
먼저 execution lease를 명시적으로 release하지 않습니다. 등록 대기 60초와 terminal tombstone 300초는 bounded이고,
terminal tombstone도 가장 최근 4096개까지만 유지합니다.
sidecar instance가 바뀌면 이전 process의 thread도 종료된 것으로 판정합니다. 이 판정은 Compose의 고정 내부
origin에 SRT sidecar replica가 하나뿐이라는 현재 배포 계약을 전제로 하며 load balancer나 다중 replica에는
그대로 적용하지 않습니다. lifecycle header가 없는 인증된 직접 호출은 기존 호환을 위해 허용하지만 추적·drain
대상이 아니며, worker와 API의 canonical client는 항상 사전 등록과 header를 사용합니다.
이 보강은 accountless 읽기 3개 endpoint에만 적용됩니다. 로그인·예약·예약 확인의 동기 thread lifecycle과
300초 execution lease의 자동 renewal은 아직 포함하지 않으므로, 300초를 넘는 비정상 provider hang을 전체 SRT
lifecycle 해결로 간주하지 않습니다.
이 helper는 고정된 `SRTrain==2.6.7`의 요청·응답·polling 구현을 복제하지 않고 vendor의
`generate_netfunnel_key`와 대기 메서드를 그대로 호출하면서 진입·대기 인원 변화·완료 시점만 관측합니다.
SRTrain pin을 올릴 때는 이 위임 경계와 동적 메서드 호출 호환성을 함께 확인합니다.
SRT 조회 역 code roster의 canonical owner는 `provider_adapters/srt_station_roster.py`입니다. timetable
adapter, SRT live seat source와 SRT reservation은 이 owner를 직접 사용하고, top-level
`srt_station_roster.py`는 기존 5개 공개 심볼을 같은 객체로 노출하는 exact alias facade입니다. SRTrain 역
코드와 서울 교차운행 확장은 provider 조회에 필요한 query-code 목록일 뿐 SRT 소속, 선택 날짜의 운행 또는
실제 정차 근거가 아닙니다. 실제 운행 가능 여부는 선택 날짜의 live timetable 결과로만 판단합니다. roster는
immutable mapping으로 만들고 process-local `maxsize=1` cache에 보관하며 TTL은 두지 않습니다. 로딩 실패는
cache하지 않고, 정규화된 같은 역 이름에 서로 다른 코드가 들어오면 roster 전체를 거절합니다. 이 경우 live
timetable은 provider 검색 전에 `SrtLiveTimetableUnavailable`로 닫혀 TAGO fallback 경계로 이동하고,
reservation은 검색·예약 호출 없이 `FAILED`로 종료합니다.
`main.py`와 운영 요약, provider 계약·adapter·roster는 feature owner를 직접 사용합니다. 중앙 `schemas.py`와
`providers.py`는 기존 transport import를 위한 exact alias/re-export, 중앙 `models.py`는 기존 mapper import를
위한 exact alias만 유지합니다. 중앙 `WatchCandidate.registration_evidence` 관계도 이 alias를 통해 canonical
mapper 하나를 가리킵니다. top-level `station_catalog_cache.py`·`station_visibility.py`는 각각 기존
service/policy import를 위한 exact re-export만 유지합니다.

중앙 `models.py`의 production 역할은 `main.py`와 Alembic이 모든 canonical mapper를 한 번에 등록하는 bootstrap,
기존 import·pickle 호환으로 제한합니다. PostgreSQL execution lease·observation·reservation credential fencing
운영 검증 script도 필요한 mapper를 `provider_execution`·`provider_circuit`·`provider_account_management`·
`outbox_management`·`watch_management` owner에서 직접 가져옵니다. script 경계 검사는 direct·wildcard·module·
package attribute·alias·`getattr`·`importlib`·`__import__` 형태의 중앙 hub 재유입을 차단합니다.

사용자가 공식 화면에서 직접 확인한 좌석 근거는 `official_page_confirmation` bounded context가 소유합니다.
`schemas.py`는 source·status를 포함한 transport 심볼 6개, `models.py`는 append-only confirmation mapper,
`application.py`는 idempotent batch 저장과 시간표 overlay를 담당합니다. SQLite·PostgreSQL의 멱등성 owner
claim은 `INSERT ... ON CONFLICT DO NOTHING RETURNING`을 첫 경합 DML로 사용합니다. 같은 키의 동시 재요청은
owner transaction의 commit 또는 rollback을 기다린 뒤 완성된 배치를 재사용하거나 새 owner가 되며, 멱등성
레코드와 confirmation 행은 호출자가 소유한 transaction에서 함께 commit·rollback됩니다. 시간표 application과
HTTP는 canonical owner를 직접 사용하고 중앙 `schemas.py`·`models.py`는 같은 객체만 호환 alias로 노출합니다.
기존 plural
`official_page_confirmations.py`는 외부 import 호환을 위한 얇은 facade이며 정책이나 persistence를 새로
소유하지 않습니다.

알림 채널의 `NotificationChannel` persistence mapper와 retired `NativePushPairing`·
`NativePushCredential` compatibility mapper는 `notification_management/models.py`가 소유합니다. 같은 bounded
context의 service·HTTP·delivery·watch transition application은 채널 mapper를
직접 사용하고, watch update application도 채널 존재·활성 검증에 canonical owner를 사용합니다. 중앙
`models.py`는 기존 import와 Alembic metadata bootstrap 호환을 위해 세 mapper의 같은 class·Table·mapper
객체만 alias로 노출합니다. 두 native mapper는 migration 0027이 만든 기존 table과 hash row를 보존하기 위한
비활성 metadata 계약이며 API route, 채널 설정 또는 delivery capability를 다시 활성화하지 않습니다. 이
table을 폐기할 때는 ORM metadata에서 먼저 제거하지 않고 데이터 보존 정책을 정한 forward migration으로
처리합니다.

Outbox event의 persistence mapper는 `outbox_management/models.py`의 `OutboxEvent`가 canonical
owner입니다. `outbox.py`, event stream HTTP, 알림 delivery, `main.py`, 운영 조회와 예약 실행 application은
feature owner를 직접 사용하고, 중앙 `models.py`는 기존 import와 Alembic metadata bootstrap 호환을 위해
같은 class·Table·mapper 객체만 exact alias로 노출합니다. 이 이동은 기존 `outbox_events` 테이블의
컬럼·enum·nullable·Python default·unique/index 계약을 바꾸지 않으며, FK와 relationship이 없는 단일 mapper를
중앙 metadata에 한 번만 등록합니다.

대기 작업의 persistence aggregate는 `watch_management/models.py`가 소유합니다. `Watch`·
`WatchCandidate`·`SeatObservation`·`ReservationAttempt`·`WatchTransitionHistory`는 양방향 relationship,
self-reference, 외래 키와 정렬식이 하나의 mapper graph를 이루므로 개별 class가 아니라 함께 이동했습니다.
watch application·HTTP·worker와 예약·관측·운영 consumer는 canonical owner를 직접 사용하고, 중앙
`models.py`는 기존 import와 Alembic 전체 metadata bootstrap을 위해 같은 다섯 class와 `utcnow`를 exact
alias로만 노출합니다. `WatchCandidate.registration_evidence`는
`timetable_management/models.py`의 `TimetableSeatEvidence` canonical mapper를 직접 가리키며, 어떤 import
순서에서도 table과 mapper는 한 번만 등록됩니다. 이 경계 이동은 기존 table·column·constraint·index·FK·
default·enum 저장값·relationship·transaction 계약을 바꾸지 않습니다.

## 인증과 비밀값

기본값은 로컬 로그인(`AUTH_MODE=local`)입니다. `admin_auth/sso_policy.py`는 기존 관리자 행의 암호화된 웹 설정이 있으면 해당 설정을 우선합니다. 저장된 설정을 해독하거나 검증할 수 없으면 접근을 차단합니다. 전환하지 않은 로컬 설치에는 OIDC 공급자가 필요 없습니다.

관리자 전용 `GET /api/v1/auth/sso/settings`는 비밀값과 관리자 식별자를 제외한 설정과 변경 검사용 `revision`을 반환합니다. 같은 경로의 `POST`는 세션, HTTPS 출처, CSRF 토큰과 `revision`을 확인합니다. `sso_proof.py`는 설정 변경 요청을 브라우저와 세션에 연결해 Redis에 암호화하고 최대 300초 동안 한 번만 사용합니다. 비활성 연결 정보만 저장할 때는 외부 인증을 요청하지 않습니다. 로그인 방식을 바꾸거나 활성 설정을 수정할 때는 본인 확인 후 관리자 행과 세션을 다시 확인하고 설정 저장과 세션 폐기를 한 트랜잭션으로 처리합니다.

`POST /api/v1/auth/oidc/start`는 발급자의 Discovery 문서에서 인증 주소를 확인하고 브라우저에 연결된 일회용 요청과 시작 시각을 Redis에 저장합니다. `GET /api/v1/auth/oidc/callback`은 발급자와 요청을 확인한 뒤 PKCE로 코드를 교환합니다. 서비스 워커는 이 콜백을 미리 요청한 경우 응답을 그대로 전달해 일회용 코드를 두 번 보내지 않습니다. 인증 응답은 캐시하지 않습니다.

일반 로그인과 설정 확인은 서로 다른 임시 쿠키와 Redis 키를 사용합니다. SSO를 끄면 로그인 시작과 백채널 로그아웃을 닫고 콜백에서는 관리자가 시작한 설정 확인만 처리합니다. `POST /api/v1/auth/oidc/backchannel-logout`은 서명된 요청의 재사용 방지 기록과 세션 폐기를 같은 트랜잭션으로 처리합니다. 콜백은 관리자 행을 잠근 뒤 로그인 시작 시각과 로그아웃·서버 복구 기록을 대조합니다.

`oidc_tokens.py`는 ES512 서명과 클레임을 검증합니다. `oidc_sessions.py`는 갱신 토큰을 한 요청만 선점하도록 합니다. 갱신 중에는 `verify_before`에 선점 시각을 기록합니다. 갱신 결과를 저장하거나 실패한 세션을 폐기할 때는 세션 ID와 선점 시각을 함께 확인합니다. 로그아웃한 세션은 복원할 수 없습니다. SSE도 매 조회 전에 권한을 다시 확인하며 SSO 설정을 해독하지 못하면 연결을 닫습니다. [OIDC 운영 조건과 권한 회수](OIDC.md)를 참고하세요.

- 관리자 비밀번호는 Argon2id 해시로 저장합니다.
- 철도 계정과 알림 채널의 비밀값은 애플리케이션 키로 암호화합니다.
- 세션 쿠키는 HttpOnly와 SameSite 정책을 사용합니다. `AUTH_COOKIE_SECURE=true`이면 Secure를 붙이되, 평문 HTTP
  loopback 같은 출처 요청에는 붙이지 않습니다. 이 요청은 같은 컴퓨터 밖으로 나가지 않고, 일부 브라우저는 평문
  HTTP로 받은 Secure 쿠키를 저장하지 않아 로컬 로그인이 풀리기 때문입니다.
- 상태 변경 요청은 출처(Origin)와 CSRF 값을 확인합니다. 출처는 `AUTH_ALLOWED_ORIGINS`에 있거나, 브라우저가
  요청한 자기 loopback 주소(`127.0.0.0/8`·`localhost`·`::1`의 Host)와 정확히 같아야 합니다(`auth.loopback_same_origin`).
  설치 프록시는 loopback에만 열리고 Host를 그대로 넘기므로, 원격 HTTPS 접속을 켠 설치에서도 같은 컴퓨터의
  로컬 주소를 쓸 수 있습니다. 브라우저가 `Sec-Fetch-Site`를 보내면 `same-origin`이어야 합니다. 다른 포트·다른
  이름·DNS 재바인딩 이름·LAN 주소는 이 예외에 들지 않습니다.
- 비밀번호, 쿠키, 토큰, 결제정보를 URL·로그·이벤트에 넣지 않습니다.

SSO 설정 요청과 응답 스키마는 `admin_auth/sso_settings.py`에서 관리합니다.
기존 관리자 인증의 HTTP schema 3개와 `AdminAccount`·`AdminSession` mapper는 각각
`admin_auth/schemas.py`, `admin_auth/models.py`가 canonical owner입니다. 중앙 `schemas.py`와
`models.py`는 기존 import 경로 호환을 위해 같은 클래스 객체만 다시 노출하며 새 선언이나 subclass를 만들지
않습니다. 인증 route, UI 설정과 관찰 주기 application은 canonical owner를 직접 import합니다. 현재 전체
ORM metadata bootstrap은 main과 Alembic이 중앙 `models.py`를 먼저 import하는 기존 계약을 유지하므로,
개별 feature model만 import한 부분 registry로 `create_schema()`를 호출하지 않습니다.

검증된 철도 계정 로그인 뒤 감시 재개 정책은
`provider_account_management/auth_recovery_application.py`가 소유합니다. 인증으로 중단된 작업을 row lock
아래 다시 확인하고 최신 전이·예약 시도 근거가 맞는 후보만 복구하며, 계정 갱신 호출자가 같은 transaction에서
최종 commit합니다. 인증 복구는 불확실한 예약 시도 fence를 삭제하거나 새 시도로 재무장하지 않습니다. `UNKNOWN`의 공식 부재 2회와 그보다 새로운 공식 좌석 관측에 따른 제한된 복구 episode는 별도 예약 정책 경계만 소유합니다.
provider account application과 canonical provider session runtime의 watch 복구 조립은
`provider_account_management/auth_recovery_runtime.py`가 feature-owned transition runtime을 주입하며,
중앙 `services.py`를 경유하지 않습니다. 순환 의존을 피하기 위한 호출 시점 local import는 유지합니다.
계정 application은 자격증명을 암호화한 뒤 이 runtime을 호출하고 watch 복구와 계정 write를 같은
transaction에서 commit합니다. 최초 insert의 uniqueness race나 복구 중 autoflush가 `IntegrityError`를
일으키면 rollback 뒤 generation conflict로 닫으며, 취소와 그 밖의 DB·crypto 오류는 caller session 경계를
숨기지 않고 그대로 전파합니다. 예약 결과가 더 오래된 credential generation을 가리키면 최신 계정의 인증
상태와 마지막 성공 시각을 강등하지 않습니다.
예약 실행 중 provider 인증 상태를 갱신하는 transaction adapter는
`provider_account_management/reservation_runtime.py`가 소유합니다. 이 adapter는 주입된 persistence port에
동일한 credential generation을 전달하고 `commit=False`를 강제하여 예약 상태와 인증 metadata가 외부 예약
UoW에서 함께 commit 또는 rollback되게 합니다. row lock·generation fence·flush는 persistence 구현이 계속
소유하며, worker의 기존 이름은 현재 module-global persistence를 주입하는 compatibility wrapper로만
남습니다.

관측 winner를 예약 실행 입력으로 바꾸는 bridge는 `reservations/execution_runtime.py`가 소유합니다. 이
모듈은 observations 구현을 import하지 않고 예약에 필요한 13개 필드의 structural contract만 요구하며,
`priority`를 제외한 값을 재해석 없이 `ReservationExecutionTarget`으로 복사해 canonical
`execution_application.py`를 한 번 호출합니다. nullable `arrival_at`·`reservation_episode_key`, datetime 객체와
provider identity를 그대로 보존하고, episode key가 없더라도 bridge에서 조기 종료하지 않습니다. DB UoW와
provider 오류 정규화는 execution application, 공유 adapter의 lease·drain·close는
`observations/group_runtime.py`가 계속 소유합니다. `worker._reserve_winner`는 기존 private 호출 계약을 유지하며
호출 시점의 `SessionFactory`와 callback으로 dependencies를 조립하는 compatibility wrapper만 남습니다.

철도 계정의 persistence mapper는 `provider_account_management/models.py`의 `RailProviderAccount`가
canonical owner입니다. 계정 저장과 provider runtime, 관찰 재인증, 예약 실행·reconciliation은 feature
model을 직접 사용하고 중앙 `models.py`는 기존 import와 Alembic metadata bootstrap을 위해 같은
class·Table·mapper 객체만 alias로 노출합니다. feature model은 중앙 model hub나 HTTP·runtime을 역참조하지
않으며, 계정 암복호화·인증 상태·credential generation fence 정책은 같은 bounded context의
`provider_account_management/application.py`에 있습니다.

watch 상태 전이는 `watch_management` 안에서 책임을 나눕니다. `transition_policy.py`는 허용·거절·no-op을
결정하고, `transition_application.py`는 호출자 transaction 안에서 history·idempotency·outbox·알림을
원자적으로 추가합니다. `transition_command_application.py`는 stale identity-map 값을
`populate_existing=True`로 갱신하는 watch row lock과 성공 시 commit→refresh UoW를 소유하며 transport 오류는
알지 못합니다. `transition_runtime.py`는 실제 idempotency·provider capability·outbox·notification port를
조립합니다. HTTP는 command의 not-found·rejected 오류만 각각 404·409로 변환하고, worker는 commit하지 않는
configured transition을 dependency로 사용합니다. 중앙 `services.py`의 두 함수는 기존 import와 호출 시점
monkeypatch 계약을 위한 compatibility wrapper로만 남습니다.

단건 watch 조회는 `watch_management/lookup_application.py`가 canonical owner입니다. 호출자가 제공한 session에서
`get`을 한 번 수행하고 같은 ORM identity를 반환하며, not-found는 transport-independent 오류로 알립니다.
commit·rollback·refresh·lock·projection은 소유하지 않아 PATCH·transition command·DELETE의 기존 UoW 의미를
바꾸지 않습니다. watch HTTP는 owner를 직접 호출해 오류만 기존 404로 변환하고, 중앙 `services.find_watch`는
외부 import 호환을 위해 같은 404 계약을 제공하는 얇은 wrapper로 남습니다.

운영사별 circuit의 최초 행 조회·생성은 `provider_circuit/application.py`가 소유합니다. 기존 행은 상태와
세대를 바꾸지 않고 반환하고, 없는 행은 호출자가 소유한 transaction 안의 savepoint에서 `CLOSED`로
초기화합니다. 잠금이 필요한 관측·예약 흐름은 같은 owner에 `lock=True`를 전달하며, 동시 생성 충돌 뒤에는
같은 쿼리로 기존 행을 다시 확인합니다. 이 경계는 초기 행 persistence만 담당하며
`OPEN`·`HALF_OPEN`·`MANUAL_HOLD` 상태 전이나 자동 복구 정책을 새로 정의하지 않습니다. 현재 회귀 테스트는
savepoint·SQL 잠금·충돌 재조회 계약을 검증하지만 실제 PostgreSQL 두 세션의 동시 INSERT 경쟁까지 증명한
것은 아닙니다.

`ProviderCircuit` ORM mapper는 `provider_circuit/models.py`가 canonical owner입니다. application과 운영
요약·관찰·예약 실행은 feature model을 직접 import하고, 중앙 `models.py`는 기존 import 경로를 위해 같은
class·Table·mapper 객체만 alias로 노출합니다. 전체 metadata bootstrap은 중앙 `models.py`를 먼저 import하는
기존 계약을 유지합니다.

외부 provider 실행 임대는 `provider_execution` bounded context가 소유합니다. `contracts.py`는 관찰 group과
예약 reconciliation이 공유하는 grant·service·획득 Protocol, `models.py`는 `ProviderExecutionLease` mapper,
`lease_application.py`는 acquire·renew·release·current 확인과 호출자 transaction 안의 row-lock fence를
담당합니다. 획득 정책은 KORAIL·SRT의 `anonymous/public` scope, 시도마다 새 owner token 1개, 입력 시각부터
정확히 5분인 만료를 유지합니다. takeover마다 단조 증가하는 fencing token을 발급하고, provider에서 얻은
상태를 저장하는 transaction이 같은 임대 행을 잠가 현재 owner인지 확인하므로 만료된 실행자가 새 owner의
관측·예약 결과를 덮지 못합니다. worker의 `_acquire_execution_lease`는 현재 `SessionFactory`를 주입하는 얇은
조립점으로 남고, 기존 `provider_execution_lease.py`와 중앙 `models.py`는 canonical 함수·class·Table·mapper와
같은 객체만 호환용으로 다시 노출합니다.

중단된 예약 호출의 stale `PENDING` 결과 복구는
`reservations/stale_attempt_recovery_application.py`가 소유합니다. 5분 cutoff에 도달한 attempt와 연결된
candidate·watch만 `FOR UPDATE OF ... SKIP LOCKED`로 잠그며, joined-load되는 nullable registration evidence는
잠금 대상에서 제외합니다. 선택된 attempt는 재시도 가능 실패가 아니라 결과 불명인 `UNKNOWN` fence로
완결하고, watch 상태에 맞춰 candidate를 관측 또는 만료 상태로 복구한 뒤 웹이 소비하는 표준 수동 확인
result outbox와 함께 한 번만 commit합니다. 이 DB-only sweep은 provider adapter 생성·arming보다 먼저 실행하며,
단일 rail worker가 provider 호출에 묶이거나 외부 알림 발송이 지연된 경우에도 전용 `maintenance` 큐와
`maintenance-worker`의 30초 주기 독립 task가 같은 복구를 수행합니다. 빈 sweep은 commit하지 않으며 예외를
별도로 rollback하거나 번역하지 않습니다. 현재 SQL·상태
회귀는 이 계약을 고정하지만 실제 PostgreSQL 두 세션의 `SKIP LOCKED` 경쟁까지 증명한 것은 아닙니다.

자세한 운영 설정은 [설치·운영 가이드](OPERATIONS.md)를 참고하세요.

## 코드 위치

```text
apps/web/                       화면과 브라우저 동작
apps/api/                       API, 도메인 정책, 작업 처리
apps/korail-browser-companion/  기존 설치 호환을 위한 단발성 가져오기 도구
infra/                          프록시, 관측, 백업 구성
scripts/                        운영과 검증 스크립트
docs/                           사용자·운영·개발 문서
```

웹 코드는 `app → features → api/domain/shared` 방향으로 의존합니다. API는 진입점, 애플리케이션 서비스, 도메인 정책, 외부 구현을 구분합니다. 세부 작성 규칙은 [코드 작성 규칙](CODE_CONVENTIONS.md)을 따릅니다.

화면에 표시하는 릴리스 정보는 `apps/web/src/shared/lib/appRelease.ts` 한 곳에서 관리하고, 앱 셸 푸터인 `shared/ui/ReleaseFooter.tsx`가 버전과 업데이트 날짜를 요일과 함께 보여 줍니다. 요일은 저장된 `YYYY-MM-DD` 값에서 UTC 자정 기준으로 계산하므로 실행 환경의 시간대가 표시를 바꾸지 않고, 달력에 없는 날짜는 요일을 지어내지 않고 날짜 원문만 보여 줍니다. 저장소 루트 `CHANGELOG.md` 맨 위 항목과 값이 다르면 `apps/web/tests/appRelease.test.ts`가 실패하므로 화면 버전과 업데이트 노트는 항상 같은 배포를 가리킵니다.
