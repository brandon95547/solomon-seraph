"""Build Solomon.app: the app macOS knows Solomon by.

    .venv/bin/python macapp/build.py            build and install
    .venv/bin/python macapp/build.py --check    say whether the installed app is current

The app is a small launcher (launcher.m) that runs this folder's Python. It is
signed with this Mac's own certificate, "Solomon Local" (SOLOMON_SIGN_IDENTITY
names another), so macOS knows it as the same app at every start and after a
rebuild, and the permissions it was given stay. Signed ad hoc, as it was at
first, macOS showed the Accessibility switch as on without applying it at most
starts (2026-12-22). Without the certificate in the keychain the build still
falls back to an ad hoc signature.

The build is skipped when nothing it is made from has changed.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "Solomon"
BUNDLE_ID = "com.solomon.desktop"  # also the LaunchAgent's label (solomon_desktop_mac)
MIN_MACOS = "12.0"
# The launcher's own version, not Solomon's: Solomon's follows git and would change
# the build (and so lose the permissions) with every commit.
VERSION = "1"
ICON_SIZES = (16, 32, 128, 256, 512)  # each also at 2x
AD_HOC = "-"


def identity() -> str:
    """The certificate to sign with: the one named, when the keychain holds it."""
    name = os.environ.get("SOLOMON_SIGN_IDENTITY", "").strip() or "Solomon Local"
    found = subprocess.run(
        ["security", "find-identity", "-p", "codesigning"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return name if f'"{name}"' in found else AD_HOC


def info_plist(root: Path) -> dict:
    return {
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleExecutable": NAME,
        "CFBundleIconFile": NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": MIN_MACOS,
        "LSUIElement": True,  # a menu-bar app: no Dock icon
        "NSHighResolutionCapable": True,
        "SolomonRoot": str(root),
        # macOS shows these when it asks; without them it refuses without asking.
        "NSMicrophoneUsageDescription": (
            "Solomon listens for its name and for what you ask it to do."
        ),
        "NSAppleEventsUsageDescription": (
            "Solomon changes the volume, switches apps and presses keys when you ask."
        ),
    }


def stamp(root: Path = ROOT) -> str:
    """What the app is made from, as one hash: equal means nothing to rebuild."""
    h = hashlib.sha256()
    h.update((HERE / "launcher.m").read_bytes())
    h.update(plistlib.dumps(info_plist(root), sort_keys=True))
    h.update(identity().encode())  # another signature is another build
    with tempfile.TemporaryDirectory() as tmp:  # the icon, as it is drawn now
        draw_icon(Path(tmp) / "icon.png", size=64)
        h.update((Path(tmp) / "icon.png").read_bytes())
    return h.hexdigest()


def install_dir() -> Path:
    """/Applications when this user may write there, else their own Applications."""
    shared = Path("/Applications")
    return shared if os.access(shared, os.W_OK) else Path.home() / "Applications"


def installed_stamp(app: Path) -> str:
    try:
        return (app / "Contents" / "Resources" / "stamp").read_text().strip()
    except OSError:
        return ""


def draw_icon(path: Path, size: int = 1024) -> None:
    """The violet orb on a dark rounded square."""
    from PIL import Image, ImageDraw, ImageFilter

    pad, radius = size // 10, size * 185 // 1024
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle(
        (pad, pad, size - pad, size - pad), radius, fill=(12, 8, 24, 255)
    )
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(glow)
    c = size // 2
    for r, color in (
        (size * 0.27, (109, 68, 220, 150)),
        (size * 0.21, (139, 92, 246, 235)),
        (size * 0.12, (196, 170, 255, 255)),
    ):
        draw.ellipse((c - r, c - r, c + r, c + r), fill=color)
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.035))
    mask = tile.getchannel("A")
    tile.alpha_composite(Image.composite(glow, Image.new("RGBA", glow.size), mask))
    tile.save(path)


def _run(*cmd: str) -> None:
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def make_icns(out: Path, work: Path) -> None:
    art = work / "icon.png"
    draw_icon(art)
    iconset = work / f"{NAME}.iconset"
    iconset.mkdir()
    for size in ICON_SIZES:
        for scale in (1, 2):
            px = size * scale
            name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            _run("sips", "-z", str(px), str(px), str(art), "--out", str(iconset / name))
    _run("iconutil", "-c", "icns", str(iconset), "-o", str(out))


def build(app: Path, root: Path = ROOT) -> None:
    """Make the bundle at `app` (replacing one that is there) and sign it."""
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp) / app.name
        macos, resources = new / "Contents" / "MacOS", new / "Contents" / "Resources"
        macos.mkdir(parents=True)
        resources.mkdir()
        _run(
            "clang",
            "-fobjc-arc",
            "-O2",
            f"-mmacosx-version-min={MIN_MACOS}",
            "-framework",
            "Cocoa",
            str(HERE / "launcher.m"),
            "-o",
            str(macos / NAME),
        )
        (new / "Contents" / "Info.plist").write_bytes(
            plistlib.dumps(info_plist(root), sort_keys=True)
        )
        make_icns(resources / f"{NAME}.icns", Path(tmp))
        (resources / "stamp").write_text(stamp(root) + "\n")
        _run(
            "codesign",
            "--force",
            "--sign",
            identity(),
            "--identifier",
            BUNDLE_ID,
            str(new),
        )
        _run("codesign", "--verify", "--strict", str(new))
        if app.exists():
            shutil.rmtree(app)
        app.parent.mkdir(parents=True, exist_ok=True)
        _run("ditto", str(new), str(app))


def main(argv: list[str]) -> int:
    app = install_dir() / f"{NAME}.app"
    current = installed_stamp(app) == stamp()
    if "--check" in argv:
        print(f"{app}: {'current' if current else 'missing or out of date'}")
        return 0 if current else 1
    if current:
        print(f"{app} is current: not rebuilt, so its permissions stay.")
        return 0
    build(app)
    signed = identity()
    print(f"Built {app}, signed {'ad hoc' if signed == AD_HOC else 'as ' + signed}")
    print(
        "This build has a new signature: turn Solomon's switches on again in "
        "System Settings > Privacy & Security (Accessibility, Screen Recording, "
        "Microphone)."
        if signed == AD_HOC
        else "If the signature changed, turn Solomon's switches on once more in "
        "System Settings > Privacy & Security; they stay on after that."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
