from __future__ import annotations

import asyncio
import hmac
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import copy_context
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, cast, overload

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse

from ..domain import Provider, SeatClass
from ..korail_sidecar.browser_contracts import (
    BrowserAdapterError,
    BrowserClient,
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    BrowserSourceUnavailable,
)
from ..maintenance.admission import create_admitted_task
from ..maintenance.middleware import MaintenanceMiddleware
from ..provider_call_context import (
    REQUEST_ID_HEADER,
    REQUEST_TIMEOUT_MS_HEADER,
    bind_request_id,
    validated_log_id,
)
from ..reservations.provider_confirmation.contracts import (
    ReservationConfirmationDiagnosticCode,
    ReservationConfirmationOutcome,
    ReservationConfirmationPurpose,
    ReservationConfirmationResult,
    ReservationConfirmationSeat,
    ReservationConfirmationTarget,
)
from ..reservations.provider_confirmation.korail import (
    KORAIL_CONFIRMATION_SOURCE,
    normalize_korail_same_session_detail,
)
from .browser_page_contracts import (
    FULLSTACK_E2E_PAGE_URL,
    OFFICIAL_KORAIL_SEARCH_URL,
)
from .browser_service_availability import BrowserProviderUnavailable
from .contracts import (
    KorailLoginVerificationOutcomeValue,
    KorailLoginVerifyRequest,
    KorailLoginVerifyResult,
    KorailReservationConfirmationRequest,
    KorailReservationConfirmationResult,
    KorailReservationOutcomeValue,
    KorailReservedSeat,
    KorailReserveOnceRequest,
    KorailReserveOnceResult,
    KorailReserveProgressFrame,
    KorailReserveResultFrame,
    KorailSessionActorStateValue,
    KorailSessionStateResult,
)
from .provider_cooldown import ProviderCooldown, ProviderCooldownDeferred
from .pydoll.login_submission import PydollLoginResponseUnavailable
from .pydoll.login_submission_pacing import LoginSubmissionObservation, observe_login_submission
from .runtime import KorailBrowserEngine
from .search_coordinator import KorailBrowserAutomation
from .search_progress import SearchProgress

NO_STORE_HEADERS = {"Cache-Control": "no-store"}
MAX_SEAT_SNAPSHOT_TIMEOUT_MS = 590_000


class _ReservationClient(Protocol):
    async def reserve_once(
        self,
        request: object,
        *,
        on_progress: Callable[[object], None] | None = None,
    ) -> object: ...

    async def prewarm_credentials(self, credential: object) -> bool: ...

    async def read_reservation_detail(self, target: object) -> object: ...

    def session_snapshot(self) -> object: ...


class ReadinessState(Protocol):
    ready: bool

    async def probe_if_due(self, *, force: bool = False) -> bool: ...


class ReadinessFactory(Protocol):
    def __call__(
        self,
        probe: Callable[[], Awaitable[None]],
        *,
        retry_interval_seconds: float,
        probe_timeout_seconds: float,
    ) -> ReadinessState: ...


class BrowserClientFactory(Protocol):
    def __call__(
        self,
        engine: KorailBrowserEngine,
        *,
        page_url: str,
        timeout_seconds: float,
        allow_fullstack_fixture: bool,
        provider_cooldown: ProviderCooldown | None = None,
    ) -> BrowserClient: ...


class AutomationFactory(Protocol):
    def __call__(
        self,
        engine: KorailBrowserEngine | None = None,
        *,
        browser_client: BrowserClient | None = None,
        provider_cooldown: ProviderCooldown | None = None,
    ) -> KorailBrowserAutomation: ...


class FloatSetting(Protocol):
    def __call__(
        self,
        name: str,
        default: float,
        *,
        minimum: float,
        maximum: float,
    ) -> float: ...


class EnvironmentReader(Protocol):
    @overload
    def __call__(self, key: str) -> str | None: ...

    @overload
    def __call__(self, key: str, default: str) -> str: ...


class SidecarLogger(Protocol):
    def error(self, message: object, *args: object) -> None: ...

    def info(self, message: object, *args: object) -> None: ...

    def warning(self, message: object, *args: object) -> None: ...


@dataclass(frozen=True)
class AdapterHttpDependencies:
    browser_engine_setting: Callable[[], KorailBrowserEngine]
    build_browser_client: BrowserClientFactory
    float_setting: FloatSetting
    build_automation: AutomationFactory
    readiness_factory: ReadinessFactory
    readiness_probe_for_engine: Callable[[KorailBrowserEngine], Callable[[], Awaitable[None]]]
    getenv: EnvironmentReader
    monotonic: Callable[[], float]
    logger: SidecarLogger
    build_provider_cooldown: Callable[[], ProviderCooldown] | None = None


class _SessionState(Protocol):
    value: KorailSessionActorStateValue


class _SessionSnapshot(Protocol):
    state: _SessionState
    credential_generation: str | None
    created_at_monotonic: float | None
    last_verified_at_monotonic: float | None
    last_used_at_monotonic: float | None
    local_reuse_until_monotonic: float | None
    locally_reusable: bool


class _Outcome(Protocol):
    value: KorailReservationOutcomeValue


class _ReservedSeat(Protocol):
    car_number: str
    seat_number: str


class _ReserveOnceResult(Protocol):
    outcome: _Outcome
    reason: str
    seat_clicked: bool
    reservation_clicked: bool
    session_ready_at: datetime | None
    target_rechecked_at: datetime | None
    seat_selected_at: datetime | None
    reservation_requested_at: datetime | None
    reserved_seats: tuple[_ReservedSeat, ...]
    confirmation_correlation_seats: tuple[_ReservedSeat, ...]


class _ReservationProgress(Protocol):
    stage: str
    occurred_at: datetime


def create_adapter_app(
    automation: KorailBrowserAutomation | None = None,
    token: str | None = None,
    readiness_probe: Callable[[], Awaitable[None]] | None = None,
    reservation_client: _ReservationClient | None = None,
    *,
    readiness_retry_interval_seconds: float = 5,
    readiness_probe_timeout_seconds: float = 30,
    dependencies: AdapterHttpDependencies,
) -> FastAPI:
    def internal_reservation_request(request: KorailReserveOnceRequest) -> object:
        from .pydoll.auth_contracts import KorailCredentialInput, KorailLoginMethod
        from .pydoll.reservation_contracts import (
            KorailReservationRequest,
            KorailReservationSeatClass,
        )

        return KorailReservationRequest(
            origin=request.origin,
            destination=request.destination,
            travel_date=request.travel_date,
            train_number=request.train_number,
            train_type=request.train_type,
            departure_time=request.departure_time,
            arrival_time=request.arrival_time,
            seat_class=KorailReservationSeatClass(request.seat_class),
            credential=KorailCredentialInput(
                login_id=request.credential.login_id.get_secret_value(),
                password=request.credential.password.get_secret_value(),
                version=request.credential.version,
                login_method=KorailLoginMethod(request.credential.login_method),
            ),
        )

    def public_reservation_result(result: _ReserveOnceResult) -> KorailReserveOnceResult:
        return KorailReserveOnceResult(
            outcome=result.outcome.value,
            reason=result.reason,
            seat_clicked=result.seat_clicked,
            reservation_clicked=result.reservation_clicked,
            session_ready_at=result.session_ready_at,
            target_rechecked_at=result.target_rechecked_at,
            seat_selected_at=result.seat_selected_at,
            reservation_requested_at=result.reservation_requested_at,
            reserved_seats=[
                KorailReservedSeat(
                    car_number=seat.car_number,
                    seat_number=seat.seat_number,
                )
                for seat in result.reserved_seats
            ],
            confirmation_correlation_seats=[
                KorailReservedSeat(
                    car_number=seat.car_number,
                    seat_number=seat.seat_number,
                )
                for seat in result.confirmation_correlation_seats
            ],
        )

    def failed_reservation_result() -> KorailReserveOnceResult:
        return KorailReserveOnceResult(
            outcome="failed",
            reason="reservation_backend_error",
            seat_clicked=False,
            reservation_clicked=False,
        )

    def deferred_reservation_result(error: ProviderCooldownDeferred) -> KorailReserveOnceResult:
        return KorailReserveOnceResult(
            outcome="failed",
            reason="provider_cooldown",
            failure_kind="provider_cooldown",
            cooldown_reason=error.reason,
            retry_after_seconds=error.retry_after_seconds,
            seat_clicked=False,
            reservation_clicked=False,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = dependencies.browser_engine_setting()
        app.state.browser_engine = engine.value
        app.state.pending_reservation_tasks = set()
        provider_cooldown = (
            dependencies.build_provider_cooldown()
            if automation is None and dependencies.build_provider_cooldown is not None
            else None
        )
        app.state.provider_cooldown = provider_cooldown
        app.state.automation = automation
        app.state.readiness = None
        try:
            if automation is None:
                page_url = dependencies.getenv(
                    "KORAIL_BROWSER_PAGE_URL", OFFICIAL_KORAIL_SEARCH_URL
                )
                allow_fullstack_fixture = (
                    dependencies.getenv("ENVIRONMENT", "").strip().lower() == "test"
                    and page_url == FULLSTACK_E2E_PAGE_URL
                )
                client = dependencies.build_browser_client(
                    engine,
                    page_url=page_url,
                    timeout_seconds=dependencies.float_setting(
                        "KORAIL_BROWSER_ACTION_TIMEOUT_SECONDS", 25, minimum=5, maximum=60
                    ),
                    allow_fullstack_fixture=allow_fullstack_fixture,
                    provider_cooldown=provider_cooldown,
                )
                app.state.automation = dependencies.build_automation(
                    engine, browser_client=client, provider_cooldown=provider_cooldown
                )
                app.state.reservation_client = reservation_client or (
                    client if callable(getattr(client, "reserve_once", None)) else None
                )
            else:
                inferred_client = getattr(automation, "_client", None)
                app.state.reservation_client = reservation_client or (
                    inferred_client
                    if callable(getattr(inferred_client, "reserve_once", None))
                    else None
                )
            app.state.token = token or dependencies.getenv("KORAIL_BROWSER_ADAPTER_TOKEN")
            if app.state.token is None or len(app.state.token.encode("utf-8")) < 32:
                raise RuntimeError("KORAIL_BROWSER_ADAPTER_TOKEN must be at least 32 UTF-8 bytes")
            app.state.readiness = dependencies.readiness_factory(
                readiness_probe or dependencies.readiness_probe_for_engine(engine),
                retry_interval_seconds=readiness_retry_interval_seconds,
                probe_timeout_seconds=readiness_probe_timeout_seconds,
            )
            await app.state.readiness.probe_if_due(force=True)
            yield
        finally:
            if app.state.readiness is not None:
                app.state.readiness.ready = False
            pending = tuple(app.state.pending_reservation_tasks)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            try:
                if app.state.automation is not None:
                    await app.state.automation.close()
            finally:
                if provider_cooldown is not None:
                    await provider_cooldown.close()

    app = FastAPI(
        title="KORAIL experimental browser adapter",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(MaintenanceMiddleware)

    def request_id_from_header(value: object) -> str | None:
        return validated_log_id(value if isinstance(value, str) else None)

    @app.exception_handler(RequestValidationError)
    async def redact_credential_validation_error(
        request: Request,
        error: RequestValidationError,
    ) -> Response:
        if request.url.path in {
            "/v1/seat-snapshot",
            "/v1/verify-login",
            "/v1/prewarm-login",
            "/v1/reserve-once",
            "/v1/reserve-once/stream",
            "/v1/confirm-reservation",
        }:
            operation = {
                "/v1/seat-snapshot": "seat_snapshot",
                "/v1/verify-login": "verify_login",
                "/v1/prewarm-login": "prewarm_login",
                "/v1/reserve-once": "reserve_once",
                "/v1/reserve-once/stream": "reserve_once_stream",
                "/v1/confirm-reservation": "confirm_reservation",
            }[request.url.path]
            with bind_request_id(
                request_id_from_header(request.headers.get(REQUEST_ID_HEADER))
            ) as request_id:
                expected = f"Bearer {app.state.token}"
                authorization = request.headers.get("authorization")
                if authorization is None or not hmac.compare_digest(authorization, expected):
                    dependencies.logger.warning(
                        "KORAIL adapter request rejected failure=unauthorized "
                        "operation=%s request_id=%s",
                        operation,
                        request_id,
                    )
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "unauthorized"},
                        headers={**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id},
                    )
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=request_validation "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                return JSONResponse(
                    status_code=422,
                    content={"detail": "request_validation_failed"},
                    headers={**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id},
                )
        return await request_validation_exception_handler(request, error)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(response: Response) -> dict[str, str]:
        response.headers.update(NO_STORE_HEADERS)
        if not await app.state.readiness.probe_if_due():
            raise HTTPException(503, "not_ready", headers=NO_STORE_HEADERS)
        cooldown = cast(ProviderCooldown | None, app.state.provider_cooldown)
        if cooldown is not None:
            try:
                await cooldown.check("login")
            except ProviderCooldownDeferred as error:
                # A valid provider hold is healthy storage. Missing credentials,
                # denied ACL commands or an unavailable store must not look ready.
                if error.reason == "cooldown_store_unavailable":
                    raise HTTPException(503, "not_ready", headers=NO_STORE_HEADERS) from None
        return {"status": "ready"}

    @app.get(
        "/v1/session-state",
        response_model=KorailSessionStateResult,
        include_in_schema=False,
    )
    async def session_state(
        response: Response,
        authorization: str | None = Header(default=None),
    ) -> KorailSessionStateResult:
        """Expose only process-local, non-secret authentication actor telemetry."""

        response.headers.update(NO_STORE_HEADERS)
        expected = f"Bearer {app.state.token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "unauthorized", headers=NO_STORE_HEADERS)
        client = app.state.reservation_client
        snapshot_method = getattr(client, "session_snapshot", None)
        if client is None or not callable(snapshot_method):
            return KorailSessionStateResult(state="cold", locally_reusable=False)
        snapshot = cast(_SessionSnapshot, snapshot_method())
        now = dependencies.monotonic()

        def age(value: float | None) -> float | None:
            return None if value is None else max(0.0, now - value)

        return KorailSessionStateResult(
            state=snapshot.state.value,
            credential_generation=snapshot.credential_generation,
            created_age_seconds=age(snapshot.created_at_monotonic),
            last_verified_age_seconds=age(snapshot.last_verified_at_monotonic),
            last_used_age_seconds=age(snapshot.last_used_at_monotonic),
            local_reuse_remaining_seconds=(
                None
                if snapshot.local_reuse_until_monotonic is None
                else max(0.0, snapshot.local_reuse_until_monotonic - now)
            ),
            locally_reusable=snapshot.locally_reusable,
        )

    @app.post(
        "/v1/search-progress",
        response_model=SearchProgress,
        response_model_exclude_none=True,
    )
    async def search_progress(
        search: BrowserSeatSearchRequest,
        response: Response,
        authorization: str | None = Header(default=None),
    ) -> SearchProgress:
        response.headers.update(NO_STORE_HEADERS)
        expected = f"Bearer {app.state.token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "unauthorized", headers=NO_STORE_HEADERS)
        automation_owner = cast(KorailBrowserAutomation, app.state.automation)
        return await automation_owner.search_progress(search)

    @app.post("/v1/seat-snapshot", response_model=BrowserSeatSearchResult)
    async def seat_snapshot(
        request: BrowserSeatSearchRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
        rail_timeout_ms: str | None = Header(
            default=None,
            alias=REQUEST_TIMEOUT_MS_HEADER,
            max_length=6,
        ),
    ) -> BrowserSeatSearchResult:
        response.headers["Cache-Control"] = "no-store"
        operation = "seat_snapshot"
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            response.headers.update(response_headers)
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            timeout_ms = None
            if (
                rail_timeout_ms is not None
                and rail_timeout_ms.isascii()
                and rail_timeout_ms.isdigit()
            ):
                parsed_timeout_ms = int(rail_timeout_ms)
                if 1 <= parsed_timeout_ms <= MAX_SEAT_SNAPSHOT_TIMEOUT_MS:
                    timeout_ms = parsed_timeout_ms
            try:
                automation_owner = cast(KorailBrowserAutomation, app.state.automation)
                if timeout_ms is None:
                    return await automation_owner.search(request)
                return await automation_owner.search(request, timeout_seconds=timeout_ms / 1000)
            except ProviderCooldownDeferred as error:
                raise HTTPException(
                    503,
                    {"failure_kind": "provider_cooldown", "reason": error.reason},
                    headers={**response_headers, "Retry-After": str(error.retry_after_seconds)},
                ) from None
            except (BrowserProtectionDetected, BrowserRateLimited) as error:
                if error.deferred_seconds is not None:
                    # A suppressed or joined call must not count as another
                    # rejection in the API/worker's persistent protection ladder.
                    raise HTTPException(
                        503,
                        {
                            "failure_kind": "provider_cooldown",
                            "reason": "provider_access_restricted",
                        },
                        headers={
                            **response_headers,
                            "Retry-After": str(min(error.deferred_seconds, 86_400)),
                        },
                    ) from None
                detail: dict[str, str | int] = {"reason": error.reason}
                if isinstance(error, BrowserProtectionDetected) and error.app_timer_deadline_ms:
                    detail["app_timer_deadline_ms"] = error.app_timer_deadline_ms
                raise HTTPException(
                    429 if isinstance(error, BrowserRateLimited) else 423,
                    detail,
                    headers=response_headers,
                ) from None
            except BrowserProviderUnavailable as error:
                retry_after = error.retry_after_seconds
                headers = dict(response_headers)
                if retry_after is not None:
                    headers["Retry-After"] = str(retry_after)
                raise HTTPException(503, {"reason": error.reason}, headers=headers) from None
            except BrowserSourceUnavailable as error:
                raise HTTPException(
                    504 if error.stage in {"caller_deadline", "search_deadline"} else 503,
                    {"reason": error.reason},
                    headers=response_headers,
                ) from None
            except BrowserAdapterError as error:
                status = 422 if error.reason == "passenger_count_not_supported" else 503
                raise HTTPException(
                    status,
                    {"reason": error.reason},
                    headers=response_headers,
                ) from None

    @app.post(
        "/v1/reserve-once",
        response_model=KorailReserveOnceResult,
        response_model_exclude_none=True,
    )
    async def reserve_once(
        request: KorailReserveOnceRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
    ) -> KorailReserveOnceResult:
        response.headers["Cache-Control"] = "no-store"
        operation = "reserve_once"
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            response.headers.update(response_headers)
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            client = app.state.reservation_client
            if client is None:
                raise HTTPException(503, "reservation_not_ready", headers=response_headers)

            dependencies.logger.info(
                "KORAIL reserve-once started operation=%s request_id=%s",
                operation,
                request_id,
            )
            internal_request = internal_reservation_request(request)
            try:
                result = cast(_ReserveOnceResult, await client.reserve_once(internal_request))
            except ProviderCooldownDeferred as error:
                response.headers["Retry-After"] = str(error.retry_after_seconds)
                return deferred_reservation_result(error)
            except Exception:  # noqa: BLE001 -- never serialize backend exceptions containing secrets.
                dependencies.logger.error(
                    "KORAIL reserve-once failed with a redacted backend error "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                return failed_reservation_result()
            dependencies.logger.info(
                "KORAIL reserve-once completed outcome=%s reason=%s "
                "seat_clicked=%s reservation_clicked=%s operation=%s request_id=%s",
                result.outcome.value,
                result.reason,
                str(result.seat_clicked).lower(),
                str(result.reservation_clicked).lower(),
                operation,
                request_id,
            )
            return public_reservation_result(result)

    @app.post("/v1/reserve-once/stream", response_class=StreamingResponse)
    async def reserve_once_stream(
        request: KorailReserveOnceRequest,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
    ) -> StreamingResponse:
        operation = "reserve_once_stream"
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            client = app.state.reservation_client
            if client is None:
                raise HTTPException(503, "reservation_not_ready", headers=response_headers)

            dependencies.logger.info(
                "KORAIL reserve-once stream started operation=%s request_id=%s",
                operation,
                request_id,
            )
            internal_request = internal_reservation_request(request)
            frames: asyncio.Queue[KorailReserveProgressFrame | KorailReserveResultFrame] = (
                asyncio.Queue()
            )

            def emit_progress(progress: object) -> None:
                typed = cast(_ReservationProgress, progress)
                frames.put_nowait(
                    KorailReserveProgressFrame(
                        stage=cast(Any, typed.stage),
                        occurred_at=typed.occurred_at,
                    )
                )

            async def run_once() -> None:
                try:
                    result = cast(
                        _ReserveOnceResult,
                        await client.reserve_once(internal_request, on_progress=emit_progress),
                    )
                    dependencies.logger.info(
                        "KORAIL reserve-once stream completed outcome=%s reason=%s "
                        "seat_clicked=%s reservation_clicked=%s operation=%s request_id=%s",
                        result.outcome.value,
                        result.reason,
                        str(result.seat_clicked).lower(),
                        str(result.reservation_clicked).lower(),
                        operation,
                        request_id,
                    )
                    terminal = public_reservation_result(result)
                except ProviderCooldownDeferred as error:
                    terminal = deferred_reservation_result(error)
                except Exception:  # noqa: BLE001 -- redact browser and credential details.
                    dependencies.logger.error(
                        "KORAIL reserve-once stream failed with a redacted backend error "
                        "operation=%s request_id=%s",
                        operation,
                        request_id,
                    )
                    terminal = failed_reservation_result()
                frames.put_nowait(KorailReserveResultFrame(result=terminal))

            task = create_admitted_task(run_once(), context=copy_context())
            app.state.pending_reservation_tasks.add(task)

            def release_task(done: asyncio.Task[None]) -> None:
                app.state.pending_reservation_tasks.discard(done)
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(release_task)

            async def stream_frames() -> AsyncIterator[bytes]:
                while True:
                    frame = await frames.get()
                    yield (frame.model_dump_json(exclude_none=True) + "\n").encode()
                    if isinstance(frame, KorailReserveResultFrame):
                        return

            return StreamingResponse(
                stream_frames(),
                media_type="application/x-ndjson",
                headers=response_headers,
            )

    @app.post(
        "/v1/confirm-reservation",
        response_model=KorailReservationConfirmationResult,
    )
    async def confirm_reservation(
        request: KorailReservationConfirmationRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
    ) -> KorailReservationConfirmationResult:
        response.headers.update(NO_STORE_HEADERS)
        operation = "confirm_reservation"
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            response.headers.update(response_headers)
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=%s request_id=%s",
                    operation,
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            client = app.state.reservation_client
            read_detail = getattr(client, "read_reservation_detail", None)
            if client is None or not callable(read_detail):
                raise HTTPException(503, "confirmation_not_ready", headers=response_headers)

            dependencies.logger.info(
                "KORAIL reservation confirmation started operation=%s request_id=%s",
                operation,
                request_id,
            )
            target = ReservationConfirmationTarget(
                attempt_id=request.attempt_id,
                candidate_id=request.candidate_id,
                provider=Provider.KORAIL,
                train_number=request.train_number,
                origin=request.origin,
                destination=request.destination,
                departure_at=request.departure_at,
                arrival_at=request.arrival_at,
                seat_class=SeatClass(request.seat_class),
                passenger_count=request.passenger_count,
                credential_version=request.credential_version,
                purpose=ReservationConfirmationPurpose(request.purpose),
                reserved_seats=tuple(
                    ReservationConfirmationSeat(
                        car_number=seat.car_number,
                        seat_number=seat.seat_number,
                    )
                    for seat in request.reserved_seats
                ),
                confirmation_correlation_seats=tuple(
                    ReservationConfirmationSeat(
                        car_number=seat.car_number,
                        seat_number=seat.seat_number,
                    )
                    for seat in request.confirmation_correlation_seats
                ),
            )
            phase: Literal["official_read", "evidence_normalization"] = "official_read"
            try:
                evidence = await read_detail(target)
                phase = "evidence_normalization"
                confirmation = normalize_korail_same_session_detail(target, evidence)
            except ProviderCooldownDeferred as error:
                raise HTTPException(
                    503,
                    {"failure_kind": "provider_cooldown", "reason": error.reason},
                    headers={**response_headers, "Retry-After": str(error.retry_after_seconds)},
                ) from None
            except (BrowserProtectionDetected, BrowserRateLimited):
                dependencies.logger.warning(
                    "KORAIL reservation confirmation failed failure=provider_blocked "
                    "diagnostic_code=none phase=%s operation=%s request_id=%s",
                    phase,
                    operation,
                    request_id,
                )
                confirmation = ReservationConfirmationResult(
                    provider=Provider.KORAIL,
                    outcome=ReservationConfirmationOutcome.PROVIDER_BLOCKED,
                    source=KORAIL_CONFIRMATION_SOURCE,
                    observed_at=datetime.now(UTC),
                )
            except BrowserSourceUnavailable as error:
                safe_stage = (
                    error.stage
                    if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", error.stage) is not None
                    else "unspecified"
                )
                dependencies.logger.error(
                    "KORAIL reservation confirmation failed "
                    "failure=source_unavailable diagnostic_code=%s phase=%s "
                    "stage=%s operation=%s request_id=%s",
                    ReservationConfirmationDiagnosticCode.OFFICIAL_READ_UNAVAILABLE.value,
                    phase,
                    safe_stage,
                    operation,
                    request_id,
                )
                confirmation = ReservationConfirmationResult(
                    provider=Provider.KORAIL,
                    outcome=ReservationConfirmationOutcome.INCONCLUSIVE,
                    diagnostic_code=(
                        ReservationConfirmationDiagnosticCode.OFFICIAL_READ_UNAVAILABLE
                    ),
                    source=KORAIL_CONFIRMATION_SOURCE,
                    observed_at=datetime.now(UTC),
                )
            except Exception:  # noqa: BLE001 -- provider exception text may contain secrets.
                diagnostic_code = (
                    ReservationConfirmationDiagnosticCode.OFFICIAL_READ_UNAVAILABLE
                    if phase == "official_read"
                    else ReservationConfirmationDiagnosticCode.OFFICIAL_EVIDENCE_INSUFFICIENT
                )
                dependencies.logger.error(
                    "KORAIL reservation confirmation failed with a redacted error "
                    "diagnostic_code=%s phase=%s operation=%s request_id=%s",
                    diagnostic_code.value,
                    phase,
                    operation,
                    request_id,
                )
                confirmation = ReservationConfirmationResult(
                    provider=Provider.KORAIL,
                    outcome=ReservationConfirmationOutcome.INCONCLUSIVE,
                    diagnostic_code=diagnostic_code,
                    source=KORAIL_CONFIRMATION_SOURCE,
                    observed_at=datetime.now(UTC),
                )
            dependencies.logger.info(
                "KORAIL reservation confirmation completed purpose=%s outcome=%s "
                "diagnostic_code=%s source=%s phase=completed operation=%s request_id=%s",
                target.purpose.value,
                confirmation.outcome.value,
                (
                    confirmation.diagnostic_code.value
                    if confirmation.diagnostic_code is not None
                    else "none"
                ),
                confirmation.source,
                operation,
                request_id,
            )
            return KorailReservationConfirmationResult(
                outcome=confirmation.outcome.value,
                diagnostic_code=confirmation.diagnostic_code,
                source=cast(
                    Literal[
                        "korail-same-session-detail",
                        "korail-reservation-list",
                        "korail-issued-ticket-list",
                    ],
                    confirmation.source,
                ),
                observed_at=confirmation.observed_at,
                payment_deadline=confirmation.payment_deadline,
                official_handoff_url=confirmation.official_handoff_url,
            )

    @app.post(
        "/v1/verify-login",
        response_model=KorailLoginVerifyResult,
        response_model_exclude_none=True,
    )
    async def verify_login(
        request: KorailLoginVerifyRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
    ) -> KorailLoginVerifyResult:
        # Card t_6af54778 (P2-2) + review round 1 item 4: bind the sidecar's
        # correlation id exactly like the sibling endpoints do, so the
        # adapter-side login log lines carry the same request_id the API-side
        # provider_sidecar_request_* lines were logged with - the join the
        # observability catalog promises stops being one-sided. The id is a
        # validated UUIDv4 hex or a fresh one; raw client text never reaches
        # the logs.
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            response.headers.update(response_headers)
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=verify_login request_id=%s",
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            client = app.state.reservation_client
            prewarm = getattr(client, "prewarm_credentials", None)
            verify = getattr(client, "verify_credentials", None)
            if client is None or (not callable(prewarm) and not callable(verify)):
                raise HTTPException(503, "login_verification_not_ready", headers=response_headers)

            from .pydoll.auth_contracts import KorailCredentialInput, KorailLoginMethod

            credential = KorailCredentialInput(
                login_id=request.credential.login_id.get_secret_value(),
                password=request.credential.password.get_secret_value(),
                version=request.credential.version,
                login_method=KorailLoginMethod(request.credential.login_method),
            )
            verify_credential = cast(Callable[[object], Awaitable[bool]], verify or prewarm)
            try:
                authenticated = await verify_credential(credential)
            except ProviderCooldownDeferred as error:
                response.headers["Retry-After"] = str(error.retry_after_seconds)
                return KorailLoginVerifyResult(
                    outcome="failed",
                    failure_kind="provider_cooldown",
                    cooldown_reason=error.reason,
                    retry_after_seconds=error.retry_after_seconds,
                )
            except (BrowserRateLimited, BrowserProtectionDetected):
                return KorailLoginVerifyResult(outcome="provider_blocked")
            except PydollLoginResponseUnavailable as error:
                response.headers["Retry-After"] = str(error.retry_after_seconds)
                dependencies.logger.warning(
                    "KORAIL login submission unavailable at stage=%s state=%s failure=%s "
                    "status=%s request_id=%s",
                    error.stage,
                    error.submission_state or "not_observed",
                    error.submission_failure or "none",
                    error.submission_status if error.submission_status is not None else "none",
                    request_id,
                )
                return KorailLoginVerifyResult(
                    outcome="failed",
                    failure_kind=error.failure_kind,
                    retry_after_seconds=error.retry_after_seconds,
                )
            except BrowserSourceUnavailable as error:
                # Card t_6af54778 (P1-2), documented bypass: the no-request failure
                # shape arrives here as a PLAIN BrowserSourceUnavailable (see
                # pydoll/login_driver.py::_login_response_failure) and never matched
                # auth_actor._authenticate's PydollLoginResponseUnavailable catch, so
                # provider_cooldown.login_failed stays untouched for this branch —
                # the outcome=failed below does not reach the admission counter.
                # Kept as is on purpose (docs/OPERATIONS.md documents how to read
                # it): wiring the counter would be a product behavior change that
                # could suppress the next discriminating attempt.
                # ``stage`` is a closed, code-owned diagnostic label. Keep credentials and
                # third-party exception text out of logs while retaining an operable signal.
                dependencies.logger.warning(
                    "KORAIL login verification unavailable at stage=%s request_id=%s",
                    error.stage,
                    request_id,
                )
                if error.stage == "manual_login_required":
                    return KorailLoginVerifyResult(outcome="auth_required")
                return KorailLoginVerifyResult(
                    outcome="failed",
                    browser_launch_failed=True if error.stage == "browser_launch" else None,
                )
            except Exception:  # noqa: BLE001 -- external exception text may contain secrets.
                dependencies.logger.error(
                    "KORAIL login verification failed with a redacted backend error request_id=%s",
                    request_id,
                )
                return KorailLoginVerifyResult(outcome="failed")
            outcome: KorailLoginVerificationOutcomeValue = (
                "authenticated" if authenticated else "auth_required"
            )
            dependencies.logger.info(
                "KORAIL login verification completed outcome=%s request_id=%s",
                outcome,
                request_id,
            )
            return KorailLoginVerifyResult(outcome=outcome)

    @app.post(
        "/v1/prewarm-login",
        response_model=KorailLoginVerifyResult,
        response_model_exclude_none=True,
    )
    async def prewarm_login(
        request: KorailLoginVerifyRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        rail_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
    ) -> KorailLoginVerifyResult:
        # Card t_6af54778 (P2-2) + review round 1 item 4: bind the sidecar's
        # correlation id exactly like the sibling endpoints do, so the
        # adapter-side login log lines carry the same request_id the API-side
        # provider_sidecar_request_* lines were logged with - the join the
        # observability catalog promises stops being one-sided. The id is a
        # validated UUIDv4 hex or a fresh one; raw client text never reaches
        # the logs.
        with bind_request_id(request_id_from_header(rail_request_id)) as request_id:
            response_headers = {**NO_STORE_HEADERS, REQUEST_ID_HEADER: request_id}
            response.headers.update(response_headers)
            expected = f"Bearer {app.state.token}"
            if authorization is None or not hmac.compare_digest(authorization, expected):
                dependencies.logger.warning(
                    "KORAIL adapter request rejected failure=unauthorized "
                    "operation=prewarm_login request_id=%s",
                    request_id,
                )
                raise HTTPException(401, "unauthorized", headers=response_headers)
            if not app.state.readiness.ready:
                raise HTTPException(503, "not_ready", headers=response_headers)
            client = app.state.reservation_client
            prewarm = getattr(client, "prewarm_credentials", None)
            if client is None or not callable(prewarm):
                raise HTTPException(503, "login_prewarm_not_ready", headers=response_headers)

            from .pydoll.auth_contracts import KorailCredentialInput, KorailLoginMethod

            credential = KorailCredentialInput(
                login_id=request.credential.login_id.get_secret_value(),
                password=request.credential.password.get_secret_value(),
                version=request.credential.version,
                login_method=KorailLoginMethod(request.credential.login_method),
            )
            prewarm_credential = cast(Callable[[object], Awaitable[bool]], prewarm)
            with observe_login_submission() as observation:
                return await _run_prewarm_login(
                    prewarm_credential,
                    credential,
                    observation,
                    response,
                    request_id,
                    submission_hold_seconds=request.submission_hold_seconds,
                )

    async def _run_prewarm_login(
        prewarm: Callable[[object], Awaitable[bool]],
        credential: object,
        observation: LoginSubmissionObservation,
        response: Response,
        request_id: str,
        *,
        submission_hold_seconds: int | None,
    ) -> KorailLoginVerifyResult:
        try:
            automation_owner = cast(KorailBrowserAutomation, app.state.automation)
            authenticated = await automation_owner.run_prewarm(
                lambda: prewarm(credential),
                submission_hold_seconds=submission_hold_seconds,
            )
        except ProviderCooldownDeferred as error:
            response.headers["Retry-After"] = str(error.retry_after_seconds)
            return KorailLoginVerifyResult(
                outcome="failed",
                failure_kind="provider_cooldown",
                cooldown_reason=error.reason,
                retry_after_seconds=error.retry_after_seconds,
            )
        except (BrowserRateLimited, BrowserProtectionDetected):
            return KorailLoginVerifyResult(
                outcome="provider_blocked",
                background_submission_blocked=(
                    True if observation.background_submission_started else None
                ),
            )
        except PydollLoginResponseUnavailable as error:
            response.headers["Retry-After"] = str(error.retry_after_seconds)
            dependencies.logger.warning(
                "KORAIL login submission unavailable at stage=%s state=%s failure=%s "
                "status=%s request_id=%s",
                error.stage,
                error.submission_state or "not_observed",
                error.submission_failure or "none",
                error.submission_status if error.submission_status is not None else "none",
                request_id,
            )
            return KorailLoginVerifyResult(
                outcome="failed",
                failure_kind=error.failure_kind,
                retry_after_seconds=error.retry_after_seconds,
            )
        except BrowserSourceUnavailable as error:
            # Card t_6af54778 (P1-2): same documented admission-counter bypass as
            # /v1/verify-login — see the comment there and pydoll/login_driver.py.
            dependencies.logger.warning(
                "KORAIL login prewarm unavailable at stage=%s request_id=%s",
                error.stage,
                request_id,
            )
            if error.stage == "manual_login_required":
                return KorailLoginVerifyResult(
                    outcome="auth_required", submission_dispatched=observation.submission_dispatched
                )
            if error.stage == "browser_launch":
                return KorailLoginVerifyResult(
                    outcome="failed",
                    submission_dispatched=observation.submission_dispatched,
                    browser_launch_failed=True,
                )
        except Exception:  # noqa: BLE001 -- external exception text may contain secrets.
            dependencies.logger.error(
                "KORAIL login prewarm failed with a redacted backend error request_id=%s",
                request_id,
            )
        else:
            outcome: KorailLoginVerificationOutcomeValue = (
                "authenticated" if authenticated else "auth_required"
            )
            dependencies.logger.info(
                "KORAIL login prewarm completed outcome=%s request_id=%s submission_dispatched=%s",
                outcome,
                request_id,
                str(observation.submission_dispatched).lower(),
            )
            return KorailLoginVerifyResult(
                outcome=outcome, submission_dispatched=observation.submission_dispatched
            )
        return KorailLoginVerifyResult(
            outcome="failed", submission_dispatched=observation.submission_dispatched
        )

    return app
