"""Offline contracts for opt-in login diagnostics and the retired document-start switch."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

import pytest

from rail_waitlist.korail_sidecar.pydoll.cdp_stealth import (
    LOGIN_DIAG_ENV,
    STACK_TRACE_STEALTH_SOURCE,
    capture_stack_stealth_evidence,
    parse_stealth_probe_payload,
    stack_stealth_probe_source,
)


class RecordingLogger:
    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.infos: list[str] = []

    def warning(self, message: str, *args: object) -> None:
        self.warnings.append(message if not args else message % args)

    def info(self, message: str, *args: object) -> None:
        self.infos.append(message if not args else message % args)


def run(coro: Awaitable[object]) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def as_logger(logger: RecordingLogger) -> Any:
    return logger


@pytest.fixture(autouse=True)
def _default_diag_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(LOGIN_DIAG_ENV, raising=False)


def test_retired_document_start_switch_is_not_forwarded_or_advertised() -> None:
    root = Path(__file__).resolve().parents[3]
    for name in ("compose.yml", ".env.example"):
        assert "KORAIL_BROWSER_CDP_STEALTH" not in (root / name).read_text(encoding="utf-8")


def test_compose_delivers_login_diag_switch_to_the_browser_adapter() -> None:
    # Same whitelist argument as above (card t_79b108be): the diagnosis switch is
    # only real if compose actually forwards it to the adapter process.
    repo_root = Path(__file__).resolve().parents[3]
    compose = (repo_root / "compose.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
    adapter_section = compose.split("\n  korail-browser-adapter:\n", 1)[1]
    assert 'KORAIL_BROWSER_LOGIN_DIAG: "${KORAIL_BROWSER_LOGIN_DIAG:-false}"' in adapter_section
    example = (repo_root / ".env.example").read_text(encoding="utf-8")
    assert "KORAIL_BROWSER_LOGIN_DIAG" in example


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
