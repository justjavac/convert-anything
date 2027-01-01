"""Text and structured-data conversions, implemented with the standard library."""

from __future__ import annotations

import base64
import binascii
import configparser
import csv
import html
import io
import json
import quopri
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


_XX_ALPHABET = "+-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_XX_INDEX = {char: index for index, char in enumerate(_XX_ALPHABET)}


def _xxencode_encode(data: bytes) -> str:
    lines = ["begin 644 encoded.txt"]
    for offset in range(0, len(data), 45):
        chunk = data[offset : offset + 45]
        padded = chunk + b"\x00" * (-len(chunk) % 3)
        out = [_XX_ALPHABET[len(chunk)]]
        for index in range(0, len(padded), 3):
            a, b, c = padded[index : index + 3]
            out.extend(
                _XX_ALPHABET[value]
                for value in (
                    a >> 2,
                    ((a & 0x03) << 4) | (b >> 4),
                    ((b & 0x0F) << 2) | (c >> 6),
                    c & 0x3F,
                )
            )
        lines.append("".join(out))
    lines.append("end")
    return "\n".join(lines) + "\n"


def _xxencode_decode(text: str) -> bytes:
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("begin ")), None)
    if start is None:
        raise ConversionFailed("invalid xxencode: missing begin line")
    out = bytearray()
    for line in lines[start + 1 :]:
        if line.strip() == "end":
            break
        if not line:
            continue
        if line[0] not in _XX_INDEX:
            raise ConversionFailed("invalid xxencode: illegal length character")
        count = _XX_INDEX[line[0]]
        if count == 0:
            break
        if count > 45:
            raise ConversionFailed("invalid xxencode: bad length character")
        encoded = line[1:]
        decoded = bytearray()
        for index in range(0, len(encoded), 4):
            group = encoded[index : index + 4]
            if len(group) < 4:
                raise ConversionFailed("invalid xxencode: truncated line")
            values = [_XX_INDEX.get(char) for char in group]
            if any(value is None for value in values):
                raise ConversionFailed("invalid xxencode: illegal character")
            a, b, c, d = values  # type: ignore[misc]
            decoded.extend(
                (
                    ((a << 2) | (b >> 4)) & 0xFF,
                    ((b << 4) | (c >> 2)) & 0xFF,
                    ((c << 6) | d) & 0xFF,
                )
            )
        out.extend(decoded[:count])
    return bytes(out)


def _yenc_encode(data: bytes, name: str = "encoded.txt", line_length: int = 128) -> str:
    encoded: list[str] = []
    line_length = max(16, line_length)
    at_line_start = True
    current_length = 0
    for byte in data:
        value = (byte + 42) & 0xFF
        if value in {0x00, 0x0A, 0x0D, 0x3D} or (at_line_start and value == 0x2E):
            piece = "=" + chr((value + 64) & 0xFF)
        else:
            piece = chr(value)
        encoded.append(piece)
        current_length += len(piece)
        at_line_start = False
        if current_length >= line_length:
            encoded.append("\n")
            current_length = 0
            at_line_start = True
    if encoded and encoded[-1] != "\n":
        encoded.append("\n")
    header = f"=y begin line={line_length} size={len(data)} name={name}\n"
    footer = f"=y end size={len(data)}\n"
    return header + "".join(encoded) + footer


def _yenc_decode(text: str) -> bytes:
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("=y begin ")), None)
    if start is None:
        raise ConversionFailed("invalid yEnc: missing =y begin line")
    header = lines[start]
    size_match = re.search(r"\bsize=(\d+)", header)
    expected = int(size_match.group(1)) if size_match else None
    body_lines: list[str] = []
    ended = False
    for line in lines[start + 1 :]:
        if line.startswith("=y end"):
            ended = True
            break
        body_lines.append(line)
    if not ended:
        raise ConversionFailed("invalid yEnc: missing =y end line")
    raw = "".join(body_lines)
    out = bytearray()
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "=":
            if index + 1 >= len(raw):
                raise ConversionFailed("invalid yEnc: dangling escape")
            out.append((ord(raw[index + 1]) - 64 - 42) & 0xFF)
            index += 2
            continue
        out.append((ord(char) - 42) & 0xFF)
        index += 1
    if expected is not None and len(out) != expected:
        raise ConversionFailed("invalid yEnc: decoded size mismatch")
    return bytes(out)


def _uu_encode(data: bytes) -> str:
    """Encode bytes as uuencode (portable across Python 3.13, where ``uu`` is gone)."""
    lines = ["begin 644 encoded.txt"]
    for offset in range(0, len(data), 45):
        chunk = data[offset : offset + 45]
        padded = chunk + b"\x00" * (-len(chunk) % 3)
        out = [chr(32 + len(chunk))]
        for index in range(0, len(padded), 3):
            a, b, c = padded[index : index + 3]
            out.extend(
                chr(32 + value)
                for value in (
                    a >> 2,
                    ((a & 0x03) << 4) | (b >> 4),
                    ((b & 0x0F) << 2) | (c >> 6),
                    c & 0x3F,
                )
            )
        lines.append("".join(out))
    lines.extend(["`", "end"])
    return "\n".join(lines) + "\n"


def _uu_decode(text: str) -> bytes:
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("begin ")), None)
    if start is None:
        raise ConversionFailed("invalid uuencode: missing begin line")
    out = bytearray()
    for line in lines[start + 1 :]:
        if line.strip() in {"`", "end"}:
            break
        if not line:
            continue
        count = ord(line[0]) - 32
        if count < 0 or count > 45:
            raise ConversionFailed("invalid uuencode: bad length character")
        encoded = line[1:]
        decoded = bytearray()
        for index in range(0, len(encoded), 4):
            group = encoded[index : index + 4]
            if len(group) < 4:
                raise ConversionFailed("invalid uuencode: truncated line")
            values = [ord(char) - 32 for char in group]
            if any(value < 0 or value > 63 for value in values):
                raise ConversionFailed("invalid uuencode: illegal character")
            a, b, c, d = values
            decoded.extend(
                (
                    ((a << 2) | (b >> 4)) & 0xFF,
                    ((b << 4) | (c >> 2)) & 0xFF,
                    ((c << 6) | d) & 0xFF,
                )
            )
        out.extend(decoded[:count])
    return bytes(out)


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
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields or ["value"], delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields or ["value"]})
    # DictWriter emits CRLF by default; normalise to \n for text outputs.
    return buffer.getvalue().replace("\r\n", "\n")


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
# JSON Lines and TOML helpers
# --------------------------------------------------------------------------
def json_to_jsonl(text: str) -> str:
    """Serialize a JSON array (or single object) as one JSON value per line."""
    data = json.loads(text)
    rows = data if isinstance(data, list) else [data]
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n"


def jsonl_to_json(text: str) -> str:
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    return json.dumps(rows, ensure_ascii=False, indent=2)


def toml_to_obj(text: str) -> Any:
    """Parse TOML via tomllib (Python 3.11+) or the tomli backport."""
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib  # type: ignore[no-redef]
        except ImportError as exc:  # pragma: no cover - Python 3.10 without tomli
            raise ConversionFailed(
                "TOML reading requires Python 3.11+ (tomllib) or the 'tomli' "
                "package; run: python -m pip install tomli"
            ) from exc
    return tomllib.loads(text)


def obj_to_toml(value: Any) -> str:
    """Minimal TOML writer for flat tables, scalars and simple arrays."""
    if not isinstance(value, dict):
        value = {"value": value}
    lines: list[str] = []
    scalars: list[str] = []
    tables: list[tuple[str, dict[str, Any]]] = []
    for key, item in value.items():
        name = str(key)
        if isinstance(item, dict):
            tables.append((name, item))
        else:
            scalars.append(f"{_toml_key(name)} = {_toml_value(item)}")
    lines.extend(scalars)
    for name, table in tables:
        if lines:
            lines.append("")
        lines.append(f"[{_toml_key(name)}]")
        for key, item in table.items():
            if isinstance(item, dict):
                continue
            lines.append(f"{_toml_key(str(key))} = {_toml_value(item)}")
    return "\n".join(lines) + "\n"


def _toml_key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)


def _toml_value(value: Any) -> str:
    if value is None:
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(
            f"{_toml_key(str(key))} = {_toml_value(item)}"
            for key, item in value.items()
        ) + " }"
    return json.dumps(str(value), ensure_ascii=False)


# --------------------------------------------------------------------------
# Converters
# --------------------------------------------------------------------------
_TEXT_FORMATS = frozenset(GROUPS["text"])
_ENCODINGS = frozenset({
    "base64", "hex", "url", "uu", "a85", "qp", "yenc", "xxencode", "base32", "base85",
})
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
    # JSON Lines: a line-oriented view of a JSON array. Round-trip with JSON,
    # bridge to delimited data, and allow readable text export.
    for other in ("json", "csv", "tsv", "yaml"):
        pairs.add(("jsonl", other))
        pairs.add((other, "jsonl"))
    for target in _PLAIN_TEXT:
        pairs.add(("jsonl", target))
    # TOML: config representation of the same object trees as JSON/YAML.
    for other in ("json", "yaml"):
        pairs.add(("toml", other))
        pairs.add((other, "toml"))
    for target in _PLAIN_TEXT:
        pairs.add(("toml", target))
    return frozenset(pairs)


_TEXT_PAIRS = _text_capabilities()


class TextConverter(Converter):
    name = "text-transform"
    sources = frozenset({"@text"})
    targets = frozenset({"@text"})
    cost = 1
    pairs = _TEXT_PAIRS
    note = "Text, Markdown, HTML, JSON, CSV/TSV, YAML, XML, INI and base64/hex/url/uu/a85/qp/yenc/xxencode/base32/base85 encodings"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source) or "txt"
        dst = ctx.target_ext(target) or "txt"
        if (src, dst) not in _TEXT_PAIRS:
            raise ConversionFailed(
                f"Cannot convert {src} -> {dst}: no meaningful text representation. "
                "Convert through a structured format such as JSON instead."
            )
        text = source.read_bytes().decode("latin-1") if src == "yenc" else _read(source)

        # Encoding wrappers
        if dst == "base64":
            return _write(target, base64.b64encode(text.encode("utf-8")).decode("ascii"))
        if dst == "base32":
            return _write(target, base64.b32encode(text.encode("utf-8")).decode("ascii"))
        if dst == "base85":
            return _write(target, base64.b85encode(text.encode("utf-8")).decode("ascii"))
        if dst == "hex":
            return _write(target, text.encode("utf-8").hex())
        if dst == "url":
            return _write(target, urllib.parse.quote(text, safe=""))
        if dst == "uu":
            target.write_bytes(_uu_encode(text.encode("utf-8")).encode("ascii"))
            return
        if dst == "a85":
            target.write_bytes(base64.a85encode(text.encode("utf-8"), adobe=True))
            return
        if dst == "qp":
            target.write_bytes(quopri.encodestring(text.encode("utf-8"), quotetabs=False))
            return
        if dst == "yenc":
            target.write_bytes(_yenc_encode(text.encode("utf-8")).encode("latin-1"))
            return
        if dst == "xxencode":
            target.write_bytes(_xxencode_encode(text.encode("utf-8")).encode("ascii"))
            return
        if src == "base64":
            text = base64.b64decode(text, validate=False).decode("utf-8", errors="replace")
        elif src == "base32":
            try:
                text = base64.b32decode(re.sub(r"\s+", "", text).upper()).decode("utf-8", errors="replace")
            except (ValueError, binascii.Error) as exc:
                raise ConversionFailed(f"invalid base32 payload: {exc}") from exc
        elif src == "base85":
            try:
                text = base64.b85decode(text.strip().encode("ascii")).decode("utf-8", errors="replace")
            except (ValueError, binascii.Error) as exc:
                raise ConversionFailed(f"invalid base85 payload: {exc}") from exc
        elif src == "hex":
            text = bytes.fromhex(re.sub(r"\s+", "", text)).decode("utf-8", errors="replace")
        elif src == "url":
            text = urllib.parse.unquote(text)
        elif src == "uu":
            text = _uu_decode(text).decode("utf-8", errors="replace")
        elif src == "a85":
            try:
                text = base64.a85decode(text.strip().encode("ascii"), adobe=True).decode("utf-8", errors="replace")
            except (ValueError, binascii.Error) as exc:
                raise ConversionFailed(f"invalid ASCII85 payload: {exc}") from exc
        elif src == "qp":
            text = quopri.decodestring(text.encode("utf-8", errors="replace")).decode("utf-8", errors="replace")
        elif src == "yenc":
            text = _yenc_decode(text).decode("utf-8", errors="replace")
        elif src == "xxencode":
            text = _xxencode_decode(text).decode("utf-8", errors="replace")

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
        if src == "jsonl" and dst == "json":
            return _write(target, jsonl_to_json(text))
        if src == "json" and dst == "jsonl":
            return _write(target, json_to_jsonl(text))
        if src == "jsonl" and dst in {"csv", "tsv"}:
            data = json.loads(jsonl_to_json(text))
            return _write(target, json_to_delimited(json.dumps(data, ensure_ascii=False), "\t" if dst == "tsv" else ","))
        if src in {"csv", "tsv"} and dst == "jsonl":
            data = json.loads(delimited_to_json(text, "\t" if src == "tsv" else ","))
            return _write(target, json_to_jsonl(json.dumps(data, ensure_ascii=False)))
        if src == "jsonl" and dst == "yaml":
            return _write(target, obj_to_yaml(json.loads(jsonl_to_json(text))))
        if src == "yaml" and dst == "jsonl":
            return _write(target, json_to_jsonl(json.dumps(yaml_to_obj(text), ensure_ascii=False)))
        if src == "toml" and dst == "json":
            return _write(target, json.dumps(toml_to_obj(text), ensure_ascii=False, indent=2))
        if src == "json" and dst == "toml":
            return _write(target, obj_to_toml(json.loads(text)))
        if src == "toml" and dst == "yaml":
            return _write(target, obj_to_yaml(toml_to_obj(text)))
        if src == "yaml" and dst == "toml":
            return _write(target, obj_to_toml(yaml_to_obj(text)))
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
        if src in {"json", "yaml", "xml", "csv", "tsv", "jsonl", "toml"} and dst in {"txt", "log", "md"}:
            return _write(target, text)
        if src in {"txt", "log", "md", "html", "xml", "csv", "tsv", "ini", "yaml", "json"} and dst == src:
            return _write(target, text)
        # Generic lossless-as-possible fallback for any remaining text pair.
        _write(target, text)


register(TextConverter())
