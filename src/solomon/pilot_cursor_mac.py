"""Pilot's floating AI cursor on macOS: a borderless, see-through, click-through
window above every app, drawn with pilot_cursor.frame.

AppKit windows live on a process's main thread with its event loop running, and the
server's main thread is busy serving. So the window runs in a process of its own
(`python -m solomon.pilot_cursor_mac`) and the server's pilot-cursor thread sends it
the cursor state as one JSON line per frame (feed). The window process never takes
focus and has no Dock icon; it quits when the server closes its input.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

_FIELDS = (
    "x",
    "y",
    "state",
    "verb",
    "label",
    "step",
    "typed",
    "target",
    "target_t",
    "click_t",
)


def feed(visible: Callable[[], bool]) -> None:
    """The server side: start the window process and keep it told what to draw."""
    from solomon.server import desktop_control as dc

    proc = subprocess.Popen(  # noqa: S603 - our own module, no shell
        [sys.executable, "-m", "solomon.pilot_cursor_mac"],
        stdin=subprocess.PIPE,
        text=True,
    )
    shown = False
    try:
        while proc.poll() is None:
            if visible():
                c = dc.CURSOR
                line = {"show": True, **{f: c[f] for f in _FIELDS}}
                proc.stdin.write(json.dumps(line) + "\n")
                proc.stdin.flush()
                shown = True
                moving = c["state"] in ("flying", "click", "thinking", "typing")
                time.sleep(1 / 60 if moving else 1 / 20)
                continue
            if shown:
                proc.stdin.write('{"show": false}\n')
                proc.stdin.flush()
                shown = False
            time.sleep(0.05)
    except (BrokenPipeError, OSError):
        pass
    logger.info("Pilot cursor window ended (%s); Pilot works without it", proc.poll())


def _image(img):  # noqa: ANN001, ANN202 - PIL image -> NSImage
    import io

    import AppKit

    buf = io.BytesIO()
    img.save(buf, "TIFF")  # uncompressed, alpha kept
    data = AppKit.NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
    return AppKit.NSImage.alloc().initWithData_(data)


def main() -> None:  # noqa: PLR0915 - the window process
    import collections

    import AppKit

    from solomon import pilot_cursor as pc

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    screen = AppKit.NSScreen.screens()[0]
    k = float(screen.backingScaleFactor())  # draw in real pixels: sharp on Retina
    top = float(screen.frame().size.height)  # Cocoa counts y up from the bottom
    w, h = pc.BOX
    win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        ((0, 0), (w, h)),
        AppKit.NSWindowStyleMaskBorderless,
        AppKit.NSBackingStoreBuffered,
        False,
    )
    win.setTitle_("Solomon")  # desktop_control skips Solomon's own windows
    win.setOpaque_(False)
    win.setBackgroundColor_(AppKit.NSColor.clearColor())
    win.setHasShadow_(False)
    win.setIgnoresMouseEvents_(True)  # clicks go straight through
    win.setLevel_(AppKit.NSScreenSaverWindowLevel)
    win.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorIgnoresCycle
        | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
    )
    view = AppKit.NSImageView.alloc().initWithFrame_(((0, 0), (w, h)))
    view.setImageScaling_(AppKit.NSImageScaleAxesIndependently)
    win.setContentView_(view)

    latest: dict = {"show": False}
    trail: collections.deque[tuple[float, float]] = collections.deque(maxlen=14)

    def read() -> None:
        for line in sys.stdin:
            try:
                latest.clear()
                latest.update(json.loads(line))
            except ValueError:
                continue
        app.performSelectorOnMainThread_withObject_waitUntilDone_(
            "terminate:", None, False
        )

    threading.Thread(target=read, daemon=True).start()

    class Ticker(AppKit.NSObject):
        def tick_(self, _timer) -> None:  # noqa: ANN001
            c = dict(latest)
            if not c.get("show"):
                if win.isVisible():
                    win.orderOut_(None)
                    trail.clear()
                return
            # The cursor's points times k: frame() then works in pixels.
            px = dict(c, x=c["x"] * k, y=c["y"] * k)
            if c.get("target"):
                px["target"] = tuple(v * k for v in c["target"])
            img, (ox, oy), _moving = pc.frame(px, trail, k)
            view.setImage_(_image(img))
            win.setFrameOrigin_((ox / k, top - oy / k - h))
            if not win.isVisible():
                win.orderFrontRegardless()  # shown, never made key or active

    ticker = Ticker.alloc().init()
    AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        1 / 60, ticker, "tick:", None, True
    )
    app.run()


if __name__ == "__main__":
    main()
