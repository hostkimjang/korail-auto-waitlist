"""Pin the humanized search click CDP event contract with a mock receiver."""

from __future__ import annotations

import logging
import random
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_sidecar.pydoll.search_input_humanization import (
    HumanizedSearchClickInput,
)

BOUNDS = {"x": 400.0, "y": 300.0, "width": 160.0, "height": 48.0}
CENTER_X = BOUNDS["x"] + BOUNDS["width"] / 2
CENTER_Y = BOUNDS["y"] + BOUNDS["height"] / 2


class _FakeElement:
    def __init__(self, bounds: dict[str, float] | None = BOUNDS) -> None:
        self._bounds = bounds
        self.vendor_clicks = 0

    async def get_bounds_using_js(self) -> dict[str, float]:
        if self._bounds is None:
            raise RuntimeError("bounds unavailable")
        return self._bounds

    async def click(self) -> None:
        self.vendor_clicks += 1


def _make_owner(execute_command: AsyncMock, sleeps: list[float]) -> HumanizedSearchClickInput:
    async def _sleep(seconds: float) -> None:
        sleeps.append(seconds)

    return HumanizedSearchClickInput(
        execute_command=execute_command,
        event_logger=logging.getLogger("test"),
        sleep=_sleep,
        rand=random.Random(42),
    )


@pytest.mark.asyncio
async def test_click_dispatches_curved_path_hover_and_press_release() -> None:
    commands: list[dict[str, Any]] = []

    async def _execute(command: dict[str, Any]) -> dict[str, Any]:
        commands.append(command)
        return {}

    sleeps: list[float] = []
    owner = _make_owner(AsyncMock(side_effect=_execute), sleeps)
    element = _FakeElement()

    await owner.click(element)

    assert element.vendor_clicks == 0
    moves = [c for c in commands if c["params"]["type"] == "mouseMoved"]
    pressed = [c for c in commands if c["params"]["type"] == "mousePressed"]
    released = [c for c in commands if c["params"]["type"] == "mouseReleased"]
    assert 22 <= len(moves) <= 32
    assert len(pressed) == 1 and len(released) == 1
    assert pressed[0]["params"]["button"] == "left"
    assert pressed[0]["params"]["clickCount"] == 1
    assert abs(pressed[0]["params"]["x"] - CENTER_X) <= 3
    assert abs(pressed[0]["params"]["y"] - CENTER_Y) <= 3
    # Path is not a straight line: some intermediate point leaves the chord.
    start, end = moves[0]["params"], moves[-1]["params"]
    chord_dx, chord_dy = end["x"] - start["x"], end["y"] - start["y"]

    def _cross(p: dict[str, Any]) -> float:
        return (p["x"] - start["x"]) * chord_dy - (p["y"] - start["y"]) * chord_dx

    assert any(abs(_cross(m["params"])) > 1.0 for m in moves[1:-1])
    # Sleep total covers path + hover + hold, each within contract bounds.
    assert sum(sleeps) >= 0.35
    assert sum(sleeps) <= 1.2


@pytest.mark.asyncio
async def test_click_falls_back_when_bounds_unavailable() -> None:
    execute = AsyncMock(return_value={})
    sleeps: list[float] = []
    owner = _make_owner(execute, sleeps)
    element = _FakeElement(bounds=None)

    await owner.click(element)

    assert element.vendor_clicks == 1
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_click_falls_back_when_dispatch_fails() -> None:
    async def _fail(command: dict[str, Any]) -> dict[str, Any]:
        if command["params"]["type"] == "mousePressed":
            return {"error": {"code": -32000}}
        return {}

    sleeps: list[float] = []
    owner = _make_owner(AsyncMock(side_effect=_fail), sleeps)
    element = _FakeElement()

    await owner.click(element)

    assert element.vendor_clicks == 1


@pytest.mark.asyncio
async def test_second_click_starts_from_previous_landing() -> None:
    commands: list[dict[str, Any]] = []

    async def _execute(command: dict[str, Any]) -> dict[str, Any]:
        commands.append(command)
        return {}

    sleeps: list[float] = []
    owner = _make_owner(AsyncMock(side_effect=_execute), sleeps)
    first = _FakeElement()
    second = _FakeElement({"x": 100.0, "y": 100.0, "width": 80.0, "height": 30.0})

    await owner.click(first)
    await owner.click(second)

    moves = [c for c in commands if c["params"]["type"] == "mouseMoved"]
    pressed = [c for c in commands if c["params"]["type"] == "mousePressed"]
    assert len(pressed) == 2
    # The second path starts at the first click's landing point (tracked
    # cursor), not at a fresh offscreen start.
    second_start = moves[len(moves) // 2]["params"] if len(moves) > 1 else moves[0]["params"]
    first_press = pressed[0]["params"]
    assert abs(second_start["x"] - first_press["x"]) <= 60
    assert abs(second_start["y"] - first_press["y"]) <= 60
