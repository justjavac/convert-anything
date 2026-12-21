"""Directory packing and archive extraction using the standard library."""

from __future__ import annotations

import bz2
import gzip
import io
import json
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


def _lzw_compress(data: bytes, maxbits: int = 16) -> bytes:
    """Compress bytes into the Unix compress (.Z) LZW format."""
    if maxbits < 9 or maxbits > 16:
        raise ConversionFailed("LZW maxbits must be between 9 and 16")
    out = bytearray(b"\x1f\x9d" + bytes([0x80 | maxbits, 0]))
    if not data:
        return bytes(out)
    max_code = 1 << maxbits
    clear = 256
    width = 9
    maxcode = (1 << width) - 1
    free = 257
    bitbuf = 0
    bitcount = 0

    def emit(code: int, bits: int) -> None:
        nonlocal bitbuf, bitcount
        bitbuf |= code << bitcount
        bitcount += bits
        while bitcount >= 8:
            out.append(bitbuf & 0xFF)
            bitbuf >>= 8
            bitcount -= 8

    def emit_code(code: int) -> None:
        nonlocal width, maxcode
        while free > maxcode and width < maxbits:
            width += 1
            maxcode = (1 << width) - 1
        emit(code, width)

    table: dict[tuple[int, int], int] = {}
    emit(clear, width)
    w_code = data[0]
    for byte in data[1:]:
        key = (w_code, byte)
        if key in table:
            w_code = table[key]
            continue
        emit_code(w_code)
        if free < max_code:
            table[key] = free
            free += 1
        else:
            emit(clear, width)
            table.clear()
            width = 9
            maxcode = (1 << width) - 1
            free = 257
        w_code = byte
    emit_code(w_code)
    if bitcount:
        out.append(bitbuf & 0xFF)
    return bytes(out)


def _lzw_decompress(data: bytes) -> bytes:
    """Decompress a Unix compress (.Z) LZW stream."""
    if len(data) < 3 or data[:2] != b"\x1f\x9d":
        raise ConversionFailed("not a Unix compress (.Z) stream")
    flags = data[2]
    maxbits = flags & 0x1F
    if maxbits < 9 or maxbits > 16:
        raise ConversionFailed("invalid .Z maxbits")
    block_mode = bool(flags & 0x80)
    pos = 4 if block_mode else 3
    if pos > len(data):
        raise ConversionFailed("truncated .Z header")
    max_code = 1 << maxbits
    clear = 256
    width = 9
    maxcode = (1 << width) - 1
    free = 257 if block_mode else 256
    bitbuf = 0
    bitcount = 0
    table: dict[int, bytes] = {}
    out = bytearray()

    def read_code() -> int | None:
        nonlocal bitbuf, bitcount, pos
        while bitcount < width:
            if pos >= len(data):
                return None
            bitbuf |= data[pos] << bitcount
            pos += 1
            bitcount += 8
        code = bitbuf & ((1 << width) - 1)
        bitbuf >>= width
        bitcount -= width
        return code

    def seq(code: int) -> bytes:
        return bytes([code]) if code < 256 else table[code]

    prev: int | None = None
    while True:
        if free + 1 > maxcode and width < maxbits:
            width += 1
            maxcode = (1 << width) - 1
        code = read_code()
        if code is None:
            break
        if block_mode and code == clear:
            table.clear()
            width = 9
            maxcode = (1 << width) - 1
            free = 257
            prev = None
            continue
        if prev is None:
            if code >= 256:
                raise ConversionFailed("invalid initial LZW code")
            out.append(code)
            prev = code
            continue
        if code < 256:
            entry = bytes([code])
        elif code < free:
            entry = table[code]
        elif code == free:
            entry = seq(prev) + seq(prev)[:1]
        else:
            raise ConversionFailed("invalid LZW code")
        out += entry
        if free < max_code:
            table[free] = seq(prev) + entry[:1]
            free += 1
        prev = code
        if len(out) > _MAX_TOTAL_BYTES:
            raise ConversionFailed(
                f"Decompressed stream exceeds the "
                f"{_MAX_TOTAL_BYTES // (1024 * 1024 * 1024)} GiB limit"
            )
    return bytes(out)


def _parse_deb_control(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    key = ""
    for line in text.splitlines():
        if line[:1] in {" ", "\t"} and key:
            fields[key] += "\n" + line.strip()
        elif ":" in line:
            name, value = line.split(":", 1)
            key = name.strip()
            fields[key] = value.strip()
    return fields


def _open_tar_member(name: str, body: bytes) -> tarfile.TarFile:
    if name.endswith(".zst"):
        try:
            import zstandard

            body = zstandard.ZstdDecompressor().decompress(body)
        except Exception as exc:
            raise ConversionFailed(f"cannot decompress {name}: {exc}") from exc
        return tarfile.open(fileobj=io.BytesIO(body), mode="r:")
    return tarfile.open(fileobj=io.BytesIO(body), mode="r:*")


def _deb_info(path: Path) -> dict[str, object]:
    members = dict(_ar_members(path.read_bytes()))
    if "debian-binary" not in members:
        raise ConversionFailed("not a Debian package: missing debian-binary member")
    control_name = next(
        (name for name in members if name.startswith("control.tar")), None
    )
    data_name = next((name for name in members if name.startswith("data.tar")), None)
    if control_name is None or data_name is None:
        raise ConversionFailed("Debian package is missing control.tar or data.tar")
    control_text = ""
    control_files: list[str] = []
    with _open_tar_member(control_name, members[control_name]) as archive:
        for member in archive.getmembers():
            control_files.append(member.name)
            if member.isfile() and member.name.rsplit("/", 1)[-1] == "control":
                handle = archive.extractfile(member)
                if handle is not None:
                    control_text = handle.read().decode("utf-8", errors="replace")
    data_files: list[dict[str, object]] = []
    truncated = False
    with _open_tar_member(data_name, members[data_name]) as archive:
        for index, member in enumerate(archive.getmembers()):
            if index >= 10000:
                truncated = True
                break
            data_files.append(
                {
                    "name": member.name,
                    "size": member.size,
                    "type": "dir" if member.isdir() else "file",
                }
            )
    document: dict[str, object] = {
        "format": "deb",
        "package": _parse_deb_control(control_text),
        "control_members": sorted(control_files),
        "data_members": data_files,
        "data_truncated": truncated,
    }
    return document


def _write_deb_report(target: Path, document: dict[str, object], dst: str) -> None:
    if dst == "json":
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return
    package = document["package"]
    assert isinstance(package, dict)
    lines = ["Format: deb"]
    for key in (
        "Package", "Version", "Architecture", "Maintainer", "Section",
        "Priority", "Installed-Size", "Depends", "Description",
    ):
        if package.get(key):
            lines.append(f"{key}: {package[key]}")
    members = document["data_members"]
    assert isinstance(members, list)
    lines.append(f"Data files: {len(members)}")
    for member in members:
        assert isinstance(member, dict)
        lines.append(f"  {member['name']} ({member['size']} bytes)")
    if dst == "md":
        lines = ["# Debian package", ""] + [
            f"- **{line.split(': ', 1)[0]}:** {line.split(': ', 1)[1]}"
            if ": " in line
            else f"- {line.strip()}"
            for line in lines[1:]
        ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class DebConverter(Converter):
    name = "deb-info"
    sources = frozenset({"deb"})
    targets = frozenset({"json", "md", "txt"})
    cost = 5
    note = "Inspect a Debian package: control fields and member list"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_deb_report(target, _deb_info(source), ctx.target_ext(target))


def _manifest_fields(text: str) -> dict[str, str]:
    """Parse a JAR MANIFEST.MF with RFC-style continuation lines."""
    fields: dict[str, str] = {}
    current: str | None = None
    for raw in text.splitlines():
        if raw.startswith(" ") and current:
            fields[current] += raw[1:]
            continue
        if ":" not in raw:
            current = None
            continue
        key, value = raw.split(":", 1)
        current = key.strip()
        fields[current] = value.strip()
    return fields


def _package_info(path: Path, fmt: str) -> dict[str, object]:
    """Extract metadata from a ZIP-based application package."""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            lowered = {name.lower(): name for name in names}
            entries = [
                {
                    "name": info.filename,
                    "size": info.file_size,
                    "compressed_size": info.compress_size,
                }
                for info in infos[:10000]
            ]
            document: dict[str, object] = {
                "format": fmt,
                "entry_count": len(infos),
                "total_size": sum(info.file_size for info in infos),
                "entries": entries,
            }
            if fmt == "jar":
                manifest_name = lowered.get("meta-inf/manifest.mf")
                if manifest_name:
                    document["manifest"] = _manifest_fields(
                        archive.read(manifest_name)[:262144].decode(
                            "utf-8", errors="replace"
                        )
                    )
                document["classes"] = sum(
                    1 for name in names if name.endswith(".class")
                )
            elif fmt == "apk":
                markers = {
                    "androidmanifest.xml": "androidmanifest.xml",
                    "classes.dex": "classes.dex",
                    "resources.arsc": "resources.arsc",
                }
                document["components"] = {
                    label: marker in lowered for marker, label in markers.items()
                }
                document["dex_files"] = sum(
                    1 for name in names if name.endswith(".dex")
                )
            else:
                wheel_name = next(
                    (name for name in names if name.lower().endswith(".dist-info/wheel")),
                    None,
                )
                metadata_name = next(
                    (name for name in names if name.lower().endswith(".dist-info/metadata")),
                    None,
                )
                if wheel_name:
                    document["wheel"] = _manifest_fields(
                        archive.read(wheel_name)[:65536].decode(
                            "utf-8", errors="replace"
                        )
                    )
                if metadata_name:
                    metadata = _manifest_fields(
                        archive.read(metadata_name)[:262144].decode(
                            "utf-8", errors="replace"
                        )
                    )
                    document["metadata"] = {
                        key: value
                        for key, value in metadata.items()
                        if key in {"Name", "Version", "Summary", "Requires-Python", "License"}
                    }
                document["packages"] = sorted(
                    {
                        name.split("/")[0]
                        for name in names
                        if "/" in name and not name.lower().endswith(".dist-info/wheel")
                    }
                )[:500]
            return document
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ConversionFailed(f"cannot read {fmt} package: {exc}") from exc


def _write_package_report(target: Path, document: dict[str, object], fmt: str) -> None:
    dst = target.suffix.lower().lstrip(".")
    entries = document["entries"]
    assert isinstance(entries, list)
    if dst == "json":
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return
    lines = [
        f"Format: {fmt}",
        f"Entries: {document['entry_count']}",
        f"Uncompressed size: {document['total_size']} bytes",
    ]
    for key in ("manifest", "components", "wheel", "metadata", "packages", "classes", "dex_files"):
        if key not in document:
            continue
        value = document[key]
        if isinstance(value, dict):
            for name, item in value.items():
                lines.append(f"{name}: {item}")
        elif isinstance(value, list):
            lines.append(f"{key}: {', '.join(str(item) for item in value[:20])}")
        else:
            lines.append(f"{key}: {value}")
    lines.append("Members:")
    for entry in entries[:100]:
        assert isinstance(entry, dict)
        lines.append(f"  {entry['name']} ({entry['size']} bytes)")
    if dst == "md":
        lines = [f"# {fmt.upper()} package", ""] + [
            f"- **{line.strip()}**" if line.startswith("  ") else f"- {line}"
            for line in lines[1:]
        ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class ZipPackageConverter(Converter):
    name = "package-info"
    sources = frozenset({"jar", "apk", "whl"})
    targets = frozenset({"json", "md", "txt"})
    cost = 5
    note = "Inspect JAR, APK and Python Wheel packages: member list and package metadata"
    pairs = frozenset(
        (source, target)
        for source in ("jar", "apk", "whl")
        for target in ("json", "md", "txt")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        if fmt not in {"jar", "apk", "whl"}:
            raise ConversionFailed(f"unsupported package format: {fmt}")
        _write_package_report(target, _package_info(source, fmt), fmt)


def _iso_info(path: Path) -> dict[str, object]:
    """Read the ISO 9660 Primary Volume Descriptor at sector 16."""
    try:
        with open(path, "rb") as handle:
            handle.seek(32768)
            pvd = handle.read(2048)
    except OSError as exc:
        raise ConversionFailed(f"cannot read ISO image: {exc}") from exc
    if len(pvd) < 2048 or pvd[1:6] != b"CD001":
        raise ConversionFailed("not an ISO 9660 image (no primary volume descriptor)")
    def _text(offset: int, size: int) -> str:
        return pvd[offset : offset + size].decode("ascii", errors="replace").strip(" \x00")
    def _both(offset: int) -> int:
        return int.from_bytes(pvd[offset : offset + 4], "little") or int.from_bytes(
            pvd[offset + 4 : offset + 8], "big"
        )
    return {
        "format": "iso",
        "system_identifier": _text(8, 32),
        "volume_identifier": _text(40, 32),
        "volume_space_size": _both(80),
        "volume_set_size": int.from_bytes(pvd[120:122], "little"),
        "volume_sequence_number": int.from_bytes(pvd[124:126], "little"),
        "logical_block_size": int.from_bytes(pvd[128:130], "little"),
        "volume_set_identifier": _text(190, 128),
        "publisher": _text(318, 128),
        "data_preparer": _text(446, 128),
        "application": _text(574, 128),
        "creation_date": _text(813, 17),
        "modification_date": _text(830, 17),
    }


def _egg_info(path: Path) -> dict[str, object]:
    """Extract metadata from a Python Egg (ZIP with an EGG-INFO directory)."""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            lowered = {name.lower().replace("\\", "/"): name for name in names}
            entries = [
                {"name": info.filename, "size": info.file_size, "compressed_size": info.compress_size}
                for info in infos[:10000]
            ]
            document: dict[str, object] = {
                "format": "egg",
                "entry_count": len(entries),
                "total_size": sum(info.file_size for info in infos),
                "entries": entries,
            }
            pkg = next(
                (
                    name
                    for key, name in lowered.items()
                    if key.endswith("egg-info/pkg-info")
                ),
                None,
            )
            if pkg:
                document["metadata"] = _manifest_fields(
                    archive.read(pkg)[:262144].decode("utf-8", errors="replace")
                )
            for label, suffix in (
                ("requires", "requires.txt"),
                ("sources", "sources.txt"),
                ("top_level", "top_level.txt"),
            ):
                member = next(
                    (name for key, name in lowered.items() if key.endswith("egg-info/" + suffix)),
                    None,
                )
                if member:
                    document[label] = [
                        line.strip()
                        for line in archive.read(member)[:262144].decode("utf-8", errors="replace").splitlines()
                        if line.strip()
                    ][:1000]
            return document
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ConversionFailed(f"cannot read egg package: {exc}") from exc


_RPM_TAGS = {
    1000: "name", 1001: "version", 1002: "release", 1004: "summary",
    1005: "description", 1006: "buildtime", 1007: "buildhost", 1009: "size",
    1014: "license", 1015: "packager", 1016: "group", 1020: "url",
    1022: "payloadformat", 1028: "arch", 1029: "os", 1095: "payloadflags",
    1047: "requires", 1048: "provides", 1112: "requires_versions",
}


def _rpm_header(data: bytes, offset: int) -> tuple[dict[str, object], int]:
    """Parse one RPM header structure starting at *offset*."""
    if offset + 16 > len(data) or data[offset : offset + 3] != b"\x8e\xad\xe8":
        raise ConversionFailed("invalid RPM header magic")
    nindex = struct.unpack(">I", data[offset + 8 : offset + 12])[0]
    hsize = struct.unpack(">I", data[offset + 12 : offset + 16])[0]
    index_start = offset + 16
    store_start = index_start + nindex * 16
    if store_start + hsize > len(data) or nindex > 100000:
        raise ConversionFailed("invalid RPM header size")
    store = data[store_start : store_start + hsize]
    result: dict[str, object] = {}
    for i in range(nindex):
        entry = data[index_start + i * 16 : index_start + (i + 1) * 16]
        tag, kind, pos, count = struct.unpack(">IIII", entry)
        name = _RPM_TAGS.get(tag)
        if name is None:
            continue
        try:
            if kind == 6:  # STRING
                end = store.find(b"\x00", pos)
                value: object = store[pos : end if end >= 0 else len(store)].decode("utf-8", "replace")
            elif kind == 4:  # INT32
                value = list(struct.unpack(">" + "I" * min(count, 256), store[pos : pos + count * 4]))
            elif kind == 5:  # I64
                value = list(struct.unpack(">" + "Q" * min(count, 256), store[pos : pos + count * 8]))
            elif kind == 8:  # STRING_ARRAY
                values: list[str] = []
                cursor = pos
                for _ in range(min(count, 256)):
                    end = store.find(b"\x00", cursor)
                    if end < 0:
                        break
                    values.append(store[cursor:end].decode("utf-8", "replace"))
                    cursor = end + 1
                value = values
            elif kind == 9:  # BIN
                value = f"<{count} bytes>"
            else:
                continue
        except (struct.error, ValueError):
            continue
        result[name] = value
    return result, store_start + hsize


def _rpm_info(path: Path) -> dict[str, object]:
    """Extract metadata from an RPM package (lead + signature + main headers)."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ConversionFailed(f"cannot read RPM package: {exc}") from exc
    if len(data) < 96 or data[:4] != b"\xed\xab\xee\xdb":
        raise ConversionFailed("not an RPM package (bad lead magic)")
    offset = 96
    # Signature header is padded to 8-byte boundary after parsing.
    _, offset = _rpm_header(data, offset)
    offset = (offset + 7) & ~7
    main, _ = _rpm_header(data, offset)
    major = data[6]
    minor = data[7]
    return {
        "format": "rpm",
        "lead_version": f"{major}.{minor}",
        "metadata": main,
    }


def _write_rpm_report(target: Path, document: dict[str, object], dst: str) -> None:
    if dst == "json":
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return
    metadata = document["metadata"]
    assert isinstance(metadata, dict)
    lines = ["Format: RPM", f"Lead version: {document['lead_version']}"]
    for key, value in metadata.items():
        if isinstance(value, list):
            lines.append(f"{key}: {', '.join(str(item) for item in value[:20])}")
        else:
            lines.append(f"{key}: {value}")
    if dst == "md":
        lines = ["# RPM package", ""] + [f"- {line}" for line in lines[2:]]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class RpmConverter(Converter):
    name = "rpm-info"
    sources = frozenset({"rpm"})
    targets = frozenset({"json", "md", "txt"})
    cost = 5
    note = "Inspect RPM packages: header tags such as name, version, release and license"
    pairs = frozenset(("rpm", target) for target in ("json", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_rpm_report(target, _rpm_info(source), ctx.target_ext(target))


class IsoConverter(Converter):
    name = "iso-info"
    sources = frozenset({"iso"})
    targets = frozenset({"json", "md", "txt"})
    cost = 5
    note = "Inspect ISO 9660 images: primary volume descriptor metadata"
    pairs = frozenset(("iso", target) for target in ("json", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _iso_info(source)
        dst = ctx.target_ext(target)
        if dst == "json":
            target.write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            return
        lines = ["Format: ISO 9660"]
        for key, value in document.items():
            if key != "format":
                lines.append(f"{key}: {value}")
        if dst == "md":
            lines = ["# ISO 9660 image", ""] + [f"- {line}" for line in lines[1:]]
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class EggConverter(Converter):
    name = "egg-info"
    sources = frozenset({"egg"})
    targets = frozenset({"json", "md", "txt"})
    cost = 5
    note = "Inspect Python Eggs: member list, PKG-INFO metadata, requirements and sources"
    pairs = frozenset(("egg", target) for target in ("json", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_package_report(target, _egg_info(source), "egg")


class FileToZ(Converter):
    name = "compress-z"
    sources = frozenset(_SINGLE_FILES)
    targets = frozenset({"z"})
    cost = 20
    note = "Compress a single file with Unix LZW compress (.Z)"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.write_bytes(_lzw_compress(source.read_bytes()))


class ZToFile(Converter):
    name = "uncompress-z"
    sources = frozenset({"z"})
    targets = frozenset(_SINGLE_FILES)
    cost = 20
    note = "Decompress a Unix compress (.Z) file into its original content"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.write_bytes(_lzw_decompress(source.read_bytes()))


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
    DebConverter(),
    FileToZ(),
    ZToFile(),
    ZipPackageConverter(),
    IsoConverter(),
    EggConverter(),
    RpmConverter(),
):
    register(_converter)
