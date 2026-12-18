"""Bounded idle-login budget for KORAIL cold-session recovery (Option B, t_b74b7077).

A cold adapter snapshot plus a stored ``not_checked`` status leaves the runtime
without any automatic entry point while demand is zero: ``not_checked`` is not
in ``RECOVERABLE_PROVIDER_AUTH_STATUSES`` and the demand gate is the only
admission. The 2026-12-06 redeploy stranded the account for about 21 minutes
(17:30:29 -> 17:57:32 KST) until a manual re-login, and the surveillance cron
only watches "authenticated + stale".

Automatic login attempts share a rolling account-row limit across demand,
credential rotations, evidence losses and restarts. A separate, shorter lease
serializes managers. Neither a successful login nor an episode reset erases
charged attempts. The following legacy facts are also scoped by version:

- demand observation: a marker written whenever a tick observes live demand for
  one provider account connection, expiring 24h after the last observation.
  Since t_258a204a it is an operational marker only (the stagnation reading and
  redis inspection use it); it no longer gates the idle-login budget.
- one budgeted submission per account connection: claim durably before making
  the sidecar request. Only confirmed non-submission, an explicit protection
  verdict, or a cooldown deferral refunds it. A lost reply, cancellation, or a
  crash leaves the claim intact. Only a successful evidence-loss demotion can
  retire the previous episode's claim, never a concurrent replacement.
- verified owner (#1298 ②): the authenticated write that a budgeted attempt
  produced also records that attempt's claim id in the same database
  transaction. The demotion releases only that recorded claim, once. If Redis
  cannot answer, the record survives and the next demand-less tick re-evaluates
  it with admission closed. A replacement or an unknown submission is never
  the recorded owner, so its marker stays. Claims without a record keep the
  pre-demotion snapshot release.

The row identifier never gets reused, so an unlink/relink generation starts
with fresh markers: the previous generation's demand cannot qualify the new
connection and its spend cannot block it. The version-only v1 keys mixed those
histories; the v2 namespace isolates them.

Fail-closed: unacknowledged claims never permit dispatch. An unavailable refund
can forfeit the option to retry, but it cannot permit an extra submission.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..domain import Provider
from ..idempotency.models import IdempotencyRecord
from ..korail_sidecar.provider_cooldown import _RedisCommands
from .login_verification import ProviderLoginVerification, ProviderLoginVerificationOutcome

LOGGER = logging.getLogger(__name__)

# A demand observation stays valid for 24h after the last observed demand. It
# used to gate the idle-login budget (design §6 option B, condition 2: 24h 이내
# 수요 관찰 이력); since t_258a204a it is an operational marker only.
IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS = 86_400

AUTOMATIC_LOGIN_LIMIT = 3
AUTOMATIC_LOGIN_WINDOW_SECONDS = 86_400
_AUTOMATIC_LEASE_SECONDS = 300

# Use the server clock for all managers. Missing the reply costs a slot but never
# authorizes a second dispatch. The lease expires independently after a crash.
_RESERVE_AUTOMATIC = """
local window, limit, lease = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000000 + tonumber(clock[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window * 1000000)
if redis.call('EXISTS', KEYS[2]) == 1 or redis.call('ZSCORE', KEYS[1], ARGV[1]) then
    return 10
end
if redis.call('ZCARD', KEYS[1]) >= limit then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return math.max(1, math.ceil((tonumber(oldest[2]) - now) / 1000000 + window))
end
redis.call('ZADD', KEYS[1], now, ARGV[1])
redis.call('EXPIRE', KEYS[1], window + 1)
redis.call('SET', KEYS[2], ARGV[1], 'EX', lease)
return 0
"""

_FINISH_AUTOMATIC = """
if redis.call('GET', KEYS[2]) == ARGV[1] then
    if ARGV[2] == '1' then redis.call('ZREM', KEYS[1], ARGV[1]) end
    return redis.call('DEL', KEYS[2])
end
return 0
"""


def _automatic_keys(provider: Provider, account_id: str) -> tuple[str, str]:
    window = f"rail-waitlist:korail:automatic-login:v1:{{{provider.value}:{account_id}}}"
    return window, f"{window}:lease"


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
    """Finite automatic and idle-login budgets for a provider account."""

    async def reserve_automatic(
        self, provider: Provider, account_id: str, owner: str
    ) -> int | None:
        """Zero admits; positive seconds defer; None means unacknowledged."""
        ...

    async def finish_automatic(
        self, provider: Provider, account_id: str, owner: str, *, refund: bool
    ) -> None: ...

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

    async def budget_owner(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> str | None:
        """None means absent. Raise OSError if the owner cannot be determined."""
        ...


class MemoryIdleLoginBudgetStore:
    """Explicit test adapter; production runtime must supply the persistent Redis owner."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._demand_expires_at: dict[tuple[Provider, str, int], float] = {}
        self._spent: dict[tuple[Provider, str, int], str] = {}
        self._attempts: dict[tuple[Provider, str], dict[str, float]] = {}
        self._leases: dict[tuple[Provider, str], tuple[str, float]] = {}

    async def reserve_automatic(
        self, provider: Provider, account_id: str, owner: str
    ) -> int | None:
        key = (provider, account_id)
        now = self._clock()
        attempts = self._attempts.setdefault(key, {})
        for token, expiry in list(attempts.items()):
            if expiry <= now:
                del attempts[token]
        lease = self._leases.get(key)
        if (lease and lease[1] > now) or owner in attempts:
            return 10
        if len(attempts) >= AUTOMATIC_LOGIN_LIMIT:
            return math.ceil(min(attempts.values()) - now)
        attempts[owner] = now + AUTOMATIC_LOGIN_WINDOW_SECONDS
        self._leases[key] = (owner, now + _AUTOMATIC_LEASE_SECONDS)
        return 0

    async def finish_automatic(
        self, provider: Provider, account_id: str, owner: str, *, refund: bool
    ) -> None:
        key = (provider, account_id)
        lease = self._leases.get(key)
        if lease and lease[0] == owner and lease[1] > self._clock():
            if refund:
                self._attempts[key].pop(owner, None)
            del self._leases[key]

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

    async def budget_owner(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> str | None:
        return self._spent.get((provider, account_id, credential_version))


class RedisIdleLoginBudgetStore:
    """Persistent budget owner sharing the app's Redis connection.

    The store never owns the connection (the app closes ``seat_status_redis`` at
    shutdown), so there is no close method. The observation uses Redis TTL; a
    claim does not expire until it is refunded, released after an evidence
    loss, or the credential version changes.
    """

    def __init__(self, commands: _RedisCommands) -> None:
        self._commands = commands

    async def reserve_automatic(
        self, provider: Provider, account_id: str, owner: str
    ) -> int | None:
        try:
            delay = await asyncio.wait_for(
                self._commands.execute_command(
                    "EVAL",
                    _RESERVE_AUTOMATIC,
                    2,
                    *_automatic_keys(provider, account_id),
                    owner,
                    AUTOMATIC_LOGIN_WINDOW_SECONDS,
                    AUTOMATIC_LOGIN_LIMIT,
                    _AUTOMATIC_LEASE_SECONDS,
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- unknown admission is never permission to dispatch.
            return None
        if type(delay) is int and 0 <= delay <= AUTOMATIC_LOGIN_WINDOW_SECONDS:
            return delay
        return None

    async def finish_automatic(
        self, provider: Provider, account_id: str, owner: str, *, refund: bool
    ) -> None:
        try:
            await asyncio.wait_for(
                self._commands.execute_command(
                    "EVAL",
                    _FINISH_AUTOMATIC,
                    2,
                    *_automatic_keys(provider, account_id),
                    owner,
                    int(refund),
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001 -- retain the slot and let the lease expire.
            LOGGER.warning(
                "Provider runtime automatic login settlement failed provider=%s", provider.value
            )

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

    async def budget_owner(
        self, provider: Provider, account_id: str, credential_version: int
    ) -> str | None:
        try:
            owner = await asyncio.wait_for(
                self._commands.execute_command(
                    "GET", _budget_key(provider, account_id, credential_version)
                ),
                timeout=3,
            )
            if owner is None:
                return None
            if isinstance(owner, bytes):
                owner = owner.decode("ascii")
            if not isinstance(owner, str) or not owner or not owner.isascii():
                raise ValueError("invalid idle login owner")
            return owner
        except Exception:  # noqa: BLE001 -- do not confuse a failed read with a missing key.
            LOGGER.warning(
                "Provider runtime idle login budget owner read failed provider=%s", provider.value
            )
            raise OSError("idle login budget owner unavailable") from None


# #1298 ②: which budgeted attempt produced the stored login. The idempotency
# table already joins the caller's unit of work, so no schema change is needed.
_VERIFIED_OWNER_SCOPE = "korail-idle-login-verified-owner"
# Only a demotion winner that could not read the claim owner moves the record
# here. Re-evaluation never acts on a status that some other path rewrote.
_RELEASE_PENDING_SCOPE = "korail-idle-login-release-pending"


def _verified_owner_key(provider: Provider, account_id: str, credential_version: int) -> str:
    return f"{provider.value}:{account_id}:{credential_version}"


@dataclass(frozen=True)
class IdleLoginClaimSnapshot:
    """The claim owner and the verified success record, read before a demotion."""

    owner: str | None
    verified_owner: str | None


async def record_verified_idle_login_owner(
    session: AsyncSession,
    provider: Provider,
    account_id: str,
    credential_version: int,
    owner: str,
) -> None:
    """Join the caller's authenticated write; the caller commits or rolls back both."""

    # A new budgeted success means the previous claim was already released, so
    # older records of this account row (any version) are obsolete.
    await session.execute(
        delete(IdempotencyRecord).where(
            IdempotencyRecord.scope.in_((_VERIFIED_OWNER_SCOPE, _RELEASE_PENDING_SCOPE)),
            IdempotencyRecord.key.startswith(f"{provider.value}:{account_id}:", autoescape=True),
        )
    )
    key = _verified_owner_key(provider, account_id, credential_version)
    session.add(
        IdempotencyRecord(
            scope=_VERIFIED_OWNER_SCOPE,
            key=key,
            resource_id=owner,
            request_hash=hashlib.sha256(f"{key}\n{owner}".encode()).hexdigest(),
        )
    )


async def _read_owner_record(
    session_factory: async_sessionmaker[AsyncSession],
    scope: str,
    provider: Provider,
    account_id: str,
    credential_version: int,
) -> str | None:
    async with session_factory() as session:
        owner: str | None = await session.scalar(
            select(IdempotencyRecord.resource_id).where(
                IdempotencyRecord.scope == scope,
                IdempotencyRecord.key
                == _verified_owner_key(provider, account_id, credential_version),
            )
        )
        return owner


async def _consume_owner_record(
    session_factory: async_sessionmaker[AsyncSession],
    scope: str,
    provider: Provider,
    account_id: str,
    credential_version: int,
) -> str | None:
    """Only the manager whose delete returns the row may release the claim."""

    async with session_factory() as session:
        owner = await session.scalar(
            delete(IdempotencyRecord)
            .where(
                IdempotencyRecord.scope == scope,
                IdempotencyRecord.key
                == _verified_owner_key(provider, account_id, credential_version),
            )
            .returning(IdempotencyRecord.resource_id)
        )
        await session.commit()
        return owner


async def snapshot_idle_login_claim(
    session_factory: async_sessionmaker[AsyncSession],
    store: IdleLoginBudgetStore,
    provider: Provider,
    account_id: str,
    credential_version: int,
) -> IdleLoginClaimSnapshot:
    """Read before publishing not_checked; raises OSError if the owner is unreadable."""

    owner = await store.budget_owner(provider, account_id, credential_version)
    verified_owner = await _read_owner_record(
        session_factory, _VERIFIED_OWNER_SCOPE, provider, account_id, credential_version
    )
    return IdleLoginClaimSnapshot(owner=owner, verified_owner=verified_owner)


async def _refund_if_owner(
    store: IdleLoginBudgetStore,
    provider: Provider,
    account_id: str,
    credential_version: int,
    *,
    recorded: str | None,
    current: str | None,
) -> None:
    # The record is already spent: a lost refund keeps admission closed and is
    # never retried, so an uncertain marker cannot become a second login.
    if recorded is not None and recorded == current:
        await store.refund_budget(provider, account_id, credential_version, recorded)


async def release_idle_login_claim(
    session_factory: async_sessionmaker[AsyncSession],
    store: IdleLoginBudgetStore,
    provider: Provider,
    account_id: str,
    credential_version: int,
    snapshot: IdleLoginClaimSnapshot,
) -> None:
    """Called by the demotion winner: release only the verified attempt, at most once."""

    if snapshot.verified_owner is None:
        # Claims without a success record keep the pre-demotion snapshot release.
        if snapshot.owner is not None:
            await store.refund_budget(provider, account_id, credential_version, snapshot.owner)
        return
    recorded = await _consume_owner_record(
        session_factory, _VERIFIED_OWNER_SCOPE, provider, account_id, credential_version
    )
    await _refund_if_owner(
        store, provider, account_id, credential_version, recorded=recorded, current=snapshot.owner
    )


async def defer_idle_login_release(
    session_factory: async_sessionmaker[AsyncSession],
    provider: Provider,
    account_id: str,
    credential_version: int,
) -> None:
    """Called by the demotion winner whose owner read failed; the next tick settles it."""

    async with session_factory() as session:
        recorded = await session.scalar(
            delete(IdempotencyRecord)
            .where(
                IdempotencyRecord.scope == _VERIFIED_OWNER_SCOPE,
                IdempotencyRecord.key
                == _verified_owner_key(provider, account_id, credential_version),
            )
            .returning(IdempotencyRecord.resource_id)
        )
        if recorded is not None:
            key = _verified_owner_key(provider, account_id, credential_version)
            session.add(
                IdempotencyRecord(
                    scope=_RELEASE_PENDING_SCOPE,
                    key=key,
                    resource_id=recorded,
                    request_hash=hashlib.sha256(f"{key}\n{recorded}".encode()).hexdigest(),
                )
            )
        await session.commit()


async def resettle_idle_login_claim(
    session_factory: async_sessionmaker[AsyncSession],
    store: IdleLoginBudgetStore,
    provider: Provider,
    account_id: str,
    credential_version: int,
) -> bool:
    """Finish a deferred demotion release; False keeps demand-less admission closed."""

    if (
        await _read_owner_record(
            session_factory, _RELEASE_PENDING_SCOPE, provider, account_id, credential_version
        )
        is None
    ):
        return True
    try:
        current = await store.budget_owner(provider, account_id, credential_version)
    except OSError:
        return False
    recorded = await _consume_owner_record(
        session_factory, _RELEASE_PENDING_SCOPE, provider, account_id, credential_version
    )
    await _refund_if_owner(
        store, provider, account_id, credential_version, recorded=recorded, current=current
    )
    return True
