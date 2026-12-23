"""Load desktop_control with the Mac's APIs faked.

`load_desktop(monkeypatch, "darwin")` gives a fresh desktop_control on the macOS
backend, PyObjC (AppKit, ApplicationServices, Quartz, CoreFoundation) replaced by
the small fakes below: an Accessibility tree built from `Node`s and a list of the
Quartz events posted. The real modules come back after the test, so other tests
see this machine's own import result.
"""

from __future__ import annotations

import importlib
import sys
import types
from types import SimpleNamespace as NS
from typing import Any

import psutil  # noqa: F401 - imported for this OS before sys.platform is faked
import pytest

import solomon.server
import solomon.server.desktop_shared  # noqa: F401 - likewise

_MODULES = (
    "solomon.server.desktop_control",
    "solomon.server.desktop_mac",
    "solomon.server.desktop_mac_act",
    "solomon.server.desktop_mac_ax",
    "solomon.server.desktop_mac_hit",
    "solomon.server.desktop_mac_input",
    "solomon.server.desktop_mac_menus",
    "solomon.server.desktop_mac_ocr",
)
NO_VALUE = -25212  # kAXErrorNoValue
POINT, SIZE, RANGE, AX_ERROR = 1, 2, 4, 5


class AXValueRef:  # noqa: D101 - named like PyObjC's, which desktop_mac checks
    def __init__(self, kind: int, value: Any = None) -> None:
        self.kind, self.value = kind, value


def frame(x: int, y: int, w: int, h: int) -> dict[str, AXValueRef]:
    return {
        "AXPosition": AXValueRef(POINT, NS(x=x, y=y)),
        "AXSize": AXValueRef(SIZE, NS(width=w, height=h)),
    }


TEXT = "public.utf8-plain-text"


class PasteboardItem:
    """NSPasteboardItem: one clipboard item in each form (type) it was put there in."""

    def __init__(self, forms: dict[str, Any] | None = None) -> None:
        self.forms = dict(forms or {})

    def types(self) -> list[str]:
        return list(self.forms)

    def dataForType_(self, kind: str) -> Any:
        return self.forms.get(kind)

    def setData_forType_(self, data: Any, kind: str) -> bool:
        self.forms[kind] = data
        return True


class Pasteboard:
    """NSPasteboard.generalPasteboard(): the user's clipboard."""

    def __init__(self) -> None:
        self.items: list[PasteboardItem] = []
        self.writes = 0

    def pasteboardItems(self) -> list[PasteboardItem]:
        return list(self.items)

    def clearContents(self) -> int:
        self.items = []
        return 0

    def setString_forType_(self, text: str, kind: str) -> bool:
        self.items = [PasteboardItem({kind: text})]
        self.writes += 1
        return True

    def writeObjects_(self, items: list[PasteboardItem]) -> bool:
        self.items = list(items)
        self.writes += 1
        return True

    def text(self) -> str | None:
        return next((i.forms[TEXT] for i in self.items if TEXT in i.forms), None)


class Node:
    """An AXUIElement: its attributes, its children and the app (pid) it is in."""

    def __init__(self, role: str, rect=None, kids=(), pid: int = 0, **attrs) -> None:  # noqa: ANN001
        self.pid = pid
        self.attrs: dict[str, Any] = {"AXRole": role, **attrs}
        if rect:
            self.attrs.update(frame(*rect))
        self.attrs["AXChildren"] = list(kids)
        self.reads: list[str] = []

    def __repr__(self) -> str:
        return f"Node({self.attrs['AXRole']}, {self.attrs.get('AXTitle')!r})"


class Mac:
    """The faked Mac: its apps, the Accessibility grant and what was posted."""

    def __init__(self) -> None:
        self.trusted = True
        self.prompts: list[bool] = []
        self.screen_ok = True
        self.apps: dict[int, tuple[str, Node]] = {}  # pid -> (name, app element)
        self.front_pid: int | None = None
        # What the system-wide focused app says; macOS lets it go stale in a process
        # without a main run loop. None: it tells the truth.
        self.stale_front: int | None = None
        self.ignores_activate = False  # macOS 14 ignoring a background app's activate
        self.scripted: list[str] = []  # bundle ids asked to activate by AppleScript
        self.focused: Node | None = None
        self.posted: list[dict[str, Any]] = []
        self.set: list[tuple[Node, str, Any]] = []
        self.actions: list[tuple[Node, str]] = []
        self.esc_held = False
        self.mouse = (10, 20)
        self.board = Pasteboard()
        self.screen_text: list[tuple[str, tuple]] = []  # what Vision reads
        self.pictures: list[int] = []  # windows pictured
        self.recognized: list[tuple[Any, Any]] = []  # (picture, level) read
        self.pastes = True  # the front app takes Cmd+V

    def add_app(self, pid: int, name: str, *windows: Node) -> Node:
        for w in windows:
            self._own(w, pid)
        app = Node("AXApplication", pid=pid, AXWindows=list(windows), AXTitle=name)
        app.attrs["AXFocusedWindow"] = windows[0] if windows else None
        self.apps[pid] = (name, app)
        return app

    def _own(self, node: Node, pid: int) -> None:
        node.pid = pid
        for kid in node.attrs.get("AXChildren", []):
            kid.attrs["AXParent"] = node
            self._own(kid, pid)

    # -- ApplicationServices ----------------------------------------------------
    def copy(self, el: Node, name: str, _out: Any) -> tuple[int, Any]:
        el.reads.append(name)
        if el is self.system:
            if name == "AXFocusedApplication":
                pid = self.front_pid if self.stale_front is None else self.stale_front
                app = self.apps.get(pid)
                return (0, app[1]) if app else (NO_VALUE, None)
            if name == "AXFocusedUIElement":
                return (0, self.focused) if self.focused else (NO_VALUE, None)
        if name == "AXFrontmost" and el.attrs.get("AXRole") == "AXApplication":
            return 0, el.pid == self.front_pid  # asked of the app: always current
        if name not in el.attrs or el.attrs[name] is None:
            return NO_VALUE, None
        return 0, el.attrs[name]

    def copy_many(self, el: Node, names: list[str], _opts: int, _out: Any) -> tuple:
        vals = []
        for n in names:
            err, v = self.copy(el, n, None)
            vals.append(v if err == 0 else AXValueRef(AX_ERROR))
        return 0, vals

    def at_position(self, app: Node, x: int, y: int, _out: Any) -> tuple[int, Any]:
        """The app's deepest element whose frame holds the point; of two that
        overlap, the later one (drawn on top)."""

        def holds(n: Node) -> bool:
            if "AXPosition" not in n.attrs:
                return False
            p, size = n.attrs["AXPosition"].value, n.attrs["AXSize"].value
            return p.x <= x < p.x + size.width and p.y <= y < p.y + size.height

        def deepest(n: Node) -> Node | None:
            for kid in reversed(n.attrs.get("AXChildren", [])):
                if (hit := deepest(kid)) is not None:
                    return hit
            return n if holds(n) else None

        for win in app.attrs.get("AXWindows") or []:
            if (hit := deepest(win)) is not None:
                return 0, hit
        return NO_VALUE, None

    def window_list(self) -> list[dict[str, Any]]:
        """The window server's list: every app's windows, numbered, with frames."""
        out = []
        for pid, (name, app) in self.apps.items():
            for win in app.attrs.get("AXWindows") or [None]:
                info = {
                    "kCGWindowLayer": 0,
                    "kCGWindowOwnerPID": pid,
                    "kCGWindowOwnerName": name,
                    "kCGWindowNumber": id(win),
                }
                if win is not None and "AXPosition" in win.attrs:
                    p, size = win.attrs["AXPosition"].value, win.attrs["AXSize"].value
                    info["kCGWindowBounds"] = {
                        "X": p.x,
                        "Y": p.y,
                        "Width": size.width,
                        "Height": size.height,
                    }
                out.append(info)
        return out

    def vision(self) -> types.ModuleType:
        """Apple's Vision: its text recognizer reads `self.screen_text`, lines of
        (text, (x, y, w, h) normalized with the origin bottom-left)."""
        mac = self

        class Candidate:
            def __init__(self, text: str, box: tuple) -> None:
                self.text, self.box = text, box

            def string(self) -> str:
                return self.text

            def confidence(self) -> float:
                return 0.9

            def boundingBoxForRange_error_(self, rng: tuple, _err: Any) -> tuple:
                x, y, w, h = self.box
                start, length = rng
                per = w / max(len(self.text), 1)
                part = (x + start * per, y, length * per, h)
                return NS(boundingBox=lambda: _box(part)), None

        def _box(b: tuple) -> NS:
            return NS(origin=NS(x=b[0], y=b[1]), size=NS(width=b[2], height=b[3]))

        class Request:
            def __init__(self) -> None:
                self.found: list[Any] = []
                self.level = None

            def setRecognitionLevel_(self, level: int) -> None:
                self.level = level

            def setUsesLanguageCorrection_(self, on: bool) -> None:
                pass

            def results(self) -> list[Any]:
                return self.found

        class Handler:
            def __init__(self, picture: Any) -> None:
                self.picture = picture

            def performRequests_error_(self, requests: list, _err: Any) -> tuple:
                mac.recognized.append((self.picture, requests[0].level))
                for r in requests:
                    r.found = [
                        NS(
                            topCandidates_=lambda n, c=Candidate(t, b): [c],
                            boundingBox=lambda b=b: _box(b),
                        )
                        for t, b in mac.screen_text
                    ]
                return True, None

        v = types.ModuleType("Vision")
        v.VNRequestTextRecognitionLevelFast = 1
        v.VNRecognizeTextRequest = NS(alloc=lambda: NS(init=Request))
        v.VNImageRequestHandler = NS(
            alloc=lambda: NS(initWithCGImage_options_=lambda p, o: Handler(p))
        )
        return v

    def set_attr(self, el: Node, name: str, value: Any) -> int:
        """An attribute set: recorded, and taken as a Cocoa control takes it, unless
        the element lists it in "AXIgnores" (a web page's script keeps its own)."""
        self.set.append((el, name, value))
        if name in el.attrs.get("AXIgnores", ()):
            return 0
        if name == "AXFocused" and value:
            self.focused = el
        if name == "AXSelectedText":
            self._insert(el, value)
            return 0
        el.attrs[name] = value
        return 0

    def _insert(self, el: Node, text: str) -> None:
        """Text typed or pasted where *el*'s caret is (its selection replaced)."""
        old = el.attrs.get("AXValue") or ""
        start, length = el.attrs.get(
            "AXSelectedTextRange", AXValueRef(RANGE, (len(old), 0))
        ).value
        el.attrs["AXValue"] = old[:start] + text + old[start + length :]
        caret = (start + len(text), 0)
        el.attrs["AXSelectedTextRange"] = AXValueRef(RANGE, caret)

    def post(self, ev: dict[str, Any]) -> None:
        """A posted event; Cmd+V pastes the clipboard's text into the focused field."""
        self.posted.append(ev)
        paste = ev.get("key") == 9 and ev.get("down") and ev.get("flags", 0) & 1 << 20
        if paste and self.focused is not None and self.pastes:
            text = self.board.text()
            if text is not None:
                self._insert(self.focused, text)

    def perform(self, el: Node, action: str) -> int:
        """An action on an element: recorded, then its "AXOn<action>" hook runs (the
        app's response); "AXFails" lists actions the app refuses."""
        self.actions.append((el, action))
        if action in el.attrs.get("AXFails", ()):
            return -25205  # kAXErrorActionUnsupported
        hook = el.attrs.get(f"AXOn{action.removeprefix('AX')}")
        if hook:
            hook()
        return 0

    def modules(self) -> dict[str, types.ModuleType]:
        self.system = Node("AXSystemWide")
        ax = types.ModuleType("ApplicationServices")
        ax.AXUIElementCopyAttributeValue = self.copy
        ax.AXUIElementCopyMultipleAttributeValues = self.copy_many
        ax.AXUIElementCreateApplication = lambda pid: self.apps[pid][1]
        ax.AXUIElementCreateSystemWide = lambda: self.system
        ax.AXUIElementSetMessagingTimeout = lambda el, s: 0
        ax.AXUIElementGetPid = lambda el, _out: (0, el.pid)
        ax.AXUIElementSetAttributeValue = self.set_attr
        ax.AXUIElementIsAttributeSettable = lambda el, n, _out: (
            0,
            n not in el.attrs.get("AXReadOnly", ()),
        )
        ax.AXValueCreate = lambda kind, v: AXValueRef(kind, tuple(v))
        ax.kAXValueCFRangeType = RANGE
        ax.AXUIElementCopyElementAtPosition = self.at_position
        ax.AXUIElementPerformAction = self.perform
        ax.AXUIElementCopyActionNames = lambda el, _out: (
            0,
            list(el.attrs.get("AXActions", [])),
        )
        ax.AXValueGetType = lambda v: v.kind
        ax.AXValueGetValue = lambda v, kind, _out: (v.kind == kind, v.value)
        ax.kAXValueCGPointType, ax.kAXValueCGSizeType = POINT, SIZE
        ax.kAXValueAXErrorType = AX_ERROR
        ax.kAXTrustedCheckOptionPrompt = "AXTrustedCheckOptionPrompt"

        def trusted(opts: dict) -> bool:
            self.prompts.append(opts["AXTrustedCheckOptionPrompt"])
            return self.trusted

        ax.AXIsProcessTrustedWithOptions = trusted

        q = types.ModuleType("Quartz")
        # Quartz's constants: their own names are distinct enough for the fakes.
        for name in (
            "kCGEventMouseMoved kCGEventLeftMouseDown kCGEventLeftMouseUp "
            "kCGEventRightMouseDown kCGEventRightMouseUp kCGMouseButtonLeft "
            "kCGMouseButtonRight kCGMouseEventClickState kCGNullWindowID "
            "kCGEventSourceStateHIDSystemState"
        ).split():
            setattr(q, name, name)
        q.kCGHIDEventTap = 0
        q.kCGWindowListOptionAll = 0
        q.kCGWindowListExcludeDesktopElements = 16
        q.kCGWindowListOptionOnScreenOnly = 1
        q.kCGWindowListOptionIncludingWindow = 8
        q.kCGWindowImageBoundsIgnoreFraming = 1
        q.CGRectNull = None
        q.CGWindowListCopyWindowInfo = lambda opts, wid: self.window_list()
        q.CGWindowListCreateImage = lambda rect, opts, number, image_opts: (
            self.pictures.append(number) or ("picture", number)
        )
        q.CGEventCreateKeyboardEvent = lambda src, code, down: {
            "key": code,
            "down": down,
        }
        q.CGEventCreateMouseEvent = lambda src, kind, pt, button: {
            "mouse": kind,
            "at": tuple(pt),
        }
        q.CGEventSetFlags = lambda ev, flags: ev.update(flags=flags)
        q.CGEventKeyboardSetUnicodeString = lambda ev, n, s: ev.update(text=s, n=n)
        q.CGEventSetIntegerValueField = lambda ev, field, v: ev.update(clicks=v)
        q.CGEventPost = lambda tap, ev: self.post(ev)
        q.CGEventCreate = lambda src: None
        q.CGEventGetLocation = lambda ev: NS(x=self.mouse[0], y=self.mouse[1])
        q.CGEventSourceKeyState = lambda state, code: self.esc_held and code == 53
        q.CGMainDisplayID = lambda: 1
        q.CGDisplayBounds = lambda d: NS(size=NS(width=1440, height=900))
        q.CGPreflightScreenCaptureAccess = lambda: self.screen_ok
        q.CGRequestScreenCaptureAccess = lambda: self.prompts.append("screen")

        appkit = types.ModuleType("AppKit")
        appkit.NSApplicationActivateIgnoringOtherApps = 2

        def running(pid: int) -> Any:
            if pid not in self.apps:
                return None

            def activate(_opts: int) -> bool:
                if not self.ignores_activate:
                    self.front_pid = pid
                return True

            return NS(
                processIdentifier=lambda: pid,
                bundleIdentifier=lambda: f"test.{self.apps[pid][0].lower()}",
                activationPolicy=lambda: 0,
                localizedName=lambda: self.apps[pid][0],
                isHidden=lambda: False,
                unhide=lambda: None,
                activateWithOptions_=activate,
            )

        appkit.NSRunningApplication = NS(
            runningApplicationWithProcessIdentifier_=running
        )
        appkit.NSApplicationActivationPolicyRegular = 0
        appkit.NSWorkspace = NS(
            sharedWorkspace=lambda: NS(
                frontmostApplication=lambda: None,
                runningApplications=lambda: [running(p) for p in self.apps],
            )
        )
        appkit.NSPasteboard = NS(generalPasteboard=lambda: self.board)
        appkit.NSPasteboardItem = NS(alloc=lambda: NS(init=PasteboardItem))
        appkit.NSPasteboardTypeString = TEXT
        cf = types.ModuleType("CoreFoundation")
        cf.CFHash = id
        cf.CFEqual = lambda a, b: a is b
        return {
            "Vision": self.vision(),
            "ApplicationServices": ax,
            "Quartz": q,
            "AppKit": appkit,
            "CoreFoundation": cf,
        }


def load_desktop(monkeypatch: pytest.MonkeyPatch, platform: str = "darwin") -> Any:
    """A fresh desktop_control on the fake Mac, which is its `.mac`."""
    monkeypatch.setattr(sys, "platform", platform)
    for name in _MODULES:  # recorded now, so the test's copies go away after it
        monkeypatch.setitem(sys.modules, name, None)
        del sys.modules[name]
        # The package attribute too: the import below sets it, the undo restores it.
        attr = name.rsplit(".", 1)[1]
        monkeypatch.setattr(solomon.server, attr, None, raising=False)
    mac = Mac()
    for name, module in mac.modules().items():
        monkeypatch.setitem(sys.modules, name, module)
    d = importlib.import_module("solomon.server.desktop_control")
    d.mac = mac
    monkeypatch.setattr(d._os, "WEB_QUIET_S", 0.0)  # no real wait for Chrome's tree
    # no real second process asked about this Mac's permissions
    monkeypatch.setattr(d._os, "_on_since_start", lambda which: False)
    return d
