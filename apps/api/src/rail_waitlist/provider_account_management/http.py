from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..database import get_session
from ..domain import Provider
from .application import (
    ProviderAccountGenerationConflict,
    delete_provider_account,
    get_next_provider_credential_version,
    list_provider_accounts,
    upsert_provider_account,
)
from .contracts import ProviderCredentials
from .login_verification import ProviderLoginVerificationOutcome
from .schemas import (
    RailProviderAccountRead,
    RailProviderAccountUpsert,
    RailProviderLoginGateRead,
    RailProviderRuntimeStatusRead,
)

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_admin)])
LOGGER = logging.getLogger(__name__)
Session = Annotated[AsyncSession, Depends(get_session)]
ProviderAccountPath = Literal[Provider.KORAIL, Provider.SRT]


@router.get("/provider-accounts", response_model=list[RailProviderAccountRead])
async def provider_accounts_list(
    response: Response,
    session: Session,
) -> list[RailProviderAccountRead]:
    response.headers["Cache-Control"] = "no-store"
    return await list_provider_accounts(session)


@router.get(
    "/provider-runtime-status",
    response_model=list[RailProviderRuntimeStatusRead],
)
async def provider_runtime_status(
    request: Request,
    response: Response,
) -> list[RailProviderRuntimeStatusRead]:
    """Expose only process-local session telemetry and sanitized startup outcomes."""

    response.headers["Cache-Control"] = "no-store"
    registry = request.app.state.provider_runtime_prewarm_registry
    # The session manager's clocks are event-loop times on this same loop.
    now = asyncio.get_running_loop().time()
    results: list[RailProviderRuntimeStatusRead] = []
    for provider in (Provider.KORAIL, Provider.SRT):
        protection_halted, next_login_attempt_seconds = registry.login_wait(provider, now)
        gate = registry.login_gate(provider, now)
        login_gate = (
            RailProviderLoginGateRead(
                gate=gate.gate,
                reason=gate.reason,
                remaining_seconds=gate.remaining_seconds,
                provider_call_id=gate.provider_call_id,
            )
            if gate is not None
            else None
        )
        outcome = registry.outcome_for(provider)
        try:
            snapshot = await request.app.state.provider_login_verifier.session_snapshot(provider)
            if (
                provider is Provider.KORAIL
                and outcome in {None, "authenticated"}
                and not registry.has_current_session_evidence(snapshot)
            ):
                outcome = "not_checked"
            results.append(
                RailProviderRuntimeStatusRead(
                    provider=provider,
                    state=snapshot.state.value,
                    credential_generation=snapshot.credential_generation,
                    created_age_seconds=snapshot.created_age_seconds,
                    last_verified_age_seconds=snapshot.last_verified_age_seconds,
                    last_used_age_seconds=snapshot.last_used_age_seconds,
                    local_reuse_remaining_seconds=snapshot.local_reuse_remaining_seconds,
                    locally_reusable=snapshot.locally_reusable,
                    prewarm_outcome=outcome,
                    protection_halted=protection_halted,
                    next_login_attempt_seconds=next_login_attempt_seconds,
                    login_gate=login_gate,
                )
            )
        except Exception:  # noqa: BLE001 -- provider exceptions must remain redacted.
            results.append(
                RailProviderRuntimeStatusRead(
                    provider=provider,
                    state="stale",
                    locally_reusable=False,
                    prewarm_outcome=(
                        "not_checked"
                        if provider is Provider.KORAIL and outcome in {None, "authenticated"}
                        else outcome
                    ),
                    protection_halted=protection_halted,
                    next_login_attempt_seconds=next_login_attempt_seconds,
                    # The gate lives only in this process, so a dead adapter snapshot
                    # must not hide the reason login is deferred (t_8754df0e).
                    login_gate=login_gate,
                )
            )
    return results


@router.put("/provider-accounts/{provider}", response_model=RailProviderAccountRead)
async def provider_accounts_upsert(
    provider: ProviderAccountPath,
    data: RailProviderAccountUpsert,
    request: Request,
    response: Response,
    session: Session,
) -> RailProviderAccountRead:
    response.headers["Cache-Control"] = "no-store"
    verified_credential_version = await get_next_provider_credential_version(session, provider)
    # Do not retain a read transaction while the external login verification is in progress.
    # The upsert below re-reads under a row lock and compares this generation before writing.
    await session.rollback()
    verification = await request.app.state.provider_login_verifier.verify(
        provider,
        ProviderCredentials(
            login_method=data.login_method,
            login_id=data.login_id,
            password=data.password.get_secret_value(),
            credential_version=verified_credential_version,
        ),
    )
    if not verification.authenticated:
        if verification.failure_kind == "provider_cooldown":
            raise HTTPException(
                503,
                "철도사 재시도 대기 중입니다. 로그인 확인과 계정 저장을 실행하지 않았습니다.",
                headers={
                    "Cache-Control": "no-store",
                    "Retry-After": str(verification.retry_after_seconds),
                },
            )
        details = {
            ProviderLoginVerificationOutcome.INVALID_IDENTIFIER: (
                422,
                "선택한 로그인 방식과 계정 정보 형식을 확인해 주세요.",
            ),
            ProviderLoginVerificationOutcome.AUTH_REQUIRED: (
                422,
                "철도사 로그인에 실패했습니다. 계정 정보와 로그인 방식을 확인해 주세요.",
            ),
            ProviderLoginVerificationOutcome.PROVIDER_BLOCKED: (
                503,
                "철도사가 현재 로그인 확인을 제한했습니다. 잠시 후 직접 다시 시도해 주세요.",
            ),
            ProviderLoginVerificationOutcome.FAILED: (
                503,
                "철도사 로그인 확인 응답을 받지 못했습니다. 계정은 저장되지 않았습니다.",
            ),
        }
        status_code, detail = details.get(
            verification.outcome,
            (503, "철도사 로그인 확인을 완료하지 못했습니다."),
        )
        raise HTTPException(status_code, detail)
    try:
        return await upsert_provider_account(
            session,
            provider,
            data,
            verified_credential_version=verified_credential_version,
        )
    except ProviderAccountGenerationConflict:
        raise HTTPException(
            409,
            "철도 계정이 로그인 확인 중 변경되었습니다. 다시 시도해 주세요.",
        ) from None


@router.delete("/provider-accounts/{provider}", status_code=204)
async def provider_accounts_delete(
    provider: ProviderAccountPath,
    request: Request,
    response: Response,
    session: Session,
) -> Response:
    await delete_provider_account(session, provider)
    if provider == Provider.KORAIL:
        # The Redis gates paced submissions of the credentials just removed; keeping
        # them would hold the next fresh save at 503 for up to 24 hours. A reset
        # failure must not undo the unlink, so it is logged and swallowed.
        cooldown = getattr(request.app.state, "korail_provider_cooldown", None)
        if cooldown is not None:
            try:
                await cooldown.reset_account_gates()
            except Exception:  # noqa: BLE001 -- pacing reset is best-effort by design.
                LOGGER.warning("KORAIL provider gate reset failed after unlink")
    response.headers["Cache-Control"] = "no-store"
    response.status_code = 204
    return response
