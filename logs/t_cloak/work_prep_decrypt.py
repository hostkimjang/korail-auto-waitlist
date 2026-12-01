#!/usr/bin/env python3
"""t_cf69fafb — decrypt the KORAIL credential ciphertext (stdin) → creds.json.

Mirrors rail_waitlist.security.SecretBox + config.Settings.encryption_key
(Fernet key = urlsafe_b64(sha256(SECRET_ENCRYPTION_KEY material))), reading the
release .env for the raw material. The release .env wraps values in single
quotes; compose strips them, so we strip them here. Writes a 0600 JSON and
prints only a masked summary.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys

from cryptography.fernet import Fernet


def main() -> int:
    env_path, out_path = sys.argv[1], sys.argv[2]
    env: dict[str, str] = {}
    for line in open(env_path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'")
    key = base64.urlsafe_b64encode(hashlib.sha256(env["SECRET_ENCRYPTION_KEY"].encode()).digest())
    cipher = sys.stdin.read().strip()
    payload = json.loads(Fernet(key).decrypt(cipher.encode("ascii")).decode("utf-8"))
    if not isinstance(payload, dict) or "login_id" not in payload or "password" not in payload:
        print("ERR: unexpected payload shape", file=sys.stderr)
        return 2
    creds = {
        "login_id": str(payload["login_id"]),
        "password": str(payload["password"]),
        "login_method": str(payload.get("login_method") or "membership_number"),
    }
    fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(creds, fh)
    lid = creds["login_id"]
    masked = lid[0] + "*" * max(len(lid) - 2, 0) + (lid[-1] if lid else "")
    print(
        f"CREDS masked_id={masked} len_id={len(lid)} "
        f"len_pw={len(creds['password'])} method={creds['login_method']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
