"""로그인 제출 전송 경로 언랩 계약 (카드 t_879c514e).

제출이 ``open()`` 뒤에서 정체하던 결함을 복구하는 ``login_transport_unwrap`` 모듈과 그 배선을
고정한다. 메커니즘 귀속 정정(t_b10d1ab6 해부): 기존 기록의 "BotManager 에이전트가 POST를
XHR send 계층에서 보류"는 현세대 기준 반증 — 에이전트 send 래퍼는 전 분기 네이티브 1회 수렴
(fail-open)이고 -8003 판정 지점은 서버이며, 관측상 두 분기 갈라짐은 관측 계층(옵저버의
비동기 기원 스택 조건 XHR 드롭) 사각지대다.
하네스 실측(v5~v9, 격리 컨테이너)이 근거이며, 이 테스트는 페이지 스크립트 원천·분류
·fail-open·와이어링 순서·컴포즈 패스스루를 계약으로 보호한다. 실제 철도 계정·운영
서비스는 쓰지 않는다.
"""

from __future__ import annotations

import inspect
import logging
import re
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

import rail_waitlist.korail_pydoll_browser as browser_module
import rail_waitlist.korail_sidecar.runtime as runtime_module
from rail_waitlist.korail_sidecar.pydoll.login_driver import PydollLoginDomDriver
from rail_waitlist.korail_sidecar.pydoll.login_transport_unwrap import (
    _UNWRAP_ERROR_TOKENS,
    TRANSPORT_UNWRAP_SCRIPT_SOURCE,
    classify_unwrap_result,
    decode_script_envelope,
    unwrap_vendor_transport,
)


def _test_logger() -> logging.Logger:
    return logging.getLogger("test.login_transport_unwrap")


def _envelope(value: Any) -> dict[str, Any]:
    """pydoll의 원시 Runtime.evaluate 응답 형태를 조립한다."""

    return {"result": {"result": {"value": value}}}


# --- 페이지 스크립트 원천 계약 -------------------------------------------------


def test_script_source_restores_xhr_open_and_send_but_preserves_fetch() -> None:
    source = TRANSPORT_UNWRAP_SCRIPT_SOURCE
    assert "railwait-clean-frame" in source
    assert "XMLHttpRequest.prototype.open = iOpen;" in source
    assert "XMLHttpRequest.prototype.send = iSend;" in source
    # 로그인 계열은 XHR만 사용한다 — 교차 레짐 fetch 대입은 Response 레짐
    # 불일치 위험이 있으므로 의도적으로 보존(대입 없음)한다.
    assert ".fetch =" not in source
    # 항등 검증 프로브가 있어야만 restored=true가 된다.
    assert "x.open === iOpen" in source
    assert "x.send === iSend" in source


def test_script_source_guards_send_in_the_realm_check() -> None:
    # 카드 t_879c514e 리뷰 라운드 1 결함③: 병적 레짐(send가 undefined)에서 대입
    # 후 프로브가 undefined === undefined 위양성으로 restored=true를 낼 수 있으므로
    # 레짐 검증 가드가 open과 send를 함께 검사해야 한다.
    source = TRANSPORT_UNWRAP_SCRIPT_SOURCE
    realm_check = source[
        source.index("const w = f.contentWindow;") : source.index("'iframe_realm_missing'")
    ]
    assert "typeof w.XMLHttpRequest.prototype.open !== 'function'" in realm_check
    assert "typeof w.XMLHttpRequest.prototype.send !== 'function'" in realm_check


def test_script_error_tokens_are_a_proper_subset_of_the_closed_vocabulary() -> None:
    tokens = set(re.findall(r"out\.error = '([a-z_]+)'", TRANSPORT_UNWRAP_SCRIPT_SOURCE))
    # 로그로 나갈 수 있는 모든 토큰은 닫힌 어휘 안에 있어야 한다(무한 텍스트 금지).
    # 페이지 스크립트가 내는 토큰은 그 진부분집합이고, 어휘와의 차이는 분류기가
    # 로컬에서 만드는 유일한 원소(script_envelope_unexpected)여야 한다.
    assert tokens < set(_UNWRAP_ERROR_TOKENS)
    assert set(_UNWRAP_ERROR_TOKENS) - tokens == {"script_envelope_unexpected"}


def test_script_source_carries_no_urls_or_credentials() -> None:
    lowered = TRANSPORT_UNWRAP_SCRIPT_SOURCE.lower()
    # XMLHttpRequest 부분일치와 구분해 스킴 형태만 검사한다.
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "korail" not in lowered
    assert "password" not in lowered


# --- 컴포즈 패스스루 계약(킬스위치 전달선) ----------------------------------------


def test_compose_forwards_the_unwrap_kill_switch_to_the_adapter() -> None:
    # 카드 t_879c514e 리뷰 라운드 1 결함①: compose*.yml에 env_file이 없으므로
    # 킬스위치는 어댑터 environment 블록의 명시 패스스루 줄로만 전달된다.
    # t_c20a47ed부터 패스스루 기본값도 false다(킬스위치 OFF 병합).
    repo_root = Path(__file__).resolve().parents[3]
    compose = (repo_root / "compose.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
    adapter_section = compose.split("\n  korail-browser-adapter:\n", 1)[1]
    assert (
        "KORAIL_LOGIN_UNWRAP_TRANSPORT: ${KORAIL_LOGIN_UNWRAP_TRANSPORT:-false}" in adapter_section
    )
    example = (repo_root / ".env.example").read_text(encoding="utf-8")
    assert "KORAIL_LOGIN_UNWRAP_TRANSPORT" in example


# --- envelope 복호화·분류 계약 -------------------------------------------------


def test_decode_envelope_extracts_nested_value() -> None:
    assert decode_script_envelope(_envelope({"restored": True})) == {"restored": True}


@pytest.mark.parametrize(
    "response",
    [None, "text", {}, {"result": "x"}, {"result": {"result": "x"}}, {"result": {"result": []}}],
)
def test_decode_envelope_degrades_to_none_on_unexpected_shapes(response: object) -> None:
    assert decode_script_envelope(response) is None


def test_classify_accepts_only_exact_restored_true() -> None:
    assert classify_unwrap_result({"restored": True}) == (True, None)
    assert classify_unwrap_result({"restored": "true"}) == (False, "verify_failed")
    assert classify_unwrap_result({"restored": 1}) == (False, "verify_failed")


def test_classify_keeps_closed_error_token_and_sanitizes_unknown_text() -> None:
    assert classify_unwrap_result({"restored": False, "error": "iframe_realm_missing"}) == (
        False,
        "iframe_realm_missing",
    )
    # 닫힌 토큰이 아닌 페이지 텍스트는 로그에 싣지 않고 일반 토큰으로 강등한다.
    restored, token = classify_unwrap_result({"restored": False, "error": "<b>동적 오류 본문</b>"})
    assert restored is False
    assert token == "verify_failed"


def test_classify_non_mapping_is_unexpected_envelope() -> None:
    assert classify_unwrap_result(None) == (False, "script_envelope_unexpected")
    assert classify_unwrap_result(["restored"]) == (False, "script_envelope_unexpected")


# --- 실행 계약(fail-open·비밀값·단일 호출) ---------------------------------------


async def test_unwrap_reports_restored_with_single_secret_free_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    execute_script = AsyncMock(
        return_value=_envelope({"restored": True, "verified": {"open": True, "send": True}}),
    )
    caplog.set_level("INFO")
    restored = await unwrap_vendor_transport(execute_script, event_logger=_test_logger())
    assert restored is True
    execute_script.assert_awaited_once()
    awaited = execute_script.await_args
    assert awaited is not None
    kwargs = awaited.kwargs
    assert kwargs["return_by_value"] is True
    assert kwargs["await_promise"] is False
    assert kwargs["timeout"] <= 5000
    lines = [
        record.getMessage()
        for record in caplog.records
        if "transport unwrap" in record.getMessage()
    ]
    assert len(lines) == 1
    assert "outcome=restored" in lines[0]


async def test_unwrap_fail_open_on_script_exception(caplog: pytest.LogCaptureFixture) -> None:
    execute_script = AsyncMock(side_effect=RuntimeError("session gone"))
    caplog.set_level("INFO")
    restored = await unwrap_vendor_transport(execute_script, event_logger=_test_logger())
    # 예외는 로그인 경로로 전파되지 않고 로그 토큰으로만 남는다.
    assert restored is False
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert "outcome=script_error" in joined
    assert "error_type=RuntimeError" in joined


async def test_unwrap_fail_open_on_unexpected_envelope() -> None:
    execute_script = AsyncMock(return_value="not-an-envelope")
    restored = await unwrap_vendor_transport(execute_script, event_logger=_test_logger())
    assert restored is False


async def test_unwrap_log_never_carries_unbounded_page_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    hostile = {"restored": False, "error": "SECRET-FREE-CHECK-" + "x" * 500}
    execute_script = AsyncMock(return_value=_envelope(hostile))
    caplog.set_level("INFO")
    restored = await unwrap_vendor_transport(execute_script, event_logger=_test_logger())
    assert restored is False
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert "SECRET-FREE-CHECK" not in joined


class _RaisingLogger:
    """로거 인프라가 예외를 내는 상황을 흉내낸다(fail-open 계약 검증용)."""

    def __init__(self) -> None:
        self.calls = 0

    def _record(self) -> None:
        self.calls += 1
        raise RuntimeError("logging handler gone")

    def info(self, *args: object, **kwargs: object) -> None:
        self._record()

    def warning(self, *args: object, **kwargs: object) -> None:
        self._record()


async def test_unwrap_survives_a_failing_logging_handler() -> None:
    # 카드 t_879c514e 리뷰 라운드 1 nit (c): 로거 예외가 로그인 경로로 새지
    # 않는다 — 성공·실패 양 결과 경로에서 격리를 확인한다.
    raising = _RaisingLogger()
    ok = AsyncMock(return_value=_envelope({"restored": True}))
    assert await unwrap_vendor_transport(ok, event_logger=cast(logging.Logger, raising)) is True
    broken = AsyncMock(side_effect=RuntimeError("session gone"))
    assert (
        await unwrap_vendor_transport(broken, event_logger=cast(logging.Logger, raising)) is False
    )
    assert raising.calls == 2


# --- 와이어링 계약(드라이버·세션·합성 루트) --------------------------------------


def test_login_driver_default_is_off_and_unwrap_runs_before_observation() -> None:
    parameters = inspect.signature(PydollLoginDomDriver.__init__).parameters
    assert "login_transport_unwrap" in parameters
    assert parameters["login_transport_unwrap"].default is False

    source = inspect.getsource(PydollLoginDomDriver.submit_login_form)
    guard_at = source.index("if self._login_transport_unwrap:")
    call_at = source.index("unwrap_vendor_transport(")
    diag_at = source.index('_diag_stack_stealth("pre_submit")')
    observe_at = source.index("self._observe_submission()")
    # 언랩은 pre_submit 진단 뒤·제출 관찰 앞에서, 플래그 가드 안에 있어야 한다.
    assert diag_at < guard_at < call_at < observe_at
    assert source.count("unwrap_vendor_transport(") == 1


def test_session_and_composition_root_thread_the_flag() -> None:
    session_parameters = inspect.signature(browser_module._PydollSession.__init__).parameters
    assert session_parameters["login_transport_unwrap"].default is False
    client_parameters = inspect.signature(
        browser_module.PydollKorailBrowserClient.__init__,
    ).parameters
    assert client_parameters["login_transport_unwrap"].default is False

    browser_source = inspect.getsource(browser_module)
    # 드라이버 생성 배선이 존재한다(플래그→드라이버 kwarg).
    driver_wiring = (
        "credential_input=self._credential_input,\n"
        "            login_transport_unwrap=login_transport_unwrap,"
    )
    assert driver_wiring in browser_source

    runtime_source = inspect.getsource(runtime_module)
    # 합성 루트는 기본 꺼짐으로 플래그를 읽는다(운영 기본값 계약 — t_c20a47ed에서 반전).
    assert 'boolean_setting("KORAIL_LOGIN_UNWRAP_TRANSPORT", False)' in runtime_source
