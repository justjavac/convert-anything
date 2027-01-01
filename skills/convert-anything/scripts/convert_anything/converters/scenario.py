"""Application-format bridges built on the Python standard library.

Covers formats emitted by specific software ecosystems: Apple property lists,
Java properties, iCalendar, vCard, GPX tracks, SQLite databases, RFC 5322
messages and mbox mailboxes. Every converter declares explicit ``pairs`` so the
router never advertises a direction that is not implemented.
"""

from __future__ import annotations

import csv
import datetime as dt
import email
import email.message
import email.parser
import email.policy
import io
import json
import mailbox
import plistlib
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote as url_quote

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_SQLITE_ROWS = 10_000


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _rows(value: Any) -> list[dict[str, Any]]:
    """Normalize a decoded object into a list of flat records."""
    if isinstance(value, dict):
        for key in ("items", "rows", "records", "events", "contacts", "points", "messages", "data"):
            if isinstance(value.get(key), list):
                return [row for row in value[key] if isinstance(row, dict)]
        if value and all(isinstance(item, list) for item in value.values()):
            length = max(len(item) for item in value.values())
            return [
                {key: item[i] if i < len(item) else "" for key, item in value.items()}
                for i in range(length)
            ]
        return [value]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    return [{"value": value}]


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _plist_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, dict):
        return {str(key): _plist_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plist_value(item) for item in value]
    return value


def _json_to_delimited(rows: list[dict[str, Any]], delimiter: str) -> str:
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


def _delimited_to_json(text: str, delimiter: str) -> Any:
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def _decode_object(path: Path, fmt: str) -> Any:
    text = _read_text(path)
    if fmt == "json":
        return json.loads(text)
    if fmt == "csv":
        return _delimited_to_json(text, ",")
    from .text import yaml_to_obj

    return yaml_to_obj(text)


class PlistConverter(Converter):
    name = "plist-convert"
    sources = frozenset({"plist", "json", "yaml"})
    targets = frozenset({"plist", "json", "yaml"})
    pairs = frozenset(
        {
            ("plist", "json"), ("plist", "yaml"),
            ("json", "plist"), ("yaml", "plist"),
        }
    )
    cost = 3
    note = "Convert Apple property lists (XML or binary) to/from JSON and YAML"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "plist":
            try:
                with open(source, "rb") as handle:
                    data = _jsonable(plistlib.load(handle))
            except (plistlib.InvalidFileException, ValueError, OSError) as exc:
                raise ConversionFailed(f"Cannot read plist: {exc}") from exc
        else:
            data = _decode_object(source, src)
        if dst == "plist":
            fmt = plistlib.FMT_BINARY if ctx.flag("binary") else plistlib.FMT_XML
            with open(target, "wb") as handle:
                plistlib.dump(_plist_value(data), handle, fmt=fmt, sort_keys=True)
        elif dst == "json":
            _write_text(target, json.dumps(data, ensure_ascii=False, indent=2))
        else:
            from .text import obj_to_yaml

            _write_text(target, obj_to_yaml(data))


_PROP_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "\\": "\\", ":": ":", "=": "=", "#": "#", " ": " "}


def _properties_to_obj(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    pending = ""
    for raw in text.splitlines():
        line = raw if not pending else pending + raw.lstrip()
        pending = ""
        if not line.strip() or line.lstrip()[0] in "#!":
            continue
        if re.search(r"(?<!\\)\\$", line):
            pending = line[:-1]
            continue
        match = re.match(r"\s*((?:\\.|[^\\=:\s])+)(?:\s*[=:]\s*|\s+)(.*)$", line)
        if not match:
            continue
        key = _unescape_prop(match.group(1))
        result[key] = _unescape_prop(match.group(2).strip())
    return result


def _unescape_prop(token: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(token):
        char = token[index]
        if char != "\\" or index + 1 >= len(token):
            out.append(char)
            index += 1
            continue
        nxt = token[index + 1]
        if nxt == "u" and index + 6 <= len(token):
            digits = token[index + 2:index + 6]
            if re.fullmatch(r"[0-9a-fA-F]{4}", digits):
                out.append(chr(int(digits, 16)))
                index += 6
                continue
        out.append(_PROP_ESCAPES.get(nxt, nxt))
        index += 2
    return "".join(out)


def _obj_to_properties(value: Any) -> str:
    data = value if isinstance(value, dict) else {"value": _stringify(value)}
    lines = []
    for key, item in data.items():
        name = str(key)
        name = re.sub(r"([\s=:#\\])", lambda m: "\\" + m.group(1), name)
        text = _stringify(item)
        text = text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        lines.append(f"{name}={text}")
    return "\n".join(lines) + "\n"


class PropertiesConverter(Converter):
    name = "properties-convert"
    sources = frozenset({"properties", "json", "yaml", "ini"})
    targets = frozenset({"properties", "json", "yaml", "ini"})
    pairs = frozenset(
        {
            ("properties", "json"), ("json", "properties"),
            ("properties", "yaml"), ("yaml", "properties"),
            ("properties", "ini"), ("ini", "properties"),
        }
    )
    cost = 3
    note = "Convert Java .properties files to/from JSON, YAML and INI"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "properties":
            data: Any = _properties_to_obj(_read_text(source))
        elif src == "ini":
            import configparser

            parser = configparser.ConfigParser()
            parser.read_string(_read_text(source))
            data = {section: dict(parser[section]) for section in parser.sections()}
        else:
            data = _decode_object(source, src)
        if dst == "properties":
            _write_text(target, _obj_to_properties(data))
        elif dst == "ini":
            import configparser

            parser = configparser.ConfigParser()
            for section, values in (data if isinstance(data, dict) else {"default": data}).items():
                parser[str(section)] = {str(k): _stringify(v) for k, v in (values if isinstance(values, dict) else {}).items()}
            buffer = io.StringIO()
            parser.write(buffer)
            _write_text(target, buffer.getvalue())
        elif dst == "json":
            _write_text(target, json.dumps(data, ensure_ascii=False, indent=2))
        else:
            from .text import obj_to_yaml

            _write_text(target, obj_to_yaml(data))


def _content_lines(text: str) -> list[tuple[str, dict[str, str], str]]:
    unfolded: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and unfolded:
            unfolded[-1] += line[1:]
        elif line:
            unfolded.append(line)
    lines: list[tuple[str, dict[str, str], str]] = []
    for line in unfolded:
        if ":" not in line:
            continue
        left, value = line.split(":", 1)
        pieces = left.split(";")
        params: dict[str, str] = {}
        for piece in pieces[1:]:
            if "=" in piece:
                key, val = piece.split("=", 1)
                params[key.upper()] = val.strip('"')
        lines.append((pieces[0].upper(), params, value))
    return lines


def _ical_blocks(text: str, kind: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for name, _params, value in _content_lines(text):
        if name == "BEGIN" and value.upper() == kind:
            current = {}
        elif name == "END" and value.upper() == kind:
            if current:
                blocks.append(current)
            current = None
        elif current is not None:
            key = name.lower()
            if key in current:
                previous = current[key]
                current[key] = previous + [value] if isinstance(previous, list) else [previous, value]
            else:
                current[key] = value
    return blocks


def _obj_to_blocks(rows: list[dict[str, Any]], kind: str, prodid: str) -> str:
    lines = ["BEGIN:" + prodid, "VERSION:2.0", "PRODID:-//convert-anything//EN", "CALSCALE:GREGORIAN"] if kind == "VCALENDAR" else []
    for row in rows:
        lines.append("BEGIN:" + kind)
        for key, value in row.items():
            name = re.sub(r"[^A-Z0-9-]", "", str(key).upper())
            if not name:
                continue
            escaped = _stringify(value).replace("\r\n", "\\n").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
            lines.append(f"{name}:{escaped}")
        lines.append("END:" + kind)
    lines.append("END:" + kind)
    folded: list[str] = []
    for line in lines:
        while len(line) > 75:
            folded.append(line[:75])
            line = " " + line[75:]
        folded.append(line)
    return "\r\n".join(folded) + "\r\n"


class IcsConverter(Converter):
    name = "ics-convert"
    sources = frozenset({"ics", "json", "csv"})
    targets = frozenset({"ics", "json", "csv", "md"})
    pairs = frozenset(
        {
            ("ics", "json"), ("ics", "csv"), ("ics", "md"),
            ("json", "ics"), ("csv", "ics"),
        }
    )
    cost = 3
    note = "Convert iCalendar VEVENT entries to/from JSON, CSV and Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ics":
            rows = _ical_blocks(_read_text(source), "VEVENT")
        else:
            data = json.loads(source.read_text(encoding="utf-8")) if src == "json" else _delimited_to_json(_read_text(source), ",")
            rows = _rows(data)
        if dst == "ics":
            _write_text(target, _obj_to_blocks(rows, "VEVENT", "VCALENDAR"))
        elif dst == "csv":
            _write_text(target, _json_to_delimited(rows, ","))
        elif dst == "md":
            lines = []
            for row in rows:
                summary = row.get("summary") or row.get("SUMMARY") or "(untitled)"
                start = row.get("dtstart") or row.get("DTSTART") or ""
                lines.append(f"- **{_stringify(summary)}** — {_stringify(start)}")
            _write_text(target, "\n".join(lines) + ("\n" if lines else ""))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


class VcfConverter(Converter):
    name = "vcf-convert"
    sources = frozenset({"vcf", "json", "csv"})
    targets = frozenset({"vcf", "json", "csv"})
    pairs = frozenset(
        {
            ("vcf", "json"), ("json", "vcf"),
            ("vcf", "csv"), ("csv", "vcf"),
        }
    )
    cost = 3
    note = "Convert vCard contacts to/from JSON and CSV"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "vcf":
            rows = _ical_blocks(_read_text(source), "VCARD")
        else:
            data = json.loads(source.read_text(encoding="utf-8")) if src == "json" else _delimited_to_json(_read_text(source), ",")
            rows = _rows(data)
        if dst == "vcf":
            text = _obj_to_blocks(rows, "VCARD", "")
            lines = ["BEGIN:VCARD", "VERSION:3.0"]
            for row in rows:
                for key, value in row.items():
                    name = re.sub(r"[^A-Z0-9-]", "", str(key).upper())
                    if name in {"VERSION", "BEGIN", "END"} or not name:
                        continue
                    escaped = _stringify(value).replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
                    lines.append(f"{name}:{escaped}")
                lines.append("END:VCARD")
            _write_text(target, "\r\n".join(lines) + "\r\n")
        elif dst == "csv":
            _write_text(target, _json_to_delimited(rows, ","))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


_GPX_NS = "{http://www.topografix.com/GPX/1/1}"


def _gpx_to_rows(text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(text)
    rows: list[dict[str, Any]] = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag not in {"wpt", "trkpt", "rtept"}:
            continue
        row: dict[str, Any] = {"lat": element.get("lat", ""), "lon": element.get("lon", ""), "type": tag}
        for child in element:
            name = child.tag.rsplit("}", 1)[-1]
            if name in {"ele", "time", "name", "desc", "magvar", "geoidheight"}:
                row[name] = (child.text or "").strip()
        rows.append(row)
    return rows


def _rows_to_gpx(rows: list[dict[str, Any]]) -> str:
    ET.register_namespace("", _GPX_NS[1:-1])
    root = ET.Element(_GPX_NS + "gpx", {"version": "1.1", "creator": "convert-anything"})
    track = ET.SubElement(root, _GPX_NS + "trk")
    segment = ET.SubElement(track, _GPX_NS + "trkseg")
    for row in rows:
        point = ET.SubElement(segment, _GPX_NS + "trkpt", {"lat": _stringify(row.get("lat")), "lon": _stringify(row.get("lon"))})
        for key in ("ele", "time", "name", "desc"):
            if row.get(key):
                ET.SubElement(point, _GPX_NS + key).text = _stringify(row[key])
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class GpxConverter(Converter):
    name = "gpx-convert"
    sources = frozenset({"gpx", "json", "csv"})
    targets = frozenset({"gpx", "json", "csv"})
    pairs = frozenset(
        {
            ("gpx", "json"), ("json", "gpx"),
            ("gpx", "csv"), ("csv", "gpx"),
        }
    )
    cost = 3
    note = "Convert GPX waypoints and track points to/from JSON and CSV"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gpx":
            try:
                rows = _gpx_to_rows(source.read_text(encoding="utf-8"))
            except ET.ParseError as exc:
                raise ConversionFailed(f"Invalid GPX XML: {exc}") from exc
        else:
            data = json.loads(source.read_text(encoding="utf-8")) if src == "json" else _delimited_to_json(_read_text(source), ",")
            rows = _rows(data)
        if dst == "gpx":
            _write_text(target, _rows_to_gpx(rows))
        elif dst == "csv":
            _write_text(target, _json_to_delimited(rows, ","))
        else:
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))


def _quote_identifier(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ConversionFailed(f"Unsafe SQLite identifier: {name}")
    return '"' + name.replace('"', '""') + '"'


def _sqlite_to_obj(source: Path, ctx: ConvertContext) -> tuple[dict[str, Any], list[str]]:
    uri = "file:" + url_quote(str(source.resolve()).replace("\\", "/")) + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ConversionFailed(f"Cannot open SQLite database: {exc}") from exc
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        selected = ctx.options.get("table")
        if selected:
            if selected not in tables:
                raise ConversionFailed(f"Table not found: {selected}")
            tables = [selected]
        result: dict[str, Any] = {}
        for table in tables:
            cursor = connection.execute(f"SELECT * FROM {_quote_identifier(table)} LIMIT {_MAX_SQLITE_ROWS}")
            columns = [description[0] for description in cursor.description]
            result[table] = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return _jsonable(result), tables
    finally:
        connection.close()


def _obj_to_sqlite(data: Any, target: Path) -> None:
    source = data if isinstance(data, dict) else {"data": _rows(data)}
    connection = sqlite3.connect(target)
    try:
        for table, values in source.items():
            identifier = _quote_identifier(str(table))
            rows = _rows(values)
            columns: list[str] = []
            for row in rows:
                for key in row:
                    if key not in columns:
                        columns.append(str(key))
            columns = columns or ["value"]
            quoted = ", ".join(_quote_identifier(column) for column in columns)
            connection.execute(f"CREATE TABLE {identifier} ({quoted})")
            placeholders = ", ".join("?" for _ in columns)
            for row in rows:
                payload = []
                for column in columns:
                    value = row.get(column)
                    payload.append(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)
                connection.execute(f"INSERT INTO {identifier} ({quoted}) VALUES ({placeholders})", payload)
        connection.commit()
    except sqlite3.Error as exc:
        raise ConversionFailed(f"Cannot write SQLite database: {exc}") from exc
    finally:
        connection.close()


class SqliteConverter(Converter):
    name = "sqlite-convert"
    sources = frozenset({"sqlite", "json", "csv"})
    targets = frozenset({"sqlite", "json", "csv"})
    pairs = frozenset(
        {
            ("sqlite", "json"), ("json", "sqlite"),
            ("sqlite", "csv"), ("csv", "sqlite"),
        }
    )
    cost = 4
    note = "Export SQLite tables to JSON/CSV and build a database from JSON/CSV"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sqlite":
            data, tables = _sqlite_to_obj(source, ctx)
            if len(tables) > 1 and not ctx.options.get("table"):
                ctx.notes.append(f"Multiple tables found ({', '.join(tables)}); use -o table= to select one for CSV.")
        else:
            data = json.loads(source.read_text(encoding="utf-8")) if src == "json" else _delimited_to_json(_read_text(source), ",")
        if dst == "sqlite":
            _obj_to_sqlite(data, target)
        elif dst == "json":
            _write_text(target, json.dumps(data, ensure_ascii=False, indent=2))
        else:
            selected = ctx.options.get("table")
            if isinstance(data, dict):
                if selected:
                    if selected not in data:
                        raise ConversionFailed(f"Table not found: {selected}")
                    rows = _rows(data[selected])
                else:
                    first = next(iter(data.values()))
                    rows = _rows(first)
            else:
                rows = _rows(data)
            _write_text(target, _json_to_delimited(rows, ","))


def _message_rows(message: Any, index: int | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {}
    if index is not None:
        row["index"] = index
    for key in ("From", "To", "Cc", "Subject", "Date", "Message-ID"):
        value = message.get(key)
        if value:
            row[key.lower().replace("-", "_")] = str(value)
    body = ""
    try:
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                    body = part.get_content()
                    break
            if not body:
                for part in message.walk():
                    if part.get_content_type() == "text/html":
                        body = re.sub(r"<[^>]+>", "", part.get_content())
                        break
        else:
            body = message.get_content() or ""
    except (LookupError, ValueError, UnicodeError):
        body = ""
    row["body"] = body
    return row


class EmailConverter(Converter):
    name = "email-convert"
    sources = frozenset({"eml", "json"})
    targets = frozenset({"eml", "json", "txt", "md"})
    pairs = frozenset(
        {
            ("eml", "json"), ("eml", "txt"), ("eml", "md"),
            ("json", "eml"),
        }
    )
    cost = 3
    note = "Extract RFC 5322 email headers and body to JSON/text/Markdown"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "eml":
            try:
                with open(source, "rb") as handle:
                    message = email.parser.BytesParser(policy=email.policy.default).parse(fp=handle)
            except Exception as exc:
                raise ConversionFailed(f"Cannot parse email: {exc}") from exc
            row = _message_rows(message)
        else:
            data = json.loads(source.read_text(encoding="utf-8"))
            row = _rows(data)[0] if _rows(data) else {}
        if dst == "json":
            _write_text(target, json.dumps(row, ensure_ascii=False, indent=2))
        elif dst in {"txt", "md"}:
            header_lines = [f"{key.title().replace('_', '-')}: {_stringify(value)}" for key, value in row.items() if key != "body"]
            prefix = "**" if dst == "md" else ""
            header_lines = [f"{prefix}{line}{prefix}" for line in header_lines] if dst == "md" else header_lines
            _write_text(target, "\n".join(header_lines + ["", _stringify(row.get("body", ""))]))
        else:
            message = email.message.EmailMessage()
            for key in ("from", "to", "cc", "subject", "date", "message_id"):
                if row.get(key):
                    message[key.replace("_", "-").title()] = _stringify(row[key])
            message.set_content(_stringify(row.get("body", "")))
            target.write_bytes(message.as_bytes())


class MboxConverter(Converter):
    name = "mbox-convert"
    sources = frozenset({"mbox", "json"})
    targets = frozenset({"mbox", "json", "csv", "txt"})
    pairs = frozenset(
        {
            ("mbox", "json"), ("mbox", "csv"), ("mbox", "txt"),
            ("json", "mbox"),
        }
    )
    cost = 3
    note = "Extract Unix mbox mailboxes to JSON/CSV/text and build one from JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "mbox":
            try:
                box = mailbox.mbox(str(source), create=False)
                # mailbox.mbox yields compat32 messages; reparse with the
                # default policy so _message_rows can use get_content().
                rows = [
                    _message_rows(
                        email.message_from_bytes(
                            message.as_bytes(), policy=email.policy.default
                        ),
                        index,
                    )
                    for index, message in enumerate(box)
                ]
                box.close()
            except Exception as exc:
                raise ConversionFailed(f"Cannot read mbox: {exc}") from exc
        else:
            data = json.loads(source.read_text(encoding="utf-8"))
            rows = _rows(data)
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2))
        elif dst == "csv":
            _write_text(target, _json_to_delimited(rows, ","))
        elif dst == "txt":
            blocks = []
            for row in rows:
                header = "\n".join(f"{key}: {_stringify(value)}" for key, value in row.items() if key not in {"body", "index"})
                blocks.append(header + "\n\n" + _stringify(row.get("body", "")))
            _write_text(target, "\n\n---\n\n".join(blocks))
        else:
            box = mailbox.mbox(str(target), create=True)
            try:
                box.clear()
                for row in rows:
                    message = email.message.EmailMessage()
                    for key in ("from", "to", "cc", "subject", "date", "message_id"):
                        if row.get(key):
                            message[key.replace("_", "-").title()] = _stringify(row[key])
                    message.set_content(_stringify(row.get("body", "")))
                    box.add(message)
                box.flush()
            finally:
                box.close()


# -- GEDCOM genealogy ----------------------------------------------------

_GEDCOM_LINE = re.compile(r"^(\d{1,2})\s+(?:(@[^@\s]+@)\s+)?([A-Za-z0-9_]+)(?:\s(.*))?$")
_GEDCOM_TAG = re.compile(r"^[A-Za-z0-9_]+$")
_GEDCOM_XREF = re.compile(r"^@[^@\s]+@$")
_MAX_GEDCOM_LINES = 500_000


def _parse_gedcom(text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    line_count = 0
    for raw in text.splitlines():
        line = raw.rstrip("\r").strip()
        if not line:
            continue
        match = _GEDCOM_LINE.match(line)
        if not match:
            raise ConversionFailed(f"invalid GEDCOM line: {line[:80]!r}")
        level = int(match.group(1))
        xref = match.group(2) or ""
        tag = match.group(3)
        value = match.group(4) or ""
        if not stack:
            if level != 0:
                raise ConversionFailed("GEDCOM file must start with a level-0 record")
        elif level > stack[-1][0] + 1:
            raise ConversionFailed(
                f"GEDCOM level jumps from {stack[-1][0]} to {level}"
            )
        node = {"tag": tag, "xref": xref, "value": value, "children": []}
        while stack and stack[-1][0] >= level:
            stack.pop()
        if level == 0:
            records.append(node)
        else:
            if not stack:
                raise ConversionFailed("GEDCOM child line without a parent record")
            stack[-1][1]["children"].append(node)
        stack.append((level, node))
        line_count += 1
        if line_count > _MAX_GEDCOM_LINES:
            raise ConversionFailed("GEDCOM line limit exceeded")
    if not records:
        raise ConversionFailed("no GEDCOM records found")
    return records


def _gedcom_node(raw: Any, depth: int) -> dict[str, Any]:
    if depth > 99:
        raise ConversionFailed("GEDCOM nesting exceeds 99 levels")
    if not isinstance(raw, dict):
        raise ConversionFailed("GEDCOM node must be an object")
    tag = _stringify(raw.get("tag", "")).strip()
    if not _GEDCOM_TAG.fullmatch(tag):
        raise ConversionFailed(f"invalid GEDCOM tag: {tag!r}")
    xref = _stringify(raw.get("xref", "")).strip()
    if xref and not _GEDCOM_XREF.fullmatch(xref):
        raise ConversionFailed(f"invalid GEDCOM xref: {xref!r}")
    value = _stringify(raw.get("value", ""))
    if "\n" in value or "\r" in value:
        raise ConversionFailed("GEDCOM values must be single-line")
    raw_children = raw.get("children", [])
    if not isinstance(raw_children, list):
        raise ConversionFailed("GEDCOM children must be a list")
    children = [_gedcom_node(child, depth + 1) for child in raw_children]
    return {"tag": tag, "xref": xref, "value": value, "children": children}


def _gedcom_document(value: object) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("records"), list):
        raw_records = value["records"]
    elif isinstance(value, list):
        raw_records = value
    else:
        raise ConversionFailed("GEDCOM JSON must be a list of records")
    records = [_gedcom_node(item, 0) for item in raw_records]
    if not records:
        raise ConversionFailed("no GEDCOM records to write")
    return records


def _gedcom_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def walk(node: dict[str, Any], level: int) -> None:
        rows.append(
            {
                "level": level,
                "xref": node.get("xref", ""),
                "tag": node.get("tag", ""),
                "value": node.get("value", ""),
            }
        )
        for child in node.get("children", []):
            if isinstance(child, dict):
                walk(child, level + 1)

    for record in records:
        walk(record, 0)
    return rows


def _gedcom_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        raw_level = _stringify(row.get("level", "0")).strip() or "0"
        try:
            level = int(raw_level)
        except ValueError as exc:
            raise ConversionFailed("GEDCOM row level must be an integer") from exc
        if level < 0 or level > 99:
            raise ConversionFailed("GEDCOM level out of range")
        tag = _stringify(row.get("tag", "")).strip()
        if not _GEDCOM_TAG.fullmatch(tag):
            raise ConversionFailed(f"invalid GEDCOM tag: {tag!r}")
        xref = _stringify(row.get("xref", "")).strip()
        if xref and not _GEDCOM_XREF.fullmatch(xref):
            raise ConversionFailed(f"invalid GEDCOM xref: {xref!r}")
        node = {
            "tag": tag,
            "xref": xref,
            "value": _stringify(row.get("value", "")),
            "children": [],
        }
        if level == 0:
            records.append(node)
            stack = [(0, node)]
            continue
        if not stack or level > stack[-1][0] + 1:
            raise ConversionFailed("GEDCOM row level jumps without a parent")
        while stack and stack[-1][0] >= level:
            stack.pop()
        if not stack:
            raise ConversionFailed("GEDCOM row has no parent record")
        stack[-1][1]["children"].append(node)
        stack.append((level, node))
    if not records:
        raise ConversionFailed("no GEDCOM rows found")
    return records


def _write_gedcom(records: list[dict[str, Any]]) -> str:
    lines: list[str] = []

    def walk(node: dict[str, Any], level: int) -> None:
        if level > 99:
            raise ConversionFailed("GEDCOM nesting exceeds 99 levels")
        head = f"{level} "
        if node.get("xref"):
            head += str(node["xref"]) + " "
        head += str(node["tag"])
        if node.get("value"):
            head += " " + str(node["value"])
        lines.append(head)
        for child in node.get("children", []):
            if isinstance(child, dict):
                walk(child, level + 1)

    for record in records:
        walk(record, 0)
    if not lines:
        raise ConversionFailed("no GEDCOM records to write")
    return "\n".join(lines) + "\n"


def _gedcom_delimited(rows: list[dict[str, Any]], delimiter: str) -> str:
    fields = ["level", "xref", "tag", "value"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({field: _stringify(row.get(field, "")) for field in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def _gedcom_from_delimited(text: str, delimiter: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


class GedcomConverter(Converter):
    name = "gedcom-convert"
    sources = frozenset({"gedcom", "json", "csv", "tsv"})
    targets = frozenset({"gedcom", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GEDCOM genealogy records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gedcom", "json", "csv", "tsv")
        for target in ("gedcom", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gedcom":
            records = _parse_gedcom(_read_text(source))
        elif src == "json":
            try:
                records = _gedcom_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _gedcom_from_delimited(
                _read_text(source), "\t" if src == "tsv" else ","
            )
            records = _gedcom_from_rows(rows)
        if dst == "gedcom":
            _write_text(target, _write_gedcom(records))
        elif dst == "json":
            _write_text(target, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _gedcom_delimited(_gedcom_rows(records), "\t" if dst == "tsv" else ","),
            )


for _converter in (
    PlistConverter(),
    PropertiesConverter(),
    IcsConverter(),
    VcfConverter(),
    GpxConverter(),
    SqliteConverter(),
    EmailConverter(),
    MboxConverter(),
    GedcomConverter(),
):
    register(_converter)


_CDX_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_CDX_SOURCES = frozenset({"cyclonedx", "json", "csv", "tsv"})
_CDX_TARGETS = _CDX_REPORTS | {"cyclonedx"}


def _parse_cyclonedx(text: str) -> dict[str, object]:
    stripped = text.lstrip()
    spec_version = "1.5"
    doc: dict[str, object] = {}
    if stripped.startswith(("{", "[")):
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid CycloneDX JSON: {exc}") from exc
        if not isinstance(doc, dict) or not str(doc.get("bomFormat", "")).lower().startswith("cyclonedx"):
            raise ConversionFailed("expected CycloneDX JSON bomFormat")
        components = doc.get("components", [])
        dependencies = doc.get("dependencies", [])
        metadata = doc.get("metadata", {})
    else:
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise ConversionFailed(f"invalid CycloneDX XML: {exc}") from exc
        if "cyclonedx.org" not in root.tag.lower():
            raise ConversionFailed("expected CycloneDX XML namespace")
        spec_version = root.attrib.get("version", "1.5")
        components = []
        dependencies = []
        for child in root:
            tag = child.tag.rsplit("}", 1)[-1].lower()
            if tag == "components":
                for comp in child:
                    if comp.tag.rsplit("}", 1)[-1].lower() != "component":
                        continue
                    item: dict[str, str] = {}
                    for field in ("name", "version", "type", "purl", "bom-ref", "group"):
                        node = comp.find("{http://cyclonedx.org/schema/bom/1.5}" + field)
                        if node is None:
                            node = comp.find(field)
                        if node is not None and node.text:
                            item[field] = node.text.strip()
                    components.append(item)
            elif tag == "dependencies":
                for dep in child:
                    ref = dep.attrib.get("ref", "")
                    depends_on = []
                    for sub in dep:
                        if sub.tag.rsplit("}", 1)[-1].lower() == "dependency":
                            depends_on.append(sub.attrib.get("ref", ""))
                    dependencies.append({"ref": ref, "depends_on": ", ".join(depends_on)})
        metadata = {}
    rows = [
        comp if isinstance(comp, dict) else {"value": comp}
        for comp in components
    ]
    return {
        "bomFormat": "CycloneDX",
        "specVersion": doc.get("specVersion", spec_version) if isinstance(doc, dict) else spec_version,
        "metadata": metadata,
        "components": rows,
        "dependencies": dependencies,
    }


def _write_cyclonedx(value: object) -> str:
    if isinstance(value, dict):
        rows = value.get("components") or value.get("rows") or []
    else:
        rows = value
    components = []
    for row in (rows[:_report.MAX_ROWS] if isinstance(rows, list) else []):
        if not isinstance(row, dict):
            continue
        comp = {"type": str(row.get("type") or "library"), "name": str(row.get("name") or "")}
        if not comp["name"]:
            continue
        for key in ("version", "purl", "group", "bom-ref"):
            if row.get(key):
                comp[key] = str(row[key])
        components.append(comp)
    if not components:
        raise ConversionFailed("no component rows to write as CycloneDX")
    return _report.dump_json({
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "components": components,
    })


class CyclonedxConverter(Converter):
    name = "cyclonedx-convert"
    sources = _CDX_SOURCES
    targets = _CDX_TARGETS
    cost = 3
    note = "Inspect and generate CycloneDX SBOMs (JSON/XML) as JSON, CSV, TSV, Markdown or text"
    pairs = frozenset(
        (source, target)
        for source in _CDX_SOURCES
        for target in _CDX_TARGETS
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if dst == "cyclonedx":
            if src == "cyclonedx":
                value = _parse_cyclonedx(_read_text(source))
            elif src == "json":
                value = _report.read_json(source, "JSON")
            else:
                value = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            _report.write_text(target, _write_cyclonedx(value))
            return
        if src == "cyclonedx":
            document = _parse_cyclonedx(_read_text(source))
        elif src == "json":
            document = _report.read_json(source, "JSON")
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        _report.write_report(target, document, dst, keys=("components", "rows"), title="CycloneDX SBOM")


register(CyclonedxConverter())


# ---------------------------------------------------------------------------
# Round 17: TaskPaper task lists
# ---------------------------------------------------------------------------

_TASKPAPER_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})

_TASKPAPER_TAG = re.compile(r"@([\w.-]+)(?:\(([^)]*)\))?")


def _parse_taskpaper(text: str) -> dict[str, object]:
    projects: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    last_task: dict[str, object] | None = None
    seen_item = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            last_task = None
            continue
        if not line.startswith((" ", "\t")) and line.rstrip().endswith(":") and not line.lstrip().startswith("-"):
            current = {"project": line.strip().rstrip(":"), "tasks": []}
            projects.append(current)
            last_task = None
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            task: dict[str, object] = {"text": stripped[2:].strip()}
            tags = [
                {"name": tag_match.group(1), "value": tag_match.group(2) or ""}
                for tag_match in _TASKPAPER_TAG.finditer(task["text"])  # type: ignore[arg-type]
            ]
            if tags:
                task["tags"] = tags
            if current is None:
                current = {"project": "", "tasks": []}
                projects.append(current)
            current["tasks"].append(task)  # type: ignore[union-attr]
            last_task = task
            seen_item = True
        elif stripped.startswith("@") and last_task is not None:
            pass
        else:
            # Note lines are attached to the preceding task or project.
            if last_task is not None:
                notes = last_task.setdefault("notes", [])
                notes.append(stripped)  # type: ignore[union-attr]
            elif current is not None:
                notes = current.setdefault("notes", [])
                notes.append(stripped)  # type: ignore[union-attr]
    if not seen_item:
        raise ConversionFailed("no TaskPaper tasks found")
    return {"projects": projects}


def _taskpaper_rows(document: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for project in document.get("projects", []) or []:
        if not isinstance(project, dict):
            continue
        for task in project.get("tasks", []) or []:
            if not isinstance(task, dict):
                continue
            tags = task.get("tags", [])
            rows.append({
                "project": project.get("project", ""),
                "text": task.get("text", ""),
                "tags": ", ".join(
                    tag.get("name", "") if isinstance(tag, dict) else str(tag)
                    for tag in tags
                ),
            })
    return rows


class TaskpaperConverter(Converter):
    name = "taskpaper-convert"
    sources = frozenset({"taskpaper"})
    targets = _TASKPAPER_REPORTS
    cost = 3
    note = "Inspect TaskPaper project and task lists with tags as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("taskpaper", target) for target in _TASKPAPER_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_taskpaper(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("projects", "tasks"), title="TaskPaper")


register(TaskpaperConverter())


# -- macOS .webloc and Windows .url Internet shortcuts ------------------------

_SHORTCUT_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _write_shortcut(target: Path, url: str, label: str, ctx: ConvertContext, doc: dict[str, Any]) -> None:
    kind = ctx.target_ext(target)
    if kind == "url":
        _report.write_text(target, url + "\n")
        return
    if kind == "urlfile":
        _report.write_text(target, f"[InternetShortcut]\nURL={url}\n")
        return
    if kind == "webloc":
        _report.write_text(
            target,
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0">\n<dict>\n\t<key>URL</key>\n'
            f"\t<string>{url}</string>\n</dict>\n</plist>\n",
        )
        return
    _report.write_report(target, doc, kind, title=label)


class WeblocConverter(Converter):
    name = "webloc-convert"
    sources = frozenset({"webloc"})
    targets = frozenset({"url", "urlfile"} | _SHORTCUT_REPORTS)
    cost = 2
    note = (
        "Extract the URL from macOS .webloc property-list bookmarks and write "
        "it as a plain URL, a Windows .url InternetShortcut, or a JSON, CSV, "
        "TSV, Markdown or text summary"
    )
    pairs = frozenset(
        ("webloc", target) for target in {"url", "urlfile"} | _SHORTCUT_REPORTS
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            plist = plistlib.loads(source.read_bytes())
        except (ValueError, plistlib.InvalidFileException) as exc:
            raise ConversionFailed(f"invalid .webloc property list: {exc}") from exc
        url = ""
        if isinstance(plist, dict):
            value = plist.get("URL", "")
            if isinstance(value, str):
                url = value
        if not url:
            raise ConversionFailed("no URL key found in the .webloc property list")
        document = {"format": "webloc", "url": url}
        _write_shortcut(target, url, "macOS .webloc bookmark", ctx, document)


class UrlfileConverter(Converter):
    name = "urlfile-convert"
    sources = frozenset({"urlfile"})
    targets = frozenset({"url", "webloc"} | _SHORTCUT_REPORTS)
    cost = 2
    note = (
        "Convert Windows .url InternetShortcut files: extract the target URL "
        "as a plain URL, a macOS .webloc property list, or a JSON, CSV, TSV, "
        "Markdown or text summary of every field"
    )
    pairs = frozenset(
        ("urlfile", target) for target in {"url", "webloc"} | _SHORTCUT_REPORTS
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fields: dict[str, str] = {}
        section = ""
        for line in _read_text(source).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#")):
                continue
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1]
                continue
            if "=" in stripped:
                key, _, value = stripped.partition("=")
                fields[f"{section}.{key.strip()}" if section else key.strip()] = value.strip()
        url = fields.get("InternetShortcut.URL", "")
        if not url:
            raise ConversionFailed("no InternetShortcut URL= entry found")
        document = {"format": "urlfile", "url": url, "fields": fields}
        _write_shortcut(target, url, "Windows InternetShortcut", ctx, document)


register(WeblocConverter())
register(UrlfileConverter())
