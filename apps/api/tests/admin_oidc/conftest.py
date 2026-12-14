from __future__ import annotations

import asyncio
import secrets

import pytest

from rail_waitlist.config import Settings, get_settings

from .support import BASE, ORIGIN, FakeProvider, Flows, configuration


@pytest.fixture
def oidc(monkeypatch):
    settings = Settings(**configuration())
    for field in configuration():
        monkeypatch.setattr(get_settings(), field, getattr(settings, field))
    return get_settings()


def install_provider(settings, app, monkeypatch):
    from rail_waitlist.admin_auth import oidc_provider

    provider = FakeProvider(settings)
    monkeypatch.setattr(oidc_provider, "fetch_object", provider.fetch)
    monkeypatch.setattr(oidc_provider, "discovery", oidc_provider.Discovery())
    monkeypatch.setattr(oidc_provider, "signing_keys", oidc_provider.SigningKeys())
    monkeypatch.setattr(app.state, "seat_status_redis", Flows())
    return provider


@pytest.fixture
async def realm(oidc, app, monkeypatch):
    from rail_waitlist.admin_auth.oidc_sessions import initialize_policy

    async with app.state.test_session_factory() as session:
        await initialize_policy(session, oidc)
    return install_provider(oidc, app, monkeypatch)


@pytest.fixture
async def local_admin(public_client, app, monkeypatch):
    settings = Settings(**configuration())
    for field in ("auth_allowed_origins", "auth_session_secret", "secret_encryption_key"):
        monkeypatch.setattr(get_settings(), field, getattr(settings, field))
    password = secrets.token_urlsafe()
    result = await public_client.post(
        BASE + "/register",
        headers={"Origin": ORIGIN},
        json={"username": "admin", "password": password},
    )
    assert result.status_code == 200
    provider = install_provider(settings, app, monkeypatch)

    async def lookup(*args, **kwargs):
        return [(2, 1, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    return provider, password
