from __future__ import annotations

import pytest

from rail_waitlist.korail_sidecar.chromium_launch import (
    chromium_sandbox_arguments,
    isolated_test_chromium_arguments,
)


@pytest.fixture(autouse=True)
def no_sandbox_opt_in_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_DISABLE_SANDBOX", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", raising=False)


def test_chromium_sandbox_stays_enabled_without_any_opt_in() -> None:
    """The headful "unsupported flag" banner is a JS-observable viewport signal.

    So the default launch must never carry ``--no-sandbox``; only an exact ``true``
    opt-in adds it (t_cc134dc3).
    """

    assert isolated_test_chromium_arguments() == ()


@pytest.mark.parametrize("value", ["", "false", "1", "yes"])
def test_operator_opt_in_requires_the_exact_true_value(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", value)

    assert isolated_test_chromium_arguments() == ()


def test_operator_can_disable_the_chromium_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", "true")

    assert isolated_test_chromium_arguments() == ("--no-sandbox",)


@pytest.mark.parametrize("value", ["", "false", "1", "yes"])
def test_chromium_sandbox_remains_enabled_without_exact_test_opt_in(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", value)

    assert isolated_test_chromium_arguments() == ()


def test_isolated_browser_test_can_disable_chromium_sandbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", "true")

    assert isolated_test_chromium_arguments() == ("--no-sandbox",)


@pytest.mark.parametrize("value", ["", "false", "1", "yes"])
def test_production_launch_keeps_the_sandbox_without_exact_opt_in(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    # KORAIL's -8002 macro rejection treats --no-sandbox as an automation signal
    # (2026-11-30 same-account A/B), so no production launch may add it implicitly.
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", value)
    monkeypatch.delenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", raising=False)

    assert chromium_sandbox_arguments() == ()


def test_production_launch_adds_no_sandbox_only_for_exact_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", " TRUE ")
    monkeypatch.delenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", raising=False)

    assert chromium_sandbox_arguments() == ("--no-sandbox",)


def test_isolated_test_opt_in_still_feeds_the_canonical_sandbox_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The browser-test image and the isolated fullstack fixture keep their own env;
    # the canonical launch gate must honour it without a second flag emission.
    monkeypatch.delenv("KORAIL_BROWSER_DISABLE_SANDBOX", raising=False)
    monkeypatch.setenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", "true")

    assert chromium_sandbox_arguments() == ("--no-sandbox",)


def test_both_opt_ins_emit_the_sandbox_flag_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", "true")
    monkeypatch.setenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", "true")

    assert chromium_sandbox_arguments() == ("--no-sandbox",)
