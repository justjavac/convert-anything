"""Developer and system configuration formats: HCL, nginx, Apache config,
gitconfig, Makefiles, Debian control files, netrc, resolv.conf and sysctl.

Every parser is structural and standard-library only. HCL, nginx, Apache,
Makefile, netrc and resolv.conf convert to/from JSON; gitconfig, Debian
control and sysctl also round-trip through CSV/TSV. Malformed input raises
ConversionFailed instead of writing an empty or invalid file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_ROWS = 200_000
_MAX_DEPTH = 100


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _delimited(rows: list[dict[str, object]], delimiter: str) -> str:
    import csv
    import io

    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    fields = fields or ["value"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def _from_delimited(text: str, delimiter: str) -> list[dict[str, str]]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def _as_rows(value: object, keys: tuple[str, ...] = ("records", "rows", "items", "entries")) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in keys:
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


# -- HCL -----------------------------------------------------------------

_HCL_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_HCL_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


class _HclParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0
        self.length = len(text)

    def error(self, message: str) -> None:
        raise ConversionFailed(f"HCL parse error at offset {self.pos}: {message}")

    def skip(self, newlines: bool = True) -> None:
        while self.pos < self.length:
            char = self.text[self.pos]
            if char in " \t\r" or (newlines and char == "\n"):
                self.pos += 1
            elif char == "#" or self.text.startswith("//", self.pos):
                newline = self.text.find("\n", self.pos)
                self.pos = self.length if newline < 0 else newline + 1
            elif self.text.startswith("/*", self.pos):
                end = self.text.find("*/", self.pos + 2)
                if end < 0:
                    self.error("unterminated block comment")
                self.pos = end + 2
            else:
                break

    def parse_string(self) -> str:
        if self.pos >= self.length or self.text[self.pos] != '"':
            self.error("expected string")
        self.pos += 1
        out: list[str] = []
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == '"':
                self.pos += 1
                return "".join(out)
            if char == "\\":
                if self.pos + 1 >= self.length:
                    self.error("unterminated string escape")
                nxt = self.text[self.pos + 1]
                mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
                if nxt in mapping:
                    out.append(mapping[nxt])
                    self.pos += 2
                elif nxt in {"u", "U"}:
                    width = 4 if nxt == "u" else 8
                    digits = self.text[self.pos + 2:self.pos + 2 + width]
                    if len(digits) != width or not re.fullmatch(r"[0-9A-Fa-f]+", digits):
                        self.error("invalid unicode escape")
                    out.append(chr(int(digits, 16)))
                    self.pos += 2 + width
                else:
                    out.append(nxt)
                    self.pos += 2
            elif char == "\n":
                self.error("newline in string literal")
            else:
                out.append(char)
                self.pos += 1
        self.error("unterminated string")
        return ""

    def parse_heredoc(self) -> str:
        self.pos += 2
        indented = False
        if self.pos < self.length and self.text[self.pos] == "-":
            indented = True
            self.pos += 1
        match = _HCL_IDENT.match(self.text, self.pos)
        if not match:
            self.error("invalid heredoc marker")
        marker = match.group(0)
        self.pos = match.end()
        newline = self.text.find("\n", self.pos)
        if newline < 0:
            self.error("unterminated heredoc")
        if self.text[self.pos:newline].strip():
            self.error("unexpected text after heredoc marker")
        self.pos = newline + 1
        lines: list[str] = []
        while True:
            if self.pos >= self.length:
                self.error("unterminated heredoc")
            newline = self.text.find("\n", self.pos)
            if newline < 0:
                line = self.text[self.pos:]
                self.pos = self.length
            else:
                line = self.text[self.pos:newline]
                self.pos = newline + 1
            if line.strip() == marker:
                break
            lines.append(line)
        if indented:
            non_empty = [line for line in lines if line.strip()]
            if non_empty:
                strip = min(len(line) - len(line.lstrip()) for line in non_empty)
                lines = [line[strip:] if line.strip() else line for line in lines]
        return "\n".join(lines) + ("\n" if lines else "")

    def parse_raw_expression(self) -> str:
        start = self.pos
        depth = 0
        quote: str | None = None
        while self.pos < self.length:
            char = self.text[self.pos]
            if quote:
                if char == "\\":
                    self.pos += 2
                    continue
                if char == quote:
                    quote = None
                self.pos += 1
                continue
            if char in "\"'":
                quote = char
                self.pos += 1
                continue
            if char in "([{":
                depth += 1
                self.pos += 1
                continue
            if char in ")]}":
                if depth == 0:
                    break
                depth -= 1
                self.pos += 1
                continue
            if depth == 0 and (
                char in "\n,;"
                or char == "#"
                or self.text.startswith("//", self.pos)
                or self.text.startswith("/*", self.pos)
            ):
                break
            self.pos += 1
        raw = self.text[start:self.pos].strip()
        if not raw:
            self.error("empty expression")
        return raw

    def parse_value(self) -> object:
        self.skip()
        if self.pos >= self.length:
            self.error("missing value")
        char = self.text[self.pos]
        if char == '"':
            return self.parse_string()
        if self.text.startswith("<<", self.pos):
            return self.parse_heredoc()
        if char == "[":
            return self.parse_list()
        if char == "{":
            return self.parse_object()
        number = _HCL_NUMBER.match(self.text, self.pos)
        if number:
            end = number.end()
            if end >= self.length or self.text[end] in " \t\r\n,]}":
                self.pos = end
                raw = number.group(0)
                return float(raw) if any(mark in raw for mark in ".eE") else int(raw)
        raw = self.parse_raw_expression()
        if raw == "true":
            return True
        if raw == "false":
            return False
        if raw == "null":
            return None
        return raw

    def parse_list(self) -> list[object]:
        self.pos += 1
        items: list[object] = []
        while True:
            self.skip()
            if self.pos >= self.length:
                self.error("unterminated list")
            if self.text[self.pos] == "]":
                self.pos += 1
                return items
            items.append(self.parse_value())
            self.skip()
            if self.pos < self.length and self.text[self.pos] == ",":
                self.pos += 1

    def parse_object(self) -> dict[str, object]:
        self.pos += 1
        result: dict[str, object] = {}
        while True:
            self.skip()
            if self.pos >= self.length:
                self.error("unterminated object")
            if self.text[self.pos] == "}":
                self.pos += 1
                return result
            if self.text[self.pos] == '"':
                key = self.parse_string()
            else:
                match = _HCL_IDENT.match(self.text, self.pos)
                if not match:
                    self.error("expected object key")
                key = match.group(0)
                self.pos = match.end()
            self.skip(newlines=False)
            if self.pos >= self.length or self.text[self.pos] not in "=:":
                self.error("expected '=' or ':' in object")
            self.pos += 1
            if key in result:
                self.error(f"duplicate object key {key!r}")
            result[key] = self.parse_value()
            self.skip()
            if self.pos < self.length and self.text[self.pos] == ",":
                self.pos += 1

    def parse_body(self, closing: str | None = None, depth: int = 0) -> dict[str, object]:
        if depth > _MAX_DEPTH:
            self.error("nesting too deep")
        attributes: dict[str, object] = {}
        blocks: list[dict[str, object]] = []
        while True:
            self.skip()
            if self.pos >= self.length:
                if closing is not None:
                    self.error(f"missing closing {closing!r}")
                break
            char = self.text[self.pos]
            if closing is not None and char == closing:
                self.pos += 1
                break
            if char == "}":
                self.error("unexpected '}'")
            match = _HCL_IDENT.match(self.text, self.pos)
            if not match:
                self.error(f"expected identifier, found {char!r}")
            name = match.group(0)
            self.pos = match.end()
            self.skip(newlines=False)
            if self.pos < self.length and self.text[self.pos] == "=":
                self.pos += 1
                if name in attributes:
                    self.error(f"duplicate attribute {name!r}")
                attributes[name] = self.parse_value()
                continue
            labels: list[str] = []
            while True:
                self.skip(newlines=False)
                if self.pos >= self.length:
                    self.error("unexpected end of input in block header")
                char = self.text[self.pos]
                if char == "{":
                    self.pos += 1
                    break
                if char == '"':
                    labels.append(self.parse_string())
                    continue
                label = _HCL_IDENT.match(self.text, self.pos)
                if not label:
                    self.error(f"invalid block label near {char!r}")
                labels.append(label.group(0))
                self.pos = label.end()
            body = self.parse_body("}", depth + 1)
            blocks.append({"type": name, "labels": labels, "body": body})
            if len(blocks) > _MAX_ROWS:
                self.error("block limit exceeded")
        return {"attributes": attributes, "blocks": blocks}


def _parse_hcl(text: str) -> dict[str, object]:
    parser = _HclParser(text)
    body = parser.parse_body()
    if not body["attributes"] and not body["blocks"]:
        raise ConversionFailed("no HCL content found")
    return body


def _hcl_document(value: object, depth: int = 0) -> dict[str, object]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("HCL JSON nesting too deep")
    if not isinstance(value, dict):
        raise ConversionFailed("HCL JSON must be an object")
    if "attributes" in value or "blocks" in value:
        raw_attributes = value.get("attributes", {})
        raw_blocks = value.get("blocks", [])
    else:
        raw_attributes = value
        raw_blocks = []
    if not isinstance(raw_attributes, dict):
        raise ConversionFailed("HCL attributes must be an object")
    if not isinstance(raw_blocks, list):
        raise ConversionFailed("HCL blocks must be a list")
    attributes: dict[str, object] = {}
    for name, item in raw_attributes.items():
        if not _HCL_IDENT.fullmatch(str(name)):
            raise ConversionFailed(f"invalid HCL attribute name: {name!r}")
        attributes[str(name)] = _hcl_scalar(item, depth + 1)
    blocks: list[dict[str, object]] = []
    for block in raw_blocks:
        if not isinstance(block, dict):
            raise ConversionFailed("HCL block must be an object")
        block_type = str(block.get("type", "")).strip()
        if not _HCL_IDENT.fullmatch(block_type):
            raise ConversionFailed(f"invalid HCL block type: {block_type!r}")
        raw_labels = block.get("labels", [])
        if not isinstance(raw_labels, list) or not all(isinstance(label, str) for label in raw_labels):
            raise ConversionFailed("HCL block labels must be a list of strings")
        blocks.append(
            {
                "type": block_type,
                "labels": list(raw_labels),
                "body": _hcl_document(block.get("body", {}), depth + 1),
            }
        )
    return {"attributes": attributes, "blocks": blocks}


def _hcl_scalar(value: object, depth: int) -> object:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("HCL JSON nesting too deep")
    if value is None or isinstance(value, (bool, int, float, str)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            raise ConversionFailed("HCL cannot represent NaN or Infinity")
        return value
    if isinstance(value, list):
        return [_hcl_scalar(item, depth + 1) for item in value]
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, item in value.items():
            if not _HCL_IDENT.fullmatch(str(key)):
                raise ConversionFailed(f"invalid HCL object key: {key!r}")
            result[str(key)] = _hcl_scalar(item, depth + 1)
        return result
    raise ConversionFailed(f"HCL cannot represent value type: {type(value).__name__}")


def _hcl_key(name: str) -> str:
    return name if _HCL_IDENT.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _hcl_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ConversionFailed("HCL cannot represent NaN or Infinity")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_hcl_value(item) for item in value) + "]"
    if isinstance(value, dict):
        if not value:
            return "{}"
        parts = [f"{_hcl_key(str(key))} = {_hcl_value(item)}" for key, item in value.items()]
        return "{ " + ", ".join(parts) + " }"
    raise ConversionFailed(f"HCL cannot represent value type: {type(value).__name__}")


def _hcl_lines(body: dict[str, object], level: int) -> list[str]:
    lines: list[str] = []
    pad = "  " * level
    for name, value in body["attributes"].items():
        lines.append(f"{pad}{_hcl_key(name)} = {_hcl_value(value)}")
    for block in body["blocks"]:
        labels = " ".join(json.dumps(label, ensure_ascii=False) for label in block["labels"])
        header = block["type"] + (f" {labels}" if labels else "")
        lines.append(f"{pad}{header} {{")
        lines.extend(_hcl_lines(block["body"], level + 1))
        lines.append(f"{pad}}}")
    return lines


def _write_hcl(doc: dict[str, object]) -> str:
    lines = _hcl_lines(doc, 0)
    if not lines:
        raise ConversionFailed("no HCL content to write")
    return "\n".join(lines) + "\n"


class HclConverter(Converter):
    name = "hcl-convert"
    sources = frozenset({"hcl", "json"})
    targets = frozenset({"hcl", "json"})
    cost = 3
    note = "Convert HCL/Terraform-style configuration to/from JSON"
    pairs = frozenset({("hcl", "json"), ("json", "hcl")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "hcl":
            doc = _parse_hcl(_read_text(source))
        elif src == "json":
            try:
                doc = _hcl_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "hcl":
            _write_text(target, _write_hcl(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- nginx / Apache directive trees --------------------------------------

def _directive_document(value: object, label: str, depth: int = 0) -> dict[str, object]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed(f"{label} nesting too deep")
    if isinstance(value, dict):
        raw = value.get("directives")
        if raw is None and isinstance(value.get("block"), list):
            raw = value["block"]
    elif isinstance(value, list):
        raw = value
    else:
        raise ConversionFailed(f"{label} JSON must be an object or a list of directives")
    if not isinstance(raw, list) or not raw:
        raise ConversionFailed(f"no {label} directives to write")
    directives: list[dict[str, object]] = []
    for node in raw:
        if not isinstance(node, dict):
            raise ConversionFailed(f"{label} directive must be an object")
        name = str(node.get("name", "")).strip()
        if not name or any(char in name for char in " \t\r\n{};"):
            raise ConversionFailed(f"invalid {label} directive name: {name!r}")
        raw_args = node.get("args", [])
        if raw_args is None:
            raw_args = []
        if not isinstance(raw_args, list):
            raise ConversionFailed(f"{label} directive args must be a list")
        item: dict[str, object] = {"name": name, "args": [_stringify(arg) for arg in raw_args]}
        block = node.get("block")
        if block is not None:
            item["block"] = _directive_document(block, label, depth + 1)["directives"]
        directives.append(item)
        if len(directives) > _MAX_ROWS:
            raise ConversionFailed(f"{label} directive limit exceeded")
    return {"directives": directives}


# -- nginx ---------------------------------------------------------------

def _nginx_tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if char == "#":
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char in "{};":
            tokens.append((char, char))
            index += 1
            continue
        if char in "\"'":
            quote = char
            index += 1
            buffer: list[str] = []
            while index < length and text[index] != quote:
                if text[index] == "\\" and index + 1 < length:
                    nxt = text[index + 1]
                    buffer.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt))
                    index += 2
                else:
                    buffer.append(text[index])
                    index += 1
            if index >= length:
                raise ConversionFailed("unterminated quoted string in nginx config")
            index += 1
            tokens.append(("word", "".join(buffer)))
            continue
        start = index
        while index < length and text[index] not in " \t\r\n{};\"'":
            index += 1
        tokens.append(("word", text[start:index]))
    return tokens


def _parse_nginx(text: str) -> dict[str, object]:
    tokens = _nginx_tokens(text)
    position = 0

    def parse_block(depth: int) -> list[dict[str, object]]:
        nonlocal position
        if depth > _MAX_DEPTH:
            raise ConversionFailed("nginx config nesting too deep")
        directives: list[dict[str, object]] = []
        while position < len(tokens):
            kind, value = tokens[position]
            if kind == "}":
                if depth == 0:
                    raise ConversionFailed("unexpected '}' in nginx config")
                position += 1
                return directives
            if kind in {";", "{"}:
                raise ConversionFailed(f"unexpected {kind!r} in nginx config")
            name = value
            position += 1
            args: list[str] = []
            block: list[dict[str, object]] | None = None
            while True:
                if position >= len(tokens):
                    raise ConversionFailed(f"nginx directive {name!r} is missing ';' or '{{'")
                next_kind, next_value = tokens[position]
                if next_kind == "word":
                    args.append(next_value)
                    position += 1
                elif next_kind == ";":
                    position += 1
                    break
                elif next_kind == "{":
                    position += 1
                    block = parse_block(depth + 1)
                    if position < len(tokens) and tokens[position][0] == ";":
                        position += 1
                    break
                else:
                    raise ConversionFailed(f"unexpected '}}' in nginx directive {name!r}")
            node: dict[str, object] = {"name": name, "args": args}
            if block is not None:
                node["block"] = block
            directives.append(node)
            if len(directives) > _MAX_ROWS:
                raise ConversionFailed("nginx directive limit exceeded")
        if depth != 0:
            raise ConversionFailed("unterminated block in nginx config")
        return directives

    directives = parse_block(0)
    if not directives:
        raise ConversionFailed("no nginx directives found")
    return {"directives": directives}


def _nginx_arg(arg: str) -> str:
    if arg and not any(char in arg for char in " \t\r\n;{}#\"'\\"):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _nginx_lines(directives: list[dict[str, object]], level: int) -> list[str]:
    lines: list[str] = []
    pad = "  " * level
    for node in directives:
        args = " ".join(_nginx_arg(str(arg)) for arg in node["args"])
        head = str(node["name"]) + (f" {args}" if args else "")
        if "block" in node:
            lines.append(f"{pad}{head} {{")
            lines.extend(_nginx_lines(node["block"], level + 1))
            lines.append(f"{pad}}}")
        else:
            lines.append(f"{pad}{head};")
    return lines


def _write_nginx(doc: dict[str, object]) -> str:
    lines = _nginx_lines(doc["directives"], 0)
    if not lines:
        raise ConversionFailed("no nginx directives to write")
    return "\n".join(lines) + "\n"


class NginxConverter(Converter):
    name = "nginx-convert"
    sources = frozenset({"nginx", "json"})
    targets = frozenset({"nginx", "json"})
    cost = 3
    note = "Convert nginx configuration files to/from JSON directive trees"
    pairs = frozenset({("nginx", "json"), ("json", "nginx")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "nginx":
            doc = _parse_nginx(_read_text(source))
        elif src == "json":
            try:
                doc = _directive_document(json.loads(_read_text(source)), "nginx")
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "nginx":
            _write_text(target, _write_nginx(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Apache httpd.conf ---------------------------------------------------

_APACHE_SECTION = re.compile(r"^<(?P<name>[A-Za-z][A-Za-z0-9_]*)(?:\s+(?P<args>.*?))?\s*>$")
_APACHE_CLOSE = re.compile(r"^</(?P<name>[A-Za-z][A-Za-z0-9_]*)\s*>$")


def _apache_args(text: str) -> list[str]:
    args: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t":
            index += 1
            continue
        if char in "\"'":
            quote = char
            index += 1
            buffer: list[str] = []
            while index < length and text[index] != quote:
                if text[index] == "\\" and index + 1 < length:
                    buffer.append(text[index + 1])
                    index += 2
                else:
                    buffer.append(text[index])
                    index += 1
            if index >= length:
                raise ConversionFailed("unterminated quoted argument in Apache config")
            index += 1
            args.append("".join(buffer))
            continue
        start = index
        while index < length and text[index] not in " \t":
            index += 1
        args.append(text[start:index])
    return args


def _parse_apacheconf(text: str) -> dict[str, object]:
    root: list[dict[str, object]] = []
    stack: list[list[dict[str, object]]] = [root]
    names: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        close = _APACHE_CLOSE.match(line)
        if close:
            if not names or names[-1] != close.group("name"):
                raise ConversionFailed(f"unexpected Apache closing tag: {line!r}")
            names.pop()
            stack.pop()
            continue
        section = _APACHE_SECTION.match(line)
        if section:
            name = section.group("name")
            args = _apache_args(section.group("args") or "")
            node: dict[str, object] = {"name": name, "args": args, "block": []}
            stack[-1].append(node)
            stack.append(node["block"])
            names.append(name)
            continue
        if line.startswith("<"):
            raise ConversionFailed(f"invalid Apache section header: {line!r}")
        parts = _apache_args(line)
        if not parts:
            continue
        stack[-1].append({"name": parts[0], "args": parts[1:]})
        if len(stack[-1]) > _MAX_ROWS:
            raise ConversionFailed("Apache directive limit exceeded")
    if names:
        raise ConversionFailed(f"unterminated Apache section: <{names[-1]}>")
    if not root:
        raise ConversionFailed("no Apache directives found")
    return {"directives": root}


def _apache_quote(arg: str) -> str:
    if arg and not any(char in arg for char in " \t\r\n\"'\\"):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _apache_lines(directives: list[dict[str, object]], level: int) -> list[str]:
    lines: list[str] = []
    pad = "  " * level
    for node in directives:
        args = " ".join(_apache_quote(str(arg)) for arg in node["args"])
        head = str(node["name"]) + (f" {args}" if args else "")
        if "block" in node:
            lines.append(f"{pad}<{head}>")
            lines.extend(_apache_lines(node["block"], level + 1))
            lines.append(f"{pad}</{node['name']}>")
        else:
            lines.append(f"{pad}{head}")
    return lines


def _write_apacheconf(doc: dict[str, object]) -> str:
    lines = _apache_lines(doc["directives"], 0)
    if not lines:
        raise ConversionFailed("no Apache directives to write")
    return "\n".join(lines) + "\n"


class ApacheconfConverter(Converter):
    name = "apacheconf-convert"
    sources = frozenset({"apacheconf", "json"})
    targets = frozenset({"apacheconf", "json"})
    cost = 3
    note = "Convert Apache httpd.conf files to/from JSON directive trees"
    pairs = frozenset({("apacheconf", "json"), ("json", "apacheconf")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "apacheconf":
            doc = _parse_apacheconf(_read_text(source))
        elif src == "json":
            try:
                doc = _directive_document(json.loads(_read_text(source)), "Apache")
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "apacheconf":
            _write_text(target, _write_apacheconf(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- gitconfig -----------------------------------------------------------

_GIT_SECTION = re.compile(r'^\[\s*([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]\s*$')
_GIT_ENTRY = re.compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:=\s*(.*))?$")


def _gitconfig_unescape(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        char = match.group(1)
        return {"n": "\n", "t": "\t", "b": "\b", "\\": "\\", '"': '"'}.get(char, char)

    return re.sub(r"\\(.)", replace, value)


def _gitconfig_escape(value: str) -> str:
    if value and not any(char in value for char in ' \t\r\n"\\#;') and not value.startswith(("#", ";")):
        return value
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _parse_gitconfig(text: str) -> dict[str, object]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        match = _GIT_SECTION.match(line)
        if match:
            subsection = match.group(2)
            if subsection is not None:
                subsection = _gitconfig_unescape(subsection)
            current = {
                "section": match.group(1).lower(),
                "subsection": subsection or "",
                "entries": [],
            }
            sections.append(current)
            continue
        if current is None:
            raise ConversionFailed("gitconfig entry appears before any section")
        entry = _GIT_ENTRY.match(raw)
        if not entry:
            raise ConversionFailed(f"invalid gitconfig line: {raw.strip()!r}")
        value = entry.group(2)
        if value is None:
            value = "true"
        else:
            value = value.strip()
            if value.startswith('"') and value.endswith('"') and len(value) >= 2:
                value = _gitconfig_unescape(value[1:-1])
            else:
                value = re.split(r"\s+[#;]", value, maxsplit=1)[0].rstrip()
                value = _gitconfig_unescape(value)
        current["entries"].append({"key": entry.group(1).lower(), "value": value})
        if len(current["entries"]) > _MAX_ROWS:
            raise ConversionFailed("gitconfig entry limit exceeded")
    if not sections:
        raise ConversionFailed("no gitconfig sections found")
    return {"sections": sections}


def _gitconfig_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("sections"), list):
        raw_sections = value["sections"]
    elif isinstance(value, list):
        raw_sections = value
    else:
        raise ConversionFailed("gitconfig JSON must be an object with sections or a list")
    if not raw_sections:
        raise ConversionFailed("no gitconfig sections to write")
    sections: list[dict[str, object]] = []
    for raw in raw_sections:
        if not isinstance(raw, dict):
            raise ConversionFailed("gitconfig section must be an object")
        section = str(raw.get("section", "")).strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", section):
            raise ConversionFailed(f"invalid gitconfig section name: {section!r}")
        subsection = _stringify(raw.get("subsection", ""))
        raw_entries = raw.get("entries", [])
        if not isinstance(raw_entries, list):
            raise ConversionFailed("gitconfig entries must be a list")
        entries: list[dict[str, str]] = []
        for entry in raw_entries:
            if not isinstance(entry, dict):
                raise ConversionFailed("gitconfig entry must be an object")
            key = str(entry.get("key", "")).strip().lower()
            if not re.fullmatch(r"[a-z][a-z0-9-]*", key):
                raise ConversionFailed(f"invalid gitconfig key: {key!r}")
            entries.append({"key": key, "value": _stringify(entry.get("value", ""))})
        sections.append({"section": section, "subsection": subsection, "entries": entries})
    return {"sections": sections}


def _gitconfig_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for section in doc["sections"]:
        for entry in section["entries"]:
            rows.append(
                {
                    "section": section["section"],
                    "subsection": section["subsection"],
                    "key": entry["key"],
                    "value": entry["value"],
                }
            )
    return rows


def _gitconfig_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for row in rows:
        section = str(row.get("section", "")).strip().lower()
        subsection = str(row.get("subsection", "") or "")
        key = str(row.get("key", "")).strip().lower()
        if not section or not key:
            raise ConversionFailed("gitconfig CSV rows require section and key")
        if current is None or current["section"] != section or current["subsection"] != subsection:
            current = {"section": section, "subsection": subsection, "entries": []}
            sections.append(current)
        current["entries"].append({"key": key, "value": str(row.get("value", ""))})
    if not sections:
        raise ConversionFailed("no gitconfig rows to write")
    return _gitconfig_document({"sections": sections})


def _write_gitconfig(doc: dict[str, object]) -> str:
    blocks: list[str] = []
    for section in doc["sections"]:
        subsection = section["subsection"]
        if subsection:
            header = f'[{section["section"]} "{_gitconfig_escape(subsection)}"]'
        else:
            header = f"[{section['section']}]"
        lines = [header]
        for entry in section["entries"]:
            value = entry["value"]
            if value == "":
                lines.append(f"\t{entry['key']} =")
            else:
                lines.append(f"\t{entry['key']} = {_gitconfig_escape(value)}")
        blocks.append("\n".join(lines))
    if not blocks:
        raise ConversionFailed("no gitconfig sections to write")
    return "\n\n".join(blocks) + "\n"


class GitconfigConverter(Converter):
    name = "gitconfig-convert"
    sources = frozenset({"gitconfig", "json", "csv", "tsv"})
    targets = frozenset({"gitconfig", "json", "csv", "tsv"})
    cost = 3
    note = "Convert git configuration files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gitconfig", "json", "csv", "tsv")
        for target in ("gitconfig", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gitconfig":
            doc = _parse_gitconfig(_read_text(source))
        elif src == "json":
            try:
                doc = _gitconfig_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _gitconfig_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "gitconfig":
            _write_text(target, _write_gitconfig(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_gitconfig_rows(doc), "\t" if dst == "tsv" else ","))


# -- Makefile ------------------------------------------------------------

_MAKE_VAR = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*(\+=|:=|\?=|=)\s*(.*)$")
_MAKE_RULE = re.compile(r"^([^:=\s][^:=]*?)\s*:\s*(.*)$")


def _parse_makefile(text: str) -> dict[str, object]:
    variables: list[dict[str, object]] = []
    rules: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    raw_lines = text.splitlines()
    index = 0
    while index < len(raw_lines):
        raw = raw_lines[index]
        if raw.startswith("\t"):
            if current is None:
                raise ConversionFailed("Makefile recipe line appears before any rule")
            current["recipe"].append(raw[1:])
            index += 1
            continue
        line = raw
        while (
            line.rstrip().endswith("\\")
            and index + 1 < len(raw_lines)
            and not raw_lines[index + 1].startswith("\t")
        ):
            line = line.rstrip()[:-1] + " " + raw_lines[index + 1].strip()
            index += 1
        index += 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        variable = _MAKE_VAR.match(stripped)
        if variable and ":" not in variable.group(1):
            variables.append(
                {
                    "name": variable.group(1),
                    "operator": variable.group(2),
                    "value": variable.group(3).strip(),
                }
            )
            current = None
            if len(variables) > _MAX_ROWS:
                raise ConversionFailed("Makefile variable limit exceeded")
            continue
        rule = _MAKE_RULE.match(stripped)
        if not rule:
            raise ConversionFailed(f"invalid Makefile line: {stripped!r}")
        targets = rule.group(1).split()
        rest = rule.group(2)
        inline_recipe: list[str] = []
        if ";" in rest:
            rest, _, recipe_text = rest.partition(";")
            inline_recipe.append(recipe_text.strip())
        if not targets:
            raise ConversionFailed(f"Makefile rule has no targets: {stripped!r}")
        current = {"targets": targets, "prerequisites": rest.split(), "recipe": inline_recipe}
        rules.append(current)
        if len(rules) > _MAX_ROWS:
            raise ConversionFailed("Makefile rule limit exceeded")
    if not variables and not rules:
        raise ConversionFailed("no Makefile content found")
    return {"variables": variables, "rules": rules}


def _makefile_document(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConversionFailed("Makefile JSON must be an object with variables and rules")
    raw_variables = value.get("variables", [])
    raw_rules = value.get("rules", [])
    if not isinstance(raw_variables, list) or not isinstance(raw_rules, list):
        raise ConversionFailed("Makefile variables and rules must be lists")
    variables: list[dict[str, object]] = []
    for item in raw_variables:
        if not isinstance(item, dict):
            raise ConversionFailed("Makefile variable must be an object")
        name = str(item.get("name", "")).strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", name):
            raise ConversionFailed(f"invalid Makefile variable name: {name!r}")
        operator = str(item.get("operator", "=")).strip() or "="
        if operator not in {"=", ":=", "+=", "?="}:
            raise ConversionFailed(f"invalid Makefile operator: {operator!r}")
        variables.append({"name": name, "operator": operator, "value": _stringify(item.get("value", ""))})
    rules: list[dict[str, object]] = []
    for item in raw_rules:
        if not isinstance(item, dict):
            raise ConversionFailed("Makefile rule must be an object")
        raw_targets = item.get("targets", [])
        if isinstance(raw_targets, str):
            raw_targets = raw_targets.split()
        if not isinstance(raw_targets, list) or not raw_targets:
            raise ConversionFailed("Makefile rule requires at least one target")
        targets = [str(target) for target in raw_targets]
        if any(not target or any(char in target for char in " \t\n:") for target in targets):
            raise ConversionFailed("invalid Makefile target name")
        raw_prerequisites = item.get("prerequisites", [])
        if isinstance(raw_prerequisites, str):
            raw_prerequisites = raw_prerequisites.split()
        if not isinstance(raw_prerequisites, list):
            raise ConversionFailed("Makefile prerequisites must be a list")
        raw_recipe = item.get("recipe", [])
        if isinstance(raw_recipe, str):
            raw_recipe = raw_recipe.splitlines()
        if not isinstance(raw_recipe, list):
            raise ConversionFailed("Makefile recipe must be a list")
        recipe = [str(line) for line in raw_recipe]
        rules.append(
            {
                "targets": targets,
                "prerequisites": [str(prereq) for prereq in raw_prerequisites],
                "recipe": recipe,
            }
        )
    if not variables and not rules:
        raise ConversionFailed("no Makefile content to write")
    return {"variables": variables, "rules": rules}


def _write_makefile(doc: dict[str, object]) -> str:
    lines: list[str] = []
    for variable in doc["variables"]:
        line = f"{variable['name']} {variable['operator']} {variable['value']}".rstrip()
        lines.append(line)
    if doc["variables"] and doc["rules"]:
        lines.append("")
    for rule in doc["rules"]:
        head = " ".join(rule["targets"]) + ":"
        if rule["prerequisites"]:
            head += " " + " ".join(rule["prerequisites"])
        lines.append(head)
        for recipe_line in rule["recipe"]:
            lines.append("\t" + recipe_line)
    if not lines:
        raise ConversionFailed("no Makefile content to write")
    return "\n".join(lines) + "\n"


class MakefileConverter(Converter):
    name = "makefile-convert"
    sources = frozenset({"makefile", "json"})
    targets = frozenset({"makefile", "json"})
    cost = 3
    note = "Convert Makefiles (variables, rules, recipes) to/from JSON"
    pairs = frozenset({("makefile", "json"), ("json", "makefile")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "makefile":
            doc = _parse_makefile(_read_text(source))
        elif src == "json":
            try:
                doc = _makefile_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "makefile":
            _write_text(target, _write_makefile(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Debian control ------------------------------------------------------

_DEB_FIELD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")


def _parse_debcontrol(text: str) -> dict[str, object]:
    stanzas: list[dict[str, str]] = []
    current: dict[str, str] = {}
    last_field: str | None = None
    for raw in text.splitlines():
        if not raw.strip():
            if current:
                stanzas.append(current)
                current = {}
                last_field = None
            continue
        if raw.startswith("#"):
            continue
        if raw[0] in " \t":
            if last_field is None:
                raise ConversionFailed("Debian control continuation line without a field")
            current[last_field] += "\n" + raw.strip()
            continue
        if ":" not in raw:
            raise ConversionFailed(f"invalid Debian control line: {raw!r}")
        field, _, value = raw.partition(":")
        field = field.strip()
        if not _DEB_FIELD.fullmatch(field):
            raise ConversionFailed(f"invalid Debian control field: {field!r}")
        if field in current:
            raise ConversionFailed(f"duplicate Debian control field: {field!r}")
        current[field] = value.strip()
        last_field = field
        if len(current) > _MAX_ROWS:
            raise ConversionFailed("Debian control field limit exceeded")
    if current:
        stanzas.append(current)
    if not stanzas:
        raise ConversionFailed("no Debian control stanzas found")
    return {"stanzas": stanzas}


def _debcontrol_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("stanzas"), list):
        raw_stanzas = value["stanzas"]
    elif isinstance(value, list):
        raw_stanzas = value
    else:
        raise ConversionFailed("Debian control JSON must be an object with stanzas or a list")
    stanzas: list[dict[str, str]] = []
    for raw in raw_stanzas:
        if not isinstance(raw, dict):
            raise ConversionFailed("Debian control stanza must be an object")
        stanza: dict[str, str] = {}
        for field, item in raw.items():
            name = str(field).strip()
            if not _DEB_FIELD.fullmatch(name):
                raise ConversionFailed(f"invalid Debian control field: {name!r}")
            stanza[name] = _stringify(item)
        if stanza:
            stanzas.append(stanza)
    if not stanzas:
        raise ConversionFailed("no Debian control stanzas to write")
    return {"stanzas": stanzas}


def _debcontrol_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    return [dict(stanza) for stanza in doc["stanzas"]]


def _debcontrol_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    stanzas: list[dict[str, object]] = []
    for row in rows:
        stanza = {str(key): _stringify(value) for key, value in row.items() if value != "" and value is not None}
        if stanza:
            stanzas.append(stanza)
    if not stanzas:
        raise ConversionFailed("no Debian control rows to write")
    return _debcontrol_document({"stanzas": stanzas})


def _write_debcontrol(doc: dict[str, object]) -> str:
    blocks: list[str] = []
    for stanza in doc["stanzas"]:
        lines: list[str] = []
        for field, value in stanza.items():
            parts = value.split("\n")
            lines.append(f"{field}: {parts[0]}")
            for continuation in parts[1:]:
                lines.append(f" {continuation}")
        blocks.append("\n".join(lines))
    if not blocks:
        raise ConversionFailed("no Debian control stanzas to write")
    return "\n\n".join(blocks) + "\n"


class DebcontrolConverter(Converter):
    name = "debcontrol-convert"
    sources = frozenset({"debcontrol", "json", "csv", "tsv"})
    targets = frozenset({"debcontrol", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Debian control stanzas to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("debcontrol", "json", "csv", "tsv")
        for target in ("debcontrol", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "debcontrol":
            doc = _parse_debcontrol(_read_text(source))
        elif src == "json":
            try:
                doc = _debcontrol_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _debcontrol_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "debcontrol":
            _write_text(target, _write_debcontrol(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_debcontrol_rows(doc), "\t" if dst == "tsv" else ","))


# -- netrc ---------------------------------------------------------------

def _netrc_tokens(line: str) -> list[str]:
    tokens: list[str] = []
    index = 0
    length = len(line)
    while index < length:
        char = line[index]
        if char in " \t":
            index += 1
            continue
        if char == "#":
            break
        if char in "\"'":
            quote = char
            index += 1
            buffer: list[str] = []
            while index < length and line[index] != quote:
                if line[index] == "\\" and index + 1 < length:
                    buffer.append(line[index + 1])
                    index += 2
                else:
                    buffer.append(line[index])
                    index += 1
            if index >= length:
                raise ConversionFailed("unterminated quote in netrc")
            index += 1
            tokens.append("".join(buffer))
            continue
        start = index
        while index < length and line[index] not in " \t":
            index += 1
        tokens.append(line[start:index])
    return tokens


def _parse_netrc(text: str) -> dict[str, object]:
    entries: list[dict[str, object]] = []
    macros: dict[str, str] = {}
    tokens: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        index += 1
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("macdef "):
            name = stripped[len("macdef "):].strip()
            if not name or " " in name:
                raise ConversionFailed("netrc macdef requires a single name")
            body: list[str] = []
            while index < len(lines) and lines[index].strip():
                body.append(lines[index])
                index += 1
            macros[name] = "\n".join(body)
            continue
        tokens.extend(_netrc_tokens(stripped))
    current: dict[str, object] | None = None
    position = 0
    while position < len(tokens):
        token = tokens[position]
        position += 1
        if token == "machine":
            if position >= len(tokens):
                raise ConversionFailed("netrc machine keyword requires a name")
            current = {"machine": tokens[position], "login": "", "password": "", "account": ""}
            position += 1
            entries.append(current)
        elif token == "default":
            current = {"machine": "default", "login": "", "password": "", "account": ""}
            entries.append(current)
        elif token in {"login", "password", "account"}:
            if current is None:
                raise ConversionFailed(f"netrc {token} appears before machine or default")
            if position >= len(tokens):
                raise ConversionFailed(f"netrc {token} requires a value")
            current[token] = tokens[position]
            position += 1
        else:
            raise ConversionFailed(f"unexpected netrc token: {token!r}")
        if len(entries) > _MAX_ROWS:
            raise ConversionFailed("netrc entry limit exceeded")
    if not entries and not macros:
        raise ConversionFailed("no netrc entries found")
    return {"entries": entries, "macros": macros}


def _netrc_document(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConversionFailed("netrc JSON must be an object with entries")
    raw_entries = value.get("entries", [])
    if not isinstance(raw_entries, list):
        raise ConversionFailed("netrc entries must be a list")
    entries: list[dict[str, str]] = []
    for raw in raw_entries:
        if not isinstance(raw, dict):
            raise ConversionFailed("netrc entry must be an object")
        machine = _stringify(raw.get("machine", "")).strip()
        if not machine or any(char in machine for char in " \t\r\n"):
            raise ConversionFailed(f"invalid netrc machine: {machine!r}")
        entries.append(
            {
                "machine": machine,
                "login": _stringify(raw.get("login", "")),
                "password": _stringify(raw.get("password", "")),
                "account": _stringify(raw.get("account", "")),
            }
        )
    raw_macros = value.get("macros", {})
    if not isinstance(raw_macros, dict):
        raise ConversionFailed("netrc macros must be an object")
    macros: dict[str, str] = {}
    for name, body in raw_macros.items():
        macro_name = str(name).strip()
        if not macro_name or " " in macro_name:
            raise ConversionFailed(f"invalid netrc macro name: {name!r}")
        macros[macro_name] = _stringify(body)
    if not entries and not macros:
        raise ConversionFailed("no netrc entries to write")
    return {"entries": entries, "macros": macros}


def _netrc_quote(token: str) -> str:
    if token and not any(char in token for char in ' \t\r\n"\'\\#'):
        return token
    return '"' + token.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _write_netrc(doc: dict[str, object]) -> str:
    lines: list[str] = []
    for entry in doc["entries"]:
        if entry["machine"] == "default":
            lines.append("default")
        else:
            lines.append(f"machine {_netrc_quote(entry['machine'])}")
        for key in ("login", "password", "account"):
            if entry.get(key, ""):
                lines.append(f"\t{key} {_netrc_quote(entry[key])}")
    macros = doc.get("macros", {})
    if macros:
        if lines:
            lines.append("")
        for name, body in macros.items():
            lines.append(f"macdef {name}")
            lines.extend(body.splitlines() or [""])
            lines.append("")
        while lines and lines[-1] == "":
            lines.pop()
    if not lines:
        raise ConversionFailed("no netrc entries to write")
    return "\n".join(lines) + "\n"


class NetrcConverter(Converter):
    name = "netrc-convert"
    sources = frozenset({"netrc", "json"})
    targets = frozenset({"netrc", "json"})
    cost = 3
    note = "Convert .netrc login definitions to/from JSON"
    pairs = frozenset({("netrc", "json"), ("json", "netrc")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "netrc":
            doc = _parse_netrc(_read_text(source))
        elif src == "json":
            try:
                doc = _netrc_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "netrc":
            _write_text(target, _write_netrc(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- resolv.conf ---------------------------------------------------------

_RESOLV_KEYWORDS = {"nameserver", "search", "domain", "options", "sortlist"}


def _parse_resolv(text: str) -> dict[str, object]:
    directives: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        parts = line.split()
        keyword = parts[0].lower()
        if keyword not in _RESOLV_KEYWORDS:
            raise ConversionFailed(f"unknown resolv.conf directive: {parts[0]!r}")
        values = parts[1:]
        if not values:
            raise ConversionFailed(f"resolv.conf {keyword} requires a value")
        directives.append({"keyword": keyword, "values": values})
        if len(directives) > _MAX_ROWS:
            raise ConversionFailed("resolv.conf directive limit exceeded")
    if not directives:
        raise ConversionFailed("no resolv.conf directives found")
    return {"directives": directives}


def _resolv_document(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        raw = value.get("directives")
    elif isinstance(value, list):
        raw = value
    else:
        raise ConversionFailed("resolv.conf JSON must be an object with directives")
    if not isinstance(raw, list) or not raw:
        raise ConversionFailed("no resolv.conf directives to write")
    directives: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConversionFailed("resolv.conf directive must be an object")
        keyword = str(item.get("keyword", "")).strip().lower()
        if keyword not in _RESOLV_KEYWORDS:
            raise ConversionFailed(f"unknown resolv.conf directive: {keyword!r}")
        raw_values = item.get("values", [])
        if isinstance(raw_values, str):
            raw_values = raw_values.split()
        if not isinstance(raw_values, list) or not raw_values:
            raise ConversionFailed(f"resolv.conf {keyword} requires at least one value")
        values = [_stringify(value) for value in raw_values]
        if any(not value or any(char in value for char in " \t\r\n") for value in values):
            raise ConversionFailed(f"invalid resolv.conf value for {keyword}")
        directives.append({"keyword": keyword, "values": values})
    return {"directives": directives}


def _write_resolv(doc: dict[str, object]) -> str:
    lines = [f"{item['keyword']} {' '.join(item['values'])}" for item in doc["directives"]]
    if not lines:
        raise ConversionFailed("no resolv.conf directives to write")
    return "\n".join(lines) + "\n"


class ResolvConverter(Converter):
    name = "resolv-convert"
    sources = frozenset({"resolv", "json"})
    targets = frozenset({"resolv", "json"})
    cost = 3
    note = "Convert resolv.conf resolver configuration to/from JSON"
    pairs = frozenset({("resolv", "json"), ("json", "resolv")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "resolv":
            doc = _parse_resolv(_read_text(source))
        elif src == "json":
            try:
                doc = _resolv_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "resolv":
            _write_text(target, _write_resolv(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- sysctl --------------------------------------------------------------

_SYSCTL_KEY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def _parse_sysctl(text: str) -> dict[str, object]:
    settings: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("-"):
            line = line[1:].lstrip()
        if "=" not in line:
            raise ConversionFailed(f"invalid sysctl line: {raw.strip()!r}")
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not _SYSCTL_KEY.fullmatch(key):
            raise ConversionFailed(f"invalid sysctl key: {key!r}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        settings.append({"key": key, "value": value})
        if len(settings) > _MAX_ROWS:
            raise ConversionFailed("sysctl setting limit exceeded")
    if not settings:
        raise ConversionFailed("no sysctl settings found")
    return {"settings": settings}


def _sysctl_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("settings"), list):
        raw = value["settings"]
    elif isinstance(value, dict) and "settings" not in value:
        raw = [{"key": key, "value": item} for key, item in value.items()]
    elif isinstance(value, list):
        raw = value
    else:
        raise ConversionFailed("sysctl JSON must be an object with settings or a list")
    if not raw:
        raise ConversionFailed("no sysctl settings to write")
    settings: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConversionFailed("sysctl setting must be an object")
        key = str(item.get("key", "")).strip()
        if not _SYSCTL_KEY.fullmatch(key):
            raise ConversionFailed(f"invalid sysctl key: {key!r}")
        settings.append({"key": key, "value": _stringify(item.get("value", ""))})
    return {"settings": settings}


def _sysctl_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    return _sysctl_document(
        [{"key": row.get("key", ""), "value": row.get("value", "")} for row in rows]
    )


def _sysctl_value(value: str) -> str:
    if value == "" or any(char in value for char in " \t\r\n#;") or value[0] in "\"'":
        if '"' in value and "'" in value:
            raise ConversionFailed("sysctl value contains both quote types and whitespace")
        quote = "'" if '"' in value else '"'
        return f"{quote}{value}{quote}"
    return value


def _write_sysctl(doc: dict[str, object]) -> str:
    lines = [f"{item['key']} = {_sysctl_value(item['value'])}" for item in doc["settings"]]
    if not lines:
        raise ConversionFailed("no sysctl settings to write")
    return "\n".join(lines) + "\n"


class SysctlConverter(Converter):
    name = "sysctl-convert"
    sources = frozenset({"sysctl", "json", "csv", "tsv"})
    targets = frozenset({"sysctl", "json", "csv", "tsv"})
    cost = 3
    note = "Convert sysctl.conf kernel settings to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("sysctl", "json", "csv", "tsv")
        for target in ("sysctl", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sysctl":
            doc = _parse_sysctl(_read_text(source))
        elif src == "json":
            try:
                doc = _sysctl_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _sysctl_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "sysctl":
            _write_text(target, _write_sysctl(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(doc["settings"], "\t" if dst == "tsv" else ","))


# -- logrotate -----------------------------------------------------------

_LOG_FLAGS = frozenset(
    {
        "missingok", "notifempty", "compress", "delaycompress", "sharedscripts",
        "copytruncate", "dateext", "nocreate", "nocompress", "nomail",
        "noolddir", "mailfirst", "maillast", "ifempty", "createolddir",
        "shred", "noshred", "allowhardlink", "ignoreduplicates", "nocheck",
        "daily", "weekly", "monthly", "yearly", "hourly",
    }
)
_LOG_INTS = frozenset({"rotate", "maxage", "minage", "start"})
_LOG_SCRIPTS = frozenset({"prerotate", "postrotate", "firstaction", "lastaction", "preremove"})


def _log_split(line: str) -> list[str]:
    import shlex

    try:
        return shlex.split(line, posix=True)
    except ValueError:
        return line.split()


def _log_strip_comment(line: str) -> str:
    out: list[str] = []
    quote: str | None = None
    for char in line:
        if quote is not None:
            out.append(char)
            if char == quote:
                quote = None
        elif char in {"'", '"'}:
            quote = char
            out.append(char)
        elif char == "#":
            break
        else:
            out.append(char)
    return "".join(out).strip()


def _log_directive(line: str) -> tuple[str, object]:
    parts = line.split(None, 1)
    key = parts[0]
    value = parts[1].strip() if len(parts) > 1 else ""
    lowered = key.lower()
    if lowered in _LOG_FLAGS:
        return key, True
    if lowered in _LOG_INTS:
        try:
            return key, int(value.split()[0])
        except (ValueError, IndexError):
            return key, value
    if not value:
        return key, True
    return key, value


def _log_script_body(lines: list[str]) -> str:
    non_empty = [line for line in lines if line.strip()]
    if not non_empty:
        return ""
    indent = min(len(line) - len(line.lstrip()) for line in non_empty)
    body = [line[indent:] if len(line) >= indent else line for line in lines]
    return "\n".join(body).strip("\n")


def _parse_logrotate(text: str) -> dict[str, object]:
    document: dict[str, object] = {"format": "logrotate", "global": {}, "blocks": []}
    global_directives: dict[str, object] = document["global"]  # type: ignore[assignment]
    blocks: list[dict[str, object]] = document["blocks"]  # type: ignore[assignment]
    pending_paths: list[str] = []
    current: dict[str, object] | None = None
    in_script = False
    script_name = ""
    script_lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if in_script:
            if raw.strip().lower() == "endscript":
                if current is not None:
                    scripts = current["scripts"]
                    assert isinstance(scripts, dict)
                    scripts[script_name] = _log_script_body(script_lines)
                in_script = False
                script_name = ""
                script_lines = []
            else:
                script_lines.append(raw)
            continue
        line = _log_strip_comment(raw)
        if not line:
            continue
        if current is not None:
            if line == "}":
                current = None
                continue
            keyword = line.split(None, 1)[0].lower()
            if keyword in _LOG_SCRIPTS and len(line.split(None, 1)) == 1:
                in_script = True
                script_name = line.split(None, 1)[0]
                script_lines = []
                continue
            key, value = _log_directive(line)
            directives = current["directives"]
            assert isinstance(directives, dict)
            directives[key] = value
            continue
        if line.endswith("{"):
            head = line[:-1].strip()
            paths = pending_paths + (_log_split(head) if head else [])
            pending_paths = []
            if not paths:
                raise ConversionFailed("logrotate block is missing log file paths")
            current = {"paths": paths, "directives": {}, "scripts": {}}
            blocks.append(current)
            continue
        if "{" in line and line.endswith("}"):
            head, rest = line.split("{", 1)
            paths = pending_paths + _log_split(head.strip())
            pending_paths = []
            if not paths:
                raise ConversionFailed("logrotate block is missing log file paths")
            current = {"paths": paths, "directives": {}, "scripts": {}}
            blocks.append(current)
            body = rest.rsplit("}", 1)[0].strip()
            if body:
                for piece in body.split(";"):
                    piece = piece.strip()
                    if piece:
                        key, value = _log_directive(piece)
                        current["directives"][key] = value  # type: ignore[index]
            current = None
            continue
        if line.startswith(("/", '"', "'")):
            pending_paths.extend(_log_split(line))
            continue
        key, value = _log_directive(line)
        global_directives[key] = value
    if in_script:
        raise ConversionFailed("logrotate script directive is missing endscript")
    if current is not None:
        raise ConversionFailed("logrotate block is missing closing '}'")
    if pending_paths:
        raise ConversionFailed("logrotate path list is missing '{'")
    if not blocks and not global_directives:
        raise ConversionFailed("no logrotate directives or blocks found")
    return document


def _logrotate_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        global_value: object = {}
        blocks_value: object = value
    elif isinstance(value, dict):
        if "blocks" in value or "global" in value:
            global_value = value.get("global", {})
            blocks_value = value.get("blocks", [])
        else:
            global_value = value
            blocks_value = []
    else:
        raise ConversionFailed("logrotate JSON must be an object or a list of blocks")
    if not isinstance(global_value, dict):
        raise ConversionFailed("logrotate 'global' must be an object")
    if not isinstance(blocks_value, list):
        raise ConversionFailed("logrotate 'blocks' must be a list")
    blocks: list[dict[str, object]] = []
    for raw in blocks_value:
        if not isinstance(raw, dict):
            raise ConversionFailed("logrotate block must be an object")
        paths = raw.get("paths")
        if isinstance(paths, str):
            paths = _log_split(paths)
        if not isinstance(paths, list) or not paths:
            raise ConversionFailed("logrotate block requires a non-empty 'paths' list")
        directives = raw.get("directives", {})
        if not isinstance(directives, dict):
            raise ConversionFailed("logrotate block 'directives' must be an object")
        scripts = raw.get("scripts", {})
        if not isinstance(scripts, dict):
            raise ConversionFailed("logrotate block 'scripts' must be an object")
        blocks.append(
            {
                "paths": [str(path) for path in paths],
                "directives": {str(key): item for key, item in directives.items()},
                "scripts": {str(key): str(item) for key, item in scripts.items()},
            }
        )
    return {
        "format": "logrotate",
        "global": {str(key): item for key, item in global_value.items()},
        "blocks": blocks,
    }


def _logrotate_directive_line(key: str, value: object) -> str:
    if value is True or value is None:
        return key
    if value is False:
        return f"no{key}" if not key.startswith("no") else key[2:]
    if isinstance(value, list):
        return f"{key} {' '.join(str(item) for item in value)}"
    if isinstance(value, dict):
        return f"{key} {json.dumps(value, ensure_ascii=False)}"
    return f"{key} {value}"


def _logrotate_path(path: str) -> str:
    if any(char.isspace() for char in path) and not path.startswith(('"', "'")):
        return json.dumps(path)
    return path


def _write_logrotate(document: dict[str, object]) -> str:
    global_directives = document.get("global", {})
    blocks = document.get("blocks", [])
    if not isinstance(global_directives, dict) or not isinstance(blocks, list):
        raise ConversionFailed("invalid logrotate document")
    if not global_directives and not blocks:
        raise ConversionFailed("no logrotate directives to write")
    lines: list[str] = []
    for key, value in global_directives.items():
        lines.append(_logrotate_directive_line(str(key), value))
    if global_directives and blocks:
        lines.append("")
    for block in blocks:
        if not isinstance(block, dict):
            raise ConversionFailed("logrotate block must be an object")
        paths = block.get("paths", [])
        if not isinstance(paths, list) or not paths:
            raise ConversionFailed("logrotate block requires paths")
        lines.append(" ".join(_logrotate_path(str(path)) for path in paths) + " {")
        directives = block.get("directives", {})
        if isinstance(directives, dict):
            for key, value in directives.items():
                lines.append("    " + _logrotate_directive_line(str(key), value))
        scripts = block.get("scripts", {})
        if isinstance(scripts, dict):
            for name, body in scripts.items():
                lines.append(f"    {name}")
                for script_line in str(body).splitlines():
                    lines.append("        " + script_line)
                lines.append("    endscript")
        lines.append("}")
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def _logrotate_rows(document: dict[str, object]) -> list[dict[str, object]]:
    blocks = document.get("blocks", [])
    if not isinstance(blocks, list) or not blocks:
        raise ConversionFailed("logrotate config has no path blocks to export as CSV/TSV")
    rows: list[dict[str, object]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        rows.append(
            {
                "paths": json.dumps(block.get("paths", []), ensure_ascii=False),
                "directives": json.dumps(block.get("directives", {}), ensure_ascii=False),
                "scripts": json.dumps(block.get("scripts", {}), ensure_ascii=False),
            }
        )
    return rows


def _logrotate_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    blocks: list[dict[str, object]] = []
    for row in rows:
        paths_text = (row.get("paths") or "").strip()
        directives_text = (row.get("directives") or "").strip() or "{}"
        scripts_text = (row.get("scripts") or "").strip() or "{}"
        try:
            paths = json.loads(paths_text)
            directives = json.loads(directives_text)
            scripts = json.loads(scripts_text)
        except json.JSONDecodeError as exc:
            raise ConversionFailed("logrotate CSV columns must contain JSON") from exc
        if not isinstance(paths, list) or not paths:
            raise ConversionFailed("logrotate CSV row requires a non-empty paths list")
        if not isinstance(directives, dict) or not isinstance(scripts, dict):
            raise ConversionFailed("logrotate CSV directives/scripts must be JSON objects")
        blocks.append(
            {
                "paths": [str(path) for path in paths],
                "directives": {str(key): item for key, item in directives.items()},
                "scripts": {str(key): str(item) for key, item in scripts.items()},
            }
        )
    if not blocks:
        raise ConversionFailed("logrotate CSV/TSV has no block rows")
    return {"format": "logrotate", "global": {}, "blocks": blocks}


class LogrotateConverter(Converter):
    name = "logrotate-convert"
    sources = frozenset({"logrotate", "json", "csv", "tsv"})
    targets = frozenset({"logrotate", "json", "csv", "tsv"})
    cost = 3
    note = "Convert logrotate configuration files (global directives, path blocks and scripts) to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("logrotate", "json", "csv", "tsv")
        for target in ("logrotate", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "logrotate":
            document = _parse_logrotate(_read_text(source))
        elif src == "json":
            try:
                document = _logrotate_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = _logrotate_from_rows(rows)
        if dst == "logrotate":
            _write_text(target, _write_logrotate(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_logrotate_rows(document), "\t" if dst == "tsv" else ","))


# -- HAProxy -------------------------------------------------------------

_SECTION_STARTS = frozenset({"global", "defaults", "frontend", "backend", "listen", "peers", "resolvers", "mailers"})


def _parse_haproxy(text: str) -> dict[str, object]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        if tokens[0] in _SECTION_STARTS and (len(tokens) == 1 or current is None or True):
            current = {"name": tokens[0], "value": " ".join(tokens[1:]), "directives": []}
            sections.append(current)
            continue
        if current is None:
            current = {"name": "global", "value": "", "directives": []}
            sections.append(current)
        directives = current["directives"]
        assert isinstance(directives, list)
        directives.append({"key": tokens[0], "value": " ".join(tokens[1:])})
    if not sections:
        raise ConversionFailed("no HAProxy configuration sections found")
    return {"format": "haproxy", "sections": sections}


def _haproxy_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "haproxy", "sections": value}
    if not isinstance(value, dict):
        raise ConversionFailed("HAProxy document must be an object")
    sections = value.get("sections")
    if not isinstance(sections, list):
        raise ConversionFailed("HAProxy document has no sections array")
    normalized: list[dict[str, object]] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        directives = section.get("directives")
        if not isinstance(directives, list):
            continue
        normalized.append(
            {
                "name": str(section.get("name", "defaults")),
                "value": str(section.get("value", "")),
                "directives": [
                    {"key": str(item.get("key", "")), "value": str(item.get("value", ""))}
                    for item in directives
                    if isinstance(item, dict) and item.get("key")
                ],
            }
        )
    return {"format": "haproxy", "sections": normalized}


def _haproxy_rows(document: dict[str, object]) -> list[dict[str, object]]:
    sections = document.get("sections")
    assert isinstance(sections, list)
    rows: list[dict[str, object]] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        for directive in section.get("directives", []):
            if not isinstance(directive, dict):
                continue
            rows.append(
                {
                    "section": section.get("name", ""),
                    "section_value": section.get("value", ""),
                    "key": directive.get("key", ""),
                    "value": directive.get("value", ""),
                }
            )
    return rows


def _haproxy_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for row in rows:
        name = row.get("section", "defaults")
        if current is None or current.get("name") != name:
            current = {"name": name, "value": row.get("section_value", ""), "directives": []}
            sections.append(current)
        directives = current["directives"]
        assert isinstance(directives, list)
        directives.append({"key": row.get("key", ""), "value": row.get("value", "")})
    return _haproxy_document({"format": "haproxy", "sections": sections})


def _write_haproxy(document: dict[str, object]) -> str:
    normalized = _haproxy_document(document)
    sections = normalized["sections"]
    assert isinstance(sections, list)
    lines: list[str] = []
    for section in sections:
        assert isinstance(section, dict)
        heading = section["name"] + ((" " + section["value"]) if section["value"] else "")
        lines.append(heading)
        for directive in section.get("directives", []):
            assert isinstance(directive, dict)
            value = directive["value"]
            lines.append(f"    {directive['key']}" + (f" {value}" if value else ""))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


class HaproxyConverter(Converter):
    name = "haproxy-convert"
    sources = frozenset({"haproxy", "json", "csv", "tsv"})
    targets = frozenset({"haproxy", "json", "csv", "tsv"})
    cost = 3
    note = "Convert HAProxy configuration sections to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("haproxy", "json", "csv", "tsv")
        for target in ("haproxy", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "haproxy":
            document = _parse_haproxy(_read_text(source))
        elif src == "json":
            try:
                document = _haproxy_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _haproxy_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "haproxy":
            _write_text(target, _write_haproxy(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_haproxy_rows(document), "\t" if dst == "tsv" else ","))


# -- dnsmasq -------------------------------------------------------------

def _parse_dnsmasq(text: str) -> dict[str, object]:
    settings: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        settings.append({"key": key.strip(), "value": value.strip()})
    if not settings:
        raise ConversionFailed("no dnsmasq settings found")
    return {"format": "dnsmasq", "settings": settings}


def _dnsmasq_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "dnsmasq", "settings": value}
    if not isinstance(value, dict):
        raise ConversionFailed("dnsmasq document must be an object")
    settings = value.get("settings")
    if not isinstance(settings, list):
        raise ConversionFailed("dnsmasq document has no settings array")
    return {
        "format": "dnsmasq",
        "settings": [
            {"key": str(item.get("key", "")), "value": str(item.get("value", ""))}
            for item in settings
            if isinstance(item, dict) and item.get("key")
        ],
    }


def _dnsmasq_rows(document: dict[str, object]) -> list[dict[str, object]]:
    settings = document.get("settings")
    assert isinstance(settings, list)
    return [dict(item) for item in settings if isinstance(item, dict)]


def _dnsmasq_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    return _dnsmasq_document({"format": "dnsmasq", "settings": rows})


def _write_dnsmasq(document: dict[str, object]) -> str:
    settings = document.get("settings")
    assert isinstance(settings, list)
    return "\n".join(
        f"{item['key']}={item['value']}" for item in settings if isinstance(item, dict)
    ) + "\n"


class DnsmasqConverter(Converter):
    name = "dnsmasq-convert"
    sources = frozenset({"dnsmasq", "json", "csv", "tsv"})
    targets = frozenset({"dnsmasq", "json", "csv", "tsv"})
    cost = 3
    note = "Convert dnsmasq configuration keys to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("dnsmasq", "json", "csv", "tsv")
        for target in ("dnsmasq", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dnsmasq":
            document = _parse_dnsmasq(_read_text(source))
        elif src == "json":
            try:
                document = _dnsmasq_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _dnsmasq_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "dnsmasq":
            _write_text(target, _write_dnsmasq(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_dnsmasq_rows(document), "\t" if dst == "tsv" else ","))


# -- sudoers and squid ----------------------------------------------------

def _parse_sudoers(text: str) -> dict[str, object]:
    entries: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("Defaults"):
            entries.append({"kind": "defaults", "user": "", "host": "", "runas": "", "tag": "", "command": line})
            continue
        if line.startswith("Cmnd_Alias") or line.startswith("User_Alias") or line.startswith("Runas_Alias") or line.startswith("Host_Alias"):
            entries.append({"kind": "alias", "user": "", "host": "", "runas": "", "tag": "", "command": line})
            continue
        # user host=(runas) [TAG:] command
        match = re.match(r"^(\S+)\s+(\S+)\s*=\s*(\([^)]*\))?\s*(.*)$", line)
        if match:
            entries.append({
                "kind": "rule",
                "user": match.group(1),
                "host": match.group(2),
                "runas": match.group(3) or "",
                "tag": "",
                "command": match.group(4),
            })
        else:
            entries.append({"kind": "raw", "user": "", "host": "", "runas": "", "tag": "", "command": line})
    if not entries:
        raise ConversionFailed("no sudoers rules found")
    return {"format": "sudoers", "entries": entries}


def _parse_squid(text: str) -> dict[str, object]:
    entries: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        entries.append({"directive": parts[0], "value": parts[1] if len(parts) > 1 else ""})
    if not entries:
        raise ConversionFailed("no squid directives found")
    return {"format": "squid", "entries": entries}


def _write_sudoers(document: dict[str, object]) -> str:
    entries = document.get("entries", [])
    assert isinstance(entries, list)
    lines: list[str] = []
    for entry in entries:
        assert isinstance(entry, dict)
        if entry.get("kind") in {"defaults", "alias", "raw"} or not entry.get("user"):
            lines.append(str(entry.get("command", "")))
        else:
            lines.append(
                f"{entry.get('user','')} {entry.get('host','')} = {entry.get('runas','')} {entry.get('command','')}".rstrip()
            )
    return "\n".join(lines) + "\n"


def _write_squid(document: dict[str, object]) -> str:
    entries = document.get("entries", [])
    assert isinstance(entries, list)
    lines = []
    for entry in entries:
        assert isinstance(entry, dict)
        value = entry.get("value", "")
        lines.append(f"{entry.get('directive','')} {value}".rstrip())
    return "\n".join(lines) + "\n"


class SudoersConverter(Converter):
    name = "sudoers-convert"
    sources = frozenset({"sudoers", "json", "csv", "tsv"})
    targets = frozenset({"sudoers", "json", "csv", "tsv"})
    cost = 3
    note = "Convert sudoers rules to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("sudoers", "json", "csv", "tsv")
        for target in ("sudoers", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sudoers":
            document = _parse_sudoers(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = {"format": "sudoers", "entries": rows}
        if dst == "sudoers":
            _write_text(target, _write_sudoers(document))
        elif dst in {"csv", "tsv"}:
            entries = document.get("entries", [])
            assert isinstance(entries, list)
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


class SquidConverter(Converter):
    name = "squid-convert"
    sources = frozenset({"squid", "json", "csv", "tsv"})
    targets = frozenset({"squid", "json", "csv", "tsv"})
    cost = 3
    note = "Convert squid proxy directives to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("squid", "json", "csv", "tsv")
        for target in ("squid", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "squid":
            document = _parse_squid(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = {
                "format": "squid",
                "entries": [{"directive": row.get("directive", ""), "value": row.get("value", "")} for row in rows],
            }
        if dst == "squid":
            _write_text(target, _write_squid(document))
        elif dst in {"csv", "tsv"}:
            entries = document.get("entries", [])
            assert isinstance(entries, list)
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


# -- gitignore, npmrc, CMake and Kubernetes -------------------------------

def _parse_gitignore(text: str) -> dict[str, object]:
    rules: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            rules.append({"kind": "comment", "pattern": line.strip(), "action": "ignore"})
            continue
        negate = line.startswith("!")
        pattern = line[1:] if negate else line
        directory = pattern.endswith("/")
        rules.append({
            "kind": "directory" if directory else "pattern",
            "pattern": pattern.rstrip("/"),
            "action": "include" if negate else "ignore",
        })
    if not rules:
        raise ConversionFailed("no gitignore rules found")
    return {"format": "gitignore", "rules": rules}


def _write_gitignore(document: dict[str, object]) -> str:
    rules = document.get("rules", [])
    assert isinstance(rules, list)
    lines: list[str] = []
    for rule in rules:
        assert isinstance(rule, dict)
        pattern = str(rule.get("pattern", ""))
        if rule.get("kind") == "comment":
            lines.append(pattern if pattern.startswith("#") else "# " + pattern)
        elif rule.get("action") == "include":
            lines.append("!" + pattern)
        elif rule.get("kind") == "directory":
            lines.append(pattern + "/")
        else:
            lines.append(pattern)
    return "\n".join(lines) + "\n"


def _parse_npmrc(text: str) -> dict[str, object]:
    settings: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        settings.append({"key": key.strip(), "value": value.strip()})
    if not settings:
        raise ConversionFailed("no npmrc settings found")
    return {"format": "npmrc", "settings": settings}


def _write_npmrc(document: dict[str, object]) -> str:
    settings = document.get("settings", [])
    assert isinstance(settings, list)
    return "\n".join(
        f"{item['key']}={item['value']}" for item in settings if isinstance(item, dict)
    ) + "\n"


def _parse_cmake(text: str) -> dict[str, object]:
    commands: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z_][\w]*)\s*\((.*)\)\s*$", line)
        if not match:
            continue
        args = [arg.strip().strip('"') for arg in match.group(2).split() if arg.strip()]
        commands.append({"command": match.group(1), "args": args})
    if not commands:
        raise ConversionFailed("no CMake commands found")
    return {"format": "cmake", "commands": commands}


def _write_cmake(document: dict[str, object]) -> str:
    commands = document.get("commands", [])
    assert isinstance(commands, list)
    lines: list[str] = []
    for item in commands:
        assert isinstance(item, dict)
        args = item.get("args", [])
        assert isinstance(args, list)
        lines.append(f"{item.get('command','')}({' '.join(str(arg) for arg in args)})")
    return "\n".join(lines) + "\n"


def _write_k8s_manifest(value: object) -> str:
    from .text import obj_to_yaml
    return obj_to_yaml(value)


class GitignoreConverter(Converter):
    name = "gitignore-convert"
    sources = frozenset({"gitignore", "json", "csv", "tsv"})
    targets = frozenset({"gitignore", "json", "csv", "tsv"})
    cost = 3
    note = "Convert .gitignore rules to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gitignore", "json", "csv", "tsv")
        for target in ("gitignore", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gitignore":
            document = _parse_gitignore(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = {"format": "gitignore", "rules": rows}
        if dst == "gitignore":
            _write_text(target, _write_gitignore(document))
        elif dst in {"csv", "tsv"}:
            rules = document.get("rules", [])
            assert isinstance(rules, list)
            _write_text(target, _delimited(rules, "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


class NpmrcConverter(Converter):
    name = "npmrc-convert"
    sources = frozenset({"npmrc", "json", "csv", "tsv"})
    targets = frozenset({"npmrc", "json", "csv", "tsv"})
    cost = 3
    note = "Convert .npmrc settings to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("npmrc", "json", "csv", "tsv")
        for target in ("npmrc", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "npmrc":
            document = _parse_npmrc(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = {"format": "npmrc", "settings": rows}
        if dst == "npmrc":
            _write_text(target, _write_npmrc(document))
        elif dst in {"csv", "tsv"}:
            settings = document.get("settings", [])
            assert isinstance(settings, list)
            _write_text(target, _delimited(settings, "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


class CmakeConverter(Converter):
    name = "cmake-convert"
    sources = frozenset({"cmake", "json", "csv", "tsv"})
    targets = frozenset({"cmake", "json", "csv", "tsv"})
    cost = 3
    note = "Convert CMakeLists commands to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("cmake", "json", "csv", "tsv")
        for target in ("cmake", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "cmake":
            document = _parse_cmake(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = {"format": "cmake", "commands": rows}
        if dst == "cmake":
            _write_text(target, _write_cmake(document))
        elif dst in {"csv", "tsv"}:
            commands = document.get("commands", [])
            assert isinstance(commands, list)
            _write_text(target, _delimited(commands, "\t" if dst == "tsv" else ","))
        else:
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


class K8sConverter(Converter):
    name = "k8s-convert"
    sources = frozenset({"k8s", "json", "yaml"})
    targets = frozenset({"k8s", "json", "yaml"})
    cost = 3
    note = "Convert Kubernetes manifests between YAML and JSON"
    pairs = frozenset(
        (source, target)
        for source in ("k8s", "json", "yaml")
        for target in ("k8s", "json", "yaml")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import yaml_to_obj
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src in {"k8s", "yaml"}:
            try:
                value = yaml_to_obj(_read_text(source))
            except Exception as exc:
                raise ConversionFailed(f"invalid YAML: {exc}") from exc
        else:
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        if not isinstance(value, dict):
            raise ConversionFailed("Kubernetes manifest must be a YAML/JSON mapping")
        if dst == "json":
            _write_text(target, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _write_k8s_manifest(value))


# -- EditorConfig ---------------------------------------------------------

def _parse_editorconfig(text: str) -> dict[str, object]:
    header: dict[str, str] = {}
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        section = re.match(r"^\[([^\]]+)\]\s*$", line)
        if section:
            current = {"pattern": section.group(1), "properties": {}}
            sections.append(current)
            continue
        if "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if current is None:
            header[key] = value
        else:
            assert isinstance(current["properties"], dict)
            current["properties"][key] = value
    return {
        "format": "editorconfig",
        "root": header.get("root", "").lower() == "true",
        "header": header,
        "sections": sections,
    }


def _write_editorconfig(document: dict[str, object]) -> str:
    lines = ["root = true"] if document.get("root") else []
    header = document.get("header", {})
    if isinstance(header, dict):
        for key, value in header.items():
            if key != "root":
                lines.append(f"{key} = {_stringify(value)}")
    sections = document.get("sections", [])
    assert isinstance(sections, list)
    for section in sections:
        if not isinstance(section, dict):
            continue
        lines.append(f"[{_stringify(section.get('pattern', '*'))}]")
        properties = section.get("properties", {})
        if isinstance(properties, dict):
            for key, value in properties.items():
                lines.append(f"{key} = {_stringify(value)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# -- gitattributes --------------------------------------------------------

def _parse_gitattributes(text: str) -> dict[str, object]:
    rules: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        rules.append({"pattern": parts[0], "attributes": parts[1:]})
    return {"format": "gitattributes", "rules": rules}


def _write_gitattributes(document: dict[str, object]) -> str:
    rules = document.get("rules", [])
    assert isinstance(rules, list)
    lines = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        pattern = _stringify(rule.get("pattern", ""))
        if not pattern:
            continue
        attrs = rule.get("attributes", [])
        attrs = attrs if isinstance(attrs, list) else [attrs]
        lines.append(" ".join([pattern] + [_stringify(item) for item in attrs]))
    return "\n".join(lines) + ("\n" if lines else "")


# -- gitmodules -----------------------------------------------------------

def _parse_gitmodules(text: str) -> dict[str, object]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        section = re.match(r'^\[submodule\s+"([^"]+)"\]\s*$', line)
        if section:
            current = {"name": section.group(1)}
            sections.append(current)
            continue
        if "=" in line and current is not None:
            key, value = (part.strip() for part in line.split("=", 1))
            current[key] = value
    return {"format": "gitmodules", "submodules": sections}


def _write_gitmodules(document: dict[str, object]) -> str:
    sections = document.get("submodules", [])
    assert isinstance(sections, list)
    lines: list[str] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        name = _stringify(section.get("name", ""))
        if not name:
            continue
        lines.append(f'[submodule "{name}"]')
        for key, value in section.items():
            if key != "name":
                lines.append(f"\t{key} = {_stringify(value)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# -- Debian network interfaces --------------------------------------------

def _parse_interfaces(text: str) -> dict[str, object]:
    stanzas: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        iface = re.match(r"^iface\s+(\S+)\s+(\S+)(?:\s+(\S+))?", line)
        if iface:
            current = {
                "type": "iface",
                "device": iface.group(1),
                "family": iface.group(2),
                "method": iface.group(3) or "",
                "options": {},
            }
            stanzas.append(current)
            continue
        auto = re.match(r"^(auto|allow-[A-Za-z0-9_-]+)\s+(.+)$", line)
        if auto:
            current = {"type": auto.group(1), "devices": auto.group(2).split(), "options": {}}
            stanzas.append(current)
            continue
        if current is not None:
            parts = line.split(None, 1)
            options = current.setdefault("options", {})
            assert isinstance(options, dict)
            options[parts[0]] = parts[1].strip() if len(parts) > 1 else ""
    return {"format": "interfaces", "stanzas": stanzas}


def _write_interfaces(document: dict[str, object]) -> str:
    stanzas = document.get("stanzas", [])
    assert isinstance(stanzas, list)
    lines: list[str] = []
    for stanza in stanzas:
        if not isinstance(stanza, dict):
            continue
        kind = _stringify(stanza.get("type", ""))
        if kind == "iface":
            parts = ["iface", _stringify(stanza.get("device", "")), _stringify(stanza.get("family", "inet"))]
            if stanza.get("method"):
                parts.append(_stringify(stanza["method"]))
            lines.append(" ".join(parts))
        elif kind:
            devices = stanza.get("devices", [])
            devices = devices if isinstance(devices, list) else [devices]
            lines.append(" ".join([kind] + [_stringify(item) for item in devices]))
        else:
            continue
        options = stanza.get("options", {})
        if isinstance(options, dict):
            for key, value in options.items():
                lines.append(f"    {key} {_stringify(value)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _config_pairs(fmt: str, targets: tuple[str, ...]) -> frozenset[tuple[str, str]]:
    return frozenset({(fmt, target) for target in targets} | {("json", fmt)})


class EditorconfigConverter(Converter):
    name = "editorconfig-convert"
    sources = frozenset({"editorconfig", "json"})
    targets = frozenset({"editorconfig", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert .editorconfig sections to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("editorconfig", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_editorconfig(_read_text(source)) if src == "editorconfig" else _report.read_json(source, "EditorConfig JSON")
        if dst == "editorconfig":
            _write_text(target, _write_editorconfig(document))
        else:
            _report.write_report(target, document, dst, keys=("sections",), title="EditorConfig")


class GitattributesConverter(Converter):
    name = "gitattributes-convert"
    sources = frozenset({"gitattributes", "json"})
    targets = frozenset({"gitattributes", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert .gitattributes rules to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("gitattributes", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_gitattributes(_read_text(source)) if src == "gitattributes" else _report.read_json(source, "gitattributes JSON")
        if dst == "gitattributes":
            _write_text(target, _write_gitattributes(document))
        else:
            _report.write_report(target, document, dst, keys=("rules",), title="gitattributes")


class GitmodulesConverter(Converter):
    name = "gitmodules-convert"
    sources = frozenset({"gitmodules", "json"})
    targets = frozenset({"gitmodules", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert .gitmodules submodules to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("gitmodules", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_gitmodules(_read_text(source)) if src == "gitmodules" else _report.read_json(source, "gitmodules JSON")
        if dst == "gitmodules":
            _write_text(target, _write_gitmodules(document))
        else:
            _report.write_report(target, document, dst, keys=("submodules",), title="gitmodules")


class InterfacesConverter(Converter):
    name = "interfaces-convert"
    sources = frozenset({"interfaces", "json"})
    targets = frozenset({"interfaces", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Debian /etc/network/interfaces stanzas to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("interfaces", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_interfaces(_read_text(source)) if src == "interfaces" else _report.read_json(source, "interfaces JSON")
        if dst == "interfaces":
            _write_text(target, _write_interfaces(document))
        else:
            _report.write_report(target, document, dst, keys=("stanzas",), title="Debian network interfaces")


# -- Git mailmap ----------------------------------------------------------

_ANGLE_EMAIL = re.compile(r"<([^<>]+)>")


def _parse_mailmap(text: str) -> dict[str, object]:
    mappings: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        emails = _ANGLE_EMAIL.findall(line)
        if not emails:
            raise ConversionFailed(f"invalid mailmap line: {line}")
        first = line.find("<")
        proper_name = line[:first].strip()
        between = line[first + len(emails[0]) + 2 :] if len(emails) > 1 else ""
        commit_name = _ANGLE_EMAIL.sub("", between).strip() if len(emails) > 1 else ""
        mappings.append(
            {
                "proper_name": proper_name,
                "proper_email": emails[0],
                "commit_name": commit_name,
                "commit_email": emails[1] if len(emails) > 1 else "",
            }
        )
    return {"format": "mailmap", "mappings": mappings, "rows": mappings}


def _write_mailmap(document: dict[str, object]) -> str:
    mappings = document.get("mappings", document.get("rows", []))
    assert isinstance(mappings, list)
    lines: list[str] = []
    for item in mappings:
        if not isinstance(item, dict):
            continue
        proper_name = _stringify(item.get("proper_name", ""))
        proper_email = _stringify(item.get("proper_email", ""))
        commit_email = _stringify(item.get("commit_email", ""))
        commit_name = _stringify(item.get("commit_name", ""))
        if not proper_email:
            continue
        proper = f"{proper_name} <{proper_email}>".strip()
        if commit_email:
            commit = f"{commit_name} <{commit_email}>".strip()
            lines.append(f"{proper} {commit}")
        else:
            lines.append(proper)
    return "\n".join(lines) + ("\n" if lines else "")


class MailmapConverter(Converter):
    name = "mailmap-convert"
    sources = frozenset({"mailmap", "json"})
    targets = frozenset({"mailmap", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Git mailmap mappings to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("mailmap", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_mailmap(_read_text(source)) if src == "mailmap" else _report.read_json(source, "mailmap JSON")
        if dst == "mailmap":
            _write_text(target, _write_mailmap(document))
        else:
            _report.write_report(target, document, dst, keys=("mappings", "rows"), title="Git mailmap")


# -- GitHub CODEOWNERS ----------------------------------------------------

def _parse_codeowners(text: str) -> dict[str, object]:
    rules: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        rules.append({"pattern": parts[0], "owners": parts[1:]})
    return {"format": "codeowners", "rules": rules, "rows": rules}


def _write_codeowners(document: dict[str, object]) -> str:
    rules = document.get("rules", document.get("rows", []))
    assert isinstance(rules, list)
    lines: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        pattern = _stringify(rule.get("pattern", ""))
        if not pattern:
            continue
        owners = rule.get("owners", [])
        owners = owners if isinstance(owners, list) else [owners]
        lines.append(" ".join([pattern] + [_stringify(owner) for owner in owners]))
    return "\n".join(lines) + ("\n" if lines else "")


class CodeownersConverter(Converter):
    name = "codeowners-convert"
    sources = frozenset({"codeowners", "json"})
    targets = frozenset({"codeowners", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert GitHub CODEOWNERS rules to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("codeowners", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_codeowners(_read_text(source)) if src == "codeowners" else _report.read_json(source, "CODEOWNERS JSON")
        if dst == "codeowners":
            _write_text(target, _write_codeowners(document))
        else:
            _report.write_report(target, document, dst, keys=("rules", "rows"), title="CODEOWNERS")


# -- Docker ignore --------------------------------------------------------

def _parse_dockerignore(text: str) -> dict[str, object]:
    rules: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pattern = line[1:].strip() if negate else line
        directory = pattern.endswith("/")
        rules.append({"pattern": pattern, "negate": negate, "directory": directory})
    return {"format": "dockerignore", "rules": rules, "rows": rules}


def _write_dockerignore(document: dict[str, object]) -> str:
    rules = document.get("rules", document.get("rows", []))
    assert isinstance(rules, list)
    lines: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        pattern = _stringify(rule.get("pattern", ""))
        if not pattern:
            continue
        if rule.get("directory") and not pattern.endswith("/"):
            pattern += "/"
        lines.append(("!" if rule.get("negate") else "") + pattern)
    return "\n".join(lines) + ("\n" if lines else "")


class DockerignoreConverter(Converter):
    name = "dockerignore-convert"
    sources = frozenset({"dockerignore", "json"})
    targets = frozenset({"dockerignore", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert .dockerignore rules to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("dockerignore", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_dockerignore(_read_text(source)) if src == "dockerignore" else _report.read_json(source, "dockerignore JSON")
        if dst == "dockerignore":
            _write_text(target, _write_dockerignore(document))
        else:
            _report.write_report(target, document, dst, keys=("rules", "rows"), title="dockerignore")


# -- Netplan --------------------------------------------------------------

def _netplan_interfaces(network: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for kind in ("ethernets", "wifis", "bridges", "bonds", "vlans", "tunnels"):
        section = network.get(kind)
        if not isinstance(section, dict):
            continue
        for name, config in section.items():
            config = config if isinstance(config, dict) else {}
            rows.append(
                {
                    "kind": kind,
                    "name": name,
                    "dhcp4": config.get("dhcp4", ""),
                    "dhcp6": config.get("dhcp6", ""),
                    "addresses": config.get("addresses", []),
                    "gateway4": config.get("gateway4", ""),
                    "mtu": config.get("mtu", ""),
                }
            )
    return rows


def _parse_netplan(text: str) -> dict[str, object]:
    from .text import yaml_to_obj

    try:
        value = yaml_to_obj(text)
    except Exception as exc:
        raise ConversionFailed(f"invalid Netplan YAML: {exc}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("network"), dict):
        raise ConversionFailed("Netplan file requires a network mapping")
    network = value["network"]
    rows = _netplan_interfaces(network)
    return {
        "format": "netplan",
        "version": network.get("version", ""),
        "interfaces": rows,
        "rows": rows,
        "document": value,
    }


def _write_netplan(document: dict[str, object]) -> str:
    from .text import obj_to_yaml

    raw = document.get("document")
    if isinstance(raw, dict) and isinstance(raw.get("network"), dict):
        return obj_to_yaml(raw)
    rows = document.get("interfaces", document.get("rows", []))
    assert isinstance(rows, list)
    network: dict[str, object] = {"version": document.get("version", 2)}
    for row in rows:
        if not isinstance(row, dict):
            continue
        kind = _stringify(row.get("kind", "ethernets")) or "ethernets"
        name = _stringify(row.get("name", ""))
        if not name:
            continue
        config: dict[str, object] = {}
        for key in ("dhcp4", "dhcp6", "addresses", "gateway4", "mtu"):
            if row.get(key) not in ("", None, []):
                config[key] = row[key]
        section = network.setdefault(kind, {})
        assert isinstance(section, dict)
        section[name] = config
    return obj_to_yaml({"network": network})


class NetplanConverter(Converter):
    name = "netplan-convert"
    sources = frozenset({"netplan", "json", "yaml"})
    targets = frozenset({"netplan", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Netplan network definitions to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("netplan", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "netplan"), ("yaml", "netplan")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import obj_to_yaml, yaml_to_obj

        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = _read_text(source)
        if src == "json":
            value = _report.read_json(source, "Netplan JSON")
            if isinstance(value, dict) and isinstance(value.get("document"), dict) and isinstance(value["document"].get("network"), dict):
                value = value["document"]
            if not isinstance(value, dict) or not isinstance(value.get("network"), dict):
                raise ConversionFailed("Netplan file requires a network mapping")
            network = value["network"]
            rows = _netplan_interfaces(network)
            document: dict[str, object] = {
                "format": "netplan", "version": network.get("version", ""),
                "interfaces": rows, "rows": rows, "document": value,
            }
        elif src == "yaml":
            try:
                value = yaml_to_obj(text)
            except Exception as exc:
                raise ConversionFailed(f"invalid Netplan YAML: {exc}") from exc
            if not isinstance(value, dict) or not isinstance(value.get("network"), dict):
                raise ConversionFailed("Netplan file requires a network mapping")
            network = value["network"]
            rows = _netplan_interfaces(network)
            document = {
                "format": "netplan", "version": network.get("version", ""),
                "interfaces": rows, "rows": rows, "document": value,
            }
        else:
            document = _parse_netplan(text)
        if dst == "netplan":
            _write_text(target, _write_netplan(document))
        elif dst == "yaml":
            raw = document.get("document", {})
            _write_text(target, obj_to_yaml(raw))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Netplan")


# -- Caddyfile ------------------------------------------------------------

def _parse_caddy(text: str) -> dict[str, object]:
    sites: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    stack: list[list[dict[str, object]]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line == "}":
            if stack:
                stack.pop()
            if not stack and current is not None:
                sites.append(current)
                current = None
            continue
        if line.endswith("{"):
            head = line[:-1].strip()
            if current is None:
                current = {"address": head or "global", "directives": []}
                directives = current["directives"]
                assert isinstance(directives, list)
                stack = [directives]
            else:
                parts = head.split()
                block: list[dict[str, object]] = []
                directive = {
                    "directive": parts[0] if parts else "block",
                    "args": parts[1:] if parts else [],
                    "block": block,
                }
                assert stack
                stack[-1].append(directive)
                stack.append(block)
            continue
        if current is None:
            current = {"address": "global", "directives": []}
            directives = current["directives"]
            assert isinstance(directives, list)
            stack = [directives]
        parts = line.split()
        assert stack
        stack[-1].append({"directive": parts[0], "args": parts[1:], "block": []})
    if current is not None:
        sites.append(current)
    if not sites:
        raise ConversionFailed("empty Caddyfile")
    rows: list[dict[str, object]] = []

    def flatten(address: str, directives: list[dict[str, object]], depth: int = 0) -> None:
        for item in directives:
            if not isinstance(item, dict):
                continue
            args = item.get("args", [])
            rows.append(
                {
                    "site": address,
                    "depth": depth,
                    "directive": item.get("directive", ""),
                    "args": " ".join(str(arg) for arg in args) if isinstance(args, list) else str(args),
                }
            )
            block = item.get("block", [])
            if isinstance(block, list):
                flatten(address, block, depth + 1)

    for site in sites:
        directives = site.get("directives", [])
        assert isinstance(directives, list)
        flatten(_stringify(site.get("address", "")), directives)
    return {"format": "caddy", "sites": sites, "rows": rows}


def _write_caddy(document: dict[str, object]) -> str:
    sites = document.get("sites", [])
    assert isinstance(sites, list)

    def emit(directives: list[dict[str, object]], indent: str) -> list[str]:
        lines: list[str] = []
        for item in directives:
            if not isinstance(item, dict):
                continue
            args = item.get("args", [])
            args_text = " ".join(str(arg) for arg in args) if isinstance(args, list) else str(args)
            head = " ".join(part for part in (_stringify(item.get("directive", "")), args_text) if part)
            block = item.get("block", [])
            if isinstance(block, list) and block:
                lines.append(f"{indent}{head} {{")
                lines.extend(emit(block, indent + "  "))
                lines.append(f"{indent}}}")
            else:
                lines.append(f"{indent}{head}")
        return lines

    lines: list[str] = []
    for site in sites:
        if not isinstance(site, dict):
            continue
        address = _stringify(site.get("address", "global")) or "global"
        directives = site.get("directives", [])
        assert isinstance(directives, list)
        lines.append(f"{address} {{")
        lines.extend(emit(directives, "  "))
        lines.append("}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


class CaddyConverter(Converter):
    name = "caddy-convert"
    sources = frozenset({"caddy", "json"})
    targets = frozenset({"caddy", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Caddyfile site blocks to/from JSON, CSV, TSV, Markdown and text"
    pairs = _config_pairs("caddy", ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_caddy(_read_text(source)) if src == "caddy" else _report.read_json(source, "Caddyfile JSON")
        if dst == "caddy":
            _write_text(target, _write_caddy(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Caddyfile")


for _converter in (
    HclConverter(),
    NginxConverter(),
    ApacheconfConverter(),
    GitconfigConverter(),
    MakefileConverter(),
    DebcontrolConverter(),
    NetrcConverter(),
    ResolvConverter(),
    SysctlConverter(),
    LogrotateConverter(),
    HaproxyConverter(),
    DnsmasqConverter(),
    SudoersConverter(),
    SquidConverter(),
    GitignoreConverter(),
    NpmrcConverter(),
    CmakeConverter(),
    K8sConverter(),
    EditorconfigConverter(),
    GitattributesConverter(),
    GitmodulesConverter(),
    InterfacesConverter(),
    MailmapConverter(),
    CodeownersConverter(),
    DockerignoreConverter(),
    NetplanConverter(),
    CaddyConverter(),
):
    register(_converter)


# ---------------------------------------------------------------------------
# Round 17: htpasswd, apt sources.list, pip requirements.txt
# ---------------------------------------------------------------------------

_DEV17_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _parse_htpasswd(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        user, _, hash_value = line.partition(":")
        algorithm = "unknown"
        if hash_value.startswith("$apr1$"):
            algorithm = "apr1"
        elif hash_value.startswith("{SHA}"):
            algorithm = "sha1"
        elif hash_value.startswith(("$2a$", "$2b$", "$2y$")):
            algorithm = "bcrypt"
        elif hash_value.startswith(("$1$", "$5$", "$6$")):
            algorithm = {"$1$": "md5crypt", "$5$": "sha256crypt", "$6$": "sha512crypt"}.get(hash_value[:3], "crypt")
        rows.append({"user": user, "algorithm": algorithm, "hash": hash_value})
    if not rows:
        raise ConversionFailed("no htpasswd entries found")
    return rows


class HtpasswdConverter(Converter):
    name = "htpasswd-convert"
    sources = frozenset({"htpasswd"})
    targets = _DEV17_REPORTS
    cost = 3
    note = "Inspect Apache htpasswd entries and hash algorithms as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("htpasswd", target) for target in _DEV17_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_htpasswd(_read_text(source))
        _report.write_report(target, rows, ctx.target_ext(target), title="htpasswd Entries")


def _parse_sourceslist(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            # Keep one-line comments as inline notes for deb822-style blocks.
            continue
        tokens = line.split()
        if not tokens or tokens[0] not in {"deb", "deb-src"}:
            continue
        options: dict[str, str] = {}
        index = 1
        if index < len(tokens) and tokens[index].startswith("[") :
            body = tokens[index].strip("[]")
            for pair in body.split():
                key, _, value = pair.partition("=")
                options[key] = value
            index += 1
        if index >= len(tokens):
            continue
        rows.append({
            "type": tokens[0],
            "options": options,
            "uri": tokens[index],
            "suite": tokens[index + 1] if len(tokens) > index + 1 else "",
            "components": " ".join(tokens[index + 2:]),
        })
    if not rows:
        raise ConversionFailed("no apt source entries found")
    return rows


def _write_sourceslist(value: object) -> str:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("cannot render apt sources from this structure")
    lines: list[str] = []
    for row in value:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("type") or "deb").strip()
        uri = str(row.get("uri") or "").strip()
        if not uri:
            continue
        options = row.get("options")
        tokens = [kind]
        if isinstance(options, dict) and options:
            tokens.append("[" + " ".join(f"{key}={val}" for key, val in options.items()) + "]")
        tokens.append(uri)
        suite = str(row.get("suite") or "").strip()
        if suite:
            tokens.append(suite)
        components = str(row.get("components") or "").strip()
        if components:
            tokens.append(components)
        lines.append(" ".join(tokens))
    if not lines:
        raise ConversionFailed("no usable entries to write as sources.list")
    return "\n".join(lines) + "\n"


_SOURCES_SOURCES = frozenset({"sourceslist", "json", "csv", "tsv"})


class SourceslistConverter(Converter):
    name = "sourceslist-convert"
    sources = _SOURCES_SOURCES
    targets = _DEV17_REPORTS | {"sourceslist"}
    cost = 3
    note = "Convert Debian apt sources.list entries to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _SOURCES_SOURCES
        for target in (_DEV17_REPORTS | {"sourceslist"})
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "sourceslist":
            document = _parse_sourceslist(_read_text(source))
        elif src == "json":
            document = _report.read_json(source, "JSON")
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "sourceslist":
            _write_text(target, _write_sourceslist(document))
        else:
            _report.write_report(target, document, dst, title="APT Sources")


_REQ_SPEC = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?P<extras>\[[^\]]+\])?"
    r"(?P<spec>[=<>!~][^;\s]*)?(?:\s*;\s*(?P<marker>.+))?$"
)


def _parse_requirements(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        match = _REQ_SPEC.match(line)
        if not match:
            continue
        rows.append({
            "name": match.group("name"),
            "extras": match.group("extras") or "",
            "version": match.group("spec") or "",
            "marker": match.group("marker") or "",
        })
    if not rows:
        raise ConversionFailed("no pip requirements found")
    return rows


def _write_requirements(value: object) -> str:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("cannot render pip requirements from this structure")
    lines: list[str] = []
    for row in value:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("package") or "").strip()
        if not name:
            continue
        extras = str(row.get("extras") or "").strip()
        version = str(row.get("version") or row.get("specifier") or "").strip()
        marker = str(row.get("marker") or "").strip()
        line = name + extras + (version if version.startswith(("==", ">=", "<=", "~=", "!=", ">", "<")) else f"=={version}" if version else "")
        if marker:
            line += f" ; {marker}"
        lines.append(line)
    if not lines:
        raise ConversionFailed("no usable entries to write as requirements.txt")
    return "\n".join(lines) + "\n"


_REQ_SOURCES = frozenset({"requirements", "json", "csv", "tsv"})


class RequirementsConverter(Converter):
    name = "requirements-convert"
    sources = _REQ_SOURCES
    targets = _DEV17_REPORTS | {"requirements"}
    cost = 3
    note = "Convert pip requirements.txt entries to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _REQ_SOURCES
        for target in (_DEV17_REPORTS | {"requirements"})
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "requirements":
            document = _parse_requirements(_read_text(source))
        elif src == "json":
            document = _report.read_json(source, "JSON")
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "requirements":
            _write_text(target, _write_requirements(document))
        else:
            _report.write_report(target, document, dst, title="pip Requirements")


register(HtpasswdConverter())
register(SourceslistConverter())
register(RequirementsConverter())


# -- Apache .htaccess -----------------------------------------------------------

_HTACCESS_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_HTACCESS_SECTIONS = {"ifmodule", "ifdefine", "ifversion", "iffile", "files", "filesmatch", "directory", "location", "limit"}


def _parse_htaccess(text: str) -> dict[str, Any]:
    directives: list[dict[str, Any]] = []
    scope: list[str] = []
    lines = text.splitlines()
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            continue
        if stripped.startswith("<") and stripped.endswith(">"):
            inner = stripped[1:-1].strip()
            name, _, args = inner.partition(" ")
            if name.lower().startswith("/"):
                if scope:
                    scope.pop()
            elif name.lower() in _HTACCESS_SECTIONS or name.lower().startswith("if"):
                scope.append(f"{name.lower()}:{args.strip()}")
            continue
        tokens = stripped.split()
        directives.append({
            "line": number,
            "name": tokens[0].lower(),
            "args": tokens[1:],
            "scope": scope[-1] if scope else "",
        })
    counts: dict[str, int] = {}
    for item in directives:
        counts[item["name"]] = counts.get(item["name"], 0) + 1
    return {
        "format": "htaccess",
        "directive_count": len(directives),
        "directives": directives,
        "counts": counts,
    }


class HtaccessConverter(Converter):
    name = "htaccess-convert"
    sources = frozenset({"htaccess"})
    targets = _HTACCESS_REPORTS
    cost = 2
    note = (
        "Convert Apache .htaccess files: directive names, arguments and "
        "<IfModule>/<Files> scopes as JSON, CSV, TSV, Markdown or text"
    )
    pairs = frozenset(("htaccess", target) for target in _HTACCESS_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_htaccess(_report.read_text(source))
        if not document["directives"]:
            raise ConversionFailed("no Apache directives found")
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("directives",), title="Apache .htaccess"
        )


# -- Maven POM -------------------------------------------------------------------

_POM_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _pom_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return (element.text or "").strip()


def _pom_child(element: ET.Element, name: str) -> ET.Element | None:
    return element.find(name) if element is not None else None


def _parse_pom(root: ET.Element) -> dict[str, Any]:
    tag = root.tag
    if "}" in tag:
        namespace = tag.split("}", 1)[0] + "}"
    else:
        namespace = ""

    def find(parent: ET.Element | None, name: str) -> ET.Element | None:
        return parent.find(f"{namespace}{name}") if parent is not None else None

    parent = find(root, "parent")
    dependencies: list[dict[str, str]] = []
    for dependency in (find(root, "dependencies") or ET.Element("x")).findall(
        f"{namespace}dependency"
    ):
        dependencies.append({
            "group_id": _pom_text(find(dependency, "groupId")),
            "artifact_id": _pom_text(find(dependency, "artifactId")),
            "version": _pom_text(find(dependency, "version")),
            "scope": _pom_text(find(dependency, "scope")),
            "optional": _pom_text(find(dependency, "optional")),
            "type": _pom_text(find(dependency, "type")) or "jar",
        })
    properties = {}
    properties_element = find(root, "properties")
    if properties_element is not None:
        for child in properties_element:
            properties[child.tag.split("}")[-1]] = (child.text or "").strip()
    doc: dict[str, Any] = {
        "format": "pom",
        "model_version": _pom_text(find(root, "modelVersion")),
        "group_id": _pom_text(find(root, "groupId")) or _pom_text(find(parent, "groupId")),
        "artifact_id": _pom_text(find(root, "artifactId")),
        "version": _pom_text(find(root, "version")) or _pom_text(find(parent, "version")),
        "packaging": _pom_text(find(root, "packaging")) or "jar",
        "name": _pom_text(find(root, "name")),
        "description": _pom_text(find(root, "description")),
        "parent": {
            "group_id": _pom_text(find(parent, "groupId")),
            "artifact_id": _pom_text(find(parent, "artifactId")),
            "version": _pom_text(find(parent, "version")),
        } if parent is not None else {},
        "modules": [
            _pom_text(module) for module in (find(root, "modules") or ET.Element("x")).findall(
                f"{namespace}module"
            )
        ],
        "properties": properties,
        "dependency_count": len(dependencies),
        "dependencies": dependencies,
    }
    return doc


class PomConverter(Converter):
    name = "pom-convert"
    sources = frozenset({"pom"})
    targets = _POM_REPORTS
    cost = 2
    note = (
        "Convert Maven POM files: project coordinates, parent, modules, "
        "properties and the dependency list as JSON, CSV, TSV, Markdown or text"
    )
    pairs = frozenset(("pom", target) for target in _POM_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        try:
            root = ET.parse(source).getroot()
        except ET.ParseError as exc:
            raise ConversionFailed(f"invalid POM XML: {exc}") from exc
        if not root.tag.split("}")[-1] == "project":
            raise ConversionFailed("not a Maven POM file (missing <project> root)")
        document = _parse_pom(root)
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("dependencies",), title="Maven POM"
        )


register(HtaccessConverter())
register(PomConverter())


# -- OPA Rego policies and Ninja build files -----------------------------------

_REGO_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _parse_rego(text: str) -> dict[str, Any]:
    package = ""
    imports: list[str] = []
    rules: list[dict[str, str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^package\s+([\w.\[\]\"'-]+)", stripped)
        if match:
            package = match.group(1)
            continue
        if stripped.startswith("import "):
            imports.append(stripped[7:].strip())
            continue
        if stripped.startswith("default "):
            name = re.match(r"^default\s+([A-Za-z_]\w*)", stripped)
            if name:
                rules.append({"name": name.group(1), "kind": "default"})
            continue
        match = re.match(r"^([A-Za-z_]\w*(?:\[[^\]]+\])?)\s*(:=|\{|=)", stripped)
        if match:
            rules.append({
                "name": match.group(1),
                "kind": "partial" if match.group(2) == "{" else "complete",
            })
    return {
        "format": "rego",
        "package": package,
        "imports": imports,
        "rule_count": len(rules),
        "rules": rules,
    }


class RegoConverter(Converter):
    name = "rego-convert"
    sources = frozenset({"rego"})
    targets = _REGO_REPORTS
    cost = 2
    note = (
        "Convert OPA Rego policies: package, imports and rule declarations "
        "as JSON, CSV, TSV, Markdown or text (input only)"
    )
    pairs = frozenset(("rego", target) for target in _REGO_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_rego(_report.read_text(source))
        if not document["package"] and not document["rules"]:
            raise ConversionFailed("no Rego package or rules found")
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("rules", "imports"),
            title="OPA Rego policy",
        )


_NINJA_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _parse_ninja(text: str) -> dict[str, Any]:
    variables: dict[str, str] = {}
    rules: list[str] = []
    builds: list[dict[str, Any]] = []
    defaults: list[str] = []
    includes: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("rule "):
            rules.append(stripped[5:].strip())
            continue
        if stripped.startswith("build "):
            match = re.match(r"^build\s+(.+?):\s*(\S+)", stripped)
            if match:
                builds.append({"outputs": match.group(1).split(), "rule": match.group(2)})
            continue
        if stripped.startswith("default "):
            defaults.extend(stripped[8:].split())
            continue
        if stripped.startswith(("include ", "subninja ")):
            includes.append(stripped.split(None, 1)[1].strip())
            continue
        if "=" in stripped:
            key, _, value = stripped.partition("=")
            variables[key.strip()] = value.strip()
    return {
        "format": "ninja",
        "required_version": variables.get("ninja_required_version", ""),
        "rule_count": len(rules),
        "rules": rules,
        "build_count": len(builds),
        "builds": builds,
        "defaults": defaults,
        "includes": includes,
        "variables": variables,
    }


class NinjaConverter(Converter):
    name = "ninja-convert"
    sources = frozenset({"ninja"})
    targets = _NINJA_REPORTS
    cost = 2
    note = (
        "Convert Ninja build files: rules, build edges, variables and "
        "default targets as JSON, CSV, TSV, Markdown or text (input only)"
    )
    pairs = frozenset(("ninja", target) for target in _NINJA_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_ninja(_report.read_text(source))
        if not document["rules"] and not document["builds"]:
            raise ConversionFailed("no Ninja rules or build edges found")
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("builds", "rules"),
            title="Ninja build",
        )


register(RegoConverter())
register(NinjaConverter())
