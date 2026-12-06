from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from ..database import SessionFactory
from ..domain import OutboxStatus
from ..metrics import OUTBOX_DELIVERIES, OUTBOX_PENDING
from ..notifications import (
    WEBPUSH_HIGH_URGENCY_STATUSES,
    WEBPUSH_VAPID_AUTH_FAILED_CATEGORY,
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
# A 401/403 VAPID auth failure is transient per attempt, so one failure never disables a
# channel (a key-pair mix-up could otherwise retire every subscription at once). The
# streak of consecutive rejections that proves the subscription can never recover is ten
# sends in a row; reaching it disables the channel and records the reason category.
WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT = 10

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


def _stored_as_utc(value: datetime) -> datetime:
    """Normalize a datetime read back from the store; SQLite round-trips drop tzinfo.

    Stored instants are UTC by convention (the same assumption the deliverable query
    makes in SQL), so a naive value is read as UTC instead of raising on comparison.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _queue_time_critical_fallbacks(
    session: AsyncSession, *, event: OutboxEvent, failed_channel_id: str, now: datetime
) -> None:
    """Queue immediate copies of a failed time-critical notification on other channels.

    Channels that already own a pending or sent copy of the same transition keep their
    copy; only channels without a deliverable copy receive a fallback event. A channel
    whose original is still in its exponential backoff is rescheduled to run now instead
    of queueing a duplicate copy, so the fallback never leaves the batch with both
    copies blocked. The fallback dedupe key makes repeated failures of the same event
    idempotent; the insert runs inside a savepoint so a unique-constraint race with a
    concurrent worker cannot poison the batch session.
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
        if original is not None and original.status is OutboxStatus.SENT:
            continue
        if original is not None and original.status is OutboxStatus.PENDING:
            if _stored_as_utc(original.available_at) <= now:
                # The original is immediately deliverable; it carries the copy alone.
                continue
            # Reschedule a backed-off original to run now instead of queueing a
            # duplicate copy that would deliver the same notification twice.
            original.available_at = now
            LOGGER.info(
                "notification fallback rescheduled backed-off original: event_id=%s channel_id=%s",
                original.id,
                channel.id,
            )
            continue
        fallback_key = _fallback_notification_key(channel.id, watch_id, transition_token)
        existing = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.dedupe_key == fallback_key)
        )
        if existing is not None:
            continue
        try:
            async with session.begin_nested():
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
            # A concurrent worker won the dedupe race; the savepoint keeps the batch
            # session usable and the log carries ids only, never payload or SQL.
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


async def _attempt_channel_send(
    channel: NotificationChannel, event: OutboxEvent
) -> NotificationDeliveryError | None:
    """Send one channel's copy; return the delivery error instead of raising it.

    Independent sends let a slow channel (web push, in particular) run concurrently
    with the others; the batch loop applies each result afterwards.
    """
    try:
        try:
            channel_config = secret_box.decrypt_dict(channel.config_ciphertext)
        except RuntimeError as error:
            raise NotificationDeliveryError("config_decrypt_failed") from error
        await deliver_notification(channel.kind, channel_config, event.payload)
    except NotificationDeliveryError as error:
        return error
    return None


async def _channel_row_moved_during_send(
    session: AsyncSession, channel: NotificationChannel
) -> bool:
    """Whether the channel row moved outside this batch while the send was in flight.

    Re-registration/replacement swaps the subscription in a separate session and an
    admin can disable the channel concurrently, so a result applied after the send may
    describe an older subscription. Snapshot the in-memory values (they already carry
    this batch's own writes once flushed), read the row back, and compare: any
    difference means someone else moved it and the late result must not touch the
    current subscription's streak or state.
    """
    before = (
        channel.enabled,
        channel.consecutive_failures,
        channel.disabled_reason,
        channel.config_ciphertext,
        channel.web_push_device_key,
    )
    await session.flush()
    row = (
        await session.execute(
            select(
                NotificationChannel.enabled,
                NotificationChannel.consecutive_failures,
                NotificationChannel.disabled_reason,
                NotificationChannel.config_ciphertext,
                NotificationChannel.web_push_device_key,
            ).where(NotificationChannel.id == channel.id)
        )
    ).first()
    return row is None or tuple(row) != before


async def _apply_channel_state(
    session: AsyncSession, channel: NotificationChannel, **values: object
) -> bool:
    """Write channel state only while the subscription identity still matches.

    The comparison read above does not lock the row: a re-registration can commit
    between that read and this write, and a plain primary-key UPDATE would then
    stamp the old subscription's streak and reason onto the new subscription.
    Keying the UPDATE on the identity columns turns that race into a no-op — the
    event result is recorded either way — and syncing the committed values back
    keeps this batch's own accumulation consistent for later events.
    """
    result = await session.execute(
        update(NotificationChannel)
        .where(
            NotificationChannel.id == channel.id,
            NotificationChannel.web_push_device_key == channel.web_push_device_key,
            NotificationChannel.config_ciphertext == channel.config_ciphertext,
        )
        .values(**values)
    )
    if result.rowcount == 1:
        for field, value in values.items():
            set_committed_value(channel, field, value)
        return True
    return False


async def deliver_pending_notifications() -> int:
    """Deliver one locked notification outbox batch, sending channels independently."""

    now = datetime.now(timezone.utc)
    async with SessionFactory() as session:
        events = list((await session.scalars(_pending_notification_events(now))).all())
        attempts: list[tuple[OutboxEvent, NotificationChannel | None]] = [
            (event, await session.get(NotificationChannel, event.aggregate_id)) for event in events
        ]
        sendable: list[tuple[int, OutboxEvent, NotificationChannel]] = [
            (index, event, channel)
            for index, (event, channel) in enumerate(attempts)
            if channel is not None and channel.enabled
        ]
        send_results = await asyncio.gather(
            *(_attempt_channel_send(channel, event) for _, event, channel in sendable),
            return_exceptions=True,
        )
        results_by_index = dict(zip([index for index, _, _ in sendable], send_results, strict=True))
        delivered = 0

        for index, (event, channel) in enumerate(attempts):
            if index not in results_by_index:
                # Not sent: the channel was missing or already disabled when this batch was
                # locked. Judge "was it sent?" by the pre-send sendable snapshot, not by
                # re-reading the mutable enabled flag: an earlier event in this batch may
                # have disabled the channel after this send already returned a result.
                event.status = OutboxStatus.FAILED
                event.processed_at = now
                event.last_error = "channel_missing_or_disabled"
                OUTBOX_DELIVERIES.labels("failed").inc()
                await _queue_time_critical_fallbacks(
                    session, event=event, failed_channel_id=event.aggregate_id, now=now
                )
                continue
            assert channel is not None  # sendable snapshot guarantees a live channel here
            event.attempts += 1
            result = results_by_index[index]
            if isinstance(result, NotificationDeliveryError):
                error: NotificationDeliveryError | None = result
            elif result is None:
                error = None
            else:
                # An unexpected transport failure must roll the whole batch back so the
                # worker retries it, matching the pre-concurrent behaviour.
                raise result
            if error is None:
                event.status = OutboxStatus.SENT
                event.processed_at = now
                event.last_error = None
                delivered += 1
                OUTBOX_DELIVERIES.labels("sent").inc()
                # A delivered copy is the strongest proof the subscription is healthy:
                # keep the result above even when the row moved on during the send, then
                # reset the streak. An earlier event in this same batch that disabled the
                # channel on the threshold is transient evidence and gets undone here,
                # while a 404/410/400 disable (the subscription itself is gone) and an
                # admin disable stay off — a raced success cannot resurrect them.
                if not await _channel_row_moved_during_send(session, channel):
                    values: dict[str, object] = {}
                    if channel.consecutive_failures:
                        values["consecutive_failures"] = 0
                    if (
                        not channel.enabled
                        and channel.disabled_reason == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
                    ):
                        values["enabled"] = True
                        values["disabled_reason"] = None
                    if values:
                        await _apply_channel_state(session, channel, **values)
            else:
                # Never persist provider responses, URLs, tokens, or message bodies.
                event.last_error = str(error)[:80]
                channel_disabled = False
                if await _channel_row_moved_during_send(session, channel):
                    # The row moved outside this batch while the send was in flight
                    # (re-registration/replacement swapped the subscription, or an admin
                    # disabled it). The failure belongs to the old subscription: record
                    # the event outcome only and leave the current subscription's streak
                    # and state alone.
                    pass
                elif error.disable_channel:
                    # A permanent failure retires the channel even when an earlier event
                    # in this batch already disabled it on the threshold: keep this
                    # send's result and promote the reason to the permanent category so
                    # a later success cannot revive the channel — success only revives
                    # the transient VAPID auth category.
                    channel_disabled = await _apply_channel_state(
                        session,
                        channel,
                        enabled=False,
                        disabled_reason=error.category,
                    )
                elif not channel.enabled:
                    # An earlier event in this batch already turned the channel off (the
                    # threshold on a transient category). This send really happened, so
                    # keep its result and stop retrying immediately instead of counting
                    # a streak on a channel that is already retired.
                    channel_disabled = True
                elif error.category == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY:
                    # 401/403 stay transient on their own, but a subscription rejected
                    # on every send can never recover; once the streak reaches the limit
                    # disable the channel and record the reason instead of retrying it
                    # forever.
                    failures = channel.consecutive_failures + 1
                    reached_limit = failures >= WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT
                    values: dict[str, object] = {"consecutive_failures": failures}
                    if reached_limit:
                        values["enabled"] = False
                        values["disabled_reason"] = error.category
                    if await _apply_channel_state(session, channel, **values) and reached_limit:
                        channel_disabled = True
                        LOGGER.info(
                            "notification channel auto-disabled after consecutive failures:"
                            " channel_id=%s category=%s consecutive_failures=%s",
                            channel.id,
                            error.category,
                            failures,
                        )
                if error.permanent or channel_disabled or event.attempts >= MAX_DELIVERY_ATTEMPTS:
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
                    session, event=event, failed_channel_id=channel.id, now=now
                )
        await session.commit()
        pending = await session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.PENDING)
        )
        OUTBOX_PENDING.set(int(pending or 0))
        return delivered
