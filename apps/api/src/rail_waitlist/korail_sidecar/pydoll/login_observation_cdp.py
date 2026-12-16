"""Cancellation boundary for raw CDP commands owned by login observation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")

# Card t_e12aa556 (review round R1): the vendor reconnects lazily inside
# ``execute_command`` and tears the old socket down with
# ``suppress(asyncio.CancelledError, Exception)`` around its receive task and
# socket close (pydoll connection_handler). A cancellation delivered there is
# absorbed, and CPython's ``asyncio.timeout`` converts only one that
# propagates out of its body (timeouts ``__aexit__``) — so a deadline riding
# the bare form is silently void exactly while the connection is unhealthy
# mid-call. Budget-mode calls therefore run as their own task and the caller
# stops waiting at the budget no matter what happens to that task; the
# graces re-request cancellation of the detached straggler in case the first
# request was absorbed. Every vendor await point past the teardown window
# delivers, so the retries are bounded on purpose.
_RECANCEL_GRACE_SECONDS = (0.005, 0.02, 0.05)


def _remove_own_registration(handler: Any, owned_command: dict[str, object]) -> None:
    """Drop exactly this command's pending registration, if one exists.

    The vendor cleans up its own timeout and connection-close paths, but not
    caller cancellation. Never clear the shared registry: other consumers can
    have commands on this route. In particular, cancellation during ws.send
    has not yet propagated into the response future.
    """
    command_id = owned_command.get("id")
    if handler is not None and type(command_id) is int:
        manager = handler._command_manager
        pending = manager._pending_commands.get(command_id)
        manager.remove_pending_command(command_id)
        if pending is not None:
            pending.cancel()


def _route_reports_unhealthy(handler: Any) -> bool:
    """True when the resolved route says the connection is not OPEN.

    The vendor checks the same predicate lazily inside ``execute_command``,
    after the reconnect suppression window has opened; asking it before the
    issue turns the common dead-socket case into a bounded skip instead of a
    race with an absorbable cancellation. Unknown route shapes fail OPEN —
    fixtures and wrappers without ``_is_connection_healthy`` behave exactly
    like the pre-gate boundary.
    """
    health = getattr(handler, "_is_connection_healthy", None)
    if not callable(health):
        return False
    try:
        return not health()
    except Exception:  # noqa: BLE001 -- an unreadable route never blocks a command.
        return False


def _release_detached(task: asyncio.Task[Any], cleanup: Callable[[], None] | None) -> None:
    """Let a straggler go without ever waiting for it again.

    Requests cancellation — retried on the graces above in case the vendor's
    suppression window absorbed the request — removes this command's own
    registration now and once more when the task finally ends (the id may
    have been assigned only after the deadline fired), and consumes any late
    exception so an unawaited straggler cannot resurface as a warning.
    """
    task.cancel()
    if cleanup is not None:
        cleanup()
    loop = asyncio.get_running_loop()

    def recancel() -> None:
        if not task.done():
            task.cancel()

    for grace in _RECANCEL_GRACE_SECONDS:
        loop.call_later(grace, recancel)

    def reap(final: asyncio.Task[Any]) -> None:
        if not final.cancelled():
            final.exception()  # consume: nobody awaits the straggler again.
        if cleanup is not None:
            cleanup()

    task.add_done_callback(reap)


async def _await_with_caller_deadline(
    awaitable: Awaitable[T],
    budget_seconds: float,
    *,
    cleanup: Callable[[], None] | None = None,
) -> T:
    """Enforce a budget on the CALLER side, not inside the callee.

    A finished task propagates its result or exception untouched; expiry
    releases the straggler through ``_release_detached`` and raises
    ``TimeoutError``; an external cancellation detaches the same way and
    propagates. The vendor's teardown suppression can no longer void the cap
    because the cap never asks the vendor to honor a cancellation.
    """
    task = asyncio.ensure_future(awaitable)
    try:
        done, _ = await asyncio.wait({task}, timeout=budget_seconds)
    except asyncio.CancelledError:
        _release_detached(task, cleanup)
        raise
    if task in done:
        return task.result()
    _release_detached(task, cleanup)
    raise TimeoutError("login observation call exceeded its caller-side budget")


async def execute_observation_command(
    tab: Any, command: dict[str, object], *, budget_seconds: float | None = None
) -> object:
    # pydoll 2.23.1 assigns the ID in-place after resolving the handler. Capture
    # that exact route before the await, not the tab's default connection: the
    # same command uses a different manager on a routed session.
    owned_command = dict(command)
    owned_command.pop("id", None)
    resolve_routing = getattr(tab, "_resolve_routing", None)
    handler = resolve_routing()[0] if callable(resolve_routing) else None
    if budget_seconds is None:
        try:
            result: object = await tab._execute_command(owned_command)
        except asyncio.CancelledError:
            _remove_own_registration(handler, owned_command)
            raise
        return result
    if _route_reports_unhealthy(handler):
        # Unhealthy at dispatch: the vendor would reconnect inline behind its
        # suppression window. Skip the issue entirely and let the caller's
        # fail-open token record the loss — the budget is spent on nothing.
        raise TimeoutError("login observation route unhealthy at dispatch")
    return await _await_with_caller_deadline(
        tab._execute_command(owned_command),
        budget_seconds,
        cleanup=lambda: _remove_own_registration(handler, owned_command),
    )


async def await_with_caller_deadline(awaitable: Awaitable[T], budget_seconds: float) -> T:
    """Caller-side deadline for observation calls that own no raw command dict.

    Vendor-wrapper reads (fresh bounds, hover dispatch) reach the connection
    through pydoll internals where this boundary cannot track a command id,
    so they get the deadline half of the R1 guarantee: the caller returns or
    demotes at the budget even when the straggler's cancellation is absorbed.
    """
    return await _await_with_caller_deadline(awaitable, budget_seconds)
