from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal as _Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..domain import Provider
from ..korail_sidecar.provider_cooldown import ProviderCooldownDeferred as _ProviderCooldownDeferred
from ..korail_sidecar.provider_cooldown import ProviderCooldownReason as _ProviderCooldownReason
from ..maintenance.gate import MaintenanceClosed as _MaintenanceClosed
from ..maintenance.gate import MaintenanceGate as _MaintenanceGate
from ..provider_call_context import new_log_id as _new_log_id
from .application import (
    SUPPORTED_ACCOUNT_PROVIDERS,
    clear_provider_protection_halt,
    get_enabled_provider_credentials,
    record_provider_protection_halt,
    update_provider_auth_status,
)
from .application import (
    mark_provider_protection_halt_pending as _mark_provider_protection_halt_pending,
)
from .application import (
    mark_provider_session_not_checked as _mark_provider_session_not_checked,
)
from .contracts import ProviderCredentials
from .idle_login_budget import (
    IdleLoginBudgetStore as _IdleLoginBudgetStore,
)
from .idle_login_budget import (
    defer_idle_login_release as _defer_idle_login_release,
)
from .idle_login_budget import (
    idle_login_budget_consumes as _idle_login_budget_consumes,
)
from .idle_login_budget import (
    record_verified_idle_login_owner as _record_verified_idle_login_owner,
)
from .idle_login_budget import (
    release_idle_login_claim as _release_idle_login_claim,
)
from .idle_login_budget import (
    resettle_idle_login_claim as _resettle_idle_login_claim,
)
from .login_verification import (
    ProviderLoginVerificationOutcome,
    ProviderLoginVerifier,
    ProviderSessionRuntimeState,
)
from .login_verification import (
    ProviderSessionRuntimeSnapshot as _ProviderSessionRuntimeSnapshot,
)
from .models import RailProviderAccount, active_protection_halt_version
from .schemas import RailProviderAuthStatus
from .session_keepalive import has_session_keepalive_demand as _has_session_keepalive_demand

LOGGER = logging.getLogger(__name__)
PROVIDER_AUTH_RECOVERY_INTERVAL_SECONDS = 10.0
# Heartbeat proving the maintain loop is alive (Option A item 3, t_8754df0e). During the
# 2026-12-04 freeze nothing distinguished a parked admission gate from a dead loop,
# because the 10-second session-state GETs are an adapter execution probe, not loop
# survival. The interval matches the longest KORAIL keepalive due cycle so the line
# cannot outpace the work it is proving.
PROVIDER_RUNTIME_HEARTBEAT_INTERVAL_SECONDS = 3600.0
RECOVERABLE_PROVIDER_AUTH_STATUSES: frozenset[RailProviderAuthStatus] = frozenset(
    {"auth_required", "provider_blocked"}
)


@dataclass(frozen=True)
class _EnabledAccountRuntime:
    provider: Provider
    # The account row's stable identifier (never reused). It scopes the Option B
    # idle-login markers so an unlink/relink generation starts with fresh demand
    # and spend markers instead of inheriting the previous connection's history.
    account_id: str
    credentials: ProviderCredentials
    auth_status: RailProviderAuthStatus
    updated_at: datetime
    protection_halted: bool = False

    async def still_enabled(self, session: AsyncSession) -> bool:
        """Revalidate identity after waiting for admission, without decrypting again."""
        current = await session.scalar(
            select(RailProviderAccount.id)
            .where(
                RailProviderAccount.provider == self.provider,
                RailProviderAccount.id == self.account_id,
                RailProviderAccount.enabled.is_(True),
                RailProviderAccount.credential_version == self.credentials.credential_version,
            )
            .with_for_update()
        )
        return current is not None

    @property
    def recovery_revision(self) -> tuple[Provider, int, int]:
        updated_at = self.updated_at
        if updated_at.tzinfo is None or updated_at.utcoffset() is None:
            updated_at = updated_at.replace(tzinfo=UTC)
        return (
            self.provider,
            self.credentials.credential_version,
            int(updated_at.timestamp() * 1_000_000),
        )


_LoginGateName = _Literal["provider_cooldown", "prewarm_backoff", "prewarm_in_flight"]


@dataclass(frozen=True)
class ProviderLoginGate:
    """Which admission gate currently defers this provider's background logins.

    A read-only view added for the 2026-12-04 silent-freeze gap (Option A, t_8754df0e):
    the admission authority stays with ``prewarm_in_flight``, ``provider_deferred_until``
    and ``prewarm_retry_state``. ``remaining_seconds`` is measured against the caller's
    event-loop clock; ``None`` means an attempt is in flight with no deadline.
    ``reason`` and ``provider_call_id`` are only carried for the cooldown gate, where
    the provider deferral supplies them.
    """

    gate: _LoginGateName
    reason: str | None
    remaining_seconds: float | None
    provider_call_id: str | None


@dataclass
class ProviderRuntimePrewarmRegistry:
    """Process-local startup results with no credential or provider payload material."""

    SESSION_REFRESH_WINDOW_SECONDS = 120.0
    KORAIL_SESSION_REFRESH_FRACTION = 0.25
    SESSION_REFRESH_SAFETY_FRACTION = 0.5
    SESSION_REFRESH_MAX_SECONDS = 600.0
    PREWARM_INITIAL_BACKOFF_SECONDS = 60.0
    PREWARM_MAX_BACKOFF_SECONDS = 900.0
    # The generic protection backoff applies to probes and other unclassified blocks.
    # Actual KORAIL background submission protection has a separate, capped sequence.
    BACKGROUND_PROTECTION_BACKOFF_SECONDS = (7200.0, 21600.0, 43200.0)
    KORAIL_SESSION_EVIDENCE_MAX_AGE_SECONDS = 600
    PROTECTION_INITIAL_BACKOFF_SECONDS = 1800.0
    PROTECTION_MAX_BACKOFF_SECONDS = 7200.0
    LOCAL_FAILURE_INITIAL_BACKOFF_SECONDS = 5.0
    LOCAL_FAILURE_MAX_BACKOFF_SECONDS = 60.0
    AUTH_RECOVERY_MAX_ATTEMPTS = 5
    # These outcomes do not establish a credential verdict. A failed official submission
    # has its own slower retry policy; an adapter/database failure can recover quickly.
    LOCAL_FAILURE_OUTCOMES = frozenset({"failed", "not_checked"})
    KORAIL_SESSION_KEEPALIVE_MIN_SECONDS = 300
    KORAIL_SESSION_KEEPALIVE_MAX_SECONDS = 3600
    # Hourly heartbeat while the same admission hold repeats (t_f6bce164). The
    # rejection marker keys on the deadline and goes silent, so a long hold like
    # the 24h cooldown would otherwise leave no trace for hours (t_e2dc8d7a's
    # 7.3h silence window). Observability only: no admission decision, provider
    # call, or policy depends on it.
    PREWARM_HOLD_HEARTBEAT_INTERVAL_SECONDS = 3600.0

    outcomes: dict[Provider, RailProviderAuthStatus] = field(default_factory=dict)
    # provider -> (auth revision, attempts started, provider verdicts observed)
    auth_revision_attempts: dict[Provider, tuple[tuple[Provider, int, int], int, int]] = field(
        default_factory=dict
    )
    prewarm_in_flight: set[Provider] = field(default_factory=set)
    prewarm_retry_state: dict[Provider, tuple[int, int, float]] = field(default_factory=dict)
    # One enabled row per provider. A save rotates the revision, not the daily limit.
    account_ids: dict[Provider, str] = field(default_factory=dict)
    automatic_budget_until: dict[Provider, float] = field(default_factory=dict)
    # provider -> (credential generation, minimum official-submission retry interval)
    provider_submission_failures: dict[Provider, tuple[int, int]] = field(default_factory=dict)
    # provider -> (credential generation, confirmed background protection stage)
    background_protection_stages: dict[Provider, tuple[int, int]] = field(default_factory=dict)
    provider_deferred_until: dict[Provider, float] = field(default_factory=dict)
    # provider -> (reason, provider_call_id, deadline) describing the deferral that set
    # the binding provider_deferred_until value (t_8754df0e). Pure observability: login
    # admission never reads this, and it expires together with the deferred deadline.
    provider_login_gate_details: dict[Provider, tuple[str | None, str | None, float]] = field(
        default_factory=dict
    )
    # provider -> (gate, deadline) of the last admission-rejection line, so a 10-second
    # tick logs one line per state transition instead of one per tick (t_8754df0e).
    logged_prewarm_rejections: dict[Provider, tuple[str, float]] = field(default_factory=dict)
    # provider -> loop time of the current hold's last report (its first rejection
    # line, or the most recent heartbeat); the next heartbeat is due one interval
    # after this (t_f6bce164). Pure observability: admission never reads this.
    prewarm_hold_heartbeat_at: dict[Provider, float] = field(default_factory=dict)
    # Observation only: credential version, beginning of interval, most recent sample.
    unbound_cold_samples: dict[Provider, tuple[int, float, float]] = field(default_factory=dict)
    UNBOUND_COLD_REPORT_SECONDS = 600.0
    # provider -> persisted auth revision whose own keepalive login got a protection verdict
    protection_halted_revisions: dict[Provider, tuple[Provider, int, int]] = field(
        default_factory=dict
    )
    # provider -> verdict revision whose halt write is in flight or failed to commit
    # (t_be9d4470). Other processes only see the DB pair, so a lost write would leave
    # the create/submit gates open for them; this marker drives a retry on every tick
    # until the fence is durable or a newer revision retires the verdict.
    protection_halt_pending: dict[Provider, tuple[Provider, int, int]] = field(default_factory=dict)
    # KORAIL expires an idle login on the server well before the local reuse deadline
    # (its login guide documents a ten-minute idle logout; a session idle about 90 minutes
    # answered loginCheck as logged out). Probing the official session at this interval
    # keeps it alive without a credential submission.
    # 0 disables the probe; the API wires the configured value at startup.
    korail_session_keepalive_seconds: int = 0
    completed: bool = False
    # Option B (t_b74b7077): finite idle-login budget store. None keeps the
    # demand-less path closed (default registries and store-less tests); production
    # wires the Redis-backed store so the per-version spend survives restarts.
    # Each cold episode (evidence loss or adapter restart) permits at most
    # one idle submission, also subject to the account's rolling 24h limit.
    idle_login_budget: _IdleLoginBudgetStore | None = None

    def __post_init__(self) -> None:
        value = self.korail_session_keepalive_seconds
        if type(value) is not int or not (
            value == 0
            or self.KORAIL_SESSION_KEEPALIVE_MIN_SECONDS
            <= value
            <= self.KORAIL_SESSION_KEEPALIVE_MAX_SECONDS
        ):
            raise ValueError(
                "KORAIL_SESSION_KEEPALIVE_SECONDS must be 0 or between "
                f"{self.KORAIL_SESSION_KEEPALIVE_MIN_SECONDS} and "
                f"{self.KORAIL_SESSION_KEEPALIVE_MAX_SECONDS}"
            )

    def outcome_for(self, provider: Provider) -> RailProviderAuthStatus | None:
        return self.outcomes.get(provider)

    def _auth_revision_counts(self, revision: tuple[Provider, int, int]) -> tuple[int, int]:
        recorded = self.auth_revision_attempts.get(revision[0])
        if recorded is None or recorded[0] != revision:
            return (0, 0)
        return (recorded[1], recorded[2])

    def auth_revision_started_count(self, revision: tuple[Provider, int, int]) -> int:
        """Count attempts begun for this revision, including adapter-side failures."""

        return self._auth_revision_counts(revision)[0]

    def auth_revision_attempt_count(self, revision: tuple[Provider, int, int]) -> int:
        """Count provider verdicts observed for this revision."""

        return self._auth_revision_counts(revision)[1]

    def recovery_attempt_allowed(
        self, auth_status: RailProviderAuthStatus, verdicts_observed: int
    ) -> bool:
        """Bound automatic recovery per persisted auth revision by its failure meaning."""

        # Protection recovery is paced by the escalating protection backoff rather than a
        # count, so a temporary block lifts on its own. Credential rejection keeps a count
        # budget because repeated wrong-password logins can lock the provider account.
        if auth_status == "provider_blocked":
            return True
        return verdicts_observed < self.AUTH_RECOVERY_MAX_ATTEMPTS

    def consumes_recovery_budget(self, outcome: RailProviderAuthStatus | None) -> bool:
        """Spend a revision's recovery budget only on a real provider verdict."""

        return outcome is not None and outcome not in self.LOCAL_FAILURE_OUTCOMES

    async def idle_login_budget_admits(
        self,
        provider: Provider,
        account_id: str,
        credential_version: int,
        *,
        auth_status: RailProviderAuthStatus,
        halted: bool,
        matching_ready: bool,
        snapshot_blocked: bool,
    ) -> bool:
        """Option B (t_b74b7077) admission for cold accounts, relaxed by t_258a204a.

        A cold adapter plus a stored ``not_checked`` status has no automatic
        entry point while demand is zero, which stranded the 2026-12-06 account
        for about 21 minutes until a manual re-login — and every adapter restart
        repeated the stranding once the 24h demand observation expired. The
        amendment allows one demand-less submission per account connection (the
        account row's stable identifier, never reused), KORAIL only, as soon as
        the session evidence is gone and the protection window is closed; the
        24h demand observation no longer gates admission (it is still recorded
        for operations), and the evidence-loss demotion releases the claim so
        the next episode may rebuild within the daily limit. Fail closed:
        no store, a read error, a spent budget, a ready or blocked snapshot, or
        an open halt all deny admission.
        """

        store = self.idle_login_budget
        if (
            store is None
            or provider is not Provider.KORAIL
            or halted
            or auth_status != "not_checked"
            or matching_ready
            or snapshot_blocked
        ):
            return False
        try:
            if await store.budget_spent(provider, account_id, credential_version):
                return False
        except Exception:  # noqa: BLE001 -- read failure denies admission, never fails the tick.
            LOGGER.warning(
                "Provider runtime idle login budget read failed provider=%s",
                provider.value,
            )
            return False
        return True

    def session_refresh_threshold_seconds(
        self,
        provider: Provider,
        last_verified_age_seconds: float | None,
        local_reuse_remaining_seconds: float | None,
    ) -> float:
        """Refresh KORAIL early enough that one failed attempt still leaves retry room."""

        # Only KORAIL anchors its reuse deadline on last_verified_at and refreshes that
        # timestamp on every successful prewarm, so only KORAIL's reuse window can be
        # derived from telemetry. SRT anchors on last_used_at and its reusing prewarm
        # leaves last_verified_at untouched, which would inflate the estimate on every
        # tick until the manager logged in continuously. SRT keeps the fixed window.
        if provider is not Provider.KORAIL:
            return self.SESSION_REFRESH_WINDOW_SECONDS
        if last_verified_age_seconds is None or local_reuse_remaining_seconds is None:
            return self.SESSION_REFRESH_WINDOW_SECONDS
        reuse_window_seconds = last_verified_age_seconds + local_reuse_remaining_seconds
        return min(
            max(
                self.SESSION_REFRESH_WINDOW_SECONDS,
                reuse_window_seconds * self.KORAIL_SESSION_REFRESH_FRACTION,
            ),
            self.SESSION_REFRESH_MAX_SECONDS,
            # A threshold that reaches the window itself would prewarm on every tick even
            # when an operator configures an unusually short reuse TTL.
            reuse_window_seconds * self.SESSION_REFRESH_SAFETY_FRACTION,
        )

    def session_keepalive_due(
        self,
        provider: Provider,
        last_verified_age_seconds: float | None,
    ) -> bool:
        """Whether an idle KORAIL session has gone unverified for the keepalive interval."""

        # Only KORAIL's prewarm probes the official session and refreshes last_verified_at;
        # SRT would never reset the age and would prewarm on every tick.
        if provider is not Provider.KORAIL or self.korail_session_keepalive_seconds <= 0:
            return False
        if last_verified_age_seconds is None:
            return False
        return last_verified_age_seconds >= self.korail_session_keepalive_seconds

    def has_current_session_evidence(self, snapshot: _ProviderSessionRuntimeSnapshot) -> bool:
        if snapshot.state is not ProviderSessionRuntimeState.READY or not snapshot.locally_reusable:
            return False
        if snapshot.provider is not Provider.KORAIL:
            return True
        age = snapshot.last_verified_age_seconds
        limit = self.KORAIL_SESSION_EVIDENCE_MAX_AGE_SECONDS
        if self.korail_session_keepalive_seconds:
            limit = min(limit, self.korail_session_keepalive_seconds)
        return age is not None and age < limit

    def mark_auth_revision_attempted(self, revision: tuple[Provider, int, int]) -> None:
        started, verdicts = self._auth_revision_counts(revision)
        self.auth_revision_attempts[revision[0]] = (revision, started, verdicts + 1)

    def mark_auth_revision_started(self, revision: tuple[Provider, int, int]) -> None:
        """Retire the revision's immediate retry so later attempts honour the backoff."""

        started, verdicts = self._auth_revision_counts(revision)
        self.auth_revision_attempts[revision[0]] = (revision, started + 1, verdicts)

    def halt_after_protection_verdict(self, revision: tuple[Provider, int, int]) -> None:
        """Fence a revision the provider answered with protection until a login succeeds."""

        # The halt write also demotes the persisted status to provider_blocked. The fence
        # remains the durable authority across restarts: it keeps observation parked and
        # makes every keepalive for this revision wait out the escalating protection
        # backoff, including the first one after a restart.
        self.protection_halted_revisions[revision[0]] = revision

    def is_protection_halted(self, revision: tuple[Provider, int, int]) -> bool:
        return self.protection_halted_revisions.get(revision[0]) == revision

    def clear_protection_halt(self, provider: Provider) -> None:
        self.protection_halted_revisions.pop(provider, None)
        self.protection_halt_pending.pop(provider, None)

    def login_wait(self, provider: Provider, now: float) -> tuple[bool, float | None]:
        """Report whether protection holds this provider and when a login is next admitted.

        Read-only, for the status screen: the halt fence and the retry clock stay owned by
        the session manager. The wait is None when no backoff or deferral is pending.
        """

        halted = provider in self.protection_halted_revisions
        waits = [
            self.provider_deferred_until.get(provider, 0.0) - now,
            self.automatic_budget_until.get(provider, 0.0) - now,
        ]
        retry = self.prewarm_retry_state.get(provider)
        if retry is not None:
            waits.append(retry[2] - now)
        remaining = max(waits)
        return halted, (remaining if remaining > 0 else None)

    def login_gate(self, provider: Provider, now: float) -> ProviderLoginGate | None:
        """Name the gate currently blocking logins, for runtime-status (t_8754df0e).

        Read-only like ``login_wait``; ``None`` means admission is open. The longer
        deadline wins because that is what the next ``begin_prewarm`` hits, mirroring
        ``login_wait``. An in-flight attempt with no time hold is reported with
        ``remaining_seconds=None`` — it has no deadline, which is itself the diagnostic.
        """

        waits: list[tuple[_LoginGateName, float]] = []
        deferred_until = self.provider_deferred_until.get(provider)
        if deferred_until is not None and deferred_until > now:
            waits.append(("provider_cooldown", deferred_until - now))
        retry = self.prewarm_retry_state.get(provider)
        if retry is not None and retry[2] > now:
            waits.append(("prewarm_backoff", retry[2] - now))
        budget_until = self.automatic_budget_until.get(provider, 0.0)
        if budget_until > now:
            waits.append(("prewarm_backoff", budget_until - now))
        if not waits:
            if provider in self.prewarm_in_flight:
                return ProviderLoginGate(
                    gate="prewarm_in_flight",
                    reason=None,
                    remaining_seconds=None,
                    provider_call_id=None,
                )
            return None
        gate, remaining = max(waits, key=lambda wait: wait[1])
        details = self.provider_login_gate_details.get(provider)
        if gate != "provider_cooldown" or details is None or details[2] <= now:
            return ProviderLoginGate(
                gate=gate, reason=None, remaining_seconds=remaining, provider_call_id=None
            )
        reason, provider_call_id, _deadline = details
        return ProviderLoginGate(
            gate=gate,
            reason=reason,
            remaining_seconds=remaining,
            provider_call_id=provider_call_id,
        )

    def observe_unbound_cold(
        self,
        provider: Provider,
        credential_version: int,
        snapshot: _ProviderSessionRuntimeSnapshot | None,
        *,
        now: float,
    ) -> None:
        """Report persistent cold/null outside known holds without admitting a login."""
        if (
            provider is not Provider.KORAIL
            or snapshot is None
            or snapshot.state is not ProviderSessionRuntimeState.COLD
            or snapshot.credential_generation is not None
            or self.login_gate(provider, now) is not None
            or provider in self.protection_halted_revisions
        ):
            self.unbound_cold_samples.pop(provider, None)
            return
        version, since, last = self.unbound_cold_samples.get(
            provider, (credential_version, now, now)
        )
        max_sample_gap = 3 * PROVIDER_AUTH_RECOVERY_INTERVAL_SECONDS
        if version != credential_version or now - last > max_sample_gap:
            since = now
        if now - since >= self.UNBOUND_COLD_REPORT_SECONDS:
            LOGGER.warning(
                "Provider runtime cold session prolonged provider=KORAIL credential_generation=null"
            )
            since = now
        self.unbound_cold_samples[provider] = (credential_version, since, now)

    def _log_prewarm_rejection(
        self, provider: Provider, gate: _LoginGateName, deadline: float | None, now: float
    ) -> None:
        """Log one admission-rejection line per state transition (Option A item 1).

        The marker keys on the gate's deadline, so repeating ticks against the same
        hold stay silent while an extended or replaced hold counts as a new transition.
        While the same hold persists, `_log_prewarm_hold_heartbeat` adds at most one
        line per hour so a long hold stays observable (t_f6bce164). Only provider
        values, gate names, closed cooldown reason tokens, and integer seconds cross
        this line.
        """

        marker = (gate, -1.0 if deadline is None else deadline)
        if self.logged_prewarm_rejections.get(provider) == marker:
            self._log_prewarm_hold_heartbeat(provider, gate, deadline, now)
            return
        self.logged_prewarm_rejections[provider] = marker
        self.prewarm_hold_heartbeat_at[provider] = now
        reason = (
            self.provider_login_gate_details.get(provider, (None, None, 0.0))[0]
            if gate == "provider_cooldown"
            else None
        )
        LOGGER.info(
            "Provider runtime login gate rejected provider=%s gate=%s reason=%s "
            "remaining_seconds=%s",
            provider.value,
            gate,
            "unknown" if reason is None else reason,
            "unknown" if deadline is None else max(0, int(deadline - now)),
        )

    def _log_prewarm_hold_heartbeat(
        self, provider: Provider, gate: _LoginGateName, deadline: float | None, now: float
    ) -> None:
        """Log the still-blocking hold at most once per hour while repeats stay silent.

        The rejection marker keeps repeated ticks against one hold quiet
        (t_8754df0e); a 24h cooldown would otherwise leave no trace for hours
        (t_f6bce164). Every interval the hold persists, one line reports that it
        still blocks, with the updated remaining seconds. Same wire format as the
        rejection line: provider values, gate names, closed cooldown reason tokens,
        and integer seconds only - never the provider call id or any secret.
        """

        since = self.prewarm_hold_heartbeat_at.get(provider)
        if since is None or now - since < self.PREWARM_HOLD_HEARTBEAT_INTERVAL_SECONDS:
            return
        self.prewarm_hold_heartbeat_at[provider] = now
        reason = (
            self.provider_login_gate_details.get(provider, (None, None, 0.0))[0]
            if gate == "provider_cooldown"
            else None
        )
        LOGGER.info(
            "Provider runtime login gate hold heartbeat provider=%s gate=%s reason=%s "
            "remaining_seconds=%s",
            provider.value,
            gate,
            "unknown" if reason is None else reason,
            "unknown" if deadline is None else max(0, int(deadline - now)),
        )

    def begin_prewarm(
        self,
        provider: Provider,
        credential_version: int,
        *,
        now: float,
        bypass_backoff: bool = False,
    ) -> bool:
        """Fence one provider login attempt without retaining credential material."""

        if provider in self.prewarm_in_flight:
            self._log_prewarm_rejection(provider, "prewarm_in_flight", None, now)
            return False
        deferred_until = self.provider_deferred_until.get(provider, 0)
        if now < deferred_until:
            self._log_prewarm_rejection(provider, "provider_cooldown", deferred_until, now)
            return False
        submission_failure = self.provider_submission_failures.get(provider)
        if submission_failure is not None and submission_failure[0] != credential_version:
            self.provider_submission_failures.pop(provider, None)
            self.prewarm_retry_state.pop(provider, None)
            submission_failure = None
        retry = self.prewarm_retry_state.get(provider)
        if (
            (not bypass_backoff or submission_failure is not None)
            and retry is not None
            and retry[0] == credential_version
            and now < retry[2]
        ):
            self._log_prewarm_rejection(provider, "prewarm_backoff", retry[2], now)
            return False
        budget_until = self.automatic_budget_until.get(provider, 0.0)
        if now < budget_until:
            self._log_prewarm_rejection(provider, "prewarm_backoff", budget_until, now)
            return False
        self.prewarm_in_flight.add(provider)
        self.logged_prewarm_rejections.pop(provider, None)
        self.prewarm_hold_heartbeat_at.pop(provider, None)
        return True

    def observe_account(self, provider: Provider, account_id: str) -> None:
        # Unlink and relink may both happen between ticks, even at the same version.
        # Do not call forget_provider: shared holds and in-flight work must survive.
        if self.account_ids.setdefault(provider, account_id) != account_id:
            self.account_ids[provider] = account_id
            self.automatic_budget_until.pop(provider, None)
            self.outcomes.pop(provider, None)

    def defer_automatic_budget(
        self, provider: Provider, account_id: str, delay: int | None, now: float
    ) -> None:
        if self.account_ids.get(provider) != account_id:
            return  # A late reservation reply for the removed row.
        # A local wait is not a provider failure and must not advance its ladder.
        deadline = now + (60 if delay is None else delay)
        self.automatic_budget_until[provider] = deadline
        LOGGER.info(
            "Provider runtime automatic login deferred provider=%s reason=%s "
            "retry_after_seconds=%d",
            provider.value,
            "store_unavailable" if delay is None else "budget_wait",
            int(deadline - now),
        )

    def defer_prewarm(
        self,
        provider: Provider,
        *,
        retry_after_seconds: int,
        now: float,
        reason: _ProviderCooldownReason | None = None,
        provider_call_id: str | None = None,
    ) -> None:
        """Preserve actual failure state and revision budgets when no call was admitted."""
        if type(retry_after_seconds) is not int or not 1 <= retry_after_seconds <= 86400:
            raise ValueError("invalid provider cooldown interval")
        deadline = now + retry_after_seconds
        existing = self.provider_deferred_until.get(provider, 0)
        if deadline < existing:
            # Keep the longer hold's reason and correlation id: they describe the
            # deadline that actually blocks the next attempt (t_8754df0e).
            return
        self.provider_deferred_until[provider] = deadline
        self.provider_login_gate_details[provider] = (reason, provider_call_id, deadline)

    def record_submission_failure(
        self,
        provider: Provider,
        credential_version: int,
        *,
        retry_after_seconds: int | None,
    ) -> None:
        """Keep remote failure pacing separate from local outages and other providers."""

        previous = self.provider_submission_failures.get(provider)
        if provider is not Provider.KORAIL or retry_after_seconds is None:
            self.provider_submission_failures.pop(provider, None)
            if previous is not None:
                self.prewarm_retry_state.pop(provider, None)
            return
        if type(retry_after_seconds) is not int or not 300 <= retry_after_seconds <= 900:
            raise ValueError("invalid submission retry interval")
        if previous is None or previous[0] != credential_version:
            # A preceding local outage must not advance the remote failure sequence.
            self.prewarm_retry_state.pop(provider, None)
        self.provider_submission_failures[provider] = (credential_version, retry_after_seconds)

    def backoff_seconds(self, outcome: RailProviderAuthStatus, failure_count: int) -> float:
        """Separate a provider's credential verdict from this deployment's own outage."""

        if outcome == "provider_blocked":
            initial = self.PROTECTION_INITIAL_BACKOFF_SECONDS
            ceiling = self.PROTECTION_MAX_BACKOFF_SECONDS
        elif outcome in self.LOCAL_FAILURE_OUTCOMES:
            initial = self.LOCAL_FAILURE_INITIAL_BACKOFF_SECONDS
            ceiling = self.LOCAL_FAILURE_MAX_BACKOFF_SECONDS
        else:
            initial = self.PREWARM_INITIAL_BACKOFF_SECONDS
            ceiling = self.PREWARM_MAX_BACKOFF_SECONDS
        growth = float(2 ** min(failure_count - 1, 4))
        return min(initial * growth, ceiling)

    def finish_prewarm(
        self,
        provider: Provider,
        credential_version: int,
        *,
        outcome: RailProviderAuthStatus | None,
        now: float,
        background_submission_blocked: bool = False,
        rehydrated_halt: bool = False,
    ) -> None:
        self.prewarm_in_flight.discard(provider)
        if outcome == "authenticated":
            self.automatic_budget_until.pop(provider, None)
            self.prewarm_retry_state.pop(provider, None)
            self.provider_submission_failures.pop(provider, None)
            # A READY snapshot can confirm the session, not lift a shared cooldown.
            if now >= self.provider_deferred_until.get(provider, 0):
                self.provider_deferred_until.pop(provider, None)
                self.provider_login_gate_details.pop(provider, None)
            self.logged_prewarm_rejections.pop(provider, None)
            self.prewarm_hold_heartbeat_at.pop(provider, None)
            self.background_protection_stages.pop(provider, None)
            self.clear_protection_halt(provider)
            return
        if outcome is not None:
            if outcome != "failed":
                self.record_submission_failure(
                    provider, credential_version, retry_after_seconds=None
                )
            previous = self.prewarm_retry_state.get(provider)
            failure_count = (
                previous[1] + 1 if previous is not None and previous[0] == credential_version else 1
            )
            submission_failure = self.provider_submission_failures.get(provider)
            if (
                outcome == "failed"
                and submission_failure is not None
                and submission_failure[0] == credential_version
            ):
                delay = min(
                    submission_failure[1] * float(2 ** min(failure_count - 1, 2)),
                    self.PREWARM_MAX_BACKOFF_SECONDS,
                )
            else:
                delay = self.backoff_seconds(outcome, failure_count)
            if provider is Provider.KORAIL and outcome == "provider_blocked":
                ladder = self.BACKGROUND_PROTECTION_BACKOFF_SECONDS
                previous_stage = self.background_protection_stages.get(provider)
                stage = (
                    previous_stage[1]
                    if previous_stage is not None and previous_stage[0] == credential_version
                    else -1
                )
                if background_submission_blocked:
                    stage = min(stage + 1, len(ladder) - 1)
                    self.background_protection_stages[provider] = (credential_version, stage)
                if stage >= 0 or rehydrated_halt:
                    delay = ladder[max(stage, 0)]
            self.prewarm_retry_state[provider] = (
                credential_version,
                failure_count,
                now + delay,
            )

    def forget_provider(self, provider: Provider) -> None:
        self.unbound_cold_samples.pop(provider, None)
        self.account_ids.pop(provider, None)
        self.automatic_budget_until.pop(provider, None)
        self.prewarm_in_flight.discard(provider)
        self.provider_deferred_until.pop(provider, None)
        self.provider_login_gate_details.pop(provider, None)
        self.logged_prewarm_rejections.pop(provider, None)
        self.prewarm_hold_heartbeat_at.pop(provider, None)
        self.prewarm_retry_state.pop(provider, None)
        self.provider_submission_failures.pop(provider, None)
        self.auth_revision_attempts.pop(provider, None)
        self.background_protection_stages.pop(provider, None)
        self.clear_protection_halt(provider)


async def _load_enabled_account_runtime(
    session: AsyncSession,
    provider: Provider,
) -> _EnabledAccountRuntime | None:
    row = (
        await session.execute(
            select(
                RailProviderAccount.id,
                RailProviderAccount.credential_version,
                RailProviderAccount.last_auth_status,
                RailProviderAccount.updated_at,
                RailProviderAccount.protection_halt_credential_version,
                RailProviderAccount.protection_halt_revision_micros,
            )
            .where(
                RailProviderAccount.provider == provider,
                RailProviderAccount.enabled.is_(True),
            )
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return None
    credentials = await get_enabled_provider_credentials(session, provider)
    if credentials is None or credentials.credential_version != row.credential_version:
        return None
    return _EnabledAccountRuntime(
        provider=provider,
        account_id=row.id,
        credentials=credentials,
        auth_status=row.last_auth_status,
        updated_at=row.updated_at,
        protection_halted=active_protection_halt_version(
            credential_version=row.credential_version,
            updated_at=row.updated_at,
            halt_credential_version=row.protection_halt_credential_version,
            halt_revision_micros=row.protection_halt_revision_micros,
        )
        is not None,
    )


def _account_status(outcome: ProviderLoginVerificationOutcome) -> RailProviderAuthStatus:
    if outcome is ProviderLoginVerificationOutcome.AUTHENTICATED:
        return "authenticated"
    if outcome is ProviderLoginVerificationOutcome.AUTH_REQUIRED:
        return "auth_required"
    if outcome is ProviderLoginVerificationOutcome.PROVIDER_BLOCKED:
        return "provider_blocked"
    return "failed"


async def _prewarm_account(
    session_factory: async_sessionmaker[AsyncSession],
    verifier: ProviderLoginVerifier,
    registry: ProviderRuntimePrewarmRegistry,
    account_runtime: _EnabledAccountRuntime,
    *,
    idle_budget_owner: str | None = None,
) -> tuple[RailProviderAuthStatus, bool, bool, bool]:
    """Return (outcome, background protection, keep idle claim, browser_launch_failed)."""

    provider = account_runtime.provider
    credentials = account_runtime.credentials
    try:
        verification = await verifier.prewarm(provider, credentials)
    except asyncio.CancelledError:
        raise
    except _ProviderCooldownDeferred:
        raise
    except Exception:  # noqa: BLE001 -- provider exception text may contain secrets.
        registry.record_submission_failure(
            provider, credentials.credential_version, retry_after_seconds=None
        )
        registry.outcomes[provider] = "failed"
        LOGGER.warning("Provider runtime prewarm failed provider=%s", provider.value)
        return "failed", False, True, False

    if verification.failure_kind == "provider_cooldown":
        if verification.cooldown_reason is None or verification.retry_after_seconds is None:
            raise ValueError("invalid provider cooldown verification")
        raise _ProviderCooldownDeferred(
            verification.cooldown_reason, verification.retry_after_seconds
        )
    keep_idle_budget_claim = _idle_login_budget_consumes(verification)
    outcome = _account_status(verification.outcome)
    registry.record_submission_failure(
        provider,
        credentials.credential_version,
        retry_after_seconds=(
            verification.retry_after_seconds
            if verification.failure_kind == "provider_submission_failed"
            else None
        ),
    )
    if verification.outcome is ProviderLoginVerificationOutcome.AUTHENTICATED:
        try:
            async with session_factory() as session:
                account = await update_provider_auth_status(
                    session,
                    provider,
                    "authenticated",
                    expected_credential_version=credentials.credential_version,
                    expected_account_id=account_runtime.account_id,
                    commit=False,
                )
                if (
                    account is None
                    or account.credential_version != credentials.credential_version
                    or account.last_authenticated_at is None
                ):
                    await session.rollback()
                    outcome = "not_checked"
                else:
                    # Keep the provider registry path lazy to avoid an import cycle.
                    from .auth_recovery_runtime import (
                        resume_watches_after_verified_provider_login,
                    )

                    await resume_watches_after_verified_provider_login(
                        session,
                        provider,
                        account.last_authenticated_at,
                        credential_version=credentials.credential_version,
                    )
                    if idle_budget_owner is not None and keep_idle_budget_claim:
                        # #1298 ②: the success and its claim id commit together,
                        # so only this attempt can be released after a demotion.
                        await _record_verified_idle_login_owner(
                            session,
                            provider,
                            account_runtime.account_id,
                            credentials.credential_version,
                            idle_budget_owner,
                        )
                    await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- database/provider details stay redacted.
            outcome = "failed"
            LOGGER.warning(
                "Provider runtime prewarm persistence failed provider=%s",
                provider.value,
            )
    registry.outcomes[provider] = outcome
    LOGGER.info(
        "Provider runtime prewarm completed provider=%s outcome=%s submission_state=%s",
        provider.value,
        verification.outcome.value,
        verification.submission_state or "unknown",
    )
    return (
        outcome,
        verification.background_submission_blocked,
        keep_idle_budget_claim,
        verification.browser_launch_failed,
    )


async def _restore_authenticated_account(
    session_factory: async_sessionmaker[AsyncSession],
    registry: ProviderRuntimePrewarmRegistry,
    account_runtime: _EnabledAccountRuntime,
) -> RailProviderAuthStatus:
    """Persist a generation-current authenticated session and resume stalled watches."""

    provider = account_runtime.provider
    credentials = account_runtime.credentials
    outcome: RailProviderAuthStatus = "not_checked"
    registry.record_submission_failure(
        provider, credentials.credential_version, retry_after_seconds=None
    )
    try:
        async with session_factory() as session:
            account = await update_provider_auth_status(
                session,
                provider,
                "authenticated",
                expected_credential_version=credentials.credential_version,
                expected_account_id=account_runtime.account_id,
                commit=False,
            )
            if (
                account is None
                or account.credential_version != credentials.credential_version
                or account.last_authenticated_at is None
            ):
                await session.rollback()
            else:
                from .auth_recovery_runtime import (
                    resume_watches_after_verified_provider_login,
                )

                await resume_watches_after_verified_provider_login(
                    session,
                    provider,
                    account.last_authenticated_at,
                    credential_version=credentials.credential_version,
                )
                await session.commit()
                outcome = "authenticated"
                # The persisted authenticated write clears the durable halt pair, so the
                # process-local fence and the protection retry clock are superseded too,
                # exactly as a successful prewarm's finish_prewarm would drop them.
                registry.clear_protection_halt(provider)
                registry.prewarm_retry_state.pop(provider, None)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- database/provider details stay redacted.
        outcome = "failed"
        LOGGER.warning(
            "Provider runtime authenticated-session persistence failed provider=%s",
            provider.value,
        )
    registry.outcomes[provider] = outcome
    return outcome


async def _restore_locally_reusable_session(
    session_factory: async_sessionmaker[AsyncSession],
    registry: ProviderRuntimePrewarmRegistry,
    account_runtime: _EnabledAccountRuntime,
    snapshot: _ProviderSessionRuntimeSnapshot | None,
) -> RailProviderAuthStatus | None:
    """Reconcile a ready same-generation actor without another external login."""

    if (
        snapshot is None
        or not registry.has_current_session_evidence(snapshot)
        or snapshot.credential_generation != str(account_runtime.credentials.credential_version)
    ):
        return None
    outcome = await _restore_authenticated_account(
        session_factory,
        registry,
        account_runtime,
    )
    LOGGER.info(
        "Provider runtime reusable session reconciled provider=%s outcome=%s",
        account_runtime.provider.value,
        outcome,
    )
    return outcome


async def prewarm_provider_sessions(
    session_factory: async_sessionmaker[AsyncSession],
    verifier: ProviderLoginVerifier,
    registry: ProviderRuntimePrewarmRegistry,
) -> None:
    """Reconcile every enabled account and persist only generation-current success."""

    try:
        await recover_provider_sessions_once(session_factory, verifier, registry)
    finally:
        registry.completed = True


async def recover_provider_sessions_once(
    session_factory: async_sessionmaker[AsyncSession],
    verifier: ProviderLoginVerifier,
    registry: ProviderRuntimePrewarmRegistry,
) -> int:
    """Reconcile every enabled account, refreshing only cold or expiring sessions."""

    attempted = 0
    for provider in SUPPORTED_ACCOUNT_PROVIDERS:
        async with session_factory() as session:
            account_runtime = await _load_enabled_account_runtime(session, provider)
            await session.rollback()
        if account_runtime is None:
            registry.outcomes[provider] = "not_checked"
            registry.forget_provider(provider)
            continue

        registry.observe_account(provider, account_runtime.account_id)
        submission_failure = registry.provider_submission_failures.get(provider)
        if (
            submission_failure is not None
            and submission_failure[0] != account_runtime.credentials.credential_version
        ):
            registry.record_submission_failure(
                provider,
                account_runtime.credentials.credential_version,
                retry_after_seconds=None,
            )

        revision = account_runtime.recovery_revision
        credential_version = account_runtime.credentials.credential_version
        if account_runtime.protection_halted:
            registry.halt_after_protection_verdict(revision)
        elif not registry.is_protection_halted(revision):
            registry.clear_protection_halt(provider)
        halted = registry.is_protection_halted(revision)
        pending_halt = registry.protection_halt_pending.get(provider)
        if pending_halt is not None:
            # A halt verdict whose pair write failed is fenced durably by the pending
            # fence columns for every process while this retry runs; re-attempt both
            # phases (fence, then revision-bound pair CAS) on every tick until the
            # pair is durable, a rotation retires the verdict, or a verified login
            # clears it (t_be9d4470 + t_8aaf64ca, REPORT #270 item 1).
            if account_runtime.protection_halted or pending_halt != revision:
                registry.protection_halt_pending.pop(provider, None)
            else:
                if await _persist_protection_halt(session_factory, account_runtime, revision):
                    registry.protection_halt_pending.pop(provider, None)
                # Re-read after the CAS rather than recovering from a stale status.
                # Retrying this write needs neither demand nor a provider call.
                continue
        recoverable = account_runtime.auth_status in RECOVERABLE_PROVIDER_AUTH_STATUSES
        recovery_started = registry.auth_revision_started_count(revision)
        recovery_verdicts = registry.auth_revision_attempt_count(revision)
        recovery_attempt = recoverable and registry.recovery_attempt_allowed(
            account_runtime.auth_status, recovery_verdicts
        )
        try:
            snapshot = await verifier.session_snapshot(provider)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- runtime telemetry is best-effort and redacted.
            snapshot = None
            LOGGER.warning("Provider runtime session snapshot failed provider=%s", provider.value)
        registry.observe_unbound_cold(
            provider, credential_version, snapshot, now=asyncio.get_running_loop().time()
        )
        if snapshot is not None and snapshot.state is ProviderSessionRuntimeState.AUTHENTICATING:
            # Do not queue a keepalive behind a reservation or explicit verification.
            continue
        if recoverable and not recovery_attempt and not halted:
            continue

        loop = asyncio.get_running_loop()
        now = loop.time()
        matching_ready = (
            snapshot is not None
            and snapshot.state is ProviderSessionRuntimeState.READY
            and snapshot.locally_reusable
            and snapshot.credential_generation == str(credential_version)
        )
        current_evidence = (
            matching_ready
            and snapshot is not None
            and registry.has_current_session_evidence(snapshot)
        )
        if provider is Provider.KORAIL and not current_evidence:
            if registry.outcome_for(provider) in {None, "authenticated"}:
                registry.outcomes[provider] = "not_checked"
            if account_runtime.auth_status == "authenticated":
                # Log guard 1 (t_47c29c90): this transition was silent during the
                # 2026-12-03 incident, so the demotion moment could not be pinned from
                # the logs. Only provider values and integer ages cross this line.
                LOGGER.info(
                    "Provider runtime session evidence expired provider=%s "
                    "last_verified_age_seconds=%s; demoting the stored authenticated "
                    "row to not_checked",
                    provider.value,
                    "unknown"
                    if snapshot is None or snapshot.last_verified_age_seconds is None
                    else int(snapshot.last_verified_age_seconds),
                )
                # Publish not_checked and the verified owner's pending release
                # together. A restart can finish the release without guessing
                # which request produced a READY snapshot or a Redis marker.
                account_id = account_runtime.account_id
                async with session_factory.begin() as session:
                    if not await _mark_provider_session_not_checked(
                        session,
                        provider,
                        expected_account_id=account_id,
                        expected_credential_version=credential_version,
                        expected_updated_at=account_runtime.updated_at,
                    ):
                        continue
                    owner = await _defer_idle_login_release(
                        session, provider, account_id, credential_version
                    )
                store = registry.idle_login_budget
                if owner is not None and store is not None:
                    if not await _release_idle_login_claim(
                        session_factory, store, provider, account_id, credential_version, owner
                    ):
                        continue
        keepalive_demand: bool | None = None
        idle_budget_admitted = False
        if recovery_attempt or account_runtime.auth_status == "not_checked":
            # Path B (recovery/restore) crosses the same demand gate as refresh before it
            # spends the revision budget or flips the stored status; a demand-less restore
            # would still reconcile the account and retire the immediate-retry allowance.
            # Exception (t_31836f42): while the stored status is "not_checked" only, a
            # generation-current READY adapter snapshot is already-paid evidence (a
            # boot/keepalive prewarm or the sidecar's own re-login succeeded while no
            # watch existed). Reconciling it spends no submission and no budget, and
            # skipping it would strand last_auth_status=not_checked and surface a false
            # "unverified" reading in UI and inspections. Recoverable statuses keep the
            # full demand gate (t_7f4dcb8d budget contract).
            if current_evidence and account_runtime.auth_status == "not_checked":
                keepalive_demand = True
            else:
                keepalive_demand = await _has_session_keepalive_demand(session_factory, provider)
                if (
                    keepalive_demand is True
                    and provider is Provider.KORAIL
                    and registry.idle_login_budget is not None
                ):
                    # Option B (t_b74b7077): remember that live demand was observed
                    # for this account connection. Since t_258a204a the observation
                    # no longer gates the idle-login budget — it is an operational
                    # marker (the stagnation reading and redis inspection use it),
                    # best-effort: a lost observation never fails the tick. The
                    # t_31836f42 evidence path above is not an observation of demand
                    # and is deliberately not recorded.
                    await registry.idle_login_budget.record_demand_observed(
                        provider, account_runtime.account_id, credential_version
                    )
            # Evidence can expire before the keepalive interval, or with too
            # little reuse time left for a regular probe. Don't wait for either
            # timer to reconcile not_checked. The sidecar checks login first.
            demandless_probe_reaches_recovery = (
                provider is Provider.KORAIL
                and not halted
                and account_runtime.auth_status == "not_checked"
                and matching_ready
                and not current_evidence
                and registry.korail_session_keepalive_seconds > 0
            )
            if keepalive_demand is None:
                continue
            if (
                keepalive_demand is False
                and provider is Provider.KORAIL
                and account_runtime.auth_status == "not_checked"
                and registry.idle_login_budget is not None
            ):
                # Settle an interrupted demotion before demand-less admission.
                # A failed owner read is not evidence of a free slot.
                try:
                    resettled = await _resettle_idle_login_claim(
                        session_factory,
                        registry.idle_login_budget,
                        provider,
                        account_runtime.account_id,
                        credential_version,
                    )
                except Exception:  # noqa: BLE001 -- unknown settlement denies admission.
                    resettled = False
                if not resettled:
                    LOGGER.warning(
                        "Provider runtime idle login settlement pending provider=%s",
                        provider.value,
                    )
                    continue
            if keepalive_demand is not True and not demandless_probe_reaches_recovery:
                # Option B (t_b74b7077, relaxed by t_258a204a): the demand-less budget
                # is the only remaining entry for a cold not_checked account and no
                # longer needs a demand observation within the last 24h.
                # keepalive_demand None (a read error) keeps the original gate; only
                # an observed demand-free state can spend the budget.
                if keepalive_demand is False:
                    idle_budget_admitted = await registry.idle_login_budget_admits(
                        provider,
                        account_runtime.account_id,
                        credential_version,
                        auth_status=account_runtime.auth_status,
                        halted=halted,
                        matching_ready=matching_ready,
                        snapshot_blocked=(
                            snapshot is not None
                            and snapshot.state is ProviderSessionRuntimeState.BLOCKED
                        ),
                    )
                if not idle_budget_admitted:
                    continue
            if keepalive_demand is True:
                restored = await _restore_locally_reusable_session(
                    session_factory, registry, account_runtime, snapshot
                )
                if restored is not None:
                    if recovery_attempt:
                        registry.mark_auth_revision_started(revision)
                        registry.mark_auth_revision_attempted(revision)
                    registry.finish_prewarm(provider, credential_version, outcome=restored, now=now)
                    attempted += 1
                    continue
        elif current_evidence and (
            halted or registry.outcome_for(provider) in {None, "authenticated", "not_checked"}
        ):
            registry.outcomes[provider] = "authenticated"
            registry.finish_prewarm(provider, credential_version, outcome="authenticated", now=now)
            if account_runtime.protection_halted:
                await _clear_persisted_protection_halt(session_factory, account_runtime, revision)
            halted = False

        snapshot_blocked = (
            snapshot is not None and snapshot.state is ProviderSessionRuntimeState.BLOCKED
        )
        if halted or snapshot_blocked or account_runtime.auth_status == "provider_blocked":
            retry = registry.prewarm_retry_state.get(provider)
            if retry is None or retry[0] != credential_version:
                # Rehydrate the first KORAIL background interval without counting a
                # new submission. Ordinary sidecar blocks keep the generic interval.
                registry.finish_prewarm(
                    provider,
                    credential_version,
                    outcome="provider_blocked",
                    now=now,
                    rehydrated_halt=account_runtime.protection_halted,
                )
                continue
            if now < retry[2]:
                continue

        keepalive_probe_age: int | None = None
        if matching_ready and snapshot is not None:
            age = snapshot.last_verified_age_seconds
            probe_due = registry.session_keepalive_due(provider, age) or (
                provider is Provider.KORAIL
                and registry.korail_session_keepalive_seconds > 0
                and age is None
            )
            # The additional early recovery is only enabled with a durable
            # budget. A just-demoted row is reloaded at the next 10s tick.
            early_recheck = (
                provider is Provider.KORAIL
                and registry.idle_login_budget is not None
                and registry.korail_session_keepalive_seconds > 0
                and account_runtime.auth_status == "not_checked"
                and not current_evidence
            )
            if probe_due or early_recheck:
                keepalive_probe_age = int(age or 0)
            elif (
                snapshot.local_reuse_remaining_seconds is not None
                and snapshot.local_reuse_remaining_seconds
                > registry.session_refresh_threshold_seconds(
                    provider, age, snapshot.local_reuse_remaining_seconds
                )
            ):
                continue
        # A demand already evaluated by the recovery gate above is reused, so one tick
        # never pays for the same single-row SELECT twice.
        if keepalive_demand is None:
            keepalive_demand = await _has_session_keepalive_demand(session_factory, provider)
            if (
                keepalive_demand is True
                and provider is Provider.KORAIL
                and registry.idle_login_budget is not None
            ):
                # Option B (t_b74b7077, review fix ③): normal surveillance also
                # observes live demand, so the operational marker survives a
                # "normal watch -> demand 0 -> cold restart" transition. Only a
                # demand read here counts; the recovery branch records its own
                # observation and the t_31836f42 evidence promotion is not demand.
                await registry.idle_login_budget.record_demand_observed(
                    provider, account_runtime.account_id, credential_version
                )
        if keepalive_demand is None:
            continue
        if not keepalive_demand and not idle_budget_admitted:
            if keepalive_probe_age is None or provider is not Provider.KORAIL or halted:
                continue
            # A negative official probe can fall through to a submission in
            # the same call. Fence that fallback like a demandless cold login.
            idle_budget_admitted = registry.idle_login_budget is not None
        if not registry.begin_prewarm(
            provider,
            credential_version,
            now=now,
            bypass_backoff=(
                recovery_attempt
                and recovery_started == 0
                and not halted
                and account_runtime.auth_status != "provider_blocked"
            ),
        ):
            continue
        # Correlation id for this admitted attempt (t_8754df0e): the defer line and the
        # runtime-status login_gate carry the same id, so one blocked probe is traceable
        # from the due moment through the gate to the next-admission estimate.
        attempt_provider_call_id = _new_log_id()
        outcome: RailProviderAuthStatus | None = None
        deferred = False
        background_submission_blocked = False
        store = registry.idle_login_budget if provider is Provider.KORAIL else None
        account_id = account_runtime.account_id
        automatic_claimed = False
        idle_budget_claimed = False
        keep_idle_budget_claim = True
        browser_launch_failed = False
        started = False
        try:
            if store is not None:
                delay = await store.reserve_automatic(
                    provider, account_id, attempt_provider_call_id
                )
                if delay != 0:
                    registry.defer_automatic_budget(provider, account_id, delay, loop.time())
                    continue
                automatic_claimed = True
            if idle_budget_admitted:
                if store is None or not await store.reserve_budget(
                    provider, account_id, credential_version, attempt_provider_call_id
                ):
                    continue
                idle_budget_claimed = True
            # Either reservation can outlive an unlink or a credential rotation.
            # Never hold the account lock over a provider call; check again on write.
            if provider is Provider.KORAIL:
                async with session_factory() as session:
                    if not await account_runtime.still_enabled(session):
                        continue
            if idle_budget_claimed:
                LOGGER.info(
                    "Provider runtime idle login admitted provider=%s credential_version=%d "
                    "provider_call_id=%s",
                    provider.value,
                    credential_version,
                    attempt_provider_call_id,
                )
            if keepalive_probe_age is not None:
                # Log guard 2 (t_47c29c90): logged only once admitted, so a backoff or an
                # in-flight attempt does not repeat this line on every tick. The demand
                # field distinguishes an idle demand-less retry (the demotion recovery
                # path) from a watch-driven probe.
                LOGGER.info(
                    "Provider runtime session keepalive due provider=%s "
                    "last_verified_age_seconds=%d demand=%s provider_call_id=%s",
                    provider.value,
                    keepalive_probe_age,
                    keepalive_demand,
                    attempt_provider_call_id,
                )
            started = True
            (
                outcome,
                background_submission_blocked,
                keep_idle_budget_claim,
                browser_launch_failed,
            ) = await _prewarm_account(
                session_factory,
                verifier,
                registry,
                account_runtime,
                idle_budget_owner=attempt_provider_call_id if idle_budget_claimed else None,
            )
            attempted += 1
            if outcome == "authenticated" and account_runtime.auth_status != "authenticated":
                # Log guard 3 (t_47c29c90): a demotion/parked stored status was just
                # restored. Together with the "evidence expired" and "keepalive due"
                # lines this pins the incident window that used to be silent.
                LOGGER.info(
                    "Provider runtime session recovered provider=%s stored_status=%s "
                    "outcome=authenticated",
                    provider.value,
                    account_runtime.auth_status,
                )
        except _ProviderCooldownDeferred as error:
            keep_idle_budget_claim = False
            deferred = True
            registry.defer_prewarm(
                provider,
                retry_after_seconds=error.retry_after_seconds,
                now=loop.time(),
                reason=error.reason,
                provider_call_id=attempt_provider_call_id,
            )
            # Option A (t_8754df0e): the 2026-12-04 freeze swallowed exactly this defer
            # with no log and no state outside the process. Only the gate name, the
            # closed reason token, an integer window, and the call id cross this line.
            LOGGER.info(
                "Provider runtime login gate deferred provider=%s gate=provider_cooldown "
                "reason=%s retry_after_seconds=%s provider_call_id=%s",
                provider.value,
                error.reason,
                error.retry_after_seconds,
                attempt_provider_call_id,
            )
        finally:
            registry.finish_prewarm(
                provider,
                credential_version,
                outcome=outcome,
                now=loop.time(),
                background_submission_blocked=background_submission_blocked,
            )
            if started and recovery_attempt and not deferred:
                # A local or actual provider attempt retires immediate retry; admission
                # deferral only schedules the next tick and consumes no revision budget.
                registry.mark_auth_revision_started(revision)
            if recovery_attempt and registry.consumes_recovery_budget(outcome):
                # Spend the budget only once this tick produced a provider verdict. An
                # adapter outage never reached the credential check, so it must not
                # exhaust recovery before the adapter is reachable again.
                registry.mark_auth_revision_attempted(revision)
            if outcome == "provider_blocked" and (
                not recovery_attempt or background_submission_blocked
            ):
                registry.halt_after_protection_verdict(revision)
                # Publish before awaiting the write. The API gate can now see this
                # verdict even if the halt transaction is in flight or rolls back;
                # _persist_protection_halt then commits the durable pending fence
                # first so processes without this registry also close before the
                # pair itself is durable (REPORT #270 item 1).
                registry.protection_halt_pending[provider] = revision
                if await _persist_protection_halt(session_factory, account_runtime, revision):
                    registry.protection_halt_pending.pop(provider, None)
            if (
                idle_budget_claimed
                and store is not None
                and (not started or not keep_idle_budget_claim)
            ):
                await store.refund_budget(
                    provider, account_id, credential_version, attempt_provider_call_id
                )
            if automatic_claimed and store is not None:
                # Confirmed no-dispatch success is a keepalive, not a login.
                # A pre-submission browser-launch failure never reached the
                # provider, so it does not count against the rolling budget;
                # other failures (including post-submission ones),
                # cancellation and uncertain responses remain charged. A
                # cooldown is not an attempt.
                await store.finish_automatic(
                    provider,
                    account_id,
                    attempt_provider_call_id,
                    refund=not started
                    or deferred
                    or browser_launch_failed
                    or (outcome == "authenticated" and not keep_idle_budget_claim),
                )
    return attempted


# Keep the previous internal name for downstream imports while the behavior now also
# covers provider-blocked revisions. New code should use ``recover_provider_sessions_once``.
recover_auth_required_provider_sessions_once = recover_provider_sessions_once


async def maintain_provider_sessions(
    session_factory: async_sessionmaker[AsyncSession],
    verifier: ProviderLoginVerifier,
    registry: ProviderRuntimePrewarmRegistry,
    *,
    interval_seconds: float = PROVIDER_AUTH_RECOVERY_INTERVAL_SECONDS,
    heartbeat_interval_seconds: float = PROVIDER_RUNTIME_HEARTBEAT_INTERVAL_SECONDS,
) -> None:
    """Reconcile enabled provider sessions with bounded refresh and failure backoff."""

    loop = asyncio.get_running_loop()
    last_heartbeat = float("-inf")
    ticks = 0
    while True:
        await asyncio.sleep(interval_seconds)
        ticks += 1
        # Option A item 3 (t_8754df0e): prove the loop is alive — the incident could not
        # tell a parked admission gate from a dead loop. The first tick logs so a
        # restart pins loop start; later lines are at most every
        # heartbeat_interval_seconds. Only integers and closed enum/bool fields cross.
        now = loop.time()
        if now - last_heartbeat >= heartbeat_interval_seconds:
            last_heartbeat = now
            LOGGER.info(
                "Provider runtime maintenance heartbeat ticks=%s interval_seconds=%s "
                "keepalive_seconds=%s prewarm_completed=%s",
                ticks,
                interval_seconds,
                registry.korail_session_keepalive_seconds,
                registry.completed,
            )
        try:
            with _MaintenanceGate.configured().operation():
                if not registry.completed:
                    await prewarm_provider_sessions(session_factory, verifier, registry)
                else:
                    await recover_provider_sessions_once(
                        session_factory,
                        verifier,
                        registry,
                    )
        except _MaintenanceClosed:
            continue
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- database/provider details stay redacted.
            LOGGER.warning("Provider runtime maintenance tick failed")


async def run_provider_session_manager(
    session_factory: async_sessionmaker[AsyncSession],
    verifier: ProviderLoginVerifier,
    registry: ProviderRuntimePrewarmRegistry,
    *,
    interval_seconds: float = PROVIDER_AUTH_RECOVERY_INTERVAL_SECONDS,
) -> None:
    """Warm stored accounts at startup, then keep each enabled session reusable."""

    try:
        with _MaintenanceGate.configured().operation():
            await prewarm_provider_sessions(session_factory, verifier, registry)
    except _MaintenanceClosed:
        pass
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- database/provider details stay redacted.
        # Lifespan starts this manager only once. Leave recovery to the next
        # scheduled tick, with the same admission gates and attempt budgets.
        LOGGER.warning("Provider runtime startup prewarm failed")
    await maintain_provider_sessions(
        session_factory,
        verifier,
        registry,
        interval_seconds=interval_seconds,
    )


async def _persist_protection_halt(
    session_factory: async_sessionmaker[AsyncSession],
    account_runtime: _EnabledAccountRuntime,
    revision: tuple[Provider, int, int],
) -> bool:
    """Persist the halt for the revision a keepalive login saw protection on.

    Two phases (REPORT #270 item 1): first commit the durable pending fence so
    every other process' create and claim gate closes while the halt pair is
    still unpersisted, then commit the pair — whose statement clears the fence
    columns, so no gate window opens between the two writes.

    Returns True when the caller may consider the verdict settled — the pair is
    durable or a revision-bound compare-and-swap on either fence proved the
    verdict stale — and False only when a transient failure left the verdict
    unpersisted. The caller then keeps it in ``protection_halt_pending`` and the
    recovery tick re-attempts both phases until settled; while the pair keeps
    failing, the durable fence — not this process's memory — is what other
    processes read, and a full database outage already fails their gates closed
    on their own read.
    """
    try:
        async with session_factory() as session:
            marked = await _mark_provider_protection_halt_pending(
                session,
                account_runtime.provider,
                expected_credential_version=revision[1],
                expected_revision_micros=revision[2],
            )
        if not marked:
            # A CAS miss settles the verdict even at the fence phase: the revision it
            # would fence already rotated, so neither phase may fence a newer
            # generation with this verdict, and a stale fence expires with the row.
            return True
        async with session_factory() as session:
            await record_provider_protection_halt(
                session,
                account_runtime.provider,
                expected_credential_version=revision[1],
                expected_revision_micros=revision[2],
            )
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- database details stay redacted.
        LOGGER.warning(
            "Provider runtime protection-halt persistence failed provider=%s",
            account_runtime.provider.value,
        )
        return False
    # A CAS miss also settles the verdict: the revision it fenced already rotated, so
    # no pending retry can or should fence the newer generation with this verdict.
    return True


async def _clear_persisted_protection_halt(
    session_factory: async_sessionmaker[AsyncSession],
    account_runtime: _EnabledAccountRuntime,
    revision: tuple[Provider, int, int],
) -> None:
    """Drop the persisted halt that an official positive session superseded.

    The compare-and-swap binds to the halted revision, so a stale clear can never
    erase a newer fence. If the write fails, the halt stays active and the next
    positive session retries it, which keeps the fail-closed side safe.
    """
    verified_at = datetime.now(UTC)
    try:
        async with session_factory() as session:
            cleared = await clear_provider_protection_halt(
                session,
                account_runtime.provider,
                expected_credential_version=revision[1],
                expected_revision_micros=revision[2],
                expected_updated_at=account_runtime.updated_at,
                commit=False,
            )
            if not cleared:
                await session.rollback()
                return
            # Watches deferred while the halt was active parked themselves outside
            # the due selector with no retry clock. The official positive session
            # is the verification event that releases them, exactly as a fresh
            # successful login would, so resume in the same transaction that
            # clears the fence.
            from .auth_recovery_runtime import resume_watches_after_verified_provider_login

            await resume_watches_after_verified_provider_login(
                session,
                account_runtime.provider,
                verified_at,
                credential_version=revision[1],
            )
            await session.commit()
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- database details stay redacted.
        LOGGER.warning(
            "Provider runtime protection-halt clear failed provider=%s",
            account_runtime.provider.value,
        )
