# 1. Desktop control: one set of rules, one backend per OS

## Context

Pilot and the `desktop_*` tools read a window's accessibility tree, number its
controls and really click and type. `desktop_control.py` did all of it with
Windows UI Automation and user32, and bound `ctypes.windll` at import, so it could
not even be imported on a Mac. Solomon now has to run on macOS too.

## Decision

- `desktop_control.py` keeps everything that doesn't depend on the OS: the tool
  schemas, what needs the user's yes (risky names and key combos, Enter that
  sends), the numbered lists, the 15 s cache, `run` and `execute`, Pilot's
  cursor state, and the input loops that obey Pilot's stop switch.
- A backend module per OS does the rest, with the same functions:
  `desktop_win.py` (UI Automation + user32, the old code moved unchanged) and
  `desktop_mac.py` (the Accessibility API, `AXUIElement`) with its input half in
  `desktop_mac_input.py` (Quartz events). `desktop_shared.backend()` picks one.
- What both backends need lives in `desktop_shared.py`: the element tuple, the
  window cache pc_control drops entries from, the list-dedupe rule, window
  ranking and the "Solomon's own browser" check.
- The model keeps writing Windows shortcuts and app names. The Mac backend turns
  them into the Mac's (`ctrl+s` → `cmd+s`, `alt+f4` → `cmd+q`, Notepad →
  TextEdit); a combo is checked for risk both as written and as pressed.
- A Mac backend window handle is an int Solomon makes up per AX window; callers
  only pass it back.
- macOS must grant Accessibility (and Screen Recording for `desktop_point`). The
  tools check first and answer with a sentence saying where to turn it on.
- Pilot's floating cursor needs an AppKit window on a main thread, which the
  server's main thread can't be, so on a Mac it runs in its own small process
  (`pilot_cursor_mac.py`) fed one JSON line per frame.

## Why

One copy of the safety rules: a second, Mac-only copy would drift, and the rules
are what keep a misheard request from deleting or sending something. Importing a
backend fails where it can't work (no UI Automation, no PyObjC), which callers
already treat as "desktop control isn't here".
