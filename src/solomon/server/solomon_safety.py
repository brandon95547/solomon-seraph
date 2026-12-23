"""Solomon data-leak guard and action log.

redact() runs on every tool result before it reaches the cloud model, and on
everything written to the action log. It hides API keys, tokens, private keys,
card numbers, OTP / verification codes and "password: ..." style values, plus
the exact values of this PC's own secret environment variables (OWASP LLM02
sensitive information disclosure). ponytail: pattern-based, so an unusual
secret format can slip through; the fixed value list covers our own keys.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from solomon.core.paths import get_config_dir

HIDDEN = "[hidden]"

_PATTERNS = [
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)",
        re.S,
    ),
    re.compile(
        r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"
    ),  # OpenAI / OpenRouter / Stripe style
    re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\brm-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),  # Telegram bot token
    re.compile(
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    ),  # JWT
]
# "password: hunter2", "PIN is 4821", "api key = abc...". The value stops at a quote,
# comma or bracket: tool results are JSON, and a value that ran on took the closing
# quote and the next item with it. A "-" is no label mark ("Reset password - Mail").
_LABELLED = re.compile(
    r"(?i)\b(password|passcode|passwd|pwd|pin|cvv|cvc|secret|api[ _-]?key|access[ _-]?token|auth[ _-]?token)"
    r"(\s*(?:is|:|=)\s*)([^\s\"',;\[\]{}<>\\]+)"
)
# "Your OTP is 482913", "verification code: 5521". A word like "login" or
# "security" alone is not a code's label: "Sign in ... © 2026" keeps its year.
_OTP = re.compile(
    r"(?i)\b(otp|(?:one[- ]time|verification|security|login|sign[- ]?in|auth\w*|confirmation)"
    r"\s+(?:code|pin|passcode|password|number))\b"
    r"([^.\n\d]{0,40}?)\b(\d{4,8})\b"
)
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def _env_secrets() -> list[str]:
    words = ("KEY", "TOKEN", "PASSWORD", "SECRET")
    return sorted(
        {
            v
            for k, v in os.environ.items()
            if any(w in k.upper() for w in words) and len(v.strip()) >= 8
        },
        key=len,
        reverse=True,
    )


def _hide_labelled(m: re.Match[str]) -> str:
    """ "PIN is 4821" hides the number; "the password is required" hides nothing."""
    label, mark, value = m.groups()
    if mark.strip().lower() == "is" and not any(ch.isdigit() for ch in value):
        return m.group(0)
    return f"{label}{mark}{HIDDEN}"


def redact(text: str) -> str:
    if not text:
        return text
    for value in _env_secrets():
        text = text.replace(value, HIDDEN)
    for pat in _PATTERNS:
        text = pat.sub(HIDDEN, text)
    text = _LABELLED.sub(_hide_labelled, text)
    text = _OTP.sub(lambda m: f"{m.group(1)}{m.group(2)}{HIDDEN}", text)

    def card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return HIDDEN if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)

    return _CARD.sub(card, text)


# -- action log ----------------------------------------------------------------

DB_PATH = get_config_dir() / "solomon.db"
_lock = threading.Lock()


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DB_PATH.touch(mode=0o600, exist_ok=True)  # the action log: its owner's only
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS actions (ts REAL, channel TEXT, tool TEXT, args TEXT, result TEXT);
        """
    )
    return con


# What a log line keeps of an action: which tool, on which control, what it did.
# Never what was typed, nor what a window or page was read to hold.
_TYPED = ("text",)
_READ_MARK = "UNTRUSTED DATA"


def for_log(args: Any, result: str) -> tuple[str, str]:
    """(args, result) as the action log and the server log keep them."""
    if isinstance(args, dict):
        args = {
            k: f"({len(str(v))} characters)" if k in _TYPED else v
            for k, v in args.items()
        }
    result = str(result)
    if result.startswith(_READ_MARK):
        result = f"(read {len(result)} characters)"
    return (
        redact(json.dumps(args, ensure_ascii=False, default=str))[:500],
        redact(result)[:500],
    )


def log_action(channel: str, tool: str, args: Any, result: str) -> None:
    row = (time.time(), channel, tool, *for_log(args, result))
    with _lock, db() as con:
        con.execute("INSERT INTO actions VALUES (?,?,?,?,?)", row)
        # ponytail: keep the last 5000 rows; older ones are dropped.
        con.execute(
            "DELETE FROM actions WHERE rowid <= (SELECT MAX(rowid) - 5000 FROM actions)"
        )


def keep_picture(channel: str, jpeg_b64: str) -> Path | None:
    """Keep a window picture the model was shown, beside the action log, so a wrong
    click can be compared with what it saw: one JPEG in the pictures folder, named
    by its time, and a "picture" row in the log naming it. Only the newest
    SOLOMON_KEEP_PICTURES (300) stay; 0 keeps none. Returns the file."""
    import base64

    keep = int(os.environ.get("SOLOMON_KEEP_PICTURES", "300"))
    if keep <= 0:
        return None
    folder = get_config_dir() / "pictures"
    folder.mkdir(mode=0o700, exist_ok=True)
    now = time.time()
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now))
    path = folder / f"{stamp}_{time.time_ns() % 10**9:09d}.jpg"
    path.write_bytes(base64.b64decode(jpeg_b64))
    path.chmod(0o600)
    for old in sorted(folder.glob("*.jpg"))[:-keep]:
        old.unlink(missing_ok=True)
    log_action(channel, "picture", {"file": path.name}, "shown to the model")
    return path


def recent_actions(limit: int = 100) -> list[dict[str, Any]]:
    with _lock, db() as con:
        rows = con.execute(
            "SELECT ts, channel, tool, args, result FROM actions ORDER BY rowid DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [dict(zip(("ts", "channel", "tool", "args", "result"), r)) for r in rows]


if __name__ == "__main__":
    os.environ["DEMO_API_KEY"] = "zzzz-my-own-key-value-123"
    cases = {
        "key sk-or-v1-abcdefghijklmnopqrstuvwx end": "sk-or",
        "nvapi-AbCdEfGhIjKlMnOpQrStUvWx12": "nvapi",
        "bot 1234567890:AAHabcdefghijklmnopqrstuvwxyz0123456": "AAH",
        "Your OTP is 482913, valid 10 minutes": "482913",
        "verification code: 5521": "5521",
        "my password: hunter2!": "hunter2",
        "card 4111 1111 1111 1111 exp": "4111",
        "env zzzz-my-own-key-value-123 here": "zzzz",
    }
    for raw, gone in cases.items():
        out = redact(raw)
        assert gone not in out and HIDDEN in out, (raw, out)
    listed = json.dumps({"elements": ["#1 Edit Password: ", "#2 Button Sign in"]})
    assert json.loads(redact(listed)) == json.loads(listed), redact(listed)
    for safe in (
        "Sign in to continue. © 2026 Example Inc.",
        "Reset password - Mail",
        "The password is required",
        "Meeting at 10:30 on 12 March 2026",
        "Order 1234567812345678 shipped",
        "It's 24 degrees in Pune",
    ):
        assert redact(safe) == safe, (safe, redact(safe))
    print("redaction ok")
