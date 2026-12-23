"""Pilot's floating cursor: one frame picture for both OSes, and on a Mac the
window process told what to draw, one line per frame."""

from __future__ import annotations

import collections
import io
import json
import time
from types import SimpleNamespace

from solomon import pilot_cursor, pilot_cursor_mac
from tests.desktop_fakes import fake_desktop_control


def _cursor(**kw):
    c = {
        "x": 500.0,
        "y": 300.0,
        "state": "flying",
        "verb": "click",
        "label": "Save",
        "step": 2,
        "typed": "",
        "target": (480.0, 290.0, 560.0, 320.0),
        "target_t": time.time(),
        "click_t": 0.0,
        "hidden": False,
        "linger": 0.0,
    }
    return {**c, **kw}


def test_a_frame_is_drawn_at_scale_with_its_tip_on_the_cursor():
    trail = collections.deque(maxlen=14)
    for k in (1.0, 2.0):  # a 100 % screen, a Retina one
        img, (ox, oy), moving = pilot_cursor.frame(_cursor(), trail, k)
        assert img.size == (
            round(pilot_cursor.BOX[0] * k),
            round(pilot_cursor.BOX[1] * k),
        )
        assert (500 - ox, 300 - oy) == (
            pilot_cursor.TIP[0] * k,
            pilot_cursor.TIP[1] * k,
        )
        assert moving and img.getbbox() is not None  # something was drawn


def test_a_still_cursor_stops_moving_and_its_trail_shrinks():
    trail = collections.deque([(1.0, 1.0), (500.0, 300.0)], maxlen=14)
    _img, _at, moving = pilot_cursor.frame(_cursor(state="idle"), trail, 1.0)
    assert len(trail) == 1 and not moving


class _Proc:
    """The window process: what it was sent, and it ends after a few frames."""

    def __init__(self, frames: int) -> None:
        self.stdin, self.frames = io.StringIO(), frames

    def poll(self):
        self.frames -= 1
        return None if self.frames >= 0 else 0


def test_the_mac_window_process_is_sent_each_frame_then_told_to_hide(monkeypatch):
    proc = _Proc(frames=4)
    monkeypatch.setattr(pilot_cursor_mac.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(pilot_cursor_mac.time, "sleep", lambda s: None)
    fake_desktop_control(monkeypatch, SimpleNamespace(CURSOR=_cursor()))
    shown = iter([True, True, False, False])
    pilot_cursor_mac.feed(lambda: next(shown, False))
    lines = [json.loads(line) for line in proc.stdin.getvalue().splitlines()]
    assert [line["show"] for line in lines] == [True, True, False]  # hidden once
    assert lines[0]["label"] == "Save" and lines[0]["target"] == [
        480.0,
        290.0,
        560.0,
        320.0,
    ]
