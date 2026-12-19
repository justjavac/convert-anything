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

_MAX_ROWS = 500_000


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


# -- OpenStreetMap XML ---------------------------------------------------

def _osm_tags(element: ET.Element) -> dict[str, str]:
    tags: dict[str, str] = {}
    for child in element:
        if _local(child.tag) == "tag" and "k" in child.attrib:
            tags[child.attrib["k"]] = child.attrib.get("v", "")
    return tags


def _parse_osm(text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid OSM XML: {exc}") from exc
    if _local(root.tag) != "osm":
        raise ConversionFailed("XML document is not an OSM <osm> root")
    elements: list[dict[str, Any]] = []
    for child in root:
        kind = _local(child.tag)
        if kind == "node":
            try:
                node_id = child.attrib.get("id", "")
                lat = float(child.attrib["lat"])
                lon = float(child.attrib["lon"])
            except (KeyError, ValueError) as exc:
                raise ConversionFailed("OSM node is missing valid id/lat/lon") from exc
            elements.append({"type": "node", "id": node_id, "lat": lat, "lon": lon, "tags": _osm_tags(child)})
        elif kind == "way":
            way_id = child.attrib.get("id", "")
            refs = [
                nd.attrib.get("ref", "")
                for nd in child
                if _local(nd.tag) == "nd" and "ref" in nd.attrib
            ]
            elements.append({"type": "way", "id": way_id, "nodes": refs, "tags": _osm_tags(child)})
        elif kind == "relation":
            relation_id = child.attrib.get("id", "")
            members = [
                {
                    "type": member.attrib.get("type", ""),
                    "ref": member.attrib.get("ref", ""),
                    "role": member.attrib.get("role", ""),
                }
                for member in child
                if _local(member.tag) == "member"
            ]
            elements.append({
                "type": "relation", "id": relation_id,
                "members": members, "tags": _osm_tags(child),
            })
        if len(elements) > 200_000:
            raise ConversionFailed("OSM element limit exceeded")
    if not elements:
        raise ConversionFailed("no OSM elements found")
    return elements


def _osm_node_index(elements: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    index: dict[str, tuple[float, float]] = {}
    for element in elements:
        if element.get("type") == "node":
            try:
                index[str(element.get("id", ""))] = (float(element["lat"]), float(element["lon"]))
            except (KeyError, ValueError, TypeError):
                continue
    return index


def _osm_to_geojson(elements: list[dict[str, Any]]) -> dict[str, Any]:
    nodes = _osm_node_index(elements)
    features: list[dict[str, Any]] = []
    for element in elements:
        kind = element.get("type")
        properties = {str(key): _stringify(value) for key, value in element.get("tags", {}).items()}
        properties["@id"] = _stringify(element.get("id", ""))
        properties["@type"] = kind
        if kind == "node":
            try:
                lon, lat = float(element["lon"]), float(element["lat"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ConversionFailed("OSM node has invalid coordinates") from exc
            geometry = {"type": "Point", "coordinates": [lon, lat]}
        elif kind == "way":
            coordinates = []
            for ref in element.get("nodes", []):
                point = nodes.get(str(ref))
                if point is not None:
                    coordinates.append([point[1], point[0]])
            if len(coordinates) < 2:
                continue
            geometry = {"type": "LineString", "coordinates": coordinates}
        else:
            continue
        features.append({"type": "Feature", "properties": properties, "geometry": geometry})
    if not features:
        raise ConversionFailed("OSM data has no point or way geometry")
    return {"type": "FeatureCollection", "features": features}


def _osm_rows(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for element in elements:
        kind = element.get("type", "node")
        tags = element.get("tags", {})
        name = tags.get("name", "") if isinstance(tags, dict) else ""
        row: dict[str, Any] = {
            "type": kind,
            "id": element.get("id", ""),
            "name": name,
            "lat": element.get("lat", "") if kind == "node" else "",
            "lon": element.get("lon", "") if kind == "node" else "",
            "nodes": element.get("nodes", []) if kind == "way" else "",
            "members": element.get("members", []) if kind == "relation" else "",
            "tags": tags if isinstance(tags, dict) else {},
        }
        rows.append(row)
    return rows


def _json_list(value: Any, label: str) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    text = str(value).strip()
    if text.startswith("["):
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid {label} JSON: {exc}") from exc
        if isinstance(loaded, list):
            return loaded
    return text.split()


def _osm_elements_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    elements: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        kind = _stringify(row.get("type", "node")).strip().lower() or "node"
        element_id = _stringify(row.get("id", "")).strip() or str(index + 1)
        raw_tags = row.get("tags", "")
        tags: dict[str, str] = {}
        if isinstance(raw_tags, dict):
            tags = {str(key): _stringify(value) for key, value in raw_tags.items()}
        elif _stringify(raw_tags).strip().startswith("{"):
            try:
                loaded = json.loads(_stringify(raw_tags))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid OSM tags JSON: {exc}") from exc
            if isinstance(loaded, dict):
                tags = {str(key): _stringify(value) for key, value in loaded.items()}
        if not tags and _stringify(row.get("name", "")).strip():
            tags["name"] = _stringify(row.get("name", "")).strip()
        if kind == "node":
            try:
                lat = float(row.get("lat", ""))
                lon = float(row.get("lon", ""))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("OSM node row requires numeric lat and lon") from exc
            elements.append({"type": "node", "id": element_id, "lat": lat, "lon": lon, "tags": tags})
        elif kind == "way":
            nodes = [str(ref) for ref in _json_list(row.get("nodes", []), "nodes")]
            if not nodes:
                raise ConversionFailed("OSM way row requires node references")
            elements.append({"type": "way", "id": element_id, "nodes": nodes, "tags": tags})
        elif kind == "relation":
            members = []
            for raw in _json_list(row.get("members", []), "members"):
                if isinstance(raw, dict):
                    members.append({
                        "type": _stringify(raw.get("type", "")),
                        "ref": _stringify(raw.get("ref", "")),
                        "role": _stringify(raw.get("role", "")),
                    })
            elements.append({"type": "relation", "id": element_id, "members": members, "tags": tags})
        else:
            raise ConversionFailed(f"unsupported OSM element type: {kind!r}")
    if not elements:
        raise ConversionFailed("no OSM elements to write")
    return elements


def _osm_elements_from_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        for key in ("elements", "items", "rows", "records"):
            if isinstance(value.get(key), list):
                value = value[key]
                break
        else:
            value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("OSM JSON must be a list of elements")
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ConversionFailed("OSM element must be an object")
        kind = _stringify(item.get("type", "node")).strip().lower()
        if kind == "node":
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ConversionFailed("OSM node requires numeric lat and lon") from exc
            raw_tags = item.get("tags", {})
            tags = {str(key): _stringify(val) for key, val in raw_tags.items()} if isinstance(raw_tags, dict) else {}
            rows.append({"type": "node", "id": _stringify(item.get("id", index + 1)), "lat": lat, "lon": lon, "tags": tags})
        elif kind == "way":
            nodes = [str(ref) for ref in item.get("nodes", [])] if isinstance(item.get("nodes", []), list) else []
            if not nodes:
                raise ConversionFailed("OSM way requires a nodes list")
            raw_tags = item.get("tags", {})
            tags = {str(key): _stringify(val) for key, val in raw_tags.items()} if isinstance(raw_tags, dict) else {}
            rows.append({"type": "way", "id": _stringify(item.get("id", index + 1)), "nodes": nodes, "tags": tags})
        elif kind == "relation":
            members = item.get("members", [])
            if not isinstance(members, list):
                raise ConversionFailed("OSM relation members must be a list")
            raw_tags = item.get("tags", {})
            tags = {str(key): _stringify(val) for key, val in raw_tags.items()} if isinstance(raw_tags, dict) else {}
            rows.append({"type": "relation", "id": _stringify(item.get("id", index + 1)), "members": members, "tags": tags})
        else:
            raise ConversionFailed(f"unsupported OSM element type: {kind!r}")
    if not rows:
        raise ConversionFailed("no OSM elements found")
    return rows


def _osm_from_geojson(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        raise ConversionFailed("GeoJSON must be an object")
    kind = str(value.get("type", ""))
    if kind == "FeatureCollection":
        features = value.get("features")
        if not isinstance(features, list):
            raise ConversionFailed("GeoJSON FeatureCollection requires features")
    elif kind == "Feature":
        features = [value]
    else:
        raise ConversionFailed("GeoJSON input must be a Feature or FeatureCollection")
    elements: list[dict[str, Any]] = []
    next_id = 1

    def new_node(lon: float, lat: float, tags: dict[str, str]) -> str:
        nonlocal next_id
        node_id = str(next_id)
        next_id += 1
        elements.append({"type": "node", "id": node_id, "lat": lat, "lon": lon, "tags": tags})
        return node_id

    def coordinates(value: Any) -> list[tuple[float, float]]:
        if not isinstance(value, list):
            raise ConversionFailed("GeoJSON coordinates must be a list")
        result: list[tuple[float, float]] = []
        if len(value) >= 2 and all(isinstance(item, (int, float)) for item in value[:2]):
            return [(float(value[0]), float(value[1]))]
        for item in value:
            result.extend(coordinates(item))
        return result

    for feature in features:
        if not isinstance(feature, dict):
            raise ConversionFailed("GeoJSON feature must be an object")
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict):
            continue
        props = feature.get("properties", {})
        tags = {
            str(key): _stringify(val)
            for key, val in (props.items() if isinstance(props, dict) else [])
            if not str(key).startswith("@")
        }
        geom_type = str(geometry.get("type", ""))
        raw_coords = geometry.get("coordinates")
        if geom_type == "Point":
            pairs = coordinates(raw_coords)
            if not pairs:
                raise ConversionFailed("GeoJSON Point has no coordinates")
            lon, lat = pairs[0]
            new_node(lon, lat, tags)
        elif geom_type == "MultiPoint":
            for lon, lat in coordinates(raw_coords):
                new_node(lon, lat, tags)
        elif geom_type in {"LineString", "Polygon"}:
            lines = [coordinates(raw_coords)] if geom_type == "LineString" else [coordinates(ring) for ring in raw_coords]
            for pairs in lines:
                if len(pairs) < 2:
                    raise ConversionFailed(f"GeoJSON {geom_type} requires at least two coordinates")
                refs = [new_node(lon, lat, {}) for lon, lat in pairs]
                elements.append({"type": "way", "id": str(next_id), "nodes": refs, "tags": tags})
                next_id += 1
        elif geom_type in {"MultiLineString", "MultiPolygon"}:
            groups = raw_coords if isinstance(raw_coords, list) else []
            for group in groups:
                lines = [coordinates(group)] if geom_type == "MultiLineString" else [coordinates(ring) for ring in group]
                for pairs in lines:
                    if len(pairs) < 2:
                        raise ConversionFailed(f"GeoJSON {geom_type} requires at least two coordinates")
                    refs = [new_node(lon, lat, {}) for lon, lat in pairs]
                    elements.append({"type": "way", "id": str(next_id), "nodes": refs, "tags": tags})
                    next_id += 1
        else:
            raise ConversionFailed(f"unsupported GeoJSON geometry type: {geom_type!r}")
    if not elements:
        raise ConversionFailed("GeoJSON contains no convertible geometry")
    return elements


def _write_osm(elements: list[dict[str, Any]]) -> str:
    root = ET.Element("osm", {"version": "0.6", "generator": "convert-anything"})
    for element in elements:
        kind = element.get("type")
        tags = element.get("tags", {})
        if not isinstance(tags, dict):
            raise ConversionFailed("OSM tags must be an object")
        if kind == "node":
            try:
                lat = float(element["lat"])
                lon = float(element["lon"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ConversionFailed("OSM node requires numeric lat and lon") from exc
            node = ET.SubElement(root, "node", {
                "id": _stringify(element.get("id", "")),
                "lat": format(lat, ".7f"),
                "lon": format(lon, ".7f"),
                "version": "1",
            })
            for key, value in tags.items():
                ET.SubElement(node, "tag", {"k": _stringify(key), "v": _stringify(value)})
        elif kind == "way":
            way = ET.SubElement(root, "way", {
                "id": _stringify(element.get("id", "")),
                "version": "1",
            })
            nodes = element.get("nodes", [])
            if not isinstance(nodes, list) or not nodes:
                raise ConversionFailed("OSM way requires node references")
            for ref in nodes:
                ET.SubElement(way, "nd", {"ref": _stringify(ref)})
            for key, value in tags.items():
                ET.SubElement(way, "tag", {"k": _stringify(key), "v": _stringify(value)})
        elif kind == "relation":
            relation = ET.SubElement(root, "relation", {
                "id": _stringify(element.get("id", "")),
                "version": "1",
            })
            members = element.get("members", [])
            if isinstance(members, list):
                for member in members:
                    if not isinstance(member, dict):
                        continue
                    ET.SubElement(relation, "member", {
                        "type": _stringify(member.get("type", "node")),
                        "ref": _stringify(member.get("ref", "")),
                        "role": _stringify(member.get("role", "")),
                    })
            for key, value in tags.items():
                ET.SubElement(relation, "tag", {"k": _stringify(key), "v": _stringify(value)})
        else:
            raise ConversionFailed(f"unsupported OSM element type: {kind!r}")
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class OsmConverter(Converter):
    name = "osm-convert"
    sources = frozenset({"osm", "geojson", "json", "csv", "tsv"})
    targets = frozenset({"osm", "geojson", "json", "csv", "tsv"})
    cost = 3
    note = "Convert OpenStreetMap XML to/from GeoJSON, JSON, CSV and TSV"
    pairs = frozenset(
        pair
        for other in ("geojson", "json", "csv", "tsv")
        for pair in (("osm", other), (other, "osm"))
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "osm":
            elements = _parse_osm(_read_text(source))
        elif src == "geojson":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            elements = _osm_from_geojson(value)
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            elements = _osm_elements_from_json(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            elements = _osm_elements_from_rows(rows)
        if dst == "osm":
            _write_text(target, _write_osm(elements))
        elif dst == "geojson":
            _write_text(target, json.dumps(_osm_to_geojson(elements), ensure_ascii=False, indent=2) + "\n")
        elif dst == "json":
            _write_text(target, json.dumps(elements, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_osm_rows(elements), "\t" if dst == "tsv" else ","))


# -- OPML outlines -------------------------------------------------------

def _parse_opml(text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid OPML XML: {exc}") from exc
    if _local(root.tag) != "opml":
        raise ConversionFailed("document root is not <opml>")
    title = ""
    for element in root.iter():
        if _local(element.tag) == "title":
            title = (element.text or "").strip()
            break
    body = None
    for child in root:
        if _local(child.tag) == "body":
            body = child
            break
    if body is None:
        raise ConversionFailed("OPML document has no <body> element")

    def outline_to_dict(element: ET.Element) -> dict[str, Any]:
        item: dict[str, Any] = {key: value for key, value in element.attrib.items()}
        children = [outline_to_dict(child) for child in element if _local(child.tag) == "outline"]
        if children:
            item["children"] = children
        return item

    outlines = [outline_to_dict(child) for child in body if _local(child.tag) == "outline"]
    if not outlines:
        raise ConversionFailed("OPML body has no outlines")
    return {"title": title, "outlines": outlines}


def _opml_outlines(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ConversionFailed("OPML JSON requires a non-empty outlines list")
    outlines: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("OPML outline must be an object")
        node: dict[str, Any] = {}
        for key, item_value in item.items():
            if key == "children" or item_value is None:
                continue
            node[str(key)] = _stringify(item_value)
        children = item.get("children")
        if isinstance(children, list) and children:
            node["children"] = _opml_outlines(children)
        outlines.append(node)
    return outlines


def _opml_document(value: Any) -> tuple[str, list[dict[str, Any]]]:
    if isinstance(value, dict):
        if "outlines" not in value:
            raise ConversionFailed("OPML JSON requires an outlines list")
        title = _stringify(value.get("title", "")).strip()
        return title, _opml_outlines(value["outlines"])
    if isinstance(value, list):
        return "", _opml_outlines(value)
    raise ConversionFailed("OPML JSON must be an object with outlines or an outline list")


def _opml_rows(outlines: list[dict[str, Any]], depth: int = 0, rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = [] if rows is None else rows
    for item in outlines:
        if not isinstance(item, dict):
            continue
        row: dict[str, Any] = {"depth": depth}
        for key, value in item.items():
            if key == "children":
                continue
            row[key] = value
        rows.append(row)
        children = item.get("children")
        if isinstance(children, list) and children:
            _opml_rows(children, depth + 1, rows)
    return rows


def _opml_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    roots: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        raw_depth = _stringify(row.get("depth", "0")).strip() or "0"
        try:
            depth = int(float(raw_depth))
        except ValueError as exc:
            raise ConversionFailed(f"invalid OPML depth: {raw_depth!r}") from exc
        if depth < 0:
            raise ConversionFailed("OPML depth cannot be negative")
        node = {
            str(key): _stringify(value)
            for key, value in row.items()
            if key != "depth" and _stringify(value).strip() != ""
        }
        if not node:
            node = {"text": ""}
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if not stack:
            roots.append(node)
        else:
            parent = stack[-1][1]
            parent.setdefault("children", []).append(node)
        stack.append((depth, node))
    if not roots:
        raise ConversionFailed("no OPML rows found")
    return roots


def _write_opml(title: str, outlines: list[dict[str, Any]]) -> str:
    root = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = title or "OPML"
    body = ET.SubElement(root, "body")

    def add(parent: ET.Element, items: list[dict[str, Any]]) -> None:
        for item in items:
            if not isinstance(item, dict):
                raise ConversionFailed("OPML outline must be an object")
            attrs = {
                str(key): _stringify(value)
                for key, value in item.items()
                if key != "children" and value is not None
            }
            element = ET.SubElement(parent, "outline", attrs)
            children = item.get("children")
            if isinstance(children, list) and children:
                add(element, children)

    add(body, outlines)
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class OpmlConverter(Converter):
    name = "opml-convert"
    sources = frozenset({"opml", "json", "csv", "tsv"})
    targets = frozenset({"opml", "json", "csv", "tsv"})
    cost = 3
    note = "Convert OPML subscription outlines to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("opml", "json", "csv", "tsv")
        for target in ("opml", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "opml":
            document = _parse_opml(_read_text(source))
            title, outlines = document["title"], document["outlines"]
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            title, outlines = _opml_document(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            title, outlines = "", _opml_from_rows(rows)
        if dst == "opml":
            _write_text(target, _write_opml(str(title), outlines))
        elif dst == "json":
            _write_text(
                target,
                json.dumps({"title": title, "outlines": outlines}, ensure_ascii=False, indent=2) + "\n",
            )
        else:
            _write_text(target, _delimited(_opml_rows(outlines), "\t" if dst == "tsv" else ","))


# -- TCX (Garmin Training Center Database) -------------------------------

def _parse_tcx(text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid TCX XML: {exc}") from exc
    activities = [element for element in root.iter() if _local(element.tag) == "activity"]
    if not activities:
        raise ConversionFailed("no TCX activities found")
    rows: list[dict[str, Any]] = []
    for activity in activities:
        sport = activity.get("Sport", "")
        activity_id = ""
        for child in activity:
            if _local(child.tag) == "id":
                activity_id = (child.text or "").strip()
                break
        for lap in activity.iter():
            if _local(lap.tag) != "lap":
                continue
            for point in lap.iter():
                if _local(point.tag) != "trackpoint":
                    continue
                row: dict[str, Any] = {
                    "activity": activity_id,
                    "sport": sport,
                    "type": "trkpt",
                    "time": "",
                    "lat": "",
                    "lon": "",
                    "ele": "",
                    "dist": "",
                    "hr": "",
                    "cadence": "",
                }
                for child in point:
                    tag = _local(child.tag)
                    text_value = (child.text or "").strip()
                    if tag == "time":
                        row["time"] = text_value
                    elif tag == "altitudemeters":
                        row["ele"] = text_value
                    elif tag == "distancemeters":
                        row["dist"] = text_value
                    elif tag == "cadence":
                        row["cadence"] = text_value
                    elif tag == "position":
                        for sub in child:
                            sub_tag = _local(sub.tag)
                            sub_text = (sub.text or "").strip()
                            if sub_tag == "latitudedegrees":
                                row["lat"] = sub_text
                            elif sub_tag == "longitudedegrees":
                                row["lon"] = sub_text
                    elif tag == "heartratebpm":
                        for sub in child:
                            if _local(sub.tag) == "value":
                                row["hr"] = (sub.text or "").strip()
                rows.append(row)
                if len(rows) > _MAX_ROWS:
                    raise ConversionFailed("TCX trackpoint limit exceeded")
    if not rows:
        raise ConversionFailed("no TCX trackpoints found")
    return rows


def _write_tcx(rows: list[dict[str, Any]]) -> str:
    uri = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
    ns = "{" + uri + "}"
    ET.register_namespace("", uri)
    root = ET.Element(ns + "TrainingCenterDatabase")
    activities_el = ET.SubElement(root, ns + "Activities")
    first = rows[0] if rows else {}
    activity = ET.SubElement(
        activities_el,
        ns + "Activity",
        {"Sport": _stringify(first.get("sport", "") or "Running")},
    )
    ET.SubElement(activity, ns + "Id").text = _stringify(
        first.get("activity", "") or "2024-01-01T00:00:00Z"
    )
    lap = ET.SubElement(
        activity,
        ns + "Lap",
        {"StartTime": _stringify(first.get("time", "") or "2024-01-01T00:00:00Z")},
    )
    track = ET.SubElement(lap, ns + "Track")
    for row in rows:
        if not isinstance(row, dict):
            raise ConversionFailed("TCX row must be an object")
        point = ET.SubElement(track, ns + "Trackpoint")
        if row.get("time") not in (None, ""):
            ET.SubElement(point, ns + "Time").text = _stringify(row["time"])
        lat = _stringify(row.get("lat", "")).strip()
        lon = _stringify(row.get("lon", "")).strip()
        if lat and lon:
            position = ET.SubElement(point, ns + "Position")
            ET.SubElement(position, ns + "LatitudeDegrees").text = lat
            ET.SubElement(position, ns + "LongitudeDegrees").text = lon
        if row.get("ele") not in (None, ""):
            ET.SubElement(point, ns + "AltitudeMeters").text = _stringify(row["ele"])
        if row.get("dist") not in (None, ""):
            ET.SubElement(point, ns + "DistanceMeters").text = _stringify(row["dist"])
        if row.get("hr") not in (None, ""):
            heart = ET.SubElement(point, ns + "HeartRateBpm")
            ET.SubElement(heart, ns + "Value").text = _stringify(row["hr"])
        if row.get("cadence") not in (None, ""):
            ET.SubElement(point, ns + "Cadence").text = _stringify(row["cadence"])
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class TcxConverter(Converter):
    name = "tcx-convert"
    sources = frozenset({"tcx", "json", "csv", "tsv"})
    targets = frozenset({"tcx", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Garmin TCX activities and trackpoints to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("tcx", "json", "csv", "tsv")
        for target in ("tcx", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "tcx":
            rows = _parse_tcx(_read_text(source))
        elif src == "json":
            try:
                rows = _rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "tcx":
            if not rows:
                raise ConversionFailed("no TCX rows to write")
            _write_text(target, _write_tcx(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- NMEA 0183 GPS sentences ---------------------------------------------

def _nmea_checksum(body: str) -> str:
    value = 0
    for char in body:
        value ^= ord(char)
    return f"{value:02X}"


def _nmea_coord(value: str, hemisphere: str) -> float | None:
    if not value:
        return None
    try:
        raw = float(value)
    except ValueError:
        return None
    degrees = int(raw // 100)
    minutes = raw - degrees * 100
    result = degrees + minutes / 60.0
    if hemisphere.strip().upper() in {"S", "W"}:
        result = -result
    return round(result, 7)


def _parse_nmea(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("$"):
            raise ConversionFailed(f"invalid NMEA sentence: {line!r}")
        body = line[1:]
        checksum_ok = True
        if "*" in body:
            body, _, checksum = body.rpartition("*")
            checksum = checksum.strip().upper()
            if not re.fullmatch(r"[0-9A-F]{2}", checksum):
                raise ConversionFailed(f"invalid NMEA checksum: {line!r}")
            checksum_ok = _nmea_checksum(body) == checksum
        if "," not in body:
            raise ConversionFailed(f"invalid NMEA sentence: {line!r}")
        header, _, rest = body.partition(",")
        header = header.upper()
        if not re.fullmatch(r"[A-Z0-9]{5}", header):
            raise ConversionFailed(f"invalid NMEA sentence header: {header!r}")
        talker = header[:2]
        sentence_type = header[2:]
        fields = rest.split(",")
        row: dict[str, Any] = {
            "talker": talker,
            "type": sentence_type,
            "fields": fields,
            "checksum_ok": checksum_ok,
        }
        if sentence_type == "GGA" and len(fields) >= 6:
            row["time"] = fields[0]
            row["lat"] = _nmea_coord(fields[1], fields[2])
            row["lon"] = _nmea_coord(fields[3], fields[4])
            row["fix"] = fields[5]
            if len(fields) > 6:
                row["satellites"] = fields[6]
            if len(fields) > 8:
                row["alt"] = fields[8]
        elif sentence_type == "RMC" and len(fields) >= 7:
            row["time"] = fields[0]
            row["status"] = fields[1]
            row["lat"] = _nmea_coord(fields[2], fields[3])
            row["lon"] = _nmea_coord(fields[4], fields[5])
            if len(fields) > 6:
                row["speed"] = fields[6]
            if len(fields) > 7:
                row["course"] = fields[7]
            if len(fields) > 8:
                row["date"] = fields[8]
        elif fields:
            row["time"] = fields[0]
        rows.append(row)
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("NMEA sentence limit exceeded")
    if not rows:
        raise ConversionFailed("no NMEA sentences found")
    return rows


def _nmea_rows(value: Any) -> list[dict[str, Any]]:
    raw_rows = _rows(value)
    rows: list[dict[str, Any]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            continue
        talker = _stringify(item.get("talker", "")).strip().upper()
        sentence_type = _stringify(item.get("type", "")).strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{2}", talker):
            raise ConversionFailed(f"invalid NMEA talker: {talker!r}")
        if not re.fullmatch(r"[A-Z0-9]{3}", sentence_type):
            raise ConversionFailed(f"invalid NMEA sentence type: {sentence_type!r}")
        raw_fields = item.get("fields", [])
        if isinstance(raw_fields, str):
            text = raw_fields.strip()
            if text.startswith("["):
                try:
                    raw_fields = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed("invalid NMEA fields JSON") from exc
            else:
                raw_fields = text.split(",") if text else []
        if not isinstance(raw_fields, list):
            raise ConversionFailed("NMEA fields must be a list")
        fields = ["" if field is None else str(field) for field in raw_fields]
        if not fields:
            raise ConversionFailed("NMEA row requires fields")
        rows.append({"talker": talker, "type": sentence_type, "fields": fields})
    if not rows:
        raise ConversionFailed("no NMEA rows found")
    return rows


def _write_nmea(rows: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for row in rows:
        talker = str(row.get("talker", "")).upper()
        sentence_type = str(row.get("type", "")).upper()
        fields = row.get("fields", [])
        if not isinstance(fields, list) or not fields:
            raise ConversionFailed("NMEA row requires fields")
        body = f"{talker}{sentence_type}," + ",".join(str(field) for field in fields)
        lines.append(f"${body}*{_nmea_checksum(body)}")
    if not lines:
        raise ConversionFailed("no NMEA sentences to write")
    return "\n".join(lines) + "\n"


class NmeaConverter(Converter):
    name = "nmea-convert"
    sources = frozenset({"nmea", "json", "csv", "tsv"})
    targets = frozenset({"nmea", "json", "csv", "tsv"})
    cost = 3
    note = "Convert NMEA 0183 GPS sentences to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("nmea", "json", "csv", "tsv")
        for target in ("nmea", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "nmea":
            rows = _parse_nmea(_read_text(source))
        elif src == "json":
            try:
                rows = _nmea_rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _nmea_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "nmea":
            _write_text(target, _write_nmea(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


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
    OsmConverter(),
    OpmlConverter(),
    TcxConverter(),
    NmeaConverter(),
):
    register(_converter)
