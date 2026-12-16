"""Instrumentation-only login click and post-click DOM probes (card t_6af54778).

The deployed login failure signature (click dispatched, zero credential POSTs
inside the owner window) left one question open: did the press actually land on
the submit button, and what did the DOM look like seconds after it? The
harness experiment that DID reach the wire proved both with ``elementFromPoint``
before pressing and a booleans-only snapshot afterwards. This module owns those
two probes and their response parsing so the catalogued markers have one
source; the humanized input owner consumes the click-target probe and the
login driver consumes the post-click snapshot. Card t_a089ede3 (B3) added a
third probe — the failure-time modal reading that feeds the alpha/beta
discrimination documented in docs/OBSERVABILITY_MARKERS.md.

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
    "MODAL_DOM_PROBE_BUDGET_SECONDS",
    "MODAL_DOM_PROBE_SCRIPT",
    "MODAL_DOM_PROBE_TIMEOUT_MS",
    "POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS",
    "POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS",
    "POST_CLICK_DOM_SNAPSHOT_SCRIPT",
    "POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS",
    "PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS",
    "parse_click_target_probe",
    "parse_modal_dom_probe",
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


# --- card t_a089ede3 (B3): failure-time modal DOM observation ------------------
# 해부 보고서 §4.2/§9-1: a rejected submission left ``requests=[]`` +
# ``page_load_failed`` as its only trace — the guidance-modal rejection path and
# the wire-silent path were indistinguishable after the fact. This probe reads
# the modal-equivalent state at failure time: whether a visible node of the
# trusted guidance family appeared and which rejection code class its text
# carries. Booleans and closed tokens only — the modal text is scanned inside
# the page and never returned, so the marker joins the alpha/beta discrimination
# without carrying secrets. Fail-open like its siblings: an unreadable shape
# demotes to its own marker and never touches the provider verdict.

MODAL_DOM_PROBE_TIMEOUT_MS = 2000

# Caller-side cap mirroring the post-click snapshot discipline: the evaluate
# bound lives inside the cap, and expiry demotes to ``unavailable
# reason=timeout`` instead of holding the failure observation. No delay leg —
# the probe runs after the failure line, when the page is already static.
MODAL_DOM_PROBE_BUDGET_SECONDS = 2.5

# Closed vocabularies. The code tokens mirror the protection classifier family
# (browser_protection.py) but stay a separate closed set: the modal reading is
# evidence for the failure-path split, never a protection trigger, and does not
# replace that classification.
MODAL_FAMILY_TOKENS = frozenset({"guidance", "dialog", "none"})
MODAL_CODE_TOKENS = frozenset(
    {"none", "err_8003", "err_8002", "err_1405", "macro_err", "captcha", "netfunnel", "other"}
)

# Structural heuristic, same lineage as the post-click snapshot selectors: the
# guidance family (``.layerWrap.emer_pop``) is the trusted notice-modal layer
# this codebase already relies on, and the role-dialog selectors come from the
# search-notice contract. False positives/negatives are possible — read the
# marker together with the wire evidence lines, never alone. The bare numeric
# forms keep digit guards so prices and years never masquerade as codes.
MODAL_DOM_PROBE_SCRIPT = r"""(() => {
  const GUIDANCE_SELECTOR = '.layerWrap.emer_pop';
  const DIALOG_SELECTOR = '[role="dialog"], dialog[open], [aria-modal="true"]';
  // Fixed order, first match wins — the catalog pins this precedence.
  const CODE_PATTERNS = [
    ['err_8003', /code\s*:?\s*-?8003|(?<!\d)-?8003(?!\d)/i],
    ['err_8002', /code\s*:?\s*-?8002|(?<!\d)-?8002(?!\d)/i],
    ['err_1405', /code\s*:?\s*-?1405|(?<!\d)-?1405(?!\d)/i],
    ['macro_err', /macro_err/i],
    ['captcha', /captcha/i],
    ['netfunnel', /netfunnel/i]
  ];
  const visible = (node) => {
    if (!(node instanceof Element)) return false;
    const box = node.getBoundingClientRect();
    const style = window.getComputedStyle(node);
    return box.width > 0 && box.height > 0
      && style.display !== 'none'
      && style.visibility !== 'hidden';
  };
  const collect = (selector) => Array.from(document.querySelectorAll(selector)).filter(visible);
  const guidance = collect(GUIDANCE_SELECTOR);
  const dialogs = collect(DIALOG_SELECTOR);
  const roots = guidance.concat(dialogs);
  if (roots.length === 0) {
    return { modal_present: false, modal_family: 'none', code_class: 'none' };
  }
  // The scan stays inside the page: only closed tokens leave through the
  // return value, never the modal text itself.
  const text = roots.map((root) => root.textContent || '').join('\n');
  const classify = (source) => {
    for (const [token, pattern] of CODE_PATTERNS) {
      if (pattern.test(source)) return token;
    }
    if (/code\s*:?\s*-?\d{3,}/i.test(source)) return 'other';
    return 'none';
  };
  return {
    modal_present: true,
    modal_family: guidance.length > 0 ? 'guidance' : 'dialog',
    code_class: classify(text)
  };
})()"""

_MODAL_PROBE_KEYS = frozenset({"modal_present", "modal_family", "code_class"})


def parse_modal_dom_probe(result: object) -> dict[str, object] | None:
    """Strictly read the modal probe shell; ``None`` marks an unreadable shape.

    Drift discipline mirrors the post-click snapshot parser: exactly the three
    contract keys, ``modal_present`` a real boolean, both tokens inside their
    closed vocabularies, and an absent modal must not carry family or code
    evidence. Raw modal text never enters the marker — unexpected shapes are
    demoted instead of guessed at.
    """
    value = _unwrap_script_value(result)
    if not isinstance(value, dict) or frozenset(value) != _MODAL_PROBE_KEYS:
        return None
    present = value["modal_present"]
    family = value["modal_family"]
    code = value["code_class"]
    if type(present) is not bool:
        return None
    if not isinstance(family, str) or family not in MODAL_FAMILY_TOKENS:
        return None
    if not isinstance(code, str) or code not in MODAL_CODE_TOKENS:
        return None
    if present is False and (family != "none" or code != "none"):
        return None
    if present is True and family == "none":
        return None
    return {"modal_present": present, "modal_family": family, "code_class": code}
