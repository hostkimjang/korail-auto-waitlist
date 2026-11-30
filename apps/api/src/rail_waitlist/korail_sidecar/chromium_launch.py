from __future__ import annotations

import os

_OPS_DISABLE_SANDBOX_ENV = "KORAIL_BROWSER_DISABLE_SANDBOX"
_TEST_DISABLE_SANDBOX_ENV = "KORAIL_BROWSER_TEST_DISABLE_SANDBOX"


def isolated_test_chromium_arguments() -> tuple[str, ...]:
    """Return the explicit sandbox opt-in chosen by an operator or a browser-test runner.

    ``--no-sandbox`` makes headful Chrome show the "unsupported flag" information
    banner, and that banner is a viewport-delta signal a page script can observe
    (t_cc134dc3), so the default launch keeps Chrome's own sandbox enabled. The flag
    is added only for an exact ``true``: ``KORAIL_BROWSER_DISABLE_SANDBOX`` is the
    operator escape hatch for environments where the Chrome sandbox itself cannot
    start, and ``KORAIL_BROWSER_TEST_DISABLE_SANDBOX`` stays the isolated
    browser-test container override used by CI, e2e, and the test images. Any other
    value leaves the sandbox on. The function name stays pinned by the module
    boundary contract for the legacy browser lifecycle owners.
    """

    for name in (_OPS_DISABLE_SANDBOX_ENV, _TEST_DISABLE_SANDBOX_ENV):
        if os.environ.get(name, "").strip().lower() == "true":
            return ("--no-sandbox",)
    return ()
