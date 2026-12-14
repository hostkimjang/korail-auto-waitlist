"""Authorization responses are valid only while the login they belong to is current."""

from sqlalchemy import select

from rail_waitlist import database
from rail_waitlist.admin_auth import bootstrap
from rail_waitlist.admin_auth.models import AdminAccount
from rail_waitlist.admin_auth.oidc_tokens import LOGOUT_EVENT
from rail_waitlist.admin_auth.sso_policy import StoredSso, replace_policy

from .support import BASE, CALLBACK


async def test_subject_logout_cancels_pending_login(public_client, realm):
    params = await realm.begin(public_client)
    logout = realm.jwt({"typ": "Logout", "events": {LOGOUT_EVENT: {}}}, logout=True, omit_sid=True)
    result = await public_client.post(
        BASE + "/oidc/backchannel-logout", data={"logout_token": logout}
    )
    assert result.status_code == 200
    callback = await public_client.get(CALLBACK, params=params)
    assert callback.headers["location"] == "/?login=failed"
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]
    assert (await realm.login(public_client)).headers["location"] == "/"


async def test_recovery_cancels_authorization_started_before_web_override(
    public_client, realm, app, monkeypatch
):
    params = await realm.begin(public_client)
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(AdminAccount).with_for_update())
        saved = StoredSso.from_settings(realm.settings)
        saved.oidc_client_secret += "-rotated"
        await replace_policy(session, account, saved)
    monkeypatch.setattr(database, "SessionFactory", app.state.test_session_factory)
    assert await bootstrap.reset_sso_settings()
    callback = await public_client.get(CALLBACK, params=params)
    assert callback.headers["location"] == "/?login=failed"
    assert not (await public_client.get(BASE + "/status")).json()["authenticated"]
    assert (await realm.login(public_client)).headers["location"] == "/"


async def test_other_session_logout_keeps_pending_login(public_client, realm):
    params = await realm.begin(public_client)
    logout = realm.jwt(
        {"typ": "Logout", "events": {LOGOUT_EVENT: {}}, "sid": "session-b"}, logout=True
    )
    result = await public_client.post(
        BASE + "/oidc/backchannel-logout", data={"logout_token": logout}
    )
    assert result.status_code == 200
    assert (await public_client.get(CALLBACK, params=params)).headers["location"] == "/"


async def test_login_requires_a_current_server_timestamp(public_client, app, realm):
    import json

    for started_at in (None, "invalid", "2000-01-01", "2000-01-01T00:00:00+00:00"):
        params = await realm.begin(public_client)
        saved = app.state.seat_status_redis.saved
        key, raw = next(iter(saved.items()))
        flow = json.loads(raw)
        flow.pop("started_at", None)
        if started_at is not None:
            flow["started_at"] = started_at
        saved[key] = json.dumps(flow)
        assert (await public_client.get(CALLBACK, params=params)).headers[
            "location"
        ] == "/?login=failed"
    assert realm.calls == 0
