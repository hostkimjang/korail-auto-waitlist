"""Human-paced CDP pointer clicks for the KORAIL search form.

The login path already rebuilds credential typing and the login click from
primitive ``Input.dispatchMouseEvent`` commands because the vendor
``humanize`` stream was the suspect against ``marker_code_8002``. The search
form used the vendor ``element.click()`` default instead: a teleport to the
element center followed by an immediate press/release with a flat 0.1s hold.
That shape differs from a human pointer in exactly the dimensions the login
owner was built to fix — path density, path duration, hover, and hold shape —
so a search submission can draw a protection verdict even when the login
path from the same profile does not.

This owner applies the same pointer contract to search-form controls only.
It keeps its own cursor position so it never shares state with the login
owner, and it never reads or writes form values: clicking only moves the
pointer through a curved, decelerating path, hovers, then presses and
releases with a log-normal hold. Elements without a usable bounds read fall
back to the vendor click so a shape failure can never block a search.
"""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Awaitable, Callable
from logging import Logger
from typing import Any

from .login_input_humanization import (
    MOUSE_EVENT_METHOD,
    HumanizedInputCommandError,
    HumanizedLoginInputTiming,
)

__all__ = ("HumanizedSearchClickInput",)


class HumanizedSearchClickInput:
    """Dispatch search-form clicks as human-paced raw CDP mouse events."""

    def __init__(
        self,
        *,
        execute_command: Callable[[dict[str, object]], Awaitable[object]],
        event_logger: Logger,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rand: random.Random | None = None,
        timing: HumanizedLoginInputTiming | None = None,
    ) -> None:
        self._execute_command = execute_command
        self._event_logger = event_logger
        self._sleep = sleep
        self._rand = rand if rand is not None else random.Random()
        self._timing = timing if timing is not None else HumanizedLoginInputTiming()
        self._mouse_position: tuple[float, float] | None = None

    async def click(self, element: Any) -> None:
        """Curve the pointer to ``element``, hover, then press and release.

        Falls back to the vendor click when the bounds read or the pointer
        dispatch fails, so a humanization fault never changes the search
        verdict. The fallback is logged once per failure.
        """

        try:
            bounds = await element.get_bounds_using_js()
            target = self._landing_target(bounds)
        except Exception:  # noqa: BLE001 -- shape failure must not block the search.
            await element.click()
            return
        start = self._mouse_position
        if start is None:
            start = self._offscreen_start(target)
        point_count = self._rand.randint(
            self._timing.click_path_points_min, self._timing.click_path_points_max
        )
        duration = self._rand.uniform(
            self._timing.click_path_duration_min_seconds,
            self._timing.click_path_duration_max_seconds,
        )
        try:
            await self._pointer_path(
                start, target, point_count=point_count, duration_seconds=duration
            )
            await self._sleep(
                self._rand.uniform(self._timing.hover_min_seconds, self._timing.hover_max_seconds)
            )
            await self._dispatch_mouse("mousePressed", target[0], target[1], buttons=1)
            await self._sleep(self._sample_click_hold())
            await self._dispatch_mouse("mouseReleased", target[0], target[1], buttons=0)
        except Exception:  # noqa: BLE001 -- fall back to the vendor click.
            self._event_logger.info("KORAIL search click humanization fell back to vendor click")
            await element.click()
            return
        self._mouse_position = target
        self._event_logger.info(
            "KORAIL search click humanized points=%d move_ms=%d",
            point_count,
            round(duration * 1000),
        )

    def _landing_target(self, bounds: Any) -> tuple[float, float]:
        """Center of one reported box plus a small landing jitter."""

        left, top = float(bounds["x"]), float(bounds["y"])
        width, height = float(bounds["width"]), float(bounds["height"])
        if width <= 0 or height <= 0:
            raise ValueError("humanized search click requires visible bounds")
        center_x, center_y = left + width / 2, top + height / 2
        jitter = self._timing.landing_jitter_max_px
        return (
            center_x + self._rand.uniform(-jitter, jitter),
            center_y + self._rand.uniform(-jitter, jitter),
        )

    def _offscreen_start(self, target: tuple[float, float]) -> tuple[float, float]:
        """Where an untracked pointer begins: above and to one side of the target."""

        timing = self._timing
        return (
            max(
                1.0,
                target[0]
                + self._rand.uniform(-timing.approach_max_side_px, timing.approach_max_side_px),
            ),
            max(
                1.0,
                target[1]
                - self._rand.uniform(timing.approach_min_up_px, timing.approach_max_up_px),
            ),
        )

    def _sample_click_hold(self) -> float:
        """Clamped log-normal hold around the human median."""

        timing = self._timing
        hold = timing.click_hold_median_seconds * math.exp(
            self._rand.gauss(0.0, timing.click_hold_log_sigma)
        )
        return min(max(hold, timing.click_hold_min_seconds), timing.click_hold_max_seconds)

    async def _pointer_path(
        self,
        start: tuple[float, float],
        target: tuple[float, float],
        *,
        point_count: int,
        duration_seconds: float,
    ) -> None:
        """Curve ``point_count`` mouseMoved events from ``start`` to ``target``.

        The control point is offset perpendicularly from the chord, so the
        sequence is never a straight line. Step intervals follow the same
        entry-fast/exit-slow profile and jitter as the login owner, and the
        slept weights are normalized to sum to exactly ``duration_seconds``.
        A middle step that rounds onto the same pixel as the previous
        dispatch is skipped; the first and last positions always dispatch.
        """

        timing = self._timing
        dx, dy = target[0] - start[0], target[1] - start[1]
        distance = max(math.hypot(dx, dy), 1.0)
        bend = (
            self._rand.uniform(timing.path_bend_min_ratio, timing.path_bend_max_ratio)
            * distance
            * self._rand.choice((-1.0, 1.0))
        )
        control_x = (start[0] + target[0]) / 2 + (-dy / distance) * bend
        control_y = (start[1] + target[1]) / 2 + (dx / distance) * bend
        step_denominator = max(point_count - 1, 1)
        raw_weights: list[float] = []
        for step in range(point_count):
            progress = step / step_denominator
            speed = (
                timing.path_entry_speed_ratio
                + (timing.path_exit_speed_ratio - timing.path_entry_speed_ratio) * progress
            )
            raw_weights.append(
                (1.0 / speed)
                * self._rand.uniform(
                    timing.path_step_jitter_min_ratio,
                    timing.path_step_jitter_max_ratio,
                )
            )
        slept_weight_total = sum(raw_weights[: point_count - 1])
        pacing_denominator = slept_weight_total if slept_weight_total > 0.0 else sum(raw_weights)
        last_rounded: tuple[int, int] | None = None
        for step in range(point_count):
            progress = step / step_denominator
            remaining = 1 - progress
            curve_x = (
                remaining * remaining * start[0]
                + 2 * remaining * progress * control_x
                + progress * progress * target[0]
            )
            curve_y = (
                remaining * remaining * start[1]
                + 2 * remaining * progress * control_y
                + progress * progress * target[1]
            )
            rounded = (round(curve_x), round(curve_y))
            if step == 0 or step == point_count - 1 or rounded != last_rounded:
                await self._dispatch_mouse("mouseMoved", curve_x, curve_y, buttons=0)
                last_rounded = rounded
            if step < point_count - 1:
                await self._sleep(duration_seconds * raw_weights[step] / pacing_denominator)
        self._mouse_position = target

    async def _dispatch_mouse(
        self,
        event_type: str,
        x: float,
        y: float,
        *,
        buttons: int,
    ) -> None:
        params: dict[str, object] = {
            "type": event_type,
            "x": round(x),
            "y": round(y),
            "buttons": buttons,
        }
        if event_type in {"mousePressed", "mouseReleased"}:
            params["button"] = "left"
            params["clickCount"] = 1
        response = await self._execute_command({"method": MOUSE_EVENT_METHOD, "params": params})
        if event_type in {"mousePressed", "mouseReleased"} and isinstance(response, dict):
            error = response.get("error")
            if error is not None:
                code = error.get("code") if isinstance(error, dict) else None
                raise HumanizedInputCommandError(
                    f"{MOUSE_EVENT_METHOD} failed: CDP error code={code!r}"
                )
