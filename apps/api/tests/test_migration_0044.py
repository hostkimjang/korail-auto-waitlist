from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from rail_waitlist.config import get_settings

API_ROOT = Path(__file__).resolve().parents[1]

NEW_COLUMNS = {"consecutive_failures", "disabled_reason"}

_LEGACY_CHANNEL_INSERT = (
    "INSERT INTO notification_channels (id, kind, name, config_ciphertext, enabled, "
    "created_at, updated_at) "
    "VALUES ('legacy-1', 'web_push', 'legacy', 'x', 1, "
    "'2026-11-01 00:00:00+00:00', '2026-11-01 00:00:00+00:00')"
)


def _channel_columns(database_path: Path) -> dict[str, tuple[str, bool, object]]:
    with sqlite3.connect(database_path) as connection:
        # PRAGMA table_info: cid, name, type, notnull, dflt_value, pk — 서버 기본값은 4번 열이다.
        return {
            row[1]: (row[2], bool(row[3]), row[4])
            for row in connection.execute("PRAGMA table_info(notification_channels)").fetchall()
        }


def _config(database_path: Path, monkeypatch) -> Config:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    return config


def test_migration_0044_chain_is_exact(tmp_path: Path, monkeypatch) -> None:
    """0044는 0043 바로 위에 붙는 단일 헤드다."""

    config = _config(tmp_path / "migration-0044-chain.db", monkeypatch)
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_current_head() == "0044_webpush_consecutive_cleanup"
    revision = scripts.get_revision("0044_webpush_consecutive_cleanup")
    assert revision is not None
    assert revision.down_revision == "0043_protection_halt_fence"


def test_migration_0044_adds_failure_columns_with_app_owned_defaults(
    tmp_path: Path, monkeypatch
) -> None:
    """컬럼은 0044부터 생기고, 기존 행은 0/NULL로 채워지며 서버 기본값은 남지 않는다."""

    database_path = tmp_path / "migration-0044.db"
    config = _config(database_path, monkeypatch)

    command.upgrade(config, "0043_protection_halt_fence")
    assert not NEW_COLUMNS & set(_channel_columns(database_path))
    with sqlite3.connect(database_path) as connection:
        connection.execute(_LEGACY_CHANNEL_INSERT)
        connection.commit()

    command.upgrade(config, "head")
    columns = _channel_columns(database_path)
    assert columns["consecutive_failures"] == ("INTEGER", True, None)
    assert columns["disabled_reason"] == ("VARCHAR(80)", False, None)
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT consecutive_failures, disabled_reason "
            "FROM notification_channels WHERE id = 'legacy-1'"
        ).fetchone()
        assert row == (0, None)

    command.downgrade(config, "0043_protection_halt_fence")
    assert not NEW_COLUMNS & set(_channel_columns(database_path))
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT id, name, enabled FROM notification_channels WHERE id = 'legacy-1'"
        ).fetchone()
        assert row == ("legacy-1", "legacy", 1)


def test_migration_0044_round_trip_preserves_existing_channel_rows(
    tmp_path: Path, monkeypatch
) -> None:
    """업/다운그레이드 왕복에서 기존 채널 행과 값이 무손실로 보존된다."""

    database_path = tmp_path / "migration-0044-roundtrip.db"
    config = _config(database_path, monkeypatch)

    command.upgrade(config, "0043_protection_halt_fence")
    with sqlite3.connect(database_path) as connection:
        connection.execute(_LEGACY_CHANNEL_INSERT)
        connection.execute(
            "INSERT INTO notification_channels (id, kind, name, config_ciphertext, enabled, "
            "created_at, updated_at) "
            "VALUES ('legacy-2', 'telegram', 'legacy bot', 'y', 0, "
            "'2026-11-02 00:00:00+00:00', '2026-11-02 00:00:00+00:00')"
        )
        connection.commit()

    command.upgrade(config, "head")
    command.downgrade(config, "0043_protection_halt_fence")
    command.upgrade(config, "head")
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT id, kind, name, enabled, consecutive_failures, disabled_reason "
            "FROM notification_channels ORDER BY id"
        ).fetchall()
        assert rows == [
            ("legacy-1", "web_push", "legacy", 1, 0, None),
            ("legacy-2", "telegram", "legacy bot", 0, 0, None),
        ]

    get_settings.cache_clear()
