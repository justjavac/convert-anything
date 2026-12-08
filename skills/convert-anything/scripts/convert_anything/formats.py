"""Format vocabulary, aliases, grouping and lightweight content sniffing."""

from __future__ import annotations

from pathlib import Path

from .alias_data import EXTENSION_ALIASES

# Canonical names are lowercase, without a leading dot.
# EXTENSION_ALIASES contains 1000+ real-world extensions, codec names, MIME-ish
# tokens and ffmpeg container names. The small core map overrides any collision
# so the canonical routing vocabulary stays authoritative.
_CORE_ALIASES: dict[str, str] = {
    "jpeg": "jpg",
    "tif": "tiff",
    "htm": "html",
    "yml": "yaml",
    "mpeg": "mp4",
    "aif": "aiff",
    "tgz": "tar.gz",
}
ALIASES: dict[str, str] = {**EXTENSION_ALIASES, **_CORE_ALIASES}

GROUPS: dict[str, set[str]] = {
    "text": {
        "txt", "md", "html", "xml", "json", "csv", "tsv", "yaml",
        "base64", "hex", "url", "log", "ini",
    },
    "image": {
        "png", "jpg", "webp", "bmp", "gif", "tiff", "ico", "svg", "pdf",
        "ppm", "pgm", "pbm", "tga",
    },
    "audio": {
        "mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff",
        "ac3", "eac3", "m4b", "caf", "amr", "wv",
    },
    "video": {
        "mp4", "mkv", "webm", "avi", "mov", "flv", "wmv",
        "m4v", "ts", "ogv", "3gp", "vob",
    },
    "archive": {"zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "7z", "gz", "bz2", "xz"},
    "document": {"docx", "xlsx", "pptx", "odt", "epub", "rtf", "ipynb", "fb2"},
    "subtitle": {"srt", "vtt", "ass", "ssa", "sbv", "lrc"},
}

ALL_FORMATS: frozenset[str] = frozenset(
    fmt for formats in GROUPS.values() for fmt in formats
) | {"dir"}

GROUP_OF: dict[str, str] = {
    fmt: group for group, formats in GROUPS.items() for fmt in formats
}
GROUP_OF["dir"] = "archive"

ENGINE_BY_GROUP: dict[str, str] = {
    "text": "Python standard library",
    "image": "Pillow / ffmpeg",
    "audio": "ffmpeg",
    "video": "ffmpeg",
    "archive": "Python standard library / py7zr",
    "document": "Python standard library (OOXML / ODF / EPUB / RTF / notebook)",
    "subtitle": "Python standard library",
}

_MAGIC: list[tuple[bytes, str]] = [
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
    (b"%PDF", "pdf"),
    (b"PK\x03\x04", "zip"),
    (b"RIFF", "wav"),  # refined below
    (b"ID3", "mp3"),
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
    (b"\x1a\x45\xdf\xa3", "mkv"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b", "gz"),
    (b"BZh", "bz2"),
    (b"\xfd7zXZ\x00", "xz"),
]


def normalize(fmt: str) -> str:
    """Normalize a format token (extension, alias or group reference)."""
    token = fmt.strip().lower().lstrip(".")
    return ALIASES.get(token, token)


def suffix_of(path: str | Path) -> str:
    """Return the canonical extension of a path, including compound archives."""
    name = Path(path).name.lower()
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if name.endswith(compound):
            return normalize(compound.lstrip("."))
    suffix = Path(path).suffix.lower().lstrip(".")
    return normalize(suffix)


def sniff(path: str | Path) -> str | None:
    """Guess a format from magic bytes. Returns None when unknown."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(64)
    except OSError:
        return None
    for magic, candidate in _MAGIC:
        if not head.startswith(magic):
            continue
        if candidate == "wav":
            form = head[8:12]
            if form == b"WAVE":
                return "wav"
            if form == b"AVI ":
                return "avi"
            if form == b"WEBP":
                return "webp"
            return None
        return candidate
    if len(head) > 12 and head[4:8] == b"ftyp":
        return "mp4"
    return None


def detect(path: str | Path, hint: str | None = None) -> str:
    """Detect the format of an input path.

    Explicit hints win; otherwise use the extension, falling back to magic bytes.
    A directory is always reported as ``dir``.
    """
    if hint:
        return normalize(hint)
    path = Path(path)
    if path.is_dir():
        return "dir"
    ext = suffix_of(path)
    if ext in ALL_FORMATS:
        return ext
    guessed = sniff(path)
    return guessed if guessed and guessed in ALL_FORMATS else ext or "txt"


def group_of(fmt: str) -> str:
    """Return the media group for a canonical format."""
    fmt = normalize(fmt)
    return GROUP_OF.get(fmt, "text" if fmt in GROUPS["text"] else "unknown")


def matches(token: str, fmt: str) -> bool:
    """Match a converter selector token against a format.

    Tokens beginning with ``@`` denote a whole group (e.g. ``@image``).
    """
    fmt = normalize(fmt)
    if token.startswith("@"):
        return fmt in GROUPS.get(token[1:], set())
    return normalize(token) == fmt


def expand(token: str) -> set[str]:
    """Expand a selector token into the set of formats it covers."""
    if token.startswith("@"):
        return set(GROUPS.get(token[1:], set()))
    return {normalize(token)}


def is_known(fmt: str) -> bool:
    return normalize(fmt) in ALL_FORMATS
