"""Decide whether a watch needs background provider authentication."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..domain import Provider, ReservationPolicy, WatchStatus
from ..watch_management.models import Watch

LOGGER = logging.getLogger(__name__)

# Watches still eligible for automatic booking. An auth-stalled watch of any policy also
# counts: it is parked precisely because the session needs recovery, and verification is
# what returns it to the due selector. A notified-only watch never demands a keepalive by
# itself while it is healthy (WATCHING/SCHEDULED), so an idle notify-only deployment still
# reports zero demand and zero background credential-submission logins. Since t_47c29c90
# the KORAIL idle keepalive probe is separated from this demand: it re-verifies an
# already-live READY session of the current generation on its interval without submitting
# stored credentials, which keeps the evidence fresh without reopening automatic logins.
KEEPALIVE_DEMAND_WATCH_STATUSES: frozenset[WatchStatus] = frozenset(
    {
        WatchStatus.SCHEDULED,
        WatchStatus.WATCHING,
        WatchStatus.OFFICIAL_WAITLIST,
        WatchStatus.SEAT_FOUND,
        WatchStatus.COOLDOWN,
        WatchStatus.AUTH_REQUIRED,
    }
)


async def has_session_keepalive_demand(
    session_factory: async_sessionmaker[AsyncSession],
    provider: Provider,
) -> bool | None:
    """Return whether a watch on this provider still needs a usable provider session.

    That is an automatic-reservation watch in an active status, or any watch parked in
    ``AUTH_REQUIRED`` waiting for session recovery. ``None`` means the read failed. Skip
    background prewarm for this tick, without erasing retry state or changing admission
    for required operations.

    If the final eligible watch is cancelled or expires under a protection halt,
    retries stop even after backoff elapses. A rejected create (409) cannot restore
    demand. With no eligible watch, an operator can verify and save the account
    after the provider permits login again; only successful verification replaces
    the halted revision. Do not admit automatic logins without demand to reopen it.
    """

    try:
        async with session_factory() as session:
            watch_id = await session.scalar(
                select(Watch.id)
                .where(
                    Watch.provider == provider,
                    Watch.status.in_(KEEPALIVE_DEMAND_WATCH_STATUSES),
                    (Watch.reservation_policy == ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT)
                    | (Watch.status == WatchStatus.AUTH_REQUIRED),
                )
                .limit(1)
            )
            await session.rollback()
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- database details stay redacted.
        LOGGER.warning(
            "Provider runtime session keepalive demand check failed provider=%s",
            provider.value,
        )
        return None
    return watch_id is not None
