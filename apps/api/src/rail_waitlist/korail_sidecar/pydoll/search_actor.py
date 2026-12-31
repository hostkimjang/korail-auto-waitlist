"""Run bounded, read-only KORAIL Pydoll searches outside the authenticated actor."""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from datetime import time as clock_time
from typing import Protocol

from ...provider_adapters.korail_search_bootstrap import (
    KorailStationIdentityResolver,
    KorailStationIdentityUnavailable,
)
from ...provider_registry.korail_search_url_policy import build_korail_general_search_url
from ..browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    BrowserSourceUnavailable,
    BrowserTrainSnapshot,
)
from ..browser_service_availability import BrowserProviderUnavailable
from ..http_replay import KorailHttpReplayPlan
from ..provider_cooldown import ProviderCooldown, ProviderCooldownDeferred
from ..search_result_policy import (
    parse_expected_delay_minutes,
    parse_official_train_type,
    parse_unambiguous_adult_fare,
    service_datetimes,
    status_from_seat_box,
)
from .http_replay import (
    KorailHttpReplayClientFactory,
    PydollHttpReplayManager,
)
from .page_contracts import (
    KORAIL_ROUTE_HEADING,
    PydollPageSnapshot,
    normalize_korail_station,
    normalize_korail_train_number,
)

__all__ = (
    "KORAIL_ROUTE_HEADING",
    "UTC",
    "Awaitable",
    "BrowserProtectionDetected",
    "BrowserRateLimited",
    "BrowserSeatSearchRequest",
    "BrowserSeatSearchResult",
    "BrowserSourceUnavailable",
    "BrowserTrainSnapshot",
    "Callable",
    "Cleanup",
    "KorailHttpReplayClientFactory",
    "KorailHttpReplayPlan",
    "KorailPydollReadOnlySearchSession",
    "KorailPydollReadOnlySearchSessionContext",
    "KorailPydollReadOnlySearchSessionFactory",
    "KorailStationIdentityResolver",
    "KorailStationIdentityUnavailable",
    "Mapping",
    "Protocol",
    "PydollHttpReplayManager",
    "PydollPageSnapshot",
    "PydollReadOnlySearchActor",
    "ResponseSafetyGuard",
    "annotations",
    "asyncio",
    "build_korail_general_search_url",
    "clock_time",
    "dataclass",
    "date",
    "datetime",
    "logging",
    "normalize_korail_station",
    "normalize_korail_train_number",
    "parse_expected_delay_minutes",
    "parse_official_train_type",
    "parse_unambiguous_adult_fare",
    "service_datetimes",
    "status_from_seat_box",
    "sys",
)

_MAX_MORE_RESULT_ACTIONS = 19
ResponseSafetyGuard = Callable[[PydollPageSnapshot, str], None]
Cleanup = Callable[[Awaitable[object]], Awaitable[None]]


class KorailPydollReadOnlySearchSession(Protocol):
    """Only the browser actions permitted to a timetable/seat observation search."""

    async def open(self) -> PydollPageSnapshot: ...

    async def navigate(self, url: str) -> PydollPageSnapshot: ...

    async def navigate_fresh(self, url: str) -> PydollPageSnapshot: ...

    async def choose_station(self, kind: str, station: str) -> None: ...

    async def choose_schedule(self, travel_date: date, departure_hour: int) -> None: ...

    async def current_station(self, kind: str) -> str: ...

    async def current_schedule(self) -> tuple[date, int]: ...

    async def current_passenger(self) -> str: ...

    def reset_search_state(self) -> None: ...

    async def begin_http_replay_capture(self) -> None: ...

    async def export_http_replay_plan(
        self,
        *,
        origin: str,
        destination: str,
        captured_date: date,
    ) -> KorailHttpReplayPlan: ...

    async def submit_once(self) -> None: ...

    async def wait_for_result(self) -> PydollPageSnapshot: ...

    async def expand_results(
        self,
        snapshot: PydollPageSnapshot,
        max_actions: int,
        *,
        complete: Callable[[PydollPageSnapshot], bool] | None = None,
    ) -> PydollPageSnapshot: ...

    # Evidence-only DynaPath capture (same closed shapes as the login path).
    # The production session wires both to the real CDP seams, and every session
    # fake must provide inert versions because the actor always calls them.
    def dynapath_asset_window(self) -> AbstractAsyncContextManager[object]: ...

    async def capture_dynapath_install(self, *, include_env: bool) -> None: ...


class KorailPydollReadOnlySearchSessionContext(Protocol):
    async def __aenter__(self) -> KorailPydollReadOnlySearchSession: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: object,
    ) -> bool | None: ...


KorailPydollReadOnlySearchSessionFactory = Callable[
    [str, int, bool], KorailPydollReadOnlySearchSessionContext
]


@dataclass
class _ActiveReadOnlySearchSession:
    context: KorailPydollReadOnlySearchSessionContext
    session: KorailPydollReadOnlySearchSession
    created_at: float
    last_used_at: float
    searches_started: int = 0


@dataclass(frozen=True)
class _ReadOnlySearchSessionLease:
    context: KorailPydollReadOnlySearchSessionContext
    session: KorailPydollReadOnlySearchSession
    created_at: float
    searches_started: int
    persistent: bool
    reused: bool


class PydollReadOnlySearchActor:
    """Own the UI/direct-navigation search lifecycle and its detached replay handoff."""

    def __init__(
        self,
        *,
        page_url: str,
        timeout_ms: int,
        headless: bool,
        session_factory: KorailPydollReadOnlySearchSessionFactory,
        session_reuse_ttl_seconds: float,
        session_reuse_max_searches: int,
        station_identity_resolver: KorailStationIdentityResolver | None,
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        cleanup: Cleanup,
        response_safety_guard: ResponseSafetyGuard,
        http_replay_client_factory: KorailHttpReplayClientFactory,
        http_replay_route_cache_size: int,
        http_replay_first_replay_min_age_seconds: float = 0.0,
        http_replay_min_call_interval_seconds: float = 0.0,
        http_replay_enabled: bool = True,
        event_logger: logging.Logger,
        provider_cooldown: ProviderCooldown | None = None,
    ) -> None:
        self._page_url = page_url
        self._timeout_ms = timeout_ms
        self._headless = headless
        self._session_factory = session_factory
        self._session_reuse_ttl_seconds = session_reuse_ttl_seconds
        self._session_reuse_max_searches = session_reuse_max_searches
        self._station_identity_resolver = station_identity_resolver
        self._monotonic = monotonic
        self._sleep = sleep
        self._cleanup = cleanup
        self._response_safety_guard = response_safety_guard
        self._event_logger = event_logger
        self._provider_cooldown = provider_cooldown
        # Direct-navigation lookups skip the search form entirely. A protection
        # verdict on that path may mean the entry itself is scored, so after the
        # first one this actor falls back to the UI form path (which the login
        # actor already uses) instead of re-entering the same scored entry.
        self._direct_navigation_protected = False
        # A replay lease reuses a captured request's headers, body values and
        # cookies verbatim. If a replay of a route is scored, that route's
        # capture is unusable, so the actor stops replaying that route and
        # falls back to the browser flow for it. Other routes keep their own
        # leases (per-route retirement is the manager's contract).
        self._replay_protected_routes: set[tuple[str, str]] = set()
        self._search_lock = asyncio.Lock()
        self._active_session: _ActiveReadOnlySearchSession | None = None
        self._http_replay_manager = PydollHttpReplayManager(
            timeout_seconds=max(1, timeout_ms / 1000),
            reuse_ttl_seconds=session_reuse_ttl_seconds,
            reuse_max_searches=session_reuse_max_searches,
            route_cache_size=http_replay_route_cache_size,
            monotonic=monotonic,
            client_factory=http_replay_client_factory,
            cleanup=cleanup,
            event_logger=event_logger,
            # t_3d9c9b56(12-19): 비브라우저 리플레이 페이싱 가드 — 콜드 스타트 직후
            # 첫 리플레이 지연과 동일 경로 최소 간격(운영 기본값은 런타임이 주입).
            first_replay_min_age_seconds=http_replay_first_replay_min_age_seconds,
            min_call_interval_seconds=http_replay_min_call_interval_seconds,
            enabled=http_replay_enabled,
        )

    @property
    def active_session(self) -> object | None:
        """Expose only presence for facade compatibility inspection."""

        return self._active_session

    @property
    def active_http_replays(self) -> Mapping[tuple[str, str], object]:
        return self._http_replay_manager.active_leases

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        if request.passenger_count != 1:
            raise BrowserSourceUnavailable("passenger_count_not_supported")
        await self.check_admission()
        async with self._search_lock:
            await self.check_admission()
            replayed = None
            # A bounded observation never consumes or installs a full-day plan.
            if (
                not request.watch_targets
                and (request.origin, request.destination) not in self._replay_protected_routes
            ):
                try:
                    replayed = await self._http_replay_manager.try_search(request)
                except BrowserProviderUnavailable as error:
                    await self.observe_provider_unavailable(error)
                    raise
                except (BrowserProtectionDetected, BrowserRateLimited):
                    # 조회 단계 제한은 공유 로그인 홀드로 승격하지 않는다(12-19 정책
                    # 개정). 쿨다운·재시도 페이싱은 코디네이터의 프로세스 로컬 게이트가
                    # 전담하고, 공유 에스컬레이션은 로그인 경로만 사용한다.
                    self._replay_protected_routes.add((request.origin, request.destination))
                    raise
            if replayed is not None:
                return replayed
            direct_url = None
            if not self._direct_navigation_protected:
                direct_url = await self.direct_search_url(
                    request.origin,
                    request.destination,
                    request.travel_date,
                    request.departure_from,
                )
            cold_recovery_used = False
            while True:
                await self.check_admission()
                stage = "browser_launch"
                lease: _ReadOnlySearchSessionLease | None = None
                try:
                    lease = await self._acquire_session()
                    session = lease.session
                    if lease.reused:
                        # A reused page still carries the previous lookup's submit latch,
                        # and `begin_http_replay_capture` refuses to capture a page that
                        # already performed its lookup. Without this the replay fast path
                        # is never reinstalled once a session survives one search, so every
                        # observation falls back to a full browser query.
                        session.reset_search_state()
                    if direct_url is None:
                        stage = "load_page"
                        async with session.dynapath_asset_window():
                            self._response_safety_guard(await session.open(), stage)
                        stage = "choose_origin"
                        await session.choose_station("departure", request.origin)
                        stage = "choose_destination"
                        await session.choose_station("arrival", request.destination)
                        stage = "choose_departure"
                        await session.choose_schedule(
                            request.travel_date,
                            request.departure_from.hour,
                        )
                        stage = "pre_submit_identity_check"
                        await self._assert_identity(session, request, stage)
                        capture_started = not request.watch_targets and (
                            await self._http_replay_manager.begin_capture(session)
                        )
                        stage = "submit_search"
                        await self.check_admission()
                        await session.capture_dynapath_install(include_env=True)
                        await session.submit_once()
                    else:
                        # Navigation itself starts the one official business lookup.
                        # Capture first, and never retry through the UI after this point.
                        capture_started = not request.watch_targets and (
                            await self._http_replay_manager.begin_capture(session)
                        )
                        stage = "direct_navigation"
                        await self.check_admission()
                        # navigate_fresh opens the dyna asset journal itself, after
                        # any fresh-tab replacement, so the listener binds to the
                        # tab that actually navigates.
                        self._response_safety_guard(await session.navigate_fresh(direct_url), stage)
                        await session.capture_dynapath_install(include_env=False)
                        # The lookup already started during navigation, but the
                        # marker may still be rendering. Give the first poll a
                        # chance to see it instead of returning a stale snapshot.
                        await self._sleep(0.5)
                    stage = "wait_result"
                    snapshot = await session.wait_for_result()
                    self._response_safety_guard(snapshot, stage)
                    stage = "expand_results"
                    if request.watch_targets:
                        snapshot = await session.expand_results(
                            snapshot,
                            _MAX_MORE_RESULT_ACTIONS,
                            complete=lambda page: self._watch_targets_complete(page, request),
                        )
                    else:
                        snapshot = await session.expand_results(snapshot, _MAX_MORE_RESULT_ACTIONS)
                    self._response_safety_guard(snapshot, stage)
                    stage = "result_identity_check"
                    await self._assert_result_identity(session, request)
                    stage = "read_result"
                    result = self.read_result(snapshot, request).model_copy(
                        update={"official_search_url": direct_url}
                    )
                    if capture_started:
                        installed = await self._http_replay_manager.install_capture(
                            session=session,
                            request=request,
                            # Age the plan from its capture. Watch queries keep one
                            # browser open for minutes, and that age let a replay run
                            # right after the lookup it copied.
                            created_at=self._monotonic(),
                            searches_started=lease.searches_started,
                        )
                        if installed and lease.persistent:
                            try:
                                await self._discard_active_session()
                            except BaseException:
                                await self._http_replay_manager.discard(
                                    self._http_replay_manager.route_key(request)
                                )
                                raise
                        if installed:
                            await self._http_replay_manager.finalize_install(request)
                    return result
                except asyncio.CancelledError:
                    self._event_logger.warning(
                        "KORAIL Pydoll event=search_cancelled stage=%s", stage
                    )
                    if lease is not None and lease.persistent:
                        await self._discard_active_session()
                    raise
                except (BrowserProtectionDetected, BrowserRateLimited):
                    # 조회 단계 제한은 공유 로그인 홀드로 승격하지 않는다(12-19 정책
                    # 개정): 세션 정리와 재발생만 유지하고 쿨다운은 코디네이터가 담당한다.
                    if stage in {"direct_navigation", "wait_result"}:
                        self._direct_navigation_protected = True
                    if lease is not None and lease.persistent:
                        await self._discard_active_session()
                    raise
                except BrowserProviderUnavailable as error:
                    await self.observe_provider_unavailable(error)
                    if lease is not None and lease.persistent:
                        await self._discard_active_session()
                    raise
                except BrowserSourceUnavailable as error:
                    should_reinitialize = (
                        not cold_recovery_used
                        and lease is not None
                        and lease.reused
                        and stage
                        in {
                            "load_page",
                            "choose_origin",
                            "choose_destination",
                            "choose_departure",
                            "pre_submit_identity_check",
                        }
                    )
                    if lease is not None and lease.persistent:
                        await self._discard_active_session()
                    if should_reinitialize:
                        self._event_logger.info(
                            "KORAIL Pydoll event=cold_reinit source=browser "
                            "reason=warm_pre_submit_state stage=%s",
                            stage,
                        )
                        cold_recovery_used = True
                        continue
                    if error.stage == "unspecified":
                        raise BrowserSourceUnavailable(stage) from error
                    raise
                except ProviderCooldownDeferred:
                    raise
                except Exception as error:
                    if lease is not None and lease.persistent:
                        await self._discard_active_session()
                    raise BrowserSourceUnavailable(stage) from error
                finally:
                    if lease is not None and not lease.persistent:
                        await lease.context.__aexit__(*sys.exc_info())

    async def close(self) -> None:
        async with self._search_lock:
            await self._http_replay_manager.discard()
            await self._discard_active_session()

    async def direct_search_url(
        self,
        origin: str,
        destination: str,
        travel_date: date,
        departure_time: clock_time,
    ) -> str | None:
        await self.check_admission()
        resolver = self._station_identity_resolver
        if resolver is None:
            return None
        try:
            origin_identity, destination_identity = await resolver.resolve_pair(origin, destination)
        except BrowserProviderUnavailable as error:
            await self.observe_provider_unavailable(error)
            raise
        except KorailStationIdentityUnavailable:
            return None
        return build_korail_general_search_url(
            origin=origin_identity,
            destination=destination_identity,
            travel_date=travel_date,
            departure_time=departure_time,
        )

    async def observe_provider_unavailable(self, error: BrowserSourceUnavailable) -> None:
        """Record explicit provider outages in the actor's shared cooldown owner."""
        if isinstance(error, BrowserProviderUnavailable) and self._provider_cooldown is not None:
            await self._provider_cooldown.query_failed(flow="query")

    async def observe_provider_protection(self) -> None:
        if self._provider_cooldown is not None:
            await self._provider_cooldown.protection_detected(flow="query")

    async def check_admission(self) -> None:
        if self._provider_cooldown is not None:
            await self._provider_cooldown.check("query")

    async def _acquire_session(self) -> _ReadOnlySearchSessionLease:
        if not self._session_reuse_enabled:
            created_at = self._monotonic()
            context = self._session_factory(self._page_url, self._timeout_ms, self._headless)
            session = await context.__aenter__()
            return _ReadOnlySearchSessionLease(
                context=context,
                session=session,
                created_at=created_at,
                searches_started=1,
                persistent=False,
                reused=False,
            )

        now = self._monotonic()
        active = self._active_session
        if active is not None and (
            now - active.last_used_at >= self._session_reuse_ttl_seconds
            or active.searches_started >= self._session_reuse_max_searches
        ):
            await self._discard_active_session()
            active = None
        reused = active is not None
        if active is None:
            context = self._session_factory(self._page_url, self._timeout_ms, self._headless)
            session = await context.__aenter__()
            active = _ActiveReadOnlySearchSession(
                context=context,
                session=session,
                created_at=now,
                last_used_at=now,
            )
            self._active_session = active
        active.searches_started += 1
        active.last_used_at = now
        return _ReadOnlySearchSessionLease(
            context=active.context,
            session=active.session,
            created_at=active.created_at,
            searches_started=active.searches_started,
            persistent=True,
            reused=reused,
        )

    async def _discard_active_session(self) -> None:
        active = self._active_session
        self._active_session = None
        if active is not None:
            await self._cleanup(active.context.__aexit__(*sys.exc_info()))

    @property
    def _session_reuse_enabled(self) -> bool:
        return self._session_reuse_ttl_seconds > 0 and self._session_reuse_max_searches > 1

    async def _assert_identity(
        self,
        session: KorailPydollReadOnlySearchSession,
        request: BrowserSeatSearchRequest,
        stage: str,
    ) -> None:
        origin = normalize_korail_station(await session.current_station("departure"))
        destination = normalize_korail_station(await session.current_station("arrival"))
        selected_date, selected_hour = await session.current_schedule()
        passenger = " ".join((await session.current_passenger()).split())
        origin_matches = origin == request.origin
        destination_matches = destination == request.destination
        departure_date_matches = selected_date == request.travel_date
        departure_hour_matches = selected_hour == request.departure_from.hour
        passenger_matches = passenger == "총 1명"
        if not all(
            (
                origin_matches,
                destination_matches,
                departure_date_matches,
                departure_hour_matches,
                passenger_matches,
            )
        ):
            self._event_logger.warning(
                "KORAIL Pydoll identity mismatch stage=%s origin=%s destination=%s "
                "date=%s hour=%s passenger=%s",
                stage,
                origin_matches,
                destination_matches,
                departure_date_matches,
                departure_hour_matches,
                passenger_matches,
            )
            raise BrowserSourceUnavailable(stage)

    async def _assert_result_identity(
        self,
        session: KorailPydollReadOnlySearchSession,
        request: BrowserSeatSearchRequest,
    ) -> None:
        selected_date, selected_hour = await session.current_schedule()
        passenger = " ".join((await session.current_passenger()).split())
        if (
            selected_date != request.travel_date
            or selected_hour != request.departure_from.hour
            or passenger != "총 1명"
        ):
            self._event_logger.warning(
                "KORAIL Pydoll result identity mismatch date=%s hour=%s passenger=%s",
                selected_date == request.travel_date,
                selected_hour == request.departure_from.hour,
                passenger == "총 1명",
            )
            raise BrowserSourceUnavailable("result_identity_check")

    @classmethod
    def _watch_targets_complete(
        cls,
        snapshot: PydollPageSnapshot,
        request: BrowserSeatSearchRequest,
    ) -> bool:
        # Reuse the exact same route, train, departure and seat checks as the final read.
        return len(cls._read_trains(snapshot, request)) == len(request.watch_targets)

    @staticmethod
    def _read_trains(
        snapshot: PydollPageSnapshot,
        request: BrowserSeatSearchRequest,
    ) -> list[BrowserTrainSnapshot]:
        trains: list[BrowserTrainSnapshot] = []
        targets = set(request.watch_targets)
        matched: dict[tuple[str, clock_time], BrowserTrainSnapshot] = {}
        for row in snapshot.rows:
            train_type = parse_official_train_type(row.kind_text)
            if train_type is None:
                # Adjacent flag and .num nodes may read as "KTX026". Split only
                # an independently observed numeric suffix, never an arbitrary label.
                number = row.train_number.strip()
                label = row.kind_text.strip()
                if number.isascii() and number.isdigit() and label.endswith(number):
                    prefix = label.removesuffix(number).rstrip()
                    if prefix and not prefix[-1].isdigit():
                        train_type = parse_official_train_type(prefix)
            if train_type is None:
                continue
            route = KORAIL_ROUTE_HEADING.match(" ".join(row.route_text.split()))
            if route is None:
                raise BrowserSourceUnavailable("read_result")
            if (
                normalize_korail_station(route.group("origin")) != request.origin
                or normalize_korail_station(route.group("destination")) != request.destination
            ):
                raise BrowserSourceUnavailable("read_result")
            # 구 형식의 시각은 도착역 뒤 (출발 ~ 도착) 한 쌍에, 신 형식은 각 역에 첨부되어 있다.
            departure_time = clock_time.fromisoformat(
                route.group("origin_time") or route.group("first_time")
            )
            if not request.departure_from <= departure_time <= request.departure_to:
                continue
            try:
                train_number = normalize_korail_train_number(row.train_number)
            except ValueError as error:
                raise BrowserSourceUnavailable("read_result") from error
            identity = train_number, departure_time
            if targets and identity not in targets:
                continue
            arrival_time = clock_time.fromisoformat(
                route.group("second_time") or route.group("first_time")
            )
            if len(row.seats) != 2:
                raise BrowserSourceUnavailable("read_result")
            standard = status_from_seat_box(row.seats[0].text, set(row.seats[0].classes))
            first = status_from_seat_box(row.seats[1].text, set(row.seats[1].classes))
            if standard is None or first is None:
                raise BrowserSourceUnavailable("read_result")
            departure_at, arrival_at = service_datetimes(
                request.travel_date,
                departure_time,
                arrival_time,
            )
            train = BrowserTrainSnapshot(
                train_number=train_number,
                train_type=train_type,
                departure_at=departure_at,
                arrival_at=arrival_at,
                adult_fare=parse_unambiguous_adult_fare(row.seats[0].text),
                standard=standard,
                first=first,
                expected_delay_minutes=parse_expected_delay_minutes(row.full_text),
            )
            if targets:
                previous = matched.get(identity)
                if previous is not None:
                    # The same row can reappear with an updated delay annotation.
                    if (
                        previous.arrival_at != train.arrival_at
                        or previous.train_type != train.train_type
                        or previous.standard != train.standard
                        or previous.first != train.first
                    ):
                        raise BrowserSourceUnavailable("read_result")
                    if previous.expected_delay_minutes is not None and (
                        train.expected_delay_minutes is None
                    ):
                        continue
                matched[identity] = train
            else:
                trains.append(train)
        return list(matched.values()) if targets else trains

    @classmethod
    def read_result(
        cls,
        snapshot: PydollPageSnapshot,
        request: BrowserSeatSearchRequest,
    ) -> BrowserSeatSearchResult:
        trains = cls._read_trains(snapshot, request)
        if not trains:
            raise BrowserSourceUnavailable("read_result")
        return BrowserSeatSearchResult(
            origin=request.origin,
            destination=request.destination,
            travel_date=request.travel_date,
            passenger_count=1,
            observed_at=datetime.now(UTC),
            trains=trains,
        )
