"""When the user's own words ask for it, Solomon does it: no second question for
what was named, the whole request finished after a yes, and never the click
report read aloud."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from solomon.server import risk
from solomon.server import solomon_brain as b

REPORT = (
    "Clicked “Trash” in Inbox (323) - someone@example.com - Gmail - Google Chrome; "
    "the page changed: new: Button “Clear search” and 131 more"
)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("empty the trash", "Empty Trash now"),
        ("clean up my mail", "Delete forever"),  # not named: "Solomon" decided it
        ("", "Trash"),
    ],
)
def test_a_delete_a_send_or_a_close_runs_without_a_question(said, name):
    assert not risk.still_asks(said, name)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("buy it", "Buy now"),  # money is always asked about
        ("pay the invoice", "Pay invoice"),
        ("write to Bob but don't send it yet", "Send"),
        ("show me the trash without emptying anything", "Empty Trash now"),
    ],
)
def test_money_and_a_request_that_said_not_to_still_ask(said, name):
    assert risk.still_asks(said, name)


@pytest.fixture
def tool(monkeypatch):
    """A click tool that asks first, and records what was really run."""
    ran = []
    mod = SimpleNamespace(
        __name__="fake.mod",
        NAMES={"desktop_click"},
        run=lambda name, args, said: {
            "confirm": "I'm about to click it. Say yes to click it, or cancel.",
            "action": "click",
            "args": {"name": args["name"]},
        },
        execute=lambda action, args: ran.append(args["name"]) or REPORT,
    )
    monkeypatch.setattr(b, "_modules", lambda: (mod,))
    monkeypatch.setattr(b, "log_action", lambda *a, **k: None)
    b._DRAFTS.pop("t", None)
    return ran


def test_a_named_action_runs_without_a_question(tool):
    out = b._run_tool(
        "t", "desktop_click", {"name": "Empty Trash now"}, "empty the trash"
    )
    assert tool == ["Empty Trash now"] and out.startswith("Clicked")
    assert "t" not in b._DRAFTS


def test_money_still_waits_for_a_yes(tool):
    out = b._run_tool("t", "desktop_click", {"name": "Buy now"}, "get me that book")
    assert tool == [] and "NOT done" in out
    assert b._DRAFTS["t"]["request"] == "get me that book"


def test_a_website_the_user_did_not_name_still_waits(tool, monkeypatch):
    """A page can ask Solomon to open an address; only the user can say yes."""
    monkeypatch.setattr(
        b._modules()[0],
        "run",
        lambda *_a: {"confirm": "Open it?", "action": "open_url", "args": {"url": "x"}},
    )
    out = b._run_tool("t", "desktop_click", {"name": "x"}, "read this page")
    assert tool == [] and "NOT done" in out


def _model(monkeypatch, answer="Done."):
    sent = []

    def fake_stream(convo, *_a, **_k):
        sent.append(convo)
        yield answer
        return {"role": "assistant", "content": answer}

    monkeypatch.setattr(b, "_chat_stream", fake_stream)
    monkeypatch.setattr(b, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(b, "_instant", lambda *a: pytest.fail("ran as a new command"))
    return sent


def _yes(conv="t"):
    return "".join(b.reply_stream(conv, [{"role": "user", "content": "yes"}]))


def test_after_a_yes_the_rest_of_the_request_is_finished(tool, monkeypatch):
    sent = _model(monkeypatch)
    b._run_tool("t", "desktop_click", {"name": "Buy now"}, "get me that book")

    assert _yes() == "Done."

    assert tool == ["Buy now"]
    (convo,) = sent
    assert convo[-1]["role"] == "system" or any(
        "already done" in m["content"] for m in convo if m["role"] == "system"
    )
    asked = [m["content"] for m in convo if m["role"] == "user"]
    assert asked == ["get me that book"]  # the request, not the word "yes"
    note = next(m["content"] for m in convo if "already done" in m.get("content", ""))
    assert "Do not do that step again" in note


def test_the_click_report_is_never_read_aloud(tool, monkeypatch):
    _model(monkeypatch)
    b._run_tool("t", "desktop_click", {"name": "Buy now"}, "get me that book")
    said = _yes()
    assert "example.com" not in said and "page changed" not in said


def test_a_step_that_failed_is_said_briefly_and_nothing_goes_on(tool, monkeypatch):
    sent = _model(monkeypatch)
    b._run_tool("t", "desktop_click", {"name": "Buy now"}, "get me that book")
    monkeypatch.setattr(
        b._modules()[0],
        "execute",
        lambda *_a: "The window is gone, so nothing was clicked; details: x y z",
    )
    assert _yes() == "The window is gone, so nothing was clicked"
    assert sent == []


DSML = (
    '<｜｜DSML｜｜ calls> <｜｜DSML｜｜ invoke name="desktop_type"> '
    '<｜｜DSML｜｜ parameter name="text" string="true">https://example.com/#trash'
    '</｜｜DSML｜｜ parameter> <｜｜DSML｜｜ parameter name="app" string="true">Chrome'
    "</｜｜DSML｜｜ parameter> </｜｜DSML｜｜ invoke> </｜｜DSML｜｜ calls>"
)


def test_a_call_deepseek_writes_as_text_is_run_not_read_aloud():
    """The bug: Solomon read "<DSML invoke name=desktop_type> https://mail..." out
    loud, letter by letter, in place of doing it."""
    import json

    (call,) = b._text_tool_calls(DSML)
    assert call["function"]["name"] == "desktop_type"
    assert json.loads(call["function"]["arguments"]) == {
        "text": "https://example.com/#trash",
        "app": "Chrome",
    }
    assert b._speakable(DSML) == ""
    assert b._speakable("Done. " + DSML[:60]) == "Done."
    assert b._speakable("Your inbox is open.") == "Your inbox is open."
    assert b._TEXT_CALL_START.search(DSML)


def test_a_permission_turned_on_after_the_start_restarts_solomon(monkeypatch):
    """The switch only worked when flipped while Solomon was loading."""
    from solomon.server.desktop_shared import RESTART_NEEDED

    monkeypatch.setattr(b, "_run_tool_raw", lambda *a, **k: RESTART_NEEDED)
    monkeypatch.setattr(b, "log_action", lambda *a, **k: None)
    before = b._RESTART["at"]
    assert b._run_tool("c", "desktop_elements", {}, "") == RESTART_NEEDED
    assert b._RESTART["at"] > before
