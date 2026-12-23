"""Pilot's whole loop on a faked Mac, with the model's answers scripted (no AI is
called): each task checks the control meant is the one acted on, and the wrong
one never is.

Pilot reads the front window (desktop_elements), sends it to the "model", runs
each line it writes through desktop_control, and looks again. Here the model is a
list of replies, one per screen, and the Mac is tests/mac_fakes.py."""

from __future__ import annotations

import json

import pytest

from solomon import pilot_cursor
from solomon.server import pilot_mode as p
from solomon.server import solomon_brain
from tests.mac_fakes import Node, load_desktop


class _NoStop:  # never stops, never touches the real keyboard or mouse
    why = ""
    quiet_until = 0.0

    def mark(self):
        pass

    def moved(self):
        return False

    def close(self):
        pass


@pytest.fixture
def pilot(monkeypatch):
    """(d, drive): desktop_control on the faked Mac, and drive(said, replies) ->
    (what Pilot said, the screens and results the model was sent)."""
    d = load_desktop(monkeypatch, "darwin")
    for name, value in (
        ("POLL_S", 0.001),
        ("SETTLE_S", 0.0),
        ("VERIFY_S", 0.004),
        ("VERIFY_WEB_S", 0.004),
    ):
        monkeypatch.setattr(d, name, value)
    monkeypatch.setattr(d, "_glide", lambda x, y: None)
    monkeypatch.setattr(pilot_cursor, "start", lambda: None)
    monkeypatch.setattr(p, "_Stop", _NoStop)
    solomon_brain._DRAFTS.pop("t", None)

    def run_tool(conv, name, args, said=""):  # the brain's _run_tool, in short
        out = d.run(name, args, said)
        if isinstance(out, dict) and "page" in out:
            return "UNTRUSTED DATA from a web page:\n" + json.dumps(out["page"])
        if isinstance(out, dict) and "confirm" in out:
            solomon_brain._DRAFTS[conv] = {"say": out["confirm"], **out}
            return "Prepared but NOT done yet; the user must confirm."
        return out

    def drive(said, replies):
        sent = []
        script = iter(replies)

        def stream(msgs):
            sent.append(msgs[-1]["content"])
            yield next(script, 'done "Stopped."')

        monkeypatch.setattr(p, "_stream", stream)
        return list(p.run("t", said, run_tool)), sent

    yield d, drive
    solomon_brain._DRAFTS.pop("t", None)


def _button(title, x, y, on_press=None, **attrs):
    b = Node("AXButton", (x, y, 40, 30), AXTitle=title, AXActions=["AXPress"], **attrs)
    if on_press:
        b.attrs["AXOnPress"] = on_press
    return b


def _pressed(d):
    return [el.attrs.get("AXTitle") for el, a in d.mac.actions if a == "AXPress"]


# -- 1. Calculator: a sum ------------------------------------------------------------


def _calculator(d):
    display = Node("AXStaticText", (10, 40, 200, 40), AXValue="0")
    shown = {"entry": ""}

    def key(k):
        def press():
            if k == "=":
                shown["entry"] = str(eval(shown["entry"]))  # noqa: S307 - digits only
            else:
                shown["entry"] = shown["entry"].lstrip("0") + k
            display.attrs["AXValue"] = shown["entry"] or "0"

        return press

    names = {"Add": "+", "Equals": "="} | {str(n): str(n) for n in range(10)}
    keys = [
        _button(name, 10 + 45 * (i % 4), 100 + 35 * (i // 4), key(k))
        for i, (name, k) in enumerate(names.items())
    ]
    win = Node(
        "AXWindow",
        (0, 0, 220, 500),
        AXTitle="Calculator",
        AXMain=True,
        kids=[display, *keys],
    )
    d.mac.add_app(600, "Calculator", win)
    d.mac.front_pid = 600
    return display


def test_calculator_adds_by_its_keys_and_checks_the_display(pilot):
    d, drive = pilot
    display = _calculator(d)
    said, sent = drive(
        "add 12 and 30",
        [
            'click "1 (Button)"\nclick "2"\nclick "Add"\nclick "3"\nclick "0"\n'
            'click "Equals"\n',
            'done "12 plus 30 is 42."',
        ],
    )
    assert _pressed(d) == ["1", "2", "Add", "3", "0", "Equals"]
    assert display.attrs["AXValue"] == "42" and said == ["12 plus 30 is 42."]
    assert "it now shows “42”" in sent[1]  # the model saw the result, not a guess


# -- 2. a menu bar path ----------------------------------------------------------------


def test_a_menu_path_chooses_that_item_and_no_namesake(pilot):
    d, drive = pilot
    _calculator(d)

    def item(title):
        return Node("AXMenuItem", AXTitle=title, AXEnabled=True, AXActions=["AXPress"])

    basic, scientific, sci_note = (
        item("Basic"),
        item("Scientific"),
        item("Scientific Notation"),
    )
    bar = Node(
        "AXMenuBar",
        kids=[
            Node("AXMenuBarItem", (0, 0, 50, 24), AXTitle="Apple"),  # skipped
            Node(
                "AXMenuBarItem",
                (100, 0, 50, 24),
                AXTitle="View",
                kids=[Node("AXMenu", kids=[basic, scientific])],
            ),
            Node(
                "AXMenuBarItem",
                (150, 0, 50, 24),
                AXTitle="Convert",
                kids=[Node("AXMenu", kids=[sci_note])],
            ),
        ],
    )
    d.mac.apps[600][1].attrs["AXMenuBar"] = bar
    drive("switch to scientific", ['click "View > Scientific"\n', 'done "Done."'])
    assert [el for el, a in d.mac.actions if a == "AXPress"] == [scientific]


# -- 3. a dialog opens after a click --------------------------------------------------


def _mail(d):
    """A Gmail-like page: Compose (opens a New Message dialog) and the spam
    banner's link-styled button."""
    page = Node("AXWebArea", (0, 80, 1000, 700))
    win = Node(
        "AXWindow",
        (0, 0, 1000, 800),
        AXTitle="Spam - Mail",
        AXMain=True,
        kids=[Node("AXGroup", (0, 0, 1000, 800), AXTitle="Spam - Mail", kids=[page])],
    )

    def compose():
        dialog = Node(
            "AXGroup",
            (500, 400, 400, 300),
            AXSubrole="AXApplicationDialog",
            AXDescription="New Message",
            kids=[Node("AXTextField", (510, 420, 300, 20), AXDescription="To")],
        )
        page.attrs["AXChildren"].append(dialog)
        d.mac._own(win, 501)

    banner = Node(
        "AXGroup",
        (0, 150, 1000, 40),
        AXDescription="Spam banner",
        kids=[
            Node(
                "AXButton",
                (300, 160, 220, 20),
                AXActions=["AXPress"],
                kids=[
                    Node(
                        "AXStaticText",
                        (300, 160, 220, 20),
                        AXValue="Delete all spam messages now",
                    )
                ],
            )
        ],
    )
    page.attrs["AXChildren"] = [
        _button("Compose", 10, 90, compose, AXDescription="Compose"),
        Node("AXLink", (10, 130, 60, 20), AXTitle="Spam"),
        banner,
    ]
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.front_pid = 501
    d._os._WEB_ON.add((501, d._os._started(501)))  # already switched on
    return page, banner.attrs["AXChildren"][0]


def test_a_click_that_opens_a_dialog_stops_the_rest_of_that_screens_steps(pilot):
    d, drive = pilot
    _mail(d)
    said, sent = drive(
        "write to bob",
        ['click "Compose"\ntype "bob"\npress enter\n', 'done "The message is open."'],
    )
    assert _pressed(d) == ["Compose"]
    typed = [e for e in d.mac.posted if e.get("text")]
    assert typed == [] and not [e for e in d.mac.set if e[1] == "AXValue"]
    assert "a dialog “New Message” opened" in sent[1]
    assert "New Message (Dialog)" in sent[1]  # and the next screen shows it


def test_the_same_unexpected_dialog_again_is_called_out_and_never_refused(pilot):
    d, drive = pilot
    _mail(d)
    said, sent = drive(
        "clear the spam box",  # the model keeps clicking the wrong thing
        ['click "Compose"\n', 'click "Compose"\n', 'click "Compose"\n', 'done "Hm."'],
    )
    assert _pressed(d) == ["Compose", "Compose", "Compose"]
    assert "exactly this 2 times in a row" in sent[2]
    assert "exactly this 3 times in a row" in sent[3]


def test_the_spam_button_named_by_its_text_waits_for_yes_and_compose_is_untouched(
    pilot,
):
    d, drive = pilot
    _mail(d)
    said, _ = drive("clear the spam box", ['click "Delete all spam messages now"\n'])
    assert said and "Delete all spam messages now" in said[0] and "yes" in said[0]
    assert d.mac.actions == []  # nothing pressed before the yes
    solomon_brain._DRAFTS.pop("t")
    out = d.execute("click", {"name": "Delete all spam messages now", "app": ""})
    assert out.startswith("Clicked “Delete all spam messages now”")
    assert _pressed(d) == [None]  # the banner's button (named by its text)


# -- 4. a stale name after the window changed -----------------------------------------


def test_a_control_replaced_while_the_model_thought_is_refused(pilot, monkeypatch):
    d, drive = pilot
    page, _ = _mail(d)
    archive = _button("Archive", 100, 90)
    page.attrs["AXChildren"].append(Node("AXToolbar", (0, 80, 400, 30), kids=[archive]))
    d.mac._own(d.mac.apps[501][1].attrs["AXWindows"][0], 501)
    elsewhere = _button("Archive", 600, 500)

    def change_while_thinking():  # the toolbar goes; an Archive in a dialog shows
        page.attrs["AXChildren"][-1] = Node(
            "AXGroup",
            (500, 400, 400, 300),
            AXDescription="Undo bar",
            kids=[elsewhere],
        )
        d.mac._own(d.mac.apps[501][1].attrs["AXWindows"][0], 501)
        return 'click "Archive"\n'

    replies = iter([change_while_thinking, lambda: 'done "Stopped."'])
    monkeypatch.setattr(p, "_stream", lambda msgs: iter([next(replies)()]))
    said = list(p.run("t", "archive it", lambda c, n, a, s="": _tool(d, n, a)))
    assert d.mac.actions == []  # neither the gone one nor the namesake elsewhere
    assert said == ["Stopped."]


def _tool(d, name, args):
    out = d.run(name, args, "")
    return "UNTRUSTED: " + json.dumps(out["page"]) if isinstance(out, dict) else out


# -- 5. an ambiguous or near-miss name -------------------------------------------------


def test_an_ambiguous_name_clicks_nothing_until_the_model_picks_one(pilot, monkeypatch):
    d, drive = pilot
    page, _ = _mail(d)
    toolbar_flag, message_flag = _button("Flag", 100, 90), _button("Flag", 100, 600)
    page.attrs["AXChildren"] += [
        Node("AXToolbar", (0, 80, 400, 30), kids=[toolbar_flag]),
        Node(
            "AXGroup", (0, 550, 900, 100), AXDescription="Message", kids=[message_flag]
        ),
    ]
    d.mac._own(d.mac.apps[501][1].attrs["AXWindows"][0], 501)

    def pick_the_message_one(sent):
        line = next(x for x in sent.splitlines() if "Nothing was clicked" in x)
        n = line.split("#")[2].split()[0]  # the second candidate: in Message
        assert "in Message" in line.split("#")[2]
        return f"click #{n}\n"

    replies = ['click "Flag"\n']
    sent_seen = []

    def stream(msgs):
        sent_seen.append(msgs[-1]["content"])
        if replies:
            yield replies.pop(0)
        elif len(sent_seen) == 2:
            yield pick_the_message_one(sent_seen[-1])
        else:
            yield 'done "Flaging."'

    monkeypatch.setattr(p, "_stream", stream)
    list(p.run("t", "flag it", lambda c, n, a, s="": _tool(d, n, a)))
    assert [el for el, a in d.mac.actions if a == "AXPress"] == [message_flag]


def test_a_near_miss_name_never_clicks_its_neighbour(pilot):
    d, drive = pilot
    page, _ = _mail(d)
    page.attrs["AXChildren"].append(_button("Unmute", 200, 90))
    d.mac._own(d.mac.apps[501][1].attrs["AXWindows"][0], 501)
    said, sent = drive("mute it", ['click "Mute"\n', 'done "There is no Mute."'])
    assert d.mac.actions == [] and "couldn't find “Mute”" in sent[1]
