"""The words a Mac window shows, read from a picture of it with Apple's Vision.

Some apps draw their own controls and give the Accessibility tree next to
nothing (games, canvases, Java and cross-platform toolkits, a Preview image).
For those, the window is pictured on its own (even when covered) and Vision's
text recognizer (VNRecognizeTextRequest) reads its lines on this Mac: nothing is
sent anywhere. Each line becomes an item to click at its centre; a phrase inside a
line is placed by Vision's own box for those characters.

Needs Screen Recording; without it there are no words, and desktop_control says
where to grant it.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import Quartz

from solomon.server.desktop_shared import _El

log = logging.getLogger(__name__)

_MAX_LINES = 200
_ROW = 12  # points: lines this close in height read as one row
_MIN_CONFIDENCE = 0.3
# One tool call reads a window more than once (listed, then the click's check):
# the same picture's words are reused this long.
_FRESH_S = 0.4
_CACHE: dict[Any, tuple[float, list[tuple[str, tuple, Any]]]] = {}


def _window_number(win: Any) -> int | None:
    """The window server's number for *win*: its app's on-screen window with the
    same frame (Accessibility doesn't say which one it is)."""
    r = win.BoundingRectangle
    want = (r.left, r.top, r.right - r.left, r.bottom - r.top)
    infos = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    )
    for info in infos or []:
        if info.get("kCGWindowOwnerPID") != win.pid or info.get("kCGWindowLayer", 0):
            continue
        b = info.get("kCGWindowBounds") or {}
        got = (b.get("X"), b.get("Y"), b.get("Width"), b.get("Height"))
        if all(g is not None and abs(g - w) <= 2 for g, w in zip(got, want)):
            return int(info["kCGWindowNumber"])
    return None


def _picture(win: Any) -> Any:
    """A picture of just this window, as the window server draws it (another
    window over it doesn't get in); None when it isn't on screen."""
    number = _window_number(win)
    if number is None:
        return None
    return Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        number,
        Quartz.kCGWindowImageBoundsIgnoreFraming,
    )


def _recognize(picture: Any) -> list[tuple[str, tuple, Any]]:
    """Vision's lines of text: (text, normalized box with its origin bottom-left,
    the candidate that can place a part of it)."""
    import Vision  # only when a window is read this way: it takes a while to load

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelFast)
    request.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(picture, {})
    ok, err = handler.performRequests_error_([request], None)
    if not ok:
        log.warning("Vision couldn't read the window's text: %s", err)
        return []
    out = []
    for obs in request.results() or []:
        best = obs.topCandidates_(1)
        if not best or best[0].confidence() < _MIN_CONFIDENCE:
            continue
        text = str(best[0].string()).strip()
        if any(ch.isalnum() for ch in text):
            b = obs.boundingBox()
            box = (b.origin.x, b.origin.y, b.size.width, b.size.height)
            out.append((text, box, best[0]))
    return out[:_MAX_LINES]


def _lines(win: Any) -> list[tuple[str, tuple, Any]]:
    if not Quartz.CGPreflightScreenCaptureAccess():
        return []  # desktop_control says where to grant it
    now = time.monotonic()
    hit = _CACHE.get(win.NativeWindowHandle)
    if hit and now - hit[0] < _FRESH_S:
        return hit[1]
    picture = _picture(win)
    lines = _recognize(picture) if picture is not None else []
    if len(_CACHE) > 32:
        _CACHE.clear()
    _CACHE[win.NativeWindowHandle] = (now, lines)
    return lines


def _on_screen(win: Any, box: tuple) -> tuple[int, int, int, int]:
    """A normalized box (origin bottom-left) as the centre and size in points."""
    r = win.BoundingRectangle
    width, height = r.right - r.left, r.bottom - r.top
    x, y, w, h = box
    left, top = r.left + x * width, r.top + (1 - y - h) * height
    return (
        round(left + w * width / 2),
        round(top + h * height / 2),
        round(w * width),
        round(h * height),
    )


def words(win: Any) -> list[_El]:
    """The window's lines of text as items ("Text"), top to bottom."""
    out = []
    for text, box, _ in _lines(win):
        x, y, w, h = _on_screen(win, box)
        out.append(_El(text[:120], "Text", x, y, False, w, h))
    return sorted(out, key=lambda e: (e.y // _ROW, e.x))  # rows, left to right


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


_EDGES = " .…:;,!?"  # what a reader and a writer disagree on at a phrase's ends


def _core(s: str) -> str:
    """A phrase as it is compared: "Choose label..." is read off the screen as
    "Choose label…" or "Choose label.", and a click by those words then missed."""
    return _norm(s.replace("…", "...")).strip(_EDGES)


def spot(win: Any, phrase: str, inside: bool = False) -> tuple[int, int] | None:
    """Where *phrase* is written in the window: its centre. See spot_box."""
    found = spot_box(win, phrase, inside)
    return found[:2] if found else None


def spot_box(
    win: Any, phrase: str, inside: bool = False
) -> tuple[int, int, int, int] | None:
    """Where *phrase* is written in the window, as (centre x, centre y, width,
    height): a whole line saying it, or with *inside* the phrase as whole words
    within a line (Vision places just those characters). Dots and punctuation at
    its ends don't count. None if it isn't there."""
    want = _core(phrase)
    if len(want) < 2:
        return None
    lines = _lines(win)
    for text, box, _ in lines:
        if _core(text) == want:
            return _on_screen(win, box)
    if not inside:
        return None
    pattern = re.compile(
        r"(?<!\w)" + r"\s+".join(map(re.escape, want.split(" "))) + r"(?!\w)", re.I
    )
    for text, box, candidate in lines:
        m = pattern.search(text)
        if m is None:
            continue
        part, _err = candidate.boundingBoxForRange_error_(
            (m.start(), m.end() - m.start()), None
        )
        if part is not None:
            b = part.boundingBox()
            box = (b.origin.x, b.origin.y, b.size.width, b.size.height)
        return _on_screen(win, box)
    return None
