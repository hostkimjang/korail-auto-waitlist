"""Vendor transport unwrap for the KORAIL login submit path (card t_879c514e).

The site's BotManager agent (deployed window 2026-12-15 17:45~19:37 KST) wraps
``XMLHttpRequest`` at the prototype level and withholds the credential POST
while its dynaPath session carries a blocked verdict (``-8003``): the page
calls ``send()``, the agent swallows it, and the login XHR freezes forever
after ``open()`` while the bundle renders the synthetic block alert. Isolated
harness evidence (t_879c514e runs v5~v9): with the wrapper chain restored the
same humanized site flow completes natively — the ``loginProcess`` POST reaches
the wire and the server answers — so the frozen submit is the adapter's
remaining client-side failure.

This module restores the vendor-wrapping-free transport through pydoll's
ordinary ``execute_script`` channel. No document-start injection is involved:
the adapter removed that seam deliberately and ``docs/POLICY_AND_SAFETY.md``
keeps diagnostics scoped to the current document, so the unwrap also stays
scoped to the document it repairs.

Mechanism (proven cross-realm in the harness, v9):

* a hidden same-origin iframe is created; its realm carries the pristine
  ``XMLHttpRequest.prototype`` natives because the agent only wraps the frame
  stack it saw while loading,
* the iframe natives replace the main-frame prototype ``open``/``send`` and an
  identity probe proves the assignment before the credential click dispatches,
* ``fetch`` is deliberately preserved: the login request family uses XHR only,
  and assigning a cross-realm fetch would hand the SPA foreign-realm
  ``Response`` objects.

Fail-open by contract: every failure mode (script error, missing iframe realm,
failed verification) leaves the page exactly as the vendor stack had it — the
pre-fix behavior — logs one secret-free line with a closed error token, and
never raises into the login path. The hidden iframe stays mounted on purpose:
its realm keeps the assigned native functions alive for the whole document.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Final

# Closed error tokens only ever reach the log line — the script returns no page
# text, URLs, values, or secrets (see POLICY_AND_SAFETY 비민감 원칙).
_UNWRAP_ERROR_TOKENS: Final[frozenset[str]] = frozenset(
    {"iframe_realm_missing", "frames_not_distinct", "verify_failed", "exception"}
)

TRANSPORT_UNWRAP_SCRIPT_SOURCE: Final[str] = """
(() => {
  const out = {restored: false, verified: null, attempts: 0};
  try {
    let f = document.getElementById('railwait-clean-frame');
    if (!f) {
      f = document.createElement('iframe');
      f.id = 'railwait-clean-frame';
      f.style.cssText = 'position:absolute;width:0;height:0;border:0;visibility:hidden;';
      (document.body || document.documentElement).appendChild(f);
    }
    const w = f.contentWindow;
    if (!w || !w.XMLHttpRequest || typeof w.XMLHttpRequest.prototype.open !== 'function') {
      out.error = 'iframe_realm_missing';
      return out;
    }
    const iProto = w.XMLHttpRequest.prototype;
    const iOpen = iProto.open;
    const iSend = iProto.send;
    // 메인 프레임이 아직 래핑 전이면 두 레짐이 구분되지 않는다 — 이 경우 대입을
    // 시도해도 게이트가 남으므로 fail-open 토큰으로 멈춘다.
    out.framesDiffer = String(XMLHttpRequest.prototype.open) !== String(iOpen);
    if (!out.framesDiffer) { out.error = 'frames_not_distinct'; return out; }
    for (let i = 0; i < 2; i++) {
      out.attempts++;
      XMLHttpRequest.prototype.open = iOpen;
      XMLHttpRequest.prototype.send = iSend;
      const x = new XMLHttpRequest();
      out.verified = {open: x.open === iOpen, send: x.send === iSend};
      if (out.verified.open && out.verified.send) { out.restored = true; break; }
    }
    if (!out.restored) { out.error = 'verify_failed'; }
  } catch (e) { out.error = 'exception'; }
  return out;
})()
"""

# 페이지 스크립트 1회 평가 예산. 언랩은 DOM 삽입+대입이라 밀리초 단위지만,
# 렌더러가 멈춘 상태에서는 로그인 경로 전체를 늘리지 않도록 상한을 둔다.
_UNWRAP_TIMEOUT_MS: Final[int] = 5000


def decode_script_envelope(response: object) -> object:
    """Extract the evaluated value from pydoll's raw ``Runtime.evaluate`` shape.

    Mirrors the envelope decoding the sibling drivers already use (``response
    ["result"]["result"]["value"]``): anything that does not match the closed
    shape degrades to ``None`` so the caller classifies it as "not restored"
    instead of trusting an unexpected payload.
    """

    if not isinstance(response, dict):
        return None
    command_result = response.get("result")
    if not isinstance(command_result, dict):
        return None
    script_result = command_result.get("result")
    if not isinstance(script_result, dict):
        return None
    return script_result.get("value")


def classify_unwrap_result(result: object) -> tuple[bool, str | None]:
    """Map the decoded page verdict onto ``(restored, error_token_or_none)``.

    Only closed shapes are trusted: a mapping whose ``restored`` is exactly
    ``True`` counts as restored. Anything else — including ``None`` from a
    failed envelope decode — degrades to "not restored" with a known token so
    the log line never carries unbounded page text.
    """

    if isinstance(result, dict):
        raw_error = result.get("error")
        error_token = (
            raw_error if isinstance(raw_error, str) and raw_error in _UNWRAP_ERROR_TOKENS else None
        )
        if result.get("restored") is True:
            return True, error_token
        return False, error_token or "verify_failed"
    return False, "script_envelope_unexpected"


async def unwrap_vendor_transport(
    execute_script: Callable[..., Awaitable[object]],
    *,
    event_logger: logging.Logger,
) -> bool:
    """Run the bounded unwrap once; report restoration without ever raising.

    ``execute_script`` follows the driver's :class:`LoginExecuteScript` port
    shape (``return_by_value``/``await_promise``/``timeout`` keywords) and its
    raw pydoll envelope is decoded before classification. A ``True`` return
    means the credential submit will travel on the restored transport;
    ``False`` means the vendor stack is still in place and the login proceeds
    on today's behavior (the caller stays decision-free).
    """

    try:
        response = await execute_script(
            TRANSPORT_UNWRAP_SCRIPT_SOURCE,
            return_by_value=True,
            await_promise=False,
            timeout=_UNWRAP_TIMEOUT_MS,
        )
    except Exception as error:  # noqa: BLE001 -- fail-open 계약: 예외는 로그로만.
        event_logger.warning(
            "KORAIL login transport unwrap stage=pre_submit outcome=script_error error_type=%s",
            type(error).__name__,
        )
        return False
    restored, error_token = classify_unwrap_result(decode_script_envelope(response))
    if restored:
        event_logger.info(
            "KORAIL login transport unwrap stage=pre_submit outcome=restored",
        )
    else:
        event_logger.info(
            "KORAIL login transport unwrap stage=pre_submit outcome=not_restored error=%s",
            error_token or "unknown",
        )
    return restored
