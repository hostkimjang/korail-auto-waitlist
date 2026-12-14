"""Admin-only settings and the explicit transition between login methods."""

from __future__ import annotations

import hmac
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import OIDC_CALLBACK_PATH, OIDC_CLIENT_PATTERN, OIDC_SUBJECT_PATTERN, valid_oidc_url
from .models import AdminAccount, AdminSession, utcnow
from .oidc_sessions import as_utc, binding, digest
from .oidc_tokens import OidcDenied
from .sso_policy import LoginPolicy, StoredSso, resolve_policy


class SsoProviderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    issuer_url: str = Field(min_length=1, max_length=2048)
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: SecretStr | None = Field(default=None, min_length=1, max_length=1024)
    admin_subject: SecretStr | None = Field(default=None, min_length=1, max_length=255)


class SsoChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    enabled: bool
    provider: SsoProviderInput | None = None
    initial_username: str | None = Field(default=None, min_length=3, max_length=64, repr=False)
    local_password: SecretStr | None = Field(default=None, min_length=12, max_length=128)


class SsoStatus(BaseModel):
    enabled: bool
    source: Literal["environment", "web"]
    revision: str
    issuer_url: str
    redirect_uri: str
    client_id: str
    client_secret_configured: bool
    admin_subject_configured: bool
    local_password_configured: bool
    allowed_origins: list[str]


class SsoResult(BaseModel):
    action: Literal["saved", "verify"]
    authorization_url: str | None = None


def settings_revision(policy: LoginPolicy, account: AdminAccount) -> str:
    # Password resets and account replacements also invalidate pending confirmations.
    return digest(
        policy.settings, "settings", f"{policy.revision}:{account.id}:{account.password_hash or ''}"
    )


def describe_policy(policy: LoginPolicy, account: AdminAccount) -> SsoStatus:
    settings = policy.settings
    issuer = settings.oidc_issuer_url
    redirect = settings.oidc_redirect_uri
    client = settings.oidc_client_id
    # In local mode .env can contain incomplete, unvalidated URLs. Never echo userinfo.
    return SsoStatus(
        enabled=settings.auth_mode == "oidc",
        source=policy.source,
        revision=settings_revision(policy, account),
        issuer_url=issuer if valid_oidc_url(issuer, issuer=True) else "",
        redirect_uri=redirect if valid_oidc_url(redirect, issuer=False) else "",
        client_id=client if re.fullmatch(OIDC_CLIENT_PATTERN, client) else "",
        client_secret_configured=bool(settings.oidc_client_secret.get_secret_value().strip()),
        admin_subject_configured=bool(
            re.fullmatch(OIDC_SUBJECT_PATTERN, settings.oidc_admin_subject)
        ),
        local_password_configured=bool(account.password_hash),
        allowed_origins=settings.oidc_origins(),
    )


def propose_policy(policy: LoginPolicy, data: SsoChange, origin: str) -> StoredSso:
    settings = policy.settings
    saved = StoredSso.from_settings(settings)
    provider = data.provider
    if not data.enabled and settings.auth_mode == "oidc":
        if provider is not None:
            raise ValueError
        return saved.model_copy(update={"auth_mode": "local"})
    if provider is None and not data.enabled:
        raise ValueError
    candidate = saved.model_copy(
        update={"auth_mode": "oidc", "oidc_redirect_uri": origin + OIDC_CALLBACK_PATH}
    )
    if provider is not None:
        if (
            provider.issuer_url != saved.oidc_issuer_url
            or provider.client_id != saved.oidc_client_id
        ) and (provider.client_secret is None or provider.admin_subject is None):
            # A client secret and a pairwise subject are scoped to the original issuer/client.
            raise ValueError
        candidate.oidc_issuer_url = provider.issuer_url
        candidate.oidc_client_id = provider.client_id
        if provider.client_secret is not None:
            candidate.oidc_client_secret = provider.client_secret.get_secret_value()
        if provider.admin_subject is not None:
            candidate.oidc_admin_subject = provider.admin_subject.get_secret_value()
    candidate.resolve(settings)
    if not data.enabled:
        candidate.auth_mode = "local"
    if candidate == saved:
        raise ValueError
    return candidate


async def checked_policy(
    session: AsyncSession, session_id: str, revision: str, *, lock: bool
) -> tuple[AdminAccount, LoginPolicy]:
    # Lock in the same order as back-channel logout. Refresh the identity map because
    # require_admin and an earlier phase of the request may have read either row.
    statement = select(AdminAccount).execution_options(populate_existing=True)
    account = await session.scalar(statement.with_for_update() if lock else statement)
    if account is None:
        raise OidcDenied
    policy = resolve_policy(account.sso_settings_ciphertext)
    current = await session.get(
        AdminSession, session_id, populate_existing=True, with_for_update=lock
    )
    if (
        current is None
        or current.revoked_at is not None
        or as_utc(current.expires_at) <= utcnow()
        or current.auth_binding != binding(policy.settings)
        or not hmac.compare_digest(settings_revision(policy, account), revision)
    ):
        raise OidcDenied
    return account, policy
