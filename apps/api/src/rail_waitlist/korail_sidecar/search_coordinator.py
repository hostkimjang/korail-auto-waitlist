from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..maintenance.admission import create_admitted_task
from ..provider_call_context import (
    bind_provider_call_id,
    bind_request_id,
    current_request_id,
    new_log_id,
)
from .browser_contracts import (
    AdapterErrorReason,
    BrowserAdapterError,
    BrowserClient,
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    BrowserSourceUnavailable,
)
from .browser_service_availability import (
    BrowserProviderUnavailable,
    ProviderUnavailableTrigger,
)
from .provider_cooldown import ProviderCooldown, ProviderCooldownDeferred
from .search_progress import (
    IDLE_SEARCH_PROGRESS,
    OfficialQueueProgress,
    SearchProgress,
    bind_search_progress,
)

logger = logging.getLogger("rail_waitlist.korail_browser_automation")
SEARCH_CLEANUP_GRACE_SECONDS = 5.0


@dataclass(frozen=True)
class _CacheEntry:
    expires_at: float
    result: BrowserSeatSearchResult


@dataclass(frozen=True)
class _Cooldown:
    reason: AdapterErrorReason
    expires_at: float
    provider_unavailable_trigger: ProviderUnavailableTrigger | None = None


@dataclass
class _InflightSearch:
    task: asyncio.Task[BrowserSeatSearchResult]
    provider_call_id: str
    deadline: float
    waiters: dict[str, str] = field(default_factory=dict)
    query_started: bool = False
    progress: SearchProgress = field(default_factory=lambda: SearchProgress(state="searching"))
    official_queue_entered_at: float | None = None


class KorailBrowserAutomation:
    """Serialize browser work and collapse identical user-triggered searches."""

    async def search_progress(self, request: BrowserSeatSearchRequest) -> SearchProgress:
        """Read process-local progress without starting another provider request."""
        async with self._state_lock:
            inflight = self._inflight.get(request.cache_key())
            if inflight is None or inflight.task.done():
                return IDLE_SEARCH_PROGRESS
            if (
                inflight.progress.state == "official_queue"
                and inflight.official_queue_entered_at is not None
            ):
                return SearchProgress(
                    state="official_queue",
                    queue=OfficialQueueProgress(
                        elapsed_wait_seconds=max(
                            0, int(self._monotonic() - inflight.official_queue_entered_at)
                        )
                    ),
                )
            return inflight.progress

    def _observe_search_progress(self, inflight: _InflightSearch, progress: SearchProgress) -> None:
        if progress.state == "official_queue":
            if inflight.official_queue_entered_at is None:
                inflight.official_queue_entered_at = self._monotonic()
        else:
            inflight.official_queue_entered_at = None
        inflight.progress = progress

    def _notify_query_succeeded(self) -> None:
        if self._on_query_succeeded is None:
            return
        try:
            self._on_query_succeeded()
        except Exception:  # noqa: BLE001 -- follow-up bookkeeping never changes a search result.
            logger.warning(
                "KORAIL 조회 성공 뒤 후속 처리를 하지 못했습니다 event=query_success_hook_failed"
            )

    def __init__(
        self,
        client: BrowserClient,
        *,
        cache_ttl_seconds: int = 1,
        rate_limit_cooldown_seconds: int = 300,
        protection_cooldown_seconds: int = 60,
        provider_unavailable_cooldown_seconds: int = 300,
        search_timeout_seconds: float = 590,
        shutdown_drain_timeout_seconds: float = 70,
        shutdown_cancel_timeout_seconds: float = 10,
        monotonic: Callable[[], float] = time.monotonic,
        provider_cooldown: ProviderCooldown | None = None,
        on_query_succeeded: Callable[[], None] | None = None,
    ) -> None:
        self._client = client
        self._provider_cooldown = provider_cooldown
        # Runs after each completed official query, e.g. to retire a stale popup diagnostic.
        self._on_query_succeeded = on_query_succeeded
        self._cache_ttl_seconds = cache_ttl_seconds
        self._rate_limit_cooldown_seconds = rate_limit_cooldown_seconds
        self._protection_cooldown_seconds = protection_cooldown_seconds
        self._provider_unavailable_cooldown_seconds = provider_unavailable_cooldown_seconds
        if provider_cooldown is not None:
            # Protection and rate-limit holds follow their configured intervals; only the
            # outage hold keeps a floor because it also paces login failures.
            self._provider_unavailable_cooldown_seconds = max(
                300, provider_unavailable_cooldown_seconds
            )
        if search_timeout_seconds <= 0:
            raise ValueError("search_timeout_seconds must be positive")
        self._search_timeout_seconds = search_timeout_seconds
        self._shutdown_drain_timeout_seconds = shutdown_drain_timeout_seconds
        self._shutdown_cancel_timeout_seconds = shutdown_cancel_timeout_seconds
        self._monotonic = monotonic
        self._cache: dict[tuple[str, str, str, str, str, int], _CacheEntry] = {}
        self._inflight: dict[tuple[str, str, str, str, str, int], _InflightSearch] = {}
        self._state_lock = asyncio.Lock()
        self._browser_gate = asyncio.Semaphore(1)
        self._cooldown: _Cooldown | None = None
        self._failure_backoffs: dict[tuple[str, str, str, str, str, int], _Cooldown] = {}
        self._failure_counts: dict[tuple[str, str, str, str, str, int], int] = {}

    async def search(
        self,
        request: BrowserSeatSearchRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> BrowserSeatSearchResult:
        if request.passenger_count != 1:
            raise BrowserAdapterError("passenger_count_not_supported")
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise BrowserSourceUnavailable("caller_deadline")
        if self._provider_cooldown is not None:
            await self._provider_cooldown.check()
        key = request.cache_key()
        now = self._monotonic()
        request_id = current_request_id() or new_log_id()
        waiter_token = new_log_id()
        timeout = self._search_timeout_seconds
        if timeout_seconds is not None:
            timeout = min(timeout, timeout_seconds)
        caller_deadline = now + timeout
        async with self._state_lock:
            expired_backoff_keys = [
                failed_key
                for failed_key, backoff in self._failure_backoffs.items()
                if backoff.expires_at <= now
            ]
            for failed_key in expired_backoff_keys:
                self._failure_backoffs.pop(failed_key, None)
                self._failure_counts.pop(failed_key, None)
            if self._cooldown is not None:
                if self._cooldown.expires_at > now:
                    skipped_call_id = new_log_id()
                    logger.info(
                        "KORAIL 운영사 조회를 생략합니다 "
                        "event=provider_query_skipped reason=provider_cooldown "
                        "outcome=%s provider_call_id=%s remaining_seconds=%s",
                        self._cooldown.reason,
                        skipped_call_id,
                        max(0, round(self._cooldown.expires_at - now)),
                    )
                    if self._cooldown.reason == "provider_access_restricted":
                        raise BrowserProtectionDetected()
                    if self._cooldown.reason == "rate_limited":
                        raise BrowserRateLimited()
                    if self._cooldown.provider_unavailable_trigger is not None:
                        raise BrowserProviderUnavailable(
                            self._cooldown.provider_unavailable_trigger,
                            "provider_cooldown",
                            retry_after_seconds=max(
                                1,
                                round(self._cooldown.expires_at - now),
                            ),
                        )
                    raise BrowserAdapterError(self._cooldown.reason)
                self._cooldown = None
            cached = self._cache.get(key)
            if cached is not None and cached.expires_at > now:
                return cached.result
            failure_backoff = self._failure_backoffs.get(key)
            if failure_backoff is not None and failure_backoff.expires_at > now:
                skipped_call_id = new_log_id()
                logger.info(
                    "KORAIL 운영사 조회를 생략합니다 "
                    "event=provider_query_skipped reason=query_backoff "
                    "outcome=source_unavailable provider_call_id=%s remaining_seconds=%s",
                    skipped_call_id,
                    max(0, round(failure_backoff.expires_at - now)),
                )
                raise BrowserSourceUnavailable("query_backoff")
            inflight = self._inflight.get(key)
            if inflight is not None and inflight.task.done():
                self._inflight.pop(key, None)
                inflight = None
            if inflight is None:
                provider_call_id = new_log_id()
                cleanup_grace = min(SEARCH_CLEANUP_GRACE_SECONDS, timeout * 0.2)
                provider_deadline = caller_deadline - cleanup_grace
                inflight = _InflightSearch(
                    task=create_admitted_task(
                        self._load(key, request, provider_call_id, provider_deadline)
                    ),
                    provider_call_id=provider_call_id,
                    deadline=provider_deadline,
                )
                inflight.task.add_done_callback(self._consume_task_terminal)
                self._inflight[key] = inflight
                logger.info(
                    "KORAIL 운영사 호출을 생성합니다 "
                    "event=provider_call_created request_id=%s provider_call_id=%s",
                    request_id,
                    provider_call_id,
                )
            else:
                logger.info(
                    "KORAIL 운영사 단일 호출에 합류합니다 "
                    "event=provider_query_singleflight_join request_id=%s provider_call_id=%s",
                    request_id,
                    inflight.provider_call_id,
                )
            inflight.waiters[waiter_token] = request_id
        waiter_released = False
        try:
            remaining = caller_deadline - self._monotonic()
            if remaining <= 0:
                raise TimeoutError
            async with asyncio.timeout(remaining):
                return await asyncio.shield(inflight.task)
        except TimeoutError:
            logger.info(
                "KORAIL 운영사 조회 caller deadline이 끝났습니다 "
                "event=provider_query_waiter_deadline request_id=%s provider_call_id=%s",
                request_id,
                inflight.provider_call_id,
            )
            await self._release_waiter(key, inflight, waiter_token)
            waiter_released = True
            raise BrowserSourceUnavailable("caller_deadline") from None
        except asyncio.CancelledError:
            current_task = asyncio.current_task()
            if current_task is not None and current_task.cancelling():
                logger.info(
                    "KORAIL 운영사 조회 caller가 취소되었습니다 "
                    "event=provider_query_waiter_cancelled request_id=%s provider_call_id=%s "
                    "upstream_still_running=%s",
                    request_id,
                    inflight.provider_call_id,
                    str(not inflight.task.done()).lower(),
                )
                raise
            if inflight.query_started:
                raise
            await self._release_waiter(key, inflight, waiter_token)
            waiter_released = True
            remaining = caller_deadline - self._monotonic()
            if remaining <= 0:
                raise BrowserSourceUnavailable("caller_deadline") from None
            with bind_request_id(request_id):
                return await self.search(request, timeout_seconds=remaining)
        finally:
            if not waiter_released:
                await self._release_waiter(key, inflight, waiter_token)

    @staticmethod
    def _consume_task_terminal(task: asyncio.Task[BrowserSeatSearchResult]) -> None:
        if not task.cancelled():
            task.exception()

    async def _release_waiter(
        self,
        key: tuple[str, str, str, str, str, int],
        inflight: _InflightSearch,
        waiter_token: str,
    ) -> None:
        async with self._state_lock:
            inflight.waiters.pop(waiter_token, None)
            if (
                self._inflight.get(key) is inflight
                and not inflight.waiters
                and not inflight.query_started
                and not inflight.task.done()
                and not inflight.task.cancelling()
            ):
                inflight.task.cancel()

    async def drain_pending_calls(self) -> bool:
        """Wait for owned browser searches to finish before sidecar shutdown completes."""
        pending_cancellation: asyncio.CancelledError | None = None
        while True:
            async with self._state_lock:
                tasks = tuple(inflight.task for inflight in self._inflight.values())
            if not tasks:
                if pending_cancellation is not None:
                    raise pending_cancellation
                return True
            drain_task = asyncio.create_task(self._drain_task_snapshot(tasks))
            while not drain_task.done():
                try:
                    await asyncio.shield(drain_task)
                except asyncio.CancelledError as error:
                    # Never abandon a Chromium process owned by an in-flight search.
                    if pending_cancellation is None:
                        pending_cancellation = error
            completed = drain_task.result()
            if not completed:
                if pending_cancellation is not None:
                    raise pending_cancellation
                return False

    async def close(self) -> None:
        """Drain owned work and close an optional long-lived browser client."""
        drained = await self.drain_pending_calls()
        if not drained:
            logger.error("KORAIL browser client close skipped because owned search did not drain")
            return
        close_client = getattr(self._client, "close", None)
        if close_client is not None:
            await close_client()

    async def _drain_task_snapshot(
        self,
        tasks: tuple[asyncio.Task[BrowserSeatSearchResult], ...],
    ) -> bool:
        _, pending = await asyncio.wait(
            tasks,
            timeout=self._shutdown_drain_timeout_seconds,
        )
        if not pending:
            return True
        for task in pending:
            task.cancel()
        _, still_pending = await asyncio.wait(
            pending,
            timeout=self._shutdown_cancel_timeout_seconds,
        )
        if still_pending:
            logger.error(
                "KORAIL browser shutdown drain incomplete pending=%s",
                len(still_pending),
            )
            return False
        return True

    async def _load(
        self,
        key: tuple[str, str, str, str, str, int],
        request: BrowserSeatSearchRequest,
        provider_call_id: str,
        deadline: float,
    ) -> BrowserSeatSearchResult:
        current_task = asyncio.current_task()
        started_at = self._monotonic()
        query_started = False
        provider_unavailable_cooldown_opened = False
        provider_protection_hold_published = False
        try:
            with bind_provider_call_id(provider_call_id):
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise TimeoutError
                async with asyncio.timeout(remaining):
                    async with self._browser_gate:
                        if self._provider_cooldown is not None:
                            await self._provider_cooldown.check()
                        queued_cooldown = await self._active_provider_cooldown()
                        if queued_cooldown is not None:
                            now = self._monotonic()
                            logger.info(
                                "KORAIL 운영사 조회를 생략합니다 "
                                "event=provider_query_skipped "
                                "provider_call_id=%s reason=queued_provider_cooldown "
                                "outcome=%s remaining_seconds=%s",
                                provider_call_id,
                                (
                                    "provider_unavailable"
                                    if queued_cooldown.provider_unavailable_trigger is not None
                                    else queued_cooldown.reason
                                ),
                                max(0, round(queued_cooldown.expires_at - now)),
                            )
                            if queued_cooldown.provider_unavailable_trigger is not None:
                                raise BrowserProviderUnavailable(
                                    queued_cooldown.provider_unavailable_trigger,
                                    "provider_cooldown",
                                    retry_after_seconds=max(
                                        1,
                                        round(queued_cooldown.expires_at - now),
                                    ),
                                )
                            if queued_cooldown.reason == "provider_access_restricted":
                                raise BrowserProtectionDetected()
                            if queued_cooldown.reason == "rate_limited":
                                raise BrowserRateLimited()
                        if self._monotonic() >= deadline:
                            raise TimeoutError
                        async with self._state_lock:
                            inflight = self._inflight.get(key)
                            if inflight is None or not inflight.waiters:
                                raise asyncio.CancelledError
                            inflight.query_started = True
                            active_inflight = inflight
                        started_at = self._monotonic()
                        query_started = True
                        logger.info(
                            "KORAIL 운영사 조회를 시작합니다 "
                            "event=provider_query_started provider_call_id=%s",
                            provider_call_id,
                        )
                        try:
                            with bind_search_progress(
                                lambda progress: self._observe_search_progress(
                                    active_inflight, progress
                                )
                            ):
                                result = await self._client.search(request)
                            if self._monotonic() >= deadline:
                                raise TimeoutError
                        except BrowserProviderUnavailable as error:
                            # Publish the provider-wide hold before releasing the browser gate.
                            # Otherwise a different queued query can slip into Chromium between
                            # the first outage response and the outer exception handler.
                            await self._open_cooldown(
                                "source_unavailable",
                                self._provider_unavailable_cooldown_seconds,
                                provider_unavailable_trigger=error.trigger,
                            )
                            provider_unavailable_cooldown_opened = True
                            raise error.with_retry_after(
                                self._provider_unavailable_cooldown_seconds
                            ) from None
                        except (BrowserProtectionDetected, BrowserRateLimited) as error:
                            if self._provider_cooldown is not None:
                                await self._provider_cooldown.protection_detected(
                                    self._rate_limit_cooldown_seconds
                                    if isinstance(error, BrowserRateLimited)
                                    else self._protection_cooldown_seconds
                                )
                                # The outer handler still opens the process-local hold but
                                # must not publish the shared gate a second time for the
                                # same verdict (t_cedde08c double-escalation).
                                provider_protection_hold_published = True
                            raise
            async with self._state_lock:
                inflight = self._inflight.get(key)
                if self._monotonic() >= deadline or inflight is None or not inflight.waiters:
                    raise TimeoutError
                self._failure_counts.pop(key, None)
                self._failure_backoffs.pop(key, None)
                self._cache[key] = _CacheEntry(
                    expires_at=self._monotonic() + self._cache_ttl_seconds,
                    result=result,
                )
            logger.info(
                "KORAIL 운영사 조회를 마쳤습니다 "
                "event=provider_query_completed outcome=success "
                "train_count=%s provider_call_id=%s elapsed_ms=%s",
                len(result.trains),
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            self._notify_query_succeeded()
            return result
        except TimeoutError:
            if query_started:
                logger.info(
                    "KORAIL 운영사 조회 deadline이 끝났습니다 "
                    "event=provider_query_deadline outcome=deadline_exceeded "
                    "provider_call_id=%s query_started=true elapsed_ms=%s",
                    provider_call_id,
                    max(0, round((self._monotonic() - started_at) * 1000)),
                )
            else:
                logger.info(
                    "KORAIL 운영사 조회를 생략합니다 "
                    "event=provider_query_skipped reason=deadline_before_start "
                    "outcome=deadline_exceeded provider_call_id=%s",
                    provider_call_id,
                )
            raise BrowserSourceUnavailable("search_deadline") from None
        except asyncio.CancelledError:
            if query_started:
                logger.info(
                    "KORAIL 운영사 조회를 중단합니다 "
                    "event=provider_query_completed outcome=cancelled "
                    "provider_call_id=%s elapsed_ms=%s",
                    provider_call_id,
                    max(0, round((self._monotonic() - started_at) * 1000)),
                )
            else:
                logger.info(
                    "KORAIL 운영사 조회를 생략합니다 "
                    "event=provider_query_skipped reason=no_active_waiters "
                    "outcome=cancelled provider_call_id=%s",
                    provider_call_id,
                )
            raise
        except ProviderCooldownDeferred:
            # Admission deferral has no actual query failure or query-local backoff.
            raise
        except BrowserRateLimited:
            if not query_started:
                raise
            await self._open_cooldown(
                "rate_limited",
                self._rate_limit_cooldown_seconds,
                provider_hold_published=provider_protection_hold_published,
            )
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=rate_limited "
                "cooldown_seconds=%s provider_call_id=%s elapsed_ms=%s",
                self._rate_limit_cooldown_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            raise
        except BrowserProtectionDetected as error:
            if not query_started:
                raise
            await self._open_cooldown(
                "provider_access_restricted",
                self._protection_cooldown_seconds,
                provider_hold_published=provider_protection_hold_published,
            )
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=provider_access_restricted "
                "stage=%s trigger=%s "
                "cooldown_seconds=%s provider_call_id=%s elapsed_ms=%s",
                error.stage,
                error.trigger,
                self._protection_cooldown_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            raise
        except BrowserProviderUnavailable as error:
            if not query_started:
                raise
            if not provider_unavailable_cooldown_opened:
                await self._open_cooldown(
                    "source_unavailable",
                    self._provider_unavailable_cooldown_seconds,
                    provider_unavailable_trigger=error.trigger,
                )
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=provider_unavailable "
                "stage=%s trigger=%s cooldown_seconds=%s "
                "provider_call_id=%s elapsed_ms=%s",
                error.stage,
                error.trigger,
                self._provider_unavailable_cooldown_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            if error.retry_after_seconds is None:
                raise error.with_retry_after(self._provider_unavailable_cooldown_seconds) from None
            raise
        except BrowserSourceUnavailable as error:
            backoff_seconds = await self._open_failure_backoff(key)
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=source_unavailable "
                "stage=%s backoff_seconds=%s provider_call_id=%s elapsed_ms=%s",
                error.stage,
                backoff_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            raise
        except BrowserAdapterError as error:
            backoff_seconds = await self._open_failure_backoff(key)
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=%s "
                "backoff_seconds=%s provider_call_id=%s elapsed_ms=%s",
                error.reason,
                backoff_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
            )
            raise
        except Exception as error:
            backoff_seconds = await self._open_failure_backoff(key)
            logger.warning(
                "KORAIL 운영사 조회를 중단합니다 "
                "event=provider_query_completed outcome=source_unavailable "
                "stage=unexpected_backend_error "
                "backoff_seconds=%s provider_call_id=%s elapsed_ms=%s error_type=%s",
                backoff_seconds,
                provider_call_id,
                max(0, round((self._monotonic() - started_at) * 1000)),
                # Only the class name: exception text may carry provider content.
                type(error).__name__,
            )
            raise BrowserSourceUnavailable() from error
        finally:
            async with self._state_lock:
                inflight = self._inflight.get(key)
                if inflight is not None and inflight.task is current_task:
                    self._inflight.pop(key, None)

    async def _open_cooldown(
        self,
        reason: AdapterErrorReason,
        seconds: int,
        *,
        provider_unavailable_trigger: ProviderUnavailableTrigger | None = None,
        provider_hold_published: bool = False,
    ) -> None:
        # provider_hold_published marks a shared-gate publish the inner handler already
        # made for this same verdict; re-publishing would bump the protection ladder
        # again inside one provider call (t_cedde08c).
        if self._provider_cooldown is not None and not provider_hold_published:
            if provider_unavailable_trigger is not None:
                await self._provider_cooldown.query_failed(seconds)
            elif reason in {"provider_access_restricted", "rate_limited"}:
                await self._provider_cooldown.protection_detected(seconds)
        async with self._state_lock:
            candidate = _Cooldown(
                reason,
                self._monotonic() + seconds,
                provider_unavailable_trigger,
            )
            if self._cooldown is None or candidate.expires_at > self._cooldown.expires_at:
                self._cooldown = candidate

    async def _active_provider_cooldown(self) -> _Cooldown | None:
        async with self._state_lock:
            now = self._monotonic()
            if self._cooldown is None:
                return None
            if self._cooldown.expires_at <= now:
                self._cooldown = None
                return None
            return self._cooldown

    async def _open_failure_backoff(
        self,
        key: tuple[str, str, str, str, str, int],
    ) -> int:
        async with self._state_lock:
            failure_count = self._failure_counts.get(key, 0) + 1
            self._failure_counts[key] = failure_count
            seconds = min(30 * (1 << (failure_count - 1)), 300)
            # DOM/source failures can be specific to one exact query. Only explicit
            # rate-limit, access-restriction, and service-outage evidence is global.
            self._failure_backoffs[key] = _Cooldown(
                "source_unavailable",
                self._monotonic() + seconds,
            )
            return seconds
