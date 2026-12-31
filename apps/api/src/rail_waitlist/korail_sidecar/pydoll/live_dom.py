"""Read live Pydoll controls without owning browser lifecycle or polling."""

from __future__ import annotations

import re
from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Any

from .reservation_driver import ReservationControlState
from .search_driver import SearchControlState
from .search_hour_policy import has_disabled_class

__all__ = (
    "PydollControlState",
    "read_control_state",
    "sanitized_class_tokens",
    "visible_elements",
)


@dataclass(frozen=True)
class PydollControlState(ReservationControlState, SearchControlState):
    enabled: bool
    aria_disabled: str
    disabled_attribute: bool
    classes: tuple[str, ...]
    container_classes: tuple[str, ...]
    slide_classes: tuple[str, ...]
    read_error: bool = False


def sanitized_class_tokens(value: object) -> tuple[str, ...]:
    """Keep bounded CSS token metadata without persisting page text or request values."""

    return tuple(
        token for token in str(value).split()[:8] if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", token)
    )


async def visible_elements(root: Any, selector: str) -> list[Any]:
    elements = await root.query(selector, find_all=True, raise_exc=False)
    if elements is None:
        return []
    if isinstance(elements, AsyncIterable):
        candidates = [element async for element in elements]
    else:
        candidates = list(elements)
    visible: list[Any] = []
    for element in candidates:
        try:
            if await element.is_visible():
                visible.append(element)
        except Exception:  # noqa: BLE001, S112 -- detached React nodes are skipped.
            continue
    return visible


async def read_control_state(element: Any) -> PydollControlState:
    """Read dynamic control attributes from the live DOM instead of Pydoll's cache."""

    def _control_state_from_fields(
        *,
        aria_disabled: str,
        disabled_attribute: bool,
        class_name: object,
        container_class_name: object,
        slide_class_name: object,
    ) -> PydollControlState:
        classes = sanitized_class_tokens(class_name)
        container_classes = sanitized_class_tokens(container_class_name)
        slide_classes = sanitized_class_tokens(slide_class_name)
        class_disabled = (
            has_disabled_class(classes)
            or has_disabled_class(container_classes)
            or has_disabled_class(slide_classes)
        )
        recognized_aria_disabled = aria_disabled in {"", "true", "false"}
        return PydollControlState(
            enabled=(
                recognized_aria_disabled
                and not disabled_attribute
                and aria_disabled != "true"
                and not class_disabled
            ),
            aria_disabled=aria_disabled if aria_disabled in {"", "true", "false"} else "other",
            disabled_attribute=disabled_attribute,
            classes=classes,
            container_classes=container_classes,
            slide_classes=slide_classes,
        )

    def _node_attributes(node: object) -> dict[str, str]:
        result: dict[str, str] = {}
        if isinstance(node, dict):
            raw = node.get("attributes")
            if isinstance(raw, list):
                for position in range(0, len(raw) - 1, 2):
                    if isinstance(raw[position], str) and isinstance(raw[position + 1], str):
                        result[raw[position]] = raw[position + 1]
        return result

    async def _dom_control_state(element: Any) -> PydollControlState:
        """Read live control attributes via ``DOM.describeNode``/``getAttributes``.

        Production Pydoll elements carry ``_object_id`` and ``_execute_command``;
        test doubles without them fall back to the scripted read below. The DOM
        path never sends a ``Runtime.*`` command or enables that domain before
        submission. This preserves our command sequence; the provider's
        server-side detection criteria are not established.
        """

        execute_command = getattr(element, "_execute_command", None)
        object_id = getattr(element, "_object_id", None)
        if not callable(execute_command) or not isinstance(object_id, str) or not object_id:
            raise LookupError("element has no DOM command seam")

        async def _send(command: dict[str, Any]) -> dict[str, Any]:
            response = await execute_command(command)
            result = response.get("result") if isinstance(response, dict) else None
            if not isinstance(result, dict):
                raise ValueError("DOM command returned an invalid response")
            return result

        described = await _send({"method": "DOM.describeNode", "params": {"objectId": object_id}})
        node = described.get("node")
        if not isinstance(node, dict) or not isinstance(node.get("nodeId"), int):
            raise ValueError("DOM.describeNode returned an invalid node")
        attributes = _node_attributes(node)
        if not isinstance(node.get("parentId"), int):
            raise ValueError("DOM.describeNode returned no parentId")
        container_class_name = ""
        slide_class_name = ""
        parent_id = node.get("parentId")
        for _ in range(12):
            if not isinstance(parent_id, int) or parent_id <= 0:
                break
            parent = await _send({"method": "DOM.describeNode", "params": {"nodeId": parent_id}})
            parent_node = parent.get("node")
            if not isinstance(parent_node, dict):
                break
            fetched = await _send({"method": "DOM.getAttributes", "params": {"nodeId": parent_id}})
            raw_attributes = fetched.get("attributes")
            if isinstance(raw_attributes, list):
                parent_attributes = _node_attributes({"attributes": raw_attributes})
            else:
                parent_attributes = _node_attributes(parent_node)
            if not container_class_name and str(parent_node.get("nodeName", "")).upper() in {
                "TD",
                "LI",
            }:
                container_class_name = parent_attributes.get("class", "")
            if not slide_class_name and "slick-slide" in parent_attributes.get("class", "").split():
                slide_class_name = parent_attributes.get("class", "")
            parent_id = parent_node.get("parentId")
        if not container_class_name and not slide_class_name:
            raise ValueError("DOM parent walk found no container or slide")
        return _control_state_from_fields(
            aria_disabled=attributes.get("aria-disabled", "").lower(),
            disabled_attribute="disabled" in attributes,
            class_name=attributes.get("class", ""),
            container_class_name=container_class_name,
            slide_class_name=slide_class_name,
        )

    try:
        return await _dom_control_state(element)
    except Exception:  # noqa: BLE001 -- any DOM read failure falls back to the scripted read.
        pass
    try:
        response = await element.execute_script(
            """
            function() {
              const container = this.closest('td, li');
              const slide = this.closest('.slick-slide');
              return {
                ariaDisabled: (this.getAttribute('aria-disabled') || '').toLowerCase(),
                disabledAttribute: this.hasAttribute('disabled') || Boolean(this.disabled),
                className: typeof this.className === 'string' ? this.className : '',
                containerClassName: container && typeof container.className === 'string'
                  ? container.className : '',
                slideClassName: slide && typeof slide.className === 'string'
                  ? slide.className : '',
              };
            }
            """,
            return_by_value=True,
        )
        value = response.get("result", {}).get("result", {}).get("value", {})
        if not isinstance(value, dict):
            raise TypeError("control state is not an object")
        aria_disabled = str(value.get("ariaDisabled", "")).lower()
        return _control_state_from_fields(
            aria_disabled=aria_disabled,
            disabled_attribute=bool(value.get("disabledAttribute", False)),
            class_name=value.get("className", ""),
            container_class_name=value.get("containerClassName", ""),
            slide_class_name=value.get("slideClassName", ""),
        )
    except Exception:  # noqa: BLE001 -- optional backend response shapes are not stable.
        return PydollControlState(
            enabled=False,
            aria_disabled="read_error",
            disabled_attribute=False,
            classes=(),
            container_classes=(),
            slide_classes=(),
            read_error=True,
        )
