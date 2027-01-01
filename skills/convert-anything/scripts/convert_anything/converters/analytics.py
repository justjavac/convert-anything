"""Analytics, statistical and network-flow container metadata readers.

All converters here are structural metadata readers: they never execute code
from the input and emit JSON, CSV, TSV, Markdown or text reports.
"""

from __future__ import annotations

import gzip
import json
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


def _iso_timestamp(seconds: int) -> str:
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


# -- Apache Avro object container files ---------------------------------------

def _avro_long(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while pos < len(data) and shift < 70:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return (result >> 1) ^ -(result & 1), pos
        shift += 7
    raise _fail("truncated Avro variable-length integer")


def _avro_bytes(data: bytes, pos: int) -> tuple[bytes, int]:
    length, pos = _avro_long(data, pos)
    if length < 0 or pos + length > len(data):
        raise _fail("truncated Avro bytes value")
    return data[pos:pos + length], pos + length


def _parse_avro(data: bytes) -> dict[str, Any]:
    if data[:4] != b"Obj\x01":
        raise _fail("not an Avro object container file")
    pos = 4
    metadata: dict[str, bytes] = {}
    while True:
        count, pos = _avro_long(data, pos)
        if count < 0:
            _, pos = _avro_long(data, pos)  # block byte size
            count = -count
        if count == 0:
            break
        for _ in range(count):
            key, pos = _avro_bytes(data, pos)
            value, pos = _avro_bytes(data, pos)
            metadata[key.decode("utf-8", "replace")] = value
    if pos + 16 > len(data):
        raise _fail("missing Avro sync marker")
    sync = data[pos:pos + 16]
    pos += 16
    codec = metadata.get("avro.codec", b"null").decode("utf-8", "replace")
    doc: dict[str, Any] = {
        "format": "avro",
        "container_version": 1,
        "codec": codec,
        "sync_marker": sync.hex(),
    }
    raw_schema = metadata.get("avro.schema")
    if raw_schema:
        try:
            schema = json.loads(raw_schema.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise _fail(f"invalid Avro schema JSON: {exc}") from exc
        doc["schema"] = schema
        if isinstance(schema, dict):
            doc["schema_type"] = schema.get("type", "")
            doc["schema_name"] = schema.get("name", "")
            fields = schema.get("fields") or []
            doc["field_count"] = len(fields)
            doc["fields"] = [
                {
                    "name": field.get("name", "") if isinstance(field, dict) else str(field),
                    "type": field.get("type", "") if isinstance(field, dict) else "",
                }
                for field in fields[:256]
            ]
    blocks: list[dict[str, Any]] = []
    records = 0
    while pos + 1 <= len(data) and len(blocks) < 4096:
        try:
            count, pos = _avro_long(data, pos)
        except ConversionFailed:
            break
        if count < 0:
            try:
                _, pos = _avro_long(data, pos)
                count = -count
            except ConversionFailed:
                break
        if count <= 0:
            break
        try:
            size, pos = _avro_long(data, pos)
        except ConversionFailed:
            break
        if size < 0 or pos + size > len(data):
            break
        if codec == "snappy":
            pos += min(4, len(data) - pos)  # snappy block CRC
        blocks.append({"records": count, "payload_bytes": size})
        records += count
        pos += size
    doc["block_count"] = len(blocks)
    doc["record_count"] = records
    doc["blocks"] = blocks[:128]
    return doc


# -- Apache Parquet (minimal Thrift Compact footer reader) --------------------

class _CompactReader:
    """Small Thrift Compact Protocol reader for Parquet FileMetaData."""

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise _fail("truncated Thrift Compact footer")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def varint(self) -> int:
        result = 0
        shift = 0
        while self.pos < len(self.data) and shift < 70:
            byte = self.byte()
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
        raise _fail("truncated Thrift Compact varint")

    def zigzag(self) -> int:
        value = self.varint()
        return (value >> 1) ^ -(value & 1)

    def field_header(self) -> tuple[int, int]:
        header = self.byte()
        if header == 0:
            return 0, 0
        delta = header >> 4
        kind = header & 0x0F
        if delta == 0:
            delta = self.zigzag()
        return delta, kind

    def value(self, kind: int) -> Any:
        if kind == 1:
            return True
        if kind == 2:
            return False
        if kind == 3:
            return self.byte()
        if kind in (4, 5, 6):
            return self.zigzag()
        if kind == 7:
            if self.pos + 8 > len(self.data):
                raise _fail("truncated Thrift Compact double")
            value = struct.unpack_from("<d", self.data, self.pos)[0]
            self.pos += 8
            return value
        if kind == 8:
            size = self.varint()
            if size < 0 or self.pos + size > len(self.data):
                raise _fail("truncated Thrift Compact binary")
            value = self.data[self.pos:self.pos + size]
            self.pos += size
            return value
        if kind in (9, 10):
            header = self.byte()
            count = header >> 4
            elem_kind = header & 0x0F
            if count == 15:
                count = self.varint()
            return [self.value(elem_kind) for _ in range(min(count, 65536))]
        if kind == 11:
            count = self.varint()
            if count == 0:
                return {}
            types = self.byte()
            key_kind, val_kind = types >> 4, types & 0x0F
            return {
                self.value(key_kind): self.value(val_kind)
                for _ in range(min(count, 65536))
            }
        if kind == 12:
            return self.struct()
        raise _fail(f"unsupported Thrift Compact type {kind}")

    def struct(self) -> dict[int, Any]:
        fields: dict[int, Any] = {}
        field_id = 0
        for _ in range(4096):
            delta, kind = self.field_header()
            if kind == 0:
                break
            field_id += delta
            fields[field_id] = self.value(kind)
        return fields


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value) if value is not None else ""


def _parse_parquet(data: bytes) -> dict[str, Any]:
    if len(data) < 12 or data[:4] != b"PAR1" or data[-4:] != b"PAR1":
        raise _fail("missing leading/trailing PAR1 magic")
    footer_len = _u32(data, len(data) - 8)
    if footer_len < 4 or footer_len + 8 > len(data):
        raise _fail("invalid Parquet footer length")
    footer_start = len(data) - 8 - footer_len
    reader = _CompactReader(data, footer_start)
    try:
        meta = reader.struct()
    except ConversionFailed as exc:
        raise _fail(f"cannot decode Parquet footer: {exc}") from exc
    if 1 not in meta and 2 not in meta:
        raise _fail("Parquet footer has no version or schema")
    schema: list[dict[str, Any]] = []
    for element in meta.get(2) or []:
        if not isinstance(element, dict):
            continue
        schema.append({
            "name": _text(element.get(4)),
            "type": element.get(1),
            "repetition_type": element.get(3),
            "num_children": element.get(5, 0),
            "converted_type": element.get(6),
        })
    row_groups: list[dict[str, Any]] = []
    columns: list[dict[str, Any]] = []
    for group in meta.get(4) or []:
        if not isinstance(group, dict):
            continue
        chunks = group.get(1) or []
        row_groups.append({
            "num_rows": group.get(3, 0),
            "total_byte_size": group.get(2, 0),
            "column_count": len(chunks),
        })
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            column_meta = chunk.get(3) if isinstance(chunk.get(3), dict) else {}
            columns.append({
                "path": ".".join(_text(part) for part in column_meta.get(3) or []),
                "type": column_meta.get(1),
                "codec": column_meta.get(4),
                "num_values": column_meta.get(5, 0),
                "compressed_size": column_meta.get(7, 0),
                "encodings": column_meta.get(2) or [],
            })
    return {
        "format": "parquet",
        "version": meta.get(1, 0),
        "num_rows": meta.get(3, 0),
        "created_by": _text(meta.get(6)),
        "schema_count": len(schema),
        "schema": schema[:256],
        "column_count": len(columns),
        "columns": columns[:256],
        "row_group_count": len(row_groups),
        "row_groups": row_groups[:256],
    }


# -- SAS7BDAT ------------------------------------------------------------------

_SAS_MAGIC = bytes.fromhex(
    "000000000000000000000000c2ea8160b31411cfbd92080009c7318c180f"
)


def _ascii_strings(data: bytes, minimum: int = 4) -> list[str]:
    return [
        match.decode("ascii")
        for match in re.findall(rb"[ -~]{%d,}" % minimum, data)
    ]


def _parse_sas7bdat(data: bytes) -> dict[str, Any]:
    if not data.startswith(_SAS_MAGIC):
        raise _fail("not a SAS7BDAT dataset")
    align = _u32(data, 32)
    header_length = _u64(data, 36)
    page_length = _u32(data, 44)
    page_count = _u32(data, 48)
    probe = data[:min(max(header_length, 1024), 65_536)]
    strings = _ascii_strings(probe)[:64]
    doc: dict[str, Any] = {
        "format": "sas7bdat",
        "alignment": align,
        "header_length": header_length,
        "page_length": page_length,
        "page_count": page_count,
        "header_strings": strings,
        "note": "Metadata header inspection only; observation rows are not decoded.",
    }
    return doc


# -- SPSS .sav ----------------------------------------------------------------

_SPSP_VAR_NAME = re.compile(rb"^[A-Za-z_][A-Za-z0-9_@#$]{0,7}\s*$")


def _parse_sav(data: bytes) -> dict[str, Any]:
    if data[:4] not in (b"$FL2", b"$FL3") or b"@(#)SPSS" not in data[:128]:
        raise _fail("not an SPSS .sav data file")
    header = data[:min(len(data), 4096)]
    strings = [s for s in _ascii_strings(header[:256]) if s != "$FL2" and not s.startswith("@(#)SPSS")]
    # SPSS stores creation date and time as adjacent fixed-width 8-byte fields.
    raw_date = header[92:101].decode("latin-1", "replace").strip()
    raw_time = header[101:109].decode("latin-1", "replace").strip()
    date = raw_date if re.fullmatch(r"\d{2} [A-Z]{3} \d{2}", raw_date) else ""
    time = raw_time if re.fullmatch(r"\d{2}:\d{2}:\d{2}", raw_time) else ""
    variables: list[str] = []
    for pos in range(0, min(len(header) - 17, 4096)):
        if header[pos] != 2:
            continue
        name = header[pos + 5:pos + 13]
        if not _SPSP_VAR_NAME.match(name):
            continue
        label_index = _u32(header, pos + 13)
        if label_index > 100_000:
            continue
        candidate = name.decode("ascii").strip()
        if candidate not in variables:
            variables.append(candidate)
    return {
        "format": "spss-sav",
        "file_version": data[:4].decode("ascii"),
        "creation_date": date,
        "creation_time": time,
        "header_strings": strings[:32],
        "variable_count": len(variables),
        "variables": variables[:256],
        "note": "Best-effort header/variable-name extraction; case values are not decoded.",
    }


# -- BAM (BGZF-compressed binary alignment map) -------------------------------

_SFLOW_TYPES = {1: "flow-sample", 2: "counter-sample", 3: "raw-packet", 4: "expanded-flow", 5: "expanded-counter"}
_IPFIX_CODES = {
    0: "undefined", 1: "UNSIGNED_8", 2: "UNSIGNED_16", 3: "UNSIGNED_32", 4: "UNSIGNED_64",
    5: "SIGNED_8", 6: "SIGNED_16", 7: "SIGNED_32", 8: "SIGNED_64", 9: "FLOAT_32", 10: "FLOAT_64",
    11: "BOOLEAN", 12: "MAC_ADDRESS", 13: "STRING", 14: "OCTET_ARRAY", 15: "IPV4_ADDRESS", 16: "IPV6_ADDRESS",
}


def _parse_bam(path: Path, limit: int = 8 * 1024 * 1024) -> dict[str, Any]:
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.open(path, "rb") as handle:
            while total < limit:
                chunk = handle.read(min(65536, limit - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
    except (OSError, EOFError, ValueError) as exc:
        raise _fail(f"invalid BGZF stream: {exc}") from exc
    data = b"".join(chunks)
    if data[:4] != b"BAM\x01":
        raise _fail("missing BAM\\x01 magic after BGZF decompression")
    l_text = _u32(data, 4)
    if 8 + l_text + 4 > len(data):
        raise _fail("truncated BAM SAM header")
    sam_header = data[8:8 + l_text].decode("utf-8", "replace").strip()
    pos = 8 + l_text
    n_ref = _u32(data, pos)
    pos += 4
    references: list[dict[str, Any]] = []
    for _ in range(min(n_ref, 4096)):
        l_name = _u32(data, pos)
        pos += 4
        if l_name == 0 or pos + l_name + 4 > len(data):
            break
        name = data[pos:pos + l_name - 1].decode("utf-8", "replace")
        pos += l_name
        length = _u32(data, pos)
        pos += 4
        references.append({"name": name, "length": length})
    records = 0
    while pos + 4 <= len(data):
        block_size = _u32(data, pos)
        pos += 4
        if block_size < 32 or pos + block_size > len(data):
            break
        records += 1
        pos += block_size
    doc: dict[str, Any] = {
        "format": "bam",
        "compression": "BGZF",
        "sam_header": sam_header,
        "reference_count": n_ref,
        "references": references[:256],
        "alignment_records_scanned": records,
    }
    if total >= limit:
        doc["note"] = f"Scan capped at {limit} decompressed bytes."
    return doc


# -- IPFIX ---------------------------------------------------------------------

def _parse_ipfix(data: bytes) -> dict[str, Any]:
    if len(data) < 16 or data[:2] != b"\x00\x0a":
        raise _fail("not an IPFIX message")
    # IPFIX header: version(2) length(2) export_time(4) sequence(4) domain(4).
    length = _u16(data, 2, little=False)
    export_time = _u32(data, 4, little=False)
    sequence = _u32(data, 8, little=False)
    domain = _u32(data, 12, little=False)
    sets: list[dict[str, Any]] = []
    templates: list[dict[str, Any]] = []
    pos = 16
    end = min(len(data), length)
    while pos + 4 <= end:
        set_id = _u16(data, pos, little=False)
        set_len = _u16(data, pos + 2, little=False)
        if set_len < 4 or pos + set_len > end:
            break
        entry: dict[str, Any] = {"id": set_id, "length": set_len}
        if set_id == 2:
            entry["kind"] = "template"
            cursor = pos + 4
            while cursor + 4 <= pos + set_len:
                template_id = _u16(data, cursor, little=False)
                field_count = _u16(data, cursor + 2, little=False)
                cursor += 4
                fields: list[dict[str, Any]] = []
                for _ in range(min(field_count, 128)):
                    if cursor + 4 > pos + set_len:
                        break
                    field_id = _u16(data, cursor, little=False)
                    field_len = _u16(data, cursor + 2, little=False)
                    cursor += 4
                    if field_id & 0x8000:
                        cursor += 4  # private enterprise number
                    fields.append({
                        "id": field_id & 0x7FFF,
                        "length": field_len,
                        "type": _IPFIX_CODES.get(field_id & 0x7FFF, str(field_id & 0x7FFF)),
                    })
                templates.append({"template_id": template_id, "fields": fields})
                entry["template_count"] = len(templates)
        elif set_id == 3:
            entry["kind"] = "options-template"
        elif set_id >= 256:
            entry["kind"] = "data"
        sets.append(entry)
        pos += set_len
    return {
        "format": "ipfix",
        "version": 10,
        "length": length,
        "export_time": _iso_timestamp(export_time),
        "sequence_number": sequence,
        "observation_domain_id": domain,
        "set_count": len(sets),
        "sets": sets[:128],
        "templates": templates[:64],
    }


# -- sFlow ---------------------------------------------------------------------

_SFLOW_AGENT_TYPES = {1: "ipv4", 2: "ipv6"}


def _parse_sflow(data: bytes) -> dict[str, Any]:
    if len(data) < 28 or data[:4] != b"\x00\x00\x00\x05":
        raise _fail("not an sFlow v5 datagram")
    agent_type = _u32(data, 4, little=False)
    if agent_type not in (1, 2):
        raise _fail("invalid sFlow agent address type")
    address_len = 4 if agent_type == 1 else 16
    address = data[8:8 + address_len]
    pos = 8 + address_len
    if pos + 16 > len(data):
        raise _fail("truncated sFlow datagram")
    sub_agent = _u32(data, pos, little=False)
    sequence = _u32(data, pos + 4, little=False)
    uptime = _u32(data, pos + 8, little=False)
    sample_count = _u32(data, pos + 12, little=False)
    pos += 16
    agent = ".".join(str(byte) for byte in address) if agent_type == 1 else address.hex()
    samples: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for _ in range(min(sample_count, 255)):
        if pos + 8 > len(data):
            break
        sample_type = _u32(data, pos, little=False)
        sample_len = _u32(data, pos + 4, little=False)
        pos += 8
        if sample_len < 8 or pos + sample_len - 8 > len(data):
            break
        label = _SFLOW_TYPES.get(sample_type, str(sample_type))
        counts[label] = counts.get(label, 0) + 1
        samples.append({"type": label, "length": sample_len})
        pos += sample_len - 8
    return {
        "format": "sflow",
        "version": 5,
        "agent_address_type": _SFLOW_AGENT_TYPES[agent_type],
        "agent_address": agent,
        "sub_agent_id": sub_agent,
        "sequence_number": sequence,
        "uptime_ms": uptime,
        "sample_count": sample_count,
        "sample_summary": counts,
        "samples": samples[:128],
    }


# -- Converter classes --------------------------------------------------------------

class _AnalyticsConverter(Converter):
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


class AvroConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "avro", "Avro object container",
            "Inspect Apache Avro object container files: schema fields, codec, "
            "sync marker and data blocks as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_avro(source.read_bytes())


class ParquetConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "parquet", "Apache Parquet",
            "Inspect Apache Parquet footers: schema, row count, row groups and "
            "column chunks as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_parquet(source.read_bytes())


class Sas7bdatConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "sas7bdat", "SAS dataset",
            "Inspect SAS7BDAT headers: alignment, page geometry and header "
            "strings as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_sas7bdat(source.read_bytes())


class SavConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "sav", "SPSS data file",
            "Inspect SPSS .sav headers: version, creation stamp and variable "
            "names as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_sav(source.read_bytes())


class BamConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "bam", "BAM alignment",
            "Inspect BGZF-compressed BAM alignment headers: SAM header, "
            "reference sequences and scanned records as JSON, CSV, TSV, "
            "Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_bam(source)


class IpfixConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "ipfix", "IPFIX export",
            "Inspect IPFIX flow export messages: export time, domain, sets and "
            "templates as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_ipfix(source.read_bytes())


class SflowConverter(_AnalyticsConverter):
    def __init__(self) -> None:
        super().__init__(
            "sflow", "sFlow datagram",
            "Inspect sFlow v5 datagrams: agent address, sequence, uptime and "
            "sample types as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_sflow(source.read_bytes())


register(AvroConverter())
register(ParquetConverter())
register(Sas7bdatConverter())
register(SavConverter())
register(BamConverter())
register(IpfixConverter())
register(SflowConverter())
