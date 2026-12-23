"""The macOS side of the Solomon desktop app (solomon_desktop.py holds the rest).

- Open at login: a LaunchAgent in ~/Library/LaunchAgents.
- One copy only: an flock on a file in Solomon's home.
- The HUD: an app window (``--app=``) in Chrome, Edge or Brave, else the default
  browser. Finding, raising and moving it uses the Accessibility API, so it needs
  the Accessibility permission; without it Solomon can still open the HUD.
- The orb and Pilot's pill: Tk windows, which this module pins above other apps,
  on every Space, and (for the pill) lets clicks fall through.

Only imported on macOS; every PyObjC import is inside a function, so importing
this module costs nothing and the tests can stub each part.
"""

from __future__ import annotations

import fcntl
import logging
import os
import plistlib
import subprocess
from pathlib import Path
from typing import Any

from solomon.core.paths import app_bundle, permission_name

log = logging.getLogger("solomon.desktop")

LABEL = "com.solomon.desktop"
HUD_TITLE = "Solomon"
# Chromium browsers that open a bare app window with --app=URL, in order of preference.
APP_BROWSERS = (
    ("Google Chrome", "com.google.Chrome"),
    ("Microsoft Edge", "com.microsoft.edgemac"),
    ("Brave Browser", "com.brave.Browser"),
)
# Where else the HUD may be: the default browser when none of the above is installed.
OTHER_BROWSERS = (
    "com.apple.Safari",
    "org.mozilla.firefox",
    "company.thebrowser.Browser",
)
# launchd starts jobs with a bare PATH; node (for the HUD) is in one of these.
TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")


# -- open at login -------------------------------------------------------------


def launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launch_agent(python: Path, root: Path, log_file: Path) -> dict[str, Any]:
    """The LaunchAgent that starts Solomon at login: through Solomon.app when this
    copy runs from it (the permissions are the app's), else with Python."""
    app = app_bundle()
    program = (
        [str(app / "Contents" / "MacOS" / "Solomon"), "--at-login"]
        if app
        else [str(python), "-m", "solomon.solomon_desktop"]
    )
    return {
        "Label": LABEL,
        "ProgramArguments": program,
        # Login Items then lists it as Solomon, not as an unnamed program.
        **({"AssociatedBundleIdentifiers": [LABEL]} if app else {}),
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        # Started again after a crash, never after Quit (which exits with 0).
        "KeepAlive": {"SuccessfulExit": False},
        "ProcessType": "Interactive",  # a UI app: no background throttling
        "EnvironmentVariables": {
            "PATH": os.pathsep.join(
                [*TOOL_DIRS, "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
            )
        },
        "StandardOutPath": str(log_file),
        "StandardErrorPath": str(log_file),
    }


def set_autostart(on: bool, python: Path, root: Path, log_file: Path) -> None:
    """Write or remove the LaunchAgent. launchd reads the folder at login, so the
    file alone is enough; the copy running now is not started a second time."""
    path = launch_agent_path()
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(launch_agent(python, root, log_file)))
        log.info("Open at login: on (%s)", path)
        return
    path.unlink(missing_ok=True)
    # Unload it too, unless launchd started this very copy: booting that job out
    # would stop the app the user is clicking in.
    if os.environ.get("XPC_SERVICE_NAME") != LABEL:
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"],
            capture_output=True,
            check=False,
        )
    log.info("Open at login: off")


def autostart_on() -> bool:
    try:
        return plistlib.loads(launch_agent_path().read_bytes()).get("Label") == LABEL
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False


# -- one copy only -------------------------------------------------------------


def single_instance(lock_file: Path) -> int | None:
    """Hold an exclusive lock for the life of the process. None: another copy has it."""
    fd = os.open(lock_file, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd  # never closed: the lock goes when the process does


def tool_path(path: str) -> str:
    """PATH with the usual node/npm folders added (launchd gives a bare one)."""
    parts = path.split(os.pathsep) if path else []
    extra = [d for d in TOOL_DIRS if d not in parts and Path(d).is_dir()]
    return os.pathsep.join(parts + extra)


# -- the HUD window ------------------------------------------------------------


def _app_dirs() -> list[Path]:
    return [Path("/Applications"), Path.home() / "Applications"]


def hud_browser() -> str | None:
    """The first installed browser that opens app windows, or None (use the default)."""
    for name, _bundle in APP_BROWSERS:
        if any((d / f"{name}.app").is_dir() for d in _app_dirs()):
            return name
    return None


def hud_command(url: str) -> list[str] | None:
    """How to open the HUD as its own window: ``open -na`` starts the browser if it is
    closed and hands --app to the running one if it is open. None: no such browser."""
    browser = hud_browser()
    if browser is None:
        return None
    return ["open", "-na", browser, "--args", f"--app={url}", "--window-size=1280,820"]


_WARNED: set[str] = set()


def _trusted() -> bool:
    """Whether this process may use the Accessibility API (System Settings >
    Privacy & Security > Accessibility). Logged once when it may not."""
    try:
        import ApplicationServices as AS
    except ImportError:
        if "ax" not in _WARNED:
            _WARNED.add("ax")
            log.warning(
                "pyobjc-framework-ApplicationServices is missing: "
                "the HUD window can't be raised or floated"
            )
        return False
    if AS.AXIsProcessTrusted():
        return True
    if "trust" not in _WARNED:
        _WARNED.add("trust")
        log.warning(
            "No Accessibility permission: Solomon opens the HUD but can't bring back "
            "or float the one already open. Allow %s in System Settings > "
            "Privacy & Security > Accessibility.",
            permission_name(),
        )
    return False


def _browser_pids() -> list[int]:
    from AppKit import NSWorkspace

    ids = {b for _n, b in APP_BROWSERS} | set(OTHER_BROWSERS)
    return [
        app.processIdentifier()
        for app in NSWorkspace.sharedWorkspace().runningApplications()
        if app.bundleIdentifier() in ids
    ]


def _ax(element, attribute: str):  # noqa: ANN001, ANN202
    import ApplicationServices as AS

    err, value = AS.AXUIElementCopyAttributeValue(element, attribute, None)
    return value if err == 0 else None


def hud_window() -> tuple[int, Any] | None:
    """(browser pid, its AX window) of the open HUD, a window titled just "Solomon"."""
    if not _trusted():
        return None
    import ApplicationServices as AS

    for pid in _browser_pids():
        app = AS.AXUIElementCreateApplication(pid)
        for win in _ax(app, AS.kAXWindowsAttribute) or []:
            if _ax(win, AS.kAXTitleAttribute) == HUD_TITLE:
                return pid, win
    return None


def close_hud_windows() -> int:
    """Close every open HUD window (Solomon is quitting); how many were closed."""
    if not _trusted():
        return 0
    import ApplicationServices as AS

    closed = 0
    for pid in _browser_pids():
        app = AS.AXUIElementCreateApplication(pid)
        for win in _ax(app, AS.kAXWindowsAttribute) or []:
            button = _ax(win, AS.kAXCloseButtonAttribute)
            if _ax(win, AS.kAXTitleAttribute) == HUD_TITLE and button is not None:
                AS.AXUIElementPerformAction(button, AS.kAXPressAction)
                closed += 1
    return closed


def raise_window(found: tuple[int, Any]) -> None:
    import ApplicationServices as AS
    from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication

    pid, win = found
    if _ax(win, AS.kAXMinimizedAttribute):
        AS.AXUIElementSetAttributeValue(win, AS.kAXMinimizedAttribute, False)
    AS.AXUIElementPerformAction(win, AS.kAXRaiseAction)
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is not None:
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)


def _frame(win) -> tuple[float, float, float, float] | None:  # noqa: ANN001
    import ApplicationServices as AS

    pos, size = _ax(win, AS.kAXPositionAttribute), _ax(win, AS.kAXSizeAttribute)
    if pos is None or size is None:
        return None
    _, p = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
    _, s = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
    return p.x, p.y, s.width, s.height


def _move(win, x: float, y: float, w: float, h: float) -> None:  # noqa: ANN001
    import ApplicationServices as AS
    from Quartz import CGPoint, CGSize

    point = AS.AXValueCreate(AS.kAXValueCGPointType, CGPoint(x, y))
    size = AS.AXValueCreate(AS.kAXValueCGSizeType, CGSize(w, h))
    AS.AXUIElementSetAttributeValue(win, AS.kAXSizeAttribute, size)
    AS.AXUIElementSetAttributeValue(win, AS.kAXPositionAttribute, point)


def mini_frame(
    visible: tuple[float, float, float, float], full_h: float
) -> tuple[float, ...]:
    """The floated HUD: 400 x 290 points, 16 from the bottom-right of the usable screen.
    ``visible`` is NSScreen.visibleFrame (origin bottom-left); AX wants top-left."""
    vx, vy, vw, vh = visible
    w, h = 400.0, 290.0
    top = full_h - (vy + vh)  # the visible frame's top edge, in top-left coordinates
    return vx + vw - w - 16, top + vh - h - 16, w, h


_SAVED: list[float] = []  # where the HUD was before it floated


def float_hud(on: bool) -> None:
    """Vision mode: shrink the HUD to a small window in the bottom-right corner, then
    put it back. macOS lets no app keep another app's window above the rest, so it is
    not always-on-top: it is raised once when it floats."""
    if on == bool(_SAVED):
        return
    found = hud_window()
    if found is None:
        return
    _pid, win = found
    if on:
        from AppKit import NSScreen

        before = _frame(win)
        screen = NSScreen.mainScreen()
        if before is None or screen is None:
            return
        v, f = screen.visibleFrame(), screen.frame()
        _SAVED[:] = before
        _move(
            win,
            *mini_frame(
                (v.origin.x, v.origin.y, v.size.width, v.size.height), f.size.height
            ),
        )
        raise_window(found)
    else:
        _move(win, *_SAVED)
        _SAVED.clear()


# -- the orb and the pill ------------------------------------------------------


def accessory_app() -> None:
    """A menu-bar app: no Dock icon and no app menu (call once Tk has made NSApp)."""
    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory

    NSApplication.sharedApplication().setActivationPolicy_(
        NSApplicationActivationPolicyAccessory
    )


def desktop_bounds() -> tuple[int, int, int, int]:
    """Every screen together as (x, y, w, h) in Tk's coordinates (top-left of the
    main screen is 0, 0), so the orb can be kept on a screen that exists."""
    from AppKit import NSScreen

    screens = list(NSScreen.screens())
    if not screens:
        return 0, 0, 1440, 900
    main_h = screens[0].frame().size.height
    boxes = []
    for s in screens:
        f = s.frame()
        top = main_h - (f.origin.y + f.size.height)
        boxes.append((f.origin.x, top, f.origin.x + f.size.width, top + f.size.height))
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return round(x0), round(y0), round(x1 - x0), round(y1 - y0)
