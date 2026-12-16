"""Instrumentation-only login click and post-click DOM probes (card t_6af54778).

The deployed login failure signature (click dispatched, zero credential POSTs
inside the owner window) left one question open: did the press actually land on
the submit button, and what did the DOM look like seconds after it? The
harness experiment that DID reach the wire proved both with ``elementFromPoint``
before pressing and a booleans-only snapshot afterwards. This module owns those
two probes and their response parsing so the catalogued markers have one
source; the humanized input owner consumes the click-target probe and the
login driver consumes the post-click snapshot.

Sensitivity contract: every marker this module feeds carries booleans, counts,
closed status tokens, or sanitized DOM identifiers — never input values, never
secrets. Parse helpers fail soft (``None`` means "unreadable"), so a probe that
cannot run degrades to a marker instead of changing the login verdict.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

__all__ = (
    "CLICK_TARGET_PROBE_SCRIPT",
    "CLICK_TARGET_PROBE_TIMEOUT_SECONDS",
    "CLICK_TARGET_REAIM_BUDGET_SECONDS",
    "POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS",
    "POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS",
    "POST_CLICK_DOM_SNAPSHOT_SCRIPT",
    "POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS",
    "PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS",
    "parse_click_target_probe",
    "parse_post_click_dom_snapshot",
    "sanitize_log_token",
)

# One evaluate round trip; a hung probe degrades to the unavailable marker
# instead of stalling the click dispatch that follows it.
CLICK_TARGET_PROBE_TIMEOUT_SECONDS = 2.0

# Card t_e12aa556 (review round 3, defect ①): every ADDITIONAL observation call
# of one re-aim (the fresh bounds read, the hover dispatch) is capped too, so a
# hung renderer cannot hold the original click behind observation alone. Expiry
# reuses the existing fail-open tokens (``bounds_error``/``dispatch_error`` keep
# the press at the original point). These two calls ride the vendor/injected
# channel without owning their command dict: a registration cancelled mid-wait
# stays reclaimed by the late reply or connection teardown instead of the
# surgical cleanup the probe evaluate gets — bounded either way, and the probe
# accumulation contract (zero residue across repeated misses) is unaffected.
CLICK_TARGET_REAIM_BUDGET_SECONDS = 2.0

# Card t_e12aa556 (review round 3, defect ②): per-field caller-side cap for the
# passive pre-click value attestation. The vendor response wait can reach ~60s
# per command, so two serial field reads without a cap could hold the click for
# minutes while a field evaluation stalls. Expiry demotes the field to
# ``result=error`` (never ``cleared``) and the click still dispatches.
PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS = 2.0

# Delay between the click dispatch and the post-click snapshot. Small enough to
# stay far inside the owner's response window, large enough for an SPA to have
# rendered whatever the press triggered (error text, dialog, overlay).
POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS = 1.5
POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS = 2000

# Caller-side cap for the WHOLE snapshot observation — delay included
# (review round 1 item 1): pydoll bounds one CDP evaluate call, but the
# vendor-side response wait can reach ~60s and the owner window is armed
# before the click, so the evidence must never outrun its own budget.
# Exceeding the cap demotes to the ``unavailable reason=timeout`` marker
# instead of holding the submission return hostage; sized as the delay
# above plus a margin, inside the ~2-3s total the review asked for.
POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS = 2.5

# Element-scoped probe: pydoll binds ``this`` to the submit button. A hit is the
# button itself or one of its descendants (an overlay child of the button is the
# allowed-overlay whitelist); anything else is a blocker worth one marker field.
# The harness v9 run proved exactly this identity test before its successful
# wire-reaching dispatch (elementFromPoint_pre_click, isSubmit/isDescendant).
CLICK_TARGET_PROBE_SCRIPT = """function(x, y) {
  const hit = document.elementFromPoint(x, y);
  if (!hit) return {status: 'empty'};
  if (hit === this || (typeof this.contains === 'function' && this.contains(hit))) {
    return {status: 'hit'};
  }
  let tag = null;
  let id = null;
  if (hit.nodeType === 1) {
    tag = String(hit.tagName || '').toLowerCase();
    id = typeof hit.id === 'string' ? hit.id : null;
  }
  return {status: 'blocked', tag: tag, id: id};
}"""

# Post-click state snapshot: structural booleans plus the active element tag
# only. The error/dialog/overlay selectors are documented heuristics (see
# docs/OBSERVABILITY_MARKERS.md), not verified site-markup contracts: they
# reuse selector families this codebase already trusts (the active tabpanel
# boundary from the value attestation, ``.layerWrap`` dialogs from the public
# notice dismissal, the loading/spinner class family from the harness probe).
POST_CLICK_DOM_SNAPSHOT_SCRIPT = """(() => {
  const visible = e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.display !== 'none'
      && s.visibility !== 'hidden';
  };
  const any_visible = selector => [...document.querySelectorAll(selector)].some(visible);
  const panels = [...document.querySelectorAll('.tabPage.active[role=tabpanel]')]
    .filter(visible);
  const password_selector = "input#password[name='password'][type='password']";
  const form_present = panels.length >= 1 && panels.some(panel =>
    [...panel.querySelectorAll(password_selector)].some(visible));
  const error_text_present = any_visible(
    '[role="alert"],[aria-live="assertive"],[class*="error" i]');
  const dialog_present = any_visible('[role="dialog"],dialog[open],.layerWrap');
  const overlay_present = document.querySelectorAll(
    '[class*="loading" i],[class*="spinner" i],[class*="dimmed" i],'
    + '[class*="overlay" i]').length > 0;
  const active = document.activeElement;
  return {
    form_present: form_present,
    error_text_present: error_text_present,
    dialog_present: dialog_present,
    overlay_present: overlay_present,
    active_element_tag: active ? String(active.tagName || '').toLowerCase() : null,
  };
})()"""

_SNAPSHOT_FLAG_KEYS = (
    "form_present",
    "error_text_present",
    "dialog_present",
    "overlay_present",
)
_LOG_TOKEN_RE = re.compile(r"[a-z0-9_-]{1,40}")


def _unwrap_script_value(result: object) -> object:
    """Read the returned value out of either pydoll response shell shape."""

    outer = result.get("result") if isinstance(result, Mapping) else None
    inner = outer.get("result", outer) if isinstance(outer, Mapping) else None
    if not isinstance(inner, Mapping):
        return None
    return inner.get("value")


def sanitize_log_token(value: object) -> str:
    """Map one DOM-derived string onto a closed, non-sensitive log token."""

    if not isinstance(value, str):
        return "none"
    token = value.strip().lower()
    if not token or not _LOG_TOKEN_RE.fullmatch(token):
        return "other"
    return token


def parse_click_target_probe(result: object) -> tuple[str, str, str] | None:
    """Parse one click-target probe; ``None`` means the probe was unreadable.

    The triple is ``(status, blocker_tag, blocker_id)`` with sanitized tokens:
    ``("hit", "-", "-")`` when the aimed point belongs to the button, or
    ``("blocked"|"empty", tag, id)`` naming what stood in front of it.
    """

    value = _unwrap_script_value(result)
    if not isinstance(value, Mapping):
        return None
    status = value.get("status")
    if status == "hit":
        return ("hit", "-", "-")
    if status == "empty":
        return ("empty", "none", "none")
    if status == "blocked":
        return (
            "blocked",
            sanitize_log_token(value.get("tag")),
            sanitize_log_token(value.get("id")),
        )
    return None


def parse_post_click_dom_snapshot(result: object) -> dict[str, object] | None:
    """Parse one post-click snapshot; ``None`` means the payload was unreadable.

    All four state flags must arrive as real booleans and the active element
    tag as a string or null; anything else is drift and reads as unreadable
    rather than guessing a false flag.
    """

    value = _unwrap_script_value(result)
    if not isinstance(value, Mapping):
        return None
    parsed: dict[str, object] = {}
    for key in _SNAPSHOT_FLAG_KEYS:
        flag = value.get(key)
        if not isinstance(flag, bool):
            return None
        parsed[key] = flag
    active_tag = value.get("active_element_tag")
    if active_tag is not None and not isinstance(active_tag, str):
        return None
    parsed["active_element_tag"] = "none" if active_tag is None else sanitize_log_token(active_tag)
    return parsed
