from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response

from ..auth import require_admin
from ..korail_sidecar.provider_cooldown import ProviderCooldown as AdmissionCooldown
from ..korail_sidecar.provider_cooldown import ProviderCooldownDeferred
from ..seat_status_cooldown import (
    KORAIL_BROWSER_COOLDOWN_KEY,
    KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY,
    SRT_COOLDOWN_KEY,
    ProviderCooldown,
)
from .schemas import SeatStatusSourceStatus

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_admin)])

CooldownScope = Literal["seat_query", "shared"]


@router.get("/seat-status/status", response_model=list[SeatStatusSourceStatus])
async def seat_status_sources(
    request: Request,
    response: Response,
) -> list[SeatStatusSourceStatus]:
    """Expose every hold that prevents seat I/O, including authentication protection."""
    response.headers["Cache-Control"] = "no-store"
    cooldown_store = request.app.state.seat_status_cooldown_store
    korail_outage, korail_cooldown, srt_cooldown, admission = await asyncio.gather(
        cooldown_store.get(KORAIL_BROWSER_OUTAGE_COOLDOWN_KEY),
        cooldown_store.get(KORAIL_BROWSER_COOLDOWN_KEY),
        cooldown_store.get(SRT_COOLDOWN_KEY),
        _korail_admission_cooldown(request),
    )
    korail_admission, admission_scope = admission
    korail_active = max(
        (item for item in (korail_admission, korail_outage, korail_cooldown) if item is not None),
        key=lambda item: (
            item.retry_after_seconds,
            item.reason == "provider_access_restricted",
        ),
        default=None,
    )
    return [
        _seat_status_source_status(
            "korail",
            "korail_browser",
            korail_active,
            scope=admission_scope if korail_active is korail_admission else "seat_query",
        ),
        _seat_status_source_status("srt", "srt_live", srt_cooldown),
    ]


async def _korail_admission_cooldown(
    request: Request,
) -> tuple[ProviderCooldown | None, CooldownScope]:
    """Read the seat-query hold. Logins keep their own hold since 1.5.32.

    Only an unreadable store stops both, because neither can rule out a hold.
    """
    if not request.app.state.korail_browser_seat_source.enabled:
        return None, "seat_query"
    cooldown: AdmissionCooldown = request.app.state.korail_provider_cooldown
    try:
        await cooldown.check("query")
    except ProviderCooldownDeferred as error:
        return ProviderCooldown(
            reason=(
                "provider_access_restricted"
                if error.reason == "provider_access_restricted"
                else "source_unavailable"
            ),
            retry_after_seconds=error.retry_after_seconds,
        ), ("shared" if error.reason == "cooldown_store_unavailable" else "seat_query")
    return None, "seat_query"


def _seat_status_source_status(
    provider: Literal["korail", "srt"],
    source: Literal["korail_browser", "srt_live"],
    cooldown: ProviderCooldown | None,
    *,
    scope: CooldownScope = "seat_query",
) -> SeatStatusSourceStatus:
    if cooldown is None:
        return SeatStatusSourceStatus(
            provider=provider,
            source=source,
            state="ready",
        )
    return SeatStatusSourceStatus(
        provider=provider,
        source=source,
        state="cooldown",
        cause=cooldown.reason,
        retry_after_seconds=cooldown.retry_after_seconds,
        cooldown_scope=scope,
    )
