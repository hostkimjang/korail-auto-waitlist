"""Card t_6af54778 contract pins: observability parsers, marker catalog, and docs.

Three layers, each one a regression guard for the next production login attempt
that has to double as discrimination material:

1. the pure parser/sanitizer contracts of ``login_click_observability`` —
   markers may only ever carry booleans, counts, and closed tokens;
2. the marker catalog document that operations reads after an attempt;
3. the documented admission-counter bypass notes at the two code sites and in
   OPERATIONS.md/CHECKLIST.md (P1-2 was decided as documentation, not wiring).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rail_waitlist.korail_sidecar.pydoll.login_click_observability import (
    CLICK_TARGET_PROBE_SCRIPT,
    CLICK_TARGET_REAIM_BUDGET_SECONDS,
    MODAL_DOM_PROBE_BUDGET_SECONDS,
    MODAL_DOM_PROBE_SCRIPT,
    MODAL_DOM_PROBE_TIMEOUT_MS,
    POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS,
    POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS,
    POST_CLICK_DOM_SNAPSHOT_SCRIPT,
    PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS,
    parse_click_target_probe,
    parse_modal_dom_probe,
    parse_post_click_dom_snapshot,
    sanitize_log_token,
)
from rail_waitlist.korail_sidecar.pydoll.login_screenshot_observability import (
    LOGIN_SCREENSHOT_BUDGET_SECONDS,
)

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parents[1]
MARKERS_DOC = REPO_ROOT / "docs" / "OBSERVABILITY_MARKERS.md"
OPERATIONS_DOC = REPO_ROOT / "docs" / "OPERATIONS.md"
CHECKLIST_DOC = REPO_ROOT / "CHECKLIST.md"
DRIVER_SRC = API_ROOT / "src" / "rail_waitlist" / "korail_sidecar" / "pydoll" / "login_driver.py"
HUMANIZATION_SRC = (
    API_ROOT / "src" / "rail_waitlist" / "korail_sidecar" / "pydoll" / "login_input_humanization.py"
)
HTTP_SRC = API_ROOT / "src" / "rail_waitlist" / "korail_sidecar" / "http.py"
CLIENT_SRC = API_ROOT / "src" / "rail_waitlist" / "korail_sidecar" / "client.py"


# The verification image mounts only the API source and tests, so the
# repository-level documents this contract reads are host-only; inside the
# container they skip instead of failing (the host run covers them).
requires_repo_docs = pytest.mark.skipif(
    not (MARKERS_DOC.exists() and OPERATIONS_DOC.exists() and CHECKLIST_DOC.exists()),
    reason="repository docs are not mounted in the API test image (host-only contract)",
)


def _shell(value: object) -> dict[str, object]:
    return {"result": {"result": {"value": value}}}


# --- parser contracts -------------------------------------------------------


def test_click_target_probe_parses_hit_and_empty_statuses() -> None:
    assert parse_click_target_probe(_shell({"status": "hit"})) == ("hit", "-", "-")
    assert parse_click_target_probe(_shell({"status": "empty"})) == (
        "empty",
        "none",
        "none",
    )


def test_click_target_probe_sanitizes_blocker_identifiers() -> None:
    assert parse_click_target_probe(
        _shell({"status": "blocked", "tag": "Span", "id": "consent-overlay"})
    ) == ("blocked", "span", "consent-overlay")
    # Free-form id text collapses to the closed ``other`` token; a missing tag
    # reads as ``none``. Values never survive into the tuple.
    assert parse_click_target_probe(
        _shell({"status": "blocked", "tag": None, "id": "Ov Two! 9"})
    ) == ("blocked", "none", "other")


def test_click_target_probe_unreadable_shapes_return_none() -> None:
    assert parse_click_target_probe(None) is None
    assert parse_click_target_probe("not-a-mapping") is None
    assert parse_click_target_probe(_shell(None)) is None
    assert parse_click_target_probe(_shell({"status": "weird"})) is None
    assert parse_click_target_probe(_shell({"status": "blocked"})) == (
        "blocked",
        "none",
        "none",
    )


def test_sanitize_log_token_contract() -> None:
    assert sanitize_log_token(None) == "none"
    assert sanitize_log_token(7) == "none"
    assert sanitize_log_token("") == "other"
    assert sanitize_log_token("INPUT") == "input"
    assert sanitize_log_token("a" * 40) == "a" * 40
    assert sanitize_log_token("a" * 41) == "other"
    assert sanitize_log_token("has space") == "other"
    assert sanitize_log_token("한글") == "other"


def test_snapshot_parser_is_strict_about_booleans() -> None:
    parsed = parse_post_click_dom_snapshot(
        _shell(
            {
                "form_present": True,
                "error_text_present": False,
                "dialog_present": False,
                "overlay_present": True,
                "active_element_tag": "Body",
            }
        )
    )
    assert parsed == {
        "form_present": True,
        "error_text_present": False,
        "dialog_present": False,
        "overlay_present": True,
        "active_element_tag": "body",
    }
    # A null active element is readable ("none"), everything else must be a
    # real boolean or the snapshot reads as unreadable drift.
    assert (
        parse_post_click_dom_snapshot(
            _shell(
                {
                    "form_present": False,
                    "error_text_present": True,
                    "dialog_present": True,
                    "overlay_present": False,
                    "active_element_tag": None,
                }
            )
        )
        is not None
    )
    for bad_flag in ("true", 1, None, []):
        assert (
            parse_post_click_dom_snapshot(
                _shell(
                    {
                        "form_present": bad_flag,
                        "error_text_present": False,
                        "dialog_present": False,
                        "overlay_present": False,
                        "active_element_tag": "input",
                    }
                )
            )
            is None
        ), bad_flag
    # Missing keys are drift too.
    assert parse_post_click_dom_snapshot(_shell({"form_present": True})) is None
    assert parse_post_click_dom_snapshot(None) is None


def test_probe_scripts_keep_the_non_sensitive_shape() -> None:
    # The click-target probe never touches field values; the snapshot script
    # reads structure only (its ``password`` mention is the input selector,
    # not a value read) and neither script touches storage or the URL bar.
    # Card t_a089ede3: the modal probe scans modal text inside the page and
    # returns closed tokens only — same shape discipline, no value reads.
    assert "password" not in CLICK_TARGET_PROBE_SCRIPT.lower()
    assert "password" not in MODAL_DOM_PROBE_SCRIPT.lower()
    for script in (
        CLICK_TARGET_PROBE_SCRIPT,
        POST_CLICK_DOM_SNAPSHOT_SCRIPT,
        MODAL_DOM_PROBE_SCRIPT,
    ):
        assert "localStorage" not in script
        assert "location." not in script
    assert POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS > 0
    assert "elementFromPoint" in CLICK_TARGET_PROBE_SCRIPT


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"modal_present": True, "modal_family": "guidance", "code_class": "err_8003"},
            {"modal_present": True, "modal_family": "guidance", "code_class": "err_8003"},
        ),
        (
            {"modal_present": False, "modal_family": "none", "code_class": "none"},
            {"modal_present": False, "modal_family": "none", "code_class": "none"},
        ),
        (
            {"modal_present": True, "modal_family": "dialog", "code_class": "none"},
            {"modal_present": True, "modal_family": "dialog", "code_class": "none"},
        ),
    ],
)
def test_modal_probe_parses_closed_vocabulary(
    payload: dict[str, object], expected: dict[str, object]
) -> None:
    # Card t_a089ede3 (B3): the failure-time modal marker reads booleans and
    # closed tokens only — every catalogued combination round-trips unchanged.
    assert parse_modal_dom_probe(_shell(payload)) == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"modal_present": "true", "modal_family": "guidance", "code_class": "err_8003"},
        {"modal_present": 1, "modal_family": "guidance", "code_class": "err_8003"},
        {"modal_present": True, "modal_family": "emergpop", "code_class": "err_8003"},
        {"modal_present": True, "modal_family": "guidance", "code_class": "-8003"},
        {"modal_present": True, "modal_family": "guidance"},
        {"modal_family": "guidance", "code_class": "none"},
        {"modal_present": True, "modal_family": "guidance", "code_class": "none", "text": "raw"},
        # An absent modal must not carry family or code evidence (drift guard).
        {"modal_present": False, "modal_family": "guidance", "code_class": "none"},
        {"modal_present": False, "modal_family": "none", "code_class": "err_8003"},
    ],
)
def test_modal_probe_rejects_shape_and_token_drift(payload: dict[str, object]) -> None:
    assert parse_modal_dom_probe(_shell(payload)) is None


@pytest.mark.parametrize("result", [None, "not-a-mapping", _shell(None), _shell([1])])
def test_modal_probe_unreadable_shell_returns_none(result: object) -> None:
    assert parse_modal_dom_probe(result) is None


def test_modal_probe_budget_cap_is_enforced() -> None:
    # Card t_a089ede3: the failure-time probe is evidence, never a blocker —
    # the caller-side cap keeps a wedged renderer off the failure observation
    # inside the same review discipline as the post-click snapshot.
    assert 0 < MODAL_DOM_PROBE_BUDGET_SECONDS <= 3.0
    assert MODAL_DOM_PROBE_BUDGET_SECONDS * 1000 > MODAL_DOM_PROBE_TIMEOUT_MS


# --- documentation and source contracts -------------------------------------


@requires_repo_docs
def test_marker_catalog_documents_every_emitted_marker() -> None:
    text = MARKERS_DOC.read_text(encoding="utf-8")
    for needle in (
        "click target check result=hit",
        "click target missed",
        "click target probe skipped",
        # Review round 1 tokens: the closed re-aim outcome vocabulary
        # and the budget-cap demotion variant must both stay cataloged.
        "reaim_outcome",
        "reason=timeout",
        "pre-click value attestation",
        "post-click DOM snapshot",
        "provider_sidecar_request_",
        # Discrimination material for the t_7359451a timeline branches.
        "t_7359451a",
        "H-A(b)",
        "H-B",
        "H-C",
        "H-D",
        "H-E",
        # P0-2 defers to the 계측① implementation; firing stays approval-gated.
        "P0-2",
        "login_submission_raw_capture",
        "98e7b2d",
        "사용자 승인",
        # Round 2 evidence screenshots: gate switch, closed moment vocabulary,
        # artifact naming and the harness-first rollout must stay cataloged.
        "KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION",
        "login-observation-",
        "pre_input",
        "post_click",
        "give_up",
        "별도 승인",
        # Card t_e12aa556 (review round 3): the re-aim/re-attestation budgets
        # and the strict verdict split stay cataloged where ops reads them.
        "CLICK_TARGET_REAIM_BUDGET_SECONDS",
        "PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS",
        # Card t_a089ede3 (B3): the failure-time modal marker and its alpha/β
        # discrimination join rule stay cataloged where ops reads them.
        "KORAIL login modal observation",
        "modal_family",
        "code_class",
        "모달 경로",
        "와이어 무음",
        "t_a089ede3",
    ):
        assert needle in text, needle


@requires_repo_docs
def test_catalog_secret_contract_and_narrative_style_are_pinned() -> None:
    text = MARKERS_DOC.read_text(encoding="utf-8")
    # Review round 1 (item 5b): the attestation JS compares the field value
    # INSIDE the CDP call and returns only a boolean — the contract must say
    # the value is never returned or recorded, not that it is never read.
    assert "값을 반환·기록하지 않음" in text
    assert "값은 읽지 않음" not in text
    # Review round 1 (item 5d): no 클럭 typo and one narrative ending (~다):
    # the formal ~니다 endings were unified away.
    assert "클럭" not in text
    for formal in ("입니다", "닙니다", "합니다"):
        assert formal not in text, formal


@requires_repo_docs
def test_operations_documents_no_access_log_and_counter_bypass_reading() -> None:
    text = OPERATIONS_DOC.read_text(encoding="utf-8")
    assert "--no-access-log" in text
    # Round 2: the observation-switch env name must stay documented where ops reads.
    assert "KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION" in text
    assert "Caddy" in text
    assert "OBSERVABILITY_MARKERS.md" in text
    assert "P1-2" in text
    assert "provider_sidecar_request_started" in text


@requires_repo_docs
def test_checklist_carries_the_card_entry_and_followup() -> None:
    text = CHECKLIST_DOC.read_text(encoding="utf-8")
    assert "t_6af54778" in text
    assert "OBSERVABILITY_MARKERS.md" in text
    # Review round 1 (item 5c): 억제 위험, not the 억측 typo.
    assert "억측" not in text
    assert "쿨다운 억제 위험" in text
    # Round 2: the screenshot-observation gate must carry a checklist line.
    assert "스크린샷 관측" in text


@requires_repo_docs
def test_screenshot_rollout_docs_keep_real_account_pixels_out() -> None:
    for path in (MARKERS_DOC, OPERATIONS_DOC, CHECKLIST_DOC):
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "이미지 픽셀에 로그인 식별자" in text, path
        assert "실계정 스크린샷은 켜지 않는다" in text, path


def test_screenshot_observation_budget_stays_bounded() -> None:
    # Round 2: shots are evidence, never a blocker — the cap keeps a wedged
    # renderer off the login critical path inside review discipline.
    assert 0 < LOGIN_SCREENSHOT_BUDGET_SECONDS <= 3.0


def test_snapshot_budget_covers_delay_and_stays_small() -> None:
    # Review round 1 (item 1): the caller-side cap wraps the evidence delay
    # plus the evaluate and stays inside the ~2-3s total the review asked
    # for — it must never grow toward the vendor-internal wait (~60s) or
    # toward the owner window budget it is meant to protect.
    assert POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS > POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS
    assert POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS <= POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS + 3


def test_reaim_and_revalidation_budgets_stay_bounded() -> None:
    # Card t_e12aa556 (review round 3): the re-aim's new observation calls and
    # the passive value re-attestation each get a caller-side cap so a hung
    # renderer cannot hold the click behind observation. Both stay far below
    # the vendor-internal ~60s response wait and inside the window they
    # protect; expiry demotes to the existing fail-open tokens (or to
    # ``result=error`` for the attestation), never to a submission refusal.
    assert 0 < CLICK_TARGET_REAIM_BUDGET_SECONDS <= 3.0
    assert 0 < PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS <= 3.0


def test_admission_bypass_comments_exist_at_both_code_sites() -> None:
    driver_text = DRIVER_SRC.read_text(encoding="utf-8")
    http_text = HTTP_SRC.read_text(encoding="utf-8")
    humanization_text = HUMANIZATION_SRC.read_text(encoding="utf-8")
    client_text = CLIENT_SRC.read_text(encoding="utf-8")
    assert "DOCUMENTED BYPASS" in driver_text
    assert "t_6af54778 (P1-2)" in http_text
    assert http_text.count("t_6af54778 (P1-2)") == 2
    # The instrumentation-only contract is stated where the probes live.
    assert "t_6af54778 (P0-1)" in humanization_text
    assert "t_6af54778 (P2-2)" in client_text
