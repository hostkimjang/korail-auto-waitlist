"""Local mock-upstream harness for the login protection decision inputs.

Card t_7a94fc76 (bypass stage 1), built on the dissection report (t_b10d1ab6,
review-approved) §2.4 envelope shape, §3 observation semantics, §8 bypass
design and §9-6 harness proposal. The harness reproduces, fully offline, what
the production observer sees around the login POST:

* Mock response envelopes in the canonical six-key protection shape
  (``errCode``/``errMsg``/``errEngMsg``/``globalFlag``/``dynaPathResultCode``/
  ``requestId``) for the block (-8003/-4001) and pass (SUCC) families, wrapped
  in the ``Network.getResponseBody`` reply shape the owner consumes.
* Replay of the real observer pipeline — the actual
  :class:`~.login_submission.PydollLoginSubmission` owner filters plus the
  actual async-initiator resolution — over synthetic CDP events, so filter
  semantics (including the drop stages behind ``requests=[]``) and the
  pass/block transitions are regression-testable without a real account,
  server or browser.
* An input-signature model that maps the humanized owner's recorded CDP input
  stream onto the vendor signal surfaces named in the report (the agent click
  tracker's ``script`` flag and the DynaPath field generators' ``trust``/
  trajectory reads), so B1-a/B1-b gesture changes have a checkable contract.

Semantics pinned here against the report's prose (report §4.2 wording vs code):
the async-parent condition gates *initiator stack materialization* (diagnostic
depth), not request recording — a synchronous official POST is still recorded;
what produces an empty ``requests`` list are the owner filter drop stages
(type/host/method/request-id/cap), which this harness attributes explicitly.

The module imports only stdlib plus light sibling modules; the observation
owner and context helpers are imported lazily so the harness stays cheap to
import from tests.
"""

from __future__ import annotations

import base64
import json
import random
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .login_failure_layer import classify_login_failure_layer
from .login_input_humanization import (
    IME_COMPOSITION_METHOD,
    INSERT_TEXT_METHOD,
    HumanizedLoginInputTiming,
)
from .login_submission import (
    # Mirrors the owner's verified callsite bundle path so fixtures age with it.
    _PUBLIC_CALLSITE_BUNDLE_PATH as CALLSITE_BUNDLE_PATH,
)
from .login_submission import (
    LoginExecuteCommand,
    LoginRequestDiagnostic,
    PydollLoginSubmission,
)

__all__ = [
    "InputSignatureModel",
    "InputSignatureVerdict",
    "ModeledClick",
    "ModeledTyping",
    "ScenarioRequest",
    "UpstreamWindowResult",
    "assert_protection_envelope_contract",
    "cdp_body_response",
    "challenge_login_envelope",
    "model_input_signatures",
    "protection_envelope",
    "public_key_bootstrap_request",
    "rejected_login_envelope",
    "run_mock_upstream_window",
    "succ_login_envelope",
]

OFFICIAL_ORIGIN = "https://www.korail.com"
LOGIN_PAGE_URL = OFFICIAL_ORIGIN + "/ebizweb/main/main.do"
PUBLIC_KEY_URL = OFFICIAL_ORIGIN + "/ebizweb/tour/mypage/pwd_action/pblk"
LOGIN_PROCESS_URL = OFFICIAL_ORIGIN + "/ebizweb/common/loginProcess"

# The canonical wire form of the login POST. Values are harness placeholders;
# the exact base field set plus one key-security flag is what the owner's
# payload diagnostics recognize as ``exact_login``.
LOGIN_POST_DATA = (
    "UserId=HARNESS_PLACEHOLDER&selInputFlg=id&hidMemberFlg=N&txtDv=web"
    "&encUserId=HARNESS_ENC&keyname=kbd&encUserPwd=HARNESS_ENC&deviceId=HARNESS_DEVICE"
    "&useKeySec="
)

_REQUEST_WILL_BE_SENT_METHOD = "Network.requestWillBeSent"
_RESPONSE_RECEIVED_METHOD = "Network.responseReceived"
_LOADING_FINISHED_METHOD = "Network.loadingFinished"
_GET_RESPONSE_BODY_METHOD = "Network.getResponseBody"

# --- mock response envelopes (report §2.4 six-key shape) -------------------

PROTECTION_ERR_CODE = "macro_err1"
# Mock notification texts: the shape (Korean message + English mirror) matches
# the observed envelope class, the wording is local fiction, not the verbatim
# server strings (the report records the message lengths, not the text).
_MOCK_PROTECTION_MESSAGE = "안정적인 서비스 이용을 위해 요청을 한 번 더 확인합니다"
_MOCK_PROTECTION_MESSAGE_EN = "Please verify the request once more to continue safely"
_ENVELOPE_FIELD_ORDER = (
    "errCode",
    "errMsg",
    "errEngMsg",
    "globalFlag",
    "dynaPathResultCode",
    "requestId",
)
_DYNA_RESULT_CODE_SHAPE = re.compile(r"-?[0-9]{1,4}")
_UUID_SHAPE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_MOCK_CUSTOMER_NO = "HARNESSCUSTNO0001"


def _mock_request_id(seed: int) -> str:
    """A deterministic RFC-4122-shaped request id for mocked envelopes."""

    rng = random.Random(seed)
    value = rng.getrandbits(128)
    value &= ~(0xF << 76)
    value |= 4 << 76  # version nibble
    value &= ~(0b11 << 62)
    value |= 0b10 << 62  # variant bits
    return str(uuid.UUID(int=value))


def protection_envelope(
    *, dyna_path_result_code: str = "-8003", seed: int = 0
) -> dict[str, object]:
    """The blocked family: protection macro error carrying a DynaPath code."""

    return {
        "errCode": PROTECTION_ERR_CODE,
        "errMsg": _MOCK_PROTECTION_MESSAGE,
        "errEngMsg": _MOCK_PROTECTION_MESSAGE_EN,
        # Mock placeholder: the server type of this flag was not observed; the
        # owner never consumes it, so the fixture only needs the key present.
        "globalFlag": 0,
        "dynaPathResultCode": dyna_path_result_code,
        "requestId": _mock_request_id(seed),
    }


def succ_login_envelope(
    *, seed: int = 0, customer_no: str = _MOCK_CUSTOMER_NO
) -> dict[str, object]:
    """The passed family: SUCC result with the login-shape keys the owner reads."""

    return {
        "strResult": "SUCC",
        "h_msg_cd": "IRZ000001",
        "S_PASSCHG_YN": "N",
        "hc14100En": {"strNotiTpCd": "", "strCustNo": customer_no},
    }


def rejected_login_envelope(*, str_result: str = "FAIL", seed: int = 0) -> dict[str, object]:
    """A login-shaped response the owner classifies as rejected."""

    return {
        "strResult": str_result,
        "h_msg_cd": "IRZ000001",
        "S_PASSCHG_YN": "N",
        "hc14100En": {"strNotiTpCd": "", "strCustNo": _MOCK_CUSTOMER_NO},
    }


def challenge_login_envelope(*, notice_code: str | None = None, seed: int = 0) -> dict[str, object]:
    """The challenge family: password change required or a notice-type prompt.

    ``notice_code`` sets ``hc14100En.strNotiTpCd`` (MC/MS/MM challenge); without
    it the envelope challenges through ``S_PASSCHG_YN == "Y"`` instead.
    """

    if notice_code is None:
        return {
            "strResult": "SUCC",
            "h_msg_cd": "IRZ000001",
            "S_PASSCHG_YN": "Y",
            "hc14100En": {"strNotiTpCd": "", "strCustNo": ""},
        }
    return {
        "strResult": "SUCC",
        "h_msg_cd": "IRZ000001",
        "S_PASSCHG_YN": "N",
        "hc14100En": {"strNotiTpCd": notice_code, "strCustNo": ""},
    }


def cdp_body_response(envelope: Mapping[str, object]) -> dict[str, object]:
    """Wrap an envelope in the ``Network.getResponseBody`` reply shape."""

    body = json.dumps(dict(envelope), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {
        "result": {
            "body": base64.b64encode(body).decode("ascii"),
            "base64Encoded": True,
        }
    }


def assert_protection_envelope_contract(envelope: Mapping[str, object]) -> None:
    """Pin a mock envelope to the canonical six-key protection shape.

    Checks the field set, the err-code length class, the signed-decimal
    DynaPath code form the owner sanitizer admits, and the UUID request id —
    the same constraints the owner applies when it consumes a real envelope.
    """

    assert tuple(envelope) == _ENVELOPE_FIELD_ORDER
    err_code = envelope["errCode"]
    assert err_code == PROTECTION_ERR_CODE
    assert isinstance(err_code, str) and len(err_code) == 10
    for key in ("errMsg", "errEngMsg"):
        value = envelope[key]
        assert isinstance(value, str) and value, key
    assert isinstance(envelope["globalFlag"], int)
    dyna_code = envelope["dynaPathResultCode"]
    assert isinstance(dyna_code, str)
    assert _DYNA_RESULT_CODE_SHAPE.fullmatch(dyna_code), dyna_code
    request_id = envelope["requestId"]
    assert isinstance(request_id, str)
    assert _UUID_SHAPE.fullmatch(request_id), request_id


# --- scenario requests and CDP event builders ------------------------------


@dataclass(frozen=True, slots=True)
class ScenarioRequest:
    """One synthetic wire request the mock window replays through the owner."""

    request_id: str
    url: str
    method: str = "POST"
    resource_type: str = "XHR"
    # "sync": initiator without an async parent (unresolved diagnostics);
    # "async": initiator with a parentId the fake Debugger stack can resolve;
    # "none": no initiator at all.
    stack: str = "sync"
    envelope: Mapping[str, object] | None = None
    http_status: int = 200
    mime_type: str = "application/json"
    post_data: str | None = None


def _synthetic_frame(frame_id: str) -> dict[str, object]:
    return {
        "frameId": frame_id,
        "url": LOGIN_PAGE_URL,
        "scriptId": "harness-script-1",
        "scriptName": CALLSITE_BUNDLE_PATH.rsplit("/", 1)[-1],
        "lineNumber": 10,
        "columnNumber": 20,
        "functionName": "callApi",
    }


def _initiator_stack(stack: str) -> dict[str, object] | None:
    if stack == "sync":
        return {"callFrames": [_synthetic_frame("harness-sync-child")]}
    if stack == "async":
        return {
            "callFrames": [_synthetic_frame("harness-async-child")],
            "parentId": _async_parent_id(),
        }
    return None


ASYNC_PARENT_TRACE_ID = "harness-async-parent"


def async_parent_traces() -> dict[str, dict[str, object]]:
    """The registered parent trace the fake Debugger resolves async stacks to."""

    return {ASYNC_PARENT_TRACE_ID: {"callFrames": [_synthetic_frame("harness-async-parent")]}}


def _async_parent_id() -> dict[str, str]:
    # CDP carries parentId as a StackTraceId mapping, not a bare string.
    return {"id": ASYNC_PARENT_TRACE_ID, "debuggerId": "harness-debugger"}


def request_will_be_sent_event(request: ScenarioRequest) -> dict[str, object]:
    params: dict[str, object] = {
        "requestId": request.request_id,
        "type": request.resource_type,
        "request": {"url": request.url, "method": request.method},
    }
    if request.post_data is not None:
        request_entry = params["request"]
        assert isinstance(request_entry, dict)
        request_entry["postData"] = request.post_data
    stack = _initiator_stack(request.stack)
    if stack is not None:
        params["initiator"] = {"type": "script", "stack": stack}
    return {"method": _REQUEST_WILL_BE_SENT_METHOD, "params": params}


def response_received_event(request: ScenarioRequest) -> dict[str, object]:
    return {
        "method": _RESPONSE_RECEIVED_METHOD,
        "params": {
            "requestId": request.request_id,
            "type": request.resource_type,
            "response": {
                "url": request.url,
                "status": request.http_status,
                "mimeType": request.mime_type,
            },
        },
    }


def loading_finished_event(request: ScenarioRequest, encoded_data_length: int) -> dict[str, object]:
    return {
        "method": _LOADING_FINISHED_METHOD,
        "params": {"requestId": request.request_id, "encodedDataLength": encoded_data_length},
    }


def public_key_bootstrap_request(
    *, request_id: str = "harness-pblk", stack: str = "async"
) -> ScenarioRequest:
    """The public-key GET family the owner treats as ``login_bootstrap``."""

    return ScenarioRequest(request_id=request_id, url=PUBLIC_KEY_URL, method="GET", stack=stack)


def login_process_request(
    *,
    request_id: str = "harness-login",
    stack: str = "sync",
    envelope: Mapping[str, object] | None = None,
    http_status: int = 200,
) -> ScenarioRequest:
    """The official login POST with a protected-family envelope by default."""

    return ScenarioRequest(
        request_id=request_id,
        url=LOGIN_PROCESS_URL,
        method="POST",
        stack=stack,
        envelope=envelope if envelope is not None else protection_envelope(),
        http_status=http_status,
        post_data=LOGIN_POST_DATA,
    )


# --- window replay ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UpstreamWindowResult:
    """Bounded facts one mock window replay produced (no envelope text kept)."""

    snapshot_state: str
    snapshot_status: int | None
    snapshot_failure: str | None
    diagnostics: tuple[LoginRequestDiagnostic, ...]
    armed: bool
    raw_requests: int
    accepted: int
    dropped_type: int
    dropped_host: int
    dropped_method: int
    excluded_other: int
    auth_outcome: str | None
    observed_err_codes: tuple[str, ...]
    failure_layer: str | None
    warnings: tuple[str, ...]


class _StackTraceTab:
    """Minimal stand-in for the observation tab's Debugger surface.

    Implements the full observation-tab protocol so the real async initiator
    resolver accepts it; only ``_execute_command`` carries behavior — the
    resolver asks for registered parent stack traces and tolerates misses
    fail-soft.
    """

    def __init__(self, traces: Mapping[str, Mapping[str, object]]) -> None:
        self._traces = dict(traces)
        self.commands: list[dict[str, object]] = []

    @property
    def network_events_enabled(self) -> bool:
        return False

    async def enable_network_events(self) -> object:
        return None

    async def disable_network_events(self) -> object:
        return None

    async def on(self, event: object, callback: object) -> int:
        return 0

    async def remove_callback(self, callback_id: int) -> object:
        return None

    async def _execute_command(self, command: dict[str, object]) -> object:
        self.commands.append(command)
        if command.get("method") != "Debugger.getStackTrace":
            return {"result": {}}
        params = command.get("params")
        stack_id = params.get("stackTraceId") if isinstance(params, Mapping) else None
        identifier = stack_id.get("id") if isinstance(stack_id, Mapping) else None
        trace = self._traces.get(str(identifier))
        if trace is None:
            return {"error": {"code": -32000, "message": "stack not found"}}
        return {"result": {"stackTrace": dict(trace)}}


class _WarningCollector:
    """Logger adapter satisfying the owner context's warning protocol."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def warning(self, message: str) -> None:
        self.messages.append(message)


def _as_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    return default


def _envelope_executor(
    envelopes: Mapping[str, Mapping[str, object]],
) -> LoginExecuteCommand:
    """``LoginExecuteCommand`` stand-in serving mocked bodies per request id."""

    async def execute(command: dict[str, object]) -> object:
        if command.get("method") != _GET_RESPONSE_BODY_METHOD:
            return {"result": {}}
        params = command.get("params")
        request_id = params.get("requestId") if isinstance(params, Mapping) else None
        envelope = envelopes.get(str(request_id))
        if envelope is None:
            return {"error": {"code": -32000, "message": "no mocked body"}}
        return cdp_body_response(envelope)

    return execute


async def run_mock_upstream_window(
    requests: Sequence[ScenarioRequest],
    *,
    timeout_seconds: float = 30.0,
) -> UpstreamWindowResult:
    """Replay one synthetic observation window through the real owner pipeline.

    Feeds the actual async-initiator resolver and the actual
    :class:`PydollLoginSubmission` owner each synthetic event, then classifies
    the completed body against the mocked envelopes. Returns only bounded
    facts; envelope wording itself never leaves the fixtures.
    """

    from .login_submission_context import _resolve_async_initiator

    owner = PydollLoginSubmission(timeout_seconds=timeout_seconds, monotonic=lambda: 0.0)
    tab = _StackTraceTab(async_parent_traces())
    warnings = _WarningCollector()
    envelopes: dict[str, Mapping[str, object]] = {}
    owner.arm()
    try:
        for request in requests:
            event = request_will_be_sent_event(request)
            resolved = await _resolve_async_initiator(tab, event, warnings)
            owner.on_request_will_be_sent(resolved)
            # Every observed request completes its wire lifecycle; requests
            # without a mocked envelope get an opaque placeholder body the
            # owner never parses (only the single policy request is read).
            body = b"{}"
            if request.envelope is not None:
                body = json.dumps(
                    dict(request.envelope), ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                envelopes[request.request_id] = request.envelope
            owner.on_response_received(response_received_event(request))
            owner.on_loading_finished(loading_finished_event(request, len(body)))
        auth_outcome = await owner.classify_completed_response(_envelope_executor(envelopes))
        diagnostics = tuple(owner.diagnostics())
        telemetry = owner.observation_telemetry()
        snapshot = owner.snapshot()
        err_codes = tuple(sorted(owner.observed_err_codes()))
        failure_layer = classify_login_failure_layer(
            browser_ready=True,
            submission_state=snapshot.state,
            submission_status=snapshot.status,
            submission_failure=snapshot.failure,
            observed_err_codes=err_codes,
        )
    finally:
        owner.close()
    return UpstreamWindowResult(
        snapshot_state=snapshot.state,
        snapshot_status=snapshot.status,
        snapshot_failure=snapshot.failure,
        diagnostics=diagnostics,
        armed=telemetry.armed,
        raw_requests=telemetry.raw_requests,
        accepted=telemetry.accepted,
        dropped_type=telemetry.dropped_type,
        dropped_host=telemetry.dropped_host,
        dropped_method=telemetry.dropped_method,
        excluded_other=telemetry.excluded_other,
        auth_outcome=auth_outcome,
        observed_err_codes=err_codes,
        failure_layer=failure_layer,
        warnings=tuple(warnings.messages),
    )


# --- input signature model (vendor signal targets) -------------------------

TRUSTED_INPUT_METHODS = frozenset(
    {
        "Input.dispatchKeyEvent",
        "Input.dispatchMouseEvent",
        IME_COMPOSITION_METHOD,
        INSERT_TEXT_METHOD,
    }
)
_PROCESS_KEY_NAME = "Process"
_BAND_EPSILON_SECONDS = 1e-6


@dataclass(frozen=True, slots=True)
class ModeledClick:
    """One pointer click reconstructed from the recorded CDP stream."""

    index: int
    press_ts: float
    release_ts: float | None
    hold_seconds: float | None
    start_x: float
    start_y: float
    end_x: float
    end_y: float
    trajectory_points: int
    script_flag: int
    pointer: str
    trusted: bool


@dataclass(frozen=True, slots=True)
class ModeledTyping:
    """Typing rhythm facts reconstructed from the recorded CDP stream."""

    char_count: int
    normal_gaps: tuple[float, ...]
    pause_gaps: tuple[float, ...]
    holds: tuple[float, ...]
    ime_sequences: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class InputSignatureVerdict:
    """Local pass/fail of the modeled stream against the B1 contracts."""

    trusted_channel_only: bool
    no_script_dispatched_clicks: bool
    every_click_has_trajectory: bool
    click_holds_within_band: bool
    gaps_within_bands: bool
    pauses_within_cap: bool

    @property
    def human_like(self) -> bool:
        return all(
            (
                self.trusted_channel_only,
                self.no_script_dispatched_clicks,
                self.every_click_has_trajectory,
                self.click_holds_within_band,
                self.gaps_within_bands,
                self.pauses_within_cap,
            )
        )


@dataclass(frozen=True, slots=True)
class InputSignatureModel:
    clicks: tuple[ModeledClick, ...]
    typing: ModeledTyping
    verdict: InputSignatureVerdict


def model_input_signatures(
    events: Sequence[Mapping[str, object]],
    *,
    timing: HumanizedLoginInputTiming | None = None,
) -> InputSignatureModel:
    """Map a recorded CDP input stream onto the vendor signal surfaces.

    ``events`` are ``(method, params, virtual_time)`` triples in dispatch
    order — the shape the humanization contract tests record. The model reads
    exactly the surfaces the report names for B1-a/B1-b: the click tracker's
    per-click ``{ts, script, pointer}`` records with trajectory and hold facts,
    and the field generator layer's trust/composition reads. A method outside
    the trusted Input family (e.g. a JS-evaluated click) marks the stream
    contaminated and the click following it script-dispatched — the local
    analogue of the vendor's ``script:1`` flag. One modeled stream represents
    one field session, which is also the scope of the per-field pause cap.
    """

    effective_timing = timing if timing is not None else HumanizedLoginInputTiming()
    contaminated = False
    script_suspect_next = False
    pending_script_suspect = False
    clicks: list[ModeledClick] = []
    char_groups: list[tuple[float, float]] = []
    normal_gaps: list[float] = []
    pause_gaps: list[float] = []
    holds: list[float] = []
    ime_sequences: list[tuple[str, int]] = []
    trajectory_points = 0
    trajectory_start: tuple[float, float] | None = None
    pending_press: tuple[float, float, float] | None = None
    open_ime: str | None = None
    ime_updates = 0
    last_char_release: float | None = None

    for event in events:
        method = str(event.get("method"))
        params = event.get("params")
        payload = params if isinstance(params, Mapping) else {}
        when = _as_float(event.get("virtual_time"))
        if method not in TRUSTED_INPUT_METHODS:
            contaminated = True
            script_suspect_next = True
            continue
        if method == "Input.dispatchMouseEvent":
            sub_type = payload.get("type")
            if sub_type == "mouseMoved":
                if pending_press is None:
                    trajectory_points += 1
                    if trajectory_start is None:
                        trajectory_start = (
                            _as_float(payload.get("x")),
                            _as_float(payload.get("y")),
                        )
            elif sub_type == "mousePressed" and pending_press is None:
                pending_press = (
                    when,
                    _as_float(payload.get("x")),
                    _as_float(payload.get("y")),
                )
                pending_script_suspect = script_suspect_next
                script_suspect_next = False
            elif sub_type == "mouseReleased" and pending_press is not None:
                press_ts, end_x, end_y = pending_press
                start = trajectory_start if trajectory_start is not None else (end_x, end_y)
                clicks.append(
                    ModeledClick(
                        index=len(clicks),
                        press_ts=press_ts,
                        release_ts=when,
                        hold_seconds=when - press_ts,
                        start_x=start[0],
                        start_y=start[1],
                        end_x=end_x,
                        end_y=end_y,
                        trajectory_points=trajectory_points,
                        script_flag=1 if pending_script_suspect else 0,
                        pointer="mouse",
                        trusted=not contaminated,
                    )
                )
                pending_press = None
                pending_script_suspect = False
                trajectory_points = 0
                trajectory_start = None
        elif method == "Input.dispatchKeyEvent":
            sub_type = payload.get("type")
            key = payload.get("key")
            text = payload.get("text")
            if key == _PROCESS_KEY_NAME:
                if sub_type == "keyDown":
                    open_ime = ""
                    ime_updates = 0
                elif sub_type == "keyUp" and open_ime is not None:
                    if open_ime:
                        ime_sequences.append((open_ime, ime_updates))
                    open_ime = None
                    ime_updates = 0
                continue
            if sub_type == "keyDown":
                # Only character-bearing keydowns open a typed group; modifier
                # brackets carry no ``text`` and never pair with a hold.
                if not isinstance(text, str) or not text:
                    continue
                if last_char_release is not None:
                    gap = when - last_char_release
                    if gap <= effective_timing.char_gap_max_seconds + _BAND_EPSILON_SECONDS:
                        normal_gaps.append(gap)
                    elif (
                        effective_timing.typing_pause_min_seconds - _BAND_EPSILON_SECONDS
                        <= gap
                        <= effective_timing.typing_pause_max_seconds + _BAND_EPSILON_SECONDS
                    ):
                        pause_gaps.append(gap)
                    else:
                        normal_gaps.append(gap)
                char_groups.append((when, when))
            elif sub_type == "keyUp":
                # A character keyup closes the open group even though it carries
                # no text; the Shift bracket's own keyup must not steal the pair.
                if key == "Shift":
                    continue
                if char_groups:
                    started, _ = char_groups[-1]
                    char_groups[-1] = (started, when)
                    holds.append(when - started)
                    last_char_release = when
        elif method == IME_COMPOSITION_METHOD:
            if open_ime is not None:
                ime_updates += 1
        elif method == INSERT_TEXT_METHOD:
            committed = payload.get("text")
            if isinstance(committed, str) and committed and open_ime is not None:
                ime_sequences.append((committed, ime_updates))
                open_ime = None
                ime_updates = 0

    char_count = len(char_groups)
    verdict = InputSignatureVerdict(
        trusted_channel_only=not contaminated,
        no_script_dispatched_clicks=all(click.script_flag == 0 for click in clicks),
        every_click_has_trajectory=all(
            click.trajectory_points >= 1 and click.hold_seconds is not None for click in clicks
        ),
        click_holds_within_band=all(
            click.hold_seconds is not None
            and effective_timing.click_hold_min_seconds - _BAND_EPSILON_SECONDS
            <= click.hold_seconds
            <= effective_timing.click_hold_max_seconds + _BAND_EPSILON_SECONDS
            for click in clicks
        ),
        gaps_within_bands=all(
            effective_timing.char_gap_min_seconds - _BAND_EPSILON_SECONDS
            <= gap
            <= effective_timing.char_gap_max_seconds + _BAND_EPSILON_SECONDS
            for gap in normal_gaps
        )
        and all(
            effective_timing.typing_pause_min_seconds - _BAND_EPSILON_SECONDS
            <= gap
            <= effective_timing.typing_pause_max_seconds + _BAND_EPSILON_SECONDS
            for gap in pause_gaps
        ),
        pauses_within_cap=len(pause_gaps) <= effective_timing.typing_max_pauses_per_field,
    )
    return InputSignatureModel(
        clicks=tuple(clicks),
        typing=ModeledTyping(
            char_count=char_count,
            normal_gaps=tuple(normal_gaps),
            pause_gaps=tuple(pause_gaps),
            holds=tuple(holds),
            ime_sequences=tuple(ime_sequences),
        ),
        verdict=verdict,
    )
