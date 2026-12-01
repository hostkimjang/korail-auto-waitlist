"""Keep CDP traces out of the stack strings vendor page scripts serialize.

Measured on isolated Chromium with a mock page (card t_58223c04): the pydoll login
path sends no ``Runtime.enable``/``Log.enable`` and the enabled Network/Debugger
domains alone never fire ``Error.prepareStackTrace``. The only out-of-band signal
that reaches a page-side fingerprinting trap (DynaPath keeps a persistent
``Error.prepareStackTrace`` and post-processes the result string) is that a
``Runtime.evaluate`` frame stays in the serialized stack as a frame with an empty
script URL (or ``isEval()`` true) whenever any error serializes while our
evaluate is on the stack. A human stack never contains such frames, so the vendor
script can mark the session as automated.

This module installs a Document-start script via
``Page.addScriptToEvaluateOnNewDocument`` that interposes every later assignment
to ``Error.prepareStackTrace`` (the vendor trap included) through an accessor and
drops only CDP-injected frames before delegating. Vendor behaviour is preserved:
the trap keeps running with the same call signature over the real frames.

Retrieval contract: the injected script lives exactly as long as the page target
it was added to. ``PydollChromiumLifecycle`` re-installs it on every tab it
commits (start and rotation) and best-effort removes it via
``Page.removeScriptToEvaluateOnNewDocument`` when a tab is retired; browser
process exit is the final collector.

Diagnosis mode (card t_79b108be): the deployed login still reported
``trigger=marker_code_8002``/``macro_err1`` even with the sanitizer shipped, and
the adapter log had no injection-success line at all (fail-open silence). With
``KORAIL_BROWSER_LOGIN_DIAG=true`` (off by default, exact true/false only) every
capture point evaluates the injected source itself first — an idempotent
immediate install that also protects documents already loaded when the Document-
start script was registered (pydoll attaches only to pages whose load completed,
so ``addScriptToEvaluateOnNewDocument`` alone never covers the current document) —
and then reports the installation flag, the trap-call counter, an owner tag for
the current ``Error.prepareStackTrace`` (including whether our wrapper is what
the vendor reads back) and up to three top-frame stack samples with the empty-
URL/isEval markers. All output is page-visible state only: no secret value ever
crosses this boundary. With the switch off, no probe command is sent and the
login path is byte-for-byte the pre-diagnosis behaviour.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final, Protocol

from ..runtime import boolean_setting

logger = logging.getLogger("rail_waitlist.korail_browser_adapter_service")

# Operator kill switch (card t_58223c04 review scope item 2): the sanitizer is on
# by default and one exact `KORAIL_BROWSER_CDP_STEALTH=false` disables it for every
# tab on the next adapter start. Disabling only reverts the session to the pre-fix
# fingerprint behaviour; no protection-response logic changes either way.
STACK_STEALTH_ENV: Final[str] = "KORAIL_BROWSER_CDP_STEALTH"

# Login diagnosis switch (card t_79b108be): evidence-only probes at the login
# checkpoints below. Off by default so production traffic never sees a probe.
LOGIN_DIAG_ENV: Final[str] = "KORAIL_BROWSER_LOGIN_DIAG"

# A probe is evidence, never a blocker: the CDP round trip is bounded so a wedged
# renderer cannot extend the login critical path.
STEALTH_PROBE_TIMEOUT_SECONDS: Final[float] = 2.0


def stack_stealth_enabled() -> bool:
    """Read the operator switch at install time; exact true/false only, on by default."""

    return boolean_setting(STACK_STEALTH_ENV, True)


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


class StealthCommandTab(Protocol):
    async def _execute_command(self, command: dict[str, object]) -> object: ...


def parse_stealth_identifier(response: object) -> str | None:
    """Extract the Page.addScriptToEvaluateOnNewDocument identifier or fail closed."""

    if not isinstance(response, Mapping):
        return None
    result = response.get("result")
    if not isinstance(result, Mapping):
        return None
    identifier = result.get("identifier")
    return identifier if isinstance(identifier, str) and identifier else None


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


async def install_stack_trace_stealth(
    tab: StealthCommandTab,
    *,
    event_logger: logging.Logger = logger,
) -> str | None:
    """Add the Document-start sanitizer; failure degrades stealth, never the session.

    Login must keep working without the sanitizer (the detection outcome then just
    reverts to the pre-fix behaviour), so any command failure is logged and yields
    ``None`` instead of raising. A disabled ``KORAIL_BROWSER_CDP_STEALTH`` switch is
    the deliberate, silent form of that same degradation. The success line exists
    because the deployed adapter log had no injection evidence at all (card
    t_79b108be): one short identifier-bearing line per committed tab, no secret.
    """

    if not stack_stealth_enabled():
        event_logger.info("KORAIL CDP stack stealth disabled by %s", STACK_STEALTH_ENV)
        return None
    try:
        response = await tab._execute_command(
            {
                "method": "Page.addScriptToEvaluateOnNewDocument",
                "params": {"source": STACK_TRACE_STEALTH_SOURCE},
            }
        )
    except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
        event_logger.warning("KORAIL CDP stack stealth installation failed")
        return None
    identifier = parse_stealth_identifier(response)
    if identifier is None:
        event_logger.warning("KORAIL CDP stack stealth installation was not acknowledged")
        return None
    event_logger.info("KORAIL CDP stack stealth installed identifier=%s", identifier)
    return identifier


async def remove_stack_trace_stealth(
    tab: StealthCommandTab,
    identifier: str,
    *,
    event_logger: logging.Logger = logger,
) -> None:
    """Best-effort removal used when a tab is retired before the browser exits."""

    try:
        await tab._execute_command(
            {
                "method": "Page.removeScriptToEvaluateOnNewDocument",
                "params": {"identifier": identifier},
            }
        )
    except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
        event_logger.warning("KORAIL CDP stack stealth removal failed")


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
