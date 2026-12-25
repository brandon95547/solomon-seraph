"""Several sessions at once, each in a tab of its own (server/browser_tabs.py)."""

from contextlib import contextmanager

import pytest

from solomon.server import browser_link, browser_page, browser_tabs


@contextmanager
def session(name):
    given = browser_tabs.session.set(name)
    try:
        yield
    finally:
        browser_tabs.session.reset(given)


@pytest.fixture(autouse=True)
def nothing_held(monkeypatch):
    monkeypatch.setattr(browser_tabs, "_held", {})
    monkeypatch.setattr(browser_page, "_PAGES", {})


@pytest.fixture
def chrome(monkeypatch):
    """A Chrome that opens tab 1, 2, 3...; every command it got is kept."""
    asked = []

    def call(browser, command, **given):
        assert browser == "chrome"
        asked.append((command, given))
        if command == "open":
            opened = len([c for c, _ in asked if c == "open"])
            return {"tab": opened, "title": "eBay", "was": "opened"}
        if command == "click" and given["number"] == 2:
            new = {"tab": 9, "address": "https://pay.ebay.com/a"}
            return {"title": "eBay", "changed": [], "newTab": new}
        items = [{"type": "Hyperlink", "name": n, "state": ""} for n in ("A", "B")]
        return {"title": "eBay", "items": items, "changed": []}

    monkeypatch.setattr(browser_link, "connected", lambda b="chrome": b == "chrome")
    monkeypatch.setattr(browser_link, "call", call)
    return asked


def test_a_tabs_name_is_its_sites_and_no_two_are_alike():
    names = [
        browser_tabs.claim(n, address)
        for n, address in enumerate(
            (
                "https://www.ebay.com/mye",
                "https://ebay.com/",
                "http://localhost:5174/#/a",
                "http://127.0.0.1:80/",
                "https://mail.google.com/mail",
            )
        )
    ]
    assert names == ["ebay", "ebay-2", "localhost-5174", "127.0.0.1-80", "mail.google"]


def test_each_session_opens_its_own_tab_and_none_lands_in_anothers(chrome):
    with session("first"):
        said = browser_page.open_site("https://ebay.com")
        assert "Your tab is tab:ebay:" in said
        assert chrome[-1][1] == {
            "url": "https://ebay.com",
            "behind": True,
            "taken": [],
        }
    with session("second"):
        assert "tab:ebay-2" in browser_page.open_site("https://ebay.com")
        assert chrome[-1][1]["taken"] == [1]
        asked = len(chrome)
        for name, args in (
            ("desktop_elements", {}),
            ("desktop_keys", {"keys": "tab"}),
        ):
            said = browser_page.desktop_tool(name, {"app": "tab:ebay", **args})
            assert "another session is working in tab:ebay" in said
        assert "another session" in browser_page.attach(["/a.png"], "tab:ebay")
        assert "another session" in browser_page.show("tab:ebay")
        assert len(chrome) == asked  # Chrome was not even asked
        browser_page.desktop_tool("desktop_keys", {"app": "tab:ebay-2", "keys": "tab"})
        assert chrome[-1] == ("keys", {"tab": 2, "keys": "tab"})
        # The tab in front may be the other session's too.
        browser_page.desktop_tool("desktop_elements", {"app": "chrome"})
        assert chrome[-1] == ("elements", {"taken": [1]})
    # The user's own voice works whatever they have in front.
    browser_page.desktop_tool("desktop_elements", {"app": "chrome"})
    assert chrome[-1] == ("elements", {})


def test_a_tab_a_click_opens_is_the_sessions_too(chrome):
    with session("first"):
        browser_page.open_site("https://ebay.com")
        browser_page.desktop_tool("desktop_elements", {"app": "tab:ebay"})
        said = browser_page.desktop_tool("desktop_click", {"app": "tab:ebay", "id": 2})
        assert "now yours too: tab:pay.ebay" in said
        assert browser_tabs.tab("pay.ebay") == 9


def test_a_tab_left_alone_is_free_again():
    with session("first"):
        browser_tabs.claim(1, "https://ebay.com")
    browser_tabs._held["ebay"].used -= browser_tabs.LEFT_S + 1
    with session("second"):
        assert browser_tabs.taken() == []
        assert browser_tabs.claim(1, "https://ebay.com") == "ebay"
    with session("first"), pytest.raises(browser_link.BrowserError):
        browser_tabs.tab("ebay")


def test_a_closed_tab_is_forgotten(chrome, monkeypatch):
    with session("first"):
        browser_page.open_site("https://ebay.com")

        def closed(*_a, **_k):
            raise browser_link.BrowserError("That tab is closed, or no longer there.")

        monkeypatch.setattr(browser_link, "call", closed)
        look = {"app": "tab:ebay"}
        assert "closed" in browser_page.desktop_tool("desktop_elements", look)
        assert browser_tabs.tab("ebay") is None
