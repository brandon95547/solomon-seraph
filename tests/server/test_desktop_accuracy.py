"""Clicking the control meant and saying what the click did.

A name finds its control exactly or, failing that, the one clearly close control;
never a namesake or a neighbour. A name from an older list is found again in the
window as it is now, by kind, name and place. Each action reports what it changed,
and the same click doing the same unexpected thing twice is called out. The Mac's
APIs are faked (tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import pytest

from solomon.server.desktop_shared import (
    Seen,
    _El,
    changes,
    close,
    norm,
    pick,
    suggestions,
)
from tests.mac_fakes import Node, frame, load_desktop


def _el(name, kind="Button", x=0, y=0, path=""):
    return _El(name, kind, x, y, False, 10, 10, path)


# -- naming a control --------------------------------------------------------------


def test_an_exact_name_wins_over_case_spacing_and_an_ellipsis():
    els = [_el("Save As…"), _el("Save")]
    assert pick(els, "  save ")[0].name == "Save"
    assert pick(els, "Save as...")[0].name == "Save As…"
    assert norm(" Export…  File: ") == "export file"


@pytest.mark.parametrize(
    ("want", "names"),
    [
        ("Mute", ["Unmute"]),  # a word inside another is not that word
        ("Mark as read", ["Mark as unread"]),
        ("Archive", ["Unarchive"]),
        ("Delete", ["Delete all spam messages now"]),  # too little of the name
        ("Send", ["Sender"]),
        ("Compose", ["Delete all spam messages now"]),
        ("Subscribe", ["Subscribed"]),  # one letter on, and it undoes it
        ("Mute", ["Muted"]),
        ("Like", ["Liked"]),
        ("Reply", ["Replay"]),
    ],
)
def test_a_name_never_lands_on_a_different_control(want, names):
    el, cands = pick([_el(n) for n in names], want)
    assert el is None and cands == []


def test_one_clearly_close_name_stands_in_but_two_give_the_candidates():
    spam = _el("Delete all spam messages now", "Hyperlink")
    assert pick([spam, _el("Compose")], "Delete all spam messages")[0] is spam
    assert pick([_el("Compose")], "Compose button")[0].name == "Compose"
    # a look-alike is offered back, never clicked: the model reads names, it
    # doesn't mistype them, and one letter apart is often the opposite action
    assert pick([_el("Compose")], "Compse") == (None, [])
    assert [e.name for e in suggestions([_el("Compose")], "Compse")] == ["Compose"]
    assert pick([_el("Mute (m)")], "Mute")[0].name == "Mute (m)"
    el, cands = pick([_el("Flag all"), _el("Flag to sender")], "Flag")
    assert el is None and cands == []  # "Flag all" is another action
    el, cands = pick([_el("Archive all"), _el("Archive all now")], "Archive all")
    assert el.name == "Archive all"  # exact beats close
    el, cands = pick(
        [_el("Delete spam now"), _el("Delete spam forever")], "Delete spam"
    )
    assert el is None and len(cands) == 2  # one is close, but has a rival
    el, cands = pick([_el("Open file a"), _el("Open file b")], "Open file")
    assert el is None and len(cands) == 2  # two close ones: the candidates
    el, cands = pick([_el("Flag", x=1), _el("Flag", x=2)], "Flag")
    assert el is None and len(cands) == 2  # namesakes: never the first one


def test_the_kind_settles_namesakes_and_dialogs_are_never_targets():
    link, button = _el("Inbox", "Hyperlink"), _el("Inbox", "Button")
    assert pick([link, button], "Inbox", "Button")[0] is button
    assert pick([_el("New Message", "Dialog")], "New Message") == (None, [])
    assert close("compose", "compose button") and not close("mute", "unmute")


# -- what changed ------------------------------------------------------------------


def _seen(**kw):
    base = dict(
        title="Gmail",
        windows=("Gmail",),
        dialogs=(),
        focus="",
        value=None,
        items=(("Button", "Compose"),),
        texts=(),
    )
    return Seen(**{**base, **kw})


def test_changes_name_what_opened_moved_and_was_shown():
    before = _seen()
    after = _seen(
        dialogs=("New Message",),
        focus="Edit “To”",
        items=(("Button", "Compose"), ("Dialog", "New Message"), ("Button", "Send")),
    )
    assert changes(before, after) == [
        "a dialog “New Message” opened",
        "focus is now on Edit “To”",
        "new: Button “Send”",
    ]
    calc = changes(_seen(texts=("0",)), _seen(texts=("5",)))
    assert calc == ["it now shows “5”"]
    assert changes(before, _seen(title=None)) == ["the window closed"]
    assert changes(before, before) == []
    # a second dialog of the same name is a change too
    twice = changes(
        _seen(dialogs=("New Message",)), _seen(dialogs=("New Message",) * 2)
    )
    assert twice == ["a dialog “New Message” opened"]


# -- on the faked Mac --------------------------------------------------------------


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    monkeypatch.setattr(d, "POLL_S", 0.001)
    monkeypatch.setattr(d, "SETTLE_S", 0.0)
    monkeypatch.setattr(d, "VERIFY_S", 0.004)
    monkeypatch.setattr(d, "VERIFY_WEB_S", 0.004)
    return d


def _button(title, x, y, on_press=None, **attrs):
    b = Node("AXButton", (x, y, 60, 20), AXTitle=title, AXActions=["AXPress"], **attrs)
    if on_press:
        b.attrs["AXOnPress"] = on_press
    return b


def _mail(d):
    """A mail window: a toolbar with Compose and Archive, a message with Flag."""
    win = Node("AXWindow", (0, 0, 800, 600), AXTitle="Inbox", AXMain=True)
    compose = _button("Compose", 10, 10)

    def open_new_message():
        sheet = Node("AXSheet", (100, 100, 400, 300), AXTitle="New Message")
        sheet.attrs["AXChildren"] = [
            Node("AXTextField", (110, 120, 300, 20), AXTitle="To")
        ]
        win.attrs["AXChildren"].append(sheet)
        d.mac._own(win, 700)

    compose.attrs["AXOnPress"] = open_new_message
    toolbar = Node(
        "AXToolbar", (0, 0, 800, 40), kids=[compose, _button("Archive", 80, 10)]
    )
    message = Node(
        "AXGroup",
        (0, 50, 800, 500),
        AXDescription="Message",
        kids=[_button("Flag", 10, 60), _button("Forward", 80, 60)],
    )
    win.attrs["AXChildren"] = [toolbar, message]
    d.mac.add_app(700, "Mail", win)
    d.mac.front_pid = 700
    return win, compose


def _pressed(d):
    return [el.attrs.get("AXTitle") for el, a in d.mac.actions if a == "AXPress"]


def test_a_read_gives_each_control_its_place(d):
    _mail(d)
    got = {e.name: e.path for e in d._snapshot(d._window("mail"), fresh=True)}
    assert got["Compose"] == "Toolbar" and got["Flag"] == "Message"


def test_a_click_says_a_dialog_opened_and_the_same_again_is_called_out(d):
    _mail(d)
    first = d.run("desktop_click", {"name": "Compose", "app": "mail"}, "")
    assert "the page changed: a dialog “New Message” opened" in first
    assert "If the user didn't ask for that, close it" in first
    second = d.run("desktop_click", {"name": "Compose", "app": "mail"}, "")
    assert "exactly this 2 times in a row" in second
    third = d.run("desktop_click", {"name": "Compose", "app": "mail"}, "")
    assert "exactly this 3 times in a row" in third  # said, never refused
    assert _pressed(d) == ["Compose", "Compose", "Compose"]


def test_a_name_from_an_old_list_is_found_again_or_refused(d):
    win, _ = _mail(d)
    page = d.run("desktop_elements", {"app": "mail"}, "")["page"]
    snap = page["snapshot"]
    # the message moved down: Flag is still the one in the message, now lower
    message = win.attrs["AXChildren"][1]
    for b in message.attrs["AXChildren"]:
        b.attrs.update(frame(b.attrs["AXPosition"].value.x, 300, 60, 20))
    out = d.run("desktop_click", {"name": "Flag", "snapshot": snap, "app": "mail"}, "")
    assert out.startswith("Clicked “Flag”") and _pressed(d) == ["Flag"]
    # then the message is replaced: a Flag now only in a different place
    win.attrs["AXChildren"][1] = Node(
        "AXGroup",
        (0, 50, 800, 500),
        AXDescription="Thread",
        kids=[_button("Flag", 10, 60)],
    )
    d.mac._own(win, 700)
    out = d.run("desktop_click", {"name": "Flag", "snapshot": snap, "app": "mail"}, "")
    assert "no longer there" in out and _pressed(d) == ["Flag"]


def test_two_namesakes_give_numbered_candidates_and_click_nothing(d):
    win, _ = _mail(d)
    win.attrs["AXChildren"][0].attrs["AXChildren"].append(_button("Flag", 150, 10))
    d.mac._own(win, 700)
    d.run("desktop_elements", {"app": "mail"}, "")
    out = d.run("desktop_click", {"name": "Flag", "app": "mail"}, "")
    assert out.startswith("Nothing was clicked: 2 controls match “Flag”")
    assert "#3 “Flag” (Button) in Toolbar" in out and "in Message" in out
    assert _pressed(d) == []


def test_typing_and_keys_report_what_changed(d):
    win, _ = _mail(d)
    d.run("desktop_click", {"name": "Compose", "app": "mail"}, "")
    out = d.run("desktop_type", {"text": "bob", "field": "To", "app": "mail"}, "")
    assert (
        out == "Typed into “To”: the text is in the field; focus is now on Edit “To”."
    )
    post = d.mac.post

    def esc_closes_the_sheet(ev):
        post(ev)
        if ev.get("key") == 53 and ev.get("down"):
            win.attrs["AXChildren"].pop()

    d.mac.post = esc_closes_the_sheet
    d._os.Quartz.CGEventPost = lambda tap, ev: d.mac.post(ev)
    out = d.execute("keys", {"keys": "esc", "app": "mail"})
    assert "the page changed: the dialog “New Message” closed" in out


def test_a_browser_tree_keeps_places_stable_and_tab_names_clean(d):
    page = Node(
        "AXWebArea",
        (0, 80, 800, 500),
        kids=[
            Node(
                "AXGroup",
                (0, 90, 800, 50),
                AXDescription="Spam banner",
                kids=[_button("Delete all spam messages now", 10, 100)],
            )
        ],
    )
    frame_group = Node(  # Chrome names its outer group after the window
        "AXGroup",
        (0, 0, 800, 600),
        AXTitle="Spam (3) - Mail",
        kids=[
            Node(
                "AXTabGroup",
                (0, 0, 800, 30),
                kids=[
                    Node(
                        "AXRadioButton",
                        (10, 5, 100, 20),
                        AXTitle="Spam (3) - Mail - Memory usage - 61.2 MB",
                    )
                ],
            ),
            page,
        ],
    )
    win = Node(
        "AXWindow", (0, 0, 800, 600), AXTitle="Spam (3) - Mail", kids=[frame_group]
    )
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.front_pid = 501
    got = {e.name: e.path for e in d._snapshot(d._window("chrome"), fresh=True)}
    assert got["Delete all spam messages now"] == "Page/Spam banner"
    assert "Spam (3) - Mail" in got  # the memory figure is not part of its name


def test_focus_in_another_app_and_on_the_clicked_control_is_no_change(d):
    win, _ = _mail(d)
    other = Node("AXTextField", (0, 0, 10, 10), AXTitle="Search")
    d.mac.add_app(800, "Notes", Node("AXWindow", (0, 0, 10, 10), kids=[other]))
    forward = win.attrs["AXChildren"][1].attrs["AXChildren"][1]

    def focus_self():
        d.mac.focused = forward  # a button that does nothing but take focus

    forward.attrs["AXOnPress"] = focus_self
    out = d.run("desktop_click", {"name": "Forward", "app": "mail"}, "")
    assert "nothing on the page changed" in out
    d.mac.focused = other  # the user's own app has focus
    assert d._observe(d._window("mail")).focus == ""


def test_candidates_from_a_window_that_changed_are_numbered_afresh(d):
    win, _ = _mail(d)
    d.run("desktop_elements", {"app": "mail"}, "")  # before a second Flag appeared
    win.attrs["AXChildren"][0].attrs["AXChildren"].append(_button("Flag", 150, 10))
    d.mac._own(win, 700)
    out = d.run("desktop_click", {"name": "Flag", "app": "mail"}, "")
    assert "numbered as the window is now" in out
    n = int(out.split("#", 1)[1].split()[0])
    assert d.run("desktop_click", {"id": n, "app": "mail"}, "").startswith(
        "Clicked “Flag”"
    )


def test_a_window_is_found_again_by_the_name_a_read_gave_it(d):
    folder = Node("AXWindow", (0, 0, 400, 300), AXTitle="Downloads")
    d.mac.add_app(900, "Finder", folder)
    d.mac.front_pid = 900
    name = d._window("finder").Name
    assert name == "Downloads - Finder"  # what Pilot passes back as the app
    assert d._window(name) is not None
