"""A Mac click on a listed control goes through Accessibility (AXPress) first and the
pointer only when the control offers no action or the action fails; double clicks,
text boxes and clicks by sight stay the pointer's. The Mac's APIs are faked
(tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import pytest

from tests.mac_fakes import Node, load_desktop


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    return d


def _calculator(d, **seven):
    """A Calculator whose 7 key shows 7 on the display when pressed."""
    display = Node("AXStaticText", (10, 10, 200, 40), AXValue="0")

    def press() -> None:
        display.attrs["AXValue"] = "7"

    key = Node("AXButton", (10, 100, 40, 40), AXTitle="7", AXOnPress=press, **seven)
    win = Node("AXWindow", (0, 0, 230, 400), AXTitle="Calculator", kids=[display, key])
    d.mac.add_app(600, "Calculator", win)
    d.mac.front_pid = 600
    return key, display


def _mouse_downs(d):
    return [
        e
        for e in d.mac.posted
        if e.get("mouse") in ("kCGEventLeftMouseDown", "kCGEventRightMouseDown")
    ]


def test_a_listed_button_is_pressed_through_accessibility(d):
    key, display = _calculator(d, AXActions=["AXPress"])
    out = d.run("desktop_click", {"name": "7", "app": "Calculator"}, "")
    assert (key, "AXPress") in d.mac.actions
    assert _mouse_downs(d) == []  # no pointer click
    assert display.attrs["AXValue"] == "7" and "the page changed" in out


def test_a_numbered_item_is_pressed_through_accessibility_too(d):
    key, _ = _calculator(d, AXActions=["AXPress"])
    d.run("desktop_elements", {"app": "Calculator"}, "")
    d.run("desktop_click", {"id": 1, "app": "Calculator"}, "")
    assert (key, "AXPress") in d.mac.actions and _mouse_downs(d) == []


@pytest.mark.parametrize(
    "seven",
    [
        {},  # offers no action
        {"AXActions": ["AXPress"], "AXFails": ["AXPress"]},  # the app refuses it
    ],
)
def test_the_pointer_clicks_when_accessibility_cant(d, seven):
    _calculator(d, **seven)
    d.run("desktop_click", {"name": "7", "app": "Calculator"}, "")
    assert [e["at"] for e in _mouse_downs(d)] == [(30, 120)]  # the key's centre


def test_a_double_click_is_always_the_pointers(d):
    key, _ = _calculator(d, AXActions=["AXPress"])
    d.run("desktop_click", {"name": "7", "app": "Calculator", "double": True}, "")
    assert (key, "AXPress") not in d.mac.actions
    assert [e["clicks"] for e in _mouse_downs(d)] == [1, 2]


def test_a_right_click_opens_the_controls_menu_where_offered(d):
    key, _ = _calculator(d, AXActions=["AXPress", "AXShowMenu"])
    d.run("desktop_click", {"name": "7", "app": "Calculator", "right": True}, "")
    assert (key, "AXShowMenu") in d.mac.actions and _mouse_downs(d) == []


def test_a_text_box_is_clicked_not_confirmed(d):
    box = Node(
        "AXTextField",
        (10, 10, 200, 30),
        AXSubrole="AXSearchField",
        AXPlaceholderValue="Search",
        AXActions=["AXConfirm"],  # would submit the search
    )
    win = Node("AXWindow", (0, 0, 300, 300), AXTitle="Notes", kids=[box])
    d.mac.add_app(700, "Notes", win)
    d.run("desktop_click", {"name": "Search", "app": "Notes"}, "")
    assert d.mac.actions == [(win, "AXRaise")]  # only the focus's raise
    assert [e["at"] for e in _mouse_downs(d)] == [(110, 25)]


def test_a_press_that_changes_nothing_still_says_so(d):
    key, display = _calculator(d, AXActions=["AXPress"])
    key.attrs["AXOnPress"] = None  # pressed, but the app does nothing
    out = d.run("desktop_click", {"name": "7", "app": "Calculator"}, "")
    assert (key, "AXPress") in d.mac.actions
    assert "nothing on the page changed" in out


def test_a_click_by_sight_is_the_pointers(d):
    key, _ = _calculator(d, AXActions=["AXPress"])
    d.run("desktop_elements", {"app": "Calculator"}, "")
    # desktop_point's payload: the description and the point it found
    d.execute("click", {"name": "the seven key", "app": "Calculator", "at": [30, 120]})
    assert (key, "AXPress") not in d.mac.actions
    assert [e["at"] for e in _mouse_downs(d)] == [(30, 120)]


def test_pilots_cursor_flies_to_a_control_pressed_through_accessibility(d):
    key, _ = _calculator(d, AXActions=["AXPress"])
    d.GLIDE = True
    try:
        d.run("desktop_click", {"name": "7", "app": "Calculator"}, "")
    finally:
        d.GLIDE = False
    assert (key, "AXPress") in d.mac.actions and _mouse_downs(d) == []
    assert (d.CURSOR["x"], d.CURSOR["y"], d.CURSOR["state"]) == (30, 120, "click")
    moves = [e["at"] for e in d.mac.posted if e.get("mouse") == "kCGEventMouseMoved"]
    assert moves and moves[-1] == (30, 120)  # the real pointer flew there too
