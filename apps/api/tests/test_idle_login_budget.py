"""Unit contracts for the Option B (t_b74b7077) idle-login budget store.

The store is the finite fact source the demand-less admission reads: a 24h
demand-observation marker and a single spend per account connection. These
tests pin conservative spend decisions, the observation TTL, unlink/relink
isolation, atomic claim ownership, release of only the demoted episode,
and fail-closed Redis errors.
"""

from __future__ import annotations

from pathlib import Path

import pytest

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
    # A browser-launch failure never reached the provider, so it refunds the
    # idle budget even when the wire did not confirm a non-submission.
    assert (
        idle_login_budget_consumes(
            ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                submission_state="unknown",
                browser_launch_failed=True,
            )
        )
        is False
    )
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


async def test_automatic_login_window_is_rolling_exclusive_and_owner_refunded() -> None:
    now = [1000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    account = (Provider.KORAIL, ACCOUNT_ID)
    assert await store.reserve_automatic(*account, "first") == 0
    await store.finish_automatic(*account, "wrong", refund=True)
    assert await store.reserve_automatic(*account, "concurrent") > 0
    await store.finish_automatic(*account, "first", refund=False)
    for owner in ("second", "third"):
        now[0] += 60
        assert await store.reserve_automatic(*account, owner) == 0
        await store.finish_automatic(*account, owner, refund=False)
    assert await store.reserve_budget(*account, 9, "old")
    await store.refund_budget(*account, 9, "old")
    assert await store.reserve_automatic(*account, "fourth") == 86400 - 120
    assert await store.reserve_automatic(Provider.KORAIL, "other", "fourth") == 0
    now[0] = 1000.0 + 86400
    assert await store.reserve_automatic(*account, "fourth") == 0
    await store.finish_automatic(*account, "fourth", refund=True)
    assert await store.reserve_automatic(*account, "replacement") == 0
    await store.finish_automatic(*account, "replacement", refund=False)
    assert await store.reserve_automatic(*account, "fifth") == 60


async def test_automatic_login_final_slot_in_flight_only_defers_one_tick() -> None:
    store = MemoryIdleLoginBudgetStore(clock=lambda: 1000.0)
    account = (Provider.KORAIL, ACCOUNT_ID)
    for owner in ("first", "second"):
        assert await store.reserve_automatic(*account, owner) == 0
        await store.finish_automatic(*account, owner, refund=False)
    assert await store.reserve_automatic(*account, "probe") == 0
    assert await store.reserve_automatic(*account, "other") == 10
    await store.finish_automatic(*account, "probe", refund=True)
    assert await store.reserve_automatic(*account, "other") == 0


async def test_automatic_login_redis_admission_requires_exact_acknowledgement() -> None:
    commands = _FakeRedisCommands(results=[None, False, -1, "0", 86401, 7200, 0, 1])
    store = RedisIdleLoginBudgetStore(commands)
    account = (Provider.KORAIL, ACCOUNT_ID)
    for _ in range(5):
        assert await store.reserve_automatic(*account, "one") is None
    assert await store.reserve_automatic(*account, "one") == 7200
    assert await store.reserve_automatic(*account, "one") == 0
    await store.finish_automatic(*account, "one", refund=True)
    assert all(call[0] == "EVAL" for call in commands.calls)
    unavailable = RedisIdleLoginBudgetStore(_FakeRedisCommands(errors=[TimeoutError()]))
    assert await unavailable.reserve_automatic(*account, "two") is None


async def test_memory_store_budget_is_single_use_per_account_connection() -> None:
    store = MemoryIdleLoginBudgetStore()
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is False
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 10) is False
    assert await store.budget_spent(Provider.KORAIL, "another-account-row", 9) is False


async def test_memory_store_demotion_release_is_owner_and_connection_scoped() -> None:
    store = MemoryIdleLoginBudgetStore()
    key = (Provider.KORAIL, ACCOUNT_ID, 9)
    assert await store.reserve_budget(*key, "first")
    assert await store.budget_owner(*key) == "first"
    await store.refund_budget(*key, "first")
    assert await store.budget_owner(*key) is None
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 10, "second")
    await store.refund_budget(*key, "second")
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 10)
    assert await store.budget_owner(Provider.KORAIL, "another-account-row", 10) is None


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


async def test_redis_store_reads_demotion_owner_or_leaves_claim_closed() -> None:
    commands = _FakeRedisCommands(results=[b"first", "second", None, 1, b"\xff"])
    store = RedisIdleLoginBudgetStore(commands)
    for expected in ("first", "second", None):
        assert await store.budget_owner(Provider.KORAIL, ACCOUNT_ID, 9) == expected
    for _ in range(2):
        with pytest.raises(OSError):
            await store.budget_owner(Provider.KORAIL, ACCOUNT_ID, 9)
    assert (
        commands.calls
        == [("GET", f"rail-waitlist:korail:idle-login-budget:v2:korail:{ACCOUNT_ID}:9")] * 5
    )
    broken = RedisIdleLoginBudgetStore(_FakeRedisCommands(errors=[RuntimeError("redis down")]))
    with pytest.raises(OSError):
        await broken.budget_owner(Provider.KORAIL, ACCOUNT_ID, 9)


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


async def test_idle_login_release_reopens_the_claim_for_the_next_generation() -> None:
    # t_258a204a: after an evidence loss the demotion releases the claim of the
    # lost generation, so the next cold tick can claim again (the 2026-12-08
    # stranding: claim spent, observation expired, no rebuild).
    commands = _FakeIdleBudgetRedis()
    store = RedisIdleLoginBudgetStore(commands)
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "first") is True
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is True
    owner = await store.budget_owner(Provider.KORAIL, ACCOUNT_ID, 9)
    assert owner == "first"
    await store.refund_budget(Provider.KORAIL, ACCOUNT_ID, 9, owner)
    assert await store.budget_spent(Provider.KORAIL, ACCOUNT_ID, 9) is False
    assert await store.reserve_budget(Provider.KORAIL, ACCOUNT_ID, 9, "second") is True


class _FakeIdleBudgetRedis:
    def __init__(self) -> None:
        self.keys: dict[str, str] = {}

    async def aclose(self) -> None:
        raise AssertionError("the app owns the borrowed client; the store must not close it")

    async def execute_command(self, *args):
        match args:
            case ("EXISTS", key):
                return int(key in self.keys)
            case ("SET", key, owner, "NX"):
                if key in self.keys:
                    return None
                self.keys[key] = owner
                return "OK"
            case ("GET", key):
                return self.keys.get(key)
            case ("EVAL", script, 1, key, owner):
                assert "GET" in script and "DEL" in script
                if key in self.keys and self.keys[key] == owner:
                    del self.keys[key]
                    return 1
                return 0
            case _:
                raise AssertionError(f"unexpected command: {args[0]}")


def test_runtime_field_comment_names_the_cold_episode_rearm_unit() -> None:
    # t_881ea5e1: 주석 용어 통일 회귀 — 근거 소실 강등도 클레임을 해제하므로
    # 유한 재구축의 재무장 단위는 "어댑터 재시작"이 아니라 콜드 에피소드(근거
    # 소실·어댑터 재시작)다. 문서 용어(POLICY_AND_SAFETY·CHECKLIST·OPERATIONS의
    # "콜드 에피소드당 1회")와 같은 단위로 고정한다.
    source_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "provider_account_management"
        / "runtime.py"
    )
    lines = source_path.read_text(encoding="utf-8").splitlines()
    field_indexes = [
        index
        for index, line in enumerate(lines)
        if line.strip().startswith("idle_login_budget: _IdleLoginBudgetStore")
    ]
    assert len(field_indexes) == 1, "runtime.py must define the idle_login_budget field once"
    preceding_comments = " ".join(
        line.strip().lstrip("#").strip()
        for line in lines[max(0, field_indexes[0] - 8) : field_indexes[0]]
        if line.strip().startswith("#")
    )
    assert "cold episode" in preceding_comments
    assert "evidence loss or adapter restart" in preceding_comments
    assert "each adapter restart re-arms" not in preceding_comments
