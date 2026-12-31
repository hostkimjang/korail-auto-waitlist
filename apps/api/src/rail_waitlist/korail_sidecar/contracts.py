from __future__ import annotations

from datetime import date, datetime
from datetime import time as clock_time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from ..reservations.provider_confirmation.contracts import (
    ReservationConfirmationDiagnosticCode,
)

KorailReservationSeatClassValue = Literal["general", "special"]
KorailLoginMethodValue = Literal["membership_number", "email", "phone"]
ProviderCooldownReasonValue = Literal[
    "provider_unavailable", "provider_access_restricted", "cooldown_store_unavailable"
]
KorailReservationOutcomeValue = Literal[
    "payment_required",
    "auth_required",
    "consent_required",
    "action_required",
    "provider_blocked",
    "unavailable",
    "failed",
]
KorailReservationProgressStageValue = Literal[
    "authenticated_session_ready",
    "target_rechecked",
    "seat_selected",
    "reservation_requested",
]
KorailConfirmationPurposeValue = Literal[
    "initial",
    "payment_follow_up",
    "unknown_result_follow_up",
]
KorailLoginVerificationOutcomeValue = Literal[
    "authenticated",
    "auth_required",
    "provider_blocked",
    "failed",
]
KorailSessionActorStateValue = Literal[
    "cold",
    "authenticating",
    "ready",
    "stale",
    "auth_required",
    "blocked",
]


class _InternalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KorailCredentialRequest(_InternalModel):
    login_method: KorailLoginMethodValue = "membership_number"
    login_id: SecretStr = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=256)
    version: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")


class KorailLoginVerifyRequest(_InternalModel):
    credential: KorailCredentialRequest
    # Background checks only: how long a new credential submission must still wait
    # because the main API holds seat queries. The session check itself runs.
    submission_hold_seconds: int | None = Field(default=None, strict=True, ge=1, le=86400)


class KorailLoginVerifyResult(_InternalModel):
    outcome: KorailLoginVerificationOutcomeValue
    failure_kind: Literal["provider_submission_failed", "provider_cooldown"] | None = None
    retry_after_seconds: int | None = Field(default=None, strict=True, ge=1, le=86400)
    cooldown_reason: ProviderCooldownReasonValue | None = None
    background_submission_blocked: Literal[True] | None = None
    submission_dispatched: bool | None = Field(default=None, strict=True)
    browser_launch_failed: Literal[True] | None = None

    @model_validator(mode="after")
    def validate_submission_failure(self) -> KorailLoginVerifyResult:
        if self.background_submission_blocked is not None and self.outcome != "provider_blocked":
            raise ValueError("background submission protection requires a blocked outcome")
        if self.browser_launch_failed is not None and self.outcome != "failed":
            raise ValueError("browser launch failure requires a failed outcome")
        if self.failure_kind is None:
            if self.retry_after_seconds is not None or self.cooldown_reason is not None:
                raise ValueError("login retry requires a classified failure")
        elif self.outcome != "failed" or self.retry_after_seconds is None:
            raise ValueError("login failure requires a failed outcome and retry interval")
        elif self.failure_kind == "provider_submission_failed":
            if not 300 <= self.retry_after_seconds <= 900 or self.cooldown_reason is not None:
                raise ValueError("invalid submission failure interval or reason")
        elif self.cooldown_reason is None:
            raise ValueError("provider cooldown requires a closed reason")
        return self


class KorailSessionStateResult(_InternalModel):
    state: KorailSessionActorStateValue
    credential_generation: str | None = None
    created_age_seconds: float | None = Field(default=None, ge=0)
    last_verified_age_seconds: float | None = Field(default=None, ge=0)
    last_used_age_seconds: float | None = Field(default=None, ge=0)
    local_reuse_remaining_seconds: float | None = Field(default=None, ge=0)
    locally_reusable: bool


class KorailReservedSeat(_InternalModel):
    car_number: str = Field(min_length=1, max_length=10, pattern=r"^[0-9]+$")
    seat_number: str = Field(min_length=2, max_length=10, pattern=r"^[0-9]+[A-D]$")


class KorailReservationConfirmationRequest(_InternalModel):
    attempt_id: str = Field(min_length=1, max_length=100)
    candidate_id: str = Field(min_length=1, max_length=100)
    train_number: str = Field(min_length=1, max_length=5, pattern=r"^[0-9]+$")
    origin: str = Field(min_length=1, max_length=40)
    destination: str = Field(min_length=1, max_length=40)
    departure_at: datetime
    arrival_at: datetime | None = None
    seat_class: Literal["standard", "first"]
    passenger_count: Literal[1]
    credential_version: int = Field(ge=1)
    purpose: KorailConfirmationPurposeValue = "initial"
    reserved_seats: list[KorailReservedSeat] = Field(default_factory=list, max_length=1)
    confirmation_correlation_seats: list[KorailReservedSeat] = Field(
        default_factory=list,
        max_length=1,
    )

    @field_validator("departure_at", "arrival_at")
    @classmethod
    def require_aware_departure(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("reservation times must include a timezone")
        return value

    @model_validator(mode="after")
    def require_distinct_route(self) -> KorailReservationConfirmationRequest:
        if self.origin.strip() == self.destination.strip():
            raise ValueError("origin and destination must differ")
        if self.arrival_at is not None and self.arrival_at <= self.departure_at:
            raise ValueError("arrival_at must be later than departure_at")
        if self.purpose == "initial" and (
            self.reserved_seats or self.confirmation_correlation_seats
        ):
            raise ValueError("initial confirmation cannot carry seat identity")
        if self.purpose == "payment_follow_up" and self.confirmation_correlation_seats:
            raise ValueError("payment follow-up cannot carry uncertain correlation seats")
        if self.purpose == "unknown_result_follow_up" and self.reserved_seats:
            raise ValueError("unknown result follow-up cannot carry confirmed reserved seats")
        return self


class KorailReservationConfirmationResult(_InternalModel):
    outcome: Literal[
        "confirmed_payment_required",
        "confirmed_paid",
        "not_found",
        "auth_required",
        "provider_blocked",
        "inconclusive",
    ]
    diagnostic_code: ReservationConfirmationDiagnosticCode | None = None
    source: Literal[
        "korail-same-session-detail",
        "korail-reservation-list",
        "korail-issued-ticket-list",
    ]
    observed_at: datetime
    payment_deadline: datetime | None = None
    official_handoff_url: str | None = None

    @field_validator("observed_at", "payment_deadline")
    @classmethod
    def require_aware_confirmation_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("confirmation times must include a timezone")
        return value

    @model_validator(mode="after")
    def require_confirmed_handoff_fields(self) -> KorailReservationConfirmationResult:
        if (self.outcome == "inconclusive") != (self.diagnostic_code is not None):
            raise ValueError("only inconclusive confirmation requires a diagnostic code")
        confirmed = self.outcome == "confirmed_payment_required"
        if confirmed != (self.official_handoff_url is not None):
            raise ValueError("only confirmed payment holds may contain a handoff URL")
        if not confirmed and self.payment_deadline is not None:
            raise ValueError("only confirmed payment holds may contain a payment deadline")
        if self.outcome == "confirmed_paid" and self.source != "korail-issued-ticket-list":
            raise ValueError("confirmed paid requires issued-ticket evidence")
        return self


class KorailReserveOnceRequest(_InternalModel):
    origin: str = Field(min_length=1, max_length=40)
    destination: str = Field(min_length=1, max_length=40)
    travel_date: date
    train_number: str = Field(min_length=1, max_length=5, pattern=r"^[0-9]+$")
    train_type: str | None = Field(default=None, min_length=1, max_length=40)
    departure_time: clock_time
    arrival_time: clock_time
    seat_class: KorailReservationSeatClassValue
    credential: KorailCredentialRequest

    @field_validator("origin", "destination")
    @classmethod
    def normalize_station(cls, value: str) -> str:
        normalized = " ".join(value.split()).removesuffix("역")
        if not normalized:
            raise ValueError("station cannot be blank")
        return normalized

    @field_validator("train_type")
    @classmethod
    def normalize_train_type(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("train_type cannot be blank")
        return normalized

    @model_validator(mode="after")
    def validate_route_and_times(self) -> KorailReserveOnceRequest:
        if self.origin == self.destination:
            raise ValueError("origin and destination must differ")
        if self.departure_time == self.arrival_time:
            raise ValueError("departure_time and arrival_time must differ")
        return self


class KorailReserveOnceResult(_InternalModel):
    outcome: KorailReservationOutcomeValue
    reason: str = Field(min_length=1, max_length=100)
    seat_clicked: bool = Field(strict=True)
    reservation_clicked: bool = Field(strict=True)
    failure_kind: Literal["provider_cooldown"] | None = None
    retry_after_seconds: int | None = Field(default=None, strict=True, ge=1, le=86400)
    cooldown_reason: ProviderCooldownReasonValue | None = None
    session_ready_at: datetime | None = None
    target_rechecked_at: datetime | None = None
    seat_selected_at: datetime | None = None
    reservation_requested_at: datetime | None = None
    reserved_seats: list[KorailReservedSeat] = Field(default_factory=list, max_length=1)
    confirmation_correlation_seats: list[KorailReservedSeat] = Field(
        default_factory=list,
        max_length=1,
    )

    @field_validator(
        "session_ready_at",
        "target_rechecked_at",
        "seat_selected_at",
        "reservation_requested_at",
    )
    @classmethod
    def require_aware_progress_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("reservation progress times must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_progress_evidence(self) -> KorailReserveOnceResult:
        if self.failure_kind is None:
            if self.retry_after_seconds is not None or self.cooldown_reason is not None:
                raise ValueError("reservation cooldown requires a classified failure")
        elif (
            self.outcome != "failed"
            or self.reason != "provider_cooldown"
            or self.retry_after_seconds is None
            or self.cooldown_reason is None
            or self.seat_clicked
            or self.reservation_clicked
            or any(
                value is not None
                for value in (
                    self.session_ready_at,
                    self.target_rechecked_at,
                    self.seat_selected_at,
                    self.reservation_requested_at,
                )
            )
            or self.reserved_seats
            or self.confirmation_correlation_seats
        ):
            raise ValueError("provider cooldown must precede reservation execution")
        if self.seat_selected_at is not None and not self.seat_clicked:
            raise ValueError("seat_selected_at requires seat_clicked")
        if self.reservation_requested_at is not None and not self.reservation_clicked:
            raise ValueError("reservation_requested_at requires reservation_clicked")
        times = [
            value
            for value in (
                self.session_ready_at,
                self.target_rechecked_at,
                self.seat_selected_at,
                self.reservation_requested_at,
            )
            if value is not None
        ]
        if times != sorted(times):
            raise ValueError("reservation progress times must be chronological")
        seat_keys = [(seat.car_number, seat.seat_number) for seat in self.reserved_seats]
        if len(seat_keys) != len(set(seat_keys)):
            raise ValueError("reserved_seats must contain unique car and seat pairs")
        unknown_with_exact_post_request_seat = (
            self.outcome
            in {
                "auth_required",
                "provider_blocked",
                "consent_required",
                "action_required",
                "failed",
            }
            and self.reservation_clicked
            and self.reservation_requested_at is not None
        )
        if self.outcome != "payment_required" and self.reserved_seats:
            raise ValueError("only payment_required can contain reserved seats")
        if self.confirmation_correlation_seats and not unknown_with_exact_post_request_seat:
            raise ValueError(
                "correlation seats require a post-request ambiguous reservation result"
            )
        if self.outcome == "payment_required" and self.confirmation_correlation_seats:
            raise ValueError("payment_required cannot contain uncertain correlation seats")
        return self


class KorailReserveProgressFrame(_InternalModel):
    type: Literal["progress"] = "progress"
    stage: KorailReservationProgressStageValue
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def require_aware_progress_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reservation progress times must include a timezone")
        return value


class KorailReserveResultFrame(_InternalModel):
    type: Literal["result"] = "result"
    result: KorailReserveOnceResult
