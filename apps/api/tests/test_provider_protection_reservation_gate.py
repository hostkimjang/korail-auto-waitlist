"""보호 정지(protection halt) 중 서버 측 예약 게이트 계약 테스트.

웹측 fail-closed(t_630068c3)는 브라우저만 막는다. 이 파일은 서버 계약 고정용:
1) 보호 정지 중 예약(워치) 생성은 409 provider_protection_halted로 거부,
2) 보호 페어가 회전/해제되면 같은 요청이 통과한다(상태 전이: 정지→거부, 해제→재개).
근거: protection_halt_* 열은 keepalive 보호 판정이 CAS로 영속화하는 유일한 프로세스
공용 상태이며, 검증 로그인(또는 최신 auth revision)이 이를 회전시켜 게이트를 연다.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from rail_waitlist.domain import Provider, SeatClass, SeatObservationStatus
from rail_waitlist.models import RailProviderAccount
from rail_waitlist.provider_account_management.application import (
    record_provider_protection_halt,
    update_provider_auth_status,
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
                credential_version=1,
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
                "운영사 보호 대기 중이라 새 예약을 시작할 수 없습니다. 잠시 후 다시 시도해 주세요."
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
