"""Unit contracts for the Option B (t_b74b7077) idle-login budget store.

The store is the finite fact source the demand-less admission reads: a 24h
demand-observation marker and a single spend per account connection. These
tests pin the spend set (confirmed remote submissions only), the TTL
behaviour, the per-account-connection scoping that keeps an unlink/relink
generation free of the previous account's history, and the fail-closed read
direction of the Redis adapter.
"""

from __future__ import annotations

from rail_waitlist.domain import Provider
from rail_waitlist.provider_account_management.idle_login_budget import (
    IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES,
    IDLE_LOGIN_BUDGET_TTL_SECONDS,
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


async def test_only_confirmed_remote_submissions_spend_the_idle_login_budget() -> None:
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
    assert IDLE_LOGIN_BUDGET_CONSUMING_OUTCOMES == frozenset(
        {
            ProviderLoginVerificationOutcome.AUTHENTICATED,
            ProviderLoginVerificationOutcome.AUTH_REQUIRED,
        }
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
    await store.mark_budget_spent(Provider.KORAIL, ACCOUNT_ID, 9)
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
    await store.mark_budget_spent(Provider.KORAIL, old_generation, 1)
    assert await store.demand_observed_recently(Provider.KORAIL, old_generation, 1) is True
    assert await store.budget_spent(Provider.KORAIL, old_generation, 1) is True
    assert await store.demand_observed_recently(Provider.KORAIL, new_generation, 1) is False
    assert await store.budget_spent(Provider.KORAIL, new_generation, 1) is False


async def test_redis_store_remembers_a_spend_whose_marker_write_is_lost() -> None:
    # Review fix ①: the marker SET fails, but the in-process memory keeps the
    # spend so the next tick cannot re-submit the same account connection.
    commands = _FakeRedisCommands(errors=[RuntimeError("spend write lost")])
    store = RedisIdleLoginBudgetStore(commands)
    await store.mark_budget_spent(Provider.KORAIL, ACCOUNT_ID, 9)
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True


async def test_redis_store_writes_account_scoped_keys_with_server_ttls() -> None:
    commands = _FakeRedisCommands()
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    await store.mark_budget_spent(Provider.KORAIL, ACCOUNT_ID, 9)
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
            "1",
            "EX",
            IDLE_LOGIN_BUDGET_TTL_SECONDS,
        ),
    ]
    assert IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS == 86_400
    assert IDLE_LOGIN_BUDGET_TTL_SECONDS == 2_592_000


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


async def test_redis_store_swallows_write_errors_and_never_closes_the_client() -> None:
    commands = _FakeRedisCommands(errors=[RuntimeError("redis down"), RuntimeError("redis down")])
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, ACCOUNT_ID, 9)
    await store.mark_budget_spent(Provider.KORAIL, ACCOUNT_ID, 9)
    assert len(commands.calls) == 2
