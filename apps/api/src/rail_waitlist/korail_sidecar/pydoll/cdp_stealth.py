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
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Final, Protocol

from ..runtime import boolean_setting

logger = logging.getLogger("rail_waitlist.korail_browser_adapter_service")

# Operator kill switch (card t_58223c04 review scope item 2): the sanitizer is on
# by default and one exact `KORAIL_BROWSER_CDP_STEALTH=false` disables it for every
# tab on the next adapter start. Disabling only reverts the session to the pre-fix
# fingerprint behaviour; no protection-response logic changes either way.
STACK_STEALTH_ENV: Final[str] = "KORAIL_BROWSER_CDP_STEALTH"


def stack_stealth_enabled() -> bool:
    """Read the operator switch at install time; exact true/false only, on by default."""

    return boolean_setting(STACK_STEALTH_ENV, True)


STACK_TRACE_STEALTH_SOURCE: Final[str] = """
(function () {
  if (window.__railwaitStealthInstalled) { return; }
  window.__railwaitStealthInstalled = true;
  var current = Error.prepareStackTrace;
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
  function wrap(fn) {
    if (typeof fn !== "function" || fn.__railwaitWrapped) { return fn; }
    var wrapped = function (err, frames) { return fn(err, strip(frames)); };
    wrapped.__railwaitWrapped = true;
    return wrapped;
  }
  Object.defineProperty(Error, "prepareStackTrace", {
    configurable: true,
    enumerable: false,
    get: function () { return current; },
    set: function (value) { current = wrap(value); }
  });
  if (current) { Error.prepareStackTrace = current; }
})();
"""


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


async def install_stack_trace_stealth(
    tab: StealthCommandTab,
    *,
    event_logger: logging.Logger = logger,
) -> str | None:
    """Add the Document-start sanitizer; failure degrades stealth, never the session.

    Login must keep working without the sanitizer (the detection outcome then just
    reverts to the pre-fix behaviour), so any command failure is logged and yields
    ``None`` instead of raising. A disabled ``KORAIL_BROWSER_CDP_STEALTH`` switch is
    the deliberate, silent form of that same degradation.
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
