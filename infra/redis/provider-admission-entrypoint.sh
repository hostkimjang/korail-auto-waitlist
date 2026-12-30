#!/bin/sh
set -eu

# Recreate the narrowly scoped role on every Redis start. The ACL file lives in
# tmpfs; only the password hash is written and the password never becomes argv.
umask 077
acl_file=/tmp/rail-waitlist-users.acl
printf '%s\n' 'user default on nopass ~* &* +@all' > "$acl_file"
if [ -n "${KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD:-}" ]; then
    password_hash=$(printf '%s' "$KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD" | sha256sum)
    password_hash=${password_hash%% *}
    # The login and query admission keys hold separate per-flow holds, and the legacy
    # shared key is still read during the transition window, for the login flow only. The login-submission key
    # holds only the last official login submission time (no account data). The two
    # escalation keys hold the persisted per-flow protection steps; +del backs the
    # gate reset after an explicit account unlink. Missing grants here caused
    # the 2026-12-04 silent NoPermissionError escalation failure (t_cedde08c).
    printf '%s\n' "user korail-cooldown on #${password_hash} ~rail-waitlist:korail:provider-admission:login:v1 ~rail-waitlist:korail:provider-admission:query:v1 ~rail-waitlist:korail:provider-admission:v1 ~rail-waitlist:korail:login-submission:v1 ~rail-waitlist:korail:protection-escalation:login:v1 ~rail-waitlist:korail:protection-escalation:query:v1 ~rail-waitlist:korail:protection-escalation:v1 -@all +eval +del +time +hgetall +hget +hset +pexpire +ping +select +client|setinfo" >> "$acl_file"
fi
unset KORAIL_PROVIDER_COOLDOWN_REDIS_PASSWORD password_hash
exec redis-server --appendonly yes --appendfsync everysec --aclfile "$acl_file"
