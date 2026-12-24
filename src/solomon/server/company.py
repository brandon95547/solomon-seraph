"""The company's own pages: what Solomon reads before a company job, and keeps after it.

The same folder Screen Pilot's server reads (its server/files.js, work-log.js and
published-videos.js), in the same formats, so a job either of them ran is seen by
the other. Four settings in cloud-keys.env or the environment, folders with
commas between:

  SOLOMON_COMPANY_FOLDER   the company folder: its pages are read, its log written
  SOLOMON_COMPANY_READ     other folders whose documents may be read
  SOLOMON_COMPANY_FILES    other folders searched for files to upload
  SOLOMON_COMPANY_PUBLISHED  the page of published videos, if it is kept elsewhere

A path never goes to the model: files go by a number from the last search, and a
file reaches the page through Solomon's Chrome extension, or its path reaches a
file window through the clipboard.
"""

from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from solomon.server import browser_link, browser_page, mac_system
from solomon.server.provider_keys import setting

MOST_FOUND = 20
LONGEST_S = 8.0
MOST_BYTES = 1_000_000
MOST_CHARACTERS = 15_000  # every later round pays for it again
KEPT = 25  # jobs in the work log; older ones move to its archive
_READABLE = re.compile(r"\.(md|txt|csv)$", re.I)
# Not folders to a person: a photo library, an app, a project's packages.
_CLOSED = re.compile(
    r"^(\.|node_modules$)|\.(app|photoslibrary|bundle|framework)$", re.I
)
_LOG = "Work log.md"
_OLDER = Path("Work log archive") / "Older work.md"
_LOG_HEAD = (
    "# Work log\n\nWhat the AI has done, newest first. Only the last "
    f"{KEPT} jobs are here. Older ones are in {_OLDER}.\n\n"
)
_OLDER_HEAD = "# Older work\n\nMoved here from the work log, newest first.\n\n"
_PUBLISHED = Path("Media Library") / "Published videos.md"
_PUBLISHED_HEAD = (
    "# Published videos\n\nWhich platforms each video and series episode is on. If one "
    "can't go somewhere, it says why. The AI updates this page.\n"
)
_NONE = "nothing recorded yet"
_ON = re.compile(r"^\s+On:(.*)$")
_BLOCKED = re.compile(r"^\s+Can't go on:(.*)$")
NO_FOLDER = (
    "No company folder is set: add SOLOMON_COMPANY_FOLDER to cloud-keys.env to use "
    "the company's pages."
)

_S = {"type": "string"}


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


TOOLS = [
    _fn(
        "company_find",
        "Look for a company page to read, or a company file to upload, by words in its "
        "name and folders; the newest first. You get numbers, names and dates, not "
        "what is in the files.",
        {"words": {**_S, "description": 'Such as "START HERE" or "Ascension mp4".'}},
        ["words"],
    ),
    _fn(
        "company_read",
        "Read a company page found with company_find (.md, .txt or .csv).",
        {"number": {"type": "integer", "description": "Its number in company_find."}},
        ["number"],
    ),
    _fn(
        "attach_file",
        "Give the page in front a file found with company_find, where the post or "
        "form takes its photo, video or file. In Chrome it goes straight to the page "
        "and no file window opens; if the page has no place for it yet, click the "
        "page's own button for adding one and attach again.",
        {"number": {"type": "integer", "description": "Its number in company_find."}},
        ["number"],
    ),
    _fn(
        "log_work",
        "Add one line to the company's work log, once a company job is done or has "
        "stopped partway. Say what was done, where, and what is left, such as: Job 3, "
        "YouTube: posted DNA and Freedom. Ascension was already there.",
        {"entry": {**_S, "description": "One or two short sentences."}},
        ["entry"],
    ),
    _fn(
        "mark_published",
        "Keep the company's list of which platforms each video and series episode is "
        "on. For videos, call it once for each platform and status when the job ends "
        "or stops. For a series, call it after each post.",
        {
            "videos": {
                "type": "array",
                "items": _S,
                "description": "The titles, exactly as the company lists them.",
            },
            "platform": {**_S, "description": 'Such as "X" or "YouTube".'},
            "status": {
                "type": "string",
                "enum": ["published", "cannot", "removed"],
                "description": "published: there now. cannot: the platform will not "
                "take them. removed: taken down.",
            },
            "reason": {**_S, "description": "For cannot, why. Otherwise empty."},
            "posts": {
                "type": "integer",
                "description": "For a series episode, the number of the last of its "
                "posts that is up. For a video, 0.",
            },
        },
        ["videos", "platform", "status"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}

_FOUND: list[Path] = []  # the last search, by number
_writing = threading.Lock()  # two writers would each read the old page


def _folders(name: str) -> list[Path]:
    return [
        Path(os.path.expanduser(part.strip()))
        for part in setting(name).split(",")
        if part.strip()
    ]


def folder() -> Path | None:
    """The company folder, if one is set."""
    return next(iter(_folders("SOLOMON_COMPANY_FOLDER")), None)


def _readable() -> list[Path]:
    return [*_folders("SOLOMON_COMPANY_FOLDER"), *_folders("SOLOMON_COMPANY_READ")]


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^\w]+", _same(text)) if w]


def _same(text: str) -> str:
    return unicodedata.normalize("NFC", text.lower())


def _files_in(root: Path, deadline: float):  # noqa: ANN202
    try:
        entries = sorted(root.iterdir())
    except OSError:  # one that is missing or closed doesn't hide the others
        return
    for entry in entries:
        if time.time() > deadline:
            return
        if _CLOSED.search(entry.name):
            continue
        if entry.is_dir():
            yield from _files_in(entry, deadline)
        elif entry.is_file():
            yield entry


def _find(words: str) -> str:
    roots = [*_readable(), *_folders("SOLOMON_COMPANY_FILES")]
    if not roots:
        return NO_FOLDER
    wanted, deadline = _words(words), time.time() + LONGEST_S
    best, matches = 0, []
    for root in dict.fromkeys(roots):
        for path in _files_in(root, deadline):
            shown = str(Path(root.name) / path.relative_to(root))
            # A word in the file's own name counts twice: every page sits in the
            # folder "1. AI Workflows", and "workflows" should find Workflows.md.
            name = _same(path.name)
            score = sum((w in _same(shown)) + (w in name) for w in wanted)
            if score < best or (wanted and not score):
                continue
            if score > best:
                best, matches = score, []
            matches.append((path.stat().st_mtime, path, shown))
    matches.sort(key=lambda m: m[0], reverse=True)
    _FOUND[:] = [m[1] for m in matches[:MOST_FOUND]]
    if not matches:
        return "No file with those words in its name."
    lines = [
        f"{n}. {shown} ({datetime.fromtimestamp(at):%b %d, %Y})"
        for n, (at, _path, shown) in enumerate(matches[:MOST_FOUND], 1)
    ]
    more = len(matches) - MOST_FOUND
    return "\n".join(lines) + (f"\nand {more} more: add a word." if more > 0 else "")


def _numbered(number: Any) -> Path | None:
    if isinstance(number, str) and number.strip().isdigit():
        number = int(number)  # models send "3" as often as 3
    ok = isinstance(number, int) and 1 <= number <= len(_FOUND)
    return _FOUND[number - 1] if ok else None


def _read(number: Any) -> str:
    path = _numbered(number)
    if path is None:
        return "There is no file with that number. Call company_find first."
    real = path.resolve()  # a link inside a folder may lead out of it
    if not any(real.is_relative_to(root.resolve()) for root in _readable()):
        return "Documents in this folder cannot be read. This one can only be uploaded."
    if not _READABLE.search(real.name):
        return "Only .md, .txt and .csv documents can be read."
    if real.stat().st_size > MOST_BYTES:
        return "That document is too long to read."
    text = real.read_text(encoding="utf-8")
    cut = "\n(The rest is cut off.)" if len(text) > MOST_CHARACTERS else ""
    return f"The company's page {path.name}:\n{text[:MOST_CHARACTERS]}{cut}"


def _attach(number: Any) -> str:
    path = _numbered(number)
    if path is None:
        return "There is no file with that number. Call company_find first."
    if browser_link.connected():
        return f"{path.name}: {browser_page.attach([str(path)])}"
    # Without Solomon's extension in Chrome, through the site's own file window.
    mac_system.set_clipboard(str(path))
    return (
        f"The path of {path.name} is on the clipboard. Open the site's Choose File "
        "window, press cmd+shift+g, then cmd+v, then enter twice."
    )


def _one_line(text: str) -> str:
    """One line, whatever was given: it can't pass for a heading or a second entry."""
    return " ".join(str(text).split())


def _page(file: Path) -> str:
    """No file yet is an empty page; any other failure must not pass for one."""
    return file.read_text(encoding="utf-8") if file.exists() else ""


def _save(file: Path, text: str) -> None:
    """Whole or not at all: a crash halfway must not cost the page."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(file.name + ".new")
    new.write_text(text, encoding="utf-8")
    new.replace(file)


def _entries(file: Path) -> list[str]:
    return [line for line in _page(file).split("\n") if line.startswith("- ")]


def _log_work(entry: str) -> str:
    root = folder()
    if root is None:
        return NO_FOLDER
    if not _one_line(entry):
        return "Say what was done."
    now = datetime.now()
    with _writing:
        lines = [
            f"- {now:%b} {now.day}, {now.year}: {_one_line(entry)}",
            *_entries(root / _LOG),
        ]
        older, lines = lines[KEPT:], lines[:KEPT]
        if older:
            file = root / _OLDER
            _save(file, _OLDER_HEAD + "\n".join([*older, *_entries(file)]) + "\n")
        _save(root / _LOG, _LOG_HEAD + "\n".join(lines) + "\n")
    return "Added to the work log."


def _key(text: str) -> str:
    return _same(_one_line(text)).replace("’", "'")


def _listed(line: str, pattern: re.Pattern[str], separator: str) -> list[str]:
    found = pattern.match(line)
    text = _one_line(found.group(1) if found else "")
    if text == _NONE:
        return []
    return [e for e in (_one_line(part) for part in text.split(separator)) if e]


def _platform(entry: str) -> str:
    return entry.split(" (")[0]  # without the note in brackets after it


def _mark_published(args: dict[str, Any]) -> str:
    root = folder()
    if root is None:
        return NO_FOLDER
    platform, status = _one_line(args.get("platform", "")), args.get("status")
    videos = [_one_line(v) for v in args.get("videos") or [] if _one_line(v)]
    if not videos or not platform or status not in ("published", "cannot", "removed"):
        return (
            "Give the videos, the platform and a status: published, cannot or removed."
        )
    posts = args.get("posts") or 0
    reason = _one_line(re.sub(r"[;()]", " ", str(args.get("reason") or "")))
    added = []
    with _writing:
        elsewhere = setting("SOLOMON_COMPANY_PUBLISHED").strip()
        file = Path(elsewhere).expanduser() if elsewhere else root / _PUBLISHED
        lines = (_page(file) or _PUBLISHED_HEAD).rstrip().split("\n")
        for title in videos:
            at = next(
                (
                    i
                    for i, line in enumerate(lines)
                    if line.startswith("- ") and _key(line[2:]) == _key(title)
                ),
                -1,
            )
            if at < 0:
                if status == "removed":
                    continue
                at = _end_of_list(lines)
                gap = [] if at and lines[at - 1].startswith(" ") else [""]
                lines[at:at] = [*gap, f"- {title}"]
                at += len(gap)
                added.append(title)
            size, on, blocked = 0, [], []
            for line in lines[at + 1 :]:
                if _ON.match(line):
                    on = _listed(line, _ON, ",")
                elif _BLOCKED.match(line):
                    blocked = _listed(line, _BLOCKED, ";")
                else:
                    break
                size += 1
            on = [e for e in on if _key(_platform(e)) != _key(platform)]
            blocked = [e for e in blocked if _key(_platform(e)) != _key(platform)]
            if status == "published":
                on.append(f"{platform} (up to post {posts})" if posts else platform)
            if status == "cannot":
                blocked.append(f"{platform} ({reason})")
            lines[at + 1 : at + 1 + size] = [
                f"  On: {', '.join(on) or _NONE}",
                *([f"  Can't go on: {'; '.join(blocked)}"] if blocked else []),
            ]
        _save(file, "\n".join(lines) + "\n")
    new = f" New on the list: {', '.join(added)}." if added else ""
    return f"Marked in Published videos.{new}"


def _end_of_list(lines: list[str]) -> int:
    """Where a new video goes: the end of the first list, above later sections."""
    first = next((i for i, line in enumerate(lines) if line.startswith("- ")), -1)
    end = next(
        (i for i, line in enumerate(lines) if i > first and line.startswith("## ")),
        len(lines),
    )
    while end and lines[end - 1] == "":
        end -= 1
    return end


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "company_find":
        return _find(str(args.get("words", "")))
    if name == "company_read":
        return _read(args.get("number"))
    if name == "attach_file":
        return _attach(args.get("number"))
    if name == "log_work":
        return _log_work(str(args.get("entry", "")))
    if name == "mark_published":
        return _mark_published(args)
    return f"Unknown tool {name}"
