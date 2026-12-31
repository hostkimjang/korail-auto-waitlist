from __future__ import annotations

import pytest

from rail_waitlist.korail_sidecar.pydoll.dom_snapshot import pre_submit_snapshot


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
