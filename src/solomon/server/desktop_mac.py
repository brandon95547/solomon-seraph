"""desktop_control's macOS backend: the Accessibility API to read windows, Quartz
events to act.

The Accessibility tree (AXUIElement) is the Mac's screen-reader view of every app:
each control's role, name and frame on screen. Real input is posted as Quartz
events (CGEventPost), so apps see a person's clicks and keys.

macOS asks the user to grant this first: Accessibility for reading other apps and
sending input, Screen Recording for screenshots (desktop_point). Until then the
tools answer with a plain sentence saying where to turn it on.

A window handle here is an int Solomon makes up per AX window element (the pid in
the high bits); callers only pass it back. Coordinates are points, top-left of the
main display at (0, 0), which is what both AX frames and Quartz events use.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import subprocess
import time
from typing import Any

import AppKit
import ApplicationServices as AX
import psutil
import Quartz
from CoreFoundation import CFHash

from solomon.core.paths import permission_name
from solomon.server.desktop_mac_act import act, set_text  # noqa: F401 - the backend's API
from solomon.server.desktop_mac_ax import (
    _app_el,
    _attr,
    _attrs,
    _pid_of,
    _Rect,
    _rect,
    remember,
)
from solomon.server.desktop_mac_hit import covered, layers, under  # noqa: F401
from solomon.server.desktop_mac_input import (  # noqa: F401 - the backend's API
    click,
    cursor_pos,
    esc_state,
    move,
    native_combo,
    parse_combo,
    send_keys,
    type_char,
)
from solomon.server.desktop_mac_menus import item as menu_item  # noqa: F401
from solomon.server.desktop_mac_menus import lines as menu_lines  # noqa: F401
from solomon.server.desktop_mac_ocr import spot as screen_spot  # noqa: F401
from solomon.server.desktop_mac_ocr import spot_box as screen_spot_box  # noqa: F401
from solomon.server.desktop_mac_ocr import words as screen_words  # noqa: F401
from solomon.server.desktop_shared import (
    HWNDS,
    RESTART_NEEDED,
    _El,
    add_item,
    rank_window,
)

OS_NAME = "macOS"

# What a Windows app name means on a Mac (names as the Dock shows them, lowercase).
APPS = {
    "edge": "microsoft edge",
    "microsoft edge": "microsoft edge",
    "chrome": "google chrome",
    "google chrome": "google chrome",
    "brave": "brave browser",
    "file explorer": "finder",
    "explorer": "finder",
    "finder": "finder",
    "settings": "system settings",
    "control panel": "system settings",
    "system preferences": "system settings",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "calculator": "calculator",
    "notepad": "textedit",
    "textedit": "textedit",
    "terminal": "terminal",
    "windows terminal": "terminal",
    "command prompt": "terminal",
    "powershell": "terminal",
    "task manager": "activity monitor",
}
BROWSERS = {
    "google chrome",
    "microsoft edge",
    "brave browser",
    "safari",
    "firefox",
    "arc",
    "opera",
    "vivaldi",
    "chromium",
}
BROWSER_CLASSES = {"AXBrowser"}  # the ClassName a browser's window gets here
# Browsers built on Chromium, which build a page's tree only when asked (lowercase).
BROWSER_PROCS = ("microsoft edge", "brave browser", "google chrome", "chromium")
# Apps where Enter runs what is typed (names as the Dock shows them, lowercase).
TERMINALS = {
    "terminal",
    "iterm2",
    "iterm",
    "warp",
    "kitty",
    "alacritty",
    "wezterm",
    "ghostty",
    "hyper",
    "tabby",
}
# What the tools can do here beyond Windows, added to their descriptions.
TOOL_NOTES = {
    "desktop_elements": " On a Mac it also lists the app's menu bar, one line per "
    "menu ('Menu File: New ⌘N, Export…, …').",
    "desktop_click": " On a Mac a menu bar item is clicked by its path as the name, "
    "e.g. 'File > Export…' or 'View > Scientific', without opening the menu.",
}

_PERMISSION = (
    "Solomon needs Accessibility permission to see and click other apps: open "
    "System Settings → Privacy & Security → Accessibility, turn on "
    f"{permission_name()}, then try again."
)
_SCREEN_PERMISSION = (
    "Solomon needs Screen Recording permission to look at the screen: open "
    "System Settings → Privacy & Security → Screen Recording, turn on "
    f"{permission_name()}, then try again."
)
_asked: set[str] = set()  # macOS's own prompt is shown once per run
# A process that started without a permission goes on being told no after the
# switch is turned on: the user could only get it to work by flipping the switch
# while Solomon was still loading (2026-12-22). A fresh process is told the truth,
# so one is asked, and when it says yes this one has to be started again.
_PROBE = "import {0} as m; raise SystemExit(not m.{1}())"
_PROBES = {
    "ax": _PROBE.format("ApplicationServices", "AXIsProcessTrusted"),
    "screen": _PROBE.format("Quartz", "CGPreflightScreenCaptureAccess"),
}
_PROBE_EVERY_S = 3.0
_probed: dict[str, float] = {}


def _on_since_start(which: str) -> bool:
    """Whether a fresh process has the permission this one is refused."""
    import sys

    now = time.monotonic()
    if now - _probed.get(which, -_PROBE_EVERY_S) < _PROBE_EVERY_S:
        return False
    _probed[which] = now
    try:
        done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
            [sys.executable, "-c", _PROBES[which]], timeout=10, capture_output=True
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def permission_problem() -> str:
    """Empty when this process may read other apps and post input; else the sentence
    to say. The first time, macOS also shows its own prompt."""
    prompt = "ax" not in _asked
    _asked.add("ax")
    trusted = AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: prompt})
    if trusted:
        return ""
    return RESTART_NEEDED if _on_since_start("ax") else _PERMISSION


def screen_permission_problem() -> str:
    preflight = getattr(Quartz, "CGPreflightScreenCaptureAccess", None)
    if preflight is None or preflight():
        return ""
    if "screen" not in _asked:
        _asked.add("screen")
        Quartz.CGRequestScreenCaptureAccess()
    return RESTART_NEEDED if _on_since_start("screen") else _SCREEN_PERMISSION


def ui_thread() -> Any:
    """The Accessibility API needs no per-thread setup."""
    return contextlib.nullcontext()


def screen_size() -> tuple[int, int]:
    """The main display, in points. ponytail: a window on a second display is
    pictured only where it overlaps the main one."""
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return int(b.size.width), int(b.size.height)


def grab(box: tuple[int, int, int, int]) -> Any:
    """A picture of *box*, one pixel per point (a Retina capture is twice that), so
    the tags drawn from AX frames land on their controls."""
    from PIL import ImageGrab

    img = ImageGrab.grab(bbox=box)
    size = (box[2] - box[0], box[3] - box[1])
    return img if img.size == size else img.resize(size)


def _shown_name(title: str, app: str) -> str:
    """A window's name as read: its title, with its app's name when the title
    doesn't hold it ("1. AI Workflows - Finder"). Pilot passes it back."""
    return (
        f"{title} - {app}" if title and app.lower() not in title.lower() else title
    ) or app


class _Win:
    """A window as desktop_control reads it: the same attributes UI Automation's
    controls have (Name, ClassName, NativeWindowHandle, BoundingRectangle)."""

    def __init__(  # noqa: PLR0913
        self,
        handle: int,
        pid: int,
        ax: Any,
        app: str,
        title: str,
        rect: tuple[int, int, int, int],
    ) -> None:
        self.NativeWindowHandle, self.pid, self.Element = handle, pid, ax
        self.App = app
        self.Name = _shown_name(title, app)
        self.ClassName = "AXBrowser" if app.lower() in BROWSERS else "AXWindow"
        self.BoundingRectangle = _Rect(rect)


log = logging.getLogger(__name__)

_HANDLES: dict[int, tuple[int, Any]] = {}  # handle -> (pid, AX window)
# Chromium-based apps asked to build their web pages' tree: (pid, start time), since
# pids are reused.
_WEB_ON: set[tuple[int, float]] = set()
# Chrome builds the tree about 2 s after the request (its kTwoSecondDelay); reading
# sooner sees only the browser's frame. Looking every WEB_POLL_S doesn't put that off
# (measured: the page was there at 2.0-2.1 s either way), so the wait ends once a
# page shows, at most WEB_QUIET_S.
WEB_QUIET_S, WEB_POLL_S = 3.0, 0.1
_WEB_SWITCHES = ("AXManualAccessibility", "AXEnhancedUserInterface")
# A Chromium app's own framework: Chrome, Edge, Brave, Vivaldi, Opera, Electron apps.
_CHROMIUM = re.compile(
    r"^(Google Chrome|Microsoft Edge|Brave Browser|Chromium|Vivaldi|Opera|Electron)"
    r" Framework\.framework$"
)


def _handle(pid: int, ax: Any) -> int:
    if len(_HANDLES) > 512:
        _HANDLES.clear()
    h = (pid << 32) | (CFHash(ax) & 0xFFFFFFFF)
    _HANDLES[h] = (pid, ax)
    return h


def _apps() -> dict[int, str]:
    """pid -> app name of every app with a normal window, front to back, minimised
    and hidden ones included. The window server knows this without any grant."""
    infos = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionAll | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    )
    out: dict[int, str] = {}
    for info in infos or []:
        if info.get("kCGWindowLayer", 0) == 0 and info.get("kCGWindowOwnerPID"):
            out.setdefault(
                int(info["kCGWindowOwnerPID"]), str(info.get("kCGWindowOwnerName", ""))
            )
    return out


def _ax_windows(pid: int) -> list[Any]:
    return list(_attr(_app_el(pid), "AXWindows") or [])


def _is_front(pid: int) -> bool:
    """Asked of the app itself, so it is always current, on any thread."""
    return bool(_attr(_app_el(pid), "AXFrontmost"))


def _front_pid() -> int | None:
    """The app in front. The system-wide focused app and NSWorkspace's answer go stale
    in a process without a main run loop (the server's threads), so they are only a
    first guess, checked with the app itself; else each regular app is asked."""
    app = _attr(AX.AXUIElementCreateSystemWide(), "AXFocusedApplication")
    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    guesses = [_pid_of(app) if app is not None else None]
    guesses.append(int(front.processIdentifier()) if front else None)
    for pid in guesses:
        if pid and _is_front(pid):
            return pid
    for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        if a.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular:
            pid = int(a.processIdentifier())
            if _is_front(pid):
                return pid
    return next((p for p in guesses if p), None)


def _focused_window(pid: int) -> Any:
    app = _app_el(pid)
    windows = _attr(app, "AXWindows") or []
    return _attr(app, "AXFocusedWindow") or next(iter(windows), None)


def _users_window(pid: int) -> Any:
    """The app's window the user means: the one it has in front, unless that is
    Solomon's own HUD (an app window of the user's browser), then the next one.
    Without this "the browser" was the HUD itself, and the user's tabs were never
    found."""
    app = _app_el(pid)
    focused = _attr(app, "AXFocusedWindow")
    for win in [focused, *(_attr(app, "AXWindows") or [])]:
        if win is None:
            continue
        a = _attrs(win, ["AXTitle", "AXMinimized"])
        if a["AXTitle"] != "Solomon" and not a["AXMinimized"]:
            return win
    return None


def _ours_pid(pid: int | None) -> bool:
    return pid == os.getpid()


def window_from_handle(h: Any) -> _Win | None:
    entry = _HANDLES.get(h) if h else None
    if entry is None:
        return None
    pid, ax = entry
    a = _attrs(ax, ["AXRole", "AXTitle", "AXPosition", "AXSize"])
    if a["AXRole"] is None:  # closed
        _HANDLES.pop(h, None)
        return None
    rect = _rect(a["AXPosition"], a["AXSize"]) or (0, 0, 0, 0)
    return _Win(h, pid, ax, _app_name(pid), str(a["AXTitle"] or ""), rect)


def _app_name(pid: int) -> str:
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return str(app.localizedName() or "") if app is not None else ""


def ours(h: Any) -> bool:
    """Solomon's own window: the HUD (titled "Solomon"), or this process's."""
    entry = _HANDLES.get(h)
    if entry is None:
        return False
    pid, ax = entry
    return _ours_pid(pid) or _attr(ax, "AXTitle") == "Solomon"


def _until(ready, at_most: float) -> bool:  # noqa: ANN001
    """Wait for *ready*, looking every 10 ms, no longer than *at_most* seconds: as
    long as the app needs, where a fixed pause was always the longest case."""
    end = time.monotonic() + at_most
    while not ready():
        if time.monotonic() >= end:
            return False
        time.sleep(0.01)
    return True


def foreground() -> int | None:
    pid = _front_pid()
    win = _focused_window(pid) if pid else None
    return _handle(pid, win) if win is not None else None


def front() -> int | None:
    """The window in front, skipping Solomon's own: the user just typed into the HUD,
    but means the app behind it."""
    fg = foreground()
    if fg is not None and not ours(fg):
        return fg
    for pid in _apps():  # front to back
        if _ours_pid(pid):
            continue
        win = _users_window(pid)
        if win is not None:
            return _handle(pid, win)
    return fg


def users_browser() -> str:
    """The browser the user is using: the open one nearest the front, else the one
    links open in, else Chrome."""
    for app in _apps().values():  # front to back
        if app.lower() in BROWSERS:
            return app.lower()
    return _default_browser() or "google chrome"


def _default_browser() -> str:
    try:
        link = AppKit.NSURL.URLWithString_("https://example.com")
        at = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(link)
        name = str(at.lastPathComponent()).removesuffix(".app").lower() if at else ""
    except Exception:  # no answer from Launch Services: the caller has a default
        return ""
    return name if name in BROWSERS else ""


def windows(names: set[str]) -> list[int]:
    """The user's not minimised windows of these apps."""
    out = []
    for pid, app in _apps().items():
        if app.lower() not in names:
            continue
        for win in _ax_windows(pid):
            a = _attrs(win, ["AXTitle", "AXMinimized"])
            if a["AXTitle"] and not a["AXMinimized"]:
                out.append(_handle(pid, win))
    return out


def window_of(pids: set[int], prefer: str) -> int | None:
    """A window of these processes; a standard window (not a pop-up) first."""
    found: list[int] = []
    for pid in pids:
        for win in _ax_windows(pid):
            h = _handle(pid, win)
            if _attr(win, "AXSubrole") == "AXStandardWindow":
                found.insert(0, h)
            else:
                found.append(h)
    return found[0] if found else None


def find_window(want: str, alias: str, min_rank: int = 1) -> int | None:
    """The best window for an app name: its process (the Dock name) and its title,
    ranked as on Windows (desktop_shared.rank_window)."""
    cached = HWNDS.get(want) if min_rank == 1 else None
    if cached and (known := window_from_handle(cached)) is not None:
        # Named by its app ("TextEdit"): the window that app has in front now, not
        # the one it had when first asked. A window named itself stays that one.
        if known.App.lower() in (want, alias):
            now = _users_window(known.pid)
            if now is not None:
                cached = HWNDS[want] = _handle(known.pid, now)
        return cached
    fg = _front_pid()
    best: tuple[int, int, int] | None = None  # (rank, in front, handle)
    for pid, app in _apps().items():
        if _ours_pid(pid):
            continue  # Solomon's own windows, never the user's
        exe = app.lower()
        for i, win in enumerate(_ax_windows(pid)):
            title = str(_attr(win, "AXTitle") or "")
            if title == "Solomon":
                continue
            rank = rank_window(want, alias, exe, title.lower())
            if want == _shown_name(title, app).lower():
                rank = 4  # the name a read gave it ("Inbox - Google Chrome")
            score = (rank, int(pid == fg and i == 0))
            if rank >= min_rank and (best is None or score > best[:2]):
                best = (*score, _handle(pid, win))
    if best is None:
        return None
    if min_rank == 1:
        HWNDS[want] = best[2]
    return best[2]


_ACTIVATE = "on run argv\n tell application id (item 1 of argv) to activate\nend run"


def _activate_by_script(bundle: str | None) -> None:
    """macOS 14 ignores activateWithOptions_ from an app that isn't in front; an Apple
    Event asking the app to activate still works. The id goes in as an argument."""
    if not bundle:
        return
    try:
        subprocess.run(
            ["osascript", "-e", _ACTIVATE, bundle], capture_output=True, timeout=3
        )
    except (OSError, subprocess.SubprocessError):
        log.debug("Couldn't activate %s by AppleScript", bundle, exc_info=True)


def focus(h: Any) -> bool:
    """Bring the window's app to the front and the window on top of it."""
    entry = _HANDLES.get(h)
    if entry is None:
        return False
    pid, win = entry
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    if _front_pid() == pid and _attr(win, "AXMain") and not app.isHidden():
        return True  # already in front: no raise, no settling wait
    if app.isHidden():
        app.unhide()
    if _attr(win, "AXMinimized"):
        AX.AXUIElementSetAttributeValue(win, "AXMinimized", False)
    if _front_pid() != pid:
        # macOS 14 may ignore a background process's activate; an app told it is
        # frontmost through Accessibility takes it.
        AX.AXUIElementSetAttributeValue(_app_el(pid), "AXFrontmost", True)
        app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        _until(lambda: _front_pid() == pid, 0.1)
        if _front_pid() != pid:  # ignored from a background process: ask the app itself
            _activate_by_script(app.bundleIdentifier())
    AX.AXUIElementPerformAction(win, "AXRaise")
    AX.AXUIElementSetAttributeValue(win, "AXMain", True)
    # Keys pressed before the window is in front go to the one before it.
    _until(lambda: _front_pid() == pid and bool(_attr(win, "AXMain")), 0.15)
    return _front_pid() == pid


# -- reading a window ------------------------------------------------------------------

# AX role -> desktop_control's role names (UI Automation's, without "Control").
_ROLES = {
    "AXButton": "Button",
    "AXMenuButton": "Button",
    "AXDisclosureTriangle": "Button",
    "AXPopUpButton": "ComboBox",
    "AXComboBox": "ComboBox",
    "AXLink": "Hyperlink",
    "AXMenuItem": "MenuItem",
    "AXMenuBarItem": "MenuItem",
    "AXCheckBox": "CheckBox",
    "AXRadioButton": "RadioButton",
    "AXTextField": "Edit",
    "AXTextArea": "Edit",
    "AXSearchField": "Edit",
    "AXWebArea": "Document",
    "AXRow": "ListItem",
    "AXHeading": "Heading",
    "AXStaticText": "Text",
    "AXGroup": "Group",
    "AXImage": "Image",
}
_CLICKABLE = {
    "Button",
    "Hyperlink",
    "MenuItem",
    "TabItem",
    "ListItem",
    "CheckBox",
    "RadioButton",
    "TreeItem",
    "Edit",
    "ComboBox",
    "Document",
}
_READ_NAME = _CLICKABLE | {"Heading"}  # the kinds whose names are listed
_NAMED_BY_TEXT = _READ_NAME - {"Edit", "Document"}  # a link named by its text
_BASE = [
    "AXRole",
    "AXSubrole",
    "AXRoleDescription",
    "AXTitle",
    "AXDescription",
    "AXPosition",
    "AXSize",
    "AXChildren",
]
_MAX_ITEMS, _MAX_NODES, _MAX_DEPTH = 400, 3000, 60
# A page's role="dialog" / "alertdialog" (Gmail's New Message), a native sheet or
# dialog: listed by name, so a click that opens one is seen to have.
_DIALOG_SUBROLES = {
    "AXApplicationDialog",
    "AXApplicationAlertDialog",
    "AXDialog",
    "AXSystemDialog",
}
# Containers whose name says where a control is ("Toolbar", "Spam banner"): its path.
_PLACES = {
    "AXGroup",
    "AXList",
    "AXTable",
    "AXOutline",
    "AXScrollArea",
    "AXTabGroup",
    "AXSplitGroup",
}
_MEDIA = re.compile(r"video|audio", re.I)
# What Chrome adds to a tab's name and changes as it goes: not part of the name.
_TAB_NOISE = re.compile(r"\s+-\s+(Memory usage|Audio playing|Network)\b.*$")


def kind_of(role: str, subrole: str, parent: str, roledesc: str) -> str:
    """The role name for an AX element: a tab is a radio button in a tab group (or
    says "tab"), a row is a tree item in an outline (Finder's sidebar)."""
    if role == "AXRadioButton" and (
        subrole == "AXTabButton" or parent == "AXTabGroup" or roledesc == "tab"
    ):
        return "TabItem"
    if role == "AXRow" and parent == "AXOutline":
        return "TreeItem"
    if role == "AXTextField" and subrole == "AXSearchField":
        return "Edit"
    if role == "AXSheet" or subrole in _DIALOG_SUBROLES:
        return "Dialog"
    return _ROLES.get(role, "")


def name_of(kind: str, a: dict[str, Any]) -> str:
    """The name a person sees or a screen reader says. A text box's value is what
    is typed in it, never its name; static text's value is its text."""
    order = {
        "Edit": ("AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp"),
        "Text": ("AXValue",),
    }.get(kind, ("AXTitle", "AXDescription", "AXValue", "AXHelp"))
    for key in order:
        v = a.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


# What a control's AXValue says about it: a check box or switch is on or off, a tab
# or radio button is the selected one. A click that only flips this changed
# something, though no name did.
_ON_OFF = {"CheckBox"}
_SELECTED = {"RadioButton", "TabItem"}
_TOGGLE_SUBROLES = {"AXToggle", "AXSwitch"}


def state_of(el: Any, kind: str, subrole: str) -> str:
    """Read only for the kinds that have a state: a text box's AXValue (what is
    typed in it) is never asked for."""
    if kind not in _SELECTED | _ON_OFF and subrole not in _TOGGLE_SUBROLES:
        return ""
    value = _attr(el, "AXValue")
    if isinstance(value, str) or value is None:
        return ""
    if kind in _SELECTED:
        return "selected" if value == 1 else ""
    return {0: "off", 1: "on"}.get(int(value), "mixed")


def is_password(kind: str, subrole: str) -> bool:
    return kind == "Edit" and subrole == "AXSecureTextField"


def _place(role: str, kind: str, a: dict[str, Any], title: str = "") -> str:
    """This element's part of its children's path: a page, a toolbar, a dialog or a
    named container; "" for the unnamed wrappers a page adds and drops at will.
    A page is "Page", and a group named after the window (*title*) is nothing:
    both names change with an unread count."""
    if role == "AXWebArea":
        return "Page"
    if role == "AXToolbar":
        return "Toolbar"
    named = a.get("AXTitle") or a.get("AXDescription")
    label = " ".join(named.split())[:40] if isinstance(named, str) else ""
    if kind == "Dialog":
        return label or "Dialog"
    return label if role in _PLACES and label != title[:40] else ""


def _more(el: Any, kind: str, a: dict[str, Any]) -> None:
    """Read the name attributes the first read left out, only where needed: a text
    box's AXValue (its content) is never read."""
    if a.get("AXTitle") or a.get("AXDescription"):
        return
    keys = (
        ["AXPlaceholderValue", "AXHelp"]
        if kind == "Edit"
        else ["AXValue"]
        if kind == "Text"
        else ["AXValue", "AXHelp"]
    )
    a.update(_attrs(el, keys))


def _child_text(el: Any) -> str:
    """A nameless link, row or heading is named by the text inside it."""
    queue, seen = list(_attr(el, "AXChildren") or [])[:4], 0
    while queue and seen < 8:
        kid, seen = queue.pop(0), seen + 1
        a = _attrs(kid, ["AXRole", "AXTitle", "AXDescription", "AXValue", "AXChildren"])
        for key in ("AXTitle", "AXDescription") + (
            ("AXValue",) if a["AXRole"] == "AXStaticText" else ()
        ):
            if isinstance(a[key], str) and a[key].strip():
                return a[key].strip()
        queue += list(a["AXChildren"] or [])[:4]
    return ""


def _started(pid: int) -> float:
    try:
        return psutil.Process(pid).create_time()
    except psutil.Error:
        return 0.0


def _is_chromium(pid: int) -> bool:
    """A Chromium browser or an Electron app, which keep their web content's tree off
    until asked (Safari and native apps always have theirs)."""
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    if str(app.localizedName() or "").lower() in BROWSER_PROCS:
        return True
    url = app.bundleURL() if hasattr(app, "bundleURL") else None
    if url is None:
        return False
    frameworks = os.path.join(str(url.path()), "Contents", "Frameworks")
    try:
        return any(_CHROMIUM.match(name) for name in os.listdir(frameworks))
    except OSError:
        return False


def _web_ready(root: Any) -> bool:
    """Has the window's web page built its tree: a web area with something in it?"""
    queue, looked = [root], 0
    while queue and looked < 300:
        a = _attrs(queue.pop(0), ["AXRole", "AXChildren"])
        looked += 1
        kids = list(a["AXChildren"] or [])
        if a["AXRole"] == "AXWebArea":
            return bool(kids)
        queue += kids
    return False


def _web_on(win: _Win) -> None:
    """Ask a Chromium app, once per run of it, to build its pages' Accessibility tree,
    then wait until the window's page has (~2 s, the first read of Chrome only)."""
    pid = win.pid
    key = (pid, _started(pid))
    if key in _WEB_ON:
        return
    _WEB_ON.add(key)
    if not _is_chromium(pid):
        return
    app = _app_el(pid)
    # Electron reads AXManualAccessibility; Chrome only AXEnhancedUserInterface, and
    # says "not implemented" yet acts on it (chrome_browser_application_mac.mm).
    # Never set back to false: Chrome counts each true and false.
    for name in _WEB_SWITCHES:
        AX.AXUIElementSetAttributeValue(app, name, True)
    began = time.monotonic()
    while time.monotonic() - began < WEB_QUIET_S and not _web_ready(win.Element):
        time.sleep(WEB_POLL_S)
    log.info(
        "Asked pid %d to build its web pages' tree: %.1f s",
        pid,
        time.monotonic() - began,
    )


def read(win: _Win, unnamed: bool = False) -> list[_El]:  # noqa: PLR0912, PLR0915
    """The window's items, page first. *unnamed* also keeps clickable controls with no
    name (icon buttons) for the marks drawn on a screenshot."""
    _web_on(win)
    box = win.BoundingRectangle
    browser = win.ClassName in BROWSER_CLASSES
    els: list[_El] = []
    web: list[_El] = []  # a browser's web page: its links come before its toolbar
    stack: list[tuple[Any, bool, int, str, str]] = [(win.Element, False, 0, "", "")]
    shown: list[str] = []  # a browser page's text, to see what an action changed
    title = " ".join(str(_attr(win.Element, "AXTitle") or "").split())
    nodes = 0
    while stack and len(els) + len(web) < _MAX_ITEMS and nodes < _MAX_NODES:
        e, in_page, depth, parent, path = stack.pop()
        nodes += 1
        a = _attrs(e, _BASE)
        role, sub = str(a["AXRole"] or ""), str(a["AXSubrole"] or "")
        local = str(a["AXRoleDescription"] or "")
        r = _rect(a["AXPosition"], a["AXSize"])
        sized = bool(r and r[2] > r[0] and r[3] > r[1])
        cx, cy = ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2) if r else (0, 0)
        inside = box.left <= cx <= box.right and box.top <= cy <= box.bottom
        on_screen = sized and inside
        if (
            sized
            and r
            and (
                r[2] < box.left
                or r[0] > box.right
                or r[3] < box.top
                or r[1] > box.bottom
            )
        ):
            continue  # wholly outside the window (scrolled away): so is all inside it
        kind = kind_of(role, sub, parent, local)
        in_page = in_page or (kind == "Document" and on_screen)
        if in_page and browser and on_screen and role == "AXStaticText":
            text = _attr(e, "AXValue") if len(shown) < _MAX_TEXTS else None
            if isinstance(text, str) and text.strip():
                shown.append(" ".join(text.split())[:120])
        if kind in _READ_NAME:
            _more(e, kind, a)
        name = name_of(kind, a) if kind in _READ_NAME else ""
        if not name and on_screen and kind in _NAMED_BY_TEXT:
            name = _child_text(e)
        if kind == "TabItem":
            name = _TAB_NOISE.sub("", name)
        video = not name and kind == "Group" and bool(_MEDIA.search(local))
        if video:
            # A video has no name; clicking it plays or pauses (Facebook, YouTube).
            name = local[:1].upper() + local[1:]
        heading = kind == "Heading"
        dialog = kind == "Dialog"
        if dialog:
            name = _place(role, kind, a)
        if (
            (name or (unnamed and kind in _CLICKABLE))
            and on_screen
            and (kind in _CLICKABLE or heading or video or dialog)
            and not (browser and kind == "Document")
        ):
            el = _El(
                name,
                kind,
                cx,
                cy,
                is_password(kind, sub),
                r[2] - r[0] if r else 0,
                r[3] - r[1] if r else 0,
                path,
                state_of(e, kind, sub),
            )
            add_item(web if in_page else els, el, heading, nested=True)
            remember(el.name, el.x, el.y, e)  # to act on the element itself
        kids = a["AXChildren"] or []
        if kids and depth < _MAX_DEPTH:  # reversed onto the stack: page order
            here = _place(role, kind, a, title)
            inner = f"{path}/{here}".lstrip("/") if here else path
            stack += [
                (k, in_page, depth + 1, role, inner) for k in reversed(list(kids))
            ]
    if browser:
        _PAGE_TEXTS[win.NativeWindowHandle] = shown
    return web + els


# What a browser's page showed at its last read, by window handle.
_PAGE_TEXTS: dict[int, list[str]] = {}
_MAX_TEXTS = 400


def page_texts(win: _Win) -> list[str]:
    """The text a browser's page showed when it was last read: what an action is
    compared against, never listed for the model (the page can be long)."""
    return _PAGE_TEXTS.get(win.NativeWindowHandle, [])


def texts(win: _Win, limit: int = 15) -> list[str]:
    """Short text the window shows (Calculator's display, a dialog's message): the
    controls list only has things to click, so results would be invisible."""
    if win.ClassName in BROWSER_CLASSES:  # a browser page: the browser tools read it
        return []
    out: list[str] = []
    stack, nodes = [(win.Element, 0)], 0
    while stack and nodes <= 400 and len(out) < limit:
        e, depth = stack.pop()
        nodes += 1
        a = _attrs(e, ["AXRole", "AXValue", "AXChildren"])
        v = a["AXValue"]
        if a["AXRole"] == "AXStaticText" and isinstance(v, str):
            v = v.strip()
            if len(v) <= 120 and any(ch.isalnum() for ch in v) and v not in out:
                out.append(v)
        if depth < 15:
            stack += [(k, depth + 1) for k in reversed(list(a["AXChildren"] or []))]
    return out


def dialogs(win: _Win) -> set[str]:
    """Names of what is open over *win*: its sheets (a save or open panel slides
    down from the title bar) and the app's dialog windows."""
    out = set()
    for kid in _attr(win.Element, "AXChildren") or []:
        a = _attrs(kid, ["AXRole", "AXTitle", "AXDescription"])
        if a["AXRole"] == "AXSheet":
            out.add(str(a["AXTitle"] or a["AXDescription"] or "Sheet"))
    for other in _ax_windows(win.pid):
        a = _attrs(other, ["AXSubrole", "AXTitle"])
        if a["AXSubrole"] in ("AXDialog", "AXSystemDialog"):
            out.add(str(a["AXTitle"] or "Dialog"))
    return out


class _Focused:
    """The focused control, with UI Automation's attribute names."""

    def __init__(  # noqa: PLR0913
        self,
        kind: str,
        name: str,
        password: bool,
        rect: tuple[int, int, int, int],
        value: str | None = None,
    ) -> None:
        self.ControlTypeName = f"{kind or 'Custom'}Control"
        self.Name, self.IsPassword = name, password
        self.BoundingRectangle = _Rect(rect)
        self.Value = value  # a text box's content, read back after typing
        self.Multiline = False  # a text area: a line break is a new line there
        self.pid: int | None = None  # the app it is in


def focused() -> _Focused | None:
    el = _attr(AX.AXUIElementCreateSystemWide(), "AXFocusedUIElement")
    if el is None:
        return None
    a = _attrs(el, _BASE)
    sub = str(a["AXSubrole"] or "")
    kind = kind_of(str(a["AXRole"] or ""), sub, "", str(a["AXRoleDescription"] or ""))
    _more(el, kind, a)
    rect = _rect(a["AXPosition"], a["AXSize"]) or (0, 0, 0, 0)
    password = is_password(kind, sub)
    value = None
    if kind == "Edit" and not password:
        v = _attr(el, "AXValue")
        value = v[-200:] if isinstance(v, str) else None
    out = _Focused(kind, name_of(kind, a), password, rect, value)
    out.Multiline = a["AXRole"] == "AXTextArea"
    out.pid = _pid_of(el)
    return out


def window_titles(win: _Win) -> list[str]:
    """The titles of every window *win*'s app has open (a new one is a change)."""
    return [str(_attr(w, "AXTitle") or "") for w in _ax_windows(win.pid)]
