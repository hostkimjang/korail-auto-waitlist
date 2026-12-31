"""Local result-state contracts for observations that look successful in the DOM."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.playwright.client import PlaywrightKorailBrowserClient
from rail_waitlist.korail_sidecar.pydoll.page_contracts import PydollPageSnapshot, PydollTrainRow
from rail_waitlist.korail_sidecar.pydoll.page_safety import (
    assert_pydoll_response_allowed,
    classify_pydoll_page_block,
)
from rail_waitlist.korail_sidecar.pydoll.search_response_protection import (
    SEARCH_RESPONSE_MACRO_PROTECTION,
    PydollSearchResponseProtectionObserver,
)

ROW = PydollTrainRow("KTX", "53", "서울 → 부산(16:33 ~ 19:05)", ())


@pytest.mark.asyncio
async def test_transient_empty_list_waits_for_a_completed_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession("https://www.korail.com/ticket/search/general", 5_000, True)
    loading = PydollPageSnapshot(
        body_text="열차 조회",
        rows=(),
        url="https://www.korail.com/ticket/search/list",
    )
    complete = PydollPageSnapshot(
        body_text="열차 목록",
        rows=(ROW,),
        url="https://www.korail.com/ticket/search/list",
    )
    snapshots = AsyncMock(side_effect=[loading, complete])
    monkeypatch.setattr(session, "_snapshot", snapshots)
    session._search_driver._execute_command = None
    sleep = AsyncMock()
    session._search_driver._sleep = sleep

    result = await session.wait_for_result()

    assert result == complete
    assert snapshots.await_count == 2
    sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_http_200_business_protection_blocks_even_with_a_visible_row() -> None:
    observer = PydollSearchResponseProtectionObserver()
    observer.arm()
    observer.observe(
        {
            "params": {
                "type": "XHR",
                "requestId": "fixture-response",
                "response": {
                    "status": 200,
                    "url": "https://www.korail.com/web_s/fixture",
                    "headers": {},
                },
            }
        }
    )

    async def response_body(command: dict[str, object]) -> object:
        assert command == {
            "method": "Network.getResponseBody",
            "params": {"requestId": "fixture-response"},
        }
        return {
            "result": {
                "body": json.dumps({"errCode": "macro_err1"}),
                "base64Encoded": False,
            }
        }

    evidence = await observer.drain(response_body)
    assert evidence == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    snapshot = PydollPageSnapshot(
        body_text="열차 목록",
        rows=(ROW,),
        network_responses=(evidence,),
    )

    with pytest.raises(BrowserProtectionDetected) as raised:
        assert_pydoll_response_allowed(
            snapshot,
            "wait_result",
            event_logger=logging.getLogger("fixture"),
        )

    assert raised.value.trigger == "marker_macro_err1"
    assert raised.value.stage == "wait_result"


def test_code_2000_with_stale_row_blocks_result_use() -> None:
    snapshot = PydollPageSnapshot(
        body_text="안내 메시지\n허가되지 않은 요청입니다.\nCODE : -2000",
        rows=(ROW,),
        url="https://www.korail.com/ticket/search/list",
    )

    with pytest.raises(BrowserSourceUnavailable) as raised:
        assert_pydoll_response_allowed(
            snapshot,
            "wait_result",
            event_logger=logging.getLogger("fixture"),
        )

    assert raised.value.stage == "wait_result"


def test_benign_train_and_fare_numbers_2000_do_not_block() -> None:
    snapshot = PydollPageSnapshot(
        body_text="열차 2000\n운임 2,000원",
        rows=(ROW,),
        url="https://www.korail.com/ticket/search/list",
    )

    assert classify_pydoll_page_block(snapshot) is None


def _playwright_result_page(body_text: str) -> SimpleNamespace:
    body = SimpleNamespace(inner_text=AsyncMock(return_value=body_text))
    rows = SimpleNamespace(count=AsyncMock(return_value=1))

    def locator(selector: str) -> object:
        if selector == "body":
            return body
        if selector == "li.tckList:visible":
            return rows
        raise AssertionError(f"unexpected locator: {selector}")

    return SimpleNamespace(url="https://www.korail.com/ticket/search/list", locator=locator)


@pytest.mark.asyncio
async def test_playwright_code_2000_with_stale_row_is_unverified() -> None:
    page = _playwright_result_page("안내 메시지\nCODE : -2000")
    client = PlaywrightKorailBrowserClient()

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await client._assert_not_protected(page, [], "wait_result")

    assert raised.value.stage == "wait_result"


@pytest.mark.asyncio
async def test_playwright_benign_2000_with_row_remains_allowed() -> None:
    page = _playwright_result_page("열차 2000\n운임 2,000원")
    client = PlaywrightKorailBrowserClient()

    await client._assert_not_protected(page, [], "wait_result")
