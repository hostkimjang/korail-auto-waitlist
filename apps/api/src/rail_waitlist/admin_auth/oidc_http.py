"""OIDC login, callback and signed back-channel logout."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from redis.exceptions import RedisError
from sqlalchemy import select

from ..auth import SessionDependency, auth_rate_limiter, prepare_session, set_auth_cookies
from ..maintenance.gate import MaintenanceGate
from . import oidc_provider
from .models import AdminAccount, utcnow
from .oidc_sessions import digest, logout_received, revoke, store_identity
from .oidc_tokens import OidcDenied, check_logout, parse_object, required_string
from .sso_http import SETUP_COOKIE, setup_callback
from .sso_policy import LoginPolicy, current_policy, resolve_policy
from .sso_proof import STATE_PREFIX

router = APIRouter(prefix="/api/v1/auth/oidc", tags=["auth"])
FLOW_COOKIE = "__Host-rail_oidc"
FLOW_TTL = 300
FLOW_WINDOW = timedelta(seconds=FLOW_TTL)
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


async def configured(session: SessionDependency) -> LoginPolicy:
    policy = await current_policy(session)
    if policy.settings.auth_mode != "oidc":
        raise HTTPException(404, "not found")
    await session.commit()
    return policy


def flow_key(policy: LoginPolicy, state: str, browser: str) -> str:
    return "rail:oidc:flow:" + digest(
        policy.settings, "flow", f"{policy.revision}:{state}:{browser}"
    )


@router.post("/start")
async def start(request: Request, session: SessionDependency) -> Response:
    started_at = utcnow()
    policy = await configured(session)
    settings = policy.settings
    origin = "https://" + urlsplit(settings.oidc_redirect_uri).netloc
    if (
        request.headers.get("origin") != origin
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        raise HTTPException(403, "invalid login origin")
    await auth_rate_limiter.check("oidc", request, 10)
    browser, state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    try:
        authorization = await oidc_provider.authorization_url(settings, state, nonce, verifier)
        async with asyncio.timeout(3):
            saved = await request.app.state.seat_status_redis.set(
                flow_key(policy, state, browser),
                json.dumps(
                    {"nonce": nonce, "verifier": verifier, "started_at": started_at.isoformat()}
                ),
                ex=FLOW_TTL,
                nx=True,
            )
    except OidcDenied:
        return RedirectResponse("/?login=failed", status_code=303, headers=HEADERS)
    except (RedisError, TimeoutError):
        saved = False
    if not saved:
        raise HTTPException(503, "login unavailable")
    response = RedirectResponse(authorization, status_code=303, headers=HEADERS)
    response.set_cookie(
        FLOW_COOKIE, browser, max_age=FLOW_TTL, secure=True, httponly=True, samesite="lax", path="/"
    )
    return response


async def exchange_callback(
    request: Request, policy: LoginPolicy
) -> tuple[oidc_provider.Identity, str, datetime]:
    settings = policy.settings
    params = request.query_params
    browser = request.cookies.get(FLOW_COOKIE)
    if (
        not browser
        or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", browser)
        or "error" in params
        or len(params.getlist("state")) != 1
        or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", params["state"])
        or len(params.getlist("code")) != 1
        or not params["code"]
        or len(params.getlist("iss")) != 1
        or params["iss"] != settings.oidc_issuer_url
    ):
        raise OidcDenied
    async with asyncio.timeout(3):
        raw = await request.app.state.seat_status_redis.getdel(
            flow_key(policy, params["state"], browser)
        )
    if not isinstance(raw, str):
        raise OidcDenied
    flow = parse_object(raw.encode())
    try:
        started_at = datetime.fromisoformat(required_string(flow, "started_at"))
    except ValueError:
        raise OidcDenied from None
    if started_at.tzinfo is None or not timedelta(0) <= utcnow() - started_at < FLOW_WINDOW:
        raise OidcDenied
    nonce = required_string(flow, "nonce")
    identity = await oidc_provider.exchange(
        settings,
        {
            "grant_type": "authorization_code",
            "redirect_uri": settings.oidc_redirect_uri,
            "code": params["code"],
            "code_verifier": required_string(flow, "verifier"),
        },
        nonce,
    )
    return identity, nonce, started_at


@router.get("/callback")
async def callback(request: Request, session: SessionDependency) -> Response:
    if SETUP_COOKIE in request.cookies and request.query_params.get("state", "").startswith(
        STATE_PREFIX
    ):
        with MaintenanceGate.configured().operation():
            return await setup_callback(request, session)
    policy = await configured(session)
    settings = policy.settings
    exchange_started = utcnow()
    try:
        identity, nonce, login_started = await exchange_callback(request, policy)
        account = await session.scalar(select(AdminAccount).with_for_update())
        if (
            account is None
            or resolve_policy(account.sso_settings_ciphertext).revision != policy.revision
            or utcnow() - login_started >= FLOW_WINDOW
            or await logout_received(session, settings, identity.sid, login_started)
        ):
            raise OidcDenied
        record, token, csrf = prepare_session(session)
        store_identity(record, settings, identity, nonce, exchange_started)
        account.last_login_at = utcnow()
        await session.commit()
        response = RedirectResponse("/", status_code=303, headers=HEADERS)
        set_auth_cookies(response, token, csrf, record.expires_at, secure=True)
    except (OidcDenied, RedisError, TimeoutError):
        await session.rollback()
        response = RedirectResponse("/?login=failed", status_code=303, headers=HEADERS)
    response.delete_cookie(FLOW_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.post("/backchannel-logout")
async def backchannel_logout(request: Request, session: SessionDependency) -> Response:
    policy = await configured(session)
    settings = policy.settings
    await auth_rate_limiter.check("oidc-logout", request, 60)
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/x-www-form-urlencoded"
    ):
        raise HTTPException(400, "invalid logout request")
    try:
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 65536:
                raise OidcDenied
            body.extend(part)
        form = parse_qs(body.decode("ascii"), keep_blank_values=True, max_num_fields=8)
        if len(form.get("logout_token", [])) != 1:
            raise OidcDenied
        claims = await oidc_provider.verify_token(settings, form["logout_token"][0], logout=True)
        jti, sid = check_logout(claims, settings)
        await revoke(session, settings, jti, sid)
    except (OidcDenied, ValueError):
        raise HTTPException(400, "invalid logout request") from None
    return Response(status_code=200, headers=HEADERS)
