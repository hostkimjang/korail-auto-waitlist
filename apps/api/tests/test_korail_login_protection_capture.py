"""Contract tests for protection-path screenshot evidence (2026-11-30)."""

from __future__ import annotations

import base64
import os
import stat
from datetime import datetime
from pathlib import Path

import pytest

from rail_waitlist.korail_sidecar.pydoll import login_protection_capture as capture_module


class FakeTab:
    def __init__(self, *, fail: bool = False, masked: tuple[bool, ...] = (True, True)) -> None:
        self.fail = fail
        self.masked = iter(masked)
        self.calls: list[str] = []

    async def evaluate(self, script: str) -> object:
        self.calls.append("mask" if "createElement" in script else "verify")
        return {"result": {"result": {"value": next(self.masked)}}}

    async def execute_command(self, command: dict[str, object]) -> object:
        assert command == {
            "method": "Page.captureScreenshot",
            "params": {"format": "png", "captureBeyondViewport": False},
        }
        self.calls.append("capture")
        if self.fail:
            raise RuntimeError("fixture-private-capture-error")
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode("ascii")
        return {"result": {"data": png}}


def _log_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    directory = tmp_path / "logs" / "korail-browser-adapter"
    directory.mkdir(parents=True)
    (directory / "current.log").write_text("", encoding="utf-8")
    monkeypatch.setenv("APP_LOG_FILE", str(directory / "current.log"))
    return directory


def test_screenshot_filename_uses_the_kst_service_clock() -> None:
    moment = datetime.fromisoformat("2026-11-30T01:02:33.083909+00:00")
    name = capture_module.screenshot_filename(moment)
    assert name == "login-protection-20261130-100233-083909.png"


@pytest.mark.asyncio
async def test_capture_saves_named_file_with_private_mode_and_logs_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    directory = _log_directory(monkeypatch, tmp_path)
    caplog.set_level("INFO")
    tab = FakeTab()

    path = await capture_module.capture_login_protection_screenshot(
        evaluate=tab.evaluate,
        execute_command=tab.execute_command,
        now=lambda: datetime.fromisoformat("2026-11-30T01:02:33.083909+00:00"),
        keep=20,
    )

    assert path == str(directory / "login-protection-20261130-100233-083909.png")
    target = Path(path)
    assert target.read_bytes() == b"\x89PNG\r\n\x1a\nfixture"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert tab.calls == ["mask", "capture", "verify"]
    assert f"outcome=saved path={path}" in caplog.text


@pytest.mark.asyncio
async def test_capture_without_log_bind_is_disabled_and_silent(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("APP_LOG_FILE", raising=False)
    caplog.set_level("INFO")
    tab = FakeTab()

    path = await capture_module.capture_login_protection_screenshot(
        evaluate=tab.evaluate, execute_command=tab.execute_command
    )

    assert path is None
    assert tab.calls == []
    assert "outcome=disabled" in caplog.text


@pytest.mark.asyncio
async def test_capture_failure_never_escapes_and_leaves_no_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    directory = _log_directory(monkeypatch, tmp_path)
    caplog.set_level("INFO")
    tab = FakeTab(fail=True)

    path = await capture_module.capture_login_protection_screenshot(
        evaluate=tab.evaluate,
        execute_command=tab.execute_command,
        now=lambda: datetime.fromisoformat("2026-11-30T01:02:33.083909+00:00"),
    )

    assert path is None
    assert list(directory.glob("login-protection-*.png")) == []
    assert "outcome=failed" in caplog.text
    assert "fixture-private-capture-error" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("masked", [(False,), (True, False)])
async def test_capture_never_persists_pixels_without_verified_mask(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, masked: tuple[bool, ...]
) -> None:
    directory = _log_directory(monkeypatch, tmp_path)
    tab = FakeTab(masked=masked)
    assert (
        await capture_module.capture_login_protection_screenshot(
            evaluate=tab.evaluate, execute_command=tab.execute_command
        )
        is None
    )
    assert list(directory.glob("*.png")) == []
    assert tab.calls == (["mask"] if len(masked) == 1 else ["mask", "capture", "verify"])


@pytest.mark.asyncio
async def test_capture_prunes_old_screenshots_beyond_the_retention_count(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    directory = _log_directory(monkeypatch, tmp_path)
    stale = [
        directory / "login-protection-20261129-010101-000001.png",
        directory / "login-protection-20261129-020202-000002.png",
    ]
    for path in stale:
        path.write_bytes(b"old")
    monkeypatch.delenv("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", raising=False)
    tab = FakeTab()

    path = await capture_module.capture_login_protection_screenshot(
        evaluate=tab.evaluate,
        execute_command=tab.execute_command,
        now=lambda: datetime.fromisoformat("2026-11-30T01:02:33.083909+00:00"),
        keep=2,
    )

    assert path is not None
    remaining = sorted(item.name for item in directory.glob("login-protection-*.png"))
    assert remaining == [
        "login-protection-20261129-020202-000002.png",
        "login-protection-20261130-100233-083909.png",
    ]
    assert not stale[0].exists()


def test_retention_limit_environment_falls_back_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", raising=False)
    assert capture_module.screenshot_retention_limit() == capture_module.DEFAULT_RETENTION
    monkeypatch.setenv("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", "not-a-number")
    assert capture_module.screenshot_retention_limit() == capture_module.DEFAULT_RETENTION
    monkeypatch.setenv("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", "5000")
    assert capture_module.screenshot_retention_limit() == capture_module.MAX_RETENTION
    monkeypatch.setenv("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", "0")
    assert capture_module.screenshot_retention_limit() == 1


def test_disabled_directory_when_bound_log_parent_is_unwritable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    missing = tmp_path / "absent" / "current.log"
    monkeypatch.setenv("APP_LOG_FILE", str(missing))
    assert capture_module.protection_screenshot_directory() is None
    monkeypatch.setenv("APP_LOG_FILE", "   ")
    assert capture_module.protection_screenshot_directory() is None
    assert os.name in ("posix", "nt")
