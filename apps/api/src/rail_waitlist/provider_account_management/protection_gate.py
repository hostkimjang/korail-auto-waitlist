"""Read the revision-bound protection halt before watch creation or claim.

Durability contract (REPORT #270 item 1): a protection verdict reaches every
process through two commits. The session manager first commits the durable
pending fence (``protection_halt_pending_*``) for the judged revision, so
another process' create or claim closes BEFORE the halt pair itself commits;
the pair commit (``protection_halt_*``) then replaces the fence atomically
because the pair UPDATE clears the fence columns in the same statement. While
the pair commit fails or lags, the fence stays in the DB and the recovery tick
re-attempts it, so a lost write is never read as a normal not-halted account.
A fence expires on its own the moment a newer authentication write rotates the
row revision, and an explicit same-revision clear drops it with the pair.

The remaining window is fail-closed by design: between the verdict and the
fence commit only the observing API knows the halt (its in-memory pending
fallback closes its own create gate), and if the fence commit also fails the
retry loop keeps re-attempting both writes while the DB outage itself already
fails every gate read closed. Creation takes no account lock: its gate is an
admission read, not a guarantee at the watch commit, and a create whose read
beat the fence may still commit. Claim uses a locked account read, so the
fence and pair UPDATEs serialize with the claim transaction, and a claim that
slipped in before the fence became visible still cannot reserve: the adapter's
protection answer is the second line of defense. Neither path retroactively
cancels work already admitted.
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
    pending_credential_version: int | None = None,
    pending_revision_micros: int | None = None,
) -> bool:
    """Whether the halt pair or its durable pending fence still fences this revision.

    Both fences bind to exactly one row revision; once a newer authentication
    write rotates ``updated_at`` they expire on their own and never fence a
    re-authenticated generation.
    """

    return (
        active_protection_halt_version(
            credential_version=credential_version,
            updated_at=updated_at,
            halt_credential_version=halt_credential_version,
            halt_revision_micros=halt_revision_micros,
        )
        is not None
        or active_protection_halt_version(
            credential_version=credential_version,
            updated_at=updated_at,
            halt_credential_version=pending_credential_version,
            halt_revision_micros=pending_revision_micros,
        )
        is not None
    )


async def provider_protection_halted(
    session: AsyncSession,
    provider: Provider,
    *,
    pending_halts: PendingProtectionHalts | None = None,
) -> bool:
    """Check the durable pair, the durable pending fence, and this API's unconfirmed verdicts."""

    pending_at_start = pending_halts.get(provider) if pending_halts is not None else None

    row = (
        await session.execute(
            select(
                RailProviderAccount.credential_version,
                RailProviderAccount.updated_at,
                RailProviderAccount.protection_halt_credential_version,
                RailProviderAccount.protection_halt_revision_micros,
                RailProviderAccount.protection_halt_pending_credential_version,
                RailProviderAccount.protection_halt_pending_revision_micros,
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
        pending_credential_version=row.protection_halt_pending_credential_version,
        pending_revision_micros=row.protection_halt_pending_revision_micros,
    )
