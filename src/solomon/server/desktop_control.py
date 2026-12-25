"""Solomon desktop control: real mouse clicks and key presses in any desktop app.

Solomon finds *where* to click with the OS's accessibility tree (the one screen
readers use: every button's name and on-screen rectangle), then moves the real
mouse there and clicks, like a person would. That also works on the browser's
own prompts and native apps.

This module holds the platform-neutral rules: the tools, what needs a yes, the
numbered lists, the cache. Reading windows and sending input is the backend's
job: desktop_mac (Accessibility + Quartz).
Importing this fails where no backend can work, which callers treat as
"desktop control isn't available here".

Safety (OWASP LLM06): clicking anything that sounds destructive or outbound
(delete, send, buy, install, ...) and risky key combos (Alt+F4, Cmd+Q,
Shift+Delete, ...) are only *prepared* ({"confirm": ...}) and run after the
user's "yes". Password fields (flagged by the OS itself) are never typed into.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path
from typing import Any

from solomon.server import browser_page
from solomon.server.desktop_shared import (
    FIELD_CHANGED,
    NOTHING,
    Seen,
    _El,
    as_listed,
    backend,
    changes,
    describe,
    menu_path,
    norm,
    opened_something,
    pick,
    quote,
    suggestions,
)
from solomon.server.desktop_shared import HWNDS as _HWNDS  # noqa: F401 - pc_control
from solomon.server.risk import OUTBOUND as _OUTBOUND
from solomon.server.risk import risky_name

_os = backend()

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "desktop_elements",
            "description": "List the buttons, links, menus, fields and section headings visible in a desktop app window "
            "(any app, incl. the browser's own prompts), numbered in page order. Use before desktop_click. The numbers are only ids: "
            "'the first result/video' is the first one under the matching heading, not #1.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "App name, e.g. Finder, System Settings, TextEdit; 'browser' = the user's browser; empty = the active window",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_click",
            "description": "Really click (with the mouse) an item in a desktop app window: its number "
            "from desktop_elements (id, preferred: exact) or its exact visible name. The answer says "
            "what the click changed (a dialog opened, focus moved, nothing).",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "description": "Its kind as listed (Button, Hyperlink…), when two share a name",
                    },
                    "snapshot": {
                        "type": "integer",
                        "description": "The snapshot number of the desktop_elements list it was named from",
                    },
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_point",
            "description": "Click something you can see in the window's picture that has no number in "
            "desktop_elements (a drop-down, an option in an open list, an icon). If words are written "
            "on it, give exactly those words in double quotes and nothing else, e.g. '\"Choose "
            "label...\"': it is found by those words and clicked exactly. Never quote the words of "
            "something beside it. With no words on it, describe it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "The words written on it, in double quotes; or, with no words, "
                        "what it looks like and where, e.g. 'the heart icon under the video'",
                    },
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_type",
            "description": "Type text with the real keyboard into a field (its number from desktop_elements "
            "as id, or its name) or the focused field of a desktop app. On a page with more "
            "than one field always give id or field: the cursor may be in another one. A line break is a new "
            "line in a multi-line field, never Enter: to submit, press enter with desktop_keys.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "id": {"type": "integer"},
                    "field": {"type": "string"},
                    "snapshot": {"type": "integer"},
                    "app": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_keys",
            "description": "Press a real key or shortcut in a desktop app, e.g. 'f12', 'ctrl+s', 'ctrl+shift+i', 'enter', 'alt+tab'.",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "string"}, "app": {"type": "string"}},
                "required": ["keys"],
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}
for _tool in TOOLS:  # what this OS's backend adds (a Mac's menu bar)
    _tool["function"]["description"] += _os.TOOL_NOTES.get(
        _tool["function"]["name"], ""
    )


def _risky_name(name: str) -> bool:
    """A control whose name sounds destructive or outbound (risk.py holds the one
    list). A menu path is judged by its item: "File > Close" is a Close, and
    "Format > Bold" is not a Format."""
    return risky_name(name.rsplit(">", 1)[1].strip() if menu_path(name) else name)


_TEXT_BOXES = {"Edit", "Document", "ComboBox"}
# Written in canonical order (ctrl, shift, alt, win, cmd, then the key): see
# _risky_combo. The Mac's own (cmd = the Command key, alt = Option) sit beside
# Windows' ones: a combo is checked as the model wrote it and as it is pressed.
_RISKY_KEYS = {
    "alt+f4",
    "ctrl+w",
    "ctrl+shift+w",
    "shift+delete",
    "ctrl+shift+delete",
    "ctrl+alt+delete",
    "win+l",
    "cmd+q",  # quit the app
    "shift+cmd+q",  # log out
    "shift+alt+cmd+q",  # log out at once
    "cmd+w",  # close the window or tab
    "shift+cmd+w",
    "alt+cmd+w",  # close every window
    "cmd+delete",  # Finder: move to Trash
    "cmd+backspace",
    "alt+cmd+delete",  # Finder: delete at once
    "alt+cmd+backspace",
    "shift+cmd+delete",  # Finder: empty the Trash
    "shift+cmd+backspace",
    "shift+alt+cmd+delete",
    "shift+alt+cmd+backspace",
    "alt+cmd+esc",  # Force Quit
    "ctrl+cmd+q",  # lock the screen
    "shift+cmd+d",  # Mail: send
}
# Erase a letter in a text box; delete the selected mail, file or row anywhere else.
_ERASE_KEYS = {"delete", "backspace"}
# Enter in a message or post box sends it (Ctrl+Enter on X, Enter in chats and comment
# boxes), so the "say yes before Send/Post" rule must cover the keys too, not only
# clicks on a button named Send. Enter elsewhere (Calculator, a search box) stays free.
_SUBMIT_KEYS = {
    "enter",
    "return",
    "ctrl+enter",
    "ctrl+return",
    "cmd+enter",
    "cmd+return",
}
_SEARCH_BOX = re.compile(r"search|address|find|filter|url|go to", re.I)


# Spellings press() treats as the same key, so the approval check sees them too.
_KEY_ALIASES = {
    "control": "ctrl",
    "del": "delete",
    "command": "cmd",
    "option": "alt",
    "opt": "alt",
    "escape": "esc",
}
_MODIFIERS = ("ctrl", "shift", "alt", "win", "cmd")


def _canonical(combo: str) -> str:
    """'f4+alt', 'control+w' -> 'alt+f4', 'ctrl+w': aliases, modifier order, no
    empty parts."""
    keys = [
        _KEY_ALIASES.get(k.strip(), k.strip()) for k in combo.split("+") if k.strip()
    ]
    mods = sorted((k for k in keys if k in _MODIFIERS), key=_MODIFIERS.index)
    rest = [k for k in keys if k not in _MODIFIERS]
    return "+".join(mods + rest)


def _risky_combo(combo: str) -> bool:
    """Is this a key combo that needs the user's yes? The combo is normalized
    first (aliases like 'control'/'del', modifier order, empty parts), because
    press() accepts 'f4+alt', 'control+w' or 'shift+del' just like the canonical
    spelling, and an exact string match let those skip the confirmation. It is
    checked as written and as this OS presses it (ctrl+q is cmd+q on a Mac)."""
    return any(_canonical(c) in _RISKY_KEYS for c in (combo, _os.native_combo(combo)))


# -- real input --------------------------------------------------------------------


def focus(hwnd: Any) -> bool:
    """Bring a window to the front; True once it is there. *hwnd* is the backend's
    window handle (a Windows HWND, a Mac window id): callers only pass it back."""
    return _os.focus(hwnd)


def HALT() -> bool:
    """Pilot sets this to its stop switch for a run: once true, no more real input."""
    return False


def press(combo: str) -> None:
    """Press e.g. 'f12', 'ctrl+shift+i' with real key events (on a Mac the model's
    ctrl+s is the Command shortcut cmd+s)."""
    keys = _os.parse_combo(_os.native_combo(combo))
    if HALT():
        return
    _os.send_keys(keys)


GLIDE = (
    False  # Pilot mode: the pointer flies to its target so the user sees where it acts
)


# Pilot's floating cursor (drawn by pilot_cursor): where it is and what it shows.
CURSOR: dict[str, Any] = {
    "x": 0.0,
    "y": 0.0,
    "state": "idle",
    "verb": "",
    "label": "",
    "step": 0,
    "typed": "",
    "target": None,
    "target_t": 0.0,
    "click_t": 0.0,
    "hidden": False,
    "linger": 0.0,
}


def aim(el: Any) -> None:
    """Pilot: lock the cursor's brackets onto a control before acting on it."""
    if GLIDE and el.w and el.h:
        CURSOR.update(
            target=(el.x - el.w / 2, el.y - el.h / 2, el.x + el.w / 2, el.y + el.h / 2),
            target_t=time.time(),
        )


def _glide(x: int, y: int) -> None:
    """Fly the pointer and Pilot's cursor to (x, y) on a short arc: 150-300 ms, long
    enough to follow, short enough not to hold up a run."""
    from solomon.cursor_render import flight

    p0 = _os.cursor_pos()
    ms = 150 + min(150, math.dist(p0, (x, y)) / 6)
    CURSOR["state"] = "flying"
    steps = 20
    for i in range(1, steps + 1):
        px, py = flight(p0, (x, y), i / steps)
        CURSOR.update(x=px, y=py)
        _os.move(int(px), int(py))
        time.sleep(ms / 1000 / steps)


class Covered(Exception):
    """The pointer was not clicked: something else is at that spot. Its text says
    what ("a window of Notes is on top of it")."""


def click_at(  # noqa: PLR0913
    x: int,
    y: int,
    *,
    double: bool = False,
    right: bool = False,
    el: _El | None = None,
    pointer: bool = True,
    win: Any = None,
) -> bool:
    """Move the real mouse to screen point (x, y) and click. *el*, a control read
    from the tree, is pressed through the OS's accessibility API where it offers
    that (a Mac's AXPress), the pointer only as the fallback; a double click is
    always the pointer's. With *pointer* False there is no fallback (a menu item has
    no spot to click): False when it wasn't done. With *win*, the window the click
    is meant for, the pointer only clicks once the spot is seen to be that
    window's and that control's: else Covered, and nothing is clicked."""
    if GLIDE:  # Pilot's cursor shows where it acts, however it is pressed
        _glide(int(x), int(y))
        if HALT():  # Esc while the pointer was flying there
            return True
        CURSOR.update(x=x, y=y, state="click", click_t=time.time())
    if el is not None and not double and _os.act(el, right=right):
        return True
    if not pointer:
        return False
    if win is not None and (why := _os.covered(win, int(x), int(y), el)):
        raise Covered(why)
    _os.move(int(x), int(y))
    time.sleep(0.05)
    _os.click(int(x), int(y), double=double, right=right)
    return True


def type_text(text: str, newline: str | None = "shift+enter") -> None:
    """Type any Unicode text with real key events (no clipboard involved). A line
    break is never Enter, which sends, submits or runs what is typed: *newline* is
    the key it becomes (Shift+Enter, a new line in a multi-line box), or None for a
    space (a one-line field has no lines)."""
    for ch in text:
        if HALT():
            return
        if GLIDE:  # Pilot's chip shows the text as it goes in
            CURSOR.update(state="typing", typed=CURSOR["typed"] + ch)
        if ch == "\n":
            if newline:
                press(newline)
            else:
                _os.type_char(" ")
            continue
        _os.type_char(ch)
        time.sleep(0.005)


def _put(field: _El | None, text: str) -> bool:
    """Put *text* into *field* (None: the focused one) as its value, where the OS
    offers that (a Mac's AXValue): no key events, so nothing else catches them, and
    a line break is never an Enter that sends. False: type it instead."""
    if HALT():
        return True  # stopped: type nothing
    if GLIDE and field is not None:
        _glide(field.x, field.y)
    if not _os.set_text(field, text):
        return False
    if GLIDE:  # Pilot's chip shows the text that went in
        CURSOR.update(state="typing", typed=CURSOR["typed"] + text)
    return True


# -- windows -----------------------------------------------------------------------


_APPS = _os.APPS
_BROWSERS = _os.BROWSERS
_front = _os.front
_ours = _os.ours
_find_hwnd = _os.find_window
_dialogs = _os.dialogs
_texts = _os.texts


def _is_browser(win: Any) -> bool:
    return getattr(win, "ClassName", "") in _os.BROWSER_CLASSES


def _is_terminal(win: Any) -> bool:
    """A window where Enter runs what is typed."""
    return str(getattr(win, "App", "") or "").lower() in _os.TERMINALS


def _bound_window(args: dict[str, Any]) -> Any:
    """The window an action was prepared for: that very window (its handle), so a
    yes said later never acts on whichever window is in front by then."""
    if args.get("hwnd") is not None:
        return _os.window_from_handle(args["hwnd"])
    return _window(args.get("app", ""))


# What the prompts and the user call the browser the user is using.
_THE_BROWSER = {"browser", "the browser", "my browser", "web browser"}


def _window(app: str) -> Any:
    """Top-level window for *app* (process or title match), or the active one."""
    want = (app or "").lower().strip().removesuffix(".exe").removesuffix(".app")
    if not want or want in {"active", "current", "this"}:
        return _os.window_from_handle(_front())
    if want in _THE_BROWSER:
        want = _os.users_browser()
    hwnd = _find_hwnd(want, _APPS.get(want, want))
    return _os.window_from_handle(hwnd) if hwnd else None


def _foreground_window() -> Any:
    """The window in front as the OS sees it (Solomon's own included)."""
    return _os.window_from_handle(_os.foreground())


def app_window(app: str) -> Any:
    """The app's own window if it is already open (never a browser tab that only
    mentions it), so "open Calculator" can reuse it instead of starting another."""
    want = app.lower().strip().removesuffix(".exe").removesuffix(".app")
    return _find_hwnd(want, _APPS.get(want, want), min_rank=2) if want else None


def switch_to_tab(site: str) -> bool:
    """Bring forward a browser tab already showing *site* ("github.com" -> a tab named
    "... GitHub"); False if none. ponytail: matches the tab title, not its URL."""
    name = site.lower().removeprefix("www.").split(".")[0]
    if len(name) < 3:
        return False
    for hwnd in _os.windows(_BROWSERS):
        win = _os.window_from_handle(hwnd)
        if win is None:
            continue
        for e in _snapshot(win, fresh=True):
            if e.type == "TabItem" and name in e.name.lower():
                focus(hwnd)
                click_at(e.x, e.y)
                return True
    return False


# -- the accessibility tree ----------------------------------------------------------


# A window's items, reused for 15 s.
# ponytail: positions can go stale if the window moves within those 15 s; a name
# that isn't found, or a numbered item that moved, triggers a fresh read.
_CACHE: dict[Any, tuple[float, list[_El]]] = {}
_TTL_S = 15


# A window naming fewer controls than this (an app that draws its own) also gets
# the words it shows, read on this computer (a Mac's Vision), as items to click.
_THIN = 5


def _thin(els: list[_El]) -> bool:
    return sum(1 for e in els if e.name and e.type not in ("Heading", "Dialog")) < _THIN


def _snapshot(win: Any, fresh: bool = False, unnamed: bool = False) -> list[_El]:
    """The window's items, page first; a thin window's words after them. *unnamed*
    also keeps clickable controls with no name (icon buttons) for the marks drawn on
    a screenshot; that read isn't cached."""
    hwnd, now = win.NativeWindowHandle, time.monotonic()
    hit = _CACHE.get(hwnd)
    if hit and not fresh and not unnamed and now - hit[0] < _TTL_S:
        return hit[1]
    els = _os.read(win, unnamed)
    if not unnamed:
        if _thin(els):
            els = els + _os.screen_words(win)
        _CACHE[hwnd] = (time.monotonic(), els)  # its age counts from when it ended
    return els


# A read this fresh is the window as it is: the look that checked what a click did
# is reused for the list that follows it, instead of walking the window again
# (about 0.3 s on a large page).
JUST_READ_S = 0.3


def _elements(win: Any, limit: int = 120) -> list[_El]:
    hit = _CACHE.get(win.NativeWindowHandle)
    just_read = bool(hit) and time.monotonic() - hit[0] < JUST_READ_S
    els = _snapshot(win, fresh=not just_read)
    # What lies under an open panel or list is left out, so the numbers go to what
    # can be clicked, and an open panel's own controls go first: they come last
    # in page order, and were cut off at the limit.
    lay = _os.layers(win, els)
    _ASTRAY[win.NativeWindowHandle] = {els[i] for i in lay.astray}
    first = set(lay.panel)
    rest = [i for i in range(len(els)) if i not in first and i not in lay.under]
    return [els[i] for i in [*lay.panel, *rest]][:limit]


# Per window, the listed controls whose reported spot is not where they are drawn
# (see layers): their number is drawn by their written name.
_ASTRAY: dict[Any, set[_El]] = {}


# What desktop_elements last showed the model per window: "#12" means this list.
_SHOWN: dict[Any, list[_El]] = {}
# Every list shown, by its snapshot number: a name is looked up in the list the model
# read it from, then found again in the window as it is now.
_SNAPS: dict[int, tuple[Any, list[_El]]] = {}
_MAX_SNAPS = 16


def _remember_snapshot(hwnd: Any, shown: list[_El]) -> int:
    n = max(_SNAPS, default=0) + 1
    _SNAPS[n] = (hwnd, shown)
    for old in [k for k in _SNAPS if k <= n - _MAX_SNAPS]:
        del _SNAPS[old]
    return n


def _numbered(win: Any, n: Any) -> tuple[_El | None, str]:
    """Item #n as last shown, re-read now: refused (stale) if it moved or went away."""
    shown = _SHOWN.get(win.NativeWindowHandle) or []
    if not isinstance(n, int) or not 1 <= n <= len(shown):
        return (
            None,
            f"There is no item #{n}. Call desktop_elements to see the numbered list.",
        )
    was = shown[n - 1]
    now = next(
        (
            e
            for e in _snapshot(win, fresh=True)
            if (e.name, e.type, e.path) == (was.name, was.type, was.path)
            and abs(e.x - was.x) <= 12
            and abs(e.y - was.y) <= 12
        ),
        None,
    )
    if now is None:
        return None, (
            f"#{n} “{was.name}” is no longer there: the page changed. "
            "Call desktop_elements again and use the new numbers."
        )
    return now, ""


_POINT = (
    "Small numbered red tags mark the clickable things in this screenshot of a window. "
    'Which tag number is on: "{t}"? Reply with only the number, or NONE if it isn\'t there.'
)


_QUOTED = re.compile(r"[\"“‘]([^\"“”‘’]{2,80})[\"”’]")
_GENERIC = re.compile(
    r"^(?:the|a|an)\s+|\s+(?:button|link|text|word|words|label|tab|item|option)$",
    re.I,
)


def _phrases(target: str) -> list[tuple[str, bool]]:
    """What of a description may be written on screen, as (phrase, may be part of a
    line): a quoted phrase ('the "Give feedback" link') anywhere in a line; else
    the description without "the … button" as a whole line ("the Save button")."""
    quoted = _QUOTED.findall(target)
    if quoted:
        return [(q.strip(), True) for q in quoted]
    plain, before = target.strip(), ""
    while plain != before:
        before, plain = plain, _GENERIC.sub("", plain).strip()
    return [(plain, False)] if len(plain) >= 2 else []


def _seen_box(win: Any) -> tuple[int, int, int, int]:
    """The part of the window that is on the screen: what its picture shows."""
    r = win.BoundingRectangle
    sw, sh = _os.screen_size()
    return max(r.left, 0), max(r.top, 0), min(r.right, sw), min(r.bottom, sh)


def _shrunk(width: int) -> float:
    """How much a window's picture is made smaller: 1600 px keeps the tags readable."""
    return min(1.0, 1600 / width)


def _spot(win: Any, at: list[int]) -> tuple[int, int] | None:
    """The screen point of a spot in the window's picture; None outside it."""
    left, top, right, bottom = _seen_box(win)
    k = _shrunk(right - left)
    x, y = left + round(at[0] / k), top + round(at[1] / k)
    return (x, y) if left <= x < right and top <= y < bottom else None


def _picture(win: Any, marks: list[_El]) -> str:
    """The window as it looks now, a base64 JPEG, with a numbered red tag on each of
    *marks* (tag 1 on the first). Never logged or kept."""
    import base64
    import io

    from PIL import ImageDraw, ImageFont

    box = _seen_box(win)
    focus(
        win.NativeWindowHandle
    )  # the picture is of the screen: another app may cover it
    CURSOR["hidden"] = True  # Pilot's cursor must not be in the picture
    time.sleep(0.3)
    try:
        img = _os.grab(box).convert("RGB")
    finally:
        CURSOR["hidden"] = False
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=15)
    astray = _ASTRAY.get(win.NativeWindowHandle) or set()
    for n, e in enumerate(marks, 1):
        # in the control's top-left corner: a tag on its centre hid small icons (the
        # bell became "Account menu" 3/3)
        x, y = e.x - e.w // 2 - box[0], e.y - e.h // 2 - box[1]
        tw = draw.textlength(str(n), font=font)
        if e in astray:
            # Its reported spot is elsewhere: the tag goes left of its written
            # name, or nowhere (a number on the wrong control misleads).
            named = _os.screen_spot_box(win, e.name, inside=True) if e.name else None
            if named is None:
                continue
            nx, ny, nw, _nh = named
            x, y = nx - nw // 2 - box[0] - int(tw) - 8, ny - 8 - box[1]
        if not (0 <= x < img.width and 0 <= y < img.height):
            continue  # scrolled out of the window
        draw.rectangle((x, y, x + tw + 4, y + 16), fill=(220, 0, 0))
        draw.text((x + 2, y), str(n), fill="white", font=font)
    k = _shrunk(img.width)
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def window_picture(app: str) -> str | None:
    """A picture of the window desktop_elements just listed, each listed item's own
    number drawn on it, for a model that can see. None when there is nothing to
    show or it must not be shown: no permission to see the screen, or a password
    field on it."""
    if browser_page.handles(app):
        return browser_page.picture(app)
    win = _window(browser_page.as_app(app))  # "chrome window" is Google Chrome
    shown = _SHOWN.get(win.NativeWindowHandle) if win is not None else None
    if not shown or _os.screen_permission_problem():
        return None
    if any(e.password for e in shown):
        return None
    return _picture(win, shown)


def _closes(win: Any, is_open: Any, seconds: float = 3.0) -> bool:
    """True once the window *is_open* looks for is gone, waiting up to *seconds*."""
    for _ in range(int(seconds / 0.5)):
        time.sleep(0.5)
        _forget_last()
        if not is_open(_snapshot(win, fresh=True)):
            return True
    return False


def fill_file_window(app: str, path: str) -> str | None:
    """Choose *path* in the Mac's file window that *app* has open. None when it has
    none: then the file goes to the page itself."""

    def open_button(els: list[_El]) -> bool:
        kinds = {(e.type, e.name) for e in els}
        return ("ComboBox", "Where:") in kinds and ("Button", "Open") in kinds

    with _os.ui_thread():
        if _os.permission_problem():
            return None
        win = _window(app)
        if win is None or not open_button(_snapshot(win, fresh=True)):
            return None
        if not focus(win.NativeWindowHandle):
            return f"{_os.OS_NAME} wouldn't let me focus {win.Name}."
        press("cmd+shift+g")  # "Go to the folder", which takes a whole path
        time.sleep(1.0)
        type_text(path, newline=None)
        time.sleep(1.0)
        press("enter")  # go there, with the file selected
        time.sleep(1.5)
        press("enter")  # Open
        # A file in a cloud folder can be slow to be ready, and that Enter is lost:
        # press it again only while the window is still there.
        for again in (True, True, False):
            if _closes(win, open_button):
                break
            if not again:
                return "The file window is still open: the file was not chosen. Look at it."
            press("enter")
    return f"Chose {Path(path).name} in the file window of {app}."


def _locate(win: Any, target: str) -> tuple[tuple[int, int], str] | None:
    """Screen point of a described target, by sight, and how it was found (for the
    log: a miss is traced to the words read or to the tag the model named). Free vision models can't place
    pixels (1-3 of 12 hits) but can read a number: so every clickable control the OS
    knows, named or not, gets a numbered tag on the screenshot ("set of marks") and the
    model names the tag. Only this window's picture is sent, never logged. A target
    written on screen is first looked for in the words read on this computer (a
    Mac's Vision), which sends nothing."""
    from solomon.server import vision_mode

    for phrase, inside in _phrases(target):  # written on screen: no picture sent
        if (at := _os.screen_spot(win, phrase, inside=inside)) is not None:
            return at, f"the words {quote(phrase)} read on screen"
    marks = [
        e
        for e in _snapshot(win, fresh=True, unnamed=True)
        if e.type not in ("Heading", "Dialog")
    ][:150]
    said = vision_mode.look(
        _picture(win, marks),
        target,
        prompt=_POINT.format(t=target),
        local=False,
        prefer="nano-omni",  # read the right tag 9/12 on real pages; Super VL 3/12
    )
    m = re.search(r"\d+", said or "")
    if not m or not 1 <= int(m[0]) <= len(marks):
        return None
    hit = marks[int(m[0]) - 1]
    named = f" {quote(hit.name[:40])}" if hit.name else ""
    return (hit.x, hit.y), f"a picture, where the model chose the {hit.type}{named}"


def _point(win: Any, app: str, args: dict[str, Any]) -> Any:
    """Find a described target by sight and click it, like Open Skydive's point command."""
    target = str(args.get("target", "")).strip()[:200]
    if not target:
        return "Say what to click."
    if why := _os.screen_permission_problem():
        return why
    if any(e.password for e in _snapshot(win, fresh=True)):
        return "A password field is on screen, so I won't send a picture of it. Click it yourself."
    if args.get("at"):  # the caller saw the picture itself (solomon/cli/act_cmd.py)
        spot = _spot(win, args["at"])
        if spot is None:
            return "Nothing was clicked: that spot is outside the window's picture."
        found = spot, "the spot given"
    else:
        found = _locate(win, target)
    if found is None:
        return f"I looked but couldn't see “{target}” in {win.Name}."
    at, how = found
    under = _os.under(win, *at)  # what the app has there: its role and name
    payload = {
        "name": target,
        "app": app,
        "hwnd": win.NativeWindowHandle,
        "at": list(at),
        "under": under,
        "double": bool(args.get("double")),
        "right": bool(args.get("right")),
    }
    if _risky_name(target) or _risky_name(under):
        return {
            "confirm": f"I'm about to click “{target}” in {win.Name}. That may delete, send, buy, "
            "install or change something. Say yes to click it, or cancel.",
            "action": "click",
            "args": payload,
        }
    # Clicked now, so there is no wait for the spot to change under: asking the
    # app twice in a row gave two answers on a list that had just opened, and the
    # click was refused ("what was at ... has changed").
    done = execute("click", {**payload, "under": None})
    r = win.BoundingRectangle
    # Where it landed, as a point in the window's picture, and how it was found:
    # what a kept picture is compared with when a click missed.
    where = f" [at {at[0] - r.left},{at[1] - r.top} in the window, found by {how}]"
    return done + where if isinstance(done, str) else done


def shown_name(app: str, n: Any) -> str:
    """The name of item #n as last listed for *app* (for logs and tests)."""
    with _os.ui_thread():
        win = _window(app)
        shown = _SHOWN.get(win.NativeWindowHandle, []) if win else []
    return shown[n - 1].name if isinstance(n, int) and 1 <= n <= len(shown) else ""


def _numbers(win: Any, cands: list[_El]) -> list[str]:
    """Each candidate as the model can name it: its number in the last list shown."""
    shown = _SHOWN.get(getattr(win, "NativeWindowHandle", None)) or []
    out = []
    for e in cands[:4]:
        n = next((i for i, s in enumerate(shown, 1) if s == e), None)
        out.append((f"#{n} " if n else "") + describe(e))
    return out


def _ambiguous(win: Any, name: str, cands: list[_El]) -> str:
    """Nothing done: the candidates, each with a number to click it by. When the
    list last shown doesn't hold them all (the window changed since), the window is
    numbered afresh, and the answer says so."""
    hwnd = getattr(win, "NativeWindowHandle", None)
    shown, renumbered = _SHOWN.get(hwnd) or [], ""
    if hwnd is not None and any(e not in shown for e in cands[:4]):
        now = _CACHE.get(hwnd, (0, []))[1][:120]
        if all(e in now for e in cands[:4]):
            _SHOWN[hwnd] = now
            n = _remember_snapshot(hwnd, now)
            renumbered = f" (numbered as the window is now: snapshot {n})"
    return (
        f"Nothing was clicked: {len(cands)} controls match {quote(name)}"
        f"{renumbered}: "
        + "; ".join(_numbers(win, cands))
        + ". Name the one meant exactly, or by its number (#N)."
    )


def _again(now: list[_El], meant: _El) -> tuple[_El | None, str]:
    """*meant*, from a list the model read, in the window as it is now: by its kind,
    name and place; a namesake in the same place only if it sits where it was."""
    same = [
        e
        for e in now
        if (e.type, norm(e.name), e.path) == (meant.type, norm(meant.name), meant.path)
    ]
    if len(same) > 1:
        near = [
            e for e in same if abs(e.x - meant.x) <= 12 and abs(e.y - meant.y) <= 12
        ]
        same = near if len(near) == 1 else same
    if len(same) == 1:
        return same[0], ""
    if not same:
        return None, (
            f"{quote(meant.name)} is no longer there: the window changed since that "
            "list. Look at the window again (desktop_elements) before clicking."
        )
    return None, (
        f"The window changed since that list and {quote(meant.name)} now matches "
        f"{len(same)} controls, so nothing was clicked. Look at the window again."
    )


def _resolve(
    win: Any, name: str, kind: str = "", snap: Any = None
) -> tuple[_El | None, str]:
    """The one control called *name*: (it, "") or (None, why not, in a sentence).

    A menu bar item by its path ('File > Export…'). Else, named from a list the
    model read (*snap*), that list's control found again in a fresh read; else the
    window's control with that exact name, or the only close one (desktop_shared.
    pick); else (outside a browser's page) the words the window shows. Never a
    namesake or a different control: two matches give the candidates instead."""
    if menu_path(name) and (item := _os.menu_item(win, name)) is not None:
        return item, ""
    seen = _SNAPS.get(snap) if isinstance(snap, int) else None
    hwnd = getattr(win, "NativeWindowHandle", None)
    if seen is not None and seen[0] == hwnd:
        meant, cands = pick(seen[1], name, kind)
        if meant is not None:
            return _again(_snapshot(win, fresh=True), meant)
        if cands:
            return None, _ambiguous(win, name, cands)
    now = _snapshot(win, fresh=True)
    el, cands = pick(now, name, kind)
    if el is None and not cands and name.strip() and not _is_browser(win):
        el, cands = pick(_os.screen_words(win), name)
    if el is not None:
        return el, ""
    if cands:
        return None, _ambiguous(win, name, cands)
    near = suggestions(now, name)
    return None, (
        f"I couldn't find {quote(name)} in {getattr(win, 'Name', 'the window')}."
        + (f" Close names: {'; '.join(_numbers(win, near))}." if near else "")
        + " Try desktop_elements to see what's there, or desktop_point to find it by "
        "sight."
    )


def _find(win: Any, name: str) -> _El | None:
    """The control called *name*, or None (_resolve says why)."""
    return _resolve(win, name)[0]


# -- what an action changed ----------------------------------------------------------

# How long a click, key or typing is watched for its effect: polled, so a change ends
# the wait at once. A browser's page gets longer (a page loads); a slower one reads
# as unchanged here and is seen on the next look.
VERIFY_S, VERIFY_WEB_S, POLL_S, SETTLE_S = 0.6, 1.2, 0.1, 0.15
_GONE = Seen(None, (), (), "", None, (), ())


def _frame(win: Any) -> tuple[str, tuple[str, ...], str, str | None] | None:
    """The window's title, its app's windows, the focused control and what that
    holds (never a password field's); None once the window has closed."""
    now = _os.window_from_handle(win.NativeWindowHandle)
    if now is None:
        return None
    f, focus, value = _os.focused(), "", None
    if f is not None and getattr(f, "pid", None) not in (
        None,
        getattr(win, "pid", None),
    ):
        f = None  # another app's focus (the user's own browser): not this window's
    if f is not None:
        kind = str(f.ControlTypeName).removesuffix("Control")
        named = (f.Name or "").strip()
        focus = (
            f"{kind} {quote(named)}" if named else ("" if kind == "Custom" else kind)
        )
        if not getattr(f, "IsPassword", False):
            value = getattr(f, "Value", None)
    return now.Name, tuple(_os.window_titles(win)), focus, value


def _observe(win: Any, fresh: bool = True) -> Seen:
    """What an action can change in *win*. Not *fresh*: the read just made (to find
    the target) is reused for the "before"."""
    frame = _frame(win)
    if frame is None:
        return _GONE
    title, windows, focus, value = frame
    els = _snapshot(win, fresh=fresh)
    listed = [e.name for e in els if e.type == "Dialog"]
    dialogs = listed + [x for x in _dialogs(win) if x not in listed]
    return Seen(
        title,
        windows,
        tuple(sorted(dialogs)),
        focus,
        value,
        tuple((e.type, e.name) for e in els),
        tuple(_os.page_texts(win) if _is_browser(win) else _texts(win)),
        tuple((e.type, e.name, e.state) for e in els if e.state),
    )


def _verify(win: Any, before: Seen, wait: bool = True, target: str = "") -> str:
    """What became different since *before*, as a short phrase, or NOTHING.

    Looked at once at once (a native app has mostly done it by the time its AXPress
    returns), then every POLL_S until something changes, at most VERIFY_S. A
    browser's page changes in steps (focus, then the dialog), so a change there is
    looked at once more after SETTLE_S. *wait* False: the one look only (the action
    was already read back). Focus landing on the clicked *target* itself is no
    change: a click on a button that does nothing focuses it."""
    browser = _is_browser(win)
    cap = VERIFY_WEB_S if browser else VERIFY_S
    end, found = time.monotonic() + cap, []

    def look() -> list[str]:
        mine = f" {quote(target)}" if target else None
        return [
            c
            for c in changes(before, _observe(win))
            if not (mine and c.startswith("focus is now on") and c.endswith(mine))
        ]

    for _ in range(round(cap / POLL_S) + 1):  # bounded even if the clock stalls
        began = time.monotonic()
        found = look()
        if found:
            if wait and browser and found != ["the window closed"]:
                # A page changes in steps; a look that itself took this long has
                # already given it the time.
                time.sleep(max(0.0, SETTLE_S - (time.monotonic() - began)))
                found = look() or found
            break
        if not wait or time.monotonic() + POLL_S > end:
            break
        time.sleep(POLL_S)
    return "; ".join(found) or NOTHING


# The last click and what it did: the same click doing the same unexpected thing
# again (nothing, or a window opening) is said, as a fact for the model to weigh.
_LAST: dict[str, Any] = {"key": None, "outcome": "", "times": 0}


def _forget_last() -> None:
    _LAST.update(key=None, outcome="", times=0)


def _count_click(key: tuple, summary: str) -> int:
    """How many clicks in a row on this target did this same unexpected thing:
    nothing, or the same window or dialog opening (what else moved may differ)."""
    opened = [c for c in summary.split("; ") if opened_something(c)]
    unexpected = summary == NOTHING or bool(opened)
    summary = "; ".join(opened) or summary
    same = unexpected and _LAST["key"] == key and _LAST["outcome"] == summary
    times = _LAST["times"] + 1 if same else 1
    _LAST.update(key=key if unexpected else None, outcome=summary, times=times)
    return times if unexpected else 0


# -- tools -------------------------------------------------------------------------


def _enter_sends(win: Any) -> str:
    """What pressing Enter here could send or submit: the reason, else "".

    Enter in a text box (not a search or address box) sends, posts or submits on a
    web page, and in an app that shows a Send/Post-style button (chat apps, mail);
    in a terminal it runs the command. It doesn't in Calculator, a list, a search
    box or Notepad. Call it with *win* in front: the focused control is judged.
    ponytail: name-based, so a send box named "Search…" or an app with no visible
    Send button slips through; a page's focused body can ask once needlessly."""
    if _is_terminal(win):
        return "a terminal, which runs what is typed"
    f = _os.focused()
    if f is None or f.ControlTypeName not in ("EditControl", "DocumentControl"):
        return ""
    name = (f.Name or "").strip()
    if _SEARCH_BOX.search(name):
        return ""
    if _is_browser(win):
        # The page itself has focus (its document is named after the page title):
        # Enter there does nothing to send.
        if f.ControlTypeName == "DocumentControl" and name and name in (win.Name or ""):
            return ""
        return f"the text box “{name[:40]}”" if name else "this text box"
    send = next(
        (
            e.name
            for e in _snapshot(win)
            if e.type not in _TEXT_BOXES and _OUTBOUND.search(e.name)
        ),
        "",
    )
    return f"the “{send[:40]}” button" if send else ""


def _in_text_box(win: Any) -> bool:
    """Is the cursor in one of *win*'s text boxes (where Delete erases a letter)?"""
    f = _os.focused()
    return (
        f is not None
        and getattr(f, "pid", None) in (None, getattr(win, "pid", None))
        and f.ControlTypeName.removesuffix("Control") in _TEXT_BOXES
        and not (_is_browser(win) and _page_itself(win, f))
    )


def _page_itself(win: Any, f: Any) -> bool:
    """Is the focused control a browser's page (named after the window's title),
    not a box in it? Letters typed there are the page's shortcuts."""
    name = (f.Name or "").strip()
    return f.ControlTypeName == "DocumentControl" and (
        not name or name in (win.Name or "")
    )


def _ask_keys(app: str, keys: str) -> Any:
    """desktop_keys: press them, or prepare them for a yes (a risky combo; Enter
    where it sends or runs; Delete outside a text box). A named app that isn't
    open gets nothing: the keys never go to whatever is in front instead."""
    combo = keys.strip().lower().replace(" ", "")
    native = _os.native_combo(combo)
    # On a Mac, say which keys really go down: "ctrl+q (cmd+q)".
    shown = combo if native == combo else f"{combo} ({native})"
    win = _window(app)
    if win is None and app.strip():
        return f"I can't see a window for {app}, so nothing was pressed. Is it open?"
    where = win.Name if win is not None else "the active window"
    bound = {
        "keys": combo,
        "app": app,
        "hwnd": win.NativeWindowHandle if win is not None else None,
    }

    def ask(why: str) -> dict[str, Any]:
        return {
            "confirm": f"I'm about to press {shown} in {where}. {why} Say yes to "
            "press it, or cancel.",
            "action": "keys",
            "args": bound,
        }

    if _risky_combo(combo):
        return ask("That can close or delete things.")
    pressed = {_canonical(combo), _canonical(native)}
    if win is not None and pressed & (_ERASE_KEYS | _SUBMIT_KEYS):
        focus(win.NativeWindowHandle)  # the focused control is what is judged
        if pressed & _ERASE_KEYS and not _in_text_box(win):
            return ask("Outside a text box that deletes what is selected.")
        if pressed & _SUBMIT_KEYS and (why := _enter_sends(win)):
            return ask(f"With {why} there, that may send, post, submit or run it.")
    return execute("keys", bound)


def run(name: str, args: dict[str, Any], said: str) -> Any:
    # A browser with Solomon's extension in it: done in the page itself.
    if (done := browser_page.desktop_tool(name, args)) is not None:
        return done
    args = {**args, "app": browser_page.as_app(str(args.get("app", "") or ""))}
    if why := _os.permission_problem():
        return why
    with _os.ui_thread():
        app = str(args.get("app", "") or "")
        if name == "desktop_keys":
            return _ask_keys(app, str(args.get("keys", "")))

        win = _window(app)
        if win is None:
            return f"I can't see a window for {app}. Is it open?"

        if name == "desktop_elements":
            shown = _SHOWN[win.NativeWindowHandle] = _elements(win)
            items = [
                f"#{i} {e.type} {as_listed(e.name)}"
                + (f" [{e.state}]" if e.state else "")
                for i, e in enumerate(shown, 1)
            ]
            page = {
                "snapshot": _remember_snapshot(win.NativeWindowHandle, shown),
                "window": win.Name,
                "elements": items,
            }
            if _thin(shown) and (why := _os.screen_permission_problem()):
                page["note"] = "This window names few controls. " + why
            if texts := _texts(win):
                page["text"] = texts
            if menus := _os.menu_lines(win):  # a Mac's menu bar: click by its path
                page["menus"] = menus
            return {"page": page}  # untrusted, like a web page

        if name == "desktop_click":
            if args.get("id") is not None:
                ctrl, why = _numbered(win, args["id"])
            else:
                target = str(args.get("name", "")).strip()[:300]
                ctrl, why = (
                    _resolve(
                        win, target, str(args.get("kind") or ""), args.get("snapshot")
                    )
                    if target
                    else (None, "Say which control to click.")
                )
            if ctrl is None:
                return why
            # Bound to this window and this control: a yes said later clicks
            # them, not a namesake in whichever window is in front by then.
            payload = {
                "name": ctrl.name,
                "app": app,
                "hwnd": win.NativeWindowHandle,
                "el": list(ctrl),
                "double": bool(args.get("double")),
                "right": bool(args.get("right")),
            }
            # A text box named "Post body" only takes typing; buttons and links act.
            if ctrl.type not in _TEXT_BOXES and _risky_name(ctrl.name):
                return {
                    "confirm": f"I'm about to click “{ctrl.name}” in {win.Name}. That may delete, send, buy, install "
                    "or change something. Say yes to click it, or cancel.",
                    "action": "click",
                    "args": payload,
                }
            aim(ctrl)
            return execute("click", {**payload, "at": [ctrl.x, ctrl.y]})  # this one

        if name == "desktop_point":
            return _point(win, app, args)

        if name == "desktop_type":
            return _type(win, args)

    return f"Unknown desktop tool {name}"


_NO_LINE_BREAKS = (
    " A line break is never typed as Enter: press enter with desktop_keys to submit."
)


def _landed(win: Any, ctrl: _El) -> str:
    """After a click on a field: "" once the text cursor is in it, else where it
    is instead. Typing anyway would send each letter to whatever has focus: on a
    page, its shortcuts (Gmail's archive, delete)."""
    f = _os.focused()
    if f is None or getattr(f, "pid", None) not in (None, getattr(win, "pid", None)):
        return "no control in that window"
    kind, r = f.ControlTypeName.removesuffix("Control"), f.BoundingRectangle
    half_w, half_h = max(ctrl.w // 2, 4), max(ctrl.h // 2, 4)
    overlaps = (
        r.left <= ctrl.x + half_w
        and ctrl.x - half_w <= r.right
        and r.top <= ctrl.y + half_h
        and ctrl.y - half_h <= r.bottom
    )
    if kind in _TEXT_BOXES and overlaps and not _page_itself(win, f):
        return ""
    return f"{kind} {quote((f.Name or '').strip())}" if f.Name else f"a {kind}"


def _type(win: Any, args: dict[str, Any]) -> str:  # noqa: PLR0911, PLR0912
    """desktop_type: into a field named or numbered, else the focused one; the
    answer says what the field holds now, read back."""
    _forget_last()
    text, field = (
        str(args.get("text", ""))[:2000],
        str(args.get("field", "") or "").strip(),
    )
    if re.search(r"pass(word|code)|\bpin\b|otp|cvv|card number", field, re.I):
        return "I don't type passwords, PINs, codes or card numbers. Please type that yourself."
    # Enter is a key press of its own (desktop_keys asks before one that sends or
    # runs something): the text never carries it.
    note = _NO_LINE_BREAKS if text.endswith(("\n", "\r")) else ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if "\n" in text and _is_terminal(win):
        return (
            "Nothing was typed: in a terminal every line break runs a command. Type "
            "one command, then press enter with desktop_keys."
        )
    ctrl = None
    if args.get("id") is not None:
        ctrl, why = _numbered(win, args["id"])
        if ctrl is None:
            return why
        field = ctrl.name
    elif field:
        ctrl, why = _resolve(win, field, snap=args.get("snapshot"))
        if ctrl is None:
            return why.replace("Nothing was clicked", "Nothing was typed")
    where = quote(field) if field else win.Name
    if ctrl is not None:
        if ctrl.password:
            return "That's a password field, so I won't type into it. Please type it yourself."
        focus(win.NativeWindowHandle)
        before = _observe(win, fresh=False)
        aim(ctrl)
        if _put(ctrl, text):
            return _typed(where, _verify(win, before, wait=False), text) + note
        try:
            click_at(ctrl.x, ctrl.y, win=win)
        except Covered as why:
            return f"Nothing was typed: I couldn't click {where} ({why})."
        time.sleep(0.05)
        if elsewhere := _landed(win, ctrl):
            return (
                f"Nothing was typed: I clicked {where}, but the text cursor is not in "
                f"it (focus is on {elsewhere}). Look at the window again."
            )
    elif not focus(win.NativeWindowHandle):
        return f"{_os.OS_NAME} wouldn't let me focus {win.Name}."
    else:
        before = _observe(win)
    focused = _os.focused()
    if focused is not None and getattr(focused, "IsPassword", False):
        return "The focused field is a password field, so I won't type into it."
    if ctrl is None and _is_browser(win) and not _in_text_box(win):
        return (
            f"Nothing was typed: no text box has the cursor in {win.Name}, and "
            "letters typed at a page are its shortcuts. Name the field to type into "
            "(desktop_elements lists them)."
        )
    named = (getattr(focused, "Name", "") or "").strip()
    if not field and named and _is_browser(win):
        # No field was named: the answer names the one that had the cursor, so a
        # cursor left in "To" is not reported as "From" (Gmail, 2026-12-22).
        where = f"{quote(named[:40])} (the field that had the cursor)"
    if GLIDE and not field and focused is not None:  # Pilot: fly to the field
        r = focused.BoundingRectangle
        if r.right > r.left:
            el = _El(
                "",
                "",
                (r.left + r.right) // 2,
                (r.top + r.bottom) // 2,
                False,
                r.right - r.left,
                r.bottom - r.top,
            )
            aim(el)
            _glide(el.x, el.y)
    if not field and _put(None, text):
        return _typed(where, _verify(win, before, wait=False), text) + note
    # Shift+Enter is a new line in a multi-line box; a one-line field has none.
    multiline = focused is None or getattr(focused, "Multiline", True)
    if "\n" in text and not multiline:
        note = _NO_LINE_BREAKS
    type_text(text, newline="shift+enter" if multiline else None)
    return _typed(where, _verify(win, before), text) + note


def _holds(text: str) -> bool | None:
    """Does the focused text box now hold the end of *text*? None when it can't be
    read (no text box, a password). Looked at here and not passed on: what a field
    holds is the user's own writing, which the model and the log have no need of."""
    f = _os.focused()
    value = getattr(f, "Value", None) if f is not None else None
    if value is None or not text.strip():
        return None
    return " ".join(text.split())[-40:] in " ".join(value.split())


def _typed(where: str, summary: str, text: str) -> str:
    """What typing did, without repeating any of the field's text."""
    took = _holds(text)
    other = [c for c in summary.split("; ") if c not in (NOTHING, FIELD_CHANGED)]
    more = f"; {'; '.join(other)}" if other else ""
    if took:
        return f"Typed into {where}: the text is in the field{more}."
    if took is False and FIELD_CHANGED not in summary:
        return (
            f"Typed into {where}, but the field does not show the text{more}: it "
            "may not have gone in. Look at the window again."
        )
    if summary == NOTHING:
        return f"Typed into {where}, but {NOTHING}: the text may not have gone in."
    return f"Typed into {where}; {summary}."


def execute(action: str, args: dict[str, Any]) -> str:
    if action == "click" and args.get("page"):  # a click in the page, after a yes
        return browser_page.click(args)
    if why := _os.permission_problem():
        return why
    with _os.ui_thread():
        win = _bound_window(args)
        if action == "keys":
            if win is None and (args.get("hwnd") is not None or args.get("app")):
                return "That window is gone, so nothing was pressed."
            return _keys(win, args["keys"])
        if action == "click":
            return _click(win, args)
    return f"Unknown desktop action {action}"


def _keys(win: Any, keys: str) -> str:
    _forget_last()
    if win is None:
        press(keys)
        return f"Pressed {keys}."
    if not focus(win.NativeWindowHandle):
        return f"{_os.OS_NAME} wouldn't let me focus {win.Name}."
    before = _observe(win)
    press(keys)
    summary = _verify(win, before)
    if summary == NOTHING:
        return f"Pressed {keys} in {win.Name}; {NOTHING}."
    return f"Pressed {keys} in {win.Name}; the page changed: {summary}."


def _click(win: Any, args: dict[str, Any]) -> str:
    """Click the control *args* names, then say what the click changed."""
    if win is None:
        return "That window is gone."
    menu = _os.menu_item(win, args["name"]) if menu_path(args["name"]) else None
    if menu is not None:  # a menu bar item, found again by its path
        ctrl = menu
    elif args.get("at") and args.get("el"):  # just found: the very item asked for
        ctrl = _El(*args["el"])
    elif args.get("at"):  # found by sight: a spot, with what the app had there
        ctrl = _El(args["name"], "", *args["at"], False)
        if (
            args.get("under") is not None
            and _os.under(win, *args["at"]) != (args["under"])
        ):
            return (
                f"Nothing was clicked: what was at {quote(args['name'])} has "
                "changed. Look at the window again."
            )
    elif args.get("el"):  # after a "yes": that same control, where it is now
        ctrl, why = _again(_snapshot(win, fresh=True), _El(*args["el"]))
        if ctrl is None:
            return f"Nothing was clicked. {why}"
    else:
        ctrl, why = _resolve(win, args["name"])
        if ctrl is None:
            return f"{quote(args['name'])} is no longer there or no longer clear. {why}"
    # Where it is counts too: the third post's Like is not the first one's.
    key = (
        win.NativeWindowHandle,
        ctrl.name,
        ctrl.x,
        ctrl.y,
        bool(args.get("double")),
        bool(args.get("right")),
    )
    focus(win.NativeWindowHandle)
    before = _observe(win, fresh=False)
    try:
        done = click_at(
            ctrl.x,
            ctrl.y,
            double=args.get("double", False),
            right=args.get("right", False),
            el=ctrl,
            pointer=menu is None,  # a closed menu's item has no spot to click
            win=win,
        )
    except Covered as why:
        _forget_last()
        return (
            f"Nothing was clicked: {why}, so the pointer would not land on "
            f"{quote(ctrl.name)}. Look at the window again (desktop_elements)."
        )
    if done is False:
        return f"{_os.OS_NAME} wouldn't choose “{ctrl.name}” from the menu."
    if HALT():
        return f"Stopped before checking what clicking “{ctrl.name}” did."
    # Say what it did, so the model sees "a dialog opened" instead of assuming.
    summary = _verify(win, before, target=ctrl.name)
    times = _count_click(key, summary)
    if summary == NOTHING:
        said = f"Clicked “{ctrl.name}” in {win.Name}, but {NOTHING}."
    else:
        said = f"Clicked “{ctrl.name}” in {win.Name}; the page changed: {summary}."
        said += (
            " If the user didn't ask for that, close it (press esc)."
            if opened_something(summary)
            else " If that was all the user asked, stop and say so."
        )
    if times >= 2:
        said += (
            f" Clicking “{ctrl.name}” has now done exactly this {times} times in a row."
        )
    return said


if __name__ == "__main__":  # read-only self-check: what's in the active window?
    with _os.ui_thread():
        print("permission:", _os.permission_problem() or "ok")
        win = _window("")
        print("active window:", win.Name if win else None)
        print([e.name for e in _elements(win, 15)] if win else [])
        print("risky alt+f4:", _risky_combo("alt+f4"), "cmd+q:", _risky_combo("cmd+q"))
