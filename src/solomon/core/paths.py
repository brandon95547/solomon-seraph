"""Where Solomon keeps its files (keys, owner key, voice ID, database).

One root, resolved with this precedence (highest first):

1. ``$OPENJARVIS_HOME``: an explicit override.
2. ``$XDG_DATA_HOME/openjarvis`` when ``$XDG_DATA_HOME`` is set.
3. ``~/.openjarvis``: the default, kept from OpenJarvis so existing installs
   keep their keys file and voice ID.

The root must never be inside Solomon's source tree, so a misconfigured
override can't scatter runtime files into the working tree.
"""

from __future__ import annotations

import os
from pathlib import Path

_DEFAULT_DIR_NAME = ".openjarvis"
_XDG_SUBDIR_NAME = "openjarvis"


class ConfigurationError(RuntimeError):
    """Raised when the resolved home directory would violate isolation guarantees."""


def _find_source_root() -> Path | None:
    """Walk upward from this module to find the Solomon source root.

    Returns the directory containing Solomon's ``pyproject.toml`` (the one
    whose ``name = "solomon"``), or ``None`` when running from an installed
    wheel rather than a source checkout.
    """
    here = Path(__file__).resolve()
    for candidate in (here, *here.parents):
        py = candidate / "pyproject.toml"
        if py.exists():
            try:
                content = py.read_text(encoding="utf-8")
            except OSError:
                continue
            if 'name = "solomon"' in content.lower():
                return candidate
    return None


def _reject_source_tree(path: Path) -> Path:
    """Raise if ``path`` resolves inside the Solomon source tree."""
    source_root = _find_source_root()
    if source_root is not None:
        try:
            path.relative_to(source_root)
        except ValueError:
            pass  # Good — not inside the source tree.
        else:
            raise ConfigurationError(
                f"Solomon home ({path}) is inside the source tree "
                f"({source_root}). Solomon refuses to write runtime state "
                "inside its own repo. Set OPENJARVIS_HOME (or XDG_DATA_HOME) "
                "to a directory outside the repo (default: ~/.openjarvis)."
            )
    return path


def get_config_dir() -> Path:
    """Resolve Solomon's single root directory, honoring env overrides.

    Precedence: ``$OPENJARVIS_HOME`` > ``$XDG_DATA_HOME/openjarvis`` >
    ``~/.openjarvis``. The result is always absolute and is rejected if it
    falls inside the Solomon source tree.
    """
    env_home = os.environ.get("OPENJARVIS_HOME")
    if env_home:
        resolved = Path(env_home).expanduser().resolve()
        return _reject_source_tree(resolved)

    xdg_data = os.environ.get("XDG_DATA_HOME")
    if xdg_data:
        resolved = (Path(xdg_data).expanduser() / _XDG_SUBDIR_NAME).resolve()
        return _reject_source_tree(resolved)

    return (Path.home() / _DEFAULT_DIR_NAME).resolve()


def app_bundle() -> Path | None:
    """Solomon.app, when this copy was started by it (its launcher says so)."""
    path = os.environ.get("SOLOMON_APP", "")
    return Path(path) if path else None


def permission_name() -> str:
    """The name System Settings lists Solomon's permissions under: the app's, or
    the program it was started from."""
    return "Solomon" if app_bundle() else "Terminal, or Python"
