"""Manual research-mode entry point: screenshot any page from the adapter container.

Run inside the running adapter container to separate "our network or browser" from "KORAIL
server decision" without touching the login flow:

    docker exec <adapter-container> python -m rail_waitlist.korail_page_screenshot_probe \
        --url https://www.korail.com/ticket/login --output /logs/korail-browser-adapter/probe.png

The probe prints masked launch evidence to its own stdout/stderr. It uses a fresh
profile, performs no login, and must be pointed only at a public, credential-free page.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from .diagnostic_files import secure_output_file
from .korail_sidecar.pydoll.chromium_lifecycle import (
    PydollChromiumLifecycle,
    configure_chromium_options,
)

logger = logging.getLogger("rail_waitlist.korail_page_screenshot_probe")
DEFAULT_URL = "https://www.korail.com/ticket/login"
MAX_TIMEOUT_SECONDS = 120


def _https_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        valid = (
            parts.scheme == "https"
            and parts.hostname is not None
            and parts.username is None
            and parts.password is None
            and not parts.query
            and not parts.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise argparse.ArgumentTypeError("url must be public HTTPS without credentials or query")
    return value


def _output_path(value: str) -> Path:
    path = Path(value)
    if path.suffix != ".png" or not path.name:
        raise argparse.ArgumentTypeError("output must be a .png file path")
    return path


def parser() -> argparse.ArgumentParser:
    argument_parser = argparse.ArgumentParser(
        description="Screenshot a page from the adapter container without logging in"
    )
    argument_parser.add_argument("--url", type=_https_url, default=DEFAULT_URL)
    argument_parser.add_argument(
        "--output",
        type=_output_path,
        required=True,
        help="PNG path inside a writable mounted directory, for example the bound logs directory",
    )
    argument_parser.add_argument("--timeout-seconds", type=int, default=30)
    return argument_parser


async def capture(url: str, output: Path, *, timeout_seconds: int) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    lifecycle = PydollChromiumLifecycle(
        headless=True,
        on_response=None,
        attach_network_listener=False,
        owns_dedicated_profile=False,
        # A probe must never take the adapter's dedicated profile lock.
        options_configurer=lambda options, *, headless: configure_chromium_options(
            options,
            headless=headless,
            allow_dedicated_profile=False,
        ),
        event_logger=logger,
    )
    tab = cast(Any, await lifecycle.start())
    try:
        await tab.go_to(url, timeout=timeout_seconds)
        await tab.take_screenshot(path=str(output), beyond_viewport=False)
        secure_output_file(output)
    finally:
        await lifecycle.close(raise_on_failure=False)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if not 1 <= args.timeout_seconds <= MAX_TIMEOUT_SECONDS:
        parser().error(f"--timeout-seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("rail_waitlist").setLevel(logging.INFO)
    try:
        asyncio.run(capture(args.url, args.output, timeout_seconds=args.timeout_seconds))
    except Exception:  # noqa: BLE001 -- a manual probe reports its exit code, not a traceback dump.
        logger.error("KORAIL page screenshot probe failed")
        return 1
    print(f"screenshot written: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
