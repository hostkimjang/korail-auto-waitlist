# Rail Waitlist API

개인용 KORAIL·SRT 예약 대기 보조 서비스의 FastAPI 백엔드입니다. 단일 관리자만을
전제로 하며 사용자, 소유자, 조직, 권한 모델을 만들지 않습니다.

## 안전 경계

- 공식 provider는 [TAGO 열차정보 API](https://www.data.go.kr/data/15098552/openapi.do)의
  역 목록과 시간표만 조회합니다. 서비스 키가 없으면 합성 결과를 만들지 않습니다. 역 목록은 릴리스에
  포함된 검토 스냅샷으로 대체하고(`catalog_origin=bundled_snapshot`), TAGO 시간표 대체 경로는 `503`으로 닫습니다.
- 합성 시간표와 예약 상태 전이는 `mock` provider에서만 제공합니다.
- 환경변수가 없는 `Settings`의 `EXPERIMENTAL_RAIL_ENABLED` 기본값은 `false`로 fail-closed합니다.
  저장소의 `.env.example`은 표준 Compose 운영을 위해 `experimental-rail`과 KORAIL Chromium·SRT provider
  sidecar의 좌석 감시 gate를 명시적으로 켭니다. 예매 capability는 별도 운영사 gate까지 충족될 때만
  열립니다. CAPTCHA 우회, 자동 결제, 프록시/IP/계정 회전 기능은 없습니다.
- KORAIL·SRT 철도 계정은 `회원번호 / 이메일 / 휴대전화` 방식과 ID·비밀번호를 암호화해 저장합니다. 저장 전에 로그인만 한 번 확인하고 성공한 값만 commit하며, 원문 credential·cookie·세션은 API 응답과 로그에 노출하지 않습니다.
- 카드, CVC, 간편결제·결제 인증정보를 위한 데이터 모델은 없습니다.
- 알림 채널 secret은 암호화해서 저장하고 API 응답과 로그에는 돌려주지 않습니다.
- webhook은 HTTPS만 허용하고 loopback·사설망·link-local·메타데이터 주소와 해당 주소로
  해석되는 DNS 결과를 전송 직전에 차단합니다. redirect도 따르지 않습니다.

## 단일 관리자 인증

기본 로그인 방식은 `local`입니다. `GET /api/v1/auth/status`의 `auth_mode`는 현재 적용 중인 로그인
방식(`local` 또는 `oidc`)을 나타냅니다. 두 방식 모두 같은 관리자 계정 한 개를 사용합니다.

### OpenID Connect (OIDC)

- **설정 → 보안**에서 SSO를 켜면 지정한 발급자의 관리자 `sub`와 최상위 그룹 `/railwait_admin`을
  모두 확인합니다. 비밀번호 로그인과 최초 등록은 차단합니다. 공급자 연결에 실패해도 이 제한을 유지합니다.
- 빈 DB에서 `AUTH_MODE=oidc`로 시작하면 API가 비밀번호 없는 관리자 한 명을 만듭니다.
  설치 CLI의 `check_only`는 `already_configured`를 반환하고 비밀번호로 계정을 만드는 요청은 거부합니다.
- 관리자 전용 `GET`·`POST /api/v1/auth/sso/settings`에서 설정을 조회하고 변경합니다. 웹에서 저장한
  값이 환경변수보다 우선합니다. [공급자 요건과 서버 복구 절차](../../docs/OIDC.md)를 확인하세요.

### 로컬 로그인

- 웹에서 첫 ID·비밀번호 등록은 관리자 계정이 하나도 없을 때만 가능합니다. 가입·초대·사용자 API는 없습니다.
- 최초 등록 화면은 기본적으로 닫혀 있습니다. 서버 운영자가
  `AUTH_INITIAL_REGISTRATION_ENABLED=true`로 시작한 동안에만 등록할 수 있으며, 등록 직후 값을
  `false`로 되돌리고 API 컨테이너를 재시작해야 합니다. 이미 계정이 있으면 설정값과 무관하게
  추가 등록은 `409`로 차단됩니다.
- ID는 앞뒤 공백 제거와 소문자 정규화 후 저장하고, 비밀번호는 평문이 아닌 Argon2id hash만 저장합니다.
- 설치 CLI는 migration이 끝난 API 이미지에서 `python -m rail_waitlist.admin_auth.bootstrap`을
  실행해 공개 등록 화면을 열지 않고 최초 관리자를 만듭니다. UTF-8 JSON 객체의 `username`과 `password`를
  표준입력으로 전달하며 입력은 4,096바이트까지 허용합니다. 웹 등록과 같은 자격증명 검증·정규화·Argon2id
  hash·단일 관리자 제약을 사용하고 세션은 만들지 않습니다. 표준출력은
  `{"status":"created"}` 또는 `{"status":"already_configured"}` 한 줄이며, 기존 관리자가 있으면
  ID·비밀번호를 바꾸지 않고 성공합니다. 입력·DB 오류는 원문 없는 고정 오류와 비정상 종료로 처리합니다.
  이 명령은 스키마를 만들거나 철도사 lifecycle을 실행하지 않습니다. 비밀번호를 명령행 인자나 shell 기록에
  넣지 말고 설치 CLI의 숨김 입력을 사용하세요.
- 설치 재개 시에는 정확히 `{"check_only":true}`만 전달해 읽기 전용으로 등록 여부를 확인할 수 있습니다.
  등록돼 있으면 `already_configured`, 없으면 `not_configured` 상태와 종료 코드 0을 반환하므로
  DB 오류와 미등록을 구분합니다. 계정 생성 입력은 `username`·`password` 두 필드만 허용합니다.
- 등록과 세션 생성은 한 트랜잭션으로 처리하며, 이미 관리자가 있거나 동시 등록이 충돌하면 `409`로
  닫습니다. 기존 passkey 설치를 업그레이드한 경우 새 관리자 계정을 최초 1회 등록해야 합니다.

### 세션 보호

- 관리자 세션 쿠키 `rail_admin_session`에는 HttpOnly와 SameSite=Strict를 적용합니다.
  OIDC에는 HTTPS와 Secure 쿠키가 필요합니다. 로그인과 설정 확인에 쓰는 일회용 쿠키에는
  공급자에서 돌아오는 요청을 위해 SameSite=Lax를 적용합니다.
- 관리자 세션으로 설정을 변경할 때는 허용된 `Origin`과 `rail_csrf` 쿠키 값을 담은 `X-CSRF-Token` 헤더가 필요합니다.
- `AUTH_ALLOWED_ORIGINS`, `AUTH_SESSION_SECRET`을 실제 도메인에 맞게
  설정해야 하며, TLS가 없는 개발 환경에서만 `AUTH_COOKIE_SECURE=false`를 사용합니다.

## 관리형 설치와 유지보수 gate

설치 CLI가 제공하는 `RAILWAIT_MANAGEMENT_DIR`가 없으면 기존 API·worker 동작을 유지합니다.
설정돼 있으면 `control/maintenance.json`의 schema 1·closed·generation을 확인하고,
`gate/operation.lock`의 POSIX 공유 잠금을 실제 작업이 끝날 때까지 보유합니다. 파일 누락·잘못된
형식·잠금 접근 실패는 새 작업을 닫습니다. 관리 서비스만 제어 파일을 교체하며 API는 읽기 전용입니다.
예약 결과나 DB의 `UNKNOWN`을 초기화하지 않습니다.

유지보수 중에는 health·로그인·업데이트 관리 요청을 허용하고 일반 API는 `503 maintenance_in_progress`를
반환합니다. SSE는 다음 poll에서 끝나며, 분리된 시간표·역 카탈로그·sidecar 작업과 취소 뒤 계속 실행되는
SRT 스레드도 잠금에 포함합니다. 세션 관리자는 각 startup·주기 실행을 따로 승인받습니다.

컨테이너 안에서 `python -m rail_waitlist.maintenance --status`를 실행하면 schema·closed·generation·drained를
JSON으로 반환합니다. `drained`는 컨테이너 내부의 비차단 배타 잠금으로 확인합니다. Windows·macOS 호스트의
잠금으로 대체하지 않습니다. 현재 DB revision은 별도 `--database-revision` 명령으로 읽으며,
DB 조회·다중 revision·파싱 오류는 원문 없는 오류와 비정상 종료로 처리합니다.

관리자 인증과 CSRF를 적용한 `GET/POST /api/v1/system/update`,
`GET /api/v1/system/update/jobs/{id}`는 관리 서비스와 파일 IPC로 연결됩니다. API는 heartbeat 10초·catalog
30분 유효성을 확인하고, POST의 target·plan이 현재 정보와 같을 때만 인증된 요청 파일을 원자적으로
만듭니다. 인증 token은 API 전용 `RAILWAIT_UPDATE_TOKEN_FILE`로 읽고 응답·로그에 포함하지 않습니다.
설치되지 않은 관리 서비스, 오래된 정보, 달라진 계획은 업데이트 실행을 허용하지 않습니다.

같은 보호를 적용한 `GET/POST /api/v1/system/settings`는 웹의 서버 설정 화면을 제공합니다. GET은 관리 서비스가
게시한 `status/settings.json`을 엄격히 검증하고, 그 `manager_started_at`이 살아 있는 heartbeat와 같을 때만 허용한
12개 항목·가린 원문·지문을 돌려줍니다. 비밀값 항목은 설정 여부만 반환합니다. POST는 허용한 항목 값 또는 가린 원문
하나를 검증해 `requests/<id>.settings.json`을 원자적으로 쓰고 `202`를 반환합니다. 관리 서비스가 없거나 오래되었으면
`503 settings_manager_unavailable`·`409 settings_manager_upgrade_required`, 화면이 본 지문이 바뀌었으면
`409 settings_changed`를 반환합니다. 본문 검증 오류는 `422 request_validation_failed`로만 답해 입력값을 되돌려 주지
않습니다. 작업 진행은 `GET /api/v1/system/update/jobs/{id}`로 조회하며, 두 경로 모두 유지보수 gate가 닫혀도 응답합니다.

## 개발

Linux Bash:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
export DATABASE_URL='sqlite+aiosqlite:///./dev.db'
export AUTO_CREATE_SCHEMA=true
python -m uvicorn rail_waitlist.main:app --reload
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[test]"
$env:DATABASE_URL="sqlite+aiosqlite:///./dev.db"
$env:AUTO_CREATE_SCHEMA="true"
.venv\Scripts\python -m uvicorn rail_waitlist.main:app --reload
```

운영에서는 `DATABASE_HOST/PORT/NAME/USER/PASSWORD`와 `REDIS_URL`,
32바이트 이상의 `SECRET_ENCRYPTION_KEY`를 환경 변수로 지정하고 컨테이너 시작 전에
`alembic upgrade head`를 실행합니다.

TAGO는 `TAGO_SERVICE_KEY`를 사용합니다. Web Push VAPID private/public
키는 각각 `WEBPUSH_VAPID_PRIVATE_KEY`, `WEBPUSH_VAPID_PUBLIC_KEY` 환경 변수로 전달하며,
`WEBPUSH_VAPID_SUBJECT`에는 실제 연락 가능한 `mailto:` 또는 HTTPS URI를 사용합니다. private key를 알림 채널 요청에 넣지 않습니다.
새 VAPID 키는 한 줄 base64url 형식을 권장합니다. 기존 PEM private key를 옮길 때는
`WEBPUSH_VAPID_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"`처럼
줄바꿈을 `\n`으로 이스케이프하면 런타임에서 PEM 줄바꿈으로 복원합니다.
private/public key는 반드시 같은 P-256 키 쌍이어야 하며, 기존 브라우저 구독을 유지하려면 배포 때 재생성하지 않습니다. 생성·교체와 보안 컨텍스트 절차는 [시작하기](../../docs/GETTING_STARTED.md#web-push를-사용할-때선택)를 따릅니다.

가상환경을 활성화한 뒤 Celery worker와 beat는 각각 다음 명령으로 실행합니다.

```console
celery -A rail_waitlist.worker.celery_app worker --loglevel=INFO --concurrency=1
celery -A rail_waitlist.worker.celery_app beat --loglevel=INFO
```

## API 계약

- `GET /api/v1/providers`, `GET /api/v1/stations`, `GET /api/v1/timetables`
- `POST/GET/PATCH/DELETE /api/v1/watches`
- `POST /api/v1/watches/{id}/start|pause|cancel`
- `GET/POST/PATCH/DELETE /api/v1/notifications/channels`
- `POST /api/v1/notifications/channels/{id}/test-send`
- `GET /api/v1/events` (SSE, `Last-Event-ID` 지원)
- `GET /api/v1/auth/status`, `POST /api/v1/auth/register|login|logout`
- `GET /api/v1/notifications/web-push/public-key`
- `GET /metrics`, `/healthz`, `/readyz`

auth와 health를 제외한 `/api/v1` API는 관리자 세션이 필요합니다. 공식 provider capability의
`official_waitlist_link=false`는 TAGO가 예약대기 자동 API를 제공한다는 뜻이 아님을 명시합니다.
새 대기 웹이 생성 직후 start API를 호출해도 운영사별 세 환경변수 opt-in이 모두 켜지지 않으면
KORAIL·SRT의 `seat_monitoring=false`를 유지합니다. 승인된 관측 adapter와 3중 opt-in이 있을 때만
`seat_monitoring=true`가 되며, `reservation_once`는 별도 운영사 gate, 로그인 확인된 활성 계정,
작업별 `reserve_once_before_payment` 정책까지 모두 충족할 때만 true가 됩니다. 이 경로의 예약 호출은
후보별 DB 고유 fence 아래 한 번만 실행하고 결제 전에 멈추며 자동 결제는 제공하지 않습니다. timeout·취소·만료처럼 결과가 불명확하면 같은 예약 요청을 재호출하지 않고 공식 예약 내역의 수동 확인으로 전환합니다.

`GET /api/v1/stations?provider=korail|srt`는 TAGO 도시·역 목록의 조회 identity와
[KORAIL 공개 역 안내](https://www.korail.com/public/st_info/station_data.json)의 현재 역을 대조해 반환합니다.
두 원천의 이름이 다른 경우에는 공개 자료로 확인한 명시적 등가만 연결합니다. 기존 개명·표기 대응인
`김천(구미)`/`김천구미`, `여수엑스포`/`여수EXPO`, `신경주`/`경주`와 함께
`울산`/`울산(통도사)`, `진부`/`진부(오대산)`을 같은 역으로 연결합니다. API에는 KORAIL의 현재 표시명과
TAGO `node_id`를 함께 반환합니다. 괄호를 일괄 제거하는 추측 매칭은 `판교(경기)`와 `판교(충남)`처럼
실제로 다른 역을 합칠 수 있어 사용하지 않습니다. 웹 역 검색은 현재 표시명과 검토된 이전 이름을 모두
검색어로 받아 개명 뒤에도 기존 검색 습관을 보존합니다.
TAGO의 도시별 역 목록에는 없지만 같은 TAGO 시간표 API에서 현재 `depPlaceId`·`arrPlaceId`로 작동하는 것이
실조회로 확인된 `평택지제=NATH30536`, `군위=NAT023073`은 검토된 보정 identity로 추가합니다. 각각 KORAIL
역 코드 `0553`, `0548`도 현재 공개 역 안내와 정확히 일치할 때만 활성화합니다. 공식 목록에서 역이 사라지면
보정을 사용하지 않고, 같은 이름의 다른 TAGO ID나 같은 ID의 다른 이름 또는 KORAIL 코드 변경이 나타나면
자동 선택하지 않고 갱신을 실패 처리합니다. KORAIL 4자리 역 코드는 TAGO node ID 대신 사용하지 않습니다.
응답은 `catalog_scope=intercity_station_guide_intersection`,
`provider_membership=not_verified_by_source`이며, 이 필터는 화면에서 역을 찾기 위한 기준이지
운영사 소속이나 선택 날짜의 실제 운행 증거가 아닙니다.
`catalog_origin`은 목록을 어디서 받았는지 구분합니다. `collected`는 이 설치본이 TAGO와 KORAIL 역 안내에서
수집해 DB 스냅샷에 저장한 목록, `bundled_snapshot`은 API 패키지에 포함된 검토 스냅샷
(`timetable_management/data/bundled_station_catalog.json`), `mock`은 데모 목록입니다. 내장 스냅샷의
`source`는 원래 수집원인 `TAGO`이고 `retrieved_at`은 응답 시각이 아니라 스냅샷을 수집한 시각입니다.
기본값이 있는 추가 필드라 이전 클라이언트는 무시해도 되며, 웹은 이 필드가 없는 이전 응답을 `collected`로
해석합니다.

migration `0007`의 PostgreSQL 스냅샷은 TAGO 원본과 검토된 보정을 합친 조회 identity 목록, 화면용
교집합을 함께 저장합니다. 조회 identity는 시간표 요청의 node ID·역명 검증을 hydrate하고 API 응답에는
화면용 교집합만 사용합니다.
신선한 스냅샷으로 재시작하면 상류 호출이 없고, 24시간이 지난 스냅샷은 즉시 반환하면서 DB lease를
획득한 한 replica가 갱신합니다. lease owner와 유효 시간으로 늦은 쓰기를 fencing하며, 갱신 실패·빈
응답·손상 응답은 마지막 정상 스냅샷을 덮지 않습니다. 정상 DB 스냅샷이 없을 때 `TAGO_SERVICE_KEY`가
비어 있으면 TAGO를 호출하거나 lease를 잡지 않고 내장 스냅샷을 바로 반환합니다. 키가 있으면 수집을 먼저
시도하고, 실패하거나 대기 시간(65초)을 넘기면 원본 목록 대신 내장 스냅샷을 반환합니다. 내장 스냅샷은
DB에 저장하지 않으므로 다음 요청과 키를 설정한 뒤의 재시작은 기존 수집 경로로 다시 TAGO를 조회합니다.
키가 없으면 오래된 DB 스냅샷도 백그라운드 갱신 없이 그대로 사용합니다. 내장 스냅샷 파일이 없거나 계약을
어기면 `503`으로 닫습니다. 화면 목록에서는 광운대·노량진·신도림·
서빙고·왕십리·옥수를 제외하고 KORAIL 역 안내의 서울·수서·대전·부산 sentinel을 검증합니다.
이름 등가와 검토된 identity 보정 정책도 애플리케이션 스냅샷 schema의 일부입니다. schema version 4와
migration `0041`의 새 행 기본값은 이전 누락 snapshot을 무효화해 다음 요청에서 두 원천을 다시 수집합니다.
기존 행의 version은 억지로 올리지 않아 보정 전 payload를 새 정책으로 잘못 재사용하지 않습니다.

내장 스냅샷은 실행 중인 설치의 `station_catalog_cache` 행을 읽기 전용으로 내보낸 JSON에서
`scripts/build_bundled_station_catalog.py`로 다시 만듭니다. 스크립트는 노드 ID 중복, 화면 목록 ⊆ 조회
identity, 빈 목록, TAGO·KORAIL 역 안내 출처와 수집 시각을 검증한 뒤에만 파일을 바꾸며, 내보내기 명령은
스크립트 docstring에 있습니다. station catalog schema version을 올리면 내장 스냅샷도 같은 version으로
다시 만들어야 하며, 그 전에는 계약 테스트가 실패합니다.

`GET /api/v1/timetables`의 KORAIL·SRT 요청에는 `origin_node_id`와 `destination_node_id`가 모두
필수입니다. 역명과 ID 쌍을 공식 카탈로그로 검증한 뒤에만 TAGO를 조회하며, 누락·동일 ID·이름 불일치는
`422`로 닫습니다. 이름만 받는 조회는 외부 요청이 없는 `mock`에만 허용합니다. 같은 역 ID·날짜의
KORAIL·SRT 동시 요청은 provider와 무관한 원본 시간표 캐시와 single-flight를 공유해 TAGO 원본 조회를
한 번만 수행한 뒤 KORAIL은 KTX 계열, SRT는 SRT 계열로 각각 필터링합니다. 이 캐시도 현재 API 프로세스
메모리 기준입니다.

쓰기 요청은 선택적으로 `Idempotency-Key` 헤더를 받을 수 있습니다. 동일 키와 동일 작업은
기존 결과를 재사용하며, 다른 작업에 키를 재사용하면 `409`를 반환합니다.

## 검증

Linux Bash:

```bash
. .venv/bin/activate
python -m pytest
```

Windows PowerShell:

```powershell
.venv\Scripts\python -m pytest
```
