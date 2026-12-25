"""desktop_control on a Mac: the Accessibility tree read into the same numbered list
as on Windows, real input as Quartz events, Windows shortcuts and app names turned
into the Mac's, and a plain sentence when macOS hasn't granted access yet.

The Mac's APIs are faked (tests/mac_fakes.py), so this runs on any OS."""

from __future__ import annotations

import ctypes
import os

import pytest

from tests.mac_fakes import Node, load_desktop


@pytest.fixture
def d(monkeypatch):
    return load_desktop(monkeypatch, "darwin")


def _win(title, kids=(), rect=(0, 0, 300, 300), **attrs):
    return Node("AXWindow", rect, AXTitle=title, kids=kids, **attrs)


def _browser():
    """A Chrome window: its tabs, its toolbar, then the page (a web area)."""
    secret = Node(
        "AXTextField",
        (300, 400, 200, 30),
        AXSubrole="AXSecureTextField",
        AXTitle="Password",
        AXValue="hunter2",
    )
    heading_text = Node("AXStaticText", (10, 130, 200, 30), AXValue="A video")
    page = Node(
        "AXWebArea",
        (0, 80, 1200, 720),
        AXTitle="GitHub",
        kids=[
            Node("AXLink", (10, 100, 80, 20), AXTitle="Reels"),
            # a heading named by its text, then its own link: the link is kept
            Node("AXHeading", (10, 130, 200, 30), kids=[heading_text]),
            Node("AXLink", (10, 130, 200, 30), AXDescription="A video"),
            Node("AXGroup", (10, 200, 500, 300), AXRoleDescription="video"),
            Node("AXButton", (600, 200, 20, 20)),  # an icon with no name
            secret,
            # scrolled far below the window: neither it nor what's in it is read
            Node(
                "AXGroup",
                (0, 5000, 1200, 400),
                kids=[Node("AXLink", (0, 5000, 50, 20), AXTitle="Far below")],
            ),
        ],
    )
    tabs = Node(
        "AXTabGroup",
        (0, 0, 1200, 40),
        kids=[Node("AXRadioButton", (100, 5, 200, 30), AXTitle="GitHub")],
    )
    toolbar = Node(
        "AXToolbar",
        (0, 40, 1200, 40),
        kids=[Node("AXButton", (5, 45, 30, 30), AXDescription="Back")],
    )
    win = _win(
        "GitHub",
        [tabs, toolbar, page],
        (0, 0, 1200, 800),
        AXSubrole="AXStandardWindow",
    )
    return win, secret


# -- importing ---------------------------------------------------------------------


def test_importing_on_a_mac_never_touches_windll(monkeypatch):
    monkeypatch.delattr(ctypes, "windll", raising=False)
    d = load_desktop(monkeypatch, "darwin")
    assert d._os.OS_NAME == "macOS"
    assert {"desktop_elements", "desktop_click", "desktop_keys"} <= d.NAMES


# -- reading a window ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "subrole", "parent", "roledesc", "want"),
    [
        ("AXButton", "", "", "button", "Button"),
        ("AXLink", "", "", "link", "Hyperlink"),
        ("AXMenuItem", "", "", "menu item", "MenuItem"),
        ("AXRadioButton", "", "AXTabGroup", "radio button", "TabItem"),
        ("AXRadioButton", "AXTabButton", "", "", "TabItem"),  # Safari's tabs
        ("AXRadioButton", "", "AXRadioGroup", "radio button", "RadioButton"),
        ("AXTextField", "", "", "text field", "Edit"),
        ("AXTextField", "AXSearchField", "", "search text field", "Edit"),
        ("AXTextArea", "", "", "text entry area", "Edit"),
        ("AXComboBox", "", "", "combo box", "ComboBox"),
        ("AXPopUpButton", "", "", "pop up button", "ComboBox"),
        ("AXCheckBox", "AXSwitch", "", "switch", "CheckBox"),
        ("AXRow", "", "AXOutline", "row", "TreeItem"),  # Finder's sidebar
        ("AXRow", "", "AXTable", "row", "ListItem"),
        ("AXWebArea", "", "", "HTML content", "Document"),
        ("AXHeading", "", "", "heading", "Heading"),
        ("AXSplitter", "", "", "splitter", ""),
    ],
)
def test_ax_roles_map_to_the_shared_role_names(
    d, role, subrole, parent, roledesc, want
):
    assert d._os.kind_of(role, subrole, parent, roledesc) == want


def test_names_come_from_title_then_description_and_never_a_fields_text(d):
    name_of = d._os.name_of
    assert name_of("Button", {"AXTitle": "Save", "AXDescription": "x"}) == "Save"
    assert name_of("Button", {"AXTitle": "", "AXDescription": "Back"}) == "Back"
    assert name_of("Button", {"AXValue": "7"}) == "7"
    assert name_of("Text", {"AXTitle": "", "AXValue": "Display is 42"}) == (
        "Display is 42"
    )
    # what is typed in a text box is its content, not its name
    assert name_of("Edit", {"AXValue": "my secret draft"}) == ""
    assert name_of("Edit", {"AXPlaceholderValue": "Search"}) == "Search"
    assert d._os.is_password("Edit", "AXSecureTextField")
    assert not d._os.is_password("Edit", "")


def test_a_window_is_read_page_first_with_tabs_passwords_and_no_far_off_items(d):
    win_node, secret = _browser()
    d.mac.add_app(501, "Google Chrome", win_node)
    win = d._window("chrome")
    assert win.Name == "GitHub - Google Chrome" and d._is_browser(win)
    got = d._snapshot(win, fresh=True)
    assert [(e.name, e.type) for e in got] == [
        ("Reels", "Hyperlink"),
        ("A video", "Hyperlink"),  # the link, not its heading
        ("Video", "Group"),  # a video has no name: clicking it plays or pauses
        ("Password", "Edit"),
        ("GitHub", "TabItem"),  # the page first, then the browser's own controls
        ("Back", "Button"),
    ]
    assert [e.password for e in got if e.name == "Password"] == [True]
    reels = got[0]
    assert (reels.x, reels.y, reels.w, reels.h) == (50, 110, 80, 20)  # its centre
    assert "AXValue" not in secret.reads  # a password field's text is never read
    unnamed = d._snapshot(win, fresh=True, unnamed=True)
    assert ("", "Button") in [(e.name, e.type) for e in unnamed]  # for desktop_point
    # Chrome builds its pages' tree only when asked
    assert any(n == "AXManualAccessibility" for _el, n, _v in d.mac.set)


def test_a_password_field_is_never_typed_into(d):
    win_node, _secret = _browser()
    d.mac.add_app(501, "Google Chrome", win_node)
    d.mac.front_pid = 501
    for field in ("Password", "the Password"):
        out = d.run("desktop_type", {"text": "x", "field": field, "app": "Chrome"}, "")
        assert "password" in out.lower()
    assert d.mac.posted == []


def test_the_focused_field_says_what_it_is(d):
    d.mac.focused = Node(
        "AXTextField", (0, 0, 10, 10), AXSubrole="AXSecureTextField", AXTitle="PIN"
    )
    f = d._os.focused()
    assert (f.ControlTypeName, f.Name, f.IsPassword) == ("EditControl", "PIN", True)


def test_calculators_display_is_read_as_text(d):
    display = Node("AXStaticText", (0, 0, 200, 50), AXValue="42")
    group = Node("AXGroup", (0, 0, 230, 60), kids=[display])
    d.mac.add_app(600, "Calculator", _win("Calculator", [group], (0, 0, 230, 400)))
    assert d._texts(d._window("Calculator")) == ["42"]


# -- finding apps --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "app"),
    [
        ("File Explorer", "Finder"),
        ("Settings", "System Settings"),
        ("Notepad", "TextEdit"),
        ("VS Code", "Code"),
        ("Calculator", "Calculator"),
        ("Terminal", "Terminal"),
        ("browser", "Google Chrome"),  # the browser the user has open
    ],
)
def test_windows_app_names_find_the_mac_app(d, monkeypatch, asked, app):
    # a browser tab that only mentions the app must lose to the app itself
    d.mac.add_app(501, "Google Chrome", _win(f"{asked} - Search"))
    if app != "Google Chrome":
        d.mac.add_app(700, app, _win("Untitled"))
    assert d._window(asked).pid == (501 if app == "Google Chrome" else 700)


def test_open_app_reuses_only_the_app_itself_not_a_tab_about_it(d):
    d.mac.add_app(501, "Google Chrome", _win("calculator - Google Search"))
    assert d.app_window("Calculator") is None
    d.mac.add_app(600, "Calculator", _win(""))
    h = d.app_window("Calculator")
    assert h and d._os.window_from_handle(h).pid == 600


def test_pc_controls_window_cache_is_shared(d):
    """pc_control drops _HWNDS[name] and asks _find_hwnd again: one dict."""
    from solomon.server import desktop_shared

    d.mac.add_app(501, "Google Chrome", _win("GitHub"))
    assert d._HWNDS is desktop_shared.HWNDS
    h = d._find_hwnd("github", "github")
    assert h and d._HWNDS["github"] == h
    d._HWNDS.pop("github")
    assert d._find_hwnd("gitlab", "gitlab") is None


def test_solomons_own_windows_are_never_the_active_one(d):
    d.mac.add_app(os.getpid(), "Python", _win("Solomon"))
    d.mac.add_app(600, "Calculator", _win("Calc"))
    d.mac.front_pid = os.getpid()
    assert d._window("").pid == 600


def test_focus_brings_the_app_forward_and_raises_its_window(d, monkeypatch):
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    w = _win("Calc", AXMinimized=True)
    d.mac.add_app(600, "Calculator", w)
    d.mac.front_pid = 1
    assert d.focus(d.app_window("calculator"))
    assert (w, "AXMinimized", False) in d.mac.set and (w, "AXRaise") in d.mac.actions


def test_focus_asks_the_app_when_macos_ignores_activate(d, monkeypatch):
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    d.mac.add_app(600, "Calculator", _win("Calc"))
    d.mac.add_app(507, "Finder", _win("Desktop"))
    d.mac.front_pid, d.mac.ignores_activate = 507, True

    def script(bundle):
        d.mac.scripted.append(bundle)
        d.mac.front_pid = 600

    monkeypatch.setattr(d._os, "_activate_by_script", script)
    assert d.focus(d.app_window("calculator"))
    assert d.mac.scripted == ["test.calculator"]


def test_the_front_app_is_asked_not_a_stale_answer(d):
    d.mac.add_app(600, "Calculator", _win("Calc"))
    d.mac.add_app(507, "Finder", _win("Desktop"))
    d.mac.front_pid, d.mac.stale_front = 600, 507  # the system-wide answer is old
    assert d._os._front_pid() == 600


def test_switch_to_tab_clicks_the_tab_showing_the_site(d, monkeypatch):
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    win_node, _ = _browser()
    d.mac.add_app(501, "Google Chrome", win_node)
    assert d.switch_to_tab("github.com")
    clicks = [e for e in d.mac.posted if e["mouse"] == "kCGEventLeftMouseDown"]
    assert [c["at"] for c in clicks] == [(200, 20)]  # the GitHub tab
    assert not d.switch_to_tab("gitlab.com")


# -- keys and the mouse ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("windows", "mac"),
    [
        ("ctrl+s", "cmd+s"),
        ("control+c", "cmd+c"),
        ("ctrl+shift+t", "shift+cmd+t"),
        ("ctrl+tab", "ctrl+tab"),  # switching tabs is Ctrl on a Mac too
        ("ctrl+shift+tab", "ctrl+shift+tab"),
        ("ctrl+left", "alt+left"),  # by word: Option
        ("ctrl+backspace", "alt+backspace"),
        ("alt+f4", "cmd+q"),
        ("alt+tab", "cmd+tab"),
        ("win+l", "ctrl+cmd+q"),
        ("ctrl+alt+delete", "alt+cmd+esc"),
        ("ctrl+shift+i", "alt+cmd+i"),
        ("ctrl+y", "shift+cmd+z"),
        ("win+c", "cmd+c"),  # the Windows key is Command
        ("enter", "enter"),
        ("f12", "f12"),
        ("cmd+shift+z", "shift+cmd+z"),  # Mac spellings pass through
        ("option+left", "alt+left"),
        ("command+w", "cmd+w"),
    ],
)
def test_windows_shortcuts_become_the_macs(d, windows, mac):
    assert d._os.native_combo(windows) == mac
    assert d._os.native_combo(mac) == mac  # what is pressed stays as it is


@pytest.mark.parametrize(
    "combo",
    [
        "cmd+q",
        "ctrl+q",  # pressed as cmd+q
        "command+w",
        "cmd+backspace",
        "cmd+delete",
        "cmd+option+esc",
        "ctrl+cmd+q",
        "cmd+shift+q",
        "cmd+shift+delete",
        "alt+f4",
        "win+l",
        "meta+q",
    ],
)
def test_mac_risky_keys_need_a_yes(d, combo):
    assert d._risky_combo(combo)
    out = d.run("desktop_keys", {"keys": combo}, "")
    assert "confirm" in out and d.mac.posted == []


@pytest.mark.parametrize("combo", ["cmd+c", "ctrl+s", "cmd+tab", "cmd+t", "space"])
def test_everyday_mac_keys_run_directly(d, combo):
    assert not d._risky_combo(combo)


def test_a_shortcut_is_pressed_as_real_key_events_with_command(d):
    d.press("ctrl+s")
    assert [(e["key"], e["down"], e["flags"]) for e in d.mac.posted] == [
        (55, True, 1 << 20),  # Command down
        (1, True, 1 << 20),  # S with Command held
        (1, False, 1 << 20),
        (55, False, 0),
    ]
    with pytest.raises(ValueError, match="Unknown key"):
        d.press("hyper+x")


def test_typing_sends_the_text_itself_and_newlines_as_the_given_key(d):
    d.type_text("é\nb", newline="shift+enter")
    texts = [e["text"] for e in d.mac.posted if "text" in e]
    assert texts == ["é", "é", "b", "b"]  # down and up each
    assert all(e["flags"] == 0 for e in d.mac.posted if "text" in e)
    keys = [(e["key"], e["flags"]) for e in d.mac.posted if "text" not in e]
    assert keys == [(56, 1 << 17), (36, 1 << 17), (36, 1 << 17), (56, 0)]


def test_no_typing_after_esc(d, monkeypatch):
    monkeypatch.setattr(d, "HALT", lambda: len(d.mac.posted) >= 4)
    d.type_text("abcdef")
    assert len(d.mac.posted) == 4


def test_a_double_click_says_its_second_click_is_the_second(d, monkeypatch):
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    monkeypatch.setattr(d._os.time, "sleep", lambda s: None)
    d.click_at(30, 40, double=True)
    downs_ups = [e for e in d.mac.posted if e["mouse"] != "kCGEventMouseMoved"]
    assert [e["clicks"] for e in downs_ups] == [1, 1, 2, 2]
    assert {e["at"] for e in d.mac.posted} == {(30, 40)}
    d.mac.posted.clear()
    d.click_at(1, 2, right=True)
    assert d.mac.posted[1]["mouse"] == "kCGEventRightMouseDown"


def test_cursor_and_esc_come_from_quartz(d):
    assert d._os.cursor_pos() == (10, 20)
    assert d._os.esc_state() == 0
    d.mac.esc_held = True
    assert d._os.esc_state() == 0x8000


# -- permission and safety -------------------------------------------------------------


def test_without_accessibility_the_tools_say_where_to_grant_it(d):
    d.mac.trusted = False
    for out in (
        d.run("desktop_elements", {"app": "Calculator"}, ""),
        d.run("desktop_keys", {"keys": "enter"}, ""),
        d.execute("click", {"name": "7", "app": "Calculator"}),
    ):
        assert "Accessibility" in out and "System Settings" in out
    assert d.mac.prompts == [True, False, False]  # macOS's own prompt, once
    assert d.mac.posted == []


def test_without_screen_recording_pointing_says_so(d):
    d.mac.add_app(600, "Calculator", _win("Calc"))
    d.mac.screen_ok = False
    out = d.run("desktop_point", {"target": "the plus key", "app": "Calculator"}, "")
    assert "Screen Recording" in out and "screen" in d.mac.prompts


def test_move_to_trash_asks_first(d):
    trash = Node("AXMenuItem", (0, 0, 100, 20), AXTitle="Move to Trash")
    d.mac.add_app(800, "Finder", _win("Downloads", [trash]))
    out = d.run("desktop_click", {"name": "Move to Trash", "app": "Finder"}, "")
    assert "confirm" in out and d.mac.posted == []


def test_the_elements_list_is_numbered_like_on_windows(d):
    win_node, _ = _browser()
    d.mac.add_app(501, "Google Chrome", win_node)
    page = d.run("desktop_elements", {"app": "Chrome"}, "")["page"]
    assert page["window"] == "GitHub - Google Chrome"
    assert page["elements"][0] == "#1 Hyperlink Reels"
    assert "text" not in page  # a browser page is read by the browser tools


def test_the_yes_question_names_the_keys_a_mac_presses(d):
    out = d.run("desktop_keys", {"keys": "ctrl+q", "app": ""}, "")
    assert "ctrl+q (cmd+q)" in out["confirm"]
    assert out["args"]["keys"] == "ctrl+q"  # mapped once, when pressed


# -- Chromium's web content ------------------------------------------------------


def _ask_log(d, monkeypatch, chromium):
    waits = []
    monkeypatch.setattr(d._os.time, "sleep", waits.append)
    monkeypatch.setattr(d._os, "_is_chromium", lambda pid: chromium)
    monkeypatch.setattr(d._os, "_started", lambda pid: 100.0)
    d._os._WEB_ON.clear()
    return waits


def _app_win(d, pid, name, title, *kids):
    app = d.mac.add_app(pid, name, _win(title, list(kids)))
    return app, d._os.window_from_handle(d._os.window_of({pid}, ""))


def test_a_chromium_app_is_asked_once_and_waited_for_until_its_page_shows(
    d, monkeypatch
):
    waits = _ask_log(d, monkeypatch, chromium=True)
    monkeypatch.setattr(d._os, "WEB_QUIET_S", 3.0)
    page = Node("AXWebArea", (0, 80, 300, 200))  # the tree isn't built yet
    app, win = _app_win(d, 700, "Google Chrome", "Page", page)

    def tick(s):  # Chrome builds the page's tree after a while
        waits.append(s)
        if len(waits) == 2:
            page.attrs["AXChildren"] = [Node("AXLink", (0, 90, 50, 20), AXTitle="A")]

    monkeypatch.setattr(d._os.time, "sleep", tick)
    d._os._web_on(win)
    d._os._web_on(win)  # the same run of it: not again
    asked = [s for s in d.mac.set if s[1] in d._os._WEB_SWITCHES]
    assert asked == [  # Electron's switch and Chrome's, both on, once
        (app, "AXManualAccessibility", True),
        (app, "AXEnhancedUserInterface", True),
    ]
    assert waits == [d._os.WEB_POLL_S] * 2  # not the whole WEB_QUIET_S


def test_a_native_app_is_not_asked_or_waited_for(d, monkeypatch):
    waits = _ask_log(d, monkeypatch, chromium=False)
    _, win = _app_win(d, 600, "Calculator", "Calc")
    d._os._web_on(win)
    assert not [s for s in d.mac.set if s[1] == "AXManualAccessibility"]
    assert waits == []


def test_a_restarted_app_with_a_reused_pid_is_asked_again(d, monkeypatch):
    _ask_log(d, monkeypatch, chromium=True)
    _, win = _app_win(d, 700, "Google Chrome", "Page")
    d._os._web_on(win)
    monkeypatch.setattr(d._os, "_started", lambda pid: 200.0)
    d._os._web_on(win)
    assert len([s for s in d.mac.set if s[1] == "AXEnhancedUserInterface"]) == 2


def test_the_browser_is_the_open_one_nearest_the_front_else_the_default(d, monkeypatch):
    monkeypatch.setattr(d._os, "_default_browser", lambda: "safari")
    assert d._os.users_browser() == "safari"  # none open: where links open
    monkeypatch.setattr(d._os, "_default_browser", lambda: "")
    assert d._os.users_browser() == "google chrome"  # no answer: Chrome
    d.mac.add_app(700, "TextEdit", _win("Untitled"))
    d.mac.add_app(501, "Firefox", _win("A page"))
    assert d._os.users_browser() == "firefox"


@pytest.mark.parametrize("window_open", [True, False])
def test_the_open_file_window_is_given_the_path(d, monkeypatch, window_open):
    ctrl = d._El
    panel = [
        ctrl("Where:", "ComboBox", 1, 1, False),
        ctrl("Open", "Button", 2, 2, False),
    ]
    screens = [panel, []] if window_open else [[]]
    done = []
    win = type("Win", (), {"NativeWindowHandle": 1, "Name": "Google Chrome"})()
    monkeypatch.setattr(d, "_window", lambda app: win)
    monkeypatch.setattr(d, "_snapshot", lambda _w, fresh=False: screens.pop(0))
    monkeypatch.setattr(d, "focus", lambda _h: True)
    monkeypatch.setattr(d, "press", done.append)
    monkeypatch.setattr(d, "type_text", lambda text, newline=None: done.append(text))
    monkeypatch.setattr(d.time, "sleep", lambda _s: None)
    monkeypatch.setattr(d._os, "permission_problem", lambda: "")
    said = d.fill_file_window("Google Chrome", "/tmp/care.jpg")
    if window_open:
        assert said == "Chose care.jpg in the file window of Google Chrome."
        assert done == ["cmd+shift+g", "/tmp/care.jpg", "enter", "enter"]
    else:
        assert said is None and not done


@pytest.mark.parametrize("closes_after", [8, None])
def test_open_is_pressed_again_while_a_slow_file_keeps_the_window_open(
    d, monkeypatch, closes_after
):
    """A file in Google Drive stayed selected: the Enter for Open came too early."""
    panel = [
        d._El("Where:", "ComboBox", 1, 1, False),
        d._El("Open", "Button", 2, 2, False),
    ]
    reads, pressed = [], []

    def snapshot(_win, fresh=False):
        reads.append(1)
        return [] if closes_after and len(reads) > closes_after else panel

    win = type("Win", (), {"NativeWindowHandle": 1, "Name": "Google Chrome"})()
    monkeypatch.setattr(d, "_window", lambda app: win)
    monkeypatch.setattr(d, "_snapshot", snapshot)
    monkeypatch.setattr(d, "focus", lambda _h: True)
    monkeypatch.setattr(d, "press", pressed.append)
    monkeypatch.setattr(d, "type_text", lambda text, newline=None: None)
    monkeypatch.setattr(d.time, "sleep", lambda _s: None)
    monkeypatch.setattr(d._os, "permission_problem", lambda: "")
    said = d.fill_file_window("Google Chrome", "/tmp/care.jpg")
    if closes_after:
        assert said.startswith("Chose care.jpg")
        assert pressed.count("enter") == 3  # go there, Open, Open again
    else:
        assert "still open" in said
        assert pressed.count("enter") == 4
