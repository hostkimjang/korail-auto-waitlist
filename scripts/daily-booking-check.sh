#!/usr/bin/env bash

set -Eeuo pipefail

# 격리 컨테이너 매일 자동 예매 확인 래퍼.
# 운영 `railwait-…` 스택과 다른 compose 파일·프로젝트명(railwait-daily-check)만
# 다루며, 어떤 경로에서도 -v(볼륨 삭제)를 쓰지 않는다. 운영 볼륨은 이 프로젝트
# 바깥에 있어 이 스택의 down과 무관하다.
# 절차와 간섭 리스크: docs/OPERATIONS.md의 "격리 컨테이너 매일 자동 예매 확인".

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "${script_dir}/.." && pwd)"
cd "$repo_root"

env_file=".env.daily-check"
compose_file="compose.daily-check.yml"
project="railwait-daily-check"
scenario="scripts/daily_booking_check.py"

usage() {
    cat <<'EOF'
사용법: bash scripts/daily-booking-check.sh <명령> [시나리오 인자...]

  config      .env.daily-check로 compose 구성 검증 (--quiet)
  up          격리 확인 스택만 기동 (운영 컨테이너와 무관)
  status      격리 확인 스택 상태
  run         확인 시나리오 1회 실행 (미결제 예약 1건 생성)
  recheck     직전 실행 표적의 공식 목록 부재 확인 (--mode recheck 인자 전달)
  down        격리 확인 스택 철거 (볼륨 보존)
  logs        격리 어댑터 로그 마지막 80줄 (민감값 미포함)

필요 환경: .env.daily-check에 RAILWAIT_CHECK_TOKEN(32바이트 이상),
KORAIL_CHECK_COOLDOWN_REDIS_PASSWORD, KORAIL_CHECK_LOGIN_ID,
KORAIL_CHECK_PASSWORD. 형식은 .env.daily-check.example 참조.
EOF
}

require_env_file() {
    if [[ ! -f "$env_file" ]]; then
        echo "$env_file 이 없습니다. .env.daily-check.example 를 복사해 채우세요." >&2
        exit 30
    fi
}

load_env_file() {
    # 값을 화면에 출력하지 않고 현재 셸에만 내보낸다.
    set -a
    # shellcheck disable=SC1090
    source "$env_file"
    set +a
}

compose_cli() {
    docker compose -p "$project" --env-file "$env_file" -f "$compose_file" "$@"
}

command_name="${1:-}"
if [[ -z "$command_name" ]]; then
    usage
    exit 40
fi
shift || true

case "$command_name" in
    config)
        require_env_file
        compose_cli config --quiet
        echo "CONFIG_OK"
        ;;
    up)
        require_env_file
        compose_cli up -d "$@"
        echo "STACK_UP project=$project"
        ;;
    status)
        require_env_file
        compose_cli ps
        ;;
    run)
        require_env_file
        load_env_file
        mkdir -p logs-daily-check
        python3 "$scenario" --mode check "$@" 2>&1 | tee -a "logs-daily-check/run-$(date +%Y%m%d-%H%M%S).log"
        ;;
    recheck)
        require_env_file
        load_env_file
        mkdir -p logs-daily-check
        python3 "$scenario" --mode recheck "$@" 2>&1 | tee -a "logs-daily-check/recheck-$(date +%Y%m%d-%H%M%S).log"
        ;;
    down)
        require_env_file
        # -v 를 붙이지 않는다: redis 볼륨은 프로젝트 안에 남아도 해가 없고,
        # 관행적으로 어떤 compose 내리고도 볼륨 삭제를 하지 않는다.
        compose_cli down --remove-orphans
        echo "STACK_DOWN project=$project (볼륨 보존)"
        ;;
    logs)
        require_env_file
        compose_cli logs --tail 80 korail-browser-adapter
        ;;
    help|-h|--help)
        usage
        ;;
    *)
        usage
        exit 40
        ;;
esac
