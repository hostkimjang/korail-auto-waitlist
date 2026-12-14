"""Bind OIDC grants to the single administrator and serialize refresh and revocation."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Update, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from . import oidc_provider
from .models import AdminAccount, AdminLogout, AdminSession, utcnow
from .oidc_tokens import OidcDenied, parse_object, required_string
from .sso_policy import ALL_OIDC_BINDINGS, current_policy

REFRESH_TIMEOUT = 12
CLAIM_LIFETIME = timedelta(seconds=REFRESH_TIMEOUT + 1)


def digest(settings: Settings, purpose: str, data: str) -> str:
    return hmac.new(
        settings.session_signing_key(), f"oidc:{purpose}:{data}".encode(), hashlib.sha256
    ).hexdigest()


def binding(settings: Settings) -> str:
    if settings.auth_mode == "local":
        return "local"
    return digest(
        settings,
        "binding",
        json.dumps(
            [
                settings.oidc_issuer_url,
                settings.oidc_client_id,
                settings.oidc_admin_subject,
                settings.oidc_redirect_uri,
            ]
        ),
    )


def session_cipher(settings: Settings, record: AdminSession) -> Fernet:
    # A copied ciphertext must not turn a different browser session into a valid grant.
    key = hmac.digest(settings.encryption_key(), b"oidc:" + record.token_hash.encode(), "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


async def initialize_policy(session: AsyncSession, settings: Settings) -> None:
    settings = (await current_policy(session, settings)).settings
    if settings.auth_mode == "oidc" and not await session.scalar(select(AdminAccount.id)):
        # A configured subject owns the singleton even before any browser signs in.
        try:
            async with session.begin_nested():
                session.add(AdminAccount(username="oidc-admin", password_hash=None))
        except IntegrityError:
            if not await session.scalar(select(AdminAccount.id)):
                raise
    now = utcnow()
    await session.execute(
        update(AdminSession)
        .where(
            AdminSession.revoked_at.is_(None),
            (AdminSession.auth_binding != binding(settings))
            | (AdminSession.expires_at <= now)
            | (
                (AdminSession.refresh_ciphertext == "rotating")
                & (AdminSession.verify_before <= now - CLAIM_LIFETIME)
            ),
        )
        .values(revoked_at=now, refresh_ciphertext=None)
        # Let the database compare deadlines. SQLite can return naive timestamps to the ORM.
        .execution_options(synchronize_session="fetch")
    )
    await session.commit()


def store_identity(
    record: AdminSession,
    settings: Settings,
    identity: oidc_provider.Identity,
    nonce: str,
    started: datetime,
) -> None:
    sid_hash = digest(settings, "sid", identity.sid)
    if record.oidc_sid_hash is not None and record.oidc_sid_hash != sid_hash:
        raise OidcDenied
    record.auth_binding = binding(settings)
    record.oidc_sid_hash = sid_hash
    # Leave time for authorization checks before the five-minute ceiling.
    record.verify_before = min(
        started + timedelta(seconds=285), datetime.fromtimestamp(identity.expires, UTC)
    )
    if record.verify_before <= utcnow():
        raise OidcDenied
    data = json.dumps({"refresh": identity.refresh_token, "nonce": nonce}).encode()
    record.refresh_ciphertext = session_cipher(settings, record).encrypt(data).decode()


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def due(record: AdminSession) -> bool:
    return (
        record.refresh_ciphertext == "rotating"
        or record.verify_before is None
        or as_utc(record.verify_before) <= utcnow()
    )


async def logout_received(
    session: AsyncSession, settings: Settings, sid: str, started: datetime
) -> bool:
    # Both callback and logout take the singleton lock before checking this fence.
    return (
        await session.scalar(
            select(AdminLogout.jti_hash)
            .where(
                AdminLogout.auth_binding.in_([binding(settings), ALL_OIDC_BINDINGS]),
                (AdminLogout.sid_hash == digest(settings, "sid", sid))
                | (AdminLogout.sid_hash.is_(None) & (AdminLogout.received_at >= started)),
            )
            .limit(1)
        )
        is not None
    )


async def revoke(session: AsyncSession, settings: Settings, jti: str, sid: str | None) -> None:
    await session.scalar(select(AdminAccount.id).with_for_update())
    now = utcnow()
    session_id = digest(settings, "sid", sid) if sid else None
    await session.execute(
        delete(AdminLogout).where(AdminLogout.received_at < now - timedelta(minutes=6))
    )
    session.add(
        AdminLogout(
            jti_hash=digest(settings, "logout", jti),
            auth_binding=binding(settings),
            sid_hash=session_id,
            received_at=now,
        )
    )
    statement = update(AdminSession).where(
        AdminSession.auth_binding == binding(settings), AdminSession.revoked_at.is_(None)
    )
    if session_id is not None:
        statement = statement.where(AdminSession.oidc_sid_hash == session_id)
    try:
        await session.execute(statement.values(revoked_at=now, refresh_ciphertext=None))
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise OidcDenied from None


_rotations: set[asyncio.Task[bool]] = set()


def _rotation_finished(task: asyncio.Task[bool]) -> None:
    _rotations.discard(task)
    if not task.cancelled():
        task.exception()


async def revalidate(session: AsyncSession, record: AdminSession, settings: Settings) -> bool:
    if not record.oidc_sid_hash or not record.refresh_ciphertext or record.verify_before is None:
        return False
    if not due(record):
        return True
    # The stream or HTTP request can disappear after the provider consumes the refresh token.
    # An independent transaction must finish persisting its replacement even then.
    await session.commit()
    task = asyncio.create_task(
        _refresh(async_sessionmaker(session.bind, expire_on_commit=False), record.id, settings)
    )
    _rotations.add(task)
    task.add_done_callback(_rotation_finished)
    if not await asyncio.shield(task):
        return False
    await session.refresh(record)
    return (
        record.revoked_at is None
        and not due(record)
        and as_utc(record.expires_at) > utcnow()
        and record.auth_binding == binding(settings)
    )


async def _refresh(
    factory: async_sessionmaker[AsyncSession], record_id: str, settings: Settings
) -> bool:
    async with factory() as session:
        record = await session.get(AdminSession, record_id)
        if record is None:
            return False
        return await _claim(session, record, settings)


def _pending_claim(record_id: str, claimed_at: datetime | None) -> Update:
    # A delayed worker must not complete or cancel a newer rotation of the same session.
    return (
        update(AdminSession)
        .where(
            AdminSession.id == record_id,
            AdminSession.revoked_at.is_(None),
            AdminSession.refresh_ciphertext == "rotating",
            AdminSession.verify_before == claimed_at,
        )
        .execution_options(synchronize_session=False)
    )


async def _revoke_claim(session: AsyncSession, record_id: str, claimed_at: datetime | None) -> None:
    await session.execute(
        _pending_claim(record_id, claimed_at).values(revoked_at=utcnow(), refresh_ciphertext=None)
    )
    await session.commit()


async def _claim(session: AsyncSession, record: AdminSession, settings: Settings) -> bool:
    # Claim a single-use refresh token atomically. Waiting requests release their connection
    # between checks. Neither provider I/O nor the wait holds an administrator row lock.
    deadline = asyncio.get_running_loop().time() + CLAIM_LIFETIME.total_seconds()
    while due(record):
        if (
            record.revoked_at is not None
            or record.auth_binding != binding(settings)
            or as_utc(record.expires_at) <= utcnow()
            or not record.refresh_ciphertext
        ):
            return False
        previous = record.refresh_ciphertext
        if previous == "rotating":
            if (
                record.verify_before is None
                or as_utc(record.verify_before) <= utcnow() - CLAIM_LIFETIME
            ):
                await _revoke_claim(session, record.id, record.verify_before)
                return False
        else:
            claimed_at = utcnow()
            claimed = await session.scalar(
                update(AdminSession)
                .where(
                    AdminSession.id == record.id,
                    AdminSession.refresh_ciphertext == previous,
                    AdminSession.revoked_at.is_(None),
                )
                # Keep the session due while recording when the worker took ownership.
                .values(refresh_ciphertext="rotating", verify_before=claimed_at)
                .returning(AdminSession.id)
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            if claimed:
                try:
                    return await rotate(session, record, settings, previous, claimed_at)
                except (asyncio.CancelledError, Exception):
                    # The provider may already have consumed the single-use token.
                    await session.rollback()
                    await _revoke_claim(session, claimed, claimed_at)
                    raise
        if asyncio.get_running_loop().time() >= deadline:
            return False
        await session.commit()
        await asyncio.sleep(0.1)
        await session.refresh(record)
    return (
        record.revoked_at is None
        and record.auth_binding == binding(settings)
        and as_utc(record.expires_at) > utcnow()
    )


async def rotate(
    session: AsyncSession,
    record: AdminSession,
    settings: Settings,
    previous: str,
    claimed_at: datetime,
) -> bool:
    # The final compare-and-set cannot restore a session revoked while the request was in flight.
    try:
        data = parse_object(session_cipher(settings, record).decrypt(previous))
        nonce = required_string(data, "nonce")
        async with asyncio.timeout(REFRESH_TIMEOUT):
            identity = await oidc_provider.exchange(
                settings,
                {"grant_type": "refresh_token", "refresh_token": required_string(data, "refresh")},
                nonce,
            )
        store_identity(record, settings, identity, nonce, claimed_at)
        if as_utc(record.expires_at) <= utcnow():
            raise OidcDenied
    except (InvalidToken, OidcDenied, TimeoutError):
        record.revoked_at = utcnow()
        record.refresh_ciphertext = None
    with session.no_autoflush:
        saved = await session.scalar(
            _pending_claim(record.id, claimed_at)
            .values(
                refresh_ciphertext=record.refresh_ciphertext,
                verify_before=record.verify_before,
                revoked_at=record.revoked_at,
            )
            .returning(AdminSession.id)
        )
        await session.refresh(record)
    await session.commit()
    return saved is not None and record.revoked_at is None
