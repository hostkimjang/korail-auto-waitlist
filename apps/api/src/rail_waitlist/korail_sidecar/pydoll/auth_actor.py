"""Own the reusable authenticated KORAIL Pydoll session lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import sys
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from ...provider_call_context import (
    bind_provider_call_id as _bind_provider_call_id,
)
from ...provider_call_context import (
    new_log_id as _new_log_id,
)
from ..browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from ..browser_service_availability import BrowserProviderUnavailable
from ..provider_cooldown import ProviderCooldown, ProviderCooldownDeferred
from .auth_contracts import (
    KorailCredentialInput as ContractKorailCredentialInput,
)
from .auth_contracts import (
    KorailLoginMethod as ContractKorailLoginMethod,
)
from .login_submission import PydollLoginResponseUnavailable
from .login_submission_pacing import LoginSubmissionPurpose, login_submission_pacing
from .page_contracts import PydollPageSnapshot

logger = logging.getLogger(__name__)

# A prewarm repeated within one API maintenance tick (10 seconds) of the last
# successful prewarm that actually probed or logged in cannot contain new
# information about server-side expiry: the server idle logout is measured in
# minutes, and the keepalive interval (300 seconds) still forces a fresh
# probe. Returning on local evidence here only suppresses a duplicate
# loginCheck, never a credential submission, and never weakens the
# probe-before-reuse rule for the first prewarm after a login or for older
# evidence. The anchor is the last real prewarm success, not a short-circuit
# return, so duplicate calls cannot postpone probing indefinitely.
_PREWARM_FRESH_EVIDENCE_SECONDS = 10.0

__all__ = [
    "ActivePydollAuthenticationSession",
    "Awaitable",
    "BrowserProtectionDetected",
    "BrowserRateLimited",
    "BrowserSourceUnavailable",
    "Callable",
    "ContractKorailCredentialInput",
    "ContractKorailLoginMethod",
    "CredentialFingerprint",
    "KorailCredentialInput",
    "KorailLoginMethod",
    "KorailSessionActorSnapshot",
    "KorailSessionActorState",
    "OwnedCleanup",
    "Protocol",
    "PydollAuthenticationSession",
    "PydollAuthenticationSessionActor",
    "PydollAuthenticationSessionContext",
    "PydollAuthenticationSessionFactory",
    "PydollAuthenticationSessionLease",
    "PydollPageSnapshot",
    "ResponseSafetyGuard",
    "StrEnum",
    "annotations",
    "asyncio",
    "credential_fingerprint",
    "dataclass",
    "field",
    "hashlib",
    "sys",
]

KorailCredentialInput = ContractKorailCredentialInput
KorailLoginMethod = ContractKorailLoginMethod


class KorailSessionActorState(StrEnum):
    COLD = "cold"
    AUTHENTICATING = "authenticating"
    READY = "ready"
    STALE = "stale"
    AUTH_REQUIRED = "auth_required"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class KorailSessionActorSnapshot:
    state: KorailSessionActorState
    credential_generation: str | None
    created_at_monotonic: float | None
    last_verified_at_monotonic: float | None
    last_used_at_monotonic: float | None
    local_reuse_until_monotonic: float | None
    locally_reusable: bool


def credential_fingerprint(credential: KorailCredentialInput) -> bytes:
    """Return a domain-separated digest without retaining credential text."""

    digest = hashlib.sha256(b"rail-waitlist:korail-pydoll-credential:v1\0")
    for value in (
        credential.login_method.value,
        credential.login_id,
        credential.password,
    ):
        encoded = value.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.digest()


class PydollAuthenticationSession(Protocol):
    async def open(self) -> PydollPageSnapshot: ...

    async def ensure_authenticated(self, credential: KorailCredentialInput) -> bool: ...

    async def probe_authenticated_session(self) -> bool: ...


class PydollAuthenticationSessionContext[AuthSession_co: PydollAuthenticationSession](Protocol):
    async def __aenter__(self) -> AuthSession_co: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: object,
    ) -> bool | None: ...


type PydollAuthenticationSessionFactory[AuthSession: PydollAuthenticationSession] = Callable[
    [str, int, bool],
    PydollAuthenticationSessionContext[AuthSession],
]
ResponseSafetyGuard = Callable[[PydollPageSnapshot, str], None]
OwnedCleanup = Callable[[Awaitable[object]], Awaitable[None]]
CredentialFingerprint = Callable[[KorailCredentialInput], bytes]


@dataclass
class ActivePydollAuthenticationSession[AuthSession: PydollAuthenticationSession]:
    context: PydollAuthenticationSessionContext[AuthSession]
    session: AuthSession
    created_at: float
    last_used_at: float
    searches_started: int = 0
    credential_version: str | None = None
    authenticated_credential_version: str | None = None
    authenticated_credential_fingerprint: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PydollAuthenticationSessionLease[AuthSession: PydollAuthenticationSession]:
    context: PydollAuthenticationSessionContext[AuthSession]
    session: AuthSession
    created_at: float
    searches_started: int
    persistent: bool
    reused: bool
    authenticated: bool


class PydollAuthenticationSessionActor[AuthSession: PydollAuthenticationSession]:
    """Serialize and validate one credential-bound reusable browser generation."""

    def __init__(
        self,
        *,
        page_url: str,
        timeout_ms: int,
        headless: bool,
        session_factory: PydollAuthenticationSessionFactory[AuthSession],
        session_reuse_ttl_seconds: float,
        session_reuse_max_searches: int,
        monotonic: Callable[[], float],
        cleanup: OwnedCleanup,
        response_safety_guard: ResponseSafetyGuard,
        fingerprint: CredentialFingerprint = credential_fingerprint,
        provider_cooldown: ProviderCooldown | None = None,
        retain_auth_required_session: bool = False,
    ) -> None:
        self._page_url = page_url
        self._timeout_ms = timeout_ms
        self._headless = headless
        self._session_factory = session_factory
        self._session_reuse_ttl_seconds = session_reuse_ttl_seconds
        self._session_reuse_max_searches = session_reuse_max_searches
        self._monotonic = monotonic
        self._cleanup = cleanup
        self._response_safety_guard = response_safety_guard
        self._fingerprint = fingerprint
        self._provider_cooldown = provider_cooldown
        self._retain_auth_required_session = retain_auth_required_session
        self._lock = asyncio.Lock()
        self._active_session: ActivePydollAuthenticationSession[AuthSession] | None = None
        self._state = KorailSessionActorState.COLD
        self._generation: str | None = None
        self._created_at: float | None = None
        self._last_verified_at: float | None = None
        self._last_used_at: float | None = None
        # Last successful _prewarm_credentials call that actually probed or
        # logged in. A short-circuit return does not move this anchor, so a
        # stream of duplicate prewarms cannot postpone the next probe forever.
        self._last_prewarm_success_at: float | None = None

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    @property
    def active_session(self) -> ActivePydollAuthenticationSession[AuthSession] | None:
        return self._active_session

    @active_session.setter
    def active_session(
        self,
        value: ActivePydollAuthenticationSession[AuthSession] | None,
    ) -> None:
        self._active_session = value

    @property
    def state(self) -> KorailSessionActorState:
        return self._state

    @state.setter
    def state(self, value: KorailSessionActorState) -> None:
        self._state = value

    @property
    def generation(self) -> str | None:
        return self._generation

    @generation.setter
    def generation(self, value: str | None) -> None:
        self._generation = value

    @property
    def created_at(self) -> float | None:
        return self._created_at

    @created_at.setter
    def created_at(self, value: float | None) -> None:
        self._created_at = value

    @property
    def last_verified_at(self) -> float | None:
        return self._last_verified_at

    @last_verified_at.setter
    def last_verified_at(self, value: float | None) -> None:
        self._last_verified_at = value

    @property
    def last_used_at(self) -> float | None:
        return self._last_used_at

    @last_used_at.setter
    def last_used_at(self, value: float | None) -> None:
        self._last_used_at = value

    @property
    def reuse_enabled(self) -> bool:
        return self._session_reuse_ttl_seconds > 0 and self._session_reuse_max_searches > 1

    def _active_reuse_until(
        self,
        active: ActivePydollAuthenticationSession[AuthSession],
    ) -> float | None:
        if active.authenticated_credential_version is not None:
            if self._last_verified_at is None:
                return None
            return self._last_verified_at + self._session_reuse_ttl_seconds
        return active.last_used_at + self._session_reuse_ttl_seconds

    async def discard_if_credential_changed(self, credential: KorailCredentialInput) -> None:
        active = self._active_session
        fingerprint = self._fingerprint(credential)
        if active is not None and (
            (
                active.credential_version is not None
                and active.credential_version != credential.version
            )
            or (
                active.authenticated_credential_version is not None
                and active.authenticated_credential_fingerprint != fingerprint
            )
        ):
            self._state = KorailSessionActorState.STALE
            await self.discard_active_session()

    async def acquire_session(
        self,
        *,
        credential_version: str | None = None,
        preserve_active_session: bool = False,
    ) -> PydollAuthenticationSessionLease[AuthSession]:
        if not self.reuse_enabled:
            created_at = self._monotonic()
            context = self._session_factory(self._page_url, self._timeout_ms, self._headless)
            session = await context.__aenter__()
            return PydollAuthenticationSessionLease(
                context=context,
                session=session,
                created_at=created_at,
                searches_started=1,
                persistent=False,
                reused=False,
                authenticated=False,
            )

        now = self._monotonic()
        active = self._active_session
        reuse_until = self._active_reuse_until(active) if active is not None else None
        if (
            active is not None
            and not preserve_active_session
            and (
                reuse_until is None
                or now >= reuse_until
                or active.searches_started >= self._session_reuse_max_searches
            )
        ):
            if active.authenticated_credential_version is not None:
                self._state = KorailSessionActorState.STALE
            await self.discard_active_session()
            active = None
        reused = active is not None
        if active is None:
            context = self._session_factory(self._page_url, self._timeout_ms, self._headless)
            session = await context.__aenter__()
            active = ActivePydollAuthenticationSession(
                context=context,
                session=session,
                created_at=now,
                last_used_at=now,
                credential_version=credential_version,
            )
            self._active_session = active
            if credential_version is not None:
                self._generation = credential_version
                self._created_at = now
                self._last_used_at = now
        elif credential_version is not None and active.credential_version is None:
            active.credential_version = credential_version
            self._generation = credential_version
            self._created_at = active.created_at
        if not (preserve_active_session and reused):
            active.searches_started += 1
        active.last_used_at = now
        if credential_version is not None:
            self._last_used_at = now
        return PydollAuthenticationSessionLease(
            context=active.context,
            session=active.session,
            created_at=active.created_at,
            searches_started=active.searches_started,
            persistent=True,
            reused=reused,
            authenticated=active.authenticated_credential_version is not None,
        )

    async def ensure_authenticated_session(
        self,
        session: AuthSession,
        credential: KorailCredentialInput,
        *,
        require_fresh_evidence: bool = False,
    ) -> bool:
        """Authenticate once per exact credential generation and in-memory digest."""

        await self.check_provider_cooldown()
        active = self._active_session
        if active is None or active.session is not session:
            now = self._monotonic()
            self._state = KorailSessionActorState.AUTHENTICATING
            self._generation = credential.version
            self._created_at = now
            self._last_used_at = now
            authenticated = await self._authenticate(session, credential)
            if authenticated:
                verified_at = self._monotonic()
                self._last_verified_at = verified_at
                self._last_used_at = verified_at
            self._state = (
                KorailSessionActorState.STALE
                if authenticated
                else KorailSessionActorState.AUTH_REQUIRED
            )
            return authenticated
        fingerprint = self._fingerprint(credential)
        if (
            not require_fresh_evidence
            and active.authenticated_credential_version == credential.version
            and active.authenticated_credential_fingerprint == fingerprint
        ):
            active.last_used_at = self._monotonic()
            self._last_used_at = active.last_used_at
            self._state = KorailSessionActorState.READY
            return True
        self._state = KorailSessionActorState.AUTHENTICATING
        self._generation = credential.version
        authenticated = await self._authenticate(session, credential)
        if not authenticated:
            await self.discard_active_session()
            self._state = KorailSessionActorState.AUTH_REQUIRED
            return False
        active.credential_version = credential.version
        active.authenticated_credential_version = credential.version
        active.authenticated_credential_fingerprint = fingerprint
        active.last_used_at = self._monotonic()
        self._last_verified_at = active.last_used_at
        self._last_used_at = active.last_used_at
        self._state = KorailSessionActorState.READY
        return True

    async def check_provider_cooldown(self) -> None:
        if self._provider_cooldown is not None:
            await self._provider_cooldown.check("login")

    def required_login_submissions(self) -> AbstractContextManager[None]:
        """Skip interval pacing for booking logins, not the shared admission check.

        They still count toward the interval that paces the next background login.
        """

        return login_submission_pacing(self._provider_cooldown, LoginSubmissionPurpose.REQUIRED)

    async def _authenticate(self, session: AuthSession, credential: KorailCredentialInput) -> bool:
        # ensure_authenticated_session checked admission before its synchronous
        # telemetry transition. No await intervenes before this official call.
        try:
            # Reservations skip the submission interval, not a shared provider hold.
            with login_submission_pacing(self._provider_cooldown, LoginSubmissionPurpose.REQUIRED):
                authenticated = await session.ensure_authenticated(credential)
        except ProviderCooldownDeferred:
            # A login was deferred before dispatch. Retire the unauthenticated
            # browser so no caller mistakes it for a usable session.
            await self.discard_with_state(KorailSessionActorState.STALE)
            raise
        except PydollLoginResponseUnavailable as error:
            if self._provider_cooldown is not None:
                await self._provider_cooldown.login_failed(
                    error.submission_status, error.submission_failure
                )
            raise
        except (BrowserProtectionDetected, BrowserRateLimited):
            if self._provider_cooldown is not None:
                await self._provider_cooldown.protection_detected()
            raise
        if authenticated and self._provider_cooldown is not None:
            await self._provider_cooldown.authentication_succeeded()
        return authenticated

    async def probe_reused_authenticated_session(
        self,
        session: AuthSession,
        credential: KorailCredentialInput,
    ) -> bool:
        """Require fresh official evidence before a reused generation can reserve."""

        await self.check_provider_cooldown()
        active = self._active_session
        fingerprint = self._fingerprint(credential)
        if (
            active is None
            or active.session is not session
            or active.authenticated_credential_version != credential.version
            or active.authenticated_credential_fingerprint != fingerprint
        ):
            await self.discard_with_state(KorailSessionActorState.STALE)
            return False

        self._state = KorailSessionActorState.AUTHENTICATING
        try:
            authenticated = await session.probe_authenticated_session()
        except asyncio.CancelledError:
            await self.discard_with_state(KorailSessionActorState.STALE)
            raise
        except (BrowserProtectionDetected, BrowserRateLimited):
            if self._provider_cooldown is not None:
                await self._provider_cooldown.protection_detected()
            await self.discard_with_state(KorailSessionActorState.BLOCKED)
            raise
        except BrowserSourceUnavailable as error:
            if (
                isinstance(error, BrowserProviderUnavailable)
                and self._provider_cooldown is not None
            ):
                await self._provider_cooldown.query_failed(flow="login")
            await self.discard_with_state(KorailSessionActorState.STALE)
            raise
        except ProviderCooldownDeferred:
            raise
        except Exception as error:
            await self.discard_with_state(KorailSessionActorState.STALE)
            raise BrowserSourceUnavailable("session_keepalive") from error

        if not authenticated:
            await self.discard_with_state(KorailSessionActorState.STALE)
            return False

        verified_at = self._monotonic()
        active.last_used_at = verified_at
        self._last_verified_at = verified_at
        self._last_used_at = verified_at
        self._state = KorailSessionActorState.READY
        if self._provider_cooldown is not None:
            await self._provider_cooldown.authentication_succeeded()
        return True

    async def verify_credentials(self, credential: KorailCredentialInput) -> bool:
        # One credential verification is one provider call: a failed login publishes
        # the protection verdict in _authenticate and again in the handler below, and
        # both must share one ladder rung instead of escalating 6h->12h per attempt.
        with _bind_provider_call_id(_new_log_id()):
            await self.check_provider_cooldown()
            with login_submission_pacing(self._provider_cooldown, LoginSubmissionPurpose.REQUIRED):
                async with self._lock:
                    return await self._verify_credentials_locked(credential)

    async def _verify_credentials_locked(self, credential: KorailCredentialInput) -> bool:
        """Replace and authenticate one generation while the actor lock is held."""

        await self.check_provider_cooldown()

        active = self._active_session
        fingerprint = self._fingerprint(credential)
        resume_manual_handoff = (
            self._retain_auth_required_session
            and active is not None
            and self._state is KorailSessionActorState.AUTH_REQUIRED
            and active.credential_version == credential.version
            and active.authenticated_credential_version is None
        )
        reverify_manual_session = (
            self._retain_auth_required_session
            and active is not None
            and self._state in {KorailSessionActorState.READY, KorailSessionActorState.STALE}
            and active.authenticated_credential_version is not None
            and active.authenticated_credential_fingerprint == fingerprint
        )
        preserve_active_session = resume_manual_handoff or reverify_manual_session
        if active is not None and not preserve_active_session:
            self._state = KorailSessionActorState.STALE
            await self.discard_active_session()

        lease: PydollAuthenticationSessionLease[AuthSession] | None = None
        stage = "browser_launch"
        try:
            # A user may complete the explicit noVNC handoff after the normal
            # authenticated-session TTL. Inspect that same live browser first;
            # replacing it here could discard a non-persistent login cookie.
            lease = await self.acquire_session(
                credential_version=credential.version,
                preserve_active_session=preserve_active_session,
            )
            session = lease.session
            resume_retained_tab = (
                preserve_active_session
                and lease.reused
                and active is not None
                and session is active.session
            )
            if not resume_retained_tab:
                stage = "load_page"
                self._response_safety_guard(await session.open(), stage)
            stage = "authenticate"
            return await self.ensure_authenticated_session(
                session,
                credential,
                require_fresh_evidence=reverify_manual_session,
            )
        except asyncio.CancelledError:
            await self.discard_active_session()
            self._state = KorailSessionActorState.STALE
            raise
        except (BrowserProtectionDetected, BrowserRateLimited):
            if self._provider_cooldown is not None:
                await self._provider_cooldown.protection_detected()
            await self.discard_active_session()
            self._state = KorailSessionActorState.BLOCKED
            raise
        except BrowserSourceUnavailable as error:
            if (
                isinstance(error, BrowserProviderUnavailable)
                and self._provider_cooldown is not None
            ):
                await self._provider_cooldown.query_failed(flow="login")
            if (
                self._retain_auth_required_session
                and error.stage == "manual_login_required"
                and lease is not None
                and lease.persistent
                and self._active_session is not None
                and self._active_session.session is lease.session
            ):
                retained = self._active_session
                retained.credential_version = credential.version
                retained.authenticated_credential_version = None
                retained.authenticated_credential_fingerprint = None
                self._generation = credential.version
                self._state = KorailSessionActorState.AUTH_REQUIRED
                raise
            await self.discard_active_session()
            self._state = KorailSessionActorState.STALE
            if error.stage == "unspecified":
                raise BrowserSourceUnavailable(stage) from error
            raise
        except ProviderCooldownDeferred:
            raise
        except Exception as error:
            await self.discard_active_session()
            self._state = KorailSessionActorState.STALE
            raise BrowserSourceUnavailable(stage) from error
        finally:
            if lease is not None and not lease.persistent:
                await lease.context.__aexit__(*sys.exc_info())

    async def prewarm_credentials(self, credential: KorailCredentialInput) -> bool:
        # Startup prewarm and keepalive are deferrable: a credential submission inside the
        # shared minimum interval is postponed, while an official session probe still runs.
        # The whole keepalive pass (probe verdict and any in-pass re-authentication) is
        # one provider call, so its protection verdicts share one ladder rung.
        with _bind_provider_call_id(_new_log_id()):
            with login_submission_pacing(
                self._provider_cooldown, LoginSubmissionPurpose.BACKGROUND
            ):
                return await self._prewarm_credentials(credential)

    async def _prewarm_credentials(self, credential: KorailCredentialInput) -> bool:
        await self.check_provider_cooldown()
        async with self._lock:
            await self.check_provider_cooldown()
            active = self._active_session
            fingerprint = self._fingerprint(credential)
            now = self._monotonic()
            locally_valid = (
                active is not None
                and active.authenticated_credential_version == credential.version
                and active.authenticated_credential_fingerprint == fingerprint
                and self._last_verified_at is not None
                and now - self._last_verified_at < self._session_reuse_ttl_seconds
                and active.searches_started < self._session_reuse_max_searches
                and self._state is KorailSessionActorState.READY
            )
            if locally_valid and active is not None and self._last_verified_at is not None:
                # Duplicate prewarm within one maintenance tick of a prewarm
                # that already probed or logged in: local evidence is still
                # fresh, so neither a probe nor a credential submission is
                # needed. The anchor stays the last real prewarm success;
                # this call does not refresh it, so the next call past the
                # interval probes again.
                if (
                    self._last_prewarm_success_at is not None
                    and now - self._last_prewarm_success_at < _PREWARM_FRESH_EVIDENCE_SECONDS
                ):
                    logger.info(
                        "KORAIL login prewarm decision session_valid=%s login_required=%s",
                        "fresh_local_evidence",
                        "false",
                    )
                    return True
                try:
                    if await self.probe_reused_authenticated_session(
                        active.session,
                        credential,
                    ):
                        self._last_prewarm_success_at = now
                        logger.info(
                            "KORAIL login prewarm decision session_valid=%s login_required=%s",
                            "authenticated",
                            "false",
                        )
                        return True
                    logger.info(
                        "KORAIL login prewarm decision session_valid=%s login_required=%s",
                        "logged_out",
                        "true",
                    )
                except BrowserSourceUnavailable:
                    # The official probe could not attest either login state and has
                    # already retired the generation. Re-authenticate inside this same
                    # call so an expiring session is replaced immediately instead of
                    # leaving the account unauthenticated until the next maintenance
                    # tick. Protection and rate-limit verdicts still propagate, because
                    # logging in again under provider protection is never safe.
                    logger.info(
                        "KORAIL login prewarm decision session_valid=%s login_required=%s",
                        "unavailable",
                        "true",
                    )
            else:
                logger.info(
                    "KORAIL login prewarm decision session_valid=%s login_required=%s",
                    "local_evidence_missing",
                    "true",
                )

            authenticated = await self._verify_credentials_locked(credential)
            if authenticated:
                self._last_prewarm_success_at = now
            return authenticated

    def snapshot(self) -> KorailSessionActorSnapshot:
        now = self._monotonic()
        active = self._active_session
        state = self._state
        local_reuse_until = None
        locally_reusable = False
        if active is not None and active.authenticated_credential_version is not None:
            local_reuse_until = self._active_reuse_until(active)
            locally_reusable = (
                self.reuse_enabled
                and local_reuse_until is not None
                and now < local_reuse_until
                and active.searches_started < self._session_reuse_max_searches
                and state is KorailSessionActorState.READY
            )
            if state is KorailSessionActorState.READY and not locally_reusable:
                state = KorailSessionActorState.STALE
        return KorailSessionActorSnapshot(
            state=state,
            credential_generation=self._generation,
            created_at_monotonic=self._created_at,
            last_verified_at_monotonic=self._last_verified_at,
            last_used_at_monotonic=self._last_used_at,
            local_reuse_until_monotonic=local_reuse_until,
            locally_reusable=locally_reusable,
        )

    def attest_official_session_read(self, session: AuthSession, source: str) -> bool:
        """Refresh reuse evidence after a confirmed exact-path official list read.

        The facade owns admission and lock lifetime; this only refreshes timestamps
        for the live session and never relaunches or re-authenticates it.
        """
        active = self._active_session
        if active is None or active.session is not session:
            return False
        verified_at = self._monotonic()
        active.last_used_at = verified_at
        self._last_verified_at = verified_at
        self._last_used_at = verified_at
        logger.info("KORAIL session attested by official read source=%s", source)
        return True

    async def discard_active_session(self) -> None:
        active = self._active_session
        self._active_session = None
        # A prewarm success belongs to the retired generation: the next
        # generation must earn its first official probe instead of inheriting
        # the freshness window.
        self._last_prewarm_success_at = None
        if active is not None:
            await self._cleanup(active.context.__aexit__(*sys.exc_info()))

    async def discard_with_state(self, state: KorailSessionActorState) -> None:
        """Retire the current generation before exposing its terminal actor state."""

        await self.discard_active_session()
        self._state = state

    async def close_locked(self) -> None:
        await self.discard_active_session()
        self._state = KorailSessionActorState.COLD
