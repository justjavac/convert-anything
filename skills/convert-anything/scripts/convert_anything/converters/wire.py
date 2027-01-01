"""Web wire formats: JSON-RPC, XML-RPC, Server-Sent Events and JSON-LD."""

from __future__ import annotations

import base64
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_REPORT_TARGETS = ("json", "csv", "tsv", "md", "txt")


# -- JSON-RPC 2.0 ----------------------------------------------------------

def _jsonrpc_messages(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("document"), dict):
        value = value["document"]
    candidates = value if isinstance(value, list) else [value]
    messages: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            raise ConversionFailed("JSON-RPC message must be a mapping")
        if item.get("jsonrpc") != "2.0":
            raise ConversionFailed("JSON-RPC message requires jsonrpc='2.0'")
        messages.append(item)
    if not messages:
        raise ConversionFailed("empty JSON-RPC payload")
    return messages


def _parse_jsonrpc(value: Any) -> dict[str, Any]:
    messages = _jsonrpc_messages(value)
    rows = [
        {
            "id": message.get("id", ""),
            "method": message.get("method", ""),
            "params": message.get("params", ""),
            "result": message.get("result", ""),
            "error": message.get("error", ""),
        }
        for message in messages
    ]
    return {"format": "jsonrpc", "messages": messages, "rows": rows}


def _emit_jsonrpc(value: Any) -> str:
    if isinstance(value, dict) and isinstance(value.get("messages"), list):
        messages = _jsonrpc_messages(value["messages"])
    elif isinstance(value, dict) and isinstance(value.get("document"), dict):
        messages = _jsonrpc_messages(value["document"])
    elif isinstance(value, dict) and (
        "method" in value or "result" in value or "error" in value
    ):
        message = {"jsonrpc": "2.0", **value}
        message.setdefault("id", 1)
        messages = [message]
    else:
        messages = [{
            "jsonrpc": "2.0", "id": 1, "method": "call",
            "params": value if value is not None else {},
        }]
    payload: Any = messages[0] if len(messages) == 1 else messages
    return _report.dump_json(payload)


class JsonrpcConverter(Converter):
    name = "jsonrpc-convert"
    sources = frozenset({"jsonrpc", "json"})
    targets = frozenset({"jsonrpc", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert JSON-RPC 2.0 requests, responses and batches to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("jsonrpc", t) for t in _REPORT_TARGETS}
        | {("json", "jsonrpc")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        value = _report.read_json(source, src.upper())
        if dst == "jsonrpc":
            _report.write_text(target, _emit_jsonrpc(value))
        elif dst == "json":
            _report.write_text(target, _report.dump_json(_parse_jsonrpc(value)))
        else:
            _report.write_report(target, _parse_jsonrpc(value), dst, title="JSON-RPC 2.0")


# -- XML-RPC ---------------------------------------------------------------

def _xmlrpc_value(element: ET.Element) -> Any:
    for child in element:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag in {"int", "i4"}:
            return int((child.text or "0").strip())
        if tag == "boolean":
            return (child.text or "0").strip() == "1"
        if tag == "string":
            return child.text or ""
        if tag == "double":
            return float((child.text or "0").strip())
        if tag == "dateTime.iso8601":
            return (child.text or "").strip()
        if tag == "base64":
            raw = re.sub(r"\s+", "", child.text or "")
            return base64.b64decode(raw).decode("utf-8", errors="replace")
        if tag == "nil":
            return None
        if tag == "array":
            data = child.find("data")
            return [
                _xmlrpc_value(item)
                for item in (data if data is not None else child)
                if item.tag.rsplit("}", 1)[-1] == "value"
            ]
        if tag == "struct":
            result: dict[str, Any] = {}
            for member in child:
                if member.tag.rsplit("}", 1)[-1] != "member":
                    continue
                name = member.find("name")
                value = member.find("value")
                if name is not None and value is not None:
                    result[name.text or ""] = _xmlrpc_value(value)
            return result
    return element.text or ""


def _xmlrpc_type(element: ET.Element) -> str:
    for child in element:
        return child.tag.rsplit("}", 1)[-1]
    return "string"


def _parse_xmlrpc(text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid XML-RPC: {exc}") from exc
    root_tag = root.tag.rsplit("}", 1)[-1]
    method_elem = root.find("methodName")
    method = (method_elem.text or "").strip() if method_elem is not None else ""
    params_elem = root.find("params")
    values: list[Any] = []
    types: list[str] = []
    if params_elem is not None:
        for param in params_elem:
            if param.tag.rsplit("}", 1)[-1] != "param":
                continue
            value_elem = param.find("value")
            if value_elem is not None:
                values.append(_xmlrpc_value(value_elem))
                types.append(_xmlrpc_type(value_elem))
    fault_elem = root.find("fault")
    fault = _xmlrpc_value(fault_elem.find("value")) if fault_elem is not None and fault_elem.find("value") is not None else None
    rows = [
        {"kind": root_tag, "method": method, "index": index, "type": kind, "value": value}
        for index, (kind, value) in enumerate(zip(types, values), 1)
    ]
    if fault is not None:
        rows.append({"kind": "fault", "method": method, "index": 0, "type": "struct", "value": fault})
    return {
        "format": "xmlrpc", "kind": root_tag, "method": method,
        "params": values, "fault": fault, "rows": rows,
    }


class XmlrpcConverter(Converter):
    name = "xmlrpc-convert"
    sources = frozenset({"xmlrpc"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Extract XML-RPC method calls, responses and faults as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("xmlrpc", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_xmlrpc(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="XML-RPC")


# -- Server-Sent Events ----------------------------------------------------

def _parse_sse(text: str) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            if current is not None:
                events.append(current)
                current = None
            continue
        if line.startswith(":"):
            continue
        if ":" in line:
            field, value = line.split(":", 1)
            value = value[1:] if value.startswith(" ") else value
        else:
            field, value = line, ""
        if field == "data":
            if current is None:
                current = {"event": "message", "id": "", "retry": "", "data": ""}
            current["data"] = (current["data"] + "\n" + value).lstrip("\n")
        elif field in {"event", "id", "retry"}:
            if current is None:
                current = {"event": "message", "id": "", "retry": "", "data": ""}
            current[field] = value
    if current is not None:
        events.append(current)
    rows = [{"index": index, **event} for index, event in enumerate(events, 1)]
    return {"format": "sse", "events": events, "rows": rows}


class SseConverter(Converter):
    name = "sse-convert"
    sources = frozenset({"sse"})
    targets = frozenset(_REPORT_TARGETS)
    cost = 3
    note = "Parse Server-Sent Events streams into JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("sse", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_sse(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="Server-Sent Events")


# -- JSON-LD ---------------------------------------------------------------

def _jsonld_nodes(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("graph"), list):
        value = value["graph"]
    if isinstance(value, dict) and isinstance(value.get("@graph"), list):
        candidates = value["@graph"]
    elif isinstance(value, list):
        candidates = value
    else:
        candidates = [value]
    return [item for item in candidates if isinstance(item, dict)]


def _expand_term(term: str, context: dict[str, Any]) -> str:
    if ":" in term:
        prefix, suffix = term.split(":", 1)
        mapped = context.get(prefix)
        if isinstance(mapped, str):
            return mapped + suffix
    mapped = context.get(term)
    return mapped if isinstance(mapped, str) else term


def _parse_jsonld(value: Any) -> dict[str, Any]:
    context: dict[str, Any] = {}
    if isinstance(value, dict):
        raw_context = value.get("@context")
        if isinstance(raw_context, dict):
            context = raw_context
        elif isinstance(raw_context, list):
            for item in raw_context:
                if isinstance(item, dict):
                    context.update(item)
    nodes = _jsonld_nodes(value)
    triples: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for index, node in enumerate(nodes, 1):
        subject = str(node.get("@id", f"_:{index}"))
        types = node.get("@type", "")
        rows.append({"index": index, "id": subject, "type": types, "predicates": len(node) - sum(k.startswith("@") for k in node)})
        for key, item in node.items():
            if key.startswith("@"):
                continue
            predicate = _expand_term(key, context)
            values = item if isinstance(item, list) else [item]
            for entry in values:
                if isinstance(entry, dict):
                    obj = str(entry.get("@id", entry.get("@value", json.dumps(entry, ensure_ascii=False))))
                else:
                    obj = str(entry)
                triples.append({"subject": subject, "predicate": predicate, "object": obj})
    return {"format": "jsonld", "context": context, "nodes": nodes, "triples": triples, "rows": rows}


def _emit_jsonld(value: Any) -> str:
    if isinstance(value, dict) and isinstance(value.get("document"), dict):
        value = value["document"]
    if isinstance(value, dict) and "@context" in value:
        document = value
    elif isinstance(value, list):
        document = {"@context": {}, "@graph": value}
    else:
        document = {"@context": {}, "@graph": [value]}
    return _report.dump_json(document)


class JsonldConverter(Converter):
    name = "jsonld-convert"
    sources = frozenset({"jsonld", "json"})
    targets = frozenset({"jsonld", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert JSON-LD graphs to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("jsonld", t) for t in _REPORT_TARGETS}
        | {("json", "jsonld")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        value = _report.read_json(source, src.upper())
        if dst == "jsonld":
            _report.write_text(target, _emit_jsonld(value))
        elif dst == "json":
            _report.write_text(target, _report.dump_json(_parse_jsonld(value)))
        else:
            _report.write_report(target, _parse_jsonld(value), dst, title="JSON-LD")


register(JsonrpcConverter())
register(XmlrpcConverter())
register(SseConverter())
register(JsonldConverter())
