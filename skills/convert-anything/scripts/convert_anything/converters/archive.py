"""Directory packing and archive extraction using the standard library."""

from __future__ import annotations

import bz2
import gzip
import lzma
import shutil
import struct
import tarfile
import zipfile
import zlib
from pathlib import Path

from ..formats import ALL_FORMATS, GROUPS
from .base import Converter, ConvertContext, register
from ..errors import ConversionFailed

_ARCHIVES = frozenset(GROUPS["archive"])
_TAR_ARCHIVES = frozenset({"tar", "tar.gz", "tar.bz2", "tar.xz"})
_PLAIN_ARCHIVES = frozenset({"zip", "gz"})
_AR_ARCHIVES = frozenset({"ar", "cpio"})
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


def _ar_header(name: str, size: int) -> bytes:
    return (
        f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{size:<10}`\n"
    ).encode("ascii")


def _ar_archive(entries: list[tuple[str, bytes]]) -> bytes:
    """Build a GNU ar archive with a long-name table when needed."""
    long_names = bytearray()
    fields: list[tuple[str, bytes]] = []
    for name, body in entries:
        if len(name) <= 15 and name.isascii() and "/" not in name:
            fields.append((name + "/", body))
        else:
            offset = len(long_names)
            long_names += name.encode("utf-8") + b"/\n"
            fields.append((f"/{offset}", body))
    out = bytearray(b"!<arch>\n")
    if long_names:
        table = bytes(long_names)
        out += _ar_header("//", len(table)) + table
        if len(table) & 1:
            out += b"\n"
    for name, body in fields:
        out += _ar_header(name, len(body)) + body
        if len(body) & 1:
            out += b"\n"
    return bytes(out)


def _ar_members(data: bytes) -> list[tuple[str, bytes]]:
    if not data.startswith(b"!<arch>\n"):
        raise ConversionFailed("not an ar archive")
    pos = 8
    long_names = b""
    members: list[tuple[str, bytes]] = []
    while pos + 60 <= len(data):
        header = data[pos:pos + 60]
        if header[58:60] != b"`\n":
            raise ConversionFailed("corrupt ar member header")
        raw_name = header[0:16].decode("latin-1", "replace").rstrip()
        try:
            size = int(header[48:58].decode("latin-1", "replace").strip())
        except ValueError as exc:
            raise ConversionFailed("invalid ar member size") from exc
        body_start = pos + 60
        body_end = body_start + size
        if body_end > len(data):
            raise ConversionFailed("truncated ar member")
        body = data[body_start:body_end]
        pos = body_end + (size & 1)
        if raw_name == "//":
            long_names = body
            continue
        if raw_name in {"/", "/SYM64/", "__.SYMDEF", "__.SYMDEF SORTED"}:
            continue
        if raw_name.startswith("/") and raw_name[1:].isdigit():
            offset = int(raw_name[1:])
            end = long_names.find(b"/\n", offset)
            if end < 0:
                end = long_names.find(b"\n", offset)
            if end < 0:
                end = len(long_names)
            name = long_names[offset:end].decode("utf-8", "replace")
        elif raw_name.startswith("#1/"):
            try:
                name_len = int(raw_name[3:])
            except ValueError:
                name_len = 0
            name = body[:name_len].decode("utf-8", "replace").rstrip("\x00")
            body = body[name_len:]
        else:
            name = raw_name[:-1] if raw_name.endswith("/") else raw_name
        if not name:
            continue
        members.append((name, body))
        if len(members) > 100_000:
            raise ConversionFailed("ar member limit exceeded")
    return members


def _cpio_archive(entries: list[tuple[str, bytes]]) -> bytes:
    """Build a SVR4 newc-format cpio archive."""
    out = bytearray()

    def add_record(ino: int, name: bytes, body: bytes) -> None:
        fields = (
            ino, 0o100644, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name), 0,
        )
        out.extend(b"070701" + "".join(f"{value:08x}" for value in fields).encode("ascii"))
        out.extend(name)
        out.extend(b"\x00" * (-len(out) % 4))
        out.extend(body)
        out.extend(b"\x00" * (-len(out) % 4))

    for index, (name, body) in enumerate(entries, 1):
        add_record(index, name.encode("utf-8") + b"\x00", body)
    add_record(0, b"TRAILER!!!\x00", b"")
    return bytes(out)


def _cpio_members(data: bytes) -> list[tuple[str, bytes]]:
    members: list[tuple[str, bytes]] = []
    pos = 0
    if data.startswith((b"070701", b"070702")):
        while pos + 110 <= len(data):
            if data[pos:pos + 6] not in {b"070701", b"070702"}:
                raise ConversionFailed("unsupported cpio header")
            fields: list[int] = []
            for index in range(13):
                raw = data[pos + 6 + 8 * index:pos + 6 + 8 * (index + 1)]
                try:
                    fields.append(int(raw, 16))
                except ValueError as exc:
                    raise ConversionFailed("invalid cpio header field") from exc
            mode, filesize, namesize = fields[1], fields[6], fields[11]
            name_start = pos + 110
            name_end = name_start + namesize
            if name_end > len(data):
                raise ConversionFailed("truncated cpio member name")
            name = data[name_start:name_end].rstrip(b"\x00").decode("utf-8", "replace")
            pos = (name_end + 3) & ~3
            if name == "TRAILER!!!":
                break
            body_end = pos + filesize
            if body_end > len(data):
                raise ConversionFailed("truncated cpio member")
            if mode & 0o170000 != 0o040000:
                members.append((name, data[pos:body_end]))
            pos = (body_end + 3) & ~3
    elif data.startswith(b"070707"):
        while pos + 76 <= len(data):
            if data[pos:pos + 6] != b"070707":
                raise ConversionFailed("unsupported cpio header")
            def octal(start: int, length: int) -> int:
                try:
                    return int(data[pos + start:pos + start + length], 8)
                except ValueError as exc:
                    raise ConversionFailed("invalid cpio header field") from exc

            mode = octal(18, 6)
            namesize = octal(59, 6)
            filesize = octal(65, 11)
            name_start = pos + 76
            name_end = name_start + namesize
            if name_end > len(data):
                raise ConversionFailed("truncated cpio member name")
            name = data[name_start:name_end].rstrip(b"\x00").decode("utf-8", "replace")
            pos = name_end
            if name == "TRAILER!!!":
                break
            body_end = pos + filesize
            if body_end > len(data):
                raise ConversionFailed("truncated cpio member")
            if mode & 0o170000 != 0o040000:
                members.append((name, data[pos:body_end]))
            pos = body_end
    else:
        raise ConversionFailed("unsupported cpio format (newc and odc are supported)")
    if len(members) > 100_000:
        raise ConversionFailed("cpio member limit exceeded")
    return members


_LZIP_FILTER_BASE = {"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2}


def _lzip_compress(data: bytes) -> bytes:
    dict_size = 1 << 23
    compressor = lzma.LZMACompressor(
        format=lzma.FORMAT_RAW,
        filters=[dict(_LZIP_FILTER_BASE, dict_size=dict_size)],
    )
    payload = compressor.compress(data) + compressor.flush()
    header = b"LZIP" + bytes([1, 23])
    footer = struct.pack(
        "<IQQ", zlib.crc32(data) & 0xFFFFFFFF, len(data), 6 + len(payload) + 20
    )
    return header + payload + footer


def _lzip_decompress(data: bytes) -> bytes:
    out = bytearray()
    pos = 0
    while pos < len(data):
        if pos + 6 > len(data) or data[pos:pos + 4] != b"LZIP":
            raise ConversionFailed("not an lzip stream")
        version, code = data[pos + 4], data[pos + 5]
        if version not in (0, 1):
            raise ConversionFailed("unsupported lzip version")
        bits = code & 0x1F
        if bits < 12 or bits > 29:
            raise ConversionFailed("invalid lzip dictionary size")
        dict_size = 1 << bits
        dict_size -= (dict_size // 16) * ((code >> 5) & 0x07)
        decompressor = lzma.LZMADecompressor(
            format=lzma.FORMAT_RAW,
            filters=[dict(_LZIP_FILTER_BASE, dict_size=dict_size)],
        )
        try:
            chunk = decompressor.decompress(data[pos + 6:])
        except lzma.LZMAError as exc:
            raise ConversionFailed(f"invalid lzip stream: {exc}") from exc
        if not decompressor.eof:
            raise ConversionFailed("truncated lzip stream")
        stream_len = len(data) - (pos + 6) - len(decompressor.unused_data)
        footer_start = pos + 6 + stream_len
        if footer_start + 20 > len(data):
            raise ConversionFailed("truncated lzip footer")
        crc, size, member_size = struct.unpack_from("<IQQ", data, footer_start)
        if len(chunk) != size or (zlib.crc32(chunk) & 0xFFFFFFFF) != crc:
            raise ConversionFailed("lzip CRC or size mismatch")
        if member_size != footer_start + 20 - pos:
            raise ConversionFailed("lzip member size mismatch")
        out += chunk
        if len(out) > _MAX_TOTAL_BYTES:
            raise ConversionFailed(
                f"Decompressed stream exceeds the "
                f"{_MAX_TOTAL_BYTES // (1024 * 1024 * 1024)} GiB limit"
            )
        pos = footer_start + 20
    if not data:
        raise ConversionFailed("empty lzip stream")
    return bytes(out)


class DirectoryToArchive(Converter):
    name = "pack-directory"
    sources = frozenset({"dir"})
    targets = frozenset({"zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "ar", "cpio"})
    cost = 3
    note = "Pack a directory into zip, tar, tar.*, ar or cpio"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        def members():
            for path in sorted(source.rglob("*")):
                yield path, path.relative_to(source).as_posix()

        fmt = ctx.target_ext(target)
        if fmt in _AR_ARCHIVES:
            entries = [(name, path.read_bytes()) for path, name in members() if path.is_file()]
            if not entries:
                raise ConversionFailed("directory has no files to pack")
            packed = _ar_archive(entries) if fmt == "ar" else _cpio_archive(entries)
            target.write_bytes(packed)
        elif fmt == "zip":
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
    sources = frozenset(_TAR_ARCHIVES | _PLAIN_ARCHIVES | _AR_ARCHIVES)
    targets = frozenset({"dir"})
    cost = 3
    note = "Extract zip, tar, tar.*, gz, ar or cpio into a directory"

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
        elif fmt in _AR_ARCHIVES:
            raw = source.read_bytes()
            members = _ar_members(raw) if fmt == "ar" else _cpio_members(raw)
            for name, body in members:
                destination = _safe_join(target, name)
                used[0] += len(body)
                if len(body) > _MAX_MEMBER_BYTES or used[0] > _MAX_TOTAL_BYTES:
                    raise ConversionFailed(f"Archive member '{name}' exceeds the extraction limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(body)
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
    targets = frozenset({"bz2", "xz", "lzma"})
    # Byte-level wrappers are deliberately expensive, like gzip.
    cost = 20
    note = "Compress a single file with bzip2, xz or LZMA alone"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.target_ext(target)
        if fmt == "lzma":
            with open(source, "rb") as raw, lzma.LZMAFile(
                target, "wb", format=lzma.FORMAT_ALONE
            ) as packed:
                shutil.copyfileobj(raw, packed)
            return
        opener = bz2.open if fmt == "bz2" else lzma.open
        with open(source, "rb") as raw, opener(target, "wb") as packed:
            shutil.copyfileobj(raw, packed)


class CompressedToFile(Converter):
    name = "decompress-file"
    sources = frozenset({"bz2", "xz", "lzma"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a bzip2, xz or LZMA alone file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        if fmt == "lzma":
            with lzma.LZMAFile(source, "rb", format=lzma.FORMAT_ALONE) as packed, open(
                target, "wb"
            ) as raw:
                shutil.copyfileobj(packed, raw)
            return
        opener = bz2.open if fmt == "bz2" else lzma.open
        with opener(source, "rb") as packed, open(target, "wb") as raw:
            shutil.copyfileobj(packed, raw)


class FileToLzip(Converter):
    name = "lzip-file"
    sources = frozenset(_SINGLE_FILES)
    targets = frozenset({"lzip"})
    cost = 20
    note = "Compress a single file with lzip"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.write_bytes(_lzip_compress(source.read_bytes()))


class LzipToFile(Converter):
    name = "unlzip-file"
    sources = frozenset({"lzip"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a lzip file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.write_bytes(_lzip_decompress(source.read_bytes()))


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
    FileToLzip(),
    LzipToFile(),
    FileToModernCompressed(),
    ModernCompressedToFile(),
):
    register(_converter)
