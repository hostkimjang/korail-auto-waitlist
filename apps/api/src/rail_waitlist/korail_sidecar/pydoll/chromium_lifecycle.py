"""Own Pydoll Chromium, tab, and network-listener resources transactionally."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
import sys
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, cast

from ...file_logging import sanitize_log_text
from ..browser_contracts import BrowserSourceUnavailable
from ..chromium_launch import chromium_sandbox_arguments
from .cdp_stealth import capture_stack_stealth_evidence

logger = logging.getLogger(__name__)

DEDICATED_PROFILE_MARKER_FILENAME = ".rail-waitlist-korail-profile"
DEDICATED_PROFILE_MARKER_CONTENT = "rail-waitlist-korail-browser-profile-v1\n"
DEDICATED_PROFILE_SINGLETON_NAMES = (
    "SingletonLock",
    "SingletonSocket",
    "SingletonCookie",
)
# Ephemeral profiles get this app-owned prefix instead of tempfile's bare "tmp"
# so leftovers of hard-killed process generations are unambiguously reclaimable
# at the next startup without touching foreign /tmp entries (GitHub issue #3).
PYDOLL_TEMP_PROFILE_PREFIX = "railwait-korail-browser-"
# Timetable searches from the container's Linux Chrome are refused even when no
# Runtime command is sent. This exact Mac UA was verified for one search in the
# isolated container probe (card t_9eda32ce) and applies to the read-only search
# browser alone. Keep the string byte-identical to the probed value.
KORAIL_CHROMIUM_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
# Younger than the floor a directory may belong to a sibling process that just
# started (Chrome has not written SingletonLock yet); never reclaimed.
STALE_TEMP_PROFILE_MIN_AGE_SECONDS = 300.0
# Without a provable owner (no /proc view, missing SingletonLock) only profiles
# older than this conservative age are treated as abandoned.
STALE_TEMP_PROFILE_OWNERLESS_AGE_SECONDS = 86_400.0


class PydollBrowserProfileMode(StrEnum):
    """Choose disposable state or an app-owned persistent browser profile."""

    EPHEMERAL = "ephemeral"
    DEDICATED_AUTO = "dedicated_auto"
    DEDICATED_MANUAL = "dedicated_manual"


class PydollChromiumPhase(StrEnum):
    """Explicit lifecycle state for one single-use Pydoll browser session."""

    NEW = "new"
    STARTING = "starting"
    READY = "ready"
    ROTATING = "rotating"
    CLOSING = "closing"
    FAILED = "failed"
    CLOSED = "closed"


def browser_profile_mode_setting() -> PydollBrowserProfileMode:
    """Read the closed profile mode without accepting browser-default directories."""

    raw_value = os.environ.get(
        "KORAIL_BROWSER_PROFILE_MODE",
        PydollBrowserProfileMode.EPHEMERAL.value,
    )
    try:
        return PydollBrowserProfileMode(raw_value.strip().lower())
    except ValueError as error:
        raise BrowserSourceUnavailable("browser_profile") from error


def dedicated_browser_profile_directory(*, headless: bool) -> Path | None:
    """Return a validated app-owned profile or keep Pydoll's temporary profile."""

    if browser_profile_mode_setting() is PydollBrowserProfileMode.EPHEMERAL:
        return None
    if headless:
        raise BrowserSourceUnavailable("browser_profile")

    configured = os.environ.get("KORAIL_BROWSER_PROFILE_DIR", "").strip()
    if not configured:
        raise BrowserSourceUnavailable("browser_profile")
    profile = Path(configured)
    marker = profile / DEDICATED_PROFILE_MARKER_FILENAME
    try:
        if not profile.is_absolute() or profile.is_symlink() or not profile.is_dir():
            raise BrowserSourceUnavailable("browser_profile")
        resolved = profile.resolve(strict=True)
        if marker.is_symlink() or not marker.is_file():
            raise BrowserSourceUnavailable("browser_profile")
        if marker.read_text(encoding="ascii") != DEDICATED_PROFILE_MARKER_CONTENT:
            raise BrowserSourceUnavailable("browser_profile")
        if not os.access(resolved, os.R_OK | os.W_OK | os.X_OK):
            raise BrowserSourceUnavailable("browser_profile")
        if os.name != "nt" and resolved.stat().st_mode & 0o077:
            raise BrowserSourceUnavailable("browser_profile")
    except BrowserSourceUnavailable:
        raise
    except (OSError, UnicodeError) as error:
        raise BrowserSourceUnavailable("browser_profile") from error
    return resolved


def cleanup_dedicated_profile_singletons(*, headless: bool) -> None:
    """Remove only stale Chrome symlinks after this owner has stopped its process."""

    profile = dedicated_browser_profile_directory(headless=headless)
    if profile is None:
        return
    try:
        for name in DEDICATED_PROFILE_SINGLETON_NAMES:
            singleton = profile / name
            if singleton.is_symlink():
                singleton.unlink()
            elif singleton.exists():
                raise BrowserSourceUnavailable("browser_profile")
    except BrowserSourceUnavailable:
        raise
    except OSError as error:
        raise BrowserSourceUnavailable("browser_profile") from error


def _pid_is_alive(pid: int, *, proc_root: Path) -> bool | None:
    """True/False from a /proc view, else ``os.kill(pid, 0)``; None when unknown."""

    if proc_root.is_dir():
        return (proc_root / str(pid)).exists()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def _chrome_process_uses_profile(profile: Path, *, proc_root: Path) -> bool | None:
    """True when a Chrome-like process runs with this exact ``--user-data-dir``.

    Returns None when the process table cannot be inspected (no /proc-style
    view), so callers fail closed instead of guessing that no process holds
    the profile.
    """

    if not proc_root.is_dir():
        return None
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    target = os.fsencode(profile)
    for entry in entries:
        if not entry.name.isascii() or not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        arguments = raw.split(b"\0")
        if not arguments or not arguments[0]:
            continue
        if b"chrom" not in os.path.basename(arguments[0]).lower():
            continue
        for index, argument in enumerate(arguments):
            if argument == b"--user-data-dir=" + target:
                return True
            if (
                argument == b"--user-data-dir"
                and index + 1 < len(arguments)
                and arguments[index + 1] == target
            ):
                return True
    return False


def cleanup_dedicated_profile_singletons_before_launch(
    *,
    headless: bool,
    proc_root: Path | None = None,
    event_logger: logging.Logger = logger,
) -> list[str]:
    """Remove stale Singleton* symlinks only when no live Chrome holds the profile.

    A hard-killed Chrome generation leaves its Singleton* symlinks behind and
    the post-close cleanup never runs, so the next launch in the same adapter
    can stall. The lock is removed only when the SingletonLock PID is provably
    dead (or absent) and no Chrome-like process uses this exact user-data-dir.
    Occupied, undeterminable, or non-symlink entries are all preserved and the
    launch proceeds on the existing path. Logs carry filenames and reason
    codes only, never lock targets, PIDs, or profile paths.
    """

    profile = dedicated_browser_profile_directory(headless=headless)
    if profile is None:
        return []
    process_root = Path(proc_root) if proc_root is not None else Path("/proc")
    lock_pid = _singleton_lock_owner_pid(profile)
    if lock_pid is not None and _pid_is_alive(lock_pid, proc_root=process_root) is True:
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_skipped "
            "reason=lock_pid_alive removed=0"
        )
        return []
    chrome_uses_profile = _chrome_process_uses_profile(profile, proc_root=process_root)
    if chrome_uses_profile is True:
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_skipped "
            "reason=chrome_process_found removed=0"
        )
        return []
    if chrome_uses_profile is None:
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_skipped "
            "reason=occupancy_unknown removed=0"
        )
        return []
    present = [
        name for name in DEDICATED_PROFILE_SINGLETON_NAMES if os.path.lexists(profile / name)
    ]
    if not present:
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_checked "
            "removed=0 reason=no_singletons"
        )
        return []
    if any(not (profile / name).is_symlink() for name in present):
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_skipped "
            "reason=non_symlink_singleton_preserved removed=0"
        )
        return []
    reason = (
        "lock_pid_dead_and_no_chrome_process"
        if lock_pid is not None
        else "no_lock_and_no_chrome_process"
    )
    removed: list[str] = []
    for name in present:
        try:
            (profile / name).unlink()
        except OSError as error:
            event_logger.warning(
                "KORAIL Pydoll event=dedicated_singleton_prelaunch_cleanup_failed "
                "name=%s reason=%s",
                name,
                type(error).__name__,
            )
            continue
        removed.append(name)
    if removed:
        event_logger.info(
            "KORAIL Pydoll event=dedicated_singleton_prelaunch_cleaned removed=%s reason=%s",
            ",".join(removed),
            reason,
        )
    return removed


def _owned_browser_process_state(browser: object | None) -> str:
    """Report whether the owned Chromium process is alive, exited, or unknown."""

    if browser is None:
        return "unknown"
    manager = getattr(browser, "_browser_process_manager", None)
    process = getattr(manager, "_process", None) if manager is not None else None
    poll = getattr(process, "poll", None) if process is not None else None
    if not callable(poll):
        return "unknown"
    try:
        return "alive" if poll() is None else "exited"
    except Exception:
        return "unknown"


def _browser_debug_port_state(browser: object | None) -> str:
    """Probe the owned Chromium debug port without logging any address value."""

    port = getattr(browser, "_connection_port", None) if browser is not None else None
    if type(port) is not int or not 1 <= port <= 65535:
        return "unknown"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return "responding"
    except OSError:
        return "unresponsive"


class _ChromiumOptions(Protocol):
    headless: bool
    browser_preferences: dict[str, bool]
    binary_location: str

    def add_argument(self, argument: str) -> None: ...


class _PydollTab(Protocol):
    network_events_enabled: bool

    async def _execute_command(self, command: dict[str, object]) -> object: ...

    async def enable_network_events(self) -> object: ...

    async def disable_network_events(self) -> object: ...

    async def on(
        self,
        event: object,
        callback: Callable[[dict[str, Any]], None],
    ) -> int: ...

    async def remove_callback(self, callback_id: int) -> object: ...

    async def close(self) -> object: ...


class _PydollBrowser(Protocol):
    async def __aenter__(self) -> object: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: object,
    ) -> object: ...

    async def start(self) -> _PydollTab: ...

    async def new_tab(self) -> _PydollTab: ...

    async def stop(self) -> object: ...

    async def close(self) -> object: ...


class _PydollBrowserFactory(Protocol):
    def __call__(self, *, options: _ChromiumOptions) -> _PydollBrowser: ...


class _ChromiumOptionsConfigurer(Protocol):
    def __call__(self, options: object, *, headless: bool) -> None: ...


@dataclass(frozen=True)
class PydollChromiumRuntime:
    """Lazily imported Pydoll factories needed to start Chromium."""

    browser_factory: _PydollBrowserFactory
    options_factory: Callable[[], _ChromiumOptions]


PydollRuntimeLoader = Callable[[], PydollChromiumRuntime]
PydollResponseEventLoader = Callable[[], object]
PydollResponseCallback = Callable[[dict[str, Any]], None]


def chromium_launch_argv_text(command: list[str]) -> str:
    """Project the exact Popen argv through a closed value allowlist, without changing it."""
    safe_flags = {
        "--headless",
        "--headless=new",
        "--no-sandbox",
        "--disable-save-password-bubble",
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--restore-last-session",
        "--profile-directory=Default",
    }
    masked_flags = {
        "--proxy-server",
        "--user-data-dir",
        "--profile-directory",
        "--password",
        "--user-agent",
    }
    binaries = {"chrome", "chromium", "chromium-browser", "google-chrome", "Google Chrome"}
    binary = Path(command[0]).name if command else ""
    safe = [binary if binary in binaries else "[REDACTED]"]
    for arg in command[1:]:
        name, separator, value = arg.partition("=")
        if arg in safe_flags or (
            name == "--remote-debugging-port"
            and separator
            and value.isascii()
            and value.isdecimal()
            and 0 < len(value) <= 5
        ):
            safe.append(arg)
        elif name in masked_flags:
            safe.append(f"{name}=[REDACTED]" if separator else name)
        else:
            safe.append("[REDACTED]")
    return sanitize_log_text(" ".join(safe))


def _load_pydoll_runtime() -> PydollChromiumRuntime:
    # Startup hygiene first: reclaim temp profiles that hard-killed process
    # generations abandoned before this process launches any Chromium (issue #3).
    _sweep_stale_temp_profiles_once()
    try:
        from pydoll.browser import Chrome
        from pydoll.browser.managers import BrowserProcessManager, TempDirectoryManager
        from pydoll.browser.options import ChromiumOptions
    except ImportError as error:
        raise BrowserSourceUnavailable("browser_import") from error

    # Pydoll 2.23.1 logs raw argv at DEBUG before invoking our process creator.
    logging.getLogger(BrowserProcessManager.__module__).setLevel(logging.WARNING)

    def create_process(command: list[str]) -> subprocess.Popen[bytes]:
        # Pydoll 2.23.1 captures both streams but never drains them. Chromium can
        # block on a full stderr pipe before answering CDP. Raw browser output
        # is not an application diagnostic and may contain provider material.
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logger.info("KORAIL Chromium launch argv: %s", chromium_launch_argv_text(command))
        return process

    def create_browser(*, options: _ChromiumOptions) -> _PydollBrowser:
        # Pydoll's default chooses an unchecked port from a small fixed range and
        # may attach to another browser. Ask the OS for a free loopback port;
        # releasing it before Chrome binds still leaves a small allocation race.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            connection_port = reservation.getsockname()[1]
        browser = Chrome(options=cast(ChromiumOptions, options), connection_port=connection_port)
        # The pinned Chrome constructor does not expose the base-class manager
        # argument. Replace its unused manager before starting this instance.
        browser._browser_process_manager = BrowserProcessManager(process_creator=create_process)
        # The pinned Chrome constructor hides the temp-directory manager too.
        # Ephemeral profiles get an app-owned prefix so leftovers of hard-killed
        # process generations are unambiguously reclaimable at startup (issue #3).
        browser._temp_directory_manager = TempDirectoryManager(
            temp_dir_factory=_prefixed_temp_directory
        )
        return cast(_PydollBrowser, browser)

    return PydollChromiumRuntime(
        browser_factory=create_browser,
        options_factory=cast(Callable[[], _ChromiumOptions], ChromiumOptions),
    )


def _prefixed_temp_directory() -> tempfile.TemporaryDirectory[str]:
    """Create one app-named ephemeral profile directory (issue #3 hygiene)."""
    return tempfile.TemporaryDirectory(prefix=PYDOLL_TEMP_PROFILE_PREFIX)


def _singleton_lock_owner_pid(profile: Path) -> int | None:
    """Read Chrome's ``SingletonLock`` ``hostname-pid`` symlink when present."""
    try:
        target = os.readlink(profile / "SingletonLock")
    except OSError:
        return None
    _, separator, pid_text = target.rpartition("-")
    if not separator or not pid_text.isascii() or not pid_text.isdigit():
        return None
    return int(pid_text)


def _profile_owner_alive(profile: Path, *, proc_root: Path) -> bool | None:
    """True when the locking PID exists, False when absent, None when unknown.

    ``None`` means undetermined (no lock file, or no /proc-style view such as a
    non-Linux host); callers must treat it as the safe direction and fall back
    to the age threshold instead of deleting. A recycled PID that happens to
    exist reads as alive and only delays reclamation, which stays conservative.
    """
    pid = _singleton_lock_owner_pid(profile)
    if pid is None or not proc_root.is_dir():
        return None
    return (proc_root / str(pid)).exists()


def reclaim_stale_pydoll_temp_profiles(
    *,
    temp_root: Path | None = None,
    proc_root: Path | None = None,
    min_age_seconds: float = STALE_TEMP_PROFILE_MIN_AGE_SECONDS,
    ownerless_age_seconds: float = STALE_TEMP_PROFILE_OWNERLESS_AGE_SECONDS,
    event_logger: logging.Logger = logger,
) -> int:
    """Delete temp profiles abandoned by dead process generations, nothing else.

    Guards (GitHub issue #3): only real (non-symlink) direct children of the
    temp root whose names start with :data:`PYDOLL_TEMP_PROFILE_PREFIX`, older
    than ``min_age_seconds``, and either provably owner-less (their
    ``SingletonLock`` PID is absent from ``proc_root``) or, when ownership
    cannot be determined, older than ``ownerless_age_seconds``.
    """
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    process_root = Path(proc_root) if proc_root is not None else Path("/proc")
    now = time.time()
    try:
        candidates = sorted(root.iterdir())
    except OSError as error:
        event_logger.warning(
            "KORAIL Pydoll event=stale_temp_profile_sweep_skipped reason=%s",
            type(error).__name__,
        )
        return 0
    reclaimed = 0
    for candidate in candidates:
        if not candidate.name.startswith(PYDOLL_TEMP_PROFILE_PREFIX):
            continue
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        try:
            age_seconds = now - candidate.stat().st_mtime
        except OSError:
            continue
        if age_seconds < min_age_seconds:
            continue
        owner_alive = _profile_owner_alive(candidate, proc_root=process_root)
        if owner_alive:
            continue
        if owner_alive is None and age_seconds < ownerless_age_seconds:
            continue
        owner_state = "dead" if owner_alive is False else "unknown"
        try:
            shutil.rmtree(candidate)
        except OSError as error:
            event_logger.warning(
                "KORAIL Pydoll event=stale_temp_profile_reclaim_failed name=%s reason=%s",
                candidate.name,
                type(error).__name__,
            )
            continue
        reclaimed += 1
        event_logger.info(
            "KORAIL Pydoll event=stale_temp_profile_reclaimed name=%s age_seconds=%.0f owner=%s",
            candidate.name,
            age_seconds,
            owner_state,
        )
    return reclaimed


_stale_temp_profile_sweep_done = False


def _sweep_stale_temp_profiles_once() -> None:
    """Run startup reclamation once per process; never block a browser launch."""
    global _stale_temp_profile_sweep_done
    if _stale_temp_profile_sweep_done:
        return
    _stale_temp_profile_sweep_done = True
    try:
        reclaimed = reclaim_stale_pydoll_temp_profiles()
    except Exception as error:  # noqa: BLE001 -- hygiene must never gate launching.
        logger.warning(
            "KORAIL Pydoll event=stale_temp_profile_sweep_failed reason=%s",
            type(error).__name__,
        )
        return
    if reclaimed:
        logger.info(
            "KORAIL Pydoll event=stale_temp_profile_sweep_completed reclaimed=%d",
            reclaimed,
        )


def _load_response_received_event() -> object:
    from pydoll.protocol.network.events import NetworkEvent

    return NetworkEvent.RESPONSE_RECEIVED


def set_chromium_binary(options: object) -> None:
    """Apply the explicit or bundled Chromium binary without logging its path."""
    chromium_options = cast(_ChromiumOptions, options)
    configured = os.environ.get("KORAIL_BROWSER_CHROMIUM_EXECUTABLE_PATH", "").strip()
    if configured:
        path = Path(configured)
        if not path.is_file():
            raise BrowserSourceUnavailable("browser_binary")
        chromium_options.binary_location = str(path)
        return
    playwright_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/ms-playwright"))
    candidates = sorted(playwright_root.glob("chromium-*/chrome-linux/chrome"), reverse=True)
    if candidates:
        chromium_options.binary_location = str(candidates[0])


def configure_chromium_options(
    options: object,
    *,
    headless: bool,
    allow_dedicated_profile: bool = True,
) -> None:
    """Apply the shared safe Chromium defaults used by probe and real sessions.

    ``allow_dedicated_profile`` marks the authentication browser in every profile
    mode. The read-only search browser and the isolated probes pass ``False``.
    """
    chromium_options = cast(_ChromiumOptions, options)
    chromium_options.headless = headless
    chromium_options.browser_preferences = {
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
        "profile.password_manager_leak_detection": False,
    }
    chromium_options.add_argument("--disable-save-password-bubble")
    # KORAIL scores credential submissions as macro traffic; a CDP-controlled Chrome
    # otherwise reports navigator.webdriver=true on every request. This flag is the
    # dependency-free suppression.
    chromium_options.add_argument("--disable-blink-features=AutomationControlled")
    if not allow_dedicated_profile:
        # The authentication browser keeps Chrome's own identity. All six recorded
        # logins that carried this override ended in -8003, on two installations,
        # while the last logins without it succeeded (docs/INCIDENTS.md, 2026-12-29).
        chromium_options.add_argument(f"--user-agent={KORAIL_CHROMIUM_USER_AGENT}")
    profile = (
        dedicated_browser_profile_directory(headless=headless) if allow_dedicated_profile else None
    )
    if profile is not None:
        chromium_options.add_argument(f"--user-data-dir={profile}")
        chromium_options.add_argument("--profile-directory=Default")
        chromium_options.add_argument("--disable-sync")
        chromium_options.add_argument("--restore-last-session")
    for argument in chromium_sandbox_arguments():
        chromium_options.add_argument(argument)
    if os.name != "nt" and sys.platform.startswith("linux"):
        # Linux containers have no GPU, so Chrome reports no WebGL context.
        # KORAIL's search flow then answers the /web_s/ lookup with
        # macro_err1 and renders -2000. SwiftShader restores a WebGL
        # context (software rendered) and the same search returned rows
        # in two container runs. Host Chrome keeps its real GPU path.
        chromium_options.add_argument("--use-angle=swiftshader")
        chromium_options.add_argument("--enable-unsafe-swiftshader")
    set_chromium_binary(chromium_options)


async def finish_owned_cleanup(cleanup: Awaitable[object]) -> None:
    """Finish owned cleanup even when the awaiting task is cancelled repeatedly."""
    pending_cancellation: asyncio.CancelledError | None = None
    cleanup_task: asyncio.Future[object] = asyncio.ensure_future(cleanup)
    while not cleanup_task.done():
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError as error:
            if pending_cancellation is None:
                pending_cancellation = error
    cleanup_task.result()
    if pending_cancellation is not None:
        raise pending_cancellation


async def cleanup_pydoll_tab_listener(
    tab: object | None,
    callback_id: int | None,
    network_events_enabled_by_owner: bool,
    *,
    event_logger: logging.Logger = logger,
) -> None:
    """Release one listener binding without exposing backend or request details."""
    if tab is None:
        return
    pydoll_tab = cast(_PydollTab, tab)
    if callback_id is not None:
        try:
            await pydoll_tab.remove_callback(callback_id)
        except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
            event_logger.warning("KORAIL Pydoll network callback cleanup failed")
    if network_events_enabled_by_owner:
        try:
            await pydoll_tab.disable_network_events()
        except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
            event_logger.warning("KORAIL Pydoll network event cleanup failed")


class PydollChromiumLifecycle:
    """Single-use owner for one Pydoll browser and its active tab binding."""

    def __init__(
        self,
        *,
        headless: bool,
        on_response: PydollResponseCallback | None,
        attach_network_listener: bool = True,
        runtime_loader: PydollRuntimeLoader | None = None,
        response_event_loader: PydollResponseEventLoader | None = None,
        options_configurer: _ChromiumOptionsConfigurer = configure_chromium_options,
        owns_dedicated_profile: bool = True,
        dedicated_profile_proc_root: Path | None = None,
        event_logger: logging.Logger = logger,
    ) -> None:
        if attach_network_listener and on_response is None:
            raise ValueError("on_response is required when network listener attachment is enabled")
        self._headless = headless
        self._on_response = on_response
        self._attach_listener_on_start = attach_network_listener
        self._runtime_loader = runtime_loader or _load_pydoll_runtime
        self._response_event_loader = response_event_loader or _load_response_received_event
        self._options_configurer = options_configurer
        self._owns_dedicated_profile = owns_dedicated_profile
        self._dedicated_profile_proc_root = dedicated_profile_proc_root
        self._event_logger = event_logger
        self._phase = PydollChromiumPhase.NEW
        self._browser: _PydollBrowser | None = None
        self._tab: _PydollTab | None = None
        self._callback_id: int | None = None
        self._network_events_enabled_by_owner = False
        self._retired_tabs: list[_PydollTab] = []
        self._close_task: asyncio.Task[None] | None = None

    @property
    def phase(self) -> PydollChromiumPhase:
        return self._phase

    @property
    def browser(self) -> object | None:
        return self._browser

    @browser.setter
    def browser(self, value: object | None) -> None:
        self._browser = cast(_PydollBrowser | None, value)
        self._promote_compat_binding_if_ready()

    @property
    def tab(self) -> object | None:
        return self._tab

    @tab.setter
    def tab(self, value: object | None) -> None:
        self._tab = cast(_PydollTab | None, value)
        self._promote_compat_binding_if_ready()

    @property
    def callback_id(self) -> int | None:
        return self._callback_id

    @callback_id.setter
    def callback_id(self, value: int | None) -> None:
        self._callback_id = value

    @property
    def network_events_enabled_by_owner(self) -> bool:
        return self._network_events_enabled_by_owner

    @network_events_enabled_by_owner.setter
    def network_events_enabled_by_owner(self, value: bool) -> None:
        self._network_events_enabled_by_owner = value

    async def _observe_new_tab(self, tab: _PydollTab) -> None:
        # Preserve the INFO marker used by operators; the env key is retired.
        self._event_logger.info("KORAIL CDP stack stealth disabled by KORAIL_BROWSER_CDP_STEALTH")
        await capture_stack_stealth_evidence(
            lambda command: tab._execute_command(command),
            stage="install_current_document",
            event_logger=self._event_logger,
        )

    async def start(self) -> object:
        """Start Chromium and commit the first tab only after listener attachment succeeds."""
        if self._phase is not PydollChromiumPhase.NEW:
            raise BrowserSourceUnavailable("browser_lifecycle")
        self._phase = PydollChromiumPhase.STARTING
        try:
            if self._owns_dedicated_profile:
                # Clear stale Singleton* left by a hard-killed generation before
                # Chrome can stall on them; occupied profiles are left alone.
                cleanup_dedicated_profile_singletons_before_launch(
                    headless=self._headless,
                    proc_root=self._dedicated_profile_proc_root,
                    event_logger=self._event_logger,
                )
            runtime = self._runtime_loader()
            options = runtime.options_factory()
            self._options_configurer(options, headless=self._headless)
            browser = runtime.browser_factory(options=options)
            self._browser = browser
            await browser.__aenter__()
            tab = await browser.start()
            await self._observe_new_tab(tab)
            callback_id: int | None = None
            enabled_by_owner = False
            if self._attach_listener_on_start:
                callback_id, enabled_by_owner = await self.attach_network_listener(tab)
            self._tab = tab
            self._callback_id = callback_id
            self._network_events_enabled_by_owner = enabled_by_owner
            self._phase = PydollChromiumPhase.READY
            return tab
        except BaseException as error:
            # Snapshot process/port state before close() stops the process,
            # so the log records the state that caused the failure.
            process_state = _owned_browser_process_state(self._browser)
            port_state = _browser_debug_port_state(self._browser)
            await self.close(raise_on_failure=False)
            if isinstance(error, Exception):
                self._event_logger.info(
                    "KORAIL Chromium startup failure observation "
                    "failure_layer=browser_failed process_state=%s port_state=%s",
                    process_state,
                    port_state,
                )
            if isinstance(error, BrowserSourceUnavailable):
                raise
            if not isinstance(error, Exception):
                raise
            raise BrowserSourceUnavailable("browser_launch") from error

    async def replace_tab(self) -> object:
        """Prepare a replacement binding before swapping and retiring the previous tab."""
        browser = self._browser
        old_tab = self._tab
        if self._phase is not PydollChromiumPhase.READY or browser is None or old_tab is None:
            raise BrowserSourceUnavailable("browser_lifecycle")
        self._phase = PydollChromiumPhase.ROTATING
        new_tab: _PydollTab | None = None
        callback_id: int | None = None
        enabled_by_owner = False
        try:
            new_tab = await browser.new_tab()
            await self._observe_new_tab(new_tab)
            callback_id, enabled_by_owner = await self.attach_network_listener(new_tab)
        except BaseException:
            try:
                if new_tab is not None:
                    await finish_owned_cleanup(
                        self._retire_tab(new_tab, callback_id, enabled_by_owner)
                    )
            finally:
                self._phase = PydollChromiumPhase.READY
            raise

        old_callback_id = self._callback_id
        old_enabled_by_owner = self._network_events_enabled_by_owner
        self._tab = new_tab
        self._callback_id = callback_id
        self._network_events_enabled_by_owner = enabled_by_owner
        self._phase = PydollChromiumPhase.READY
        await finish_owned_cleanup(self._retire_tab(old_tab, old_callback_id, old_enabled_by_owner))
        return new_tab

    async def attach_network_listener(self, tab: object) -> tuple[int, bool]:
        """Attach one callback transactionally and return ownership metadata."""
        pydoll_tab = cast(_PydollTab, tab)
        enabled_by_owner = False
        callback_id: int | None = None
        try:
            if not pydoll_tab.network_events_enabled:
                enabled_by_owner = True
                await pydoll_tab.enable_network_events()
            response_event = self._response_event_loader()
            callback = self._on_response
            if callback is None:
                raise BrowserSourceUnavailable("browser_lifecycle")

            def on_current_tab_response(event: dict[str, Any]) -> None:
                # Pydoll can deliver a queued event after remove_callback returns.
                # A retired tab must never contribute evidence to its successor.
                if self._tab is pydoll_tab:
                    callback(event)

            callback_id = await pydoll_tab.on(response_event, on_current_tab_response)
            return callback_id, enabled_by_owner
        except BaseException:
            await finish_owned_cleanup(
                cleanup_pydoll_tab_listener(
                    pydoll_tab,
                    callback_id,
                    enabled_by_owner,
                    event_logger=self._event_logger,
                )
            )
            raise

    async def close(self, *, raise_on_failure: bool = True) -> None:
        """Finish each close attempt under cancellation and retry one total fallback failure."""
        for _attempt in range(2):
            close_task = self._close_task
            if close_task is None or (
                close_task.done() and self._phase is PydollChromiumPhase.FAILED
            ):
                self._phase = PydollChromiumPhase.CLOSING
                close_task = asyncio.create_task(self._close_resources())
                self._close_task = close_task
            await finish_owned_cleanup(close_task)
            if self._phase is not PydollChromiumPhase.FAILED:
                return
        if raise_on_failure:
            raise BrowserSourceUnavailable("browser_close")

    async def _close_resources(self) -> None:
        browser = self._browser
        tab = self._tab
        callback_id = self._callback_id
        enabled_by_owner = self._network_events_enabled_by_owner
        try:
            await cleanup_pydoll_tab_listener(
                tab,
                callback_id,
                enabled_by_owner,
                event_logger=self._event_logger,
            )
            await self._retry_retired_tabs()
            browser_closed = browser is None or await self._close_browser(browser)
            # Only a browser this lifecycle actually started may be followed
            # by unguarded singleton cleanup. When no browser object was
            # created, the pre-launch guard may have preserved an occupied
            # profile; close() must not delete that live lock on the way out.
            if browser is not None and browser_closed and self._owns_dedicated_profile:
                cleanup_dedicated_profile_singletons(headless=self._headless)
        except BaseException:
            self._phase = PydollChromiumPhase.FAILED
            raise
        if browser_closed:
            self._browser = None
            self._tab = None
            self._callback_id = None
            self._network_events_enabled_by_owner = False
            self._retired_tabs.clear()
            self._phase = PydollChromiumPhase.CLOSED
        else:
            self._phase = PydollChromiumPhase.FAILED

    async def _retire_tab(
        self,
        tab: _PydollTab,
        callback_id: int | None,
        enabled_by_owner: bool,
    ) -> None:
        await cleanup_pydoll_tab_listener(
            tab,
            callback_id,
            enabled_by_owner,
            event_logger=self._event_logger,
        )
        try:
            await tab.close()
        except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
            self._event_logger.warning("KORAIL Pydoll tab cleanup failed")
            if all(retired is not tab for retired in self._retired_tabs):
                self._retired_tabs.append(tab)

    async def _retry_retired_tabs(self) -> None:
        still_open: list[_PydollTab] = []
        for tab in self._retired_tabs:
            try:
                await tab.close()
            except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
                self._event_logger.warning("KORAIL Pydoll retired tab cleanup failed")
                still_open.append(tab)
        self._retired_tabs = still_open

    async def _close_browser(self, browser: _PydollBrowser) -> bool:
        connection_closed = True
        try:
            await browser.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
            try:
                await browser.stop()
            except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
                try:
                    await browser.close()
                except Exception:  # noqa: BLE001 -- optional backend exceptions are not stable.
                    self._event_logger.warning("KORAIL Pydoll browser cleanup failed")
                    connection_closed = False
        process_stopped = await self._stop_owned_process_if_running(browser)
        return connection_closed and process_stopped

    async def _stop_owned_process_if_running(self, browser: _PydollBrowser) -> bool:
        # Pydoll 2.23.1 __aexit__ skips stop() when CDP ping fails, even if its
        # owned Chrome process is still alive. Its close() only closes the socket.
        # The ephemeral user-data-dir is reclaimed inside stop() only, so every
        # exit below -- already-dead process, raising stop, surviving process, or
        # missing handle -- must still clean the profile (GitHub issue #3: /tmp
        # grew until the container's tmp limit evicted the adapter).
        manager = getattr(browser, "_browser_process_manager", None)
        process = getattr(manager, "_process", None)
        poll = getattr(process, "poll", None)
        stop = getattr(manager, "stop_process", None)
        try:
            if callable(poll) and callable(stop) and poll() is None:
                self._event_logger.warning("KORAIL Pydoll event=browser_process_cleanup_fallback")
                await finish_owned_cleanup(asyncio.to_thread(stop))
                if poll() is None:
                    raise RuntimeError("owned browser process survived cleanup")
            return True
        except Exception as error:  # noqa: BLE001 -- optional backend exceptions are not stable.
            # Name the failure: the old generic line left operators no way to
            # see why a profile leaked (issue #3 evidence gap).
            self._event_logger.warning(
                "KORAIL Pydoll browser process cleanup failed reason=%s detail=%s",
                type(error).__name__,
                sanitize_log_text(error),
            )
            return False
        finally:
            await self._cleanup_owned_temp_directory(browser)

    async def _cleanup_owned_temp_directory(self, browser: _PydollBrowser) -> None:
        """Reclaim the owned ephemeral profile; never flips the close outcome."""
        temp_manager = getattr(browser, "_temp_directory_manager", None)
        cleanup = getattr(temp_manager, "cleanup", None)
        if not callable(cleanup):
            return
        try:
            await finish_owned_cleanup(asyncio.to_thread(cleanup))
        except Exception as error:  # noqa: BLE001 -- optional backend exceptions are not stable.
            self._event_logger.warning(
                "KORAIL Pydoll temporary profile cleanup failed reason=%s detail=%s",
                type(error).__name__,
                sanitize_log_text(error),
            )

    def _promote_compat_binding_if_ready(self) -> None:
        if (
            self._phase is PydollChromiumPhase.NEW
            and self._browser is not None
            and self._tab is not None
        ):
            self._phase = PydollChromiumPhase.READY


async def probe_pydoll_chromium(*, headless: bool = True) -> None:
    """Probe an isolated Chromium without locking the operator's live auth profile."""
    lifecycle = PydollChromiumLifecycle(
        headless=headless,
        on_response=None,
        attach_network_listener=False,
        owns_dedicated_profile=False,
        options_configurer=lambda options, *, headless: configure_chromium_options(
            options,
            headless=headless,
            allow_dedicated_profile=False,
        ),
    )
    primary_error: BaseException | None = None
    try:
        await lifecycle.start()
    except BaseException as error:
        primary_error = error
        raise
    finally:
        if primary_error is None:
            await lifecycle.close()
