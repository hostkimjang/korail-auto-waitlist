"""t_cf69fafb — mitmproxy inline observer: dump korail.com request/response headers.

Replaces the card's "squid forensics" wording: no squid existed in the stack
(grep 0 hits in repo/history/live containers). The requirement's intent — an
observer outside the browser reading the raw `x-dynapath-deferred` header of the
login POST — is met by mitmproxy terminating TLS in the isolated harness net.
Caveat recorded in REPORT.md: origin TLS fingerprints as mitmproxy, not Chrome.

Full header values (including deferred tokens) go only to /mitmlog JSONL on the
host (gitignored, 0600); commit/report excerpts must mask them.
"""
import json
import os
import re
import time

OUT = os.environ.get("MITM_OUT", "/mitmlog/mitm.jsonl")
DOMAIN_RE = re.compile(r"^(?:.*\.)?korail\.com$", re.I)
DEFERRED = "x-dynapath-deferred"
SECRET_HDRS = {
    "cookie",
    "set-cookie",
    "authorization",
    "proxy-authorization",
    "x-csrf-token",
    "x-xsrf-token",
}
MARKERS = {
    "macro_err1": re.compile(r"macro_err1", re.I),
    "code_8002": re.compile(r"code\s*:?\s*-\s*8002|(?<!\d)-8002(?!\d)"),
}
BODY_CAP = 4096


def _mask_headers(hdrs):
    out = {}
    for k, v in hdrs.items():
        low = k.lower()
        if low in SECRET_HDRS:
            out[low] = f"*(masked:{len(str(v))}B)"
        else:
            out[low] = v
    return out


def _mask_body(text):
    # login form bodies may embed the plaintext password
    text = re.sub(
        r"((?:password|pwd|passwd)%5B?(?:%5D?=|=|'%3A\"?|\":\"))(.*?)(&|%26|\"|$)",
        r"\1***\3",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(\"(?:password|pwd|passwd)\")\s*:\s*\"[^\"]*\"", r"\1:\"***\"", text, flags=re.I
    )
    return text[:BODY_CAP]


def response(flow):
    try:
        req, resp = flow.request, flow.response
        if resp is None:
            return
        host = (req.pretty_host or "").lower().split(":")[0]
        if not DOMAIN_RE.match(host):
            return
        rh = _mask_headers(dict(req.headers.items()))
        sh = _mask_headers(dict(resp.headers.items()))
        body = ""
        try:
            body = resp.get_text(strict=False) or ""
        except Exception:  # noqa: BLE001
            pass
        markers = {name: bool(rx.search(body or "")) for name, rx in MARKERS.items()}
        rec = {
            "ts": round(time.time(), 3),
            "host": host,
            "method": req.method,
            "url": req.pretty_url,
            "http_version": f"{req.http_version}/{resp.http_version}",
            "status": resp.status_code,
            "request_headers": rh,
            "response_headers": sh,
            "deferred_in_request": req.headers.get(DEFERRED),
            "deferred_in_response": resp.headers.get(DEFERRED),
            "request_post_data": (
                _mask_body(req.get_text(strict=False) or "") if req.method == "POST" else None
            ),
            "response_body_head": _mask_body(body or ""),
            "response_markers": markers,
        }
        line = json.dumps(rec, ensure_ascii=False, default=str)
        # password may still ride in query params of GETs
        line = re.sub(
            r"((?:password|pwd|passwd)=)([^&\"\\]*)", r"\1***", line, flags=re.I
        )
        with open(OUT, "a") as fh:
            fh.write(line + "\n")
    except Exception as err:  # noqa: BLE001 -- observer must never break the flow
        with open(OUT + ".err", "a") as fh:
            fh.write(f"{time.time()} {type(err).__name__}: {err}\n")
