"""Desktop control (and so Pilot) runs on a Mac, and can be switched off."""

import pytest

from solomon.server import solomon_brain as b


@pytest.mark.parametrize("platform, on", [("darwin", True), ("linux", False)])
def test_offered_on_a_mac(monkeypatch, platform, on):
    monkeypatch.delenv("SOLOMON_DISABLE_DESKTOP_CONTROL", raising=False)
    monkeypatch.setattr(b.sys, "platform", platform)
    assert b.desktop_control_enabled() is on


def test_switched_off_by_setting(monkeypatch):
    monkeypatch.setattr(b.sys, "platform", "darwin")
    monkeypatch.setenv("SOLOMON_DISABLE_DESKTOP_CONTROL", "1")
    assert b.desktop_control_enabled() is False
