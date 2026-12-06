from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from rail_waitlist import worker as worker_module
from rail_waitlist.domain import NotificationKind, OutboxStatus
from rail_waitlist.models import NotificationChannel, OutboxEvent
from rail_waitlist.notification_management import delivery as delivery_module
from rail_waitlist.notifications import (
    WEBPUSH_VAPID_AUTH_FAILED_CATEGORY,
    NotificationDeliveryError,
)
from rail_waitlist.security import secret_box


class DeliveryCounter:
    def __init__(self) -> None:
        self.results: list[str] = []

    def labels(self, result: str) -> DeliveryCounter:
        self.results.append(result)
        return self

    def inc(self) -> None:
        return None


class PendingGauge:
    def __init__(self) -> None:
        self.values: list[int] = []

    def set(self, value: int) -> None:
        self.values.append(value)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _event(
    aggregate_id: str,
    dedupe_key: str,
    *,
    message: str,
    created_at: datetime,
    available_at: datetime | None = None,
    event_type: str = "notification.test_requested",
    attempts: int = 0,
) -> OutboxEvent:
    return OutboxEvent(
        aggregate_type="notification_channel",
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload={"message": message},
        dedupe_key=dedupe_key,
        attempts=attempts,
        available_at=available_at or created_at,
        created_at=created_at,
    )


def _configure_owner(app, monkeypatch: pytest.MonkeyPatch) -> tuple[DeliveryCounter, PendingGauge]:
    counter = DeliveryCounter()
    gauge = PendingGauge()
    monkeypatch.setattr(delivery_module, "SessionFactory", app.state.test_session_factory)
    monkeypatch.setattr(delivery_module, "OUTBOX_DELIVERIES", counter)
    monkeypatch.setattr(delivery_module, "OUTBOX_PENDING", gauge)
    return counter, gauge


async def test_delivery_isolates_decrypt_failure_and_sends_following_event(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        poison_channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="poison",
            config_ciphertext="not-a-fernet-token",
        )
        normal_channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="normal",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
        )
        session.add_all([poison_channel, normal_channel])
        await session.flush()
        poison = _event(
            poison_channel.id,
            "poison-event",
            message="poison",
            created_at=now - timedelta(seconds=1),
            attempts=4,
        )
        normal = _event(normal_channel.id, "normal-event", message="normal", created_at=now)
        session.add_all([poison, normal])
        await session.commit()
        poison_id, normal_id = poison.id, normal.id

    delivered_messages: list[str] = []

    async def fake_deliver(_kind, _config, payload) -> None:
        delivered_messages.append(payload["message"])

    monkeypatch.setattr(delivery_module, "deliver_notification", fake_deliver)

    assert await delivery_module.deliver_pending_notifications() == 1

    async with factory() as session:
        poison = await session.get(OutboxEvent, poison_id)
        normal = await session.get(OutboxEvent, normal_id)
        assert poison is not None and normal is not None
        assert poison.status is OutboxStatus.FAILED
        assert poison.attempts == 5
        assert poison.last_error == "config_decrypt_failed"
        assert poison.processed_at is not None
        assert normal.status is OutboxStatus.SENT
        assert normal.attempts == 1
        assert normal.last_error is None
        assert normal.processed_at is not None
    assert delivered_messages == ["normal"]
    assert counter.results == ["failed", "sent"]
    assert gauge.values == [0]


async def test_delivery_marks_missing_and_disabled_channels_terminal(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        disabled = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="disabled",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
            enabled=False,
        )
        session.add(disabled)
        await session.flush()
        missing = _event(
            "missing-channel", "missing-channel-event", message="missing", created_at=now
        )
        disabled_event = _event(
            disabled.id,
            "disabled-channel-event",
            message="disabled",
            created_at=now + timedelta(microseconds=1),
        )
        session.add_all([missing, disabled_event])
        await session.commit()
        event_ids = [missing.id, disabled_event.id]

    async def fail_if_called(*_args) -> None:
        raise AssertionError("disabled or missing channels must not invoke delivery")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_if_called)
    assert await delivery_module.deliver_pending_notifications() == 0

    async with factory() as session:
        events = [await session.get(OutboxEvent, event_id) for event_id in event_ids]
        assert all(event is not None for event in events)
        assert all(event.status is OutboxStatus.FAILED for event in events if event is not None)
        assert all(event.attempts == 0 for event in events if event is not None)
        assert all(
            event.last_error == "channel_missing_or_disabled"
            for event in events
            if event is not None
        )
        assert all(event.processed_at is not None for event in events if event is not None)
    assert counter.results == ["failed", "failed"]
    assert gauge.values == [0]


async def test_expired_web_push_disables_only_that_device(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        expired = NotificationChannel(
            kind=NotificationKind.WEB_PUSH,
            name="expired phone",
            config_ciphertext=secret_box.encrypt_dict({"device": "expired"}),
        )
        active = NotificationChannel(
            kind=NotificationKind.WEB_PUSH,
            name="active desktop",
            config_ciphertext=secret_box.encrypt_dict({"device": "active"}),
        )
        session.add_all([expired, active])
        await session.flush()
        expired_event = _event(
            expired.id,
            "expired-web-push",
            message="expired",
            created_at=now,
        )
        active_event = _event(
            active.id,
            "active-web-push",
            message="active",
            created_at=now + timedelta(microseconds=1),
        )
        session.add_all([expired_event, active_event])
        await session.commit()
        expired_id, active_id = expired.id, active.id
        expired_event_id, active_event_id = expired_event.id, active_event.id

    async def deliver_by_device(_kind, config, _payload) -> None:
        if config["device"] == "expired":
            raise NotificationDeliveryError(
                "webpush_subscription_expired",
                permanent=True,
                disable_channel=True,
            )

    monkeypatch.setattr(delivery_module, "deliver_notification", deliver_by_device)
    assert await delivery_module.deliver_pending_notifications() == 1

    async with factory() as session:
        expired = await session.get(NotificationChannel, expired_id)
        active = await session.get(NotificationChannel, active_id)
        expired_event = await session.get(OutboxEvent, expired_event_id)
        active_event = await session.get(OutboxEvent, active_event_id)

    assert expired is not None and expired.enabled is False
    assert expired.disabled_reason == "webpush_subscription_expired"
    assert expired.consecutive_failures == 0
    assert active is not None and active.enabled is True
    assert active.disabled_reason is None
    assert expired_event is not None and expired_event.status is OutboxStatus.FAILED
    assert active_event is not None and active_event.status is OutboxStatus.SENT
    assert counter.results == ["failed", "sent"]
    assert gauge.values == [0]


async def _create_channel(factory, name: str, device: str) -> str:
    async with factory() as session:
        channel = NotificationChannel(
            kind=NotificationKind.WEB_PUSH,
            name=name,
            config_ciphertext=secret_box.encrypt_dict({"device": device}),
        )
        session.add(channel)
        await session.flush()
        await session.commit()
        return channel.id


async def _send_one_event(factory, channel_id: str, dedupe_key: str, created_at: datetime) -> str:
    async with factory() as session:
        event = _event(channel_id, dedupe_key, message=dedupe_key, created_at=created_at)
        session.add(event)
        await session.commit()
        return event.id


async def test_vapid_auth_failures_auto_disable_channel_after_limit(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """① 401/403이 연속 한도에 도달하면 그 채널만 자동 비활성화되고 사유가 남는다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "stale phone", "stale")

    async def fail_with_vapid_auth(_kind, _config, _payload) -> None:
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_with_vapid_auth)

    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT
    event_ids: list[str] = []
    for round_index in range(limit):
        event_ids.append(
            await _send_one_event(
                factory,
                channel_id,
                f"vapid-round-{round_index}",
                now - timedelta(seconds=limit - round_index),
            )
        )
        await delivery_module.deliver_pending_notifications()
        if round_index == limit - 2:
            async with factory() as session:
                channel = await session.get(NotificationChannel, channel_id)
                assert channel is not None
                # 한 번의 한도 미만에서는 일시 오류로 유지한다(키 오인 시 대량 정리 방지).
                assert channel.enabled is True
                assert channel.consecutive_failures == limit - 1
                assert channel.disabled_reason is None

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        events = [await session.get(OutboxEvent, event_id) for event_id in event_ids]
        assert channel is not None
        assert channel.enabled is False
        assert channel.consecutive_failures == limit
        assert channel.disabled_reason == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert events[limit - 1] is not None
        assert events[limit - 1].status is OutboxStatus.FAILED
        assert events[limit - 1].last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        for event in events[: limit - 1]:
            assert event is not None
            # 한도 미만 라운드의 이벤트는 백오프 대기 중인 채로 남아 이후 종결된다.
            assert event.status is OutboxStatus.PENDING
            assert event.attempts == 1
    # 게이지는 종결된 이벤트만 기록한다: 한도 미만 라운드는 백오프 PENDING 유지.
    assert counter.results == ["failed"]
    assert gauge.values[-1] == limit - 1


async def test_successful_send_resets_consecutive_failure_streak(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """② 중간에 성공하면 카운터가 0으로 리셋되고 한도 누적이 처음부터 다시 시작된다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "flaky phone", "flaky")

    async def flaky_deliver(_kind, _config, payload) -> None:
        if payload["message"] == "recovered":
            return
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", flaky_deliver)

    for round_index in range(5):
        await _send_one_event(
            factory,
            channel_id,
            f"stale-round-{round_index}",
            now - timedelta(seconds=10 - round_index),
        )
        await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        assert channel.enabled is True
        assert channel.consecutive_failures == 5

    await _send_one_event(factory, channel_id, "recovered", now - timedelta(seconds=4))
    await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        assert channel.enabled is True
        assert channel.consecutive_failures == 0
        assert channel.disabled_reason is None

    for round_index in range(9):
        await _send_one_event(
            factory,
            channel_id,
            f"stale-round-2-{round_index}",
            now - timedelta(seconds=3 - round_index * 0.001),
        )
        await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        # 리셋 후에는 한도까지 다시 채워야 정리된다.
        assert channel.enabled is True
        assert channel.consecutive_failures == 9
    # 종결된 이벤트는 성공 1건뿐이고, 나머지 14건은 백오프 PENDING으로 남는다.
    assert counter.results == ["sent"]
    assert gauge.values[-1] == 14


async def test_auto_disabled_channel_gets_no_new_delivery_attempts(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """③ 자동 비활성화된 채널의 신규 알림은 재시도 없이 즉시 종결된다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "retired phone", "retired")

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.enabled = False
        channel.consecutive_failures = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT
        channel.disabled_reason = WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        await session.commit()

    event_id = await _send_one_event(factory, channel_id, "after-auto-disable", now)

    async def fail_if_called(*_args) -> None:
        raise AssertionError("auto-disabled channels must not invoke delivery")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_if_called)
    assert await delivery_module.deliver_pending_notifications() == 0

    async with factory() as session:
        event = await session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.status is OutboxStatus.FAILED
        assert event.attempts == 0
        assert event.last_error == "channel_missing_or_disabled"
        assert event.processed_at is not None
    assert counter.results == ["failed"]
    assert gauge.values == [0]


async def test_mixed_batch_preserves_success_and_reactivates_channel(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """④ 같은 배치에 한도를 채우는 401과 성공이 섞이면 성공 결과를 보존하고 스트릭을 리셋한다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "mixed batch phone", "mixed")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    # 한도 직전(9회) 상태에서 시작한다.
    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        await session.commit()

    async def mixed_deliver(_kind, _config, payload) -> None:
        if payload["message"] == "success-copy":
            return
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", mixed_deliver)

    # 한 배치 안에 401(먼저 생성)과 성공(나중 생성)을 함께 넣는다.
    fail_event_id = await _send_one_event(
        factory, channel_id, "fail-copy", now - timedelta(seconds=10)
    )
    success_event_id = await _send_one_event(
        factory, channel_id, "success-copy", now - timedelta(seconds=5)
    )

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        fail_event = await session.get(OutboxEvent, fail_event_id)
        success_event = await session.get(OutboxEvent, success_event_id)
        assert channel is not None
        # 성공이 스트릭을 끊고 임계로 인한 자동 비활성을 되돌린다.
        assert channel.enabled is True
        assert channel.consecutive_failures == 0
        assert channel.disabled_reason is None
        # 실제로 호출된 성공 발송은 결과를 보존한다(미시도 실패로 덮어쓰지 않는다).
        assert success_event is not None
        assert success_event.status is OutboxStatus.SENT
        assert success_event.attempts == 1
        assert success_event.last_error is None
        # 한도를 채운 401은 시도 횟수를 보존한 채 FAILED로 종결된다.
        assert fail_event is not None
        assert fail_event.status is OutboxStatus.FAILED
        assert fail_event.attempts == 1
        assert fail_event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY

    # 성공 1건만 전달되고, 집계 순서는 실패→성공이다.
    assert delivered == 1
    assert counter.results == ["failed", "sent"]
    assert gauge.values[-1] == 0


async def test_threshold_then_expired_then_success_keeps_permanent_disable(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 임계 자동 비활성 뒤 도착한 404 영구 실패가 사유를 승격하고, 뒤이은 성공은 결과를
    보존하되 비활성을 되살리지 않는다(다음 배치 전송 0건)."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "threshold expired phone", "threshold-expired")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    # 한도 직전(9회) 상태에서 시작한다.
    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        await session.commit()

    async def threshold_expired_then_success(_kind, _config, payload) -> None:
        message = payload["message"]
        if message == "success-copy":
            return
        if message == "expired-copy":
            raise NotificationDeliveryError(
                "webpush_subscription_expired", permanent=True, disable_channel=True
            )
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", threshold_expired_then_success)

    # 한 배치 안의 순서: 401(임계 도달) → 404(영구) → 성공
    auth_event_id = await _send_one_event(
        factory, channel_id, "auth-copy", now - timedelta(seconds=12)
    )
    expired_event_id = await _send_one_event(
        factory, channel_id, "expired-copy", now - timedelta(seconds=8)
    )
    success_event_id = await _send_one_event(
        factory, channel_id, "success-copy", now - timedelta(seconds=4)
    )

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        auth_event = await session.get(OutboxEvent, auth_event_id)
        expired_event = await session.get(OutboxEvent, expired_event_id)
        success_event = await session.get(OutboxEvent, success_event_id)
        assert channel is not None
        # 영구 실패 사유가 임계 사유를 승격하고 비활성이 보존된다(성공이 되살리지 않는다).
        assert channel.enabled is False
        assert channel.disabled_reason == "webpush_subscription_expired"
        # 실제로 호출된 세 발송의 결과와 시도 횟수를 보존한다.
        assert auth_event is not None
        assert auth_event.status is OutboxStatus.FAILED
        assert auth_event.attempts == 1
        assert auth_event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert expired_event is not None
        assert expired_event.status is OutboxStatus.FAILED
        assert expired_event.attempts == 1
        assert expired_event.last_error == "webpush_subscription_expired"
        assert success_event is not None
        assert success_event.status is OutboxStatus.SENT
        assert success_event.attempts == 1
        assert success_event.last_error is None
    assert delivered == 1
    assert counter.results == ["failed", "failed", "sent"]

    # 다음 배치: 영구 비활성 채널의 신규 알림은 재시도 없이 즉시 종결된다(전송 미호출).
    follow_up_id = await _send_one_event(factory, channel_id, "follow-up", now)

    async def fail_if_called(*_args) -> None:
        raise AssertionError("permanently disabled channel must not invoke delivery")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_if_called)
    assert await delivery_module.deliver_pending_notifications() == 0

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        follow_up = await session.get(OutboxEvent, follow_up_id)
        assert channel is not None
        assert channel.enabled is False
        assert channel.disabled_reason == "webpush_subscription_expired"
        assert follow_up is not None
        assert follow_up.status is OutboxStatus.FAILED
        assert follow_up.attempts == 0
        assert follow_up.last_error == "channel_missing_or_disabled"
    assert counter.results[-1] == "failed"
    assert gauge.values[-1] == 0


async def test_threshold_then_rejected_then_success_keeps_permanent_disable(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 임계 자동 비활성 뒤 도착한 400 거부 실패가 사유를 승격하고, 뒤이은 성공은
    결과를 보존하되 비활성을 되살리지 않는다(404 경로와 대칭)."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "threshold rejected phone", "threshold-rejected")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    # 한도 직전(9회) 상태에서 시작한다.
    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        await session.commit()

    async def threshold_rejected_then_success(_kind, _config, payload) -> None:
        message = payload["message"]
        if message == "success-copy":
            return
        if message == "rejected-copy":
            raise NotificationDeliveryError(
                "webpush_subscription_rejected", permanent=True, disable_channel=True
            )
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", threshold_rejected_then_success)

    # 한 배치 안의 순서: 401(임계 도달) → 400(영구 거부) → 성공
    auth_event_id = await _send_one_event(
        factory, channel_id, "auth-copy", now - timedelta(seconds=12)
    )
    rejected_event_id = await _send_one_event(
        factory, channel_id, "rejected-copy", now - timedelta(seconds=8)
    )
    success_event_id = await _send_one_event(
        factory, channel_id, "success-copy", now - timedelta(seconds=4)
    )

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        auth_event = await session.get(OutboxEvent, auth_event_id)
        rejected_event = await session.get(OutboxEvent, rejected_event_id)
        success_event = await session.get(OutboxEvent, success_event_id)
        assert channel is not None
        # 영구 실패 사유가 임계 사유를 승격하고 비활성이 보존된다(성공이 되살리지 않는다).
        assert channel.enabled is False
        assert channel.disabled_reason == "webpush_subscription_rejected"
        # 실제로 호출된 세 발송의 결과와 시도 횟수를 보존한다.
        assert auth_event is not None
        assert auth_event.status is OutboxStatus.FAILED
        assert auth_event.attempts == 1
        assert auth_event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert rejected_event is not None
        assert rejected_event.status is OutboxStatus.FAILED
        assert rejected_event.attempts == 1
        assert rejected_event.last_error == "webpush_subscription_rejected"
        assert success_event is not None
        assert success_event.status is OutboxStatus.SENT
        assert success_event.attempts == 1
        assert success_event.last_error is None
    assert delivered == 1
    assert counter.results == ["failed", "failed", "sent"]

    # 다음 배치: 영구 비활성 채널의 신규 알림은 재시도 없이 즉시 종결된다(전송 미호출).
    follow_up_id = await _send_one_event(factory, channel_id, "follow-up", now)

    async def fail_if_called(*_args) -> None:
        raise AssertionError("permanently disabled channel must not invoke delivery")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_if_called)
    assert await delivery_module.deliver_pending_notifications() == 0

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        follow_up = await session.get(OutboxEvent, follow_up_id)
        assert channel is not None
        assert channel.enabled is False
        assert channel.disabled_reason == "webpush_subscription_rejected"
        assert follow_up is not None
        assert follow_up.status is OutboxStatus.FAILED
        assert follow_up.attempts == 0
        assert follow_up.last_error == "channel_missing_or_disabled"
    assert counter.results[-1] == "failed"
    assert gauge.values[-1] == 0


async def test_success_reset_runs_before_later_failure_counts_streak(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 성공 리셋이 뒤이은 실패 집계에 먼저 적용된다 — 역순이면 한도에 도달해 비활성화된다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "order phone", "order")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    # 한도 직전(9회) 상태에서 시작한다.
    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        await session.commit()

    async def mixed_deliver(_kind, _config, payload) -> None:
        if payload["message"] == "success-copy":
            return
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", mixed_deliver)

    # 성공을 먼저, 실패를 나중에 생성한다: 리셋이 실패 집계보다 먼저 적용돼야 한다.
    success_event_id = await _send_one_event(
        factory, channel_id, "success-copy", now - timedelta(seconds=10)
    )
    fail_event_id = await _send_one_event(
        factory, channel_id, "fail-copy", now - timedelta(seconds=5)
    )

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        success_event = await session.get(OutboxEvent, success_event_id)
        fail_event = await session.get(OutboxEvent, fail_event_id)
        assert channel is not None
        # 성공 리셋 후 실패 1회만 집계된다(순서가 뒤집혔다면 스트릭이 10이 되어 비활성화된다).
        assert channel.enabled is True
        assert channel.consecutive_failures == 1
        assert channel.disabled_reason is None
        assert success_event is not None
        assert success_event.status is OutboxStatus.SENT
        assert success_event.attempts == 1
        assert fail_event is not None
        # 한도 미만 실패는 백오프 PENDING으로 남아 이후 재시도된다.
        assert fail_event.status is OutboxStatus.PENDING
        assert fail_event.attempts == 1
        assert fail_event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert _as_utc(fail_event.available_at) > now
    assert delivered == 1
    assert counter.results == ["sent"]
    assert gauge.values[-1] == 1


async def test_expired_channel_keeps_later_success_and_stops_retries(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 404 즉각 비활성화 후 도착한 성공·실패 결과를 보존하고 추가 재시도를 멈춘다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "expired batch phone", "expired-batch")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        await session.commit()

    async def expired_then_success_then_auth(_kind, _config, payload) -> None:
        message = payload["message"]
        if message == "success-copy":
            return
        if message == "expired-copy":
            raise NotificationDeliveryError(
                "webpush_subscription_expired", permanent=True, disable_channel=True
            )
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", expired_then_success_then_auth)

    expired_event_id = await _send_one_event(
        factory, channel_id, "expired-copy", now - timedelta(seconds=10)
    )
    success_event_id = await _send_one_event(
        factory, channel_id, "success-copy", now - timedelta(seconds=7)
    )
    auth_event_id = await _send_one_event(
        factory, channel_id, "auth-copy", now - timedelta(seconds=4)
    )

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        expired_event = await session.get(OutboxEvent, expired_event_id)
        success_event = await session.get(OutboxEvent, success_event_id)
        auth_event = await session.get(OutboxEvent, auth_event_id)
        assert channel is not None
        # 404의 즉각 비활성화는 그대로 유지된다(경합 성공이 되살리지 않는다).
        assert channel.enabled is False
        assert channel.disabled_reason == "webpush_subscription_expired"
        # 성공 리셋은 적용되되 비활성 상태는 유지된다.
        assert channel.consecutive_failures == 0
        # 실제로 호출된 세 발송의 결과와 시도 횟수를 보존한다.
        assert expired_event is not None
        assert expired_event.status is OutboxStatus.FAILED
        assert expired_event.attempts == 1
        assert expired_event.last_error == "webpush_subscription_expired"
        assert success_event is not None
        assert success_event.status is OutboxStatus.SENT
        assert success_event.attempts == 1
        assert success_event.last_error is None
        # 비활성화된 채널의 뒤이은 401은 재시도 없이 즉시 종결된다(스트릭 미누적).
        assert auth_event is not None
        assert auth_event.status is OutboxStatus.FAILED
        assert auth_event.attempts == 1
        assert auth_event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
    assert delivered == 1
    assert counter.results == ["failed", "sent", "failed"]
    assert gauge.values[-1] == 0


async def test_late_failure_does_not_touch_replaced_subscription(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 재등록 뒤 도착한 구독의 실패 결과는 새 구독의 스트릭·상태를 건드리지 않는다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "replaced phone", "old")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        channel.web_push_device_key = "device-old"
        await session.commit()

    async def replace_subscription_then_fail(_kind, _config, _payload) -> None:
        # 발송 중 새 구독으로의 재등록이 별도 세션에서 커밋된다.
        async with factory() as session:
            channel = await session.get(NotificationChannel, channel_id)
            assert channel is not None
            channel.config_ciphertext = secret_box.encrypt_dict({"device": "fresh"})
            channel.web_push_device_key = "device-fresh"
            channel.consecutive_failures = 0
            channel.disabled_reason = None
            channel.enabled = True
            await session.commit()
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", replace_subscription_then_fail)
    event_id = await _send_one_event(factory, channel_id, "late-failure", now)

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        event = await session.get(OutboxEvent, event_id)
        assert channel is not None
        # 낡은 구독의 실패가 새 구독을 비활성화하거나 스트릭을 올리지 않는다.
        assert channel.enabled is True
        assert channel.consecutive_failures == 0
        assert channel.disabled_reason is None
        assert secret_box.decrypt_dict(channel.config_ciphertext) == {"device": "fresh"}
        assert channel.web_push_device_key == "device-fresh"
        # 이벤트는 새 구독으로 재시도되도록 백오프 대기한다.
        assert event is not None
        assert event.status is OutboxStatus.PENDING
        assert event.attempts == 1
        assert event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert _as_utc(event.available_at) > now
    assert delivered == 0
    assert counter.results == []
    assert gauge.values[-1] == 1


async def test_late_success_does_not_revive_admin_disabled_channel(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 관리자 비활성 이후 도착한 성공 결과는 채널을 되살리지 않는다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "admin disabled phone", "admin-disabled")

    async def admin_disables_then_succeeds(_kind, _config, _payload) -> None:
        # 발송 중 관리자가 채널을 비활성화한다(사유 없음=수동 비활성).
        async with factory() as session:
            channel = await session.get(NotificationChannel, channel_id)
            assert channel is not None
            channel.enabled = False
            await session.commit()

    monkeypatch.setattr(delivery_module, "deliver_notification", admin_disables_then_succeeds)
    event_id = await _send_one_event(factory, channel_id, "late-success", now)

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        event = await session.get(OutboxEvent, event_id)
        assert channel is not None
        # 관리자 비활성 의도는 보존된다(경합 성공이 되살리지 않는다).
        assert channel.enabled is False
        assert channel.disabled_reason is None
        # 실제로 발송된 성공 결과는 보존된다.
        assert event is not None
        assert event.status is OutboxStatus.SENT
        assert event.attempts == 1
        assert event.last_error is None
        assert event.processed_at is not None
    assert delivered == 1
    assert counter.results == ["sent"]
    assert gauge.values[-1] == 0


async def test_late_expired_failure_does_not_touch_replaced_subscription(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 재등록 뒤 도착한 만료(404) 실패는 새 구독의 스트릭·상태를 건드리지 않는다."""

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "expired replaced phone", "old-expired")

    async def replace_subscription_then_expire(_kind, _config, _payload) -> None:
        # 발송 중 새 구독으로의 재등록이 별도 세션에서 커밋된다.
        async with factory() as session:
            channel = await session.get(NotificationChannel, channel_id)
            assert channel is not None
            channel.config_ciphertext = secret_box.encrypt_dict({"device": "fresh"})
            channel.web_push_device_key = "device-fresh"
            channel.consecutive_failures = 0
            channel.disabled_reason = None
            channel.enabled = True
            await session.commit()
        raise NotificationDeliveryError(
            "webpush_subscription_expired", permanent=True, disable_channel=True
        )

    monkeypatch.setattr(delivery_module, "deliver_notification", replace_subscription_then_expire)
    event_id = await _send_one_event(factory, channel_id, "late-expired", now)

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        event = await session.get(OutboxEvent, event_id)
        assert channel is not None
        # 낡은 구독의 만료 실패가 새 구독을 비활성화하거나 스트릭을 올리지 않는다.
        assert channel.enabled is True
        assert channel.consecutive_failures == 0
        assert channel.disabled_reason is None
        assert secret_box.decrypt_dict(channel.config_ciphertext) == {"device": "fresh"}
        assert channel.web_push_device_key == "device-fresh"
        # 만료는 영구 실패라 이벤트만 종료된다(새 구독으로 재시도하지 않는다).
        assert event is not None
        assert event.status is OutboxStatus.FAILED
        assert event.attempts == 1
        assert event.last_error == "webpush_subscription_expired"
        assert event.processed_at is not None
    assert delivered == 0
    assert counter.results == ["failed"]
    assert gauge.values[-1] == 0


async def test_reregister_between_read_and_write_keeps_new_subscription(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ 리드 판정(#553): 비교 조회 일치 후~상태 쓰기 전 재등록이 커밋되는 창을 막는다.

    헬퍼의 비교 조회는 행을 잠그지 않는다. 이 창에 재등록(별도 세션 커밋)이
    끝나면 PK만 쓰는 절대값 UPDATE가 새 구독 식별자 위에 구 구독의
    enabled=false·스트릭·영구 사유를 그대로 찍는다. 조건부 갱신(식별자 컬럼
    기준)이 이를 no-op으로 만들어야 한다. 이벤트 결과 기록은 보존한다.
    """

    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "window phone", "window-old")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        assert channel is not None
        channel.consecutive_failures = limit - 1
        channel.web_push_device_key = "window-old"
        await session.commit()

    fresh_config = secret_box.encrypt_dict({"device": "window-fresh"})

    async def fail_with_vapid_auth(_kind, _config, _payload) -> None:
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_with_vapid_auth)

    original_helper = delivery_module._channel_row_moved_during_send

    async def helper_then_reregister(session, channel_obj):
        moved = await original_helper(session, channel_obj)
        if not moved:
            # 비교 조회가 일치한 직후의 창: 재등록 세션이 커밋한 결과를 같은
            # 트랜잭션 경계에 반영한다(별도 세션 커밋과 동일한 효과).
            await session.execute(
                text(
                    "UPDATE notification_channels"
                    " SET config_ciphertext = :cfg,"
                    " web_push_device_key = :device_key,"
                    " enabled = 1, consecutive_failures = 0, disabled_reason = NULL"
                    " WHERE id = :cid"
                ),
                {
                    "cfg": fresh_config,
                    "device_key": "window-fresh",
                    "cid": channel_obj.id,
                },
            )
        return moved

    monkeypatch.setattr(delivery_module, "_channel_row_moved_during_send", helper_then_reregister)

    event_id = await _send_one_event(factory, channel_id, "window", now)

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        event = await session.get(OutboxEvent, event_id)
        assert channel is not None
        # 새 구독이 구 구독의 임계 결과로 비활성화되거나 스트릭·사유가 바뀌지 않는다.
        assert channel.enabled is True
        assert channel.consecutive_failures == 0
        assert channel.disabled_reason is None
        assert secret_box.decrypt_dict(channel.config_ciphertext) == {"device": "window-fresh"}
        assert channel.web_push_device_key == "window-fresh"
        # 이벤트는 새 구독으로 재시도되도록 백오프 대기한다(결과 기록은 보존).
        assert event is not None
        assert event.status is OutboxStatus.PENDING
        assert event.attempts == 1
        assert event.last_error == WEBPUSH_VAPID_AUTH_FAILED_CATEGORY
        assert _as_utc(event.available_at) > now
    assert delivered == 0
    assert counter.results == []
    assert gauge.values[-1] == 1


@pytest.mark.parametrize(
    ("initial_attempts", "expected_delay_seconds"),
    [(0, 30), (1, 60), (2, 120), (3, 240)],
)
async def test_delivery_retries_first_four_failures_with_bounded_backoff(
    app,
    db_engine,
    monkeypatch: pytest.MonkeyPatch,
    initial_attempts: int,
    expected_delay_seconds: int,
) -> None:
    counter, gauge = _configure_owner(app, monkeypatch)
    before = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name=f"retry-{initial_attempts}",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
        )
        session.add(channel)
        await session.flush()
        event = _event(
            channel.id,
            f"retry-event-{initial_attempts}",
            message="retry",
            created_at=before,
            attempts=initial_attempts,
        )
        session.add(event)
        await session.commit()
        event_id = event.id

    error_category = "safe_category_" + ("x" * 100)

    async def fail_delivery(*_args) -> None:
        raise NotificationDeliveryError(error_category)

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_delivery)
    assert await delivery_module.deliver_pending_notifications() == 0
    after = datetime.now(UTC)

    async with factory() as session:
        event = await session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.status is OutboxStatus.PENDING
        assert event.attempts == initial_attempts + 1
        assert event.processed_at is None
        assert event.last_error == error_category[:80]
        available_at = _as_utc(event.available_at)
        assert before + timedelta(seconds=expected_delay_seconds) <= available_at
        assert available_at <= after + timedelta(seconds=expected_delay_seconds)
    assert counter.results == []
    assert gauge.values == [1]


async def test_delivery_marks_fifth_safe_failure_terminal(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="terminal",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
        )
        session.add(channel)
        await session.flush()
        event = _event(
            channel.id,
            "terminal-event",
            message="terminal",
            created_at=now,
            attempts=4,
        )
        session.add(event)
        await session.commit()
        event_id = event.id

    async def fail_delivery(*_args) -> None:
        raise NotificationDeliveryError("delivery_category_only")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_delivery)
    assert await delivery_module.deliver_pending_notifications() == 0

    async with factory() as session:
        event = await session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.status is OutboxStatus.FAILED
        assert event.attempts == 5
        assert event.last_error == "delivery_category_only"
        assert event.processed_at is not None
    assert counter.results == ["failed"]
    assert gauge.values == [0]


async def test_delivery_filters_orders_and_limits_each_locked_batch(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    base = now - timedelta(minutes=10)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="batch",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
        )
        session.add(channel)
        await session.flush()
        eligible = [
            _event(
                channel.id,
                f"batch-{index}",
                message=str(index),
                created_at=base + timedelta(microseconds=index),
            )
            for index in range(52)
        ]
        future = _event(
            channel.id,
            "future-event",
            message="future",
            created_at=base - timedelta(seconds=2),
            available_at=now + timedelta(hours=1),
        )
        unrelated = _event(
            channel.id,
            "unrelated-event",
            message="unrelated",
            created_at=base - timedelta(seconds=1),
            event_type="watch.status_changed",
        )
        session.add_all([*eligible, future, unrelated])
        await session.commit()
        eligible_ids = [event.id for event in eligible]
        filtered_ids = [future.id, unrelated.id]

    delivered_messages: list[str] = []

    async def capture_delivery(_kind, _config, payload) -> None:
        delivered_messages.append(payload["message"])

    monkeypatch.setattr(delivery_module, "deliver_notification", capture_delivery)
    assert await delivery_module.deliver_pending_notifications() == 50
    assert delivered_messages == [str(index) for index in range(50)]

    async with factory() as session:
        delivered = list(
            (
                await session.scalars(
                    select(OutboxEvent).where(OutboxEvent.id.in_(eligible_ids[:50]))
                )
            ).all()
        )
        pending = list(
            (
                await session.scalars(
                    select(OutboxEvent).where(
                        OutboxEvent.id.in_([*eligible_ids[50:], *filtered_ids])
                    )
                )
            ).all()
        )
        assert all(event.status is OutboxStatus.SENT for event in delivered)
        assert all(event.status is OutboxStatus.PENDING for event in pending)

    compiled = str(
        delivery_module._pending_notification_events(now).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "ORDER BY outbox_events.created_at" in compiled
    assert "LIMIT 50" in compiled
    assert "FOR UPDATE SKIP LOCKED" in compiled


async def test_unexpected_delivery_failure_rolls_back_the_whole_batch(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        channel = NotificationChannel(
            kind=NotificationKind.TELEGRAM,
            name="rollback",
            config_ciphertext=secret_box.encrypt_dict({"bot_token": "token", "chat_id": "1"}),
        )
        session.add(channel)
        await session.flush()
        first = _event(channel.id, "rollback-first", message="first", created_at=now)
        second = _event(
            channel.id,
            "rollback-second",
            message="second",
            created_at=now + timedelta(microseconds=1),
        )
        session.add_all([first, second])
        await session.commit()
        event_ids = [first.id, second.id]

    async def fail_second(_kind, _config, payload) -> None:
        if payload["message"] == "second":
            raise RuntimeError("unexpected transport failure")

    monkeypatch.setattr(delivery_module, "deliver_notification", fail_second)
    with pytest.raises(RuntimeError, match="unexpected transport failure"):
        await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        events = [await session.get(OutboxEvent, event_id) for event_id in event_ids]
        assert all(event is not None for event in events)
        assert all(event.status is OutboxStatus.PENDING for event in events if event is not None)
        assert all(event.attempts == 0 for event in events if event is not None)
        assert all(event.processed_at is None for event in events if event is not None)


def test_worker_keeps_existing_celery_delivery_task_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_delivery() -> int:
        return 7

    monkeypatch.setattr(worker_module, "deliver_pending_notifications", fake_delivery)

    assert worker_module.deliver_outbox.name == "rail_waitlist.worker.deliver_outbox"
    assert worker_module.deliver_outbox.run() == 7


def _dispatch_event(
    *,
    channel_id: str,
    watch_id: str,
    transition_token: str,
    status: str,
    created_at: datetime,
    payload: dict[str, object] | None = None,
) -> OutboxEvent:
    event_payload: dict[str, object] = {
        "channel_id": channel_id,
        "watch_id": watch_id,
        "status": status,
        "transition_token": transition_token,
        "message": "결제 기한 10분",
    }
    if payload is not None:
        event_payload.update(payload)
    return OutboxEvent(
        aggregate_type="notification_channel",
        aggregate_id=channel_id,
        event_type="notification.dispatch_requested",
        dedupe_key=f"notification:{channel_id}:watch:{watch_id}:{transition_token}",
        payload=event_payload,
        available_at=created_at,
        created_at=created_at,
    )


def _make_channel(channel_id: str, kind: NotificationKind) -> NotificationChannel:
    if kind is NotificationKind.DISCORD_WEBHOOK:
        config = {"url": "https://8.8.8.8/hook"}
    elif kind is NotificationKind.TELEGRAM:
        config = {"bot_token": "fixture-token", "chat_id": "fixture-chat"}
    else:
        config = {"url": "https://8.8.8.8/hook"}
    return NotificationChannel(
        id=channel_id,
        kind=kind,
        name=channel_id,
        config_ciphertext=secret_box.encrypt_dict(config),
    )


def _fallback_rows(dedupe_prefix: str = "notification-fallback:"):
    return select(OutboxEvent).where(OutboxEvent.dedupe_key.like(f"{dedupe_prefix}%"))


async def test_time_critical_failure_queues_fallback_on_other_channel(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    delivered: list[dict] = []
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")
        delivered.append(payload)

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        failed = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        assert failed is not None
        assert failed.status is OutboxStatus.PENDING
        assert failed.attempts == 1
        assert failed.last_error == "discord_webhook_unreachable"

        fallback = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert fallback is not None
        assert fallback.status is OutboxStatus.PENDING
        assert fallback.payload["channel_id"] == "telegram-channel"
        assert fallback.payload["delivery_fallback"] is True
        assert fallback.payload["fallback_from_channel_id"] == "discord-channel"
        assert fallback.payload["transition_token"] == "reserving:payment_required:1"
        assert fallback.dedupe_key == (
            "notification-fallback:telegram-channel:watch:watch-1:reserving:payment_required:1"
        )

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        fallback = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert fallback is not None
        assert fallback.status is OutboxStatus.SENT

    assert [payload.get("channel_id") for payload in delivered] == ["telegram-channel"]


async def test_fallback_skipped_when_other_channel_has_pending_copy(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
                _dispatch_event(
                    channel_id="telegram-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at - timedelta(minutes=1),
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        assert await session.scalar(_fallback_rows()) is None


async def test_fallback_skipped_when_other_channel_copy_sent(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        sent_copy = _dispatch_event(
            channel_id="telegram-channel",
            watch_id="watch-1",
            transition_token="reserving:payment_required:1",
            status="payment_required",
            created_at=created_at - timedelta(minutes=1),
        )
        sent_copy.status = OutboxStatus.SENT
        sent_copy.processed_at = created_at
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
                sent_copy,
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        assert await session.scalar(_fallback_rows()) is None


async def test_fallback_not_queued_for_non_time_critical_status(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="watching:watching:1",
                    status="watching",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        assert await session.scalar(_fallback_rows()) is None


async def test_fallback_not_queued_without_transition_token(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        legacy = _dispatch_event(
            channel_id="discord-channel",
            watch_id="watch-1",
            transition_token="reserving:payment_required:1",
            status="payment_required",
            created_at=created_at,
            payload={"transition_token": None},
        )
        del legacy.payload["transition_token"]
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                legacy,
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        assert await session.scalar(_fallback_rows()) is None


async def test_channel_sends_run_independently_when_one_channel_is_slow(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slow web push must not hold up the other channels of the same batch."""

    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)
    slow_started = asyncio.Event()
    slow_release = asyncio.Event()
    finished_kinds: list[NotificationKind] = []

    async def slow_web_push(kind, config, payload):
        if kind is NotificationKind.WEB_PUSH:
            slow_started.set()
            await slow_release.wait()
        finished_kinds.append(kind)

    async def release_after_all_channels_start() -> None:
        await asyncio.wait_for(slow_started.wait(), timeout=2.0)
        await asyncio.sleep(0)
        slow_release.set()

    monkeypatch.setattr(delivery_module, "deliver_notification", slow_web_push)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("webpush-channel", NotificationKind.WEB_PUSH),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _event(
                    "webpush-channel",
                    "webpush-event",
                    message="webpush",
                    created_at=created_at,
                ),
                _event(
                    "telegram-channel",
                    "telegram-event",
                    message="telegram",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        released = asyncio.create_task(release_after_all_channels_start())
        try:
            await delivery_module.deliver_pending_notifications()
        finally:
            await released

        events = {
            event.payload["message"]: event
            for event in (await session.scalars(select(OutboxEvent))).all()
        }
        assert events["webpush"].status is OutboxStatus.SENT
        assert events["telegram"].status is OutboxStatus.SENT

    assert finished_kinds == [NotificationKind.TELEGRAM, NotificationKind.WEB_PUSH]


async def test_fallback_reschedules_backed_off_original_instead_of_duplicating(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A backed-off original is rescheduled to run now instead of queueing a copy."""

    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_delivery(kind, config, payload):
        raise NotificationDeliveryError("unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_delivery)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="***",
                    status="payment_required",
                    created_at=created_at,
                ),
                _dispatch_event(
                    channel_id="telegram-channel",
                    watch_id="watch-1",
                    transition_token="***",
                    status="payment_required",
                    created_at=created_at + timedelta(seconds=1),
                ),
            ]
        )
        await session.flush()
        discord_original = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        telegram_original = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert discord_original is not None and telegram_original is not None
        discord_original.attempts = 4
        telegram_original.attempts = 4
        telegram_original.available_at = datetime.now(UTC) + timedelta(hours=1)
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        discord_event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        telegram_event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert discord_event is not None and telegram_event is not None
        # The failed channel is terminal now; the backed-off copy of the same
        # transition is rescheduled to run now instead of being duplicated.
        assert discord_event.status is OutboxStatus.FAILED
        assert telegram_event.status is OutboxStatus.PENDING
        assert telegram_event.attempts == 4
        assert _as_utc(telegram_event.available_at) <= datetime.now(UTC)
        assert await session.scalar(_fallback_rows()) is None

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        telegram_event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert telegram_event is not None
        assert telegram_event.status is OutboxStatus.FAILED
        assert telegram_event.attempts == 5
        fallback = await session.scalar(_fallback_rows())
        assert fallback is not None
        assert fallback.aggregate_id == "discord-channel"
        assert fallback.payload["delivery_fallback"] is True


async def test_fallback_dedupe_race_keeps_the_batch_session_usable(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A duplicate fallback insert from a concurrent worker must not poison the commit."""

    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async def losing_insert(*args, **kwargs):
        raise IntegrityError("insert into outbox_events", {}, ValueError("UNIQUE constraint"))

    monkeypatch.setattr(delivery_module, "add_outbox_event", losing_insert)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="***",
                    status="payment_required",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        failed = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        assert failed is not None
        assert failed.status is OutboxStatus.PENDING
        assert failed.attempts == 1
        assert failed.last_error == "discord_webhook_unreachable"
        # The savepoint rolled the losing insert back; the batch still committed.
        assert await session.scalar(_fallback_rows()) is None


async def test_fallback_skipped_when_original_is_still_deliverable(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PENDING original left outside the batch keeps its own retry instead of a copy."""

    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("noise-channel", NotificationKind.WEB_PUSH),
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                *[
                    _event(
                        "noise-channel",
                        f"noise-event-{index}",
                        message="noise",
                        created_at=created_at - timedelta(minutes=1),
                    )
                    for index in range(49)
                ],
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="***",
                    status="payment_required",
                    created_at=created_at,
                ),
                _dispatch_event(
                    channel_id="telegram-channel",
                    watch_id="watch-1",
                    transition_token="***",
                    status="payment_required",
                    created_at=created_at + timedelta(seconds=1),
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        # The batch is capped at 50 events, so the telegram original stayed
        # outside it: still PENDING and deliverable, therefore no fallback copy.
        telegram_original = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert telegram_original is not None
        assert telegram_original.status is OutboxStatus.PENDING
        assert telegram_original.attempts == 0
        fallbacks = list((await session.scalars(_fallback_rows())).all())
        assert [fallback.aggregate_id for fallback in fallbacks] == ["noise-channel"]


async def test_fallback_copy_failure_does_not_cascade(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    delivered: list[dict] = []
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def flaky_fallback(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")
        if payload.get("channel_id") == "telegram-channel":
            raise NotificationDeliveryError("telegram_unreachable")
        delivered.append(payload)

    monkeypatch.setattr(delivery_module, "deliver_notification", flaky_fallback)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _make_channel("generic-channel", NotificationKind.GENERIC_WEBHOOK),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        fallbacks = list(
            (await session.scalars(_fallback_rows().order_by(OutboxEvent.aggregate_id))).all()
        )
        assert [event.aggregate_id for event in fallbacks] == [
            "generic-channel",
            "telegram-channel",
        ]

    async with factory() as session:
        # Make the discord original deliverable again so its retry fails in this run too.
        failed = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        assert failed is not None
        failed.available_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        # The failed telegram copy must not fan out further (no cascade).
        rows = list((await session.scalars(select(OutboxEvent))).all())
        assert len(rows) == 3
        telegram_fallback = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert telegram_fallback is not None
        assert telegram_fallback.status is OutboxStatus.PENDING
        assert telegram_fallback.attempts == 1

    assert [payload.get("channel_id") for payload in delivered] == ["generic-channel"]


def test_fallback_grouping_marks_time_critical_transitions():
    event = _dispatch_event(
        channel_id="discord-channel",
        watch_id="watch-1",
        transition_token="reserving:payment_required:1",
        status="payment_required",
        created_at=datetime(2026, 8, 6, 2, 0, tzinfo=UTC),
    )

    assert delivery_module._time_critical_fallback_group(event) == (
        "watch-1",
        "reserving:payment_required:1",
    )


def test_fallback_grouping_excludes_copies_and_unmatched_events():
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)
    copy = _dispatch_event(
        channel_id="telegram-channel",
        watch_id="watch-1",
        transition_token="reserving:payment_required:1",
        status="payment_required",
        created_at=created_at,
        payload={"delivery_fallback": True, "fallback_from_channel_id": "discord-channel"},
    )
    legacy = _dispatch_event(
        channel_id="discord-channel",
        watch_id="watch-1",
        transition_token="reserving:payment_required:1",
        status="payment_required",
        created_at=created_at,
        payload={"transition_token": None},
    )
    del legacy.payload["transition_token"]

    assert delivery_module._time_critical_fallback_group(copy) is None
    assert delivery_module._time_critical_fallback_group(legacy) is None


async def test_repeated_failure_queues_single_fallback(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def failing_discord(kind, config, payload):
        if kind is NotificationKind.DISCORD_WEBHOOK:
            raise NotificationDeliveryError("discord_webhook_unreachable")

    monkeypatch.setattr(delivery_module, "deliver_notification", failing_discord)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("discord-channel", NotificationKind.DISCORD_WEBHOOK),
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="discord-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()
        failed = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "discord-channel")
        )
        assert failed is not None
        failed.available_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        fallbacks = list((await session.scalars(_fallback_rows())).all())
        assert len(fallbacks) == 1
        assert fallbacks[0].aggregate_id == "telegram-channel"


async def test_missing_channel_failure_queues_fallback(
    app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    _configure_owner(app, monkeypatch)
    created_at = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    async def fake_deliver(kind, config, payload):
        return None

    monkeypatch.setattr(delivery_module, "deliver_notification", fake_deliver)

    async with factory() as session:
        session.add_all(
            [
                _make_channel("telegram-channel", NotificationKind.TELEGRAM),
                _dispatch_event(
                    channel_id="removed-channel",
                    watch_id="watch-1",
                    transition_token="reserving:payment_required:1",
                    status="payment_required",
                    created_at=created_at,
                ),
            ]
        )
        await session.commit()

    async with factory() as session:
        await delivery_module.deliver_pending_notifications()

        failed = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "removed-channel")
        )
        assert failed is not None
        assert failed.status is OutboxStatus.FAILED
        assert failed.last_error == "channel_missing_or_disabled"

        fallback = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == "telegram-channel")
        )
        assert fallback is not None
        assert fallback.status is OutboxStatus.PENDING
        assert fallback.payload["delivery_fallback"] is True
