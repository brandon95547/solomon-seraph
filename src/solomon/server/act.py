"""One step at a time for whoever drives this computer from a command line
(``solomon look``, ``click``, ``type``...: solomon/cli/act_cmd.py).

The caller looks at the picture and decides; no model is asked here. A step runs
through the brain's own ``_run_tool``, so the checks, the redaction and the action
log are the ones a spoken request gets. What waits for the user's yes there (money)
is not done here at all: the user does it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from solomon.server import browser_link, browser_page, desktop_control
from solomon.server import solomon_brain as brain
from solomon.server.solomon_safety import log_action

router = APIRouter()

CHANNEL = "cli"  # these steps' name in the action log
_last = {"app": ""}  # the window last looked at: numbers belong to its list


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
    ]
    args: dict[str, Any] = Field(default_factory=dict)


@router.post("/v1/solomon/act")
def act(step: Step, request: Request) -> dict[str, Any]:
    """Do one step: what it answered, whether it was tried, and for a look the file
    of the window's numbered picture."""
    brain._check(request, json_body=True)
    args = dict(step.args)
    if step.tool == "attach":
        return _attach(Path(str(args.get("path") or "")).expanduser())
    if step.tool == "answer_box":
        ok = bool(args.get("ok"))
        text = browser_page.answer(ok, str(args.get("app") or "") or _last["app"])
        log_action(CHANNEL, "answer_box", {"ok": ok}, text)
        return {"done": True, "text": text}
    if step.tool == "desktop_point" and not args.get("at"):
        # By words alone it may ask a paid model where the target is.
        return {"done": False, "text": "Say where in the picture: --at X,Y."}
    if step.tool == "save_image":
        args["app"] = _last["app"]  # the number is from its list
    if step.tool.startswith("desktop_"):
        app = str(args.get("app") or "") or _last["app"]
        if not app:
            return {"done": False, "text": "Look at an app first, or name one."}
        args["app"] = app
    # The caller named the address itself, as a user naming a site does.
    said = str(args.get("url_or_search") or "") if step.tool == "open_website" else ""
    text = brain._run_tool(CHANNEL, step.tool, args, said)
    if brain._DRAFTS.pop(CHANNEL, None):
        return {
            "done": False,
            "text": "Not done: this may spend money, so the user does it themself.",
        }
    picture = None
    if step.tool == "desktop_elements" and "UNTRUSTED" in text:
        _last["app"] = args["app"]
        shot = brain._window_picture(args["app"])
        kept = brain._keep(CHANNEL, shot) if shot else None
        picture = str(kept) if kept else None
    return {"done": True, "text": text, "picture": picture}


def _attach(path: Path) -> dict[str, Any]:
    """Give the page in the browser the file at *path*. Only here: the voice model picks
    company files by number and never names a path."""
    if not path.is_file():
        return {"done": False, "text": f"There is no file at {path}."}
    app = browser_page.as_app(_last["app"] or "chrome window")
    if not app.startswith("tab:"):  # a file window the page's button already opened
        if app in ("chrome", "firefox", "browser"):
            app = browser_page.as_app(f"{app} window")
        if done := desktop_control.fill_file_window(app, str(path.resolve())):
            log_action(CHANNEL, "attach", {"file": path.name}, done)
            return {"done": True, "text": done}
    if not browser_link.connected():
        return {
            "done": False,
            "text": "Solomon's extension isn't answering in the browser.",
        }
    text = browser_page.attach([str(path.resolve())], _last["app"])
    log_action(CHANNEL, "attach", {"file": path.name}, text)
    return {"done": True, "text": text}
