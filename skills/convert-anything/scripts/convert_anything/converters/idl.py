"""Interface definition, HOCON configuration and Sieve filter formats."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import report as _report
from .base import Converter, ConvertContext, register

_REPORT_TARGETS = ("json", "csv", "tsv", "md", "txt")


def _strip_comments(text: str) -> str:
    """Remove // and /* */ comments while preserving quoted literals."""
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in {'"', "'"}:
            quote = char
            out.append(char)
            index += 1
            while index < length and text[index] != quote:
                if text[index] == "\\" and index + 1 < length:
                    out.append(text[index : index + 2])
                    index += 2
                else:
                    out.append(text[index])
                    index += 1
            if index < length:
                out.append(text[index])
                index += 1
        elif text.startswith("//", index):
            while index < length and text[index] != "\n":
                index += 1
        elif text.startswith("/*", index):
            index += 2
            while index + 1 < length and not text.startswith("*/", index):
                index += 1
            index = min(length, index + 2)
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _split_body(body: str) -> list[tuple[str, str, str]]:
    """Split a brace-delimited body into ('stmt'|'block', header, content)."""
    items: list[tuple[str, str, str]] = []
    buffer: list[str] = []
    index = 0
    length = len(body)
    while index < length:
        char = body[index]
        if char in {'"', "'"}:
            quote = char
            buffer.append(char)
            index += 1
            while index < length and body[index] != quote:
                if body[index] == "\\" and index + 1 < length:
                    buffer.append(body[index : index + 2])
                    index += 2
                else:
                    buffer.append(body[index])
                    index += 1
            if index < length:
                buffer.append(body[index])
                index += 1
        elif char == "{":
            header = "".join(buffer).strip()
            buffer = []
            depth = 1
            index += 1
            start = index
            while index < length and depth:
                if body[index] in {'"', "'"}:
                    quote = body[index]
                    index += 1
                    while index < length and body[index] != quote:
                        if body[index] == "\\" and index + 1 < length:
                            index += 2
                        else:
                            index += 1
                    index += 1
                    continue
                if body[index] == "{":
                    depth += 1
                elif body[index] == "}":
                    depth -= 1
                if depth:
                    index += 1
            items.append(("block", header, body[start:index]))
            index += 1
        elif char == ";":
            statement = "".join(buffer).strip()
            buffer = []
            if statement:
                items.append(("stmt", statement, ""))
            index += 1
        else:
            buffer.append(char)
            index += 1
    tail = "".join(buffer).strip()
    if tail:
        items.append(("stmt", tail, ""))
    return items


# -- Protocol Buffers -------------------------------------------------------

_PROTO_FIELD = re.compile(
    r"^(?:(optional|required|repeated)\s+)?([\w.]+)\s+(\w+)\s*=\s*(\d+)\s*(?:\[[^\]]*\])?$"
)
_PROTO_ENUM_VALUE = re.compile(r"^(\w+)\s*=\s*(-?\d+)\s*(?:\[[^\]]*\])?$")
_PROTO_RPC = re.compile(
    r"^rpc\s+(\w+)\s*\(\s*(?:stream\s+)?([\w.]+)\s*\)\s*returns\s*\(\s*(?:stream\s+)?([\w.]+)\s*\)"
)


def _collect_proto_fields(
    body: str, scope: str, rows: list[dict[str, Any]], result: dict[str, Any]
) -> None:
    for kind, header, content in _split_body(body):
        if kind == "block":
            word_match = re.match(r"^(message|enum|service)\s+(\w+)", header)
            if word_match and word_match.group(1) == "message":
                child = f"{scope}.{word_match.group(2)}"
                result["messages"].append(child)
                _collect_proto_fields(content, child, rows, result)
            continue
        field_match = _PROTO_FIELD.match(header)
        if field_match:
            entry = {
                "kind": "field", "scope": scope,
                "label": field_match.group(1) or "",
                "type": field_match.group(2),
                "name": field_match.group(3),
                "number": int(field_match.group(4)),
            }
            result["definitions"].append(entry)
            rows.append(entry)


def _parse_proto_document(text: str) -> dict[str, Any]:
    doc = {
        "format": "proto", "syntax": "", "package": "", "imports": [],
        "options": [], "messages": [], "enums": [], "services": [], "definitions": [],
    }
    rows: list[dict[str, Any]] = []
    clean = _strip_comments(text)
    for kind, header, content in _split_body(clean):
        if kind == "stmt":
            match = re.match(r"^(syntax|package|import|option)\s+(.+)$", header)
            if match:
                key, value = match.group(1), match.group(2).strip().rstrip(";").strip()
                if key in {"syntax", "package"} and value.startswith("="):
                    value = value[1:].strip().strip('"').strip("'")
                if key == "syntax":
                    doc["syntax"] = value
                elif key == "package":
                    doc["package"] = value
                elif key == "import":
                    doc["imports"].append(value)
                else:
                    doc["options"].append(value)
            continue
        word_match = re.match(r"^(message|enum|service)\s+(\w+)", header)
        if not word_match:
            continue
        decl, name = word_match.group(1), word_match.group(2)
        scope = f"{doc['package']}.{name}" if doc["package"] else name
        if decl == "message":
            doc["messages"].append(scope)
            _collect_proto_fields(content, scope, rows, doc)
        elif decl == "enum":
            doc["enums"].append(scope)
            for stmt_kind, stmt, _ in _split_body(content):
                if stmt_kind == "stmt":
                    value_match = _PROTO_ENUM_VALUE.match(stmt)
                    if value_match:
                        entry = {
                            "kind": "enum-value", "scope": scope, "name": value_match.group(1),
                            "number": int(value_match.group(2)), "type": "", "label": "",
                        }
                        doc["definitions"].append(entry)
                        rows.append(entry)
        else:
            doc["services"].append(scope)
            for stmt_kind, stmt, _ in _split_body(content):
                if stmt_kind == "stmt":
                    rpc_match = _PROTO_RPC.match(stmt)
                    if rpc_match:
                        entry = {
                            "kind": "rpc", "scope": scope, "name": rpc_match.group(1),
                            "type": f"{rpc_match.group(2)} -> {rpc_match.group(3)}",
                            "number": "", "label": "",
                        }
                        doc["definitions"].append(entry)
                        rows.append(entry)
    doc["rows"] = rows
    return doc


class ProtoConverter(Converter):
    name = "proto-convert"
    sources = frozenset({"proto"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Inspect Protocol Buffers .proto message fields, enums and RPC services as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("proto", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_proto_document(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="Protocol Buffers")


# -- Apache Thrift IDL -----------------------------------------------------

_THRIFT_FIELD = re.compile(r"^(\d+)\s*:\s*(?:optional|required)?\s*([\w.<>, ]+?)\s+(\w+)(?:\s*=.*)?$")
_THRIFT_DECL = re.compile(r"^(struct|union|exception|enum|service|typedef|const)\s+(.+)$")


def _thrift_statements(content: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,;\n]+", content) if part.strip()]


def _parse_thrift(text: str) -> dict[str, Any]:
    document: dict[str, Any] = {
        "format": "thrift", "namespaces": [], "includes": [], "declarations": [], "rows": [],
    }
    rows: list[dict[str, Any]] = []
    normalized = "\n".join(
        line + ";" if re.match(r"^\s*(?:namespace|include|cpp_include|typedef|const)\b", line) and not line.strip().endswith(";") else line
        for line in _strip_comments(text).splitlines()
    )
    for kind, header, content in _split_body(normalized):
        if kind == "stmt":
            if header.startswith("namespace "):
                document["namespaces"].append(header[len("namespace ") :].strip())
            elif header.startswith("include ") or header.startswith("cpp_include "):
                document["includes"].append(header.split(None, 1)[1].strip().strip('"'))
            continue
        decl_match = _THRIFT_DECL.match(header)
        if not decl_match:
            continue
        kind_name, rest = decl_match.group(1), decl_match.group(2).strip()
        name = rest.split()[0].rstrip("{").strip()
        entry = {"kind": kind_name, "name": name, "detail": rest}
        document["declarations"].append(entry)
        rows.append({"kind": kind_name, "name": name, "field": "", "type": "", "id": ""})
        for stmt in _thrift_statements(content):
            if kind_name == "enum":
                value_match = re.match(r"^(\w+)(?:\s*=\s*(-?\d+))?", stmt)
                if value_match:
                    rows.append({
                        "kind": "enum-value", "name": f"{name}.{value_match.group(1)}",
                        "field": value_match.group(1), "type": "",
                        "id": value_match.group(2) or "",
                    })
            elif kind_name == "service":
                rpc_match = re.match(r"^(?:oneway\s+)?([\w.<>, ]+?)\s+(\w+)\s*\(([^)]*)\)", stmt)
                if rpc_match:
                    rows.append({
                        "kind": "method", "name": rpc_match.group(2), "field": "",
                        "type": rpc_match.group(1).strip(), "id": rpc_match.group(3).strip(),
                    })
            else:
                field_match = _THRIFT_FIELD.match(stmt)
                if field_match:
                    rows.append({
                        "kind": "field", "name": field_match.group(3), "field": field_match.group(3),
                        "type": field_match.group(2).strip(), "id": int(field_match.group(1)),
                    })
    document["rows"] = rows
    return document


class ThriftConverter(Converter):
    name = "thrift-convert"
    sources = frozenset({"thrift"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Inspect Apache Thrift IDL structs, enums and services as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("thrift", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_thrift(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="Apache Thrift IDL")


# -- HOCON ----------------------------------------------------------------

def _hocon_value(raw: str) -> Any:
    value = raw.strip()
    if not value:
        return ""
    if value[0] in {'"', "'"}:
        quote = value[0]
        end = 1
        chars: list[str] = []
        while end < len(value) and value[end] != quote:
            if value[end] == "\\" and end + 1 < len(value):
                chars.append(value[end + 1])
                end += 2
            else:
                chars.append(value[end])
                end += 1
        return "".join(chars)
    if value.startswith("${") and value.endswith("}"):
        return value
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "none"}:
        return None
    if re.fullmatch(r"[-+]?\d+", value):
        return int(value)
    if re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?", value):
        return float(value)
    return value


def _skip_ws(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    return index


def _read_hocon_string(text: str, index: int) -> tuple[str, int]:
    quote = text[index]
    index += 1
    chars: list[str] = []
    while index < len(text) and text[index] != quote:
        if text[index] == "\\" and index + 1 < len(text):
            chars.append(text[index + 1])
            index += 2
        else:
            chars.append(text[index])
            index += 1
    return "".join(chars), min(len(text), index + 1)


def _parse_hocon_value(text: str, index: int) -> tuple[Any, int]:
    index = _skip_ws(text, index)
    if index >= len(text):
        return "", index
    char = text[index]
    if char == "{":
        return _parse_hocon_object(text, index + 1)
    if char == "[":
        return _parse_hocon_array(text, index + 1)
    if char in {'"', "'"}:
        return _read_hocon_string(text, index)
    start = index
    while index < len(text):
        if text[index] in ",\n\r}]":
            break
        if text.startswith("//", index) or text.startswith("#", index):
            break
        index += 1
    return _hocon_value(text[start:index]), index


def _parse_hocon_object(text: str, index: int) -> tuple[dict[str, Any], int]:
    obj: dict[str, Any] = {}
    length = len(text)
    while True:
        index = _skip_ws(text, index)
        if index >= length or text[index] == "}":
            return obj, min(length, index + 1)
        if text[index] in ",;":
            index += 1
            continue
        if text[index] in {'"', "'"}:
            key, index = _read_hocon_string(text, index)
        else:
            start = index
            while index < length and text[index] not in " \t\r\n=:{}[],;":
                index += 1
            key = text[start:index]
        index = _skip_ws(text, index)
        if index < length and text[index] in "=:":
            index += 1
        value, index = _parse_hocon_value(text, index)
        if key:
            obj[key] = value


def _parse_hocon_array(text: str, index: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    length = len(text)
    while True:
        index = _skip_ws(text, index)
        if index >= length or text[index] == "]":
            return items, min(length, index + 1)
        if text[index] in ",;":
            index += 1
            continue
        value, index = _parse_hocon_value(text, index)
        items.append(value)


def _parse_hocon(text: str) -> dict[str, Any]:
    clean = _strip_comments(text)
    includes: list[str] = []
    lines: list[str] = []
    for line in clean.splitlines():
        stripped = line.strip()
        if re.match(r"^include\s+", stripped):
            item = stripped[len("include ") :].strip()
            if len(item) >= 2 and item[0] in {'"', "'"} and item[-1] == item[0]:
                item = item[1:-1]
            includes.append(item)
        else:
            lines.append(line)
    body = "\n".join(lines).strip()
    if body.startswith("{") and body.endswith("}"):
        body = body[1:-1]
    document, _ = _parse_hocon_object(body, 0)
    if includes:
        document["include"] = includes
    return {"format": "hocon", "document": document}


def _emit_hocon(value: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = ["{"]
        for key, item in value.items():
            key_text = key if re.fullmatch(r"[\w.-]+", str(key)) else json.dumps(str(key))
            lines.append(f"{pad}  {key_text} = {_emit_hocon(item, indent + 1)}")
        lines.append(f"{pad}}}")
        return "\n".join(lines)
    if isinstance(value, list):
        return "[" + ", ".join(_emit_hocon(item, indent) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def _hocon_input(source: Path, src: str) -> Any:
    if src == "hocon":
        return _parse_hocon(_report.read_text(source))["document"]
    value = _report.read_json(source, src.upper())
    if isinstance(value, dict) and isinstance(value.get("document"), dict):
        return value["document"]
    return value


class HoconConverter(Converter):
    name = "hocon-convert"
    sources = frozenset({"hocon", "json", "yaml"})
    targets = frozenset({"hocon", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert HOCON configurations to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("hocon", t) for t in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {(s, "hocon") for s in ("json", "yaml")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = {"format": "hocon", "document": _hocon_input(source, src)}
        if dst == "hocon":
            value = document["document"]
            if isinstance(value, dict) and value:
                body = "\n".join(
                    f"{key} = {_emit_hocon(item)}" for key, item in value.items()
                )
            else:
                body = _emit_hocon(value)
            _report.write_text(target, body + "\n")
        elif dst in {"json", "yaml"}:
            from .text import obj_to_yaml

            value = document["document"]
            _report.write_text(
                target,
                _report.dump_json(document) if dst == "json" else obj_to_yaml(value),
            )
        else:
            _report.write_report(target, document, dst, title="HOCON")


# -- Sieve email filters ---------------------------------------------------

_SIEVE_ACTION = re.compile(
    r"^(keep|discard|fileinto|redirect|reject|ereject|setflag|addflag|removeflag|"
    r"stop|vacation|include|return|set|unset|notify|denotify|enotify)\b(.*)$"
)


def _parse_sieve(text: str) -> dict[str, Any]:
    clean = _strip_comments(text)
    requires: list[str] = []
    match = re.search(r'(?m)^\s*require\s*\[([^\]]*)\]\s*;', clean)
    if match:
        requires = re.findall(r'"([^"]+)"', match.group(1))
    rules: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    rule_index = 0
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current is not None:
            rules.append(current)
            rows.append({
                "rule": current["rule"], "condition": current["condition"],
                "action": "; ".join(current["actions"]),
            })
            current = None

    for kind, header, content in _split_body(clean):
        if kind == "stmt":
            action_match = _SIEVE_ACTION.match(header.rstrip(";").strip())
            if action_match and current is not None:
                current["actions"].append(header.rstrip(";").strip())
            elif action_match:
                rule_index += 1
                rules.append({"rule": rule_index, "condition": "true", "actions": [header.rstrip(";").strip()]})
                rows.append({"rule": rule_index, "condition": "true", "action": header.rstrip(";").strip()})
            continue
        header_stripped = header.rstrip("{").strip()
        if header_stripped.startswith(("if ", "elsif ", "else")):
            if header_stripped.startswith("if ") or current is None:
                flush()
                rule_index += 1
                current = {
                    "rule": rule_index,
                    "condition": header_stripped[3:].strip() if header_stripped.startswith("if ") else header_stripped,
                    "actions": [],
                }
            else:
                current["condition"] += " | " + header_stripped.replace("elsif", "").strip()
            for inner_kind, inner_header, _ in _split_body(content):
                if inner_kind == "stmt" and _SIEVE_ACTION.match(inner_header.rstrip(";").strip()):
                    assert current is not None
                    current["actions"].append(inner_header.rstrip(";").strip())
            flush()
    flush()
    return {"format": "sieve", "requires": requires, "rules": rules, "rows": rows}


class SieveConverter(Converter):
    name = "sieve-convert"
    sources = frozenset({"sieve"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Inspect RFC 5228 Sieve email filter scripts as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("sieve", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_sieve(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="Sieve Filter")


register(ProtoConverter())
register(ThriftConverter())
register(HoconConverter())
register(SieveConverter())
