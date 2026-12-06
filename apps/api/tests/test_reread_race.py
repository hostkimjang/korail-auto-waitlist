"""리드 동시성 확인(#542 추가 질문): 조회 일치 후~쓰기 전 재등록이 끝나는 교차.

기존 재등록 테스트(test_late_*_does_not_touch_replaced_subscription)는 재등록을
발송 중(읽기 전) 별도 세션에서 커밋한다. 이 테스트는 재등록이 헬퍼의 조회가 일치한
뒤에, 그러나 이전 이벤트 변경이 flush되어 실제로 쓰기 전에 커밋되는 경로를 재현한다.
이전 구독의 결과가 새 구독을 비활성화하지 않는지 확인한다.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import async_sessionmaker
from test_notification_delivery import (
    _configure_owner,
    _create_channel,
    _send_one_event,
)

from rail_waitlist.models import NotificationChannel
from rail_waitlist.notification_management import delivery as delivery_module
from rail_waitlist.notifications import (
    WEBPUSH_VAPID_AUTH_FAILED_CATEGORY,
    NotificationDeliveryError,
)
from rail_waitlist.security import secret_box


async def test_reregister_after_read_before_write(app, db_engine, monkeypatch):
    counter, gauge = _configure_owner(app, monkeypatch)
    now = datetime.now(UTC)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    channel_id = await _create_channel(factory, "race phone", "old")
    limit = delivery_module.WEBPUSH_VAPID_AUTO_DISABLE_FAILURE_LIMIT

    # 이전 구독: 임계 직전까지 실패 누적. 첫 이벤트가 임계를 채운다.
    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        channel.consecutive_failures = limit - 1
        channel.web_push_device_key = "device-old"
        await session.commit()

    calls = {"n": 0}

    async def send_then_reregister(_kind, _config, _payload):
        calls["n"] += 1
        if calls["n"] == 1:
            # 첫 이벤트: 재등록 없이 401 → 임계 도달, 인메모리 비활성(아직 미쓰기).
            raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)
        # 두 번째 이벤트 발송 중 재등록이 별도 세션에서 커밋된다.
        # (조회는 이미 일치한 뒤, 변경이 실제로 쓰기되기 전)
        async with factory() as session:
            channel = await session.get(NotificationChannel, channel_id)
            channel.config_ciphertext = secret_box.encrypt_dict({"device": "fresh"})
            channel.web_push_device_key = "device-fresh"
            channel.consecutive_failures = 0
            channel.disabled_reason = None
            channel.enabled = True
            await session.commit()
        raise NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)

    monkeypatch.setattr(delivery_module, "deliver_notification", send_then_reregister)
    await _send_one_event(factory, channel_id, "race-a", now)
    await _send_one_event(factory, channel_id, "race-b", now)

    delivered = await delivery_module.deliver_pending_notifications()

    async with factory() as session:
        channel = await session.get(NotificationChannel, channel_id)
        print("\n=== 조회 일치 후~쓰기 전 재등록 결과 ===")
        print(f"calls={calls['n']} delivered={delivered}")
        print(
            f"enabled={channel.enabled} counter={channel.consecutive_failures} "
            f"reason={channel.disabled_reason}"
        )
        print(
            f"config={secret_box.decrypt_dict(channel.config_ciphertext)} "
            f"device={channel.web_push_device_key}"
        )

    # 이전 구독의 임계 실패 결과가 새 구독을 비활성화하면 안 된다.
    assert channel.enabled is True, "새 구독이 이전 구독 결과로 비활성화됨"
    assert channel.consecutive_failures == 0
    assert channel.disabled_reason is None
