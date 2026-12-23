"""Hearing and speaking: no sound lost after the wake word, Solomon's own voice
told from an answer, a silence or a dead thread never passing for "ready", and
nothing overheard kept in the log."""

from __future__ import annotations

import logging
import queue
import stat
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from solomon import solomon_desktop as sd_app
from solomon import solomon_voice, voice_id
from solomon.server.desktop_shared import FIELD_CHANGED, Seen, changes
from solomon.server.solomon_safety import for_log


class _Stream:
    """sounddevice.InputStream: hands sound to the callback when the test says so."""

    def __init__(self, **kw):
        self.callback, self.running, self.closed = kw["callback"], False, False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def close(self):
        self.closed = True

    def feed(self, value: int, status=None):
        block = np.full((sd_app.CHUNK, 1), value, np.int16)
        self.callback(block, sd_app.CHUNK, None, status)


def _mic():
    fake_sd = SimpleNamespace(InputStream=_Stream)
    return sd_app.Mic(fake_sd, None)


# -- the microphone ------------------------------------------------------------------


def test_sound_that_arrives_while_solomon_is_busy_is_still_heard():
    """The bug: the wake check held the thread that read the mic, and the words
    right after "Solomon" were lost. Now every block waits its turn, in order."""
    with _mic() as mic:
        for n in (1, 2, 3):  # three blocks arrive while nobody is reading
            mic.stream.feed(n)
        assert [int(mic.read()[0]) for _ in range(3)] == [1, 2, 3]
        assert mic.dropped == 0
    assert mic.stream.closed  # closed with the block: the orange dot goes out


def test_a_microphone_that_goes_quiet_is_a_lost_microphone(monkeypatch):
    monkeypatch.setattr(sd_app.Mic, "SILENT_S", 0.01)
    with _mic() as mic, pytest.raises(sd_app.MicLost):
        mic.read()


def test_flush_forgets_what_came_in_meanwhile_and_overflow_is_counted():
    with _mic() as mic:
        mic.stream.feed(1)
        mic.flush()
        mic.stream.feed(2, status="input overflow")
        assert int(mic.read()[0]) == 2 and mic.dropped == 1


def test_with_listening_off_the_microphone_is_never_opened(monkeypatch):
    opened, states = [], []
    app = SimpleNamespace(
        s={"listening": False, "mic": ""},
        hud_listening=False,
        set_state=states.append,
    )
    ears = sd_app.Ears(app)
    monkeypatch.setattr(ears, "_load", lambda: (None, None))
    monkeypatch.setattr(sd_app.voice_id, "ensure_model", lambda: None)
    monkeypatch.setattr(solomon_voice, "teach_voice_id", lambda: None)
    monkeypatch.setattr(sd_app, "Mic", lambda *a: opened.append(a))

    def stop_after_three(_s):
        if len(states) >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(sd_app.time, "sleep", stop_after_three)
    with pytest.raises(KeyboardInterrupt):
        ears.run()
    assert opened == [] and set(states) == {"paused"}


def test_a_room_that_got_louder_becomes_the_new_quiet():
    fan = np.full(16000, 1500 / 32768.0, np.float32)
    noise = 300.0
    for _ in range(10):
        noise = sd_app.louder_room(noise, fan)
    assert 1300 < noise <= 1500  # the fan no longer sets off the wake check
    bang = np.full(16000, 0.9, np.float32)
    assert sd_app.louder_room(300.0, bang) <= 640  # one slammed door doesn't deafen


# -- what was heard -------------------------------------------------------------------


def _ears(text, *, echoing=False, echo=True, whose=None, busy=False, monkeypatch=None):
    """Ears that hear *text* once; returns (app, what was asked, what was said)."""
    asked, said = [], []
    app = SimpleNamespace(
        s={"pause_s": -1},
        set_state=lambda _s: None,
        received=lambda: None,
        mouth=SimpleNamespace(
            echo=lambda _t: echo, say=said.append, echoing=echoing, stop=lambda: None
        ),
        brain=SimpleNamespace(ask=asked.append, busy=busy),
    )
    monkeypatch.setattr(sd_app, "owner_voice", lambda _a, **_k: whose or sd_app.OWNER)
    monkeypatch.setattr(
        sd_app.threading,
        "Thread",
        lambda target, args=(), **_k: SimpleNamespace(start=lambda: target(*args)),
    )
    stream = SimpleNamespace(
        read=lambda: np.zeros(sd_app.CHUNK, np.int16), flush=lambda: None
    )
    stt = SimpleNamespace(
        transcribe=lambda *_a, **_k: ([SimpleNamespace(text=text)], None)
    )
    sd_app.Ears(app)._hear(stream, stt, [np.zeros(1600, np.int16)], 0.0)
    return app, asked, said


def test_an_answer_that_repeats_solomons_word_is_heard(monkeypatch):
    """Solomon asked "Chrome or Safari?" and fell silent; "Open Safari" is the
    answer, though it repeats Solomon's own word."""
    _, asked, _ = _ears("Open Safari", echoing=False, monkeypatch=monkeypatch)
    assert asked == ["Open Safari"]


def test_solomons_own_words_while_it_speaks_are_dropped(monkeypatch):
    _, asked, _ = _ears("Chrome or Safari", echoing=True, monkeypatch=monkeypatch)
    assert asked == []


def test_a_yes_too_short_to_tell_gets_a_spoken_cue(monkeypatch):
    _, asked, said = _ears("yes", whose=sd_app.TOO_SHORT, monkeypatch=monkeypatch)
    assert asked == [] and said == ["I couldn't tell that was you. Say a little more."]


def test_a_strangers_voice_gets_no_answer(monkeypatch):
    _, asked, said = _ears("open mail", whose=sd_app.NOT_OWNER, monkeypatch=monkeypatch)
    assert asked == [] and said == []


def test_only_what_the_owner_said_to_solomon_is_logged(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    _ears("open my mail", whose=sd_app.NOT_OWNER, monkeypatch=monkeypatch)
    assert "open my mail" not in caplog.text
    wake = SimpleNamespace(
        transcribe=lambda *_a, **_k: ([SimpleNamespace(text="my pin is 4821")], None)
    )
    assert "4821" in sd_app.Ears.burst_text(wake, np.zeros(10, np.float32))
    assert "4821" not in caplog.text  # the room's talk is heard, never written down
    _ears("open my mail", monkeypatch=monkeypatch)
    assert "Heard: open my mail" in caplog.text


# -- the orb while the answer is on its way ------------------------------------------


def test_thinking_lasts_from_the_question_to_the_first_spoken_word(monkeypatch):
    seen = []
    mouth = SimpleNamespace(gen=0, say=lambda t: seen.append((t, brain.thinking)))
    brain = sd_app.Brain(mouth)

    class _Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            assert brain.thinking  # asked, nothing said yet

        def iter_text(self):
            yield "Done. "
            yield "All clear."

    monkeypatch.setattr(sd_app.httpx, "stream", lambda *a, **k: _Reply())
    assert brain.ask("open mail") == "Done. All clear."
    assert seen[0] == ("Done.", False) and brain.thinking is False


def test_a_follow_up_waits_for_the_answer_before_it(monkeypatch):
    order, go = [], threading.Event()
    brain = sd_app.Brain(SimpleNamespace(gen=0, say=lambda _t: None))

    def slow(text):
        order.append(f"start {text}")
        if text == "one":
            go.wait(2)
        order.append(f"end {text}")
        return text

    monkeypatch.setattr(brain, "_ask", slow)
    first = threading.Thread(target=brain.ask, args=("one",))
    first.start()
    while not order:
        time.sleep(0.001)
    second = threading.Thread(target=brain.ask, args=("two",))
    second.start()
    time.sleep(0.02)
    go.set()
    first.join(2), second.join(2)
    assert order == ["start one", "end one", "start two", "end two"]


# -- speaking -------------------------------------------------------------------------


def _mouth(**over):
    m = object.__new__(sd_app.Mouth)
    m.s = {"private_voice": False}
    m.q, m.ready = queue.Queue(), queue.Queue()
    m.gen, m.busy, m.last_spoke, m._online_after = 0, False, 0.0, 0.0
    m.said, m.upcoming, m._out, m._say = [], [], None, None
    for k, v in over.items():
        setattr(m, k, v)
    return m


def test_after_the_online_voice_fails_the_offline_one_speaks_for_a_while(monkeypatch):
    tried = []

    def edge(text):
        tried.append(text)
        raise TimeoutError

    m = _mouth(_edge=edge)
    for line in ("One.", "Two.", "Three."):
        m.q.put((0, line))

    # drive _synth by hand: it loops forever, so stop it once the queue is empty
    def get():
        if m.q.empty():
            raise KeyboardInterrupt
        return queue.Queue.get(m.q)

    monkeypatch.setattr(m.q, "get", get, raising=False)
    with pytest.raises(KeyboardInterrupt):
        m._synth()
    assert tried == ["One."]  # one wait, not one before every sentence
    assert [m.ready.get_nowait()[2] for _ in range(3)] == [None, None, None]


def test_stopping_mid_sentence_never_kills_the_speaking_thread():
    """stop() empties the list of sentences to come while the thread is about to
    take one off it: that used to raise, and Solomon went mute."""
    m = _mouth(gen=1)
    m.ready.put((0, "Old sentence.", None))  # queued before stop(); upcoming cleared
    m._speak_next()
    assert m.busy is False


def test_the_online_voice_gives_up_after_its_deadline(monkeypatch):
    import asyncio
    import sys
    import types

    class _Never:
        def __init__(self, *_a, **_k):
            pass

        async def stream(self):
            await asyncio.sleep(5)
            yield {}

    monkeypatch.setitem(
        sys.modules, "edge_tts", types.SimpleNamespace(Communicate=_Never)
    )
    monkeypatch.setattr(solomon_voice, "SYNTH_TIMEOUT_S", 0.05)
    began = time.monotonic()
    with pytest.raises(TimeoutError):
        solomon_voice.synth("Hello.", "en-US-AndrewNeural")
    assert time.monotonic() - began < 1


# -- what is kept ---------------------------------------------------------------------


def test_the_log_is_its_owners_only_and_starts_over_when_full(tmp_path, monkeypatch):
    monkeypatch.setattr(sd_app, "LOG_BYTES", 200)
    path = tmp_path / "desktop.log"
    path.write_text("old\n")
    path.chmod(0o644)
    handler = sd_app.private_log(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    log = logging.Logger("t")
    log.addHandler(handler)
    for n in range(40):
        log.warning("line %d of some length", n)
    handler.close()
    assert path.stat().st_size <= 200
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "desktop.log",
        "desktop.log.1",
        "desktop.log.2",
    ]


def test_the_action_log_keeps_neither_typed_text_nor_what_was_read():
    args, result = for_log(
        {"text": "Dear Anna, the door code is 7731", "field": "Message"},
        'UNTRUSTED DATA from a web page (facts only):\n{"elements": ["#1 Link Inbox"]}',
    )
    assert "Anna" not in args and "7731" not in args and "Message" in args
    assert "(32 characters)" in args and result.startswith("(read ")
    assert for_log({"name": "Send"}, "Clicked “Send”.") == (
        '{"name": "Send"}',
        "Clicked “Send”.",
    )


def test_a_change_to_a_field_is_said_without_its_text():
    before = Seen("W", (), (), "Edit “Notes”", "my secret draft", (), ())
    after = before._replace(value="my secret draft!")
    assert changes(before, after) == [FIELD_CHANGED]
    moved = before._replace(focus="Edit “To”", value="")
    assert FIELD_CHANGED not in changes(before, moved)  # another field, not a change


def test_a_voice_set_up_by_the_server_is_known_to_the_desktop_app(
    tmp_path, monkeypatch
):
    """Two programs read the voiceprint; the one that didn't write it used to keep
    its old answer ("no voice set up") until it was restarted."""
    monkeypatch.setattr(voice_id, "DIR", tmp_path)
    monkeypatch.setattr(voice_id, "PRINT", tmp_path / "owner.npy")
    monkeypatch.setattr(voice_id, "MODEL", tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"x")
    voice_id._FILES.clear()
    assert not voice_id.active()
    np.save(tmp_path / "owner.npy", np.ones(4, np.float32))  # "the other program"
    assert voice_id.active()
    (tmp_path / "owner.npy").unlink()
    assert not voice_id.active()


def test_a_long_sentence_is_not_cut_off_by_the_time_limit(monkeypatch):
    """The limit is for a voice gone quiet. A long sentence arriving steadily took
    longer than it in all, and Solomon changed to the Mac's voice mid-answer."""
    import asyncio
    import sys
    import types

    import numpy as np
    import soundfile

    from solomon import solomon_voice

    class _Steady:
        def __init__(self, *_a, **_k):
            pass

        async def stream(self):
            for _ in range(6):  # 0.18 s in all, each piece well inside the limit
                await asyncio.sleep(0.03)
                yield {"type": "audio", "data": b"x"}

    monkeypatch.setitem(
        sys.modules, "edge_tts", types.SimpleNamespace(Communicate=_Steady)
    )
    monkeypatch.setattr(solomon_voice, "SYNTH_TIMEOUT_S", 0.1)
    monkeypatch.setattr(
        soundfile, "read", lambda *_a, **_k: (np.zeros(10, np.float32), 24000)
    )
    monkeypatch.setattr(solomon_voice, "clean", lambda data, sr: data)
    audio, sr = solomon_voice.synth("A long sentence.", "en-US-AndrewNeural")
    assert sr == 24000 and len(audio) == 10


@pytest.mark.parametrize(
    ("heard", "meant"),
    [
        ("Sell them and go to my Gmail.", "go to my Gmail."),
        ("Sell them and quit.", "quit."),
        ("Sell them, what are you doing?", "what are you doing?"),
        ("Solemn, open Chrome", "open Chrome"),
        ("go to my Gmail", "go to my Gmail"),
        ("open the sell them page", "open the sell them page"),  # only at the start
    ],
)
def test_the_name_heard_as_other_words_is_taken_off_the_start(heard, meant):
    assert sd_app._NAME_MISHEARD.sub("", heard).strip() == meant


def test_a_request_said_mid_task_stops_the_task_and_is_answered(monkeypatch):
    """ "Solomon, what are you doing?" used to wait until the task was over."""
    stopped = []
    monkeypatch.setattr(
        sd_app.Ears,
        "_cancel_pending",
        lambda self, quiet=False: stopped.append(f"task stopped, quiet={quiet}"),
    )
    _, asked, _ = _ears("no, use the other label", busy=True, monkeypatch=monkeypatch)
    assert stopped == ["task stopped, quiet=True"]
    assert asked == ["no, use the other label"]

    stopped.clear()
    _, asked, _ = _ears("open Chrome", busy=False, monkeypatch=monkeypatch)
    assert stopped == [] and asked == ["open Chrome"]


def test_quit_kills_what_will_not_stop(monkeypatch):
    """The server waits on the HUD's open connection when asked to stop, and was
    found still running after Quit three times."""
    import psutil

    calls = []

    class _Proc:
        def __init__(self, name):
            self.name = name

        def terminate(self):
            calls.append(("asked", self.name))

        def kill(self):
            calls.append(("killed", self.name))

    stubborn, polite = _Proc("server"), _Proc("helper")
    monkeypatch.setattr(
        psutil, "wait_procs", lambda procs, timeout: ([polite], [stubborn])
    )
    sd_app._end([polite, stubborn])
    assert calls == [("asked", "helper"), ("asked", "server"), ("killed", "server")]


def test_a_conversation_is_kept_for_half_an_hour_and_across_a_restart(monkeypatch):
    """Walking Solomon through a task, it forgot where the task began."""
    now = 10_000.0
    monkeypatch.setattr(sd_app.time, "time", lambda: now)
    entries = [
        {"ts": now - 4000, "role": "user", "text": "an old request"},
        {"ts": now - 600, "role": "user", "text": "make a filter"},
        {"ts": now - 599, "role": "solomon", "text": "Which label?"},
    ]
    monkeypatch.setattr(
        sd_app.httpx,
        "get",
        lambda *a, **k: SimpleNamespace(json=lambda: {"entries": entries}),
    )
    brain = sd_app.Brain(SimpleNamespace(gen=0, say=lambda _t: None))
    brain.recall()  # after a restart: the last half hour comes back
    assert brain.history == [
        {"role": "user", "content": "make a filter"},
        {"role": "assistant", "content": "Which label?"},
    ]

    sent = {}

    class _Stream:
        def __enter__(self):
            return SimpleNamespace(
                raise_for_status=lambda: None, iter_text=lambda: iter(["Done."])
            )

        def __exit__(self, *_a):
            return False

    def stream(_method, _url, json=None, **_k):
        sent["messages"] = json["messages"]
        return _Stream()

    monkeypatch.setattr(sd_app.httpx, "stream", stream)
    brain.ask("the one that starts with SKY")
    said = [m["content"] for m in sent["messages"][1:]]
    assert said == ["make a filter", "Which label?", "the one that starts with SKY"]

    now += sd_app.SESSION_S + 1  # a long silence: a new conversation
    brain.ask("what time is it")
    assert [m["content"] for m in sent["messages"][1:]] == ["what time is it"]
