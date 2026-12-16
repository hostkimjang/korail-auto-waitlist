# 로그인 동결·이상 즉시 감지 기준안 (t_787986bb)

이 문서는 12/15 로그인 동결 사건 사후 보강으로 만든 **신규 즉시 감지 기준안**이다.
상태: 기준안 — 감시 크론에 아직 연결하지 않았다. 적용(크론 확장)과 운전은 리드
(@maint-korail)가 owns하며, 저장소 안의 구현 산출물은 독립 실행형 스크립트
`scripts/login_anomaly_scan.py`와 계약 테스트
`apps/api/tests/test_login_anomaly_scan.py`다. 제품 코드(앱 런타임)는 변경하지
않았다 — 기존 정체 감시 기준(행 24시간 경과)은 그대로 두고 별개 감지로 추가한다.

## 배경

12/15 로그인 동결 사건은 발생 20:22(KST)부터 사용자 신고 23:26까지 약 3시간
미감지였다. 일일 점검(09:00)과 매시 정체 감시 크론(435a48e9c4ee)은 DB 계정 행의
`not_checked` 정체(행 24시간 경과)·신선도 위주로 판정하므로, 밤사이 발생한
로그인 이상(제출 실패 반복, 세션 소실 후 미복구)을 잡지 못한다. 이 기준안은 운영
로그 마커를 분 단위로 스캔해 이상 발생 즉시 조사 개시를 유도한다.

## 마커 카탈로그

프로덕션 소스의 리터럴과 동일하게 고정한다(줄 번호는 2026-12-17 메인 `9a387ad` 계보로 재고정 —
이전 고지는 v1.5.14 기준이라 그 사이 커밋에서 두 행이 밀렸다).

| 마커 | 발생 지점 | 의미 |
| --- | --- | --- |
| `KORAIL login submission failure observation` | `korail_sidecar/pydoll/login_driver.py:568` | 로그인 제출 실패 관찰(`failure_layer` 토큰 포함) |
| `KORAIL login session probe completed outcome=` | `korail_sidecar/pydoll/login_driver.py:2005` | 세션 프로브 판정(`authenticated`/`logged_out`/...) |
| `KORAIL login prewarm completed outcome=` | `korail_sidecar/http.py:1123` | 사이드카 프리워밍 판정(`authenticated`/`auth_required`) |
| `KORAIL login prewarm unavailable at stage=` | `korail_sidecar/http.py:1105` | 프리워밍 불가(stage 토큰) |
| `KORAIL login prewarm failed with a redacted backend error` | `korail_sidecar/http.py:1115` | 프리워밍 백엔드 오류 |
| `Provider runtime prewarm completed provider=` | `provider_account_management/runtime.py:786` | 프로바이더 런타임 프리워밍 판정(outcome enum) |
| `Provider runtime prewarm failed provider=` | `provider_account_management/runtime.py:726` | 프로바이더 런타임 프리워밍 예외 |
| `Provider runtime prewarm persistence failed provider=` | `provider_account_management/runtime.py:781` | 프리워밍 결과 영속화 실패 |

카드 본문이 인용한 `prewarm completed failed` 리터럴은 코드에 존재하지 않는다 —
위 프리워밍 계열 마커가 그 의도(프리워밍 실패 신호)에 대응한다.
`KORAIL login session probe response`(errCode 경고 라인)는 같은 프로브의 중복
관측이라 세지 않고, 판정 라운드인 `completed` 라인만 권위 있는 관측으로 쓴다.

## 룰 (기본값 — 전부 CLI 조정 가능)

평가 시계는 UTC이며, 활동 윈도우 기본 15분이다.

1. **SUBMISSION_FAILURE_REPEATED**: 활동 윈도우 내 `submission failure
   observation`이 임계(기본 2회) 이상이고, 마지막 복구(`authenticated`) 이후
   관측에만 해당 → 발동. 단일 실패는 재시도 성공으로 소멸할 수 있어 무음이다.
2. **PREWARM_ANOMALY**: 활동 윈도우 내 나쁜 프리워밍 결과(`auth_required`,
   `failed`, `provider_blocked`, `invalid_identifier`, 백엔드 오류, 불가) 1건
   이상, 복구 이후 관측만 → 발동. `auth_required`는 첫 로그인 전 상태에도
   나온다 — 1회 경고 후 쿨다운이 중복을 막는다.
3. **SESSION_LOST_PERSISTENT**: `logged_out` 프로브가 미복구로 지속(기본 10분)
   → 발동. 관찰 범위는 윈도우+지속(기본 25분)까지 거슬러 본다. `rate_limited`,
   `protected`, `source_unavailable`은 기존 쿨다운·보호 정지 경로가 다룬다 —
   이 룰의 대상이 아니다.

**복구 신호**: 세션 프로브·사이드카 프리워밍·프로바이더 런타임 프리워밍 세 종의
`outcome=authenticated`. 복구 시그널이 늦은 관측 뒤에 있으면 해당 룰 무음
(자가 회복), 관측 범위 안에서 복구가 확인되면 에피소드가 끝난 것으로 보고 상태를
비운다(재발 시 새 에피소드로 즉시 발동).

## 중복 방지 (상태 파일)

에피소드 지문 = 룰별 최초 나쁜 관측 시각. 상태 파일(`--state-file`)에
`{룰: {episode_first, last_alert}}`를 남긴다.

- 같은 에피소드 + 쿨다운(기본 360분) 내 → `SUPPRESSED_ONGOING`(exit 0, 줄은 남김).
- 쿨다운 만료 + 계속 관측 → 재알림 1회(지문은 최초 관측 유지).
- 관측 범위에서 복구 확인 → 상태 삭제. 다음 나쁜 관측은 새 에피소드로 발동.
- 발동하지 않은 스캔은 그 룰의 에피소드 상태도 함께 버린다 — 관측이 관찰 창 밖으로
  밀려 복구 관측 없이도 상태가 사라지므로, 다음 나쁜 관측은 항상 새 에피소드로
  발동한다(무음보다 안전).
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

## 크론 통합 제안 (리드 소유)

기존 매시 정체 감시 크론(435a48e9c4ee)의 프롬프트를 확장하거나, 분 단위 감지
요구를 따로 만족시키려면 별도 고주기(예: 매 5분) 읽기 전용 감시를 추가한다.
예시 명령(컨테이너 이름은 설치별 해시를 포함하므로 `docker ps`로 확인해 주입. 스크립트는
Python ≥3.11이 필요한다(`datetime.UTC`) — 호스트 맨 `python3`는 3.9(Xcode CLT)라 그대로
실행하면 `ImportError: cannot import name 'UTC'`가 나므로, 앱 venv 경로 또는
`uv run --python 3.12` 같은 명시적 3.12+ 인터프리터를 앞에 붙인다):

```
<인터프리터> scripts/login_anomaly_scan.py \
    --docker-container railwait-<hash>-korail-browser-adapter-1 \
    --docker-container railwait-<hash>-worker-1 \
    --state-file logs/login-anomaly-scan/state.json
```

발동(exit 10) 시에만 조사 개시(로그인 동결 재발 보고 형식 준용), OK/SUPPRESSED는
[SILENT]. 상태 파일 경로는 gitIgnore되는 `logs/` 아래를 권장한다.

## 사건 기간 관측 자산 지도 (2026-12-15~17)

로그인 사건 대응(12-15 사이트 교체 후 봇 판정 차단 → 우회 1단계로 해결, 12-17 실계정
통과) 기간에 이 문서의 스캔 룰 밖으로 관측 자산이 여러 갈래 더 늘었다. **스캔 스크립트와
룰은 그대로다** — 아래는 추가 자산이 감지·조사에서 어디에 쓰이는지 짚어 둔 것이다.

- 제출 관측 창 필드(`payload_role`·`request_payload_shape`·응답 결과 닫힌 어휘·`err_codes`·
  `dynaPathResultCode`): `SUBMISSION_FAILURE_REPEATED` 발동 뒤 조사가 원시 관측 한 줄이
  아닌 판별 자료로 내려가게 한다 — 서버 거절(`challenge`/`protection`)과 무음(와이어
  무음)을 조사 중에 가를 수 있다. 필드 의미는 `docs/OBSERVABILITY_MARKERS.md`에 등록.
- 오류 봉투 포착과 α/β 판별(B3 모달 마커): 실패 조사에서 '모달 경로 거절'과 '와이어
  무음'을 가르는 증거 축 — 같은 문서에 등재.
- 휴머나즈 입력·클릭 실측 로그(`chars`/`duration_ms`, `points`/`move_ms`): 시도에서
  B1 동급 행동 경로가 실제로 탔는지 확인하는 흔적으로, 성공·실패 판독에 쓰인다.
- 공식 리드 신원 확인(`KORAIL session attested by official read source=`): 세션 신원의
  수동 확인 보강 증거다. 스캔 룰의 복구 신호는 기존 세 종(세션 프로브·사이드카
  프리워밍·프로바이더 런타임 프리워밍의 `authenticated`)이 그대로다 — 룰 변경 없음.

추가분의 상세 마커·필드는 `docs/OBSERVABILITY_MARKERS.md`의 '제출 관측 창 필드·오류 봉투·
공식 리드 확인' 절이 단일 창고다 — 이 문서는 지도만 유지한다.

## 한계

- 관측 기반이다: 마커가 남아 있지 않은 시간대(프로브 미실행, 컨테이너 재시작으로
  로그 소실)는 감지할 수 없다.
- `logged_out` 후 새로운 프로브 관측이 없이 관찰 창(기본 25분)을 넘기면 보이지
  않는다 — 지속 판정은 계속 관측을 전제로 한다.
- 크론 주기 한 구간 안에 복구+재동결이 일어나면 같은 에피소드로 접혀 재경고
  없이 넘어갈 수 있다(쿨다운 내).
- 감지 지연은 크론 주기의 하한이다(스크립트 자체는 분 단위 인자 지원).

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
  'UTC'` 실측 — 위 크론 통합 제안 절에 명시.

세부 근거는 카드 t_787986bb 코멘트에 있다.
