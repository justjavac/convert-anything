"""Dependency discovery. All checks are lazy so importing the package is cheap."""

from __future__ import annotations

import shutil
from functools import lru_cache

from .errors import MissingDependency

_INSTALL = {
    "pillow": "python -m pip install Pillow",
    "ffmpeg": "Install ffmpeg from https://ffmpeg.org/download.html and add it to PATH",
    "ffprobe": "Install ffmpeg (ffprobe ships with it) and add it to PATH",
    "resvg_py": "python -m pip install resvg-py",
    "cairosvg": "python -m pip install cairosvg",
    "pypdf": "python -m pip install pypdf",
    "py7zr": "python -m pip install py7zr",
    "tesseract": "Install Tesseract OCR from https://tesseract-ocr.github.io/",
}


@lru_cache(maxsize=1)
def ffmpeg_bin() -> str | None:
    return shutil.which("ffmpeg")


@lru_cache(maxsize=1)
def ffprobe_bin() -> str | None:
    return shutil.which("ffprobe")


def require(name: str) -> str:
    """Return the executable path (or module marker) for a dependency, or raise."""
    if name == "pillow":
        try:
            import PIL  # noqa: F401

            return "pillow"
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise MissingDependency(name, _INSTALL[name]) from exc
    if name == "ffmpeg":
        found = ffmpeg_bin()
    elif name == "ffprobe":
        found = ffprobe_bin()
    elif name in {"resvg_py", "cairosvg", "pypdf", "py7zr"}:
        try:
            __import__(name)
            return name
        except (ImportError, OSError) as exc:
            raise MissingDependency(name, _INSTALL[name]) from exc
    elif name == "tesseract":
        found = shutil.which("tesseract")
    else:
        found = shutil.which(name)
    if not found:
        raise MissingDependency(name, _INSTALL.get(name, f"Install {name} and add it to PATH"))
    return found


def status() -> dict[str, bool]:
    """Return a snapshot of optional dependency availability."""
    result: dict[str, bool] = {}
    for name in ("pillow", "ffmpeg", "ffprobe", "resvg_py", "cairosvg", "pypdf", "py7zr", "tesseract"):
        try:
            require(name)
            result[name] = True
        except MissingDependency:
            result[name] = False
    return result
