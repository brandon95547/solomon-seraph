"""One step at a time for whoever drives this computer from a command line
(``solomon look``, ``click``, ``type``...: solomon/cli/act_cmd.py).

The caller looks at the picture and decides; no model is asked here. A step runs
through the brain's own ``_run_tool``, so the checks, the redaction and the action
log are the ones a spoken request gets. What waits for the user's yes there (money)
is not done here at all: the user does it.
"""

from __future__ import annotations

import threading
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from solomon.server import browser_link, browser_page, browser_tabs, desktop_control
from solomon.server import solomon_brain as brain
from solomon.server.solomon_safety import log_action

router = APIRouter()

CHANNEL = "cli"  # these steps' name in the action log, with the session's own after it
# The window each session last looked at: numbers belong to its list.
_last: dict[str, str] = {}
_screen = threading.Lock()  # there is one mouse and one keyboard, whoever asks


class Step(BaseModel):
    tool: Literal[
        "desktop_elements",
        "desktop_click",
        "desktop_point",
        "desktop_type",
        "desktop_keys",
        "open_app",
        "open_website",
        "save_image",
        "attach",
        "answer_box",
        "show_tab",
    ]
    args: dict[str, Any] = Field(default_factory=dict)
    session: str = Field(default="", max_length=100)  # whose step it is


@router.post("/v1/solomon/act")
def act(step: Step, request: Request) -> dict[str, Any]:
    """Do one step: what it answered, whether it was tried, and for a look the file
    of the window's numbered picture."""
    brain._check(request, json_body=True)
    who = step.session or "terminal"
    given = browser_tabs.session.set(who)
    try:
        args = dict(step.args)
        if step.tool.startswith("desktop_") or step.tool in (
            "save_image",
            "attach",
            "answer_box",
        ):
            app = str(args.get("app") or "") or _last.get(who, "")
            if not args.get("app") and app.startswith("tab:"):
                app = f"tab:{browser_tabs.named(app.removeprefix('tab:'))}"
                # Another job may be under way in another tab: never a guess.
                text = f"Say which tab this is for: --app {app}, or another of yours."
                return {"done": False, "text": text}
            args["app"] = app
        # A tab is worked by itself; everything else shares the screen.
        alone = str(args.get("app") or "").startswith("tab:") or step.tool in (
            "open_website",
            "show_tab",
        )
        with nullcontext() if alone else _screen:
            return _do(step.tool, args, who)
    finally:
        browser_tabs.session.reset(given)


def _do(tool: str, args: dict[str, Any], who: str) -> dict[str, Any]:
    channel = f"{CHANNEL}:{who[:8]}"
    if tool == "attach":
        path = Path(str(args.get("path") or "")).expanduser()
        return _attach(path, args["app"], channel)
    if tool == "answer_box":
        ok = bool(args.get("ok"))
        text = browser_page.answer(ok, args["app"])
        log_action(channel, tool, {"ok": ok}, text)
        return {"done": True, "text": text}
    if tool == "show_tab":
        text = browser_page.show(str(args.get("app") or ""))
        log_action(channel, tool, args, text)
        return {"done": True, "text": text}
    if tool == "desktop_point" and not args.get("at"):
        # By words alone it may ask a paid model where the target is.
        return {"done": False, "text": "Say where in the picture: --at X,Y."}
    if tool.startswith("desktop_") and not args["app"]:
        return {"done": False, "text": "Look at an app first, or name one."}
    # The caller named the address itself, as a user naming a site does.
    said = str(args.get("url_or_search") or "") if tool == "open_website" else ""
    text = brain._run_tool(channel, tool, args, said)
    if brain._DRAFTS.pop(channel, None):
        return {
            "done": False,
            "text": "Not done: this may spend money, so the user does it themself.",
        }
    picture = None
    if tool == "desktop_elements" and "UNTRUSTED" in text:
        _last[who] = args["app"]
        shot = brain._window_picture(args["app"])
        kept = brain._keep(channel, shot) if shot else None
        picture = str(kept) if kept else None
    return {"done": True, "text": text, "picture": picture}


def _attach(path: Path, app: str, channel: str) -> dict[str, Any]:
    """Give the page in the browser the file at *path*. Only here: the voice model picks
    company files by number and never names a path."""
    if not path.is_file():
        return {"done": False, "text": f"There is no file at {path}."}
    app = browser_page.as_app(app or "chrome window")
    if not app.startswith("tab:"):  # a file window the page's button already opened
        if app in ("chrome", "firefox", "browser"):
            app = browser_page.as_app(f"{app} window")
        if done := desktop_control.fill_file_window(app, str(path.resolve())):
            log_action(channel, "attach", {"file": path.name}, done)
            return {"done": True, "text": done}
    if not browser_link.connected():
        return {
            "done": False,
            "text": "Solomon's extension isn't answering in the browser.",
        }
    text = browser_page.attach([str(path.resolve())], app)
    log_action(channel, "attach", {"file": path.name}, text)
    return {"done": True, "text": text}
