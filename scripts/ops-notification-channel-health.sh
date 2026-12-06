#!/bin/sh
# 알림 채널 헬스 읽기 전용 점검 (t_eb970144).
# 목적: WEB_PUSH VAPID 401처럼 채널이 활성화된 채로 발송이 계속 실패하는 고장을
#       일일 점검에서 자동 노출한다. DB 쓰기·재기동·외부 발송이 없고 SELECT만 실행한다.
# 사용: sh scripts/ops-notification-channel-health.sh
#       임계값 조정: NOTIFY_FAIL_WARN_COUNT(기본 50건/24h), NOTIFY_PERSIST_WARN_COUNT(기본 5건/24h),
#                    NOTIFY_FAIL_WINDOW_HOURS(기본 24)
# 종료 코드: postgres 조회가 정상이면 WARN 행이 있어도 0, DB를 못 보면 1.
set -u

WARN_COUNT="${NOTIFY_FAIL_WARN_COUNT:-50}"
PERSIST_COUNT="${NOTIFY_PERSIST_WARN_COUNT:-5}"
WINDOW_HOURS="${NOTIFY_FAIL_WINDOW_HOURS:-24}"
for v in "$WARN_COUNT" "$PERSIST_COUNT" "$WINDOW_HOURS"; do
  case "$v" in (''|*[!0-9]*) echo "[알림채널] ERR 임계값은 숫자여야 합니다: $v"; exit 2;; esac
done

P=$(docker ps --format '{{.Names}}' | grep -E '^railwait-.*-postgres-1$' | head -1)
if [ -z "$P" ]; then
  echo "[알림채널] ERR postgres 컨테이너 없음"
  exit 1
fi

# 구독 엔드포인트·URL은 노출하지 않는다: 채널 메타데이터와 오류 분류만 출력한다.
SQL="
SELECT left(c.id, 8), c.kind, replace(c.name, '|', '/'), c.enabled,
  count(*) FILTER (WHERE e.status = 'FAILED' AND e.created_at >= now() - make_interval(hours => ${WINDOW_HOURS})),
  count(*) FILTER (WHERE e.status = 'FAILED'),
  count(*) FILTER (WHERE e.status = 'SENT'),
  coalesce(mode() WITHIN GROUP (ORDER BY e.last_error), '-'),
  coalesce(to_char(max(e.created_at) FILTER (WHERE e.status = 'FAILED') AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI'), '-')
FROM notification_channels c
LEFT JOIN outbox_events e
  ON e.aggregate_id = c.id AND e.event_type LIKE 'notification.%'
GROUP BY c.id, c.kind, c.name, c.enabled, c.created_at
ORDER BY 5 DESC, c.created_at;
"

ROWS=$(printf '%s\n' "$SQL" | docker exec -i "$P" sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "|" -f -' 2>&1)
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  echo "[알림채널] ERR 조회 실패 (exit $STATUS): $(printf '%s' "$ROWS" | head -1 | cut -c1-120)"
  exit 1
fi

echo "[알림채널] 최근 ${WINDOW_HOURS}h 발송 실패 (읽기 전용; 누적임계 ${WARN_COUNT}건, 지속오류임계 ${PERSIST_COUNT}건)"
echo "[알림채널] id8|kind|name|활성|실패${WINDOW_HOURS}h|누적실패|누적성공|마지막오류|마지막실패KST|판정"
printf '%s\n' "$ROWS" | awk -F'|' -v warn="$WARN_COUNT" -v persist="$PERSIST_COUNT" '
NF >= 9 {
  verdict = "ok"
  if ($4 == "t" && $5 + 0 >= warn + 0) verdict = "WARN(누적)"
  # vapid/설정 오류는 재시도로 회복되지 않는 분류다. 활성화된 채널에서 소수라도 반복되면 경고한다.
  if ($4 == "t" && $5 + 0 >= persist + 0 && $8 ~ /vapid|subscription_rejected|config_decrypt_failed/) verdict = "WARN(지속오류)"
  printf "%s|%s|%s|%s|%s|%s|%s|%s|%s|%s\n", $1, $2, $3, $4, $5, $6, $7, substr($8, 1, 40), $9, verdict
}'
exit 0
