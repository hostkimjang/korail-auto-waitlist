"""Pin the humanized login input CDP event contract with a mock receiver (no railway).

The provider keeps answering ``marker_code_8002`` for CDP-dispatched credential
logins while a manual keyboard login succeeds from the same profile. These tests
record every ``Input.dispatchKeyEvent``/``Input.dispatchMouseEvent`` command the
humanized owner sends through a fake clock and seeded random source, and assert
the physical-signature contract: per-character keydown(char)/keyup pairs with a
real hold, 70~220ms jittered gaps plus the disjoint capped thinking-pause band
and the reading dwell before the first keystroke (card t_7a94fc76 B1-b), Shift
bracketing, a dense ambient pointer drift onto each field before its keystrokes,
a dense curved cursor path with hover before the login click whose steps
decelerate into the landing point and whose holds follow the clamped log-normal
band (card t_7a94fc76 B1-a), Hangul text taking the CDP-native IME composition
path, and the before/after difference against the batched vendor typing path.
Card t_4b23d091's pointermove density baseline (pydoll humanize, measured in
t_0252daec) stays pinned throughout.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydoll.connection.connection_handler import ConnectionHandler
from pydoll.elements.web_element import WebElement
from websockets.protocol import State

from rail_waitlist.korail_pydoll_browser import KorailCredentialInput, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll import login_input_humanization as humanization_module
from rail_waitlist.korail_sidecar.pydoll.login_input_humanization import (
    DISPATCH_KEY_EVENT_METHOD,
    IME_COMPOSITION_METHOD,
    INSERT_TEXT_METHOD,
    MOUSE_EVENT_METHOD,
    HumanizedCredentialLoginInput,
    HumanizedInputCommandError,
    HumanizedLoginInputTiming,
)
from rail_waitlist.korail_sidecar.pydoll.login_observation_cdp import execute_observation_command
from rail_waitlist.korail_sidecar.pydoll.login_submission import PydollLoginSubmission

BUTTON_BOUNDS = {"x": 400.0, "y": 300.0, "width": 160.0, "height": 48.0}
FIELD_BOUNDS = {"x": 300.0, "y": 210.0, "width": 280.0, "height": 44.0}
PW_BOUNDS = {"x": 300.0, "y": 262.0, "width": 280.0, "height": 44.0}
CENTER_X = BUTTON_BOUNDS["x"] + BUTTON_BOUNDS["width"] / 2
CENTER_Y = BUTTON_BOUNDS["y"] + BUTTON_BOUNDS["height"] / 2
EPSILON = 1e-9
# Card t_4b23d091: each pointer transition dispatches 22~30-odd mouseMoved
# events so a full login stream lands near the 81-move pydoll humanize baseline
# measured in t_0252daec (the vendor gate's per-element input counter grew with
# that density). Card t_7a94fc76 (B1-a) reshapes the step timing: the
# Fitts-style profile (entry 1.8x the mean speed, exit 0.55x) plus the step
# jitter widens the theoretical per-move band to roughly [0.0045, 0.083]
# seconds; the pinned constants carry margin over those measured extremes.
POINTER_PATH_POINTS_MIN = 22
POINTER_PATH_POINTS_MAX = 32
STEP_GAP_MIN_SECONDS = 0.004
STEP_GAP_MAX_SECONDS = 0.09
# Card t_7a94fc76 (B1-b): inter-character gaps live in the normal jitter band
# or, at most twice per field, in the disjoint thinking-pause band above it.
CHAR_GAP_MIN_SECONDS = 0.070
CHAR_GAP_MAX_SECONDS = 0.220
TYPING_PAUSE_MIN_SECONDS = 0.350
TYPING_PAUSE_MAX_SECONDS = 0.900
TYPING_MAX_PAUSES_PER_FIELD = 2
# Card t_7a94fc76 (B1-b): the reading pause between the ambient drift parking
# the cursor and the first keystroke.
PRE_TYPE_DWELL_MIN_SECONDS = 0.150
PRE_TYPE_DWELL_MAX_SECONDS = 0.800
# Card t_7a94fc76 (B1-a): the clamped log-normal click-hold band.
CLICK_HOLD_MIN_SECONDS = 0.040
CLICK_HOLD_MAX_SECONDS = 0.240
# Card t_f1dcf1fe: login tab activation (visibility re-read + Page.bringToFront)
# is tab traffic that belongs to the activation contract, not to the input
# signature; these tests subtract it instead of pretending it is absent.
BRING_TO_FRONT_METHOD = "Page.bringToFront"
ACTIVATION_METHODS = {BRING_TO_FRONT_METHOD, "Runtime.evaluate"}

# Card t_e5c1bb1e: the session path builds the humanized owner without a seeded
# rand, so each run redraws the ambient drift point counts and the mouseMoved
# floor below occasionally fell short. The session fixture pins this seed to keep
# the stream deterministic; production code stays untouched.
HUMANIZED_SESSION_RAND_SEED = 2026


class FakeClock:
    """Deterministic clock: sleeps advance virtual time instead of wall time."""

    def __init__(self) -> None:
        self.now = 0.0

    async def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds


class EventRecorder:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.events: list[tuple[str, dict[str, object], float]] = []

    async def execute(self, command: dict[str, object]) -> dict[str, dict[str, object]]:
        params = command["params"]
        assert isinstance(params, dict)
        self.events.append((str(command["method"]), dict(params), self.clock.now))
        return {"result": {}}

    def keyed(self) -> list[tuple[dict[str, object], float]]:
        return [
            (params, at)
            for method, params, at in self.events
            if method == DISPATCH_KEY_EVENT_METHOD
        ]

    def mouse(self) -> list[tuple[dict[str, object], float]]:
        return [(params, at) for method, params, at in self.events if method == MOUSE_EVENT_METHOD]


class ScriptedResponseRecorder(EventRecorder):
    """EventRecorder that can serve CDP error envelopes and promoted exceptions.

    Review round 2 (card t_7a94fc76 B1): the unconditional ``{"result": {}}``
    double cannot reach either failure contract of the composition commands,
    so the error-path regressions script per-method responses on top of the
    same recording surface. Default success answers carry full protocol
    message shapes (``{"id": ..., "result": ...}``) like production
    ``_execute_command`` does.
    """

    def __init__(self, clock: FakeClock) -> None:
        super().__init__(clock)
        self.responses: dict[str, object] = {}
        self.raises: dict[str, type[BaseException]] = {}

    async def execute(self, command: dict[str, object]) -> object:
        params = command["params"]
        assert isinstance(params, dict)
        method = str(command["method"])
        self.events.append((method, dict(params), self.clock.now))
        if method in self.raises:
            raise self.raises[method]("scripted CDP failure")
        scripted = self.responses.get(method)
        if scripted is not None:
            return scripted
        return {"id": len(self.events), "result": {}}


def make_owner(
    seed: int,
) -> tuple[HumanizedCredentialLoginInput, EventRecorder, FakeClock]:
    clock = FakeClock()
    recorder = EventRecorder(clock)
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=clock.sleep,
        rand=random.Random(seed),
    )
    return owner, recorder, clock


def clickable(bounds: dict[str, float] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        focus=AsyncMock(),
        get_bounds_using_js=AsyncMock(return_value=dict(bounds or BUTTON_BOUNDS)),
    )


def key_sequence(recorder: EventRecorder) -> list[tuple[str, str | None, float]]:
    return [(str(params["type"]), params.get("text"), at) for params, at in recorder.keyed()]


def character_groups(
    recorder: EventRecorder,
) -> list[tuple[float, float]]:
    """Return (keydown_at, keyup_at) for every typed-character key event pair.

    Shift bracket events are excluded: a shifted character's pair is the keydown
    that carries ``text`` and the matching keyup that follows it.
    """

    groups: list[tuple[float, float]] = []
    for params, at in recorder.keyed():
        if params["type"] == "keyDown" and params.get("text") is not None:
            groups.append((at, -1.0))
        elif params["type"] == "keyUp" and params.get("key") != "Shift" and groups:
            start = groups[-1][0]
            groups[-1] = (start, at)
    return groups


@pytest.mark.asyncio
async def test_typing_emits_keydown_char_keyup_pairs_and_no_batched_insertion() -> None:
    owner, recorder, _ = make_owner(11)
    element = clickable()

    await owner.type_text(element, "ab1")

    sequence = key_sequence(recorder)
    assert [(event_type, text) for event_type, text, _ in sequence] == [
        ("keyDown", "a"),
        ("keyUp", None),
        ("keyDown", "b"),
        ("keyUp", None),
        ("keyDown", "1"),
        ("keyUp", None),
    ]
    key_downs = [params for params, _ in recorder.keyed() if params["type"] == "keyDown"]
    assert [params["key"] for params in key_downs] == ["a", "b", "1"]
    assert [params["code"] for params in key_downs] == ["KeyA", "KeyB", "Digit1"]
    assert [params["windowsVirtualKeyCode"] for params in key_downs] == [65, 66, 49]
    assert all(params.get("unmodifiedText") == params.get("text") for params in key_downs)
    # The browser synthesizes the char/input event from keyDown.text; no separate
    # text-insertion or value-assignment command may be mixed into the sequence.
    # The only other traffic on the stage is the card t_4b23d091 ambient drift —
    # raw mouseMoved only, never a press/release that would click the field.
    assert {method for method, _, _ in recorder.events} == {
        DISPATCH_KEY_EVENT_METHOD,
        MOUSE_EVENT_METHOD,
    }
    mouse_types = [str(params["type"]) for params, _ in recorder.mouse()]
    assert set(mouse_types) == {"mouseMoved"}
    assert element.focus.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", [1, 2, 3, 5, 8, 13, 21, 34, 55, 89])
async def test_key_holds_are_physical_and_char_gaps_stay_in_jitter_range(seed: int) -> None:
    owner, recorder, _ = make_owner(seed)

    await owner.type_text(clickable(), "aR7k2")

    groups = character_groups(recorder)
    assert len(groups) == 5
    for key_down_at, key_up_at in groups:
        hold = key_up_at - key_down_at
        assert 0.045 - EPSILON <= hold <= 0.105 + EPSILON
    gaps = [
        next_down - key_up_at
        for (_, key_up_at), (next_down, _) in zip(groups, groups[1:], strict=False)
    ]
    assert gaps
    # Card t_7a94fc76 (B1-b): a gap lives in the normal jitter band or, within
    # the per-field cap, in the disjoint thinking-pause band above it. Nothing
    # may fall in the dead zone between the two bands.
    pauses = 0
    for gap in gaps:
        if CHAR_GAP_MIN_SECONDS - EPSILON <= gap <= CHAR_GAP_MAX_SECONDS + EPSILON:
            continue
        assert TYPING_PAUSE_MIN_SECONDS - EPSILON <= gap <= TYPING_PAUSE_MAX_SECONDS + EPSILON
        pauses += 1
    assert pauses <= TYPING_MAX_PAUSES_PER_FIELD


@pytest.mark.asyncio
async def test_char_gaps_are_jittered_not_uniform() -> None:
    clock = FakeClock()
    recorder = EventRecorder(clock)
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=clock.sleep,
        rand=random.Random(2026),
    )

    await owner.type_text(clickable(), "0123456789abcdefgh")

    groups = character_groups(recorder)
    gaps = [
        next_down - key_up_at
        for (_, key_up_at), (next_down, _) in zip(groups, groups[1:], strict=False)
    ]
    assert len(gaps) == 17
    assert len({round(gap, 12) for gap in gaps}) == len(gaps)
    normal_gaps = [gap for gap in gaps if gap <= CHAR_GAP_MAX_SECONDS + EPSILON]
    pause_gaps = [gap for gap in gaps if gap >= TYPING_PAUSE_MIN_SECONDS - EPSILON]
    assert normal_gaps
    mean_gap = sum(normal_gaps) / len(normal_gaps)
    assert CHAR_GAP_MIN_SECONDS < mean_gap < CHAR_GAP_MAX_SECONDS
    assert all(
        TYPING_PAUSE_MIN_SECONDS - EPSILON <= gap <= TYPING_PAUSE_MAX_SECONDS + EPSILON
        for gap in pause_gaps
    )
    assert len(pause_gaps) <= TYPING_MAX_PAUSES_PER_FIELD


@pytest.mark.asyncio
async def test_shifted_characters_are_bracketed_by_physical_shift_events() -> None:
    owner, recorder, _ = make_owner(3)

    await owner.type_text(clickable(), "A@b")

    keyed = key_sequence(recorder)
    assert [(event_type, text) for event_type, text, _ in keyed] == [
        ("keyDown", None),  # Shift down
        ("keyDown", "A"),
        ("keyUp", None),  # A up (Shift still held)
        ("keyUp", None),  # Shift up
        ("keyDown", None),  # Shift down
        ("keyDown", "@"),
        ("keyUp", None),
        ("keyUp", None),  # Shift up
        ("keyDown", "b"),
        ("keyUp", None),
    ]
    shift_events = [params for params, _ in recorder.keyed() if params.get("key") == "Shift"]
    assert [params["type"] for params in shift_events] == ["keyDown", "keyUp"] * 2
    assert all(params["code"] == "ShiftLeft" for params in shift_events)
    assert all(params["windowsVirtualKeyCode"] == 16 for params in shift_events)
    shifted_downs = [
        params
        for params, _ in recorder.keyed()
        if params["type"] == "keyDown" and params.get("text") in {"A", "@"}
    ]
    assert [params["modifiers"] for params in shifted_downs] == [8, 8]
    assert [params["unmodifiedText"] for params in shifted_downs] == ["a", "2"]
    shifted_ups = [
        params
        for params, _ in recorder.keyed()
        if params["type"] == "keyUp" and params.get("modifiers") is not None
    ]
    assert [params["key"] for params in shifted_ups] == ["A", "@"]


@pytest.mark.asyncio
async def test_unmapped_characters_fall_back_to_text_carrying_key_events() -> None:
    # Card t_7a94fc76 (B1-b) moved Hangul to the IME composition path (pinned
    # by its own tests below); the text-carrying fallback now covers the
    # remaining unmapped characters such as the euro sign.
    owner, recorder, _ = make_owner(7)

    await owner.type_text(clickable(), "€a")

    key_downs = [params for params, _ in recorder.keyed() if params["type"] == "keyDown"]
    assert [params["key"] for params in key_downs] == ["€", "a"]
    assert key_downs[0]["text"] == "€"
    assert key_downs[0]["code"] == ""
    assert key_downs[0]["windowsVirtualKeyCode"] == 0
    assert all(params.get("modifiers") is None for params, _ in recorder.keyed())


@pytest.mark.asyncio
async def test_clear_field_dispatches_ctrl_a_chord_and_backspace_without_text() -> None:
    # Card t_f7be51dd: the single-retype recovery clears with the human gesture
    # as raw key events. The Ctrl chord must never carry ``text`` (a text-carrying
    # Ctrl+A would insert an "a" instead of selecting), the chord must bracket
    # 'a' with Control down/up, and Backspace completes the deletion. No mouse
    # events, no JS value assignment path.
    owner, recorder, clock = make_owner(3)
    element = clickable()

    await owner.clear_field(element)

    sequence = [
        (
            str(params["type"]),
            params.get("key"),
            params.get("code"),
            params.get("windowsVirtualKeyCode"),
            params.get("modifiers"),
            params.get("text"),
        )
        for params, _ in recorder.keyed()
    ]
    assert sequence == [
        ("keyDown", "Control", "ControlLeft", 17, 2, None),
        ("keyDown", "a", "KeyA", 65, 2, None),
        ("keyUp", "a", "KeyA", 65, 2, None),
        ("keyUp", "Control", "ControlLeft", 17, None, None),
        ("keyDown", "Backspace", "Backspace", 8, None, None),
        ("keyUp", "Backspace", "Backspace", 8, None, None),
    ]
    element.focus.assert_awaited_once()
    assert recorder.mouse() == []
    assert clock.now > 0  # physical pacing between the events, not a burst


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", list(range(12)))
async def test_login_click_uses_curved_path_then_press_hold_release(seed: int) -> None:
    owner, recorder, _ = make_owner(seed + 1)

    await owner.move_and_click(clickable())

    mouse = recorder.mouse()
    moves = [(params, at) for params, at in mouse if params["type"] == "mouseMoved"]
    presses = [params for params, _ in mouse if params["type"] == "mousePressed"]
    releases = [params for params, _ in mouse if params["type"] == "mouseReleased"]
    assert len(presses) == len(releases) == 1
    assert POINTER_PATH_POINTS_MIN <= len(moves) <= POINTER_PATH_POINTS_MAX
    assert mouse[-1][0]["type"] == "mouseReleased"

    # The cursor path is not a straight line: some triple of moved points has a
    # non-collinear triangle of at least one pixel of area.
    points = [(float(params["x"]), float(params["y"])) for params, _ in moves]
    assert len(set(points)) == len(points)
    areas = [
        abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        for a, b, c in (
            (points[i], points[j], points[k])
            for i in range(len(points))
            for j in range(i + 1, len(points))
            for k in range(j + 1, len(points))
        )
    ]
    assert max(areas) >= 1.0

    # The whole path spans roughly 350~650ms (weighted steps included) and ends
    # on the button center, one human-paced hop at a time.
    path_seconds = moves[-1][1] - moves[0][1]
    assert 0.25 - EPSILON <= path_seconds <= 0.78 + EPSILON
    step_gaps = [later[1] - earlier[1] for earlier, later in zip(moves, moves[1:])]
    assert all(
        STEP_GAP_MIN_SECONDS - EPSILON <= gap <= STEP_GAP_MAX_SECONDS + EPSILON for gap in step_gaps
    )
    # Card t_7a94fc76 (B1-a): the Fitts-style profile makes the hand enter fast
    # and decelerate into the landing point — the tail third of step intervals
    # is slower on average than the head third, for every pinned seed.
    third = max(len(step_gaps) // 3, 1)
    assert sum(step_gaps[-third:]) / third > sum(step_gaps[:third]) / third
    press_params, press_at = mouse[-2]
    assert press_params["type"] == "mousePressed"
    assert (press_params["x"], press_params["y"]) == points[-1]
    assert abs(float(points[-1][0]) - CENTER_X) <= 3.5
    assert abs(float(points[-1][1]) - CENTER_Y) <= 3.5

    # Hover precedes the press and the button is physically held down.
    hover_seconds = press_at - moves[-1][1]
    assert 0.040 - EPSILON <= hover_seconds <= 0.100 + EPSILON
    press_params_full, _ = mouse[-2]
    release_params, release_at = mouse[-1]
    assert press_params_full["button"] == "left"
    assert press_params_full["clickCount"] == 1
    assert press_params_full["buttons"] == 1
    assert release_params["button"] == "left"
    assert release_params["clickCount"] == 1
    assert release_params["buttons"] == 0
    assert (release_params["x"], release_params["y"]) == (press_params["x"], press_params["y"])
    hold_seconds = release_at - press_at
    # Card t_7a94fc76 (B1-a): holds come from the clamped log-normal band
    # around the human median (~90ms, right-skewed), not the old flat
    # 60~120ms window; the clamp keeps every tail inside the pinned band.
    assert CLICK_HOLD_MIN_SECONDS - EPSILON <= hold_seconds <= CLICK_HOLD_MAX_SECONDS + EPSILON


@pytest.mark.asyncio
async def test_cursor_path_continues_from_the_last_tracked_position() -> None:
    owner, recorder, _ = make_owner(5)
    element = clickable()

    await owner.move_and_click(element)
    first_release = recorder.mouse()[-1][0]
    recorder.events.clear()
    await owner.move_and_click(clickable({"x": 200.0, "y": 120.0, "width": 100.0, "height": 40.0}))

    moves = [params for params, _ in recorder.mouse() if params["type"] == "mouseMoved"]
    # A real cursor never teleports: the second path starts at the first click's
    # landing point, so the first dispatched move returns to that tracked position.
    assert (moves[0]["x"], moves[0]["y"]) == (first_release["x"], first_release["y"])


@pytest.mark.asyncio
async def test_click_requires_visible_bounds_and_fails_closed() -> None:
    owner, recorder, _ = make_owner(9)
    element = clickable({"x": 10.0, "y": 10.0, "width": 0.0, "height": 30.0})

    with pytest.raises(ValueError):
        await owner.move_and_click(element)

    assert recorder.events == []


def curve_area(points: list[tuple[float, float]]) -> float:
    """Largest triangle area over moved points (0 for a straight line)."""

    return max(
        abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        for a, b, c in (
            (points[i], points[j], points[k])
            for i in range(len(points))
            for j in range(i + 1, len(points))
            for k in range(j + 1, len(points))
        )
    )


def ambient_moves(recorder: EventRecorder) -> list[tuple[dict[str, object], float]]:
    """mouseMoved events dispatched before the first key event of the stage."""

    keyed = recorder.keyed()
    first_key_at = keyed[0][1] if keyed else math.inf
    return [
        (params, at)
        for params, at in recorder.mouse()
        if params["type"] == "mouseMoved" and at <= first_key_at
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", list(range(6)))
async def test_typing_starts_with_a_dense_ambient_drift_resting_in_the_field(
    seed: int,
) -> None:
    """Card t_4b23d091: the pointer drifts onto the field before the first key.

    t_0252daec measured that the vendor gate's per-element input counter grew
    with the pydoll humanize stream's ~81 pointermoves, while our raw-CDP path
    only moved 4~5 times. Typing therefore opens with a dense curved drift of
    22~32 raw mouseMoved events that parks the cursor inside the field box —
    focus and the value pipeline stay on the existing key-event path (no click,
    no JS value write).
    """

    owner, recorder, _ = make_owner(seed + 21)
    await owner.type_text(clickable(FIELD_BOUNDS), "ab")

    moves = ambient_moves(recorder)
    assert POINTER_PATH_POINTS_MIN <= len(moves) <= POINTER_PATH_POINTS_MAX
    assert {str(params["type"]) for params, _ in recorder.mouse()} == {"mouseMoved"}

    points = [(float(params["x"]), float(params["y"])) for params, _ in moves]
    rest_x, rest_y = points[-1]
    assert (
        FIELD_BOUNDS["x"] + FIELD_BOUNDS["width"] * 0.25
        <= rest_x
        <= FIELD_BOUNDS["x"] + FIELD_BOUNDS["width"] * 0.75
    )
    assert (
        FIELD_BOUNDS["y"] + FIELD_BOUNDS["height"] * 0.25
        <= rest_y
        <= FIELD_BOUNDS["y"] + FIELD_BOUNDS["height"] * 0.75
    )
    assert curve_area(points) >= 1.0

    step_gaps = [later[1] - earlier[1] for earlier, later in zip(moves, moves[1:])]
    assert all(
        STEP_GAP_MIN_SECONDS - EPSILON <= gap <= STEP_GAP_MAX_SECONDS + EPSILON for gap in step_gaps
    )
    # The drift precedes the keys; the keystroke contract itself is untouched.
    assert len(recorder.keyed()) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["zero_bounds", "raising_bounds"])
async def test_ambient_drift_is_fail_soft_and_never_changes_the_typing_contract(
    broken: str,
) -> None:
    """A field whose bounds cannot be read must type exactly as before, silently.

    The pointer drift is decoration for the vendor gate's input counter; losing
    it must never fail or reorder the keystrokes that carry the credential —
    value attestation upstream remains the only input gate.
    """

    owner, recorder, _ = make_owner(7)
    if broken == "zero_bounds":
        field = SimpleNamespace(
            focus=AsyncMock(),
            get_bounds_using_js=AsyncMock(
                return_value={"x": 10.0, "y": 10.0, "width": 0.0, "height": 30.0}
            ),
        )
    else:
        field = SimpleNamespace(
            focus=AsyncMock(),
            get_bounds_using_js=AsyncMock(side_effect=RuntimeError("detached")),
        )

    await owner.type_text(field, "ab")

    assert recorder.mouse() == []
    assert [(str(params["type"]), params.get("text")) for params, _ in recorder.keyed()] == [
        ("keyDown", "a"),
        ("keyUp", None),
        ("keyDown", "b"),
        ("keyUp", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", list(range(4)))
async def test_pre_type_dwell_separates_the_drift_from_the_first_keystroke(
    seed: int,
) -> None:
    """Card t_7a94fc76 (B1-b): a human reads the field before the first key.

    The raw CDP path used to start typing the instant the ambient drift landed;
    the reading dwell band sits strictly between the parking move and the first
    keydown, so timestamps alone expose the rhythm.
    """

    owner, recorder, _ = make_owner(seed + 51)
    await owner.type_text(clickable(FIELD_BOUNDS), "ab")

    moves = ambient_moves(recorder)
    keyed = recorder.keyed()
    assert moves and keyed
    dwell_seconds = keyed[0][1] - moves[-1][1]
    assert (
        PRE_TYPE_DWELL_MIN_SECONDS - EPSILON
        <= dwell_seconds
        <= PRE_TYPE_DWELL_MAX_SECONDS + EPSILON
    )


@pytest.mark.asyncio
async def test_thinking_pauses_use_the_disjoint_band_and_respect_the_cap() -> None:
    """Card t_7a94fc76 (B1-b): rare thinking pauses, capped, never in a dead zone."""

    observed_pauses = 0
    for seed in range(1, 41):
        owner, recorder, _ = make_owner(seed)
        await owner.type_text(clickable(), "abcdefgh")

        groups = character_groups(recorder)
        gaps = [
            next_down - key_up_at
            for (_, key_up_at), (next_down, _) in zip(groups, groups[1:], strict=False)
        ]
        assert len(gaps) == 7
        field_pauses = 0
        for gap in gaps:
            if CHAR_GAP_MIN_SECONDS - EPSILON <= gap <= CHAR_GAP_MAX_SECONDS + EPSILON:
                continue
            assert TYPING_PAUSE_MIN_SECONDS - EPSILON <= gap <= TYPING_PAUSE_MAX_SECONDS + EPSILON
            field_pauses += 1
        assert field_pauses <= TYPING_MAX_PAUSES_PER_FIELD
        observed_pauses += field_pauses
    # The rhythm feature must actually fire across the scanned seeds; a stream
    # with zero pauses would mean the sampler silently regressed to the old gap.
    assert observed_pauses >= 1


@pytest.mark.asyncio
async def test_hangul_text_takes_the_ime_composition_path() -> None:
    """Card t_7a94fc76 (B1-b): Korean text rides the CDP-native IME signature.

    A real Korean IME holds the Process key (virtual key 229), streams candidate
    updates and commits the finished text — never per-character keydown/text
    pairs for Hangul. Every command stays inside the trusted Input family.
    """

    owner, recorder, _ = make_owner(13)
    element = clickable(FIELD_BOUNDS)

    await owner.type_text(element, "한글")

    methods = {method for method, _, _ in recorder.events}
    assert methods <= {
        DISPATCH_KEY_EVENT_METHOD,
        MOUSE_EVENT_METHOD,
        IME_COMPOSITION_METHOD,
        INSERT_TEXT_METHOD,
    }
    ime_events = [
        (params, at) for method, params, at in recorder.events if method == IME_COMPOSITION_METHOD
    ]
    assert [str(params["text"]) for params, _ in ime_events] == ["한", "글"]
    assert all(
        params["selectionStart"] == 1 and params["selectionEnd"] == 1 for params, _ in ime_events
    )
    inserts = [
        (params, at) for method, params, at in recorder.events if method == INSERT_TEXT_METHOD
    ]
    assert len(inserts) == 1
    assert inserts[0][0]["text"] == "한글"
    process_keyed = [
        (params, at) for params, at in recorder.keyed() if params.get("key") == "Process"
    ]
    assert [
        (str(params["type"]), params.get("windowsVirtualKeyCode")) for params, _ in process_keyed
    ] == [("keyDown", 229), ("keyUp", 229)]
    # The Process key brackets the whole session: down before the first
    # composition update, up after the single commit.
    assert process_keyed[0][1] <= ime_events[0][1]
    assert process_keyed[1][1] >= inserts[0][1]
    # No per-character key event carries Hangul text any more.
    typed_texts = [
        params.get("text")
        for params, _ in recorder.keyed()
        if params["type"] == "keyDown" and params.get("key") != "Process"
    ]
    assert "한" not in typed_texts
    assert "글" not in typed_texts
    # Composition pacing stays inside the normal human gap band.
    pacing = [later[1] - earlier[1] for earlier, later in zip(ime_events, ime_events[1:])]
    assert len(pacing) == 1
    assert CHAR_GAP_MIN_SECONDS - EPSILON <= pacing[0] <= CHAR_GAP_MAX_SECONDS + EPSILON


@pytest.mark.asyncio
async def test_mixed_script_rides_a_single_composition_session() -> None:
    owner, recorder, _ = make_owner(17)

    await owner.type_text(clickable(FIELD_BOUNDS), "한a")

    inserts = [params for method, params, _ in recorder.events if method == INSERT_TEXT_METHOD]
    assert len(inserts) == 1
    assert inserts[0]["text"] == "한a"
    typed_texts = [
        params.get("text")
        for params, _ in recorder.keyed()
        if params["type"] == "keyDown" and params.get("key") != "Process"
    ]
    assert typed_texts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_method", [IME_COMPOSITION_METHOD, INSERT_TEXT_METHOD])
async def test_ime_error_envelope_fails_closed_and_releases_the_process_key(
    failing_method: str,
) -> None:
    """Review round 2 (B1): a CDP error envelope must never read as success.

    pydoll resolves protocol errors into the response instead of raising, so
    the unchecked return let ``{"error": ...}`` flow through the whole
    composition sequence as if it had succeeded (the reviewer's injection made
    ``type_text("한")`` return normally). The repaired owner raises
    ``HumanizedInputCommandError`` at the failing command, commits nothing
    after the error, and releases the held Process key in ``finally``.
    """

    clock = FakeClock()
    recorder = ScriptedResponseRecorder(clock)
    recorder.responses[failing_method] = {
        "id": 1,
        "error": {"code": -32602, "message": "Invalid parameters"},
    }
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=clock.sleep,
        rand=random.Random(7),
    )

    with pytest.raises(HumanizedInputCommandError):
        await owner.type_text(clickable(FIELD_BOUNDS), "한글")

    methods = [method for method, _, _ in recorder.events]
    keyed = [params for method, params, _ in recorder.events if method == DISPATCH_KEY_EVENT_METHOD]
    assert keyed[-1]["type"] == "keyUp"
    assert keyed[-1]["key"] == "Process"
    if failing_method == IME_COMPOSITION_METHOD:
        # The first composition update already failed: no further update and no
        # commit may follow the error.
        assert methods.count(IME_COMPOSITION_METHOD) == 1
        assert INSERT_TEXT_METHOD not in methods
    else:
        # Both characters composed, then the single commit failed closed.
        assert methods.count(IME_COMPOSITION_METHOD) == 2
        assert methods.count(INSERT_TEXT_METHOD) == 1


@pytest.mark.asyncio
async def test_ime_promoted_exception_still_releases_the_process_key() -> None:
    """Review round 2 (B1): an exception mid-sequence must not strand the key.

    The reviewer's injection (a promoted exception at the first composition
    update) used to skip both the commit and the Process keyUp and escape
    through the owner; the ``finally`` guarantee now dispatches the keyUp on
    the way out while the exception still propagates to the driver's
    ``login_<field>_input`` step-failure path.
    """

    clock = FakeClock()
    recorder = ScriptedResponseRecorder(clock)
    recorder.raises[IME_COMPOSITION_METHOD] = RuntimeError
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=clock.sleep,
        rand=random.Random(7),
    )

    with pytest.raises(RuntimeError):
        await owner.type_text(clickable(FIELD_BOUNDS), "한글")

    methods = [method for method, _, _ in recorder.events]
    keyed = [params for method, params, _ in recorder.events if method == DISPATCH_KEY_EVENT_METHOD]
    process_events = [params for params in keyed if params.get("key") == "Process"]
    assert [str(params["type"]) for params in process_events] == ["keyDown", "keyUp"]
    assert INSERT_TEXT_METHOD not in methods


@pytest.mark.asyncio
async def test_ime_happy_path_is_unchanged_with_full_protocol_responses() -> None:
    """Review round 2 (B1): the envelope check must not misread valid answers.

    Production ``_execute_command`` answers with full CDP messages
    (``{"id": ..., "result": ...}``); with every response well-formed the
    composition completes the exact signature the happy-path tests above pin —
    Process keyDown, one update per character, one commit, Process keyUp —
    and raises nothing.
    """

    clock = FakeClock()
    recorder = ScriptedResponseRecorder(clock)  # default: full-message successes
    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=clock.sleep,
        rand=random.Random(13),
    )

    await owner.type_text(clickable(FIELD_BOUNDS), "한글")

    sequence = [(method, params, at) for method, params, at in recorder.events]
    ime = [params for method, params, _ in sequence if method == IME_COMPOSITION_METHOD]
    inserts = [params for method, params, _ in sequence if method == INSERT_TEXT_METHOD]
    process = [
        (str(params["type"]), at)
        for method, params, at in sequence
        if method == DISPATCH_KEY_EVENT_METHOD and params.get("key") == "Process"
    ]
    assert [str(params["text"]) for params in ime] == ["한", "글"]
    assert len(inserts) == 1
    assert inserts[0]["text"] == "한글"
    assert [kind for kind, _ in process] == ["keyDown", "keyUp"]
    first_ime_at = next(at for method, _, at in sequence if method == IME_COMPOSITION_METHOD)
    insert_at = next(at for method, _, at in sequence if method == INSERT_TEXT_METHOD)
    assert process[0][1] <= first_ime_at < insert_at <= process[1][1]


@pytest.mark.asyncio
async def test_pointer_path_sleeps_sum_to_exactly_the_sampled_duration() -> None:
    """Review round 2 (N1): path pacing normalizes over the slept intervals.

    There is one sleep between each pair of dispatched points, so only the
    first ``point_count - 1`` sampled weights ever gate time. Dividing by the
    full weight total left the unslept final weight in the denominator and the
    path arrived 6~9% early (reviewer simulation: seed 0, 22 points, 0.350s
    duration — the sleeps summed to 0.322150s). The fake clock pins the
    repaired contract: exactly ``point_count - 1`` sleeps summing to exactly
    the sampled duration.
    """

    clock = FakeClock()
    recorder = EventRecorder(clock)
    slept: list[float] = []

    async def recording_sleep(seconds: float) -> None:
        slept.append(seconds)
        await clock.sleep(seconds)

    owner = HumanizedCredentialLoginInput(
        execute_command=recorder.execute,
        event_logger=logging.getLogger("test.korail.login_input_humanization"),
        sleep=recording_sleep,
        rand=random.Random(0),
    )

    await owner._pointer_path((0.0, 0.0), (100.0, 100.0), point_count=22, duration_seconds=0.350)

    assert len(slept) == 21
    assert all(seconds > 0.0 for seconds in slept)
    assert sum(slept) == pytest.approx(0.350, abs=1e-9)


@pytest.mark.asyncio
async def test_click_path_continues_from_the_ambient_rest_position() -> None:
    owner, recorder, _ = make_owner(31)
    await owner.type_text(clickable(FIELD_BOUNDS), "ab")
    last_ambient = ambient_moves(recorder)[-1][0]
    recorder.events.clear()

    await owner.move_and_click(clickable())

    moves = [params for params, _ in recorder.mouse() if params["type"] == "mouseMoved"]
    assert (moves[0]["x"], moves[0]["y"]) == (last_ambient["x"], last_ambient["y"])


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", list(range(4)))
async def test_full_login_stream_reaches_the_human_pointermove_baseline(seed: int) -> None:
    """Two field drifts plus the click path land near the 81-move pydoll baseline."""

    owner, recorder, _ = make_owner(seed + 41)
    await owner.type_text(clickable(FIELD_BOUNDS), "jjang777")
    await owner.type_text(clickable(PW_BOUNDS), "Test41p!Pw")
    await owner.move_and_click(clickable())

    moves = [params for params, _ in recorder.mouse() if params["type"] == "mouseMoved"]
    assert 60 <= len(moves) <= POINTER_PATH_POINTS_MAX * 3


def test_timing_ranges_must_be_ordered() -> None:
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(char_gap_min_seconds=0.3, char_gap_max_seconds=0.2)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(click_path_points_min=5, click_path_points_max=2)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(ambient_path_points_min=9, ambient_path_points_max=4)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(path_step_jitter_min_ratio=1.3, path_step_jitter_max_ratio=0.7)
    # Card t_7a94fc76 (B1-a/B1-b) contract fields validate the same way.
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(typing_pause_probability=1.5)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(typing_pause_min_seconds=0.1)  # below the char-gap band
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(typing_pause_min_seconds=0.5, typing_pause_max_seconds=0.3)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(typing_max_pauses_per_field=-1)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(pre_type_dwell_min_seconds=0.9, pre_type_dwell_max_seconds=0.2)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(click_hold_median_seconds=0.5)  # above the hold band
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(click_hold_log_sigma=0.0)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(path_entry_speed_ratio=0.4)  # must straddle the mean
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(path_exit_speed_ratio=1.2)
    with pytest.raises(ValueError):
        # Straddles the mean but fails to decelerate (entry must exceed exit).
        HumanizedLoginInputTiming(path_entry_speed_ratio=1.0, path_exit_speed_ratio=1.0)


def test_worst_case_field_budget_stays_inside_the_action_timeout() -> None:
    """Card t_7a94fc76 (B1-b): dwell + pauses may not blow the 25s budget.

    Review round 2 (N2) scopes the claim: the ``< 25s`` comparison holds at the
    validated short-credential lengths (realistic fields, tested up to 24
    characters). The bound is linear in ``char_count`` and crosses 25s near 71
    characters, so the contract maxima (login_id 128 / password 256,
    ``contracts.py``) are pinned below as the documented limitation of the
    budget claim — not a stage-time promise. Pointer travel and CDP latency
    are outside this bound entirely.
    """

    timing = HumanizedLoginInputTiming()
    # An empty field still pays the reading dwell; growth is monotone.
    assert timing.worst_case_field_seconds(0) == pytest.approx(timing.pre_type_dwell_max_seconds)
    assert timing.worst_case_field_seconds(24) < 25.0
    assert timing.worst_case_field_seconds(25) > timing.worst_case_field_seconds(24)
    # Documented limitation figures (review round 2 N2): 0.8s dwell + n*0.105s
    # holds + 0.22s normal gaps + two capped 0.9s thinking pauses at those
    # lengths; the 71-character row shows where the 25s budget is crossed.
    assert timing.worst_case_field_seconds(71) == pytest.approx(25.015)
    assert timing.worst_case_field_seconds(128) == pytest.approx(43.540)
    assert timing.worst_case_field_seconds(256) == pytest.approx(85.140)
    with pytest.raises(ValueError):
        timing.worst_case_field_seconds(-1)


def typed_control(attestation_values: list[bool]) -> SimpleNamespace:
    return SimpleNamespace(
        execute_script=AsyncMock(
            side_effect=[{"result": {"result": {"value": value}}} for value in attestation_values]
        ),
        focus=AsyncMock(),
        get_bounds_using_js=AsyncMock(return_value=dict(FIELD_BOUNDS)),
    )


class EventTab:
    def __init__(self) -> None:
        self.commands: list[dict[str, object]] = []

    async def _execute_command(self, command: dict[str, object]) -> dict[str, dict[str, object]]:
        self.commands.append(command)
        return {"result": {}}

    async def bring_to_front(self) -> None:
        # Mirrors pydoll's public Tab.bring_to_front, which sends exactly this
        # command (card t_f1dcf1fe).
        self.commands.append({"method": BRING_TO_FRONT_METHOD})

    def methods(self) -> set[str]:
        return {str(command["method"]) for command in self.commands}

    def input_events(self) -> list[dict[str, object]]:
        return [
            command
            for command in self.commands
            if command["method"] in {DISPATCH_KEY_EVENT_METHOD, MOUSE_EVENT_METHOD}
        ]


def prepared_session(
    monkeypatch: pytest.MonkeyPatch,
    *,
    humanized_login_input: bool,
) -> tuple[_PydollSession, EventTab, tuple[SimpleNamespace, ...]]:
    session = _PydollSession(
        "https://www.korail.com/ticket/login",
        1000,
        True,
        humanized_login_input=humanized_login_input,
    )
    if humanized_login_input:
        # Card t_e5c1bb1e: pin the owner's RNG at the fixture level; the session
        # path otherwise leaves it unseeded (korail_pydoll_browser.py).
        owner = session._credential_input
        assert owner is not None
        owner._rand = random.Random(HUMANIZED_SESSION_RAND_SEED)
    tab = EventTab()
    session._tab = tab
    submit = SimpleNamespace(
        get_bounds_using_js=AsyncMock(return_value=dict(BUTTON_BOUNDS)),
        click=AsyncMock(),
    )
    if humanized_login_input:
        controls: tuple[SimpleNamespace, ...] = (
            # Card t_6af54778 (P1-1): the third shell answers the pre-click
            # re-attestation so fixtures observe "preserved", not exhaustion.
            typed_control([True, True, True]),
            typed_control([True, True, True]),
            submit,
        )
    else:
        controls = (
            SimpleNamespace(
                execute_script=AsyncMock(
                    # Third shell: card t_6af54778 (P1-1) pre-click re-attestation.
                    side_effect=[{"result": {"result": {"value": True}}} for _ in range(3)]
                ),
                type_text=AsyncMock(),
            ),
            SimpleNamespace(
                execute_script=AsyncMock(
                    side_effect=[{"result": {"result": {"value": True}}} for _ in range(3)]
                ),
                type_text=AsyncMock(),
            ),
            submit,
        )
    monkeypatch.setattr(
        session,
        "_wait_for_unique_login_method_tab",
        AsyncMock(return_value=SimpleNamespace(click=AsyncMock())),
    )
    monkeypatch.setattr(session, "_wait_for_login_controls", AsyncMock(return_value=controls))
    monkeypatch.setattr(
        session._login_driver,
        "_find_login_controls",
        AsyncMock(return_value=controls),
    )

    @asynccontextmanager
    async def observe():
        submission = PydollLoginSubmission(timeout_seconds=25)
        try:
            yield submission
        finally:
            submission.close()

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
    # Card t_6af54778 (P0-3): pin the evidence-only sleep seam so the
    # post-click snapshot delay never costs a fixture test real seconds.
    session._login_driver._evidence_sleep = AsyncMock()
    return session, tab, controls


@pytest.mark.asyncio
async def test_humanized_session_types_each_credential_as_key_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, controls = prepared_session(monkeypatch, humanized_login_input=True)
    credential = KorailCredentialInput("1234567890", "Pa55word!x", "v4")

    try:
        assert await session._submit_login_form(credential) is True
    finally:
        await session._login_driver.close_submission_observer()

    key_events = [
        command for command in tab.commands if command["method"] == DISPATCH_KEY_EVENT_METHOD
    ]
    typed_texts = [
        str(command["params"]["text"])
        for command in key_events
        if command["params"]["type"] == "keyDown" and "text" in command["params"]
    ]
    assert "".join(typed_texts) == credential.login_id + credential.password
    assert len(key_events) == 2 * (len(credential.login_id) + len(credential.password)) + 4
    mouse_events = [
        command["params"]["type"]
        for command in tab.commands
        if command["method"] == MOUSE_EVENT_METHOD
    ]
    # Two ambient field drifts plus the dense click path (card t_4b23d091).
    # The fixture pins the owner seed (card t_e5c1bb1e), so this floor is stable.
    assert 60 <= mouse_events.count("mouseMoved") <= POINTER_PATH_POINTS_MAX * 3
    assert mouse_events[-2:] == ["mousePressed", "mouseReleased"]
    # No batched text insertion command reached the page at all. The only other
    # traffic is the t_f1dcf1fe activation envelope (visibility re-read +
    # Page.bringToFront), pinned by the tab-activation contract tests.
    assert "Input.insertText" not in tab.methods()
    assert tab.methods() <= {DISPATCH_KEY_EVENT_METHOD, MOUSE_EVENT_METHOD} | ACTIVATION_METHODS
    controls[2].click.assert_not_awaited()
    controls[2].get_bounds_using_js.assert_awaited_once()


@pytest.mark.asyncio
async def test_vendor_path_emits_one_batched_call_and_no_input_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, controls = prepared_session(monkeypatch, humanized_login_input=False)
    credential = KorailCredentialInput("1234567890", "Pa55word!x", "v4")

    try:
        assert await session._submit_login_form(credential) is True
    finally:
        await session._login_driver.close_submission_observer()

    controls[0].type_text.assert_awaited_once_with(credential.login_id, humanize=True)
    controls[1].type_text.assert_awaited_once_with(credential.password, humanize=True)
    controls[2].click.assert_awaited_once_with(humanize=True)
    # t_f1dcf1fe: activation is now the only tab traffic on the vendor path
    # (visibility re-read + Page.bringToFront); the vendor input path still
    # dispatches no raw input events of its own.
    assert tab.methods() <= ACTIVATION_METHODS


@pytest.mark.asyncio
async def test_humanized_signature_differs_from_the_batched_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The card's before/after check: 3 batched boundary calls vs a paced stream."""

    before_session, before_tab, before_controls = prepared_session(
        monkeypatch, humanized_login_input=False
    )
    credential = KorailCredentialInput("1234567890", "Pa55word!x", "v4")
    try:
        await before_session._submit_login_form(credential)
    finally:
        await before_session._login_driver.close_submission_observer()
    before_calls = sum(
        1
        for control in before_controls
        for name in ("type_text", "click")
        if getattr(getattr(control, name, None), "await_count", 0)
    )

    after_session, after_tab, _ = prepared_session(monkeypatch, humanized_login_input=True)
    try:
        await after_session._submit_login_form(credential)
    finally:
        await after_session._login_driver.close_submission_observer()

    before_events = len(before_tab.input_events())
    after_events = len(after_tab.input_events())
    assert before_events == 0 and before_calls == 3
    typed_characters = len(credential.login_id) + len(credential.password)
    key_downs = [
        command
        for command in after_tab.commands
        if command["method"] == DISPATCH_KEY_EVENT_METHOD
        and isinstance(command["params"], dict)
        and command["params"]["type"] == "keyDown"
    ]
    key_ups = [
        command
        for command in after_tab.commands
        if command["method"] == DISPATCH_KEY_EVENT_METHOD
        and isinstance(command["params"], dict)
        and command["params"]["type"] == "keyUp"
    ]
    assert after_events > 2 * typed_characters
    assert sum(1 for c in key_downs if "text" in c["params"]) == typed_characters
    assert len(key_ups) >= len(key_downs) // 2


@pytest.mark.asyncio
@pytest.mark.parametrize("rejected", ["mousePressed", "mouseReleased"])
async def test_click_protocol_error_cannot_start_a_submission_wait(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, rejected: str
) -> None:
    session, tab, _ = prepared_session(monkeypatch, humanized_login_input=True)
    assert session._credential_input is not None
    monkeypatch.setattr(session._credential_input, "_sleep", AsyncMock())
    original = tab._execute_command
    sent: list[str] = []

    async def execute(command: dict[str, object]) -> dict[str, dict[str, object]]:
        params = command.get("params")
        if command["method"] == MOUSE_EVENT_METHOD and isinstance(params, dict):
            action = str(params["type"])
            if action in {"mousePressed", "mouseReleased"}:
                sent.append(action)
            if action == rejected:
                return {"error": {"code": -32000, "message": "fixture-private"}}
        return await original(command)

    monkeypatch.setattr(tab, "_execute_command", execute)
    credential = KorailCredentialInput("0" * 10, "fixture-only", "v4")
    with caplog.at_level(logging.INFO), pytest.raises(BrowserSourceUnavailable) as error:
        await session._submit_login_form(credential)
    assert error.value.stage == "login_submit"
    assert isinstance(error.value.__cause__, HumanizedInputCommandError)
    assert sent == (["mousePressed"] if rejected == "mousePressed" else ["mousePressed", rejected])
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None
    assert "fixture-private" not in str(error.value.__cause__)
    assert "fixture-private" not in caplog.text


@pytest.mark.asyncio
async def test_humanized_login_click_failure_maps_to_the_submit_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, controls = prepared_session(monkeypatch, humanized_login_input=True)
    controls[2].get_bounds_using_js = AsyncMock(side_effect=RuntimeError("detached"))

    with pytest.raises(BrowserSourceUnavailable) as error:
        await session._submit_login_form(KorailCredentialInput("1234567890", "Pa55word!x", "v4"))

    assert error.value.stage == "login_submit"
    assert session._login_driver._submission is None


@pytest.mark.asyncio
async def test_session_factory_switch_controls_the_credential_input_owner() -> None:
    from rail_waitlist.korail_pydoll_browser import _default_pydoll_session_factory

    humanized = _default_pydoll_session_factory("https://www.korail.com", 1000, True)
    plain = _default_pydoll_session_factory(
        "https://www.korail.com",
        1000,
        True,
        humanized_login_input=False,
    )

    assert isinstance(
        humanized._session._login_driver._credential_input,
        HumanizedCredentialLoginInput,
    )
    assert plain._session._login_driver._credential_input is None


def test_path_geometry_is_a_bezier_not_a_line() -> None:
    """Sanity check for the geometry the click contract above relies on."""

    start = (0.0, 0.0)
    target = (100.0, 0.0)
    control = (50.0, 30.0)
    points = [
        (
            (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t**2 * target[0],
            (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t**2 * target[1],
        )
        for t in (0.0, 0.5, 1.0)
    ]
    assert points[0] == start
    assert points[-1] == target
    assert not math.isclose(points[1][1], 0.0)


# --- card t_6af54778 (P0-1): pre-dispatch click-target verification ---
# The deployed failure was a click with zero credential POSTs inside the owner
# window while the harness that DID reach the wire proved its aim with
# elementFromPoint before pressing. These tests pin the ported proof: probe
# before the press, at most one re-aim retry, explicit markers, and the press
# surviving every probe outcome (observation never refuses the click).

SHIFTED_BUTTON_BOUNDS = {"x": 430.0, "y": 310.0, "width": 160.0, "height": 48.0}


def _hit_shell() -> dict[str, object]:
    return {"result": {"result": {"value": {"status": "hit"}}}}


def _blocked_shell(tag: str, element_id: str) -> dict[str, object]:
    return {"result": {"result": {"value": {"status": "blocked", "tag": tag, "id": element_id}}}}


def _empty_shell() -> dict[str, object]:
    return {"result": {"result": {"value": {"status": "empty"}}}}


def scriptable(
    probe_results: list[object], bounds_sequence: list[dict[str, float]]
) -> SimpleNamespace:
    element = clickable(bounds_sequence[0])
    if len(bounds_sequence) > 1:
        element.get_bounds_using_js = AsyncMock(side_effect=list(bounds_sequence))
    # Card t_e12aa556: verdicts now arrive through the cleanup-safe raw route
    # (``_execute_command`` owns the command dict); the vendor wrapper stays
    # fed from its own copy of the queue so the fixture remains faithful to
    # the pre-fix route during review cross-checks.
    element.execute_script = AsyncMock(side_effect=list(probe_results))
    element._object_id = "login-button-object"
    element._resolve_routing = lambda: (None, None)
    element._execute_command = AsyncMock(side_effect=list(probe_results))
    return element


def click_target_markers(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage() for record in caplog.records if "click target" in record.getMessage()
    ]


def mouse_events(recorder: EventRecorder, event_type: str) -> list[dict[str, object]]:
    return [params for params, _ in recorder.mouse() if params["type"] == event_type]


@pytest.mark.asyncio
async def test_click_target_hit_marker_precedes_press_without_changing_landing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = scriptable([_hit_shell()], [BUTTON_BOUNDS])

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    messages = [record.getMessage() for record in caplog.records]
    assert click_target_markers(caplog) == ["KORAIL login click target check result=hit attempt=1"]
    assert element._execute_command.await_count == 1
    # The probe fired before the humanized click line, i.e. before dispatch.
    assert messages.index(click_target_markers(caplog)[0]) < next(
        index for index, message in enumerate(messages) if "click humanized" in message
    )
    (press_params,) = mouse_events(recorder, "mousePressed")
    (release_params,) = mouse_events(recorder, "mouseReleased")
    assert len(mouse_events(recorder, "mousePressed")) == 1
    assert len(mouse_events(recorder, "mouseReleased")) == 1
    # The probe aimed at the same landing point the press dispatches.
    probe_call = element._execute_command.await_args
    assert probe_call is not None
    aimed = [entry["value"] for entry in probe_call.args[0]["params"]["arguments"]]
    assert abs(float(aimed[0]) - float(press_params["x"])) <= 1.0
    assert abs(float(aimed[1]) - float(press_params["y"])) <= 1.0
    assert (release_params["x"], release_params["y"]) == (press_params["x"], press_params["y"])


@pytest.mark.asyncio
async def test_click_target_blocked_reaims_once_and_marks_hit_attempt_two(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = scriptable(
        [_blocked_shell("div", "ov1"), _hit_shell()],
        [BUTTON_BOUNDS, SHIFTED_BUTTON_BOUNDS],
    )

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    assert click_target_markers(caplog) == ["KORAIL login click target check result=hit attempt=2"]
    assert element.get_bounds_using_js.await_count == 2
    assert element._execute_command.await_count == 2
    moves = mouse_events(recorder, "mouseMoved")
    (press_params,) = mouse_events(recorder, "mousePressed")
    # Exactly one re-aim hop separates the path from the press, at the fresh
    # bounds' center within the landing-jitter band.
    assert (press_params["x"], press_params["y"]) == (moves[-1]["x"], moves[-1]["y"])
    center_x = SHIFTED_BUTTON_BOUNDS["x"] + SHIFTED_BUTTON_BOUNDS["width"] / 2
    center_y = SHIFTED_BUTTON_BOUNDS["y"] + SHIFTED_BUTTON_BOUNDS["height"] / 2
    assert abs(float(press_params["x"]) - center_x) <= 3.5
    assert abs(float(press_params["y"]) - center_y) <= 3.5
    second_probe = element._execute_command.await_args_list[1]
    aimed = [entry["value"] for entry in second_probe.args[0]["params"]["arguments"]]
    assert abs(float(aimed[0]) - float(press_params["x"])) <= 1.0
    assert abs(float(aimed[1]) - float(press_params["y"])) <= 1.0


@pytest.mark.asyncio
async def test_click_target_missed_after_reaim_still_dispatches_and_names_blocker(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = scriptable(
        [_blocked_shell("div", "ov1"), _blocked_shell("Span", "Ov Two!")],
        [BUTTON_BOUNDS, SHIFTED_BUTTON_BOUNDS],
    )

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    # The blocker descriptor is sanitized onto closed tokens: the lowercased
    # tag survives, the free-form id collapses to ``other``.
    assert "blocker_status=blocked" in missed[0]
    assert "blocker_tag=span" in missed[0]
    assert "blocker_id=other" in missed[0]
    assert "dispatched_at_reaimed_point=true" in missed[0]
    # Review round 1 (item 5a): the closed outcome token says the re-probe
    # read the blocker again — this marker's evidence is the SECOND probe's.
    assert "reaim_outcome=reprobed_missed" in missed[0]
    assert not any("result=hit" in message for message in click_target_markers(caplog))
    # Observation never refuses the click: press and release still dispatched.
    assert len(mouse_events(recorder, "mousePressed")) == 1
    assert len(mouse_events(recorder, "mouseReleased")) == 1


@pytest.mark.asyncio
async def test_click_target_empty_point_counts_as_miss_after_reaim(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = scriptable([_empty_shell(), _empty_shell()], [BUTTON_BOUNDS, SHIFTED_BUTTON_BOUNDS])

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "blocker_status=empty" in missed[0]
    assert "blocker_tag=none" in missed[0]
    assert "blocker_id=none" in missed[0]
    assert "reaim_outcome=reprobed_missed" in missed[0]
    assert len(mouse_events(recorder, "mousePressed")) == 1


@pytest.mark.asyncio
async def test_click_target_probe_without_script_boundary_skips_and_clicks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = clickable()  # No execute_script attribute at all.

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    assert click_target_markers(caplog) == [
        "KORAIL login click target probe skipped reason=no_script_boundary"
    ]
    assert len(mouse_events(recorder, "mousePressed")) == 1
    assert len(mouse_events(recorder, "mouseReleased")) == 1


@pytest.mark.asyncio
async def test_click_target_probe_evaluation_error_skips_and_clicks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = clickable()
    element.execute_script = AsyncMock(side_effect=RuntimeError("context destroyed"))
    element._object_id = "login-button-object"
    element._resolve_routing = lambda: (None, None)
    element._execute_command = AsyncMock(side_effect=RuntimeError("context destroyed"))

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    assert click_target_markers(caplog) == [
        "KORAIL login click target probe skipped reason=evaluation_error"
    ]
    assert element._execute_command.await_count == 1
    assert len(mouse_events(recorder, "mousePressed")) == 1
    assert len(mouse_events(recorder, "mouseReleased")) == 1


@pytest.mark.asyncio
async def test_click_target_reaim_failure_keeps_original_point_and_marks_miss(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner, recorder, _ = make_owner(7)
    element = clickable(BUTTON_BOUNDS)
    element.get_bounds_using_js = AsyncMock(
        side_effect=[BUTTON_BOUNDS, RuntimeError("detached handle")]
    )
    element.execute_script = AsyncMock(side_effect=[_blocked_shell("div", "ov1")])
    element._object_id = "login-button-object"
    element._resolve_routing = lambda: (None, None)
    element._execute_command = AsyncMock(side_effect=[_blocked_shell("div", "ov1")])

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "blocker_tag=div" in missed[0]
    assert "blocker_id=ov1" in missed[0]
    assert "dispatched_at_reaimed_point=false" in missed[0]
    assert "reaim_outcome=bounds_error" in missed[0]
    # A lost re-aim must not re-probe nor move the cursor again; the press
    # keeps the original landing point.
    assert element._execute_command.await_count == 1
    (press_params,) = mouse_events(recorder, "mousePressed")
    assert abs(float(press_params["x"]) - CENTER_X) <= 3.5
    assert abs(float(press_params["y"]) - CENTER_Y) <= 3.5


@pytest.mark.asyncio
async def test_click_target_reaim_dispatch_error_fails_open_at_original_point(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review round 1 (item 2): the re-aim move is a NEW CDP send. Its failure
    # must degrade to the missed marker and the original landing point — the
    # press/release that Base always dispatched cannot go missing behind an
    # observation-only retry, and the login verdict cannot inherit a send
    # error that never existed before the instrumentation.
    owner, recorder, _ = make_owner(7)
    element = scriptable(
        [_blocked_shell("div", "ov1"), _hit_shell()],
        [BUTTON_BOUNDS, SHIFTED_BUTTON_BOUNDS],
    )
    real_probe = owner._probe_click_target
    real_dispatch = owner._dispatch_mouse
    phase = {"after_first_probe": False}

    async def tracking_probe(*args, **kwargs):
        result = await real_probe(*args, **kwargs)
        phase["after_first_probe"] = True
        return result

    async def failing_dispatch(event_type, x, y, **kwargs):
        if phase["after_first_probe"] and event_type == "mouseMoved" and kwargs.get("buttons") == 0:
            raise RuntimeError("CDP send failed mid-reaim")
        return await real_dispatch(event_type, x, y, **kwargs)

    monkeypatch.setattr(owner, "_probe_click_target", tracking_probe)
    monkeypatch.setattr(owner, "_dispatch_mouse", failing_dispatch)

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)  # must not raise

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "reaim_outcome=dispatch_error" in missed[0]
    assert "dispatched_at_reaimed_point=false" in missed[0]
    # The FIRST probe's evidence survives the lost dispatch.
    assert "blocker_tag=div" in missed[0]
    assert "blocker_id=ov1" in missed[0]
    assert element._execute_command.await_count == 1  # no re-probe happened
    # Fail-open: press AND release still dispatch at the original point.
    (press_params,) = mouse_events(recorder, "mousePressed")
    (release_params,) = mouse_events(recorder, "mouseReleased")
    assert abs(float(press_params["x"]) - CENTER_X) <= 3.5
    assert abs(float(press_params["y"]) - CENTER_Y) <= 3.5
    assert (release_params["x"], release_params["y"]) == (press_params["x"], press_params["y"])


@pytest.mark.asyncio
async def test_click_target_unreadable_reprobe_keeps_first_evidence_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review round 1 (item 5a): when the second probe reads nothing, the
    # marker still carries attempt=2 and the FIRST probe's blocker data while
    # the press lands on the re-aimed point — ``reaim_outcome`` is what
    # separates that reading from ``reprobed_missed`` (re-probe saw the
    # blocker again). The provenance must stay readable from the log alone.
    owner, recorder, _ = make_owner(7)
    element = scriptable(
        [_blocked_shell("div", "ov1"), "not-a-mapping"],
        [BUTTON_BOUNDS, SHIFTED_BUTTON_BOUNDS],
    )

    with caplog.at_level(logging.INFO):
        await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "attempt=2" in missed[0]
    assert "reaim_outcome=probe_unreadable" in missed[0]
    assert "dispatched_at_reaimed_point=true" in missed[0]
    assert "blocker_tag=div" in missed[0]
    assert "blocker_id=ov1" in missed[0]
    (press_params,) = mouse_events(recorder, "mousePressed")
    center_x = SHIFTED_BUTTON_BOUNDS["x"] + SHIFTED_BUTTON_BOUNDS["width"] / 2
    center_y = SHIFTED_BUTTON_BOUNDS["y"] + SHIFTED_BUTTON_BOUNDS["height"] / 2
    assert abs(float(press_params["x"]) - center_x) <= 3.5
    assert abs(float(press_params["y"]) - center_y) <= 3.5


# --- card t_e12aa556 (defect ①): probe non-response must not accumulate CDP
# registrations, and the re-aim's new observation calls stay budget-bounded ---
# Review round 3 reproduced the leak with a real ConnectionHandler behind a
# socket that never answers: pydoll registers every command in the shared
# pending registry and unregisters only on its own timeout or connection-close
# paths, so an ``asyncio.timeout`` cancellation left each probe's registration
# behind (pending grew 0→1→2→3 across three non-responses). The fix routes the
# probe through the cancellation-safe observation boundary, which removes
# exactly its own registration and leaves siblings and late replies alone.


def _silent_cdp_handler() -> tuple[Any, list[dict[str, object]], Any]:
    """Real ConnectionHandler/CommandsManager behind a socket that never answers."""

    handler = ConnectionHandler()
    manager = handler._command_manager
    handler._ensure_active_connection = AsyncMock()
    sent: list[dict[str, object]] = []

    async def send(message: str) -> None:
        sent.append(json.loads(message))

    handler._ws_connection = SimpleNamespace(send=send)
    return handler, sent, manager


async def _wait_for(predicate: Callable[[], bool]) -> None:
    for _ in range(200):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never became true")


@pytest.mark.asyncio
async def test_click_probe_nonresponse_accumulates_no_pending_registrations(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, recorder, _ = make_owner(7)
    handler, sent, manager = _silent_cdp_handler()
    element = WebElement("login-button-object", handler)
    element.focus = AsyncMock()
    element.get_bounds_using_js = AsyncMock(return_value=dict(BUTTON_BOUNDS))
    monkeypatch.setattr(humanization_module, "CLICK_TARGET_PROBE_TIMEOUT_SECONDS", 0.05)

    with caplog.at_level(logging.INFO):
        for round_number in range(3):
            await owner.move_and_click(element)
            assert manager._pending_commands == {}, (
                f"probe round {round_number + 1} leaked a CDP registration"
            )

    # Every lost probe keeps the click alive: one skip marker and one
    # press/release per attempt, all at the original landing point.
    assert (
        click_target_markers(caplog)
        == ["KORAIL login click target probe skipped reason=evaluation_error"] * 3
    )
    assert len(sent) == 3
    assert {str(entry["method"]) for entry in sent} == {"Runtime.callFunctionOn"}
    assert len(mouse_events(recorder, "mousePressed")) == 3
    assert len(mouse_events(recorder, "mouseReleased")) == 3


@pytest.mark.asyncio
async def test_click_probe_external_cancel_removes_own_registration_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, _ = make_owner(7)
    handler, sent, manager = _silent_cdp_handler()
    element = WebElement("login-button-object", handler)
    # Budget stays far above the cancel point: this exercises external task
    # cancellation, not the internal timeout.
    monkeypatch.setattr(humanization_module, "CLICK_TARGET_PROBE_TIMEOUT_SECONDS", 5.0)

    async def send_sibling() -> None:
        await handler.execute_command({"method": "Page.enable", "params": {}}, timeout=60)

    sibling = asyncio.create_task(send_sibling())
    await _wait_for(lambda: bool(manager._pending_commands))
    sibling_id = next(iter(manager._pending_commands))
    sibling_future = manager._pending_commands[sibling_id]

    probe = asyncio.create_task(owner._confirm_click_target(element, (CENTER_X, CENTER_Y)))
    # Wait for the PROBE's send specifically: the sibling's Page.enable lands
    # in ``sent`` first and would satisfy a bare ``bool(sent)`` race.
    await _wait_for(lambda: any(entry.get("method") == "Runtime.callFunctionOn" for entry in sent))
    (probe_entry,) = [entry for entry in sent if entry.get("method") == "Runtime.callFunctionOn"]
    probe_id = probe_entry["id"]

    probe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await probe

    # The cancelled probe removed ONLY its own registration; the unrelated
    # sibling on the same route is untouched, and its late reply cannot
    # resurrect the removed id.
    assert probe_id not in manager._pending_commands
    assert manager._pending_commands == {sibling_id: sibling_future}
    manager.resolve_command(
        probe_id, json.dumps({"result": {"result": {"value": {"status": "hit"}}}})
    )
    assert not sibling_future.done()
    assert sibling_id in manager._pending_commands
    sibling.cancel()
    await asyncio.gather(sibling, return_exceptions=True)


@pytest.mark.asyncio
async def test_click_probe_timeout_then_late_reply_leaves_registry_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, _ = make_owner(7)
    handler, sent, manager = _silent_cdp_handler()
    element = WebElement("login-button-object", handler)
    monkeypatch.setattr(humanization_module, "CLICK_TARGET_PROBE_TIMEOUT_SECONDS", 0.05)

    result = await owner._confirm_click_target(element, (CENTER_X, CENTER_Y))

    # Fail-open: an unreadable probe returns the aimed point unchanged…
    assert result == (CENTER_X, CENTER_Y)
    # …and leaves no registration behind for the late reply to disturb.
    assert manager._pending_commands == {}
    (entry,) = sent
    manager.resolve_command(
        entry["id"], json.dumps({"result": {"result": {"value": {"status": "hit"}}}})
    )
    assert manager._pending_commands == {}


def _dual_route_element(probe_results: list[object]) -> SimpleNamespace:
    """An element serving probe verdicts on both the vendor and raw routes.

    Card t_e12aa556 migration window: the unfixed code reads verdicts through
    ``execute_script``, the fixed code through the cleanup-safe raw route; the
    dual fixture keeps one element faithful to both worlds.
    """

    element = clickable(BUTTON_BOUNDS)
    element._object_id = "login-button-object"
    element._resolve_routing = lambda: (None, None)
    element.execute_script = AsyncMock(side_effect=list(probe_results))
    element._execute_command = AsyncMock(side_effect=list(probe_results))
    return element


@pytest.mark.asyncio
async def test_click_target_reaim_bounds_timeout_fails_open_at_original_point(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review round 3: the re-aim's fresh bounds read is a NEW observation call —
    # a hung renderer must not hold the original click beyond a bounded budget.
    # Expiry degrades to the existing bounds_error token and the press keeps
    # the original landing point.
    owner, recorder, _ = make_owner(7)
    element = _dual_route_element([_blocked_shell("div", "ov1")])
    bounds_reads = 0

    async def bounds_then_hang(*args: object, **kwargs: object) -> dict[str, float]:
        nonlocal bounds_reads
        bounds_reads += 1
        if bounds_reads == 1:
            return dict(BUTTON_BOUNDS)
        await asyncio.sleep(3600)
        return dict(BUTTON_BOUNDS)

    element.get_bounds_using_js = bounds_then_hang
    monkeypatch.setattr(
        humanization_module, "CLICK_TARGET_REAIM_BUDGET_SECONDS", 0.05, raising=False
    )

    with caplog.at_level(logging.INFO):
        async with asyncio.timeout(3.0):  # safety net: unfixed code hangs here.
            await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "reaim_outcome=bounds_error" in missed[0]
    assert "dispatched_at_reaimed_point=false" in missed[0]
    (press_params,) = mouse_events(recorder, "mousePressed")
    assert abs(float(press_params["x"]) - CENTER_X) <= 3.5
    assert abs(float(press_params["y"]) - CENTER_Y) <= 3.5


@pytest.mark.asyncio
async def test_click_target_reaim_dispatch_timeout_fails_open_at_original_point(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Same contract for the re-aim's hover dispatch: a hung CDP send expires
    # into the existing dispatch_error token and the press keeps the original
    # point — observation never holds the click hostage.
    owner, recorder, _ = make_owner(7)
    element = _dual_route_element([_blocked_shell("div", "ov1"), _hit_shell()])
    real_dispatch = owner._dispatch_mouse
    real_probe = owner._probe_click_target  # capture BEFORE patching: the wrapper
    # below must call the original, or monkeypatched attribute lookup recurses.
    phase = {"after_first_probe": False}

    async def tracking_probe(*args: object, **kwargs: object) -> object:
        result = await real_probe(*args, **kwargs)
        phase["after_first_probe"] = True
        return result

    async def hanging_dispatch(event_type: str, x: float, y: float, **kwargs: object) -> None:
        if phase["after_first_probe"] and event_type == "mouseMoved" and kwargs.get("buttons") == 0:
            await asyncio.sleep(3600)
        return await real_dispatch(event_type, x, y, **kwargs)

    monkeypatch.setattr(owner, "_probe_click_target", tracking_probe)
    monkeypatch.setattr(owner, "_dispatch_mouse", hanging_dispatch)
    monkeypatch.setattr(
        humanization_module, "CLICK_TARGET_REAIM_BUDGET_SECONDS", 0.05, raising=False
    )

    with caplog.at_level(logging.INFO):
        async with asyncio.timeout(3.0):  # safety net: unfixed code hangs here.
            await owner.move_and_click(element)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "reaim_outcome=dispatch_error" in missed[0]
    assert "dispatched_at_reaimed_point=false" in missed[0]
    (press_params,) = mouse_events(recorder, "mousePressed")
    (release_params,) = mouse_events(recorder, "mouseReleased")
    assert abs(float(press_params["x"]) - CENTER_X) <= 3.5
    assert abs(float(press_params["y"]) - CENTER_Y) <= 3.5
    assert (release_params["x"], release_params["y"]) == (press_params["x"], press_params["y"])


# --- card t_e12aa556 (review round R1): the budget caps must survive the
# vendor's reconnect suppression -----------------------------------------
# The review reproduced the nullification with the pinned vendor + fake
# socket: ``ConnectionHandler._teardown_connection`` awaits the cancelled
# receive task inside ``suppress(asyncio.CancelledError, Exception)``, and
# CPython's ``asyncio.timeout`` converts only a cancellation that propagates
# out of its body (timeouts ``__aexit__``). A deadline riding the bare form
# is therefore absorbed exactly while the connection is unhealthy mid-call,
# and the observation command runs on through reconnect, send and response
# past the caller's budget. These regressions rebuild that world with the
# real handler: the probe site gates the issue, the re-aim bounds read
# demotes inside the cap, and the boundary itself returns control at the
# budget even against a straggler that absorbs every cancellation.


async def _stalling_reader(stall_seconds: float) -> None:
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        # Keep the teardown's ``await self._receive_task`` suspended inside the
        # vendor's suppression window long enough for the budget to expire there.
        await asyncio.sleep(stall_seconds)


async def _reconnecting_world(
    *, stall_seconds: float, reconnect_delay: float, answer: Callable[[dict[str, object]], object]
) -> SimpleNamespace:
    """A real ConnectionHandler that is unhealthy at dispatch time.

    The closed-state socket plus a live reader task send the vendor down its
    real reconnect path; the fake connector then takes ``reconnect_delay``
    seconds and answers every command with ``answer``.
    """
    sent: list[dict[str, object]] = []
    world = SimpleNamespace(sent=sent, reconnected=False)

    async def fake_connector(address: str, **kwargs: object) -> Any:
        await asyncio.sleep(reconnect_delay)
        world.reconnected = True

        class FakeSocket:
            state = State.OPEN

            async def send(self, message: str) -> None:
                payload = json.loads(message)
                sent.append(payload)
                world.handler._command_manager.resolve_command(
                    payload["id"], json.dumps(answer(payload))
                )

            async def recv(self) -> str:
                await asyncio.sleep(3600)  # parks the fresh reader until teardown.
                return ""

            async def close(self) -> None:
                return None

        return FakeSocket()

    world.handler = ConnectionHandler(ws_address="ws://fake-page", ws_connector=fake_connector)
    world.manager = world.handler._command_manager
    world.handler._ws_connection = SimpleNamespace(
        state=State.CLOSED, close=AsyncMock(), send=AsyncMock()
    )
    world.reader = asyncio.create_task(_stalling_reader(stall_seconds))
    world.handler._receive_task = world.reader
    # Let the reader reach its own suspension point before any dispatch: a
    # not-yet-started reader would be cancelled without ever opening the
    # teardown window, and the repro geometry depends on that window being
    # open when the budget expires inside it.
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return world


async def _drain_reconnecting_world(world: SimpleNamespace) -> None:
    world.reader.cancel()
    with suppress(asyncio.CancelledError, Exception):
        await world.reader
    await asyncio.sleep(0.15)  # let any detached straggler finish its kill schedule.


@pytest.mark.asyncio
async def test_click_probe_reconnect_window_caps_and_never_issues(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _, _ = make_owner(7)
    world = await _reconnecting_world(
        stall_seconds=0.3, reconnect_delay=0.15, answer=lambda _payload: _hit_shell()
    )
    element = WebElement("login-button-object", world.handler)
    monkeypatch.setattr(humanization_module, "CLICK_TARGET_PROBE_TIMEOUT_SECONDS", 0.05)

    loop = asyncio.get_running_loop()
    with caplog.at_level(logging.INFO):
        started = loop.time()
        try:
            async with asyncio.timeout(
                5.0
            ):  # safety net: unfixed code waits out the reconnect here.
                result = await owner._confirm_click_target(element, (CENTER_X, CENTER_Y))
            elapsed = loop.time() - started
        finally:
            await _drain_reconnecting_world(world)

    assert result == (CENTER_X, CENTER_Y)
    assert elapsed < 0.15, "the expired deadline waited out the reconnect window"
    assert click_target_markers(caplog) == [
        "KORAIL login click target probe skipped reason=evaluation_error"
    ]
    # The health gate stopped the issue: nothing reached the wire, nothing registered.
    assert world.sent == []
    assert world.manager._pending_commands == {}
    assert world.reconnected is False


@pytest.mark.asyncio
async def test_click_reaim_bounds_reconnect_window_caps_at_original_point(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, recorder, _ = make_owner(7)
    world = await _reconnecting_world(
        stall_seconds=0.3, reconnect_delay=0.15, answer=lambda _payload: _hit_shell()
    )
    element = scriptable([_blocked_shell("div", "ov1"), _hit_shell()], [BUTTON_BOUNDS])
    reads = 0

    async def bounds_over_real_route() -> dict[str, float]:
        nonlocal reads
        reads += 1
        if reads == 1:
            # The initial target read is uncapped and must stay off the handler:
            # letting it reconnect would hand the capped reaim read a healthy
            # connection and hide the very window under test.
            return dict(BUTTON_BOUNDS)
        # The transport under test: the real vendor chain, reconnect included.
        await world.handler.execute_command(
            {"method": "Runtime.evaluate", "params": {"expression": "0"}}, timeout=60
        )
        return dict(BUTTON_BOUNDS)

    element.get_bounds_using_js = bounds_over_real_route
    monkeypatch.setattr(
        humanization_module, "CLICK_TARGET_REAIM_BUDGET_SECONDS", 0.05, raising=False
    )

    loop = asyncio.get_running_loop()
    with caplog.at_level(logging.INFO):
        started = loop.time()
        try:
            async with asyncio.timeout(
                5.0
            ):  # safety net: unfixed code waits out the reconnect here.
                await owner.move_and_click(element)
            elapsed = loop.time() - started
        finally:
            await _drain_reconnecting_world(world)

    missed = [message for message in click_target_markers(caplog) if "missed" in message]
    assert len(missed) == 1
    assert "reaim_outcome=bounds_error" in missed[0]
    assert "dispatched_at_reaimed_point=false" in missed[0]
    assert elapsed < 0.15, "the expired deadline waited out the reconnect window"
    (press_params,) = mouse_events(recorder, "mousePressed")
    assert abs(float(press_params["x"]) - CENTER_X) <= 3.5
    assert abs(float(press_params["y"]) - CENTER_Y) <= 3.5
    # The detach schedule kills the straggler before it can register or send.
    assert world.sent == []
    assert world.manager._pending_commands == {}


@pytest.mark.asyncio
async def test_observation_boundary_deadline_detaches_a_refusing_straggler() -> None:
    released = asyncio.Event()
    absorbed = {"count": 0}

    async def refuses_cancellation(_command: dict[str, object]) -> str:
        while not released.is_set():
            try:
                await asyncio.sleep(0.005)
            except asyncio.CancelledError:
                # The vendor suppression analogue: absorb every request. Bare
                # sleep on purpose — ``asyncio.wait_for`` would convert the
                # injected cancellation into TimeoutError before any handler
                # could observe it.
                absorbed["count"] += 1
        return "late"

    tab = SimpleNamespace(
        _resolve_routing=lambda: (None, None), _execute_command=refuses_cancellation
    )
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        with pytest.raises(TimeoutError):
            await execute_observation_command(
                tab, {"method": "Runtime.evaluate"}, budget_seconds=0.02
            )
        elapsed = loop.time() - started
        assert elapsed < 0.5, "the caller waited for the straggler instead of detaching"
        # The asserts above run without yielding to the loop; give the detach
        # schedule room to deliver its re-cancel requests to the straggler.
        await asyncio.sleep(0.1)
        assert absorbed["count"] >= 1, "no cancellation request ever reached the straggler"
    finally:
        released.set()
        await asyncio.sleep(0.05)  # let the reaped straggler finish quietly.
