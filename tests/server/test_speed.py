"""Speed: one kept connection to the model, a request that starts the same every
time, no page read for a task about another app, no second walk of a window that
was read a moment ago."""

from __future__ import annotations

import time
from types import SimpleNamespace

import httpx
import pytest

from solomon.server import model_http, pc_control
from solomon.server import solomon_brain as b


def test_every_model_call_uses_the_one_kept_connection(monkeypatch):
    monkeypatch.setitem(model_http._STATE, "client", None)
    first = model_http.client()
    assert model_http.client() is first
    first.close()


def test_warming_asks_once_and_sends_no_key(monkeypatch):
    asked = []
    fake = SimpleNamespace(head=lambda url, **kw: asked.append((url, kw)))
    monkeypatch.setattr(model_http, "client", lambda: fake)
    monkeypatch.setitem(model_http._STATE, "warmed", {})
    assert model_http.warm("https://provider.example/v1/chat/completions")
    assert not model_http.warm("https://provider.example/v1/chat/completions")
    assert [u for u, _ in asked] == ["https://provider.example"]
    assert "headers" not in asked[0][1] and "json" not in asked[0][1]


def test_a_server_that_cant_be_reached_ahead_is_no_error(monkeypatch):
    def down(*_a, **_k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(model_http, "client", lambda: SimpleNamespace(head=down))
    monkeypatch.setitem(model_http._STATE, "warmed", {})
    assert model_http.warm("https://provider.example/v1") is False


def test_the_request_starts_with_the_same_words_every_time(monkeypatch):
    """The provider keeps the start of a request ready from the one before. The
    clock and the last steps used to sit in the first message, so every minute the
    whole prompt was new again."""
    sent = []

    def fake_stream(convo, *_a, **_k):
        sent.append(convo)
        yield "Hello."
        return {"role": "assistant", "content": "Hello."}

    monkeypatch.setattr(b, "_chat_stream", fake_stream)
    monkeypatch.setattr(b, "_prefetch", lambda *a, **k: None)
    clock = iter(["Current local time: 10:01.", "Current local time: 10:02."])
    monkeypatch.setattr(b, "_now", lambda: next(clock))
    for said in ("what is two plus two", "and three plus three"):
        list(b.reply_stream("speed", [{"role": "user", "content": said}]))
    one, two = sent
    assert one[0] == two[0] and one[0]["role"] == "system"
    assert "local time" not in one[0]["content"]
    assert "10:01" in one[-1]["content"] and "10:02" in two[-1]["content"]


@pytest.fixture
def apps(monkeypatch):
    found = {
        n: None for n in ("textedit", "filezilla", "mail", "google chrome", "notes")
    }
    monkeypatch.setattr(pc_control, "_installed_apps", lambda: found)


@pytest.mark.parametrize(
    ("said", "app"),
    [
        ("type hello in TextEdit", "textedit"),
        ("Quit FileZilla", "filezilla"),
        ("switch to the Notes", "notes"),
        ("check my mail", ""),  # the user's mail, in the browser: not Mail.app
        ("click the compose button", ""),
        ("open Google Chrome", ""),  # a browser is the page's own app
        ("open the issues tab", ""),
    ],
)
def test_a_task_names_another_app_only_after_a_word_that_leads_to_one(apps, said, app):
    assert pc_control.names_other_app(said) == app


def test_a_task_in_another_app_does_not_read_the_browser_first(apps, monkeypatch):
    read = []
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(
        b,
        "_run_tool",
        lambda conv, name, args, said: (
            read.append(args) or '{"page": {"elements": []}}'
        ),
    )
    assert b._prefetch("t", "type hello in TextEdit") is None
    assert read == []
    b._prefetch("t", "click the compose button")
    assert len(read) == 1  # a task that may be about the page still reads it


def test_windows_only_tools_are_not_offered():
    names = {t["function"]["name"] for t in b._tools()}
    assert "open_app" in names and not names & {"startup_apps", "set_startup_app"}


def test_a_window_read_a_moment_ago_is_not_walked_again(monkeypatch):
    from tests.mac_fakes import load_desktop

    d = load_desktop(monkeypatch, "darwin")
    win = SimpleNamespace(NativeWindowHandle=7)
    reads = []
    monkeypatch.setattr(d._os, "read", lambda w, unnamed=False: reads.append(1) or [])
    monkeypatch.setattr(d, "_thin", lambda els: False)
    d._elements(win)
    d._elements(win)  # right after: the same read
    assert len(reads) == 1
    d._CACHE[7] = (time.monotonic() - d.JUST_READ_S - 0.01, [])
    d._elements(win)  # older than a moment: the window is looked at again
    assert len(reads) == 2


def test_the_warm_route_opens_the_connection_and_only_for_this_computer(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(b.solomon_router)
    warmed = []
    monkeypatch.setattr(b, "_endpoint", lambda *a: ("https://p.example/v1", {}, "m"))
    monkeypatch.setattr(model_http, "warm", lambda url: warmed.append(url) or True)
    local = TestClient(app, base_url="http://127.0.0.1")
    assert local.post("/v1/solomon/warm", json={}).json() == {"warmed": True}
    assert warmed == ["https://p.example/v1"]
    other = TestClient(app, base_url="http://evil.example")
    assert other.post("/v1/solomon/warm", json={}).status_code >= 400
    assert len(warmed) == 1
