"""See and use this computer from a command line, one step at a time.

For a person or an AI agent that can look at a picture file: ``solomon look Finder``
lists the window's items and prints the path of its numbered picture, then
``solomon click 5``. The steps are Solomon's own (server/act.py); this only sends
them to its server, which must be running.
"""

from __future__ import annotations

import json
import os
from typing import Any

import click
import httpx

_WAIT_S = 90  # a slow page may take the extension's 30 s, more than once


def _session() -> str:
    """Whose steps these are, so that several can work at once, each in its own tab:
    Claude Code gives every session an id; anything else may set its own."""
    names = ("SOLOMON_SESSION", "CLAUDE_CODE_SESSION_ID")
    return next((os.environ[name] for name in names if os.environ.get(name)), "")


@click.pass_context
def _send(ctx: click.Context, tool: str, **args: Any) -> dict[str, Any]:
    port = ctx.params["port"]
    given = {k: v for k, v in args.items() if v not in (None, False, "")}
    try:
        reply = httpx.post(
            f"http://127.0.0.1:{port}/v1/solomon/act",
            json={"tool": tool, "args": given, "session": _session()},
            timeout=_WAIT_S,
        )
        reply.raise_for_status()
    except httpx.ConnectError as exc:
        raise click.ClickException(
            "Solomon isn't running. Open the Solomon app, or run `solomon serve`."
        ) from exc
    except httpx.HTTPError as exc:
        raise click.ClickException(f"Solomon's server: {exc}") from exc
    answer = reply.json()
    if not answer["done"]:
        raise click.ClickException(answer["text"])
    return answer


def _readable(text: str) -> str:
    """A window's list, one item to a line; anything else as it came."""
    head, _, body = text.partition("\n")
    try:
        page = json.loads(body)
        lines = [head, f"Window: {page['window']}"]
        if page.get("tab"):
            lines.append(f"Tab: {page['tab']} (give every step --app {page['tab']})")
        if page.get("address"):
            lines.append(f"Address: {page['address']}")
        lines += page["elements"]
    except (ValueError, KeyError, TypeError):
        return text
    for part in ("menus", "text", "note"):
        if more := page.get(part):
            more = more if isinstance(more, list) else [more]
            lines += [f"{part.capitalize()}:", *map(str, more)]
    return "\n".join(lines)


_port = click.option(
    "--port", default=8000, show_default=True, help="Port of Solomon's server."
)
_app = click.option(
    "--app",
    default="",
    help="The app; else the one last looked at. A tab is always named.",
)


@click.command()
@click.argument("app", default="")
@_port
def look(app: str, port: int) -> None:
    """List APP's window, numbered, and save its picture with the same numbers.

    'chrome' and 'firefox' are the page in that browser, and 'browser' the one last
    looked at; 'tab:' and the start of an address (tab:x.com/home) is that one tab of
    Chrome's, worked while another is in front. The answer gives the tab's name
    (tab:x), and every step in it needs that name. 'chrome window' and 'firefox
    window' are the browser's own menus.
    """
    answer = _send("desktop_elements", app=app)
    click.echo(_readable(answer["text"]))
    click.echo(f"Picture: {answer.get('picture') or 'none could be made'}")


@click.command("click")
@click.argument("item")
@click.option("--at", default="", metavar="X,Y", help="Its spot in the picture.")
@click.option("--right", is_flag=True, help="Right-click.")
@click.option("--double", is_flag=True, help="Double-click.")
@_app
@_port
def click_item(  # noqa: PLR0913
    item: str, at: str, right: bool, double: bool, app: str, port: int
) -> None:
    """Click ITEM: its number from `look`, or its exact name.

    For something with no number, say what it is and give its spot in the
    picture: click "the blue star" --at 310,95
    """
    how = {"right": right, "double": double, "app": app}
    if at:
        try:
            x, y = (int(part) for part in at.split(","))
        except ValueError as exc:
            raise click.BadParameter(
                "two numbers, as in 310,95", param_hint="--at"
            ) from exc
        answer = _send("desktop_point", target=item, at=[x, y], **how)
    elif item.isdigit():
        answer = _send("desktop_click", id=int(item), **how)
    else:
        answer = _send("desktop_click", name=item, **how)
    click.echo(answer["text"])


@click.command("type")
@click.argument("text")
@click.option("--field", default="", help="The field's number or name.")
@click.option("--replace", is_flag=True, help="Replace what the field holds.")
@_app
@_port
def type_text(text: str, field: str, replace: bool, app: str, port: int) -> None:
    """Type TEXT into a field, or where the cursor is."""
    where = {"id": int(field)} if field.isdigit() else {"field": field}
    where |= {"clear": True} if replace else {}
    click.echo(_send("desktop_type", text=text, app=app, **where)["text"])


@click.command()
@click.argument("combo")
@_app
@_port
def keys(combo: str, app: str, port: int) -> None:
    """Press a key or shortcut: enter, cmd+s, pagedown."""
    click.echo(_send("desktop_keys", keys=combo, app=app)["text"])


@click.command("open")
@click.argument("what")
@_port
def open_it(what: str, port: int) -> None:
    """Open an app by its name, or a website by its address.

    A website opens behind the tab the user has in front, and the answer names the tab.
    """
    local = what.removeprefix("http://").startswith("localhost")
    site = " " not in what and ("." in what or local)
    answer = (
        _send("open_website", url_or_search=what)
        if site
        else _send("open_app", name=what)
    )
    click.echo(answer["text"])


@click.command("save-image")
@click.argument("number", type=int)
@click.option("--folder", default="Downloads", show_default=True)
@click.option("--name", default="", help="A name for the file.")
@_app
@_port
def save_image(number: int, folder: str, name: str, app: str, port: int) -> None:
    """Save picture NUMBER from the page."""
    answer = _send("save_image", id=number, folder=folder, name=name, app=app)
    click.echo(answer["text"])


@click.command()
@click.argument("choice", type=click.Choice(["ok", "cancel"]))
@_app
@_port
def answer(choice: str, app: str, port: int) -> None:
    """Press OK or Cancel on the box the page has open (an alert or a confirm)."""
    click.echo(_send("answer_box", ok=choice == "ok", app=app)["text"])


@click.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False, resolve_path=True))
@_app
@_port
def attach(path: str, app: str, port: int) -> None:
    """Give the page the file at PATH.

    With the Mac's file window already open in the browser, chooses it there.
    """
    click.echo(_send("attach", path=path, app=app)["text"])


@click.command()
@click.argument("tab")
@_port
def show(tab: str, port: int) -> None:
    """Bring TAB (tab:ebay) to the front, for the user to see."""
    click.echo(_send("show_tab", app=tab)["text"])


COMMANDS = (
    look,
    click_item,
    type_text,
    keys,
    open_it,
    save_image,
    answer,
    attach,
    show,
)
