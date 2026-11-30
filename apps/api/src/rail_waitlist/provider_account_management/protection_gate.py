"""Read-only protection-halt gate shared by reservation create and submit paths.

A keepalive login that KORAIL answered with automation protection fences exactly one
account revision, persisted as the (protection_halt_credential_version,
protection_halt_revision_micros) pair. The process-local prewarm registry fence stops
only the process that observed the verdict, so the API create path and the worker
submission path must consult the account row - the one halt record both processes
share. Fail-closed contract: while the pair matches the row revision, no new watch may
be created and no reservation may be submitted; a verified login clears the pair (and
a newer authentication revision expires it), which releases both gates and resumes the
parked watches through the auth-recovery owner.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import Provider
from .models import RailProviderAccount, active_protection_halt_version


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


async def provider_protection_halted(session: AsyncSession, provider: Provider) -> bool:
    """Report whether the persisted protection halt blocks new reservations."""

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
    return protection_halt_is_active(
        credential_version=row.credential_version,
        updated_at=row.updated_at,
        halt_credential_version=row.protection_halt_credential_version,
        halt_revision_micros=row.protection_halt_revision_micros,
    )
