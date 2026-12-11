"""Scenshop: AI video and audio dubbing engine."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("scenshop")
except PackageNotFoundError:  # pragma: no cover - running from an uninstalled checkout
    __version__ = "1.0.2"

__all__ = ["__version__"]
