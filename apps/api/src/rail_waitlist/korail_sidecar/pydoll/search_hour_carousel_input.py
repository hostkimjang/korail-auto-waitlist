"""Own low-level Pydoll hour-carousel input without owning search orchestration."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from ..browser_contracts import BrowserSourceUnavailable

__all__ = (
    "PydollHourCarouselInputPort",
    "dispatch_mouse_event",
    "navigate_hour_carousel_by_keyboard",
    "swipe_hour_carousel",
)


# A wedged renderer or CDP connection can stall the release dispatch forever. The
# shield keeps the mouse up from being dropped mid-drag, so without a deadline the
# shielded cleanup itself becomes the hang: every repeated cancellation would block
# again on the same stalled request. A bounded release instead converts the stall
# into a fail-closed source-unavailable signal, which makes the search actor discard
# the owned session instead of reusing a page with a stuck mouse button.
HOUR_CAROUSEL_RELEASE_TIMEOUT_SECONDS = 2.0


class PydollHourCarouselInputPort(Protocol):
    _tab: Any

    async def _visible_elements(self, selector: str, *, scope: Any = None) -> list[Any]: ...

    async def _dispatch_mouse_event(
        self,
        event_type: str,
        x: float,
        y: float,
        *,
        buttons: int,
        button: str | None = None,
        click_count: int | None = None,
    ) -> None: ...


async def swipe_hour_carousel(
    port: PydollHourCarouselInputPort,
    dialog: Any,
    direction: str,
) -> None:
    async def _dom_bounds(element: Any) -> dict[str, float] | None:
        """Return viewport bounds from ``DOM.getContentQuads`` or ``None``.

        ``get_bounds_using_js`` runs a script evaluation; production Pydoll
        elements carry the DOM command seam, so the quad read keeps the
        pre-POST path free of ``Runtime.*`` commands.
        """

        execute_command = getattr(element, "_execute_command", None)
        object_id = getattr(element, "_object_id", None)
        if not callable(execute_command) or not isinstance(object_id, str) or not object_id:
            return None
        response = await execute_command(
            {"method": "DOM.getContentQuads", "params": {"objectId": object_id}}
        )
        result = response.get("result") if isinstance(response, dict) else None
        quads = result.get("quads") if isinstance(result, dict) else None
        if not isinstance(quads, list) or not quads:
            return None
        points = [point for quad in quads if isinstance(quad, list) for point in quad]
        if len(points) < 8 or not all(isinstance(point, (int, float)) for point in points):
            return None
        xs = points[0::2]
        ys = points[1::2]
        return {
            "x": float(min(xs)),
            "y": float(min(ys)),
            "width": float(max(xs) - min(xs)),
            "height": float(max(ys) - min(ys)),
        }

    viewports = await port._visible_elements(".slideWrap .slick-list", scope=dialog)
    if len(viewports) != 1:
        raise BrowserSourceUnavailable("departure_hour_navigate")
    try:
        await viewports[0].scroll_into_view()
        bounds = await _dom_bounds(viewports[0])
        if bounds is None:
            bounds = await viewports[0].get_bounds_using_js()
        x = float(bounds["x"])
        y = float(bounds["y"])
        width = float(bounds["width"])
        height = float(bounds["height"])
        if width < 40 or height <= 0:
            raise ValueError("invalid hour carousel bounds")
        leading_x = x + width * 0.75
        trailing_x = x + width * 0.25
        if direction == ".slick-prev":
            leading_x, trailing_x = trailing_x, leading_x
        pointer_y = y + height * 0.5
        await port._dispatch_mouse_event(
            "mouseMoved",
            leading_x,
            pointer_y,
            buttons=0,
        )
        pressed = False
        try:
            await port._dispatch_mouse_event(
                "mousePressed",
                leading_x,
                pointer_y,
                button="left",
                buttons=1,
                click_count=1,
            )
            pressed = True
            for step in range(1, 11):
                progress = step / 10
                await port._dispatch_mouse_event(
                    "mouseMoved",
                    leading_x + (trailing_x - leading_x) * progress,
                    pointer_y,
                    button="left",
                    buttons=1,
                )
                await asyncio.sleep(0.025)
        finally:
            if pressed:
                await asyncio.shield(
                    asyncio.wait_for(
                        port._dispatch_mouse_event(
                            "mouseReleased",
                            trailing_x,
                            pointer_y,
                            button="left",
                            buttons=0,
                            click_count=1,
                        ),
                        timeout=HOUR_CAROUSEL_RELEASE_TIMEOUT_SECONDS,
                    )
                )
    except BrowserSourceUnavailable:
        raise
    except Exception as error:
        raise BrowserSourceUnavailable("departure_hour_navigate") from error


async def navigate_hour_carousel_by_keyboard(
    port: PydollHourCarouselInputPort,
    dialog: Any,
    direction: str,
) -> bool:
    """Use the picker viewport's documented keyboard-style navigation when focusable."""

    async def _dispatch_key(
        port: PydollHourCarouselInputPort, key: str, code: str, virtual_key_code: int
    ) -> None:
        for event_type in ("rawKeyDown", "keyUp"):
            await port._tab._execute_command(
                {
                    "method": "Input.dispatchKeyEvent",
                    "params": {
                        "type": event_type,
                        "key": key,
                        "code": code,
                        "windowsVirtualKeyCode": virtual_key_code,
                        "nativeVirtualKeyCode": virtual_key_code,
                    },
                }
            )

    key, code, virtual_key_code = (
        ("ArrowLeft", "ArrowLeft", 37)
        if direction == ".slick-prev"
        else ("ArrowRight", "ArrowRight", 39)
    )
    try:
        viewports = await port._visible_elements(".slideWrap .slick-list", scope=dialog)
        if len(viewports) == 1:
            viewport = viewports[0]
            execute_command = getattr(viewport, "_execute_command", None)
            object_id = getattr(viewport, "_object_id", None)
            if callable(execute_command) and isinstance(object_id, str) and object_id:
                await execute_command({"method": "DOM.focus", "params": {"objectId": object_id}})
                await _dispatch_key(port, key, code, virtual_key_code)
                return True
    except Exception:  # noqa: BLE001 -- fall through to the scripted focus check.
        pass
    try:
        response = await dialog.execute_script(
            """
            function() {
              const viewports = this.querySelectorAll('.slideWrap .slick-list');
              if (viewports.length !== 1) return false;
              const viewport = viewports[0];
              viewport.focus({preventScroll: true});
              return document.activeElement === viewport
                || viewport.contains(document.activeElement);
            }
            """,
            return_by_value=True,
        )
        focused = response.get("result", {}).get("result", {}).get("value")
        if focused is not True:
            return False
        await _dispatch_key(port, key, code, virtual_key_code)
        return True
    except Exception:  # noqa: BLE001 -- unsupported browser input remains fail-closed.
        return False


async def dispatch_mouse_event(
    port: PydollHourCarouselInputPort,
    event_type: str,
    x: float,
    y: float,
    *,
    buttons: int,
    button: str | None = None,
    click_count: int | None = None,
) -> None:
    params: dict[str, object] = {
        "type": event_type,
        "x": round(x),
        "y": round(y),
        "buttons": buttons,
    }
    if button is not None:
        params["button"] = button
    if click_count is not None:
        params["clickCount"] = click_count
    # Pydoll's public mouse helper omits the CDP ``buttons`` bitmask on move.
    await port._tab._execute_command({"method": "Input.dispatchMouseEvent", "params": params})
