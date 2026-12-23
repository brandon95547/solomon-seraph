"""Pilot's floating AI cursor on screen: a small click-through, always-on-top window
that follows desktop_control.CURSOR and draws it with cursor_render.

AppKit windows must live on a process's main thread, which here belongs to the
server, so pilot_cursor_mac runs the window in a small process of its own and
this thread sends it each frame's state. If it can't start, Pilot works without it.
ponytail: one window that moves with the dart; a target bigger than it is clipped.
"""

from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Any

from PIL import Image

from solomon import cursor_render as cr

logger = logging.getLogger(__name__)

BOX = (560, 240)  # the window, at 100 % scale
TIP = (70, 60)  # where the dart's tip sits inside it
LINGER_S = 2.5  # the "done" chip stays this long after a run
_thread: threading.Thread | None = None


def start() -> None:
    """Start the overlay thread once; it shows itself only while Pilot works."""
    global _thread
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_run, daemon=True, name="pilot-cursor")
        _thread.start()


def _visible() -> bool:
    from solomon.server import desktop_control as dc
    from solomon.server import pilot_mode

    c = dc.CURSOR
    return (
        pilot_mode.STATE["on"]
        and not c["hidden"]
        and (pilot_mode._RUN.locked() or time.time() < c["linger"])
    )


def frame(
    c: dict[str, Any], trail: collections.deque[tuple[float, float]], k: float
) -> tuple[Image.Image, tuple[float, float], bool]:
    """One overlay picture for cursor state *c* at scale *k* (pixels per unit of
    the cursor's coordinates): the picture, where its top-left goes on screen,
    and whether it is moving (draw faster). *trail* is kept between frames."""
    bw, bh = round(BOX[0] * k), round(BOX[1] * k)
    tx, ty = TIP[0] * k, TIP[1] * k
    now = time.time()
    x, y = c["x"], c["y"]
    if not trail or trail[-1] != (x, y):
        trail.append((x, y))
    elif len(trail) > 1:
        trail.popleft()  # still: the trail shrinks away
    ripple = (now - c["click_t"]) / 0.45
    ripple = ripple if 0 <= ripple <= 1 else -1.0
    state = c["state"]
    if state == "click" and ripple < 0:
        state = "idle"
    target = c["target"]
    lock = min(1.0, (now - c["target_t"]) / 0.25) if target else 0.0

    ox, oy = x - tx, y - ty  # the window's top-left on screen
    img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    cr.draw_overlay(
        img,
        k,
        tip=(tx, ty),
        state=state,
        t=now,
        trail=[(px - ox, py - oy) for px, py in list(trail)[:-1]],
        target=target
        and tuple(v - o for v, o in zip(target, (ox, oy, ox, oy), strict=True)),
        lock=lock,
        ripple=ripple,
        label=c["label"],
        verb=c["verb"],
        step=c["step"],
        typed=c["typed"],
    )
    moving = state in ("flying", "click", "thinking") or len(trail) > 1
    return img, (ox, oy), moving


def _run() -> None:
    try:
        from solomon import pilot_cursor_mac

        pilot_cursor_mac.feed(_visible)
    except Exception:  # never take the server down for a drawing problem
        logger.warning("Pilot cursor stopped", exc_info=True)
