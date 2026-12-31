"""Exercise the actual timer Lua scripts in the disposable full-stack Redis."""

from __future__ import annotations

import asyncio
import os

from redis.asyncio import Redis

from rail_waitlist.korail_sidecar.provider_cooldown import (
    KEY as LOGIN_KEY,
)
from rail_waitlist.korail_sidecar.provider_cooldown import (
    RedisProviderCooldown,
)
from rail_waitlist.seat_status_cooldown import (
    KORAIL_BROWSER_COOLDOWN_KEY,
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    SRT_COOLDOWN_KEY,
    RedisCooldownStore,
    RedisProtectionStreakStore,
)


async def main() -> None:
    if (
        os.environ.get("ENVIRONMENT") != "test"
        or os.environ.get("TAGO_BASE_URL") != "http://e2e-fake-upstream:8001/tago"
    ):
        raise RuntimeError("requires the isolated full-stack test project")
    # The disposable project owns this database. Never follow an operator's URL,
    # clear a database, or share the worker's admission records.
    async with Redis(host="redis", db=15, decode_responses=True, socket_timeout=4) as redis:
        if await redis.dbsize():
            raise RuntimeError("the dedicated timer fixture database is not empty")
        seat = RedisCooldownStore(redis)
        gate = RedisProviderCooldown(redis)
        streak = RedisProtectionStreakStore(redis)
        await gate.login_failed(500, "http_error")
        login = await redis.hgetall(LOGIN_KEY)
        assert login
        await seat.set(SRT_COOLDOWN_KEY, "source_unavailable", 120)
        await streak.bump(ttl_seconds=300)

        deadline = await gate.query_restricted(60)
        assert deadline is not None
        await seat.publish_query_timer(60, deadline)
        revision = await seat.query_timer_revision()
        assert revision is not None
        other_tab = RedisCooldownStore(redis)
        assert await other_tab.query_timer_revision() == revision
        results = await asyncio.gather(
            seat.reset_query_timer(revision), other_tab.reset_query_timer(revision)
        )
        assert sorted(results) == [False, True]
        assert await gate.check("query") == "query_timer_reset"
        assert await other_tab.get(KORAIL_BROWSER_COOLDOWN_KEY) is None
        assert await redis.hgetall(LOGIN_KEY) == login
        assert await seat.get(SRT_COOLDOWN_KEY) is not None
        assert await streak.get() == 1

        deadline = await gate.query_restricted(120)
        assert deadline is not None
        await seat.publish_query_timer(120, deadline)
        current = await seat.query_timer_revision()
        assert current and current != revision
        assert not await other_tab.reset_query_timer(revision)
        await seat.set(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY, "source_unavailable", 30)
        assert await seat.query_timer_revision() is None
        assert not await other_tab.reset_query_timer(current)
        assert await seat.get(KORAIL_BROWSER_COOLDOWN_KEY) is not None
    print("Query timer isolation and concurrent reset verified")


if __name__ == "__main__":
    asyncio.run(main())
