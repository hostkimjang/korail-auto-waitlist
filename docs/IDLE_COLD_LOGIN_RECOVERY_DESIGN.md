# 어댑터 cold·유휴 계정 로그인/프로브 재개 설계 (자동 로그인 회복 정책 판단)

상태: 최초 설계와 당시 관측을 보존합니다. 옵션 B의 채택 후 구현 계약은 [정책과 안전](POLICY_AND_SAFETY.md), [운영 절차](OPERATIONS.md)가 정본입니다.
기준 트리: `7d07b8a` (v1.5.8, A+B(t_47c29c90) 포함). 관련 카드: t_86c796c1(본 문서), t_75e68136(강등 원인), t_47c29c90(A+B), t_8ba29cf0(C안), t_61d7122e(매크로 3중 상승).
문서에 적힌 로그·Redis·DB 수치는 2026-12-04 실측값이며, 재현 명령은 §7에 있다.

## 1. 목적 · 범위 · 비목표

- 목적 1: 카드 원래 주제인 **G1(구조적 갭)** — 어댑터 cold + 계정 `not_checked` + 수요 0 상태에서 백그라운드 자동 로그인을 허용할지 정책 선택지를 만든다.
- 목적 2: 12-04 실측으로 드러난 **G2(동결 갭)** — 수요가 회복되어도(probe 대상 watch 존재) 로그인/프로브가 재개되지 않는 동결을 규명하고, 재개 가능하게 하는 최소 수정을 분리한다.
- 비목표: ladder 상승 로직 자체의 수정(3중 `protection_detected`)은 t_61d7122e 소관. 실로그인 실험·재배포·push는 본 카드 범위 밖.

## 2. 12-04 동결 타임라인 (KST, 실측 근거)

| 시각 | 사건 | 근거 |
|---|---|---|
| ~13:21:44 | probe 주기 정상: `evidence expired → keepalive due → prewarm completed outcome=authenticated` 5분 주기 반복. 어댑터 `POST /v1/prewarm-login` 200 (당일 마지막) | api rotated log, adapter current.log access 16건 중 마지막 |
| 13:24:32 | 어댑터 `lease_retired reason=search_limit recovery=cold_init` | adapter log |
| 13:24:44 | `trigger=marker_macro_err1 cooldown_seconds=60` + API 방향 seat-snapshot 423. 이 이벤트가 `protection_detected` 3회 호출 → ladder(step) 상승 (t_61d7122e) | adapter log + t_61d7122e |
| 13:26:44 | api 마지막 runtime 로그: `evidence expired`+`keepalive due demand=True`. **`prewarm completed` 없음**, 어댑터 access에 POST 없음 = HTTP 발송 전 차단 | api current.log |
| 13:26:44→20:29 | api runtime 로그 0건, 어댑터 `prewarm-login` 0건. session-state 10초 GET은 계속(별도 execution probe) | logs/api, logs/korail-browser-adapter |
| 18:59/19:00 | worker 조회 재개 후 19:00:25 다시 `lease_retired(search_limit, cold_init)` — 조회는 lease 주기마다 재시작 중 | adapter log |
| 20:22 현재 확인 | Redis(db0·db1) `provider-admission`/`protection-escalation`/`login-submission` 키 ** 전부 absent**(`noeviction`이므로 실제 만료) = provider사 홀드 전부 해제 후에도 probe 미재개 | redis-cli --scan/ttl |
| 20:2x DB | `rail_provider_accounts` KORAIL `last_auth_status=not_checked`, `last_authenticated_at=13:21:44+09`, protection_halt 컬럼 4개 모두 NULL | psql |
| 20:2x watches | KORAIL WATCHING 10(next_check 20:24~ 정상 순환) + AUTH_REQUIRED 1 → **수요 True**(`KEEPALIVE_DEMAND_WATCH_STATUSES` 포함 상태 존재) | psql + `session_keepalive.py:24-33` |
| 20:2x 어댑터 | session-state `state=stale, locally_reusable=false, local_reuse_remaining=0, credential_generation=2` (마지막 검증 age 25,278s) | 어댑터 API 직접 호출 |

리드가 19:59 카드에 기록한 관찰("홀드 해제·조회 재개에도 keepalive due 미재개")과 정확히 일치하며, 본 문서로 메커니즘을 확정했다.

## 3. 차단 사슬과 무음 지점 (코드)

13:26:44 시도의 경로: runtime.py:876 `begin_prewarm` 통과 → due 로그(:888-899) → `_prewarm_account`(:903) → `KorailBrowserSeatSource.prewarm_login`(`korail_browser_seat_source.py:231-243`)의 `provider_cooldown.check()` 게이트에서 `ProviderCooldownDeferred` → `failure_kind=provider_cooldown` → runtime.py:483-488 → :921-925 `defer_prewarm` → `provider_deferred_until = now + retry_after`.

동결을 유지/재생산하는 게이트와 로그 유무:

| 게이트 | 위치 | 로그 |
|---|---|---|
| `begin_prewarm` 기각(in_flight / deferred_until / backoff) | runtime.py:278-294 | **없음** (False 반환만) |
| `_ProviderCooldownDeferred` 포착·defer | runtime.py:921-925 | **없음** |
| `ProviderCooldown.check()`(admission 홀드·store 실패 `cooldown_store_unavailable`) | provider_cooldown.py:158-165, 438-455 | **없음** |
| ladder(보호 verdict 상승) | provider_cooldown.py:28-38(`21_600×2^(step-1)`, cap 86_400, step≤3), :207-214 | 어댑터 로그에 이벤트 요지 없음 |
| runtime-status의 `login_wait_seconds_until_next_attempt_estimate` | backoff dict만 산출 — defer 경로는 backoff를 갱신하지 않아 UI "재검증 예정"에 시각 없음 | — |

`finish_prewarm(outcome=None)`(:343-400, finally:926-933)는 in_flight를 정리하고 backoff를 갱신하지 않으므로, defer 경로 자체는 상태를 남기지 않는다. **deferred_until·in-process 게이트·루프 생존 여부 모두 외부 관찰 불가능**한 것이 G2의 핵심이다.

**스캔 측 커버리지 현황(12-17 갱신, t_e0f58607)**: 위 표의 게이트 가시성은 옵션 A 구현과 후속 추가로 보강됐다 — `login gate rejected`·`deferred` 마커는 t_8754df0e, 홀드 지속 하트비트는 후속 t_f6bce164에서 추가됐고, 이상 스캔(`scripts/login_anomaly_scan.py`)이 이를 제4 신호 `GATE_HOLD_UNOBSERVED`(임계 기본 120분 — 무음 게이팅 가시화 포함)로 감시한다 — 기준·임계는 `docs/LOGIN_ANOMALY_DETECTION.md`. 다만 스캔은 사후 경고일 뿐 홀드 자체를 풀지 않으며, 루프 생존(c3) 판별 수단은 여전히 없다 — 능동 확인 제안은 §9 참조.

## 4. G2 동결 원인의 확정 정도

확정된 사실: (a) 13:26:44에 provider_cooldown 게이트가 retry_after을 반환하며 시도를 삼켰고, (b) Redis 홀드는 20:2x 현재 전부 만료됐으며, (c) 수요·halt-DB·backoff 조건이 모두 열려 있고, (d) 그럼에도 시도가 없다. 남은 동결 인자는 API 프로세스 내 상태뿐이며 후보는 셋이고 외부에서 구별 불가능하다:

- c1. `provider_deferred_until`가 실제 홀드 만료보다 큰 값으로 기록됨(check() 반환값과 실 deadline의 괴리 — store 실패 시 fallback 잔여분 병합 경로 provider_cooldown.py:438-455).
- c2. registry in-process 보호 홀드(DB 페어 없이 유지).
- c3. runtime maintain 루프 자체의 생존 문제(하트비트 로그 없음 — session-state 10초 GET은 execution probe이며 루프 생존의 증거가 아니다).

재시작(재배포) 없이 셋을 구별하는 수단은 없으므로, **어떤 정책 B/C를 택하든 관측성(A)이 선행돼야 다음 사고를 로그로 끊을 수 있다**. 내일 13:24(ladder 24h 상한 해석 시 만료 시각)까지 자동 재개 여부를 관찰하면 c1/c2·c3 분리에 추가 증거가 된다(§6 관찰 checkpoint).

## 5. G1: cold + not_checked + 수요 0 (카드 원래 주제)

- cold에서 어댑터는 `state=cold, locally_reusable=False`를 반환(`korail_sidecar/http.py:461`, 오늘 실측은 stale로 동일 계열). 따라서 `has_current_session_evidence`=False → t_31836f42 promote 예외도, A+B의 keepalive probe도 진입 불가(둘 다 READY+reusable 요구).
- `not_checked`는 `RECOVERABLE_PROVIDER_AUTH_STATUSES`(runtime.py:43-45: `provider_blocked`만)에 없어 recovery 로그인 경로가 요구 판정을 못 받는다.
- 수요 게이트 원문(`docs/POLICY_AND_SAFETY.md:72-73`): "중단 신호가 없더라도 수요 없는 자동 요청을 반복하지 않습니다. 2026년 11월 수요 없이 하루 48회의 로그인 제출이 반복된 뒤…" — cold에서 유일한 자동 진입점이던 수요 게이트 로그인은 수요 0에서 설계상 닫힌다. 사용자가 오늘도 비번 재입력으로 복원한 것이 실측이다.

## 6. 옵션

### 옵션 A — 어드미션 관측성 완성 (정책 무변경, 제공자 부하 무변경)
1. `begin_prewarm` 기각 사유를 상태 전환 시 1회 INFO로: `provider, reason(in_flight|deferred|backoff), remaining_seconds`.
2. defer 기록 시 사유·retry_after을 로그(민감정보 없음)와 registry에 보존하고, runtime-status에 `login_gate`(deferred_until/next_attempt/halt 여부) 노출 — UI "재검증 예정"이 시각을 갖는다.
3. runtime maintain 루프 1시간 주기 생존 로그.
4. 검증: 로그 라인·status 필드 계약 회귀 테스트 + 대상/전체 pytest(컨테이너). 코드 수정은 사용자 승인 없이 진행 가능(로그·읽기 전용 필드 추가).

### 옵션 B — cold·유휴 백그라운드 자동 로그인 (정책 변경, 사용자 승인)
G1을 푼다. 제안 조건(fail-closed):
1. 어댑터 cold(READY 증거 없음) + `not_checked` + credential_version 일치 계정에만 적용.
2. **24h 이내 수요 관찰 이력이 있는 계정**만 대상(완전 방치 계정 제외 — 48회 사고 재발 방지).
3. 예산: 계정 행 식별자와 크리덴셜 버전 조합당 무수요 제출 1회. 구현에서는 사이드카 요청 전에 예산을 선점하며 제출이 확인되거나 제출 여부가 불확실하면 차감합니다. 423·defer·확인된 제출 전 실패만 예산을 반환합니다. 수요가 있는 로그인과 `auth_revision_attempts`의 기존 계약은 바뀌지 않습니다.
4. 보호정지 파킹·ProviderCooldown defer 준수(닫힌 창에는 제출 시도조차 안 함).
5. POLICY_AND_SAFETY 수요 게이트 문단·OPERATIONS·CHECKLIST 동시 개정.
기대 효과: 조건을 충족하면 재배포 후 비밀번호를 다시 입력하지 않고 복원을 시도할 수 있습니다. 비용: 수요가 없을 때 같은 계정 연결에 운영사 로그인 제출이 최대 한 번 추가됩니다.

### 옵션 C — passive attestation (t_8ba29cf0)
12-04 정전 구간에는 결제 후속 이벤트가 없어 발동하지 않았음(측정 가능). G1/G2 어느 쪽도 단독 해결 못 함 — 보완책일 뿐이며 독립 판단은 별도 카드 유지.

### 선행 병합 — t_61d7122e dedup
단발 매크로의 3중 `protection_detected`(search_actor.py:412 + search_coordinator.py:460,632)를 1회로 줄이면 오늘 같은 ladder 과승(24h 캡 직행)과 G2 동결 강도가 직접 감소한다. B보다 선행·병합이 타당하다.

### 권고와 순서
A(즉시, 무승인) → t_61d7122e fix → B 사용자 판단(예산안) → C 별도.
판단 요청(리드→사용자): (1) 옵션 A 구현 카드 배정 승인 여부, (2) 옵션 B 채택 여부 — 채택 시 §6 B-2의 "24h 이내 수요 관찰 이력" 조건의 수용/조정.

## 7. 재현 명령 (읽기 전용)

```bash
# 강등·프로브 시도/api 로그 — logs/api/current.log* 는 자동 회전 이력 포함
grep -a '"logger":"rail_waitlist.provider_account_management.runtime"' <로그파일> \
  | python3 -c "import json,sys,datetime
for l in sys.stdin:
    r=json.loads(l); print(datetime.datetime.fromisoformat(r['timestamp']).astimezone(datetime.timezone(datetime.timedelta(hours=9))).strftime('%H:%M:%S'), r['message'][:80])"
# 프로브(로그인) 발송 여부는 어댑터 access 로그에서 확인 — HTTP 전 차단이면 이쪽에 라인이 생기지 않는다
grep -a '"prewarm-login"' <adapter 로그파일>
# provider 홀드 실제 값 — redis(db0=API cooldown owner; KORAIL_PROVIDER_COOLDOWN_REDIS_URL의 db도 함께)
redis-cli --scan --pattern "rail-waitlist:korail:*" ; redis-cli -n <db> --scan --pattern "rail-waitlist:korail:*"
```

## 8. 관찰 checkpoint (배포 없이)

- 2026-12-05 13:24(KST) ±tick: ladder 24h 상한 해석의 만료 시각. 자동 재개(due 로그 재출현 또는 POST 재발생) 시 c1(값 괴리)이 유력하고, 여전히 무음이면 c2/c3 — 후속 원인조사 카드를 연다.
- 재개 시 `Provider runtime session recovered`(:915-920)까지 3점 로그가 실제로 째는지 확인(로그 가드 3 검증).


## 9. 저주기 캐너리 프로브 설계 (제안 — 코드 적용·크론 주기 변경은 별도 승인)

무음 게이팅 가시화 개정(t_e0f58607)에서 파생한다. 12-16 동결 재관측과 12-17 세션 소실 에피소드가
확인해 줬듯 탐지는 사용자 활동과 수동 로그 관측에 의존한다 — 게이트 홀드가 keepalive를 막으면
스캔 관측 창이 침묵하고(§3), `GATE_HOLD_UNOBSERVED`는 그 침묵을 경고로 드러낼 뿐 세션을
복구하지는다. 이 절은 세션 상태를 저주기로 능동 확인하는 설계안이다. **이 카드에서는 코드를
적용하지 않았다** — 구현과 크론 주기 변경은 승인 대상이다.

### 9.1 목적과 비목표

- 목적: 사용자 수요가 없는 시간대에도 KORAIL 세션 상태(`authenticated`/`logged_out`)를 능동
  확인해, 세션 소실을 다음 사용자 활동 때까지 기다리지 않고 관측한다.
- 비목표: 사이트 접근 빈도 증가(keepalive 수요 의미 불변), 자동 로그인·재로그인(옵션 B/C 영역),
  기존 로그 마커 스캔의 대체.

### 9.2 프로브 대상과 마커

- 대상: 기존 어댑터·워커가 쓰는 공식 `loginCheck`(세션 프로브) 그대로 — 신규 사이트 엔드포인트
  를 추가하지 않는다.
- 출력: 기존 `KORAIL login session probe completed outcome=` 마커를 재사용한다 → 스캔
  스크립트의 복구/소실 판정에 자동 반영된다(스캐너 변경 불요). `outcome=authenticated`는 열린
  에피소드(게이트 홀드 포함)를 닫고(RECOVERED), `logged_out`은 기존 SESSION_LOST_PERSISTENT
  관측으로 들어간다.

### 9.3 주기와 예산 (권장값 — 운영 데이터 관측 후 조정)

- 주기: 60분 1회 권장(게이트 하트비트 주기 `PREWARM_HOLD_HEARTBEAT_INTERVAL_SECONDS=3600`과
  정렬). 그보다 자주 하면 침묵 해소의 한계 효익이 감소하고 보호 계층 노출만 늘어난다.
- 예산: 사이클당 프로바이더당 고작 1회, 일 상한(예: 24회)으로 실패 기간 누적을 막는다. 프로브
  실패 시 재시도하지 않는다(1회 관측으로만 센다 — 재시도는 보호 계층 노출을 증폭시킨다).
- 오프피크: 시간대 제한은 특례를 두지 않는다(세션 상태는 시각과 무관). 기존 유휴 진입 통제(loginCheck
  수요 게이트·`idle_login_budget`) 정렬로 자연 트래픽 분산을 유지한다.

### 9.4 오탐 방지

- **게이트 연동(필수)**: `login gate hold` 활성 중에는 프로브를 건너뛴다 — 홀드 기간의 프로브는
  `logged_out`·보호 관측의 오탐만 만든다. 건너뛴 사유는 비민감 마커(`canary probe skipped
  gate=<gate>`)로 남긴다.
- 판정 토큰 폐곡: 기존 값(`authenticated`/`logged_out`/판독 실패)만 인정하고, 판독 실패는 소실로
  세지 않는다(기존 스캔과 동일 규칙).
- 첫 발화 유예: 프로브 뒤 `logged_out` 1회 관측으로는 발동하지 않는다 — 기존 임계(지속 10분
  이상)를 재사용해 일과성 네트워크 오류를 걸러낸다.
- 상관 ID: 프로브 마커에 `provider_call_id`를 실어 게이트·거부 줄과 조인 가능하게 한다
  (t_8754df0e 패턴).

### 9.5 사이트 프로브 적용 여부와 전개 순서

- 적용 권고: 예 — 다만 기존 `loginCheck` 경로로 한정한다(신규 페이지 로드 없음). 접근 빈도
  증가 트레이드오프는 §9.3 예산 안에 가둔다.
- 전개 순서: ① `GATE_HOLD_UNOBSERVED` 발화 데이터로 게이트 홀드 패턴 관측(이 카드) →
  ② 캐너리 프로브 코드 적용+계약 테스트(별도 카드) → ③ 크론 주기와 운영 마커 확인 뒤 활성화.
  각 단계에 사용자 승인 게이트가 있다.
