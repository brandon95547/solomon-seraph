"""macOS system controls for the assistant tools: volume and media keys,
brightness, lock, power and the clipboard (assistant_tools does these with
user32, WMI and PowerShell on Windows).

- Volume and mute: AppleScript's ``set volume`` (no permission needed).
- Play/pause, next, previous: the keyboard's media keys, posted as system
  events, so they reach whichever app is playing (needs the Accessibility
  permission, like Pilot).
- Brightness: the built-in display's DisplayServices call (an external
  monitor usually refuses, as on Windows).
- Lock: the login framework's lock-screen call, else the display sleeps.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess

log = logging.getLogger(__name__)

# NX_KEYTYPE_* from IOKit's ev_keymap.h
MEDIA_KEYS = {"play_pause": 16, "next": 17, "previous": 18}
_DISPLAY_SERVICES = (
    "/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices"
)
_CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_LOGIN = "/System/Library/PrivateFrameworks/login.framework/Versions/Current/login"


def _osascript(script: str, *args: str) -> str:
    """Run an AppleScript, its values passed as arguments (``on run argv``)."""
    r = subprocess.run(
        ["osascript", "-e", script, *args],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return r.stdout.strip()


def volume() -> int:
    return int(_osascript("output volume of (get volume settings)") or 0)


def set_volume(level: int) -> int:
    level = max(0, min(int(level), 100))
    _osascript(
        "on run argv\nset volume output volume (item 1 of argv as integer)\nend run",
        str(level),
    )
    return level


def toggle_mute() -> bool:
    """Mute or unmute; True when it is now muted."""
    out = _osascript(
        "set m to not (output muted of (get volume settings))\n"
        "set volume output muted m\nreturn m"
    )
    return out == "true"


def media_key(action: str) -> None:
    """Press and release a media key, as the keyboard's own key does."""
    from AppKit import NSEvent
    from Quartz import CGEventPost, kCGHIDEventTap

    code = MEDIA_KEYS[action]
    for down in (True, False):
        flags = 0xA00 if down else 0xB00  # NX_KEYDOWN / NX_KEYUP in the high byte
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(  # noqa: E501
            14,  # NSEventTypeSystemDefined
            (0, 0),
            flags,
            0,
            0,
            None,
            8,  # NX_SUBTYPE_AUX_CONTROL_BUTTONS
            (code << 16) | ((0xA if down else 0xB) << 8),
            -1,
        )
        CGEventPost(kCGHIDEventTap, event.CGEvent())


def media(action: str, level: object = None) -> str:
    """The media_control tool on a Mac: the same actions and answers as on Windows."""
    if action == "set_volume":
        return f"Volume set to {set_volume(int(level or 0))}%."
    if action in ("volume_up", "volume_down"):
        step = 10 if action == "volume_up" else -10
        set_volume(volume() + step)
        return f"Volume {'up' if step > 0 else 'down'} 10%."
    if action == "mute":
        return "Muted." if toggle_mute() else "Unmuted."
    if action == "stop":  # a Mac keyboard has no stop key
        action = "play_pause"
    if action in MEDIA_KEYS:
        media_key(action)
        return f"Done: {action.replace('_', ' ')}."
    return f"Unknown media action {action}."


def set_brightness(level: int) -> bool:
    """Set the built-in display's brightness (0-100). False: this display refuses."""
    try:
        ds = ctypes.CDLL(_DISPLAY_SERVICES)
        cg = ctypes.CDLL(_CORE_GRAPHICS)
    except OSError:
        return False
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    ds.DisplayServicesSetBrightness.restype = ctypes.c_int
    value = max(0, min(int(level), 100)) / 100
    return ds.DisplayServicesSetBrightness(cg.CGMainDisplayID(), value) == 0


def lock() -> None:
    """Lock the screen now (the Control-Command-Q lock)."""
    try:
        ctypes.CDLL(_LOGIN).SACLockScreenImmediate()
    except (OSError, AttributeError):
        log.warning("No lock-screen call; putting the display to sleep instead")
        subprocess.run(["pmset", "displaysleepnow"], check=False, timeout=10)


def power_command(action: str) -> list[str]:
    """Sleep, restart or shut down. Restart and shut down ask open apps to quit
    first, as the Apple menu does, so unsaved work gets its save prompt."""
    if action == "sleep":
        return ["pmset", "sleepnow"]
    verb = {"restart": "restart", "shut down": "shut down"}[action]
    return ["osascript", "-e", f'tell application "System Events" to {verb}']


def clipboard() -> str:
    r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10)
    return (r.stdout or "").strip()


def set_clipboard(text: str) -> None:
    """Put *text* on the clipboard."""
    subprocess.run(["pbcopy"], input=text.encode(), check=True, timeout=5)
