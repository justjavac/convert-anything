"""Structured formats from GIS tools, web feeds and developer toolchains.

Covers KML/GeoJSON/WKT (map data), RSS/Atom/sitemap (feeds and site indexes),
HAR/JUnit (browser and CI reports), Graphviz DOT and dotenv configuration.
Every converter declares explicit ``pairs`` so the router never advertises a
direction that is not implemented. All parsing uses the Python standard
library; malformed input raises ConversionFailed instead of producing a file
with the right suffix and invalid content.
"""

from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("features", "items", "entries", "rows", "results", "tests"):
            if isinstance(value.get(key), list):
                return [row for row in value[key] if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


def _delimited(rows: list[dict[str, Any]], delimiter: str = ",") -> str:
    import csv
    import io

    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields or ["value"], delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields or ["value"]})
    return buffer.getvalue().replace("\r\n", "\n")


def _from_delimited(text: str, delimiter: str = ",") -> list[dict[str, str]]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


# -- geometry helpers ----------------------------------------------------


def _coord_pairs(value: Any) -> list[tuple[float, float]]:
    """Flatten nested GeoJSON coordinates into (lon, lat) pairs."""
    if not isinstance(value, (list, tuple)):
        return []
    if len(value) >= 2 and all(isinstance(v, (int, float)) for v in value[:2]):
        return [(float(value[0]), float(value[1]))]
    result: list[tuple[float, float]] = []
    for item in value:
        result.extend(_coord_pairs(item))
    return result


def _geom_wkt(geometry: dict[str, Any]) -> tuple[str, tuple[float, float] | None]:
    kind = _stringify(geometry.get("type")).upper()
    pairs = _coord_pairs(geometry.get("coordinates"))
    if not pairs:
        return "", None
    body = ", ".join(f"{lon} {lat}" for lon, lat in pairs)
    if kind == "POINT":
        return f"POINT ({body})", pairs[0]
    if kind == "LINESTRING":
        return f"LINESTRING ({body})", pairs[0]
    if kind == "POLYGON":
        return f"POLYGON (({body}))", pairs[0]
    if kind == "MULTIPOINT":
        return "MULTIPOINT (" + ", ".join(f"({lon} {lat})" for lon, lat in pairs) + ")", pairs[0]
    return f"{kind} ({body})", pairs[0]


def _row_point(row: dict[str, Any]) -> tuple[float, float] | None:
    try:
        if row.get("lat") not in (None, "") and row.get("lon") not in (None, ""):
            return float(row["lon"]), float(row["lat"])
    except (TypeError, ValueError):
        pass
    value = _stringify(row.get("wkt") or row.get("geometry"))
    match = re.search(
        r"\(\s*([-+]?\d+(?:\.\d+)?)[ ,]+([-+]?\d+(?:\.\d+)?)", value
    )
    if match:
        return float(match.group(1)), float(match.group(2))
    return None


def _geojson_object(rows: list[dict[str, Any]]) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for row in rows:
        point = _row_point(row)
        if point is None:
            continue
        properties = {
            key: value
            for key, value in row.items()
            if key not in {"lat", "lon", "wkt", "geometry"}
        }
        features.append(
            {
                "type": "Feature",
                "properties": properties,
                "geometry": {"type": "Point", "coordinates": [point[0], point[1]]},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _geojson_rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and value.get("type") == "FeatureCollection":
        source = value.get("features", [])
    else:
        source = [value]
    rows: list[dict[str, Any]] = []
    for feature in source:
        if not isinstance(feature, dict):
            continue
        row = dict(feature.get("properties") or {})
        geometry = feature.get("geometry") or feature
        if isinstance(geometry, dict):
            wkt, point = _geom_wkt(geometry)
            if wkt:
                row["geometry"] = _stringify(geometry.get("type"))
                row["wkt"] = wkt
                if point:
                    row["lon"], row["lat"] = point
        rows.append(row)
    return rows


_WKT_SHAPES = (
    "POINT", "LINESTRING", "POLYGON", "MULTIPOINT",
    "MULTILINESTRING", "MULTIPOLYGON", "GEOMETRYCOLLECTION",
)


def _wkt_rows(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in text.replace("\r\n", "\n").splitlines():
        value = line.strip()
        if not value:
            continue
        value = re.sub(r"^SRID=\d+;", "", value, flags=re.IGNORECASE)
        upper = value.upper()
        kind = next((shape for shape in _WKT_SHAPES if upper.startswith(shape)), None)
        if kind is None:
            raise ConversionFailed(f"Unsupported WKT geometry: {value[:40]}")
        numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", value)
        floats = [float(number) for number in numbers]
        if len(floats) < 2:
            raise ConversionFailed(f"WKT geometry has no coordinates: {value[:40]}")
        rows.append(
            {
                "geometry": kind,
                "wkt": value,
                "lon": floats[0],
                "lat": floats[1],
            }
        )
    return rows


# -- KML -----------------------------------------------------------------


def _kml_rows(text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"Invalid KML XML: {exc}") from exc
    rows: list[dict[str, Any]] = []
    for element in root.iter():
        if _local(element.tag) != "placemark":
            continue
        row: dict[str, Any] = {}
        for child in element.iter():
            tag = _local(child.tag)
            if tag in {"name", "description"} and child.text:
                row[tag] = child.text.strip()
            elif tag == "coordinates" and child.text:
                points = []
                for token in child.text.split():
                    parts = token.split(",")
                    if len(parts) >= 2:
                        try:
                            points.append((float(parts[0]), float(parts[1])))
                        except ValueError:
                            continue
                if points:
                    row["lon"], row["lat"] = points[0]
                    row["wkt"] = f"POINT ({points[0][0]} {points[0][1]})"
        if row:
            rows.append(row)
    return rows


def _kml_text(rows: list[dict[str, Any]]) -> str:
    ns = "http://www.opengis.net/kml/2.2"
    ET.register_namespace("", ns)
    root = ET.Element("{%s}kml" % ns)
    document = ET.SubElement(root, "{%s}Document" % ns)
    for row in rows:
        point = _row_point(row)
        if point is None:
            continue
        placemark = ET.SubElement(document, "{%s}Placemark" % ns)
        for key in ("name", "description"):
            if row.get(key):
                ET.SubElement(placemark, "{%s}%s" % (ns, key)).text = _stringify(row[key])
        geometry = ET.SubElement(placemark, "{%s}Point" % ns)
        ET.SubElement(geometry, "{%s}coordinates" % ns).text = f"{point[0]},{point[1]},0"
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class KmlConverter(Converter):
    name = "kml-convert"
    sources = frozenset({"kml", "json", "csv", "geojson"})
    targets = frozenset({"kml", "json", "csv", "geojson"})
    pairs = frozenset(
        {
            ("kml", "json"), ("kml", "csv"), ("kml", "geojson"),
            ("json", "kml"), ("csv", "kml"), ("geojson", "kml"),
        }
    )
    cost = 3
    note = "Convert Google Earth KML placemarks to/from JSON, CSV, GeoJSON and WKT-backed rows"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "kml":
            rows = _kml_rows(_read_text(source))
        elif src == "geojson":
            rows = _geojson_rows(json.loads(_read_text(source)))
        elif src == "json":
            rows = _rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source))
        if dst == "kml":
            _write_text(target, _kml_text(rows))
        elif dst == "geojson":
            _write_text(target, json.dumps(_geojson_object(rows), ensure_ascii=False, indent=2))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


class GeoJsonConverter(Converter):
    name = "geojson-convert"
    sources = frozenset({"geojson", "json", "csv", "wkt"})
    targets = frozenset({"geojson", "json", "csv", "wkt"})
    pairs = frozenset(
        {
            ("geojson", "json"), ("geojson", "csv"), ("geojson", "wkt"),
            ("json", "geojson"), ("csv", "geojson"), ("wkt", "geojson"),
        }
    )
    cost = 3
    note = "Convert GeoJSON features to/from JSON, CSV and WKT geometries"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "geojson":
            rows = _geojson_rows(json.loads(_read_text(source)))
        elif src == "wkt":
            rows = _wkt_rows(_read_text(source))
        elif src == "json":
            rows = _rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source))
        if dst == "geojson":
            _write_text(target, json.dumps(_geojson_object(rows), ensure_ascii=False, indent=2))
        elif dst == "wkt":
            lines = []
            for row in rows:
                point = _row_point(row)
                if point is not None and not row.get("wkt"):
                    lines.append(f"POINT ({point[0]} {point[1]})")
                elif row.get("wkt"):
                    lines.append(_stringify(row["wkt"]))
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


class WktConverter(Converter):
    name = "wkt-convert"
    sources = frozenset({"wkt", "json", "csv"})
    targets = frozenset({"wkt", "json", "csv"})
    pairs = frozenset(
        {
            ("wkt", "json"), ("wkt", "csv"),
            ("json", "wkt"), ("csv", "wkt"),
        }
    )
    cost = 3
    note = "Parse OGC Well-Known Text geometries to JSON/CSV and build WKT from coordinates"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "wkt":
            rows = _wkt_rows(_read_text(source))
        elif src == "json":
            rows = _rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source))
        if dst == "wkt":
            lines = []
            for row in rows:
                if row.get("wkt"):
                    lines.append(_stringify(row["wkt"]))
                    continue
                point = _row_point(row)
                if point:
                    lines.append(f"POINT ({point[0]} {point[1]})")
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


# -- feeds and site indexes ---------------------------------------------


def _strip_markup(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _feed_rows(text: str, fmt: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"Invalid {fmt.upper()} XML: {exc}") from exc
    wanted = "entry" if fmt == "atom" else "item"
    rows: list[dict[str, Any]] = []
    for element in root.iter():
        if _local(element.tag) != wanted:
            continue
        row: dict[str, Any] = {}
        for child in element:
            tag = _local(child.tag)
            if tag in {"title", "description", "summary", "published", "updated", "pubdate", "date", "id"}:
                row[tag] = _strip_markup(child.text or "")
            elif tag == "link":
                href = child.get("href")
                link = href or (child.text or "").strip()
                if link:
                    row["link"] = link
        if row:
            rows.append(row)
    return rows


class FeedConverter(Converter):
    name = "feed-convert"
    sources = frozenset({"rss", "atom"})
    targets = frozenset({"json", "csv", "md"})
    pairs = frozenset(
        (source, target)
        for source in ("rss", "atom")
        for target in ("json", "csv", "md")
    )
    cost = 3
    note = "Extract RSS/Atom entries to JSON, CSV or Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _feed_rows(_read_text(source), ctx.source_ext(source))
        if ctx.target_ext(target) == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))
        elif ctx.target_ext(target) == "csv":
            _write_text(target, _delimited(rows))
        else:
            lines = []
            for row in rows:
                title = row.get("title") or "(untitled)"
                link = row.get("link") or ""
                lines.append(f"- [{_stringify(title)}]({link})" if link else f"- {_stringify(title)}")
                summary = row.get("description") or row.get("summary") or ""
                if summary:
                    lines.append(f"  {_stringify(summary)}")
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))


class SitemapConverter(Converter):
    name = "sitemap-convert"
    sources = frozenset({"sitemap"})
    targets = frozenset({"json", "csv", "txt"})
    pairs = frozenset(
        {("sitemap", "json"), ("sitemap", "csv"), ("sitemap", "txt")}
    )
    cost = 3
    note = "Extract XML sitemap URLs, modification dates and priorities"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            root = ET.fromstring(_read_text(source))
        except ET.ParseError as exc:
            raise ConversionFailed(f"Invalid sitemap XML: {exc}") from exc
        rows: list[dict[str, Any]] = []
        for element in root.iter():
            if _local(element.tag) != "url":
                continue
            row: dict[str, Any] = {}
            for child in element:
                value = (child.text or "").strip()
                if value:
                    row[_local(child.tag)] = value
            if row:
                rows.append(row)
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            _write_text(target, "\n".join(_stringify(row.get("loc", "")) for row in rows))


# -- developer toolchains ------------------------------------------------


class HarConverter(Converter):
    name = "har-convert"
    sources = frozenset({"har"})
    targets = frozenset({"json", "csv", "md"})
    pairs = frozenset(
        {("har", "json"), ("har", "csv"), ("har", "md")}
    )
    cost = 3
    note = "Summarize HTTP Archive entries from browser developer tools"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            document = json.loads(_read_text(source))
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"Invalid HAR JSON: {exc}") from exc
        log = document.get("log") if isinstance(document, dict) else None
        if not isinstance(log, dict):
            raise ConversionFailed("HAR file has no top-level 'log' object")
        entries = log.get("entries", [])
        if not isinstance(entries, list):
            raise ConversionFailed("HAR log.entries is not a list")
        rows = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            request = entry.get("request") or {}
            response = entry.get("response") or {}
            rows.append(
                {
                    "started": entry.get("startedDateTime", ""),
                    "method": request.get("method", ""),
                    "url": request.get("url", ""),
                    "status": response.get("status", ""),
                    "mime": (response.get("content") or {}).get("mimeType", ""),
                    "time_ms": entry.get("time", ""),
                }
            )
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            lines = [
                f"- `{row['method']}` {row['status']} {row['url']} ({row['time_ms']} ms)"
                for row in rows
            ]
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))


class JUnitConverter(Converter):
    name = "junit-convert"
    sources = frozenset({"junit"})
    targets = frozenset({"json", "csv", "md"})
    pairs = frozenset(
        {("junit", "json"), ("junit", "csv"), ("junit", "md")}
    )
    cost = 3
    note = "Extract JUnit XML test results to JSON, CSV or Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            root = ET.fromstring(_read_text(source))
        except ET.ParseError as exc:
            raise ConversionFailed(f"Invalid JUnit XML: {exc}") from exc
        rows: list[dict[str, Any]] = []
        for element in root.iter():
            if _local(element.tag) != "testcase":
                continue
            status = "passed"
            for child in element:
                tag = _local(child.tag)
                if tag in {"failure", "error", "skipped"}:
                    status = tag
                    break
            row = dict(element.attrib)
            row["status"] = status
            rows.append(row)
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            lines = [
                f"- **{_stringify(row.get('status', '')).upper()}** "
                f"{_stringify(row.get('classname', ''))}::{_stringify(row.get('name', ''))}"
                for row in rows
            ]
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))


_DOT_ID = r'("[^"]+"|[A-Za-z_][\w]*)'
_DOT_EDGE = re.compile(_DOT_ID + r"\s*->\s*" + _DOT_ID)
_DOT_NODE = re.compile(_DOT_ID + r"\s*\[([^\]]*)\]")
_DOT_LABEL = re.compile(r'label\s*=\s*"([^"]*)"')


def _dot_id(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('\\"', '"')
    return value


def _dot_rows(text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for match in _DOT_EDGE.finditer(text):
        rows.append(
            {
                "kind": "edge",
                "from": _dot_id(match.group(1)),
                "to": _dot_id(match.group(2)),
                "label": "",
            }
        )
    for match in _DOT_NODE.finditer(text):
        label = _DOT_LABEL.search(match.group(2))
        rows.append(
            {
                "kind": "node",
                "from": _dot_id(match.group(1)),
                "to": "",
                "label": label.group(1) if label else "",
            }
        )
    return rows


def _dot_text(rows: list[dict[str, Any]]) -> str:
    lines = ["digraph convert_anything {"]
    for row in rows:
        if row.get("kind") == "edge" and row.get("from") and row.get("to"):
            lines.append(f'  "{_stringify(row["from"])}" -> "{_stringify(row["to"])}";')
        elif row.get("from"):
            label = _stringify(row.get("label", ""))
            suffix = f' [label="{label}"]' if label else ""
            lines.append(f'  "{_stringify(row["from"])}"{suffix};')
    lines.append("}")
    return "\n".join(lines) + "\n"


class DotConverter(Converter):
    name = "dot-convert"
    sources = frozenset({"dot", "json", "csv"})
    targets = frozenset({"dot", "json", "csv"})
    pairs = frozenset(
        {
            ("dot", "json"), ("dot", "csv"),
            ("json", "dot"), ("csv", "dot"),
        }
    )
    cost = 3
    note = "Extract Graphviz DOT nodes and edges to JSON/CSV and rebuild a graph from them"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dot":
            rows = _dot_rows(_read_text(source))
        elif src == "json":
            document = json.loads(_read_text(source))
            rows = _rows(document.get("edges", [])) + _rows(document.get("nodes", [])) if isinstance(document, dict) else _rows(document)
        else:
            rows = _from_delimited(_read_text(source))
        if dst == "dot":
            _write_text(target, _dot_text(rows))
        elif dst == "csv":
            _write_text(target, _delimited(rows))
        else:
            _write_text(
                target,
                json.dumps(
                    {
                        "nodes": [row for row in rows if row.get("kind") == "node"],
                        "edges": [row for row in rows if row.get("kind") == "edge"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )


def _dotenv_rows(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in text.replace("\r\n", "\n").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            result[key] = value.replace("\\n", "\n")
    return result


def _dotenv_text(data: Any) -> str:
    values = data if isinstance(data, dict) else {"value": _stringify(data)}
    lines = []
    for key, value in values.items():
        safe = _stringify(value).replace("\\", "\\\\").replace("\n", "\\n")
        if any(char in safe for char in " #\"'"):
            safe = '"' + safe.replace('"', '\\"') + '"'
        lines.append(f"{key}={safe}")
    return "\n".join(lines) + "\n"


class DotenvConverter(Converter):
    name = "dotenv-convert"
    sources = frozenset({"dotenv", "json", "yaml", "ini"})
    targets = frozenset({"dotenv", "json", "yaml", "ini"})
    pairs = frozenset(
        {
            ("dotenv", "json"), ("json", "dotenv"),
            ("dotenv", "yaml"), ("yaml", "dotenv"),
            ("dotenv", "ini"), ("ini", "dotenv"),
        }
    )
    cost = 3
    note = "Convert .env configuration to/from JSON, YAML and INI"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import obj_to_yaml, yaml_to_obj

        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dotenv":
            data: Any = _dotenv_rows(_read_text(source))
        elif src == "ini":
            import configparser

            parser = configparser.ConfigParser()
            parser.read_string(_read_text(source))
            data = {section: dict(parser[section]) for section in parser.sections()}
        elif src == "yaml":
            data = yaml_to_obj(_read_text(source))
        else:
            data = json.loads(_read_text(source))
        if dst == "dotenv":
            _write_text(target, _dotenv_text(data))
        elif dst == "ini":
            import configparser

            parser = configparser.ConfigParser()
            # A flat dotenv mapping is a single section, not a set of sections.
            sections = data if isinstance(data, dict) else {}
            if sections and all(not isinstance(value, dict) for value in sections.values()):
                sections = {"default": sections}
            for section, values in (sections or {"default": data}).items():
                parser[str(section)] = {
                    str(key): _stringify(value)
                    for key, value in (values if isinstance(values, dict) else {}).items()
                }
            import io

            buffer = io.StringIO()
            parser.write(buffer)
            _write_text(target, buffer.getvalue())
        elif dst == "yaml":
            _write_text(target, obj_to_yaml(data))
        else:
            _write_text(target, json.dumps(data, ensure_ascii=False, indent=2))


for _converter in (
    KmlConverter(),
    GeoJsonConverter(),
    WktConverter(),
    FeedConverter(),
    SitemapConverter(),
    HarConverter(),
    JUnitConverter(),
    DotConverter(),
    DotenvConverter(),
):
    register(_converter)
