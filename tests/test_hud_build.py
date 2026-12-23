"""The HUD is rebuilt only when its build is missing or older than its sources."""

from __future__ import annotations

import os
from pathlib import Path

from solomon import hud_build


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    front = tmp_path / "frontend"
    (front / "src").mkdir(parents=True)
    (front / "src" / "main.tsx").write_text("x")
    (front / "package.json").write_text("{}")
    built = tmp_path / "static" / "index.html"
    return front, built


def _age(path: Path, seconds: float) -> None:
    t = path.stat().st_mtime - seconds
    os.utime(path, (t, t))


def test_a_missing_build_is_stale(tmp_path):
    front, built = _tree(tmp_path)
    assert hud_build.stale(front, built)


def test_a_build_newer_than_its_sources_is_fresh(tmp_path):
    front, built = _tree(tmp_path)
    for p in (front / "src" / "main.tsx", front / "package.json"):
        _age(p, 60)
    built.parent.mkdir()
    built.write_text("<title>Solomon</title>")
    assert not hud_build.stale(front, built)
    (front / "src" / "main.tsx").write_text("changed")  # now newer than the build
    assert hud_build.stale(front, built)


def test_without_npm_the_old_build_is_kept(tmp_path, monkeypatch):
    front, built = _tree(tmp_path)
    built.parent.mkdir()
    built.write_text("old")
    _age(built, 60)
    monkeypatch.setattr(hud_build.shutil, "which", lambda _n: None)
    hud_build.ready.clear()
    assert hud_build.ensure_built(front, built) is True
    assert hud_build.ready.is_set() and built.read_text() == "old"
