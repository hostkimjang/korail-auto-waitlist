from __future__ import annotations

import asyncio
import secrets

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError
from sqlalchemy import select

from rail_waitlist.admin_auth.models import AdminAccount, AdminSession
from rail_waitlist.admin_auth.oidc_tokens import LOGOUT_EVENT
from rail_waitlist.config import Settings, get_settings

from .support import BASE, CALLBACK, ISSUER, ORIGIN, configuration, expire


@pytest.mark.parametrize(
    "change",
    [
        {"auth_mode": "unknown"},
        {"oidc_issuer_url": "http://sso.example.org/realms/rail"},
        {"oidc_redirect_uri": "https://other.example.org" + CALLBACK},
        {"oidc_admin_subject": ""},
        {"oidc_client_secret": ""},
        {"oidc_issuer_url": ISSUER + "?foo=bar"},
        {"auth_cookie_secure": False},
    ],
)
def test_invalid_oidc_configuration_is_rejected(change):
    with pytest.raises(ValidationError):
        Settings(**(configuration() | change))


async def test_oidc_closes_local_entry_points(public_client, oidc):
    result = await public_client.get(BASE + "/status")
    assert result.json()["registration_allowed"] is False
    assert result.json()["auth_mode"] == "oidc"
    for path in ("/login", "/register"):
        response = await public_client.post(
            BASE + path,
            headers={"origin": ORIGIN},
            json={"username": "admin", "password": secrets.token_urlsafe()},
        )
        assert response.status_code == 403
    assert (await public_client.post(BASE + "/oidc/start")).status_code == 403


async def test_local_session_is_invalid_after_switch(client, monkeypatch):
    assert (await client.get("/api/v1/providers")).status_code == 200
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setitem(get_settings().__dict__, "auth_mode", "oidc")
    assert (await client.get("/api/v1/providers")).status_code == 401


async def test_es512_browser_binding_one_use_csrf_and_rotation(public_client, app, realm):
    params = await realm.begin(public_client)
    browser = public_client.cookies.get("__Host-rail_oidc")
    public_client.cookies.clear()
    failed = await public_client.get(CALLBACK, params=params)
    assert failed.headers["location"] == "/?login=failed" and realm.calls == 0
    public_client.cookies.set("__Host-rail_oidc", browser)
    success = await public_client.get(CALLBACK, params=params)
    assert success.headers["location"] == "/"
    assert "SameSite=strict" in success.headers["set-cookie"]
    assert success.headers["cache-control"] == "no-store"
    assert realm.grant not in str(success.headers)
    replay = await public_client.get(CALLBACK, params=params)
    assert replay.headers["location"] == "/?login=failed" and realm.calls == 1
    async with app.state.test_session_factory() as db:
        record = await db.scalar(select(AdminSession))
        assert record.refresh_ciphertext and realm.grant not in record.refresh_ciphertext
        assert (await db.scalar(select(AdminAccount))).password_hash is None
    await expire(app)
    results = await asyncio.gather(*(public_client.get(BASE + "/status") for _ in range(5)))
    assert all(result.json()["authenticated"] for result in results)
    assert realm.calls == 2
    assert (
        await public_client.post(BASE + "/logout", headers={"Origin": ORIGIN})
    ).status_code == 403
    headers = {"Origin": ORIGIN, "X-CSRF-Token": public_client.cookies.get("rail_csrf")}
    assert (await public_client.post(BASE + "/logout", headers=headers)).status_code == 204
    async with app.state.test_session_factory() as db:
        assert (await db.scalar(select(AdminSession))).refresh_ciphertext is None


@pytest.mark.parametrize(
    "changes",
    [
        {"groups": []},
        {"groups": ["/other/railwait_admin"]},
        {"groups": ["railwait_admin"]},
        {"groups": "/railwait_admin"},
        {"groups": ["/railwait_admin", 42]},
        {"groups": None},
        {"sub": "another-person"},
        {"typ": "Bearer"},
        {"azp": "other"},
        {"aud": ["other", "railwait"]},
        {"iss": "https://wrong.invalid"},
        {"nonce": "different"},
        {"exp": 1},
        {"iat": True},
        {"sid": None},
    ],
)
async def test_invalid_claims_never_issue_session(public_client, realm, changes):
    realm.updates = changes
    response = await realm.login(public_client)
    assert response.headers["location"] == "/?login=failed"
    assert "rail_admin_session" not in public_client.cookies


@pytest.mark.parametrize(
    "header",
    [
        {"alg": "none"},
        {"alg": "RS256"},
        {"alg": "ES256"},
        {"kid": "missing"},
        {"typ": "logout+jwt"},
        {"jku": "https://other.invalid"},
    ],
)
async def test_only_pinned_es512_key_is_accepted(public_client, realm, header):
    realm.header = header
    assert (await realm.login(public_client)).headers["location"] == "/?login=failed"


async def test_wrong_signing_key_is_denied(public_client, realm):
    realm.private = ec.generate_private_key(ec.SECP521R1())
    assert (await realm.login(public_client)).headers["location"] == "/?login=failed"


@pytest.mark.parametrize("changes", [{"groups": []}, {"sid": "changed"}, {"sub": "changed"}])
async def test_refresh_cannot_reassign_access(public_client, app, realm, changes):
    assert (await realm.login(public_client)).headers["location"] == "/"
    await expire(app)
    realm.updates = changes
    assert (await public_client.get("/api/v1/providers")).status_code == 401
    async with app.state.test_session_factory() as db:
        record = await db.scalar(select(AdminSession))
        assert record.revoked_at and not record.refresh_ciphertext


async def test_signed_logout_wins_race_with_rotation(public_client, app, realm):
    assert (await realm.login(public_client)).headers["location"] == "/"
    await expire(app)
    realm.barrier = asyncio.Event()
    pending = asyncio.create_task(public_client.get(BASE + "/status"))
    async with asyncio.timeout(5):
        while realm.calls < 2:
            await asyncio.sleep(0.01)
    url = BASE + "/oidc/backchannel-logout"
    payload = dict(typ="Logout", events={LOGOUT_EVENT: {}})
    invalid = realm.jwt(payload | {"nonce": "forbidden"}, logout=True)
    assert (await public_client.post(url, data={"logout_token": invalid})).status_code == 400
    logout = realm.jwt(payload, logout=True)
    assert (await public_client.post(url, data={"logout_token": logout})).status_code == 200
    realm.barrier.set()
    assert not (await pending).json()["authenticated"]
    assert (await public_client.post(url, data={"logout_token": logout})).status_code == 400
    assert (await realm.login(public_client)).headers["location"] == "/?login=failed"


def test_local_mode_keeps_dormant_oidc_settings():
    options = configuration()
    disabled = Settings(**(options | {"auth_mode": "local"}))
    assert disabled.auth_mode == "local"
    assert disabled.oidc_client_secret.get_secret_value() == options["oidc_client_secret"]
    assert Settings(**options).auth_mode == "oidc"
    assert Settings(auth_mode="local", oidc_issuer_url="incomplete").auth_mode == "local"


async def test_auth_validation_errors_are_redacted(public_client, oidc):
    marker = secrets.token_hex(4)
    response = await public_client.post(
        BASE + "/login", json={"username": "admin", "password": marker}
    )
    assert marker not in response.text
    assert (await public_client.get(BASE + "/status")).headers["cache-control"] == "no-store"


@pytest.mark.parametrize("failure", ["group_removed", "corrupt_sso_policy"])
async def test_sse_checks_live_session_before_next_event(
    public_client, app, realm, monkeypatch, failure
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from rail_waitlist.event_stream import http as streams

    assert (await realm.login(public_client)).headers["location"] == "/"
    monkeypatch.setattr(streams, "SessionFactory", app.state.test_session_factory)
    monkeypatch.setattr(get_settings(), "sse_poll_seconds", 0)
    request = SimpleNamespace(
        cookies=public_client.cookies, is_disconnected=AsyncMock(return_value=False)
    )
    stream = streams._stream_events(request, None)
    assert await anext(stream) == ": keepalive\n\n"
    if failure == "group_removed":
        await expire(app)
        realm.updates = {"groups": []}
    else:
        async with app.state.test_session_factory() as db:
            account = await db.scalar(select(AdminAccount))
            account.sso_settings_ciphertext = secrets.token_urlsafe()
            await db.commit()
    with pytest.raises(StopAsyncIteration):
        await anext(stream)


async def test_aborted_request_does_not_lose_rotated_grant(public_client, app, realm):
    assert (await realm.login(public_client)).headers["location"] == "/"
    await expire(app)
    realm.barrier = asyncio.Event()
    pending = asyncio.create_task(public_client.get(BASE + "/status"))
    async with asyncio.timeout(5):
        while realm.calls < 2:
            await asyncio.sleep(0.01)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    realm.barrier.set()
    async with asyncio.timeout(3):
        assert (await public_client.get(BASE + "/status")).json()["authenticated"]
    assert realm.calls == 2


async def test_mode_switch_preserves_preferences_and_invalidates_old_sessions(public_client, app):
    from rail_waitlist.admin_auth.oidc_sessions import initialize_policy

    login = await public_client.post(
        BASE + "/register", json={"username": "admin", "password": secrets.token_urlsafe()}
    )
    assert login.status_code == 200
    local = get_settings()
    config = Settings(**configuration())
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(AdminAccount))
        account.observation_interval_seconds = 45
        original = account.password_hash
        await session.commit()
        await initialize_policy(session, config)
        await initialize_policy(session, local)
    async with app.state.test_session_factory() as session:
        account = (await session.scalars(select(AdminAccount))).one()
        assert account.password_hash == original
        assert account.observation_interval_seconds == 45
        assert (await session.scalar(select(AdminSession))).revoked_at
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]


async def test_oidc_password_bootstrap_is_disabled(oidc, app, monkeypatch):
    from rail_waitlist import database
    from rail_waitlist.admin_auth import bootstrap
    from rail_waitlist.admin_auth.schemas import UsernamePasswordCredentials

    monkeypatch.setattr(database, "SessionFactory", app.state.test_session_factory)
    assert await bootstrap._run(None) == "already_configured"
    with pytest.raises(ValueError, match="password bootstrap disabled"):
        await bootstrap._run(
            UsernamePasswordCredentials(username="admin", password=secrets.token_urlsafe())
        )


async def test_refresh_outage_closes_access(public_client, app, realm, monkeypatch):
    from rail_waitlist.admin_auth import oidc_provider
    from rail_waitlist.admin_auth.oidc_tokens import OidcDenied

    async def offline(*args, **kwargs):
        raise OidcDenied

    await realm.login(public_client)
    await expire(app)
    monkeypatch.setattr(oidc_provider, "fetch_object", offline)
    assert (await public_client.get("/api/v1/providers")).status_code == 401
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]


@pytest.mark.parametrize(
    "change", [{"crv": "P-384"}, {"use": "enc"}, {"x": "AA"}, {"key_ops": ["sign"]}]
)
async def test_rejects_unusable_jwks_keys(public_client, realm, change):
    realm.jwk.update(change)
    assert (await realm.login(public_client)).headers["location"] == "/?login=failed"


async def test_toggle_rejects_old_sso_sessions_and_blocks_oidc_when_off(
    public_client, app, realm, monkeypatch
):
    from rail_waitlist.admin_auth.oidc_sessions import initialize_policy

    assert (await realm.login(public_client)).headers["location"] == "/"
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_mode", "local")
    async with app.state.test_session_factory() as session:
        await initialize_policy(session, settings)
        record = await session.scalar(select(AdminSession))
        assert record.revoked_at and record.refresh_ciphertext is None
    status = (await public_client.get(BASE + "/status")).json()
    assert status["auth_mode"] == "local"
    assert not status["authenticated"] and not status["registration_allowed"]
    for method, path in (("POST", "/start"), ("GET", "/callback"), ("POST", "/backchannel-logout")):
        assert (await public_client.request(method, BASE + "/oidc" + path)).status_code == 404
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    async with app.state.test_session_factory() as session:
        await initialize_policy(session, settings)
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]
    assert (await realm.login(public_client)).headers["location"] == "/"


def test_only_browser_serialized_origins_are_available_for_sso():
    origins = [
        ORIGIN,
        "https://test:8443",
        "https://TEST",
        "https://test:443",
        "https://test:08443",
    ]
    settings = Settings(**(configuration() | {"auth_allowed_origins": origins}))
    assert settings.oidc_origins() == [ORIGIN, "https://test:8443"]
