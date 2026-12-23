"""A Mac types into a field by setting its value through Accessibility, read back
to check; a web page's field gets a paste with the user's clipboard put back;
key-by-key typing stays the fallback. The Mac's APIs are faked
(tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import pytest

from tests.mac_fakes import TEXT, Node, PasteboardItem, load_desktop


@pytest.fixture
def d(monkeypatch):
    d = load_desktop(monkeypatch, "darwin")
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    return d


def _typed_keys(d):
    return [e["text"] for e in d.mac.posted if "text" in e and e["down"]]


def _textedit(d, value="Hello", **attrs):
    doc = Node(
        "AXTextArea", (0, 30, 400, 300), AXTitle="Document", AXValue=value, **attrs
    )
    win = Node("AXWindow", (0, 0, 400, 330), AXTitle="Untitled", kids=[doc])
    d.mac.add_app(900, "TextEdit", win)
    d.mac.front_pid = 900
    return doc


def test_a_named_field_gets_the_text_on_its_end_as_its_value(d):
    doc = _textedit(d)
    out = d.run(
        "desktop_type", {"text": " world", "field": "Document", "app": "TextEdit"}, ""
    )
    # it says the text went in, and never repeats what the document holds
    assert out == (
        "Typed into “Document”: the text is in the field; "
        "focus is now on Edit “Document”."
    )
    assert "Hello" not in out
    assert doc.attrs["AXValue"] == "Hello world"
    assert _typed_keys(d) == [] and d.mac.focused is doc  # no key events; focus there
    assert doc.attrs["AXSelectedTextRange"].value == (11, 0)  # the caret after it
    assert not [e for e in d.mac.posted if "mouse" in e]  # nor a click


def test_the_focused_field_gets_the_text_at_its_caret(d):
    doc = _textedit(d, value="ab")
    d.mac.focused = doc
    doc.attrs["AXSelectedTextRange"] = d._os.AX.AXValueCreate(4, (1, 0))
    assert d.run("desktop_type", {"text": "X", "app": "TextEdit"}, "") == (
        "Typed into Untitled - TextEdit: the text is in the field."
    )
    assert doc.attrs["AXValue"] == "aXb" and _typed_keys(d) == []


def test_a_value_the_app_ignores_is_typed_instead(d):
    _textedit(d, AXIgnores=["AXSelectedText", "AXValue"])
    d.run("desktop_type", {"text": "hi", "field": "Document", "app": "TextEdit"}, "")
    assert _typed_keys(d) == ["h", "i"]  # key by key, after a click on the field
    assert [
        e["at"] for e in d.mac.posted if e.get("mouse") == "kCGEventLeftMouseDown"
    ] == [(200, 180)]


def test_a_value_that_comes_out_different_is_undone_and_typed(d):
    doc = _textedit(d, value="", AXReadOnly=["AXSelectedText"])
    real = d.mac.set_attr

    def formatter(el, name, value):  # the app trims what it is given
        return real(el, name, value.strip() if name == "AXValue" and value else value)

    d._os.AX.AXUIElementSetAttributeValue = formatter
    d.run("desktop_type", {"text": "  x", "field": "Document", "app": "TextEdit"}, "")
    assert (doc, "AXValue", "") in d.mac.set  # put back as it was
    assert _typed_keys(d) == [" ", " ", "x"]


def test_typed_text_never_presses_enter(d):
    """Enter sends, submits or runs what is typed: it is desktop_keys' to press
    (and ask about). A line break at the end is dropped; one inside a one-line
    field is a space."""
    box = Node("AXTextField", (0, 30, 300, 30), AXTitle="Search", AXValue="")
    win = Node("AXWindow", (0, 0, 400, 330), AXTitle="Notes", kids=[box])
    d.mac.add_app(901, "Notes", win)
    out = d.run(
        "desktop_type", {"text": "cats\n", "field": "Search", "app": "Notes"}, ""
    )
    assert box.attrs["AXValue"] == "cats" and "never typed as Enter" in out
    assert 36 not in [e.get("key") for e in d.mac.posted]
    box.attrs["AXIgnores"] = ["AXSelectedText", "AXValue"]  # typed key by key
    d.mac.focused = box
    out = d.run("desktop_type", {"text": "a\nb", "field": "Search", "app": "Notes"}, "")
    assert _typed_keys(d) == ["a", " ", "b"] and "never typed as Enter" in out
    assert 36 not in [e.get("key") for e in d.mac.posted]


def test_a_line_break_in_a_text_area_goes_in_with_the_value(d):
    doc = _textedit(d, value="")
    d.run("desktop_type", {"text": "a\nb", "field": "Document", "app": "TextEdit"}, "")
    assert doc.attrs["AXValue"] == "a\nb" and _typed_keys(d) == []


def test_a_password_field_never_gets_a_value(d):
    secret = Node(
        "AXTextField", (0, 30, 300, 30), AXSubrole="AXSecureTextField", AXTitle="Code"
    )
    win = Node("AXWindow", (0, 0, 400, 330), AXTitle="Login", kids=[secret])
    d.mac.add_app(902, "Login", win)
    d.mac.focused = secret
    assert d._os.set_text(None, "1234") is False
    assert (
        "password"
        in d.run("desktop_type", {"text": "1234", "app": "Login"}, "").lower()
    )
    assert "AXValue" not in secret.attrs


def _web_field(d):
    """A chat box on a web page in Chrome: its script ignores a value set."""
    box = Node(
        "AXTextArea",
        (20, 600, 500, 40),
        AXTitle="Message",
        AXValue="",
        AXIgnores=["AXValue", "AXSelectedText"],
    )
    page = Node("AXWebArea", (0, 80, 1200, 720), AXTitle="Chat", kids=[box])
    win = Node("AXWindow", (0, 0, 1200, 800), AXTitle="Chat", kids=[page])
    d.mac.add_app(501, "Google Chrome", win)
    d.mac.front_pid = 501
    # what the user had copied: a picture and its text
    d.mac.board.items = [PasteboardItem({"public.png": b"PNG", TEXT: "mine"})]
    return box


def test_a_web_field_is_pasted_into_and_the_clipboard_put_back(d):
    box = _web_field(d)
    out = d.run(
        "desktop_type", {"text": "hi\nthere", "field": "Message", "app": "Chrome"}, ""
    )
    assert (
        out.startswith("Typed into “Message”:") and box.attrs["AXValue"] == "hi\nthere"
    )
    assert d.mac.focused is box and _typed_keys(d) == []
    cmd_v = [(e["key"], e["flags"]) for e in d.mac.posted if e.get("down")]
    assert cmd_v == [(55, 1 << 20), (9, 1 << 20)]
    assert [i.forms for i in d.mac.board.items] == [
        {"public.png": b"PNG", TEXT: "mine"}
    ]


def test_a_paste_that_does_not_show_is_never_typed_a_second_time(d):
    """A page slow to show a paste (or one that keeps its text elsewhere) would get
    it twice: the answer says the field doesn't show it, and the model looks."""
    box = _web_field(d)
    d.mac.pastes = False
    out = d.run("desktop_type", {"text": "ok", "field": "Message", "app": "Chrome"}, "")
    assert _typed_keys(d) == [] and box.attrs["AXValue"] == ""
    assert "the field does not show the text" in out  # the model looks again
    assert [i.forms for i in d.mac.board.items] == [
        {"public.png": b"PNG", TEXT: "mine"}
    ]


def test_pilots_chip_shows_text_set_as_a_value(d):
    _textedit(d, value="")
    d.GLIDE = True
    d.CURSOR["typed"] = ""
    try:
        d.run(
            "desktop_type", {"text": "note", "field": "Document", "app": "TextEdit"}, ""
        )
    finally:
        d.GLIDE = False
    assert (d.CURSOR["state"], d.CURSOR["typed"]) == ("typing", "note")


def test_on_a_page_the_answer_names_the_field_that_had_the_cursor(d):
    """The cursor was left in "To" and the text was reported as in "From"."""
    to = Node("AXTextField", (0, 60, 400, 80), AXTitle="To", AXValue="")
    win = Node("AXWindow", (0, 0, 400, 330), AXTitle="Inbox", kids=[to])
    d.mac.add_app(901, "Google Chrome", win)
    d.mac.front_pid = 901
    d.mac.focused = to
    out = d.run("desktop_type", {"text": "x", "app": "Google Chrome"}, "")
    assert out.startswith("Typed into “To” (the field that had the cursor)")
