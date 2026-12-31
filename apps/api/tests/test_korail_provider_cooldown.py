from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import pytest
from redis.exceptions import NoPermissionError

from rail_waitlist.korail_sidecar.provider_cooldown import (
    KEY,
    LEGACY_KEY,
    LEGACY_PROTECTION_ESCALATION_KEY,
    LOGIN_SUBMISSION_KEY,
    PROTECTION_ESCALATION_KEY,
    QUERY_KEY,
    QUERY_PROTECTION_ESCALATION_KEY,
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
    RedisProviderCooldown,
)
from rail_waitlist.korail_sidecar.runtime import build_provider_cooldown
from rail_waitlist.provider_call_context import bind_provider_call_id, new_log_id


def test_production_factory_requires_persistent_configuration(monkeypatch) -> None:
    monkeypatch.delenv("KORAIL_PROVIDER_COOLDOWN_REDIS_URL", raising=False)
    with pytest.raises(RuntimeError, match="configuration is required"):
        build_provider_cooldown()


@pytest.mark.parametrize("reason", ["unknown", None, 1, {}])
def test_deferred_rejects_unclosed_reason(reason) -> None:
    with pytest.raises(ValueError):
        ProviderCooldownDeferred(reason, 300)


@pytest.mark.parametrize("seconds", [True, 0, 86401, 1.0, "300"])
def test_deferred_rejects_non_strict_interval(seconds) -> None:
    with pytest.raises(ValueError):
        ProviderCooldownDeferred("provider_unavailable", seconds)


async def test_observed_login_sequence_only_grows_on_http_5xx_and_success_keeps_hold() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0])
    for duration in (300, 600, 900, 900):
        await hold.login_failed(500, "http_error")
        with pytest.raises(ProviderCooldownDeferred) as caught:
            await hold.check()
        assert caught.value.retry_after_seconds == duration
        now[0] += duration
    for status, failure in [(401, "http_error"), (None, "timeout"), (500, "network_error")]:
        await hold.login_failed(status, failure)
    await hold.check()
    await hold.query_failed()
    await hold.authentication_succeeded()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check("query")
    assert caught.value.retry_after_seconds == 300
    now[0] += 300
    await hold.login_failed(503, "http_error")
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 300


async def test_protection_max_deadline_is_not_shortened_by_queries_or_login() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0])
    await hold.protection_detected(900)
    now[0] += 10
    await asyncio.gather(hold.query_failed(300), hold.login_failed(500, "http_error"))
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        21_600 - 10,
    )
    now[0] += 21_590
    await hold.check()


async def test_protection_holds_escalate_six_twelve_twentyfour_and_reset_on_success() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0], protection_seconds=90)
    for expected in (21_600, 43_200, 86_400, 86_400):
        await hold.protection_detected()
        with pytest.raises(ProviderCooldownDeferred) as caught:
            await hold.check()
        assert (caught.value.reason, caught.value.retry_after_seconds) == (
            "provider_access_restricted",
            expected,
        )
        now[0] += expected
    # A caller interval above the current ladder rung still wins; below it the rung
    # floors the hold so a protected account is never re-admitted on a short timer.
    await hold.authentication_succeeded()
    await hold.protection_detected(43_200)
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 43_200


async def test_protection_hold_never_falls_below_the_escalation_floor() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0], protection_seconds=90)
    await hold.protection_detected(5)
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 21_600


@pytest.mark.parametrize("seconds", [59, 86401, True, 60.0])
def test_protection_setting_rejects_out_of_range_values(seconds) -> None:
    with pytest.raises(ValueError):
        MemoryProviderCooldown(protection_seconds=seconds)


class _RedisFixture:
    """Shared closed-state transport fake; never opens a Redis connection."""

    def __init__(self) -> None:
        self.now = 1_700_000_000
        self._admissions: dict[str, dict[str, object]] = {}
        self._escalations: dict[str, int] = {}
        self.deadline = 0
        self.reason = "provider_unavailable"
        self.count = 0
        self.protection_step = 0
        self.submitted_at_ms: int | None = None
        self.deleted_keys: set[str] = set()
        self.failed = False
        self.row = None
        self.operations = []
        self.escalation_operations: list[str] = []
        self.closed = 0

    async def execute_command(self, command, *arguments):
        assert command in {"EVAL", "DEL"}
        if command == "DEL":
            self.deleted_keys.update(str(argument) for argument in arguments)
            self._admissions.clear()
            self._escalations.clear()
            self.deadline = 0
            self.reason = "provider_unavailable"
            self.count = 0
            self.protection_step = 0
            self.submitted_at_ms = None
            return len(arguments)
        script, number, key, operation, *rest = arguments
        assert number == 1
        if key == LOGIN_SUBMISSION_KEY:
            assert len(rest) == 0
            if self.failed:
                raise ConnectionError("fixture transport unavailable")
            if operation == "record":
                self.submitted_at_ms = int(self.now * 1000)
                return 0
            assert operation == "read"
            if self.submitted_at_ms is None:
                return -1
            return max(0, int(self.now * 1000) - self.submitted_at_ms)
        if key in {
            PROTECTION_ESCALATION_KEY,
            QUERY_PROTECTION_ESCALATION_KEY,
            LEGACY_PROTECTION_ESCALATION_KEY,
        }:
            assert len(rest) == 0 and "step" in script
            self.escalation_operations.append(operation)
            if self.failed:
                raise ConnectionError("fixture transport unavailable")
            if operation == "bump":
                self._escalations[key] = min(3, self._escalations.get(key, 0) + 1)
                self.protection_step = self._escalations[key]
                return self.protection_step
            assert operation == "reset"
            self._escalations[key] = 0
            self.protection_step = 0
            return 0
        assert key in {KEY, QUERY_KEY, LEGACY_KEY} and len(rest) == 3
        seconds, minimum_count, reason = int(rest[0]), int(rest[1]), rest[2]
        assert "redis.call('TIME')" in script and "candidate > deadline" in script
        assert "redis.call('PEXPIRE', KEYS[1], 86400000)" in script
        self.operations.append(operation)
        if self.failed:
            raise ConnectionError("fixture transport unavailable")
        if self.row is not None:
            return self.row
        state = self._admissions.setdefault(
            key, {"deadline": 0, "reason": "provider_unavailable", "count": 0}
        )
        if operation == "login":
            state["count"] = min(3, max(int(state["count"]) + 1, minimum_count))
            seconds = (300, 600, 900)[int(state["count"]) - 1]
        elif operation == "authenticated":
            state["count"] = 0
        elif operation == "merge":
            state["count"] = max(int(state["count"]), minimum_count)
        if operation in {"login", "query", "protection", "merge", "query_restricted"}:
            candidate = self.now + seconds
            if candidate > int(state["deadline"]):
                state["deadline"] = candidate
                state["reason"] = (
                    "provider_access_restricted"
                    if operation in {"protection", "query_restricted"}
                    else "provider_unavailable"
                )
                if operation == "merge":
                    state["reason"] = reason
        self.deadline, self.reason, self.count = (
            int(state["deadline"]),
            str(state["reason"]),
            int(state["count"]),
        )
        return [self.reason, max(0, self.deadline - self.now), self.count]

    async def aclose(self):
        self.closed += 1


async def test_new_redis_owner_reads_persisted_hold_and_login_sequence() -> None:
    redis = _RedisFixture()
    await RedisProviderCooldown(redis).login_failed(500, "http_error")
    redis.now += 300
    recovered = RedisProviderCooldown(redis)
    await recovered.check()
    await recovered.login_failed(500, "http_error")
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.retry_after_seconds == 600
    # The first read probes the legacy shared key; the second read already
    # sees the login hold and skips the legacy probe.
    assert redis.operations == ["login", "read", "read", "login", "read"]


async def test_legacy_shared_hold_defers_login_but_never_queries() -> None:
    redis = _RedisFixture()
    # Simulate a pre-split hold on the shared key, as written before the
    # login/query split (the current production state at 1.5.32 rollout).
    redis._admissions[LEGACY_KEY] = {
        "deadline": redis.now + 21_600,
        "reason": "provider_access_restricted",
        "count": 0,
    }
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check("login")
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        21_600,
    )
    # The split exists so a login verdict does not defer seat queries; the
    # legacy hold must not leak into the query flow.
    await RedisProviderCooldown(redis).check("query")


async def test_redis_protection_hold_persists_the_escalated_interval() -> None:
    redis = _RedisFixture()
    await RedisProviderCooldown(redis, protection_seconds=120).protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        21_600,
    )
    assert redis.escalation_operations == ["bump"]


async def test_query_restricted_persists_reason_without_ladder_or_login_hold() -> None:
    redis = _RedisFixture()
    await RedisProviderCooldown(redis).query_restricted(600, flow="query")
    # The hold survives a fresh owner and keeps its own reason and interval.
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check("query")
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        600,
    )
    assert redis.operations == ["query_restricted", "read"]
    assert redis.escalation_operations == []
    # Login admission is untouched: a query restriction never defers logins.
    await RedisProviderCooldown(redis).check("login")


async def test_memory_query_restricted_keeps_reason_and_respects_floor() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0])
    await hold.query_restricted(30)
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check("query")
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        60,
    )
    await hold.check()


async def test_redis_protection_escalation_ladder_survives_restarts_and_resets() -> None:
    redis = _RedisFixture()
    for expected in (21_600, 43_200, 86_400):
        await RedisProviderCooldown(redis, protection_seconds=90).protection_detected()
        with pytest.raises(ProviderCooldownDeferred) as caught:
            await RedisProviderCooldown(redis, protection_seconds=90).check()
        assert caught.value.retry_after_seconds == expected
        redis.now += expected
    await RedisProviderCooldown(redis, protection_seconds=90).authentication_succeeded()
    assert redis.protection_step == 0
    assert redis.escalation_operations == ["bump", "bump", "bump", "reset"]
    redis.now += 3 * 86_400
    await RedisProviderCooldown(redis, protection_seconds=90).protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis, protection_seconds=90).check()
    assert caught.value.retry_after_seconds == 21_600


async def test_redis_read_failure_defers_without_observation_or_writes() -> None:
    redis = _RedisFixture()
    redis.failed = True
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.reason == "cooldown_store_unavailable"
    assert redis.operations == ["read"]


async def test_redis_read_failure_logs_the_store_error_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # t_e86b6a4a: the 2026-12-27 deferrals could not be attributed because check()
    # discarded the exception. Only the closed type name crosses the log line.
    redis = _RedisFixture()
    redis.failed = True
    caplog.set_level(logging.WARNING, logger="rail_waitlist.korail_sidecar.provider_cooldown")
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.reason == "cooldown_store_unavailable"
    assert "event=provider_cooldown_store_unavailable" in caplog.text
    assert "ConnectionError" in caplog.text
    assert "fixture transport unavailable" not in caplog.text


async def test_redis_login_submission_read_failure_logs_the_store_error_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis = _RedisFixture()
    redis.failed = True
    caplog.set_level(logging.WARNING, logger="rail_waitlist.korail_sidecar.provider_cooldown")
    hold = RedisProviderCooldown(redis, login_submission_min_interval_seconds=1800)
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.admit_login_submission()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "cooldown_store_unavailable",
        60,
    )
    assert "event=provider_login_submission_store_unavailable" in caplog.text
    assert "ConnectionError" in caplog.text
    assert "fixture transport unavailable" not in caplog.text


async def test_observation_failure_logs_the_store_error_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis = _RedisFixture()
    redis.failed = True
    caplog.set_level(logging.WARNING, logger="rail_waitlist.korail_sidecar.provider_cooldown")
    await RedisProviderCooldown(redis).query_failed()
    assert "event=provider_cooldown_observation_denied" in caplog.text
    assert "ConnectionError" in caplog.text
    assert "fixture transport unavailable" not in caplog.text


async def test_login_submission_interval_paces_only_inside_the_window() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(
        clock=lambda: now[0],
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0,
    )
    await hold.admit_login_submission()
    await hold.record_login_submission()
    now[0] += 600
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.admit_login_submission()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        1200,
    )
    # The pacing never opens the shared admission hold used by searches.
    await hold.check()
    now[0] += 1200
    await hold.admit_login_submission()


async def test_login_submission_interval_zero_never_defers() -> None:
    hold = MemoryProviderCooldown()
    await hold.record_login_submission()
    await hold.admit_login_submission()


@pytest.mark.parametrize(
    ("rng_value", "expected_interval"),
    [(0.0, 1800), (0.5, 2160), (1.0, 2520)],
)
async def test_login_submission_jitter_stays_in_the_sampled_band(
    rng_value: float, expected_interval: int
) -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(
        clock=lambda: now[0],
        login_submission_min_interval_seconds=1800,
        jitter_rng=lambda: rng_value,
    )
    await hold.record_login_submission()
    assert hold.effective_login_submission_interval() == expected_interval
    now[0] += expected_interval - 1
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.admit_login_submission()
    assert caught.value.retry_after_seconds == 1
    now[0] += 1
    await hold.admit_login_submission()


@pytest.mark.parametrize("ratio", [-0.1, 0.6, True, "0.2"])
def test_login_submission_jitter_ratio_rejects_out_of_range_values(ratio) -> None:
    with pytest.raises(ValueError):
        MemoryProviderCooldown(login_submission_jitter_ratio=ratio)


async def test_memory_reset_account_gates_clears_admission_escalation_and_pacing() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(
        clock=lambda: now[0],
        protection_seconds=90,
        login_submission_min_interval_seconds=1800,
    )
    await hold.protection_detected()
    await hold.record_login_submission()
    await hold.reset_account_gates()
    await hold.check()
    await hold.admit_login_submission()
    assert hold.effective_login_submission_interval() == 1800
    # The escalation ladder restarts at rung one for freshly registered credentials.
    await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 21_600


async def test_redis_reset_account_gates_clears_all_three_gate_keys() -> None:
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis, protection_seconds=90)
    await hold.protection_detected()
    await hold.record_login_submission()
    with pytest.raises(ProviderCooldownDeferred):
        await RedisProviderCooldown(redis).check()
    await RedisProviderCooldown(redis).reset_account_gates()
    await RedisProviderCooldown(redis).check()
    await RedisProviderCooldown(redis).admit_login_submission()
    assert redis.protection_step == 0
    assert redis.deleted_keys == {
        KEY,
        QUERY_KEY,
        LEGACY_KEY,
        LOGIN_SUBMISSION_KEY,
        PROTECTION_ESCALATION_KEY,
        QUERY_PROTECTION_ESCALATION_KEY,
        LEGACY_PROTECTION_ESCALATION_KEY,
    }


@pytest.mark.parametrize("seconds", [-1, 7201, True, 1800.0])
def test_login_submission_interval_setting_rejects_out_of_range_values(seconds) -> None:
    with pytest.raises(ValueError):
        MemoryProviderCooldown(login_submission_min_interval_seconds=seconds)


class _LoginLedgerFixture:
    """Closed fake of the login-submission script; never opens a Redis connection."""

    def __init__(self) -> None:
        self.now_ms = 1_700_000_000_000
        self.submitted_at_ms: int | None = None
        self.failed = False
        self.row: object = None
        self.operations: list[str] = []

    async def execute_command(self, command, script, number, key, operation):
        assert command == "EVAL"
        assert number == 1 and key == LOGIN_SUBMISSION_KEY
        assert "redis.call('TIME')" in script and "submitted_at_ms" in script
        self.operations.append(operation)
        if self.failed:
            raise ConnectionError("fixture transport unavailable")
        if self.row is not None:
            return self.row
        if operation == "record":
            self.submitted_at_ms = self.now_ms
            return 0
        assert operation == "read"
        if self.submitted_at_ms is None:
            return -1
        return max(0, self.now_ms - self.submitted_at_ms)

    async def aclose(self) -> None:
        return None


async def test_redis_login_submission_survives_an_adapter_restart() -> None:
    redis = _LoginLedgerFixture()
    await RedisProviderCooldown(
        redis, login_submission_min_interval_seconds=1800
    ).record_login_submission()
    redis.now_ms += 1_770_500
    restarted = RedisProviderCooldown(redis, login_submission_min_interval_seconds=1800)
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await restarted.admit_login_submission()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        30,
    )
    redis.now_ms += 29_500
    await restarted.admit_login_submission()
    assert redis.operations == ["record", "read", "read"]


async def test_redis_login_submission_without_history_admits() -> None:
    redis = _LoginLedgerFixture()
    await RedisProviderCooldown(
        redis, login_submission_min_interval_seconds=1800
    ).admit_login_submission()
    assert redis.operations == ["read"]


async def test_redis_login_submission_disabled_interval_skips_the_store() -> None:
    redis = _LoginLedgerFixture()
    redis.failed = True
    await RedisProviderCooldown(redis).admit_login_submission()
    assert redis.operations == []


@pytest.mark.parametrize("row", [None, -2, True, "0", [0]])
async def test_redis_login_submission_unknown_history_fails_closed(row) -> None:
    redis = _LoginLedgerFixture()
    if row is None:
        redis.failed = True
    else:
        redis.row = row
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(
            redis, login_submission_min_interval_seconds=1800
        ).admit_login_submission()
    assert caught.value.reason == "cooldown_store_unavailable"
    assert caught.value.retry_after_seconds >= 60


async def test_redis_login_submission_record_failure_still_paces_this_process() -> None:
    redis = _LoginLedgerFixture()
    hold = RedisProviderCooldown(
        redis,
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0,
    )
    redis.failed = True
    await hold.record_login_submission()
    redis.failed = False
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.admit_login_submission()
    assert caught.value.reason == "provider_access_restricted"
    assert 1790 <= caught.value.retry_after_seconds <= 1800


def test_production_factory_reads_the_login_submission_interval(monkeypatch) -> None:
    monkeypatch.setenv("KORAIL_PROVIDER_COOLDOWN_REDIS_URL", "redis://fixture.invalid:6379/0")
    monkeypatch.delenv("KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS", raising=False)
    assert build_provider_cooldown()._fallback.login_submission_interval_seconds == 1800
    monkeypatch.setenv("KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS", "0")
    assert build_provider_cooldown()._fallback.login_submission_interval_seconds == 0
    monkeypatch.setenv("KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS", "7201")
    with pytest.raises(RuntimeError, match="between 0 and 7200"):
        build_provider_cooldown()


async def test_failed_observation_write_preserves_real_failure_and_blocks_next_admission() -> None:
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis)
    redis.failed = True
    await hold.login_failed(500, "http_error")
    redis.failed = False
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.reason == "provider_unavailable"
    assert caught.value.retry_after_seconds >= 299
    assert redis.operations == ["login", "merge", "read"]
    assert redis.count == 1
    with pytest.raises(ProviderCooldownDeferred):
        await RedisProviderCooldown(redis).check()


async def test_query_poll_cannot_consume_a_pending_login_hold_after_store_recovery() -> None:
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis)
    redis.failed = True
    await hold.login_failed(500, "http_error")
    redis.failed = False
    assert await hold.check("query") is None
    assert redis.operations == ["login", "read"]
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check("login")
    assert caught.value.retry_after_seconds >= 299
    assert redis.count == 1


async def test_login_check_cannot_consume_an_unpublished_query_restriction() -> None:
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis)
    redis.failed = True
    assert await hold.query_restricted(120) is None
    redis.failed = False
    await hold.check("login")
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check("query")
    assert caught.value.reason == "provider_access_restricted"
    assert caught.value.retry_after_seconds >= 119
    assert redis.count == 0


async def test_redis_client_close_preserves_borrowed_owner() -> None:
    redis = _RedisFixture()
    await RedisProviderCooldown(redis).close()
    assert redis.closed == 0
    await RedisProviderCooldown(redis, owns_client=True).close()
    assert redis.closed == 1


@pytest.mark.parametrize(
    "row",
    [
        [],
        ["unknown", 300, 0],
        ["provider_unavailable", True, 0],
        ["provider_unavailable", 300, 4],
        ["provider_unavailable", 86401, 0],
    ],
)
async def test_redis_untrusted_record_fails_closed(row) -> None:
    redis = _RedisFixture()
    redis.row = row
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.reason == "cooldown_store_unavailable"


# --- deployed redis ACL contract (t_cedde08c) -------------------------------------
#
# The 2026-12-04 +24h hold incident was caused by the entrypoint ACL missing the
# escalation key pattern: every bump/reset EVAL was denied and silently swallowed.
# These tests read the real entrypoint rule and replay it in the fake transport, so
# ACL/code drift fails here instead of in production.

_ENTRYPOINT = (
    Path(__file__).resolve().parents[3] / "infra" / "redis" / "provider-admission-entrypoint.sh"
)


def _entrypoint_acl_rule() -> tuple[set[str], set[str]]:
    """Parse the korail-cooldown rule (allowed key patterns + commands) from the entrypoint."""

    match = re.search(r'"(user korail-cooldown [^"]+)"', _ENTRYPOINT.read_text(encoding="utf-8"))
    assert match is not None, "korail-cooldown ACL rule is missing from the entrypoint"
    tokens = match.group(1).split()
    keys = {token[1:] for token in tokens if token.startswith("~")}
    commands = {token[1:] for token in tokens if token.startswith("+")}
    return keys, commands


class _AclRedisFixture(_RedisFixture):
    """Fake transport that enforces a given ACL rule exactly like the deployed Redis."""

    def __init__(self, allowed_keys: set[str], allowed_commands: set[str]) -> None:
        super().__init__()
        self.allowed_keys = allowed_keys
        self.allowed_commands = {command.lower() for command in allowed_commands}

    async def execute_command(self, command, *arguments):
        if command.lower() not in self.allowed_commands:
            raise NoPermissionError(
                f"NOPERM this user has no permissions to run the '{command.lower()}' command"
            )
        # EVAL arguments are (script, numkeys, key, operation, ...).
        if command == "EVAL" and arguments[2] not in self.allowed_keys:
            raise NoPermissionError(f"NOPERM no permission to access {arguments[2]}")
        return await super().execute_command(command, *arguments)


def test_entrypoint_acl_grants_every_gate_key_and_command() -> None:
    keys, commands = _entrypoint_acl_rule()
    assert {KEY, LOGIN_SUBMISSION_KEY, PROTECTION_ESCALATION_KEY} <= keys
    # EVAL carries the gate scripts; DEL backs reset_account_gates after an unlink.
    assert {"eval", "del"} <= commands


async def test_provider_gates_round_trip_under_the_deployed_acl_rule() -> None:
    keys, commands = _entrypoint_acl_rule()
    redis = _AclRedisFixture(keys, commands)
    hold = RedisProviderCooldown(redis, protection_seconds=90)
    await hold.protection_detected()
    assert redis.escalation_operations == ["bump"]
    assert redis.protection_step == 1
    await hold.authentication_succeeded()
    assert redis.escalation_operations == ["bump", "reset"]
    assert redis.protection_step == 0
    await hold.protection_detected()
    await hold.reset_account_gates()
    assert redis.deleted_keys == {
        KEY,
        QUERY_KEY,
        LEGACY_KEY,
        LOGIN_SUBMISSION_KEY,
        PROTECTION_ESCALATION_KEY,
        QUERY_PROTECTION_ESCALATION_KEY,
        LEGACY_PROTECTION_ESCALATION_KEY,
    }


async def test_escalation_acl_denial_falls_back_to_the_local_ladder_and_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    keys, commands = _entrypoint_acl_rule()
    redis = _AclRedisFixture({key for key in keys if key != PROTECTION_ESCALATION_KEY}, commands)
    caplog.set_level(logging.WARNING, logger="rail_waitlist.korail_sidecar.provider_cooldown")
    hold = RedisProviderCooldown(redis, protection_seconds=90)
    for expected in (21_600, 43_200, 86_400):
        await hold.protection_detected()
        with pytest.raises(ProviderCooldownDeferred) as caught:
            await hold.check()
        assert caught.value.retry_after_seconds == expected
    # The incident shape: Redis persisted nothing while the local ladder kept climbing.
    assert redis.protection_step == 0
    assert "event=provider_protection_escalation_denied" in caplog.text
    assert "NoPermissionError" in caplog.text
    await hold.authentication_succeeded()
    assert "event=provider_protection_escalation_reset_denied" in caplog.text


async def test_one_provider_call_escalates_the_memory_ladder_only_once() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0], protection_seconds=90)
    # One protection verdict reaches the shared owner from several call sites in a
    # single provider call (adapter actor + coordinator inner/outer); the ladder may
    # advance at most once per provider_call_id, while a longer configured floor in a
    # duplicate still merges.
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
        await hold.protection_detected(30_000)
        await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 30_000
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 43_200
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 86_400


async def test_one_provider_call_escalates_the_redis_ladder_only_once() -> None:
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis, protection_seconds=90)
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
        await hold.protection_detected()
        await hold.protection_detected()
    assert redis.escalation_operations == ["bump"]
    assert redis.protection_step == 1
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.retry_after_seconds == 21_600
    # A later protection event (new provider call) escalates the next rung.
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.retry_after_seconds == 43_200


async def test_duplicate_publish_keeps_the_escalated_redis_ladder_rung() -> None:
    # Review r2 (t_cedde08c): the earlier dedupe test only pinned rung 1, so a
    # duplicate reaching an already-escalated ladder could have silently degraded
    # the 12h/24h hold back to 6h. The rung the first publish of this provider
    # call resolved is the exact rung every duplicate of the same call must reuse.
    redis = _RedisFixture()
    hold = RedisProviderCooldown(redis, protection_seconds=90)
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()  # rung 1 -> 6h
    second_call = new_log_id()
    with bind_provider_call_id(second_call):
        await hold.protection_detected()  # bump -> rung 2 -> 12h
        await hold.protection_detected()  # duplicate publish of the same verdict
    assert redis.protection_step == 2
    assert redis.escalation_operations == ["bump", "bump"]
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.retry_after_seconds == 43_200
    # The duplicate must not have rewritten the locally tracked rung either: the
    # next provider call continues from rung 3 (24h), not from rung 2.
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
    assert redis.protection_step == 3
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await RedisProviderCooldown(redis).check()
    assert caught.value.retry_after_seconds == 86_400


async def test_duplicate_publish_keeps_the_escalated_memory_ladder_rung() -> None:
    now = [1_700_000_000.0]
    hold = MemoryProviderCooldown(clock=lambda: now[0], protection_seconds=90)
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()  # rung 1 -> 6h
    second_call = new_log_id()
    with bind_provider_call_id(second_call):
        await hold.protection_detected()  # rung 2 -> 12h
        await hold.protection_detected()  # duplicate publish of the same verdict
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 43_200
    with bind_provider_call_id(new_log_id()):
        await hold.protection_detected()
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert caught.value.retry_after_seconds == 86_400
