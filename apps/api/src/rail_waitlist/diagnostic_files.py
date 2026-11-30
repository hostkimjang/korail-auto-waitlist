"""Permission rules shared by every diagnostic file the app writes outside its logs."""

from __future__ import annotations

import stat
from pathlib import Path


def secure_output_directory(path: Path) -> None:
    path.chmod(0o700)
    if stat.S_IMODE(path.stat().st_mode) != 0o700:
        raise PermissionError(f"could not restrict output directory permissions: {path}")


def secure_output_file(path: Path) -> None:
    try:
        path.chmod(0o600)
        if stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise PermissionError(f"could not restrict output file permissions: {path}")
    except OSError:
        path.unlink(missing_ok=True)
        raise
