"""Bounded idle-login budget for KORAIL cold-session recovery (Option B, t_b74b7077).

A cold adapter snapshot plus a stored ``not_checked`` status leaves the runtime
without any automatic entry point while demand is zero: ``not_checked`` is not
in ``RECOVERABLE_PROVIDER_AUTH_STATUSES`` and the demand gate is the only
admission. The 2026-12-06 redeploy stranded the account for about 21 minutes
(17:30:29 -> 17:57:32 KST) until a manual re-login, and the surveillance cron
only watches "authenticated + stale".

The store provides the finite facts the policy amendments need, both keyed
by the provider, the account row's stable identifier and the credential version:

- demand observation: a marker written whenever a tick observes live demand for
  one provider account connection, expiring 24h after the last observation.
  Since t_258a204a it is an operational marker only (the stagnation reading and
  redis inspection use it); it no longer gates the idle-login budget.
- one budgeted submission per account connection: claim durably before making
  the sidecar request. Only confirmed non-submission, an explicit protection
  verdict, or a cooldown deferral refunds it. A lost reply, cancellation, or a
  crash leaves the claim intact. An evidence-loss demotion releases the claim
  unconditionally (t_258a204a): the lost session ends the generation the claim
  was made for, so the next cold tick may rebuild with the one bounded login.

The row identifier never gets reused, so an unlink/relink generation starts
with fresh markers: the previous generation's demand cannot qualify the new
connection and its spend cannot block it. The version-only v1 keys mixed those
histories; the v2 namespace isolates them.

Fail-closed: unacknowledged claims never permit dispatch. An unavailable refund
can forfeit the option to retry, but it cannot permit an extra submission.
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

# A demand observation stays valid for 24h after the last observed demand. It
# used to gate the idle-login budget (design §6 option B, condition 2: 24h 이내
# 수요 관찰 이력); since t_258a204a it is an operational marker only.
IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS = 86_400

# A refund may remove only its own claim, never another runtime's spend.
_REFUND_CLAIM = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


def idle_login_budget_consumes(verification: ProviderLoginVerification) -> bool:
    """Keep the claim unless the result safely permits an idle retry."""
    if (
        verification.outcome is ProviderLoginVerificationOutcome.PROVIDER_BLOCKED
        or verification.failure_kind == "provider_cooldown"
    ):
        return False
    if verification.failure_kind == "provider_submission_failed":
        return True
    if verification.submission_state is not None:
        return verification.submission_state != "not_dispatched"
    # Legacy in-process verifiers can return a verdict without the wire metadata.
    return verification.outcome in {
        ProviderLoginVerificationOutcome.AUTHENTICATED,
        ProviderLoginVerificationOutcome.AUTH_REQUIRED,
    }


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

    async def reserve_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> bool: ...

    async def refund_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> None: ...

    async def release_budget(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None: ...


class MemoryIdleLoginBudgetStore:
    """Explicit test adapter; production runtime must supply the persistent Redis owner."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._demand_expires_at: dict[tuple[Provider, str, int], float] = {}
        self._spent: dict[tuple[Provider, str, int], str] = {}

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

    async def reserve_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> bool:
        key = (provider, account_id, credential_version)
        if key in self._spent:
            return False
        self._spent[key] = owner
        return True

    async def refund_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> None:
        key = (provider, account_id, credential_version)
        if self._spent.get(key) == owner:
            del self._spent[key]

    async def release_budget(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        # t_258a204a: evidence loss ends the session generation the claim was made
        # for; the release is unconditional, unlike the owner-matched refund.
        self._spent.pop((provider, account_id, credential_version), None)


class RedisIdleLoginBudgetStore:
    """Persistent budget owner sharing the app's Redis connection.

    The store never owns the connection (the app closes ``seat_status_redis`` at
    shutdown), so there is no close method. The observation uses Redis TTL; a
    claim does not expire until it is refunded, released after an evidence
    loss, or the credential version changes.
    """

    def __init__(self, commands: _RedisCommands) -> None:
        self._commands = commands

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
        return type(exists) is not int or exists != 0

    async def reserve_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> bool:
        try:
            result = await asyncio.wait_for(
                self._commands.execute_command(
                    "SET", _budget_key(provider, account_id, credential_version), owner, "NX"
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- an unacknowledged claim cannot dispatch.
            LOGGER.warning(
                "Provider runtime idle login budget claim failed provider=%s", provider.value
            )
            return False
        return result is True or result in ("OK", b"OK")

    async def refund_budget(
        self, provider: Provider, account_id: str, credential_version: int, owner: str
    ) -> None:
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "EVAL",
                    _REFUND_CLAIM,
                    1,
                    _budget_key(provider, account_id, credential_version),
                    owner,
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- a lost refund leaves the budget closed.
            LOGGER.warning(
                "Provider runtime idle login budget refund failed provider=%s", provider.value
            )

    async def release_budget(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> None:
        # t_258a204a: unconditional DEL — the evidence-loss demotion ends the
        # session generation the claim was made for, even if another owner wrote
        # the claim since (the claim belongs to this account connection either
        # way, and the next tick re-evaluates from the stored row).
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "DEL", _budget_key(provider, account_id, credential_version)
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- a lost release only delays the rebuild.
            LOGGER.warning(
                "Provider runtime idle login budget release failed provider=%s", provider.value
            )
