# OpenID Connect 관리자 SSO

레일웨잇의 기본 로그인 방식은 로컬 관리자 ID와 비밀번호다. OpenID Connect(OIDC)로 전환하면 지정한 발급자의 관리자 한 명만 로그인할 수 있다. ID 토큰의 `sub`가 설정값과 일치하고 `groups` 배열에 `/railwait_admin`이 있어야 한다. 같은 그룹의 다른 계정과 하위 경로의 동명 그룹은 허용하지 않는다.

SSO를 켜면 로컬 가입과 비밀번호 로그인이 차단된다. 기존 계정의 설정, 감시 작업과 철도 계정 연결은 유지된다. 관리자를 바꾸면 새 관리자에게 이 데이터의 접근 권한도 넘어간다.

## 웹에서 설정하기

1. **설정 → 보안 → OpenID Connect (OIDC)**를 연다. **SSO 사용**을 켜거나 꺼진 상태에서 **OIDC 연결 설정**을 누르면 앱에 맞는 로그인 콜백과 백채널 로그아웃 주소가 표시된다. 두 주소를 공급자에 그대로 등록한다.
2. 발급자 URL, 클라이언트 ID, 클라이언트 비밀값, 관리자 ID 토큰의 `sub`를 입력한다. 같은 발급자와 클라이언트에서 비밀값과 `sub`를 비워 두면 저장된 값을 유지한다. 발급자 또는 클라이언트 ID를 바꾸면 두 값을 모두 다시 입력해야 한다.
3. 로컬 관리자 비밀번호로 확인한다. **연결 정보 저장**은 SSO를 끈 채 설정만 저장한다. 이때는 공급자에 접속하지 않는다. **SSO 사용**을 켜고 **인증 후 적용**을 누르면 공급자에서 본인을 확인한다.
4. 본인 확인이 끝나면 모든 기기의 레일웨잇 세션이 종료된다. **SSO로 로그인**을 눌러 다시 로그인한다. 등록에 실패하거나 취소하면 기존 로그인 방식과 설정이 유지된다.

SSO를 사용하는 중에 발급자, 클라이언트 또는 관리자를 교체할 때는 현재 관리자와 새 관리자 양쪽의 인증을 거친다. 같은 클라이언트의 비밀값만 교체할 때는 새 비밀값으로 본인 확인을 한 번 진행한다. 설정 변경 요청은 5분 안에 완료해야 한다. 서버와 공급자의 시계를 동기화한다.

SSO를 끄려면 같은 화면에서 **SSO 사용**을 끄고 로컬 관리자 비밀번호를 입력한 뒤 **인증 후 SSO 끄기**를 누른다. 처음부터 SSO로 설치해 비밀번호가 없으면 기존 계정에 사용할 ID와 새 비밀번호를 입력한다. 현재 공급자에서 본인 확인을 마쳐야 로컬 로그인으로 전환된다. 연결 정보는 암호화된 상태로 남는다.

같은 공급자에서 계정을 바꿀 때 기존 관리자에게 백채널 로그아웃이 오면 진행 중인 교체가 취소된다. 이때는 기존 관리자로 다시 로그인해 위 절차로 SSO를 끈다. 별도 브라우저 프로필에서 로컬 관리자로 로그인한 뒤 새 관리자의 `sub`를 입력하고 SSO를 켠다. 새 관리자가 공급자에서 본인 확인을 마치면 기존 계정으로는 SSO에 로그인할 수 없다.

## 적용 순서와 서버 조건

- 웹에서 저장한 로그인 방식과 연결 정보가 `.env`의 `AUTH_MODE`와 `OIDC_*`보다 우선한다. 웹 설정은 재시작 없이 적용되며 서버를 재시작해도 유지된다. 환경변수는 API 시작 시 별도로 검증하므로 `AUTH_MODE=oidc`이면 환경변수도 모두 유효해야 한다.
- `AUTH_ALLOWED_ORIGINS`와 `OIDC_REDIRECT_URI`에는 브라우저가 보내는 HTTPS 출처를 사용한다. 호스트 이름은 소문자로 쓰고 기본 포트 `:443`은 생략한다. 다른 포트는 앞에 0을 붙이지 않는다.
- `AUTH_COOKIE_SECURE=true`와 1~12시간의 관리자 세션을 사용한다. `SECRET_ENCRYPTION_KEY`와 `AUTH_SESSION_SECRET`에는 서로 다른 32바이트 이상의 무작위 값을 사용한다. 기존 설치의 키는 유지한다.
- 웹에서 입력한 발급자에는 기본적으로 공개 IP를 사용하는 HTTPS 443 포트로만 연결한다. 사설망이나 다른 포트를 쓰는 경우에는 서버의 `OIDC_ISSUER_URL`에 정확한 발급자 URL을 먼저 지정하고 API를 재생성한다. 이 예외는 `AUTH_MODE=local`에서도 설정할 수 있다.
- 콜백은 현재 HTTPS 출처와 `/api/v1/auth/oidc/callback`으로 결정된다. 앱의 접속 주소를 옮길 때는 이전 주소에서 SSO를 끄고 새 주소를 허용한 뒤 공급자의 등록 주소를 변경한다. 새 주소에서 다시 SSO를 켠다. 이전 주소에 접속할 수 없다면 아래 서버 복구 절차를 따른다.
- 관리형 설치의 일반 서버 설정 편집기에서는 인증 환경변수를 수정할 수 없다. 웹의 전용 보안 화면을 사용한다. 서버에서는 관리자 행의 `sso_settings_ciphertext`에 연결 정보를 암호화해 보관한다. 비밀값과 `sub`는 설정 조회 응답에 포함하지 않는다.

## 공급자 요건

공급자를 등록하기 전에 아래 조건을 확인한다. 인증, 토큰 교환과 공개키 조회 경로는 발급자가 제공하는 Discovery 문서에서 읽는다. 경로가 발급자 URL의 하위 디렉터리일 필요는 없다. 같은 호스트와 포트에서 제공하는 경로를 신뢰하므로 운영자가 관리하는 출처를 사용한다.

| 항목 | 요구 사항 |
|---|---|
| 발급자 | 공급자가 명시한 HTTPS `issuer`와 정확히 일치해야 한다. 루트 주소와 하위 경로를 지원한다. 주소 끝의 슬래시도 비교한다. |
| [OIDC Discovery](https://openid.net/specs/openid-connect-discovery-1_0.html#ProviderConfig) | 발급자 끝의 슬래시를 제거하고 `/.well-known/openid-configuration`을 붙여 조회한다. `authorization_endpoint`, `token_endpoint`, `jwks_uri`는 발급자와 같은 HTTPS 호스트와 포트를 사용해야 한다. 사용자 정보, 쿼리, 프래그먼트가 있는 주소와 서버 간 HTTP 리디렉션은 허용하지 않는다. |
| 로그인 | 기밀 클라이언트, Authorization Code, PKCE S256, `openid` 범위를 지원해야 한다. Discovery에서 `code`와 ES512를 제공하고 [RFC 9207](https://www.rfc-editor.org/rfc/rfc9207.html)에 따라 `authorization_response_iss_parameter_supported=true`와 콜백의 `iss`를 제공해야 한다. |
| 클라이언트 인증 | `client_secret_basic`을 우선한다. 인증 방식 목록이 없을 때도 이 방식을 쓴다. 공급자가 `client_secret_post`만 지원하면 요청 본문으로 인증한다. |
| 서명과 클레임 | ES512 서명과 EC P-521 공개키를 사용한다. ID 토큰은 해당 클라이언트만을 대상으로 발급한다. 서명 키의 `kid`는 유일해야 한다. `sid`와 `groups`는 로그인과 갱신 모두에 필요하다. 그룹은 전체 경로 `/railwait_admin`으로 매핑한다. |
| [설정 변경 시 재인증](https://openid.net/specs/openid-connect-core-1_0.html#AuthRequest) | `prompt=login`과 `max_age=0`을 처리하고 요청 이후의 인증 시각을 서명된 ID 토큰의 `auth_time`으로 제공해야 한다. |
| 권한 확인과 로그아웃 | 온라인 갱신 토큰과 갱신 시 새 ID 토큰이 필요하다. 백채널 로그아웃은 ES512로 서명된 `logout+jwt`와 만료 시각, 이벤트, `jti`, `sid` 또는 `sub`를 확인한다. |

## Keycloak 설정 예시

Keycloak 26.8.2를 기준으로 설명한다. 아래 예시에서 앱 주소는 `https://rail.example.org`, realm 주소는 `https://sso.example.org/realms/rail`이다. 두 서버가 서로의 HTTPS 인증서를 신뢰해야 한다.

1. Realm settings에서 서명용 ECDSA 키를 만든다. `ecdsa-generated` 공급자의 곡선은 **P-521**로 설정한다. 활성 서명 키 목록에 ES512가 있는지 확인한다.
2. Realm의 기본 서명 알고리즘을 **ES512**로 설정한다. 클라이언트 ID 토큰만 ES512로 지정하면 백채널 로그아웃 토큰은 기존 realm 기본값으로 서명될 수 있다. 이 변경은 다른 클라이언트에도 영향을 줄 수 있다. 기존 클라이언트가 다른 알고리즘을 요구하면 별도 realm을 사용한다.
3. OpenID Connect 클라이언트를 만들고 Client authentication과 Standard flow를 켠다. Implicit flow, Direct access grants와 Service accounts는 끈다. PKCE 방식은 S256, ID Token Signature Algorithm은 ES512로 고정한다. Valid redirect URIs에는 아래 콜백 한 개만 등록한다. 와일드카드를 쓰지 않는다. 인증 응답에 발급자가 포함되도록 Exclude Issuer From Authentication Response는 끈다.
4. 최상위 그룹 `railwait_admin`을 만들고 지정한 관리자만 추가한다. 클라이언트의 전용 scope에 Group Membership 매퍼를 만든다. Token Claim Name은 `groups`로 지정하고 Full group path와 Add to ID token을 켠다. 로그인과 갱신 모두에 적용되는 기본 scope여야 한다.
5. 클라이언트가 발급하는 ID 토큰의 `sub`를 확인한다. 기본 매핑에서는 일반적으로 사용자 ID와 같지만 pairwise 매핑을 쓰면 다를 수 있다. 이메일이나 사용자 이름을 넣지 않는다. 관리자는 Keycloak에서 MFA를 적용하는 것을 권장한다.
6. Backchannel logout URL을 등록하고 Backchannel logout session required를 켠다. Keycloak에서 이 주소로 POST할 수 있어야 한다. 로그인과 권한 재확인을 위해 온라인 refresh token 발급을 허용한다. 오프라인 접근 권한은 필요 없다.

| 용도 | 등록할 주소 |
|---|---|
| Valid redirect URIs | `https://rail.example.org/api/v1/auth/oidc/callback` |
| Backchannel logout URL | `https://rail.example.org/api/v1/auth/oidc/backchannel-logout` |

[Keycloak 관리자 안내서](https://www.keycloak.org/docs/latest/server_admin/index.html)와 [OIDC 엔드포인트](https://www.keycloak.org/securing-apps/oidc-layers)를 참고한다. 서명은 [RFC 7518 §3.4](https://www.rfc-editor.org/rfc/rfc7518.html#section-3.4)의 ES512만 허용한다. [백채널 로그아웃 규격 §2.4](https://openid.net/specs/openid-connect-backchannel-1_0.html#LogoutToken)에 따라 로그아웃 토큰도 만료 시각을 검증한다.

## 환경변수로 시작하기

웹 설정이 없으면 `AUTH_MODE=local`로 로컬 로그인하거나 `AUTH_MODE=oidc`로 OIDC 로그인을 사용한다. 처음부터 OIDC로 시작하는 예시는 다음과 같다. 보호된 `.env`에서 꺾쇠괄호 안의 값을 바꾼다. 비밀값은 CLI 인자나 로그에 남기지 않는다.

```dotenv
AUTH_MODE=oidc
AUTH_INITIAL_REGISTRATION_ENABLED=false
AUTH_ALLOWED_ORIGINS=https://rail.example.org
CORS_ORIGINS=https://rail.example.org
AUTH_COOKIE_SECURE=true
OIDC_ISSUER_URL=https://sso.example.org/realms/rail
OIDC_REDIRECT_URI=https://rail.example.org/api/v1/auth/oidc/callback
OIDC_CLIENT_ID=railwait
OIDC_CLIENT_SECRET='<공급자가 발급한 클라이언트 비밀값>'
OIDC_ADMIN_SUBJECT='<지정한 관리자의 sub>'
```

기존 DB를 백업한 뒤 Git 설치에서는 저장소 루트에서 다음 명령을 실행한다. 관리형 설치에서는 DB 마이그레이션 `0045_admin_oidc`와 `0046_admin_sso_settings`를 포함하는 버전을 사용한다.

```sh
docker compose config --quiet
docker compose build
docker compose up -d --force-recreate
docker compose ps -a
```

`migration`이 종료 코드 0으로 끝나고 API와 프록시가 정상인지 확인한다. 같은 버전에서 인증 환경변수만 변경했다면 `docker compose config --quiet`로 검증한 뒤 `docker compose up -d --no-deps --force-recreate --wait api`로 반영한다. 최초 OIDC 설치에서는 API 시작 시 비밀번호 없는 관리자 행을 하나 만든다. 기존 설치에는 계정을 추가하지 않는다.

## 세션과 권한 회수

- 로그인 요청과 설정 확인 요청은 브라우저에 연결되며 최대 5분 동안 한 번만 쓸 수 있다. 갱신 토큰은 세션별 키로 암호화해 서버에만 보관한다. 기본 Compose 구성에서 인증 응답에는 `Cache-Control: no-store`와 `Referrer-Policy: no-referrer`를 적용한다. 추가 프록시를 운영한다면 인증 경로의 쿼리 문자열, 요청 본문, Cookie, Set-Cookie, Referer, Authorization과 Location을 기록하지 않는다.
- 권한은 ID 토큰 만료와 직전 검증 시작 후 285초 중 먼저 오는 시각에 다시 확인한다. API 요청과 열린 이벤트 스트림에 같은 검사를 적용한다. 유휴 세션은 다음 요청에서 먼저 확인한다. 공급자 장애나 검증 실패 시 접근을 차단한다. 그룹에서 제외한 직후에는 이미 발급한 세션이 다음 검사까지 유효할 수 있다.
- 레일웨잇에서 로그아웃할 때는 공급자의 토큰 갱신을 기다리지 않고 해당 앱 세션을 종료한다. 공유 기기에서는 공급자에서도 로그아웃한다.
- 서명된 백채널 로그아웃에 `sid`가 있으면 해당 공급자 세션만 폐기한다. `sid` 없이 관리자 `sub`만 있으면 해당 관리자의 모든 세션을 종료하고 로그아웃 전에 시작한 로그인도 거부한다. 새 로그인은 다시 시작할 수 있다.

## 서버에서 복구하기

공급자 장애나 설정 오류가 발생해도 로컬 로그인을 자동으로 허용하지 않는다. 먼저 서버 환경변수와 공급자 설정을 점검한다. 웹에 저장한 설정을 폐기하려면 다음 절차를 따른다. DB를 이전 버전으로 되돌리려면 먼저 아래의 하향 조건을 확인한다.

1. 복구할 `.env` 설정을 확인한다. 로컬 인증을 원하면 `AUTH_MODE=local`로 지정하고 위 절차에 따라 API를 재생성한다. 웹 설정이 남아 있으면 이 단계만으로 로그인 방식은 바뀌지 않는다.
2. 서버 터미널에서 다음 명령을 실행하고 `RESET`을 입력한다. 웹에 저장한 연결 정보가 삭제되고 기존 세션이 모두 종료된다. 복구 전에 시작한 로그인은 다시 시작해야 한다. DB와 관리자 계정은 유지된다.

   ```sh
   docker compose exec api python -m rail_waitlist.admin_auth.bootstrap --reset-sso-settings
   ```

   웹 설정을 해독하지 못해 API가 시작되지 않으면 DB가 실행 중인 상태에서 `docker compose run --rm --no-deps api python -m rail_waitlist.admin_auth.bootstrap --reset-sso-settings`를 실행한다. 서버 키를 잃어버린 경우 이 명령으로 다른 암호화 데이터까지 복구할 수는 없다.
3. 로컬 인증으로 복구한 기존 관리자에게 비밀번호가 없을 때만 다음 명령으로 최초 ID와 비밀번호를 설정한다. 기존 비밀번호를 덮어쓰거나 공개 가입을 열지 않는다.

   ```sh
   docker compose exec api python -m rail_waitlist.admin_auth.bootstrap --set-local-password
   ```

### DB를 이전 버전으로 되돌리기 전

웹에서 SSO를 끄기만 하면 연결 정보가 남는다. 웹 설정이 남아 있으면 `0046`에서 이전 버전으로 내릴 때 `RuntimeError`가 발생해 하향이 중단된다. 로그인 방식이 의도치 않게 바뀌는 것을 막기 위한 동작이다. `0045`까지만 내릴 때도 현재 로그인 방식과 백업을 확인하고, 웹에 저장한 설정이 있으면 위 절차에 따라 초기화한다.

`0044` 이하로 내리기 전에는 웹 설정 유무와 관계없이 DB를 백업하고 **신버전에서** 다음 단계를 순서대로 진행한다. 환경변수만으로 OIDC를 사용한 경우에도 로컬 비밀번호가 없으면 DB 하향에 성공하더라도 구버전에 로그인할 수 없다.

1. `AUTH_MODE=local`로 설정하고 위 절차에 따라 API에 반영한다.
2. 웹에 저장한 설정이 있으면 `--reset-sso-settings`로 초기화한다.
3. 관리자에게 로컬 비밀번호가 없으면 `--set-local-password`로 최초 등록한다.
4. 기존 세션을 사용하지 않고 관리자 ID와 비밀번호로 새로 로그인해 관리자 화면에 접근할 수 있는지 확인한다.

**로컬 접근을 확인하기 전에는 DB 하향을 진행하지 않는다.**

## 배포 확인

`GET /api/v1/auth/status`에서 SSO가 켜져 있을 때 `auth_mode=oidc`와 `registration_allowed=false`를 확인한다. 지정한 관리자 로그인, 같은 그룹의 다른 계정 거부, 하위 경로의 동명 그룹 거부를 차례로 확인한다. 그룹에서 관리자를 제외한 뒤 5분 안에 보호 API와 열린 이벤트 스트림이 차단되는지 확인한다. 그룹을 복원한 뒤 다시 로그인하고 공급자에서 로그아웃해 백채널 경로도 확인한다. 이 절차에는 실제 철도 계정이나 예약 요청이 필요 없다.
