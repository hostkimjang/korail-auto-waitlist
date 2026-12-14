"""SSO sessions must be revocable even if a provider or refresh worker disappears."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from rail_waitlist.admin_auth import oidc_provider, oidc_sessions
from rail_waitlist.admin_auth.models import AdminSession
from rail_waitlist.admin_auth.oidc_tokens import OidcDenied

from .support import BASE, ORIGIN, expire


async def assert_revoked(app):
    async with app.state.test_session_factory() as session:
        record = await session.scalar(select(AdminSession))
        assert record.revoked_at is not None
        assert record.refresh_ciphertext is None


async def test_logout_does_not_need_a_working_provider(public_client, app, realm, monkeypatch):
    await realm.login(public_client)
    await expire(app)
    calls = 0

    async def unavailable(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise OidcDenied

    monkeypatch.setattr(oidc_provider, "exchange", unavailable)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": public_client.cookies.get("rail_csrf")}
    url = BASE + "/logout"
    for invalid in ({"Origin": ORIGIN}, headers | {"Origin": "https://other.invalid"}):
        assert (await public_client.post(url, headers=invalid)).status_code == 403
    response = await public_client.post(url, headers=headers)
    assert response.status_code == 204
    assert calls == 0
    assert "rail_admin_session" not in public_client.cookies
    assert "rail_csrf" not in public_client.cookies
    await assert_revoked(app)


async def test_logout_during_refresh_cannot_restore_a_session(public_client, app, realm):
    await realm.login(public_client)
    await expire(app)
    realm.barrier = asyncio.Event()
    pending = asyncio.create_task(public_client.get(BASE + "/status"))
    try:
        async with asyncio.timeout(3):
            while realm.calls < 2:
                await asyncio.sleep(0.01)
            headers = {"Origin": ORIGIN, "X-CSRF-Token": public_client.cookies.get("rail_csrf")}
            response = await public_client.post(BASE + "/logout", headers=headers)
            assert response.status_code == 204
    finally:
        realm.barrier.set()
        result = await pending
    assert not result.json()["authenticated"]
    await assert_revoked(app)


@pytest.mark.parametrize("restart", [False, True])
async def test_abandoned_refresh_is_revoked_without_reusing_a_grant(
    public_client, app, realm, restart
):
    await realm.login(public_client)
    async with app.state.test_session_factory() as session:
        record = await session.scalar(select(AdminSession))
        record.verify_before = datetime.now(UTC) - timedelta(minutes=1)
        record.refresh_ciphertext = "rotating"
        await session.commit()
        if restart:
            await oidc_sessions.initialize_policy(session, realm.settings)
    if not restart:
        async with asyncio.timeout(3):
            response = await public_client.get(BASE + "/sso/settings")
            assert response.status_code == 401
    await assert_revoked(app)
    assert realm.calls == 1


@pytest.mark.parametrize("error", [asyncio.CancelledError, RuntimeError])
async def test_interrupted_refresh_releases_claim(public_client, app, realm, monkeypatch, error):
    await realm.login(public_client)
    await expire(app)

    async def interrupted(*args, **kwargs):
        raise error

    monkeypatch.setattr(oidc_provider, "exchange", interrupted)
    async with app.state.test_session_factory() as session:
        record = await session.scalar(select(AdminSession))
        with pytest.raises(error):
            await oidc_sessions.revalidate(session, record, realm.settings)
    await assert_revoked(app)


async def test_new_worker_does_not_revoke_an_active_refresh_after_idle(public_client, app, realm):
    await realm.login(public_client)
    async with app.state.test_session_factory() as session:
        record = await session.scalar(select(AdminSession))
        record.verify_before = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    realm.barrier = asyncio.Event()
    pending = asyncio.create_task(public_client.get(BASE + "/status"))
    try:
        async with asyncio.timeout(3):
            while realm.calls < 2:
                await asyncio.sleep(0.01)
            async with app.state.test_session_factory() as session:
                await oidc_sessions.initialize_policy(session, realm.settings)
    finally:
        realm.barrier.set()
        result = await pending
    assert result.json()["authenticated"]
    assert realm.calls == 2


@pytest.mark.parametrize("delayed", ["cleanup", "completion"])
async def test_late_worker_cannot_overwrite_a_newer_claim(
    public_client, app, realm, monkeypatch, delayed
):
    await realm.login(public_client)
    await expire(app)
    factory = app.state.test_session_factory

    async def next_claim():
        # Model a second worker claiming a replacement grant before the old worker's write.
        async with factory() as session:
            record = await session.scalar(select(AdminSession))
            assert record.refresh_ciphertext == "rotating"
            record.verify_before = datetime.now(UTC)
            await session.commit()

    if delayed == "cleanup":
        async with factory() as session:
            record = await session.scalar(select(AdminSession))
            record.refresh_ciphertext = "rotating"
            record.verify_before = datetime.now(UTC) - timedelta(minutes=1)
            await session.commit()
        cleanup = oidc_sessions._revoke_claim

        async def delayed_cleanup(*args, **kwargs):
            await next_claim()
            await cleanup(*args, **kwargs)

        monkeypatch.setattr(oidc_sessions, "_revoke_claim", delayed_cleanup)
    else:
        exchange = oidc_provider.exchange

        async def delayed_exchange(*args, **kwargs):
            result = await exchange(*args, **kwargs)
            await next_claim()
            return result

        monkeypatch.setattr(oidc_provider, "exchange", delayed_exchange)

    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]
    async with factory() as session:
        current = await session.scalar(select(AdminSession))
        assert current.revoked_at is None
        assert current.refresh_ciphertext == "rotating"
