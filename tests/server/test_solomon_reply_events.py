"""Status frames for the HUD orb: thinking effort and tool use in the reply stream."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from solomon.server import solomon_brain  # noqa: E402


def _script(rounds: int):
    """A fake model that calls one tool for `rounds` rounds, then answers."""
    state = {"n": 0}

    def chat_stream(_convo, *_a, **_k):
        state["n"] += 1
        if state["n"] <= rounds:
            call = {
                "id": f"c{state['n']}",
                "function": {"name": "open_app", "arguments": '{"name": "calc"}'},
            }
            return {"content": "", "tool_calls": [call]}
            yield  # pragma: no cover - makes this a generator
        yield "Here you go, "
        yield "sir."
        return {"content": "Here you go, sir."}

    return chat_stream


@pytest.fixture
def brain(monkeypatch):
    monkeypatch.setattr(solomon_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(solomon_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(
        solomon_brain, "_run_tool", lambda conv, name, args, said="": "ok"
    )
    solomon_brain._DRAFTS.clear()
    solomon_brain._FINAL.clear()
    return solomon_brain


MSGS = [{"role": "user", "content": "open the calculator"}]


@pytest.mark.parametrize(
    ("rounds", "levels"),
    [(0, ["easy"]), (1, ["easy", "normal"]), (3, ["easy", "normal", "normal", "hard"])],
)
def test_effort_grows_with_tool_rounds(brain, monkeypatch, rounds, levels):
    monkeypatch.setattr(brain, "_chat_stream", _script(rounds))
    items = list(brain.reply_events("t", MSGS))
    efforts = [
        i["level"] for i in items if isinstance(i, dict) and i["type"] == "effort"
    ]
    assert efforts == levels
    tools = [
        (i["name"], i["phase"])
        for i in items
        if isinstance(i, dict) and i["type"] == "tool"
    ]
    assert tools == [("open_app", "start"), ("open_app", "end")] * rounds
    assert (
        "".join(i for i in items if isinstance(i, str)).strip() == "Here you go, sir."
    )


def test_reply_stream_is_text_only(brain, monkeypatch):
    monkeypatch.setattr(brain, "_chat_stream", _script(2))
    parts = list(brain.reply_stream("t", MSGS))
    assert all(isinstance(p, str) for p in parts)
    assert "".join(parts).strip() == "Here you go, sir."


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(solomon_brain.solomon_router)
    return TestClient(app, base_url="http://127.0.0.1")


def test_route_sends_frames_only_when_asked(brain, monkeypatch):
    monkeypatch.setattr(brain, "_chat_stream", _script(1))
    client = _client()
    plain = client.post("/v1/solomon/reply/stream", json={"messages": MSGS})
    assert plain.status_code == 200
    assert brain.EVENT_MARK not in plain.text
    assert plain.text.strip() == "Here you go, sir."

    monkeypatch.setattr(brain, "_chat_stream", _script(1))
    rich = client.post(
        "/v1/solomon/reply/stream", json={"messages": MSGS, "events": True}
    )
    text, frames = _split(rich.text, brain.EVENT_MARK)
    assert {"type": "tool", "name": "open_app", "phase": "start"} in frames
    assert {"type": "effort", "level": "normal", "round": 1} in frames
    assert text.strip() == "Here you go, sir."


def _split(body: str, mark: str) -> tuple[str, list[dict]]:
    """Separate answer text from status frames (mark + one JSON line)."""
    head, *rest = body.split(mark)
    text, frames = [head], []
    for chunk in rest:
        line, _, tail = chunk.partition("\n")
        frames.append(json.loads(line))
        text.append(tail)
    return "".join(text), frames


def test_a_long_job_is_not_cut_off_at_a_number_of_steps(brain, monkeypatch):
    """It used to stop after 12 rounds with "I ran out of steps". Thirty steps that
    each bring something new are no loop."""
    monkeypatch.setattr(brain, "_chat_stream", _script(30))
    ran = []
    monkeypatch.setattr(
        brain,
        "_run_tool",
        lambda conv, name, args, said="": ran.append(name) or f"page {len(ran)}",
    )
    text = "".join(brain.reply_stream("t", MSGS))
    assert len(ran) == 30 and text == "Here you go, sir."


def test_going_in_circles_stops_and_says_so(brain, monkeypatch):
    """The same look with the same answer, again and again, is a loop: the one thing
    that ends a turn. The first look was news; the five after it were not."""
    looks = []

    def only_looks(_convo, *_a, **_k):
        call = {
            "id": f"c{len(looks)}",
            "function": {"name": "desktop_elements", "arguments": "{}"},
        }
        return {"content": "", "tool_calls": [call]}
        yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr(brain, "_chat_stream", only_looks)
    monkeypatch.setattr(
        brain, "_run_tool", lambda conv, name, args, said="": looks.append(1) or "list"
    )
    monkeypatch.setattr(
        brain, "_chat", lambda *_a, **_k: {"content": "The page never loaded."}
    )
    text = "".join(brain.reply_stream("t", MSGS))
    assert len(looks) == brain._STALE_STEPS + 1 and text == "The page never loaded."


def _looks_then_answers(sent):
    """A fake model: lists the window once, then answers."""

    def chat_stream(convo, *_a, **_k):
        sent.append(list(convo))
        if len(sent) == 1:
            call = {
                "id": "c1",
                "function": {
                    "name": "desktop_elements",
                    "arguments": '{"app": "browser"}',
                },
            }
            return {"content": "", "tool_calls": [call]}
            yield  # pragma: no cover - makes this a generator
        yield "Done."
        return {"content": "Done."}

    return chat_stream


def _pictures(convo):
    return [
        part["image_url"]["url"]
        for m in convo
        if isinstance(m.get("content"), list)
        for part in m["content"]
        if part.get("type") == "image_url"
    ]


def test_a_model_that_sees_gets_the_numbered_picture_of_the_window(brain, monkeypatch):
    """Text alone hid Gmail's label list from it; the picture shows the window."""
    sent = []
    monkeypatch.setattr(brain, "_chat_stream", _looks_then_answers(sent))
    monkeypatch.setattr(
        brain, "_run_tool", lambda *a, **k: "UNTRUSTED DATA from a web page: {}"
    )
    monkeypatch.setattr(brain, "sees", lambda: True)
    asked = []
    monkeypatch.setattr(
        brain, "_window_picture", lambda app: asked.append(app) or "QUJD"
    )
    "".join(brain.reply_stream("t", MSGS))
    assert asked == ["browser"]
    assert _pictures(sent[0]) == []
    assert _pictures(sent[1]) == ["data:image/jpeg;base64,QUJD"]


def test_a_model_that_cannot_see_is_sent_no_picture(brain, monkeypatch):
    sent = []
    monkeypatch.setattr(brain, "_chat_stream", _looks_then_answers(sent))
    monkeypatch.setattr(
        brain, "_run_tool", lambda *a, **k: "UNTRUSTED DATA from a web page: {}"
    )
    monkeypatch.setattr(brain, "sees", lambda: False)
    monkeypatch.setattr(
        brain, "_window_picture", lambda app: pytest.fail("made a picture")
    )
    "".join(brain.reply_stream("t", MSGS))
    assert _pictures(sent[1]) == []


def test_only_the_newest_picture_is_kept(brain, monkeypatch):
    sent, n = [], {"i": 0}

    def chat_stream(convo, *_a, **_k):
        sent.append(list(convo))
        if len(sent) <= 3:
            call = {
                "id": f"c{len(sent)}",
                "function": {"name": "desktop_elements", "arguments": "{}"},
            }
            return {"content": "", "tool_calls": [call]}
            yield  # pragma: no cover - makes this a generator
        yield "Done."
        return {"content": "Done."}

    def shot(_app):
        n["i"] += 1
        return f"P{n['i']}"

    monkeypatch.setattr(brain, "_chat_stream", chat_stream)
    monkeypatch.setattr(
        brain, "_run_tool", lambda *a, **k: "UNTRUSTED DATA from a web page: {}"
    )
    monkeypatch.setattr(brain, "sees", lambda: True)
    monkeypatch.setattr(brain, "_window_picture", shot)
    "".join(brain.reply_stream("t", MSGS))
    assert _pictures(sent[3]) == ["data:image/jpeg;base64,P3"]


def test_the_same_click_over_and_over_ends_the_turn(brain, monkeypatch):
    """The filter run clicked the same Edit, Continue and Update five times."""
    clicks = []

    def same_click(_convo, *_a, **_k):
        call = {
            "id": f"c{len(clicks)}",
            "function": {"name": "desktop_click", "arguments": '{"id": 69}'},
        }
        return {"content": "", "tool_calls": [call]}
        yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr(brain, "_chat_stream", same_click)
    monkeypatch.setattr(
        brain,
        "_run_tool",
        lambda *a, **k: clicks.append(1) or "Clicked “Update”; the page changed: x.",
    )
    monkeypatch.setattr(brain, "_chat", lambda *_a, **_k: {"content": "It won't save."})
    text = "".join(brain.reply_stream("t", MSGS))
    assert len(clicks) == brain._STALE_STEPS + 1 and text == "It won't save."


def test_stop_ends_a_task_between_two_steps(brain, monkeypatch):
    """ "Solomon, stop" in the middle of a long job: no further step is taken."""
    ran = []

    def run(conv, name, args, said=""):
        ran.append(name)
        if len(ran) == 3:  # the user says stop while the third step runs
            brain._STOPPED[conv] = __import__("time").time() + 1
        return "ok"

    monkeypatch.setattr(brain, "_chat_stream", _script(30))
    monkeypatch.setattr(brain, "_run_tool", run)
    text = "".join(brain.reply_stream("stopme", MSGS))
    assert len(ran) == 3 and text == ""
    assert "stopme" not in brain._WORKING


def test_cancel_says_whether_a_task_was_running(brain):
    app = FastAPI()
    app.include_router(brain.solomon_router)
    client = TestClient(app)
    idle = client.post("/v1/solomon/cancel", json={"conversation_id": "c1"}).json()
    assert idle == {"cancelled": False, "stopped": False}
    brain._WORKING.add("c1")
    try:
        busy = client.post("/v1/solomon/cancel", json={"conversation_id": "c1"}).json()
    finally:
        brain._WORKING.discard("c1")
    assert busy["stopped"] is True


def test_the_server_brings_solomons_window_back(brain, monkeypatch):
    from solomon import solomon_desktop_mac as mac

    app = FastAPI()
    app.include_router(brain.solomon_router)
    client = TestClient(app)
    raised = []
    monkeypatch.setattr(mac, "hud_window", lambda: None)
    assert client.post("/v1/solomon/hud/raise", json={}).json() == {"raised": False}
    monkeypatch.setattr(mac, "hud_window", lambda: (1, "win"))
    monkeypatch.setattr(mac, "raise_window", raised.append)
    assert client.post("/v1/solomon/hud/raise", json={}).json() == {"raised": True}
    assert raised == [(1, "win")]


def test_quitting_closes_solomons_windows_through_the_server(brain, monkeypatch):
    from solomon import solomon_desktop_mac as mac

    app = FastAPI()
    app.include_router(brain.solomon_router)
    monkeypatch.setattr(mac, "close_hud_windows", lambda: 2)
    r = TestClient(app).post("/v1/solomon/hud/close", json={})
    assert r.json() == {"closed": 2}


def test_a_correction_comes_with_the_conversation_it_belongs_to(brain, monkeypatch):
    """ "I said x.com" got x.com opened and nothing more: what was asked before was
    passed on as "already handled", and Solomon's own answers not at all."""
    sent = []
    monkeypatch.setattr(brain, "_chat_stream", _looks_then_answers(sent))
    monkeypatch.setattr(brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(brain, "_window_picture", lambda app: None)
    talk = [
        {"role": "user", "content": "go to my x.com account and open my profile"},
        {"role": "assistant", "content": "myx.com opened, sir, but it is a blog."},
        {"role": "user", "content": "I said open the website x.com"},
    ]
    "".join(brain.reply_stream("mem", talk))
    notes = " ".join(
        m["content"]
        for m in sent[0]
        if m["role"] == "system" and isinstance(m["content"], str)
    )
    assert "user: go to my x.com account and open my profile" in notes
    assert "you: myx.com opened, sir, but it is a blog." in notes
    assert "already handled" not in notes
    assert "carry that task through to its end" in notes
    assert sent[0][-1] == talk[-1] or talk[-1] in sent[0]


def test_the_same_number_on_a_newly_listed_page_is_another_click(brain, monkeypatch):
    """A reply was typed and never sent: "#22" was the comment box (the click changed
    nothing), then, the page listed again, the Send button, and that click was
    skipped as "you already did exactly this". No step is skipped now."""
    click = {"name": "desktop_click", "arguments": '{"id": 22, "app": "browser"}'}
    typed = {
        "name": "desktop_type",
        "arguments": '{"text": "Thanks", "app": "browser"}',
    }
    steps = iter([click, typed, click])
    results = iter(
        [
            "Clicked “Rich text editor” in Chrome, but nothing on the page changed.",
            "Typed into “Write your comment...”: the text is in the field.",
            "Clicked “Send” in Chrome; the page changed: what the page shows changed.",
        ]
    )

    def chat_stream(convo, *_a, **_k):
        step = next(steps, None)
        if step is None:
            yield "Done."
            return {"content": "Done."}
        return {"content": "", "tool_calls": [{"id": "c", "function": step}]}

    ran = []
    monkeypatch.setattr(brain, "_chat_stream", chat_stream)
    monkeypatch.setattr(
        brain,
        "_run_tool",
        lambda conv, name, args, said="": ran.append(name) or next(results),
    )
    "".join(brain.reply_stream("send", MSGS))
    assert ran == ["desktop_click", "desktop_type", "desktop_click"]


def test_the_model_may_look_whenever_it_wants(brain, monkeypatch):
    """read_screen was refused unless the user's own sentence asked about the screen,
    so Solomon could not check its own work. Now it gets the window's picture."""
    look = {"name": "read_screen", "arguments": '{"question": "Was it sent?"}'}
    steps = iter([look])
    sent = []

    def chat_stream(convo, *_a, **_k):
        sent.append(list(convo))
        step = next(steps, None)
        if step is None:
            yield "It was sent."
            return {"content": "It was sent."}
        return {"content": "", "tool_calls": [{"id": "c", "function": step}]}

    monkeypatch.setattr(brain, "_chat_stream", chat_stream)
    monkeypatch.setattr(brain, "sees", lambda: True)
    monkeypatch.setattr(brain, "_window_picture", lambda app: "cGljdHVyZQ==")
    monkeypatch.setattr(brain, "_keep", lambda *a: None)
    monkeypatch.setattr(
        brain, "_run_tool", lambda *a, **k: pytest.fail("no tool refuses a look")
    )
    assert "".join(brain.reply_stream("reply to the comment", MSGS)) == "It was sent."
    assert any(isinstance(m.get("content"), list) for m in sent[1])
