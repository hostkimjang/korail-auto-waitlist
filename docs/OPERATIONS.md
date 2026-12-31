# 설치·운영 가이드

이 문서는 레일웨잇을 직접 운영할 때 필요한 명령과 확인 방법을 정리합니다. 처음 설치한다면 [시작하기](GETTING_STARTED.md)를 먼저 읽으세요.

## CLI 관리형 설치와 업데이트

## 작업 관리 규칙
- Kanban 카드의 작업 상태를 변경할 때는 반드시 승인 근거(예: 채팅 코멘트 번호 또는 @멘션)를 카드 코멘트로 남겨야 합니다. 이는 워커가 "승인 대기"로 잘못 판단하여 작업을 재차 block하는 것을 방지하기 위함입니다.

설치 방법별 설치·업데이트 명령은 다음과 같습니다. 이 절의 나머지는 CLI 관리형 설치의 세부 동작이며, Git 설치의
 업데이트 절차는 [Git으로 새 버전 받아 재가동하기](#git으로-새-버전-받아-재가동하기)에 있습니다.

| 설치 방법 | 설치 | 업데이트 | 상태 |
| --- | --- | --- | --- |
| Git + Docker Compose | [시작하기](GETTING_STARTED.md) | `git pull --ff-only origin main` 뒤 `ops.sh experimental` 또는 `ops.ps1 experimental` | 사용 가능 |
| CLI + 로컬 패키지 | `railwait install --package <패키지> --trust-key <공개키>` | `bash scripts/update-local-install.sh --path <설치 폴더>` 또는 `railwait update --package … --trust-key …` | 사용 가능. 스크립트는 macOS에서 확인, Linux 호스트는 미확인 |
| CLI + 공식 서명 릴리스 | `railwait install` | 웹 **설정 → 로그·진행 상태 → 앱 업데이트** 또는 `railwait update` | 사용 가능(1.4.3부터) |

`railwait install` 또는 `railwait setup`의 다섯 단계 마법사에서 필수 프로그램 설치, 앱·관리자 설정,
자동 시작과 선택적인 Tailscale HTTPS 연결을 이어갈 수 있습니다. Windows·macOS 대화형 실행에서는 없는
Docker Desktop·Tailscale의 공식 패키지를 내려받아 배포자 서명을 확인하고 실제 OS 설치 창을 엽니다.
Windows의 WSL 준비가 부족하면 설치·업데이트를 이어갑니다. 약관·시스템 권한·VPN·SSO는 해당 창에서
직접 처리하며 재부팅 필요 상태에서는 멈추고 다음 Windows 로그인 때 설치 창을 한 번 재개하도록 등록합니다.
CLI가 재부팅을 실행하지는 않습니다. 원본 실행 파일·로컬 패키지·입력 파일을 보존해야 하며 등록 실패나
stdin 입력에서는 수동 재개를 안내합니다. 기존 Lima 등의 로컬
Docker context와 설치된 도구를 재사용하고, Linux·비대화형 실행은 필수 도구를 먼저 준비합니다.
`--plain`으로 안정적인 일반 텍스트 출력을,
`railwait preview`로 상태를 변경하지 않는 설치 화면 예시를 볼 수 있습니다.

새 대화형 설치의 기본값은 Tailscale HTTPS, 보안·알림 키 자동 생성, 자동 예매 켜기입니다. 관리자 계정과
선택 항목인 TAGO 키(Enter로 건너뜀) 외의 질문은 생략하며 완료 후 브라우저를 엽니다. 직접 키 입력·접속
선택·자동 예매 끄기는 `--custom`, 로컬 전용은 `--access local`로 선택합니다. TAGO 키는 설치한 뒤
`railwait configure`로 넣을 수도 있습니다. 기존 설치와 비대화형 명령의 접속 기본값은 바꾸지 않습니다.
Docker 최초 실행과 Tailscale 초기화·로그인·기기 승인은 최대 5분 자동 확인하며 Enter로 재확인하지 않습니다.
첫 로그인은 공식 인증 페이지를 한 번 열고 사용자 입력을 기다립니다.

OS 설치가 시작된 후에는 그 창에서 완료하거나 취소해야 합니다. CLI는 시스템 설치가 끝나기 전에 다운로드
파일을 지우지 않습니다. macOS 설치 디스크를 안전하게 해제하지 못하면 경로를 보존하고 알립니다. 재실행은
기존 프로그램의 상태부터 확인하므로 정상 설치를 반복하지 않습니다. 지원 OS·WSL·수동 설치 요구사항은
[CLI 안내](../apps/cli/README.md#필수-프로그램-설치),
[Docker Windows](https://docs.docker.com/desktop/setup/install/windows-install/),
[Docker macOS](https://docs.docker.com/desktop/setup/install/mac-install/),
[Tailscale 다운로드](https://tailscale.com/download)를 확인하세요.

기존 관리형 설치에 `railwait install --path <경로> --access tailscale --open`을 실행하면 계정·API 키를
다시 묻지 않고 원격 접속 설정을 이어갑니다. Tailscale 로그인은 `NeedsLogin`일 때만 옵션 없는 `up`으로
시작하며 기존 프로필을 전환하지 않습니다. 초기화·오프라인 상태는 준비 상태 재확인·연결 복구를 안내하고,
이미 연결된 노드는 그대로 사용합니다. 기존 Serve 경로를 피한 포트를 선택하고, 암호화 백업·
종료 대기·앱 재시작 후 해당 HTTPS origin과 보안 쿠키를 적용합니다. 이후 다른 기기는 표시된 HTTPS
주소로 로그인합니다. 이 컴퓨터에서는 앱 1.4.5부터 로컬 주소로도 로그인하고 저장할 수 있으며, 1.4.4 이하는 HTTPS
주소에서 로그인해 **앱 업데이트**를 적용합니다. Funnel·전역 Serve reset·ACL 변경은 하지 않습니다. 같은 호스트의 다른
Railwait 설치와 브라우저 쿠키가 겹칠 수 있으므로 병행 로그인은 별도 브라우저 프로필을 사용합니다.

첫 HTTPS 사용에 대한 승인 요청은 검증한 공식 브라우저 페이지로 연결하고 최대 5분간 기다립니다.
사용자는 HTTPS만 승인하며 공개 Funnel을 선택하지 않습니다. 승인 후 기존 노드·경로를 다시 확인합니다.
권한이 부족하거나 시간이 지나면 같은 설치 명령으로 재개합니다. 일회용 승인 주소는 설치 기록에 저장하지 않습니다.

초기 설치의 보안·알림 키는 자동 생성이 기본이며 직접 입력도 지원합니다. 기존 관리형 설치에 같은 경로로
`railwait setup`을 실행하면 계정·앱 보안키는 유지하고 누락된 VAPID 키와 사용할 수 없는 발신자 주소를
백업·작업 종료 대기·서비스 재생성 절차로 보완합니다. 브라우저·OS 알림 권한은 사용자가 직접 허용합니다.

Windows·macOS·Linux의 초기 설정은 `railwait install`로 처리하며, 명령·파일 권한·Docker 사전조건은
[CLI 안내](../apps/cli/README.md)를 참고합니다. 1.4.3부터 서명된 정식 CLI·이미지·배포 묶음을 GitHub Release에
게시합니다. 받는 방법은 [README의 공식 릴리스 설치](../README.md#공식-릴리스로-설치하기)에 있습니다. 개발용 CLI에는
신뢰 공개키가 없으므로 공식 릴리스 설치에 사용할 수 없습니다.

직접 빌드한 이미지를 시험할 때는 `railwait install --package <패키지 폴더> --trust-key <공개키 파일>`로
명시적으로 신뢰한 로컬 패키지를 설치할 수 있습니다. 패키지 생성 절차는
[릴리스 도구 안내](../scripts/releases/README.md)를 따릅니다. 이 경로도 서명·파일 해시·이미지
식별자를 검증하며, 기존 Git 설치와 다른 폴더·포트를 사용합니다. 로컬 설치는 정식 릴리스로
자동 전환하지 않으며 웹의 앱 업데이트와 공식 릴리스 업데이트는 차단됩니다. 재개에 필요한 검증키와 패키지는
설치 폴더의 `.railwait/local-package`에 보존하므로 이미지 묶음의 복사본을 위한 여유 공간도 필요합니다.

로컬 설치의 새 버전은 새 로컬 패키지를 만들어 호스트에서 적용합니다.
`railwait update --path <설치 폴더> --package <새 패키지> --trust-key <공개키 파일> --dry-run`으로 차단 사유가
없는지 확인하고, 출력된 `--target`·`--plan`을 붙여 같은 패키지·공개키로 다시 실행합니다. 이 기능이 들어간
CLI로 실행해야 하며 관리 서비스 실행 파일은 바꾸지 않습니다. CLI의 설정·업데이트 작업은 언제나 설치 기록
(`.railwait/install.json`)과 `releases/<버전>/compose.release.yml`에 고정된 이미지 ID로 서비스를 다시 만듭니다.
따라서 별도 Compose override로 이미지만 바꾼 임시 적용은 다음 작업에서 기록된 버전으로 되돌아가므로, 이 절차로
설치 기록 자체를 새 버전으로 바꿉니다.
임시 적용이 실행 중이면 계획이 `현재 서비스와 이미지가 정상 상태가 아닙니다`로 차단됩니다. 이때는 임시 적용
기록의 되돌리기 절차로 기록된 이미지를 다시 띄워 `railwait status`가 healthy인지 확인한 뒤 계획을 만듭니다.
적용 중 터미널이 끊겨도 작업은 계속되며 결과는 `railwait status --path <설치 폴더> --job <작업 ID>`로 확인합니다.
저장소 커밋을 반영할 때는 `bash scripts/update-local-install.sh --path <설치 폴더>`가 이미지 빌드, 서명 패키지와
CLI 생성, 계획 확인·적용, 상태·HTTP·화면 버전 확인을 한 번에 실행합니다. 동작과 옵션은
[CLI 안내](../apps/cli/README.md#railwait-설치-패키지)에 있습니다.

관리형 설치에서는 웹의 **설정 → 로그·진행 상태 → 앱 업데이트** 또는 `railwait update`를 사용합니다.
관리 서비스가 검증한 대상과 계획만 접수하며, 다운로드 → 새 작업 차단 → 기존 작업 종료 확인 →
DB·설정 암호화 백업 및 복호화 검증 → 앱 교체 → health·digest 확인 → 작업 재개 순서로 실행합니다.
브라우저가 끊겨도 호스트 관리 작업은 유지됩니다. 조회 오류를 성공으로 표시하지 않습니다.

초기 자동 업데이트는 동일 DB revision·설정 schema, 동일 PostgreSQL·Redis 이미지와 릴리스가
명시적으로 허용한 출발 버전으로 제한합니다. 실패·종료 대기 시간 초과 뒤 gate가 닫혀 있으면
`railwait status`로 작업을 확인하고 원인을 해결해야 합니다. 자동 DB rollback·복구 명령은 아직 없으며
`.railwait/backup.env`의 복구키와 Docker `backups` 볼륨의 암호화 백업을 보존합니다.

기존 소스 설치는 아래 Git 절차를 유지합니다. 관리형 `adopt`가 없으므로 기존 경로에 CLI 설치를
덮어쓰지 않습니다. Windows·macOS의 서비스는 로그인 세션과 Docker 실행에 의존합니다.

### 웹에서 서버 설정 바꾸기

CLI 관리형 설치(공식 서명 릴리스·로컬 패키지)는 웹의 **설정 → 서버 설정**에서 설치 폴더 `.env`의 일부를 바꿀 수
있습니다. 이 화면은 1.4.8 이상의 호스트 관리 서비스가 처리합니다. 관리 서비스는 앱 업데이트로 바뀌지 않으므로, 1.4.7
이하 CLI로 설치했다면 화면에 **관리 서비스 교체 필요**가 보입니다. 설치한 컴퓨터에서 처음 설치할 때 쓴 한 줄 설치
명령을 한 번 다시 실행하거나, 새 CLI로 `railwait manager upgrade --path <설치 폴더>`를 실행합니다. 설치 폴더를 직접
골랐다면 한 줄 설치 명령에도 같은 폴더를 넘깁니다. macOS·Linux는 `curl … | sh -s -- --path <설치 폴더>`, Windows는
`$env:RAILWAIT_INSTALL_ARGS = '--path <설치 폴더>'`를 먼저 실행한 뒤 `irm … | iex`를 실행합니다. 데이터와 설정은
그대로 두고 `.railwait/bin`의 관리 실행 파일만 새 버전으로 바꾼 뒤 다시 시작합니다. 진행 중인 업데이트나 설정 변경이
있으면 교체하지 않고 끝난 뒤 다시 실행하라고 안내하며, 새 관리 서비스가 시작되지 않으면 이전 실행 파일로 되돌립니다.
Git 설치에서는 이 화면이 설정을 바꾸지 않고, 저장소를 받은 폴더에서 `.env`를 여는 명령(macOS `open -R .env`, Linux
`nano .env`, Windows `notepad .env`)과 바뀐 값을 반영하는 `ops.sh experimental`·`ops.ps1 experimental` 명령을 복사할
수 있게 보여 줍니다.

| 화면 항목 | `.env` 키 | 적용 방식 |
| --- | --- | --- |
| 자동 예매(KTX·코레일, SRT) | `KORAIL_RESERVATION_ONCE_ENABLED`, `SRT_RESERVATION_ONCE_ENABLED` | 앱 서비스 재시작 |
| 공공데이터포털 열차정보 인증키 | `TAGO_SERVICE_KEY` (입력·지우기만, 값은 표시하지 않음) | 앱 서비스 재시작 |
| 알림 발신자 연락처 | `WEBPUSH_VAPID_SUBJECT` | 앱 서비스 재시작 |
| Android 공식 앱 연결 네 경로와 검증한 앱 버전 | `VITE_*` 여덟 개 | 웹 컨테이너만 다시 만듦 |

앱 연결 값만 바꾸면 웹 컨테이너만 다시 만듭니다. 몇 초면 끝나고 진행 중인 대기와 예매에는 영향이 없으며, 바뀐 값은
화면을 새로고침하거나 설치형 앱을 다시 열면 적용됩니다. 그 밖의 값이 하나라도 바뀌면 앱 업데이트와 같은 순서로
적용합니다. 새 작업을 막고 진행 중인 작업이 끝나기를 기다린 뒤 DB와 기존 `.env`를 암호화 백업하고, 앱 서비스를 다시
시작해 상태를 확인한 다음 작업을 재개합니다. 그동안 1~3분 정도 화면 연결이 끊깁니다.

**알림 발신자 연락처**(`WEBPUSH_VAPID_SUBJECT`)는 브라우저 회사의 웹 푸시 서비스(Google·Mozilla·Apple 등)에 알리는
이 서버 운영자의 연락처입니다. 푸시 서비스가 이 서버의 알림 전송에 문제가 있을 때 연락하는 데만 쓰며 알림 내용이나
받는 사람 화면에는 나오지 않습니다. 설치할 때 원격 접속을 켰다면 이 서버의 HTTPS 주소가, 아니면 `https://github.com`이
자동으로 들어갑니다. 연락받을 메일 주소를 쓰려면 `mailto:me@example.com`처럼 쓰고, 웹 주소는 포트·경로 없는
`https://example.com` 형식만 받습니다. 비우면 `mailto:admin@localhost`를 쓰지만 연락할 수 없는 주소라 권장하지 않습니다.
바꿔도 이미 알림을 켠 기기를 다시 연결할 필요는 없습니다.

**Android 공식 앱 연결**은 설치 기본값이 네 경로 모두 꺼짐입니다. 직접 실기기에서 확인하지 않았다면 **개발자 확인 값
채우기**를 눌러 [보수적 활성 후보](ANDROID_APP_HANDOFF_QA.md#현재-증거에-따른-보수적-활성-후보)를 입력란에 채운 뒤
적용합니다. 코레일 예매(`7.0.0+70000006`)와 SRT 승차권(`2.0.41+150`)을 켜고, 확인이 끝나지 않은 코레일 승차권과 SRT
예매 홈은 끕니다. 버튼은 입력란만 채우므로 적용 전에 바뀐 항목을 확인할 수 있고, 경로마다 개발자가 확인한 버전이나
남은 확인 항목을 함께 보여 줍니다. 이 값은 레일웨잇 릴리스와 함께 갱신되지만 이미 적용한 `.env` 값은 업데이트로
바뀌지 않으므로, 화면에 **지금 값은 개발자 확인 값과 다릅니다**가 보이면 다시 눌러 적용합니다.

1.5.0부터는 화면 아래쪽에 **설정 파일 위치**와 **서비스 다시 시작**이 있습니다. **설정 파일 위치**는 설치 폴더와
`.env`의 전체 경로, 설치한 컴퓨터에서 그 파일을 여는 명령(macOS `open -R`, Windows `explorer.exe`·`notepad.exe`,
Linux `xdg-open`·`nano`, 공통 `railwait open --path <설치 폴더>`)을 복사할 수 있게 보여 줍니다. 브라우저는 설치한
컴퓨터의 폴더를 직접 열 수 없으므로 명령을 복사해 그 컴퓨터의 터미널에서 실행합니다. 경로는 1.5.0 이상 관리 서비스가
게시한 기능 목록에서 읽고, 이전 관리 서비스면 `.env`의 `RAILWAIT_INSTALL_DIR`에서 찾습니다. 이때 OS는 경로
모양(`/Users/`, `/home/`, 드라이브 문자)으로 추정하고, 추정하지 못하면 `railwait open` 명령만 보여 줍니다.

**서비스 다시 시작**은 화면이 응답하지 않거나 좌석 조회·알림이 멈춘 것처럼 보일 때, 또는 `.env`를 직접 고친 뒤 반영할
때 씁니다. 관리 서비스가 지금 `.env`로 Compose 구성 검사를 통과하는지 먼저 확인하고(실패하면 `E_RESTART_ENV_INVALID`로
거부), 새 작업을 막고 진행 중인 작업이 끝나기를 기다린 뒤 PostgreSQL·Redis를 뺀 앱 서비스를 다시 만들고 상태를 확인해
작업을 재개합니다. `.env`와 데이터는 바꾸지 않으므로 백업은 만들지 않습니다. 1~3분 접속이 끊기고 KORAIL에 다시
로그인하므로, KORAIL이 이 로그인을 막으면 [보호 대기](#보호-안내-또는-호출-제한) 동안 KORAIL 좌석 관측이 30분 이상
멈출 수 있습니다. 버튼은 1.5.0 이상 관리 서비스에서만 쓸 수 있고, 이전 관리 서비스면 위의 교체 명령을 안내합니다.
설치한 컴퓨터에서는 `railwait restart --path <설치 폴더>`로 같은 작업을 실행합니다.

관리 서비스는 화면이 보여 준 `.env` 지문과 현재 파일이 같을 때만 적용하므로, 그 사이 CLI나 다른 창에서 설정이
바뀌었으면 거부하고 새 값을 다시 불러오게 합니다. 바꾼 값은 Compose 구성 검사(`config --quiet`)를 먼저 통과해야
합니다. 재시작이나 상태 확인이 실패하면 이전 `.env`로 되돌려 서비스를 다시 시작하고 작업을 `failed`·`rolled_back`으로
남깁니다. 되돌리기까지 실패하면 `recovery_required`로 남으며 `railwait status --path <설치 폴더> --job <작업 ID>`로
확인합니다. 화면에 입력한 인증키는 API가 관리 서비스 요청 폴더에 잠시 쓰고 관리 서비스가 읽자마자 지웁니다. 상태 파일,
작업 기록과 화면에는 남지 않습니다.

같은 화면의 **고급: .env 직접 편집**은 `.env` 전체를 보여 줍니다. 이름에 `PASSWORD`, `PASSPHRASE`, `SECRET`,
`TOKEN`, `PRIVATE`, `IDENTITY`, `CREDENTIAL`, `_KEY`가 들어가거나 `_URL`·`_DSN`으로 끝나는 항목은 비밀값일 수
있어 `••••••`로 가려 보여 주며, 주석으로 남긴 같은 형태의 값도 가립니다. 접속 주소·출처·포트(`SITE_ADDRESS`,
`AUTH_ALLOWED_ORIGINS`, `CORS_ORIGINS`, `AUTH_COOKIE_SECURE`, `API_UPSTREAM`, `WEB_UPSTREAM`, `CADDY_*`), 설치
식별(`COMPOSE_*`, `RAILWAIT_*`), DB 이름·사용자(`POSTGRES_*`), 백업 키(`BACKUP_AGE_*`), 첫 관리자 가입, 실험 기능
전체 스위치, 브라우저 원격 화면(`KORAIL_NOVNC_*`, `KORAIL_BROWSER_GUI_ENABLED`, `KORAIL_BROWSER_BRIDGE_ENABLED`)은
잠긴 항목으로 보여 줍니다. 잘못 바꾸면 접속이나 데이터 연결이 끊길 수 있어 CLI로만 바꿉니다. 가린 값·잠긴 값을 바꾸거나
지우거나 새로 추가하면 관리 서비스가 거부합니다. 나머지 줄은 고칠 수 있고, 바뀐 키가 모두 `VITE_`로 시작하면 웹
컨테이너만, 아니면 앱 서비스 전체를 다시 시작합니다.

`AUTH_MODE`와 `OIDC_*`도 직접 편집할 수 없습니다. `OIDC_ADMIN_SUBJECT`와 클라이언트 비밀값은
가려서 표시합니다. 로그인 방식과 공급자 설정은 [관리자 SSO](OIDC.md) 절차에 따라 변경하세요.

### 관리형 설치 검증 기록

아래는 위 흐름을 실제 설치에 적용한 기록입니다. 설치 폴더 이름은 해당 작업의 기록이며 다른 설치에서는 다릅니다.

2026-11-17 macOS Lima의 신규 관리형 설치(18080)에 이 흐름을 실제 적용했습니다. 새 Tailscale HTTPS
8443 경로, 암호화 백업 검증·서비스 재시작·12서비스 healthy·관리자 구성 API 200·maintenance gate
재개를 확인했고, 기존 HTTPS 443·SSH 22의 설정과 운영 프로젝트 컨테이너 ID는 유지했습니다.
Windows·macOS의 Docker Desktop·Tailscale 최초 설치, OS 승인·SSO·재부팅 및 별도 원격 기기에서의
로그인은 이 검증에 포함하지 않습니다.

같은 날 사용자의 선택에 따라 기존 `rail-waitlist-macmini`를 백업 후 제거했습니다. DB를 격리된 PostgreSQL에
복원해 행 수·시퀀스를 비교했고, PostgreSQL이 다시 표현한 22개 CHECK 제약의 차이는 원본 DDL을 빈 DB에
적용한 결과와 전체 스키마를 비교해 검증했습니다. 전용 볼륨 5개·설정·소스·로그를 암호화하고 복호화 전체
해시·tar 본문·설정 파일 해시를 확인한 뒤 컨테이너 14개·네트워크 5개·볼륨 5개를 제거했습니다.
API와 proxy는 300초 종료 대기 뒤 종료 코드 137이었으며, 작업자 종료·남은 DB 클라이언트 0 확인 후
덤프를 만들었습니다. 이 결과는 백업 폴더의 `shutdown-verification.json`에 구분해 기록했습니다.

백업은 서비스 상위 폴더의 `railwait-retired-backup-20261117-c7r4o761`에 있으며 `RESTORE.md`와
`retirement-result.json`을 함께 보관합니다. `recovery.agekey`는 복구에 필요하므로 0600 권한으로 유지합니다.
소스 저장소는 보존했고 오래된 `.env`와 로그 원문은 암호화 백업 확인 후 제거했습니다. 그 시점의 실행 경로는
`railwait-local-20261117`입니다. 예전 HTTPS 443 경로만 제거했으며 새 HTTPS 8443·SSH 22·Lima·공유 이미지는 유지했습니다.

그 설치(18080)에는 VAPID 설정을 실제 적용했고 API의 키 반환, 공개키·비밀키 일치와 `py_vapid` 서명 생성을
확인했습니다. 발송 라이브러리가 HTTPS subject의 포트·경로를 거부해 자동 subject를 호스트명으로
맞췄으며 앱 접속 주소는 그대로 유지했습니다. 12서비스 healthy·migration/log-init 종료 0·maintenance
재개를 확인했습니다. 최종 CLI 재실행은 설정·컨테이너 ID를 유지했으며 실제 기기 알림 발송은 수행하지 않았습니다.

2026-11-17 Windows amd64 검증용 패키지는 해당 Windows 작업 폴더
`output/railwait-clean-install-20261117-hww6x3mo/amd64-local-package-v2`에 보존했습니다.
명시적으로 신뢰할 공개키는 같은 작업 폴더의 `amd64-test-trust-key-v2.pub`이며 Mac ARM 패키지의
공개키와 다릅니다. 이 공개키 파일의 SHA-256은
`dabacd104740b0f46c3ee5a07108326672a5c9ce82fbc1047a33c4ab4d74acf7`입니다.
최신 Windows CLI의 `package verify`는 서명·19서비스·11이미지·전체 archive를
통과했습니다. 소스·빌드·패키지·정리 기록은 같은 폴더의 `source-verification-v2.json`,
`package-build-receipt.json`, `package-verification-v2.json`, `package-cleanup-receipt.json`입니다.
이 결과는 기존 Docker를 이용한 패키지 준비 검증이며 신규 Windows 설치·OS 로그인·HTTPS 최초 승인·
관리자 등록·서비스 health·HKCU Run 재부팅 재개 검증을 포함하지 않습니다.

2026-11-18에는 같은 18080 설치를 `scripts/update-local-install.sh`로 1.4.1에서 1.4.2로 올렸습니다. 첫 시도는
작업 폴더의 파일 권한 문제로 `recovery_required`에서 멈춰 기록된 1.4.1 구성으로 복구했고(앱 중단 약 3분), 스크립트를
고친 뒤 다시 적용해 서비스 healthy와 화면 v1.4.2를 확인했습니다. 경위는 [운영 장애 기록](INCIDENTS.md)에 있습니다.

같은 날 21시 26분에는 공식 서명 릴리스 1.4.3을 설치 CLI로 맥미니의 `services/railwait`(포트 8080)에 새로
설치했습니다. 이 Lima VM은 `services` 폴더만 쓰기 가능으로 공유하므로 설치 폴더를 그 아래로 지정했고, 서비스 14개
(장기 12개는 healthy, 일회성 2개는 종료 코드 0), 관리 서비스 heartbeat, 웹 응답을 확인했습니다. 설치는
Tailscale 단계를 건너뛴 채 끝나서 `railwait install --path … --access tailscale`로 원격 접속을 이어 설정했습니다
(HTTPS 443, 18080과 같은 Tailscale 노드, 원격 주소의 `/healthz`·`/readyz` 200). 키 없는 간편 설치라 역 목록 API가
503이었으므로 18080의 TAGO 키를 `railwait configure --input -`로 값을 출력하지 않고 옮겼고, 같은 코드 경로로
역 279개 수집을 확인했습니다. 이 두 문제는 1.4.4에서 접속 방식 기록과 내장 역 목록으로 고쳤습니다.

새 설치를 확인한 뒤 18080 설치를 백업하고 정리했습니다. 관리 서비스를 해제하고 앱, DB 순서로 멈췄으며
종료 코드는 0과 SIGTERM 정상 종료 143뿐이었습니다. DB 덤프, 볼륨 6개, 설치 폴더는 평문을 디스크에 남기지 않고
age로 암호화했습니다. 모든 암호문을 복호화해 평문 해시와 tar 구조를 확인했고, DB는 네트워크 없는 임시
PostgreSQL에 복원해 행 수·시퀀스·컬럼·인덱스·리비전 일치와 텍스트만 다른 CHECK 제약 22개의 파서 정규화 일치를
확인했습니다. 그다음 컨테이너 14개, 볼륨 6개, 네트워크 5개, LaunchAgent, Tailscale 8443 경로, 설치 폴더, 18080 전용
앱 이미지 8개를 지웠습니다. 새 설치의 컨테이너 ID와 HTTPS 443, SSH 22는 그대로입니다. 백업은
`railwait-retired-backup-20261118-rad2aydn`에 `RESTORE.md`·`retirement-result.json`과 함께 있고, 복구에는 0600 권한의
`recovery.agekey`가 필요합니다. 정리 시점의 18080에는 감시·철도 계정·알림 채널이 없었습니다.

11월 19일에는 1.4.3 설치의 로컬 주소에서 누른 웹 **앱 업데이트**가 `untrusted or missing Origin`(403)으로 거부됐습니다.
원격 접속을 켠 1.4.3·1.4.4의 출처 문제이고, 1.4.5에서 고쳤습니다. 같은 업데이트를 `railwait update --dry-run`으로 계획을
확인한 뒤 CLI로 적용했고, 관리 작업은 71초 만에 끝났습니다. 백업 볼륨에 그 작업 ID의 암호화 DB 덤프와 설정 파일이
생겼고 장기 서비스 12개가 healthy였습니다. 적용 뒤에는 로컬 주소에서 보낸 상태 변경 요청이 출처 확인을 통과했습니다.

이어서 1.4.6을 게시한 뒤 같은 설치의 로컬 주소 화면에서 **앱 업데이트** 버튼으로 1.4.5에서 1.4.6으로 올렸습니다.
요청이 202로 접수돼 관리 작업이 다운로드, 작업 종료 대기, 암호화 백업, 적용, 상태 확인을 거쳐 72초 만에 끝났고, 장기
서비스 12개 healthy와 화면 버전 1.4.6을 확인했습니다. 공식 릴리스 설치에서 웹 업데이트 버튼을 끝까지 확인한 첫
기록입니다.

같은 날 1.4.7~1.4.10을 게시했습니다. 이 설치(1.4.6)를 1.4.9로 올리려 하자 계획이 "저장소 이미지 변경은 일반 앱
업데이트로 적용할 수 없습니다"로 막혔습니다. 1.4.7부터 PostgreSQL 이미지가 같은 16.16의 upstream 재빌드로 바뀌었기
때문이고, 1.4.10에서 1.4.6까지의 이미지로 고정했습니다. 그다음 1.4.10 CLI로 계획을 확인해 적용했고, 기존 관리
서비스(CLI 0.1.0)가 작업을 처리해 78초 만에 1.4.6에서 1.4.10으로 올라갔습니다. 백업 볼륨에 그 작업 ID의 암호화 DB
덤프와 설정 파일이 생겼고, 앱 컨테이너는 새 이미지로 다시 만들어졌으며 PostgreSQL·Redis 컨테이너는 그대로였습니다.
이어서 설치 때와 PATH가 다른 셸에서 1.4.10 CLI로 `railwait manager upgrade`를 실행해 관리 서비스를 0.1.0에서
1.4.10으로 1초 만에 바꿨습니다. 1.4.8 CLI라면 관리 서비스가 멈춘 채 남았을 조건입니다. LaunchAgent 정의는 설치 때
그대로였고, 장기 서비스 12개 healthy, 화면 번들의 버전 1.4.10, 설정 스냅숏의 관리 서비스 시작 시각이 heartbeat와
같아 **서버 설정** 화면을 쓸 수 있는 상태임을 확인했습니다.

1.5.0을 게시한 뒤(16:04 KST)에는 두 설치 방식의 업데이트를 임시 설치로 먼저 확인했습니다. 공식 1.4.10 CLI로 만든 임시
관리형 설치는 웹 **앱 업데이트** 버튼과 같은 API 요청으로 69초 만에 1.5.0이 됐고, 공식 1.5.0 CLI로 관리 서비스를 바꾼
뒤 웹 **서비스 다시 시작** 요청이 32초 만에 끝났습니다. GitHub `main`(1.4.10)을 받아 만든 임시 Git 설치는
`git pull --ff-only origin main`과 `bash ./scripts/ops.sh experimental`로 이 Mac의 기본 bash 3.2에서 51초 만에 1.5.0이
됐고, 관리자 계정과 화면 설정이 그대로였습니다. 두 임시 설치는 확인 뒤 모두 지웠습니다.

이어서 이 설치를 1.5.0 CLI로 계획을 확인해 1.4.10에서 1.5.0으로 올렸습니다. 이미지를 미리 받아 둔 덕에 관리 작업은
39초 만에 끝났고, 장기 서비스 12개 healthy와 일회성 2개의 종료 코드 0, 화면 번들 1.5.0, `/runtime-config.js` 200을
확인했습니다. 1.5.0 CLI로 `manager upgrade`를 실행해 관리 서비스도 1.4.10에서 1.5.0으로 바꿨습니다. LaunchAgent 정의는
그대로이고, `capabilities.json`의 기능 목록에 `restart`가 있으며 시작 시각이 heartbeat와 같아 **서비스 다시 시작**과
**설정 파일 위치**를 쓸 수 있습니다. 업데이트 직후의 KORAIL 재로그인은 17:05에 `macro_err1`(`marker_code_8002`)로
막혔고, 보호 대기 규칙대로 30분 뒤인 17:35에 다시 로그인됐습니다. 같은 날 18:09에 웹 **서버 설정** 적용으로 앱 서비스가
다시 시작됐을 때도 첫 로그인이 막혔다가 18:40에 다시 로그인됐습니다.

이날 KORAIL 로그인 제출을 어댑터(`korail-browser-adapter`) 시작 시각과 맞춰 보면, 막힌 세 번(12:01, 17:05, 18:10)은 모두
`ephemeral` 프로필로 새로 뜬 브라우저가 시작 후 38~43초 만에 낸 첫 로그인이었습니다. 17:05는 직전 로그인 제출(13:03)과
4시간 간격이었으므로 로그인 간격만으로는 설명되지 않습니다.

이어서 20:12에 이 설치를 `dedicated_auto` 영속 프로필로 바꿨습니다([관리형 설치에서 영속 프로필 켜기](#관리형-설치에서-영속-프로필-켜기)).
빈 프로필로 시작한 첫 로그인(20:13, 시작 후 44초)은 역시 막혔고 30분 뒤 20:43에 성공했습니다. 프로필 파일 시각으로 보면
20:43의 Chrome도 제출 직전에 새로 띄운 프로세스였으므로, 새로 뜬 브라우저라는 것만으로는 차단을 설명할 수 없습니다. 이날
막힌 네 번은 모두 재시작 직전까지 5분 주기 확인이 직전 세션을 살려 둔 상태에서 다른 브라우저로 낸 새 로그인이었고, 성공한
로그인은 모두 직전 세션의 마지막 사용 뒤 30분쯤 지난 뒤였습니다. 직전 세션이 KORAIL 서버에 살아 있는 동안의 새 로그인이
막힌다고 보면 모든 관측이 들어맞지만, 확정하지는 않았습니다.

20:49에 두 번째로 다시 시작하자 프로필에 남은 세션이 그대로 이어졌습니다. 어댑터 시작 20초 뒤 첫 확인에서
`official_session present=true`와 `authenticated`가 나왔고, 로그인 화면 이동과 자격증명 제출은 없었습니다. 이어진 5분 주기
확인도 `authenticated`였고, 재시작 뒤 5분 동안 KORAIL 좌석 조회 75건이 모두 성공했습니다. `dedicated_auto`에서는 다시
시작해도 새 로그인을 하지 않으므로, 업데이트·다시 시작·앱 범위 설정 적용 뒤 30분 보호 대기를 피할 수 있습니다. 이 설치는
`dedicated_auto`로 운영합니다.

같은 날 23:11에 8080의 관리형 앱을 1.5.0에서 공식 1.5.2로 업데이트했습니다. 작업은 76초에 완료됐고,
장기 서비스 12개가 healthy였으며 migration과 log-init은 코드 0으로 종료했습니다. 관리 서비스도 1.5.2로
교체했고 heartbeat와 기능 목록의 시작 시각이 일치했습니다. 23:12:51에 시작한 새 KORAIL 어댑터는 기존
`dedicated_auto` 볼륨으로 첫 공식 세션 확인에 31초 만에 성공했습니다. 이후 5분 주기 확인도 인증 상태였고,
첫 인증 뒤 5분 동안 좌석 조회 75건이 모두 성공했습니다. 23:31까지 자격증명을 다시 제출한 기록은 없었습니다.

11월 20일 01:22 KST에 [공식 1.5.3](https://github.com/hostkimjang/korail-auto-waitlist/releases/tag/v1.5.3)을
게시했습니다. 8080은 서명된 계획으로 1.5.2에서 1.5.3으로 올렸고 관리 서비스도 같은 버전으로 교체했습니다.
업데이트는 01:24에 성공했으며 장기 서비스 12개는 healthy, migration과 log-init은 코드 0으로 종료했습니다.
새 KORAIL 어댑터는 기존 `dedicated_auto` 볼륨을 사용해 시작 약 21초 뒤 공식 세션 확인과 API 예열에 성공했습니다.
첫 인증 뒤 5분 동안 좌석 조회 135건이 모두 성공했습니다. 01:29 주기 확인도 인증 상태였고, 01:30까지 로그인 양식을
다시 제출한 기록은 없었습니다.

운영 DB에 남은 미결제 종료 대기의 공식 좌석 관측을 읽기 전용으로 대조했습니다. 1.5.2는 과거 `LIMITED` 관측을
재예매 조건으로 인정했습니다. 1.5.3은 동일한 관측을 받아도 사용자 승인까지 예매를 차단했습니다. 그 대기는 배포 후
`WATCHING`에서 01:30까지 공식 매진 상태를 새로 관측했고 예매 시도 수는 그대로였습니다. 운영의 자동 예매 설정은
꺼져 있었습니다. 자동 예매가 켜진 조건에서 기한 경과 뒤의 좌석 재발견, 무승인 재예매 차단, 승인 뒤 1회 요청은
격리된 가짜 철도사로 검증했습니다.

같은 날 01:47 KST에 8080의 KORAIL 자동 예매를 켰습니다. 앱 재시작 뒤 API와 worker에서 KORAIL 좌석 감시와
자동 예매 capability를 확인했습니다. 결제기한이 지난 기존 결제 대기 두 건은 공식 목록에서 대상이 없음을 확인하고
좌석 감시로 돌아왔습니다. 먼저 감시로 복귀한 만료 건까지 세 건에서 **자동 예매 다시 시도**가 열렸고, 사용자가
승인하기 전에는 새 예매 시도를 만들지 않았습니다. 01:52까지 세 건에서 공식 좌석 관측 98건을 새로 저장했습니다.
이 구간에는 새 `AVAILABLE`·`LIMITED`가 없었습니다. 앞서 저장된 공식 `LIMITED` 관측을 같은 운영 정책에 읽기
전용으로 대입했을 때도 승인 전 재예매가 차단됐습니다. 기존 `dedicated_auto` 세션은 재시작 23초 뒤 확인됐고,
첫 5분간 KORAIL 조회 127건과 다음 주기 인증 확인이 모두 성공했습니다. 로그인 양식 재제출 기록은 없었습니다.

## 최근 운영 서버 배포 확인

v1.3.1(작업 처리·일정 실행 Redis heartbeat와 설문형 공지 인식)은 11월 10일 22시대에 로컬(집컴)에
배포·확인했다. `experimental-rail` 프로필 전체를 `--force-recreate --wait`으로 재생성해 장기 서비스
12개 healthy·migration 정상 종료를 확인했고, 재생성 1분 안에 `rail-waitlist:heartbeat:worker`·
`rail-waitlist:heartbeat:scheduler` key(TTL 120초)가 갱신되는 것을 Redis에서 직접 확인했다. 관리자 화면
`로그·진행 상태`에서 `작업 처리`·`일정 실행`이 `정상`과 heartbeat 기록 시각을 표시하고, 좌석 관측·예약
시도·상태 변경·알림 전달 집계는 `최신`으로 돌아왔다. 같은 화면의 실제 조작 검증으로 대전→서울(11월 10일
23:00~00:00) 공식 조회가 `search_notice_dismissed kind=public_search_notice count=1` 뒤 열차 7편과 좌석
14개를 반환했고, 228편 일반실 `자동 예매` 등록 뒤 6초 만에 `WATCHING → SEAT_FOUND → RESERVING →
PAYMENT_REQUIRED`와 `confirmed_payment_required` 공식 확인이 완료됐다. 결제하지 않은 결제보류는 22:46:03에
`confirmed_payment_hold_no_longer_actionable_monitoring_resumed`로 자동 만료·`WATCHING` 복구됐고, 23:15:00에
후보 소진·horizon 경제로 `EXPIRED`까지 정상 종료됐다. 화면 증거는 `output/v131-live-verification-20261110/`
(gitignore된 로컬 산출물)에 있다.

v1.3.1의 Oracle 배포는 11월 11일 00:25~00:37 KST에 완료했다. 커밋 `3ad7d6b`(1.3.0·1.3.1 통합)를 push한 뒤,
서버 checkout을 같은 커밋으로 fast-forward했다. 배포 전 커밋되지 않은 1.3.0 patch는 `git stash`
(`pre-1.3.1 deploy 20261110T152518Z`)와 `~/deploy-snapshots/20261110T152518Z`의 `worktree-before.patch`·
HEAD `git archive`·`.env`·DB dump(`predeploy-0042.dump.gz`, 340MB)로 보관했고, 이전 이미지 3개에는
`before-1.3.1-20261111` 태그를 붙였다. 활성 대기·Celery 큐가 0건인 상태에서 `ops.sh experimental`로 프로필
전체를 빌드·재생성했고, 장기 서비스 12개 healthy·migration·log-init 종료 코드 0·스키마 `0042_protection_halt`
유지·`/healthz` HTTP 200을 확인했다. 재생성 직후 Redis에서 `rail-waitlist:heartbeat:worker`·`scheduler`
key 2개가 TTL 120 이내로 갱신되는 것을 확인했고(62초·61초), API 컨테이너에 heartbeat 모듈이 설치된 것도
확인했다. `korail-browser-adapter` 로그에는 새 로그인 제출이 없었고 `rail_provider_accounts`의 KORAIL은
11월 3일과 같은 보호 정지(계정 세대 4)를 유지한다 — 재생성 직후 재시도는 관측되지 않았다. SRT는 00:36에
`authenticated`로 갱신했다. 이전 배포와 달리 서버 `.env`는 root 소유(600)라 root SSH로 `ops.sh`를 실행했다.

2026년 11월 3일 21시대에 Oracle(`oracle-arm-free-01`)을 로컬과 같은 1.3.0 작업 트리로 올렸습니다. 서버
checkout을 `origin/main`(`e1e8d00`)으로 fast-forward하고 커밋 전 1.3.0 변경을 patch로 적용한 뒤, 정규화한
트리 해시가 로컬 작업 트리와 같음을 확인했습니다. 이전 1.2.14 작업 트리는 서버 `git stash`와
`~/deploy-snapshots/20261103T115847Z`의 소스 tar·`.env`·DB dump(`predeploy-0041.dump`)로 보관했고, 이전
이미지 3개에는 `before-1.3.0-20261103` 태그를 붙였습니다. 활성 대기와 진행 중 Celery 작업이 0건인 상태에서
`experimental-rail` 프로필 전체를 빌드하고 `ops.sh`의 `graceful_recreate` 순서로 재생성했습니다. 장기 서비스
12개 healthy, migration·log-init 종료 코드 0, 스키마 `0042_protection_halt`, API·KORAIL adapter에 설치된
Python 파일 303개 일치, Tailnet HTTPS의 웹·`/healthz`·인증 상태 API HTTP 200과 1.3.0 번들을 확인했습니다.
proxy는 열린 SSE 연결 때문에 정지 제한 300초를 모두 쓴 뒤 멈췄습니다.

Oracle `.env`의 `KORAIL_BROWSER_SESSION_REUSE_TTL_SECONDS`는 로컬 운영값과 같은 7200초로 맞췄습니다.
사용자 결정에 따라 Oracle도 로컬과 같은 KORAIL 계정으로 자동 로그인을 켜 둡니다. 재생성 직후 Oracle의
자동 로그인은 `macro_err1` 보호 응답으로 차단돼 계정 세대 4에 보호 정지가 기록됐고, 1800→3600→7200초
간격으로 다시 시도합니다. 같은 시각 로컬 KORAIL 세션은 `authenticated`를 유지했습니다. Oracle 로그인이
성공하면 8월처럼 두 환경이 서로의 세션을 끊을 수 있으므로, 그 뒤에는 로컬 예약 세션도 함께 확인합니다.
아래 10월 16일 기록은 이력입니다.

17시대 로컬 후속 수정에서는 정상 예약 내역 응답을 거부하던 완료 이벤트 시각 비교를 고쳤습니다.
로컬 전체 프로필 재생성·소스 일치·12개 healthy·감시 재개 뒤, 346편은 공식 내역 연속 부재로
`CONFIRMED_ABSENT`가 됐습니다. 348편은 당시 새 배정 좌석 상관 정보가 남지 않아 공식 근거 부족으로
유지됩니다. 이 시도를 특정할 근거 없이 예약 결과를 수동 변경하거나 새 예약을 제출하지 않습니다.
해당 후속 수정은 당시 Oracle에 설치하지 않았고 11월 3일 1.3.0 배포에 포함됐습니다. 아래 양쪽 소스 일치
기록은 16시대 비교 시점의 근거입니다.

10월 16일 16시대의 후속 요청으로 집컴도 v1.2.14 전체 프로필을 재빌드·재생성했습니다. DB 백업과 이전
이미지를 보관하고 `.env`·DB·volume·앱 전용 profile을 유지했습니다. 현재 로컬은 장기 서비스 12개가
healthy이고 migration·log-init 종료 코드 0, 스키마 `0041_station_cache_v4`입니다. 로컬과 Oracle의
API·KORAIL adapter 설치 소스도 당시 각각 301개 모두 소스와 일치했습니다. 로컬 새 대기 화면의 실제
공식 조회에서 47편·좌석 등급 94개의 예매 가능·매진임박·매진·입석+좌석을 확인했습니다.

비교를 위해 잠시 멈춘 작업자 다섯 개도 재개했습니다. 16:47~16:48 KST에 현재 대기 6건의 공식 관측과
다음 목표 시각이 전진하고, 오래된 날짜의 활성 대기·5분 초과 진행 중 예약·활성 대기의 만료된 관측 잠금·
실제 알림 발송 대기는 0건임을 확인했습니다. outbox의 `watch.*` pending은 SSE·감사 이력이므로 발송
미처리 건수로 합산하거나 일괄 재전송·삭제하지 않습니다. 322편 결과 불명은 공식 연속 부재로 해소됐고,
346편은 공식 내역 읽기가 간헐 실패해 기존 재확인 정책을 유지합니다. 이후 재개된 사용자 자동 예매에서
오늘 348편 일반실도 결과 불명이 되어 16:53 KST 기준 최근 미해소는 두 건입니다. 진행 중 예약은 0건이고
두 건의 공식 재확인은 계속되며, 이를 예약 성공이나 전체 기능 복구로 기록하지 않습니다. 과거 이력은
삭제하지 않았습니다.

아래 로컬 중지·v1.2.12 기록은 앞선 배포 시점의 이력이며 현재 상태로 읽지 않습니다. Oracle의 공식
네트워크 제한은 별도로 남아 있고, 이번 로컬 양성 결과로 원격 수집까지 복구됐다고 보지 않습니다. 상세 근거는
[열차·좌석 조회 장애 기록](INCIDENTS.md#2026년-10월-16일--열차-목록은-보이지만-좌석-상태는-조회-제한)에 있습니다.

2026년 10월 16일 KST에 로컬과 Oracle의 전체 `experimental-rail` 프로필을 최신 작업 트리로
빌드·강제 재생성했습니다. 원격 `main`은 로컬 HEAD와 같았으며, 커밋 전 변경과 새 profile bootstrap
스크립트도 함께 반영했습니다. 첫 최신화는 기존 `v1.2.12`였고, 후속 공통 대기 상태 수정은 `v1.2.13`입니다. 처음 확인할 때는 같은 화면
버전이면서도 배포 관련 파일 12개가 다르거나 없었으므로, 화면 버전만으로 백엔드 최신화를 판단하지 않습니다.

두 환경 모두 장기 서비스 12개 healthy, migration·log-init 종료 코드 0을 확인했습니다. API와 KORAIL
adapter에 실제 설치된 Python 파일 300개씩도 로컬 소스와 모두 일치합니다. Oracle은 `dedicated_auto`와
앱 전용 named volume을 사용하며 noVNC는 끈 상태입니다. 검증을 마친 로컬 프로필은 데이터를 보존한 채
전부 중지해 당시에는 Oracle만 상시 실행했습니다. 현재 로컬 실행 상태는 이 절 맨 위의 후속 기록을
기준으로 확인합니다.

접속 장애의 원인은 Tailscale Serve가 연결하는 `127.0.0.1:80`의 프록시가 중지된 것이었습니다.
배포 후 기존 Tailnet HTTPS 주소의 웹·health·인증 상태 API·배포 JS가 모두 HTTP 200으로 응답하고,
Chrome에서도 관리자 로그인 화면이 열렸습니다. Tailscale 공개 범위와 주소는 바꾸지 않았습니다.

Oracle의 소스와 `.env` 원본, DB dump, 이전 이미지 3개를 복구용으로 보관했습니다. DB와 volume은 삭제하지
않았고, 배포 전후 대기 298건·예약 시도 1,184건과 진행 중 예약·미래 후보 0건이 유지됐습니다.
당시 KORAIL 계정 세대 4의 세션은 `blocked`·재사용 불가이므로 실제 인증·좌석 조회·예약 복구는 미완료였습니다.
과거 저장된 `authenticated` 이력이나 정상 health를 현재 공식 인증 성공으로 해석하지 않습니다.

후속 실제 읽기 검증은 14:27:33 KST에 기존 공통 대기의 자연 만료 뒤 수행했습니다. 서울→부산
10월 17일 12:00~18:00 성인 1명 조회는 약 31초 뒤 `wait_result`·HTTP 503으로 끝났고, 같은 시간대의
자동 로그인도 `protection`을 반환해 공통 대기가 재개됐습니다. 예매 가능·매진 정보의 복구는 미완료입니다.
v1.2.13의 상태 API 수정은 이 대기를 정확히 안내하는 변경이며 실제 좌석을 확보한 변경으로 보지 않습니다.

후속 v1.2.14 작업에서는 같은 인증 상태의 반복 keepalive 로그인과 HTTP 200 조회 보호 JSON의 판독 누락을
수정했습니다. 15:16~15:17 KST에 자동 로그인과 경합하지 않는 정상 검색 폼의 단회 조회도 정확한
`macro_err1` 보호 응답과 결과 0건으로 끝났습니다. 그 응답을 실제 운행 없음·매진으로 해석하지 않으며,
재사용 가능한 로그인 세션과 실제 좌석 수집의 복구는 별도 운영 검증이 필요합니다. 대기 삭제·시간 단축,
다른 브라우저·IP·계정 순환으로 보호 응답 뒤 재요청하지 않습니다.

v1.2.14는 Oracle의 사용 프로필 전체를 재빌드·재생성해 반영했습니다. 현재 설치 소스는 API·KORAIL
adapter 각각 301개가 로컬과 일치하고 장기 서비스 12개 healthy, migration·log-init 종료 0입니다.
전체 API 5,323건 통과·5건 skip, 웹 987건·타입 검사·빌드와 Sites 4건도 통과했습니다. 로컬 서비스는 계속
중지돼 있던 시점의 기록입니다. 사용자 일반 Chrome에서 로그인 없이 실제 좌석 DOM을 읽고 production 파서의 정상
변환을 확인했으므로, 별도 API 권한이나 로그인 성공을 익명 공식 조회의 필수 조건으로 단정하지 않습니다.
이 양성 표본과 현재 서버 자동 수집의 실패는 따로 관리합니다.

## 운영 전 확인

- 열차는 보이지만 좌석에 `조회 제한`이 표시되면 `/api/v1/seat-status/status`의 현재 대기와
  `/api/v1/provider-accounts`의 인증 상태를 함께 확인합니다. 로그인 보호도 같은 운영사의 공개 좌석 조회를
  멈춥니다. v1.2.13부터 상태 API에 이 공통 대기와 남은 시간이 반영되며, 만료를 기다린 다음 읽기 조회를
  한 번 확인합니다. TAGO 시간표 응답과 healthy 상태는 예매 가능·매진 판독의 성공 근거가 아닙니다.
- 실제 비밀값은 저장소 루트의 `.env`에만 둡니다.
- `.env`, `secrets/`, 백업, 로그, 브라우저 인증 상태는 Git에 올리지 않습니다.
- Compose 설정은 항상 `config --quiet`로 확인합니다.
- 기본 포트는 로컬 컴퓨터에만 열립니다.
- 인터넷에 공개할 때는 HTTPS와 보안 쿠키를 함께 설정합니다.
- Linux 명령은 Bash와 Docker Compose v2를 기준으로 하며, Docker는 현재 사용자로 실행할 수 있어야 합니다.
- 실험 Chromium 이미지는 `linux/amd64`와 `linux/arm64` 빌드 대상을 지원합니다. 별도 Chromium 자동 검증은 현재 `linux/amd64`에서 실행합니다. 기본 adapter는 내부 Xvfb의 Pydoll non-headless 모드이며 noVNC listener를 시작하지 않습니다. ARM64 네이티브 배포의 전체 서비스 health, sidecar readiness와 실제 읽기 조회는 OCI에서 확인했습니다.

## 기본 명령

저장소 루트에서 실행합니다.

| 작업 | Linux Bash | Windows PowerShell |
| --- | --- | --- |
| 설정 검사 | `bash ./scripts/ops.sh config` | `./scripts/ops.ps1 config` |
| 현재 `.env.example` 기반 전체 프로필 빌드·시작 | `bash ./scripts/ops.sh experimental` | `./scripts/ops.ps1 experimental` |
| 실험 프로필을 사용하지 않는 기본 구성 빌드·시작 | `bash ./scripts/ops.sh up` | `./scripts/ops.ps1 up` |
| 상태 확인 | `bash ./scripts/ops.sh status` | `./scripts/ops.ps1 status` |
| 로그 보기 | `bash ./scripts/ops.sh logs` | `./scripts/ops.ps1 logs` |

Linux에서는 같은 명령을 `make config`, `make experimental`, `make status`, `make logs`로도 실행할 수 있습니다. 운영 관련 Make target은 `ops.sh`로 위임하므로 같은 단계적 종료와 실패 복구 계약을 사용합니다. `COMPOSE_PROFILES=experimental-rail`을 제거하고 실험 서비스를 사용하지 않는 환경에서만 `make up`을 사용합니다.

직접 Compose를 사용할 수도 있습니다.

```console
docker compose -f compose.yml config --quiet
docker compose -f compose.yml up -d --build
docker compose -f compose.yml ps
```

서비스를 중지할 때는 다음 명령을 사용합니다.

```console
docker compose -f compose.yml down
```

Linux의 `bash ./scripts/ops.sh down`은 모든 Compose 프로필을 대상으로 하며, 백업이나 복원이 실행 중이면 중단합니다. 데이터를 보존하려면 `down -v`를 실행하거나 Docker 볼륨을 삭제하지 마세요.

## 환경 설정

전체 형식과 설명은 [.env.example](../.env.example)에 있습니다.

반드시 설정할 값:

- `POSTGRES_PASSWORD`
- `SECRET_ENCRYPTION_KEY`
- `AUTH_SESSION_SECRET`
- `KORAIL_BROWSER_ADAPTER_TOKEN`
- `SRT_PROVIDER_ADAPTER_TOKEN`

`.env.example`은 두 좌석 감시 sidecar를 기본 구성에 포함하므로 내부 인증 token도 비워 둘 수 없습니다. 새 설치의 다섯 값 생성과 기존 값 보존 기준은 [시작하기](GETTING_STARTED.md#2-필수-값-설정하기)를 따릅니다.

처음 관리자 계정을 만들 때만 사용하는 값:

- `AUTH_INITIAL_REGISTRATION_ENABLED`

선택 값:

- 관리자 SSO는 기본적으로 꺼져 있습니다. `AUTH_MODE=oidc`로 시작할 때는
  [공급자 연결에 필요한 환경변수](OIDC.md)를 함께 설정하세요.
- 브라우저 샌드박스: `KORAIL_BROWSER_DISABLE_SANDBOX`(기본 `false`). `--no-sandbox`는 headful Chrome의
  "지원되지 않는 플래그" 배너를 띄우고 그 배너는 화면 스크립트가 관측할 수 있는 뷰포트 델타라서, 기본 기동 인자에는
  없습니다. Chrome 샌드박스 자체가 기동하지 못하는 환경에서만 `true`로 켭니다(`true` 외 값은 끔으로 취급).
- 공공 시간표·역 목록: `TAGO_SERVICE_KEY`. 없으면 새 대기 등록의 역 목록은 앱에 포함된 스냅샷
  (`catalog_origin=bundled_snapshot`)을 쓰고, 열차 시간표는 코레일·SRT 공식 조회만 씁니다. 키가 있으면 TAGO와
  코레일 공개 역 안내로 역 목록을 24시간마다 다시 수집하고, 공식 조회가 안 될 때 TAGO 시간표로 대신합니다.
  관리형 설치는 `railwait configure --path <설치 폴더>`로 넣습니다.
- Chromium sandbox 우회: `KORAIL_BROWSER_DISABLE_SANDBOX`. 정확한 값 `true`로 설정할 때만 Pydoll과
  직접 CDP 기동 인자에 `--no-sandbox`를 추가하며, 기본(미설정·다른 값)은 sandbox를 켜 둡니다. 코레일
  -8002 매크로 거부가 `--no-sandbox`를 자동화 신호로 반응하므로(2026-11-30 동일 계정 A/B 실측) user
  namespace를 만들지 못해 Chrome 기동이 실패하는 환경에서만 켭니다. 격리 브라우저 테스트는 별도
  `KORAIL_BROWSER_TEST_DISABLE_SANDBOX`를 사용합니다.

### KORAIL 로그인 설정

| 환경변수 | 필수 여부와 형식 | 미설정 시 기본값 | 용도 |
| --- | --- | --- | --- |
| `KORAIL_BROWSER_INPUT_HUMANIZED` | 선택, `true` 또는 `false` | `true` | Pydoll 로그인 입력 경로를 선택합니다. `false`는 라이브러리 입력 경로로 되돌리는 설정입니다. |
| `KORAIL_BROWSER_LOGIN_DIAG` | 선택, `true` 또는 `false` | `false` | 현재 로그인 문서에서 추가 진단을 실행합니다. |
| `KORAIL_LOGIN_UNWRAP_TRANSPORT` | 선택, `true` 또는 `false` | `false` | 자격 증명 클릭 직전 사이트 봇 관리 에이전트의 XHR 래핑을 우회해 숨김 iframe 레짐 참조로 원시 전송 경로를 복원합니다(t_879c514e). `false`는 수정 전 동작(에이전트 래핑 유지)으로 둡니다. |

정리 전 운영 어댑터에서 확인한 값은 위 두 설정 모두 `true`였습니다. 이 값은 제품 기본값과 구분하며, 이번 정리로
운영 설정을 변경하지 않았습니다. 어댑터는 앞뒤 공백과 대소문자를 정리한 뒤 값을 읽으며, `true`나 `false`로
해석할 수 없으면 기동에 실패합니다.

### 역 카탈로그 전수 점검

KORAIL 공개 역 안내와 TAGO 전체 도시·역 목록의 현재 차이를 읽기 전용으로 확인할 수 있습니다. 이 명령은
역 목록과 공개 metadata만 출력하며 `TAGO_SERVICE_KEY` 값은 출력하지 않습니다.

Linux Bash:

```bash
cd apps/api
.venv/bin/python scripts/audit_station_catalog.py
```

Windows PowerShell:

```powershell
cd apps/api
./.venv/Scripts/python.exe scripts/audit_station_catalog.py
```

출력의 `실조회 검증 보정 identity`에는 TAGO 역 목록에서 빠졌지만 시간표 operation과 KORAIL 현재 역
이름·코드를 함께 확인한 `평택지제=NATH30536/0553`, `군위=NAT023073/0548`의 활성 여부가 표시됩니다.
종료 코드 `0`은 검토된 이름 대응·identity 보정과 알려진 미해결 목록 안에서 일치한다는 뜻입니다. `1`은 KORAIL
목록에 새로 나타났지만 TAGO `node_id`와 대응하지 못한 역이 있다는 뜻이므로, 이름 차이인지 TAGO 갱신
지연인지 실제 노출 범위 변경인지 확인합니다. `2`는 API 키 누락이나 점검 자체의 실행 실패입니다. 점검은
KORAIL-only·TAGO-only 이름을 모두 보여 주지만 TAGO-only 역을 자동으로 선택 목록에 추가하지 않습니다.
불일치 한 건 때문에 정상 스냅샷을 삭제하지 말고 검토 후 명시적 정책과 회귀 테스트를 함께 갱신합니다.
보정값을 바꾸거나 추가할 때는 KORAIL 공개 역 이름·4자리 코드와 공식 최신 시간표의 실제 정차를 확인하고,
TAGO 시간표 API의 양방향 대표 구간에서 응답 역명과 열차 행을 확인해야 합니다. KORAIL 코드를 TAGO
`depPlaceId`·`arrPlaceId`로 복사하거나, 옛 역의 ID를 개명 alias로 추정하지 않습니다.

### 내장 역 목록 스냅샷 갱신

TAGO 키가 없거나 첫 수집이 실패할 때 쓰는 역 목록은
`apps/api/src/rail_waitlist/timetable_management/data/bundled_station_catalog.json`입니다. 현재 파일은
2026-11-18에 실제 설치에서 수집한 목록(식별 역 350개, 표시 역 279개)입니다. 역이 새로 생기거나 이름이
바뀌었거나 역 목록 cache schema version을 올렸다면, TAGO 키가 있는 설치에서 최신 수집이 끝난 cache 행을
읽기 전용으로 내보낸 뒤 다시 만듭니다.

```bash
docker exec <postgres 컨테이너> sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "SELECT json_build_object(
  '"'"'schema_version'"'"', schema_version, '"'"'station_count'"'"', station_count,
  '"'"'retrieved_at'"'"', retrieved_at, '"'"'refresh_after'"'"', refresh_after, '"'"'payload'"'"', payload)
  FROM station_catalog_cache WHERE cache_key = '"'"'tago_station_catalog_all'"'"'"' > cache.json
cd apps/api
uv run --python 3.12 --frozen python scripts/build_bundled_station_catalog.py ../../cache.json
```

스크립트는 노드 ID 중복, 표시 역이 식별 역에 포함되는지, 0개가 아닌지, TAGO·코레일 역 안내 출처와 수집
시각이 있는지를 모두 확인한 뒤에만 파일을 바꿉니다. 바뀐 파일은 관련 API 테스트와 함께 커밋하고,
내보낸 `cache.json`은 지웁니다.

선택 기능에 필요한 값:

- Web Push: `WEBPUSH_VAPID_PRIVATE_KEY`, `WEBPUSH_VAPID_PUBLIC_KEY`, `WEBPUSH_VAPID_SUBJECT`
- 모니터링: `GRAFANA_ADMIN_PASSWORD`
- 암호화 백업: `BACKUP_AGE_IDENTITY`, `BACKUP_AGE_RECIPIENT`

설치 CLI는 새 설치에서 `KORAIL_RESERVATION_ONCE_ENABLED`·`SRT_RESERVATION_ONCE_ENABLED`를 켜 두고, 설치한 뒤에는
`railwait configure reservation on|off --path <설치 폴더>`로 두 값을 함께 바꿉니다. 이 명령은 작업 종료 대기·암호화
백업·재시작을 거치는 계획을 보여 주고, 출력한 `--plan` 명령으로 적용합니다. 스위치가 꺼진 설치에서는 웹의 새 대기
화면이 자동 예매를 고르지 못하게 하고, 이미 자동 예매로 걸린 대기에는 알림만 보낸다고 표시합니다. Git 설치는
`.env.example`의 기본값(꺼짐)을 그대로 두므로 `.env`를 직접 바꾼 뒤 아래와 같이 프로필 전체를 다시 만듭니다.

`KORAIL_RESERVATION_ONCE_ENABLED`는 KORAIL 단발 예매 전체 기능 스위치이며 지연승낙 동의를 대신하지
않습니다. 정확한 `이용안내/확인`과 예약 결과의 `안내메세지/확인`은 기본 허용 목록으로 처리합니다. 그 밖의
공식 구조 단일 `확인`을 닫고, 예매 버튼을 누른 뒤 나타난 정확한 `이용안내`·지연승낙에서 `네`를 자동으로
선택하려면 개인 운영자가 예약 안내와 지연배상 제한을 수락한 뒤
`KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED=true`를 설정합니다. 기본값은 `false`이고 사용자·대기별 값이
아닌 이 인스턴스의 모든 KORAIL 예매 시도에 적용되는 sidecar 전역값입니다. 값을 바꾼 뒤 비밀값을 출력하지
않는 `docker compose -f compose.yml --profile experimental-rail config --quiet`를 통과시키고 현재 프로필의
전체 서비스를 운영 스크립트로 다시 빌드·생성합니다. 기존예약 선택, 다중 대화상자, 제목·본문·버튼 구조를
확인할 수 없는 대화상자에는 이 설정을 적용하지 않습니다.

`KORAIL_BROWSER_INPUT_HUMANIZED`는 Pydoll 어댑터 전체의 로그인 입력 경로를 선택하는 설정입니다. 기본값은
`true`이며, 라이브러리 입력 경로로 되돌릴 때만 `false`를 사용합니다. 기본 경로는 자격증명 입력에 오타를
일부러 넣지 않습니다. 어느 경로를 쓰든 아래의 필드별 1회 재입력과 제출 제한은 그대로입니다.

기본 경로의 입력 이벤트는 사람 동작 통계를 따르도록 조정했습니다(t_7a94fc76, 우회 1단계): 클릭은 Fitts식
감속 포인터 궤적(진입 1.80배→도착 0.55배, 총 소요시간 불변)과 클램프 로그정규 누름 시간 분포(중앙값 약
90ms)를 쓰고, 타이핑은 간격 이중 밴드(노멀 70~220ms에 겹치지 않는 사고정지 밴드 350~900ms, 필드당 최대
2회)와 첫 키 입력 전 읽기 드웰(150~800ms)을 거치며, 한글 입력은 CDP 네이티브 IME 합성 경로(composing
이벤트 후 단일 커밋)로 보냅니다. IME 합성 명령은 CDP 오류 봉투에서 명시적으로 실패하고
(fail-closed) 누른 Process 키는 모든 종료 경로에서 놓지 않도록 보장하며, 포인터 궤적 슬립은
샘플링 시간 합과 정확히 일치하도록 재정규화했습니다(리뷰 라운드2). 목 업스트림 하네스(`apps/api/tests/test_korail_pydoll_login_upstream_harness.py`)는 실계정·실서버
반복 없이 모의 봉투를 실제 오너 파이프라인에 재생해 옵저버 필터 시맨틱과 모의 응답의 진단 분류를
고정합니다. 응답 분류기는 사후 진단 전용이라 세션을 승인하지 않으며(`classify_completed_response`
계약), 실제 로그인 중단 전이를 주장하려면 드라이버 경계에서의 별도 증빙이 필요합니다.
이 조정은 입력의 진짜성만 바꾸며, 보호 신호 발생 시 자동 중단·대기(`docs/POLICY_AND_SAFETY.md`)와 필드별
재시도·제출 제한 정책은 그대로입니다.

입력 이벤트 계약은 격리 테스트에서 확인했습니다. 정리 전 운영에서 인증에 성공한 사례는
[1.5.4 업데이트 노트](../CHANGELOG.md)에 따로 기록했습니다. 이 사례는 보호 응답이 재발하지 않는다는 뜻이
아니며, 진단 정리 커밋의 실제 로그인 검증도 아닙니다. 설정을 변경했다면
`docker compose -f compose.yml --profile experimental-rail config --quiet`로 검증하고, 승인된 운영 절차에
따라 반영합니다.

`KORAIL_LOGIN_UNWRAP_TRANSPORT`는 로그인 제출 전송 경로를 복원하는 설정입니다(t_879c514e). 기본값은
`false`이며, 제출이 `open()` 뒤에서 정체하던 문제를 해결합니다. 메커니즘 귀속 정정(t_b10d1ab6 해부):
당시 기록의 "사이트 측 BotManager 에이전트가 챌린지 판정(dynaPath `-8003`) 중 로그인 POST를 send 계층에서
보류"는 현 세대(BM-browser-agent-1.9.1) 정적 분석으로 반증됐습니다 — 에이전트 send 래퍼는 전 분기
네이티브 전송 1회로 수렴(fail-open)하고, -8003 판정 지점은 서버이며(클라이언트에 -8003 상수가 없음),
관측상의 두 분기 갈라짐(요청 무음·서버 거부)은 관측 계층(옵저버의 비동기 기원 스택 조건 XHR 드롭)
사각지대로 설명됩니다. 재발 시 남는 클라이언트측 후보(dp.helper 교체 클래스 게이트)는 강한
가설로만 기록되어 있습니다. 자격 증명 클릭 직전 현재 문서에 숨김 iframe
레짐을 만들어 그 레짐의 XHR 참조를 메인 프레임 프로토타입에 대입(사이트 봇 관리 에이전트의 래핑을
우회)하고, 항등 검증으로 확인한 뒤 원시 전송 경로로 진행합니다. 실패하면 페이지를 그대로 둔 채 수정
전 경로로 진행합니다(fail-open) — 대입과 항등 검증은 하나의 동기 페이지 평가라 부분 교체가 관측될
가능성은 좁고, 로그인 판정 자체는 바꾸지 않습니다. 문서 시작 시점 JS 주입 없이 보통 `execute_script` 경로만 쓰므로 진단이 "해당 시점의 현재
문서에만 적용"이라는 원칙과 같은 선상에 있습니다. 스크립트에 넘기는 5000ms는 페이지 평가 제한이고 pydoll CDP 핸들러 대기는 별도 60초
상한이라, 렌더러가 정지한 상태에서는 클릭까지 최장 약 60초 지연할 수 있다는 한계가 있습니다. 이
복원은 요청 전송 경로만 복구하며 서버의 계정·신뢰 판정(`-4001` 등)을 뒤집지 못한다는 한계도
있습니다. 이 값은 compose의 어댑터 패스스루 줄로 전달되므로 환경변수를 바꾼 뒤에는
컨테이너 재생성이 있어야 반영됩니다. 하네스 증거와 한계 판정은 카드 t_879c514e 보고에
기록했습니다.

2026-12-16에 기본값을 켬에서 꺼짐으로 반전했습니다(t_c20a47ed, 킬스위치 OFF 병합). 와이어 수준
복구는 하네스 실측으로 증명됐지만 프로덕션 실패층(클릭 후 요청 미발송)과 무관하다는 조사
결론(t_a2165599)이 있어 기본 경로는 수정 전 동작입니다. 재개 조건은 서버 신뢰 회복 관측(다른
클라이언트 로그인 성공 또는 명시 거절 0 지속)이며, 그때까지는 플래그를 `true`로 켠 환경에서만
언랩 전송을 씁니다.

로그인 자격증명 필드 1회 재입력 계약(t_f7be51dd): 입력 후 게이트가 필드별로 기대 값과 실제 값을
비교해 불일치를 찾으면, 그 필드만 지운 뒤 한 번 다시 입력하고 다시 게이트를 통과시킵니다. 제출
재시도가 아니며, 실패 단계 코드·게이트·제출 정책은 그대로입니다. 지우기도 입력과 같은 서명으로
보냅니다 — 기본 경로에서는 Ctrl+A·Backspace 키 이벤트(우리가 소유한 raw CDP humanize 층), 라이브러리
경로로 되돌린 운영에서는 pydoll 자신의 `clear()`를 쓰고, 지운 뒤에도 실제로 비어 있는지 같은 검증
JS로 확인합니다. 다시 입력한 뒤에도 불일치하면 기존처럼 `login_input_mismatch`로 fail-closed하고
자격증명 POST를 보내지 않습니다. 복구 결과는 `KORAIL login input retype field=… outcome=…`
(고정 어휘 recovered/clear_failed/still_mismatch) 로그와 페이지 채증 payload의
`input.retype`/`input.probe`에 남고, 포렌식은 원문 대신 길이와 위치 불일치 개수만 기록합니다
(`expected_value_length`, `fresh_value_length`, 회원번호 필드 한정 `mismatch_position_count`).
비밀번호는 길이 비교만 채증되고 위치 개수는 남기지 않습니다. 이 계약이 실제 운영사 로그인에서 1자
유실을 몇 번 복구하는지는 배포 후 운영 확인 항목입니다.

공식 앱 인계는 일반 선택 기능과 달리 경로별 실기기 QA를 통과한 배포에서만 켭니다. 기본값은 모두 꺼져 있습니다.

- 코레일+ 예매: `VITE_KORAIL_BOOKING_DEEPLINK_ENABLED`, `VITE_KORAIL_BOOKING_VALIDATED_VERSION`
- 코레일+ 승차권: `VITE_KORAIL_TICKET_DEEPLINK_ENABLED`, `VITE_KORAIL_TICKET_VALIDATED_VERSION`
- SRT 예매 홈: `VITE_SRT_MAIN_DEEPLINK_ENABLED`, `VITE_SRT_MAIN_VALIDATED_VERSION`
- SRT 승차권 확인: `VITE_SRT_TICKET_DEEPLINK_ENABLED`, `VITE_SRT_TICKET_VALIDATED_VERSION`

각 enabled 값은 대응하는 검증 버전이 함께 있어야 동작합니다. 코레일+ 예매·승차권, SRT 예매 홈·승차권 확인을 독립적으로 켭니다. SRT ticket은 `srapp://main`에 고정 문자열 extra `btnNo=2`만 전달합니다. 이 경로는 웜 실행에서 `승차권 확인` 화면을 열어도 기존 WebView 목록을 다시 조회하지 않을 수 있으므로, 결제 카드에는 방금 예약이 비어 보일 때 하단 `승차권 확인`을 한 번 더 누르라는 안내를 표시합니다. 공개 refresh extra가 없는 상태에서 두 번째 intent나 내부 클릭을 자동화하지 않습니다. 검증된 intent는 사용자 클릭에서 외부 anchor로 열어 앱이 없을 때 공식 HTTPS fallback이 PWA를 덮지 않고 Custom Tab에서 열리게 합니다. SRT main은 웜 실행에서 현재 SRT 화면을 유지할 수 있으므로 목적 화면 행렬을 통과하기 전 켜지 않습니다. 1.4.8부터 웹 컨테이너가 시작할 때 이 값들을 `.env`에서 읽어 `/runtime-config.js`로 내보내므로, 공식 서명 릴리스 설치도 `.env`를 따르고 값을 바꾼 뒤 `web` 서비스만 다시 만들면 됩니다. CLI 관리형 설치는 웹의 **설정 → 서버 설정**에서 바꾸면 재생성까지 처리합니다. 스위치가 `true`·`false`가 아니거나 버전이 영문·숫자와 `.+_-` 64자 이내가 아니면 그 값은 버려지고 웹 컨테이너 로그에 `railwait-web: ignored …`가 남습니다. Git 설치는 빌드 때도 같은 값을 넣으므로 브라우저가 `/runtime-config.js`를 받지 못한 경우(오프라인)에만 빌드 값으로 동작합니다. PWA가 설치 앱 버전을 확인하는 기능은 아니며 앱 업데이트가 확인되면 해당 플래그를 먼저 끄고 재검증합니다. 절차와 합격 기준은 [Android 공식 앱 인계 검증](ANDROID_APP_HANDOFF_QA.md)을 따릅니다.

딥링크 QA 값을 Bash의 임시 `export NAME=value`나 PowerShell 프로세스의 `$env:NAME="value"`에만 넣으면 그 프로세스가 끝난 뒤 다음 재생성에서 Compose 기본값 `false`가 적용됩니다. 같은 장비에서 재부팅·재생성 뒤에도 유지할 QA 값은 커밋하지 않는 로컬 `.env`에 기록합니다. 재생성 뒤 `docker compose exec web wget -qO- http://127.0.0.1:8080/runtime-config.js`나 브라우저의 `/runtime-config.js`에서 enabled 값과 대응 검증 버전을 확인합니다. 이 응답에는 이 여덟 값만 있으며, 비밀값까지 출력하는 `docker compose config --format json`은 쓰지 않습니다. 기존 Chrome 탭과 실행 중 PWA는 페이지를 연 때의 값을 계속 쓰므로 재생성 뒤 완전히 새로고침하거나 닫고 다시 엽니다.

비밀값을 바꿀 때는 기존 데이터와의 호환성을 먼저 확인하세요. 특히 `SECRET_ENCRYPTION_KEY`를 잃어버리면 저장된 철도 계정과 알림 비밀값을 복구할 수 없습니다.

## 첫 관리자 계정

기본값은 로컬 로그인(`AUTH_MODE=local`)입니다. 아래 최초 가입 절차는 로컬 로그인에만 적용됩니다. 처음부터 `AUTH_MODE=oidc`로 시작하면 API가 비밀번호 없는 관리자 한 명을 준비합니다.

**설정 → 보안 → OpenID Connect (OIDC)**에서 공급자를 설정하고 SSO를 켜거나 끌 수 있습니다. 전환하면 모든 기기에서 다시 로그인해야 합니다. 웹에 저장한 값은 `.env`보다 우선하며 API를 재시작해도 유지됩니다. 발급자를 바꾸거나 접속 주소를 변경하기 전에 [전환 조건과 서버 복구 방법](OIDC.md)을 확인하세요. 일반 서버 설정 편집기에서는 인증 환경변수를 바꿀 수 없습니다.

관리자 계정이 하나도 없을 때만 새 계정을 만들 수 있습니다.

1. `.env`에서 `AUTH_INITIAL_REGISTRATION_ENABLED=true`로 시작합니다.
2. 화면에서 관리자 계정을 만듭니다.
3. 값을 다시 `false`로 바꿉니다.
4. API 서비스를 다시 만듭니다.

```console
docker compose -f compose.yml up -d --force-recreate api
```

여러 사용자를 위한 가입이나 초대 기능은 없습니다.

## 다른 기기에서 접속하기

### 로컬 컴퓨터

기본 주소는 `http://127.0.0.1`입니다. 기본 설정에서는 같은 네트워크의 다른 기기에서도 바로 접속할 수 없습니다.

### Tailscale

개인용으로 운영한다면 Tailnet 내부에서만 접속할 수 있도록 구성하는 방식을 권장합니다.

```console
tailscale serve --bg http://127.0.0.1:80
```

앱 화면은 현재 요청이 Tailscale Serve, Funnel, 일반 HTTPS 또는 다른 reverse proxy를 통과했는지 신뢰성 있게 판정하지 않습니다. 따라서 접속 경로를 확인하지 않은 `Tailscale 보호됨` 배지를 표시하지 않습니다. 실제 보호 여부는 `tailscale serve status`, Tailnet ACL과 외부 노출 설정으로 확인하세요.

HTTPS 주소를 사용하면 `AUTH_COOKIE_SECURE=true`로 설정하고, 허용 출처도 실제 접속 주소와 일치시킵니다. 1.4.5부터는 이 컴퓨터의 loopback 주소(`localhost`·`127.0.0.1`·`[::1]`)로 연 화면이 그 주소와 정확히 같은 Origin을 보내면 허용 출처에 없어도 받아들이고, 평문 HTTP면 세션 쿠키에 Secure를 붙이지 않습니다. 다른 기기나 LAN 주소로 접속하려면 지금처럼 허용 출처에 등록합니다.

### 공개 도메인

인터넷에 공개하려면 다음 항목을 함께 준비해야 합니다.

- 실제 도메인과 DNS
- 80·443 포트 접근
- `SITE_ADDRESS`
- Caddy의 외부 바인드 주소
- `AUTH_ALLOWED_ORIGINS`, `CORS_ORIGINS`
- `AUTH_COOKIE_SECURE=true`

관리자 등록 기능을 닫지 않은 상태로 인터넷에 공개하지 마세요.

## 업데이트와 재배포

코드, Dockerfile, Compose 또는 실행 이미지를 바꿨다면 일부 서비스만 이전 버전으로 남겨 두지 말고 모두 같은 버전으로 다시 만듭니다. 실행 중인 예약 호출을 보호하려면 raw `docker compose up -d --force-recreate` 대신 운영 스크립트를 사용합니다.

Git으로 새 버전을 받아 적용하는 전체 순서는 이 절 끝의 [Git으로 새 버전 받아 재가동하기](#git으로-새-버전-받아-재가동하기)를 따릅니다.

| 작업 | Linux Bash | Windows PowerShell |
| --- | --- | --- |
| 실행 작업 요약 | `bash ./scripts/ops.sh drain-status` | `./scripts/ops.ps1 drain-status` |
| 현재 `.env.example` 기반 안전한 전체 재배포 | `bash ./scripts/ops.sh experimental` | `./scripts/ops.ps1 experimental` |
| 실험 프로필을 사용하지 않는 기본 구성 재배포 | `bash ./scripts/ops.sh up` | `./scripts/ops.ps1 up` |
| 재배포 뒤 상태 | `bash ./scripts/ops.sh status` | `./scripts/ops.ps1 status` |

`drain-status`는 worker별 진행 중 작업 수와 task 이름만 보여 주며 task 인자나 계정 정보를 출력하지 않습니다. 결과는 그 순간의 참고값이고, 확인 직후 새 작업이 시작될 수 있으므로 `0건`만을 안전 조건으로 사용하지 않습니다.

`up`은 설정 검증과 전체 build 뒤 다음 순서로 재배포합니다.

1. `proxy`를 멈춰 새 외부 요청을 차단합니다.
2. `scheduler`를 멈춰 새 주기 작업 발행을 차단합니다.
3. Celery worker에 정상 종료를 요청하고 실행 중 작업이 끝날 때까지 기다립니다. worker의 5분 종료 유예 동안 KORAIL·SRT sidecar는 계속 실행됩니다.
4. API의 진행 중 요청을 종료한 뒤 나머지 서비스를 같은 revision으로 강제 재생성합니다.

KORAIL·SRT 실험 프로필이 실행 중이면 기본 `up`은 중단하고 Linux에서는 `bash ./scripts/ops.sh experimental`, Windows에서는 `./scripts/ops.ps1 experimental`을 사용하도록 안내합니다. 이 명령도 같은 drain 순서를 적용한 뒤 sidecar를 포함한 프로필 전체를 다시 만듭니다. 백업·복원이 실행 중일 때는 재배포하지 않습니다.

현재 `experimental` 명령은 `compose.yml`의 기본 KORAIL 구성을 사용합니다. 이 구성은 내부 Xvfb에서
non-headless Chrome을 실행하지만 x11vnc·websockify와 host 6080 포트는 시작하지 않습니다. 따라서 실제
운영에 `compose.korail-gui.yml`을 추가할 필요가 없습니다.

무인 서버에서 앱 전용 profile을 유지하며 자동 로그인하려면 one-shot profile bootstrap을 마친 뒤 `.env`에
`KORAIL_BROWSER_PROFILE_MODE=dedicated_auto`를 설정합니다. `KORAIL_NOVNC_INPUT_ENABLED=false`를 유지하고
기본 `compose.yml`만 실행합니다. 이 모드는 서버에 저장된 계정과 기존 로그인 driver를 사용하며 일반 Chrome
profile·쿠키·비밀번호 저장소를 가져오지 않습니다. 보호 응답에서는 다른 입력 기법으로 전환하지 않고 기존
provider cooldown을 적용합니다.

영속 profile은 인증 actor만 사용합니다. readiness probe와 공개 읽기 검색은 항상 별도 임시 profile에서
실행하고 종료하므로, 인증용 Chrome이 살아 있는 상태에서도 같은 profile의 singleton lock을 경쟁하지
않습니다. 로그인 세션이 `ready`인데 읽기 조회가 `stage=browser_launch`로 실패하면 영속 profile을 강제로
잠금 해제하거나 Chrome을 추가 기동하지 말고, 실행 이미지가 이 분리 계약을 포함하는지 먼저 확인합니다.
전용 profile의 Chrome이 SIGKILL 등으로 강제 종료되면 `SingletonLock`·`SingletonSocket`·`SingletonCookie`
symlink가 profile에 남을 수 있고, 종료 후 정리가 실행되지 않아 같은 어댑터 내 다음 전용 profile 기동이
CDP 응답 없이 멈출 수 있습니다. 기동 전에 lifecycle이 `SingletonLock`의 PID 생존 여부와 해당
`--user-data-dir`를 사용하는 Chrome 프로세스를 확인해, 미점유로 판정된 경우에만 세 Singleton* symlink를
제거하고 기동합니다. 점유 중이거나 점유 여부를 판정할 수 없으면 파일을 건드리지 않고 기존 경로로 기동하므로
수동으로 Singleton* 파일을 지우지 않습니다. 판정과 제거 결과는 로그에
`event=dedicated_singleton_prelaunch_cleaned|skipped|checked`와 `reason=` 코드, 제거한 파일명만 남으며
PID·호스트명·profile 경로는 기록하지 않습니다. `reason=occupancy_unknown`이나
`reason=non_symlink_singleton_preserved`가 반복되면 Chrome 프로세스가 실제로 살아 있는지와 Singleton* 항목이
symlink가 아닌지 먼저 확인한 뒤, 살아 있는 Chrome이 없을 때만 어댑터를 정상 재시작합니다.

격리 fullstack 검증은 운영 `.env`를 상속하더라도 `KORAIL_BROWSER_PROFILE_MODE=ephemeral`을 강제로 사용합니다.

2026년 10월 11일 현재 Docker 표본에서는 noVNC를 시작하지 않은 상태로 adapter와 API를 재생성한 뒤
저장 계정의 자동 로그인이 `authenticated`·`ready`·재사용 가능으로 끝났습니다. 이어 adapter만 재시작한
검증에서도 12초 안에 `official_session=true`와 `authenticated`를 확인했습니다. 따라서 정상 운영에서는
VNC 접속이나 최초 수동 로그인을 절차에 포함하지 않습니다. 이 복구는 cold start의 즉시 헤더 확인이 양성일
때만 일어났고, 11월 1~2일의 adapter 시작 6회는 모두 헤더 음성으로 공식 확인 없이 바로 로그인을 제출했습니다
(11월 2일 12:53 KST 재생성 직후 `macro_err1`). 이제 `dedicated_auto`는 헤더가 음성이어도 로그인 화면으로 가기
전에 공식 `loginCheck`를 한 번 확인해 profile에 복원된 세션을 재사용합니다(로그
`stage=restored_session present=true|false`). 공식 세션이 실제로 사라졌으면 같은 driver가 저장 계정으로 다시
로그인하되, 시작 예열·keepalive 로그인은 아래 로그인 제출 간격 하한을 지키며, 보호 응답이면 재시도하지 않고
cooldown으로 닫습니다.

화면을 직접 확인해야 하는 짧은 진단에서만 [KORAIL 브라우저 화면 진단](../apps/api/KORAIL_BROWSER_DIAGNOSTICS.md)에
따라 noVNC overlay로 adapter 한 개를 다시 만듭니다. `--no-deps`를 유지해 이미 drain·재생성한 DB, Redis,
API와 worker를 다시 건드리지 않습니다.

```bash
docker compose -f compose.yml -f compose.korail-gui.yml --profile experimental-rail config --quiet
docker compose -f compose.yml -f compose.korail-gui.yml --profile experimental-rail up -d --force-recreate --no-deps korail-browser-adapter
```

진단이 끝나면 `compose.yml`만 사용해 adapter를 다시 만들고 비밀번호 파일을 제거합니다. 마지막에는
adapter의 `DISPLAY=:99`, X 접근, `/readyz`와 전체 profile health를 다시 확인합니다.

사용자 직접 로그인 세션을 재사용할 때는 같은 문서의 "앱 전용 live Chrome에서 직접 로그인하기" 절을
따릅니다. `korail-browser-profile-bootstrap`은 브라우저나 네트워크 없이 named volume·marker·권한만 준비하고
끝나는 일회성 작업입니다. 이후 `KORAIL_BROWSER_PROFILE_MODE=dedicated_manual`과
`KORAIL_NOVNC_INPUT_ENABLED=true`를 명시한 adapter가 전용 profile의 유일한 owner가 됩니다. 첫 확인의
`auth_required` 뒤 adapter를 재시작하지 않고 그 live Chrome에서 직접 로그인한 다음, 같은 계정 세대로 다시
확인해 `ready`를 얻습니다. 로그인 완료가 새 탭에서 일어나 기존 조회 탭의 화면이 낡아 있어도 현재 구현은
그 조회 탭의 읽기 전용 공식 세션 확인을 먼저 사용합니다. 양성일 때만 검색 화면을 갱신하고, 비인증·확인
불가는 `auth_required`로 유지합니다. 같은 세대의 수동 인계는 일반 재사용 시간·횟수 제한이 지나도 현재
live Chrome을 먼저 검사합니다. Chrome 창이나 adapter 컨테이너를 닫으면 메모리 인계는 끝나며, 전용 profile의
공식 세션이 복원될 수는 있지만 보장하지 않습니다. 재시작 뒤에는 세션 확인을 다시 통과해야 합니다.
최초 인증이 `ready`가 된 뒤에는 API session manager가 재사용 만료 전에 자동으로 공식 세션을 확인합니다.
같은 자격증명 지문이면 TTL 만료나 계정 세대 갱신만으로 live Chrome을 교체하지 않으며, 다른 지문은 즉시
분리합니다. adapter와 Redis만 띄운 화면 진단에는 이 관리자가 없으므로 장기 자동 운영 검증이 아닙니다.

단계적 종료 중 Docker 오류가 발생하면 새 이미지 재생성을 강행하지 않고, 그 전에 실행 중이던 proxy·scheduler·worker·API 컨테이너를 다시 시작한 뒤 오류를 반환합니다. 이 자동 복구도 실패했다는 경고가 나오면 플랫폼별 운영 스크립트의 `status`로 중간 종료 상태를 확인하고 같은 프로필의 기존 컨테이너를 먼저 복구합니다.

수동 `docker compose up -d --force-recreate`가 종료 유예 중 끊기면 Compose가 만든 `<기존 ID>_<서비스명>` 교체 컨테이너와 기존 stateful service가 동시에 남을 수 있습니다. 특히 같은 volume을 공유하는 Redis가 둘 이상 실행된 상태를 정상으로 간주하지 않습니다. project·service label로 중복을 확인하고 기존 container와 생성된 교체본을 구분해 단일 instance로 복구한 뒤 `rdb_last_bgsave_status`와 `aof_last_write_status`가 `ok`인지 확인하고, 그 사이 Redis 오류를 관측한 worker를 다시 시작합니다. volume을 삭제하거나 `down -v`로 복구하지 않습니다. 가능하면 이 상태를 만들지 않도록 위 운영 스크립트를 사용합니다.

worker, API와 두 sidecar에는 5분의 `stop_grace_period`가 적용됩니다. 이는 KORAIL 브라우저 클라이언트의 최대 70초 drain과 provider 요청 timeout 뒤 정리를 위한 상한입니다. 이 시간에 `Ctrl+C`를 반복하거나 `docker kill`로 강제 종료하면 Celery late ACK와 DB reconciliation이 있더라도 실행 중 브라우저 세션 자체는 보존되지 않습니다. 유예를 초과한 작업이 있으면 재배포를 강행하지 말고 worker·sidecar 로그와 예약 상태를 먼저 확인합니다.

확인할 항목:

- 데이터베이스 마이그레이션과 로그 초기화 서비스가 정상 종료했는지
- 장기 실행 서비스가 `healthy`인지
- `http://127.0.0.1/`이 열리는지
- API의 `/healthz`, `/readyz`가 정상인지
- 최근 로그에 반복되는 오류가 없는지
- 브라우저에서 새로고침한 화면 아래 푸터의 릴리스 버전·업데이트 날짜가 [업데이트 노트](../CHANGELOG.md) 맨 위 항목과 같은지
- API 서버의 `/openapi.json` 응답에서 `info.version`이 배포한 API 패키지 버전과 같은지

푸터 버전은 웹 이미지를 다시 만든 시점의 값입니다. 재배포 뒤에도 이전 버전이 보이면 먼저 새로고침해 보고, 그래도 같으면 `web` 서비스가 새 이미지로 재생성됐는지 확인합니다. 설치형 PWA는 navigation을 network-first로 처리하므로 온라인 상태에서 다시 열면 새 버전을 받습니다.

앱 스크립트나 외부 스타일을 받지 못하면 기본 HTML의 `레일웨잇 화면을 불러오는 중입니다`와
`다시 불러오기` 링크가 남습니다. 링크는 JavaScript 없이 현재 주소를 다시 요청하고 정상 앱 시작 뒤
안내는 교체됩니다. 이 표시는 서버가 정상 가동 중이거나 로그인·좌석 조회가 성공했다는 뜻이 아닙니다.
로컬 검증 후 전체를 중지하고 서버만 운영하는 경우에는 로컬 주소로 계속 접속할 수 없습니다.
예전 캐시 HTML에는 연결 안내가 없으므로 온라인에서 새 HTML을 한 번 받기 전에는 빈 화면 개선이
적용되지 않습니다. 안내 표시를 위해 계정·쿠키·서비스 워커를 삭제하거나 로컬 서비스를 자동 시작하지
않으며, 실제 운영 중인 서버 주소와 네트워크 연결을 확인합니다.

캐시된 현재 앱이 실행된 상태에서 API에 연결할 수 없으면 로그인 경계의 `서버 연결을 확인해 주세요`와
재확인 버튼이 보일 수 있습니다. 이는 기본 HTML의 앱 시작 안내와 다른 단계이며, 로컬 서버를 중지한
상태에서도 캐시된 화면은 표시될 수 있습니다. 화면 표시만으로 서버 가동이나 철도사 인증을 판단하지 않습니다.

Linux의 `experimental` 명령은 `docker compose up --wait --wait-timeout 180`을 사용하므로 성공 종료 시 선택 프로필의 장기 서비스가 실행·healthy 상태입니다. 제한 시간 안에 준비되지 않으면 서비스 상태 표를 출력하고 원래 오류 코드를 반환합니다. 이 판정은 migration·log-init의 성공 종료나 실제 운영사 접근 성공을 대신하지 않으므로 `status`, 일회성 작업의 `exited 0`, 각 sidecar의 `/readyz`와 실제 읽기 조회 결과를 별도로 기록합니다.

문서나 공개 이미지 파일만 바꾼 경우에는 전체 서비스 재배포가 필요하지 않습니다.

### 관리형 설치에서 영속 프로필 켜기

기본 `ephemeral` 프로필은 어댑터가 다시 시작할 때마다 KORAIL 세션을 잃어 새로 로그인하고, 이 로그인이 막히면 30분
보호 대기가 생깁니다(11월 19일 관측은 [관리형 설치 검증 기록](#관리형-설치-검증-기록)). 서버에서 상시 운영한다면
`dedicated_auto` 영속 프로필로 바꿔 재시작 뒤에도 세션을 이어 쓸 수 있습니다. 공식 서명 릴리스 묶음에는 Git 설치의
`korail-browser-profile-bootstrap` 서비스가 없으므로, 관리형 설치에서는 설치된 브라우저 이미지로 같은 일회성 작업을
실행합니다. 이 작업은 브라우저와 네트워크 없이 프로필 볼륨에 표식 파일과 0700 권한만 준비합니다.

1. 설치 기록 `.railwait/install.json`에서 `compose_project`(아래 `<프로젝트>`)와 `docker_context`를 확인하고, 지금 설치한
   릴리스의 `releases/<버전>/compose.release.yml`에서 `korail-browser-adapter`의 `image`(아래 `<브라우저 이미지>`)를 찾습니다.
2. 프로필 볼륨을 준비합니다. `KORAIL dedicated browser profile initialized`가 출력되면 됩니다. 이 단계 없이 3단계만 하면
   어댑터가 프로필 표식을 찾지 못해 KORAIL 브라우저를 시작하지 못합니다(`browser_profile`).

   ```bash
   docker --context <docker_context> run --rm --pull never --init --network none --read-only --user pwuser \
     --cap-drop ALL --security-opt no-new-privileges:true \
     -e KORAIL_BROWSER_PROFILE_DIR=/var/lib/rail-waitlist/korail-browser-profile \
     -v <프로젝트>_korail_browser_profile:/var/lib/rail-waitlist/korail-browser-profile \
     --entrypoint /usr/local/bin/start-korail-browser-profile-bootstrap <브라우저 이미지>
   ```

3. 설치 폴더 `.env`의 `KORAIL_BROWSER_PROFILE_MODE`를 `'dedicated_auto'`로 바꿉니다. 웹 **서버 설정**의 **고급: .env 직접
   편집**으로 바꿔도 되며, 이때는 적용하면서 앱 서비스를 다시 시작하므로 4단계가 필요 없습니다.
4. `railwait restart --path <설치 폴더>`나 웹의 **서비스 다시 시작**으로 반영합니다.

처음 다시 시작하면 프로필이 비어 있으므로 저장 계정으로 한 번 새로 로그인하고, 이 로그인은 막혀 30분 뒤에 성공할 수
있습니다. 그 뒤로는 다시 시작해도 프로필에 남은 세션을 먼저 확인해(`official_session present=true` 또는
`stage=restored_session present=true`) 자격증명을 다시 제출하지 않습니다. 세션이 서버에서 만료됐으면 같은 driver가
저장 계정으로 다시 로그인합니다. 프로필 볼륨에는 로그인 세션이 들어 있으므로 진단 첨부나 복제에 넣지 않습니다. 원래대로
돌리려면 `.env`를 `'ephemeral'`로 되돌리고 다시 시작합니다.

### Git으로 새 버전 받아 재가동하기

이미 설치해 운영 중인 서버를 새 버전으로 올리는 순서입니다. 저장소 루트에서 실행하고, 각 단계의 결과를
확인한 뒤 다음 단계로 넘어갑니다. Git 명령은 Linux Bash와 Windows PowerShell에서 같습니다.

1. 현재 버전을 기록하고 로컬 변경을 확인합니다. 화면 푸터의 버전과 지금 커밋 해시를 적어 두면 문제가
   생겼을 때 되돌아갈 기준이 됩니다.

   ```console
   git rev-parse --short HEAD
   git status --short
   ```

   `git status`에 변경이 보이면 그대로 받지 말고 `git stash push -m "before-update-YYYYMMDD"`로 보관하거나
   커밋합니다. 보관한 변경은 자동으로 다시 적용되지 않으므로, 계속 필요하면 재가동을 확인한 뒤
   `git stash list`로 찾아 새 버전과 충돌하지 않는지 보고 다시 적용·재배포합니다. `.env`, `secrets/`, `logs/`는
   Git이 추적하지 않아 이 단계와 pull의 영향을 받지 않습니다. 변경을 지우려고 `git reset --hard`나
   `git clean`을 실행하지 마세요.

2. 받을 변경을 먼저 봅니다.

   ```console
   git fetch origin
   git log --oneline HEAD..origin/main
   git diff --stat HEAD..origin/main
   ```

   [업데이트 노트](../CHANGELOG.md)의 새 항목과 `적용할 때` 안내를 읽고, 변경 목록에 `.env.example`,
   `compose*.yml`, `apps/api/migrations/`가 있는지 확인합니다. migration이 있고 암호화 백업을 설정했다면
   재배포 전에 [백업과 복원](#백업과-복원)의 `backup` 명령으로 백업을 먼저 만듭니다.

3. fast-forward로만 받습니다.

   ```console
   git pull --ff-only origin main
   ```

   실패하면 서버에만 있는 커밋이 있다는 뜻입니다. 병합하거나 강제로 덮어쓰지 말고
   `git log --oneline origin/main..HEAD`로 그 커밋이 무엇인지 먼저 확인합니다.

4. `.env`에 새 설정이 필요한지 확인합니다. `git diff <1단계 커밋>..HEAD -- .env.example`에 새 항목이 있으면
   설명을 보고 `.env`에 추가합니다. 이미 쓰고 있는 `POSTGRES_PASSWORD`, `SECRET_ENCRYPTION_KEY`, VAPID 키 같은
   값은 다시 만들지 않습니다. 값을 바꿨다면 `config` 명령으로 구성을 검사합니다.

5. 사용하는 프로필 전체를 다시 빌드하고 재가동합니다. 받은 변경이 문서뿐이면 이 단계는 건너뜁니다.

   Linux Bash:

   ```bash
   bash ./scripts/ops.sh drain-status
   bash ./scripts/ops.sh experimental
   ```

   Windows PowerShell:

   ```powershell
   ./scripts/ops.ps1 drain-status
   ./scripts/ops.ps1 experimental
   ```

   실험 프로필을 쓰지 않는 기본 구성은 `experimental` 대신 `up`을 사용합니다. 두 명령 모두 위에서 설명한
   순서로 worker와 API를 정리한 뒤 migration을 포함한 전체 서비스를 같은 revision으로 다시 만듭니다.

   `experimental`은 실행할 때마다 `.env`의 `EXPERIMENTAL_RAIL_ENABLED`, `KORAIL_BROWSER_ADAPTER_ENABLED`,
   `KORAIL_SEAT_MONITORING_ENABLED`, `SRT_PROVIDER_ADAPTER_ENABLED`, `SRT_SEAT_STATUS_ENABLED`,
   `SRT_SEAT_MONITORING_ENABLED`를 `true`로 다시 씁니다. 32자 이상인 기존 내부 adapter token은 그대로 둡니다.
   이 중 일부를 일부러 꺼 둔 서버라면 실행 전에 그 점을 확인하세요.

   서버에서 Docker 실행이나 root 소유 `.env` 때문에 관리자 권한이 필요하면 운영 스크립트만 `sudo`로 실행하고,
   Git 명령은 저장소를 소유한 계정으로 실행해 root 소유 파일이 생기지 않게 합니다. pull 뒤 migration이
   `Permission denied`로 멈추면 [제한적인 umask 뒤 Git 갱신 파일의 읽기 권한 오류](#제한적인-umask-뒤-git-갱신-파일의-읽기-권한-오류)를
   따릅니다.

6. 재가동 결과를 확인합니다. `status`로 장기 서비스가 모두 `healthy`인지 보고, 일회성 작업은
   `docker compose -f compose.yml --profile experimental-rail ps -a migration log-init`으로 `Exited (0)`인지
   확인합니다. 이어 위 "확인할 항목"의 `/healthz`·`/readyz`와 새로고침한 화면 푸터 버전이 업데이트 노트 맨 위
   항목과 같은지 봅니다. 실험 프로필이면 KORAIL·SRT sidecar의 `/readyz`와 adapter 로그도 확인하고, 로그인
   보호 신호가 기록되면 재시작이나 재배포를 반복하지 않습니다.

새 버전에서 문제가 생겨 되돌려야 하면 1단계에서 적어 둔 커밋으로 `git switch --detach <커밋>`을 실행하고 같은
운영 스크립트로 재배포합니다. 원인을 정리한 뒤에는 `git switch main`으로 돌아와 1단계부터 다시 진행합니다.
새 버전에 migration이 있었다면 코드만 되돌릴 때 DB 스키마와 맞지 않을 수 있으므로
[백업과 복원](#백업과-복원)을 함께 검토합니다.

### 설치 등록 재등록(수동)

CLI 관리형 설치는 설치 폴더의 `.railwait/install.json`에 릴리스와 Compose 파일 경로와 서비스별
기대 이미지를 기록합니다. CLI 업데이트 작업이나 관리 서비스를 거치지 않는 수동 방식, 예를 들어
Compose overlay 추가로 새 이미지를 배포하면 실행 중인 컨테이너만 새로워지고 설치 기록은 이전
버전에 남아, `railwait status`와 관리 화면이 계속 이전 릴리스를 표시하고 `healthy`가 `false`로
나옵니다. 설치 등록 재등록은 컨테이너를 재시작·재재생성하지 않고 설치 기록만 실행 중인
컨테이너에 맞게 다시 쓰는 절차입니다. 먼저 정식 경로(웹 앱 업데이트, `railwait update`,
로컬 패키지 업데이트)를 시도하고 모두 막힌 것을 확인한 뒤에 이 절차를 씁니다.

이 절차를 만든 경위(2026-12-04 새벽, mac 운영 설치): 공식 1.5.3 설치 위에 overlay
(`releases/overlay/compose.local-v1.5.8.yml`) 수동 배포로 v1.5.8이 돌고 있었지만 세 정식 경로가
모두 막혀 있었습니다. 각 사유는 CLI 소스(`apps/cli/internal/install/update.go`의 `makePlanMode`와
계획 게이트)로 확인한 사실입니다.

1. 공식 앱 업데이트: 서명된 1.5.8 릴리스 번들에 1.5.3에서의 `compatible_from`이 없어
   `대상 릴리스가 현재 버전에서의 업데이트를 허용하지 않습니다`로 막힙니다. DB revision도
   다릅니다(서명 번들 0042 vs 실행 DB 0043 — 같아야 통과).
2. 로컬 패키지 업데이트: `release_source`가 `local_package`가 아닌 설치는 로컬 패키지를
   적용할 수 없습니다. 공식 설치는 `release_source`가 비어 있어 거부됩니다. 이를 우회해도
   postgres·redis 이미지 문자열과 DB revision 동일성을 요구합니다.
3. 서비스 구성 비교: `expected_images`가 공식 설치 때 기록된 ghcr 1.5.3 이미지 문자열
   기준이라 overlay로 실행 중인 로컬 빌드 이미지와 비교하면 항상 불일치합니다.

#### 사전 조건

- `railwait status --path <설치 폴더>`로 서비스가 모두 정상인 것을 먼저 확인합니다. 이 절차는
  기록 파일만 바꾸고 컨테이너를 재시작하지 않습니다.
- `.railwait/install.json`을 같은 폴더에 백업 접미사를 붙여 복사합니다. 예:
  `cp .railwait/install.json .railwait/install.json.bak-pre<새 버전>-<YYYYMMDD-HHMM>`.
- DB revision은 서명 릴리스 번들의 기록이 아니라 실행 중인 값으로 씁니다. 실행 값은 CLI가
  계획 검증 때 쓰는 것과 같은 형태로 API 컨테이너에서 읽기 전용 조회합니다:
  `docker compose … run --rm --no-deps -T api python -m rail_waitlist.maintenance --database-revision`

#### 반드시 지킬 불변식

| 항목 | 규칙 | 근거 |
| --- | --- | --- |
| `expected_images` | 실행 중 컨테이너의 `docker inspect` `.Config.Image` 문자열과 서비스별 정확히 일치 | `apps/cli/internal/install/status.go`의 `statusState`: 문자열 일치와 project label 일치일 때만 healthy |
| `compose_file` | `<설치 폴더>/releases/<기록된 릴리스>/compose.release.yml` 형태의 절대경로 | 설치 기록 계약 검증이 다른 경로를 거부(`state.go`의 `ReadState`) |
| `bundle_hashes` | `releases/<릴리스>/` 디렉터리 파일의 실제 sha256으로 전부 갱신 | 불일치하면 업데이트 계획이 `현재 릴리스 파일의 검증 지문이 일치하지 않습니다`로 정지(`update.go`의 `makePlanMode`) |
| Compose 파일 | 환경 변수와 시크릿 파일 참조를 보존하고 실제 값을 넣지 않음. 구성 검사는 `docker compose config --quiet`로만 실행 | 비밀값 경계(AGENTS.md) |

#### 절차

1. `releases/<새 버전>/` 디렉터리를 만듭니다. 직전 릴리스 디렉터리에서 `infra/`와
   `.env.example`을 복사합니다. 기존 Compose 원본에 실제 사용 중인 이미지와 필요한 overlay 설정을
   병합해 `compose.release.yml`로 저장합니다. 환경 변수는 참조로 남기고 상대 경로가 새 디렉터리에서도
   같은 자원을 가리키는지 확인합니다. 로컬 빌드는 파일에 출처를 명시합니다. 현재 프로젝트명, 프로필,
   설치 경로, 환경 파일을 지정해 `docker compose config --quiet`로 검증합니다.
2. `.railwait/install.json`을 갱신합니다. `release`를 새 버전으로, `compose_file`을 위 형식,
   `expected_images`를 실행 중 컨테이너의 `Config.Image` 문자열로, `database_revision`을 사전
   조건에서 실측한 실행 값으로 바꿉니다. id·project·port·profiles 등 나머지 필드는 바꾸지 않습니다.
3. `bundle_hashes`를 새 `releases/<새 버전>/` 파일들의 실제 sha256로 다시 씁니다.
4. `railwait status --path <설치 폴더>`가 새 릴리스와 `healthy: true`를 출력하는지 확인합니다.
   `install.json` 계약 검증이 실패하면 사전 조건의 백업으로 되돌리고 다시 시작합니다.
5. 되돌리기는 백업한 `install.json`을 복구하면 끝입니다. 컨테이너 변경이 없어 앱에는 영향이
   없습니다.

집행 실측(mac, 2026-12-04 01:13 KST): 재등록 뒤 `railwait status`가 `릴리스: 1.5.8 · 설치 단계:
complete · healthy: true`를 14개 서비스 전체에서 출력했고(이 문서를 쓸 때 재확인), 백업은
`.railwait/install.json.bak-pre158-20261204-0102`로 보존했습니다.

#### 재등록 뒤에 남는 드리프트

- 호스트 관리 CLI 바이너리(`.railwait/bin/railwait`)는 설치 때 버전(이 설치는 1.5.3)으로
  남습니다. `railwait manager upgrade --path <설치 폴더>`로 새 버전 CLI를 교체하기 전까지는
  `railwait --version` 출력만 이전 버전입니다. 교체는 관리 서비스 배포 변경이므로 사용자
  승인 뒤에 별도로 실행합니다.
- 과거에 `.env` 값이 직접 들어간 설치 파일은 환경 파일 변경을 따라가지 않습니다. 내용을 출력하지
  말고 새 등록 파일에 원래의 참조를 복원한 뒤 구성과 파일 해시를 검증합니다.
- 다음 수동 기동에는 재등록된 파일을 사용합니다. 이미 합쳐 둔 overlay를 다시 추가하지 않습니다.
  재등록은 해당 호스트의 실행 버전만 맞춥니다. 서명 릴리스 게시와 관리 CLI 교체는 별개입니다.

## 선택 프로필

### 철도사 실험 기능

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh experimental` | `./scripts/ops.ps1 experimental` |

이 명령은 KORAIL Chromium과 SRT 연동 서비스를 포함한 `experimental-rail` 프로필 전체를 다시 빌드하고, 진행 중 worker와 API를 먼저 drain한 뒤 생성합니다.

KORAIL adapter의 기본 non-headless 가상 화면은 외부에 공개되지 않습니다. noVNC overlay는 위 "업데이트와
재배포" 절처럼 화면이 꼭 필요한 짧은 진단에서만 적용합니다.

`korail_browser_profile` volume은 기본 `ephemeral` 모드에서는 인증에 사용하지 않습니다. 명시적으로
`dedicated_auto` 또는 `dedicated_manual`을 선택하고 one-shot bootstrap을 마친 경우에만 앱 전용 Chrome
경계가 됩니다. 이 volume은
로그인 세션을 포함할 수 있으므로 일반 백업·복제·진단 첨부에서 제외하고 외부에 공유하지 않습니다. 일반
Chrome의 기본 profile 경로나 쿠키를 이 volume에 복사하지 않습니다. 실제 KORAIL 로그인은 profile을 다시
열었을 때 유지된 표본과 사라진 표본이 모두 있으므로 profile 복원만 성공 조건으로 삼지 않습니다.
`dedicated_auto`는 재시작 뒤 공식 세션 확인이 실패하면 저장 계정으로 자동 로그인을 한 번 수행하고,
`dedicated_manual`은 새 live Chrome에서 사용자가 다시 직접 로그인합니다. 정상 실행 중에는 API session
manager가 같은 자격증명 지문의 세션을 자동 재확인합니다. 2026년 10월 11일 `dedicated_manual`에서는 같은
live Chrome과 계정 세대의 인계를, `dedicated_auto`에서는 무인 최초 인증과 adapter 재시작 뒤 자동 복구를
각각 확인했습니다. 이어 `dedicated_auto`의 인증 Chrome을 유지한 채 임시 검색 profile로 서울→부산 열차
16편의 공식 읽기 조회를 확인했습니다. 예약·결제 복구는 별도 완료 조건입니다.

`.env.example`은 `experimental-rail` 프로필과 KORAIL·SRT 좌석 확인·백그라운드 감시 설정을 기본 활성화합니다. adapter token을 각각 32바이트 이상 무작위 값으로 채운 뒤 위 명령으로 전체 프로필을 실행해야 하며, 코드 설정이나 환경변수가 누락된 직접 실행은 fail-closed합니다. 예매 시도는 기본적으로 꺼진 별도 운영사 gate, 로그인 확인을 마친 철도 계정과 작업별 정책이 추가로 필요합니다.

v1.2.11부터 이 프로필에는 `KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD`도 필수입니다.
실험 프로필을 실행하지 않는 구성에서는 선택 항목이며 기본 Compose 구성 검사·실행을 막지 않습니다.
`secrets.token_urlsafe(32)`로 만든 URL-safe 무작위 32바이트 이상 값을 `.env`에만 저장합니다.
Compose는 이 값으로 제한 계정 `korail-cooldown`의 내부 Redis URL을 만들며 별도 외부 주소를 입력받지
않습니다. 비밀번호·전체 URL·ACL 원문을 로그나 진단 첨부에 출력하지 않습니다. 구성 검사는
`docker compose config --quiet`로 진행합니다. 코드·Compose를 적용하는 경우 사용 프로필 전체를
재빌드·강제 재생성하고 실제 계정 로그인·읽기 조회는 health와 별도로 확인합니다.

실험 기능은 안정적인 성공을 보장하지 않습니다. 보호 안내나 호출 제한이 나타나면 반복 실행하지 말고 중단 시간을 지키세요.

#### ARM64 네이티브 Chromium 판정

2026년 8월 9일 OCI ARM64 네이티브 환경에서 KORAIL Chromium 이미지 빌드와 외부 요청 없는 151개 fixture를 통과했습니다. 첫 전체 배포에서는 Chrome 사용자 네임스페이스 생성이 기본 seccomp에서 거부됐고, 공식 Playwright v1.55.0 seccomp 프로필 적용 뒤에는 `cap_drop: ALL`로 비워진 capability bounding set 때문에 sandbox의 안전한 빈 디렉터리 `chroot`가 다시 거부됐습니다. adapter에만 `SYS_CHROOT`를 되돌린 뒤 sandboxed Chrome, sidecar `/readyz`, migration·log-init과 11개 장기 서비스 health, 로컬 접속을 모두 확인했습니다.

운영 구성은 Playwright v1.55.0 seccomp 프로필과 `SYS_CHROOT` 하나를 KORAIL adapter에만 적용합니다. `pwuser` 비루트 실행, 읽기 전용 루트 파일시스템, `cap_drop: ALL`, `no-new-privileges`는 유지하며, Chrome을 `--no-sandbox`로 실행하거나 `seccomp=unconfined` 또는 `SYS_ADMIN`을 주지 않습니다. 이전 headless 서울→부산 조회 3회는 모두 HTTP 423이었고 `wait_result` 단계의 `marker_unauthorized_tool` 보호 신호를 확인했습니다. 같은 OCI·ARM64 이미지의 Pydoll GUI/non-headless 1회 조회가 열차 13개를 정상 판독한 뒤, 기본 배포를 원격 화면 listener가 없는 내부 Xvfb non-headless 모드로 바꿨습니다. 전체 프로필 재배포 후 실제 배포된 sidecar HTTP 경계에서도 같은 열차 13개와 좌석 상태를 정상 판독했습니다. 이는 검증된 실행 모드를 기본 배포와 일치시킨 결과이며 보호 우회를 보장하지 않습니다. 보호 신호가 나타난 실행은 cooldown 중 재시도하지 않습니다.

같은 날 커밋 `fe4b364`를 OCI Ubuntu 20.04 ARM64의 별도 경로에 clean clone하고, 운영 `.env`를 복제하되 Compose 프로젝트명·host 포트·origin과 빈 named volume을 격리했습니다. README의 `bash ./scripts/ops.sh experimental` 최초 설치는 exit 0으로 끝났고 migration·log-init, 11개 장기 서비스 health, 웹 200, 최초 관리자 등록 뒤 gate 잠금과 새 세션 로그인까지 통과했습니다. 실제 읽기 호출은 재시도 없이 KORAIL 서울→부산 13개, SRT 수서→부산 12개를 반환했습니다. 검증 뒤 clean 프로젝트는 `stop`으로 정지하고 4개 named volume은 증거로 보존했으며, 기존 운영 프로젝트가 계속 healthy임을 확인했습니다. 이 결과는 OCI ARM64 범위이며 네이티브 Ubuntu `linux/amd64`, 외부 알림과 백업 복원 검증을 대신하지 않습니다.

### 모니터링

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh monitoring` | `./scripts/ops.ps1 monitoring` |

Prometheus와 Grafana를 실행합니다. Grafana는 별도 관리자 비밀번호를 사용합니다.

### 내부 ntfy

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh ntfy` | `./scripts/ops.ps1 ntfy` |

기본 접근 정책은 `deny-all`입니다. 외부에 그대로 공개하지 마세요.

## 철도 계정

설정 화면에서 KORAIL과 SRT 계정을 각각 저장할 수 있습니다.

- 로그인 방식과 아이디를 선택합니다.
- 비밀번호는 로그인 확인 요청에만 사용합니다.
- 성공한 값만 암호화해 저장합니다.
- 화면에는 마스킹된 아이디와 확인 상태만 표시합니다.

인증이 만료되면 해당 운영사의 예매 시도를 중단하고 다시 확인하도록 안내합니다. 비밀번호와 쿠키는 로그에 남기지 않습니다.

### KORAIL 로그인 미확인 시 자동 복구

**설정 → 철도 계정**에서 확인합니다. `로그인 미확인`(`not_checked`)은 현재 로그인을 증명할 수 없다는 뜻입니다.
자동 복구를 시작하려고 다시 저장할 필요는 없습니다. `로그인 확인됨`은 현재 세션까지 확인한 상태이며,
`이전 로그인 성공`은 과거 기록입니다.
보호 정지 중에는 `로그인 확인 보류`, 다음 시도까지 대기 시간이 있으면 `재시도 대기`로 표시될 수 있습니다.
별도 알림은 보내지 않습니다. 로그인 정보 확인이 필요하면 기존 확인·저장 기능을 사용할 수 있습니다.

API 세션 관리자는 시작할 때와 이후 10초 주기로 세션을 확인합니다. 정상 운용 중에는 보호나 대기 제한이 없다면
상태 소실을 관측한 주기 또는 다음 주기에 한 번 복구를 시도합니다. 1~2분은 시도 개시 목표이며 성공 보장 시간이 아닙니다.

시작 직후 강등·정산이나 예산 선점 후 계정 확인 중에 일시적인 DB 오류가 발생하면 세션 관리자는 해당 주기를 마칩니다.
`Provider runtime startup prewarm failed` 경고에는 오류 세부 정보가 포함되지 않습니다. 이 경고만으로는 로그인 제출이나
거절 여부를 알 수 없습니다. API를 재시작하거나 계정 정보를 다시 저장하지 않아도 같은 관리자가 다음 10초 주기에
점검 상태, 보호 대기, 남은 예산 등 복구 조건을 다시 확인합니다.

1. `not_checked`여도 같은 자격증명 버전의 재사용 가능한 `READY`에 최근 공식 확인 근거가 있으면 제출 없이 복구합니다.
   근거는 600초 미만이어야 하며, 활성 keepalive 간격이 더 짧으면 그 간격 미만이어야 합니다.
2. 근거를 잃으면 `authenticated` 상태를 `not_checked`로 바꿉니다. keepalive가 켜져 있으면 `READY`여도 정기 확인 시각이나
   남은 재사용 기한을 기다리지 않습니다. 기존 세션의 공식 `loginCheck`가 로그아웃(`logged_out`)이거나 판독 불가이면
   같은 예열 요청 안에서 보호와 제출 간격이 허용할 때만 로그인합니다. 세션이 없는 경우도 같은 한도를 적용합니다.
3. 예산 선점 후 호출 직전에 활성 계정 행의 ID와 자격증명 버전을 다시 확인합니다. 그 사이에 연결을 삭제하거나
   자격증명을 교체했다면 호출하지 않고 미사용 예산을 반환합니다. 응답이나 `READY` 근거를 저장할 때도 잠근 행에서
   두 값이 모두 일치해야 합니다. 이전 연결이 뒤늦게 성공하더라도 새 계정의 보호 정지를 해제하거나 감시를 재개하지 않습니다.
   인증 성공을 저장해야 복구된 것으로 봅니다. 응답이 불확실하면 성공으로 표시하지 않습니다.
   다음 주기에 1번 조건을 만족하면 재제출 없이 반영합니다. 상태 조회 성공이나 예열 진입 로그만으로는 성공을 확정하지 않습니다.
   `Provider runtime prewarm completed`의 `outcome`에서 로그인 정보 확인 필요(`auth_required`), 보호 판정(`provider_blocked`),
   실패(`failed`)를 구분합니다. 응답을 잃었다고 해서 철도사가 로그인을 거절했다고 단정하지 않습니다.
   이 줄의 `submission_state`(`not_dispatched`/`dispatched`/`unknown`)로 같은 `authenticated` 결과라도
   자격증명 제출 없이 공식 확인으로 끝났는지, 실제 제출이 있었는지를 구분합니다. 사이드카의
   `KORAIL login prewarm completed` 줄도 `submission_dispatched=`를 싣고, 어댑터의
   `KORAIL login prewarm decision session_valid=<fresh_local_evidence|authenticated|logged_out|unavailable|local_evidence_missing> login_required=<true|false>`
   줄은 예열이 로컬 근거로 끝났는지, 공식 확인으로 끝났는지, 로그아웃·판독 불가·로컬 근거 소실로
   로그인이 필요한지를 기록합니다(`login_required=true`는 로그인이 필요했다는 표기이며 실제 제출 여부는
   `submission_dispatched`·`submission_state`로 판단합니다 — 제출 간격 연기 시에는 제출 없이도
   `login_required=true`가 남습니다). 마지막으로 성공한 예열(공식 확인 또는 로그인)이
   시작된 뒤 10초 이내의 중복 예열은 로컬 근거만으로 성공 처리해 `loginCheck`와 로그인 제출을 모두 생략합니다.
   단축 자체가 앵커를 갱신하지 않고, 세션 세대가 폐기되면 앵커도 함께 비워 새 세대는 첫 예열에서
   다시 공식 확인합니다. 10초가 지나면 다시 공식 확인합니다. 실패 시 백오프와 보호·제출 간격은 기존대로 적용됩니다.
   일시 오류는 원인별로 재시도 간격을 늘리고 보호 정지나 제출 여부가 불확실한 유휴 요청이 남으면 강제로 재시도하지 않습니다.

**두 한도를 모두 적용합니다.** 예약 감시 수요는 운영사별로 한 번 조회하며, 조회 실패 시 그 주기의 예열을 건너뜁니다.

- **자동 시도:** KORAIL 계정 행별 최근 24시간 최대 3회입니다. 수요 유무, 자격증명 버전 변경, 세션 복구와
  API 재시작에 관계없이 합산합니다. 제출할 수 있는 예열은 먼저 한 자리를 확보합니다. 실제로 시작하지 않은 요청,
  공통 대기·간격에 따른 보류, 미제출이 확인된 인증 성공은 반환합니다. 브라우저 기동 실패(`browser_launch`)는
  코레일에 도달하지 않은 로컬 실패이므로 반환하고, 그 외 실패(제출 전 실패 포함)·보호 판정·취소·응답 유실은
  차감합니다. 소진 시 가장 오래된 시도가 24시간을 넘길 때까지 예열을 보류하되 이미 확보한 인증 근거는 반영합니다.
  전용 프로필을 소유한 기동은 시작 전에 잔존 `Singleton*` 심링크를 정리하며, 기동 실패 로그에는 프로세스 생존과
  디버그 포트 응답 상태를 함께 남깁니다. 기동 전 정리는 `SingletonLock` 소유 프로세스 생존과 해당
  `--user-data-dir`를 사용하는 Chrome 프로세스를 확인해 미점유로 판정된 경우에만 하고, 점유 중이거나
  판정할 수 없으면 파일을 건드리지 않고 기존 경로로 기동합니다.
- **수요 없는 제출:** 계정 행과 자격증명 버전별로 로그인 근거가 사라진 뒤 다시 확인될 때까지(콜드 에피소드) 1회입니다.
  `READY` 확인에서 로그인으로 넘어가도 같은 한도입니다. 보호 정지 중에는 수요 없이 재시도하지 않습니다. 최근 수요 이력은 필요하지 않습니다.

Redis `rail-waitlist:korail:automatic-login:v1:{<프로바이더>:<계정 식별자>}`에 서버 시각 기준으로 시도를 기록합니다.
동시 실행을 막는 `:lease`는 300초 뒤 만료됩니다. `Provider runtime automatic login deferred`의 `budget_wait`는
진행 중인 요청 또는 한도 소진, `store_unavailable`은 선점 미확인(60초 보류)입니다. 기존 `prewarm_backoff`에 대기 시간을
표시합니다. `provider_cooldown`은 별도입니다. 한도가 남아도 공통 보호와 제출 간격(기본 1800초)을 먼저 지키며,
허용 시각이 지나면 다음 주기에 다시 판단합니다. 명시적 계정 확인과 예약 요청은 자동 시도 횟수에 포함하지 않습니다.

자동 예약 감시 또는 `auth_required` 인증 대기 감시를 실제로 확인한 주기에만 수요를 기록합니다.
복구·`not_checked`·정상 인증 감시 경로에서 기록하고, t_31836f42의 증거 기반 승격은 수요로 보지
않습니다. 내부 Redis에는 아래 두 마커를 보관합니다.

- 수요 관찰(24시간): `rail-waitlist:korail:idle-login-demand-observation:v2:<프로바이더>:<계정 식별자>:<버전>`
- 예산(만료 없음): `rail-waitlist:korail:idle-login-budget:v2:<프로바이더>:<계정 식별자>:<버전>`

사이드카 요청 전에 `SET NX`로 예산을 선점합니다. 선점 성공을 확인하지 못하면 요청하지 않습니다.
제출 후 화면 복귀 실패, 타임아웃·5xx·유효하지 않은 응답, 요청 중 취소처럼 제출했거나 제출을
확인할 수 없는 경우에는 마커를 유지합니다. 보호 판정(423 등), cooldown defer, 어댑터 비활성·입력
형식 오류 또는 기존 세션 재사용 등 미제출이 확인된 경우에만 해당 요청이 선점한 마커를 반환합니다. 반환 실패 시
재시도보다 중복 제출 방지를 우선합니다. 이미 `not_checked`인 상태에서 재시작하거나 24시간이 지나도
제출 여부가 불명인 유휴 마커는 유지됩니다.

유휴 로그인에 성공하면 인증 결과와 선점 ID를 같은 DB 트랜잭션에 기록합니다(`idempotency_records`의
`korail-idle-login-verified-owner`). 근거가 사라지면 계정 행을 `authenticated`에서 `not_checked`로 바꾸는
트랜잭션에서 그 ID를 정산 대기(`korail-idle-login-release-pending`)로 옮깁니다. `updated_at`과 마지막 인증 시각은
유지합니다. 강등 후 Redis 소유자 조회에 실패하거나 정산 기록 삭제를 커밋하기 전에 오류나 취소로 작업이 중단되면
재시작해도 대기 기록이 남습니다. 다음 수요 없는 복구 주기에 다시 정산하며, 소유자를 확인할 수 없는 동안에는
수요 없는 예열을 보류합니다(`Provider runtime idle login settlement pending provider=korail`).

정산 커밋 도중에 API 종료 요청이 들어오면 세션 관리자는 이미 시작한 정산이 끝날 때까지 기다립니다.
정산이 실패하더라도 새 조회나 로그인을 시작하지 않고 종료합니다. 커밋 실패로 대기 기록 삭제가 롤백되면
다음 관리자가 해당 기록을 다시 확인합니다.

해당 선점 ID의 대기 기록을 삭제하고 커밋한 관리자 한 곳만 Redis에서 같은 소유자의 마커를 한 번 해제합니다.
반환 결과가 불명확하면 반환을 반복하지 않습니다. 나중에 `READY`가 확인되더라도 그 근거만으로 어느 요청이 성공했는지
알 수 없습니다. 성공 기록이 없거나 소유자가 바뀐 마커는 해제하지 않습니다. 마커를 해제해도 일일 한도는 복원되지 않습니다.

`Provider runtime idle login admitted provider=korail credential_version=N provider_call_id=<32자 hex>`는
예산 선점 뒤 사이드카 요청 전에 남으며 비밀값은 포함하지 않습니다. 제출하지 않아 예산을 반환했다면
이후 선점 로그가 다시 남을 수 있으므로, 이 로그를 운영사 제출 횟수로 세지 않습니다. 연결 해제나
자격증명 변경 시 이전 마커는 자동 삭제하지 않습니다. 재연결한 계정은 새 행 식별자를 받으므로,
크리덴셜 버전이 1로 재사용돼도 이전 연결의 수요 이력이나 지출을 이어받지 않습니다.
API 재시작 시 Redis에 남은 마커를 그대로 사용합니다. Redis 데이터 유실이나 과거 백업 복원으로
마커 자체가 사라지는 상황까지 보장하지는 않습니다.

이 예외는 2026-12-06 17:36 재배포 뒤 수요가 없는 cold 상태에서 `not_checked`가 약 21분간 이어지다
수동 예열로 복구된 사건을 계기로 도입했습니다. 2026-12-08 재배포에서는 24시간 수요 관찰 마커가
만료된 뒤 같은 정체가 반복됐고, t_258a204a가 수요 조건을 완화하고 근거 소실 시 해제를 추가해
재구축 기회를 열었습니다. 현재는 위 두 한도 안에서만 시도합니다.

감시 크론(435a48e9c4ee, 매 60분)은 KORAIL 계정이 `last_auth_status='not_checked'`이고 마지막 행 갱신
(`updated_at`) 후 24시간을 초과했으며 예약·인증 대기 수요가 없으면 정체로 판정한다(t_99e1a451).
강등할 때는 `updated_at`을 바꾸지 않으므로 실제 상태 소실 시각은 로그에서 확인한다.
경고 종류는 유휴 예산 마커로 나눈다(t_881ea5e1). 마커가
부재하면 유휴 예산 미지출 정체(`STAGNANT <시간>` — 별도 일일 한도나 보호 대기가 남아 있을 수 있음),
남아 있으면 유휴 예산을 이미 선점한 정체(`STAGNANT-BUDGET-SPENT <시간>`)다. 마커가 있어도 같은 세대의 유효한
`READY` 근거는 재제출 없이 반영한다. 이 경고만으로 실제 제출이나 거부 여부를 판정하지 않는다.
24시간은 정체 감시 기준이지 유휴 마커 만료 시간이 아니다. 감시 크론은 읽기 전용이며 복구를 실행하지 않는다. 경고는 1줄 —
`⚠️ [정체] not_checked 정체 — 경과 <시간>h, 수요 0, 예산 마커 부재` — 계정 식별자와 로그 원문을
싣지 않는다(마스킹 규칙). 마커 잔존 정체(`STAGNANT-BUDGET-SPENT`)의 경고도 같은 마스킹 규칙으로
마커 잔존 상태를 드러낸다. 판정은 읽기 전용 스크립트 `scripts/check-provider-stagnation.sh`가 한다
(psql/redis-cli로 모은 값을 인자로 받고 쓰기는 하지 않으며, 출력은 `STAGNANT <시간>`,
`STAGNANT-BUDGET-SPENT <시간>` 또는 `OK`이고 예산 마커 인자는 0|1만 받는다) —
계약 회귀는 `scripts/test-check-provider-stagnation.sh`(`make verify-ops`)가 mock 런타임 상태로
고정한다. 기존 동결 재발 판정(15분 신선도)은 무손상으로 유지하고, 정체 경고(1줄)와 동결 재발

로그인 이상 즉시 감지(t_787986bb)는 위 정체 판정과 별개의 루프로 돈다: `scripts/login_anomaly_scan.py`가
운영 로그 마커(`login submission failure observation`, 세션 프로브·프리워밍 판정 토큰)를 매 5분 스캔해
윈도우+지속(기본 25분) 안에 나쁜 관측이 임계(제출 실패 2회 등)이상 쌓이고 복구 신호(`outcome=authenticated`)
없으면 발동한다(exit 10 → 조사 개시). 게이트 마커 3종(`login gate rejected`·`hold heartbeat`·
`deferred`, 기존 수집 범위 안)은 제4 신호 `GATE_HOLD_UNOBSERVED`(홀드 지속 기본 120분 —
`--gate-hold-alert-minutes`, 홀드 지속은 상태 파일 크로스 런 누적, 근거 90분 침묵 시
`STALE_CLOSED`)가 감시한다(t_e0f58607). 에피소드 쿨다운(기본 360분)으로 중복 알림을 막고, 출력에는
닫힌 토큰·횟수·시각만 싣는다(로그 원문·계정 식별자 없음). 무음 런에도 룰별 `SUMMARY` 줄(관측
건수·억제 사유·다음 발화 가능 창)이 남고, 워커 플레인 텍스트 등 비JSON 줄은 `malformed`가 아닌
`ignored_text`로 집계한다. 크론 래퍼(`railwait-login-anomaly-cron.sh`, 매 5분,
LLM 없음)는 평시 무음·감지 시 알림과 점검 담당 인계를 내보낸다. 기준안·마커 카탈로그는
`docs/LOGIN_ANOMALY_DETECTION.md`에 고정, 계약 테스트는 `apps/api/tests/test_login_anomaly_scan.py`다.
추가 규칙은 로그인 관찰 중단, 세대 없는 `cold` 장기화, `http_replay`의 `8003` 제한을 구분한다.
운영 반영 시 어댑터·워커뿐 아니라 API 로그도 수집하고 `SUMMARY` 7줄을 확인한다.
일일 점검에는 [전날 조회량과 제한 분포](LOGIN_ANOMALY_DETECTION.md#일일-점검-조회량과-제한-분포)를
함께 기록한다. 일반 스캔과 별도로 `--query-day`를 사용한다.
기존 24시간 정체 기준과 15분 동결 신선도 판정은 무손상으로 유지한다.
보고(3줄)가 모두 성립하면 둘 다 보고한다.

**보호 대기와 재시작 후 점검**

계정 저장이 HTTP 503으로 거부되면 `Retry-After`가 있는지 확인하고 API의 `reason`과 잔여 시간을 대조한다. 검색 어댑터도
자체 캐시를 읽기 전과 대기열을 통과한 뒤 공통 대기를 확인한다. 보호 응답 뒤에는 추가 제출이나 확인용 조회 없이 대기한다.

수동 저장은 `required`이므로 자동 제출의 최소 간격을 적용하지 않지만, 공통 보호 대기는 적용한다.
`login_response` 단계에서 요청 근거 없이 끝난 검증은 `Retry-After` 없이 `503`을 반환할 수 있다.
제출 시각이 기록됐거나 이 헤더가 없다고 해서 즉시 재시도해도 된다는 뜻은 아니다. 다음에 허용된 인증 절차에서
전용 프로필의 복원 확인으로 공식 세션이 유효하다고 판정하면 폼을 다시 제출하지 않는다.

예매 진행 중 재인증이 보류되면 기존 진행 단계와 시각을 보존하고 세션을 폐기한다. 좌석 선택 후 예매 요청 전이라면 해당 시도를
실패로 종료한다. 이미 예매를 요청했거나 클릭 전달 여부가 불명확하면 결과를 `UNKNOWN`으로 유지한다. 어느 경우에도 같은 시도를 반복하지 않는다.

`provider_cooldown.py`에서 보호 판정은 기본 대기 하한을 6시간, 12시간, 24시간 순으로 늘린다. 같은 인스턴스에서 직전과
동일한 `provider_call_id`가 있는 판정을 다시 게시하면 단계를 올리지 않는다. 서로 다른 호출이나 ID가 없는 판정은 이 중복
검사에서 제외된다. 여러 프로세스에 걸쳐 모든 중복을 제거하는 방식은 아니다.

Redis의 단계 키는 상한에 도달한 뒤에도 상승 연산을 할 때마다 보존 기한을 7일로 갱신한다. 공식 인증 성공을 기록하면 초기화를 시도하지만,
일반 조회 성공이나 대기 만료는 단계를 초기화하지 않는다. 인증 성공 역시 현재의 보호 대기를 단축하지 않는다. 단계 저장에 실패하면 프로세스 내부
단계로 대기하며, 공통 승인 상태를 읽을 수 없으면 요청을 보류한다.

공통 대기의 `expires_at_ms`와 키 보존 시간은 다르다. API도 예열을 미룰 때 받은 잔여 시간으로 별도의 대기 기한을 계산한다.
어댑터를 재시작하거나 공통 대기 시각이 바뀌어도 API에 이 기한이 남을 수 있다. `/v1/session-state`는 내부 상태 확인이지 공식
로그인이나 조회가 아니다. 기존 예열 경로가 대기와 보호 정지, 수요와 유휴 로그인 예산을 확인하도록 두고 재시작을 이유로 추가 로그인을 강제하지
않는다. 수동 조치가 있었다면 그 시각 이후의 계정 저장, 자동 예열, 실제 조회를 구분해 기록한다.

코레일 서버는 로컬 재사용 기한(최대 7200초)보다 먼저 유휴 로그인 세션을 만료시킵니다. 11월 2일 재시작 직후
약 1시간 반 미사용 세션의 `loginCheck`가 `outcome=logged_out`이었고, 밤사이 약 110분 주기 갱신 6회도 모두
실제 로그인 제출로 끝났습니다. 그래서 API 세션 관리자는 `KORAIL_SESSION_KEEPALIVE_SECONDS`(기본 300초,
0 또는 300~3600, 0이면 끔) 기준으로 공식 `loginCheck`를 실행할 수 있습니다. 백그라운드 수요는 자동 예약
(`RESERVE_ONCE_BEFORE_PAYMENT`) 감시가 `scheduled`·`watching`·`official_waitlist`·`seat_found`·`cooldown`에
있을 때, 또는 정책과 무관하게 `auth_required` 상태로 인증 복구를 기다리는 감시가 있을 때만 인정합니다. 인증 대기 중인
감시를 포함해야 세션 복구와 알림 감시 재개가 멈추지 않습니다. 건강한 알림 전용 감시나 대기 감시만 있는 설치에서는
수요가 0입니다. 유휴 세션 확인과 근거 소실 시 복구에는 위의 두 한도를 적용합니다. API 로그의
`Provider runtime session keepalive due provider=korail last_verified_age_seconds=N demand=...`(확인이 실제로
시작될 때만 기록 — 백오프로 건너뛰는 주기는 기록하지 않으며, `demand=False`는 수요 없이 도는 유휴 확인)와 adapter
로그의
`KORAIL login session probe completed outcome=...`로 확인합니다(여기서 api 로그의 `keepalive due`는
`docker logs`가 아니라 파일 로그 `/logs/api/current.log*`에 기록된다 — 채증 방법은 [로그와 상태 확인](#로그와-상태-확인)).
기본값 300초는 레츠코레일 로그인 안내의
"10분 동안 입력이 없으면 로그아웃"보다 짧게 잡은 값입니다. 현재 예매 화면 번들에는 클라이언트 쪽 자동 로그아웃
타이머가 없어 만료는 서버 쪽으로 봅니다. 세션 쿠키를 실은 `loginCheck`가 유휴 시간을 초기화한다는 점은 11월 2일
1.2.19 배포 뒤 확인했습니다. 18:27:35 로그인 뒤 확인 요청만으로 18:33~19:12에 8회 연속 `authenticated`였고 로그인
제출은 없었습니다. 확인 간격이 길면 정기 확인 전에 근거가 만료되어 위의 재확인 절차가 먼저 실행될 수 있습니다.
300초에서도 `outcome=logged_out`이 반복되면 `loginCheck`가 세션을 연장하지 않는다는 뜻이므로
값을 0으로 꺼 기존 갱신 주기로 되돌리고 원인을 확인합니다. 확인 요청은 세션당 시간당 약 12회(기본값)이며 로그인
제출이 아니므로 `macro_err1` 간격 판정과는 별개로 봅니다(운영 미검증).

갱신 임계값은 KORAIL과 SRT가 다릅니다. KORAIL은 재사용 기한이 `last_verified_at` 기준이고 예열이 성공할 때마다
그 시각이 갱신되므로 남은 시간과 마지막 검증 경과로 재사용 창을 정확히 계산할 수 있습니다. 그 창의 25%를 쓰되
최소 120초, 최대 600초, 창의 절반 이내로 제한하므로 기본 1800초 설정에서는 만료 450초 전부터 갱신합니다.
상한인 7200초로 올리면 만료 600초 전부터 갱신하므로 keepalive 로그인 간격은 약 110분이 됩니다. 상한을
7200초로 둔 근거는 2026년 11월 1일 adapter 로그 실측으로, 약 23분 주기 재로그인은 10회 중 5회가 `macro_err1`로
차단됐고 2시간 이상 간격의 로그인 제출은 4회 모두 통과했으며 조회량과는 관련이 없었습니다. 한 번
실패해도 만료 전에 다시 시도할 수 있습니다. SRT는 재사용 기한이 `last_used_at` 기준이고 재사용 예열이
`last_verified_at`을 갱신하지 않아 같은 계산이 계속 커지므로, 기존 120초 고정 창을 그대로 씁니다. 이는 SRT에서
매 주기 로그인이 반복되는 것을 막기 위한 의도적인 차이입니다.

이 시각은 예열·재로그인 성공뿐 아니라 공식 목록 페이지 읽기 성공으로도 갱신됩니다. 결제보류 재확인 등에서
예약 목록·발권 목록의 exact 경로 읽기가 완결 판독으로 성공하면 같은 세대의 `last_verified_at`이 갱신되고,
상세 경로만 읽거나 불확실 판정·인증 필요·보호 응답이면 갱신하지 않습니다. 목록 읽기는 조회 예산
(`searches_started`)를 늘리지 않습니다.
KORAIL `loginCheck`는 정상 JSON을 `text/html`로 반환하기도 합니다. v1.2.7부터 `application/json`과
`text/html`의 JSON 본문·필드를 검증하고, 공식 `SUCC`와 비어 있는 `h_msg_cd`에서만 성공으로 처리합니다.
명확한 403·429는 보호·호출 제한으로 처리하고, HTML 오류·파싱 실패·잘못된 응답 구조는 보호라고
단정하지 않지만 keepalive 성공으로도 인정하지 않습니다. 이 수정은 새 로그인 POST의 HTTP 500을
해결했다는 근거가 아니므로 실제 로그인·조회 결과를 각각 확인해야 합니다.
prewarm·재사용 세션 프로브는 페이지 내 fetch 대신 검색 페이지 네비게이션 중 사이트 자체
`loginCheck` XHR을 Network 도메인으로 캡처하므로 `Runtime.evaluate`를 보내지 않습니다. 캡처가
누락·타임아웃·캐시 적중이면 판독 불가로 닫으며, 헤더 양성이 프로브 결과를 양성으로 승격하지
않습니다. 네비게이션 중 `loginCheck` 실제 발행 보장은 목 CDP 하네스로만 검증했고 라이브 실측은
별도 승인 후 수행합니다.
자격증명을 제출한 새 로그인 흐름에서만 제한된 시간 동안 실제 로그아웃 버튼 DOM을 추가로 확인합니다.

예약 actor는 재사용 중인 인증 session이라도 객실 등급 control을 누르기 직전에 공식 인증 probe를 다시
실행합니다. 로그아웃이 확인되면 기존 session을 닫고 새 로그인을 한 번만 수행합니다. probe가 불명확하면
예매 control을 누르지 않고 session을 폐기합니다. 객실 등급 또는 예매 click 뒤 결과가 불명확해진 경우에는
비공개 상관 근거를 제한적으로 보존한 뒤 해당 session을 폐기하며, 같은 session으로 새 예약을 시작하지
않습니다. 이후 확인은 새로 검증한 session의 bounded read-only reconciliation으로만 진행합니다.

로그인 진입과 제출은 사람 동작에 맞게 지연합니다. 자격증명을 제출하는 로그인은 로그인 URL로 바로 가지 않고 먼저 코레일 메인 페이지를 연 뒤 8~20초 머무른 다음 로그인 화면으로 이동합니다. 아이디·비밀번호 입력을 마친 뒤에도 로그인 버튼을 누르기 전에 10~40초를 무작위로 기다립니다(t_1b26de04 감사에서 확인된 매크로 신호 제거). 두 대기 모두 실제 대기이므로 로그인 첫 제출까지 종전보다 수십 초 늦어질 수 있지만, 코레일에 가는 요청은 진입 페이지 로드 1회만 늘고 로그인 시도·조회 횟수는 바뀌지 않습니다. 대기 구간은 어댑터 로그의 로그인 단계 타임스탬프 간격으로 확인할 수 있습니다.

같은 KORAIL 계정을 로컬과 운영 서버처럼 둘 이상의 활성 배포에서 동시에 사용하지 마세요. 한쪽의 새 로그인이
다른 쪽에서 진행 중인 session을 무효화할 수 있습니다. 환경을 바꿔 시험해야 한다면 먼저 기존 환경의 scheduler를
정지하고 active·reserved·scheduled 작업과 rail queue가 모두 비었는지 확인합니다. 이어 API의 provider session
manager, provider worker와 sidecar를 포함해 해당 환경의 provider I/O 가능 서비스를 모두 정지한 뒤 다른 환경에서
로그인합니다. 개인 로컬 환경이라면 volume을 보존한 채 해당 Compose profile 전체를 정지하는 것이 가장 단순한
경계입니다. 이는 2026년 8월 16일 장애의 가능한 촉발 요인이지만 당시 원인으로 확정된 것은 아닙니다.

예열 실패에 따른 대기는 다음과 같이 나뉩니다.

- **API 세션 관리자:** 실제 BACKGROUND 로그인 제출이 관측되고 보호 판정이 반환된 경우에만 2시간 → 6시간 →
  12시간(상한)으로 대기를 늘립니다. 제출 근거가 없는 보호 판정은 단계를 올리지 않으며, 처음 발생하면 기존
  30분 → 1시간 → 2시간 정책을 따릅니다. 공식 인증 성공으로 단계를 초기화합니다. 자격증명 거부는 기존대로
  60~900초 및 동일 revision 최대 5회, 로컬 실패는 5~60초를 적용합니다.
- **사이드카 `ProviderCooldown`:** 공통 보호 쿨다운과 마지막 제출 이후의 BACKGROUND 제출 간격 하한을 소유합니다.
  조회/replay 단계의 제한 판정은 이 공통 홀드를 열지 않고 프로세스 로컬 조회 쿨다운으로만 처리한다(12-19
  개정, t_3d9c9b56 — 공유 승격은 로그인 제출 실패·로그인 시도 중 보호 신호·장애 홀드가 전담). 그 조회
  쿨다운은 12-23부터 연속 거부 시 base×(1,2,5,10) 램프로 점진 확장되고 성공 관측에 리셋된다(t_935016a2 —
  '보호 표면' 단락의 램프 계약).
  `KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS`(기본 1800초, 0~7200, 0이면 끔)는 그대로입니다. 제출 시각은
  Redis에 계정 정보 없이 보존됩니다. 사이드카의 `provider_access_restricted`와 `Retry-After`는 해당 요청에 대한
  하한이며 관리자 계단을 뜻하지 않습니다. 관리자는 사이드카에서 받은 대기와 자체 대기 중 더 늦은 시각을 적용합니다.
  상태 API의 `next_login_attempt_seconds`는 세션 관리자가 파악한 대기 시간 중 가장 긴 값입니다. 대기 중이 아니면
  `null`입니다. 보호 정지 중에는 세션 수요가 없으면 이 시간이 지나도 자동 로그인하지 않습니다. REQUIRED는
  제출 간격 하한의 예외이지만 사이드카의 공통 보호는 그대로 적용됩니다.
- **재시작:** DB의 계정 revision에 묶인 보호 정지를 복원합니다. KORAIL은 2시간부터 다시 기다립니다. 누적 단계와
  이전 마감 시각은 메모리에만 있어 복원하지 않습니다. 보호 정지는 좌석 관측에도 적용되며, 같은 세대의 공식 인증
  성공으로 해제됩니다. 재시작을 재시도 수단으로 사용하지 마세요.

어댑터 로그에는 `Provider runtime prewarm completed outcome=authenticated`가 남지만, 이 기록 하나가 실제 철도사 계정의
장시간 유지나 sidecar 재시작 뒤 재예열까지 보장하지는 않습니다. 두 항목은 운영 환경에서 별도로 확인해야 합니다.

KORAIL 세션이 만료되었거나 최근 공식 확인 근거가 없으면 관리 루프는 저장 상태를 `not_checked`로 표시합니다.
마지막 성공 시각과 보호 revision은 유지합니다. 현재 확인 근거는 로컬에서 재사용 가능한 같은 세대의 `READY` 상태와
600초 미만(keepalive가 켜져 있다면 설정 간격과 600초 중 더 짧은 값)의 공식 확인입니다. 로컬 재사용 기한이 남아도
마지막 공식 확인이 오래되면 상태 API와 설정 화면에 세션 재확인이 필요하다고 표시될 수 있습니다.

설정 화면이 해당 철도사의 상태를 읽었고 보호 정지나 보호 해제 미확인 상태가 아니면 `서버 로그인`에 다음 정보를 표시합니다.

- `최근 로그인 확인:`은 서버가 보고한 계정 세대가 현재 활성 계정과 같을 때만 표시합니다.
- 같은 세대의 `READY` 세션을 로컬에서 재사용할 수 있고 남은 시간이 양수이면 `서버 로그인 유지 시간: 약 4분 남음`처럼
  표시합니다. 남은 시간은 분·시간·일 단위로 반올림하며, 1분 미만이면 1분 이내로 안내합니다. `prewarm_outcome`이
  `not_checked`이면 `재사용 가능` 대신 `세션 재확인 필요`를 표시하되 남은 시간은 숨기지 않습니다.
- 남은 시간이 0초이면 `서버 로그인 유지 시간: 종료됨`으로 표시합니다. 단, 서버가 계정 세대를 보냈다면 현재 활성 계정의
  세대와 일치해야 합니다. 세대가 맞지 않거나 남은 시간을 모르면 `서버 로그인 유지 시간: 확인 불가`로 표시합니다.
  시간이 남아 있어도 로컬 재사용 조건을 충족하지 못하면 마찬가지입니다. 이 표시만으로 로그인이 없다고 판단하지 마세요.
- `자동 로그인 대기: 약 5분 남음`은 현재 로그인 유지 시간과 함께 표시될 수 있습니다. 자동 로그인 대기만으로는
  현재 세션의 재사용 여부나 보호 해제를 판단할 수 없습니다.

실제 철도사에서의 로그인 빈도와 보호 해제는 이 변경에서 검증하지 않았습니다.

공식 확인에는 예열·재로그인 성공과 공식 목록 페이지 읽기 성공이 모두 포함됩니다. 예약 목록·발권 목록의 exact 경로 확인이 성공하면 `last_verified_at`을 갱신하고, 상세 경로만 읽거나 불확실·인증 필요·보호 응답이면 갱신하지 않습니다.

저장 상태 판정의 단일 정본은 DB의 `last_auth_status`이고 어댑터 세션 근거는 그 정본을 맞추는 재료다. 2026-12부터
감시 수요가 없어도 근거가 유효하면 승격한다: 어댑터가 부팅 예열이나 자체 재로그인으로 같은 세대의 인증에 성공해
`READY` 근거가 서 있으면, 주기 유지 작업이 로그인 제출이나 복구 예산을 쓰지 않고 저장 상태를 `not_checked`에서
`authenticated`로 올린다. 이는 어댑터가 이미 증명한 성공을 DB에 기록만 하는 것으로, watch 0건인 사이에 백그라운드
재로그인이 성공해도 화면·점검이 "미확인"으로 오보되지 않는 이유다. 서버가 거부한 상태(`auth_required`,
`provider_blocked`)는 수요 게이트를 그대로 지키고, 근거가 사라지면 이전처럼 수요 없이도 `not_checked`로
fail-closed 복귀한다. DB만 읽는 점검은 별도의 어댑터 조회 없이 이 승격 이후 상태를 본다.

강등이 근거를 소진해 그 승격 근거가 영원히 사라지는 치킨-앤-에그는 t_47c29c90(2026-12-03 사고 후속)으로
끊겼다: 저장 상태가 근거 만료로 `not_checked`에 강등돼도, 같은 세대의 재사용 가능 `READY` 세션에 대해
keepalive 확인 간격이 도래하면 수요나 기존 근거 없이 재확인 진입이 열리고 성공 시 `authenticated`가
복원된다(실패 시 기존 백오프 그대로 유지, 보호 정지 중과 서버 거부 상태는 수요 대기 유지). 강등 시점·
재시도·복원을 각각 `Provider runtime session evidence expired ...`(강등), `... keepalive due ... demand=...`
(실제 시도), `Provider runtime session recovered ... stored_status=...`(복원) 세 로그로 남겨, 한동안 로그가
없어 사고 시각을 특정할 수 없던 12-03 사례처럼 무음으로 고착되지 않는다. 세 로그는 운영사와 경과 시간만
담고 비밀값·쿠키·토큰을 싣지 않는다. 세 로그는 api 파일 로그 `/logs/api/current.log*`에만 기록되고
`docker logs` stdout에는 나오지 않는다(2026-12-04 실측: api 파일 로그에 `keepalive due` 1709건,
`evidence expired` 212건, `recovered` 7건, 같은 기간 stdout grep 0건). `docker logs` grep 0건을 "갭 재발"로
오인하지 말고 `docker exec <api 컨테이너> sh -c 'grep -h "session keepalive due" /logs/*/current.log*'`로
채증한다(채증 방법 상세는 [로그와 상태 확인](#로그와-상태-확인)).

어드미션 게이트도 같은 방식으로 무음을 없앴다(t_8754df0e, 옵션 A — 정책·부하 무변경). 2026-12-04
13:26:44 시도는 provider 쿨다운 게이트가 예열을 defer한 사실이 로그도 상태도 없이 삼켜져, Redis 홀드가
만료된 뒤에도 왜 재개되지 않는지 외부에서 구별할 수 없었다. 이제 defer될 때마다 api 로그에
`Provider runtime login gate deferred provider=korail gate=provider_cooldown reason=<provider_unavailable|
provider_access_restricted|cooldown_store_unavailable> retry_after_seconds=N provider_call_id=<32자 hex>`
1줄이 남고, 같은 홀드가 유지되는 동안 예열이 발송 전에 거부될 때는
`Provider runtime login gate rejected provider=... gate=<provider_cooldown|prewarm_backoff|
prewarm_in_flight> reason=... remaining_seconds=N`이 상태 전환당 정확히 1회 남는다(같은 마감 시각에 대한
반복 틱은 침묵하고, 홀드가 연장·교체되면 새 전환으로 다시 1회). 같은 홀드가 1시간 넘게 잔류하면
`Provider runtime login gate hold heartbeat provider=... gate=... reason=... remaining_seconds=N`가
시간당 1회 "아직 차단 중"과 갱신된 잔여 시간을 남긴다(t_f6bce164 — 관측 전용, 판정·부하 무변경).
keepalive due 라인과 defer 라인은 같은 `provider_call_id`를 나눠 가져 차단된 시도를 추적할 수 있다.
관리자 전용 `GET /api/v1/provider-runtime-status` 응답에는 계정별 `login_gate` 필드가 추가됐다: 지금 재시도를 막는
게이트 이름(`provider_cooldown`·`prewarm_backoff`·`prewarm_in_flight`), 사유 토큰, 재시도 허용까지 남은
초수(API 프로세스 기준), 차단된 시도의 `provider_call_id`(쿨다운 게이트만)를 담고 게이트가 열리면
`null`이다 — 어댑터 조회가 죽은 경우에도 이 필드는 유지된다. maintain 루프는 첫 틱과 그 뒤 1시간 주기로
`Provider runtime maintenance heartbeat ticks=N interval_seconds=... keepalive_seconds=...
prewarm_completed=...`를 남겨, 10초 주기 session-state GET이 루프 생존의 증거가 아님을 대체한다. 이
추가들은 제공자 요청을 하나도 늘리지 않고 판정 기준도 바꾸지 않으며, 게이트 이름·닫힌 사유 토큰·정수와
UUID 형식 식별자만 싣고 비밀값 원문·쿠키는 싣지 않는다.

자동 요청의 중단 기준은 [안전 원칙](POLICY_AND_SAFETY.md#자동화와-보호-조치)을 따릅니다. 입력 설정과
진단 여부에 관계없이 보호 응답이 오면 요청을 중단하고 정해진 대기 시간(cooldown)을 지킵니다. 다시 확인할
필요가 있으면 공식 앱이나 홈페이지를 이용하세요.

보호 정지가 유효한 동안 예약 경로도 같은 정지 기록으로 게이트됩니다. 정지 기록은 두 커밋 계약이다:
세션 관리 루프가 보호 판정을 받으면 먼저 그 revision의 선행 울음표(`protection_halt_pending_*`)를
커밋해서 정지 쌍(`protection_halt_*`) 커밋이 실패·지연되는 창에도 모든 프로세스의 생성·claim 게이트를
DB만으로 닫고, 쌍 커밋이 같은 문장에서 울음표 지움을 지운다. 쓰기 실패는 정상 무정지로 읽지 않고
복구 틱이 수요·추가 어댑터 호출 없이 확정까지 재시도하며, 새 인증 쓰기가 revision을 회전시키면
울음표도 쌍처럼 저절로 만료된다. 생성 쿼리는 제출과 달리 계정 잠금이 없는 읽기 시점 판정이라
이미 통과한 생성 요청을 소급 취소하지 않는다. 어댑터의 보호 응답 거부는 이 게이트 뒤에 남는
이중 안전(second line of defense)이다: 클레임이 울음표 가시화 전에 슬쩍 통과한 드문 경합에서도
운영사가 보호 응답을 반환하면 예매는 성공하지 않는다. 새 예약 생성은 409(운영사
보호 충돌, `provider_protection_conflict`/`protection_halted`)로 거부되어 대기가 등록되지 않으며,
이미 예약을 앞둔 대기는 운영사 어댑터를 dispatch하지 않고 인증 재확인 대기
(`reason=provider_protection_halted_before_reservation`)로 멈춥니다. 거부된 생성은 대기 기록을
남기지 않으므로 보호 해제 뒤 같은 요청을 다시 보낼 수 있고, 대기된 예약은 검증된 재로그인 뒤 다른
인증 대기 사유와 동일하게 인증 복구로 자동 재개되므로 수동 재등록이 필요하지 않습니다.

1.5.4에서는 설정의 `상주 세션`에 보호 대기를 안내했습니다. 새 대기 등록 요청을 검사하는 웹 가드와 서버의
409 거부는 1.5.5에 포함됐습니다. 1.5.5의 계정 카드 상단은 보호 대기와 로그인 확인 보류를 배지 하나로
표시했습니다. `060b6f9`의 설정 화면은 서버가 보호 정지를 보고하면 연결된 계정의 카드 상단에 `로그인 확인 보류`,
아래 `서버 로그인`에 `운영사 보호 대기`를 표시합니다. 이때는 유지 시간이나 대기 사유 대신 좌석 확인을 멈췄다는 안내와
함께 `자동 로그인 대기: 약 5분 남음`처럼 남은 대기 시간을 보여 줍니다. 남은 대기 시간이 없으면
`자동 로그인은 필요한 경우에만 시도합니다.`라고 안내합니다.

새 대기 화면은 보호 정지를 저장된 인증 이력보다 우선해 자동 예매를 막습니다. 화면을 열 때와 열린 동안 서버 상태를
다시 읽어 보호 시작과 해제 상태를 선택지와 등록 요청에 반영합니다. 탭을 숨기면 조회를 멈추고, 돌아오면 즉시 확인합니다.
보호를 관측한 뒤 조회에 실패하면 마지막 보호 상태를 유지합니다. 서버가 현재 계정 세대의 신선한 공식
세션을 확인해 정지를 해제한 경우에만 보호 해제를 인정합니다. 서버는 위 예약 경로에서 설명한 정지 기록으로 보호 중
예약 요청을 막습니다(t_0f1b1e08). 자동 재로그인은 세션 수요(적격 watch)가 있을 때만 재개합니다. 수요가 없으면 설정의
철도 계정에서 직접 로그인을 확인해야 합니다.

보호 응답 기록의 권한 우선순위는 한 방향으로 고정돼 있다. 정지 쌍과 저장 상태 `provider_blocked` 강등을
DB에 쓰는 경로는 서버의 세션 관리 루프뿐이며(`provider_account_management/runtime.py`가 판정 처리에서
`record_provider_protection_halt`를 호출), 어댑터와 사이드카는 보호 응답·세션 상태라는 판정 근거를 공급하고
자체 cooldown 제한만 별도 소유한다. 웹 화면과 API 클라이언트는 `/api/v1/provider-runtime-status`와 계정
상태를 읽어 판정자로 반응할 뿐 정지 기록을 쓰지 않는다. 그래서 같은 보호 응답을 웹 판정(t_630068c3)과
서버 게이트(t_0f1b1e08)가 동시에 관측해도 기록 경로는 경합하지 않는다. 화면의 `운영사 보호 대기` 표시와
새 대기 등록 가드는 반응형 판단이고, 예약 차단과 재로그인까지의 대기는 서버의 정지 기록을 근거로 한다.

## 알림 채널

지원하는 채널:

- Web Push
- Telegram
- Discord
- HTTPS Webhook

Web Push를 사용하려면 같은 실행에서 만든 VAPID private/public key 쌍과 실제 연락 가능한 subject를 설정해야 합니다. public key가 비어 있거나 잘못되면 기기 연결이 실패하고, private key가 비어 있거나 잘못됐거나 두 키가 같은 쌍이 아니면 실제 발송이 실패합니다. 생성과 `.env` 입력 방법은 [시작하기](GETTING_STARTED.md#web-push를-사용할-때선택)를 따릅니다.

VAPID 키 쌍은 일반 배포나 앱 업데이트 때 회전하지 않습니다. 불가피하게 교체하면 연결했던 모든 브라우저와 설치형 PWA에서 OS 알림을 껐다가 다시 켜 새 public key로 재구독하고, 기기별 시험 전송을 확인합니다. localhost가 아닌 다른 기기에서는 HTTPS 주소로 접속해야 Web Push를 연결할 수 있습니다.

**시크릿 재생성(재설치·복구·회전) 시 주의사항:** 시크릿이 재생성되면 이전의 모든 Web Push 구독이 무효화되므로, 모든 기기에서 재구독이 필수입니다. 증상은 `webpush_vapid_auth_failed` 로그의 반복(404 오류와 구분)으로 나타나며, 조치는 대시보드 재연결 및 자동 정리 기준(연속 10회 실패 시 자동 비활성화)을 확인하십시오.

채널을 저장한 뒤 설정 화면의 테스트 전송을 사용하세요. 설정 화면의 성공은 요청이 접수됐다는 뜻이며, 실제 기기나 외부 서비스에서 수신했는지는 직접 확인해야 합니다.

Discord 채널 설정의 선택값 `mention_user_id`에는 Discord 사용자 ID(17~20자리 ASCII 숫자, uint64 최대값 `18446744073709551615` 이하)를 넣습니다. 설정하면 웹훅으로 보내는 알림 앞에 `<@사용자 ID>` 멘션이 붙고 `allowed_mentions`가 그 한 사용자로 제한되어, 저장된 설정이 멘션을 `@everyone`이나 다른 사용자로 확장하지 못합니다. 형식이 잘못된 값은 저장할 때 거부되고, 이미 저장된 잘못된 값은 전달 실패 대신 평문 메시지로 강등됩니다. 설정하지 않으면 전송 형식은 이전과 같습니다. 웹훅 POST는 `wait=true`로 보내고 응답의 저장된 메시지 ID로 저장을 확인하며, 확인되지 않으면 전달 실패로 기록되어 시간 민감 상태의 다른 채널 폴백이 커버합니다.

현재 웹 설정의 Discord 채널 편집기는 `mention_user_id`를 지원하지 않습니다. 편집기에서 저장하면
`config` 전체가 교체되어 API에서 지정한 멘션 대상이 사라집니다.

멘션을 설정하려면 관리자 인증으로 `GET /api/v1/notifications/channels`에서 Discord 채널 ID를 확인한 뒤,
`PATCH /api/v1/notifications/channels/{channel_id}`에 웹훅 `url`과 문자열 `mention_user_id`를 포함한
전체 `config`를 보냅니다. 조회 응답에는 `config`가 없으므로 안전하게 보관해 둔 웹훅 URL을 사용하고,
URL을 로그나 공유 문서에 남기지 않습니다. 웹훅 URL 등 채널 설정을 바꿀 때도 편집기 대신 API로
전체 `config`를 보내고 그 안에 `mention_user_id`를 포함해야 멘션이 유지됩니다. 이름이나 활성화 여부만
바꿀 때는 `config`를 보내지 않으면 기존 멘션이 유지됩니다.

시간이 중요한 상태(공식 예약대기(`official_waitlist`), 좌석 발견, 예매 진행, 결제 필요, 인증 필요)의 알림은 채널 전달이 실패하면 전달 워커가 같은 전이의 멱등 사본을 아직 대기·전송 사본이 없는 다른 활성 채널에 즉시 큐잉합니다. 사본은 페이로드에 `delivery_fallback`으로 표시되고, 사본 자신의 전달 실패는 다른 채널로 다시 전파하지 않습니다. 원본이 아직 백오프 중이면 중복 사본 대신 원본을 지금 전달 시각으로 재스케줄하고, 즉시 전달 가능한 원본이 있으면 사본을 큐잉하지 않습니다. 다른 워커가 같은 폴백을 먼저 넣었으면 세이브포인트로 배치 세션을 보존하고 경합 로그는 id만 남깁니다. 배치 안의 채널 전송은 서로 독립적으로 진행되어 한 채널의 지연이 다른 채널을 막지 않습니다. 실패 사유는 outbox `last_error`에 잘린 형태로만 기록하며 공급자 응답, URL, 메시지 본문은 저장하지 않습니다. 다른 상태와 시험 알림은 폴백을 일으키지 않고, 예매·결제 동작은 바뀌지 않습니다.

채널이 켜져 있는데 Web Push 발송만 계속 실패하면 화면에서 눈에 띄지 않습니다. `webpush_vapid_auth_failed` 분류는 push 서비스가 반환한 HTTP 401/403에서 나오며, 만료 구독(404/410 → `webpush_subscription_expired`)과 달리 영구 실패로 보지 않아 채널을 살린 채 이벤트마다 재시도하지만, 연속 10회 실패하면 자동으로 비활성화합니다(아래 자동 정리 기준 참조). 만료 구독은 그 채널만 자동으로 비활성화되지만, 구독 생성 시 등록된 VAPID 공개키와 서버의 현재 키가 다른 구독은 재시도로 회복되지 않으므로 해당 기기 브라우저에서 OS 알림을 껐다가 다시 켜 재구독해야 합니다. `scripts/ops-notification-channel-health.sh`는 DB에서 채널별 최근 24시간 발송 실패 건수와 마지막 오류 분류·시각(KST)을 읽기 전용으로 나열하고, 활성 채널에서 누적 실패가 50건을 넘거나 재시도로 회복되지 않는 오류 분류가 5건 이상 반복되면 WARN으로 표시합니다. 임계값과 창은 `NOTIFY_FAIL_WARN_COUNT`, `NOTIFY_PERSIST_WARN_COUNT`, `NOTIFY_FAIL_WINDOW_HOURS`로 바꿀 수 있습니다.

실제 상태 알림은 노선만 보내지 않고, 전이를 만든 후보를 정확히 연결할 수 있을 때 운영사·열차번호·날짜·실제 출도착 시각·좌석 등급과 예매 흐름을 함께 보냅니다. 결제보류 종료 알림은 공식 확인에 사용한 결제기한과 감시 복귀 여부를 유지합니다. Webhook은 같은 정보를 구조화된 필드로 받고, Telegram·Discord·Web Push는 사람이 읽을 수 있는 같은 한글 요약을 사용합니다. 오래된 데이터처럼 후보를 정확히 연결할 근거가 없으면 임의 열차를 고르지 않고 노선과 상태만 표시합니다.

Web Push는 Chrome·Edge·설치된 모바일 PWA마다 별도의 구독으로 연결합니다. 연결되지 않은 기기에서는 인증 뒤 모든 화면에 비차단 `OS 알림 켜기` 행동을 표시합니다. 사용자가 이 버튼을 누르면 설정 화면을 거치지 않고 브라우저 권한 요청, 서비스 워커 준비, 구독과 서버 채널 저장을 순서대로 진행합니다. 브라우저가 권한과 새 Push 구독에 직접 사용자 행동을 요구하므로 페이지 load effect에서 승인창을 강제로 열지 않습니다. 권한이 차단된 경우에는 코드로 반복 요청하지 않고 사이트 권한 변경을 안내합니다. 앱에서 현재 기기의 OS 알림을 명시적으로 끄면 그 브라우저 구독과 대응하는 서버 채널만 비활성화·해제하고 전역 연결 안내도 억제하며, 다른 기기의 활성 구독은 유지합니다. 설정 화면은 현재 기기의 연결 상태와 전체 활성 기기 수를 구분해 표시합니다. 설정 화면의 `시험`은 현재 기기 한 곳으로 보내고, 실제 대기 상태 변화는 연결된 모든 활성 기기로 각각 보냅니다. 한 push endpoint가 만료되어 영구 실패하더라도 해당 기기 채널만 비활성화하고 다른 기기의 발송은 계속합니다.

401·403 VAPID 인증 실패는 발송 한 번씩은 일시 오류로 취급합니다. 키 쌍 어긋남처럼 전역 원인에서 모든 구독이 한 번에 비활성화되는 것을 막기 위해서입니다. 다만 매 발송마다 계속 거부되는 구독은 스스로 회복할 수 없으므로, 전달 워커가 채널별로 연속 실패 횟수를 세어 연속 10회(`WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT`)에 도달하면 해당 채널을 자동으로 비활성화하고 `disabled_reason`에 `webpush_vapid_auth_failed`를 기록합니다. 중간에 성공하면 카운터는 0으로 리셋되고, 같은 채널을 새 구독으로 다시 등록하거나 관리자가 다시 활성화할 때도 카운터는 0으로 초기화됩니다. 자동 정리로 비활성화된 채널에는 오류 카테고리가 사유로 남고, 관리자가 직접 끈 채널은 `disabled_reason`이 비어 있어 둘을 구분할 수 있습니다. 임계 비활성 직후 같은 배치에서 영구 실패(404·410·400)가 도착하면 `disabled_reason`이 영구 사유로 승격되고 비활성은 유지됩니다. 성공한 발송은 VAPID 사유로 비활성화된 채널만 되살리고 영구·관리자 비활성은 보존합니다. 발송 결과가 적용되기 직전 새 구독 재등록이 끝나면 구 구독의 실패 결과가 새 구독을 비활성화하거나 실패 횟수·사유를 바꾸지 않고(채널 상태 쓰기는 식별자 컬럼 조건부 갱신) 이벤트 결과 기록만 남깁니다. 어드민 채널 조회 응답의 `consecutive_failures`·`disabled_reason`으로 확인합니다. 404·410 구독 만료와 400 거부의 즉각 비활성화 동작은 바뀌지 않습니다. 이 기준은 마이그레이션 `0044_webpush_consecutive_cleanup`의 두 컬럼(`consecutive_failures`, `disabled_reason`) 위에 동작하며, 기동 시 자동 적용됩니다.

Web Push 알림을 누르면 외부 철도사 주소가 아니라 동일 출처의 레일웨잇 PWA를 우선 찾습니다. 실행 중인 창이 있으면 focus하고, 백그라운드 창이 전면에 보이지 않으면 PWA 범위의 시작 화면으로 navigate한 뒤 다시 focus합니다. navigate가 성공해도 재초점한 창이 visible이 아니면 성공으로 오인하지 않고 `openWindow`로 PWA를 다시 전면 전환합니다. 종료 중인 창의 focus·navigate가 실패하거나 창이 없는 경우도 같은 열기 경로를 사용합니다. 온라인 navigation은 새 `index.html`을 먼저 받아 같은 배포의 해시 bundle과 함께 열고, 네트워크가 실제로 실패할 때만 캐시된 app shell을 사용합니다. `/assets/`의 존재하지 않는 이전 해시 파일은 SPA 문서로 대체하지 않고 404로 처리합니다. 로그인 상태와 최신 대기 데이터는 항상 API 응답을 기다립니다. 앱이 화면에 떠 있을 때 Push가 도착하면 서비스 워커가 비밀값 없는 힌트만 전달하고, 화면은 API의 최신 대기 상태를 다시 읽은 뒤 `실시간 알림`을 갱신합니다.

2026년 8월 7일 Android 16/API 36 에뮬레이터에서는 설치형 PWA를 백그라운드로 두고 Android 설정 앱을 연 상태에서 서비스 워커 합성 알림을 눌렀을 때 기존 `SameTaskWebApkActivity`가 전면으로 복귀하는 것을 확인했습니다. 이는 `notificationclick`의 기존-client 복귀 경로 검증이며, 실제 push service 전달·완전 종료된 PWA 콜드 실행·갤럭시 폴드7 제조사 동작은 별도 실기기 항목으로 남깁니다.

앱을 사용 중이면 Android·iPhone·iPad 모두 같은 `실시간 알림` surface가 safe area 아래에 8초간 간략 팝업으로 나타납니다. `자세히`를 누르면 전체 목록을 펼칩니다. 8초가 지나면 간략 미리보기만 숨고 좌석 발견·현재 예매 진행·결제·인증처럼 직접 닫아야 하는 알림은 접힌 건수 안에 남습니다. 반면 미리보기의 X나 펼친 카드·그룹의 닫기는 해당 알림을 실제로 제거하고, 같은 브라우저에서 동일하거나 더 오래된 revision이 재접속 뒤 복원되지 않도록 제한된 ledger에 기록합니다. 사용자가 닫지 않은 현재 상태와 같은 작업의 더 최신 revision은 정상적으로 복원·표시합니다. 공식 확인 시각이 같아도 다른 진단 revision이 들어오면 현재 표시 알림은 새 내용으로 교체하지만, 이미 닫은 알림은 같은 시각 revision으로 다시 열지 않습니다. 이 화면 알림은 modal이 아니므로 페이지 스크롤, 현재 입력과 가상 키보드, 하단 탐색을 잠그지 않습니다.

iOS·iPadOS Web Push는 16.4 이상에서 사용자가 홈 화면에 설치한 PWA에 한해 지원됩니다. 어느 화면에서든 전역 `OS 알림 켜기` 버튼을 누른 사용자 행동 안에서 권한을 먼저 요청한 뒤 구독을 만들며, Apple Developer Program은 필요하지 않습니다. 홈 화면에 설치하지 않은 Safari 탭이나 기능 감지에 실패한 환경에서는 OS 알림 연결을 완료로 표시하지 않습니다.

Android 알림창 수신과 화면 위 팝업 알림은 별도 항목입니다. 팝업 표시 여부는 브라우저 또는 설치된 PWA의 알림 중요도, `화면에 팝업 표시`, 소리·진동, 방해 금지, 제조사 알림 정책과 알림 쿨다운의 영향을 받습니다. Web Push 코드만으로 높은 중요도의 알림 채널을 강제할 수 없습니다.

레일웨잇은 좌석 발견·예매 진행·결제·인증처럼 시간이 중요한 상태에 Web Push `Urgency: high`를 전달합니다. 설정 화면의 시험 알림도 실제 중요 상태와 같은 `status: seat_found` envelope를 사용해 같은 전달·표시 경로를 확인합니다. 서비스 워커는 이 상태에 진동·지속 표시 힌트를 요청하며, 같은 대기의 `좌석 발견 → 예매 진행` 갱신에서도 진동·재알림 힌트를 유지합니다. 웹 코드는 알림 소리를 직접 지정하지 않습니다. 전달 우선순위와 진동 힌트는 Android 알림 채널을 `긴급`으로 바꾸거나 소리·진동·화면 위 팝업을 보장하지 않으며, 최종 동작은 브라우저가 만든 채널과 운영체제·사용자 설정이 결정합니다.

Chrome Android는 사이트별 Web Push 채널을 `IMPORTANCE_DEFAULT`로 생성합니다. 이 등급은 소리는 낼 수 있지만 Android가 화면 위 팝업에 요구하는 `IMPORTANCE_HIGH`는 아닙니다. 따라서 앱 설정의 소리·진동·팝업이 모두 켜져 있고 알림창 수신도 정상인데 화면 위 팝업만 나오지 않는 경우, 레일웨잇 PWA 코드에서 더 올릴 수 있는 채널 우선순위가 없습니다. Web Push `Urgency`는 전달 시점만 조정하며 이 Android 채널 등급으로 전달되지 않습니다.

Android 알림창에는 도착하지만 화면 위 팝업이 없을 때는 다음 순서로 확인합니다. 삼성 One UI처럼 메뉴 이름이 다른 기기에서는 방금 받은 레일웨잇 알림을 길게 눌러 해당 카테고리 설정으로 바로 들어가는 방법이 가장 정확합니다.

1. 앱 알림 화면에서 `팝업`과 소리·진동이 허용되어 있는지 확인합니다.
2. 화면 아래 `알림 카테고리`를 열고 실제 레일웨잇 알림이 들어온 카테고리를 선택합니다.
3. 해당 카테고리를 `무음`이 아닌 알림 방식으로 두고, 중요도 또는 화면 위 표시가 제공되면 `긴급`·`팝업 표시`를 선택합니다. Android 8 이상에서 화면 위 팝업은 높은 중요도의 채널이어야 합니다.
4. 방해 금지를 끄고 화면을 잠금 해제한 상태에서 한 건만 다시 보냅니다. Android 15 이상에서는 짧은 시간에 반복된 알림을 최대 약 2분간 약화하는 알림 쿨다운도 시험 중에는 꺼서 비교합니다.
5. 여전히 알림창에만 남으면 Chrome 또는 설치된 PWA가 만든 채널의 중요도가 높은지 확인합니다. 웹 앱은 이미 생성된 Android 채널 중요도를 코드로 덮어쓸 수 없습니다.

위 설정이 모두 켜져 있는데도 같은 현상이면 PWA의 플랫폼 경계로 판정합니다. 레일웨잇은 별도 APK를 제공하지 않으므로 알림창 수신을 기준으로 사용하고, 앱을 보고 있는 동안에는 아래의 foreground 간략 팝업으로 상태를 확인합니다.

Apple도 일반 알림의 배너·알림센터·잠금화면 표시와 Focus 적용을 사용자와 운영체제가 결정합니다. PWA에는 네이티브 iOS의 Time Sensitive·Critical interruption level을 요청하는 표준 옵션이 없고 Web Push `Urgency`도 화면 우선순위가 아닙니다. 따라서 백그라운드 Apple 배너를 제품 코드로 강제하지 않으며, 앱 사용 중에는 레일웨잇의 foreground 간략 팝업을 사용합니다.

Webhook은 HTTPS 주소만 허용합니다. 사설망 주소, 이 컴퓨터를 가리키는 주소, 링크 로컬 주소, 클라우드 메타데이터 주소로의 요청은 차단합니다.


### 조회 제한 추이 점검
`scripts/query_restriction_trend.py`를 사용하여 KORAIL의 조회 제한율 추이를 읽기 전용으로 집계합니다. 이 스크립트는 파이썬 표준 라이브러리만을 사용하며, 다음 입력을 결합하여 분석합니다:
- 현재 어댑터 파일 로그 (회전된 로그 포함)
- 감시 상태 파일: `logs/query-restriction-scan/state.json`

종료 코드 의미:
- `0`: 정상 또는 NO_DATA
- `11`: WARN (기준선 배수 임계 초과 — 표본이 최소 표본 이상인 창에서만 부여)
- `30`: 설정 오류
- `40`: 원천 오류 (파일 누락, 권한 오류 등)

임계값 및 설정:
- 기준선: 베이스라인 0.300% × 5배 = 1.500% (초과 시 WARN)
- 최소 표본: 20건 (미만인 창은 WARN을 부여하지 않아 작은 분모 오탐을 막는다 — 사유 `insufficient_sample`)
- 모든 임계값과 설정은 실행 시 CLI 플래그로 조정할 수 있다

보고 형식:
- 일일 점검 보고 시 해당 행을 항상 포함해야 합니다.
- 행의 존재 여부는 발화 사유가 아니며, `[SILENT]` 게이트 불변 원칙을 따릅니다.
- 에피소드 행(`TREND_EPISODE`)의 복구 필드는 상태 의존입니다(카드 t_0ef714e6):
  복구 완료면 `recovered_at=<KST ISO>`, 진행 중(미복구)이면
  `elapsed_min=<창 개시 이후 경과 분>`이고 `recovered_at` 자리는 비웁니다.
  일일 점검 보고 행을 전사할 때 진행 중 에피소드를 'RECOVERED(없음)'으로 쓰지
  않습니다(점검 크론 프롬프트의 행 예시 어휘도 같은 규칙으로 관리합니다).

출력 계약(카드 t_dc0a3a80 — 진행 중 에피소드 오표기 수정):
- `TREND_EPISODE` 행은 `state=open|closed`(복구 완료 여부 정규화)와
  `recovered=yes|no`를 항상 싣는다. 진행 중(OPEN) 에피소드의 점검 보고 행은
  `에피소드 OPEN(<시작 시각>~ 진행 중) 미복구 …` 형태로 전사하며 복구 사례
  어휘(`RECOVERED(...)`)를 쓰지 않는다.
- 성공 0 창은 수치 비율·배율 대신 `표본없음(창내성공0)` 마커를 싣는다 —
  성공 0 창은 제한율이 정의상 100.000%로 고정돼 측정값처럼 오인되기 때문이다.
  WARN 판정(원시 비율 기준)과 복구 사례 행 형식은 불변이다.
- 점검 크론 프롬프트의 행 예시 갱신(`state=open|closed` 마커 기준 전사 규칙)은 적용되었습니다(2026-12-23, 점검 크론 프롬프트).

크론 연동 정보:
- 잡 «korail 일일 점검»의 `[운영 상태 점검]` 절 말미 단계로 적용되었습니다 (2026-12-21 적용).
- 명령은 루프 형태입니다 (`--log-file` 반복 플래그 사용 및 `*.lock` 제외).
- **참고:** 스크립트에 회전된 파일 자동 감지 기능이 없으므로, 명령에 명시적인 반복 플래그를 포함해야 합니다.

## 로그와 상태 확인

실시간 로그:

```console
docker compose -f compose.yml logs -f --tail=200
```

특정 서비스만 볼 수도 있습니다.

```console
docker compose -f compose.yml logs -f --tail=200 api worker maintenance-worker notification-worker srt-provider-adapter korail-browser-adapter
```

서비스별 파일 로그는 `logs/<service>/current.log`에 기록됩니다. 파일은 자동으로 회전하며 `logs/README.md`만 Git에 포함됩니다.

파일 로그는 컨테이너 안 `/logs/<service>/current.log`에 쓰이고, 파일 로그를 남기는 서비스 컨테이너는 모두 같은
호스트 `logs/`를 `/logs`로 바인딩합니다(`compose.yml`의 `./logs:/logs`). 그래서 어느 서비스 컨테이너에서든
`/logs/*/current.log*` 한 번의 grep으로 전체 서비스 파일 로그를 채증할 수 있고, 호스트에서도 같은 내용을
`logs/*/current.log*`로 직접 grep할 수 있습니다. `docker logs`·`docker compose logs`는 컨테이너 stdout만
보여주며 api의 stdout에는 uvicorn 시작·접근 로그(health 체크)만 실리고 애플리케이션 이벤트 로그는 실리지
않습니다(2026-12-04 api 실측: 24시간 stdout이 uvicorn 시작 4줄과 접근 로그뿐이며 application JSON 로그와
세션 가드 로그는 0건). 따라서 `docker logs <컨테이너> | grep "<이벤트 메시지>"`의 0건은 이벤트 미발생의
근거가 아니고, 이벤트 로그 채증은 파일 로그에서 회전 백업까지 포함해 합니다.

```console
docker exec <컨테이너> sh -c 'grep -h "<패턴>" /logs/*/current.log*'
```

파일 로그 회선은 파일당 5MB(`file_logging.py`의 `DEFAULT_MAX_BYTES`)이고 백업은 `.1`(최신)~`.4`(최고령)까지
남습니다(api 실측: `/logs/api/`의 `current.log`와 `.1`~`.3` 약 14MB에 11월 18일~12월 4일이 담기고 회전
주기가 며칠 단위라 10월 같은 과거 시각은 유실될 수 있습니다). `docker logs` stdout 자체도 json-file 회전
(`compose.yml`의 `x-rotated-logging`, 10MB×3)로만 보존됩니다. 과거 시각을 추적할 때는 백업까지 포함한
글로브(`current.log*`) grep이 0건일 때만 회선 유실로 판정합니다.

조회 lifecycle 메시지의 검증된 `event`, `request_id`, `provider_call_id`는 JSON 최상위 필드에도 복제됩니다.
`request_id`는 API·worker가 시작한 내부 sidecar 호출 한 번, `provider_call_id`는 cache miss 뒤 만들어진 실제
운영사 호출 후보 한 번을 뜻합니다. gate에서 폐기되면 I/O 없이도 ID가 존재하므로 실제 접근 여부는
`provider_query_started`로 판별합니다. singleflight에서는 여러 `request_id`가 같은 `provider_call_id`에
연결되는 것이 정상입니다.
두 값은 운영 추적 전용 임시 UUID이므로 metric label이나 인증·lease 식별자로 사용하지 않습니다.

알림 전달에 사용하는 URL은 path 자체에 자격정보가 포함될 수 있습니다. 애플리케이션이 관리하는 파일 로그와
container console에서는 `httpx`·`httpcore`·`httpx2`·`httpcore2` 요청 레코드를 내보내지 않고, 닫힌 전달 성공·실패 분류만
기록합니다. 원시 URL 노출이 의심되면 다음 순서로 대응합니다.

1. 영향받은 Telegram·Discord·일반 webhook 자격정보를 공급자에서 먼저 회전합니다.
2. 수정 이미지를 전체 재빌드·재생성한 뒤 새 파일 로그와 `docker compose logs`에서 transport 레코드가
   생성되지 않는지 비밀값을 출력하지 않는 건수 검사로 확인합니다.
3. 로컬 회전 파일, Docker 로그, 외부 수집기와 백업 사본은 보존 의무를 확인한 뒤 승인된 절차로 정리합니다.
   로그 삭제는 복구가 어려운 작업이므로 대상과 보존 정책을 확인하기 전에는 실행하지 않습니다.

SRT의 accountless 읽기 조회에서 `event=provider_queue_entered`는 SRTrain이 공식 접속 대기를 시작했다는 뜻이고,
`event=provider_queue_released`는 대기 통과와 NetFunnel 완료 통지가 성공해 운영사 요청을 계속한다는
뜻입니다. `provider_queue_waiting_count_changed`는 검증된 대기 인원이 실제로 달라질 때만 INFO로 남습니다.
세 event의 같은 `provider_call_id`를 따라가면 vendor가 stdout에 출력하는 ID 없는 안내와 구분할 수 있습니다.
인증 예약 흐름도 같은 queue helper를 사용하지만 현재 read-only correlation 범위 밖이므로 이 필드는
`unavailable`이며, 예약 로그를 accountless 조회 lifecycle에 합치지 않습니다.
다만 `event=provider_call_timed_out`가 먼저 기록되면 동기 provider 작업은 백그라운드에서 마무리될 수
있습니다. 이때
`phase=provider_io upstream_still_running=true`이면 실제 종료 여부를
`event=provider_call_finished_after_timeout`에서 확인합니다. `phase=provider_gate_wait`는
`provider_call_abandoned_before_start`로 끝날 수 있고 이때 late 종료 event는 없습니다. 늦은 성공은 이미
timeout된 응답을 바꾸지 않지만 같은 실제 작업의 짧은 cache에는 저장됩니다.
로그에는 대기 인원·경과시간·고정된 결과 분류만 넣고 NetFunnel key와 응답 원문은 넣지 않습니다. 이
제한시간에는 로컬 provider gate 대기도 포함되므로, 실제 운영사 I/O 시작 여부는 같은 구간의
`event=provider_query_started`로 구분합니다. gate에서 만료되거나 모든 waiter가 사라진 작업에는 이 시작
event가 없어야 합니다.

기본 timeout 순서는 SRT 실제 조회 60초 < sidecar HTTP 90초입니다. KORAIL의 백그라운드 좌석 관측은
기존 80초 제한을 유지하지만 사용자 시간표 조회는 최대 580초, API의 sidecar HTTP 대기는 최대 600초입니다.
내부 deadline은 gate 대기를 포함하고 남은 KORAIL budget도 sidecar로 전달합니다. 300초 execution lease가
적용되는 백그라운드 관측에 사용자 시간표용 긴 제한을 적용하지 않습니다.
KORAIL browser 작업이 deadline 취소에 즉시 응답하지 않는 경우에도 호출자는 bounded timeout으로 끝나지만,
해당 inflight owner와 drain은 실제 작업이 terminal이 될 때까지 소유권을 유지합니다. 이때 늦은 성공은 cache에
반영하지 않으며 caller timeout만으로 provider cooldown을 열지 않습니다.

SRT sidecar client는 accountless `observe`·`timetable-overlay`·`timetable-search`를 보내기 전에 인증된
`read_only_call_id` 등록을 먼저 확인합니다. 원 호출이 90초 외부 timeout이나 취소로 끝나도 client는 등록 ID를
버리지 않고 request-scoped status를 poll합니다. 상태의 의미는 다음과 같습니다.

- `pending`: 원 HTTP handler 또는 연결된 SRTrain provider call이 아직 끝나지 않았습니다.
- `terminal`: handler와 연결 provider call이 모두 끝났고 300초 bounded tombstone 안에서 확인됐습니다.
- `unknown`: 등록된 적이 없거나 tombstone이 만료돼 종료를 증명할 수 없습니다.

terminal tombstone은 만료 시간과 별개로 최근 4096개까지만 유지합니다. 한도를 넘어 제거된 ID도 `unknown`으로
닫혀 client가 성공으로 오판하지 않습니다.

status poll의 header에는 원 `request_id`가 아닌 새 correlation ID를 사용합니다. poll timeout, transport 오류,
401·5xx, malformed 응답과 같은 instance의 `unknown`은 모두 fail-closed로 재시도합니다. sidecar instance ID가
바뀐 경우에만 이전 process와 그 thread가 함께 종료된 것으로 보고 정리합니다. worker drain이 취소되더라도
terminal 확인까지 취소 전파를 보류하므로 `group_runtime`은 그 전에 execution lease를 명시적으로 release하지
않습니다. 이는 sidecar 전체 drain이 아니라 해당 client가 사전 등록한 읽기 호출만 기다리는 계약입니다. instance
교체 판정은 현재 Compose처럼 고정 내부 origin에 SRT sidecar가 단일 replica인 경우에만 안전합니다. 다중 replica나
load balancer를 도입하기 전에는 instance affinity와 terminal 저장소를 별도로 설계해야 합니다.

인증된 구형 직접 호출은 lifecycle header 없이도 호환 목적으로 수용하지만 request-scoped drain 대상이 아닙니다.
worker와 API에서 raw sidecar HTTP를 만들지 말고 canonical `SrtProviderAdapterClient`를 사용하세요.

계속되는 `event=provider_sidecar_drain_status_unavailable`은 상태를 확인할 수 없어 lease 정리가 대기 중이라는
뜻입니다. sidecar 인증 token·health·네트워크를 확인하되 worker를 반복 강제 종료하지 마세요. 등록 뒤 원 요청이
도착하지 않으면 sidecar는 60초 뒤 terminal tombstone으로 닫고, 전송 전 등록 자체가 실패한 client는 원 provider
요청을 보내지 않습니다.

현재 DB execution lease는 300초 고정이며 drain 중 자동 renewal은 없습니다. 따라서 SRTrain thread 또는 status
장애가 300초를 넘는 경우 명시적 release는 지연돼도 lease 자연 만료를 막지는 못합니다. sidecar의 provider gate는
같은 process의 실제 SRT 조회를 직렬화하지만 DB fencing 연장과 동일하지 않습니다. 또한 이 terminal 계약은
accountless 읽기 3개 endpoint만 다루며 로그인·예약·예약 확인 thread에는 적용되지 않습니다.

`rail` worker는 동시 실행 수 1로 좌석 관측·즉시 처리·예약 재확인을 함께 처리합니다. 한 SRT 호출의 terminal
확인이나 call-status polling이 길어지면 worker health의 `pong`은 유지되면서 다음 작업이 최대 300초까지 밀릴 수
있습니다. client는 이 deadline을 넘긴 미확정 호출을 성공으로 정리하지 않고
`event=provider_sidecar_drain_deadline_exceeded`를 남긴 뒤 자신을 fail-closed fence해 이후 모든 provider 요청을
거절합니다. task는 실패로 닫히며 다음 task는 새 client를 사용합니다.
반면 운행이 끝난 대기의 DB 전용 만료 sweep은 30초마다 `maintenance` 큐에서도 독립 실행됩니다. 기존 `rail`
due sweep의 시작 단계에 있는 만료 fast path도 제거하지 않았습니다. 따라서 과거 대기가 계속 활성 상태라면
provider 장애만으로 단정하지 말고 maintenance worker와 큐, scheduler 발행까지 함께 확인합니다.

다음 명령은 task 인자, 계정 ID, token과 provider 응답 원문을 출력하지 않는 1차 진단입니다.

```bash
bash ./scripts/ops.sh status
bash ./scripts/ops.sh drain-status
docker compose -f compose.yml exec -T redis redis-cli LLEN rail
docker compose -f compose.yml exec -T redis redis-cli LLEN maintenance
docker stats --no-stream
docker compose -f compose.yml logs --since=12h --no-color scheduler worker maintenance-worker srt-provider-adapter \
  | grep -E 'process_due_watches|expire_elapsed_watches|provider_(query_started|query_completed|call_timed_out|call_finished_after_timeout|sidecar_drain_status_unavailable|sidecar_drain_deadline_exceeded)' \
  | tail -n 300
```

`drain-status`에서 `process_due_watches`가 계속 active이고
`event=provider_sidecar_drain_status_unavailable` 뒤 terminal 또는 sidecar instance 교체 근거가 없으면 SRT
lifecycle 정리 대기를 우선 의심합니다. 50ms 간격 status poll이 여러 pending call에 겹치면 sidecar 요청량과 CPU가
짧은 시간 증가할 수 있지만, 300초 deadline 뒤에는 `provider_sidecar_drain_deadline_exceeded`와 client fence로
끝나야 합니다. 이 event 뒤에도 같은 Celery task가 계속 active이면 worker의 task 종료 로그와 process 상태를
추가로 확인합니다. `rail` 길이가 늘면서 active 작업이 없으면 worker의 queue binding·Redis
연결을 확인합니다. due task는 짧은 만료 시간을 가지므로 `rail` 길이가 0이라는 사실만으로 정상 처리를 증명하지
않습니다. `maintenance`가 쌓이면 만료 sweep도 독립적으로 진행되지 않는 상태입니다. scheduler 로그에 두 task의
발행 기록이 없으면 worker보다 beat를 먼저 확인합니다. CPU가 높고 동일 call의 상태를 terminal로 닫지 못한 채
polling이 계속되면 조회를 추가 호출하지 말고 sidecar readiness와 lifecycle 경계를 복구합니다.

복구 전에는 위 snapshot과 구조화 로그를 보존하고 `/readyz`와 단일 replica 여부를 확인합니다. lifecycle status가
불가한 상태에서 worker만 반복 강제 종료하거나 Redis·DB·volume을 지우지 않습니다. sidecar를 교체해야 한다면
기존 요청의 결과를 성공으로 추정하지 않고 새 instance가 ready가 된 뒤, 아직 deadline 안인 client가 instance
변경을 관측해 과거 pending call을 닫고 worker task가 종료되는지 확인합니다. deadline으로 이미 fence된 client를
재사용하거나 수동으로 해제하지 말고, 실패한 task가 닫힌 뒤 새 task의 새 client가 정상 lifecycle을 확인하게
합니다. 그 다음에도 rail 소비가 돌아오지 않을 때만 운영
스크립트의 단계적 drain·전체 profile 재생성 절차를 사용합니다. 복구 뒤에는 maintenance queue가 비고 과거
대기가 만료되며 새 관측의 `next_check_at`이 전진하는지까지 확인해야 합니다.

KORAIL은 SRT처럼 대기열 token을 주고받는 흐름이 아니지만, 접속이 몰리면 결과 화면 위에
`서비스 연결대기 중입니다` 안내를 띄우고 잠시 뒤 자동으로 연결합니다. 이 안내는 보호조치나 점검이
아니므로 cooldown을 열지 않고 기다립니다. 실제 cache-miss 조회는 `event=provider_query_started`와
`event=provider_query_completed`로 경계를 확인합니다. NetFunnel 등 보호 표면이 감지되면
`outcome=provider_access_restricted`로 조회를 중단하고 프로세스 로컬 조회 쿨다운을 적용하며, 보호
화면을 우회하거나 같은 요청에서 계속 진행하지 않습니다. 조회 쿨다운은 연속 거부 관측 수에 따라
base×(1, 2, 5, 10) 램프로 점진 확장된다(t_935016a2): 기본값 60초면 60초 → 120초 → 300초 → 600초
(상한)까지 늘고, 성공 관측 시 카운터를 리셋해 다음 거부는 다시 기본값부터 시작한다. 12-22/23
에피소드 포렌식에서 고정 60초 재시도가 시간당 약 56건으로 제한 창을 유지한다는 사실이 확인돼
'과잉 반복·거부 후 강제 재시도' 금지 원칙에 맞게 간격을 점진 넓힌다. 로그의 `cooldown_seconds=`
값은 지금 단계의 램프 값이고, API 쪽 공유 홀드(`korail-browser` 키)와 관측 지연
(`observation_deferred_until`)도 같은 램프를 따르므로 에피소드 중 조회 주기 확대가 관측 루프에
그대로 반영된다. 12-24 포렌식(t_11786671)에서 에피소드 중 ~64초 주기의 강제 재시도 호출자는
API가 아니라 워커의 만료 워치 처리(`process_due_watches`)임이 확인됐다 — 관측 실패 시 워치
다음 확인(`cooldown_until == next_check_at`)을 공유 홀드 만료 지점만큼 유예하기 때문에
유예가 끝나는 순간 프로브가 방금 만료된 홀드 대신 조회 표면에 다시 닿고, 처리 오버헤드(~4초)
만큼 주기가 밀린다. 이 워치 수준 유예는 워커 로그 `event=observation_group_deferred`
(`stage=before_query|after_error`, `defer_seconds=`, `watch_count=`)로 남으므로 다음
에피소드에서는 Redis TTL·DB 필드 역산 없이 서리 지평선을 바로 읽을 수 있다.

단, 마커 값의 해석 주의: `watch_count`는 유예 시점의 후보 워치 수이며 DB 쓰기 완료 건수가
아니다 — 마커는 `observations/group_application.py:1010-1011`(before_query)·`:1094-1100`
(after_error)에서 유예 기록(DB 쓰기)보다 먼저 남는다. `defer_seconds`는 그룹 시작(now)부터
유예 지평선까지의 정수 초(`:267`)로, Redis TTL이나 램프 단계 증거나 아니다 — 마커의 정확값을
램프 확장·Redis 홀드 증거로 쓰지 말 것. 워커 경로의 카운터 리셋 결함(스윕마다 새 쿼리
런타임이 생겨 프로세스 메모리 카운터가 0부터 다시 올라가던 구조 — 구
`provider_adapters/korail_browser_query_runtime.py:85`)은 t_a7df7e15(12-24)에 해소됐다:
거부 카운터를 Redis 등재 영속 스토어(`seat_status_cooldown.py:147`
`RedisProtectionStreakStore`)가 소유해 스윕·재기동 경계를 넘어 적산되고 성공 관측 시
리셋한다 — 에피소드 중 워커 유예 간격(유예가 읽는 공유 홀드 TTL)이 베이스에 고정되지
 않고 램프 값(60→120→300→600)을 따른다. 진단: 카운터 키
`rail-waitlist:seat-status:protection-streak:korail-browser`(정수 값, 거부마다 TTL
갱신 — 상한 홀드의 2배)를 Redis에서 직접 확인할 수 있고, Redis 복원 시 권위는 Redis
값으로 되돌아간다(장애 창에는 로컬 미러가 카운팅을 이어간다). 어댑터 코디네이터
(사이드카)의 조회 쿨다운은 장수 프로세스 내 버스트 가드로 프로세스 로컬을 유지한다
(POLICY_AND_SAFETY.md 조회 단계 제한 단락 참조).

워치 유예 지터와 쿨다운 베이스 복원 의미(t_ebeebe7f, 12-24): 운영(워커 조성) 유에는
워치별 결정론적 오프셋(SHA-256 해시, 유예 시간의 0~10% 상한)이 더해져 DB
`next_check_at`/`cooldown_until`이 마커 `deferred_until`보다 최대 유예 시간의 10%만큼
늦을 수 있다 — 그룹 마커는 계속 비지터 지평선(`defer_seconds=`)을 기록하므로 포렌식
해석 기준은 마커가 그대로다. 지터는 워치 간 동시 기상 분산 전용이며 어댑터
`cooldown_seconds=` 리터럴에 손대지 않고, 단위 테스트 조성은 비율 0(비활성)이라
지평선 정확 일치를 고정한다. 재기동·다수 프로세스에서 동일 워치는 같은 오프셋을
유지한다(해시 결정론). 쿨다운 베이스 노브(`SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS`)를
바꾸면(예: 즉시 완화용 600 적용 후 에피소드 종료로 60 복원) 거부마다 현재 설정값이
새로 읽혀 사다리가 설계값(60→120→300→600)으로 회귀하고 베이스 자체는 어디에도
영속되지 않는다 — 복원 시점에 잔여 카운터(TTL 창은 거부마다 갱신되므로 복원 베이스
기준으로 곧바로 수축)가 남아 있으면 첫 거부가 새 사다리의 중간 단계에서 이어지고
(안전 방향 — 조회를 더 줄이는 쪽), 창 만료 또는 성공 리셋 뒤 베이스×1부터 다시
오른다. 회귀 고정: 시트 소스 캐릭터라이제이션(`test_korail_browser_seat_source.py`)의
베이스 복원 절단과 워치 유예 지터 테스트(`test_observation_restriction_loop.py`).

실제 거절 횟수는 어댑터의 `event=provider_query_completed` 중 `outcome=provider_access_restricted`로
확인합니다. 같은 조회에 합류한 API 요청, `provider_query_skipped`, `provider_cooldown` 응답은 추가
거절에 포함하지 않습니다. `event=seat_query_protection`에는 공유 연속 거절 수와 기준·적용 대기 초가
남습니다. 어댑터를 재시작하면 로컬 카운터가 먼저 초기화될 수 있으므로 실제 다음 확인 시각은
Redis 대기와 작업자의 `observation_group_deferred`를 함께 보세요. 어댑터 카운터도 마지막 거절 후
최대 좌석 대기의 두 배를 지나면 새로 시작합니다. 활성 대기 자체를 단축하지 않습니다.

`GET /api/v1/seat-status/status`의 `cooldown_scope`와 `retry_after_seconds`는 가장 늦게 끝나는 대기를
나타냅니다. `seat_query`이면 열차 조회만 쉬는 상태이고 로그인은 영향을 받지 않습니다. `shared`는 대기 저장소를 읽지
못해 로그인과 조회를 모두 미루는 상태입니다. 1.5.34까지는 조회 대기도 `shared`로 표시됐습니다.
표시 시각은 분 단위로 올린 예상치입니다. `ready`, 서비스 health, 세션 재사용 성공, TAGO 시간표 수신
각각으로는 좌석 조회 복구를 판정할 수 없습니다. 새 공식 조회의 `provider_query_completed outcome=success`와
실제 좌석 근거를 확인하세요. 대기 해제를 확인하려고 Redis 키를 지우거나 로그인을 강제로 시작하지 않습니다.

1.5.36부터 새 대기 화면에 **조회 타이머 리셋**이 보이면 관리자가 앱에서 정한 코레일 조회 대기를 끝낼 수 있습니다.
리셋은 조회나 로그인, 예매를 제출하지 않으며 자동 대기의 다음 실행 시각을 다시 쓰지 않습니다. 같은 설치의 조회
대기를 공유하므로 다른 창에도 다음 상태 확인 때 반영됩니다. 연속 거절 횟수는 그대로여서 다음 조회도 거절되면
대기가 길어질 수 있습니다. 로그인 대기, 운영사 지정 시간, 호출 제한, 장애, 보안문자, 접속 대기, SRT와
이전 버전에서 시작한 대기는 해제할 수 없습니다.

타이머 종료를 확인하지 못했다면 새로 표시된 대기와 서비스 상태를 확인하세요. 서버가 현재 대기의 소유권이나
종료를 확인할 수 없으면 버튼을 열지 않습니다. 앱의 대기가 끝나도 좌석은 직접 다시 조회하기 전까지 미확인입니다.

1.5.29부터 `event=prewarm_deferred reason=browser_busy`는 자동 로그인 확인이 5초 안에
브라우저 실행 순서를 얻지 못한 경우입니다. 어댑터는 로그인 확인을 시작하지 않고 10초 뒤부터
재시도할 수 있음을 알립니다. 실제 재시점은 작업자 주기와 기존 보호 대기에 따릅니다. 이 기록을
운영사의 새 로그인 거절로 집계하지 않습니다.

1.5.34부터 좌석 조회 대기 중에도 자동 로그인 확인은 평소 주기대로 실행됩니다. 로그인이 유지되고 있으면 어댑터에
`KORAIL login prewarm completed outcome=authenticated submission_dispatched=false`가 남습니다. 로그인이 풀려 있으면 새 로그인을
제출하지 않고 `KORAIL login submission deferred reason=provider_access_restricted retry_after_seconds=<n>`을 남깁니다.
제출은 좌석 대기가 끝난 뒤의 확인에서 합니다. 1.5.27부터 1.5.33까지는 좌석 대기 중 확인 자체가 멈춰 설정에
`세션 재확인 필요`가 표시될 수 있습니다. 이 문구만으로 로그인이 풀렸다고 판단하지 말고 다음 확인 결과를 보세요. 결제 상태를
확인하는 예약 목록 읽기도 1.5.34부터 좌석 대기 중에 계속합니다.

조회 단계
제한은 공유 로그인 대기(`provider-admission`)와 보호 승격 계단을
열지 않는다(12-19 개정, t_3d9c9b56 — '인증·조회·예약의 공통 대기' 단락의 개정 경계 참조). 두
sidecar의 이 구조화 로그는 서비스별 파일과 Docker stdout/stderr에 함께 남습니다.
분류되지 않은 내부 예외는 `outcome=source_unavailable stage=unexpected_backend_error`로 끝나며, 로그 끝에
`error_type=<예외 클래스>`만 남깁니다. 예외 문구는 운영사 응답을 담을 수 있어 남기지 않습니다. 2026년 11월
2일 11월 7일(토) 대전→서울 감시 두 건이 13:31 등록 뒤 한 번도 관측되지 않고 `운행·예매 상태 관측 오류 · 재시도
예정`에 머문 원인이 이 경로였습니다. 미래 날짜는 하루 전체를 조회하는데 그날 KTX 계열이 107편(TAGO 기준)이라
결과 모델의 100편 상한에서 결과 전체가 거부됐습니다. 1.2.20에서 상한을 300편으로 올렸습니다. 실제 조회 크기는
replay 20페이지와 `더보기` 19회 상한이 이미 묶습니다.

1.5.28부터 코레일 자동 대기는 대기 열차의 가장 이른 출발 시간대부터 확인합니다. 어댑터 로그의
`event=watch_targets_observed actions=<n> rows=<n>`은 같은 구간에서 필요한 열차를 모두 찾은 시점입니다.
`actions=0`이면 첫 화면에서 모두 확인했습니다. `rows`에는 대상 외 열차도 포함됩니다. 이 기록 뒤에도
출발일·시간·인원 검사가 있으므로 `provider_query_completed`의 성공과 대상별 좌석 관측을 함께 확인합니다.
대상 전용 결과를 새 대기 시간표로 사용하지 않습니다. 관측 간격 설정과 로그인·조회 보호 대기는 유지됩니다.

KORAIL 결과 목록은 `더보기`를 눌러 한 번에 열 줄씩 늘어납니다. 접속 대기 안내가 떠 있는 동안에는
클릭이 먹지 않거나 응답이 늦어지므로, 안내가 한 번 보이면 최대 480초까지 기다리되 전체 조회 deadline을
넘기지 않습니다. 안내가 없는 일반 성장 대기는 20초입니다. 그래도
목록을 끝까지 펼치지 못하면 `event=result_expansion_stopped reason=<repeated_window|stalled|blocked|
action_limit> actions=<n> rows=<n>`을 남깁니다. `blocked`는 보호 판정으로 넘기고 그 밖의 미완료 결과는
`stage=expand_results_incomplete`로 실패시켜 TAGO 시간표를 사용합니다. 이때 공식 좌석을 추정하지
않습니다. 접속 대기가 예산 안에 끝나지 않으면 `event=official_connection_wait_timeout`을 함께 남깁니다.
사용자 화면의 조회 상태는 `/api/v1/timetable-progress`가 sidecar의 진행 상태만 읽어 3초 간격으로 반영합니다.
공식 화면에서 대기 문구를 실제로 감지한 경우에만 `코레일 서비스 접속 대기 중`으로 표시하며, 상태 조회는
운영사 요청을 새로 만들지 않습니다. 시간이 오래 걸린다는 이유만으로 대기열 진입을 추정하지 않습니다.
공식 대기 상태가 확인되면 앱에서 측정한 `대기 시작 후 경과 시간`을 함께 보여 줍니다. 이는 공식 예상 대기
시간이나 연결 순번이 아닙니다. 2026년 9월 23일 Oracle에서 공식 대기 화면을 180초 동안 21회 관측했지만
순번·대기 인원·예상 시간·진행률 숫자는 표시되지 않았습니다. 현재는 공식 수치 표시를 지원하지 않습니다.
운영 확인 시에는 로그인한 사용자 브라우저에서 대기 상태와 경과 시간이 나타나는지, 대기가 끝나거나 새 조회를
시작하면 이전 경과 시간이 남지 않는지 확인합니다.

2026년 9월 23일에는 Oracle KORAIL sidecar가 `healthy`인 채로 `stage=browser_launch` 실패를 반복했고,
오래 남은 Chrome 실행 인스턴스가 누적돼 있었습니다. `stage=browser_launch`가 보이면 대기열 시간을
늘리기 전에 sidecar의 Chrome 프로세스 수와 메모리, `login prewarm` 결과를 확인합니다. Pydoll 종료 뒤에도
소유한 프로세스가 살아 있으면 `event=browser_process_cleanup_fallback`으로 기록하고 종료합니다.
프로세스가 실제로 정리되지 않으면 `KORAIL Pydoll browser process cleanup failed`를 남깁니다.
운영 복구가 필요하면 실행 중인 예약·조회가 없는지 먼저 확인한 뒤 sidecar를 정상 재시작하고 `/readyz`,
로그인 예열, 읽기 전용 공식 조회의 순서로 검증합니다. `healthy`만으로 조회 성공을 판단하지 않습니다.

2026년 9월 17일 Oracle 운영 서버에서 24시간 좌석 관측 오류율 93.6%(오류 33,437건 / 전체 35,733건)를
확인했고, 원인은 공식 출처 장애가 아니라 KORAIL HTTP replay lease의 재생 불가였습니다. 전체 브라우저
조회는 약 21초에 `train_count=97`로 정상 성공하고 `event=lease_created captured_requests=1`까지 남지만,
그 lease를 쓰는 바로 다음 호출이 0.4~0.6초 만에 `outcome=source_unavailable stage=http_replay`로 끝나면서
exact query에 30초 backoff이 열립니다. 그 30초 동안 예정된 관측 약 28건이 모두
`event=provider_query_skipped reason=query_backoff`로 오류 관측이 되어, 약 52초 주기마다 성공 1건과 오류
29건이 쌓이는 구조였습니다. 마지막 정상 replay는 2026년 9월 12일 01:45(UTC)의 `lease_search_index=100`이고,
그 뒤 재초기화된 lease에서는 `event=search_succeeded`가 한 건도 없습니다.

로컬 브라우저 어댑터 이미지에서 계정 로그인 없이 같은 흐름을 재현해 원인을 확정했습니다. 캡처한 공식
business 요청을 브라우저 밖 HTTP client로 재생하면 KORAIL이 HTTP 500과 `코레일 승차권예매` 오류 페이지를
돌려줍니다. 요청 경로가 페이지마다 달라지는 `/web_s/<무작위 경로>?_qzj=<일회성 토큰>` 형태여서 캡처한
URL은 그 URL을 만든 브라우저 페이지 밖에서 더 이상 유효하지 않습니다. 공식 출처와 브라우저 조회 경로는
정상이고 replay 재료만 재생할 수 없는 상태였습니다.

이에 replay 실패를 질의 실패로 승격하지 않습니다. session invalid와 함께 invalid capture·invalid response·
lease invalid·일반 source unavailable도 `event=cold_reinit source=http_replay reason=<reason> stage=<stage>`를
남기고 lease만 폐기한 뒤 같은 호출에서 브라우저 검색으로 관측을 끝냅니다. 이 fallback이 연속 3회
반복되면 `event=capture_suspended reason=repeated_replay_failure`로 900초 동안 capture를 멈추고 그 뒤
`event=capture_resumed`에서 다시 시도하므로, 재생할 수 없는 lease를 반복해서 만들지 않습니다. 보호·
rate-limit·점검 판정은 종전대로 조회를 중단하고 cooldown을 엽니다. 관측 1건의 비용은 replay 약 1초에서
브라우저 약 21초로 늘어나며, 같은 route·날짜의 활성 대기는 coordinator의 단일 실행으로 한 번의 조회를
공유합니다.

2026년 9월 18일 Oracle 표본에서는 이 비용 차이가 그대로 관측 지연으로 나타났습니다. 활성 대기 112건이
노선·날짜 기준 3개 그룹뿐인데도 조회 1건이 15~19초 걸려 그룹당 재관측 간격이 50초를 넘었고, 30초 임계값을
쓰는 `관측 지연` 안내가 거의 모든 카드에 떴습니다. 원인은 대기 수가 아니라 replay가 전혀 설치되지 않는
상태였습니다. 재사용된 browser session이 이전 조회의 submit latch를 그대로 들고 있어
`begin_http_replay_capture`가 매번 거부됐고, 로그에는 `event=capture_unavailable stage=capture_start
reason=invalid_capture`만 쌓였습니다. 이후 search actor가 재사용 session의 latch를 먼저 지우도록 고쳤습니다.
같은 증상이 보이면 대기 수를 줄이기 전에 `capture_unavailable stage=capture_start` 누적 횟수부터 확인하세요.

replay가 설치된 뒤에도 실패하면 `event=cold_reinit source=http_replay reason=... detail=...`의 `detail`로
원인을 구분합니다. `redirect`는 공식 응답이 다른 경로로 보냈다는 뜻이고, `client_error`·`server_error`·
`unexpected_status`는 상태 코드 계열, `service_unavailable`은 503, `transport`는 네트워크 실패,
`oversize_body`는 응답 크기 초과, `page_limit`은 페이지 순회 한도 초과입니다. 이 값은 운영 진단용 분류일 뿐
URL·쿠키·토큰·응답 본문을 담지 않습니다.

**1.5.35부터 저장한 요청의 재전송은 기본으로 꺼져 있습니다.** `KORAIL_BROWSER_HTTP_REPLAY_ENABLED`가 `false`이면 요청을
저장하지 않고 매번 브라우저에서 조회합니다. 2027년 1월 1일 00시 53분에 새 대기 화면의 조회가 성공하고 0.03초 뒤 다음 조회가
재전송으로 나가 `stage=http_replay trigger=marker_code_8003`으로 거절됐기 때문입니다. 자동 대기의 관측은 1.5.28부터 재전송을
쓰지 않으므로 속도가 달라지지 않습니다. `true`로 켜면 아래 두 간격 규칙이 적용됩니다. 첫 규칙은 이제 브라우저를 연 시각 대신
조회를 저장한 시각부터 셉니다. 간격을 지켜도 거절되지 않는다는 보장은 없습니다.

2026년 12월 19일 어댑터 로그 포렌식(t_3d9c9b56)에서 조회 성공과 `-8003` 제한이 교대로 발생하던 교차
패턴이 확인됐습니다. 형태 A는 콜드 스타트 브라우저 조회가 성공하고 리스가 설치된 직후 2~9초 뒤 첫
비브라우저 리플레이가 `marker_code_8003 stage=http_replay`로 제한되고, 형태 B는 동일 리스 위 약 2초
간격의 연쇄 조회 중 간격이 좁은 호출 한 건이 같은 마커로 제한되는 모습이었습니다. 두 경우 모두 인증
유지 세션(login_failures=0)에서 발생했고, 사용자 지시(12-19) "시간 단위 스로틀은 우리 지침의 지향성이
아니다"를 근거로 리플레이 호출 페이싱 가드들을 들였습니다. 가드는 리스 설치 시각(직전 브라우저
비즈니스 호출의 앵커)을 기준으로 ① 리스의 첫 리플레이는 `KORAIL_BROWSER_REPLAY_FIRST_SEARCH_MIN_AGE_SECONDS`
(기본 30초) 미만, ② 동일 경로의 직전 리플레이 대비 `KORAIL_BROWSER_REPLAY_MIN_CALL_INTERVAL_SECONDS`
(기본 10초) 미만이 되면 리플레이 호출을 보류하고 `event=replay_paced reason=first_replay_too_early|
call_interval fallback=browser`를 남깁니다. 보류된 호출은 같은 요청 안에서 사용자 동급의 브라우저
조회로 관측을 끝내므로 좌석 조회는 성공하고 계정은 동결되지 않습니다. 관측 1건의 비용은 replay 약
1초에서 브라우저 약 20초로 늘어나는 트레이드오프이며, 두 값은 각각 0~600초·0~300초 범위이고 0이면
해당 가드를 끱니다. 매니저 기본값은 0(비활성)이고 운영 값은 사이드카 런타임의 환경변수 배선이
주입합니다. 이 가드는 조회 단계 제한을 조회 쿨다운으로 수렴시키는 12-19 개정(앞단 '보호 표면' 단락)
과 함께 작동하며, 로그인 제출 실패·로그인 시도 중 보호 신호 전용인 공유 승격 계약은 바꾸지 않습니다.

2026년 12월 21일 t_353ee16f(리플레이 패스치 부활)에서 위 가드의 앵커 의미 결함이 수정됐다. 관측
루프가 공식 조회를 반복할 때마다 리스가 새 앵커로 재설치되면서 첫 리플레이 연령 가드가 영구 미달
(24.4시간 관측 `search_succeeded` 0건, `lease_created`가 호출 수와 1:1)되는 데스스크루였다. 이제
유효한 기존 리스(TTL·사용 잔여 모두 남은) 위의 재설치는 원 캡처 시각 앵커(`created_at`)·직전 호출
시각(`last_call_at`)·사용 회수(`searches_started`/`replay_calls`)를 보존하고
`event=lease_anchor_preserved`를 남긴다. 캡처 자료는 방금 끝난 공식 조회 것으로 새로 설치되고, TTL
만료·사용 한계 도달 시에는 기존대로 새 세대가 시작된다(보존은 '유효' 리스 한정). 두 가드 값(30초/
10초)과 범위는 변하지 않으며, 수정 후 첫 리플레이는 원 캡처 이후 30초가 지난 시점부터 다시 발화한다.

`관측 지연` 안내의 유예는 30초에서 300초로 넓혔습니다. 관측 목표는 관리자가 설정한 주기인데 replay를 쓸 수
없을 때는 조회 1건에만 16~20초가 들어, 노선·날짜 그룹이 몇 개만 돼도 정상 동작 중인 감시가 목표보다 수십 초
늦습니다. 2026년 9월 18일 표본에서 그룹 3개·조회 16~20초·정상 지연 50~200초를 확인해 이 값을 정했습니다.
이 안내는 여전히 거친 정체 감지 신호이며, 그룹 수가 크게 늘면 유예를 다시 조정해야 합니다.

2026년 8월 13일 SRT sidecar 파일 로그 표본에서는 기존 8초 caller timeout 88건이 모두 실제 provider의
late success로 끝났고, timeout 뒤 완료까지 중앙값 2.455초·최대 11.621초였습니다. 한 대표 흐름도 공식 queue
통과 뒤 전체 8.485초에 성공해 caller보다 약 0.485초 늦었습니다. 이는 외부 30초 HTTP 실패가 아니라 내부
budget이 정상 queue 시간을 먼저 끊은 사례였습니다. 이에 먼저 기본 budget을 25/35초로 정렬하고, caller
deadline으로 source cooldown을 열지 않으며, 시작 전 만료 작업을 폐기하는 계약을 추가했습니다. 같은 날 Oracle
배포에서는 최신 이미지가 실행 중이어도 기존 `.env`의 명시적 8/30초가 새 기본값을 덮어써 전체 약 14.4초의 정상
queue·조회가 8초에 먼저 끊기는 현상을 다시 확인했습니다. 현재 기본 계약은 60/90초와 300초 execution lease이며,
기존 `.env`에 두 timeout 키가 있으면 값을 함께 갱신한 뒤 전체 서비스를 재생성해야 합니다. 이 표본은 기존 장애
원인과 late 종료를 확인한 근거이고 새 배포의 실제 혼잡 시간대 correlation 동작 확인을 대신하지 않습니다.

KORAIL 정기점검 시간에는 성공 경로 스모크를 반복하지 않습니다. 공식 HTTPS KORAIL host의
`rejectservice_job.html` 또는 결과 행 없이 `서비스 일시중지`와 `승차권 예약 및 발매서비스` 문구가 함께 보이면
점검·서비스 장애로 즉시 닫습니다. sidecar 로그는 원문 URL·본문을 남기지 않고
`outcome=provider_unavailable stage=<closed-stage> trigger=maintenance_page|service_outage_page
cooldown_seconds=<seconds>`만 기록합니다. 안내 본문의 종료시각은 파싱하지 않으며
`SEAT_STATUS_PROVIDER_UNAVAILABLE_COOLDOWN_SECONDS`(기본 300초)의 제한된 provider-wide cooldown 뒤 한
요청만 복구 probe로 허용합니다. 이미 browser gate에 기다리던 서로 다른 query도
hold를 다시 확인해 `event=provider_query_skipped reason=queued_provider_cooldown`으로 끝나야 합니다.

sidecar는 이 전용 오류에만 기존 호환 503 body `source_unavailable`과 숫자형 `Retry-After`를 함께 보냅니다.
main API는 두 근거가 정확히 맞을 때만 별도 Redis key `korail-browser-outage`에 같은 TTL의 provider hold를
기록합니다. 일반 503·DOM timeout은 계속 exact query별 30~300초 backoff이고, 과거
`korail-browser/source_unavailable` 값도 전역 장애로 되살리지 않습니다. worker는 outage hold를 조회 전과 첫
실패 직후 확인해 남은 KORAIL 그룹을 같은 시각까지 미루며 오류 관측·예약 후보를 만들지 않습니다. 관리자
상태의 공개 cause는 보호조치가 아닌 기존 `source_unavailable`이며 화면에는 `일시 불가`와 `조회 대기`로
표시합니다. cooldown 중에도 서로 다른 query의 `provider_query_started`가 반복되면 구 이미지 혼재, Redis 연결,
sidecar/API의 hold 전파 로그를 확인하고 수동 반복 조회로 우회하지 않습니다.

v1.2.4부터 Pydoll의 실제 공식 검색 XHR·Fetch에서 확인한 HTTP 500~599도 같은 조회 대기 정책을
사용합니다. `KORAIL Pydoll business response failed` 로그에는 HTTP 상태·resource 종류·행 수만 남고,
상위 조회 로그에는 `outcome=provider_unavailable stage=business_response trigger=business_server_error`가
기록됩니다. 코레일 결과 화면이 ‘운행 열차 없음’을 표시하더라도 이 네트워크 실패를 실제 열차 부재로
해석하지 않습니다. 공식 HTTPS 호스트의 `/web_s/` 요청만 해당하며 사진·폰트 등의 500은 검색 장애로
승격하지 않습니다. 운영사 내부 장애나 서버 IP 제한을 확정한 것은 아니며, 실제 복구는 대기 해제 뒤
한 번의 공식 조회에서 열차·좌석 결과가 돌아오는지 확인합니다. 일반 타임아웃의 조건별 backoff는 그대로입니다.

계정에 저장된 `last_auth_status=authenticated`는 마지막 인증 확인의 기록입니다. 현재 sidecar의
`session_state`·`locally_reusable`·generation도 함께 확인해야 합니다. 코레일 보호 응답으로 keepalive
로그인이 정지되면 정지 기록이 저장 상태를 같은 쓰기로 `provider_blocked`로 강등하고 자동 예매 게이트를
닫습니다. 저장 상태에 `authenticated`가 떠 있다는 사실만으로 보호가 해제되었다고 판단하지 말고
`/api/v1/provider-runtime-status`의 `protection_halted`와 sidecar 세션 상태를 함께 확인합니다. 저장된
상태가 인증 완료여도
현재 세션이 `auth_required`이면 공식 예약 내역에 접근할 수 있다는 뜻이 아닙니다. 공식 확인이
`official_read_unavailable`로 끝나면 예약 부재로 확정하거나 결과 불명 제약을 직접 해제하지 않습니다.
실제 예약 재검증은 현재 공식 예약·발권 내역 확인, 기존 대기의 승인된 rearm, 새 공식 좌석 관측,
단일 child 예약, 공식 미결제 예약 확인 순서로 진행합니다. 서버와 별도 DB를 사용하는 로컬에 새 대기를
만들어 기존 제약을 건너뛰지 않습니다. 로컬에서 좌석 조회가 성공했다는 사실도 서버의 예약 성공 증거로
사용하지 않습니다.

설정의 `로그인 확인 후 저장`은 기존 입력과 같은 값을 다시 저장해도 계정 generation을 증가시킵니다.
기존 세대를 유지하는 인증 확인은 정상 API의 provider session manager가 저장된 값을 내부에서
사용하는 경로이며, 설정 화면에는 비밀번호 조회나 세대 유지 수동 재검증 버튼이 없습니다.
별도 Pydoll Chrome에서 사용자가 직접 로그인한 결과도 서버에 저장된 비밀번호의 동일성이나
자동 로그인 성공을 증명하지 않습니다. 기존 UNKNOWN의 같은 세대 재승인이 필요한 진단에서는
로그인 화면의 성공, 저장 계정의 인증 상태, 현재 adapter의 generation을 각각 확인합니다.

2026년 10월 10일 Windows 호스트의 새 임시 Chrome 154에서 production과 같은 문자별 key event,
입력값 exact 검증과 일반 버튼 클릭을 수행한 단일 비교도 HTTP 200 JSON `macro_err1` 보호 응답으로
끝났습니다. 같은 PC의 사용자 소유 일반 Chrome은 비밀번호 관리자 자동입력으로 로그인할 수 있었고
읽기 전용 점검에서 현재 `로그아웃` control을 확인했습니다. 이 차이는 기존 사용자 profile·세션·
비밀번호 관리자·비자동화 상태를 함께 포함하므로 단일 원인을 추정하지 않습니다. 다만 Docker 격리와
아이디·비밀번호 입력 방식은 원인에서 제외합니다. production은 이미 문자별 key event와 제출 전 exact
값 검증을 사용하므로 이 증상에 `fill`/`type` 전환을 적용하지 않습니다.

호스트 비교의 초기 `submit_actionability` 시간 초과는 별도 CDP 세션의 `Debugger.enable` 직후
Playwright DOM 명령이 멈춘 진단 충돌이었습니다. `Network.enable`만 사용하면 동일 버튼은 빈 폼·더미 입력·
실제 입력 모두 actionability를 통과했습니다. 이 중간 실패를 공식 버튼 가림이나 KORAIL 보호 판정으로
해석하지 않습니다. 사용자 profile·쿠키 복사, `navigator.webdriver` 은폐 또는 엔진 순차
변경으로 보호 조건을 탐색하지 않습니다. 1.2.22부터 앱이 소유한 브라우저 이미지에 한국어 폰트와
브라우저 언어를 추가하고, Pydoll 내장 humanize로 로그인 키 간격과 마우스 경로를 사람 입력 범위에
가깝게 맞춥니다. 외부 입력 흉내 도구나 다른 브라우저 엔진으로는 탐색하지 않습니다.

- **제거 — `KORAIL_BROWSER_CDP_STEALTH`:** Compose와 `.env.example`에서 빠졌습니다. 기존 `.env`나
  프로세스 환경에 남은 값은 무시합니다. 이 키를 바꿔도 경고나 기동 오류가 나지 않으며 동작도 바뀌지 않습니다.
- **고정 — 문서 시작 등록 비활성:** Pydoll은 문서 시작 스크립트를 등록하거나 회수하지 않으며 탭별 등록
  식별자도 추적하지 않습니다. 기존 비활성 INFO 문구는 예전 로그와 같은 기준으로 검색할 수 있도록 남겼습니다.
  이 기록은 폐기한 환경변수를 읽었다는 뜻이 아닙니다.
- **유지 — 현재 문서 로그인 진단:** `KORAIL_BROWSER_LOGIN_DIAG`는 로그 표시만 바꾸는 설정이 아닙니다.
  켜면 새 탭이나 로그인 페이지 이동 후, 제출 직전과 제출 실패 등에서 현재 문서에 진단용 코드를 실행하고
  `KORAIL LOGIN DIAG stack-stealth` INFO를 남깁니다. 기본값 `false`에서는 이 추가 진단을 실행하지 않지만,
  별도의 페이지 환경·설치 프로브와 기존 포렌식은 유지합니다. 진단 결과를 인증이나 보호 해제의 근거로 쓰지 않습니다.

문제를 조사할 때는 기존 마스킹 로그와 격리 테스트부터 확인합니다. 추가 진단은 리드가 승인한 범위에서만
한시적으로 사용합니다. 설정을 바꾸기 전에 승인 범위를 확인하고, 변경 후에는
`docker compose -f compose.yml --profile experimental-rail config --quiet`로 설정을 검증합니다. 환경변수
변경은 승인된 절차에서 어댑터를 재생성해야 반영됩니다. 단순 재시작으로는 새 값을 읽지 않습니다. 추가 진단이
끝나면 승인된 이전 설정으로 복원합니다. 진단을 위해 실제 로그인 제출을 반복하거나 대기 시간을 건너뛰지 않습니다.

로그인 결과의 `auth_required`만으로 비밀번호가 틀렸다고 판단하지 않습니다. 2026년 10월 1일 실제
입력 일치·버튼 가림 없음·준비 GET의 정상 JSON 응답 뒤 로그인 POST 500이 서버·로컬 Docker·Windows Chrome에서
확인됐지만 v1.2.5에서는 최종 결과가 인증 필요로 축약됐습니다. v1.2.6은 정상 화면의 로그인 제출 직전에
관측을 시작하고 공식 POST의 `loadingFinished`를 확인한 뒤에만 추가 공식 인증 확인을 수행합니다.
v1.2.10은 버튼 한 번에서 발생하는 최대 8건의 업무 요청을 구분해 모두 정상 완료될 때까지 기다립니다.
인증 헤더나 세션 응답을 기다리는 중 새 요청이 생기면 내부 그룹 revision으로 해당 결과를 버립니다.
같은 await 안에서 새 요청이 완료돼도 이전 결과를 재사용하지 않으며, 관측 불가 상태를 비밀번호 오류로
분류하지 않습니다. 공식 세션 확인의 기존 1회 제한은 유지합니다.
이미 선택된 로그인 방식과 빈 입력칸은 다시 클릭하거나 초기화하지 않으며, 제출 전 저장값과의 일치를 확인합니다.
요청의 HTTP 오류·전송 실패·시간 초과·관측 불명은 `source_unavailable:login_response`로 구분하고,
명시적인 호출 제한·보호·점검 신호는 기존 안전 경계를 우선합니다. 관측은 요청 식별자만 메모리에 보관하고
주소·본문·쿠키·브라우저 오류 원문을 기록하지 않으며 성공·실패·취소·탭 교체 때 callback을 정리합니다.
실제 제출 뒤 실패에는 내부 응답의 `failure_kind=provider_submission_failed`와
`retry_after_seconds`를 전달합니다. 계정 유지 작업은 이를 로컬 어댑터 오류의 5~60초 재시도로 처리하지
않고 같은 generation에서 최소 300초, 반복 실패 시 최대 900초를 기다립니다. 첫 복구의 즉시 재시도도
이 간격을 건너뛰지 않습니다. 이 상태는 비밀번호 거절이나 보호 차단을 확정하지 않습니다.

`KORAIL login submission unavailable` 로그의 `state`·`failure`·`status`를 함께 확인합니다.
`failed / http_error / 500`은 공식 POST의 HTTP 오류이고, `failed / timeout`은 완료 응답을 확인하지 못한
상태입니다. v1.2.9까지 `ambiguous / ambiguous`는 여러 공식 POST만으로 발생할 수 있었습니다.
v1.2.10에서는 요청 식별자 누락이나 관측 상한 초과를 뜻합니다. 정상 완료된 여러 요청도 별도 공식 인증
근거가 없으면 로그인 성공으로 인정하지 않습니다. 불명 상태는 비밀번호 오류나 HTTP 500을 뜻하지 않습니다. 서로 다른 실패가 기존에는
모두 `stage=login_response`로 기록됐으므로 이전 로그만으로 세부 원인을 확정하지 않습니다.
설정의 철도 계정 카드 상단에서 중립색인 `이전 로그인 성공`은 저장된 확인 이력입니다. 현재 세션을
재사용할 수 있는지는 아래 `서버 로그인`에서 별도로 확인합니다.
이 변경은 실제 로그인 500의 원인 해결을 보장하지 않습니다. 현재 공식 세션 신호와 로그인 제출의 응답을 함께
확인해야 하며, 공개 열차 조회의 성공도 로그인 성공을 대신하지 않습니다. 자세한 비교는
[로그인 CDP 점검 기록](INCIDENTS.md#2026년-10월-1일--실제-로그인-제출과-cdp-응답을-비교한-결과)을 참고하세요.

서버 로그인 상태 조회에 실패하면 이전 응답을 버리고 `상태 확인 실패`를 표시합니다. 단, 앞서 확인한 보호 정지가
풀렸는지 알 수 없을 때는 `보호 해제 미확인`이 우선합니다. 순서가 뒤바뀐 응답이나 로그아웃·화면 종료·정기 조회
중단 뒤 늦게 도착한 응답은 현재 상태에 반영하지 않습니다. 정상 응답으로 현재 계정에 쓸 수 있는 세션을 확인한 뒤에만
`재사용 가능`을 다시 표시합니다.

관리자용 `GET /api/v1/provider-runtime-status`는 예열 결과와 세션 재사용 상태를 알려 줍니다. 자동 로그인 대기는
세션 상태와 별도로 계산합니다. 어댑터의 세션 상태를 읽지 못해도 HTTP 200 응답에 `state`가 `stale`,
`local_reuse_remaining_seconds`가 `null`로 담기며 대기 정보는 유지됩니다.

보호 정지나 보호 해제 미확인 안내가 우선하는 경우를 제외하면 계정 카드는 다음과 같이 표시합니다.

- `stale`에서 남은 유지 시간이 `null`이면 `상태 확인 불가`, 0초이면 `로그인 유지 시간 만료`입니다. 단, 서버와 활성
  계정의 세대를 모두 알고 두 값이 다르면 `계정 변경 후 재확인`이 우선합니다.
- 로컬에서 재사용 가능한 `READY` 세션도 활성 계정의 세대와 일치하지 않으면 `계정 변경 후 재확인`입니다.
  연결하지 않았거나 사용을 중지한 계정이라 비교할 세대가 없으면 `계정 연결 후 확인`입니다.
- `next_login_attempt_seconds`가 양수이면 자동 로그인 대기 시간을 표시합니다. `login_gate.gate`가
  `provider_cooldown`이고 `login_gate.remaining_seconds`가 그 값과 같을 때만 `login_gate.reason`에 따라
  아래 표의 사유를 덧붙입니다. 예열 재시도 대기(`prewarm_backoff`)만 있거나 사유를 알 수 없으면 시간만 표시합니다.

| 자동 로그인 대기 코드 | 계정 카드 표시 |
| --- | --- |
| `provider_access_restricted` | `대기 사유: 접속 제한 또는 로그인 간격 조정` |
| `provider_unavailable` | `대기 사유: 철도사 서비스 일시 이용 불가` |
| `cooldown_store_unavailable` | `대기 사유: 로그인 제한 여부 확인 실패` |

첫 번째 사유에는 사이드카가 로그인 제출 간격을 조정하는 경우도 포함됩니다. 두 번째 사유에는 점검 안내(HTTP 200)나
로그인 오류(HTTP 5xx)도 포함되므로 연결 실패로 단정하지 않습니다. 이 표는 자동 로그인 대기 전용이며 예약 결과에는
적용하지 않습니다.

로그인 실패의 원시 진단이나 예외 원문은 응답에 포함하지 않습니다. 독립된 Python 프로세스에서 생성한 registry 값은
실행 중인 API의 상태가 아닙니다.
sidecar의 닫힌 `login submission unavailable at stage=login_response` 로그와 실제 반복 제출 시각을
함께 확인하고, readiness나 과거 인증 시각만으로 로그인 복구를 판정하지 않습니다.

`KORAIL login submission failure observation`은 실패 직후 같은 탭의 로그아웃 표시와
요청별 진단을 남깁니다. `header=present/absent/unavailable`은 당시 표시 상태이며,
`failure_layer`는 다음 관측 근거를 요약합니다. 이 값은 인증 판정이나 재시도 간격을 바꾸지 않습니다.
제출 실패 관측 줄 직후에는 같은 시도의 모달 DOM 관측 줄(`KORAIL login modal observation …`)이
남습니다(카드 t_a089ede3, 해부 보고서 §9-1 B3) — 실패 시점의 가시 모달 유무·계열·거부 코드
등급만 기록하고 모달 원문과 비밀값은 싣지 않습니다. 형식과 모달 경로 거절/와이어 무음(α/β)
판별 조인 규칙은 `docs/OBSERVABILITY_MARKERS.md` 카탈로그를 따르며, 이 줄도 판정·재시도
간격을 바꾸지 않습니다.

| `failure_layer` | 관측 근거 |
| --- | --- |
| `server_rejection` | 공식 보호 마커 또는 응답 오류 코드, 로그인 요청의 HTTP 오류. HTTP 200만으로는 거절로 보지 않습니다. |
| `browser_failed` | 확인된 거절 없이 Chromium 기동이나 브라우저와의 CDP 연결에 실패했습니다. |
| `network_failed` | 탐색 전송 오류, 관측한 POST의 전송 실패 또는 응답 미완료입니다. 코드만으로 DNS 등 세부 원인을 확정할 수 없습니다. |
| `page_load_failed` | 위 증거가 없고 로그인 화면·스크립트·컨트롤 또는 제출을 확인하지 못했습니다. 페이지 자체 장애를 확정하는 값은 아닙니다. |

`failure_layer=page_load_failed`이면 관측 직후 `KORAIL login page load forensics stage=... payload=...`
로그가 한 줄 더 남습니다(카드 t_fe9a7c4b, 채증 전용 — 판정·재시도 간격을 바꾸지 않으며 다른 계층에서는
기록되지 않습니다). payload는 세 가지 증거만 담습니다: 페이지 상태 프로브(URL은 `scheme://host/path`만 남기고
query·fragment 존재 불리언, `document.readyState`, 현재 문서의 탐색 유형과 경과 시간, 가시성 상태),
`Page.getNavigationHistory`의 이동 이력(항목 수·현재 색인·닫힌 전이 유형 목록·reload 항목 수·현재 항목 경로),
그리고 직전 입력 검증이 실패한 경우 대상 입력 재읽기(핸들 연결 여부, 새로 질의한 입력 개수, 값의 길이와
불리언 — 값 원문은 남기지 않음). 현재 문서의 탐색 유형 `reload`나 이력의 reload 항목은 "제출 직전 페이지가
리로드됐다"는 근거이고, 핸들이 분리된 채 새 입력이 비어 있으면 "페이지는 그대로이고 필드만 초기화됐다"는
근거이며, URL이 `/ticket/login`에서 벗어나면 리다이렉트 근거입니다. 프로브는 수동적 읽기인
`Runtime.evaluate`와 `Page.getNavigationHistory`를 각 최대 1회 보내고 Page domain을 켜거나 이벤트
리스너를 등록하지 않으며, 읽지 못하면 `capture_errors`의 닫힌 token으로 강등됩니다. 이 줄에도 비밀번호·
로그인 ID·query token 등 비밀 원문과 브라우저 오류 원문은 나타나지 않습니다. payload에는 또한
`issued_by_us`가 붙습니다 — 이 드라이버가 직접 issued한 이동(레이블·정규화 경로·채증 시점 기준 경과
밀리초, 최근 10건)만 나열해, 관찰된 이동을 우리 코드가 일으켰는지 페이지가 스스로 일으켰는지 구분합니다
(t_81565dc5 RE로 ~29초 재호출은 DynaPath발 리로드가 아님이 확인되어 기원 분리가 채증 목적에 추가됐습니다).
저널은 별도 증거 전용 시계를 사용해 대기 루프용 주입 시계를 소모하지 않습니다. 실채증 결과로 ~29초 주기
원인을 확정하는 판단은 배포 후 리드가 진행합니다.

제출 실패 시 요청 자체가 나가지 않은 경우와 요청은 나갔으나 관찰자 필터에 걸러진 경우를 구분할 수 있도록
관측 공백을 메웁니다(카드 t_f53ba897). 네 가지 증거 로그는 모두 INFO 수준이며, 기록에 실패해도
제출·재시도·인증 판정과 리소스 정리에 영향을 주지 않습니다.
증거 라인 4종이 추가됩니다:

- `KORAIL login observation armed callbacks=... network_owned=... debugger_owned=... async_stack_owned=... window_seconds=... tz=... profile_mode=... raw_capture=...`
  — 관찰자 등록이 끝나면 한 줄을 남깁니다. `window_seconds`는 제출 응답을 관찰할 수 있는 시간입니다.
  제출 기록 전후에 공통 보호 대기를 확인하고, 마지막 확인을 통과한 뒤 클릭 직전에 관찰을 시작합니다.
  따라서 저장소 응답을 기다려도 관찰 시간이 줄지 않습니다. 이 단계에서 보류되면 등록 로그가 있어도
  종료 로그에는 `armed=false`가 남고 버튼을 누르지 않습니다.
  등록 로그에는 네트워크 이벤트의 소유 여부와 실행 환경(`tz` 호스트 시간대 토큰,
  `profile_mode` 브라우저 프로파일 유형 토큰 —
  `dedicated_auto`·`dedicated_manual`·`ephemeral`·`other`)를 남깁니다. `debugger_owned`·
  `async_stack_owned` 필드는 t_4f4bb04c부터 프로덕션 관찰 창이 CDP 디버거 도메인을 켜지 않는다는
  불변 증거로 상주합니다 — 항상 `false`이고 `true`가 보이면 계약 회귀입니다. 제거 근거는 제출 후
  내비게이션 창에서 디버거 첨부 중 관찰 소스가 사망한 현장 재현 4건(t_4f4bb04c)입니다. 소유자
  관찰자와 별개인 무필터 와이어 캡처(`raw_capture`)의 오픈 결과는 토큰으로 기록합니다(`armed`·
  `unavailable`·`connect_failed`·`enable_failed`·`register_failed` 등). 원시 캡처는 같은 페이지 타깃에 대한 두 번째 CDP 연결로
  `Network.requestWillBeSent`·`loadingFinished`·`loadingFailed` 세 이벤트만 세고, 탭에 CDP 주소 속성이
  없거나 연결·활성에 실패하면 위 토큰으로 강등될 뿐 등록을 실패시키지 않습니다. 활성화가 CDP 오류
  응답 봉투(`error` 키)를 받아도 예외로 승격하지 않고 `enable_failed` 토큰으로 기록합니다.
- `KORAIL login observation window flow=... result=... ticks=... probes=... duration_ms=... last_poll_state=... armed=... raw_requests=... accepted=... dropped_type=... dropped_host=... dropped_method=... excluded_other=... snapshot_reads=... last_poll_failure=...`
  — 인증 대기가 끝날 때(성공·실패·취소 포함) 한 줄을 남깁니다. 관찰자를 연 뒤 클릭 호출이 실패하거나
  취소되어 인증 대기에 들어가지 못해도, 관찰자를 닫기 전에 같은 형식으로 한 줄을 남깁니다. 이때
  `result=aborted:<예외종류>`, `ticks=0`, `probes=0`, `duration_ms=0`, `last_poll_state=unpolled`로
  표시하고, 그때까지 관찰자가 받은 요청과 필터 드롭은 그대로 집계합니다. `ticks=0`만으로 요청이 나가지
  않았다고 판단할 수 없습니다.
  클릭 직전의 `hit`는 좌표가 버튼에 맞았다는 뜻입니다. 브라우저가 마우스 버튼을 누르거나 떼는 명령을
  거부하면 `login_submit` 단계에서 중단하고 다시 클릭하지 않습니다. 이미 관찰한 403·429는 클릭 오류나
  기한 만료보다 우선해 각각 보호와 호출 제한으로 처리합니다.
  `snapshot_reads`가 `ticks`보다 작더라도 마지막 읽기가 실패했거나 탭이 종료됐다고 단정하지 않습니다.
  취소뿐 아니라 문서 전환 중에도 차이가 날 수 있습니다. 제출 요청을 관찰한 뒤 문서의 실행 컨텍스트가
  사라지면 같은 탭에서 기존 기한 안에 한 번만 더 읽습니다. 새 탭으로 옮기거나 제출을 반복하지 않습니다.
  다시 읽은 페이지나 HTTP 200 응답만으로는 인증을 확정하지 않습니다. 문서를 다시 읽는 동안 관찰 창이
  닫히거나 제출 요청 그룹이 바뀌면 이전 대기를 중단합니다. 헤더나 공식 세션 확인 결과도 같은 창과 요청
  그룹에서 기한 안에 받은 것만 사용합니다. 기한이 지났다는 이유만으로 로그인 거절로 판단하지 않습니다.
  반대로 인증 헤더가 없고 기한 내에 공식 세션 조회로 로그아웃을 확인했다면, 진단용 응답 본문을 읽는 동안
  기한이 지나거나 본문을 읽지 못하더라도 `auth_required`로 처리합니다. 관찰자와 창, 요청 그룹이 그대로이고
  일반 확인 모드(`standard`)를 유지할 때만 해당합니다. 보호 응답이나 호출 제한은 계속 우선합니다.
  이 조건에서 다음 페이지를 정상적으로 읽는 도중이나 읽기 전후의 대기 중에 기한이 지나도 판정은 같습니다.
  앞서 같은 탭에서 문서를 한 번 복구했는지는 영향을 주지 않습니다. 페이지 읽기 자체가 실패한 경우와는 구분합니다.
  공식 로그아웃을 확인한 직후 진단을 시작할 때 이미 기한이 지났다면 응답 본문을 요청하지 않습니다.
  이때도 앞서 확인한 로그아웃은 같은 조건에서 유효합니다.
  `last_poll_failure=missing`은 제출 요청을 관찰하지 못했다는 뜻이며, `none`은 마지막으로 읽은 실패 사유가
  없다는 뜻입니다. `probes`는 공식 세션 확인 시도 수입니다.
  요청 카운터는 관찰자가 받은 요청 클래스 이벤트 전부에 대한 기존 3단 필터
  (타입→공식 오리진→메서드) 처리 결과입니다. `raw_requests`에는 관찰을 시작하기 전이나 기한이 지난 뒤에
  처리한 이벤트도 포함될 수 있습니다. 드롭 카운터가 양수이면 필터에서 제외한 이벤트가 있습니다. `raw_requests=0`이면
  이 관찰자가 받은 요청 이벤트가 없습니다. 실제 전송 여부는 이 수치만으로 판단하지 않습니다.
  관찰자는 제출 창이 열린 뒤 받은 대상 요청의 ID를 즉시 등록하고 발신 증거를 그 자리에서 인라인
  분류합니다. 응답과 전송 완료·실패는 같은 요청에 기록되고 403·429는 즉시 반영합니다. t_4f4bb04c로
  프로덕션 경로의 발신 스택 조회(디버거 왕복)는 제거됐습니다 — 늦게 도착한 비동기 부모 링크는
  미완결 증거로 남고 인증 판단의 근거가 되지 않으며, 한 창에서 분류된 근거는 다른 창으로 넘어가지
  않습니다(창 격리 가드는 유지).
  `result`는 첫 토큰 우선이며 `deadline_reached`·`authenticated`·`auth_required`·
  `aborted:<예외종류>` 값을 가집니다. 이 줄도 판정 기준을 대신하지 않는 채증입니다.
- `KORAIL login observation raw capture outcome=... requests=... official_post=... completed=... latency_max_ms=... buckets=... buckets_truncated=...`
  — 원시 와이어 캡처가 열린 경우에만 정리 시점에 남습니다. 무필터 총 요청 수, 공식 오리진 POST 수,
  완료 응답 수, 최대 지연 밀리초(`-`는 미측정)와 엔드포인트 버킷 JSON(최대 24행)을 담습니다. 버킷 키는
  (CDP 자원 타입, HTTP 메서드, 호스트, 개수) 토큰뿐이며 경로·query·헤더·본문·요청 식별자는 어떤 필드에도
  남기지 않습니다. 캡처 핸들 해제(프라이빗 CDP 소켓과 수신 태스크)는 정리 보장 코루틴 안에서
  수행하므로 클라이언트 중단처럼 호출자 취소가 정리에 들어오는 경로에서도 유출되지 않습니다
  (리뷰 라운드2 F1 — 이 경로가 치르는 대가는 증거 라인 스킵뿐입니다). 실패는 라인 자체의 토큰으로
  강등됩니다(`outcome=not_started`·`closed_before_open` 등) — 원시 클로즈의 자식 전용 취소는
  라인을 스킵할 뿐 정리를 중단시키지 않으며(리뷰 라운드2 F2), 진짜 호출자 취소만 그대로
  전파됩니다.
- `KORAIL login observation buffer crosscheck outcome=... observer_raw=... buffer_requests=... discrepancy=... top=...`
  — 콜백 등록과 원시 캡처 준비를 마친 뒤 기준 스냅샷을 찍고, 정리 보장 코루틴에서 네트워크 이벤트를
  끄기 전에 종료 스냅샷을 찍습니다. 비교할 수 있을 때 `observer_raw`는 두 스냅샷 사이에 실행을 시작한
  요청 콜백의 수입니다. pydoll은 콜백 실행 전에 이벤트를 버퍼에 저장하므로, 기준 스냅샷에 이미 들어 있던
  이벤트는 콜백 실행이 늦더라도 교차검증에서 제외합니다. 별도 지표인 `window.raw_requests`의 집계 범위는
  그대로입니다. `buffer_requests`와 `top`은 원본 버퍼에서 롤오버를 확인하고 기준 길이 이후 구간을
  잘라낸 뒤, 정확히 `Network.requestWillBeSent`인 이벤트만 집계합니다. `Network.requestWillBeSentExtraInfo`는
  집계하지 않습니다. 스냅샷 읽기의 `BUFFER_READ_TIMEOUT_SECONDS`(1초)는 `asyncio.wait_for`의 취소 요청
  예산입니다. 취소에 응답하지 않는 게터까지 1초 안에 완료된다는 뜻은 아닙니다.
  `outcome`은 `compared`·
  `evicted`(버퍼가 기준 길이보다 짧아져 슬라이스 불가하거나, 벤더 상한 포화·비로그 기준점 이동으로
  롤오버 경계가 불신됨 — 리뷰 라운드2 F3)·`read_failed`(버퍼 읽기 실패·예산 초과·자식 전용
  취소 — `CancelledError`가 `BaseException`이라 기존 예외 경계를 못 잡던 결함, 리뷰 라운드2
  F2 — 이 경우에도 정리는 계속되고 진짜 호출자 취소만 전파됩니다)·`unavailable`(버퍼 접근
  불가)이고,
  `discrepancy=true`는 두 카운트가 다르다는 뜻입니다. 종료 직전 버퍼에는 들어왔으나 콜백이 아직 시작하지
  않은 요청 때문에 차이가 날 수 있습니다. `buffer_requests>0`인데 `observer_raw=0`이라면 콜백 미수신을
  의심할 수 있으나, 이 수치만으로 콜백이 멈췄다고 단정하지는 않습니다.
  포화 deque는 길이가 불변이라 시작·종결 길이 비교만으로는 롤오버를 못 봅니다 — 창 시작 스냅샷의
  첫 항목(비로그 기준점)이 교체됐거나 시작 길이가 벤더 상한에 도달했으면 `evicted`/`discrepancy=-`로
  표시합니다. 기준 스냅샷이 비어 있고 종료 버퍼가 상한에 도달한 경우에도, 첫 항목으로 롤오버 여부를
  확인할 수 없으므로 같은 토큰을 남깁니다. 보조 이벤트가 실제 요청을 밀어냈을 때 거짓 일치를 막습니다.
  판별은 이 줄과 원시 캡처 요약이 함께 뒷받칠 때만 확정하고, `window` 줄 단독은 후보 분류로만 씁니다.
  `top`은 위와 같은 비민감 엔드포인트 버킷 JSON(최대 8행)입니다.

창 시각은 페이지 로드 포렌식과 같은 증거 전용 시계를 쓰고 대기 루프의 주입 시계를 소모하지 않습니다.

`KORAIL login submission emission evidence flow=... handler=... verified_handler_requests=... pinned_callsite_requests=... classified_submission_requests=... capture_requests=...`
— 제출 관찰 창을 연 시도에서 정리가 끝난 뒤 한 줄을 남깁니다. 기존 요청 관측만 사용하며 페이지 함수나
리스너를 바꾸지 않습니다. `handler=observed_in_request_stack`은 수집이 완료된 요청 발신 스택에
검증된 메인 번들의 `handleLogin` 프레임이 있었다는 뜻입니다. `pinned_callsite_requests`는 검증된
번들의 공개 키 조회·제출 호출 지점이 확인된 요청 수이고, `classified_submission_requests`는 기존
분류기가 로그인 제출로 분류한 요청 수입니다. 공개 키 조회만 관측되면 두 수가 다를 수 있습니다.
발신 카운터는 로컬 Chromium의 CDP 요청 발생 시각이 `arm()`과 콜백 진입 사이에 있고 같은 창인
요청만 셉니다(t_4f4bb04c 이전에는 비동기 스택 해석이 끝난 뒤에도 같은 창인지 다시 확인했습니다 —
프로덕션 경로에서 디버거 왕복이 사라져 그 재확인은 의미가 없게 됐습니다). 단조 시각(`timestamp`)과
Unix 시각(`wallTime`)이 모두 이 구간에 들어야 합니다. 먼저 발생한 요청의 콜백이 늦게 시작되거나
시각을 확인할 수 없으면 발신 증거에 넣지 않습니다.
기존 요청 진단·분류와 `window`·버퍼 집계는 이 조건에 영향을 받지 않습니다.
`capture_requests`는 병행 캡처에서 본 모든 요청 수(`-`는 미측정)로, 로그인 요청 수가 아닙니다.
두 관측 창의 시작·종료 시점은 같지 않습니다. 취소가 정리 중에 다시 들어오면 이 줄은 생략될 수 있습니다.

`handler=unknown`은 미호출이 아닙니다. 요청 없이 끝난 핸들러 실행, 번들 변경, 발신 스택 누락은 이 줄로
구분할 수 없습니다. 요청 수가 0이어도 사이트 보호 개입이나 클릭 미스를 확정하지 말고, 계측 ①의
원시 캡처·버퍼 교차검증과 `t_6af54778`의 클릭 적중·입력 유지·클릭 후 DOM 기록, 실패 시점
모달 DOM 관측 기록(`t_a089ede3`)을 함께 확인합니다.
t_4f4bb04c 이후에는 공식 보호 래퍼를 경유한 제출 요청의 발신 스택 증빙이 원래 `unresolved`로
읽히는 것이 정상이므로, `handler=unknown`과 발신 카운터 0을 단독으로 결함 증거로 쓰지 않습니다.
제출 판정 후보는 와이어 내용 정체성인 정확한 로그인 필드셋으로 고릅니다 — 페이로드가 없는
부트스트랩 행(강등 포함)은 후보에서 빠지고, 확정 행이 유일할 때만 응답 본문 판독 경로가 열립니다
(단말 관찰 행에서 확인). 확정 행이 없는 창에서는 깃 이슈 #16 폴백이 동작합니다 — 로그인 제출
형태일 수 있는 행(페이로드가 부분 `partial_login` 또는 확장 `login_with_additions` 필드셋이고
역할이 부트스트랩·통합 확인·상충 증빙이 아님)이 후보가 되어, 실운영 코레일 DynaPath 로그인 POST가
일부 필드셋만으로 관측되어 창이 `missing`에서 타임아웃하던(HTTP 503 `stage=login_response`)
흐름도 확인 신호를 받습니다. 확정 행이 둘 이상인 모호한 흐름과 폴백 후보가 둘 이상인 흐름은
모두 검증 불가(`unavailable`)로 남습니다. 후보가 없는 창은 미스(`missing`)로 남고 프로브 게이트는
닫힌 채 유지되며, 발신 카운터는 동기 스택 증빙이 관측되는 직접 호출 제출만 반영합니다.

DynaPath 설치 상태는 자산 저널과 설치 프로브에서 각각 확인합니다. 아래 두 기록은 로그인 문제를 조사할
때만 사용하며 인증 판정이나 재시도 간격에는 영향을 주지 않습니다. `x-dynapath-deferred`가 없다는 사실만으로
래퍼 설치 여부나 로그인 실패를 판단하지 않습니다.

`KORAIL dynapath asset journal flow=... payload=...` — 두 로그인 내비게이션 동안만
`Network.requestWillBeSent`를 수동적으로 청취하고 URL **경로**에 `dyna`가 포함된 요청(최대 24건, 도착
순서)만 기록합니다. 항목은 host, 경로(query 제외, 240자 절단), `query_present` 불리언, 자원 유형 token,
내비게이션 시작 기준 경과 밀리초뿐이며, 자산 URL의 query 원문은 어떤 필드에도 남지 않습니다. 필터는
모듈 파일명이 아니라 경로에 `dyna` 포함만으로 걸쇠를 잡습니다 — 로더 파일명은 세대에 따라 로테이션
(`…41P.js` → `…Y1BB.js`, 동일 세대 내에서는 고정, t_0252daec ④ 실측)되어 파일명 키걸림은 로테이션에
깨집니다. 이 줄의 자산 목록에 로더 항목이 없으면 '로더가 요청되지조차 않았다'(분기 ①)는 근거이고,
dynaPath.do 응답과 로더의 배열 순서는 로드 순서 근거입니다. Network domain이 꺼져 있던 경우에만 켰다
끄고, 리스너 등록·내비게이션·플러시 실패는 예외를 던지지 않고 `capture_errors`의 닫힌
token(`observer_setup_failed`/`navigation_failed`/`observer_teardown_incomplete`)으로 강등됩니다.

`KORAIL dynapath install probe flow=... payload=...` — 로그인 페이지 내비게이션 직후 수동적
`Runtime.evaluate` 프로브 1회를 보내 닫힌 결과만 남깁니다: `dp_typeof`(`window.dp`의 typeof, `readonly`는
getter 보호를 구분한 값), `XMLHttpRequest.prototype`의 `open`·`send`와 `window.fetch` 각각의
`present`/`arg_count`/`to_string_length`/`native` 조(함수 원문 문자열은 남기지 않음), `window`에 노출된
`dyna*`·`dp*` 모양 키의 식별자 이름만(최대 12개, 값 원문 없음). 셋 다 `native=true`이고
`dp_typeof=undefined`면 '랩퍼 미설치'(분기 ①) 근거이고, 어느 하나 `native=false`가 보이면 설치 후 장식
조건 미통과(분기 ②) 쪽으로 방향이 기웁니다. 프로브 실패는 payload에 `install_probe_unreadable`
token만 남기고 로그인 동작에 무영향입니다.

같은 설치 프로브 줄의 `site_fingerprint`는 로그인 페이지를 새로 연 시도에서만 기록합니다. 추가 요청
없이 현재 문서의 스크립트 요소와 리소스 타이밍 항목을 각각 최대 128개 읽습니다. 공식 CDN의 메인
번들 파일명에서 해시 앞 8자리(최대 8개)를, DynaPath 로더 파일명에서는 알려진 계열(`41p`, `y1bb`,
`other`)만 남깁니다. 전체 URL·쿼리·로더 파일명은 내보내지 않습니다. `null`은 미측정, 빈 목록은
표본 범위에서 일치 항목을 찾지 못했다는 뜻입니다. `truncated=true`면 일부만 읽었습니다 — 고유 해시
앞자리를 8개를 넘는 만큼 생략했거나, 리소스·스크립트 항목이 128개를 넘어 뒷부분을 읽지 못한 경우를
모두 포함합니다. 지문은 원격 객체에 `type: "object"`가 명시되고 그 값이 매핑인 CDP 평가 응답에서만
읽습니다. 응답이 평탄화됐거나 타입 지정이 누락·`null`·불일치하면 지문은 미측정(`null`)으로 남깁니다.
같은 응답에서 설치 필드를 판독하는 기존 규칙은 그대로 둡니다. 두 목록은 배포 상관 분석에 쓰는
단서이며, 로드 성공·실행 여부·검증된 버전을 뜻하지 않습니다. 새 페이지를 열지 않는 인플레이스
시도에는 이 지문을 추가하지 않습니다.

같은 줄에는 페이지 환경 수치 `env` 필드도 함께 남습니다(t_d4c8a242): `has_focus`·`visible` 불리언,
가시 상태일 때만 측정한 2초간 rAF 콜백 수 `raf_count`와 간격 평균·최댓값(`raf_mean_ms`·`raf_max_ms`),
그리고 513ms `setTimeout` 4회 사슬의 실제 간격 `timer_deltas_ms` — 이 셋은 41P 피드가 수집하는
자동화 감지 후보(rAF 기아, focus 비트, 하트비트 클래밍핑; t_0252daec)와 백그라운드 재로그인 조사에서
반복 지목된 환경(t_b4602fc5)을 그대로 겨냥합니다. 숫자와 불리언만 남기고 비밀 원문은 없으며, 측정
불가·시간 초과 시에는 `env: null`과 `env_probe_unreadable` token만 남고 설치 증거와 서로 독립적으로
무영향입니다. 환경 측정 자체는 약 2.1초(백그라운드 스로틀링 탭에서는 약 4초)가 걸리고 최악에는 8초에
시간 초과로 끝납니다 — 로그인 내비게이션 직후에 추가되는 유일한 지연이며 제출 판정은 이 값을 읽지
않습니다. 이 8초 예산은 설치 프로브의 ≤2초 예산과 분리해 호출 지점에서 명시적으로 전달하며, 2.1초
실지연으로 재현하는 회귀 테스트가 못을 박습니다 — 두 예산을 합치면 프로브의 4×513ms 사슬이 끝나기
전에 잘려 매 로그인에서 `env`가 `null`이 됩니다.

두 줄의 `flow=` token은 제출 목적을 구분합니다(`background` = prewarm·keepalive 등 백그라운드 재로그인,
`required` = 저장(verify-login)·예약 직전 로그인, `unknown` = 목적 바인딩 밖). 같은 token은
`KORAIL login submission failure observation`과 `terminal observation` 줄에도 붙어, t_fe9a7c4b의
`request_dynapath_deferred` 분류와 결합하면 prewarm 실패 표본과 저장 성공 표본에서 장식이 각각 어떻게
다른지 분리 대조할 수 있습니다. 운영 쿼리·함수 원문·비밀 원문은 두 줄에 나타나지 않으며, 실채증으로
①/②를 확정하는 판단은 배포 후 prewarm을 재실행하는 리드가 진행합니다.

브라우저 환경 기준선(t_d4c8a242)은 네트워크를 차단한 테스트 컨테이너의 `about:blank`에서 1회 측정해
카드에 기록했습니다(포커스·가시성 있음, rAF 120회/2초에 평균 16.67ms·최대 19.5ms, 500ms 타이머 4회의
실제 간격 500.1~500.2ms) — 스로틀링 없는 기준 수치이며, 이 기준으로만 운영 페이지의 환경이나 보호
응답의 원인을 판단하지 않습니다. 같은 측정식은 위 설치 프로브 줄의 `env` 필드로 운영 로그인 내비게이션
직후에도 배선되어 있고(타이머는 41P 하트비트 주기인 513ms), 운영 페이지의 실제 `env` 값은 배포 후
prewarm 재실행으로 채증합니다(리드 수행). 운영사의 보호 모듈 내부 데이터는 수집하지 않습니다.

로그인 제출 경로는 컨트롤 탐색 직전과 입력값 검증 직전에 로그인 탭을 pydoll 공개
`Tab.bring_to_front`로 활성화합니다(카드 t_f1dcf1fe). 백그라운드 탭은
`document.visibilityState=hidden`으로 로그인 폼을 재렌더해 입력값을 사라지게 하며, t_fe9a7c4b
실채증(1건)이 이 지점을 가리킵니다. 활성화 시도마다
`KORAIL login tab activation observation stage=... payload=...` 로그 한 줄이 남습니다. payload는
닫힌 필드만 담습니다: 관찰 지점(`pre_control_scan`/`pre_value_attestation`),
`activated | failed | timed_out | no_seam`, 활성화 직전·직후 즉시 재측정한 가시성 상태와
`hidden_to_visible` 불리언.

pydoll은 CDP error 응답을 예외로 던지지 않고 그대로 반환하므로, 드라이버는 `bring_to_front`의
반환값을 검사하여 `error` 필드가 있거나 비정상적인 반환이 있으면 `failed`로 기록하고, 정상
응답만 활성화된 것으로 간주합니다(카드 t_c49fbbe9). 활성화 여부가 불확실하면 자격 증명 제출
단계로 넘어가지 않습니다. `failed`·`timed_out` 상황이거나, 활성화 직후 재측정 결과가 여전히
`hidden`인 경우(`hidden_to_visible=false`) 모두 POST와 클릭을 건너뜁니다. 컨트롤 탐색 직전에
건너뛴 제출은 기존 `login_method_tab` stage로, 입력값 검증 직전에 건너뛴 제출은 기존
`login_input_mismatch` stage로 기록하며, 새로운 stage 코드는 생성되지 않고 입력 재실행이나
강제 재시도도 수행하지 않습니다(입력 방식·재시도 정책·게이트 불변). 다만 `visible→visible`은
탭이 이미 전경에 있었다는 뜻이므로 활성화 실패의 근거가 아니라 정상적인 진행입니다. 재측정이
`None`으로 읽히지 않은 것 또한 실패 근거가 아니라 측정 불능 상태이므로, 이전과 마찬가지로
입력값 검증이 fail-closed 방식으로 처리됩니다. "측정 불가(`visibility_after=null`)"와
`hidden_to_visible=false`는 구분해야 합니다. 전자는 프로브(probe) 자체가 실패한 것이고, 후자는
활성화 후에도 전경 전환이 되지 않았음이 확인된 것입니다. 활성화 집합은 시도 단위로 정리되어
이전 시도의 `tab_activation`이 다음 시도의 채증에 섞이지 않으며, 해당 제출이 실패하면 그 시도의
집합만 `page_load_failed` 채증 payload의 `tab_activation` 필드에 병합됩니다. 배포 후에도
`hidden_to_visible`이 계속 `false`이라면 활성화로 인한 foreground 전환이 안 되는 것이지,
전환되었음에도 값이 사라지는 것이 아닙니다. 후자의 경우라면 `tab_activation`의
`visibility_after=visible`과 `input.fresh_value_length`의 조합이 새로운 근거가 됩니다.

`public_callsite`는 확인된 공개 번들의 정확한
호출 위치에만 맞춥니다. 공개 파일은 검증한 CDN host·port·path로 비교하고 query 원문은
버립니다. `initiator_public_frames`에는 공개 source ID·query 존재·줄·UTF-16 열만 최대
8개 남기며 잘림·잘못된 좌표는 불완전한 initiator로 처리합니다.
`initiator_kind`·`initiator_frame_count`·`initiator_source_scopes`는 빈 스택과 등록되지
않은 스크립트를 구분하는 닫힌 관측입니다. 출처는 검증한 공개 번들·코레일 origin·
공식 CDN·제3자·빈 값/불명 범위만 기록합니다. 비동기 stack은 판정용 최대 64프레임과
출력용 공개 좌표 최대 8개를 구분합니다. `public_bundle_pin_drift`는 공식 CDN의 `/bundle/bundle.<hash>.js` 같은 해시 번들 프레임이 관측되었으나 그 해시가 분류기가 검증한 번들과 다를 때만 `true`입니다. 이 값이 `true`면 좌표 기준 판정은 무력화되며, 해시 문자열이나 URL은 남기지 않고 불리언만 남깁니다. `request_security_header_names`는 요청 header 이름에서 닫힌 목록(`m-token`, `x-dynapath-m-token`)의 존재만 기록하고 값은 남기지 않습니다. 이름이 없는 빈 목록과 header를 수집하지 못해 확인 불가한 `null`을 구분합니다. `request_dynapath_deferred`와 `response_dynapath_deferred`는 DynaPath 장식 header(`x-dynapath-deferred`)의 분류만 남깁니다: 순수 숫자값은 실값(`numeric:<숫자>`, t_81565dc5에서 날짜 비교 수치가 확인돼 판단 근거로 보존), 그 외 모양은 길이만(`opaque:<길이>`), header 수집 불가와 부재(`missing`)를 구분합니다 — 불투명 토큰 원문은 어떤 경우에도 남지 않습니다. `response_media`는 CDP MIME에서 JSON·HTML·
텍스트·기타·불명만 분류합니다. 완료된 단일 HTTP 200 JSON은 최대 64 KiB를 메모리에서
한 번 읽어 허용된 인증 결과와 `macro_err1`만 판정한 뒤 폐기합니다. 로그에는 최대 두 단계·
32개의 필드 이름과 `accepted | rejected | challenge | protection | not_login_result | unavailable`
중 하나만 남고 값·본문·header·requestId는 남지 않습니다. `macro_err1`은 `protection`으로
변환해 `provider_access_restricted` 대기를 열며 인증 성공 근거로 사용하지 않습니다.
응답 값 중에서는 최상위 `errCode`만 영숫자·`_.-` 32자 이내일 때 `response_err_codes`에 남기고, 다른 모양은
`<unrecognized>`로 바꿉니다. 화면 마커가 먼저 걸린 보호 판정에서도 이미 받은 로그인 응답 본문을 닫기 전에
한 번 읽어 `KORAIL login protection response stage=... trigger=... response_auth_outcome=...
login_err_codes=('macro_err1',) screenshot=...`을 남깁니다. 세션 재사용 `loginCheck` 응답에 `errCode`가 있으면
`KORAIL login session probe response outcome=... login_err_codes=(...)`로 같은 값을 남깁니다. `errMsg`·
`errEngMsg`·`dynaPathResultCode` 같은 다른 값과 쿠키·token은 기록하지 않습니다. 최상위 `dynaPathResultCode`는 ASCII 숫자 1~4자리(선택적 `-` 부호)인 문자열이나 같은 범위의
정수만 `response_dyna_path_result_code`에 남기며, 그 밖의 값은 `<unrecognized>`로 바꿉니다. `-8002`가 서버 응답에 담겼는지 확인하기 위한 진단이며, 길이(`response_body_length`)는 디코딩한 본문의
바이트 수입니다. 본문 원문·헤더·요청 ID 값은 남기지 않습니다. 화면 마커가 먼저 걸린 보호 판정에서도 이미 받은
확인 결과는 `errCode` 유무와 관계없이 `KORAIL login session probe completed outcome=...`(`authenticated`,
`logged_out`, `source_unavailable`, `rate_limited`, `protected`)로 한 줄씩 남깁니다. 세션 재사용이 거부됐을 때
공식 로그아웃(서버 측 만료)인지 판독 불가인지 이 로그로 구분합니다.
요청 본문도 값과 필드 이름을 남기지 않고 부재(`absent`)·오류 모양(`invalid`)·미지 형식(`unknown_shape`)·무관(`unrelated`)·부분 로그인(`partial_login`)·추가 필드 포함(`login_with_additions`)·정확 로그인(`exact_login`)이라는 형태만 기록합니다. `unknown_shape`은 본문이 망가진 것이 아니라 형식 자체가 분류기 목록에 없다는 뜻으로, multipart 파일 항목이 닫힌 폼 필드 패턴을 벗어나거나 본문이 불투명한 값인 경우를 포함합니다. 64 KiB·32개 필드 초과, JSON이라고 선언되고 해석에 실패하는 본문, 닫지 못한 multipart 경계는 계속 `invalid`입니다. SPA의 multipart 요청은 64 KiB·32개 필드 이내에서 경계와
필드 이름만 확인합니다. 기존 필드에 `Device`·`Version`을 더한 정확한 집합은 `exact_login`입니다. 정확한 로그인 필드 집합을 실은 요청은 제출 형태(폼·JSON·multipart)나 검증된 공개 번들의 호출 위치와 무관하게 그 필드 집합만으로 완료된 HTTP 200 JSON 응답을 닫힌 인증 결과로 읽는 대상에 포함됩니다.
이는 관측용 분류이며, 제출하는 본문과 응답 판정은 변경하지 않습니다.

#### 로그인 보호 거절 증적

- `KORAIL Chromium launch argv`는 Pydoll이 `Popen`에 넘긴 실제 인자를 프로세스 생성 직후 한 번 기록합니다.
  알려진 실행 파일 이름과 허용한 플래그만 남기며 실행 파일 전체 경로·프로필 경로·프록시 값·그 밖의 인자는 가립니다.
  기동 계약 플래그(`--no-sandbox`, `--disable-blink-features=AutomationControlled`, `--no-first-run`,
  `--no-default-browser-check` 등)는 허용 목록에 있어 그대로 표시되므로 `-8002` 조사 시 플래그 유무를 이 로그로
  바로 확인할 수 있습니다. 인자 로그는 프로세스 생성 근거이지 브라우저 준비, 플래그 효과 또는 로그인 성공의 근거는 아닙니다.
- 1.5.33부터 로그인용과 열차 조회용 Chrome 모두 `--user-agent` 인자가 없습니다. 두 Chrome을 실제 리눅스 Chrome으로
  표시하며, 이 인자가 기록에 보이면 이전 이미지가 섞인 것입니다. 1.5.24~1.5.29와 1.5.31~1.5.32에는 두 Chrome에,
  1.5.30에는 조회용 Chrome에만 맥 표시가 붙었습니다. 컨테이너의 Chrome에는 소프트웨어 WebGL 인자
  `--use-angle=swiftshader`와 `--enable-unsafe-swiftshader`가 붙습니다.
  예매 단계는 로그인용 Chrome에서 열차를 다시 조회하므로 `-2000` 안내로 중단될 수 있습니다.
- 현재 브라우저 설정에도 12월 28일까지 조회 거절(`macro_err1`)이 이어졌습니다. 호스트 Chrome에서의
  수동 조회 성공만으로 운영사가 어느 조건을 검사하는지 확정할 수 없습니다.
  [12월 28일 조사 기록](INCIDENTS.md#2026년-12월-28일--시간표가-보이지만-korail-좌석-조회가-계속-제한됨)을 참조하세요. 열차 조회
  폼 상호작용(역·날짜·인원 설정과 조회 클릭)은 조회 POST 이전 구간에 `Runtime.enable`을 보내지 않고 폼 값 읽기·
  pre-POST 스냅샷·시간 캐러셀 상태 읽기는 `DOM`/`Input` 도메인으로 수행합니다. 다만 DOM 읽기 실패 시에는 script
  폴백으로 강등됩니다(`pre_submit_snapshot`→`_port._snapshot`, `read_control_state`→`execute_script`) — 폴백에서도
  `Runtime.enable`은 미발송이지만 `Runtime.evaluate`가 재유입될 수 있습니다.
  공지 분류기(`search_notice`)의 `Runtime.evaluate`와 pydoll 요소 조회·클릭 내부의 `Runtime.evaluate`/`callFunctionOn`은
  잔존합니다(도메인 enable 없음). 1.5.33부터는 실제 Chrome의 역·날짜·시각 입력을 유일한 DOM 요소에
  연결된 접근성 트리 값으로 확인하며, 날짜 적용 뒤에도 요청값 캐시만으로 일치 판정을 내리지 않습니다. 승객 표시는
  가시 컨트롤이 유일할 때만 인정합니다. 실제 코레일 화면의 접근성 구조와 UI 시각 클릭의 안정성은 아직
  미검증입니다. 결과 수신은 기존 네트워크 응답 캡처를 유지합니다.
- 1.5.33부터 조회 보호 로그에는 `marker_visibility=visible|css_hidden|unresolved`가 추가됩니다. 이는 마커를 본 뒤
  최대 0.5초 동안 계산 스타일과 레이아웃을 읽은 진단값이며 보호 판정·쿨다운을 바꾸지 않습니다.
  `visible`도 실제 화면의 모든 가림 상태를 증명하지 않고, 판독 실패·시간 초과는 `unresolved`입니다.
- 1.5.33부터 Pydoll·Playwright 조회 판독은 정확한 `CODE : -2000` 안내와 과거 열차 행이 함께
  있어도 그 행을 좌석 성공으로 반환하지 않고 `source_unavailable`로 종료합니다. 이 화면 문구만으로
  공식 업무 보호 응답을 확정할 수 없어 새 보호 쿨다운으로 승격하지 않습니다. 스타일시트에 숨은
  문구가 남을 수 있으므로 실제 표시 여부와 업무 응답의 일치성은 별도 확인이 필요합니다.
- 1.5.33부터 Pydoll 결과 대기 종료 로그 `event=search_response_diagnostic`은 한 대기마다 한 번
  비민감 카운터와 `rows`를 기록합니다. `observed/completed_json/unreadable/pending`과 `web_s_` 부분집합은
  공식 2xx XHR·Fetch 응답 후보의 **결과 대기 종료 시점** 수치이며 `completed_json`은 업무 성공이
  아닌 JSON 파싱 완료입니다. `macro_protection=True`만 기존 최상위 업무 보호 양성이고,
  `saturated=True`이면 64건 상한 때문에 `web_s_observed=0`도 실제 요청 부재를 뜻하지 않습니다.
  후보 필터 밖의 응답도 수치에 없으며 JS 다운로드·실행이나 서버 판정식은 확인할 수 없습니다.
  검색 세대가 바뀐 대기는 `result=stale_generation`만 기록합니다. 원문 URL·본문·헤더·쿠키·토큰은
  로그에 남지 않고, 이 진단은 보호 판정·쿨다운·재시도 정책을 바꾸지 않습니다.
- 1.5.33부터 탭 교체 경로는 이전 탭에서 늦게 도착한 네트워크 콜백을 현재 탭 증거로
  받아들이지 않습니다. 가짜 탭 회귀에서 교체 후 이전 콜백이 새 조회에 섞이던 상태를
  재현·수정했습니다. 실제 공식 조회의 복구 여부는 이 로컬 관측 경계 수정으로 증명되지 않습니다.
- `macro_err1`·`marker_code_8002` 등 기존 보호 판정이 발생하면 같은 공식 로그인 탭을 닫기 전에 현재 화면을 한 번 캡처합니다.
  비밀번호 표시 전환과 무관하게 아이디·비밀번호를 포함한 입력칸, 편집·임베드 요소는 가립니다. 입력값은 읽지 않으며,
  캡처 전후 마스킹을 확인할 수 없거나 탭이 응답하지 않으면 저장하지 않습니다. 추가 이동이나 로그인 제출은 없습니다.
- 저장 경로는 `APP_LOG_FILE`과 같은 디렉터리의 `login-protection-<KST 시각>.png`입니다. 컨테이너
  `/logs/korail-browser-adapter/`는 호스트 `logs/korail-browser-adapter/`에 바인드됩니다. 파일은 생성부터 `0600`이며,
  기본 최신 20장을 보존합니다(프로세스 환경 `KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION`, 1~100장).
  `screenshot=unavailable`이면 `KORAIL login protection screenshot outcome=...`에서 원인을 확인합니다.
  페이지 문구가 담긴 운영 자료이므로 파일을 외부 공유·로그 수집·백업에 포함하지 마세요.
- 로그인 없이 공개 화면 렌더링만 확인할 때는 새 임시 프로필을 쓰는 수동 진단을 한 번 실행합니다. 주소에 인증 정보나
  쿼리 문자열을 넣지 마세요. 운영 중인 계정의 실패 화면을 대신하는 검증은 아닙니다.

```bash
docker compose exec korail-browser-adapter python -m rail_waitlist.korail_page_screenshot_probe --url https://www.korail.com/ticket/login --output /logs/korail-browser-adapter/probe.png
```

`path_family=business_dynamic`이나 `handleLogin` 이름만으로 자격증명 요청을 확정하지 않습니다. 원칙은 검증한 현재 공개 번들의 정확한 `login_submit` 좌표와 완결된 initiator가 함께 있을 때 동적 경로를 `login_submission`으로 분류하는 것입니다. 예외적으로 경로가 검증되지 않고(`dyna_wrapper` 또는 `official_other`) 좌표 근거도 없을 때만, 완결된 initiator에서 관측한 `handleLogin` 프레임과 정확한 로그인 필드 집합 본문이라는 약한 증적 두 가지가 모두 일치하면 `login_submission`으로 분류합니다. DynaPath 계층이 로그인 wire 경로를 번들의 논리 경로와 다른 불투명한 경로로 우회시키고 번들 해시 교체는 좌표 기준선을 무력화하기 때문이며, 두 증적 중 하나가 없거나 initiator가 불완전하면 적용하지 않습니다. `/dynaPath.do`와 `/dyna/…` 토큰 스크립트 경로군은 `dyna_wrapper`로 기록하고 토큰을 포함한 경로 문자열은 남기지 않습니다. `terminal`은 HTTP 성공 여부와 별도로 통신 완료·실패·미완료를
나타냅니다. `evidence_complete=false`나 불완전한 initiator에는 역할 추정을 적용하지 않습니다.
과거 요청 묶음 500을 현재 로그인 endpoint의 결과로 소급하지 말고 회원 통합 확인 같은 후속 요청과
구분합니다. 별도 인증 GET이나 로그인 재제출을 만들지 않습니다.

장애 조사에서 사용한 별도 일회성 관측기는 기존 소유 Chrome의 완료된 HTTP 500 HTML 본문을 메모리에서 한 번 읽고 정해진 문구의 존재 여부만 남깁니다. 소켓 64 KiB·본문 32 KiB 상한, 세 개 CDP 명령과 연결 정리를 확인했으며 원문·URL·header·쿠키·식별자를 저장하지 않았습니다. Debugger를 활성화하거나 입력·탐색·새 공식 요청을 만들지 않았습니다. 코레일 표기나 검사 문구 부재만으로 오류 계층 또는 보호 조치 유무를 확정하지 않습니다. 이 별도 진단은 본문을 읽지 않는 위 제품 로그 계약을 바꾸지 않습니다.

v1.2.12에서는 서버·로컬 최신 이미지를 다시 빌드했습니다. 로컬은 장기 서비스 12개 healthy,
migration·log-init 종료 0, 실행 소스·웹 smoke를 확인한 뒤 전체 중지했습니다. 서버의 제한 관찰은
worker·scheduler·maintenance를 멈추고 API와 KORAIL adapter만 올려 한 번 진행했습니다. 2026년 10월 10일
17:25 KST의 실제 로그인 제출은 HTTP 200 JSON `macro_err1` 보호 응답으로 끝났고, 공유 대기가
`provider_access_restricted`로 열린 것을 확인한 즉시 외부 호출 경로를 다시 중지했습니다.
공식 인증·좌석 조회·승인된 예약은 복구되지 않았습니다. 현재 KORAIL `UNKNOWN` 99건은 완료 4건·만료
95건이며 모두 출발 시각이 지났고 pending은 0건입니다. 서비스 health와 테스트 통과를 서버의 실제 인증
성공으로 해석하지 않습니다.

최종 전체 프로필 재생성은 확인된 보호 판정의 900초 배포 안전 대기를 먼저 연 뒤 수행했습니다. 서비스
12개 healthy, migration·log-init 종료 0, 소스·웹 smoke 일치와 재생성 뒤 adapter 로그인 요청 0건을
확인하고 외부 호출 경로를 다시 중지했습니다. 이 안전 대기 재적용은 배포 중 startup 예열을 막기 위한
것이며 운영사 보호가 해제됐다는 판정이나 정상 인증 재시도가 아닙니다.

다음 개별 진단 전에는 서버의 철도사 호출 서비스를 격리하고 작업·철도 큐가 비었는지 확인합니다.
실행 직전 최신 예열 실패와 소유 진단의 종료 기록을 함께 확인합니다. 관측한 업무 5xx는 최소 300초,
보호·403·429는 최소 900초를 기다리고 설정된 대기가 더 길면 그 재개 시각을 적용합니다. 새 실패가
있으면 가장 늦은 재개 시각을 다시 계산합니다. 이 조건은 다음 진단뿐 아니라 caller·API를 다시 켜는
운영 복원에도 적용합니다. 별도 소유 진단 브라우저의 실패는 운영 공통 대기에 자동 전달되지 않으므로
소유 진단의 재개 시각도 따로 지켜야 합니다. v1.2.11 운영 호출의 인증·조회·예약은 아래 Redis 공통
대기를 확인합니다. 서비스를 재시작했다는 사실로 대기가 끝났다고 판단하지 않습니다.
10월 3일 전송 비교와 인증·조회 교차 차단 누락은 [장애 기록](INCIDENTS.md)에 남겼습니다.
저장 계정 generation 4는 보존하며 같은 값을 재저장해 세대를 바꾸지 않습니다.
예약 검증은 현재 공식 내역·같은 계정 generation·정상 rearm 조건과 새 공식 좌석 관측을 충족한
승인 대상만 한 번 진행합니다. 수동 브라우저의 빈 내역만으로 기존 재제출 차단을 해제하지 않습니다.
실험 결과·CI·배포 및 종료 근거는 [장애 기록](INCIDENTS.md)에 정리합니다.

#### 인증·조회·예약의 공통 대기 (v1.2.11)

API·worker와 공유 KORAIL 브라우저는 같은 Redis key
`rail-waitlist:korail:provider-admission:v1`를 확인합니다. 계정값·쿠키·응답 본문은 저장하지 않으며
닫힌 이유·UTC 종료 시각·실제 로그인 실패 횟수만 보존합니다. Redis 시각과 원자 갱신으로 더 늦은
종료 시각을 유지합니다. 실제 로그인 업무 5xx는 300→600→900초, 조회의 공식 서버 오류는 최소
300초입니다. 로그인 제출 실패·로그인 시도 중 보호 판정·예약 흐름의 보호 판정만 공통 대기를
열며, 매 승격 판정에는 KORAIL 공통 대기에 6시간→12시간→24시간 상승 하한을 적용합니다. 조회/
replay 단계의 보호·레이트리밋 판정은 공통 대기를 전혀 열지 않고 프로세스 로컬 조회 쿨다운
(보호 `SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS`, 기본·최소 60초 / 호출 제한
`SEAT_STATUS_RATE_LIMIT_COOLDOWN_SECONDS`, 기본 300초)과 재시도로만 처리한다(12-19 개정,
t_3d9c9b56 — 조회 성공과 제한이 교대로 재발해도 계정 동결·에스컬레이션·관측 목표 연기가
없어야 한다. 로그인 자체의 보호 신호 handling은 기존 계약 유지). 로그인·예약
진입점은 운영사 호출 한 건마다 `provider_call_id`를 각각 바인딩하므로 같은 운영사 호출 이벤트는 최대 한
단계만 상승하고 이미 상승한 단계를 내리지 않습니다(이중 게시는 더 긴 대기만 병합). 승격 단계는
`rail-waitlist:korail:protection-escalation:v1`에 7일간 영속되며 새 공식 인증 성공만 리셋합니다. 철도 계정을
연결 해제(DELETE)하면 대기·승격 단계·제출 마커가 함께 삭제돼 새 크리덴셜 저장이 이전 백오프로
지연되지 않습니다. 호출 제한은
`SEAT_STATUS_RATE_LIMIT_COOLDOWN_SECONDS`(기본 300초)를 따르며, 1.2.15부터 예전의 900초 하한은 쓰지 않습니다.
더 긴 설정이나 기존 대기는 줄이지 않습니다.
cache를 반환하기 전과 잠금·browser gate를 획득한 뒤, 세션 확인 실패 후 재인증하기 전에도 다시
판정합니다. 계정 변경·조회 성공은 대기를 삭제하지 않습니다. 새로운 공식 인증 성공은 로그인
실패 횟수와 보호 승격 단계를 초기화하고 남아 있는 대기는 유지합니다. 저장 record의 TTL은 실제 갱신 뒤 1일입니다.

로그인·예약 내부 DTO의 생략 결과는 `failure_kind=provider_cooldown`, 닫힌 `cooldown_reason`과
1~86400초의 `retry_after_seconds`로 실제 제출 실패와 구분합니다. 읽기 요청은 HTTP 503의 닫힌
이유와 `Retry-After`로 전달합니다. 이유는 `provider_unavailable`,
`provider_access_restricted`, `cooldown_store_unavailable` 세 가지입니다. 생략을 비밀번호 거절이나
새 제출 실패로 기록하지 않습니다. 저장 상태를 읽거나 검증하지 못하면 다음 공식 호출을 시작하지
않습니다. DOM·로컬 브라우저 시작·인증값 오류·caller 취소는 실제 공식 5xx 실패 횟수로 세지 않습니다.

Redis와 KORAIL adapter만 내부 `provider-state` 망으로 연결하고 브라우저를 PostgreSQL 망에 연결하지
않습니다. API·worker는 기존 Redis 연결을 빌려 쓰며 그 연결을 공통 대기 객체가 닫지 않습니다.
`infra/redis/provider-admission-entrypoint.sh`는 시작할 때마다 tmpfs에 비밀번호 hash로 제한 ACL을
재생성합니다. 이 계정은 위 key와 로그인 제출 시각 key `rail-waitlist:korail:login-submission:v1`과 보호 승격
단계 key `rail-waitlist:korail:protection-escalation:v1`의 `EVAL/TIME/HGETALL/HGET/HSET/PEXPIRE`와 연결 확인
명령만 사용할 수 있고, 계정 연결 해제 때 이 세 key를 한 번에 지우는 `DEL`만 추가로 허용합니다. 다른 key
접근이나 나머지 명령은 거부합니다. Redis
AOF에는 확인된 대기 상태와 마지막 제출 시각을 보존합니다. ACL은 Redis 시작 때만 다시 만들어지므로 이 key가
추가된 배포에서는 Redis 컨테이너도 재생성해야 합니다. 재생성하지 않으면 기록은 조용히 실패하고 비필수
로그인은 `cooldown_store_unavailable`로 계속 미뤄집니다(fail-closed).

production KORAIL sidecar의 `/readyz`는 매 요청마다 공통 저장소를 검사합니다. 정상 장애·보호
대기는 저장소가 동작하는 상태이므로 200을 유지하지만 공식 요청의 대기는 그대로 적용합니다.
저장소 연결 실패·ACL 권한 부족·비밀번호 설정 오류나 record 검증 실패는 no-store 503 `not_ready`입니다.
브라우저 준비 상태를 한 번 통과했어도 저장소 오류를 숨기지 않으며 복구 후 다시 확인합니다.
이 준비 상태의 정상 판정은 실제 코레일 로그인·조회 복구를 의미하지 않습니다.

저장 실패 중 관측한 최소 대기는 프로세스 메모리에 남겨 다음 접근 전에 Redis에 최댓값으로 복구
저장합니다. 저장이 확정되기 전 프로세스가 재시작하면 이 미저장 관측은 유실될 수 있습니다.
메모리 보존을 영속성 보장으로 해석하지 않으며 AOF의 재시작 검증도 확인된 저장만 증명합니다.
이 구간의 운영 복원은 최신 실패 기록의 재개 시각을 별도로 확인해야 합니다.

예약 실행 전 생략은 이번 최신 `PENDING`이고 진행·좌석·확인 근거가 없으며 계정 세대·작업·대상·시도가
그대로일 때만 정상 DB 잠금 안에서 해당 등록을 되돌립니다. 대기 후 새 공식 좌석 조회부터 진행합니다.
조건 불일치나 클릭 이후 불명은 `UNKNOWN`과 재제출 차단을 보존합니다. 최초 예약 확인이 생략돼도
성공으로 올리지 않으며, 후속 내역 확인의 생략은 확인 횟수나 공식 내역 근거를 소비하지 않고 다음
확인 시각만 늦춥니다. 기존 UNKNOWN/차단 각 4건은 이 수정으로 해제하지 않습니다.

격리 Redis에서 Lua 대기 정책·대기 단축 방지·인증 성공 시 횟수 초기화·AOF 재시작·제한 계정
재생성·다른 key 거부를 실제 확인했습니다. 운영 데이터 읽기·공식 철도 요청은 없었고 소유 fixture
자원을 정리했습니다. 관련 회귀·고정 Ruff 0.12.12 전체 API 검사·format ratchet·strict mypy 171개
파일을 통과했습니다. 웹 typecheck·982건 테스트·build·Sites 4건과 Compose 구성 검사도 통과했으며
구조 계약 회귀 수정 뒤 후속 전체 API 실행은 5,035건 통과·4건 skip·경고 1건으로 끝났으며 최종
readyz 코드 수정 전 수집한 범위입니다. 마지막 준비 상태 변경은 오류·복구 회귀 5건을 포함한
HTTP/core/runtime 46건으로 별도 검증했습니다.
최신 소스를 양쪽 사용 프로필 전체로 다시 빌드·강제 재생성했고 장기 12개 healthy·migration/log-init
종료 0·실행 소스 30개 hash·푸터 v1.2.11·제한 Redis 계정과 startup 오류 없음을 확인했습니다.
로컬 계정 세대 3·서버 세대 4와 기존 UNKNOWN/차단을 보존했고 새 예약 시도는 없었습니다.
로컬은 검증 후 전체 중지해 실행 0개이고 서버는 12개 서비스를 상시 운영합니다.

추가 요청 없이 정상 운영 로그에서 확인한 최신 서버 네이티브 로그인 오류는 2026년 10월 3일
04:24:07 KST(10월 2일 19:24:07 UTC)의 HTTP 500입니다. 이후 제한 Redis 계정의 읽기 점검에서
실패 횟수 3회·provider_unavailable·남은 대기 810초를 확인해 공통 900초 대기의 적용을 검증했습니다.
원래 결과 불명·차단 각 4건과 새 예약 시도·진행 중 등록 0도 DB에서 다시 확인했고 서버 서비스
12개·로컬 0개를 유지합니다. 추가 공식 요청은 없었습니다. 공식 인증·조회·자동 예약 복구는
아직 검증하지 않았으며 공통 대기 보강과
서비스 health는 근본 원인 해결을 증명하지 않습니다. 서버의 기존 일반 안내 허용 정책은
`KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED=true`로 적용하고 정규화된 실행값을 확인했습니다.
설정 변경 뒤 전체 profile의 config·build·강제 재생성과 12개 health·일회성 작업 종료 0·실행 소스
30개·푸터·제한 Redis 계정·기존 차단 4건 및 새 예약 시도 0을 다시 확인했습니다. startup의
traceback·Redis ACL·browser readiness 오류는 없었습니다. 로컬은 계속 실행 0개입니다.
이 설정은 기존 정상 안내 처리 정책을 활성화하며 미지원 대화상자·보호·결제와 예약 1회 경계를
바꾸지 않습니다. 실제 예약 흐름에서의 안내 처리 성공은 아직 검증하지 않았습니다.
출발 시각이 지난 10월 2일 승인 열차를 실행하지 않으며 새 대상과 공식 내역·fresh 좌석 근거가
확정된 뒤에만 정상 rearm과 결제 전 예약 검증을 진행합니다.

후속 익명 비교에서는 로컬 AMD64 브라우저를 서버의 같은 browser-egress 망에 CONNECT 방식으로
연결했습니다. TLS 내용을 해석하지 않고 고정 www:443만 연결하는 경계에서 일반 페이지 GET 200·완료를
확인했으나 외부 리소스 두 건이 실패해 검색 전에 중단됐습니다. 검색 제출·업무 POST·로그인·예약·계정
판독은 0이고 소유 브라우저·컨테이너·relay·SSH listener를 정리했습니다. 이 결과는 동일 검색 조건의
업무 응답 비교가 아니므로 네트워크 경로나 CPU의 원인 확정·배제로 사용하지 않습니다. 기존 오류 뒤
중단 정책을 유지하며, 이 비교를 완성하기 위해 요청 허용 범위를 임의로 넓히지 않습니다.

같은 ARM64 서버에서 AMD64 이미지를 진단할 때는 binfmt의 기존 등록·전역 상태와 새 등록의 소유
범위를 먼저 기록합니다. 운영 Compose의 platform이나 이미지를 바꾸지 않고 별도 컨테이너를
사용합니다. 태그 없는 archive는 OCI root·manifest·config/layers 원문 지문과 전송 지문으로
결박합니다. 저장소에 따라 서버 load의 ID가 config 지문일 수 있으므로 원래 대상 ID와 같다고
가정하지 않습니다. 로컬에서 확인한 이미지와 정확히 연결되는 서버 ID만 고정해 사용합니다.

먼저 계정·DB·Redis·로그 볼륨·공개 포트 없는 `network=none` 컨테이너에서 소스·버전·실제 브라우저
표준 기능과 정리를 확인합니다. 시작 실패나 연산 `unavailable`이면 공식 조회를 시작하지 않습니다.
실패 기본값을 비보안 문서·암호화·WASM 고장이나 공식 HTTP 500의 원인으로 해석하지 않습니다.
종료 뒤에는 정확히 소유한 임시 등록·자원만 정리하고 이전 binfmt 상태와 운영 상태를 다시 확인합니다.

2026년 10월 3일 이 선행 검사에서 AMD64 버전·소스 14개는 일치했지만 브라우저 시작이 실패해
공식 조회는 실행하지 않았습니다. 임시 등록·진단 자원을 정리하고 최근 인증의 900초 및 이전 소유
조회의 300초 대기 조건을 충족한 뒤 서버를 복원했습니다. 12개 서비스 healthy·migration/log-init
종료 0·소스와 웹 버전 일치·로컬 실행 0·기존 차단 보존을 확인했으나 02:36:48 KST 일반 예열은
다시 HTTP 500이었습니다. 이는 당시 수동 복원 절차의 확인이며 v1.2.11 공통 대기 구현·배포 검증과 구분합니다.

2026년 8월 13일 01:30~04:30 KST 점검에서 수정 전 배포본은 공식 페이지 이동을 약 28초 뒤
`outcome=source_unavailable stage=wait_result`로 닫았습니다. 01:30~02:17 KST의 DB에는 KORAIL
`ERROR / provider_unavailable` 관측 115건과 신규 예약 시도 0건이 기록되어 좌석 발견이나 예매로 잘못 전이하지
않는 fail-closed 동작은 확인했습니다. 반면 서로 다른 query별 backoff만 적용되어 02:05~02:17 KST에 실제 조회
시작 29건이 직렬로 이어진 것이 이번 provider-wide 분류의 직접 근거입니다. 점검 종료와 hold 해제 뒤에는 읽기
조회를 한 번만 실행하고 `provider_query_completed outcome=success`, fresh `official_provider` 관측과 신규 예약
시도 없음까지 확인하기 전에는 성공 경로 운영 검증을 완료로 표시하지 않습니다.

같은 날 03:14 KST에 위 분류와 전역 hold를 포함한 experimental profile 전체를 재빌드·재생성했고, migration과
log-init은 종료 코드 0, 장기 서비스 12개는 모두 healthy였습니다. 새 sidecar가 준비된 03:18 KST 이후 운영
KORAIL은 점검 페이지가 아니라 정상 공식 응답을 반환했고, `korail-official-page-browser` 관측과 성공 lifecycle이
기록됐으며 같은 구간의 신규 KORAIL 예약 시도는 0건이었습니다. 따라서 배포와 정상 응답 fail-safe는 확인했지만,
실제 운영 점검 페이지에서 `outcome=provider_unavailable`·`Retry-After`·`korail-browser-outage` TTL이 함께 열리는
live 경로는 재현하지 못했습니다. 이 경로는 fixture·동시 query 경쟁조건 회귀로만 검증된 상태이며, 다음 실제
점검에서 첫 분류 1회와 뒤따르는 skip을 확인할 때까지 성공 경로 1회 확인 항목과 구분해 미완료로 둡니다.

같은 날 04:40 KST에는 provider-wide hold가 이전 좌석 cache보다 먼저 적용되는 최종 안전 순서를 포함해 profile
전체를 다시 재빌드·재생성했습니다. migration·log-init은 다시 종료 코드 0이었고 장기 서비스 12개가 모두
healthy였습니다. 배포 뒤 KORAIL 공식 관측은 `AVAILABLE` 12건, `LIMITED` 7건, `SOLD_OUT` 29건,
`WAITLIST_AVAILABLE` 2건으로 정상 처리됐고 신규 KORAIL 예약 시도와 sidecar 예약 endpoint 호출은 모두 0건이었습니다.
정상 페이지가 반환됐으므로 `korail-browser-outage` key는 열리지 않았으며, 이 확인도 실제 점검 페이지의 live
분류·hold 검증을 대신하지 않습니다.

관리자 화면의 `설정 → 로그·진행 상태 → 최근 진행 기록`은 원시 관측 로그가 아니라 최근 24시간의 작업 흐름과
확인이 필요한 오류 중 최신 20건을 빠르게 확인하는 사건 중심 요약입니다. 전체 좌석 관측은 처리량·오류율·
신선도 집계에 계속 사용하지만, 최근 목록에는 좌석 조회 오류·확인 불가·자료 만료만 관측 행으로 표시하고
반복적인 매진·가용·잔여석 부족 관측은 제외합니다. 예매 시도 outcome, 공식 확인의 닫힌 진단 분류, 로그인 확인 필요, 운영사 요청 제한,
대기 상태 변경, 알림 전달, 결제기한 경과나 공식 미결제 보류 부재 뒤 감시 복귀·일회성 종료, 공식 결제 완료
확인은 계속 구분합니다. 근거가 있는 행에는 열차번호·KST 운행일 요일/출발시각·좌석등급을 표시합니다.
이 화면은 내부 watch/candidate ID, 노선 원문, provider 오류 원문과 outbox payload를 의도적으로 제외하므로,
더 깊은 장애 분석이 필요할 때만 아래 sanitized 서비스 로그를 함께 확인합니다. 계정 저장 요청처럼 영속되지
않은 HTTP 실패와 저장되지 않은 provider 세부 실패 사유는 목록에 항상 남지 않으며 추정하지 않습니다.

`서비스·데이터 상태`의 `작업 처리`·`일정 실행` 카드는 v1.3.1부터 Redis heartbeat를 따릅니다. worker는 태스크
전후(`task_prerun`/`task_postrun`)에, scheduler(celery beat)는 tick마다 자기 key
(`rail-waitlist:heartbeat:worker`, `rail-waitlist:heartbeat:scheduler`, TTL 120초)에 시각을 씁니다. API는 요약
요청 시 두 key를 읽어 120초 이내면 `정상`, 지나면 `지연`, 없거나 Redis 조회 실패·손상 값이면 `확인 불가`로
표시하며 정상으로 추정하지 않습니다. heartbeat 쓰기가 실패해도 예약·알림 처리는 계속되며 로그에만
`heartbeat 기록 실패`로 남습니다. 컨테이너 healthcheck(셀러리 ping·beat pid)와는 별개의 화면용 신호입니다.

### 예매 시도와 공식 결과 확인 진단

예매 장애는 `진행 단계`, `예매 명령의 terminal`, `읽기 전용 공식 확인`을 분리해서 봅니다.
`reservation_requested`는 예매 버튼 click 호출이 오류 없이 반환됐다는 뜻일 뿐, 예약이 성립했거나 결제보류가
생겼다는 뜻이 아닙니다. terminal이 불명확하면 같은 명령을 다시 보내지 않고 `UNKNOWN`으로 닫은 뒤 공식
예약 내역만 읽습니다. `INCONCLUSIVE`는 공식 목록에서 성공·부재 어느 쪽도 확정하지 못했다는 뜻이며 예매 실패,
결제 실패 또는 미결제를 뜻하지 않습니다.

REST의 `candidates[].latest_reservation_attempt`와 SSE의 `watch.reservation_result`,
`watch.reservation_reconciled`는 다음 provider-neutral 필드를 공통 운영 진단에 사용합니다.

- `result_reason_code`: 예매 명령 결과의 닫힌 원인 코드
- `confirmation_outcome`, `confirmation_observed_at`: 마지막 읽기 전용 공식 확인 결과와 관측 시각
- `confirmation_diagnostic_code`: `INCONCLUSIVE`를 공식 조회 불가, 계정 확인 맥락 불일치, 대상 기록 모호,
  공식 근거 부족, 과거·미분류로 나눈 닫힌 진단 코드. 다른 confirmation outcome에서는 비어 있어야 합니다.
- `reconciliation_attempt_count`, `next_reconcile_at`: 최초 확인 뒤 완료한 재확인 횟수와 다음 목표 시각
- `manual_check_required`: 미해소 `UNKNOWN`·보호 결과만 참이며 exact `confirmed_paid` 또는
  `confirmed_absent`가 있으면 거짓입니다. `exhausted_unresolved`는 참을 유지합니다.
- `automatic_reservation_retry_fence_reason`: REST와 `watch.reservation_reconciled`에서 confirmed-absent 자동
  복구 child까지 공식 부재로 닫힌 경우에만 `confirmed_absent_recovery_consumed`이며, 원시 episode
  lineage는 공개하지 않습니다. 최초 `watch.reservation_result`에는 이 사유를 추정해 넣지 않습니다.

재확인 SSE에는 적용 후 `outcome`, `payment_actionable`, 유효 `payment_deadline`과 재확인 대상 attempt의
시작·종료 시각, 진행 단계, 확인된 좌석도 함께 남습니다. `payment_actionable=true`일 때만 현재 결제 안내를
갱신합니다. 명시적으로 지난 최신 기한은 기존 미래 기한보다 우선하고, 기한 미제공 공식 보류는 결제 상태를
숨기지 않습니다. 단계·좌석은 event의 같은 attempt 값만 사용하며 같은 후보의 더 최신 attempt로 보충하지
않습니다. 저장 시각은 UTC offset을 포함해 전달하므로 offset 없는 시각이 보이면 구버전 event인지 확인합니다.

웹은 예약 전이 SSE의 payload `watch_id`와 `aggregate_id`가 같고 `candidate_id`가 canonical watch에 등록된
후보일 때만 알림을 만듭니다. 누락·불일치는 현재 선택 후보로 보충하지 않습니다. 다중 후보 홈 행의 최신 시도
상세도 attempt 소유 candidate ID와 provider가 정확히 일치할 때만 표시하고, 근거가 없으면 현재 행의 열차에
원인을 붙이지 않습니다. `confirmation_outcome=confirmed_paid`가 결제 attempt에 있으면 외부 watch 상태가 아직
`payment_required`여도 긴급 결제 카드와 공식 결제 CTA를 숨깁니다. 결제 완료 알림은 닫힌 terminal SSE 또는
canonical 상태 전이에서만 만들고 재확인 근거만으로 앞서 합성하지 않습니다.

`UNKNOWN`의 불명확 공식 확인은 최초 확인과 별도로 최대 6회 재확인합니다. 화면의 `6/6`은 예매 명령을 여섯
번 반복했다는 뜻이 아니라, 기존 attempt에 대해 읽기 전용 확인을 여섯 번 마쳤다는 뜻입니다. 원시 provider
reason·예외 문자열은 API, SSE, 알림과 DB attempt에 복사하지 않습니다. 화면과 설정의 `로그·진행 상태`는
`confirmation_diagnostic_code`를 다음처럼 안내합니다.

미래 결제기한이 있는 `PAYMENT_REQUIRED`도 최초 공식 확인과 별도로 기한 전 후속 읽기를 최대 6회 수행합니다.
첫 후속 읽기는 즉시 실행하고, 그 뒤에는 완료 횟수에 따라 30초, 30초, 2분, 3분, 5분 뒤에 실행합니다.
여섯 번째 뒤에는 기한 전 확인을 더 예약하지 않으며 기한 경계의 final read는 별도입니다.
기한 전 읽기는 attempt 자신의 보류가 끝나지 않았고(`post_deadline_reconciled_at` 없음) 자신의 결제기한이
지나지 않은 경우에만 실행합니다. 재시작 뒤 새 attempt의 보류로 watch가 다시 `PAYMENT_REQUIRED`가 되어도
이미 끝난 이전 attempt는 다시 읽지 않습니다. KORAIL 미결제 목록은 좌석을 주지 않으므로 기록된 결제기한과
다른(또는 기한이 없는) 보류는 같은 여정의 다른 예약으로 보고 `official_record_ambiguous`로 강등하며, worker
로그에 `event=reservation_confirmation_payment_deadline_mismatch`를 남깁니다.
새 예약이 없는데 자기 보류에서 이 로그가 반복되면 코레일 목록의 결제기한 표기가 바뀌어 읽지 못한 것일 수 있으니
미결제 목록 판독부터 확인합니다. 이때도 보류 상태와 재확인 간격은 바뀌지 않습니다.

- `official_read_unavailable`: 공식 내역을 불러오거나 응답을 신뢰할 수 있게 완료하지 못했습니다. 재확인
  횟수를 소비하지 않으며, 다음 확인은 시도 시작 뒤 경과 시간만큼(30초~15분, 결제기한이 더 이르면 기한) 뒤로
  예약됩니다. worker 로그에서 `reconciliation_attempt_count=0`이 유지되면서 `next_reconcile_at`이 점점
  멀어지는 것이 정상입니다. count 0·`next_reconcile_at` 없음·`last_reconciled_at` 있음인 과거 행은 마지막
  확인 뒤 15분이 지나야 다시 선택됩니다.
- `credential_context_mismatch`: 예매 시도와 공식 확인의 계정 generation·확인 맥락이 달라 연결하지 못했습니다.
- `official_record_ambiguous`: 비슷하거나 중복된 공식 기록 중 이번 시도에 속한 하나를 특정하지 못했습니다.
- `official_evidence_insufficient`: 공식 화면은 읽었지만 로딩·필수 표시·식별 근거가 부족해 상태를 확정하지 못했습니다.
- `unspecified`: 새 진단 코드 배포 전 이력 또는 알려지지 않은 미래 입력을 안전하게 표시하는 호환 분류입니다.

attempt의 최종 재확인 해소 상태는 `reconciliation_resolution`으로 따로 확인합니다.

- `confirmed_absent`: 공식 대상 부재가 연속 두 번 확인됐습니다. 이 확인보다 늦은 같은 후보의 공식
  `AVAILABLE`·`LIMITED` 관측에서 자동 복구 episode를 한 번 열 수 있습니다. 현재 시도의 공식 결과 확인은
  해소됐으므로 `manual_check_required=false`이며, 오래된 terminal 행을 live 목록에 계속 보존하지 않습니다.
- `exhausted_unresolved`: 여섯 번째 확인까지 결론을 내리지 못했거나 마지막 확인 한 번만 `NOT_FOUND`여서
  자동 부재 확정에 부족합니다. `next_reconcile_at`은 비우고 무한 확인을 중단합니다.

미결제 보류 종료 뒤에는 이전 정책의 자동 재예매 키와 새 좌석 관측 모두 사용자 승인 전 예매를 열지 않습니다.
작업의 좌석 감시가 재개된 경우 최신 `payment_hold_ended` 수동 승인 사유와 `manual_rearm_revision`을
확인합니다. 현재 보류를 확인한 요청만 승인하며, 오래된 화면에서 보내거나 확인 값이 없으면 HTTP 409를 반환합니다.

현재 `UNKNOWN` confirmation이 `INCONCLUSIVE`인 상태로 재확인을 세 번 마치면, 여섯 번째까지의 자동
read-only 확인을 계속하면서도 홈에 제한적인 사용자 재확인을 제공할 수 있습니다. canonical
`manual_rearm_reason=unknown_result_unresolved`와 `manual_rearm_available=true`가 함께 있는지 확인합니다.
사용자는 정확한 열차·운행일·출발시각·좌석등급의 예약 부재를 공식 앱·홈페이지에서 확인해야 하며,
`POST /watches/{watch_id}/reservation-rearm`은 운영사를 호출하지 않고 승인 marker와 즉시 좌석 관측 목표만
저장합니다. 승인 뒤의 새 공식 `AVAILABLE`·`LIMITED` 관측에서만 1회 claim하고, claim 직전 최신 attempt,
계정 generation, confirmation 상태와 관측 provenance를 다시 검사합니다. 이 fence는 후보별이 아니라 watch
전체 attempt를 읽으므로 한 후보의 미해소 `UNKNOWN`이나 exact 결제 완료 근거를 다른 후보의 더 늦은 attempt와
새 공식 가용 관측이 우회하지 못해야 합니다. 수동 복구는 유일한 source attempt를 가리키는 child episode로
한 번만 소비하고, 그 child가 다시 `UNKNOWN`이면 같은 예외를 연쇄 적용하지 않습니다. read model이 더 오래된
source attempt 하나에만 수동 권한을 투영한 경우 웹도 그 candidate context를 버튼·대화상자에 사용해야 하며,
둘 이상의 attempt가 권한을 주장하면 버튼을 숨겨야 합니다. source가 `confirmed_absent`로 해소된 뒤에는 다른
후보의 fresh 가용성이 정상 최초 episode를 열 수 있어야 하고, 같은 source 후보만 별도 confirmed-absent 복구
episode를 한 번 사용하므로 해소된 과거 행을 watch-global blocker로 계속 세지 않는지도 확인합니다.

예약 시도의 인증·보호 terminal은 영속된 `reservation_requested` 진행 단계를 먼저 확인합니다. 이 단계 전의
`AUTH_REQUIRED`·`PROVIDER_BLOCKED`만 pre-dispatch 인증 실패로 남겨 재인증 뒤 `auth:` episode를 열 수 있습니다.
단계 뒤의 같은 terminal이나 최초 공식 확인 신호는 attempt를 `UNKNOWN`으로 보존하고 watch·계정을
`auth_required`로 멈춥니다. 동일 credential generation을 다시 인증해도 다음 작업은 기존 attempt의 read-only
reconciliation이어야 하며 새 reserve 호출은 0건이어야 합니다. legacy post-dispatch 인증 행도 이 진행 근거가
있으면 `UNKNOWN`으로 정규화하고 claim 경계가 예약 재전송을 거절하는지 확인합니다. 다만 같은 최초 확인에서
provider별 exact `CONFIRMED_PAYMENT_REQUIRED`·`CONFIRMED_PAID`를 얻었다면 이 양성 근거가 terminal의 인증·보호
신호보다 우선하는지 함께 확인합니다.

외부 KORAIL·SRT adapter가 정상 반환한 `FAILED`는 예약 명령 전달 전 종료가 확인된 결과여야 합니다. adapter
호출 자체에서 timeout·transport·5xx·응답 검증 예외가 탈출하면 sidecar가 명령을 받은 뒤 응답만 유실됐을 수
있으므로 main API는 이를 `UNKNOWN/PROVIDER_UNAVAILABLE`로 저장하고 최초 공식 확인과 bounded reconciliation을
실행해야 합니다. KORAIL wire에서 `reservation_clicked=true`와 `reservation_requested_at=null`처럼 부분 click
근거만 남아도 같은 전달 가능성으로 취급합니다. 이 경우 `FAILED`로 낮추거나 자동으로 다시 예약하지 않습니다.

`0040_legacy_failed_unknown`은 이 계약 도입 전에 저장된 외부 KORAIL·SRT의 완료된
`FAILED/PROVIDER_UNAVAILABLE` 중 credential generation은 있으나 공식 확인·재조정 근거가 없는 행을
`UNKNOWN`으로 바꾸고 즉시 재확인을 예약합니다. worker를 drain한 뒤 migration을 먼저 적용하며, 이 보수적
정규화는 중복 예매 fence를 제거하지 않도록 downgrade에서 되돌리지 않습니다. 구버전 image로 복귀해야 하면
코드만 되돌리지 말고 배포 전 검증 백업을 복원합니다.

재확인 중 `AUTH_REQUIRED` 또는 `PROVIDER_BLOCKED`가 나오면 예약 상태 evidence 횟수는 증가하지 않습니다.
attempt의 원래 outcome·reason과 confirmation provenance는 보존하되 같은 credential generation의 계정을
인증 필요 상태로 원자적으로 멈추고 모든 수동 승인 marker를 지웁니다. 최신 `UNKNOWN`을 확인하던 활성 watch는
`auth_required`로 전이하지만, `PAYMENT_REQUIRED` watch는 사용자가 기존 결제 CTA와 기한을 잃지 않도록 상태·후보·
공식 인계 정보를 그대로 보존합니다. 운영사 계정의 동일 generation이 다시 인증된 뒤에는 공식 내역 읽기만
재개하며 `auth:` 예약 episode를 만들지 않습니다. 새 credential generation으로 교체됐다면 과거 attempt의
자동 재확인이나 예약을 재개하지 않습니다. 이미 `auth_required`·`provider_blocked`인 계정은 reconciliation
selector와 최종 잠금 경계에서 모두 제외되어 provider I/O가 반복되지 않아야 합니다.

provider 호출이 끝나기 전에 사용자가 watch를 삭제한 경합에서는 watch aggregate를 완전하게 다시 잠글 수
없으므로 watch 전이와 outbox를 합성하지 않습니다. 다만 같은 credential generation의 `AUTH_REQUIRED`·
`PROVIDER_BLOCKED` 근거는 provider 계정 행에 별도로 커밋되어야 합니다. 이후 같은 운영사의 다른 watch에서도
인증 복구 전 provider I/O가 0건인지 확인하고, 삭제된 watch용 결과 event가 새로 생겼다고 기대하지 않습니다.

공식 좌석 조회가 오래 걸린 경우에는 조회를 시작한 시각이 아니라 provider 예약 attempt를 claim하기 직전
시각으로 출발 여부를 다시 확인합니다. `actual_departure_at → estimated_departure_at → scheduled_departure_at →
departure_at` 순서의 최신 근거가 그 검사 시점에 이미 지났다면 attempt와 provider 예약 호출이 모두 0인지
확인하고 후보·watch를 만료 처리합니다.

재확인 중 exact `CONFIRMED_PAID`가 나오면 `PAYMENT_REQUIRED` watch를 `COMPLETED`로 끝냅니다. 모든 `UNKNOWN`은
`unknown_result_follow_up`으로 읽되, 좌석 상관이 없으면 음성 근거만 수용하고 결제완료·결제보류 응답은
`INCONCLUSIVE`로 강등합니다. `reservation_requested` 뒤 모든 승객의 비공개
`confirmation_correlation_seats`가 정확히 남은 경우에만 양성 근거를 받을 수 있습니다. KORAIL은 브라우저 보존 상태의 상관 좌석과 유일한
공식 발권 카드의 여정·객실·호차·좌석이 모두 일치한 paid 결과만 완료로 인정합니다. KORAIL 미결제 목록은
좌석등급·호차·좌석을 주지 않으므로 보류 확정이나 `reserved_seats` 승격에 사용하지 않습니다. SRT는 단발 예약
결과가 반환한 모든 승객의 정규화된 호차·좌석이 `UNKNOWN` fence에 보존된 경우에만 공식 record의 여정·객실·
인원·좌석 집합까지 비교합니다. 유일한 paid record는 완료로, 사용 가능한 unpaid 보류는 결제 필요로 확정하고
그때만 상관 좌석을 `reserved_seats`로 승격합니다. 불확실한 상관값은 공개 REST·SSE·UI와 outbox payload에
노출하지 않으며, 좌석 상관 근거가 없는 과거 KORAIL·일반 SRT `UNKNOWN`에 소급 적용하지 않습니다. 허용된
완료에서도 원래 outcome·reason은 감사 이력에 보존되고, 화면의 수동 확인과 재시도는 즉시 숨깁니다.
active pre-reservation의 `SCHEDULED`·`OFFICIAL_WAITLIST`·`SEAT_FOUND`·`RESERVING`에서 exact paid를 적용하면
서버가 먼저 `WATCHING`으로 정규화한 뒤 `COMPLETED`로 전이합니다. 따라서 이 경로를 포함해
`watch.payment_completed.from`은 실제 완료 직전 상태인 `payment_required` 또는 `watching`이어야 하며, 완료된
watch의 모든 후보가 종료됐는지와 live 목록이 오래된 `UNKNOWN` 수동 확인 조건만으로 다시 포함하지 않는지도
함께
확인합니다. provider I/O 동안 watch가 `PAUSED`·`AUTH_REQUIRED`·`COOLDOWN`으로 바뀐 보존 경합에서 late exact
`CONFIRMED_PAID`가 확인되면 watch 상태 자체는 유지하되 모든 후보·결제 안내·관측·재시도·수동 승인 상태를
닫습니다. 이 경로는 `confirmed_paid`의 `watch.reservation_reconciled`만 발행하고
`watch.payment_completed`나 수동 확인 알림을 만들지 않습니다. REST에서도 비공개 상관 좌석을 노출하지 않고
`manual_rearm_available=false`인지 확인합니다.

이 분류는 실패·성공·결제·취소를 새로 추정하지 않으며 자동 재예매 허가로 사용하지 않습니다. provider별 실제
실패 표면은 비밀값과 응답 원문을 제거한 서비스 로그에서만 더 좁힙니다. KORAIL은
`phase=official_read|evidence_normalization`과 안전하게 정규화한 `stage`를, SRT는
`phase=reservation_list`와 닫힌 `failure_stage=transport|provider_library|response_validation`을 사용합니다.

2026년 8월 13일 15:54:38 KST의 KORAIL 86편 대전→서울 일반실 사례는 다음처럼 확인했습니다.

- outbox에는 `authenticated_session_ready → target_rechecked → seat_selected → reservation_requested` 네 단계와
  15:54:40의 `UNKNOWN`, `manual_check_required=true`, `monitoring_resumed=true`, `retryable=false`가 남았습니다.
- 같은 시각 sidecar terminal은 내부 `source_unavailable:reserve_once`로 끝났고, 즉시 실행한 동일 세션 상세
  확인도 `INCONCLUSIVE`였습니다. 이 조합의 공개 원인 코드는
  `reservation_request_result_unknown`입니다.
- 15:55:31, 15:56:18, 15:57:04, 16:02:27, 16:17:53, 17:18:25 KST의 재확인 6회도 모두
  `INCONCLUSIVE`였습니다. DB의 최종 `reconciliation_attempt_count`는 6이고 `next_reconcile_at`,
  `payment_deadline`, post-deadline 확인 시각은 모두 비어 있습니다.
- 따라서 이 사례는 예매 클릭 뒤 결과와 공식 예약 내역을 끝내 확정하지 못한 경우입니다. 결제보류 생성,
  결제완료, 결제 실패 어느 것도 확인되지 않았으므로 공식 예약 내역을 사용자가 직접 확인해야 합니다.
- 이 자동화는 해당 흐름에서 결제 버튼이나 PG 요청을 실행하지 않았습니다. 카드·CVC·한도·결제 인증 실패를
  관측할 수 있는 단계 자체가 없었으므로 이를 결제 실패 원인으로 분류하지 않습니다.

이 과거 attempt에는 provider 원문 reason과 confirmation 진단 코드를 저장하지 않았으므로 기존 공개 원인 코드
`reservation_request_result_unknown`과 호환 진단 `unspecified`를 유지합니다. 현행 projection은 같은 종류의 click 후
`source_unavailable:*`·`browser_error:*`·`reservation_backend_error` terminal을 만나면 재요청 금지와
`UNKNOWN` 수동 확인 fence는 그대로 두고, 닫힌 원인 코드만 `provider_unavailable`로 구분합니다. 그 밖의
전달 여부·공식 결과 불명확은 계속 `reservation_request_result_unknown`입니다.

코드 대조에서 이 시간열과 가장 강하게 일치하는 결함은 예약 terminal과 읽기 전용 공식 확인이
`/ticket/login`에서 공식 `loginCheck`를 읽다가 `BrowserSourceUnavailable`을 받으면 정확한 인증 header까지
확인하지 못하던 경로였습니다. 정상 로그인 경로는 같은 불확실 응답 뒤에도 제한된 DOM 확인을 계속했으므로
인증 판정 정책이 서로 달랐습니다. 바깥 예약 actor도 내부 오류의 `stage`와 이미 발생한 진행 시각·click 사실을
`reserve_once`와 `false/false`로 덮어써 terminal이 durable outbox보다 덜 상세해졌습니다.

당시 로그에는 현재 route, 내부 stage, `loginCheck`의 상태·content type·parse/fetch 실패 종류나 CDP envelope가
남지 않았습니다. 따라서 위 코드 결함은 보존된 시간열의 가장 강한 설명이지만, 당시 실행된 정확한 leaf를
운영 증거만으로 확정할 수는 없습니다. 비밀번호 만료, 운영사 차단, 결제 실패로 단정할 근거도 없습니다.
수정된 공통 인증 정책은 공식 양성 응답이면 즉시 인증으로 판정하고, 공식 probe가 불명확할 때 정확한 인증
header가 양성인 경우에만 계속합니다. 둘 다 아직 불명확하면 예약 동작을 더 실행하지 않고 제한 시간 동안
읽기만 다시 확인한 뒤 원래 source 불가 stage를 보존합니다. 공식 probe 재호출은 0.25초, 0.5초, 이후 최대
1초 간격으로 제한하고 사이에는 로컬 header만 확인합니다. 공식 로그아웃과 header 부재가 함께 확인된 경우만
인증 필요로 닫으며, 명시적인 보호·호출 제한은 그대로 전파합니다. 공식 확인의 상세·발권·예약 목록 중 다른
surface가 정확한 결론을 주면 그 결론을 사용하지만, 모두 불완전하면 최초 typed source 오류를 보존합니다.
예약 actor는 외부 callback 유무와 관계없이 진행 단계를 누적하고 검증된 내부 stage와 click·단계 시각을
terminal에 보존합니다.

2026년 8월 15일 21:01~22:09 KST의 KORAIL 223편 서울→대전 특실 사례는 좌석 관측 누락이 아니라
`UNKNOWN` fence 이후 실행 누락으로 확인했습니다.

- 21:19~21:21의 공식 특실 좌석 관측 97건은 모두 `LIMITED`였고, 21:20:04 시간표 snapshot도
  `FIRST=LIMITED`였습니다. 화면의 `특실 매진 임박`은 이 값과 일치합니다.
- 특실은 21:01:34~21:23:10, 21:34:18~21:39:26, 21:48:16~22:08:58에 다시 행동 가능했습니다.
  중간에는 `SOLD_OUT` 구간도 있었지만 첫 시도 뒤 추가 예매 attempt는 없었습니다.
- 21:01:34의 유일한 시도는 durable progress에 `seat_selected`와 `reservation_requested`까지 남겼습니다.
  당시 배포된 sidecar는 뒤이은 `source_unavailable:reserve_once` terminal에 이 click 사실을 합산하지 못해
  `false/false`를 기록했고, main은 progress와 terminal의 모순 때문에 결과를 안전하게 `UNKNOWN`으로
  닫았습니다.
- 최초 확인과 21:02:08, 21:02:38, 21:03:09, 21:08:11, 21:23:11, 22:23:26의 재확인은 모두
  `INCONCLUSIVE`였습니다. 최종 count는 6, `next_reconcile_at`은 비어 있었고, 결제보류 종료용 수동 재개
  대상도 아니었습니다. 따라서 후속 `SOLD_OUT → LIMITED` 전이가 있어도 기존 UNKNOWN fence가 해제되지
  않았습니다.
- 현행 actor는 이미 발행한 progress와 click 사실을 terminal에 보존하지만, 예약 버튼 click 뒤 결과를
  확정할 수 없는 경우를 임의로 실패 처리하지 않고 `UNKNOWN`을 유지합니다. 이 과거 attempt에는 확인 전용
  좌석 상관 근거가 저장되지 않아 새 `unknown_result_follow_up` 직접 완료 대상도 아닙니다. 동일 유형이 출발
  전에 다시 발생하면 연속 공식 `NOT_FOUND` 뒤 새 좌석 관측 복구 또는 세 번째 불명확 확인부터 가능한 명시적
  사용자 1회 승인 경로가 담당합니다.

이 사례를 조사할 때는 카드의 좌석 문구만 비교하지 말고 candidate의 정확한 `seat_class`, 최신 공식
observation, attempt의 progress, `result_reason_code`, confirmation outcome·diagnostic·count·resolution,
`manual_rearm_reason`, source attempt marker와 계정 generation을 한 시간축으로 대조합니다.

2026년 8월 16일 Oracle 운영 서버의 KORAIL 67편 서울→대전 일반실 사례에서는 시간표 조회 장애와 인증
session 장애를 분리해 확인했습니다.

- 20:40:52 KST의 공식 시간표 조회는 약 404ms에 열차 12개를 반환했습니다. 따라서 같은 시각의 문제를
  `코레일 열차 조회 전체 실패`나 잘못된 시간표 배포로 분류하지 않습니다.
- 예약 시도는 20:40:53에 시작해 20:40:57까지 `authenticated_session_ready → target_rechecked →
  seat_selected → reservation_requested`를 남겼지만, 20:41:22에 `source_unavailable:session_keepalive`로
  끝났습니다. 20:41:25 최초 공식 확인도 `INCONCLUSIVE / official_read_unavailable`이었습니다. 20:46와
  20:50의 후속 시도도 같은 session lifecycle 실패를 반복했습니다.
- 여기서 `seat_selected`는 호차·좌석번호를 고른 단계가 아니라 요청한 일반실의 운임 control을 누른 단계입니다.
  실제 좌석은 KORAIL이 자동 배정하며 공식 예약 결과에서 확인하기 전에는 레일웨잇이 좌석 위치를 추정하지
  않습니다.
- 운영 소스 SHA, Chrome 151, Python 3.12.3, Pydoll 2.23.1은 당시 로컬과 일치했습니다. 로컬에서는
  20:41:08에 새 인증 session을 만들었고 20:46 시도가 `PAYMENT_REQUIRED`까지 진행했습니다. 같은 계정의 로컬
  새 로그인이 운영 중 session을 무효화했을 가능성은 있지만, 당시 촉발 원인으로 확정하지 않습니다.
- 코드로 확인된 지속 결함은 인증된 session TTL을 `last_used_at` 기준으로 미루고, 실패한 예약도 그 시각을
  갱신하며, 같은 credential fast path가 공식 probe 없이 `READY`를 다시 부여한 점입니다. click 뒤 source
  불가에서도 session을 폐기하지 않아 바쁜 운영 worker가 손상된 session을 계속 재사용했고 prewarm도
  건너뛰었습니다. 이 경로는 해당 배포 직전에 새로 생긴 것이 아니므로 이미지 rollback만으로 해결되지 않습니다.
- 추가 예약을 막기 위해 scheduler를 먼저 drain한 뒤 21:08:58 KST에 종료했고, rail queue와 Celery
  active·reserved·scheduled가 모두 0인 상태에서 `experimental-rail`을 정상 종료해 21:09:32 KST에 멈췄습니다.
  API·일반 worker·maintenance·notification·PostgreSQL·Redis·web·proxy와 두 adapter는 계속
  running/healthy였고 DB·예약·사용자 데이터와 volume은 삭제하지 않았습니다.

수정된 session lifecycle은 `last_verified_at` 절대 TTL, 예약 직전 공식 probe, 로그아웃·source 불가 session의
선폐기와 fresh 로그인 정확히 1회, fresh 인증 실패 시 click 전 중단, click 뒤 불확실 session 폐기, 새 인증 session을 사용한 읽기 전용
reconciliation을 적용합니다. Oracle 재배포 뒤 실제 KORAIL 자연 예매에서 이 흐름이 끝까지 동작하는지는 아직
운영 확인 전입니다. 이를 확인하려고 인위적으로 예약 실패나 중복 로그인을 만들지 않습니다.

2026년 8월 17일에는 Oracle KORAIL 70편이 00:56:19에 0.5초 안에, 로컬 KORAIL 107편이 01:00:21에
같은 `source_unavailable:session_keepalive`로 종료됐습니다. 두 시도 모두 `progress_stages=[]`, 객실 등급·예약
click=false여서 예약 명령 전 세션 확인 실패였지만 당시 웹 fallback은 `예매 요청`과 `공식 결과 확인 실패`를
합성했습니다. 00:58 로컬 fresh 로그인 예매 성공 뒤 00:58 Oracle 재로그인, 이어 로컬 실패의 순서는 동일
KORAIL 계정을 두 환경에서 함께 쓰면 서로의 session을 무효화할 수 있음을 보여 줍니다. 로컬 전체 Compose
profile은 worker·queue·unacked 0을 확인한 뒤 volume을 보존해 정지했습니다. 운영에서는 단일 환경만 계정을
사용하며, pre-dispatch 실패는 공식 예약 내역 확인 대상으로 표시하지 않습니다.

예약·공식 확인 sidecar 호출은 임시 UUIDv4 `request_id`로 main과 sidecar 로그를 연결합니다. 이 값은
인증·Redis key·metric label이나 watch/candidate/attempt 식별자로 사용하지 않습니다. main worker의
`reservation_confirmation_classified`·`reservation_confirmation_persisted` 기록은 attempt ID, provider, purpose,
outcome, `confirmation_diagnostic_code`, source, 재확인 회차·다음 목표와
`phase=initial_confirmation|worker_reconciliation`을 남깁니다. sidecar는 같은 `request_id`에 KORAIL의
`phase`·`stage` 또는 SRT의 `phase`·`failure_stage`를 남깁니다. 예를 들어 KORAIL 목록 읽기 실패는
`stage=confirmation_reservation_list`, SRT 전송 실패는 `phase=reservation_list failure_stage=transport`로
검색합니다. `source_unavailable`, 명시적인 provider 차단, 응답 검증 실패는 구분하되 예외
원문·DOM·URL·응답 본문을 남기지 않습니다. 한 표면의 boolean이나 HTTP 200만으로 결론 내리지 말고 공개 진단
필드, outbox, 같은 `request_id`의 sanitized client·sidecar terminal을 함께 대조합니다. HTTP 200은 내부 endpoint가 정상
응답했다는 뜻이지 예매 성공을 뜻하지 않습니다. 잘못된 bearer와 잘못된 body가 함께 들어오면 인증 실패를
먼저 판정해 `401/unauthorized`로 기록하며, 인증된 요청의 schema 오류만 `422/request_validation`으로
분류합니다. 두 분기 모두 검증된 request ID를 응답과 sanitized 로그에 연결합니다.

2026년 8월 15일 운영 DB snapshot에는 전체 attempt 630건 중 confirmation이 있는 attempt가 309건이었고, 그중
마지막 outcome이 `INCONCLUSIVE`인 행은 19건이었습니다. 17건은 결제보류 후속 확인, 2건은 최초 결과가 불명확한
`UNKNOWN` 시도였습니다. 이 값은 현재 행의 snapshot이지 공식 읽기 호출별 실패율이 아닙니다. 해당 시각보다
sidecar 회전 로그 보존 범위가 짧고 기존 outbox에 진단·source·request ID가 없어서 19건의 과거 leaf 원인은
소급 복원하지 않습니다. 새 진단 계약 배포 뒤 자연 재발부터 위 닫힌 코드와 상관 로그로 판정합니다.

2026년 8월 14~15일 이 보강을 적용한 뒤 관련 API 회귀 1,122개와 전체 API 4,149개가 통과했고, 웹 전체 875개,
typecheck·build와 마지막 운영 현황 문구 회귀 9개도 통과했습니다. Windows `experimental` 운영 명령으로 전체
프로필을 다시 빌드·재생성한 결과 migration은 `0035_reservation_result_reason (head)`, `migration`과
`log-init`은 종료 코드 0, 장기 서비스 12개는 모두 `healthy`였습니다. 최초 재생성 뒤 40건과 최종 소스 기준
재생성 뒤 12건의 notification 파일 로그는 모두 애플리케이션 소유 레코드였고 `httpx`·`httpcore` 및 원시
`HTTP Request` 레코드는 파일과 container console에서 각각 0건이었습니다. 이는 배포된 로그 차단 경계
검증이며 실제 외부 알림 전달이나 KORAIL 자연
재발 검증을 대신하지 않습니다. 과거 회전 로그는 삭제하지 않았고, 당시 URL 경로 자격정보의 회전과 보관본
정리는 별도 운영 조치로 남아 있습니다.

2026년 8월 15일 닫힌 공식 확인 진단을 추가한 뒤 API 전체 `4,171 passed, 4 skipped`, 웹 전체
`898 passed`, Ruff·format ratchet·mypy·웹 lint·typecheck·production build를 통과했습니다. 첫 운영 migration은
새 CHECK 이름이 PostgreSQL의 63자 식별자 한도를 넘어서 종료 코드 1로 안전하게 중단됐고, transactional DDL로
DB는 `0035_reservation_result_reason`에 그대로 남았습니다. migration·ORM의 이름을 43자와 48자로 줄이고
PostgreSQL DDL compile·길이 상한 회귀를 추가한 뒤 실제 `0035 → 0036_confirmation_diagnostic` upgrade와 두
CHECK 생성을 확인했습니다. 최종 `experimental-rail` 전체 재빌드·재생성에서 migration·log-init은 종료 코드 0,
장기 서비스 12개는 모두 `running/healthy`, API·KORAIL·SRT ready 응답은 모두 HTTP 200이었습니다. 재기동 뒤
서비스 로그의 traceback·critical·error와 원시 `HTTP Request`·`httpx`·`httpcore` 레코드는 각각 0건이었습니다.
이 검증은 진단 저장·표시·배포 경계를 확인한 것이며, 다음 자연 발생 confirmation에서 provider별 `stage` 또는
`failure_stage`가 기대대로 남는지 확인하는 운영 항목은 별도로 유지합니다.

KORAIL 결제 뒤에도 `결제 필요`가 유지되면 `korail-browser-adapter`의 confirmation 결과 source를 먼저
확인합니다. `korail-reservation-list`의 `NOT_FOUND`만 반복되면 MyTicket 발권 카드가 양성 근거로 채택되지 않은
것입니다. 일반 승차권 수는 `/ticket/myticket/list`의 `.my-ticket__trn-ticket-ticket-num .data`, 단체 수량은
`.tck_group-count`에서 읽습니다. KORAIL 결제완료는 attempt에 보존된 호차·좌석과 발권 카드가 정확히 일치할
때만 허용합니다. 좌석이 보존되지 않은 기존 attempt는 같은 여정의 과거 승차권과 구분할 수 없으므로 발권
카드와 fresh 미결제 목록의 대상 부재가 함께 보여도 `INCONCLUSIVE`로 유지합니다. 실제 DOM을 진단할 때도
승차권번호·PNR·QR·카드 본문과 인증 상태를 trace·HAR·로그에 남기지 않습니다.

현재 미결제 페이지는 빈 목록 안내 문구가 없으며, 요청 실패도 카드 0개로 보일 수 있습니다.
따라서 제목과 카드 수만으로 부재를 확인하지 않습니다. 현재 목록 문서의 자연 발생 공식 GET이
정상 성공 JSON의 `jrny_infos.jrny_info=[]`로 완료됐다는 근거와, 로딩·변형 카드 없는 안정된 DOM을
함께 확인해야 합니다. `P058` 인증 만료나 오류·이전 문서·중복 응답은 이 근거가 될 수 없습니다.
현재 확인된 정상 빈 응답은 `strResult=SUCC`와 빈 여정 배열을 가지며, `h_msg_cd`·`h_msg_txt`가
모두 누락 또는 빈 값이거나 정확히 `P100`·`검색된 데이터가 없습니다.`의 조합입니다. `P100` 코드만
있거나 문구가 다름·배열이 비어 있지 않음·실패 결과가 함께 있는 응답은 부재를 증명하지 않습니다.
예약이 있는 목록은 `SUCC`와 객체 배열에, 메시지 코드가 비었거나 `IRG000000` 같은 정보성 성공 코드일 때만
판독을 이어 가며, 우리 예약은 렌더링된 공식 카드에서만 찾습니다.
사용자 브라우저에서 이 응답을 확인해도 서버의 로그인 상태나 저장된 계정 generation이 같다고
가정하지 않습니다. 공식 홈페이지 로그인 성공 뒤에도 열차 조회의 업무 요청은 별도로 실패할 수
있으므로 로그인·조회·예약 확인을 각각 검증합니다.
정상 빈 목록인데 `confirmation_reservation_list_response`로 실패하면
`event=reservation_list_read_diagnostic`의 닫힌 `boundary/state/failure`, `response_received`,
`response_completed`와 DOM 상태 boolean을 대조합니다. 완료 이벤트의 시각이 응답 수신 이벤트의
시각보다 앞선다는 이유만으로 오류로 판정하지 않습니다. 현재 요청·navigation·헤더 선처리·실제 완료와
본문·안정된 DOM 검증은 여전히 필요합니다. 원인 확인을 위해 URL·본문·쿠키·예약 식별자를 추가로
로그에 남기지 않습니다.
목록 판독이 `failure=invalid_response`로 끝나면 바로 앞의 `event=reservation_list_response_rejected`
INFO 로그에서 `reason`과 `result`·`msg_code`·`msg_text`·`rows` 투영을 확인합니다. 이 로그도 문구 원문과
행 내용은 남기지 않으며, 형식이 맞지 않는 메시지 코드는 `unrecognized`로만 기록합니다.
목록 판독이 운영사 신호 없이 우리 판독 계약에서만 실패하면 sidecar는 인증 세션을 폐기하지 않고
`event=confirmation_session_preserved reason=...` INFO 한 줄을 남깁니다. `reason`은
`body_contract_rejected`(`SUCC` 본문의 행·메시지 계약 위반), `body_unavailable`(CDP 본문 읽기 실패),
`dom_response_conflict` 중 하나입니다. 이때 공식 확인 결과는 그대로
`INCONCLUSIVE / official_read_unavailable`이지만, 다음 확인은 새 로그인 없이 같은 세션으로 진행되어야 합니다.
이 줄 직후에 `login submission`이나 세션 폐기가 이어지면 회귀입니다. 반대로 `P058`·HTTP·네트워크 오류·timeout·
중복 요청·탭 변경·보호·호출 제한·본문 크기 상한 초과는 이 줄 없이 기존처럼 세션을 폐기하므로 뒤이은 재로그인은
정상입니다.
같은 판독 거부가 반복되면 세션 문제보다 판독 계약 변경을 먼저 의심하고 앞의
`reservation_list_response_rejected` 투영을 확인합니다.
새 판독기 배포만으로 기존 UNKNOWN을 해소하거나 재무장하지 않습니다. 사용자 재무장은 현재 공식
미결제·발권 내역 확인, 기존 계정 generation과 후보 조건, 새 공식 좌석 관측 조건을 그대로 따릅니다.
`/ticket/mypage/ticketinfo/history`는 반환을 포함한 거래 이력
화면이므로 이 장애의 대체 결제완료 source로 사용하지 않습니다.

새 판정기 배포 전에 재확인 한도를 이미 소진했거나 결제기한 최종 확인 뒤 `WATCHING`으로 복귀한 attempt를 DB
수정만으로 소급 완료 처리하지 않습니다. late-paid 경로도 현재 공식 목록에서 다시 읽은 fresh exact 승차권,
attempt의 비공개 좌석 상관 근거, watch 전체 row lock과 결제 근거 fence가 모두 맞을 때만 동작합니다. 이 조건을
충족하지 못한 과거 이력은 `PAYMENT_REQUIRED`나 `COMPLETED`로 되돌리지 않고 공식 화면에서 수동 확인합니다.

공유하면 안 되는 내용:

- `.env` 원문
- `docker compose config`의 평문 출력
- `docker inspect` 결과
- 비밀번호, 쿠키, 토큰
- live trace, HAR, 브라우저 저장 상태

### 로그인 제출 관측 마커 (t_6af54778)

다음 운영 로그인 시도를 판별 자료로 남기기 위한 관측 마커(클릭 적중 프로브,
클릭 직후 DOM 구조 스냅샷, 클릭 직전 입력 재증빙, 사이드카 로그인 호출 상관
로그)의 형식·출처·분기 판별 결정 테이블은
[관측 마커 카탈로그](OBSERVABILITY_MARKERS.md)에 고정했다. 마커는 관측 전용이며
제품 동작(제출 로직·재시도 정책·어드미션 판단)을 바꾸지 않는다.

- **API 컨테이너 접근 로그는 끄는 구성을 유지한다.** uvicorn은 `--no-access-log`로
  뜬다(`compose.yml`의 api command, `apps/api/Dockerfile` CMD). HTTP 요청 줄의
  권위 기록원은 Caddy 리버스 프록시이고, API 컨테이너의 애플리케이션 이벤트는
  파일 로그(`/logs/api/current.log*`)가 기록한다(위 "로그와 상태 확인" 단락과
  같은 기준). 로그인 시도 상관 분석은 uvicorn 접근 로그에 의존하지 않고
  `provider_sidecar_request_started|failed|completed`(operation=`verify_login|prewarm_login`,
  `request_id`) 파일 로그 축을 사용한다 어댑터 측도 바인딩한다: verify-login/prewarm-login
  핸들러가 `X-Rail-Request-ID`를 받아 응답 헤더로 에코하고 핸들러 로그 줄에
  `request_id`를 싣으므로, 이 축과 어댑터 측 로그인 마커가 같은 시도의 양쪽
  끝을 잇는 조인 기준이 된다(카탈로그 "조인 기준" 절 참조).
- **관측 스크린샷(라운드 2, 게이트 기본 off):** `KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION=true`를
  켠 경우에만 로그인 시도의 pre_input/post_click/give_up 시점 CDP 스크린샷을 로그 바인드
  디렉터리에 비공개 저장하고 `KORAIL login screenshot observation` 마커(메타만: 파일명·바이트·
  sha256)를 남긴다. 기본 off에서는 마커·파일·추가 명령이 모두 0이다. **이미지 픽셀에 로그인 식별자
  등 화면에 보이는 민감정보가 남을 수 있다.** 더미 계정의 격리 컨테이너 하네스에서만 사용한다.
  픽셀의 민감정보 노출 방지책을 검증하고 별도 승인을 받기 전에는 실계정 스크린샷은 켜지 않는다.
  파일 처리 대기와 시간 초과 마커 해석은 카탈로그 "라운드 2 관측 스크린샷" 절을 따른다.
- **어드미션 카운터 독해 가이드(P1-2, 의도적 우회):** 요청이 관측기 창 안에서
  하나도 관측되지 않는 실패 서명(`requests=[]`)은 드라이버가 일반
  `BrowserSourceUnavailable("login_response")`로 변환하기 때문에 액터의
  `PydollLoginResponseUnavailable` catch(`provider_cooldown.login_failed` 증가
  지점)를 지나치지 않는다. 즉 이 실패 모드는 드미션·어드미션 카운터를 태우지
  않으며 엔드포인트가 200으로 변환한다. 응답이 관찰된 실패(state≠missing)는
  카운터에 도달한다. 우회는 코드 주석(`pydoll/login_driver.py`의
  `_login_response_failure` 위 DOCUMENTED BYPASS, `korail_sidecar/http.py`의
  verify-login/prewarm-login 엔드포인트 catch)에 명시했고 이번 카드에서
  배선하지 않았다 — 배선은 쿨다운 누적이 차기 판별 시도를 억제할 수 있는 제품
  동작 변경이라 판별 뒤 후속 후보로 남긴다. 따라서 드미션 게이트 단계 수치를
  이 실패 모드의 원인으로 읽지 말 것.
- 관측 창 생존 카운터·필터 드롭 요약·pydoll 버퍼 교차검증은 계측①(t_f53ba897)
  소이다. 이 절은 로그인 제출 마커 전담이며 중복 계측하지 않는다.

## 백업과 복원

백업은 PostgreSQL 덤프를 만든 뒤 age로 암호화합니다. 암호화용 공개키와 복호화용 비밀키는 서로 다른 위치에 보관하세요.

수동 백업:

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh backup` | `./scripts/ops.ps1 backup` |

복원:

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh restore /backups/<파일>.dump.age` | `./scripts/ops.ps1 restore /backups/<파일>.dump.age` |

Linux 운영 스크립트는 `/backups/*.dump.age` 경로와 복호화 가능 여부를 먼저 읽기 전용으로 확인하고, 다른 백업·복원이 실행 중이면 서비스를 멈추기 전에 거절합니다. 사전검사가 통과하면 proxy·scheduler·worker·API를 단계적으로 중지하고 복원과 migration 성공 뒤 원래 실행 중이던 컨테이너만 다시 시작합니다. 중지 단계가 실패하면 기존 서비스를 복구하고, 데이터 복원이나 migration이 실패하면 추가 쓰기를 막기 위해 maintenance 상태를 유지합니다.

`make verify-ops`와 `bash ./scripts/ops.sh verify`는 production과 같은
`rail-waitlist-backup:local` Alpine 이미지를 만든 뒤, 일회용 PostgreSQL 16과 age 키·암호문을 사용해 실제
backup→데이터 변경→restore round-trip을 수행합니다. 복원 임시 파일은 BusyBox `mktemp`도 허용하도록 무작위
자리표시자 `XXXXXX`가 템플릿 끝에 있는 경로를 사용합니다. 이 자동 검증은 이미지와 스크립트의 복원 가능성을
확인하지만 운영 볼륨·운영 키·호스트 파일시스템까지 검증하지 않으므로, 아래 별도 인스턴스 확인을 대체하지
않습니다.

`pg_restore --clean`은 dump에 포함된 객체만 제거합니다. 백업보다 나중에 추가되고 dump에는 없는 table 같은
객체는 남을 수 있으므로, 이전 schema의 백업을 복원할 때는 빈 일회용 데이터베이스에서 먼저 검증하고 운영
복구 절차도 대상 데이터베이스·schema를 새로 만드는 경계를 사용해야 합니다. 현재 Windows PowerShell 복원
진입점은 Linux의 복호화·경로·동시 실행 사전검사, 단계적 drain, 실패 시 자동 재시작 계약과 아직 같지 않으므로
이 항목이 체크리스트에서 완료되기 전에는 운영 복원에 Linux Bash 진입점을 사용합니다.

복원은 기존 데이터를 바꿀 수 있습니다. 운영 인스턴스에 적용하기 전에 별도 테스트 인스턴스에서 실제 복원을 확인하세요.

## KORAIL 브라우저 진단

기본 KORAIL Chromium 서비스는 내부 Xvfb를 사용하되 화면 listener 없이 실행됩니다. 브라우저 화면을 확인해야 할 때만 로컬 noVNC 진단 구성을 사용합니다.

- noVNC는 설치한 컴퓨터에서만 접속할 수 있도록 엽니다.
- 원본 VNC 포트는 외부에 게시하지 않습니다.
- 비밀번호 파일은 `secrets/`에 두고 Git에 올리지 않습니다.
- 진단 화면은 보호 응답을 우회하는 수단이 아닙니다.

진단이 끝나면 화면 없는 기본 구성으로 다시 시작하세요.

## 격리 컨테이너 매일 자동 예매 확인

운영 `railwait-…` 컨테이너와 별도로, 유지보수 확인용 격리 스택을 띄워 실제
자동 예매가 동작하는지 확인한다. 목적은 코레일이 공지·검색·예약 화면을
바꿨을 때 당일 안에 잡아내는 것이다(2026-11-17·11-18 공지 DOM 변경 사고처럼
조회는 살아 있고 예약만 깨지는 유형을 잡는다). 확인은 C안으로, 실제 미결제
예약 1건을 생성하고 공식 미결제 목록에서 확인한 뒤 만료 대기까지 하며
결제·취소는 클릭하지 않는다. 계정은 운영과 같은 코레일 계정을 쓴다.

### 구성 파일과 격리 방식

- `compose.daily-check.yml`은 프로젝트명을 `railwait-daily-check`로 고정하고,
  redis·브라우저 어댑터만 올린다. 볼륨(`railwait-daily-check_daily_check_redis`)과
  어댑터 포트(기본 `127.0.0.1:18001`)는 운영과 겹치지 않는다. 로그는
  `logs-daily-check/`에 쓴다.
- 어댑터 이미지는 `RAILWAIT_CHECK_BROWSER_IMAGE`로 주입한다. 기본값은 로컬
  빌드(`rail-waitlist-korail-browser-adapter:local`)이며, 운영과 같은 릴리스를
  검증하려면 `.env.daily-check`에 운영 어댑터와 같은 태그·digest를 적어 핀으로
  고정한다. 격리 확인의 목적은 이 저장소 소스가 아니라 운영 코드가 코레일
  화면을 따라가는지 확인하는 것이기 때문이다. 실행 로그의 `RUN_START` 이벤트에는
  실제로 기동한 이미지 참조가 남는다. 12월 10일 전 단계 통과 검증 실행은 운영
  태그 `v1.5.13`을 핀으로 사용해 실행했다(핀은 gitignore된 `.env.daily-check`에
  실행 시작 전에 반영했다).
- 어댑터는 `ephemeral` 프로필 모드를 강제해 운영의 영속 브라우저 프로필과
  세션을 공유하지 않는다. 쿠키·프로필을 운영에서 복사하지 않는다.
- 예약 안내·지연배상 동의 자동 수락(`KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED`)은
  운영 승인 설정과 같은 `true` 기본값이다. 끌 경우 안내창에서
  `RESERVE_ACTION_REQUIRED`로 멈춘다.

### 실행 절차

1. `.env.daily-check.example`를 `.env.daily-check`로 복사해 채운다(Git에 올리지
   않는다). 필수: `RAILWAIT_CHECK_TOKEN`(32바이트 이상),
   `KORAIL_CHECK_COOLDOWN_REDIS_PASSWORD`, `KORAIL_CHECK_LOGIN_ID`,
   `KORAIL_CHECK_PASSWORD`. 코레일 자격증명은 운영 DB의 암호화된 값과 별개로
   이 확인 시나리오에 직접 필요하다.
2. `bash scripts/daily-booking-check.sh config` — 구성 검증(`--quiet`).
3. `bash scripts/daily-booking-check.sh up` — 격리 스택만 기동.
4. `bash scripts/daily-booking-check.sh run` — 시나리오 1회. 단계는 닫힌
   코드로만 출력되고 `logs-daily-check/run-*.log`에 남는다:
   `READY → LOGIN → SEARCH → SEAT → RESERVE → LIST → EXPIRY`.
   실패 코드가 어느 단계인지로 코레일 변경 지점을 특정한다. exit code:
   `0` 통과, `10` 로그인, `11` 검색, `12` 후보 좌석 없음, `13` 예약,
   `14` 공식 목록, `15` 만료 확인, `16` 익일 재확인에서도 보류 유지,
   `20` 어댑터 준비 실패, `30` 환경설정 오류, `40` 사용법 오류.
5. `bash scripts/daily-booking-check.sh down` — 철거. 어떤 내리기에도 `-v`를
   붙이지 않는다. 운영 볼륨은 이 프로젝트 밖에 있어 영향이 없지만, 관행적으로
   모든 compose 내리기에서 볼륨 삭제를 금지한다.

`SEARCH` 단계는 어댑터의 검색 경로가 내부적으로 처리하는 공지 팝업 닫기를
포함한다. `LIST` 단계가 공식 미결제 목록에서 결제기한과 함께 예약을
`confirmed_payment_required`로 확인한다. `EXPIRY` 단계는 공식 결제기한이
기본 예산(45분) 안에 있으면 목록에서 사라지는 것까지 확인하고, 넘치면
`EXPIRY_PENDING`으로 마친 뒤 익일 다음 명령으로 공식 목록 부재를 확인한다:
`bash scripts/daily-booking-check.sh recheck --travel-date <여행일> --train-number <열차번호> --departure-at <H:MM> --arrival-at <H:MM> --seat-class <standard|first>`
(값은 직전 실행 로그의 `LIST_CONFIRMED.target`과 출발·도착 시각.)

`EXPIRY` 중 보호 응답·호출 제한(쿨다운)·목록 읽기 실패·미분류 결과가 나오면
자동 재시도 없이 그 단계에서 닫힌 코드로 실패로 끝난다(`POLICY_AND_SAFETY.md`의
보호 규칙). 세션 유실 가능성(`inconclusive`·`auth_required`)에서만 재로그인
1회 한도를 주고, 그 후에도 보류면 실패로 닫는다(`LIST` 단계와 같은 계약).
재확인(`recheck`) 경로는 12월 10일 실행에서 만료가 예산 안에 확인되어 타지
않았다 — 실제 재확인이 필요하면 위 명령으로 처음 수행한다.

### 매일 운용

매일 확인하려면 위 `run`(필요 시 익일 `recheck`)을 호스트의 스케줄러에 올린다.
하루 1회·1건만 생성해 코레일 제한 리스크를 작게 유지하고, 확인 실패가
나오면 같은 날 재실행은 실패한 단계의 원인을 확인한 뒤 한다. 예약을 인위로
반복 생성해 성공을 되풀이하지 않는다.

### 같은 계정 간섭 가드와 리스크

- 운영 감시의 미결제·UNKNOWN 결과 공식 확인은 공식 예약 목록 행에서
  열차번호·출발시·도착시·여행일·좌석등급을 정확히 일치시켜 판정한다
  (`confirmation_reader.py`의 `exact_identity_matched`, 복수 정확 일치 행은
  `official_record_ambiguous`로 불확실 처리). 확인용 미결제 예약이 다른
  열차·시각이면 운영 판정에는 영향을 주지 않는다. 단 운영 예매가 확인
  창과 같은 열차·시각·여행일에 성공하면 두 행이 정확히 겹쳐 불확실로
  닫힐 수 있다. 기본 여정(서울→천안아산 KTX 한 창)을 바꿔 운영 대기가
  노리는 여정과 겹치지 않게 유지한다.
- 반대로 확인 예약이 떠 있는 동안 코레일이 같은 계정의 새 예약을 막으면
  확인은 `RESERVE_ACTION_REQUIRED`(기존 예약 선택 안내) 등으로 실패로
  드러난다. 운영 예매도 같은 창에 실패할 수 있으므로, 확인 실행 시각을
  운영 자동 예매가 켜진 조건의 결제 마감·예약 시도 창과 겹치지 않게
  고른다.
- 확인은 별도 브라우저와 세션에서 로그인한다. 코레일이 같은 계정의 동시
  세션을 끊는지는 확인된 사실이 아니다(2026-09 INCIDENTS에서는 로컬·서버
  동시 로그인을 서비스 중지로 피했다). 끊기는 경우 운영 어댑터는 기존
  재로그인 정책(자동 재로그인, 보호 응답 시 백오프)으로 복구하므로 별도
  조치가 필요하지 않다. 확인 직후 운영 어댑터 로그에 재로그인·보호 응답이
  늘지 않았는지 읽기 전용으로 확인한다.
- 코레일은 미결제 예약의 반복 취소를 상습취소로 제한할 수 있다. 매일
  미결제 1건을 만료시키는 이 확인은 그 누적 소지가 있으므로, 계정 로그인
  시 상습취소 제한 안내가 뜨면 확인 주기를 줄이거나 중단한다.
- 예약 후 목록 확인·만료 확인은 클릭을 반복하지 않고 공식 목록 읽기로만
  한다. 결제·취소 버튼은 어떤 단계에서도 누르지 않는다.

## 문제 해결

- **철도 계정 저장 대기(HTTP 503):** 계정 저장 요청(`PUT`)이 HTTP 503과 함께 API 상세 메시지
  `철도사 재시도 대기 중입니다. 로그인 확인과 계정 저장을 실행하지 않았습니다.`를 반환하면, 화면은
  `로그인 재시도 대기 중입니다. 로그인을 확인하지 않았고 계정도 저장하지 않았습니다.`라고 안내합니다. 다른 503 오류는
  저장 대기로 취급하지 않습니다. `Retry-After`가 1~86,400초 범위의 정수이면 남은 시간과 한국 표준시(KST) 기준
  재시도 시각을 표시합니다. 대기가 끝나기 전을 안내하지 않도록 재시도 시각은 분 단위로 올림합니다.
  예: `다시 시도하기까지 약 5분 남았습니다. 한국 시간으로 8월 5일 오후 9:05 이후에 다시 시도해 주세요.`
  헤더가 없거나 유효하지 않으면 `다시 시도할 시각을 확인할 수 없습니다.`라고 표시합니다.

  저장 응답에는 대기 사유가 없습니다. 다음 조건을 모두 충족할 때만 안내 끝에 같은 철도사의 최근 자동 로그인
  대기 사유를 덧붙입니다(예: `참고: 최근 자동 로그인 대기 사유는 철도사 서비스 일시 이용 불가입니다.`).
  이 사유가 이번 저장을 보류한 원인이라고 단정할 수는 없습니다.

  - 가장 최근의 서버 로그인 상태 조회가 성공했고 그 결과가 무효화되지 않았습니다. 조회 요청을 보낸 시점부터
    저장 보류 응답을 받은 시점까지 경과 시간이 0초 이상 15초 미만입니다.
  - 같은 철도사의 `login_gate.gate`가 `provider_cooldown`이고 `login_gate.remaining_seconds`와
    `next_login_attempt_seconds`가 같은 양수입니다. `login_gate.reason`은 `provider_access_restricted`,
    `provider_unavailable`, `cooldown_store_unavailable` 중 하나입니다.
  - `next_login_attempt_seconds`에서 경과 시간을 뺀 뒤 초 단위로 올림한 값이 유효한 `Retry-After`와 같습니다.

  조건이 하나라도 맞지 않으면 참고 문장은 붙지 않습니다.

  대기 중에는 저장을 반복하지 마세요. 안내 시각이 지났다고 해서 보호 해제가 확인된 것은 아닙니다. 시각이 지난 뒤 철도
  계정 화면에서 비밀번호를 다시 입력하고 `로그인 확인 후 저장`을 누릅니다.

### Windows 한 줄 설치가 연결이 닫혔다며 멈출 때

Windows PowerShell 5.1에서 `irm …/install.ps1 | iex`가 `요청이 중단되었습니다. 예기치 않게 연결이 닫혔습니다.`
(영문 Windows에서는 `The request was aborted: The connection was closed unexpectedly.`)로 멈추면, 받으려는 파일이
그 Release에 없어서(404) 생긴 오류일 수 있습니다. 같은 문구는 실제 프록시나 네트워크 문제에서도 나옵니다.

- [최신 Release](https://github.com/hostkimjang/korail-auto-waitlist/releases/latest)의 자산 목록에 `install.ps1`이
  있는지 확인합니다. 없다면 그 Release가 한 줄 설치를 지원하기 전 버전이므로 새 릴리스 게시를 기다리거나 실행
  파일을 직접 받아 설치합니다.
- 같은 PowerShell 창에서 `[Net.ServicePointManager]::SecurityProtocol = 'Tls12'`을 실행한 뒤 같은 명령을 다시
  실행하면 실제 상태 코드(예: `(404) 찾을 수 없음`)를 볼 수 있습니다. 2026-11-18 Windows 11(PowerShell 5.1, 기본값
  `SystemDefault`) 한 대에서는 기본 설정일 때만 404가 연결 종료로 보였고, 다른 주소의 200 응답은 정상이었습니다.
  원인은 확인하지 못했습니다.

이 실패는 `install.ps1`을 받기 전에 일어나므로 스크립트를 고쳐서는 해결할 수 없습니다. 스크립트가 받은 뒤 CLI
실행 파일 다운로드에 실패하면 그때는 실패한 주소를 함께 보여 줍니다.

### Windows 설치가 자동 시작 단계에서 멈출 때

Windows 설치 4단계 **자동 시작**이 `user service command failed: exit status 1`로 멈추고 웹 **앱 업데이트**에
"관리 서비스와 Docker 실행 상태를 확인해 주세요"만 보이면, 1.4.6 이하 CLI가 만든 작업 정의를 작업 스케줄러가
거부한 것입니다(`The task XML is malformed. (1,40)::오류: 인코딩을 전환할 수 없습니다`). 앱은 정상이고 관리
서비스만 등록되지 않은 상태입니다.

- 한 줄 설치 명령으로 새 CLI를 받은 뒤 같은 설치 명령을 다시 실행합니다. 새 CLI는 거부된 정의와 그 옆에서 한 번도
  실행되지 않은 관리 실행 파일을 교체하고 작업을 다시 등록합니다.
- 화면에 나온 재개 명령은 PowerShell에서 맨 앞의 `&`부터 줄 끝까지 그대로 복사해 실행합니다. 경로부터 복사하면
  `CommandNotFoundException`이 납니다.
- `railwait manager status --path <설치 폴더>`가 `관리 서비스 실행 중`을 보여 주면 웹 **앱 업데이트**도 다시
  동작합니다.

### 서비스가 시작되지 않음

1. `docker compose -f compose.yml config --quiet`
2. `docker compose -f compose.yml ps -a`
3. 데이터베이스 준비 작업, API, 작업자 로그 확인
4. 필수 환경변수와 포트 충돌 확인

### WSL 빌드 컨텍스트의 xattr 권한 오류

Windows 드라이브(`/mnt/c` 등)의 저장소에서 `failed to xattr ... .tmp-pytest-* : permission denied`가 나오면 BuildKit이 오래된 테스트 임시 디렉터리의 Windows ACL을 읽지 못한 상태입니다. `.dockerignore`에 포함된 경로도 전송 준비 중 metadata 조회에서 먼저 실패할 수 있습니다.

`git status --short --untracked-files=all`로 해당 경로가 Git 비추적 임시 디렉터리인지 확인한 뒤 그 경로만 Windows에서 권한을 복구하거나 저장소 밖으로 이동하세요. 접근 거부로 정리할 수 없으면 WSL 내부 파일시스템(`~/...`)의 clean clone에서 설치 절차를 다시 실행합니다. 이 문제를 고치기 위해 Compose volume을 삭제하거나 `down -v`를 실행하지 마세요.

### 제한적인 umask 뒤 Git 갱신 파일의 읽기 권한 오류

Linux 운영 계정의 `umask`가 `0077`처럼 제한적이면 fast-forward 갱신으로 새로 쓰인 tracked 파일이
`0600`으로 만들어질 수 있습니다. Docker build context가 이 권한을 보존하면 비루트 migration·API 사용자가
새 모듈을 읽지 못해 `Permission denied`와 함께 migration이 중단될 수 있습니다.

먼저 작업 트리가 clean이고 오류 경로가 방금 갱신된 tracked 파일인지 확인하세요. 해당 파일만 Git index의
일반 파일 모드(`0644`) 또는 실행 파일 모드(`0755`)로 복원한 뒤 `config --quiet`와 공식 운영 스크립트를
처음부터 다시 실행합니다. `.env`, `secrets/`, `logs/`, Compose volume에는 이 복구를 적용하지 않습니다.
저장소 전체에 `chmod -R`을 실행하거나 `down -v`, volume 삭제로 복구하지 마세요. 이 환경 차이를 자동으로
정규화하는 배포 전 검사는 Git 설치의 운영 스크립트에는 아직 없습니다. 로컬 패키지 설치를 갱신하는
`scripts/update-local-install.sh`는 worktree를 umask 022로 만들고, 적용 전에 새 이미지를 실행 사용자로 점검해
같은 문제를 막습니다.

### 로컬 패키지 업데이트가 멈췄을 때

`railwait update --package …`나 `scripts/update-local-install.sh`의 적용이 실패하면 작업이 `failed` 또는
`recovery_required`로 남습니다. `failed`는 새 작업 차단 전에 멈춘 경우라 서비스와 보존 패키지가 그대로입니다.
Windows에서 보존 패키지 교체가 거부된 경우도 새 작업 차단 전이라 `failed`로 끝납니다.
`recovery_required`는 유지보수 gate를 닫은 뒤 멈췄거나 보존 패키지를 이전 패키지로 되돌리지 못한 경우이며 CLI가
자동으로 되돌리지 않습니다. 이때 앱 서비스가 멈춰 있을 수 있으므로 다음 순서로 기록된 이전 버전을 다시 띄웁니다.
작업이 `replacing_package`나 `draining` 단계에서 멈췄다면 서비스는 바뀌지 않았으므로, 1단계 뒤 `railwait status`가
이전 버전으로 healthy이면 2·3단계를 건너뛰고 4단계로 갑니다. 이때 gate가 이미 열려 있으면 gate는 바꾸지 않습니다.

1. 새 CLI로 `railwait status --path <설치 폴더> --job <작업 ID>`를 실행해 멈춘 단계를 확인하고,
   `.railwait/install.json`의 `release`가 이전 버전인지 봅니다. 설치 기록은 새 서비스 확인이 끝난 뒤에만 바뀝니다.
   작업 기록에 `previous_package`가 남아 있으면 보존 패키지를 바꾼 뒤 프로세스가 강제 종료됐거나 되돌리기가 거부된
   것입니다. Windows라면 패키지 파일을 잡고 있는 프로그램을 먼저 닫습니다. `.railwait/local-package`가 있으면(새 패키지이거나
   일부만 지워진 상태) 다른 이름으로 옮겨 두고 `previous_package` 폴더를 `.railwait/local-package`로 되돌린 다음 진행합니다.
2. 실패한 one-shot 로그(`docker logs <compose_project>-migration-1`)로 DB를 바꾸기 전에 멈췄는지 확인합니다.
   migration이 일부라도 실행됐다면 이 절차를 진행하지 말고, `backups` 볼륨의 업데이트 직전 암호화 백업을 기준으로
   복구 방법을 따로 정합니다.
3. 설치 폴더에서 CLI와 같은 인자로 이전 버전을 다시 띄웁니다. 값은 모두 `install.json`에 있고, CLI처럼
   `COMPOSE_DISABLE_ENV_FILE=1`을 둡니다. `.env` 내용은 출력하지 않습니다.

   ```console
   docker --host <docker_endpoint> compose --project-name <compose_project> \
     --project-directory <설치 폴더>/releases/<이전 버전> --env-file <설치 폴더>/.env \
     -f <설치 폴더>/releases/<이전 버전>/compose.release.yml --profile <프로필> <명령>
   ```

   `<명령>`으로 `up --no-deps --force-recreate --abort-on-container-exit --exit-code-from migration migration`,
   같은 형식의 `log-init`, 그다음 `up -d --force-recreate --no-deps --wait --wait-timeout 180 <서비스…>`를 차례로
   실행합니다. 서비스 목록은 `expected_images`에서 `postgres`·`redis`·`migration`·`log-init`을 뺀 이름입니다.
4. `railwait status --path <설치 폴더>`가 이전 버전으로 healthy인지 확인한 뒤
   `.railwait/manager/control/maintenance.json`을 같은 `generation`의 `"closed": false`로 바꿉니다. 같은 폴더의
   임시 파일에 쓰고 `0644`로 바꾼 다음 이름을 바꿔 원자적으로 교체합니다. 위 Compose 인자에 `run --rm --no-deps -T api
   python -m rail_waitlist.maintenance --status`를 붙여 `"closed": false`인지 확인합니다.
5. 실패한 작업이 남긴 `releases/<새 버전>` 폴더는 설치 기록이 쓰지 않는 것을 확인한 뒤 지웁니다. 남아 있으면 다음
   업데이트가 번들 비교에서 멈춥니다. 원인을 고친 뒤 업데이트를 처음부터 다시 실행합니다.

volume 삭제나 `down -v`로 복구하지 마세요. 이 절차를 자동화한 복구 명령은 아직 없습니다.

### 앱 업데이트 버튼이 반응하지 않을 때

1.4.5까지는 서버가 업데이트 요청을 거부하면 화면이 그 안내를 곧바로 지워, 버튼이 반응하지 않는 것처럼 보였습니다.
1.4.6부터는 거부 사유와 할 일이 화면에 남습니다. 요청이 받아들여지면 설치 폴더의 `.railwait/manager/status/jobs/`에
작업 기록이 생기므로, 기록이 없으면 API 로그에서 `POST /api/v1/system/update`의 응답 코드를 확인합니다.

1.4.3·1.4.4에서 원격 접속을 켠 설치를 이 컴퓨터의 로컬 주소로 열었다면, 서버가 그 요청을
`untrusted or missing Origin`(403)으로 거부합니다(1.4.5에서 고침). 원격 접속(HTTPS) 주소로 로그인해 업데이트하거나
설치 CLI로 올립니다.

```bash
railwait update --path <설치 폴더> --dry-run
railwait update --path <설치 폴더> --target <표시된 버전> --plan <표시된 계획 ID>
```

CLI도 관리 서비스에 같은 업데이트 작업을 제출하므로 서명 확인, 작업 종료 대기, 암호화 백업, 적용, 상태 확인을 똑같이
거칩니다. 계획 ID는 15분 동안 유효합니다.

### 관리자 API 503(매니저 사유 3종)

업데이트·서버 설정·재시작 관리 API는 설치 CLI가 등록한 관리 서비스(매니저)와 파일 IPC로 동작합니다.
요청 시점에 매니저의 준비 상태를 확인할 수 없으면 아래 503 사유를 `detail`로 반환합니다. 세 경로 모두
관리자 인증이 필요하며, 사유 문자열은 응답 본문의 `detail`에 그대로 담겨 옵니다.

| 503 `detail` | 발생 경로 | 발생 조건 |
| --- | --- | --- |
| `update_manager_unavailable` | `POST /api/v1/system/update` | 관리 디렉터리(`RAILWAIT_MANAGEMENT_DIR`)나 업데이트 토큰 파일이 설정되지 않음, 매니저 상태 파일(`status/manager.json`)이 없거나 형식이 오류임, `state`가 `ready`가 아님, 하트비트가 10초를 초과함, 요청 파일 게시 실패 |
| `update_manager_unavailable` | `GET /api/v1/system/update/jobs/{id}` | 작업 기록 파일(`status/jobs/<id>.json`) 읽기 또는 검증 실패. 관리 디렉터리가 설정되지 않았거나 형식이 맞지 않는 식별자는 404를 반환합니다 |
| `settings_manager_unavailable` | `POST /api/v1/system/settings` | 관리 디렉터리가 설정되지 않았거나 매니저가 준비 상태(`state=ready`이고 하트비트가 10초 이내)가 아님 |
| `restart_manager_unavailable` | `POST /api/v1/system/restart` | 관리 디렉터리가 설정되지 않았거나 매니저가 준비 상태(`state=ready`이고 하트비트가 10초 이내)가 아님 |

상태 조회 시에는 이 503을 반환하지 않습니다. `GET /api/v1/system/update`와 `GET /api/v1/system/settings`는
같은 사실을 상태 모델의 `reason`으로 나타내며, 관리 디렉터리 미설치는 `managed_install_required`,
매니저 미준비는 `manager_unavailable`입니다.

웹 화면은 설정·재시작 요청 시 503 오류가 발생하면 사유와 관계없이 동일한 확인 안내를 표시하고, 업데이트 화면은 상태
조회의 `reason`으로 안내합니다. 서버 설정 화면은 `설치한 컴퓨터의 관리 서비스와 Docker 실행 상태를
확인해 주세요. 관리 서비스가 준비되면 이 화면에서 서버 설정을 바꿀 수 있습니다.`를 표시하며, 업데이트 화면은
`manager_unavailable`을 `설치한 컴퓨터의 관리 서비스와 Docker 실행 상태를 확인해 주세요.`로 알립니다
(`apps/web/src/features/settings/useServerSettings.ts`, `apps/web/src/features/settings/SystemUpdateSettings.tsx`).

매니저가 준비되어 있으면 503 대신 인접한 409 오류가 발생할 수 있습니다. 계획이나 대상 버전이 바뀌면
`update_plan_changed`, 설정 스냅샷이 없으면 `settings_manager_upgrade_required`, 재시작 기능을
제공하지 않으면 `restart_manager_upgrade_required`, 화면에 표시된 지문이 바뀌면 `settings_changed`입니다.
서버 설정 화면은 409 계열을 별도로 안내하므로 503과 혼동하여 재시도하지 마세요.

복구는 설치된 컴퓨터에서 시작합니다. 관리 서비스 프로세스와 Docker 실행 상태를 확인하고, 서버 설정
화면의 안내에 따라 한 줄 설치 명령을 다시 실행하여 관리 서비스를 재등록합니다(데이터와 설정은 그대로
유지하는 절차입니다). 업데이트 경로의 단계별 절차는 [앱 업데이트 버튼이 반응하지 않을 때](#앱-업데이트-버튼이-반응하지-않을-때)와
[API 개발 안내](../apps/api/README.md)의 관리형 설치 단락을 따릅니다.

### 로그인할 수 없음

- 최초 관리자 등록이 이미 끝났는지 확인합니다.
- 접속 주소가 `AUTH_ALLOWED_ORIGINS`에 등록한 주소와 정확히 같은지 확인합니다. 1.4.5부터 이 컴퓨터의 loopback
  주소(`localhost`·`127.0.0.1`·`[::1]`)는 등록하지 않아도 됩니다.
- 원격 접속을 켠 1.4.4 이하 설치에서 이 컴퓨터의 로컬 주소로 설정을 저장하면 `untrusted or missing Origin`이
  나옵니다. HTTPS 주소로 로그인해 웹의 **앱 업데이트**로 1.4.5 이상을 적용합니다.
- HTTPS에서 `AUTH_COOKIE_SECURE=true`인지 확인합니다.
- 서버 시간을 확인합니다.

### 열차가 보이지만 좌석을 등록할 수 없음

시간표와 좌석 정보는 서로 다릅니다. 좌석 상태의 근거가 없거나 감시 기능이 꺼져 있으면 등록 버튼을 열지 않습니다.

v1.2.2부터 자동 예매는 첫 목록에 대상 열차가 있어 더보기를 건너뛰어도 좌석 선택 전에 현재 공개 안내를
확인합니다. v1.2.3부터 특정 공지 문구 대신 공식 검색 경로·공지창 구조와 유일한 `창닫기/닫기`를 검증하고,
사라진 뒤 열차·객실을 다시 확인합니다. `phase=pre_request kind=unknown`과
`reservation_clicked=false`는 예약 요청 전 중단입니다. `seat_clicked=true`만으로 객실 선택 완료나
예약 성공을 뜻하지 않습니다. 기존 보류 건에 객차·좌석 상관 근거가 없으면 공식 내역 확인이
`official_evidence_insufficient`에 머무를 수 있으며, 자동 재제출을 허용하는 근거로 사용하지 않습니다.

v1.2.1부터 공식 조회 실패 뒤 TAGO 시간표를 사용해도 실제 실패 사유를 보존합니다. `미설정`은
조회 기능이 꺼진 경우, `조회 지연`은 제공원 실패, `조회 제한`은 보호 응답으로 구분합니다.
이전 버전은 fallback에도 `source_not_configured`가 남아 정상 설정을 `미설정`으로 안내했습니다.
설정 상태와 sidecar의 `provider_query_completed`를 함께 확인하세요. 2026년 9월 30일
Oracle의 10월 1일 대전→서울 12:00~18:00 조회는 새 공식 `승차권 예매기간 확대` 안내 팝업이
`더보기` 클릭을 가려 `repeated_window actions=1 rows=10`과 `stage=expand_results_incomplete`로
실패했습니다. 설정·health·로그인은 정상이었습니다. 이 서명이 반복되면 제한시간을 늘리기 전에 공식
안내 팝업과 클릭 대상의 겹침을 확인합니다. 현행 읽기 조회는 공지 내용이 갱신돼도 구조가 검증된 창의
닫기만 처리합니다. 겹친 공지·이어지는 공지는 최대 5개·5초 동안 순서대로 닫고, 긴 공지는 닫기까지
스크롤합니다. 닫힌 로그는 v1.3.2부터 `event=search_notice_dismissed strict=N fallback=M`입니다(v1.3.1까지는 `kind=public_search_notice count=N`).
v1.2.1~1.2.2의 유형은 `booking_window_expansion`이었습니다. 미확인 창은
`search_notice_unrecognized`, 닫기 후 남거나 재등장한 같은 공지는 `search_notice_persisted`,
처리 상한은 `search_notice_action_limit`, 버튼을 찾은 뒤 창 변경은 `search_notice_changed`,
클릭 전달 결과 불명은 `search_notice_close_unknown`으로 실패합니다. 공지 원문·링크·fingerprint는
로그에 남기지 않습니다. checkbox·본문 링크·동의·선택형 안내는 이 경로에서 행동하지 않습니다.
재사용 브라우저에서는 팝업이 첫 결과 snapshot보다 늦게 나타날 수 있어 `더보기` 클릭 직전에도 현재
modal을 관측합니다. 첫 조회 성공만으로 복구를 판정하지 말고 같은 조건의 이어지는 조회도 확인하세요.
v1.2.7은 일반 검색 폼의 역 선택 직전에도 현재 공지를 처리합니다. 첫 화면 이후 뜬 공지가 역 버튼을
가리면 `choose_origin / dialog` 대기 실패로 끝날 수 있으므로, 이 경우는 조회 제출 후 HTTP 500과
구분합니다. v1.2.8은 첫 역 클릭 이후의 공지도 검색창 대기 중에 처리합니다. 검증된 공지를 닫고
검색창이 여전히 없을 때만 역 버튼을 한 번 더 누르며, 불확실 닫기·단순 시간 초과·보호·업무 오류에는
재클릭하지 않습니다. 조회 제출은 반복하지 않습니다.
자세한 재현과 수정 근거는 [운영 장애 기록](INCIDENTS.md)에 있습니다.

2026년 12월 8일에도 같은 계열이 반복됐습니다. 설 연휴 승차권 예매 안내 팝업이 첫 행 렌더 직후 약 0.2초에
마운트되며 클릭 직전 modal 관측과 클릭 디스패치 사이에 끼어들었고, `더보기` 클릭이 팝업의 이미지에 먹혀
같은날 조회 5회가 `repeated_window actions=1 rows=10`·`stage=expand_results_incomplete`로 실패했습니다.
CDP 클릭 로거로 클릭 좌표의 실제 이벤트 대상이 팝업 `IMG`임을 확인했고, 팝업만 닫으면 실클릭이 행을
10→20으로 늘리는 것도 확인했습니다. 이 수정부터는 클릭 직전 버튼 좌표를 히트 테스트해 오버레이에
가려져 있으면 공지 해제를 한 번 더 시도하며(`event=result_click_covered`), 클릭 후 성장이 없으면
growth 대기가 끝난 시점에 공지 해제를 한 번 더 시도한 뒤 재클릭합니다(`event=result_expansion_retried`).
해제할 공지가 없거나 재클릭도 실패하면 기존 fail-closed(`repeated_window`) 판단이 그대로 유지됩니다.

v1.3.1부터 `1일간 그만보기` 체크박스가 있는 공지에서는 닫기 버튼 외에 `설문 참여하기` 같은 버튼이
하나 더 있어도 닫기를 인식합니다(2026-11-10 관측: 제5차 국가철도망 구축계획 설문 팝업의 `search_notice_unrecognized`).
인식 조건은 기존 창 구조 검증 뒤에 `창닫기/닫기` 문구 버튼이 정확히 1개이고, 버튼이 2개일 때는 체크박스 마커가
있을 때만 허용하는 방식입니다. 클릭 대상은 항상 닫기 버튼이며 나머지 버튼은 누르지 않습니다. 체크박스 없는 2버튼 창
(예약 선택 등)은 전처럼 `search_notice_unrecognized`로 닫지 않습니다.

v1.3.2부터는 창 구조 자체가 완전히 바뀐 팝업을 위해 완화 인식 단계를 추가했습니다. 검증된 창이 없으면
입력상자·선택상자·폼이 없고 닫기 문구(창닫기·닫기·close·X) 단추가 정확히 1개인 모달(aria-modal 또는
네이티브 `<dialog>`)을 그 단추로 닫고, 대화형 컨트롤이 전혀 없는 단일 모달에는 Esc를 한 번 보내 페이지
자신의 닫기 동작(네이티브 dialog는 close())을 기다렸다가 사라진 화면을 확인한 뒤에만 다음 동작을
진행합니다. 닫기 단추가 2개 이상이거나 닫기 단추가 숨겨진 채 다른 동작 버튼이 있는 창, 입력이 섞인 창,
Esc에 응답하지 않아 남는 창은 fail-closed로 `search_notice_unrecognized`·`search_notice_persisted`로
중단합니다. 닫지 못한 채 실패하면 `KORAIL_NOTICE_OBSERVATION_REDIS_URL`이 설정된 adapter에서 원문을
뺀 구조 요약(클래스·닫기 단추 레이블·입력 요소) 1줄을 Redis에 48시간 저장하고, 설정의 로그·진행 상태
"닫지 못한 팝업" 카드에 관측 시각·단계·닫기 시도 방법·시도 횟수와 함께 표시합니다. 원문·링크·쿠키는
저장하지 않습니다. 어댑터는 이 key 하나에만 쓰는 전용 ACL 계정을 두지 않고 기본 Redis 계정으로
붙입니다(저장되는 내용이 원문 없는 구조 요약이라 권한 절감보다 단순함을 택했습니다). `KORAIL_NOTICE_OBSERVATION_REDIS_URL`는 `.env`로 덮어쓸 수 있고 기본값은 `redis://redis:6379/0`입니다.

v1.4.1부터 공지는 화면에 실제로 그려진 창에서 판정합니다. 2026년 11월 17일 코레일이 공지 체크박스에
`title="1일간 그만보기 선택"`을 더하자, 모든 라벨이 어휘와 정확히 같아야 한다는 이전 규칙이 공지를 거부해 KORAIL
조회가 모두 `search_notice_unrecognized`로 멈췄습니다. 이제 눈에 보이는 라벨을 기준으로 하고 접근성 이름의
`선택`·`체크` 같은 장식은 허용합니다. 공지 근거(코레일 공지 틀 또는 그만 보기 표시)가 있으면 설문·이벤트 단추나
링크가 늘어도 닫기 단추만 눌러 닫습니다. 판정 기준은 [안전 원칙](POLICY_AND_SAFETY.md)을 따릅니다.

설정의 `닫지 못한 팝업` 카드는 마지막으로 닫지 못한 창의 단계, 판정 경로(`기존 공지 틀 판정`·`변형 공지 판정`),
닫기 횟수와 자동으로 닫지 않은 이유를 보여 줍니다. 구조 요약은
`div aria-modal=true dialog evidence=layer+reminder 1 controls [close] inputs [reminder] panel 560x840 blocking`처럼
창 종류, 공지 근거, 단추·입력 유형, 화면에 그려진 패널 크기와 화면을 가리는지만 담습니다. 다음 공식 조회가 성공하면
KORAIL 어댑터가 이 기록을 지우므로, 카드가 남아 있으면 그 뒤로 성공한 KORAIL 조회가 없었다는 뜻입니다.

| 이유 코드 | 화면 문구 | 먼저 확인할 것 |
| --- | --- | --- |
| `no_public_evidence` | 코레일 공지 틀이나 '오늘 그만 보기' 표시가 없는 창 | 새 공지 형식인지, 로그인·오류·보호 안내인지 |
| `no_close_control` | 닫기·창닫기·X 단추를 찾지 못함 | `확인`만 있는 안내인지, 닫기 이름이 새 어휘인지 |
| `ambiguous_close_label` | 닫기 단추 이름에 결제·동의 같은 다른 행동이 섞임 | 닫기와 다른 행동이 한 단추에 묶였는지 |
| `close_unavailable` | 닫기 단추가 가려졌거나 누를 수 없는 상태 | 다른 창이 위에 겹쳤는지, 단추가 비활성인지 |
| `reminder_label_conflict` | 체크박스 이름이 '그만 보기'와 다름 | 동의·수신 체크박스인지, 새 그만 보기 문구인지 |
| `input_field` | 입력·선택 칸이 있는 창 | 입력 양식이 있는 안내인지 |
| `form_submission` | 양식 제출과 연결된 창 | 제출 단추가 있는 양식인지 |
| `embedded_frame` | 공지 본문 밖에 다른 화면이 삽입된 창 | 결제·인증 화면 삽입인지 |
| `nested_dialog` | 창 안에 다른 창이 겹쳐 있음 | 공지 안에 다른 대화상자가 열렸는지 |

새 형식을 지원할 때는 카드의 구조 요약과 이유를 근거로 공개 검색 화면을 로그인 없이 다시 열어 실제 DOM과 화면을
확인하고, 고정 fixture 회귀를 먼저 추가합니다. 정상 동작은 어댑터 로그의
`event=search_notice_dismissed strict=N fallback=M` 다음 `event=provider_query_completed outcome=success`로 확인합니다.

### 운행·예매 상태 관측 안내가 보임

- `관측 오류 · 재시도 예정`은 같은 후보의 최신 공식 관측이 오류로 끝난 상태입니다. provider·rail worker 로그와 다음 관측 목표를 함께 확인합니다.
- `목록 불완전 · 재시도 예정`은 운영사가 응답했지만 감시 중인 좌석 등급이 결과 목록에 없던 상태입니다. 공식 출처 장애가 아니라 목록이 아직 다 펼쳐지지 않은 경우이며, 브라우저 session 교체 직후에 자주 나타납니다. 좌석 상태는 여전히 fail-closed로 남고 다음 관측에서 대부분 회복되므로, 이 안내만으로 출처 장애 조사를 시작하지 않습니다. 어댑터 로그의 `train_count`가 평소 값보다 작은 구간과 대조하면 확인할 수 있습니다.
- 특정 route에서 `관측 오류 · 재시도 예정`이 계속 쌓이면 sidecar 로그의 `stage=http_replay`와 `event=cold_reinit source=http_replay`를 먼저 봅니다. `reason=source_unavailable`이 반복되면 공식 출처 장애가 아니라 캡처한 replay 재료가 더 이상 재생되지 않는 경우이며, `event=capture_suspended` 뒤에는 브라우저 조회만으로 관측이 이어져야 합니다. 브라우저 조회까지 실패할 때만 공식 출처 장애로 다룹니다.
- 활성 감시의 `관측 일시 대기`는 API가 공개한 `cooldown_until`까지 운영사 호출을 미룬 상태입니다. 일시정지·결제·완료·만료 뒤 남은 과거 cooldown은 표시하지 않습니다. 조회 대기 중 수동 반복 호출로 우회하지 않습니다.
- `관측 지연 · 응답 대기 중`은 활성 작업이 유휴 상태인데 브라우저 화면 시각 기준으로 `next_check_at`이 30초 넘게 지난 경우입니다. 이는 장애 확정이 아닌 지연 진단 신호입니다. 마지막 성공이 매진이어도 독립적으로 표시되므로 기기 시각, scheduler, rail worker 큐, provider별 단일 실행과 sidecar health를 확인합니다.
- 정상 성공 관측, 현재 처리 중인 요청, 다음 목표 30초 이내에는 과거 운행 projection의 현재형 문구와 만료 chip을 숨깁니다. 홈의 `최근 확인 HH:mm:ss`와 `다음 좌석 관측 목표 HH:mm:ss`를 비교해 실제 갱신 여부를 확인합니다.

### 알림이 오지 않음

- 채널이 활성 상태인지 확인합니다.
- 설정 화면에서 테스트 전송을 실행합니다.
- `notification-worker` 로그에서 발송 처리 결과를 확인합니다.
- Web Push는 브라우저의 알림 권한과 서비스 워커 상태를 확인합니다.
- Chrome·Edge·모바일 가운데 일부 기기만 받지 못하면 해당 기기에서 `OS 알림`을 다시 열어 현재 기기 상태와 전체 활성 기기 수를 확인합니다. 다른 기기에서 시험 버튼을 누른 결과로 현재 기기의 수신 여부를 판단하지 않습니다.
- 전체 활성 기기 수에 현재 기기가 포함되지 않으면 그 브라우저에서 연결을 다시 켭니다. 한 기기의 만료 구독이 비활성화되어도 다른 활성 기기의 구독을 덮어쓰거나 끄지 않습니다.
- Android 알림창에는 보이지만 화면 위 팝업이 없으면 해당 브라우저 또는 설치된 PWA의 알림 설정에서 알림 중요도와 `화면에 팝업 표시`를 확인하고, 방해 금지와 알림 쿨다운도 확인합니다.
- 좌석 발견 직후 예매 진행 알림을 연속으로 시험하면 Android 15 알림 쿨다운의 영향을 받을 수 있습니다. 단일 테스트 알림을 2분 이상 간격으로 비교하고, 해당 알림 카테고리가 `긴급`인지 확인합니다.
- 알림을 눌러도 PWA가 열리지 않으면 설치된 PWA와 브라우저를 완전히 종료한 경우와 이미 실행 중인 경우를 각각 시험하고, 서비스 워커가 최신 버전인지 확인합니다.
- 앱을 보고 있는 동안 `실시간 알림`이 갱신되지 않으면 네트워크 연결과 `/events` SSE 또는 대기 목록 갱신이 정상인지 확인합니다. Push 내용 자체를 현재 좌석 상태로 사용하지 않습니다.
- `실시간 알림`의 X로 닫은 과거 카드가 재접속 뒤 다시 나타나면 같은 브라우저 origin인지, 사이트 데이터가 삭제됐거나 localStorage가 차단되지 않았는지 확인합니다. 닫기 ledger는 기기 간 동기화하지 않으며 같은 subject의 더 최신 revision은 정상적으로 다시 표시합니다.
- KORAIL 예매 카드가 `자동 예매 요청 시작`이나 `철도사 응답·공식 결과 대기`에서 멈추면 main API의 `/events` 연결과 `watch.reservation_progressed`·`watch.reservation_result` outbox, 같은 시각의 `GET /watches` 최신 attempt를 함께 확인합니다. 최신 attempt가 아직 `PENDING`이면 worker·maintenance 경로를 점검하고, 이미 `finished_at`과 `NOT_AVAILABLE`·`FAILED`·`UNKNOWN`을 가진다면 canonical 목록 갱신이 같은 watch의 진행 카드를 결과 카드로 교체해야 합니다. cursor 없는 신규 `/events`는 현재 outbox tail에서 시작해야 하므로 과거 outbox 행 수에 비례해 최신 event가 늦어지면 구버전 API 이미지가 섞였는지 확인합니다. 진행 이벤트는 `authenticated_session_ready → target_rechecked → seat_selected → reservation_requested`의 누적 prefix여야 하며, 웹의 `객실 등급 선택`에 대응하는 `seat_selected`는 일반실·특실 운임 control 선택이지 호차·좌석번호 선택이 아닙니다. 같은 시도의 중복·역순·미래 시각은 화면에서 거부됩니다. 빠른 단계가 한 SSE poll 안에 함께 전달되는 것은 정상입니다. Pydoll의 `Page load timeout ... LOAD_EVENT_FIRED` 뒤 `KORAIL direct navigation load signal timed out; validating current DOM`이 남으면 로드 완료 신호만 늦은 상태를 현재 DOM·정확 열차 검증으로 이어간 것입니다. 후속 진행 또는 결과 이벤트를 함께 확인하세요.
- Oracle에서 `source_unavailable:session_keepalive`가 반복되면 예약 control click 여부와 저장된 progress를 먼저 확인합니다. progress가 비고 click이 모두 false면 예약 전 session probe 실패이며 공식 예약 결과 불명이 아닙니다. 배포 코드는 해당 reused generation을 폐기하고 fresh 인증을 한 번만 수행해야 하며, 새 인증도 실패하면 control을 누르지 않고 끝내야 합니다. 먼저 scheduler를 멈추고 rail worker를 drain해 active·reserved·scheduled와 rail queue가 0인지 확인한 뒤 worker를 정상 종료합니다. DB나 volume을 지우지 말고, 동일 KORAIL 계정을 쓰는 로컬 환경의 API provider session manager와 sidecar까지 포함한 Compose profile 전체를 volume 보존 상태로 멈춘 뒤 한 환경만 재기동합니다.
- `GET /api/v1/watches`가 `progress_stages cannot occur after finished_at`으로 500을 반환하면 KORAIL sidecar와 main API 사이의 짧은 wall-clock 역행으로 저장된 과거 attempt인지 확인합니다. 현행 코드는 결과 저장과 조회 투영에서 `finished_at`을 모든 진행 시각 이상으로 정규화하고, `0034_progress_terminal_time` 마이그레이션이 기존 행을 보정합니다. 배포 뒤 Alembic head가 `0034_progress_terminal_time`인지, terminal attempt 가운데 진행 시각이 `finished_at`보다 늦은 행이 0건인지 확인합니다. 진행 시각을 삭제하거나 임의로 현재 시각으로 덮어쓰지 않습니다.
- provider 호출, rail worker 또는 외부 알림 발송이 멈춰도 시작 후 5분이 지난 `PENDING`은 전용 `maintenance-worker`가 다음 30초 주기 안에 `UNKNOWN`과 수동 확인 상태로 닫습니다. 5분 30초가 지나도 진행 카드가 유지되면 scheduler의 `recover-stale-reservation-attempts`, `maintenance-worker`의 `maintenance` 큐 수신 상태, `watch.reservation_result_requires_manual_check` outbox를 확인합니다. 이 복구는 예약 POST를 다시 보내지 않으며, 새로고침 뒤에도 확인된 단계와 수동 확인 카드를 canonical REST에서 복원합니다. 출발시간 경과로 감시가 끝났다면 카드도 감시 재개를 주장하지 않고 종료 상태와 공식 결과 수동 확인을 표시합니다.
- sidecar의 `/v1/reserve-once/stream` 연결이 terminal frame 전에 끊긴 경우 예약 POST를 재전송하지 않습니다. sidecar는 이미 시작한 예약 task를 종료까지 보존하고, main API는 불확실 결과를 `UNKNOWN`으로 기록해 즉시 재예매를 차단합니다. sidecar의 `reserve-once stream completed` 로그에서 닫힌 outcome/reason과 `reservation confirmation completed`의 purpose/outcome/source를 확인합니다. 최초 공식 확인이 `NOT_FOUND` 또는 `INCONCLUSIVE`이면 최소 30초 뒤 읽기 전용 확인이 예약되어야 합니다. 최초 `NOT_FOUND` 뒤 reconciliation도 `NOT_FOUND`이면 부재 확인을 닫고, 최초 결과가 `INCONCLUSIVE`였다면 첫 `NOT_FOUND` 뒤 30초 후 다시 `NOT_FOUND`여야 닫습니다. 그 뒤 같은 후보에 새 공식 `AVAILABLE`·`LIMITED`가 관측된 경우에만 `confirmed-absent-retry:<attempt_id>` episode가 한 번 생성되며, 같은 episode 또는 그 복구 시도의 재귀 반복은 허용되지 않습니다.
- KORAIL 예약 팝업은 `KORAIL reservation dialog phase=... kind=... control_shape=... dialog_count=... action=...`처럼 원문 없는 닫힌 필드로 기록합니다. `reservation_information`, `post_request_notice` 또는 명시적 운영 동의가 필요한 `generic_acknowledgement`에서 `dismiss_succeeded`면 공식 단일 확인을 예매 전후 단계·유형별 한 번 닫고 최신 DOM을 다시 본 것입니다. `reservation_information_consent`·`delay_consent`의 `consent_accept_succeeded`는 운영자가 `KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED=true`로 예약 안내와 지연배상 제한을 수락한 상태에서 정확한 `네`를 단계·유형별 한 번 누른 뒤 최신 DOM을 다시 보는 중입니다. 이후 `payment_required`면 정확한 결제 상세를 확인한 것입니다. `official_post_dialog_action_unresolved`, `official_notice_persisted`, `reservation_information_consent_persisted`, `delay_consent_persisted`, `...accept_result_unknown`, `...dismiss_result_unknown` 또는 버튼 판독 실패는 새 성공 근거가 없어 수동 확인으로 닫은 것이므로 다시 누르거나 예매 요청을 재전송하지 않습니다. 동의가 없거나 `kind=existing_reservation_choice|unknown`, `dialog_count=multiple`이면 추가 자동 동작을 하지 않습니다. `reserve-once stream completed outcome=action_required`를 좌석 미감지나 전송 실패로 바꾸지 말고 같은 시각의 최초 공식 확인을 함께 확인하며, `NOT_FOUND`이면 예약 요청을 반복하지 않습니다. 2026년 8월 13일 240편 사례 당시 대화상자의 정확한 DOM·문구는 확보하지 못했고, 새 정책 배포 뒤 실제 팝업의 자연 재발은 아직 운영 확인 전입니다. 검증을 위해 예약을 인위적으로 만들지 않으며 자연 재발 때 닫힌 로그와 최종 공식 확인만 대조합니다.
- `자동 예매 다시 시도`가 보이지 않으면 watch가 `WATCHING`, 자동 예매 정책, 출발 전 상태인지와 후보별 최신 attempt 가운데 서버가 정확히 하나에만 투영한 `manual_rearm_available`·`manual_rearm_reason`을 확인합니다. 결제보류 종료는 watch 전체의 최신 attempt에 공식 종료 근거가, `UNKNOWN`은 watch 전체에서 유일한 미해소 원본이 같은 계정 generation의 현재 `INCONCLUSIVE` 재확인 3회 이상 또는 `exhausted_unresolved`여야 합니다. 더 늦은 다른 후보 attempt가 있어도 유일한 원본 권한과 그 candidate context가 웹 대화상자에 이어져야 하고, 권한이 둘 이상이면 웹은 fail-closed로 버튼을 숨깁니다. 확인 요청이 409이면 다른 후보를 포함한 미해소 `UNKNOWN`·정확한 결제 근거, 진행 중 예약·미종료 보류·철도 계정 인증·provider capability·요청 reason과 필수 확인값을 먼저 점검합니다. 성공 시 candidate의 `manual_rearm_source_attempt_id`와 `manual_rearm_authorized_at`, `watch.manual_reservation_rearmed` outbox, 즉시 예약된 관측 작업을 순서대로 확인합니다. 버튼 성공만으로 provider 예약 호출이 생겨서는 안 되며 승인 시각 뒤의 같은 원본 후보 공식 `AVAILABLE`·`LIMITED` 관측과 source attempt를 가리키는 고유 manual child episode가 있어야 한 번 실행됩니다. child 결과가 다시 `UNKNOWN`이면 같은 수동 예외를 재귀 적용하지 않습니다.
- iPhone·iPad에서 OS 알림 연결이 보이지 않으면 iOS·iPadOS 16.4 이상인지와 홈 화면에서 PWA로 실행했는지 확인합니다. Safari 일반 탭의 상태를 설치형 PWA 수신 성공으로 기록하지 않습니다.

### 대기를 취소할 수 없음

`진행 중인 예매 요청은 취소할 수 없습니다` 또는 결제가 필요한 예약 안내가 나오면 운영사 요청이나 임시 예약이
이미 시작된 상태입니다. 외부 요청을 소급 취소하거나 로컬 기록을 먼저 지우지 말고, 화면에 남은 결과와 공식
예약 내역을 확인해 직접 결제 또는 취소합니다. 일반 감시 상태에서 취소가 성공했다면 이후 관측 결과는 저장·
자동예매 근거로 사용되지 않습니다. `내 예약`의 기록 삭제는 감시 취소와 별도이며 종료되지 않은 대기는 먼저
안전하게 취소해야 합니다.

### 보호 안내 또는 호출 제한

반복해서 요청하지 마세요. 서비스는 `macro_err1`처럼 공식 사이트가 반환한 보호 응답을 비밀번호 오류와 구분해
`provider_access_restricted`로 기록합니다. 이 코드는 사이드카가 자체적으로 로그인 간격을 조정할 때도 쓰이므로
코드만으로 철도사의 차단 여부를 판단하지 마세요.

[인증·조회·예약의 공통 대기](#인증조회예약의-공통-대기-v1211) 중에는 로그인과 좌석 조회를 멈춥니다.
보호 정지된 계정은 세션 수요가 없으면 대기가 끝나도 자동 로그인하지 않습니다. 수요가 있더라도 공통 대기와
[철도 계정](#철도-계정)에서 설명한 세션 관리자의 대기가 모두 끝나야 자동 로그인을 다시 시도할 수 있습니다.
공식 인증에 성공하면 KORAIL 좌석 관측을 재개합니다.

**공식 앱·웹 안내**: 보호 대기 중에도 좌석·열차 정보 재확인이 필요하면 공식 앱이나 홈페이지(웹)를
이용하세요 — POLICY_AND_SAFETY '자동화와 보호 조치'의 "다시 확인이 필요하면 공식 앱이나 홈페이지를
이용하세요" 지침과 같은 경로입니다. 이 확인은 어댑터의 자동 요청 예산과 무관하므로 보호 대기 중 자동
재시도 간격을 앞당기거나 대체하지 않습니다. 보호 해제 여부는 아래 **대기가 끝난 뒤 확인할 사항**을 참고하세요.

1. **대기**: 대기를 앞당기려고 계정을 다시 저장하거나 서비스를 재시작하지 마세요. 같은 계정 세대로 재시작해도 보호 정지는 유지됩니다.
   문제가 계속되면 공식 앱이나 홈페이지에서 직접 확인하세요.

2. **세션 관리 (프로필)**:
   - **`ephemeral` 프로필 (기본값)**: 브라우저를 새로 열 때마다 빈 프로필로 시작하므로 이전 로그인을 이어 쓸 수 없습니다.
     재시작 뒤 첫 로그인이 차단됐다가 보호 대기 후 재시도에서 성공한 사례는 [관리형 설치 검증 기록](#관리형-설치-검증-기록)에 있습니다.
   - **`dedicated_auto` 프로필 (영속)**: 서버에서 상시 운영한다면 이 프로필을 사용하여 재시작 후에도 기존 세션을 이어 쓸 수 있습니다.

**대기가 끝난 뒤 확인할 사항**

보호 정지 시 계정의 인증 상태를 강등하는 변경(`ccf3120`)은 1.5.5에 포함돼 배포됐습니다. 다시 시도할 수 있는 시간이
지나도 보호가 풀렸다고 판단하지 않습니다. API 로그에서
`Provider runtime prewarm completed provider=korail outcome=provider_blocked` 이후 `outcome=authenticated`가 기록됐는지
살펴보세요. 현재 계정의 보호가 풀렸는지는 서버 상태에서 확인해야 합니다. 로그가 없거나 로컬에서 세션을 다시 쓸 수
있다는 표시만으로는 보호가 풀렸다고 보지 않습니다.

`060b6f9`의 설정 화면은 연결된 계정이 보호 정지나 `보호 해제 미확인` 상태이면 저장된 성공 이력보다
`로그인 확인 보류`를 우선합니다. 새 대기 화면의 자동 예매 차단과 보호 정지 중 새 대기 생성을 409로 거부하고 예매 제출을
대기시키는 서버 동작은 1.5.5에 이미 포함됐습니다.
서버가 현재 계정 세대의 신선한 공식 세션을 확인해 보호를 해제하면 기존 조건에 따라 자동 예매를 다시 이용할 수 있습니다.

## 코레일 조회 제한 에피소드 감시

매 5분 크론(`13003fce9af9`)이 유지보수 프로필의 래퍼를 실행합니다.
래퍼 경로는 `~/.hermes/profiles/maint-korail/scripts/railwait-login-anomaly-cron.sh`입니다.
프로필 래퍼는 기존 로그인 감시를 처리한 뒤 저장소에 `scripts/railwait_query_restriction_watch.sh`가
있을 때만 이어서 실행합니다. 구현을 반영하기 전처럼 파일이 없으면 조회 제한 감시만 건너뜁니다.
프로필 래퍼의 첫 확인에서 어댑터나 워커 컨테이너를 찾지 못하면 두 스캐너 모두 실행되지 않습니다.
저장소 래퍼는 실행 중인 브라우저 어댑터 컨테이너를 찾아 `scripts/query_restriction_scan.py`에 넘깁니다.
두 감시 결과는 같은 `#유지보수` 채널로 전달합니다(크론 `deliver=origin`).

조회 제한 스캐너가 보고 가능(`11`)을 반환하면 래퍼가 헤더와 비민감 `SCAN`·`EPISODE_*`·`VERDICT`
줄을 출력합니다. 스캐너가 `0`을 반환하면 무음이고, 설정·원천 오류는 상태 보고와 별개로 오류 한 줄을
출력합니다. 래퍼의 종료 코드는 `0`이므로 크론 종료 코드만으로 로그 수집 성공을 판단하지 마세요.

| 채널 헤더 | 의미 |
| --- | --- |
| 🚨 `[조회 제한 감시 · 에피소드 시작]` | `EPISODE_START`: 새 에피소드의 첫 보고입니다. 이때만 리드 인계 멘션이 붙습니다. |
| ⏳ `[조회 제한 감시 · 지속 보고]` | `EPISODE_RENEW`: 재보고 간격이 지났고 이번 스캔에서 새 제한을 관측했습니다. |
| ✅ `[조회 제한 감시 · 복구 종결]` | `EPISODE_CLOSE status=RECOVERED`: 마지막 제한 이후에 조회 성공을 관측했습니다. |

상태 파일은 `$REPO/logs/query-restriction-scan/state.json`이며 Git에 포함하지 않습니다. 최상위
`QUERY_RESTRICTION` 아래 값은 모두 문자열입니다.

- `last_status`: `OPEN`(진행 중, 재보고 뒤에도 유지), `RECOVERED`(조회 성공 관측으로 종결),
  `STALE_CLOSED`(복구 관측 없이 정리, 채널 보고 없음)입니다. `NONE`은 에피소드 기록이 없을 때의 요약 상태입니다.
- `episode_first`, `last_event_ts`, `last_restriction_ts`, `last_report_ts`는 각각 첫 제한, 마지막 처리 관측,
  마지막 제한, 마지막 시작·지속 보고 시각입니다. `resolved_at`은 상태를 닫은 시각, `last_scan`은 마지막 판정 시각입니다.
- `reported_count`는 시작·지속 보고 횟수, `observed_count`는 제한 관측 횟수, `triggers`는 쉼표로 구분한 트리거 목록입니다.

**운영 대응:** 원천 오류가 보이면 크론 래퍼가 참조하는 저장소와 실행 중인 어댑터 컨테이너를 확인합니다.
시작·지속 보고가 오면 시각과 트리거를 조사 카드에 기록합니다. 종결은 조회 성공의 관측 결과일 뿐,
인증 복구나 보호 해제를 뜻하지 않습니다. 확인용 조회를 추가하거나 임의로 서비스를 재시작하지 마세요.

**상태 초기화가 필요한 경우:** 먼저 운영자와 초기화 시점을 조율하고 에피소드 기록을 보존한 뒤
`$REPO/logs/query-restriction-scan/state.json`만 삭제합니다. 삭제하면 중복 억제 기록이 없어집니다.
새 제한이 없어도 수집창에 남은 같은 마커로 다음 실행에서 시작 알림과 리드 멘션이 다시 나갈 수 있습니다.
초기화는 감시 기록만 지우며 코레일의 조회 제한이나 서비스의 보호 대기를 해제하지 않습니다.

마커·판정 기준·검증 기록은 [조회 제한 에피소드 감시](QUERY_RESTRICTION_MONITORING.md)를 참고하세요.

## 검증

저장소 전체 검증:

| Linux Bash | Windows PowerShell |
| --- | --- |
| `bash ./scripts/ops.sh verify` | `./scripts/ops.ps1 verify` |

GitHub Actions에서는 Ubuntu에서 Bash 구문, `ops.sh config`, 운영 명령의 stop 순서·실패 복구·profile·복원 무파괴 계약 테스트, API, 웹, PostgreSQL 경합 계약을 확인하고 KORAIL Chromium 컨테이너 검증은 별도 workflow로 분리합니다. 핵심 검증은 Web의 Node Playwright와 API의 Python Playwright가 잠근 서로 다른 Chromium revision과 OS 의존성을 각각 설치하며, 한쪽의 `npx playwright install` 결과를 다른 쪽에서 재사용하지 않습니다. Pydoll fixture는 운영 `Dockerfile.browser`와 같은 Google Chrome stable을 사용하며, CI에서 실행 파일과 버전을 확인한 뒤 경로를 명시합니다. Chrome이 없으면 실패하고 bundled Chromium으로 대체하지 않습니다. Python Playwright의 잠긴 Chromium 설치와 직접 CDP 검증은 그대로 유지합니다. `experimental-browser-verify`는 `linux/amd64`에서 외부 요청 없이 고정 fixture로 실제 Chromium 실행 경계를 확인합니다. `linux/arm64` 이미지 빌드 계약, OCI ARM64 네이티브 non-headless 실행과 배포 sidecar의 실제 읽기 조회는 별도 검증으로 완료했습니다. 핵심 API의 loopback fixture direct-CDP 테스트는 일회용 GitHub-hosted VM의 해당 검증 step에서만 정확한 test opt-in으로 Chromium 내부 sandbox를 끕니다. 실험 브라우저 테스트 이미지와 격리 full-stack E2E는 Chromium 내부 sandbox를 끄는 대신 비루트 사용자, 읽기 전용 루트, capability 제거와 권한 상승 금지 경계를 유지하고 전용 fixture 네트워크만 사용합니다. 운영 Chromium 서비스에는 이 실행 래퍼와 opt-in 환경값을 적용하지 않습니다. 릴리스의 `verify-api`, repository-verify, experimental-browser-verify의 Reservation controls는 테스트 전에 같은 VM에서 Chrome을 `about:blank`로 한 번 띄워, 새 러너의 첫 시작이 Pydoll의 시작 제한 시간을 넘기지 않게 합니다(sandbox는 Linux에서만 끔). 두 Playwright의 `--with-deps`가 받는 Ubuntu 패키지는 공용 액션 `.github/actions/playwright-apt-cache`가 러너 이미지 계열·CPU별로 캐시합니다. apt는 캐시에서 넘겨받은 파일도 서명된 패키지 목록의 해시와 맞을 때만 쓰고 다르면 다시 받으므로, 캐시는 내려받는 시간만 줄입니다.

### 전체 API pytest는 컨테이너 러너 기준 (make verify-api-container)

API 전체 테스트 검증은 컨테이너 러너(`make verify-api-container`)를 기준으로 합니다. `apps/api/Dockerfile.test`는 검증 전용 이미지로, pytest의 `test`·`browser` extra 의존성과 `uv.lock`이 잠근 Playwright 1.55.0 Chromium 바이너리, Pydoll fixture용 Google Chrome stable을 이미지에 굽고, 컨테이너 안에서 `pytest -n auto --dist loadfile`로 전체 스위트를 돌립니다. 호스트에 uv나 Playwright 브라우저가 없어도 동작하며(호스트 의존 0), 컨테이너는 네트워크 없이(`--network none`) 띄우므로 fixture·mock만 사용하고 철도 실계정에 접촉하지 않습니다. 이 이미지는 검증 전용이고 배포 산출물이 아니며, 운영 런타임 이미지(`Dockerfile`)와 브라우저 사이드카(`Dockerfile.browser`) 레이어는 그대로입니다. ruff·format ratchet·mypy는 기존 호스트 `make verify-api` 경로를 유지합니다. 통합 브랜치와 워크트리 어디서나 저장소 루트 컨텍스트로 같은 이미지를 빌드합니다.

유지보수 환경에서 `~/.hermes/scripts/korail-test-container.sh`를 쓸 때는 `--worktree` 뒤에 저장소 아래
`.worktrees/`에 있는 작업 디렉터리의 절대 경로를 지정합니다. 해당 디렉터리의 API 소스·테스트와
`compose.yml`·`.env.example`을 읽기 전용으로 마운트합니다. 선별 검증에는 `tests/…` 경로와 pytest 옵션을
넘기고, 테스트 인자를 생략하면 전체 스위트를 실행합니다. 컨테이너에서 외부 네트워크나 철도 실계정을
쓰지 않습니다. 로그인 설정은 [체크리스트의 선별 명령](../CHECKLIST.md#로그인-진단-정리-회귀-검증)으로
확인할 수 있습니다.

호스트 `make verify-api`의 pytest는 호스트에 설치된 uv와 Playwright 브라우저에 의존합니다. Chromium 바이너리가 없는 호스트에서는 브라우저 자동화·공지 조회 테스트군이 환경 이유로 실패·오류가 나므로, 호스트 실행 pytest는 부분 검증으로만 취급합니다. "전체 pytest 통과"를 보고하려면 컨테이너 러너 결과를 함께 확인합니다.

실제 외부 알림 채널, 공개 도메인, 철도사 계정, 실기기 동작은 자동 테스트와 별도로 확인합니다. Windows Chrome·Edge와 Android PWA를 각각 연결한 뒤 전체 활성 기기 수와 한 상태 변화의 세 기기 동시 수신은 아직 운영 환경에서 확인해야 합니다. Android에서는 PWA를 제거·재설치한 뒤 마스커블 런처 아이콘의 여백과 이전 아이콘 캐시를 먼저 확인합니다. 이어서 알림창 수신, 화면 위 팝업, 실행 중 PWA 포커스, 종료된 PWA 열기와 캐시된 첫 화면 표시 시간, 접속 중 `실시간 알림`을 확인합니다. 공식 인계는 기본 HTTPS 새 창 동작을 KORAIL·SRT 각각 확인하고, 코레일+ booking·ticket과 SRT main·ticket은 별도 QA 문서의 경로별 ADB·목적 화면·설치/미설치 브라우저 행렬을 통과하기 전까지 활성화하지 않습니다. SRT main과 고정 extra `btnNo=2` ticket을 서로 다른 목적지로 확인합니다. iPhone·iPad에서는 16.4 이상 홈 화면 설치, 사용자 탭에서의 권한 요청, foreground 간략 팝업, background 알림센터 수신, 알림 클릭 뒤 기존 PWA 포커스와 미실행 PWA 열기를 각각 확인합니다. Apple banner·Focus 결과는 foreground 팝업 검증과 구분합니다.


## HTTP 클라이언트 마이그레이션

API 소유 HTTP 클라이언트와 테스트 transport는 HTTPX2 2.16.0으로 전환했습니다.
임포트, 타입 참조와 공개 모듈 속성은 `httpx2` 이름을 직접 사용합니다.
기존 호환 모듈의 `httpx` 속성에 접근하던 호출자는 `httpx2` 속성으로 변경해야 합니다.
주입하는 client, transport, response와 예외도 모두 `httpx2`에서 생성해야 합니다.
프로세스 전체 import를 바꾸는 `alias_httpx()`는 사용하지 않습니다.
의존성에서 사용하는 기존 `httpx`·`httpcore`와 새 `httpx2`·`httpcore2`의 원시 요청 로그를 모두 차단합니다.

HTTPX2는 기본 TLS 검증에 운영체제 인증서 저장소를 사용합니다.
사용자 지정 CA와 프록시는 실제 운영 환경에서 별도로 검증해야 합니다.
기본 User-Agent도 `python-httpx2/<version>`으로 바뀝니다.
기존 timeout, redirect, 쿠키와 provider 안전 정책은 유지합니다.

참고: [HTTPX2 공식 마이그레이션 문서](https://pydantic.dev/docs/httpx2/get-started/migration/).
