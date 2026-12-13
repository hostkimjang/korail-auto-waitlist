from __future__ import annotations

import secrets
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from rail_waitlist.config import get_settings


def test_web_settings_are_opt_in_and_downgrade_requires_explicit_reset(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    database = tmp_path / "admin.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    try:
        assert ScriptDirectory.from_config(config).get_current_head() == "0046_admin_sso_settings"
        command.upgrade(config, "0045_admin_oidc")
        with sqlite3.connect(database) as db:
            db.execute(
                "INSERT INTO admin_accounts(id,singleton_slot,username,created_at,"
                "password_changed_at,preferences_updated_at,timetable_refresh_interval_seconds,"
                "observation_interval_seconds) VALUES ('a',1,'admin',CURRENT_TIMESTAMP,"
                "CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,5,45)"
            )
        command.upgrade(config, "head")
        with sqlite3.connect(database) as db:
            assert db.execute("SELECT sso_settings_ciphertext FROM admin_accounts").fetchone() == (
                None,
            )
            db.execute(
                "UPDATE admin_accounts SET sso_settings_ciphertext=?", (secrets.token_hex(),)
            )
        with pytest.raises(RuntimeError, match="Reset web SSO settings"):
            command.downgrade(config, "0045_admin_oidc")
        with sqlite3.connect(database) as db:
            db.execute("UPDATE admin_accounts SET sso_settings_ciphertext=NULL")
        command.downgrade(config, "0045_admin_oidc")
        with sqlite3.connect(database) as db:
            assert db.execute(
                "SELECT username,observation_interval_seconds FROM admin_accounts"
            ).fetchall() == [("admin", 45)]
    finally:
        get_settings.cache_clear()
