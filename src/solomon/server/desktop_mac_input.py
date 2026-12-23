"""Real keys and mouse clicks on a Mac, as Quartz events (desktop_mac's input half).

Events are posted at the HID level (kCGHIDEventTap), where a person's own input
enters, so every app takes them as typed or clicked. macOS only delivers them
from a process granted Accessibility.
"""

from __future__ import annotations

import time

import Quartz

# -- keys --------------------------------------------------------------------------

# Spellings of the same key; "win" is the Command key, as on a Windows keyboard
# plugged into a Mac.
_NAMES = {
    "control": "ctrl",
    "win": "cmd",
    "command": "cmd",
    "meta": "cmd",
    "super": "cmd",
    "option": "alt",
    "opt": "alt",
    "del": "delete",
    "escape": "esc",
    "return": "enter",
}
_MOD_ORDER = ("ctrl", "shift", "alt", "cmd")
# Windows shortcuts whose Mac one is different, not just Ctrl -> Cmd.
_WINDOWS_ONLY = {
    "alt+f4": "cmd+q",
    "alt+tab": "cmd+tab",
    "shift+alt+tab": "shift+cmd+tab",
    "ctrl+alt+delete": "alt+cmd+esc",
    "ctrl+shift+esc": "alt+cmd+esc",
    "win+l": "ctrl+cmd+q",
    "win": "cmd+space",
    "win+s": "cmd+space",
    "win+shift+s": "shift+cmd+4",
    "printscreen": "shift+cmd+3",
    "f5": "cmd+r",
    "ctrl+f5": "shift+cmd+r",
    "ctrl+y": "shift+cmd+z",
    "ctrl+home": "cmd+up",
    "ctrl+end": "cmd+down",
    "ctrl+shift+i": "alt+cmd+i",  # the browser's developer tools
    "ctrl+shift+j": "alt+cmd+j",
    "ctrl+shift+c": "alt+cmd+c",
}
# Ctrl stays Ctrl with these (tab switching); with these it is Option (by word).
_CTRL_KEEPS = {"tab"}
_CTRL_IS_OPTION = {"left", "right", "backspace", "delete"}


def _split(combo: str, names: dict[str, str]) -> tuple[list[str], list[str]]:
    keys = [names.get(k, k) for k in (p.strip() for p in combo.split("+")) if k]
    order = _MOD_ORDER + ("win",)
    mods = sorted({k for k in keys if k in order}, key=order.index)
    return mods, [k for k in keys if k not in order]


def native_combo(combo: str) -> str:
    """The model writes Windows shortcuts ('ctrl+s', 'alt+f4'); this is the Mac's
    ('cmd+s', 'cmd+q'). Mac spellings ('cmd+shift+z', 'option+left') pass through.
    Apply once: the result is what gets pressed."""
    combo = combo.lower().replace(" ", "")
    mods, rest = _split(combo, {"control": "ctrl", "del": "delete", "option": "alt"})
    windows_spelling = "+".join(mods + rest)
    if windows_spelling in _WINDOWS_ONLY:
        return _WINDOWS_ONLY[windows_spelling]
    mods, rest = _split(combo, _NAMES)
    if "ctrl" in mods and "cmd" not in mods and not set(rest) & _CTRL_KEEPS:
        swap = "alt" if set(rest) & _CTRL_IS_OPTION else "cmd"
        mods = sorted({swap if m == "ctrl" else m for m in mods}, key=_MOD_ORDER.index)
    return "+".join(mods + rest)


# Virtual key codes (Carbon's kVK_*), US layout for the letters and symbols.
_KEYCODES = {
    "enter": 36,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "esc": 53,
    "delete": 117,  # forward delete, like Windows' Delete
    "home": 115,
    "end": 119,
    "pageup": 116,
    "pagedown": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
    **dict(zip("asdfhgzxcv", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), strict=True)),
    **dict(zip("bqweryt", (11, 12, 13, 14, 15, 16, 17), strict=True)),
    **dict(zip("123465", (18, 19, 20, 21, 22, 23), strict=True)),
    "=": 24,
    "9": 25,
    "7": 26,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "l": 37,
    "j": 38,
    "'": 39,
    "k": 40,
    ";": 41,
    "\\": 42,
    ",": 43,
    "/": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "`": 50,
    "plus": 24,
    "minus": 27,
}
_FKEYS = (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111)
_KEYCODES.update({f"f{i}": code for i, code in enumerate(_FKEYS, 1)})
# Modifier keys: their own key code and the flag they set on the events after them.
_MODS = {
    "shift": (56, 1 << 17),
    "ctrl": (59, 1 << 18),
    "alt": (58, 1 << 19),
    "cmd": (55, 1 << 20),
}


def parse_combo(combo: str) -> list[tuple[int, int]]:
    """'cmd+shift+z' -> (key code, modifier flag) per key; ValueError if unknown."""
    out = []
    for k in (p.strip().lower() for p in combo.split("+")):
        if not k:
            continue
        k = _NAMES.get(k, k)
        if k in _MODS:
            out.append(_MODS[k])
        elif k in _KEYCODES:
            out.append((_KEYCODES[k], 0))
        else:
            raise ValueError(f"Unknown key: {k}")
    return out


def _key(code: int, down: bool, flags: int) -> None:
    ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
    Quartz.CGEventSetFlags(ev, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def send_keys(keys: list[tuple[int, int]]) -> None:
    """Modifiers down first, each event carrying the modifiers held at that moment."""
    flags = 0
    for code, flag in keys:
        flags |= flag
        _key(code, True, flags)
    for code, flag in reversed(keys):
        flags &= ~flag  # a modifier's own key-up no longer carries it, as on a keyboard
        _key(code, False, flags)


def type_char(ch: str) -> None:
    """One Unicode character as a real key press: the event carries the text
    itself, so any layout and any script works (no clipboard involved)."""
    units = len(ch.encode("utf-16-le")) // 2
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
        Quartz.CGEventSetFlags(ev, 0)  # a held Shift must not change it
        Quartz.CGEventKeyboardSetUnicodeString(ev, units, ch)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def esc_state() -> int:
    """Esc held now, as GetAsyncKeyState reports it (0x8000). A Mac can't say
    "pressed since the last look"; a tap lasts longer than Pilot's 25 ms look."""
    held = Quartz.CGEventSourceKeyState(
        Quartz.kCGEventSourceStateHIDSystemState, _KEYCODES["esc"]
    )
    return 0x8000 if held else 0


# -- mouse ---------------------------------------------------------------------------


def cursor_pos() -> tuple[int, int]:
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return int(loc.x), int(loc.y)


def move(x: int, y: int) -> None:
    ev = Quartz.CGEventCreateMouseEvent(
        None, Quartz.kCGEventMouseMoved, (x, y), Quartz.kCGMouseButtonLeft
    )
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def click(x: int, y: int, *, double: bool = False, right: bool = False) -> None:
    """Click at (x, y). A double click is two clicks whose second says "2": that
    is how a Mac app tells a double click from two single ones."""
    if right:
        kinds = (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp)
        button = Quartz.kCGMouseButtonRight
    else:
        kinds = (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp)
        button = Quartz.kCGMouseButtonLeft
    for n in (1, 2) if double else (1,):
        for kind in kinds:
            ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, n)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.05)
