"""Evidence-only screenshot observation for login attempts (card t_6af54778, round 2).

User-directed active visual observation (12-16 지시): bounded ``Page.captureScreenshot``
shots at fixed attempt moments so the next production login leaves images a human
(vision pass) can read — verdict inputs stay exactly what they were. Modelled on
the protection-screenshot pipeline (``login_protection_capture.py``): hard size
cap, strict PNG magic check, private exclusive write, retention prune, and
fail-open everywhere. The switch is read at every capture point and defaults
off, so production traffic pays nothing until it is deliberately enabled —
harness-first rollout, and always-on production use stays a separate approval.

Secrets stay out of the images' paper trail: markers carry the moment token,
byte count, sha256 and file name only — no pixel contents, no URLs, no values.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping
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

# A shot is evidence, never a blocker: the CDP round trip is bounded under the
# same discipline as the stealth-probe budget, so a wedged renderer cannot
# extend the login critical path or eat the owner submission window.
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


def _prune(directory: Path, keep: int, target: Path) -> None:
    existing = sorted(
        path
        for path in directory.glob("login-observation-*.png")
        if path != target and _SCREENSHOT_NAME.fullmatch(path.name)
    )
    for stale in existing[: max(0, len(existing) - keep + 1)]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            logger.warning("KORAIL login screenshot prune failed name=%s", stale.name)


def _decode_png(response: object) -> bytes:
    result = response.get("result") if isinstance(response, Mapping) else None
    screenshot = result.get("data") if isinstance(result, Mapping) else None
    if not isinstance(screenshot, str) or len(screenshot) > (_MAX_PNG_BYTES + 2) // 3 * 4:
        raise ValueError("invalid screenshot size")
    data = base64.b64decode(screenshot, validate=True)
    if len(data) > _MAX_PNG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid screenshot format")
    return data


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

    if moment not in MOMENTS:
        event_logger.info(
            "KORAIL login screenshot observation moment=%s outcome=failed reason=invalid_moment",
            moment if _MOMENT_TOKEN.fullmatch(moment) else "invalid",
        )
        return
    try:
        if not login_screenshot_observation_enabled():
            # Switch off is the product default: silent zero-overhead path.
            return
        directory = observation_screenshot_directory()
        if directory is None:
            event_logger.info(
                "KORAIL login screenshot observation moment=%s "
                "outcome=disabled reason=no_writable_log_dir",
                moment,
            )
            return
        try:
            async with asyncio.timeout(budget_seconds):
                response = await execute_command(
                    {
                        "method": "Page.captureScreenshot",
                        "params": {"format": "png", "captureBeyondViewport": False},
                    }
                )
        except TimeoutError:
            event_logger.info(
                "KORAIL login screenshot observation moment=%s outcome=failed reason=timeout",
                moment,
            )
            return
        data = _decode_png(response)
        target = directory / observation_screenshot_filename(moment, now())
        _write_private_png(target, data)
    except Exception:  # noqa: BLE001 -- evidence must never replace a login verdict.
        event_logger.info(
            "KORAIL login screenshot observation moment=%s outcome=failed",
            moment,
        )
        return
    try:
        _prune(directory, keep if keep is not None else screenshot_retention_limit(), target)
    except OSError:
        event_logger.warning("KORAIL login screenshot retention failed")
    event_logger.info(
        "KORAIL login screenshot observation moment=%s outcome=saved "
        "name=%s bytes=%d sha256=%s path=%s",
        moment,
        target.name,
        len(data),
        hashlib.sha256(data).hexdigest(),
        target,
    )
