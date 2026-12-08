#!/usr/bin/env bash
# t_99e1a451: check-provider-stagnation.sh 계약 회귀 테스트(mock 런타임 상태 fixture).
#
# 실계정 조회·쓰기 없이 모의 계정 상태로 판정 계약만 고정한다.
# 실행: bash scripts/test-check-provider-stagnation.sh (또는 make verify-ops)
set -Eeuo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
check_script="${script_dir}/check-provider-stagnation.sh"

pass_count=0
fail_count=0

check() {
    local description="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        pass_count=$((pass_count + 1))
        printf 'ok %s\n' "$description"
    else
        fail_count=$((fail_count + 1))
        printf 'not ok %s\n  expected: %s\n  actual:   %s\n' "$description" "$expected" "$actual"
    fi
}

run() {
    bash "$check_script" "$@"
}

# 기존 점검 항목 무손상: healthy 인증 계정은 정체가 아니다.
check "authenticated healthy" "OK" "$(run authenticated 10 0 0)"

# 임계 미만: not_checked이지만 24시간 미만의 경과 — 아직 정체가 아니다.
check "not_checked under threshold" "OK" "$(run not_checked 100 0 0)"

# 경계: 정확히 24시간(1440분, 초과 아님) — 정체가 아니다.
check "not_checked exactly 24h not exceeded" "OK" "$(run not_checked 1440 0 0)"

# 경계+마커: 정확히 24시간 + 예산 마커 존재 — 마커가 경계보다 앞선다(정체가 아니다).
check "not_checked exactly 24h with budget marker" "OK" "$(run not_checked 1440 0 1)"

# 경계: 24시간 초과(1441분) — 정체다.
check "not_checked just over threshold" "STAGNANT 24.0" "$(run not_checked 1441 0 0)"

# 정체 경고: not_checked + 25시간 + 수요 0 + 예산 마커 부재.
check "not_checked 25h stagnant" "STAGNANT 25.0" "$(run not_checked 1500 0 0)"

# 수요 존재: 활성 수요 watch가 있으면 복구 경로가 열려 정체가 아니다.
check "not_checked with demand" "OK" "$(run not_checked 1500 1 0)"

# 예산 마커 잔존(t_881ea5e1): 불확실 제출(전송 실패·응답 소실·취소)이 남긴 지출
# 클레임이 자동 재구축을 봉인한 정체 — 경고 없이 OK로 통과하지 않고 별도 코드로
# 명시적으로 판정한다(변경 전에는 마커가 남아 있으면 정체가 보여도 경고가 없었다).
check "not_checked budget marker left stagnant" "STAGNANT-BUDGET-SPENT 25.0" "$(run not_checked 1500 0 1)"

# 경계+마커 잔존 초과: 1441분(임계 1분 초과) + 마커 존재 — 새 경고 코드의 경계.
check "not_checked just over threshold with budget marker" "STAGNANT-BUDGET-SPENT 24.0" "$(run not_checked 1441 0 1)"

# 수요 존재 + 마커 잔존: 활성 수요 watch가 있으면 복구 경로가 열려 정체가 아니다.
check "not_checked with demand and budget marker" "OK" "$(run not_checked 1500 1 1)"

# 음수 경과 + 마커 잔존: 시계 skew — 임계 초과가 아니므로 정체가 아니다.
check "negative elapsed with budget marker not stagnant" "OK" "$(run not_checked -5 0 1)"

# 강등 상태가 아닌 다른 상태: provider_blocked(보호 계단이 복구)는 정체의 사각지대가 아니다.
check "provider_blocked not stagnant" "OK" "$(run provider_blocked 3000 0 0)"

# 인증 대기 상태: 복구 경로가 살아 있다.
check "auth_required not stagnant" "OK" "$(run auth_required 3000 0 0)"

# 음수 경과(시계 skew): 임계 초과가 아니므로 정체가 아니다.
check "negative elapsed not stagnant" "OK" "$(run not_checked -5 0 0)"

# 마커 입력 검증(t_881ea5e1): 계약값 0|1 이외의 마커는 조용한 오판 대신
# 명시적으로 거부한다(조회 실패 등의 알 수 없는 값이 판정 입력으로 흐르지 않게 함).
marker_reject_rc=0
marker_reject_out="$(run not_checked 1500 0 2 2>&1)" || marker_reject_rc=$?
if [ "$marker_reject_rc" -ne 0 ]; then
    check "invalid budget marker rejected" "pass" "pass"
else
    check "invalid budget marker rejected" "pass" "accepted rc=$marker_reject_rc out=$marker_reject_out"
fi

printf '\n%d passed, %d failed\n' "$pass_count" "$fail_count"
if [ "$fail_count" -ne 0 ]; then
    exit 1
fi
