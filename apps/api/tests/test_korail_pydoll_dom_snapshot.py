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
async def test_pre_submit_snapshot_rejects_invalid_document_root() -> None:
    async def execute_command(command: dict[str, object]) -> dict[str, object]:
        return {"result": {"root": "not-a-node"}}

    with pytest.raises(ValueError):
        await pre_submit_snapshot(execute_command)
