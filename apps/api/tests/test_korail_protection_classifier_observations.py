"""Offline regression of the protection classifiers against captured -8002 observations.

Fixtures reproduce the exact text captured during the 2026-11-25..30 protection-halt
observations (adapter file log ``services/railwait/logs/korail-browser-adapter/`` and the
two login-protection screenshots). Per-session request identifiers are replaced with a
placeholder; the classifier must not depend on them. No provider traffic is involved.
"""

from __future__ import annotations

from rail_waitlist.korail_sidecar.browser_protection import (
    GENERIC_PROTECTION_TRIGGERS,
    normalize_replay_protection_trigger,
    protection_trigger_from_replay_text,
    protection_trigger_from_text,
)
from rail_waitlist.korail_sidecar.pydoll.page_contracts import (
    PydollPageSnapshot,
    PydollSeatBox,
    PydollTrainRow,
)
from rail_waitlist.korail_sidecar.pydoll.page_safety import (
    PydollProtectionBlock,
    classify_pydoll_page_block,
)
from rail_waitlist.official_rail_identity import contains_protection_marker
from rail_waitlist.watch_management.provider_failure_policy import classify_provider_failure

# Verbatim KORAIL 안내 메시지 popup captured in login-protection-20261130-*.png.
# The ID value is a per-session provider request id and is replaced with a placeholder.
CAPTURED_PROTECTION_DIALOG = (
    "매크로, 개발자도구 등 미허가 도구 사용 시 이용이 제한될 수 있습니다.\n"
    "원활한 서비스를 위해 안전한 환경에서 이용해 주시기 바랍니다.\n"
    "정상적인 환경임에도 이용이 제한되는 경우 완전히 종료한 후 다시 실행해 주시기 바랍니다.\n"
    "CODE : -8002\n"
    "ID : <provider-request-id>"
)
# The same dialog as printed in the adapter log (a second screenshot of the same halt).
CAPTURED_PROTECTION_DIALOG_ALT = CAPTURED_PROTECTION_DIALOG.replace(
    "<provider-request-id>", "1a5a9fe1-0c14-e033-2bc7-e22fdfle7cf04"
)
# Verbatim adapter log line for one observed halt. Its ``marker_code_8002`` token is the
# local label; the only provider-sourced value in it is the ``macro_err1`` errCode tuple.
CAPTURED_ADAPTER_LOG_LINE = (
    "KORAIL login protection response stage=authenticate trigger=marker_code_8002 "
    "response_auth_outcome=protection login_err_codes=('macro_err1',)"
)
# Business JSON verdict shape pinned by the observation diagnostics (errCode only).
CAPTURED_LOGIN_RESPONSE_JSON = '{"errCode": "macro_err1", "errMsg": "<redacted>"}'


def _result_row() -> PydollTrainRow:
    return PydollTrainRow(
        kind_text="KTX",
        train_number="001",
        route_text="서울 → 부산",
        seats=(PydollSeatBox(text="59,800", classes=frozenset()),),
        full_text="KTX 001 서울 → 부산",
    )


def test_captured_dialog_classifies_as_marker_code_8002() -> None:
    for text in (CAPTURED_PROTECTION_DIALOG, CAPTURED_PROTECTION_DIALOG_ALT):
        assert protection_trigger_from_text(text) == "marker_code_8002"
        assert protection_trigger_from_replay_text(text) == "marker_code_8002"
        assert contains_protection_marker(text) is True


def test_captured_dialog_blocks_page_even_with_result_rows() -> None:
    # marker_code_8002 is not a generic trigger, so the fail-closed page guard blocks
    # it regardless of rendered result rows or dedicated protection surfaces.
    block = classify_pydoll_page_block(
        PydollPageSnapshot(body_text=CAPTURED_PROTECTION_DIALOG, rows=(_result_row(),))
    )
    assert block == PydollProtectionBlock("marker_code_8002")
    block_no_rows = classify_pydoll_page_block(
        PydollPageSnapshot(body_text=CAPTURED_PROTECTION_DIALOG, rows=())
    )
    assert block_no_rows == PydollProtectionBlock("marker_code_8002")


def test_captured_dialog_code_line_alone_still_classifies() -> None:
    # Removing the CODE line downgrades the dialog to the generic 미허가 도구 marker,
    # which is the only capture-independent proof that the numeric line drives the
    # marker_code_8002 verdict on the captured text.
    without_code = CAPTURED_PROTECTION_DIALOG.replace("CODE : -8002\n", "")
    assert protection_trigger_from_text(without_code) == "marker_unauthorized_tool"
    assert "미허가" in without_code
    assert "marker_unauthorized_tool" in GENERIC_PROTECTION_TRIGGERS


def test_adapter_log_line_is_classified_by_provider_sourced_value_only() -> None:
    # ``marker_code_8002`` in the log line does not match the code pattern (the
    # underscore between ``code`` and the digits breaks it), so the page-text
    # classifier keys the line on the provider-sourced macro_err1 tuple alone.
    assert protection_trigger_from_text(CAPTURED_ADAPTER_LOG_LINE) == "marker_macro_err1"


def test_replay_classifier_re_triggers_on_our_own_local_label_token() -> None:
    # Offline replay finding: the replay pattern ``(?<!\\d)-?8002(?!\\d)`` accepts an
    # underscore as the non-digit boundary, so feeding text that already carries the
    # local label ``marker_code_8002`` re-triggers marker_code_8002 from our own label,
    # not from a provider value. The replay classifier is therefore only sound over
    # raw structured business-response bodies, never over sanitized adapter logs.
    assert protection_trigger_from_replay_text(CAPTURED_ADAPTER_LOG_LINE) == "marker_code_8002"
    assert protection_trigger_from_replay_text("trigger=marker_code_8002") == "marker_code_8002"


def test_business_json_verdict_classifies_as_macro_err1() -> None:
    assert protection_trigger_from_text(CAPTURED_LOGIN_RESPONSE_JSON) == "marker_macro_err1"
    assert protection_trigger_from_replay_text(CAPTURED_LOGIN_RESPONSE_JSON) == "marker_macro_err1"
    assert normalize_replay_protection_trigger("code_8002") == "marker_code_8002"
    assert normalize_replay_protection_trigger("macro_err") == "marker_macro_err1"


def test_unrelated_8002_substrings_do_not_trigger_the_page_text_classifier() -> None:
    # Port numbers and timestamps in adapter noise must not be protection evidence
    # for the page-text classifier (verified against observed log lines).
    assert protection_trigger_from_text('172.18.0.10:38002 - "GET /v1/session-state" 200') is None
    assert protection_trigger_from_text("2026-11-30T09:36:03.780025+00:00") is None


def test_bare_8002_without_code_label_is_a_known_text_classifier_gap() -> None:
    # Documented limitation pinned as a regression: the page-text classifier requires a
    # ``code`` label, so a dialog rendering the number without it would be missed,
    # while the replay classifier (bounded to structured business text) would catch it.
    assert protection_trigger_from_text("요금 8002 원") is None
    assert protection_trigger_from_replay_text("요금 8002 원") == "marker_code_8002"


def test_policy_classifies_both_captured_tokens_as_protection() -> None:
    for token in ("-8002", "macro_err1"):
        result = classify_provider_failure(token)
        assert result.reason == "provider_block_or_challenge"
        assert result.requires_manual_resume is True
        assert result.official_handoff_required is True
