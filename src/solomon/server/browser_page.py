"""Chrome and Firefox through Solomon's extension: the desktop tools, done in the
page itself.

When the extension is there (browser_link.connected) and a desktop tool names the
browser, it is done here instead of through the Mac's accessibility: the list is
the page's own controls, a click lands on the control itself, and nothing needs a
permission. Results read as desktop_control's do, since the brain's guards read
them. Whatever this doesn't take (None) goes the Mac's way as before.

"tab:" and a tab's name (browser_tabs.py), or the start of its address, is one tab of
Chrome's: it is worked wherever it is, while the user has another in front, and nothing
meant for it goes anywhere else.
"""

from __future__ import annotations

import base64
import io
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from solomon.server import browser_link, browser_tabs
from solomon.server.desktop_shared import NOTHING, as_listed, norm, quote
from solomon.server.risk import risky_name

_TAB = "tab:"
_ANY = {"browser", "the browser", "my browser", "web browser"}
_NAMES = {
    "chrome": {"chrome", "google chrome"},
    "firefox": {"firefox", "mozilla firefox"},
}
# Keys the page itself takes. The rest are Chrome's own (cmd+t, cmd+l) or are judged
# before they are pressed (enter where it sends, delete outside a field): the Mac's way.
_PAGE_KEYS = re.compile(
    r"^(shift\+)?(esc|escape|tab|space|up|down|left|right|pageup|pagedown|home|end|"
    r"arrow(up|down|left|right)|[a-z0-9])$|^cmd\+[acvxz]$"
)
_SECRET = re.compile(r"pass(word|code)|\bpin\b|otp|cvv|card number", re.I)
_TEXT_BOXES = {"Edit", "ComboBox"}

# A browser's own side (its menus, a right-click menu, a Save window) is not the page:
# under these names the desktop tools go the Mac's way, to the browser as an app.
CHROME_ITSELF = "chrome window"
FIREFOX_ITSELF = "firefox window"
_ITSELF = {"chrome": CHROME_ITSELF, "firefox": FIREFOX_ITSELF}
_APPS = {"chrome": "Google Chrome", "firefox": "Firefox"}
_KINDS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_FOLDERS = ("Downloads", "Documents", "Desktop", "Pictures")
_UNSAFE = re.compile(r"[^\w .-]+")

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "save_image",
            "description": "Save a picture from the web page in the browser to a "
            "folder on the Mac, as the site serves it: the item's number from "
            "desktop_elements "
            "(an Image, or a link or post that holds one). No right-click is needed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "The item's number."},
                    "folder": {
                        "type": "string",
                        "description": "Downloads (the default), Documents, Desktop "
                        "or Pictures.",
                    },
                    "name": {
                        "type": "string",
                        "description": "A file name without its ending; may be empty.",
                    },
                },
                "required": ["id"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}


@dataclass
class _Page:
    """What was last listed in one browser: numbers belong to its list."""

    items: list[dict[str, Any]] = field(default_factory=list)
    password: bool = False


_PAGES = {browser: _Page() for browser in _NAMES}
_last = {"browser": ""}  # the browser whose page was last listed
_choosing = threading.Lock()  # two sessions never settle on the same tab at once


def _in_use() -> str:
    """The browser meant when none is named: the one last looked at, else the first
    that is there."""
    order = [_last["browser"], *_NAMES]
    return next((b for b in order if b and browser_link.connected(b)), "")


def _browser(app: str) -> str:
    """The browser whose page *app* names, or the one tab ("tab:..."), when the
    extension is in it."""
    if tab := _tab(app):
        return tab if browser_link.connected("chrome") else ""
    name = norm(app)
    if name in _ANY:
        return _in_use()
    named = next((b for b, names in _NAMES.items() if name in names), "")
    return named if named and browser_link.connected(named) else ""


def _tab(app: str) -> str:
    """*app* where it names one tab, by the tab's own name once it has one; else
    nothing."""
    app = app.strip()
    if not app.startswith(_TAB) or app == _TAB:
        return ""
    return _TAB + browser_tabs.named(app.removeprefix(_TAB))


def _ask(browser: str, command: str, **given: Any) -> dict[str, Any]:
    """Have the extension do *command* in *browser*'s front tab, or in the one tab."""
    if not _tab(browser):
        if browser == "chrome" and browser_tabs.session.get():
            given["taken"] = browser_tabs.taken()
        return browser_link.call(browser, command, **given)
    name = browser.removeprefix(_TAB)
    tab = browser_tabs.tab(name)
    if tab is None:
        raise browser_link.BrowserError("Look at that tab first.")
    try:
        return browser_link.call("chrome", command, tab=tab, **given)
    except browser_link.BrowserError as exc:
        if str(exc).startswith("That tab is closed"):
            browser_tabs.forget(name)
        raise


def _find(address: str) -> tuple[str, dict[str, Any]]:
    """The one open tab at *address*, now this session's: its name, and its list."""
    with _choosing:
        page = browser_link.call(
            "chrome", "elements", at=address, taken=browser_tabs.taken()
        )
        name = browser_tabs.claim(page["tab"], page.get("address") or address, address)
    return _TAB + name, page


def handles(app: str) -> bool:
    return bool(_browser(app))


def as_app(app: str) -> str:
    """What the Mac's own way calls *app*: "chrome window" is Chrome as an app, and
    "browser" the one whose page is in use."""
    name = norm(app)
    itself = next((b for b, own in _ITSELF.items() if own == name), "")
    if not itself and name in _ANY and _in_use() == "firefox":
        itself = "firefox"  # the Mac's way would look for Chrome first
    return _APPS[itself] if itself else app


def _window(browser: str, title: str) -> str:
    line = browser_link.LINES["chrome" if _tab(browser) else browser]
    return f"{title} - {line.title}"


def _number(page: _Page, given: Any) -> int | None:
    if isinstance(given, str) and given.strip().isdigit():
        given = int(given)  # models send "17" as often as 17
    ok = isinstance(given, int) and not isinstance(given, bool)
    return given if ok and 1 <= given <= len(page.items) else None


def _named(page: _Page, name: str) -> tuple[int | None, str]:
    """The one listed item called *name*, or why there isn't one."""
    want = norm(name)
    exact = [n for n, e in enumerate(page.items, 1) if norm(e["name"]) == want]
    close = exact or [n for n, e in enumerate(page.items, 1) if want in norm(e["name"])]
    if len(close) == 1:
        return close[0], ""
    if not close:
        return None, f"Nothing listed is called {quote(name)}. Call desktop_elements."
    numbers = ", ".join(f"#{n}" for n in close[:6])
    return (
        None,
        f"{len(close)} items are called {quote(name)}: {numbers}. Give a number.",
    )


def _target(page: _Page, args: dict[str, Any], key: str) -> tuple[int | None, str]:
    if args.get("id") is not None:
        n = _number(page, args["id"])
        why = f"There is no item #{args['id']}. Call desktop_elements to see the list."
        return n, "" if n else why
    name = str(args.get(key, "") or "").strip()
    return _named(page, name) if name else (None, "")


def _elements(browser: str) -> dict[str, Any]:
    name = browser.removeprefix(_TAB)
    if _tab(browser) and browser_tabs.tab(name) is None:
        browser, page = _find(name)
    else:
        page = _ask(browser, "elements")
    _PAGES[browser] = _Page(page["items"], bool(page.get("password")))
    if not _tab(browser):
        _last["browser"] = browser
    out: dict[str, Any] = {
        "window": _window(browser, page["title"]),
        **({"tab": browser} if _tab(browser) else {}),
        "elements": [
            f"#{n} {e['type']} {as_listed(e['name'])}"
            + (f" [{e['state']}]" if e["state"] else "")
            for n, e in enumerate(page["items"], 1)
        ],
    }
    if address := str(page.get("address") or ""):
        out["address"] = address.split("?")[0].split("#")[0]  # no data it may carry
    if page.get("below"):
        out["note"] = (
            f"{page['below']} of these are further down the page: a click scrolls "
            "to them. Press pagedown to read on."
        )
    if page.get("text"):
        out["text"] = page["text"]
    return {"page": out}  # untrusted, like any web page


# What a right-click brings up, for whoever looks for its menu.
_RIGHT_CLICKED = {
    "chrome": " A right-click menu is Chrome's own, not the page's: list and click it "
    f"with app '{CHROME_ITSELF}'.",
    "firefox": " Only a menu the page itself makes opens this way. For Firefox's own "
    f"right-click menu, use app '{FIREFOX_ITSELF}'.",
}


def _changed(done: dict[str, Any]) -> str:
    found = list(done.get("changed") or [])
    if new := done.get("newTab"):
        name = browser_tabs.claim(new["tab"], new["address"])
        found.append(f"it opened a new tab, now yours too: {_TAB}{name}")
    changed = "; ".join(found)
    return f"; the page changed: {changed}" if changed else f", but {NOTHING}"


def click(args: dict[str, Any]) -> str:
    """Press the item *args* numbers (also after a yes), and say what that changed."""
    browser = args.get("browser") or "chrome"
    done = _ask(
        browser,
        "click",
        number=args["number"],
        right=bool(args.get("right")),
        double=bool(args.get("double")),
    )
    file = (
        " The page asked for a file: give it one with attach_file."
        if done.get("askedForFile")
        else ""
    )
    if done.get("box") is not None:
        where = f" --app {browser}" if _tab(browser) else ""
        file = f" Answer it with: solomon answer ok{where}, or cancel."
    name = quote(args["name"])
    menu = _RIGHT_CLICKED.get(browser, "") if args.get("right") else ""
    where = _window(browser, done["title"])
    return f"Clicked {name} in {where}{_changed(done)}.{file}{menu}"


def answer(ok: bool, app: str = "") -> str:
    """Press OK or Cancel on the box the page in front, or the tab *app* names, has
    open."""
    tab = _tab(app)
    browser = tab or _in_use()
    if not browser:
        return "Solomon's extension isn't answering in the browser."
    try:
        done = _ask(browser, "answer", ok=ok)
    except browser_link.BrowserError as exc:
        return str(exc)
    where = _window(tab or browser, done["title"])
    return f"Pressed {'OK' if ok else 'Cancel'} on the box in {where}."


def _click(browser: str, args: dict[str, Any], key: str = "name") -> Any:
    page = _PAGES.setdefault(browser, _Page())
    n, why = _target(page, args, key)
    if n is None:
        return why or "Say which item to click: its number from desktop_elements."
    item = page.items[n - 1]
    bound = {
        "page": True,
        "browser": browser,
        "number": n,
        "name": item["name"] or item["type"],
        "double": bool(args.get("double")),
        "right": bool(args.get("right")),
    }
    # A text box named "Post body" only takes typing; buttons and links act.
    if item["type"] not in _TEXT_BOXES and risky_name(item["name"]):
        return {
            "confirm": f"I'm about to click “{item['name']}” in the browser. That may "
            "delete, send, buy, install or change something. Say yes to click it, or "
            "cancel.",
            "action": "click",
            "args": bound,
        }
    return click(bound)


def _type(browser: str, args: dict[str, Any]) -> str:
    text = str(args.get("text", ""))[:2000].replace("\r\n", "\n").rstrip("\n\r")
    field = str(args.get("field", "") or "")
    if _SECRET.search(field):
        return (
            "I don't type passwords, PINs, codes or card numbers. Please type that "
            "yourself."
        )
    page = _PAGES.setdefault(browser, _Page())
    n, why = _target(page, args, "field")
    if n is None and why:
        return why
    done = _ask(browser, "type", number=n, text=text, clear=bool(args.get("clear")))
    name = done.get("field") or (page.items[n - 1]["name"] if n else "")
    where = quote(name) if name else "the field"
    if n is None:
        where += " (the field that had the cursor)"
    holds = done.get("holds")
    if holds is not None and " ".join(text.split()) in " ".join(str(holds).split()):
        if " ".join(str(holds).split()) != " ".join(text.split()):
            return (
                f"Typed into {where}: the text is in the field, along with what it "
                "already held. To replace that, type again with --replace."
            )
        return f"Typed into {where}: the text is in the field."
    return (
        f"Typed into {where}, but the field does not show the text: it may not have "
        "gone in. Look at the page again."
    )


def _keys(browser: str, keys: str) -> str | None:
    combo = keys.strip().lower().replace(" ", "")
    if not _PAGE_KEYS.match(combo):
        return None
    done = _ask(browser, "keys", keys=combo)
    where = _window(browser, done["title"])
    if not done.get("changed"):
        return f"Pressed {combo} in {where}; {NOTHING}."
    return f"Pressed {combo} in {where}{_changed(done)}."


def _save_image(args: dict[str, Any]) -> str:
    tab = _tab(str(args.get("app") or ""))
    browser = _browser(tab) if tab else _in_use()
    if not browser:
        return (
            "Solomon's extension isn't answering in the browser, so this can't be "
            f"saved directly. Right-click the picture with app '{CHROME_ITSELF}' and "
            "choose Save Image As."
        )
    n = _number(_PAGES.get(browser, _Page()), args.get("id"))
    if n is None:
        return (
            f"There is no item #{args.get('id')}. Call desktop_elements to see "
            "the list."
        )
    try:
        got = _ask(browser, "image", number=n)
    except browser_link.BrowserError as exc:
        return str(exc)
    wanted = str(args.get("folder") or "Downloads").strip().title()
    folder = Path.home() / (wanted if wanted in _FOLDERS else "Downloads")
    ending = _KINDS.get(str(got.get("kind", "")).split(";")[0])
    if ending is None:
        return "That is not a picture I can save (the site sent another kind of file)."
    given = str(args.get("name") or got.get("name") or "").strip()
    stem = " ".join(_UNSAFE.sub(" ", given).split()).strip(" .")[:60] or "picture"
    path = folder / f"{stem}{ending}"
    for count in range(2, 100):  # never over a file that is there
        if not path.exists():
            break
        path = folder / f"{stem} {count}{ending}"
    folder.mkdir(exist_ok=True)
    path.write_bytes(base64.b64decode(got["base64"]))
    size = path.stat().st_size // 1024
    return f"Saved the picture as {path.name} in {folder.name} ({size} KB)."


def run(name: str, args: dict[str, Any], said: str = "") -> Any:
    """save_image, the one tool that is only the page's."""
    if name == "save_image":
        return _save_image(args)
    return f"Unknown tool {name}"


def desktop_tool(name: str, args: dict[str, Any]) -> Any:
    """A desktop tool in the page, or None when it is for the Mac's own way. The Mac's
    way works what is in front, so nothing meant for one tab is left to it."""
    tab = _tab(str(args.get("app", "") or ""))
    if tab and not _browser(tab):
        return "Solomon's extension isn't answering in Chrome: that tab can't be used."
    done = _in_page(name, args)
    if tab and done is None:
        return "Not done: that can't be done in one tab, only in the one in front."
    return done


def _in_page(name: str, args: dict[str, Any]) -> Any:
    browser = _browser(str(args.get("app", "") or ""))
    if not browser:
        return None
    try:
        if name == "desktop_elements":
            return _elements(browser)
        if name == "desktop_click":
            return _click(browser, args)
        if name == "desktop_type":
            return _type(browser, args)
        if name == "desktop_keys":
            return _keys(browser, str(args.get("keys", "")))
        if name == "desktop_point" and args.get("at") and not _tab(browser):
            # The page's picture is not the window's: a spot in it is elsewhere.
            return (
                "Nothing was clicked: in a page, click by number or by name. For a "
                f"spot, look at app '{_ITSELF[browser]}' and give it in that picture."
            )
        if name == "desktop_point":  # by its words: only what the list itself names
            quoted = re.search(
                r"[\"“‘]([^\"“”‘’]{2,80})[\"”’]", str(args.get("target", ""))
            )
            if quoted and _named(_PAGES.get(browser, _Page()), quoted.group(1))[0]:
                return _click(browser, {**args, "name": quoted.group(1)})
    except browser_link.BrowserError as exc:
        return str(exc)
    return None


def open_site(url: str) -> str | None:
    """Show *url* in the tab that already has its site, or in a new one, in the browser
    in use. None when the extension isn't there or can't: then it is opened the Mac's
    way."""
    if browser_tabs.session.get() and browser_link.connected("chrome"):
        return _open_own(url)
    browser = _in_use()
    if not browser:
        return None
    try:
        done = browser_link.call(browser, "open", url=url)
    except browser_link.BrowserError:
        return None
    how = {
        "there": "was already open; I switched to its tab",
        "moved": "opened in the tab that already had the site",
    }.get(done["was"], "opened in a new tab")
    return f"{urlparse(url).hostname} {how}: {_window(browser, done['title'])}."


def _open_own(url: str) -> str:
    """Give this session a tab at *url*, behind the one the user has in front: the tab
    that has the site already, unless another session is working in it."""
    try:
        with _choosing:
            done = browser_link.call(
                "chrome", "open", url=url, behind=True, taken=browser_tabs.taken()
            )
            name = browser_tabs.claim(done["tab"], url)
    except browser_link.BrowserError as exc:
        return str(exc)
    how = {
        "there": "was open already, and is left on its page",
        "moved": "opened in the tab that already had the site",
    }.get(done["was"], "opened in a new tab")
    return (
        f"{urlparse(url).hostname} {how}. Your tab is {_TAB}{name}: give every step "
        f"--app {_TAB}{name}, starting with `solomon look {_TAB}{name}`."
    )


def show(app: str) -> str:
    """Bring the tab *app* names to the front, for the user to see."""
    tab = _tab(app)
    if not tab or not _browser(tab):
        return "Say which tab, by its name: tab:ebay."
    try:
        done = _ask(tab, "show")
    except browser_link.BrowserError as exc:
        return str(exc)
    return f"{_window(tab, done['title'])} is in front now."


def attach(paths: list[str], app: str = "") -> str:
    """Give the page in front, or the one tab *app* names, these files, with no file
    window."""
    tab = _tab(app)
    browser = tab or _in_use()
    try:
        done = (
            _ask(tab, "attach", paths=paths)
            if tab
            else browser_link.attach(browser, paths)
        )
    except browser_link.BrowserError as exc:
        return str(exc)
    return f"Attached to the page in {_window(browser, done['title'])}{_changed(done)}."


def picture(app: str) -> str | None:
    """The page in *app* as it looks now, a base64 JPEG with each listed item's number
    on it. None with a password field on the page, or when the browser gives none."""
    from PIL import Image, ImageDraw, ImageFont

    browser = _browser(app)
    page = _PAGES.get(browser)
    if not page or page.password or not page.items:
        return None
    try:
        shot = _ask(browser, "picture")
    except browser_link.BrowserError:
        return None
    img = Image.open(io.BytesIO(base64.b64decode(shot["jpeg"]))).convert("RGB")
    k = float(shot.get("scale") or 1)
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=round(15 * k))
    for n, box in enumerate(shot.get("boxes") or [], 1):
        if not box:
            continue
        x, y = box[0] * k, box[1] * k  # the item's top-left corner
        if not (0 <= x < img.width and 0 <= y < img.height):
            continue  # further down the page
        tw = draw.textlength(str(n), font=font)
        draw.rectangle((x, y, x + tw + 4 * k, y + 16 * k), fill=(220, 0, 0))
        draw.text((x + 2 * k, y), str(n), fill="white", font=font)
    if img.width > 1600:  # as desktop_control's picture: the tags stay readable
        img = img.resize((1600, round(img.height * 1600 / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()
