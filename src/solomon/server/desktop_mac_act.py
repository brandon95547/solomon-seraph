"""Acting on a Mac control through Accessibility rather than the mouse and keys.

A button read from the tree is pressed with its own AXPress, which needs no
pointer, can't land on whatever moved under it, and works on a covered window.
Text goes into a field as its value (a web page's field: pasted, the clipboard
put back). Where that isn't offered or doesn't stick, desktop_control falls back
to a real click at the control's centre, or to typing key by key.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import AppKit
import ApplicationServices as AX

from solomon.server.desktop_mac_ax import _attr, _attrs, element_of
from solomon.server.desktop_mac_input import parse_combo, send_keys

log = logging.getLogger(__name__)

# A left click's actions, in order; a right click opens the control's menu.
_LEFT = ("AXPress", "AXPick", "AXConfirm")
_RIGHT = ("AXShowMenu",)
# A text box is clicked to put the caret there; its AXConfirm would submit it.
TEXT_ROLES = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}
_POINTER_ONLY = TEXT_ROLES | {"AXWebArea"}


def _actions(ax: Any) -> list[str]:
    err, names = AX.AXUIElementCopyActionNames(ax, None)
    return [str(n) for n in names or []] if err == 0 else []


def perform(ax: Any, wanted: tuple[str, ...]) -> bool:
    """Perform the first of *wanted* that *ax* offers; True if the app took it."""
    offered = _actions(ax)
    for action in wanted:
        if action in offered:
            err = AX.AXUIElementPerformAction(ax, action)
            if err != 0:
                log.debug("%s failed (%d); clicking instead", action, err)
            return err == 0
    return False


def act(el: Any, right: bool = False) -> bool:
    """Click *el* (an item a read listed) through Accessibility: True if done, False
    to click it with the pointer instead (not offered, failed, found by sight)."""
    ax = element_of(el)
    if ax is None or _attr(ax, "AXRole") in _POINTER_ONLY:
        return False
    return perform(ax, _RIGHT if right else _LEFT)


# -- typing by value ----------------------------------------------------------------

# How long a pasting web page gets to read the clipboard before it is put back.
_PASTE_WAIT_S, _PASTE_LOOKS = 0.05, 20


def _settable(ax: Any, name: str) -> bool:
    err, ok = AX.AXUIElementIsAttributeSettable(ax, name, None)
    return err == 0 and bool(ok)


def _set(ax: Any, name: str, value: Any) -> bool:
    return AX.AXUIElementSetAttributeValue(ax, name, value) == 0


def _text_of(ax: Any) -> str:
    v = _attr(ax, "AXValue")
    return v if isinstance(v, str) else ""


def _units(s: str) -> int:
    """A text's length as Accessibility counts it: UTF-16 code units (an emoji is 2)."""
    return len(s.encode("utf-16-le")) // 2


def _splice(old: str, start: int, length: int, text: str) -> str:
    """*old* with the range (in UTF-16 units) replaced by *text*."""
    raw = old.encode("utf-16-le")
    keep = raw[: 2 * start], raw[2 * (start + length) :]
    return (keep[0] + text.encode("utf-16-le") + keep[1]).decode("utf-16-le", "replace")


def _selection(ax: Any) -> tuple[int, int] | None:
    """The selected range (start, length); the caret is a range of length 0."""
    v = _attr(ax, "AXSelectedTextRange")
    if v is None:
        return None
    ok, r = AX.AXValueGetValue(v, AX.kAXValueCFRangeType, None)
    return (int(r[0]), int(r[1])) if ok else None


def _select(ax: Any, start: int, length: int = 0) -> None:
    _set(
        ax,
        "AXSelectedTextRange",
        AX.AXValueCreate(AX.kAXValueCFRangeType, (start, length)),
    )


def _in_web_page(ax: Any) -> bool:
    """Is *ax* inside a web page (Chrome, Electron, Safari)? Its script keeps the
    field's own state, so a value set from outside is shown but not taken."""
    el = ax
    for _ in range(40):
        el = _attr(el, "AXParent")
        if el is None:
            return False
        if _attr(el, "AXRole") == "AXWebArea":
            return True
    return False


def set_text(el: Any, text: str) -> bool:
    """Put *text* into a text box through Accessibility instead of typing it: True
    once read back as there, False to type it with key events instead. *el* is a
    listed field (the text goes on its end, as typing after a click on it); None is
    the focused one (the text goes where its caret is, replacing a selection).
    Never a password field; a line break in a one-line field stays an Enter key
    press (it submits there), so that text is typed."""
    ax = element_of(el) if el is not None else _focused_element()
    if ax is None:
        return False
    a = _attrs(ax, ["AXRole", "AXSubrole"])
    role = a["AXRole"]
    if role not in TEXT_ROLES or a["AXSubrole"] == "AXSecureTextField":
        return False
    if "\n" in text and role != "AXTextArea":
        return False
    old = _text_of(ax)
    if _in_web_page(ax):
        return _paste(ax, text, old)
    if el is not None:
        _set(ax, "AXFocused", True)  # keys pressed next go here, as after a click
        _select(ax, _units(old))
    sel = _selection(ax)
    if sel is not None and _settable(ax, "AXSelectedText"):
        # Inserting keeps the rest's formatting (a rich TextEdit document).
        done = _set(ax, "AXSelectedText", text)
        want, caret = _splice(old, *sel, text), sel[0] + _units(text)
    else:
        done = _settable(ax, "AXValue") and _set(ax, "AXValue", old + text)
        want = old + text
        caret = _units(want)
    now = _text_of(ax) if done else old
    if now == want:
        _select(ax, caret)
        return True
    if now != old:  # changed, but not to the text asked for: undo, then type it
        log.info("A value set didn't stick as asked; typing it instead")
        _set(ax, "AXValue", old)
    return False


def _focused_element() -> Any:
    return _attr(AX.AXUIElementCreateSystemWide(), "AXFocusedUIElement")


def _paste(ax: Any, text: str, old: str) -> bool:
    """A web page's field: focus it and paste, the user's clipboard saved and put
    back. True once Cmd+V was pressed, seen to change the field or not: a page slow
    to show it must never get the text a second time, key by key. The caller says
    what the field holds afterwards."""
    if not _set(ax, "AXFocused", True):
        perform(ax, ("AXPress",))
    for _ in range(10):  # as soon as the field has focus, at most 0.1 s
        if _attr(ax, "AXFocused"):
            break
        time.sleep(0.01)
    else:
        return False
    board = AppKit.NSPasteboard.generalPasteboard()
    saved = _save_clipboard(board)
    try:
        board.clearContents()
        board.setString_forType_(text, AppKit.NSPasteboardTypeString)
        send_keys(parse_combo("cmd+v"))
        for _ in range(_PASTE_LOOKS):  # put back only once the page has read it
            time.sleep(_PASTE_WAIT_S)
            if _text_of(ax) != old:
                break
    finally:
        _restore_clipboard(board, saved)
    return True


def _save_clipboard(board: Any) -> list[dict[str, Any]]:
    """Every item on the clipboard, each in all the forms it was put there in."""
    items = []
    for item in board.pasteboardItems() or []:
        forms = {}
        for kind in item.types() or []:
            data = item.dataForType_(kind)
            if data is not None:
                forms[str(kind)] = data
        items.append(forms)
    return items


def _restore_clipboard(board: Any, items: list[dict[str, Any]]) -> None:
    board.clearContents()
    copies = []
    for forms in items:
        copy = AppKit.NSPasteboardItem.alloc().init()
        for kind, data in forms.items():
            copy.setData_forType_(data, kind)
        copies.append(copy)
    if copies:
        board.writeObjects_(copies)
