"""The AI provider keys file (~/.openjarvis/cloud-keys.env) and number settings.

The desktop app loads the same file into the environment before it starts the
server, so the environment wins; the file is read again on every call so a key
added while Solomon runs is picked up.
"""

from __future__ import annotations

import os

from solomon.core.paths import get_config_dir


def keys_file():  # noqa: ANN201
    return get_config_dir() / "cloud-keys.env"


def load_keys() -> dict[str, str]:
    """KEY=value lines of the keys file (quotes stripped, # comments skipped)."""
    keys: dict[str, str] = {}
    path = keys_file()
    if not path.exists():
        return keys
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        keys[k.strip()] = val
    return keys


def setting(name: str, default: str = "") -> str:
    """*name* from the environment, else from the keys file, else *default*."""
    return os.environ.get(name) or load_keys().get(name) or default


def int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default
