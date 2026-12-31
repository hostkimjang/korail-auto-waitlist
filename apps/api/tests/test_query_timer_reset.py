from __future__ import annotations

import time
from unittest.mock import AsyncMock

import httpx2
import pytest
from redis.exceptions import RedisError

from rail_waitlist.korail_sidecar.client import HttpBrowserAdapterTransport, _AdapterFailure
from rail_waitlist.korail_sidecar.provider_cooldown import MemoryProviderCooldown
from rail_waitlist.provider_adapters.korail_browser_query_runtime import KorailBrowserQueryRuntime
from rail_waitlist.seat_status_cooldown import (
    KORAIL_BROWSER_COOLDOWN_KEY,
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    MemoryCooldownStore,
    MemoryProtectionStreakStore,
)

STATUS = "/api/v1/seat-status/status"
RESET = "/api/v1/seat-status/korail/reset-timer"
REVISION = "a" * 32


class TimerStore(MemoryCooldownStore):
    def __init__(self):
        super().__init__()
        self.publish_query_timer = AsyncMock()
        self.query_timer_revision = AsyncMock(return_value=REVISION)
        self.reset_query_timer = AsyncMock(return_value=True)


@pytest.fixture
async def timer(app):
    store = TimerStore()
    await store.set(KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", 120)
    app.state.korail_provider_cooldown = MemoryProviderCooldown()
    app.state.korail_browser_seat_source.enabled = True
    app.state.seat_status_cooldown_store = store
    return store


async def test_timer_is_an_authenticated_csrf_protected_mutation(timer, client, public_client):
    payload = {"revision": REVISION}
    assert (await public_client.post(RESET, json=payload)).status_code == 401
    missing = await client.post(RESET, json=payload, headers={"X-CSRF-Token": ""})
    assert missing.status_code == 403
    untrusted = await client.post(RESET, json=payload, headers={"Origin": "https://invalid.test"})
    assert untrusted.status_code == 403
    for invalid in ({}, {"revision": "invalid"}, {**payload, "provider": "srt"}):
        assert (await client.post(RESET, json=invalid)).status_code == 422
    timer.reset_query_timer.assert_not_awaited()


async def test_timer_revision_is_required_and_never_enables_login_or_search(app, timer, client):
    source = app.state.korail_browser_seat_source
    source.search_timetable = AsyncMock()
    source.verify_login = AsyncMock()
    await app.state.korail_provider_cooldown.login_failed(500, "http_error")
    korail, srt = (await client.get(STATUS)).json()
    assert korail["reset_revision"] == REVISION
    assert "reset_revision" not in srt
    response = await client.post(RESET, json={"revision": REVISION})
    assert response.status_code == 204 and response.content == b""
    assert response.headers["Cache-Control"] == "no-store"
    timer.reset_query_timer.assert_awaited_once_with(REVISION)
    assert app.state.korail_provider_cooldown.remaining("login") > 0
    source.search_timetable.assert_not_awaited()
    source.verify_login.assert_not_awaited()


async def test_newer_timer_and_storage_failure_cannot_be_reported_as_released(timer, client):
    timer.reset_query_timer.return_value = False
    assert (await client.post(RESET, json={"revision": "b" * 32})).status_code == 409
    timer.reset_query_timer.side_effect = RedisError()
    assert (await client.post(RESET, json={"revision": REVISION})).status_code == 503
    assert (await client.get(STATUS)).json()[0]["state"] == "cooldown"


async def test_outage_and_unknown_holds_do_not_offer_reset(app, timer, client):
    await timer.set(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY, "source_unavailable", 30)
    assert "reset_revision" not in (await client.get(STATUS)).json()[0]
    timer.query_timer_revision.assert_not_awaited()
    await app.state.korail_provider_cooldown.query_failed()
    assert (await client.post(RESET, json={"revision": REVISION})).status_code == 409
    app.state.korail_browser_seat_source.enabled = False
    assert (await client.post(RESET, json={"revision": REVISION})).status_code == 409
    timer.reset_query_timer.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "headers", "expiry", "eligible"),
    [
        (423, {}, 1234567890123, True),
        (423, {"Retry-After": "90"}, 1234567890123, False),
        (423, {}, True, False),
        (423, {}, None, False),
        (403, {}, 1234567890123, False),
        (429, {}, 1234567890123, False),
    ],
)
def test_only_trusted_untimed_adapter_evidence_links_the_two_timers(
    status, headers, expiry, eligible
):
    body = {"reason": "provider_access_restricted", "app_timer_deadline_ms": expiry}
    response = httpx2.Response(status, headers=headers, json={"detail": body})
    assert HttpBrowserAdapterTransport._app_timer_deadline(response) == (
        expiry if eligible else None
    )


async def test_app_timer_preserves_the_backoff_ladder_and_does_not_own_rate_limits():
    store = TimerStore()
    streak = MemoryProtectionStreakStore()
    runtime = KorailBrowserQueryRuntime(protection_streak=streak)

    async def publish(error):
        await runtime.open_cooldown(
            error,
            ("origin", "destination", "date", "start", "end", 1),
            monotonic=time.monotonic,
            cooldown_store=lambda: store,
            rate_limit_seconds=lambda: 300,
            protection_seconds=lambda: 60,
        )

    failure = _AdapterFailure(
        "provider_access_restricted", protection=True, app_timer_deadline_ms=1234567890123
    )
    await publish(failure)
    store.publish_query_timer.assert_awaited_once_with(60, 1234567890123)
    await publish(failure)
    store.publish_query_timer.assert_awaited_with(120, 1234567890123)
    assert await streak.get() == 2
    await publish(_AdapterFailure("provider_access_restricted", rate_limited=True))
    assert store.publish_query_timer.await_count == 2
    assert (await store.get(KORAIL_BROWSER_COOLDOWN_KEY)).retry_after_seconds == 300
