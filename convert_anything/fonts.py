"""Cross-platform font discovery for rendering text into images and PDFs.

Pillow ships no Unicode font, so a hard-coded list of font paths silently
degrades to a tiny bitmap font on any machine that does not have that exact
file. This module searches the platform's font directories instead, prefers a
CJK-capable face when the text contains CJK characters, and always returns a
usable font object.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"

_CJK_PREFERRED = (
    "msyh.ttc",            # Microsoft YaHei (Windows)
    "msyhbd.ttc",
    "Deng.ttf",            # DengXian (Windows 10+)
    "simhei.ttf",
    "simsun.ttc",
    "PingFang.ttc",        # macOS
    "Hiragino Sans GB.ttc",
    "STHeiti Medium.ttc",
    "NotoSansCJK-Regular.ttc",
    "NotoSansCJKsc-Regular.otf",
    "NotoSansSC-Regular.otf",
    "SourceHanSansSC-Regular.otf",
    "wqy-zenhei.ttc",
    "wqy-microhei.ttc",
    "DroidSansFallbackFull.ttf",
)

_MONO_PREFERRED = (
    "consola.ttf",         # Consolas (Windows)
    "cour.ttf",
    "Menlo.ttc",           # macOS
    "SFMono-Regular.otf",
    "DejaVuSansMono.ttf",
    "LiberationMono-Regular.ttf",
    "NotoSansMono-Regular.ttf",
)

_SANS_PREFERRED = (
    "segoeui.ttf",         # Segoe UI (Windows)
    "arial.ttf",
    "Helvetica.ttc",       # macOS
    "SFNS.ttf",
    "DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "NotoSans-Regular.ttf",
)


def _font_dirs() -> tuple[Path, ...]:
    dirs: list[Path] = []
    if WINDOWS:
        windir = os.environ.get("WINDIR") or r"C:\Windows"
        dirs.append(Path(windir) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    elif MACOS:
        dirs += [
            Path("/System/Library/Fonts"),
            Path("/System/Library/Fonts/Supplemental"),
            Path("/Library/Fonts"),
            Path.home() / "Library" / "Fonts",
        ]
    else:
        dirs += [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".fonts",
            Path.home() / ".local" / "share" / "fonts",
            Path("/usr/share/fonts/truetype"),
            Path("/usr/share/fonts/opentype"),
        ]
    return tuple(directory for directory in dirs if directory.is_dir())


@lru_cache(maxsize=8)
def _font_index(directory: str) -> tuple[Path, ...]:
    """Return font files under one directory, walking at most three levels."""
    root = Path(directory)
    found: list[Path] = []
    try:
        for current, _subdirs, files in os.walk(root):
            depth = len(Path(current).relative_to(root).parts)
            if depth > 2:
                continue
            for name in files:
                if name.lower().endswith((".ttf", ".ttc", ".otf")):
                    found.append(Path(current) / name)
    except OSError:  # pragma: no cover - unreadable font directory
        return ()
    return tuple(found)


def _available_fonts() -> tuple[Path, ...]:
    fonts: list[Path] = []
    for directory in _font_dirs():
        fonts.extend(_font_index(str(directory)))
    return tuple(fonts)


def _fc_match(pattern: str) -> str | None:
    """Ask fontconfig for a font file; Linux-only best-effort fallback."""
    if WINDOWS or MACOS or not shutil.which("fc-match"):
        return None
    try:
        process = subprocess.run(
            ["fc-match", "-f", "%{file}", pattern],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - no fontconfig
        return None
    candidate = Path(process.stdout.strip())
    return str(candidate) if process.returncode == 0 and candidate.is_file() else None


def needs_cjk(text: str) -> bool:
    """True when *text* contains characters outside the Latin/Greek/Cyrillic range."""
    for char in text:
        code = ord(char)
        if code < 0x2E80:
            continue
        if (
            0x2E80 <= code <= 0x9FFF      # CJK radicals, kana, unified ideographs
            or 0xA960 <= code <= 0xA97F   # Hangul Jamo Extended-A
            or 0xAC00 <= code <= 0xD7FF   # Hangul syllables
            or 0xF900 <= code <= 0xFAFF   # CJK compatibility ideographs
            or 0xFF00 <= code <= 0xFFEF   # half/full-width forms
            or 0x20000 <= code <= 0x3FFFF  # CJK extensions B+
        ):
            return True
    return False


def find_font(text: str = "", *, mono: bool = False) -> str | None:
    """Return a font file path suitable for *text*, or None when none is installed."""
    fonts = _available_fonts()
    if not fonts:
        return None
    by_name = {font.name.lower(): font for font in reversed(fonts)}
    order: list[tuple[str, ...]] = []
    if needs_cjk(text):
        order.append(_CJK_PREFERRED)
    order.append(_MONO_PREFERRED if mono else _SANS_PREFERRED)
    order.append(_CJK_PREFERRED if not needs_cjk(text) else _SANS_PREFERRED)
    for group in order:
        for name in group:
            found = by_name.get(name.lower())
            if found:
                return str(found)
    # Substring match: covers versioned names such as NotoSansCJK-Regular-2.otf
    keywords = ("cjk", "noto", "dejavu", "liberation", "arial", "unicode") if needs_cjk(text) else (
        "sans",
        "dejavu",
        "liberation",
    )
    for keyword in keywords:
        for font in fonts:
            if keyword in font.name.lower():
                return str(font)
    if needs_cjk(text):
        matched = _fc_match(":lang=zh-cn")
        if matched:
            return matched
    return str(fonts[0])


def load_font(size: int, text: str = "", *, mono: bool = False, path: str | None = None):
    """Load a TrueType font of *size* px, degrading gracefully to Pillow's default."""
    candidates: list[str] = []
    if path:
        candidates.append(path)
    discovered = find_font(text, mono=mono)
    if discovered and discovered not in candidates:
        candidates.append(discovered)
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except (OSError, ValueError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow < 10.1
        return ImageFont.load_default()


def describe() -> dict[str, object]:
    """Summarise font availability for ``doctor``."""
    fonts = _available_fonts()
    sample = find_font("测试 Test")
    return {
        "directories": [str(directory) for directory in _font_dirs()],
        "files": len(fonts),
        "cjk_capable": bool(sample and needs_cjk("测试") and _looks_cjk(sample)),
        "selected": sample,
    }


def _looks_cjk(path: str) -> bool:
    name = Path(path).name.lower()
    return any(
        token in name
        for token in ("cjk", "yahei", "msyh", "simhei", "simsun", "pingfang", "hiragino", "heiti", "wqy", "deng", "noto")
    )
