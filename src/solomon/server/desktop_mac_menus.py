"""The app's menu bar, read and chosen through Accessibility without opening it.

A Mac app's commands live in its menu bar, not its window, so a window's tree
misses most of them (Export…, Show Tab Bar, View > Scientific). The AX tree lists
every menu's items even while the menus are closed: AXMenuBar → AXMenuBarItem
(File, Edit, …) → AXMenu → AXMenuItem, a submenu being one more AXMenu inside an
item. An item is chosen with its own AXPress, nothing drawn on screen.

desktop_elements shows one line per menu ("Menu File: New ⌘N, Open… ⌘O, …") and
desktop_click takes a path ("File > Export…"). The Apple menu (Shut Down,
Restart, Log Out) is left out: no request needs it.
"""

from __future__ import annotations

import re
import time
from typing import Any

from solomon.server.desktop_mac_ax import _app_el, _attr, _attrs, _rect, remember
from solomon.server.desktop_shared import _El, close, menu_path

# A menu's items listed per line, and the line's length: past that, "…".
_MAX_SHOWN, _MAX_LINE = 25, 400
_CACHE: dict[int, tuple[float, list[str]]] = {}  # pid -> (when, the lines)
_TTL_S = 10.0
# AXMenuItemCmdModifiers: these bits add a key to Command; 8 means no Command.
_MODS = ((4, "⌃"), (2, "⌥"), (1, "⇧"))
_NO_CMD, _FN = 8, 16
_ITEM = [
    "AXTitle",
    "AXEnabled",
    "AXMenuItemCmdChar",
    "AXMenuItemCmdModifiers",
    "AXMenuItemCmdVirtualKey",
]
# Keys a shortcut names by key code, not a character (Delete is "\x08").
_KEY_GLYPHS = {
    51: "⌫",
    117: "⌦",
    36: "↩",
    76: "⌤",
    53: "⎋",
    48: "⇥",
    49: "Space",
    123: "←",
    124: "→",
    125: "↓",
    126: "↑",
}


def _tops(pid: int) -> list[tuple[str, Any]]:
    """The menu bar's menus as (title, AXMenuBarItem), the Apple menu left out."""
    bar = _attr(_app_el(pid), "AXMenuBar")
    items = list(_attr(bar, "AXChildren") or []) if bar is not None else []
    out = []
    for item in items[1:]:  # the first is always the Apple menu
        title = _attr(item, "AXTitle")
        if isinstance(title, str) and title.strip():
            out.append((title.strip(), item))
    return out


def _items(parent: Any) -> list[dict[str, Any]]:
    """The items of the menu under a menu bar item or a submenu's item (separators
    left out), each with its element and whether it opens a submenu."""
    menu = next(iter(_attr(parent, "AXChildren") or []), None)
    out = []
    for item in (_attr(menu, "AXChildren") or []) if menu is not None else []:
        a = _attrs(item, [*_ITEM, "AXChildren"])
        title = a["AXTitle"]
        if not isinstance(title, str) or not title.strip():
            continue
        a.update(title=title.strip(), ax=item, submenu=bool(a["AXChildren"]))
        out.append(a)
    return out


def shortcut(char: Any, mods: Any, key: Any = None) -> str:
    """'⇧⌘S' from AXMenuItemCmdChar 'S' and AXMenuItemCmdModifiers 1; a key with
    no printable character (Delete, the arrows) by its AXMenuItemCmdVirtualKey."""
    if not isinstance(char, str) or not char.strip():
        return ""
    char = char.strip()
    if not char.isprintable():
        char = _KEY_GLYPHS.get(int(key) if isinstance(key, int) else -1, "")
        if not char:
            return ""
    bits = int(mods or 0)
    if bits & _FN:  # the Fn (globe) key: no plain spelling for it
        return ""
    keys = "".join(glyph for bit, glyph in _MODS if bits & bit)
    return keys + ("" if bits & _NO_CMD else "⌘") + char


def _label(item: dict[str, Any]) -> str:
    if item["submenu"]:
        return f"{item['title']} >"
    keys = shortcut(
        item["AXMenuItemCmdChar"],
        item["AXMenuItemCmdModifiers"],
        item["AXMenuItemCmdVirtualKey"],
    )
    return f"{item['title']} {keys}" if keys else item["title"]


def lines(win: Any) -> list[str]:
    """One line per menu of *win*'s app, its enabled items in order."""
    hit = _CACHE.get(win.pid)
    now = time.monotonic()
    if hit and now - hit[0] < _TTL_S:
        return hit[1]
    out = []
    for title, top in _tops(win.pid):
        shown = [_label(i) for i in _items(top) if i["AXEnabled"] is not False]
        line = f"Menu {title}: " + ", ".join(shown[:_MAX_SHOWN])
        if len(shown) > _MAX_SHOWN or len(line) > _MAX_LINE:
            line = line[: _MAX_LINE - 1].rstrip(", ") + "…"
        out.append(line)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[win.pid] = (now, out)
    return out


def _norm(s: str) -> str:
    """How a name is compared: case, spacing and a trailing … or ... don't count."""
    s = re.sub(r"\s+", " ", s.lower().strip())
    return re.sub(r"(…|\.\.\.)$", "", s).strip()


def _match(want: str, titles: list[str]) -> int | None:
    """The index of *want* among *titles*: exact, else the only close one
    (desktop_shared.close: whole words, most of the name; in one menu, also its
    start, half of it or more: "Scien" for Scientific), else None."""
    w = _norm(want)
    names = [_norm(t) for t in titles]
    if w in names:
        return names.index(w)
    near = [
        i
        for i, n in enumerate(names)
        if w and (close(w, n) or (n.startswith(w) and 2 * len(w) >= len(n)))
    ]
    return near[0] if len(near) == 1 else None


def item(win: Any, path: str) -> _El | None:
    """The menu item at *path* ('File > Export…', 'View > Decimal Places > 2') in
    *win*'s app, as an item to click: named by its real path, at its menu's title in
    the menu bar (where Pilot's cursor shows it acts). None if there is no such
    item, it is greyed out, or it only opens a submenu."""
    if not menu_path(path):
        return None
    parts = [p.strip() for p in path.split(">")]
    tops = _tops(win.pid)
    at = _match(parts[0], [t for t, _ in tops])
    if at is None:
        return None
    names, top = [tops[at][0]], tops[at][1]
    node: dict[str, Any] | None = None
    parent = top
    for part in parts[1:]:
        items = _items(parent)
        i = _match(part, [x["title"] for x in items])
        if i is None:
            return None
        node, parent = items[i], items[i]["ax"]
        names.append(node["title"])
    if node is None or node["submenu"] or node["AXEnabled"] is False:
        return None
    a = _attrs(top, ["AXPosition", "AXSize"])
    r = _rect(a["AXPosition"], a["AXSize"]) or (0, 0, 0, 0)
    el = _El(
        " > ".join(names),
        "MenuItem",
        (r[0] + r[2]) // 2,
        (r[1] + r[3]) // 2,
        False,
        r[2] - r[0],
        r[3] - r[1],
    )
    remember(el.name, el.x, el.y, node["ax"])
    return el
