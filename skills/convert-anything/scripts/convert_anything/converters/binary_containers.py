"""Bytecode, archive, virtual-disk, 3D and HDR image container header readers.

All converters here are input-only structural header/directory readers.
"""

from __future__ import annotations

import re
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_REPORT_TARGETS = ("json", "csv", "tsv", "md", "txt")


def _fail(message: str) -> ConversionFailed:
    return ConversionFailed(message)


def _hex(value: int, width: int = 8) -> str:
    return f"0x{value:0{width}x}"


# -- CPython bytecode ----------------------------------------------------------

_PYC_VERSIONS = {
    3379: "3.3", 3394: "3.4", 3413: "3.5", 3425: "3.6", 3439: "3.7",
    3450: "3.8", 3485: "3.9", 3495: "3.11", 3531: "3.12", 3571: "3.13",
}


def _parse_pyc(data: bytes) -> dict[str, Any]:
    if len(data) < 16 or data[2:4] != b"\x0d\x0a":
        raise _fail("not a CPython 3.3+ bytecode file")
    magic = int.from_bytes(data[:4], "little")
    flags = int.from_bytes(data[4:8], "little")
    doc: dict[str, Any] = {
        "format": "python-bytecode",
        "magic": _hex(magic, 8),
        "python_version": _PYC_VERSIONS.get(magic & 0xFFFF, ""),
        "hash_based": bool(flags & 1),
        "checked_hash": bool(flags & 2),
    }
    if flags & 1:
        doc["source_hash"] = data[8:16].hex()
    else:
        mtime = int.from_bytes(data[8:12], "little")
        doc["source_mtime"] = (
            datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat() if mtime else ""
        )
        doc["source_size"] = int.from_bytes(data[12:16], "little")
    doc["note"] = "Header inspection only; the marshalled code object is not decoded."
    return doc


# -- RAR archives --------------------------------------------------------------

_RAR4_TYPES = {
    0x72: "marker", 0x73: "main", 0x74: "file", 0x75: "old-file",
    0x76: "old-name", 0x77: "comment", 0x78: "extra-info", 0x79: "subblock",
    0x7A: "volume-label", 0x7B: "end-of-archive", 0x7C: "volume-label",
}
_RAR5_TYPES = {
    1: "main", 2: "file", 3: "service", 4: "encrypt", 5: "end-of-archive",
    6: "file-end", 7: "next-volume",
}


def _parse_rar(data: bytes) -> dict[str, Any]:
    if data[:7] == b"Rar!\x1a\x07\x00":
        version = 4
        pos = 7
    elif data[:8] == b"Rar!\x1a\x07\x01\x00":
        version = 5
        pos = 8
    else:
        raise _fail("not a RAR archive")
    headers: list[dict[str, Any]] = []
    limit = min(len(data), 2 * 1024 * 1024)

    if version == 4:
        while pos + 7 <= limit and len(headers) < 512:
            htype = data[pos + 2]
            flags = int.from_bytes(data[pos + 3:pos + 5], "little")
            hsize = int.from_bytes(data[pos + 5:pos + 7], "little")
            if hsize < 7 or pos + hsize > limit:
                break
            extra = 0
            if flags & 0x8000 and pos + 9 <= limit:
                extra = int.from_bytes(data[pos + 7:pos + 9], "little")
            headers.append({"type": _RAR4_TYPES.get(htype, _hex(htype, 2)), "size": hsize})
            if htype == 0x7B:
                break
            pos += hsize + extra
    else:
        def vint(offset: int) -> tuple[int, int]:
            if offset + 1 > limit:
                raise _fail("truncated RAR5 header")
            first = data[offset]
            offset += 1
            width = 1 + ((first >> 6) & 3)
            if offset + width > limit:
                raise _fail("truncated RAR5 header")
            return int.from_bytes(data[offset:offset + width], "little"), offset + width

        while pos + 8 <= limit and len(headers) < 512:
            start = pos
            pos += 4  # CRC32
            try:
                hsize, pos = vint(pos)
                if hsize < 5 or start + hsize > limit:
                    break
                htype, pos = vint(pos)
                hflags, pos = vint(pos)
                if hflags & 1:
                    _, pos = vint(pos)  # extra area size
            except ConversionFailed:
                break
            headers.append({"type": _RAR5_TYPES.get(htype, str(htype)), "size": hsize})
            if htype == 5:
                break
            pos = start + hsize
    summary: dict[str, int] = {}
    for item in headers:
        summary[item["type"]] = summary.get(item["type"], 0) + 1
    return {
        "format": "rar",
        "version": version,
        "header_count": len(headers),
        "header_summary": summary,
        "headers": headers[:128],
        "note": "Archive header inspection only; compressed file data is not extracted.",
    }


# -- Snappy framed format ------------------------------------------------------

_SNAPPY_CHUNK_TYPES = {0xFF: "stream-identifier", 0x00: "compressed", 0x01: "uncompressed", 0x02: "padding"}


def _parse_sz(data: bytes) -> dict[str, Any]:
    if data[:10] != b"\xff\x06\x00\x00sNaPpY":
        raise _fail("not a Snappy framed stream")
    pos = 10
    chunks: list[dict[str, Any]] = []
    limit = min(len(data), 4 * 1024 * 1024)
    while pos + 4 <= limit and len(chunks) < 4096:
        ctype = data[pos]
        length = int.from_bytes(data[pos + 1:pos + 4], "little")
        pos += 4
        if pos + length > limit:
            break
        chunks.append({"type": _SNAPPY_CHUNK_TYPES.get(ctype, "skippable"), "length": length, "code": ctype})
        pos += length
    return {
        "format": "snappy-framed",
        "stream_identifier": "sNaPpY",
        "chunk_count": len(chunks),
        "compressed_chunks": sum(1 for c in chunks if c["code"] == 0),
        "uncompressed_chunks": sum(1 for c in chunks if c["code"] == 1),
        "skippable_chunks": sum(1 for c in chunks if c["code"] >= 0x80),
        "chunks": chunks[:128],
        "note": "Chunk layout only; Snappy payloads are not decompressed.",
    }


# -- VHD / VHDX virtual disks ---------------------------------------------------

_VHD_DISK_TYPES = {2: "fixed", 3: "dynamic", 4: "differencing"}


def _parse_vhd(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    with open(path, "rb") as handle:
        if size >= 512:
            handle.seek(-512, 2)
            footer = handle.read(512)
            if footer[:8] == b"conectix":
                dtype = int.from_bytes(footer[60:64], "big")
                created = 946_684_800 + int.from_bytes(footer[24:28], "big")
                return {
                    "format": "vhd",
                    "variant": "footer",
                    "signature": "conectix",
                    "disk_type": _VHD_DISK_TYPES.get(dtype, str(dtype)),
                    "data_offset": int.from_bytes(footer[16:24], "big"),
                    "original_size": int.from_bytes(footer[40:48], "big"),
                    "current_size": int.from_bytes(footer[48:56], "big"),
                    "creator_host_os": footer[36:40].decode("latin-1", "replace").strip(),
                    "created": datetime.fromtimestamp(created, tz=timezone.utc).isoformat(),
                    "unique_id": footer[68:84].hex(),
                    "note": "Footer inspection only; disk blocks are not decoded.",
                }
        if size >= 65536 + 512:
            handle.seek(65536)
            header = handle.read(4096)
            if header[:8] == b"vhdxfile":
                creator = header[8:520].decode("utf-16-le", "replace").strip("\x00 ")
                return {
                    "format": "vhd",
                    "variant": "vhdx",
                    "signature": "vhdxfile",
                    "creator": creator,
                    "file_format_version": int.from_bytes(header[524:528], "little"),
                    "header_size": int.from_bytes(header[532:536], "little"),
                    "log_version": int.from_bytes(header[528:530], "little"),
                    "note": "VHDX header inspection only; region table/blocks are not decoded.",
                }
    raise _fail("missing VHD 'conectix' footer or VHDX 'vhdxfile' header")


# -- QEMU QCOW2 ----------------------------------------------------------------

def _parse_qcow2(data: bytes) -> dict[str, Any]:
    if data[:4] != b"QFI\xfb" or len(data) < 72:
        raise _fail("not a QCOW2 image")
    version = int.from_bytes(data[4:8], "big")
    if version not in (2, 3):
        raise _fail(f"unsupported QCOW2 version {version}")
    backing_offset = int.from_bytes(data[8:16], "big")
    backing_len = int.from_bytes(data[16:20], "big")
    backing = ""
    if backing_offset and backing_len and 0 < backing_len <= 4096 and backing_offset + backing_len <= len(data):
        backing = data[backing_offset:backing_offset + backing_len].decode("utf-8", "replace").rstrip("\x00")
    doc: dict[str, Any] = {
        "format": "qcow2",
        "version": version,
        "virtual_size": int.from_bytes(data[24:32], "big"),
        "cluster_bits": int.from_bytes(data[20:24], "big"),
        "encryption": int.from_bytes(data[32:36], "big"),
        "l1_table_size": int.from_bytes(data[36:40], "big"),
        "l1_table_offset": int.from_bytes(data[40:48], "big"),
        "refcount_table_offset": int.from_bytes(data[48:56], "big"),
        "refcount_table_clusters": int.from_bytes(data[56:60], "big"),
        "snapshot_count": int.from_bytes(data[60:64], "big"),
        "backing_file": backing,
        "note": "Header inspection only; cluster/refcount tables are not decoded.",
    }
    if version == 3 and len(data) >= 104:
        doc["header_length"] = int.from_bytes(data[100:104], "big")
    return doc


# -- Blender --------------------------------------------------------------------

_BLEND_CODES = {"ENDB": "end-of-file", "DNA1": "SDNA names", "SDNA": "SDNA", "DATA": "generic data"}


def _parse_blend(data: bytes) -> dict[str, Any]:
    if not data.startswith(b"BLENDER") or len(data) < 12:
        raise _fail("not a Blender .blend file")
    if data[7:8] not in (b"-", b"_") or data[8:9] not in (b"v", b"V"):
        raise _fail("invalid Blender header pointer size or endianness")
    ptr_size = 8 if data[7:8] == b"_" else 4
    order = "little" if data[8:9] == b"v" else "big"
    version = data[9:12].decode("ascii", "replace")
    block_header = 24 if ptr_size == 8 else 20
    pos = 12
    blocks: list[dict[str, Any]] = []
    summary: dict[str, int] = {}
    while pos + block_header <= len(data) and len(blocks) < 4096:
        code = data[pos:pos + 4].decode("latin-1", "replace")
        size = int.from_bytes(data[pos + 4:pos + 8], order)
        payload_start = pos + block_header
        if payload_start + size > len(data):
            break
        label = _BLEND_CODES.get(code, code)
        blocks.append({"code": label, "size": size})
        summary[label] = summary.get(label, 0) + 1
        pos = payload_start + size
        if code == "ENDB":
            break
    return {
        "format": "blender",
        "version": version,
        "pointer_size": ptr_size,
        "endianness": order,
        "block_count": len(blocks),
        "block_summary": summary,
        "has_sdna": any(item["code"] in ("SDNA", "SDNA names") for item in blocks),
        "note": "File-block layout only; scene data is not decoded.",
    }


# -- OpenEXR -------------------------------------------------------------------

def _parse_exr(data: bytes) -> dict[str, Any]:
    if data[:4] != b"\x76\x2f\x31\x01":
        raise _fail("not an OpenEXR image")
    version = int.from_bytes(data[4:8], "little")
    pos = 8
    attributes: list[dict[str, Any]] = []
    decoded: dict[str, Any] = {}
    limit = min(len(data), 65_536)
    while pos + 1 <= limit:
        end = data.find(b"\x00", pos, min(limit, pos + 256))
        if end == -1:
            break
        name = data[pos:end].decode("ascii", "replace")
        pos = end + 1
        if not name:
            break
        end = data.find(b"\x00", pos, min(limit, pos + 256))
        if end == -1:
            break
        atype = data[pos:end].decode("ascii", "replace")
        pos = end + 1
        if pos + 4 > limit:
            break
        size = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        if pos + size > limit:
            break
        value = data[pos:pos + size]
        attributes.append({"name": name, "type": atype, "size": size})
        if atype == "compression" and size == 1:
            decoded["compression"] = value[0]
        elif atype in ("string", "stringvector") and size <= 4096:
            decoded[name] = value.rstrip(b"\x00").decode("utf-8", "replace")
        elif name in ("displayWindow", "dataWindow") and atype == "box2i" and size == 16:
            decoded[name] = list(struct.unpack("<4i", value))
        elif name == "pixelAspectRatio" and atype == "float" and size == 4:
            decoded[name] = struct.unpack("<f", value)[0]
        pos += size
    return {
        "format": "openexr",
        "version": version & 0xFF,
        "tiled": bool((version >> 11) & 1),
        "long_names": bool((version >> 12) & 1),
        "multipart": bool((version >> 13) & 1),
        "attribute_count": len(attributes),
        "attributes": attributes[:128],
        "decoded": decoded,
        "note": "Header attributes only; pixel data is not decoded.",
    }


# -- Converter classes --------------------------------------------------------------

class _ContainerConverter(Converter):
    cost = 3
    requires: tuple[str, ...] = ()

    def __init__(self, fmt: str, label: str, note: str) -> None:
        self.name = f"{fmt}-meta"
        self.sources = frozenset({fmt})
        self.targets = frozenset(_REPORT_TARGETS)
        self.pairs = frozenset((fmt, target) for target in _REPORT_TARGETS)
        self.note = note
        self._fmt = fmt
        self._label = label

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = self._parse(source)
        document.setdefault("format", self._fmt)
        _report.write_report(target, document, ctx.target_ext(target), title=self._label)

    def _parse(self, source: Path) -> dict[str, Any]:
        raise NotImplementedError


class PycConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "pyc", "Python bytecode",
            "Inspect CPython .pyc headers: magic, Python version, hash/timestamp "
            "flags and source size as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_pyc(source.read_bytes())


class RarConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "rar", "RAR archive",
            "Inspect RAR4/RAR5 archive headers and block types as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_rar(source.read_bytes())


class SzConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "sz", "Snappy framed stream",
            "Inspect Snappy framed stream identifiers and chunk layout as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_sz(source.read_bytes())


class VhdConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "vhd", "Virtual hard disk",
            "Inspect VHD conectix footers and VHDX vhdxfile headers: disk type, "
            "size, GUID and timestamps (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_vhd(source)


class Qcow2Converter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "qcow2", "QEMU QCOW2 image",
            "Inspect QCOW2 headers: version, virtual size, cluster bits, "
            "snapshots and backing file as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_qcow2(source.read_bytes())


class BlendConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "blend", "Blender document",
            "Inspect Blender .blend headers and file-block layout as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_blend(source.read_bytes())


class ExrConverter(_ContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "exr", "OpenEXR image",
            "Inspect OpenEXR headers: version flags, compression, data/display "
            "windows and attributes as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_exr(source.read_bytes())


register(PycConverter())
register(RarConverter())
register(SzConverter())
register(VhdConverter())
register(Qcow2Converter())
register(BlendConverter())
register(ExrConverter())
