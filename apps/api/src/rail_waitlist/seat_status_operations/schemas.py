from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from ..schema_base import ApiModel

SeatStatusCooldownCause = Literal[
    "provider_access_restricted",
    "source_unavailable",
]

_TIMER_REVISION = r"^[0-9a-f]{32}$"


class ResetQueryTimer(ApiModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=_TIMER_REVISION, strict=True)


class SeatStatusSourceStatus(ApiModel):
    """Current in-memory/Redis hold only; it is distinct from worker provider circuits."""

    provider: Literal["korail", "srt"]
    source: Literal["korail_browser", "srt_live"]
    state: Literal["ready", "cooldown"]
    cause: SeatStatusCooldownCause | None = None
    retry_after_seconds: int | None = Field(default=None, ge=1)
    cooldown_scope: Literal["seat_query", "shared"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reset_revision: str | None = Field(
        default=None, pattern=_TIMER_REVISION, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def require_cooldown_details(self) -> SeatStatusSourceStatus:
        if self.reset_revision is not None and not (
            self.provider == "korail"
            and self.source == "korail_browser"
            and self.state == "cooldown"
            and self.cause == "provider_access_restricted"
            and self.cooldown_scope == "seat_query"
        ):
            raise ValueError("only the KORAIL app query timer can have a reset revision")
        if self.state == "ready":
            if any(
                value is not None
                for value in (self.cause, self.retry_after_seconds, self.cooldown_scope)
            ):
                raise ValueError("ready seat status source cannot expose cooldown details")
            return self
        if self.cooldown_scope == "shared" and self.provider != "korail":
            raise ValueError("only KORAIL has a shared admission hold")
        if self.cause is None or self.retry_after_seconds is None:
            raise ValueError("cooldown seat status source requires cause and retry_after_seconds")
        return self
