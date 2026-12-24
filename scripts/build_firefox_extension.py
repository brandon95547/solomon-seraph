"""Put Solomon's Firefox extension together: ``make firefox``.

Firefox wants its manifest at the top of the folder, where Chrome's is, so the two
can't be loaded from the same one. This copies the shared files of ``extension/`` and
Firefox's own to ``build/firefox`` (to load as it is) and packs them as
``build/solomon-firefox.xpi`` (to have signed by Mozilla, or install).
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
CHROME_ONLY = {"background.js", "cdp.js", "chrome-hands.js"}


def build(to: Path) -> Path:
    """The extension's folder and package in *to*; the package's path."""
    source, folder = ROOT / "extension", to / "firefox"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(
        source / "firefox",
        folder / "firefox",
        ignore=shutil.ignore_patterns("manifest.json"),
    )
    for shared in source.glob("*.js"):
        if shared.name not in CHROME_ONLY:
            shutil.copy(shared, folder)
    manifest = json.loads((source / "firefox/manifest.json").read_text("utf-8"))
    version = json.loads((source / "manifest.json").read_text("utf-8"))["version"]
    (folder / "manifest.json").write_text(
        json.dumps({**manifest, "version": version}, indent=2) + "\n", "utf-8"
    )
    package = to / "solomon-firefox.xpi"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as packed:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                packed.write(file, file.relative_to(folder).as_posix())
    return package


if __name__ == "__main__":
    print(f"Built {build(ROOT / 'build')}")
