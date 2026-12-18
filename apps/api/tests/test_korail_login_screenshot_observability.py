"""Round-2 evidence screenshots (card t_6af54778): gate, budget, private write,
fail-open markers, retention. Vision reading happens offline on the saved files;
these tests pin the capture contract that makes the files trustworthy."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import stat
import threading
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from rail_waitlist.korail_sidecar.pydoll import login_screenshot_observability as obs
from rail_waitlist.korail_sidecar.pydoll.login_submission import PydollLoginSubmission

# Exact closed wire field set: the owner-window fixture models a real login
# submission POST, which carries this content identity since card t_4f4bb04c
# review round (candidacy no longer keys off call-site roles).
_LOGIN_WIRE_BODY = json.dumps(
    {
        "UserId": "fixture-account",
        "selInputFlg": "2",
        "hidMemberFlg": "1",
        "txtDv": "2",
        "encUserId": "fixture-encrypted-account",
        "keyname": "fixture-key",
        "encUserPwd": "fixture-encrypted-password",
        "useKeySec": "N",
        "deviceId": "fixture-device",
    }
)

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
    for offset, moment in enumerate(("pre_input", "give_up", "post_click"), start=1):
        await obs.capture_login_observation_screenshot(
            moment=moment,
            execute_command=command,
            now=lambda index=offset: base.replace(microsecond=index),
            keep=2,
        )
    assert set(saved_names(log_bind)) == {
        obs.observation_screenshot_filename("give_up", base.replace(microsecond=2)),
        obs.observation_screenshot_filename("post_click", base.replace(microsecond=3)),
    }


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


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["preflight", "write", "prune"])
async def test_slow_storage_preserves_owner_window_and_capture_budget(
    log_bind: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    loop = asyncio.get_running_loop()
    tick = 0.0
    owner = PydollLoginSubmission(timeout_seconds=1.0, monotonic=lambda: tick)
    owner.arm()
    started = asyncio.Event()
    release = threading.Event()
    completed = asyncio.Event()
    fallback = threading.Event()
    capture_deadline: asyncio.Timeout | None = None
    hook = {
        "preflight": "observation_screenshot_directory",
        "write": "_write_private_png",
        "prune": "_prune",
    }[operation]
    original = getattr(obs, hook)

    @asynccontextmanager
    async def controlled_timeout(seconds: float) -> AsyncIterator[None]:
        nonlocal capture_deadline
        assert seconds == obs.LOGIN_SCREENSHOT_BUDGET_SECONDS
        # Trigger real asyncio cancellation only after the targeted operation starts.
        async with asyncio.timeout(None) as deadline:
            capture_deadline = deadline
            try:
                yield
            finally:
                capture_deadline = None

    def slow_storage(*args: object) -> object:
        try:
            loop.call_soon_threadsafe(started.set)
            if not release.wait(10):  # Deadman switch for the synchronous baseline.
                fallback.set()
            return original(*args)
        finally:
            loop.call_soon_threadsafe(completed.set)

    monkeypatch.setattr(obs, hook, slow_storage)
    monkeypatch.setattr(
        obs, "asyncio", SimpleNamespace(timeout=controlled_timeout, wrap_future=asyncio.wrap_future)
    )
    monkeypatch.setattr(obs, "time", SimpleNamespace(monotonic=lambda: 0.0), raising=False)

    async def command(payload: dict[str, object]) -> object:
        return png_response()

    def deliver_response() -> None:
        request = {"requestId": "fixture", "type": "XHR"}
        url = "https://www.korail.com/synthetic-login"
        owner.on_request_will_be_sent(
            {
                "params": {
                    **request,
                    "request": {
                        "method": "POST",
                        "url": url,
                        "postData": _LOGIN_WIRE_BODY,
                    },
                }
            }
        )
        owner.on_response_received({"params": {**request, "response": {"status": 200, "url": url}}})
        owner.on_loading_finished({"params": {**request, "encodedDataLength": 512}})

    with ThreadPoolExecutor(max_workers=1) as storage, caplog.at_level("INFO"):
        monkeypatch.setattr(obs, "_STORAGE_WORKER", storage, raising=False)
        capture = asyncio.create_task(
            obs.capture_login_observation_screenshot(moment="post_click", execute_command=command)
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
            tick = 2.0 if fallback.is_set() else 0.9
            deliver_response()
            tick = 2.0
            assert owner.snapshot().state == "completed"
            assert capture_deadline is not None, "storage must be inside the capture budget"
            capture_deadline.reschedule(loop.time())
            await asyncio.wait_for(asyncio.shield(capture), timeout=10)
            assert not completed.is_set(), "capture waited for stalled storage beyond its budget"
            assert "moment=post_click outcome=failed reason=timeout" in marker_text(caplog)
            assert "outcome=saved" not in marker_text(caplog)
        finally:
            release.set()
            if not capture.done():
                capture.cancel()
            await asyncio.gather(capture, return_exceptions=True)


@pytest.mark.asyncio
async def test_retention_failure_cannot_replace_saved_capture_result(
    log_bind: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def prune_failed(*args: object) -> None:
        raise RuntimeError("non-public prune detail")

    monkeypatch.setattr(obs, "_prune", prune_failed)

    async def command(payload: dict[str, object]) -> object:
        return png_response()

    with caplog.at_level("INFO"):
        await obs.capture_login_observation_screenshot(moment="post_click", execute_command=command)
    assert len(saved_names(log_bind)) == 1
    assert "outcome=saved" in marker_text(caplog)
    assert "retention failed" in marker_text(caplog)
    assert "non-public prune detail" not in marker_text(caplog)
