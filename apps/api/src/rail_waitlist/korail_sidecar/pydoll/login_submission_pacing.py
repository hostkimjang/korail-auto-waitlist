"""Carry the caller's KORAIL login-submission pacing policy into the login driver.

The authentication actor knows *why* a login runs (background keepalive, explicit
verification, or a reservation); only the login driver knows *whether* credentials are
about to be submitted. A context-local scope joins the two without widening the
``ensure_authenticated(credential)`` session contract that other actors also implement.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class LoginSubmissionPacer(Protocol):
    async def check(self) -> None: ...

    async def admit_login_submission(self) -> None: ...

    async def record_login_submission(self) -> None: ...


class LoginSubmissionPurpose(StrEnum):
    """Closed reasons a credential submission may run."""

    # Startup prewarm and keepalive: deferrable, so the shared minimum interval applies.
    BACKGROUND = "background"
    # Required logins skip interval pacing, never the shared protection hold.
    REQUIRED = "required"


@dataclass(frozen=True)
class _PacingScope:
    pacer: LoginSubmissionPacer
    purpose: LoginSubmissionPurpose


_CURRENT_SCOPE: ContextVar[_PacingScope | None] = ContextVar(
    "korail_login_submission_pacing", default=None
)


@dataclass
class LoginSubmissionObservation:
    background_submission_started: bool = False
    submission_dispatched: bool = False


_OBSERVATION: ContextVar[LoginSubmissionObservation | None] = ContextVar(
    "korail_login_submission_observation", default=None
)


@contextmanager
def observe_login_submission() -> Iterator[LoginSubmissionObservation]:
    observation = LoginSubmissionObservation()
    token = _OBSERVATION.set(observation)
    try:
        yield observation
    finally:
        _OBSERVATION.reset(token)


@contextmanager
def login_submission_pacing(
    pacer: LoginSubmissionPacer | None,
    purpose: LoginSubmissionPurpose,
) -> Iterator[None]:
    """Bind one purpose for the enclosed login; an outer scope keeps precedence."""

    if pacer is None or _CURRENT_SCOPE.get() is not None:
        yield
        return
    token = _CURRENT_SCOPE.set(_PacingScope(pacer, purpose))
    try:
        yield
    finally:
        _CURRENT_SCOPE.reset(token)


def current_submission_purpose() -> str:
    """The closed flow token for evidence lines (card t_b439f1cc).

    Pure read of the scope this task already runs under: ``background`` marks
    the prewarm/keepalive route, ``required`` the explicit verify (or a
    reservation-driven login), and ``unknown`` means no pacing scope was bound.
    No verdict reads this; it only labels observations.
    """

    scope = _CURRENT_SCOPE.get()
    return scope.purpose.value if scope is not None else "unknown"


_SUBMISSION_GUARD: ContextVar[Callable[[], Awaitable[None]] | None] = ContextVar(
    "korail_login_submission_guard", default=None
)


@contextmanager
def guard_login_submission(guard: Callable[[], Awaitable[None]]) -> Iterator[None]:
    """Let a guard veto a new submission while the session check itself still runs."""

    token = _SUBMISSION_GUARD.set(guard)
    try:
        yield
    finally:
        _SUBMISSION_GUARD.reset(token)


async def _check_submission_guard() -> None:
    guard = _SUBMISSION_GUARD.get()
    if guard is not None:
        await guard()


async def admit_login_submission() -> None:
    """Raise ProviderCooldownDeferred before a login that must not submit now."""

    await _check_submission_guard()
    scope = _CURRENT_SCOPE.get()
    if scope is not None and scope.purpose is LoginSubmissionPurpose.BACKGROUND:
        await scope.pacer.admit_login_submission()


async def record_login_submission() -> None:
    # The form takes a while to fill. A seat query may be refused in the meantime.
    await _check_submission_guard()
    scope = _CURRENT_SCOPE.get()
    if scope is not None:
        # A concurrent search can publish a shared hold while the form is being
        # prepared. Stop before recording or dispatching, even for REQUIRED logins.
        await scope.pacer.check()
        await scope.pacer.record_login_submission()
        # The ledger write can await storage while a shared hold takes effect.
        # Keep the pacing timestamp, but never mark dispatch or click on deferral.
        await scope.pacer.check()


def note_login_dispatch() -> None:
    """Mark the click boundary; a click that raises can still have sent the form."""
    observation = _OBSERVATION.get()
    if observation is not None:
        observation.submission_dispatched = True


def note_observed_submission() -> None:
    """Record browser evidence, not a click or a cooldown timestamp."""
    scope = _CURRENT_SCOPE.get()
    observation = _OBSERVATION.get()
    if (
        observation is not None
        and scope is not None
        and scope.purpose is LoginSubmissionPurpose.BACKGROUND
    ):
        observation.background_submission_started = True
