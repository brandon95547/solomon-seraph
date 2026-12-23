"""`solomon gui`: the HUD's Vite dev server, and Solomon's server when none runs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from solomon.cli import gui_cmd


def _run(tmp_path: Path, *, api_up: bool, args: list[str]):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    process = mock.Mock(spec=subprocess.Popen)
    process.pid = 4321
    process.poll.return_value = None
    process.wait.return_value = 0
    with (
        mock.patch.object(gui_cmd, "_frontend_dir", return_value=frontend),
        mock.patch.object(gui_cmd, "_port_free", return_value=True),
        mock.patch.object(gui_cmd, "_ensure_frontend_dependencies"),
        mock.patch.object(
            gui_cmd.shutil, "which", side_effect=lambda name: f"/bin/{name}"
        ),
        mock.patch.object(gui_cmd.subprocess, "Popen", return_value=process) as popen,
        mock.patch.object(gui_cmd, "_api_healthy", return_value=api_up),
        mock.patch.object(gui_cmd, "_wait_for_port", return_value=True),
        mock.patch.object(gui_cmd, "_stop") as stop,
        mock.patch.object(gui_cmd.webbrowser, "open") as open_browser,
        mock.patch.dict(os.environ, {"VITE_API_URL": "http://stale.example"}),
    ):
        result = CliRunner().invoke(gui_cmd.gui, args)
    return result, frontend, popen, stop, open_browser


def test_hud_uses_the_same_origin_proxy_and_starts_the_server(tmp_path: Path):
    result, frontend, popen, stop, open_browser = _run(
        tmp_path,
        api_up=False,
        args=["--frontend-port", "5180", "--api-port", "8123", "--no-browser"],
    )
    assert result.exit_code == 0, result.output
    server, hud = (c.args[0] for c in popen.call_args_list)
    assert server == [sys.executable, "-m", "solomon.cli", "serve", "--port", "8123"]
    assert hud[-3:] == ["--port", "5180", "--strictPort"]
    env = popen.call_args_list[1].kwargs["env"]
    assert env["VITE_API_URL"] == ""
    assert env["OPENJARVIS_VITE_PROXY_TARGET"] == "http://127.0.0.1:8123"
    assert popen.call_args_list[1].kwargs["cwd"] == frontend
    assert stop.call_count == 2  # both children stopped on the way out
    open_browser.assert_not_called()


def test_no_server_starts_only_the_hud(tmp_path: Path):
    result, _, popen, _, _ = _run(
        tmp_path, api_up=False, args=["--no-server", "--no-browser"]
    )
    assert result.exit_code == 0, result.output
    assert popen.call_count == 1
    assert "dev" in popen.call_args.args[0]


def test_a_running_server_is_reused(tmp_path: Path):
    result, _, popen, _, open_browser = _run(tmp_path, api_up=True, args=[])
    assert result.exit_code == 0, result.output
    assert popen.call_count == 1
    open_browser.assert_called_once_with("http://127.0.0.1:5173/solomon")


def test_a_busy_port_is_refused(tmp_path: Path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    with (
        mock.patch.object(gui_cmd, "_frontend_dir", return_value=frontend),
        mock.patch.object(gui_cmd.shutil, "which", return_value="/bin/npm"),
        mock.patch.object(gui_cmd, "_port_free", return_value=False),
    ):
        result = CliRunner().invoke(gui_cmd.gui, [])
    assert result.exit_code != 0
    assert "in use" in result.output
