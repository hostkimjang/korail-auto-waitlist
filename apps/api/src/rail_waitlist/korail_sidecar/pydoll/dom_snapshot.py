"""Read a page snapshot through the DOM domain only.

The full ``PydollSearchDomDriver.snapshot`` runs a script to collect train
rows, which is only needed after the search POST. Before the POST the driver
only needs body text, URL and title for protection classification and the
public-notice presence gate, so this module reads those from a
``DOM.getDocument`` tree plus ``Page.getNavigationHistory``. No script
evaluation is sent on this path. ``wait_for_result`` polling reuses the
same reader after the POST, so its row and body-text visibility must match
the script snapshot: ``hidden`` attributes and inline ``display`` /
``visibility`` declarations are filtered, including through ancestors.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from .page_contracts import PydollPageSnapshot, PydollSeatBox, PydollTrainRow

__all__ = ("pre_submit_snapshot",)

ExecuteCommand = Callable[[dict[str, Any]], Awaitable[Mapping[str, Any]]]

_SKIPPED_TAGS = frozenset({"SCRIPT", "STYLE"})


def _attributes(node: Mapping[str, Any]) -> dict[str, str]:
    raw = node.get("attributes")
    result: dict[str, str] = {}
    if isinstance(raw, list):
        for position in range(0, len(raw) - 1, 2):
            if isinstance(raw[position], str) and isinstance(raw[position + 1], str):
                result[raw[position]] = raw[position + 1]
    return result


def _is_hidden(node: Mapping[str, Any]) -> bool:
    """Approximate the script snapshot's computed-style visibility check.

    A ``DOM.getDocument`` tree carries no computed styles or geometry, so
    only the ``hidden`` attribute and inline ``display``/``visibility``
    declarations are observable. Hidden state propagates from ancestors,
    matching how ``display: none`` on a container hides its descendants.
    Stylesheet-driven hiding cannot be seen from the tree and is left
    unfiltered, the same limitation the pre-submit snapshot already had.
    """
    if node.get("nodeType") != 1:
        return False
    attributes = _attributes(node)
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
        if name.strip().lower() == "visibility" and value in ("hidden", "collapse"):
            return True
    return False


def _collect_text(node: Mapping[str, Any], parts: list[str]) -> None:
    node_type = node.get("nodeType")
    if node_type == 3:
        value = node.get("nodeValue")
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
        return
    if node_type == 1 and str(node.get("nodeName", "")).upper() in _SKIPPED_TAGS:
        return
    if _is_hidden(node):
        return
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                _collect_text(child, parts)


def _find_first(node: Mapping[str, Any], node_name: str) -> Mapping[str, Any] | None:
    if str(node.get("nodeName", "")).upper() == node_name:
        return node
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                found = _find_first(child, node_name)
                if found is not None:
                    return found
    return None


def _class_tokens(node: Mapping[str, Any]) -> frozenset[str]:
    class_value = _attributes(node).get("class", "")
    return frozenset(class_value.split())


def _find_all_descendants(
    node: Mapping[str, Any], predicate: Callable[[Mapping[str, Any]], bool]
) -> list[Mapping[str, Any]]:
    found: list[Mapping[str, Any]] = []
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                if predicate(child):
                    found.append(child)
                found.extend(_find_all_descendants(child, predicate))
    return found


def _find_visible_descendant(
    node: Mapping[str, Any], predicate: Callable[[Mapping[str, Any]], bool]
) -> Mapping[str, Any] | None:
    if _is_hidden(node):
        return None
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                if not _is_hidden(child) and predicate(child):
                    return child
                found = _find_visible_descendant(child, predicate)
                if found is not None:
                    return found
    return None


def _find_visible_descendants(
    node: Mapping[str, Any], predicate: Callable[[Mapping[str, Any]], bool]
) -> list[Mapping[str, Any]]:
    found: list[Mapping[str, Any]] = []
    if _is_hidden(node):
        return found

    def visit(current: Mapping[str, Any]) -> None:
        children = current.get("children")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, Mapping):
                    if _is_hidden(child):
                        continue
                    if predicate(child):
                        found.append(child)
                    visit(child)

    visit(node)
    return found


def _collect_raw_text(node: Mapping[str, Any], parts: list[str]) -> None:
    if node.get("nodeType") == 3:
        value = node.get("nodeValue")
        if isinstance(value, str):
            parts.append(value)
        return
    if node.get("nodeType") == 1:
        if str(node.get("nodeName", "")).upper() in _SKIPPED_TAGS or _is_hidden(node):
            return
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                _collect_raw_text(child, parts)


def _node_text(node: Mapping[str, Any]) -> str:
    # Concatenate text nodes verbatim, like the script snapshot's
    # ``innerText``: inserting a separator between inline fragments would
    # change ``train_row_identity`` inputs versus the script snapshot and
    # break expansion deduplication across the two readers.
    parts: list[str] = []
    _collect_raw_text(node, parts)
    return "".join(parts)


def _parse_train_rows(root: Mapping[str, Any]) -> tuple[PydollTrainRow, ...]:
    rows: list[PydollTrainRow] = []
    for row in _find_visible_descendants(
        root,
        lambda node: (
            str(node.get("nodeName", "")).upper() == "LI" and "tckList" in _class_tokens(node)
        ),
    ):
        inner = (
            _find_visible_descendant(row, lambda node: "tck_inner" in _class_tokens(node)) or row
        )
        tit_box = _find_visible_descendant(inner, lambda node: "tit_box" in _class_tokens(node))
        number_node = (
            _find_visible_descendant(tit_box, lambda node: "num" in _class_tokens(node))
            if tit_box is not None
            else None
        )
        route_node = _find_visible_descendant(
            inner,
            lambda node: "data_box" in _class_tokens(node) and "right" in _class_tokens(node),
        )
        seats = tuple(
            PydollSeatBox(
                text=_node_text(box),
                classes=_class_tokens(box)
                | frozenset().union(
                    *(
                        _class_tokens(item)
                        for item in _find_all_descendants(
                            box,
                            lambda node: bool(_class_tokens(node) & {"sold_out", "sold_out_soon"}),
                        )
                    ),
                    frozenset(),
                ),
            )
            for box in _find_visible_descendants(
                inner, lambda node: "price_box" in _class_tokens(node)
            )
        )
        rows.append(
            PydollTrainRow(
                kind_text=_node_text(tit_box) if tit_box is not None else "",
                train_number=_node_text(number_node) if number_node is not None else "",
                route_text=_node_text(route_node) if route_node is not None else "",
                seats=seats,
                full_text=_node_text(row),
            )
        )
    return tuple(rows)


async def _current_url(execute_command: ExecuteCommand) -> str:
    try:
        response = await execute_command({"method": "Page.getNavigationHistory", "params": {}})
    except Exception:  # noqa: BLE001 -- URL is diagnostic; body text still classifies.
        return ""
    result = response.get("result")
    if not isinstance(result, Mapping):
        return ""
    entries = result.get("entries")
    index = result.get("currentIndex")
    if isinstance(entries, list) and isinstance(index, int) and 0 <= index < len(entries):
        entry = entries[index]
        url = entry.get("url")
        if isinstance(url, str):
            return url
    return ""


def _is_protection_surface(node: Mapping[str, Any]) -> bool:
    """Match the CSS surface classes/roles the script snapshot queries."""

    if node.get("nodeType") != 1:
        return False
    attributes = _attributes(node)
    if attributes.get("role") == "alert" or attributes.get("aria-modal") == "true":
        return True
    if str(node.get("nodeName", "")).upper() == "DIALOG" and "open" in attributes:
        return True
    return bool(_class_tokens(node) & {"alert", "error", "popup", "modal"})


def _protection_texts(root: Mapping[str, Any]) -> tuple[str, ...]:
    """Visible protection-surface texts, mirroring the script snapshot."""

    return tuple(
        _node_text(node) for node in _find_visible_descendants(root, _is_protection_surface)
    )


async def pre_submit_snapshot(
    execute_command: ExecuteCommand,
    *,
    network_responses: tuple[tuple[int, str], ...] = (),
) -> PydollPageSnapshot:
    """Return body text, URL, title and protection surfaces without script evaluation."""

    response = await execute_command(
        {"method": "DOM.getDocument", "params": {"depth": -1, "pierce": True}}
    )
    result = response.get("result")
    root = result.get("root") if isinstance(result, Mapping) else None
    if not isinstance(root, Mapping):
        raise ValueError("DOM.getDocument returned an invalid root node")
    body = _find_first(root, "BODY")
    parts: list[str] = []
    if body is not None:
        _collect_text(body, parts)
    title_node = _find_first(root, "TITLE")
    title_parts: list[str] = []
    if title_node is not None:
        _collect_text(title_node, title_parts)
    return PydollPageSnapshot(
        body_text="\n".join(parts),
        rows=_parse_train_rows(root),
        url=await _current_url(execute_command),
        title=" ".join(title_parts),
        network_responses=network_responses,
        protection_texts=_protection_texts(root),
    )
