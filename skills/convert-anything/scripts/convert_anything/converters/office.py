"""Office document formats that complement the ZIP/XML OOXML and ODF readers.

The converters in this module read and write office interchange formats with
the Python standard library only:

* flat OpenDocument XML (FODT / FODS / FODP / FODG)
* Word 2003 WordprocessingML and Excel 2003 SpreadsheetML
* XPS and OFD fixed-layout packages
* SYLK, DIF, dBASE DBF and Gnumeric spreadsheets
* Visio VSDX drawings and draw.io (diagrams.net) files
* Outlook MSG compound files (properties, body and attachment metadata)
* Word 97-2003 (.doc), Excel 97-2003 (.xls) and PowerPoint 97-2003 (.ppt)
  binary documents stored in OLE compound files
"""

from __future__ import annotations

import base64
import csv
import gzip
import html as html_lib
import io
import json
import posixpath
import re
import struct
import urllib.parse
import zipfile
import zlib
from datetime import date, datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape, quoteattr

from .base import Converter, ConvertContext, register
from ..errors import ConversionFailed

_MAX_ROWS = 100_000
_MAX_COLUMNS = 1_000
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _delimited(rows: list[list[str]], delimiter: str) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    for row in rows:
        writer.writerow([_stringify(cell) for cell in row])
    return buffer.getvalue()


def _from_delimited(text: str, delimiter: str) -> list[list[str]]:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    return [row for row in reader]


def _as_rows(value: object, header: bool = True) -> list[list[str]]:
    """Normalize JSON table input into a list of string rows."""
    if isinstance(value, dict):
        if isinstance(value.get("sheets"), list) and value["sheets"]:
            first = value["sheets"][0]
            if isinstance(first, dict) and isinstance(first.get("rows"), list):
                return _as_rows(first["rows"], header=header)
        if isinstance(value.get("rows"), list):
            return _as_rows(value["rows"], header=header)
        if isinstance(value.get("records"), list):
            return _as_rows(value["records"], header=header)
        if isinstance(value.get("data"), list):
            return _as_rows(value["data"], header=header)
        return [[_stringify(item) for item in value.values()]]
    if not isinstance(value, list):
        raise ConversionFailed("Expected a table (a list of rows or records)")
    if not value:
        return []
    if all(isinstance(item, dict) for item in value):
        columns: list[str] = []
        for item in value:
            for key in item:
                if key not in columns:
                    columns.append(str(key))
        rows = [[_stringify(item.get(column, "")) for column in columns] for item in value]
        return ([columns] + rows) if header else rows
    rows = []
    for item in value:
        if isinstance(item, (list, tuple)):
            rows.append([_stringify(cell) for cell in item])
        elif isinstance(item, dict):
            rows.append([_stringify(cell) for cell in item.values()])
        else:
            rows.append([_stringify(item)])
    return rows


def _records_from_rows(rows: list[list[str]]) -> tuple[list[str], list[dict[str, str]]]:
    if not rows:
        return [], []
    header = [_stringify(cell) for cell in rows[0]]
    records = []
    for row in rows[1:]:
        record: dict[str, str] = {}
        for index, column in enumerate(header):
            record[column] = _stringify(row[index]) if index < len(row) else ""
        records.append(record)
    return header, records


def _records_from_value(value: object) -> tuple[list[str], list[dict[str, str]]]:
    """Normalize JSON table input into column names and dict records."""
    if isinstance(value, dict):
        if isinstance(value.get("sheets"), list) and value["sheets"]:
            first = value["sheets"][0]
            if isinstance(first, dict) and isinstance(first.get("rows"), list):
                return _records_from_rows(_as_rows(first["rows"], header=False))
        if isinstance(value.get("records"), list):
            records = value["records"]
            columns: list[str] = []
            fields = value.get("fields")
            if isinstance(fields, list):
                for field in fields:
                    if isinstance(field, dict) and field.get("name"):
                        columns.append(str(field["name"]))
                    elif isinstance(field, str):
                        columns.append(field)
            normalized: list[dict[str, str]] = []
            for record in records:
                if isinstance(record, dict):
                    for key in record:
                        if str(key) not in columns:
                            columns.append(str(key))
                    normalized.append({str(k): _stringify(v) for k, v in record.items()})
                else:
                    row = record if isinstance(record, list) else [record]
                    normalized.append(
                        {
                            columns[i] if i < len(columns) else f"field{i + 1}": _stringify(cell)
                            for i, cell in enumerate(row)
                        }
                    )
            return columns, normalized
        if isinstance(value.get("rows"), list):
            return _records_from_rows(_as_rows(value["rows"], header=False))
        return [str(key) for key in value], [{str(k): _stringify(v) for k, v in value.items()}]
    if isinstance(value, list):
        if not value:
            return [], []
        if all(isinstance(item, dict) for item in value):
            columns = []
            for item in value:
                for key in item:
                    if str(key) not in columns:
                        columns.append(str(key))
            return columns, [{str(k): _stringify(v) for k, v in item.items()} for item in value]
        return _records_from_rows(_as_rows(value, header=False))
    raise ConversionFailed("Expected a table (a list of rows or records)")


def _sheets_from_value(value: object, default_name: str = "Sheet1") -> list[dict[str, object]]:
    if isinstance(value, dict) and isinstance(value.get("sheets"), list):
        sheets: list[dict[str, object]] = []
        for index, sheet in enumerate(value["sheets"], 1):
            if not isinstance(sheet, dict):
                raise ConversionFailed("Each sheet must be an object with a rows list")
            name = _stringify(sheet.get("name", f"Sheet{index}")) or f"Sheet{index}"
            sheets.append({"name": name, "rows": _as_rows(sheet.get("rows", []))})
        if not sheets:
            raise ConversionFailed("Workbook contains no sheets")
        return sheets
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        return [{"name": default_name, "rows": _as_rows(value["rows"])}]
    return [{"name": default_name, "rows": _as_rows(value)}]


def _pick_sheet(sheets: list[dict[str, object]], choice: str) -> dict[str, object]:
    if not choice:
        return sheets[0]
    if choice.isdigit():
        index = int(choice)
        if 1 <= index <= len(sheets):
            return sheets[index - 1]
        raise ConversionFailed(
            f"sheet={index} is out of range; the workbook has {len(sheets)} worksheet(s)"
        )
    for sheet in sheets:
        if str(sheet["name"]).lower() == choice.lower():
            return sheet
    names = ", ".join(str(sheet["name"]) for sheet in sheets)
    raise ConversionFailed(f"No worksheet named '{choice}'. Available: {names}")


def _flatten_sheets(sheets: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for sheet in sheets:
        lines.append(f"# {sheet['name']}")
        for row in sheet["rows"]:
            lines.append("\t".join(_stringify(cell) for cell in row))
    return "\n".join(lines)


def _pick_first_sheet(sheets: list[dict[str, object]], ctx: ConvertContext) -> dict[str, object]:
    choice = ctx.options.get("sheet", "").strip()
    selected = _pick_sheet(sheets, choice)
    if len(sheets) > 1 and not choice:
        names = ", ".join(str(sheet["name"]) for sheet in sheets)
        ctx.notes.append(
            f"Exported the first worksheet '{selected['name']}'; "
            f"pass -o sheet=NAME to pick another ({names})."
        )
    return selected


def _resolve_part(base: str, reference: str) -> str:
    if reference.startswith("/"):
        return posixpath.normpath(reference.lstrip("/"))
    return posixpath.normpath(posixpath.join(base, reference)) if base else posixpath.normpath(reference)


# ---------------------------------------------------------------------------
# Flat OpenDocument XML (FODT / FODS / FODP)
# ---------------------------------------------------------------------------

_TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_TABLE_NS = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_OFFICE_NS = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"


def _flat_odf_paragraphs(root: ET.Element) -> str:
    lines: list[str] = []
    for node in root.iter():
        if node.tag in {f"{_TEXT_NS}p", f"{_TEXT_NS}h"}:
            value = "".join(node.itertext()).strip()
            if value:
                lines.append(value)
    return "\n".join(lines)


def _odf_repeat(raw: str | None) -> int:
    try:
        return max(1, min(int(raw or "1"), 1000))
    except ValueError:
        return 1


def _flat_odf_cell(cell: ET.Element) -> str:
    paragraphs = ["".join(node.itertext()).strip() for node in cell.iter(f"{_TEXT_NS}p")]
    text = "\n".join(value for value in paragraphs if value)
    kind = cell.attrib.get(f"{_OFFICE_NS}value-type", "")
    attribute = {
        "float": "value",
        "percentage": "value",
        "currency": "value",
        "date": "date-value",
        "time": "time-value",
        "boolean": "boolean-value",
    }.get(kind)
    if attribute:
        return cell.attrib.get(f"{_OFFICE_NS}{attribute}", text) or text
    return text


def _flat_odf_sheets(root: ET.Element) -> list[dict[str, object]]:
    sheets: list[dict[str, object]] = []
    for table in root.iter(f"{_TABLE_NS}table"):
        rows: list[list[str]] = []
        for row in table.iter(f"{_TABLE_NS}table-row"):
            row_repeat = _odf_repeat(row.attrib.get(f"{_TABLE_NS}number-rows-repeated"))
            values: list[str] = []
            for cell in row:
                if cell.tag not in {f"{_TABLE_NS}table-cell", f"{_TABLE_NS}covered-table-cell"}:
                    continue
                column_repeat = _odf_repeat(cell.attrib.get(f"{_TABLE_NS}number-columns-repeated"))
                values.extend([_flat_odf_cell(cell)] * column_repeat)
            while values and not values[-1].strip():
                values.pop()
            if not values and row_repeat > 1:
                continue
            for _ in range(row_repeat):
                if len(rows) >= _MAX_ROWS:
                    break
                rows.append(list(values))
        while rows and not any(cell.strip() for cell in rows[-1]):
            rows.pop()
        sheets.append({"name": table.attrib.get(f"{_TABLE_NS}name", "Sheet"), "rows": rows})
    return sheets


class FlatOdfConverter(Converter):
    name = "flat-odf"
    sources = frozenset({"fodt", "fods", "fodp", "fodg"})
    targets = frozenset({"txt", "md", "json", "csv", "tsv"})
    cost = 6
    pairs = frozenset(
        {(fmt, target) for fmt in ("fodt", "fodp", "fodg") for target in ("txt", "md", "json")}
    ) | frozenset(
        {("fods", target) for target in ("txt", "md", "json", "csv", "tsv")}
    )
    note = "Extract text or worksheets from flat OpenDocument XML (FODT/FODS/FODP/FODG)"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        try:
            root = ET.parse(source).getroot()
        except ET.ParseError as exc:
            raise ConversionFailed(f"Flat OpenDocument file is not valid XML: {exc}")
        if _local(root.tag) != "document":
            raise ConversionFailed(f"{source.name} is not a flat OpenDocument file")
        if fmt == "fods":
            sheets = _flat_odf_sheets(root)
            if not sheets:
                raise ConversionFailed(f"No worksheet found in {source.name}")
            if dst == "json":
                _write_text(target, json.dumps({"type": "fods", "sheets": sheets}, ensure_ascii=False, indent=2))
            elif dst in {"csv", "tsv"}:
                selected = _pick_first_sheet(sheets, ctx)
                _write_text(target, _delimited(selected["rows"], "\t" if dst == "tsv" else ","))
            else:
                _write_text(target, _flatten_sheets(sheets))
            return
        text = _flat_odf_paragraphs(root)
        if dst == "json":
            _write_text(target, json.dumps({"type": fmt, "text": text}, ensure_ascii=False, indent=2))
        else:
            _write_text(target, text)


# ---------------------------------------------------------------------------
# Word 2003 XML (WordprocessingML) and Excel 2003 XML (SpreadsheetML)
# ---------------------------------------------------------------------------

_W_2003_NS = "{http://schemas.microsoft.com/office/word/2003/wordml}"


def _wordml_text(root: ET.Element) -> str:
    paragraphs = list(root.iter(f"{_W_2003_NS}p"))
    if not paragraphs:
        paragraphs = [node for node in root.iter() if _local(node.tag) == "p"]
    lines: list[str] = []
    for paragraph in paragraphs:
        pieces = [
            node.text or ""
            for node in paragraph.iter()
            if _local(node.tag) == "t"
        ]
        value = "".join(pieces).strip()
        if value:
            lines.append(value)
    return "\n".join(lines)


class WordmlConverter(Converter):
    name = "wordml-export"
    sources = frozenset({"wordml"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract paragraphs from Word 2003 WordprocessingML XML"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            root = ET.parse(source).getroot()
        except ET.ParseError as exc:
            raise ConversionFailed(f"WordprocessingML file is not valid XML: {exc}")
        text = _wordml_text(root)
        if ctx.target_ext(target) == "json":
            _write_text(target, json.dumps({"type": "wordml", "text": text}, ensure_ascii=False, indent=2))
        else:
            _write_text(target, text)


def _spreadsheetml_sheets(root: ET.Element) -> list[dict[str, object]]:
    sheets: list[dict[str, object]] = []
    worksheets = [node for node in root.iter() if _local(node.tag) == "Worksheet"]
    for index, worksheet in enumerate(worksheets, 1):
        name = next(
            (value for key, value in worksheet.attrib.items() if _local(key) == "Name"),
            f"Sheet{index}",
        )
        table = next((child for child in worksheet if _local(child.tag) == "Table"), worksheet)
        rows: list[list[str]] = []
        for row_node in table:
            if _local(row_node.tag) != "Row":
                continue
            row_index = next(
                (value for key, value in row_node.attrib.items() if _local(key) == "Index"), ""
            )
            if row_index.isdigit():
                target_index = int(row_index)
                while len(rows) + 1 < target_index and len(rows) < _MAX_ROWS:
                    rows.append([])
            values: list[str] = []
            for cell in row_node:
                if _local(cell.tag) != "Cell":
                    continue
                cell_index = next(
                    (value for key, value in cell.attrib.items() if _local(key) == "Index"), ""
                )
                if cell_index.isdigit():
                    target_col = int(cell_index) - 1
                    while len(values) < target_col and len(values) < _MAX_COLUMNS:
                        values.append("")
                data = next((child for child in cell if _local(child.tag) == "Data"), None)
                if data is None:
                    values.append("")
                else:
                    values.append("".join(data.itertext()).strip())
            while values and not values[-1].strip():
                values.pop()
            if values:
                rows.append(values)
        while rows and not any(cell.strip() for cell in rows[-1]):
            rows.pop()
        sheets.append({"name": name, "rows": rows})
    return sheets


class SpreadsheetmlConverter(Converter):
    name = "spreadsheetml-export"
    sources = frozenset({"spreadsheetml"})
    targets = frozenset({"txt", "md", "json", "csv", "tsv"})
    cost = 5
    note = "Extract worksheets from Excel 2003 SpreadsheetML XML"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            root = ET.parse(source).getroot()
        except ET.ParseError as exc:
            raise ConversionFailed(f"SpreadsheetML file is not valid XML: {exc}")
        sheets = _spreadsheetml_sheets(root)
        if not sheets:
            raise ConversionFailed(f"No worksheet found in {source.name}")
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps({"type": "spreadsheetml", "sheets": sheets}, ensure_ascii=False, indent=2))
        elif dst in {"csv", "tsv"}:
            selected = _pick_first_sheet(sheets, ctx)
            _write_text(target, _delimited(selected["rows"], "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, _flatten_sheets(sheets))


# ---------------------------------------------------------------------------
# XPS and OFD fixed-layout packages
# ---------------------------------------------------------------------------


def _package_pages(path: Path, kind: str) -> list[dict[str, object]]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ConversionFailed(f"{kind.upper()} package is not a readable ZIP archive: {exc}")
    with archive:
        names = archive.namelist()
        lookup = {name.lower(): name for name in names}

        def read_xml(name: str) -> ET.Element | None:
            try:
                return ET.fromstring(archive.read(name))
            except (KeyError, ET.ParseError):
                return None

        page_names: list[str] = []
        if kind == "xps":
            sequence_name = next((name for name in names if name.lower().endswith(".fdseq")), None)
            document_names: list[str] = []
            if sequence_name:
                sequence = read_xml(sequence_name)
                base = posixpath.dirname(sequence_name)
                if sequence is not None:
                    for node in sequence.iter():
                        if _local(node.tag) == "DocumentReference":
                            source = node.attrib.get("Source", "")
                            if source:
                                document_names.append(_resolve_part(base, source))
            if not document_names:
                document_names = sorted(name for name in names if name.lower().endswith(".fdoc"))
            for document_name in document_names:
                document = read_xml(lookup.get(document_name.lower(), document_name))
                if document is None:
                    continue
                base = posixpath.dirname(document_name)
                for node in document.iter():
                    if _local(node.tag) == "PageContent":
                        source = node.attrib.get("Source", "")
                        if source:
                            page_names.append(_resolve_part(base, source))
            if not page_names:
                page_names = sorted(name for name in names if name.lower().endswith(".fpage"))
        else:
            root_name = lookup.get("ofd.xml")
            document_roots: list[str] = []
            if root_name:
                root = read_xml(root_name)
                if root is not None:
                    for node in root.iter():
                        if _local(node.tag) == "DocRoot" and node.text and node.text.strip():
                            document_roots.append(node.text.strip().lstrip("/"))
            if not document_roots:
                document_roots = sorted(
                    name for name in names
                    if name.lower().endswith("document.xml") and "/" in name
                ) or ["Doc_0/Document.xml"]
            for document_root in document_roots:
                document = read_xml(lookup.get(document_root.lower(), document_root))
                if document is None:
                    continue
                base = posixpath.dirname(document_root)
                for node in document.iter():
                    if _local(node.tag) == "Page":
                        location = node.attrib.get("BaseLoc", "")
                        if location:
                            page_names.append(_resolve_part(base, location))
            if not page_names:
                page_names = sorted(
                    name for name in names
                    if name.lower().endswith("content.xml") and "/pages/" in name.lower()
                )

        pages: list[dict[str, object]] = []
        for index, page_name in enumerate(page_names, 1):
            page = read_xml(lookup.get(page_name.lower(), page_name))
            if page is None:
                continue
            if kind == "xps":
                runs = [
                    node.attrib.get("UnicodeString", "")
                    for node in page.iter()
                    if _local(node.tag) == "Glyphs" and node.attrib.get("UnicodeString")
                ]
                text = "\n".join(runs).strip()
            else:
                lines: list[str] = []
                for node in page.iter():
                    if _local(node.tag) == "TextObject":
                        pieces = [
                            "".join(code.itertext()).strip()
                            for code in node.iter()
                            if _local(code.tag) == "TextCode"
                        ]
                        value = "".join(piece for piece in pieces if piece).strip()
                        if value:
                            lines.append(value)
                if not lines:
                    for node in page.iter():
                        if _local(node.tag) == "TextCode":
                            value = "".join(node.itertext()).strip()
                            if value:
                                lines.append(value)
                text = "\n".join(lines).strip()
            pages.append({"number": index, "text": text})
        if not pages:
            raise ConversionFailed(f"{kind.upper()} package contains no pages")
        return pages


def _write_paged_text(target: Path, kind: str, pages: list[dict[str, object]]) -> None:
    chunks = []
    for page in pages:
        text = str(page.get("text", ""))
        chunks.append(f"# Page {page.get('number', 1)}\n\n{text}" if text else f"# Page {page.get('number', 1)}")
    _write_text(target, "\n\n".join(chunks))


class XpsConverter(Converter):
    name = "xps-text"
    sources = frozenset({"xps"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract text from XPS fixed-layout packages (FixedPage Glyphs)"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        pages = _package_pages(source, "xps")
        if ctx.target_ext(target) == "json":
            _write_text(target, json.dumps({"type": "xps", "pages": pages}, ensure_ascii=False, indent=2))
        else:
            _write_paged_text(target, "xps", pages)


class OfdConverter(Converter):
    name = "ofd-text"
    sources = frozenset({"ofd"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract text from OFD fixed-layout documents (TextObject/TextCode)"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        pages = _package_pages(source, "ofd")
        if ctx.target_ext(target) == "json":
            _write_text(target, json.dumps({"type": "ofd", "pages": pages}, ensure_ascii=False, indent=2))
        else:
            _write_paged_text(target, "ofd", pages)


# ---------------------------------------------------------------------------
# SYLK and DIF spreadsheets
# ---------------------------------------------------------------------------


def _sylk_split(line: str) -> list[str]:
    fields: list[str] = []
    current: list[str] = []
    quoted = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            if quoted and index + 1 < len(line) and line[index + 1] == '"':
                current.append('""')
                index += 2
                continue
            quoted = not quoted
            current.append(char)
        elif char == ";" and not quoted:
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    fields.append("".join(current))
    return fields


def _sylk_value(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        return text[1:-1].replace('""', '"')
    return text


def _parse_sylk(text: str) -> list[list[str]]:
    cells: dict[tuple[int, int], str] = {}
    current_x = 0
    current_y = 0
    max_x = 0
    max_y = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        fields = _sylk_split(line)
        kind = fields[0].strip().upper()
        if kind == "E":
            break
        if kind != "C":
            continue
        x = None
        y = None
        value = None
        for field in fields[1:]:
            if not field:
                continue
            code = field[0].upper()
            raw = field[1:]
            if code == "X" and raw.strip().isdigit():
                x = int(raw.strip())
            elif code == "Y" and raw.strip().isdigit():
                y = int(raw.strip())
            elif code == "K":
                value = _sylk_value(raw)
        if x is None:
            x = current_x + 1
        if y is None:
            y = current_y or 1
        current_x, current_y = x, y
        if x < 1 or y < 1 or x > _MAX_COLUMNS or y > _MAX_ROWS:
            raise ConversionFailed(f"SYLK cell coordinate out of range: X{x} Y{y}")
        max_x = max(max_x, x)
        max_y = max(max_y, y)
        if value is not None:
            cells[(y, x)] = value
    if max_x == 0 or max_y == 0:
        return []
    rows = [["" for _ in range(max_x)] for _ in range(max_y)]
    for (y, x), value in cells.items():
        rows[y - 1][x - 1] = value
    while rows and not any(cell != "" for cell in rows[-1]):
        rows.pop()
    return rows


def _sylk_cell(value: str) -> str:
    if "\n" in value or "\r" in value:
        value = re.sub(r"\s*[\r\n]+\s*", " ", value)
    if _NUMBER.match(value):
        return value
    if value in {"TRUE", "FALSE"}:
        return value
    return '"' + value.replace('"', '""') + '"'


def _write_sylk(rows: list[list[str]]) -> str:
    lines = ["ID;P"]
    column_count = max((len(row) for row in rows), default=0)
    lines.append(f"B;Y{len(rows)};X{column_count}")
    for row_index, row in enumerate(rows, 1):
        for column_index, cell in enumerate(row, 1):
            value = _stringify(cell)
            if value == "":
                continue
            lines.append(f"C;Y{row_index};X{column_index};K{_sylk_cell(value)}")
    lines.append("E")
    return "\n".join(lines) + "\n"


class SylkConverter(Converter):
    name = "sylk-convert"
    sources = frozenset({"sylk", "csv", "tsv", "json"})
    targets = frozenset({"sylk", "csv", "tsv", "json", "txt", "md"})
    cost = 5
    pairs = frozenset(
        {("sylk", target) for target in ("csv", "tsv", "json", "txt", "md")}
    ) | frozenset(
        {(source, "sylk") for source in ("csv", "tsv", "json")}
    )
    note = "Convert SYLK spreadsheets to and from CSV/TSV/JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "sylk":
            rows = _parse_sylk(_read_text(source))
            if dst == "json":
                _write_text(target, json.dumps({"type": "sylk", "rows": rows}, ensure_ascii=False, indent=2))
            elif dst in {"csv", "tsv"}:
                _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
            else:
                _write_text(target, "\n".join("\t".join(row) for row in rows))
            return
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        _write_text(target, _write_sylk(rows))


def _dif_unquote(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        return text[1:-1].replace('""', '"')
    return text


def _parse_dif(text: str) -> list[list[str]]:
    lines = [line.rstrip("\r") for line in text.split("\n")]
    index = 0
    seen_table = False
    in_data = False
    rows: list[list[str]] = []
    current_row: list[str] | None = None
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        keyword = line.upper()
        if not in_data:
            if keyword == "TABLE":
                seen_table = True
                index += 3
                continue
            if keyword in {"VECTORS", "TUPLES"}:
                index += 3
                continue
            if keyword == "DATA":
                in_data = True
                index += 3
                continue
            index += 3
            continue
        if keyword in {"BOT", "EOD"}:
            index += 1
            if keyword == "BOT":
                current_row = []
                rows.append(current_row)
            else:
                break
            continue
        parts = line.split(",", 1)
        if len(parts) != 2:
            raise ConversionFailed(f"Malformed DIF data record: {line!r}")
        try:
            kind = int(parts[0].strip())
        except ValueError:
            raise ConversionFailed(f"Malformed DIF data record: {line!r}")
        second = parts[1].strip()
        index += 1
        if index >= len(lines):
            raise ConversionFailed("Unexpected end of DIF file")
        payload = lines[index].strip()
        index += 1
        if kind == -1:
            marker = payload.upper()
            if marker == "BOT":
                current_row = []
                rows.append(current_row)
            elif marker == "EOD":
                break
            continue
        if current_row is None:
            current_row = []
            rows.append(current_row)
        if kind == 1:
            current_row.append(_dif_unquote(payload))
        elif kind == 0:
            token = payload.upper()
            if token == "V":
                current_row.append(second)
            elif token in {"TRUE", "FALSE"}:
                current_row.append(token)
            elif token in {"NA", "ERROR"}:
                current_row.append("")
            else:
                current_row.append(second)
        else:
            current_row.append(_dif_unquote(payload))
    if not seen_table:
        raise ConversionFailed("Not a DIF file: missing TABLE header")
    while rows and not any(cell != "" for cell in rows[-1]):
        rows.pop()
    for row in rows:
        while row and row[-1] == "":
            row.pop()
    return rows


def _write_dif(rows: list[list[str]], topic: str = "Sheet1") -> str:
    column_count = max((len(row) for row in rows), default=0)
    lines = [
        "TABLE", "0,1", '"' + topic.replace('"', '""') + '"',
        "VECTORS", f"0,{column_count}", '""',
        "TUPLES", f"0,{len(rows)}", '""',
        "DATA", "0,0", '""',
    ]
    for row in rows:
        lines.extend(["-1,0", "BOT"])
        for cell in row:
            value = _stringify(cell)
            if "\n" in value or "\r" in value:
                value = re.sub(r"\s*[\r\n]+\s*", " ", value)
            if value == "":
                lines.extend(["1,0", '""'])
            elif _NUMBER.match(value):
                lines.extend([f"0,{value}", "V"])
            else:
                lines.extend(["1,0", '"' + value.replace('"', '""') + '"'])
    lines.extend(["-1,0", "EOD"])
    return "\n".join(lines) + "\n"


class DifConverter(Converter):
    name = "dif-convert"
    sources = frozenset({"dif", "csv", "tsv", "json"})
    targets = frozenset({"dif", "csv", "tsv", "json", "txt", "md"})
    cost = 5
    pairs = frozenset(
        {("dif", target) for target in ("csv", "tsv", "json", "txt", "md")}
    ) | frozenset(
        {(source, "dif") for source in ("csv", "tsv", "json")}
    )
    note = "Convert Data Interchange Format spreadsheets to and from CSV/TSV/JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "dif":
            rows = _parse_dif(_read_text(source))
            if dst == "json":
                _write_text(target, json.dumps({"type": "dif", "rows": rows}, ensure_ascii=False, indent=2))
            elif dst in {"csv", "tsv"}:
                _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
            else:
                _write_text(target, "\n".join("\t".join(row) for row in rows))
            return
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        _write_text(target, _write_dif(rows))


# ---------------------------------------------------------------------------
# dBASE DBF
# ---------------------------------------------------------------------------

_DBF_VERSIONS = {0x02, 0x03, 0x04, 0x05, 0x30, 0x31, 0x32, 0x43, 0x63, 0x83, 0x8B, 0x8E, 0xCB, 0xF5, 0xFB}


def _parse_dbf(data: bytes) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    if len(data) < 33:
        raise ConversionFailed("DBF file is too short")
    version = data[0]
    if version not in _DBF_VERSIONS:
        raise ConversionFailed(f"Unsupported DBF version byte: 0x{version:02X}")
    record_count = int.from_bytes(data[4:8], "little")
    header_len = int.from_bytes(data[8:10], "little")
    record_len = int.from_bytes(data[10:12], "little")
    if header_len < 33 or header_len > len(data) or record_len < 1:
        raise ConversionFailed("Invalid DBF header lengths")
    fields: list[dict[str, object]] = []
    offset = 32
    while offset + 32 <= header_len - 1:
        if data[offset] == 0x0D:
            break
        descriptor = data[offset:offset + 32]
        name = descriptor[:11].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
        fields.append(
            {
                "name": name or f"field{len(fields) + 1}",
                "type": chr(descriptor[11]),
                "length": descriptor[16],
                "decimals": descriptor[17],
            }
        )
        offset += 32
    if not fields:
        raise ConversionFailed("DBF file has no field descriptors")
    records: list[dict[str, str]] = []
    position = header_len
    for _ in range(min(record_count, _MAX_ROWS)):
        if position + record_len > len(data):
            break
        raw = data[position:position + record_len]
        position += record_len
        if raw[:1] == b"\x1a":
            break
        if raw[:1] == b"*":
            continue
        cursor = 1
        record: dict[str, str] = {}
        for field in fields:
            length = int(field["length"])
            chunk = raw[cursor:cursor + length]
            cursor += length
            text = chunk.decode("utf-8", errors="replace").rstrip("\x00 ")
            if field["type"] in {"N", "F"}:
                text = text.strip()
            elif field["type"] == "L":
                text = {"T": "TRUE", "Y": "TRUE", "F": "FALSE", "N": "FALSE"}.get(text.upper()[:1], "")
            record[str(field["name"])] = text
        records.append(record)
    return fields, records


def _dbf_pad(value: str, length: int, numeric: bool) -> bytes:
    if numeric:
        raw = value.encode("ascii", "replace")[:length]
        return raw.rjust(length, b" ")
    raw = value.encode("utf-8")
    while len(raw) > length:
        value = value[:-1]
        raw = value.encode("utf-8")
    return raw.ljust(length, b" ")


def _write_dbf(columns: list[str], records: list[dict[str, str]]) -> bytes:
    fields: list[dict[str, object]] = []
    used: set[str] = set()
    for column in columns:
        base = re.sub(r"[^A-Za-z0-9_]", "_", _stringify(column)).strip("_").upper() or "FIELD"
        name = base[:10]
        suffix = 1
        while name.lower() in used:
            suffix += 1
            name = (base[:10 - len(str(suffix))] + str(suffix))[:10]
        used.add(name.lower())
        values = [_stringify(record.get(column, "")) for record in records]
        nonempty = [value for value in values if value != ""]
        numeric = bool(nonempty) and all(_NUMBER.match(value) for value in nonempty)
        if numeric:
            decimals = 0
            for value in nonempty:
                if "." in value:
                    decimals = max(decimals, len(value.split(".", 1)[1]))
            length = min(19, max(1, max(len(value) for value in nonempty), decimals + 2 if decimals else 1))
            fields.append(
                {"name": name, "source": column, "type": "N", "length": length, "decimals": min(decimals, 15)}
            )
        else:
            length = min(254, max([1] + [len(value.encode("utf-8")) for value in values]))
            fields.append({"name": name, "source": column, "type": "C", "length": length, "decimals": 0})
    record_len = 1 + sum(int(field["length"]) for field in fields)
    header_len = 32 + 32 * len(fields) + 1
    if record_len > 65535 or header_len > 65535:
        raise ConversionFailed("DBF table is too wide for the format")
    today = date.today()
    header = bytearray(32)
    header[0] = 0x03
    header[1] = max(0, today.year - 1900) & 0xFF
    header[2] = today.month
    header[3] = today.day
    header[4:8] = len(records).to_bytes(4, "little")
    header[8:10] = header_len.to_bytes(2, "little")
    header[10:12] = record_len.to_bytes(2, "little")
    chunks = [bytes(header)]
    for field in fields:
        descriptor = bytearray(32)
        encoded_name = str(field["name"]).encode("ascii", "replace")[:11]
        descriptor[:len(encoded_name)] = encoded_name
        descriptor[11] = ord(str(field["type"]))
        descriptor[16] = int(field["length"])
        descriptor[17] = int(field["decimals"])
        chunks.append(bytes(descriptor))
    chunks.append(b"\x0d")
    for record in records:
        row = bytearray(b" ")
        for field in fields:
            value = _stringify(record.get(str(field["source"]), ""))
            numeric = field["type"] == "N"
            if numeric and value == "":
                row.extend(b" " * int(field["length"]))
            else:
                row.extend(_dbf_pad(value, int(field["length"]), numeric))
        chunks.append(bytes(row))
    chunks.append(b"\x1a")
    return b"".join(chunks)


class DbfConverter(Converter):
    name = "dbf-convert"
    sources = frozenset({"dbf", "csv", "tsv", "json"})
    targets = frozenset({"dbf", "csv", "tsv", "json", "txt", "md"})
    cost = 5
    pairs = frozenset(
        {("dbf", target) for target in ("csv", "tsv", "json", "txt", "md")}
    ) | frozenset(
        {(source, "dbf") for source in ("csv", "tsv", "json")}
    )
    note = "Convert dBASE DBF tables to and from CSV/TSV/JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "dbf":
            fields, records = _parse_dbf(source.read_bytes())
            columns = [str(field["name"]) for field in fields]
            rows = [columns] + [[record.get(column, "") for column in columns] for record in records]
            if dst == "json":
                _write_text(
                    target,
                    json.dumps(
                        {"type": "dbf", "fields": fields, "records": records},
                        ensure_ascii=False,
                        indent=2,
                    ),
                )
            elif dst in {"csv", "tsv"}:
                _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
            else:
                _write_text(target, "\n".join("\t".join(row) for row in rows))
            return
        if src == "json":
            columns, records = _records_from_value(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            columns, records = _records_from_rows(rows)
        if not columns:
            raise ConversionFailed(f"Cannot create a DBF table from empty input: {source.name}")
        target.write_bytes(_write_dbf(columns, records))


# ---------------------------------------------------------------------------
# Gnumeric workbooks
# ---------------------------------------------------------------------------


def _gnumeric_sheets(path: Path) -> list[dict[str, object]]:
    try:
        with gzip.open(path, "rb") as handle:
            root = ET.fromstring(handle.read())
    except (OSError, EOFError, ET.ParseError) as exc:
        raise ConversionFailed(f"Not a readable Gnumeric workbook: {exc}")
    if _local(root.tag) != "gnumeric":
        raise ConversionFailed("Not a Gnumeric workbook: missing <gnumeric> root")
    sheets: list[dict[str, object]] = []
    for index, sheet in enumerate((node for node in root if _local(node.tag) == "Sheet"), 1):
        name = f"Sheet{index}"
        name_found = False
        cells: dict[tuple[int, int], str] = {}
        max_row = 0
        max_col = 0
        for node in sheet.iter():
            local = _local(node.tag)
            if local == "Name" and not name_found and node.text and node.text.strip():
                name = node.text.strip()
                name_found = True
            elif local == "Cell":
                row_attr = node.attrib.get("Row", node.attrib.get("row"))
                col_attr = node.attrib.get("Col", node.attrib.get("col"))
                if row_attr is None or col_attr is None:
                    continue
                try:
                    row_index = int(row_attr)
                    col_index = int(col_attr)
                except ValueError:
                    continue
                if row_index < 0 or col_index < 0 or row_index >= _MAX_ROWS or col_index >= _MAX_COLUMNS:
                    continue
                value = node.attrib.get("Value")
                if value is None:
                    value_node = next((child for child in node if _local(child.tag) == "v"), None)
                    value = (value_node.text or "") if value_node is not None else ""
                cells[(row_index, col_index)] = value
                max_row = max(max_row, row_index)
                max_col = max(max_col, col_index)
        rows: list[list[str]] = []
        for row_index in range(max_row + 1):
            row = [cells.get((row_index, col_index), "") for col_index in range(max_col + 1)]
            while row and row[-1] == "":
                row.pop()
            rows.append(row)
        while rows and not any(cell != "" for cell in rows[-1]):
            rows.pop()
        sheets.append({"name": name, "rows": rows})
    if not sheets:
        raise ConversionFailed("Gnumeric workbook contains no sheets")
    return sheets


def _write_gnumeric(sheets: list[dict[str, object]]) -> bytes:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gnumeric xmlns="http://www.gnumeric.org/v10.dtd">',
    ]
    for sheet in sheets:
        lines.append("  <Sheet>")
        lines.append(f"    <Name>{xml_escape(_stringify(sheet.get('name', 'Sheet1')))}</Name>")
        lines.append("    <Data>")
        for row_index, row in enumerate(sheet.get("rows", [])):
            for col_index, cell in enumerate(row):
                value = _stringify(cell)
                if value == "":
                    continue
                if _NUMBER.match(value):
                    lines.append(
                        f'      <Cell Row="{row_index}" Col="{col_index}"><v>{xml_escape(value)}</v></Cell>'
                    )
                else:
                    lines.append(
                        f"      <Cell Row=\"{row_index}\" Col=\"{col_index}\" Value={quoteattr(value)}/>"
                    )
        lines.append("    </Data>")
        lines.append("  </Sheet>")
    lines.append("</gnumeric>")
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), mtime=0)


class GnumericConverter(Converter):
    name = "gnumeric-convert"
    sources = frozenset({"gnumeric", "csv", "tsv", "json"})
    targets = frozenset({"gnumeric", "csv", "tsv", "json", "txt", "md"})
    cost = 5
    pairs = frozenset(
        {("gnumeric", target) for target in ("csv", "tsv", "json", "txt", "md")}
    ) | frozenset(
        {(source, "gnumeric") for source in ("csv", "tsv", "json")}
    )
    note = "Convert Gnumeric XML workbooks to and from CSV/TSV/JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "gnumeric":
            sheets = _gnumeric_sheets(source)
            if dst == "json":
                _write_text(target, json.dumps({"type": "gnumeric", "sheets": sheets}, ensure_ascii=False, indent=2))
            elif dst in {"csv", "tsv"}:
                selected = _pick_first_sheet(sheets, ctx)
                _write_text(target, _delimited(selected["rows"], "\t" if dst == "tsv" else ","))
            else:
                _write_text(target, _flatten_sheets(sheets))
            return
        if src == "json":
            sheets = _sheets_from_value(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            sheets = [{"name": "Sheet1", "rows": rows}]
        target.write_bytes(_write_gnumeric(sheets))


# ---------------------------------------------------------------------------
# Visio VSDX and draw.io diagrams
# ---------------------------------------------------------------------------


def _visio_pages(path: Path) -> list[dict[str, object]]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ConversionFailed(f"Visio drawing is not a readable ZIP archive: {exc}")
    with archive:
        names = archive.namelist()

        def read_xml(name: str) -> ET.Element | None:
            try:
                return ET.fromstring(archive.read(name))
            except (KeyError, ET.ParseError):
                return None

        targets: dict[str, str] = {}
        rels = read_xml("visio/pages/_rels/pages.xml.rels")
        if rels is not None:
            for rel in rels:
                rel_id = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if rel_id and target:
                    targets[rel_id] = _resolve_part("visio/pages", target)
        page_entries: list[tuple[str, str | None]] = []
        pages_root = read_xml("visio/pages/pages.xml")
        if pages_root is not None:
            for node in pages_root.iter():
                if _local(node.tag) != "Page":
                    continue
                name = node.attrib.get("Name") or node.attrib.get("NameU") or f"Page {len(page_entries) + 1}"
                rel_id = ""
                for child in node.iter():
                    if _local(child.tag) == "Rel":
                        for key, value in child.attrib.items():
                            if _local(key) == "id":
                                rel_id = value
                page_entries.append((name, targets.get(rel_id)))
        if not page_entries:
            for name in sorted(
                item for item in names if re.fullmatch(r"visio/pages/page\d+\.xml", item.lower())
            ):
                page_entries.append((f"Page {len(page_entries) + 1}", name))
        pages: list[dict[str, object]] = []
        for index, (name, page_name) in enumerate(page_entries, 1):
            if not page_name:
                continue
            page_root = read_xml(page_name)
            if page_root is None:
                continue
            shapes: list[dict[str, object]] = []
            connects: list[dict[str, str]] = []
            for node in page_root.iter():
                local = _local(node.tag)
                if local == "Shape":
                    texts = [
                        "".join(child.itertext()).strip()
                        for child in node
                        if _local(child.tag) == "Text"
                    ]
                    cells = {
                        child.attrib.get("N") or child.attrib.get("Name", ""): child.attrib.get("V", "")
                        for child in node
                        if _local(child.tag) == "Cell"
                        and (child.attrib.get("N") or child.attrib.get("Name"))
                    }
                    shapes.append(
                        {
                            "id": node.attrib.get("ID", ""),
                            "name": node.attrib.get("NameU") or node.attrib.get("Name", ""),
                            "type": node.attrib.get("Type", ""),
                            "text": "\n".join(text for text in texts if text),
                            "cells": cells,
                        }
                    )
                elif local == "Connect":
                    connects.append(
                        {
                            "from": node.attrib.get("FromSheet", ""),
                            "from_cell": node.attrib.get("FromCell", ""),
                            "to": node.attrib.get("ToSheet", ""),
                            "to_cell": node.attrib.get("ToCell", ""),
                        }
                    )
            pages.append({"number": index, "name": name, "shapes": shapes, "connects": connects})
        if not pages:
            raise ConversionFailed("Visio drawing contains no readable pages")
        return pages


class VsdxConverter(Converter):
    name = "vsdx-export"
    sources = frozenset({"vsdx"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract shapes, text and connectors from Visio VSDX drawings"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        pages = _visio_pages(source)
        if ctx.target_ext(target) == "json":
            _write_text(target, json.dumps({"type": "vsdx", "pages": pages}, ensure_ascii=False, indent=2))
            return
        chunks: list[str] = []
        for page in pages:
            lines = [f"# {page['name']}"]
            for shape in page["shapes"]:
                text = str(shape.get("text", ""))
                if text:
                    lines.append(f"- {text}" if ctx.target_ext(target) == "md" else text)
            chunks.append("\n".join(lines))
        _write_text(target, "\n\n".join(chunks))


def _number_or_text(value: str) -> object:
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _decode_drawio_payload(raw: str) -> ET.Element:
    try:
        compressed = base64.b64decode(raw)
        inflated = zlib.decompress(compressed, -15)
        return ET.fromstring(urllib.parse.unquote(inflated.decode("utf-8")))
    except Exception as exc:
        raise ConversionFailed(f"Cannot decode compressed draw.io page: {exc}")


def _drawio_pages(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"draw.io file is not valid XML: {exc}")
    diagrams: list[tuple[ET.Element, str, str]] = []
    if _local(root.tag) == "mxGraphModel":
        diagrams.append((root, "", "Page-1"))
    else:
        for node in root.iter():
            if _local(node.tag) != "diagram":
                continue
            name = node.attrib.get("name") or f"Page-{len(diagrams) + 1}"
            model = next((child for child in node if _local(child.tag) == "mxGraphModel"), None)
            if model is None:
                raw = "".join(node.itertext()).strip()
                if raw:
                    model = _decode_drawio_payload(raw)
            if model is not None:
                diagrams.append((model, node.attrib.get("id", ""), name))
        if not diagrams and _local(root.tag) == "mxfile":
            model = next((node for node in root.iter() if _local(node.tag) == "mxGraphModel"), None)
            if model is not None:
                diagrams.append((model, "", "Page-1"))
    pages: list[dict[str, object]] = []
    for model, page_id, name in diagrams:
        cells: list[dict[str, object]] = []
        for node in model.iter():
            if _local(node.tag) != "mxCell":
                continue
            cell: dict[str, object] = {
                "id": node.attrib.get("id", ""),
                "value": node.attrib.get("value", ""),
                "style": node.attrib.get("style", ""),
                "parent": node.attrib.get("parent", ""),
                "vertex": node.attrib.get("vertex") == "1",
                "edge": node.attrib.get("edge") == "1",
            }
            if node.attrib.get("source"):
                cell["source"] = node.attrib["source"]
            if node.attrib.get("target"):
                cell["target"] = node.attrib["target"]
            geometry = next((child for child in node if _local(child.tag) == "mxGeometry"), None)
            if geometry is not None:
                geo: dict[str, object] = {}
                for key in ("x", "y", "width", "height"):
                    if key in geometry.attrib:
                        geo[key] = _number_or_text(geometry.attrib[key])
                if geometry.attrib.get("relative") == "1":
                    geo["relative"] = True
                cell["geometry"] = geo
            cells.append(cell)
        pages.append({"id": page_id or model.attrib.get("id", ""), "name": name, "cells": cells})
    if not pages:
        raise ConversionFailed("draw.io file contains no diagram pages")
    return pages


def _drawio_plain_text(value: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", html_lib.unescape(text)).strip()


def _write_drawio(pages: list[dict[str, object]]) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<mxfile host="convert-anything">']
    for index, page in enumerate(pages, 1):
        page_id = _stringify(page.get("id", "")) or f"page-{index}"
        name = _stringify(page.get("name", f"Page-{index}")) or f"Page-{index}"
        lines.append(f"  <diagram id={quoteattr(page_id)} name={quoteattr(name)}>")
        lines.append('    <mxGraphModel><root>')
        cells = page.get("cells")
        if not isinstance(cells, list):
            raise ConversionFailed("Each draw.io page needs a cells list")
        ids = {str(cell.get("id", "")) for cell in cells if isinstance(cell, dict)}
        if "0" not in ids:
            lines.append('      <mxCell id="0"/>')
        if "1" not in ids:
            lines.append('      <mxCell id="1" parent="0"/>')
        for cell in cells:
            if not isinstance(cell, dict):
                raise ConversionFailed("Each draw.io cell must be an object")
            cell_id = _stringify(cell.get("id", ""))
            if not cell_id:
                raise ConversionFailed("Each draw.io cell needs an id")
            attributes = [f"id={quoteattr(cell_id)}"]
            if cell.get("value"):
                attributes.append(f"value={quoteattr(_stringify(cell['value']))}")
            if cell.get("style"):
                attributes.append(f"style={quoteattr(_stringify(cell['style']))}")
            if cell.get("parent") not in (None, ""):
                attributes.append(f"parent={quoteattr(_stringify(cell['parent']))}")
            if cell.get("source"):
                attributes.append(f"source={quoteattr(_stringify(cell['source']))}")
            if cell.get("target"):
                attributes.append(f"target={quoteattr(_stringify(cell['target']))}")
            if cell.get("vertex"):
                attributes.append('vertex="1"')
            if cell.get("edge"):
                attributes.append('edge="1"')
            geometry = cell.get("geometry")
            if isinstance(geometry, dict) and geometry:
                geo_attrs = []
                for key in ("x", "y", "width", "height"):
                    if key in geometry:
                        geo_attrs.append(f"{key}={quoteattr(_stringify(geometry[key]))}")
                if geometry.get("relative"):
                    geo_attrs.append('relative="1"')
                geo_attrs.append('as="geometry"')
                lines.append(f"        <mxCell {' '.join(attributes)}>")
                lines.append(f"          <mxGeometry {' '.join(geo_attrs)}/>")
                lines.append("        </mxCell>")
            else:
                lines.append(f"        <mxCell {' '.join(attributes)}/>")
        lines.append("      </root></mxGraphModel>")
        lines.append("  </diagram>")
    lines.append("</mxfile>")
    return "\n".join(lines) + "\n"


class DrawioConverter(Converter):
    name = "drawio-convert"
    sources = frozenset({"drawio", "json"})
    targets = frozenset({"drawio", "json", "txt", "md"})
    cost = 5
    pairs = frozenset(
        {("drawio", target) for target in ("json", "txt", "md")}
    ) | frozenset({("json", "drawio")})
    note = "Convert draw.io / diagrams.net XML diagrams to and from JSON"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "drawio":
            pages = _drawio_pages(_read_text(source))
            if dst == "json":
                _write_text(target, json.dumps({"type": "drawio", "pages": pages}, ensure_ascii=False, indent=2))
                return
            chunks: list[str] = []
            for page in pages:
                lines = [f"# {page['name']}"]
                for cell in page["cells"]:
                    value = _drawio_plain_text(_stringify(cell.get("value", "")))
                    if value:
                        lines.append(f"- {value}" if dst == "md" else value)
                chunks.append("\n".join(lines))
            _write_text(target, "\n\n".join(chunks))
            return
        value = json.loads(_read_text(source))
        if isinstance(value, dict) and isinstance(value.get("pages"), list):
            pages = value["pages"]
        elif isinstance(value, dict) and isinstance(value.get("cells"), list):
            pages = [{"id": "page-1", "name": "Page-1", "cells": value["cells"]}]
        elif isinstance(value, list):
            pages = [{"id": "page-1", "name": "Page-1", "cells": value}]
        else:
            raise ConversionFailed("Expected a draw.io JSON document with a pages or cells list")
        _write_text(target, _write_drawio(pages))


# ---------------------------------------------------------------------------
# Outlook MSG (OLE compound file)
# ---------------------------------------------------------------------------

_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_END_OF_CHAIN = 0xFFFFFFFA
_MSG_UNICODE_PROPS = {"0037", "1000", "0C1A", "0C1F", "0E04", "0E03", "0E02", "1013"}


class _CfbReader:
    def __init__(self, data: bytes) -> None:
        if len(data) < 512 or data[:8] != _CFB_MAGIC:
            raise ConversionFailed("Not an OLE compound file")
        self.data = data
        self.sector_size = 1 << struct.unpack_from("<H", data, 30)[0]
        self.mini_sector_size = 1 << struct.unpack_from("<H", data, 32)[0]
        if self.sector_size not in (512, 4096) or self.mini_sector_size != 64:
            raise ConversionFailed("Unsupported compound file sector size")
        self.num_fat = struct.unpack_from("<I", data, 44)[0]
        self.dir_start = struct.unpack_from("<I", data, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        self.mini_fat_start = struct.unpack_from("<I", data, 60)[0]
        self.num_mini_fat = struct.unpack_from("<I", data, 64)[0]
        difat = list(struct.unpack_from("<109I", data, 76))
        difat_start = struct.unpack_from("<I", data, 68)[0]
        num_difat = struct.unpack_from("<I", data, 72)[0]
        sector = difat_start
        for _ in range(min(num_difat, 64)):
            if sector >= _END_OF_CHAIN:
                break
            chunk = self._sector(sector)
            entries = struct.unpack("<" + "I" * (len(chunk) // 4), chunk)
            difat.extend(entries[:-1])
            sector = entries[-1]
        fat_sectors = [item for item in difat if item < _END_OF_CHAIN][: self.num_fat]
        fat_bytes = b"".join(self._sector(item) for item in fat_sectors)
        self.fat = list(struct.unpack("<" + "I" * (len(fat_bytes) // 4), fat_bytes))
        self.entries = self._read_directory()
        if not self.entries or self.entries[0]["type"] != 5:
            raise ConversionFailed("Compound file has no root directory entry")
        root = self.entries[0]
        self.mini_stream = self._read_chain(root["start"], root["size"]) if root["size"] else b""
        if self.mini_fat_start < _END_OF_CHAIN and self.num_mini_fat:
            raw = self._read_chain(self.mini_fat_start, self.num_mini_fat * self.sector_size)
            self.mini_fat = list(struct.unpack("<" + "I" * (len(raw) // 4), raw))
        else:
            self.mini_fat = []

    def _sector(self, index: int) -> bytes:
        start = (index + 1) * self.sector_size
        return self.data[start:start + self.sector_size]

    def _read_chain(self, start: int, size: int | None = None) -> bytes:
        chunks: list[bytes] = []
        sector = start
        seen: set[int] = set()
        while sector < _END_OF_CHAIN and sector not in seen and len(seen) < 100000:
            seen.add(sector)
            chunk = self._sector(sector)
            if not chunk:
                break
            chunks.append(chunk)
            if sector >= len(self.fat):
                break
            sector = self.fat[sector]
        raw = b"".join(chunks)
        return raw[:size] if size is not None else raw

    def _read_mini_chain(self, start: int, size: int) -> bytes:
        chunks: list[bytes] = []
        sector = start
        seen: set[int] = set()
        while sector < _END_OF_CHAIN and sector not in seen and len(seen) < 100000:
            seen.add(sector)
            offset = sector * self.mini_sector_size
            chunk = self.mini_stream[offset:offset + self.mini_sector_size]
            if not chunk:
                break
            chunks.append(chunk)
            if sector >= len(self.mini_fat):
                break
            sector = self.mini_fat[sector]
        return b"".join(chunks)[:size]

    def _read_directory(self) -> list[dict[str, object]]:
        raw = self._read_chain(self.dir_start)
        entries: list[dict[str, object]] = []
        for offset in range(0, len(raw) - 127, 128):
            chunk = raw[offset:offset + 128]
            name_len = struct.unpack_from("<H", chunk, 64)[0]
            if 2 <= name_len <= 64:
                name = chunk[:name_len - 2].decode("utf-16-le", errors="replace")
            else:
                name = ""
            entry_type = chunk[66]
            start = struct.unpack_from("<I", chunk, 116)[0]
            size = struct.unpack_from("<Q", chunk, 120)[0]
            if self.sector_size == 512:
                size &= 0xFFFFFFFF
            entries.append({"name": name, "type": entry_type, "start": start, "size": size})
        return entries

    def read(self, entry: dict[str, object]) -> bytes:
        size = int(entry["size"])
        if size == 0:
            return b""
        if size < self.mini_cutoff and entry["type"] != 5:
            return self._read_mini_chain(int(entry["start"]), size)
        return self._read_chain(int(entry["start"]), size)


def _filetime_to_iso(value: object) -> str:
    try:
        ticks = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if ticks <= 0:
        return ""
    seconds = ticks / 10_000_000 - 11_644_473_600
    if seconds <= 0:
        return ""
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return ""


def _msg_properties(reader: _CfbReader) -> dict[str, object]:
    props: dict[str, object] = {}
    for entry in reader.entries:
        if entry["type"] != 2:
            continue
        match = re.fullmatch(r"__substg1\.0_([0-9A-Fa-f]{4})(001F|001E|0102)", str(entry["name"]))
        if not match:
            continue
        prop = match.group(1).upper()
        kind = match.group(2)
        try:
            raw = reader.read(entry)
        except Exception:
            continue
        if kind == "001F":
            value: object = raw.decode("utf-16-le", errors="replace").rstrip("\x00")
        elif kind == "001E":
            value = raw.decode("cp1252", errors="replace").rstrip("\x00")
        else:
            value = raw
        if prop not in props or (kind == "001F" and prop in _MSG_UNICODE_PROPS):
            props[prop] = value
    property_entry = next(
        (entry for entry in reader.entries if entry["type"] == 2 and entry["name"] == "__properties_version1.0"),
        None,
    )
    if property_entry is not None:
        raw = reader.read(property_entry)
        for offset in range(32, len(raw) - 15, 16):
            tag = int.from_bytes(raw[offset:offset + 4], "little")
            prop_id = tag & 0xFFFF
            prop_type = (tag >> 16) & 0xFFFF
            if prop_id in {0x0039, 0x0E06} and prop_type == 0x0040:
                props.setdefault(
                    f"filetime_{prop_id:04X}",
                    int.from_bytes(raw[offset + 8:offset + 16], "little"),
                )
    return props


def _msg_text(props: dict[str, object], prop: str) -> str:
    value = props.get(prop)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").rstrip("\x00")
    if isinstance(value, str):
        return value
    return ""


def _msg_attachments(reader: _CfbReader) -> list[dict[str, object]]:
    names: list[str] = []
    sizes: list[int] = []
    display_names: list[str] = []
    for entry in reader.entries:
        if entry["type"] != 2:
            continue
        name = str(entry["name"])
        if name == "__substg1.0_3707001F":
            names.append(reader.read(entry).decode("utf-16-le", errors="replace").rstrip("\x00"))
        elif name == "__substg1.0_3707001E":
            names.append(reader.read(entry).decode("cp1252", errors="replace").rstrip("\x00"))
        elif name == "__substg1.0_3704001F":
            display_names.append(reader.read(entry).decode("utf-16-le", errors="replace").rstrip("\x00"))
        elif name == "__substg1.0_37010102":
            sizes.append(int(entry["size"]))
    if not names:
        names = display_names
    attachments: list[dict[str, object]] = []
    for index in range(max(len(names), len(sizes))):
        attachment: dict[str, object] = {
            "name": names[index] if index < len(names) else f"attachment-{index + 1}",
            "size": sizes[index] if index < len(sizes) else 0,
        }
        attachments.append(attachment)
    return attachments


def _parse_msg(path: Path) -> dict[str, object]:
    reader = _CfbReader(path.read_bytes())
    props = _msg_properties(reader)
    subject = _msg_text(props, "0037")
    sender = _msg_text(props, "0C1A")
    sender_email = _msg_text(props, "0C1F")
    to = _msg_text(props, "0E04")
    cc = _msg_text(props, "0E03")
    bcc = _msg_text(props, "0E02")
    body = _msg_text(props, "1000")
    html = _msg_text(props, "1013")
    sent_at = _filetime_to_iso(props.get("filetime_0039") or props.get("filetime_0E06"))
    if not body and html:
        body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_lib.unescape(html))).strip()
    attachments = _msg_attachments(reader)
    if not (subject or sender or sender_email or body or html or attachments):
        raise ConversionFailed("MSG file contains no readable message properties")
    return {
        "type": "msg",
        "subject": subject,
        "sender": sender,
        "sender_email": sender_email,
        "to": to,
        "cc": cc,
        "bcc": bcc,
        "date": sent_at,
        "body": body,
        "html": html,
        "attachments": attachments,
    }


class MsgConverter(Converter):
    name = "msg-text"
    sources = frozenset({"msg"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract subject, headers, body and attachment metadata from Outlook MSG files"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        message = _parse_msg(source)
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(message, ensure_ascii=False, indent=2))
            return
        sender = str(message["sender"])
        if message["sender_email"]:
            sender = f"{sender} <{message['sender_email']}>" if sender else str(message["sender_email"])
        if dst == "md":
            lines = [f"# {message['subject'] or '(no subject)'}", ""]
            for label, key in (("From", None), ("To", "to"), ("Cc", "cc"), ("Bcc", "bcc"), ("Date", "date")):
                if key is None:
                    if sender:
                        lines.append(f"- **{label}:** {sender}")
                elif message[key]:
                    lines.append(f"- **{label}:** {message[key]}")
            if message["attachments"]:
                names = ", ".join(str(item["name"]) for item in message["attachments"])
                lines.append(f"- **Attachments:** {names}")
            lines.append("")
            lines.append(str(message["body"]))
            _write_text(target, "\n".join(lines))
            return
        lines = []
        if message["subject"]:
            lines.append(f"Subject: {message['subject']}")
        if sender:
            lines.append(f"From: {sender}")
        if message["to"]:
            lines.append(f"To: {message['to']}")
        if message["cc"]:
            lines.append(f"Cc: {message['cc']}")
        if message["bcc"]:
            lines.append(f"Bcc: {message['bcc']}")
        if message["date"]:
            lines.append(f"Date: {message['date']}")
        if message["attachments"]:
            lines.append(
                "Attachments: " + ", ".join(str(item["name"]) for item in message["attachments"])
            )
        lines.append("")
        lines.append(str(message["body"]))
        _write_text(target, "\n".join(lines))


# ---------------------------------------------------------------------------
# Legacy binary Office documents (Word/Excel/PowerPoint 97-2003)
# ---------------------------------------------------------------------------

def _cfb_stream(reader: _CfbReader, name: str) -> bytes | None:
    for entry in reader.entries:
        if entry["type"] == 2 and str(entry["name"]) == name:
            try:
                return reader.read(entry)
            except Exception:
                return None
    return None


def _ole_summary(reader: _CfbReader) -> dict[str, str]:
    """Read title/author/application from an OLE SummaryInformation stream."""
    entry = next(
        (
            item for item in reader.entries
            if item["type"] == 2
            and str(item["name"]).lstrip("\x05") == "SummaryInformation"
        ),
        None,
    )
    if entry is None:
        return {}
    try:
        raw = reader.read(entry)
        if len(raw) < 48:
            return {}
        section_offset = struct.unpack_from("<I", raw, 44)[0]
        if section_offset + 8 > len(raw):
            return {}
        count = struct.unpack_from("<I", raw, section_offset + 4)[0]
        names = {
            2: "title", 3: "subject", 4: "author", 5: "keywords", 6: "comments",
            8: "last_saved_by", 9: "revision", 14: "pages", 15: "words",
            18: "application",
        }
        props: dict[str, str] = {}
        for index in range(min(count, 256)):
            entry_offset = section_offset + 8 + index * 8
            if entry_offset + 8 > len(raw):
                break
            prop_id, value_offset = struct.unpack_from("<II", raw, entry_offset)
            if prop_id not in names:
                continue
            start = section_offset + value_offset
            if start + 4 > len(raw):
                continue
            value_type = struct.unpack_from("<I", raw, start)[0]
            value: str | None = None
            if value_type == 30 and start + 8 <= len(raw):
                length = struct.unpack_from("<I", raw, start + 4)[0]
                data = raw[start + 8:start + 8 + max(0, min(length, 1 << 20))]
                value = data.split(b"\x00", 1)[0].decode("cp1252", "replace")
            elif value_type == 31 and start + 8 <= len(raw):
                chars = struct.unpack_from("<I", raw, start + 4)[0]
                data = raw[start + 8:start + 8 + chars * 2]
                value = data.decode("utf-16-le", "replace").split("\x00", 1)[0]
            elif value_type == 3 and start + 8 <= len(raw):
                value = str(struct.unpack_from("<i", raw, start + 4)[0])
            elif value_type == 64 and start + 12 <= len(raw):
                value = _filetime_to_iso(struct.unpack_from("<Q", raw, start + 4)[0])
            if value and value.strip():
                props[names[prop_id]] = value.strip()
        return props
    except (struct.error, ValueError, IndexError):
        return {}


def _clean_word_text(text: str) -> str:
    pieces: list[str] = []
    in_instruction = False
    for char in text:
        if char == "\x13":
            in_instruction = True
            continue
        if char == "\x14":
            in_instruction = False
            continue
        if char == "\x15":
            in_instruction = False
            continue
        if in_instruction:
            continue
        pieces.append(char)
    text = "".join(pieces)
    text = text.replace("\r", "\n").replace("\x0b", "\n").replace("\x0c", "\n")
    text = text.replace("\x07", "\n").replace("\x1e", "-").replace("\xa0", " ")
    text = "".join(char for char in text if char in "\n\t" or ord(char) >= 32)
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _parse_doc(path: Path) -> dict[str, object]:
    reader = _CfbReader(path.read_bytes())
    word = _cfb_stream(reader, "WordDocument")
    if not word or len(word) < 0x20 or struct.unpack_from("<H", word, 0)[0] != 0xA5EC:
        raise ConversionFailed("not a Word 97-2003 binary document")
    flags = struct.unpack_from("<H", word, 0x0A)[0]
    table = _cfb_stream(reader, "1Table" if flags & 0x0200 else "0Table") or b""
    fc_clx = struct.unpack_from("<I", word, 0x01A2)[0] if len(word) >= 0x1AA else 0
    lcb_clx = struct.unpack_from("<I", word, 0x01A6)[0] if len(word) >= 0x1AA else 0
    pieces: list[str] = []
    if lcb_clx and fc_clx + lcb_clx <= len(table):
        clx = table[fc_clx:fc_clx + lcb_clx]
        pos = 0
        pcdt: bytes | None = None
        while pos < len(clx):
            kind = clx[pos]
            if kind == 0x01 and pos + 3 <= len(clx):
                pos += 3 + int.from_bytes(clx[pos + 1:pos + 3], "little")
            elif kind == 0x02 and pos + 5 <= len(clx):
                length = int.from_bytes(clx[pos + 1:pos + 5], "little")
                pcdt = clx[pos + 5:pos + 5 + length]
                break
            else:
                break
        if pcdt and len(pcdt) >= 16:
            count = (len(pcdt) - 4) // 12
            cps = [
                int.from_bytes(pcdt[4 * index:4 * index + 4], "little")
                for index in range(count + 1)
            ]
            base = 4 * (count + 1)
            for index in range(count):
                record = pcdt[base + 8 * index:base + 8 * index + 8]
                if len(record) < 8:
                    break
                fc = int.from_bytes(record[2:6], "little")
                compressed = bool(fc & 0x40000000)
                offset = (fc & 0x3FFFFFFF) // 2 if compressed else fc
                chars = cps[index + 1] - cps[index]
                if chars <= 0:
                    continue
                if compressed:
                    pieces.append(word[offset:offset + chars].decode("cp1252", "replace"))
                else:
                    pieces.append(
                        word[offset:offset + chars * 2].decode("utf-16-le", "replace")
                    )
    if not pieces:
        fc_min = struct.unpack_from("<I", word, 0x18)[0]
        fc_mac = struct.unpack_from("<I", word, 0x1C)[0]
        raw = word[fc_min:fc_mac] if 0 <= fc_min < fc_mac <= len(word) else word[0x200:]
        if raw[1:2] == b"\x00":
            pieces.append(raw.decode("utf-16-le", "replace"))
        else:
            pieces.append(raw.decode("cp1252", "replace"))
    text = _clean_word_text("".join(pieces))
    if not text.strip():
        raise ConversionFailed("Word document contains no readable text")
    props = _ole_summary(reader)
    return {
        "type": "doc",
        "title": props.get("title", ""),
        "author": props.get("author", ""),
        "application": props.get("application", ""),
        "text": text,
    }


def _biff_walk(data: bytes, start: int = 0, end: int | None = None):
    pos = start
    limit = len(data) if end is None else min(end, len(data))
    while pos + 4 <= limit:
        opcode, length = struct.unpack_from("<HH", data, pos)
        if opcode == 0 and length == 0:
            break
        body_start = pos + 4
        body_end = body_start + length
        if body_end > limit:
            break
        yield pos, opcode, data[body_start:body_end]
        pos = body_end
        if opcode == 0x000A:  # EOF
            break


def _biff_string(data: bytes, start: int) -> tuple[str, int]:
    if start + 3 > len(data):
        return "", len(data)
    cch = int.from_bytes(data[start:start + 2], "little")
    flags = data[start + 2]
    pos = start + 3
    high = bool(flags & 0x01)
    runs = 0
    ext = 0
    if flags & 0x08:
        if pos + 2 <= len(data):
            runs = int.from_bytes(data[pos:pos + 2], "little")
        pos += 2
    if flags & 0x04:
        if pos + 4 <= len(data):
            ext = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
    width = 2 if high else 1
    raw = data[pos:pos + cch * width]
    text = raw.decode("utf-16-le" if high else "latin-1", "replace")
    return text, pos + cch * width + runs * 4 + ext


class _BiffSegments:
    def __init__(self, segments: list[bytes]) -> None:
        self.segments = segments
        self.index = 0
        self.pos = 0

    def read(self, count: int) -> bytes:
        out = bytearray()
        while count > 0:
            while self.index < len(self.segments) and self.pos >= len(self.segments[self.index]):
                self.index += 1
                self.pos = 0
            if self.index >= len(self.segments):
                raise ConversionFailed("truncated SST record")
            segment = self.segments[self.index]
            take = min(count, len(segment) - self.pos)
            out += segment[self.pos:self.pos + take]
            self.pos += take
            count -= take
        return bytes(out)

    def read_chars(self, cch: int, high: bool) -> str:
        chunks: list[str] = []
        while cch > 0:
            while self.index < len(self.segments) and self.pos >= len(self.segments[self.index]):
                self.index += 1
                self.pos = 0
                if self.index < len(self.segments) and self.segments[self.index]:
                    option = self.segments[self.index][0]
                    self.pos = 1
                    high = bool(option & 0x01)
            if self.index >= len(self.segments):
                raise ConversionFailed("truncated SST string")
            segment = self.segments[self.index]
            width = 2 if high else 1
            available = (len(segment) - self.pos) // width
            take = min(cch, available)
            if take <= 0:
                self.pos = len(segment)
                continue
            raw = segment[self.pos:self.pos + take * width]
            self.pos += take * width
            chunks.append(raw.decode("utf-16-le" if high else "latin-1", "replace"))
            cch -= take
        return "".join(chunks)


def _parse_sst(segments: list[bytes]) -> list[str]:
    if not segments:
        return []
    reader = _BiffSegments(segments)
    _total, unique = struct.unpack("<II", reader.read(8))
    strings: list[str] = []
    for _ in range(min(unique, 1_000_000)):
        cch = struct.unpack("<H", reader.read(2))[0]
        flags = reader.read(1)[0]
        runs = 0
        ext = 0
        if flags & 0x08:
            runs = struct.unpack("<H", reader.read(2))[0]
        if flags & 0x04:
            ext = struct.unpack("<I", reader.read(4))[0]
        text = reader.read_chars(cch, bool(flags & 0x01))
        if runs:
            reader.read(runs * 4)
        if ext:
            reader.read(ext)
        strings.append(text)
    return strings


def _rk_value(rk: int) -> float:
    if rk & 0x02:
        value = rk >> 2
        if value & 0x20000000:
            value -= 0x40000000
        number = float(value)
    else:
        raw = struct.pack("<II", 0, rk & 0xFFFFFFFC)
        number = struct.unpack("<d", raw)[0]
    if rk & 0x01:
        number /= 100
    return number


def _xls_number(value: float) -> str:
    if value != value or value in (float("inf"), float("-inf")):
        return str(value)
    if abs(value - round(value)) < 1e-9 and abs(value) < 1e15:
        return str(int(round(value)))
    return f"{value:.12g}"


def _parse_xls(path: Path) -> dict[str, object]:
    reader = _CfbReader(path.read_bytes())
    data = _cfb_stream(reader, "Workbook") or _cfb_stream(reader, "Book")
    if not data:
        raise ConversionFailed("not an Excel 97-2003 binary workbook")
    records = list(_biff_walk(data))
    sheets_meta: list[tuple[int, str]] = []
    shared: list[str] = []
    index = 0
    while index < len(records):
        _pos, opcode, body = records[index]
        if opcode == 0x0085 and len(body) >= 8:
            position = struct.unpack_from("<I", body, 0)[0]
            cch = body[6]
            high = bool(body[7] & 0x01)
            raw_name = body[8:]
            if high:
                name = raw_name[:cch * 2].decode("utf-16-le", "replace")
            else:
                name = raw_name[:cch].decode("latin-1", "replace")
            sheets_meta.append((position, name))
        elif opcode == 0x00FC:
            segments = [body]
            look = index + 1
            while look < len(records) and records[look][1] == 0x003C:
                segments.append(records[look][2])
                look += 1
            shared = _parse_sst(segments)
            index = look
            continue
        index += 1
    if not sheets_meta:
        sheets_meta = [(0, "Sheet1")]
    positions = sorted({position for position, _name in sheets_meta})
    sheets: list[dict[str, object]] = []
    for number, (position, name) in enumerate(sheets_meta, 1):
        if position >= len(data):
            continue
        later = [item for item in positions if item > position]
        end = min(later) if later else len(data)
        rows_map: dict[int, dict[int, str]] = {}
        pending: tuple[int, int] | None = None
        for _off, opcode, body in _biff_walk(data, position, end):
            if opcode == 0x00FD and len(body) >= 10:
                row, col, _xf, isst = struct.unpack_from("<HHHI", body, 0)
                if isst < len(shared):
                    rows_map.setdefault(row, {})[col] = shared[isst]
            elif opcode == 0x0204 and len(body) >= 8:
                row, col = struct.unpack_from("<HH", body, 0)
                text, _used = _biff_string(body, 6)
                rows_map.setdefault(row, {})[col] = text
            elif opcode == 0x0203 and len(body) >= 14:
                row, col = struct.unpack_from("<HH", body, 0)
                value = struct.unpack_from("<d", body, 6)[0]
                rows_map.setdefault(row, {})[col] = _xls_number(value)
            elif opcode == 0x027E and len(body) >= 10:
                row, col = struct.unpack_from("<HH", body, 0)
                rk = struct.unpack_from("<I", body, 6)[0]
                rows_map.setdefault(row, {})[col] = _xls_number(_rk_value(rk))
            elif opcode == 0x00BD and len(body) >= 12:
                row, first_col = struct.unpack_from("<HH", body, 0)
                count = (len(body) - 6) // 6
                for offset in range(count):
                    rk = struct.unpack_from("<I", body, 4 + offset * 6 + 2)[0]
                    rows_map.setdefault(row, {})[first_col + offset] = _xls_number(
                        _rk_value(rk)
                    )
            elif opcode == 0x0006 and len(body) >= 14:
                row, col = struct.unpack_from("<HH", body, 0)
                result = body[6:14]
                if result[6:8] == b"\xff\xff":
                    kind = result[0]
                    if kind == 0:
                        pending = (row, col)
                    elif kind == 1:
                        rows_map.setdefault(row, {})[col] = "TRUE" if result[2] else "FALSE"
                    elif kind == 2:
                        rows_map.setdefault(row, {})[col] = "#ERROR"
                else:
                    rows_map.setdefault(row, {})[col] = _xls_number(
                        struct.unpack("<d", result)[0]
                    )
            elif opcode == 0x0207 and pending is not None:
                text, _used = _biff_string(body, 0)
                rows_map.setdefault(pending[0], {})[pending[1]] = text
                pending = None
            elif opcode == 0x0205 and len(body) >= 8:
                row, col = struct.unpack_from("<HH", body, 0)
                rows_map.setdefault(row, {})[col] = (
                    "TRUE" if body[6] else ("FALSE" if not body[7] else "#ERROR")
                )
        if not rows_map:
            continue
        max_row = max(rows_map)
        max_col = max((max(cols) for cols in rows_map.values() if cols), default=-1)
        if max_row >= _MAX_ROWS or max_col >= _MAX_COLUMNS:
            raise ConversionFailed("worksheet exceeds the cell limit")
        rows = [
            [rows_map.get(row, {}).get(col, "") for col in range(max_col + 1)]
            for row in range(max_row + 1)
        ]
        sheets.append({"name": name or f"Sheet{number}", "rows": rows})
    if not sheets:
        raise ConversionFailed("workbook contains no readable cells")
    props = _ole_summary(reader)
    return {
        "type": "xls",
        "title": props.get("title", ""),
        "author": props.get("author", ""),
        "application": props.get("application", ""),
        "sheets": sheets,
    }


def _parse_ppt(path: Path) -> dict[str, object]:
    reader = _CfbReader(path.read_bytes())
    stream = _cfb_stream(reader, "PowerPoint Document")
    if not stream:
        raise ConversionFailed("not a PowerPoint 97-2003 binary presentation")
    texts: list[str] = []

    def walk(start: int, end: int, depth: int) -> None:
        if depth > 32:
            return
        pos = start
        while pos + 8 <= end:
            ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", stream, pos)
            if rec_type == 0 and rec_len == 0:
                break
            body_start = pos + 8
            body_end = body_start + rec_len
            if body_end > end:
                break
            version = ver_inst & 0x0F
            if version == 0x0F:
                if rec_type != 4080:  # skip SlideListWithText outline duplicates
                    walk(body_start, body_end, depth + 1)
            elif rec_type == 4000:
                texts.append(stream[body_start:body_end].decode("utf-16-le", "replace"))
            elif rec_type == 4008:
                texts.append(stream[body_start:body_end].decode("cp1252", "replace"))
            elif rec_type == 4026:
                raw = stream[body_start:body_end]
                texts.append(raw.decode("cp1252", "replace").rstrip("\x00"))
            pos = body_end

    walk(0, len(stream), 0)
    slides: list[str] = []
    for text in texts:
        value = text.replace("\r", "\n").replace("\x0b", "\n").replace("\x00", "")
        value = "".join(char for char in value if char in "\n\t" or ord(char) >= 32)
        value = value.strip()
        if value:
            slides.append(value)
    if not slides:
        raise ConversionFailed("presentation contains no readable text")
    props = _ole_summary(reader)
    return {
        "type": "ppt",
        "title": props.get("title", ""),
        "author": props.get("author", ""),
        "application": props.get("application", ""),
        "slides": slides,
        "text": "\n\n".join(slides),
    }


class LegacyDocConverter(Converter):
    name = "doc-text"
    sources = frozenset({"doc"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract text from Word 97-2003 binary documents"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_doc(source)
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2))
            return
        if dst == "md":
            lines = [f"# {document['title'] or source.stem}", ""]
            if document["author"]:
                lines.append(f"- **Author:** {document['author']}")
                lines.append("")
            lines.append(str(document["text"]))
            _write_text(target, "\n".join(lines) + "\n")
            return
        lines = []
        if document["title"]:
            lines.append(f"Title: {document['title']}")
        if document["author"]:
            lines.append(f"Author: {document['author']}")
        if lines:
            lines.append("")
        lines.append(str(document["text"]))
        _write_text(target, "\n".join(lines) + "\n")


class LegacyXlsConverter(Converter):
    name = "xls-table"
    sources = frozenset({"xls"})
    targets = frozenset({"csv", "tsv", "json", "txt", "md"})
    cost = 6
    note = "Extract worksheets from Excel 97-2003 binary workbooks"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        workbook = _parse_xls(source)
        sheets = workbook["sheets"]
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(workbook, ensure_ascii=False, indent=2))
        elif dst in {"csv", "tsv"}:
            selected = _pick_first_sheet(sheets, ctx)
            _write_text(target, _delimited(selected["rows"], "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, _flatten_sheets(sheets))


class LegacyPptConverter(Converter):
    name = "ppt-text"
    sources = frozenset({"ppt"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract slide text from PowerPoint 97-2003 binary presentations"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        presentation = _parse_ppt(source)
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(presentation, ensure_ascii=False, indent=2))
            return
        if dst == "md":
            lines = [f"# {presentation['title'] or source.stem}", ""]
            for index, slide in enumerate(presentation["slides"], 1):
                lines.append(f"## Slide {index}")
                lines.append("")
                lines.append(slide)
                lines.append("")
            _write_text(target, "\n".join(lines).rstrip() + "\n")
            return
        _write_text(target, "\n\n".join(presentation["slides"]) + "\n")


for _converter in (
    FlatOdfConverter(),
    WordmlConverter(),
    SpreadsheetmlConverter(),
    XpsConverter(),
    OfdConverter(),
    SylkConverter(),
    DifConverter(),
    DbfConverter(),
    GnumericConverter(),
    VsdxConverter(),
    DrawioConverter(),
    MsgConverter(),
    LegacyDocConverter(),
    LegacyXlsConverter(),
    LegacyPptConverter(),
):
    register(_converter)
