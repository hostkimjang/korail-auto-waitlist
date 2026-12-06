"""Bounded idle-login budget for KORAIL cold-session recovery (Option B, t_b74b7077).

A cold adapter snapshot plus a stored ``not_checked`` status leaves the runtime
without any automatic entry point while demand is zero: ``not_checked`` is not
in ``RECOVERABLE_PROVIDER_AUTH_STATUSES`` and the demand gate is the only
admission. The 2026-12-06 redeploy stranded the account for about 21 minutes
(17:30:29 -> 17:57:32 KST) until a manual re-login, and the surveillance cron
only watches "authenticated + stale".

The store provides the two finite facts the policy amendment needs, both keyed
by the provider, the account row's stable identifier and the credential version:

- demand observation: a marker written whenever a tick observes live demand for
  one provider account connection, expiring 24h after the last observation. An
  account connection with no demand observed in the last 24h never qualifies.
- one budgeted submission per account connection: spent by every provider call
  whose remote submission is confirmed — the two verdicts (``authenticated`` /
  ``auth_required``) plus a submission whose response never came back
  (``provider_submission_failed``: the operator already received the form, so
  the one bounded attempt is gone even when the stored status folds to
  ``failed``). A cooldown deferral, a protection verdict (HTTP 423) and a
  pre-submission local failure consume nothing (design §6 option B,
  condition 3).

The row identifier never gets reused, so an unlink/relink generation starts
with fresh markers: the previous generation's demand cannot qualify the new
connection and its spend cannot block it. The version-only v1 keys mixed those
histories; the v2 namespace leaves the orphaned v1 keys to expire.

Fail-closed: a read error denies admission; a write error is logged and
swallowed (a lost observation only narrows eligibility). The Redis store also
remembers spends in-process, so a failed spend write cannot re-admit the same
account connection within the process even while Redis stays unreachable.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Protocol

from ..domain import Provider
from ..korail_sidecar.provider_cooldown import _RedisCommands
from .login_verification import ProviderLoginVerification, ProviderLoginVerificationOutcome

LOGGER = logging.getLogger(__name__)

# A demand observation stays valid for 24h after the last observed demand; the
# idle-login budget only qualifies a connection that had live demand recently
# (design §6 option B, condition 2: 24h 이내 수요 관찰 이력).
IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS = 86_400

# The spend key is per account connection. 30 days bounds an orphaned marker
# while keeping the per-connection cap meaningful: a repeat demand-less
# submission can only happen after the marker expires and demand is observed
# again within 24h.
IDLE_LOGIN_BUDGET_TTL_SECONDS = 2_592_000

# The budget is spent by every call whose remote submission is confirmed: the
# two provider verdicts plus a submission whose response never came back
# (``provider_submission_failed``). "failed" without that kind covers local
# failures before the submission, and "provider_blocked" is the 423 protection
# window (design §6 option B, condition 3: defer/423 미차감).
IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES: frozenset[ProviderLoginVerificationOutcome] = frozenset(
    {
        ProviderLoginVerificationOutcome.AUTHENTICATED,
        ProviderLoginVerificationOutcome.AUTH_REQUIRED,
    }
)


def idle_login_budget_consumes(verification: ProviderLoginVerification) -> bool:
    """Return whether a verification spends the demand-less idle-login budget."""

    if verification.outcome in IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES:
        return True
    return verification.failure_kind == "provider_submission_failed"


def _demand_key(provider: Provider, account_id: str, credential_version: int) -> str:
    return (
        f"rail-waitlist:korail:idle-login-demand-observation:v2"
        f":{provider.value}:{account_id}:{credential_version}"
    )


def _budget_key(provider: Provider, account_id: str, credential_version: int) -> str:
    return (
        f"rail-waitlist:korail:idle-login-budget:v2"
        f":{provider.value}:{account_id}:{credential_version}"
    )


class IdleLoginBudgetStore(Protocol):
    """Finite idle-login budget facts for one provider account connection."""

    async def record_demand_observed(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None: ...

    async def demand_observed_recently(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool: ...

    async def budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool: ...

    async def mark_budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None: ...


class MemoryIdleLoginBudgetStore:
    """Explicit test adapter; production runtime must supply the persistent Redis owner."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._demand_expires_at: dict[tuple[Provider, str, int], float] = {}
        self._spent: set[tuple[Provider, str, int]] = set()

    async def record_demand_observed(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        self._demand_expires_at[(provider, account_id, credential_version)] = (
            self._clock() + IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS
        )

    async def demand_observed_recently(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool:
        key = (provider, account_id, credential_version)
        expires_at = self._demand_expires_at.get(key)
        if expires_at is None:
            return False
        if self._clock() >= expires_at:
            self._demand_expires_at.pop(key, None)
            return False
        return True

    async def budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool:
        return (provider, account_id, credential_version) in self._spent

    async def mark_budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        self._spent.add((provider, account_id, credential_version))


class RedisIdleLoginBudgetStore:
    """Persistent budget owner sharing the app's Redis connection.

    The store never owns the connection (the app closes ``seat_status_redis``
    at shutdown), so there is no close method. Server-side TTL keeps the
    observation window exact without trusting the app clock. A spend is also
    remembered in-process before the write: a lost marker write cannot
    re-admit the same account connection within the process even while Redis
    stays unreachable (the cap survives the process lifetime; a restart
    re-opens it only if the marker write was lost as well).
    """

    def __init__(self, commands: _RedisCommands) -> None:
        self._commands = commands
        self._spent_in_process: set[str] = set()

    async def record_demand_observed(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "SET",
                    _demand_key(provider, account_id, credential_version),
                    "1",
                    "EX",
                    IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- a lost observation only narrows eligibility.
            LOGGER.warning(
                "Provider runtime idle login demand observation write failed provider=%s",
                provider.value,
            )

    async def demand_observed_recently(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool:
        try:
            exists = await asyncio.wait_for(
                self._commands.execute_command(
                    "EXISTS", _demand_key(provider, account_id, credential_version)
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- an unreadable observation denies admission.
            LOGGER.warning(
                "Provider runtime idle login demand observation read failed provider=%s",
                provider.value,
            )
            return False
        return exists == 1

    async def budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> bool:
        key = _budget_key(provider, account_id, credential_version)
        if key in self._spent_in_process:
            return True
        try:
            exists = await asyncio.wait_for(
                self._commands.execute_command("EXISTS", key),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- an unreadable budget denies admission.
            LOGGER.warning(
                "Provider runtime idle login budget read failed provider=%s",
                provider.value,
            )
            return True
        return exists == 1

    async def mark_budget_spent(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        key = _budget_key(provider, account_id, credential_version)
        # Remember the spend before the write so a lost marker write cannot
        # re-admit within this process even when Redis stays unreachable.
        self._spent_in_process.add(key)
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "SET",
                    key,
                    "1",
                    "EX",
                    IDLE_LOGIN_BUDGET_TTL_SECONDS,
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- the spend already happened; never fail the tick.
            LOGGER.warning(
                "Provider runtime idle login budget spend write failed provider=%s",
                provider.value,
            )
