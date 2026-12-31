"""Web API specification formats: OpenAPI/Swagger and GraphQL SDL."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
_SDL_HEADER = re.compile(r"^(type|input|interface|enum|union|scalar|schema|directive)\s+([A-Za-z_][\w]*)?(.*)$")
_SDL_FIELD = re.compile(r"^([A-Za-z_][\w]*)\s*(?:\(([^)]*)\))?\s*:\s*(.+)$")


def _openapi_document(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConversionFailed("OpenAPI specification must be a mapping")
    version = value.get("openapi") or value.get("swagger")
    paths = value.get("paths")
    if not version or not isinstance(paths, dict):
        raise ConversionFailed("missing openapi/swagger version or paths object")
    info = value.get("info", {})
    info = info if isinstance(info, dict) else {}
    endpoints: list[dict[str, Any]] = []
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, operation in methods.items():
            if method.lower() not in _HTTP_METHODS or not isinstance(operation, dict):
                continue
            endpoints.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "operationId": operation.get("operationId", ""),
                    "summary": operation.get("summary", ""),
                    "tags": ", ".join(operation.get("tags", [])) if isinstance(operation.get("tags"), list) else "",
                    "parameters": len(operation.get("parameters", [])) if isinstance(operation.get("parameters"), list) else 0,
                    "responses": len(operation.get("responses", {})) if isinstance(operation.get("responses"), dict) else 0,
                }
            )
    return {
        "format": "openapi",
        "version": str(version),
        "title": str(info.get("title", "")),
        "endpoints": endpoints,
        "document": value,
    }


def _write_openapi(document: dict[str, Any]) -> str:
    raw = document.get("document")
    if isinstance(raw, dict):
        return _report.dump_json(raw)
    endpoints = document.get("endpoints", [])
    assert isinstance(endpoints, list)
    paths: dict[str, dict[str, Any]] = {}
    for row in endpoints:
        if not isinstance(row, dict):
            continue
        method = str(row.get("method", "get")).lower()
        path = str(row.get("path", "/"))
        operation: dict[str, Any] = {}
        if row.get("operationId"):
            operation["operationId"] = row["operationId"]
        if row.get("summary"):
            operation["summary"] = row["summary"]
        operation["responses"] = {"200": {"description": "OK"}}
        paths.setdefault(path, {})[method] = operation
    raw = {
        "openapi": str(document.get("version", "3.0.0")),
        "info": {"title": str(document.get("title", "API")), "version": "1.0.0"},
        "paths": paths,
    }
    return _report.dump_json(raw)


class OpenapiConverter(Converter):
    name = "openapi-convert"
    sources = frozenset({"openapi", "json", "yaml"})
    targets = frozenset({"openapi", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract OpenAPI/Swagger operations to JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("openapi", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "openapi"), ("yaml", "openapi")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import obj_to_yaml, yaml_to_obj

        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = _report.read_text(source)
        if src == "json":
            value = _report.read_json(source, "OpenAPI JSON")
        elif src == "yaml":
            try:
                value = yaml_to_obj(text)
            except Exception as exc:
                raise ConversionFailed(f"invalid OpenAPI YAML: {exc}") from exc
        else:
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                try:
                    value = yaml_to_obj(text)
                except Exception as exc:
                    raise ConversionFailed(f"invalid OpenAPI document: {exc}") from exc
        if isinstance(value, dict) and isinstance(value.get("document"), dict) and (
            "openapi" in value["document"] or "swagger" in value["document"]
        ):
            value = value["document"]
        document = _openapi_document(value)
        if dst == "openapi":
            _report.write_text(target, _write_openapi(document))
        elif dst == "yaml":
            _report.write_text(target, obj_to_yaml(document["document"]))
        else:
            _report.write_report(target, document, dst, keys=("endpoints",), title="OpenAPI operations")


def _parse_graphql(text: str) -> dict[str, Any]:
    document: dict[str, Any] = {
        "format": "graphql",
        "types": [],
        "scalars": [],
        "enums": [],
        "unions": [],
        "schema": [],
        "directives": [],
    }
    buckets = {
        "enum": document["enums"],
        "union": document["unions"],
        "schema": document["schema"],
        "directive": document["directives"],
    }
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        header = _SDL_HEADER.match(line)
        if header:
            kind, name, rest = header.group(1), header.group(2) or "", header.group(3)
            if kind == "scalar":
                document["scalars"].append({"name": name})
                current = None
                continue
            current = {"kind": kind, "name": name, "fields": [], "values": [], "members": []}
            target_bucket = buckets.get(kind, document["types"])
            assert isinstance(target_bucket, list)
            target_bucket.append(current)
            if "{" in rest:
                continue
            if "*" in rest or "=" in rest:
                members = rest.lstrip("= ").split("|")
                current["members"] = [item.strip() for item in members if item.strip()]
            current = None
            continue
        if line.startswith("}"):
            current = None
            continue
        if current is None:
            continue
        if current["kind"] == "enum":
            values = current["values"]
            assert isinstance(values, list)
            for value in line.split():
                if value.strip():
                    values.append(value.strip().rstrip(","))
        elif current["kind"] == "union":
            members = current["members"]
            assert isinstance(members, list)
            for member in line.replace("=", "").split("|"):
                if member.strip():
                    members.append(member.strip())
        else:
            field = _SDL_FIELD.match(line.rstrip(","))
            if field:
                args = [
                    part.strip()
                    for part in (field.group(2) or "").split(",")
                    if part.strip()
                ]
                fields = current["fields"]
                assert isinstance(fields, list)
                fields.append(
                    {"name": field.group(1), "type": field.group(3).strip(), "arguments": args}
                )
    return document


def _write_graphql(document: dict[str, Any]) -> str:
    lines: list[str] = []
    for key in ("types", "enums", "unions", "schema", "directives"):
        items = document.get(key, [])
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind", "type"))
            name = str(item.get("name", ""))
            header = f"{kind} {name}".strip()
            fields = item.get("fields", [])
            values = item.get("values", [])
            members = item.get("members", [])
            if isinstance(fields, list) and fields:
                lines.append(header + " {")
                for field in fields:
                    if not isinstance(field, dict):
                        continue
                    args = field.get("arguments", [])
                    args_text = f"({', '.join(str(arg) for arg in args)})" if isinstance(args, list) and args else ""
                    lines.append(f"  {field.get('name', '')}{args_text}: {field.get('type', '')}")
                lines.append("}")
            elif isinstance(values, list) and values:
                lines.append(header + " {")
                for value in values:
                    lines.append(f"  {value}")
                lines.append("}")
            elif isinstance(members, list) and members:
                lines.append(f"{header} = " + " | ".join(str(member) for member in members))
            else:
                lines.append(header)
    scalars = document.get("scalars", [])
    if isinstance(scalars, list):
        for scalar in scalars:
            name = scalar.get("name") if isinstance(scalar, dict) else scalar
            if name:
                lines.append(f"scalar {name}")
    return "\n".join(lines) + ("\n" if lines else "")


class GraphqlConverter(Converter):
    name = "graphql-convert"
    sources = frozenset({"graphql", "json"})
    targets = frozenset({"graphql", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert GraphQL SDL schemas to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("graphql", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "graphql")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "graphql":
            document = _parse_graphql(_report.read_text(source))
        elif src == "json":
            document = _report.read_json(source, "GraphQL JSON")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "graphql":
            _report.write_text(target, _write_graphql(document))
        else:
            _report.write_report(target, document, dst, keys=("types", "enums", "unions", "schema", "directives"), title="GraphQL SDL")


def _jsonschema_document(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConversionFailed("JSON Schema must be a mapping")
    if "$schema" not in value and not ("type" in value and ("properties" in value or "items" in value)):
        raise ConversionFailed("JSON Schema requires $schema or type/properties")
    properties = value.get("properties")
    required = set(value.get("required", [])) if isinstance(value.get("required"), list) else set()
    rows: list[dict[str, Any]] = []
    if isinstance(properties, dict):
        for name, schema in properties.items():
            schema = schema if isinstance(schema, dict) else {}
            rows.append(
                {
                    "name": name,
                    "type": schema.get("type", ""),
                    "required": name in required,
                    "description": schema.get("description", ""),
                }
            )
    if not rows:
        defs = value.get("$defs", value.get("definitions", {}))
        if isinstance(defs, dict):
            for name, schema in defs.items():
                schema = schema if isinstance(schema, dict) else {}
                rows.append(
                    {
                        "name": name,
                        "type": schema.get("type", "definition"),
                        "required": False,
                        "description": schema.get("description", ""),
                    }
                )
    if not rows:
        for key, item in value.items():
            if key != "format":
                rows.append({"name": key, "type": type(item).__name__, "required": False, "description": ""})
    return {
        "format": "jsonschema",
        "schema_uri": value.get("$schema", ""),
        "title": value.get("title", ""),
        "type": value.get("type", ""),
        "properties": rows,
        "rows": rows,
        "schema": value,
    }


class JsonschemaConverter(Converter):
    name = "jsonschema-convert"
    sources = frozenset({"jsonschema", "json", "yaml"})
    targets = frozenset({"jsonschema", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect JSON Schema properties/definitions and convert to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("jsonschema", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "jsonschema"), ("yaml", "jsonschema")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import obj_to_yaml, yaml_to_obj

        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = _report.read_text(source)
        if src == "json":
            value = _report.read_json(source, "JSON Schema JSON")
            if isinstance(value, dict) and isinstance(value.get("schema"), dict):
                value = value["schema"]
        elif src == "yaml":
            try:
                value = yaml_to_obj(text)
            except Exception as exc:
                raise ConversionFailed(f"invalid JSON Schema YAML: {exc}") from exc
        else:
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                try:
                    value = yaml_to_obj(text)
                except Exception as exc:
                    raise ConversionFailed(f"invalid JSON Schema: {exc}") from exc
        document = _jsonschema_document(value)
        if dst == "jsonschema":
            _report.write_text(target, _report.dump_json(document["schema"]))
        elif dst == "yaml":
            _report.write_text(target, obj_to_yaml(document["schema"]))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="JSON Schema")


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _parse_wsdl(text: str) -> dict[str, Any]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid WSDL XML: {exc}") from exc
    if _local_name(root.tag) != "definitions":
        raise ConversionFailed("WSDL requires a definitions root element")
    messages: dict[str, str] = {}
    for node in root.iter():
        if _local_name(node.tag) == "message":
            name = node.attrib.get("name", "")
            part = next((child for child in node if _local_name(child.tag) == "part"), None)
            messages[name] = part.attrib.get("element", part.attrib.get("type", "")) if part is not None else ""
    operations: list[dict[str, Any]] = []
    for node in root.iter():
        if _local_name(node.tag) != "portType":
            continue
        port_type = node.attrib.get("name", "")
        for operation in node:
            if _local_name(operation.tag) != "operation":
                continue
            input_node = next((child for child in operation if _local_name(child.tag) == "input"), None)
            output_node = next((child for child in operation if _local_name(child.tag) == "output"), None)
            input_msg = input_node.attrib.get("message", "").split(":")[-1] if input_node is not None else ""
            output_msg = output_node.attrib.get("message", "").split(":")[-1] if output_node is not None else ""
            operations.append(
                {
                    "portType": port_type,
                    "operation": operation.attrib.get("name", ""),
                    "input": input_msg,
                    "input_element": messages.get(input_msg, ""),
                    "output": output_msg,
                    "output_element": messages.get(output_msg, ""),
                }
            )
    services: list[dict[str, Any]] = []
    for node in root.iter():
        if _local_name(node.tag) == "service":
            services.append({"name": node.attrib.get("name", ""), "ports": [
                {"name": port.attrib.get("name", ""), "binding": port.attrib.get("binding", "")}
                for port in node
                if _local_name(port.tag) == "port"
            ]})
    return {
        "format": "wsdl",
        "target_namespace": root.attrib.get("targetNamespace", ""),
        "services": services,
        "operations": operations,
        "rows": operations,
    }


class WsdlConverter(Converter):
    name = "wsdl-convert"
    sources = frozenset({"wsdl"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract WSDL operations and services to JSON, CSV, TSV, Markdown and text (input only)"
    pairs = frozenset(("wsdl", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_wsdl(_report.read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="WSDL operations")


for _converter in (OpenapiConverter(), GraphqlConverter(), JsonschemaConverter(), WsdlConverter()):
    register(_converter)
