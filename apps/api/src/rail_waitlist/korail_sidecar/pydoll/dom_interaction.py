"""Perform generic Pydoll DOM queries and bounded waits without owning a tab lifecycle."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from logging import Logger
from typing import Any, Protocol

from ..browser_contracts import BrowserSourceUnavailable
from .live_dom import PydollControlState

__all__ = (
    "PydollDomInteractionPort",
    "click_exact_text",
    "evaluate_text",
    "evaluate_value",
    "find_exact_visible",
    "has_authenticated_header_dom",
    "has_exact_visible",
    "wait_for_dialog",
    "wait_for_enabled_exact_text",
    "wait_for_exact_text",
    "wait_for_value",
    "wait_for_visible_elements",
)


class PydollDomInteractionPort(Protocol):
    async def _evaluate_value(self, selector: str) -> object: ...

    async def _find_exact_visible(
        self,
        selector: str,
        text: str,
        *,
        scope: Any = None,
    ) -> Any: ...

    async def _visible_elements(self, selector: str, *, scope: Any = None) -> list[Any]: ...

    async def _read_control_state(self, element: Any) -> PydollControlState: ...

    def _control_state_log_value(self, state: PydollControlState) -> tuple[object, ...]: ...


async def _dom_command(tab: Any, method: str, params: dict[str, Any]) -> dict[str, Any]:
    response = await tab._execute_command({"method": method, "params": params})
    result = response.get("result") if isinstance(response, dict) else None
    if not isinstance(result, dict):
        raise ValueError(f"DOM command {method} returned an invalid response")
    return result


async def _dom_first_node_id(tab: Any, selector: str) -> int:
    document = await _dom_command(tab, "DOM.getDocument", {"depth": 1, "pierce": True})
    root = document.get("root")
    if not isinstance(root, dict) or not isinstance(root.get("nodeId"), int):
        raise ValueError("DOM.getDocument returned an invalid root node")
    found = await _dom_command(
        tab, "DOM.querySelector", {"nodeId": root["nodeId"], "selector": selector}
    )
    node_id = found.get("nodeId")
    return node_id if isinstance(node_id, int) else 0


class _TextExtractor(HTMLParser):
    """Collect rendered text from DOM.getOuterHTML without running page JS."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipped_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skipped_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skipped_depth:
            self._skipped_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skipped_depth:
            self.parts.append(data)


async def evaluate_value(tab: Any, selector: str) -> object:
    """Read a form control's ``value`` attribute via the DOM domain only.

    Keep the pre-submit read in the DOM domain without running page JavaScript.
    The provider's server-side detection rule is not established. The DOM
    domain exposes attributes, not live JS properties; the KORAIL form controls
    read here keep their value in the ``value`` attribute (verified in the
    t_9eda32ce container probe). A missing control reads as ``""``, matching
    the previous ``?? ''`` fallback.
    """

    node_id = await _dom_first_node_id(tab, selector)
    if node_id == 0:
        return ""
    # DOM.getAttributes (not getAttributeValue) so a control without a
    # ``value`` attribute reads as "" instead of an error envelope.
    result = await _dom_command(tab, "DOM.getAttributes", {"nodeId": node_id})
    attributes = result.get("attributes")
    if not isinstance(attributes, list):
        return ""
    for position in range(0, len(attributes) - 1, 2):
        if attributes[position] == "value":
            value = attributes[position + 1]
            return value if isinstance(value, str) else ""
    return ""


async def evaluate_text(tab: Any, selector: str) -> str:
    """Read an element's text via DOM.getOuterHTML, without script evaluation."""

    node_id = await _dom_first_node_id(tab, selector)
    if node_id == 0:
        return ""
    result = await _dom_command(tab, "DOM.getOuterHTML", {"nodeId": node_id})
    outer_html = result.get("outerHTML")
    if not isinstance(outer_html, str):
        return ""
    extractor = _TextExtractor()
    extractor.feed(outer_html)
    return "".join(extractor.parts)


async def wait_for_value(
    port: PydollDomInteractionPort,
    selector: str,
    expected: str,
    *,
    contains: bool = False,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> None:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        actual = str(await port._evaluate_value(selector)).strip()
        if (contains and expected in actual) or (not contains and actual == expected):
            return
        await sleep(0.1)
    raise source_unavailable_type("input_readback")


async def click_exact_text(
    port: PydollDomInteractionPort,
    selector: str,
    text: str,
) -> None:
    await (await port._find_exact_visible(selector, text)).click()


async def wait_for_exact_text(
    port: PydollDomInteractionPort,
    selector: str,
    text: str,
    *,
    scope: Any = None,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> Any:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        try:
            return await port._find_exact_visible(selector, text, scope=scope)
        except LookupError:
            await sleep(0.1)
    raise source_unavailable_type("visible_control")


async def wait_for_enabled_exact_text(
    port: PydollDomInteractionPort,
    selector: str,
    text: str,
    *,
    scope: Any = None,
    failure_stage: str = "disabled_control",
    accepted_labels: tuple[str, ...] = (),
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    event_logger: Logger,
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> Any:
    deadline = monotonic() + timeout_seconds()
    last_visible_count = 0
    last_states: list[PydollControlState] = []
    normalized_labels = {" ".join(label.split()) for label in (text, *accepted_labels)}
    while monotonic() < deadline:
        # Slick keeps disabled clones in the rendered tree while moving between ranges.
        # Inspect every exact visible match instead of trusting the first clone.
        visible = await port._visible_elements(selector, scope=scope)
        last_visible_count = len(visible)
        last_states = []
        for element in visible:
            label = " ".join(str(await element.text).split())
            if label not in normalized_labels:
                continue
            state = await port._read_control_state(element)
            last_states.append(state)
            if state.enabled:
                return element
        await sleep(0.1)
    event_logger.warning(
        "KORAIL Pydoll control unavailable stage=%s visible=%d exact=%d states=%s",
        failure_stage,
        last_visible_count,
        len(last_states),
        tuple(port._control_state_log_value(state) for state in last_states),
    )
    raise source_unavailable_type(failure_stage)


async def wait_for_visible_elements(
    port: PydollDomInteractionPort,
    selector: str,
    *,
    scope: Any = None,
    failure_stage: str,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    event_logger: Logger,
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> list[Any]:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        elements = await port._visible_elements(selector, scope=scope)
        if elements:
            return elements
        await sleep(0.1)
    event_logger.warning(
        "KORAIL Pydoll controls unavailable stage=%s visible=0",
        failure_stage,
    )
    raise source_unavailable_type(failure_stage)


async def wait_for_dialog(
    port: PydollDomInteractionPort,
    marker: str,
    *,
    timeout_seconds: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], Awaitable[object]],
    source_unavailable_type: type[BrowserSourceUnavailable] = BrowserSourceUnavailable,
) -> Any:
    deadline = monotonic() + timeout_seconds()
    while monotonic() < deadline:
        for dialog in await port._visible_elements("[role='dialog']"):
            if marker in (await dialog.text):
                return dialog
        await sleep(0.1)
    raise source_unavailable_type("dialog")


async def find_exact_visible(
    port: PydollDomInteractionPort,
    selector: str,
    text: str,
    *,
    scope: Any = None,
) -> Any:
    for element in await port._visible_elements(selector, scope=scope):
        if (await element.text).strip() == text:
            return element
    raise LookupError(text)


async def has_exact_visible(
    port: PydollDomInteractionPort,
    selector: str,
    text: str,
    *,
    scope: Any = None,
) -> bool:
    for element in await port._visible_elements(selector, scope=scope):
        try:
            if " ".join(str(await element.text).split()) == text:
                return True
        except Exception:  # noqa: BLE001, S112 -- skip detached React nodes.
            continue
    return False


def _dom_node_attributes(node: dict[str, Any]) -> dict[str, str]:
    raw = node.get("attributes")
    result: dict[str, str] = {}
    if isinstance(raw, list):
        for position in range(0, len(raw) - 1, 2):
            if isinstance(raw[position], str) and isinstance(raw[position + 1], str):
                result[raw[position]] = raw[position + 1]
    return result


def _dom_node_hidden(node: dict[str, Any]) -> bool:
    """Approximate computed visibility from the ``DOM.getDocument`` tree alone.

    Only the ``hidden`` attribute and inline ``display``/``visibility``
    declarations are observable; stylesheet-driven hiding cannot be seen
    from the tree, the same limitation the DOM-only snapshot already had.
    """

    if node.get("nodeType") != 1:
        return False
    attributes = _dom_node_attributes(node)
    if "hidden" in attributes:
        return True
    for declaration in attributes.get("style", "").split(";"):
        name, separator, raw_value = declaration.partition(":")
        if not separator:
            continue
        value = raw_value.strip().lower()
        if value.endswith("!important"):
            value = value[: -len("!important")].strip()
        if name.strip().lower() == "display" and value == "none":
            return True
        if name.strip().lower() == "visibility" and value in {"hidden", "collapse"}:
            return True
    return False


def _dom_subtree_text(node: dict[str, Any], *, hidden: bool) -> str:
    if hidden or _dom_node_hidden(node):
        return ""
    node_type = node.get("nodeType")
    if node_type == 3:
        value = node.get("nodeValue")
        return value if isinstance(value, str) else ""
    if node_type == 1 and str(node.get("nodeName", "")).upper() in {"SCRIPT", "STYLE"}:
        return ""
    children = node.get("children")
    if not isinstance(children, list):
        return ""
    return "".join(
        _dom_subtree_text(child, hidden=False) for child in children if isinstance(child, dict)
    )


def _dom_tree_has_authenticated_header(node: dict[str, Any], *, hidden: bool) -> bool:
    if hidden or _dom_node_hidden(node):
        return False
    if node.get("nodeType") == 1:
        name = str(node.get("nodeName", "")).upper()
        classes = set(_dom_node_attributes(node).get("class", "").split())
        if (name == "A" and "btnGoLogout" in classes) or (
            name == "BUTTON" and "logoutBtn" in classes
        ):
            if " ".join(_dom_subtree_text(node, hidden=False).split()) == "로그아웃":
                return True
    children = node.get("children")
    if isinstance(children, list):
        return any(
            _dom_tree_has_authenticated_header(child, hidden=False)
            for child in children
            if isinstance(child, dict)
        )
    return False


async def has_authenticated_header_dom(tab: Any) -> bool:
    """Return whether the authenticated header control is present in the DOM.

    This is a ``DOM.getDocument``-only read: it never sends a ``Runtime.*``
    command, unlike the element-based ``has_exact_visible`` path whose
    visibility check goes through ``Runtime.callFunctionOn``. It is
    evidence-only — a rendered header may be stale, so it never substitutes
    for a captured ``loginCheck`` verdict and must not promote a probe.
    An unreadable document reads as no affirmative evidence.
    """

    try:
        document = await _dom_command(tab, "DOM.getDocument", {"depth": -1, "pierce": True})
    except Exception:  # noqa: BLE001 -- no affirmative evidence without a document.
        return False
    root = document.get("root")
    if not isinstance(root, dict):
        return False
    return _dom_tree_has_authenticated_header(root, hidden=False)
