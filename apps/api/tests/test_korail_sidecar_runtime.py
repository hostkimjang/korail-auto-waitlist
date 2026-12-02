import ast
from pathlib import Path

import pytest

import rail_waitlist.korail_browser_adapter_service as compatibility_service
from rail_waitlist.korail_sidecar import runtime
from rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle import (
    DEDICATED_PROFILE_MARKER_CONTENT,
    DEDICATED_PROFILE_MARKER_FILENAME,
)


def test_sidecar_service_reexports_the_canonical_runtime_objects() -> None:
    assert compatibility_service.KorailBrowserEngine is runtime.KorailBrowserEngine
    assert compatibility_service._ReadinessGate is runtime.ReadinessGate
    assert compatibility_service._browser_engine_setting is runtime.browser_engine_setting
    assert compatibility_service._build_browser_client is runtime.build_browser_client
    assert compatibility_service._readiness_probe_for_engine is runtime.readiness_probe_for_engine
    assert compatibility_service._integer_setting is runtime.integer_setting
    assert compatibility_service._float_setting is runtime.float_setting
    assert compatibility_service.build_automation is runtime.build_automation


def test_boolean_setting_accepts_only_explicit_true_or_false(
    monkeypatch,
) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_GUI_ENABLED", raising=False)
    assert runtime.boolean_setting("KORAIL_BROWSER_GUI_ENABLED", False) is False

    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", " true ")
    assert runtime.boolean_setting("KORAIL_BROWSER_GUI_ENABLED", False) is True

    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "false")
    assert runtime.boolean_setting("KORAIL_BROWSER_GUI_ENABLED", True) is False

    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "1")
    try:
        runtime.boolean_setting("KORAIL_BROWSER_GUI_ENABLED", False)
    except RuntimeError as error:
        assert str(error) == "KORAIL_BROWSER_GUI_ENABLED must be true or false"
    else:
        raise AssertionError("invalid boolean setting must fail closed")


def test_build_browser_client_forwards_dialog_auto_action_setting(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(
        "rail_waitlist.korail_pydoll_browser.PydollKorailBrowserClient",
        FakeClient,
    )
    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "false")
    monkeypatch.delenv("KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_DIR", raising=False)

    runtime.build_browser_client(
        runtime.KorailBrowserEngine.PYDOLL,
        page_url="https://www.korail.com/ticket/search/general",
        timeout_seconds=25,
        allow_fullstack_fixture=False,
    )

    assert captured["auto_handle_dialogs"] is False
    assert captured["manual_session_only"] is False
    assert captured["probe_restored_session"] is False

    monkeypatch.setenv("KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED", "true")

    runtime.build_browser_client(
        runtime.KorailBrowserEngine.PYDOLL,
        page_url="https://www.korail.com/ticket/search/general",
        timeout_seconds=25,
        allow_fullstack_fixture=False,
    )

    assert captured["auto_handle_dialogs"] is True


def test_build_browser_client_forwards_input_humanized_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(
        "rail_waitlist.korail_pydoll_browser.PydollKorailBrowserClient",
        FakeClient,
    )
    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "false")
    monkeypatch.delenv("KORAIL_RESERVATION_DIALOG_AUTO_ACTION_ENABLED", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_DIR", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_INPUT_HUMANIZED", raising=False)

    def build() -> None:
        runtime.build_browser_client(
            runtime.KorailBrowserEngine.PYDOLL,
            page_url="https://www.korail.com/ticket/search/general",
            timeout_seconds=25,
            allow_fullstack_fixture=False,
        )

    build()
    assert captured["humanized_login_input"] is True

    monkeypatch.setenv("KORAIL_BROWSER_INPUT_HUMANIZED", "true")
    build()
    assert captured["humanized_login_input"] is True

    monkeypatch.setenv("KORAIL_BROWSER_INPUT_HUMANIZED", "false")
    build()
    assert captured["humanized_login_input"] is False

    monkeypatch.setenv("KORAIL_BROWSER_INPUT_HUMANIZED", "0")
    with pytest.raises(RuntimeError, match="KORAIL_BROWSER_INPUT_HUMANIZED must be true or false"):
        build()


def test_dedicated_profile_builds_a_manual_session_only_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    profile = tmp_path / "korail-browser-profile"
    profile.mkdir(mode=0o700)
    (profile / DEDICATED_PROFILE_MARKER_FILENAME).write_text(
        DEDICATED_PROFILE_MARKER_CONTENT,
        encoding="ascii",
    )
    profile.chmod(0o700)
    monkeypatch.setattr(
        "rail_waitlist.korail_pydoll_browser.PydollKorailBrowserClient",
        FakeClient,
    )
    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "true")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))

    runtime.build_browser_client(
        runtime.KorailBrowserEngine.PYDOLL,
        page_url="https://www.korail.com/ticket/search/general",
        timeout_seconds=25,
        allow_fullstack_fixture=False,
    )

    assert captured["manual_session_only"] is True
    assert captured["probe_restored_session"] is False


def test_dedicated_auto_profile_keeps_automatic_login_enabled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    profile = tmp_path / "korail-browser-profile"
    profile.mkdir(mode=0o700)
    (profile / DEDICATED_PROFILE_MARKER_FILENAME).write_text(
        DEDICATED_PROFILE_MARKER_CONTENT,
        encoding="ascii",
    )
    profile.chmod(0o700)
    monkeypatch.setattr(
        "rail_waitlist.korail_pydoll_browser.PydollKorailBrowserClient",
        FakeClient,
    )
    monkeypatch.setenv("KORAIL_BROWSER_GUI_ENABLED", "true")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_auto")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))

    runtime.build_browser_client(
        runtime.KorailBrowserEngine.PYDOLL,
        page_url="https://www.korail.com/ticket/search/general",
        timeout_seconds=25,
        allow_fullstack_fixture=False,
    )

    assert captured["manual_session_only"] is False
    # Only the persistent automatic profile asks loginCheck before submitting again.
    assert captured["probe_restored_session"] is True


def test_search_timeout_setting_accepts_only_the_internal_budget_range(monkeypatch) -> None:
    class FakeClient:
        pass

    browser_client = FakeClient()
    for valid in ("79.5", "590"):
        monkeypatch.setenv("KORAIL_BROWSER_SEARCH_TIMEOUT_SECONDS", valid)
        automation = runtime.build_automation(browser_client=browser_client)
        assert automation._search_timeout_seconds == float(valid)

    for invalid in ("29.9", "590.1"):
        monkeypatch.setenv("KORAIL_BROWSER_SEARCH_TIMEOUT_SECONDS", invalid)
        with pytest.raises(
            RuntimeError,
            match="KORAIL_BROWSER_SEARCH_TIMEOUT_SECONDS must be between 30 and 590",
        ):
            runtime.build_automation(browser_client=browser_client)


def test_notice_observation_writer_is_shared_by_recorder_and_resolver(monkeypatch) -> None:
    class FakeClient:
        pass

    runtime._notice_observation_writer_for_url.cache_clear()
    monkeypatch.delenv("KORAIL_NOTICE_OBSERVATION_REDIS_URL", raising=False)
    assert runtime.build_automation(browser_client=FakeClient())._on_query_succeeded is None

    monkeypatch.setenv("KORAIL_NOTICE_OBSERVATION_REDIS_URL", "redis://127.0.0.1:6399/0")
    try:
        writer = runtime.build_notice_observation_writer()
        assert writer is not None
        # The client records with the same writer whose in-process state the resolver reads.
        assert runtime.notice_report_sink_for_client() == writer.record
        automation = runtime.build_automation(
            runtime.KorailBrowserEngine.PYDOLL, browser_client=FakeClient()
        )
        assert automation._on_query_succeeded == writer.resolve
        playwright = runtime.build_automation(
            runtime.KorailBrowserEngine.PLAYWRIGHT_DIRECT_CDP, browser_client=FakeClient()
        )
        assert playwright._on_query_succeeded is None
    finally:
        runtime._notice_observation_writer_for_url.cache_clear()


def test_sidecar_runtime_does_not_reverse_depend_on_http_or_the_compatibility_facade() -> None:
    module_path = (
        Path(__file__).parents[1] / "src" / "rail_waitlist" / "korail_sidecar" / "runtime.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_roots = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert "fastapi" not in imported_roots
    assert "korail_browser_adapter_service" not in imported_modules
