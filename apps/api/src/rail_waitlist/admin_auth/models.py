from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class AdminAccount(Base):
    __tablename__ = "admin_accounts"
    __table_args__ = (
        CheckConstraint("singleton_slot = 1", name="ck_admin_account_singleton_slot"),
        CheckConstraint("length(trim(username)) >= 3", name="ck_admin_account_username_nonempty"),
        CheckConstraint(
            "timetable_refresh_interval_seconds BETWEEN 1 AND 300",
            name="ck_admin_account_timetable_refresh_interval_seconds",
        ),
        CheckConstraint(
            "observation_interval_seconds BETWEEN 1 AND 600",
            name="ck_admin_account_observation_interval_seconds",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    singleton_slot: Mapped[int] = mapped_column(Integer, unique=True, default=1)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(512))
    timetable_refresh_interval_seconds: Mapped[int] = mapped_column(
        Integer,
        default=5,
        server_default="5",
    )
    observation_interval_seconds: Mapped[int] = mapped_column(
        Integer,
        default=5,
        server_default="5",
    )
    preferences_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sso_settings_ciphertext: Mapped[str | None] = mapped_column(Text)


class AdminSession(Base):
    __tablename__ = "admin_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    auth_binding: Mapped[str] = mapped_column(String(64), default="local", server_default="local")
    oidc_sid_hash: Mapped[str | None] = mapped_column(String(64))
    refresh_ciphertext: Mapped[str | None] = mapped_column(Text)
    verify_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdminLogout(Base):
    """A short-lived replay record also fences callbacks already exchanging a code."""

    __tablename__ = "admin_logouts"

    jti_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    auth_binding: Mapped[str] = mapped_column(String(64))
    sid_hash: Mapped[str | None] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
