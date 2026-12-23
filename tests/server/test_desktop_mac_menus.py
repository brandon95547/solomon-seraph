"""A Mac app's menu bar: listed one line per menu in desktop_elements, chosen by its
path ('View > Scientific') with the item's own AXPress, never opened on screen;
risky items ask first like risky buttons. The Mac's APIs are faked
(tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import sys

import pytest

from tests.mac_fakes import Node, load_desktop


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    return d


def _item(title, key=None, mods=0, enabled=True, kids=()):
    return Node(
        "AXMenuItem",
        AXTitle=title,
        AXEnabled=enabled,
        AXMenuItemCmdChar=key,
        AXMenuItemCmdModifiers=mods,
        AXActions=["AXPress", "AXPick", "AXCancel"],
        kids=[Node("AXMenu", kids=kids)] if kids else (),
    )


def _top(title, x, *items):
    return Node(
        "AXMenuBarItem",
        (x, 0, 50, 24),
        AXTitle=title,
        kids=[Node("AXMenu", kids=items)],
    )


def _calculator(d):
    """Calculator with its menu bar; returns the menu items by title."""
    items = {
        "Quit Calculator": _item("Quit Calculator", "Q"),
        "Close": _item("Close", "W"),
        "Save Tape As…": _item("Save Tape As…", "S", 1),
        "Undo": _item("Undo", "Z", enabled=False),
        "Copy": _item("Copy", "C"),
        "Basic": _item("Basic", "1"),
        "Scientific": _item("Scientific", "2"),
        "2": _item("2"),
        "Emoji & Symbols": _item("Emoji & Symbols", "E", 24),
    }
    places = _item("Decimal Places", kids=[items["2"]])
    bar = Node(
        "AXMenuBar",
        kids=[
            _top("Apple", 0, _item("Shut Down…"), _item("Restart…")),
            _top("Calculator", 50, items["Quit Calculator"]),
            _top("File", 100, items["Close"], _item(""), items["Save Tape As…"]),
            _top("Edit", 150, items["Undo"], items["Copy"], items["Emoji & Symbols"]),
            _top("View", 200, items["Basic"], items["Scientific"], places),
        ],
    )
    key = Node("AXButton", (10, 100, 40, 40), AXTitle="7")
    win = Node("AXWindow", (0, 30, 230, 400), AXTitle="Calculator", kids=[key])
    app = d.mac.add_app(600, "Calculator", win)
    app.attrs["AXMenuBar"] = bar
    d.mac.front_pid = 600
    return items


def _mouse_downs(d):
    return [e for e in d.mac.posted if e.get("mouse") == "kCGEventLeftMouseDown"]


def _pressed(d):
    return [el.attrs["AXTitle"] for el, a in d.mac.actions if a == "AXPress"]


def test_the_menu_bar_is_listed_one_line_per_menu(d):
    _calculator(d)
    page = d.run("desktop_elements", {"app": "Calculator"}, "")["page"]
    assert page["menus"] == [
        "Menu Calculator: Quit Calculator ⌘Q",
        "Menu File: Close ⌘W, Save Tape As… ⇧⌘S",  # no separator
        "Menu Edit: Copy ⌘C, Emoji & Symbols",  # Undo is greyed out; Fn E unspelled
        "Menu View: Basic ⌘1, Scientific ⌘2, Decimal Places >",
    ]  # the Apple menu (Shut Down, Restart) is left out
    assert page["elements"] == ["#1 Button 7"]  # the menus aren't numbered


@pytest.mark.parametrize(
    ("char", "mods", "key", "want"),
    [
        ("S", 1, 1, "⇧⌘S"),
        ("Q", 2, 12, "⌥⌘Q"),
        ("F", 5, 3, "⌃⇧⌘F"),
        ("\x08", 0, 51, "⌘⌫"),  # Move to Trash: Delete has no character
        ("\uf700", 1, 126, "⇧⌘↑"),
        ("\x10", 0, 999, ""),  # a key with no spelling here
        ("E", 24, 14, ""),  # Fn (globe) E
        (None, 8, 0, ""),
    ],
)
def test_shortcuts_are_spelled_as_the_menu_shows_them(d, char, mods, key, want):
    menus = sys.modules["solomon.server.desktop_mac_menus"]  # loaded on the fakes
    assert menus.shortcut(char, mods, key) == want


def test_an_app_without_a_menu_bar_lists_none(d):
    win = Node("AXWindow", (0, 0, 200, 200), AXTitle="Panel")
    d.mac.add_app(700, "Panel", win)
    assert "menus" not in d.run("desktop_elements", {"app": "Panel"}, "")["page"]


def test_a_long_menu_is_cut_short(d):
    many = [_item(f"Item number {i}") for i in range(60)]
    bar = Node("AXMenuBar", kids=[_top("Apple", 0), _top("Go", 50, *many)])
    win = Node("AXWindow", (0, 0, 200, 200), AXTitle="Finder")
    d.mac.add_app(800, "Finder", win).attrs["AXMenuBar"] = bar
    (line,) = d._os.menu_lines(d._window("Finder"))
    assert len(line) <= 400 and line.endswith("…")


@pytest.mark.parametrize(
    "path", ["View > Scientific", "view>scientific", "View > Scien"]
)
def test_a_menu_path_is_pressed_without_the_pointer(d, path):
    _calculator(d)
    out = d.run("desktop_click", {"name": path, "app": "Calculator"}, "")
    assert _pressed(d) == ["Scientific"] and _mouse_downs(d) == []
    assert "“View > Scientific”" in out


def test_a_submenus_item_is_reached_by_its_full_path(d):
    _calculator(d)
    d.run(
        "desktop_click", {"name": "View > Decimal Places > 2", "app": "Calculator"}, ""
    )
    assert _pressed(d) == ["2"]


def test_a_dotted_path_matches_the_menus_ellipsis(d):
    _calculator(d)
    out = d.run(
        "desktop_click", {"name": "File > Save Tape As...", "app": "Calculator"}, ""
    )
    assert _pressed(d) == ["Save Tape As…"] and "Save Tape As…" in out


@pytest.mark.parametrize(
    "path",
    [
        "Edit > Undo",  # greyed out
        "View > Decimal Places",  # only opens its submenu
        "Apple > Shut Down…",  # the Apple menu isn't Solomon's
        "View > Programmer",  # not there
    ],
)
def test_what_cant_be_chosen_isnt_found(d, path):
    _calculator(d)
    out = d.run("desktop_click", {"name": path, "app": "Calculator"}, "")
    assert "couldn't find" in out and _pressed(d) == [] and _mouse_downs(d) == []


@pytest.mark.parametrize(
    ("path", "item"),
    [("Calculator > Quit Calculator", "Quit Calculator"), ("File > Close", "Close")],
)
def test_risky_menu_items_ask_first(d, path, item):
    _calculator(d)
    out = d.run("desktop_click", {"name": path, "app": "Calculator"}, "")
    assert "confirm" in out and _pressed(d) == []
    assert d.execute("click", out["args"]).startswith(f"Clicked “{path}”")  # the yes
    assert _pressed(d) == [item]


def test_a_menu_item_the_app_refuses_is_not_clicked_at_the_menu_bar(d):
    items = _calculator(d)
    items["Scientific"].attrs["AXFails"] = ["AXPress"]
    out = d.run("desktop_click", {"name": "View > Scientific", "app": "Calculator"}, "")
    assert out == "macOS wouldn't choose “View > Scientific” from the menu."
    assert _mouse_downs(d) == []


def test_pilots_cursor_shows_the_menu_it_chooses_from(d):
    _calculator(d)
    d.GLIDE = True
    try:
        d.run("desktop_click", {"name": "View > Basic", "app": "Calculator"}, "")
    finally:
        d.GLIDE = False
    assert (d.CURSOR["x"], d.CURSOR["y"]) == (225, 12)  # View in the menu bar
    assert _pressed(d) == ["Basic"]


def test_the_tools_say_a_menu_path_works_on_a_mac(d):
    desc = {t["function"]["name"]: t["function"]["description"] for t in d.TOOLS}
    assert "'File > Export…'" in desc["desktop_click"]
    assert "menu bar" in desc["desktop_elements"]
