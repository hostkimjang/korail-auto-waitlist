from __future__ import annotations

import os

_TEST_DISABLE_SANDBOX_ENV = "KORAIL_BROWSER_TEST_DISABLE_SANDBOX"
_DISABLE_SANDBOX_ENV = "KORAIL_BROWSER_DISABLE_SANDBOX"


def _sandbox_opt_in(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() == "true"


def isolated_test_chromium_arguments() -> tuple[str, ...]:
    """Return the explicit sandbox opt-in chosen by an operator or a browser-test runner.

    ``--no-sandbox`` is treated by KORAIL's -8002 macro rejection as an automation
    signal (2026-11-30 same-account A/B), so it is emitted only for an exact
    ``true`` in either ``KORAIL_BROWSER_DISABLE_SANDBOX`` (operator escape hatch)
    or ``KORAIL_BROWSER_TEST_DISABLE_SANDBOX`` (isolated browser-test image).
    """

    for name in (_DISABLE_SANDBOX_ENV, _TEST_DISABLE_SANDBOX_ENV):
        if _sandbox_opt_in(name):
            return ("--no-sandbox",)
    return ()


def chromium_sandbox_arguments() -> tuple[str, ...]:
    """Return the single sandbox gate used by every KORAIL-facing Chromium launch.

    KORAIL's -8002 macro rejection treats ``--no-sandbox`` as an automation
    signal (2026-11-30 same-account/headful A/B: the banner flag is rejected,
    the flagless launch logs in), so the sandbox stays enabled by default.
    Sandbox-incapable hosts opt in explicitly with KORAIL_BROWSER_DISABLE_SANDBOX,
    and the isolated browser-test image keeps its dedicated test opt-in; both
    opt-ins emit the flag at most once.
    """
    if _sandbox_opt_in(_DISABLE_SANDBOX_ENV) or _sandbox_opt_in(_TEST_DISABLE_SANDBOX_ENV):
        return ("--no-sandbox",)
    return ()
