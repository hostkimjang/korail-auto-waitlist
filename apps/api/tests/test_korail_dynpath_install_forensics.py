"""DynaPath install-state and dyna asset journal contracts (card t_b439f1cc).

The deployed A/B left two live hypotheses for ``x-dynapath-deferred: missing``
+ macro_err1: the dp.helper wrapper never installs in our session, or it
installs and the login request misses the decoration gate. This file pins the
evidence added to tell them apart:

* the install-probe payload stays closed and secret-free (booleans, lengths,
  typeof tokens, sanitized key names — never a function source string);
* the dyna asset journal records only ``dyna``-PATH requests, with the query
  masked to a boolean, in arrival order, and can never fail the login it
  observes;
* every observation line carries the login flow token so the prewarm and the
  explicit verify-login (저장) routes can be attributed separately, and the
  submission diagnostics keep carrying payload_role/request_payload_shape plus
  the x-dynapath-deferred request/response classification for both routes.

Card t_d4c8a242 extension: the same probe line also carries the page
environment measurement (focus/visibility, the rAF drain over 2s, and four
513ms timer intervals as the clamping indicator). Numbers and booleans only,
``env: null`` plus a token when the measurement is unavailable — the login
path never reads it and an env failure never blanks the install evidence.
"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll import dynpath_install_forensics as dynpath
from rail_waitlist.korail_sidecar.pydoll import login_submission_pacing as pacing
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import (
    LoginSubmissionPurpose,
    login_submission_pacing,
)

MODULE_LOGGER = logging.getLogger("rail_waitlist.korail_sidecar.pydoll.dynpath_install_forensics")
PROBE_MARKER = "KORAIL dynapath install probe"
JOURNAL_MARKER = "KORAIL dynapath asset journal"

LOADER_URL = "https://cdn.korail.com/dyna/s3T5zN8yV5JU5G7KxirCxcGgsPTDR41P.js?token=fixture-token"

INSTALL_PROBE_VALUE: dict[str, Any] = {
    "dpType": "object",
    "dpSerialType": "function",
    "dpSubmitType": "function",
    "dpSymbolType": "undefined",
    "dpCnfType": "object",
    "dponType": "undefined",
    "webglPresent": True,
    "webglRenderer": "ANGLE (SwiftShader)",
    "xhrOpen": {"present": True, "argc": 5, "length": 2317, "native": False},
    "xhrSend": {"present": True, "argc": 1, "length": 1802, "native": False},
    "windowFetch": {"present": True, "argc": 1, "length": 44, "native": True},
    "dynaKeys": ["dp", "_dtb", "_dts", "dynaPathLoader"],
    "dynaKeysTruncated": False,
}

ENV_PROBE_VALUE: dict[str, Any] = {
    "hasFocus": True,
    "visible": True,
    "rafCount": 120,
    "rafMeanMs": 16.666666666666668,
    "rafMaxMs": 19.5,
    "timerDeltasMs": [513.2, 513.1, 512.9, 513.0],
}

ENV_PROBE_PARSED: dict[str, Any] = {
    "has_focus": True,
    "visible": True,
    "raf_count": 120,
    "raf_mean_ms": 16.67,
    "raf_max_ms": 19.5,
    "timer_deltas_ms": [513.2, 513.1, 512.9, 513.0],
}


class _Pacer:
    def __init__(self) -> None:
        self.admit_login_submission = AsyncMock()
        self.record_login_submission = AsyncMock()


def _pacer() -> _Pacer:
    return _Pacer()


def _evaluate(value: object) -> dict[str, object]:
    return {"result": {"result": {"value": value}}}


def _install_section(payload: dict[str, object]) -> dict[str, object]:
    """Narrow the payload contract's `install` section for asserts (runtime no-op)."""
    return cast("dict[str, object]", payload["install"])


def _lines(marker: str, caplog: pytest.LogCaptureFixture) -> list[str]:
    return [row.getMessage() for row in caplog.records if marker in row.getMessage()]


def _payload(line: str) -> Any:
    return json.loads(line.partition("payload=")[2])


# ---------------------------------------------------------------------------
# flow token: the prewarm/verify fork must be attributable in every line
# ---------------------------------------------------------------------------


def test_current_submission_purpose_is_closed_without_scope() -> None:
    assert pacing.current_submission_purpose() == "unknown"


@pytest.mark.parametrize(
    ("purpose", "expected"),
    [
        pytest.param(LoginSubmissionPurpose.BACKGROUND, "background", id="prewarm"),
        pytest.param(LoginSubmissionPurpose.REQUIRED, "required", id="verify"),
    ],
)
async def test_current_submission_purpose_reports_the_bound_scope(
    purpose: LoginSubmissionPurpose,
    expected: str,
) -> None:
    with login_submission_pacing(_pacer(), purpose):
        assert pacing.current_submission_purpose() == expected


def test_flow_token_rejects_free_text() -> None:
    assert dynpath.flow_token("background") == "background"
    assert dynpath.flow_token("requireD") == "unknown"
    assert dynpath.flow_token(None) == "unknown"


# ---------------------------------------------------------------------------
# install probe: closed payload contract
# ---------------------------------------------------------------------------


def test_parse_install_probe_keeps_booleans_lengths_and_tokens() -> None:
    parsed = dynpath.parse_install_probe(_evaluate(INSTALL_PROBE_VALUE))
    assert parsed is not None
    assert parsed["dp_typeof"] == "object"
    assert parsed["dp_serial_typeof"] == "function"
    assert parsed["dp_submit_typeof"] == "function"
    assert parsed["dp_symbol_key_typeof"] == "undefined"
    assert parsed["dp_cnf_typeof"] == "object"
    assert parsed["dpon_typeof"] == "undefined"
    assert parsed["webgl_present"] is True
    assert parsed["webgl_renderer"] == "ANGLE (SwiftShader)"
    assert parsed["xhr_open"] == {
        "present": True,
        "arg_count": 5,
        "to_string_length": 2317,
        "native": False,
    }
    assert parsed["window_fetch"] == {
        "present": True,
        "arg_count": 1,
        "to_string_length": 44,
        "native": True,
    }
    assert parsed["dynapath_window_keys"] == ["dp", "_dtb", "_dts", "dynaPathLoader"]


def test_parse_install_probe_payload_carries_no_free_text() -> None:
    parsed = dynpath.parse_install_probe(_evaluate(INSTALL_PROBE_VALUE))
    assert parsed is not None
    serialized = json.dumps(parsed)
    # Only closed typeof tokens and key names may be strings; no function
    # source, URL, or value text ever crosses the boundary.
    for wrapper_field in ("xhr_open", "xhr_send", "window_fetch"):
        wrapper = cast("dict[str, object]", parsed[wrapper_field])
        for value in wrapper.values():
            assert isinstance(value, bool) or isinstance(value, int)
    for key, value in parsed.items():
        if key == "dynapath_window_keys":
            continue
        assert (
            isinstance(value, str) is False
            or value
            in {
                "object",
                "function",
                "undefined",
            }
            or key == "webgl_renderer"
        ), (key, value)
    assert "function (" not in serialized
    assert "native code]" not in serialized  # raw toString text, not the flag


def test_parse_install_probe_absent_wrapper_and_bad_shapes() -> None:
    parsed = dynpath.parse_install_probe(
        _evaluate(
            {
                "dpType": "undefined",
                "xhrOpen": {"present": False},
                "xhrSend": {"present": "yes"},  # not a bool -> dropped
                "windowFetch": "wrapped",  # not a mapping -> dropped
                "dynaKeys": ["dp", "bad key", "x" * 65, 7],
                "dynaKeysTruncated": True,
            }
        )
    )
    assert parsed is not None
    assert parsed["dp_typeof"] == "undefined"
    assert parsed["xhr_open"] == {"present": False}
    assert "xhr_send" not in parsed
    assert "window_fetch" not in parsed
    assert parsed["dynapath_window_keys"] == ["dp"]
    assert parsed["dynapath_keys_truncated"] is True


@pytest.mark.parametrize(
    "response",
    [None, [], {"result": {}}, {"result": {"result": {"value": "text"}}}],
)
def test_parse_install_probe_fails_closed(response: object) -> None:
    assert dynpath.parse_install_probe(response) is None


async def test_capture_probe_evaluates_install_then_env_in_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> object:
        commands.append(command)
        params = command["params"]
        assert isinstance(params, dict)
        if dynpath.ENV_PROBE_MARKER in str(params["expression"]):
            return _evaluate(ENV_PROBE_VALUE)
        return _evaluate(INSTALL_PROBE_VALUE)

    caplog.set_level("INFO", logger=MODULE_LOGGER.name)
    with login_submission_pacing(_pacer(), LoginSubmissionPurpose.BACKGROUND):
        payload = await dynpath.capture_dynpath_install_forensics(
            execute_command,
            event_logger=MODULE_LOGGER,
        )

    assert [c["method"] for c in commands] == ["Runtime.evaluate", "Runtime.evaluate"]
    install_params = commands[0]["params"]
    assert isinstance(install_params, dict)
    assert install_params["expression"] == dynpath.DYNAPATH_INSTALL_PROBE_SOURCE
    assert dynpath.INSTALL_PROBE_MARKER in str(install_params["expression"])
    assert install_params["returnByValue"] is True
    # The install probe stays the synchronous passive read it was in t_b439f1cc.
    assert "awaitPromise" not in install_params
    env_params = commands[1]["params"]
    assert isinstance(env_params, dict)
    assert env_params["expression"] == dynpath.DYNAPATH_ENV_PROBE_SOURCE
    assert dynpath.ENV_PROBE_MARKER in str(env_params["expression"])
    assert env_params["returnByValue"] is True
    assert env_params["awaitPromise"] is True

    assert _install_section(payload)["dp_typeof"] == "object"
    assert payload["env"] == ENV_PROBE_PARSED
    assert "capture_errors" not in payload
    (line,) = _lines(PROBE_MARKER, caplog)
    assert line.startswith(f"{PROBE_MARKER} flow=background")
    assert line.count("payload=") == 1
    assert payload == _payload(line)


async def test_capture_probe_env_failure_nulls_env_without_touching_install(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Card t_d4c8a242 ③: an env measurement failure is null + token, never a loss."""

    caplog.set_level("INFO", logger=MODULE_LOGGER.name)

    async def execute_command(command: dict[str, object]) -> object:
        params = command["params"]
        assert isinstance(params, dict)
        if dynpath.ENV_PROBE_MARKER in str(params["expression"]):
            raise ConnectionError("fixture env transport failure")
        return _evaluate(INSTALL_PROBE_VALUE)

    payload = await dynpath.capture_dynpath_install_forensics(
        execute_command,
        event_logger=MODULE_LOGGER,
    )
    assert payload["env"] is None
    assert _install_section(payload)["dp_typeof"] == "object"
    assert payload["capture_errors"] == ["env_probe_unreadable"]
    (line,) = _lines(PROBE_MARKER, caplog)
    assert "fixture env transport failure" not in line


async def test_capture_probe_env_timeout_nulls_env(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=MODULE_LOGGER.name)

    async def execute_command(command: dict[str, object]) -> object:
        params = command["params"]
        assert isinstance(params, dict)
        if dynpath.ENV_PROBE_MARKER in str(params["expression"]):
            await asyncio.sleep(30)
        return _evaluate(INSTALL_PROBE_VALUE)

    payload = await dynpath.capture_dynpath_install_forensics(
        execute_command,
        event_logger=MODULE_LOGGER,
        env_timeout_seconds=0.05,
    )
    assert payload["env"] is None
    assert _install_section(payload)["dp_typeof"] == "object"
    assert payload["capture_errors"] == ["env_probe_unreadable"]


async def test_capture_probe_env_keeps_its_own_budget_beyond_the_install_cap(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """t_d4c8a242 review: the env promise cannot resolve before its 4x513ms
    chain completes (~2.052s), while the login driver caps the install probe at
    <=2s. Replay that exact call shape with a realistic env latency on the real
    clock: env must arrive non-null and the install evidence must stay intact.
    A wiring change that shares the install budget with env nulls out ``env``
    on every login and fails here, not silently in production."""

    caplog.set_level("INFO", logger=MODULE_LOGGER.name)
    assert dynpath.DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS > 2.052

    async def slow_env(command: dict[str, object]) -> object:
        params = command["params"]
        assert isinstance(params, dict)
        if dynpath.ENV_PROBE_MARKER in str(params["expression"]):
            await asyncio.sleep(2.1)
            return _evaluate(ENV_PROBE_VALUE)
        return _evaluate(INSTALL_PROBE_VALUE)

    payload = await dynpath.capture_dynpath_install_forensics(
        slow_env,
        event_logger=MODULE_LOGGER,
        timeout_seconds=2.0,
        env_timeout_seconds=dynpath.DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS,
    )
    assert payload["env"] == ENV_PROBE_PARSED
    assert _install_section(payload)["dp_typeof"] == "object"
    assert "capture_errors" not in payload
    (line,) = _lines(PROBE_MARKER, caplog)
    assert '"env": {' in line


async def test_capture_install_probe_degrades_without_raising(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=MODULE_LOGGER.name)

    async def broken(_command: dict[str, object]) -> object:
        raise ConnectionError("fixture transport failure")

    payload = await dynpath.capture_dynpath_install_forensics(
        broken,
        event_logger=MODULE_LOGGER,
    )
    assert payload == {
        "env": None,
        "site_fingerprint": None,
        "capture_errors": ["install_probe_unreadable", "env_probe_unreadable"],
    }
    (line,) = _lines(PROBE_MARKER, caplog)
    assert "flow=unknown" in line
    assert "ConnectionError" not in line
    assert "fixture transport failure" not in line


# ---------------------------------------------------------------------------
# page environment probe: closed numeric contract (card t_d4c8a242)
# ---------------------------------------------------------------------------


def test_parse_env_probe_keeps_only_closed_numbers() -> None:
    parsed = dynpath.parse_env_probe(_evaluate(ENV_PROBE_VALUE))
    assert parsed == ENV_PROBE_PARSED


def test_parse_env_probe_hidden_page_keeps_timer_clamping_only() -> None:
    """The prewarm shape (t_b4602fc5): hidden tab, 513ms chain clamped to ~1s."""

    parsed = dynpath.parse_env_probe(
        _evaluate(
            {
                "hasFocus": False,
                "visible": False,
                "timerDeltasMs": [1000.4, 1000.1, 1000.2, 1000.3],
            }
        )
    )
    assert parsed == {
        "has_focus": False,
        "visible": False,
        "timer_deltas_ms": [1000.4, 1000.1, 1000.2, 1000.3],
    }


@pytest.mark.parametrize(
    "response",
    [None, [], {"result": {}}, {"result": {"result": {"value": 7}}}],
)
def test_parse_env_probe_fails_closed(response: object) -> None:
    assert dynpath.parse_env_probe(response) is None


def test_parse_env_probe_drops_bad_fields_and_empty_is_none() -> None:
    parsed = dynpath.parse_env_probe(
        _evaluate(
            {
                "hasFocus": 1,  # not a bool -> dropped
                "visible": True,
                "rafCount": -5,  # negative -> dropped
                "rafMeanMs": float("inf"),
                "rafMaxMs": 25_000.0,  # above the interval cap
                "timerDeltasMs": [500.0, "x", 60_000.0, 512.5],
            }
        )
    )
    assert parsed == {"visible": True, "timer_deltas_ms": [500.0, 512.5]}
    assert dynpath.parse_env_probe(_evaluate({})) is None
    assert dynpath.parse_env_probe(_evaluate({"hasFocus": "true"})) is None


def test_env_probe_source_pins_the_card_measurement_form() -> None:
    source = dynpath.DYNAPATH_ENV_PROBE_SOURCE
    assert source.startswith(dynpath.ENV_PROBE_MARKER)
    # The card's exact measurement form: 2s rAF window and a 513ms x 4 chain.
    assert "2000" in source
    assert "513" in source
    assert source.count("requestAnimationFrame") == 2  # start + reschedule
    assert "document.hasFocus()" in source
    assert "visibilityState" in source
    # Numbers only cross the boundary: no cookie/token/URL accessor at all.
    for forbidden in ("cookie", "localStorage", "innerHTML", "innerText", "navigator.userAgent"):
        assert forbidden not in source


async def test_env_probe_source_runs_in_a_real_renderer() -> None:
    """A JS syntax error in the probe source would survive silently in production
    as ``env: null`` forever; execute the exact source in Chromium to pin it."""

    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as driver:
        browser = await driver.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.route("**/*", lambda route: route.abort())
            value = await page.evaluate(
                "(source) => eval(source)",
                dynpath.DYNAPATH_ENV_PROBE_SOURCE,
            )
        finally:
            await browser.close()

    parsed = dynpath.parse_env_probe(_evaluate(value))
    assert parsed is not None
    assert isinstance(parsed["has_focus"], bool)
    assert parsed["visible"] is True
    raf_count = cast(int, parsed["raf_count"])
    raf_mean_ms = cast(float, parsed["raf_mean_ms"])
    raf_max_ms = cast(float, parsed["raf_max_ms"])
    timer_deltas = cast("list[float]", parsed["timer_deltas_ms"])
    assert raf_count >= 2
    assert 0 < raf_mean_ms <= raf_max_ms <= 2000
    assert len(timer_deltas) == 4
    assert all(delta >= 513 for delta in timer_deltas)


# ---------------------------------------------------------------------------
# dyna asset journal: path-only filter, query masking, ordering, safety
# ---------------------------------------------------------------------------


def test_asset_entry_keeps_path_and_masks_query() -> None:
    entry = dynpath.dynapath_asset_entry(LOADER_URL, "Script", age_ms=412)
    assert entry is not None
    assert entry["host"] == "cdn.korail.com"
    assert entry["path"] == "/dyna/s3T5zN8yV5JU5G7KxirCxcGgsPTDR41P.js"
    assert entry["query_present"] is True
    assert entry["resource_type"] == "script"
    assert entry["age_ms"] == 412
    assert "fixture-token" not in json.dumps(entry)


@pytest.mark.parametrize(
    ("url", "matched"),
    [
        ("https://cdn.korail.com/DYNA/Loader.js", True),
        ("https://www.korail.com/main/dynaPath.do", True),
        # t_0252daec ④: loader generations rotate (…41P.js → …Y1BB.js, fixed
        # within a generation). The filter keys on the /dyna/ path only, so a
        # rotated module name cannot break the journal.
        ("https://cdn.korail.com/dyna/PiLU4BWTxwqd4llgXCxccuOh6CduY1BB.js", True),
        ("https://www.korail.com/main/home", False),
        ("https://www.korail.com/main/home?next=/dyna/x", False),  # query never matches
        ("http://cdn.korail.com/dyna/x.js", False),  # https only
        ("https://user:pass@cdn.korail.com/dyna/x.js", False),  # userinfo
        ("not a url", False),
        ("", False),
    ],
)
def test_asset_entry_filter_is_case_insensitive_on_path_only(
    url: str,
    matched: bool,
) -> None:
    entry = dynpath.dynapath_asset_entry(url, "Script", age_ms=0)
    assert (entry is not None) is matched


def test_asset_entry_type_token_and_path_caps() -> None:
    entry = dynpath.dynapath_asset_entry(
        f"https://cdn.korail.com/dyna/{'p' * 300}.js",
        "Widget",
        age_ms=-5,
    )
    assert entry is not None
    assert entry["resource_type"] == "unknown"
    assert len(str(entry["path"])) <= 200
    assert entry["age_ms"] == 0


def _request_event(url: str, resource_type: str = "Script") -> dict[str, object]:
    return {"params": {"type": resource_type, "request": {"url": url}}}


def test_journal_keeps_order_caps_and_counts_overflow() -> None:
    ticks = iter([float(index) for index in range(0, 200)])
    journal = dynpath.DynpathAssetJournal(monotonic=lambda: next(ticks))
    for index in range(dynpath.MAX_JOURNAL_ENTRIES + 3):
        journal.on_request_will_be_sent(_request_event(f"https://cdn.korail.com/dyna/a{index}.js"))
    journal.on_request_will_be_sent(_request_event("https://www.korail.com/main/home"))
    payload = journal.payload()
    assert payload["truncated"] is True
    assert payload["dyna_request_count"] == dynpath.MAX_JOURNAL_ENTRIES + 3
    assets = cast("list[dict[str, object]]", payload["assets"])
    assert len(assets) == dynpath.MAX_JOURNAL_ENTRIES
    assert [entry["sequence"] for entry in assets] == list(
        range(1, dynpath.MAX_JOURNAL_ENTRIES + 1)
    )


def test_journal_sink_never_raises_on_drift() -> None:
    journal = dynpath.DynpathAssetJournal()
    drift_events: tuple[object, ...] = (
        None,
        [],
        {"params": None},
        {"params": {"request": 7}},
    )
    for event in drift_events:
        journal.on_request_will_be_sent(event)
    assert journal.payload()["assets"] == []


class _JournalTab:
    def __init__(self, *, enabled: bool, fail_on: bool = False) -> None:
        self.network_events_enabled = enabled
        self.enable_calls = 0
        self.disable_calls = 0
        self.fail_on = fail_on
        self.callbacks: dict[int, tuple[object, Any]] = {}
        self.removed: list[int] = []

    async def enable_network_events(self) -> object:
        self.enable_calls += 1
        self.network_events_enabled = True
        return {"result": {}}

    async def disable_network_events(self) -> object:
        self.disable_calls += 1
        self.network_events_enabled = False
        return {"result": {}}

    async def on(self, event: object, callback: Any) -> int:
        if self.fail_on:
            raise ConnectionError("fixture listener failure")
        callback_id = len(self.callbacks) + 1
        self.callbacks[callback_id] = (event, callback)
        return callback_id

    async def remove_callback(self, callback_id: int) -> None:
        self.removed.append(callback_id)
        del self.callbacks[callback_id]

    def emit(self, event: object, params: dict[str, object]) -> None:
        for binding, callback in tuple(self.callbacks.values()):
            if binding == event:
                callback({"params": params})


@pytest.fixture()
def journal_event_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = "dyna-request"
    monkeypatch.setattr(dynpath, "_journal_event", lambda: key)
    return key


async def test_journal_cm_owns_network_only_when_needed(
    journal_event_key: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=MODULE_LOGGER.name)
    enabled_tab = _JournalTab(enabled=True)
    async with dynpath.observe_dynpath_assets(enabled_tab, event_logger=MODULE_LOGGER):
        enabled_tab.emit(journal_event_key, {"request": {"url": LOADER_URL}, "type": "Script"})
    assert enabled_tab.enable_calls == 0
    assert enabled_tab.disable_calls == 0
    assert enabled_tab.removed == [1]
    (line,) = _lines(JOURNAL_MARKER, caplog)
    payload = _payload(line)
    assert payload["assets"][0]["path"] == "/dyna/s3T5zN8yV5JU5G7KxirCxcGgsPTDR41P.js"
    assert payload["dyna_request_count"] == 1
    assert "fixture-token" not in line

    quiet_tab = _JournalTab(enabled=False)
    async with dynpath.observe_dynpath_assets(quiet_tab, event_logger=MODULE_LOGGER):
        pass
    assert (quiet_tab.enable_calls, quiet_tab.disable_calls) == (1, 1)


async def test_journal_cm_survives_setup_failure_and_flushes(
    journal_event_key: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=MODULE_LOGGER.name)
    tab = _JournalTab(enabled=True, fail_on=True)
    async with dynpath.observe_dynpath_assets(tab, event_logger=MODULE_LOGGER) as journal:
        assert journal.payload()["capture_errors"] == ["observer_setup_failed"]
    (line,) = _lines(JOURNAL_MARKER, caplog)
    assert _payload(line)["capture_errors"] == ["observer_setup_failed"]
    assert "fixture listener failure" not in line


async def test_journal_cm_flushes_on_navigation_failure(
    journal_event_key: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=MODULE_LOGGER.name)
    tab = _JournalTab(enabled=True)
    with pytest.raises(RuntimeError):
        async with dynpath.observe_dynpath_assets(
            tab,
            event_logger=MODULE_LOGGER,
            flow="required",
        ):
            tab.emit(journal_event_key, {"request": {"url": LOADER_URL}, "type": "Script"})
            raise RuntimeError("fixture page_load_failed")
    (line,) = _lines(JOURNAL_MARKER, caplog)
    assert line.startswith(f"{JOURNAL_MARKER} flow=required")
    assert _payload(line)["dyna_request_count"] == 1
    assert tab.removed == [1]


# ---------------------------------------------------------------------------
# driver + composition wiring
# ---------------------------------------------------------------------------


def _session_with_tab(tab: object) -> _PydollSession:
    session = _PydollSession(
        "https://www.korail.com/ticket/login",
        1000,
        True,
        humanized_login_input=False,
    )
    session._tab = tab
    return session


async def test_failure_and_terminal_lines_carry_the_flow_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    tab = SimpleNamespace(
        _execute_command=AsyncMock(return_value={"result": {}}),
        go_to=AsyncMock(),
        bring_to_front=AsyncMock(),
        execute_script=AsyncMock(return_value={"result": {"result": {"value": None}}}),
    )
    session = _session_with_tab(tab)
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    caplog.set_level("INFO")

    with login_submission_pacing(_pacer(), LoginSubmissionPurpose.BACKGROUND):
        await session._login_driver._observe_submission_failure(
            BrowserSourceUnavailable("visible_control")
        )
        session._login_driver._log_submission_terminal(True, [{"sequence": 1}])

    failure = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    terminal = next(
        row.getMessage()
        for row in caplog.records
        if "login submission terminal observation" in row.getMessage()
    )
    assert failure.startswith("KORAIL login submission failure observation flow=background")
    assert "header=absent" in failure or "header=unavailable" in failure
    assert terminal.startswith(
        "KORAIL login submission terminal observation flow=background outcome=authenticated"
    )


def test_diagnostics_rows_keep_payload_role_shape_and_deferred_fields() -> None:
    """The lead's attribution extension: both routes must keep these fields."""

    from dataclasses import asdict, fields

    from rail_waitlist.korail_sidecar.pydoll.login_submission import LoginRequestDiagnostic

    field_names = {field.name for field in fields(LoginRequestDiagnostic)}
    assert {
        "payload_role",
        "request_payload_shape",
        "request_dynapath_deferred",
        "response_dynapath_deferred",
    } <= field_names
    sample = LoginRequestDiagnostic(
        sequence=1,
        path_family="business_dynamic",
        request_role="login_submission",
        payload_role="login_submission",
        request_payload_shape="exact_login",
        initiator_handle_login=False,
        initiator_complete=False,
    )
    row = asdict(sample)
    assert row["request_dynapath_deferred"] is None
    assert row["response_dynapath_deferred"] is None


def test_composition_wires_the_journal_into_the_login_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    tab = _JournalTab(enabled=True)
    session = _session_with_tab(tab)

    assert _PydollSession._observe_dynpath_asset_journal is dynpath.observe_dynpath_assets
    seam = session._login_driver._observe_dynpath_assets
    assert seam is not None
    window = seam()
    assert hasattr(window, "__aenter__")
    assert hasattr(window, "__aexit__")


async def test_driver_asset_window_is_inert_without_seam() -> None:
    session = _session_with_tab(SimpleNamespace())
    session._login_driver._observe_dynpath_assets = None
    async with session._login_driver._dynpath_asset_window() as journal:
        assert journal is None
