"""Own bounded, read-only KORAIL HTTP replay leases.

The manager keeps captured provider material inside an HTTP client owned by the
sidecar process.  It knows neither browser lifecycle nor authenticated session
state; the Pydoll facade decides when a detached search session may be retired.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Protocol

from ..browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
)
from ..browser_protection import normalize_replay_protection_trigger
from ..browser_service_availability import BrowserProviderUnavailable
from ..http_replay import (
    HttpReplayInvalidCapture,
    HttpReplayInvalidResponse,
    HttpReplayLeaseInvalid,
    HttpReplayProtectionDetected,
    HttpReplayProviderUnavailable,
    HttpReplayRateLimited,
    HttpReplaySessionInvalid,
    HttpReplaySourceUnavailable,
    KorailHttpReplayPlan,
)

logger = logging.getLogger("rail_waitlist.korail_pydoll_http_replay")

DEFAULT_HTTP_REPLAY_ROUTE_CACHE_SIZE = 4
_DEFAULT_CAPTURE_SUSPENSION_THRESHOLD = 3
_DEFAULT_CAPTURE_SUSPENSION_SECONDS = 900.0
_RouteKey = tuple[str, str]
Cleanup = Callable[[Awaitable[object]], Awaitable[None]]


class KorailHttpReplayCaptureSession(Protocol):
    """The secret-free capture surface exposed by one read-only browser search."""

    async def begin_http_replay_capture(self) -> None: ...

    async def export_http_replay_plan(
        self,
        *,
        origin: str,
        destination: str,
        captured_date: date,
    ) -> KorailHttpReplayPlan: ...


class KorailHttpReplaySearchClient(Protocol):
    """One disposable HTTP replay client whose captured material never escapes."""

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult: ...

    async def close(self) -> None: ...


class KorailHttpReplayClientFactory(Protocol):
    def __call__(
        self,
        plan: KorailHttpReplayPlan,
        *,
        timeout_seconds: float,
        lease_is_current: Callable[[], bool],
    ) -> KorailHttpReplaySearchClient: ...


@dataclass
class _ActiveHttpReplayLease:
    client: KorailHttpReplaySearchClient
    lease_id: object
    origin: str
    destination: str
    created_at: float
    captured_request_count: int
    searches_started: int = 0
    # t_3d9c9b56(12-19): 비브라우저 리플레이 호출 페이싱 상태 — 첫 리플레이 연령과
    # 직전 호출 시각을 리스 단위로 앵커링한다(교차 제한 포렌식 형태 A/B 대응).
    replay_calls: int = 0
    last_call_at: float = 0.0


class PydollHttpReplayManager:
    """Cache detached read-only replay plans by exact route within bounded reuse limits."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        reuse_ttl_seconds: float,
        reuse_max_searches: int,
        route_cache_size: int = DEFAULT_HTTP_REPLAY_ROUTE_CACHE_SIZE,
        monotonic: Callable[[], float],
        client_factory: KorailHttpReplayClientFactory,
        cleanup: Cleanup,
        event_logger: logging.Logger | None = None,
        capture_suspension_threshold: int = _DEFAULT_CAPTURE_SUSPENSION_THRESHOLD,
        capture_suspension_seconds: float = _DEFAULT_CAPTURE_SUSPENSION_SECONDS,
        first_replay_min_age_seconds: float = 0.0,
        min_call_interval_seconds: float = 0.0,
        enabled: bool = True,
    ) -> None:
        if capture_suspension_threshold < 1:
            raise ValueError("capture_suspension_threshold must be at least 1")
        if capture_suspension_seconds < 0:
            raise ValueError("capture_suspension_seconds must be non-negative")
        if first_replay_min_age_seconds < 0:
            raise ValueError("first_replay_min_age_seconds must be non-negative")
        if min_call_interval_seconds < 0:
            raise ValueError("min_call_interval_seconds must be non-negative")
        self._enabled = enabled
        self._timeout_seconds = timeout_seconds
        self._reuse_ttl_seconds = reuse_ttl_seconds
        self._reuse_max_searches = reuse_max_searches
        self._route_cache_size = route_cache_size
        self._monotonic = monotonic
        self._client_factory = client_factory
        self._cleanup = cleanup
        self._logger = event_logger or logger
        self._active_leases: OrderedDict[_RouteKey, _ActiveHttpReplayLease] = OrderedDict()
        self._capture_suspension_threshold = capture_suspension_threshold
        self._capture_suspension_seconds = capture_suspension_seconds
        self._consecutive_replay_failures = 0
        self._capture_suspended_until: float | None = None
        # 기본값 0은 비활성(기존 계약 보존) — 운영 기본값(30/10초)은 사이드카 런타임의
        # 환경변수 배선이 주입한다(t_3d9c9b56, 12-19).
        self._first_replay_min_age_seconds = first_replay_min_age_seconds
        self._min_call_interval_seconds = min_call_interval_seconds

    @property
    def active_leases(self) -> Mapping[_RouteKey, object]:
        """Expose lease presence for compatibility inspection without mutation access."""

        return MappingProxyType(self._active_leases)

    @staticmethod
    def route_key(request: BrowserSeatSearchRequest) -> _RouteKey:
        return request.origin, request.destination

    async def try_search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult | None:
        route_key = self.route_key(request)
        lease = self._active_leases.get(route_key)
        if lease is None:
            return None
        now = self._monotonic()
        retirement_reason: str | None = None
        if now - lease.created_at >= self._reuse_ttl_seconds:
            retirement_reason = "ttl_expired"
        elif lease.searches_started >= self._reuse_max_searches:
            retirement_reason = "search_limit"
        if retirement_reason is not None:
            self._logger.info(
                "KORAIL HTTP replay event=lease_retired reason=%s recovery=cold_init",
                retirement_reason,
            )
            await self.discard(route_key)
            return None
        # t_3d9c9b56(12-19): 콜드 스타트 직후 첫 리플레이(형태 A)와 동일 경로의 좁은
        # 간격 연속 호출(형태 B)이 코레일 접근 스코어링에 걸리기 쉽다. 미달 시 리플레이
        # 호출을 보류하고 None을 반환해 호출자를 사용자 동급의 브라우저 흐름으로
        # 폴백시킨다 — 조회는 성공하고 계정은 동결되지 않는다(시간 단위 스로틀 금지).
        first_replay = lease.replay_calls == 0
        required_delay = (
            self._first_replay_min_age_seconds if first_replay else self._min_call_interval_seconds
        )
        anchor = lease.created_at if first_replay else lease.last_call_at
        if required_delay > 0 and now - anchor < required_delay:
            self._logger.info(
                "KORAIL HTTP replay event=replay_paced reason=%s fallback=browser wait_seconds=%g",
                "first_replay_too_early" if first_replay else "call_interval",
                required_delay - (now - anchor),
            )
            return None
        lease.replay_calls += 1
        lease.last_call_at = now
        self._active_leases.move_to_end(route_key)
        lease.searches_started += 1
        try:
            result = await lease.client.search(request)
            self._consecutive_replay_failures = 0
            self._logger.info(
                "KORAIL HTTP replay event=search_succeeded lease_search_index=%d",
                lease.searches_started,
            )
            return result
        except HttpReplayProtectionDetected as error:
            await self.discard(route_key)
            raise BrowserProtectionDetected(
                normalize_replay_protection_trigger(error.trigger), "http_replay"
            ) from None
        except HttpReplayRateLimited:
            await self.discard(route_key)
            raise BrowserRateLimited() from None
        except HttpReplayProviderUnavailable as error:
            await self.discard(route_key)
            raise BrowserProviderUnavailable(error.trigger, "http_replay") from None
        except HttpReplaySessionInvalid:
            self._logger.info(
                "KORAIL HTTP replay event=cold_reinit source=http_replay reason=session_invalid"
            )
            await self.discard(route_key)
            return None
        except (
            HttpReplayInvalidCapture,
            HttpReplayInvalidResponse,
            HttpReplayLeaseInvalid,
            HttpReplaySourceUnavailable,
        ) as error:
            # A lease can rot while the official source stays healthy: KORAIL binds the
            # captured business URL to the browser page that produced it. Retire the lease
            # and let the caller observe through a fresh browser search, so a dead replay
            # never turns a reachable source into a reported observation failure.
            self._logger.info(
                "KORAIL HTTP replay event=cold_reinit source=http_replay reason=%s stage=%s "
                "detail=%s",
                error.reason,
                getattr(error, "stage", "unspecified"),
                getattr(error, "detail", "unspecified"),
            )
            await self.discard(route_key)
            self._note_replay_failure()
            return None

    async def begin_capture(self, session: KorailHttpReplayCaptureSession) -> bool:
        if not self._reuse_enabled:
            return False
        if self._capture_suspended():
            return False
        begin = getattr(session, "begin_http_replay_capture", None)
        if begin is None:
            return False
        try:
            await begin()
        except asyncio.CancelledError:
            raise
        except HttpReplayInvalidCapture as error:
            self._logger.warning(
                "KORAIL HTTP replay event=capture_unavailable stage=capture_start "
                "reason=%s capture_stage=%s",
                error.reason,
                error.stage,
            )
            return False
        except HttpReplaySessionInvalid as error:
            self._logger.warning(
                "KORAIL HTTP replay event=capture_unavailable stage=capture_start reason=%s",
                error.reason,
            )
            return False
        except Exception:  # noqa: BLE001 -- optional Pydoll capture exceptions are unstable.
            self._logger.warning("KORAIL HTTP replay capture unavailable stage=capture_start")
            return False
        return True

    async def install_capture(
        self,
        *,
        session: KorailHttpReplayCaptureSession,
        request: BrowserSeatSearchRequest,
        created_at: float,
        searches_started: int,
    ) -> bool:
        export = getattr(session, "export_http_replay_plan", None)
        if export is None:
            return False
        try:
            plan = await export(
                origin=request.origin,
                destination=request.destination,
                captured_date=request.travel_date,
            )
        except asyncio.CancelledError:
            raise
        except HttpReplayInvalidCapture as error:
            self._logger.warning(
                "KORAIL HTTP replay event=capture_unavailable stage=capture_export "
                "reason=%s capture_stage=%s",
                error.reason,
                error.stage,
            )
            return False
        except HttpReplaySessionInvalid as error:
            self._logger.warning(
                "KORAIL HTTP replay event=capture_unavailable stage=capture_export reason=%s",
                error.reason,
            )
            return False
        except Exception:  # noqa: BLE001 -- optional Pydoll capture exceptions are unstable.
            self._logger.warning("KORAIL HTTP replay capture unavailable stage=capture_export")
            return False

        route_key = self.route_key(request)
        lease_id = object()

        def lease_is_current() -> bool:
            active = self._active_leases.get(route_key)
            return bool(
                active is not None
                and active.lease_id is lease_id
                and self._monotonic() - active.created_at < self._reuse_ttl_seconds
                and active.searches_started <= self._reuse_max_searches
            )

        try:
            client = self._client_factory(
                plan,
                timeout_seconds=self._timeout_seconds,
                lease_is_current=lease_is_current,
            )
        except Exception:  # noqa: BLE001 -- optional replay setup must not hide UI results.
            self._logger.warning("KORAIL HTTP replay capture unavailable stage=client_init")
            return False
        # t_353ee16f(12-21, t_1da64f8d 보고서 §4 제안 A): 리스 앵커 의미 수정 — 관측
        # 루프가 공식 조회를 반복할 때마다 리스를 새 앵커로 재설치하면 첫 리플레이
        # 연령 가드(운영 기본 30초)가 영구 미달되어 리플레이 패스치가 사멸하던 구조
        # 결함(24.4시간 성공 0건). 유효한 기존 리스(TTL·사용 잔여 모두 남은, 퇴역
        # 조건 미해당)가 있으면 재설치가 원 캡처 시각 앵커(created_at)와 페이싱
        # 상태·사용 회수를 보존한다 — 캡처 자료는 방금 끝난 공식 조회 것으로 갱신하
        # 고, TTL/연령/간격/한계 가드는 원 캡처 세대 기준으로 계속 평가한다.
        prior = self._active_leases.get(route_key)
        preserved: _ActiveHttpReplayLease | None = None
        if (
            prior is not None
            and self._monotonic() - prior.created_at < self._reuse_ttl_seconds
            and prior.searches_started < self._reuse_max_searches
        ):
            preserved = prior
        await self.discard(route_key)
        self._active_leases[route_key] = _ActiveHttpReplayLease(
            client=client,
            lease_id=lease_id,
            origin=request.origin,
            destination=request.destination,
            created_at=preserved.created_at if preserved is not None else created_at,
            captured_request_count=plan.captured_request_count,
            searches_started=(
                preserved.searches_started if preserved is not None else searches_started
            ),
            replay_calls=preserved.replay_calls if preserved is not None else 0,
            last_call_at=preserved.last_call_at if preserved is not None else created_at,
        )
        self._active_leases.move_to_end(route_key)
        if preserved is not None:
            self._logger.info(
                "KORAIL HTTP replay event=lease_anchor_preserved anchor_age_seconds=%g "
                "replay_calls=%d searches_started=%d",
                self._monotonic() - preserved.created_at,
                preserved.replay_calls,
                preserved.searches_started,
            )
        return True

    async def finalize_install(self, request: BrowserSeatSearchRequest) -> None:
        """Prune only after the facade has safely retired its detached browser session."""

        route_key = self.route_key(request)
        active = self._active_leases.get(route_key)
        if active is None:
            return
        while len(self._active_leases) > self._route_cache_size:
            oldest_route = next(iter(self._active_leases))
            self._logger.info("KORAIL HTTP replay event=lease_retired reason=route_cache_capacity")
            await self.discard(oldest_route)
        self._logger.info(
            "KORAIL HTTP replay event=lease_created captured_requests=%d "
            "ttl_seconds=%g max_searches=%d",
            active.captured_request_count,
            self._reuse_ttl_seconds,
            self._reuse_max_searches,
        )

    async def discard(self, route_key: _RouteKey | None = None) -> None:
        if route_key is not None:
            active = self._active_leases.pop(route_key, None)
            if active is not None:
                await self._cleanup(active.client.close())
            return

        active_leases = tuple(self._active_leases.values())
        self._active_leases.clear()
        if not active_leases:
            return

        async def close_all() -> None:
            results = await asyncio.gather(
                *(lease.client.close() for lease in active_leases),
                return_exceptions=True,
            )
            for result in results:
                if isinstance(result, BaseException):
                    raise result

        await self._cleanup(close_all())

    @property
    def _reuse_enabled(self) -> bool:
        return self._enabled and self._reuse_ttl_seconds > 0 and self._reuse_max_searches > 1

    def _note_replay_failure(self) -> None:
        """Stop re-capturing leases once replay is proven unusable for this deployment."""

        self._consecutive_replay_failures += 1
        if self._consecutive_replay_failures < self._capture_suspension_threshold:
            return
        self._consecutive_replay_failures = 0
        self._capture_suspended_until = self._monotonic() + self._capture_suspension_seconds
        self._logger.warning(
            "KORAIL HTTP replay event=capture_suspended reason=repeated_replay_failure "
            "threshold=%d seconds=%g",
            self._capture_suspension_threshold,
            self._capture_suspension_seconds,
        )

    def _capture_suspended(self) -> bool:
        deadline = self._capture_suspended_until
        if deadline is None:
            return False
        if self._monotonic() < deadline:
            return True
        self._capture_suspended_until = None
        self._logger.info("KORAIL HTTP replay event=capture_resumed")
        return False
