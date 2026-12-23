"""A Mac window whose tree names few controls also lists the words it shows, read
on the Mac with Vision from a picture of that window alone, numbered and
clickable; desktop_point looks for written words there before any cloud model.
The Mac's APIs are faked (tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import pytest

from tests.mac_fakes import Node, load_desktop

# Lines as Vision gives them: normalized boxes, origin bottom-left, in a window at
# (0, 0) sized 400 x 300 points.
_LINES = [
    ("Open file", (0.1, 0.8, 0.5, 0.1)),  # centre (140, 45)
    ("Containers Give feedback", (0.1, 0.5, 0.6, 0.1)),  # centre (160, 135)
    ("Update", (0.7, 0.81, 0.2, 0.1)),  # same row as "Open file", to its right
]


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    return d


def _canvas(d, named=1, title="Canvas"):
    """An app that draws its own controls: *named* buttons in its tree."""
    keys = [
        Node("AXButton", (300, 250 + i, 20, 20), AXTitle=f"B{i}") for i in range(named)
    ]
    win = Node("AXWindow", (0, 0, 400, 300), AXTitle=title, kids=keys)
    d.mac.add_app(650, title, win)
    d.mac.front_pid = 650
    d.mac.screen_text = list(_LINES)
    return win


def _clicks(d):
    return [e["at"] for e in d.mac.posted if e.get("mouse") == "kCGEventLeftMouseDown"]


def test_a_thin_windows_words_are_listed_after_its_controls(d):
    win = _canvas(d)
    page = d.run("desktop_elements", {"app": "Canvas"}, "")["page"]
    assert page["elements"] == [
        "#1 Button B0",
        "#2 Text Open file",  # rows top to bottom, left to right
        "#3 Text Update",
        "#4 Text Containers Give feedback",
    ]
    assert d.mac.pictures == [id(win)]  # that window alone
    assert d.mac.recognized[0][1] == 1  # Vision's fast level
    assert "note" not in page


def test_a_window_that_names_its_controls_isnt_read_for_words(d):
    _canvas(d, named=5)
    page = d.run("desktop_elements", {"app": "Canvas"}, "")["page"]
    assert len(page["elements"]) == 5 and d.mac.recognized == []


def test_a_listed_word_is_clicked_at_its_centre(d):
    _canvas(d)
    d.run("desktop_elements", {"app": "Canvas"}, "")
    out = d.run("desktop_click", {"id": 2, "app": "Canvas"}, "")
    assert out.startswith("Clicked “Open file”") and _clicks(d) == [(140, 45)]
    d.mac.posted.clear()
    d.run("desktop_click", {"name": "update", "app": "Canvas"}, "")
    assert _clicks(d) == [(320, 42)]


def test_a_name_not_in_the_tree_is_looked_for_in_the_words(d):
    _canvas(d, named=6)
    d.run("desktop_click", {"name": "Open file", "app": "Canvas"}, "")
    assert _clicks(d) == [(140, 45)]


def test_a_browser_page_is_never_read_for_words(d):
    links = [
        Node("AXLink", (10, 100 + 30 * i, 80, 20), AXTitle=f"L{i}") for i in range(6)
    ]
    page = Node("AXWebArea", (0, 80, 400, 220), AXTitle="Page", kids=links)
    win = Node("AXWindow", (0, 0, 400, 300), AXTitle="Page", kids=[page])
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.screen_text = list(_LINES)
    out = d.run("desktop_click", {"name": "Open file", "app": "Chrome"}, "")
    assert "couldn't find" in out and d.mac.recognized == [] and _clicks(d) == []


def test_without_screen_recording_a_thin_window_says_so(d):
    _canvas(d)
    d.mac.screen_ok = False
    page = d.run("desktop_elements", {"app": "Canvas"}, "")["page"]
    assert page["elements"] == ["#1 Button B0"] and d.mac.recognized == []
    assert "Screen Recording" in page["note"] and "few controls" in page["note"]


def _no_cloud(d, monkeypatch):
    from solomon.server import vision_mode

    def look(*a, **k):
        raise AssertionError("a picture went to a vision model")

    monkeypatch.setattr(vision_mode, "look", look)


@pytest.mark.parametrize(
    ("target", "at"),
    [
        ("the Update button", (320, 42)),  # a whole line
        ('the "Give feedback" link', (215, 135)),  # just those words of a line
        ("the “open FILE” text", (140, 45)),
    ],
)
def test_pointing_at_written_words_needs_no_cloud_model(d, monkeypatch, target, at):
    _canvas(d, named=6)
    _no_cloud(d, monkeypatch)
    out = d.run("desktop_point", {"target": target, "app": "Canvas"}, "")
    assert out.startswith("Clicked") and _clicks(d) == [at]


def test_a_description_not_written_there_goes_to_the_vision_model(d, monkeypatch):
    from PIL import Image

    from solomon.server import vision_mode

    _canvas(d, named=6)
    asked = []
    monkeypatch.setattr(d._os, "grab", lambda box: Image.new("RGB", (400, 300)))
    monkeypatch.setattr(vision_mode, "look", lambda *a, **k: asked.append(1) or "NONE")
    out = d.run("desktop_point", {"target": "the heart icon", "app": "Canvas"}, "")
    assert asked == [1] and "couldn't see" in out
