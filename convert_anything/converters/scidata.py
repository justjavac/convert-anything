"""Scientific, statistical and columnar data container metadata readers.

All converters here are structural metadata readers (input only) and emit
JSON, CSV, TSV, Markdown or text reports.
"""

from __future__ import annotations

import json
import re
import struct
import xml.etree.ElementTree as ET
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


def _strings(data: bytes, limit: int = 64) -> list[str]:
    return [
        match.decode("utf-8", "replace")
        for match in re.findall(rb"[A-Za-z_][A-Za-z0-9_. /+-]{2,64}", data[:65_536])
    ][:limit]


# -- HDF5 ----------------------------------------------------------------------

def _parse_hdf5(data: bytes) -> dict[str, Any]:
    if not data.startswith(b"\x89HDF\r\n\x1a\n"):
        raise _fail("not an HDF5 file")
    version = data[11] if len(data) > 11 else 0
    offset_size = data[12] if len(data) > 12 else 8
    length_size = data[13] if len(data) > 13 else 8
    doc: dict[str, Any] = {
        "format": "hdf5",
        "superblock_version": version,
        "offset_size": offset_size,
        "length_size": length_size,
    }
    if version in (2, 3) and offset_size in (2, 4, 8) and len(data) >= 16 + 4 * offset_size:
        pos = 14
        flags = data[pos]
        pos += 1
        values = []
        for _ in range(4):  # base, superblock extension, end-of-file, root group
            values.append(int.from_bytes(data[pos:pos + offset_size], "little"))
            pos += offset_size
        doc.update({
            "flags": flags,
            "base_address": values[0],
            "superblock_extension_address": values[1],
            "end_of_file_address": values[2],
            "root_group_address": values[3],
        })
    else:
        doc["note"] = "Superblock version 0/1; object headers and datasets are not decoded."
    doc["header_strings"] = _strings(data[:16_384], 48)
    return doc


# -- MATLAB MAT-file v5 --------------------------------------------------------

_MAT_TYPES = {
    1: "miINT8", 2: "miUINT8", 3: "miINT16", 4: "miUINT16",
    5: "miINT32", 6: "miUINT32", 7: "miSINGLE", 8: "miRESERVED",
    9: "miDOUBLE", 10: "miRESERVED2", 11: "miRESERVED3", 12: "miINT64",
    13: "miUINT64", 14: "miMATRIX", 15: "miCOMPRESSED", 16: "miUTF8",
    17: "miUTF16", 18: "miUTF32",
}


def _parse_mat(data: bytes) -> dict[str, Any]:
    if not data.startswith(b"MATLAB 5.0 MAT-file"):
        raise _fail("not a MATLAB 5.0 MAT-file")
    endian = data[126:128]
    if endian not in (b"IM", b"MI"):
        raise _fail("invalid MAT-file endian indicator")
    little = endian == b"IM"
    order = "little" if little else "big"
    doc: dict[str, Any] = {
        "format": "matlab-mat",
        "version": int.from_bytes(data[124:126], order),
        "endianness": order,
        "description": data[:116].decode("latin-1", "replace").strip("\x00 "),
        "subsystem_data_offset": int.from_bytes(data[116:124], order),
        "variables": [],
        "elements": [],
    }
    pos = 128
    limit = min(len(data), 2 * 1024 * 1024)
    expect_name = True
    while pos + 4 <= limit and len(doc["elements"]) < 1024:
        first = int.from_bytes(data[pos:pos + 4], order)
        if (first >> 16) == 0:
            nbytes = first & 0xFFFF
            dtype = 1  # small data elements are miINT8 (variable names)
            header_size = 4
        else:
            dtype = first >> 16
            if pos + 8 > limit:
                break
            nbytes = int.from_bytes(data[pos + 4:pos + 8], order)
            header_size = 8
        value_start = pos + header_size
        if value_start + nbytes > limit:
            break
        if expect_name and header_size == 4 and 0 < nbytes <= 128:
            doc["variables"].append(data[value_start:value_start + nbytes].decode("latin-1", "replace"))
            expect_name = False
        else:
            doc["elements"].append({
                "type": _MAT_TYPES.get(dtype, str(dtype)),
                "bytes": nbytes,
            })
            expect_name = True
        pos += ((header_size + nbytes + 7) // 8) * 8
    doc["variable_count"] = len(doc["variables"])
    doc["element_count"] = len(doc["elements"])
    return doc


# -- R serialized data (.RData / .rds) ----------------------------------------

def _parse_rdata(data: bytes) -> dict[str, Any]:
    match = re.match(rb"RD([AX])([2-4])\n", data)
    if not match:
        raise _fail("not an R serialized data file")
    kind = "workspace" if match.group(1) == b"A" else "single-object"
    version = int(match.group(2))
    lines: list[str] = []
    pos = match.end()
    if kind == "workspace":
        for _ in range(3):  # R version, writer version, writer version string
            end = data.find(b"\n", pos)
            if end == -1:
                break
            lines.append(data[pos:end].decode("latin-1", "replace"))
            pos = end + 1
    return {
        "format": "rdata",
        "kind": kind,
        "serialization_version": version,
        "header_lines": lines,
        "note": "R serialized object stream; object values are not decoded.",
    }


# -- NetCDF classic ------------------------------------------------------------

def _parse_netcdf(data: bytes) -> dict[str, Any]:
    if data[:3] != b"CDF" or data[3] not in (1, 2, 5):
        raise _fail("not a classic NetCDF file")
    version = data[3]
    width = 8 if version == 5 else 4
    pos = 4
    numrecs = int.from_bytes(data[pos:pos + width], "big")
    pos += width

    def u32() -> int:
        nonlocal pos
        value = int.from_bytes(data[pos:pos + 4], "big")
        pos += 4
        return value

    def read_name() -> str:
        nonlocal pos
        length = u32()
        if length > 256 or pos + length > len(data):
            raise _fail("invalid NetCDF name length")
        value = data[pos:pos + length].decode("latin-1", "replace")
        pos += ((length + 3) // 4) * 4
        return value

    def read_tag() -> bytes:
        nonlocal pos
        marker = data[pos:pos + 4]
        pos += 4
        if marker.startswith(b"NC_"):
            pos += 12  # extended 16-byte tag in netCDF-4 classic model
        return marker.rstrip(b"\x00")

    def skip_attributes(count: int) -> list[str]:
        nonlocal pos
        names: list[str] = []
        type_sizes = {1: 1, 2: 1, 3: 2, 4: 2, 5: 4, 6: 4, 8: 8, 9: 4, 10: 1, 11: 2, 12: 4}
        for _ in range(min(count, 4096)):
            name = read_name()
            nc_type = u32()
            nelems = u32()
            names.append(name)
            if nc_type == 2:  # NC_CHAR
                size = nelems
            else:
                size = nelems * type_sizes.get(nc_type, 4)
            pos += ((size + 3) // 4) * 4
        return names

    doc: dict[str, Any] = {"format": "netcdf", "version": version, "numrecs": numrecs}
    try:
        tag = read_tag()
        if tag in (b"DIM", b"NC_DIMENSION"):
            count = u32()
            doc["dimensions"] = [
                {"name": read_name(), "length": u32()}
                for _ in range(min(count, 4096))
            ]
            tag = read_tag()
        if tag in (b"GATT", b"NC_GLOBAL"):
            count = u32()
            doc["global_attributes"] = skip_attributes(count) if count != 0 else []
            tag = read_tag()
        if tag in (b"VAR", b"NC_VARIABLE"):
            count = u32()
            variables: list[str] = []
            for _ in range(min(count, 4096)):
                name = read_name()
                variables.append(name)
                ndims = u32()
                pos += 4 * ndims
                natts = u32()
                skip_attributes(natts)
                pos += 8 if version == 5 else 4  # nc_type + vsize
                pos += 8 if version in (2, 5) else 4  # begin
            doc["variables"] = variables
    except (ConversionFailed, IndexError, struct.error):
        doc["note"] = "Partial header decode; only leading records are reported."
    doc.setdefault("dimensions", [])
    doc.setdefault("global_attributes", [])
    doc.setdefault("variables", [])
    return doc


# -- DuckDB --------------------------------------------------------------------

def _parse_duckdb(data: bytes) -> dict[str, Any]:
    if len(data) < 16 or data[4:8] != b"DUCK":
        raise _fail("not a DuckDB database file")
    version = int.from_bytes(data[8:16], "little")
    return {
        "format": "duckdb",
        "magic": "DUCK",
        "storage_version": version,
        "header_block_size": 4096,
        "note": "Database header inspection only; catalog blocks are not decoded.",
    }


# -- Apache Arrow IPC ----------------------------------------------------------

def _parse_arrow(data: bytes) -> dict[str, Any]:
    if len(data) < 16 or data[:6] != b"ARROW1" or data[-6:] != b"ARROW1":
        raise _fail("not an Arrow IPC file")
    meta_len = int.from_bytes(data[6:10], "little")
    footer_len = int.from_bytes(data[-10:-6], "little")
    start = len(data) - 10 - footer_len
    footer = data[start:len(data) - 10] if 0 <= start < len(data) - 10 else b""
    return {
        "format": "arrow",
        "magic": "ARROW1",
        "initial_metadata_length": meta_len,
        "footer_length": footer_len,
        "footer_strings": _strings(footer[:65_536], 96),
        "note": "FlatBuffers schema/batch metadata is reported as strings; array data is not decoded.",
    }


# -- Apache ORC ----------------------------------------------------------------

def _pb_fields(data: bytes) -> dict[int, Any]:
    fields: dict[int, Any] = {}
    pos = 0
    while pos < len(data) and len(fields) < 64:
        try:
            tag = 0
            shift = 0
            while pos < len(data) and shift < 35:
                byte = data[pos]
                pos += 1
                tag |= (byte & 0x7F) << shift
                if not byte & 0x80:
                    break
                shift += 7
            field_number = tag >> 3
            wire_type = tag & 7
            if wire_type == 0:
                value = 0
                shift = 0
                while pos < len(data) and shift < 70:
                    byte = data[pos]
                    pos += 1
                    value |= (byte & 0x7F) << shift
                    if not byte & 0x80:
                        break
                    shift += 7
                fields.setdefault(field_number, value)
            elif wire_type == 2:
                length = 0
                shift = 0
                while pos < len(data) and shift < 35:
                    byte = data[pos]
                    pos += 1
                    length |= (byte & 0x7F) << shift
                    if not byte & 0x80:
                        break
                    shift += 7
                fields.setdefault(field_number, data[pos:pos + length])
                pos += length
            elif wire_type == 5:
                pos += 4
            elif wire_type == 1:
                pos += 8
            else:
                break
        except IndexError:
            break
    return fields


def _parse_orc(data: bytes) -> dict[str, Any]:
    if len(data) < 16 or data[:3] != b"ORC" or data[-3:] != b"ORC":
        raise _fail("not an Apache ORC file")
    ps_len = data[-4]
    if ps_len < 4 or len(data) < ps_len + 4:
        raise _fail("invalid ORC PostScript length")
    ps_end = len(data) - 4
    ps = data[ps_end - ps_len:ps_end]
    ps_fields = _pb_fields(ps)
    footer_len = int(ps_fields.get(1, 0))
    footer_start = ps_end - ps_len - footer_len
    footer = data[footer_start:ps_end - ps_len] if 0 <= footer_start < ps_end - ps_len else b""
    footer_fields = _pb_fields(footer)
    return {
        "format": "orc",
        "magic": "ORC",
        "postscript_length": ps_len,
        "compression": ps_fields.get(2, 0),
        "footer_length": footer_len,
        "number_of_rows": footer_fields.get(3, 0),
        "footer_strings": _strings(footer[:65_536], 64),
        "note": "PostScript/Footer protobuf header fields only; stripe data is not decoded.",
    }


# -- mzML mass spectrometry -----------------------------------------------------

def _parse_mzml(text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise _fail(f"invalid mzML XML: {exc}") from exc
    local = lambda tag: tag.split("}")[-1]
    if local(root.tag) != "mzML":
        raise _fail("not an mzML document (missing <mzML> root)")
    spectra = chromatograms = cvparams = 0
    software: list[str] = []
    for element in root.iter():
        tag = local(element.tag)
        if tag == "spectrum":
            spectra += 1
        elif tag == "chromatogram":
            chromatograms += 1
        elif tag == "cvParam":
            cvparams += 1
        elif tag == "software":
            software.append(element.attrib.get("id", ""))
    return {
        "format": "mzml",
        "spectrum_count": spectra,
        "chromatogram_count": chromatograms,
        "cv_param_count": cvparams,
        "software_ids": software[:64],
        "document_id": root.attrib.get("id", ""),
    }


# -- Converter classes --------------------------------------------------------------

class _ScidataConverter(Converter):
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


class Hdf5Converter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "hdf5", "HDF5",
            "Inspect HDF5 superblock version, address widths, addresses and "
            "header strings as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_hdf5(source.read_bytes())


class MatConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "mat", "MATLAB MAT-file",
            "Inspect MATLAB v5 MAT-file headers, endianness and top-level "
            "data element/variable names as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_mat(source.read_bytes())


class RdataConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "rdata", "R serialized data",
            "Inspect R .RData/.rds magic, serialization version and workspace "
            "header lines as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_rdata(source.read_bytes())


class NetcdfConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "netcdf", "NetCDF classic",
            "Inspect NetCDF classic headers: dimensions, record count and "
            "variable names as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_netcdf(source.read_bytes())


class DuckdbConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "duckdb", "DuckDB database",
            "Inspect DuckDB main header magic and storage version as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_duckdb(source.read_bytes())


class ArrowConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "arrow", "Apache Arrow IPC",
            "Inspect Arrow IPC file header/footer magic and metadata lengths "
            "as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_arrow(source.read_bytes())


class OrcConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "orc", "Apache ORC",
            "Inspect ORC PostScript/Footer protobuf fields (compression, "
            "row count) as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_orc(source.read_bytes())


class MzmlConverter(_ScidataConverter):
    def __init__(self) -> None:
        super().__init__(
            "mzml", "mzML mass spectrometry",
            "Inspect mzML XML documents: spectrum/chromatogram counts, "
            "cvParam totals and software IDs (input only)",
        )

    def _parse(self, source: Path) -> dict[str, Any]:
        return _parse_mzml(_report.read_text(source))


register(Hdf5Converter())
register(MatConverter())
register(RdataConverter())
register(NetcdfConverter())
register(DuckdbConverter())
register(ArrowConverter())
register(OrcConverter())
register(MzmlConverter())
