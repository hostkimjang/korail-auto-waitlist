from __future__ import annotations

from redis.exceptions import RedisError

from rail_waitlist.seat_status_cooldown import (
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    KORAIL_BROWSER_PROTECTION_STREAK_KEY,
    MemoryCooldownStore,
    MemoryProtectionStreakStore,
    RedisCooldownStore,
    RedisProtectionStreakStore,
)


class FakePipeline:
    def __init__(self, redis) -> None:
        self.redis = redis
        self.key = ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def get(self, key):
        self.key = key
        return self

    def pttl(self, key):
        self.key = key
        return self

    async def execute(self):
        return [self.redis.values.get(self.key), self.redis.ttls.get(self.key, -2)]


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    async def set(self, key, value, *, ex, nx):
        self.values[key] = value
        self.ttls[key] = ex * 1000
        return True


async def test_redis_cooldown_is_visible_to_a_new_store_instance() -> None:
    redis = FakeRedis()
    first = RedisCooldownStore(redis)
    second = RedisCooldownStore(redis)

    await first.set("korail", "provider_access_restricted", 300)
    recovered = await second.get("korail")

    assert recovered is not None
    assert recovered.reason == "provider_access_restricted"
    assert recovered.retry_after_seconds == 300


async def test_unknown_redis_reason_is_ignored_fail_closed() -> None:
    redis = FakeRedis()
    redis.values["rail-waitlist:seat-status:cooldown:korail"] = "raw-provider-body"
    redis.ttls["rail-waitlist:seat-status:cooldown:korail"] = 30
    assert await RedisCooldownStore(redis).get("korail") is None


async def test_positive_fraction_of_a_second_never_releases_a_hold_early() -> None:
    now = 100.0
    local = MemoryCooldownStore(lambda: now)
    await local.set("korail", "provider_access_restricted", 2)
    now += 1.99
    hold = await local.get("korail")
    assert hold is not None and hold.retry_after_seconds == 1
    now = 102.0
    assert await local.get("korail") is None

    redis = FakeRedis()
    store = RedisCooldownStore(redis)
    await store.set("korail", "provider_access_restricted", 2)
    for milliseconds, expected in [(1001, 2), (50, 1), (0, 1)]:
        redis.ttls["rail-waitlist:seat-status:cooldown:korail"] = milliseconds
        hold = await store.get("korail")
        assert hold is not None and hold.retry_after_seconds == expected
    redis.ttls["rail-waitlist:seat-status:cooldown:korail"] = -2
    assert await store.get("korail") is None


async def test_korail_outage_hold_is_visible_to_a_new_store_instance() -> None:
    redis = FakeRedis()

    await RedisCooldownStore(redis).set(
        KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
        "source_unavailable",
        300,
    )
    recovered = await RedisCooldownStore(redis).get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY)

    assert recovered is not None
    assert (recovered.reason, recovered.retry_after_seconds) == ("source_unavailable", 300)


class FakeStreakPipeline:
    def __init__(self, redis: "FakeStreakRedis") -> None:
        self._redis = redis
        self._ops: list[tuple[str, str, int]] = []

    async def __aenter__(self) -> "FakeStreakPipeline":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def incr(self, key: str) -> "FakeStreakPipeline":
        self._ops.append(("incr", key, 0))
        return self

    def expire(self, key: str, seconds: int) -> "FakeStreakPipeline":
        self._ops.append(("expire", key, seconds))
        return self

    async def execute(self) -> list[object]:
        results: list[object] = []
        for operation, key, seconds in self._ops:
            self._redis.fail_if_outage()
            if operation == "incr":
                current = self._redis.values.get(key)
                value = (current if isinstance(current, int) else 0) + 1
                self._redis.values[key] = value
                results.append(value)
            else:
                self._redis.ttls[key] = seconds
                results.append(True)
        return results


class FakeStreakRedis:
    """연속 거부 카운터 스토어용 최소 Redis 대역 — INCR/EXPIRE/GET/DELETE만 따른다."""

    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.ttls: dict[str, int] = {}
        self.deleted: list[str] = []
        self.outage = False

    def fail_if_outage(self) -> None:
        if self.outage:
            raise RedisError("simulated redis outage")

    async def get(self, key: str) -> object:
        self.fail_if_outage()
        return self.values.get(key)

    async def delete(self, key: str) -> int:
        self.fail_if_outage()
        self.deleted.append(key)
        self.values.pop(key, None)
        self.ttls.pop(key, None)
        return 1

    def pipeline(self, transaction: bool = False) -> FakeStreakPipeline:
        assert transaction is True, "bump은 원자적 트랜잭션 파이프라인을 사용해야 한다"
        return FakeStreakPipeline(self)


def streak_full_key() -> str:
    return f"rail-waitlist:seat-status:protection-streak:{KORAIL_BROWSER_PROTECTION_STREAK_KEY}"


# 문서(CHECKLIST 운영 확인 행·OPERATIONS·POLICY)와 RedisProtectionStreakStore
# docstring이 명시하는 풀 키 리터럴 — 상수에서 파생하지 않고 하드코딩한다.
# 상수 오타는 파생 헬퍼(streak_full_key)를 통과하므로 리터럴 대조로만 잡힌다.
DOCUMENTED_STREAK_FULL_KEY = "rail-waitlist:seat-status:protection-streak:korail-browser"


async def test_protection_streak_writes_the_documented_full_key_literal() -> None:
    # 재발 방지 핀(카드 t_54fd4716): 실제로 기록되는 풀 키가 문서 계약 리터럴과
    # 일치해야 한다. 수정 전 상수("korail...reak")에서는 실패한다.
    redis = FakeStreakRedis()
    store = RedisProtectionStreakStore(redis)

    await store.bump(ttl_seconds=1200)

    assert list(redis.values) == [DOCUMENTED_STREAK_FULL_KEY]
    assert redis.ttls[DOCUMENTED_STREAK_FULL_KEY] == 1200


async def test_protection_streak_is_visible_to_a_new_store_instance() -> None:
    # 워커 스윕·프로세스 재시작이 이어져도 적산 카운터가 살아 있어야 램프가 실효된다.
    redis = FakeStreakRedis()
    first = RedisProtectionStreakStore(redis)
    second = RedisProtectionStreakStore(redis)

    assert await first.bump(ttl_seconds=1200) == 1
    assert await first.bump(ttl_seconds=1200) == 2
    assert await second.get() == 2
    assert redis.ttls[streak_full_key()] == 1200


async def test_protection_streak_reset_clears_the_persisted_counter() -> None:
    redis = FakeStreakRedis()
    store = RedisProtectionStreakStore(redis)

    await store.bump(ttl_seconds=1200)
    await store.reset()

    assert redis.deleted == [streak_full_key()]
    assert await store.get() == 0
    # 리셋 뒤 첫 거부는 베이스부터 — 새 카운트가 1에서 다시 시작한다.
    assert await store.bump(ttl_seconds=1200) == 1


async def test_protection_streak_redis_outage_falls_back_to_memory_counting() -> None:
    # Redis 장애 중에도 로컬 미러가 카운트를 이어간다 — 장애 창에 램프가 베이스로
    # 초기화돼 과잉 조회로 되돌아가는 것(과잉 반복 금지 원칙)을 막는 안전 방향이다.
    redis = FakeStreakRedis()
    redis.outage = True
    store = RedisProtectionStreakStore(redis)

    assert await store.bump(ttl_seconds=1200) == 1
    assert await store.bump(ttl_seconds=1200) == 2
    assert await store.get() == 2

    await store.reset()
    assert await store.get() == 0


async def test_protection_streak_garbage_value_falls_back_to_base_fail_closed() -> None:
    redis = FakeStreakRedis()
    redis.values[streak_full_key()] = "not-a-counter"
    store = RedisProtectionStreakStore(redis)

    # 해석 불가 값은 0(베이스 램프)으로 강등 — 외부 오염이 과잉 서리를 유발하지 않는다.
    assert await store.get() == 0


async def test_memory_protection_streak_expires_after_the_ttl_window() -> None:
    # 영속 카운터의 백스톱: 마지막 거부 후 TTL 창 동안만 유효하다 — 조용한 기간이
    # 길어지면 에피소드가 끝난 것으로 보고 다음 거부는 베이스부터 다시 시작한다.
    clock = [1000.0]
    store = MemoryProtectionStreakStore(monotonic=lambda: clock[0])

    assert await store.bump(ttl_seconds=600) == 1
    clock[0] += 601.0
    assert await store.get() == 0
    assert await store.bump(ttl_seconds=600) == 1
    await store.reset()
    assert await store.get() == 0
