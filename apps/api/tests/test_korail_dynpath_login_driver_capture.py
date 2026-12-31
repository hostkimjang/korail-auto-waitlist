"""The login driver must actually open the dyna journal and run the probe.

Wiring contract for card t_b439f1cc: a full ``ensure_authenticated`` against a
fake tab that serves the DynaPath loader during the login navigation has to
produce one asset-journal line (loader recorded, query masked, in order) and
one install-probe line, both carrying the flow token and both BEFORE the
credential POST. The module contract tests would not catch a driver that never
calls these helpers — these tests do.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.pydoll import dynpath_install_forensics as dynpath
from rail_waitlist.korail_sidecar.pydoll.auth_contracts import KorailCredentialInput
from rail_waitlist.korail_sidecar.pydoll.login_driver import LOGIN_ENTRY_LOGIN_URL
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import (
    LoginSubmissionPurpose,
    login_submission_pacing,
)

JOURNAL_MARKER = "KORAIL dynapath asset journal"
PROBE_MARKER = "KORAIL dynapath install probe"
JOURNAL_EVENT_KEY = "dyna-request"
LOADER_PATH = "/dyna/PiLU4BWTxwqd4llgXCxccuOh6CduY1BB.js"
LOADER_URL = f"https://cdn.korail.com{LOADER_PATH}?token=fixture-rotated-token"

# The ①-branch-minus-one shape: native open/send/fetch and no window.dp means
# no wrapper installed even though the loader was requested.
INSTALL_VALUE: dict[str, object] = {
    "dpType": "undefined",
    "xhrOpen": {"present": True, "argc": 5, "length": 61, "native": True},
    "xhrSend": {"present": True, "argc": 1, "length": 58, "native": True},
    "windowFetch": {"present": True, "argc": 1, "length": 44, "native": True},
    "dynaKeys": [],
    "dynaKeysTruncated": False,
}

# The t_b4602fc5 prewarm shape for the t_d4c8a242 env extension: a hidden,
# unfocused tab whose 513ms chain is clamped to ~1s by background throttling.
ENV_VALUE: dict[str, object] = {
    "hasFocus": False,
    "visible": False,
    "timerDeltasMs": [1000.4, 1000.1, 1000.2, 1000.3],
}


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput(
        login_id="fixture-account",
        password="fixture-password",
        version="credential-v1",
    )


class _DriverTab:
    """Minimal login tab: records commands, serves the loader on navigation."""

    def __init__(self, *, fail_on: bool = False, env_delay_seconds: float = 0.0) -> None:
        self.network_events_enabled = True
        self.enable_calls = 0
        self.disable_calls = 0
        self.fail_on = fail_on
        self.env_delay_seconds = env_delay_seconds
        self.callbacks: dict[int, tuple[object, Any]] = {}
        self.removed: list[int] = []
        self.commands: list[dict[str, object]] = []

    async def enable_network_events(self) -> object:
        self.enable_calls += 1
        return {"result": {}}

    async def disable_network_events(self) -> object:
        self.disable_calls += 1
        return {"result": {}}

    async def on(self, event: object, callback: Any) -> int:
        if self.fail_on:
            raise ConnectionError("fixture listener unsupported")
        callback_id = len(self.callbacks) + 1
        self.callbacks[callback_id] = (event, callback)
        return callback_id

    async def remove_callback(self, callback_id: int) -> None:
        self.removed.append(callback_id)
        del self.callbacks[callback_id]

    async def bring_to_front(self) -> None:
        return None

    def emit_loader(self) -> None:
        for event, callback in tuple(self.callbacks.values()):
            if event == JOURNAL_EVENT_KEY:
                callback({"params": {"type": "Script", "request": {"url": LOADER_URL}}})

    async def _execute_command(self, command: dict[str, object]) -> object:
        self.commands.append(command)
        if command.get("method") == "Runtime.evaluate":
            params = command.get("params")
            expression = str(params.get("expression", "")) if isinstance(params, dict) else ""
            if dynpath.ENV_PROBE_MARKER in expression:
                if self.env_delay_seconds:
                    await asyncio.sleep(self.env_delay_seconds)
                return {"result": {"result": {"value": ENV_VALUE}}}
            return {"result": {"result": {"value": INSTALL_VALUE}}}
        return {"result": {}}

    async def go_to(self, url: str, timeout: int) -> None:
        # The page fetches the DynaPath loader while the login document loads.
        if url == LOGIN_ENTRY_LOGIN_URL:
            self.emit_loader()


def _prepare(monkeypatch: pytest.MonkeyPatch) -> tuple[_PydollSession, _DriverTab]:
    monkeypatch.setattr(dynpath, "_journal_event", lambda: JOURNAL_EVENT_KEY)
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1000,
        True,
        humanized_login_input=False,
    )
    tab = _DriverTab()
    session._tab = tab  # type: ignore[assignment]
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(
        session, "_probe_official_authenticated_session", AsyncMock(return_value=False)
    )
    # Stop the flow right at the credential POST: the journal and the probe
    # must already have produced their lines by then.
    monkeypatch.setattr(session, "_submit_login_form", AsyncMock(return_value=False))
    monkeypatch.setattr(session._login_driver, "_random_uniform", lambda _low, _high: 0.0)
    session._login_driver._sleep = AsyncMock()
    return session, tab


def _lines(marker: str, caplog: pytest.LogCaptureFixture) -> list[str]:
    return [row.getMessage() for row in caplog.records if marker in row.getMessage()]


def _payload(line: str) -> Any:
    return json.loads(line.partition("payload=")[2])


def _first_index(marker: str, caplog: pytest.LogCaptureFixture) -> int:
    return next(index for index, row in enumerate(caplog.records) if marker in row.getMessage())


@pytest.mark.asyncio
async def test_login_records_loader_in_journal_then_probe_before_submit(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab = _prepare(monkeypatch)
    caplog.set_level("INFO")

    with login_submission_pacing(
        SimpleNamespace(admit_login_submission=AsyncMock(), record_login_submission=AsyncMock()),
        LoginSubmissionPurpose.BACKGROUND,
    ):
        assert await session._login_driver._ensure_authenticated(_credential()) is False

    (journal_line,) = _lines(JOURNAL_MARKER, caplog)
    probe_lines = _lines(PROBE_MARKER, caplog)
    assert len(probe_lines) == 2
    probe_line, submit_probe_line = probe_lines
    assert _payload(submit_probe_line)["env"] is None
    submit = session._submit_login_form
    assert isinstance(submit, AsyncMock)
    submit.assert_awaited_once()

    # Journal: opened for the login navigations only, records the rotated
    # loader path, masks the query, and its listener is released again.
    assert journal_line.startswith(f"{JOURNAL_MARKER} flow=background")
    journal_payload = _payload(journal_line)
    assert journal_payload["assets"][0]["path"] == LOADER_PATH
    assert journal_payload["assets"][0]["query_present"] is True
    assert journal_payload["dyna_request_count"] == 1
    assert "fixture-rotated-token" not in journal_line
    assert tab.removed == [1]
    assert (tab.enable_calls, tab.disable_calls) == (0, 0)

    # Install probe: closed payload, native open/fetch, no dp.helper — the
    # ①-branch evidence shape for the prewarm fork.
    assert probe_line.startswith(f"{PROBE_MARKER} flow=background")
    install = _payload(probe_line)["install"]
    assert install["dp_typeof"] == "undefined"
    assert install["xhr_open"] == {
        "present": True,
        "arg_count": 5,
        "to_string_length": 61,
        "native": True,
    }
    assert install["dynapath_window_keys"] == []

    # t_d4c8a242: the same line carries the page environment numbers — here
    # the hidden/clamped prewarm shape — with no extra log line of its own.
    env = _payload(probe_line)["env"]
    assert env == {
        "has_focus": False,
        "visible": False,
        "timer_deltas_ms": [1000.4, 1000.1, 1000.2, 1000.3],
    }
    assert "capture_errors" not in _payload(probe_line)

    # Order: journal flushes (window closed) before the probe runs.
    assert _first_index(JOURNAL_MARKER, caplog) < _first_index(PROBE_MARKER, caplog)
    # The probe went out over the passive evaluate seam with the marker.
    probe_commands = [
        command
        for command in tab.commands
        if command.get("method") == "Runtime.evaluate"
        and isinstance(command.get("params"), dict)
        and dynpath.INSTALL_PROBE_MARKER in str(command["params"].get("expression", ""))
    ]
    assert len(probe_commands) == 2


@pytest.mark.asyncio
async def test_login_still_probes_when_tab_cannot_host_the_journal(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A listener-hostile tab degrades the journal to a token; the probe still runs."""

    session, tab = _prepare(monkeypatch)
    tab.fail_on = True
    caplog.set_level("INFO")

    assert await session._login_driver._ensure_authenticated(_credential()) is False

    (journal_line,) = _lines(JOURNAL_MARKER, caplog)
    probe_lines = _lines(PROBE_MARKER, caplog)
    assert len(probe_lines) == 2
    probe_line = probe_lines[0]
    assert _payload(journal_line)["capture_errors"] == ["observer_setup_failed"]
    assert "fixture listener unsupported" not in journal_line
    assert _payload(probe_line)["install"]["window_fetch"]["native"] is True


@pytest.mark.asyncio
async def test_probe_env_survives_the_login_install_budget_at_its_real_duration(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """t_d4c8a242 review: the env promise cannot resolve before its 4x513ms
    chain (~2.052s) while the driver caps the install probe at min(2.0, ...).
    Play the env evaluate at its realistic duration on the real clock through
    the FULL driver path (not an instant fake): the merged line must still
    carry the env numbers next to the install evidence. If a future wiring
    change shared the install budget with env, every production login would
    silently log ``env: null``; this test fails instead."""

    session, tab = _prepare(monkeypatch)
    tab.env_delay_seconds = 2.1
    caplog.set_level("INFO")

    assert await session._login_driver._ensure_authenticated(_credential()) is False

    probe_lines = _lines(PROBE_MARKER, caplog)
    assert len(probe_lines) == 2
    payload = _payload(probe_lines[0])
    assert payload["env"] == {
        "has_focus": False,
        "visible": False,
        "timer_deltas_ms": [1000.4, 1000.1, 1000.2, 1000.3],
    }
    assert payload["install"]["dp_typeof"] == "undefined"
    assert "capture_errors" not in payload
