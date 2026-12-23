"""The HUD is served prebuilt by Solomon's server (/solomon), so no Node runs while
Solomon does. This builds it when the build is missing or older than its sources.

The build lands in src/solomon/server/static (vite.config.ts, outDir). Node and npm
are needed only to build: once built, Solomon starts with Python alone.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger("solomon.desktop")

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
BUILT = Path(__file__).resolve().parent / "server" / "static" / "index.html"
# What the build is made from; a change to any of these means a rebuild.
_SOURCES = ("src", "public", "index.html", "package.json", "vite.config.ts")
# Set once ensure_built has finished, so the window never opens on a half-written build.
ready = threading.Event()


def _newest(path: Path) -> float:
    if path.is_file():
        return path.stat().st_mtime
    return max((p.stat().st_mtime for p in path.rglob("*") if p.is_file()), default=0.0)


def stale(frontend: Path = FRONTEND, built: Path = BUILT) -> bool:
    """True when there is no build, or a source changed after it was made."""
    if not built.is_file():
        return True
    if not frontend.is_dir():  # an install without the sources: use what is there
        return False
    made = built.stat().st_mtime
    return any(
        _newest(frontend / name) > made
        for name in _SOURCES
        if (frontend / name).exists()
    )


def ensure_built(frontend: Path = FRONTEND, built: Path = BUILT) -> bool:
    """Build the HUD if it is missing or stale. True when a build is there to serve."""
    try:
        return _build(frontend, built)
    finally:
        ready.set()


def _build(frontend: Path, built: Path) -> bool:
    if not stale(frontend, built):
        return True
    npm = shutil.which("npm")
    if npm is None:
        log.warning("The HUD needs a build, but npm isn't installed (Node.js 22+)")
        return built.is_file()
    try:
        if not (frontend / "node_modules").is_dir():
            log.info("Installing the HUD's packages")
            subprocess.run(
                [npm, "ci", "--no-audit", "--no-fund"],
                cwd=frontend,
                check=True,
                capture_output=True,
            )
        log.info("Building the HUD")
        subprocess.run(
            [npm, "run", "build"], cwd=frontend, check=True, capture_output=True
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", b"") or b""
        log.warning(
            "Building the HUD failed: %s %s",
            exc,
            detail.decode("utf-8", "replace")[-800:],
        )
    return built.is_file()
