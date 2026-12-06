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
#   정체  "STAGNANT <경과시간(시간, 소수 1자리)>"
#   아니면 "OK"
#
# 정체 기준(세 조건 동시 성립):
#   1. 저장상태 == 'not_checked' (근거 상실로 authenticated에서 강등된 뒤 정체되는 상태)
#   2. 경과분 > 1440 (임계 24시간 초과 — 수요 관찰 마커 TTL·보호 계단 캡과 같은 기준)
#   3. 수요watch수 == 0 이고 예산마커 == 0 (수요 감시 0 + 옵션B 1회 예산 미지출)
set -euo pipefail

status="${1:?저장상태 필요}"
elapsed_min="${2:?경과분 필요}"
demand_count="${3:?수요 watch 수 필요}"
budget_marker="${4:?예산 마커(0|1) 필요}"

threshold_min=1440

if [ "$status" != "not_checked" ]; then
    echo "OK"
    exit 0
fi
if [ "$demand_count" -ne 0 ]; then
    echo "OK"
    exit 0
fi
if [ "$budget_marker" -ne 0 ]; then
    echo "OK"
    exit 0
fi
if [ "$elapsed_min" -gt "$threshold_min" ]; then
    printf 'STAGNANT %s\n' "$(awk -v minutes="$elapsed_min" 'BEGIN { printf "%.1f", minutes / 60 }')"
else
    echo "OK"
fi
