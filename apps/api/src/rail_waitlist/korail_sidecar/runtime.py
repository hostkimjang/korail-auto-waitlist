from __future__ import annotations

import asyncio
import functools
import logging
import os
import time
from collections.abc import Awaitable, Callable
from enum import StrEnum

from redis.asyncio import Redis

from ..notice_observations import RedisNoticeObservationWriter, UnrecognizedNoticeReport
from ..provider_adapters.korail_search_bootstrap import KorailStationIdentityResolver
from .browser_contracts import (
    BrowserClient,
)
from .browser_page_contracts import (
    FULLSTACK_E2E_PAGE_URL,
    OFFICIAL_KORAIL_SEARCH_URL,
)
from .playwright.client import PlaywrightKorailBrowserClient, probe_chromium
from .provider_cooldown import ProviderCooldown, RedisProviderCooldown
from .search_coordinator import KorailBrowserAutomation

# Preserve the operational logger namespace while the compatibility facade still owns HTTP.
logger = logging.getLogger("rail_waitlist.korail_browser_adapter_service")


class ReadinessGate:
    """Cache a successful probe while allowing bounded recovery after startup failure."""

    def __init__(
        self,
        probe: Callable[[], Awaitable[None]],
        *,
        retry_interval_seconds: float,
        probe_timeout_seconds: float,
    ) -> None:
        self._probe = probe
        self._retry_interval_seconds = retry_interval_seconds
        self._probe_timeout_seconds = probe_timeout_seconds
        self._lock = asyncio.Lock()
        self._last_attempt_at: float | None = None
        self.ready = False

    async def probe_if_due(self, *, force: bool = False) -> bool:
        if self.ready:
            return True
        async with self._lock:
            if self.ready:
                return True
            now = time.monotonic()
            if (
                not force
                and self._last_attempt_at is not None
                and now - self._last_attempt_at < self._retry_interval_seconds
            ):
                return False
            self._last_attempt_at = now
            try:
                await asyncio.wait_for(self._probe(), timeout=self._probe_timeout_seconds)
            except Exception:  # noqa: BLE001 -- optional browser backends expose unstable errors.
                logger.error("Chromium readiness probe failed; sidecar remains not ready")
                return False
            self.ready = True
            return True


class KorailBrowserEngine(StrEnum):
    PLAYWRIGHT_DIRECT_CDP = "playwright_direct_cdp"
    PYDOLL = "pydoll"


def browser_engine_setting() -> KorailBrowserEngine:
    raw_value = os.getenv("KORAIL_BROWSER_ENGINE", KorailBrowserEngine.PYDOLL.value)
    try:
        return KorailBrowserEngine(raw_value.strip().lower())
    except ValueError as error:
        allowed = ", ".join(engine.value for engine in KorailBrowserEngine)
        raise RuntimeError(f"KORAIL_BROWSER_ENGINE must be one of: {allowed}") from error


def boolean_setting(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise RuntimeError(f"{name} must be true or false")


def integer_setting(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as error:
        raise RuntimeError(f"{name} must be an integer") from error
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def float_setting(name: str, default: float, *, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as error:
        raise RuntimeError(f"{name} must be numeric") from error
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def build_browser_client(
    engine: KorailBrowserEngine,
    *,
    page_url: str,
    timeout_seconds: float,
    allow_fullstack_fixture: bool,
    provider_cooldown: ProviderCooldown | None = None,
) -> BrowserClient:
    gui_enabled = boolean_setting("KORAIL_BROWSER_GUI_ENABLED", False)
    if engine is KorailBrowserEngine.PLAYWRIGHT_DIRECT_CDP:
        if gui_enabled:
            raise RuntimeError("KORAIL browser GUI mode requires the pydoll engine")
        return PlaywrightKorailBrowserClient(
            page_url=page_url,
            timeout_seconds=timeout_seconds,
            allow_fullstack_fixture=allow_fullstack_fixture,
        )

    from ..korail_pydoll_browser import PydollKorailBrowserClient
    from .pydoll.chromium_lifecycle import (
        PydollBrowserProfileMode,
        browser_profile_mode_setting,
        dedicated_browser_profile_directory,
    )

    profile_mode = browser_profile_mode_setting()
    dedicated_profile = dedicated_browser_profile_directory(headless=not gui_enabled)

    return PydollKorailBrowserClient(
        provider_cooldown=provider_cooldown,
        notice_report_sink=notice_report_sink_for_client(),
        page_url=page_url,
        timeout_seconds=timeout_seconds,
        headless=not gui_enabled,
        auto_handle_dialogs=boolean_setting(
            "KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED",
            False,
        ),
        allow_fullstack_fixture=allow_fullstack_fixture,
        station_identity_resolver=(
            None
            if allow_fullstack_fixture
            else KorailStationIdentityResolver(
                url=os.getenv(
                    "KORAIL_STATION_DATA_URL",
                    "https://www.korail.com/public/st_info/station_data.json",
                )
            )
        ),
        # Up to two hours so the keepalive login cadence can follow KORAIL's
        # interval-based macro detection; the default stays at 30 minutes.
        session_reuse_ttl_seconds=integer_setting(
            "KORAIL_BROWSER_SESSION_REUSE_TTL_SECONDS", 1800, minimum=30, maximum=7200
        ),
        session_reuse_max_searches=integer_setting(
            "KORAIL_BROWSER_SESSION_REUSE_MAX_SEARCHES", 100, minimum=2, maximum=100
        ),
        # Off by default since 1.5.35: resending a captured lookup drew -8003 one second
        # after the browser lookup succeeded, and one refusal pauses every KORAIL query.
        http_replay_enabled=boolean_setting("KORAIL_BROWSER_HTTP_REPLAY_ENABLED", False),
        # Card t_3d9c9b56 (12-19): pace the non-browser replay shortcut so the
        # first business replay after a cold start and tight same-route bursts
        # stop drawing KORAIL access scores (forensics forms A/B). A paced call
        # defers to the user-equivalent browser flow instead of freezing the
        # account; 0 disables a guard.
        http_replay_first_replay_min_age_seconds=float(
            integer_setting(
                "KORAIL_BROWSER_REPLAY_FIRST_SEARCH_MIN_AGE_SECONDS", 30, minimum=0, maximum=600
            )
        ),
        http_replay_min_call_interval_seconds=float(
            integer_setting(
                "KORAIL_BROWSER_REPLAY_MIN_CALL_INTERVAL_SECONDS", 10, minimum=0, maximum=300
            )
        ),
        # Rebuilds login credential typing and the login click as human-paced raw
        # CDP Input events (per-character jitter, key hold, curved cursor path).
        # Only the exact value false restores the vendor humanize paths.
        humanized_login_input=boolean_setting("KORAIL_BROWSER_INPUT_HUMANIZED", True),
        # Card t_879c514e: restore the vendor-wrapping-free XHR transport before
        # the credential click. Attribution corrected by the t_b10d1ab6 teardown
        # of agent 1.9.1: the agent is fail-open (every send-wrapper branch
        # converges on one native send) and the -8003 verdict is issued
        # server-side, so the agent does not withhold the login POST; the
        # observed silent-vs-rejected split is an observation-layer artifact (the
        # observer drops XHR whose origin stack lacks an async parent). The
        # unwrap fails open and never changes the login verdict by itself.
        # Default off since card t_c20a47ed (2026-12-16): the wire-level fix was
        # proven in the harness but the production failure layer proved unrelated;
        # re-enable once server trust recovers (see docs/OPERATIONS.md).
        login_transport_unwrap=boolean_setting("KORAIL_LOGIN_UNWRAP_TRANSPORT", False),
        manual_session_only=(
            dedicated_profile is not None
            and profile_mode is PydollBrowserProfileMode.DEDICATED_MANUAL
        ),
        # A persistent automatic profile may restore the official session cookie after a
        # restart. Ask loginCheck before submitting credentials again; an ephemeral
        # profile starts without cookies, so the probe would only add a request.
        probe_restored_session=(
            dedicated_profile is not None
            and profile_mode is PydollBrowserProfileMode.DEDICATED_AUTO
        ),
    )


def readiness_probe_for_engine(
    engine: KorailBrowserEngine,
) -> Callable[[], Awaitable[None]]:
    if engine is KorailBrowserEngine.PLAYWRIGHT_DIRECT_CDP:
        return probe_chromium

    async def probe_selected_pydoll_mode() -> None:
        from .pydoll.chromium_lifecycle import probe_pydoll_chromium

        await probe_pydoll_chromium(
            headless=not boolean_setting("KORAIL_BROWSER_GUI_ENABLED", False)
        )

    return probe_selected_pydoll_mode


def build_automation(
    engine: KorailBrowserEngine | None = None,
    *,
    browser_client: BrowserClient | None = None,
    provider_cooldown: ProviderCooldown | None = None,
) -> KorailBrowserAutomation:
    selected_engine = engine or browser_engine_setting()
    page_url = os.getenv("KORAIL_BROWSER_PAGE_URL", OFFICIAL_KORAIL_SEARCH_URL)
    allow_fullstack_fixture = (
        os.getenv("ENVIRONMENT", "").strip().lower() == "test"
        and page_url == FULLSTACK_E2E_PAGE_URL
    )
    client = browser_client or build_browser_client(
        selected_engine,
        page_url=page_url,
        timeout_seconds=float_setting(
            "KORAIL_BROWSER_ACTION_TIMEOUT_SECONDS", 25, minimum=5, maximum=60
        ),
        allow_fullstack_fixture=allow_fullstack_fixture,
        provider_cooldown=provider_cooldown,
    )
    # Only the Pydoll client records unresolved popups; a later completed query retires them.
    notice_observations = (
        build_notice_observation_writer() if selected_engine is KorailBrowserEngine.PYDOLL else None
    )
    return KorailBrowserAutomation(
        client,
        provider_cooldown=provider_cooldown,
        on_query_succeeded=None if notice_observations is None else notice_observations.resolve,
        search_timeout_seconds=float_setting(
            "KORAIL_BROWSER_SEARCH_TIMEOUT_SECONDS", 590, minimum=30, maximum=590
        ),
        cache_ttl_seconds=integer_setting(
            "KORAIL_BROWSER_CACHE_TTL_SECONDS", 1, minimum=1, maximum=300
        ),
        rate_limit_cooldown_seconds=integer_setting(
            "SEAT_STATUS_RATE_LIMIT_COOLDOWN_SECONDS", 300, minimum=60, maximum=86400
        ),
        protection_cooldown_seconds=integer_setting(
            "SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS", 60, minimum=60, maximum=86400
        ),
        provider_unavailable_cooldown_seconds=integer_setting(
            "SEAT_STATUS_PROVIDER_UNAVAILABLE_COOLDOWN_SECONDS",
            300,
            minimum=60,
            maximum=86400,
        ),
    )


def build_notice_observation_writer() -> RedisNoticeObservationWriter | None:
    """Optional Redis sink for unresolved dialog shapes; unset env keeps diagnostics off.

    The browser client records failures and the search coordinator clears them after a
    completed query, so both must share one writer and its in-process record state.
    """

    url = os.getenv("KORAIL_NOTICE_OBSERVATION_REDIS_URL")
    if not url:
        return None
    return _notice_observation_writer_for_url(url)


@functools.cache
def _notice_observation_writer_for_url(url: str) -> RedisNoticeObservationWriter:
    from redis import Redis as SyncRedis

    try:
        redis = SyncRedis.from_url(
            url,
            socket_connect_timeout=3,
            socket_timeout=3,
            decode_responses=True,
        )
    except (ValueError, TypeError):
        raise RuntimeError("KORAIL notice observation Redis configuration is invalid") from None
    return RedisNoticeObservationWriter(redis)


def notice_report_sink_for_client() -> Callable[[UnrecognizedNoticeReport], None] | None:
    writer = build_notice_observation_writer()
    return None if writer is None else writer.record


def build_provider_cooldown() -> ProviderCooldown:
    """Production HTTP owns one persistent hold; absence never becomes a memory fallback."""
    url = os.getenv("KORAIL_PROVIDER_COOLDOWN_REDIS_URL")
    if not url:
        raise RuntimeError("KORAIL provider cooldown Redis configuration is required")
    try:
        redis = Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3)
    except (ValueError, TypeError):
        raise RuntimeError("KORAIL provider cooldown Redis configuration is invalid") from None
    return RedisProviderCooldown(
        redis,
        owns_client=True,
        protection_seconds=integer_setting(
            "SEAT_STATUS_PROTECTION_COOLDOWN_SECONDS", 60, minimum=60, maximum=86400
        ),
        # Minimum spacing for background (keepalive/startup) credential submissions after
        # any official login submission, kept in Redis so an adapter restart honours it.
        login_submission_min_interval_seconds=integer_setting(
            "KORAIL_LOGIN_SUBMISSION_MIN_INTERVAL_SECONDS", 1800, minimum=0, maximum=7200
        ),
    )
