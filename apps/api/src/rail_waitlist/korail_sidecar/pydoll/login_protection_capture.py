"""Capture a protection verdict without saving unmasked pixels or input values."""

from __future__ import annotations

import base64
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
DEFAULT_RETENTION = 20
MAX_RETENTION = 100
_MAX_PNG_BYTES = 8 * 1024 * 1024
_SCREENSHOT_NAME = re.compile(r"login-protection-\d{8}-\d{6}-\d{6}\.png")

# Mask all inputs regardless of their type (including a password-reveal state), plus
# other editable and embedded surfaces. Use visibility to preserve page layout.
# The rejected tab is about to be disposed; never restore credential visibility.
_MASK_STYLE_ID = "railwait-login-capture-mask"
_MASK_SELECTOR = "input,textarea,select,[contenteditable],iframe,frame,object,embed,canvas,video"
_CHECK_MASK = f"""(() => {{
  if (location.origin !== 'https://www.korail.com' ||
      location.pathname !== '/ticket/login') return false;
  const style = document.getElementById('{_MASK_STYLE_ID}');
  return style?.sheet?.cssRules.length === 1 &&
    [...document.querySelectorAll('{_MASK_SELECTOR}')].every(
      node => getComputedStyle(node).visibility === 'hidden');
}})()"""
_INSTALL_MASK = f"""(async () => {{
  if (location.origin !== 'https://www.korail.com' ||
      location.pathname !== '/ticket/login' || !document.head ||
      document.getElementById('{_MASK_STYLE_ID}')) return false;
  const style = document.createElement('style');
  style.id = '{_MASK_STYLE_ID}';
  style.textContent = '{_MASK_SELECTOR} {{ visibility: hidden !important; }}';
  document.head.append(style);
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return {_CHECK_MASK};
}})()"""


type MaskEvaluator = Callable[[str], Awaitable[object]]
type ScreenshotCommand = Callable[[dict[str, object]], Awaitable[object]]


def protection_screenshot_directory() -> Path | None:
    """Use the service's existing log bind, never a cwd or temp fallback."""
    log_file = os.environ.get("APP_LOG_FILE", "").strip()
    if not log_file:
        return None
    directory = Path(log_file).parent
    if os.name != "posix" or not directory.is_dir():
        return None
    return directory if os.access(directory, os.W_OK | os.X_OK) else None


def screenshot_retention_limit() -> int:
    raw_value = os.environ.get("KORAIL_BROWSER_PROTECTION_SCREENSHOT_RETENTION", "").strip()
    try:
        value = int(raw_value)
    except ValueError:
        return DEFAULT_RETENTION
    return min(max(value, 1), MAX_RETENTION)


def screenshot_filename(now: datetime) -> str:
    timestamp = now.astimezone(KST).strftime("%Y%m%d-%H%M%S-%f")
    return f"login-protection-{timestamp}.png"


def _prune(directory: Path, keep: int, target: Path) -> None:
    existing = sorted(
        path
        for path in directory.glob("login-protection-*.png")
        if path != target and _SCREENSHOT_NAME.fullmatch(path.name)
    )
    for stale in existing[: max(0, len(existing) - keep + 1)]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            logger.warning("KORAIL login protection screenshot prune failed name=%s", stale.name)


async def _mask_confirmed(evaluate: MaskEvaluator, script: str) -> bool:
    result = await evaluate(script)
    outer = result.get("result") if isinstance(result, Mapping) else None
    inner = outer.get("result") if isinstance(outer, Mapping) else None
    return isinstance(inner, Mapping) and inner.get("value") is True


def _write_private_png(target: Path, data: bytes) -> None:
    # Exclusive open: a collision or symlink must never overwrite an existing artifact.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
    except OSError:
        target.unlink(missing_ok=True)
        raise


async def capture_login_protection_screenshot(
    *,
    evaluate: MaskEvaluator,
    execute_command: ScreenshotCommand,
    now: Callable[[], datetime] = lambda: datetime.now(KST),
    keep: int | None = None,
    event_logger: logging.Logger = logger,
) -> str | None:
    """Best-effort, viewport-only capture after denial and before tab cleanup."""
    try:
        directory = protection_screenshot_directory()
        if directory is None:
            event_logger.info("KORAIL login protection screenshot outcome=disabled")
            return None
        if not await _mask_confirmed(evaluate, _INSTALL_MASK):
            event_logger.info("KORAIL login protection screenshot outcome=mask_unverified")
            return None
        # Keep pixels in memory until we re-verify the mask. Cancellation cannot leave
        # a partially written file from a cancelled asynchronous browser write.
        response = await execute_command(
            {
                "method": "Page.captureScreenshot",
                "params": {"format": "png", "captureBeyondViewport": False},
            }
        )
        if not await _mask_confirmed(evaluate, _CHECK_MASK):
            event_logger.info("KORAIL login protection screenshot outcome=mask_unverified")
            return None
        result = response.get("result") if isinstance(response, Mapping) else None
        screenshot = result.get("data") if isinstance(result, Mapping) else None
        if not isinstance(screenshot, str) or len(screenshot) > (_MAX_PNG_BYTES + 2) // 3 * 4:
            raise ValueError("invalid screenshot size")
        data = base64.b64decode(screenshot, validate=True)
        if len(data) > _MAX_PNG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("invalid screenshot format")
        target = directory / screenshot_filename(now())
        _write_private_png(target, data)
    except Exception:  # noqa: BLE001 -- never replace the protection verdict or log raw errors.
        event_logger.info("KORAIL login protection screenshot outcome=failed")
        return None
    try:
        _prune(directory, keep if keep is not None else screenshot_retention_limit(), target)
    except OSError:
        event_logger.warning("KORAIL login protection screenshot retention failed")
    event_logger.info("KORAIL login protection screenshot outcome=saved path=%s", target)
    return str(target)
