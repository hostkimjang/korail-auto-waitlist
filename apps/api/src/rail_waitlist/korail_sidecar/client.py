from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx2
from pydantic import ValidationError

from ..provider_call_context import (
    REQUEST_ID_HEADER,
    REQUEST_TIMEOUT_MS_HEADER,
    current_request_id,
    new_log_id,
    remaining_request_timeout_ms,
)
from ..reservations.contracts import ReservationProgressStage
from ..timetable_management.schemas import SeatAvailabilityNotObservedReason
from .browser_contracts import BrowserSeatSearchRequest, BrowserSeatSearchResult
from .contracts import (
    KorailLoginVerifyRequest,
    KorailLoginVerifyResult,
    KorailReservationConfirmationRequest,
    KorailReservationConfirmationResult,
    KorailReserveOnceRequest,
    KorailReserveOnceResult,
    KorailReserveProgressFrame,
    KorailReserveResultFrame,
    KorailSessionStateResult,
    ProviderCooldownReasonValue,
)
from .provider_cooldown import ProviderCooldown as ProviderCooldown
from .provider_cooldown import ProviderCooldownDeferred as ProviderCooldownDeferred
from .search_progress import IDLE_SEARCH_PROGRESS as IDLE_SEARCH_PROGRESS
from .search_progress import SearchProgress as SearchProgress

ReservationProgressCallback = Callable[[ReservationProgressStage], Awaitable[None]]
FailureCooldownScope = Literal["query", "provider"]
SIDECAR_COMPLETION_MARGIN_MS = 1_000
_LOGGER = logging.getLogger(__name__)


class BrowserAdapterTransport(Protocol):
    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult: ...

    async def search_progress(self, request: BrowserSeatSearchRequest) -> SearchProgress: ...

    async def reserve(self, request: KorailReserveOnceRequest) -> KorailReserveOnceResult: ...

    async def reserve_with_progress(
        self,
        request: KorailReserveOnceRequest,
        on_progress: ReservationProgressCallback,
    ) -> KorailReserveOnceResult: ...

    async def verify_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult: ...

    async def prewarm_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult: ...

    async def session_state(self) -> KorailSessionStateResult: ...

    async def confirm_reservation(
        self,
        request: KorailReservationConfirmationRequest,
    ) -> KorailReservationConfirmationResult: ...

    async def close(self) -> None: ...


class _AdapterFailure(RuntimeError):
    def __init__(
        self,
        reason: SeatAvailabilityNotObservedReason,
        *,
        rate_limited: bool = False,
        protection: bool = False,
        cooldown_scope: FailureCooldownScope = "query",
        retry_after_seconds: int | None = None,
        reservation_command_uncertain: bool = False,
        progress_stages: tuple[ReservationProgressStage, ...] = (),
        deadline_exceeded: bool = False,
        provider_deferred: bool = False,
        app_timer_deadline_ms: int | None = None,
    ) -> None:
        self.reason = reason
        self.rate_limited = rate_limited
        self.protection = protection
        self.cooldown_scope = cooldown_scope
        self.retry_after_seconds = retry_after_seconds
        self.reservation_command_uncertain = reservation_command_uncertain
        self.progress_stages = progress_stages
        self.deadline_exceeded = deadline_exceeded
        self.provider_deferred = provider_deferred
        self.app_timer_deadline_ms = app_timer_deadline_ms
        super().__init__(reason)


class HttpBrowserAdapterTransport:
    @staticmethod
    def _app_timer_deadline(response: httpx2.Response) -> int | None:
        """Only a first-party, untimed query rejection can identify an app timer."""
        if response.status_code != 423 or "retry-after" in response.headers:
            return None
        try:
            body = response.json()
        except ValueError:
            return None
        detail = body.get("detail") if isinstance(body, dict) else None
        if not isinstance(detail, dict):
            return None
        deadline = detail.get("app_timer_deadline_ms")
        if type(deadline) is not int or not 0 < deadline < 10**14:
            return None
        expected = {"reason": "provider_access_restricted", "app_timer_deadline_ms": deadline}
        if body != {"detail": expected}:
            return None
        return deadline

    @staticmethod
    def _deferred_response(response: httpx2.Response) -> ProviderCooldownDeferred | None:
        if response.status_code != 503:
            return None
        retry = response.headers.get("retry-after")
        if (
            not isinstance(retry, str)
            or len(retry) > 5
            or not retry.isascii()
            or not retry.isdigit()
            or not 1 <= int(retry) <= 86400
        ):
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        reasons: tuple[ProviderCooldownReasonValue, ...] = (
            "provider_unavailable",
            "provider_access_restricted",
            "cooldown_store_unavailable",
        )
        for reason in reasons:
            if payload == {"detail": {"failure_kind": "provider_cooldown", "reason": reason}}:
                return ProviderCooldownDeferred(reason, int(retry))
        return None

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        token: str | None,
        *,
        allow_fullstack_test_url: bool = False,
    ) -> None:
        parsed = urlsplit(base_url)
        is_production_sidecar = (
            parsed.scheme == "http"
            and parsed.hostname == "korail-browser-adapter"
            and parsed.port == 8001
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        )
        is_fullstack_test_fixture = (
            allow_fullstack_test_url
            and parsed.scheme == "http"
            and parsed.hostname == "e2e-fake-upstream"
            and parsed.port == 8001
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        )
        if not (is_production_sidecar or is_fullstack_test_fixture):
            raise ValueError("browser adapter URL must be the exact internal sidecar origin")
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx2.Timeout(timeout_seconds),
            follow_redirects=False,
            trust_env=False,
            headers=headers,
        )

    @staticmethod
    def _begin_correlated_request(operation: str) -> str:
        request_id = current_request_id() or new_log_id()
        _LOGGER.info(
            "Provider sidecar request started event=provider_sidecar_request_started "
            "provider=KORAIL operation=%s request_id=%s",
            operation,
            request_id,
        )
        return request_id

    @staticmethod
    def _log_correlated_failure(
        operation: str,
        request_id: str,
        outcome: str,
        *,
        status_code: int | None = None,
    ) -> None:
        if status_code is None:
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=%s request_id=%s outcome=%s",
                operation,
                request_id,
                outcome,
            )
            return
        _LOGGER.warning(
            "Provider sidecar request failed event=provider_sidecar_request_failed "
            "provider=KORAIL operation=%s request_id=%s outcome=%s status_code=%s",
            operation,
            request_id,
            outcome,
            status_code,
        )

    @staticmethod
    def _log_correlated_http_failure(
        operation: str,
        request_id: str,
        status_code: int,
    ) -> None:
        if status_code == 429:
            outcome = "rate_limited"
        elif status_code in {403, 423}:
            outcome = "provider_blocked"
        else:
            outcome = "http_status"
        HttpBrowserAdapterTransport._log_correlated_failure(
            operation,
            request_id,
            outcome,
            status_code=status_code,
        )

    @staticmethod
    def _log_correlated_completion(
        operation: str,
        request_id: str,
        terminal_outcome: str,
        *,
        diagnostic_code: str | None = None,
    ) -> None:
        if diagnostic_code is not None:
            _LOGGER.info(
                "Provider sidecar request completed event=provider_sidecar_request_completed "
                "provider=KORAIL operation=%s request_id=%s outcome=completed "
                "terminal_outcome=%s diagnostic_code=%s phase=completed",
                operation,
                request_id,
                terminal_outcome,
                diagnostic_code,
            )
            return
        _LOGGER.info(
            "Provider sidecar request completed event=provider_sidecar_request_completed "
            "provider=KORAIL operation=%s request_id=%s outcome=completed "
            "terminal_outcome=%s",
            operation,
            request_id,
            terminal_outcome,
        )

    async def search_progress(self, request: BrowserSeatSearchRequest) -> SearchProgress:
        try:
            response = await self._client.post(
                "/v1/search-progress",
                json=request.model_dump(mode="json"),
                timeout=5.0,
            )
            if response.status_code != 200:
                return IDLE_SEARCH_PROGRESS
            payload: object = response.json()
            return SearchProgress.model_validate(payload)
        except (httpx2.HTTPError, ValueError):
            pass
        return IDLE_SEARCH_PROGRESS

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        request_id = current_request_id() or new_log_id()
        _LOGGER.info(
            "Provider sidecar request started event=provider_sidecar_request_started "
            "provider=KORAIL operation=seat_snapshot "
            "request_id=%s",
            request_id,
        )
        remaining_timeout_ms = remaining_request_timeout_ms()
        if (
            remaining_timeout_ms is not None
            and remaining_timeout_ms <= SIDECAR_COMPLETION_MARGIN_MS
        ):
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=seat_snapshot "
                "request_id=%s outcome=timeout",
                request_id,
            )
            raise _AdapterFailure("source_unavailable", deadline_exceeded=True)
        headers = {REQUEST_ID_HEADER: request_id}
        if remaining_timeout_ms is not None:
            headers[REQUEST_TIMEOUT_MS_HEADER] = str(
                min(remaining_timeout_ms - SIDECAR_COMPLETION_MARGIN_MS, 590_000)
            )
        try:
            response = await self._client.post(
                "/v1/seat-snapshot",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
        except httpx2.TimeoutException as error:
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=seat_snapshot "
                "request_id=%s outcome=timeout",
                request_id,
            )
            raise _AdapterFailure("source_unavailable", deadline_exceeded=True) from error
        except httpx2.TransportError as error:
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=seat_snapshot "
                "request_id=%s outcome=transport_error",
                request_id,
            )
            raise _AdapterFailure("source_unavailable") from error
        if response.status_code != 200:
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=seat_snapshot "
                "request_id=%s outcome=http_status status_code=%s",
                request_id,
                response.status_code,
            )
        if response.status_code == 504:
            raise _AdapterFailure("source_unavailable", deadline_exceeded=True)
        deferred = self._deferred_response(response)
        if deferred is not None:
            raise _AdapterFailure(
                "provider_access_restricted"
                if deferred.reason == "provider_access_restricted"
                else "source_unavailable",
                cooldown_scope="provider",
                retry_after_seconds=deferred.retry_after_seconds,
                provider_deferred=True,
            )
        if response.status_code == 429:
            raise _AdapterFailure("provider_access_restricted", rate_limited=True)
        if response.status_code in {403, 423}:
            raise _AdapterFailure(
                "provider_access_restricted",
                protection=True,
                app_timer_deadline_ms=self._app_timer_deadline(response),
            )
        provider_retry_after: int | None = None
        raw_retry_after = (
            response.headers.get("retry-after") if response.status_code == 503 else None
        )
        if raw_retry_after is not None and raw_retry_after.isascii() and raw_retry_after.isdigit():
            candidate = int(raw_retry_after)
            if 1 <= candidate <= 86400:
                try:
                    provider_payload = response.json()
                except ValueError:
                    provider_payload = None
                if provider_payload == {"detail": {"reason": "source_unavailable"}}:
                    provider_retry_after = candidate
        if provider_retry_after is not None:
            raise _AdapterFailure(
                "source_unavailable",
                cooldown_scope="provider",
                retry_after_seconds=provider_retry_after,
            )
        if response.status_code != 200:
            raise _AdapterFailure("source_unavailable")
        try:
            result = BrowserSeatSearchResult.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            _LOGGER.warning(
                "Provider sidecar request failed event=provider_sidecar_request_failed "
                "provider=KORAIL operation=seat_snapshot "
                "request_id=%s outcome=validation_error",
                request_id,
            )
            raise _AdapterFailure("source_unavailable") from error
        _LOGGER.info(
            "Provider sidecar request completed event=provider_sidecar_request_completed "
            "provider=KORAIL operation=seat_snapshot "
            "request_id=%s outcome=success",
            request_id,
        )
        return result

    async def reserve(self, request: KorailReserveOnceRequest) -> KorailReserveOnceResult:
        operation = "reserve_once"
        request_id = self._begin_correlated_request(operation)
        payload = request.model_dump(mode="json", exclude={"credential"})
        payload["credential"] = {
            "login_method": request.credential.login_method,
            "login_id": request.credential.login_id.get_secret_value(),
            "password": request.credential.password.get_secret_value(),
            "version": request.credential.version,
        }
        try:
            response = await self._client.post(
                "/v1/reserve-once",
                json=payload,
                headers={REQUEST_ID_HEADER: request_id},
            )
        except httpx2.TimeoutException as error:
            self._log_correlated_failure(operation, request_id, "timeout")
            raise _AdapterFailure("source_unavailable") from error
        except httpx2.TransportError as error:
            self._log_correlated_failure(operation, request_id, "transport_error")
            raise _AdapterFailure("source_unavailable") from error
        if response.status_code != 200:
            self._log_correlated_http_failure(operation, request_id, response.status_code)
        if response.status_code == 429:
            raise _AdapterFailure("provider_access_restricted", rate_limited=True)
        if response.status_code in {403, 423}:
            raise _AdapterFailure("provider_access_restricted", protection=True)
        if response.status_code != 200:
            raise _AdapterFailure("source_unavailable")
        try:
            result = KorailReserveOnceResult.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            self._log_correlated_failure(operation, request_id, "validation_error")
            raise _AdapterFailure("source_unavailable") from error
        self._log_correlated_completion(operation, request_id, result.outcome)
        return result

    async def reserve_with_progress(
        self,
        request: KorailReserveOnceRequest,
        on_progress: ReservationProgressCallback,
    ) -> KorailReserveOnceResult:
        operation = "reserve_once_stream"
        request_id = self._begin_correlated_request(operation)
        payload = request.model_dump(mode="json", exclude={"credential"})
        payload["credential"] = {
            "login_method": request.credential.login_method,
            "login_id": request.credential.login_id.get_secret_value(),
            "password": request.credential.password.get_secret_value(),
            "version": request.credential.version,
        }
        expected_stages = (
            "authenticated_session_ready",
            "target_rechecked",
            "seat_selected",
            "reservation_requested",
        )
        progress: list[ReservationProgressStage] = []
        terminal: KorailReserveOnceResult | None = None
        try:
            async with self._client.stream(
                "POST",
                "/v1/reserve-once/stream",
                json=payload,
                headers={REQUEST_ID_HEADER: request_id},
            ) as response:
                if response.status_code != 200:
                    self._log_correlated_http_failure(operation, request_id, response.status_code)
                if response.status_code == 429:
                    raise _AdapterFailure("provider_access_restricted", rate_limited=True)
                if response.status_code in {403, 423}:
                    raise _AdapterFailure("provider_access_restricted", protection=True)
                if response.status_code != 200:
                    raise _AdapterFailure(
                        "source_unavailable",
                        reservation_command_uncertain=500 <= response.status_code < 600,
                        progress_stages=tuple(progress),
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    if terminal is not None:
                        raise ValueError("frame received after terminal result")
                    raw = json.loads(line)
                    if not isinstance(raw, dict):
                        raise TypeError("stream frame must be an object")
                    if raw.get("type") == "progress":
                        frame = KorailReserveProgressFrame.model_validate(raw)
                        if len(progress) >= len(expected_stages):
                            raise ValueError("too many reservation progress frames")
                        if frame.stage != expected_stages[len(progress)]:
                            raise ValueError("reservation progress frames are out of order")
                        stage = ReservationProgressStage(
                            stage=frame.stage,
                            occurred_at=frame.occurred_at,
                        )
                        if progress and stage.occurred_at < progress[-1].occurred_at:
                            raise ValueError("reservation progress times are out of order")
                        progress.append(stage)
                        await on_progress(stage)
                    elif raw.get("type") == "result":
                        terminal = KorailReserveResultFrame.model_validate(raw).result
                    else:
                        raise ValueError("unknown reservation stream frame")
        except _AdapterFailure:
            raise
        except httpx2.TimeoutException as error:
            self._log_correlated_failure(operation, request_id, "timeout")
            raise _AdapterFailure(
                "source_unavailable",
                reservation_command_uncertain=True,
                progress_stages=tuple(progress),
            ) from error
        except httpx2.TransportError as error:
            self._log_correlated_failure(operation, request_id, "transport_error")
            raise _AdapterFailure(
                "source_unavailable",
                reservation_command_uncertain=True,
                progress_stages=tuple(progress),
            ) from error
        except (json.JSONDecodeError, TypeError, ValueError, ValidationError) as error:
            self._log_correlated_failure(operation, request_id, "validation_error")
            raise _AdapterFailure(
                "source_unavailable",
                reservation_command_uncertain=True,
                progress_stages=tuple(progress),
            ) from error
        if terminal is None:
            self._log_correlated_failure(operation, request_id, "missing_terminal")
            raise _AdapterFailure(
                "source_unavailable",
                reservation_command_uncertain=True,
                progress_stages=tuple(progress),
            )
        evidence = (
            terminal.session_ready_at,
            terminal.target_rechecked_at,
            terminal.seat_selected_at,
            terminal.reservation_requested_at,
        )
        expected_progress = [
            (stage, occurred_at)
            for stage, occurred_at in zip(expected_stages, evidence, strict=True)
            if occurred_at is not None
        ]
        actual_progress = [(item.stage, item.occurred_at) for item in progress]
        if actual_progress != expected_progress:
            self._log_correlated_failure(operation, request_id, "validation_error")
            raise _AdapterFailure(
                "source_unavailable",
                reservation_command_uncertain=True,
                progress_stages=tuple(progress),
            )
        self._log_correlated_completion(operation, request_id, terminal.outcome)
        return terminal

    async def verify_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult:
        return await self._login_request("/v1/verify-login", request)

    async def prewarm_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult:
        return await self._login_request("/v1/prewarm-login", request)

    async def _login_request(
        self,
        path: str,
        request: KorailLoginVerifyRequest,
    ) -> KorailLoginVerifyResult:
        # Card t_6af54778 (P2-2): this call once left zero start/end records —
        # the observation gap that cost hours to reconstruct during the t_a2165599
        # investigation while the API container runs without access logs. Same
        # passive correlation contract as confirm_reservation below: one started
        # line, one completed/failed line, and the request id riding the header
        # so adapter-side logs can be joined by the same id later. The credential
        # values stay inside the POST body and never enter these lines.
        operation = "prewarm_login" if path == "/v1/prewarm-login" else "verify_login"
        request_id = self._begin_correlated_request(operation)
        payload: dict[str, object] = {
            "credential": {
                "login_method": request.credential.login_method,
                "login_id": request.credential.login_id.get_secret_value(),
                "password": request.credential.password.get_secret_value(),
                "version": request.credential.version,
            }
        }
        if request.submission_hold_seconds is not None:
            payload["submission_hold_seconds"] = request.submission_hold_seconds
        try:
            response = await self._client.post(
                path, json=payload, headers={REQUEST_ID_HEADER: request_id}
            )
        except httpx2.TimeoutException as error:
            self._log_correlated_failure(operation, request_id, "timeout")
            raise _AdapterFailure("source_unavailable") from error
        except httpx2.TransportError as error:
            self._log_correlated_failure(operation, request_id, "transport_error")
            raise _AdapterFailure("source_unavailable") from error
        if response.status_code != 200:
            self._log_correlated_http_failure(operation, request_id, response.status_code)
        if response.status_code == 429:
            raise _AdapterFailure("provider_access_restricted", rate_limited=True)
        if response.status_code in {403, 423}:
            raise _AdapterFailure("provider_access_restricted", protection=True)
        if response.status_code != 200:
            raise _AdapterFailure("source_unavailable")
        try:
            result = KorailLoginVerifyResult.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            self._log_correlated_failure(operation, request_id, "validation_error")
            raise _AdapterFailure("source_unavailable") from error
        self._log_correlated_completion(operation, request_id, result.outcome)
        return result

    async def session_state(self) -> KorailSessionStateResult:
        try:
            response = await self._client.get("/v1/session-state")
        except (httpx2.TimeoutException, httpx2.TransportError) as error:
            raise _AdapterFailure("source_unavailable") from error
        if response.status_code != 200:
            raise _AdapterFailure("source_unavailable")
        try:
            return KorailSessionStateResult.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            raise _AdapterFailure("source_unavailable") from error

    async def confirm_reservation(
        self,
        request: KorailReservationConfirmationRequest,
    ) -> KorailReservationConfirmationResult:
        operation = "confirm_reservation"
        request_id = self._begin_correlated_request(operation)
        try:
            response = await self._client.post(
                "/v1/confirm-reservation",
                json=request.model_dump(mode="json"),
                headers={REQUEST_ID_HEADER: request_id},
            )
        except httpx2.TimeoutException as error:
            self._log_correlated_failure(operation, request_id, "timeout")
            raise _AdapterFailure("source_unavailable") from error
        except httpx2.TransportError as error:
            self._log_correlated_failure(operation, request_id, "transport_error")
            raise _AdapterFailure("source_unavailable") from error
        if response.status_code != 200:
            self._log_correlated_http_failure(operation, request_id, response.status_code)
        deferred = self._deferred_response(response)
        if deferred is not None:
            raise deferred
        if response.status_code == 429:
            raise _AdapterFailure("provider_access_restricted", rate_limited=True)
        if response.status_code in {403, 423}:
            raise _AdapterFailure("provider_access_restricted", protection=True)
        if response.status_code != 200:
            raise _AdapterFailure("source_unavailable")
        try:
            result = KorailReservationConfirmationResult.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            self._log_correlated_failure(operation, request_id, "validation_error")
            raise _AdapterFailure("source_unavailable") from error
        self._log_correlated_completion(
            operation,
            request_id,
            result.outcome,
            diagnostic_code=(
                result.diagnostic_code.value if result.diagnostic_code is not None else "none"
            ),
        )
        return result

    async def close(self) -> None:
        await self._client.aclose()
