"""Bounded idle-login budget for KORAIL cold-session recovery (Option B, t_b74b7077).

A cold adapter snapshot plus a stored ``not_checked`` status leaves the runtime
without any automatic entry point while demand is zero: ``not_checked`` is not
in ``RECOVERABLE_PROVIDER_AUTH_STATUSES`` and the demand gate is the only
admission. The 2026-12-06 redeploy stranded the account for about 21 minutes
(17:30:29 -> 17:57:32 KST) until a manual re-login, and the surveillance cron
only watches "authenticated + stale".

The store provides the two finite facts the policy amendment needs:

- demand observation: a marker written whenever a tick observes live demand for
  a credential generation, expiring 24h after the last observation. An account
  with no demand observed in the last 24h (fully abandoned) never qualifies.
- one budgeted submission per credential version: spent only by an actual
  provider verdict (``authenticated`` / ``auth_required``). A cooldown
  deferral, a protection verdict (HTTP 423) and a local failure consume
  nothing (design §6 option B, condition 3).

Credential versions can be reused after an account unlink (the next generation
is 1 again), so the spend key carries a bounded TTL: an orphaned marker can
only narrow a future account's eligibility, never widen it, and never outlives
the TTL. Fail-closed: a read error denies admission; a write error is logged
and swallowed (a lost observation only narrows eligibility; a lost spend can
re-admit at the next tick but never double-submits within one tick).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Protocol

from ..domain import Provider
from ..korail_sidecar.provider_cooldown import _RedisCommands

LOGGER = logging.getLogger(__name__)

# A demand observation stays valid for 24h after the last observed demand; the
# idle-login budget only qualifies a generation that had live demand recently
# (design §6 option B, condition 2: 24h 이내 수요 관찰 이력).
IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS = 86_400

# The spend key is per credential version. 30 days bounds an orphaned marker
# (versions are reusable after unlink) while keeping the per-version cap
# meaningful: a repeat demand-less submission for one version can only happen
# after the marker expires and demand is observed again within 24h.
IDLE_LOGIN_BUDGET_TTL_SECONDS = 2_592_000

# Only an actual provider verdict spends the budget. "failed" covers local
# failures and the invalid-identifier verdict folded into it by _account_status
# (no verdict about the stored credential came back); "provider_blocked" is the
# 423 protection window (design §6 option B, condition 3: defer/423 미차감).
IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES = frozenset({"authenticated", "auth_required"})


def idle_login_budget_consumes(outcome: str | None) -> bool:
    """Return whether an outcome spends the demand-less idle-login budget."""

    return outcome is not None and outcome in IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES


def _demand_key(provider: Provider, credential_version: int) -> str:
    return (
        f"rail-waitlist:korail:idle-login-demand-observation:v1"
        f":{provider.value}:{credential_version}"
    )


def _budget_key(provider: Provider, credential_version: int) -> str:
    return f"rail-waitlist:korail:idle-login-budget:v1:{provider.value}:{credential_version}"


class IdleLoginBudgetStore(Protocol):
    """Finite idle-login budget facts for one provider credential generation."""

    async def record_demand_observed(self, provider: Provider, credential_version: int) -> None: ...

    async def demand_observed_recently(
        self, provider: Provider, credential_version: int
    ) -> bool: ...

    async def budget_spent(self, provider: Provider, credential_version: int) -> bool: ...

    async def mark_budget_spent(self, provider: Provider, credential_version: int) -> None: ...


class MemoryIdleLoginBudgetStore:
    """Explicit test adapter; production runtime must supply the persistent Redis owner."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._demand_expires_at: dict[tuple[Provider, int], float] = {}
        self._spent: set[tuple[Provider, int]] = set()

    async def record_demand_observed(self, provider: Provider, credential_version: int) -> None:
        self._demand_expires_at[(provider, credential_version)] = (
            self._clock() + IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS
        )

    async def demand_observed_recently(self, provider: Provider, credential_version: int) -> bool:
        key = (provider, credential_version)
        expires_at = self._demand_expires_at.get(key)
        if expires_at is None:
            return False
        if self._clock() >= expires_at:
            self._demand_expires_at.pop(key, None)
            return False
        return True

    async def budget_spent(self, provider: Provider, credential_version: int) -> bool:
        return (provider, credential_version) in self._spent

    async def mark_budget_spent(self, provider: Provider, credential_version: int) -> None:
        self._spent.add((provider, credential_version))


class RedisIdleLoginBudgetStore:
    """Persistent budget owner sharing the app's Redis connection.

    The store never owns the connection (the app closes ``seat_status_redis``
    at shutdown), so there is no close method. Server-side TTL keeps the
    observation window exact without trusting the app clock.
    """

    def __init__(self, commands: _RedisCommands) -> None:
        self._commands = commands

    async def record_demand_observed(self, provider: Provider, credential_version: int) -> None:
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "SET",
                    _demand_key(provider, credential_version),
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

    async def demand_observed_recently(self, provider: Provider, credential_version: int) -> bool:
        try:
            exists = await asyncio.wait_for(
                self._commands.execute_command("EXISTS", _demand_key(provider, credential_version)),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- an unreadable observation denies admission.
            LOGGER.warning(
                "Provider runtime idle login demand observation read failed provider=%s",
                provider.value,
            )
            return False
        return exists == 1

    async def budget_spent(self, provider: Provider, credential_version: int) -> bool:
        try:
            exists = await asyncio.wait_for(
                self._commands.execute_command("EXISTS", _budget_key(provider, credential_version)),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- an unreadable budget denies admission.
            LOGGER.warning(
                "Provider runtime idle login budget read failed provider=%s",
                provider.value,
            )
            return True
        return exists == 1

    async def mark_budget_spent(self, provider: Provider, credential_version: int) -> None:
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "SET",
                    _budget_key(provider, credential_version),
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
