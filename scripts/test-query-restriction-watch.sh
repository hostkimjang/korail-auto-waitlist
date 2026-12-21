#!/usr/bin/env bash
# t_80e34039: railwait_query_restriction_watch.sh 계약 회귀 테스트(모의 스캐너/도커).
#
# 실컨테이너·실계정 없이 모의 스캐너 출력과 모의 `docker ps`로 래퍼의 채널
# 계약만 고정한다: 평시 무음, 발화 헤더(시작/재보고/종결), 시작 시에만 리드
# 인계 멘션, 원천·설정 오류의 ERROR 가시화, 래퍼는 항상 종료 0.
# 실행: bash scripts/test-query-restriction-watch.sh (또는 make verify-ops)
set -Eeuo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
watch_script="${script_dir}/railwait_query_restriction_watch.sh"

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

check_contains() {
    local description="$1" needle="$2" haystack="$3"
    case "$haystack" in
        *"$needle"*)
            pass_count=$((pass_count + 1))
            printf 'ok %s\n' "$description"
            ;;
        *)
            fail_count=$((fail_count + 1))
            printf 'not ok %s\n  needle: %s\n  haystack: %s\n' "$description" "$needle" "$haystack"
            ;;
    esac
}

check_absent() {
    local description="$1" needle="$2" haystack="$3"
    case "$haystack" in
        *"$needle"*)
            fail_count=$((fail_count + 1))
            printf 'not ok %s\n  불필요한 포함: %s\n  haystack: %s\n' "$description" "$needle" "$haystack"
            ;;
        *)
            pass_count=$((pass_count + 1))
            printf 'ok %s\n' "$description"
            ;;
    esac
}

# 모의 저장소 구조 구축: 임시 리포에 래퍼·스캐너·가짜 인터프리터·가짜 docker를 심는다.
setup_repo() {
    local repo_root="$1"
    mkdir -p "${repo_root}/scripts" "${repo_root}/apps/api/.venv/bin" "${repo_root}/bin"
    cp "$watch_script" "${repo_root}/scripts/railwait_query_restriction_watch.sh"
    : >"${repo_root}/scripts/query_restriction_scan.py"
    cat >"${repo_root}/apps/api/.venv/bin/python" <<'PYSHIM'
#!/usr/bin/env bash
cat "${FAKE_SCAN_OUT:-/dev/null}"
exit "${FAKE_SCAN_RC:-0}"
PYSHIM
    chmod +x "${repo_root}/apps/api/.venv/bin/python"
    cat >"${repo_root}/bin/docker" <<'DOCKERSHIM'
#!/usr/bin/env bash
if [ "${1:-}" = "ps" ]; then
    # ${VAR-default}: 언셋일 때만 기본값 — 빈 문자열(컨테이너 없음)은 그대로 통과시킨다.
    printf '%s\n' "${FAKE_DOCKER_PS-railwait-test-korail-browser-adapter-1}"
    exit 0
fi
exit 1
DOCKERSHIM
    chmod +x "${repo_root}/bin/docker"
}

tmp_base="$(mktemp -d)"
trap 'rm -rf "$tmp_base"' EXIT

scan_out="${tmp_base}/scan_out.txt"

# --- 1) 평시 무음: 스캐너 exit 0 → 아무것도 출력하지 않는다 -------------------
repo="${tmp_base}/silent"; setup_repo "$repo"
printf 'SCAN x\nSUMMARY y\nVERDICT=OK\n' >"$scan_out"
out="$(PATH="${repo}/bin:$PATH" FAKE_SCAN_OUT="$scan_out" FAKE_SCAN_RC=0 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
rc=$?
check "무음 런 종료코드 0" "0" "$rc"
check "무음 런 출력 없음" "" "$out"

# --- 2) 에피소드 시작: 헤더 + 비민감 라인 + 리드 인계 멘션 --------------------
repo="${tmp_base}/start"; setup_repo "$repo"
cat >"$scan_out" <<'OUT'
SCAN since_min=120 now=2026-12-21T05:00:00+00:00 events=3 malformed=0 ignored_text=0
EPISODE_START rule=QUERY_RESTRICTION count=2 first=2026-12-21T04:50:00+00:00 last=2026-12-21T04:55:00+00:00 triggers=marker_code_8003
SUMMARY rule=QUERY_RESTRICTION status=OPEN observed=2 reason=started next_renew=2026-12-21T06:00:00+00:00
VERDICT=REPORT reportable=1
OUT
out="$(PATH="${repo}/bin:$PATH" FAKE_SCAN_OUT="$scan_out" FAKE_SCAN_RC=11 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
rc=$?
check "시작 런 종료코드 0(래퍼)" "0" "$rc"
check_contains "시작 헤더" "에피소드 시작" "$out"
check_contains "시작 라인 통과" "EPISODE_START rule=QUERY_RESTRICTION" "$out"
check_contains "리드 인계 멘션" "<@1576557894772596776>" "$out"
check_absent "SUMMARY는 채널에 통과시키지 않음" "SUMMARY" "$out"

# --- 3) 지속 재보고: 헤더만, 멘션 없음 ----------------------------------------
repo="${tmp_base}/renew"; setup_repo "$repo"
cat >"$scan_out" <<'OUT'
SCAN since_min=120 now=2026-12-21T06:20:00+00:00 events=4 malformed=0 ignored_text=0
EPISODE_RENEW rule=QUERY_RESTRICTION count=4 reported=2 elapsed_min=90 last_restriction=2026-12-21T06:15:00+00:00 quiet_min=5 triggers=marker_code_8003
SUMMARY rule=QUERY_RESTRICTION status=OPEN observed=4 reason=renewed next_renew=2026-12-21T07:20:00+00:00
VERDICT=REPORT reportable=1
OUT
out="$(PATH="${repo}/bin:$PATH" FAKE_SCAN_OUT="$scan_out" FAKE_SCAN_RC=11 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
check_contains "재보고 헤더" "지속 보고" "$out"
check_absent "재보고에는 인계 멘션 없음" "<@1576557894772596776>" "$out"

# --- 4) 복구 종결: 헤더만, 멘션 없음 ------------------------------------------
repo="${tmp_base}/close"; setup_repo "$repo"
cat >"$scan_out" <<'OUT'
SCAN since_min=120 now=2026-12-21T06:30:00+00:00 events=5 malformed=0 ignored_text=0
EPISODE_CLOSE rule=QUERY_RESTRICTION status=RECOVERED count=4 first=2026-12-21T04:50:00+00:00 last=2026-12-21T06:15:00+00:00 recovered_at=2026-12-21T06:25:00+00:00 duration_min=95 triggers=marker_code_8003
SUMMARY rule=QUERY_RESTRICTION status=RECOVERED observed=4 reason=closed_recovered next_renew=-
VERDICT=REPORT reportable=1
OUT
out="$(PATH="${repo}/bin:$PATH" FAKE_SCAN_OUT="$scan_out" FAKE_SCAN_RC=11 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
check_contains "종결 헤더" "복구 종결" "$out"
check_absent "종결에는 인계 멘션 없음" "<@1576557894772596776>" "$out"

# --- 5) 원천 오류(40): ERROR 가시화, 래퍼는 0으로 끝낸다 ----------------------
repo="${tmp_base}/source_error"; setup_repo "$repo"
printf 'ERROR docker logs failed for x: boom\n' >"$scan_out"
out="$(PATH="${repo}/bin:$PATH" FAKE_SCAN_OUT="$scan_out" FAKE_SCAN_RC=40 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
rc=$?
check "원천 오류 런 종료코드 0(래퍼)" "0" "$rc"
check_contains "원천 오류 가시화" "ERROR exit=40" "$out"

# --- 6) 어댑터 컨테이너 미발견: SOURCE_ERROR, 스캐너 호출 없이 ----------------
repo="${tmp_base}/no_container"; setup_repo "$repo"
out="$(PATH="${repo}/bin:$PATH" FAKE_DOCKER_PS="" FAKE_SCAN_OUT=/dev/null FAKE_SCAN_RC=0 \
    bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
rc=$?
check "컨테이너 미발견 종료코드 0(래퍼)" "0" "$rc"
check_contains "컨테이너 미발견 가시화" "SOURCE_ERROR" "$out"

# --- 7) 인터프리터 부재: ERROR, 크론을 실패로 만들지 않는다 -------------------
repo="${tmp_base}/no_python"; setup_repo "$repo"
rm "${repo}/apps/api/.venv/bin/python"
out="$(PATH="${repo}/bin:$PATH" bash "${repo}/scripts/railwait_query_restriction_watch.sh" 2>&1)"
rc=$?
check "인터프리터 부재 종료코드 0(래퍼)" "0" "$rc"
check_contains "인터프리터 부재 가시화" "ERROR" "$out"

printf '\n%d passed, %d failed\n' "$pass_count" "$fail_count"
[ "$fail_count" -eq 0 ]