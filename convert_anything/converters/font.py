"""TrueType, OpenType, WOFF, TrueType collection and BDF font tables and metadata.

SFNT fonts (TrueType ``0x00010000`` and OpenType ``OTTO``) and WOFF 1.0 wrap
the same table directory. The converter repackages TTF/OTF tables into WOFF and
unpacks WOFF back into SFNT, extracts a font from a TrueType collection (TTC),
and reads the ``name``, ``head``, ``maxp`` and ``OS/2`` tables to expose
family, style and metrics as text, Markdown or JSON. BDF bitmap fonts are
parsed into glyph metadata and bitmap rows.
Standard library only (zlib for WOFF compression).
"""

from __future__ import annotations

import json
import re
import struct
import zlib
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_TRUETYPE_FLAVORS = frozenset({0x00010000, 0x74727565})
_OPENTYPE_FLAVOR = 0x4F54544F


def _checksum(data: bytes) -> int:
    padded = data + b"\x00" * (-len(data) % 4)
    total = 0
    for offset in range(0, len(padded), 4):
        total = (total + int.from_bytes(padded[offset:offset + 4], "big")) & 0xFFFFFFFF
    return total


def _pad4(data: bytes) -> bytes:
    return data + b"\x00" * (-len(data) % 4)


def _read_sfnt(data: bytes) -> tuple[int, list[tuple[bytes, bytes]]]:
    if len(data) < 12:
        raise ConversionFailed("SFNT font file is truncated")
    flavor = int.from_bytes(data[0:4], "big")
    if flavor not in _TRUETYPE_FLAVORS and flavor != _OPENTYPE_FLAVOR:
        raise ConversionFailed(f"unsupported SFNT flavor: 0x{flavor:08X}")
    num_tables = int.from_bytes(data[4:6], "big")
    if num_tables == 0 or 12 + num_tables * 16 > len(data):
        raise ConversionFailed("SFNT table directory is invalid")
    tables: list[tuple[bytes, bytes]] = []
    for index in range(num_tables):
        base = 12 + index * 16
        tag = data[base:base + 4]
        offset = int.from_bytes(data[base + 8:base + 12], "big")
        length = int.from_bytes(data[base + 12:base + 16], "big")
        if offset + length > len(data):
            raise ConversionFailed(f"font table {tag!r} exceeds file size")
        tables.append((tag, data[offset:offset + length]))
    return flavor, tables


def _read_woff(data: bytes) -> tuple[int, list[tuple[bytes, bytes]]]:
    if len(data) < 44 or data[:4] != b"wOFF":
        raise ConversionFailed("file is not a WOFF 1.0 font")
    flavor = int.from_bytes(data[4:8], "big")
    num_tables = int.from_bytes(data[12:14], "big")
    if num_tables == 0 or 44 + num_tables * 20 > len(data):
        raise ConversionFailed("WOFF table directory is invalid")
    tables: list[tuple[bytes, bytes]] = []
    for index in range(num_tables):
        base = 44 + index * 20
        tag = data[base:base + 4]
        offset = int.from_bytes(data[base + 4:base + 8], "big")
        comp_length = int.from_bytes(data[base + 8:base + 12], "big")
        orig_length = int.from_bytes(data[base + 12:base + 16], "big")
        if offset + comp_length > len(data):
            raise ConversionFailed(f"WOFF table {tag!r} exceeds file size")
        raw = data[offset:offset + comp_length]
        if comp_length < orig_length:
            try:
                raw = zlib.decompress(raw)
            except zlib.error as exc:
                raise ConversionFailed(f"invalid compressed WOFF table {tag!r}") from exc
        if len(raw) != orig_length:
            raise ConversionFailed(f"WOFF table {tag!r} has an unexpected length")
        tables.append((tag, raw))
    return flavor, tables


def _build_sfnt(flavor: int, tables: list[tuple[bytes, bytes]]) -> bytes:
    ordered = sorted(tables, key=lambda item: item[0])
    count = len(ordered)
    entry_selector = max(0, count.bit_length() - 1)
    search_range = (1 << entry_selector) * 16
    range_shift = count * 16 - search_range
    offset = 12 + 16 * count
    records: list[tuple[bytes, int, int, int]] = []
    blobs: list[bytes] = []
    head_offset = -1
    for tag, raw in ordered:
        payload = raw
        if tag == b"head" and len(raw) >= 12:
            payload = raw[:8] + b"\x00\x00\x00\x00" + raw[12:]
            head_offset = offset
        records.append((tag, _checksum(payload), offset, len(raw)))
        padded = _pad4(payload)
        blobs.append(padded)
        offset += len(padded)
    header = struct.pack(">IHHHH", flavor, count, search_range, entry_selector, range_shift)
    directory = b"".join(
        tag + struct.pack(">III", checksum, table_offset, length)
        for tag, checksum, table_offset, length in records
    )
    font = bytearray(header + directory + b"".join(blobs))
    if head_offset >= 0:
        adjustment = (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF
        font[head_offset + 8:head_offset + 12] = struct.pack(">I", adjustment)
    return bytes(font)


def _build_woff(flavor: int, tables: list[tuple[bytes, bytes]]) -> bytes:
    ordered = sorted(tables, key=lambda item: item[0])
    count = len(ordered)
    offset = 44 + 20 * count
    records: list[tuple[bytes, int, int, int, int]] = []
    payloads: list[bytes] = []
    total_sfnt_size = 12 + 16 * count
    for tag, raw in ordered:
        check_bytes = raw
        if tag == b"head" and len(raw) >= 12:
            check_bytes = raw[:8] + b"\x00\x00\x00\x00" + raw[12:]
        orig_checksum = _checksum(check_bytes)
        compressed = zlib.compress(raw, 9)
        stored = compressed if len(compressed) < len(raw) else raw
        records.append((tag, offset, len(stored), len(raw), orig_checksum))
        padded = _pad4(stored)
        payloads.append(padded)
        offset += len(padded)
        total_sfnt_size += len(_pad4(raw))
    header = struct.pack(
        ">4sIIHHIHHIIIII",
        b"wOFF", flavor, offset, count, 0, total_sfnt_size, 1, 0,
        0, 0, 0, 0, 0,
    )
    directory = b"".join(
        tag + struct.pack(">IIII", table_offset, comp_length, orig_length, orig_checksum)
        for tag, table_offset, comp_length, orig_length, orig_checksum in records
    )
    return header + directory + b"".join(payloads)


def _parse_name_table(raw: bytes) -> dict[int, str]:
    if len(raw) < 6:
        return {}
    count = int.from_bytes(raw[2:4], "big")
    string_offset = int.from_bytes(raw[4:6], "big")
    chosen: dict[int, tuple[int, str]] = {}
    for index in range(count):
        base = 6 + index * 12
        if base + 12 > len(raw):
            break
        platform = int.from_bytes(raw[base:base + 2], "big")
        language = int.from_bytes(raw[base + 4:base + 6], "big")
        name_id = int.from_bytes(raw[base + 6:base + 8], "big")
        length = int.from_bytes(raw[base + 8:base + 10], "big")
        offset = int.from_bytes(raw[base + 10:base + 12], "big")
        start = string_offset + offset
        if start + length > len(raw):
            continue
        chunk = raw[start:start + length]
        if platform in (0, 3):
            try:
                value = chunk.decode("utf-16-be")
            except UnicodeDecodeError:
                continue
        else:
            value = chunk.decode("mac_roman", "replace")
        value = value.strip("\x00")
        if not value:
            continue
        if platform == 3 and language == 0x409:
            priority = 3
        elif platform == 0:
            priority = 2
        elif platform == 1 and language == 0:
            priority = 1
        else:
            priority = 0
        current = chosen.get(name_id)
        if current is None or priority > current[0]:
            chosen[name_id] = (priority, value)
    return {name_id: value for name_id, (_priority, value) in chosen.items()}


def _font_metadata(fmt: str, flavor: int, tables: list[tuple[bytes, bytes]]) -> dict[str, object]:
    table_map = {tag: raw for tag, raw in tables}
    names = _parse_name_table(table_map.get(b"name", b""))
    head = table_map.get(b"head", b"")
    maxp = table_map.get(b"maxp", b"")
    os2 = table_map.get(b"OS/2", b"")
    units_per_em = int.from_bytes(head[18:20], "big") if len(head) >= 20 else None
    num_glyphs = int.from_bytes(maxp[4:6], "big") if len(maxp) >= 6 else None
    weight_class = int.from_bytes(os2[4:6], "big") if len(os2) >= 6 else None
    width_class = int.from_bytes(os2[6:8], "big") if len(os2) >= 8 else None
    family = names.get(16) or names.get(1, "")
    subfamily = names.get(17) or names.get(2, "")
    return {
        "type": "font",
        "format": fmt,
        "outline": "opentype-cff" if flavor == _OPENTYPE_FLAVOR else "truetype",
        "family": family,
        "subfamily": subfamily,
        "full_name": names.get(4, ""),
        "version": names.get(5, ""),
        "postscript_name": names.get(6, ""),
        "copyright": names.get(0, ""),
        "license": names.get(13, ""),
        "units_per_em": units_per_em,
        "num_glyphs": num_glyphs,
        "weight_class": weight_class,
        "width_class": width_class,
        "tables": sorted(tag.decode("latin-1") for tag in table_map),
    }


def _read_ttc(data: bytes) -> list[tuple[int, list[tuple[bytes, bytes]]]]:
    if len(data) < 12 or data[:4] != b"ttcf":
        raise ConversionFailed("file is not a TrueType collection")
    count = int.from_bytes(data[8:12], "big")
    if count == 0 or 12 + 4 * count > len(data):
        raise ConversionFailed("TTC font directory is invalid")
    fonts: list[tuple[int, list[tuple[bytes, bytes]]]] = []
    for index in range(count):
        base = int.from_bytes(data[12 + 4 * index:16 + 4 * index], "big")
        if base + 12 > len(data):
            raise ConversionFailed("TTC font offset is out of range")
        flavor = int.from_bytes(data[base:base + 4], "big")
        if flavor not in _TRUETYPE_FLAVORS and flavor != _OPENTYPE_FLAVOR:
            raise ConversionFailed(f"unsupported TTC font flavor: 0x{flavor:08X}")
        num_tables = int.from_bytes(data[base + 4:base + 6], "big")
        if num_tables == 0 or base + 12 + num_tables * 16 > len(data):
            raise ConversionFailed("TTC table directory is invalid")
        tables: list[tuple[bytes, bytes]] = []
        for table_index in range(num_tables):
            record = base + 12 + table_index * 16
            tag = data[record:record + 4]
            offset = int.from_bytes(data[record + 8:record + 12], "big")
            length = int.from_bytes(data[record + 12:record + 16], "big")
            if offset + length > len(data):
                raise ConversionFailed(f"TTC table {tag!r} exceeds file size")
            tables.append((tag, data[offset:offset + length]))
        fonts.append((flavor, tables))
    return fonts


def _parse_bdf(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if not lines or not lines[0].strip().upper().startswith("STARTFONT"):
        raise ConversionFailed("not a BDF font file")
    document: dict[str, object] = {
        "type": "bdf", "version": "", "font": "", "size": [],
        "bounding_box": [], "chars": [],
    }
    chars: list[dict[str, object]] = document["chars"]  # type: ignore[assignment]
    current: dict[str, object] | None = None
    in_bitmap = False
    bitmap_rows: list[str] = []
    for raw in lines:
        line = raw.strip()
        if in_bitmap:
            if line.upper().startswith("ENDCHAR"):
                if current is not None:
                    current["rows"] = bitmap_rows
                    chars.append(current)
                current = None
                in_bitmap = False
                bitmap_rows = []
            elif line:
                bitmap_rows.append(line.upper())
            continue
        if not line:
            continue
        parts = line.split()
        key = parts[0].upper()
        if key == "STARTFONT":
            document["version"] = parts[1] if len(parts) > 1 else ""
        elif key == "FONT":
            document["font"] = " ".join(parts[1:])
        elif key == "SIZE":
            document["size"] = [int(float(part)) for part in parts[1:4]]
        elif key == "FONTBOUNDINGBOX":
            document["bounding_box"] = [int(float(part)) for part in parts[1:5]]
        elif key == "CHARS":
            document["char_count"] = int(parts[1])
        elif key == "STARTCHAR":
            current = {
                "name": " ".join(parts[1:]), "encoding": None,
                "advance": [], "bbox": [],
            }
        elif key == "ENDCHAR":
            if current is not None:
                chars.append(current)
            current = None
        elif current is not None:
            if key == "ENCODING":
                current["encoding"] = int(parts[1])
            elif key == "DWIDTH":
                current["advance"] = [int(float(part)) for part in parts[1:3]]
            elif key == "SWIDTH":
                current["swidth"] = [int(float(part)) for part in parts[1:3]]
            elif key == "BBX":
                current["bbox"] = [int(float(part)) for part in parts[1:5]]
            elif key == "BITMAP":
                in_bitmap = True
                bitmap_rows = []
    if current is not None:
        current["rows"] = bitmap_rows
        chars.append(current)
    if not chars:
        raise ConversionFailed("BDF font contains no glyphs")
    return document


def _write_font_report(
    target: Path, document: dict[str, object], dst: str, fallback_name: str
) -> None:
    if dst == "json":
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return
    lines = [f"Format: {document['format']} ({document['outline']})"]
    for label, key in (
        ("Family", "family"),
        ("Subfamily", "subfamily"),
        ("Full name", "full_name"),
        ("Version", "version"),
        ("PostScript name", "postscript_name"),
        ("Units per em", "units_per_em"),
        ("Glyphs", "num_glyphs"),
        ("Weight class", "weight_class"),
        ("Width class", "width_class"),
        ("Collection size", "collection_size"),
        ("Font index", "font_index"),
        ("Tables", "tables"),
    ):
        value = document.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value)
        lines.append(f"{label}: {value}")
    if dst == "md":
        lines = [f"# {document.get('family') or fallback_name}", ""] + [
            f"- **{line.split(': ', 1)[0]}:** {line.split(': ', 1)[1]}"
            for line in lines
            if ": " in line
        ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class FontConverter(Converter):
    name = "font-convert"
    sources = frozenset({"ttf", "otf", "woff"})
    targets = frozenset({"ttf", "otf", "woff", "txt", "md", "json"})
    cost = 4
    note = "Repackage TrueType/OpenType fonts as WOFF and extract font metadata"
    pairs = frozenset(
        {
            ("ttf", "woff"), ("woff", "ttf"),
            ("otf", "woff"), ("woff", "otf"),
            ("ttf", "txt"), ("ttf", "md"), ("ttf", "json"),
            ("otf", "txt"), ("otf", "md"), ("otf", "json"),
            ("woff", "txt"), ("woff", "md"), ("woff", "json"),
        }
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        data = source.read_bytes()
        if src == "woff":
            flavor, tables = _read_woff(data)
        else:
            flavor, tables = _read_sfnt(data)
        if dst == "woff":
            target.write_bytes(_build_woff(flavor, tables))
        elif dst in {"ttf", "otf"}:
            if dst == "ttf" and flavor not in _TRUETYPE_FLAVORS:
                raise ConversionFailed(
                    "WOFF contains OpenType CFF outlines; convert it to otf instead"
                )
            if dst == "otf" and flavor != _OPENTYPE_FLAVOR:
                raise ConversionFailed(
                    "WOFF contains TrueType outlines; convert it to ttf instead"
                )
            target.write_bytes(_build_sfnt(flavor, tables))
        else:
            document = _font_metadata(src, flavor, tables)
            _write_font_report(target, document, dst, source.name)


class TtcConverter(Converter):
    name = "ttc-convert"
    sources = frozenset({"ttc"})
    targets = frozenset({"ttf", "otf", "woff", "txt", "md", "json"})
    cost = 4
    note = "Extract a font from a TrueType collection (option index=N, 0-based) and read its metadata"
    pairs = frozenset(
        ("ttc", target) for target in ("ttf", "otf", "woff", "txt", "md", "json")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fonts = _read_ttc(source.read_bytes())
        index = int(ctx.number("index", 0))
        if index < 0 or index >= len(fonts):
            raise ConversionFailed(
                f"font index {index} is out of range; the collection has {len(fonts)} font(s)"
            )
        flavor, tables = fonts[index]
        dst = ctx.target_ext(target)
        if dst == "woff":
            target.write_bytes(_build_woff(flavor, tables))
            return
        if dst in {"ttf", "otf"}:
            if dst == "ttf" and flavor not in _TRUETYPE_FLAVORS:
                raise ConversionFailed(
                    "Selected collection font has OpenType CFF outlines; extract it as otf"
                )
            if dst == "otf" and flavor != _OPENTYPE_FLAVOR:
                raise ConversionFailed(
                    "Selected collection font has TrueType outlines; extract it as ttf"
                )
            target.write_bytes(_build_sfnt(flavor, tables))
            return
        document = _font_metadata("ttc", flavor, tables)
        document["collection_size"] = len(fonts)
        document["font_index"] = index
        _write_font_report(target, document, dst, source.name)


class BdfConverter(Converter):
    name = "bdf-convert"
    sources = frozenset({"bdf"})
    targets = frozenset({"json", "txt", "md"})
    cost = 4
    note = "Extract BDF bitmap font metadata and glyph bitmaps as JSON, text or Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_bdf(source.read_text(encoding="utf-8-sig", errors="replace"))
        dst = ctx.target_ext(target)
        if dst == "json":
            target.write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return
        chars = document["chars"]
        assert isinstance(chars, list)
        lines = [
            f"Font: {document['font']}",
            f"Version: {document['version']}",
            f"Size: {' x '.join(str(value) for value in document['size'])}",
            f"Bounding box: {' '.join(str(value) for value in document['bounding_box'])}",
            f"Glyphs: {len(chars)}",
        ]
        if dst == "md":
            lines = [f"# {document['font'] or source.name}", ""] + [
                f"- **{line.split(': ', 1)[0]}:** {line.split(': ', 1)[1]}"
                for line in lines
                if ": " in line
            ]
            lines.append("")
            lines.append("| Encoding | Name | Advance | Bitmap rows |")
            lines.append("| --- | --- | --- | --- |")
            for glyph in chars[:256]:
                advance = " ".join(str(value) for value in glyph.get("advance", []))
                lines.append(
                    f"| {glyph.get('encoding')} | {glyph.get('name')} | {advance} | "
                    f"{len(glyph.get('rows', []))} |"
                )
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _parse_afm(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if not lines or not lines[0].strip().upper().startswith("STARTFONTMETRICS"):
        raise ConversionFailed("not an AFM font metrics file")
    document: dict[str, object] = {
        "format": "afm",
        "version": lines[0].strip().split(None, 1)[1] if len(lines[0].split(None, 1)) > 1 else "",
        "font_name": "",
        "full_name": "",
        "family_name": "",
        "weight": "",
        "italic_angle": None,
        "font_bbox": [],
        "version_note": "",
        "encoding_scheme": "",
        "cap_height": None,
        "x_height": None,
        "ascender": None,
        "descender": None,
        "chars": [],
        "kern_pairs": [],
    }
    chars: list[dict[str, object]] = document["chars"]  # type: ignore[assignment]
    kern_pairs: list[dict[str, object]] = document["kern_pairs"]  # type: ignore[assignment]
    header_keys = {
        "FontName": "font_name",
        "FullName": "full_name",
        "FamilyName": "family_name",
        "Weight": "weight",
        "Version": "version_note",
        "EncodingScheme": "encoding_scheme",
    }
    numeric_keys = {
        "ItalicAngle": "italic_angle",
        "CapHeight": "cap_height",
        "XHeight": "x_height",
        "Ascender": "ascender",
        "Descender": "descender",
    }
    in_char_metrics = False
    for raw in lines[1:]:
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("STARTCHARMETRICS"):
            in_char_metrics = True
            continue
        if line.upper().startswith("ENDCHARMETRICS"):
            in_char_metrics = False
            continue
        if line.upper().startswith("ENDFONTMETRICS"):
            break
        if in_char_metrics:
            fields: dict[str, str] = {}
            tokens = [token.strip() for token in line.split(";") if token.strip()]
            for token in tokens:
                parts = token.split(None, 1)
                if len(parts) == 2:
                    fields[parts[0].upper()] = parts[1].strip()
            if "C" not in fields and "N" not in fields:
                continue
            try:
                code = int(fields.get("C", "-1").split()[0])
            except (ValueError, IndexError):
                code = -1
            try:
                width = float(fields.get("WX", fields.get("W0X", "0")).split()[0])
            except (ValueError, IndexError):
                width = 0.0
            bbox: list[float] = []
            if "B" in fields:
                try:
                    bbox = [float(part) for part in fields["B"].split()[:4]]
                except ValueError:
                    bbox = []
            entry: dict[str, object] = {
                "code": code,
                "name": fields.get("N", ""),
                "width": int(width) if width == int(width) else width,
            }
            if bbox:
                entry["bbox"] = bbox
            if "L" in fields:
                entry["ligatures"] = fields["L"].split()
            chars.append(entry)
            continue
        if line.upper().startswith("KPX "):
            parts = line.split()
            if len(parts) >= 4:
                try:
                    kern_pairs.append(
                        {"left": parts[1], "right": parts[2], "x": float(parts[3])}
                    )
                except ValueError:
                    continue
            continue
        parts = line.split(None, 1)
        key = parts[0]
        value = parts[1].strip() if len(parts) > 1 else ""
        if key in header_keys:
            document[header_keys[key]] = value
        elif key in numeric_keys:
            try:
                document[numeric_keys[key]] = float(value)
            except ValueError:
                pass
        elif key == "FontBBox":
            try:
                document["font_bbox"] = [float(part) for part in value.split()[:4]]
            except ValueError:
                pass
        elif key == "Characters":
            try:
                document["char_count"] = int(value.split()[0])
            except (ValueError, IndexError):
                pass
    if not chars:
        raise ConversionFailed("AFM font metrics contain no character metrics")
    document.setdefault("char_count", len(chars))
    return document


def _write_afm_report(
    target: Path, document: dict[str, object], dst: str, fallback_name: str
) -> None:
    if dst == "json":
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return
    lines = [f"Format: AFM metrics (version {document.get('version', '')})"]
    for label, key in (
        ("Font name", "font_name"),
        ("Full name", "full_name"),
        ("Family", "family_name"),
        ("Weight", "weight"),
        ("Italic angle", "italic_angle"),
        ("Font bbox", "font_bbox"),
        ("Version note", "version_note"),
        ("Encoding scheme", "encoding_scheme"),
        ("Cap height", "cap_height"),
        ("X height", "x_height"),
        ("Ascender", "ascender"),
        ("Descender", "descender"),
        ("Characters", "char_count"),
    ):
        value = document.get(key)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value)
        lines.append(f"{label}: {value}")
    chars = document.get("chars", [])
    assert isinstance(chars, list)
    lines.append(f"Glyph metrics: {len(chars)}")
    kern_pairs = document.get("kern_pairs", [])
    if isinstance(kern_pairs, list) and kern_pairs:
        lines.append(f"Kerning pairs: {len(kern_pairs)}")
    if dst == "md":
        title = document.get("full_name") or document.get("font_name") or fallback_name
        md = [f"# {title}", ""] + [
            f"- **{line.split(': ', 1)[0]}:** {line.split(': ', 1)[1]}"
            for line in lines
            if ": " in line
        ]
        md += [
            "",
            "| Code | Name | Width | BBox |",
            "| --- | --- | --- | --- |",
        ]
        for entry in chars[:512]:
            bbox = entry.get("bbox", [])
            bbox_text = " ".join(str(value) for value in bbox) if isinstance(bbox, list) else ""
            md.append(
                f"| {entry.get('code')} | {entry.get('name')} | {entry.get('width')} | {bbox_text} |"
            )
        target.write_text("\n".join(md) + "\n", encoding="utf-8")
        return
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class AfmConverter(Converter):
    name = "afm-convert"
    sources = frozenset({"afm"})
    targets = frozenset({"json", "txt", "md"})
    cost = 4
    note = "Extract Adobe Font Metrics (AFM) metadata, glyph widths and kerning pairs as JSON, text or Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_afm(source.read_text(encoding="utf-8-sig", errors="replace"))
        _write_afm_report(target, document, ctx.target_ext(target), source.name)


def _parse_sfd(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if not lines or not lines[0].startswith("SplineFontDB:"):
        raise ConversionFailed("invalid FontForge SFD: missing SplineFontDB header")
    header: dict[str, str] = {}
    glyphs: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in lines[1:]:
        line = raw.strip()
        if line.startswith("StartChar:"):
            if current is not None:
                glyphs.append(current)
            current = {"name": line.split(":", 1)[1].strip(), "encoding": "", "width": ""}
            continue
        if line.startswith("EndChar"):
            if current is not None:
                glyphs.append(current)
                current = None
            continue
        if current is not None:
            if line.startswith("Encoding:"):
                current["encoding"] = line.split(":", 1)[1].strip()
            elif line.startswith("Width:"):
                current["width"] = line.split(":", 1)[1].strip()
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip() in {
                "FontName", "FullName", "FamilyName", "Weight", "Version",
                "Copyright", "Encoding", "DefaultBaseFilename",
            }:
                header[key.strip()] = value.strip()
    if current is not None:
        glyphs.append(current)
    return {
        "format": "sfd",
        "spline_font_db": lines[0].split(":", 1)[1].strip(),
        "font_name": header.get("FontName", ""),
        "full_name": header.get("FullName", ""),
        "family_name": header.get("FamilyName", ""),
        "weight": header.get("Weight", ""),
        "version": header.get("Version", ""),
        "copyright": header.get("Copyright", ""),
        "encoding": header.get("Encoding", ""),
        "glyphs": glyphs,
        "rows": glyphs,
        "glyph_count": len(glyphs),
    }


class SfdConverter(Converter):
    name = "sfd-convert"
    sources = frozenset({"sfd"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract FontForge SFD metadata and glyph metrics as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("sfd", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_sfd(source.read_text(encoding="utf-8-sig", errors="replace"))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="FontForge SFD")


register(SfdConverter())
register(FontConverter())
register(TtcConverter())
register(BdfConverter())
register(AfmConverter())


_PSF_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_PSF_TARGETS = _PSF_REPORTS | {"png"}


def _parse_psf(data: bytes) -> dict[str, object]:
    if len(data) < 4:
        raise ConversionFailed("truncated PSF font")
    if data[:2] == b"\x36\x04":
        if len(data) < 8:
            raise ConversionFailed("truncated PSF1 header")
        mode = data[2]
        height = data[3]
        glyph_count = {0: 96, 1: 96, 2: 512}.get(mode)
        if glyph_count is None:
            raise ConversionFailed(f"unsupported PSF1 mode: {mode}")
        width, header_size, flags = 8, 4, 0
        charsize = 8 * ((height + 7) // 8)
        version = 1
    elif data[:4] == b"\x72\xb5\x4a\x86":
        if len(data) < 32:
            raise ConversionFailed("truncated PSF2 header")
        version, header_size, flags, glyph_count, charsize, height, width = struct.unpack_from(
            "<IIIIIII", data, 4
        )
    else:
        raise ConversionFailed("unrecognized PSF magic")
    if glyph_count < 1 or charsize < 1 or width > 64 or height > 64:
        raise ConversionFailed("invalid PSF font geometry")
    glyph_end = header_size + glyph_count * charsize
    if glyph_end > len(data):
        raise ConversionFailed("truncated PSF glyph table")
    glyphs = [
        data[header_size + i * charsize: header_size + (i + 1) * charsize]
        for i in range(glyph_count)
    ]
    unicode_map: dict[int, int] = {}
    offset = glyph_end
    while offset + 2 <= len(data):
        unicode = int.from_bytes(data[offset:offset + 2], "little")
        offset += 2
        if unicode == 0xFFFF:
            break
        if unicode & 0x8000:
            glyph_index = unicode & 0x7FFF
            unicode = int.from_bytes(data[offset:offset + 2], "little")
            offset += 2
        else:
            glyph_index = unicode
        if glyph_index < glyph_count:
            unicode_map[glyph_index] = unicode
    return {
        "version": version,
        "flags": flags,
        "width": width,
        "height": height,
        "charsize": charsize,
        "glyph_count": glyph_count,
        "unicode_map": unicode_map,
        "glyphs": glyphs,
    }


def _render_psf_png(font: dict[str, object], target: Path) -> None:
    from PIL import Image

    width = int(font["width"])
    height = int(font["height"])
    glyphs: list[bytes] = font["glyphs"]  # type: ignore[assignment]
    cols = min(16, max(1, len(glyphs)))
    rows = (len(glyphs) + cols - 1) // cols
    sheet = Image.new("L", (cols * width, rows * height), 0)
    for index, glyph in enumerate(glyphs):
        x = (index % cols) * width
        y = (index // cols) * height
        for row in range(height):
            line = glyph[row * ((width + 7) // 8): (row + 1) * ((width + 7) // 8)]
            for col in range(width):
                if col // 8 < len(line) and line[col // 8] & (0x80 >> (col % 8)):
                    sheet.putpixel((x + col, y + row), 255)
    sheet.save(target, format="PNG")


class PsfConverter(Converter):
    name = "psf-convert"
    sources = frozenset({"psf"})
    targets = _PSF_TARGETS
    cost = 4
    requires = ("pillow",)
    note = "Read PC Screen Font PSF1/PSF2 headers, Unicode maps and glyph bitmaps; render a PNG glyph sheet"
    pairs = frozenset(("psf", target) for target in _PSF_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        font = _parse_psf(source.read_bytes())
        dst = ctx.target_ext(target)
        if dst == "png":
            _render_psf_png(font, target)
            return
        document = {key: value for key, value in font.items() if key != "glyphs"}
        document["glyph_rows"] = [
            {"index": index, "unicode": font["unicode_map"].get(index, ""), "bitmap": glyph.hex()}
            for index, glyph in enumerate(font["glyphs"])
        ]
        _report.write_report(target, document, dst, keys=("glyph_rows",), title="PC Screen Font")


_PFB_FIELDS = ("FontName", "FullName", "FamilyName", "Weight", "Encoding", "ItalicAngle", "FontBBox", "Version")


def _parse_pfb(data: bytes) -> dict[str, object]:
    segments: list[dict[str, object]] = []
    offset = 0
    ascii_text: list[str] = []
    while offset + 6 <= len(data):
        if data[offset:offset + 2] != b"\x80\x01":
            raise ConversionFailed("invalid PFB segment marker")
        length = int.from_bytes(data[offset + 2:offset + 6], "little")
        kind = int.from_bytes(data[offset + 6:offset + 8], "little") if offset + 8 <= len(data) else 3
        body = data[offset + 8:offset + 8 + length]
        if len(body) != length:
            raise ConversionFailed("truncated PFB segment")
        segments.append({"type": {1: "ascii", 2: "binary", 3: "eof"}.get(kind, str(kind)), "bytes": length})
        if kind == 1:
            ascii_text.append(body.decode("latin-1", errors="replace"))
        offset += 8 + length
        if kind == 3:
            break
    if not segments:
        raise ConversionFailed("empty PFB font")
    text = "\n".join(ascii_text)
    fields: dict[str, str] = {}
    for name in _PFB_FIELDS:
        match = re.search(r"/" + name + r"\s+(/?[^\s/\[\]{};()]+|\[[^\]]*\])", text)
        if match:
            fields[name] = match.group(1)
    return {"segments": segments, "fields": fields}


class PfbConverter(Converter):
    name = "pfb-convert"
    sources = frozenset({"pfb"})
    targets = _PSF_REPORTS
    cost = 3
    note = "Inspect Adobe Type 1 PFB font segments and FontInfo dictionary (input only)"
    pairs = frozenset(("pfb", target) for target in _PSF_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_pfb(source.read_bytes())
        _report.write_report(
            target,
            {"fields": document["fields"], "segments": document["segments"]},
            ctx.target_ext(target),
            keys=("segments",),
            title="Type 1 PFB Font",
        )


register(PsfConverter())
register(PfbConverter())


# ---------------------------------------------------------------------------
# Round 17: Adobe Type 1 PFA (ASCII) fonts
# ---------------------------------------------------------------------------

def _parse_pfa(data: bytes) -> dict[str, object]:
    text = data.decode("latin-1", errors="replace")
    if not text.lstrip().startswith("%!PS-AdobeFont") and "eexec" not in text[:8192].lower():
        raise ConversionFailed("not an ASCII Type 1 PFA font")
    fields: dict[str, str] = {}
    for name in ("FontName", "FullName", "FamilyName", "Weight", "Version",
                 "Encoding", "ItalicAngle", "FontType", "PaintType", "FontBBox"):
        match = re.search(
            r"/" + name + r"\s+(/?[^\s/\[\]{};()]+|\[[^\]]*\]|\([^)]*\))", text
        )
        if match:
            fields[name] = match.group(1)
    cleartext_length = 0
    eexec_match = re.search(r"(?mi)^\s*(?:currentfile\s+)?eexec\b", text)
    if eexec_match:
        cleartext_length = text[:eexec_match.start()].count("\n") + 1
    if not fields:
        raise ConversionFailed("no Type 1 FontInfo fields found in PFA")
    return {
        "fields": fields,
        "cleartext_lines": cleartext_length,
        "has_eexec": bool(eexec_match),
        "size_bytes": len(data),
    }


class PfaConverter(Converter):
    name = "pfa-convert"
    sources = frozenset({"pfa"})
    targets = _PSF_REPORTS
    cost = 3
    note = "Inspect Adobe Type 1 PFA (ASCII) font headers and FontInfo dictionary (input only)"
    pairs = frozenset(("pfa", target) for target in _PSF_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_pfa(source.read_bytes())
        _report.write_report(
            target,
            {"fields": document["fields"], "metrics": {
                key: value for key, value in document.items() if key != "fields"
            }},
            ctx.target_ext(target),
            title="Type 1 PFA Font",
        )


register(PfaConverter())
