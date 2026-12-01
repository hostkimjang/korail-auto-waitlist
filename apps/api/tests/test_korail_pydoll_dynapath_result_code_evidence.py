"""Regression for retaining the DynaPath result code of login responses (t_808380fb).

The literal ``-8002`` never appeared as a server response field in any captured adapter
log; the only real evidence is the KORAIL popup text ``CODE : -8002`` (t_9a33e927). The
server-side-generation hypothesis can only be confirmed or dismissed once the raw
``dynaPathResultCode`` value of a login response survives in the adapter log. These tests
pin the retention policy offline: one closed token plus response metadata, the body itself
stays discarded, and every failure path keeps the login flow untouched.
"""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from rail_waitlist.korail_sidecar.pydoll.login_submission import (
    LOGIN_ERR_CODE_UNRECOGNIZED,
    PydollLoginSubmission,
    sanitized_dyna_path_result_code,
)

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


def request(*, post_data: object) -> dict[str, object]:
    return {
        "params": {
            "requestId": "login-1",
            "type": "XHR",
            "request": {
                "url": "https://www.korail.com/ebizweb/common/loginProcess",
                "method": "POST",
                "postData": post_data,
            },
        }
    }


def _completed_json_owner(*, recognized: bool = True) -> PydollLoginSubmission:
    owner = PydollLoginSubmission(10)
    owner.arm()
    post_data = json.dumps(LOGIN_PAYLOAD) if recognized else "{}"
    owner.on_request_will_be_sent(request(post_data=post_data))
    event: dict[str, object] = {
        "params": {
            "requestId": "login-1",
            "type": "XHR",
            "response": {
                "url": "https://www.korail.com/ebizweb/common/loginProcess",
                "status": 200,
                "mimeType": "application/json; charset=utf-8",
            },
        }
    }
    owner.on_response_received(event)
    owner.on_loading_finished({"params": {"requestId": "login-1", "encodedDataLength": 512}})
    return owner


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-8002", "-8002"),
        (-8002, "-8002"),
        (0, "0"),
        ("fixture-token-within-length", LOGIN_ERR_CODE_UNRECOGNIZED),
        ("0002", "0002"),
        ("123456", LOGIN_ERR_CODE_UNRECOGNIZED),
        ("free text code", LOGIN_ERR_CODE_UNRECOGNIZED),
        ("", LOGIN_ERR_CODE_UNRECOGNIZED),
        (True, LOGIN_ERR_CODE_UNRECOGNIZED),
        (False, LOGIN_ERR_CODE_UNRECOGNIZED),
        (3.5, LOGIN_ERR_CODE_UNRECOGNIZED),
        (None, LOGIN_ERR_CODE_UNRECOGNIZED),
        (["-8002"], LOGIN_ERR_CODE_UNRECOGNIZED),
    ],
)
def test_dyna_path_result_code_is_reduced_to_one_closed_token(
    value: object,
    expected: str,
) -> None:
    assert sanitized_dyna_path_result_code(value) == expected


@pytest.mark.asyncio
async def test_protection_body_retains_dyna_path_code_and_response_metadata() -> None:
    body = json.dumps(
        {
            "dynaPathResultCode": "-8002",
            "errCode": "macro_err1",
            "errMsg": "fixture-private-message",
            "requestId": "fixture-private-request",
        }
    )
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code == "-8002"
    assert row.response_body_length == len(body.encode("utf-8"))
    assert row.response_err_codes == ("macro_err1",)
    retained = json.dumps(asdict(row)) + repr(vars(owner))
    for private_value in ("fixture-private-message", "fixture-private-request"):
        assert private_value not in retained


@pytest.mark.asyncio
async def test_accepted_body_retains_dyna_path_code_regardless_of_outcome() -> None:
    body = json.dumps(
        {
            "dynaPathResultCode": "0",
            "strResult": "SUCC",
            "h_msg_cd": "IRZ000001",
            "hc14100En": {"strCustNo": "fixture-private-customer"},
        }
    )
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "accepted"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code == "0"
    assert row.response_body_length == len(body.encode("utf-8"))
    assert "fixture-private-customer" not in json.dumps(asdict(row)) + repr(vars(owner))


@pytest.mark.asyncio
async def test_body_without_dyna_path_field_keeps_none_and_parsed_length() -> None:
    body = json.dumps({"errCode": "macro_err1", "errMsg": "fixture-private-message"})
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code is None
    assert row.response_body_length == len(body.encode("utf-8"))
    assert "fixture-private-message" not in json.dumps(asdict(row)) + repr(vars(owner))


@pytest.mark.asyncio
async def test_free_text_dyna_path_value_is_never_retained() -> None:
    body = json.dumps(
        {
            "dynaPathResultCode": "fixture private english message with spaces",
            "errCode": "macro_err1",
        }
    )
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code == LOGIN_ERR_CODE_UNRECOGNIZED
    assert "fixture private english" not in json.dumps(asdict(row)) + repr(vars(owner))


@pytest.mark.asyncio
async def test_body_read_exception_keeps_retention_defaults_fail_closed() -> None:
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        raise RuntimeError("fixture CDP failure")

    assert await owner.classify_completed_response(execute) == "unavailable"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code is None
    assert row.response_body_length is None
    assert row.response_err_codes == ()


@pytest.mark.asyncio
async def test_retention_exception_preserves_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rail_waitlist.korail_sidecar.pydoll import login_submission

    def fail_to_retain(_value: object) -> str:
        raise RuntimeError("fixture evidence retention failure")

    monkeypatch.setattr(login_submission, "sanitized_dyna_path_result_code", fail_to_retain)
    body = json.dumps({"dynaPathResultCode": "-8002", "errCode": "macro_err1"})
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": body, "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "protection"
    row = owner.diagnostics()[0]
    assert row.response_err_codes == ("macro_err1",)
    assert row.response_dyna_path_result_code == "<unavailable>"
    assert row.response_body_length == len(body.encode("utf-8"))


@pytest.mark.asyncio
async def test_unparsed_body_keeps_length_none_so_absent_is_not_claimed() -> None:
    owner = _completed_json_owner()

    async def execute(_command: dict[str, object]) -> object:
        return {"result": {"body": "fixture-private-invalid-json", "base64Encoded": False}}

    assert await owner.classify_completed_response(execute) == "unavailable"
    row = owner.diagnostics()[0]
    assert row.response_dyna_path_result_code is None
    assert row.response_body_length is None
