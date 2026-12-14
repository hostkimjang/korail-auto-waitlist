from __future__ import annotations

import asyncio
import json
import secrets
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from rail_waitlist.admin_auth.models import AdminAccount

from .support import BASE, CALLBACK, ISSUER, ORIGIN

SSO_SETTINGS = BASE + "/sso/settings"


def csrf_headers(client):
    return {"Origin": ORIGIN, "X-CSRF-Token": client.cookies.get("rail_csrf")}


def provider_input(realm):
    return {
        "issuer_url": ISSUER,
        "client_id": "railwait",
        "client_secret": realm.settings.oidc_client_secret.get_secret_value(),
        "admin_subject": realm.settings.oidc_admin_subject,
    }


async def read_settings(client):
    result = await client.get(SSO_SETTINGS)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    return result.json()


async def propose(client, **changes):
    settings = await read_settings(client)
    return await client.post(
        SSO_SETTINGS,
        headers=csrf_headers(client),
        json={"revision": settings["revision"], **changes},
    )


def proof_params(realm, url):
    parsed = urlsplit(url)
    params = parse_qs(parsed.query)
    assert url.startswith(realm.metadata["authorization_endpoint"] + "?")
    assert params["code_challenge_method"] == ["S256"]
    assert params["max_age"] == ["0"] and params["prompt"] == ["login"]
    assert params["redirect_uri"] == [ORIGIN + CALLBACK]
    realm.nonce = params["nonce"][0]
    realm.challenge = params["code_challenge"][0]
    realm.updates["auth_time"] = int(time.time())
    return {"state": params["state"][0], "code": secrets.token_urlsafe(), "iss": ISSUER}


async def test_sso_settings_are_private_with_no_public_registration(public_client, local_admin):
    realm, password = local_admin
    current = await read_settings(public_client)
    assert current["enabled"] is False and current["local_password_configured"]
    assert current["source"] == "environment"
    body = dict(revision=current["revision"], enabled=True, provider=provider_input(realm))
    assert (
        await public_client.post(SSO_SETTINGS, headers={"Origin": ORIGIN}, json=body)
    ).status_code == 403
    invalid = await propose(public_client, **body, local_password=password, group="other")
    assert invalid.status_code == 422 and password not in invalid.text
    public_client.cookies.clear()
    assert (await public_client.get(SSO_SETTINGS)).status_code == 401
    assert (await public_client.post(SSO_SETTINGS, json=body)).status_code == 401


async def test_web_sso_switch_proves_identity_before_changing_the_singleton(
    public_client, app, local_admin
):
    realm, password = local_admin
    provider = provider_input(realm)
    started = await propose(public_client, enabled=True, provider=provider, local_password=password)
    assert started.status_code == 200
    assert (await read_settings(public_client))["enabled"] is False
    for secret in (password, provider["client_secret"], provider["admin_subject"]):
        assert secret not in str(app.state.seat_status_redis.saved)
        assert secret not in started.text
    params = proof_params(realm, started.json()["authorization_url"])
    result = await public_client.get(CALLBACK, params=params)
    assert result.headers["location"] == "/?sso=changed"
    status = (await public_client.get(BASE + "/status")).json()
    assert not status["authenticated"] and status["auth_mode"] == "oidc"
    credentials = {"username": "admin", "password": password}
    assert (await public_client.post(BASE + "/login", json=credentials)).status_code == 403
    assert (await realm.login(public_client)).headers["location"] == "/"
    current = await read_settings(public_client)
    assert current["source"] == "web" and current["enabled"]
    assert current["issuer_url"] == ISSUER and current["client_id"] == "railwait"
    assert current["client_secret_configured"] and current["admin_subject_configured"]
    async with app.state.test_session_factory() as db:
        account = (await db.scalars(select(AdminAccount))).one()
        assert account.username == "admin" and account.password_hash
        assert account.sso_settings_ciphertext
        for secret in (password, provider["client_secret"], provider["admin_subject"]):
            assert secret not in json.dumps(current)
            assert secret not in account.sso_settings_ciphertext
    started = await propose(public_client, enabled=False, local_password=password)
    assert started.status_code == 200
    params = proof_params(realm, started.json()["authorization_url"])
    assert (await public_client.get(CALLBACK, params=params)).headers["location"] == "/?sso=changed"
    assert (await public_client.post(BASE + "/oidc/start")).status_code == 404
    assert (
        await public_client.post(BASE + "/login", headers={"Origin": ORIGIN}, json=credentials)
    ).status_code == 200
    current = await read_settings(public_client)
    assert not current["enabled"] and current["client_secret_configured"]
    assert (await propose(public_client, enabled=True, local_password=password)).status_code == 200


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.1.1", "10.0.0.8", "::1", "fd00::5"])
async def test_web_issuer_cannot_connect_to_a_nonpublic_address(
    public_client, local_admin, address, monkeypatch
):
    realm, password = local_admin
    loop = asyncio.get_running_loop()

    async def lookup(*args, **kwargs):
        return [(2, 1, 6, "", (address, 443))]

    monkeypatch.setattr(loop, "getaddrinfo", lookup)
    result = await propose(
        public_client, enabled=True, provider=provider_input(realm), local_password=password
    )
    assert result.status_code == 422
    assert "authorization_url" not in result.text
    assert realm.calls == 0


async def begin_setup(client, local_admin):
    realm, password = local_admin
    result = await propose(
        client, enabled=True, provider=provider_input(realm), local_password=password
    )
    assert result.status_code == 200
    return proof_params(realm, result.json()["authorization_url"])


@pytest.mark.parametrize("change", ["credentials", "old_auth_time", "missing_auth_time", "logout"])
async def test_setup_cannot_outlive_its_proof(public_client, app, local_admin, change):
    realm, _ = local_admin
    params = await begin_setup(public_client, local_admin)
    if change == "credentials":
        from rail_waitlist.admin_auth.account_application import hash_password

        async with app.state.test_session_factory() as db:
            account = await db.scalar(select(AdminAccount))
            account.password_hash = await hash_password(secrets.token_urlsafe())
            await db.commit()
    elif change == "old_auth_time":
        realm.updates["auth_time"] = int(time.time()) - 15
    elif change == "missing_auth_time":
        realm.updates.pop("auth_time")
    else:
        result = await public_client.post(BASE + "/logout", headers=csrf_headers(public_client))
        assert result.status_code == 204
    result = await public_client.get(CALLBACK, params=params)
    assert result.headers["location"] == "/?sso=failed"
    assert (await public_client.get(BASE + "/status")).json()["auth_mode"] == "local"
    async with app.state.test_session_factory() as db:
        assert (await db.scalar(select(AdminAccount))).sso_settings_ciphertext is None


async def test_sso_settings_have_no_referrer_or_cache(public_client, local_admin):
    realm, password = local_admin
    status = await public_client.get(SSO_SETTINGS)
    changed = await propose(
        public_client, enabled=True, provider=provider_input(realm), local_password=password
    )
    for response in (status, changed):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers.get("referrer-policy") == "no-referrer"


@pytest.mark.parametrize("authorized", [False, True])
async def test_passwordless_off_requires_fresh_owner_before_first_password(
    public_client, realm, app, authorized
):
    assert (await realm.login(public_client)).headers["location"] == "/"
    before = await read_settings(public_client)
    assert before["enabled"] and not before["local_password_configured"]
    missing = await propose(public_client, enabled=False)
    assert missing.status_code == 409
    password = secrets.token_urlsafe()
    proposed = await propose(
        public_client, enabled=False, initial_username="Local.Admin", local_password=password
    )
    assert proposed.status_code == 200
    assert password not in str(app.state.seat_status_redis.saved)
    async with app.state.test_session_factory() as db:
        original = (await db.scalars(select(AdminAccount))).one()
        assert original.password_hash is None
    params = proof_params(realm, proposed.json()["authorization_url"])
    if not authorized:
        realm.updates["groups"] = []
    result = await public_client.get(CALLBACK, params=params)
    async with app.state.test_session_factory() as db:
        changed = (await db.scalars(select(AdminAccount))).one()
        assert changed.id == original.id
        if not authorized:
            assert result.headers["location"] == "/?sso=failed"
            assert changed.password_hash is None and changed.sso_settings_ciphertext is None
            assert (await read_settings(public_client))["enabled"]
            return
        assert result.headers["location"] == "/?sso=changed"
        assert changed.username == "local.admin"
        assert changed.password_hash.startswith("$argon2id$")
    login = await public_client.post(
        BASE + "/login",
        headers={"Origin": ORIGIN},
        json={"username": "local.admin", "password": password},
    )
    assert login.status_code == 200
    assert (await read_settings(public_client))["local_password_configured"]


async def test_initial_password_path_cannot_overwrite_a_local_password(public_client, local_admin):
    realm, password = local_admin
    params = await begin_setup(public_client, local_admin)
    assert (await public_client.get(CALLBACK, params=params)).headers["location"] == "/?sso=changed"
    assert (await realm.login(public_client)).headers["location"] == "/"
    result = await propose(
        public_client, enabled=False, initial_username="replacement", local_password=password
    )
    assert result.status_code == 422
    assert (await read_settings(public_client))["enabled"]


async def test_web_settings_dormant_save_revision_and_operator_recovery(
    public_client, local_admin, app, monkeypatch
):
    from rail_waitlist import database
    from rail_waitlist.admin_auth import bootstrap

    realm, password = local_admin
    before = await read_settings(public_client)
    change = {"enabled": False, "provider": provider_input(realm)}
    wrong = await propose(public_client, **change, local_password=secrets.token_urlsafe())
    assert wrong.status_code == 403
    assert await read_settings(public_client) == before
    saved = await propose(public_client, **change, local_password=password)
    assert saved.json() == {"action": "saved", "authorization_url": None}
    after = await read_settings(public_client)
    assert not after["enabled"] and after["source"] == "web"
    assert after["revision"] != before["revision"]
    assert not app.state.seat_status_redis.saved and realm.calls == realm.discovery_calls == 0
    assert (await public_client.post(BASE + "/oidc/start")).status_code == 404
    stale = await propose(
        public_client, revision=before["revision"], enabled=True, local_password=password
    )
    assert stale.status_code == 409
    monkeypatch.setattr(database, "SessionFactory", app.state.test_session_factory)
    assert await bootstrap.reset_sso_settings()
    assert not await bootstrap.reset_sso_settings()
    assert (await public_client.get(SSO_SETTINGS)).status_code == 401
    login = await public_client.post(
        BASE + "/login",
        headers={"Origin": ORIGIN},
        json={"username": "admin", "password": password},
    )
    assert login.status_code == 200 and await read_settings(public_client) == before


@pytest.mark.parametrize("field", ["issuer_url", "client_id"])
@pytest.mark.parametrize("credential", ["client_secret", "admin_subject"])
async def test_issuer_or_client_switch_cannot_carry_credentials(
    public_client, local_admin, field, credential
):
    realm, password = local_admin
    provider = provider_input(realm)
    saved = await propose(public_client, enabled=False, provider=provider, local_password=password)
    assert saved.status_code == 200
    provider[field] += "-changed"
    del provider[credential]
    denied = await propose(public_client, enabled=True, provider=provider, local_password=password)
    assert denied.status_code == 422 and realm.calls == 0


@pytest.mark.parametrize("failure", ["issuer", "nonce", "wrong_group", "pkce_cookie", "cancel"])
async def test_setup_failure_keeps_local_login_and_does_not_replay(
    public_client, local_admin, failure
):
    realm, _ = local_admin
    params = await begin_setup(public_client, local_admin)
    browser = public_client.cookies.get("__Host-rail_sso_setup")
    retry = params.copy()
    if failure == "issuer":
        params["iss"] += "-other"
    if failure == "nonce":
        realm.updates["nonce"] = secrets.token_urlsafe()
    if failure == "wrong_group":
        realm.updates["groups"] = ["/parent/railwait_admin"]
    if failure == "pkce_cookie":
        public_client.cookies.delete("__Host-rail_sso_setup")
        public_client.cookies.set("__Host-rail_sso_setup", secrets.token_urlsafe())
    if failure == "cancel":
        params["error"] = "access_denied"
    failed = await public_client.get(CALLBACK, params=params)
    assert failed.headers["location"] == "/?sso=failed"
    assert (await read_settings(public_client))["source"] == "environment"
    if failure != "pkce_cookie":
        realm.updates.clear()
        public_client.cookies.set("__Host-rail_sso_setup", browser)
        assert (await public_client.get(CALLBACK, params=retry)).headers[
            "location"
        ] == "/?sso=failed"
    assert (await public_client.get(BASE + "/status")).json()["authenticated"]


@pytest.mark.parametrize("failure", ["current", "candidate", "none"])
async def test_changing_subject_requires_both_owner_proofs(public_client, realm, failure):
    await realm.login(public_client)
    new_subject = secrets.token_hex()
    before = await read_settings(public_client)
    start = await propose(
        public_client,
        enabled=True,
        provider={"issuer_url": ISSUER, "client_id": "railwait", "admin_subject": new_subject},
    )
    first = proof_params(realm, start.json()["authorization_url"])
    if failure == "current":
        realm.updates["sub"] = new_subject
    response = await public_client.get(CALLBACK, params=first)
    if failure != "current":
        assert await read_settings(public_client) == before
        second = proof_params(realm, response.headers["location"])
        assert first["state"] != second["state"]
        if failure == "none":
            realm.updates["sub"] = new_subject
        response = await public_client.get(CALLBACK, params=second)
    if failure != "none":
        assert response.headers["location"] == "/?sso=failed"
        assert await read_settings(public_client) == before
    else:
        assert response.headers["location"] == "/?sso=changed"
        realm.updates.clear()
        assert (await realm.login(public_client)).headers["location"] == "/?login=failed"
        realm.updates["sub"] = new_subject
        assert (await realm.login(public_client)).headers["location"] == "/"


async def test_corrupt_web_policy_never_reopens_password_login(public_client, local_admin, app):
    _, password = local_admin
    async with app.state.test_session_factory() as db:
        account = await db.scalar(select(AdminAccount))
        account.sso_settings_ciphertext = secrets.token_urlsafe()
        await db.commit()
    assert (await public_client.get(BASE + "/status")).status_code == 503
    login = await public_client.post(
        BASE + "/login",
        headers={"Origin": ORIGIN},
        json={"username": "admin", "password": password},
    )
    assert login.status_code == 503
    assert login.json() == {"detail": "login_policy_unavailable"}


async def test_invalid_dormant_credentials_are_not_reported_as_saved(
    public_client, local_admin, monkeypatch
):
    from pydantic import SecretStr

    from rail_waitlist.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "oidc_client_secret", SecretStr("   "))
    monkeypatch.setattr(settings, "oidc_admin_subject", "not a subject")
    status = await read_settings(public_client)
    assert not status["client_secret_configured"]
    assert not status["admin_subject_configured"]


async def test_issuer_rejection_during_second_proof_keeps_current_admin(
    public_client, realm, monkeypatch
):
    from rail_waitlist.admin_auth import oidc_provider
    from rail_waitlist.admin_auth.oidc_discovery import IssuerRejected

    async def reject(*args, **kwargs):
        raise IssuerRejected

    await realm.login(public_client)
    before = await read_settings(public_client)
    start = await propose(
        public_client,
        enabled=True,
        provider={
            "issuer_url": ISSUER,
            "client_id": "railwait",
            "admin_subject": secrets.token_hex(),
        },
    )
    first = proof_params(realm, start.json()["authorization_url"])
    monkeypatch.setattr(oidc_provider, "authorization_url", reject)
    response = await public_client.get(CALLBACK, params=first)
    assert response.headers["location"] == "/?sso=failed"
    assert "__Host-rail_sso_setup" not in public_client.cookies
    assert await read_settings(public_client) == before


async def test_fresh_setup_after_subject_logout_in_the_same_second(
    public_client, realm, monkeypatch
):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from rail_waitlist.admin_auth import oidc_sessions, sso_proof
    from rail_waitlist.admin_auth.oidc_tokens import LOGOUT_EVENT

    second = int(time.time()) - 1
    with monkeypatch.context() as clock:
        clock.setattr(oidc_sessions, "utcnow", lambda: datetime.fromtimestamp(second + 0.1, UTC))
        token = realm.jwt({"events": {LOGOUT_EVENT: {}}}, logout=True, omit_sid=True)
        logout = await public_client.post(
            BASE + "/oidc/backchannel-logout", data={"logout_token": token}
        )
        assert logout.status_code == 200
    await realm.login(public_client)
    monkeypatch.setattr(sso_proof, "time", SimpleNamespace(time=lambda: second + 0.9))
    rotated = provider_input(realm) | {"client_secret": secrets.token_urlsafe()}
    start = await propose(public_client, enabled=True, provider=rotated)
    proof = proof_params(realm, start.json()["authorization_url"])
    response = await public_client.get(CALLBACK, params=proof)
    assert response.headers["location"] == "/?sso=changed"


async def test_owner_logout_during_handover_preserves_existing_admin(public_client, realm):
    from rail_waitlist.admin_auth.oidc_tokens import LOGOUT_EVENT

    await realm.login(public_client)
    before = await read_settings(public_client)
    new_subject = secrets.token_hex()
    start = await propose(
        public_client,
        enabled=True,
        provider={"issuer_url": ISSUER, "client_id": "railwait", "admin_subject": new_subject},
    )
    proof = proof_params(realm, start.json()["authorization_url"])
    first = await public_client.get(CALLBACK, params=proof)
    second = proof_params(realm, first.headers["location"])
    token = realm.jwt({"events": {LOGOUT_EVENT: {}}}, logout=True)
    result = await public_client.post(
        BASE + "/oidc/backchannel-logout", data={"logout_token": token}
    )
    assert result.status_code == 200
    realm.updates.update(sub=new_subject, sid="new-session")
    response = await public_client.get(CALLBACK, params=second)
    assert response.headers["location"] == "/?sso=failed"
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]
    realm.updates = {"sid": "fresh-owner-session"}
    assert (await realm.login(public_client)).headers["location"] == "/"
    assert await read_settings(public_client) == before
