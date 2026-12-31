"""Observe and stabilize the official Pydoll hour carousel without owning input order."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from logging import Logger
from typing import Any, Protocol

from ..browser_contracts import BrowserSourceUnavailable
from .search_driver import SearchControlState, SearchHourCandidate

__all__ = (
    "PydollHourCarouselObservationPort",
    "find_hour_navigation_control",
    "hour_carousel_control_metadata",
    "log_hour_window_navigation_failure",
    "read_hour_candidates",
    "wait_for_hour_animation",
    "wait_for_hour_window_change",
)


class PydollHourCarouselObservationPort(Protocol):
    async def _visible_elements(self, selector: str, *, scope: Any = None) -> list[Any]: ...

    async def _read_control_state(self, element: Any) -> SearchControlState: ...

    async def _read_hour_candidates(
        self,
        selector: str,
        *,
        scope: Any,
        visible_only: bool = True,
    ) -> list[SearchHourCandidate]: ...

    def _current_hour_window(
        self,
        candidates: list[SearchHourCandidate],
    ) -> list[SearchHourCandidate]: ...

    async def _wait_for_hour_animation(
        self,
        dialog: Any,
        expected_hours: tuple[int, ...],
    ) -> None: ...

    async def _hour_carousel_control_metadata(self, dialog: Any) -> tuple[object, ...]: ...


async def read_hour_candidates(
    port: PydollHourCarouselObservationPort,
    selector: str,
    *,
    scope: Any,
    visible_only: bool = True,
) -> list[SearchHourCandidate]:
    candidates: list[SearchHourCandidate] = []
    if visible_only:
        elements = await port._visible_elements(selector, scope=scope)
    else:
        elements = await scope.query(selector, find_all=True, raise_exc=False) or []
        if hasattr(elements, "__aiter__"):
            elements = [element async for element in elements]
        else:
            elements = list(elements)
    for element in elements:
        label = (await element.text).strip()
        if re.fullmatch(r"\d{2}시", label) is None:
            continue
        candidates.append(
            SearchHourCandidate(
                element=element,
                hour=int(label.removesuffix("시")),
                state=await port._read_control_state(element),
            )
        )
    return candidates


async def wait_for_hour_window_change(
    port: PydollHourCarouselObservationPort,
    dialog: Any,
    before: tuple[int, ...],
    direction: str,
    *,
    timeout_seconds: float | None,
    default_timeout_seconds: float,
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
) -> bool:
    timeout = min(default_timeout_seconds, 3) if timeout_seconds is None else timeout_seconds
    deadline = monotonic() + max(0.05, timeout)
    stable_progress: tuple[int, ...] = ()
    stable_reads = 0
    while monotonic() < deadline:
        candidates = await port._read_hour_candidates(
            ".slideWrap .slick-slide.slick-active :is(a, span.disabled)", scope=dialog
        )
        after = tuple(candidate.hour for candidate in port._current_hour_window(candidates))
        progressed = bool(after) and (
            (direction == ".slick-next" and after[0] > before[0])
            or (direction == ".slick-prev" and after[0] < before[0])
        )
        if progressed:
            if after == stable_progress:
                stable_reads += 1
            else:
                stable_progress = after
                stable_reads = 1
            if stable_reads >= 2:
                await port._wait_for_hour_animation(dialog, after)
                return True
        else:
            stable_progress = ()
            stable_reads = 0
        await sleep(0.05)
    return False


async def log_hour_window_navigation_failure(
    port: PydollHourCarouselObservationPort,
    dialog: Any,
    before: tuple[int, ...],
    *,
    event_logger: Logger,
) -> None:
    candidates = await port._read_hour_candidates(
        ".slideWrap .slick-slide.slick-active :is(a, span.disabled)", scope=dialog
    )
    after = tuple(candidate.hour for candidate in port._current_hour_window(candidates))
    event_logger.warning(
        "KORAIL Pydoll hour window did not change stage=departure_hour_navigate "
        "before=%s after=%s controls=%s",
        before,
        after,
        await port._hour_carousel_control_metadata(dialog),
    )


async def wait_for_hour_animation(
    port: PydollHourCarouselObservationPort,
    dialog: Any,
    expected_hours: tuple[int, ...],
    *,
    sleep: Callable[[float], Awaitable[object]],
) -> None:
    """Wait until the active window settles on ``expected_hours``.

    The transition duration is a computed style, which only script
    evaluation can read, so instead of measuring it this polls the DOM
    candidate reads until the window matches or the bounded attempt budget
    (32 reads at 50 ms, about the previous 1.5 s cap) is exhausted.
    """

    try:
        for _attempt in range(32):
            candidates = await port._read_hour_candidates(
                ".slideWrap .slick-slide.slick-active :is(a, span.disabled)",
                scope=dialog,
            )
            settled_hours = tuple(
                candidate.hour for candidate in port._current_hour_window(candidates)
            )
            if settled_hours == expected_hours:
                return
            await sleep(0.05)
        raise ValueError("hour transition did not settle")
    except BrowserSourceUnavailable:
        raise
    except Exception as error:
        raise BrowserSourceUnavailable("departure_hour_navigate") from error


async def hour_carousel_control_metadata(
    dialog: Any,
    *,
    sanitize_class_tokens: Callable[[object], tuple[str, ...]],
) -> tuple[object, ...]:
    """Return bounded structural metadata only; never page text, URLs, or request values."""

    def _node_class_tokens(node: Any) -> list[str]:
        if not isinstance(node, dict):
            return []
        raw = node.get("attributes")
        if not isinstance(raw, list):
            return []
        for position in range(0, len(raw) - 1, 2):
            if raw[position] == "class":
                class_value = raw[position + 1]
                if isinstance(class_value, str):
                    return class_value.split()
        return []

    def _walk_dom_nodes(node: Any) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        stack: list[Any] = [node]
        while stack:
            current = stack.pop()
            if not isinstance(current, dict):
                continue
            collected.append(current)
            children = current.get("children")
            if isinstance(children, list):
                stack.extend(reversed(children))
        return collected

    async def _dom_hour_carousel_control_metadata(
        dialog: Any,
        *,
        sanitize_class_tokens: Callable[[object], tuple[str, ...]],
    ) -> tuple[object, ...] | None:
        """DOM-tree metadata for the carousel, or ``None`` without a DOM seam."""

        execute_command = getattr(dialog, "_execute_command", None)
        object_id = getattr(dialog, "_object_id", None)
        if not callable(execute_command) or not isinstance(object_id, str) or not object_id:
            return None
        response = await execute_command(
            {
                "method": "DOM.describeNode",
                "params": {"objectId": object_id, "depth": -1, "pierce": True},
            }
        )
        result = response.get("result") if isinstance(response, dict) else None
        root = result.get("node") if isinstance(result, dict) else None
        if not isinstance(root, dict):
            return ()
        nodes = _walk_dom_nodes(root)
        wrap = next(
            (
                node
                for node in nodes
                if node.get("nodeType") == 1 and "slideWrap" in _node_class_tokens(node)
            ),
            None,
        )
        if wrap is None:
            return ()
        entries: list[tuple[object, ...]] = []
        for node in nodes:
            if node.get("nodeType") != 1 or str(node.get("nodeName", "")).upper() not in {
                "BUTTON",
                "A",
            }:
                continue
            entries.append(
                (
                    str(node.get("nodeName", "")).lower()[:16],
                    sanitize_class_tokens(" ".join(_node_class_tokens(node)[:8])),
                    "inside" if _is_descendant(wrap, node) else "after",
                    (),
                )
            )
            if len(entries) >= 24:
                break
        return tuple(entries)

    def _is_descendant(ancestor: dict[str, Any], node: dict[str, Any]) -> bool:
        return any(child is node for child in _walk_dom_nodes(ancestor) if child is not ancestor)

    dom_metadata = await _dom_hour_carousel_control_metadata(
        dialog, sanitize_class_tokens=sanitize_class_tokens
    )
    if dom_metadata is not None:
        return dom_metadata
    try:
        response = await dialog.execute_script(
            """
            function() {
              const visible = (element) => {
                const style = getComputedStyle(element);
                const rect = element.getBoundingClientRect();
                return style.display !== 'none' && style.visibility !== 'hidden'
                  && rect.width > 0 && rect.height > 0;
              };
              const wrap = this.querySelector('.slideWrap');
              if (!wrap) return [];
              const root = wrap.parentElement?.parentElement || wrap.parentElement || wrap;
              return Array.from(root.querySelectorAll('button, a'))
                .filter(visible)
                .slice(0, 24)
                .map((element) => {
                  const relation = wrap.contains(element)
                    ? 'inside'
                    : (wrap.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING)
                      ? 'after'
                      : 'before';
                  return {
                    tag: element.tagName.toLowerCase(),
                    classes: Array.from(element.classList).slice(0, 8),
                    relation,
                    parentClasses: Array.from(
                      element.parentElement?.classList || []
                    ).slice(0, 8),
                  };
                });
            }
            """,
            return_by_value=True,
        )
        value = response.get("result", {}).get("result", {}).get("value", [])
        if not isinstance(value, list):
            return ()
        return tuple(
            (
                str(item.get("tag", ""))[:16],
                sanitize_class_tokens(" ".join(item.get("classes", []))),
                str(item.get("relation", ""))[:8],
                sanitize_class_tokens(" ".join(item.get("parentClasses", []))),
            )
            for item in value
            if isinstance(item, dict)
        )
    except Exception:  # noqa: BLE001 -- diagnostic metadata must not mask the failure.
        return ()


async def find_hour_navigation_control(
    port: PydollHourCarouselObservationPort,
    direction: str,
    *,
    scope: Any,
) -> Any | None:
    """Resolve one enabled time-carousel arrow owned by ``.slideWrap`` only."""

    visible = await port._visible_elements(
        f".slideWrap :is(button, a){direction}:not(.slick-disabled)", scope=scope
    )
    states = [(element, await port._read_control_state(element)) for element in visible]
    enabled = [element for element, state in states if state.enabled]
    if len(enabled) == 1:
        return enabled[0]
    return None
