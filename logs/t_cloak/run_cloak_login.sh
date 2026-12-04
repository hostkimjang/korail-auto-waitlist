#!/bin/bash
# t_cf69fafb — run ONE CloakBrowser login with mitm inline forensics.
# Isolation: dedicated bridge network `cloak-net` (default NAT egress, same host
# public IP as the release browser-egress bridge), throwaway containers, nothing
# from the release stack is joined or modified.
#
#   usage: run_cloak_login.sh <label> [--direct]
#     --direct  skip the mitm observer (login #2 fallback, in-browser capture only)
#
# Login budget: every invocation dispatches at most one login POST.
t_cf69fafb() { :; }
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
LABEL="${1:?usage: run_cloak_login.sh <label> [--direct]}"
shift
MODE="mitm"
[ "${1:-}" = "--direct" ] && MODE="direct"

NET=cloak-net
MITM_IMG=mitmproxy/mitmproxy:latest
CLOAK_IMG=cloakhq/cloakbrowser:0.7.3
umask 077
mkdir -p "$DIR/out"
docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null
[ -s "$DIR/cloakhome/license.key" ] || { echo "ERR: cloakhome/license.key 없음 (무료 키 수신 후 재실행)"; exit 2; }
[ -s "$DIR/work/creds.json" ] || { echo "ERR: work/creds.json 없음 — prep_credentials.sh 먼저 실행"; exit 2; }

MITM_ARGS=()
if [ "$MODE" = "mitm" ]; then
  docker rm -f cloak-mitm >/dev/null 2>&1
  # --entrypoint mitmdump: the image entrypoint drops to the `mitmproxy` uid,
  # which cannot write the bind-mounted out dir (Lima virtiofs shows host files
  # as root-owned). Running the daemon as root keeps forensics writes working.
  docker run -d --name cloak-mitm --network "$NET" --entrypoint mitmdump \
    -v "$DIR/mitm:/addon:ro" \
    -v "$DIR/out:/mitmlog" \
    -e MITM_OUT=/mitmlog/mitm_${LABEL}.jsonl \
    "$MITM_IMG" -s /addon/addon.py --listen-host 0.0.0.0 >/dev/null || {
    echo "ERR: mitm 컨테이너 기동 실패"; exit 2; }
  for _ in $(seq 1 30); do
    docker exec cloak-mitm python3 -c 'import socket; socket.create_connection(("127.0.0.1",8080),1.0)' >/dev/null 2>&1 && break
    sleep 0.5
  done
  docker exec cloak-mitm python3 -c 'import socket; socket.create_connection(("127.0.0.1",8080),1.0)' >/dev/null 2>&1 || { echo "ERR: mitm 리스너 대기超时"; docker logs cloak-mitm 2>&1 | tail -5; exit 2; }
  MITM_ARGS=(-e CLOAK_PROXY=http://cloak-mitm:8080)
  echo "MITM up → mitm_${LABEL}.jsonl"
else
  MITM_ARGS=(-e CLOAK_PROXY=)
  echo "DIRECT mode (no external observer)"
fi

echo "CLOAK run label=$LABEL mode=$MODE (Xvfb headful via image entrypoint)"
docker run --rm --init --name "cloak-run-$LABEL" --network "$NET" \
  --shm-size=1g \
  --tmpfs /tmp:size=512m,mode=1777 \
  -v "$DIR/cloakhome:/root/.cloakbrowser" \
  -v "$DIR:/work:ro" \
  -v "$DIR/out:/work_out" \
  -v "$DIR/work/creds.json:/secrets/creds.json:ro" \
  -e CLOAK_CREDS=/secrets/creds.json \
  -e CLOAK_OUT=/work_out \
  -e TZ=Asia/Seoul \
  "${MITM_ARGS[@]}" \
  -e CLOAK_BROWSER_ARGS="" \
  "$CLOAK_IMG" python3 /work/cloak_login_harness.py --label "$LABEL"
RC=$?
echo "RUN_RC=$RC mode=$MODE label=$LABEL"
[ "$MODE" = "mitm" ] && docker logs cloak-mitm 2>&1 | tail -3
exit $RC
