"""Vendor transport unwrap for the KORAIL login submit path (card t_879c514e).

During the 2026-12-15 site redeploy window (17:45~19:37 KST) the login submit
froze after ``open()`` while the bundle rendered the synthetic block alert.
The original record attributed the freeze to the site's BotManager agent
withholding the credential POST at the XHR send layer; the t_b10d1ab6
teardown of agent 1.9.1 corrects that attribution: the agent is fail-open
(every branch of its send wrapper converges on one native send), the
``-8003`` verdict is issued server-side (no client constant generates it),
and the observed two-way split (silent wire vs server rejection) is an
observation-layer artifact — the owner observer records only XHR/Fetch whose
origin stack carries an async parent, so an empty ``requests=[]`` cannot tell
"nothing was sent" from "sent but dropped or rejected". Which client-side
layer actually held the request stays open (the dp.helper replacement-class
gate remains only a strong hypothesis). Isolated harness evidence
(t_879c514e runs v5~v9) is unchanged: with the wrapper chain restored the
same humanized site flow completes natively — the ``loginProcess`` POST
reaches the wire and the server answers — so the frozen submit was a
client-side failure of the wrapping stack, not a server verdict.

This module restores the vendor-wrapping-free transport through pydoll's
ordinary ``execute_script`` channel. No document-start injection is involved:
the adapter removed that seam deliberately and ``docs/POLICY_AND_SAFETY.md``
keeps diagnostics scoped to the current document, so the unwrap also stays
scoped to the document it repairs.

Mechanism (proven cross-realm in the harness, v9):

* a hidden same-origin iframe is created; its realm carries XHR references
  distinct from the wrapped main-frame ones because the agent only wraps the
  frame stack it saw while loading (the clean realm is not claimed to be
  bit-exact pristine — harness runs measured residual instrumentation there;
  the identity probe below is the actual proof),
* the iframe natives replace the main-frame prototype ``open``/``send`` and an
  identity probe proves the assignment before the credential click dispatches,
* ``fetch`` is deliberately preserved: the login request family uses XHR only,
  and assigning a cross-realm fetch would hand the SPA foreign-realm
  ``Response`` objects.

Fail-open by contract: every failure mode (script error, missing iframe realm,
failed verification) leaves the page in place and the login proceeds on the
pre-fix behavior. The assignment and the identity probe run as one synchronous
evaluation, so a half-applied replacement is possible in principle but has
narrow observability — no exact-restoration claim is made. Each outcome logs
one secret-free line with a closed error token through ``_log_quietly``, so a
failing logging handler cannot raise into the login path either. The hidden
iframe stays mounted on purpose: its realm keeps the assigned functions alive
for the whole document.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Final

# Closed error tokens only ever reach the log line — the script returns no page
# text, URLs, values, or secrets (see POLICY_AND_SAFETY 비민감 원칙).
# Lexically complete closed vocabulary: every token that can reach the log
# line lives here. The page script emits the first four as ``out.error``
# literals; ``script_envelope_unexpected`` is produced locally by
# ``classify_unwrap_result`` when the envelope shape is unexpected.
_UNWRAP_ERROR_TOKENS: Final[frozenset[str]] = frozenset(
    {
        "iframe_realm_missing",
        "frames_not_distinct",
        "verify_failed",
        "exception",
        "script_envelope_unexpected",
    }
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
    // 카드 t_879c514e 리뷰 라운드 1: send도 함께 가드한다 — 병적 레짐에서
    // send가 undefined면 대입 후 프로브가 undefined === undefined로 위양성
    // restored=true를 낼 수 있다.
    if (
      !w
      || !w.XMLHttpRequest
      || typeof w.XMLHttpRequest.prototype.open !== 'function'
      || typeof w.XMLHttpRequest.prototype.send !== 'function'
    ) {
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
# 한계(리뷰 라운드 1 기록): 이 값은 페이지 평가 제한일 뿐이고, pydoll의 CDP
# 명령 핸들러 대기는 별도 60초 상한(find_elements_mixin._execute_command의
# timeout=60)이다 — 렌더러가 완전히 정지하면 클릭까지 최장 약 60초 지연된다.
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


def _log_quietly(
    logger: logging.Logger,
    message: str,
    *args: object,
    warning: bool = False,
) -> None:
    """Log one event line; a failing logging handler must not reach the login path."""

    try:
        if warning:
            logger.warning(message, *args)
        else:
            logger.info(message, *args)
    except Exception:  # noqa: BLE001 -- 로거 인프라 장애도 fail-open 계약의 일부다.
        pass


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
        _log_quietly(
            event_logger,
            "KORAIL login transport unwrap stage=pre_submit outcome=script_error error_type=%s",
            type(error).__name__,
            warning=True,
        )
        return False
    restored, error_token = classify_unwrap_result(decode_script_envelope(response))
    if restored:
        _log_quietly(
            event_logger, "KORAIL login transport unwrap stage=pre_submit outcome=restored"
        )
    else:
        _log_quietly(
            event_logger,
            "KORAIL login transport unwrap stage=pre_submit outcome=not_restored error=%s",
            error_token or "unknown",
        )
    return restored
