#!/bin/bash
# t_cf69fafb — decrypt the release DB's KORAIL credential for the harness (READ-ONLY).
# Mirrors logs/t_4b23d091-live/live_login_once.py: SELECT only, Fernet decrypt with
# SECRET_ENCRYPTION_KEY from the release .env, plaintext written to work/creds.json
# (0600, gitignored) for the throwaway container. Nothing is printed in plaintext.
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
S="$HOME/Library/Application Support/MacMiniHomeServer/services/railwait"
REPO="$HOME/Library/Application Support/MacMiniHomeServer/services/korail-auto-waitlist"
PY="$REPO/apps/api/.venv/bin/python"   # repo venv (cryptography); main checkout, read-only use
[ -x "$PY" ] || { echo "ERR: $PY 없음"; exit 2; }
[ -f "$S/.env" ] || { echo "ERR: release .env 없음"; exit 2; }
PG=$(docker ps --format '{{.Names}}' | grep -E '^railwait-.*-postgres-1$' | head -1)
[ -n "$PG" ] || { echo "ERR: postgres 컨테이너 미발견"; exit 2; }

# take user/db straight from .env (same values the services use)
PU=$(grep -m1 '^POSTGRES_USER=' "$S/.env" | cut -d= -f2- | tr -d "\"'")
PDB=$(grep -m1 '^POSTGRES_DB=' "$S/.env" | cut -d= -f2- | tr -d "\"'")
CIPHER=$(docker exec "$PG" psql -U "$PU" -d "$PDB" -tAc \
  "SELECT credentials_ciphertext FROM rail_provider_accounts WHERE upper(provider)='KORAIL' LIMIT 1;" | tr -d '\r')
[ -n "$CIPHER" ] || { echo "ERR: credentials_ciphertext 조회 실패"; exit 2; }
echo "CIPHER length=${#CIPHER}"

umask 077
printf '%s' "$CIPHER" | "$PY" "$DIR/work_prep_decrypt.py" "$S/.env" "$DIR/work/creds.json"
RC=$?
chmod 600 "$DIR/work/creds.json" 2>/dev/null
echo "PREP_RC=$RC (plaintext only in work/creds.json, 0600, gitignored)"
exit $RC
