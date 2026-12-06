from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SessionFactory
from ..domain import OutboxStatus
from ..metrics import OUTBOX_DELIVERIES, OUTBOX_PENDING
from ..notifications import (
    WEBPUSH_HIGH_URGENCY_STATUSES,
    NotificationDeliveryError,
    deliver_notification,
)
from ..outbox import add_outbox_event, normalize_outbox_dedupe_key
from ..outbox_management.models import OutboxEvent
from ..security import secret_box
from .models import NotificationChannel

DELIVERABLE_EVENT_TYPES = (
    "notification.test_requested",
    "notification.dispatch_requested",
)
DELIVERY_BATCH_SIZE = 50
MAX_DELIVERY_ATTEMPTS = 5
MAX_RETRY_DELAY_SECONDS = 1_800

# A missed notification for these statuses eats into a hard action window (payment
# deadline, seat release), so a delivery failure must not stop at the failed channel.
# Same set the high-urgency web push uses; kept as a separate name so the two policies
# can diverge without coupling.
TIME_CRITICAL_NOTIFICATION_STATUSES = WEBPUSH_HIGH_URGENCY_STATUSES

LOGGER = logging.getLogger(__name__)


def _pending_notification_events(now: datetime):
    return (
        select(OutboxEvent)
        .where(
            OutboxEvent.status == OutboxStatus.PENDING,
            OutboxEvent.available_at <= now,
            OutboxEvent.event_type.in_(DELIVERABLE_EVENT_TYPES),
        )
        .order_by(OutboxEvent.created_at)
        .limit(DELIVERY_BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )


def _time_critical_fallback_group(event: OutboxEvent) -> tuple[str, str] | None:
    """Return (watch_id, transition_token) when the event can be matched across channels.

    Only time-critical dispatch events qualify. Events without an explicit transition
    token (legacy rows, test notifications) return None so they never fan out.
    """
    if event.payload.get("status") not in TIME_CRITICAL_NOTIFICATION_STATUSES:
        return None
    if event.payload.get("delivery_fallback"):
        # A fallback copy must never cascade into further copies.
        return None
    watch_id = event.payload.get("watch_id")
    transition_token = event.payload.get("transition_token")
    if not isinstance(watch_id, str) or not watch_id:
        return None
    if not isinstance(transition_token, str) or not transition_token:
        return None
    return watch_id, transition_token


def _original_notification_key(channel_id: str, watch_id: str, transition_token: str) -> str:
    return normalize_outbox_dedupe_key(
        f"notification:{channel_id}:watch:{watch_id}:{transition_token}"
    )


def _fallback_notification_key(channel_id: str, watch_id: str, transition_token: str) -> str:
    return normalize_outbox_dedupe_key(
        f"notification-fallback:{channel_id}:watch:{watch_id}:{transition_token}"
    )


async def _queue_time_critical_fallbacks(
    session: AsyncSession, *, event: OutboxEvent, failed_channel_id: str
) -> None:
    """Queue immediate copies of a failed time-critical notification on other channels.

    Channels that already own a pending or sent copy of the same transition keep their
    copy; only channels without a deliverable copy receive a fallback event. The
    fallback dedupe key makes repeated failures of the same event idempotent.
    """
    group = _time_critical_fallback_group(event)
    if group is None:
        return
    watch_id, transition_token = group
    channels = list(
        (
            await session.scalars(
                select(NotificationChannel).where(NotificationChannel.enabled.is_(True))
            )
        ).all()
    )
    for channel in channels:
        if channel.id == failed_channel_id:
            continue
        original = await session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.dedupe_key
                == _original_notification_key(channel.id, watch_id, transition_token)
            )
        )
        if original is not None and original.status in (OutboxStatus.PENDING, OutboxStatus.SENT):
            continue
        fallback_key = _fallback_notification_key(channel.id, watch_id, transition_token)
        existing = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.dedupe_key == fallback_key)
        )
        if existing is not None:
            continue
        try:
            await add_outbox_event(
                session,
                aggregate_type="notification_channel",
                aggregate_id=channel.id,
                event_type="notification.dispatch_requested",
                payload={
                    **event.payload,
                    "channel_id": channel.id,
                    "delivery_fallback": True,
                    "fallback_from_channel_id": failed_channel_id,
                },
                dedupe_key=fallback_key,
            )
        except IntegrityError:
            # A concurrent worker won the dedupe race; the event it created is equivalent.
            LOGGER.warning(
                "notification fallback dedupe race: event_id=%s channel_id=%s",
                event.id,
                channel.id,
            )
            continue
        LOGGER.info(
            "notification fallback queued: event_id=%s failed_channel=%s channel=%s status=%s",
            event.id,
            failed_channel_id,
            channel.id,
            event.payload.get("status"),
        )


async def deliver_pending_notifications() -> int:
    """Deliver one locked notification outbox batch and persist each result atomically."""

    now = datetime.now(timezone.utc)
    async with SessionFactory() as session:
        events = list((await session.scalars(_pending_notification_events(now))).all())
        delivered = 0
        for event in events:
            channel = await session.get(NotificationChannel, event.aggregate_id)
            if channel is None or not channel.enabled:
                event.status = OutboxStatus.FAILED
                event.processed_at = now
                event.last_error = "channel_missing_or_disabled"
                OUTBOX_DELIVERIES.labels("failed").inc()
                await _queue_time_critical_fallbacks(
                    session, event=event, failed_channel_id=event.aggregate_id
                )
                continue
            event.attempts += 1
            try:
                try:
                    channel_config = secret_box.decrypt_dict(channel.config_ciphertext)
                except RuntimeError as error:
                    raise NotificationDeliveryError("config_decrypt_failed") from error
                await deliver_notification(channel.kind, channel_config, event.payload)
            except NotificationDeliveryError as error:
                # Never persist provider responses, URLs, tokens, or message bodies.
                event.last_error = str(error)[:80]
                if error.disable_channel:
                    channel.enabled = False
                if error.permanent or event.attempts >= MAX_DELIVERY_ATTEMPTS:
                    event.status = OutboxStatus.FAILED
                    event.processed_at = now
                    OUTBOX_DELIVERIES.labels("failed").inc()
                else:
                    event.available_at = now + timedelta(
                        seconds=min(
                            30 * (2 ** (event.attempts - 1)),
                            MAX_RETRY_DELAY_SECONDS,
                        )
                    )
                # Time-critical notifications fan out to other channels as soon as this
                # one fails; the fallback dedupe key keeps repeats of the same failure
                # from queueing duplicate copies.
                await _queue_time_critical_fallbacks(
                    session, event=event, failed_channel_id=channel.id
                )
            else:
                event.status = OutboxStatus.SENT
                event.processed_at = now
                event.last_error = None
                delivered += 1
                OUTBOX_DELIVERIES.labels("sent").inc()
        await session.commit()
        pending = await session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.PENDING)
        )
        OUTBOX_PENDING.set(int(pending or 0))
        return delivered
