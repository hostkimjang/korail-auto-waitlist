#!/usr/bin/env bash
# 레일웨잇 조회 제한 에피소드 감시 래퍼 (카드 t_80e34039).
#
# 매 5분 로그인 이상 감시 크론(railwait-login-anomaly-cron.sh)이 이 래퍼를
# 이어서 호출하는 체인으로 운영한다. 관측 소스는 브라우저 어댑터 로그 단일
# 소스다(12-21 실측: 조회 제한 마커가 워커·API 로그에는 없음).
#
# 동작 계약:
#   - 평시 무음: 스캐너가 보고할 것이 없으면(exit 0) 아무것도 출력하지 않는다.
#   - 발화 시(exit 11)만 출력: 에피소드 시작=🚨(리드 인계 멘션 포함),
#     지속 재보고=⏳, 복구 종결=✅. 원문 로그 대신 비민감 토큰 라인만 통과시킨다.
#   - 그 외 종료코드(설정 30·원천 40)는 ERROR 한 줄로 가시화한다.
#   - 이 래퍼 자체는 항상 0으로 끝낸다(크론 실패 오탐 방지 — 로그인 래퍼와 동형).
#
# 상태 파일은 리포 로그 디렉터리(gitignore됨)에 둔다 — 에피소드 기억(시작/직전
# 보고 시각·횟수)으로 크론 수집창 겹침과 재보고 도배를 막는다.
set -u

# 이 래퍼는 리포의 scripts/ 안에 있으므로 저장소 루트는 한 단계 위다.
REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$REPO/apps/api/.venv/bin/python"
SCANNER="$REPO/scripts/query_restriction_scan.py"
STATE="$REPO/logs/query-restriction-scan/state.json"

if [ ! -x "$PY" ]; then
  echo "[query-restriction-watch] ERROR: 인터프리터 없음: $PY"
  exit 0
fi
if [ ! -f "$SCANNER" ]; then
  echo "[query-restriction-watch] ERROR: 스캐너 없음: $SCANNER"
  exit 0
fi

ADAPTER="$(docker ps --format '{{.Names}}' 2>/dev/null | grep korail-browser-adapter | head -1)"
if [ -z "$ADAPTER" ]; then
  echo "[query-restriction-watch] SOURCE_ERROR: 어댑터 컨테이너 미발견 — 스택 재해시 변경 가능성, 확인 필요"
  exit 0
fi

mkdir -p "$(dirname "$STATE")"
OUT="$("$PY" "$SCANNER" --docker-container "$ADAPTER" --state-file "$STATE" 2>&1)"
RC=$?

case "$RC" in
  0)
    ;; # 평시 무음 — 아무것도 올리지 않는다
  11)
    if printf '%s\n' "$OUT" | grep -q '^EPISODE_START'; then
      echo "🚨 [조회 제한 감시 · 에피소드 시작] (매 5분 감시, 비민감 마커만)"
    elif printf '%s\n' "$OUT" | grep -q '^EPISODE_RENEW'; then
      echo "⏳ [조회 제한 감시 · 지속 보고] (에피소드 진행 중, 최소 재보고 간격 준수는 스캐너 계약)"
    else
      echo "✅ [조회 제한 감시 · 복구 종결]"
    fi
    printf '%s\n' "$OUT" | grep -E '^(SCAN|EPISODE_|VERDICT)'
    if printf '%s\n' "$OUT" | grep -q '^EPISODE_START'; then
      echo "조사: 트리거·단계 분포 좁히기는 조사 카드로. 운영 재시작·재배포는 사용자 승인 영역."
      echo "인계 <@1576557894772596776>"
    fi
    ;;
  *)
    TAIL="$(printf '%s\n' "$OUT" | tail -2 | tr '\n' ' ')"
    echo "[query-restriction-watch] ERROR exit=$RC — $TAIL"
    ;;
esac

exit 0