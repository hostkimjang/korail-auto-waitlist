from __future__ import annotations

import asyncio
import logging
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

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
    chromium_launch_argv_text,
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


class _TempDirectoryManager:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def cleanup(self) -> None:
        self.events.append("temp:cleanup")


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


class _FakeUname:
    def __init__(self, sysname: str) -> None:
        self.sysname = sysname


def test_linux_launch_enables_software_webgl(monkeypatch: pytest.MonkeyPatch) -> None:
    # Linux containers have no GPU, so Chrome reports no WebGL context and
    # the /web_s/ lookup answered macro_err1 (-2000) in the 2026-12-30
    # paired flow record. SwiftShader restores a WebGL context; the flag
    # must be Linux-only so host Chrome keeps its real GPU path.
    monkeypatch.setattr(lifecycle_module.os, "name", "posix")
    monkeypatch.setattr(lifecycle_module.os, "uname", lambda: _FakeUname("Linux"))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert options.arguments.count("--use-angle=swiftshader") == 1
    assert options.arguments.count("--enable-unsafe-swiftshader") == 1

    # The launch log must show the flags instead of [REDACTED] so a later
    # -2000 forensic can tell whether SwiftShader was actually passed.
    rendered = chromium_launch_argv_text(["google-chrome", *options.arguments])
    assert "--use-angle=swiftshader" in rendered
    assert "--enable-unsafe-swiftshader" in rendered


def test_non_linux_launch_keeps_real_gpu_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lifecycle_module.os, "name", "posix")
    monkeypatch.setattr(lifecycle_module.os, "uname", lambda: _FakeUname("Darwin"))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    options = _Options()

    configure_chromium_options(options, headless=False)

    assert "--use-angle=swiftshader" not in options.arguments
    assert "--enable-unsafe-swiftshader" not in options.arguments


@pytest.mark.parametrize("profile_mode", ["ephemeral", "dedicated_auto"])
def test_login_and_search_browsers_keep_the_real_browser_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    profile_mode: str,
) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", profile_mode)
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(_dedicated_profile(tmp_path)))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.setattr(lifecycle_module.os, "uname", lambda: _FakeUname("Linux"))
    launched: dict[str, list[str]] = {}
    client = browser_facade.PydollKorailBrowserClient(headless=False)
    # Drive the wiring the adapter uses, not a flag this test sets itself.
    for role, factory in (
        ("login", client._auth_actor._session_factory),
        ("search", client._search_actor._session_factory),
    ):
        options = _Options()
        context = cast(Any, factory(client.page_url, client.timeout_ms, False))
        context._session._chromium_lifecycle._options_configurer(options, headless=False)
        launched[role] = options.arguments

    # KORAIL refused every recorded login and production search that carried a fixed
    # Mac User-Agent (-8003), so neither browser may override Chrome's own identity.
    for arguments in launched.values():
        assert not any(argument.startswith("--user-agent") for argument in arguments)
        assert arguments.count("--use-angle=swiftshader") == 1
        assert arguments.count("--enable-unsafe-swiftshader") == 1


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


def _make_singletons(profile: Path, *, lock_target: str = "fixturehost-4294967") -> None:
    for name in DEDICATED_PROFILE_SINGLETON_NAMES:
        (profile / name).symlink_to(lock_target if name == "SingletonLock" else f"retired-{name}")


def _fake_proc_root(tmp_path: Path, *pids: int) -> Path:
    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    for pid in pids:
        (proc_root / str(pid)).mkdir()
    return proc_root


def _write_proc_cmdline(proc_root: Path, pid: int, argv: list[str]) -> None:
    entry = proc_root / str(pid)
    entry.mkdir(exist_ok=True)
    (entry / "cmdline").write_bytes(b"\0".join(arg.encode() for arg in argv) + b"\0")


def _set_dedicated_env(monkeypatch: pytest.MonkeyPatch, profile: Path) -> None:
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_MODE", "dedicated_manual")
    monkeypatch.setenv("KORAIL_BROWSER_PROFILE_DIR", str(profile))


def test_prelaunch_cleanup_removes_stale_singletons_when_lock_owner_dead(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    (profile / "Preferences").write_text("{}", encoding="ascii")
    _set_dedicated_env(monkeypatch, profile)

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=_fake_proc_root(tmp_path)
        )

    assert removed == list(DEDICATED_PROFILE_SINGLETON_NAMES)
    assert all(not os.path.lexists(profile / name) for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert (profile / "Preferences").read_text(encoding="ascii") == "{}"
    assert "dedicated_singleton_prelaunch_cleaned" in caplog.text
    assert "reason=lock_pid_dead_and_no_chrome_process" in caplog.text
    assert "4294967" not in caplog.text
    assert str(profile) not in caplog.text


def test_prelaunch_cleanup_skips_when_lock_pid_alive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile, lock_target="fixturehost-4242")
    _set_dedicated_env(monkeypatch, profile)

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=_fake_proc_root(tmp_path, 4242)
        )

    assert removed == []
    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert "dedicated_singleton_prelaunch_skipped" in caplog.text
    assert "reason=lock_pid_alive" in caplog.text


def test_prelaunch_cleanup_skips_when_chrome_process_uses_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)
    proc_root = _fake_proc_root(tmp_path, 5555)
    _write_proc_cmdline(
        proc_root,
        5555,
        ["/ms-playwright/chromium-1/chrome-linux/chrome", f"--user-data-dir={profile.resolve()}"],
    )

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=proc_root
        )

    assert removed == []
    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert "reason=chrome_process_found" in caplog.text


def test_prelaunch_cleanup_ignores_chrome_process_using_another_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)
    proc_root = _fake_proc_root(tmp_path, 5555)
    _write_proc_cmdline(
        proc_root,
        5555,
        ["/ms-playwright/chromium-1/chrome-linux/chrome", "--user-data-dir=/tmp/other-profile"],
    )

    removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
        headless=False, proc_root=proc_root
    )

    assert removed == list(DEDICATED_PROFILE_SINGLETON_NAMES)


def test_prelaunch_cleanup_fails_closed_when_occupancy_unknown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=tmp_path / "missing-proc"
        )

    assert removed == []
    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert "reason=occupancy_unknown" in caplog.text


def test_prelaunch_cleanup_removes_singletons_without_lock_when_no_chrome_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    for name in ("SingletonSocket", "SingletonCookie"):
        (profile / name).symlink_to(f"retired-{name}")
    _set_dedicated_env(monkeypatch, profile)

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=_fake_proc_root(tmp_path)
        )

    assert removed == ["SingletonSocket", "SingletonCookie"]
    assert "reason=no_lock_and_no_chrome_process" in caplog.text


def test_prelaunch_cleanup_preserves_non_symlink_singleton(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    profile = _dedicated_profile(tmp_path)
    (profile / "SingletonLock").write_text("unexpected", encoding="ascii")
    for name in ("SingletonSocket", "SingletonCookie"):
        (profile / name).symlink_to(f"retired-{name}")
    _set_dedicated_env(monkeypatch, profile)

    with caplog.at_level(logging.INFO):
        removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
            headless=False, proc_root=_fake_proc_root(tmp_path)
        )

    assert removed == []
    assert (profile / "SingletonLock").is_file()
    assert (profile / "SingletonSocket").is_symlink()
    assert "reason=non_symlink_singleton_preserved" in caplog.text


def test_prelaunch_cleanup_is_noop_for_ephemeral_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_MODE", raising=False)
    monkeypatch.delenv("KORAIL_BROWSER_PROFILE_DIR", raising=False)

    removed = lifecycle_module.cleanup_dedicated_profile_singletons_before_launch(
        headless=False, proc_root=_fake_proc_root(tmp_path)
    )

    assert removed == []


def _dedicated_lifecycle(
    browser: _Browser, *, proc_root: Path, owns_dedicated_profile: bool = True
) -> PydollChromiumLifecycle:
    return PydollChromiumLifecycle(
        headless=False,
        on_response=lambda _event: None,
        runtime_loader=lambda: _runtime(browser),
        response_event_loader=lambda: "response_received",
        dedicated_profile_proc_root=proc_root,
        owns_dedicated_profile=owns_dedicated_profile,
    )


@pytest.mark.asyncio
async def test_start_cleans_stale_dedicated_singletons_before_launching(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    lifecycle = _dedicated_lifecycle(browser, proc_root=_fake_proc_root(tmp_path))

    await lifecycle.start()

    assert all(not os.path.lexists(profile / name) for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert events[0] == "browser:enter"
    assert lifecycle.phase is PydollChromiumPhase.READY
    await lifecycle.close()


@pytest.mark.asyncio
async def test_start_keeps_dedicated_singletons_when_profile_is_occupied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile, lock_target="fixturehost-4242")
    _set_dedicated_env(monkeypatch, profile)
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    lifecycle = _dedicated_lifecycle(browser, proc_root=_fake_proc_root(tmp_path, 4242))

    await lifecycle.start()

    # Occupied: the launch proceeds on the existing path without touching locks.
    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)
    assert events[0] == "browser:enter"
    await lifecycle.close()


@pytest.mark.asyncio
async def test_start_failure_before_browser_creation_keeps_preserved_singletons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The pre-launch guard preserves an occupied profile and start() fails
    # before any browser object exists. The failure-path close() must not
    # then run the unguarded cleanup that would delete the preserved lock.
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile, lock_target="fixturehost-4242")
    _set_dedicated_env(monkeypatch, profile)

    def _failing_runtime_loader() -> PydollChromiumRuntime:
        raise RuntimeError("runtime unavailable")

    lifecycle = PydollChromiumLifecycle(
        headless=False,
        on_response=lambda _event: None,
        runtime_loader=_failing_runtime_loader,
        response_event_loader=lambda: "response_received",
        dedicated_profile_proc_root=_fake_proc_root(tmp_path, 4242),
    )

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await lifecycle.start()

    assert raised.value.stage == "browser_launch"
    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)


@pytest.mark.asyncio
async def test_probe_never_cleans_dedicated_singletons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)
    events: list[str] = []
    browser = _Browser(events, _Tab("probe", events))
    monkeypatch.setattr(lifecycle_module, "_load_pydoll_runtime", lambda: _runtime(browser))
    monkeypatch.delenv("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", raising=False)

    await probe_pydoll_chromium(headless=False)

    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)


@pytest.mark.asyncio
async def test_start_without_dedicated_profile_ownership_keeps_singletons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = _dedicated_profile(tmp_path)
    _make_singletons(profile)
    _set_dedicated_env(monkeypatch, profile)
    events: list[str] = []
    browser = _Browser(events, _Tab("first", events))
    lifecycle = _dedicated_lifecycle(
        browser, proc_root=_fake_proc_root(tmp_path), owns_dedicated_profile=False
    )

    await lifecycle.start()
    await lifecycle.close()

    assert all((profile / name).is_symlink() for name in DEDICATED_PROFILE_SINGLETON_NAMES)


@pytest.mark.asyncio
async def test_startup_failure_log_reports_process_and_port_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("first", events), start_error=RuntimeError("boom"))
    setattr(browser, "_browser_process_manager", _ProcessManager(_OwnedProcess(), events))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    setattr(browser, "_connection_port", closed_port)
    lifecycle = _lifecycle(browser)
    caplog.set_level(logging.INFO, logger=lifecycle_module.__name__)

    with pytest.raises(BrowserSourceUnavailable):
        await lifecycle.start()

    assert "failure_layer=browser_failed" in caplog.text
    assert "process_state=alive" in caplog.text
    assert "port_state=unresponsive" in caplog.text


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
async def test_late_response_from_retired_tab_is_not_attributed_to_replacement() -> None:
    class CallbackTab(_Tab):
        response_callback: Callable[[dict[str, object]], None] | None = None

        async def on(self, event: object, callback: Callable[[dict[str, object]], None]) -> int:
            callback_id = await super().on(event, callback)
            self.response_callback = callback
            return callback_id

    events: list[str] = []
    received: list[str] = []
    old = CallbackTab("old", events)
    browser = _Browser(events, old)
    lifecycle = PydollChromiumLifecycle(
        headless=True,
        on_response=lambda event: received.append(str(event["source"])),
        runtime_loader=lambda: _runtime(browser),
        response_event_loader=lambda: "response_received",
    )
    await lifecycle.start()
    assert old.response_callback is not None
    old.response_callback({"source": "old-before-rotation"})

    replacement = CallbackTab("new", events)
    browser.next_tab = replacement
    await lifecycle.replace_tab()
    assert replacement.response_callback is not None
    # A response already queued by Pydoll can invoke the captured callback
    # after remove_callback has retired its owner tab.
    old.response_callback({"source": "old-after-rotation"})
    replacement.response_callback({"source": "new-after-rotation"})

    assert received == ["old-before-rotation", "new-after-rotation"]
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
async def test_close_stops_owned_chrome_when_pydoll_exit_leaves_it_running() -> None:
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    process = _OwnedProcess()
    browser._browser_process_manager = _ProcessManager(process, events)
    browser._temp_directory_manager = _TempDirectoryManager(events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    await lifecycle.close()

    assert process.poll() == 0
    assert events[-3:] == ["browser:exit", "process:stop", "temp:cleanup"]
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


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


class _SelfExitedProcess:
    """Chrome that exited on its own before the owner closed it (issue #3)."""

    def poll(self) -> int | None:
        return 3


class _SurvivingProcess:
    """A process that ignores every stop attempt."""

    def poll(self) -> int | None:
        return None


class _RecordingProcessManager:
    def __init__(
        self,
        process: object,
        events: list[str],
        *,
        stop_error: Exception | None = None,
    ) -> None:
        self._process = process
        self.events = events
        self.stop_error = stop_error

    def stop_process(self) -> None:
        self.events.append("process:stop")
        if self.stop_error is not None:
            raise self.stop_error


class _RecordingTempDirectoryManager:
    def __init__(self, events: list[str], *, cleanup_error: Exception | None = None) -> None:
        self.events = events
        self.cleanup_error = cleanup_error

    def cleanup(self) -> None:
        self.events.append("temp:cleanup")
        if self.cleanup_error is not None:
            raise self.cleanup_error


class _TrackedProfileDirectory:
    """Minimal TemporaryDirectory stand-in for the vendor manager contract."""

    def __init__(self, name: str) -> None:
        self.name = name


@pytest.mark.asyncio
async def test_close_reclaims_temp_profile_when_owned_process_already_exited() -> None:
    # Issue #3 path A: Chrome died on its own (crash/OOM/external kill), so the
    # old fallback returned at the poll() guard before any profile cleanup ran.
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = _RecordingProcessManager(_SelfExitedProcess(), events)
    browser._temp_directory_manager = _RecordingTempDirectoryManager(events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    await lifecycle.close()

    assert events.count("temp:cleanup") == 1
    assert "process:stop" not in events
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


@pytest.mark.asyncio
async def test_close_reclaims_temp_profile_and_names_the_reason_when_stop_raises(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Issue #3 path B: the exception used to skip cleanup and log one generic
    # line, so operators could never see why a profile leaked.
    import logging

    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = _RecordingProcessManager(
        _OwnedProcess(), events, stop_error=RuntimeError("stop boom")
    )
    browser._temp_directory_manager = _RecordingTempDirectoryManager(events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    with caplog.at_level(logging.WARNING):
        with pytest.raises(BrowserSourceUnavailable):
            await lifecycle.close()

    assert events.count("temp:cleanup") >= 1
    failure_lines = [
        record.getMessage()
        for record in caplog.records
        if "browser process cleanup failed" in record.getMessage()
    ]
    assert failure_lines
    assert all("RuntimeError" in line and "stop boom" in line for line in failure_lines)


@pytest.mark.asyncio
async def test_close_reclaims_temp_profile_when_process_survives_stop() -> None:
    # Timeout path: stop() returns but the process is still alive — the bounded
    # retry gives up, yet both attempts must still reclaim the profile.
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = _RecordingProcessManager(_SurvivingProcess(), events)
    browser._temp_directory_manager = _RecordingTempDirectoryManager(events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    with pytest.raises(BrowserSourceUnavailable):
        await lifecycle.close()

    assert events.count("process:stop") == 2
    assert events.count("temp:cleanup") == 2
    assert lifecycle.phase is PydollChromiumPhase.FAILED


@pytest.mark.asyncio
async def test_close_reclaims_temp_profile_when_no_process_handle_exists() -> None:
    # Path D: startup failed after Pydoll created the temp profile but before a
    # process handle existed; the old guard returned True without cleaning up.
    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = SimpleNamespace(_process=None)
    browser._temp_directory_manager = _RecordingTempDirectoryManager(events)
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    await lifecycle.close()

    assert events.count("temp:cleanup") == 1
    assert lifecycle.phase is PydollChromiumPhase.CLOSED


@pytest.mark.asyncio
async def test_temp_profile_cleanup_failure_is_named_without_failing_close(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Profile hygiene stays best-effort: a failing cleanup is logged with its
    # reason but never flips an otherwise successful close into FAILED.
    import logging

    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = _RecordingProcessManager(_SelfExitedProcess(), events)
    browser._temp_directory_manager = _RecordingTempDirectoryManager(
        events, cleanup_error=PermissionError("locked")
    )
    lifecycle = _lifecycle(browser)
    await lifecycle.start()

    with caplog.at_level(logging.WARNING):
        await lifecycle.close()

    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert any(
        "temporary profile cleanup failed" in record.getMessage()
        and "PermissionError" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.asyncio
async def test_self_exited_browser_process_leaves_no_real_profile_directory(
    tmp_path: Path,
) -> None:
    # Issue #3 evidence harness: a real OS process that crashes on its own and
    # a real profile tree on disk. Before the fix the directory survived close().
    pytest.importorskip("pydoll.browser.managers")
    from pydoll.browser.managers import TempDirectoryManager

    process = subprocess.Popen(
        [sys.executable, "-c", "raise SystemExit(3)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 10
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert process.poll() == 3

    events: list[str] = []
    browser = _Browser(events, _Tab("old", events))
    browser._browser_process_manager = _RecordingProcessManager(process, events)
    profile_directory = tmp_path / f"{lifecycle_module.PYDOLL_TEMP_PROFILE_PREFIX}fixture01"
    profile_directory.mkdir()
    manager = TempDirectoryManager(
        temp_dir_factory=lambda: _TrackedProfileDirectory(str(profile_directory))
    )
    tracked = manager.create_temp_dir()
    (Path(tracked.name) / "Default").mkdir()
    (Path(tracked.name) / "Default" / "Preferences").write_text("{}", encoding="utf-8")
    (Path(tracked.name) / "BrowserMetrics").mkdir()
    files_before = sorted(path.name for path in Path(tracked.name).rglob("*") if path.is_file())
    assert files_before == ["Preferences"]
    browser._temp_directory_manager = manager

    lifecycle = _lifecycle(browser)
    await lifecycle.start()
    await lifecycle.close()

    # The vendor manager performs the deletion silently; the evidence is the
    # filesystem itself (before: 1 file inside the profile tree, after: gone).
    assert lifecycle.phase is PydollChromiumPhase.CLOSED
    assert not Path(tracked.name).exists()


def test_sweep_reclaims_only_stale_app_owned_profile_directories(tmp_path: Path) -> None:
    prefix = lifecycle_module.PYDOLL_TEMP_PROFILE_PREFIX
    stale = tmp_path / f"{prefix}stale0001"
    stale.mkdir()
    (stale / "Default").mkdir()
    dead_owner = tmp_path / f"{prefix}dead0001"
    dead_owner.mkdir()
    (dead_owner / "SingletonLock").symlink_to("fixturehost-4294967")
    live_owner = tmp_path / f"{prefix}live0001"
    live_owner.mkdir()
    (live_owner / "SingletonLock").symlink_to("fixturehost-4242")
    young = tmp_path / f"{prefix}young001"
    young.mkdir()
    foreign = tmp_path / "tmpForeign01"
    foreign.mkdir()
    link_target = tmp_path / "link-target"
    link_target.mkdir()
    prefixed_link = tmp_path / f"{prefix}link0001"
    prefixed_link.symlink_to(link_target)

    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    (proc_root / "4242").mkdir()

    now = time.time()
    os.utime(stale, (now - 90_000, now - 90_000))
    os.utime(dead_owner, (now - 600, now - 600))
    os.utime(live_owner, (now - 600, now - 600))

    reclaimed = lifecycle_module.reclaim_stale_pydoll_temp_profiles(
        temp_root=tmp_path,
        proc_root=proc_root,
        min_age_seconds=300,
        ownerless_age_seconds=86_400,
    )

    assert reclaimed == 2
    assert not stale.exists()
    assert not dead_owner.exists()
    assert young.exists()
    assert live_owner.exists()
    assert foreign.exists()
    assert link_target.exists()
    assert prefixed_link.is_symlink()


def test_sweep_requires_ownerless_age_when_liveness_is_indeterminate(tmp_path: Path) -> None:
    # Without a /proc-style view (non-Linux hosts) ownership cannot be proven
    # dead, so only very old directories may be reclaimed.
    owned = tmp_path / f"{lifecycle_module.PYDOLL_TEMP_PROFILE_PREFIX}older01"
    owned.mkdir()
    os.utime(owned, (time.time() - 3600, time.time() - 3600))

    reclaimed = lifecycle_module.reclaim_stale_pydoll_temp_profiles(
        temp_root=tmp_path,
        proc_root=tmp_path / "no-such-proc",
        min_age_seconds=300,
        ownerless_age_seconds=86_400,
    )

    assert reclaimed == 0
    assert owned.exists()


def test_startup_sweep_runs_once_per_process_and_never_blocks_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("pydoll.browser")
    calls: list[str] = []

    def fake_sweep(**_kwargs: object) -> int:
        calls.append("sweep")
        return 0

    monkeypatch.setattr(lifecycle_module, "reclaim_stale_pydoll_temp_profiles", fake_sweep)
    monkeypatch.setattr(lifecycle_module, "_stale_temp_profile_sweep_done", False)
    runtime = lifecycle_module._load_pydoll_runtime()
    lifecycle_module._load_pydoll_runtime()
    assert calls == ["sweep"]
    assert runtime.browser_factory is not None

    def exploding_sweep(**_kwargs: object) -> int:
        raise OSError("tmp unavailable")

    monkeypatch.setattr(lifecycle_module, "reclaim_stale_pydoll_temp_profiles", exploding_sweep)
    monkeypatch.setattr(lifecycle_module, "_stale_temp_profile_sweep_done", False)
    recovered = lifecycle_module._load_pydoll_runtime()
    assert recovered.browser_factory is not None


def test_runtime_factory_gives_ephemeral_profiles_an_app_owned_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("pydoll.browser")
    # Keep this construction hermetic: the once-per-process sweep must not run
    # against the real temp root from an unrelated unit test.
    monkeypatch.setattr(lifecycle_module, "_stale_temp_profile_sweep_done", True)
    runtime = lifecycle_module._load_pydoll_runtime()
    browser = runtime.browser_factory(options=runtime.options_factory())
    temp_manager = getattr(browser, "_temp_directory_manager")
    created = temp_manager.create_temp_dir()
    try:
        assert Path(created.name).name.startswith(lifecycle_module.PYDOLL_TEMP_PROFILE_PREFIX)
    finally:
        temp_manager.cleanup()
