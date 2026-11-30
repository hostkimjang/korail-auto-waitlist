"""Evidence-only page-state capture for page-layer login failures (card t_fe9a7c4b).

Deployed evidence (2026-12-01): prewarm-login aborted repeatedly with
``login_input_mismatch`` / ``failure_layer=page_load_failed`` exactly ~29s after
the login tab became ready, with no DynaPath marker and no credential POST. The
standing hypotheses — a ~30s self-reload of the login page, an SPA route-guard
re-render clearing the inputs, or a redirect loop — cannot be told apart from
the existing log lines because no page state is recorded at the failure moment.

This module is evidence, never policy:

* It runs only after a page-layer failure is already decided, so the login
  verdict and control flow are byte-for-byte identical with and without it.
* It sends only passive reads — one ``Runtime.evaluate`` of a closed probe and
  one ``Page.getNavigationHistory`` — and never enables the Page domain or
  registers an event listener. Live ``Page.frameNavigated`` tracking would need
  a listener lifetime starting before input; the historical navigation entries
  and the current document's own navigation timing answer the same question
  without extending any observer.
* No secret crosses the boundary: input state is reported as booleans and
  lengths (never values), URLs are reduced to scheme+host+path with
  query/fragment existence as booleans, and CDP transition/navigation-type
  strings pass a closed token validation. Raw exception text is never logged.
* Every failure degrades to a fixed ``capture_errors`` token; a wedged renderer
  cannot make the login path fail differently or hang past the probe budget.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Mapping
from typing import Final
from urllib.parse import urlsplit

# One bounded capture: the driver already runs inside a failing-login teardown,
# so each passive command gets its own short budget and the whole capture is
# additionally wrapped by the caller. Evidence never extends the failure path.
PAGE_FORENSICS_TIMEOUT_SECONDS: Final[float] = 2.0

# Closed page-state probe (Runtime.evaluate). Every field is read inside its
# own try so one poisoned accessor cannot blank the rest. No DOM text, input
# value, cookie, or storage content is ever returned.
PAGE_STATE_PROBE_SOURCE: Final[str] = """
(() => {
  const out = {};
  try { out.url = String(location.href); } catch (e) {}
  try { out.readyState = String(document.readyState); } catch (e) {}
  try {
    const entries = performance.getEntriesByType('navigation');
    if (entries.length > 0) {
      const entry = entries[0];
      out.navigationType = String(entry.type);
      out.redirectCount = Number(entry.redirectCount) || 0;
    }
  } catch (e) {}
  try { out.documentAgeMs = Math.round(performance.now()); } catch (e) {}
  try { out.visibility = String(document.visibilityState); } catch (e) {}
  return out;
})()
"""

# Element-scoped re-read of the input that failed attestation, run through the
# same vendor channel as the attestation itself (``Element.execute_script``,
# ``this`` bound to the handle). The split between handle state and a fresh
# selector query separates the two candidate resets: a full reload leaves the
# handle detached from a document whose navigation type says reload, while an
# SPA re-render keeps the context but swaps the element for an empty one.
# The password value itself never crosses the boundary — only its length.
# Card t_f7be51dd widens the probe with the *expected* value (same channel and
# argument form the value attestation already uses for both credential fields)
# so a mismatch reports expected-vs-actual lengths and a positional mismatch
# COUNT. The comparison runs in-page and only numbers return; the raw expected
# text goes out over a channel that already carried it, never into a log line.
INPUT_STATE_PROBE_SOURCE: Final[str] = """
function(selector, expected) {
  const out = {};
  const visible = (e) => {
    try {
      const r = e.getBoundingClientRect();
      const s = getComputedStyle(e);
      return r.width > 0 && r.height > 0 && s.display !== 'none'
        && s.visibility !== 'hidden';
    } catch (err) {
      return false;
    }
  };
  out.handleConnected = !!this.isConnected;
  let panels = [];
  try {
    const nodes = document.querySelectorAll('.tabPage.active[role=tabpanel]');
    panels = Array.from(nodes).filter(visible);
  } catch (err) {}
  out.panelCount = Math.min(panels.length, 9);
  let fresh = [];
  try {
    fresh = panels.length === 1
      ? Array.from(panels[0].querySelectorAll(selector)).filter(visible)
      : [];
  } catch (err) {}
  out.freshCount = Math.min(fresh.length, 9);
  try {
    out.globalFreshCount = Math.min(document.querySelectorAll(selector).length, 9);
  } catch (err) {}
  if (fresh.length === 1) {
    const target = fresh[0];
    const value = target.value == null ? '' : String(target.value);
    out.handleIsFreshInput = target === this;
    out.freshValueLength = Math.min(value.length, 256);
    out.freshEmpty = value.length === 0;
    out.freshDisabled = !!target.disabled;
    out.freshReadOnly = !!target.readOnly;
    if (typeof expected === 'string') {
      out.expectedLength = Math.min(expected.length, 256);
      if (value.length <= 256 && expected.length <= 256) {
        let mismatches = 0;
        const span = Math.max(value.length, expected.length);
        for (let i = 0; i < span; i += 1) {
          if (value[i] !== expected[i]) {
            mismatches += 1;
          }
        }
        out.mismatchPositions = mismatches;
      }
    }
  }
  return out;
}
"""

# Minimal closed re-read of ``document.visibilityState`` used around a tab
# activation attempt (card t_f1dcf1fe). Kept separate from the page probe so an
# activation observation can never widen into a full state capture: one field,
# one try, no DOM text.
VISIBILITY_PROBE_SOURCE: Final[str] = """
(() => {
  const out = {};
  try { out.visibility = String(document.visibilityState); } catch (e) {}
  return out;
})()
"""

_READY_STATES = frozenset({"loading", "interactive", "complete"})
_NAVIGATION_TYPES = frozenset(
    {"navigate", "reload", "back_forward", "back_forward_with_reload", "prerender"}
)
_VISIBILITY_STATES = frozenset({"visible", "hidden", "prerender"})
_HISTORY_SCAN_LIMIT = 20
_HISTORY_TYPES_REPORTED = 8
_MAX_URL_LENGTH = 4096
_MAX_PATH_LENGTH = 200


def _token(value: object) -> str | None:
    """Keep a closed lowercase-identifier token; anything else is evidence of drift."""

    if (
        isinstance(value, str)
        and 1 <= len(value) <= 32
        and value[0].isascii()
        and value[0].isalpha()
        and value[0].islower()
        and all(
            char.isascii() and (char.islower() or char.isdigit() or char == "_") for char in value
        )
    ):
        return value
    return None


def _count(value: object, limit: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0 or value > limit:
        return None
    return int(value)


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def sanitize_page_url(url: object) -> dict[str, object] | None:
    """Reduce a URL to scheme+host+path; query/fragment/userinfo existence only."""

    if not isinstance(url, str) or not 0 < len(url) <= _MAX_URL_LENGTH:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    host = parsed.hostname
    if not host:
        return None
    default_port = 80 if parsed.scheme == "http" else 443
    port = "" if parsed.port is None or parsed.port == default_port else f":{parsed.port}"
    return {
        "url": f"{parsed.scheme}://{host.lower()}{port}{parsed.path[:_MAX_PATH_LENGTH]}",
        "query_present": bool(parsed.query),
        "fragment_present": bool(parsed.fragment),
    }


def parse_page_probe(response: object) -> dict[str, object] | None:
    """Validate one ``Runtime.evaluate`` page-probe response or fail closed."""

    if not isinstance(response, Mapping):
        return None
    outer = response.get("result")
    inner = outer.get("result") if isinstance(outer, Mapping) else None
    value = inner.get("value") if isinstance(inner, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    parsed: dict[str, object] = {}
    url = sanitize_page_url(value.get("url"))
    if url is not None:
        parsed["url"] = url
    ready_state = value.get("readyState")
    if isinstance(ready_state, str) and ready_state in _READY_STATES:
        parsed["ready_state"] = ready_state
    navigation_type = _token(value.get("navigationType"))
    if navigation_type is not None and navigation_type in _NAVIGATION_TYPES:
        parsed["navigation_type"] = navigation_type
        parsed["document_reload_detected"] = navigation_type == "reload"
    age = _count(value.get("documentAgeMs"), 86_400_000)
    if age is not None:
        parsed["document_age_ms"] = age
    visibility = value.get("visibility")
    if isinstance(visibility, str) and visibility in _VISIBILITY_STATES:
        parsed["visibility"] = visibility
    redirects = _count(value.get("redirectCount"), 20)
    if redirects is not None:
        parsed["redirect_count"] = redirects
    return parsed


def parse_visibility_probe(response: object) -> str | None:
    """Validate one visibility re-read response; anything else is not a state.

    Fail-closed like every other parser here: an exception-shaped or drifted
    response yields ``None`` so the activation observation reports "no reading"
    rather than guessing a visibility transition. A CDP ``error`` response or an
    ``exceptionDetails`` marker makes the whole response unreadable even when a
    value rode along with it (card t_c49fbbe9): a state read that raced an
    exception is not trustworthy evidence of the live visibility.
    """

    if not isinstance(response, Mapping):
        return None
    if response.get("error") is not None or response.get("exceptionDetails") is not None:
        return None
    outer = response.get("result")
    if not isinstance(outer, Mapping) or outer.get("exceptionDetails") is not None:
        return None
    inner = outer.get("result", outer)
    value = inner.get("value") if isinstance(inner, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    visibility = value.get("visibility")
    if isinstance(visibility, str) and visibility in _VISIBILITY_STATES:
        return visibility
    return None


def parse_navigation_history(response: object) -> dict[str, object] | None:
    """Summarize historical tab navigations (the reload that already happened).

    ``Page.getNavigationHistory`` needs no Page-domain enablement and no
    listener, so it reports reloads that occurred before any observer existed —
    exactly the pre-submit frame moves this card is trying to catch.
    """

    if not isinstance(response, Mapping):
        return None
    result = response.get("result")
    if not isinstance(result, Mapping):
        return None
    entries = result.get("entries")
    if not isinstance(entries, list) or not entries:
        return None
    transitions: list[str] = []
    reload_count = 0
    for entry in entries[:_HISTORY_SCAN_LIMIT]:
        transition = entry.get("transition") if isinstance(entry, Mapping) else None
        token = _token(transition.get("type")) if isinstance(transition, Mapping) else None
        transitions.append(token if token is not None else "unknown")
        if token == "reload":
            reload_count += 1
    parsed: dict[str, object] = {
        "entry_count": min(len(entries), 10_000),
        "transition_types": transitions[-_HISTORY_TYPES_REPORTED:],
        "reload_entry_count": reload_count,
        "has_reload_entry": reload_count > 0,
    }
    current_index = result.get("currentIndex")
    if isinstance(current_index, int) and not isinstance(current_index, bool):
        if 0 <= current_index < len(entries):
            parsed["current_index"] = current_index
            current = entries[current_index]
            current_url = None
            if isinstance(current, Mapping):
                current_url = sanitize_page_url(current.get("url"))
            if current_url is not None:
                parsed["current_url"] = current_url
    return parsed


def parse_input_probe(result: object) -> dict[str, object] | None:
    """Validate the element-scoped input re-read; values stay as lengths/flags."""

    if not isinstance(result, Mapping):
        return None
    outer = result.get("result")
    inner = outer.get("result", outer) if isinstance(outer, Mapping) else None
    value = inner.get("value") if isinstance(inner, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    parsed: dict[str, object] = {}
    connected = _flag(value.get("handleConnected"))
    if connected is not None:
        parsed["handle_connected"] = connected
    for key, field in (
        ("panelCount", "panel_count"),
        ("freshCount", "fresh_count"),
        ("globalFreshCount", "global_fresh_count"),
        ("freshValueLength", "fresh_value_length"),
        # Card t_f7be51dd: lengths and a positional count, never characters.
        ("expectedLength", "expected_value_length"),
        ("mismatchPositions", "mismatch_position_count"),
    ):
        count = _count(value.get(key), 256)
        if count is not None:
            parsed[field] = count
    for key, field in (
        ("handleIsFreshInput", "handle_is_fresh_input"),
        ("freshEmpty", "fresh_empty"),
        ("freshDisabled", "fresh_disabled"),
        ("freshReadOnly", "fresh_read_only"),
    ):
        flag = _flag(value.get(key))
        if flag is not None:
            parsed[field] = flag
    return parsed


async def _run_bounded(
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    command: dict[str, object],
    timeout_seconds: float,
) -> tuple[object, bool]:
    """Send one passive command under its own budget; (response, transport_ok)."""

    try:
        async with asyncio.timeout(max(0.1, timeout_seconds)):
            return await execute_command(command), True
    except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
        return None, False


async def measure_page_visibility(
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    *,
    timeout_seconds: float = PAGE_FORENSICS_TIMEOUT_SECONDS,
) -> str | None:
    """One bounded visibility re-read around an activation attempt; never raises.

    Returns the validated ``document.visibilityState`` token, or ``None`` when
    the page could not be asked within the budget — the caller records the
    absence, and no login verdict depends on it.
    """

    response, transport_ok = await _run_bounded(
        execute_command,
        {
            "method": "Runtime.evaluate",
            "params": {
                "expression": VISIBILITY_PROBE_SOURCE,
                "returnByValue": True,
            },
        },
        timeout_seconds,
    )
    if not transport_ok:
        return None
    return parse_visibility_probe(response)


async def capture_login_page_forensics(
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    *,
    timeout_seconds: float = PAGE_FORENSICS_TIMEOUT_SECONDS,
) -> dict[str, object]:
    """Capture the current page state plus its navigation history; never raises.

    The returned payload is closed and secret-free: validated enums, counts,
    booleans, and sanitized URLs only. Unreadable sources become fixed tokens
    in ``capture_errors`` so the operator can tell "no reload evidence" from
    "the page could not be asked".
    """

    payload: dict[str, object] = {}
    errors: list[str] = []
    page_response, page_ok = await _run_bounded(
        execute_command,
        {
            "method": "Runtime.evaluate",
            "params": {
                "expression": PAGE_STATE_PROBE_SOURCE,
                "returnByValue": True,
            },
        },
        timeout_seconds,
    )
    page = parse_page_probe(page_response) if page_ok else None
    if page is not None and page:
        payload["page"] = page
    else:
        errors.append("page_probe_failed" if not page_ok else "page_probe_unreadable")
    history_response, history_ok = await _run_bounded(
        execute_command,
        {"method": "Page.getNavigationHistory"},
        timeout_seconds,
    )
    history = parse_navigation_history(history_response) if history_ok else None
    if history is not None:
        payload["navigation"] = history
    else:
        errors.append("nav_history_failed" if not history_ok else "nav_history_unreadable")
    if errors:
        payload["capture_errors"] = errors
    return payload


__all__ = [
    "INPUT_STATE_PROBE_SOURCE",
    "PAGE_FORENSICS_TIMEOUT_SECONDS",
    "PAGE_STATE_PROBE_SOURCE",
    "capture_login_page_forensics",
    "parse_input_probe",
    "parse_navigation_history",
    "parse_page_probe",
    "sanitize_page_url",
]
