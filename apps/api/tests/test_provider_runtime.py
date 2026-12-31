from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

import httpx2
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

import rail_waitlist.provider_account_management.runtime as provider_runtime_module
from rail_waitlist.domain import Provider, ReservationPolicy, WatchStatus
from rail_waitlist.idempotency.models import IdempotencyRecord
from rail_waitlist.korail_browser_seat_source import KorailBrowserSeatSource
from rail_waitlist.korail_sidecar.client import HttpBrowserAdapterTransport
from rail_waitlist.models import RailProviderAccount, Watch, WatchTransitionHistory
from rail_waitlist.provider_account_management.application import (
    clear_provider_protection_halt,
    delete_provider_account,
    has_authenticated_provider_account,
    record_provider_protection_halt,
    upsert_provider_account,
)
from rail_waitlist.provider_account_management.idle_login_budget import (
    IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS,
    MemoryIdleLoginBudgetStore,
    RedisIdleLoginBudgetStore,
)
from rail_waitlist.provider_account_management.models import auth_revision_micros
from rail_waitlist.provider_account_management.protection_gate import provider_protection_halted
from rail_waitlist.provider_account_management.runtime import (
    ProviderRuntimePrewarmRegistry,
    maintain_provider_sessions,
    prewarm_provider_sessions,
    recover_provider_sessions_once,
)
from rail_waitlist.provider_account_management.schemas import RailProviderAccountUpsert
from rail_waitlist.provider_call_context import new_log_id
from rail_waitlist.provider_login_verification import (
    ProviderLoginVerification,
    ProviderLoginVerificationOutcome,
    ProviderLoginVerifier,
    ProviderSessionRuntimeSnapshot,
    ProviderSessionRuntimeState,
)
from rail_waitlist.security import secret_box


@dataclass
class StubRuntimeVerifier:
    prewarm_calls: list[tuple[Provider, int]] = field(default_factory=list)
    outcomes: dict[Provider, ProviderLoginVerificationOutcome] = field(default_factory=dict)
    snapshots: dict[Provider, ProviderSessionRuntimeSnapshot] = field(default_factory=dict)
    verifications: dict[Provider, ProviderLoginVerification] = field(default_factory=dict)

    async def prewarm(self, provider, credentials):
        self.prewarm_calls.append((provider, credentials.credential_version))
        if provider in self.verifications:
            return self.verifications[provider]
        outcome = self.outcomes.get(
            provider,
            ProviderLoginVerificationOutcome.AUTHENTICATED,
        )
        if outcome is ProviderLoginVerificationOutcome.AUTHENTICATED:
            self.snapshots[provider] = runtime_snapshot(
                provider,
                credential_generation=str(credentials.credential_version),
            )
        return ProviderLoginVerification(outcome)

    async def session_snapshot(self, provider):
        return self.snapshots.get(provider) or ProviderSessionRuntimeSnapshot(
            provider=provider,
            state=ProviderSessionRuntimeState.READY,
            credential_generation="4",
            created_age_seconds=12.0,
            last_verified_age_seconds=3.0,
            last_used_age_seconds=1.0,
            local_reuse_remaining_seconds=240.0,
            locally_reusable=True,
        )


def runtime_snapshot(
    provider: Provider,
    *,
    state: ProviderSessionRuntimeState = ProviderSessionRuntimeState.READY,
    credential_generation: str | None = "4",
    remaining_seconds: float | None = 240.0,
    last_verified_age_seconds: float | None = 3.0,
    locally_reusable: bool = True,
) -> ProviderSessionRuntimeSnapshot:
    return ProviderSessionRuntimeSnapshot(
        provider=provider,
        state=state,
        credential_generation=credential_generation,
        created_age_seconds=12.0,
        last_verified_age_seconds=last_verified_age_seconds,
        last_used_age_seconds=1.0,
        local_reuse_remaining_seconds=remaining_seconds,
        locally_reusable=locally_reusable,
    )


def _cold_snapshot(provider: Provider) -> ProviderSessionRuntimeSnapshot:
    return runtime_snapshot(
        provider,
        state=ProviderSessionRuntimeState.COLD,
        credential_generation=None,
        remaining_seconds=None,
        locally_reusable=False,
    )


async def _seed_account(
    app,
    *,
    auth_status: str,
    provider: Provider = Provider.KORAIL,
    credential_version: int = 9,
    login_id: str = "1234567890",
    updated_at: datetime | None = None,
    account_id: str | None = None,
) -> str:
    account = RailProviderAccount(
        provider=provider,
        credentials_ciphertext=secret_box.encrypt_dict(
            {
                "login_method": "membership_number",
                "login_id": login_id,
                "password": "***",
            }
        ),
        enabled=True,
        credential_version=credential_version,
        last_auth_status=auth_status,
        updated_at=updated_at or (datetime.now(UTC) - timedelta(minutes=1)),
    )
    if account_id is not None:
        # Option B (t_b74b7077): the idle-login budget store keys on the stable
        # account row identifier, so tests pin it instead of the generated uuid.
        account.id = account_id
    async with app.state.test_session_factory() as session:
        session.add(account)
        await session.commit()
    return account.id


def _clear_backoff(registry: ProviderRuntimePrewarmRegistry, credential_version: int = 9) -> None:
    """Let the next tick run immediately without asserting on wall-clock delays."""

    retry = registry.prewarm_retry_state.get(Provider.KORAIL)
    failure_count = retry[1] if retry is not None else 1
    registry.prewarm_retry_state[Provider.KORAIL] = (credential_version, failure_count, 0.0)


async def test_startup_prewarm_recovers_enabled_auth_required_account_and_watch(app) -> None:
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=now - timedelta(hours=1),
                updated_at=now - timedelta(hours=1),
            )
        )
        session.add(
            RailProviderAccount(
                provider=Provider.SRT,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "0987654321",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=2,
                last_auth_status="auth_required",
                updated_at=now - timedelta(minutes=5),
            )
        )
        watch = Watch(
            provider=Provider.SRT,
            origin="수서",
            destination="부산",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(9),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="startup-prewarm-auth-required",
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.RESERVING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="reservation_auth_required",
                created_at=now - timedelta(minutes=1),
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            ),
            Provider.SRT: runtime_snapshot(
                Provider.SRT,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            ),
        }
    )
    registry = ProviderRuntimePrewarmRegistry()
    await prewarm_provider_sessions(
        app.state.test_session_factory,
        verifier,
        registry,
    )

    assert verifier.prewarm_calls == [(Provider.SRT, 2)]
    assert registry.completed
    assert registry.outcome_for(Provider.KORAIL) == "not_checked"
    assert registry.outcome_for(Provider.SRT) == "authenticated"
    async with app.state.test_session_factory() as session:
        accounts = {
            account.provider: account
            for account in (await session.scalars(select(RailProviderAccount))).all()
        }
        resumed_watch = await session.get(Watch, watch_id)
        assert accounts[Provider.KORAIL].last_auth_status == "not_checked"
        assert accounts[Provider.SRT].last_auth_status == "authenticated"
        assert accounts[Provider.SRT].last_authenticated_at is not None
        assert resumed_watch is not None
        assert resumed_watch.status is WatchStatus.SCHEDULED


@pytest.mark.parametrize(
    ("outcome", "registry_status", "expected_status"),
    [
        (ProviderLoginVerificationOutcome.AUTH_REQUIRED, "auth_required", "not_checked"),
        (
            ProviderLoginVerificationOutcome.PROVIDER_BLOCKED,
            "provider_blocked",
            "provider_blocked",
        ),
        (ProviderLoginVerificationOutcome.FAILED, "failed", "not_checked"),
    ],
)
async def test_startup_prewarm_failure_preserves_success_history_without_an_authenticated_session(
    app,
    outcome: ProviderLoginVerificationOutcome,
    registry_status: str,
    expected_status: str,
) -> None:
    await _seed_watch(app)
    successful_at = datetime.now(UTC) - timedelta(hours=1)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=successful_at,
                updated_at=successful_at,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: outcome},
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry()
    await prewarm_provider_sessions(app.state.test_session_factory, verifier, registry)

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        # Under the merged contract a protection verdict demotes the stored status to
        # provider_blocked (halt write), while any other failed verdict leaves no
        # session evidence and the keepalive pre-check demotes it to not_checked.
        # Every failure still keeps the success record and the fenced revision.
        assert account.last_auth_status == expected_status
        assert account.last_authenticated_at is not None
        assert account.last_authenticated_at.replace(tzinfo=UTC) == successful_at
        assert account.updated_at.replace(tzinfo=UTC) == successful_at
    assert registry.outcome_for(Provider.KORAIL) == registry_status


@dataclass
class ConcurrentCredentialReplacementVerifier(StubRuntimeVerifier):
    session_factory: object | None = None

    async def prewarm(self, provider, credentials):
        result = await super().prewarm(provider, credentials)
        assert self.session_factory is not None
        async with self.session_factory() as session:
            account = await session.scalar(
                select(RailProviderAccount).where(RailProviderAccount.provider == provider)
            )
            assert account is not None
            account.credential_version += 1
            await session.commit()
        return result


async def test_startup_prewarm_success_does_not_persist_stale_credential_generation(app) -> None:
    await _seed_watch(app)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="auth_required",
                updated_at=datetime.now(UTC),
            )
        )
        await session.commit()

    verifier = ConcurrentCredentialReplacementVerifier(
        session_factory=app.state.test_session_factory,
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry()
    await prewarm_provider_sessions(app.state.test_session_factory, verifier, registry)

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        assert account.credential_version == 5
        assert account.last_auth_status == "auth_required"
    assert registry.outcome_for(Provider.KORAIL) == "not_checked"


async def test_later_auth_required_revision_is_recovered_once_and_resumes_watch(app) -> None:
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=7,
                last_auth_status="auth_required",
                updated_at=now,
            )
        )
        watch = Watch(
            provider=Provider.KORAIL,
            origin="대전",
            destination="서울",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(9),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="runtime-auth-recovery-success",
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.RESERVING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="reservation_auth_required",
                created_at=now,
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    verifier = StubRuntimeVerifier()
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 7)]

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        resumed_watch = await session.get(Watch, watch_id)
        assert account is not None
        assert account.last_auth_status == "authenticated"
        assert account.last_authenticated_at is not None
        assert resumed_watch is not None
        assert resumed_watch.status is WatchStatus.SCHEDULED


async def test_ready_srt_provider_blocked_session_is_reconciled_without_relogin(app) -> None:
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.SRT,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "0987654321",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=1,
                last_auth_status="provider_blocked",
                updated_at=now,
            )
        )
        watch = Watch(
            provider=Provider.SRT,
            origin="대전",
            destination="수서",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(21),
            time_to=time(23, 30),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="runtime-srt-provider-blocked-recovery",
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.RESERVING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="reservation_provider_blocked",
                created_at=now,
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.SRT: ProviderSessionRuntimeSnapshot(
                provider=Provider.SRT,
                state=ProviderSessionRuntimeState.READY,
                credential_generation="1",
                created_age_seconds=15.0,
                last_verified_age_seconds=2.0,
                last_used_age_seconds=1.0,
                local_reuse_remaining_seconds=240.0,
                locally_reusable=True,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    assert verifier.prewarm_calls == []

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.SRT)
        )
        resumed_watch = await session.get(Watch, watch_id)
        assert account is not None
        assert account.last_auth_status == "authenticated"
        assert account.last_authenticated_at is not None
        assert resumed_watch is not None
        assert resumed_watch.status is WatchStatus.SCHEDULED
        latest_transition = await session.scalar(
            select(WatchTransitionHistory)
            .where(WatchTransitionHistory.watch_id == watch_id)
            .order_by(WatchTransitionHistory.created_at.desc())
            .limit(1)
        )
        assert latest_transition is not None
        assert latest_transition.reason == "provider_login_reverified_after_provider_block"


async def test_provider_blocked_observation_watch_resumes_with_an_immediate_due_check(
    app,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    deferred_until = now + timedelta(minutes=5)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="provider_blocked",
                updated_at=now,
            )
        )
        watch = Watch(
            provider=Provider.KORAIL,
            origin="대전",
            destination="서울",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(9),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.NOTIFY_ONLY,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="runtime-korail-provider-blocked-observation-recovery",
            cooldown_until=deferred_until,
            next_check_at=deferred_until,
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.WATCHING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="provider_account_provider_blocked_before_observation",
                created_at=now,
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    monkeypatch.setattr(
        "rail_waitlist.watch_management.transition_runtime.get_execution_provider",
        lambda _provider: SimpleNamespace(
            capabilities=lambda: SimpleNamespace(seat_monitoring=True)
        ),
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            StubRuntimeVerifier(),
            registry,
        )
        == 1
    )

    async with app.state.test_session_factory() as session:
        resumed_watch = await session.get(Watch, watch_id)
        assert resumed_watch is not None
        assert resumed_watch.status is WatchStatus.SCHEDULED
        assert resumed_watch.cooldown_until is None
        assert resumed_watch.next_check_at is not None
        assert resumed_watch.next_check_at.replace(tzinfo=UTC) < deferred_until
        latest_transition = await session.scalar(
            select(WatchTransitionHistory)
            .where(WatchTransitionHistory.watch_id == watch_id)
            .order_by(WatchTransitionHistory.created_at.desc())
            .limit(1)
        )
        assert latest_transition is not None
        assert latest_transition.reason == "provider_login_reverified_before_observation"


async def test_blocked_srt_session_reverification_is_bounded_per_revision(app) -> None:
    await _seed_watch(app, provider=Provider.SRT)
    first_revision_at = datetime.now(UTC) - timedelta(minutes=1)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.SRT,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "0987654321",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=1,
                last_auth_status="provider_blocked",
                updated_at=first_revision_at,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        outcomes={Provider.SRT: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={
            Provider.SRT: ProviderSessionRuntimeSnapshot(
                provider=Provider.SRT,
                state=ProviderSessionRuntimeState.BLOCKED,
                credential_generation="1",
                created_age_seconds=15.0,
                last_verified_age_seconds=None,
                last_used_age_seconds=1.0,
                local_reuse_remaining_seconds=None,
                locally_reusable=False,
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    retry = registry.prewarm_retry_state[Provider.SRT]
    assert retry[0] == 1
    assert retry[1] == 1
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    assert registry.prewarm_retry_state[Provider.SRT] == retry
    registry.prewarm_retry_state[Provider.SRT] = (retry[0], retry[1], float("-inf"))
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.SRT, 1)]

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.SRT)
        )
        assert account is not None
        assert account.last_auth_status == "provider_blocked"


async def test_failed_later_auth_recovery_is_not_repeated_until_new_revision(app) -> None:
    await _seed_watch(app)
    first_revision_at = datetime.now(UTC) - timedelta(minutes=1)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=9,
                last_auth_status="auth_required",
                updated_at=first_revision_at,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.AUTH_REQUIRED}
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        account.updated_at = datetime.now(UTC)
        await session.commit()

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 0
    )
    assert verifier.prewarm_calls == [
        (Provider.KORAIL, 9),
        (Provider.KORAIL, 9),
    ]
    assert len(registry.auth_revision_attempts) == 1


async def test_adapter_outage_does_not_consume_the_auth_recovery_budget(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    for _ in range(6):
        assert (
            await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
            == 1
        )
        _clear_backoff(registry)

    # A transport failure never reached the credential check, so it must keep retrying
    # instead of stranding the account until an operator re-saves the credential.
    _revision, started, verdicts = registry.auth_revision_attempts[Provider.KORAIL]
    assert (started, verdicts) == (6, 0)
    assert len(verifier.prewarm_calls) == 6


async def test_local_failure_backoff_recovers_faster_than_a_provider_verdict(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )

    _generation, failure_count, retry_not_before = registry.prewarm_retry_state[Provider.KORAIL]
    assert failure_count == 1
    assert retry_not_before - asyncio.get_running_loop().time() <= (
        ProviderRuntimePrewarmRegistry.LOCAL_FAILURE_INITIAL_BACKOFF_SECONDS
    )


async def test_official_post_failure_waits_without_spending_credential_verdict_budget(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")
    verifier = StubRuntimeVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_submission_failed",
                retry_after_seconds=300,
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert registry.outcome_for(Provider.KORAIL) == "failed"
    assert registry.provider_submission_failures == {Provider.KORAIL: (9, 300)}
    retry = registry.prewarm_retry_state[Provider.KORAIL]
    assert 299 <= retry[2] - asyncio.get_running_loop().time() <= 300
    assert registry.auth_revision_attempts[Provider.KORAIL][1:] == (1, 0)

    # A newly persisted auth-required revision normally gets an immediate attempt.
    # The same-generation official POST failure must retain its provider retry deadline.
    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        account.updated_at = datetime.now(UTC)
        await session.commit()
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]

    # An unreachable local adapter after the deadline gets the fast local schedule.
    _clear_backoff(registry)
    verifier.verifications.clear()
    verifier.outcomes[Provider.KORAIL] = ProviderLoginVerificationOutcome.FAILED
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert registry.provider_submission_failures == {}
    generation, count, deadline = registry.prewarm_retry_state[Provider.KORAIL]
    assert (generation, count) == (9, 1)
    assert 4 <= deadline - asyncio.get_running_loop().time() <= 5


@pytest.mark.parametrize("prior_failure", [False, True])
async def test_provider_deferral_preserves_outcome_submission_state_and_revision_budget(
    app, prior_failure
) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")
    verifier = StubRuntimeVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_cooldown",
                cooldown_reason="provider_unavailable",
                retry_after_seconds=800,
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    registry.outcomes[Provider.KORAIL] = "failed"
    if prior_failure:
        registry.record_submission_failure(Provider.KORAIL, 9, retry_after_seconds=300)
        registry.prewarm_retry_state[Provider.KORAIL] = (9, 2, 0)
    failures = dict(registry.provider_submission_failures)
    retries = dict(registry.prewarm_retry_state)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert registry.provider_submission_failures == failures
    assert registry.prewarm_retry_state == retries
    assert registry.auth_revision_attempts == {}
    assert registry.prewarm_in_flight == set()
    assert registry.outcome_for(Provider.KORAIL) == "failed"
    assert (
        799
        <= registry.provider_deferred_until[Provider.KORAIL] - (asyncio.get_running_loop().time())
        <= 800
    )
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account.last_auth_status == "auth_required"
        assert account.last_authenticated_at is None


async def test_24h_cooldown_hold_blocks_keepalive_prewarm_but_not_the_loop(app) -> None:
    # Incident 2026-12-04 (t_e2dc8d7a): a single 24h protection hold - the
    # cooldown ladder's step3 cap of 86400s - made the KORAIL keepalive probe
    # stop prewarming for 7.3h. The loop itself never hung: the adapter
    # session-state poll kept running on every tick, but the process-local
    # deferred gate rejected every further probe until the process restarted and
    # dropped the in-memory deadline. No real login; the adapter reply is a
    # cooldown stub.
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")
    snapshot_calls = 0

    class CountingVerifier(StubRuntimeVerifier):
        async def session_snapshot(self, provider: Provider) -> ProviderSessionRuntimeSnapshot:
            nonlocal snapshot_calls
            snapshot_calls += 1
            return await super().session_snapshot(provider)

    verifier = CountingVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_cooldown",
                cooldown_reason="provider_unavailable",
                retry_after_seconds=86400,  # ladder step3 cap: the 24h hold
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    # Tick 1: the probe is admitted once; the cooldown verdict defers it 24h.
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    admitted_snapshots = snapshot_calls
    now = asyncio.get_running_loop().time()
    assert 86399 <= registry.provider_deferred_until[Provider.KORAIL] - now <= 86400
    assert registry.logged_prewarm_rejections == {}

    # Ticks 2..N: the deferred gate blocks every further probe, but the loop is
    # alive - the adapter session-state poll keeps running on every tick. This is
    # the 7.3h "hang": a gated loop, not a stopped one.
    for _ in range(3):
        assert (
            await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
            == 0
        )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]  # no retry while gated
    assert snapshot_calls > admitted_snapshots  # the loop kept ticking, not hung
    # The first gated tick logged one rejection against the cooldown gate; the
    # repeats against the same hold stay silent (t_8754df0e keys on the deadline).
    assert registry.logged_prewarm_rejections.get(Provider.KORAIL, ("", 0.0))[0] == (
        "provider_cooldown"
    )

    # Restart: a fresh registry drops the process-local deadline, so the very next
    # tick re-admits the probe instead of waiting out the 24h hold.
    restarted = ProviderRuntimePrewarmRegistry(completed=True)
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, restarted)
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]


async def test_24h_cooldown_hold_logs_hourly_heartbeat_while_blocked(app, caplog) -> None:
    # t_f6bce164: same 24h hold as the t_e2dc8d7a reproduction above. The first
    # gated tick logs its rejection line and starts the hourly mark; while the
    # hold persists, at most one "still blocked" heartbeat line per hour keeps
    # the silence window observable without per-tick noise. No real login; the
    # adapter reply is a cooldown stub.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")
    snapshot_calls = 0

    class CountingVerifier(StubRuntimeVerifier):
        async def session_snapshot(self, provider: Provider) -> ProviderSessionRuntimeSnapshot:
            nonlocal snapshot_calls
            snapshot_calls += 1
            return await super().session_snapshot(provider)

    verifier = CountingVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_cooldown",
                cooldown_reason="provider_unavailable",
                retry_after_seconds=86400,  # ladder step3 cap: the 24h hold
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    def heartbeats() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if "hold heartbeat" in record.getMessage()
        ]

    # Tick 1 admits the probe once; the cooldown verdict defers it 24h.
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]

    # The first gated tick logs the transition rejection and starts the mark.
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert registry.logged_prewarm_rejections.get(Provider.KORAIL, ("", 0.0))[0] == (
        "provider_cooldown"
    )
    assert registry.prewarm_hold_heartbeat_at[Provider.KORAIL] > 0.0
    assert heartbeats() == []

    # Simulate one hour of the same hold without waiting: backdate the mark by
    # one interval plus a tick, so the next real tick is due for its heartbeat.
    registry.prewarm_hold_heartbeat_at[Provider.KORAIL] = (
        asyncio.get_running_loop().time()
        - ProviderRuntimePrewarmRegistry.PREWARM_HOLD_HEARTBEAT_INTERVAL_SECONDS
        - 1.0
    )
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert len(heartbeats()) == 1
    heartbeat = heartbeats()[0]
    assert "provider=korail" in heartbeat
    assert "gate=provider_cooldown" in heartbeat
    assert "reason=provider_unavailable" in heartbeat
    remaining = int(heartbeat.split("remaining_seconds=")[1])
    assert 86300 <= remaining <= 86400  # the hold's own remaining time, still ~24h
    # The heartbeat only observes the gate: no extra provider call, loop alive.
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert snapshot_calls > 2

    # Within the next hour the same hold stays quiet again.
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert len(heartbeats()) == 1


def test_provider_deferred_deadline_survives_generation_change_without_advancing_failure() -> None:
    registry = ProviderRuntimePrewarmRegistry()
    registry.defer_prewarm(Provider.KORAIL, retry_after_seconds=900, now=1000)
    registry.defer_prewarm(Provider.KORAIL, retry_after_seconds=1, now=1001)
    assert not registry.begin_prewarm(Provider.KORAIL, 10, now=1500, bypass_backoff=True)
    assert registry.provider_deferred_until == {Provider.KORAIL: 1900}
    assert registry.prewarm_retry_state == {}
    assert registry.auth_revision_attempts == {}
    assert registry.begin_prewarm(Provider.SRT, 10, now=1500)
    assert registry.begin_prewarm(Provider.KORAIL, 10, now=1900)


def test_login_gate_reports_the_binding_hold_reason_then_backoff_then_in_flight() -> None:
    # Option A (t_8754df0e): the process-local hold that silently swallowed the
    # 2026-12-04 keepalive probe must be readable without logs or a restart.
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert registry.login_gate(Provider.KORAIL, 100.0) is None
    provider_call_id = new_log_id()
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=900,
        now=100.0,
        reason="provider_access_restricted",
        provider_call_id=provider_call_id,
    )

    gate = registry.login_gate(Provider.KORAIL, 100.0)
    assert gate is not None
    assert gate.gate == "provider_cooldown"
    assert gate.reason == "provider_access_restricted"
    assert gate.remaining_seconds == pytest.approx(900.0)
    assert gate.provider_call_id == provider_call_id

    # A shorter re-defer must not erase the reason of the longer hold still in effect.
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=1,
        now=101.0,
        reason="provider_unavailable",
        provider_call_id=new_log_id(),
    )
    gate = registry.login_gate(Provider.KORAIL, 101.0)
    assert gate is not None and gate.reason == "provider_access_restricted"
    assert gate.remaining_seconds == pytest.approx(899.0)
    # The gate expires together with provider_deferred_until; nothing lingers.
    assert registry.login_gate(Provider.KORAIL, 1000.0) is None

    # A failure backoff surfaces as its own gate, without cooldown correlation.
    registry.finish_prewarm(Provider.KORAIL, 9, outcome="auth_required", now=1000.0)
    gate = registry.login_gate(Provider.KORAIL, 1001.0)
    assert gate is not None and gate.gate == "prewarm_backoff"
    assert gate.reason is None and gate.provider_call_id is None
    assert 58.0 < gate.remaining_seconds <= 60.0
    registry.finish_prewarm(Provider.KORAIL, 9, outcome="authenticated", now=1000.0)
    assert registry.login_gate(Provider.KORAIL, 1001.0) is None

    # An in-flight attempt blocks admission even without a deadline.
    assert registry.begin_prewarm(Provider.KORAIL, 9, now=1001.0)
    gate = registry.login_gate(Provider.KORAIL, 1001.0)
    assert gate is not None and gate.gate == "prewarm_in_flight"
    assert gate.remaining_seconds is None
    registry.finish_prewarm(Provider.KORAIL, 9, outcome="authenticated", now=1001.0)
    assert registry.login_gate(Provider.KORAIL, 1001.0) is None


def test_prewarm_gate_rejections_log_once_per_state_transition(caplog) -> None:
    # The 10-second maintain tick would otherwise repeat this line for the whole hold,
    # so the marker keys on the gate deadline: a new or extended hold is a new
    # transition and logs again. Only gate names, reason tokens, and integer seconds
    # cross this line.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=100,
        now=0.0,
        reason="provider_unavailable",
        provider_call_id=new_log_id(),
    )

    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=10.0)
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=20.0)

    registry.prewarm_in_flight.add(Provider.SRT)
    assert not registry.begin_prewarm(Provider.SRT, 9, now=10.0)

    def rejections() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if "login gate rejected" in record.getMessage()
        ]

    korail_line, srt_line = rejections()
    assert len(rejections()) == 2
    assert "provider=korail" in korail_line and "gate=provider_cooldown" in korail_line
    assert "reason=provider_unavailable" in korail_line
    assert "remaining_seconds=90" in korail_line
    assert "provider=srt" in srt_line and "gate=prewarm_in_flight" in srt_line
    assert "reason=unknown" in srt_line and "remaining_seconds=unknown" in srt_line

    # After the hold expires and admission succeeds, a new hold logs again.
    assert registry.begin_prewarm(Provider.KORAIL, 9, now=100.0)
    registry.finish_prewarm(Provider.KORAIL, 9, outcome="authenticated", now=100.0)
    registry.defer_prewarm(Provider.KORAIL, retry_after_seconds=50, now=101.0)
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=102.0)
    assert len(rejections()) == 3
    assert "remaining_seconds=49" in rejections()[-1]
    assert "reason=unknown" in rejections()[-1]

    # Backoff rejections name the backoff gate.
    other = ProviderRuntimePrewarmRegistry(completed=True)
    other.finish_prewarm(Provider.KORAIL, 9, outcome="auth_required", now=1000.0)
    assert not other.begin_prewarm(Provider.KORAIL, 9, now=1001.0)
    assert "gate=prewarm_backoff" in rejections()[-1]
    assert "provider=korail" in rejections()[-1]


def test_prewarm_hold_heartbeat_logs_hourly_while_the_same_hold_persists(caplog) -> None:
    # t_f6bce164: the rejection marker keys on the deadline and goes silent, so a
    # long hold like the 24h cooldown would otherwise leave no trace for hours
    # (t_e2dc8d7a's 7.3h silence window). While the same hold persists, add at
    # most one "still blocked" line per hour with the updated remaining seconds -
    # observability only, no admission decision changes.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=86400,
        now=0.0,
        reason="provider_unavailable",
        provider_call_id=new_log_id(),
    )

    def heartbeats() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if "hold heartbeat" in record.getMessage()
        ]

    def rejections() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if "login gate rejected" in record.getMessage()
        ]

    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=10.0)
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=2000.0)
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=3599.0)
    # Under the hourly mark from the first rejection line (t=10.0): still silent.
    assert len(rejections()) == 1
    assert heartbeats() == []

    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=3610.0)
    assert len(heartbeats()) == 1
    heartbeat = heartbeats()[0]
    assert "provider=korail" in heartbeat
    assert "gate=provider_cooldown" in heartbeat
    assert "reason=provider_unavailable" in heartbeat
    assert "remaining_seconds=82790" in heartbeat  # 86400 - 3610

    # Within the hour after the heartbeat: still silent.
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=7000.0)
    assert len(heartbeats()) == 1

    # The next hour brings the next heartbeat with the updated remaining seconds.
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=7211.0)
    assert len(heartbeats()) == 2
    assert "remaining_seconds=79189" in heartbeats()[1]  # 86400 - 7211

    # The old hold expired at 86400: admission succeeds, and a new 24h hold
    # starts its own transition line and hour mark.
    assert registry.begin_prewarm(Provider.KORAIL, 9, now=86401.0)
    registry.finish_prewarm(Provider.KORAIL, 9, outcome="authenticated", now=86401.0)
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=86400,
        now=86401.0,
        reason="provider_access_restricted",
        provider_call_id=new_log_id(),
    )
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=86402.0)
    assert len(rejections()) == 2  # one transition line per hold, heartbeats excluded
    assert len(heartbeats()) == 2  # the new hold has not reached its hour mark
    assert registry.prewarm_hold_heartbeat_at[Provider.KORAIL] == 86402.0

    # One hour into the new hold, its own heartbeat reports the new remaining time.
    assert not registry.begin_prewarm(Provider.KORAIL, 9, now=90003.0)
    assert len(heartbeats()) == 3
    assert "reason=provider_access_restricted" in heartbeats()[2]
    assert "remaining_seconds=82798" in heartbeats()[2]  # 172801 - 90003

    # Secrets and call ids never cross the heartbeat line either.
    serialized = "\n".join(heartbeats())
    assert "test-password" not in serialized
    assert "1234567890" not in serialized
    assert "provider_call_id" not in serialized


async def test_provider_cooldown_defer_logs_gate_reason_and_call_id_once(app, caplog) -> None:
    # The 2026-12-04 13:26:44 attempt died silently in provider_cooldown.check() before
    # any HTTP send. The defer now logs exactly once with the gate name, reason token,
    # retry window, and the attempt's correlation id, and repeated ticks against the
    # same hold log exactly one rejection line. No credential material crosses the line.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")
    verifier = StubRuntimeVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_cooldown",
                cooldown_reason="provider_access_restricted",
                retry_after_seconds=600,
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert await _tick(app, verifier, registry) == 0

    gate = registry.login_gate(Provider.KORAIL, asyncio.get_running_loop().time())
    assert gate is not None and gate.gate == "provider_cooldown"
    assert gate.reason == "provider_access_restricted"
    assert 590 <= gate.remaining_seconds <= 600

    def messages() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if record.name == "rail_waitlist.provider_account_management.runtime"
        ]

    deferred_lines = [message for message in messages() if "login gate deferred" in message]
    assert len(deferred_lines) == 1
    match = re.fullmatch(
        r"Provider runtime login gate deferred provider=korail gate=provider_cooldown "
        r"reason=provider_access_restricted retry_after_seconds=600 "
        r"provider_call_id=([0-9a-f]{32})",
        deferred_lines[0],
    )
    assert match is not None, deferred_lines
    assert gate.provider_call_id == match.group(1)

    # The next two ticks hit the same hold before any provider call: one transition
    # line, then silence, and the prewarm never reaches the verifier again.
    assert await _tick(app, verifier, registry) == 0
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    rejected = [message for message in messages() if "login gate rejected" in message]
    assert len(rejected) == 1
    assert "provider=korail" in rejected[0] and "gate=provider_cooldown" in rejected[0]
    assert "reason=provider_access_restricted" in rejected[0]
    serialized = "\n".join(messages())
    assert "test-password" not in serialized
    assert "1234567890" not in serialized


def test_submission_failure_backoff_is_bounded_and_cannot_be_bypassed() -> None:
    registry = ProviderRuntimePrewarmRegistry()
    now = 1000.0
    for count, delay in enumerate((300.0, 600.0, 900.0, 900.0), start=1):
        assert registry.begin_prewarm(Provider.KORAIL, 4, now=now)
        registry.record_submission_failure(Provider.KORAIL, 4, retry_after_seconds=300)
        registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=now)
        assert registry.prewarm_retry_state[Provider.KORAIL] == (4, count, now + delay)
        assert not registry.begin_prewarm(
            Provider.KORAIL, 4, now=now + delay - 1, bypass_backoff=True
        )
        now += delay

    assert registry.begin_prewarm(Provider.KORAIL, 5, now=now - 1)
    assert registry.provider_submission_failures == {}
    registry.finish_prewarm(Provider.KORAIL, 5, outcome="failed", now=now)
    assert registry.prewarm_retry_state[Provider.KORAIL] == (5, 1, now + 5)


def test_long_official_submission_outage_keeps_the_retry_ceiling() -> None:
    registry = ProviderRuntimePrewarmRegistry()
    registry.record_submission_failure(Provider.KORAIL, 4, retry_after_seconds=300)
    registry.prewarm_retry_state[Provider.KORAIL] = (4, 100_000, 1000)

    registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=1000)

    assert registry.prewarm_retry_state[Provider.KORAIL] == (4, 100_001, 1900)


@pytest.mark.parametrize("cleanup", ["success", "forget", "local_failure", "provider_verdict"])
def test_submission_failure_metadata_is_cleared_on_state_change(cleanup: str) -> None:
    registry = ProviderRuntimePrewarmRegistry()
    registry.record_submission_failure(Provider.KORAIL, 4, retry_after_seconds=300)
    registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=1000)
    if cleanup == "forget":
        registry.forget_provider(Provider.KORAIL)
    elif cleanup == "local_failure":
        registry.record_submission_failure(Provider.KORAIL, 4, retry_after_seconds=None)
        registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=1000)
        assert registry.prewarm_retry_state[Provider.KORAIL] == (4, 1, 1005)
    else:
        registry.finish_prewarm(
            Provider.KORAIL,
            4,
            outcome="authenticated" if cleanup == "success" else "auth_required",
            now=1000,
        )
    assert registry.provider_submission_failures == {}


def test_korail_submission_failure_does_not_change_srt_or_local_retry_policy() -> None:
    registry = ProviderRuntimePrewarmRegistry()
    registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=1000)
    registry.record_submission_failure(Provider.KORAIL, 4, retry_after_seconds=300)
    registry.finish_prewarm(Provider.KORAIL, 4, outcome="failed", now=1005)
    assert registry.prewarm_retry_state[Provider.KORAIL] == (4, 1, 1305)
    registry.record_submission_failure(Provider.SRT, 4, retry_after_seconds=300)
    registry.finish_prewarm(Provider.SRT, 4, outcome="failed", now=1000)
    assert registry.prewarm_retry_state[Provider.SRT] == (4, 1, 1005)
    assert registry.provider_submission_failures == {Provider.KORAIL: (4, 300)}


async def test_auth_required_recovery_stops_after_the_bounded_attempt_budget(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.AUTH_REQUIRED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    for _ in range(ProviderRuntimePrewarmRegistry.AUTH_RECOVERY_MAX_ATTEMPTS):
        assert (
            await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
            == 1
        )
        _clear_backoff(registry)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    _revision, _started, verdicts = registry.auth_revision_attempts[Provider.KORAIL]
    assert verdicts == ProviderRuntimePrewarmRegistry.AUTH_RECOVERY_MAX_ATTEMPTS
    assert len(verifier.prewarm_calls) == ProviderRuntimePrewarmRegistry.AUTH_RECOVERY_MAX_ATTEMPTS


async def test_recovered_login_resumes_before_the_budget_is_exhausted(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required")

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.AUTH_REQUIRED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    _clear_backoff(registry)
    verifier.outcomes[Provider.KORAIL] = ProviderLoginVerificationOutcome.AUTHENTICATED
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        assert account.last_auth_status == "authenticated"


async def test_blocked_revision_retries_after_each_protection_backoff(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="provider_blocked")

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    # The protection backoff is observed before the first recovery login.
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == []

    _clear_backoff(registry)
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )

    # A repeated verdict waits again instead of retrying on the next tick ...
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    # ... and retries once that backoff has elapsed instead of stopping for good.
    _clear_backoff(registry)
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]


async def _tick(app, verifier, registry) -> int:
    return await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)


async def test_authenticated_revision_paces_keepalive_after_protection_verdict(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert await _tick(app, verifier, registry) == 1
    # The first protection backoff waits 30 minutes and is scoped to this generation.
    generation, _count, retry_not_before = registry.prewarm_retry_state[Provider.KORAIL]
    assert generation == 9
    assert 1790 < retry_not_before - asyncio.get_running_loop().time() <= 1800

    # The halted revision never retries inside the backoff, whether the sidecar reports
    # the block or a cold actor, and retries once the backoff has elapsed.
    for snapshot in (
        runtime_snapshot(
            Provider.KORAIL,
            state=ProviderSessionRuntimeState.BLOCKED,
            remaining_seconds=None,
            locally_reusable=False,
        ),
        _cold_snapshot(Provider.KORAIL),
    ):
        verifier.snapshots[Provider.KORAIL] = snapshot
        assert await _tick(app, verifier, registry) == 0
        _clear_backoff(registry)
        assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)] * 3
    # Each repeated verdict escalates the wait toward the protection ceiling.
    _generation, failure_count, _retry = registry.prewarm_retry_state[Provider.KORAIL]
    assert failure_count == 3

    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        # The protection verdict demotes the stored status while the halt fence exists.
        assert account.last_auth_status == "provider_blocked"


@pytest.mark.parametrize("change", ["credential_generation", "auth_revision"])
async def test_protection_halt_lifts_on_new_generation_or_revision(app, change: str) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        if change == "credential_generation":
            account.credential_version = 10
        else:
            account.updated_at = datetime.now(UTC)
        await session.commit()
    expected_version = 10 if change == "credential_generation" else 9
    _clear_backoff(registry, credential_version=expected_version)

    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, expected_version)]


async def test_positive_sidecar_session_lifts_protection_halt(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    verifier.snapshots[Provider.KORAIL] = runtime_snapshot(
        Provider.KORAIL, credential_generation="9", remaining_seconds=1_500.0
    )
    # The demoted row recovers through the reusable-session path: the positive session
    # is persisted as an authenticated record without another external login, which also
    # drops the process-local fence and the protection retry clock.
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"
    assert registry.protection_halted_revisions == {}

    # Once the official session lapses, ordinary keepalive recovery resumes without
    # waiting out the protection backoff the halt had started.
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    verifier.outcomes[Provider.KORAIL] = ProviderLoginVerificationOutcome.AUTHENTICATED
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]


@pytest.mark.parametrize(
    "outcome",
    [ProviderLoginVerificationOutcome.FAILED, ProviderLoginVerificationOutcome.AUTH_REQUIRED],
)
async def test_non_protection_keepalive_failures_keep_retrying(
    app, outcome: ProviderLoginVerificationOutcome
) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: outcome},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert await _tick(app, verifier, registry) == 1
    _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 1
    assert registry.protection_halted_revisions == {}


async def test_authenticated_account_recovers_cold_sidecar_session(app) -> None:
    await _seed_watch(app)
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=now - timedelta(minutes=10),
                updated_at=now - timedelta(minutes=10),
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            registry,
        )
        == 1
    )
    assert verifier.prewarm_calls == [(Provider.KORAIL, 4)]
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"


@pytest.mark.parametrize(
    ("last_verified_age_seconds", "remaining_seconds", "expected_attempts"),
    # A 1800 second KORAIL reuse window refreshes from 450 seconds before expiry, so a
    # failed attempt still has room to retry. 600 seconds remaining is still outside it.
    [(1_710.0, 90.0, 1), (1_560.0, 240.0, 1), (1_200.0, 600.0, 0)],
)
async def test_authenticated_ready_session_refreshes_only_inside_window(
    app,
    last_verified_age_seconds: float,
    remaining_seconds: float,
    expected_attempts: int,
) -> None:
    await _seed_watch(app)
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                remaining_seconds=remaining_seconds,
                last_verified_age_seconds=last_verified_age_seconds,
            )
        }
    )

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            ProviderRuntimePrewarmRegistry(completed=True),
        )
        == expected_attempts
    )
    assert verifier.prewarm_calls == ([(Provider.KORAIL, 4)] if expected_attempts else [])


async def test_failed_keepalive_waits_for_cooldown_before_retry(
    app,
) -> None:
    await _seed_watch(app)
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=ProviderSessionRuntimeState.COLD,
                credential_generation=None,
                remaining_seconds=None,
                locally_reusable=False,
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    generation, failure_count, _retry_not_before = registry.prewarm_retry_state[Provider.KORAIL]
    assert (generation, failure_count) == (4, 1)
    registry.prewarm_retry_state[Provider.KORAIL] = (generation, failure_count, 0.0)
    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 1
    )
    assert verifier.prewarm_calls == [
        (Provider.KORAIL, 4),
        (Provider.KORAIL, 4),
    ]


@pytest.mark.parametrize(
    "state",
    [ProviderSessionRuntimeState.AUTHENTICATING, ProviderSessionRuntimeState.BLOCKED],
)
async def test_authenticated_account_does_not_compete_with_active_or_blocked_session(
    app,
    state: ProviderSessionRuntimeState,
) -> None:
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            RailProviderAccount(
                provider=Provider.KORAIL,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "1234567890",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=4,
                last_auth_status="authenticated",
                last_authenticated_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                state=state,
                remaining_seconds=None,
                locally_reusable=False,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert (
        await recover_provider_sessions_once(app.state.test_session_factory, verifier, registry)
        == 0
    )
    assert verifier.prewarm_calls == []
    if state is ProviderSessionRuntimeState.BLOCKED:
        generation, failure_count, retry_not_before = registry.prewarm_retry_state[Provider.KORAIL]
        assert (generation, failure_count) == (4, 1)
        assert retry_not_before > asyncio.get_running_loop().time()
    else:
        assert registry.prewarm_retry_state == {}


def test_keepalive_backoff_is_generation_scoped_exponential_and_capped() -> None:
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    now = 1_000.0

    for failure_count, expected_delay in enumerate(
        (60.0, 120.0, 240.0, 480.0, 900.0, 900.0),
        start=1,
    ):
        assert registry.begin_prewarm(Provider.KORAIL, 4, now=now)
        registry.finish_prewarm(
            Provider.KORAIL,
            4,
            outcome="auth_required",
            now=now,
        )
        assert registry.prewarm_retry_state[Provider.KORAIL] == (
            4,
            failure_count,
            now + expected_delay,
        )
        now += expected_delay

    assert registry.begin_prewarm(Provider.KORAIL, 5, now=now - 1.0)
    # Only a background protection verdict advances this retry ladder.
    for failure_count, expected_delay in enumerate(
        (7_200.0, 21_600.0, 43_200.0, 43_200.0),
        start=1,
    ):
        registry.finish_prewarm(
            Provider.KORAIL,
            5,
            outcome="provider_blocked",
            now=now,
            background_submission_blocked=True,
        )
        assert registry.prewarm_retry_state[Provider.KORAIL] == (
            5,
            failure_count,
            now + expected_delay,
        )
        now += expected_delay

    registry.finish_prewarm(Provider.KORAIL, 5, outcome="authenticated", now=now)
    assert registry.prewarm_retry_state == {}
    registry.finish_prewarm(
        Provider.KORAIL,
        5,
        outcome="provider_blocked",
        now=now,
        background_submission_blocked=True,
    )
    assert registry.prewarm_retry_state[Provider.KORAIL] == (5, 1, now + 7_200.0)


def test_local_failure_backoff_is_short_and_separately_capped() -> None:
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    now = 1_000.0

    # An unreachable adapter never reaches the credential check, so its retry schedule
    # stays short enough for the session to recover as soon as the adapter is back.
    for failure_count, expected_delay in enumerate(
        (5.0, 10.0, 20.0, 40.0, 60.0, 60.0),
        start=1,
    ):
        assert registry.begin_prewarm(Provider.KORAIL, 4, now=now)
        registry.finish_prewarm(
            Provider.KORAIL,
            4,
            outcome="failed",
            now=now,
        )
        assert registry.prewarm_retry_state[Provider.KORAIL] == (
            4,
            failure_count,
            now + expected_delay,
        )
        now += expected_delay


def test_session_refresh_threshold_is_korail_scoped() -> None:
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    # A 30 minute KORAIL window starts refreshing 7.5 minutes before expiry so a failed
    # attempt still leaves room to retry before the session is gone.
    assert registry.session_refresh_threshold_seconds(Provider.KORAIL, 1_350.0, 450.0) == 450.0
    assert registry.session_refresh_threshold_seconds(Provider.KORAIL, 0.0, 10_000.0) == 600.0
    # The two hour maximum window refreshes 10 minutes before expiry, so keepalive logins
    # stay about 110 minutes apart.
    assert registry.session_refresh_threshold_seconds(Provider.KORAIL, 6_600.0, 600.0) == 600.0
    assert registry.session_refresh_threshold_seconds(Provider.KORAIL, None, 450.0) == 120.0
    # An unusually short configured window must not produce a threshold that refreshes on
    # every tick.
    assert registry.session_refresh_threshold_seconds(Provider.KORAIL, 100.0, 100.0) == 100.0

    # SRT anchors its reuse deadline on last_used_at and its reusing prewarm never
    # refreshes last_verified_at, so the derived window would grow without bound.
    assert registry.session_refresh_threshold_seconds(Provider.SRT, 1_350.0, 450.0) == 120.0
    assert registry.session_refresh_threshold_seconds(Provider.SRT, 5_000.0, 240.0) == 120.0


async def test_srt_long_lived_session_keeps_the_fixed_refresh_window(app) -> None:
    """A stale SRT last_verified_at must not turn every tick into a login."""

    await _seed_account(
        app,
        auth_status="authenticated",
        provider=Provider.SRT,
        credential_version=4,
        login_id="0987654321",
        updated_at=datetime.now(UTC),
    )

    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.SRT: runtime_snapshot(
                Provider.SRT,
                remaining_seconds=240.0,
                last_verified_age_seconds=5_000.0,
            )
        }
    )

    assert (
        await recover_provider_sessions_once(
            app.state.test_session_factory,
            verifier,
            ProviderRuntimePrewarmRegistry(completed=True),
        )
        == 0
    )
    assert verifier.prewarm_calls == []


@pytest.mark.parametrize("startup", [True, False], ids=["startup", "periodic"])
@pytest.mark.parametrize("fault", [None, "demotion", "settlement", "account_check"])
async def test_session_manager_recovers_once_after_transient_db_error(
    app, db_engine, caplog, startup, fault
) -> None:
    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    refunds: list[str] = []
    calls: list[int] = []

    class Budget(MemoryIdleLoginBudgetStore):
        async def refund_budget(self, provider, account_id, credential_version, owner):
            refunds.append(owner)
            await super().refund_budget(provider, account_id, credential_version, owner)

    class Verifier(StubRuntimeVerifier):
        async def session_snapshot(self, provider):
            calls.append(len(self.prewarm_calls))
            if len(calls) == 5:
                raise asyncio.CancelledError
            return await super().session_snapshot(provider)

    store = Budget()
    verifier = Verifier(snapshots={provider: _cold_snapshot(provider)})
    app.state.provider_login_verifier = verifier
    if fault != "account_check":
        # A previous verified login owns the marker when evidence is lost.
        previous = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
        prior_registry = ProviderRuntimePrewarmRegistry(idle_login_budget=store)
        assert await _tick(app, previous, prior_registry) == 1
    old = await store.budget_owner(*key)
    assert (old is None) == (fault == "account_check")
    registry = ProviderRuntimePrewarmRegistry(completed=not startup, idle_login_budget=store)
    target = {
        "demotion": "UPDATE idempotency_records",
        "settlement": "DELETE FROM idempotency_records",
        "account_check": "SELECT rail_provider_accounts.id FROM rail_provider_accounts",
    }.get(fault)
    injected = False

    def fail_once(conn, cursor, statement, params, context, many):
        nonlocal injected
        if target and not injected and " ".join(statement.split()).startswith(target):
            injected = True
            raise OperationalError("fixture statement", (), OSError("fixture database detail"))

    caplog.set_level(logging.INFO, logger=provider_runtime_module.__name__)
    entry = (
        provider_runtime_module.run_provider_session_manager
        if startup
        else maintain_provider_sessions
    )
    event.listen(db_engine.sync_engine, "before_cursor_execute", fail_once)
    try:
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(10):
                await entry(
                    app.state.test_session_factory,
                    app.state.provider_login_verifier,
                    registry,
                    interval_seconds=0,
                )
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", fail_once)

    assert injected == (fault is not None)
    assert registry.completed and not registry.prewarm_in_flight
    # A rolled-back demotion needs one extra tick to publish not_checked.
    assert calls == ([0, 0, 0, 1, 1] if fault == "demotion" else [0, 0, 1, 1, 1])
    assert verifier.prewarm_calls == [(provider, 9)]
    assert (await _halt_row(app)).last_auth_status == "authenticated"
    assert await store.budget_owner(*key) not in (None, old)
    assert len(refunds) == 1
    if old is not None:
        assert refunds == [old]
    else:
        # The failed row check used neither the idle nor the rolling budget.
        assert await store.reserve_automatic(*key[:2], "second") == 0
        await store.finish_automatic(*key[:2], "second", refund=False)
    assert await store.reserve_automatic(*key[:2], "third") == 0
    await store.finish_automatic(*key[:2], "third", refund=False)
    delay = await store.reserve_automatic(*key[:2], "limit")
    assert delay is not None and delay > 10
    assert "fixture statement" not in caplog.text and "fixture database detail" not in caplog.text
    assert "maintenance heartbeat ticks=1" in caplog.text
    warnings = [
        r
        for r in caplog.records
        if r.name == provider_runtime_module.__name__ and r.levelno >= logging.WARNING
    ]
    assert len(warnings) == int(injected)
    if injected:
        phase = "startup prewarm" if startup else "maintenance tick"
        assert warnings[0].getMessage() == f"Provider runtime {phase} failed"
        assert warnings[0].exc_info is None


async def test_session_manager_propagates_cancellation_during_first_prewarm(
    app, monkeypatch
) -> None:
    entered = asyncio.Event()

    async def pause(*args):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(provider_runtime_module, "recover_provider_sessions_once", pause)
    registry = ProviderRuntimePrewarmRegistry()
    task = asyncio.create_task(
        provider_runtime_module.run_provider_session_manager(
            app.state.test_session_factory, app.state.provider_login_verifier, registry
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5)
    assert registry.completed


async def test_maintenance_tick_failure_is_redacted_and_does_not_stop_manager(
    app,
    monkeypatch,
) -> None:
    calls = 0

    async def recover_once(*_args, **_kwargs) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("sensitive upstream response")
        raise asyncio.CancelledError

    monkeypatch.setattr(
        provider_runtime_module,
        "recover_provider_sessions_once",
        recover_once,
    )

    with pytest.raises(asyncio.CancelledError):
        await maintain_provider_sessions(
            app.state.test_session_factory,
            StubRuntimeVerifier(),
            ProviderRuntimePrewarmRegistry(completed=True),
            interval_seconds=0,
        )

    assert calls == 2


async def test_maintain_loop_logs_survival_heartbeat_once_per_interval(
    app, monkeypatch, caplog
) -> None:
    # Option A item 3 (t_8754df0e): the 10-second session-state GETs are an execution
    # probe, not proof the maintain loop is alive. This heartbeat proves loop survival
    # without issuing any provider call, at a cadence no denser than the longest
    # keepalive due cycle.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    calls = 0

    async def recover_once(*_args, **_kwargs) -> int:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise asyncio.CancelledError
        return 0

    monkeypatch.setattr(
        provider_runtime_module,
        "recover_provider_sessions_once",
        recover_once,
    )

    with pytest.raises(asyncio.CancelledError):
        await maintain_provider_sessions(
            app.state.test_session_factory,
            StubRuntimeVerifier(),
            ProviderRuntimePrewarmRegistry(completed=True),
            interval_seconds=0,
        )

    def heartbeats() -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if "maintenance heartbeat" in record.getMessage()
        ]

    assert len(heartbeats()) == 1
    assert "interval_seconds=0" in heartbeats()[0]
    assert "keepalive_seconds=0" in heartbeats()[0]
    assert "prewarm_completed=True" in heartbeats()[0]

    # The interval is an explicit seam: with it disabled, every tick logs again.
    calls = 0
    with pytest.raises(asyncio.CancelledError):
        await maintain_provider_sessions(
            app.state.test_session_factory,
            StubRuntimeVerifier(),
            ProviderRuntimePrewarmRegistry(completed=True),
            interval_seconds=0,
            heartbeat_interval_seconds=0,
        )

    assert len(heartbeats()) == 4


async def test_runtime_status_api_is_secret_free_and_reports_local_reuse(
    app,
    client,
) -> None:
    app.state.provider_login_verifier = StubRuntimeVerifier()
    app.state.provider_runtime_prewarm_registry = ProviderRuntimePrewarmRegistry(
        outcomes={
            Provider.KORAIL: "authenticated",
            Provider.SRT: "authenticated",
        },
        completed=True,
    )

    response = await client.get("/api/v1/provider-runtime-status")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert [item["provider"] for item in payload] == ["korail", "srt"]
    assert all(item["state"] == "ready" for item in payload)
    assert all(item["locally_reusable"] for item in payload)
    assert all(item["local_reuse_remaining_seconds"] == 240.0 for item in payload)
    serialized = response.text.casefold()
    assert "password" not in serialized
    assert "cookie" not in serialized
    assert "token" not in serialized


async def test_runtime_status_api_reports_protection_wait(app, client) -> None:
    app.state.provider_login_verifier = StubRuntimeVerifier(
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    # The state a restart leaves after rehydrating a persisted protection verdict.
    registry.halt_after_protection_verdict((Provider.KORAIL, 9, 1))
    registry.finish_prewarm(
        Provider.KORAIL,
        9,
        outcome="provider_blocked",
        now=asyncio.get_running_loop().time(),
    )
    app.state.provider_runtime_prewarm_registry = registry

    response = await client.get("/api/v1/provider-runtime-status")

    assert response.status_code == 200
    korail, srt = response.json()
    assert korail["provider"] == "korail"
    assert korail["state"] == "cold"
    assert korail["protection_halted"] is True
    assert 1790 <= korail["next_login_attempt_seconds"] <= 1800
    assert srt["protection_halted"] is False
    assert srt["next_login_attempt_seconds"] is None


async def test_runtime_status_api_exposes_the_login_gate_reason_and_call_id(app, client) -> None:
    # Option A item 2 (t_8754df0e): the defer reason that required reading process
    # memory during the 2026-12-04 freeze is a contract on this admin payload.
    app.state.provider_login_verifier = StubRuntimeVerifier()
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    provider_call_id = new_log_id()
    registry.defer_prewarm(
        Provider.KORAIL,
        retry_after_seconds=600,
        now=asyncio.get_running_loop().time(),
        reason="cooldown_store_unavailable",
        provider_call_id=provider_call_id,
    )
    app.state.provider_runtime_prewarm_registry = registry

    response = await client.get("/api/v1/provider-runtime-status")

    assert response.status_code == 200
    korail, srt = response.json()
    assert korail["login_gate"] == {
        "gate": "provider_cooldown",
        "reason": "cooldown_store_unavailable",
        "remaining_seconds": pytest.approx(600.0, abs=10.0),
        "provider_call_id": provider_call_id,
    }
    assert srt["login_gate"] is None


async def test_runtime_status_api_keeps_login_gate_when_snapshot_fails(app, client) -> None:
    # The gate lives in this process only, so a dead adapter snapshot must not hide it.
    async def snapshot_failure(_provider: Provider) -> None:
        raise RuntimeError("redacted adapter outage")

    app.state.provider_login_verifier = SimpleNamespace(session_snapshot=snapshot_failure)
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    registry.finish_prewarm(
        Provider.KORAIL,
        9,
        outcome="auth_required",
        now=asyncio.get_running_loop().time(),
    )
    app.state.provider_runtime_prewarm_registry = registry

    response = await client.get("/api/v1/provider-runtime-status")

    assert response.status_code == 200
    korail, srt = response.json()
    assert korail["state"] == "stale"
    assert korail["login_gate"] is not None
    assert korail["login_gate"]["gate"] == "prewarm_backoff"
    assert korail["login_gate"]["reason"] is None
    assert 50 <= korail["login_gate"]["remaining_seconds"] <= 60
    assert srt["login_gate"] is None


def test_login_wait_is_read_only_and_reports_the_longest_pending_wait() -> None:
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert registry.login_wait(Provider.KORAIL, 100.0) == (False, None)
    registry.prewarm_retry_state[Provider.KORAIL] = (9, 1, 160.0)
    registry.provider_deferred_until[Provider.KORAIL] = 130.0
    assert registry.login_wait(Provider.KORAIL, 100.0) == (False, 60.0)
    registry.halt_after_protection_verdict((Provider.KORAIL, 9, 1))
    assert registry.login_wait(Provider.KORAIL, 170.0) == (True, None)
    assert registry.prewarm_retry_state[Provider.KORAIL] == (9, 1, 160.0)


async def _halt_row(app):
    async with app.state.test_session_factory() as session:
        return (
            await session.execute(
                select(
                    RailProviderAccount.credential_version,
                    RailProviderAccount.updated_at,
                    RailProviderAccount.last_auth_status,
                    RailProviderAccount.last_authenticated_at,
                    RailProviderAccount.protection_halt_credential_version,
                    RailProviderAccount.protection_halt_revision_micros,
                    RailProviderAccount.protection_halt_pending_credential_version,
                    RailProviderAccount.protection_halt_pending_revision_micros,
                ).where(RailProviderAccount.provider == Provider.KORAIL)
            )
        ).first()


async def test_keepalive_protection_verdict_persists_halt_across_restart(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    row = await _halt_row(app)
    assert row is not None
    # The halt write demotes the stored status in the same statement as the fence, so
    # stored-status consumers (dispatch gate, read models) see the block immediately.
    assert row.last_auth_status == "provider_blocked"
    assert row.protection_halt_credential_version == 9
    assert row.protection_halt_revision_micros is not None

    # A fresh process (empty registry) must rehydrate the persisted fence and wait out
    # the protection backoff before its next login on the same revision.
    restarted = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, restarted) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    _clear_backoff(restarted)
    assert await _tick(app, verifier, restarted) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]

    row = await _halt_row(app)
    assert row is not None
    assert row.protection_halt_credential_version == 9
    assert row.last_auth_status == "provider_blocked"


async def test_keepalive_protection_verdict_demotes_status_and_closes_dispatch_gate(
    app,
) -> None:
    """The incident contract: a protection verdict must be visible on the account row.

    Before this behavior the keepalive verdict only wrote the halt pair, so the row
    kept reading ``authenticated`` for days while every login failed, and consumers of
    the stored status — the reservation dispatch gate above all — treated the blocked
    account as usable.
    """
    await _seed_account(app, auth_status="authenticated")
    # Background logins only run while an auto-reservation demand exists (demand gate),
    # so the incident scenario needs a watch to reach the keepalive verdict at all.
    await _seed_watch(app)
    last_authenticated_at = datetime.now(UTC) - timedelta(hours=2)
    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        account.last_authenticated_at = last_authenticated_at
        await session.commit()

    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    row = await _halt_row(app)
    assert row is not None
    assert row.last_auth_status == "provider_blocked"
    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        # The last successful authentication record survives the demotion.
        assert account.last_authenticated_at is not None
        assert account.last_authenticated_at.replace(tzinfo=UTC) == last_authenticated_at
        # The reservation dispatch gate reads the stored status and must now be closed.
        assert await has_authenticated_provider_account(session, Provider.KORAIL) is False

    # The next successful automatic login restores both the status and the gate.
    verifier.outcomes[Provider.KORAIL] = ProviderLoginVerificationOutcome.AUTHENTICATED
    _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 1
    row = await _halt_row(app)
    assert row is not None
    assert row.last_auth_status == "authenticated"
    assert row.protection_halt_credential_version is None
    async with app.state.test_session_factory() as session:
        assert await has_authenticated_provider_account(session, Provider.KORAIL) is True


async def test_halted_keepalive_retry_success_lifts_halt_and_resumes_watch(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        watch = Watch(
            provider=Provider.KORAIL,
            origin="서울",
            destination="부산",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(9),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.NOTIFY_ONLY,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="halt-retry-resume",
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.WATCHING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="provider_account_provider_blocked_before_observation",
                created_at=now - timedelta(minutes=1),
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    # Once the protection backoff elapses, the automatic retry logs in successfully.
    verifier.outcomes[Provider.KORAIL] = ProviderLoginVerificationOutcome.AUTHENTICATED
    _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 1
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"

    row = await _halt_row(app)
    assert row is not None
    assert row.protection_halt_credential_version is None
    assert row.protection_halt_revision_micros is None
    async with app.state.test_session_factory() as session:
        watch = await session.get(Watch, watch_id)
        assert watch is not None
        assert watch.status is WatchStatus.SCHEDULED


async def test_official_positive_session_clears_persisted_halt(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1
    before = await _halt_row(app)
    assert before is not None and before.protection_halt_credential_version == 9

    # A watch parked by the pre-observation hold must resume with the clear.
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        watch = Watch(
            provider=Provider.KORAIL,
            origin="서울",
            destination="부산",
            travel_date=(now + timedelta(days=1)).date(),
            time_from=time(9),
            time_to=time(12),
            passenger_count=1,
            mode="official",
            reservation_policy=ReservationPolicy.NOTIFY_ONLY,
            status=WatchStatus.AUTH_REQUIRED,
            dedupe_key="halt-clear-resume",
        )
        watch.transition_history.append(
            WatchTransitionHistory(
                from_status=WatchStatus.WATCHING,
                to_status=WatchStatus.AUTH_REQUIRED,
                reason="provider_account_provider_blocked_before_observation",
                created_at=now - timedelta(minutes=1),
            )
        )
        session.add(watch)
        await session.commit()
        watch_id = watch.id

    restarted = ProviderRuntimePrewarmRegistry(completed=True)
    verifier.snapshots[Provider.KORAIL] = runtime_snapshot(
        Provider.KORAIL,
        credential_generation="9",
        remaining_seconds=1_500.0,
    )
    assert await _tick(app, verifier, restarted) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert restarted.outcome_for(Provider.KORAIL) == "authenticated"

    after = await _halt_row(app)
    assert after is not None
    assert after.protection_halt_credential_version is None
    assert after.protection_halt_revision_micros is None
    # Restoring a not-checked row with official evidence records a new auth revision.
    assert after.updated_at > before.updated_at
    assert after.last_auth_status == "authenticated"
    async with app.state.test_session_factory() as session:
        watch = await session.get(Watch, watch_id)
        assert watch is not None
        assert watch.status is WatchStatus.SCHEDULED


async def test_persisted_halt_expires_when_row_revision_rotates(app) -> None:
    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1
    row = await _halt_row(app)
    assert row is not None and row.protection_halt_revision_micros is not None

    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        account.updated_at = datetime.now(UTC) + timedelta(seconds=1)
        await session.commit()

    restarted = ProviderRuntimePrewarmRegistry(completed=True)
    # The halt pair expired with the rotation, but the demoted status remains, so the
    # first tick after the restart seeds the protection backoff instead of logging in
    # immediately. This keeps a lost retry clock from hammering a protected provider.
    assert await _tick(app, verifier, restarted) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    _clear_backoff(restarted)
    assert await _tick(app, verifier, restarted) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]


async def _gate_halted(app) -> bool:
    """DB-only gate read, exactly what another worker's create/submit path performs."""

    async with app.state.test_session_factory() as session:
        return await provider_protection_halted(session, Provider.KORAIL)


def _fail_record_writes(monkeypatch, module, *, times: int | None = 1) -> None:
    """Fail halt writes; ``times=None`` keeps failing them for the whole test."""

    real_record = module.record_provider_protection_halt
    remaining_failures = [times]

    async def flaky_record(session, provider, **kwargs):
        if remaining_failures and (remaining_failures[0] is None or remaining_failures[0] > 0):
            if remaining_failures[0] is not None:
                remaining_failures[0] -= 1
                if remaining_failures[0] == 0:
                    remaining_failures.clear()
            raise RuntimeError("transient write failure")
        return await real_record(session, provider, **kwargs)

    monkeypatch.setattr(module, "record_provider_protection_halt", flaky_record)


async def test_protection_halt_write_failure_retries_until_durable(app, monkeypatch) -> None:
    """A lost halt write must not leave DB-only gates open past the verdict commit.

    REPORT #270 item 1 (t_8aaf64ca): the pair commit is preceded by a durable
    pending-fence commit, so every process' create/claim gate reads this revision
    as halted while the pair keeps failing. The recovery tick re-attempts both
    phases until the pair is durable and the fence is replaced atomically.
    """

    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    _fail_record_writes(monkeypatch, provider_runtime_module)
    assert await _tick(app, verifier, registry) == 1

    lost = await _halt_row(app)
    assert lost is not None
    # The pair and demotion were both lost (the row only shows the cold-session
    # not_checked downgrade), but the fence phase committed first: another
    # process' gate already reads this revision as halted while the retry runs.
    assert lost.protection_halt_credential_version is None
    assert lost.last_auth_status == "not_checked"
    assert lost.protection_halt_pending_credential_version == 9
    assert lost.protection_halt_pending_revision_micros == auth_revision_micros(lost.updated_at)
    assert await _gate_halted(app) is True
    assert registry.protection_halt_pending[Provider.KORAIL] == (
        Provider.KORAIL,
        9,
        auth_revision_micros(lost.updated_at),
    )

    # The next tick re-attempts without waiting for a fresh verdict; the durable pair
    # then replaces the fence in the same statement and every gate stays closed.
    assert await _tick(app, verifier, registry) == 0
    durable = await _halt_row(app)
    assert durable is not None
    assert durable.protection_halt_credential_version == 9
    assert durable.last_auth_status == "provider_blocked"
    assert durable.protection_halt_pending_credential_version is None
    assert durable.protection_halt_pending_revision_micros is None
    assert await _gate_halted(app) is True
    assert Provider.KORAIL not in registry.protection_halt_pending


async def test_halt_pending_fence_failure_keeps_verdict_unsettled_until_both_writes_succeed(
    app, monkeypatch
) -> None:
    """Neither fence phase may be read as a normal not-halted account while failing.

    If even the pending-fence commit fails, the verdict stays pending in the
    registry (fail-closed for the deciding process) and the recovery tick
    re-attempts both phases without a new verdict; every process' gate converges
    to halted as soon as the fence commits, and the pair commit then settles the
    pending state (REPORT #270 item 1).
    """

    def fail_phase(name: str, *, times: int | None) -> object:
        real = getattr(provider_runtime_module, name)

        async def flaky(session, provider, **kwargs):
            if times is None or counter[0] > 0:
                if times is not None:
                    counter[0] -= 1
                raise RuntimeError("transient write failure")
            return await real(session, provider, **kwargs)

        counter = [times if times is not None else -1]
        monkeypatch.setattr(provider_runtime_module, name, flaky)
        return real

    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    real_mark = fail_phase("_mark_provider_protection_halt_pending", times=None)
    real_record = fail_phase("record_provider_protection_halt", times=None)

    assert await _tick(app, verifier, registry) == 1
    lost = await _halt_row(app)
    assert lost is not None
    assert lost.protection_halt_credential_version is None
    assert lost.protection_halt_pending_credential_version is None
    revision = registry.protection_halt_pending[Provider.KORAIL]
    assert revision == (Provider.KORAIL, 9, auth_revision_micros(lost.updated_at))
    # The deciding process keeps its own gates closed from memory while the shared
    # fence is still unpersisted; the failure is never reinterpreted as no halt.
    assert registry.is_protection_halted(revision)

    # A retry tick needs no new verdict and no demand (adapter stays untouched).
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]

    # Once the fence commits again, every process' gate closes even though the
    # pair write still fails.
    monkeypatch.setattr(
        provider_runtime_module, "_mark_provider_protection_halt_pending", real_mark
    )
    assert await _tick(app, verifier, registry) == 0
    fenced = await _halt_row(app)
    assert fenced is not None
    assert fenced.protection_halt_pending_credential_version == 9
    assert fenced.protection_halt_credential_version is None
    assert await _gate_halted(app) is True
    assert Provider.KORAIL in registry.protection_halt_pending

    # The final pair commit settles the verdict and replaces the fence atomically.
    monkeypatch.setattr(provider_runtime_module, "record_provider_protection_halt", real_record)
    assert await _tick(app, verifier, registry) == 0
    durable = await _halt_row(app)
    assert durable is not None
    assert durable.protection_halt_credential_version == 9
    assert durable.protection_halt_pending_credential_version is None
    assert await _gate_halted(app) is True
    assert Provider.KORAIL not in registry.protection_halt_pending
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]


async def test_protection_halt_pending_retry_never_fences_a_new_generation(
    app, monkeypatch
) -> None:
    """A retired verdict may not halt a re-authenticated generation after a lost write."""

    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    _fail_record_writes(monkeypatch, provider_runtime_module, times=None)
    assert await _tick(app, verifier, registry) == 1
    assert registry.protection_halt_pending[Provider.KORAIL][1] == 9

    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.credential_version = 10
        await session.commit()

    # The retired verdict A's durable fence expired with the rotation: the new
    # generation is not fenced by the verdict that only covered generation 9.
    assert await _gate_halted(app) is False

    # The rotated generation earns its own verdict; the retired verdict A must never be
    # re-persisted onto it (the CAS and the pending-retirement both forbid it).
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 10)]
    row = await _halt_row(app)
    assert row is not None
    assert row.protection_halt_credential_version is None
    # The generation-10 verdict's own fence is what closes the shared gate now,
    # while the pair commit keeps failing (REPORT #270 item 1).
    assert row.protection_halt_pending_credential_version == 10
    assert row.protection_halt_pending_revision_micros == auth_revision_micros(row.updated_at)
    assert await _gate_halted(app) is True
    pending = registry.protection_halt_pending[Provider.KORAIL]
    assert pending[0] is Provider.KORAIL and pending[1] == 10
    assert pending[2] == auth_revision_micros(row.updated_at)


async def test_halted_provider_parks_without_new_demand_and_never_relogins(app) -> None:
    """Demand loss after demotion parks the account instead of spending a login.

    REPORT #270 item 2: while no watch demands a session the halt stays persisted, no
    demand-less login is spent, and the row stays ``provider_blocked``. Safe recovery
    is (a) a new watch plus the protected-backoff retry (see
    ``test_halted_keepalive_retry_success_lifts_halt_and_resumes_watch``) or (b) a
    verification login clearing the pair (see
    ``test_official_positive_session_clears_persisted_halt``) — never an implicit
    demand-less re-login, which is why the UI must not promise automatic re-login
    unconditionally.
    """

    await _seed_watch(app)
    await _seed_account(app, auth_status="authenticated")
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, registry) == 1

    async with app.state.test_session_factory() as session:
        watch = await session.scalar(select(Watch))
        assert watch is not None
        watch.status = WatchStatus.EXPIRED
        await session.commit()

    _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    row = await _halt_row(app)
    assert row is not None
    assert row.last_auth_status == "provider_blocked"
    assert row.protection_halt_credential_version == 9
    assert await _gate_halted(app) is True


async def test_protection_halt_persistence_helpers_use_revision_compare_and_swap(
    app,
) -> None:
    await _seed_account(app, auth_status="authenticated")
    async with app.state.test_session_factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == Provider.KORAIL)
        )
        assert account is not None
        stored_updated_at = account.updated_at

    stale_micros = auth_revision_micros(stored_updated_at) - 1
    async with app.state.test_session_factory() as session:
        recorded = await record_provider_protection_halt(
            session,
            Provider.KORAIL,
            expected_credential_version=9,
            expected_revision_micros=stale_micros,
        )
    assert recorded is False
    row = await _halt_row(app)
    assert row is not None and row.protection_halt_credential_version is None
    # A stale verdict must not demote the stored status either.
    assert row.last_auth_status == "authenticated"

    async with app.state.test_session_factory() as session:
        recorded = await record_provider_protection_halt(
            session,
            Provider.KORAIL,
            expected_credential_version=9,
            expected_revision_micros=auth_revision_micros(stored_updated_at),
        )
    assert recorded is True
    row = await _halt_row(app)
    assert row is not None
    assert row.protection_halt_credential_version == 9
    assert row.updated_at == stored_updated_at
    # The halt write demotes the status in the same statement without rotating the
    # revision it fences, so the fence stays active on the identical row revision.
    assert row.last_auth_status == "provider_blocked"

    async with app.state.test_session_factory() as session:
        cleared = await clear_provider_protection_halt(
            session,
            Provider.KORAIL,
            expected_credential_version=9,
            expected_revision_micros=auth_revision_micros(stored_updated_at) + 1,
            expected_updated_at=stored_updated_at,
        )
    assert cleared is False
    async with app.state.test_session_factory() as session:
        cleared = await clear_provider_protection_halt(
            session,
            Provider.KORAIL,
            expected_credential_version=9,
            expected_revision_micros=auth_revision_micros(stored_updated_at),
            expected_updated_at=stored_updated_at,
        )
    assert cleared is True
    row = await _halt_row(app)
    assert row is not None
    assert row.protection_halt_credential_version is None
    assert row.updated_at == stored_updated_at
    # Clearing the fence is not authentication evidence; promoting the status back to
    # authenticated is the authenticated write's job, so the demotion stays.
    assert row.last_auth_status == "provider_blocked"


async def _seed_watch(
    app,
    *,
    policy: ReservationPolicy = ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
    status: WatchStatus = WatchStatus.WATCHING,
    provider: Provider = Provider.KORAIL,
) -> None:
    now = datetime.now(UTC)
    async with app.state.test_session_factory() as session:
        session.add(
            Watch(
                provider=provider,
                origin="서울",
                destination="부산",
                travel_date=(now + timedelta(days=1)).date(),
                time_from=time(9),
                time_to=time(12),
                passenger_count=1,
                mode="official",
                reservation_policy=policy,
                status=status,
                dedupe_key=f"keepalive-{policy.value}-{status.value}",
            )
        )
        await session.commit()


def _idle_ready_snapshot(last_verified_age_seconds: float) -> ProviderSessionRuntimeSnapshot:
    # A two hour local reuse window leaves far more than the 600 second refresh threshold,
    # so only the keepalive interval can make the manager touch this session.
    return runtime_snapshot(
        Provider.KORAIL,
        credential_generation="9",
        remaining_seconds=7_200.0 - last_verified_age_seconds,
        last_verified_age_seconds=last_verified_age_seconds,
    )


@pytest.mark.parametrize(
    ("keepalive_seconds", "last_verified_age_seconds", "policy", "status", "expected_attempts"),
    [
        (900, 900.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.WATCHING, 1),
        (900, 1_200.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.COOLDOWN, 1),
        (900, 899.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.WATCHING, 0),
        (900, 1_200.0, ReservationPolicy.NOTIFY_ONLY, WatchStatus.WATCHING, 1),
        (900, 1_200.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.PAUSED, 1),
        (900, 1_200.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.COMPLETED, 1),
        (0, 1_200.0, ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT, WatchStatus.WATCHING, 0),
    ],
)
async def test_idle_korail_keepalive_probe_is_independent_of_watch_demand(
    app,
    keepalive_seconds: int,
    last_verified_age_seconds: float,
    policy: ReservationPolicy,
    status: WatchStatus,
    expected_attempts: int,
) -> None:
    # t_47c29c90 (A) inverts the earlier "probed only for auto-reservation demand"
    # contract (see t_75e68136 incident 2026-12-03): the KORAIL keepalive probe is
    # separated from demand, so a due probe on a stored, non-halted account runs even
    # with zero eligible watches (notify-only/paused/completed rows below). Only the
    # keepalive interval and the verification age decide the probe; the watch
    # dimensions here prove the probe no longer reads them. Disabling the interval
    # (keepalive_seconds=0) keeps the account untouched, so the operator kill switch
    # and the not-yet-due case still return zero attempts.
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app, policy=policy, status=status)
    verifier = StubRuntimeVerifier(
        snapshots={Provider.KORAIL: _idle_ready_snapshot(last_verified_age_seconds)}
    )
    registry = ProviderRuntimePrewarmRegistry(
        completed=True, korail_session_keepalive_seconds=keepalive_seconds
    )

    assert await _tick(app, verifier, registry) == expected_attempts
    assert verifier.prewarm_calls == ([(Provider.KORAIL, 9)] if expected_attempts else [])
    assert registry.outcome_for(Provider.KORAIL) == (
        "authenticated" if expected_attempts or last_verified_age_seconds < 600 else "not_checked"
    )
    # A positive probe resets last_verified, so the next tick leaves the session alone.
    assert await _tick(app, verifier, registry) == 0
    assert len(verifier.prewarm_calls) == expected_attempts


async def test_srt_session_is_never_probed_by_the_korail_keepalive(app) -> None:
    await _seed_account(
        app, auth_status="authenticated", provider=Provider.SRT, login_id="0987654321"
    )
    await _seed_watch(app, provider=Provider.SRT)
    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.SRT: runtime_snapshot(
                Provider.SRT,
                credential_generation="9",
                remaining_seconds=6_000.0,
                last_verified_age_seconds=5_000.0,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=900)

    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == []


@pytest.mark.parametrize("path", ["refresh", "stale", "recovery"])
async def test_background_prewarm_waits_for_demand_until_next_tick(app, path: str) -> None:
    await _seed_account(app, auth_status="auth_required" if path == "recovery" else "authenticated")
    snapshot = (
        runtime_snapshot(
            Provider.KORAIL,
            credential_generation="9",
            remaining_seconds=90.0,
            last_verified_age_seconds=1_710.0,
        )
        if path == "refresh"
        else _cold_snapshot(Provider.KORAIL)
    )
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: snapshot})
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == []
    assert not registry.prewarm_in_flight
    await _seed_watch(app)
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]


@pytest.mark.parametrize("demand", [False, None, True])
async def test_stale_session_recovery_waits_for_demand_before_consuming_recovery_budget(
    app, monkeypatch, demand: bool | None
) -> None:
    # Review regression for t_7f4dcb8d: the recovery/restore path must pass the same
    # demand gate as refresh before it consumes the revision budget or flips the stored
    # status, and an offline reconcile never submits a login either way.
    await _seed_account(app, auth_status="auth_required")
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_authenticated_at = datetime.now(UTC) - timedelta(hours=1)
        await session.commit()
    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                credential_generation="9",
                remaining_seconds=1_500.0,
                last_verified_age_seconds=3.0,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    async def reported_demand(_factory, _provider):
        return demand

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", reported_demand)
        assert await _tick(app, verifier, registry) == int(demand is True)
    assert verifier.prewarm_calls == []
    assert not registry.prewarm_in_flight
    assert (Provider.KORAIL in registry.auth_revision_attempts) is (demand is True)
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == ("authenticated" if demand is True else "auth_required")
    if demand is True:
        assert registry.outcome_for(Provider.KORAIL) == "authenticated"
        return

    # Without demand the gate holds; fresh demand reconciles on the next tick without login.
    assert await _tick(app, verifier, registry) == 0
    await _seed_watch(app)
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == []
    assert Provider.KORAIL in registry.auth_revision_attempts
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"


async def test_adapter_evidence_reconciles_not_checked_account_without_demand(
    app, monkeypatch
) -> None:
    # t_31836f42: a background prewarm or sidecar re-login can succeed while no watch
    # exists. The generation-current READY snapshot is already-paid evidence, so the
    # tick must promote last_auth_status instead of stranding "not_checked" — without
    # any login submission and without spending the demand gate or recovery budget.
    account_id = await _seed_account(app, auth_status="not_checked")
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_authenticated_at = datetime.now(UTC) - timedelta(hours=1)
        await session.commit()
    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                credential_generation="9",
                remaining_seconds=1_500.0,
                last_verified_age_seconds=3.0,
            )
        }
    )
    store = MemoryIdleLoginBudgetStore()
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    demand_lookups = 0

    async def reported_demand(_factory, _provider):
        nonlocal demand_lookups
        demand_lookups += 1
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", reported_demand)
        assert await _tick(app, verifier, registry) == 1

    assert demand_lookups == 0
    assert await store.demand_observed_recently(Provider.KORAIL, account_id, 9) is False
    assert verifier.prewarm_calls == []
    assert Provider.KORAIL not in registry.auth_revision_attempts
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"


async def test_generation_mismatch_evidence_still_pays_demand_gate(app, monkeypatch) -> None:
    # The promotion exception is evidence-bound: an adapter session from another
    # credential generation proves nothing for this account, so the demand gate keeps
    # its old behaviour and the stored "not_checked" stays fail-closed.
    await _seed_account(app, auth_status="not_checked")
    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                credential_generation="8",
                remaining_seconds=1_500.0,
                last_verified_age_seconds=3.0,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    demand_lookups = 0

    async def reported_demand(_factory, _provider):
        nonlocal demand_lookups
        demand_lookups += 1
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", reported_demand)
        assert await _tick(app, verifier, registry) == 0

    assert demand_lookups == 1
    assert verifier.prewarm_calls == []
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "not_checked"


async def test_evidence_loss_after_promotion_demotes_next_tick(app, monkeypatch) -> None:
    # Ordering contract for t_31836f42: promotion on evidence and demotion on evidence
    # loss are mutually exclusive inside one tick and stay fail-closed across ticks —
    # once the adapter session is gone, the account returns to "not_checked" even
    # without demand, exactly like before this change.
    await _seed_account(app, auth_status="not_checked")
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_authenticated_at = datetime.now(UTC) - timedelta(hours=1)
        await session.commit()
    verifier = StubRuntimeVerifier(
        snapshots={
            Provider.KORAIL: runtime_snapshot(
                Provider.KORAIL,
                credential_generation="9",
                remaining_seconds=1_500.0,
                last_verified_age_seconds=3.0,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1
        verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
        assert await _tick(app, verifier, registry) == 0

    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "not_checked"


async def test_aging_evidence_demotes_idle_account_and_demandless_probe_recovers(
    app, monkeypatch
) -> None:
    # t_75e68136 (incident 2026-12-03 09:50~09:53 KST) after fix t_47c29c90 (A+B): a
    # reservation success had just written "authenticated" while the adapter actor
    # session stayed READY and reusable. With no watch demanding a keepalive, nobody
    # refreshed the official verification, so the evidence aged past the
    # keepalive-bounded limit and the next tick demoted the row to "not_checked".
    # Before the fix the account then parked forever (the probe was demand-gated and
    # the t_31836f42 rescue needs exactly the evidence the demotion consumed). The
    # fix separates the KORAIL keepalive probe from demand: the tick that loses the
    # evidence demotes the row and, the probe being due (age >= the 300s interval),
    # immediately probes the live READY session without any watch; the probe's
    # authenticated write restores the row, so the parking state is transient.
    await _seed_account(app, auth_status="authenticated")
    verified_at = datetime(2026, 12, 3, 0, 50, 14, 335244, tzinfo=UTC)
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_authenticated_at = verified_at
        await session.commit()
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        # Snapshot the revision the demotion CAS pins (the commit above rotates
        # updated_at through the ORM onupdate hook).
        pinned_updated_at = account.updated_at
        assert account.last_authenticated_at.replace(tzinfo=UTC) == verified_at

    # Live adapter session (READY, generation-current, reusable) whose last official
    # verification is one second past the evidence limit min(600, keepalive=300).
    aged_snapshot = runtime_snapshot(
        Provider.KORAIL,
        credential_generation="9",
        remaining_seconds=1_500.0,
        last_verified_age_seconds=301.0,
    )
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: aged_snapshot})
    registry = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=300)

    demand_lookups = 0

    async def no_demand(_factory, _provider):
        nonlocal demand_lookups
        demand_lookups += 1
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        # Tick 1: evidence lost -> demotion, then the due keepalive probe runs
        # without demand and its authenticated write restores the row in the tick.
        assert await _tick(app, verifier, registry) == 1
        # Tick 2: the probe refreshed the adapter evidence, so with demand still
        # zero the tick reconciles the outcome without another attempt.
        assert await _tick(app, verifier, registry) == 0

    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    # The gate still evaluates the demand lookup exactly once on the probing tick —
    # the probe ignores the result, it does not skip the query — and the reconciled
    # second tick parks at the probe wait before paying a second single-row SELECT,
    # preserving the "one demand query per tick" contract of t_7f4dcb8d.
    assert demand_lookups == 1
    assert registry.outcome_for(Provider.KORAIL) == "authenticated"
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"
        # The successful probe rotates the row like any authenticated write instead
        # of leaving the pinned-while-parked shape reported from the field.
        assert account.updated_at != pinned_updated_at
        assert account.last_authenticated_at.replace(tzinfo=UTC) > verified_at


async def test_demoted_account_retries_keepalive_probe_without_demand_and_logs_recovery(
    app, monkeypatch, caplog
) -> None:
    # t_47c29c90 contract ②: after the evidence-loss demotion, every admitted probe
    # retry runs without demand under the existing backoff (the backoff itself is
    # never bypassed), and the three transitions that were silent during the 12-03
    # incident — demotion, demand-less retry, authenticated recovery — each leave a
    # log line. Only provider enum values, stored statuses, and integer ages cross
    # these lines; no credential, cookie, or token material is logged.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_account(app, auth_status="authenticated")
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_authenticated_at = datetime.now(UTC) - timedelta(seconds=301)
        await session.commit()

    verifier = StubRuntimeVerifier(
        snapshots={Provider.KORAIL: _idle_ready_snapshot(301.0)},
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=300)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        # Tick 1: demotion, then the first demand-less probe attempt — it fails and
        # arms the failed-probe backoff.
        assert await _tick(app, verifier, registry) == 1
        assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
        # Tick 2: the probe is still due but the backoff must be honoured — even with
        # the demand gate separated, a failing probe does not retry every tick.
        assert await _tick(app, verifier, registry) == 0
        assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
        # Retry after the backoff clears: the probe succeeds and restores the row.
        _clear_backoff(registry)
        verifier.outcomes.clear()
        assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]

    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "rail_waitlist.provider_account_management.runtime"
    ]
    # Guard 1 (demotion moment): exactly once, on the tick that flipped the row.
    assert (
        sum("evidence expired" in message and "not_checked" in message for message in messages) == 1
    )
    # Guard 2 (probe retry moment): once per admitted attempt only — tick 2 waited
    # out the backoff silently, so exactly the two admitted probes logged, each
    # marked as running without demand.
    due_retries = [message for message in messages if "session keepalive due" in message]
    assert len(due_retries) == 2
    assert all("demand=False" in message for message in due_retries)
    # Guard 3 (authenticated restoration): once, naming the recovered stored status.
    assert (
        sum(
            "session recovered" in message and "stored_status=not_checked" in message
            for message in messages
        )
        == 1
    )


@pytest.mark.parametrize("path", ["refresh", "stale"])
async def test_background_demand_lookup_error_skips_only_one_tick(app, monkeypatch, path: str):
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app)
    snapshot = (
        runtime_snapshot(
            Provider.KORAIL,
            credential_generation="9",
            remaining_seconds=90.0,
            last_verified_age_seconds=1_710.0,
        )
        if path == "refresh"
        else _cold_snapshot(Provider.KORAIL)
    )
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: snapshot})
    registry = ProviderRuntimePrewarmRegistry(completed=True)

    async def unavailable(_factory, _provider):
        return None

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", unavailable)
        assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == []
    assert await _tick(app, verifier, registry) == 1


async def test_background_protection_escalates_only_for_submission_and_resets_on_success(app):
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app)
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    blocked = ProviderLoginVerificationOutcome.PROVIDER_BLOCKED
    submitted = ProviderLoginVerification(blocked, background_submission_blocked=True)
    verifier.verifications[Provider.KORAIL] = ProviderLoginVerification(blocked)
    assert await _tick(app, verifier, registry) == 1
    assert 1790 < registry.login_wait(Provider.KORAIL, asyncio.get_running_loop().time())[1] <= 1800
    verifier.verifications[Provider.KORAIL] = submitted
    for delay in (7200, 21600, 43200, 43200):
        _clear_backoff(registry)
        assert await _tick(app, verifier, registry) == 1
        wait = registry.login_wait(Provider.KORAIL, asyncio.get_running_loop().time())[1]
        assert wait is not None and delay - 10 < wait <= delay
        assert await _tick(app, verifier, registry) == 0
    restarted = ProviderRuntimePrewarmRegistry(completed=True)
    assert await _tick(app, verifier, restarted) == 0
    wait = restarted.login_wait(Provider.KORAIL, asyncio.get_running_loop().time())[1]
    assert wait is not None and 7190 < wait <= 7200

    _clear_backoff(registry)
    verifier.verifications.clear()
    assert await _tick(app, verifier, registry) == 1
    assert registry.login_wait(Provider.KORAIL, asyncio.get_running_loop().time()) == (False, None)
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    verifier.verifications[Provider.KORAIL] = submitted
    assert await _tick(app, verifier, registry) == 1
    wait = registry.login_wait(Provider.KORAIL, asyncio.get_running_loop().time())[1]
    assert wait is not None and 7190 < wait <= 7200


@pytest.mark.parametrize("missing_evidence", ["expired", "unprobed", "overdue"])
async def test_unconfirmed_session_does_not_report_authenticated(app, client, missing_evidence):
    await _seed_account(app, auth_status="authenticated")
    last_success = datetime.now(UTC) - timedelta(hours=1)
    async with app.state.test_session_factory() as session:
        row = await session.scalar(select(RailProviderAccount))
        assert row is not None
        row.last_authenticated_at = last_success
        await session.commit()
    snapshot = {
        "expired": _cold_snapshot(Provider.KORAIL),
        "unprobed": runtime_snapshot(
            Provider.KORAIL, credential_generation="9", last_verified_age_seconds=None
        ),
        "overdue": _idle_ready_snapshot(1_200.0),
    }[missing_evidence]
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: snapshot})
    # This test pins the read-path demotion of unconfirmed sessions; keep the probe
    # itself disabled so the tick cannot pre-confirm the row (t_47c29c90 made a due
    # idle probe demand-less and self-healing — pinned by the keepalive tests above
    # and the t_47c29c90 recovery tests below). The evidence-limit reporting verdicts
    # are unchanged by the disabled interval: every age here is also stale at 600.
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    registry.outcomes[Provider.KORAIL] = "authenticated"
    app.state.provider_login_verifier = verifier
    app.state.provider_runtime_prewarm_registry = registry

    assert await _tick(app, verifier, registry) == 0
    assert not verifier.prewarm_calls
    accounts = (await client.get("/api/v1/provider-accounts")).json()
    assert accounts[0]["last_auth_status"] == "not_checked"
    assert (
        datetime.fromisoformat(accounts[0]["last_authenticated_at"]).replace(tzinfo=UTC)
        == last_success
    )
    runtime = (await client.get("/api/v1/provider-runtime-status")).json()
    assert runtime[0]["prewarm_outcome"] == "not_checked"
    assert runtime[0]["locally_reusable"] is (missing_evidence != "expired")
    registry.outcomes[Provider.KORAIL] = "authenticated"  # Snapshot aged before the next tick.
    runtime = (await client.get("/api/v1/provider-runtime-status")).json()
    assert runtime[0]["prewarm_outcome"] == "not_checked"

    await _seed_watch(app)
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    assert await _tick(app, verifier, registry) == 1
    assert (await client.get("/api/v1/provider-accounts")).json()[0]["last_auth_status"] == (
        "authenticated"
    )


async def test_failed_keepalive_probe_keeps_its_backoff_while_session_reads_ready(app) -> None:
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app)
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
        snapshots={Provider.KORAIL: _idle_ready_snapshot(1_200.0)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=900)

    assert await _tick(app, verifier, registry) == 1
    # The snapshot still reads READY; the ready branch must not erase the retry clock
    # and turn an unreachable adapter into a probe on every 10 second tick.
    assert await _tick(app, verifier, registry) == 0
    generation, failure_count, _retry_not_before = registry.prewarm_retry_state[Provider.KORAIL]
    assert (generation, failure_count) == (9, 1)

    _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]


async def test_failed_watch_lookup_keeps_the_failed_probe_backoff(
    app,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app)
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.FAILED},
        snapshots={Provider.KORAIL: _idle_ready_snapshot(1_200.0)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=900)
    assert await _tick(app, verifier, registry) == 1
    failed_probe_retry = registry.prewarm_retry_state[Provider.KORAIL]

    lookup = provider_runtime_module._has_session_keepalive_demand

    def unavailable_database():
        raise RuntimeError("database unavailable")

    async def lookup_with_unavailable_database(_session_factory, provider):
        return await lookup(unavailable_database, provider)

    monkeypatch.setattr(
        provider_runtime_module,
        "_has_session_keepalive_demand",
        lookup_with_unavailable_database,
    )
    # The failed lookup skips this tick's probe without erasing the failed probe's clock.
    assert await _tick(app, verifier, registry) == 0
    assert registry.prewarm_retry_state[Provider.KORAIL] == failed_probe_retry

    monkeypatch.undo()
    # Once the lookup recovers, the next probe still waits out that backoff.
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]


async def test_overdue_locally_reusable_session_does_not_clear_protection_halt(app) -> None:
    await _seed_account(app, auth_status="authenticated")
    await _seed_watch(app)
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    assert await _tick(app, verifier, ProviderRuntimePrewarmRegistry(completed=True)) == 1
    verifier.outcomes.clear()
    verifier.snapshots[Provider.KORAIL] = _idle_ready_snapshot(1_200.0)
    restarted = ProviderRuntimePrewarmRegistry(completed=True, korail_session_keepalive_seconds=900)

    # An old local READY state does not undo a more recent protection verdict.
    assert await _tick(app, verifier, restarted) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert restarted.login_wait(Provider.KORAIL, asyncio.get_running_loop().time())[0]
    _clear_backoff(restarted)
    assert await _tick(app, verifier, restarted) == 1
    cleared = await _halt_row(app)
    assert cleared is not None and cleared.protection_halt_credential_version is None
    assert cleared.last_auth_status == "authenticated"


@pytest.mark.parametrize("value", [-1, 1, 299, 3_601])
def test_keepalive_interval_rejects_values_outside_documented_range(value: int) -> None:
    with pytest.raises(ValueError, match="KORAIL_SESSION_KEEPALIVE_SECONDS"):
        ProviderRuntimePrewarmRegistry(korail_session_keepalive_seconds=value)


def test_keepalive_due_is_korail_scoped_and_needs_a_verified_age() -> None:
    registry = ProviderRuntimePrewarmRegistry(korail_session_keepalive_seconds=900)

    assert registry.session_keepalive_due(Provider.KORAIL, 900.0) is True
    assert registry.session_keepalive_due(Provider.KORAIL, 899.9) is False
    assert registry.session_keepalive_due(Provider.KORAIL, None) is False
    assert registry.session_keepalive_due(Provider.SRT, 10_000.0) is False
    assert (
        ProviderRuntimePrewarmRegistry().session_keepalive_due(Provider.KORAIL, 10_000.0) is False
    )


IDLE_ACCOUNT_ID = "b74b7077-0000-7000-8000-00000000000b"

# ---------------------------------------------------------------------------
# Option B (t_b74b7077): the bounded demand-less idle-login budget, relaxed by
# t_258a204a. The 2026-12-06 redeploy restarted the runtime into a COLD adapter
# with zero watches and stranded the account at not_checked for about 21 minutes
# (17:30:29 -> 17:57:32 KST) because not_checked is not RECOVERABLE and the
# demand gate was the only entry; the 2026-12-08 redeploy repeated the stranding
# once the 24h demand observation expired. These tests pin the finite
# replacement: one demand-less submission per account connection with no demand
# observation required (the observation is an operational marker only); an
# evidence-loss demotion releases the claim so each adapter restart re-arms
# exactly one rebuild; confirmed or uncertain dispatch keeps the claim. The
# account row keeps the history separate when credential versions are reused.
# ---------------------------------------------------------------------------


async def test_cold_restart_waits_for_shared_hold_then_rewarms_once(app, monkeypatch) -> None:
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    provider = Provider.KORAIL
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    monkeypatch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
    verifier.verifications[provider] = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.FAILED,
        failure_kind="provider_cooldown",
        cooldown_reason="provider_access_restricted",
        retry_after_seconds=43_200,
    )
    assert await _tick(app, verifier, registry) == 0
    assert not await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)
    verifier.verifications.clear()
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(provider, 9)]
    registry.provider_deferred_until[provider] = asyncio.get_running_loop().time() - 1
    assert await _tick(app, verifier, registry) == 1
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(provider, 9), (provider, 9)]
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None and account.last_auth_status == "authenticated"


async def test_unbound_cold_marker_requires_continuous_unheld_samples(app, caplog) -> None:
    await _seed_account(app, auth_status="not_checked")
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    provider = Provider.KORAIL
    cold = _cold_snapshot(provider)
    registry = ProviderRuntimePrewarmRegistry(completed=True)
    verifier = StubRuntimeVerifier(snapshots={provider: cold})
    assert await _tick(app, verifier, registry) == 0
    assert provider in registry.unbound_cold_samples
    marker = "Provider runtime cold session prolonged provider=KORAIL credential_generation=null"
    registry.forget_provider(provider)
    registry.provider_deferred_until[provider] = 700.0
    for now in range(0, 1300, 10):
        registry.observe_unbound_cold(provider, 9, cold, now=now)
    assert marker not in caplog.text
    for now in range(1300, 1400, 10):
        registry.observe_unbound_cold(provider, 9, cold, now=now)
    assert caplog.messages.count(marker) == 1
    for snapshot in (None, runtime_snapshot(provider), cold):
        registry.observe_unbound_cold(provider, 9, snapshot, now=1400)
    # A missing snapshot, a revision change or an observation gap starts over.
    for now in range(1410, 2000, 10):
        registry.observe_unbound_cold(provider, 9, cold, now=now)
    registry.observe_unbound_cold(provider, 10, cold, now=2000)
    registry.observe_unbound_cold(provider, 10, cold, now=3000)
    assert caplog.messages.count(marker) == 1
    assert verifier.prewarm_calls == []
    registry.forget_provider(provider)
    assert provider not in registry.unbound_cold_samples


async def test_idle_login_budget_admits_one_cold_not_checked_login_with_demand_history(
    app, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1

    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True
    admitted_lines = [
        record.getMessage()
        for record in caplog.records
        if record.name == "rail_waitlist.provider_account_management.runtime"
        and record.getMessage().startswith("Provider runtime idle login admitted")
    ]
    assert len(admitted_lines) == 1
    match = re.fullmatch(
        r"Provider runtime idle login admitted provider=korail credential_version=9 "
        r"provider_call_id=([0-9a-f]{32})",
        admitted_lines[0],
    )
    assert match is not None, admitted_lines
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"


async def test_idle_login_budget_stays_spent_after_a_verdict_across_ticks(app, monkeypatch) -> None:
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1
        assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True

    # The account loses its evidence again (the 2026-12-06 pattern: cold adapter,
    # stored status back to not_checked). The spent budget must deny a second
    # demand-less submission even from a fresh registry — the store outlives the
    # process, so this account row and credential version get one idle login.
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_auth_status = "not_checked"
        await session.commit()
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(restarted)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, restarted) == 0

    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "not_checked"


async def test_idle_login_budget_releases_the_claim_when_the_evidence_is_lost(
    app, monkeypatch
) -> None:
    # t_258a204a (direction A): the claim belongs to the session generation it was
    # made for. When the evidence is lost again, the demotion releases the claim so
    # the next cold tick rebuilds with the one bounded idle login — an adapter
    # restart must not strand the account at not_checked (the 2026-12-08 redeploy
    # repeated the 2026-12-06 stranding once the demand observation expired).
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})

    async def no_demand(_factory, _provider):
        return False

    # The first cold tick spends the one bounded idle login and claims the budget.
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True

    # The adapter session comes back READY and generation-current: the t_31836f42
    # evidence path re-promotes the row without demand.
    verifier.snapshots[Provider.KORAIL] = runtime_snapshot(
        Provider.KORAIL,
        credential_generation="9",
        remaining_seconds=1_500.0,
        last_verified_age_seconds=3.0,
    )
    promoted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(promoted)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, promoted) == 0
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "authenticated"

    # The session is lost again (cold adapter): the evidence-loss demotion must
    # release the claim of the lost generation. The tick itself admits nothing —
    # the in-memory row was still "authenticated" when the tick loaded it — but
    # the released budget is the re-arm the next tick spends.
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    demoted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(demoted)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, demoted) == 0
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is False

    # The next cold tick spends the released budget and rebuilds the session.
    rebuilt = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(rebuilt)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, rebuilt) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True


async def test_idle_login_budget_is_not_spent_by_a_protection_verdict(app, monkeypatch) -> None:
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    verifier = StubRuntimeVerifier(
        outcomes={Provider.KORAIL: ProviderLoginVerificationOutcome.PROVIDER_BLOCKED},
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1

    # 423 is the protection window's own signal, not a credential verdict: the
    # budget stays intact so the one bounded idle login survives the block.
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is False


async def test_idle_login_budget_admits_a_cold_not_checked_login_without_demand(
    app, monkeypatch, caplog
) -> None:
    # t_258a204a (direction C): the 24h demand observation no longer gates the
    # idle-login budget. A cold not_checked account with zero demand still gets
    # its one bounded login, so an adapter restart cannot strand the account.
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1

    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True
    # The observation marker stays absent — it is operational only now.
    assert await store.demand_observed_recently(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is False
    admitted_lines = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Provider runtime idle login admitted")
    ]
    assert len(admitted_lines) == 1
    assert re.search(
        r"provider=korail credential_version=9 provider_call_id=([0-9a-f]{32})",
        admitted_lines[0],
    )


async def test_idle_login_budget_admits_when_the_observation_has_expired(app, monkeypatch) -> None:
    # t_258a204a: the expired observation was the 2026-12-08 stranding cause
    # (demand marker expired after 24h, budget never spent, zero watches). The
    # admission must no longer depend on the observation.
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    now = [1_000_000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    now[0] += IDLE_LOGIN_DEMAND_OBSERVATION_TTL_SECONDS + 1
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1

    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True


async def test_idle_login_budget_records_demand_observed_on_live_demand(app, monkeypatch) -> None:
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def live_demand(_factory, _provider):
        return True

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", live_demand)
        assert await _tick(app, verifier, registry) == 1

    # t_258a204a: the observation is an operational marker now (the stagnation
    # reading and redis inspection use it), not an admission gate — the
    # demand-free ticks above were admitted without it.
    assert await store.demand_observed_recently(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True


async def test_idle_login_budget_admits_fails_closed_on_every_condition() -> None:
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def admits(provider, auth_status, halted, matching_ready, snapshot_blocked):
        return await registry.idle_login_budget_admits(
            provider,
            IDLE_ACCOUNT_ID,
            9,
            auth_status=auth_status,
            halted=halted,
            matching_ready=matching_ready,
            snapshot_blocked=snapshot_blocked,
        )

    assert await admits(Provider.KORAIL, "not_checked", False, False, False) is True
    assert await admits(Provider.SRT, "not_checked", False, False, False) is False
    assert await admits(Provider.KORAIL, "authenticated", False, False, False) is False
    assert await admits(Provider.KORAIL, "not_checked", True, False, False) is False
    assert await admits(Provider.KORAIL, "not_checked", False, True, False) is False
    assert await admits(Provider.KORAIL, "not_checked", False, False, True) is False
    # A spent budget denies admission even with a fresh observation.
    assert await store.reserve_budget(Provider.KORAIL, IDLE_ACCOUNT_ID, 9, "first") is True
    assert await admits(Provider.KORAIL, "not_checked", False, False, False) is False


async def test_idle_login_budget_is_spent_by_a_submission_whose_response_was_lost(
    app, monkeypatch
) -> None:
    # Review fix ①: the operator already received the form even though the
    # response never came back. The stored status folds (it stays not_checked
    # because a failed verdict never rewrites the row), but the budget is spent
    # and the next tick cannot re-submit the same connection.
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    verifier = StubRuntimeVerifier(
        verifications={
            Provider.KORAIL: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                failure_kind="provider_submission_failed",
                retry_after_seconds=300,
            )
        },
        snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)},
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, registry) == 1

    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.last_auth_status == "not_checked"

    restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(restarted)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, restarted) == 0
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9)]


async def test_idle_login_budget_normal_surveillance_demand_survives_a_cold_restart(
    app, monkeypatch
) -> None:
    # Review fix ③: normal surveillance also records observed demand, so the
    # "normal watch -> demand 0 -> cold restart" transition keeps the account
    # eligible for its one bounded idle login (the t_31836f42 evidence promotion
    # stays excluded from demand).
    await _seed_account(app, auth_status="authenticated", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    async def live_demand(_factory, _provider):
        return True

    async def no_demand(_factory, _provider):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", live_demand)
        assert await _tick(app, verifier, registry) == 1
    assert await store.demand_observed_recently(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True

    # Demand drops to zero and the runtime restarts cold into not_checked: the
    # observation recorded by normal surveillance is what still qualifies the
    # one bounded idle login.
    async with app.state.test_session_factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.last_auth_status = "not_checked"
        await session.commit()
    verifier.snapshots[Provider.KORAIL] = _cold_snapshot(Provider.KORAIL)
    restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    _clear_backoff(restarted)
    with monkeypatch.context() as patch:
        patch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
        assert await _tick(app, verifier, restarted) == 1
    assert verifier.prewarm_calls == [(Provider.KORAIL, 9), (Provider.KORAIL, 9)]
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True


@pytest.mark.parametrize(
    ("failure", "spends"),
    [
        ("search_return", True),
        ("legacy_failed", True),
        ("timeout", True),
        ("transport", True),
        ("http_5xx", True),
        ("bad_json", True),
        ("invalid_response", True),
        ("cancelled", True),
        ("sidecar_before_submit", False),
        ("cooldown", False),
        ("protection", False),
        ("disabled", False),
        ("invalid_identifier", False),
        ("api_before_request", False),
    ],
)
async def test_idle_login_budget_across_the_sidecar_boundary(
    app, monkeypatch, failure: str, spends: bool
) -> None:
    await _seed_account(
        app,
        auth_status="not_checked",
        account_id=IDLE_ACCOUNT_ID,
        login_id=("a" * 129 if failure == "invalid_identifier" else "1234567890"),
    )
    store = MemoryIdleLoginBudgetStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    requests = []
    entered = asyncio.Event()

    async def sidecar(request):
        if request.method == "GET":
            assert request.url.path == "/v1/session-state"
            return httpx2.Response(200, json={"state": "cold", "locally_reusable": False})
        assert request.url.path == "/v1/prewarm-login"
        requests.append(request.url.path)
        if failure == "cancelled":
            entered.set()
            await asyncio.sleep(60)
        if failure == "timeout":
            raise httpx2.ReadTimeout("fixture timeout", request=request)
        if failure == "transport":
            raise httpx2.ReadError("fixture disconnect", request=request)
        if failure == "http_5xx":
            return httpx2.Response(502)
        if failure == "bad_json":
            return httpx2.Response(200, content=b"not JSON")
        if failure == "invalid_response":
            return httpx2.Response(200, json={"outcome": "unknown"})
        if failure == "protection":
            return httpx2.Response(423)
        if failure == "cooldown":
            return httpx2.Response(
                200,
                json={
                    "outcome": "failed",
                    "failure_kind": "provider_cooldown",
                    "cooldown_reason": "provider_unavailable",
                    "retry_after_seconds": 300,
                },
            )
        if failure in {"search_return", "sidecar_before_submit"}:
            return httpx2.Response(
                200,
                json={
                    "outcome": "failed",
                    "submission_dispatched": failure == "search_return",
                },
            )
        assert failure == "legacy_failed"
        return httpx2.Response(200, json={"outcome": "failed"})

    async def no_demand(_factory, _provider):
        return False

    def local_failure(_credentials):
        raise RuntimeError("fixture before request")

    monkeypatch.setattr(provider_runtime_module, "_has_session_keepalive_demand", no_demand)
    base_url = "http://korail-browser-adapter:8001"
    transport = HttpBrowserAdapterTransport(base_url, 1.0, None)
    await transport.close()
    async with httpx2.AsyncClient(
        base_url=base_url, transport=httpx2.MockTransport(sidecar)
    ) as wire:
        monkeypatch.setattr(transport, "_client", wire)
        source = KorailBrowserSeatSource(
            enabled=failure != "disabled",
            adapter_url=base_url,
            cache_ttl_seconds=60,
            timeout_seconds=1.0,
            rate_limit_cooldown_seconds=300,
            protection_cooldown_seconds=300,
            transport=transport,
        )
        if failure == "api_before_request":
            monkeypatch.setattr(source, "_build_login_verify_request", local_failure)
        verifier = ProviderLoginVerifier(source)
        registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        if failure == "cancelled":
            async with asyncio.timeout(5):
                task = asyncio.create_task(_tick(app, verifier, registry))
                try:
                    await entered.wait()
                    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True
                finally:
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
        else:
            assert await _tick(app, verifier, registry) == (0 if failure == "cooldown" else 1)
        no_request = failure in {"disabled", "invalid_identifier", "api_before_request"}
        assert len(requests) == (0 if no_request else 1)
        if spends:
            # A fresh registry has no retry backoff or in-flight state to mask a duplicate.
            restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
            assert await _tick(app, verifier, restarted) == 0
            assert requests == ["/v1/prewarm-login"]
        assert registry.prewarm_in_flight == set()
        assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is spends


async def test_automatic_login_ready_loss_and_cold_fallback_share_one_idle_claim(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="authenticated", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(
        snapshots={provider: _idle_ready_snapshot(899.0)},
        verifications={
            provider: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED, submission_state="unknown"
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(
        completed=True, korail_session_keepalive_seconds=900, idle_login_budget=store
    )
    assert await _tick(app, verifier, registry) == 0
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    assert await _tick(app, verifier, registry) == 1
    # Same stale READY after a lost response, then a COLD adapter after restart.
    for snapshot in (_idle_ready_snapshot(919.0), _cold_snapshot(provider)):
        verifier.snapshots[provider] = snapshot
        restarted = ProviderRuntimePrewarmRegistry(
            completed=True, korail_session_keepalive_seconds=900, idle_login_budget=store
        )
        assert await _tick(app, verifier, restarted) == 0
    assert verifier.prewarm_calls == [(provider, 9)]


async def test_automatic_login_missing_ack_with_live_demand_never_dispatches(app) -> None:
    class LostReplyStore(MemoryIdleLoginBudgetStore):
        async def reserve_automatic(self, provider, account_id, owner):
            assert await super().reserve_automatic(provider, account_id, owner) == 0
            return None

    provider = Provider.KORAIL
    await _seed_watch(app)
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=LostReplyStore())
    assert await _tick(app, verifier, registry) == 0
    assert await _tick(app, verifier, registry) == 0
    assert not verifier.prewarm_calls and not registry.prewarm_in_flight
    assert not registry.auth_revision_attempts
    assert (
        registry.login_gate(provider, asyncio.get_running_loop().time()).gate == "prewarm_backoff"
    )


async def test_automatic_login_window_survives_demotion_restart_and_demand_changes(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    now = [1000.0]
    store = MemoryIdleLoginBudgetStore(clock=lambda: now[0])
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    for index in range(3):
        registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        assert await _tick(app, verifier, registry) == 1
        assert await _tick(app, verifier, registry) == 0
        assert len(verifier.prewarm_calls) == index + 1
        verifier.snapshots[provider] = _cold_snapshot(provider)
        assert await _tick(app, verifier, registry) == 0  # demote only
        assert (await _halt_row(app)).last_auth_status == "not_checked"
        now[0] += 1800
    await _seed_watch(app)
    restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    assert await _tick(app, verifier, restarted) == 0
    assert len(verifier.prewarm_calls) == 3
    assert not restarted.prewarm_in_flight
    assert restarted.login_wait(provider, asyncio.get_running_loop().time())[1] is not None
    # Same-generation official evidence is free, even with no slots left.
    verifier.snapshots[provider] = _idle_ready_snapshot(2.0)
    assert await _tick(app, verifier, restarted) == 1
    assert (await _halt_row(app)).last_auth_status == "authenticated"
    assert len(verifier.prewarm_calls) == 3
    now[0] = 1000.0 + 86400
    verifier.snapshots[provider] = _cold_snapshot(provider)
    assert await _tick(app, verifier, restarted) == 1
    assert len(verifier.prewarm_calls) == 4


async def test_automatic_login_defers_until_hold_expires_then_confirms_late_ready(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    verifier.verifications[provider] = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.FAILED,
        failure_kind="provider_cooldown",
        cooldown_reason="provider_access_restricted",
        retry_after_seconds=7200,
    )
    assert await _tick(app, verifier, registry) == 0
    assert not await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)
    assert await _tick(app, verifier, registry) == 0
    assert len(verifier.prewarm_calls) == 1  # deferral, no submission
    registry.provider_deferred_until[provider] = asyncio.get_running_loop().time() - 1
    verifier.verifications[provider] = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.FAILED, submission_state="unknown"
    )
    assert await _tick(app, verifier, registry) == 1
    assert await _tick(app, verifier, registry) == 0
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    verifier.snapshots[provider] = _idle_ready_snapshot(2.0)
    assert await _tick(app, verifier, registry) == 1
    assert await _tick(app, verifier, registry) == 0
    assert (await _halt_row(app)).last_auth_status == "authenticated"
    assert len(verifier.prewarm_calls) == 2
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "second") == 0
    await store.finish_automatic(provider, IDLE_ACCOUNT_ID, "second", refund=False)
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "third") == 0


async def test_automatic_login_failures_back_off_and_stop_even_before_dispatch(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(
        snapshots={provider: _cold_snapshot(provider)},
        verifications={
            provider: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED, submission_state="not_dispatched"
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    for delay in (5, 10, 20):
        start = asyncio.get_running_loop().time()
        assert await _tick(app, verifier, registry) == 1
        assert registry.prewarm_retry_state[provider][2] >= start + delay
        assert await _tick(app, verifier, registry) == 0
        _clear_backoff(registry)
    assert await _tick(app, verifier, registry) == 0
    assert len(verifier.prewarm_calls) == 3
    assert not await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)


async def test_browser_launch_failures_do_not_spend_the_automatic_budget(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(
        snapshots={provider: _cold_snapshot(provider)},
        verifications={
            provider: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED,
                submission_state="not_dispatched",
                browser_launch_failed=True,
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    for _ in range(4):
        assert await _tick(app, verifier, registry) == 1
        _clear_backoff(registry)
    assert len(verifier.prewarm_calls) == 4
    assert not await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)


async def test_post_submission_failures_still_spend_the_automatic_budget(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(
        snapshots={provider: _cold_snapshot(provider)},
        verifications={
            provider: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.FAILED, submission_state="dispatched"
            )
        },
    )
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    assert await _tick(app, verifier, registry) == 1
    assert len(verifier.prewarm_calls) == 1
    # The dispatched failure consumed one automatic slot (and the idle
    # claim), so only two manual slots remain before the rolling limit.
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "second") == 0
    await store.finish_automatic(provider, IDLE_ACCOUNT_ID, "second", refund=False)
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "third") == 0
    await store.finish_automatic(provider, IDLE_ACCOUNT_ID, "third", refund=False)
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "fourth") != 0
    assert await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)


@pytest.mark.parametrize(
    "relink, ready, hold",
    [(True, True, False), (True, False, True), (True, True, True), (False, True, False)],
)
async def test_automatic_budget_tracks_account_row_between_ticks(app, relink, ready, hold) -> None:
    provider = Provider.KORAIL
    old_id = await _seed_account(app, auth_status="not_checked", credential_version=1)
    store = MemoryIdleLoginBudgetStore()
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    verifier.verifications[provider] = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.FAILED, submission_state="not_dispatched"
    )
    for _ in range(3):
        assert await _tick(app, verifier, registry) == 1
        _clear_backoff(registry, 1)
    assert await _tick(app, verifier, registry) == 0
    clock = asyncio.get_running_loop().time
    assert registry.login_wait(provider, clock())[1] > 80_000
    if hold:
        registry.defer_prewarm(
            provider, retry_after_seconds=600, now=clock(), reason="provider_access_restricted"
        )

    # No empty tick between unlink and the verified replacement. An ordinary
    # save rotates the version on the same row instead and must still be capped.
    version = 1 if relink else 2
    async with app.state.test_session_factory() as session:
        if relink:
            await delete_provider_account(session, provider)
        await upsert_provider_account(
            session,
            provider,
            RailProviderAccountUpsert.model_validate(
                {
                    "login_method": "membership_number",
                    "login_id": "fixture",
                    "password": new_log_id(),
                }
            ),
            verified_credential_version=version,
        )
        row_id = await session.scalar(select(RailProviderAccount.id))
        assert row_id and (row_id != old_id) is relink
    verifier.verifications.clear()
    if ready:
        verifier.snapshots[provider] = runtime_snapshot(
            provider, credential_generation=str(version)
        )
        assert await _tick(app, verifier, registry) == 0
        if relink and not hold:
            assert registry.login_wait(provider, clock()) == (False, None)
            assert registry.login_gate(provider, clock()) is None
        if relink:
            assert registry.outcome_for(provider) == "authenticated"
    verifier.snapshots[provider] = _cold_snapshot(provider)
    assert await _tick(app, verifier, registry) == 0
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    if hold:
        assert await _tick(app, verifier, registry) == 0
        gate = registry.login_gate(provider, clock())
        assert gate is not None and gate.reason == "provider_access_restricted"
        registry.provider_deferred_until[provider] = clock() - 1
    assert await _tick(app, verifier, registry) == int(relink)
    assert await _tick(app, verifier, registry) == 0
    assert len(verifier.prewarm_calls) == 3 + int(relink)
    if relink:
        assert (await _halt_row(app)).last_auth_status == "authenticated"
        assert await store.budget_spent(provider, row_id, version)
    else:
        restarted = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        assert await _tick(app, verifier, restarted) == 0
        assert restarted.login_wait(provider, clock())[1] > 80_000
    assert await store.reserve_automatic(provider, old_id, "over-limit") > 80_000


@pytest.mark.parametrize("phase", ["claim", "response", "ready"])
@pytest.mark.parametrize("relink", [True, False], ids=["new-row-v1", "same-row-v2"])
async def test_automatic_login_ignores_replaced_account(app, phase, relink) -> None:
    provider = Provider.KORAIL
    first = await _seed_account(app, auth_status="not_checked", credential_version=1)
    version = 1 if relink else 2
    reached = asyncio.Event()
    resume = asyncio.Event()

    async def pause(at):
        if at == phase:
            reached.set()
            await resume.wait()

    class Budget(MemoryIdleLoginBudgetStore):
        async def reserve_budget(self, provider, account_id, credential_version, owner):
            claimed = await super().reserve_budget(provider, account_id, credential_version, owner)
            assert claimed
            await pause("claim")
            return claimed

    class Verifier(StubRuntimeVerifier):
        async def session_snapshot(self, provider):
            await pause("ready")
            return await super().session_snapshot(provider)

        async def prewarm(self, provider, credentials):
            result = await super().prewarm(provider, credentials)
            await pause("response")
            return result

    store = Budget()
    verifier = Verifier(
        snapshots={
            provider: runtime_snapshot(
                provider,
                credential_generation="1",
                remaining_seconds=1_500,
                last_verified_age_seconds=2 if phase == "ready" else 601,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(
        completed=True, korail_session_keepalive_seconds=3600, idle_login_budget=store
    )
    task = asyncio.create_task(_tick(app, verifier, registry))
    try:
        await asyncio.wait_for(reached.wait(), timeout=5)
        async with app.state.test_session_factory() as session:
            if relink:
                await delete_provider_account(session, provider)
            replacement = await upsert_provider_account(
                session,
                provider,
                RailProviderAccountUpsert.model_validate(
                    {
                        "login_method": "membership_number",
                        "login_id": "fixture",
                        "password": new_log_id(),
                    }
                ),
                verified_credential_version=version,
            )
            row_id = await session.scalar(select(RailProviderAccount.id))
            assert row_id and (row_id != first) is relink
            assert replacement.updated_at is not None
            assert await record_provider_protection_halt(
                session,
                provider,
                expected_credential_version=version,
                expected_revision_micros=auth_revision_micros(replacement.updated_at),
            )
        await _seed_watch(app, status=WatchStatus.AUTH_REQUIRED)
        async with app.state.test_session_factory() as session:
            session.add(
                WatchTransitionHistory(
                    watch_id=await session.scalar(select(Watch.id)),
                    from_status=WatchStatus.RESERVING,
                    to_status=WatchStatus.AUTH_REQUIRED,
                    reason="reservation_auth_required",
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
        protected = await _halt_row(app)
        assert protected.last_auth_status == "provider_blocked" and await _gate_halted(app)
    finally:
        resume.set()
        await task

    started = phase == "response"
    assert verifier.prewarm_calls == [(provider, 1)] * int(started)
    assert await _halt_row(app) == protected and await _gate_halted(app)
    async with app.state.test_session_factory() as session:
        assert not await has_authenticated_provider_account(session, provider)
        assert await session.scalar(select(Watch.status)) is WatchStatus.AUTH_REQUIRED
        assert not await session.scalar(
            select(IdempotencyRecord.id).where(
                IdempotencyRecord.scope == "korail-idle-login-verified-owner"
            )
        )
    assert await store.budget_spent(provider, first, 1) is started
    assert not await store.budget_spent(provider, row_id, version)
    assert not registry.prewarm_in_flight
    assert registry.outcome_for(provider) != "authenticated"
    for i in range(3 - int(started)):
        assert await store.reserve_automatic(provider, first, str(i)) == 0
        await store.finish_automatic(provider, first, str(i), refund=False)
    delay = await store.reserve_automatic(provider, first, "limit")
    assert delay is not None and delay > 0


async def test_automatic_login_successful_keepalives_do_not_consume_daily_slots(
    app, caplog
) -> None:
    provider = Provider.KORAIL
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_account(app, auth_status="authenticated", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(
        verifications={
            provider: ProviderLoginVerification(
                ProviderLoginVerificationOutcome.AUTHENTICATED, submission_state="not_dispatched"
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(
        completed=True, korail_session_keepalive_seconds=300, idle_login_budget=store
    )
    for _ in range(5):
        verifier.snapshots[provider] = _idle_ready_snapshot(301)
        assert await _tick(app, verifier, registry) == 1
        assert not await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)
    assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, "first") == 0
    # Each keepalive completed without dispatching a credential submission;
    # the completion line must carry that fact, not just the outcome.
    completed = [
        record
        for record in caplog.records
        if record.getMessage().startswith("Provider runtime prewarm completed")
    ]
    assert len(completed) == 5
    assert all("submission_state=not_dispatched" in record.getMessage() for record in completed)


@pytest.mark.parametrize("after_error", ["recover", "replacement", "unknown", "refund_error"])
async def test_idle_owner_read_error_closes_gate_then_rechecks_only_proven_login(
    app, after_error
) -> None:
    class Unavailable:
        async def execute_command(self, *args):
            assert args[0] == "GET"
            raise TimeoutError

        async def aclose(self) -> None:
            raise AssertionError

    class Budget(MemoryIdleLoginBudgetStore):
        offline = False
        refunds = 0

        async def budget_owner(self, provider, account_id, credential_version):
            key = (provider, account_id, credential_version)
            if self.offline:
                return await RedisIdleLoginBudgetStore(Unavailable()).budget_owner(*key)
            return await super().budget_owner(*key)

        async def refund_budget(self, provider, account_id, credential_version, owner):
            self.refunds += 1
            if after_error != "refund_error" or self.refunds > 1:
                await super().refund_budget(provider, account_id, credential_version, owner)

    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = Budget()
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    assert await _tick(app, verifier, registry) == 1
    success = await _halt_row(app)
    assert success.last_auth_status == "authenticated" and success.last_authenticated_at
    old = await store.budget_owner(*key)
    assert old
    verifier.snapshots[provider] = _cold_snapshot(provider)
    store.offline = True
    assert await _tick(app, verifier, registry) == 0
    lost = await _halt_row(app)
    assert lost.last_auth_status == "not_checked"
    assert lost.last_authenticated_at == success.last_authenticated_at
    assert lost.updated_at == success.updated_at
    assert registry.outcome_for(provider) == "not_checked"
    async with app.state.test_session_factory() as session:
        assert not await has_authenticated_provider_account(session, provider)
    assert store.refunds == 0 and await store.budget_spent(*key)
    store.offline = False
    if after_error == "replacement":
        await MemoryIdleLoginBudgetStore.refund_budget(store, *key, old)
        assert await store.reserve_budget(*key, "new-owner")
    if after_error == "unknown":
        verifier.verifications[provider] = ProviderLoginVerification(
            ProviderLoginVerificationOutcome.FAILED, submission_state="unknown"
        )
    calls = []
    for _ in range(4):
        fresh = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        calls.append(await _tick(app, verifier, fresh))
    retry = after_error in {"recover", "unknown"}
    assert calls == [int(retry), 0, 0, 0]
    assert verifier.prewarm_calls == [(provider, 9)] * (1 + int(retry))
    assert store.refunds == int(after_error != "replacement")
    assert await store.budget_spent(*key)
    if after_error == "replacement":
        assert await store.budget_owner(*key) == "new-owner"
    expected = "authenticated" if after_error == "recover" else "not_checked"
    assert (await _halt_row(app)).last_auth_status == expected
    assert await store.reserve_automatic(*key[:2], "next") == 0
    await store.finish_automatic(*key[:2], "next", refund=False)
    delay = await store.reserve_automatic(*key[:2], "limit")
    assert delay is not None and (delay > 0) is retry


@pytest.mark.parametrize(
    ("failure", "ready_before_commit"),
    [
        pytest.param("db", False, id="db"),
        pytest.param("cancel", False, id="cancel"),
        pytest.param("get", False, id="get"),
        pytest.param("db", True, id="db-ready-before-commit"),
    ],
)
async def test_idle_login_settlement_survives_demotion_interruption(
    app, db_engine, monkeypatch, failure, ready_before_commit
) -> None:
    class Budget(MemoryIdleLoginBudgetStore):
        offline = False

        async def budget_owner(self, provider, account_id, credential_version):
            if self.offline:
                raise TimeoutError
            return await super().budget_owner(provider, account_id, credential_version)

        async def refund_budget(self, provider, account_id, credential_version, owner):
            refunds.append(owner)
            await super().refund_budget(provider, account_id, credential_version, owner)

        async def reserve_budget(
            self, provider: Provider, account_id: str, credential_version: int, owner: str
        ) -> bool:
            reserved = await super().reserve_budget(provider, account_id, credential_version, owner)
            if reserved:
                charges.append(owner)
            return reserved

    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = Budget()
    refunds: list[str] = []
    charges: list[str] = []
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})

    async def tick():
        fresh = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        return await _tick(app, verifier, fresh)

    assert await tick() == 1
    old = await store.budget_owner(*key)
    assert old and (await _halt_row(app)).last_auth_status == "authenticated"
    verifier.snapshots[provider] = _cold_snapshot(provider)
    if failure == "get":
        store.offline = True
        assert await tick() == 0
        assert await tick() == 0
        store.offline = False
    elif failure == "cancel":
        entered = asyncio.Event()

        async def pause(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        with monkeypatch.context() as patch:
            patch.setattr(provider_runtime_module, "_release_idle_login_claim", pause)
            task = asyncio.create_task(tick())
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                assert (await _halt_row(app)).last_auth_status == "not_checked"
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
    else:

        def fail_settlement(conn, cursor, statement, params, context, many):
            if statement.startswith("DELETE FROM idempotency_records"):
                raise RuntimeError("fixture settlement write")

        event.listen(db_engine.sync_engine, "before_cursor_execute", fail_settlement)
        try:
            with pytest.raises(RuntimeError, match="fixture settlement write"):
                await tick()
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", fail_settlement)
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    assert refunds == [] and await store.budget_owner(*key) == old
    if ready_before_commit:
        # Hold the first manager after it publishes READY but before it can
        # persist authentication. The second manager reconciles locally.
        ready = asyncio.Event()
        reconciled = asyncio.Event()
        prewarm = verifier.prewarm

        async def publish_ready_and_wait(provider, credentials):
            verification = await prewarm(provider, credentials)
            ready.set()
            await reconciled.wait()
            return verification

        async def reconcile_before_commit():
            await ready.wait()
            result = await tick()
            assert (await _halt_row(app)).last_auth_status == "authenticated"
            reconciled.set()
            return result

        with monkeypatch.context() as patch:
            patch.setattr(verifier, "prewarm", publish_ready_and_wait)
            async with asyncio.timeout(10), asyncio.TaskGroup() as managers:
                login = managers.create_task(tick())
                reconcile = managers.create_task(reconcile_before_commit())
        assert login.result() == reconcile.result() == 1
    else:
        await asyncio.gather(tick(), tick())

    # The tick count includes local reconciliation. Assert the actual settlement
    # and login effects: one refund of the old claim and one new login charge.
    assert await tick() == 0
    assert refunds == [old] and verifier.prewarm_calls == [(provider, 9)] * 2
    assert (await _halt_row(app)).last_auth_status == "authenticated"
    current = await store.budget_owner(*key)
    assert current is not None and current != old
    assert charges == [old, current]
    assert await store.reserve_automatic(*key[:2], "third") == 0
    await store.finish_automatic(*key[:2], "third", refund=False)
    delay = await store.reserve_automatic(*key[:2], "limit")
    assert delay is not None and delay > 0


@pytest.mark.parametrize("phase", ["startup", "periodic", "pending"])
@pytest.mark.parametrize("case", ["commit_error", "success", "refund_unknown", "error_only"])
async def test_session_manager_shutdown_during_idle_settlement(
    app, monkeypatch, caplog, phase, case
) -> None:
    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    factory = app.state.test_session_factory
    refunds: list[str] = []
    entered = asyncio.Event()
    resume = asyncio.Event()
    next_cycles = asyncio.Event()

    class Budget(MemoryIdleLoginBudgetStore):
        offline = False

        async def budget_owner(self, provider, account_id, credential_version):
            if self.offline:
                raise TimeoutError
            return await super().budget_owner(provider, account_id, credential_version)

        async def refund_budget(self, provider, account_id, credential_version, owner):
            refunds.append(owner)
            if case == "refund_unknown":
                raise TimeoutError("fixture refund detail")
            await super().refund_budget(provider, account_id, credential_version, owner)

    class Verifier(StubRuntimeVerifier):
        reads = 0

        async def session_snapshot(self, provider):
            self.reads += 1
            if self.reads == 4:
                next_cycles.set()
                await asyncio.Event().wait()
            return await super().session_snapshot(provider)

    store = Budget()
    previous = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})

    async def tick():
        return await _tick(app, previous, ProviderRuntimePrewarmRegistry(idle_login_budget=store))

    assert await tick() == 1
    old = await store.budget_owner(*key)
    assert old
    previous.snapshots[provider] = _cold_snapshot(provider)
    if phase == "pending":
        # Leave the verified claim pending for the demand-less recheck path.
        store.offline = True
        assert await tick() == 0
        store.offline = False
        assert (await _halt_row(app)).last_auth_status == "not_checked"

    commit = factory.class_.commit
    failed = False

    async def pause_first_commit(session):
        nonlocal failed
        if not entered.is_set():
            entered.set()
            await resume.wait()
            if case in {"commit_error", "error_only"}:
                failed = True
                raise OperationalError("fixture commit detail", (), OSError())
        await commit(session)

    verifier = Verifier(snapshots={provider: _cold_snapshot(provider)})
    monkeypatch.setattr(app.state, "provider_login_verifier", verifier)
    registry = ProviderRuntimePrewarmRegistry(
        completed=phase == "periodic", idle_login_budget=store
    )
    entry = (
        maintain_provider_sessions
        if phase == "periodic"
        else provider_runtime_module.run_provider_session_manager
    )
    with monkeypatch.context() as patch:
        patch.setattr(factory.class_, "commit", pause_first_commit)
        manager = asyncio.create_task(
            entry(factory, app.state.provider_login_verifier, registry, interval_seconds=0)
        )
        observed = asyncio.create_task(next_cycles.wait())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert (await _halt_row(app)).last_auth_status == "not_checked"
            assert not refunds and await store.budget_owner(*key) == old
            if case != "error_only":
                assert manager.cancel("shutdown")
                await asyncio.sleep(0)
                assert not manager.done()
            resume.set()
            # Unlike wait_for(manager), this cannot issue a second cancellation.
            done, _ = await asyncio.wait(
                (manager, observed), return_when=asyncio.FIRST_COMPLETED, timeout=5
            )
            assert failed == (case in {"commit_error", "error_only"})
            assert "fixture commit detail" not in caplog.text
            assert "fixture refund detail" not in caplog.text
            if case == "error_only":
                assert done == {observed} and not manager.done()
                assert verifier.prewarm_calls == [(provider, 9)] and refunds == [old]
                assert (await _halt_row(app)).last_auth_status == "authenticated"
                return
            assert done == {manager} and manager.cancelled()
            with pytest.raises(asyncio.CancelledError, match="shutdown"):
                await manager
            assert verifier.reads == 1 and not verifier.prewarm_calls
        finally:
            resume.set()
            for task in (manager, observed):
                if not task.done():
                    task.cancel()
            await asyncio.gather(manager, observed, return_exceptions=True)

    assert (await _halt_row(app)).last_auth_status == "not_checked"
    async with factory() as session:
        records = await session.execute(
            select(IdempotencyRecord.scope, IdempotencyRecord.resource_id)
        )
        expected = [("korail-idle-login-release-pending", old)] if failed else []
        assert records.all() == expected
    assert refunds == ([] if failed else [old])
    assert await store.budget_owner(*key) == (None if case == "success" else old)
    # Only a new manager may resume recovery. Never replay an uncertain refund.
    recover = case != "refund_unknown"
    # Race two cold readers for the same claim. A later READY reader can
    # legitimately count a local reconciliation as a second tick, as tested
    # separately in db-ready-before-commit, without making another login.
    both_cold = asyncio.Barrier(2)
    read_snapshot = previous.session_snapshot

    async def read_together(current_provider):
        snapshot = await read_snapshot(current_provider)
        assert snapshot == _cold_snapshot(provider)
        await both_cold.wait()
        return snapshot

    with monkeypatch.context() as patch:
        patch.setattr(previous, "session_snapshot", read_together)
        async with asyncio.timeout(5):
            assert sum(await asyncio.gather(tick(), tick())) == int(recover)
    assert await tick() == 0
    assert refunds == [old]
    assert previous.prewarm_calls == [(provider, 9)] * (1 + int(recover))
    owner = await store.budget_owner(*key)
    assert owner is not None and (owner != old) is recover
    expected_status = "authenticated" if recover else "not_checked"
    assert (await _halt_row(app)).last_auth_status == expected_status
    assert await store.reserve_automatic(*key[:2], "next") == 0
    await store.finish_automatic(*key[:2], "next", refund=False)
    delay = await store.reserve_automatic(*key[:2], "limit")
    assert delay is not None and (delay > 0) is recover


async def test_idle_login_cancellation_during_committed_release_finishes_once(
    app, monkeypatch
) -> None:
    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})

    async def tick():
        return await _tick(app, verifier, ProviderRuntimePrewarmRegistry(idle_login_budget=store))

    assert await tick() == 1
    old = await store.budget_owner(*key)
    assert old
    verifier.snapshots[provider] = _cold_snapshot(provider)
    committed = asyncio.Event()
    resume = asyncio.Event()
    session_class = app.state.test_session_factory.class_
    commit = session_class.commit

    async def pause_after_commit(session):
        await commit(session)
        committed.set()
        await resume.wait()

    with monkeypatch.context() as patch:
        patch.setattr(session_class, "commit", pause_after_commit)
        task = asyncio.create_task(tick())
        try:
            await asyncio.wait_for(committed.wait(), timeout=5)
            assert (await _halt_row(app)).last_auth_status == "not_checked"
            assert await store.budget_owner(*key) == old
        finally:
            task.cancel()
            resume.set()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert not await store.budget_spent(*key)
    assert await tick() == 1
    assert await tick() == 0
    assert await store.budget_owner(*key) not in (None, old)
    assert verifier.prewarm_calls == [(provider, 9)] * 2


async def test_slow_idle_owner_read_cannot_consume_the_next_pending_episode(app) -> None:
    entered = asyncio.Event()
    resume = asyncio.Event()

    class Budget(MemoryIdleLoginBudgetStore):
        offline = False

        async def budget_owner(self, provider, account_id, credential_version):
            if self.offline:
                raise TimeoutError
            owner = await super().budget_owner(provider, account_id, credential_version)
            if not entered.is_set():
                entered.set()
                await resume.wait()
            return owner

    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = Budget()
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})

    async def tick():
        return await _tick(app, verifier, ProviderRuntimePrewarmRegistry(idle_login_budget=store))

    assert await tick() == 1
    verifier.snapshots[provider] = _cold_snapshot(provider)
    slow = asyncio.create_task(tick())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert await tick() == 1
        second = await store.budget_owner(*key)
        assert second
        verifier.snapshots[provider] = _cold_snapshot(provider)
        store.offline = True
        assert await tick() == 0
        store.offline = False
    finally:
        resume.set()
        await slow
    assert await store.budget_owner(*key) == second
    assert await tick() == 1
    assert await store.budget_owner(*key) not in (None, second)
    assert await tick() == 0
    assert verifier.prewarm_calls == [(provider, 9)] * 3


@pytest.mark.parametrize("case", ["pending", "mismatch", "refund_error", "unknown"])
async def test_idle_login_late_ready_does_not_release_unproven_claim(app, case) -> None:
    class Budget(MemoryIdleLoginBudgetStore):
        offline = False

        async def budget_owner(self, provider, account_id, credential_version):
            if self.offline:
                raise TimeoutError
            return await super().budget_owner(provider, account_id, credential_version)

        async def refund_budget(self, provider, account_id, credential_version, owner):
            refunds.append(owner)
            if case != "refund_error" or len(refunds) > 1:
                await super().refund_budget(provider, account_id, credential_version, owner)

    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = Budget()
    refunds: list[str] = []
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})

    async def tick():
        return await _tick(app, verifier, ProviderRuntimePrewarmRegistry(idle_login_budget=store))

    if case == "unknown":
        verifier.verifications[provider] = ProviderLoginVerification(
            ProviderLoginVerificationOutcome.FAILED, submission_state="unknown"
        )
    assert await tick() == 1
    old = await store.budget_owner(*key)
    assert old
    if case != "unknown":
        verifier.snapshots[provider] = _cold_snapshot(provider)
        store.offline = case == "pending"
        if case == "mismatch":
            await MemoryIdleLoginBudgetStore.refund_budget(store, *key, old)
            assert await store.reserve_budget(*key, "replacement")
        assert await tick() == 0
        store.offline = False
        if case == "pending":
            await MemoryIdleLoginBudgetStore.refund_budget(store, *key, old)
            assert await store.reserve_budget(*key, "replacement")
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    expected = "replacement" if case in {"pending", "mismatch"} else old
    assert await store.budget_owner(*key) == expected
    for _ in range(2):
        verifier.snapshots[provider] = _idle_ready_snapshot(2)
        assert await tick() == 1
        assert (await _halt_row(app)).last_auth_status == "authenticated"
        verifier.snapshots[provider] = _cold_snapshot(provider)
        assert await tick() == 0
        assert await store.budget_owner(*key) == expected
        assert await tick() == 0
    assert refunds == ([old] if case == "refund_error" else [])
    assert verifier.prewarm_calls == [(provider, 9)]


async def test_idle_login_replacement_before_demotion_is_not_the_verified_owner(app) -> None:
    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    assert await _tick(app, verifier, registry) == 1
    old = await store.budget_owner(*key)
    assert old
    await store.refund_budget(*key, old)
    assert await store.reserve_budget(*key, "unconfirmed")
    verifier.snapshots[provider] = _cold_snapshot(provider)
    for _ in range(3):
        fresh = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        assert await _tick(app, verifier, fresh) == 0
        assert await store.budget_owner(*key) == "unconfirmed"
    assert (await _halt_row(app)).last_auth_status == "not_checked"
    assert verifier.prewarm_calls == [(provider, 9)]


async def test_idle_login_deferred_release_is_settled_by_one_manager_only(app) -> None:
    # #1298 ②: after a deferred release two managers re-evaluate concurrently.
    # Only the one whose delete returns the record may refund; the other must
    # not release the episode the first manager just started.
    class Unavailable:
        async def execute_command(self, *args):
            raise TimeoutError

        async def aclose(self) -> None:
            raise AssertionError

    class Budget(MemoryIdleLoginBudgetStore):
        offline = False

        def __init__(self) -> None:
            super().__init__()
            self.refunds: list[str] = []

        async def budget_owner(self, provider, account_id, credential_version):
            key = (provider, account_id, credential_version)
            if self.offline:
                return await RedisIdleLoginBudgetStore(Unavailable()).budget_owner(*key)
            return await super().budget_owner(*key)

        async def refund_budget(self, provider, account_id, credential_version, owner):
            self.refunds.append(owner)
            await super().refund_budget(provider, account_id, credential_version, owner)

    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = Budget()

    def fresh() -> ProviderRuntimePrewarmRegistry:
        return ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    assert await _tick(app, verifier, fresh()) == 1
    old = await store.budget_owner(*key)
    assert old
    verifier.snapshots[provider] = _cold_snapshot(provider)
    store.offline = True
    assert await _tick(app, verifier, fresh()) == 0
    assert store.refunds == []
    store.offline = False
    factory = app.state.test_session_factory
    results = await asyncio.gather(
        *(
            provider_runtime_module._resettle_idle_login_claim(factory, store, *key)
            for _ in range(2)
        )
    )
    assert results == [True, True]
    assert store.refunds == [old]
    assert not await store.budget_spent(*key)
    assert await store.reserve_budget(*key, "next-episode")
    assert await provider_runtime_module._resettle_idle_login_claim(factory, store, *key)
    assert await store.budget_owner(*key) == "next-episode"
    assert store.refunds == [old]


async def test_idle_login_verified_record_never_releases_a_replacement(app) -> None:
    # #1298 ②: with a success record, an ordinary demotion still keeps a claim
    # that replaced the verified attempt before the snapshot was read.
    provider = Provider.KORAIL
    key = (provider, await _seed_account(app, auth_status="not_checked"), 9)
    store = MemoryIdleLoginBudgetStore()
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    assert await _tick(app, verifier, registry) == 1
    old = await store.budget_owner(*key)
    assert old
    await store.refund_budget(*key, old)
    assert await store.reserve_budget(*key, "replacement")
    verifier.snapshots[provider] = _cold_snapshot(provider)
    for _ in range(3):
        fresh = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
        assert await _tick(app, verifier, fresh) == 0
    assert await store.budget_owner(*key) == "replacement"
    assert verifier.prewarm_calls == [(provider, 9)]


async def test_automatic_login_claim_during_demotion_survives(app, monkeypatch) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="authenticated", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    key = (provider, IDLE_ACCOUNT_ID, 9)
    assert await store.reserve_budget(*key, "old")
    demote = provider_runtime_module._mark_provider_session_not_checked

    async def race(*args, **kwargs):
        changed = await demote(*args, **kwargs)
        assert changed
        await store.refund_budget(*key, "old")
        assert await store.reserve_budget(*key, "new")
        return changed

    monkeypatch.setattr(provider_runtime_module, "_mark_provider_session_not_checked", race)
    verifier = StubRuntimeVerifier(snapshots={provider: _cold_snapshot(provider)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)
    assert await _tick(app, verifier, registry) == 0
    assert await store.budget_spent(*key)
    assert await _tick(app, verifier, registry) == 0
    assert not verifier.prewarm_calls


async def test_automatic_login_exhaustion_does_not_log_or_poll_as_an_attempt(app, caplog) -> None:
    provider = Provider.KORAIL
    caplog.set_level(logging.INFO, logger="rail_waitlist.provider_account_management.runtime")
    await _seed_watch(app)
    await _seed_account(app, auth_status="auth_required", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    for owner in ("a", "b", "c"):
        assert await store.reserve_automatic(provider, IDLE_ACCOUNT_ID, owner) == 0
        await store.finish_automatic(provider, IDLE_ACCOUNT_ID, owner, refund=False)
    verifier = StubRuntimeVerifier(snapshots={provider: _idle_ready_snapshot(301.0)})
    registry = ProviderRuntimePrewarmRegistry(
        completed=True, korail_session_keepalive_seconds=300, idle_login_budget=store
    )
    for _ in range(3):
        assert await _tick(app, verifier, registry) == 0
    assert not verifier.prewarm_calls and not registry.auth_revision_attempts
    assert caplog.text.count("automatic login deferred") == 1
    assert "session keepalive due" not in caplog.text


async def test_automatic_login_stale_demotion_does_not_release_another_claim(app) -> None:
    provider = Provider.KORAIL
    await _seed_account(app, auth_status="authenticated", account_id=IDLE_ACCOUNT_ID)
    store = MemoryIdleLoginBudgetStore()
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    class RacingVerifier(StubRuntimeVerifier):
        async def session_snapshot(self, provider):
            async with app.state.test_session_factory() as session:
                row = await session.scalar(select(RailProviderAccount))
                assert row is not None
                row.last_auth_status = "not_checked"
                await session.commit()
            assert await store.reserve_budget(provider, IDLE_ACCOUNT_ID, 9, "winner")
            return _cold_snapshot(provider)

    verifier = RacingVerifier()
    assert await _tick(app, verifier, registry) == 0
    assert await store.budget_spent(provider, IDLE_ACCOUNT_ID, 9)
    assert not verifier.prewarm_calls


@pytest.mark.parametrize("remaining", [90.0, 1_500.0])
async def test_recovery_rechecks_unverified_ready_without_waiting_for_watch_or_ttl(
    app, remaining: float
) -> None:
    # Evidence expires at 600s, before a configured 3600s keepalive. A READY
    # actor may still be reusable but it cannot prove a current login.
    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    provider = Provider.KORAIL
    verifier = StubRuntimeVerifier(
        snapshots={
            provider: runtime_snapshot(
                provider,
                credential_generation="9",
                remaining_seconds=remaining,
                last_verified_age_seconds=601.0,
            )
        }
    )
    registry = ProviderRuntimePrewarmRegistry(
        completed=True,
        korail_session_keepalive_seconds=3600,
        idle_login_budget=MemoryIdleLoginBudgetStore(),
    )
    assert await _tick(app, verifier, registry) == 1
    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == [(provider, 9)]
    assert (await _halt_row(app)).last_auth_status == "authenticated"


async def test_idle_login_never_calls_verifier_without_an_acknowledged_claim(app) -> None:
    class UnacknowledgedClaimStore(MemoryIdleLoginBudgetStore):
        async def reserve_budget(self, provider, account_id, credential_version, owner):
            # Simulate Redis accepting SET NX but losing its acknowledgement.
            assert await super().reserve_budget(provider, account_id, credential_version, owner)
            return False

    await _seed_account(app, auth_status="not_checked", account_id=IDLE_ACCOUNT_ID)
    store = UnacknowledgedClaimStore()
    await store.record_demand_observed(Provider.KORAIL, IDLE_ACCOUNT_ID, 9)
    verifier = StubRuntimeVerifier(snapshots={Provider.KORAIL: _cold_snapshot(Provider.KORAIL)})
    registry = ProviderRuntimePrewarmRegistry(completed=True, idle_login_budget=store)

    assert await _tick(app, verifier, registry) == 0
    assert verifier.prewarm_calls == []
    assert registry.prewarm_in_flight == set()
    assert await store.budget_spent(Provider.KORAIL, IDLE_ACCOUNT_ID, 9) is True
