"""Telling Solomon's own voice, coming back through the mic, from the user's.

The desktop mic has no echo cancelling, so while Solomon speaks (and just after)
the mic hears it. Whisper then writes it back slightly wrong ("Gmail" -> "Email"),
so words are compared loosely: the same word, the same first four letters, or
nearly the same spelling.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher


def words(text: str) -> list[str]:
    """The words that tell speech apart (three letters or more)."""
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2]


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < 4 or len(b) < 4:
        return False
    return a[:4] == b[:4] or SequenceMatcher(None, a, b).ratio() >= 0.8


def overlap(heard: str, said: list[str]) -> float:
    """The share of heard words that Solomon itself said (0 when nothing was heard)."""
    h = words(heard)
    spoken = set(words(" ".join(said)))
    if not h or not spoken:
        return 0.0
    return sum(any(_same(w, s) for s in spoken) for w in h) / len(h)


def is_echo(heard: str, said: list[str]) -> bool:
    """Mostly Solomon's own words: two or more words, half or more of them its own."""
    return len(words(heard)) >= 2 and overlap(heard, said) >= 0.5
