from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx2
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import VapidException
from pywebpush import WebPushException, webpush

from .config import get_settings
from .domain import NotificationKind


class NotificationDeliveryError(RuntimeError):
    def __init__(
        self,
        category: str,
        *,
        permanent: bool = False,
        disable_channel: bool = False,
    ) -> None:
        super().__init__(category)
        self.category = category
        self.permanent = permanent
        self.disable_channel = disable_channel


BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.aws.internal",
}

WEBPUSH_EXPIRED_STATUS_CODES = {404, 410}
WEBPUSH_VAPID_AUTH_STATUS_CODES = {401, 403}
# The delivery loop keys its consecutive-failure cleanup counter off this exact
# category; keep the classifier and the loop in sync through this constant.
WEBPUSH_VAPID_AUTH_FAILED_CATEGORY = "webpush_vapid_auth_failed"
WEBPUSH_HIGH_URGENCY_STATUSES = frozenset(
    {
        "official_waitlist",
        "seat_found",
        "reserving",
        "payment_required",
        "auth_required",
    }
)

# Discord user ids are snowflakes: 17-20 ASCII decimal digits that must also fit a
# uint64. `\d` would also match fullwidth digits that Discord rejects, so the pattern
# is ASCII-only and the parsed value is range-checked; a mention is only honored for
# an id in this shape so a stored config can never widen the ping beyond one user.
DISCORD_MENTION_USER_ID_PATTERN = re.compile(r"\A[0-9]{17,20}\Z")
DISCORD_MENTION_USER_ID_MAX = 2**64 - 1


def is_discord_mention_user_id(value: object) -> bool:
    """True when a config value is a Discord snowflake usable as a webhook mention."""
    if not isinstance(value, str) or DISCORD_MENTION_USER_ID_PATTERN.match(value) is None:
        return False
    return int(value) <= DISCORD_MENTION_USER_ID_MAX


def _discord_response_confirms_storage(response: httpx2.Response) -> bool:
    """True when a Discord webhook response reports the stored message.

    ``wait=false`` can answer 204 even when the message was not stored; ``wait=true``
    returns the persisted message object. A 2xx without that body is treated as
    unconfirmed so delivery fails loudly instead of recording a silent success that
    the other-channel fallback should cover.
    """
    if response.status_code == 204 or not response.content:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and bool(body.get("id"))


def _with_single_wait_param(url: str) -> str:
    """Compose the final webhook query: keep other pairs, force exactly one wait=true.

    httpx2's ``params`` argument replaces the URL's existing query instead of
    merging, so ``params={"wait": "true"}`` would drop a configured ``thread_id``
    and break Discord thread targeting (forum and media webhooks). Every other
    pair keeps its original encoding and position; any existing wait value is
    replaced by a single ``wait=true``.
    """
    parsed = urlsplit(url)
    kept = [part for part in parsed.query.split("&") if part and part.split("=", 1)[0] != "wait"]
    query = "&".join([*kept, "wait=true"])
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", query, ""))


def _invalid_webpush_subscription_error() -> NotificationDeliveryError:
    return NotificationDeliveryError(
        "webpush_subscription_invalid",
        permanent=True,
        disable_channel=True,
    )


def _webpush_delivery_headers(message: dict[str, Any]) -> dict[str, str] | None:
    """Raise delivery urgency only for explicit time-sensitive internal payloads.

    Urgency helps the push service schedule delivery; it does not guarantee Android
    heads-up presentation. Test notifications use the explicit ``seat_found`` status
    so unknown statuses and lookalike payloads remain at the provider default.
    """

    status = message.get("status")
    if isinstance(status, str) and status in WEBPUSH_HIGH_URGENCY_STATUSES:
        return {"Urgency": "high"}

    return None


def _decode_base64url(value: str, *, error_category: str) -> bytes:
    try:
        encoded = value.encode("ascii")
        return base64.b64decode(
            encoded + b"=" * (-len(encoded) % 4),
            altchars=b"-_",
            validate=True,
        )
    except (UnicodeEncodeError, ValueError) as error:
        raise NotificationDeliveryError(error_category) from error


def normalize_webpush_subscription(config: dict[str, Any]) -> dict[str, Any]:
    """Validate browser subscription data before it reaches pywebpush.

    The exception category deliberately contains no endpoint or key material. This
    keeps malformed browser state separate from VAPID server configuration failures.
    """

    try:
        subscription: Any = config["subscription_info"]
        if isinstance(subscription, str):
            subscription = json.loads(subscription)
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise _invalid_webpush_subscription_error() from error
    if not isinstance(subscription, dict):
        raise _invalid_webpush_subscription_error()

    endpoint = subscription.get("endpoint")
    keys = subscription.get("keys")
    if not isinstance(endpoint, str) or not isinstance(keys, dict):
        raise _invalid_webpush_subscription_error()
    try:
        parsed_endpoint = urlsplit(endpoint)
    except (TypeError, ValueError) as error:
        raise _invalid_webpush_subscription_error() from error
    if (
        parsed_endpoint.scheme.lower() != "https"
        or not parsed_endpoint.hostname
        or parsed_endpoint.username
        or parsed_endpoint.password
    ):
        raise _invalid_webpush_subscription_error()

    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not isinstance(p256dh, str) or not isinstance(auth, str) or not p256dh or not auth:
        raise _invalid_webpush_subscription_error()
    try:
        public_key = _decode_base64url(p256dh, error_category="webpush_subscription_invalid")
        auth_secret = _decode_base64url(auth, error_category="webpush_subscription_invalid")
    except NotificationDeliveryError as error:
        raise _invalid_webpush_subscription_error() from error
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    except ValueError as error:
        raise _invalid_webpush_subscription_error() from error
    if len(auth_secret) != 16:
        raise _invalid_webpush_subscription_error()
    return subscription


def normalize_webpush_vapid_private_key(private_key: str) -> str:
    """Return the in-memory key format accepted by pywebpush.

    pywebpush treats a string as base64url-encoded RAW/DER unless the string is a
    filesystem path. Our deployment intentionally injects the secret directly through
    the environment, so a PEM string must be converted to base64url DER first rather
    than being mistaken for an encoded key.
    """

    try:
        if private_key.lstrip().startswith("-----BEGIN"):
            key = serialization.load_pem_private_key(private_key.encode(), password=None)
            if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
                key.curve,
                ec.SECP256R1,  # gitleaks:allow -- 공개 P-256 곡선 상수
            ):
                raise ValueError("Web Push VAPID requires a P-256 private key")
            der = key.private_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
            return base64.urlsafe_b64encode(der).rstrip(b"=").decode("ascii")

        decoded = _decode_base64url(private_key, error_category="webpush_vapid_key_invalid")
        if len(decoded) == 32:
            ec.derive_private_key(int.from_bytes(decoded, "big"), ec.SECP256R1())
        else:
            key = serialization.load_der_private_key(decoded, password=None)
            if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
                key.curve,
                ec.SECP256R1,  # gitleaks:allow -- 공개 P-256 곡선 상수
            ):
                raise ValueError("Web Push VAPID requires a P-256 private key")
    except NotificationDeliveryError:
        raise
    except (TypeError, ValueError) as error:
        raise NotificationDeliveryError("webpush_vapid_key_invalid") from error
    return private_key


def _classify_webpush_provider_error(error: WebPushException) -> NotificationDeliveryError:
    response = error.response
    status_code = getattr(response, "status_code", None)
    if status_code in WEBPUSH_EXPIRED_STATUS_CODES:
        return NotificationDeliveryError(
            "webpush_subscription_expired",
            permanent=True,
            disable_channel=True,
        )
    if status_code in WEBPUSH_VAPID_AUTH_STATUS_CODES:
        return NotificationDeliveryError(WEBPUSH_VAPID_AUTH_FAILED_CATEGORY)
    if status_code == 400:
        return NotificationDeliveryError(
            "webpush_subscription_rejected",
            permanent=True,
            disable_channel=True,
        )
    return NotificationDeliveryError("webpush_provider_error")


def validate_webhook_url_syntax(url: str, *, allow_http: bool = False) -> tuple[str, int]:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except (TypeError, ValueError) as error:
        raise ValueError("webhook URL is invalid") from error
    allowed_schemes = {"https"} | ({"http"} if allow_http else set())
    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError("webhook URL must use HTTPS")
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("webhook URL host is invalid")
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise ValueError("webhook URL cannot target a local or metadata host")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValueError("webhook URL must target a public IP address")
    return hostname, port or (443 if parsed.scheme.lower() == "https" else 80)


async def validated_webhook_target(url: str) -> tuple[str, str, str]:
    hostname, port = validate_webhook_url_syntax(url)
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            resolved = await asyncio.to_thread(
                socket.getaddrinfo, hostname, port, 0, socket.SOCK_STREAM
            )
        except socket.gaierror as error:
            raise NotificationDeliveryError("webhook_dns_resolution_failed") from error
        addresses: set[str] = {str(item[4][0]) for item in resolved}
    else:
        addresses = {str(literal)}
    if not addresses:
        raise NotificationDeliveryError("webhook_dns_resolution_failed")
    for value in addresses:
        try:
            address = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError as error:
            raise NotificationDeliveryError("webhook_dns_result_invalid") from error
        if not address.is_global:
            raise NotificationDeliveryError("webhook_private_destination_blocked")
    selected = min(addresses).split("%", 1)[0]
    parsed = urlsplit(url)
    ip_literal = f"[{selected}]" if ":" in selected else selected
    default_port = 443 if parsed.scheme.lower() == "https" else 80
    netloc = ip_literal if port == default_port else f"{ip_literal}:{port}"
    pinned_url = urlunsplit((parsed.scheme, netloc, parsed.path or "/", parsed.query, ""))
    host_header = hostname if port == default_port else f"{hostname}:{port}"
    return pinned_url, host_header, hostname


async def validate_webhook_destination(url: str) -> None:
    await validated_webhook_target(url)


async def deliver_notification(
    kind: NotificationKind,
    config: dict[str, Any],
    message: dict[str, Any],
    client: httpx2.AsyncClient | None = None,
) -> None:
    if kind in {NotificationKind.ANDROID_FCM, NotificationKind.IOS_APNS}:
        # These enum values and possible persisted rows are retained only for migration
        # compatibility. Never reinterpret legacy native credentials as a webhook config.
        raise NotificationDeliveryError(
            "native_push_retired",
            permanent=True,
            disable_channel=True,
        )

    if kind == NotificationKind.WEB_PUSH:
        try:
            subscription = normalize_webpush_subscription(config)
            settings = get_settings()
            vapid_private_key = settings.webpush_private_key()
            if not vapid_private_key:
                raise NotificationDeliveryError("webpush_vapid_key_not_configured")
            normalized_vapid_private_key = normalize_webpush_vapid_private_key(vapid_private_key)
            delivery_headers = _webpush_delivery_headers(message)
            webpush_kwargs: dict[str, Any] = {
                "subscription_info": subscription,
                "data": json.dumps(message, ensure_ascii=False),
                "vapid_private_key": normalized_vapid_private_key,
                "vapid_claims": {"sub": settings.webpush_vapid_subject},
            }
            if delivery_headers is not None:
                webpush_kwargs["headers"] = delivery_headers
            await asyncio.to_thread(
                webpush,
                **webpush_kwargs,
            )
        except NotificationDeliveryError:
            raise
        except WebPushException as error:
            raise _classify_webpush_provider_error(error) from error
        except (VapidException, ValueError) as error:
            raise NotificationDeliveryError("webpush_vapid_configuration_invalid") from error
        except Exception as error:
            raise NotificationDeliveryError(type(error).__name__) from error
        return

    owns_client = client is None
    client = client or httpx2.AsyncClient(timeout=10, follow_redirects=False)
    try:
        if kind == NotificationKind.TELEGRAM:
            response = await client.post(
                f"https://api.telegram.org/bot{config['bot_token']}/sendMessage",
                json={"chat_id": config["chat_id"], "text": message.get("message", "알림 테스트")},
            )
        elif kind == NotificationKind.DISCORD_WEBHOOK:
            pinned_url, host_header, sni_hostname = await validated_webhook_target(config["url"])
            content = message.get("message", "알림 테스트")
            discord_payload: dict[str, Any] = {"content": content}
            mention_user_id = config.get("mention_user_id")
            if is_discord_mention_user_id(mention_user_id):
                # A configured mention turns delivery into a pinging notification for the
                # payment-deadline window. allowed_mentions keeps the generated content
                # from expanding into other pings; an invalid stored id degrades to a
                # plain message instead of failing the whole delivery.
                discord_payload["content"] = f"<@{mention_user_id}> {content}"
                discord_payload["allowed_mentions"] = {"users": [mention_user_id]}
            response = await client.post(
                _with_single_wait_param(pinned_url),
                # wait=true makes Discord store the message before answering and return
                # the stored message object, so a successful response confirms storage.
                # The query is composed directly because httpx2 params replace the
                # URL's existing query (a configured thread_id would be lost).
                json=discord_payload,
                headers={"Host": host_header},
                follow_redirects=False,
                extensions={"sni_hostname": sni_hostname},
            )
        else:
            pinned_url, host_header, sni_hostname = await validated_webhook_target(config["url"])
            headers = {"Content-Type": "application/json", "Host": host_header}
            if config.get("authorization"):
                headers["Authorization"] = config["authorization"]
            response = await client.post(
                pinned_url,
                json=message,
                headers=headers,
                follow_redirects=False,
                extensions={"sni_hostname": sni_hostname},
            )
        if response.is_redirect:
            raise NotificationDeliveryError("webhook_redirect_blocked")
        response.raise_for_status()
        if kind == NotificationKind.DISCORD_WEBHOOK and not _discord_response_confirms_storage(
            response
        ):
            # Without the stored message body the message may never have been stored;
            # fail loudly so the outbox retries and the other-channel fallback can
            # carry the time-critical copy.
            raise NotificationDeliveryError("discord_message_not_persisted")
    except NotificationDeliveryError:
        raise
    except (httpx2.HTTPError, KeyError, ValueError) as error:
        raise NotificationDeliveryError(type(error).__name__) from error
    finally:
        if owns_client:
            await client.aclose()
