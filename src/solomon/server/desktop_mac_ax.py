"""The Accessibility API's primitives that desktop_mac and its helper modules
(desktop_mac_act, desktop_mac_menus, desktop_mac_ocr) share: reading attributes,
frames, an app's element, and the AX element behind each item a read listed.
"""

from __future__ import annotations

from typing import Any

import ApplicationServices as AX


def _value(v: Any) -> Any:
    """An attribute's value, None for the "no value" marker CopyMultiple returns."""
    if type(v).__name__ == "AXValueRef" and AX.AXValueGetType(v) == getattr(
        AX, "kAXValueAXErrorType", 5
    ):
        return None
    return v


def _attr(el: Any, name: str) -> Any:
    err, v = AX.AXUIElementCopyAttributeValue(el, name, None)
    return _value(v) if err == 0 else None


def _attrs(el: Any, names: list[str]) -> dict[str, Any]:
    """Several attributes in one round trip to the app."""
    err, vals = AX.AXUIElementCopyMultipleAttributeValues(el, names, 0, None)
    if err != 0 or vals is None or len(vals) != len(names):
        return {n: _attr(el, n) for n in names}
    return {n: _value(v) for n, v in zip(names, vals, strict=True)}


def _rect(pos: Any, size: Any) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) from AXPosition and AXSize."""
    if pos is None or size is None:
        return None
    ok, p = AX.AXValueGetValue(pos, AX.kAXValueCGPointType, None)
    ok2, s = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
    if not (ok and ok2):
        return None
    left, top = int(p.x), int(p.y)
    return left, top, left + int(s.width), top + int(s.height)


class _Rect:
    def __init__(self, r: tuple[int, int, int, int]) -> None:
        self.left, self.top, self.right, self.bottom = r


def _app_el(pid: int) -> Any:
    app = AX.AXUIElementCreateApplication(pid)
    AX.AXUIElementSetMessagingTimeout(app, 0.5)  # a hung app can't hang Solomon
    return app


def _pid_of(el: Any) -> int | None:
    err, pid = AX.AXUIElementGetPid(el, None)
    return pid if err == 0 else None


# The AX element behind each item a read listed, by (name, x, y): desktop_control
# passes an item back as its name and point, and acting on the element itself
# (AXPress, a value set) beats a mouse click at that point.
REFS: dict[tuple[str, int, int], Any] = {}
_MAX_REFS = 4000


def remember(name: str, x: int, y: int, ax: Any) -> None:
    if len(REFS) > _MAX_REFS:
        REFS.clear()
    REFS[(name, x, y)] = ax


def element_of(el: Any) -> Any:
    """The AX element a listed item came from, or None (an item found by sight)."""
    return REFS.get((el.name, el.x, el.y)) if el is not None else None
