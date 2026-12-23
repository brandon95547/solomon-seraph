"""Small helpers."""

from __future__ import annotations

import subprocess


def open_path(target: str) -> None:
    """Open a file, app or URL the way double-clicking it would (macOS ``open``).

    Raises :class:`OSError` or :class:`subprocess.CalledProcessError` when the
    system refuses, so callers never report something as opened that was not.
    """
    subprocess.run(["open", target], check=True)
