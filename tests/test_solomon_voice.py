"""Solomon's voice: clean audio, a choice of natural voices, kept in one place."""

from __future__ import annotations

import json

import numpy as np
import pytest

from solomon import solomon_voice


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "desktop.json"
    monkeypatch.setattr(solomon_voice, "SETTINGS", path)
    monkeypatch.setattr(solomon_voice, "_CACHE", {"mtime": None, "voice": ""})
    return path


def test_clean_audio_never_clips_and_starts_and_ends_at_silence():
    sr = 24000
    t = np.arange(sr) / sr
    loud = np.concatenate(
        [np.zeros(sr), 1.4 * np.sin(2 * np.pi * 220 * t), np.zeros(sr)]
    )
    y = solomon_voice.clean(loud.astype(np.float32), sr)
    assert np.max(np.abs(y)) <= solomon_voice.PEAK + 1e-6
    assert abs(y[0]) < 1e-3 and abs(y[-1]) < 1e-3  # faded: no click
    assert len(y) < 1.3 * sr  # the second of silence on each side is trimmed


def test_no_effect_is_added():
    sr = 24000
    tone = (0.5 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)).astype(np.float32)
    y = solomon_voice.clean(tone, sr)
    mid = slice(sr // 4, sr // 2)
    assert np.allclose(y[mid], tone[mid])  # the voice itself is untouched


def test_an_old_or_unknown_stored_voice_becomes_the_default(settings):
    for old in ("", "en-GB-RyanNeural", "en-US-ChristopherNeural"):
        settings.write_text(json.dumps({"voice": old, "listening": True}))
        solomon_voice._CACHE["mtime"] = None
        assert solomon_voice.chosen() == "en-US-AndrewNeural"


def test_a_chosen_voice_is_kept_beside_the_other_settings(settings):
    settings.write_text(json.dumps({"listening": False}))
    solomon_voice.choose("en-GB-OliverNeural")
    saved = json.loads(settings.read_text())
    assert saved == {"listening": False, "voice": "en-GB-OliverNeural"}
    assert solomon_voice.chosen() == "en-GB-OliverNeural"
    with pytest.raises(ValueError):
        solomon_voice.choose("xx-Evil-Voice")


def test_the_desktop_app_keeps_the_voice_the_hud_chose(settings, monkeypatch):
    from solomon import solomon_desktop

    monkeypatch.setattr(solomon_desktop, "SETTINGS", settings)
    solomon_voice.choose("en-US-AvaNeural")
    solomon_desktop.save_settings({"listening": True, "voice": "stale"})
    assert json.loads(settings.read_text())["voice"] == "en-US-AvaNeural"


def test_the_hud_lists_and_chooses_voices(settings):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from solomon.server import solomon_brain

    app = FastAPI()
    app.include_router(solomon_brain.solomon_router)
    c = TestClient(app, base_url="http://127.0.0.1")
    d = c.get("/v1/solomon/voices").json()
    assert d["voice"] == "en-US-AndrewNeural" and len(d["voices"]) == 6
    assert c.post("/v1/solomon/voices", json={"voice": "en-US-EmmaNeural"}).is_success
    assert c.get("/v1/solomon/voices").json()["voice"] == "en-US-EmmaNeural"
    assert c.post("/v1/solomon/voices", json={"voice": "nope"}).status_code == 400
    bad = c.post("/v1/solomon/speak", json={"text": "hi", "voice": "nope"})
    assert bad.status_code == 400
