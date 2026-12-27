"""Capture the site's own ``loginCheck`` XHR during a navigation.

This is the prewarm / reused-session probe only. The page is navigated with
``go_to`` and the ``loginCheck`` request the site itself issues while
hydrating its header is observed through the Network domain. No script is
evaluated: the verdict comes from ``Network.responseReceived``,
``Network.loadingFinished`` and ``Network.getResponseBody``.

The body contract mirrors the previous in-page probe exactly: HTTP 429 is a
rate limit, 403 is protection, any other non-200 is unavailable, the MIME
type (before any ``;`` parameters) must be ``application/json`` or
``text/html``, the JSON payload must be an object with a string
``strResult`` and, when present and non-null, a string ``h_msg_cd``, and the
session is authenticated only for ``strResult == "SUCC"`` with no
``h_msg_cd``. A missing, cached, duplicated or timed-out capture is never
promoted from the rendered header; it fails closed as unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

from ..browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from .chromium_lifecycle import finish_owned_cleanup

__all__ = (
    "LoginCheckCaptureObserver",
    "LoginCheckCaptureSnapshot",
    "capture_login_check",
    "login_check_outcome_label",
    "observe_login_check",
    "resolve_login_check_snapshot",
)

_LOGIN_CHECK_PATH = "/ebizweb/common/loginCheck"
_BODY_LIMIT = 65_536
_TERMINAL_STATES = frozenset({"authenticated", "logged_out", "failed", "ambiguous"})

LoginCheckCaptureFailure = Literal[
    "observer_unavailable",
    "invalid_navigation",
    "invalid_response",
    "http_error",
    "network_error",
    "body_unavailable",
    "body_too_large",
    "timeout",
    "ambiguous",
    "rate_limited",
    "protection",
    "closed",
]


class LoginCheckObservationTab(Protocol):
    @property
    def network_events_enabled(self) -> bool: ...

    async def enable_network_events(self) -> object: ...

    async def disable_network_events(self) -> object: ...

    async def on(self, event: object, callback: Callable[[dict[str, Any]], None]) -> int: ...

    async def remove_callback(self, callback_id: int) -> object: ...

    async def _execute_command(self, command: Any) -> object: ...


@dataclass(frozen=True, slots=True)
class LoginCheckCaptureSnapshot:
    state: Literal[
        "missing", "in_flight", "body_pending", "authenticated", "logged_out", "failed", "ambiguous"
    ] = "missing"
    failure: LoginCheckCaptureFailure | None = None
    # ``err_code_present`` mirrors the in-page probe: it is set only when the
    # provider payload carried an ``errCode`` key, whether or not the rest
    # of the payload passed the shape check. The value is sliced to 64
    # characters and is sanitised again by the driver before logging.
    err_code_present: bool = False
    err_code: str | None = None


def _mapping(value: object) -> Mapping[str, object] | None:
    return value if isinstance(value, Mapping) else None


def _params(event: object) -> Mapping[str, object] | None:
    envelope = _mapping(event)
    return _mapping(envelope.get("params")) if envelope is not None else None


def _identifier(value: object) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 256 else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def _official_url(value: object, path: str, *, allow_query: bool = False) -> bool:
    if not isinstance(value, str) or len(value) > 16_384:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "www.korail.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and parsed.path == path
            and not parsed.fragment
            and (allow_query or not parsed.query)
        )
    except ValueError:
        return False


def _is_login_check_request(params: Mapping[str, object], request: Mapping[str, object]) -> bool:
    return (
        params.get("type") in {"XHR", "Fetch"}
        and request.get("method") == "GET"
        and _identifier(params.get("requestId")) is not None
        and _official_url(request.get("url"), _LOGIN_CHECK_PATH, allow_query=True)
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous loginCheck response")
        result[key] = value
    return result


def _err_code_projection(payload: Mapping[str, object]) -> tuple[bool, str | None]:
    if "errCode" not in payload:
        return False, None
    value = payload["errCode"]
    return True, value[:64] if isinstance(value, str) else None


class LoginCheckCaptureObserver:
    """Keep transient CDP correlation identifiers, never request or response material."""

    def __init__(
        self,
        timeout_seconds: float,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        wall_time: Callable[[], float] = time.time,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("loginCheck capture timeout must be finite and positive")
        self._timeout = timeout_seconds
        self._monotonic = monotonic
        self._wall_time = wall_time
        self._deadline: float | None = None
        self._armed_wall_time: float | None = None
        self._request: str | None = None
        self._request_timestamp: float | None = None
        self._request_observed = False
        self._reading_body = False
        self._response_received = False
        self._closed = False
        self._snapshot = LoginCheckCaptureSnapshot()

    def arm(self) -> None:
        self._deadline = self._monotonic() + self._timeout
        self._armed_wall_time = self._wall_time()

    def fail(self, reason: LoginCheckCaptureFailure) -> None:
        self._snapshot = LoginCheckCaptureSnapshot("failed", reason)

    def _set_terminal(
        self,
        state: Literal["authenticated", "logged_out"],
        *,
        err_code_present: bool = False,
        err_code: str | None = None,
    ) -> None:
        self._snapshot = LoginCheckCaptureSnapshot(
            state, err_code_present=err_code_present, err_code=err_code
        )

    def snapshot(self) -> LoginCheckCaptureSnapshot:
        if self._closed:
            return LoginCheckCaptureSnapshot("failed", "closed")
        if (
            self._deadline is not None
            and self._monotonic() >= self._deadline
            and self._snapshot.state not in _TERMINAL_STATES
        ):
            self.fail("timeout")
        return self._snapshot

    def _accepting(self) -> bool:
        return (
            self._deadline is not None
            and not self._closed
            and self._snapshot.state not in _TERMINAL_STATES
        )

    @property
    def request_observed(self) -> bool:
        return self._request_observed

    def on_request(self, event: object) -> None:
        if not self._accepting():
            return
        params = _params(event)
        request = _mapping(params.get("request")) if params is not None else None
        if params is None or request is None:
            return
        wall = _number(params.get("wallTime"))
        timestamp = _number(params.get("timestamp"))
        if (
            wall is None
            or self._armed_wall_time is None
            or wall < self._armed_wall_time
            or timestamp is None
        ):
            return
        request_id = _identifier(params.get("requestId"))
        if self._request is not None:
            if request_id == self._request:
                if params.get("redirectResponse") is not None:
                    self.fail("invalid_response")
                return
            # Only a second distinct loginCheck is ambiguous. A navigation
            # emits images, scripts and other XHRs around the captured
            # request; those must not discard an otherwise valid capture.
            if _is_login_check_request(params, request):
                self.fail("ambiguous")
            return
        if not _is_login_check_request(params, request):
            return
        if params.get("redirectResponse") is not None:
            self.fail("invalid_response")
            return
        self._request_observed = True
        self._request = request_id
        self._request_timestamp = timestamp
        self._snapshot = LoginCheckCaptureSnapshot("in_flight")

    def _matching(self, event: object) -> Mapping[str, object] | None:
        if not self._accepting() or self._request is None:
            return None
        params = _params(event)
        if params is None or params.get("requestId") != self._request:
            return None
        timestamp = _number(params.get("timestamp"))
        if (
            timestamp is None
            or self._request_timestamp is None
            or timestamp < self._request_timestamp
        ):
            self.fail("invalid_response")
            return None
        return params

    def on_response(self, event: object) -> None:
        params = self._matching(event)
        if params is None or self._snapshot.state != "in_flight":
            return
        if self._response_received:
            self.fail("invalid_response")
            return
        response = _mapping(params.get("response"))
        if (
            response is None
            or params.get("type") not in {"XHR", "Fetch"}
            or not _official_url(response.get("url"), _LOGIN_CHECK_PATH, allow_query=True)
            or any(
                response.get(flag) is True
                for flag in ("fromDiskCache", "fromServiceWorker", "fromPrefetchCache")
            )
        ):
            self.fail("invalid_response")
            return
        status = _number(response.get("status"))
        if status == 429:
            self.fail("rate_limited")
        elif status == 403:
            self.fail("protection")
        elif status != 200:
            self.fail("http_error")
        else:
            mime = response.get("mimeType")
            # The official endpoint serves its JSON as text/html; accept the
            # bare media type before any ``;`` parameters, case-insensitively.
            if not isinstance(mime, str) or mime.split(";", 1)[0].strip().lower() not in {
                "application/json",
                "text/html",
            }:
                self.fail("invalid_response")
            else:
                # Headers alone are not proof. loadingFinished owns the next transition.
                self._response_received = True

    def on_finished(self, event: object) -> None:
        params = self._matching(event)
        if params is None or self._snapshot.state != "in_flight":
            return
        size = _number(params.get("encodedDataLength"))
        if size is None or size > _BODY_LIMIT:
            self.fail("body_too_large")
        elif not self._response_received:
            self.fail("invalid_response")
        else:
            self._snapshot = LoginCheckCaptureSnapshot("body_pending")

    def on_failed(self, event: object) -> None:
        if self._matching(event) is not None:
            self.fail("network_error")

    async def read_completed_body(self, tab: LoginCheckObservationTab) -> None:
        if (
            not self._accepting()
            or self._snapshot.state != "body_pending"
            or self._request is None
            or self._reading_body
        ):
            return
        self._reading_body = True
        try:
            response = await tab._execute_command(
                {"method": "Network.getResponseBody", "params": {"requestId": self._request}}
            )
            if not self._accepting() or self._snapshot.state != "body_pending":
                return
            result = _mapping(response)
            result = _mapping(result.get("result")) if result is not None else None
            raw = result.get("body") if result is not None else None
            encoded = result.get("base64Encoded") if result is not None else None
            if not isinstance(raw, str) or not isinstance(encoded, bool):
                self.fail("body_unavailable")
                return
            if encoded and len(raw) > _BODY_LIMIT * 4 // 3 + 4:
                self.fail("body_too_large")
                return
            try:
                body = base64.b64decode(raw, validate=True) if encoded else raw.encode("utf-8")
            except ValueError:
                self.fail("body_unavailable")
                return
            if len(body) > _BODY_LIMIT:
                self.fail("body_too_large")
                return
            try:
                decoded = json.loads(body, object_pairs_hook=_unique_object)
            except ValueError:
                self.fail("invalid_response")
                return
            payload = _mapping(decoded)
            if payload is None:
                self.fail("invalid_response")
                return
            err_code_present, err_code = _err_code_projection(payload)
            if not isinstance(payload.get("strResult"), str) or (
                payload.get("h_msg_cd") is not None and not isinstance(payload.get("h_msg_cd"), str)
            ):
                # The shape check still projects an ``errCode`` for logging,
                # exactly as the in-page probe did before rejecting the shape.
                self._snapshot = LoginCheckCaptureSnapshot(
                    "failed",
                    "invalid_response",
                    err_code_present=err_code_present,
                    err_code=err_code,
                )
                return
            if payload["strResult"] == "SUCC" and not payload.get("h_msg_cd"):
                self._set_terminal(
                    "authenticated", err_code_present=err_code_present, err_code=err_code
                )
            else:
                self._set_terminal(
                    "logged_out", err_code_present=err_code_present, err_code=err_code
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            # CDP body retrieval or a local defect; no provider signal.
            if self._snapshot.state not in _TERMINAL_STATES:
                self.fail("body_unavailable")
        finally:
            self._reading_body = False

    def close(self) -> None:
        self._closed = True
        self._request = None
        self._request_timestamp = None
        self._request_observed = False
        self._deadline = None
        self._armed_wall_time = None
        self._response_received = False


def _events() -> tuple[object, object, object, object]:
    from pydoll.protocol.network.events import NetworkEvent

    return (
        NetworkEvent.REQUEST_WILL_BE_SENT,
        NetworkEvent.RESPONSE_RECEIVED,
        NetworkEvent.LOADING_FINISHED,
        NetworkEvent.LOADING_FAILED,
    )


@asynccontextmanager
async def observe_login_check(
    tab: LoginCheckObservationTab,
    timeout_seconds: float,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    wall_time: Callable[[], float] = time.time,
) -> AsyncIterator[LoginCheckCaptureObserver]:
    owner = LoginCheckCaptureObserver(timeout_seconds, monotonic=monotonic, wall_time=wall_time)
    callback_ids: list[int] = []
    network_owned = False
    try:
        try:
            events = _events()
            if not tab.network_events_enabled:
                network_owned = True
                await tab.enable_network_events()
            for event, callback in zip(
                events,
                (owner.on_request, owner.on_response, owner.on_finished, owner.on_failed),
                strict=True,
            ):
                callback_ids.append(await tab.on(event, callback))
            owner.arm()
        except Exception:
            # Missing observation can never manufacture a session verdict.
            owner.fail("observer_unavailable")
        yield owner
    finally:
        owner.close()
        await finish_owned_cleanup(_remove_callbacks(tab, callback_ids, network_owned))


async def _remove_callbacks(
    tab: LoginCheckObservationTab, callback_ids: list[int], network_owned: bool
) -> None:
    for callback_id in callback_ids:
        try:
            await tab.remove_callback(callback_id)
        except Exception:
            pass
    if network_owned:
        try:
            await tab.disable_network_events()
        except Exception:
            pass


async def capture_login_check(
    *,
    tab: LoginCheckObservationTab,
    navigate: Callable[[str, int], Awaitable[object]],
    navigation_url: str,
    timeout_seconds: float,
    navigation_timeout_seconds: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    wall_time: Callable[[], float] = time.time,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> LoginCheckCaptureSnapshot:
    """Navigate once and poll for the site's own ``loginCheck`` capture.

    Returns the final snapshot instead of raising so the caller can log the
    verdict with the same markers as the in-page probe before mapping it to
    a boolean or exception via :func:`resolve_login_check_snapshot`.
    """

    navigation_timeout = (
        timeout_seconds if navigation_timeout_seconds is None else navigation_timeout_seconds
    )
    if not math.isfinite(navigation_timeout) or navigation_timeout <= 0:
        raise ValueError("loginCheck navigation timeout must be finite and positive")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("loginCheck capture timeout must be finite and positive")
    async with observe_login_check(
        tab,
        navigation_timeout + timeout_seconds,
        monotonic=monotonic,
        wall_time=wall_time,
    ) as owner:
        if owner.snapshot().state != "failed":
            try:
                await navigate(navigation_url, max(1, int(navigation_timeout)))
            except asyncio.CancelledError:
                raise
            except Exception:
                # A load-signal failure (e.g. PageLoadTimeout) after the
                # loginCheck request was observed must not discard it: the
                # poll loop below still reads a completed body, or times
                # out fail-closed if the cycle never finishes. Only a
                # navigation that produced no loginCheck at all fails here.
                if not owner.request_observed:
                    owner.fail("invalid_navigation")
        deadline = monotonic() + timeout_seconds
        while monotonic() < deadline:
            await owner.read_completed_body(tab)
            if owner.snapshot().state in _TERMINAL_STATES:
                break
            await sleep(0.1)
        if owner.snapshot().state not in _TERMINAL_STATES:
            # The poll budget elapsed without a capture; a still-missing
            # request is a timeout, never a verdict.
            owner.fail("timeout")
        return owner.snapshot()


def login_check_outcome_label(snapshot: LoginCheckCaptureSnapshot) -> str:
    """Project a capture snapshot onto the in-page probe's outcome vocabulary."""

    if snapshot.state == "authenticated":
        return "authenticated"
    if snapshot.state == "logged_out":
        return "logged_out"
    if snapshot.failure == "rate_limited":
        return "rate_limited"
    if snapshot.failure == "protection":
        return "protected"
    return "source_unavailable"


def resolve_login_check_snapshot(snapshot: LoginCheckCaptureSnapshot) -> bool:
    if snapshot.state == "authenticated":
        return True
    if snapshot.state == "logged_out":
        return False
    if snapshot.failure == "rate_limited":
        raise BrowserRateLimited()
    if snapshot.failure == "protection":
        raise BrowserProtectionDetected(stage="session_keepalive")
    raise BrowserSourceUnavailable("session_keepalive")
