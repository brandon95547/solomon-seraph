"""Solomon's floating pictures (the orb, Pilot's pill): a native, borderless macOS
window with nothing behind the picture. Tk can't make a see-through window here
(it paints a dark square), so they are drawn by AppKit; Tk still runs the event
loop this lives in.

Positions are in screen points from the top-left of the main display, as Tk and
the saved settings count them.
"""

from __future__ import annotations

import io
from collections.abc import Callable

import AppKit
import objc

Handler = Callable[[float, float], None]


def ns_image(img, w: int, h: int):  # noqa: ANN001, ANN201 - PIL image -> NSImage
    """The picture as AppKit draws it, ``w`` by ``h`` points: given twice that many
    pixels, it is sharp on a Retina screen."""
    buf = io.BytesIO()
    img.save(buf, "TIFF")  # uncompressed, alpha kept
    data = AppKit.NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
    image = AppKit.NSImage.alloc().initWithData_(data)
    image.setSize_((w, h))
    return image


def _screen_height() -> float:
    return AppKit.NSScreen.screens()[0].frame().size.height


def _pointer() -> tuple[float, float]:
    at = AppKit.NSEvent.mouseLocation()  # counted from the bottom-left
    return at.x, _screen_height() - at.y


class _PictureView(AppKit.NSImageView):
    """The picture, passing presses, drags and right-clicks on to Python."""

    handlers: dict[str, Handler] = objc.ivar()

    @objc.python_method
    def _tell(self, what: str) -> None:
        handler = (self.handlers or {}).get(what)
        if handler:
            handler(*_pointer())

    def acceptsFirstMouse_(self, _event) -> bool:  # noqa: ANN001, N802
        return True  # the first click acts: this window is never the active one

    def mouseDown_(self, _event) -> None:  # noqa: ANN001, N802
        self._tell("down")

    def mouseDragged_(self, _event) -> None:  # noqa: ANN001, N802
        self._tell("drag")

    def mouseUp_(self, _event) -> None:  # noqa: ANN001, N802
        self._tell("up")

    def rightMouseDown_(self, _event) -> None:  # noqa: ANN001, N802
        self._tell("menu")


class OverlayWindow:
    """``w`` by ``h`` points at (x, y). ``on`` maps "down", "drag", "up" and "menu"
    to functions given the pointer's position; without it every click goes through
    to what is underneath. Clear pixels always let clicks through."""

    def __init__(
        self, w: int, h: int, x: float, y: float, on: dict[str, Handler] | None = None
    ) -> None:
        self.h = h
        self.win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (w, h)),
            AppKit.NSWindowStyleMaskBorderless,
            AppKit.NSBackingStoreBuffered,
            False,
        )
        self.win.setOpaque_(False)
        self.win.setBackgroundColor_(AppKit.NSColor.clearColor())
        self.win.setHasShadow_(False)
        self.win.setReleasedWhenClosed_(False)
        # Above other apps' windows, on every Space, over full-screen apps too.
        self.win.setLevel_(AppKit.NSFloatingWindowLevel)
        self.win.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorStationary
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        self.view = _PictureView.alloc().initWithFrame_(((0, 0), (w, h)))
        self.view.handlers = on
        if not on:
            self.win.setIgnoresMouseEvents_(True)
        self.win.setContentView_(self.view)
        self.move(x, y)

    def position(self) -> tuple[float, float]:
        origin = self.win.frame().origin
        return origin.x, _screen_height() - origin.y - self.h

    def move(self, x: float, y: float) -> None:
        self.win.setFrameOrigin_((x, _screen_height() - y - self.h))

    def show(self, on: bool) -> None:
        if on:
            self.win.orderFrontRegardless()
        else:
            self.win.orderOut_(None)

    def set_image(self, image) -> None:  # noqa: ANN001
        self.view.setImage_(image)

    def set_alpha(self, alpha: float) -> None:
        self.win.setAlphaValue_(alpha)

    def close(self) -> None:
        self.win.close()
