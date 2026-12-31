from __future__ import annotations

import asyncio
import base64
import json
import logging

import pytest

from rail_waitlist.korail_pydoll_browser import PydollPageSnapshot, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserProtectionDetected
from rail_waitlist.korail_sidecar.pydoll.page_safety import (
    assert_pydoll_response_allowed,
    classify_pydoll_page_block,
)
from rail_waitlist.korail_sidecar.pydoll.search_response_protection import (
    SEARCH_RESPONSE_MACRO_PROTECTION,
    PydollSearchResponseProtectionObserver,
)

SEARCH_URL = "https://www.korail.com/ticket/search/general"
BUSINESS_URL = "https://www.korail.com/classes/com.korail.mobile.seatMovie.ScheduleView"
WEB_S_URL = "https://www.korail.com/web_s/fixture"
MACRO_JSON = json.dumps({"errCode": "macro_err1", "errMsg": "fixture"})
NORMAL_JSON = json.dumps({"strResult": "SUCC", "trn_infos": {"trn_info": []}})
# Ordinary static configuration mentions NetFunnel and even the macro marker in free
# text. Only an exact top-level errCode may be treated as protection evidence.
NETFUNNEL_CONFIG_JSON = json.dumps(
    {
        "netfunnel": {"service_id": "service_1", "action_id": "act_1"},
        "message": "NetFunnel guard; legacy key macro_err1 kept for compatibility",
        "errCode": None,
        "nested": {"errCode": "macro_err1"},
    }
)


def response_event(
    request_id: str = "req-1",
    *,
    status: object = 200,
    resource_type: str = "XHR",
    url: str = BUSINESS_URL,
    headers: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "params": {
            "requestId": request_id,
            "type": resource_type,
            "response": {"status": status, "url": url, "headers": headers or {}},
        }
    }


def body_reply(body: str, *, encoded: bool = False) -> dict[str, object]:
    raw = base64.b64encode(body.encode("utf-8")).decode("ascii") if encoded else body
    return {"result": {"body": raw, "base64Encoded": encoded}}


class FakeCdp:
    def __init__(self, replies: dict[str, list[object]]) -> None:
        self.replies = replies
        self.calls: list[str] = []

    async def __call__(self, command: dict[str, object]) -> object:
        assert command["method"] == "Network.getResponseBody"
        params = command["params"]
        assert isinstance(params, dict)
        request_id = params["requestId"]
        assert isinstance(request_id, str)
        self.calls.append(request_id)
        queue = self.replies.get(request_id, [])
        reply = queue.pop(0) if len(queue) > 1 else (queue[0] if queue else None)
        if isinstance(reply, Exception):
            raise reply
        return reply


def armed_observer(*events: dict[str, object]) -> PydollSearchResponseProtectionObserver:
    observer = PydollSearchResponseProtectionObserver()
    observer.arm()
    for event in events:
        observer.observe(event)
    return observer


@pytest.mark.asyncio
@pytest.mark.parametrize("encoded", [False, True])
async def test_exact_macro_errcode_becomes_typed_protection_evidence(encoded: bool) -> None:
    observer = armed_observer(response_event())
    cdp = FakeCdp({"req-1": [body_reply(MACRO_JSON, encoded=encoded)]})

    evidence = await observer.drain(cdp)

    assert evidence == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    assert observer.pending_count == 0
    # The verdict is retained without more body reads.
    assert await observer.drain(cdp) == evidence
    assert cdp.calls == ["req-1"]


@pytest.mark.parametrize(
    ("headers", "body", "extra", "notice", "eligible"),
    [
        ({}, MACRO_JSON, (), "", True),
        ({"ReTrY-AfTeR": "90"}, MACRO_JSON, (), "", False),
        ({"X-RateLimit-Reset": "90"}, MACRO_JSON, (), "", False),
        ({"X-Retry-After-Ms": "90000"}, MACRO_JSON, (), "", False),
        ({}, '{"errCode":"macro_err1","retryAfter":120}', (), "", False),
        ({}, '{"errCode":"macro_err1","details":{"waitSeconds":45}}', (), "", False),
        ({}, '{"errCode":"macro_err1","errMsg":"2분 후 다시 이용해 주세요"}', (), "", False),
        ({}, '{"errCode":"macro_err1","errMsg":"Please wait 60 seconds."}', (), "", False),
        ({}, '{"errCode":"macro_err1","errMsg":"CAPTCHA"}', (), "", False),
        ({}, MACRO_JSON, (), "30초 뒤에 다시 시도하세요.", False),
        ({}, MACRO_JSON, ((429, "fetch"),), "", False),
        ({}, MACRO_JSON, ((403, "document"),), "", False),
        ({}, MACRO_JSON, (), "CAPTCHA", False),
        ({}, MACRO_JSON, (), "NetFunnel", False),
    ],
)
async def test_only_an_untimed_search_response_marks_an_app_timer(
    headers, body, extra, notice, eligible
):
    observer = armed_observer(response_event(headers=headers))
    cdp = FakeCdp({"req-1": [body_reply(body)]})
    responses = {}
    await observer.collect(cdp, responses)
    snapshot = PydollPageSnapshot(body_text=notice, rows=(), network_responses=(*responses, *extra))
    with pytest.raises(BrowserProtectionDetected) as caught:
        assert_pydoll_response_allowed(snapshot, "wait_result", event_logger=logging.getLogger())
    assert caught.value.app_timer_only is eligible
    assert all(key not in str(responses) for key in headers)


def test_other_browser_stages_never_offer_a_query_timer_reset() -> None:
    snapshot = PydollPageSnapshot(
        body_text="", rows=(), network_responses=((200, SEARCH_RESPONSE_MACRO_PROTECTION),)
    )
    with pytest.raises(BrowserProtectionDetected) as caught:
        assert_pydoll_response_allowed(snapshot, "login", event_logger=logging.getLogger())
    assert not caught.value.app_timer_only


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        NORMAL_JSON,
        NETFUNNEL_CONFIG_JSON,
        "<html><body>macro_err1 NetFunnel</body></html>",
        json.dumps(["macro_err1"]),
        json.dumps({"errCode": "MACRO_ERR1"}),
    ],
    ids=["normal", "netfunnel_config", "html", "json_array", "case_mismatch"],
)
async def test_non_exact_bodies_are_never_protection(body: str) -> None:
    observer = armed_observer(response_event())

    assert await observer.drain(FakeCdp({"req-1": [body_reply(body)]})) is None
    assert observer.pending_count == 0


@pytest.mark.parametrize(
    "event",
    [
        response_event(url="https://korail.com.example/web_s/fixture"),
        response_event(url="http://www.korail.com/web_s/fixture"),
        response_event(url="https://www.korail.com:8443/web_s/fixture"),
        response_event(url="https://user@www.korail.com/web_s/fixture"),
        response_event(resource_type="Document"),
        response_event(resource_type="Script"),
        response_event(status=302),
        response_event(status=True),
        response_event(headers={"Content-Length": str(1024 * 1024)}),
        {"params": {"type": "XHR", "response": {"status": 200, "url": BUSINESS_URL}}},
    ],
    ids=[
        "wrong_host",
        "http",
        "wrong_port",
        "userinfo",
        "document",
        "script",
        "redirect",
        "bool_status",
        "declared_oversize",
        "missing_request_id",
    ],
)
def test_only_bounded_official_business_responses_become_candidates(
    event: dict[str, object],
) -> None:
    assert armed_observer(event).pending_count == 0


@pytest.mark.asyncio
async def test_oversize_body_is_ignored_without_decoding() -> None:
    observer = armed_observer(response_event())
    oversize = MACRO_JSON + " " * (PydollSearchResponseProtectionObserver.MAX_BODY_BYTES * 2)

    assert await observer.drain(FakeCdp({"req-1": [body_reply(oversize)]})) is None
    assert observer.pending_count == 0


@pytest.mark.asyncio
async def test_unfinished_body_is_retried_on_later_snapshots_then_classified() -> None:
    observer = armed_observer(response_event())
    cdp = FakeCdp(
        {
            "req-1": [
                RuntimeError("No data found for resource with given identifier"),
                {"error": {"code": -32000}},
                body_reply(MACRO_JSON),
            ]
        }
    )

    assert await observer.drain(cdp) is None
    assert await observer.drain(cdp) is None
    assert observer.pending_count == 1
    assert await observer.drain(cdp) == (200, SEARCH_RESPONSE_MACRO_PROTECTION)


@pytest.mark.asyncio
async def test_unreadable_body_is_dropped_after_a_bounded_number_of_reads() -> None:
    observer = armed_observer(response_event())
    cdp = FakeCdp({"req-1": [RuntimeError("unreadable")]})

    for _ in range(PydollSearchResponseProtectionObserver.MAX_READ_ATTEMPTS):
        assert await observer.drain(cdp) is None

    assert observer.pending_count == 0
    assert len(cdp.calls) == PydollSearchResponseProtectionObserver.MAX_READ_ATTEMPTS
    assert await observer.drain(cdp) is None
    assert len(cdp.calls) == PydollSearchResponseProtectionObserver.MAX_READ_ATTEMPTS


def test_candidates_are_capped_per_search_and_ignored_until_armed() -> None:
    observer = PydollSearchResponseProtectionObserver()
    observer.observe(response_event("before-arm"))
    assert observer.pending_count == 0

    observer.arm()
    for index in range(PydollSearchResponseProtectionObserver.MAX_CANDIDATES_PER_SEARCH + 5):
        observer.observe(response_event(f"req-{index}"))

    assert (
        observer.pending_count == PydollSearchResponseProtectionObserver.MAX_CANDIDATES_PER_SEARCH
    )
    assert observer.diagnostic.saturated is True
    assert observer.diagnostic.web_s_observed == 0


async def _drain_until_settled(
    observer: PydollSearchResponseProtectionObserver, cdp: FakeCdp
) -> tuple[int, str] | None:
    limit = PydollSearchResponseProtectionObserver.MAX_CANDIDATES_PER_SEARCH * (
        PydollSearchResponseProtectionObserver.MAX_READ_ATTEMPTS + 1
    )
    for _ in range(limit):
        evidence = await observer.drain(cdp)
        if evidence is not None or observer.pending_count == 0:
            return evidence
    raise AssertionError("observer did not settle")


@pytest.mark.asyncio
async def test_business_macro_after_more_than_sixteen_bootstrap_responses_is_detected() -> None:
    bootstrap = [f"bootstrap-{index}" for index in range(20)]
    events = [
        response_event(request_id, resource_type="Fetch" if index % 2 else "XHR")
        for index, request_id in enumerate(bootstrap)
    ]
    observer = armed_observer(*events, response_event("schedule"))
    replies: dict[str, list[object]] = {
        request_id: [body_reply(NETFUNNEL_CONFIG_JSON if index % 3 == 0 else NORMAL_JSON)]
        for index, request_id in enumerate(bootstrap)
    }
    replies["schedule"] = [body_reply(MACRO_JSON)]

    assert await _drain_until_settled(observer, FakeCdp(replies)) == (
        200,
        SEARCH_RESPONSE_MACRO_PROTECTION,
    )


@pytest.mark.asyncio
async def test_web_s_macro_behind_bootstrap_responses_is_read_on_first_snapshot() -> None:
    bootstrap = [f"bootstrap-{index}" for index in range(12)]
    observer = armed_observer(
        *(response_event(request_id) for request_id in bootstrap),
        response_event("web-s", url=WEB_S_URL),
    )
    replies = {request_id: [body_reply(NORMAL_JSON)] for request_id in bootstrap}
    replies["web-s"] = [body_reply(MACRO_JSON)]
    cdp = FakeCdp(replies)

    assert await observer.drain(cdp) == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    assert cdp.calls == ["web-s"]
    assert observer.pending_count == 0


@pytest.mark.asyncio
async def test_unfinished_web_s_reads_leave_budget_for_other_official_bodies() -> None:
    web_s_ids = [f"web-s-{index}" for index in range(4)]
    observer = armed_observer(
        *(response_event(request_id, url=WEB_S_URL) for request_id in web_s_ids),
        response_event("other"),
    )
    replies: dict[str, list[object]] = {
        request_id: [RuntimeError("not finished")] for request_id in web_s_ids
    }
    replies["other"] = [body_reply(MACRO_JSON)]
    cdp = FakeCdp(replies)

    assert await observer.drain(cdp) == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    assert cdp.calls == ["web-s-0", "web-s-1", "other"]


@pytest.mark.asyncio
async def test_unfinished_early_responses_do_not_starve_a_later_completed_verdict() -> None:
    stalled = [f"stalled-{index}" for index in range(8)]
    observer = armed_observer(*(response_event(rid) for rid in stalled), response_event("late"))
    replies: dict[str, list[object]] = {rid: [RuntimeError("not finished")] for rid in stalled}
    replies["late"] = [body_reply(MACRO_JSON)]
    cdp = FakeCdp(replies)

    evidence = None
    for _ in range(4):
        evidence = await observer.drain(cdp)
        if evidence is not None:
            break

    assert evidence == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    # The verdict arrives long before the stalled reads exhaust their attempt budget.
    assert cdp.calls.count("late") == 1


@pytest.mark.asyncio
async def test_drain_reads_a_bounded_number_of_bodies_per_snapshot() -> None:
    count = PydollSearchResponseProtectionObserver.MAX_READS_PER_DRAIN + 3
    observer = armed_observer(*(response_event(f"req-{index}") for index in range(count)))
    cdp = FakeCdp({f"req-{index}": [body_reply(NORMAL_JSON)] for index in range(count)})

    assert await observer.drain(cdp) is None

    assert len(cdp.calls) == PydollSearchResponseProtectionObserver.MAX_READS_PER_DRAIN
    assert observer.pending_count == 3


@pytest.mark.asyncio
async def test_stalled_body_read_is_bounded_and_requeued(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(PydollSearchResponseProtectionObserver, "BODY_READ_TIMEOUT_SECONDS", 0.01)
    observer = armed_observer(response_event("stalled"), response_event("late"))
    calls: list[str] = []

    async def cdp(command: dict[str, object]) -> object:
        params = command["params"]
        assert isinstance(params, dict)
        calls.append(str(params["requestId"]))
        if params["requestId"] == "stalled":
            await asyncio.Event().wait()
        return body_reply(MACRO_JSON)

    evidence = await asyncio.wait_for(observer.drain(cdp), timeout=1)

    assert evidence == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    assert calls == ["stalled", "late"]


@pytest.mark.asyncio
async def test_new_search_during_body_read_discards_the_stale_verdict() -> None:
    observer = armed_observer(response_event(url=WEB_S_URL))
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_cdp(command: dict[str, object]) -> object:
        started.set()
        await release.wait()
        return body_reply(MACRO_JSON)

    read = asyncio.create_task(observer.drain(slow_cdp))
    await started.wait()
    observer.arm()
    release.set()

    assert await read is None
    assert observer.pending_count == 0
    assert await observer.drain(slow_cdp) is None
    assert observer.diagnostic.observed == 0
    assert observer.diagnostic.web_s_observed == 0
    assert observer.diagnostic.macro_protection is False


@pytest.mark.asyncio
async def test_diagnostic_keeps_late_macro_priority_after_other_completed_json() -> None:
    observer = armed_observer(response_event("first", url=WEB_S_URL))
    cdp = FakeCdp({"first": [body_reply(NORMAL_JSON)], "second": [body_reply(MACRO_JSON)]})

    assert await observer.drain(cdp) is None
    assert observer.diagnostic.web_s_observed == 1
    assert observer.diagnostic.web_s_completed_json == 1
    assert observer.diagnostic.macro_protection is False

    observer.observe(response_event("second", url=WEB_S_URL))
    assert await observer.drain(cdp) == (200, SEARCH_RESPONSE_MACRO_PROTECTION)
    assert observer.diagnostic.web_s_observed == 2
    assert observer.diagnostic.web_s_completed_json == 2
    assert observer.diagnostic.macro_protection is True


@pytest.mark.asyncio
async def test_diagnostic_distinguishes_pending_and_unreadable_then_rearms() -> None:
    observer = armed_observer(response_event("stalled", url=WEB_S_URL))
    stalled = FakeCdp({"stalled": [RuntimeError("body not ready")]})

    assert await observer.drain(stalled) is None
    assert observer.diagnostic.web_s_pending == 1
    assert observer.diagnostic.web_s_unreadable == 0
    for _ in range(observer.MAX_READ_ATTEMPTS - 1):
        assert await observer.drain(stalled) is None
    assert observer.diagnostic.web_s_pending == 0
    assert observer.diagnostic.web_s_unreadable == 1

    observer.arm()
    observer.observe(response_event("invalid", url=WEB_S_URL))
    assert await observer.drain(FakeCdp({"invalid": [body_reply("not json")]})) is None
    assert observer.diagnostic.web_s_observed == 1
    assert observer.diagnostic.web_s_unreadable == 1
    assert observer.diagnostic.web_s_completed_json == 0


class FakeSearchTab:
    network_events_enabled = True

    def __init__(self, replies: dict[str, list[object]]) -> None:
        self.cdp = FakeCdp(replies)
        self.dom_calls: list[str] = []
        self.execute_script_calls = 0

    async def _execute_command(self, command: dict[str, object]) -> object:
        method = str(command["method"])
        if method == "DOM.getDocument":
            self.dom_calls.append(method)
            return {
                "result": {
                    "root": {
                        "nodeType": 9,
                        "nodeName": "#document",
                        "children": [
                            {
                                "nodeType": 1,
                                "nodeName": "BODY",
                                "children": [
                                    {"nodeType": 3, "nodeValue": "해당 스케줄 운행 열차 없음"}
                                ],
                            }
                        ],
                    }
                }
            }
        if method == "Page.getNavigationHistory":
            self.dom_calls.append(method)
            return {
                "result": {
                    "currentIndex": 0,
                    "entries": [{"url": SEARCH_URL}],
                }
            }
        return await self.cdp(command)

    async def execute_script(self, script: str, *, return_by_value: bool) -> object:
        self.execute_script_calls += 1
        return {
            "result": {
                "result": {
                    "value": {
                        "body": "해당 스케줄 운행 열차 없음",
                        "url": SEARCH_URL,
                        "title": "",
                        "reservationRows": [],
                        "protectionTexts": [],
                        "rows": [],
                    }
                }
            }
        }


def search_session(replies: dict[str, list[object]]) -> tuple[_PydollSession, FakeSearchTab]:
    session = _PydollSession(SEARCH_URL, 5_000, True)
    tab = FakeSearchTab(replies)
    session._tab = tab
    return session, tab


@pytest.mark.asyncio
async def test_empty_schedule_with_macro_json_stops_wait_immediately_as_protection(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab = search_session({"req-1": [body_reply(MACRO_JSON)]})
    session._mark_search_submitted()
    session._on_response_received(response_event())

    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        snapshot = await asyncio.wait_for(session.wait_for_result(), timeout=1)

    assert snapshot.rows == ()
    assert snapshot.network_responses == ((200, SEARCH_RESPONSE_MACRO_PROTECTION),)
    # The poll read the DOM only: no script evaluation, and the network
    # evidence was still drained before the DOM read.
    assert tab.execute_script_calls == 0
    assert tab.dom_calls == ["DOM.getDocument", "Page.getNavigationHistory"]
    diagnostics = [
        record.getMessage()
        for record in caplog.records
        if "event=search_response_diagnostic" in record.getMessage()
    ]
    assert len(diagnostics) == 1
    assert "result=returned rows=0 observed=1 completed_json=1" in diagnostics[0]
    assert "macro_protection=True" in diagnostics[0]
    assert "saturated=False" in diagnostics[0]
    assert "req-1" not in diagnostics[0]
    with pytest.raises(BrowserProtectionDetected) as raised:
        assert_pydoll_response_allowed(
            snapshot, "wait_result", event_logger=logging.getLogger("fixture")
        )
    assert raised.value.trigger == "marker_macro_err1"
    assert raised.value.stage == "wait_result"


@pytest.mark.asyncio
async def test_wait_result_failure_emits_one_closed_diagnostic(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, _ = search_session({})

    async def fail_wait(*, entry_path: str) -> PydollPageSnapshot:
        raise RuntimeError("sensitive fixture text")

    session._search_driver.wait_for_result = fail_wait
    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        with pytest.raises(RuntimeError, match="sensitive fixture text"):
            await session.wait_for_result()

    diagnostics = [
        record.getMessage()
        for record in caplog.records
        if "event=search_response_diagnostic" in record.getMessage()
    ]
    assert len(diagnostics) == 1
    assert "result=not_returned rows=-1 observed=0" in diagnostics[0]
    assert "sensitive fixture text" not in diagnostics[0]


@pytest.mark.asyncio
async def test_wait_result_logs_stale_generation_without_new_search_counts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, _ = search_session({})
    session._mark_search_submitted()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_wait(*, entry_path: str) -> PydollPageSnapshot:
        entered.set()
        await release.wait()
        return PydollPageSnapshot("old result", ())

    session._search_driver.wait_for_result = delayed_wait
    with caplog.at_level(logging.INFO, logger="rail_waitlist.korail_pydoll_browser"):
        waiting = asyncio.create_task(session.wait_for_result())
        await entered.wait()
        session._mark_search_submitted()
        session._on_response_received(response_event("new-window", url=WEB_S_URL))
        release.set()
        assert (await waiting).body_text == "old result"

    diagnostics = [
        record.getMessage()
        for record in caplog.records
        if "event=search_response_diagnostic" in record.getMessage()
    ]
    assert len(diagnostics) == 1
    assert diagnostics[0].endswith("result=stale_generation")
    assert "new-window" not in diagnostics[0]
    assert "observed=" not in diagnostics[0]


@pytest.mark.asyncio
async def test_normal_json_keeps_header_evidence_and_adds_no_protection() -> None:
    session, tab = search_session({"req-1": [body_reply(NETFUNNEL_CONFIG_JSON)]})
    session._mark_search_submitted()
    session._on_response_received(response_event())
    session._on_response_received(
        {"params": {"type": "Fetch", "response": {"status": 429, "url": BUSINESS_URL}}}
    )

    snapshot = await session._snapshot()

    assert snapshot.network_responses == ((429, "fetch"),)
    assert tab.cdp.calls == ["req-1"]


@pytest.mark.asyncio
async def test_reset_search_state_and_unsubmitted_pages_never_read_bodies() -> None:
    session, tab = search_session({"req-1": [body_reply(MACRO_JSON)]})
    session._on_response_received(response_event())
    await session._snapshot()

    session._mark_search_submitted()
    session._on_response_received(response_event())
    session.reset_search_state()
    snapshot = await session._snapshot()

    assert snapshot.network_responses == ()
    assert tab.cdp.calls == []


def test_page_safety_classifies_only_the_code_owned_marker() -> None:
    blocked = classify_pydoll_page_block(
        PydollPageSnapshot(
            body_text="해당 스케줄 운행 열차 없음",
            rows=(),
            network_responses=((200, SEARCH_RESPONSE_MACRO_PROTECTION),),
        )
    )
    assert blocked is not None
    assert blocked.kind == "protection"
    assert blocked.trigger == "marker_macro_err1"
    assert (
        classify_pydoll_page_block(
            PydollPageSnapshot(
                body_text="해당 스케줄 운행 열차 없음",
                rows=(),
                network_responses=((200, "business_xhr"),),
            )
        )
        is None
    )
