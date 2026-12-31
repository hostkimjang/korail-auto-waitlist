from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from .korail_sidecar.provider_cooldown import QUERY_KEY
from .timetable_management.schemas import SeatAvailabilityNotObservedReason

KORAIL_BROWSER_COOLDOWN_KEY = "korail-browser"
KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY = "korail-browser-outage"
KORAIL_BROWSER_PROTECTION_STREAK_KEY = "korail-browser"
SRT_COOLDOWN_KEY = "srt"
_TIMER_KEY = "rail-waitlist:seat-status:app-timer:korail-browser"

# Keep the ordinary cooldown value readable across an upgrade or rollback. The
# short-lived companion is created only for an unambiguous, app-owned timer.
_PUBLISH_QUERY_TIMER = """
local previous = redis.call('PTTL', KEYS[1])
local ttl = tonumber(ARGV[1]) * 1000
if previous == -2 then
  redis.call('SET', KEYS[1], 'provider_access_restricted', 'PX', ttl)
  redis.call('SET', KEYS[2], ARGV[2], 'PX', ttl)
else
  redis.call('DEL', KEYS[2])
  if previous >= 0 and previous < ttl then redis.call('PEXPIRE', KEYS[1], ttl) end
end
"""

# Read and reset use the same checks. No application process can swap in a new
# timer, outage or provider deadline between the comparison and the two releases.
_QUERY_TIMER = """
if redis.call('EXISTS', KEYS[3]) ~= 0 then return false end
local marker = redis.call('GET', KEYS[2])
if not marker then return false end
local revision, deadline = string.match(marker, '^([0-9a-f]+):(%d+)$')
if not revision or #revision ~= 32 or not deadline then return false end
if redis.call('GET', KEYS[1]) ~= 'provider_access_restricted'
    or redis.call('PTTL', KEYS[1]) <= 0
    or redis.call('PEXPIRETIME', KEYS[1]) ~= redis.call('PEXPIRETIME', KEYS[2])
    or redis.call('HLEN', KEYS[4]) ~= 3
    or redis.call('HGET', KEYS[4], 'reason') ~= 'provider_access_restricted'
    or redis.call('HGET', KEYS[4], 'login_failures') ~= '0'
    or redis.call('HGET', KEYS[4], 'expires_at_ms') ~= deadline then return false end
if ARGV[1] == 'read' then return revision end
if ARGV[1] ~= 'reset' or ARGV[2] ~= revision then return false end
redis.call('HSET', KEYS[4], 'expires_at_ms', 0)
redis.call('DEL', KEYS[1], KEYS[2])
return revision
"""


@dataclass(frozen=True)
class ProviderCooldown:
    reason: SeatAvailabilityNotObservedReason
    retry_after_seconds: int


class CooldownStore(Protocol):
    async def get(self, provider: str) -> ProviderCooldown | None: ...

    async def set(
        self,
        provider: str,
        reason: SeatAvailabilityNotObservedReason,
        duration_seconds: int,
    ) -> None: ...


@runtime_checkable
class QueryTimerStore(Protocol):
    """Only stores with an atomic link to the browser's query hold can offer a reset."""

    async def publish_query_timer(self, seconds: int, deadline_ms: int) -> None: ...

    async def query_timer_revision(self) -> str | None: ...

    async def reset_query_timer(self, revision: str) -> bool: ...


class MemoryCooldownStore:
    def __init__(self, monotonic=time.monotonic) -> None:
        self._monotonic = monotonic
        self._records: dict[str, tuple[float, SeatAvailabilityNotObservedReason]] = {}

    async def get(self, provider: str) -> ProviderCooldown | None:
        record = self._records.get(provider)
        if record is None:
            return None
        expires_at, reason = record
        remaining = math.ceil(expires_at - self._monotonic())
        if remaining <= 0:
            self._records.pop(provider, None)
            return None
        return ProviderCooldown(reason=reason, retry_after_seconds=remaining)

    async def set(
        self,
        provider: str,
        reason: SeatAvailabilityNotObservedReason,
        duration_seconds: int,
    ) -> None:
        self._records[provider] = (self._monotonic() + duration_seconds, reason)


class RedisCooldownStore:
    """Redis-backed provider hold with an in-process fallback for Redis outages."""

    def __init__(self, redis: Redis, fallback: CooldownStore | None = None) -> None:
        self._redis = redis
        self._fallback = fallback or MemoryCooldownStore()

    @staticmethod
    def _key(provider: str) -> str:
        return f"rail-waitlist:seat-status:cooldown:{provider}"

    async def get(self, provider: str) -> ProviderCooldown | None:
        try:
            async with self._redis.pipeline(transaction=False) as pipeline:
                pipeline.get(self._key(provider))
                pipeline.pttl(self._key(provider))
                raw_reason, ttl_ms = await pipeline.execute()
            if raw_reason is None or int(ttl_ms) < 0:
                return None
            reason = str(raw_reason)
            if reason not in {"provider_access_restricted", "source_unavailable"}:
                return None
            return ProviderCooldown(
                reason=reason,
                retry_after_seconds=max(1, (int(ttl_ms) + 999) // 1000),
            )
        except RedisError:
            return await self._fallback.get(provider)

    async def set(
        self,
        provider: str,
        reason: SeatAvailabilityNotObservedReason,
        duration_seconds: int,
    ) -> None:
        await self._fallback.set(provider, reason, duration_seconds)
        try:
            if provider == KORAIL_BROWSER_COOLDOWN_KEY:
                async with self._redis.pipeline(transaction=True) as pipeline:
                    pipeline.set(self._key(provider), reason, ex=duration_seconds)
                    pipeline.delete(_TIMER_KEY)
                    await pipeline.execute()
            else:
                await self._redis.set(self._key(provider), reason, ex=duration_seconds, nx=False)
        except RedisError:
            return

    async def publish_query_timer(self, seconds: int, deadline_ms: int) -> None:
        await self._fallback.set(KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", seconds)
        try:
            await self._redis.execute_command(
                "EVAL",
                _PUBLISH_QUERY_TIMER,
                2,
                self._key(KORAIL_BROWSER_COOLDOWN_KEY),
                _TIMER_KEY,
                seconds,
                f"{uuid4().hex}:{deadline_ms}",
            )
        except RedisError:
            # A timer that could not be linked still needs its full ordinary hold.
            await self.set(KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", seconds)

    async def _query_timer(self, operation: str, revision: str = "") -> str | None:
        result = await self._redis.execute_command(
            "EVAL",
            _QUERY_TIMER,
            4,
            self._key(KORAIL_BROWSER_COOLDOWN_KEY),
            _TIMER_KEY,
            self._key(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY),
            QUERY_KEY,
            operation,
            revision,
        )
        return result if isinstance(result, str) else None

    async def query_timer_revision(self) -> str | None:
        try:
            return await self._query_timer("read")
        except RedisError:
            return None

    async def reset_query_timer(self, revision: str) -> bool:
        return await self._query_timer("reset", revision) == revision


class ProtectionStreakStore(Protocol):
    """연속 거부 카운터(람프 단계)의 저장소 계약 — 카드 t_a7df7e15.

    워커는 셀러리 스윕마다 새 쿼리 런타임을 만든다. 카운터가 프로세스 메모리에
    있으면 매 스윕이 베이스 홀드로 리셋돼 램프가 무효화됐다(t_11786671 인계 ②
    포렌식: 거부 728건의 강제 재시도 간격 중앙값 64.1초). 공유 스토어가 스윕·
    프로세스 경계를 넘어 적산을 유지하고, 성공 관측 시 리셋한다.
    """

    async def get(self) -> int: ...

    async def bump(self, *, ttl_seconds: int) -> int: ...

    async def reset(self) -> None: ...


class MemoryProtectionStreakStore:
    """TTL 만료 창을 갖는 프로세스 로컬 카운터 — 기본 폴백과 테스트 대역용."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._count = 0
        self._expires_at: float | None = None

    def _drop_if_expired(self) -> None:
        if self._expires_at is not None and self._monotonic() >= self._expires_at:
            self._count = 0
            self._expires_at = None

    async def get(self) -> int:
        self._drop_if_expired()
        return self._count

    async def bump(self, *, ttl_seconds: int) -> int:
        self._drop_if_expired()
        self._count += 1
        self._expires_at = self._monotonic() + ttl_seconds
        return self._count

    async def reset(self) -> None:
        self._count = 0
        self._expires_at = None


class RedisProtectionStreakStore:
    """Redis 등재 연속 거부 카운터 — Redis 장애용 프로세스 로컬 미러를 동반한다.

    - 키 ``rail-waitlist:seat-status:protection-streak:korail-browser``: 쿨다운
      홀드(``…:cooldown:``)와 별도 네임스페이스. 값은 정수 카운터이고 TTL은
      거부마다 갱신되는 슬라이딩 창(protection_streak_ttl_seconds)이다.
    - 안전 방향: Redis 오류 중에도 미러가 카운팅을 이어간다 — 장애 창에 램프가
      베이스로 초기화돼 과잉 조회로 회귀하는 것(과잉 반복 금지)을 막는다.
      Redis 복원 시 권위는 Redis 값으로 되돌아간다(장애 중 유실분은 이후 다시 쌓인다).
    - 해석 불가 값(외부 오염)은 0으로 강등한다 — 오염이 과잉 서리를 유발하지
      않도록 fail-closed로 베이스 램프부터 다시 시작한다.
    """

    def __init__(
        self,
        redis: Redis,
        *,
        key: str = KORAIL_BROWSER_PROTECTION_STREAK_KEY,
        fallback: ProtectionStreakStore | None = None,
    ) -> None:
        self._redis = redis
        self._key = f"rail-waitlist:seat-status:protection-streak:{key}"
        self._fallback: ProtectionStreakStore = fallback or MemoryProtectionStreakStore()

    async def get(self) -> int:
        try:
            raw = await self._redis.get(self._key)
        except RedisError:
            return await self._fallback.get()
        if raw is None:
            return 0
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 0

    async def bump(self, *, ttl_seconds: int) -> int:
        # 미러를 먼저 갱신한다 — Redis 쓰기 실패 시에도 로컬 카운팅이 단절되지 않게.
        await self._fallback.bump(ttl_seconds=ttl_seconds)
        try:
            async with self._redis.pipeline(transaction=True) as pipeline:
                pipeline.incr(self._key)
                pipeline.expire(self._key, ttl_seconds)
                count, _ttl = await pipeline.execute()
            return max(0, int(count))
        except RedisError:
            return await self._fallback.get()

    async def reset(self) -> None:
        await self._fallback.reset()
        try:
            await self._redis.delete(self._key)
        except RedisError:
            return
