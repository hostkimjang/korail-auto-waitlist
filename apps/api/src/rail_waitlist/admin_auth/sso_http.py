"""Manage OIDC sign-in with the authenticated administrator's explicit consent."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from redis.exceptions import RedisError
from sqlalchemy import select

from .. import auth
from ..config import OIDC_CALLBACK_PATH
from .account_application import hash_password
from .models import AdminAccount, AdminSession
from .oidc_discovery import IssuerRejected
from .oidc_tokens import OidcDenied
from .schemas import UsernamePasswordCredentials
from .sso_policy import replace_policy, resolve_policy
from .sso_proof import TTL, FirstPassword, consume_proof, finish_proof, first_proof, issue_proof
from .sso_settings import (
    SsoChange,
    SsoResult,
    SsoStatus,
    checked_policy,
    describe_policy,
    propose_policy,
)

router = APIRouter(prefix="/api/v1/auth/sso", tags=["auth"])
SETUP_COOKIE = "__Host-rail_sso_setup"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
CurrentAdmin = Annotated[AdminSession, Depends(auth.require_admin)]


@router.get("/settings")
async def read_settings(session: auth.SessionDependency, current: CurrentAdmin) -> SsoStatus:
    account = await session.scalar(select(AdminAccount))
    if account is None:
        raise HTTPException(409, "admin_account_missing")
    return describe_policy(resolve_policy(account.sso_settings_ciphertext), account)


async def local_credential_check(
    data: SsoChange, account: AdminAccount, *, current_oidc: bool
) -> FirstPassword | None:
    if data.initial_username is not None:
        if (
            not current_oidc
            or data.enabled
            or account.password_hash is not None
            or data.local_password is None
        ):
            raise HTTPException(422, "invalid_initial_password")
        try:
            credentials = UsernamePasswordCredentials(
                username=data.initial_username, password=data.local_password.get_secret_value()
            )
        except ValueError:
            raise HTTPException(422, "invalid_initial_password") from None
        return FirstPassword(
            username=credentials.username, password_hash=await hash_password(credentials.password)
        )
    if current_oidc and data.enabled:
        if data.local_password is not None:
            raise HTTPException(422, "unexpected_local_password")
        return None
    if not account.password_hash:
        raise HTTPException(409, "local_password_required")
    if data.local_password is None or not await auth.verify_password(
        account.password_hash, data.local_password.get_secret_value()
    ):
        raise HTTPException(403, "local_password_invalid")
    return None


@router.post("/settings")
async def change_settings(
    data: SsoChange,
    request: Request,
    response: Response,
    session: auth.SessionDependency,
    current: CurrentAdmin,
) -> SsoResult:
    await auth.auth_rate_limiter.check("sso-settings", request, 5)
    try:
        account, policy = await checked_policy(session, current.id, data.revision, lock=False)
    except OidcDenied:
        raise HTTPException(409, "sso_settings_changed") from None
    settings = policy.settings
    origin = request.headers.get("origin", "")
    if (
        origin not in settings.oidc_origins()
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or (
            settings.auth_mode == "oidc"
            and settings.oidc_redirect_uri != origin + OIDC_CALLBACK_PATH
        )
    ):
        raise HTTPException(403, "sso_https_required")
    try:
        candidate = propose_policy(policy, data, origin)
    except ValueError:
        raise HTTPException(422, "invalid_sso_settings") from None
    # Argon2 and the provider round trip should not delay concurrent logout.
    await session.commit()
    enrollment = await local_credential_check(
        data, account, current_oidc=settings.auth_mode == "oidc"
    )
    if settings.auth_mode == "local" and not data.enabled:
        try:
            account, _ = await checked_policy(session, current.id, data.revision, lock=True)
        except OidcDenied:
            raise HTTPException(409, "sso_settings_changed") from None
        await replace_policy(session, account, candidate, revoke_sessions=False)
        return SsoResult(action="saved")
    proof = first_proof(policy, candidate, current.id, data.revision)
    proof.enrollment = enrollment
    browser = secrets.token_urlsafe(32)
    try:
        url = await issue_proof(request.app.state.seat_status_redis, policy, proof, browser)
    except IssuerRejected:
        raise HTTPException(422, "sso_issuer_rejected") from None
    except (RedisError, OidcDenied, TimeoutError):
        raise HTTPException(503, "sso_verification_unavailable") from None
    response.set_cookie(
        SETUP_COOKIE, browser, max_age=TTL, secure=True, httponly=True, samesite="lax", path="/"
    )
    return SsoResult(action="verify", authorization_url=url)


async def setup_callback(request: Request, session: auth.SessionDependency) -> Response:
    params = request.query_params
    browser = request.cookies.get(SETUP_COOKIE, "")
    redis = request.app.state.seat_status_redis
    try:
        if len(params.getlist("state")) != 1:
            raise OidcDenied
        proof = await consume_proof(redis, params["state"], browser)
        if (
            "error" in params
            or len(params.getlist("iss")) != 1
            or len(params.getlist("code")) != 1
            or not params["code"]
        ):
            raise OidcDenied
        url = await finish_proof(session, redis, proof, browser, params["iss"], params["code"])
        if url is not None:
            return RedirectResponse(url, status_code=303, headers=HEADERS)
        result = RedirectResponse("/?sso=changed", status_code=303, headers=HEADERS)
        auth.clear_auth_cookies(result, secure=True)
    except (OidcDenied, RedisError, TimeoutError):
        await session.rollback()
        result = RedirectResponse("/?sso=failed", status_code=303, headers=HEADERS)
    result.delete_cookie(SETUP_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return result
