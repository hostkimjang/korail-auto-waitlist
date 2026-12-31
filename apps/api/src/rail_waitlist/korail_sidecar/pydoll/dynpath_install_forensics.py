"""Evidence-only DynaPath wrapper and asset-load capture (card t_b439f1cc).

The deployed A/B (2026-12-01, d3210e6-clean) proved the login POST carries
``x-dynapath-deferred: missing`` even with stealth and diagnostics off, so the
open question is a fork: either dp.helper never installs in our session (the
loader/41P.js asset is never fetched or its install fails), or it installs and
the login request simply does not pass the decoration gate (t_51af8011, the
3-branch condition at offset 25607-25845). A human session on the same profile
authenticates, so the decoration works there.

This module answers that fork from the sidecar's own log, with two evidence
lines and no behavior change:

* ``KORAIL dynapath install probe`` — one ``Runtime.evaluate`` of a closed
  probe right after the login-page navigation: ``typeof window.dp``, whether
  ``XMLHttpRequest.prototype.open``/``send`` and ``window.fetch`` are native or
  wrapped (booleans and lengths only, never the raw ``toString`` text), and the
  dynapath-shaped key names the page exposes on ``window``. The same line also
  carries the t_d4c8a242 page-environment numbers: focus/visibility booleans,
  the rAF drain over a 2s window (count, mean, max gap) and four real 513ms
  timer intervals — the automation tells the 41P feed weights (t_0252daec) and
  the prewarm keeps implicating (t_b4602fc5). The environment measurement adds
  roughly 2.1s to the login navigation and is bounded by its own timeout; an
  unavailable reading is the explicit ``"env": null`` plus a token, never a
  login failure.
* ``KORAIL dynapath asset journal`` — a passive ``Network.requestWillBeSent``
  listener around the login navigations that records, in arrival order, only
  requests whose URL PATH contains ``dyna``. The query string is never stored
  (existence only as a boolean), so loader/41P fetch order is provable without
  carrying any token material into the log.

Both lines carry the login flow token from the pacing scope
(``background``/``required``/``unknown``) so the prewarm and the explicit
verify-login observations can be told apart. Nothing here gates a verdict:
every failure degrades to a fixed ``capture_errors`` token, and the journal's
listener setup/cleanup can never fail the login it is watching.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

from .login_site_fingerprint import SITE_ASSETS_PROBE, parse_site_fingerprint
from .login_submission_pacing import current_submission_purpose

logger = logging.getLogger(__name__)

# The probe is one bounded passive read; a wedged renderer must not extend the
# login path, and the whole capture is additionally wrapped by the caller.
DYNAPATH_PROBE_TIMEOUT_SECONDS: Final[float] = 2.0

# t_d4c8a242 budget for the page-environment probe. The JS resolves on the
# fourth 513ms timer fire (>=2052ms; the 2s rAF window runs concurrently and
# self-stops at 2000ms), a hidden tab clamps the chain to roughly 4s (1s per
# minute intensive throttling exceeds any sane budget and degrades to null),
# and CDP overhead -- one of the very hypotheses under measurement -- needs
# slack. The worst case is this budget added to the login navigation.
DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS: Final[float] = 8.0

# Closed token set for "which login flow is being observed", mirroring the
# pacing purpose contract. Anything outside is reported as ``unknown``.
FLOW_TOKENS: Final[frozenset[str]] = frozenset({"background", "required", "unknown"})

# The marker lets CDP-command fakes and call-log audits branch on this probe
# without reading the whole expression.
INSTALL_PROBE_MARKER: Final[str] = "/*railwait:dynapath-install-probe*/"

# Every field is read inside its own try so one poisoned accessor cannot blank
# the rest. Only booleans, numbers, typeof tokens and key NAMES cross the
# boundary — never a function source, a property value, or page text.
DYNAPATH_INSTALL_PROBE_SOURCE: Final[str] = (
    INSTALL_PROBE_MARKER
    + """
(() => {
  const out = {};
  try { out.dpType = typeof window.dp; } catch (e) {}
  try {
    const dp = window.dp;
    if (dp !== null && typeof dp === 'object') {
      out.dpSerialType = typeof dp.serial;
      out.dpSubmitType = typeof dp.submit;
    }
  } catch (e) {}
  try { out.dpSymbolType = typeof window[Symbol.for('dp')]; } catch (e) {}
  try { out.dpCnfType = typeof window.dpCnf; } catch (e) {}
  try { out.dponType = typeof window._dpon; } catch (e) {}
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl') || canvas.getContext('webgl2');
    if (gl) {
      out.webglPresent = true;
      const ext = gl.getExtension('WEBGL_debug_renderer_info');
      if (ext) {
        const renderer = gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
        if (typeof renderer === 'string' && renderer.length <= 128) {
          out.webglRenderer = renderer;
        }
      }
    } else {
      out.webglPresent = false;
    }
  } catch (e) {}
  const probe = (holder, name) => {
    let fn;
    try { fn = holder ? holder[name] : undefined; } catch (e) { return { present: false }; }
    if (typeof fn !== 'function') { return { present: false }; }
    const result = { present: true, argc: fn.length };
    try {
      const text = Function.prototype.toString.call(fn);
      result.length = text.length;
      result.native = text.indexOf('[native code]') >= 0;
    } catch (e) {
      result.toStringError = true;
    }
    return result;
  };
  try { out.xhrOpen = probe(XMLHttpRequest.prototype, 'open'); } catch (e) {}
  try { out.xhrSend = probe(XMLHttpRequest.prototype, 'send'); } catch (e) {}
  try { out.windowFetch = probe(window, 'fetch'); } catch (e) {}
  try {
    const keys = [];
    let truncated = false;
    for (const key of Object.getOwnPropertyNames(window)) {
      if (keys.length >= 24) { truncated = true; break; }
      if (key.length <= 64
          && (key.toLowerCase().includes('dyna') || key === 'dp'
              || key.toLowerCase().includes('41p'))) {
        keys.push(key);
      }
    }
    out.dynaKeys = keys;
    out.dynaKeysTruncated = truncated;
  } catch (e) {}
  try { out.siteAssets = """
    + SITE_ASSETS_PROBE
    + """; } catch (e) {}
  return out;
})()
"""
)

# The marker separates the environment evaluate from the install probe inside
# CDP-command fakes and call-log audits without reading the whole expression.
ENV_PROBE_MARKER: Final[str] = "/*railwait:dynapath-env-probe*/"

# t_d4c8a242: page-environment measurement in the exact form the 41P feed
# weights (t_0252daec): a 2s rAF drain window and a 513ms x 4 timer chain as
# the clamping indicator, plus focus/visibility booleans. The timer chain is
# the clock: the promise resolves on the fourth timer fire, the rAF loop
# self-stops at 2000ms, and every accessor is individually guarded, so no
# page state can hang the promise. Only booleans, counts and millisecond
# numbers cross the boundary -- never a value, string or cookie.
DYNAPATH_ENV_PROBE_SOURCE: Final[str] = (
    ENV_PROBE_MARKER
    + """
(() => new Promise((resolve) => {
  const out = {};
  try { out.hasFocus = document.hasFocus(); } catch (e) {}
  let visible = false;
  try { visible = document.visibilityState === 'visible'; } catch (e) {}
  out.visible = visible;
  let count = 0, sum = 0, maximum = 0, started = null, previous = null, frame;
  const tick = () => {
    const now = performance.now();
    if (started === null) started = now;
    if (now - started >= 2000) return;
    count += 1;
    if (previous !== null) {
      const gap = now - previous;
      sum += gap;
      if (gap > maximum) maximum = gap;
    }
    previous = now;
    frame = requestAnimationFrame(tick);
  };
  if (visible) frame = requestAnimationFrame(tick);
  const finish = () => {
    if (frame !== undefined) cancelAnimationFrame(frame);
    if (visible) out.rafCount = count;
    if (count > 1) { out.rafMeanMs = sum / (count - 1); out.rafMaxMs = maximum; }
    resolve(out);
  };
  const deltas = [];
  let previousFire = performance.now();
  const step = () => {
    const now = performance.now();
    deltas.push(now - previousFire);
    previousFire = now;
    if (deltas.length >= 4) { out.timerDeltasMs = deltas; finish(); }
    else setTimeout(step, 513);
  };
  setTimeout(step, 513);
}))()
"""
)


_TYPEOFS = frozenset(
    {"undefined", "object", "function", "string", "number", "bigint", "boolean", "symbol"}
)
_WRAPPER_FIELDS = (
    ("xhrOpen", "xhr_open"),
    ("xhrSend", "xhr_send"),
    ("windowFetch", "window_fetch"),
)
_MAX_TO_STRING_LENGTH = 200_000
_MAX_REPORTED_KEYS = 24
_MAX_RAF_COUNT = 1_000
_MAX_INTERVAL_MS = 20_000.0
_MAX_TIMER_SAMPLES = 4
_WINDOW_KEY_PATTERN = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]{0,63}")
_MAX_PATH_LENGTH = 200
_MAX_URL_LENGTH = 16384
_MAX_HOST_LENGTH = 253
# The journal is capped in entries, not in bytes; overflow is only ever an
# integer count plus a boolean, never a dropped URL.
MAX_JOURNAL_ENTRIES: Final[int] = 50

# CDP ResourceType values arrive CamelCase; the journal normalizes to a
# lowercase token and never carries an unknown token as free text.
_RESOURCE_TYPES = frozenset(
    {
        "document",
        "stylesheet",
        "image",
        "media",
        "font",
        "script",
        "texttrack",
        "xhr",
        "fetch",
        "prefetch",
        "eventsource",
        "websocket",
        "manifest",
        "signedexchange",
        "ping",
        "cspviolationreport",
        "preflight",
        "fedcm",
        "other",
    }
)


def _typeof_token(value: object) -> str | None:
    return value if isinstance(value, str) and value in _TYPEOFS else None


def _count(value: object, limit: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0 or value > limit:
        return None
    return int(value)


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _interval_ms(value: object) -> float | None:
    """Validate one duration in ms: finite, non-negative, capped, log-rounded."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0 or value > _MAX_INTERVAL_MS:
        return None
    return round(float(value), 2)


def _probe_value(response: object) -> Mapping[str, object] | None:
    """Unwrap one ``Runtime.evaluate`` response the way the other probes do."""

    if not isinstance(response, Mapping):
        return None
    outer = response.get("result")
    inner = outer.get("result", outer) if isinstance(outer, Mapping) else None
    value = inner.get("value") if isinstance(inner, Mapping) else None
    return value if isinstance(value, Mapping) else None


def _strict_by_value_mapping(response: object) -> Mapping[str, object] | None:
    """Unwrap one by-value evaluate response WITHOUT the legacy fallbacks.

    Review round 1 F2: the tolerant ``_probe_value`` unwrap exists for the
    install parser, which degrades to ``None`` on any unreadable shape. The
    site fingerprint instead labels ``None`` as "not measured", so a
    malformed envelope must fail closed here: require a nested RemoteObject
    explicitly declaring type "object" as well as the by-value mapping.
    """

    if not isinstance(response, Mapping):
        return None
    outer = response.get("result")
    if not isinstance(outer, Mapping) or "error" in response or "exceptionDetails" in outer:
        return None
    remote = outer.get("result")
    if not isinstance(remote, Mapping) or remote.get("type") != "object":
        return None
    value = remote.get("value")
    return value if isinstance(value, Mapping) else None


def _wrapper_evidence(value: object) -> dict[str, object] | None:
    """Validate one wrapper probe: booleans and lengths, never the source text."""

    if not isinstance(value, Mapping):
        return None
    present = _flag(value.get("present"))
    if present is None:
        return None
    parsed: dict[str, object] = {"present": present}
    if not present:
        return parsed
    argc = _count(value.get("argc"), 64)
    if argc is not None:
        parsed["arg_count"] = argc
    to_string_length = _count(value.get("length"), _MAX_TO_STRING_LENGTH)
    if to_string_length is not None:
        parsed["to_string_length"] = to_string_length
    native = _flag(value.get("native"))
    if native is not None:
        parsed["native"] = native
    if _flag(value.get("toStringError")) is True:
        parsed["to_string_error"] = True
    return parsed


def parse_install_probe(response: object) -> dict[str, object] | None:
    """Validate one install-probe evaluation response or fail closed."""

    value = _probe_value(response)
    if value is None:
        return None
    parsed: dict[str, object] = {}
    for source_key, field in (
        ("dpType", "dp_typeof"),
        ("dpSerialType", "dp_serial_typeof"),
        ("dpSubmitType", "dp_submit_typeof"),
        ("dpSymbolType", "dp_symbol_key_typeof"),
        ("dpCnfType", "dp_cnf_typeof"),
        ("dponType", "dpon_typeof"),
    ):
        token = _typeof_token(value.get(source_key))
        if token is not None:
            parsed[field] = token
    for source_key, field in _WRAPPER_FIELDS:
        wrapper = _wrapper_evidence(value.get(source_key))
        if wrapper is not None:
            parsed[field] = wrapper
    webgl_present = _flag(value.get("webglPresent"))
    if webgl_present is not None:
        parsed["webgl_present"] = webgl_present
    renderer = value.get("webglRenderer")
    if (
        isinstance(renderer, str)
        and 0 < len(renderer) <= 128
        and all(32 <= ord(char) <= 126 for char in renderer)
    ):
        parsed["webgl_renderer"] = renderer
    keys = value.get("dynaKeys")
    if isinstance(keys, list):
        clean = [
            key
            for key in keys
            if isinstance(key, str) and _WINDOW_KEY_PATTERN.fullmatch(key) is not None
        ][:_MAX_REPORTED_KEYS]
        parsed["dynapath_window_keys"] = clean
        if _flag(value.get("dynaKeysTruncated")) is True or len(keys) > len(clean):
            parsed["dynapath_keys_truncated"] = True
    return parsed


def parse_env_probe(response: object) -> dict[str, object] | None:
    """Validate one page-environment evaluation response or fail closed.

    Missing or malformed fields drop individually; an evaluation without a
    single usable number is ``None`` so the capture records the explicit
    ``env: null`` contract. rAF fields stay absent while the page is hidden
    (the probe only samples rAF when visible) -- ``visible`` separates
    "hidden" from the measurable "visible but starved" shape.
    """

    value = _probe_value(response)
    if value is None:
        return None
    parsed: dict[str, object] = {}
    has_focus = _flag(value.get("hasFocus"))
    if has_focus is not None:
        parsed["has_focus"] = has_focus
    visible = _flag(value.get("visible"))
    if visible is not None:
        parsed["visible"] = visible
    raf_count = _count(value.get("rafCount"), _MAX_RAF_COUNT)
    if raf_count is not None:
        parsed["raf_count"] = raf_count
    raf_mean = _interval_ms(value.get("rafMeanMs"))
    if raf_mean is not None:
        parsed["raf_mean_ms"] = raf_mean
    raf_max = _interval_ms(value.get("rafMaxMs"))
    if raf_max is not None:
        parsed["raf_max_ms"] = raf_max
    deltas = value.get("timerDeltasMs")
    if isinstance(deltas, list):
        clean = [ms for ms in (_interval_ms(delta) for delta in deltas) if ms is not None][
            :_MAX_TIMER_SAMPLES
        ]
        if clean:
            parsed["timer_deltas_ms"] = clean
    return parsed or None


def flow_token(value: object) -> str:
    """Validate a flow label against the closed set; anything else is unknown."""

    return value if isinstance(value, str) and value in FLOW_TOKENS else "unknown"


def _resource_type_token(resource_type: object) -> str:
    if isinstance(resource_type, str):
        token = resource_type.strip().lower()
        if token in _RESOURCE_TYPES:
            return token
    return "unknown"


def dynapath_asset_entry(
    url: object, resource_type: object, *, age_ms: int
) -> dict[str, object] | None:
    """Reduce one request URL to journal fields, or reject it.

    The filter is the card's: the URL PATH contains ``dyna`` (case-insensitive).
    Only https without credentials is considered, the stored path never carries
    the query, and query existence survives as a boolean — the same masking
    discipline the page forensics use for URLs.
    """

    if not isinstance(url, str) or not 0 < len(url) <= _MAX_URL_LENGTH:
        return None
    if any(ord(char) < 33 or ord(char) > 126 for char in url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
        return None
    host = parsed.hostname
    if not host or len(host) > _MAX_HOST_LENGTH:
        return None
    if "dyna" not in parsed.path.lower():
        return None
    return {
        "host": host.lower(),
        "path": parsed.path[:_MAX_PATH_LENGTH],
        "query_present": bool(parsed.query),
        "resource_type": _resource_type_token(resource_type),
        "age_ms": max(0, age_ms),
    }


class DynpathAssetJournal:
    """Collect ``dyna``-path requests in arrival order; closed and secret-free."""

    def __init__(self, *, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._started_at = monotonic()
        self._entries: list[dict[str, object]] = []
        self._matched = 0
        self._truncated = False
        self._setup_errors: list[str] = []

    def note_setup_error(self, token: str) -> None:
        self._setup_errors.append(token)

    def on_request_will_be_sent(self, event: object) -> None:
        """One passive ``Network.requestWillBeSent`` sink; never raises."""

        try:
            if not isinstance(event, Mapping):
                return
            params = event.get("params")
            if not isinstance(params, Mapping):
                return
            request = params.get("request")
            if not isinstance(request, Mapping):
                return
            age_ms = round((self._monotonic() - self._started_at) * 1000)
            entry = dynapath_asset_entry(request.get("url"), params.get("type"), age_ms=age_ms)
            if entry is None:
                return
            self._matched += 1
            if len(self._entries) >= MAX_JOURNAL_ENTRIES:
                self._truncated = True
                return
            entry["sequence"] = len(self._entries) + 1
            self._entries.append(entry)
        except Exception:  # noqa: BLE001 -- an observation sink never breaks the page.
            self._setup_errors.append("entry_capture_failed")

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "assets": [dict(entry) for entry in self._entries],
            "dyna_request_count": self._matched,
            "truncated": self._truncated,
        }
        if self._setup_errors:
            payload["capture_errors"] = list(self._setup_errors)
        return payload


class DynpathJournalTab(Protocol):
    @property
    def network_events_enabled(self) -> bool: ...

    async def enable_network_events(self) -> object: ...

    async def disable_network_events(self) -> object: ...

    async def on(
        self,
        event: object,
        callback: Callable[[dict[str, Any]], object],
    ) -> int: ...

    async def remove_callback(self, callback_id: int) -> object: ...


class DynpathJournalWarningLogger(Protocol):
    """Structural match for logging.Logger's two methods this observer calls."""

    def warning(self, msg: object, *args: object, **kwargs: object) -> None: ...

    def info(self, msg: object, *args: object, **kwargs: object) -> None: ...


def _journal_event() -> object:
    # Importing this module must not require Pydoll (same seam rule as the
    # submission observer): the event enum is resolved when a listener opens.
    from pydoll.protocol.network.events import NetworkEvent

    return NetworkEvent.REQUEST_WILL_BE_SENT


async def _best_effort(command: Awaitable[object]) -> bool:
    try:
        await command
        return True
    except Exception:  # noqa: BLE001 -- never expose browser error details.
        return False


@asynccontextmanager
async def observe_dynpath_assets(
    tab: DynpathJournalTab,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    event_logger: logging.Logger | DynpathJournalWarningLogger = logger,
    flow: str | None = None,
) -> AsyncIterator[DynpathAssetJournal]:
    """Watch ``dyna`` requests for the enclosed navigations; flush one log line.

    Setup and cleanup follow the submission observer's ownership pattern: the
    Network domain is enabled only when it was not already on, and the state is
    restored on every exit path. Unlike the submission observer this window can
    never fail the flow it observes — a setup or teardown error only appends a
    token to the journal payload.
    """

    journal = DynpathAssetJournal(monotonic=monotonic)
    flow_label = flow_token(flow if flow is not None else current_submission_purpose())
    callback_ids: list[int] = []
    network_events_owned = False
    try:
        try:
            if not tab.network_events_enabled:
                network_events_owned = True
                if not await _best_effort(tab.enable_network_events()):
                    network_events_owned = False
                    journal.note_setup_error("network_enable_failed")
            callback_ids.append(await tab.on(_journal_event(), journal.on_request_will_be_sent))
        except Exception:  # noqa: BLE001 -- evidence must never fail the login.
            journal.note_setup_error("observer_setup_failed")
        yield journal
    finally:
        cleanup_ok = True
        for callback_id in callback_ids:
            cleanup_ok = await _best_effort(tab.remove_callback(callback_id)) and cleanup_ok
        if network_events_owned:
            cleanup_ok = await _best_effort(tab.disable_network_events()) and cleanup_ok
        if not cleanup_ok:
            journal.note_setup_error("observer_cleanup_failed")
        event_logger.info(
            "KORAIL dynapath asset journal flow=%s payload=%s",
            flow_label,
            json.dumps(journal.payload(), sort_keys=True),
        )


async def capture_dynpath_install_forensics(
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    *,
    event_logger: logging.Logger,
    timeout_seconds: float = DYNAPATH_PROBE_TIMEOUT_SECONDS,
    env_timeout_seconds: float = DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS,
    flow: str | None = None,
    include_env: bool = True,
) -> dict[str, object]:
    """Evaluate the install and page-environment probes; log one line.

    The install probe keeps the t_b439f1cc synchronous passive read and its
    budget untouched. The t_d4c8a242 environment probe is a second evaluation
    (await-promise, ~2.1s on a responsive page, ~4s on a throttled tab) under
    its own budget; a wedged renderer therefore adds at most
    ``env_timeout_seconds`` to the login navigation and then degrades to the
    explicit ``"env": null`` plus a token. Each half failing leaves the other
    intact and nothing here ever raises or gates the login verdict.

    Returns the logged payload for callers that want to chain it into another
    observation; the login verdict never reads it.
    """

    flow_label = flow_token(flow if flow is not None else current_submission_purpose())
    payload: dict[str, object] = {}
    capture_errors: list[str] = []
    payload["site_fingerprint"] = None
    try:
        async with asyncio.timeout(max(0.1, timeout_seconds)):
            response = await execute_command(
                {
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": DYNAPATH_INSTALL_PROBE_SOURCE,
                        "returnByValue": True,
                    },
                }
            )
        parsed = parse_install_probe(response)
        # Site-fingerprint evidence labels ``None`` as "not measured", so its
        # envelope goes through the strict by-value validation above; the
        # legacy tolerant unwrap would let flattened shapes and contradicting
        # remote types masquerade as measured samples. The install parser
        # keeps its own tolerant unwrap untouched.
        value = _strict_by_value_mapping(response)
        if value is not None:
            payload["site_fingerprint"] = parse_site_fingerprint(value.get("siteAssets"))
    except Exception:  # noqa: BLE001 -- evidence never changes the login verdict.
        parsed = None
    if parsed:
        payload["install"] = parsed
    else:
        capture_errors.append("install_probe_unreadable")
    if not include_env:
        # The submit-time reading is the install state only; re-running the
        # ~2.1s environment chain right before the click would delay it.
        payload["env"] = None
    else:
        try:
            async with asyncio.timeout(max(0.1, env_timeout_seconds)):
                response = await execute_command(
                    {
                        "method": "Runtime.evaluate",
                        "params": {
                            "expression": DYNAPATH_ENV_PROBE_SOURCE,
                            "returnByValue": True,
                            "awaitPromise": True,
                        },
                    }
                )
            env = parse_env_probe(response)
        except Exception:  # noqa: BLE001 -- the measurement is null-safe by contract.
            env = None
        payload["env"] = env
        if env is None:
            capture_errors.append("env_probe_unreadable")
    if capture_errors:
        payload["capture_errors"] = capture_errors
    event_logger.info(
        "KORAIL dynapath install probe flow=%s payload=%s",
        flow_label,
        json.dumps(payload, sort_keys=True),
    )
    return payload


__all__ = [
    "DYNAPATH_ENV_PROBE_SOURCE",
    "DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS",
    "DYNAPATH_INSTALL_PROBE_SOURCE",
    "DYNAPATH_PROBE_TIMEOUT_SECONDS",
    "DynpathAssetJournal",
    "DynpathJournalTab",
    "ENV_PROBE_MARKER",
    "INSTALL_PROBE_MARKER",
    "MAX_JOURNAL_ENTRIES",
    "capture_dynpath_install_forensics",
    "dynapath_asset_entry",
    "flow_token",
    "observe_dynpath_assets",
    "parse_env_probe",
    "parse_install_probe",
]
