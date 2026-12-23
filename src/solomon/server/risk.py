"""What needs the user's yes, in one place.

The names of controls that send, pay, delete or let something in (desktop_control
asks before clicking one), and whether the user named a website themself
(pc_control asks before opening any other).
"""

from __future__ import annotations

import re

# Sends or spends: also what makes Enter in a text box a "send" (a visible Send
# button), so the keys are asked about like the click.
_MONEY_WORDS = (
    "buy|pay|purchase|order|place order|checkout|check out|transfer|donate|"
    "subscribe|withdraw|deposit"
)
_OUTBOUND_WORDS = f"send|post|publish|submit|reply|tweet|comment|share|{_MONEY_WORDS}"
# Throws away, closes, signs out, or lets something in.
_OTHER_WORDS = (
    "delete|remove|erase|format|uninstall|install|empty|discard|don['’]?t save|"
    "replace|overwrite|unsubscribe|unfollow|block|reset|trash|quit|sign out|"
    "log ?out|shut ?down|restart|turn off|allow|grant|accept|agree|confirm"
)
OUTBOUND = re.compile(rf"\b({_OUTBOUND_WORDS})\b", re.I)
RISKY = re.compile(
    rf"\b({_OUTBOUND_WORDS}|{_OTHER_WORDS})\b"
    r"|^close( tab| window)?$",  # the browser's own Close shuts every tab
    re.I,
)


def risky_name(name: str) -> bool:
    """Does a control called *name* sound destructive or outbound?"""
    return bool(RISKY.search(name))


# -- what still waits for a yes -------------------------------------------------------

_MONEY = re.compile(rf"\b({_MONEY_WORDS})\b", re.I)
# "Write to Bob but don't send it yet": the request itself holds an action back.
_NOT = re.compile(r"\b(not|no|never|without|don['’]?t|do not|won['’]?t|before)\b", re.I)


def still_asks(said: str, name: str) -> bool:
    """Saying "Solomon" is the user's decision, so a delete, a send or a close runs
    without a second question (the user's rule, 2026-12-22). Two things still wait
    for a yes: a control that spends money, and any risky control when the request
    itself said not to do something."""
    return bool(_MONEY.search(name) or _NOT.search(said))


# -- a website the user named ----------------------------------------------------------

# Second-level labels that are part of the suffix: bbc.co.uk is "bbc".
_SUFFIX_PARTS = {"co", "com", "org", "net", "ac", "gov", "edu"}
# Names people say for a site whose address doesn't hold them.
_SAID_AS = {"gmail": "mail.google.com", "twitter": "x.com"}
# Sites whose part is what people say: "open my drive" names drive.google.com.
_FAMILIES = ("google.com",)
_MIN_NAME = 3


def site_name(host: str) -> str:
    """The name in a host: 'mail.google.com' -> 'google', 'www.bbc.co.uk' -> 'bbc'."""
    labels = host.lower().removeprefix("www.").split(".")
    if len(labels) < 2:
        return labels[0]
    deep = len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SUFFIX_PARTS
    return labels[-3 if deep else -2]


def named_site(host: str, said: str) -> bool:
    """Did the user's own sentence name this site: its address, or its name as a
    whole word ("github" for gist.github.com)? Never part of a word: every sentence
    holds an "a", which is not a.example.net."""
    base = host.lower().removeprefix("www.")
    said = said.lower()
    if not base:
        return False
    if re.search(rf"(?<![\w.-]){re.escape(base)}(?![\w-])", said):
        return True
    words = re.findall(r"[a-z0-9]+", said)
    heard = set(words) | {a + b for a, b in zip(words, words[1:], strict=False)}
    if any(base == site for word, site in _SAID_AS.items() if word in heard):
        return True
    first = base.split(".")[0]
    if any(base.endswith("." + f) for f in _FAMILIES) and first in heard:
        return len(first) >= _MIN_NAME
    name = site_name(base)
    return len(name) >= _MIN_NAME and name in heard
