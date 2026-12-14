"""Resolve the singleton's login policy without changing process-wide settings."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings, get_settings
from .models import AdminAccount, AdminLogout, AdminSession, utcnow

ALL_OIDC_BINDINGS = "all-oidc"


class PolicyUnavailable(Exception):
    """A damaged override must never silently reopen password login."""


class StoredSso(BaseModel):
    """Only this closed set of settings can override the server environment."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    auth_mode: Literal["local", "oidc"]
    oidc_issuer_url: str
    oidc_redirect_uri: str
    oidc_client_id: str
    oidc_client_secret: str = Field(repr=False)
    oidc_admin_subject: str = Field(repr=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> StoredSso:
        return cls(
            auth_mode=settings.auth_mode,
            oidc_issuer_url=settings.oidc_issuer_url,
            oidc_redirect_uri=settings.oidc_redirect_uri,
            oidc_client_id=settings.oidc_client_id,
            oidc_client_secret=settings.oidc_client_secret.get_secret_value(),
            oidc_admin_subject=settings.oidc_admin_subject,
        )

    def resolve(self, defaults: Settings) -> Settings:
        override = self.model_dump()
        override["oidc_client_secret"] = SecretStr(self.oidc_client_secret)
        # model_copy skips validators. Explicitly apply the same checks as startup.
        settings = defaults.model_copy(update=override)
        settings.check_oidc_settings()
        return settings


def policy_cipher(settings: Settings, purpose: bytes) -> Fernet:
    key = hmac.digest(settings.encryption_key(), b"admin:sso:" + purpose, "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


@dataclass(frozen=True, repr=False)
class LoginPolicy:
    settings: Settings
    revision: str
    source: Literal["environment", "web"]


def resolve_policy(ciphertext: str | None, defaults: Settings | None = None) -> LoginPolicy:
    defaults = defaults or get_settings()
    if ciphertext is None:
        material = StoredSso.from_settings(defaults).model_dump_json().encode()
        revision = hmac.digest(defaults.session_signing_key(), b"sso:env:" + material, "sha256")
        return LoginPolicy(defaults, revision.hex(), "environment")
    try:
        payload = policy_cipher(defaults, b"settings").decrypt(ciphertext)
        effective = StoredSso.model_validate_json(payload).resolve(defaults)
    except (InvalidToken, ValueError):
        raise PolicyUnavailable from None
    return LoginPolicy(effective, hashlib.sha256(ciphertext.encode()).hexdigest(), "web")


async def current_policy(session: AsyncSession, defaults: Settings | None = None) -> LoginPolicy:
    ciphertext = await session.scalar(select(AdminAccount.sso_settings_ciphertext))
    return resolve_policy(ciphertext, defaults)


async def replace_policy(
    session: AsyncSession,
    account: AdminAccount,
    candidate: StoredSso | None,
    *,
    revoke_sessions: bool = True,
) -> None:
    """The caller holds the singleton lock. Reset is only available from the server terminal."""
    if candidate is None:
        # Restoring the environment can recreate an earlier revision. Log out pending
        # authorizations as well, even when the old web policy cannot be decrypted.
        session.add(
            AdminLogout(
                jti_hash=secrets.token_hex(32), auth_binding=ALL_OIDC_BINDINGS, received_at=utcnow()
            )
        )
    account.sso_settings_ciphertext = (
        policy_cipher(get_settings(), b"settings")
        .encrypt(candidate.model_dump_json().encode())
        .decode()
        if candidate is not None
        else None
    )
    if revoke_sessions:
        await session.execute(
            update(AdminSession)
            .where(AdminSession.revoked_at.is_(None))
            .values(revoked_at=utcnow(), refresh_ciphertext=None)
        )
    await session.commit()
