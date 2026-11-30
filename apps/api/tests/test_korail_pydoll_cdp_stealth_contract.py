"""Regression contract for CDP stack stealth (card t_58223c04).

Everything here runs against isolated Chromium plus a loopback mock page (no
railway contact). The mock page keeps a persistent ``Error.prepareStackTrace``
trap that records every stack serialization, mirroring the DynaPath probe:

* the bare pydoll connection (the pre-fix login driver connection) leaks CDP
  frames with an empty script URL into those recorded stacks ("trap fires");
* the production lifecycle installs a Document-start sanitizer so the recorded
  stacks contain only frames with the real page URL ("trap does not fire").
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from rail_waitlist.korail_sidecar.pydoll.cdp_stealth import (
    LOGIN_DIAG_ENV,
    STACK_STEALTH_ENV,
    STACK_TRACE_STEALTH_SOURCE,
    capture_stack_stealth_evidence,
    install_stack_trace_stealth,
    parse_stealth_identifier,
    parse_stealth_probe_payload,
    remove_stack_trace_stealth,
    stack_stealth_probe_source,
)
from rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle import (
    PydollChromiumLifecycle,
    _load_pydoll_runtime,
    configure_chromium_options,
)

FIXTURE = Path(__file__).parent / "fixtures" / "dynapath_trap_mock.html"
SCRIPT_SERIAL = (
    "window.__dp.scriptSerial('dp-inside');"
    " return JSON.stringify(window.__dp.calls[window.__dp.calls.length - 1]);"
)


@contextmanager
def serve_trap_page() -> Iterator[str]:
    body = FIXTURE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server naming
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - http.server naming
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            payload = b'{"result":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def install_send_log(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record every CDP method pydoll actually sends through ConnectionHandler."""

    from pydoll.connection.connection_handler import ConnectionHandler

    original = ConnectionHandler.execute_command
    sent: list[dict[str, Any]] = []

    async def spy(self: Any, command: dict[str, Any], timeout: int = 60) -> Any:
        sent.append({"method": command.get("method")})
        return await original(self, command, timeout=timeout)

    monkeypatch.setattr(ConnectionHandler, "execute_command", spy)
    return sent


async def last_trap_call(tab: Any) -> dict[str, Any]:
    response = await tab.execute_script(SCRIPT_SERIAL, return_by_value=True)
    call = json.loads(response["result"]["result"]["value"])
    assert isinstance(call, dict), call
    return call


def production_options_configurer(options: object, *, headless: bool) -> None:
    configure_chromium_options(options, headless=headless, allow_dedicated_profile=False)


@pytest.mark.asyncio
async def test_bare_pydoll_connection_leaks_cdp_frames_into_trap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Baseline (a): the pre-fix driver connection fires the trap with CDP frames."""

    pytest.importorskip("pydoll.browser")
    with serve_trap_page() as base_url:
        runtime = _load_pydoll_runtime()
        options = runtime.options_factory()
        production_options_configurer(options, headless=True)
        browser = runtime.browser_factory(options=options)
        await browser.__aenter__()
        tab = await browser.start()
        try:
            await tab.go_to(base_url, timeout=20)
            call = await last_trap_call(tab)
        finally:
            with suppress(Exception):
                await browser.stop()
            with suppress(Exception):
                await browser.close()

    files = [frame["file"] for frame in call["frames"]]
    assert files and files[0].startswith(base_url), files
    assert "" in files[1:], files


@pytest.mark.asyncio
async def test_production_lifecycle_keeps_trap_stacks_free_of_cdp_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fixed (b): the production login-driver connection does not fire the trap."""

    pytest.importorskip("pydoll.browser")
    sent = install_send_log(monkeypatch)
    with serve_trap_page() as base_url:
        lifecycle = PydollChromiumLifecycle(
            headless=True,
            on_response=lambda event: None,
            attach_network_listener=False,
            options_configurer=production_options_configurer,
            owns_dedicated_profile=False,
        )
        tab = await lifecycle.start()
        try:
            add_positions = [
                index
                for index, entry in enumerate(sent)
                if entry["method"] == "Page.addScriptToEvaluateOnNewDocument"
            ]
            evaluate_positions = [
                index
                for index, entry in enumerate(sent)
                if str(entry["method"]).upper().endswith("EVALUATE")
            ]
            assert add_positions, sent
            assert not evaluate_positions or min(add_positions) < min(evaluate_positions)

            await tab.go_to(base_url, timeout=20)  # type: ignore[attr-defined]
            call = await last_trap_call(tab)
            files = [frame["file"] for frame in call["frames"]]
            assert files and all(f.startswith(base_url) for f in files), files

            # A throw inside our own evaluate is serialized for the CDP response;
            # after stripping there must be no CDP frame left for the trap to see.
            await tab.execute_script(  # type: ignore[attr-defined]
                "throw new Error('dp-eval-contract');", return_by_value=True
            )
            dump = await tab.execute_script(  # type: ignore[attr-defined]
                "return JSON.stringify(window.__dp.calls.filter(function (c) {"
                " return c.msg === 'dp-eval-contract'; }));",
                return_by_value=True,
            )
            entries = json.loads(dump["result"]["result"]["value"])
            assert entries, dump
            for entry in entries:
                assert entry["frames"] == [], entry

            # Rotation: the retired tab's sanitizer is removed and the new tab
            # receives a fresh Document-start install.
            await lifecycle.replace_tab()
            methods = [entry["method"] for entry in sent]
            assert "Page.removeScriptToEvaluateOnNewDocument" in methods, methods
            assert methods.count("Page.addScriptToEvaluateOnNewDocument") >= 2, methods
        finally:
            await lifecycle.close(raise_on_failure=False)

    methods = {str(entry["method"]) for entry in sent}
    forbidden = {name for name in methods if name.upper().startswith(("RUNTIME.ENABLE", "LOG."))}
    assert not forbidden, sorted(forbidden)


class RecordingLogger:
    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.infos: list[str] = []

    def warning(self, message: str, *args: object) -> None:
        self.warnings.append(message if not args else message % args)

    def info(self, message: str, *args: object) -> None:
        self.infos.append(message if not args else message % args)


class FakeTab:
    def __init__(self, responses: list[object], *, raises: bool = False) -> None:
        self.commands: list[dict[str, object]] = []
        self._responses = responses
        self._raises = raises

    async def _execute_command(self, command: dict[str, object]) -> object:
        self.commands.append(command)
        if self._raises:
            raise RuntimeError("cdp failure")
        return self._responses[min(len(self.commands) - 1, len(self._responses) - 1)]


def run(coro: Awaitable[object]) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def as_logger(logger: RecordingLogger) -> Any:
    return logger


def test_install_stack_trace_stealth_returns_identifier_and_sends_exact_command() -> None:
    tab = FakeTab([{"result": {"identifier": "7"}}])
    logger = RecordingLogger()

    identifier = run(install_stack_trace_stealth(tab, event_logger=as_logger(logger)))

    assert identifier == "7"
    command = tab.commands[0]
    assert command["method"] == "Page.addScriptToEvaluateOnNewDocument"
    params = command["params"]
    assert isinstance(params, dict) and params["source"] == STACK_TRACE_STEALTH_SOURCE
    assert logger.warnings == []


def test_install_stack_trace_stealth_degrades_to_none_on_failure() -> None:
    tab = FakeTab([{"error": {"code": -32000, "message": "unavailable"}}])
    logger = RecordingLogger()

    identifier = run(install_stack_trace_stealth(tab, event_logger=as_logger(logger)))

    assert identifier is None
    assert logger.warnings == ["KORAIL CDP stack stealth installation was not acknowledged"]

    raising = FakeTab([], raises=True)
    logger = RecordingLogger()
    degraded = run(install_stack_trace_stealth(raising, event_logger=as_logger(logger)))
    assert degraded is None
    assert logger.warnings == ["KORAIL CDP stack stealth installation failed"]


def test_remove_stack_trace_stealth_sends_identifier_and_swallows_failure() -> None:
    tab = FakeTab([{"result": {}}])
    logger = RecordingLogger()
    run(remove_stack_trace_stealth(tab, "7", event_logger=as_logger(logger)))
    assert tab.commands[0]["method"] == "Page.removeScriptToEvaluateOnNewDocument"
    assert tab.commands[0]["params"] == {"identifier": "7"}
    assert logger.warnings == []

    raising = FakeTab([], raises=True)
    logger = RecordingLogger()
    run(remove_stack_trace_stealth(raising, "7", event_logger=as_logger(logger)))
    assert logger.warnings == ["KORAIL CDP stack stealth removal failed"]


def test_parse_stealth_identifier_requires_non_empty_string() -> None:
    assert parse_stealth_identifier({"result": {"identifier": "1"}}) == "1"
    assert parse_stealth_identifier({"result": {"identifier": ""}}) is None
    assert parse_stealth_identifier({"result": {}}) is None
    assert parse_stealth_identifier({"error": {}}) is None
    assert parse_stealth_identifier(None) is None


@pytest.fixture(autouse=True)
def _default_stealth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # The operator switch is read at install time; keep every test in this module
    # independent of a KORAIL_BROWSER_CDP_STEALTH value set in the host environment.
    monkeypatch.delenv(STACK_STEALTH_ENV, raising=False)
    monkeypatch.delenv(LOGIN_DIAG_ENV, raising=False)


def test_stealth_switch_defaults_to_on_and_accepts_exact_true(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for value in (None, "true", " TRUE "):
        if value is None:
            monkeypatch.delenv(STACK_STEALTH_ENV, raising=False)
        else:
            monkeypatch.setenv(STACK_STEALTH_ENV, value)
        tab = FakeTab([{"result": {"identifier": "7"}}])
        logger = RecordingLogger()

        identifier = run(install_stack_trace_stealth(tab, event_logger=as_logger(logger)))

        assert identifier == "7", value
    assert tab.commands[0]["method"] == "Page.addScriptToEvaluateOnNewDocument"


def test_stealth_switch_false_sends_no_cdp_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(STACK_STEALTH_ENV, "false")
    tab = FakeTab([{"result": {"identifier": "7"}}])
    logger = RecordingLogger()

    identifier = run(install_stack_trace_stealth(tab, event_logger=as_logger(logger)))

    assert identifier is None
    assert tab.commands == []
    assert logger.infos == ["KORAIL CDP stack stealth disabled by KORAIL_BROWSER_CDP_STEALTH"]


def test_stealth_switch_rejects_unknown_values_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    # Same fail-loud convention as every other boolean_setting: a typo in the
    # operator switch must not silently change browser behaviour.
    monkeypatch.setenv(STACK_STEALTH_ENV, "1")
    tab = FakeTab([{"result": {"identifier": "7"}}])

    with pytest.raises(RuntimeError, match="KORAIL_BROWSER_CDP_STEALTH must be true or false"):
        run(install_stack_trace_stealth(tab, event_logger=as_logger(RecordingLogger())))
    assert tab.commands == []


def test_compose_delivers_stealth_switch_to_the_browser_adapter() -> None:
    # Compose passes environment to the adapter container through an explicit
    # whitelist; without this line the documented .env rollback would never reach
    # the adapter process and the kill switch would be documentation-only.
    repo_root = Path(__file__).resolve().parents[3]
    compose = (repo_root / "compose.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
    adapter_section = compose.split("\n  korail-browser-adapter:\n", 1)[1]
    assert 'KORAIL_BROWSER_CDP_STEALTH: "${KORAIL_BROWSER_CDP_STEALTH:-true}"' in adapter_section
    example = (repo_root / ".env.example").read_text(encoding="utf-8")
    assert "KORAIL_BROWSER_CDP_STEALTH" in example


def test_compose_delivers_login_diag_switch_to_the_browser_adapter() -> None:
    # Same whitelist argument as above (card t_79b108be): the diagnosis switch is
    # only real if compose actually forwards it to the adapter process.
    repo_root = Path(__file__).resolve().parents[3]
    compose = (repo_root / "compose.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
    adapter_section = compose.split("\n  korail-browser-adapter:\n", 1)[1]
    assert 'KORAIL_BROWSER_LOGIN_DIAG: "${KORAIL_BROWSER_LOGIN_DIAG:-false}"' in adapter_section
    example = (repo_root / ".env.example").read_text(encoding="utf-8")
    assert "KORAIL_BROWSER_LOGIN_DIAG" in example


def test_install_logs_one_success_line_with_the_identifier() -> None:
    # The deployed adapter log had no injection evidence at all (card t_79b108be):
    # success must leave one short identifier-bearing line, secret-free.
    tab = FakeTab([{"result": {"identifier": "7"}}])
    logger = RecordingLogger()

    identifier = run(install_stack_trace_stealth(tab, event_logger=as_logger(logger)))

    assert identifier == "7"
    assert logger.infos == ["KORAIL CDP stack stealth installed identifier=7"]
    assert logger.warnings == []


def test_probe_source_immediate_installs_and_reports_evidence_fields() -> None:
    probe = stack_stealth_probe_source()
    assert probe.startswith(STACK_TRACE_STEALTH_SOURCE)
    assert "window.__railwaitStealthDiag = true;" in probe
    assert "__railwaitStealthOwnerTag" in probe
    assert "descriptorKind" in probe


def test_injected_source_counts_trap_calls_and_owner_identity() -> None:
    # The wrapper must count every vendor-trap serialization and remember the
    # inner function so the probe can say what `Error.prepareStackTrace` reads
    # back as (card t_79b108be item ①): wrapper-over-vendor, wrapper-only, or none.
    assert "window.__railwaitStealthCalls += 1;" in STACK_TRACE_STEALTH_SOURCE
    assert "wrapped.__railwaitInner = fn;" in STACK_TRACE_STEALTH_SOURCE
    assert "window.__railwaitStealthSamples" in STACK_TRACE_STEALTH_SOURCE
    assert "getFileName" in STACK_TRACE_STEALTH_SOURCE
    assert "isEval" in STACK_TRACE_STEALTH_SOURCE


def test_parse_stealth_probe_payload_requires_a_json_mapping() -> None:
    good = {"result": {"result": {"value": json.dumps({"installed": True})}}}
    assert parse_stealth_probe_payload(good) == {"installed": True}
    assert parse_stealth_probe_payload({"result": {"result": {"value": 5}}}) is None
    assert parse_stealth_probe_payload({"result": {"result": {"value": "[1,2]"}}}) is None
    assert parse_stealth_probe_payload({"result": {}}) is None
    assert parse_stealth_probe_payload(None) is None


class RecordingCommands:
    def __init__(self, responses: list[object], *, raises: bool = False) -> None:
        self.commands: list[dict[str, object]] = []
        self._responses = responses
        self._raises = raises

    async def __call__(self, command: dict[str, object]) -> object:
        self.commands.append(command)
        if self._raises:
            raise RuntimeError("cdp failure")
        return self._responses[min(len(self.commands) - 1, len(self._responses) - 1)]


def test_capture_stack_stealth_evidence_off_sends_nothing() -> None:
    commands = RecordingCommands([{"result": {"result": {"value": "{}"}}}])
    logger = RecordingLogger()

    run(
        capture_stack_stealth_evidence(commands, stage="pre_submit", event_logger=as_logger(logger))
    )

    assert commands.commands == []
    assert logger.infos == []
    assert logger.warnings == []


def test_capture_stack_stealth_evidence_on_probes_once_and_logs_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(LOGIN_DIAG_ENV, "true")
    payload = {
        "installed": True,
        "calls": 2,
        "owner": "railwait>src:function (err, frames)",
        "descriptorKind": "accessor",
        "samples": [],
    }
    commands = RecordingCommands(
        [{"result": {"result": {"value": json.dumps(payload, ensure_ascii=False)}}}]
    )
    logger = RecordingLogger()

    run(
        capture_stack_stealth_evidence(commands, stage="pre_submit", event_logger=as_logger(logger))
    )

    assert len(commands.commands) == 1
    command = commands.commands[0]
    assert command["method"] == "Runtime.evaluate"
    params = command["params"]
    assert isinstance(params, dict)
    assert params["expression"] == stack_stealth_probe_source()
    assert params["returnByValue"] is True
    assert logger.infos == [
        "KORAIL LOGIN DIAG stack-stealth stage=pre_submit "
        + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    ]


def test_capture_stack_stealth_evidence_failures_degrade_to_log_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(LOGIN_DIAG_ENV, "true")
    raising = RecordingCommands([], raises=True)
    logger = RecordingLogger()
    run(capture_stack_stealth_evidence(raising, stage="pre_submit", event_logger=as_logger(logger)))
    assert logger.infos == ["KORAIL LOGIN DIAG stack-stealth stage=pre_submit probe=failed"]

    unparsable = RecordingCommands([{"result": {}}])
    logger = RecordingLogger()
    run(
        capture_stack_stealth_evidence(
            unparsable, stage="submission_failure", event_logger=as_logger(logger)
        )
    )
    assert logger.infos == [
        "KORAIL LOGIN DIAG stack-stealth stage=submission_failure probe=sent payload=unavailable"
    ]


def test_login_diag_switch_defaults_off_accepts_exact_true_and_rejects_typos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rail_waitlist.korail_sidecar.pydoll.cdp_stealth import login_diag_enabled

    monkeypatch.delenv(LOGIN_DIAG_ENV, raising=False)
    assert login_diag_enabled() is False
    monkeypatch.setenv(LOGIN_DIAG_ENV, " TRUE ")
    assert login_diag_enabled() is True
    monkeypatch.setenv(LOGIN_DIAG_ENV, "1")
    try:
        login_diag_enabled()
    except RuntimeError as error:
        assert "KORAIL_BROWSER_LOGIN_DIAG must be true or false" in str(error)
    else:
        raise AssertionError("typo switch must fail loud")


@pytest.mark.asyncio
async def test_mock_page_trap_counter_stays_zero_after_register_navigate_and_probes() -> None:
    """Injection timing contract (card t_79b108be ③).

    With the production lifecycle (Document-start registration happens before the
    first navigation) the mock login page must load with the sanitizer already
    installed, the probe's immediate install must confirm it, and registration +
    navigation + probe + input-like evaluates must leave the vendor trap-call
    counter at zero. A throwing evaluate is the positive control that the wrapper
    still fires and strips: its serialized stack keeps zero empty-URL frames and
    the diag sample records the CDP frame it removed.
    """

    pytest.importorskip("pydoll.browser")
    with serve_trap_page() as base_url:
        lifecycle = PydollChromiumLifecycle(
            headless=True,
            on_response=lambda event: None,
            attach_network_listener=False,
            options_configurer=production_options_configurer,
            owns_dedicated_profile=False,
        )
        tab = await lifecycle.start()
        try:
            await tab.go_to(base_url, timeout=20)  # type: ignore[attr-defined]

            probe = await tab._execute_command(  # type: ignore[attr-defined]
                {
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": stack_stealth_probe_source(),
                        "returnByValue": True,
                    },
                }
            )
            payload = parse_stealth_probe_payload(probe)
            assert payload is not None, probe
            assert payload["installed"] is True
            assert payload["calls"] == 0
            assert payload["descriptorKind"] == "accessor"
            assert str(payload["owner"]).startswith("railwait>")

            for _ in range(3):  # input-like evaluates: no error, no serialization.
                await tab.execute_script(  # type: ignore[attr-defined]
                    "return document.body.innerText.slice(0, 20);", return_by_value=True
                )
            counters = json.loads(
                (
                    await tab.execute_script(  # type: ignore[attr-defined]
                        "return JSON.stringify({ stealthCalls: window.__railwaitStealthCalls,"
                        " trapCalls: window.__dp.calls.length });",
                        return_by_value=True,
                    )
                )["result"]["result"]["value"]
            )
            assert counters == {"stealthCalls": 0, "trapCalls": 0}, counters

            await tab.execute_script(  # type: ignore[attr-defined]
                "throw new Error('dp-eval-t79b108be');", return_by_value=True
            )
            entries = json.loads(
                (
                    await tab.execute_script(  # type: ignore[attr-defined]
                        "return JSON.stringify(window.__dp.calls.filter(function (c) {"
                        " return c.msg === 'dp-eval-t79b108be'; }));",
                        return_by_value=True,
                    )
                )["result"]["result"]["value"]
            )
            assert entries, "wrapper must still delegate to the vendor trap"
            for entry in entries:
                assert entry["frames"] == [], entry

            after = json.loads(
                (
                    await tab.execute_script(  # type: ignore[attr-defined]
                        "return JSON.stringify({ stealthCalls: window.__railwaitStealthCalls,"
                        " samples: window.__railwaitStealthSamples });",
                        return_by_value=True,
                    )
                )["result"]["result"]["value"]
            )
            assert after["stealthCalls"] >= 1
            assert after["samples"], "diag probe must arm top-frame sampling"
            last = after["samples"][-1]
            assert last["after"] == [], last
            assert any(f["file"] == "" or f["eval"] for f in last["before"]), last
        finally:
            await lifecycle.close(raise_on_failure=False)
