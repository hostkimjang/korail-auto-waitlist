from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from sqlalchemy import select

from rail_waitlist.admin_auth.models import AdminSession

ORIGIN = "https://test"
ISSUER = "https://sso.example.org/realms/rail"
BASE = "/api/v1/auth"
CALLBACK = BASE + "/oidc/callback"


def configuration():
    return dict(
        auth_mode="oidc",
        auth_allowed_origins=[ORIGIN],
        oidc_issuer_url=ISSUER,
        oidc_redirect_uri=ORIGIN + CALLBACK,
        oidc_client_id="railwait",
        oidc_admin_subject="subject-one",
        oidc_client_secret=secrets.token_urlsafe(),
        secret_encryption_key=secrets.token_urlsafe(),
        auth_session_secret=secrets.token_urlsafe(),
    )


class Flows:
    def __init__(self):
        self.saved = {}

    async def set(self, key, data, *, nx, ex):
        assert nx and 0 < ex <= 300
        self.saved[key] = data
        return True

    async def getdel(self, key):
        return self.saved.pop(key, None)


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class FakeProvider:
    def __init__(self, settings):
        self.settings = settings
        self.private = ec.generate_private_key(ec.SECP521R1())
        numbers = self.private.public_key().public_numbers()
        self.jwk = dict(
            kid="one",
            kty="EC",
            use="sig",
            alg="ES512",
            crv="P-521",
            x=encode(numbers.x.to_bytes(66, "big")),
            y=encode(numbers.y.to_bytes(66, "big")),
        )
        self.metadata = {
            "issuer": ISSUER,
            "authorization_endpoint": ISSUER + "/protocol/openid-connect/auth",
            "token_endpoint": ISSUER + "/protocol/openid-connect/token",
            "jwks_uri": ISSUER + "/protocol/openid-connect/certs",
            "token_endpoint_auth_methods_supported": ["client_secret_post"],
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["ES512"],
            "code_challenge_methods_supported": ["S256"],
            "authorization_response_iss_parameter_supported": True,
        }
        self.discovery_calls = 0
        self.updates = {}
        self.header = {}
        self.calls = 0
        self.minimal_claims = False
        self.retain_refresh = False
        self.keys_requests = 0
        self.grant = secrets.token_urlsafe()
        self.nonce = None
        self.challenge = None
        self.barrier = None

    def jwt(self, claims, *, logout=False, omit_sid=False):
        header = {
            "typ": "logout+jwt" if logout else "JWT",
            "kid": "one",
            "alg": "ES512",
        } | self.header
        if self.minimal_claims and not logout:
            del header["typ"]
        now = int(time.time())
        payload = (
            dict(
                iss=self.settings.oidc_issuer_url,
                sub=self.settings.oidc_admin_subject,
                sid="session-a",
                aud="railwait",
                iat=now,
                exp=now + 300,
                jti=secrets.token_urlsafe(),
            )
            | claims
        )
        if omit_sid:
            del payload["sid"]
        message = ".".join(encode(json.dumps(value).encode()) for value in (header, payload))
        der = self.private.sign(message.encode(), ec.ECDSA(hashes.SHA512()))
        raw = b"".join(value.to_bytes(66, "big") for value in utils.decode_dss_signature(der))
        return message + "." + encode(raw)

    async def fetch(self, issuer, url, form=None, **kwargs):
        assert issuer == self.settings.oidc_issuer_url
        if url == issuer.rstrip("/") + "/.well-known/openid-configuration":
            self.discovery_calls += 1
            return self.metadata
        if url == self.metadata["jwks_uri"]:
            self.keys_requests += 1
            return {"keys": [self.jwk.copy()]}
        assert url == self.metadata["token_endpoint"]
        self.calls += 1
        claims = dict(typ="ID", azp="railwait", groups=["/railwait_admin"])
        if self.minimal_claims:
            claims.pop("typ")
            claims.pop("azp")
        if form["grant_type"] == "authorization_code":
            assert self.challenge == encode(hashlib.sha256(form["code_verifier"].encode()).digest())
            claims["nonce"] = self.nonce
        else:
            assert form["refresh_token"] == self.grant
            if self.barrier:
                await self.barrier.wait()
            if self.retain_refresh:
                return {"id_token": self.jwt(claims | self.updates)}
        self.grant = secrets.token_urlsafe()
        return {"id_token": self.jwt(claims | self.updates), "refresh_token": self.grant}

    async def begin(self, client):
        response = await client.post(BASE + "/oidc/start", headers={"origin": ORIGIN})
        assert response.status_code == 303
        cookie = response.headers["set-cookie"]
        assert "__Host-rail_oidc=" in cookie and "SameSite=lax" in cookie and "HttpOnly" in cookie
        params = parse_qs(urlsplit(response.headers["location"]).query)
        assert params["code_challenge_method"] == ["S256"]
        self.challenge = params["code_challenge"][0]
        self.nonce = params["nonce"][0]
        return {
            "state": params["state"][0],
            "code": secrets.token_urlsafe(),
            "iss": self.settings.oidc_issuer_url,
        }

    async def login(self, client):
        response = await client.get(CALLBACK, params=await self.begin(client))
        assert response.status_code == 303
        return response


async def expire(app):
    async with app.state.test_session_factory() as db:
        record = await db.scalar(select(AdminSession))
        record.verify_before = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
