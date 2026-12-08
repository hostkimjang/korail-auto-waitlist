#!/usr/bin/env bash
# t_99e1a451: not_checked 정체 판정 — 감시 크론(435a48e9c4ee) 읽기 전용 판정 보조 스크립트.
#
# 읽기 조회(psql/redis-cli)로 모은 계정 상태를 인자로 받아 정체 판정만 한다.
# 조회·쓰기를 전혀 하지 않는다(판정 기준 문서화: docs/OPERATIONS.md 수요 게이트 단락).
#
# 사용법: check-provider-stagnation.sh <저장상태> <경과분> <수요watch수> <예산마커0또는1>
#   저장상태        rail_provider_accounts.last_auth_status ('not_checked' 외에는 정체 아님)
#   경과분          now() - updated_at 의 분 단위 정수(행 개정 경과 — 정체 중 행에 쓰기가
#                   없으므로 강등 시점 경과와 같다)
#   수요watch수     활성 수요 watch 수(keepalive 수요 게이트와 동일 정의)
#   예산마커0또는1  옵션B 지출 마커 존재 여부(1=있음, 0=없음)
# 출력(결정적):
#   정체(예산 마커 부재)  "STAGNANT <경과시간(시간, 소수 1자리)>"
#   정체(예산 마커 잔존)  "STAGNANT-BUDGET-SPENT <경과시간(시간, 소수 1자리)>"
#   아니면 "OK"
#
# 정체 기준(세 조건 동시 성립):
#   1. 저장상태 == 'not_checked' (근거 상실로 authenticated에서 강등된 뒤 정체되는 상태)
#   2. 경과분 > 1440 (임계 24시간 초과 — 수요 관찰 마커 TTL·보호 계단 캡과 같은 기준)
#   3. 수요watch수 == 0 (수요 감시가 없으면 복구 경로가 열리지 않는다)
# 정체가 확정된 뒤에만 예산 마커로 경고 종류를 나눈다(t_881ea5e1):
#   마커 부재(0)  옵션B 1회 예산 미지출 — 다음 콜드 틱이 재구축할 수 있는 정체(안전망 경고)
#   마커 잔존(1)  불확실 제출(전송 실패·응답 소실·취소)이 남긴 지출 클레임이 자동 재구축을
#                 봉인한 정체 — 근거 소실·수요 발생·크리덴셜 버전 변경 전까지 자동 복구
#                 경로가 열리지 않는다.
set -euo pipefail

status="${1:?저장상태 필요}"
elapsed_min="${2:?경과분 필요}"
demand_count="${3:?수요 watch 수 필요}"
budget_marker="${4:?예산 마커(0|1) 필요}"

# t_881ea5e1: 마커는 계약대로 0|1만 받는다 — 조회 실패 등의 알 수 없는 값이
# 조용한 오판으로 흐르지 않도록 명시적으로 거부한다.
case "$budget_marker" in
    0|1) ;;
    *)
        printf '오류: 예산 마커는 0 또는 1이어야 한다(받은 값: %s)\n' "$budget_marker" >&2
        exit 2
        ;;
esac

threshold_min=1440

if [ "$status" != "not_checked" ]; then
    echo "OK"
    exit 0
fi
if [ "$demand_count" -ne 0 ]; then
    echo "OK"
    exit 0
fi
if [ "$elapsed_min" -le "$threshold_min" ]; then
    echo "OK"
    exit 0
fi

# 임계 초과 정체가 확정된 경우에만 마커 상태로 경고 종류를 나눈다(t_881ea5e1).
stagnant_hours="$(awk -v minutes="$elapsed_min" 'BEGIN { printf "%.1f", minutes / 60 }')"
if [ "$budget_marker" -eq 0 ]; then
    printf 'STAGNANT %s\n' "$stagnant_hours"
else
    printf 'STAGNANT-BUDGET-SPENT %s\n' "$stagnant_hours"
fi