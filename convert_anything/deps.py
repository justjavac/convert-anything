"""Dependency discovery. All checks are lazy so importing the package is cheap.

Binary dependencies are resolved in a platform-aware order:

1. ``CONVERT_ANYTHING_<NAME>`` environment override (absolute path to the binary)
2. ``PATH`` lookup via :func:`shutil.which`
3. Well-known install locations for Windows, macOS and Linux (Homebrew, winget,
   Scoop, Chocolatey, distro packages, snap)

Step 3 matters on Windows, where ``ffmpeg`` and ``tesseract`` installers do not
always add themselves to ``PATH``; without it the engine would report a working
machine as unsupported.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import sys
from functools import lru_cache

from .errors import MissingDependency

WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"

_MODULES = {
    "pillow": "PIL",
    "resvg_py": "resvg_py",
    "cairosvg": "cairosvg",
    "pypdf": "pypdf",
    "pypdfium2": "pypdfium2",
    "py7zr": "py7zr",
    "pillow_heif": "pillow_heif",
    "zstandard": "zstandard",
    "brotli": "brotli",
}

# Modules with a documented minimum version. Pillow's ImageFont.load_default
# only accepts a size argument from 10.1 onward; older builds silently render
# a tiny bitmap font instead of failing, so doctor must report it explicitly.
MIN_VERSIONS: dict[str, tuple[int, ...]] = {"pillow": (10, 1)}

_PIP = {
    "pillow": "python -m pip install 'Pillow>=10.1'",
    "resvg_py": "python -m pip install resvg-py",
    "cairosvg": "python -m pip install cairosvg",
    "pypdf": "python -m pip install pypdf",
    "pypdfium2": "python -m pip install pypdfium2",
    "py7zr": "python -m pip install py7zr",
    "pillow_heif": "python -m pip install pillow-heif",
    "zstandard": "python -m pip install zstandard",
    "brotli": "python -m pip install brotli",
}

_BINARY_HINTS = {
    "ffmpeg": {
        "win": "winget install --id Gyan.FFmpeg -e (or download from https://ffmpeg.org/download.html and add its bin directory to PATH)",
        "mac": "brew install ffmpeg",
        "linux": "sudo apt install ffmpeg (or use your distribution's package manager)",
    },
    "ffprobe": {
        "win": "winget install --id Gyan.FFmpeg -e (ffprobe ships with ffmpeg)",
        "mac": "brew install ffmpeg",
        "linux": "sudo apt install ffmpeg (ffprobe ships with ffmpeg)",
    },
    "tesseract": {
        "win": "winget install --id UB-Mannheim.TesseractOCR -e (or https://github.com/UB-Mannheim/tesseract/wiki)",
        "mac": "brew install tesseract",
        "linux": "sudo apt install tesseract-ocr",
    },
}

# Extra search locations used when the binary is missing from PATH.
_BINARY_CANDIDATES: dict[str, tuple[str, ...]] = {
    "ffmpeg": (
        r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe",
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\**\bin\ffmpeg.exe",
        r"%ProgramFiles%\ffmpeg\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"%ProgramData%\chocolatey\bin\ffmpeg.exe",
        "~/scoop/shims/ffmpeg.exe",
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/opt/local/bin/ffmpeg",
        "/snap/bin/ffmpeg",
        "/usr/bin/ffmpeg",
    ),
    "ffprobe": (
        r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffprobe.exe",
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\**\bin\ffprobe.exe",
        r"%ProgramFiles%\ffmpeg\bin\ffprobe.exe",
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"%ProgramData%\chocolatey\bin\ffprobe.exe",
        "~/scoop/shims/ffprobe.exe",
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/opt/local/bin/ffprobe",
        "/snap/bin/ffprobe",
        "/usr/bin/ffprobe",
    ),
    "tesseract": (
        r"%ProgramFiles%\Tesseract-OCR\tesseract.exe",
        r"%ProgramFiles(x86)%\Tesseract-OCR\tesseract.exe",
        r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe",
        r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe",
        r"%ProgramData%\chocolatey\bin\tesseract.exe",
        "~/scoop/shims/tesseract.exe",
        "/opt/homebrew/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/opt/local/bin/tesseract",
        "/snap/bin/tesseract",
        "/usr/bin/tesseract",
    ),
}


def _platform_key() -> str:
    if WINDOWS:
        return "win"
    return "mac" if MACOS else "linux"


def install_hint(name: str) -> str:
    """Return a platform-appropriate installation command for a dependency."""
    if name in _PIP:
        return _PIP[name]
    hints = _BINARY_HINTS.get(name)
    if hints:
        return hints[_platform_key()]
    return f"Install {name} and add it to PATH"


def _expand(pattern: str) -> str:
    expanded = os.path.expandvars(os.path.expanduser(pattern))
    if WINDOWS:
        expanded = expanded.replace("/", os.sep)
    return expanded


def resolve_binary(name: str) -> str | None:
    """Locate an external executable across PATH and platform-specific locations."""
    override = os.environ.get(f"CONVERT_ANYTHING_{name.upper()}")
    if override:
        candidate = _expand(override)
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which(name)
    if found:
        return found
    for pattern in _BINARY_CANDIDATES.get(name, ()):
        expanded = _expand(pattern)
        if any(char in expanded for char in "*?["):
            for match in sorted(glob.glob(expanded, recursive=True)):
                if os.path.isfile(match):
                    return match
            continue
        if os.path.isfile(expanded):
            return expanded
    return None


@lru_cache(maxsize=1)
def ffmpeg_bin() -> str | None:
    return resolve_binary("ffmpeg")


@lru_cache(maxsize=1)
def ffprobe_bin() -> str | None:
    return resolve_binary("ffprobe")


@lru_cache(maxsize=1)
def tesseract_bin() -> str | None:
    return resolve_binary("tesseract")


def require(name: str) -> str:
    """Return the executable path (or module marker) for a dependency, or raise."""
    if name in _MODULES:
        try:
            __import__(_MODULES[name])
            return name
        except (ImportError, OSError) as exc:  # pragma: no cover - depends on environment
            raise MissingDependency(name, install_hint(name)) from exc
    if name == "ffmpeg":
        found = ffmpeg_bin()
    elif name == "ffprobe":
        found = ffprobe_bin()
    elif name == "tesseract":
        found = tesseract_bin()
    else:
        found = resolve_binary(name)
    if not found:
        raise MissingDependency(name, install_hint(name))
    return found


def module_version(name: str) -> str | None:
    """Return the installed version of a Python dependency, when discoverable."""
    module = _MODULES.get(name)
    if not module:
        return None
    try:
        imported = __import__(module)
    except (ImportError, OSError):
        return None
    version = getattr(imported, "__version__", None)
    return str(version) if version else None


def meets_min_version(name: str) -> bool | None:
    """Check a module against its documented minimum, or None if unspecified."""
    minimum = MIN_VERSIONS.get(name)
    if minimum is None:
        return None
    version = module_version(name)
    if version is None:
        return False
    parts = tuple(int(part) for part in re.findall(r"\d+", version)[: len(minimum)])
    return parts + (0,) * (len(minimum) - len(parts)) >= minimum


def status() -> dict[str, bool]:
    """Return a snapshot of optional dependency availability (cached per process)."""
    return dict(_status_cached())


def refresh_status() -> None:
    """Drop cached probe results, e.g. after installing a dependency at runtime."""
    _status_cached.cache_clear()
    ffmpeg_bin.cache_clear()
    ffprobe_bin.cache_clear()
    tesseract_bin.cache_clear()


@lru_cache(maxsize=1)
def _status_cached() -> tuple[tuple[str, bool], ...]:
    result: list[tuple[str, bool]] = []
    for name in (
        "pillow",
        "ffmpeg",
        "ffprobe",
        "resvg_py",
        "cairosvg",
        "pypdf",
        "pypdfium2",
        "py7zr",
        "pillow_heif",
        "zstandard",
        "brotli",
        "tesseract",
    ):
        try:
            require(name)
            result.append((name, True))
        except MissingDependency:
            result.append((name, False))
    return tuple(result)
