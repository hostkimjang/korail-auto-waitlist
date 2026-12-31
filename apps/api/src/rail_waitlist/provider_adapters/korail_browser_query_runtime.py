from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from ..korail_sidecar.browser_contracts import (
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    SearchKey,
)
from ..korail_sidecar.client import _AdapterFailure
from ..korail_sidecar.protection_backoff import (
    protection_backoff_seconds,
    protection_streak_ttl_seconds,
)
from ..korail_sidecar.provider_cooldown import ProviderCooldown, ProviderCooldownDeferred
from ..maintenance.admission import create_admitted_task
from ..provider_call_context import (
    bind_request_deadline_at,
    bind_request_id,
    current_request_deadline,
    current_request_id,
    new_log_id,
)
from ..seat_status_cooldown import (
    KORAIL_BROWSER_COOLDOWN_KEY,
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    CooldownStore,
    MemoryProtectionStreakStore,
    ProtectionStreakStore,
    QueryTimerStore,
)
from ..timetable_management.schemas import SeatAvailabilityNotObservedReason

QueryKey = SearchKey
QueryLoad = Callable[
    [QueryKey, BrowserSeatSearchRequest],
    Coroutine[Any, Any, BrowserSeatSearchResult],
]
ProviderSearch = Callable[[], Awaitable[BrowserSeatSearchResult]]
Monotonic = Callable[[], float]
CooldownStoreReader = Callable[[], CooldownStore]
SecondsReader = Callable[[], int]
CooldownObserver = Callable[[_AdapterFailure, QueryKey], Awaitable[None]]

SOURCE_FAILURE_COOLDOWN_MAX_SECONDS = 300
MAIN_QUERY_CLEANUP_GRACE_SECONDS = 1.0
logger = logging.getLogger("rail_waitlist.korail_browser_query_runtime")


@dataclass(frozen=True)
class _CacheEntry:
    expires_at: float
    result: BrowserSeatSearchResult


@dataclass(frozen=True)
class _QueryCooldown:
    expires_at: float
    reason: SeatAvailabilityNotObservedReason


@dataclass
class _InflightQuery:
    task: asyncio.Task[BrowserSeatSearchResult]
    shared_request_id: str
    deadline: float
    waiters: dict[str, str] = field(default_factory=dict)
    provider_started: bool = False


class _ProviderCooldown(RuntimeError):
    def __init__(self, reason: SeatAvailabilityNotObservedReason) -> None:
        self.reason = reason
        super().__init__(reason)


class KorailBrowserQueryRuntime:
    """Coordinate one API process's KORAIL browser queries and cooldown evidence."""

    def __init__(
        self,
        *,
        provider_cooldown: ProviderCooldown | None = None,
        protection_streak: ProtectionStreakStore | None = None,
    ) -> None:
        self._shared_provider_cooldown = provider_cooldown
        self._cache: dict[QueryKey, _CacheEntry] = {}
        self._inflight: dict[QueryKey, _InflightQuery] = {}
        self._state_lock = asyncio.Lock()
        self._provider_gate = asyncio.Semaphore(1)
        self._failure_count = 0
        # 조회 단계 보호(거부) 연속 관측 수 — 어댑터 코디네이터와 같은 램프
        # (t_935016a2). 공유 홀드(KORAIL_BROWSER_COOLDOWN_KEY)의 대기 길이를 넓히는
        # 데 쓰이며, 관측 루프의 조회 지연(observation_deferred_until)에 그대로 반영된다.
        # 카운터는 영속 스토어가 소유한다(t_a7df7e15): 워커는 셀러리 스윕마다 새
        # 런타임을 만들므로 프로세스 메모리 카운터면 매 스윕이 베이스 홀드로 리셋돼
        # 램프가 무효화된다. 기본값은 프로세스 로컬 스토어(테스트·단일 인스턴스 경로).
        self._protection_streak = protection_streak or MemoryProtectionStreakStore()
        self._query_failure_counts: dict[QueryKey, int] = {}
        self._query_cooldowns: dict[QueryKey, _QueryCooldown] = {}

    async def _check_shared_cooldown(self) -> None:
        if self._shared_provider_cooldown is None:
            return
        try:
            await self._shared_provider_cooldown.check("query")
        except ProviderCooldownDeferred as error:
            raise _ProviderCooldown(
                "provider_access_restricted"
                if error.reason == "provider_access_restricted"
                else "source_unavailable"
            ) from None

    async def prewarm_submission_hold(self, store: CooldownStore) -> int | None:
        """Return how long a new background login must wait for restricted seat queries.

        The login hold still stops the whole check. A seat hold does not: skipping the
        session check let a valid login look unverified and then expire unnoticed.
        """
        if self._shared_provider_cooldown is not None:
            await self._shared_provider_cooldown.check("login")
        hold = await store.get(KORAIL_BROWSER_COOLDOWN_KEY)
        if hold is None or hold.reason != "provider_access_restricted":
            return None
        # The login contract is bounded to one day. A longer seat hold is read again,
        # never cleared or shortened, on the next check.
        return max(1, min(hold.retry_after_seconds, 86_400))

    @staticmethod
    async def _check_seat_holds(store: CooldownStore) -> None:
        if await store.get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY) is not None:
            raise _ProviderCooldown("source_unavailable")
        hold = await store.get(KORAIL_BROWSER_COOLDOWN_KEY)
        if hold is not None and hold.reason == "provider_access_restricted":
            raise _ProviderCooldown(hold.reason)

    @property
    def query_cooldowns(self) -> dict[QueryKey, _QueryCooldown]:
        """Expose the legacy read seam without transferring state ownership."""

        return self._query_cooldowns

    async def search(
        self,
        request: BrowserSeatSearchRequest,
        *,
        load: QueryLoad,
        monotonic: Monotonic,
        cooldown_store: CooldownStoreReader,
        timeout_seconds: float,
    ) -> BrowserSeatSearchResult:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        await self._check_shared_cooldown()
        key = request.cache_key()
        now = monotonic()
        request_id = current_request_id() or new_log_id()
        waiter_token = new_log_id()
        inherited_deadline = current_request_deadline()
        caller_deadline = now + timeout_seconds
        if inherited_deadline is not None:
            caller_deadline = min(caller_deadline, inherited_deadline)
        async with self._state_lock:
            expired_query_keys = [
                query_key
                for query_key, cooldown in self._query_cooldowns.items()
                if cooldown.expires_at <= now
            ]
            for query_key in expired_query_keys:
                self._query_cooldowns.pop(query_key, None)
                self._query_failure_counts.pop(query_key, None)
            cached = self._cache.get(key)
            query_cooldown = self._query_cooldowns.get(key)
            # Only local answers bypass load's final admission. Avoid an extra
            # pair of Redis reads on the time budget of every fresh search.
            if (
                (cached is not None and cached.expires_at > now)
                or query_cooldown is not None
                or key in self._inflight
            ):
                await self._check_seat_holds(cooldown_store())
                await self._check_shared_cooldown()
            if cached is not None and cached.expires_at > now:
                return cached.result
            if query_cooldown is not None:
                raise _ProviderCooldown(query_cooldown.reason)
            inflight = self._inflight.get(key)
            if inflight is not None and inflight.task.done():
                self._inflight.pop(key, None)
                inflight = None
            if inflight is None:
                remaining_budget = max(0.0, caller_deadline - monotonic())
                cleanup_grace = min(
                    MAIN_QUERY_CLEANUP_GRACE_SECONDS,
                    remaining_budget * 0.2,
                )
                provider_deadline = caller_deadline - cleanup_grace
                with (
                    bind_request_id(request_id),
                    bind_request_deadline_at(provider_deadline) as deadline,
                ):
                    task = create_admitted_task(load(key, request))
                task.add_done_callback(self._consume_task_terminal)
                inflight = _InflightQuery(
                    task=task,
                    shared_request_id=request_id,
                    deadline=deadline,
                )
                self._inflight[key] = inflight
                logger.info(
                    "KORAIL main query task created event=main_query_created request_id=%s",
                    request_id,
                )
            else:
                logger.info(
                    "KORAIL main singleflight joined "
                    "event=main_query_singleflight_join request_id=%s shared_request_id=%s",
                    request_id,
                    inflight.shared_request_id,
                )
            inflight.waiters[waiter_token] = request_id
        waiter_released = False
        try:
            remaining = caller_deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            async with asyncio.timeout(remaining):
                return await asyncio.shield(inflight.task)
        except TimeoutError:
            logger.info(
                "KORAIL main query waiter deadline ended "
                "event=main_query_waiter_deadline request_id=%s shared_request_id=%s",
                request_id,
                inflight.shared_request_id,
            )
            await self._release_waiter(key, inflight, waiter_token)
            waiter_released = True
            raise _AdapterFailure("source_unavailable", deadline_exceeded=True) from None
        except asyncio.CancelledError:
            current_task = asyncio.current_task()
            if current_task is not None and current_task.cancelling():
                logger.info(
                    "KORAIL main query caller cancelled "
                    "event=main_query_waiter_cancelled request_id=%s shared_request_id=%s "
                    "upstream_still_running=%s",
                    request_id,
                    inflight.shared_request_id,
                    str(not inflight.task.done()).lower(),
                )
                raise
            if inflight.provider_started:
                raise
            await self._release_waiter(key, inflight, waiter_token)
            waiter_released = True
            remaining = caller_deadline - monotonic()
            if remaining <= 0:
                raise _AdapterFailure("source_unavailable", deadline_exceeded=True) from None
            with bind_request_id(request_id):
                return await self.search(
                    request,
                    load=load,
                    monotonic=monotonic,
                    cooldown_store=cooldown_store,
                    timeout_seconds=remaining,
                )
        finally:
            if not waiter_released:
                await self._release_waiter(key, inflight, waiter_token)

    @staticmethod
    def _consume_task_terminal(task: asyncio.Task[BrowserSeatSearchResult]) -> None:
        if not task.cancelled():
            task.exception()

    async def _release_waiter(
        self,
        key: QueryKey,
        inflight: _InflightQuery,
        waiter_token: str,
    ) -> None:
        async with self._state_lock:
            inflight.waiters.pop(waiter_token, None)
            if (
                self._inflight.get(key) is inflight
                and not inflight.waiters
                and not inflight.provider_started
                and not inflight.task.done()
                and not inflight.task.cancelling()
            ):
                inflight.task.cancel()

    async def load(
        self,
        key: QueryKey,
        request: BrowserSeatSearchRequest,
        *,
        provider_search: ProviderSearch,
        observe_cooldown: CooldownObserver,
        cooldown_store: CooldownStoreReader,
        monotonic: Monotonic,
        cache_ttl_seconds: SecondsReader,
    ) -> BrowserSeatSearchResult:
        current_task = asyncio.current_task()
        provider_started = False
        try:
            deadline = current_request_deadline()
            if deadline is None:
                raise RuntimeError("KORAIL query task is missing its request deadline")
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise _AdapterFailure("source_unavailable", deadline_exceeded=True)
            try:
                async with asyncio.timeout(remaining):
                    async with self._provider_gate:
                        await self._check_shared_cooldown()
                        # A different journey may have been denied while this one queued.
                        await self._check_seat_holds(cooldown_store())
                        if monotonic() >= deadline:
                            raise TimeoutError
                        async with self._state_lock:
                            inflight = self._inflight.get(key)
                            if inflight is None or not inflight.waiters:
                                raise asyncio.CancelledError
                            inflight.provider_started = True
                        provider_started = True
                        try:
                            result = await provider_search()
                            if monotonic() >= deadline:
                                raise TimeoutError
                        except _AdapterFailure as error:
                            # The transport task owns the verdict. Waiters can join, time
                            # out or disconnect without replaying or losing the rejection.
                            if error.provider_deferred:
                                raise _ProviderCooldown(error.reason) from None
                            if (
                                error.cooldown_scope == "provider"
                                or error.protection
                                or error.rate_limited
                            ):
                                await observe_cooldown(error, key)
                                raise _ProviderCooldown(error.reason) from None
                            raise
            except TimeoutError:
                logger.info(
                    "KORAIL main query deadline ended "
                    "event=main_query_deadline outcome=deadline_exceeded query_started=%s",
                    str(provider_started).lower(),
                )
                raise _AdapterFailure("source_unavailable", deadline_exceeded=True) from None
            if (
                result.origin != request.origin
                or result.destination != request.destination
                or result.travel_date != request.travel_date
                or result.passenger_count != request.passenger_count
            ):
                raise _AdapterFailure("source_unavailable")
            async with self._state_lock:
                inflight = self._inflight.get(key)
                if monotonic() >= deadline or inflight is None or not inflight.waiters:
                    logger.info(
                        "KORAIL main query deadline ended "
                        "event=main_query_deadline outcome=deadline_exceeded "
                        "query_started=%s",
                        str(provider_started).lower(),
                    )
                    raise _AdapterFailure(
                        "source_unavailable",
                        deadline_exceeded=True,
                    )
                self._failure_count = 0
                # 성공 관측 = 램프 리셋(t_935016a2): 어댑터 코디네이터와 동일한
                # 규칙 — 다음 거부는 base부터 다시 시작해 복구 경로를 살린다.
                # 영속 카운터(t_a7df7e15)는 다른 스윕·프로세스의 적산까지 지운다.
                await self._protection_streak.reset()
                self._query_failure_counts.pop(key, None)
                self._query_cooldowns.pop(key, None)
                self._cache[key] = _CacheEntry(
                    expires_at=monotonic() + cache_ttl_seconds(),
                    result=result,
                )
            return result
        finally:
            async with self._state_lock:
                inflight = self._inflight.get(key)
                if inflight is not None and inflight.task is current_task:
                    self._inflight.pop(key, None)

    async def open_cooldown(
        self,
        error: _AdapterFailure,
        key: QueryKey,
        *,
        monotonic: Monotonic,
        cooldown_store: CooldownStoreReader,
        rate_limit_seconds: SecondsReader,
        protection_seconds: SecondsReader,
    ) -> None:
        if error.deadline_exceeded or error.provider_deferred:
            return
        if error.cooldown_scope == "provider":
            duration = error.retry_after_seconds or SOURCE_FAILURE_COOLDOWN_MAX_SECONDS
            await cooldown_store().set(
                KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
                "source_unavailable",
                duration,
            )
            return
        if error.protection:
            # 연속 거부 램프(t_935016a2): 어댑터 코디네이터와 같은 사다리로 공유
            # 홀드를 점진 확장한다. 성공 관측은 load의 성공 블록에서 카운터를 리셋한다.
            # 카운터 출처는 영속 스토어(t_a7df7e15) — 스윕·프로세스 경계를 넘어 적산되고,
            # 거부마다 TTL 창이 갱신되어 조용한 기간이 지나면 베이스 램프부터 다시 시작한다.
            self._failure_count += 1
            base_seconds = protection_seconds()
            async with self._state_lock:
                count = await self._protection_streak.bump(
                    ttl_seconds=protection_streak_ttl_seconds(base_seconds),
                )
                duration = protection_backoff_seconds(base_seconds, count)
                logger.info(
                    "KORAIL 좌석 조회 보호 대기 event=seat_query_protection "
                    "consecutive_rejections=%d base_seconds=%d cooldown_seconds=%d",
                    count,
                    base_seconds,
                    duration,
                )
        elif error.rate_limited:
            self._failure_count += 1
            duration = rate_limit_seconds()
        else:
            # Ordinary source failures are query-local. Protection/rate-limit evidence
            # and explicit service-outage pages use separate shared provider holds.
            async with self._state_lock:
                failures = self._query_failure_counts.get(key, 0) + 1
                self._query_failure_counts[key] = failures
                duration = min(
                    30 * (2 ** (failures - 1)),
                    SOURCE_FAILURE_COOLDOWN_MAX_SECONDS,
                )
                self._query_cooldowns[key] = _QueryCooldown(
                    expires_at=monotonic() + duration,
                    reason=error.reason,
                )
            return
        store = cooldown_store()
        if (
            error.protection
            and not error.rate_limited
            and error.retry_after_seconds is None
            and error.app_timer_deadline_ms is not None
            and isinstance(store, QueryTimerStore)
        ):
            await store.publish_query_timer(duration, error.app_timer_deadline_ms)
        else:
            await store.set(KORAIL_BROWSER_COOLDOWN_KEY, error.reason, duration)

    async def drain_pending_calls(self) -> None:
        """Drain shielded searches before the owning transport is closed."""

        while True:
            async with self._state_lock:
                tasks = tuple(inflight.task for inflight in self._inflight.values())
            if not tasks:
                return
            await asyncio.gather(*tasks, return_exceptions=True)

    async def observation_deferred_until(
        self,
        *,
        cooldown_store: CooldownStoreReader,
    ) -> datetime | None:
        shared_retry = 0
        if self._shared_provider_cooldown is not None:
            try:
                await self._shared_provider_cooldown.check("query")
            except ProviderCooldownDeferred as error:
                shared_retry = error.retry_after_seconds
        outage, cooldown = await asyncio.gather(
            cooldown_store().get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY),
            cooldown_store().get(KORAIL_BROWSER_COOLDOWN_KEY),
        )
        candidates = [outage]
        if cooldown is not None and cooldown.reason == "provider_access_restricted":
            candidates.append(cooldown)
        active = max(
            (candidate for candidate in candidates if candidate is not None),
            key=lambda candidate: candidate.retry_after_seconds,
            default=None,
        )
        retry = max(shared_retry, active.retry_after_seconds if active is not None else 0)
        if not retry:
            return None
        return datetime.now(UTC) + timedelta(seconds=retry)
