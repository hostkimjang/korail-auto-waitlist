from __future__ import annotations

import base64
import json
from dataclasses import FrozenInstanceError, asdict, dataclass
from urllib.parse import urlencode

import pytest

from rail_waitlist.korail_sidecar.pydoll.login_submission import (
    LOGIN_ERR_CODE_UNRECOGNIZED,
    PydollLoginResponseUnavailable,
    PydollLoginSubmission,
    sanitized_login_err_code,
)


def test_login_err_code_keeps_only_closed_code_tokens() -> None:
    assert sanitized_login_err_code("macro_err1") == "macro_err1"
    for value in ("로그인 차단", "free text code", "x" * 33, "", None, 1):
        assert sanitized_login_err_code(value) == LOGIN_ERR_CODE_UNRECOGNIZED


@dataclass
class Clock:
    now: float = 100.0

    def __call__(self) -> float:
        return self.now


def request(
    request_id: str = "login-1",
    *,
    url: str = "https://www.korail.com/dynamic-login-endpoint",
    method: str = "POST",
    resource_type: str = "XHR",
    post_data: object = None,
    headers: object = None,
) -> dict[str, object]:
    request_data: dict[str, object] = {"url": url, "method": method}
    if post_data is not None:
        request_data["postData"] = post_data
    if headers is not None:
        request_data["headers"] = headers
    return {
        "params": {
            "requestId": request_id,
            "type": resource_type,
            "request": request_data,
        }
    }


def response(
    status: object = 200,
    *,
    request_id: str = "login-1",
    url: str = "https://www.korail.com/dynamic-login-endpoint",
    resource_type: str = "XHR",
) -> dict[str, object]:
    return {
        "params": {
            "requestId": request_id,
            "type": resource_type,
            "response": {"url": url, "status": status},
        }
    }


def terminal(
    request_id: str = "login-1",
    *,
    encoded_data_length: object = 512,
) -> dict[str, object]:
    return {"params": {"requestId": request_id, "encodedDataLength": encoded_data_length}}


LOGIN_PAYLOAD = {
    "UserId": "fixture-private-account",
    "selInputFlg": "2",
    "hidMemberFlg": "1",
    "txtDv": "2",
    "encUserId": "fixture-private-encrypted-account",
    "keyname": "fixture-private-key",
    "encUserPwd": "fixture-private-encrypted-password",
    "useKeySec": "N",
    "deviceId": "fixture-private-device",
}


@pytest.mark.parametrize("resource_type", ["XHR", "Fetch"])
def test_probe_is_blocked_until_unique_submission_body_finishes(resource_type: str) -> None:
    clock = Clock()
    owner = PydollLoginSubmission(10, monotonic=clock)
    owner.arm()
    assert owner.snapshot().state == "missing"
    assert owner.snapshot().safe_to_probe is False
    owner.on_request_will_be_sent(
        request(resource_type=resource_type, post_data=json.dumps(LOGIN_PAYLOAD))
    )
    clock.now += 2
    assert owner.snapshot().state == "posted"
    assert owner.snapshot().safe_to_probe is False
    owner.on_response_received(response(resource_type=resource_type))
    assert owner.snapshot().state == "in_flight"
    assert owner.snapshot().safe_to_probe is False
    owner.on_loading_finished(terminal())
    assert owner.snapshot().state == "completed"
    assert owner.snapshot().safe_to_probe is True
    owner.close()
    assert owner.snapshot().safe_to_probe is True


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 502, 599])
def test_http_failure_cannot_become_success_and_preserves_protection_status(status: int) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response(status))
    owner.on_loading_finished(terminal())
    snapshot = owner.snapshot()
    assert (snapshot.state, snapshot.status, snapshot.failure) == ("failed", status, "http_error")
    assert snapshot.safe_to_probe is False


def test_failure_exception_keeps_only_closed_submission_diagnostics() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    event = {
        "params": {
            "requestId": "login-1",
            "type": "XHR",
            "request": {
                "method": "POST",
                "url": "https://www.korail.com/fixture-sensitive-path?fixture-query",
                "postData": "fixture-password",
            },
        }
    }
    owner.on_request_will_be_sent(event)
    owner.on_response_received(response(500))
    error = PydollLoginResponseUnavailable(owner.snapshot())
    assert (error.submission_state, error.submission_failure, error.submission_status) == (
        "failed",
        "http_error",
        500,
    )
    assert error.stage == "login_response"
    assert error.retry_after_seconds == 300
    diagnostic = repr(vars(error)) + str(error)
    for private_value in ("fixture-sensitive-path", "fixture-query", "fixture-password", "login-1"):
        assert private_value not in diagnostic


def test_failure_exception_without_observation_preserves_legacy_constructor() -> None:
    error = PydollLoginResponseUnavailable()
    assert error.submission_state is None
    assert error.submission_status is None
    assert error.submission_failure is None
    assert error.stage == "login_response"
    assert error.failure_kind == "provider_submission_failed"
    assert error.retry_after_seconds == 300


@pytest.mark.parametrize("with_headers", [False, True])
def test_network_failure_is_closed_and_does_not_retain_browser_error(with_headers: bool) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    if with_headers:
        owner.on_response_received(response())
    owner.on_loading_failed({"params": {"requestId": "login-1", "errorText": "fixture-error"}})
    assert owner.snapshot().state == "failed"
    assert owner.snapshot().failure == "network_error"
    assert "fixture-error" not in repr(vars(owner))
    owner.on_loading_finished(terminal())
    assert owner.snapshot().safe_to_probe is False


@pytest.mark.parametrize("stage", ["missing", "posted", "in_flight"])
def test_deadline_and_late_completion_never_authorize_probe(stage: str) -> None:
    clock = Clock()
    owner = PydollLoginSubmission(1, monotonic=clock)
    owner.arm()
    if stage != "missing":
        owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    if stage == "in_flight":
        owner.on_response_received(response())
    clock.now += 1
    assert owner.snapshot().state == "failed"
    assert owner.snapshot().failure == ("missing" if stage == "missing" else "timeout")
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    assert owner.snapshot().safe_to_probe is False


@pytest.mark.parametrize(
    "url",
    [
        "http://www.korail.com/login",
        "https://korail.com/login",
        "https://www.korail.com.evil.example/login",
        "https://www.korail.com:444/login",
        "https://fixture@www.korail.com/login",
        "https://www.korail.com/login#fragment",
        "https://www.korail.com:invalid/login",
    ],
)
def test_non_official_origin_cannot_supply_submission(url: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(url=url))
    owner.on_response_received(response(url=url))
    owner.on_loading_finished(terminal())
    assert owner.snapshot().state == "missing"


@pytest.mark.parametrize(
    ("method", "resource_type"),
    [("GET", "XHR"), ("POST", "Script"), ("POST", "Stylesheet"), ("POST", "Document")],
)
def test_background_assets_and_non_post_requests_are_ignored(
    method: str, resource_type: str
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(method=method, resource_type=resource_type))
    assert owner.snapshot().state == "missing"


def test_pre_window_and_mismatched_callbacks_do_not_attest_login() -> None:
    owner = PydollLoginSubmission(10)
    owner.on_request_will_be_sent(request("old"))
    owner.arm()
    owner.on_response_received(response(request_id="old"))
    owner.on_loading_finished(terminal("old"))
    owner.on_loading_failed(terminal("old"))
    assert owner.snapshot().state == "missing"
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response(500, request_id="other"))
    owner.on_loading_finished(terminal("other"))
    owner.on_loading_failed(terminal("other"))
    assert owner.snapshot().state == "posted"


@pytest.mark.parametrize("completed_first", [False, True])
def test_incomplete_second_post_waits_then_times_out_even_after_first_completion(
    completed_first: bool,
) -> None:
    # 두 200/완료 XHR 양성 표본에 따라 두 번째 요청 자체를 오류로 보지 않는다.
    # 미완료 요청은 여전히 인증 확인을 차단하고 제출 창 만료 시 실패한다.
    clock = Clock()
    owner = PydollLoginSubmission(10, monotonic=clock)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    if completed_first:
        owner.on_response_received(response())
        owner.on_loading_finished(terminal())
    owner.on_request_will_be_sent(request("login-2", post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    assert owner.snapshot().safe_to_probe is False
    clock.now += 10
    assert owner.snapshot().state == "failed"
    assert owner.snapshot().failure == "timeout"


@pytest.mark.parametrize("late_second", [False, True])
def test_two_official_posts_require_every_header_and_completion(late_second: bool) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    if late_second:
        owner.on_loading_finished(terminal())
        assert owner.snapshot().safe_to_probe is True
    owner.on_request_will_be_sent(
        request("login-2", resource_type="Fetch", post_data=json.dumps(LOGIN_PAYLOAD))
    )
    assert owner.snapshot().safe_to_probe is False
    owner.on_loading_finished(terminal())
    assert owner.snapshot().safe_to_probe is False
    owner.on_response_received(response(request_id="login-2", resource_type="Fetch"))
    assert owner.snapshot().safe_to_probe is False
    owner.on_loading_finished(terminal("login-2"))
    assert owner.snapshot().safe_to_probe is True


@pytest.mark.parametrize("status", [200, 204, 302, 500, 403, 429])
def test_second_post_response_and_completion_control_aggregate_safety(status: int) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    owner.on_request_will_be_sent(request("login-2", post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response(status, request_id="login-2"))
    assert owner.snapshot().safe_to_probe is False
    owner.on_loading_finished(terminal("login-2"))
    assert owner.snapshot().safe_to_probe is (status < 400)
    assert owner.snapshot().status == status
    if status >= 400:
        assert owner.snapshot().failure == "http_error"


def test_only_a_confirmed_integration_failure_can_open_independent_auth_verification() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    login_url = "https://www.korail.com/ebizweb/common/loginProcess"
    integration_url = "https://www.korail.com/ebizweb/integrate/srCheck.do"
    owner.on_request_will_be_sent(request(url=login_url))
    owner.on_response_received(response(url=login_url))
    owner.on_loading_finished(terminal())
    owner.on_request_will_be_sent(request("integration", url=integration_url))
    owner.on_response_received(response(500, request_id="integration", url=integration_url))

    assert owner.authentication_verification_mode() == "pending"
    owner.on_loading_finished(terminal("integration"))
    assert owner.authentication_verification_mode() == "independent"
    assert [row.request_role for row in owner.diagnostics()] == [
        "login_submission",
        "integration_check",
    ]


@pytest.mark.parametrize(
    ("failure_url", "expected_role"),
    [
        ("https://www.korail.com/ebizweb/common/loginProcess", "login_submission"),
        ("https://www.korail.com/dynamic-login-endpoint", "unresolved"),
    ],
)
def test_login_or_unresolved_failure_never_opens_independent_verification(
    failure_url: str,
    expected_role: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(url=failure_url))
    owner.on_response_received(response(500, url=failure_url))
    owner.on_loading_finished(terminal())

    assert owner.authentication_verification_mode() == "blocked"
    assert owner.diagnostics()[0].request_role == expected_role


def test_integration_failure_without_a_completed_login_request_stays_blocked() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    integration_url = "https://www.korail.com/ebizweb/integrate/srCheck.do"
    owner.on_request_will_be_sent(request(url=integration_url))
    owner.on_response_received(response(500, url=integration_url))
    owner.on_loading_finished(terminal())

    assert owner.authentication_verification_mode() == "blocked"


@pytest.mark.parametrize("failure", ["network", "invalid", "missing_id", "bound"])
def test_multi_post_failure_is_sticky_and_late_success_cannot_erase_it(failure: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    owner.on_request_will_be_sent(request("login-2"))
    if failure == "network":
        owner.on_loading_failed(terminal("login-2"))
    elif failure == "invalid":
        owner.on_response_received(response(None, request_id="login-2"))
    elif failure == "missing_id":
        owner.on_request_will_be_sent(request(""))
    else:
        for index in range(owner.MAX_REQUESTS):
            owner.on_request_will_be_sent(request(f"extra-{index}"))
    failed = owner.snapshot()
    owner.on_response_received(response(request_id="login-2"))
    owner.on_loading_finished(terminal("login-2"))
    assert owner.snapshot() == failed
    assert failed.safe_to_probe is False
    assert len(owner._requests) <= owner.MAX_REQUESTS


@pytest.mark.parametrize("status", [403, 429])
def test_later_protection_status_survives_an_earlier_generic_failure(status: int) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_request_will_be_sent(request("login-2"))
    owner.on_response_received(response(500))
    owner.on_response_received(response(status, request_id="login-2"))
    assert owner.snapshot().status == status
    assert owner.snapshot().failure == "http_error"
    assert owner.snapshot().safe_to_probe is False


def test_multiple_unfinished_requests_expire_and_clear_private_ids_on_close() -> None:
    clock = Clock()
    owner = PydollLoginSubmission(1, monotonic=clock)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_request_will_be_sent(request("login-2", post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    owner.on_response_received(response(request_id="login-2"))
    clock.now += 1
    assert owner.snapshot().failure == "timeout"
    assert not owner._requests
    owner.close()
    owner.on_loading_finished(terminal())
    owner.on_loading_finished(terminal("login-2"))
    assert owner.snapshot().safe_to_probe is False


def test_private_group_revision_changes_only_for_accepted_distinct_members() -> None:
    owner = PydollLoginSubmission(10)
    initial = owner.group_revision
    owner.arm()
    owner.on_request_will_be_sent(request(method="GET"))
    assert owner.group_revision == initial
    owner.on_request_will_be_sent(request())
    first = owner.group_revision
    assert first > initial
    owner.on_request_will_be_sent(request())
    assert owner.group_revision == first
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    completed = owner.snapshot()
    owner.on_request_will_be_sent(request("login-2"))
    owner.on_response_received(response(request_id="login-2"))
    owner.on_loading_finished(terminal("login-2"))
    assert owner.snapshot() == completed
    assert owner.group_revision > first
    assert "revision" not in repr(owner.snapshot())
    last = owner.group_revision
    owner.close()
    owner.on_request_will_be_sent(request("after-close"))
    assert owner.group_revision == last
    owner.arm()
    owner.on_request_will_be_sent(request())
    assert owner.group_revision > last


def test_duplicate_request_callback_does_not_create_a_second_submission() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    assert owner.snapshot().safe_to_probe is True


@pytest.mark.parametrize("status", [True, "200", None, float("nan"), 200.5, 600, 10**400])
def test_invalid_status_cannot_authorize_probe(status: object) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response(status))
    owner.on_loading_finished(terminal())
    assert owner.snapshot().failure == "invalid_response"
    assert owner.snapshot().safe_to_probe is False


def test_finished_without_headers_and_external_redirect_are_fail_closed() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_loading_finished(terminal())
    assert owner.snapshot().failure == "invalid_response"
    owner.close()
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response(url="https://other.example/login"))
    assert owner.snapshot().failure == "invalid_response"


def test_owner_does_not_retain_url_body_or_headers() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    event = {
        "params": {
            "requestId": "login-1",
            "type": "XHR",
            "request": {
                "url": "https://www.korail.com/fixture-private-path?fixture=value",
                "method": "POST",
                "postData": "fixture-body",
                "headers": {"fixture-header": "fixture-value"},
            },
        }
    }
    owner.on_request_will_be_sent(event)
    owner.on_response_received(response(url="https://www.korail.com/fixture-private-path"))
    state = repr(vars(owner)) + repr(owner.snapshot())
    # Header NAMES are retained by design (names only, never values); the
    # URL path and the body value stay private.
    for value in ("fixture-private-path", "fixture-body", "fixture-value"):
        assert value not in state
    assert "fixture-header" in state


@pytest.mark.parametrize(
    "event", [None, {}, {"params": []}, {"params": {"type": [], "request": {}}}]
)
def test_malformed_unrelated_events_are_ignored(event: object) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(event)
    owner.on_response_received(event)
    owner.on_loading_finished(event)
    owner.on_loading_failed(event)
    assert owner.snapshot().state == "missing"


def test_missing_candidate_request_id_stays_ambiguous() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(""))
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    assert owner.snapshot().state == "ambiguous"
    assert owner.snapshot().safe_to_probe is False


def test_explicit_official_tls_port_is_accepted_and_close_ignores_late_events() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        request(url="https://www.korail.com:443/login", post_data=json.dumps(LOGIN_PAYLOAD))
    )
    owner.on_response_received(response())
    owner.on_loading_finished(terminal())
    owner.close()
    owner.on_request_will_be_sent(request("login-2"))
    owner.on_loading_failed(terminal())
    assert owner.snapshot().safe_to_probe is True


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_invalid_timeout_is_rejected(value: float) -> None:
    with pytest.raises(ValueError, match="finite and positive"):
        PydollLoginSubmission(value)


PUBLIC_BUNDLE_PATH = "https://cdn.korail.com/bundle/bundle.fcfd32491c1f6e0b2541.js"
PUBLIC_BUNDLE = PUBLIC_BUNDLE_PATH + "?v=1.0.221"


def frame(column: object = 30620, *, name: str = "handleLogin") -> dict[str, object]:
    return {"functionName": name, "url": PUBLIC_BUNDLE, "lineNumber": 2, "columnNumber": column}


def with_initiator(event: dict[str, object], initiator: object) -> dict[str, object]:
    params = event["params"]
    assert isinstance(params, dict)
    params["initiator"] = initiator
    return event


@pytest.mark.parametrize(
    ("path", "family", "request_role"),
    [
        (
            "/ebizweb/tour/mypage/pwd_action/pblk",
            "public_key",
            "conflicting",
        ),
        ("/ebizweb/common/loginProcess", "public_login", "login_submission"),
        ("/ebizweb/integrate/srCheck.do", "integration_check", "conflicting"),
        ("/web_s/fixture-private-path", "business_dynamic", "login_submission"),
        ("/web_s", "official_other", "login_submission"),
        ("/dynaPath.do", "dyna_wrapper", "login_submission"),
        ("/dyna/fixture-private-token.js", "dyna_wrapper", "login_submission"),
        ("/dyna", "official_other", "login_submission"),
        ("/dyna/", "official_other", "login_submission"),
        ("/ebizweb/common/loginProcess/extra", "official_other", "login_submission"),
        ("/ebizweb/common/LoginProcess", "official_other", "login_submission"),
        ("/fixture-private-path", "official_other", "login_submission"),
    ],
)
def test_request_diagnostics_combine_closed_path_and_callsite_without_material(
    path: str,
    family: str,
    request_role: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    event = with_initiator(
        request(url=f"https://www.korail.com{path}?fixture-query"),
        {"stack": {"callFrames": [frame()]}},
    )
    owner.on_request_will_be_sent(event)
    owner.on_response_received(response(500))
    owner.on_loading_finished(terminal())
    rows = owner.diagnostics()
    assert isinstance(rows, tuple) and len(rows) == 1
    row = rows[0]
    assert (row.sequence, row.path_family, row.status, row.terminal) == (
        1,
        family,
        500,
        "completed",
    )
    assert row.initiator_handle_login is True
    assert row.initiator_complete is True
    assert row.public_callsite == "login_submit"
    assert row.request_role == request_role
    assert owner.snapshot().failure == "http_error"
    encoded = json.dumps([asdict(item) for item in rows])
    for private_value in (path, "fixture-query", "login-1", "handleLogin", PUBLIC_BUNDLE):
        assert private_value not in encoded
    with pytest.raises(FrozenInstanceError):
        row.sequence = 2
    owner.close()
    assert owner.diagnostics() == ()
    assert not owner._requests


@pytest.mark.parametrize(
    ("column", "callsite"),
    [
        (30053, "unresolved"),
        (30054, "login_bootstrap"),
        (30088, "login_bootstrap"),
        (30089, "unresolved"),
        (30619, "unresolved"),
        (30620, "login_submit"),
        (30651, "login_submit"),
        (30652, "unresolved"),
        (24950, "unresolved"),
        (24951, "integration_check"),
        (24992, "integration_check"),
        (24993, "unresolved"),
        (True, "unresolved"),
        ("30620", "unresolved"),
        (30620.0, "unresolved"),
    ],
)
def test_exact_public_callsite_spans_use_integer_utf16_columns(column, callsite) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    # Content identity (card t_4f4bb04c review round): a real submission probe carries
    # the exact wire field set, while the bootstrap callsite parameters stay payload-free
    # like the production key exchange, so candidacy follows the content again.
    post_data = None if callsite == "login_bootstrap" else json.dumps(LOGIN_PAYLOAD)
    owner.on_request_will_be_sent(
        with_initiator(
            request(post_data=post_data),
            {"stack": {"callFrames": [frame(column, name="callApi")]}},
        )
    )
    row = owner.diagnostics()[0]
    assert row.public_callsite == callsite
    expected_role = {
        "login_bootstrap": "login_bootstrap",
        "login_submit": "login_submission",
        "integration_check": "integration_check",
        "unresolved": "unresolved",
    }[callsite]
    assert row.request_role == expected_role
    assert row.initiator_handle_login is False
    assert owner.snapshot().state == ("missing" if callsite == "login_bootstrap" else "posted")


@pytest.mark.parametrize(
    "changes",
    [
        {"url": PUBLIC_BUNDLE + "#fixture-fragment"},
        {"url": PUBLIC_BUNDLE.replace("fcfd", "ffff")},
        {"lineNumber": 3},
        {"lineNumber": "2"},
        {"lineNumber": 2.0},
        {"columnNumber": None},
        {"url": None},
    ],
)
def test_bundle_identity_or_coordinates_cannot_be_inferred_from_function_name(changes) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    changed = {**frame(), **changes}
    owner.on_request_will_be_sent(with_initiator(request(), {"stack": {"callFrames": [changed]}}))
    assert owner.diagnostics()[0].initiator_handle_login is True
    assert owner.diagnostics()[0].public_callsite == "unresolved"


def test_parent_stack_can_supply_exact_callsite_and_both_roles_remain_mixed() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    initiator = {
        "stack": {
            "callFrames": [frame(24951, name="callApi")],
            "parent": {"callFrames": [frame()]},
        }
    }
    owner.on_request_will_be_sent(with_initiator(request(), initiator))
    assert owner.diagnostics()[0].public_callsite == "mixed"
    assert owner.diagnostics()[0].initiator_handle_login is True


@pytest.mark.parametrize("wrapped", [False, True])
def test_public_key_bootstrap_cannot_authorize_probe_before_login_submission(
    wrapped: bool,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    bootstrap_url = (
        "https://www.korail.com/fixture-protection-transport"
        if wrapped
        else "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk"
    )
    bootstrap_method = "POST" if wrapped else "GET"
    owner.on_request_will_be_sent(
        with_initiator(
            request(
                "bootstrap",
                url=bootstrap_url,
                method=bootstrap_method,
                resource_type="Fetch",
            ),
            {"type": "script", "stack": {"callFrames": [frame(30054, name="callApi")]}},
        )
    )
    owner.on_response_received(
        response(request_id="bootstrap", url=bootstrap_url, resource_type="Fetch")
    )
    owner.on_loading_finished(terminal("bootstrap"))
    assert owner.snapshot().state == "missing"
    assert owner.snapshot().safe_to_probe is False
    assert owner.diagnostics()[0].request_role == "login_bootstrap"

    login_url = (
        "https://www.korail.com/fixture-protection-transport"
        if wrapped
        else "https://www.korail.com/ebizweb/common/loginProcess"
    )
    owner.on_request_will_be_sent(
        with_initiator(
            request(
                "login", url=login_url, resource_type="Fetch", post_data=json.dumps(LOGIN_PAYLOAD)
            ),
            {"type": "script", "stack": {"callFrames": [frame(30620, name="callApi")]}},
        )
    )
    owner.on_response_received(response(request_id="login", url=login_url, resource_type="Fetch"))
    owner.on_loading_finished(terminal("login"))
    assert owner.snapshot().safe_to_probe is True
    assert [row.request_role for row in owner.diagnostics()] == [
        "login_bootstrap",
        "login_submission",
    ]


@pytest.mark.parametrize(
    "kind", ["absent", "missing_stack", "invalid", "parent_id", "wide", "deep", "cycle", "name"]
)
def test_malformed_or_truncated_initiators_remain_bounded_and_unresolved(kind) -> None:
    stack: dict[str, object] = {"callFrames": [frame()]}
    initiator: object = {"stack": stack}
    if kind == "absent":
        initiator = None
    elif kind == "missing_stack":
        initiator = {"type": "script"}
    elif kind == "invalid":
        stack["callFrames"] = "fixture-private-stack"
    elif kind == "parent_id":
        stack["parentId"] = {"id": "fixture-private-id"}
    elif kind == "wide":
        stack["callFrames"] = [frame()] * 65
    elif kind == "deep":
        for _ in range(9):
            stack = {"callFrames": [], "parent": stack}
        initiator = {"stack": stack}
    elif kind == "cycle":
        stack["parent"] = stack
    else:
        stack["callFrames"] = [frame(name="fixture-private-name" * 100)]
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(request(post_data=json.dumps(LOGIN_PAYLOAD)), initiator)
    )
    row = owner.diagnostics()[0]
    assert row.initiator_complete is False
    assert row.public_callsite == "unresolved"
    assert owner.snapshot().state == "posted"
    assert "fixture-private" not in repr(vars(owner)) + repr(row)


def test_total_frame_budget_applies_across_parent_nodes() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    stack = {"callFrames": [frame()] * 40, "parent": {"callFrames": [frame(24951)] * 25}}
    owner.on_request_will_be_sent(with_initiator(request(), {"stack": stack}))
    assert owner.diagnostics()[0].initiator_complete is False
    assert owner.diagnostics()[0].public_callsite == "unresolved"


def test_diagnostics_distinguish_transport_failure_from_http_error_completion() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_request_will_be_sent(request("second"))
    owner.on_request_will_be_sent(request("third"))
    owner.on_response_received(response(500))
    owner.on_loading_finished(terminal())
    owner.on_response_received(response(200, request_id="second"))
    owner.on_loading_failed(terminal("second"))
    owner.on_loading_finished(terminal("second"))
    rows = owner.diagnostics()
    assert [(row.sequence, row.status, row.terminal) for row in rows] == [
        (1, 500, "completed"),
        (2, 200, "failed"),
        (3, None, "incomplete"),
    ]
    assert owner.snapshot().failure == "http_error"


@pytest.mark.parametrize(
    ("transport_event", "expected_terminal"),
    [("none", "incomplete"), ("finished", "completed"), ("failed", "failed")],
)
def test_http_error_headers_and_transport_terminal_remain_distinct(
    transport_event: str, expected_terminal: str
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response(500))
    assert owner.diagnostics()[0].terminal == "incomplete"
    if transport_event == "finished":
        owner.on_loading_finished(terminal())
    elif transport_event == "failed":
        owner.on_loading_failed(terminal())
    row = owner.diagnostics()[0]
    assert (row.status, row.terminal) == (500, expected_terminal)
    assert (owner.snapshot().failure, owner.snapshot().status) == ("http_error", 500)
    assert owner.snapshot().safe_to_probe is False


@pytest.mark.parametrize("status", [None, "200", True])
def test_invalid_response_does_not_supply_a_transport_terminal(status: object) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.on_response_received(response(status))
    row = owner.diagnostics()[0]
    assert row.terminal == "incomplete"
    assert row.evidence_complete is False
    assert row.status is None
    assert owner.snapshot().failure == "invalid_response"


@pytest.mark.parametrize("kind", ["redirect", "invalid", "missing_id", "overflow"])
def test_unknown_observation_evidence_is_explicit_without_changing_verdict(kind) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    if kind == "redirect":
        redirect = request()
        params = redirect["params"]
        assert isinstance(params, dict)
        params["redirectResponse"] = {"url": "https://fixture-private.example", "status": 302}
        owner.on_request_will_be_sent(redirect)
        owner.on_response_received(response(302))
        owner.on_loading_finished(terminal())
        assert owner.snapshot().safe_to_probe is True
    elif kind == "invalid":
        owner.on_response_received(response(None))
        assert owner.snapshot().failure == "invalid_response"
    elif kind == "missing_id":
        owner.on_request_will_be_sent(request(""))
        assert owner.snapshot().state == "ambiguous"
    else:
        for index in range(9):
            owner.on_request_will_be_sent(request(str(index)))
        assert owner.snapshot().state == "ambiguous"
        assert len(owner.diagnostics()) == owner.MAX_REQUESTS
    assert all(row.evidence_complete is False for row in owner.diagnostics())


def test_safe_diagnostics_remain_available_at_deadline_before_close() -> None:
    clock = Clock()
    owner = PydollLoginSubmission(1, monotonic=clock)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=json.dumps(LOGIN_PAYLOAD)))
    owner.on_response_received(response())
    clock.now += 1
    assert owner.snapshot().failure == "timeout"
    assert not owner._requests
    row = owner.diagnostics()[0]
    assert (row.status, row.terminal) == (200, "incomplete")
    assert "login-1" not in repr(vars(owner))
    owner.close()
    assert owner.diagnostics() == ()


def test_arming_again_does_not_reuse_closed_diagnostics() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    owner.close()
    owner.arm()
    owner.on_request_will_be_sent(request("new"))
    assert owner.diagnostics()[0].sequence == 1
    assert len(owner.diagnostics()) == 1


@pytest.mark.parametrize(
    "url",
    [PUBLIC_BUNDLE, PUBLIC_BUNDLE + "?fixture-private-query", PUBLIC_BUNDLE + "?"],
)
def test_verified_source_matches_with_query_but_retains_only_query_presence(url: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    public_frame = {**frame(), "url": url}
    owner.on_request_will_be_sent(
        with_initiator(request(), {"stack": {"callFrames": [public_frame]}})
    )
    row = owner.diagnostics()[0]
    assert row.public_callsite == "login_submit"
    assert row.initiator_complete is True
    assert len(row.initiator_public_frames) == 1
    fact = row.initiator_public_frames[0]
    assert asdict(fact) == {
        "source_id": "verified_main_bundle",
        "source_query_present": "?" in url,
        "line_0based": 2,
        "utf16_column_0based": 30620,
    }
    encoded = json.dumps(asdict(row))
    assert "fixture-private-query" not in encoded
    assert PUBLIC_BUNDLE not in encoded
    assert "handleLogin" not in encoded
    assert "callFrames" not in encoded
    assert "url" not in encoded
    assert "fixture-private-query" not in repr(vars(owner))
    with pytest.raises(FrozenInstanceError):
        fact.line_0based = 3


@pytest.mark.parametrize(
    "url",
    [
        PUBLIC_BUNDLE.replace("https://", "http://"),
        PUBLIC_BUNDLE.replace("cdn.korail.com", "cdn.korail.com.evil.example"),
        PUBLIC_BUNDLE.replace("cdn.korail.com", "fixture@cdn.korail.com"),
        PUBLIC_BUNDLE.replace("cdn.korail.com", "cdn.korail.com:444"),
        PUBLIC_BUNDLE.replace("cdn.korail.com", "cdn.korail.com:invalid"),
        PUBLIC_BUNDLE.replace("cdn.korail.com", "cdn.korail.com."),
        PUBLIC_BUNDLE.replace("/bundle/bundle.", "/bundle/other."),
        PUBLIC_BUNDLE.replace("/bundle/", "/%62undle/"),
        PUBLIC_BUNDLE + "#",
        PUBLIC_BUNDLE + "?fixture-query#fragment",
        "https://evil.example?source=" + PUBLIC_BUNDLE,
        PUBLIC_BUNDLE_PATH + "/extra?fixture-query",
        PUBLIC_BUNDLE.replace("cdn.korail", "cdn.\nkorail"),
        " " + PUBLIC_BUNDLE,
        PUBLIC_BUNDLE + "?" + "x" * 16384,
    ],
)
def test_query_does_not_expand_verified_source_identity(url: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    public_frame = {**frame(), "url": url}
    owner.on_request_will_be_sent(
        with_initiator(request(), {"stack": {"callFrames": [public_frame]}})
    )
    row = owner.diagnostics()[0]
    assert row.public_callsite == "unresolved"
    assert row.initiator_public_frames == ()
    assert url not in json.dumps(asdict(row))


def test_default_tls_port_and_canonical_hostname_are_accepted() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    public_frame = {
        **frame(),
        "url": PUBLIC_BUNDLE.replace("cdn.korail.com", "CDN.KORAIL.COM:443") + "?v=fixture",
    }
    owner.on_request_will_be_sent(
        with_initiator(request(), {"stack": {"callFrames": [public_frame]}})
    )
    assert owner.diagnostics()[0].public_callsite == "login_submit"
    assert owner.diagnostics()[0].initiator_public_frames[0].source_query_present is True


@pytest.mark.parametrize(
    ("line", "column"),
    [
        (-1, 30620),
        (10000, 30620),
        (True, 30620),
        (2.0, 30620),
        (2, -1),
        (2, 6000001),
        (2, True),
        (2, 30620.0),
        (2, float("inf")),
        (2, float("nan")),
        (2, 10**400),
    ],
)
def test_invalid_public_coordinates_remain_unresolved_and_incomplete(line, column) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    public_frame = {**frame(), "lineNumber": line, "columnNumber": column}
    owner.on_request_will_be_sent(
        with_initiator(
            request(post_data=json.dumps(LOGIN_PAYLOAD)), {"stack": {"callFrames": [public_frame]}}
        )
    )
    row = owner.diagnostics()[0]
    assert row.public_callsite == "unresolved"
    assert row.initiator_complete is False
    assert row.initiator_public_frames == ()
    assert owner.snapshot().state == "posted"


@pytest.mark.parametrize(("line", "column"), [(0, 0), (9999, 6000000), (2, 30619)])
def test_generic_verified_coordinates_are_retained_without_role_inference(line, column) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    public_frame = {**frame(), "lineNumber": line, "columnNumber": column}
    owner.on_request_will_be_sent(
        with_initiator(request(), {"stack": {"callFrames": [public_frame]}})
    )
    row = owner.diagnostics()[0]
    assert row.public_callsite == "unresolved"
    assert row.initiator_complete is True
    assert row.initiator_public_frames[0].line_0based == line
    assert row.initiator_public_frames[0].utf16_column_0based == column


@pytest.mark.parametrize("count", [8, 9])
def test_public_frame_budget_across_stack_parents_is_explicit(count: int) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    frames = [frame(name="callApi") for _ in range(count)]
    stack = {"callFrames": frames[:4], "parent": {"callFrames": frames[4:]}}
    owner.on_request_will_be_sent(with_initiator(request(), {"stack": stack}))
    row = owner.diagnostics()[0]
    assert len(row.initiator_public_frames) == min(count, 8)
    assert row.initiator_public_frames_truncated is (count > 8)
    assert row.initiator_complete is True
    assert row.initiator_completion_reason == "complete"
    assert row.public_callsite == "login_submit"


def test_retention_limit_does_not_hide_late_parent_callsite() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    wrapper = {
        **frame(name="requestWrapper"),
        "lineNumber": 403,
        "columnNumber": 3377,
    }
    stack = {
        "callFrames": [wrapper] * 9,
        "parent": {"callFrames": [frame(30054, name="callApi")]},
    }
    owner.on_request_will_be_sent(with_initiator(request(), {"stack": stack}))
    row = owner.diagnostics()[0]
    assert row.initiator_frame_count == 10
    assert len(row.initiator_public_frames) == 8
    assert row.initiator_public_frames_truncated is True
    assert row.initiator_complete is True
    assert row.initiator_completion_reason == "complete"
    assert row.public_callsite == "login_bootstrap"
    assert row.request_role == "login_bootstrap"
    assert owner.snapshot().state == "missing"


def test_unresolved_parent_id_preserves_only_verified_coordinate_prefix() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    stack = {"callFrames": [frame()], "parentId": {"id": "fixture-private-stack-id"}}
    owner.on_request_will_be_sent(with_initiator(request(), {"stack": stack}))
    row = owner.diagnostics()[0]
    assert row.initiator_complete is False
    assert row.public_callsite == "unresolved"
    assert len(row.initiator_public_frames) == 1
    assert "fixture-private-stack-id" not in json.dumps(asdict(row))


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("script", "script"),
        ("parser", "parser"),
        ("preload", "preload"),
        ("SignedExchange", "SignedExchange"),
        ("preflight", "preflight"),
        ("other", "other"),
        ("signedexchange", "unknown"),
        ("fixture-private-kind", "unknown"),
        (None, "unknown"),
        ([], "unknown"),
        ("x" * 1000, "unknown"),
    ],
)
def test_initiator_kind_is_a_closed_cdp_enum(kind, expected) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(request(), {"type": kind, "stack": {"callFrames": []}})
    )
    row = owner.diagnostics()[0]
    assert row.initiator_kind == expected
    assert row.initiator_frame_count == 0
    assert row.initiator_source_scopes == ()
    assert row.initiator_complete is True
    assert "fixture-private-kind" not in json.dumps(asdict(row))


@pytest.mark.parametrize(
    ("url", "scope"),
    [
        (PUBLIC_BUNDLE + "?fixture-private-query", "verified_main_bundle"),
        ("https://cdn.korail.com/unknown-main.js", "official_cdn"),
        ("https://CDN.KORAIL.COM:443/unknown-main.js", "official_cdn"),
        ("https://www.korail.com/source.js", "korail_origin"),
        ("https://www.korail.com:443/source.js", "korail_origin"),
        ("https://www.korail.com:444/source.js", "empty_or_invalid"),
        ("https://cdn.korail.com:444/source.js", "empty_or_invalid"),
        ("http://www.korail.com/source.js", "empty_or_invalid"),
        ("https://fixture@cdn.korail.com/source.js", "empty_or_invalid"),
        ("https://cdn.korail.com:invalid/source.js", "empty_or_invalid"),
        ("https://cdn.korail.com.evil.example/source.js", "third_party"),
        ("https://fixture-third-party.example/private-path?fixture-private-query", "third_party"),
        ("http://fixture-third-party.example/source.js", "third_party"),
        ("data:fixture-private-source", "empty_or_invalid"),
        ("", "empty_or_invalid"),
        (None, "empty_or_invalid"),
    ],
)
def test_initiator_scope_never_preserves_url_or_infers_login_role(url, scope) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    observed = {**frame(100, name="callApi"), "url": url}
    owner.on_request_will_be_sent(
        with_initiator(request(), {"type": "script", "stack": {"callFrames": [observed]}})
    )
    row = owner.diagnostics()[0]
    assert row.initiator_kind == "script"
    assert row.initiator_frame_count == 1
    assert row.initiator_source_scopes == (scope,)
    assert row.public_callsite == "unresolved"
    assert row.initiator_handle_login is False
    encoded = json.dumps(asdict(row))
    for private_value in (
        "fixture-private-query",
        "private-path",
        "fixture-third-party.example",
        "source.js",
    ):
        assert private_value not in encoded + repr(vars(owner))


def test_empty_stack_and_unregistered_cdn_script_are_distinct() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(request(), {"type": "script", "stack": {"callFrames": []}})
    )
    other = {**frame(name="callApi"), "url": "https://cdn.korail.com/unknown-main.js"}
    owner.on_request_will_be_sent(
        with_initiator(request("second"), {"type": "script", "stack": {"callFrames": [other]}})
    )
    empty, unregistered = owner.diagnostics()
    assert (empty.initiator_frame_count, empty.initiator_source_scopes) == (0, ())
    assert (unregistered.initiator_frame_count, unregistered.initiator_source_scopes) == (
        1,
        ("official_cdn",),
    )
    assert empty.initiator_public_frames == unregistered.initiator_public_frames == ()
    assert empty.public_callsite == unregistered.public_callsite == "unresolved"


@pytest.mark.parametrize("count", [64, 65])
def test_frame_count_is_actual_bounded_work_and_scopes_are_unique(count: int) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    unknown = {**frame(name="callApi"), "url": "https://cdn.korail.com/unknown-main.js"}
    owner.on_request_will_be_sent(
        with_initiator(request(), {"type": "script", "stack": {"callFrames": [unknown] * count}})
    )
    row = owner.diagnostics()[0]
    # Oversized nodes are rejected before visiting any of their frames.
    assert row.initiator_frame_count == (64 if count == 64 else 0)
    assert row.initiator_complete is (count == 64)
    assert row.initiator_completion_reason == ("complete" if count == 64 else "frame_limit")
    assert row.initiator_public_frames_truncated is False
    assert row.initiator_source_scopes == (("official_cdn",) if count == 64 else ())


def test_malformed_frame_and_parent_id_keep_counted_prefix_only() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(request(), {"type": "script", "stack": {"callFrames": [frame(), None]}})
    )
    row = owner.diagnostics()[0]
    assert row.initiator_frame_count == 2
    assert row.initiator_source_scopes == ("verified_main_bundle", "empty_or_invalid")
    assert row.initiator_complete is False
    owner.on_request_will_be_sent(
        with_initiator(
            request("second"),
            {
                "type": "script",
                "stack": {"callFrames": [frame()], "parentId": {"id": "fixture-private-id"}},
            },
        )
    )
    second = owner.diagnostics()[1]
    assert second.initiator_frame_count == 1
    assert second.initiator_source_scopes == ("verified_main_bundle",)
    assert second.initiator_complete is False


@pytest.mark.parametrize(
    ("mime", "expected"),
    [
        ("application/json", "json"),
        ("Application/JSON; charset=UTF-8", "json"),
        ("application/problem+json", "json"),
        ("text/json", "json"),
        (" text/html ; charset=fixture-private-media", "html"),
        ("application/xhtml+xml", "html"),
        ("text/plain", "text"),
        ("text/css", "text"),
        ("application/octet-stream", "other"),
        ("image/png", "other"),
        (None, "unknown"),
        ([], "unknown"),
        ("", "unknown"),
        ("invalid", "unknown"),
        ("text/", "unknown"),
        ("/html", "unknown"),
        ("text/html/extra", "unknown"),
        ("text/ht\nml", "unknown"),
        ("x" * 257, "unknown"),
    ],
)
def test_response_media_is_closed_bounded_and_independent_of_http_failure(mime, expected) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    event = response(500)
    params = event["params"]
    assert isinstance(params, dict)
    data = params["response"]
    assert isinstance(data, dict)
    data["mimeType"] = mime
    data["headers"] = {"Content-Type": "fixture-private-header"}
    owner.on_response_received(event)
    owner.on_loading_finished(terminal())
    row = owner.diagnostics()[0]
    assert row.response_media == expected
    assert (row.status, row.terminal) == (500, "completed")
    assert owner.snapshot().failure == "http_error"
    assert owner.snapshot().safe_to_probe is False
    encoded = json.dumps(asdict(row)) + repr(vars(owner))
    assert "fixture-private-media" not in encoded
    assert "fixture-private-header" not in encoded


@pytest.mark.parametrize(
    "post_data",
    [
        json.dumps(LOGIN_PAYLOAD),
        urlencode(LOGIN_PAYLOAD),
        json.dumps(
            {
                **LOGIN_PAYLOAD,
                "UserId": "fixture-private-quoted-" + '[{"\\' * 100,
            }
        ),
    ],
    ids=["json", "form", "json-quoted-delimiters"],
)
def test_exact_public_login_payload_signature_is_closed_and_diagnostic_only(post_data: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))
    owner.on_response_received(response(500))
    owner.on_loading_finished(terminal())

    row = owner.diagnostics()[0]
    assert row.payload_role == "login_submission"
    assert row.request_payload_shape == "exact_login"
    assert row.request_role == "unresolved"
    assert owner.authentication_verification_mode() == "blocked"
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in (
        value for value in LOGIN_PAYLOAD.values() if value.startswith("fixture-private-")
    ):
        assert private_value not in retained
    assert "fixture-private-quoted" not in retained


@pytest.mark.parametrize(
    ("opener", "closer"),
    [("[", "]"), ('{"nested":', "}")],
    ids=["array", "object"],
)
@pytest.mark.parametrize(
    ("depth", "expected_shape"),
    [(64, "unrelated"), (65, "invalid")],
)
def test_json_request_nesting_has_a_platform_independent_limit(
    opener: str,
    closer: str,
    depth: int,
    expected_shape: str,
) -> None:
    post_data = (
        '{"x":' + opener * (depth - 1) + '"fixture-private-nested"' + closer * (depth - 1) + "}"
    )
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))

    row = owner.diagnostics()[0]
    assert row.payload_role == "unresolved"
    assert row.request_payload_shape == expected_shape
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    assert "fixture-private-nested" not in retained


@pytest.mark.parametrize(
    ("post_data", "expected_shape"),
    [
        (None, "absent"),
        (1, "invalid"),
        ("not-form-data", "unknown_shape"),
        (
            json.dumps({key: value for key, value in LOGIN_PAYLOAD.items() if key != "keyname"}),
            "partial_login",
        ),
        (
            json.dumps({**LOGIN_PAYLOAD, "extra": "fixture-private-extra"}),
            "login_with_additions",
        ),
        (urlencode(LOGIN_PAYLOAD) + "&UserId=fixture-private-duplicate", "invalid"),
        ('{"UserId":"first","UserId":"fixture-private-duplicate"}', "invalid"),
        ('{"x":' + "[" * 5000 + "0" + "]" * 5000 + "}", "invalid"),
        ("x=" + "fixture-private-oversize" * 4000, "invalid"),
    ],
    ids=(
        "missing",
        "non-string",
        "unrecognized-grammar",
        "missing-field",
        "extra-field",
        "duplicate-form-field",
        "duplicate-json-field",
        "excessive-json-depth",
        "oversize",
    ),
)
def test_non_exact_payload_never_claims_login_role_or_retains_values(
    post_data: object,
    expected_shape: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))

    row = owner.diagnostics()[0]
    assert row.payload_role == "unresolved"
    assert row.request_payload_shape == expected_shape
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in ("fixture-private-extra", "fixture-private-duplicate", "oversize"):
        assert private_value not in retained


def _completed_json_login_owner(
    owner: PydollLoginSubmission | None = None,
    *,
    recognized: bool = True,
    encoded_data_length: object = 512,
) -> PydollLoginSubmission:
    if owner is None:
        owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        request(post_data=json.dumps(LOGIN_PAYLOAD) if recognized else "{}")
    )
    event = response()
    params = event["params"]
    assert isinstance(params, dict)
    response_data = params["response"]
    assert isinstance(response_data, dict)
    response_data["mimeType"] = "application/json; charset=utf-8"
    owner.on_response_received(event)
    owner.on_loading_finished(terminal(encoded_data_length=encoded_data_length))
    return owner


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "recognized", "expected"),
    [
        pytest.param(
            '{"strResult":"SUCC","h_msg_cd":"IRZ000001",'
            '"hc14100En":{"strCustNo":"fixture-private-customer"}}',
            True,
            "accepted",
            id="accepted",
        ),
        pytest.param(
            json.dumps(
                {
                    "strResult": "SUCC",
                    "h_msg_cd": "IRZ000001",
                    "hc14100En": {"strCustNo": "fixture-private-customer"},
                    "h_msg_txt": "fixture-private-quoted-" + '[{"\\' * 100,
                }
            ),
            True,
            "accepted",
            id="quoted-delimiters",
        ),
        pytest.param(
            '{"strResult":"FAIL","h_msg_cd":"fixture-private-code",'
            '"h_msg_txt":"fixture-private-message"}',
            True,
            "rejected",
            id="failed-result",
        ),
        pytest.param(
            '{"strResult":"SUCC","h_msg_cd":"fixture-private-code",'
            '"hc14100En":{"strCustNo":"fixture-private-customer"}}',
            True,
            "rejected",
            id="rejected-code",
        ),
        pytest.param(
            '{"strResult":"SUCC","h_msg_cd":"","S_PASSCHG_YN":"Y",'
            '"hc14100En":{"strCustNo":"fixture-private-customer"}}',
            True,
            "challenge",
            id="password-change",
        ),
        pytest.param(
            '{"strResult":"SUCC","h_msg_cd":"IRZ000001",'
            '"hc14100En":{"strNotiTpCd":"MC",'
            '"strCustNo":"fixture-private-customer"}}',
            True,
            "challenge",
            id="notification-challenge",
        ),
        pytest.param(
            '{"dynaPathResultCode":"fixture-private-result",'
            '"errCode":"macro_err1","errEngMsg":"fixture-private-english",'
            '"errMsg":"fixture-private-message","globalFlag":"fixture-private-flag",'
            '"requestId":"fixture-private-request"}',
            True,
            "protection",
            id="macro-protection",
        ),
        pytest.param(
            '{"transport":"fixture-private-generic"}',
            True,
            "not_login_result",
            id="generic-success",
        ),
        pytest.param(
            '{"strResult":"SUCC","h_msg_cd":"",'
            '"hc14100En":{"strCustNo":"first","strCustNo":"fixture-private-duplicate"}}',
            True,
            "unavailable",
            id="duplicate-key",
        ),
        pytest.param(
            "fixture-private-invalid-json",
            True,
            "unavailable",
            id="invalid-json",
        ),
        pytest.param(
            "[" * 5000 + "0" + "]" * 5000,
            True,
            "unavailable",
            id="excessive-json-depth",
        ),
    ],
)
async def test_completed_response_body_is_reduced_to_one_closed_outcome(
    body: str,
    recognized: bool,
    expected: str,
) -> None:
    owner = _completed_json_login_owner(recognized=recognized)
    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == expected
    assert await owner.classify_completed_response(execute) == expected
    assert len(commands) == 1
    row = owner.diagnostics()[0]
    assert row.response_auth_outcome == expected
    # Only KORAIL's closed error code and closed DynaPath result code survive (t_808380fb);
    # every other response value stays private.
    assert row.response_err_codes == (("macro_err1",) if expected == "protection" else ())
    assert row.response_dyna_path_result_code == (
        LOGIN_ERR_CODE_UNRECOGNIZED if expected == "protection" else None
    )
    assert row.response_body_length == (
        None if expected == "unavailable" else len(body.encode("utf-8"))
    )
    assert owner.authentication_verification_mode() == "standard"
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in (
        "fixture-private-customer",
        "fixture-private-code",
        "fixture-private-message",
        "fixture-private-duplicate",
        "fixture-private-invalid-json",
        "fixture-private-result",
        "fixture-private-english",
        "fixture-private-request",
        "fixture-private-quoted",
    ):
        assert private_value not in retained


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("opener", "closer"),
    [("[", "]"), ('{"nested":', "}")],
    ids=["array", "object"],
)
@pytest.mark.parametrize(
    ("depth", "expected"),
    [(64, "accepted"), (65, "unavailable")],
)
async def test_json_response_nesting_has_a_platform_independent_limit(
    opener: str,
    closer: str,
    depth: int,
    expected: str,
) -> None:
    body = (
        '{"strResult":"SUCC","h_msg_cd":"IRZ000001",'
        '"hc14100En":{"strCustNo":"fixture-private-customer"},"extra":'
        + opener * (depth - 1)
        + '"fixture-private-nested"'
        + closer * (depth - 1)
        + "}"
    )
    owner = _completed_json_login_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == expected
    row = owner.diagnostics()[0]
    assert row.response_auth_outcome == expected
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    assert "fixture-private-customer" not in retained
    assert "fixture-private-nested" not in retained


@pytest.mark.asyncio
async def test_unknown_json_retains_only_bounded_field_shape_and_discards_values() -> None:
    owner = _completed_json_login_owner(recognized=True)
    body = json.dumps(
        {
            "alpha": "fixture-private-top-level",
            "nested": {
                "beta": "fixture-private-nested",
                "gamma": 17,
            },
        }
    )

    async def execute(_: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "not_login_result"
    row = owner.diagnostics()[0]
    assert row.response_schema_fields == ("alpha", "nested", "nested.beta", "nested.gamma")
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    assert "fixture-private-top-level" not in retained
    assert "fixture-private-nested" not in retained


@pytest.mark.asyncio
async def test_base64_response_body_is_classified_without_retaining_material() -> None:
    owner = _completed_json_login_owner()
    body = (
        b'{"strResult":"SUCC","h_msg_cd":"","hc14100En":{"strCustNo":"fixture-private-customer"}}'
    )

    async def execute(_: dict[str, object]) -> object:
        return {
            "result": {
                "body": base64.b64encode(body).decode("ascii"),
                "base64Encoded": True,
            }
        }

    assert await owner.classify_completed_response(execute) == "accepted"
    assert "fixture-private-customer" not in repr(vars(owner))


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize("expired", [False, True], ids=["before_deadline", "at_deadline"])
async def test_expired_completed_response_is_unavailable_without_body_read(
    timeout: int, expired: bool
) -> None:
    clock = Clock(0.0)
    owner = _completed_json_login_owner(PydollLoginSubmission(timeout, monotonic=clock))
    revision = owner.group_revision
    commands: list[dict[str, object]] = []
    body = '{"strResult":"SUCC","h_msg_cd":"","hc14100En":{"strCustNo":"fixture-private-customer"}}'

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": body, "base64Encoded": False}}

    clock.now = timeout if expired else timeout - 0.001
    outcome = await owner.classify_completed_response(execute)
    snapshot = owner.snapshot()
    # Expiry keeps the completed group's evidence but drops the private request IDs.
    assert (snapshot.state, snapshot.status) == ("completed", 200)
    assert owner.authentication_verification_mode() == "standard"
    assert owner.group_revision == revision
    assert owner.window_epoch == 1
    assert len(owner.diagnostics()) == 1
    assert outcome == ("unavailable" if expired else "accepted")
    assert len(commands) == int(not expired)
    assert owner.diagnostics()[0].response_auth_outcome == (
        "not_observed" if expired else "accepted"
    )
    assert "fixture-private-customer" not in repr(vars(owner))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "encoded_data_length",
    [None, True, -1, 65_537, float("nan"), 10**400],
)
async def test_missing_invalid_or_oversize_finished_length_blocks_body_read(
    encoded_data_length: object,
) -> None:
    owner = _completed_json_login_owner(encoded_data_length=encoded_data_length)
    called = False

    async def execute(_: dict[str, object]) -> object:
        nonlocal called
        called = True
        raise AssertionError("ineligible response body must not be read")

    assert await owner.classify_completed_response(execute) == "unavailable"
    assert called is False
    assert owner.diagnostics()[0].response_auth_outcome == "unavailable"


# --- letsKorail SPA login wire shape (2026-11-30 classifier false-positive fix) -----------
# The deployed SPA bundle sends the login body as multipart/form-data (callApi builds a
# FormData) and always injects Device+Version. Before this contract was registered the
# evidence classifier read every multipart body as `invalid`, which operators misread as a
# malformed credential submission during the macro_err1 protection window.

SPA_LOGIN_PAYLOAD = {**LOGIN_PAYLOAD, "Device": "fixture-private-site", "Version": "999999999"}


def multipart_body(fields: dict[str, str], boundary: str = "fixture-boundary") -> str:
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in fields.items()
    ]
    return "".join(parts) + f"--{boundary}--\r\n"


@pytest.mark.parametrize(
    "post_data",
    [
        multipart_body(SPA_LOGIN_PAYLOAD),
        multipart_body(
            {key: value for key, value in SPA_LOGIN_PAYLOAD.items() if key != "useKeySec"}
            | {"useKeySecFlg": "Y"}
        ),
        urlencode(SPA_LOGIN_PAYLOAD),
        json.dumps(SPA_LOGIN_PAYLOAD),
    ],
    ids=("multipart", "multipart-keysec-flag-variant", "form", "json"),
)
def test_spa_login_wire_shape_is_exact_login(post_data: str) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))

    row = owner.diagnostics()[0]
    assert row.payload_role == "login_submission"
    assert row.request_payload_shape == "exact_login"
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in ("fixture-private-site", "fixture-private-encrypted-password"):
        assert private_value not in retained


@pytest.mark.parametrize(
    ("post_data", "expected_shape"),
    [
        ("--fixture-boundary--\r\n", "invalid"),
        (
            multipart_body({f"fixture-field-{index}": "v" for index in range(33)}),
            "invalid",
        ),
        (
            multipart_body({"UserId": "fixture-private-account"}).removesuffix(
                "--fixture-boundary--\r\n"
            )
            + multipart_body({"UserId": "fixture-private-duplicate"}),
            "invalid",
        ),
        (
            multipart_body(
                {
                    "hidTicketNo": "fixture-private-ticket\r\nContent-Disposition: "
                    'form-data; name="UserId"'
                }
            ),
            "unrelated",
        ),
        (multipart_body({"UserId": "fixture-private-account"})[:-5], "invalid"),
        (
            multipart_body({"hidTicketNo": "fixture-private-ticket"}),
            "unrelated",
        ),
        ('--x\r\nContent-Disposition: form-data; name="\uac00\uae00"\r\n\r\nv\r\n--x--', "invalid"),
    ],
    ids=(
        "empty",
        "over-field-limit",
        "duplicate-field",
        "header-like-value",
        "truncated",
        "unknown-fields",
        "non-ascii-name",
    ),
)
def test_multipart_payload_bounds_fail_closed_and_drop_values(
    post_data: str,
    expected_shape: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))

    row = owner.diagnostics()[0]
    assert row.payload_role == "unresolved"
    assert row.request_payload_shape == expected_shape
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in (
        "fixture-private-account",
        "fixture-private-ticket",
        "fixture-private-duplicate",
    ):
        assert private_value not in retained


# --- letsKorail DynaPath login route and closed classifier hardening (t_1e395085) ---------
# The login page's DynaPath layer monkey-patches XHR/fetch, so the login POST travels on an
# opaque wire path instead of the bundle's logical /ebizweb/common/loginProcess, and the
# pinned callsite coordinates go stale whenever the CDN ships a new bundle hash. Both facts
# must remain closed evidence instead of collapsing into official_other + invalid.

DRIFTED_BUNDLE = "https://cdn.korail.com/bundle/bundle.4faff098392f70fa629a.js?v=1.0.221"


def drifted_frame(column: int = 196277, *, name: str = "handleLogin") -> dict[str, object]:
    return {"functionName": name, "url": DRIFTED_BUNDLE, "lineNumber": 2, "columnNumber": column}


@pytest.mark.parametrize(
    ("url", "drift"),
    [
        (PUBLIC_BUNDLE, False),
        (DRIFTED_BUNDLE, True),
        ("https://cdn.korail.com/bundle/bundle.fixture.js?v=1.0.221", False),
        ("https://cdn.korail.com/dyna/dp.helper.js", False),
        ("https://www.korail.com/bundle/bundle.4faff098392f70fa629a.js", False),
    ],
    ids=("pinned", "drifted-hash", "non-hash-bundle", "other-cdn-script", "non-cdn-origin"),
)
def test_public_bundle_pin_drift_is_a_closed_boolean_flag(url: str, drift: bool) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(request(), {"stack": {"callFrames": [{**frame(), "url": url}]}})
    )
    row = owner.diagnostics()[0]
    assert row.public_bundle_pin_drift is drift
    encoded = json.dumps(asdict(row))
    assert "4faff098392f70fa629a" not in encoded
    assert DRIFTED_BUNDLE not in encoded


def test_dyna_path_login_receives_role_from_complete_handle_login_and_exact_fields() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(
            request(
                url="https://www.korail.com/fixture-private-dyna-wire-path",
                post_data=multipart_body(SPA_LOGIN_PAYLOAD),
            ),
            {"stack": {"callFrames": [drifted_frame(name="request"), drifted_frame()]}},
        )
    )
    owner.on_response_received(response(200))
    owner.on_loading_finished(terminal())
    row = owner.diagnostics()[0]
    assert row.path_family == "official_other"
    assert row.request_payload_shape == "exact_login"
    assert row.payload_role == "login_submission"
    assert row.public_callsite == "unresolved"
    assert row.initiator_handle_login is True
    assert row.public_bundle_pin_drift is True
    assert row.request_role == "login_submission"
    encoded = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in ("fixture-private-dyna-wire-path", "fixture-private-site"):
        assert private_value not in encoded


@pytest.mark.parametrize(
    ("initiator", "post_data", "expected_role"),
    [
        # The handleLogin name without the exact login field set stays unresolved.
        ({"stack": {"callFrames": [drifted_frame()]}}, None, "unresolved"),
        # Exact login fields without a handleLogin frame stay unresolved.
        (
            {"stack": {"callFrames": [drifted_frame(name="request")]}},
            multipart_body(SPA_LOGIN_PAYLOAD),
            "unresolved",
        ),
        # A truncated initiator stack keeps the name fact but never the role.
        (
            {"stack": {"parentId": "fixture-private-parent", "callFrames": [drifted_frame()]}},
            multipart_body(SPA_LOGIN_PAYLOAD),
            "unresolved",
        ),
        # The body alone never carries a role without an initiator.
        (None, multipart_body(SPA_LOGIN_PAYLOAD), "unresolved"),
    ],
    ids=("name-without-fields", "fields-without-name", "truncated-stack", "no-initiator"),
)
def test_dyna_path_role_inference_stays_bounded_without_both_evidence(
    initiator: object,
    post_data: object,
    expected_role: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    event = request(
        url="https://www.korail.com/fixture-private-dyna-wire-path", post_data=post_data
    )
    if initiator is not None:
        event = with_initiator(event, initiator)
    owner.on_request_will_be_sent(event)
    row = owner.diagnostics()[0]
    assert row.request_role == expected_role
    assert row.initiator_completion_reason != "invalid_frame"


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (None, None),
        ({}, ()),
        (
            {"Content-Type": "multipart/form-data; boundary=fixture", "Referer": "fixture-private"},
            (),
        ),
        ({"M-Token": "fixtur...alue"}, ("m-token",)),
        ({"x-DynaPath-M-Token": "v", "m-token": "v2"}, ("m-token", "x-dynapath-m-token")),
        ({"m-token": None}, ("m-token",)),
    ],
    ids=(
        "uncaptured",
        "none-present",
        "allow-list-miss",
        "one-name",
        "family-both",
        "value-ignored",
    ),
)
def test_request_security_headers_retain_closed_allow_list_names_only(
    headers: object,
    expected: tuple[str, ...] | None,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(headers=headers))
    row = owner.diagnostics()[0]
    assert row.request_security_header_names == expected
    encoded = json.dumps(asdict(row)) + repr(vars(owner))
    for value in ("fixture-private-token-value", "multipart/form-data", "fixture-private"):
        assert value not in encoded


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (None, None),
        ({"Referer": "fixture-private"}, "missing"),
        ({"x-dynapath-deferred": "1764576000123"}, "numeric:1764576000123"),
        ({"X-DynaPath-Deferred": "0"}, "numeric:0"),
        ({"x-dynapath-deferred": "true"}, "opaque:4"),
        ({"x-dynapath-deferred": ""}, "opaque:0"),
        ({"x-dynapath-deferred": "1" * 21}, "opaque:21"),
        ({"x-dynapath-deferred": "fixture-private"}, "opaque:15"),
        ({"x-dynapath-deferred": None}, "opaque:unknown"),
    ],
    ids=(
        "uncaptured",
        "header-missing",
        "numeric-date",
        "numeric-zero",
        "flag-text",
        "empty",
        "too-long-digits",
        "opaque-token",
        "non-string-value",
    ),
)
def test_dynapath_deferred_request_header_keeps_only_closed_evidence(
    headers: object,
    expected: str | None,
) -> None:
    # Lead steering t_fe9a7c4b (t_81565dc5): the decoration header's real value is the
    # next rejection-analysis lever. Digits (the RE-proven date form) survive verbatim;
    # anything else is reduced to a length so no opaque token leaks.
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(headers=headers))
    row = owner.diagnostics()[0]
    assert row.request_dynapath_deferred == expected
    assert row.response_dynapath_deferred is None
    encoded = json.dumps(asdict(row)) + repr(vars(owner))
    assert "fixture-private" not in encoded


def test_dynapath_deferred_response_header_evidence_is_captured() -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request())
    event = response()
    params = event["params"]
    assert isinstance(params, dict)
    response_data = params["response"]
    assert isinstance(response_data, dict)
    response_data["headers"] = {
        "X-DynaPath-Deferred": "1764576000456",
        "Content-Type": "application/json",
    }
    owner.on_response_received(event)
    row = owner.diagnostics()[0]
    assert row.response_dynapath_deferred == "numeric:1764576000456"
    assert row.request_dynapath_deferred is None


@pytest.mark.parametrize(
    ("post_data", "expected_shape"),
    [
        ("fixture-private-opaque-wrapper-blob", "unknown_shape"),
        ("<wrapper>fixture-private-xml</wrapper>", "unknown_shape"),
        (
            (
                '--fixture-boundary\r\nContent-Disposition: form-data; name="payload";'
                ' filename="fixture-file.bin"\r\nContent-Type: application/octet-stream'
                "\r\n\r\nfixture-private-bytes\r\n--fixture-boundary--\r\n"
            ),
            "unknown_shape",
        ),
        ('{"broken":', "invalid"),
        ("", "invalid"),
        (
            '--not a boundary\r\nContent-Disposition: form-data; name="x"\r\n\r\nv'
            "\r\n--not a boundary--\r\n",
            "invalid",
        ),
    ],
    ids=(
        "opaque-token",
        "xml-like",
        "multipart-file-part",
        "broken-json",
        "empty",
        "invalid-boundary",
    ),
)
def test_unknown_body_grammar_is_separated_from_malformed_body(
    post_data: str,
    expected_shape: str,
) -> None:
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(request(post_data=post_data))
    row = owner.diagnostics()[0]
    assert row.payload_role == "unresolved"
    assert row.request_payload_shape == expected_shape
    encoded = json.dumps(asdict(row)) + repr(vars(owner))
    for value in ("fixture-private-opaque", "fixture-private-bytes", "fixture-file.bin"):
        assert value not in encoded


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            '{"dynaPathResultCode":"fixture-private-result","errCode":"macro_err1",'
            '"errEngMsg":"fixture-private-english","errMsg":"fixture-private-message",'
            '"globalFlag":"fixture-private-flag","requestId":"fixture-private-request"}',
            "protection",
        ),
        (
            '{"strResult":"SUCC","h_msg_cd":"IRZ000001",'
            '"hc14100En":{"strCustNo":"fixture-private-customer"}}',
            "accepted",
        ),
    ],
    ids=("macro-protection", "succ-on-unwrapped-wire"),
)
async def test_spa_multipart_login_body_alone_recognizes_the_login_response(
    body: str,
    expected: str,
) -> None:
    # Recognition must not depend on a pinned callsite or a legacy urlencoded transport:
    # the exact wire field set is enough to read the completed response of that request.
    owner = PydollLoginSubmission(10)
    owner.arm()
    owner.on_request_will_be_sent(
        with_initiator(
            request(
                url="https://www.korail.com/fixture-private-dyna-wire-path",
                post_data=multipart_body(SPA_LOGIN_PAYLOAD),
            ),
            {"stack": {"callFrames": [drifted_frame(name="request"), drifted_frame()]}},
        )
    )
    event = response()
    params = event["params"]
    assert isinstance(params, dict)
    response_data = params["response"]
    assert isinstance(response_data, dict)
    response_data["mimeType"] = "application/json; charset=utf-8"
    owner.on_response_received(event)
    owner.on_loading_finished(terminal())

    async def execute_command(command: dict[str, object]) -> object:
        assert command == {
            "method": "Network.getResponseBody",
            "params": {"requestId": "login-1"},
        }
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute_command) == expected
    row = owner.diagnostics()[0]
    if expected == "protection":
        assert row.response_err_codes == ("macro_err1",)
    else:
        assert row.response_err_codes == ()
    encoded = json.dumps(asdict(row))
    for value in (
        "fixture-private-english",
        "fixture-private-customer",
        "fixture-private-result",
    ):
        assert value not in encoded


def _json_response_event(
    request_id: str,
    url: str,
) -> dict[str, object]:
    event = response(request_id=request_id, url=url)
    params = event["params"]
    assert isinstance(params, dict)
    response_data = params["response"]
    assert isinstance(response_data, dict)
    response_data["mimeType"] = "application/json; charset=utf-8"
    return event


@pytest.mark.asyncio
async def test_confirmed_login_payload_selects_the_policy_row_among_degraded_transports() -> None:
    # t_4f4bb04c review round (option b, D1): without the CDP Debugger the
    # wrapper-routed bootstrap row degrades to ``unresolved`` and the role
    # exclusion can no longer remove it. Policy candidacy follows the confirmed
    # wire field set instead, so the one exact login payload row is selected and
    # its body stays readable while the degraded bootstrap row coexists.
    owner = PydollLoginSubmission(10)
    owner.arm()
    bootstrap_url = "https://www.korail.com/fixture-bootstrap-transport"
    owner.on_request_will_be_sent(
        request(
            "bootstrap",
            url=bootstrap_url,
            post_data=json.dumps({"stage": "key-exchange"}),
        )
    )
    owner.on_response_received(_json_response_event("bootstrap", bootstrap_url))
    owner.on_loading_finished(terminal("bootstrap"))
    login_url = "https://www.korail.com/fixture-wrapped-login-transport"
    owner.on_request_will_be_sent(
        request("login-1", url=login_url, post_data=json.dumps(LOGIN_PAYLOAD))
    )
    owner.on_response_received(_json_response_event("login-1", login_url))
    owner.on_loading_finished(terminal("login-1"))

    snapshot = owner.snapshot()
    assert snapshot.state == "completed"
    assert snapshot.safe_to_probe is True

    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": '{"errCode":"macro_err1"}', "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    assert len(commands) == 1
    params = commands[0]["params"]
    assert isinstance(params, dict)
    # The body read targets the confirmed login row, never the degraded bootstrap.
    assert params == {"requestId": "login-1"}


@pytest.mark.asyncio
async def test_bootstrap_only_corner_keeps_missing_semantics_and_skips_body_read() -> None:
    # t_4f4bb04c review round (option b, D2): only bootstrap transports arrive
    # (the degraded wrapper row included). Content-based candidacy keeps the
    # policy set empty, so the window retains the pre-debugger ``missing``
    # semantics: the snapshot never becomes probe-safe and no body is read.
    owner = PydollLoginSubmission(10)
    owner.arm()
    bootstrap_url = "https://www.korail.com/fixture-bootstrap-transport"
    owner.on_request_will_be_sent(
        request(
            "bootstrap",
            url=bootstrap_url,
            post_data=json.dumps({"stage": "key-exchange"}),
        )
    )
    owner.on_response_received(_json_response_event("bootstrap", bootstrap_url))
    owner.on_loading_finished(terminal("bootstrap"))

    snapshot = owner.snapshot()
    assert snapshot.state == "missing"
    assert snapshot.safe_to_probe is False

    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": "{}", "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "unavailable"
    assert commands == []


@pytest.mark.asyncio
async def test_two_confirmed_login_rows_stay_unavailable_without_body_read() -> None:
    # Ambiguity stays fail-closed under content-based candidacy: two exact
    # field-set rows select nothing, so the guard keeps the body unread even
    # though the snapshot transition itself still follows the confirmed rows.
    owner = PydollLoginSubmission(10)
    owner.arm()
    url = "https://www.korail.com/fixture-wrapped-login-transport"
    for request_id in ("login-1", "login-2"):
        owner.on_request_will_be_sent(
            request(request_id, url=url, post_data=json.dumps(LOGIN_PAYLOAD))
        )
        owner.on_response_received(_json_response_event(request_id, url))
        owner.on_loading_finished(terminal(request_id))

    assert owner.snapshot().state == "completed"
    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": "{}", "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "unavailable"
    assert commands == []


# --- GitHub issue #16: partial wire field sets must not deadlock the window ---
#
# The live Korail DynaPath login POST can reach the observer with a partial or
# extended wire field set instead of one of the closed exact sets (issue #16,
# reported against v1.5.18): the confirmed sequence stays empty, content-identity
# candidacy selected nothing, and the window deadlocked at ``missing`` until the
# driver ended the attempt with HTTP 503 stage=login_response. The fallback below
# restores the confirmation signal while keeping every fail-closed boundary.

PARTIAL_LOGIN_PAYLOAD = {
    "UserId": "fixture-private-account",
    "encUserPwd": "fixture-private-encrypted-password",
    "deviceId": "fixture-private-device",
}


def _finish_row(owner: PydollLoginSubmission, request_id: str, url: str) -> None:
    owner.on_response_received(_json_response_event(request_id, url))
    owner.on_loading_finished(terminal(request_id))


@pytest.mark.asyncio
async def test_partial_login_row_becomes_the_policy_candidate_when_no_exact_row_exists() -> None:
    # Issue #16 reproduction: the reporter's accepted=3 window — the public-key
    # bootstrap, the real login POST observed only as ``partial_login``, and one
    # unrelated POST. The fallback candidate completes the window and keeps its
    # response body readable, so the protection envelope is detected instead of
    # the window timing out as ``missing``.
    owner = PydollLoginSubmission(10)
    owner.arm()
    key_url = "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk"
    owner.on_request_will_be_sent(request("key", url=key_url, method="GET"))
    _finish_row(owner, "key", key_url)
    login_url = "https://www.korail.com/fixture-dyna-login-transport"
    owner.on_request_will_be_sent(
        request("login-1", url=login_url, post_data=json.dumps(PARTIAL_LOGIN_PAYLOAD))
    )
    _finish_row(owner, "login-1", login_url)
    other_url = "https://www.korail.com/fixture-unrelated-post"
    owner.on_request_will_be_sent(
        request("other-1", url=other_url, post_data=json.dumps({"ping": "fixture"}))
    )
    _finish_row(owner, "other-1", other_url)

    rows = owner.diagnostics()
    assert [row.request_payload_shape for row in rows] == [
        "absent",
        "partial_login",
        "unrelated",
    ]
    snapshot = owner.snapshot()
    assert snapshot.state == "completed"
    assert snapshot.safe_to_probe is True

    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": '{"errCode":"macro_err1"}', "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    assert len(commands) == 1
    params = commands[0]["params"]
    assert isinstance(params, dict)
    # The body read targets the fallback candidate, never the bootstrap or the
    # unrelated row.
    assert params == {"requestId": "login-1"}


@pytest.mark.asyncio
async def test_exact_login_row_takes_priority_over_partial_fallback_rows() -> None:
    # Issue #16 guard: while any exact field-set row is confirmed, candidacy
    # follows it alone — the fallback never competes with content identity.
    owner = PydollLoginSubmission(10)
    owner.arm()
    exact_url = "https://www.korail.com/fixture-exact-login-transport"
    owner.on_request_will_be_sent(
        request("login-exact", url=exact_url, post_data=json.dumps(LOGIN_PAYLOAD))
    )
    _finish_row(owner, "login-exact", exact_url)
    partial_url = "https://www.korail.com/fixture-partial-login-transport"
    owner.on_request_will_be_sent(
        request("login-partial", url=partial_url, post_data=json.dumps(PARTIAL_LOGIN_PAYLOAD))
    )
    _finish_row(owner, "login-partial", partial_url)

    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": '{"errCode":"macro_err1"}', "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    assert len(commands) == 1
    params = commands[0]["params"]
    assert isinstance(params, dict)
    assert params == {"requestId": "login-exact"}


@pytest.mark.asyncio
async def test_two_partial_login_rows_stay_unavailable_without_body_read() -> None:
    # Issue #16 guard: two fallback-shaped rows select nothing — the
    # single-candidate guard keeps the body unread even though the snapshot
    # transition itself follows the candidate rows (same contract as two
    # confirmed exact rows).
    owner = PydollLoginSubmission(10)
    owner.arm()
    url = "https://www.korail.com/fixture-partial-login-transport"
    for request_id in ("login-1", "login-2"):
        owner.on_request_will_be_sent(
            request(request_id, url=url, post_data=json.dumps(PARTIAL_LOGIN_PAYLOAD))
        )
        _finish_row(owner, request_id, url)

    assert owner.snapshot().state == "completed"
    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": "{}", "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "unavailable"
    assert commands == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_id", "url", "initiator"),
    [
        pytest.param(
            "bootstrap",
            "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk",
            None,
            id="bootstrap-role",
        ),
        pytest.param(
            "integration",
            "https://www.korail.com/ebizweb/integrate/srCheck.do",
            None,
            id="integration-check-role",
        ),
        pytest.param(
            "conflicting",
            "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk",
            {"stack": {"callFrames": [frame()]}},
            id="conflicting-role",
        ),
    ],
)
async def test_fallback_excludes_bootstrap_integration_and_conflicting_role_rows(
    request_id: str,
    url: str,
    initiator: object,
) -> None:
    # Issue #16 guard: the fallback candidates are limited to roles that can
    # still be a login submission (wrapper-degraded ``unresolved`` and the
    # legacy ``login_submission`` path). Bootstrap, integration-check and
    # conflicting-evidence rows keep their independent contracts and never
    # become the confirmation signal.
    owner = PydollLoginSubmission(10)
    owner.arm()
    event = request(request_id, url=url, post_data=json.dumps(PARTIAL_LOGIN_PAYLOAD))
    if initiator is not None:
        event = with_initiator(event, initiator)
    owner.on_request_will_be_sent(event)
    _finish_row(owner, request_id, url)

    row = owner.diagnostics()[0]
    assert row.request_payload_shape == "partial_login"
    expected_role = {
        "bootstrap": "login_bootstrap",
        "integration": "integration_check",
        "conflicting": "conflicting",
    }[request_id]
    assert row.request_role == expected_role
    assert owner.snapshot().state == "missing"
    assert owner.snapshot().safe_to_probe is False

    commands: list[dict[str, object]] = []

    async def execute(command: dict[str, object]) -> object:
        commands.append(command)
        return {"result": {"body": '{"errCode":"macro_err1"}', "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "unavailable"
    assert commands == []
