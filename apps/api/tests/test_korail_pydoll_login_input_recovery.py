"""Credential-field input recovery: per-field value gate with exactly one retype.

Deployed evidence (2026-12-01 03:44, deploy 4a2f5b3, card t_f7be51dd): after the
tab-activation fix (t_f1dcf1fe) kept ``visibilityState=visible`` across typing,
``login_input_mismatch`` STILL returned — but shaped differently:
``fresh_value_length=9`` for the 10-digit membership number with
``handle_is_fresh_input=true``. That is neither a re-render (would be length 0)
nor a wrong selector: a keystroke was lost while the vendor ``humanize`` path
(``_type_text_humanized``, 2% injected typos with backspace recovery) was
correcting itself. The password field never reached the gate, so its lengths
were never even captured.

These tests pin the recovery contract for card t_f7be51dd:

* after typing, each credential field is attested separately; on mismatch the
  forensics payload carries expected-vs-actual lengths, and for the identity
  field only a positional mismatch count (raw values never cross the boundary);
* mismatch clears THAT field once and re-types it once through the same input
  layer — never a resubmit: stage codes, the value gate, and the submission
  policy stay unchanged;
* if the retype still mismatches the pre-existing fail-closed behavior stands
  (``login_input_mismatch`` raises, no credential POST, observer closed);
* a recovered field leaves no stale forensics behind and types exactly twice.
"""

from __future__ import annotations

import inspect
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import KorailCredentialInput, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll import login_driver as login_driver_module
from rail_waitlist.korail_sidecar.pydoll import login_page_forensics as forensics_module

RETYPE_MARKER = "KORAIL login input retype"
ATTESTATION_SCRIPT_MARK = "this.value === expected"
PROBE_SCRIPT_MARK = "handleConnected"

IDENTITY = "0123456789"  # deployed shape: 10-digit 회원번호
PASSWORD = "fixture-password"


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput(IDENTITY, PASSWORD, "v4")


class CredentialFieldModel:
    """Faithful input model: attestation JS + input-state probe + clear/type."""

    def __init__(
        self,
        selector: str,
        events: list[str],
        label: str,
        *,
        drop_last_on_call: int | None = None,
        always_drop_last: bool = False,
        clear_empties: bool = True,
    ) -> None:
        self.selector = selector
        self.value = ""
        self.events = events
        self.label = label
        # Card t_e12aa556: the observation boundary routes the passive
        # pre-click re-attestation through this raw capability contract.
        self._object_id = f"scripted-field-{label}"
        self.type_calls = 0
        self.clear_calls = 0
        self.attestations: list[bool] = []
        self._drop_last_on_call = drop_last_on_call
        self._always_drop_last = always_drop_last
        self._clear_empties = clear_empties

    async def type_text(self, text: str, **_kwargs: object) -> None:
        self.type_calls += 1
        self.events.append(f"type:{self.label}")
        drop = self._always_drop_last or self.type_calls == self._drop_last_on_call
        self.value += text[:-1] if drop and len(text) > 1 else text

    async def clear(self) -> None:
        self.clear_calls += 1
        self.events.append(f"clear:{self.label}")
        if self._clear_empties:
            self.value = ""

    async def execute_script(
        self,
        script: str,
        *,
        arguments: list[dict[str, str]],
        return_by_value: bool,
    ) -> dict[str, object]:
        assert return_by_value is True
        if PROBE_SCRIPT_MARK in script:
            # Card t_f7be51dd: the input-state probe must receive the expected
            # value alongside the selector so lengths/mismatches can be computed
            # in-page (numbers return; raw text never does).
            assert len(arguments) == 2
            selector, expected = (argument["value"] for argument in arguments)
            assert selector == self.selector
            actual = self.value
            mismatches = sum(
                1
                for index in range(max(len(actual), len(expected)))
                if actual[index : index + 1] != expected[index : index + 1]
            )
            self.events.append(f"probe:{self.label}")
            return {
                "result": {
                    "result": {
                        "value": {
                            "handleConnected": True,
                            "handleIsFreshInput": True,
                            "panelCount": 1,
                            "freshCount": 1,
                            "globalFreshCount": 1,
                            "freshValueLength": len(actual),
                            "freshEmpty": len(actual) == 0,
                            "freshDisabled": False,
                            "freshReadOnly": False,
                            "expectedLength": len(expected),
                            "mismatchPositions": mismatches,
                        }
                    }
                }
            }
        assert ATTESTATION_SCRIPT_MARK in script
        assert len(arguments) == 2
        selector, expected = (argument["value"] for argument in arguments)
        valid = selector == self.selector and self.value == expected
        self.attestations.append(valid)
        self.events.append(f"attest:{self.label}")
        return {"result": {"result": {"value": valid}}}

    def _resolve_routing(self) -> tuple[None, None]:
        return (None, None)

    async def _execute_command(self, command: dict[str, object]) -> dict[str, object]:
        # Card t_e12aa556: the passive pre-click re-attestation rides the
        # cleanup-safe raw route; delegating into the SAME scripted responder
        # keeps the recorded attestation order and verdicts byte-identical to
        # the vendor wrapper path these tests were written against.
        params = command["params"]
        assert isinstance(params, dict)
        declaration = params["functionDeclaration"]
        arguments = params["arguments"]
        assert isinstance(declaration, str) and isinstance(arguments, list)
        return await self.execute_script(declaration, arguments=arguments, return_by_value=True)


class ActivationTab:
    """Minimal tab seam: bring_to_front plus a stable ``visible`` reading."""

    def __init__(self) -> None:
        self.bring_to_front_calls = 0

    async def bring_to_front(self) -> None:
        self.bring_to_front_calls += 1

    async def _execute_command(self, command: dict[str, object]) -> dict[str, object]:
        assert command["method"] == "Runtime.evaluate"
        return {"result": {"result": {"value": {"visibility": "visible"}}}}


def make_owner_port(
    identity: CredentialFieldModel,
    password: CredentialFieldModel,
    events: list[str],
) -> SimpleNamespace:
    """Owner-path input port: real key events modeled as value writes.

    The first identity keystroke run drops the last character (the deployed
    one-lost-char shape); everything else lands complete.
    """

    routes: dict[int, tuple[str, CredentialFieldModel]] = {
        id(identity): ("identity", identity),
        id(password): ("password", password),
    }
    type_counts: dict[str, int] = {}

    async def type_text(element: object, text: str) -> None:
        label, model = routes[id(element)]
        type_counts[label] = type_counts.get(label, 0) + 1
        events.append(f"type:{label}")
        drop = label == "identity" and type_counts[label] == 1
        model.value += text[:-1] if drop and len(text) > 1 else text

    async def clear_field(element: object) -> None:
        label, model = routes[id(element)]
        events.append(f"owner_clear:{label}")
        model.value = ""

    async def move_and_click(element: object) -> None:
        events.append("owner_click")

    return SimpleNamespace(
        type_text=type_text, clear_field=clear_field, move_and_click=move_and_click
    )


def prepare(
    monkeypatch: pytest.MonkeyPatch,
    events: list[str],
    identity: CredentialFieldModel,
    password: CredentialFieldModel,
    *,
    owner_port: SimpleNamespace | None = None,
) -> _PydollSession:
    """Login form with modelled inputs; vendor path unless an owner port is given."""

    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    session = _PydollSession(
        "https://www.korail.com/ticket/login", 1000, True, humanized_login_input=False
    )
    session._tab = ActivationTab()
    if owner_port is not None:
        monkeypatch.setattr(session._login_driver, "_credential_input", owner_port)
    submit = SimpleNamespace(
        click=AsyncMock(side_effect=lambda **_kwargs: events.append("click_submit"))
    )
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(
        session,
        "_wait_for_unique_login_method_tab",
        AsyncMock(return_value=SimpleNamespace(click=AsyncMock())),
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
    async def observe() -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(arm=lambda: None)

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
    session._login_driver._random_uniform = lambda _low, _high: 0.0
    return session


def _identity_model(events: list[str], **kwargs: object) -> CredentialFieldModel:
    return CredentialFieldModel(
        _credential().login_method.identity_selector,
        events,
        "identity",
        **kwargs,  # type: ignore[arg-type]
    )


def _password_model(events: list[str], **kwargs: object) -> CredentialFieldModel:
    return CredentialFieldModel(
        "input#password[name='password'][type='password']",
        events,
        "password",
        **kwargs,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# deployed shape: one character lost → clear that field → retype → pass
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_single_dropped_character_is_cleared_and_retyped_once_then_submits(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    identity = _identity_model(events, drop_last_on_call=1)
    password = _password_model(events)
    session = prepare(monkeypatch, events, identity, password)

    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    # The identity field was typed, attested false, cleared, typed once more.
    assert identity.type_calls == 2
    assert identity.clear_calls == 1
    # The fifth attestation is the observation-only pre-click re-attestation
    # from card t_6af54778 (P1-1); the recovery verdict is unchanged.
    assert identity.attestations == [True, False, True, True, True]
    # The password field never entered recovery.
    assert password.type_calls == 1
    assert password.clear_calls == 0
    assert events.count("clear:identity") == 1
    # Recovery is not a resubmit: the credential POST was clicked exactly once,
    # after the recovered value.
    assert events[-1] == "click_submit"
    assert events.count("click_submit") == 1
    # A recovered attempt leaves no stale input forensics behind.
    assert session._login_driver._pending_input_forensics is None
    # One more tab activation guards the re-typed value gate, self-evidenced.
    stages = [row["stage"] for row in session._login_driver._tab_activation_observations]
    assert stages == ["pre_control_scan", "pre_value_attestation", "pre_retype_attestation"]
    retype_lines = [
        record.getMessage() for record in caplog.records if RETYPE_MARKER in record.getMessage()
    ]
    assert retype_lines == [f"{RETYPE_MARKER} field=identity outcome=recovered"]


@pytest.mark.asyncio
async def test_owner_path_recovery_clears_through_the_owner_and_never_vendor_clear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    identity = _identity_model(events)
    password = _password_model(events)
    owner = make_owner_port(identity, password, events)
    session = prepare(monkeypatch, events, identity, password, owner_port=owner)

    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    assert events.count("type:identity") == 2
    assert events.count("owner_clear:identity") == 1
    # The vendor element.clear() is never called while the owner input port is
    # installed: clearing goes through the same raw-CDP signature as typing.
    assert identity.clear_calls == 0
    assert "owner_click" in events
    assert events.count("click_submit") == 0


# ---------------------------------------------------------------------------
# retype still mismatches → the pre-existing fail-closed gate stands
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_still_mismatch_after_retype_fails_closed_without_credential_post(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    identity = _identity_model(events, always_drop_last=True)
    password = _password_model(events)
    session = prepare(monkeypatch, events, identity, password)

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    assert captured.value.stage == "login_input_mismatch"
    assert identity.type_calls == 2  # never more than one retype
    assert identity.clear_calls == 1
    assert events.count("click_submit") == 0
    assert session._login_driver._submission is None

    pending = session._login_driver._pending_input_forensics
    assert isinstance(pending, dict)
    assert pending["failure_mode"] == "attestation_false"
    assert pending["stage"] == "login_input_mismatch"
    assert pending["retype"] == {"attempted": True, "outcome": "still_mismatch"}
    # Expected-vs-actual lengths plus, for the identity field, a positional
    # mismatch count: the deployed 9-of-10 shape is visible without any raw id.
    probe = pending["probe"]
    assert isinstance(probe, dict)
    assert probe["expected_value_length"] == len(IDENTITY)
    assert probe["fresh_value_length"] == len(IDENTITY) - 1
    assert probe["mismatch_position_count"] == 1
    retype_lines = [
        record.getMessage() for record in caplog.records if RETYPE_MARKER in record.getMessage()
    ]
    assert retype_lines == [f"{RETYPE_MARKER} field=identity outcome=still_mismatch"]


@pytest.mark.asyncio
async def test_clear_that_never_empties_reports_clear_failed_and_never_retetypes(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    identity = _identity_model(events, drop_last_on_call=1, clear_empties=False)
    password = _password_model(events)
    session = prepare(monkeypatch, events, identity, password)

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    assert captured.value.stage == "login_input_mismatch"
    assert identity.type_calls == 1  # the field never reached a retype
    assert identity.clear_calls == 1
    assert events.count("click_submit") == 0
    pending = session._login_driver._pending_input_forensics
    assert isinstance(pending, dict)
    assert pending["retype"] == {"attempted": True, "outcome": "clear_failed"}
    # No activation was spent on a retype that never happened.
    stages = [row["stage"] for row in session._login_driver._tab_activation_observations]
    assert stages == ["pre_control_scan", "pre_value_attestation"]
    retype_lines = [
        record.getMessage() for record in caplog.records if RETYPE_MARKER in record.getMessage()
    ]
    assert retype_lines == [f"{RETYPE_MARKER} field=identity outcome=clear_failed"]


# ---------------------------------------------------------------------------
# password: lengths are captured, positions are identity-only, raw never leaks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_password_mismatch_captures_lengths_only_and_never_exposes_the_secret(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    identity = _identity_model(events)
    password = _password_model(events, always_drop_last=True)
    session = prepare(monkeypatch, events, identity, password)

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._login_driver.authenticate_in_place(_credential())

    assert captured.value.stage == "login_input_mismatch"
    assert password.type_calls == 2
    assert password.clear_calls == 1
    assert events.count("click_submit") == 0

    lines = [
        record.getMessage()
        for record in caplog.records
        if "KORAIL login page load forensics" in record.getMessage()
    ]
    assert len(lines) == 1
    payload = json.loads(lines[0].split("payload=", 1)[1])
    attestation = payload["input"]
    assert attestation["selector"] == password.selector
    probe = attestation["probe"]
    # Lengths only: the password field reports expected-vs-actual length, and
    # the positional mismatch count is identity-only per the card.
    assert probe["expected_value_length"] == len(PASSWORD)
    assert probe["fresh_value_length"] == len(PASSWORD) - 1
    assert "mismatch_position_count" not in probe
    assert attestation["retype"] == {"attempted": True, "outcome": "still_mismatch"}
    joined = "\n".join(lines) + "\n".join(
        record.getMessage() for record in caplog.records if RETYPE_MARKER in record.getMessage()
    )
    assert PASSWORD not in joined
    assert IDENTITY not in joined


@pytest.mark.asyncio
async def test_identity_mismatch_forwards_position_count_into_page_forensics(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    identity = _identity_model(events, always_drop_last=True)
    password = _password_model(events)
    session = prepare(monkeypatch, events, identity, password)

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._login_driver.authenticate_in_place(_credential())

    assert captured.value.stage == "login_input_mismatch"
    lines = [
        record.getMessage()
        for record in caplog.records
        if "KORAIL login page load forensics" in record.getMessage()
    ]
    (line,) = lines
    payload = json.loads(line.split("payload=", 1)[1])
    probe = payload["input"]["probe"]
    assert probe["expected_value_length"] == 10
    assert probe["fresh_value_length"] == 9
    assert probe["mismatch_position_count"] == 1
    assert IDENTITY not in line


# ---------------------------------------------------------------------------
# contract pinning: the recovery stays inside the code-owned boundary
# ---------------------------------------------------------------------------


def test_recovery_port_requires_a_clear_method_and_keeps_stage_codes_closed() -> None:
    driver_source = inspect.getsource(login_driver_module)
    forensics_source = inspect.getsource(forensics_module)
    # The input port gained exactly one member: clearing the field through the
    # same owner that types it (raw-CDP clear for the owner path).
    assert "async def clear_field" in driver_source
    # Recovery introduces no new failure stage code: it reuses the existing
    # login_{identity,password}_clear/_input stages and the login_input_mismatch
    # gate, so downstream consumers of stage codes are untouched.
    for token in ("login_retype", "retype_failed"):
        assert token not in driver_source
        assert token not in forensics_source
    # Evidence-only payload growth: lengths and positional counts, never text.
    assert "expectedLength" in forensics_source
    assert "mismatchPositions" in forensics_source
