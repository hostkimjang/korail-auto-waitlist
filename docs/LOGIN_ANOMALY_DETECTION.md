# 로그인 동결과 이상 징후 감지 기준 (t_787986bb)

운영 환경에서는 5분마다 `scripts/login_anomaly_scan.py`를 실행해 제출 실패가 반복되는지,
세션 예열에 실패했는지, 로그아웃 상태가 계속되는지,
로그인 게이트 홀드가 장시간 이어지는지 확인한다. 2026년 12월 15일 로그인 동결 직후에
제안한 감시 작업으로, 지금은 운영에 적용됐다([점검표](../CHECKLIST.md), [운영 가이드](OPERATIONS.md) 참고).
기존 계정 상태 점검과 별개로 실행하며, 감시 자체는 로그인을 시도하지 않는다.
계약 테스트는 `apps/api/tests/test_login_anomaly_scan.py`에 있다.

## 배경

12월 15일 20시 22분부터 로그인이 멈췄지만, 23시 26분에 사용자 신고가 들어올 때까지
약 3시간 동안 감지하지 못했다(한국 시각). 기존 점검은 계정 상태가 `not_checked`로 24시간 이상
남아 있는지, 마지막 확인이 언제였는지를 본다. 별도 감시 작업은 24시간을 기다리지 않고
로그에서 실패와 복구 기록을 찾는다.

## 마커 카탈로그

아래 열네 마커는 감시 스크립트가 읽는 로그의 첫 부분이다. 기존 여덟 마커의 줄 번호는 커밋
`9a387ad`에서, 게이트 마커의 줄 번호는 커밋 `424a37e`에서 각 문구가 실제로 나오는 위치다 —
도입 시점은 마커마다 다르다: `login gate rejected`·`login gate deferred`는 t_8754df0e(커밋
`59646aa`), `hold heartbeat`은 후속 t_f6bce164(커밋 `4503532`)에서 추가됐다. 경로는
`apps/api/src/rail_waitlist/` 아래를 기준으로 한다.

| 마커 | 발생 지점 | 의미 |
| --- | --- | --- |
| `KORAIL login submission failure observation` | `korail_sidecar/pydoll/login_driver.py:568` | 제출 실패 시점과 실패 유형(`failure_layer`) |
| `KORAIL login session probe completed outcome=` | `korail_sidecar/pydoll/login_driver.py:2005` | 공식 조회로 확인한 세션 상태 |
| `KORAIL login prewarm completed outcome=` | `korail_sidecar/http.py:1123` | 브라우저 어댑터의 예열 결과(`authenticated` 또는 `auth_required`) |
| `KORAIL login prewarm unavailable at stage=` | `korail_sidecar/http.py:1105` | 예열을 진행할 수 없었던 단계(`stage`) |
| `KORAIL login prewarm failed with a redacted backend error` | `korail_sidecar/http.py:1115` | 예열 중 발생한 내부 오류 |
| `Provider runtime prewarm completed provider=` | `provider_account_management/runtime.py:786` | 계정 관리 서비스의 예열 결과(`outcome`) |
| `Provider runtime prewarm failed provider=` | `provider_account_management/runtime.py:726` | 예열을 처리하다가 발생한 예외 |
| `Provider runtime prewarm persistence failed provider=` | `provider_account_management/runtime.py:781` | 예열 결과 저장 실패 |
| `Provider runtime login gate rejected provider=` | `provider_account_management/runtime.py:446` | 로그인 게이트 진입 거부 — 상태 전환당 1회(`gate`·`reason`·`remaining_seconds`) |
| `Provider runtime login gate hold heartbeat provider=` | `provider_account_management/runtime.py:477` | 로그인 게이트 홀드 지속 하트비트(같은 홀드 동안 시간당 ≤1회) |
| `Provider runtime login gate deferred provider=` | `provider_account_management/runtime.py:1268` | 유휴 시도가 프로바이더 쿨다운에 defer — 인계 상관키(`provider_call_id`) 포함 |
| `KORAIL login observation window` | `korail_sidecar/pydoll/login_driver.py` | `result=aborted:BrowserSourceUnavailable`이면 관찰 중단 |
| `Provider runtime cold session prolonged` | `provider_account_management/runtime.py` | 대기나 보호 정지로 설명되지 않는 장기 `cold` 표본 |
| `KORAIL 운영사 조회를 중단합니다` | `korail_sidecar/search_coordinator.py` | `provider_query_completed`의 제한 판정과 단계·코드를 함께 확인 |

세션 조회에서 오류 코드가 나오면 `KORAIL login session probe response` 경고가 함께 남을 수 있다.
같은 조회를 두 번 세지 않도록 감시 스크립트는 `session probe completed`만 읽는다.

게이트 마커 세 개(`login gate` 계열)는 4번 규칙(`GATE_HOLD_UNOBSERVED`, 아래) 전용 증거다 —
1~3번 규칙의 관측 집합에 합치지 않아 기존 판정을 바꾸지 않는다. 사이트에 추가로 접근하지 않는다.
어댑터·워커만 수집하면 API의 게이트와 장기 `cold` 기록을 놓칠 수 있어 API 로그도 필요하다.

## 경보와 복구 기준

시각은 UTC로 비교한다. 1~6번은 규칙별 관찰 기간 안에서 마지막 복구 이후의 기록을 센다.
아래 시간과 제출 실패 횟수는 기본값이다.

1. **제출 실패 반복**(`SUBMISSION_FAILURE_REPEATED`): 최근 15분 안에 `submission failure observation`이
   두 번 이상 남으면 알린다. 한 번만 실패하면 알리지 않는다.
2. **예열 이상**(`PREWARM_ANOMALY`): 최근 15분 안에 예열 결과가 `authenticated`가 아니거나
   예열 불가, 내부 오류, 예열 실패, 결과 저장 실패가 한 번이라도 기록되면 알린다.
   `auth_required`는 첫 로그인 전에도 나올 수 있다.
3. **세션 소실**(`SESSION_LOST_PERSISTENT`): 최근 25분 안에 세션 프로브가 `logged_out`을 기록했고
   그 뒤 복구 기록 없이 10분 이상 지났으면 알린다. 판독 실패나 보호 조치는 `logged_out`으로 세지 않는다.
4. **게이트 홀드 장기화**(`GATE_HOLD_UNOBSERVED`, t_e0f58607 신설): 에피소드 시작 후 위 게이트
   마커가 임계(기본 120분 — `--gate-hold-alert-minutes`, `0`이면 비활성) 이상 이어지고 에피소드
   중 복구 마커가 없으면 알린다(exit 10 경로 동일). 홀드 지속 시간은 상태 파일로 크로스 런
   누적한다 — 하트비트가 시간당 ≤1회라 단일 런 수집창으로는 임계를 관측할 수 없고, 이전 런이
   센 근거는 중복 계산하지 않는다. 복구 확인 없이 근거가 90분(`GATE_HOLD_STALE_MINUTES`) 침묵하면
   에피소드를 `STALE_CLOSED`로 닫는다 — 마른 홀드가 무한 누적돼 오탐을 내는 것을 막는다.
   근거가 말라도 같은 런에서 복구 마커가 관측됐으면 닫힘 레이블은 `RECOVERED`다 —
   `STALE_CLOSED`는 복구 확인 없는 침묵 종료 전용이다(t_8886f5d9 소견 ③).

5. **로그인 관찰 중단**(`LOGIN_OBSERVATION_ABORTED`): 최근 15분 안에 KORAIL 로그인 관찰 창이
   `aborted:BrowserSourceUnavailable`로 끝난 기록이 한 번 이상 있으면 알린다.
6. **세대 없는 세션 장기화**(`COLD_SESSION_PROLONGED`): 최근 15분 안에 API가 KORAIL의
   `cold`와 `credential_generation=null`이 10분 이상 이어졌다고 한 번이라도 기록하면 알린다.
   연속 관찰이 끊기는 조건은 [관찰 마커](OBSERVABILITY_MARKERS.md)를 참고한다.
7. **조회 제한**(`HTTP_REPLAY_8003`): 최근 15분 안에 KORAIL 조회 완료 기록 한 건에
   `outcome=provider_access_restricted`, `stage=http_replay`, `trigger=marker_code_8003`이
   모두 있으면 알린다. 로그인 성공으로 조회 제한 경보를 해제하지 않는다.

5~6번은 KORAIL 인증 복구만 인정한다. 세 규칙 모두 기존 규칙과 별개로 집계하고 중복 알림을 억제한다.
조회 제한 경보가 관찰 창에서 사라진 것만으로 공통 보호 대기가 끝났다고 판단하지 않는다.

**복구로 세는 것은 세션 프로브, 브라우저 어댑터 예열, 계정 관리 서비스 예열의 완료 마커에 남은
`outcome=authenticated`뿐이다.** 제출 종료나 계정 저장 전 검증에서 같은 값이 나와도 이 세 가지에
해당하지 않는다(`scripts/login_anomaly_scan.py`의 `classify()` 완료 분기).

## 중복 방지 (상태 파일)

에피소드 지문 = 룰별 최초 나쁜 관측 시각. 상태 파일(`--state-file`)에
`{룰: {episode_first, last_alert, ...가시화 필드}}`(값은 전부 문자열)를 남긴다.

- 같은 에피소드 + 쿨다운(기본 360분) 내 → `SUPPRESSED_ONGOING`(exit 0, 줄은 남김).
- 쿨다운 만료 + 계속 관측 → 재알림 1회(지문은 최초 관측 유지).
- 관측 범위에서 복구 확인 → 에피소드를 끊는다. 상태 항목을 지우지 않고 `RECOVERED`
  닫힘 기록(`last_status`·`resolved_at`)으로 남긴다 — 닫힌 기록은 중복 방지의 열린
  에피소드에서 제외되므로 다음 나쁜 관측은 새 에피소드로 발동한다(판정 의미는
  삭제 방식과 동일).
- 발동하지 않은 스캔도 열린 에피소드 기록을 보존한다 — 관측이 관찰 창 밖으로 밀려
  복구 관측 없이도 상태가 사라지던 일을 막고(12-16 재관측 혼선 회귀 방지), 재관측은
  소멸·재발동이 아니라 같은 에피소드의 억제로 남는다. 사후 복원에는
  `last_status`/`last_scan`/`observed_count`/`suppressed_streak`가 쓰이고, 이번 관측에
  게이트 근거가 있고 해당 룰의 관측 창이 있으면 겹침 분(`gate_overlap_min`)도 함께
  기록한다 — 두 구간이 교차하지 않으면 `0`으로 기록되며 게이트 룰 자신에는 달지 않는다.
- 구 포맷(2키) 파일은 그대로 로드되고 갱신 시 가시화 필드가 채워진다(점진 이행).
  게이트 룰의 크로스 런 홀드 누적은 `hold_last`/`hold_count`/`gate_tokens`에 따로 남는다.
- 크론 실행 누락(호스트 다운 등)은 복원 후 재발동으로 이어질 수 있다 — 조용히
  넘어가는 것보다 안전하다.

## 출력·종료 코드 계약 (비민감)

판정 출력에는 닫힌 토큰(outcome·layer·stage)·횟수·시각만 싣고 로그 원문 본문
(`requests=` JSON 등)·계정 식별자는 싣지 않는다.

| exit | 의미 |
| --- | --- |
| 0 | OK — 발동 없음(`VERDICT=OK`, 억제 줄은 남을 수 있음) |
| 10 | ANOMALY — 발동 1건 이상(룰별 `FIRE` 줄) |
| 30 | CONFIG_ERROR — 인수·임계값 오류 |
| 40 | SOURCE_ERROR — 로그 원본 읽기 실패, docker 실패 |

`--json`이면 기계 가독 판정 문서(동일 비민감 필드)를 출력한다. 로그 원천은
`--log-file`(호스트 바인드 `logs/<service>/current.log`, JSON 라인) 또는
`--docker-container`(`docker logs --since <분>m`, 기본값=윈도우+지속+5분)다.

일반 스캔의 텍스트 출력에는 매번 규칙별로 총 7개의 `SUMMARY` 줄(`rule`·`status`·`observed`·`reason`·`next_fire` —
닫힌 사유 어휘, 무음 런에도 남는다)과 게이트 근거가 있을 때의 `GATE_HOLD` 줄이 추가됐다 —
형식은 마커 수·구간·경과 분·복구 관측 여부이고 필드는
`markers`·`first`/`last`·`oldest_min`·`recovery_observed`다. 크론 래퍼 필터
(`grep -E '^(SCAN|FIRE|VERDICT)'`)에는 영향이 없다. 집계 장치는 나뉜다: JSON이지만
레코드로 못 쓰는 줄만 `malformed`,
그 외 비정상 줄(워커 플레인 텍스트 로그·빈 줄)은 `ignored_text`로 분리해 장식 소음과
진짜 손실을 구분한다.

## 감시 작업과 실행 예시

운영에서는 별도 작업이 5분마다 스크립트를 실행한다. 아래는 로그를 읽을 세 컨테이너를 지정하는
예시다. `<hash>`는 해당 설치의 컨테이너 이름에 맞춘다. `datetime.UTC`를 쓰므로 Python 3.11 이상이
필요하다. 예를 들어 `<인터프리터>` 자리에 `uv run --python 3.12`를 쓴다.

```
<인터프리터> scripts/login_anomaly_scan.py \
    --docker-container railwait-<hash>-korail-browser-adapter-1 \
    --docker-container railwait-<hash>-api-1 \
    --docker-container railwait-<hash>-worker-1 \
    --state-file logs/login-anomaly-scan/state.json
```

이상이 감지되면(종료 코드 `10`) 조사를 시작한다. 정상 또는 중복 경보 억제 시에는 알림을 보내지
않는다. 상태 파일은 Git에서 제외하는 `logs/` 아래에 둔다.

## 일일 점검: 조회량과 제한 분포

전날의 KST 날짜와 어댑터의 보존 파일을 지정한다. 회전 파일은 중복되지 않게 한 번씩만 포함하며, 동일한 로그를 다른 경로에서 중복 수집하지
않는다. `--query-day`는 파일만 읽고 JSON 한 줄을 출력하며, 경보를 판정하거나 상태 파일에 기록하지 않는다.

```sh
# DAY_KST: 확인할 한국 날짜(YYYY-MM-DD), LOG_DIR: 어댑터 로그 디렉터리
(
set --
for f in "$LOG_DIR"/current.log "$LOG_DIR"/current.log.1 "$LOG_DIR"/current.log.2 \
         "$LOG_DIR"/current.log.3 "$LOG_DIR"/current.log.4; do
    if [ -f "$f" ]; then set -- "$@" --log-file "$f"; fi
done
python3 scripts/login_anomaly_scan.py --query-day "$DAY_KST" "$@"
)
```

`completed`는 해당 날짜에 기록된 조회 완료 행 수다. `success`, `rate_limited`, `restricted` 외의 다른
종료 결과도 포함한다. `restriction_triggers`는 접근 제한 원인을 허용된 분류로만 집계하며, 나머지는 `other`로 묶는다.
`http_replay_8003`은 그중 해당 단계와 코드가 모두 일치하는 건수다. `first_utc`와 `last_utc`는 첫 조회와 마지막
조회의 완료 시각이며, 표본이 없으면 두 시각은 `null`로 표시된다.

일별 비교에는 원문 대신 날짜별 집계와 수집 범위만 보관한다. `malformed`와 `ignored_text`는 입력 파일 전체의 품질 지표다.
회전으로 일부 기록이 빠졌다면 하루 전체 수치로 보지 않는다. 열차 수가 같아도 좌석 재고가 같다는 뜻은 아니다. 조회량과 제한 건수만으로 사이트의
제한 기준이나 정책 변경을 단정하지 않는다.

## 경보가 울렸을 때 확인할 로그

12월 15~17일에 보강한 관측 기록은 **원인을 조사할 때** 쓴다. 아래 조사 절차는 t_e0f58607
(게이트 홀드 신호 신설) 이후에도 바뀌지 않았다. 필드별 뜻은
[관측 마커 카탈로그](OBSERVABILITY_MARKERS.md)에 정리했다.

- **제출 실패가 반복되면** 같은 시도의 실패·종료 로그에서 `requests`를 본다. 요청이 있다면
  `status`에서 HTTP 상태 코드(`null`이면 미관측)를, `response_auth_outcome`에서 인증 결과를 확인한다.
  보호 조치(`protection`)와 추가 확인(`challenge`)을 구분한다. 보호 응답이면
  `response_err_codes`와 `response_dyna_path_result_code`를 확인한다. 브라우저 입력 명령 오류는
  서버 응답이 아니다. 입력·클릭 기록은 어느 단계까지 진행됐는지만 알려 준다.
- **`requests`가 비어 있으면** 요청이 전혀 없었다고 단정하지 않는다. 별도로 집계한 요청 수와
  실패 직후의 안내창을 함께 보면 요청이 관측되지 않은 경우(α)와 요청 후 거절된 경우(β)를
  구분하는 데 도움이 된다. 기록이 어긋나면 판단을 보류한다.
- **예열이나 세션 소실 경보가 울리면** 서비스 기동 시 저장된 계정을 예열한 기록과 계정 저장 전에
  새로 입력한 정보로 로그인을 검증한 기록을 구분한다. 복원 단계에서 상태를 읽지 못한 경우와 공식
  조회에서 `logged_out`을 확인한 경우는 다르다. 공식 예매 목록 조회로 기존 세션의 확인 시각을
  갱신한 기록(`source=korail-reservation-list`)도 참고하되, 별도 복구 신호로 세지 않는다.

## 한계

- 프로브를 실행하지 않았거나 로그가 사라진 시간대는 판단할 수 없다.
- 새 관측 없이 25분이 지나면 기존 `logged_out` 기록은 감지 범위에서 벗어난다.
- 경보 조건을 충족해도 다음 점검 때까지 기다려야 한다. 한 주기 안에 복구됐다가 다시 멈추면
  중복 경보로 처리돼 새 알림이 오지 않을 수 있다.
- 게이트 홀드는 장기화를 경고로 드러낼 뿐 홀드 자체를 풀지는 않는다 — 세션 상태를 능동
  확인하는 저주기 캐너리 프로브는 설계안으로만 제안됐다
  (`docs/IDLE_COLD_LOGIN_RECOVERY_DESIGN.md` §9, 코드 적용·크론 주기 변경은 별도 승인).

## 검증 기록 (2026-12-16)

- 타깃 단위 테스트: 워크트리 앱 venv pytest,
  `tests/test_login_anomaly_scan.py --noconftest -q` → **33 passed, exit 0**
  (감지/무음/중복 방지/마스킹/출력·docker seam 계약).
- 정적 분석: `uvx ruff==0.12.12 check --select E,F,I`(스크립트는 루트 기준
  `--line-length 100 --target-version py312`, 테스트는 apps/api 설정) +
  `format --check` → 모두 exit 0.
- 전체 컨테이너 스위트는 미실행 — 제품 코드 변경 0, 신규 독립 스크립트+테스트
  파일 추가뿐이라 기존 스위트 회귀 표면이 없다. 머지 전 CI 또는 후속 카드에서
  전체 검증을 1회 더 받는다.

### 라운드 2 수정 검증 (리뷰 수정 요청 대응, 2026-12-16)

- 회귀 테스트 RED→GREEN: 수정 전 코드에 detail 형식 핀 테스트 2건을 넣고
  `-k "session_lost_detail"` 실행 → **1 failed(detail 문자 단위 분해 재현:
  `persist_min=0,10,2,=,_,…`), 1 passed, exit 1**. 수정 후 전체 파일
  `--noconftest -q` → **35 passed, exit 0**(워크트리 앱 venv 3.12.16).
- 수정 내용: `scripts/login_anomaly_scan.py`의 집합 리터럴 조건부를 문자열 시퀀스
  (`*([f"oldest_min=..."] if probe_lost else [])`)로 고치고 회귀 테스트로 형식 고정.
- 실행 렌즈 실측(리뷰어 시나리오: `logged_out` 23:40 KST, `--now` 00:00 KST,
  임계 10분): `FIRE rule=SESSION_LOST_PERSISTENT ... detail=persist_min=10,oldest_min=20`,
  **exit 10**.
- 포맷: `uvx --from ruff==0.12.12 ruff format --line-length 100`으로 스크립트
  재줄바꿈(행동 무관) 적용 → `format --check --line-length 100` **exit 0**. 테스트
  파일도 apps/api 설정으로 `ruff format` 적용 → 포맷 레칫 게이트 **exit 0**
  ("legacy 미포맷 파일 0개 격리").
- 인터프리터 요구: 호스트 맨 `python3`(3.9)에서 `ImportError: cannot import name
  'UTC'` 실측 — 위 실행 예시에 필요한 Python 버전을 명시했다.

### 라운드 3 개정 검증 (t_e0f58607 관측성 개정, 2026-12-17)

- 회귀 테스트 RED→GREEN: 미수정 코드에 신규 계약 테스트 23건을 넣고
  `tests/test_login_anomaly_scan.py --noconftest -q`(워크트리 앱 venv 3.12) 실행 →
  **23 failed, 36 passed, exit 1**(실패는 전부 신규 배치 — 기존 판정 불변의 1차 증거).
  수정 후 전체 파일 → **75 passed, exit 0**.
- 판정 안정성 매트릭스: 수정 전 스크립트로 캡처한 기준선을 테스트에 내장(픽스처 16종) —
  기존 3룰의 status/count/first/detail/발동/집계가 개정 후에도 불변이고, 게이트 룰은
  모든 픽스처에서 OK·관측 0(게이트 마커가 기존 룰 관측 집합에 합치지 않음의 증명).
  유일한 의도적 변경(resolved_chain 상태 키 — RECOVERED 닫힘 기록 보존)은 매트릭스
  예외로 문서화.
- 정적 분석: `uvx ruff==0.12.12 check --select E,F,I --line-length 100
  --target-version py312`(스크립트+테스트) exit 0, `ruff format` 적용 후 포맷 레칫 게이트
  `scripts/check_ruff_format_ratchet.py` **exit 0**("legacy 미포맷 파일 0개 격리").
- 실행 렌즈 스모크(실제 CLI, 스크래치 로그+상태 파일 4런 순차 리플레이): 게이트 거부
  추적(`reason=tracking`) → 하트비트 누적(`observed=2`) → 임계 초과
  `FIRE rule=GATE_HOLD_UNOBSERVED ... detail=gates=provider_cooldown,elapsed_min=135`
  **exit 10** → 복구 마커로 `RECOVERED` 닫힘 기록(`resolved_at` 보존). 같은 런에서
  워커 플레인 텍스트+빈 줄 2건이 `ignored_text=2`/`malformed=0`으로 분리 집계되고
  매 런 `SUMMARY` 4줄이 나오는 것까지 실측(기대 exit 대조 실패 0건).
- 격리 컨테이너 전체 스위트: `~/.hermes/scripts/korail-test-container.sh --worktree
  <워크트리>` → **6955 passed, 5 skipped, exit 0**(221.6초, 로그 헤더의 `code=` 마운트가
  워크트리임을 대조 — 메인 체크아웃 폴백 아님). 직전 전체 스위트 앵커(6713) 이상이며
  실패 0. 문서핀 계약 테스트는 이미지에 문서가 마운트되지 않아 Convention대로 skip
 된 범위이고, 문서 본문을 읽는 계약은 호스트에서 별도 확인한다.

세부 근거는 카드 t_787986bb 코멘트에 있다.

## 관련 문서

- [코레일 조회 제한 에피소드 감시](QUERY_RESTRICTION_MONITORING.md): 조회 제한의 시작·지속·복구를 따로 보고한다.
