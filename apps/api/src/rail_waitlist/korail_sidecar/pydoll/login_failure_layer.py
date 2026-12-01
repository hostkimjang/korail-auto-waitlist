"""Classify one bounded login failure observation into a single operational layer.

The layer answers the operator question "is this our browser, our network, the page, or
KORAIL deciding?" from evidence the driver already holds. It changes no verdict: the same
protection, rate-limit, or unavailable error always propagates regardless of the layer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

type LoginFailureLayer = Literal[
    "page_load_failed", "network_failed", "browser_failed", "server_rejection"
]

# A dispatched credential POST that the browser never saw answered belongs to the
# transport layer, never to the page layer.
_DISPATCHED_WITHOUT_ANSWER_STATES = frozenset({"posted", "in_flight"})
_TRANSPORT_FAILURES = frozenset({"timeout", "network_error"})


def classify_login_failure_layer(
    *,
    browser_ready: bool,
    submission_state: str | None,
    submission_status: int | None,
    submission_failure: str | None,
    observed_err_codes: Sequence[str] = (),
    protection_trigger: str | None = None,
    navigation_transport_failed: bool = False,
) -> LoginFailureLayer:
    """Return the one layer with actual evidence, most specific first.

    A confirmed provider refusal stays a server rejection even if the tab dies during
    evidence collection. HTTP 200 alone does not prove a rejection. No observed POST
    or missing/ambiguous UI evidence does not prove a network outage either.
    """

    if (
        protection_trigger is not None
        or observed_err_codes
        or (submission_status is not None and submission_status >= 400)
    ):
        return "server_rejection"
    if not browser_ready:
        return "browser_failed"
    if (
        navigation_transport_failed
        or submission_failure in _TRANSPORT_FAILURES
        or submission_state in _DISPATCHED_WITHOUT_ANSWER_STATES
    ):
        return "network_failed"
    return "page_load_failed"


def pydoll_login_error_layer(error: Exception | None) -> LoginFailureLayer | None:
    """Inspect the backend exception type only; no exception text crosses into logs."""
    for _ in range(4):
        if error is None:
            break
        for cls in type(error).__mro__:
            if cls.__module__ != "pydoll.exceptions":
                continue
            if cls.__name__ in {"ConnectionException", "BrowserException"}:
                return "browser_failed"
            if cls.__name__ == "NavigationError":
                return "network_failed"
        cause = error.__cause__
        error = cause if isinstance(cause, Exception) and cause is not error else None
    return None
