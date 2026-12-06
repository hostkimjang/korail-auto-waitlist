"""Unit contracts for the Option B (t_b74b7077) idle-login budget store.

The store is the finite fact source the demand-less admission reads: a 24h
demand-observation marker and a single spend per account connection. These
tests pin conservative spend decisions, the observation TTL, unlink/relink
isolation, atomic claim ownership, and fail-closed Redis errors.
"""

from __future__ import annotations

from rail_waitlist.domain import Provider
from rail_waitlist.provider_account_management.idle_login_budget import (
    IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
    MemoryIdleLoginBudgetStore,
    RedisIdleLoginBudgetStore,
    idle_login_budget_consumes,
)
from rail_waitlist.provider_login_verification import (
    ProviderLoginVerification,
    ProviderLoginVerificationOutcome,
)

ACCOUNT_ID = "0f9b4b26-0000-7000-8000-000000000009"


class _FakeRedisCommands:
    """Records execute_command calls and replays canned results or errors."""

    def __init__(self, results=(), errors=()) -> None:
        self.calls: list[tuple] = []
        self._results = list(results)
        self._errors = list(errors)

    async def execute_command(self, *args):
        self.calls.append(tuple(args))
        if self._errors:
            raise self._errors.pop(0)
        return self._results.pop(0) if self._results else None

    async def aclose(self) -> None:
        raise AssertionError("the app owns the borrowed client; the store must not close it")


async def test_confirmed_or_uncertain_submissions_spend_the_idle_login_budget() -> None:
    assert (
        idle_login_budget_consumes(
            ProviderLoginVerification(ProviderLoginVerificationOutcome.AUTHENTICATED)
        )
        is True
    )
    assert (
        idle_login_budget_consumes(
            ProviderLoginVerification(ProviderLoginVerificationOutcome.AUTH_REQUIRED)
        )
        is True
    )
    # Review fix ①: the operator already received the form, so even a response
    # failure spends the one bounded submission.
    assert (
        idle_login_budget_consumes(
            ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_submission_failed",
                retry_after_seconds=300,
            )
        )
        is True
    )
    # A cooldown deferral never produced a submission verdict, a 423 is the
    # protection window's own signal, an invalid identifier failed before the
    # submission and a local failure spent no credential attempt (design §6
    # option B, condition 3: defer/423 미차감).
    blocked = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.PROVIDER_BLOCKED,
        background_submission_blocked=True,
    )
    assert idle_login_budget_consumes(blocked) is False
    cooldown = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.FAILED,
        failure_kind="provider_cooldown",
        retry_after_seconds=300,
        cooldown_reason="provider_unavailable",
    )
    assert idle_login_budget_consumes(cooldown) is False
    invalid = ProviderLoginVerification(ProviderLoginVerificationOutcome.INVALID_IDENTIFIER)
    assert idle_login_budget_consumes(invalid) is False
    local_failure = ProviderLoginVerification(ProviderLoginVerificationOutcome.FAILED)
    assert idle_login_budget_consumes(local_failure) is False
    for state in ("dispatched", "unknown"):
        assert idle_login_budget_consumes(
            ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED, submission_state=state
            )
        )
    assert not idle_login_budget_consumes(
        ProviderLoginVerification(
            ProviderLoginVerificationOutcome.AUTH_REQUIRED, submission_state="not_dispatched"
        )
    )


async def test_memory_store_demand_observation_expires_and_is_account_scoped() -> None:
    now = [1_000_000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is True
    now[0] += IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS - 1
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is True
    now[0] += 2
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is False
    # A re-observation re-opens the window for that connection only: both the
    # credential version and the account row stay isolated scoping axes.
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 10) is False
    assert await store.demand_observed_recently(Provider.KORAIL, "another-account-row", 9) is False
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is True


async def test_memory_store_budget_is_single_use_per_account_connection() -> None:
    store = MemoryIdleLoginBudgetStore()
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is False
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 10) is False
    assert await store.budget_spent(Provider.KORAIL, "another-account-row", 9) is False


async def test_unlink_relink_generation_starts_with_fresh_markers() -> None:
    # Review fix ②: the credential version restarts at 1 after an unlink, so
    # the previous generation's demand must not qualify the new connection and
    # its spend must not block it.
    now = [1_000_000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    old_generation = "old-account-row"
    new_generation = "new-account-row"
    await store.record_demand_observed(Provider.KORAIL, old_generation, 1)
    assert await store.reserve_budget(Provider.KORAIL, old_generation, 1, "first") is True
    assert await store.demand_observed_recently(Provider.KORAIL, old_generation, 1) is True
    assert await store.budget_spent(Provider.KORAIL, old_generation, 1) is True
    assert await store.demand_observed_recently(Provider.KORAIL, new_generation, 1) is False
    assert await store.budget_spent(Provider.KORAIL, new_generation, 1) is False


async def test_redis_store_denies_dispatch_if_claim_acknowledgement_is_lost() -> None:
    commands = _FakeRedisCommands(errors=[RuntimeError("claim write uncertain")])
    store = RedisIdleLoginBudgetStore(commands)
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is False


async def test_redis_store_writes_account_scoped_observation_and_non_expiring_claim() -> None:
    commands = _FakeRedisCommands(results=[True, True])
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is True
    assert commands.calls == [
        (
            "SET",
            f"rail-waitlist:korail:idle-login-demand-observation:v2:korail:{ACCOUNT_ID}:9",
            "1",
            "EX",
            IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
        ),
        (
            "SET",
            f"rail-waitlist:korail:idle-login-budget:v2:korail:{ACCOUNT_ID}:9",
            "first",
            "NX",
        ),
    ]
    assert IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS == 86_400


async def test_redis_store_reads_existence_and_denies_on_read_errors() -> None:
    present = _FakeRedisCommands(results=[1, 0])
    store = RedisIdleLoginBudgetStore(present)
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is False

    broken = _FakeRedisCommands(errors=[RuntimeError("redis down"), RuntimeError("redis down")])
    store = RedisIdleLoginBudgetStore(broken)
    # An unreadable observation narrows eligibility; an unreadable spend denies it.
    assert await store.demand_observed_recently(Provider.KORAIL, ACCOUNT_ID, 9) is False
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True


async def test_redis_store_tolerates_observation_and_refund_errors_without_closing_client() -> None:
    commands = _FakeRedisCommands(errors=[RuntimeError("redis down"), RuntimeError("redis down")])
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    await store.refund_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first")
    assert len(commands.calls) == 2


async def test_idle_login_claim_is_atomic_across_owners_and_refund_is_owned() -> None:
    commands = _FakeIdleBudgetRedis()
    first = RedisIdleLoginBudgetStore(commands)
    other = RedisIdleLoginBudgetStore(commands)
    assert await first.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is True
    assert await other.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "other") is False
    await other.refund_budget(Provider.KORAIL, ACCOUNT_ID, 9, "other")
    assert await other.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True
    await first.refund_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first")
    assert await other.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "next") is True
    await first.refund_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first")
    assert await first.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True


class _FakeIdleBudgetRedis:
    def __init__(self) -> None:
        self.keys: dict[str, str] = {}

    async def execute_command(self, *args):
        match args:
            case ("EXISTS", key):
                return int(key in self.keys)
            case ("SET", key, owner, "NX"):
                if key in self.keys:
                    return None
                self.keys[key] = owner
                return "OK"
            case ("EVAL", script, 1, key, owner):
                assert "GET" in script and "DEL" in script
                if key in self.keys and self.keys[key] == owner:
                    del self.keys[key]
                    return 1
                return 0
            case _:
                raise AssertionError(f"unexpected command: {args[0]}")
