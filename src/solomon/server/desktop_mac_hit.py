"""Before the pointer clicks: is the control meant really what is at that spot?

A click by the pointer lands on whatever is there: another app's window that came
forward, a banner laid over the page. Two looks, both without a picture: the
window server's list says whose window is on top at the point, and the app itself
says which of its elements is there.
"""

from __future__ import annotations

import os
from typing import Any, NamedTuple

import ApplicationServices as AX
import psutil
import Quartz
from CoreFoundation import CFEqual

from solomon.server.desktop_mac_ax import _app_el, _attr, _attrs, _rect, element_of

# Window levels that take a click meant for an app's window: normal (0), floating
# (3) and modal panels (8). Above them sit the Dock, the menu bar and overlays
# that mostly let clicks through; ponytail: a notification banner isn't seen.
_MAX_LAYER = 8
# How far the element at the point may sit inside the one meant, and how far up
# from the one meant its own container may be the one that answers.
_INSIDE, _CONTAINER = 25, 3
# What takes a click for itself: one of these at the point, and not the control
# meant, is a different target. Plain text or a group over a field (a floating
# label) passes the click on.
_TAKES_CLICKS = {
    "AXButton",
    "AXLink",
    "AXCheckBox",
    "AXRadioButton",
    "AXMenuItem",
    "AXMenuButton",
    "AXPopUpButton",
    "AXTextField",
    "AXTextArea",
    "AXComboBox",
}


def _own_pids() -> set[int]:
    """Solomon's own processes (the server, the desktop app above it, its
    watchdog): their overlays, Pilot's cursor, let clicks through."""
    pids = {os.getpid()}
    try:
        pids.update(p.pid for p in psutil.Process().parents()[:2])
    except psutil.Error:
        pass
    return pids


def _owner_at(x: int, y: int) -> tuple[int | None, str]:
    """(pid, app name) of the window on top at the point, front to back."""
    opts = (
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements
    )
    ours = _own_pids()
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        b = w.get("kCGWindowBounds")
        if not b or w.get("kCGWindowLayer", 0) > _MAX_LAYER:
            continue
        if w.get("kCGWindowLayer", 0) < 0 or w.get("kCGWindowAlpha", 1) == 0:
            continue
        inside = (
            b["X"] <= x < b["X"] + b["Width"] and b["Y"] <= y < b["Y"] + b["Height"]
        )
        if inside and w.get("kCGWindowOwnerPID") not in ours:
            return w.get("kCGWindowOwnerPID"), str(w.get("kCGWindowOwnerName") or "")
    return None, ""


def _at(pid: int, x: int, y: int) -> Any:
    """The app's own element at the point, or None when it won't say."""
    err, el = AX.AXUIElementCopyElementAtPosition(_app_el(pid), x, y, None)
    return el if err == 0 else None


def _up(el: Any, most: int) -> list[Any]:
    """*el* and up to *most* of its containers, nearest first."""
    out = [el]
    while len(out) <= most:
        el = _attr(el, "AXParent")
        if el is None:
            break
        out.append(el)
    return out


def _label(el: Any) -> str:
    a = _attrs(el, ["AXTitle", "AXDescription", "AXRoleDescription"])
    name = a["AXTitle"] or a["AXDescription"]
    kind = str(a["AXRoleDescription"] or "something")
    return f"“{str(name)[:40]}” ({kind})" if name else f"another {kind}"


def under(win: Any, x: int, y: int) -> str:
    """What the app has at the point, as 'role name': compared before and after a
    wait, and judged for risk (a point found by sight has no control of its own)."""
    el = _at(win.pid, x, y)
    if el is None:
        return ""
    a = _attrs(el, ["AXRole", "AXTitle", "AXDescription"])
    return f"{a['AXRole'] or ''} {a['AXTitle'] or a['AXDescription'] or ''}".strip()


def _cover(win: Any, el: Any) -> tuple[Any, tuple[int, int, int, int]] | None:
    """What lies over a listed control in its own window, with its box: the app
    says what is at the control's centre, and that thing, taken up to just under
    the container the two share, covers the control when both are in one web page
    and it is the larger of the two. A panel is; a label floating in a field is
    not."""
    meant = element_of(el)
    if meant is None:
        return None
    hit = _at(win.pid, el.x, el.y)
    if hit is None:
        return None
    above = _up(hit, _INSIDE)
    if any(CFEqual(e, meant) for e in above):
        return None  # the control itself, or something inside it
    mine = _up(meant, _INSIDE)
    if any(CFEqual(hit, m) for m in mine):
        return None  # its own container answers for it
    over = next(
        (a for a, up in zip(above, above[1:]) if any(CFEqual(up, m) for m in mine)),
        None,
    )
    if over is None:
        return None  # nothing shared: not this window's page
    inside_page = above[above.index(over) + 1 :]
    if not any(_attr(e, "AXRole") == "AXWebArea" for e in inside_page):
        # Only within a web page: the browser's own views beside the page answer
        # for its bottom edge, and one of those is no panel.
        return None
    a = _attrs(over, ["AXPosition", "AXSize"])
    box = _rect(a["AXPosition"], a["AXSize"])
    if box is None or not (box[0] <= el.x < box[2] and box[1] <= el.y < box[3]):
        return None  # the app answered for another spot (off the screen)
    if (box[2] - box[0]) * (box[3] - box[1]) <= max(el.w, 1) * max(el.h, 1):
        return None
    return over, box


_PANEL_SEEN = 2  # controls a thing must be found over before it counts as a panel


class Layers(NamedTuple):
    """How the listed controls (by position in the list) lie in their window."""

    under: set[int]  # under an open panel or list: not to be numbered
    panel: list[int]  # the open panel's own controls, in page order: numbered first
    astray: set[int]  # of those, the ones whose reported spot is outside the panel


def layers(win: Any, els: list[Any]) -> Layers:
    """Which of the listed controls lie under another part of their own window (a
    panel or a list opened over the page), and which are that panel's own.

    The first 120 in page order used to be numbered: the panel's own fields came
    after them, and the numbers drawn over the panel belonged to what was behind
    it (Gmail's search panel, 2026-12-22). With what is under it left out, the
    panel's controls were still last and cut off (its "Choose label" list, the
    same night): so they are told apart, to go first.

    A browser answers "what is at this point" by its best guess and now and then
    names the control underneath, so a panel found over two controls hides every
    control under its box that is not inside it. A control of the panel's whose
    own spot is reported outside it (Gmail's check boxes) is astray: it is pressed
    through the app, and its number is drawn by its written name."""
    under: set[int] = set()
    found: list[tuple[Any, tuple[int, int, int, int], int]] = []
    for i, el in enumerate(els):
        cover = _cover(win, el)
        if cover is None:
            continue
        under.add(i)
        over, box = cover
        for k, (panel, _box, seen) in enumerate(found):
            if CFEqual(panel, over):
                found[k] = (panel, box, seen + 1)
                break
        else:
            found.append((over, box, 1))
    panels = [(p, b) for p, b, seen in found if seen >= _PANEL_SEEN]
    inside: list[int] = []
    astray: set[int] = set()
    if not panels:
        return Layers(under, inside, astray)
    for i, el in enumerate(els):
        if i in under:
            continue
        meant = element_of(el)
        mine = _up(meant, _INSIDE) if meant is not None else []
        boxes = [b for p, b in panels if any(CFEqual(p, m) for m in mine)]
        within = [b for _p, b in panels if b[0] <= el.x < b[2] and b[1] <= el.y < b[3]]
        if boxes:
            inside.append(i)
            if not any(b in within for b in boxes):
                astray.add(i)
        elif within and mine:
            under.add(i)
    return Layers(under, inside, astray)


def covered(win: Any, x: int, y: int, el: Any = None) -> str:
    """Why a pointer click at (x, y) would not land on *el* in *win*; "" when it
    would, or when nothing says otherwise."""
    pid, owner = _owner_at(x, y)
    if pid is not None and pid != win.pid:
        return f"a window of {owner or 'another app'} is on top of it"
    meant = element_of(el)
    hit = _at(win.pid, x, y)
    if meant is None or hit is None:
        return ""
    above = _up(hit, _INSIDE)
    if any(CFEqual(e, meant) for e in above):
        return ""  # the control itself, or something inside it
    if any(CFEqual(e, hit) for e in _up(meant, _CONTAINER)):
        return ""  # its own container answers for it
    shared = _up(meant, _INSIDE)  # a combo box holding both is not "on top"
    taker = next(
        (
            e
            for e in above[:4]
            if _attr(e, "AXRole") in _TAKES_CLICKS
            and not any(CFEqual(e, s) for s in shared)
        ),
        None,
    )
    return f"{_label(taker)} is on top of it" if taker is not None else ""
