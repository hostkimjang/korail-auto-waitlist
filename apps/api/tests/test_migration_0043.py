from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from rail_waitlist.config import get_settings

API_ROOT = Path(__file__).resolve().parents[1]


def _columns(database_path: Path) -> set[str]:
    with sqlite3.connect(database_path) as connection:
        return {row[1] for row in connection.execute("PRAGMA table_info(rail_provider_accounts)")}


def _constraint_error(connection: sqlite3.Connection, sql: str) -> str:
    try:
        connection.execute(sql)
    except (sqlite3.IntegrityError, sqlite3.OperationalError) as error:
        return str(error)
    connection.rollback()
    return ""


def test_migration_0043_adds_the_durable_pending_fence(tmp_path: Path, monkeypatch) -> None:
    """The fence columns exist only from 0043 and enforce the same null-pair rule."""

    database_path = tmp_path / "migration-0043.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_current_head() == "0044_webpush_consecutive_cleanup"
    assert scripts.get_revision("0043_protection_halt_fence").down_revision == (  # type: ignore[union-attr]
        "0042_protection_halt"
    )

    fence_columns = {
        "protection_halt_pending_credential_version",
        "protection_halt_pending_revision_micros",
    }
    command.upgrade(config, "0042_protection_halt")
    assert not fence_columns & _columns(database_path)

    command.upgrade(config, "0043_protection_halt_fence")
    columns = _columns(database_path)
    assert fence_columns <= columns

    with sqlite3.connect(database_path) as connection:
        error = _constraint_error(
            connection,
            "INSERT INTO rail_provider_accounts (id, provider, credentials_ciphertext, "
            "protection_halt_pending_credential_version) "
            "VALUES ('fence-1', 'KORAIL', 'x', 7)",
        )
        assert "protection_halt_pending_pair" in error
        connection.execute(
            "INSERT INTO rail_provider_accounts (id, provider, credentials_ciphertext, "
            "protection_halt_pending_credential_version, protection_halt_pending_revision_micros) "
            "VALUES ('fence-2', 'KORAIL', 'x', 7, 1700000000000000)"
        )
        connection.rollback()

    command.downgrade(config, "0042_protection_halt")
    assert not fence_columns & _columns(database_path)
    with sqlite3.connect(database_path) as connection:
        error = _constraint_error(
            connection,
            "INSERT INTO rail_provider_accounts (id, provider, credentials_ciphertext, "
            "protection_halt_pending_credential_version) VALUES ('fence-3', 'KORAIL', 'x', 7)",
        )
        assert "no such column" in error or "has no column" in error


@pytest.mark.parametrize("column", ["protection_halt_pending_credential_version"])
def test_fence_columns_are_nullable_so_no_fence_is_the_normal_case(
    tmp_path: Path, monkeypatch, column: str
) -> None:
    """A not-halted account keeps both fence columns NULL without violating anything."""

    database_path = tmp_path / "migration-0043-null.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    command.upgrade(config, "head")
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "INSERT INTO rail_provider_accounts (id, provider, credentials_ciphertext) "
            "VALUES ('plain-1', 'KORAIL', 'x')"
        )
        row = connection.execute(
            f"SELECT {column} FROM rail_provider_accounts WHERE id = 'plain-1'"
        ).fetchone()
        assert row == (None,)


def test_migration_0043_round_trip_preserves_existing_halt_rows(
    tmp_path: Path, monkeypatch
) -> None:
    """업/다운그레이드 왕복에서 0042 시점의 halt 쌍과 계정 행이 그대로 살아남는다.

    SQLite batch recreate(체크 제약)가 운영 DB 재현 fixture에서 기존 데이터를
    무손실로 보존하는지, downgrade가 울음표 컬럼만 제거하고 행은 유지하는지 고정한다.
    """

    database_path = tmp_path / "migration-0043-roundtrip.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    command.upgrade(config, "0042_protection_halt")
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "INSERT INTO rail_provider_accounts (id, provider, credentials_ciphertext, "
            "credential_version, last_auth_status, protection_halt_credential_version, "
            "protection_halt_revision_micros) "
            "VALUES ('halted-1', 'KORAIL', 'x', 4, 'provider_blocked', 4, 1700000000000000)"
        )
        connection.commit()

    command.upgrade(config, "0043_protection_halt_fence")
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT credential_version, last_auth_status, protection_halt_credential_version, "
            "protection_halt_revision_micros, protection_halt_pending_credential_version, "
            "protection_halt_pending_revision_micros "
            "FROM rail_provider_accounts WHERE id = 'halted-1'"
        ).fetchone()
        assert row == (4, "provider_blocked", 4, 1700000000000000, None, None)

    command.downgrade(config, "0042_protection_halt")
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT credential_version, last_auth_status, protection_halt_credential_version, "
            "protection_halt_revision_micros FROM rail_provider_accounts WHERE id = 'halted-1'"
        ).fetchone()
        assert row == (4, "provider_blocked", 4, 1700000000000000)
