from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from rail_waitlist.domain import ReservationOutcome
from rail_waitlist.korail_browser_automation import (
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
    BrowserTrainSnapshot,
    KorailBrowserAutomation,
)
from rail_waitlist.korail_browser_seat_source import (
    KorailBrowserSeatSource,
    _AdapterFailure,
)
from rail_waitlist.korail_reservation_contract import (
    KorailLoginVerifyRequest,
    KorailLoginVerifyResult,
    KorailReservationOutcomeValue,
    KorailReserveOnceRequest,
    KorailReserveOnceResult,
)
from rail_waitlist.korail_search_bootstrap import (
    KorailStationIdentity,
    build_korail_general_search_url,
)
from rail_waitlist.korail_sidecar.provider_cooldown import MemoryProviderCooldown
from rail_waitlist.observations.contracts import GroupedSeatObservationRequest
from rail_waitlist.provider_accounts import ProviderCredentials
from rail_waitlist.provider_login_verification import ProviderLoginVerificationOutcome
from rail_waitlist.schemas import (
    ReservationProgressStage,
    ReservationRequest,
    SeatAvailabilityProvenance,
    SeatClassAvailability,
    SeatObservationRequest,
    TimetableItem,
)
from rail_waitlist.seat_status_cooldown import (
    KORAIL_BROWSER_COOLDOWN_KEY,
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    MemoryCooldownStore,
    MemoryProtectionStreakStore,
)

KOREA = ZoneInfo("Asia/Seoul")


class FakeTransport:
    def __init__(
        self,
        result: BrowserSeatSearchResult | None = None,
        *,
        error: Exception | None = None,
        reservation_result: KorailReserveOnceResult | None = None,
    ) -> None:
        self.result = result or browser_result()
        self.error = error
        self.reservation_result = reservation_result or KorailReserveOnceResult(
            outcome="payment_required",
            reason="payment_required",
            seat_clicked=True,
            reservation_clicked=True,
        )
        self.calls = 0
        self.requests: list[BrowserSeatSearchRequest] = []
        self.login_requests: list[KorailLoginVerifyRequest] = []
        self.reservation_requests: list[KorailReserveOnceRequest] = []
        self.closed = False
        self.gate = asyncio.Event()
        self.gate.set()

    async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
        self.calls += 1
        self.requests.append(request)
        await self.gate.wait()
        if self.error is not None:
            raise self.error
        return self.result

    async def verify_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult:
        self.login_requests.append(request)
        if self.error is not None:
            raise self.error
        return KorailLoginVerifyResult(outcome="authenticated")

    async def reserve(self, request: KorailReserveOnceRequest) -> KorailReserveOnceResult:
        self.reservation_requests.append(request)
        if self.error is not None:
            raise self.error
        return self.reservation_result

    async def reserve_with_progress(self, request, on_progress):
        self.reservation_requests.append(request)
        if self.error is not None:
            raise self.error
        return self.reservation_result

    async def close(self) -> None:
        self.closed = True


def timetable_item(train_number: str = "43") -> TimetableItem:
    departure = datetime(2026, 8, 3, 15, 45, tzinfo=KOREA)
    unknown = SeatAvailabilityProvenance(kind="not_observed", reason="source_not_configured")
    return TimetableItem(
        provider="korail",
        train_number=train_number,
        train_type="KTX",
        origin="서울",
        destination="부산",
        departure_at=departure,
        arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
        timetable_source="TAGO",
        timetable_retrieved_at=datetime(2026, 8, 1, 4, tzinfo=UTC),
        seat_classes=[
            SeatClassAvailability(seat_class="standard", status="unknown", provenance=unknown),
            SeatClassAvailability(seat_class="first", status="unknown", provenance=unknown),
        ],
        official_booking_url="https://www.korail.com/ticket/search",
    )


def browser_result(train_number: str = "43") -> BrowserSeatSearchResult:
    return BrowserSeatSearchResult(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        passenger_count=1,
        observed_at=datetime(2026, 8, 1, 4, tzinfo=UTC),
        trains=[
            BrowserTrainSnapshot(
                train_number=train_number,
                train_type="KTX",
                departure_at=datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
                arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
                standard="standing_plus_seat",
                first="sold_out",
                adult_fare=59_800,
            )
        ],
    )


def observation_request(
    *,
    train_number: str = "43",
    departure_at: datetime | None = None,
    seat_class: str = "standard",
) -> SeatObservationRequest:
    return SeatObservationRequest(
        provider="korail",
        origin_node_id="NAT010000",
        destination_node_id="NAT014445",
        origin="서울",
        destination="부산",
        train_number=train_number,
        departure_at=departure_at or datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
        seat_class=seat_class,
        passenger_count=1,
    )


def source(
    transport: FakeTransport,
    *,
    cooldown_store: MemoryCooldownStore | None = None,
    protection_streak: MemoryProtectionStreakStore | None = None,
    now: datetime | None = None,
    timeout_seconds: float = 35,
    protection_cooldown_seconds: int = 300,
) -> KorailBrowserSeatSource:
    return KorailBrowserSeatSource(
        enabled=True,
        adapter_url="http://adapter.invalid",
        cache_ttl_seconds=30,
        timeout_seconds=timeout_seconds,
        rate_limit_cooldown_seconds=1800,
        protection_cooldown_seconds=protection_cooldown_seconds,
        transport=transport,
        monotonic=lambda: 100.0,
        now=lambda: now or datetime(2026, 8, 2, 2, 47, tzinfo=KOREA),
        cooldown_store=cooldown_store,
        protection_streak=protection_streak,
    )


def overlay_arguments(passenger_count: int = 1) -> dict[str, object]:
    return {
        "origin": "서울",
        "destination": "부산",
        "departure_from": datetime(2026, 8, 3, 14, tzinfo=KOREA),
        "departure_to": datetime(2026, 8, 3, 18, tzinfo=KOREA),
        "passenger_count": passenger_count,
    }


async def test_primary_timetable_preserves_separate_official_search_url() -> None:
    search_url = build_korail_general_search_url(
        origin=KorailStationIdentity("0001", "서울"),
        destination=KorailStationIdentity("0020", "부산"),
        travel_date=date(2026, 8, 3),
        departure_time=time(0),
    )
    transport = FakeTransport(
        browser_result().model_copy(update={"official_search_url": search_url})
    )

    result = await source(transport).search_timetable(**overlay_arguments())

    assert str(result[0].official_booking_url) == "https://www.korail.com/ticket/search/general"
    assert str(result[0].official_search_url) == search_url


async def test_primary_timetable_uses_long_budget_but_observation_stays_short() -> None:
    seat_source = source(FakeTransport(), timeout_seconds=600)
    search = AsyncMock(return_value=browser_result())
    seat_source._search = search

    await seat_source.search_timetable(**overlay_arguments())

    assert seat_source._query_timeout_seconds == 80
    assert search.await_args.kwargs["timeout_seconds"] == 580


async def test_exact_browser_snapshot_overlays_status_and_actions() -> None:
    transport = FakeTransport()
    seat_source = source(transport)

    result = await seat_source.overlay([timetable_item()], **overlay_arguments())
    await seat_source.close()

    standard, first = result[0].seat_classes
    assert standard.status == "standing_plus_seat"
    assert [action.kind for action in standard.actions] == ["official_check", "add_to_watch"]
    assert first.status == "sold_out"
    assert [action.kind for action in first.actions] == ["add_to_watch"]
    assert standard.provenance.kind == "official_provider"
    assert standard.provenance.source == "korail-official-page-browser"
    assert transport.requests[0].departure_from == time(0, 0)
    assert transport.requests[0].departure_to == time(18, 0)
    assert transport.closed is True


async def test_same_day_morning_query_starts_at_requested_future_hour_in_kst() -> None:
    service_date = date(2026, 8, 2)
    departure = datetime(2026, 8, 2, 5, 30, tzinfo=KOREA)
    item = timetable_item().model_copy(
        update={
            "departure_at": departure,
            "arrival_at": departure + timedelta(hours=2, minutes=45),
        }
    )
    result = browser_result().model_copy(
        update={
            "travel_date": service_date,
            "trains": [browser_result().trains[0].model_copy(update={"departure_at": departure})],
        }
    )
    transport = FakeTransport(result)
    seat_source = source(
        transport,
        now=datetime(2026, 8, 2, 2, 47, tzinfo=KOREA),
    )

    overlaid = await seat_source.overlay(
        [item],
        origin="서울",
        destination="부산",
        departure_from=datetime(2026, 8, 2, 5, tzinfo=KOREA),
        departure_to=datetime(2026, 8, 2, 9, tzinfo=KOREA),
        passenger_count=1,
    )

    assert transport.calls == 1
    assert transport.requests[0].departure_from == time(5)
    assert transport.requests[0].departure_to == time(9)
    assert {seat.status for seat in overlaid[0].seat_classes} == {
        "standing_plus_seat",
        "sold_out",
    }


async def test_same_day_past_window_skips_browser_in_kst() -> None:
    departure = datetime(2026, 8, 2, 1, 30, tzinfo=KOREA)
    item = timetable_item().model_copy(
        update={
            "departure_at": departure,
            "arrival_at": departure + timedelta(hours=2, minutes=45),
        }
    )
    transport = FakeTransport()
    seat_source = source(
        transport,
        now=datetime(2026, 8, 2, 2, 47, tzinfo=KOREA),
    )

    marked = await seat_source.overlay(
        [item],
        origin="서울",
        destination="부산",
        departure_from=datetime(2026, 8, 2, 0, tzinfo=KOREA),
        departure_to=datetime(2026, 8, 2, 2, tzinfo=KOREA),
        passenger_count=1,
    )

    assert transport.calls == 0
    assert {seat.provenance.reason for seat in marked[0].seat_classes} == {
        "departure_window_elapsed"
    }


async def test_login_verification_delegates_once_without_timetable_search() -> None:
    transport = FakeTransport()
    seat_source = source(transport)

    result = await seat_source.verify_login(
        ProviderCredentials(
            login_method="email",
            login_id="member@example.com",
            password="not-a-real-password",
            credential_version=4,
        )
    )

    assert result.outcome is ProviderLoginVerificationOutcome.AUTHENTICATED
    assert len(transport.login_requests) == 1
    assert transport.login_requests[0].credential.login_method == "email"
    assert transport.login_requests[0].credential.version == "4"
    assert transport.calls == 0


async def test_reservation_preserves_verified_phone_login_method() -> None:
    transport = FakeTransport()
    seat_source = source(transport)
    departure_at = datetime(2026, 8, 3, 15, 45, tzinfo=KOREA)

    result = await seat_source.reserve_once(
        ReservationRequest(
            provider="korail",
            origin_node_id="NAT010000",
            destination_node_id="NAT014445",
            origin="서울",
            destination="부산",
            train_number="43",
            departure_at=departure_at,
            arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
            seat_class="standard",
            passenger_count=1,
            candidate_id="candidate-phone-login",
            idempotency_key="reserve:candidate-phone-login",
        ),
        ProviderCredentials(
            login_method="phone",
            login_id="01000000000",
            password="not-a-real-password",
            credential_version=7,
        ),
    )

    assert result.outcome.value == "payment_required"
    assert len(transport.reservation_requests) == 1
    assert transport.reservation_requests[0].credential.login_method == "phone"
    assert transport.calls == 0


async def test_uncertain_progress_stream_failure_is_a_no_replay_unknown_fence() -> None:
    latest_progress_at = datetime.now(UTC) + timedelta(seconds=1)
    transport = FakeTransport(
        error=_AdapterFailure(
            "source_unavailable",
            reservation_command_uncertain=True,
            progress_stages=(
                ReservationProgressStage(
                    stage="authenticated_session_ready",
                    occurred_at=latest_progress_at,
                ),
            ),
        )
    )
    departure_at = datetime(2026, 8, 3, 15, 45, tzinfo=KOREA)

    async def on_progress(stage):
        return None

    result = await source(transport).reserve_once_with_progress(
        ReservationRequest(
            provider="korail",
            origin_node_id="NAT010000",
            destination_node_id="NAT014445",
            origin="서울",
            destination="부산",
            train_number="43",
            departure_at=departure_at,
            arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
            seat_class="standard",
            passenger_count=1,
            candidate_id="candidate-stream-uncertain",
            idempotency_key="reserve:candidate-stream-uncertain",
        ),
        ProviderCredentials(
            login_method="phone",
            login_id="01000000000",
            password="not-a-real-password",
            credential_version=7,
        ),
        on_progress,
    )

    assert result.outcome is ReservationOutcome.UNKNOWN
    assert result.result_reason_code.value == "provider_unavailable"
    assert result.observed_at == latest_progress_at
    assert tuple(stage.occurred_at for stage in result.progress_stages) == (latest_progress_at,)
    assert len(transport.reservation_requests) == 1


@pytest.mark.parametrize("sidecar_outcome", ["consent_required", "action_required"])
async def test_manual_action_reservation_outcomes_remain_unknown(
    sidecar_outcome: KorailReservationOutcomeValue,
) -> None:
    transport = FakeTransport(
        reservation_result=KorailReserveOnceResult(
            outcome=sidecar_outcome,
            reason="official_manual_action_required",
            seat_clicked=True,
            reservation_clicked=False,
        )
    )

    result = await source(transport).reserve_once(
        ReservationRequest(
            provider="korail",
            origin_node_id="NAT010000",
            destination_node_id="NAT014445",
            origin="서울",
            destination="부산",
            train_number="43",
            departure_at=datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
            arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
            seat_class="standard",
            passenger_count=1,
            candidate_id=f"candidate-{sidecar_outcome}",
            idempotency_key=f"reserve:candidate-{sidecar_outcome}",
        ),
        ProviderCredentials(
            login_method="membership_number",
            login_id="fixture-member",
            password="not-a-real-password",
            credential_version=3,
        ),
    )

    assert result.outcome is ReservationOutcome.UNKNOWN


async def test_true_auth_required_reservation_outcome_remains_auth_required() -> None:
    transport = FakeTransport(
        reservation_result=KorailReserveOnceResult(
            outcome="auth_required",
            reason="official_auth_required",
            seat_clicked=True,
            reservation_clicked=False,
        )
    )

    result = await source(transport).reserve_once(
        ReservationRequest(
            provider="korail",
            origin_node_id="NAT010000",
            destination_node_id="NAT014445",
            origin="서울",
            destination="부산",
            train_number="43",
            departure_at=datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
            arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
            seat_class="standard",
            passenger_count=1,
            candidate_id="candidate-auth-required",
            idempotency_key="reserve:candidate-auth-required",
        ),
        ProviderCredentials(
            login_method="membership_number",
            login_id="fixture-member",
            password="not-a-real-password",
            credential_version=3,
        ),
    )

    assert result.outcome is ReservationOutcome.AUTH_REQUIRED


async def test_reservation_maps_only_sidecar_progress_with_actual_timestamps() -> None:
    progress_times = [
        datetime(2026, 8, 3, 6, 45, 1, tzinfo=UTC),
        datetime(2026, 8, 3, 6, 45, 2, tzinfo=UTC),
        datetime(2026, 8, 3, 6, 45, 3, tzinfo=UTC),
        datetime(2026, 8, 3, 6, 45, 4, tzinfo=UTC),
    ]
    transport = FakeTransport(
        reservation_result=KorailReserveOnceResult(
            outcome="payment_required",
            reason="reservation_pending_payment",
            seat_clicked=True,
            reservation_clicked=True,
            session_ready_at=progress_times[0],
            target_rechecked_at=progress_times[1],
            seat_selected_at=progress_times[2],
            reservation_requested_at=progress_times[3],
        )
    )

    result = await source(transport).reserve_once(
        ReservationRequest(
            provider="korail",
            origin_node_id="NAT010000",
            destination_node_id="NAT014445",
            origin="서울",
            destination="부산",
            train_number="43",
            departure_at=datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
            arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
            seat_class="standard",
            passenger_count=1,
            candidate_id="candidate-progress",
            idempotency_key="reserve:candidate-progress",
        ),
        ProviderCredentials(
            login_method="membership_number",
            login_id="fixture-member",
            password="not-a-real-password",
            credential_version=3,
        ),
    )

    assert [stage.stage for stage in result.progress_stages] == [
        "authenticated_session_ready",
        "target_rechecked",
        "seat_selected",
        "reservation_requested",
    ]
    assert [stage.occurred_at for stage in result.progress_stages] == progress_times
    assert result.observed_at >= progress_times[-1]


async def test_each_login_verification_reuses_the_verified_credential_generation() -> None:
    transport = FakeTransport()
    seat_source = source(transport)
    credentials = ProviderCredentials(
        login_method="membership_number",
        login_id="fixture-member",
        password="not-a-real-password",
        credential_version=7,
    )

    await seat_source.verify_login(credentials)
    await seat_source.verify_login(credentials)

    versions = [request.credential.version for request in transport.login_requests]
    assert versions == ["7", "7"]


async def test_coupled_cheongryong_auxiliary_number_exact_matches_midnight_query() -> None:
    transport = FakeTransport(browser_result("9032"))

    result = await source(transport).overlay(
        [timetable_item("09032")],
        **overlay_arguments(),
    )

    assert {seat.status for seat in result[0].seat_classes} == {
        "standing_plus_seat",
        "sold_out",
    }
    assert {seat.provenance.kind for seat in result[0].seat_classes} == {"official_provider"}
    assert transport.requests[0].departure_from == time(0, 0)


async def test_identity_mismatch_remains_unknown() -> None:
    transport = FakeTransport(browser_result("47"))

    result = await source(transport).overlay([timetable_item()], **overlay_arguments())

    assert {seat.status for seat in result[0].seat_classes} == {"unknown"}
    assert {seat.provenance.reason for seat in result[0].seat_classes} == {"no_exact_match"}


async def test_response_route_identity_mismatch_is_rejected_before_overlay() -> None:
    payload = browser_result()
    transport = FakeTransport(payload.model_copy(update={"origin": "대전"}))

    result = await source(transport).overlay([timetable_item()], **overlay_arguments())

    assert {seat.status for seat in result[0].seat_classes} == {"unknown"}
    assert {seat.provenance.reason for seat in result[0].seat_classes} == {"source_unavailable"}


async def test_multi_passenger_request_fails_closed_without_browser_call() -> None:
    transport = FakeTransport()

    result = await source(transport).overlay(
        [timetable_item()], **overlay_arguments(passenger_count=2)
    )

    assert transport.calls == 0
    assert {seat.provenance.reason for seat in result[0].seat_classes} == {
        "passenger_count_not_supported"
    }


async def test_watch_waits_out_both_holds_then_reads_one_scoped_result_for_two_classes() -> None:
    # Advance the adapters' common clock without waiting or connecting to a real provider.
    elapsed = 0.0

    def clock() -> float:
        return elapsed

    common = MemoryProviderCooldown(clock=clock, protection_seconds=600)
    await common.protection_detected(flow="query")
    assert common.remaining("query") == 21_600
    seats = MemoryCooldownStore(clock)
    await seats.set(KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", 6_000)
    client = FakeTransport()
    sidecar = KorailBrowserAutomation(client, monotonic=clock, provider_cooldown=common)
    browser = KorailBrowserSeatSource(
        enabled=True,
        adapter_url="http://adapter.invalid",
        transport=sidecar,
        cache_ttl_seconds=1,
        timeout_seconds=35,
        rate_limit_cooldown_seconds=1800,
        protection_cooldown_seconds=600,
        monotonic=clock,
        now=lambda: datetime(2026, 8, 2, 10, tzinfo=KOREA) + timedelta(seconds=elapsed),
        cooldown_store=seats,
        provider_cooldown=common,
    )

    async def observe(seat_class: str):
        raw = observation_request(seat_class=seat_class)
        group = GroupedSeatObservationRequest(
            **raw.model_dump(), departures=((raw.train_number, raw.departure_at),)
        )
        return (await browser.observe(group, origin="서울", destination="부산"))[0]

    # The login flow must not defer the seat observation on its own.
    await common.protection_detected(flow="login")
    for elapsed in (0.0, 6_000.0, 21_599.999):
        assert await browser.observation_deferred_until() is not None
        assert (await observe("standard")).status.value == "error"
        assert client.calls == 0
    elapsed = 21_600.0
    assert await browser.observation_deferred_until() is None
    assert client.calls == 0
    general, first = await asyncio.gather(observe("standard"), observe("first"))
    assert general.status.value == "standing_plus_seat"
    assert first.status.value == "sold_out"
    assert client.calls == 1
    assert client.requests[0].departure_from == time(15)
    assert client.requests[0].watch_targets == (("43", time(15, 45)),)
    assert not client.login_requests and not client.reservation_requests


async def test_singleflight_and_ttl_cache_issue_one_sidecar_request() -> None:
    transport = FakeTransport()
    transport.gate.clear()
    seat_source = source(transport)
    first = asyncio.create_task(seat_source.overlay([timetable_item()], **overlay_arguments()))
    second = asyncio.create_task(seat_source.overlay([timetable_item()], **overlay_arguments()))
    await asyncio.sleep(0)
    transport.gate.set()

    await asyncio.gather(first, second)
    await seat_source.overlay([timetable_item()], **overlay_arguments())

    assert transport.calls == 1


async def test_one_rejection_is_counted_once_for_all_search_waiters() -> None:
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))
    cooldown = MemoryCooldownStore(lambda: 100.0)
    streak = MemoryProtectionStreakStore()
    seat_source = source(transport, cooldown_store=cooldown, protection_streak=streak)

    results = await asyncio.gather(
        *(seat_source.overlay([timetable_item()], **overlay_arguments()) for _ in range(4))
    )

    assert transport.calls == 1
    assert all(
        seat.provenance.reason == "provider_access_restricted"
        for rows in results
        for seat in rows[0].seat_classes
    )
    assert await streak.get() == 1
    hold = await cooldown.get("korail-browser")
    assert hold is not None and hold.retry_after_seconds == 300


@pytest.mark.parametrize("rate_limited", [False, True])
async def test_queued_search_rechecks_seat_hold_before_sidecar_io(rate_limited: bool) -> None:
    transport = FakeTransport(
        error=_AdapterFailure(
            "provider_access_restricted", protection=not rate_limited, rate_limited=rate_limited
        )
    )
    transport.gate.clear()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    streak = MemoryProtectionStreakStore()
    seat_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
    first = asyncio.create_task(seat_source.overlay([timetable_item()], **overlay_arguments()))
    async with asyncio.timeout(1):
        while not transport.calls:
            await asyncio.sleep(0)
    other = {**overlay_arguments(), "origin": "대전"}
    second = asyncio.create_task(seat_source.overlay([timetable_item()], **other))
    await asyncio.sleep(0)
    transport.gate.set()
    results = await asyncio.gather(first, second)

    assert transport.calls == 1
    assert all(
        seat.provenance.reason == "provider_access_restricted"
        for rows in results
        for seat in rows[0].seat_classes
    )
    assert await streak.get() == (0 if rate_limited else 1)
    hold = await cooldown.get("korail-browser")
    assert hold is not None and hold.retry_after_seconds == (1800 if rate_limited else 300)


async def test_abandoned_search_still_publishes_a_real_protection_verdict() -> None:
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))
    transport.gate.clear()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    streak = MemoryProtectionStreakStore()
    seat_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
    waiter = asyncio.create_task(seat_source.overlay([timetable_item()], **overlay_arguments()))
    async with asyncio.timeout(1):
        while not transport.calls:
            await asyncio.sleep(0)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    transport.gate.set()
    await seat_source.drain_pending_calls()

    assert await streak.get() == 1
    await seat_source.overlay([timetable_item()], **overlay_arguments())
    assert transport.calls == 1


async def test_protection_cooldown_blocks_second_sidecar_request() -> None:
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))
    cooldown = MemoryCooldownStore(lambda: 100.0)
    seat_source = source(transport, cooldown_store=cooldown)

    first = await seat_source.overlay([timetable_item()], **overlay_arguments())
    second = await seat_source.overlay([timetable_item()], **overlay_arguments())

    assert transport.calls == 1
    assert {seat.provenance.reason for seat in first[0].seat_classes} == {
        "provider_access_restricted"
    }
    assert {seat.provenance.reason for seat in second[0].seat_classes} == {
        "provider_access_restricted"
    }


async def test_consecutive_protection_failures_widen_the_shared_cooldown() -> None:
    # t_935016a2: API 쪽 공유 홀드(KORAIL_BROWSER_COOLDOWN_KEY)도 어댑터 코디네이터와
    # 같은 램프(base×(1,2,5,10))로 점진 확장된다. 피처스처 base=300초 → 300/600/1500/3000.
    # 관측 지연(observation_deferred_until)은 이 홀드를 읽으므로 조회 간격 확대가
    # 관측 루프에 그대로 반영된다.
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))
    seat_source = source(transport, cooldown_store=cooldown)

    expected_holds = [300, 600, 1500, 3000, 3000]
    for stage, expected_hold in enumerate(expected_holds):
        result = await seat_source.overlay([timetable_item()], **overlay_arguments())
        assert transport.calls == stage + 1
        assert {seat.provenance.reason for seat in result[0].seat_classes} == {
            "provider_access_restricted"
        }
        stored = await cooldown.get("korail-browser")
        assert stored is not None
        assert stored.reason == "provider_access_restricted"
        assert stored.retry_after_seconds == expected_hold
        # 홀드 안의 후속 조회는 트랜스포트에 도달하지 않는다(버스트 방지 유지).
        await seat_source.overlay([timetable_item()], **overlay_arguments())
        assert transport.calls == stage + 1
        now += float(expected_hold) + 1.0


async def test_query_success_resets_the_protection_ramp_on_the_shared_cooldown() -> None:
    # t_935016a2: 성공 관측이 공유 홀드 램프 카운터를 리셋한다 — 복구 뒤 첫 거부는
    # 다시 base(300초)이며, 관측 루프의 빠른 복구 경로를 해치지 않는다.
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))
    seat_source = source(transport, cooldown_store=cooldown)

    # 거부 2회 → 램프 2단계(600초) 홀드.
    await seat_source.overlay([timetable_item()], **overlay_arguments())
    now += 301.0
    await seat_source.overlay([timetable_item()], **overlay_arguments())
    assert transport.calls == 2
    stored = await cooldown.get("korail-browser")
    assert stored is not None
    assert stored.retry_after_seconds == 600

    # 성공 관측(기본 키) → 카운터 리셋. 성공 결과는 캐시되어 기본 키 재호출은
    # 트랜스포트에 도달하지 않으므로, 리셋 확인은 다른 출발 시간대 키로 수행한다
    # (연속 거부 카운터는 캐시 키와 무관한 런타임 전역 상태다).
    transport.error = None
    now += 601.0
    await seat_source.overlay([timetable_item()], **overlay_arguments())
    assert transport.calls == 3

    transport.error = _AdapterFailure("provider_access_restricted", protection=True)
    reset_window = {
        **overlay_arguments(),
        "departure_from": datetime(2026, 8, 3, 8, tzinfo=KOREA),
        "departure_to": datetime(2026, 8, 3, 12, tzinfo=KOREA),
    }
    await seat_source.overlay([timetable_item()], **reset_window)
    assert transport.calls == 4
    stored = await cooldown.get("korail-browser")
    assert stored is not None
    assert stored.reason == "provider_access_restricted"
    # 리셋 확인: 램프가 남아 있었다면 600초였다.
    assert stored.retry_after_seconds == 300


async def test_protection_ramp_accumulates_across_worker_style_fresh_sources() -> None:
    # t_a7df7e15: 워커는 셀러리 스윕(`process_due_watches`)마다 새 쿼리 런타임 소스를
    # 만든다 — 거부 카운터가 프로세스 메모리에 있으면 매 스윕의 첫 거부만 base×1 홀드로
    # 공유 홀드를 덮어써 ~64초 강제 재시도 루프가 유지됐다(t_11786671 인계 ②).
    # 영속 카운터 스토어를 공유한 채 스윕을 횡단하면 유예 간격이 램프로 적산된다.
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    streak = MemoryProtectionStreakStore(monotonic=lambda: now)
    expected_holds = [300, 600, 1500, 3000, 3000]  # 피처스처 base=300초 → 사다리+상한.
    for stage, expected_hold in enumerate(expected_holds):
        transport = FakeTransport(
            error=_AdapterFailure("provider_access_restricted", protection=True)
        )
        # 스윕마다 새 소스·새 트랜스포트 — 운영의 Celery 태스크 반복과 동일한 수명.
        seat_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
        result = await seat_source.overlay([timetable_item()], **overlay_arguments())
        # 홀드가 만료된 뒤의 새 스윕은 조회 표면에 실제로 한 번 도달한다.
        assert transport.calls == 1
        assert {seat.provenance.reason for seat in result[0].seat_classes} == {
            "provider_access_restricted"
        }
        stored = await cooldown.get("korail-browser")
        assert stored is not None
        assert stored.reason == "provider_access_restricted"
        assert stored.retry_after_seconds == expected_hold
        # 카운터는 스윕 간 리셋되지 않고 적산된다 — 영속 스토어의 직접 관측.
        assert await streak.get() == stage + 1
        # 같은 스윕 안의 후속 조회는 홀드 창에서 버스트 방지된다(기존 계약 보존).
        await seat_source.overlay([timetable_item()], **overlay_arguments())
        assert transport.calls == 1
        now += float(expected_hold) + 1.0


async def test_successful_observation_in_one_sweep_resets_the_ramp_for_later_sweeps() -> None:
    # t_a7df7e15: 성공 관측의 리셋 계약이 인스턴스 경계를 넘는다 — 한 스윕의 성공이
    # 영속 카운터를 내리고, 다음 스윕의 새 소스는 다시 베이스부터 램프를 시작한다.
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    streak = MemoryProtectionStreakStore(monotonic=lambda: now)
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))

    # 거부 2건(스윕 2건) → 램프 2단계(600초) 홀드 + 적산 카운터 2.
    for expected_hold in (300, 600):
        seat_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
        await seat_source.overlay([timetable_item()], **overlay_arguments())
        stored = await cooldown.get("korail-browser")
        assert stored is not None
        assert stored.retry_after_seconds == expected_hold
        now += float(expected_hold) + 1.0
    assert await streak.get() == 2

    # 성공 관측 스윕(새 소스). 복구 경로와 동일하게 공유 홀드는 이미 만료된 상태이며,
    # 성공은 카운터만 리셋한다(홀드는 만료로 사라진다 — 기존 소유자 계약 불변).
    transport.error = None
    success_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
    await success_source.overlay([timetable_item()], **overlay_arguments())
    assert transport.calls == 3
    assert await streak.get() == 0

    # 리셋 뒤 첫 거부(또는 다른 스윕의 새 소스)는 다시 베이스부터 — 캐시 키와 무관한
    # 다른 출발 시간대 키로 수행한다(성공 결과가 기본 키를 캐시하므로).
    transport.error = _AdapterFailure("provider_access_restricted", protection=True)
    reset_window = {
        **overlay_arguments(),
        "departure_from": datetime(2026, 8, 3, 8, tzinfo=KOREA),
        "departure_to": datetime(2026, 8, 3, 12, tzinfo=KOREA),
    }
    rejection_source = source(transport, cooldown_store=cooldown, protection_streak=streak)
    await rejection_source.overlay([timetable_item()], **reset_window)
    assert transport.calls == 4
    stored = await cooldown.get("korail-browser")
    assert stored is not None
    assert stored.reason == "provider_access_restricted"
    # 리셋 확인: 적산 램프가 남아 있었다면 600초였다.
    assert stored.retry_after_seconds == 300
    assert await streak.get() == 1


async def test_base_restoration_regresses_the_protection_ladder_to_design_values() -> None:
    # 카드 t_ebeebe7f ②(리드 #1754 요청): 운영 즉시 완화로 베이스를 600으로
    # 올렸다가 에피소드 종료 후 60으로 되돌리면, 램프 사다리가 설계값
    # (60→120→300→600)으로 회귀하는지를 소스→쿼리 런타임→영속 카운터 체인으로
    # 고정한다(캐릭터라이제이션 — 현재 구현이 이미 만족하는 계약의 문서화).
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    streak = MemoryProtectionStreakStore(monotonic=lambda: now)
    transport = FakeTransport(error=_AdapterFailure("provider_access_restricted", protection=True))

    # 단계 A — 고베이스(600) 시기: 1·2단계 홀드는 600/1200초, 적산 카운터 2.
    # 리드 실측(제한 간격 정확히 600초, 12-24)이 이 시기의 베이스×1 홀드다.
    for expected_hold in (600, 1200):
        high_base_source = source(
            transport,
            cooldown_store=cooldown,
            protection_streak=streak,
            protection_cooldown_seconds=600,
        )
        await high_base_source.overlay([timetable_item()], **overlay_arguments())
        stored = await cooldown.get("korail-browser")
        assert stored is not None
        assert stored.retry_after_seconds == expected_hold
        now += float(expected_hold) + 1.0
    assert await streak.get() == 2

    # 단계 B — 베이스 복원(60): 잔여 카운터(2)가 새 베이스 사다리와 결합해 3단계
    # (60×5=300초)부터 이어진다 — 안전 방향(조회를 더 줄이는 쪽)이며, 거부마다
    # 갱신되는 TTL 창도 새 베이스 기준(60×20=1200초)으로 수축한다.
    restored_source = source(
        transport,
        cooldown_store=cooldown,
        protection_streak=streak,
        protection_cooldown_seconds=60,
    )
    await restored_source.overlay([timetable_item()], **overlay_arguments())
    stored = await cooldown.get("korail-browser")
    assert stored is not None
    assert stored.retry_after_seconds == 300
    assert await streak.get() == 3

    # 단계 C — 카운터 창 만료: 구 베이스-era 창(12000초)이라면 아직 생존해 있어야
    # 하나, 복원 베이스의 1200초 창을 넘으면 0으로 내린다(에피소드 종료 semantics).
    now += 1199.0
    assert await streak.get() == 3
    now += 2.0
    assert await streak.get() == 0

    # 단계 D — 설계값 회귀 확정: 창 만료 후 첫 거부는 베이스×1(60초), 다음 거부
    # 는 120초 — 사다리 형태가 새 베이스로 복구된다(상한 600까지의 전체 형태는
    # 순수 정책 테스트와 스윕 횡단 적산 회귀 테스트가 고정한다).
    for expected_hold in (60, 120):
        design_source = source(
            transport,
            cooldown_store=cooldown,
            protection_streak=streak,
            protection_cooldown_seconds=60,
        )
        await design_source.overlay([timetable_item()], **overlay_arguments())
        stored = await cooldown.get("korail-browser")
        assert stored is not None
        assert stored.retry_after_seconds == expected_hold
        now += float(expected_hold) + 1.0


async def test_ordinary_failures_never_open_more_than_five_minute_cooldown() -> None:
    now = 100.0
    cooldown = MemoryCooldownStore(lambda: now)
    seat_source = source(FakeTransport(), cooldown_store=cooldown)
    key = BrowserSeatSearchRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        departure_from=time(0, 0),
        departure_to=time(18, 0),
        passenger_count=1,
    ).cache_key()

    for _ in range(8):
        await seat_source._open_cooldown(_AdapterFailure("source_unavailable"), key)

    provider_wide = await cooldown.get("korail-browser")
    query_cooldown = seat_source._query_cooldowns[key]

    assert provider_wide is None
    assert query_cooldown.expires_at - now == 300


async def test_empty_today_failure_does_not_block_a_different_service_date() -> None:
    transport = FakeTransport(error=_AdapterFailure("source_unavailable"))
    cooldown = MemoryCooldownStore(lambda: 100.0)
    seat_source = source(transport, cooldown_store=cooldown)

    today_result = await seat_source.overlay([timetable_item()], **overlay_arguments())

    tomorrow = date(2026, 8, 4)
    tomorrow_departure = datetime.combine(tomorrow, time(15, 45), tzinfo=KOREA)
    tomorrow_item = timetable_item().model_copy(
        update={
            "departure_at": tomorrow_departure,
            "arrival_at": tomorrow_departure + timedelta(hours=2, minutes=45),
        }
    )
    transport.error = None
    transport.result = browser_result().model_copy(
        update={
            "travel_date": tomorrow,
            "trains": [
                browser_result().trains[0].model_copy(update={"departure_at": tomorrow_departure})
            ],
        }
    )
    tomorrow_result = await seat_source.overlay(
        [tomorrow_item],
        **{
            **overlay_arguments(),
            "departure_from": datetime(2026, 8, 4, 14, tzinfo=KOREA),
            "departure_to": datetime(2026, 8, 4, 18, tzinfo=KOREA),
        },
    )

    assert transport.calls == 2
    assert {seat.provenance.reason for seat in today_result[0].seat_classes} == {
        "source_unavailable"
    }
    assert {seat.status for seat in tomorrow_result[0].seat_classes} == {
        "standing_plus_seat",
        "sold_out",
    }
    assert await cooldown.get("korail-browser") is None


async def test_explicit_provider_outage_defers_different_service_dates_globally() -> None:
    transport = FakeTransport(
        error=_AdapterFailure(
            "source_unavailable",
            cooldown_scope="provider",
            retry_after_seconds=300,
        )
    )
    cooldown = MemoryCooldownStore(lambda: 100.0)
    seat_source = source(transport, cooldown_store=cooldown)

    first = await seat_source.overlay([timetable_item()], **overlay_arguments())
    transport.error = None
    tomorrow_item = timetable_item().model_copy(
        update={
            "departure_at": datetime(2026, 8, 4, 15, 45, tzinfo=KOREA),
            "arrival_at": datetime(2026, 8, 4, 18, 30, tzinfo=KOREA),
        }
    )
    second = await seat_source.overlay(
        [tomorrow_item],
        **{
            **overlay_arguments(),
            "departure_from": datetime(2026, 8, 4, 14, tzinfo=KOREA),
            "departure_to": datetime(2026, 8, 4, 18, tzinfo=KOREA),
        },
    )

    active = await cooldown.get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY)
    assert active is not None
    assert (active.reason, active.retry_after_seconds) == ("source_unavailable", 300)
    assert await seat_source.observation_deferred_until() is not None
    assert seat_source._query_cooldowns == {}
    assert transport.calls == 1
    assert {seat.provenance.reason for item in (*first, *second) for seat in item.seat_classes} == {
        "source_unavailable"
    }


async def test_explicit_provider_outage_preempts_a_cached_different_query() -> None:
    transport = FakeTransport()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    seat_source = source(transport, cooldown_store=cooldown)
    cached_request = BrowserSeatSearchRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        departure_from=time(0),
        departure_to=time(18),
    )
    await seat_source._search(cached_request)
    transport.error = _AdapterFailure(
        "source_unavailable",
        cooldown_scope="provider",
        retry_after_seconds=300,
    )
    outage_request = cached_request.model_copy(update={"travel_date": date(2026, 8, 4)})

    with pytest.raises(RuntimeError):
        await seat_source._search(outage_request)
    with pytest.raises(RuntimeError):
        await seat_source._search(cached_request)

    assert transport.calls == 2
    assert seat_source._query_cooldowns == {}


async def test_provider_outage_stops_a_different_query_waiting_for_sidecar() -> None:
    class BlockingOutageTransport(FakeTransport):
        def __init__(self) -> None:
            super().__init__()
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def search(self, request: BrowserSeatSearchRequest) -> BrowserSeatSearchResult:
            self.calls += 1
            self.requests.append(request)
            self.started.set()
            await self.release.wait()
            raise _AdapterFailure(
                "source_unavailable",
                cooldown_scope="provider",
                retry_after_seconds=300,
            )

    transport = BlockingOutageTransport()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    seat_source = source(transport, cooldown_store=cooldown)
    first_request = BrowserSeatSearchRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 3),
        departure_from=time(0),
        departure_to=time(18),
    )
    second_request = first_request.model_copy(update={"travel_date": date(2026, 8, 4)})
    first = asyncio.create_task(seat_source._search(first_request))
    await transport.started.wait()
    second = asyncio.create_task(seat_source._search(second_request))
    await asyncio.sleep(0)
    transport.release.set()

    results = await asyncio.gather(first, second, return_exceptions=True)

    assert all(isinstance(item, RuntimeError) for item in results)
    assert transport.calls == 1
    active = await cooldown.get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY)
    assert active is not None
    assert active.retry_after_seconds == 300


async def test_legacy_shared_source_failure_does_not_block_a_new_query() -> None:
    transport = FakeTransport()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    await cooldown.set("korail-browser", "source_unavailable", 300)
    seat_source = source(transport, cooldown_store=cooldown)

    deferred_until = await seat_source.observation_deferred_until()
    result = await seat_source.overlay([timetable_item()], **overlay_arguments())

    assert deferred_until is None
    assert transport.calls == 1
    assert {seat.status for seat in result[0].seat_classes} == {
        "standing_plus_seat",
        "sold_out",
    }


async def test_same_hour_observations_share_one_search_and_exact_match_train_classes() -> None:
    result = browser_result().model_copy(
        update={
            "trains": [
                BrowserTrainSnapshot(
                    train_number="00043",
                    train_type="KTX",
                    departure_at=datetime(2026, 8, 3, 15, 45, tzinfo=KOREA),
                    arrival_at=datetime(2026, 8, 3, 18, 30, tzinfo=KOREA),
                    standard="available",
                    first="sold_out",
                ),
                BrowserTrainSnapshot(
                    train_number="47",
                    train_type="KTX",
                    departure_at=datetime(2026, 8, 3, 15, 55, tzinfo=KOREA),
                    arrival_at=datetime(2026, 8, 3, 18, 40, tzinfo=KOREA),
                    standard="sold_out",
                    first="limited",
                ),
            ]
        }
    )
    transport = FakeTransport(result)
    transport.gate.clear()
    seat_source = source(transport)
    standard_task = asyncio.create_task(
        seat_source.observe(
            observation_request(train_number="43", seat_class="standard"),
            origin="서울",
            destination="부산",
        )
    )
    first_task = asyncio.create_task(
        seat_source.observe(
            observation_request(
                train_number="00047",
                departure_at=datetime(2026, 8, 3, 15, 55, tzinfo=KOREA),
                seat_class="first",
            ),
            origin="서울",
            destination="부산",
        )
    )
    await asyncio.sleep(0)
    transport.gate.set()

    standard, first = await asyncio.gather(standard_task, first_task)
    await seat_source.close()

    assert transport.calls == 1
    assert standard[0].seat_class == "standard"
    assert standard[0].status == "available"
    assert first[0].seat_class == "first"
    assert first[0].status == "limited"
    assert {standard[0].source, first[0].source} == {"korail-official-page-browser"}


async def test_observation_identity_mismatch_and_transport_failure_fail_closed() -> None:
    mismatch_transport = FakeTransport(browser_result("47"))
    mismatch = await source(mismatch_transport).observe(
        observation_request(),
        origin="서울",
        destination="부산",
    )
    failure_transport = FakeTransport(error=RuntimeError("synthetic sidecar failure"))
    failure = await source(failure_transport).observe(
        observation_request(),
        origin="서울",
        destination="부산",
    )

    assert mismatch_transport.calls == 1
    assert mismatch[0].status == "error"
    assert mismatch[0].error_category == "provider_unavailable"
    assert failure_transport.calls == 1
    assert failure[0].status == "error"
    assert failure[0].error_category == "provider_unavailable"


async def test_shared_cooldown_preflight_makes_no_sidecar_request() -> None:
    transport = FakeTransport()
    cooldown = MemoryCooldownStore(lambda: 100.0)
    await cooldown.set("korail-browser", "provider_access_restricted", 900)
    seat_source = source(transport, cooldown_store=cooldown)

    deferred_until = await seat_source.observation_deferred_until()
    result = await seat_source.observe(
        observation_request(),
        origin="서울",
        destination="부산",
    )

    assert deferred_until is not None
    assert deferred_until > datetime.now(UTC)
    assert transport.calls == 0
    assert result[0].status == "error"
    assert result[0].error_category == "provider_unavailable"
