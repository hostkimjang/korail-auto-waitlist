"""Current-document login diagnostics; never register scripts for future documents.

The opt-in probe is not read-only: it runs its existing page instrumentation
before collecting evidence. Its switch and timing are independent of the
retired document-start hook.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from ..runtime import boolean_setting

logger = logging.getLogger("rail_waitlist.korail_browser_adapter_service")

# Login diagnosis switch (card t_79b108be): evidence-only probes at the login
# checkpoints below. Off by default so production traffic never sees a probe.
LOGIN_DIAG_ENV: Final[str] = "KORAIL_BROWSER_LOGIN_DIAG"

# A probe is evidence, never a blocker: the CDP round trip is bounded so a wedged
# renderer cannot extend the login critical path.
STEALTH_PROBE_TIMEOUT_SECONDS: Final[float] = 2.0


def login_diag_enabled() -> bool:
    """Read the diagnosis switch at each capture point; exact true/false, off by default."""

    return boolean_setting(LOGIN_DIAG_ENV, False)


STACK_TRACE_STEALTH_SOURCE: Final[str] = """
(function () {
  if (window.__railwaitStealthInstalled) { return; }
  window.__railwaitStealthInstalled = true;
  window.__railwaitStealthCalls = 0;
  window.__railwaitStealthSamples = [];
  var current = Error.prepareStackTrace;
  function frameInfo(f) {
    var name = "";
    var isEval = false;
    try { name = f.getFileName() || ""; } catch (e) { name = ""; }
    try { isEval = !!f.isEval(); } catch (e) { isEval = false; }
    return { file: String(name).split("?")[0].split("#")[0].slice(0, 90), eval: isEval };
  }
  function strip(frames) {
    if (!Array.isArray(frames)) { return frames; }
    var out = [];
    for (var i = 0; i < frames.length; i += 1) {
      var f = frames[i];
      var name = "";
      var isEval = false;
      try { name = f.getFileName() || ""; } catch (e) { name = ""; }
      try { isEval = !!f.isEval(); } catch (e) { isEval = false; }
      if (name === "" || isEval || /^(debugger|pptr|devtools|node):/i.test(name)) { continue; }
      out.push(f);
    }
    return out;
  }
  function recordSample(frames, kept) {
    if (!window.__railwaitStealthDiag || window.__railwaitStealthSamples.length >= 3) { return; }
    var before = [];
    var after = [];
    for (var i = 0; i < frames.length && before.length < 5; i += 1) {
      before.push(frameInfo(frames[i]));
    }
    if (Array.isArray(kept)) {
      for (var j = 0; j < kept.length && after.length < 5; j += 1) {
        after.push(frameInfo(kept[j]));
      }
    }
    window.__railwaitStealthSamples.push({ before: before, after: after });
  }
  function wrap(fn) {
    if (typeof fn !== "function" || fn.__railwaitWrapped) { return fn; }
    var wrapped = function (err, frames) {
      window.__railwaitStealthCalls += 1;
      var kept = strip(frames);
      if (window.__railwaitStealthDiag) { recordSample(Array.isArray(frames) ? frames : [], kept); }
      return fn(err, kept);
    };
    wrapped.__railwaitWrapped = true;
    wrapped.__railwaitInner = fn;
    return wrapped;
  }
  window.__railwaitStealthOwnerTag = function () {
    var value;
    try { value = Error.prepareStackTrace; } catch (e) { return "read-error"; }
    var prefix = "";
    while (value && value.__railwaitWrapped) {
      prefix = "railwait>";
      value = value.__railwaitInner;
    }
    if (!value) { return prefix + "none"; }
    if (value.name) { return prefix + "fn:" + String(value.name).slice(0, 40); }
    var source = "";
    try {
      source = Function.prototype.toString.call(value);
    } catch (e) { return prefix + "opaque"; }
    return prefix + "src:" + String(source).replace(/\\s+/g, " ").slice(0, 90);
  };
  Object.defineProperty(Error, "prepareStackTrace", {
    configurable: true,
    enumerable: false,
    get: function () { return current; },
    set: function (value) { current = wrap(value); }
  });
  if (current) { Error.prepareStackTrace = current; }
})();
"""

# Appended to the stealth source in the probe: arm page-side sampling, then read
# back the state the injected wrapper maintains. Reading `Error.prepareStackTrace`
# is what answers the open production question — whether the vendor's own read
# back returns its function or our interposed wrapper.
STEALTH_PROBE_TAIL: Final[str] = """
(function () {
  window.__railwaitStealthDiag = true;
  var owner = "error";
  try {
    owner = window.__railwaitStealthOwnerTag ? window.__railwaitStealthOwnerTag() : "no-helper";
  } catch (e) { owner = "error"; }
  var descriptorKind = "value";
  try {
    descriptorKind = Object.getOwnPropertyDescriptor(Error, "prepareStackTrace").get
      ? "accessor" : "value";
  } catch (e) { descriptorKind = "error"; }
  var samples = [];
  try { samples = window.__railwaitStealthSamples || []; } catch (e) { samples = []; }
  return JSON.stringify({
    installed: !!window.__railwaitStealthInstalled,
    calls: window.__railwaitStealthCalls || 0,
    owner: owner,
    descriptorKind: descriptorKind,
    samples: samples
  });
})();
"""


def stack_stealth_probe_source() -> str:
    """Immediate-install the sanitizer (idempotent) and serialise its evidence state."""

    return STACK_TRACE_STEALTH_SOURCE + "\n" + STEALTH_PROBE_TAIL


def parse_stealth_probe_payload(response: object) -> Mapping[str, Any] | None:
    """Extract the probe's JSON evidence object or fail closed."""

    if not isinstance(response, Mapping):
        return None
    outer = response.get("result")
    if not isinstance(outer, Mapping):
        return None
    inner = outer.get("result")
    if not isinstance(inner, Mapping):
        return None
    value = inner.get("value")
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, Mapping) else None


async def capture_stack_stealth_evidence(
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    *,
    stage: str,
    event_logger: logging.Logger = logger,
    timeout_seconds: float = STEALTH_PROBE_TIMEOUT_SECONDS,
) -> None:
    """One diagnosis capture point: immediate-install, read back, log; never raises.

    The evaluate carries the same CDP empty-URL frame the sanitizer strips, which
    is exactly why this runs only with ``KORAIL_BROWSER_LOGIN_DIAG=true``. A switch
    typo still fails loud (``boolean_setting``); a failed or late probe degrades to
    ``probe=failed``/``payload=unavailable`` and leaves the login flow untouched.
    """

    if not login_diag_enabled():
        return
    try:
        async with asyncio.timeout(max(0.1, timeout_seconds)):
            response = await execute_command(
                {
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": stack_stealth_probe_source(),
                        "returnByValue": True,
                    },
                }
            )
    except Exception:  # noqa: BLE001 -- evidence must never change the login verdict.
        event_logger.info("KORAIL LOGIN DIAG stack-stealth stage=%s probe=failed", stage)
        return
    payload = parse_stealth_probe_payload(response)
    if payload is None:
        event_logger.info(
            "KORAIL LOGIN DIAG stack-stealth stage=%s probe=sent payload=unavailable", stage
        )
        return
    event_logger.info(
        "KORAIL LOGIN DIAG stack-stealth stage=%s %s",
        stage,
        json.dumps(dict(payload), ensure_ascii=False, sort_keys=True),
    )
