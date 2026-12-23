"""Solomon.app's build script: what the app declares, and when it is rebuilt.
Nothing here compiles, signs or installs."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from solomon import solomon_desktop_mac

_SPEC = importlib.util.spec_from_file_location(
    "macapp_build", Path(__file__).parents[1] / "macapp" / "build.py"
)
build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)


def test_the_app_is_the_one_the_login_item_names():
    info = build.info_plist(Path("/somewhere/solomon"))
    assert info["CFBundleIdentifier"] == solomon_desktop_mac.LABEL
    assert info["SolomonRoot"] == "/somewhere/solomon"
    assert info["LSUIElement"] is True  # menu bar only


def test_macos_can_ask_for_what_solomon_uses():
    """Without these texts macOS refuses the microphone and Automation unasked."""
    info = build.info_plist(build.ROOT)
    assert info["NSMicrophoneUsageDescription"]
    assert info["NSAppleEventsUsageDescription"]


def test_the_stamp_changes_only_with_what_the_app_is_made_from(tmp_path):
    assert build.stamp() == build.stamp()
    assert build.stamp(tmp_path) != build.stamp()  # a moved copy is another app


def test_an_app_with_the_same_stamp_is_not_rebuilt(tmp_path, monkeypatch, capsys):
    app = tmp_path / "Solomon.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    (app / "Contents" / "Resources" / "stamp").write_text(build.stamp() + "\n")
    monkeypatch.setattr(build, "install_dir", lambda: tmp_path)
    monkeypatch.setattr(build, "build", lambda *_: pytest.fail("rebuilt"))

    assert build.main([]) == 0
    assert "permissions stay" in capsys.readouterr().out
    assert build.main(["--check"]) == 0


def test_check_says_when_the_app_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "install_dir", lambda: tmp_path)
    assert build.main(["--check"]) == 1


def test_the_icon_is_drawn(tmp_path):
    from PIL import Image

    build.draw_icon(tmp_path / "icon.png", size=128)
    icon = Image.open(tmp_path / "icon.png")
    assert icon.size == (128, 128)
    assert icon.getpixel((0, 0))[3] == 0  # clear outside the rounded square
    r, g, b, a = icon.getpixel((64, 64))
    assert a == 255 and b > r > g  # violet at the center


def test_the_app_is_signed_with_the_local_certificate_when_the_keychain_has_it(
    monkeypatch,
):
    """A fixed signature is what makes macOS keep the permissions; without the
    certificate the build still works, signed ad hoc."""
    listed = '  1) ABCDEF "Solomon Local" (CSSMERR_TP_NOT_TRUSTED)\n'
    answer = {"stdout": listed}
    monkeypatch.delenv("SOLOMON_SIGN_IDENTITY", raising=False)
    monkeypatch.setattr(
        build.subprocess,
        "run",
        lambda *a, **k: __import__("types").SimpleNamespace(**answer),
    )
    assert build.identity() == "Solomon Local"
    with_cert = build.stamp()
    answer["stdout"] = "     0 identities found\n"
    assert build.identity() == build.AD_HOC
    assert build.stamp() != with_cert  # another signature is another build
