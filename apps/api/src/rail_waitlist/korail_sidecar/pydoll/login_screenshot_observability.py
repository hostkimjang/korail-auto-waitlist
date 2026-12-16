"""Bounded, opt-in screenshots for synthetic login observation.

Markers carry file metadata only. An unmasked image may contain visible login
identifiers or other sensitive text. Keep the default off outside offline
harnesses; real-account use requires a separately approved no-secret-pixels design.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo

from ..runtime import boolean_setting

logger = logging.getLogger("rail_waitlist.korail_browser_adapter_service")

# Observation switch (card t_6af54778 round 2): exact true/false, off by
# default — production never sees a shot until someone opts in deliberately.
LOGIN_SCREENSHOT_ENV: Final[str] = "KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION"
RETENTION_ENV: Final[str] = "KORAIL_BROWSER_LOGIN_SCREENSHOT_RETENTION"

# One caller budget for CDP and storage; no login policy reads the result.
LOGIN_SCREENSHOT_BUDGET_SECONDS: Final[float] = 3.0

KST = ZoneInfo("Asia/Seoul")
DEFAULT_RETENTION = 20
MAX_RETENTION = 100
_MAX_PNG_BYTES = 8 * 1024 * 1024
_SCREENSHOT_NAME = re.compile(r"login-observation-[a-z_]+-\d{8}-\d{6}-\d{6}\.png")
_MOMENT_TOKEN = re.compile(r"[a-z_]{1,32}")

# Closed moment vocabulary, pinned by docs/OBSERVABILITY_MARKERS.md:
# pre_input  = login controls found, before credential typing begins
# post_click = the click dispatch succeeded (beside the post-click DOM snapshot)
# give_up    = the attempt records its terminal failure observation (window expiry)
MOMENTS: Final[frozenset[str]] = frozenset({"pre_input", "post_click", "give_up"})

# Cancelling the await cannot interrupt a filesystem syscall. A dedicated
# worker retains its one slot until it really ends; no backlog can accumulate.
_STORAGE_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="login-observation")
_STORAGE_SLOT = threading.BoundedSemaphore(1)


async def _run_storage[**P, T](operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    if not _STORAGE_SLOT.acquire(blocking=False):
        raise RuntimeError("screenshot storage busy")
    try:
        future = _STORAGE_WORKER.submit(operation, *args, **kwargs)
    except BaseException:
        _STORAGE_SLOT.release()
        raise
    future.add_done_callback(lambda _: _STORAGE_SLOT.release())
    return await asyncio.wrap_future(future)


def login_screenshot_observation_enabled() -> bool:
    """Read the observation switch at each capture point; off by default."""

    return boolean_setting(LOGIN_SCREENSHOT_ENV, False)


def observation_screenshot_directory() -> Path | None:
    """Save beside the service's existing log bind, never a cwd or temp fallback."""

    log_file = os.environ.get("APP_LOG_FILE", "").strip()
    if not log_file:
        return None
    directory = Path(log_file).parent
    if os.name != "posix" or not directory.is_dir():
        return None
    return directory if os.access(directory, os.W_OK | os.X_OK) else None


def screenshot_retention_limit() -> int:
    raw_value = os.environ.get(RETENTION_ENV, "").strip()
    try:
        value = int(raw_value)
    except ValueError:
        return DEFAULT_RETENTION
    return min(max(value, 1), MAX_RETENTION)


def observation_screenshot_filename(moment: str, now: datetime) -> str:
    timestamp = now.astimezone(KST).strftime("%Y%m%d-%H%M%S-%f")
    return f"login-observation-{moment}-{timestamp}.png"


def _write_private_png(target: Path, data: bytes) -> None:
    # Exclusive open: a collision or symlink must never overwrite an existing artifact.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
    except OSError:
        target.unlink(missing_ok=True)
        raise


def _prune(directory: Path, keep: int, target: Path) -> bool:
    existing = sorted(
        (
            path
            for path in directory.glob("login-observation-*.png")
            if path != target and _SCREENSHOT_NAME.fullmatch(path.name)
        ),
        key=lambda path: path.stem.split("-", maxsplit=3)[-1],
    )
    pruned = True
    for stale in existing[: max(0, len(existing) - keep + 1)]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pruned = False
    return pruned


def _decode_png(response: object) -> bytes:
    result = response.get("result") if isinstance(response, Mapping) else None
    screenshot = result.get("data") if isinstance(result, Mapping) else None
    if not isinstance(screenshot, str) or len(screenshot) > (_MAX_PNG_BYTES + 2) // 3 * 4:
        raise ValueError("invalid screenshot size")
    data = base64.b64decode(screenshot, validate=True)
    if len(data) > _MAX_PNG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid screenshot format")
    return data


def _store_screenshot(
    response: object, target: Path, keep: int, deadline: float
) -> tuple[int, str, bool]:
    data = _decode_png(response)
    digest = hashlib.sha256(data).hexdigest()
    if time.monotonic() >= deadline:
        raise TimeoutError
    _write_private_png(target, data)
    if time.monotonic() >= deadline:
        raise TimeoutError
    try:
        pruned = _prune(target.parent, keep, target)
    except Exception:  # noqa: BLE001 -- pruning does not invalidate a saved shot.
        pruned = False
    return len(data), digest, pruned


async def capture_login_observation_screenshot(
    *,
    moment: str,
    execute_command: Callable[[dict[str, object]], Awaitable[object]],
    now: Callable[[], datetime] = lambda: datetime.now(KST),
    keep: int | None = None,
    event_logger: logging.Logger = logger,
    budget_seconds: float = LOGIN_SCREENSHOT_BUDGET_SECONDS,
) -> None:
    """Best-effort bounded capture. Never raises into the login path; never gates.

    Marker vocabulary (docs/OBSERVABILITY_MARKERS.md):
    ``outcome=saved`` with name/bytes/sha256/path, ``outcome=disabled`` with
    ``reason=no_writable_log_dir`` when the log bind is unusable, and
    ``outcome=failed`` with ``reason=timeout`` (budget) or ``reason=invalid_moment``
    only — other failures stay bare so no raw exception text reaches the log.
    """

    try:
        if not login_screenshot_observation_enabled():
            return
        if moment not in MOMENTS:
            event_logger.info(
                "KORAIL login screenshot observation moment=%s "
                "outcome=failed reason=invalid_moment",
                moment if _MOMENT_TOKEN.fullmatch(moment) else "invalid",
            )
            return
        deadline = time.monotonic() + budget_seconds
        async with asyncio.timeout(budget_seconds):
            directory = await _run_storage(observation_screenshot_directory)
            if directory is None:
                event_logger.info(
                    "KORAIL login screenshot observation moment=%s "
                    "outcome=disabled reason=no_writable_log_dir",
                    moment,
                )
                return
            response = await execute_command(
                {
                    "method": "Page.captureScreenshot",
                    "params": {"format": "png", "captureBeyondViewport": False},
                }
            )
            target = directory / observation_screenshot_filename(moment, now())
            size, digest, pruned = await _run_storage(
                _store_screenshot,
                response,
                target,
                keep if keep is not None else screenshot_retention_limit(),
                deadline,
            )
    except TimeoutError:
        event_logger.info(
            "KORAIL login screenshot observation moment=%s outcome=failed reason=timeout",
            moment,
        )
        return
    except Exception:  # noqa: BLE001 -- evidence must never replace a login verdict.
        event_logger.info("KORAIL login screenshot observation moment=%s outcome=failed", moment)
        return
    if not pruned:
        event_logger.warning("KORAIL login screenshot retention failed")
    event_logger.info(
        "KORAIL login screenshot observation moment=%s outcome=saved "
        "name=%s bytes=%d sha256=%s path=%s",
        moment,
        target.name,
        size,
        digest,
        target,
    )
