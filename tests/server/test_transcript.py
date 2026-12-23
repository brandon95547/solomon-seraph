"""One assistant, one transcript: the server keeps every turn (spoken to the
desktop app or typed in the HUD), and the HUD only reads it."""

from __future__ import annotations

import stat

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from solomon.server import solomon_brain as b


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(b, "_history_file", lambda: tmp_path / "history.jsonl")
    monkeypatch.setitem(b._HISTORY, "at", 0.0)
    app = FastAPI()
    app.include_router(b.solomon_router)
    return TestClient(app, base_url="http://127.0.0.1")


def _ask(client, monkeypatch, said, answer, **body):
    monkeypatch.setattr(b, "reply_events", lambda *a, **k: iter(answer))
    r = client.post(
        "/v1/solomon/reply/stream",
        json={
            "conversation_id": "desktop",
            "messages": [{"role": "user", "content": said}],
            **body,
        },
    )
    return r.text


def test_a_turn_is_kept_whoever_asked_and_the_hud_is_told(
    client, monkeypatch, tmp_path
):
    assert client.get("/v1/solomon/events").json()["history_at"] == 0
    assert _ask(client, monkeypatch, "open mail", ["Done", "."], spoken=True) == "Done."
    _ask(client, monkeypatch, "and close it", ["Closed."])  # typed in the HUD
    entries = client.get("/v1/solomon/history").json()["entries"]
    assert [(e["role"], e["text"]) for e in entries] == [
        ("user", "open mail"),
        ("solomon", "Done."),
        ("user", "and close it"),
        ("solomon", "Closed."),
    ]
    assert len({e["id"] for e in entries}) == 4
    assert client.get("/v1/solomon/events").json()["history_at"] == entries[-2]["ts"]
    mode = stat.S_IMODE((tmp_path / "history.jsonl").stat().st_mode)
    assert mode == 0o600  # what was said is its owner's only


def test_solomons_own_voice_heard_back_is_not_a_turn(client, monkeypatch):
    assert _ask(client, monkeypatch, "done all clear", []) == ""
    assert client.get("/v1/solomon/history").json()["entries"] == []


def test_the_hud_cannot_write_the_transcript(client):
    r = client.post("/v1/solomon/history", json={"entries": [{"role": "user"}]})
    assert r.status_code == 405


def test_events_carry_the_desktop_apps_state(client):
    client.post("/v1/solomon/presence", json={"state": "thinking"})
    events = client.get("/v1/solomon/events").json()
    assert events["state"] == "thinking"
    assert "hud_listening" not in events and "owner_lock" not in events


def test_after_a_restart_the_newest_line_comes_from_the_file(client, monkeypatch):
    _ask(client, monkeypatch, "hello", ["Hi."])
    newest = client.get("/v1/solomon/history").json()["entries"][-1]["ts"]
    monkeypatch.setitem(b._HISTORY, "at", 0.0)  # a fresh server
    assert client.get("/v1/solomon/events").json()["history_at"] == newest


def test_an_old_transcript_is_trimmed(client, monkeypatch, tmp_path):
    monkeypatch.setattr(b, "_HISTORY_KEEP", 4)
    for n in range(8):
        _ask(client, monkeypatch, f"q{n}", [f"a{n}."])
    lines = (tmp_path / "history.jsonl").read_text().splitlines()
    assert len(lines) <= 2 * 4 + 2 and '"a7."' in lines[-1]


def test_the_open_voice_setup_pauses_listening_until_it_closes(client, monkeypatch):
    assert client.get("/v1/solomon/events").json()["voice_setup_open"] is False
    client.post("/v1/solomon/voice/setup", json={"open": True})
    assert client.get("/v1/solomon/events").json()["voice_setup_open"] is True
    monkeypatch.setitem(b._VOICE_SETUP_OPEN, "at", b.time.time() - 11)  # window gone
    assert client.get("/v1/solomon/events").json()["voice_setup_open"] is False
    client.post("/v1/solomon/voice/setup", json={"open": True})
    client.post("/v1/solomon/voice/setup", json={"open": False})
    assert client.get("/v1/solomon/events").json()["voice_setup_open"] is False


def test_a_picture_the_model_saw_is_kept_beside_the_log(tmp_path, monkeypatch):
    """A wrong click is compared with what Solomon was looking at."""
    import base64

    from solomon.server import solomon_safety as safety

    logged = []
    monkeypatch.setattr(safety, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(safety, "log_action", lambda *row: logged.append(row))
    monkeypatch.setenv("SOLOMON_KEEP_PICTURES", "2")
    for n in range(3):
        safety.keep_picture("desktop", base64.b64encode(b"jpeg%d" % n).decode())
    kept = sorted((tmp_path / "pictures").glob("*.jpg"))
    assert len(kept) == 2  # only the newest stay
    assert (
        kept[-1].read_bytes() == b"jpeg2" and kept[-1].stat().st_mode & 0o777 == 0o600
    )
    assert logged[-1][1:3] == ("picture", {"file": kept[-1].name})

    monkeypatch.setenv("SOLOMON_KEEP_PICTURES", "0")
    safety.keep_picture("desktop", base64.b64encode(b"x").decode())
    assert len(list((tmp_path / "pictures").glob("*.jpg"))) == 2
