from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from urllib.parse import quote

import pytest

from rail_waitlist.korail_sidecar.pydoll.dom_snapshot import pre_submit_snapshot
from rail_waitlist.korail_sidecar.pydoll.page_safety import classify_pydoll_page_block


def _tree() -> dict[str, object]:
    return {
        "nodeType": 9,
        "nodeName": "#document",
        "children": [
            {
                "nodeType": 1,
                "nodeName": "HTML",
                "children": [
                    {
                        "nodeType": 1,
                        "nodeName": "HEAD",
                        "children": [
                            {
                                "nodeType": 1,
                                "nodeName": "TITLE",
                                "children": [{"nodeType": 3, "nodeValue": "코레일 열차 조회"}],
                            }
                        ],
                    },
                    {
                        "nodeType": 1,
                        "nodeName": "BODY",
                        "children": [
                            {"nodeType": 3, "nodeValue": "출발역 선택"},
                            {
                                "nodeType": 1,
                                "nodeName": "SCRIPT",
                                "children": [{"nodeType": 3, "nodeValue": "hidden"}],
                            },
                            {"nodeType": 3, "nodeValue": "열차 조회"},
                            {
                                "nodeType": 1,
                                "nodeName": "LI",
                                "attributes": ["class", "tckList"],
                                "children": [
                                    {
                                        "nodeType": 1,
                                        "nodeName": "DIV",
                                        "attributes": ["class", "tck_inner"],
                                        "children": [
                                            {
                                                "nodeType": 1,
                                                "nodeName": "DIV",
                                                "attributes": ["class", "tit_box"],
                                                "children": [
                                                    {
                                                        "nodeType": 1,
                                                        "nodeName": "SPAN",
                                                        "attributes": ["class", "num"],
                                                        "children": [
                                                            {
                                                                "nodeType": 3,
                                                                "nodeValue": "1161",
                                                            }
                                                        ],
                                                    },
                                                    {"nodeType": 3, "nodeValue": "무궁화호"},
                                                ],
                                            },
                                            {
                                                "nodeType": 1,
                                                "nodeName": "DIV",
                                                "attributes": ["class", "data_box right"],
                                                "children": [
                                                    {"nodeType": 3, "nodeValue": "서울 → 부산"}
                                                ],
                                            },
                                            {
                                                "nodeType": 1,
                                                "nodeName": "DIV",
                                                "attributes": ["class", "price_box"],
                                                "children": [
                                                    {"nodeType": 3, "nodeValue": "일반실 2석"}
                                                ],
                                            },
                                        ],
                                    }
                                ],
                            },
                        ],
                    },
                ],
            }
        ],
    }


@pytest.mark.asyncio
async def test_pre_submit_snapshot_reads_dom_tree_without_runtime() -> None:
    commands: list[dict[str, object]] = []

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        commands.append(command)
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": _tree()}}
        if command["method"] == "Page.getNavigationHistory":
            return {
                "result": {
                    "currentIndex": 0,
                    "entries": [{"url": "https://www.korail.com/ticket/search/list"}],
                }
            }
        raise AssertionError(command)

    snapshot = await pre_submit_snapshot(execute_command, network_responses=((403, "document"),))

    assert snapshot.body_text.startswith("출발역 선택\n열차 조회")
    assert "서울 → 부산" in snapshot.body_text
    assert snapshot.title == "코레일 열차 조회"
    assert snapshot.url == "https://www.korail.com/ticket/search/list"
    assert len(snapshot.rows) == 1
    assert snapshot.rows[0].train_number == "1161"
    assert snapshot.rows[0].route_text == "서울 → 부산"
    assert snapshot.rows[0].seats[0].text == "일반실 2석"
    assert snapshot.network_responses == ((403, "document"),)
    assert [command["method"] for command in commands] == [
        "DOM.getDocument",
        "Page.getNavigationHistory",
    ]
    assert not any(str(command["method"]).startswith("Runtime.") for command in commands)


@pytest.mark.asyncio
async def test_pre_submit_snapshot_excludes_hidden_rows_and_text() -> None:
    tree = _tree()
    root_children = tree.get("children")
    assert isinstance(root_children, list)
    html = root_children[0]
    assert isinstance(html, dict)
    html_children = html.get("children")
    assert isinstance(html_children, list)
    body = html_children[1]
    assert isinstance(body, dict)
    body_children = body.get("children")
    assert isinstance(body_children, list)
    children: list[object] = body_children
    # A hidden alert sibling must not leak into body_text.
    children.append(
        {
            "nodeType": 1,
            "nodeName": "DIV",
            "attributes": ["hidden", ""],
            "children": [{"nodeType": 3, "nodeValue": "비정상 접근입니다"}],
        }
    )
    # A second tckList row hidden by its own attribute is excluded, as is
    # a third row hidden through a display:none ancestor.
    hidden_row = {
        "nodeType": 1,
        "nodeName": "LI",
        "attributes": ["class", "tckList", "hidden", ""],
        "children": [
            {
                "nodeType": 1,
                "nodeName": "DIV",
                "attributes": ["class", "tck_inner"],
                "children": [
                    {
                        "nodeType": 1,
                        "nodeName": "DIV",
                        "attributes": ["class", "tit_box"],
                        "children": [
                            {
                                "nodeType": 1,
                                "nodeName": "SPAN",
                                "attributes": ["class", "num"],
                                "children": [{"nodeType": 3, "nodeValue": "9999"}],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    children.append(hidden_row)
    children.append(
        {
            "nodeType": 1,
            "nodeName": "UL",
            "attributes": ["style", "display: none"],
            "children": [hidden_row],
        }
    )

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": tree}}
        if command["method"] == "Page.getNavigationHistory":
            return {"result": {"currentIndex": 0, "entries": [{"url": "https://example.test/"}]}}
        raise AssertionError(command)

    snapshot = await pre_submit_snapshot(execute_command)

    assert [row.train_number for row in snapshot.rows] == ["1161"]
    assert "비정상 접근입니다" not in snapshot.body_text
    assert "9999" not in snapshot.body_text


@pytest.mark.asyncio
async def test_pre_submit_snapshot_route_text_matches_innertext_concatenation() -> None:
    tree = _tree()
    root_children = tree.get("children")
    assert isinstance(root_children, list)
    html = root_children[0]
    assert isinstance(html, dict)
    html_children = html.get("children")
    assert isinstance(html_children, list)
    body = html_children[1]
    assert isinstance(body, dict)
    body_children = body.get("children")
    assert isinstance(body_children, list)
    row = body_children[-1]
    assert isinstance(row, dict)
    inner = row.get("children")
    assert isinstance(inner, list)
    inner_div = inner[0]
    assert isinstance(inner_div, dict)
    inner_children = inner_div.get("children")
    assert isinstance(inner_children, list)
    route = inner_children[1]
    assert isinstance(route, dict)
    route_children = route.get("children")
    assert isinstance(route_children, list)
    route_children.append(
        {"nodeType": 3, "nodeValue": "(15:45 ~ 18:30)"},
    )
    route_children.append(
        {
            "nodeType": 1,
            "nodeName": "SPAN",
            "children": [{"nodeType": 3, "nodeValue": "소요시간: 2시간 45분"}],
        }
    )

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": tree}}
        if command["method"] == "Page.getNavigationHistory":
            return {"result": {"currentIndex": 0, "entries": [{"url": "https://example.test/"}]}}
        raise AssertionError(command)

    snapshot = await pre_submit_snapshot(execute_command)

    assert snapshot.rows[0].route_text == "서울 → 부산(15:45 ~ 18:30)소요시간: 2시간 45분"


@pytest.mark.asyncio
async def test_pre_submit_snapshot_rejects_invalid_document_root() -> None:
    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        return {"result": {"root": "not-a-node"}}

    with pytest.raises(ValueError):
        await pre_submit_snapshot(execute_command)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failing_method", ("CSS.enable", "CSS.getComputedStyleForNode", "CSS.disable")
)
async def test_marker_style_probe_failure_keeps_the_protection_verdict(
    failing_method: str,
) -> None:
    commands: list[str] = []
    root = {
        "nodeType": 9,
        "nodeName": "#document",
        "children": [
            {
                "nodeType": 1,
                "nodeName": "BODY",
                "nodeId": 1,
                "children": [
                    {
                        "nodeType": 1,
                        "nodeName": "DIV",
                        "nodeId": 2,
                        "children": [{"nodeType": 3, "nodeValue": "CODE : -8003 secret-fixture"}],
                    }
                ],
            }
        ],
    }

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        method = str(command["method"])
        commands.append(method)
        if method == "DOM.getDocument":
            return {"result": {"root": root}}
        if method == failing_method:
            raise RuntimeError("fixture style read failed")
        if method == "CSS.enable":
            return {"result": {}}
        if method == "CSS.getComputedStyleForNode":
            return {
                "result": {
                    "computedStyle": [
                        {"name": "display", "value": "block"},
                        {"name": "visibility", "value": "visible"},
                        {"name": "opacity", "value": "1"},
                    ]
                }
            }
        if method == "DOM.getBoxModel":
            return {"result": {"model": {"content": [0, 0, 50, 0, 50, 20, 0, 20]}}}
        if method in {"CSS.disable", "Page.getNavigationHistory"}:
            return {"result": {}}
        raise AssertionError(method)

    snapshot = await pre_submit_snapshot(execute_command)
    block = classify_pydoll_page_block(snapshot)

    assert snapshot.marker_visibility == "unresolved"
    assert block is not None and (block.kind, block.trigger) == (
        "protection",
        "marker_code_8003",
    )
    assert commands.count("CSS.enable") == 1
    assert commands.count("CSS.disable") == 1
    assert not any(method.startswith("Runtime.") for method in commands)


@pytest.mark.asyncio
async def test_split_marker_keeps_visibility_unresolved_without_style_probe() -> None:
    commands: list[str] = []
    root = {
        "nodeType": 9,
        "nodeName": "#document",
        "children": [
            {
                "nodeType": 1,
                "nodeName": "BODY",
                "nodeId": 1,
                "children": [
                    {
                        "nodeType": 1,
                        "nodeName": "DIV",
                        "nodeId": 2,
                        "children": [{"nodeType": 3, "nodeValue": "CODE : -8003"}],
                    },
                    {"nodeType": 3, "nodeValue": "CODE"},
                    {"nodeType": 3, "nodeValue": ": -8003"},
                ],
            }
        ],
    }

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        method = str(command["method"])
        commands.append(method)
        if method == "DOM.getDocument":
            return {"result": {"root": root}}
        if method == "Page.getNavigationHistory":
            return {"result": {"currentIndex": -1, "entries": []}}
        raise AssertionError(method)

    snapshot = await pre_submit_snapshot(execute_command)
    block = classify_pydoll_page_block(snapshot)

    assert snapshot.marker_visibility == "unresolved"
    assert block is not None and (block.kind, block.trigger) == (
        "protection",
        "marker_code_8003",
    )
    assert commands == ["DOM.getDocument", "Page.getNavigationHistory"]


@pytest.mark.asyncio
async def test_marker_style_probe_timeout_attempts_css_cleanup() -> None:
    commands: list[str] = []
    root = {
        "nodeType": 9,
        "nodeName": "#document",
        "children": [
            {
                "nodeType": 1,
                "nodeName": "BODY",
                "nodeId": 1,
                "children": [{"nodeType": 3, "nodeValue": "CODE : -8003"}],
            }
        ],
    }

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        method = str(command["method"])
        commands.append(method)
        if method == "DOM.getDocument":
            return {"result": {"root": root}}
        if method == "CSS.enable":
            await asyncio.sleep(3600)
        if method in {"CSS.disable", "Page.getNavigationHistory"}:
            return {"result": {}}
        raise AssertionError(method)

    snapshot = await asyncio.wait_for(pre_submit_snapshot(execute_command), timeout=2)
    block = classify_pydoll_page_block(snapshot)

    assert snapshot.marker_visibility == "unresolved"
    assert block is not None and (block.kind, block.trigger) == (
        "protection",
        "marker_code_8003",
    )
    assert commands == [
        "DOM.getDocument",
        "CSS.enable",
        "CSS.disable",
        "Page.getNavigationHistory",
    ]


@pytest.mark.asyncio
async def test_real_chrome_distinguishes_css_hidden_marker_without_changing_verdict() -> None:
    pytest.importorskip("pydoll.browser")
    from pydoll.browser import Chrome
    from pydoll.browser.options import ChromiumOptions

    binary = os.environ.get("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH") or shutil.which(
        "google-chrome"
    )
    if binary is None:
        mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if not mac_chrome.is_file():
            pytest.skip("Chrome binary is unavailable")
        binary = str(mac_chrome)
    options = ChromiumOptions()
    options.binary_location = binary
    options.headless = True
    options.add_argument("--disable-background-networking")
    async with Chrome(options=options) as browser:
        tab = await browser.start()
        scenarios = (
            ("<style>#notice{display:none}</style>", "", "css_hidden"),
            ("<style>#outer{opacity:0}</style>", '<div id="outer">', "css_hidden"),
            (
                "<style>#outer{visibility:hidden}#notice{visibility:visible}</style>",
                '<div id="outer">',
                "visible",
            ),
            ("", "", "visible"),
        )
        for style, prefix, expected in scenarios:
            suffix = "</div>" if prefix else ""
            page = (
                f"<!doctype html><title>fixture</title>{style}{prefix}"
                f'<div id="notice">CODE : -8003</div>{suffix}'
            )
            await tab.go_to("data:text/html;charset=utf-8," + quote(page), timeout=20)
            snapshot = await pre_submit_snapshot(tab._execute_command)
            block = classify_pydoll_page_block(snapshot)

            assert snapshot.marker_visibility == expected
            assert block is not None and (block.kind, block.trigger) == (
                "protection",
                "marker_code_8003",
            )


@pytest.mark.asyncio
async def test_pre_submit_snapshot_collects_visible_protection_surfaces() -> None:
    tree = _tree()
    html = tree["children"][0]
    body = html["children"][1]
    body["children"].extend(
        [
            {
                "nodeType": 1,
                "nodeName": "DIV",
                "attributes": ["class", "popup"],
                "children": [
                    {"nodeType": 3, "nodeValue": "CODE:-8003"},
                    {"nodeType": 3, "nodeValue": "허가되지 않은 요청입니다."},
                ],
            },
            {
                "nodeType": 1,
                "nodeName": "DIV",
                "attributes": ["class", "modal", "style", "display: none"],
                "children": [{"nodeType": 3, "nodeValue": "CODE:-2000"}],
            },
            {
                "nodeType": 1,
                "nodeName": "DIV",
                "attributes": ["role", "alert"],
                "children": [{"nodeType": 3, "nodeValue": "CODE:-8003"}],
            },
            {
                "nodeType": 1,
                "nodeName": "DIV",
                "attributes": ["class", "notice"],
                "children": [{"nodeType": 3, "nodeValue": "일반 공지"}],
            },
        ]
    )

    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        if command["method"] == "DOM.getDocument":
            return {"result": {"root": tree}}
        if command["method"] == "Page.getNavigationHistory":
            return {"result": {"currentIndex": 0, "entries": [{"url": "https://example.test/"}]}}
        raise AssertionError(command)

    snapshot = await pre_submit_snapshot(execute_command)

    assert snapshot.protection_texts == (
        "CODE:-8003허가되지 않은 요청입니다.",
        "CODE:-8003",
    )
