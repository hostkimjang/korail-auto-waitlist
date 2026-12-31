from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from datetime import time as clock_time
from zoneinfo import ZoneInfo

from ..domain import Provider, SeatClass, SeatObservationStatus
from ..korail_sidecar.browser_contracts import (
    SOURCE_NAME,
    BrowserSeatSearchRequest,
    BrowserSeatSearchResult,
)
from ..observations.contracts import (
    GroupedSeatObservationRequest,
    SeatObservationRequest,
    SeatObservationResult,
)

__all__ = (
    "build_observation_search_request",
    "project_observation_result",
)

KOREA = ZoneInfo("Asia/Seoul")


def build_observation_search_request(
    request: SeatObservationRequest,
    *,
    enabled: bool,
    origin: str,
    destination: str,
    select_departure_from: Callable[[datetime, datetime], clock_time | None],
) -> BrowserSeatSearchRequest | None:
    """Build one service-day query only for a supported exact observation."""
    if not enabled:
        return None
    if request.provider != Provider.KORAIL or request.passenger_count != 1:
        return None
    if request.seat_class not in {SeatClass.STANDARD, SeatClass.FIRST}:
        return None

    local_departure = request.departure_at.astimezone(KOREA)
    departures: tuple[tuple[str, clock_time], ...] = ()
    if isinstance(request, GroupedSeatObservationRequest):
        if (request.train_number, request.departure_at) not in request.departures:
            return None
        # The existing full-day query is also the fallback for legacy identifiers.
        if len(request.departures) <= 300 and all(
            number.isascii()
            and number.isdigit()
            and at.tzinfo is not None
            and at.astimezone(KOREA).date() == local_departure.date()
            and not (at.second or at.microsecond)
            for number, at in request.departures
        ):
            departures = tuple(
                (number, at.astimezone(KOREA).time()) for number, at in request.departures
            )
    earliest = min((at for _, at in departures), default=local_departure.time())
    departure_from = select_departure_from(
        local_departure.replace(hour=earliest.hour, minute=0, second=0, microsecond=0),
        local_departure.replace(hour=23, minute=59, second=59, microsecond=0),
    )
    if departure_from is None:
        return None
    if departures:
        # Bound only watch searches. Timetables still include coupled services
        # which can be absent from a later official search window.
        departure_from = max(departure_from, clock_time(earliest.hour))
        if local_departure.time() < departure_from:
            return None
        departures = tuple(item for item in departures if item[1] >= departure_from)
    return BrowserSeatSearchRequest(
        origin=origin,
        destination=destination,
        travel_date=local_departure.date(),
        departure_from=departure_from,
        departure_to=clock_time(23, 59, 59),
        passenger_count=request.passenger_count,
        watch_targets=departures,
    )


def project_observation_result(
    request: SeatObservationRequest,
    result: BrowserSeatSearchResult,
    *,
    normalize_train_number: Callable[[object], str],
    cache_ttl_seconds: int,
) -> list[SeatObservationResult] | None:
    """Project one exact train/time/class match without broadening provider evidence."""
    local_departure = request.departure_at.astimezone(KOREA)
    identity = (
        normalize_train_number(request.train_number),
        local_departure.strftime("%Y%m%d%H%M%S"),
    )
    snapshot = next(
        (
            item
            for item in result.trains
            if (
                normalize_train_number(item.train_number),
                item.departure_at.astimezone(KOREA).strftime("%Y%m%d%H%M%S"),
            )
            == identity
        ),
        None,
    )
    if snapshot is None:
        return None

    status = SeatObservationStatus(
        snapshot.standard if request.seat_class == SeatClass.STANDARD else snapshot.first
    )
    freshness_seconds = max(0, min(cache_ttl_seconds, 30))
    return [
        SeatObservationResult(
            seat_class=request.seat_class,
            status=status,
            source=SOURCE_NAME,
            observed_at=result.observed_at,
            fresh_until=result.observed_at + timedelta(seconds=freshness_seconds),
            delay_minutes=snapshot.expected_delay_minutes,
        )
    ]
