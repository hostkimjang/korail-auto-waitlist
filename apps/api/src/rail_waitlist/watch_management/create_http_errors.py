"""Translate watch-creation rejections into the stable HTTP conflict bodies.

The create owner raises domain exceptions; both HTTP surfaces (the feature router
and the legacy services facade) must produce the same machine-readable detail, so
the translation lives once here. Watch command errors stay in their own surfaces.
"""

from __future__ import annotations

from fastapi import HTTPException

from .create_application import (
    WatchCreateForbidden,
    WatchCreateProviderProtectionHalted,
    WatchCreateValidationError,
    WatchRegistrationEvidenceExpired,
)
from .schemas import ProviderProtectionConflictDetail, RegistrationEvidenceConflictDetail

WATCH_CREATE_HTTP_ERRORS: tuple[type[RuntimeError], ...] = (
    WatchCreateForbidden,
    WatchCreateProviderProtectionHalted,
    WatchCreateValidationError,
    WatchRegistrationEvidenceExpired,
)


def watch_create_http_exception(error: RuntimeError) -> HTTPException:
    if isinstance(error, WatchCreateForbidden):
        return HTTPException(403, str(error))
    if isinstance(error, WatchCreateProviderProtectionHalted):
        conflict = ProviderProtectionConflictDetail(
            provider=error.provider,
            message=str(error),
        )
        return HTTPException(status_code=409, detail=conflict.model_dump())
    if isinstance(error, WatchCreateValidationError):
        return HTTPException(422, str(error))
    if isinstance(error, WatchRegistrationEvidenceExpired):
        evidence_conflict = RegistrationEvidenceConflictDetail(
            reason="expired",
            message=str(error),
        )
        return HTTPException(status_code=409, detail=evidence_conflict.model_dump())
    raise error
