"""Text and structured-data conversions, implemented with the standard library."""

from __future__ import annotations

import base64
import configparser
import csv
import html
import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from ..formats import GROUPS
from .base import Converter, ConvertContext, register


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    return json.dumps(str(value), ensure_ascii=False)


# --------------------------------------------------------------------------
# Minimal Markdown <-> HTML (no third-party dependency)
# --------------------------------------------------------------------------
def markdown_to_html(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    in_code = False
    paragraph: list[str] = []
    list_open = False

    def inline(value: str) -> str:
        value = html.escape(value)
        value = re.sub(r"`([^`]+)`", r"<code>\1</code>", value)
        value = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", value)
        value = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", value)
        value = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', value)
        return value

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            out.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph = []

    def close_list() -> None:
        nonlocal list_open
        if list_open:
            out.append("</ul>")
            list_open = False

    for line in lines:
        if line.startswith("```"):
            flush_paragraph()
            close_list()
            out.append("<pre><code>" if not in_code else "</code></pre>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            flush_paragraph()
            close_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            continue
        item = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if item:
            flush_paragraph()
            if not list_open:
                out.append("<ul>")
                list_open = True
            out.append("<li>" + inline(item.group(1)) + "</li>")
            continue
        if not line.strip():
            flush_paragraph()
            close_list()
            continue
        paragraph.append(line.strip())
    flush_paragraph()
    close_list()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


class _HTMLToText(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}

    def __init__(self, markdown: bool = False):
        super().__init__(convert_charrefs=True)
        self.markdown = markdown
        self.parts: list[str] = []
        self.styles: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.markdown:
            if tag in self.BLOCK:
                self.parts.append("\n")
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in {"p", "div", "br", "tr"}:
            self.parts.append("\n")
        elif tag == "strong":
            self.styles.append("**")
            self.parts.append("**")
        elif tag == "em":
            self.styles.append("*")
            self.parts.append("*")
        elif tag == "a":
            href = dict(attrs).get("href", "")
            self.styles.append(f"]({href})")
            self.parts.append("[")

    def handle_endtag(self, tag: str) -> None:
        if not self.markdown:
            if tag in self.BLOCK:
                self.parts.append("\n")
            return
        if self.styles:
            style = self.styles.pop()
            if style.startswith("]("):
                self.parts.append(style)
            else:
                self.parts.append(style)

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def value(self) -> str:
        raw = "".join(self.parts)
        lines = [line.rstrip() for line in raw.splitlines()]
        cleaned: list[str] = []
        for line in lines:
            if line or (cleaned and cleaned[-1]):
                cleaned.append(line)
        return "\n".join(cleaned).strip()


def html_to_text(text: str, markdown: bool = False) -> str:
    parser = _HTMLToText(markdown=markdown)
    parser.feed(text)
    return parser.value()


def markdown_to_text(text: str) -> str:
    value = re.sub(r"```[^\n]*\n(.*?)```", r"\1", text, flags=re.S)
    value = re.sub(r"^#{1,6}\s+", "", value, flags=re.M)
    value = re.sub(r"\*\*([^*]+)\*\*", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    return value


# --------------------------------------------------------------------------
# Minimal YAML <-> JSON (subset: block mappings, sequences and scalars)
# --------------------------------------------------------------------------
def yaml_to_obj(text: str) -> Any:
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = raw.split(" #", 1)[0].rstrip()
        if not stripped.strip() or stripped.lstrip().startswith("#"):
            continue
        lines.append((len(stripped) - len(stripped.lstrip(" ")), stripped.strip()))

    def scalar(token: str) -> Any:
        token = token.strip()
        if token in {"", "~", "null"}:
            return None
        if token.lower() in {"true", "false"}:
            return token.lower() == "true"
        if token.startswith(("[", "{", '"')):
            try:
                return json.loads(token)
            except json.JSONDecodeError:
                return token
        try:
            return int(token)
        except ValueError:
            try:
                return float(token)
            except ValueError:
                return token

    def parse(index: int, indent: int) -> tuple[Any, int]:
        if index >= len(lines):
            return None, index
        is_list = lines[index][1].startswith("- ")
        result: Any = [] if is_list else {}
        while index < len(lines):
            level, content = lines[index]
            if level < indent:
                break
            if level > indent:
                index += 1
                continue
            if is_list:
                if not content.startswith("- "):
                    break
                item = content[2:].strip()
                if ":" in item and not item.startswith(('"', "'")):
                    key, _, rest = item.partition(":")
                    entry: dict[str, Any] = {key.strip(): scalar(rest)}
                    index += 1
                    while index < len(lines) and lines[index][0] > level:
                        nested, index = parse(index, lines[index][0])
                        if isinstance(nested, dict):
                            entry.update(nested)
                    result.append(entry)
                else:
                    result.append(scalar(item))
                    index += 1
            else:
                if ":" not in content:
                    break
                key, _, rest = content.partition(":")
                key = key.strip().strip('"\'')
                if rest.strip():
                    result[key] = scalar(rest)
                    index += 1
                else:
                    index += 1
                    if index < len(lines) and lines[index][0] > level:
                        nested, index = parse(index, lines[index][0])
                        result[key] = nested
                    else:
                        result[key] = None
        return result, index

    if not lines:
        return {}
    parsed, _ = parse(0, lines[0][0])
    return parsed


def obj_to_yaml(value: Any, indent: int = 0) -> str:
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return pad + "{}"
        rows: list[str] = []
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                rows.append(f"{pad}{key}:")
                rows.append(obj_to_yaml(item, indent + 2))
            else:
                rows.append(f"{pad}{key}: {_scalar(item)}")
        return "\n".join(rows)
    if isinstance(value, list):
        if not value:
            return pad + "[]"
        rows: list[str] = []
        for item in value:
            if isinstance(item, (dict, list)) and item:
                rendered = obj_to_yaml(item, indent + 2).lstrip()
                rows.append(f"{pad}- {rendered.splitlines()[0]}")
                rows.extend(obj_to_yaml(item, indent + 4).splitlines()[1:])
            else:
                rows.append(f"{pad}- {_scalar(item)}")
        return "\n".join(rows)
    return pad + _scalar(value)


# --------------------------------------------------------------------------
# CSV / JSON helpers
# --------------------------------------------------------------------------
def _rows_from_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if all(isinstance(v, list) for v in value.values()):
            length = max((len(v) for v in value.values()), default=0)
            return [
                {key: value[key][i] if i < len(value[key]) else "" for key in value}
                for i in range(length)
            ]
        return [value]
    if isinstance(value, list):
        if all(isinstance(row, dict) for row in value):
            return value
        return [{"value": row} for row in value]
    return [{"value": value}]


def _stringify(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def json_to_delimited(text: str, delimiter: str) -> str:
    rows = _rows_from_json(json.loads(text))
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields or ["value"], delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields or ["value"]})
    return buffer.getvalue()


def delimited_to_json(text: str, delimiter: str) -> str:
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    return json.dumps(rows, ensure_ascii=False, indent=2)


def obj_to_xml(value: Any, root: str = "root") -> str:
    def add(parent: ET.Element, data: Any) -> None:
        if isinstance(data, dict):
            for key, item in data.items():
                child = ET.SubElement(parent, re.sub(r"[^A-Za-z0-9_.-]", "_", str(key)))
                add(child, item)
        elif isinstance(data, list):
            for item in data:
                child = ET.SubElement(parent, "item")
                add(child, item)
        else:
            parent.text = _stringify(data)

    element = ET.Element(root)
    add(element, value)
    ET.indent(element, space="  ")
    return ET.tostring(element, encoding="unicode")


def xml_to_obj(text: str) -> Any:
    def convert(element: ET.Element) -> Any:
        children = list(element)
        if not children:
            return element.text or None
        result: dict[str, Any] = {}
        for child in children:
            value = convert(child)
            if child.tag in result:
                if not isinstance(result[child.tag], list):
                    result[child.tag] = [result[child.tag]]
                result[child.tag].append(value)
            else:
                result[child.tag] = value
        return result

    return convert(ET.fromstring(text))


# --------------------------------------------------------------------------
# Converters
# --------------------------------------------------------------------------
_TEXT_FORMATS = frozenset(GROUPS["text"])
_ENCODINGS = frozenset({"base64", "hex", "url"})
_PLAIN_TEXT = frozenset({"txt", "log", "md"})
_STRUCTURED_TEXT = frozenset({"json", "yaml", "xml", "csv", "tsv"})


def _text_capabilities() -> frozenset[tuple[str, str]]:
    """Pairs the standard-library text converter genuinely implements.

    Declaring these explicitly stops the router from advertising pairs such as
    ``csv -> html`` or ``txt -> json``, where the old generic fallback copied
    the source text verbatim under a new suffix and produced an invalid file.
    """
    pairs: set[tuple[str, str]] = set()
    # Encoding wrappers are terminal outputs. An encoded source may be decoded
    # only into formats that accept arbitrary text; allowing structured
    # targets here would let the router treat base64 as a universal detour.
    for fmt in _TEXT_FORMATS:
        for encoded in _ENCODINGS:
            pairs.add((fmt, encoded))
    for encoded in _ENCODINGS:
        for fmt in _PLAIN_TEXT | {"html"}:
            pairs.add((encoded, fmt))
    # Markdown is a plain-text superset, so these are lossless pass-throughs.
    pairs.update((source, target) for source in _PLAIN_TEXT for target in _PLAIN_TEXT)
    # Structured conversions with a dedicated branch in run().
    for source in ("json", "yaml"):
        for target in ("csv", "tsv"):
            pairs.add((source, target))
    for source in ("csv", "tsv"):
        for target in ("json", "yaml"):
            pairs.add((source, target))
    pairs.update(
        {
            ("json", "yaml"), ("yaml", "json"),
            ("json", "xml"), ("xml", "json"),
            ("ini", "json"), ("json", "ini"),
            ("md", "html"), ("html", "md"),
            ("html", "txt"), ("html", "log"),
            ("txt", "html"), ("log", "html"), ("ini", "html"),
        }
    )
    # Structured data can always be exported as readable plain text.
    pairs.update(
        (source, target) for source in _STRUCTURED_TEXT for target in _PLAIN_TEXT
    )
    return frozenset(pairs)


_TEXT_PAIRS = _text_capabilities()


class TextConverter(Converter):
    name = "text-transform"
    sources = frozenset({"@text"})
    targets = frozenset({"@text"})
    cost = 1
    pairs = _TEXT_PAIRS
    note = "Text, Markdown, HTML, JSON, CSV/TSV, YAML, XML, INI and binary encodings"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source) or "txt"
        dst = ctx.target_ext(target) or "txt"
        if (src, dst) not in _TEXT_PAIRS:
            raise ConversionFailed(
                f"Cannot convert {src} -> {dst}: no meaningful text representation. "
                "Convert through a structured format such as JSON instead."
            )
        text = _read(source)

        # Encoding wrappers
        if dst == "base64":
            return _write(target, base64.b64encode(text.encode("utf-8")).decode("ascii"))
        if dst == "hex":
            return _write(target, text.encode("utf-8").hex())
        if dst == "url":
            return _write(target, urllib.parse.quote(text, safe=""))
        if src == "base64":
            text = base64.b64decode(text, validate=False).decode("utf-8", errors="replace")
        elif src == "hex":
            text = bytes.fromhex(re.sub(r"\s+", "", text)).decode("utf-8", errors="replace")
        elif src == "url":
            text = urllib.parse.unquote(text)

        if src in {"json", "yaml"} and dst in {"csv", "tsv"}:
            data = yaml_to_obj(text) if src == "yaml" else json.loads(text)
            return _write(target, json_to_delimited(json.dumps(data, ensure_ascii=False), "\t" if dst == "tsv" else ","))
        if src in {"csv", "tsv"} and dst in {"json", "yaml"}:
            data = json.loads(delimited_to_json(text, "\t" if src == "tsv" else ","))
            return _write(target, json.dumps(data, ensure_ascii=False, indent=2) if dst == "json" else obj_to_yaml(data))
        if src == "json" and dst == "yaml":
            return _write(target, obj_to_yaml(json.loads(text)))
        if src == "yaml" and dst == "json":
            return _write(target, json.dumps(yaml_to_obj(text), ensure_ascii=False, indent=2))
        if src == "json" and dst == "xml":
            return _write(target, obj_to_xml(json.loads(text), ctx.options.get("root", "root")))
        if src == "xml" and dst == "json":
            return _write(target, json.dumps(xml_to_obj(text), ensure_ascii=False, indent=2))
        if src == "ini" and dst == "json":
            parser = configparser.ConfigParser()
            parser.read_string(text)
            data = {section: dict(parser[section]) for section in parser.sections()}
            return _write(target, json.dumps(data, ensure_ascii=False, indent=2))
        if src == "json" and dst == "ini":
            data = json.loads(text)
            parser = configparser.ConfigParser()
            for section, values in data.items():
                parser[section] = {k: _stringify(v) for k, v in values.items()}
            buffer = io.StringIO()
            parser.write(buffer)
            return _write(target, buffer.getvalue())
        if src == "md" and dst in {"html", "htm"}:
            return _write(target, markdown_to_html(text))
        if src == "html" and dst == "md":
            return _write(target, html_to_text(text, markdown=True))
        if src == "html" and dst in {"txt", "log"}:
            return _write(target, html_to_text(text))
        if src == "md" and dst in {"txt", "log"}:
            return _write(target, markdown_to_text(text))
        if src in {"txt", "log", "ini"} and dst == "html":
            return _write(target, "<!DOCTYPE html>\n<html><body><pre>" + html.escape(text) + "</pre></body></html>")
        if src in {"json", "yaml", "xml", "csv", "tsv"} and dst in {"txt", "log", "md"}:
            return _write(target, text)
        if src in {"txt", "log", "md", "html", "xml", "csv", "tsv", "ini", "yaml", "json"} and dst == src:
            return _write(target, text)
        # Generic lossless-as-possible fallback for any remaining text pair.
        _write(target, text)


register(TextConverter())
