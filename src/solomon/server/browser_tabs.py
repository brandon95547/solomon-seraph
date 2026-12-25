"""Which session works in which of Chrome's tabs.

Several AI sessions may work from the command line at once, each in a tab of its own.
A tab gets a short name when a session opens it or first looks at it ("ebay",
"ebay-2"), the session gives that name with every step, and no other session's step
lands in it. The user's own voice is no session: it works the tab they have in front.
"""

from __future__ import annotations

import re
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field

from solomon.server.browser_link import BrowserError

# Who asks for the step being done: a session's own id, or nothing for the user's voice.
session: ContextVar[str] = ContextVar("session", default="")

LEFT_S = 30 * 60  # a tab untouched this long is no longer its session's


@dataclass
class _Held:
    """A tab a session works in."""

    tab: int  # Chrome's id of it
    by: str
    used: float = field(default_factory=time.time)
    asked: str = ""  # the address it was first looked at by, which still means it

    def others(self) -> bool:
        return self.by != session.get() and time.time() - self.used < LEFT_S


_held: dict[str, _Held] = {}
_lock = threading.RLock()  # steps of several sessions run at the same time


def _short(address: str) -> str:
    """A name from a site's address: ebay for www.ebay.com, localhost-5174."""
    host = re.sub(r"^\w+://(www\.)?", "", address).split("/")[0].lower()
    host, _, port = host.partition(":")
    name = host if host.replace(".", "").isdigit() else host.rsplit(".", 1)[0]
    return f"{name}-{port}" if port else name or "tab"


def claim(tab: int, address: str, asked: str = "") -> str:
    """The name of Chrome's tab *tab*, which is this session's from now on."""
    with _lock:
        for name, held in _held.items():
            if held.tab == tab:
                if held.others():
                    raise BrowserError(_taken(name))
                held.by, held.used = session.get(), time.time()
                held.asked = asked or held.asked
                return name
        for name in [n for n, h in _held.items() if time.time() - h.used > LEFT_S]:
            del _held[name]  # its session is long done: the name is free again
        short = name = _short(address)
        count = 2
        while name in _held:
            name, count = f"{short}-{count}", count + 1
        _held[name] = _Held(tab, session.get(), asked=asked)
        return name


def named(text: str) -> str:
    """The name of the tab *text* means to this session: its name, or the address the
    session first looked at it by. *text* itself when it means none yet."""
    with _lock:
        if text in _held:
            return text
        mine = (n for n, h in _held.items() if h.asked == text and not h.others())
        return next(mine, text)


def tab(name: str) -> int | None:
    """Chrome's id of the tab called *name*, for a step of this session in it; None when
    no tab has that name. BrowserError when it is another session's."""
    with _lock:
        held = _held.get(name)
        if held is None:
            return None
        if held.others():
            raise BrowserError(_taken(name))
        held.by, held.used = session.get(), time.time()
        return held.tab


def taken() -> list[int]:
    """The tabs other sessions are working in."""
    with _lock:
        return [held.tab for held in _held.values() if held.others()]


def forget(name: str) -> None:
    """The tab called *name* is gone."""
    with _lock:
        _held.pop(name, None)


def _taken(name: str) -> str:
    return (
        f"Not done: another session is working in tab:{name}. Open a tab of your own "
        "with `solomon open` and the site's address."
    )
