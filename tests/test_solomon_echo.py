from solomon.echo import is_echo

SAID = [
    "I am Solomon, an AI assistant made to control your computer.",
    "The weather is sunny today.",
]


def test_own_voice_is_ignored():
    assert is_echo("an AI assistant made to control your computer", SAID)
    assert is_echo("the weather is sunny", SAID)


def test_the_user_still_gets_through():
    assert not is_echo("what time is it", SAID)
    assert not is_echo("open chrome", SAID)
    assert not is_echo("stop", SAID)  # one word: too short to call an echo
    assert not is_echo("what is the weather tomorrow in Delhi", SAID)


def test_a_misheard_echo_is_still_an_echo():
    """The bug: Solomon said "Gmail ... Chrome", Whisper heard "Email Chrome"."""
    said = ["Click Delete all spam in Gmail, Google Chrome — yes or no?"]
    assert is_echo("Email Chrome", said)


def test_solomon_hearing_itself_mid_confirm_runs_nothing(monkeypatch):
    """While it asks "yes or no", its own words coming back never wake it, even
    when the room's echo makes them sound like a command."""
    from types import SimpleNamespace

    import numpy as np

    from solomon import solomon_desktop, voice_id

    heard, stopped = [], []
    mouth = SimpleNamespace(
        recent=lambda: ["Click Delete all spam in Gmail, Google Chrome — yes or no?"],
        stop=lambda: stopped.append(1),
    )
    mouth.echo = lambda t: is_echo(t, mouth.recent())
    app = SimpleNamespace(mouth=mouth, set_state=lambda _s: None)
    ears = solomon_desktop.Ears(app)
    monkeypatch.setattr(ears, "_hear", lambda *a, **k: heard.append(a))
    monkeypatch.setattr(voice_id, "active", lambda: False)
    clip = np.zeros(16000, np.float32)
    for text in ("Email Chrome", "Delete all spam in Gmail", "yes or no"):
        ears._burst(None, None, [], 0.0, text, clip, echoing=True)
    assert heard == [] and stopped == []
    ears._burst(None, None, [], 0.0, "stop", clip, echoing=True)
    assert stopped == [1] and heard == []


def test_talking_over_solomon_without_its_name_is_not_listened_to(monkeypatch):
    """A call or a video while Solomon speaks: only its name gets its ear."""
    from types import SimpleNamespace

    import numpy as np

    from solomon import solomon_desktop, voice_id

    heard, stopped = [], []
    mouth = SimpleNamespace(
        recent=lambda: ["The weather is sunny today."],
        stop=lambda: stopped.append(1),
        echo=lambda _t: False,
    )
    ears = solomon_desktop.Ears(SimpleNamespace(mouth=mouth, set_state=lambda _s: None))
    monkeypatch.setattr(ears, "_hear", lambda *a, **k: heard.append(a))
    monkeypatch.setattr(voice_id, "is_owner", lambda _a: True)
    clip = np.zeros(16000, np.float32)
    ears._burst(None, None, [], 0.0, "wait, open chrome instead", clip, echoing=True)
    ears._burst(None, None, [], 0.0, "open my calendar now", clip, echoing=False)
    assert heard == [] and stopped == []
    ears._burst(None, None, [], 0.0, "Solomon, open chrome", clip, echoing=False)
    assert len(heard) == 1


def test_the_voice_is_brought_to_the_speakers_rate_without_changing_it():
    """24 kHz on 48 kHz speakers: converted here in one piece, not by the sound
    system block by block (one place a crackle comes from)."""
    import numpy as np

    from solomon import solomon_voice

    sr = 24000
    t = np.arange(sr) / sr
    tone = (0.5 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    out, rate = solomon_voice.to_rate(tone, sr, 48000)
    ideal = 0.5 * np.sin(2 * np.pi * 1000 * np.arange(len(out)) / rate)
    assert rate == 48000 and len(out) == 2 * len(tone)
    assert np.abs(out - ideal)[2000:-2000].max() < 0.005
    # no whole multiple: left for the sound system
    assert solomon_voice.to_rate(tone, sr, 44100)[1] == sr
    assert solomon_voice.to_rate(tone, 48000, 48000)[1] == 48000
