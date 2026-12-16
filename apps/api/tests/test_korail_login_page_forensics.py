"""Page-layer login failure forensics keeps the t_fe9a7c4b reload evidence closed.

The deployed ``login_input_mismatch`` / ``page_load_failed`` aborts repeat ~29s
after the login tab became ready. These tests pin the evidence contract added
for that card: a "frame moved between input and submit" mock run must produce
one secret-free forensics line whose fields distinguish a historical reload, an
in-place input reset, and a redirect — while the login verdict itself and every
non-page-layer failure path stay byte-for-byte unchanged.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll import login_page_forensics as forensics
from rail_waitlist.korail_sidecar.pydoll.auth_contracts import KorailCredentialInput
from rail_waitlist.korail_sidecar.pydoll.login_click_observability import MODAL_DOM_PROBE_SCRIPT
from rail_waitlist.korail_sidecar.pydoll.login_driver import LOGIN_ENTRY_MAIN_URL

FORENSICS_MARKER = "KORAIL login page load forensics"
OBSERVATION_MARKER = "KORAIL login submission failure observation"

PAGE_PROBE_VALUE: dict[str, object] = {
    "url": "https://www.korail.com/ticket/login?embed=fixture-query-token#panel",
    "readyState": "complete",
    "navigationType": "reload",
    "redirectCount": 0,
    "documentAgeMs": 1250,
    "visibility": "hidden",
}
NAV_HISTORY_RESPONSE: dict[str, object] = {
    "result": {
        "currentIndex": 2,
        "entries": [
            {"url": "https://www.korail.com/", "transition": {"type": "typed"}},
            {"url": "https://www.korail.com/ticket/login", "transition": {"type": "navigation"}},
            {
                "url": "https://www.korail.com/ticket/login?embed=fixture-query-token",
                "transition": {"type": "reload"},
            },
        ],
    }
}
INPUT_PROBE_VALUE: dict[str, object] = {
    "handleConnected": False,
    "panelCount": 1,
    "freshCount": 1,
    "globalFreshCount": 1,
    "handleIsFreshInput": False,
    "freshValueLength": 0,
    "freshEmpty": True,
    "freshDisabled": False,
    "freshReadOnly": False,
    # Card t_f7be51dd: expected-vs-actual lengths and a positional count —
    # against a cleared field the mismatch count equals the expected length.
    "expectedLength": 15,
    "mismatchPositions": 15,
}


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput(
        login_id="fixture-account",
        password="fixture-password",
        version="credential-v1",
    )


def _forensics_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [row.getMessage() for row in caplog.records if FORENSICS_MARKER in row.getMessage()]


def _forensics_payload(line: str) -> Any:
    return json.loads(line.partition("payload=")[2])


def _is_modal_probe(command: dict[str, object]) -> bool:
    # Card t_a089ede3 (B3): the failure-time modal probe rides the same
    # observation seam right before the forensics block. The assertions below
    # keep their original forensics scope by excluding it; the modal marker's
    # own contract lives in the driver and observability-contract suites.
    params = command.get("params")
    return isinstance(params, dict) and params.get("expression") == MODAL_DOM_PROBE_SCRIPT


def _forensic_commands(commands: list[dict[str, object]]) -> list[dict[str, object]]:
    return [command for command in commands if not _is_modal_probe(command)]


def _session_with_forensics_tab(
    monkeypatch: pytest.MonkeyPatch,
    *,
    page_probe: object = PAGE_PROBE_VALUE,
    nav_history: object = NAV_HISTORY_RESPONSE,
    activation_visibility: str | None = "visible",
) -> tuple[_PydollSession, list[dict[str, object]]]:
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    session = _PydollSession(
        "https://www.korail.com/ticket/login",
        1000,
        True,
        humanized_login_input=False,
    )
    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> object:
        commands.append(command)
        if command.get("method") == "Runtime.evaluate":
            params = command.get("params")
            expression = params.get("expression") if isinstance(params, dict) else None
            if expression == forensics.VISIBILITY_PROBE_SOURCE:
                # The activation envelope re-reads visibility around each seam
                # call (card t_c49fbbe9 gates the POST on it): tests that walk
                # past the gate need a confirmed reading here, separate from the
                # failure-moment page probe value below.
                if activation_visibility is None:
                    return {"result": {"exceptionDetails": {"text": "fixture"}}}
                return {"result": {"result": {"value": {"visibility": activation_visibility}}}}
            return {"result": {"result": {"value": page_probe}}}
        if command.get("method") == "Page.getNavigationHistory":
            return nav_history
        return {"result": {}}

    session._tab = SimpleNamespace(
        _execute_command=execute_command,
        go_to=AsyncMock(),
        # pydoll returns the raw CDP response; the driver classifies it (t_c49fbbe9).
        bring_to_front=AsyncMock(return_value={"id": 1, "result": {}}),
        execute_script=AsyncMock(return_value={"result": {"result": {"value": None}}}),
    )
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    return session, commands


# ---------------------------------------------------------------------------
# capture plumbing: verdict preserved, commands passive, gating exact
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forensics_line_names_the_failing_stage_for_page_layer_abort(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, commands = _session_with_forensics_tab(monkeypatch)
    caplog.set_level("INFO")

    await session._login_driver._observe_submission_failure(
        BrowserSourceUnavailable("visible_control")
    )

    (line,) = _forensics_lines(caplog)
    assert line.startswith(f"{FORENSICS_MARKER} stage=visible_control")
    payload = _forensics_payload(line)
    assert payload["page"]["navigation_type"] == "reload"
    assert payload["page"]["document_reload_detected"] is True
    assert payload["page"]["ready_state"] == "complete"
    assert payload["page"]["visibility"] == "hidden"
    assert payload["navigation"]["has_reload_entry"] is True
    assert "capture_errors" not in payload
    # Passive reads only: no Page.enable, no event listener registration.
    # Card t_a089ede3: the failure-time modal probe rides the same observation
    # seam ahead of the forensics pair — exactly one reading per failed
    # attempt; the forensics scope below stays byte-for-byte the original.
    assert sum(1 for command in commands if _is_modal_probe(command)) == 1
    forensic_commands = _forensic_commands(commands)
    assert [command.get("method") for command in forensic_commands] == [
        "Runtime.evaluate",
        "Page.getNavigationHistory",
    ]
    params = forensic_commands[0]["params"]
    assert isinstance(params, dict)
    assert params["expression"] == forensics.PAGE_STATE_PROBE_SOURCE
    assert params["returnByValue"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "expect_forensics"),
    [
        pytest.param(None, True, id="no-owner-page-layer"),
        pytest.param("network", False, id="network-layer-stays-silent"),
        pytest.param("browser", False, id="browser-layer-stays-silent"),
    ],
)
async def test_forensics_fires_only_for_the_page_layer(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str | None,
    expect_forensics: bool,
) -> None:
    session, commands = _session_with_forensics_tab(monkeypatch)
    caplog.set_level("INFO")
    observed: Exception | None = None
    if kind is not None:
        name = "NavigationError" if kind == "network" else "ConnectionException"
        backend_error = type(name, (RuntimeError,), {"__module__": "pydoll.exceptions"})("fixture")
        raise_error = BrowserSourceUnavailable("login_main_navigate")
        raise_error.__cause__ = backend_error
        observed = raise_error

    await session._login_driver._observe_submission_failure(observed)

    assert bool(_forensics_lines(caplog)) is expect_forensics
    # Card t_a089ede3: every failed attempt carries exactly one modal reading,
    # on every layer — the forensics count below keeps its original scope.
    assert sum(1 for command in commands if _is_modal_probe(command)) == 1
    evaluate_calls = [
        c for c in _forensic_commands(commands) if c.get("method") == "Runtime.evaluate"
    ]
    assert len(evaluate_calls) == (1 if expect_forensics else 0)


@pytest.mark.asyncio
async def test_unreadable_page_degrades_to_closed_capture_error_tokens(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, _ = _session_with_forensics_tab(
        monkeypatch, page_probe={"result": {"exceptionDetails": {}}}, nav_history={"error": {}}
    )
    caplog.set_level("INFO")

    await session._login_driver._observe_submission_failure(None)

    (line,) = _forensics_lines(caplog)
    payload = _forensics_payload(line)
    assert payload["capture_errors"] == ["page_probe_unreadable", "nav_history_unreadable"]
    assert "page" not in payload and "navigation" not in payload


# ---------------------------------------------------------------------------
# the card scenario: the frame moved between input and submit
# ---------------------------------------------------------------------------


def _prepare_login_form(
    monkeypatch: pytest.MonkeyPatch,
    session: _PydollSession,
    identity_attestations: list[object],
) -> SimpleNamespace:
    method = SimpleNamespace(click=AsyncMock())
    submit = SimpleNamespace(click=AsyncMock())

    def attested_control(values: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            clear=AsyncMock(),
            type_text=AsyncMock(),
            execute_script=AsyncMock(
                side_effect=[{"result": {"result": {"value": value}}} for value in values]
            ),
        )

    identity = attested_control(identity_attestations)
    password = attested_control([True, True])
    monkeypatch.setattr(
        session, "_wait_for_unique_login_method_tab", AsyncMock(return_value=method)
    )
    monkeypatch.setattr(
        session, "_wait_for_login_controls", AsyncMock(return_value=(identity, password, submit))
    )
    monkeypatch.setattr(
        session._login_driver,
        "_find_login_controls",
        AsyncMock(return_value=(identity, password, submit)),
    )

    @asynccontextmanager
    async def observe():
        yield SimpleNamespace(arm=lambda: None)

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
    session._login_driver._random_uniform = lambda _low, _high: 0.0
    return submit


@pytest.mark.asyncio
async def test_frame_move_between_input_and_submit_logs_closed_reload_forensics(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The identity field attests empty (fresh form), then fails the post-input check
    # because the login document was reloaded underneath the driver. The probe
    # re-read reports a detached handle replaced by a fresh, empty input.
    session, commands = _session_with_forensics_tab(monkeypatch)
    # clear✓, value✗, probe=INPUT_PROBE_VALUE, re-clear-verify✗ → the
    # t_f7be51dd recovery stops at clear_failed; the gate rejects unchanged.
    submit = _prepare_login_form(monkeypatch, session, [True, False, INPUT_PROBE_VALUE, False])
    caplog.set_level("INFO")

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._login_driver.authenticate_in_place(_credential())

    assert captured.value.stage == "login_input_mismatch"
    submit.click.assert_not_awaited()
    assert session._login_driver._submission is None

    (line,) = _forensics_lines(caplog)
    assert line.startswith(f"{FORENSICS_MARKER} stage=login_input_mismatch")
    payload = _forensics_payload(line)
    page = payload["page"]
    assert page["url"] == {
        "url": "https://www.korail.com/ticket/login",
        "query_present": True,
        "fragment_present": True,
    }
    assert page["document_reload_detected"] is True
    assert page["document_age_ms"] == 1250
    history = payload["navigation"]
    assert history["transition_types"] == ["typed", "navigation", "reload"]
    assert history["reload_entry_count"] == 1
    assert history["current_index"] == 2
    assert history["current_url"]["url"] == "https://www.korail.com/ticket/login"
    assert history["current_url"]["query_present"] is True
    attestation = payload["input"]
    assert attestation["failure_mode"] == "attestation_false"
    assert attestation["stage"] == "login_input_mismatch"
    assert attestation["selector"] == _credential().login_method.identity_selector
    probe = attestation["probe"]
    assert probe["handle_connected"] is False
    assert probe["handle_is_fresh_input"] is False
    assert probe["fresh_count"] == 1
    assert probe["fresh_value_length"] == 0
    assert probe["fresh_empty"] is True
    # Card t_f7be51dd: the payload compares lengths without exposing values,
    # and the one-retype outcome rides in the same evidence block.
    assert probe["expected_value_length"] == 15
    assert probe["mismatch_position_count"] == 15
    assert attestation["retype"] == {"attempted": True, "outcome": "clear_failed"}

    # The forensics line follows the existing failure observation line, in order.
    messages = [row.getMessage() for row in caplog.records]
    observation_at = next(
        index for index, message in enumerate(messages) if OBSERVATION_MARKER in message
    )
    forensics_at = next(
        index for index, message in enumerate(messages) if FORENSICS_MARKER in message
    )
    assert observation_at < forensics_at
    assert "failure_layer=page_load_failed" in messages[observation_at]

    # Secret-free: no query token and no credential material crossed the boundary.
    assert "fixture-query-token" not in line
    assert _credential().password not in line
    assert _credential().login_id not in line

    # One bounded page probe, issued after the verdict, alongside the history
    # read. Card t_f1dcf1fe adds the activation envelope first: two visibility
    # re-reads per activation point, all of them before this failure pair.
    # Card t_a089ede3: exclude the failure-time modal probe so the forensics
    # sequence assertions below keep their original scope.
    forensic_commands = _forensic_commands(commands)
    assert [command.get("method") for command in forensic_commands] == [
        "Runtime.evaluate",
        "Runtime.evaluate",
        "Runtime.evaluate",
        "Runtime.evaluate",
        "Runtime.evaluate",
        "Page.getNavigationHistory",
    ]
    expressions: list[str] = []
    for command in forensic_commands:
        if command.get("method") != "Runtime.evaluate":
            continue
        params = command["params"]
        assert isinstance(params, dict)
        expressions.append(str(params["expression"]))
    assert expressions[:4] == [forensics.VISIBILITY_PROBE_SOURCE] * 4
    assert expressions[4] == forensics.PAGE_STATE_PROBE_SOURCE


@pytest.mark.asyncio
async def test_dead_input_context_is_recorded_as_evaluation_error_without_probing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A full reload destroys the execution context: the attestation itself raises.
    # That failure shape is recorded, and no element probe is attempted on the dead
    # handle (the page-level capture carries the reload evidence instead).
    session, commands = _session_with_forensics_tab(monkeypatch)
    dead_handle = SimpleNamespace(execute_script=AsyncMock(side_effect=LookupError()))
    caplog.set_level("INFO")

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._login_driver._require_input_value(
            dead_handle, "input#id[name='id']", "fixture-account", "login_input_mismatch"
        )

    assert captured.value.stage == "login_input_mismatch"
    assert dead_handle.execute_script.await_count == 1

    await session._login_driver._observe_submission_failure(captured.value)

    (line,) = _forensics_lines(caplog)
    payload = _forensics_payload(line)
    attestation = payload["input"]
    assert attestation == {
        "failure_mode": "evaluation_error",
        "stage": "login_input_mismatch",
    }
    # Card t_a089ede3: exactly one modal reading precedes the forensics pair.
    assert sum(1 for command in commands if _is_modal_probe(command)) == 1
    assert [command.get("method") for command in _forensic_commands(commands)] == [
        "Runtime.evaluate",
        "Page.getNavigationHistory",
    ]


# ---------------------------------------------------------------------------
# parser contracts (closed output, fail-closed on drift)
# ---------------------------------------------------------------------------


def test_page_probe_parser_keeps_only_closed_fields() -> None:
    parsed = forensics.parse_page_probe({"result": {"result": {"value": PAGE_PROBE_VALUE}}})
    assert parsed == {
        "url": {
            "url": "https://www.korail.com/ticket/login",
            "query_present": True,
            "fragment_present": True,
        },
        "ready_state": "complete",
        "navigation_type": "reload",
        "document_reload_detected": True,
        "document_age_ms": 1250,
        "visibility": "hidden",
        "redirect_count": 0,
    }


@pytest.mark.parametrize(
    ("value", "dropped_keys"),
    [
        pytest.param(
            {
                "readyState": "complete",
                "navigationType": "https://evil.invalid/x",
                "documentAgeMs": "10",
            },
            {"navigation_type", "document_age_ms", "document_reload_detected"},
            id="typed-field-drift",
        ),
        pytest.param(
            {"readyState": "complete-with-user:fixture-account", "visibility": "hidden;이름"},
            {"ready_state", "visibility"},
            id="free-text-drift",
        ),
        pytest.param(
            {"url": "jar:file:///x!/", "documentAgeMs": -5},
            {"url", "document_age_ms"},
            id="scheme-and-range",
        ),
    ],
)
def test_page_probe_parser_drops_unvalidated_fields(
    value: dict[str, object], dropped_keys: set[str]
) -> None:
    parsed = forensics.parse_page_probe({"result": {"result": {"value": value}}})
    assert parsed is not None
    assert dropped_keys.isdisjoint(parsed)


def test_url_sanitizer_removes_userinfo_query_and_long_paths() -> None:
    long_path = "/ticket/login" + "/x" * 500
    sanitized = forensics.sanitize_page_url(
        f"https://user:fixture-secret@www.korail.com:443{long_path}?token=fixture-secret#frag"
    )
    assert sanitized == {
        "url": "https://www.korail.com" + long_path[:200],
        "query_present": True,
        "fragment_present": True,
    }
    assert forensics.sanitize_page_url("ftp://www.korail.com/ticket/login") is None
    assert forensics.sanitize_page_url("https:///ticket/login") is None
    assert forensics.sanitize_page_url("https://www.korail.com/" + "y" * 8192) is None


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        pytest.param(
            NAV_HISTORY_RESPONSE, {"reload_entry_count": 1, "has_reload_entry": True}, id="reload"
        ),
        pytest.param(
            {
                "result": {
                    "currentIndex": 1,
                    "entries": [
                        {"url": "https://www.korail.com/", "transition": {"type": "link"}},
                        {
                            "url": "https://www.korail.com/ticket/login",
                            "transition": {"type": "typed"},
                        },
                    ],
                }
            },
            {"reload_entry_count": 0, "has_reload_entry": False},
            id="no-reload",
        ),
        pytest.param(
            {
                "result": {
                    "currentIndex": 0,
                    "entries": [{"url": "https://www.korail.com/", "title": "코레일"}],
                }
            },
            {"transition_types": ["unknown"]},
            id="legacy-entry-without-transition",
        ),
    ],
)
def test_navigation_history_parser_is_closed(
    response: dict[str, object], expected: dict[str, object]
) -> None:
    parsed = forensics.parse_navigation_history(response)
    assert parsed is not None
    for key, value in expected.items():
        assert parsed[key] == value
    assert "fixture-query-token" not in json.dumps(parsed)


def test_navigation_history_parser_fails_closed() -> None:
    assert forensics.parse_navigation_history({"result": {}}) is None
    assert forensics.parse_navigation_history({"result": {"entries": []}}) is None
    assert forensics.parse_navigation_history(None) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"visibility": "hidden"}, "hidden"),
        ({"visibility": "visible"}, "visible"),
        ({"visibility": "prerender"}, "prerender"),
        ({"visibility": "hidden", "extra": "fixture"}, "hidden"),
        ({}, None),
        ({"visibility": "punched"}, None),
        ({"visibility": 7}, None),
        ("hidden", None),
    ],
)
def test_visibility_probe_parser_accepts_only_closed_states(
    value: object, expected: str | None
) -> None:
    # t_f1dcf1fe: the activation evidence may only speak the closed visibility
    # states; every other shape reports "no reading" instead of a guess.
    assert forensics.parse_visibility_probe({"result": {"result": {"value": value}}}) == expected


def test_visibility_probe_parser_fails_closed() -> None:
    assert forensics.parse_visibility_probe(None) is None
    assert forensics.parse_visibility_probe({}) is None
    assert forensics.parse_visibility_probe({"result": {"exceptionDetails": {}}}) is None


@pytest.mark.parametrize(
    "response",
    [
        # A CDP error response with a value still riding along is unreadable
        # evidence (card t_c49fbbe9): the state was not successfully measured.
        {
            "id": 1,
            "error": {"code": -32000, "message": "fixture-error"},
            "result": {"result": {"value": {"visibility": "hidden"}}},
        },
        {"id": 1, "error": {"code": -32601, "message": "fixture-error"}},
        {"id": 1, "error": {}},
        # exceptionDetails inside the Runtime.evaluate result, with a value.
        {
            "result": {
                "exceptionDetails": {"text": "fixture"},
                "result": {"value": {"visibility": "visible"}},
            }
        },
        {"result": {"exceptionDetails": {}, "result": {"value": {"visibility": "visible"}}}},
        # exceptionDetails at the top level of the response.
        {
            "exceptionDetails": {"text": "fixture"},
            "result": {"result": {"value": {"visibility": "hidden"}}},
        },
    ],
)
def test_visibility_probe_parser_rejects_error_bearing_responses_even_with_a_value(
    response: dict[str, object],
) -> None:
    assert forensics.parse_visibility_probe(response) is None


@pytest.mark.asyncio
async def test_measure_page_visibility_returns_none_for_error_response_with_a_value() -> None:
    async def errored(command: dict[str, object]) -> object:
        return {
            "id": 3,
            "error": {"code": -32000, "message": "fixture-error"},
            "result": {"result": {"value": {"visibility": "visible"}}},
        }

    assert await forensics.measure_page_visibility(errored) is None


@pytest.mark.asyncio
async def test_measure_page_visibility_sends_one_closed_probe_and_never_raises() -> None:
    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"result": {"value": {"visibility": "hidden"}}}}

    assert await forensics.measure_page_visibility(execute) == "hidden"
    assert commands == [
        {
            "method": "Runtime.evaluate",
            "params": {
                "expression": forensics.VISIBILITY_PROBE_SOURCE,
                "returnByValue": True,
            },
        }
    ]

    async def detached(command: dict[str, object]) -> object:
        raise LookupError("fixture-detached")

    assert await forensics.measure_page_visibility(detached) is None

    async def garbage(command: dict[str, object]) -> object:
        return {"result": {"exceptionDetails": {}}}

    assert await forensics.measure_page_visibility(garbage) is None


def test_input_probe_parser_keeps_lengths_and_flags_only() -> None:
    parsed = forensics.parse_input_probe({"result": {"result": {"value": INPUT_PROBE_VALUE}}})
    assert parsed == {
        "handle_connected": False,
        "panel_count": 1,
        "fresh_count": 1,
        "global_fresh_count": 1,
        "handle_is_fresh_input": False,
        "fresh_value_length": 0,
        "fresh_empty": True,
        "fresh_disabled": False,
        "fresh_read_only": False,
        "expected_value_length": 15,
        "mismatch_position_count": 15,
    }
    # A password-shaped value never reaches the parser boundary at all.
    assert (
        forensics.parse_input_probe(
            {"result": {"result": {"value": {"freshValueLength": "fixture-secret-8"}}}}
        )
        == {}
    )


def test_input_probe_parser_validates_the_t_f7be51dd_numeric_fields() -> None:
    # Card t_f7be51dd: expected-vs-actual lengths and the positional count are
    # counts, fail-closed like every other field — booleans, negatives, text
    # and out-of-range numbers are dropped, not coerced.
    assert forensics.parse_input_probe(
        {
            "result": {
                "result": {
                    "value": {
                        "expectedLength": 10,
                        "mismatchPositions": 1,
                    }
                }
            }
        }
    ) == {"expected_value_length": 10, "mismatch_position_count": 1}
    assert forensics.parse_input_probe(
        {"result": {"result": {"value": {"expectedLength": True, "mismatchPositions": 0.5}}}}
    ) == {"mismatch_position_count": 0}
    assert (
        forensics.parse_input_probe(
            {
                "result": {
                    "result": {
                        "value": {
                            "expectedLength": -1,
                            "mismatchPositions": 257,
                        }
                    }
                }
            }
        )
        == {}
    )


def test_probe_scripts_are_closed_literals() -> None:
    # The probe sources are part of the evidence contract: one evaluate, fixed text.
    assert "freshValueLength" in forensics.INPUT_STATE_PROBE_SOURCE
    assert "password" not in forensics.INPUT_STATE_PROBE_SOURCE
    assert "cookie" not in forensics.PAGE_STATE_PROBE_SOURCE.lower()
    assert "localStorage" not in forensics.PAGE_STATE_PROBE_SOURCE
    # t_f1dcf1fe: the activation re-read reports exactly one field.
    assert "visibilityState" in forensics.VISIBILITY_PROBE_SOURCE
    assert forensics.VISIBILITY_PROBE_SOURCE.count("out.") == 1
    assert "cookie" not in forensics.VISIBILITY_PROBE_SOURCE.lower()
    assert "value" not in forensics.VISIBILITY_PROBE_SOURCE.lower()
    assert Path(forensics.__file__).name == "login_page_forensics.py"


@pytest.mark.asyncio
async def test_journal_reports_our_issued_navigations_against_the_page_history(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Lead steering t_fe9a7c4b (t_81565dc5): the ~29s abort is not a DynaPath reload,
    # so the log must answer whether WE moved the frame. The journal carries every
    # go_to this driver issued, sanitized and aged against the capture moment — here
    # the login-page goto sits at ~29.5s before the failure, matching the production
    # signature that the forensics was built to attribute.
    session, _commands = _session_with_forensics_tab(monkeypatch)
    clock = {"now": 100.0}
    driver = session._login_driver
    driver._evidence_monotonic = lambda: clock["now"]
    pacing_ticks: list[float] = []
    driver._monotonic = lambda: pacing_ticks.append(1.0) or 1.0
    driver._journal_navigation("login_main_navigate", LOGIN_ENTRY_MAIN_URL)
    clock["now"] = 108.25
    driver._journal_navigation(
        "login_page_navigate", "https://www.korail.com/ticket/login?dp=fixture-nav-token"
    )
    # Journaling must never consume the injected pacing clock: existing fixtures
    # calibrate their wait loops on its exact call sequence.
    assert pacing_ticks == []
    clock["now"] = 137.75
    caplog.set_level("INFO")

    await driver._observe_submission_failure(BrowserSourceUnavailable("login_input_mismatch"))

    (line,) = _forensics_lines(caplog)
    assert _forensics_payload(line)["issued_by_us"] == [
        {
            "label": "login_main_navigate",
            "url": {
                "url": "https://www.korail.com/",
                "query_present": False,
                "fragment_present": False,
            },
            "age_ms": 37750,
        },
        {
            "label": "login_page_navigate",
            "url": {
                "url": "https://www.korail.com/ticket/login",
                "query_present": True,
                "fragment_present": False,
            },
            "age_ms": 29500,
        },
    ]
    assert "fixture-nav-token" not in line
    assert "dp=" not in line  # query text never crosses into the log line.


@pytest.mark.asyncio
async def test_journal_is_reported_empty_when_the_failure_preceded_our_navigation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An empty journal next to a non-empty navigation history is itself the evidence
    # that the observed frame moves came from the page, not from this driver.
    session, _commands = _session_with_forensics_tab(monkeypatch)
    caplog.set_level("INFO")

    await session._login_driver._observe_submission_failure(
        BrowserSourceUnavailable("visible_control")
    )

    (line,) = _forensics_lines(caplog)
    payload = _forensics_payload(line)
    assert payload["issued_by_us"] == []
    assert payload["navigation"]["entry_count"] >= 1


@pytest.mark.asyncio
async def test_journal_reports_only_the_most_recent_ten_issued_navigations(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, _commands = _session_with_forensics_tab(monkeypatch)
    driver = session._login_driver
    for index in range(12):
        driver._journal_navigation("login_return_search", f"https://www.korail.com/p{index}")
    caplog.set_level("INFO")

    await driver._observe_submission_failure(BrowserSourceUnavailable("visible_control"))

    (line,) = _forensics_lines(caplog)
    issued = _forensics_payload(line)["issued_by_us"]
    assert len(issued) == 10
    assert issued[0]["url"]["url"] == "https://www.korail.com/p2"
    assert issued[-1]["url"]["url"] == "https://www.korail.com/p11"
