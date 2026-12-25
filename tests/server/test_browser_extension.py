"""Chrome and Firefox through Solomon's extension: the lines to it, and the desktop
tools on it."""

import json
import queue
import re
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from solomon.server import browser_link, browser_page, browser_tabs, desktop_control

MINE = {"origin": browser_link.EXTENSION_ORIGIN, "host": "127.0.0.1:8000"}
FIREFOX = {
    "origin": "moz-extension://0f3c1a52-7d0e-4b8e-9a61-2f4f0c6f1b11",
    "host": "127.0.0.1:8000",
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(browser_link, "HELD_S", 0.2)
    for line in browser_link.LINES.values():
        monkeypatch.setattr(line, "seen", 0.0)
        monkeypatch.setattr(line, "commands", queue.Queue())  # none left from before
    app = FastAPI()
    app.include_router(browser_link.router)
    return TestClient(app)


def test_only_solomons_own_extension_on_this_mac_may_ask(client):
    for headers in (
        {"host": "127.0.0.1:8000"},  # a page, or a script: no extension's Origin
        {"origin": "chrome-extension://someoneelse", "host": "127.0.0.1:8000"},
        {"origin": "moz-extension://someoneelse", "host": "127.0.0.1:8000"},
        {"origin": FIREFOX["origin"], "host": "evil.example"},
        {"origin": browser_link.EXTENSION_ORIGIN, "host": "evil.example"},
    ):
        assert (
            client.post("/v1/solomon/browser/next", headers=headers).status_code == 403
        )
        assert (
            client.post(
                "/v1/solomon/browser/done", headers=headers, json={}
            ).status_code
            == 403
        )
    assert not browser_link.connected()
    assert client.post("/v1/solomon/browser/next", headers=MINE).json() == {}
    assert browser_link.connected()  # it asked: it is there


def test_a_command_goes_to_the_extension_and_its_answer_comes_back(client):
    got = {}

    def extension():
        job = client.post("/v1/solomon/browser/next", headers=MINE).json()
        got.update(job)
        client.post(
            "/v1/solomon/browser/done",
            headers=MINE,
            json={"id": job["id"], "result": {"title": "Home"}},
        )

    chrome = threading.Thread(target=extension)
    chrome.start()
    assert browser_link.call("chrome", "click", number=3) == {"title": "Home"}
    chrome.join()
    assert got["command"] == "click" and got["input"] == {"number": 3}


def test_what_the_extension_could_not_do_is_said(client, monkeypatch):
    def extension():
        job = client.post("/v1/solomon/browser/next", headers=MINE).json()
        client.post(
            "/v1/solomon/browser/done",
            headers=MINE,
            json={"id": job["id"], "error": "Item #3 is covered."},
        )

    chrome = threading.Thread(target=extension)
    chrome.start()
    with pytest.raises(browser_link.BrowserError, match="covered"):
        browser_link.call("chrome", "click", number=3)
    chrome.join()
    monkeypatch.setattr(browser_link, "ANSWER_S", 0.1)
    line = browser_link.LINES["chrome"]
    monkeypatch.setattr(line, "seen", time.time())
    with pytest.raises(browser_link.BrowserError, match="did not answer"):
        browser_link.call("chrome", "elements", tab=7)
    assert browser_link.connected()  # one page hangs: the extension still asks
    line.seen = time.time() - browser_link.HELD_S - 6
    with pytest.raises(browser_link.BrowserError, match="did not answer"):
        browser_link.call("chrome", "elements")
    assert not browser_link.connected()  # the Mac's own way takes over


def test_a_slow_tab_holds_up_no_other(client):
    """Both commands are handed out before either is answered."""
    calls = [
        threading.Thread(target=browser_link.call, args=("chrome", "keys"), kwargs=on)
        for on in ({"tab": 1}, {"tab": 2})
    ]
    for each in calls:
        each.start()
    jobs = [client.post("/v1/solomon/browser/next", headers=MINE).json() for _ in calls]
    assert {job["input"]["tab"] for job in jobs} == {1, 2}
    for job in jobs:
        client.post("/v1/solomon/browser/done", headers=MINE, json={"id": job["id"]})
    for each in calls:
        each.join()


PAGE = {
    "title": "Home / X",
    "password": False,
    "below": 2,
    "text": "What is happening?!",
    "items": [
        {"type": "Hyperlink", "name": "Profile", "state": ""},
        {"type": "Edit", "name": "Post text", "state": ""},
        {"type": "Button", "name": "Post", "state": "disabled"},
        {"type": "CheckBox", "name": "Apply the label", "state": "off"},
    ],
}


@pytest.fixture
def chrome(monkeypatch):
    """The extension, answering from a script; every command it got is kept."""
    asked = []

    def call(browser, command, **given):
        assert browser == "chrome"
        asked.append((command, given))
        if command == "elements":
            return PAGE
        if command == "image":
            return {"name": "Tiamat / rising", "kind": "image/jpeg", "base64": "aGk="}
        if command == "type":
            return {"title": "Home / X", "field": "Post text", "holds": given["text"]}
        return {"title": "Home / X", "changed": ["focus is now on Edit “Post text”"]}

    monkeypatch.setattr(browser_link, "connected", lambda b="chrome": b == "chrome")
    monkeypatch.setattr(browser_link, "call", call)
    monkeypatch.setattr(
        desktop_control._os, "permission_problem", lambda: "NO PERMISSION"
    )
    return asked


def test_the_browser_is_listed_and_used_through_the_extension(chrome):
    """With no Accessibility permission at all: the page needs none."""
    page = desktop_control.run("desktop_elements", {"app": "browser"}, "")["page"]
    assert page["window"] == "Home / X - Google Chrome"
    assert page["elements"][:3] == [
        "#1 Hyperlink Profile",
        "#2 Edit Post text",
        "#3 Button Post [disabled]",
    ]
    assert page["text"] == "What is happening?!" and "further down" in page["note"]

    # a number written as text is the number
    said = desktop_control.run("desktop_click", {"app": "browser", "id": "1"}, "")
    assert said == (
        "Clicked “Profile” in Home / X - Google Chrome; the page changed: focus is "
        "now on Edit “Post text”."
    )
    assert chrome[-1] == ("click", {"number": 1, "right": False, "double": False})

    said = desktop_control.run(
        "desktop_type", {"app": "browser", "id": 2, "text": "Hello"}, ""
    )
    assert said == "Typed into “Post text”: the text is in the field."
    said = desktop_control.run("desktop_keys", {"app": "browser", "keys": "esc"}, "")
    assert said.startswith("Pressed esc in Home / X - Google Chrome; the page changed")


def test_a_risky_click_in_the_page_still_waits_for_a_yes(chrome):
    desktop_control.run("desktop_elements", {"app": "browser"}, "")
    held = desktop_control.run("desktop_click", {"app": "browser", "name": "Post"}, "")
    assert held["action"] == "click" and "Post" in held["confirm"]
    assert chrome[-1][0] == "elements"  # nothing was clicked yet
    said = desktop_control.execute("click", held["args"])
    assert said.startswith("Clicked “Post” in Home / X") and chrome[-1][0] == "click"


def test_a_click_that_opens_a_box_says_so_and_the_box_is_answered(chrome, monkeypatch):
    """A confirm box left the click waiting until it gave up."""
    desktop_control.run("desktop_elements", {"app": "browser"}, "")
    scripted = browser_link.call

    def call(browser, command, **given):
        if command == "click":
            words = "a confirm box says “Delete this service?”"
            return {
                "title": "Home / X",
                "changed": [words],
                "box": "Delete this service?",
            }
        if command == "answer":
            assert given == {"ok": True}
            return {"title": "Home / X", "box": "Delete this service?"}
        return scripted(browser, command, **given)

    monkeypatch.setattr(browser_link, "call", call)
    said = desktop_control.run("desktop_click", {"app": "browser", "id": 1}, "")
    assert "Delete this service?" in said and "solomon answer ok" in said
    assert browser_page.answer(True, "browser") == (
        "Pressed OK on the box in Home / X - Google Chrome."
    )


def test_typing_beside_old_text_says_how_to_replace_it(chrome, monkeypatch):
    """“The text is in the field” hid that the old title was still there too."""
    desktop_control.run("desktop_elements", {"app": "browser"}, "")
    monkeypatch.setattr(
        browser_link,
        "call",
        lambda _b, _c, **given: {
            "title": "Home / X",
            "field": "Post text",
            "holds": "Old " + given["text"],
        },
    )
    said = desktop_control.run(
        "desktop_type", {"app": "browser", "id": 2, "text": "New"}, ""
    )
    assert "--replace" in said


def test_chromes_own_keys_and_other_apps_go_the_macs_way(chrome):
    assert (
        browser_page.desktop_tool("desktop_keys", {"app": "browser", "keys": "cmd+t"})
        is None
    )
    assert (
        browser_page.desktop_tool("desktop_keys", {"app": "browser", "keys": "enter"})
        is None
    )
    assert browser_page.desktop_tool("desktop_elements", {"app": "Finder"}) is None
    assert desktop_control.run("desktop_elements", {"app": "Finder"}, "") == (
        "NO PERMISSION"
    )


def test_an_item_that_is_not_listed_is_refused_before_chrome_is_asked(chrome):
    desktop_control.run("desktop_elements", {"app": "browser"}, "")
    said = desktop_control.run("desktop_click", {"app": "browser", "id": 9}, "")
    assert said.startswith("There is no item #9") and chrome[-1][0] == "elements"
    said = desktop_control.run("desktop_click", {"app": "browser", "name": "p"}, "")
    assert "items are called" in said and "#1" in said


def test_a_picture_on_the_page_is_saved_without_a_right_click(
    chrome, tmp_path, monkeypatch
):
    """Solomon could not right-click a post's picture to save it."""
    monkeypatch.setattr(browser_page.Path, "home", lambda: tmp_path)
    desktop_control.run("desktop_elements", {"app": "browser"}, "")
    args = {"id": "1", "folder": "documents"}
    assert browser_page.run("save_image", args) == (
        "Saved the picture as Tiamat rising.jpg in Documents (0 KB)."
    )
    assert browser_page.run("save_image", args).startswith(
        "Saved the picture as Tiamat rising 2.jpg"
    )  # never over a file that is there
    assert (tmp_path / "Documents" / "Tiamat rising.jpg").read_bytes() == b"hi"
    assert browser_page.run("save_image", {"id": 40}).startswith("There is no item")


def test_chromes_own_menus_are_reached_as_an_app(chrome, monkeypatch):
    """With the extension there, 'browser' is the page; Chrome's menus are the Mac's."""
    said = desktop_control.run(
        "desktop_click", {"app": "browser", "id": 1, "right": True}, ""
    )
    assert "app 'chrome window'" in said
    asked = []
    monkeypatch.setattr(desktop_control._os, "permission_problem", lambda: "")
    monkeypatch.setattr(
        desktop_control, "_window", lambda app: asked.append(app) or None
    )
    desktop_control.run("desktop_elements", {"app": "Chrome window"}, "")
    assert asked == ["Google Chrome"]


def test_an_outdated_extension_is_told_to_reload(client, monkeypatch):
    monkeypatch.setattr(browser_link, "_version", lambda: "0.2.0")
    old = client.post("/v1/solomon/browser/next", headers=MINE, json={"version": "0.1"})
    assert old.json()["command"] == "reload" and not browser_link.connected()
    now = client.post(
        "/v1/solomon/browser/next", headers=MINE, json={"version": "0.2.0"}
    )
    assert now.json() == {} and browser_link.connected()
    assert not browser_link.outdated()
    # the first extension sent no version and cannot reload itself: the user is told
    client.post("/v1/solomon/browser/next", headers=MINE)
    assert browser_link.outdated()


def test_a_website_opens_in_the_tab_that_has_it(monkeypatch):
    """x.com/skylanex_ opened a second X tab each time: only the extension knows
    the tabs' addresses. Without it, the Mac's own way."""
    from solomon.server import pc_control

    asked, opened = [], []

    def chrome(_browser, command, **given):
        asked.append((command, given["url"]))
        return {"title": "Profile / X", "was": "moved"}

    monkeypatch.setattr(browser_link, "connected", lambda b="chrome": b == "chrome")
    monkeypatch.setattr(browser_link, "call", chrome)
    monkeypatch.setattr(pc_control.webbrowser, "open", opened.append)
    monkeypatch.setattr(pc_control, "_OPENED", {})
    said = pc_control.run("open_website", {"url_or_search": "x.com/someone"}, "")
    assert asked == [("open", "https://x.com/someone")] and not opened
    assert "in the tab that already had the site" in said
    # an address that carries data to a site nobody named still waits
    held = pc_control.run("open_website", {"url_or_search": "a-b.com/?q=1"}, "")
    assert "confirm" in held and len(asked) == 1
    monkeypatch.setattr(browser_link, "connected", lambda _b="": False)
    pc_control.run("open_website", {"url_or_search": "x.com/someone"}, "")
    assert opened == ["https://x.com/someone"]


def test_the_page_says_its_address_without_the_data_in_it(monkeypatch):
    page = {"title": "A", "address": "https://x.com/a/1?token=s#t", "items": []}
    monkeypatch.setattr(browser_link, "call", lambda *_a, **_k: page)
    assert browser_page._elements("chrome")["page"]["address"] == "https://x.com/a/1"


@pytest.fixture
def both(monkeypatch):
    """The extension in both browsers; `there` says which are open."""
    asked, there = [], {"chrome", "firefox"}

    def call(browser, command, **given):
        asked.append((browser, command, given))
        if command == "elements":
            return PAGE | {"title": f"In {browser}"}
        return {"title": f"In {browser}", "changed": ["it opened"]}

    monkeypatch.setattr(
        browser_link, "connected", lambda b="": b in there if b else bool(there)
    )
    monkeypatch.setattr(browser_link, "call", call)
    monkeypatch.setattr(browser_page, "_last", {"browser": ""})
    monkeypatch.setattr(
        browser_page, "_PAGES", {b: browser_page._Page() for b in ("chrome", "firefox")}
    )
    return asked, there


def test_each_browser_has_its_own_line(client):
    """Firefox is not handed what Chrome was asked, and is there on its own."""
    assert client.post("/v1/solomon/browser/next", headers=FIREFOX).json() == {}
    assert browser_link.connected("firefox") and browser_link.connected()
    assert not browser_link.connected("chrome")
    # its package can't be renewed by a reload: another version still works
    old = client.post(
        "/v1/solomon/browser/next", headers=FIREFOX, json={"version": "0.1"}
    )
    assert old.json() == {} and browser_link.connected("firefox")
    browser_link.LINES["chrome"].commands.put({"id": 1, "command": "click"})
    try:
        assert client.post("/v1/solomon/browser/next", headers=FIREFOX).json() == {}
    finally:
        browser_link.LINES["chrome"].commands.get_nowait()


def test_a_browser_is_worked_by_its_name(both):
    asked, there = both
    page = desktop_control.run("desktop_elements", {"app": "Firefox"}, "")["page"]
    assert page["window"] == "In firefox - Mozilla Firefox"
    # "browser" is the one last looked at, and its numbers are its own
    desktop_control.run("desktop_click", {"app": "browser", "id": 1}, "")
    assert asked[-1][:2] == ("firefox", "click")
    said = desktop_control.run("desktop_click", {"app": "chrome", "id": 1}, "")
    assert said.startswith("There is no item #1")
    # a click that waited for a yes is done where it was asked
    held = desktop_control.run("desktop_click", {"app": "firefox", "name": "Post"}, "")
    desktop_control.run("desktop_elements", {"app": "chrome"}, "")
    desktop_control.execute("click", held["args"])
    assert asked[-1][:2] == ("firefox", "click")
    there.discard("chrome")
    assert browser_page.as_app("browser") == "Firefox"
    assert browser_page.as_app("firefox window") == "Firefox"
    assert browser_page.as_app("Finder") == "Finder"


def test_firefox_gets_a_files_bytes_and_chrome_its_path(both, tmp_path, monkeypatch):
    asked, _ = both
    file = tmp_path / "note.txt"
    file.write_bytes(b"hi")
    browser_page.attach([str(file)])
    assert asked[-1] == ("chrome", "attach", {"paths": [str(file)]})
    desktop_control.run("desktop_elements", {"app": "firefox"}, "")
    browser_page.attach([str(file)])
    sent = {"name": "note.txt", "kind": "text/plain", "base64": "aGk="}
    assert asked[-1] == ("firefox", "attach", {"files": [sent]})
    monkeypatch.setattr(browser_link, "MOST_FILE_BYTES", 1)
    assert "at most" in browser_page.attach([str(file)])


def test_the_firefox_package_holds_all_it_imports(tmp_path):
    from scripts.build_firefox_extension import build

    build(tmp_path)
    folder = tmp_path / "firefox"
    manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    assert manifest["version"] == browser_link._version()
    todo, seen = [folder / "firefox/background.js"], set()
    while todo:
        file = todo.pop()
        seen.add(file)
        for name in re.findall(r"from '(\.[^']+)'", file.read_text("utf-8")):
            if (other := (file.parent / name).resolve()) not in seen:
                todo.append(other)
    assert {f.resolve() for f in folder.rglob("*.js")} == {f.resolve() for f in seen}


def test_one_tab_is_worked_by_its_address_and_nothing_goes_elsewhere(monkeypatch):
    asked = []

    def call(browser, command, **given):
        asked.append((browser, command, given))
        return {**PAGE, "tab": 7} if command == "elements" else {"title": "Home / X"}

    monkeypatch.setattr(browser_link, "call", call)
    monkeypatch.setattr(browser_link.LINES["chrome"], "seen", 9e12)
    monkeypatch.setattr(browser_page, "_PAGES", {})
    monkeypatch.setattr(browser_tabs, "_held", {})
    tab = {"app": "tab:x.com/home"}

    # Nothing was listed in it yet: no number of another page's counts.
    assert "no item" in browser_page.desktop_tool("desktop_click", {**tab, "id": 1})
    assert asked == []
    browser_page.desktop_tool("desktop_elements", tab)
    assert asked.pop() == ("chrome", "elements", {"at": "x.com/home", "taken": []})
    said = browser_page.desktop_tool("desktop_click", {**tab, "id": 1})
    assert said.startswith("Clicked “Profile” in Home / X")
    assert asked[-1][1] == "click" and asked.pop()[2]["tab"] == 7
    browser_page.desktop_tool("desktop_keys", {**tab, "keys": "pagedown"})
    assert asked.pop()[2] == {"tab": 7, "keys": "pagedown"}
    browser_page.attach(["/a.png"], tab["app"])
    assert asked.pop() == ("chrome", "attach", {"tab": 7, "paths": ["/a.png"]})

    # The Mac's own way works what is in front: never for a tab.
    said = browser_page.desktop_tool("desktop_keys", {**tab, "keys": "enter"})
    assert said.startswith("Not done")
    monkeypatch.setattr(browser_link.LINES["chrome"], "seen", 0.0)
    said = browser_page.desktop_tool("desktop_click", {**tab, "id": 1})
    assert "isn't answering" in said and asked == []
    monkeypatch.setattr(browser_link.LINES["firefox"], "seen", 9e12)
    assert "isn't answering" in browser_page.run("save_image", {**tab, "id": 1})
    assert asked == []  # not the page in the other browser either
