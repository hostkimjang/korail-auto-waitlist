from __future__ import annotations

import asyncio

import pytest

from rail_waitlist.config import Settings, get_settings

from .support import BASE, ISSUER, ORIGIN, configuration


async def test_web_issuer_resolved_once_per_request_and_tls_name_is_preserved(monkeypatch):
    from contextlib import asynccontextmanager

    from rail_waitlist.admin_auth import oidc_provider
    from rail_waitlist.admin_auth.oidc_tokens import OidcDenied

    loop = asyncio.get_running_loop()
    destination = "93.184.216.34"
    calls = []

    async def lookup(*args, **kwargs):
        return [(2, 1, 6, "", (destination, 443))]

    class Result:
        status_code = 200
        headers = {}

        async def aiter_bytes(self):
            yield b"{}"

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        calls.append((str(url), kwargs))
        yield Result()

    monkeypatch.setattr(loop, "getaddrinfo", lookup)
    monkeypatch.setattr(oidc_provider.httpx2.AsyncClient, "stream", stream)
    url = ISSUER + "/protocol/openid-connect/certs"
    await oidc_provider.fetch_object(ISSUER, url)
    assert calls[0][0] == url.replace("sso.example.org", destination)
    assert calls[0][1]["headers"]["Host"] == "sso.example.org"
    assert calls[0][1]["extensions"]["sni_hostname"] == "sso.example.org"
    destination = "127.0.0.1"
    with pytest.raises(OidcDenied):
        await oidc_provider.fetch_object(ISSUER, url)
    assert len(calls) == 1
    monkeypatch.setattr(get_settings(), "oidc_issuer_url", ISSUER)
    await oidc_provider.fetch_object(ISSUER, url)
    assert calls[1][0] == url


@pytest.mark.parametrize("issuer", ["https://login.example.org", "https://login.example.org/org/"])
def test_generic_oidc_issuer_without_a_realm_path(issuer):
    assert Settings(**(configuration() | {"oidc_issuer_url": issuer})).oidc_issuer_url == issuer


async def test_discovery_drives_the_provider_paths(public_client, realm):
    realm.metadata.update(
        authorization_endpoint="https://sso.example.org/connect/authorize",
        token_endpoint="https://sso.example.org/oauth2/token",
        jwks_uri="https://sso.example.org/keys/public.json",
    )
    response = await public_client.post(BASE + "/oidc/start", headers={"origin": ORIGIN})
    assert response.headers["location"].startswith(realm.metadata["authorization_endpoint"] + "?")
    assert (await realm.login(public_client)).headers["location"] == "/"
    assert realm.discovery_calls == 1


@pytest.mark.parametrize(
    "metadata",
    [
        {"issuer": ISSUER + "/other"},
        {"authorization_endpoint": "http://sso.example.org/auth"},
        {"authorization_endpoint": "https://sso.example.org@outside.example.org/auth"},
        {"authorization_endpoint": ISSUER + "/authorize?client_id=other"},
        {"token_endpoint": "https://outside.example.org/token"},
        {"token_endpoint": "https://sso.example.org:444/token"},
        {"jwks_uri": "https://127.0.0.1/keys"},
        {"jwks_uri": ISSUER + "/../keys"},
        {"jwks_uri": ISSUER + "/keys#fragment"},
        {"jwks_uri": ISSUER + "/keys%2fmore"},
        {"response_types_supported": ["id_token"]},
        {"code_challenge_methods_supported": ["plain"]},
        {"id_token_signing_alg_values_supported": ["RS256"]},
        {"token_endpoint_auth_methods_supported": ["none"]},
        {"authorization_response_iss_parameter_supported": False},
    ],
)
async def test_unsafe_discovery_cannot_start_login(public_client, realm, metadata):
    realm.metadata.update(metadata)
    response = await public_client.post(BASE + "/oidc/start", headers={"origin": ORIGIN})
    assert response.headers["location"] == "/?login=failed"
    assert realm.calls == 0 and "__Host-rail_oidc" not in public_client.cookies


@pytest.mark.parametrize("issuer", ["https://login.example.org", "https://login.example.org/org/"])
async def test_standard_claims_and_client_secret_basic(
    public_client, app, realm, issuer, monkeypatch
):
    import base64
    from urllib.parse import quote_plus

    from rail_waitlist.admin_auth import oidc_provider

    from .support import expire

    monkeypatch.setattr(realm.settings, "oidc_issuer_url", issuer)
    realm.metadata.update(
        issuer=issuer,
        authorization_endpoint=issuer.rstrip("/") + "/oauth2/auth",
        token_endpoint=issuer.rstrip("/") + "/connect/token",
        jwks_uri=issuer.rstrip("/") + "/jwks.json",
    )
    del realm.metadata["token_endpoint_auth_methods_supported"]
    del realm.jwk["use"], realm.jwk["alg"]
    realm.minimal_claims = True
    realm.retain_refresh = True

    async def fetch(expected, url, form=None, *, authorization=None):
        if form is None:
            assert not authorization
        else:
            assert "client_secret" not in form and "client_id" not in form
            secret = realm.settings.oidc_client_secret.get_secret_value()
            material = f"railwait:{quote_plus(secret)}".encode()
            assert authorization == "Basic " + base64.b64encode(material).decode()
        return await realm.fetch(expected, url, form)

    monkeypatch.setattr(oidc_provider, "fetch_object", fetch)
    assert (await realm.login(public_client)).headers["location"] == "/"
    for _ in range(2):
        await expire(app)
        assert (await public_client.get(BASE + "/status")).json()["authenticated"]
    assert realm.discovery_calls == 1 and realm.calls == 3 and realm.keys_requests == 1


async def test_key_rotation_and_metadata_expiry(public_client, realm):
    from rail_waitlist.admin_auth import oidc_provider

    assert (await realm.login(public_client)).headers["location"] == "/"
    realm.header["kid"] = realm.jwk["kid"] = "two"
    assert (await realm.login(public_client)).headers["location"] == "/?login=failed"
    assert realm.keys_requests == 1
    oidc_provider.signing_keys.loaded_at -= 6
    assert (await realm.login(public_client)).headers["location"] == "/"
    assert realm.keys_requests == 2
    oidc_provider.discovery.loaded_at -= 301
    realm.metadata["jwks_uri"] = ISSUER + "/new-keys"
    assert (await realm.login(public_client)).headers["location"] == "/"
    assert realm.discovery_calls == 2 and realm.keys_requests == 3


@pytest.mark.parametrize("value", [None, ISSUER + "/wrong", [ISSUER, ISSUER]])
async def test_callback_requires_the_exact_response_issuer(public_client, realm, value):
    from .support import CALLBACK

    params = await realm.begin(public_client)
    if value is None:
        del params["iss"]
    else:
        params["iss"] = value
    response = await public_client.get(CALLBACK, params=params)
    assert response.headers["location"] == "/?login=failed" and realm.calls == 0


@pytest.mark.parametrize(
    "status,encoding,body",
    [
        (302, "identity", b"{}"),
        (200, "gzip", b"{}"),
        (200, "identity", b'{"issuer":"x","issuer":"x"}'),
        (200, "identity", b" " * 262144 + b"{}"),
    ],
    ids=["redirect", "compression", "duplicate", "oversize"],
)
async def test_discovery_transport_rejects_untrusted_responses(status, encoding, body, monkeypatch):
    from contextlib import asynccontextmanager

    from rail_waitlist.admin_auth import oidc_provider
    from rail_waitlist.admin_auth.oidc_tokens import OidcDenied

    class Result:
        status_code = status
        headers = {"content-encoding": encoding}

        async def aiter_bytes(self):
            yield body

    @asynccontextmanager
    async def stream(client, method, url, **kwargs):
        assert not client.follow_redirects and method == "GET"
        yield Result()

    monkeypatch.setattr(get_settings(), "oidc_issuer_url", ISSUER)
    monkeypatch.setattr(oidc_provider.httpx2.AsyncClient, "stream", stream)
    with pytest.raises(OidcDenied):
        await oidc_provider.fetch_object(ISSUER, ISSUER + "/.well-known/openid-configuration")
