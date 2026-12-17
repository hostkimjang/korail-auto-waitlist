from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

import rail_waitlist.korail_pydoll_browser as browser_facade
import rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle as lifecycle_module
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle import (
    DEDICATED_PROFILE_MARKER_CONTENT,
    DEDICATED_PROFILE_MARKER_FILENAME,
    DEDICATED_PROFILE_SINGLETON_NAMES,
    PydollChromiumLifecycle,
    PydollChromiumPhase,
    PydollChromiumRuntime,
    cleanup_dedicated_profile_singletons,
    configure_chromium_options,
    finish_owned_cleanup,
    probe_pydoll_chromium,
    set_chromium_binary,
)


@dataclass
class _Options:
    headless: bool = True
    browser_preferences: dict[str, bool] = field(default_factory=dict)
    binary_location: str = ""
    arguments: list[str] = field(default_factory=list)

    def add_argument(self, argument: str) -> None:
        self.arguments.append(argument)


@dataclass
class _Tab:
    name: str
    events: list[str]
    network_events_enabled: bool = False
    on_error: BaseException | None = None
    close_started: asyncio.Event | None = None
    close_continue: asyncio.Event | None = None

    async def enable_network_events(self) -> None:
        self.events.append(f"{self.name}:enable")
        self.network_events_enabled = True

    async def disable_network_events(self) -> None:
        self.events.append(f"{self.name}:disable")
        self.network_events_enabled = False

    async def on(self, _event: object, _callback: Callable[[dict[str, object]], None]) -> int:
        self.events.append(f"{self.name}:on")
        if self.on_error is not None:
            raise self.on_error
        return 41 if self.name == "old" else 42

    async def remove_callback(self, callback_id: int) -> None:
        self.events.append(f"{self.name}:remove:{callback_id}")

    async def close(self) -> None:
        self.events.append(f"{self.name}:close")
        if self.close_started is not None and self.close_continue is not None:
            self.close_started.set()
            await self.close_continue.wait()


class _Browser:
    def __init__(
        self,
        events: list[str],
        first_tab: _Tab,
        *,
        enter_error: BaseException | None = None,
        start_error: BaseException | None = None,
    ) -> None:
        self.events = events
        self.first_tab = first_tab
        self.next_tab: _Tab | None = None
        self.enter_error = enter_error
        self.start_error = start_error
        self.exit_started: asyncio.Event | None = None
        self.exit_continue: asyncio.Event | None = None
        self.exit_error: Exception | None = None
        self.stop_error: Exception | None = None
        self.close_error: Exception | None = None

    async def __aenter__(self) -> object:
        self.events.append("browser:enter")
        if self.enter_error is not None:
            raise self.enter_error
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.events.append("browser:exit")
        if self.exit_started is not None and self.exit_continue is not None:
            self.exit_started.set()
            await self.exit_continue.wait()
        if self.exit_error is not None:
            raise self.exit_error

    async def start(self) -> _Tab:
        self.events.append("browser:start")
        if self.start_error is not None:
            raise self.start_error
        return self.first_tab

    async def new_tab(self) -> _Tab:
        self.events.append("browser:new_tab")
        assert self.next_tab is not None
        return self.next_tab

    async def stop(self) -> None:
        self.events.append("browser:stop")
        if self.stop_error is not None:
            raise self.stop_error

    async def close(self) -> None:
        self.events.append("browser:close")
        if self.close_error is not None:
            raise self.close_error


class _OwnedProcess:
    def __init__(self) -> None:
        self.running = True

    def poll(self) -> int | None:
        return None if self.running else 0


class _ProcessManager:
    def __init__(self, process: _OwnedProcess, events: list[str]) -> None:
        self._process = process
        self.events = events

    def stop_process(self) -> None:
        self.events.append("process:stop")
        self._process.running = False


def _create_owned_profile(browser: _Browser, root: Path) -> Path:
    from pydoll.browser.managers import TempDirectoryManager

    manager = TempDirectoryManager(temp_dir_factory=lambda: TemporaryDirectory(dir=root))
    browser._temp_directory_manager = manager
    profile = Path(manager.create_temp_dir().name)
    (profile / "Default").mkdir()
    return profile


def _runtime(browser: _Browser, options: _Options | None = None) -> PydollChromiumRuntime:
    selected_options = options or _Options()
    return PydollChromiumRuntime(
        browser_factory=lambda *, options: browser,
        options_factory=lambda: selected_options,
    )


def _lifecycle(browser: _Browser) -> PydollChromiumLifecycle:
    return PydollChromiumLifecycle(
        headless=True,
        on_response=lambda _event: None,
        runtime_loader=lambda: _runtime(browser),
        response_event_loader=lambda: "response_received",
    )


def test_lifecycle_module_is_passive_without_importing_optional_pydoll() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle; "
                "assert not any(name == 'pydoll' or name.startswith('pydoll.') "
                "for name in sys.modules)"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_runtime_process_output_cannot_block_or_escape_to_application_logs(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    pytest.importorskip("pydoll.browser")
    runtime = lifecycle_module._load_pydoll_runtime()
    browser = runtime.browser_factory(options=runtime.options_factory())
    manager = getattr(browser, "_browser_process_manager")
    marker = tmp_path / "browser-output-completed"
    process = manager._process_creator(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, sys; "
                "noise = b'fixture-private-browser-output' * 65536; "
                "sys.stdout.buffer.write(noise); sys.stdout.flush(); "
                "sys.stderr.buffer.write(noise); sys.stderr.flush(); "
                "pathlib.Path(sys.argv[1]).write_text('completed', encoding='ascii')"
            ),
            str(marker),
        ]
    )
    try:
        # Do not consume either stream: the real browser lifecycle does not.
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()

    assert marker.read_text(encoding="ascii") == "completed"
    captured = capfd.readouterr()
    assert "fixture-private-browser-output" not in captured.out
    assert "fixture-private-browser-output" not in captured.err


def test_runtime_factory_avoids_occupied_ports_and_passes_each_selected_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pydoll_base = pytest.importorskip("pydoll.browser.chromium.base")
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied,
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as first_listener,
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as second_listener,
    ):
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        occupied_port = occupied.getsockname()[1]
        # Force the dependency's unchecked default to collide. An explicitly
        # selected port must reach both Chrome and its CDP connection handler.
        monkeypatch.setattr(pydoll_base, "randint", lambda _start, _end: occupied_port)
        runtime = lifecycle_module._load_pydoll_runtime()
        first = runtime.browser_factory(options=runtime.options_factory())
        first_port = getattr(first, "_connection_port")
        assert first_port != occupied_port
        assert getattr(first, "_connection_handler")._connection_port == first_port
        first_listener.bind(("127.0.0.1", first_port))
        first_listener.listen()

        second = runtime.browser_factory(options=runtime.options_factory())
        second_port = getattr(second, "_connection_port")
        assert second_port not in {occupied_port, first_port}
        assert getattr(second, "_connection_handler")._connection_port == second_port
        second_listener.bind(("127.0.0.1", second_port))
        assert getattr(first, "_browser_process_manager") is not getattr(
            second, "_browser_process_manager"
        )


@pytest.mark.parametrize(
    ("sandbox_value", "expected_sandbox"),
    [("true", True), ("yes", False)],
)
def test_canonical_options_preserve_gui_and_explicit_sandbox_policy(
    monkeypatch: pytest.MonkeyPatch,
    sandbox_value: str,
    expected_sandbox: bool,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", sandbox_value)
    monkeypatch.delenv("KORAIL_BROWSER_DISABLE_SANDBOX", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_DIR", raising=False)
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert options.headless is False
    assert ("--no-sandbox" in options.arguments) is expected_sandbox
    assert options.arguments.count("--disable-save-password-bubble") == 1
    # The automation suppression is part of the canonical launch contract: a CDP
    # Chrome must not announce navigator.webdriver to KORAIL's macro scoring.
    assert options.arguments.count("--disable-blink-features=AutomationControlled") == 1
    assert not any(argument.startswith("--user-data-dir=") for argument in options.arguments)
    assert browser_facade._configure_chromium_options is configure_chromium_options
    assert browser_facade._set_chromium_binary is set_chromium_binary
    assert browser_facade._finish_owned_cleanup is finish_owned_cleanup
    assert browser_facade.probe_pydoll_chromium is probe_pydoll_chromium


@pytest.mark.parametrize(
    ("disable_value", "expected_sandbox"),
    [("", False), ("true", True)],
)
def test_canonical_options_honor_the_production_sandbox_opt_in(
    monkeypatch: pytest.MonkeyPatch,
    disable_value: str,
    expected_sandbox: bool,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_DISABLE_SANDBOX", disable_value)
    monkeypatch.delenv("KORAIL_BROWSER_TEST_DISABLE_SANDBOX", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_DIR", raising=False)
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert options.arguments.count("--no-sandbox") == (1 if expected_sandbox else 0)


def _dedicated_profile(tmp_path: Path) -> Path:
    profile = tmp_path / "korail-browser-profile"
    profile.mkdir(mode=0o700)
    marker = profile / DEDICATED_PROFILE_MARKER_FILENAME
    marker.write_text(DEDICATED_PROFILE_MARKER_CONTENT, encoding="ascii")
    marker.chmod(0o600)
    profile.chmod(0o700)
    return profile


def test_dedicated_manual_profile_is_explicit_marked_and_non_headless(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert f"--user-data-dir={profile.resolve()}" in options.arguments
    assert "--profile-directory=Default" in options.arguments
    assert "--disable-sync" in options.arguments
    assert "--restore-last-session" in options.arguments


def test_dedicated_auto_profile_uses_the_same_isolated_persistent_boundary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_auto")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert f"--user-data-dir={profile.resolve()}" in options.arguments
    assert "--profile-directory=Default" in options.arguments
    assert "--restore-last-session" in options.arguments


def test_isolated_probe_and_public_search_can_skip_the_live_manual_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    options = _Options()

    configure_chromium_options(
        options,
        headless=False,
        allow_dedicated_profile=False,
    )

    assert not any(argument.startswith("--user-data-dir=") for argument in options.arguments)
    assert "--profile-directory=Default" not in options.arguments
    assert "--restore-last-session" not in options.arguments


def test_dedicated_profile_cleanup_removes_only_chrome_singleton_symlinks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    try:
        for name in DEDICATED_PROFILE_SINGLETON_NAMES:
            (profile / name).symlink_to(f"retired-{name}")
    except OSError:
        pytest.skip("symbolic link creation is unavailable on this host")

    cleanup_dedicated_profile_singletons(headless=False)

    assert all(not (profile / name).exists() for name in DEDICATED_PROFILE_SINGLETON_NAMES)


def test_dedicated_profile_cleanup_refuses_a_non_symlink_singleton(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    (profile / "SingletonLock").write_text("unexpected", encoding="ascii")

    with pytest.raises(BrowserSourceUnavailable) as raised:
        cleanup_dedicated_profile_singletons(headless=False)

    assert raised.value.stage == "browser_profile"


def test_dedicated_profile_arguments_do_not_duplicate_pydoll_defaults(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    pytest.importorskip("pydoll.browser")
    profile = _dedicated_profile(tmp_path)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    runtime = lifecycle_module._load_pydoll_runtime()
    options = runtime.options_factory()

    configure_chromium_options(options, headless=False)
    browser = runtime.browser_factory(options=options)

    assert browser is not None


@pytest.mark.parametrize("mode", ["unknown", "dedicated-manual"])
def test_profile_mode_rejects_noncanonical_values(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", mode)
    options = _Options()

    with pytest.raises(BrowserSourceUnavailable) as raised:
        configure_chromium_options(options, headless=False)

    assert raised.value.stage == "browser_profile"


@pytest.mark.parametrize("headless", [True, False])
def test_dedicated_profile_fails_closed_without_valid_marker_or_gui(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    headless: bool,
) -> None:
    profile = tmp_path / "korail-browser-profile"
    profile.mkdir(mode=0o700)
    profile.chmod(0o700)
    if headless:
        (profile / DEDICATED_PROFILE_MARKER_FILENAME).write_text(
            DEDICATED_PROFILE_MARKER_CONTENT,
            encoding="ascii",
        )
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))
    options = _Options()

    with pytest.raises(BrowserSourceUnavailable) as raised:
        configure_chromium_options(options, headless=headless)

    assert raised.value.stage == "browser_profile"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure_point", "failure"),
    [
        ("enter", RuntimeError("enter")),
        ("start", asyncio.CancelledError()),
        ("attach", asyncio.CancelledError()),
    ],
)
async def test_start_failure_or_cancellation_closes_owned_browser(
    failure_point: str,
    failure: BaseException,
) -> None:
    events: list[str] = []
    tab = _Tab(
        "old",
        events,
        on_error=failure if failure_point == "attach" else None,
    )
    browser = _Browser(
        events,
        tab,
        enter_error=failure if failure_point == "enter" else None,
        start_error=failure if failure_point == "start" else None,
    )
    if failure_point == "enter":
        browser.exit_error = RuntimeError("cleanup exit")
        browser.stop_error = RuntimeError("cleanup stop")
    lifecycle = _lifecycle(browser)

    expected_error = (
        asyncio.CancelledError
        if isinstance(failure, asyncio.CancelledError)
        else BrowserSourceUnavailable
    )
    with pytest.raises(expected_error) as raised:
        await lifecycle.start()

    if isinstance(raised.value, BrowserSourceUnavailable):
        assert raised.value.stage == "browser_launch"
        assert str(raised.value.__cause__) == "enter"
    assert events.count("browser:exit") == 1
    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert lifecycle.browser is None
    assert lifecycle.tab is None
    if failure_point == "attach":
        assert events.index("old:disable") < events.index("browser:exit")
    if failure_point == "enter":
        assert events[-2:] == ["browser:stop", "browser:close"]


@pytest.mark.parametrize("legacy", [None, "false", "true", "invalid"])
@pytest.mark.parametrize("diag", [False, True])
@pytest.mark.asyncio
async def test_retired_document_start_switch_does_not_register_scripts(
    monkeypatch: pytest.MonkeyPatch, legacy: str | None, diag: bool
) -> None:
    if legacy is None:
        monkeypatch.delenv("KORAIL_BROWSER_CDP_STEALTH", raising=False)
    else:
        monkeypatch.setenv("KORAIL_BROWSER_CDP_STEALTH", legacy)
    monkeypatch.setenv("KORAIL_BROWSER_LOGIN_DIAG", str(diag).lower())
    commands: list[tuple[str, object]] = []

    class RecordingTab(_Tab):
        async def _execute_command(self, command: dict[str, object]) -> object:
            commands.append((self.name, command["method"]))
            return {}

    events: list[str] = []
    browser = _Browser(events, RecordingTab("old", events))
    browser.next_tab = RecordingTab("new", events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()
    await lifecycle.replace_tab()
    await lifecycle.close()

    assert commands == ([("old", "Runtime.evaluate"), ("new", "Runtime.evaluate")] if diag else [])


@pytest.mark.asyncio
async def test_replace_tab_rolls_back_failure_then_commits_before_retiring_old() -> None:
    events: list[str] = []
    old = _Tab("old", events)
    browser = _Browser(events, old)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()
    events.clear()

    rejected = _Tab("rejected", events, on_error=RuntimeError("attach"))
    browser.next_tab = rejected
    with pytest.raises(RuntimeError, match="attach"):
        await lifecycle.replace_tab()

    assert lifecycle.tab is old
    assert lifecycle.callback_id == 41
    assert events == [
        "browser:new_tab",
        "rejected:enable",
        "rejected:on",
        "rejected:disable",
        "rejected:close",
    ]

    events.clear()
    replacement = _Tab("new", events)
    browser.next_tab = replacement
    await lifecycle.replace_tab()

    assert lifecycle.tab is replacement
    assert lifecycle.callback_id == 42
    assert events == [
        "browser:new_tab",
        "new:enable",
        "new:on",
        "old:remove:41",
        "old:disable",
        "old:close",
    ]
    await lifecycle.close()


@pytest.mark.asyncio
async def test_replace_rollback_restores_ready_after_repeated_cancellation() -> None:
    events: list[str] = []
    old = _Tab("old", events)
    browser = _Browser(events, old)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()
    close_started = asyncio.Event()
    close_continue = asyncio.Event()
    browser.next_tab = _Tab(
        "rejected",
        events,
        on_error=asyncio.CancelledError(),
        close_started=close_started,
        close_continue=close_continue,
    )

    replace_task = asyncio.create_task(lifecycle.replace_tab())
    await close_started.wait()
    replace_task.cancel()
    await asyncio.sleep(0)
    replace_task.cancel()
    close_continue.set()

    with pytest.raises(asyncio.CancelledError):
        await replace_task
    assert lifecycle.phase is PydollChromiumPhase.READY
    assert lifecycle.tab is old
    await lifecycle.close()


@pytest.mark.asyncio
async def test_close_is_single_run_and_finishes_after_repeated_cancellation() -> None:
    events: list[str] = []
    tab = _Tab("old", events)
    browser = _Browser(events, tab)
    browser.exit_started = asyncio.Event()
    browser.exit_continue = asyncio.Event()
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    close_task = asyncio.create_task(lifecycle.close())
    await browser.exit_started.wait()
    close_task.cancel()
    await asyncio.sleep(0)
    close_task.cancel()
    browser.exit_continue.set()

    with pytest.raises(asyncio.CancelledError):
        await close_task
    await lifecycle.close()

    assert events.count("browser:exit") == 1
    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert lifecycle.browser is None
    assert lifecycle.tab is None


@pytest.mark.asyncio
async def test_close_stops_owned_chrome_when_pydoll_exit_leaves_it_running(tmp_path: Path) -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    process = _OwnedProcess()
    browser._browser_process_manager = _ProcessManager(process, events)
    profile = _create_owned_profile(browser, tmp_path)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    await lifecycle.close()

    assert process.poll() == 0
    assert events[-2:] == ["browser:exit", "process:stop"]
    assert not profile.exists()
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


@pytest.mark.asyncio
@pytest.mark.parametrize("pydoll_cleaned_profile", [False, True])
async def test_close_after_chrome_exit_releases_only_manager_owned_profiles(
    tmp_path: Path, pydoll_cleaned_profile: bool
) -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    process = _OwnedProcess()
    browser._browser_process_manager = _ProcessManager(process, events)
    profile = _create_owned_profile(browser, tmp_path)
    unrelated_profile = _dedicated_profile(tmp_path)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    process.running = False
    if pydoll_cleaned_profile:
        browser._temp_directory_manager.cleanup()
    await lifecycle.close()
    await lifecycle.close()

    assert not profile.exists()
    assert (unrelated_profile / DEDICATED_PROFILE_MARKER_FILENAME).is_file()
    assert "process:stop" not in events
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


@pytest.mark.asyncio
async def test_failed_launch_cleans_profile_created_before_process_start(tmp_path: Path) -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events), start_error=OSError("launch"))
    profile = _create_owned_profile(browser, tmp_path)
    lifecycle = _lifecycle(browser)

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await lifecycle.start()

    assert raised.value.stage == "browser_launch"
    assert not profile.exists()
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


@pytest.mark.asyncio
@pytest.mark.parametrize("exited_during_stop", [True, False])
async def test_stop_error_only_releases_profile_after_confirmed_exit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, exited_during_stop: bool
) -> None:
    class Process(_OwnedProcess):
        def wait(self, *, timeout: int) -> int:
            raise subprocess.TimeoutExpired("private process arguments", timeout)

    class Manager(_ProcessManager):
        def stop_process(self) -> None:
            self._process.running = not exited_during_stop
            raise OSError("private process arguments")

    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    process = Process()
    browser._browser_process_manager = Manager(process, events)
    profile = _create_owned_profile(browser, tmp_path)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    if not exited_during_stop:
        with pytest.raises(BrowserSourceUnavailable) as raised:
            await lifecycle.close()
        assert raised.value.stage == "browser_close"
        assert lifecycle.phase is PydollChromiumPhase.FAILED
        assert profile.is_dir()
        process.running = False

    await lifecycle.close()
    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert not profile.exists()
    assert "error_type=OSError" in caplog.text
    assert "private process arguments" not in caplog.text


@pytest.mark.asyncio
async def test_failed_profile_cleanup_retains_handle_for_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    profile = _create_owned_profile(browser, tmp_path)
    directory = browser._temp_directory_manager._temp_dirs[0]
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    def fail_cleanup() -> None:
        raise PermissionError("private profile path")

    with monkeypatch.context() as patch:
        patch.setattr(directory, "cleanup", fail_cleanup)
        with pytest.raises(BrowserSourceUnavailable) as raised:
            await lifecycle.close()
        assert raised.value.stage == "browser_close"
        assert lifecycle.phase is PydollChromiumPhase.FAILED
        assert profile.exists()

    await lifecycle.close()
    assert not profile.exists()
    assert "error_type=PermissionError" in caplog.text
    assert "private profile path" not in caplog.text


@pytest.mark.asyncio
async def test_failed_socket_cleanup_still_stops_owned_chrome_process() -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser.exit_error = RuntimeError("exit")
    browser.stop_error = RuntimeError("stop")
    browser.close_error = RuntimeError("close")
    process = _OwnedProcess()
    browser._browser_process_manager = _ProcessManager(process, events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await lifecycle.close()

    assert raised.value.stage == "browser_close"
    assert process.poll() == 0
    assert events.count("process:stop") == 1


@pytest.mark.asyncio
async def test_close_failure_retains_handles_and_allows_a_bounded_retry() -> None:
    events: list[str] = []
    tab = _Tab("old", events)
    browser = _Browser(events, tab)
    browser.exit_error = RuntimeError("exit")
    browser.stop_error = RuntimeError("stop")
    browser.close_error = RuntimeError("close")
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await lifecycle.close()

    assert raised.value.stage == "browser_close"
    assert lifecycle.phase is PydollChromiumPhase.FAILED
    assert lifecycle.browser is browser
    assert lifecycle.tab is tab
    assert events.count("browser:exit") == 2

    browser.exit_error = None
    browser.stop_error = None
    browser.close_error = None
    await lifecycle.close()

    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert lifecycle.browser is None
    assert lifecycle.tab is None
    assert events.count("browser:exit") == 3


@pytest.mark.asyncio
async def test_probe_uses_same_gui_options_and_cleanup_without_network_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    options = _Options()
    browser = _Browser(events, _Tab("probe", events))
    monkeypatch.setattr(
        lifecycle_module, "_load_pydoll_runtime", lambda: _runtime(browser, options)
    )
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)

    await probe_pydoll_chromium(headless=False)

    assert options.headless is False
    assert events == ["browser:enter", "browser:start", "browser:exit"]


def test_browser_launch_logs_the_real_argv_once_and_masked(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    processes: list[list[str]] = []

    class FakePopen:
        def __init__(self, command: list[str], **kwargs: object) -> None:
            self.pid = 123
            processes.append(list(command))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    runtime = lifecycle_module._load_pydoll_runtime()
    options = runtime.options_factory()
    chrome = runtime.browser_factory(options=options)
    binary = "/ms-playwright/chromium-1/chrome-linux/chrome"
    args = [
        "--headless",
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--proxy-server=https://fixture-user:fixture-pass@proxy.example",
        "--password",
        "fixture-separated secret",
        "--user-data-dir=/tmp/fixture-private-profile",
    ]
    with caplog.at_level(logging.DEBUG):
        chrome._browser_process_manager.start_browser_process(binary, 9333, args)

    argv_lines = [row.getMessage() for row in caplog.records if "launch argv" in row.getMessage()]
    assert len(argv_lines) == 1
    text = caplog.text
    assert "--headless" in argv_lines[0]
    assert "--remote-debugging-port=9333" in argv_lines[0]
    # The canonical static flags must survive masking: the 2026-11-30 -8002
    # forensics lost time because they were indistinguishable [REDACTED] tokens.
    assert "--disable-blink-features=AutomationControlled" in argv_lines[0]
    assert "--no-first-run" in argv_lines[0]
    assert "--no-default-browser-check" in argv_lines[0]
    assert "--proxy-server=[REDACTED]" in argv_lines[0]
    assert "--user-data-dir=[REDACTED]" in argv_lines[0]
    for secret in ("fixture-user", "fixture-pass", "fixture-separated", "fixture-private-profile"):
        assert secret not in text
    assert processes == [[binary, "--remote-debugging-port=9333", *args]]
