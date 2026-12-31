"""Credential-free KORAIL admission holds, kept separate for login and query flows."""

from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from collections.abc import Awaitable, Callable
from typing import Literal, Protocol, overload

from ..provider_call_context import current_provider_call_id

logger = logging.getLogger(__name__)

type ProviderCooldownReason = Literal[
    "provider_unavailable", "provider_access_restricted", "cooldown_store_unavailable"
]

REASONS = frozenset(
    {"provider_unavailable", "provider_access_restricted", "cooldown_store_unavailable"}
)
type ProviderCooldownFlow = Literal["login", "query"]

# Login and query holds are separate admission states. A login protection
# verdict must not defer seat queries, and a query outage must not defer
# logins. Each flow keeps its own closed-schema hash and escalation step.
KEY = "rail-waitlist:korail:provider-admission:login:v1"
QUERY_KEY = "rail-waitlist:korail:provider-admission:query:v1"
# Legacy shared key, read only during the transition window and only for the
# login flow. A hold written before the split may have come from a login
# verdict, and seat queries must not inherit it: the split exists so a login
# protection verdict does not defer queries.
LEGACY_KEY = "rail-waitlist:korail:provider-admission:v1"
# The last official credential submission lives under its own fixed key so the admission
# hash keeps its closed three-field schema. Redis is the restart-surviving owner.
LOGIN_SUBMISSION_KEY = "rail-waitlist:korail:login-submission:v1"
# Protection holds follow SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS. The floor matches the
# setting's own minimum so a caller can shorten the hold but never turn it into a
# tight retry loop against the provider's protection response.
DEFAULT_PROTECTION_SECONDS = 60
MINIMUM_PROTECTION_SECONDS = 60
# Consecutive provider protection verdicts escalate the admission hold on a fixed
# ladder (6h -> 12h -> 24h cap, never above the closed 86400s contract). The ladder
# floor is deliberately above the 2h keepalive cycle so a protected account stops
# re-submitting credentials into the same macro verdict every cycle. A fresh
# authentication resets the ladder; the persisted step also expires after 7 days so a
# stale episode cannot escalate an unrelated protection much later.
PROTECTION_ESCALATION_BASE_SECONDS = 21_600
PROTECTION_ESCALATION_CAP_SECONDS = 86_400
PROTECTION_ESCALATION_MAX_STEP = 3
PROTECTION_ESCALATION_TTL_MS = 604_800_000
PROTECTION_ESCALATION_KEY = "rail-waitlist:korail:protection-escalation:login:v1"
QUERY_PROTECTION_ESCALATION_KEY = "rail-waitlist:korail:protection-escalation:query:v1"
LEGACY_PROTECTION_ESCALATION_KEY = "rail-waitlist:korail:protection-escalation:v1"
# Background login pacing extends the configured floor by a randomized 0-40% band so
# submission spacing stops being a machine-regular heartbeat, which is itself macro
# evidence for KORAIL's scoring. The floor itself is never shortened.
DEFAULT_LOGIN_SUBMISSION_JITTER_RATIO = 0.2
MAXIMUM_LOGIN_SUBMISSION_JITTER_RATIO = 0.5
# KORAIL scores login submissions by their spacing, and an adapter restart forgets the
# in-memory session. Only the adapter submits credentials, so it alone configures a floor
# (KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS); 0 disables pacing for other owners.
# This ceiling is for the submission floor, not the API manager's background retry
# schedule. The API waits for the later of its retry deadline and a sidecar deferral.
MAXIMUM_LOGIN_SUBMISSION_INTERVAL_SECONDS = 7200


class ProviderCooldownDeferred(Exception):
    """The next provider action was deferred without a credential or submission verdict."""

    reason: ProviderCooldownReason
    retry_after_seconds: int

    def __init__(self, reason: ProviderCooldownReason, retry_after_seconds: int) -> None:
        if type(reason) is not str or reason not in REASONS:
            raise ValueError("invalid provider cooldown reason")
        if type(retry_after_seconds) is not int or not 1 <= retry_after_seconds <= 86400:
            raise ValueError("invalid provider cooldown interval")
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds
        super().__init__(reason)


class ProviderCooldown(Protocol):
    @overload
    async def check(self, flow: Literal["login"] = "login") -> None: ...

    @overload
    async def check(self, flow: Literal["query"]) -> Literal["query_timer_reset"] | None: ...

    async def query_failed(
        self, duration_seconds: int = 300, *, flow: ProviderCooldownFlow = "query"
    ) -> None: ...

    async def query_restricted(
        self, duration_seconds: int, *, flow: ProviderCooldownFlow = "query"
    ) -> int | None:
        """Return the exact expiry only for a freshly persisted query timer."""
        ...

    async def login_failed(self, status: int | None, failure: str | None) -> None: ...

    async def protection_detected(
        self, duration_seconds: int | None = None, *, flow: ProviderCooldownFlow = "login"
    ) -> None: ...

    async def authentication_succeeded(self) -> None: ...

    async def admit_login_submission(self) -> None:
        """Defer a non-essential credential submission inside the configured interval."""
        ...

    async def record_login_submission(self) -> None:
        """Remember one official credential submission, whatever its verdict."""
        ...

    async def reset_account_gates(self) -> None:
        """Discard pacing bound to the removed credentials after an explicit unlink."""
        ...

    async def close(self) -> None: ...


class _RedisCommands(Protocol):
    """Typed boundary for redis-py's otherwise unannotated async command dispatcher."""

    def execute_command(self, *arguments: str | int) -> Awaitable[object]: ...

    async def aclose(self) -> None: ...


def _duration(seconds: int, minimum: int) -> int:
    if type(seconds) is not int or not 1 <= seconds <= 86400:
        raise ValueError("invalid provider cooldown duration")
    return max(minimum, seconds)


def _protection_setting(seconds: int) -> int:
    if type(seconds) is not int or not MINIMUM_PROTECTION_SECONDS <= seconds <= 86400:
        raise ValueError("invalid provider protection cooldown setting")
    return seconds


def _login_interval_setting(seconds: int) -> int:
    if type(seconds) is not int or not 0 <= seconds <= MAXIMUM_LOGIN_SUBMISSION_INTERVAL_SECONDS:
        raise ValueError("invalid login submission interval setting")
    return seconds


def _jitter_ratio_setting(ratio: float) -> float:
    if (
        type(ratio) not in (int, float)
        or isinstance(ratio, bool)
        or not 0 <= float(ratio) <= MAXIMUM_LOGIN_SUBMISSION_JITTER_RATIO
    ):
        raise ValueError("invalid login submission jitter ratio")
    return float(ratio)


class MemoryProviderCooldown:
    """Explicit test adapter; production runtime must supply the persistent Redis owner."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.time,
        protection_seconds: int = DEFAULT_PROTECTION_SECONDS,
        login_submission_min_interval_seconds: int = 0,
        login_submission_jitter_ratio: float = DEFAULT_LOGIN_SUBMISSION_JITTER_RATIO,
        jitter_rng: Callable[[], float] = random.random,
    ) -> None:
        self._clock = clock
        self._protection_seconds = _protection_setting(protection_seconds)
        self._login_interval_seconds = _login_interval_setting(
            login_submission_min_interval_seconds
        )
        self._jitter_ratio = _jitter_ratio_setting(login_submission_jitter_ratio)
        self._jitter_rng = jitter_rng
        # Each flow owns its deadline, reason, and escalation rung. Login
        # failures count only against the login flow.
        self._deadlines: dict[ProviderCooldownFlow, float] = {"login": 0.0, "query": 0.0}
        self._reasons: dict[ProviderCooldownFlow, ProviderCooldownReason] = {
            "login": "provider_unavailable",
            "query": "provider_unavailable",
        }
        self._login_failures = 0
        self._protection_steps: dict[ProviderCooldownFlow, int] = {"login": 0, "query": 0}
        self._last_protection_call_ids: dict[ProviderCooldownFlow, str | None] = {
            "login": None,
            "query": None,
        }
        self._last_login_submission: float | None = None
        self._login_submission_interval_multiplier = 1.0
        self._lock = asyncio.Lock()

    def remaining(self, flow: ProviderCooldownFlow = "login") -> int:
        return min(86400, max(0, math.ceil(self._deadlines[flow] - self._clock())))

    async def check(self, flow: ProviderCooldownFlow = "login") -> None:
        async with self._lock:
            remaining = self.remaining(flow)
            if remaining:
                raise ProviderCooldownDeferred(self._reasons[flow], remaining)

    async def _open(
        self, flow: ProviderCooldownFlow, reason: ProviderCooldownReason, seconds: int
    ) -> None:
        deadline = self._clock() + seconds
        if deadline > self._deadlines[flow] or (
            deadline == self._deadlines[flow] and reason == "provider_access_restricted"
        ):
            self._deadlines[flow], self._reasons[flow] = deadline, reason

    async def query_failed(
        self, duration_seconds: int = 300, *, flow: ProviderCooldownFlow = "query"
    ) -> None:
        async with self._lock:
            await self._open(flow, "provider_unavailable", _duration(duration_seconds, 300))

    async def query_restricted(
        self, duration_seconds: int, *, flow: ProviderCooldownFlow = "query"
    ) -> None:
        # Query-flow restriction verdicts keep their own backoff interval and
        # reason. They must not enter the login escalation ladder, but the
        # hold must survive an adapter restart, so it is persisted under the
        # query flow's own admission key. A 60 s floor keeps a restriction
        # from collapsing into a tight retry loop.
        async with self._lock:
            await self._open(
                flow,
                "provider_access_restricted",
                _duration(duration_seconds, MINIMUM_PROTECTION_SECONDS),
            )

    async def login_failed(self, status: int | None, failure: str | None) -> None:
        if type(status) is not int or not 500 <= status <= 599 or failure != "http_error":
            return
        async with self._lock:
            self._login_failures = min(3, self._login_failures + 1)
            await self._open(
                "login", "provider_unavailable", (300, 600, 900)[self._login_failures - 1]
            )

    def protection_duration(self, duration_seconds: int | None = None) -> int:
        """Resolve one protection hold from the configured default and the shared floor."""

        if duration_seconds is None:
            return self._protection_seconds
        return _duration(duration_seconds, MINIMUM_PROTECTION_SECONDS)

    def protection_hold_seconds(
        self,
        duration_seconds: int | None = None,
        *,
        step: int | None = None,
        flow: ProviderCooldownFlow = "login",
    ) -> int:
        """Resolve the escalating hold for the next (or a Redis-owned) protection step."""

        seconds = self.protection_duration(duration_seconds)
        raw_step = self._protection_steps[flow] + 1 if step is None else step
        if type(raw_step) is not int or raw_step < 1:
            raise ValueError("invalid protection escalation step")
        resolved_step = min(raw_step, PROTECTION_ESCALATION_MAX_STEP)
        escalation = min(
            PROTECTION_ESCALATION_CAP_SECONDS,
            PROTECTION_ESCALATION_BASE_SECONDS * (1 << (resolved_step - 1)),
        )
        return max(seconds, escalation)

    async def _hold_protection(self, flow: ProviderCooldownFlow, seconds: int, step: int) -> None:
        async with self._lock:
            self._protection_steps[flow] = min(step, PROTECTION_ESCALATION_MAX_STEP)
            await self._open(flow, "provider_access_restricted", seconds)

    async def protection_detected(
        self, duration_seconds: int | None = None, *, flow: ProviderCooldownFlow = "login"
    ) -> None:
        call_id = current_provider_call_id()
        if call_id is not None and call_id == self._last_protection_call_ids[flow]:
            # One protection verdict reaches this owner from several call sites inside
            # one provider call. Only the first publish may advance the ladder; a
            # duplicate still merges its (possibly longer) configured floor.
            step = max(1, self._protection_steps[flow])
        else:
            self._last_protection_call_ids[flow] = call_id
            step = self._protection_steps[flow] + 1
        seconds = self.protection_hold_seconds(duration_seconds, step=step, flow=flow)
        await self._hold_protection(flow, seconds, step)

    async def authentication_succeeded(self) -> None:
        # Only fresh official authentication/probe evidence resets the login sequence
        # and the protection escalation ladder. The current outage/protection hold
        # survives authentication success.
        async with self._lock:
            self._login_failures = 0
            self._protection_steps["login"] = 0
            self._last_protection_call_ids["login"] = None

    @property
    def login_submission_interval_seconds(self) -> int:
        return self._login_interval_seconds

    def effective_login_submission_interval(self) -> int:
        """The jittered spacing sampled for the interval after the last submission."""

        if self._login_interval_seconds == 0:
            return 0
        return max(
            1,
            round(self._login_interval_seconds * self._login_submission_interval_multiplier),
        )

    def login_submission_remaining(self) -> int:
        """Seconds left in the interval since this process's last submission."""

        last = self._last_login_submission
        if last is None or self._login_interval_seconds == 0:
            return 0
        interval = self.effective_login_submission_interval()
        remaining = math.ceil(last + interval - self._clock())
        return min(interval, max(0, remaining))

    def note_login_submission(self) -> None:
        self._last_login_submission = self._clock()
        # Sample the randomized extension for the interval that now starts. The
        # multiplier is >= 1 so the configured minimum spacing stays a hard floor,
        # while successive background submissions never repeat the same spacing.
        self._login_submission_interval_multiplier = 1.0 + (
            self._jitter_rng() * 2 * self._jitter_ratio
        )

    async def admit_login_submission(self) -> None:
        remaining = self.login_submission_remaining()
        if remaining:
            # Pacing exists only to stay clear of KORAIL's protection scoring, so the
            # deferral reuses that closed reason instead of widening the API contract.
            raise ProviderCooldownDeferred("provider_access_restricted", remaining)

    async def record_login_submission(self) -> None:
        self.note_login_submission()

    async def reset_account_gates(self) -> None:
        # An explicit account unlink removes the credentials these gates paced. The
        # next save starts from a clean admission hold, ladder rung, and submission
        # marker; only this in-memory view is cleared (production uses the Redis owner).
        async with self._lock:
            self._deadlines = {"login": 0.0, "query": 0.0}
            self._reasons = {"login": "provider_unavailable", "query": "provider_unavailable"}
            self._login_failures = 0
            self._protection_steps = {"login": 0, "query": 0}
            self._last_protection_call_ids = {"login": None, "query": None}
            self._last_login_submission = None
            self._login_submission_interval_multiplier = 1.0

    async def close(self) -> None:
        return None


# Redis TIME provides a shared UTC deadline across processes and restarts. The hash
# keeps the bounded login sequence for a day; expiry of the hold does not reset it.
# All writers update the same fixed key and preserve a longer existing deadline.
_SCRIPT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local fields = redis.call('HGETALL', KEYS[1])
local reason = 'provider_unavailable'
local deadline = 0
local count = 0
if #fields > 0 then
  if #fields ~= 6 then return redis.error_reply('invalid admission state') end
  local r = redis.call('HGET', KEYS[1], 'reason')
  local d = tonumber(redis.call('HGET', KEYS[1], 'expires_at_ms'))
  local c = tonumber(redis.call('HGET', KEYS[1], 'login_failures'))
  if (r ~= 'provider_unavailable' and r ~= 'provider_access_restricted') or
     not d or d < 0 or d % 1 ~= 0 or not c or c < 0 or c > 3 or c % 1 ~= 0 or
     d > now + 86400000 then return redis.error_reply('invalid admission state') end
  reason, deadline, count = r, d, c
end
local op = ARGV[1]
local duration = tonumber(ARGV[2])
local fresh_timer = op == 'query_restricted' and deadline <= now and count == 0
if op == 'login' then
  count = math.min(3, math.max(count + 1, tonumber(ARGV[3])))
  duration = ({300, 600, 900})[count]
elseif op == 'authenticated' then
  count = 0
elseif op == 'merge' then
  count = math.max(count, tonumber(ARGV[3]))
elseif op ~= 'read' and op ~= 'query' and op ~= 'protection' and op ~= 'query_restricted' then
  return redis.error_reply('invalid admission operation')
end
if op == 'query' or op == 'query_restricted' or op == 'login'
    or op == 'protection' or op == 'merge' then
  local candidate = now + duration * 1000
  local next_reason = 'provider_unavailable'
  if op == 'protection' or op == 'query_restricted' then
    next_reason = 'provider_access_restricted'
  end
  if op == 'merge' then
    if ARGV[4] ~= 'provider_access_restricted' and ARGV[4] ~= 'provider_unavailable' then
      return redis.error_reply('invalid admission reason')
    end
    next_reason = ARGV[4]
  end
  if candidate > deadline or
     (candidate == deadline and next_reason == 'provider_access_restricted') then
    reason, deadline = next_reason, candidate
  end
end
if op ~= 'read' then
  redis.call('HSET', KEYS[1], 'reason', reason, 'expires_at_ms', deadline, 'login_failures', count)
  redis.call('PEXPIRE', KEYS[1], 86400000)
end
-- A reset keeps the closed hash with a zero deadline. A missing key, including
-- after a store failure, must never be mistaken for an explicit release.
local result = {reason, math.max(0, math.ceil((deadline - now) / 1000)), count}
if fresh_timer then result[4] = deadline end
if op == 'read' and deadline == 0 and reason == 'provider_access_restricted' and count == 0 then
  result[4] = 0
end
return result
"""

# Returns elapsed milliseconds since the recorded submission, or -1 when none is known.
# A future timestamp (clock step) reads as zero elapsed, which keeps the floor closed.
_LOGIN_SUBMISSION_SCRIPT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
if ARGV[1] == 'record' then
  redis.call('HSET', KEYS[1], 'submitted_at_ms', now)
  redis.call('PEXPIRE', KEYS[1], 86400000)
  return 0
elseif ARGV[1] ~= 'read' then
  return redis.error_reply('invalid login submission operation')
end
local raw = redis.call('HGET', KEYS[1], 'submitted_at_ms')
if not raw then return -1 end
local last = tonumber(raw)
if not last or last < 0 or last % 1 ~= 0 then
  return redis.error_reply('invalid login submission state')
end
return math.max(0, now - last)
"""

# Consecutive protection steps survive restarts on their own fixed key so a protected
# account keeps escalating its admission hold across adapter recycling. The 7-day TTL
# bounds staleness: an old step may make one much-later protection hold longer (safe
# direction) but never admits an unverified credential.
_PROTECTION_ESCALATION_SCRIPT = """
local op = ARGV[1]
if op == 'bump' then
  local raw = redis.call('HGET', KEYS[1], 'step')
  local step = 0
  if raw then step = tonumber(raw) end
  if not step or step < 0 or step > 3 or step % 1 ~= 0 then step = 0 end
  step = math.min(3, step + 1)
  redis.call('HSET', KEYS[1], 'step', step)
  redis.call('PEXPIRE', KEYS[1], 604800000)
  return step
elseif op == 'reset' then
  redis.call('DEL', KEYS[1])
  return 0
end
return redis.error_reply('invalid protection escalation operation')
"""


class RedisProviderCooldown:
    """Persistent provider hold with fail-closed admission on any storage/schema error."""

    def __init__(
        self,
        redis: _RedisCommands,
        *,
        owns_client: bool = False,
        protection_seconds: int = DEFAULT_PROTECTION_SECONDS,
        login_submission_min_interval_seconds: int = 0,
        login_submission_jitter_ratio: float = DEFAULT_LOGIN_SUBMISSION_JITTER_RATIO,
        jitter_rng: Callable[[], float] = random.random,
    ) -> None:
        self._redis = redis
        self._owns_client = owns_client
        self._fallback = MemoryProviderCooldown(
            protection_seconds=protection_seconds,
            login_submission_min_interval_seconds=login_submission_min_interval_seconds,
            login_submission_jitter_ratio=login_submission_jitter_ratio,
            jitter_rng=jitter_rng,
        )
        # A seat-status poll must not acknowledge an unpersisted login hold.
        self._pending_merges: set[ProviderCooldownFlow] = set()
        self._last_protection_call_ids: dict[ProviderCooldownFlow, str | None] = {
            "login": None,
            "query": None,
        }
        # The last rung this process resolved for the protection ladder. It is written
        # only under self._lock together with the fallback sync in protection_detected,
        # so it always equals the rung the latest non-duplicate publish resolved (and
        # the Redis rung whenever the bump succeeded). Duplicate publishes read this
        # value instead of the fallback so a reset fallback can never degrade an
        # escalated 12h/24h hold back to the 6h floor (review r2 of t_cedde08c).
        self._protection_steps: dict[ProviderCooldownFlow, int] = {"login": 0, "query": 0}
        self._lock = asyncio.Lock()

    async def _command(
        self,
        operation: str,
        seconds: int = 0,
        *,
        flow: ProviderCooldownFlow | Literal["legacy"] = "login",
    ) -> tuple[ProviderCooldownReason, int, int, int | None]:
        key = {"login": KEY, "query": QUERY_KEY, "legacy": LEGACY_KEY}[flow]
        row: object = await asyncio.wait_for(
            self._redis.execute_command(
                "EVAL",
                _SCRIPT,
                1,
                key,
                operation,
                str(seconds),
                str(self._fallback._login_failures if flow == "login" else 0),
                self._fallback._reasons["query" if flow == "query" else "login"],
            ),
            timeout=3,
        )
        if type(row) is not list or len(row) not in (3, 4):
            raise ValueError("invalid provider cooldown record")
        timer = row[3] if len(row) == 4 else None
        reason = row[0].decode("ascii") if type(row[0]) is bytes else row[0]
        if (
            reason not in {"provider_unavailable", "provider_access_restricted"}
            or type(row[1]) is not int
            or not 0 <= row[1] <= 86400
            or type(row[2]) is not int
            or not 0 <= row[2] <= 3
            or (
                len(row) == 4
                and not (
                    type(timer) is int
                    and reason == "provider_access_restricted"
                    and row[2] == 0
                    and (
                        (operation == "read" and row[1] == 0 and timer == 0)
                        or (operation == "query_restricted" and row[1] > 0 and timer > 0)
                    )
                )
            )
        ):
            raise ValueError("invalid provider cooldown record")
        closed_reason: ProviderCooldownReason = (
            "provider_access_restricted"
            if reason == "provider_access_restricted"
            else "provider_unavailable"
        )
        return closed_reason, row[1], row[2], timer

    @overload
    async def check(self, flow: Literal["login"] = "login") -> None: ...

    @overload
    async def check(self, flow: Literal["query"]) -> Literal["query_timer_reset"] | None: ...

    async def check(
        self, flow: ProviderCooldownFlow = "login"
    ) -> Literal["query_timer_reset"] | None:
        async with self._lock:
            try:
                if flow in self._pending_merges:
                    # Merge a known minimum; never repeat the ambiguous login
                    # increment. Admission waits until this write is confirmed.
                    await self._command("merge", self._fallback.remaining(flow), flow=flow)
                reason, remaining, count, timer = await self._command("read", flow=flow)
                if not remaining and flow == "login":
                    # A hold written before the split lives on the legacy shared
                    # key. Only the login flow inherits it; query admission never
                    # reads the legacy key, so a pre-split login hold cannot defer
                    # seat queries after the split.
                    legacy_reason, legacy_remaining, _, _ = await self._command(
                        "read", flow="legacy"
                    )
                    if legacy_remaining:
                        reason, remaining = legacy_reason, legacy_remaining
            except Exception as error:  # noqa: BLE001 -- storage and schema errors deny admission, redacted.
                # Name only the closed type, like the escalation paths below: the
                # deferral alone cannot tell a down store from an ACL denial, a
                # schema error, or the 3s command timeout (t_e86b6a4a).
                logger.warning(
                    "KORAIL provider cooldown store unavailable "
                    "event=provider_cooldown_store_unavailable error_type=%s",
                    type(error).__name__,
                )
                raise ProviderCooldownDeferred(
                    "cooldown_store_unavailable", max(60, self._fallback.remaining(flow))
                ) from None
            self._pending_merges.discard(flow)
            if flow == "login":
                self._fallback._login_failures = count
            if remaining:
                raise ProviderCooldownDeferred(reason, remaining)
            if flow == "query" and timer == 0:
                self._fallback._deadlines["query"] = 0.0
                return "query_timer_reset"
            return None

    async def _observe(
        self, operation: str, seconds: int = 0, *, flow: ProviderCooldownFlow = "login"
    ) -> int | None:
        try:
            _, _, count, timer = await self._command(operation, seconds, flow=flow)
            if flow == "login":
                self._fallback._login_failures = count
            return timer
        except Exception as error:  # noqa: BLE001 -- retain the provider verdict; block the next admission.
            # Preserve the real provider failure at the caller. Storage uncertainty
            # prevents the *next* admission; it is not a fabricated skipped request.
            logger.warning(
                "KORAIL provider cooldown observation denied "
                "event=provider_cooldown_observation_denied operation=%s error_type=%s",
                operation,
                type(error).__name__,
            )
            self._pending_merges.add(flow)
            return None

    async def query_failed(
        self, duration_seconds: int = 300, *, flow: ProviderCooldownFlow = "query"
    ) -> None:
        seconds = _duration(duration_seconds, 300)
        async with self._lock:
            await self._fallback.query_failed(seconds, flow=flow)
            await self._observe("query", seconds, flow=flow)

    async def query_restricted(
        self, duration_seconds: int, *, flow: ProviderCooldownFlow = "query"
    ) -> int | None:
        seconds = _duration(duration_seconds, MINIMUM_PROTECTION_SECONDS)
        async with self._lock:
            await self._fallback.query_restricted(seconds, flow=flow)
            return await self._observe("query_restricted", seconds, flow=flow)

    async def login_failed(self, status: int | None, failure: str | None) -> None:
        if type(status) is not int or not 500 <= status <= 599 or failure != "http_error":
            return
        async with self._lock:
            await self._fallback.login_failed(status, failure)
            await self._observe("login")

    async def protection_detected(
        self, duration_seconds: int | None = None, *, flow: ProviderCooldownFlow = "login"
    ) -> None:
        # The escalation step lives in Redis so every owner process and an adapter
        # restart continue the same ladder. A storage error falls back to this
        # process's local ladder; it never shortens the hold below the base step.
        call_id = current_provider_call_id()
        duplicate = call_id is not None and call_id == self._last_protection_call_ids[flow]
        step: int | None = None
        if not duplicate:
            try:
                row: object = await asyncio.wait_for(
                    self._redis.execute_command(
                        "EVAL",
                        _PROTECTION_ESCALATION_SCRIPT,
                        1,
                        PROTECTION_ESCALATION_KEY
                        if flow == "login"
                        else QUERY_PROTECTION_ESCALATION_KEY,
                        "bump",
                    ),
                    timeout=3,
                )
                if type(row) is not int or not 1 <= row <= PROTECTION_ESCALATION_MAX_STEP:
                    raise ValueError("invalid protection escalation step")
                step = row
            except Exception as error:  # noqa: BLE001 -- escalation state unknown; hold from the local ladder.
                step = None
                # Silence here hid the 2026-12-04 ACL denial for a full day: one macro
                # verdict walked the 6h->12h->24h ladder inside a single event.
                logger.warning(
                    "KORAIL 보호 계단 상승을 저장하지 못했습니다 "
                    "event=provider_protection_escalation_denied "
                    "error_type=%s fallback=local_ladder",
                    type(error).__name__,
                )
        async with self._lock:
            if duplicate:
                # One ladder rung per provider call: a duplicate publish from another
                # call site of the same verdict merges its floor without bumping again.
                # The instance rung is the exact rung this provider call's first
                # publish resolved; a duplicate never re-reads a reset fallback and
                # never degrades an escalated 12h/24h hold back to the 6h floor.
                resolved_step = max(1, self._protection_steps[flow])
            else:
                self._last_protection_call_ids[flow] = call_id
                resolved_step = (
                    min(self._protection_steps[flow] + 1, PROTECTION_ESCALATION_MAX_STEP)
                    if step is None
                    else step
                )
            self._protection_steps[flow] = resolved_step
            seconds = self._fallback.protection_hold_seconds(
                duration_seconds, step=resolved_step, flow=flow
            )
            await self._fallback._hold_protection(flow, seconds, resolved_step)
            await self._observe("protection", seconds, flow=flow)

    async def authentication_succeeded(self) -> None:
        async with self._lock:
            await self._fallback.authentication_succeeded()
            self._last_protection_call_ids["login"] = None
            self._protection_steps["login"] = 0
            await self._observe("authenticated", flow="login")
            try:
                await asyncio.wait_for(
                    self._redis.execute_command(
                        "EVAL",
                        _PROTECTION_ESCALATION_SCRIPT,
                        1,
                        PROTECTION_ESCALATION_KEY,
                        "reset",
                    ),
                    timeout=3,
                )
            except Exception as error:  # noqa: BLE001 -- a failed reset only risks a longer later hold.
                # Persisted rungs then outlive the authentication that should have
                # cleared them; log so an ACL regression on this key cannot be silent.
                logger.warning(
                    "KORAIL 보호 계단 초기화를 저장하지 못했습니다 "
                    "event=provider_protection_escalation_reset_denied "
                    "error_type=%s",
                    type(error).__name__,
                )

    async def _login_submission_command(self, operation: str) -> int:
        row: object = await asyncio.wait_for(
            self._redis.execute_command(
                "EVAL", _LOGIN_SUBMISSION_SCRIPT, 1, LOGIN_SUBMISSION_KEY, operation
            ),
            timeout=3,
        )
        if type(row) is not int or row < -1:
            raise ValueError("invalid login submission record")
        return row

    async def admit_login_submission(self) -> None:
        interval = self._fallback.login_submission_interval_seconds
        if interval == 0:
            return
        local_remaining = self._fallback.login_submission_remaining()
        # The shared ledger is compared against the locally sampled jittered interval
        # so the randomized spacing applies to every credential-submitting process.
        effective_interval = self._fallback.effective_login_submission_interval()
        try:
            elapsed_ms = await self._login_submission_command("read")
        except Exception as error:  # noqa: BLE001 -- an unknown last submission cannot admit a login.
            logger.warning(
                "KORAIL login submission store unavailable "
                "event=provider_login_submission_store_unavailable error_type=%s",
                type(error).__name__,
            )
            raise ProviderCooldownDeferred(
                "cooldown_store_unavailable", max(60, local_remaining)
            ) from None
        shared_remaining = (
            0
            if elapsed_ms < 0
            else max(0, math.ceil((effective_interval * 1000 - elapsed_ms) / 1000))
        )
        remaining = min(effective_interval, max(local_remaining, shared_remaining))
        if remaining:
            raise ProviderCooldownDeferred("provider_access_restricted", remaining)

    async def record_login_submission(self) -> None:
        # The submission already happened; storage failure must not hide it from the
        # caller. This process still paces itself from the local fallback timestamp.
        self._fallback.note_login_submission()
        try:
            await self._login_submission_command("record")
        except Exception:  # noqa: BLE001 -- best-effort ledger write, details redacted.
            return

    async def reset_account_gates(self) -> None:
        # Unlinking the rail account discards the credentials these gates paced, so the
        # shared admission hold, escalation ladder, and submission marker are all cleared
        # in one atomic DEL. A failed DEL raises; the unlink itself already succeeded, so
        # the caller logs and swallows it and the previous hold simply stays (fail-safe).
        async with self._lock:
            await self._fallback.reset_account_gates()
            deleted: object = await asyncio.wait_for(
                self._redis.execute_command(
                    "DEL",
                    KEY,
                    QUERY_KEY,
                    LEGACY_KEY,
                    LOGIN_SUBMISSION_KEY,
                    PROTECTION_ESCALATION_KEY,
                    QUERY_PROTECTION_ESCALATION_KEY,
                    LEGACY_PROTECTION_ESCALATION_KEY,
                ),
                timeout=3,
            )
            if type(deleted) is not int or deleted < 0:
                raise ValueError("invalid provider gate reset")
            self._last_protection_call_ids = {"login": None, "query": None}
            self._protection_steps = {"login": 0, "query": 0}

    async def close(self) -> None:
        if self._owns_client:
            await self._redis.aclose()
