"""The desktop app starts the server, and opens the HUD it serves in one window."""

from __future__ import annotations

from pathlib import Path

import pytest

solomon_desktop = pytest.importorskip("solomon.solomon_desktop")


def test_ensure_services_starts_only_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The HUD is built once and served by the server: no Node runs with Solomon."""
    from solomon import hud_build

    calls: list[list[str]] = []
    built: list[int] = []

    def fake_popen(cmd, **_kwargs):
        calls.append(list(cmd))
        return object()

    opened = iter([False, True])
    monkeypatch.setattr(solomon_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(solomon_desktop, "ROOT", tmp_path)
    monkeypatch.setattr(solomon_desktop, "_CHILDREN", [])
    monkeypatch.setattr(solomon_desktop, "_api_port", lambda: 8123)
    monkeypatch.setattr(solomon_desktop, "_port_open", lambda _p: next(opened, True))
    monkeypatch.setattr(solomon_desktop.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(hud_build, "ensure_built", lambda: built.append(1))

    solomon_desktop.ensure_services()

    expected_py = str(tmp_path / ".venv" / "bin" / "python")
    assert calls == [[expected_py, "-m", "solomon.cli", "serve", "--port", "8123"]]
    assert built == [1]
    assert solomon_desktop.hud_url() == "http://127.0.0.1:8123/solomon"


def _ready(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from solomon import hud_build

    done = threading.Event()
    done.set()
    monkeypatch.setattr(hud_build, "ready", done)


def _join_hud_threads() -> None:
    import threading

    for t in threading.enumerate():
        if t.name == "solomon-open-hud":
            t.join(timeout=5)


def test_open_hud_deduplicates_rapid_clicks(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    gate = threading.Event()
    calls: list[list[str]] = []

    monkeypatch.setattr(solomon_desktop, "_hud_window", lambda: 0)
    monkeypatch.setattr(solomon_desktop, "_hud_command", lambda url: ["browser", url])
    monkeypatch.setattr(solomon_desktop, "_is_solomon", lambda _p: gate.wait(2))
    _ready(monkeypatch)
    monkeypatch.setattr(solomon_desktop.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        solomon_desktop.subprocess, "Popen", lambda cmd, **_k: calls.append(list(cmd))
    )

    for _ in range(5):
        solomon_desktop.open_hud()
    gate.set()
    _join_hud_threads()

    assert len(calls) == 1


def test_open_hud_rechecks_window_before_launching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []
    focus_checks = iter([False, True])
    focus_count = 0

    def fake_focus() -> bool:
        nonlocal focus_count
        focus_count += 1
        return next(focus_checks, True)

    monkeypatch.setattr(solomon_desktop, "_focus_hud", fake_focus)
    monkeypatch.setattr(solomon_desktop, "_hud_command", lambda url: ["browser", url])
    monkeypatch.setattr(solomon_desktop, "_is_solomon", lambda _p: True)
    _ready(monkeypatch)
    monkeypatch.setattr(
        solomon_desktop.subprocess, "Popen", lambda cmd, **_k: calls.append(list(cmd))
    )

    solomon_desktop.open_hud()
    _join_hud_threads()

    assert focus_count == 2
    assert calls == []
