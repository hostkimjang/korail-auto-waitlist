"""Pin the humanized login input CDP event contract with a mock receiver (no railway).

The provider keeps answering ``marker_code_8002`` for CDP-dispatched credential
logins while a manual keyboard login succeeds from the same profile. These tests
record every ``Input.dispatchKeyEvent``/``Input.dispatchMouseEvent`` command the
humanized owner sends through a fake clock and seeded random source, and assert
the physical-signature contract: per-character keydown(char)/keyup pairs with a
real hold, 70~220ms jittered gaps, Shift bracketing, a curved 3~5-point cursor
path with hover before the login click, and the before/after difference against
the batched vendor typing path.
"""

from __future__ import annotations

import logging
import math
import random
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import KorailCredentialInput, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll.login_input_humanization import (
    DISPATCH_KEY_EVENT_METHOD,
    MOUSE_EVENT_METHOD,
    HumanizedCredentialLoginInput,
    HumanizedLoginInputTiming,
)

BUTTON_BOUNDS = {"x": 400.0, "y": 300.0, "width": 160.0, "height": 48.0}
CENTER_X = BUTTON_BOUNDS["x"] + BUTTON_BOUNDS["width"] / 2
CENTER_Y = BUTTON_BOUNDS["y"] + BUTTON_BOUNDS["height"] / 2
EPSILON = 1e-9
# Card t_f1dcf1fe: login tab activation (visibility re-read + Page.bringToFront)
# is tab traffic that belongs to the activation contract, not to the input
# signature; these tests subtract it instead of pretending it is absent.
BRING_TO_FRONT_METHOD = "Page.bringToFront"
ACTIVATION_METHODS = {BRING_TO_FRONT_METHOD, "Runtime.evaluate"}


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
    assert {method for method, _, _ in recorder.events} == {DISPATCH_KEY_EVENT_METHOD}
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
    for gap in gaps:
        assert 0.070 - EPSILON <= gap <= 0.220 + EPSILON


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
    mean_gap = sum(gaps) / len(gaps)
    assert 0.070 < mean_gap < 0.220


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
    owner, recorder, _ = make_owner(7)

    await owner.type_text(clickable(), "한a")

    key_downs = [params for params, _ in recorder.keyed() if params["type"] == "keyDown"]
    assert [params["key"] for params in key_downs] == ["한", "a"]
    assert key_downs[0]["text"] == "한"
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
    assert 3 <= len(moves) <= 5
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

    # The whole path spans 100~300ms and ends on the button center.
    path_seconds = moves[-1][1] - moves[0][1]
    assert 0.100 - EPSILON <= path_seconds <= 0.300 + EPSILON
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
    assert 0.060 - EPSILON <= hold_seconds <= 0.120 + EPSILON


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


def test_timing_ranges_must_be_ordered() -> None:
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(char_gap_min_seconds=0.3, char_gap_max_seconds=0.2)
    with pytest.raises(ValueError):
        HumanizedLoginInputTiming(click_path_points_min=5, click_path_points_max=2)


def typed_control(attestation_values: list[bool]) -> SimpleNamespace:
    return SimpleNamespace(
        execute_script=AsyncMock(
            side_effect=[{"result": {"result": {"value": value}}} for value in attestation_values]
        ),
        focus=AsyncMock(),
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
    tab = EventTab()
    session._tab = tab
    submit = SimpleNamespace(
        get_bounds_using_js=AsyncMock(return_value=dict(BUTTON_BOUNDS)),
        click=AsyncMock(),
    )
    if humanized_login_input:
        controls: tuple[SimpleNamespace, ...] = (
            typed_control([True, True]),
            typed_control([True, True]),
            submit,
        )
    else:
        controls = (
            SimpleNamespace(
                execute_script=AsyncMock(
                    side_effect=[{"result": {"result": {"value": True}}} for _ in range(2)]
                ),
                type_text=AsyncMock(),
            ),
            SimpleNamespace(
                execute_script=AsyncMock(
                    side_effect=[{"result": {"result": {"value": True}}} for _ in range(2)]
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
    submission = SimpleNamespace(arm=lambda: None)

    @asynccontextmanager
    async def observe():
        yield submission

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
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
    assert mouse_events.count("mouseMoved") in {3, 4, 5}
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
