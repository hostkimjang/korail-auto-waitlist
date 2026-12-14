from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit

from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .admin_auth.account_application import (
    add_initial_account,
    count_accounts,
    hash_password,
    password_hasher,
)
from .admin_auth.models import AdminAccount, AdminSession
from .admin_auth.oidc_sessions import binding, revalidate
from .admin_auth.schemas import AuthStatus, LoginResult, UsernamePasswordCredentials
from .admin_auth.sso_policy import current_policy, resolve_policy
from .config import Settings, get_settings
from .database import get_session

SESSION_COOKIE = "rail_admin_session"
CSRF_COOKIE = "rail_csrf"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
REGISTRATION_ATTEMPTS_PER_MINUTE = 5
LOGIN_ATTEMPTS_PER_MINUTE = 10
INVALID_LOGIN_DETAIL = "invalid username or password"

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]

# PasswordHasher uses Argon2id by default. The dummy hash makes unknown-user and wrong-password
# paths perform the same expensive verification operation without storing a second account.
DUMMY_PASSWORD_HASH = password_hasher.hash("not-a-real-account-password")


class AuthRateLimiter:
    def __init__(self) -> None:
        self._attempts: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, bucket: str, request: Request, limit: int) -> None:
        # X-Forwarded-For is intentionally ignored; trusted-proxy handling belongs at the edge.
        client_ip = request.client.host if request.client else "unknown"
        key = (bucket, client_ip)
        now = time.monotonic()
        async with self._lock:
            attempts = self._attempts[key]
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= limit:
                retry_after = max(1, int(60 - (now - attempts[0])))
                raise HTTPException(
                    429,
                    "too many authentication attempts",
                    headers={"Retry-After": str(retry_after)},
                )
            attempts.append(now)


auth_rate_limiter = AuthRateLimiter()


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def keyed_hash(purpose: str, value: str, settings: Settings | None = None) -> str:
    key = (settings or get_settings()).session_signing_key()
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def sign_session_token(raw: str, settings: Settings | None = None) -> str:
    signature = hmac.new(
        (settings or get_settings()).session_signing_key(), raw.encode(), hashlib.sha256
    ).digest()
    encoded = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return f"{raw}.{encoded}"


def verify_session_token(token: str, settings: Settings | None = None) -> str | None:
    try:
        raw, supplied = token.rsplit(".", 1)
    except ValueError:
        return None
    if not raw.isascii() or not supplied.isascii():
        return None
    expected = sign_session_token(raw, settings).rsplit(".", 1)[1]
    return raw if hmac.compare_digest(supplied, expected) else None


def loopback_same_origin(request: Request) -> str | None:
    """Return the request's own loopback origin when a browser on this computer calls the app.

    The installed proxy publishes only on loopback and forwards the browser's Host header.
    A browser sends the address it requested as Host and the page origin as Origin, so an
    exact match on a loopback host means the page itself came from this app at that address.
    Another local port, a rebinding hostname or a remote origin yields a different Origin or
    a non-loopback Host and must still be listed in AUTH_ALLOWED_ORIGINS. The CSRF token
    check that follows is unchanged. When the browser sends Fetch Metadata, it must also say
    same-origin, so a proxy that rewrote Host to the loopback backend cannot widen this trust.
    """
    origin = request.headers.get("origin", "").rstrip("/")
    host = request.headers.get("host", "")
    if not origin or not host:
        return None
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site != "same-origin":
        return None
    try:
        parts = urlsplit(origin)
        hostname = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or origin != f"{parts.scheme}://{host}":
        return None
    if hostname == "localhost":
        return origin
    try:
        loopback = hostname is not None and ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return None
    return origin if loopback else None


def require_trusted_origin(request: Request, settings: Settings | None = None) -> None:
    configured = settings or get_settings()
    origin = request.headers.get("origin", "").rstrip("/")
    if origin and (
        origin in configured.auth_allowed_origins or loopback_same_origin(request) is not None
    ):
        return
    raise HTTPException(403, "untrusted or missing Origin")


def auth_cookie_secure(request: Request, settings: Settings) -> bool:
    """Mark auth cookies Secure except for plain-HTTP loopback same-origin requests.

    Secure keeps a remote HTTPS session cookie off plain-text networks. A loopback request
    never leaves this computer, and some browsers refuse a Secure cookie sent over plain HTTP
    even on loopback, which would make local sign-in silently fail.
    """
    if not settings.auth_cookie_secure:
        return False
    origin = loopback_same_origin(request)
    return origin is None or not origin.startswith("http://")


async def _bound_session(
    session: AsyncSession, token: str | None
) -> tuple[AdminSession, Settings] | None:
    if not token:
        return None
    raw = verify_session_token(token)
    if raw is None:
        return None
    result = await session.execute(
        select(AdminSession, AdminAccount.sso_settings_ciphertext)
        .outerjoin(AdminAccount, AdminAccount.singleton_slot == 1)
        .where(AdminSession.token_hash == keyed_hash("session", raw))
    )
    row = result.tuples().one_or_none()
    if row is None:
        return None
    admin_session, ciphertext = row
    if admin_session.revoked_at is not None or ensure_aware(admin_session.expires_at) <= utcnow():
        return None
    settings = resolve_policy(ciphertext).settings
    if admin_session.auth_binding != binding(settings):
        return None
    return admin_session, settings


async def resolve_admin_session(
    session: AsyncSession, token: str | None, *, touch: bool = False
) -> AdminSession | None:
    bound = await _bound_session(session, token)
    if bound is None:
        return None
    admin_session, settings = bound
    if settings.auth_mode == "oidc" and not await revalidate(session, admin_session, settings):
        return None
    if touch:
        admin_session.last_seen_at = utcnow()
    return admin_session


def _require_csrf(
    request: Request, current: AdminSession, csrf_cookie: str | None, csrf_header: str | None
) -> None:
    require_trusted_origin(request)
    if (
        not csrf_cookie
        or not csrf_header
        or not csrf_cookie.isascii()
        or not csrf_header.isascii()
        or not hmac.compare_digest(csrf_cookie, csrf_header)
        or not hmac.compare_digest(current.csrf_hash, keyed_hash("csrf", csrf_header))
    ):
        raise HTTPException(403, "CSRF validation failed")


async def require_admin(
    request: Request,
    session: SessionDependency,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    csrf_cookie: Annotated[str | None, Cookie(alias=CSRF_COOKIE)] = None,
    csrf_header: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> AdminSession:
    admin_session = await resolve_admin_session(session, session_cookie, touch=True)
    if admin_session is None:
        raise HTTPException(401, "admin authentication required")
    if request.method in UNSAFE_METHODS:
        _require_csrf(request, admin_session, csrf_cookie, csrf_header)
    await session.commit()
    return admin_session


def set_auth_cookies(
    response: Response, token: str, csrf: str, expires_at: datetime, *, secure: bool
) -> None:
    max_age = max(0, int((expires_at - utcnow()).total_seconds()))
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        expires=expires_at,
        secure=secure,
        httponly=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=max_age,
        expires=expires_at,
        secure=secure,
        httponly=False,
        samesite="strict",
        path="/",
    )


def clear_auth_cookies(response: Response, *, secure: bool) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        secure=secure,
        httponly=True,
        samesite="strict",
        path="/",
    )
    response.delete_cookie(
        CSRF_COOKIE,
        secure=secure,
        httponly=False,
        samesite="strict",
        path="/",
    )


def prepare_session(session: AsyncSession) -> tuple[AdminSession, str, str]:
    settings = get_settings()
    raw = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    record = AdminSession(
        token_hash=keyed_hash("session", raw),
        csrf_hash=keyed_hash("csrf", csrf),
        expires_at=utcnow() + timedelta(hours=settings.auth_session_hours),
    )
    session.add(record)
    return record, sign_session_token(raw), csrf


async def verify_password(password_hash: str, password: str) -> bool:
    try:
        return bool(await asyncio.to_thread(password_hasher.verify, password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


@router.get("/status", response_model=AuthStatus)
async def auth_status(
    session: SessionDependency,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> AuthStatus:
    count = await count_accounts(session)
    current = await resolve_admin_session(session, session_cookie)
    settings = (await current_policy(session)).settings
    registration_allowed = (
        settings.auth_mode == "local" and count == 0 and settings.auth_initial_registration_enabled
    )
    return AuthStatus(
        auth_mode=settings.auth_mode,
        configured=count > 0,
        authenticated=current is not None,
        registration_allowed=registration_allowed,
        session_expires_at=current.expires_at if current else None,
    )


@router.post("/register", response_model=LoginResult)
async def register(
    data: UsernamePasswordCredentials,
    request: Request,
    response: Response,
    session: SessionDependency,
) -> LoginResult:
    if (await current_policy(session)).settings.auth_mode != "local":
        raise HTTPException(403, "password authentication disabled")
    require_trusted_origin(request)
    await auth_rate_limiter.check("registration", request, REGISTRATION_ATTEMPTS_PER_MINUTE)
    if await count_accounts(session):
        raise HTTPException(409, "admin account is already configured")
    if not get_settings().auth_initial_registration_enabled:
        raise HTTPException(403, "initial administrator registration is disabled")

    await add_initial_account(session, data)
    admin_session, signed_token, csrf = prepare_session(session)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "admin account is already configured") from None

    set_auth_cookies(
        response,
        signed_token,
        csrf,
        admin_session.expires_at,
        secure=auth_cookie_secure(request, get_settings()),
    )
    return LoginResult(authenticated=True, expires_at=admin_session.expires_at)


@router.post("/login", response_model=LoginResult)
async def login(
    data: UsernamePasswordCredentials,
    request: Request,
    response: Response,
    session: SessionDependency,
) -> LoginResult:
    if (await current_policy(session)).settings.auth_mode != "local":
        raise HTTPException(403, "password authentication disabled")
    require_trusted_origin(request)
    await auth_rate_limiter.check("login", request, LOGIN_ATTEMPTS_PER_MINUTE)
    account = await session.scalar(select(AdminAccount).with_for_update())
    # A concurrent SSO change must not leave a new password session after revocation.
    if account and resolve_policy(account.sso_settings_ciphertext).settings.auth_mode != "local":
        raise HTTPException(403, "password authentication disabled")
    if account and account.username != data.username:
        account = None
    password_hash = (
        account.password_hash if account and account.password_hash else DUMMY_PASSWORD_HASH
    )
    verified = await verify_password(password_hash, data.password)
    if account is None or not account.password_hash or not verified:
        raise HTTPException(401, INVALID_LOGIN_DETAIL)

    if await asyncio.to_thread(password_hasher.check_needs_rehash, account.password_hash):
        account.password_hash = await hash_password(data.password)
        account.password_changed_at = utcnow()
    account.last_login_at = utcnow()
    admin_session, signed_token, csrf = prepare_session(session)
    await session.commit()
    set_auth_cookies(
        response,
        signed_token,
        csrf,
        admin_session.expires_at,
        secure=auth_cookie_secure(request, get_settings()),
    )
    return LoginResult(authenticated=True, expires_at=admin_session.expires_at)


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    session: SessionDependency,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    csrf_cookie: Annotated[str | None, Cookie(alias=CSRF_COOKIE)] = None,
    csrf_header: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    # Revocation must not start a refresh or wait for the provider to come back online.
    bound = await _bound_session(session, session_cookie)
    if bound is None:
        raise HTTPException(401, "admin authentication required")
    current, settings = bound
    _require_csrf(request, current, csrf_cookie, csrf_header)
    current.revoked_at = utcnow()
    current.last_seen_at = current.revoked_at
    current.refresh_ciphertext = None
    await session.commit()
    clear_auth_cookies(response, secure=auth_cookie_secure(request, settings))
    response.status_code = 204
    return response
