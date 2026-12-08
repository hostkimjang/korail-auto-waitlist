from __future__ import annotations

import ast
import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import rail_waitlist.korail_pydoll_browser as browser_module
import rail_waitlist.korail_pydoll_reservation_actor as reservation_actor_module
from rail_waitlist.domain import Provider, SeatClass
from rail_waitlist.korail_pydoll_browser import (
    KorailCredentialInput,
    KorailReservationOutcome,
    KorailReservationRequest,
    KorailReservationResult,
    KorailReservationSeatClass,
    KorailSessionActorState,
    PydollKorailBrowserClient,
    PydollPageSnapshot,
)
from rail_waitlist.korail_pydoll_contracts import PydollSeatBox, PydollTrainRow
from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.korail_sidecar.pydoll.reservation_actor import has_unique_reservation_target
from rail_waitlist.korail_sidecar.pydoll.reservation_contracts import (
    KorailReservationProgress,
    KorailReservationProgressCallback,
    KorailReservedSeat,
)
from rail_waitlist.reservations.provider_confirmation.contracts import ReservationConfirmationTarget
from rail_waitlist.reservations.provider_confirmation.korail import KorailSameSessionDetailEvidence


class _ReservationSession:
    def __init__(self, *, authenticated: bool = True) -> None:
        self.events: list[str] = []
        self.closed = 0
        self.authenticated = authenticated
        self.probe_count = 0

    async def open(self) -> PydollPageSnapshot:
        self.events.append("open")
        return PydollPageSnapshot("search", ())

    async def ensure_authenticated(self, _credential: KorailCredentialInput) -> bool:
        self.events.append("authenticate")
        return self.authenticated

    async def probe_authenticated_session(self) -> bool:
        self.probe_count += 1
        return self.authenticated

    async def choose_station(self, kind: str, station: str) -> None:
        self.events.append(f"station:{kind}:{station}")

    async def choose_schedule(self, travel_date: date, departure_hour: int) -> None:
        self.events.append(f"schedule:{travel_date.isoformat()}:{departure_hour}")

    async def submit_once(self) -> None:
        self.events.append("submit")

    async def wait_for_result(self) -> PydollPageSnapshot:
        self.events.append("wait")
        return PydollPageSnapshot("result", ())

    async def dismiss_search_notice(self, snapshot: PydollPageSnapshot) -> PydollPageSnapshot:
        return snapshot

    async def expand_results(
        self,
        snapshot: PydollPageSnapshot,
        _max_actions: int,
    ) -> PydollPageSnapshot:
        self.events.append("expand")
        return snapshot

    async def reserve_once(
        self,
        _request: KorailReservationRequest,
        *,
        on_progress: KorailReservationProgressCallback | None = None,
    ) -> KorailReservationResult:
        self.events.append("reserve")
        return KorailReservationResult(
            outcome=KorailReservationOutcome.PAYMENT_REQUIRED,
            reason="payment_required",
            seat_clicked=True,
            reservation_clicked=True,
        )

    async def confirmation_correlation_seats_from_fresh_state(
        self,
        _request: KorailReservationRequest,
    ) -> tuple[KorailReservedSeat, ...]:
        return ()


class _ProgressThenSourceUnavailableSession(_ReservationSession):
    def __init__(self, *, error_stage: str = "session_keepalive") -> None:
        super().__init__()
        self.error_stage = error_stage
        self.received_progress_callback = False
        self.progress = (
            KorailReservationProgress(
                "target_rechecked",
                datetime(2026, 8, 13, 6, 54, 40, 500_000, tzinfo=UTC),
            ),
            KorailReservationProgress(
                "seat_selected",
                datetime(2026, 8, 13, 6, 54, 40, 600_000, tzinfo=UTC),
            ),
            KorailReservationProgress(
                "reservation_requested",
                datetime(2026, 8, 13, 6, 54, 40, 700_000, tzinfo=UTC),
            ),
        )

    async def reserve_once(
        self,
        _request: KorailReservationRequest,
        *,
        on_progress: KorailReservationProgressCallback | None = None,
    ) -> KorailReservationResult:
        self.events.append("reserve")
        self.received_progress_callback = on_progress is not None
        assert on_progress is not None
        for progress in self.progress:
            on_progress(progress)
        raise BrowserSourceUnavailable(self.error_stage)

    async def confirmation_correlation_seats_from_fresh_state(
        self,
        _request: KorailReservationRequest,
    ) -> tuple[KorailReservedSeat, ...]:
        return (KorailReservedSeat(car_number="4", seat_number="7A"),)


class _ReservationContext:
    def __init__(self, session: _ReservationSession) -> None:
        self.session = session

    async def __aenter__(self) -> _ReservationSession:
        return self.session

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: object,
    ) -> None:
        self.session.closed += 1


class _SequenceReservationFactory:
    def __init__(self, *sessions: _ReservationSession) -> None:
        self.sessions = sessions
        self.calls = 0

    def __call__(self, *_args: object) -> _ReservationContext:
        session = self.sessions[self.calls]
        self.calls += 1
        return _ReservationContext(session)


class _BlockingReservationSession(_ReservationSession):
    def __init__(self) -> None:
        super().__init__()
        self.wait_started = asyncio.Event()

    async def wait_for_result(self) -> PydollPageSnapshot:
        self.events.append("wait")
        self.wait_started.set()
        await asyncio.Event().wait()
        raise AssertionError("cancelled reservation wait unexpectedly resumed")


class _BlockingCorrelationSession(_ProgressThenSourceUnavailableSession):
    def __init__(self) -> None:
        super().__init__()
        self.correlation_started = asyncio.Event()

    async def confirmation_correlation_seats_from_fresh_state(
        self,
        _request: KorailReservationRequest,
    ) -> tuple[KorailReservedSeat, ...]:
        self.correlation_started.set()
        await asyncio.Event().wait()
        raise AssertionError("cancelled correlation unexpectedly resumed")


class _ProgressThenUnexpectedErrorSession(_ProgressThenSourceUnavailableSession):
    async def reserve_once(
        self,
        _request: KorailReservationRequest,
        *,
        on_progress: KorailReservationProgressCallback | None = None,
    ) -> KorailReservationResult:
        self.events.append("reserve")
        assert on_progress is not None
        for progress in self.progress:
            on_progress(progress)
        raise RuntimeError("opaque browser failure")


class _SeatSelectedThenErrorSession(_ReservationSession):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error
        self.correlation_calls = 0
        self.progress = (
            KorailReservationProgress(
                "target_rechecked",
                datetime(2026, 8, 13, 7, 1, 10, 500_000, tzinfo=UTC),
            ),
            KorailReservationProgress(
                "seat_selected",
                datetime(2026, 8, 13, 7, 1, 10, 600_000, tzinfo=UTC),
            ),
        )

    async def reserve_once(
        self,
        _request: KorailReservationRequest,
        *,
        on_progress: KorailReservationProgressCallback | None = None,
    ) -> KorailReservationResult:
        self.events.append("reserve")
        assert on_progress is not None
        for progress in self.progress:
            on_progress(progress)
        raise self.error

    async def confirmation_correlation_seats_from_fresh_state(
        self,
        _request: KorailReservationRequest,
    ) -> tuple[KorailReservedSeat, ...]:
        self.correlation_calls += 1
        return (KorailReservedSeat(car_number="4", seat_number="7A"),)


class _SeatSelectedThenFailedResultSession(_SeatSelectedThenErrorSession):
    def __init__(self) -> None:
        super().__init__(RuntimeError("unused"))

    async def reserve_once(
        self,
        _request: KorailReservationRequest,
        *,
        on_progress: KorailReservationProgressCallback | None = None,
    ) -> KorailReservationResult:
        self.events.append("reserve")
        assert on_progress is not None
        for progress in self.progress:
            on_progress(progress)
        return KorailReservationResult(
            outcome=KorailReservationOutcome.FAILED,
            reason="reservation_selection_not_preserved",
            seat_clicked=True,
            reservation_clicked=False,
        )


def _request() -> KorailReservationRequest:
    return KorailReservationRequest(
        origin="서울",
        destination="부산",
        travel_date=date(2026, 8, 8),
        train_number="85",
        train_type="KTX",
        departure_time=time(14, 11),
        arrival_time=time(16, 52),
        seat_class=KorailReservationSeatClass.GENERAL,
        credential=KorailCredentialInput(
            login_id="fixture-account",
            password="fixture-password",
            version="credential-v1",
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [KorailReservationOutcome.ACTION_REQUIRED, KorailReservationOutcome.CONSENT_REQUIRED],
)
async def test_official_dialog_stop_keeps_same_session_for_read_only_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    outcome: KorailReservationOutcome,
) -> None:
    class DialogSession(_ReservationSession):
        async def reserve_once(
            self,
            request: KorailReservationRequest,
            *,
            on_progress: KorailReservationProgressCallback | None = None,
        ) -> KorailReservationResult:
            del request, on_progress
            self.events.append("reserve")
            return KorailReservationResult(
                outcome=outcome,
                reason="official_action_required",
                seat_clicked=True,
                reservation_clicked=True,
            )

    monkeypatch.setattr(
        PydollKorailBrowserClient, "_assert_reservation_identity", staticmethod(AsyncMock())
    )
    session = DialogSession()
    factory = _SequenceReservationFactory(session)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    request = _request()
    request = replace(request, credential=replace(request.credential, version="7"))
    evidence = KorailSameSessionDetailEvidence(
        observed_at=datetime.now(UTC),
        credential_version=7,
        exact_identity_matched=False,
        payment_pending_markers_present=False,
    )
    read_confirmation = AsyncMock(return_value=evidence)
    monkeypatch.setattr(browser_module, "read_korail_same_session_confirmation", read_confirmation)
    try:
        result = await client.reserve_once(request)
        assert result.outcome is outcome
        target = ReservationConfirmationTarget(
            attempt_id="fixture-attempt",
            candidate_id="fixture-candidate",
            provider=Provider.KORAIL,
            train_number=request.train_number,
            origin=request.origin,
            destination=request.destination,
            departure_at=datetime(2026, 8, 8, 5, 11, tzinfo=UTC),
            seat_class=SeatClass.STANDARD,
            passenger_count=1,
            credential_version=7,
        )
        assert await client.read_reservation_detail(target) is evidence
        assert read_confirmation.await_args.kwargs["session"] is session
        assert session.events.count("reserve") == 1
        assert session.events.count("authenticate") == 1
        assert factory.calls == 1
        assert session.closed == 0
    finally:
        await client.close()
    assert session.closed == 1


@pytest.mark.asyncio
async def test_reservation_uses_facade_callbacks_captured_at_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    safety_stages: list[str] = []
    identity_stages: list[str] = []

    def safety_guard(_snapshot: PydollPageSnapshot, stage: str) -> None:
        safety_stages.append(stage)

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        stage: str,
    ) -> None:
        identity_stages.append(stage)

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_response_allowed",
        staticmethod(safety_guard),
    )
    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    monkeypatch.setattr(
        browser_module,
        "_snapshot_has_unique_reservation_target",
        lambda _snapshot, _request: True,
    )
    session = _ReservationSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert result.session_ready_at is not None
    assert safety_stages == ["load_page", "wait_result", "search_notice"]
    assert identity_stages == ["pre_submit_identity_check"]
    assert session.events == [
        "open",
        "authenticate",
        "station:departure:서울",
        "station:arrival:부산",
        "schedule:2026-08-08:14",
        "submit",
        "wait",
        "reserve",
    ]
    assert session.closed == 1


@pytest.mark.asyncio
async def test_unique_initial_target_dismisses_notice_before_seat_selection(monkeypatch):
    class NoticeSession(_ReservationSession):
        async def dismiss_search_notice(self, snapshot: PydollPageSnapshot) -> PydollPageSnapshot:
            self.events.append("notice_closed")
            return snapshot

    monkeypatch.setattr(
        PydollKorailBrowserClient, "_assert_reservation_identity", staticmethod(AsyncMock())
    )
    monkeypatch.setattr(browser_module, "_snapshot_has_unique_reservation_target", lambda *_: True)
    session = NoticeSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert "expand" not in session.events
    assert session.events[-2:] == ["notice_closed", "reserve"]


@pytest.mark.asyncio
@pytest.mark.parametrize("after_expansion", [False, True])
async def test_unrecognized_search_notice_stops_before_any_seat_click(monkeypatch, after_expansion):
    class UnknownNoticeSession(_ReservationSession):
        async def dismiss_search_notice(self, snapshot: PydollPageSnapshot) -> PydollPageSnapshot:
            raise BrowserSourceUnavailable("search_notice_unrecognized")

    monkeypatch.setattr(
        PydollKorailBrowserClient, "_assert_reservation_identity", staticmethod(AsyncMock())
    )
    monkeypatch.setattr(
        browser_module, "_snapshot_has_unique_reservation_target", lambda *_: not after_expansion
    )
    session = UnknownNoticeSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == "source_unavailable:search_notice_unrecognized"
    assert result.seat_clicked is False
    assert result.reservation_clicked is False
    assert "reserve" not in session.events
    assert ("expand" in session.events) is after_expansion


@pytest.mark.asyncio
async def test_protection_in_snapshot_after_notice_close_stops_before_seat_click(monkeypatch):
    class ProtectionAfterNoticeSession(_ReservationSession):
        async def dismiss_search_notice(self, snapshot: PydollPageSnapshot) -> PydollPageSnapshot:
            return PydollPageSnapshot("CODE -8003", ())

    monkeypatch.setattr(
        PydollKorailBrowserClient, "_assert_reservation_identity", staticmethod(AsyncMock())
    )
    session = ProtectionAfterNoticeSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PROVIDER_BLOCKED
    assert result.seat_clicked is False
    assert result.reservation_clicked is False
    assert "reserve" not in session.events


@pytest.mark.asyncio
async def test_reservation_cancellation_marks_session_stale_and_closes_context_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _BlockingReservationSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    task = asyncio.create_task(client.reserve_once(_request()))
    await asyncio.wait_for(session.wait_started.wait(), timeout=1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert client.session_snapshot().state is KorailSessionActorState.STALE
    assert session.closed == 1


@pytest.mark.parametrize(
    "with_external_callback",
    [False, True],
    ids=["without_external_callback", "with_external_callback"],
)
@pytest.mark.asyncio
@pytest.mark.parametrize("error_stage", ["session_keepalive", "business_response"])
async def test_reservation_preserves_inner_progress_when_source_becomes_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_external_callback: bool,
    error_stage: str,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _ProgressThenSourceUnavailableSession(error_stage=error_stage)
    replacement = _ReservationSession()
    factory = _SequenceReservationFactory(session, replacement)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    observed_progress: list[KorailReservationProgress] = []

    if with_external_callback:
        result = await client.reserve_once(_request(), on_progress=observed_progress.append)
    else:
        result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == f"source_unavailable:{error_stage}"
    assert result.seat_clicked is True
    assert result.reservation_clicked is True
    assert result.session_ready_at is not None
    assert result.target_rechecked_at == session.progress[0].occurred_at
    assert result.seat_selected_at == session.progress[1].occurred_at
    assert result.reservation_requested_at == session.progress[2].occurred_at
    assert result.confirmation_correlation_seats == (
        KorailReservedSeat(car_number="4", seat_number="7A"),
    )
    assert session.received_progress_callback is True
    assert [progress.stage for progress in observed_progress] == (
        [
            "authenticated_session_ready",
            "target_rechecked",
            "seat_selected",
            "reservation_requested",
        ]
        if with_external_callback
        else []
    )
    assert session.closed == 1
    assert client.session_snapshot().state is KorailSessionActorState.STALE
    assert client._active_session is None
    assert session.events.count("reserve") == 1
    assert factory.calls == 1
    assert replacement.events == []

    recovered = await client.reserve_once(_request())

    assert recovered.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert factory.calls == 2
    assert replacement.events.count("authenticate") == 1
    assert replacement.events.count("reserve") == 1
    await client.close()


@pytest.mark.parametrize(
    ("error", "expected_reason"),
    [
        (
            BrowserSourceUnavailable("session_keepalive"),
            "source_unavailable:session_keepalive",
        ),
        (RuntimeError("opaque browser failure"), "browser_error:reserve_once"),
    ],
    ids=["source-unavailable", "opaque"],
)
@pytest.mark.asyncio
async def test_seat_selected_error_retires_session_without_synthesizing_reservation_request(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_reason: str,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    stale = _SeatSelectedThenErrorSession(error)
    fresh = _ReservationSession()
    factory = _SequenceReservationFactory(stale, fresh)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == expected_reason
    assert result.seat_clicked is True
    assert result.reservation_clicked is False
    assert result.target_rechecked_at == stale.progress[0].occurred_at
    assert result.seat_selected_at == stale.progress[1].occurred_at
    assert result.reservation_requested_at is None
    assert result.confirmation_correlation_seats == ()
    assert stale.correlation_calls == 0
    assert stale.closed == 1
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE

    recovered = await client.reserve_once(_request())

    assert recovered.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert factory.calls == 2
    assert stale.events.count("reserve") == 1
    assert fresh.events.count("reserve") == 1
    await client.close()


@pytest.mark.asyncio
async def test_seat_selected_failed_result_retires_session_without_reservation_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _SeatSelectedThenFailedResultSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == "reservation_selection_not_preserved"
    assert result.seat_clicked is True
    assert result.reservation_clicked is False
    assert result.reservation_requested_at is None
    assert result.confirmation_correlation_seats == ()
    assert session.correlation_calls == 0
    assert session.closed == 1
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE


@pytest.mark.asyncio
async def test_reservation_reauthenticates_in_a_fresh_context_when_reused_probe_is_logged_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    stale = _ReservationSession()
    fresh = _ReservationSession()
    factory = _SequenceReservationFactory(stale, fresh)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True
    stale.authenticated = False

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert stale.probe_count == 1
    assert stale.closed == 1
    assert "reserve" not in stale.events
    assert fresh.events.count("authenticate") == 1
    assert fresh.events.count("reserve") == 1
    await client.close()


@pytest.mark.asyncio
async def test_reservation_probe_source_unavailable_uses_one_fresh_auth_before_click(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ProbeUnavailableSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise BrowserSourceUnavailable("session_keepalive")

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    stale = _ProbeUnavailableSession()
    fresh = _ReservationSession()
    factory = _SequenceReservationFactory(stale, fresh)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True
    observed_progress: list[KorailReservationProgress] = []

    result = await client.reserve_once(_request(), on_progress=observed_progress.append)

    assert result.outcome is KorailReservationOutcome.PAYMENT_REQUIRED
    assert stale.probe_count == 1
    assert stale.closed == 1
    assert "reserve" not in stale.events
    assert fresh.events.count("authenticate") == 1
    assert fresh.events.count("reserve") == 1
    assert factory.calls == 2
    assert [progress.stage for progress in observed_progress] == ["authenticated_session_ready"]
    await client.close()


@pytest.mark.asyncio
async def test_reservation_probe_source_unavailable_fresh_auth_failure_stays_no_click(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ProbeUnavailableSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise BrowserSourceUnavailable("session_keepalive")

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    stale = _ProbeUnavailableSession()
    fresh = _ReservationSession(authenticated=False)
    factory = _SequenceReservationFactory(stale, fresh)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True
    observed_progress: list[KorailReservationProgress] = []

    result = await client.reserve_once(_request(), on_progress=observed_progress.append)

    assert result.outcome is KorailReservationOutcome.AUTH_REQUIRED
    assert result.reason == "authentication_required"
    assert result.seat_clicked is False
    assert result.reservation_clicked is False
    assert observed_progress == []
    assert stale.probe_count == 1
    assert stale.closed == 1
    assert "reserve" not in stale.events
    assert fresh.events.count("authenticate") == 1
    assert "reserve" not in fresh.events
    assert fresh.closed == 1
    assert factory.calls == 2
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.AUTH_REQUIRED


@pytest.mark.asyncio
async def test_reservation_probe_source_unavailable_does_not_retry_failed_fresh_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ProbeUnavailableSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise BrowserSourceUnavailable("session_keepalive")

    class _FreshAuthUnavailableSession(_ReservationSession):
        async def ensure_authenticated(self, _credential: KorailCredentialInput) -> bool:
            self.events.append("authenticate")
            raise BrowserSourceUnavailable("session_keepalive")

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    stale = _ProbeUnavailableSession()
    fresh = _FreshAuthUnavailableSession()
    factory = _SequenceReservationFactory(stale, fresh)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == "source_unavailable:session_keepalive"
    assert result.seat_clicked is False
    assert result.reservation_clicked is False
    assert stale.closed == 1
    assert fresh.events == ["open", "authenticate"]
    assert fresh.closed == 1
    assert factory.calls == 2
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE


@pytest.mark.parametrize(
    "probe_error",
    [
        BrowserProtectionDetected(stage="session_keepalive"),
        BrowserRateLimited(),
    ],
    ids=["protection", "rate-limit"],
)
@pytest.mark.asyncio
async def test_reservation_probe_restriction_never_starts_fresh_auth(
    monkeypatch: pytest.MonkeyPatch,
    probe_error: Exception,
) -> None:
    class _RestrictedProbeSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise probe_error

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _RestrictedProbeSession()
    factory = _SequenceReservationFactory(session)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PROVIDER_BLOCKED
    assert result.seat_clicked is False
    assert result.reservation_clicked is False
    assert session.probe_count == 1
    assert "reserve" not in session.events
    assert session.closed == 1
    assert factory.calls == 1
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.BLOCKED


@pytest.mark.asyncio
async def test_reservation_protection_verdict_advances_the_ladder_only_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ProtectedProbeSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise BrowserProtectionDetected(stage="session_keepalive")

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    hold = MemoryProviderCooldown(protection_seconds=90)
    session = _ProtectedProbeSession()
    factory = _SequenceReservationFactory(session)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
        provider_cooldown=hold,
    )
    assert await client.verify_credentials(_request().credential) is True

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.PROVIDER_BLOCKED
    # Review r2 (t_cedde08c): the probe publish (auth actor) and this attempt's
    # handler publish describe one official verdict. reserve_once binds one
    # provider_call_id, so one attempt advances exactly one ladder rung (6h)
    # instead of walking 6h->12h inside a single reservation.
    with pytest.raises(ProviderCooldownDeferred) as caught:
        await hold.check()
    assert (caught.value.reason, caught.value.retry_after_seconds) == (
        "provider_access_restricted",
        21_600,
    )


@pytest.mark.asyncio
async def test_reservation_probe_cancellation_never_starts_fresh_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _CancelledProbeSession(_ReservationSession):
        async def probe_authenticated_session(self) -> bool:
            self.probe_count += 1
            raise asyncio.CancelledError

    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _CancelledProbeSession()
    factory = _SequenceReservationFactory(session)
    client = PydollKorailBrowserClient(
        session_factory=factory,  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )
    assert await client.verify_credentials(_request().credential) is True

    with pytest.raises(asyncio.CancelledError):
        await client.reserve_once(_request())

    assert session.probe_count == 1
    assert "reserve" not in session.events
    assert session.closed == 1
    assert factory.calls == 1
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE


@pytest.mark.asyncio
async def test_cancellation_during_post_click_correlation_still_discards_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _BlockingCorrelationSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )

    reservation = asyncio.create_task(client.reserve_once(_request()))
    await asyncio.wait_for(session.correlation_started.wait(), timeout=1)
    reservation.cancel()

    with pytest.raises(asyncio.CancelledError):
        await reservation

    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE
    assert session.closed == 1


@pytest.mark.asyncio
async def test_unexpected_post_click_error_preserves_progress_then_discards_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _ProgressThenUnexpectedErrorSession()
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
        session_reuse_ttl_seconds=60,
        session_reuse_max_searches=5,
    )

    result = await client.reserve_once(_request())

    assert result.outcome is KorailReservationOutcome.FAILED
    assert result.reason == "browser_error:reserve_once"
    assert result.reservation_clicked is True
    assert result.reservation_requested_at == session.progress[2].occurred_at
    assert result.confirmation_correlation_seats == (
        KorailReservedSeat(car_number="4", seat_number="7A"),
    )
    assert client._active_session is None
    assert client.session_snapshot().state is KorailSessionActorState.STALE
    assert session.closed == 1


@pytest.mark.asyncio
async def test_reservation_does_not_expose_an_unsafe_source_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identity_guard(
        _session: object,
        _request: KorailReservationRequest,
        _stage: str,
    ) -> None:
        return None

    monkeypatch.setattr(
        PydollKorailBrowserClient,
        "_assert_reservation_identity",
        staticmethod(identity_guard),
    )
    session = _ProgressThenSourceUnavailableSession(
        error_stage="credential=fixture-password",
    )
    client = PydollKorailBrowserClient(
        session_factory=lambda *_args: _ReservationContext(session),  # type: ignore[arg-type]
    )

    result = await client.reserve_once(_request())

    assert result.reason == "source_unavailable:reserve_once"
    assert "fixture-password" not in result.reason


def test_browser_keeps_reservation_contract_compatibility_exports() -> None:
    assert browser_module.KorailReservationSeatClass is (
        reservation_actor_module.KorailReservationSeatClass
    )
    assert (
        browser_module.KorailReservationOutcome is reservation_actor_module.KorailReservationOutcome
    )
    assert (
        browser_module.KorailReservationRequest is reservation_actor_module.KorailReservationRequest
    )
    assert (
        browser_module.KorailReservationResult is reservation_actor_module.KorailReservationResult
    )


def test_reservation_actor_has_no_facade_or_peer_actor_dependencies() -> None:
    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_sidecar"
        / "pydoll"
        / "reservation_actor.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert imported_modules.isdisjoint(
        {
            "korail_pydoll_browser",
            "korail_pydoll_confirmation_reader",
            "korail_pydoll_http_replay",
            "korail_pydoll_page_safety",
            "korail_pydoll_search_actor",
        }
    )


def _reservation_target_request() -> KorailReservationRequest:
    return KorailReservationRequest(
        origin="대전",
        destination="서울",
        travel_date=date(2026, 12, 8),
        train_number="118",
        train_type="KTX",
        departure_time=time(6, 35),
        arrival_time=time(7, 49),
        seat_class=KorailReservationSeatClass.SPECIAL,
        credential=KorailCredentialInput(
            login_id="fixture-account",
            password="fixture-password",
            version="credential-v1",
        ),
    )


def _reservation_target_snapshot(route_text: str) -> PydollPageSnapshot:
    return PydollPageSnapshot(
        body_text="KORAIL 예약 목록",
        rows=(
            PydollTrainRow(
                kind_text="KTX 118",
                train_number="0118",
                route_text=route_text,
                seats=(
                    PydollSeatBox("예약 가능", frozenset()),
                    PydollSeatBox("매진", frozenset()),
                ),
            ),
        ),
    )


def test_unique_reservation_target_accepts_per_station_route_heading() -> None:
    # 코레일이 2026-12부터 목록의 시각을 각 역에 첨부한다: "대전(06:35) → 서울(07:49)".
    assert (
        has_unique_reservation_target(
            _reservation_target_snapshot("대전(06:35) → 서울(07:49) 소요시간: 1시간 14분"),
            _reservation_target_request(),
        )
        is True
    )


def test_unique_reservation_target_keeps_legacy_route_heading_matching() -> None:
    assert (
        has_unique_reservation_target(
            _reservation_target_snapshot("대전 → 서울(06:35 ~ 07:49) 소요시간: 1시간 14분"),
            _reservation_target_request(),
        )
        is True
    )
