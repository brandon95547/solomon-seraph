"""The line to Solomon's Chrome extension (the repo's extension/ folder).

The extension has no model and takes no orders from pages: it asks this server for
the next command (POST /next, held open a few seconds), does it in the tab the user
has in front, and answers (POST /done). Only that extension may ask: its Origin is
its fixed id, and the request must come from this Mac.
"""

from __future__ import annotations

import itertools
import json
import queue
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from solomon.server.local_only import is_local

# The id Chrome derives from the "key" in extension/manifest.json.
EXTENSION_ORIGIN = "chrome-extension://opiplfniiciaoahkadnhjleooagkpihf"
HELD_S = 20.0  # how long a question for the next command is held open
FRESH_S = HELD_S + 10  # asked within this long: the extension is there
ANSWER_S = 30.0  # the longest a command may take

router = APIRouter()

_commands: queue.Queue[dict[str, Any]] = queue.Queue()
_answers: dict[int, queue.Queue[dict[str, Any]]] = {}
_ids = itertools.count(1)
_one = threading.Lock()  # the page does one thing at a time
_seen: dict[str, Any] = {"at": 0.0, "outdated": False}


class BrowserError(RuntimeError):
    """The extension could not do it; the words are for the model."""


def connected() -> bool:
    """Chrome is open with the extension in it, asking for commands."""
    return time.time() - _seen["at"] < FRESH_S


def outdated() -> bool:
    """The extension in Chrome is the first one, which can't reload itself."""
    return connected() and bool(_seen.get("outdated"))


def call(command: str, **given: Any) -> dict[str, Any]:
    """Have the extension do *command* in the front tab; its answer, or BrowserError."""
    with _one:
        number = next(_ids)
        mine = _answers[number] = queue.Queue(maxsize=1)
        _commands.put({"id": number, "command": command, "input": given})
        try:
            answer = mine.get(timeout=ANSWER_S)
        except queue.Empty:
            _seen["at"] = 0.0  # it stopped answering: the Mac's own way takes over
            raise BrowserError("Chrome did not answer in time.") from None
        finally:
            _answers.pop(number, None)
    if "error" in answer:
        raise BrowserError(str(answer["error"])[:600])
    return answer.get("result") or {}


def _check(request: Request) -> None:
    if not is_local(request.headers):
        raise HTTPException(status_code=403, detail="Host not allowed")
    if request.headers.get("origin") != EXTENSION_ORIGIN:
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
    _check(request)
    try:
        running = str((await request.json()).get("version", ""))
    except ValueError:
        running = ""  # 0.1.0 sent no version, and has no reload: the user reloads it
    _seen["outdated"] = not running and bool(_version())
    return await run_in_threadpool(_next, running)


def _next(running: str) -> dict[str, Any]:
    if running and _version() and running != _version():
        _seen["at"] = 0.0  # not there until it runs what this app expects
        return {"id": -1, "command": "reload", "input": {}}
    _seen["at"] = time.time()
    try:
        command = _commands.get(timeout=HELD_S)
    except queue.Empty:
        return {}
    finally:
        _seen["at"] = time.time()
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
