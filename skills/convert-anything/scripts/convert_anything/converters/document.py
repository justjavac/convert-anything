"""Text extraction from document containers (OOXML, ODF and EPUB).

These converters read the ZIP/XML structure directly with the standard library,
so they do not require Word, Excel, LibreOffice or heavyweight document parsers.
They extract text and tables, not visual layout.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from . import report as _report
from .base import Converter, ConvertContext, register
from ..errors import ConversionFailed

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_TABLE_NS = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_OFFICE_NS = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"


def _xml(root: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        with root.open(name) as handle:
            return ET.parse(handle).getroot()
    except (KeyError, ET.ParseError):
        return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return "\n".join(self.parts)


def _docx_text(root: zipfile.ZipFile) -> str:
    document = _xml(root, "word/document.xml")
    if document is None:
        return ""
    lines: list[str] = []
    for paragraph in document.iter(f"{_W_NS}p"):
        value = "".join(node.text or "" for node in paragraph.iter(f"{_W_NS}t"))
        if value.strip():
            lines.append(value.strip())
    return "\n".join(lines)


def _pptx_text(root: zipfile.ZipFile) -> str:
    slides: list[tuple[int, str]] = []
    for name in root.namelist():
        match = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
        if not match:
            continue
        slide = _xml(root, name)
        if slide is None:
            continue
        runs = [node.text or "" for node in slide.iter(f"{_A_NS}t")]
        slides.append((int(match.group(1)), "\n".join(value for value in runs if value.strip())))
    return "\n\n".join(text for _, text in sorted(slides) if text)


def _xlsx_data(root: zipfile.ZipFile) -> list[dict[str, object]]:
    shared: list[str] = []
    shared_root = _xml(root, "xl/sharedStrings.xml")
    if shared_root is not None:
        for item in shared_root.iter(f"{_S_NS}si"):
            shared.append("".join(node.text or "" for node in item.iter(f"{_S_NS}t")))

    names: dict[str, str] = {}
    workbook = _xml(root, "xl/workbook.xml")
    if workbook is not None:
        rels = _xml(root, "xl/_rels/workbook.xml.rels")
        targets: dict[str, str] = {}
        if rels is not None:
            for rel in rels:
                targets[rel.attrib.get("Id", "")] = rel.attrib.get("Target", "")
        for sheet in workbook.iter(f"{_S_NS}sheet"):
            rid = next((value for key, value in sheet.attrib.items() if key.endswith("}id")), "")
            target = targets.get(rid, "")
            name = target.rsplit("/", 1)[-1]
            names[name] = sheet.attrib.get("name", name)

    sheets: list[dict[str, object]] = []
    for name in sorted(n for n in root.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
        sheet = _xml(root, name)
        if sheet is None:
            continue
        rows: list[list[str]] = []
        for row in sheet.iter(f"{_S_NS}row"):
            values: list[str] = []
            for cell in row.iter(f"{_S_NS}c"):
                kind = cell.attrib.get("t", "")
                if kind == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(f"{_S_NS}t"))
                else:
                    node = cell.find(f"{_S_NS}v")
                    raw = node.text or "" if node is not None else ""
                    value = shared[int(raw)] if kind == "s" and raw.isdigit() else raw
                values.append(value)
            rows.append(values)
        leaf = name.rsplit("/", 1)[-1]
        sheets.append({"name": names.get(leaf, leaf), "rows": rows})
    return sheets


def _odf_text(root: zipfile.ZipFile) -> str:
    content = _xml(root, "content.xml")
    if content is None:
        return ""
    lines: list[str] = []
    for node in content.iter():
        if node.tag in {f"{_TEXT_NS}p", f"{_TEXT_NS}h"}:
            value = "".join(node.itertext()).strip()
            if value:
                lines.append(value)
    return "\n".join(lines)


def _epub_text(root: zipfile.ZipFile) -> str:
    paths: list[str] = []
    container = _xml(root, "META-INF/container.xml")
    if container is not None:
        for node in container.iter():
            if _local(node.tag) == "rootfile" and node.attrib.get("full-path"):
                paths.append(node.attrib["full-path"])
    for name in root.namelist():
        if name.lower().endswith((".xhtml", ".html", ".htm")) and name not in paths:
            paths.append(name)
    chunks: list[str] = []
    for path in paths:
        try:
            with root.open(path) as handle:
                raw = handle.read().decode("utf-8", errors="replace")
        except KeyError:
            continue
        parser = _TextCollector()
        parser.feed(raw)
        if parser.parts:
            chunks.append(parser.text())
    return "\n\n".join(chunks)


def _rtf_text(raw: str) -> str:
    """Extract readable text from RTF without a full RTF engine."""
    out: list[str] = []
    stack: list[bool] = []
    ignore = False
    skip = {
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
        "header", "footer", "footnote", "annotation", "field", "fldinst",
        "listtable", "listoverridetable", "rsidtbl", "generator",
    }
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "{":
            stack.append(ignore)
            index += 1
            continue
        if char == "}":
            ignore = stack.pop() if stack else False
            index += 1
            continue
        if char == "\\":
            index += 1
            if index >= len(raw):
                break
            symbol = raw[index]
            if symbol in "\\{}":
                if not ignore:
                    out.append(symbol)
                index += 1
                continue
            if symbol == "'":
                hex_value = raw[index + 1:index + 3]
                if not ignore:
                    try:
                        out.append(bytes.fromhex(hex_value).decode("cp1252", errors="replace"))
                    except ValueError:
                        pass
                index += 3
                continue
            if symbol == "*":
                ignore = True
                index += 1
                continue
            end = index
            while end < len(raw) and raw[end].isalpha():
                end += 1
            word = raw[index:end]
            param_end = end
            if param_end < len(raw) and raw[param_end] == "-":
                param_end += 1
            while param_end < len(raw) and raw[param_end].isdigit():
                param_end += 1
            param = raw[end:param_end]
            if param_end < len(raw) and raw[param_end] == " ":
                param_end += 1
            index = param_end
            if word in skip:
                ignore = True
                continue
            if ignore:
                continue
            if word in {"par", "line", "sect", "page"}:
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            elif word in {"emdash", "endash", "bullet"}:
                out.append({"emdash": "—", "endash": "–", "bullet": "•"}[word])
            elif word == "u":
                try:
                    code = int(param or "0")
                except ValueError:
                    code = 0
                if code < 0:
                    code += 65536
                out.append(chr(code))
                if index < len(raw) and raw[index] not in "\\{}":
                    index += 1
            continue
        if char not in "\r\n" and not ignore:
            out.append(char)
        index += 1
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in "".join(out).splitlines()]
    return "\n".join(line for line in lines if line)


def _ipynb_text(path: Path, markdown: bool) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return ""
    chunks: list[str] = []
    for cell in data.get("cells", []):
        kind = cell.get("cell_type", "")
        source = "".join(cell.get("source", []))
        if kind == "markdown":
            chunks.append(source)
        elif kind == "code":
            chunks.append(f"```\n{source}\n```" if markdown else source)
        elif kind == "raw":
            chunks.append(source)
        for output in cell.get("outputs", []):
            payload = output.get("text")
            if payload is None:
                payload = output.get("data", {}).get("text/plain")
            if payload:
                chunks.append("".join(payload))
    return "\n\n".join(chunk.strip() for chunk in chunks if chunk.strip())


def _fb2_text(path: Path) -> str:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return ""
    chunks: list[str] = []
    for node in root.iter():
        if _local(node.tag) in {"p", "subtitle", "v", "text-author"}:
            value = "".join(node.itertext()).strip()
            if value:
                chunks.append(value)
    return "\n".join(chunks)


def _ods_sheets(root: zipfile.ZipFile) -> list[dict[str, object]]:
    """Read worksheets from an OpenDocument spreadsheet without a full ODF engine."""
    content = _xml(root, "content.xml")
    if content is None:
        return []
    sheets: list[dict[str, object]] = []
    for table in content.iter(f"{_TABLE_NS}table"):
        rows: list[list[str]] = []
        for row in table.iter(f"{_TABLE_NS}table-row"):
            row_repeat = _repeat(row.attrib.get(f"{_TABLE_NS}number-rows-repeated"))
            values: list[str] = []
            for cell in row:
                if cell.tag not in {f"{_TABLE_NS}table-cell", f"{_TABLE_NS}covered-table-cell"}:
                    continue
                column_repeat = _repeat(cell.attrib.get(f"{_TABLE_NS}number-columns-repeated"))
                values.extend([_ods_cell(cell)] * column_repeat)
            while values and not values[-1].strip():
                values.pop()
            if not values and row_repeat > 1:
                continue  # the padding rows at the end of a sheet
            for _ in range(min(row_repeat, 1000)):
                rows.append(list(values))
        while rows and not any(cell.strip() for cell in rows[-1]):
            rows.pop()
        sheets.append({"name": table.attrib.get(f"{_TABLE_NS}name", "Sheet"), "rows": rows})
    return sheets


def _repeat(raw: str | None) -> int:
    try:
        return max(1, min(int(raw or "1"), 1000))
    except ValueError:
        return 1


def _ods_cell(cell: ET.Element) -> str:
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


def _flatten_sheets(sheets: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for sheet in sheets:
        lines.append(f"# {sheet['name']}")
        for row in sheet["rows"]:
            lines.append("\t".join(str(value) for value in row))
    return "\n".join(lines)


_WORD = frozenset({"docx", "docm", "dotx", "dotm"})
_SHEET = frozenset({"xlsx", "xlsm", "xltx", "xltm", "xlam", "ods", "ots", "odc"})
_SLIDES = frozenset({"pptx", "pptm", "potx", "potm", "ppsx", "ppsm"})
_TEXT_DOC = frozenset({"odt", "odp", "ott", "otp", "odg", "odm"})


class OdfChartConverter(Converter):
    name = "odf-chart"
    sources = frozenset({"odc"})
    targets = frozenset({"json", "md", "txt", "csv", "tsv"})
    cost = 6
    note = "Extract chart data tables from an ODF chart document"
    pairs = frozenset(("odc", target) for target in ("json", "md", "txt", "csv", "tsv"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        with zipfile.ZipFile(source) as root:
            sheets = _ods_sheets(root)
        dst = ctx.target_ext(target)
        document = {"type": "odc", "charts": sheets}
        if dst == "json":
            target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
            return
        if dst in {"csv", "tsv"}:
            selected = _pick_sheet(sheets, ctx.options.get("sheet", "").strip())
            buffer = io.StringIO(newline="")
            writer = csv.writer(buffer, delimiter="\t" if dst == "tsv" else ",", lineterminator="\n")
            for row in selected["rows"]:
                writer.writerow(row)
            target.write_text(buffer.getvalue(), encoding="utf-8")
            return
        parts: list[str] = []
        for sheet in sheets:
            parts.append(f"# {sheet['name']}")
            parts.extend("\t".join(str(value) for value in row) for row in sheet["rows"])
        if dst == "md":
            parts = ["# ODF chart", "", *parts]
        target.write_text("\n".join(parts) + "\n", encoding="utf-8")


class DocumentTextConverter(Converter):
    name = "document-text"
    sources = frozenset(
        {"docx", "docm", "dotx", "dotm", "xlsx", "xlsm", "xltx", "xltm", "xlam",
         "pptx", "pptm", "potx", "potm", "ppsx", "ppsm",
         "odt", "ods", "odp", "ott", "ots", "otp", "odg", "odm", "epub", "rtf", "ipynb", "fb2"}
    )
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract text from DOCX/XLSX/PPTX (incl. macro and template variants), ODF (incl. templates, graphics and master documents), EPUB, RTF, notebooks and FB2"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        suffix = ctx.target_ext(target)
        if fmt == "rtf":
            text = _rtf_text(source.read_text(encoding="utf-8", errors="replace"))
            data: object = {"type": "rtf", "text": text}
        elif fmt == "ipynb":
            text = _ipynb_text(source, markdown=suffix == "md")
            data = {"type": "ipynb", "text": text}
        elif fmt == "fb2":
            text = _fb2_text(source)
            data = {"type": "fb2", "text": text}
        else:
            with zipfile.ZipFile(source) as root:
                if fmt in _WORD:
                    text = _docx_text(root)
                    data = {"type": fmt, "text": text}
                elif fmt in _SLIDES:
                    text = _pptx_text(root)
                    data = {"type": fmt, "text": text}
                elif fmt in _SHEET:
                    sheets = _ods_sheets(root) if fmt in {"ods", "ots", "odc"} else _xlsx_data(root)
                    text = _flatten_sheets(sheets)
                    data = {"type": fmt, "sheets": sheets}
                elif fmt in _TEXT_DOC:
                    text = _odf_text(root)
                    data = {"type": fmt, "text": text}
                else:
                    text = _epub_text(root)
                    data = {"type": "epub", "text": text}
        if suffix == "json":
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            target.write_text(text, encoding="utf-8")


class PdfTextConverter(Converter):
    name = "pdf-text"
    sources = frozenset({"pdf"})
    targets = frozenset({"txt", "md"})
    # Keep the image -> ASCII bridge cheaper than image -> PDF -> text:
    # a flat image has no embedded text, so the PDF detour would yield "".
    cost = 8
    requires = ("pypdf",)
    note = "Extract real text from PDFs with pypdf"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from pypdf import PdfReader

        reader = PdfReader(str(source))
        pages = []
        for index, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(f"# Page {index}\n\n{text.strip()}")
        if not pages:
            ctx.warnings.append("pdf-no-text-layer")
            ctx.notes.append(
                "PDF has no extractable text layer; scanned pages need OCR "
                "(convert PDF -> image, then OCR the image)."
            )
        target.write_text("\n\n".join(pages), encoding="utf-8")


class SheetTableConverter(Converter):
    name = "sheet-to-table"
    sources = frozenset(_SHEET)
    targets = frozenset({"csv", "tsv"})
    cost = 5
    note = "Export one worksheet as CSV or TSV; option sheet=NAME or a 1-based index"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        with zipfile.ZipFile(source) as root:
            sheets = _ods_sheets(root) if fmt in {"ods", "ots", "odc"} else _xlsx_data(root)
        if not sheets:
            raise ConversionFailed(f"No worksheet found in {fmt} file: {source.name}")
        choice = ctx.options.get("sheet", "").strip()
        selected = _pick_sheet(sheets, choice)
        delimiter = "\t" if ctx.target_ext(target) == "tsv" else ","
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
        for row in selected["rows"]:
            writer.writerow(row)
        target.write_text(buffer.getvalue(), encoding="utf-8")
        if len(sheets) > 1 and not choice:
            names = ", ".join(str(sheet["name"]) for sheet in sheets)
            ctx.notes.append(
                f"Exported the first worksheet '{selected['name']}'; "
                f"pass -o sheet=NAME to pick another ({names})."
            )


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


class PdfRender(Converter):
    name = "pdf-render"
    sources = frozenset({"pdf"})
    targets = frozenset({"png", "jpg", "webp", "bmp", "tiff"})
    cost = 5
    requires = ("pypdfium2",)
    note = "Rasterize a PDF page with pypdfium2; options page=1, dpi=150 or width="

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        import pypdfium2 as pdfium
        from PIL import Image

        document = pdfium.PdfDocument(str(source))
        total = len(document)
        if total == 0:
            raise ConversionFailed(f"PDF has no pages: {source.name}")
        number = int(ctx.number("page", 1))
        if not 1 <= number <= total:
            raise ConversionFailed(f"PDF has {total} page(s); page={number} is out of range")
        page = document[number - 1]
        point_width = page.get_size()[0]
        width_option = ctx.number("width", 0)
        scale = (width_option / point_width) if width_option else ctx.number("dpi", 150) / 72
        rendered = page.render(scale=scale).to_pil()
        destination = ctx.target_ext(target)
        if destination in {"jpg", "bmp"}:
            rendered = rendered.convert("RGB")
        kwargs: dict[str, object] = {}
        if destination in {"jpg", "webp"}:
            kwargs["quality"] = int(ctx.number("quality", 90))
        rendered.save(target, format={"jpg": "JPEG"}.get(destination, destination.upper()), **kwargs)
        if total > 1:
            ctx.notes.append(
                f"Rendered page {number} of {total}; pass -o page=N to render another page."
            )


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _docbook_text(element: ET.Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _parse_docbook(text: str) -> dict[str, object]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid DocBook XML: {exc}") from exc
    document: dict[str, object] = {
        "format": "docbook",
        "root": _strip_ns(root.tag),
        "title": "",
        "sections": [],
        "paragraphs": [],
    }
    for child in root.iter():
        name = _strip_ns(child.tag)
        value = _docbook_text(child)
        if not value:
            continue
        if name == "title" and not document["title"]:
            document["title"] = value
        elif name in {"para", "simpara"}:
            assert isinstance(document["paragraphs"], list)
            document["paragraphs"].append(value)
        elif name in {"sect1", "sect2", "sect3", "section"}:
            title = ""
            for node in child:
                if _strip_ns(node.tag) == "title":
                    title = _docbook_text(node)
                    break
            paragraphs = [
                _docbook_text(node)
                for node in child.iter()
                if _strip_ns(node.tag) in {"para", "simpara"}
            ]
            assert isinstance(document["sections"], list)
            document["sections"].append({"title": title, "paragraphs": paragraphs})
    return document


def _write_docbook(document: dict[str, object]) -> str:
    def escape(value: object) -> str:
        return (
            str(value)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE article PUBLIC "-//OASIS//DTD DocBook XML V4.5//EN" '
        '"http://www.oasis-open.org/docbook/xml/4.5/docbookx.dtd">',
        '<article>',
    ]
    if document.get("title"):
        lines.append(f"  <title>{escape(document['title'])}</title>")
    sections = document.get("sections")
    if isinstance(sections, list):
        for section in sections:
            if not isinstance(section, dict):
                continue
            lines.append("  <section>")
            if section.get("title"):
                lines.append(f"    <title>{escape(section['title'])}</title>")
            for paragraph in section.get("paragraphs", []):
                lines.append(f"    <para>{escape(paragraph)}</para>")
            lines.append("  </section>")
    paragraphs = document.get("paragraphs")
    if isinstance(paragraphs, list):
        for paragraph in paragraphs:
            lines.append(f"  <para>{escape(paragraph)}</para>")
    lines.append("</article>")
    return "\n".join(lines) + "\n"


_PS_SHOW = re.compile(rb"\((?:\\.|[^\\)])*\)\s*(?:show|Tj)", re.DOTALL)
_PS_TITLE = re.compile(rb"^%%Title:\s*(.+)$", re.MULTILINE)


def _ps_unescape(raw: bytes) -> str:
    text = raw.decode("latin-1", errors="replace")
    result: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 1
            escaped = text[index]
            result.append(
                {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}.get(
                    escaped, escaped
                )
            )
        elif char in "()":
            index += 1
        else:
            result.append(char)
        index += 1
    return "".join(result)


def _parse_postscript(data: bytes) -> dict[str, object]:
    if not data.startswith(b"%!PS"):
        raise ConversionFailed("not a PostScript document")
    data = data[:4 * 1024 * 1024]
    title_match = _PS_TITLE.search(data)
    title = title_match.group(1).decode("latin-1", errors="replace").strip() if title_match else ""
    lines: list[str] = []
    for match in _PS_SHOW.finditer(data):
        token = match.group(0)
        opening = token.index(b"(")
        closing = token.rindex(b")")
        value = _ps_unescape(token[opening + 1:closing]).strip()
        if value:
            lines.append(value)
    return {
        "format": "ps",
        "title": title,
        "lines": lines,
    }


def _ps_quote(value: object) -> str:
    text = str(value)
    for source, target in (("\\", "\\\\"), ("(", "\\("), (")", "\\)")):
        text = text.replace(source, target)
    return f"({text})"


def _write_postscript(document: dict[str, object]) -> str:
    lines = ["%!PS-Adobe-3.0"]
    if document.get("title"):
        lines.append(f"%%Title: {document['title']}")
    lines += [
        "%%Pages: 1",
        "%%EndComments",
        "/Times-Roman findfont 12 scalefont setfont",
        "72 720 moveto",
    ]
    text_lines = document.get("lines")
    if isinstance(text_lines, list):
        for index, value in enumerate(text_lines):
            if index:
                lines.append("0 -16 rmoveto")
            lines.append(f"{_ps_quote(value)} show")
    lines += ["showpage", "%%EOF"]
    return "\n".join(lines) + "\n"


class MarkupDocumentConverter(Converter):
    name = "markup-document"
    sources = frozenset({"docbook", "ps", "json"})
    targets = frozenset({"docbook", "ps", "json", "txt", "md"})
    cost = 5
    note = "Extract DocBook/PostScript text to JSON, TXT and MD; write DocBook/PostScript from JSON"
    pairs = frozenset(
        {
            ("docbook", "json"), ("docbook", "txt"), ("docbook", "md"),
            ("ps", "json"), ("ps", "txt"), ("ps", "md"),
            ("json", "docbook"), ("json", "ps"),
        }
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            try:
                document = json.loads(source.read_text(encoding="utf-8-sig", errors="replace"))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            if not isinstance(document, dict):
                raise ConversionFailed("JSON document must be an object")
        elif src == "docbook":
            document = _parse_docbook(
                source.read_text(encoding="utf-8-sig", errors="replace")
            )
        elif src == "ps":
            document = _parse_postscript(source.read_bytes())
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        elif dst == "docbook":
            target.write_text(_write_docbook(document), encoding="utf-8")
        elif dst == "ps":
            target.write_text(_write_postscript(document), encoding="utf-8")
        elif dst in {"txt", "md"}:
            if src == "docbook":
                parts = [str(document.get("title", ""))]
                paragraphs = document.get("paragraphs")
                assert isinstance(paragraphs, list)
                parts.extend(str(item) for item in paragraphs)
                sections = document.get("sections")
                assert isinstance(sections, list)
                for section in sections:
                    assert isinstance(section, dict)
                    parts.append(str(section.get("title", "")))
                    parts.extend(str(item) for item in section.get("paragraphs", []))
            else:
                parts = [str(document.get("title", ""))]
                lines = document.get("lines")
                assert isinstance(lines, list)
                parts.extend(str(item) for item in lines)
            parts = [item for item in parts if item]
            if dst == "md":
                parts = ["# " + parts[0]] + ["", *parts[1:]] if parts else []
            target.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


def _parse_sxw(path: Path) -> dict[str, object]:
    try:
        with zipfile.ZipFile(path) as archive:
            content = _xml(archive, "content.xml")
            if content is None:
                raise ConversionFailed("SXW archive is missing content.xml")
            meta = _xml(archive, "meta.xml")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ConversionFailed(f"invalid SXW archive: {exc}") from exc
    paragraphs: list[str] = []
    for node in content.iter():
        if _local(node.tag) in {"p", "h"}:
            value = "".join(node.itertext()).strip()
            if value:
                paragraphs.append(value)
    metadata: dict[str, str] = {}
    if meta is not None:
        for node in meta.iter():
            name = _local(node.tag)
            if name in {"title", "creator", "description", "subject", "language"} and node.text:
                metadata.setdefault(name, node.text.strip())
    rows = [{"index": index, "text": text} for index, text in enumerate(paragraphs, 1)]
    return {
        "format": "sxw",
        "title": metadata.get("title", ""),
        "creator": metadata.get("creator", ""),
        "description": metadata.get("description", ""),
        "language": metadata.get("language", ""),
        "paragraphs": paragraphs,
        "rows": rows,
    }


class SxwConverter(Converter):
    name = "sxw-convert"
    sources = frozenset({"sxw"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract OpenOffice 1.x StarWriter SXW text and metadata as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("sxw", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_sxw(source)
        dst = ctx.target_ext(target)
        if dst in {"txt", "md"}:
            title = str(document.get("title", ""))
            paragraphs = document.get("paragraphs", [])
            assert isinstance(paragraphs, list)
            parts = ([title] if title else []) + [str(item) for item in paragraphs]
            if dst == "md" and parts:
                parts = ["# " + parts[0], "", *parts[1:]]
            _report.write_text(target, "\n\n".join(parts) + ("\n" if parts else ""))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="OpenOffice StarWriter")


def _jats_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _jats_text(element: ET.Element | None) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def _jats_first(element: ET.Element | None, name: str) -> ET.Element | None:
    if element is None:
        return None
    for child in element.iter():
        if _jats_local(child.tag) == name:
            return child
    return None


def _parse_jats(text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid JATS XML: {exc}") from exc
    if _jats_local(root.tag) != "article":
        raise ConversionFailed("JATS document root must be <article>")
    front = _jats_first(root, "front")
    meta = _jats_first(front, "article-meta")
    title = _jats_text(_jats_first(meta, "article-title"))
    abstract = _jats_text(_jats_first(meta, "abstract"))
    ids = [
        {"type": node.attrib.get("pub-id-type", ""), "value": _jats_text(node)}
        for node in meta.iter() if _jats_local(node.tag) == "article-id"
    ] if meta is not None else []
    authors: list[str] = []
    if meta is not None:
        for contrib in meta.iter():
            if _jats_local(contrib.tag) != "contrib":
                continue
            collab = _jats_first(contrib, "collab")
            if collab is not None:
                authors.append(_jats_text(collab))
                continue
            surname = _jats_first(contrib, "surname")
            given = _jats_first(contrib, "given-names")
            name = " ".join(part for part in (_jats_text(given), _jats_text(surname)) if part)
            if name:
                authors.append(name)
    pub_date = _jats_first(meta, "pub-date")
    date_parts = [
        _jats_text(_jats_first(pub_date, field))
        for field in ("year", "month", "day")
    ] if pub_date is not None else []
    published = "-".join(part for part in date_parts if part)
    metadata = {
        "title": title, "abstract": abstract, "authors": authors,
        "published": published, "volume": _jats_text(_jats_first(meta, "volume")),
        "issue": _jats_text(_jats_first(meta, "issue")),
        "fpage": _jats_text(_jats_first(meta, "fpage")),
        "lpage": _jats_text(_jats_first(meta, "lpage")),
        "ids": ids,
    }
    sections: list[dict[str, Any]] = []
    body = _jats_first(root, "body")
    if body is not None:
        for node in body.iter():
            tag = _jats_local(node.tag)
            if tag == "sec":
                sections.append({"index": len(sections) + 1, "title": _jats_text(_jats_first(node, "title")), "paragraphs": [
                    _jats_text(child) for child in node.iter() if _jats_local(child.tag) == "p"
                ]})
    references: list[dict[str, Any]] = []
    back = _jats_first(root, "back")
    if back is not None:
        for ref in back.iter():
            if _jats_local(ref.tag) != "ref":
                continue
            references.append({
                "id": ref.attrib.get("id", ""),
                "title": _jats_text(_jats_first(ref, "article-title")) or _jats_text(_jats_first(ref, "source")),
                "source": _jats_text(_jats_first(ref, "source")),
                "year": _jats_text(_jats_first(ref, "year")),
            })
    rows = [{"kind": "metadata", "name": key, "value": value} for key, value in metadata.items() if key not in {"ids", "authors"}]
    rows += [{"kind": "author", "name": author, "value": ""} for author in authors]
    rows += [{"kind": "identifier", "name": item["type"], "value": item["value"]} for item in ids]
    rows += [{"kind": "section", "name": section["title"], "value": " ".join(section["paragraphs"])} for section in sections]
    rows += [{"kind": "reference", "name": ref["title"], "value": f"{ref['source']} {ref['year']}".strip()} for ref in references]
    return {"format": "jats", "metadata": metadata, "sections": sections, "references": references, "rows": rows}


class JatsConverter(Converter):
    name = "jats-convert"
    sources = frozenset({"jats"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract JATS/NLM article metadata, sections and references as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("jats", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_jats(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="JATS Article")


register(SxwConverter())
register(JatsConverter())
register(MarkupDocumentConverter())
register(OdfChartConverter())
register(DocumentTextConverter())
register(PdfTextConverter())
register(SheetTableConverter())
register(PdfRender())
