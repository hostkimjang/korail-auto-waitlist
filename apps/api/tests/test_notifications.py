from __future__ import annotations

import base64
import json
import socket

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid, VapidException
from pywebpush import WebPushException
from requests import Response

from rail_waitlist.domain import NotificationKind
from rail_waitlist.notifications import (
    NotificationDeliveryError,
    deliver_notification,
    normalize_webpush_vapid_private_key,
    validate_webhook_destination,
    validate_webhook_url_syntax,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/hook",
        "https://localhost/hook",
        "https://127.0.0.1/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/hook",
        "https://user:password@example.com/hook",
    ],
)
def test_webhook_url_syntax_blocks_unsafe_destinations(url):
    with pytest.raises(ValueError):
        validate_webhook_url_syntax(url)


async def test_webhook_dns_resolution_blocks_private_destination(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.20", 443))
        ],
    )
    with pytest.raises(NotificationDeliveryError, match="private_destination"):
        await validate_webhook_destination("https://webhook.example/hook")


async def test_webhook_redirect_is_not_followed():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(302, headers={"Location": "http://127.0.0.1/private"})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        with pytest.raises(NotificationDeliveryError, match="redirect"):
            await deliver_notification(
                NotificationKind.GENERIC_WEBHOOK,
                {"url": "https://8.8.8.8/hook"},
                {"message": "test"},
                client,
            )
    assert len(requests) == 1
    assert requests[0].url.host == "8.8.8.8"
    assert requests[0].headers["host"] == "8.8.8.8"


async def test_malformed_web_push_subscription_becomes_delivery_error():
    with pytest.raises(NotificationDeliveryError, match="^webpush_subscription_invalid$"):
        await deliver_notification(
            NotificationKind.WEB_PUSH,
            {"subscription_info": "not-json"},
            {"message": "test"},
        )


async def test_web_push_delivery_normalizes_in_memory_pem_before_sender(monkeypatch):
    from rail_waitlist.config import get_settings

    private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_public_key = subscription_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    captured: dict[str, object] = {}

    def fake_webpush(**kwargs):
        captured.update(kwargs)

    settings = get_settings()
    previous = settings.webpush_vapid_private_key
    settings.webpush_vapid_private_key = pem
    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    try:
        message = {
            "message": (
                "KORAIL · KTX 101 · 2026년 8월 5일 (수) · 서울 12:00 → 부산 14:30 · "
                "일반실 · 1명\n예매를 진행하고 있습니다."
            ),
            "provider": "korail",
            "train_number": "KTX 101",
            "travel_date": "2026-08-05",
            "departure_at": "2026-08-05T03:00:00+00:00",
            "arrival_at": "2026-08-05T05:30:00+00:00",
            "seat_class": "standard",
            "passenger_count": 1,
        }
        await deliver_notification(
            NotificationKind.WEB_PUSH,
            {
                "subscription_info": {
                    "endpoint": "https://push.example/subscription",
                    "keys": {
                        "p256dh": base64.urlsafe_b64encode(subscription_public_key)
                        .rstrip(b"=")
                        .decode(),
                        "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
                    },
                }
            },
            message,
        )
    finally:
        settings.webpush_vapid_private_key = previous

    normalized = captured["vapid_private_key"]
    assert isinstance(normalized, str)
    assert "PRIVATE KEY" not in normalized
    assert captured["subscription_info"] == {
        "endpoint": "https://push.example/subscription",
        "keys": {
            "p256dh": base64.urlsafe_b64encode(subscription_public_key).rstrip(b"=").decode(),
            "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
        },
    }
    assert json.loads(str(captured["data"])) == message


@pytest.mark.parametrize(
    ("kind", "config", "expected_field"),
    [
        (
            NotificationKind.TELEGRAM,
            {"bot_token": "fixture-token", "chat_id": "fixture-chat"},
            "text",
        ),
        (NotificationKind.DISCORD_WEBHOOK, {"url": "https://8.8.8.8/hook"}, "content"),
    ],
)
async def test_chat_channels_preserve_the_detailed_korean_message(kind, config, expected_field):
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        # Discord wait=true reports the stored message; telegram ignores the body.
        return httpx2.Response(200, json={"id": "1234567890123456789"})

    message = (
        "SRT · SRT-305 · 2026년 8월 5일 (수) · 수서 12:30 → 부산 14:55 · 일반실 · 2명\n"
        "예매 시점에 좌석을 확보하지 못해 감시를 계속합니다."
    )
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        await deliver_notification(kind, config, {"message": message}, client)

    assert len(requests) == 1
    assert json.loads(requests[0].content)[expected_field] == message


async def test_discord_mention_prepends_the_user_and_restricts_allowed_mentions():
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        # wait=true: Discord returns the stored message object before answering.
        return httpx2.Response(200, json={"id": "1234567890123456789"})

    message = "SRT · SRT-305 · 결제 기한 10분 — 지금 결제해 주세요."
    config = {"url": "https://8.8.8.8/hook", "mention_user_id": "123456789012345678"}
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        await deliver_notification(
            NotificationKind.DISCORD_WEBHOOK, config, {"message": message}, client
        )

    assert len(requests) == 1
    assert requests[0].url.params["wait"] == "true"
    payload = json.loads(requests[0].content)
    assert payload["content"] == f"<@123456789012345678> {message}"
    assert payload["allowed_mentions"] == {"users": ["123456789012345678"]}


async def test_discord_without_mention_keeps_the_existing_wire_shape():
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        # wait=true: Discord returns the stored message object before answering.
        return httpx2.Response(200, json={"id": "1234567890123456789"})

    message = "레일웨잇 알림입니다."
    config = {"url": "https://8.8.8.8/hook"}
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        await deliver_notification(
            NotificationKind.DISCORD_WEBHOOK, config, {"message": message}, client
        )

    assert len(requests) == 1
    assert requests[0].url.params["wait"] == "true"
    assert json.loads(requests[0].content) == {"content": message}


@pytest.mark.parametrize(
    ("base_url", "expected_query"),
    [
        (
            "https://8.8.8.8/hook?thread_id=999&wait=false",
            "thread_id=999&wait=true",
        ),
        ("https://8.8.8.8/hook?thread_id=999", "thread_id=999&wait=true"),
        ("https://8.8.8.8/hook", "wait=true"),
    ],
    ids=["thread-id-and-wait-false", "thread-id-only", "plain-url"],
)
async def test_discord_wait_true_keeps_other_query_pairs_and_replaces_only_wait(
    base_url: str,
    expected_query: str,
) -> None:
    """httpx2 params replace the URL query, so the final URL must keep thread_id.

    A configured ``thread_id`` targets the Discord thread the webhook belongs to;
    dropping it misroutes the payment-deadline ping and can fail forum and media
    webhooks. The wait rewrite must leave every other pair untouched.
    """
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        # wait=true: Discord returns the stored message object before answering.
        return httpx2.Response(200, json={"id": "1234567890123456789"})

    config = {"url": base_url}
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        await deliver_notification(
            NotificationKind.DISCORD_WEBHOOK, config, {"message": "레일웨잇 알림입니다."}, client
        )

    assert len(requests) == 1
    final_url = requests[0].url
    assert str(final_url) == f"https://8.8.8.8/hook?{expected_query}"
    assert final_url.params["wait"] == "true"
    if "thread_id" in expected_query:
        assert final_url.params["thread_id"] == "999"


@pytest.mark.parametrize(
    "mention_user_id",
    [
        "everyone",
        "1234567890123456",
        "123456789012345678901",
        "１２３４５６７８９０１２３４５６７８",
        "99999999999999999999",
    ],
    ids=["word", "16-digits", "21-digits", "fullwidth", "uint64-overflow"],
)
async def test_discord_invalid_stored_mention_degrades_to_plain_message(
    mention_user_id: str,
) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json={"id": "1234567890123456789"})

    message = "레일웨잇 알림입니다."
    config = {"url": "https://8.8.8.8/hook", "mention_user_id": mention_user_id}
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        await deliver_notification(
            NotificationKind.DISCORD_WEBHOOK, config, {"message": message}, client
        )

    assert len(requests) == 1
    payload = json.loads(requests[0].content)
    assert payload == {"content": message}


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(204),
        httpx2.Response(200, json={}),
        httpx2.Response(200, json={"id": None}),
    ],
    ids=["204", "200-empty-body", "200-without-id"],
)
async def test_discord_unstored_message_fails_instead_of_recording_silent_success(
    response: httpx2.Response,
) -> None:
    """A 2xx without the stored message body must not be recorded as delivered."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return response

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        with pytest.raises(NotificationDeliveryError, match="discord_message_not_persisted"):
            await deliver_notification(
                NotificationKind.DISCORD_WEBHOOK,
                {"url": "https://8.8.8.8/hook"},
                {"message": "레일웨잇 알림입니다."},
                client,
            )


async def test_discord_http_error_is_wrapped_as_delivery_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, text="server error")

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        with pytest.raises(NotificationDeliveryError, match="HTTPStatusError"):
            await deliver_notification(
                NotificationKind.DISCORD_WEBHOOK,
                {"url": "https://8.8.8.8/hook"},
                {"message": "레일웨잇 알림입니다."},
                client,
            )


async def test_web_push_uses_high_urgency_only_for_time_sensitive_payloads(monkeypatch):
    from rail_waitlist.config import get_settings

    subscription_private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_public_key = subscription_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    config = {
        "subscription_info": {
            "endpoint": "https://push.example/subscription",
            "keys": {
                "p256dh": base64.urlsafe_b64encode(subscription_public_key).rstrip(b"=").decode(),
                "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
            },
        }
    }
    captured: list[dict[str, object]] = []

    def fake_webpush(**kwargs):
        captured.append(kwargs)

    settings = get_settings()
    previous = settings.webpush_vapid_private_key
    settings.webpush_vapid_private_key = base64.urlsafe_b64encode(b"B" * 32).rstrip(b"=").decode()
    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    try:
        for status in (
            "official_waitlist",
            "seat_found",
            "reserving",
            "payment_required",
            "auth_required",
        ):
            await deliver_notification(
                NotificationKind.WEB_PUSH,
                config,
                {"watch_id": "watch-one", "status": status, "message": "상태 변경"},
            )
        await deliver_notification(
            NotificationKind.WEB_PUSH,
            config,
            {
                "channel_id": "channel-one",
                "title": "레일웨잇 시험 알림",
                "body": "알림 테스트",
                "message": "알림 테스트",
                "status": "seat_found",
            },
        )
    finally:
        settings.webpush_vapid_private_key = previous

    assert len(captured) == 6
    assert all(call.get("headers") == {"Urgency": "high"} for call in captured)


async def test_web_push_does_not_promote_unknown_or_test_lookalike_payloads(monkeypatch):
    from rail_waitlist.config import get_settings

    subscription_private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_public_key = subscription_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    config = {
        "subscription_info": {
            "endpoint": "https://push.example/subscription",
            "keys": {
                "p256dh": base64.urlsafe_b64encode(subscription_public_key).rstrip(b"=").decode(),
                "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
            },
        }
    }
    captured: list[dict[str, object]] = []

    def fake_webpush(**kwargs):
        captured.append(kwargs)

    settings = get_settings()
    previous = settings.webpush_vapid_private_key
    settings.webpush_vapid_private_key = base64.urlsafe_b64encode(b"B" * 32).rstrip(b"=").decode()
    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    try:
        for payload in (
            {"watch_id": "watch-one", "status": "watching", "message": "감시 중"},
            {"watch_id": "watch-one", "status": "unknown", "message": "알 수 없음"},
            {
                "channel_id": "channel-one",
                "message": "알림 테스트",
                "unexpected": "field",
            },
            {"message": "알림 테스트"},
        ):
            await deliver_notification(NotificationKind.WEB_PUSH, config, payload)
    finally:
        settings.webpush_vapid_private_key = previous

    assert len(captured) == 4
    assert all("headers" not in call for call in captured)


@pytest.mark.parametrize(
    "kind",
    [NotificationKind.ANDROID_FCM, NotificationKind.IOS_APNS],
)
async def test_retired_native_delivery_fails_closed(kind):
    with pytest.raises(NotificationDeliveryError) as caught:
        await deliver_notification(kind, {"token": "legacy-secret"}, {"message": "ignored"})

    assert str(caught.value) == "native_push_retired"
    assert caught.value.permanent is True
    assert caught.value.disable_channel is True


@pytest.mark.parametrize(
    ("status_code", "category"),
    [
        (410, "webpush_subscription_expired"),
        (401, "webpush_vapid_auth_failed"),
        (400, "webpush_subscription_rejected"),
        (503, "webpush_provider_error"),
    ],
)
async def test_web_push_provider_failure_is_safely_classified(monkeypatch, status_code, category):
    from rail_waitlist.config import get_settings

    subscription_private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_public_key = subscription_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    response = Response()
    response.status_code = status_code

    def fake_webpush(**kwargs):
        raise WebPushException("provider response omitted", response=response)

    settings = get_settings()
    previous = settings.webpush_vapid_private_key
    settings.webpush_vapid_private_key = base64.urlsafe_b64encode(b"B" * 32).rstrip(b"=").decode()
    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    try:
        with pytest.raises(NotificationDeliveryError, match=f"^{category}$") as caught:
            await deliver_notification(
                NotificationKind.WEB_PUSH,
                {
                    "subscription_info": {
                        "endpoint": "https://push.example/subscription",
                        "keys": {
                            "p256dh": base64.urlsafe_b64encode(subscription_public_key)
                            .rstrip(b"=")
                            .decode(),
                            "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
                        },
                    }
                },
                {"message": "test"},
            )
    finally:
        settings.webpush_vapid_private_key = previous

    assert caught.value.permanent is (status_code in {400, 410})
    assert caught.value.disable_channel is (status_code in {400, 410})


async def test_invalid_web_push_subscription_does_not_call_sender(monkeypatch):
    called = False

    def fake_webpush(**kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    with pytest.raises(NotificationDeliveryError, match="^webpush_subscription_invalid$"):
        await deliver_notification(
            NotificationKind.WEB_PUSH,
            {
                "subscription_info": {
                    "endpoint": "https://push.example/subscription",
                    "keys": {"p256dh": "not-a-key", "auth": "not-an-auth-secret"},
                }
            },
            {"message": "test"},
        )
    assert called is False


def test_pem_webpush_vapid_key_is_converted_to_base64url_der():
    private_key = ec.generate_private_key(ec.SECP256R1())
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()

    normalized = normalize_webpush_vapid_private_key(pem)

    padded = normalized + "=" * (-len(normalized) % 4)
    decoded = base64.urlsafe_b64decode(padded)
    restored = serialization.load_der_private_key(decoded, password=None)
    parsed_by_sender = Vapid.from_string(normalized)
    assert restored.private_numbers() == private_key.private_numbers()
    assert parsed_by_sender.private_key.private_numbers() == private_key.private_numbers()
    assert "PRIVATE KEY" not in normalized


async def test_invalid_vapid_subject_is_classified_as_server_configuration(monkeypatch):
    from rail_waitlist.config import get_settings

    subscription_private_key = ec.generate_private_key(ec.SECP256R1())
    subscription_public_key = subscription_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )

    def fake_webpush(**kwargs):
        raise VapidException("details omitted")

    settings = get_settings()
    previous = settings.webpush_vapid_private_key
    settings.webpush_vapid_private_key = base64.urlsafe_b64encode(b"B" * 32).rstrip(b"=").decode()
    monkeypatch.setattr("rail_waitlist.notifications.webpush", fake_webpush)
    try:
        with pytest.raises(
            NotificationDeliveryError,
            match="^webpush_vapid_configuration_invalid$",
        ):
            await deliver_notification(
                NotificationKind.WEB_PUSH,
                {
                    "subscription_info": {
                        "endpoint": "https://push.example/subscription",
                        "keys": {
                            "p256dh": base64.urlsafe_b64encode(subscription_public_key)
                            .rstrip(b"=")
                            .decode(),
                            "auth": base64.urlsafe_b64encode(b"A" * 16).rstrip(b"=").decode(),
                        },
                    }
                },
                {"message": "test"},
            )
    finally:
        settings.webpush_vapid_private_key = previous


def test_base64url_webpush_vapid_key_is_left_unchanged():
    key = base64.urlsafe_b64encode(b"B" * 32).rstrip(b"=").decode()
    assert normalize_webpush_vapid_private_key(key) == key


def test_invalid_base64url_webpush_vapid_key_has_sanitized_error():
    with pytest.raises(NotificationDeliveryError, match="^webpush_vapid_key_invalid$"):
        normalize_webpush_vapid_private_key("not-a-private-key")


def test_invalid_pem_webpush_vapid_key_has_sanitized_error():
    with pytest.raises(NotificationDeliveryError, match="webpush_vapid_key_invalid"):
        normalize_webpush_vapid_private_key(
            "-----BEGIN PRIVATE KEY-----\ninvalid\n-----END PRIVATE KEY-----"
        )
