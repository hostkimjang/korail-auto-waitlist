"""Round-2 evidence screenshots (card t_6af54778): gate, budget, private write,
fail-open markers, retention. Vision reading happens offline on the saved files;
these tests pin the capture contract that makes the files trustworthy."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from rail_waitlist.korail_sidecar.pydoll import login_screenshot_observability as obs

FIXTURE_PNG = b"\x89PNG\r\n\x1a\nfixture-pixels"
NAME_RE = re.compile(r"login-observation-(pre_input|post_click|give_up)-\d{8}-\d{6}-\d{6}\.png")


def png_response(payload: bytes = FIXTURE_PNG) -> dict[str, object]:
    return {"result": {"data": base64.b64encode(payload).decode("ascii")}}


@pytest.fixture()
def log_bind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Gate on + APP_LOG_FILE inside tmp_path, mirroring the service's bind."""
    monkeypatch.setenv(obs.LOGIN_SCREENSHOT_ENV, "true")
    monkeypatch.setenv("APP_LOG_FILE", str(tmp_path / "logs" / "current.log"))
    (tmp_path / "logs").mkdir()
    return tmp_path / "logs"


def marker_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def saved_names(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.glob("login-observation-*.png"))


@pytest.mark.asyncio
async def test_gate_off_is_silent_zero_overhead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv(obs.LOGIN_SCREENSHOT_ENV, raising=False)
    monkeypatch.setenv("APP_LOG_FILE", str(tmp_path / "current.log"))
    calls: list[object] = []

    async def command(payload: dict[str, object]) -> object:
        calls.append(payload)
        return png_response()

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(moment="pre_input", execute_command=command)
    assert calls == []
    assert "screenshot observation" not in marker_text(caplog)
    assert saved_names(tmp_path) == []


@pytest.mark.asyncio
async def test_gate_on_saves_private_file_and_logs_non_sensitive_marker(
    log_bind: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def command(payload: dict[str, object]) -> object:
        assert payload["method"] == "Page.captureScreenshot"
        return png_response()

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(moment="post_click", execute_command=command)
    names = saved_names(log_bind)
    assert len(names) == 1
    assert NAME_RE.fullmatch(names[0])
    assert "post_click" in names[0]
    saved = log_bind / names[0]
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert saved.read_bytes() == FIXTURE_PNG
    text = marker_text(caplog)
    assert "moment=post_click outcome=saved" in text
    assert f"bytes={len(FIXTURE_PNG)}" in text
    assert hashlib.sha256(FIXTURE_PNG).hexdigest() in text
    assert str(saved) in text


@pytest.mark.asyncio
async def test_missing_log_bind_demotes_to_disabled_marker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(obs.LOGIN_SCREENSHOT_ENV, "true")
    monkeypatch.delenv("APP_LOG_FILE", raising=False)
    calls: list[object] = []

    async def command(payload: dict[str, object]) -> object:
        calls.append(payload)
        return png_response()

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(moment="give_up", execute_command=command)
    assert calls == []
    assert "moment=give_up outcome=disabled reason=no_writable_log_dir" in marker_text(caplog)
    assert saved_names(Path.cwd()) == []  # nothing written anywhere by this call


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        {},
        {"result": {"data": "not-base64!!"}},
        {"result": {"data": base64.b64encode(b"not-a-png").decode("ascii")}},
        None,
    ],
)
async def test_invalid_payload_fails_open_without_partial_file(
    log_bind: Path, caplog: pytest.LogCaptureFixture, response: object
) -> None:
    async def command(payload: dict[str, object]) -> object:
        return response

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(moment="pre_input", execute_command=command)
    text = marker_text(caplog)
    assert "moment=pre_input outcome=failed" in text
    # Bare failure: no raw exception detail reaches the log.
    assert "reason=" not in text
    assert saved_names(log_bind) == []


@pytest.mark.asyncio
async def test_budget_cap_demotes_hung_capture_and_stays_bounded(
    log_bind: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def command(payload: dict[str, object]) -> object:
        await asyncio.sleep(30)
        return png_response()

    began = asyncio.get_running_loop().time()
    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(
            moment="pre_input", execute_command=command, budget_seconds=0.05
        )
    elapsed = asyncio.get_running_loop().time() - began
    assert elapsed < 5.0
    assert "moment=pre_input outcome=failed reason=timeout" in marker_text(caplog)
    assert saved_names(log_bind) == []


@pytest.mark.asyncio
async def test_invalid_moment_token_is_rejected_with_closed_vocabulary(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(obs.LOGIN_SCREENSHOT_ENV, "true")

    async def command(payload: dict[str, object]) -> object:
        return png_response()

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(
            moment="weird moment", execute_command=command
        )
    assert "moment=invalid outcome=failed reason=invalid_moment" in marker_text(caplog)


@pytest.mark.asyncio
async def test_retention_prunes_oldest_and_keeps_the_newest(log_bind: Path) -> None:
    async def command(payload: dict[str, object]) -> object:
        return png_response()

    base = datetime(2026, 12, 16, 5, 0, 0, tzinfo=timezone.utc)
    for index in range(3):
        await obs.capture_login_observation_screenshot(
            moment="pre_input",
            execute_command=command,
            now=lambda offset=index: base.replace(microsecond=offset + 1),
            keep=2,
        )
    names = saved_names(log_bind)
    assert len(names) == 2
    # The oldest (microsecond=1) was pruned; the two newest survive.
    assert names[0] == obs.observation_screenshot_filename("pre_input", base.replace(microsecond=2))
    assert names[1] == obs.observation_screenshot_filename("pre_input", base.replace(microsecond=3))


@pytest.mark.asyncio
async def test_external_cancellation_propagates_and_writes_nothing(log_bind: Path) -> None:
    async def command(payload: dict[str, object]) -> object:
        await asyncio.sleep(30)
        return png_response()

    task = asyncio.create_task(
        obs.capture_login_observation_screenshot(
            moment="give_up", execute_command=command, budget_seconds=30
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert saved_names(log_bind) == []
