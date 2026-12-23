"""Solomon: control your computer by voice."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

try:
    __version__ = _pkg_version("solomon")
except PackageNotFoundError:  # pragma: no cover -- uninstalled source tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
