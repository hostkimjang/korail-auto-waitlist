from __future__ import annotations

import base64
import json
import time
from typing import Any
from unittest.mock import AsyncMock

import pytest

import rail_waitlist.korail_sidecar.pydoll.login_check_capture as capture_module
from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.pydoll.dom_interaction import has_authenticated_header_dom
from rail_waitlist.korail_sidecar.pydoll.login_check_capture import (
    capture_login_check,
    login_check_outcome_label,
    observe_login_check,
    resolve_login_check_snapshot,
)

SEARCH_URL = "https://www.korail.com/ticket/search/general"
LOGIN_CHECK_URL = "https://www.korail.com/ebizweb/common/loginCheck?Device=BH&Version=999999999"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def wall(self) -> float:
        return 1_000.0

    async def sleep(self, delay: float) -> None:
        self.now += delay


@pytest.fixture(autouse=True)
def _stub_network_events(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        capture_module,
        "_events",
        lambda: ("request", "response", "finish", "fail"),
    )


class Tab:
    """Minimal CDP tab double: callbacks plus scripted command responses."""

    def __init__(
        self,
        *,
        body: dict[str, Any] | None = None,
        dom_root: dict[str, Any] | None = None,
        network_events_enabled: bool = False,
    ) -> None:
        self.network_events_enabled = network_events_enabled
        self.callbacks: dict[str, Any] = {}
        self._callback_events: dict[int, str] = {}
        self._next_callback_id = 1
        self.commands: list[dict[str, Any]] = []
        self.enable_calls = 0
        self.disable_calls = 0
        self._body = body
        self._dom_root = dom_root

    async def enable_network_events(self) -> None:
        self.network_events_enabled = True
        self.enable_calls += 1

    async def disable_network_events(self) -> None:
        self.network_events_enabled = False
        self.disable_calls += 1

    async def on(self, event: object, callback: Any) -> int:
        callback_id = self._next_callback_id
        self._next_callback_id += 1
        self.callbacks[str(event)] = callback
        self._callback_events[callback_id] = str(event)
        return callback_id

    async def remove_callback(self, callback_id: int) -> None:
        event = self._callback_events.pop(callback_id, None)
        if event is not None:
            self.callbacks.pop(event, None)

    async def _execute_command(self, command: dict[str, Any]) -> dict[str, Any]:
        self.commands.append(command)
        method = command.get("method")
        if method == "Network.getResponseBody":
            if self._body is None:
                raise AssertionError("unexpected Network.getResponseBody call")
            return self._body
        if method == "DOM.getDocument":
            return {"result": {"root": self._dom_root}}
        raise AssertionError(f"unexpected command: {method}")

    def emit(self, event: str, params: dict[str, Any]) -> None:
        self.callbacks[event]({"params": params})


def request_params(
    *,
    request_id: str = "loginCheck-1",
    url: str = LOGIN_CHECK_URL,
    method: str = "GET",
    type_: str = "XHR",
    timestamp: float = 1.0,
    wall: float | None = None,
    redirect: Any = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "requestId": request_id,
        "timestamp": timestamp,
        # Default to the real wall clock so the event is never stale relative
        # to an observer armed with the real clock; the fake-clock capture
        # tests pass an explicit wall time.
        "wallTime": time.time() if wall is None else wall,
        "type": type_,
        "request": {"url": url, "method": method},
    }
    if redirect is not None:
        params["redirectResponse"] = redirect
    return params


def response_params(
    *,
    request_id: str = "loginCheck-1",
    status: int = 200,
    mime: str = "application/json; charset=utf-8",
    url: str = LOGIN_CHECK_URL,
    type_: str = "XHR",
    timestamp: float = 2.0,
    extra_flags: dict[str, bool] | None = None,
) -> dict[str, Any]:
    response: dict[str, Any] = {
        "status": status,
        "mimeType": mime,
        "url": url,
        **(extra_flags or {}),
    }
    return {
        "requestId": request_id,
        "timestamp": timestamp,
        "type": type_,
        "response": response,
    }


def finished_params(
    *, request_id: str = "loginCheck-1", timestamp: float = 3.0, size: int = 128
) -> dict[str, Any]:
    return {"requestId": request_id, "timestamp": timestamp, "encodedDataLength": size}


def failed_params(*, request_id: str = "loginCheck-1", timestamp: float = 3.0) -> dict[str, Any]:
    return {"requestId": request_id, "timestamp": timestamp, "errorText": "net::ERR_ABORTED"}


def json_body(payload: Any, *, encoded: bool = False) -> dict[str, Any]:
    text = json.dumps(payload)
    if encoded:
        return {
            "result": {
                "body": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                "base64Encoded": True,
            }
        }
    return {"result": {"body": text, "base64Encoded": False}}


class NavigateFake:
    """Navigation double that drives the tab's Network callbacks synchronously."""

    def __init__(
        self,
        tab: Tab,
        *,
        emit_cycle: bool = True,
        status: int = 200,
        mime: str = "application/json; charset=utf-8",
        flags: dict[str, bool] | None = None,
        second_request: bool = False,
        loading_failed: bool = False,
        finish_size: int = 128,
        raises: bool = False,
        trailing_requests: bool = False,
        raise_after_cycle: bool = False,
    ) -> None:
        self._tab = tab
        self.calls: list[tuple[str, int]] = []
        self._emit_cycle = emit_cycle
        self._status = status
        self._mime = mime
        self._flags = flags
        self._second_request = second_request
        self._loading_failed = loading_failed
        self._finish_size = finish_size
        self._raises = raises
        self._trailing_requests = trailing_requests
        self._raise_after_cycle = raise_after_cycle

    def _emit_trailing_requests(self, suffix: str) -> None:
        # Requests a real navigation emits around the loginCheck XHR. None of
        # these is a second loginCheck: wrong type, wrong URL, wrong method,
        # or wrong host. The capture must ignore all of them.
        self._tab.emit(
            "request",
            request_params(
                request_id=f"image-{suffix}",
                url="https://www.korail.com/images/banner.png",
                type_="Image",
                timestamp=1.2,
            ),
        )
        self._tab.emit(
            "request",
            request_params(
                request_id=f"script-{suffix}",
                url="https://www.korail.com/js/common.js",
                type_="Script",
                timestamp=1.3,
            ),
        )
        self._tab.emit(
            "request",
            request_params(
                request_id=f"other-xhr-{suffix}",
                url="https://www.korail.com/ebizweb/common/otherCheck",
                type_="XHR",
                timestamp=1.4,
            ),
        )
        self._tab.emit(
            "request",
            request_params(request_id=f"login-post-{suffix}", method="POST", timestamp=1.5),
        )
        self._tab.emit(
            "request",
            request_params(
                request_id=f"login-other-host-{suffix}",
                url="https://example.com/ebizweb/common/loginCheck",
                timestamp=1.6,
            ),
        )

    async def __call__(self, url: str, timeout: int) -> None:
        self.calls.append((url, timeout))
        if self._raises:
            raise RuntimeError("navigation failed")
        if not self._emit_cycle:
            return
        self._tab.emit("request", request_params())
        if self._trailing_requests:
            self._emit_trailing_requests("a")
        if self._second_request:
            self._tab.emit("request", request_params(request_id="other-2", timestamp=1.1))
        if self._loading_failed:
            self._tab.emit("fail", failed_params())
            return
        self._tab.emit(
            "response",
            response_params(status=self._status, mime=self._mime, extra_flags=self._flags),
        )
        self._tab.emit("finish", finished_params(size=self._finish_size))
        if self._trailing_requests:
            self._emit_trailing_requests("b")
        if self._raise_after_cycle:
            raise RuntimeError("navigation failed after the capture cycle")


def make_navigate(tab: Tab, **kwargs: Any) -> NavigateFake:
    return NavigateFake(tab, **kwargs)


async def _capture(
    tab: Tab,
    navigate: Any,
    *,
    timeout_seconds: float = 2.0,
    clock: Clock | None = None,
) -> Any:
    clock = clock or Clock()
    return await capture_login_check(
        tab=tab,
        navigate=navigate,
        navigation_url=SEARCH_URL,
        timeout_seconds=timeout_seconds,
        monotonic=clock,
        wall_time=clock.wall,
        sleep=clock.sleep,
    )


async def test_capture_authenticated_via_navigation_and_network() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC", "h_msg_cd": None}))
    navigate = make_navigate(tab)
    snapshot = await _capture(tab, navigate)
    assert resolve_login_check_snapshot(snapshot) is True
    assert login_check_outcome_label(snapshot) == "authenticated"
    assert navigate.calls == [(SEARCH_URL, 2)]
    assert tab.commands == [
        {"method": "Network.getResponseBody", "params": {"requestId": "loginCheck-1"}}
    ]
    assert tab.callbacks == {}
    assert tab.enable_calls == 1
    assert tab.disable_calls == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"strResult": "SUCC"},
        {"strResult": "SUCC", "h_msg_cd": ""},
        {"strResult": "SUCC", "h_msg_cd": None},
    ],
)
async def test_capture_authenticated_payload_variants(payload: dict[str, Any]) -> None:
    tab = Tab(body=json_body(payload, encoded=True))
    snapshot = await _capture(tab, make_navigate(tab, mime="text/html"))
    assert resolve_login_check_snapshot(snapshot) is True


@pytest.mark.parametrize(
    "payload",
    [
        {"strResult": "FAIL", "h_msg_cd": None},
        {"strResult": "SUCC", "h_msg_cd": "P100"},
    ],
)
async def test_capture_logged_out_payload_variants(payload: dict[str, Any]) -> None:
    tab = Tab(body=json_body(payload))
    snapshot = await _capture(tab, make_navigate(tab))
    assert resolve_login_check_snapshot(snapshot) is False
    assert login_check_outcome_label(snapshot) == "logged_out"


async def test_capture_429_is_rate_limited_and_body_not_read() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, status=429))
    assert snapshot.failure == "rate_limited"
    assert login_check_outcome_label(snapshot) == "rate_limited"
    with pytest.raises(BrowserRateLimited):
        resolve_login_check_snapshot(snapshot)
    assert tab.commands == []


async def test_capture_403_is_protection_and_body_not_read() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, status=403))
    assert snapshot.failure == "protection"
    assert login_check_outcome_label(snapshot) == "protected"
    with pytest.raises(BrowserProtectionDetected) as excinfo:
        resolve_login_check_snapshot(snapshot)
    assert excinfo.value.stage == "session_keepalive"
    assert tab.commands == []


async def test_capture_other_http_error_is_unavailable() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, status=500))
    assert snapshot.failure == "http_error"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)
    assert tab.commands == []


@pytest.mark.parametrize(
    "flag",
    ["fromDiskCache", "fromServiceWorker", "fromPrefetchCache"],
)
async def test_capture_cached_response_is_not_evidence(flag: str) -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, flags={flag: True}))
    assert snapshot.failure == "invalid_response"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)
    assert tab.commands == []


async def test_capture_invalid_mime_is_unavailable() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, mime="text/plain"))
    assert snapshot.failure == "invalid_response"
    assert tab.commands == []


async def test_capture_non_json_body_is_unavailable() -> None:
    tab = Tab(body={"result": {"body": "<html>not json</html>", "base64Encoded": False}})
    snapshot = await _capture(tab, make_navigate(tab))
    assert snapshot.failure == "invalid_response"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)


async def test_capture_shape_failure_still_projects_err_code() -> None:
    tab = Tab(body=json_body({"strResult": 7, "errCode": "LOGIN_ERR_42"}))
    snapshot = await _capture(tab, make_navigate(tab))
    assert snapshot.failure == "invalid_response"
    assert snapshot.err_code_present is True
    assert snapshot.err_code == "LOGIN_ERR_42"
    assert login_check_outcome_label(snapshot) == "source_unavailable"


async def test_capture_missing_request_times_out_fail_closed() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    navigate = make_navigate(tab, emit_cycle=False)
    snapshot = await _capture(tab, navigate, timeout_seconds=1.0)
    assert snapshot.failure == "timeout"
    assert navigate.calls == [(SEARCH_URL, 1)]
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)
    assert tab.commands == []


async def test_capture_second_distinct_request_is_ambiguous() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, second_request=True))
    assert snapshot.failure == "ambiguous"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)


async def test_capture_unrelated_requests_after_login_check_stay_successful() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC", "h_msg_cd": None}))
    snapshot = await _capture(tab, make_navigate(tab, trailing_requests=True))
    assert snapshot.state == "authenticated"
    assert resolve_login_check_snapshot(snapshot) is True
    assert login_check_outcome_label(snapshot) == "authenticated"
    assert tab.commands == [
        {"method": "Network.getResponseBody", "params": {"requestId": "loginCheck-1"}}
    ]


async def test_capture_second_login_check_is_ambiguous_despite_unrelated_requests() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, trailing_requests=True, second_request=True))
    assert snapshot.failure == "ambiguous"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)


async def test_capture_navigation_exception_after_authenticated_cycle_keeps_verdict() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC", "h_msg_cd": None}))
    snapshot = await _capture(tab, make_navigate(tab, raise_after_cycle=True))
    assert snapshot.state == "authenticated"
    assert resolve_login_check_snapshot(snapshot) is True


async def test_capture_navigation_exception_after_rate_limited_cycle_keeps_verdict() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, status=429, raise_after_cycle=True))
    assert snapshot.failure == "rate_limited"
    with pytest.raises(BrowserRateLimited):
        resolve_login_check_snapshot(snapshot)
    assert tab.commands == []


async def test_capture_loading_failed_is_network_error() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, loading_failed=True))
    assert snapshot.failure == "network_error"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)


async def test_capture_oversized_body_is_rejected_before_read() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, finish_size=65_537))
    assert snapshot.failure == "body_too_large"
    assert tab.commands == []


async def test_capture_navigation_failure_is_unavailable() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    snapshot = await _capture(tab, make_navigate(tab, raises=True))
    assert snapshot.failure == "invalid_navigation"
    with pytest.raises(BrowserSourceUnavailable):
        resolve_login_check_snapshot(snapshot)


async def test_observer_duplicate_response_fails_closed() -> None:
    clock = Clock()
    tab = Tab()
    async with observe_login_check(tab, 2.0, monotonic=clock, wall_time=clock.wall) as owner:
        tab.emit("request", request_params())
        tab.emit("response", response_params())
        tab.emit("response", response_params(timestamp=2.1))
        assert owner.snapshot().failure == "invalid_response"


def _element(
    name: str, *, attrs: list[str], children: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    node: dict[str, Any] = {"nodeType": 1, "nodeName": name, "attributes": attrs}
    if children is not None:
        node["children"] = children
    return node


def _text(value: str) -> dict[str, Any]:
    return {"nodeType": 3, "nodeName": "#text", "nodeValue": value}


def _document(*children: dict[str, Any]) -> dict[str, Any]:
    body = _element("BODY", attrs=[], children=list(children))
    return _element("HTML", attrs=[], children=[body])


async def test_header_dom_visible_anchor_logout() -> None:
    tab = Tab(
        dom_root=_document(
            _element("A", attrs=["class", "btnGoLogout"], children=[_text("로그아웃")])
        )
    )
    assert await has_authenticated_header_dom(tab) is True
    assert [command["method"] for command in tab.commands] == ["DOM.getDocument"]


async def test_header_dom_visible_button_logout_nested_text() -> None:
    tab = Tab(
        dom_root=_document(
            _element(
                "BUTTON",
                attrs=["class", "logoutBtn primary"],
                children=[_element("SPAN", attrs=[], children=[_text(" 로그아웃 ")])],
            )
        )
    )
    assert await has_authenticated_header_dom(tab) is True


@pytest.mark.parametrize(
    "root",
    [
        _document(_element("A", attrs=["class", "btnGoLogout"], children=[_text("로그인")])),
        _document(_element("A", attrs=["class", "other"], children=[_text("로그아웃")])),
        _document(
            _element(
                "DIV",
                attrs=["style", "display:none"],
                children=[
                    _element("A", attrs=["class", "btnGoLogout"], children=[_text("로그아웃")])
                ],
            )
        ),
        _document(
            _element(
                "A",
                attrs=["class", "btnGoLogout", "hidden", ""],
                children=[_text("로그아웃")],
            )
        ),
    ],
)
async def test_header_dom_negative_cases(root: dict[str, Any]) -> None:
    assert await has_authenticated_header_dom(Tab(dom_root=root)) is False


async def test_header_dom_unreadable_document_is_no_evidence() -> None:
    tab = Tab(dom_root=None)
    assert await has_authenticated_header_dom(tab) is False


def _session_with_capture(tab: Tab, *, provider: bool = True) -> tuple[_PydollSession, AsyncMock]:
    session = _PydollSession(SEARCH_URL, 1_000, True)
    driver = session._login_driver
    execute_script = AsyncMock(
        side_effect=AssertionError("Runtime.evaluate must not be used by the prewarm probe")
    )
    driver._execute_script = execute_script  # type: ignore[assignment]
    driver._login_check_tab_provider = (lambda: tab) if provider else None
    return session, execute_script


async def test_session_probe_authenticated_via_capture_without_runtime_evaluate() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC", "h_msg_cd": None}))
    session, execute_script = _session_with_capture(tab)
    session._login_driver._go_to = make_navigate(tab)
    assert await session.probe_authenticated_session() is True
    execute_script.assert_not_called()


async def test_session_probe_429_via_capture_without_runtime_evaluate() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    session, execute_script = _session_with_capture(tab)
    session._login_driver._go_to = make_navigate(tab, status=429)
    with pytest.raises(BrowserRateLimited):
        await session.probe_authenticated_session()
    execute_script.assert_not_called()


async def test_session_probe_missing_capture_fails_closed() -> None:
    tab = Tab(body=json_body({"strResult": "SUCC"}))
    session, execute_script = _session_with_capture(tab)
    session._login_driver._go_to = make_navigate(tab, emit_cycle=False)
    with pytest.raises(BrowserSourceUnavailable):
        await session.probe_authenticated_session()
    execute_script.assert_not_called()


async def test_session_probe_without_provider_fails_closed() -> None:
    session, execute_script = _session_with_capture(Tab(), provider=False)
    with pytest.raises(BrowserSourceUnavailable):
        await session.probe_authenticated_session()
    execute_script.assert_not_called()
