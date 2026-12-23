"""Volume, media keys, brightness, lock, power and the clipboard on a Mac, with
osascript and the system calls stubbed: nothing here changes the real Mac."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from solomon.server import assistant_tools, mac_system, pc_control


@pytest.fixture
def osa(monkeypatch):
    """Record osascript calls; `volume` answers the current level."""
    state = {"volume": 40, "muted": False, "calls": []}

    def fake_run(cmd, **_k):
        state["calls"].append(cmd)
        script = cmd[2] if cmd[:2] == ["osascript", "-e"] else ""
        out = ""
        if script.startswith("output volume"):
            out = str(state["volume"])
        elif "set volume output volume" in script:
            state["volume"] = int(cmd[3])
        elif "output muted" in script:
            state["muted"] = not state["muted"]
            out = "true" if state["muted"] else "false"
        return SimpleNamespace(stdout=out + "\n", returncode=0)

    monkeypatch.setattr(mac_system.subprocess, "run", fake_run)
    return state


def test_set_volume_passes_the_level_as_an_argument_not_in_the_script(osa):
    assert mac_system.media("set_volume", 150) == "Volume set to 100%."
    cmd = osa["calls"][-1]
    assert cmd[:2] == ["osascript", "-e"] and cmd[3] == "100"
    assert "100" not in cmd[2]  # never spliced into the AppleScript


def test_volume_up_and_down_move_ten_points(osa):
    assert mac_system.media("volume_up") == "Volume up 10%."
    assert osa["volume"] == 50
    mac_system.media("volume_down")
    mac_system.media("volume_down")
    assert osa["volume"] == 30


def test_volume_stays_between_0_and_100(osa):
    osa["volume"] = 95
    mac_system.media("volume_up")
    assert osa["volume"] == 100
    assert mac_system.set_volume(-5) == 0


def test_mute_toggles(osa):
    assert mac_system.media("mute") == "Muted."
    assert mac_system.media("mute") == "Unmuted."


def test_media_keys(monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_system, "media_key", pressed.append)
    assert mac_system.media("play_pause") == "Done: play pause."
    assert mac_system.media("next") == "Done: next."
    assert mac_system.media("previous") == "Done: previous."
    assert mac_system.media("stop") == "Done: play pause."  # no stop key on a Mac
    assert pressed == ["play_pause", "next", "previous", "play_pause"]
    assert mac_system.media("rewind") == "Unknown media action rewind."


def test_power_commands():
    assert mac_system.power_command("sleep") == ["pmset", "sleepnow"]
    assert mac_system.power_command("restart") == [
        "osascript",
        "-e",
        'tell application "System Events" to restart',
    ]
    assert mac_system.power_command("shut down")[-1].endswith("to shut down")
    with pytest.raises(KeyError):
        mac_system.power_command("format disk")


def test_lock_falls_back_to_display_sleep(monkeypatch):
    runs = []

    def no_login(_path):
        raise OSError("no login framework")

    monkeypatch.setattr(mac_system.ctypes, "CDLL", no_login)
    monkeypatch.setattr(mac_system.subprocess, "run", lambda cmd, **k: runs.append(cmd))
    mac_system.lock()
    assert runs == [["pmset", "displaysleepnow"]]


def test_brightness_without_display_services_is_refused(monkeypatch):
    def missing(_path):
        raise OSError

    monkeypatch.setattr(mac_system.ctypes, "CDLL", missing)
    assert mac_system.set_brightness(50) is False


# -- assistant_tools on a Mac --------------------------------------------------


@pytest.fixture
def mac_tools():
    """The tools as they are on a Mac (the only place they run)."""


def test_media_control_on_a_mac_goes_through_mac_system(mac_tools, monkeypatch):
    seen = []
    monkeypatch.setattr(
        mac_system, "media", lambda action, level=None: seen.append((action, level))
    )
    assistant_tools.run("media_control", {"action": "Set Volume", "level": 30}, "")
    assert seen == [("set_volume", 30)]


def test_brightness_and_lock_on_a_mac(mac_tools, monkeypatch):
    locked = []
    monkeypatch.setattr(mac_system, "set_brightness", lambda level: level == 70)
    monkeypatch.setattr(mac_system, "lock", lambda: locked.append(1))
    assert (
        assistant_tools.run("set_brightness", {"level": 70}, "")
        == "Brightness set to 70%."
    )
    assert "doesn't allow" in assistant_tools.run("set_brightness", {"level": 5}, "")
    assert assistant_tools.run("lock_pc", {}, "lock it") == "Mac locked."
    assert locked == [1]


def test_power_on_a_mac_still_needs_a_yes_then_runs_the_mac_command(
    mac_tools, monkeypatch
):
    started = []
    monkeypatch.setattr(assistant_tools.subprocess, "Popen", started.append)
    prepared = assistant_tools.run("power", {"action": "sleep"}, "go to sleep")
    assert prepared["action"] == "power"  # held for confirmation
    assert started == []
    assert assistant_tools.execute("power", prepared["args"]) == "Going to sleep."
    assert started == [["pmset", "sleepnow"]]


def test_clipboard_on_a_mac_is_pbpaste(mac_tools, monkeypatch):
    monkeypatch.setattr(
        mac_system.subprocess,
        "run",
        lambda cmd, **_k: SimpleNamespace(
            stdout="copied text\n" if cmd == ["pbpaste"] else ""
        ),
    )
    assert assistant_tools._clipboard() == "copied text"


# -- pc_control on a Mac -------------------------------------------------------


def _mac_apps(monkeypatch, tmp_path, *apps):
    for name in apps:
        (tmp_path / f"{name}.app").mkdir()
    monkeypatch.setattr(pc_control, "_app_dirs", lambda: [tmp_path])
    monkeypatch.setattr(pc_control, "_FINDER", tmp_path / "Finder.app")
    monkeypatch.setattr(pc_control, "_running", lambda app: None)
    opened = []
    monkeypatch.setattr(pc_control, "open_path", opened.append)
    return opened


def test_windows_names_open_the_mac_app_that_does_the_job(monkeypatch, tmp_path):
    opened = _mac_apps(monkeypatch, tmp_path, "Activity Monitor", "TextEdit")
    (tmp_path / "Finder.app").mkdir()
    assert pc_control.run("open_app", {"name": "File Explorer"}, "") == "Opened Finder."
    assert (
        pc_control.run("open_app", {"name": "Task Manager"}, "")
        == "Opened Activity Monitor."
    )
    assert pc_control.run("open_app", {"name": "Notepad"}, "") == "Opened TextEdit."
    assert opened == [
        str(tmp_path / "Finder.app"),
        str(tmp_path / "Activity Monitor.app"),
        str(tmp_path / "TextEdit.app"),
    ]


def test_temp_cleanup_on_a_mac_uses_the_users_own_temp_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(pc_control.tempfile, "gettempdir", lambda: str(tmp_path))
    assert pc_control._temp_dirs() == [tmp_path]


def test_mac_system_processes_are_never_offered_for_closing():
    for name in ("finder", "dock", "windowserver", "loginwindow"):
        assert name in pc_control._PROTECTED
