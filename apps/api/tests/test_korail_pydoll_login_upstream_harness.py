"""Pin the mock upstream harness for login protection decisions (card t_7a94fc76).

The dissection report (t_b10d1ab6 §2.4/§3/§4.2/§9-6) requires an offline rig
that reproduces the observer filter semantics and the pass/block transitions
around the login POST without a real account, server or browser. These tests
exercise the harness against the REAL owner pipeline (the same
``PydollLoginSubmission`` filters, async initiator resolver and response
classifier production runs) so every scenario pins behavior code that ships:

* the canonical six-key protection envelope shape and its sanitizer contract;
* the alpha signature (nothing on the wire) and the beta signatures — recorded
  synchronous vs materialized asynchronous initiators, plus the owner-filter
  drop stages that attribute an empty ``requests`` list;
* the pass/block/reject/challenge transitions driven by mocked envelopes;
* the input-signature model over the humanized owner's CDP stream — the local
  analogue of the vendor click tracker's ``script`` flag and the DynaPath
  field generators' trust/trajectory reads, guarding the isTrusted-channel
  trap the card names.
"""

from __future__ import annotations

import base64
import json
import logging
import random
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_sidecar.pydoll.login_input_humanization import (
    DISPATCH_KEY_EVENT_METHOD,
    IME_COMPOSITION_METHOD,
    INSERT_TEXT_METHOD,
    MOUSE_EVENT_METHOD,
    HumanizedCredentialLoginInput,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission import (
    LOGIN_ERR_CODE_UNRECOGNIZED,
    PydollLoginSubmission,
    sanitized_dyna_path_result_code,
    sanitized_login_err_code,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_context import _resolve_async_initiator
from rail_waitlist.korail_sidecar.pydoll.login_upstream_harness import (
    LOGIN_PAGE_URL,
    LOGIN_POST_DATA,
    LOGIN_PROCESS_URL,
    OFFICIAL_ORIGIN,
    PUBLIC_KEY_URL,
    TRUSTED_INPUT_METHODS,
    ScenarioRequest,
    assert_protection_envelope_contract,
    cdp_body_response,
    challenge_login_envelope,
    login_process_request,
    model_input_signatures,
    protection_envelope,
    public_key_bootstrap_request,
    rejected_login_envelope,
    run_mock_upstream_window,
    succ_login_envelope,
)

EPSILON = 1e-9


class FakeClock:
    """Deterministic clock for recording real humanized-owner streams."""

    def __init__(self) -> None:
        self.now = 0.0

    async def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds


class StreamRecorder:
    """Records CDP commands as (method, params, virtual_time) triples."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.events: list[tuple[str, dict[str, object], float]] = []

    async def execute(self, command: dict[str, object]) -> dict[str, object]:
        params = command["params"]
        assert isinstance(params, dict)
        self.events.append((str(command["method"]), dict(params), self.clock.now))
        return {"result": {}}

    def as_model_events(self) -> list[dict[str, object]]:
        return [
            {"method": method, "params": params, "virtual_time": at}
            for method, params, at in self.events
        ]


def recordable_owner(seed: int) -> tuple[HumanizedCredentialLoginInput, StreamRecorder]:
    clock = FakeClock()
    recorder = StreamRecorder(clock)
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_upstream_harness"),
        sleep=clock.sleep,
        rand=random.Random(seed),
    )
    return owner, recorder


def clickable() -> SimpleNamespace:
    return SimpleNamespace(
        focus=AsyncMock(),
        get_bounds_using_js=AsyncMock(
            return_value={"x": 400.0, "y": 300.0, "width": 160.0, "height": 48.0}
        ),
    )


def key_event(
    sub_type: str,
    *,
    text: str | None = None,
    key: str | None = None,
    at: float = 0.0,
) -> dict[str, object]:
    params: dict[str, object] = {"type": sub_type}
    if text is not None:
        params["text"] = text
    if key is not None:
        params["key"] = key
    return {"method": DISPATCH_KEY_EVENT_METHOD, "params": params, "virtual_time": at}


def mouse_event(
    sub_type: str, *, x: float = 10.0, y: float = 20.0, at: float = 0.0
) -> dict[str, object]:
    return {
        "method": MOUSE_EVENT_METHOD,
        "params": {"type": sub_type, "x": x, "y": y},
        "virtual_time": at,
    }


# --- envelope fixtures ------------------------------------------------------


@pytest.mark.parametrize("dyna_code", ["-8003", "-4001", "-1"])
@pytest.mark.parametrize("seed", [0, 1, 2026])
def test_protection_envelope_matches_the_canonical_six_key_shape(dyna_code: str, seed: int) -> None:
    envelope = protection_envelope(dyna_path_result_code=dyna_code, seed=seed)
    assert_protection_envelope_contract(envelope)
    assert sanitized_login_err_code(envelope["errCode"]) == "macro_err1"
    assert sanitized_dyna_path_result_code(envelope["dynaPathResultCode"]) == dyna_code


def test_mock_request_ids_are_unique_and_uuid_shaped_per_seed() -> None:
    first = protection_envelope(seed=1)["requestId"]
    second = protection_envelope(seed=2)["requestId"]
    assert first != second
    assert_protection_envelope_contract(protection_envelope(seed=1))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-8003", "-8003"),
        ("-4001", "-4001"),
        ("1234", "1234"),
        (123, "123"),
        (-9999, "-9999"),
        ("garbage", LOGIN_ERR_CODE_UNRECOGNIZED),
        ("12345", LOGIN_ERR_CODE_UNRECOGNIZED),
        (12345, LOGIN_ERR_CODE_UNRECOGNIZED),
        (None, LOGIN_ERR_CODE_UNRECOGNIZED),
    ],
)
def test_dyna_path_result_code_sanitizer_domain(value: object, expected: str) -> None:
    assert sanitized_dyna_path_result_code(value) == expected


def test_cdp_body_response_round_trips_the_envelope() -> None:
    envelope = protection_envelope(dyna_path_result_code="-8003", seed=9)
    reply = cdp_body_response(envelope)
    result = reply["result"]
    assert isinstance(result, dict)
    assert result["base64Encoded"] is True
    body = base64.b64decode(str(result["body"]))
    assert json.loads(body) == dict(envelope)


# --- alpha / beta window scenarios ------------------------------------------


@pytest.mark.asyncio
async def test_alpha_scenario_reproduces_the_empty_wire_signature() -> None:
    result = await run_mock_upstream_window([])
    assert result.armed is True
    assert result.raw_requests == 0
    assert result.accepted == 0
    assert result.diagnostics == ()
    assert result.snapshot_state == "missing"
    assert result.auth_outcome == "unavailable"
    assert result.observed_err_codes == ()
    assert result.failure_layer == "page_load_failed"


@pytest.mark.asyncio
async def test_beta_sync_login_is_recorded_with_a_shallower_initiator() -> None:
    result = await run_mock_upstream_window(
        [
            public_key_bootstrap_request(),
            login_process_request(
                stack="sync", envelope=protection_envelope(dyna_path_result_code="-8003", seed=1)
            ),
        ]
    )
    # The recording gate is the owner filter, not the async-parent condition:
    # a synchronous official POST is recorded exactly like an asynchronous one.
    assert result.raw_requests == 2
    assert result.accepted == 2
    assert result.snapshot_state == "completed"
    assert result.auth_outcome == "protection"
    assert result.observed_err_codes == ("macro_err1",)
    assert result.failure_layer == "server_rejection"
    assert result.warnings == ()
    by_family = {diagnostic.path_family: diagnostic for diagnostic in result.diagnostics}
    bootstrap = by_family["public_key"]
    login = by_family["public_login"]
    assert bootstrap.request_role == "login_bootstrap"
    assert login.request_role == "login_submission"
    assert login.payload_role == "login_submission"
    assert login.request_payload_shape == "exact_login"
    assert login.status == 200
    assert login.terminal == "completed"
    assert login.response_media == "json"
    assert login.evidence_complete is True
    assert login.response_auth_outcome == "protection"
    assert login.response_err_codes == ("macro_err1",)
    assert login.response_dyna_path_result_code == "-8003"
    # An unresolved (synchronous) initiator keeps its raw single frame; the
    # materialized asynchronous chain below is deeper.
    assert login.initiator_frame_count < bootstrap.initiator_frame_count


@pytest.mark.asyncio
async def test_beta_async_login_materializes_the_initiator_stack() -> None:
    result = await run_mock_upstream_window(
        [
            public_key_bootstrap_request(),
            login_process_request(
                stack="async", envelope=protection_envelope(dyna_path_result_code="-4001", seed=2)
            ),
        ]
    )
    assert result.accepted == 2
    assert result.auth_outcome == "protection"
    assert result.observed_err_codes == ("macro_err1",)
    assert result.warnings == ()
    by_family = {diagnostic.path_family: diagnostic for diagnostic in result.diagnostics}
    login = by_family["public_login"]
    # Child frame + resolved parent frame: the async stack reached the owner.
    assert login.initiator_frame_count >= 2
    assert login.response_dyna_path_result_code == "-4001"


@pytest.mark.asyncio
async def test_async_initiator_resolution_gates_stack_depth_not_recording() -> None:
    from rail_waitlist.korail_sidecar.pydoll.login_upstream_harness import (
        _StackTraceTab,
        _WarningCollector,
        async_parent_traces,
    )

    tab = _StackTraceTab(async_parent_traces())
    sync_sent = {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": "r-sync",
            "type": "XHR",
            "request": {"url": LOGIN_PROCESS_URL, "method": "POST"},
            "initiator": {"type": "script", "stack": {"callFrames": [{"frameId": "f"}]}},
        },
    }
    warnings = _WarningCollector()
    resolved = await _resolve_async_initiator(tab, sync_sent, warnings)
    assert resolved is sync_sent  # untouched: no async parent to resolve
    assert warnings.messages == []

    async_sent = {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": "r-async",
            "type": "XHR",
            "request": {"url": LOGIN_PROCESS_URL, "method": "POST"},
            "initiator": {
                "type": "script",
                "stack": {
                    "callFrames": [{"frameId": "child"}],
                    "parentId": {"id": "harness-async-parent", "debuggerId": "harness-debugger"},
                },
            },
        },
    }
    resolved_async = await _resolve_async_initiator(tab, async_sent, warnings)
    assert resolved_async is not async_sent
    stack = resolved_async["params"]["initiator"]["stack"]
    assert isinstance(stack, dict)
    assert "parent" in stack  # the opaque parent was materialized
    assert warnings.messages == []

    missing_trace = {
        "method": "Network.requestWillBeSent",
        "params": {
            "requestId": "r-missing",
            "type": "XHR",
            "request": {"url": LOGIN_PROCESS_URL, "method": "POST"},
            "initiator": {
                "type": "script",
                "stack": {
                    "callFrames": [{"frameId": "child"}],
                    "parentId": {"id": "never-registered"},
                },
            },
        },
    }
    resolved_missing = await _resolve_async_initiator(tab, missing_trace, warnings)
    assert resolved_missing is missing_trace  # fail-soft: original event passes through
    assert len(warnings.messages) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("override", "counter"),
    [
        ({"resource_type": "Other"}, "dropped_type"),
        ({"url": "https://static.korail.com/ebizweb/common/loginProcess"}, "dropped_host"),
        ({"method": "DELETE"}, "dropped_method"),
    ],
)
async def test_drop_stages_attribute_an_empty_request_list(
    override: dict[str, object], counter: str
) -> None:
    """Reproduce the beta blind spot locally and attribute its cause.

    A wire request the owner filter refuses leaves ``requests=[]``; the
    telemetry counters are the only place production can tell WHICH stage
    dropped it. The harness pins each stage's attribution.
    """

    request = ScenarioRequest(
        request_id="drop-stage", url=LOGIN_PROCESS_URL, envelope=protection_envelope(seed=3)
    )
    replaced = replace(request, **override)
    result = await run_mock_upstream_window([replaced])
    assert result.raw_requests == 1
    assert result.accepted == 0
    assert getattr(result, counter) == 1
    assert result.diagnostics == ()
    assert result.snapshot_state == "missing"
    assert result.failure_layer == "page_load_failed"


@pytest.mark.asyncio
async def test_max_requests_cap_fails_closed_as_ambiguous() -> None:
    requests = [
        login_process_request(request_id=f"cap-{index}", envelope=protection_envelope(seed=index))
        for index in range(PydollLoginSubmission.MAX_REQUESTS + 1)
    ]
    result = await run_mock_upstream_window(requests)
    assert result.accepted == PydollLoginSubmission.MAX_REQUESTS
    assert result.excluded_other >= 1
    assert result.snapshot_state == "ambiguous"
    assert result.snapshot_failure == "ambiguous"
    assert result.auth_outcome == "unavailable"


# --- pass / block / reject / challenge transitions --------------------------


@pytest.mark.asyncio
async def test_pass_scenario_accepts_the_succ_envelope() -> None:
    result = await run_mock_upstream_window(
        [
            public_key_bootstrap_request(),
            login_process_request(stack="async", envelope=succ_login_envelope(seed=3)),
        ]
    )
    assert result.snapshot_state == "completed"
    assert result.auth_outcome == "accepted"
    assert result.observed_err_codes == ()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("envelope", "expected"),
    [
        (protection_envelope(dyna_path_result_code="-8003", seed=4), "protection"),
        (protection_envelope(dyna_path_result_code="-4001", seed=5), "protection"),
        (rejected_login_envelope(str_result="FAIL", seed=6), "rejected"),
        (challenge_login_envelope(seed=7), "challenge"),
        (challenge_login_envelope(notice_code="MC", seed=8), "challenge"),
    ],
)
async def test_block_and_challenge_transitions_follow_the_owner_chain(
    envelope: dict[str, object], expected: str
) -> None:
    result = await run_mock_upstream_window(
        [login_process_request(stack="async", envelope=envelope)]
    )
    assert result.auth_outcome == expected
    if expected == "protection":
        assert result.observed_err_codes == ("macro_err1",)
        assert result.failure_layer == "server_rejection"
    else:
        assert result.observed_err_codes == ()


@pytest.mark.asyncio
async def test_message_code_mismatch_classifies_as_rejected() -> None:
    envelope = {
        "strResult": "SUCC",
        "h_msg_cd": "IRZ999999",
        "S_PASSCHG_YN": "N",
        "hc14100En": {"strNotiTpCd": "", "strCustNo": "MOCKCUSTNO0001"},
    }
    result = await run_mock_upstream_window([login_process_request(envelope=envelope)])
    assert result.auth_outcome == "rejected"


def test_scenario_builders_carry_the_official_wire_shape() -> None:
    bootstrap = public_key_bootstrap_request()
    assert bootstrap.url == PUBLIC_KEY_URL
    assert bootstrap.method == "GET"
    assert bootstrap.url.startswith(OFFICIAL_ORIGIN)
    login = login_process_request()
    assert login.url == LOGIN_PROCESS_URL
    assert login.method == "POST"
    assert login.post_data == LOGIN_POST_DATA
    assert login.envelope is not None
    assert_protection_envelope_contract(login.envelope)
    assert LOGIN_PAGE_URL.startswith(OFFICIAL_ORIGIN)


# --- input-signature model ---------------------------------------------------


def test_model_judges_a_hand_built_pointer_click_stream() -> None:
    events = [
        mouse_event("mouseMoved", x=1.0, y=2.0, at=0.0),
        mouse_event("mouseMoved", x=3.0, y=4.0, at=0.02),
        mouse_event("mousePressed", x=5.0, y=6.0, at=0.4),
        mouse_event("mouseReleased", x=5.0, y=6.0, at=0.49),
    ]
    model = model_input_signatures(events)
    assert len(model.clicks) == 1
    click = model.clicks[0]
    assert click.script_flag == 0
    assert click.pointer == "mouse"
    assert click.trusted is True
    assert click.trajectory_points == 2
    assert (click.start_x, click.start_y) == (1.0, 2.0)
    assert (click.end_x, click.end_y) == (5.0, 6.0)
    assert click.hold_seconds == pytest.approx(0.09)
    assert model.verdict.human_like is True


def test_model_flags_script_dispatched_clicks_and_foreign_channels() -> None:
    events = [
        mouse_event("mouseMoved", at=0.0),
        mouse_event("mousePressed", at=0.3),
        mouse_event("mouseReleased", at=0.39),
        # A JS-evaluated click between pointer gestures: the local analogue of
        # the vendor tracker's script:1 record.
        {
            "method": "Runtime.evaluate",
            "params": {"expression": "document.querySelector('button').click()"},
            "virtual_time": 0.5,
        },
        mouse_event("mousePressed", at=0.6),
        mouse_event("mouseReleased", at=0.68),
    ]
    model = model_input_signatures(events)
    assert len(model.clicks) == 2
    assert model.clicks[0].script_flag == 0
    assert model.clicks[1].script_flag == 1
    assert model.verdict.trusted_channel_only is False
    assert model.verdict.no_script_dispatched_clicks is False
    assert model.verdict.human_like is False


def test_model_requires_trajectory_and_banded_holds() -> None:
    press_without_move = [
        mouse_event("mousePressed", at=0.0),
        mouse_event("mouseReleased", at=0.09),
    ]
    model = model_input_signatures(press_without_move)
    assert model.verdict.every_click_has_trajectory is False

    long_hold = [
        mouse_event("mouseMoved", at=0.0),
        mouse_event("mousePressed", at=0.2),
        mouse_event("mouseReleased", at=0.9),
    ]
    model = model_input_signatures(long_hold)
    assert model.verdict.click_holds_within_band is False


def test_model_classifies_gap_bands_and_the_pause_cap() -> None:
    def typed(text: str, *, gap: float, start: float) -> list[dict[str, object]]:
        events: list[dict[str, object]] = []
        at = start
        for index, char in enumerate(text):
            if index:
                at += gap
            events.append(key_event("keyDown", text=char, key=char, at=at))
            events.append(key_event("keyUp", key=char, at=at + 0.05))
            at += 0.05
        return events

    normal = typed("ab", gap=0.1, start=0.0)
    assert model_input_signatures(normal).verdict.gaps_within_bands is True
    pause_model = model_input_signatures(typed("ab", gap=0.5, start=0.0))
    assert len(pause_model.typing.pause_gaps) == 1
    assert pause_model.typing.pause_gaps[0] == pytest.approx(0.5)
    dead_zone = typed("ab", gap=0.3, start=0.0)
    assert model_input_signatures(dead_zone).verdict.gaps_within_bands is False

    too_many_pauses = typed("abcd", gap=0.5, start=0.0)
    model = model_input_signatures(too_many_pauses)
    assert len(model.typing.pause_gaps) == 3
    assert model.verdict.pauses_within_cap is False


def test_model_reads_ime_composition_sequences() -> None:
    events = [
        key_event("keyDown", key="Process", at=0.0),
        {
            "method": IME_COMPOSITION_METHOD,
            "params": {"text": "한", "selectionStart": 1, "selectionEnd": 1},
            "virtual_time": 0.1,
        },
        {
            "method": IME_COMPOSITION_METHOD,
            "params": {"text": "글", "selectionStart": 1, "selectionEnd": 1},
            "virtual_time": 0.25,
        },
        {"method": INSERT_TEXT_METHOD, "params": {"text": "한글"}, "virtual_time": 0.3},
        key_event("keyUp", key="Process", at=0.31),
    ]
    model = model_input_signatures(events)
    assert model.typing.ime_sequences == (("한글", 2),)
    assert model.verdict.trusted_channel_only is True


@pytest.mark.asyncio
async def test_model_judges_a_real_humanized_stream_human_like() -> None:
    """The integration pin: owner output must satisfy the modeled contract."""

    owner, recorder = recordable_owner(11)
    await owner.type_text(clickable(), "aR7k2")
    await owner.move_and_click(clickable())
    model = model_input_signatures(recorder.as_model_events())
    assert model.verdict.human_like is True
    assert len(model.clicks) == 1
    assert model.typing.char_count == 5
    methods = {event["method"] for event in recorder.as_model_events()}
    # The isTrusted trap the card names: nothing outside the trusted Input
    # family may enter the login input stream (a JS click flips script:1).
    assert methods <= TRUSTED_INPUT_METHODS
