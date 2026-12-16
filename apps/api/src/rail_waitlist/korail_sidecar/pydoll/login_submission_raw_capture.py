"""Wire-level unfiltered parallel capture for one login submission window.

Card t_f53ba897 (P0-2): the owner observer's filter can silently drop requests
that never matched its official-origin contract, so ``requests=[]`` alone
cannot separate "the page made no requests" from "requests went out and the
filter dropped them". This module opens a second, unfiltered CDP connection to
the same page target and counts every request-class event by bounded
(resource type, method, host) buckets plus completion latency.

Instrumentation only: it never sends, modifies or retries a request and never
changes the login verdict. Every step fails open and every logged value is a
non-sensitive aggregate — CDP resource types, HTTP methods, hostnames, counts
and latencies. URLs, query strings, headers and bodies never enter this
module's state or logs.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

# Bounded budgets: the capture may add at most one connect attempt per login
# attempt and a short settle before draining, so it cannot extend the window.
RAW_CAPTURE_OPEN_TIMEOUT_SECONDS = 2.0
RAW_CAPTURE_SETTLE_SECONDS = 0.15
BUFFER_READ_TIMEOUT_SECONDS = 1.0

MAX_TRACKED_LATENCY_IDS = 64
MAX_BUCKET_ROWS = 24
MAX_CROSSCHECK_ROWS = 8
_MAX_WS_ADDRESS_LENGTH = 2048
_HOST_TOKEN_LIMIT = 63
_TOKEN_LIMIT = 16
_METHOD_TOKEN_LIMIT = 8
_URL_LENGTH_LIMIT = 16384
_OFFICIAL_HOST = "www.korail.com"
_REQUEST_WILL_BE_SENT = "Network.requestWillBeSent"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def log_safe_token(value: object, limit: int) -> str:
    """Return one printable-ASCII log token or ``-``; never echoes raw input."""

    if not isinstance(value, str) or not value:
        return "-"
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit:
        return "-"
    if any(not 33 <= ord(character) <= 126 for character in cleaned):
        return "-"
    return cleaned


def _host_token(url: object) -> str:
    if not isinstance(url, str) or not url or len(url) > _URL_LENGTH_LIMIT:
        return "-"
    try:
        hostname = urlsplit(url).hostname
    except ValueError:
        return "-"
    return log_safe_token(hostname, _HOST_TOKEN_LIMIT).lower() if hostname else "-"


def _timestamp(params: Mapping[str, object]) -> float | None:
    value = params.get("timestamp")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        return None
    return float(value)


def _params_of(event: object) -> Mapping[str, object] | None:
    if not isinstance(event, Mapping):
        return None
    params = event.get("params")
    return params if isinstance(params, Mapping) else None


@dataclass(frozen=True, slots=True)
class RawCaptureTarget:
    """One page target reachable through the browser's own loopback debug port."""

    ws_address: str | None = None
    connection_port: int | None = None
    page_id: str | None = None


@dataclass(frozen=True, slots=True)
class RawCaptureSummary:
    """Closed-state, non-sensitive aggregates of one capture window."""

    outcome: str
    requests: int = 0
    official_post: int = 0
    completed: int = 0
    latency_max_ms: int | None = None
    buckets: tuple[dict[str, object], ...] = ()
    truncated: bool = False


def resolve_raw_capture_target(tab: object) -> RawCaptureTarget | None:
    """Read the page target a pydoll tab already owns; None keeps capture off.

    The attributes are pydoll internals pinned by the locked dependency
    (``pydoll-python==2.23.1``); anything unexpected degrades to "no target"
    so the capture never blocks or changes the login path.
    """

    ws_address = getattr(tab, "_ws_address", None)
    if isinstance(ws_address, str) and ws_address.startswith(("ws://", "wss://")):
        if len(ws_address) <= _MAX_WS_ADDRESS_LENGTH and all(
            33 <= ord(character) <= 126 for character in ws_address
        ):
            host = urlsplit(ws_address).hostname
            if host is not None and host.lower() in _LOOPBACK_HOSTS:
                return RawCaptureTarget(ws_address=ws_address)
    port = getattr(tab, "_connection_port", None)
    page_id = getattr(tab, "_target_id", None)
    if (
        isinstance(port, int)
        and not isinstance(port, bool)
        and 0 < port < 65536
        and isinstance(page_id, str)
        and 0 < len(page_id) <= 256
        and all(33 <= ord(character) <= 126 for character in page_id)
    ):
        return RawCaptureTarget(connection_port=port, page_id=page_id)
    return None


def open_raw_capture(tab: object) -> PydollRawNetworkCapture | None:
    """Build the capture handle for ``tab``; None means "target unavailable"."""

    target = resolve_raw_capture_target(tab)
    if target is None:
        return None
    return PydollRawNetworkCapture(target)


class PydollRawNetworkCapture:
    """Count unfiltered request events on a private CDP connection.

    Lifecycle: ``await open()`` once at window start (bounded, never raises),
    ``await close()`` once at window end (drains counters, closes the private
    connection, never raises). Callbacks only increment bounded integers; a
    dropped tail event at close time weakens the evidence but never the
    product behavior.
    """

    def __init__(
        self,
        target: RawCaptureTarget,
        *,
        connect_timeout: float = RAW_CAPTURE_OPEN_TIMEOUT_SECONDS,
        settle_seconds: float = RAW_CAPTURE_SETTLE_SECONDS,
    ) -> None:
        if not math.isfinite(connect_timeout) or connect_timeout <= 0:
            raise ValueError("raw capture connect timeout must be finite and positive")
        if not math.isfinite(settle_seconds) or settle_seconds < 0:
            raise ValueError("raw capture settle seconds must be finite and non-negative")
        self._target = target
        self._connect_timeout = connect_timeout
        self._settle_seconds = settle_seconds
        self._handler: Any | None = None
        self._outcome = "not_started"
        self._closed = False
        self._requests = 0
        self._official_post = 0
        self._completed = 0
        self._latency_max_ms: int | None = None
        self._bucket_counts: dict[tuple[str, str, str], int] = {}
        self._sent_timestamps: dict[str, float] = {}

    @property
    def outcome(self) -> str:
        return self._outcome

    async def open(self) -> str:
        """Connect, enable the Network domain and register counters; never raises."""

        if self._closed:
            self._outcome = "closed_before_open"
            return self._outcome
        try:
            # Importing this module must not require Pydoll; the vendor class
            # is resolved lazily so the observer keeps its import contract.
            from pydoll.connection.connection_handler import ConnectionHandler

            if self._target.ws_address is not None:
                handler = ConnectionHandler(ws_address=self._target.ws_address)
            else:
                handler = ConnectionHandler(
                    connection_port=self._target.connection_port,
                    page_id=self._target.page_id,
                )
        except Exception:  # noqa: BLE001 -- evidence must never change the login verdict.
            self._outcome = "connect_failed"
            return self._outcome
        self._handler = handler
        try:
            response = await asyncio.wait_for(
                handler.execute_command({"method": "Network.enable", "params": {}}),
                timeout=self._connect_timeout,
            )
        except Exception:  # noqa: BLE001 -- the closed token replaces the error detail.
            self._outcome = "enable_failed"
            await self._release_handler()
            return self._outcome
        # Vendor contract (pydoll 2.23.1): execute_command resolves CDP error
        # envelopes as parsed dicts and only raises for timeouts and closed
        # sockets, so a rejected Network.enable would otherwise be misrecorded
        # as an armed capture (review round 1 D4).
        if isinstance(response, Mapping) and "error" in response:
            self._outcome = "enable_failed"
            await self._release_handler()
            return self._outcome
        try:
            await handler.register_callback(_REQUEST_WILL_BE_SENT, self._on_request_will_be_sent)
            await handler.register_callback("Network.loadingFinished", self._on_loading_done)
            await handler.register_callback("Network.loadingFailed", self._on_loading_done)
        except Exception:  # noqa: BLE001 -- registration is best effort on a private socket.
            self._outcome = "register_failed"
            await self._release_handler()
            return self._outcome
        self._outcome = "armed"
        return self._outcome

    async def close(self) -> RawCaptureSummary:
        """Settle briefly, close the private connection and snapshot counters."""

        if self._closed:
            return self._summary()
        self._closed = True
        try:
            if self._outcome == "armed" and self._settle_seconds > 0:
                try:
                    await asyncio.sleep(self._settle_seconds)
                except Exception:  # noqa: BLE001 -- a settle hiccup must not lose counters.
                    pass
        finally:
            # Cancellation during the settle must still release the socket;
            # the release is a cancellation-surviving coroutine (review round
            # 1 D1), so the guarantee no longer depends on a synchronous call.
            await self._release_handler()
        return self._summary()

    async def _on_request_will_be_sent(self, event: object) -> None:
        params = _params_of(event)
        if params is None:
            return
        self._requests += 1
        resource_type = log_safe_token(params.get("type"), _TOKEN_LIMIT)
        method = "-"
        host = "-"
        request = params.get("request")
        if isinstance(request, Mapping):
            method = log_safe_token(request.get("method"), _METHOD_TOKEN_LIMIT)
            host = _host_token(request.get("url"))
            if host == _OFFICIAL_HOST and method == "POST":
                self._official_post += 1
        key = (resource_type, method, host)
        self._bucket_counts[key] = self._bucket_counts.get(key, 0) + 1
        request_id = params.get("requestId")
        timestamp = _timestamp(params)
        if (
            isinstance(request_id, str)
            and 0 < len(request_id) <= 256
            and timestamp is not None
            and len(self._sent_timestamps) < MAX_TRACKED_LATENCY_IDS
        ):
            self._sent_timestamps[request_id] = timestamp

    async def _on_loading_done(self, event: object) -> None:
        params = _params_of(event)
        if params is None:
            return
        self._completed += 1
        request_id = params.get("requestId")
        finished_at = _timestamp(params)
        if not isinstance(request_id, str) or finished_at is None:
            return
        sent_at = self._sent_timestamps.pop(request_id, None)
        if sent_at is None:
            return
        delta_ms = int(round((finished_at - sent_at) * 1000))
        if delta_ms < 0:
            return
        if self._latency_max_ms is None or delta_ms > self._latency_max_ms:
            self._latency_max_ms = delta_ms

    async def _release_handler(self) -> None:
        """Close the private socket to completion even under cancellation.

        Mirrors the guaranteed-cleanup idiom the observation owner uses, kept
        local so this leaf module retains its stdlib-only import contract:
        the close runs as a task, repeated cancellations are drained while it
        finishes, and the pending one is re-raised afterwards (review round
        1 D1 — the vendor ``ConnectionHandler.close`` is ``async def``, so a
        synchronous call leaked the private CDP socket and receive task on
        every attempt). ``_close_handler`` never raises, so a dead socket
        only weakens the evidence, as before.
        """

        handler, self._handler = self._handler, None
        if handler is None:
            return
        closing: asyncio.Task[None] = asyncio.ensure_future(self._close_handler(handler))
        pending: asyncio.CancelledError | None = None
        while not closing.done():
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError as error:
                if pending is None:
                    pending = error
        if not closing.cancelled():
            closing.exception()  # consumed: the close coroutine is fail-open.
        if pending is not None:
            raise pending

    async def _close_handler(self, handler: Any) -> None:
        try:
            await handler.close()
        except Exception:  # noqa: BLE001 -- closing a dead private socket is not an error.
            pass

    def _summary(self) -> RawCaptureSummary:
        rows = sorted(self._bucket_counts.items(), key=lambda item: (-item[1], item[0]))
        return RawCaptureSummary(
            outcome=self._outcome,
            requests=self._requests,
            official_post=self._official_post,
            completed=self._completed,
            latency_max_ms=self._latency_max_ms,
            buckets=tuple(
                {"type": key[0], "method": key[1], "host": key[2], "count": count}
                for key, count in rows[:MAX_BUCKET_ROWS]
            ),
            truncated=len(rows) > MAX_BUCKET_ROWS,
        )


def aggregate_endpoint_buckets(
    entries: Iterable[object],
    *,
    max_rows: int,
) -> tuple[int, tuple[dict[str, object], ...], bool]:
    """Aggregate buffered request events into bounded non-sensitive buckets.

    Used by the pydoll buffer cross-check. Its deque also stores ExtraInfo
    events; count only the exact event the request observer subscribes to.
    Only type, method and hostname survive; paths, queries and identifiers
    never leave this function.
    """

    counts: dict[tuple[str, str, str], int] = {}
    total = 0
    for entry in entries:
        if not isinstance(entry, Mapping) or entry.get("method") != _REQUEST_WILL_BE_SENT:
            continue
        params = _params_of(entry)
        if params is None:
            continue
        total += 1
        resource_type = log_safe_token(params.get("type"), _TOKEN_LIMIT)
        method = "-"
        host = "-"
        request = params.get("request")
        if isinstance(request, Mapping):
            method = log_safe_token(request.get("method"), _METHOD_TOKEN_LIMIT)
            host = _host_token(request.get("url"))
        key = (resource_type, method, host)
        counts[key] = counts.get(key, 0) + 1
    rows = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return (
        total,
        tuple(
            {"type": key[0], "method": key[1], "host": key[2], "count": count}
            for key, count in rows[:max_rows]
        ),
        len(rows) > max_rows,
    )


__all__ = [
    "BUFFER_READ_TIMEOUT_SECONDS",
    "PydollRawNetworkCapture",
    "RAW_CAPTURE_OPEN_TIMEOUT_SECONDS",
    "RAW_CAPTURE_SETTLE_SECONDS",
    "RawCaptureSummary",
    "RawCaptureTarget",
    "aggregate_endpoint_buckets",
    "log_safe_token",
    "open_raw_capture",
    "resolve_raw_capture_target",
]
