"""The lines to Solomon's extension (the repo's extension/) in Chrome and in Firefox.

The extension has no model and takes no orders from pages: it asks this server for
the next command (POST /next, held open a few seconds), does it in the tab the user
has in front, or in the one the command names, and answers (POST /done). Each
browser has its own line, told apart by the Origin the browser itself puts on the
request, which must come from this Mac.

In Chrome that Origin is the extension's fixed id, so only Solomon's own may ask.
Firefox gives every installed extension a random one: there any extension of the
user's may ask, and no web page.
"""

from __future__ import annotations

import base64
import itertools
import json
import mimetypes
import queue
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from solomon.server.local_only import is_local

# The id Chrome derives from the "key" in extension/manifest.json.
EXTENSION_ORIGIN = "chrome-extension://opiplfniiciaoahkadnhjleooagkpihf"
_FIREFOX_ORIGIN = re.compile(r"moz-extension://[0-9a-f-]{36}")
HELD_S = 20.0  # how long a question for the next command is held open
FRESH_S = HELD_S + 10  # asked within this long: the extension is there
ANSWER_S = 30.0  # the longest a command may take

router = APIRouter()

MOST_FILE_BYTES = (
    100_000_000  # what Firefox is handed at once: a file goes as its bytes
)


@dataclass
class _Line:
    """One browser's extension: what waits for it, and when it last asked."""

    title: str
    commands: queue.Queue[dict[str, Any]] = field(default_factory=queue.Queue)
    # One thing at a time in each tab, and in the browser's front one (None).
    turns: defaultdict[int | None, threading.Lock] = field(
        default_factory=lambda: defaultdict(threading.Lock)
    )
    seen: float = 0.0
    outdated: bool = False


# In the order they are asked when only "the browser" is named.
LINES = {"chrome": _Line("Google Chrome"), "firefox": _Line("Mozilla Firefox")}

_answers: dict[int, queue.Queue[dict[str, Any]]] = {}
_ids = itertools.count(1)


class BrowserError(RuntimeError):
    """The extension could not do it; the words are for the model."""


def connected(browser: str = "") -> bool:
    """*browser* (or, unnamed, any) is open with the extension in it, asking for
    commands."""
    lines = [LINES[browser]] if browser else LINES.values()
    return any(time.time() - line.seen < FRESH_S for line in lines)


def outdated() -> bool:
    """The extension in Chrome is the first one, which can't reload itself."""
    return connected("chrome") and LINES["chrome"].outdated


def call(browser: str, command: str, **given: Any) -> dict[str, Any]:
    """Have the extension in *browser* do *command*, in the front tab unless
    *given* names one; its answer, or BrowserError. A slow tab holds up only itself."""
    line = LINES[browser]
    with line.turns[given.get("tab")]:
        number = next(_ids)
        mine = _answers[number] = queue.Queue(maxsize=1)
        line.commands.put({"id": number, "command": command, "input": given})
        try:
            answer = mine.get(timeout=ANSWER_S)
        except queue.Empty:
            if time.time() - line.seen > HELD_S + 5:
                # Not even asking any more: the Mac's own way takes over.
                line.seen = 0.0
            raise BrowserError(f"{line.title} did not answer in time.") from None
        finally:
            _answers.pop(number, None)
    if "error" in answer:
        raise BrowserError(str(answer["error"])[:600])
    return answer.get("result") or {}


def attach(browser: str, paths: list[str]) -> dict[str, Any]:
    """Give the page in front these files: Chrome takes their paths, Firefox only
    their bytes."""
    if browser != "firefox":
        return call(browser, "attach", paths=paths)
    if sum(Path(path).stat().st_size for path in paths) > MOST_FILE_BYTES:
        raise BrowserError(
            f"Firefox takes at most {MOST_FILE_BYTES // 1_000_000} MB from Solomon at "
            "once. Use Chrome for this file, or the site's own file window."
        )
    files = [
        {
            "name": Path(path).name,
            "kind": mimetypes.guess_type(path)[0] or "application/octet-stream",
            "base64": base64.b64encode(Path(path).read_bytes()).decode(),
        }
        for path in paths
    ]
    return call(browser, "attach", files=files)


def _check(request: Request) -> _Line:
    """The line the request is on, once it is known to be an extension's on this Mac."""
    if not is_local(request.headers):
        raise HTTPException(status_code=403, detail="Host not allowed")
    origin = request.headers.get("origin") or ""
    if origin == EXTENSION_ORIGIN:
        return LINES["chrome"]
    if _FIREFOX_ORIGIN.fullmatch(origin):
        return LINES["firefox"]
    raise HTTPException(status_code=403, detail="Only Solomon's extension")


def _version() -> str:
    """The version of the extension in this repo: the one Chrome should be running."""
    manifest = Path(__file__).parents[3] / "extension" / "manifest.json"
    try:
        return str(json.loads(manifest.read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return ""


@router.post("/v1/solomon/browser/next")
async def next_command(request: Request) -> dict[str, Any]:
    """The next command for the extension, or nothing after HELD_S."""
    line = _check(request)
    try:
        running = str((await request.json()).get("version", ""))
    except ValueError:
        running = ""  # 0.1.0 sent no version, and has no reload: the user reloads it
    line.outdated = not running and bool(_version())
    return await run_in_threadpool(_next, line, running)


def _next(line: _Line, running: str) -> dict[str, Any]:
    # Chrome runs the repo's folder itself; Firefox a package a reload can't renew.
    current = line is not LINES["chrome"] or running == _version()
    if running and _version() and not current:
        line.seen = 0.0  # not there until it runs what this app expects
        return {"id": -1, "command": "reload", "input": {}}
    line.seen = time.time()
    try:
        command = line.commands.get(timeout=HELD_S)
    except queue.Empty:
        return {}
    finally:
        line.seen = time.time()
    if command["id"] not in _answers:  # asked for too long ago: nobody waits for it
        return {}
    return command


@router.post("/v1/solomon/browser/done")
async def done(request: Request) -> dict[str, bool]:
    _check(request)
    answer = await request.json()
    waiting = _answers.get(answer.get("id"))
    if waiting is not None:
        waiting.put(answer)
    return {"ok": True}
