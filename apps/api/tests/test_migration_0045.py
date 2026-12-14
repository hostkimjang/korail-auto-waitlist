from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from rail_waitlist.config import get_settings


def test_oidc_upgrade_and_downgrade_keep_singleton_and_isolate_sessions(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    database = tmp_path / "admin.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    try:
        command.upgrade(config, "0044_webpush_consecutive_cleanup")
        with sqlite3.connect(database) as db:
            db.execute(
                "INSERT INTO admin_sessions (id,token_hash,csrf_hash,expires_at,created_at,"
                "last_seen_at) "
                "VALUES ('a','x','y',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
            )
        command.upgrade(config, "0045_admin_oidc")
        with sqlite3.connect(database) as db:
            assert db.execute("SELECT auth_binding FROM admin_sessions").fetchone() == ("local",)
            db.execute("UPDATE admin_sessions SET auth_binding='oidc-test'")
            db.execute(
                "INSERT INTO admin_accounts(id,singleton_slot,username,created_at,"
                "password_changed_at,"
                "preferences_updated_at,timetable_refresh_interval_seconds,"
                "observation_interval_seconds)"
                " VALUES ('a',1,'oidc-admin',CURRENT_TIMESTAMP,"
                "CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,5,45)"
            )
        command.downgrade(config, "0044_webpush_consecutive_cleanup")
        with sqlite3.connect(database) as db:
            assert db.execute("SELECT count(*) FROM admin_sessions").fetchone() == (0,)
            assert db.execute(
                "SELECT password_hash,observation_interval_seconds FROM admin_accounts"
            ).fetchone() == ("!", 45)
    finally:
        get_settings.cache_clear()
