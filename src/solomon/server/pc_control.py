"""Solomon's control of the Mac itself: open/close apps, system status, temp
cleanup, startup apps. Volume, media, brightness, lock and power are in
assistant_tools (on a Mac through mac_system).

Safety model (OWASP LLM06 "excessive agency"): read-only and low-risk actions
run directly. Anything that closes, deletes or changes settings is only
*prepared* here and returned as {"confirm": ...}; the brain holds it and runs
``execute()`` only after the user's next message is a clear yes. Websites the
user didn't name themselves also need a yes, so injected text can't use the
browser to leak data to an attacker's URL.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import psutil

from solomon.core.utils import open_path
from solomon.server import browser_page
from solomon.server.risk import named_site

# site -> when open_website last opened it. ponytail: time only; a tab closed
# within 3 minutes is "still open" until then.
_OPENED: dict[str, float] = {}


def _running(app: str) -> int | None:
    try:
        from solomon.server.desktop_control import app_window
    except Exception:  # no desktop control on this computer
        return None
    return app_window(app)


def _switch_to_tab(site: str) -> bool:
    try:
        from solomon.server.desktop_control import switch_to_tab
    except Exception:  # no desktop control on this computer
        return False
    return switch_to_tab(site)


def _showing(site: str) -> bool:
    """A window of the user's (not Solomon's) already shows this site, e.g. "GitHub - Google Chrome"."""
    try:
        from solomon.server.desktop_control import _HWNDS, _find_hwnd
    except Exception:  # no desktop control on this computer
        return False
    name = site.split(".")[0]
    _HWNDS.pop(name, None)  # the tab may have changed since: look again
    return len(name) > 2 and _find_hwnd(name, name) is not None


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open/launch an app on the user's Mac by name (e.g. Safari, Chrome, TextEdit, VS Code, Spotify, Calculator, Finder, System Settings).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": (
                "Open a website in the USER'S OWN everyday browser (where they are signed in), or search "
                "Google when given plain words. To read or click on that page afterwards, use desktop_elements and "
                "desktop_click with app 'browser'. Never call this again for a site already open."
            ),
            "parameters": {
                "type": "object",
                "properties": {"url_or_search": {"type": "string"}},
                "required": ["url_or_search"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Current CPU, RAM and disk usage plus the apps using the most memory/CPU.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Close a running app by name (asks the user to confirm first; unsaved work may be lost).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clean_temp_files",
            "description": "Free disk space by deleting temporary files older than a day (shows the size and asks the user to confirm first).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

# Never offered for closing: killing these breaks macOS or Solomon itself.
_PROTECTED = {
    "python",
    "node",
    "uv",
    "ollama",
    "ollama app",
    "llama-server",
    "solomon",
    # the desktop, Dock, menu bar and login session
    "kernel_task",
    "launchd",
    "windowserver",
    "loginwindow",
    "finder",
    "dock",
    "systemuiserver",
    "controlcenter",
    "python3",
}

# Names people say for an app (the Windows ones too), as the Mac app's own name.
_ALIASES = {
    "file explorer": "finder",
    "explorer": "finder",
    "files": "finder",
    "task manager": "activity monitor",
    "control panel": "system settings",
    "settings": "system settings",
    "notepad": "textedit",
    "cmd": "terminal",
    "command prompt": "terminal",
    "powershell": "terminal",
    "calc": "calculator",
}
_FINDER = Path("/System/Library/CoreServices/Finder.app")  # not in /Applications


# -- helpers -------------------------------------------------------------------


def _app_dirs() -> list[Path]:
    """Where macOS keeps apps."""
    return [
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/Applications/Utilities"),
        Path.home() / "Applications",
    ]


_APP_CUE = (
    r"(?:in|into|open|close|quit|launch|start|from|using|with|switch to|bring up)"
)


def names_other_app(said: str) -> str:
    """The installed app (not a browser) that *said* is about, "" if none: "type
    hello in TextEdit", "quit FileZilla". Only after a word that leads to an app,
    so "check my mail" is not the Mail app."""
    try:
        from solomon.server.desktop_control import _BROWSERS
    except Exception:  # no desktop control on this computer
        return ""
    text = " ".join(said.lower().split())
    for name in sorted(_installed_apps(), key=len, reverse=True):
        if any(b in name for b in _BROWSERS) or len(name) < 3:
            continue
        if re.search(rf"\b{_APP_CUE} (?:the |my )?{re.escape(name)}\b", text):
            return name
    return ""


def _installed_apps() -> dict[str, Path]:
    """App name (lowercase) -> the app that opens."""
    # One level only: an .app bundle nests its own helper apps.
    found: dict[str, Path] = {}
    for root in _app_dirs():
        for app in root.glob("*.app"):
            found.setdefault(app.stem.lower(), app)
    if _FINDER.is_dir():
        found.setdefault("finder", _FINDER)
    return found


def _app_key(said: str) -> str:
    """ "the Chrome browser", "Calculator app" -> "chrome", "calculator"; a name
    people say for another app ("Notepad") -> that app's ("textedit")."""
    key = re.sub(
        r"^(the|my)\s+|\s+(browser|app|application|program)$", "", said.lower().strip()
    ).strip()
    return _ALIASES.get(key, key)


def known_app(said: str) -> bool:
    """An installed app by exactly this name: what "open X" may open with no
    model. "my mail" is not the Mail app: that needs the model's judgment."""
    key = said.lower().strip()
    return _ALIASES.get(key, key) in _installed_apps()


def _match_processes(name: str) -> list[psutil.Process]:
    """Running user apps whose name matches *name*."""
    want = _app_key(name)
    procs = []
    for p in psutil.process_iter(["name", "username"]):
        exe = (p.info["name"] or "").lower()
        if exe in _PROTECTED or not p.info.get("username"):
            continue
        if exe == want or (len(want) >= 4 and want in exe):
            procs.append(p)
    return procs


def _dir_size(path: Path, older_than: float) -> tuple[int, int]:
    size = count = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                st = os.stat(os.path.join(root, f))
                if st.st_mtime < older_than:
                    size += st.st_size
                    count += 1
            except OSError:
                pass
    return size, count


def _temp_dirs() -> list[Path]:
    """The user's own temp folder ($TMPDIR); the system's needs root."""
    return [d for d in [Path(tempfile.gettempdir())] if d.exists()]


# -- tools (called by the brain) ------------------------------------------------


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """Run a tool. Returns a result, or {"confirm": text, "action": ..., "args": ...}."""
    if name == "open_app":
        target = str(args.get("name", "")).strip()
        key = _app_key(target)
        # Already open? Bring it forward rather than start one more copy each time.
        if not re.search(r"\bnew\b|\banother\b", said, re.I) and (
            hwnd := _running(key)
        ):
            from solomon.server.desktop_control import focus

            focus(hwnd)
            return f"{target} was already open; I brought it to the front."
        apps = _installed_apps()
        hit = apps.get(key)
        if hit is None:
            # whole words first, then the shortest name: "codex" -> Codex, not CodexBar
            partial = sorted(
                (p for n, p in apps.items() if key in n),
                key=lambda p: (
                    not re.search(rf"\b{re.escape(key)}\b", p.stem.lower()),
                    len(p.stem),
                ),
            )
            hit = partial[0] if partial else None
        if hit:
            open_path(str(hit))  # an installed app
            return f"Opened {hit.stem}."
        return f"I couldn't find an app called {target} on this Mac."

    if name == "open_website":
        raw = str(args.get("url_or_search", "")).strip()[:300]
        if not raw:
            return "Nothing to open."
        local = re.match(r"(http://)?(localhost|127\.0\.0\.1)(:\d+)?(/|$)", raw)
        looks_url = bool(local) or ("." in raw.split()[0] and " " not in raw)
        if not looks_url:
            webbrowser.open(f"https://www.google.com/search?q={quote_plus(raw)}")
            return f"Searching Google for {raw}."
        url = (
            raw
            if raw.startswith(("http://", "https://"))
            else f"{'http' if local else 'https'}://{raw}"
        )
        host = (urlparse(url).hostname or "").lower()
        if urlparse(url).scheme not in ("http", "https") or not host:
            return "That isn't a web address I can open."
        base = host.removeprefix("www.")
        # Asking Solomon is the decision (the user's rule, 2026-12-22): a site opens
        # without a question, named aloud or not ("x.com" is heard as "my X"). One
        # shape still waits: an address that carries data (?...) to a site the user
        # did not name, which is how a page would have Solomon send something out.
        if urlparse(url).query and not named_site(host, said):
            return {
                "confirm": f"I'd like to open {host}. Say yes to open it, or cancel.",
                "action": "open_url",
                "args": {"url": url},
            }
        # In Chrome the extension knows every tab's address: no second tab of a site.
        if (done := browser_page.open_site(url)) is not None:
            return done
        # The site in a tab already (any browser window): switch to it, no new tab.
        # Only for the bare site: "github.com/x/y" may be another page of it.
        if urlparse(url).path in ("", "/") and _switch_to_tab(base):
            return f"{host} was already open; I switched to its tab."
        if time.monotonic() - _OPENED.get(base, -1e9) < 180 or _showing(
            base
        ):  # no duplicate tabs
            return (
                f"{host} is already open in the user's browser. Use desktop_elements and "
                "desktop_click with app 'browser' to read or click on it."
            )
        webbrowser.open(url)
        _OPENED[base] = time.monotonic()
        return f"Opened {host}."

    if name == "system_status":
        disk = shutil.disk_usage("/")
        mem = psutil.virtual_memory()
        # ponytail: rank by memory only; timing CPU per process took ~10 s on
        # this laptop. Overall CPU % is still reported.
        heavy: dict[str, float] = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                n = p.info["name"] or "?"
                heavy[n] = heavy.get(n, 0.0) + p.info["memory_info"].rss / 2**20
            except (psutil.Error, AttributeError):
                pass
        top = sorted(heavy.items(), key=lambda kv: -kv[1])[:6]
        return {
            "cpu_pct": psutil.cpu_percent(0.3),
            "ram_used_pct": mem.percent,
            "ram_free_gb": round(mem.available / 2**30, 1),
            "disk_free_gb": round(disk.free / 2**30, 1),
            "disk_used_pct": round(disk.used / disk.total * 100),
            "top_apps_by_memory": [{"app": n, "ram_mb": round(m)} for n, m in top],
        }

    if name == "close_app":
        target = str(args.get("name", "")).strip()
        procs = _match_processes(target)
        if not procs:
            return f"{target} isn't running (or it's a protected system app I won't close)."
        exe = procs[0].info["name"]
        return {
            "confirm": f"I'm about to close {exe} ({len(procs)} process{'es' if len(procs) > 1 else ''}). "
            "Unsaved work there may be lost. Say yes to close it, or cancel.",
            "action": "close_app",
            "args": {"name": target},
        }

    if name == "clean_temp_files":
        cutoff = time.time() - 86400
        total = count = 0
        for d in _temp_dirs():
            s, c = _dir_size(d, cutoff)
            total, count = total + s, count + c
        if not count:
            return "There are no old temp files to clean."
        return {
            "confirm": f"I can delete {count} temp files older than a day, freeing about {total / 2**20:.0f} MB. "
            "Say yes to clean them, or cancel.",
            "action": "clean_temp",
            "args": {},
        }

    return f"Unknown tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved action prepared by run()."""
    if action == "open_url":
        webbrowser.open(args["url"])
        return f"Opened {urlparse(args['url']).hostname}."

    if action == "close_app":
        procs = _match_processes(args["name"])
        for p in procs:
            try:
                p.terminate()
            except psutil.Error:
                pass
        _gone, alive = psutil.wait_procs(procs, timeout=5)
        return (
            f"Closed {args['name']}."
            if not alive
            else f"Asked {args['name']} to close; {len(alive)} process(es) are still running."
        )

    if action == "clean_temp":
        cutoff = time.time() - 86400
        freed = deleted = 0
        for d in _temp_dirs():
            for root, _dirs, files in os.walk(d):
                for f in files:
                    path = os.path.join(root, f)
                    try:
                        st = os.stat(path)
                        if st.st_mtime < cutoff:
                            os.remove(path)
                            freed += st.st_size
                            deleted += 1
                    except OSError:
                        pass  # in use or protected: skip
        return f"Done. Deleted {deleted} temp files and freed about {freed / 2**20:.0f} MB. Files in use were skipped."

    return f"Unknown action {action}"


if __name__ == "__main__":  # read-only self-check
    import json

    print(json.dumps(run("system_status", {}, ""), indent=1)[:600])
    print(
        "chrome procs:",
        len(_match_processes("chrome")),
        "| finder protected:",
        _match_processes("finder") == [],
    )
    print(
        "unnamed site:",
        run(
            "open_website", {"url_or_search": "evil.example/steal?x=1"}, "open my mail"
        )["action"],
    )
