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


def _safe_join(root: Path, member: str) -> Path:
    target = (root / member).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ConversionFailed(f"Refusing unsafe archive member: {member}")
    return target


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

        ext = target.name.lower()
        if ext.endswith(".zip"):
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, name in members():
                    if path.is_file():
                        archive.write(path, name)
        else:
            if ext.endswith(".tar.bz2"):
                mode = "w:bz2"
            elif ext.endswith(".tar.xz"):
                mode = "w:xz"
            elif ext.endswith(".tar.gz"):
                mode = "w:gz"
            else:
                mode = "w"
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
        name = source.name.lower()
        if name.endswith(".zip"):
            with zipfile.ZipFile(source) as archive:
                for member in archive.namelist():
                    _safe_join(target, member)  # validate before writing
                    archive.extract(member, path=target)
        elif name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tbz2", ".tar.xz", ".txz")):
            with tarfile.open(source, "r:*") as archive:
                for member in archive.getmembers():
                    if not member.isfile():
                        continue
                    destination = _safe_join(target, member.name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    extracted = archive.extractfile(member)
                    if extracted:
                        destination.write_bytes(extracted.read())
        else:  # .gz single file
            with gzip.open(source, "rb") as packed:
                stem = source.stem or "content"
                (target / stem).write_bytes(packed.read())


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
            for name in archive.getnames():
                _safe_join(target, name)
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
        opener = bz2.open if target.suffix.lower() == ".bz2" else lzma.open
        with open(source, "rb") as raw, opener(target, "wb") as packed:
            shutil.copyfileobj(raw, packed)


class CompressedToFile(Converter):
    name = "decompress-file"
    sources = frozenset({"bz2", "xz"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a bzip2 or xz file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        opener = bz2.open if source.suffix.lower() == ".bz2" else lzma.open
        with opener(source, "rb") as packed, open(target, "wb") as raw:
            shutil.copyfileobj(packed, raw)


for _converter in (
    DirectoryToArchive(),
    ArchiveToDirectory(),
    DirectoryTo7z(),
    SevenZipToDirectory(),
    FileToGzip(),
    GzipToFile(),
    FileToCompressed(),
    CompressedToFile(),
):
    register(_converter)
