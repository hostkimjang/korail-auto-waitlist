"""One-use, browser-bound reauthentication before changing the active login policy."""

from __future__ import annotations

import asyncio
import math
import re
import secrets
import time
from datetime import UTC, datetime
from typing import Literal

from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings, get_settings
from . import oidc_provider
from .models import utcnow
from .oidc_sessions import binding, digest, logout_received
from .oidc_tokens import OidcDenied
from .sso_policy import LoginPolicy, StoredSso, policy_cipher, replace_policy
from .sso_settings import checked_policy

TTL = 300
STATE_PREFIX = "setup."
RANDOM_TOKEN = r"[a-zA-Z0-9_-]{43}"


class FirstPassword(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    username: str = Field(repr=False)
    password_hash: str = Field(repr=False)


class Proof(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    phase: Literal["current", "candidate"]
    candidate: StoredSso = Field(repr=False)
    revision: str
    session_id: str = Field(repr=False)
    started: float
    requested: int
    nonce: str = Field(repr=False)
    verifier: str = Field(repr=False)
    enrollment: FirstPassword | None = Field(default=None, repr=False)
    previous_sid: str | None = Field(default=None, repr=False)

    def provider(self, policy: LoginPolicy) -> Settings:
        if self.phase == "current":
            return policy.settings
        return self.candidate.resolve(policy.settings)


def first_proof(policy: LoginPolicy, candidate: StoredSso, session_id: str, revision: str) -> Proof:
    now = time.time()
    # A replacement identity cannot approve its own appointment. Rotation of the same
    # client's secret needs just one fresh proof using the replacement credential.
    first = policy.settings.auth_mode == "oidc" and binding(policy.settings) != binding(
        candidate.resolve(policy.settings)
    )
    return Proof(
        phase="current" if first else "candidate",
        candidate=candidate,
        revision=revision,
        session_id=session_id,
        # Keep subsecond ordering for local logout receipts. The provider uses whole seconds.
        started=now,
        requested=int(now),
        nonce=secrets.token_urlsafe(32),
        verifier=secrets.token_urlsafe(32),
    )


def proof_key(state: str, browser: str) -> str:
    return "rail:sso:proof:" + digest(get_settings(), "setup", f"{state}:{browser}")


async def issue_proof(redis: Redis, policy: LoginPolicy, proof: Proof, browser: str) -> str:
    provider = proof.provider(policy)
    state = STATE_PREFIX + secrets.token_urlsafe(32)
    authorization = await oidc_provider.authorization_url(
        provider, state, proof.nonce, proof.verifier, reauthenticate=True
    )
    remaining = math.ceil(proof.started + TTL - time.time())
    if not 0 < remaining <= TTL:
        raise OidcDenied
    key = proof_key(state, browser)
    cipher = policy_cipher(get_settings(), key.encode())
    sealed = cipher.encrypt(proof.model_dump_json().encode()).decode()
    async with asyncio.timeout(3):
        saved = await redis.set(key, sealed, nx=True, ex=remaining)
    if not saved:
        raise OidcDenied
    return authorization


async def consume_proof(redis: Redis, state: str, browser: str) -> Proof:
    if not re.fullmatch(re.escape(STATE_PREFIX) + RANDOM_TOKEN, state) or not re.fullmatch(
        RANDOM_TOKEN, browser
    ):
        raise OidcDenied
    key = proof_key(state, browser)
    async with asyncio.timeout(3):
        sealed = await redis.getdel(key)
    if not isinstance(sealed, str):
        raise OidcDenied
    try:
        payload = policy_cipher(get_settings(), key.encode()).decrypt(sealed, ttl=TTL)
        proof = Proof.model_validate_json(payload)
    except (InvalidToken, ValueError):
        raise OidcDenied from None
    if time.time() >= proof.started + TTL:
        raise OidcDenied
    return proof


async def finish_proof(
    session: AsyncSession, redis: Redis, proof: Proof, browser: str, issuer: str, code: str
) -> str | None:
    _, policy = await checked_policy(session, proof.session_id, proof.revision, lock=False)
    settings = proof.provider(policy)
    if settings.auth_mode != "oidc" or settings.oidc_issuer_url != issuer:
        raise OidcDenied
    # Never hold database locks or a pool connection during a provider round trip.
    await session.commit()
    identity = await oidc_provider.exchange(
        settings,
        {
            "grant_type": "authorization_code",
            "redirect_uri": settings.oidc_redirect_uri,
            "code": code,
            "code_verifier": proof.verifier,
        },
        proof.nonce,
        authenticated_since=proof.requested,
    )
    account, policy = await checked_policy(session, proof.session_id, proof.revision, lock=True)
    started = datetime.fromtimestamp(proof.started, UTC)
    if (
        time.time() >= proof.started + TTL
        or await logout_received(session, settings, identity.sid, started)
        or (
            proof.previous_sid is not None
            and await logout_received(session, policy.settings, proof.previous_sid, started)
        )
    ):
        raise OidcDenied
    if proof.phase == "current" and proof.candidate.auth_mode == "oidc":
        await session.commit()
        proof.phase = "candidate"
        proof.previous_sid = identity.sid
        proof.requested = int(time.time())
        proof.nonce = secrets.token_urlsafe(32)
        proof.verifier = secrets.token_urlsafe(32)
        return await issue_proof(redis, policy, proof, browser)
    if proof.enrollment is not None:
        if (
            proof.phase != "current"
            or policy.settings.auth_mode != "oidc"
            or proof.candidate.auth_mode != "local"
            or account.password_hash is not None
        ):
            raise OidcDenied
        # Only a fresh OIDC proof can enroll the existing passwordless singleton.
        account.username = proof.enrollment.username
        account.password_hash = proof.enrollment.password_hash
        account.password_changed_at = utcnow()
    if proof.candidate.auth_mode == "local" and not account.password_hash:
        raise OidcDenied
    await replace_policy(session, account, proof.candidate)
    return None
