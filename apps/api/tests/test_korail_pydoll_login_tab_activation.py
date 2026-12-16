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
* the seam's RETURN value is classified (card t_c49fbbe9): pydoll resolves every
  command future with the raw CDP response, so an error response is recorded as
  ``failed`` and never as an activation;
* an unconfirmed activation (failed/timed_out, or the re-read still proves
  ``hidden``) skips the credential POST with zero clicks — the pre_control_scan
  point aborts with the existing ``login_method_tab`` stage and the
  pre_value_attestation point with the existing ``login_input_mismatch`` stage,
  even when the values would have matched. Never a new stage code, never a
  re-type, never a forced retry;
* an unmeasurable re-read (``None``) and a ``visible -> visible`` pair are NOT
  failure evidence — those attempts keep flowing like before;
* activation evidence is attempt-scoped: one attempt's observations never reach
  the next attempt's failure forensics, including when the next attempt fails
  before its first control scan (card t_c49fbbe9);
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
        activation_error_on_call: int | None = None,
        activation_response: object = None,
    ) -> None:
        self.events = events
        self.bring_to_front_calls = 0
        self.commands: list[dict[str, object]] = []
        self._visibility_states = list(visibility_states or [])
        self._activation_error = activation_error
        # None keeps every call failing; an int fails exactly that call number
        # (card t_c49fbbe9 gates act on a per-point outcome, so tests need to
        # confirm one point while the other succeeds).
        self._activation_error_on_call = activation_error_on_call
        # pydoll's Tab.bring_to_front returns the raw CDP response mapping;
        # tests pin shapes with ``activation_response``.
        self._activation_response = activation_response

    async def bring_to_front(self) -> object:
        self.bring_to_front_calls += 1
        self.events.append("activate")
        if self._activation_error is not None and (
            self._activation_error_on_call is None
            or self.bring_to_front_calls == self._activation_error_on_call
        ):
            raise self._activation_error
        return self._activation_response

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

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        # Card t_e12aa556: the passive pre-click re-attestation rides the
        # cleanup-safe raw route; sharing the scripted responder keeps the
        # recorded event order identical to the vendor wrapper path.
        params = command["params"]
        assert isinstance(params, dict)
        declaration = params["functionDeclaration"]
        assert isinstance(declaration, str)
        return await execute_script(declaration)

    return SimpleNamespace(
        clear=AsyncMock(),
        execute_script=execute_script,
        type_text=type_text,
        _object_id=f"recording-{name}",
        _resolve_routing=lambda: (None, None),
        _execute_command=execute_command,
    )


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
    # Card t_6af54778 (P1-1): the two trailing attest pairs after the value
    # gate are the observation-only pre-click re-attestation — one per field —
    # and they add no tab activation of their own.
    assert events == [
        "activate",
        "attest:identity",
        "type:identity",
        "attest:password",
        "type:password",
        "activate",
        "attest:identity",
        "attest:password",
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
# failure path: no new stage code, no re-typing, no forced retry, no POST
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activation_failure_keeps_the_existing_stage_and_retries_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, submit = prepare_login(
        monkeypatch,
        # Merged contract (t_c49fbbe9 gate in front of t_f7be51dd retype): the
        # unconfirmed second activation refuses here, before any value
        # attestation — only the identity clear gate consumes an attestation.
        # The one-retype recovery is reachable only behind a CONFIRMED
        # activation (kept covered by
        # test_page_load_forensics_payload_carries_activation_observations and
        # tests/test_korail_pydoll_login_input_recovery.py).
        identity_attestations=[True],  # the clear attestations run; the gate aborts before values
        tab_factory=lambda evs: ActivationTab(
            evs,
            activation_error=RuntimeError("fixture-activation"),
            activation_error_on_call=2,
        ),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    # The second point is the value-verification point: it fails closed with the
    # existing stage even though the values would have matched (contract change
    # of card t_c49fbbe9 — an unconfirmed activation never authorizes a POST).
    assert captured.value.stage == "login_input_mismatch"
    submit.click.assert_not_awaited()
    assert session._login_driver._submission is None
    # Exactly the two planned points — activation failure must not loop, and the
    # flow never re-types after the failed activation: the merged one-retype
    # recovery (t_f7be51dd) sits behind the activation gate (t_c49fbbe9), so an
    # unconfirmed activation neither re-types nor retries.
    assert tab.bring_to_front_calls == 2
    assert events.count("activate") == 2
    assert events.count("type:identity") == 1
    assert events.count("type:password") == 1
    assert events[-1] == "activate"  # the gate stops the flow before the value attestation
    assert [row["outcome"] for row in session._login_driver._tab_activation_observations] == [
        "activated",
        "failed",
    ]


@pytest.mark.asyncio
async def test_first_point_activation_failure_skips_submission_and_retries_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(
            evs, activation_error=RuntimeError("fixture-activation")
        ),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    # pre_control_scan is unconfirmed: the control scan itself is refused with
    # the existing stage of the refused scan (documented in docs/OPERATIONS.md).
    assert captured.value.stage == "login_method_tab"
    submit.click.assert_not_awaited()
    # One activation, no loop, no control traffic behind it.
    assert tab.bring_to_front_calls == 1
    assert events == ["activate"]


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
# seam return classification (review point 1 of t_f1dcf1fe, card t_c49fbbe9):
# pydoll resolves the command future with the raw CDP response — an error
# response arrives WITHOUT an exception and must never read as an activation.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_response",
    [
        # A CDP error response with a populated error object.
        {"id": 7, "error": {"code": -32601, "message": "fixture-cdp-error"}},
        # Even an empty error object is an error response, not a success
        # (card t_c49fbbe9: the key's presence is the signal, not its content).
        {"id": 7, "error": {}},
    ],
)
async def test_activation_seam_cdp_error_response_is_recorded_as_failed(
    monkeypatch: pytest.MonkeyPatch,
    error_response: dict[str, object],
) -> None:
    session, tab, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(
            evs,
            ["hidden", "hidden"],
            activation_response=error_response,
        ),
    )

    observation = await session._login_driver._activate_login_tab("pre_control_scan")

    assert observation["outcome"] == "failed"
    assert tab.bring_to_front_calls == 1


@pytest.mark.asyncio
async def test_activation_seam_success_mapping_is_recorded_as_activated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(
            evs,
            ["hidden", "visible"],
            activation_response={"id": 8, "result": {}},
        ),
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
async def test_activation_seam_unexpected_return_is_recorded_as_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, activation_response="fixture-unexpected"),
    )

    observation = await session._login_driver._activate_login_tab("pre_control_scan")

    assert observation["outcome"] == "failed"


# ---------------------------------------------------------------------------
# submission gate (contract change of card t_c49fbbe9): an unconfirmed
# activation skips the credential POST — zero clicks, existing stages, no POST
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cdp_error_activation_skips_submission_with_zero_clicks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The review's reproduction shape: CDP error response with hidden -> hidden
    # used to record "activated" and reach the submit click once the values
    # matched. The POST is now refused at the activation gate.
    session, tab, events, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(
            evs,
            ["hidden", "hidden"],
            activation_response={
                "id": 9,
                "error": {"code": -32000, "message": "fixture-cdp-error"},
            },
        ),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    assert captured.value.stage == "login_method_tab"
    submit.click.assert_not_awaited()
    # Exactly one activation before the FIRST control scan, and nothing behind it.
    assert tab.bring_to_front_calls == 1
    assert events == ["activate"]
    assert session._login_driver._submission is None


@pytest.mark.asyncio
async def test_still_hidden_after_activation_skips_submission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The seam itself succeeded, but the immediate re-read still proves hidden:
    # the form may already be re-rendered, so no control scan and no POST.
    session, tab, events, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "hidden"]),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    assert captured.value.stage == "login_method_tab"
    submit.click.assert_not_awaited()
    assert tab.bring_to_front_calls == 1
    assert events == ["activate"]


@pytest.mark.asyncio
async def test_value_point_still_hidden_skips_click_despite_matching_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, events, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "visible", "hidden", "hidden"]),
    )

    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session._submit_login_form(_credential())

    # The tab fell back to hidden right before attestation: the submission is
    # refused with the value-verification point's existing stage, and the flow
    # never reaches the attestation that would have matched.
    assert captured.value.stage == "login_input_mismatch"
    submit.click.assert_not_awaited()
    assert tab.bring_to_front_calls == 2  # the two planned points, no loop
    assert events.count("type:identity") == 1
    assert events.count("type:password") == 1  # never re-typed
    assert events[-1] == "activate"
    observations = session._login_driver._tab_activation_observations
    assert [row["outcome"] for row in observations] == ["activated", "activated"]
    assert observations[-1]["hidden_to_visible"] is False


@pytest.mark.asyncio
async def test_unmeasurable_visibility_continues_to_click(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A response that yields no reading is "measurement impossible", not a
    # failure signal: the flow continues and the value attestation keeps
    # failing closed downstream (card t_c49fbbe9 keeps this behaviour).
    session, tab, _, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, [None, None]),
    )
    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    submit.click.assert_awaited_once_with(humanize=True)
    assert tab.bring_to_front_calls == 2


@pytest.mark.asyncio
async def test_visible_to_visible_is_not_failure_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A tab that was already foreground shows visible -> visible; that pair is
    # NOT activation-failure evidence and must keep submitting.
    session, tab, _, submit = prepare_login(
        monkeypatch,
        identity_attestations=[True],
        tab_factory=lambda evs: ActivationTab(evs, ["visible", "visible", "visible", "visible"]),
    )
    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()

    submit.click.assert_awaited_once_with(humanize=True)
    assert tab.bring_to_front_calls == 2


# ---------------------------------------------------------------------------
# attempt isolation (review point 2 of t_f1dcf1fe, card t_c49fbbe9): one
# attempt's activation evidence never reaches the next attempt's forensics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_previous_attempt_activation_evidence_never_enters_the_next_attempt(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    session, _, _, _ = prepare_login(
        monkeypatch,
        identity_attestations=[True, True],
        tab_factory=lambda evs: ActivationTab(evs, ["hidden", "visible", "hidden", "visible"]),
    )

    # Attempt 1: a submission that succeeds — nobody drains its evidence.
    try:
        assert await session._submit_login_form(_credential()) is True
    finally:
        await session._login_driver.close_submission_observer()
    assert [row["stage"] for row in session._login_driver._tab_activation_observations] == (
        ACTIVATION_STAGES
    )

    # Attempt 2 fails BEFORE any control scan: the page-layer forensics line of
    # THIS attempt must not replay the previous attempt's activations.
    monkeypatch.setattr(
        session._login_driver, "_go_to", AsyncMock(side_effect=RuntimeError("fixture-nav"))
    )
    with pytest.raises(BrowserSourceUnavailable) as captured:
        await session.ensure_authenticated(_credential())

    assert captured.value.stage == "login_main_navigate"
    forensics_lines = [
        record.getMessage() for record in caplog.records if FORENSICS_MARKER in record.getMessage()
    ]
    assert len(forensics_lines) == 1
    payload = json.loads(forensics_lines[0].split("payload=", 1)[1])
    assert "tab_activation" not in payload
    # The failed attempt also leaves nothing behind for a third attempt.
    assert session._login_driver._tab_activation_observations == []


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
