"""Directory packing and archive extraction using the standard library."""

from __future__ import annotations

import bz2
import gzip
import lzma
import shutil
import tarfile
import zipfile
from pathlib import Path

from ..formats import ALL_FORMATS, GROUPS
from .base import Converter, ConvertContext, register
from ..errors import ConversionFailed

_ARCHIVES = frozenset(GROUPS["archive"])
_TAR_ARCHIVES = frozenset({"tar", "tar.gz", "tar.bz2", "tar.xz"})
_PLAIN_ARCHIVES = frozenset({"zip", "gz"})
_SEVEN_ZIP = frozenset({"7z"})
_SINGLE_FILES = frozenset(ALL_FORMATS - _ARCHIVES - {"dir", "svg", "pdf"})

# Decompression limits. Archives are untrusted input; without a budget a small
# file can expand to fill the disk (zip bomb). 512 MiB per member and 2 GiB per
# archive are generous for legitimate use while bounding resource exhaustion.
_MAX_MEMBER_BYTES = 512 * 1024 * 1024
_MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024


def _safe_join(root: Path, member: str) -> Path:
    target = (root / member).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ConversionFailed(f"Refusing unsafe archive member: {member}")
    return target


def _read_limited(handle, member: str, used: list[int]) -> bytes:
    """Read a member in chunks, enforcing per-member and total byte budgets."""
    chunks: list[bytes] = []
    size = 0
    while True:
        block = handle.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > _MAX_MEMBER_BYTES:
            raise ConversionFailed(
                f"Archive member '{member}' exceeds the {_MAX_MEMBER_BYTES // (1024 * 1024)} MiB limit"
            )
        used[0] += len(block)
        if used[0] > _MAX_TOTAL_BYTES:
            raise ConversionFailed(
                f"Archive expands beyond the {_MAX_TOTAL_BYTES // (1024 * 1024 * 1024)} GiB limit"
            )
        chunks.append(block)
    return b"".join(chunks)


class DirectoryToArchive(Converter):
    name = "pack-directory"
    sources = frozenset({"dir"})
    targets = frozenset({"zip", "tar", "tar.gz", "tar.bz2", "tar.xz"})
    cost = 3
    note = "Pack a directory into zip, tar, tar.gz, tar.bz2 or tar.xz"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        def members():
            for path in sorted(source.rglob("*")):
                yield path, path.relative_to(source).as_posix()

        fmt = ctx.target_ext(target)
        if fmt == "zip":
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, name in members():
                    if path.is_file():
                        archive.write(path, name)
        else:
            mode = {"tar.bz2": "w:bz2", "tar.xz": "w:xz", "tar.gz": "w:gz"}.get(fmt, "w")
            with tarfile.open(target, mode) as archive:
                for path, name in members():
                    if path.is_file():
                        archive.add(path, arcname=name, recursive=False)


class ArchiveToDirectory(Converter):
    name = "extract-archive"
    sources = frozenset(_TAR_ARCHIVES | _PLAIN_ARCHIVES)
    targets = frozenset({"dir"})
    cost = 3
    note = "Extract zip, tar, tar.* or gz into a directory"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.mkdir(parents=True, exist_ok=True)
        fmt = ctx.source_ext(source)
        used = [0]
        if fmt == "zip":
            with zipfile.ZipFile(source) as archive:
                for info in archive.infolist():
                    _safe_join(target, info.filename)  # validate before writing
                    if info.is_dir():
                        continue
                    destination = _safe_join(target, info.filename)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as handle:
                        destination.write_bytes(_read_limited(handle, info.filename, used))
        elif fmt in _TAR_ARCHIVES:
            with tarfile.open(source, "r:*") as archive:
                for member in archive.getmembers():
                    if not member.isfile():
                        continue
                    destination = _safe_join(target, member.name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    extracted = archive.extractfile(member)
                    if extracted:
                        with extracted:
                            destination.write_bytes(_read_limited(extracted, member.name, used))
        else:  # .gz single file
            with gzip.open(source, "rb") as packed:
                stem = source.stem or "content"
                (target / stem).write_bytes(_read_limited(packed, stem, used))


class DirectoryTo7z(Converter):
    name = "pack-7z"
    sources = frozenset({"dir"})
    targets = frozenset(_SEVEN_ZIP)
    cost = 4
    requires = ("py7zr",)
    note = "Pack a directory into a 7z archive with py7zr"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        import py7zr

        with py7zr.SevenZipFile(target, "w") as archive:
            for path in sorted(source.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(source).as_posix())


class SevenZipToDirectory(Converter):
    name = "extract-7z"
    sources = frozenset(_SEVEN_ZIP)
    targets = frozenset({"dir"})
    cost = 4
    requires = ("py7zr",)
    note = "Extract a 7z archive with py7zr"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        import py7zr

        target.mkdir(parents=True, exist_ok=True)
        with py7zr.SevenZipFile(source, "r") as archive:
            expanded = archive.archiveinfo().uncompressed
            if expanded > _MAX_TOTAL_BYTES:
                raise ConversionFailed(
                    f"Archive expands beyond the {_MAX_TOTAL_BYTES // (1024 * 1024 * 1024)} GiB limit"
                )
            for name in archive.getnames():
                _safe_join(target, name)  # validate before extraction
            archive.extractall(path=target)


class FileToGzip(Converter):
    name = "gzip-file"
    sources = frozenset(_SINGLE_FILES)
    targets = frozenset({"gz"})
    # gzip is a byte-level wrapper, not a semantics-changing bridge. Keep it
    # expensive so the router never uses it as a shortcut between domains.
    cost = 20
    note = "Compress a single file with gzip"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        with open(source, "rb") as raw, gzip.open(target, "wb") as packed:
            shutil.copyfileobj(raw, packed)


class GzipToFile(Converter):
    name = "gunzip-file"
    sources = frozenset({"gz"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a gzip file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        with gzip.open(source, "rb") as packed, open(target, "wb") as raw:
            shutil.copyfileobj(packed, raw)


class FileToCompressed(Converter):
    name = "compress-file"
    sources = frozenset(_SINGLE_FILES)
    targets = frozenset({"bz2", "xz"})
    # Byte-level wrappers are deliberately expensive, like gzip.
    cost = 20
    note = "Compress a single file with bzip2 or xz"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        opener = bz2.open if ctx.target_ext(target) == "bz2" else lzma.open
        with open(source, "rb") as raw, opener(target, "wb") as packed:
            shutil.copyfileobj(raw, packed)


class CompressedToFile(Converter):
    name = "decompress-file"
    sources = frozenset({"bz2", "xz"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a bzip2 or xz file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        opener = bz2.open if ctx.source_ext(source) == "bz2" else lzma.open
        with opener(source, "rb") as packed, open(target, "wb") as raw:
            shutil.copyfileobj(packed, raw)


class FileToModernCompressed(Converter):
    name = "compress-modern"
    sources = frozenset(_SINGLE_FILES)
    targets = frozenset({"zst", "br"})
    # Byte-level wrapper: keep the cost high so the router never uses it as a
    # shortcut between unrelated formats.
    cost = 20
    requires = ("zstandard", "brotli")
    note = "Compress a single file with Zstandard or Brotli"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.target_ext(target)
        raw_bytes = source.read_bytes()
        if fmt == "zst":
            import zstandard

            packed = zstandard.ZstdCompressor().compress(raw_bytes)
        else:
            import brotli

            packed = brotli.compress(raw_bytes)
        target.write_bytes(packed)


class ModernCompressedToFile(Converter):
    name = "decompress-modern"
    sources = frozenset({"zst", "br"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    requires = ("zstandard", "brotli")
    note = "Decompress a Zstandard or Brotli file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        packed = source.read_bytes()
        try:
            if fmt == "zst":
                import zstandard

                raw = zstandard.ZstdDecompressor().decompress(packed)
            else:
                import brotli

                raw = brotli.decompress(packed)
        except Exception as exc:  # corrupt or truncated stream
            raise ConversionFailed(f"Cannot decompress {fmt}: {exc}") from exc
        if len(raw) > _MAX_TOTAL_BYTES:
            raise ConversionFailed(
                f"Decompressed stream exceeds the "
                f"{_MAX_TOTAL_BYTES // (1024 * 1024 * 1024)} GiB limit"
            )
        target.write_bytes(raw)


for _converter in (
    DirectoryToArchive(),
    ArchiveToDirectory(),
    DirectoryTo7z(),
    SevenZipToDirectory(),
    FileToGzip(),
    GzipToFile(),
    FileToCompressed(),
    CompressedToFile(),
    FileToModernCompressed(),
    ModernCompressedToFile(),
):
    register(_converter)
