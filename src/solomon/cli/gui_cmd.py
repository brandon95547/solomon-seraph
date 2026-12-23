"""``solomon gui`` -- the HUD on Vite's dev server (hot reload), for working on the HUD.

Solomon itself serves the built HUD (/solomon); this is only for development.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import click

# How often to re-check that the API is still up while the HUD runs, and how
# many failed checks in a row mean the server this command started is gone
# (one slow answer from a busy server proves nothing).
_API_POLL_SECONDS = 5.0
_API_FAILURES_BEFORE_DOWN = 3


def _frontend_dir() -> Path | None:
    """The source checkout's frontend directory."""
    configured = os.environ.get("OPENJARVIS_FRONTEND_DIR")
    candidates = [Path(configured)] if configured else []
    candidates.append(Path(__file__).resolve().parents[3] / "frontend")
    for candidate in candidates:
        if candidate.is_dir() and (candidate / "package.json").is_file():
            return candidate
    return None


def _port_free(port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", port))
    except OSError:
        return False
    return True


def _api_healthy(port: int, timeout: float = 3.0) -> bool:
    """Is Solomon's server answering on *port*?"""
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/health", timeout=timeout
        ) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _wait_for_port(
    process: subprocess.Popen, host: str, port: int, timeout: float = 20.0
) -> bool:
    """Wait for this launch's process to listen on *port*."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return process.poll() is None
        except OSError:
            time.sleep(0.2)
    return False


def _ensure_frontend_dependencies(frontend: Path, npm: str) -> None:
    """Install the HUD's dependencies when this checkout has none yet."""
    vite = frontend / "node_modules" / ".bin" / "vite"
    if vite.exists():
        return
    click.echo("Installing the HUD's dependencies...", err=True)
    result = subprocess.run(
        [npm, "install", "--no-audit", "--no-fund"], cwd=frontend, check=False
    )
    if result.returncode != 0:
        raise click.ClickException(
            "Could not install the HUD's dependencies. "
            "Run `npm install` in the frontend directory."
        )


def _stop(process: subprocess.Popen) -> None:
    """Stop a child and everything it started (npm -> node on every platform)."""
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        process.kill()


def _spawn(cmd: list[str], **kwargs) -> subprocess.Popen:  # noqa: ANN003
    """A child in its own process group, so _stop reaches its children too."""
    kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)  # noqa: S603


@click.command()
@click.option(
    "--frontend-port", default=5173, show_default=True, type=click.IntRange(1, 65535)
)
@click.option(
    "--api-port", default=8000, show_default=True, type=click.IntRange(1, 65535)
)
@click.option("--no-server", is_flag=True, help="Do not start Solomon's server.")
@click.option("--no-browser", is_flag=True, help="Only start the HUD.")
def gui(frontend_port: int, api_port: int, no_server: bool, no_browser: bool) -> None:
    """Start the HUD and open it in the default browser (source checkouts)."""
    frontend = _frontend_dir()
    if frontend is None:
        raise click.ClickException(
            "The HUD is not in this installation: run this from a source checkout."
        )
    npm = shutil.which("npm")
    if npm is None:
        raise click.ClickException(
            "Node.js/npm is required for the HUD. Install Node.js 22 or newer."
        )
    if not _port_free(frontend_port):
        raise click.ClickException(
            f"Port {frontend_port} is in use. Stop that app, or choose another "
            "port with --frontend-port."
        )
    _ensure_frontend_dependencies(frontend, npm)

    children: list[subprocess.Popen] = []
    server = None
    if not no_server and not _api_healthy(api_port):
        server = _spawn(
            [sys.executable, "-m", "solomon.cli", "serve", "--port", str(api_port)],
            cwd=frontend.parent,
        )
        children.append(server)

    env = os.environ.copy()
    # Browser requests go through Vite's same-origin proxy at any HUD port.
    # VITE_API_URL is exposed to browser code, so clear an inherited override.
    env["VITE_API_URL"] = ""
    env["OPENJARVIS_VITE_PROXY_TARGET"] = f"http://127.0.0.1:{api_port}"
    hud = _spawn(
        [npm, "run", "dev", "--", "--host", "127.0.0.1"]
        + ["--port", str(frontend_port), "--strictPort"],
        cwd=frontend,
        env=env,
    )
    children.append(hud)
    previous = signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        # A cold Vite at login, next to the server's start, can need more than 20 s.
        if not _wait_for_port(hud, "127.0.0.1", frontend_port, timeout=90):
            raise click.ClickException("The HUD did not start on its port.")
        url = f"http://127.0.0.1:{frontend_port}/solomon"
        click.echo(f"Solomon's HUD is ready: {url}", err=True)
        if not no_browser:
            webbrowser.open(url)
        failures = 0
        while True:
            try:
                hud.wait(timeout=_API_POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
            if server is None or _api_healthy(api_port):
                failures = 0
                continue
            failures += 1
            if failures >= _API_FAILURES_BEFORE_DOWN:
                click.echo(
                    "Solomon's server stopped; closing the HUD. "
                    "Run 'solomon gui' again.",
                    err=True,
                )
                raise SystemExit(1)
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous)
        for child in reversed(children):
            _stop(child)
