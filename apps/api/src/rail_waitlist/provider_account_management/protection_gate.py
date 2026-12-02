"""Read the revision-bound protection halt before watch creation or claim.

The observing API also passes its pending verdicts to the create gate. Other
processes see the halt at the commit of the account row's halt pair, not at the
verdict; if the write fails, the session manager retries it on the next tick.

Creation does not lock the account: its gate is an admission read, not a guarantee
at the watch commit. A create whose read beat the halt can still commit. Claim
uses a locked account read, so the durable halt UPDATE serializes with the claim
transaction. Neither path cancels work already admitted.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import Provider
from .models import RailProviderAccount, active_protection_halt_version, auth_revision_micros

type PendingProtectionHalts = Mapping[Provider, tuple[Provider, int, int]]


def protection_halt_is_active(
    *,
    credential_version: int,
    updated_at: datetime,
    halt_credential_version: int | None,
    halt_revision_micros: int | None,
) -> bool:
    """Whether the persisted halt pair still fences this account revision."""

    return (
        active_protection_halt_version(
            credential_version=credential_version,
            updated_at=updated_at,
            halt_credential_version=halt_credential_version,
            halt_revision_micros=halt_revision_micros,
        )
        is not None
    )


async def provider_protection_halted(
    session: AsyncSession,
    provider: Provider,
    *,
    pending_halts: PendingProtectionHalts | None = None,
) -> bool:
    """Check the durable pair and (when provided) this API's unconfirmed verdicts."""

    pending_at_start = pending_halts.get(provider) if pending_halts is not None else None

    row = (
        await session.execute(
            select(
                RailProviderAccount.credential_version,
                RailProviderAccount.updated_at,
                RailProviderAccount.protection_halt_credential_version,
                RailProviderAccount.protection_halt_revision_micros,
            ).where(RailProviderAccount.provider == provider)
        )
    ).first()
    if row is None:
        return False
    if pending_halts is not None:
        revision = (provider, row.credential_version, auth_revision_micros(row.updated_at))
        # The SELECT may see the pre-commit row even if pending clears before it returns.
        if revision in (pending_at_start, pending_halts.get(provider)):
            return True
    return protection_halt_is_active(
        credential_version=row.credential_version,
        updated_at=row.updated_at,
        halt_credential_version=row.protection_halt_credential_version,
        halt_revision_micros=row.protection_halt_revision_micros,
    )
