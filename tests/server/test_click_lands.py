"""A click or typing only happens once it is seen to land on the control meant, and
a yes said later acts on that same control in that same window.

Runs against the faked Mac (tests/mac_fakes.py): no real pointer, no real keys.
"""

from __future__ import annotations

import pytest

from solomon.server.desktop_shared import Seen, _El, as_listed, changes, pick
from tests.mac_fakes import Node, load_desktop


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    for name in ("VERIFY_S", "VERIFY_WEB_S"):
        monkeypatch.setattr(d, name, 0.004)
    monkeypatch.setattr(d, "POLL_S", 0.001)
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    return d


def _button(title, x, y, **attrs):
    return Node(
        "AXButton", (x, y, 60, 20), AXTitle=title, AXActions=["AXPress"], **attrs
    )


def _clicks(d):
    return [e["at"] for e in d.mac.posted if e.get("mouse") == "kCGEventLeftMouseDown"]


def _keys(d):
    return [e["key"] for e in d.mac.posted if "key" in e and e["down"]]


def _notes(d, *kids, pid=700, title="Notes"):
    win = Node("AXWindow", (0, 0, 800, 600), AXTitle=title, AXMain=True, kids=kids)
    d.mac.add_app(pid, title, win)
    d.mac.front_pid = pid
    return win


# -- the pointer only clicks what it was aimed at ------------------------------------


def test_another_apps_window_on_top_takes_no_click(d):
    """A field is clicked with the pointer. With another app's window over that
    spot the click would go to that app: nothing is clicked, and the answer says so."""
    d.mac.add_app(650, "Messages", Node("AXWindow", (0, 0, 400, 400), AXTitle="Chat"))
    _notes(d, Node("AXTextField", (100, 100, 200, 20), AXTitle="Title"))
    out = d.run("desktop_click", {"name": "Title", "app": "Notes"}, "")
    assert "Nothing was clicked" in out and "Messages is on top" in out
    assert _clicks(d) == []


def test_a_button_laid_over_the_field_takes_no_click(d):
    """A banner's button drawn over the field (later in the tree: on top)."""
    field = Node("AXTextField", (100, 100, 200, 20), AXTitle="Title")
    banner = Node("AXGroup", (0, 90, 800, 60), kids=[_button("Accept all", 150, 100)])
    _notes(d, field, banner)
    out = d.run("desktop_click", {"name": "Title", "app": "Notes"}, "")
    assert "Nothing was clicked" in out and "“Accept all”" in out
    assert _clicks(d) == []


def test_text_over_a_field_passes_the_click_on(d):
    """A floating label sits over its field and gives the click to it."""
    field = Node("AXTextField", (100, 100, 200, 20), AXTitle="Title")
    label = Node("AXStaticText", (100, 100, 200, 20), AXValue="Title")
    _notes(d, field, label)
    out = d.run("desktop_click", {"name": "Title", "app": "Notes"}, "")
    assert out.startswith("Clicked “Title”") and _clicks(d) == [(200, 110)]


def test_a_control_pressed_through_accessibility_needs_no_look(d):
    """AXPress goes to the element itself, whatever is drawn over it."""
    d.mac.add_app(650, "Messages", Node("AXWindow", (0, 0, 400, 400), AXTitle="Chat"))
    _notes(d, _button("Flag", 100, 100))
    out = d.run("desktop_click", {"name": "Flag", "app": "Notes"}, "")
    assert out.startswith("Clicked “Flag”") and _clicks(d) == []


# -- typing only where the text cursor is seen to be ---------------------------------


def _stubborn_field(d, **attrs):
    """A field that takes neither a value nor focus through Accessibility: it is
    clicked and typed into with the keys."""
    field = Node(
        "AXTextField",
        (100, 100, 200, 20),
        AXTitle="Subject",
        AXIgnores=["AXSelectedText", "AXValue", "AXFocused"],
        **attrs,
    )
    return field, _notes(d, field, _button("Archive", 400, 100))


def test_nothing_is_typed_when_the_click_did_not_put_the_cursor_in_the_field(d):
    field, win = _stubborn_field(d)
    d.mac.focused = win.attrs["AXChildren"][1]  # the click landed on a button
    out = d.run(
        "desktop_type", {"text": "hello", "field": "Subject", "app": "Notes"}, ""
    )
    assert "Nothing was typed" in out and "focus is on Button “Archive”" in out
    assert not [e for e in d.mac.posted if "text" in e]


def test_text_is_typed_once_the_cursor_is_in_the_field(d):
    field, _ = _stubborn_field(d)
    d.mac.focused = field
    d.run("desktop_type", {"text": "hi", "field": "Subject", "app": "Notes"}, "")
    assert [e["text"] for e in d.mac.posted if "text" in e and e["down"]] == ["h", "i"]


def test_letters_are_never_typed_at_a_web_page_itself(d):
    """With no text box focused, a page takes letters as its shortcuts."""
    page = Node("AXWebArea", (0, 80, 800, 500), AXTitle="Inbox")
    win = Node("AXWindow", (0, 0, 800, 600), AXTitle="Inbox", AXMain=True, kids=[page])
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.front_pid, d.mac.focused = 501, page
    out = d.run("desktop_type", {"text": "e", "app": "Chrome"}, "")
    assert "Nothing was typed" in out and "shortcuts" in out
    assert not [e for e in d.mac.posted if "text" in e]


def test_a_terminal_gets_no_line_breaks_and_enter_there_asks(d):
    shell = Node("AXTextArea", (0, 20, 800, 500), AXTitle="shell")
    win = Node("AXWindow", (0, 0, 800, 600), AXTitle="bash", AXMain=True, kids=[shell])
    d.mac.add_app(820, "Terminal", win)
    d.mac.front_pid, d.mac.focused = 820, shell
    typed = d.run("desktop_type", {"text": "ls\nrm x", "app": "Terminal"}, "")
    assert "Nothing was typed" in typed and "runs a command" in typed
    asked = d.run("desktop_keys", {"keys": "enter", "app": "Terminal"}, "")
    assert "terminal" in asked["confirm"] and _keys(d) == []


def test_an_app_named_again_means_the_window_it_has_in_front_now(d):
    """The bug: "type in TextEdit" went to the document open when TextEdit was
    first named, not the new one in front."""
    old = Node("AXWindow", (0, 0, 400, 300), AXTitle="keys.env", AXMain=True)
    new = Node("AXWindow", (50, 50, 400, 300), AXTitle="Untitled", AXMain=True)
    app = d.mac.add_app(830, "TextEdit", old, new)
    assert d._window("TextEdit").Name == "keys.env - TextEdit"
    app.attrs["AXFocusedWindow"] = new
    assert d._window("TextEdit").Name == "Untitled - TextEdit"
    assert d._window("keys.env - TextEdit").Name == "keys.env - TextEdit"  # by name


# -- keys --------------------------------------------------------------------------


def test_keys_for_an_app_that_is_not_open_go_nowhere(d):
    _notes(d, _button("Flag", 100, 100))
    out = d.run("desktop_keys", {"keys": "cmd+a", "app": "Mail"}, "")
    assert "nothing was pressed" in out and _keys(d) == []


@pytest.mark.parametrize("keys", ["backspace", "delete", "del"])
def test_delete_erases_in_a_text_box_and_asks_anywhere_else(d, keys):
    field = Node("AXTextField", (100, 100, 200, 20), AXTitle="Title")
    row = Node("AXRow", (100, 200, 200, 20), AXTitle="Draft")
    _notes(d, field, row)
    d.mac.focused = row
    asked = d.run("desktop_keys", {"keys": keys, "app": "Notes"}, "")
    assert "deletes what is selected" in asked["confirm"] and _keys(d) == []
    d.mac.focused = field
    assert d.run("desktop_keys", {"keys": keys, "app": "Notes"}, "").startswith(
        "Pressed"
    )


# -- a yes acts on the control it was asked about ------------------------------------


def test_a_yes_clicks_that_window_s_button_not_a_namesake_in_front(d):
    asked_about = _button("Delete", 100, 100)
    _notes(d, asked_about)
    asked = d.run("desktop_click", {"name": "Delete", "app": ""}, "")
    assert asked["action"] == "click"
    other = _button("Delete", 100, 100)  # another app came forward meanwhile
    _notes(d, other, pid=710, title="Photos")
    out = d.execute(asked["action"], asked["args"])
    pressed = [el for el, a in d.mac.actions if a == "AXPress"]
    assert pressed == [asked_about] and "Notes" in out


def test_a_yes_for_a_control_that_went_away_clicks_nothing(d):
    win = _notes(d, _button("Delete", 100, 100))
    asked = d.run("desktop_click", {"name": "Delete", "app": "Notes"}, "")
    win.attrs["AXChildren"][:] = [
        Node(
            "AXGroup",
            (0, 0, 800, 600),
            AXDescription="Trash",
            kids=[_button("Delete", 300, 300)],
        )
    ]
    d.mac._own(win, 700)
    out = d.execute(asked["action"], asked["args"])
    assert "Nothing was clicked" in out
    assert not [el for el, a in d.mac.actions if a == "AXPress"]


def test_a_yes_for_keys_presses_nothing_once_that_window_closed(d):
    _notes(d, _button("Flag", 100, 100))
    asked = d.run("desktop_keys", {"keys": "cmd+w", "app": ""}, "")
    d.mac.apps[700][1].attrs["AXWindows"][0].attrs["AXRole"] = None  # closed
    out = d.execute(asked["action"], asked["args"])
    assert "nothing was pressed" in out and _keys(d) == []


@pytest.mark.parametrize(
    "name",
    [
        "Reply",
        "Share",
        "Confirm",
        "Don't Save",
        "Discard",
        "Empty Trash",
        "Unsubscribe",
    ],
)
def test_these_buttons_ask_first(d, name):
    _notes(d, _button(name, 100, 100))
    assert "confirm" in d.run("desktop_click", {"name": name, "app": "Notes"}, "")


def test_a_menu_is_judged_by_its_item(d):
    assert d._risky_name("File > Close") and d._risky_name("Finder > Empty Trash…")
    assert not d._risky_name("Format > Bold")


# -- what a click changed ------------------------------------------------------------


def test_a_toggle_that_flips_is_a_change(d):
    box = Node(
        "AXCheckBox",
        (100, 100, 20, 20),
        AXTitle="Remember me",
        AXValue=0,
        AXActions=["AXPress"],
    )
    box.attrs["AXOnPress"] = lambda: box.attrs.update(AXValue=1)
    _notes(d, box)
    listed = d.run("desktop_elements", {"app": "Notes"}, "")["page"]["elements"]
    assert listed == ["#1 CheckBox Remember me [off]"]
    out = d.run("desktop_click", {"name": "Remember me", "app": "Notes"}, "")
    assert "CheckBox “Remember me” is now on" in out


def test_a_page_s_text_changing_is_a_change(d):
    said = Node("AXStaticText", (100, 300, 200, 20), AXValue="3 items")
    save = _button("Save", 100, 100)
    save.attrs["AXOnPress"] = lambda: said.attrs.update(AXValue="Saved")
    page = Node("AXWebArea", (0, 80, 800, 500), AXTitle="Cart", kids=[save, said])
    win = Node("AXWindow", (0, 0, 800, 600), AXTitle="Cart", AXMain=True, kids=[page])
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.front_pid = 501
    out = d.run("desktop_click", {"name": "Save", "app": "Chrome"}, "")
    assert "it now shows “Saved”" in out


def test_states_are_compared_only_for_controls_that_were_there():
    before = Seen(
        "W", (), (), "", None, (("CheckBox", "A"),), (), (("CheckBox", "A", "off"),)
    )
    after = before._replace(
        items=(("CheckBox", "A"), ("CheckBox", "B")),
        states=(("CheckBox", "A", "on"), ("CheckBox", "B", "off")),
    )
    assert changes(before, after) == [
        "new: CheckBox “B”",
        "CheckBox “A” is now on",
    ]


def test_the_same_name_in_another_place_is_another_click(d):
    """Liking three posts: each Like is its own button, though all share a name."""
    likes = [_button("Like", 100, y) for y in (100, 200, 300)]
    _notes(d, *likes)
    for n in (1, 2, 3):
        d.run("desktop_elements", {"app": "Notes"}, "")
        out = d.run("desktop_click", {"id": n, "app": "Notes"}, "")
        assert out.startswith("Clicked “Like”") and "a third time" not in out
    assert [el for el, a in d.mac.actions if a == "AXPress"] == likes


# -- long names ----------------------------------------------------------------------


def test_a_long_name_is_listed_cut_and_found_again_by_that(d):
    long = (
        "Invoice from Northwind Traders for the month of November, due on receipt, " * 2
    )
    row = _El(long.strip(), "Hyperlink", 0, 0, False, 10, 10)
    other = _El("Invoice from Southwind", "Hyperlink", 0, 20, False, 10, 10)
    listed = as_listed(row.name)
    assert listed.endswith("…") and len(listed) <= 81
    assert pick([row, other], listed) == (row, [])
    twin = row._replace(name=row.name + " (2)", y=40)
    assert pick([row, twin], listed) == (None, [row, twin])  # two start so: asked
    assert pick([row, other], "Invoice from") == (None, [])  # not cut: no guess
