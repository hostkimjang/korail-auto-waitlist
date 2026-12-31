"""Confirm official KORAIL schedule selection after picker input completes."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any, Protocol

from ..browser_contracts import BrowserSourceUnavailable
from .search_driver import SearchControlState, SearchHourCandidate

__all__ = (
    "PydollScheduleCommitPort",
    "click_hour_and_confirm",
    "move_pointer_to_hour_center",
    "wait_for_schedule",
    "wait_for_schedule_date",
)


class PydollScheduleCommitPort(Protocol):
    _tab: Any

    async def current_schedule(self) -> tuple[date, int]: ...

    async def _read_control_state(self, element: Any) -> SearchControlState: ...


async def move_pointer_to_hour_center(
    port: PydollScheduleCommitPort,
    candidate: SearchHourCandidate,
    *,
    timeout_seconds: Callable[[], float] | None = None,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], Awaitable[object]] | None = None,
) -> tuple[int, int]:
    """Prime the actual hour control and return the settled center to press.

    A live probe observed one ignored press/release become effective after a
    pointer move, but another identical probe still failed. Verify the link at
    the center first so a shifted slide or overlay cannot receive the click.

    "scroll_into_view" can leave the carousel track mid-animation, so the
    box model is only trusted after two consecutive reads agree. If the
    settled center still hits a neighbour, the control is scrolled again and
    re-settled instead of dispatching the move at a stale position.

    The returned center is the pixel the caller must press and release at.
    Re-scrolling between the prime and the press moves the track again, so
    the press must not re-read the box or scroll into view.
    """

    async def command(method: str, params: dict[str, Any]) -> dict[str, Any]:
        response = await port._tab._execute_command({"method": method, "params": params})
        result = response.get("result") if isinstance(response, dict) else None
        if not isinstance(result, dict):
            raise TypeError("invalid CDP response")
        return result

    if monotonic is None:
        monotonic = time.monotonic
    if sleep is None:
        sleep = asyncio.sleep
    budget = 3.0 if timeout_seconds is None else min(timeout_seconds(), 3.0)

    try:
        element = candidate.element
        object_id = getattr(element, "_object_id", None)
        if not isinstance(object_id, str) or not object_id:
            raise ValueError("hour control has no DOM object")
        await command("DOM.enable", {})
        target = (await command("DOM.describeNode", {"objectId": object_id})).get("node")
        if not isinstance(target, dict):
            raise TypeError("hour control has no DOM node")
        target_backend_id = target.get("backendNodeId")
        if type(target_backend_id) is not int or target_backend_id <= 0:
            raise ValueError("hour control has no DOM backend ID")

        async def read_quad() -> list[float]:
            model = (await command("DOM.getBoxModel", {"objectId": object_id})).get("model")
            quad = model.get("content") if isinstance(model, dict) else None
            if (
                not isinstance(quad, list)
                or len(quad) != 8
                or any(
                    type(value) not in (int, float) or not math.isfinite(value) for value in quad
                )
            ):
                raise ValueError("hour control has no finite content quad")
            x_values = [float(quad[index]) for index in (0, 2, 4, 6)]
            y_values = [float(quad[index]) for index in (1, 3, 5, 7)]
            if max(x_values) - min(x_values) <= 1 or max(y_values) - min(y_values) <= 1:
                raise ValueError("hour control has no clickable area")
            return [float(value) for value in quad]

        async def hit_matches(x: int, y: int) -> bool:
            hit = await command("DOM.getNodeForLocation", {"x": x, "y": y})
            hit_backend_id = hit.get("backendNodeId")
            if type(hit_backend_id) is int and hit_backend_id == target_backend_id:
                return True
            current_node_id = hit.get("nodeId")
            for _ in range(16):
                if type(current_node_id) is not int or current_node_id <= 0:
                    break
                node = (await command("DOM.describeNode", {"nodeId": current_node_id})).get("node")
                if not isinstance(node, dict):
                    break
                node_backend_id = node.get("backendNodeId")
                if type(node_backend_id) is int and node_backend_id == target_backend_id:
                    return True
                current_node_id = node.get("parentId")
            return False

        deadline = monotonic() + max(0.1, budget)
        for _attempt in range(4):
            await element.scroll_into_view()
            previous_quad: list[float] | None = None
            settled_quad: list[float] | None = None
            while monotonic() < deadline:
                quad = await read_quad()
                if previous_quad is not None and all(
                    abs(current - previous) <= 0.5
                    for current, previous in zip(quad, previous_quad, strict=True)
                ):
                    settled_quad = quad
                    break
                previous_quad = quad
                await sleep(0.1)
            if settled_quad is None:
                raise ValueError("hour control box did not settle")
            # Pydoll's WebElement.click dispatches at int(center), so the hit
            # test and pointer move must use the exact same pixel at
            # half-pixel bounds.
            x = int(sum(settled_quad[index] for index in (0, 2, 4, 6)) / 4)
            y = int(sum(settled_quad[index] for index in (1, 3, 5, 7)) / 4)
            if await hit_matches(x, y):
                await command(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": x, "y": y, "buttons": 0},
                )
                return x, y
            await sleep(0.1)
        raise ValueError("hour control center is covered")
    except BrowserSourceUnavailable:
        raise
    except Exception:
        raise BrowserSourceUnavailable("departure_hour_navigate") from None


async def wait_for_schedule(
    port: PydollScheduleCommitPort,
    travel_date: date,
    departure_hour: int,
    *,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> None:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        try:
            if await port.current_schedule() == (travel_date, departure_hour):
                return
        except source_unavailable_type:
            pass
        await sleep(0.1)
    raise source_unavailable_type("departure_schedule_readback")


async def wait_for_schedule_date(
    port: PydollScheduleCommitPort,
    travel_date: date,
    *,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> None:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        try:
            selected_date, _ = await port.current_schedule()
            if selected_date == travel_date:
                return
        except source_unavailable_type:
            pass
        await sleep(0.1)
    raise source_unavailable_type("departure_schedule_readback")


async def click_hour_and_confirm(
    port: PydollScheduleCommitPort,
    candidate: SearchHourCandidate,
    *,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    prime: Callable[[], Awaitable[tuple[int, int] | None]] | None = None,
) -> bool:
    async def command(method: str, params: dict[str, Any]) -> dict[str, Any]:
        response = await port._tab._execute_command({"method": method, "params": params})
        result = response.get("result") if isinstance(response, dict) else None
        if not isinstance(result, dict):
            raise TypeError("invalid CDP response")
        return result

    async def dispatch_press_release(x: int, y: int) -> None:
        # Press and release at the prime's settled center without scrolling
        # into view again. WebElement.click re-scrolls and re-reads the box,
        # which moves the carousel track a second time and lands the press
        # on a neighbour in the container.
        await command(
            "Input.dispatchMouseEvent",
            {
                "type": "mousePressed",
                "x": x,
                "y": y,
                "button": "left",
                "buttons": 1,
                "clickCount": 1,
            },
        )
        await sleep(0.1)
        await command(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseReleased",
                "x": x,
                "y": y,
                "button": "left",
                "buttons": 0,
                "clickCount": 1,
            },
        )

    async def poll_marker() -> bool:
        deadline = monotonic() + min(timeout_seconds(), 1)
        while monotonic() < deadline:
            state = await port._read_control_state(candidate.element)
            if "current" in state.container_classes:
                return True
            await sleep(0.05)
        return False

    if prime is None:
        await candidate.element.click()
        return await poll_marker()
    for _attempt in range(3):
        center = await prime()
        if center is None:
            continue
        await dispatch_press_release(*center)
        if await poll_marker():
            return True
    return False
