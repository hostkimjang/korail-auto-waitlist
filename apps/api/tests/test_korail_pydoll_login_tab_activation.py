"""Login tab activation contract: activate the tab before touching the form.

Deployed evidence (2026-12-01, cards t_fe9a7c4b → t_f1dcf1fe): the prewarm-login
failure showed ``page.visibility=hidden`` with ``input.failure_mode=
attestation_false`` and ``fresh_value_length=0`` — the login tab was backgrounded,
the SPA re-rendered the credential form, and the typed value was gone before the
value attestation. The adapter had no activation call at all. These tests pin the
closed contract that fixes it:

* exactly one pydoll ``Tab.bring_to_front`` activation before the control scan
  and one more immediately before the value attestation, ordering included;
* every attempt self-evidences (fixed outcome token + visibility re-reads before
  and after), and the attempt set is merged into the page-layer forensics payload;
* activation failure never introduces a stage code, never re-types, never retries:
  the existing attestation keeps failing closed with its previous stage;
* the composition uses pydoll's public method and the driver re-implements no
  raw ``Page.bringToFront``/``Target.activateTarget`` CDP of its own.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import rail_waitlist.korail_pydoll_browser as browser_module
from rail_waitlist.korail_pydoll_browser import KorailCredentialInput, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll import login_driver as login_driver_module
from rail_waitlist.korail_sidecar.pydoll import login_page_forensics as forensics_module

FORENSICS_MARKER = "KORAIL login page load forensics"
ACTIVATION_MARKER = "KORAIL login tab activation observation"
ACTIVATION_STAGES = ["pre_control_scan", "pre_value_attestation"]


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput("fixture-id", "fixture-password", "v4")


class ActivationTab:
    """Fake pydoll tab: public bring_to_front + canned visibility readings."""

    def __init__(
        self,
        events: list[str],
        visibility_states: list[str | None] | None = None,
        *,
        activation_error: Exception | None = None,
    ) -> None:
        self.events = events
        self.bring_to_front_calls = 0
        self.commands: list[dict[str, object]] = []
        self._visibility_states = list(visibility_states or [])
        self._activation_error = activation_error

    async def bring_to_front(self) -> None:
        self.bring_to_front_calls += 1
        self.events.append("activate")
        if self._activation_error is not None:
            raise self._activation_error

    async def _execute_command(self, command: dict[str, object]) -> dict[str, object]:
        self.commands.append(command)
        if self._visibility_states:
            state = self._visibility_states.pop(0)
        else:
            state = "visible"
        if state is None:
            return {"result": {"exceptionDetails": {"text": "fixture"}}}
        return {"result": {"result": {"value": {"visibility": state}}}}


def recording_control(events: list[str], name: str, attestations: list[bool]) -> SimpleNamespace:
    remaining = list(attestations)

    async def execute_script(*_args: object, **_kwargs: object) -> dict[str, object]:
        events.append(f"attest:{name}")
        value = remaining.pop(0) if remaining else True
        return {"result": {"result": {"value": value}}}

    async def type_text(*_args: object, **_kwargs: object) -> None:
        events.append(f"type:{name}")

    return SimpleNamespace(clear=AsyncMock(), execute_script=execute_script, type_text=type_text)


def prepare_login(
    monkeypatch: pytest.MonkeyPatch,
    *,
    identity_attestations: list[bool],
    tab_factory: Callable[[list[str]], ActivationTab] | None = None,
) -> tuple[_PydollSession, ActivationTab, list[str], SimpleNamespace]:
    """Vendor-input login form with every control and attestation mocked."""

    # This card is orthogonal to the input path: the vendor humanize switch-off
    # mode keeps the activation ordering observable without CDP key noise.
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    events: list[str] = []
    session = _PydollSession(
        "https://www.korail.com/ticket/login",
        1000,
        True,
        humanized_login_input=False,
    )
    tab = (tab_factory or ActivationTab)(events)
    session._tab = tab
    submit = SimpleNamespace(click=AsyncMock(side_effect=lambda **_kwargs: events.append("click")))
    controls = (
        recording_control(events, "identity", identity_attestations),
        recording_control(events, "password", [True, True]),
        submit,
    )
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(
        session,
        "_wait_for_unique_login_method_tab",
        AsyncMock(return_value=SimpleNamespace(click=AsyncMock())),
    )
    monkeypatch.setattr(session, "_wait_for_login_controls", AsyncMock(return_value=controls))
    monkeypatch.setattr(
        session._login_driver, "_find_login_controls", AsyncMock(return_value=controls)
    )

    @asynccontextmanager
    async def observe():
        yield SimpleNamespace(arm=lambda: None)

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
    session._login_driver._random_uniform = lambda _low, _high: 0.0
    return session, tab, events, submit


# ---------------------------------------------------------------------------
# ordering: one activation before the control scan, one before value attestation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activation_brings_tab_front_before_input_and_again_before_attestation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "visible", "hidden", "visible"]),
    )
    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    # One activation before the form is touched at all, and one more after the
    # typing and before the value gate that failed in production.
    assert events == [
        "activate",
        "attest:identity",
        "type:identity",
        "attest:password",
        "type:password",
        "activate",
        "attest:identity",
        "attest:password",
        "click",
    ]
    assert tab.bring_to_front_calls == 2
    assert [row["stage"] for row in session._login_driver._tab_activation_observations] == (
        ACTIVATION_STAGES
    )


# ---------------------------------------------------------------------------
# evidence: each attempt self-documents outcome + visibility before/after
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activation_observation_proves_the_hidden_to_visible_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "visible"]),
    )

    observation = await session._login_driver._activate_login_tab("pre_control_scan")

    assert observation == {
        "stage": "pre_control_scan",
        "outcome": "activated",
        "visibility_before": "hidden",
        "visibility_after": "visible",
        "hidden_to_visible": True,
    }


@pytest.mark.asyncio
async def test_unreadable_visibility_is_omitted_not_guessed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, [None, None]),
    )

    observation = await session._login_driver._activate_login_tab("pre_value_attestation")

    assert observation == {"stage": "pre_value_attestation", "outcome": "activated"}
    assert tab.bring_to_front_calls == 1


# ---------------------------------------------------------------------------
# failure path: no new stage code, no re-typing, no forced retry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activation_failure_keeps_the_existing_stage_and_retries_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, submit = prepare_login(
        monkeypatch,
        # clear✓, value✗, probe✗(→probe_unavailable), re-clear-verify✗ →
        # the t_f7be51dd one-retype recovery stops at clear_failed and the
        # gate rejects with its previous stage.
        identity_attestations=[True, False, False, False],  # activation fails at both points
        tab_factory=lambda evs: ActivationTab(
            evs, activation_error=RuntimeError("fixture-activation")
        ),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    assert captured.value.stage == "login_input_mismatch"
    submit.click.assert_not_awaited()
    assert session._login_driver._submission is None
    # Exactly the two planned activations — activation failure must not loop,
    # and the single retype never reached its own activation because the clear
    # did not verify empty (card t_f7be51dd keeps recovery to one attempt).
    assert tab.bring_to_front_calls == 2
    assert events.count("activate") == 2
    assert events.count("type:identity") == 1
    assert events[-1] == "attest:identity"
    assert [row["outcome"] for row in session._login_driver._tab_activation_observations] == [
        "failed",
        "failed",
    ]


@pytest.mark.asyncio
async def test_activation_failure_does_not_block_a_fully_attested_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(
            evs, activation_error=RuntimeError("fixture-activation")
        ),
    )
    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    submit.click.assert_awaited_once_with(humanize=True)
    assert events[-1] == "click"
    assert tab.bring_to_front_calls == 2


@pytest.mark.asyncio
async def test_activation_timeout_is_bounded_and_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, _, _ = prepare_login(monkeypatch, identity_attestations=[True])
    driver = session._login_driver
    monkeypatch.setattr(driver, "_timeout_seconds", 0.2)
    monkeypatch.setattr(driver, "_bring_tab_to_front", lambda: asyncio.sleep(30))

    observation = await driver._activate_login_tab("pre_control_scan")

    assert observation["stage"] == "pre_control_scan"
    assert observation["outcome"] == "timed_out"


@pytest.mark.asyncio
async def test_missing_activation_seam_is_recorded_without_tab_traffic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, _, _ = prepare_login(monkeypatch, identity_attestations=[True])
    monkeypatch.setattr(session._login_driver, "_bring_tab_to_front", None)

    observation = await session._login_driver._activate_login_tab("pre_control_scan")

    assert observation == {"stage": "pre_control_scan", "outcome": "no_seam"}
    assert tab.bring_to_front_calls == 0
    assert tab.commands == []


# ---------------------------------------------------------------------------
# forensics payload: the page-layer line carries this attempt's activation set
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_page_load_forensics_payload_carries_activation_observations(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    session, tab, _, submit = prepare_login(
        monkeypatch,
        # clear✓, value✗, probe✗(→probe_unavailable), re-clear-verify✗ →
        # recovery outcome clear_failed rides in the input payload below.
        identity_attestations=[True, False, False, False],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "visible", "hidden", "visible"]),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._login_driver.authenticate_in_place(_credential())

    assert captured.value.stage == "login_input_mismatch"
    submit.click.assert_not_awaited()
    assert tab.bring_to_front_calls == 2

    activation_lines = [
        record.getMessage() for record in caplog.records if ACTIVATION_MARKER in record.getMessage()
    ]
    assert len(activation_lines) == 2  # both points are logged even on the failure path

    forensics_lines = [
        record.getMessage() for record in caplog.records if FORENSICS_MARKER in record.getMessage()
    ]
    assert len(forensics_lines) == 1
    payload = json.loads(forensics_lines[0].split("payload=", 1)[1])
    assert payload["tab_activation"] == [
        {
            "stage": "pre_control_scan",
            "outcome": "activated",
            "visibility_before": "hidden",
            "visibility_after": "visible",
            "hidden_to_visible": True,
        },
        {
            "stage": "pre_value_attestation",
            "outcome": "activated",
            "visibility_before": "hidden",
            "visibility_after": "visible",
            "hidden_to_visible": True,
        },
    ]
    assert payload["input"]["failure_mode"] == "attestation_false"
    assert payload["input"]["stage"] == "login_input_mismatch"
    # Consumed: the next failure line cannot replay this attempt's activations.
    assert session._login_driver._tab_activation_observations == []

    # Secret-free: the credential never crossed the activation or forensics lines.
    joined = "\n".join(activation_lines + forensics_lines)
    assert _credential().password not in joined
    assert _credential().login_id not in joined


# ---------------------------------------------------------------------------
# composition: pydoll's public API only, resolved against the CURRENT tab
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activation_seam_resolves_the_current_tab_after_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, first_tab, _, _ = prepare_login(monkeypatch, identity_attestations=[True])
    second_events: list[str] = []
    second_tab = ActivationTab(second_events, ["visible"])

    await session._login_driver._activate_login_tab("pre_control_scan")
    session._tab = second_tab
    await session._login_driver._activate_login_tab("pre_value_attestation")

    assert first_tab.bring_to_front_calls == 1
    assert second_tab.bring_to_front_calls == 1
    assert second_events == ["activate"]


def test_composition_uses_pydolls_public_bring_to_front_not_raw_cdp() -> None:
    browser_source = inspect.getsource(browser_module)
    driver_source = inspect.getsource(login_driver_module)
    forensics_source = inspect.getsource(forensics_module)

    # The seam is pydoll's own public Tab method, resolved lazily per attempt.
    assert "bring_tab_to_front=lambda: self._tab.bring_to_front()" in browser_source
    # The code-owned driver and evidence module must not re-implement pydoll's
    # activation command anywhere (no raw Page.bringToFront / Target.activateTarget).
    for source in (driver_source, forensics_source):
        assert "bringToFront" not in source
        assert "activateTarget" not in source
    # The page forensics channel is the only CDP vocabulary the activation
    # evidence is allowed to speak: one closed page probe and one visibility
    # re-read, both Runtime.evaluate.
    assert forensics_source.count('"Runtime.evaluate"') == 2
