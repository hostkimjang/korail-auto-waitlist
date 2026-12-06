"""Unit contracts for the Option B (t_b74b7077) idle-login budget store.

The store is the finite fact source the demand-less admission reads: a
24h demand-observation marker and a single spend per credential version.
These tests pin the spend set, the TTL behaviour, the version scoping and
the fail-closed read direction of the Redis adapter.
"""

from __future__ import annotations

from rail_waitlist.domain import Provider
from rail_waitlist.provider_account_management.idle_login_budget import (
    IDLE_LOGIN_BUDGET_TTL_SECONDS,
    IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
    MemoryIdleLoginBudgetStore,
    RedisIdleLoginBudgetStore,
    idle_login_budget_consumes,
)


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


def test_only_the_two_provider_verdicts_spend_the_idle_login_budget() -> None:
    assert idle_login_budget_consumes("authenticated") is True
    assert idle_login_budget_consumes("auth_required") is True
    # A cooldown deferral never produced a verdict, a 423 is the protection
    # window's own signal, and a local failure spent no credential attempt
    # (design §6 option B, condition 3: defer/423 미차감).
    assert idle_login_budget_consumes("provider_blocked") is False
    assert idle_login_budget_consumes("failed") is False
    assert idle_login_budget_consumes("not_checked") is False
    assert idle_login_budget_consumes(None) is False


async def test_memory_store_demand_observation_expires_and_is_version_scoped() -> None:
    now = [1_000_000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    await store.record_demand_observed(Provider.KORAIL, 9)
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is True
    now[0] += IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS - 1
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is True
    now[0] += 2
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is False
    # A re-observation re-opens the window for that version only.
    await store.record_demand_observed(Provider.KORAIL, 9)
    assert await store.demand_observed_recently(Provider.KORAIL, 10) is False
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is True


async def test_memory_store_budget_is_single_use_per_credential_version() -> None:
    store = MemoryIdleLoginBudgetStore()
    assert await store.budget_spent(Provider.KORAIL, 9) is False
    await store.mark_budget_spent(Provider.KORAIL, 9)
    assert await store.budget_spent(Provider.KORAIL, 9) is True
    assert await store.budget_spent(Provider.KORAIL, 10) is False


async def test_redis_store_writes_version_scoped_keys_with_server_ttls() -> None:
    commands = _FakeRedisCommands()
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, 9)
    await store.mark_budget_spent(Provider.KORAIL, 9)
    assert commands.calls == [
        (
            "SET",
            "rail-waitlist:korail:idle-login-demand-observation:v1:korail:9",
            "1",
            "EX",
            IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
        ),
        (
            "SET",
            "rail-waitlist:korail:idle-login-budget:v1:korail:9",
            "1",
            "EX",
            IDLE_LOGIN_BUDGET_TTL_SECONDS,
        ),
    ]


async def test_redis_store_reads_existence_and_denies_on_read_errors() -> None:
    present = _FakeRedisCommands(results=[1, 0])
    store = RedisIdleLoginBudgetStore(present)
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is True
    assert await store.budget_spent(Provider.KORAIL, 9) is False

    broken = _FakeRedisCommands(errors=[RuntimeError("redis down"), RuntimeError("redis down")])
    store = RedisIdleLoginBudgetStore(broken)
    # An unreadable observation narrows eligibility; an unreadable spend denies it.
    assert await store.demand_observed_recently(Provider.KORAIL, 9) is False
    assert await store.budget_spent(Provider.KORAIL, 9) is True


async def test_redis_store_swallows_write_errors_and_never_closes_the_client() -> None:
    commands = _FakeRedisCommands(errors=[RuntimeError("redis down"), RuntimeError("redis down")])
    store = RedisIdleLoginBudgetStore(commands)
    await store.record_demand_observed(Provider.KORAIL, 9)
    await store.mark_budget_spent(Provider.KORAIL, 9)
    assert len(commands.calls) == 2
