"""The desktop app's macOS side: login item, one copy only, the services, the HUD
window, the orb's menu-bar icon. Subprocess and AppKit are stubbed, so these run
on any OS and never touch the real login items or windows."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

solomon_desktop = pytest.importorskip("solomon.solomon_desktop")
desktop_mac = pytest.importorskip("solomon.solomon_desktop_mac")  # fcntl: POSIX only


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


# -- Solomon's own Python ------------------------------------------------------


def test_venv_python_is_the_checkouts_own(monkeypatch, tmp_path):
    monkeypatch.setattr(solomon_desktop, "ROOT", tmp_path)
    assert solomon_desktop._venv_python() == tmp_path / ".venv/bin/python"


# -- open at login -------------------------------------------------------------


def test_login_item_is_a_launch_agent(home, monkeypatch, tmp_path):
    runs = []
    monkeypatch.setattr(desktop_mac.subprocess, "run", lambda *a, **k: runs.append(a))
    monkeypatch.setattr(solomon_desktop, "ROOT", tmp_path / "repo")
    monkeypatch.setattr(solomon_desktop, "HOME_DIR", tmp_path / ".openjarvis")
    monkeypatch.delenv("SOLOMON_APP", raising=False)
    assert not solomon_desktop.autostart_on()

    solomon_desktop.set_autostart(True)

    path = home / "Library/LaunchAgents/com.solomon.desktop.plist"
    agent = plistlib.loads(path.read_bytes())
    assert agent["Label"] == "com.solomon.desktop"
    assert agent["ProgramArguments"] == [
        str(tmp_path / "repo/.venv/bin/python"),
        "-m",
        "solomon.solomon_desktop",
    ]
    assert agent["WorkingDirectory"] == str(tmp_path / "repo")
    assert agent["RunAtLoad"] is True
    assert agent["KeepAlive"] == {"SuccessfulExit": False}  # not after Quit
    assert "AssociatedBundleIdentifiers" not in agent
    assert "/opt/local/bin" in agent["EnvironmentVariables"]["PATH"]
    assert agent["StandardErrorPath"] == str(
        tmp_path / ".openjarvis/desktop-launchd.log"
    )
    assert solomon_desktop.autostart_on()
    assert runs == []  # not started now: this copy already runs


def test_from_the_app_the_login_item_starts_the_app(home, monkeypatch):
    """The permissions are Solomon.app's, so login must start it, not Python."""
    monkeypatch.setenv("SOLOMON_APP", "/Applications/Solomon.app")

    solomon_desktop.set_autostart(True)

    agent = plistlib.loads(desktop_mac.launch_agent_path().read_bytes())
    assert agent["ProgramArguments"] == [
        "/Applications/Solomon.app/Contents/MacOS/Solomon",
        "--at-login",  # stays in the menu bar: no window
    ]
    assert agent["AssociatedBundleIdentifiers"] == ["com.solomon.desktop"]
    assert desktop_mac.permission_name() == "Solomon"


def test_without_the_app_permissions_are_pythons(monkeypatch):
    monkeypatch.delenv("SOLOMON_APP", raising=False)
    assert desktop_mac.permission_name() == "Terminal, or Python"


def test_login_item_off_removes_and_unloads_it(home, monkeypatch):
    runs = []
    monkeypatch.setattr(
        desktop_mac.subprocess, "run", lambda cmd, **k: runs.append(cmd)
    )
    monkeypatch.delenv("XPC_SERVICE_NAME", raising=False)
    solomon_desktop.set_autostart(True)

    solomon_desktop.set_autostart(False)

    assert not desktop_mac.launch_agent_path().exists()
    assert not solomon_desktop.autostart_on()
    assert runs == [["launchctl", "bootout", f"gui/{os.getuid()}/com.solomon.desktop"]]


def test_login_item_off_never_boots_out_the_running_copy(home, monkeypatch):
    runs = []
    monkeypatch.setattr(
        desktop_mac.subprocess, "run", lambda cmd, **k: runs.append(cmd)
    )
    monkeypatch.setenv("XPC_SERVICE_NAME", "com.solomon.desktop")  # launchd started us
    solomon_desktop.set_autostart(True)

    solomon_desktop.set_autostart(False)

    assert not desktop_mac.launch_agent_path().exists()
    assert runs == []


def test_a_broken_plist_is_not_a_login_item(home):
    path = desktop_mac.launch_agent_path()
    path.parent.mkdir(parents=True)
    path.write_text("not a plist")
    assert not desktop_mac.autostart_on()


# -- one copy only -------------------------------------------------------------


def test_second_copy_cannot_take_the_lock(tmp_path):
    first = desktop_mac.single_instance(tmp_path / "desktop.lock")
    try:
        assert first is not None
        assert desktop_mac.single_instance(tmp_path / "desktop.lock") is None
    finally:
        os.close(first)
    second = desktop_mac.single_instance(tmp_path / "desktop.lock")
    assert second is not None
    os.close(second)


# -- services ------------------------------------------------------------------


def test_tool_path_adds_node_folders_once(monkeypatch):
    monkeypatch.setattr(desktop_mac, "TOOL_DIRS", ("/usr/bin", "/does/not/exist"))
    assert desktop_mac.tool_path("/bin") == "/bin" + os.pathsep + "/usr/bin"
    assert desktop_mac.tool_path("/usr/bin") == "/usr/bin"


def _services(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(solomon_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(solomon_desktop, "ROOT", tmp_path)
    monkeypatch.setattr(solomon_desktop, "_CHILDREN", [])
    monkeypatch.setattr(solomon_desktop, "_api_port", lambda: 8000)
    monkeypatch.setattr("solomon.hud_build.ensure_built", lambda: True)
    monkeypatch.setattr(solomon_desktop, "_port_open", lambda _p: False)
    monkeypatch.setattr(solomon_desktop.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        solomon_desktop.subprocess,
        "Popen",
        lambda cmd, **k: calls.append((list(cmd), k)),
    )
    solomon_desktop.ensure_services()
    return calls


def test_mac_services_start_the_server_from_bin_python(monkeypatch, tmp_path):
    calls = _services(monkeypatch, tmp_path)
    python = str(tmp_path / ".venv/bin/python")
    assert [c[:4] for c, _k in calls] == [[python, "-m", "solomon.cli", "serve"]]
    assert all("creationflags" not in k for _c, k in calls)  # a Windows-only flag


# -- the HUD window ------------------------------------------------------------


@pytest.mark.parametrize(
    ("installed", "browser"),
    [
        (["Google Chrome", "Brave Browser"], "Google Chrome"),
        (["Microsoft Edge", "Brave Browser"], "Microsoft Edge"),
        (["Brave Browser", "Safari"], "Brave Browser"),
        (["Safari", "Firefox"], None),
    ],
)
def test_hud_browser_choice(monkeypatch, tmp_path, installed, browser):
    for name in installed:
        (tmp_path / f"{name}.app").mkdir()
    monkeypatch.setattr(desktop_mac, "_app_dirs", lambda: [tmp_path])
    assert desktop_mac.hud_browser() == browser


def test_hud_opens_as_an_app_window_on_a_mac(monkeypatch):
    monkeypatch.setattr(desktop_mac, "hud_browser", lambda: "Brave Browser")
    assert solomon_desktop._hud_command("http://localhost:5173/solomon?app=1") == [
        "open",
        "-na",
        "Brave Browser",
        "--args",
        "--app=http://localhost:5173/solomon?app=1",
        "--window-size=1280,820",
    ]
    monkeypatch.setattr(desktop_mac, "hud_browser", lambda: None)
    assert solomon_desktop._hud_command("http://x") is None  # the default browser


def test_open_hud_on_a_mac_launches_the_browser_once(monkeypatch):
    calls, opened = [], []
    monkeypatch.setattr(desktop_mac, "hud_window", lambda: None)
    monkeypatch.setattr(desktop_mac, "hud_browser", lambda: "Google Chrome")
    monkeypatch.setattr(solomon_desktop, "_is_solomon", lambda _p: True)
    monkeypatch.setattr("solomon.hud_build.ready.is_set", lambda: True)
    monkeypatch.setattr(solomon_desktop.time, "sleep", lambda _s: None)
    monkeypatch.setattr(solomon_desktop.webbrowser, "open", opened.append)
    monkeypatch.setattr(
        solomon_desktop.subprocess, "Popen", lambda cmd, **_k: calls.append(cmd)
    )
    solomon_desktop.open_hud()
    for t in __import__("threading").enumerate():
        if t.name == "solomon-open-hud":
            t.join(timeout=5)
    assert calls == [
        [
            "open",
            "-na",
            "Google Chrome",
            "--args",
            "--app=http://127.0.0.1:8000/solomon?app=1",
            "--window-size=1280,820",
        ]
    ]
    assert opened == []


def test_open_hud_on_a_mac_raises_the_open_window(monkeypatch):
    raised = []
    monkeypatch.setattr(desktop_mac, "hud_window", lambda: (42, "win"))
    monkeypatch.setattr(desktop_mac, "raise_window", raised.append)
    monkeypatch.setattr(
        solomon_desktop.subprocess, "Popen", lambda *a, **k: pytest.fail("opened")
    )
    solomon_desktop.open_hud()
    assert raised == [(42, "win")]


def test_float_hud_waits_for_a_change_before_looking(monkeypatch):
    looked = []
    monkeypatch.setattr(desktop_mac, "_SAVED", [])
    monkeypatch.setattr(desktop_mac, "hud_window", lambda: looked.append(1))
    desktop_mac.float_hud(False)  # not floating: nothing to do, no AX call
    assert looked == []
    desktop_mac.float_hud(True)  # no HUD open: nothing moves
    assert looked == [1] and desktop_mac._SAVED == []


def test_floated_hud_sits_in_the_bottom_right_corner():
    # A 1536 x 960 screen with a 25-point menu bar and an 80-point Dock.
    x, y, w, h = desktop_mac.mini_frame((0, 80, 1536, 855), 960)
    assert (w, h) == (400, 290)
    assert x == 1536 - 400 - 16
    assert y == 25 + 855 - 290 - 16  # top-left coordinates, above the Dock


# -- menu-bar icon and orb -----------------------------------------------------


class _Icon:
    def __init__(self):
        self.visible, self.icon, self.title, self.menus = False, None, "", 0

    def update_menu(self):
        self.menus += 1


def _app():
    app = object.__new__(solomon_desktop.SolomonApp)
    app.icon, app.state, app.painted, app.done = _Icon(), "", ("", 0), False
    app.received_at, app._images = 0.0, {}
    app.s = {"widget": True}
    return app


def test_mac_icon_is_painted_on_the_main_thread_only(monkeypatch):
    monkeypatch.setattr(solomon_desktop, "report_state", lambda s: None)
    app = _app()
    app.set_state("thinking")  # from the ears thread: AppKit must not be touched
    assert app.icon.icon is None and not app.icon.visible

    app.sync_icon()  # the widget's tick, on the main thread

    assert app.icon.visible
    assert app.icon.title == solomon_desktop.SolomonApp.TIPS["thinking"]
    assert app.painted[0] == "thinking"


def test_the_icon_says_when_solomon_is_listening_and_when_it_got_your_words():
    """Its dot breathes while the name will be heard, a task under way included;
    no dot is not listening; green for a moment is "received"."""
    app = _app()
    for state in ("idle", "thinking", "speaking"):
        app.state = state
        sizes = {app.icon_look(50 + t / 10)[1] for t in range(40)}
        assert len(sizes) > 1 and 0 not in sizes, state
    for state in ("starting", "paused", "error", "hearing"):
        app.state = state
        assert {app.icon_look(50 + t / 10) for t in range(40)} == {(state, 0)}

    app.state = "thinking"
    app.received_at = 100.0
    assert app.icon_look(100.5) == ("received", 0)
    assert app.icon_look(102.0)[0] == "thinking"
    full, ring = app._image("received", 0), app._image("paused", 0)
    assert full.getpixel((32, 32))[3] == 255 and ring.getpixel((32, 32))[3] == 0


def test_toggling_the_orb_refreshes_the_tray_menu(monkeypatch, tmp_path):
    monkeypatch.setattr(solomon_desktop, "SETTINGS", tmp_path / "desktop.json")
    app = _app()
    app.toggle_widget()
    assert app.s["widget"] is False and app.icon.menus == 1


def test_mac_menu_says_open_at_login(monkeypatch):
    pystray = pytest.importorskip("pystray")
    monkeypatch.setattr(
        solomon_desktop, "list_mics", lambda: ["MacBook Pro Microphone"]
    )
    app = _app()
    labels = [
        item.text for item in app.menu().items if item is not pystray.Menu.SEPARATOR
    ]
    assert "Open at login" in labels and "Start with Windows" not in labels


def test_display_scale_is_one_on_a_mac():
    # Tk measures in points on macOS; the system draws them at the screen's density.
    assert solomon_desktop.display_scale() == 1.0


# -- mic and offline voice -----------------------------------------------------


def test_mics_come_from_core_audio_on_a_mac():
    sd = SimpleNamespace(
        query_hostapis=lambda: [{"name": "Core Audio"}],
        default=SimpleNamespace(hostapi=0),
    )
    assert solomon_desktop._mic_api(sd) == 0


def test_private_voice_on_a_mac_is_say(monkeypatch):
    started = []

    class _Say:
        def __init__(self, cmd):
            started.append(cmd)

        def poll(self):
            return 0

    monkeypatch.setattr(solomon_desktop.subprocess, "Popen", _Say)
    monkeypatch.setitem(solomon_desktop._SAY_CACHE, "voice", "Samantha")
    mouth = object.__new__(solomon_desktop.Mouth)
    mouth.gen, mouth._say = 0, None
    mouth._local("Good evening, sir.", 0)
    assert started == [["say", "-v", "Samantha", "--", "Good evening, sir."]]


def test_the_offline_voice_is_the_best_english_one_installed(monkeypatch):
    listed = (
        "Albert              en_US    # Hello! My name is Albert.\n"
        "Amélie (Premium)    fr_CA    # Bonjour!\n"
        "Matilda (Premium)   en_AU    # Hello! My name is Matilda.\n"
        "Samantha            en_US    # Hello! My name is Samantha.\n"
    )
    ran = SimpleNamespace(stdout=listed)
    monkeypatch.setattr(solomon_desktop.subprocess, "run", lambda *a, **k: ran)
    monkeypatch.setattr(solomon_desktop, "_SAY_CACHE", {})
    monkeypatch.delenv("SOLOMON_SAY_VOICE", raising=False)
    assert solomon_desktop.offline_voice() == "Matilda (Premium)"
    monkeypatch.setenv("SOLOMON_SAY_VOICE", "Daniel")
    assert solomon_desktop.offline_voice() == "Daniel"  # the user's own choice wins
    ran.stdout = "Samantha            en_US    # Hello!\n"
    monkeypatch.setattr(solomon_desktop, "_SAY_CACHE", {})
    monkeypatch.delenv("SOLOMON_SAY_VOICE")
    assert solomon_desktop.offline_voice() == "Samantha"


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own import")
def test_the_desktop_app_imports_on_a_mac_without_windows_libraries():
    # A fresh interpreter: importing must not reach for a Windows library.
    code = (
        "import sys, solomon.solomon_desktop as d; "
        "assert 'winreg' not in sys.modules and 'comtypes' not in sys.modules; "
        "assert d.display_scale() == 1.0"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)


def test_the_browser_is_never_solomons_own_window(monkeypatch):
    """The HUD is an app window of the user's browser. With it in front, "the
    browser" was the HUD, and Gmail in the window behind it was never found."""
    from solomon.server import desktop_mac as mac

    hud = {"AXTitle": "Solomon", "AXMinimized": False}
    hidden = {"AXTitle": "Notes - Google Chrome", "AXMinimized": True}
    inbox = {"AXTitle": "Inbox - Google Chrome", "AXMinimized": False}
    app = {"AXFocusedWindow": hud, "AXWindows": [hud, hidden, inbox]}
    monkeypatch.setattr(mac, "_app_el", lambda _pid: app)
    monkeypatch.setattr(mac, "_attr", lambda el, name: el.get(name))
    monkeypatch.setattr(mac, "_attrs", lambda el, names: {n: el.get(n) for n in names})

    assert mac._users_window(1) is inbox
    app["AXFocusedWindow"] = inbox
    assert mac._users_window(1) is inbox
    app.update(AXFocusedWindow=hud, AXWindows=[hud])
    assert mac._users_window(1) is None


def test_a_fresh_process_is_asked_whether_the_permission_is_on(monkeypatch):
    """This process goes on being told no; a new one is told the truth."""
    mac = pytest.importorskip("solomon.server.desktop_mac")
    answers = iter([1, 0])
    monkeypatch.setattr(
        mac.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=next(answers)),
    )
    monkeypatch.setattr(mac, "_probed", {})
    monkeypatch.setattr(mac, "_PROBE_EVERY_S", 0.0)
    assert mac._on_since_start("ax") is False  # still off: say how to turn it on
    assert mac._on_since_start("ax") is True  # on now: this one must start again
