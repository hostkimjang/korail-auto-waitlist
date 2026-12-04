#!/usr/bin/env python3
"""Poll the CloakBrowser free-key claim endpoint until the user confirms their email.

Mirrors cloakbrowser/license.py:check_claim — the claim code is a bearer secret
and travels in the POST body only, never in a URL. On success the key is written
to cloakhome/license.key (0600) so the run container picks it up via its mount.
Nothing secret is printed.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CODE_FILE = os.path.join(HERE, "claim_code")
LICENSE_FILE = os.path.join(ROOT, "cloakhome", "license.key")
STATUS_FILE = os.path.join(HERE, "claim_status")
CLAIM_URL = "https://cloakbrowser.dev/api/license/free/claim"
DEADLINE = time.time() + 48 * 3600


def main() -> int:
    code = open(CODE_FILE).read().strip()
    while time.time() < DEADLINE:
        req = urllib.request.Request(
            CLAIM_URL,
            data=json.dumps({"code": code}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        status = "error"
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode())
            if isinstance(body, dict):
                status = str(body.get("status") or "pending")
                if status == "ready":
                    key = str(body.get("license_key") or "").strip()
                    if key.startswith("cb_"):
                        fd = os.open(LICENSE_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                        with os.fdopen(fd, "w") as fh:
                            fh.write(key + "\n")
                        with open(STATUS_FILE, "w") as fh:
                            fh.write("saved\n")
                        print("CLAIM_RESULT saved (key length hidden)", flush=True)
                        return 0
                    status = "ready_but_no_key"
                elif status == "has_key":
                    with open(STATUS_FILE, "w") as fh:
                        fh.write("has_key\n")
                    print("CLAIM_RESULT has_key (email already holds a free key)", flush=True)
                    return 3
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass
        time.sleep(15)
    with open(STATUS_FILE, "w") as fh:
        fh.write("deadline\n")
    print("CLAIM_RESULT deadline", flush=True)
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
