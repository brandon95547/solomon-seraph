"""What desktop_control and its backend (desktop_mac) share.

desktop_control holds the platform-neutral rules (the tools, what needs a yes,
numbering, the cache); the backend reads the Mac's accessibility tree and sends its
real input. Both meet here, so neither imports the other.
"""

from __future__ import annotations

import importlib
import re
from collections import Counter
from difflib import SequenceMatcher
from types import ModuleType
from typing import NamedTuple


class _El(NamedTuple):
    name: str
    type: str
    x: int  # screen point to click (centre of the control)
    y: int
    password: bool
    w: int = 0  # size, for the numbered tag drawn in its corner
    h: int = 0
    # The named containers it sits in ("Page/Spam banner"): with its role and name,
    # what finds it again in a later read of a changed window. Empty on Windows.
    path: str = ""
    # What it is set to, where that is its point: a check box "on"/"off", the
    # "selected" tab. A click that only flips it changed something.
    state: str = ""


# Enumerating windows through the accessibility API is slow (UI Automation took
# ~4 s per call); the plain window list is milliseconds. Matches remembered per app
# name. pc_control drops an entry to look again.
HWNDS: dict[str, int] = {}


def add_item(into: list[_El], el: _El, heading: bool, nested: bool = False) -> None:
    """Keep *el* in the list being read, page order. A list item or heading is
    followed by its own link of the same name: keep the link, not both. *nested*
    (the Mac's read): only a link inside it, so two neighbouring controls of one
    name (a toolbar's Reply and a message's) both stay, to be told apart."""
    prev = into[-1] if into else None
    same = prev is not None and el.name and prev.name == el.name
    if same and nested:
        same = abs(el.x - prev.x) * 2 <= prev.w and abs(el.y - prev.y) * 2 <= prev.h
    if not same:
        into.append(el)
    elif not heading:
        into[-1] = el


# -- naming a control ----------------------------------------------------------------

# Kinds listed for what they tell the model, never as something to click.
NOT_TARGETS = {"Dialog"}
_WORD = re.compile(r"\w+")
CLOSE_COVER = 0.6  # a near name must hold most of the other's letters
# What a near name may carry beyond the name: a shortcut hint, "button".
_HINT = re.compile(r"\s*\([^)]*\)$|\s+(?:button|link|tab|menu item|item)$")
_NEAR_RATIO = 0.8  # a name offered back for a mistyped one: "Compose" for "Compse"
# A long name is listed cut, ending in "…": a name given that way means the one
# control that starts with it.
NAME_SHOWN = 80
_CUT = ("\u2026", "...")


def as_listed(name: str) -> str:
    """A control's name as listed: whole, or cut at NAME_SHOWN with a "…"."""
    return name if len(name) <= NAME_SHOWN else name[:NAME_SHOWN].rstrip() + "\u2026"


def norm(name: str) -> str:
    """A name as compared: case, runs of spaces and a trailing "…" or ":" ignored."""
    name = name.replace("\u2026", "").replace("...", "")
    return " ".join(name.casefold().split()).strip(" :")


def _within(short: list[str], long: list[str]) -> bool:
    """*short*'s words, in order and whole, somewhere in *long*: "mute" is in
    "Mute (m)" but not in "Unmute" or "Muted". Never a look-alike word: one letter
    apart, "Subscribed" undoes "Subscribe" and "Replay" is not "Reply"."""
    n = len(short)
    return n > 0 and any(short == long[i : i + n] for i in range(len(long) - n + 1))


def close(want: str, name: str, cover: float = CLOSE_COVER) -> bool:
    """Does *name* (already normed) clearly mean *want*: one holds the other's whole
    words and most of its letters ("Delete all spam messages" for "Delete all spam
    messages now"), a shortcut hint or "button" aside ("Mute" for "Mute (m)")?
    "Reply" is not "Reply all": the extra word is a different action."""
    want, name = _HINT.sub("", want), _HINT.sub("", name)
    if want == name:
        return bool(want)
    short, long = sorted((want, name), key=len)
    if not short or len(short) < cover * len(long):
        return False
    return _within(_WORD.findall(short), _WORD.findall(long))


def pick(els: list[_El], want: str, kind: str = "") -> tuple[_El | None, list[_El]]:
    """The one control *want* names: (it, []) or (None, the candidates).

    An exact name (case and spaces aside) wins; *kind* ("Button", as the model saw
    it listed) settles namesakes of different kinds. Only when no name is exact may
    a close one stand in, and only when no other name holds the same words. Else
    the candidates, so a click never lands on a namesake or a neighbour."""
    w = norm(want)
    pool = [e for e in els if e.name and e.type not in NOT_TARGETS]
    if not w:
        return None, []

    def by_kind(found: list[_El]) -> list[_El]:
        same = [e for e in found if kind and e.type.lower() == kind.lower()]
        return same or found

    exact = by_kind([e for e in pool if norm(e.name) == w])
    if exact:
        return (exact[0], []) if len(exact) == 1 else (None, exact)
    if want.rstrip().endswith(_CUT):  # named as listed, cut: the one that starts so
        cut = by_kind([e for e in pool if norm(e.name).startswith(w)])
        if cut:
            return (cut[0], []) if len(cut) == 1 else (None, cut)
    # A close one stands in only with no rival: "Delete spam" is neither "Delete
    # spam now" nor "Delete spam forever" while both are there.
    near = by_kind([e for e in pool if close(w, norm(e.name), cover=0)])
    clear = [e for e in near if close(w, norm(e.name))]
    if len(near) == 1 and clear:
        return near[0], []
    return None, near if clear else []


def suggestions(els: list[_El], want: str, limit: int = 4) -> list[_El]:
    """Controls that share a word with *want* or look like it ("Compose" for
    "Compse"), for a "couldn't find" answer: offered, never clicked."""
    w = norm(want)
    words = set(_WORD.findall(w))
    return [
        e
        for e in els
        if e.name
        and e.type not in NOT_TARGETS
        and (
            words & set(_WORD.findall(norm(e.name)))
            or SequenceMatcher(None, w, norm(e.name)).ratio() >= _NEAR_RATIO
        )
    ][:limit]


def describe(e: _El) -> str:
    """'Reply (Button) in Toolbar': how a candidate is named back to the model."""
    where = e.path.rsplit("/", 1)[-1] if e.path else ""
    return f"{quote(e.name)} ({e.type or 'item'})" + (f" in {where}" if where else "")


def quote(text: str, most: int = 40) -> str:
    text = " ".join(str(text).split())
    return f"“{text[:most]}{'…' if len(text) > most else ''}”"


# -- what an action changed ----------------------------------------------------------

NOTHING = "nothing on the page changed"  # solomon_brain's repeat guard reads this


class Seen(NamedTuple):
    """What an action can change in a window, read before and after it."""

    title: str | None  # None: the window closed
    windows: tuple[str, ...]  # the app's windows' titles
    dialogs: tuple[str, ...]  # sheets, dialog windows and a page's dialogs
    focus: str  # 'Edit “To”'
    value: str | None  # what the focused text box holds (never a password's)
    items: tuple[tuple[str, str], ...]  # (kind, name) of every control listed
    texts: tuple[str, ...]  # the short text it shows (a Calculator's display)
    # (kind, name, state) of each control that has a state (see _El.state)
    states: tuple[tuple[str, str, str], ...] = ()


def _added(old: tuple, new: tuple) -> list:
    return list((Counter(new) - Counter(old)).elements())


FIELD_CHANGED = "the field's text changed"


def changes(a: Seen, b: Seen) -> list[str]:  # noqa: PLR0912
    """What became different from *a* to *b*, most telling first, in short
    phrases: 'a dialog “New Message” opened', 'focus is now on Edit “To”'."""
    if b.title is None:
        return ["the window closed"] if a.title is not None else []
    out = []
    if b.title != a.title:
        out.append(f"the window is now {quote(b.title)}")
    opened = _added(a.dialogs, b.dialogs)
    out += [f"a dialog {quote(x)} opened" for x in opened]
    out += [f"the dialog {quote(x)} closed" for x in _added(b.dialogs, a.dialogs)]
    out += [
        f"a new window {quote(w)} opened"
        for w in _added(a.windows, b.windows)
        if w not in opened
    ]
    out += [f"the window {quote(w)} closed" for w in _added(b.windows, a.windows)]
    if b.focus != a.focus and b.focus:
        out.append(f"focus is now on {b.focus}")
    if b.value is not None and b.value != a.value and b.focus == a.focus:
        out.append(FIELD_CHANGED)  # never its text: that is the user's document
    new = [i for i in _added(a.items, b.items) if i[0] not in NOT_TARGETS]
    gone = [i for i in _added(b.items, a.items) if i[0] not in NOT_TARGETS]
    for label, found in (("new", new), ("gone", gone)):
        if found:
            names = ", ".join(f"{k} {quote(n, 30)}" for k, n in found[:3])
            more = f" and {len(found) - 3} more" if len(found) > 3 else ""
            out.append(f"{label}: {names}{more}")
    known = set(a.items)  # a control that was there and is now set differently
    for kind, name, state in _added(a.states, b.states)[:3]:
        if (kind, name) in known:
            out.append(f"{kind} {quote(name, 30)} is now {state}")
    shown = [t for t in b.texts if t not in a.texts]
    if shown:
        out.append("it now shows " + ", ".join(quote(t) for t in shown[:2]))
    elif b.texts != a.texts and not out:
        out.append("the text shown changed")
    return out


def opened_something(summary: str) -> bool:
    """Did an action's change summary open a window or a dialog?"""
    return " opened" in summary


def menu_path(name: str) -> bool:
    """'File > Export…' names a menu item by its path; 'Next >' doesn't."""
    parts = name.split(">")
    return len(parts) > 1 and all(p.strip() for p in parts)


def rank_window(want: str, alias: str, exe: str, title: str) -> int:
    """How well a window matches the app asked for.

    UWP apps (Calculator, Settings) live in an ApplicationFrameHost window titled
    with the app's name, so the title match covers them. The app itself beats a
    window that only mentions it in its title (a browser tab "calculator - Search"
    is not Calculator), and its main window beats its helpers (Calculator's process
    also owns a "PopupHost" window). The one in front breaks ties. 4: the process
    and the title, 3: the exact title, 2: the process only, 1: only the title
    mentions it."""
    exe_hit = exe == alias or bool(alias and alias in exe)
    if exe_hit and want in title:
        return 4
    if title == want:
        return 3
    if exe_hit:
        return 2
    return 1 if want in title else 0


# What a tool answers when a permission was turned on after Solomon started: the
# brain then has the desktop app start everything again (see desktop_mac).
RESTART_NEEDED = (
    "The permission is on now, and I only see it once I have started again: "
    "restarting, ask me again in half a minute."
)


def backend() -> ModuleType:
    """The backend module. Importing it fails where it can't work (no PyObjC):
    callers treat that as "desktop control isn't available here"."""
    return importlib.import_module("solomon.server.desktop_mac")
