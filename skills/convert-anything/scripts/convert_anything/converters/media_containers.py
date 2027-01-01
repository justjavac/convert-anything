"""Media, texture and document container metadata readers (input only).

Supports Standard MIDI Files, Radiance HDR, Khronos Texture 2 (KTX2),
Aseprite sprites, LZ4 frames, Microsoft CHM help files, DjVu documents
and Android DEX bytecode headers.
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


def _u16(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 2 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 2], "little" if little else "big")


def _u32(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 4 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 4], "little" if little else "big")


def _u64(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 8 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 8], "little" if little else "big")


def _hex(value: int, width: int = 8) -> str:
    return f"0x{value:0{width}x}"


# -- Standard MIDI File --------------------------------------------------------

def _midi_vlq(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if pos >= len(data):
            raise _fail("truncated MIDI variable-length quantity")
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos
    raise _fail("oversized MIDI variable-length quantity")


def _parse_midi(data: bytes) -> dict[str, Any]:
    if data[:4] != b"MThd" or _u32(data, 4, little=False) < 6:
        raise _fail("missing Standard MIDI File header")
    header_len = _u32(data, 4, little=False)
    fmt = _u16(data, 8, little=False)
    track_count = _u16(data, 10, little=False)
    division = _u16(data, 12, little=False)
    doc: dict[str, Any] = {
        "format": "midi",
        "file_format": fmt,
        "header_length": header_len,
        "track_count": track_count,
        "smpte_timecode": bool(division & 0x8000),
    }
    if not (division & 0x8000):
        doc["ticks_per_quarter_note"] = division
    tracks: list[dict[str, Any]] = []
    note_on = 0
    note_off = 0
    tempo: list[float] = []
    pos = 8 + header_len
    for index in range(min(track_count, 512)):
        if data[pos:pos + 4] != b"MTrk":
            break
        length = _u32(data, pos + 4, little=False)
        start = pos + 8
        end = min(len(data), start + length)
        pointer = start
        ticks = 0
        delta = 0
        running_status = 0
        track_name = ""
        events = 0
        while pointer < end:
            try:
                step, pointer = _midi_vlq(data, pointer)
            except ConversionFailed:
                break
            ticks += step
            if pointer >= end:
                break
            status = data[pointer]
            if status < 0x80:
                status = running_status
            else:
                pointer += 1
                if status < 0xF0:
                    running_status = status
            events += 1
            if status == 0xFF:
                if pointer >= end:
                    break
                meta_type = data[pointer]
                pointer += 1
                try:
                    size, pointer = _midi_vlq(data, pointer)
                except ConversionFailed:
                    break
                payload = data[pointer:pointer + size]
                pointer += size
                if meta_type == 0x03 and not track_name:
                    track_name = payload.decode("utf-8", "replace")
                elif meta_type == 0x51 and len(payload) == 3:
                    micros = int.from_bytes(payload, "big")
                    if micros:
                        tempo.append(round(60_000_000 / micros, 2))
                elif meta_type == 0x2F:
                    break
            elif status in (0xF0, 0xF7):
                try:
                    size, pointer = _midi_vlq(data, pointer)
                except ConversionFailed:
                    break
                pointer += size
            elif 0x80 <= status <= 0xEF:
                kind = status & 0xF0
                data_bytes = 1 if kind in (0xC0, 0xD0) else 2
                if kind == 0x90 and pointer + 1 < end and data[pointer + 1]:
                    note_on += 1
                elif kind == 0x80:
                    note_off += 1
                pointer += data_bytes
            else:
                break
        tracks.append({
            "name": track_name,
            "length": length,
            "tick_length": ticks,
            "events": events,
        })
        pos = start + length
    doc.update({
        "track_names": [track["name"] for track in tracks if track["name"]],
        "note_on_events": note_on,
        "note_off_events": note_off,
        "tempo_bpm": tempo[:32],
        "tracks": tracks,
    })
    return doc


# -- Radiance RGBE HDR ----------------------------------------------------------

def _parse_hdr(data: bytes) -> dict[str, Any]:
    signature = data.split(b"\n", 1)[0].strip().decode("ascii", "replace")
    if signature not in ("#?RADIANCE", "#?RGBE"):
        raise _fail("not a Radiance HDR image")
    lines: list[str] = []
    resolution = ""
    pos = 0
    for raw in data[:8192].split(b"\n"):
        line = raw.decode("latin-1", "replace").strip()
        pos += len(raw) + 1
        if not line:
            break
        lines.append(line)
    for raw in data[pos:pos + 256].split(b"\n"):
        line = raw.decode("latin-1", "replace").strip()
        if re.match(r"^[+-]Y\s+\d+\s+[+-]X\s+\d+$", line):
            resolution = line
            break
    width = height = 0
    match = re.search(r"([+-])Y\s+(\d+)\s+([+-])X\s+(\d+)", resolution)
    if match:
        height = int(match.group(2))
        width = int(match.group(4))
    doc: dict[str, Any] = {
        "format": "radiance-hdr",
        "signature": signature,
        "header_lines": lines[:64],
        "resolution": resolution,
        "width": width,
        "height": height,
        "note": "Header inspection only; RGBE scanlines are not decoded.",
    }
    for line in lines:
        if "=" in line:
            key, _, value = line.partition("=")
            doc[key.strip().lower()] = value.strip()
    return doc


# -- Khronos Texture 2 (KTX2) ---------------------------------------------------

def _parse_ktx2(data: bytes) -> dict[str, Any]:
    if data[:12] != b"\xabKTX 20\xbb\r\n\x1a\n":
        raise _fail("not a KTX2 texture")
    if len(data) < 80:
        raise _fail("truncated KTX2 header")
    vk_format = _u32(data, 12)
    type_size = _u32(data, 16)
    width = _u32(data, 20)
    height = _u32(data, 24)
    depth = _u32(data, 28)
    layers = _u32(data, 32)
    faces = _u32(data, 36)
    levels = _u32(data, 40)
    supercompression = _u32(data, 44)
    dfd_offset, dfd_length = _u32(data, 48), _u32(data, 52)
    kvd_offset, kvd_length = _u32(data, 56), _u32(data, 60)
    sgd_offset, sgd_length = _u64(data, 64), _u64(data, 72)
    level_index: list[dict[str, Any]] = []
    for index in range(min(levels, 64)):
        offset = 80 + index * 24
        if offset + 24 > len(data):
            break
        level_index.append({
            "level": index,
            "byte_offset": _u64(data, offset),
            "byte_length": _u64(data, offset + 8),
            "uncompressed_byte_length": _u64(data, offset + 16),
        })
    key_values: dict[str, str] = {}
    if kvd_length and kvd_offset + kvd_length <= len(data):
        entries = [
            item.decode("utf-8", "replace")
            for item in data[kvd_offset:kvd_offset + kvd_length].split(b"\x00")
        ]
        for i in range(0, len(entries) - 1, 2):
            if entries[i]:
                key_values[entries[i]] = entries[i + 1]
    return {
        "format": "ktx2",
        "vk_format": vk_format,
        "type_size": type_size,
        "width": width,
        "height": height,
        "depth": depth,
        "layer_count": layers,
        "face_count": faces,
        "level_count": levels,
        "supercompression_scheme": supercompression,
        "data_format_descriptor": {"offset": dfd_offset, "length": dfd_length},
        "key_value_data": key_values,
        "global_data": {"offset": sgd_offset, "length": sgd_length},
        "levels": level_index,
    }


# -- Aseprite sprite ------------------------------------------------------------

def _parse_ase(data: bytes) -> dict[str, Any]:
    if data[:4] != b"ASEF" or len(data) < 138:
        raise _fail("not an Aseprite sprite file")
    if _u16(data, 8) != 0xA5E0:
        raise _fail("invalid Aseprite header magic")
    doc: dict[str, Any] = {
        "format": "aseprite",
        "declared_file_size": _u32(data, 4),
        "frame_count": _u16(data, 10),
        "width": _u16(data, 12),
        "height": _u16(data, 14),
        "color_depth": _u16(data, 16),
        "flags": _hex(_u32(data, 18)),
        "speed_ms": _u16(data, 22),
        "transparent_index": data[34],
        "number_of_colors": _u16(data, 38),
        "pixel_width": data[40],
        "pixel_height": data[41],
        "grid_size": [_u16(data, 46), _u16(data, 48)],
    }
    frames: list[dict[str, Any]] = []
    pos = 138
    while pos + 16 <= len(data) and len(frames) < 4096:
        frame_bytes = _u32(data, pos)
        if frame_bytes < 16 or pos + frame_bytes > len(data):
            break
        chunks = _u16(data, pos + 12)
        frames.append({
            "bytes": frame_bytes,
            "magic": _hex(_u16(data, pos + 8), 4),
            "chunk_count": chunks,
            "duration_ms": _u16(data, pos + 14),
        })
        pos += frame_bytes
    doc["frames"] = frames[:128]
    return doc


# -- LZ4 frame ------------------------------------------------------------------

def _parse_lz4(data: bytes) -> dict[str, Any]:
    if data[:4] != b"\x04\x22\x4d\x18" or len(data) < 7:
        raise _fail("not an LZ4 frame")
    flg, bd = data[4], data[5]
    if flg >> 6 != 1:
        raise _fail("unsupported LZ4 frame version")
    pos = 6
    content_size = None
    dictionary_id = None
    if flg & 0x08:
        content_size = _u64(data, pos)
        pos += 8
    if flg & 0x01:
        dictionary_id = _u32(data, pos)
        pos += 4
    pos += 1  # header checksum
    block_max_size = 1 << (8 + 2 * (bd >> 4)) if (bd >> 4) in (4, 5, 6, 7) else 0
    blocks: list[dict[str, Any]] = []
    compressed_bytes = 0
    uncompressed_bytes = 0
    while pos + 4 <= len(data):
        header = _u32(data, pos)
        pos += 4
        size = header & 0x7FFFFFFF
        is_uncompressed = bool(header & 0x80000000)
        if size == 0:
            break
        if pos + size > len(data):
            break
        blocks.append({"size": size, "compressed": not is_uncompressed})
        if is_uncompressed:
            uncompressed_bytes += size
        else:
            compressed_bytes += size
        pos += size + (4 if flg & 0x10 else 0)
    return {
        "format": "lz4",
        "version": 1,
        "block_independence": bool(flg & 0x20),
        "block_checksum": bool(flg & 0x10),
        "content_size_present": bool(flg & 0x08),
        "content_checksum": bool(flg & 0x04),
        "dictionary_id": dictionary_id,
        "content_size": content_size,
        "block_max_size": block_max_size,
        "block_count": len(blocks),
        "compressed_block_bytes": compressed_bytes,
        "uncompressed_block_bytes": uncompressed_bytes,
        "blocks": blocks[:256],
        "note": "Frame metadata only; compressed blocks are not decompressed.",
    }


# -- Microsoft CHM (Compiled HTML Help) ----------------------------------------

def _parse_chm(data: bytes) -> dict[str, Any]:
    if data[:4] != b"ITSF":
        raise _fail("not a CHM archive")
    version = _u32(data, 4)
    header_len = _u32(data, 8)
    timestamp = _u32(data, 16)
    lang_id = _u32(data, 20)
    doc: dict[str, Any] = {
        "format": "chm",
        "signature": "ITSF",
        "version": version,
        "header_length": header_len,
        "language_id": lang_id,
        "last_modified": (
            datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
            if 946_684_800 <= timestamp <= 4_102_444_800 else ""
        ),
        "note": "ITSF header inspection only; LZX help content is not decoded.",
    }
    chunks = sorted(set(re.findall(rb"\b(?:ITSP|ITSM|ITOL|ITSS|ITBin|ITSF)\b", data[:65536])))
    doc["chunk_tags"] = [tag.decode("ascii") for tag in chunks]
    return doc


# -- DjVu -----------------------------------------------------------------------

def _parse_djvu(data: bytes) -> dict[str, Any]:
    if data[:8] != b"AT&TFORM":
        raise _fail("not a DjVu document")
    declared = _u32(data, 8, little=False)
    form_type = data[12:16].decode("ascii", "replace")
    if form_type not in ("DJVU", "DJVM"):
        raise _fail("unsupported DjVu FORM type")
    chunks: list[dict[str, Any]] = []
    pos = 16
    while pos + 8 <= len(data) and len(chunks) < 512:
        chunk_id = data[pos:pos + 4].decode("latin-1", "replace")
        chunk_len = _u32(data, pos + 4, little=False)
        payload_start = pos + 8
        if payload_start + chunk_len > len(data):
            break
        entry = {"id": chunk_id, "length": chunk_len}
        if chunk_id == "DIRM" and chunk_len >= 5:
            entry["directory_version"] = data[payload_start]
            entry["page_count"] = _u32(data, payload_start + 1, little=False)
        chunks.append(entry)
        pos = payload_start + chunk_len + (chunk_len & 1)
    return {
        "format": "djvu",
        "form_type": form_type,
        "declared_length": declared,
        "chunk_count": len(chunks),
        "chunks": chunks[:256],
        "page_count": next((c["page_count"] for c in chunks if "page_count" in c), 1 if form_type == "DJVU" else 0),
        "note": "Directory/chunk inspection only; JPEG2000/JBIG2 image data is not decoded.",
    }


# -- Android DEX ----------------------------------------------------------------

def _parse_dex(data: bytes) -> dict[str, Any]:
    if not re.match(rb"^dex\n0[0-9]{2}\x00", data):
        raise _fail("not a Dalvik DEX file")
    if len(data) < 112:
        raise _fail("truncated DEX header")
    endian = _u32(data, 40)
    little = endian == 0x12345678 or endian == 0
    if endian == 0x12345678:
        endianness = "little"
    elif endian == 0x78563412:
        endianness = "big"
        little = False
    else:
        endianness = _hex(endian)
    return {
        "format": "dex",
        "version": data[4:8].split(b"\x00", 1)[0].decode("ascii"),
        "checksum": _hex(_u32(data, 8, little)),
        "signature": data[12:32].hex(),
        "file_size": _u32(data, 32, little),
        "header_size": _u32(data, 36, little),
        "endian_tag": _hex(endian),
        "endianness": endianness,
        "map_offset": _u32(data, 52, little),
        "string_ids": _u32(data, 56, little),
        "type_ids": _u32(data, 64, little),
        "proto_ids": _u32(data, 72, little),
        "field_ids": _u32(data, 80, little),
        "method_ids": _u32(data, 88, little),
        "class_defs": _u32(data, 96, little),
        "data_size": _u32(data, 104, little),
        "data_offset": _u32(data, 108, little),
    }


# -- Converter classes --------------------------------------------------------------

class _MediaContainerConverter(Converter):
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
        document = self._parse(source.read_bytes())
        document.setdefault("format", self._fmt)
        _report.write_report(target, document, ctx.target_ext(target), title=self._label)

    def _parse(self, data: bytes) -> dict[str, Any]:
        raise NotImplementedError


class MidiConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "mid", "Standard MIDI File",
            "Parse Standard MIDI File headers, tracks, note events and tempo "
            "as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_midi(data)


class HdrConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "hdr", "Radiance HDR image",
            "Inspect Radiance RGBE headers: format, exposure, gamma and "
            "resolution as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_hdr(data)


class Ktx2Converter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "ktx2", "Khronos Texture 2",
            "Inspect KTX2 headers: Vulkan format, dimensions, levels, "
            "supercompression and key/value metadata (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_ktx2(data)


class AseConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "ase", "Aseprite sprite",
            "Inspect Aseprite sprite headers, frame timing and chunk counts "
            "as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_ase(data)


class Lz4Converter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "lz4", "LZ4 frame",
            "Inspect LZ4 frame headers, checksums and block layout as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_lz4(data)


class ChmConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "chm", "Compiled HTML Help",
            "Inspect Microsoft CHM ITSF headers, language and directory "
            "chunk tags as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_chm(data)


class DjvuConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "djvu", "DjVu document",
            "Inspect DjVu FORM headers, directory page count and chunk "
            "layout as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_djvu(data)


class DexConverter(_MediaContainerConverter):
    def __init__(self) -> None:
        super().__init__(
            "dex", "Android DEX bytecode",
            "Inspect Dalvik DEX headers: version, checksum, endianness and "
            "string/type/method/class counts (input only)",
        )

    def _parse(self, data: bytes) -> dict[str, Any]:
        return _parse_dex(data)


register(MidiConverter())
register(HdrConverter())
register(Ktx2Converter())
register(AseConverter())
register(Lz4Converter())
register(ChmConverter())
register(DjvuConverter())
register(DexConverter())
