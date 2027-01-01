"""Binary format readers and codecs: WKB, GeoHash, GLB, pickle, PCF and WOFF2."""

from __future__ import annotations

import csv
import io
import json
import pickletools
import re
import struct
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_REPORT_TARGETS = ("json", "csv", "tsv", "md", "txt")
_GEO_TARGETS = frozenset({"geojson", "wkt", "json", "csv", "tsv", "md", "txt"})

_WKB_TYPES = {
    1: "Point", 2: "LineString", 3: "Polygon", 4: "MultiPoint",
    5: "MultiLineString", 6: "MultiPolygon", 7: "GeometryCollection",
}
_WKB_NAMES = {value: key for key, value in _WKB_TYPES.items()}


# -- Well-Known Binary geometry --------------------------------------------

def _read_wkb(data: bytes, offset: int = 0) -> tuple[dict[str, Any], int]:
    if offset + 5 > len(data):
        raise ConversionFailed("truncated WKB geometry header")
    order = "<" if data[offset] == 1 else ">"
    if data[offset] not in {0, 1}:
        raise ConversionFailed("invalid WKB byte order")
    offset += 1
    (raw_type,) = struct.unpack_from(order + "I", data, offset)
    offset += 4
    srid = None
    if raw_type & 0x20000000:
        (srid,) = struct.unpack_from(order + "I", data, offset)
        offset += 4
    geom_type = raw_type & 0x0FFFFFFF
    dimension = (raw_type >> 28) & 0xF
    has_z = dimension in {1, 3} or bool(raw_type & 0x80000000)
    has_m = dimension in {2, 3} or bool(raw_type & 0x40000000)
    dims = 2 + int(has_z) + int(has_m)
    if geom_type not in _WKB_TYPES:
        raise ConversionFailed(f"unsupported WKB geometry type {geom_type}")

    def read_point() -> tuple[list[float], int]:
        nonlocal offset
        if offset + dims * 8 > len(data):
            raise ConversionFailed("truncated WKB point")
        values = list(struct.unpack_from(order + f"{dims}d", data, offset))
        offset += dims * 8
        return values, offset

    def read_points() -> tuple[list[list[float]], int]:
        nonlocal offset
        if offset + 4 > len(data):
            raise ConversionFailed("truncated WKB point count")
        (count,) = struct.unpack_from(order + "I", data, offset)
        offset += 4
        points = []
        for _ in range(min(count, 1_000_000)):
            point, offset = read_point()
            points.append(point)
        return points, offset

    def read_rings() -> tuple[list[list[list[float]]], int]:
        nonlocal offset
        if offset + 4 > len(data):
            raise ConversionFailed("truncated WKB ring count")
        (count,) = struct.unpack_from(order + "I", data, offset)
        offset += 4
        rings = []
        for _ in range(min(count, 1_000_000)):
            ring, offset = read_points()
            rings.append(ring)
        return rings, offset

    geometry: dict[str, Any] = {"type": _WKB_TYPES[geom_type]}
    if srid is not None:
        geometry["srid"] = srid
    if geom_type == 1:
        point, offset = read_point()
        geometry["coordinates"] = point
    elif geom_type == 2:
        geometry["coordinates"], offset = read_points()
    elif geom_type == 3:
        geometry["coordinates"], offset = read_rings()
    else:
        if offset + 4 > len(data):
            raise ConversionFailed("truncated WKB collection count")
        (count,) = struct.unpack_from(order + "I", data, offset)
        offset += 4
        children = []
        for _ in range(min(count, 1_000_000)):
            child, offset = _read_wkb(data, offset)
            children.append(child)
        geometry["geometries" if geom_type == 7 else "coordinates"] = children
    return geometry, offset


def _write_wkb_geometry(geometry: dict[str, Any], order: str = "<") -> bytes:
    kind = geometry.get("type", "")
    if kind not in _WKB_NAMES:
        raise ConversionFailed(f"unsupported geometry type for WKB: {kind}")
    out = bytearray(bytes([1 if order == "<" else 0]))
    out += struct.pack(order + "I", _WKB_NAMES[kind])
    coords = geometry.get("coordinates", [])

    def pack_point(point: Any) -> None:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            raise ConversionFailed("WKB point requires at least two coordinates")
        out.extend(struct.pack(order + f"{len(point)}d", *[float(v) for v in point]))

    if kind == "Point":
        pack_point(coords)
    elif kind == "LineString":
        out += struct.pack(order + "I", len(coords))
        for point in coords:
            pack_point(point)
    elif kind == "Polygon":
        out += struct.pack(order + "I", len(coords))
        for ring in coords:
            out += struct.pack(order + "I", len(ring))
            for point in ring:
                pack_point(point)
    else:
        items = geometry.get("geometries", []) if kind == "GeometryCollection" else coords
        out += struct.pack(order + "I", len(items))
        for item in items:
            if kind == "GeometryCollection":
                out += _write_wkb_geometry(item, order)
            else:
                out += _write_wkb_geometry({"type": {
                    "MultiPoint": "Point", "MultiLineString": "LineString",
                    "MultiPolygon": "Polygon",
                }[kind], "coordinates": item}, order)
    return bytes(out)


def _wkt_of(geometry: dict[str, Any]) -> str:
    kind = geometry.get("type", "")
    coords = geometry.get("coordinates", [])

    def point_text(point: Any) -> str:
        return " ".join(f"{float(value):g}" for value in point)

    def ring_text(points: Any) -> str:
        return "(" + ", ".join(point_text(p) for p in points) + ")"

    if kind == "Point":
        return f"POINT({point_text(coords)})"
    if kind == "LineString":
        return f"LINESTRING({ring_text(coords)})"
    if kind == "Polygon":
        return f"POLYGON({', '.join(ring_text(r) for r in coords)})"
    if kind == "GeometryCollection":
        inner = ", ".join(_wkt_of(child) for child in geometry.get("geometries", []))
        return f"GEOMETRYCOLLECTION({inner})"
    prefix = kind.upper()
    inner = ", ".join(_wkt_of({"type": {
        "MultiPoint": "Point", "MultiLineString": "LineString",
        "MultiPolygon": "Polygon",
    }[kind], "coordinates": item}) for item in coords)
    return f"{prefix}({inner})"


def _geometry_of_wkt(text: str) -> dict[str, Any]:
    match = re.match(r"^\s*([A-Z]+)\s*(?:\s*EMPTY|\((.*)\))\s*$", text.strip(), re.IGNORECASE | re.DOTALL)
    if not match:
        raise ConversionFailed("invalid WKT geometry")
    kind_name = match.group(1).upper()
    body = match.group(2) or ""
    if kind_name == "POINT":
        return {"type": "Point", "coordinates": [float(v) for v in body.split()]}
    numbers = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", body)

    def pairs() -> list[list[float]]:
        values = [float(v) for v in numbers]
        return [values[i : i + 2] for i in range(0, len(values) - 1, 2)]

    if kind_name == "LINESTRING":
        return {"type": "LineString", "coordinates": pairs()}
    if kind_name == "POLYGON":
        rings = []
        for chunk in re.findall(r"\(([^()]*)\)", body):
            rings.append([[float(v) for v in token.split()] for token in chunk.split(",") if token.strip()])
        return {"type": "Polygon", "coordinates": rings}
    raise ConversionFailed(f"unsupported WKT geometry type for WKB output: {kind_name}")


def _geometry_from_object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConversionFailed("geometry must be a mapping")
    if value.get("type") == "Feature":
        return _geometry_from_object(value.get("geometry"))
    if value.get("type") == "FeatureCollection":
        geometries = [item for item in value.get("features", []) if isinstance(item, dict)]
        return {"type": "GeometryCollection", "geometries": [_geometry_from_object(g) for g in geometries]}
    if "geometry" in value and isinstance(value["geometry"], dict):
        return _geometry_from_object(value["geometry"])
    if value.get("type") in _WKB_NAMES:
        return value
    if isinstance(value.get("document"), dict):
        return _geometry_from_object(value["document"])
    raise ConversionFailed("no geometry found in input")


class WkbConverter(Converter):
    name = "wkb-convert"
    sources = frozenset({"wkb", "geojson", "wkt", "json"})
    targets = frozenset({"wkb"} | _GEO_TARGETS)
    cost = 3
    note = "Decode/encode Well-Known Binary geometries to/from GeoJSON, WKT, JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("wkb", target) for target in _GEO_TARGETS}
        | {(source, "wkb") for source in ("geojson", "wkt", "json")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "wkb":
            geometry, _ = _read_wkb(source.read_bytes())
        elif src == "wkt":
            geometry = _geometry_of_wkt(_report.read_text(source))
        else:
            geometry = _geometry_from_object(_report.read_json(source, src.upper()))
        if dst == "wkb":
            target.write_bytes(_write_wkb_geometry(geometry))
            return
        if dst == "geojson":
            _report.write_text(target, _report.dump_json(geometry))
            return
        if dst == "wkt":
            _report.write_text(target, _wkt_of(geometry) + "\n")
            return
        wkt = _wkt_of(geometry)
        document = {
            "format": "wkb", "geometry": geometry, "wkt": wkt,
            "rows": [{"type": geometry.get("type", ""), "wkt": wkt, "coordinates": geometry.get("coordinates", "")}],
        }
        _report.write_report(target, document, dst, title="Well-Known Binary")


# -- GeoHash ---------------------------------------------------------------

_GEOHASH_ALPHABET = "0123456789bcdefghjkmnpqrstuvwxyz"


def _encode_geohash(lat: float, lon: float, precision: int = 12) -> str:
    precision = max(1, min(12, precision))
    latitude = (-90.0, 90.0)
    longitude = (-180.0, 180.0)
    bits: list[int] = []
    for _ in range(precision * 5):
        if len(bits) % 2 == 0:
            mid = (longitude[0] + longitude[1]) / 2
            if lon >= mid:
                bits.append(1)
                longitude = (mid, longitude[1])
            else:
                bits.append(0)
                longitude = (longitude[0], mid)
        else:
            mid = (latitude[0] + latitude[1]) / 2
            if lat >= mid:
                bits.append(1)
                latitude = (mid, latitude[1])
            else:
                bits.append(0)
                latitude = (latitude[0], mid)
    return "".join(
        _GEOHASH_ALPHABET[int("".join(str(bit) for bit in bits[i : i + 5]).ljust(5, "0"), 2)]
        for i in range(0, len(bits), 5)
    )


def _decode_geohash(code: str) -> tuple[float, float, list[float]]:
    latitude = (-90.0, 90.0)
    longitude = (-180.0, 180.0)
    bits: list[int] = []
    for char in code.lower():
        index = _GEOHASH_ALPHABET.find(char)
        if index < 0:
            raise ConversionFailed(f"invalid GeoHash character: {char}")
        bits.extend((index >> shift) & 1 for shift in range(4, -1, -1))
    for index, bit in enumerate(bits):
        if index % 2 == 0:
            mid = (longitude[0] + longitude[1]) / 2
            longitude = (mid, longitude[1]) if bit else (longitude[0], mid)
        else:
            mid = (latitude[0] + latitude[1]) / 2
            latitude = (mid, latitude[1]) if bit else (latitude[0], mid)
    return (
        (latitude[0] + latitude[1]) / 2,
        (longitude[0] + longitude[1]) / 2,
        [longitude[0], latitude[0], longitude[1], latitude[1]],
    )


def _geohash_points(src: str, text: str) -> list[tuple[float, float]]:
    if src == "geohash":
        code = text.strip().splitlines()[0].strip() if text.strip() else ""
        lat, lon, _ = _decode_geohash(code)
        return [(lat, lon)]
    if src in {"geojson", "json"}:
        value = json.loads(text)
        items = value if isinstance(value, list) else [value]
        points: list[tuple[float, float]] = []

        def collect(geom: Any) -> None:
            if isinstance(geom, dict):
                if geom.get("type") == "FeatureCollection":
                    for feature in geom.get("features", []):
                        collect(feature.get("geometry"))
                elif geom.get("type") == "Feature":
                    collect(geom.get("geometry"))
                elif geom.get("type") == "Point" and isinstance(geom.get("coordinates"), list):
                    coords = geom["coordinates"]
                    if len(coords) >= 2:
                        points.append((float(coords[1]), float(coords[0])))
                elif geom.get("type") == "GeometryCollection":
                    for child in geom.get("geometries", []):
                        collect(child)
                elif isinstance(geom.get("geometry"), dict):
                    collect(geom["geometry"])

        for item in items:
            collect(item)
        if not points and isinstance(value, dict) and "lat" in value and "lon" in value:
            points.append((float(value["lat"]), float(value["lon"])))
        if points:
            return points
        raise ConversionFailed("no Point coordinate found for GeoHash encoding")
    if src == "wkt":
        geometry = _geometry_of_wkt(text)
        if geometry.get("type") != "Point":
            raise ConversionFailed("GeoHash requires a WKT Point")
        coords = geometry["coordinates"]
        return [(float(coords[1]), float(coords[0]))]
    if src in {"csv", "tsv"}:
        delimiter = "\t" if src == "tsv" else ","
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
        points = []
        for row in rows:
            keys = {key.lower(): value for key, value in row.items() if key}
            lat_key = next((k for k in ("lat", "latitude", "y") if k in keys), None)
            lon_key = next((k for k in ("lon", "lng", "longitude", "x") if k in keys), None)
            if lat_key and lon_key:
                points.append((float(keys[lat_key]), float(keys[lon_key])))
        if points:
            return points
    raise ConversionFailed("cannot extract latitude/longitude for GeoHash encoding")


class GeohashConverter(Converter):
    name = "geohash-convert"
    sources = frozenset({"geohash", "geojson", "wkt", "json", "csv", "tsv"})
    targets = frozenset({"geohash"} | _GEO_TARGETS)
    cost = 3
    note = "Convert GeoHash codes to/from GeoJSON, WKT, JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("geohash", target) for target in _GEO_TARGETS}
        | {(source, "geohash") for source in ("geojson", "wkt", "json", "csv", "tsv")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = _report.read_text(source)
        precision = int(ctx.number("precision", 12))
        if "precision" not in ctx.options:
            first_code = ""
            if src == "geohash":
                first_code = text.strip().splitlines()[0].strip() if text.strip() else ""
            elif src in {"geojson", "json"}:
                try:
                    value = json.loads(text)
                    features = value.get("features", []) if isinstance(value, dict) else []
                    if isinstance(features, list) and features and isinstance(features[0], dict):
                        props = features[0].get("properties", {})
                        if isinstance(props, dict) and isinstance(props.get("geohash"), str):
                            first_code = props["geohash"]
                except (ValueError, AttributeError):
                    pass
            if re.fullmatch(r"[0123456789bcdefghjkmnpqrstuvwxyz]{1,12}", first_code):
                precision = len(first_code)
        points = _geohash_points(src, text)
        codes = []
        for lat, lon in points:
            code = _encode_geohash(lat, lon, precision)
            _, _, bbox = _decode_geohash(code)
            codes.append((code, lat, lon, bbox))
        if dst == "geohash":
            _report.write_text(target, "\n".join(code for code, _, _, _ in codes) + "\n")
            return
        rows = [
            {
                "geohash": code, "lat": round(lat, 8), "lon": round(lon, 8),
                "west": bbox[0], "south": bbox[1], "east": bbox[2], "north": bbox[3],
            }
            for code, lat, lon, bbox in codes
        ]
        document = {"format": "geohash", "locations": rows, "rows": rows}
        if dst == "geojson":
            features = [{
                "type": "Feature", "properties": {"geohash": row["geohash"]},
                "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
            } for row in rows]
            _report.write_text(target, _report.dump_json({"type": "FeatureCollection", "features": features}))
            return
        if dst == "wkt":
            _report.write_text(target, "\n".join(f"POINT({row['lon']:g} {row['lat']:g})" for row in rows) + "\n")
            return
        _report.write_report(target, document, dst, title="GeoHash")


# -- Binary glTF -----------------------------------------------------------

def _parse_glb(data: bytes) -> dict[str, Any]:
    if len(data) < 20 or data[:4] != b"glTF":
        raise ConversionFailed("invalid GLB header")
    version, declared_size = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise ConversionFailed(f"unsupported GLB version {version}")
    offset = 12
    gltf: dict[str, Any] = {}
    chunks: list[dict[str, Any]] = []
    while offset + 8 <= len(data):
        size, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        payload = data[offset : offset + size]
        offset += size
        kind = "JSON" if chunk_type == 0x4E4F534A else "BIN" if chunk_type == 0x004E4942 else hex(chunk_type)
        chunks.append({"type": kind, "bytes": len(payload)})
        if chunk_type == 0x4E4F534A:
            try:
                gltf = json.loads(payload.decode("utf-8").rstrip("\x00 "))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ConversionFailed(f"invalid GLB JSON chunk: {exc}") from exc
    rows: list[dict[str, Any]] = []
    for section in ("nodes", "meshes", "materials", "accessors", "bufferViews", "buffers", "images"):
        for index, item in enumerate(gltf.get(section, [])):
            if isinstance(item, dict):
                rows.append({"section": section, "index": index, "name": item.get("name", ""), "detail": json.dumps(item, ensure_ascii=False)})
    return {
        "format": "glb", "version": version, "declared_size": declared_size,
        "asset": gltf.get("asset", {}), "chunks": chunks, "gltf": gltf, "rows": rows,
    }


class GlbConverter(Converter):
    name = "glb-convert"
    sources = frozenset({"glb"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Inspect binary glTF 2.0 headers, chunks, nodes, meshes and materials as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("glb", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_glb(source.read_bytes())
        _report.write_report(target, document, ctx.target_ext(target), title="Binary glTF 2.0")


# -- Python pickle opcodes (disassembly only; never unpickled) -------------

class PickleConverter(Converter):
    name = "pickle-convert"
    sources = frozenset({"pickle"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Disassemble Python pickle opcodes with pickletools (never executes the pickle) into JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("pickle", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        data = source.read_bytes()
        header = data[1] if data.startswith(b"\x80") and len(data) > 1 else 0
        protocol = header if header in {2, 3, 4, 5} else 0
        rows: list[dict[str, Any]] = []
        try:
            for index, (opcode, arg, pos) in enumerate(pickletools.genops(data), 1):
                rows.append({
                    "index": index, "pos": pos, "opcode": opcode.name,
                    "arg": "" if arg is None else str(arg), "code": opcode.code,
                })
        except (ValueError, IndexError, KeyError, struct.error) as exc:
            raise ConversionFailed(f"invalid pickle stream: {exc}") from exc
        document = {"format": "pickle", "protocol": protocol, "opcodes": rows, "rows": rows}
        _report.write_report(target, document, ctx.target_ext(target), title="Python Pickle Opcodes")


# -- X11 PCF bitmap font ---------------------------------------------------

_PCF_PROPERTIES = 1


def _parse_pcf(data: bytes) -> dict[str, Any]:
    if len(data) < 36:
        raise ConversionFailed("truncated X11 PCF font")
    order = "<" if data[:4] == b"pcf\x01" else ">" if data[:4] == b"\x01fcp" else ""
    if not order:
        raise ConversionFailed("invalid X11 PCF magic")
    header_size, table_size, toc_offset, _ = struct.unpack_from(order + "IIII", data, 4)
    if header_size < 20 or toc_offset < 20 or table_size < 16:
        raise ConversionFailed("invalid X11 PCF header")
    tables: list[dict[str, Any]] = []
    properties: dict[str, str] = {}
    index = toc_offset
    while index + table_size <= len(data):
        table_type, fmt, size, offset = struct.unpack_from(order + "IIII", data, index)
        if not table_type:
            break
        tables.append({"type": table_type, "format": fmt, "size": size, "offset": offset})
        if table_type == _PCF_PROPERTIES and offset + 8 <= len(data):
            prop_format, count = struct.unpack_from(order + "II", data, offset)
            if prop_format == 1 and 0 < count < 10000 and offset + 8 + 9 * count + 4 <= len(data):
                string_size = struct.unpack_from(order + "I", data, offset + 8 + 9 * count)[0]
                strings_start = offset + 8 + 9 * count + 4
                strings = data[strings_start : strings_start + string_size]
                for prop_index in range(count):
                    entry = offset + 8 + 9 * prop_index
                    name_off, value_off, is_string = struct.unpack_from(order + "iiB", data, entry)

                    def read_cstr(start: int) -> str:
                        if start < 0 or start >= len(strings):
                            return ""
                        end = strings.find(b"\x00", start)
                        return strings[start : end if end >= 0 else len(strings)].decode("utf-8", errors="replace")

                    name = read_cstr(name_off)
                    if name:
                        properties[name] = read_cstr(value_off) if is_string else str(value_off)
        index += table_size
    rows = [{"kind": "property", "name": name, "value": value} for name, value in properties.items()]
    rows += [{"kind": "table", "name": f"table_type_{t['type']}", "value": f"size={t['size']} format={t['format']}"} for t in tables]
    return {"format": "pcf", "header_size": header_size, "table_size": table_size, "properties": properties, "tables": tables, "rows": rows}


class PcfConverter(Converter):
    name = "pcf-convert"
    sources = frozenset({"pcf"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Extract X11 PCF bitmap font properties and table directory as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("pcf", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_pcf(source.read_bytes())
        _report.write_report(target, document, ctx.target_ext(target), title="X11 PCF Font")


# -- WOFF2 header ----------------------------------------------------------

def _parse_woff2(data: bytes) -> dict[str, Any]:
    if len(data) < 48 or data[:4] != b"wOF2":
        raise ConversionFailed("invalid WOFF2 header")
    (
        flavor, length, num_tables, reserved, total_sfnt_size,
        total_compressed_size, major_version, minor_version,
        meta_offset, meta_length, meta_orig_length,
        priv_offset, priv_length,
    ) = struct.unpack_from(">IIHHIIHHIIIII", data, 4)
    fields = {
        "flavor": hex(flavor), "length": length, "numTables": num_tables,
        "reserved": reserved, "totalSfntSize": total_sfnt_size,
        "totalCompressedSize": total_compressed_size,
        "majorVersion": major_version, "minorVersion": minor_version,
        "metaOffset": meta_offset, "metaLength": meta_length,
        "metaOrigLength": meta_orig_length, "privOffset": priv_offset,
        "privLength": priv_length,
    }
    rows = [{"field": key, "value": value} for key, value in fields.items()]
    return {"format": "woff2", "header": fields, "rows": rows}


class Woff2Converter(Converter):
    name = "woff2-convert"
    sources = frozenset({"woff2"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Inspect WOFF2 font header fields as JSON, CSV, TSV, Markdown or text (input only; table data is not decompressed)"
    pairs = frozenset(("woff2", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_woff2(source.read_bytes())
        _report.write_report(target, document, ctx.target_ext(target), title="WOFF2 Font")


register(WkbConverter())
register(GeohashConverter())
register(GlbConverter())
register(PickleConverter())
register(PcfConverter())
register(Woff2Converter())
