"""보호 정지(protection halt) 중 서버 측 예약 게이트 계약 테스트.

웹측 fail-closed(t_630068c3)는 브라우저만 막는다. 이 파일은 서버 계약 고정용:
1) 보호 정지 중 예약(워치) 생성은 409 provider_protection_halted로 거부,
2) 보호 페어가 회전/해제되면 같은 요청이 통과한다(상태 전이: 정지→거부, 해제→재개).
근거: keepalive가 CAS로 기록하는 protection_halt_* 열은 프로세스 공용 상태다.
REPORT #270 관점 1: 판정 직후 첫 커밋으로 pending fence가 선행 영속화되므로,
정지 페어 커밋이 실패·지연되는 동안 판정을 본 적 없는 프로세스(독립 세션 리더)도
DB만 보고 생성·claim을 닫는다. 판정 API의 메모리 폴백은 fence 커밋 이전 창만 덮는다.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from rail_waitlist.domain import (
    Provider,
    ReservationPolicy,
    SeatClass,
    SeatObservationStatus,
    WatchStatus,
)
from rail_waitlist.models import RailProviderAccount, Watch
from rail_waitlist.provider_account_management import runtime
from rail_waitlist.provider_account_management.application import (
    clear_provider_protection_halt,
    mark_provider_protection_halt_pending,
    record_provider_protection_halt,
    update_provider_auth_status,
)
from rail_waitlist.provider_account_management.idle_login_budget import MemoryIdleLoginBudgetStore
from rail_waitlist.provider_account_management.login_verification import (
    ProviderLoginVerification,
    ProviderLoginVerificationOutcome,
    ProviderLoginVerifier,
)
from rail_waitlist.provider_account_management.models import auth_revision_micros
from rail_waitlist.provider_account_management.protection_gate import (
    provider_protection_halted,
)
from rail_waitlist.security import secret_box
from rail_waitlist.timetable_management.models import TimetableSeatEvidence

DEPARTURE = datetime(2030, 8, 1, 8, 30, tzinfo=ZoneInfo("Asia/Seoul"))


def _factory(db_engine) -> async_sessionmaker:
    return async_sessionmaker(db_engine, expire_on_commit=False)


async def _seed_account(
    db_engine,
    *,
    provider: Provider = Provider.KORAIL,
    credential_version: int = 1,
) -> async_sessionmaker:
    factory = _factory(db_engine)
    async with factory() as session:
        session.add(
            RailProviderAccount(
                provider=provider,
                credentials_ciphertext=secret_box.encrypt_dict(
                    {
                        "login_method": "membership_number",
                        "login_id": "test-account",
                        "password": "test-password",
                    }
                ),
                enabled=True,
                credential_version=credential_version,
                last_auth_status="authenticated",
                last_authenticated_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return factory


async def _halt_current_revision(db_engine, provider: Provider = Provider.KORAIL) -> None:
    """keepalive 보호 판정이 영속화하는 것과 동일한 CAS 경로로 정지를 기록한다."""
    factory = _factory(db_engine)
    async with factory() as session:
        account = await session.scalar(
            select(RailProviderAccount).where(RailProviderAccount.provider == provider)
        )
        assert account is not None
        revision_micros = auth_revision_micros(account.updated_at)
        recorded = await record_provider_protection_halt(
            session,
            provider,
            expected_credential_version=account.credential_version,
            expected_revision_micros=revision_micros,
        )
        assert recorded is True


async def _seed_evidence(db_engine) -> str:
    factory = _factory(db_engine)
    async with factory() as session:
        now = datetime.now(UTC).replace(microsecond=0)
        evidence = TimetableSeatEvidence(
            evidence_hash="c" * 64,
            provider=Provider.KORAIL,
            origin_node_id="0010",
            destination_node_id="0001",
            canonical_train_number="26",
            train_type=None,
            departure_at=DEPARTURE.astimezone(UTC),
            passenger_count=1,
            seat_class=SeatClass.STANDARD,
            status=SeatObservationStatus.SOLD_OUT,
            provenance_kind="official_provider",
            source="authorized-provider",
            observed_at=now,
            registration_allowed=True,
            created_at=now,
            registration_valid_until=now + timedelta(minutes=5),
        )
        session.add(evidence)
        await session.commit()
        return evidence.id


def _watch_payload(evidence_id: str) -> dict[str, object]:
    return {
        "provider": "korail",
        "origin": "대전",
        "origin_node_id": "0010",
        "destination": "서울",
        "destination_node_id": "0001",
        "travel_date": DEPARTURE.date().isoformat(),
        "time_from": "08:00:00",
        "time_to": "09:00:00",
        "seat_class": "standard",
        "passenger_count": 1,
        "train_numbers": ["26"],
        "mode": "official",
        "candidates": [
            {
                "train_number": "26",
                "departure_at": DEPARTURE.isoformat(),
                "arrival_at": (DEPARTURE + timedelta(hours=1)).isoformat(),
                "seat_class": "standard",
                "priority": 1,
                "registration_evidence_id": evidence_id,
            }
        ],
    }


async def test_gate_reads_active_halt_only_for_the_halted_revision(db_engine) -> None:
    await _seed_account(db_engine)
    factory = _factory(db_engine)
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL) is False

    await _halt_current_revision(db_engine)
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL) is True

    # 검증 로그인은 상태를 갱신하며 페어를 명시적으로 제거한다 → 게이트 해제.
    async with factory() as session:
        await update_provider_auth_status(session, Provider.KORAIL, "authenticated")
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL) is False


async def test_gate_expires_when_a_newer_auth_revision_supersedes_the_halt(
    db_engine,
) -> None:
    await _seed_account(db_engine)
    await _halt_current_revision(db_engine)
    factory = _factory(db_engine)
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        # 새로운 auth 증거가 row revision을 회전시키면 정지는 저절로 만료된다.
        account.updated_at = datetime.now(UTC) + timedelta(seconds=1)
        await session.commit()
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL) is False


async def test_gate_is_false_without_provider_account_row(db_engine) -> None:
    factory = _factory(db_engine)
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL) is False
        assert await provider_protection_halted(session, Provider.SRT) is False


async def test_watch_creation_is_rejected_while_provider_is_protection_halted(
    client, db_engine
) -> None:
    await _seed_account(db_engine)
    await _halt_current_revision(db_engine)

    # 정지 게이트는 근거 검증보다 먼저 실패한다(존재하지 않는 근거 id를 써도 409 코드 유지).
    created = await client.post("/api/v1/watches", json=_watch_payload("any-evidence"))
    assert created.status_code == 409, created.text
    assert created.json() == {
        "detail": {
            "code": "provider_protection_conflict",
            "reason": "protection_halted",
            "provider": "korail",
            "message": (
                "운영사 보호 대기 중이라 새 예약을 시작할 수 없습니다. "
                "확인이 필요한 대기가 남아 있을 때만 자동으로 다시 확인합니다. "
                "남은 대기가 없다면 운영사 제한이 풀린 뒤 "
                "설정에서 철도 계정 로그인을 확인해 주세요."
            ),
        }
    }


async def test_watch_creation_resumes_after_the_protection_halt_is_cleared(
    client, db_engine
) -> None:
    await _seed_account(db_engine)
    await _halt_current_revision(db_engine)
    evidence_id = await _seed_evidence(db_engine)

    halted = await client.post("/api/v1/watches", json=_watch_payload(evidence_id))
    assert halted.status_code == 409
    assert halted.json()["detail"]["code"] == "provider_protection_conflict"

    factory = _factory(db_engine)
    async with factory() as session:
        await update_provider_auth_status(session, Provider.KORAIL, "authenticated")

    resumed = await client.post("/api/v1/watches", json=_watch_payload(evidence_id))
    assert resumed.status_code == 201, resumed.text
    assert resumed.json()["status"] == "draft"


async def test_watch_creation_for_mock_provider_never_touches_the_gate(client, db_engine) -> None:
    await _seed_account(db_engine, provider=Provider.KORAIL)
    await _halt_current_revision(db_engine)

    created = await client.post(
        "/api/v1/watches",
        json={
            "provider": "mock",
            "origin": "서울",
            "origin_node_id": "N-SEOUL",
            "destination": "부산",
            "destination_node_id": "N-BUSAN",
            "travel_date": DEPARTURE.date().isoformat(),
            "time_from": "08:00:00",
            "time_to": "18:00:00",
            "seat_class": "standard",
            "passenger_count": 1,
            "mode": "official",
            "train_numbers": ["MOCK-001"],
            "candidates": [
                {
                    "train_number": "MOCK-001",
                    "departure_at": DEPARTURE.isoformat(),
                    "arrival_at": (DEPARTURE + timedelta(hours=2)).isoformat(),
                    "seat_class": "standard",
                    "priority": 1,
                }
            ],
        },
    )
    assert created.status_code == 201, created.text


async def _seed_eligible_watch(factory) -> str:
    async with factory() as session:
        watch = Watch(
            provider=Provider.KORAIL,
            origin="대전",
            destination="서울",
            travel_date=DEPARTURE.date(),
            time_from=time(8),
            time_to=time(9),
            status=WatchStatus.WATCHING,
            reservation_policy=ReservationPolicy.RESERVE_ONCE_BEFORE_PAYMENT,
            dedupe_key="eligible-protection-watch",
        )
        session.add(watch)
        await session.commit()
        return watch.id


def _blocked_verifier() -> Mock:
    verifier = Mock(spec=ProviderLoginVerifier)
    verifier.session_snapshot.return_value = None
    verifier.prewarm.return_value = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.PROVIDER_BLOCKED
    )
    return verifier


def _fail_next_halt_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail_commit(session, provider, **kwargs):
        # Run the real CAS and raise at commit; session exit rolls back the UPDATE.
        with monkeypatch.context() as patch:
            patch.setattr(session, "commit", AsyncMock(side_effect=RuntimeError("commit failed")))
            return await record_provider_protection_halt(session, provider, **kwargs)

    monkeypatch.setattr(runtime, "record_provider_protection_halt", fail_commit)


async def test_create_is_rejected_after_only_the_halt_commit_fails(
    client, app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = await _seed_account(db_engine)
    watch_id = await _seed_eligible_watch(factory)
    verifier = _blocked_verifier()
    registry = app.state.provider_runtime_prewarm_registry
    registry.idle_login_budget = MemoryIdleLoginBudgetStore()
    with monkeypatch.context() as patch:
        _fail_next_halt_commit(patch)
        assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 1

    # Independent, DB-only reader: the pair commit was rolled back, but the durable
    # pending fence committed first, so even a process that never saw the verdict
    # (no in-memory pending entry) reads this revision as halted (REPORT #270 item 1).
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL, pending_halts={}) is True
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None and account.last_auth_status == "not_checked"
        assert account.protection_halt_credential_version is None
        assert account.protection_halt_pending_credential_version == 1
        assert account.protection_halt_pending_revision_micros == auth_revision_micros(
            account.updated_at
        )
    payload = _watch_payload(await _seed_evidence(db_engine))
    response = await client.post("/api/v1/watches", json=payload)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["reason"] == "protection_halted"

    # Persistence retry does not require another provider call or remaining demand.
    async with factory() as session:
        watch = await session.get(Watch, watch_id)
        assert watch is not None
        watch.status = WatchStatus.EXPIRED
        await session.commit()
    assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 0
    assert verifier.prewarm.await_count == 1
    assert not registry.protection_halt_pending
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL, pending_halts={})
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        # The settled pair replaced the fence atomically in the same statement.
        assert account.protection_halt_credential_version == 1
        assert account.protection_halt_pending_credential_version is None


async def test_pending_halt_retry_cas_preserves_generation_rotated_after_tick_read(
    client, app, db_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = await _seed_account(db_engine)
    await _seed_eligible_watch(factory)
    verifier = _blocked_verifier()
    registry = app.state.provider_runtime_prewarm_registry
    registry.idle_login_budget = MemoryIdleLoginBudgetStore()
    with monkeypatch.context() as patch:
        _fail_next_halt_commit(patch)
        assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 1
    pending = registry.protection_halt_pending[Provider.KORAIL]
    # The durable fence is what a second process sees during this window.
    async with factory() as reader:
        assert await provider_protection_halted(reader, Provider.KORAIL, pending_halts={})

    async def rotate_then_record(session, provider, **kwargs):
        assert kwargs["expected_credential_version"] == pending[1]
        assert kwargs["expected_revision_micros"] == pending[2]
        async with factory() as other:
            account = await other.scalar(select(RailProviderAccount))
            assert account is not None
            account.credential_version += 1
            account.updated_at = datetime.now(UTC)
            account.last_auth_status = "authenticated"
            await other.commit()
        assert not await record_provider_protection_halt(session, provider, **kwargs)
        # A pending verdict from the old generation must not block the new one,
        # even before the retry returns and clears the in-memory entry. The durable
        # fence expired with the rotation, exactly like the pair would have.
        async with factory() as reader:
            assert not await provider_protection_halted(
                reader, Provider.KORAIL, pending_halts=registry.protection_halt_pending
            )
        return False

    monkeypatch.setattr(runtime, "record_provider_protection_halt", rotate_then_record)
    assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 0
    assert verifier.prewarm.await_count == 1
    assert not registry.protection_halt_pending
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None and account.credential_version == pending[1] + 1
        assert account.last_auth_status == "authenticated"
        assert account.protection_halt_credential_version is None
        # The retired fence may physically remain but binds to the old revision,
        # so it fences nothing on the new generation (no cleanup rewrite needed).
        assert account.protection_halt_pending_credential_version == pending[1]
    evidence_id = await _seed_evidence(db_engine)
    response = await client.post("/api/v1/watches", json=_watch_payload(evidence_id))
    assert response.status_code == 201, response.text


async def test_fence_only_crash_state_releases_only_through_auth_writes(db_engine) -> None:
    """울음표만 남은 크래시 창이 영구 차단으로 굳지 않는 해제 조건을 고정한다.

    판정 프로세스가 울음표 커밋 후 쌍 커밋 전에 죽으면(메모리 pending 소실)
    DB에는 울음표만 남는다: (1) 쌍 기준 `clear_provider_protection_halt`는 매칭되지
    않아 no-op이고, (2) authenticated 쓰기(prewarm AUTHENTICATED 판정·설정 화면
    검증 로그인)는 울음표 지움을 제거하고 revision을 회전시키며, (3) 어떤 auth
    회전도 울음표를 자연 만료시킨다. 방치와 회전을 모두 지나 게이트가 다시 열린다.
    """

    factory = await _seed_account(db_engine)
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        revision = account.credential_version
        micros = auth_revision_micros(account.updated_at)
        assert (
            await mark_provider_protection_halt_pending(
                session,
                Provider.KORAIL,
                expected_credential_version=revision,
                expected_revision_micros=micros,
            )
            is True
        )
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL, pending_halts={})

    # (1) 쌍 전용 명시 해제는 울음표만 있는 행에서 매칭 실패 → 울음표 유지(fail-closed).
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        cleared = await clear_provider_protection_halt(
            session,
            Provider.KORAIL,
            expected_credential_version=revision,
            expected_revision_micros=micros,
            expected_updated_at=account.updated_at,
        )
        assert cleared is False
    async with factory() as session:
        assert await provider_protection_halted(session, Provider.KORAIL, pending_halts={})

    # (2) 검증 로그인(authenticated 쓰기)이 울음표 지움을 제거하고 게이트를 연다.
    async with factory() as session:
        await update_provider_auth_status(session, Provider.KORAIL, "authenticated")
    async with factory() as session:
        assert not await provider_protection_halted(session, Provider.KORAIL, pending_halts={})
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        assert account.protection_halt_pending_credential_version is None
        assert account.protection_halt_credential_version is None

    # (3) 다른 세대의 울음표는 회전만으로 저절로 만료된다(청소 쓰기 불요).
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        micros = auth_revision_micros(account.updated_at)
        assert (
            await mark_provider_protection_halt_pending(
                session,
                Provider.KORAIL,
                expected_credential_version=account.credential_version,
                expected_revision_micros=micros,
            )
            is True
        )
    async with factory() as session:
        account = await session.scalar(select(RailProviderAccount))
        assert account is not None
        account.updated_at = datetime.now(UTC) + timedelta(seconds=1)
        await session.commit()
    async with factory() as session:
        assert not await provider_protection_halted(session, Provider.KORAIL, pending_halts={})


@pytest.mark.parametrize("cancel", [True, False], ids=["cancelled", "expired"])
async def test_last_eligible_watch_loss_requires_explicit_verification_to_reopen(
    client, app, db_engine, cancel: bool
) -> None:
    factory = await _seed_account(db_engine)
    watch_id = await _seed_eligible_watch(factory)
    verifier = _blocked_verifier()
    registry = app.state.provider_runtime_prewarm_registry
    registry.idle_login_budget = MemoryIdleLoginBudgetStore()
    assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 1

    if cancel:
        response = await client.post(f"/api/v1/watches/{watch_id}/cancel")
        assert response.status_code == 200, response.text
    else:
        async with factory() as session:
            watch = await session.get(Watch, watch_id)
            assert watch is not None
            watch.status = WatchStatus.EXPIRED
            await session.commit()
    registry.prewarm_retry_state[Provider.KORAIL] = (1, 1, 0.0)
    payload = _watch_payload(await _seed_evidence(db_engine))
    rejected = await client.post("/api/v1/watches", json=payload)
    assert rejected.status_code == 409
    assert "남은 대기가 없다면" in rejected.json()["detail"]["message"]
    assert await runtime.recover_provider_sessions_once(factory, verifier, registry) == 0
    assert verifier.prewarm.await_count == 1

    # The existing explicit verify-and-save route must succeed before create can reopen.
    app.state.provider_login_verifier = verifier
    account_data = {
        "login_method": "membership_number",
        "login_id": "1234567890",
        "password": "test-password",
    }
    account_url = "/api/v1/provider-accounts/korail"
    verifier.verify.return_value = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.PROVIDER_BLOCKED
    )
    assert (await client.put(account_url, json=account_data)).status_code == 503
    assert (await client.post("/api/v1/watches", json=payload)).status_code == 409
    verifier.verify.return_value = ProviderLoginVerification(
        ProviderLoginVerificationOutcome.AUTHENTICATED
    )
    verified = await client.put(account_url, json=account_data)
    assert verified.status_code == 200, verified.text
    created = await client.post("/api/v1/watches", json=payload)
    assert created.status_code == 201, created.text
    assert verifier.prewarm.await_count == 1
