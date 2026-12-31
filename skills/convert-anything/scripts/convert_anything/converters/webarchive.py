"""Web archive formats: MHTML (MIME HTML) and WARC (Web ARChive).

MHTML packages a web page and its resources as a multipart/related MIME
message; it extracts to HTML, Markdown, text or a JSON part list. WARC stores
crawled HTTP records with headers and byte bodies; it round-trips with a JSON
representation that keeps each record's headers and base64 body. Standard
library only; malformed archives raise ConversionFailed.
"""

from __future__ import annotations

import base64
import binascii
import html
import json
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register
from .text import html_to_text

_MAX_RECORDS = 10_000
_MAX_WARC_BODY = 64 * 1024 * 1024


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


# -- MHTML ---------------------------------------------------------------

def _decode_part(part: Any) -> tuple[str, bytes]:
    charset = part.get_content_charset() or "utf-8"
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        payload = raw.encode("utf-8", errors="replace") if isinstance(raw, str) else b""
    try:
        text = payload.decode(charset, errors="replace")
    except LookupError:
        text = payload.decode("utf-8", errors="replace")
    return text, payload


def _parse_mhtml(data: bytes) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
    except Exception as exc:  # pragma: no cover - defensive
        raise ConversionFailed(f"cannot parse MHTML message: {exc}") from exc
    parts: list[dict[str, Any]] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        charset = part.get_content_charset() or "utf-8"
        text, payload = _decode_part(part)
        location = part.get("Content-Location") or part.get("Content-ID") or ""
        entry: dict[str, Any] = {
            "content_type": content_type,
            "charset": charset,
            "location": str(location).strip(),
            "size": len(payload),
        }
        if content_type.startswith(("text/", "application/xhtml", "application/xml", "application/json", "message/")):
            entry["text"] = text
        else:
            entry["base64"] = base64.b64encode(payload).decode("ascii")
        parts.append(entry)
    if not parts:
        raise ConversionFailed("MHTML message contains no MIME parts")
    subject = str(message.get("Subject") or "").strip()
    return {"subject": subject, "parts": parts}, parts


def _mhtml_main(parts: list[dict[str, Any]]) -> tuple[str, str]:
    """Return (kind, text) for the primary HTML or plain-text part."""
    for part in parts:
        if part.get("content_type") == "text/html" and "text" in part:
            return "html", str(part["text"])
    for part in parts:
        if part.get("content_type") == "text/plain" and "text" in part:
            return "text", str(part["text"])
    raise ConversionFailed("MHTML message has no HTML or plain-text part")


class MhtmlConverter(Converter):
    name = "mhtml-convert"
    sources = frozenset({"mhtml"})
    targets = frozenset({"html", "md", "txt", "json"})
    cost = 3
    note = "Extract MHTML web archives to HTML, Markdown, text or a JSON part list"
    pairs = frozenset(
        {("mhtml", "html"), ("mhtml", "md"), ("mhtml", "txt"), ("mhtml", "json")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "mhtml":
            raise ConversionFailed(f"unsupported source format: {src}")
        document, parts = _parse_mhtml(source.read_bytes())
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
            return
        kind, body = _mhtml_main(parts)
        if dst == "html":
            if kind == "html":
                _write_text(target, body)
            else:
                _write_text(
                    target,
                    "<!DOCTYPE html>\n<html><body><pre>"
                    + html.escape(body)
                    + "</pre></body></html>\n",
                )
            return
        if kind == "html":
            if dst == "md":
                _write_text(target, html_to_text(body, markdown=True))
            else:
                _write_text(target, html_to_text(body))
        else:
            _write_text(target, body if body.endswith("\n") else body + "\n")


# -- WARC ----------------------------------------------------------------

def _parse_warc(data: bytes) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    position = 0
    length = len(data)
    while position < length:
        while position < length and data[position:position + 1] in (b"\r", b"\n"):
            position += 1
        if position >= length:
            break
        if not data.startswith(b"WARC/", position):
            raise ConversionFailed("WARC record does not start with a WARC/ version line")
        line_end = data.find(b"\n", position)
        if line_end < 0:
            raise ConversionFailed("truncated WARC version line")
        version = data[position:line_end].strip().decode("ascii", "replace")
        position = line_end + 1
        headers: dict[str, str] = {}
        while True:
            line_end = data.find(b"\n", position)
            if line_end < 0:
                raise ConversionFailed("truncated WARC header block")
            line = data[position:line_end].rstrip(b"\r")
            position = line_end + 1
            if not line:
                break
            if b":" not in line:
                raise ConversionFailed(f"malformed WARC header line: {line[:80]!r}")
            key, _, value = line.partition(b":")
            headers[key.decode("ascii", "replace").strip()] = value.decode("utf-8", "replace").strip()
        content_length: int | None = None
        for key, value in headers.items():
            if key.lower() == "content-length":
                try:
                    content_length = int(value)
                except ValueError as exc:
                    raise ConversionFailed(f"invalid WARC Content-Length: {value!r}") from exc
        if content_length is None:
            raise ConversionFailed("WARC record has no Content-Length header")
        if content_length < 0 or content_length > _MAX_WARC_BODY:
            raise ConversionFailed("WARC record body length out of range")
        if position + content_length > length:
            raise ConversionFailed("WARC record body is truncated")
        body = data[position:position + content_length]
        position += content_length
        records.append(
            {
                "version": version,
                "headers": headers,
                "body_base64": base64.b64encode(body).decode("ascii"),
            }
        )
        if len(records) > _MAX_RECORDS:
            raise ConversionFailed("WARC record limit exceeded")
    if not records:
        raise ConversionFailed("WARC file contains no records")
    return records


def _warc_records_from_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if isinstance(value.get("records"), list):
            value = value["records"]
        elif "headers" in value or "body_base64" in value:
            value = [value]
        else:
            raise ConversionFailed("WARC JSON needs a record object or a list of records")
    if not isinstance(value, list):
        raise ConversionFailed("WARC JSON must be a list of records")
    records: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("WARC record must be an object")
        raw_headers = item.get("headers", {})
        if not isinstance(raw_headers, dict):
            raise ConversionFailed("WARC headers must be an object")
        headers = {str(key): "" if val is None else str(val) for key, val in raw_headers.items()}
        body_base64 = item.get("body_base64", "")
        if not isinstance(body_base64, str):
            raise ConversionFailed("WARC body_base64 must be a base64 string")
        try:
            body = base64.b64decode(body_base64.encode("ascii"), validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
            raise ConversionFailed("invalid WARC body_base64 payload") from exc
        if len(body) > _MAX_WARC_BODY:
            raise ConversionFailed("WARC record body length out of range")
        version = str(item.get("version") or "WARC/1.0").strip()
        if not version.startswith("WARC/"):
            raise ConversionFailed(f"invalid WARC version: {version!r}")
        records.append({"version": version, "headers": headers, "body": body})
    if not records:
        raise ConversionFailed("no WARC records to write")
    return records


def _write_warc(records: list[dict[str, Any]]) -> bytes:
    chunks: list[bytes] = []
    for record in records:
        body = record.get("body")
        if body is None:
            try:
                body = base64.b64decode(
                    str(record.get("body_base64", "")).encode("ascii"), validate=True
                )
            except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
                raise ConversionFailed("invalid WARC body_base64 payload") from exc
        headers = {
            key: value
            for key, value in record["headers"].items()
            if key.lower() != "content-length"
        }
        headers["Content-Length"] = str(len(body))
        lines = [record["version"]] + [f"{key}: {value}" for key, value in headers.items()]
        chunks.append(
            "\r\n".join(lines).encode("utf-8")
            + b"\r\n\r\n"
            + body
            + b"\r\n\r\n"
        )
    return b"".join(chunks)


class WarcConverter(Converter):
    name = "warc-convert"
    sources = frozenset({"warc", "json"})
    targets = frozenset({"warc", "json"})
    cost = 3
    note = "Convert WARC web archive records to/from JSON (headers and base64 bodies)"
    pairs = frozenset({("warc", "json"), ("json", "warc")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "warc":
            records = _parse_warc(source.read_bytes())
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            records = _warc_records_from_json(value)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "warc":
            target.write_bytes(_write_warc(records))
        elif dst == "json":
            serializable = [
                {
                    "version": record["version"],
                    "headers": record["headers"],
                    "body_base64": record["body_base64"]
                    if "body_base64" in record
                    else base64.b64encode(record["body"]).decode("ascii"),
                }
                for record in records
            ]
            _write_text(target, json.dumps(serializable, ensure_ascii=False, indent=2) + "\n")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- ARC (Internet Archive) ------------------------------------------------

def _parse_arc(data: bytes) -> list[dict[str, Any]]:
    """Parse ARC records: ``URL IP timestamp mime length`` header + HTTP payload."""
    records: list[dict[str, Any]] = []
    position = 0
    length = len(data)
    while position < length:
        while position < length and data[position:position + 1] in (b"\r", b"\n"):
            position += 1
        if position >= length:
            break
        line_end = data.find(b"\n", position)
        if line_end < 0:
            raise ConversionFailed("truncated ARC header line")
        header = data[position:line_end].strip().decode("utf-8", "replace")
        position = line_end + 1
        fields = header.split()
        if len(fields) < 5:
            raise ConversionFailed(f"malformed ARC header: {header[:80]!r}")
        try:
            body_length = int(fields[4])
        except ValueError as exc:
            raise ConversionFailed(f"invalid ARC length: {fields[4]!r}") from exc
        if body_length < 0 or body_length > _MAX_WARC_BODY:
            raise ConversionFailed("ARC record body length out of range")
        if position + body_length > length:
            raise ConversionFailed("ARC record body is truncated")
        body = data[position:position + body_length]
        position += body_length
        records.append({
            "url": fields[0],
            "ip": fields[1],
            "timestamp": fields[2],
            "content_type": fields[3],
            "headers": {"Content-Type": fields[3]},
            "body_base64": base64.b64encode(body).decode("ascii"),
        })
        if len(records) > _MAX_RECORDS:
            raise ConversionFailed("ARC record limit exceeded")
    if not records:
        raise ConversionFailed("ARC file contains no records")
    return records


def _arc_records_from_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = value.get("records", [value])
    if not isinstance(value, list):
        raise ConversionFailed("ARC JSON must be a list of records")
    records: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("ARC record must be an object")
        body_b64 = item.get("body_base64", "")
        if not isinstance(body_b64, str):
            raise ConversionFailed("ARC body_base64 must be a base64 string")
        try:
            body = base64.b64decode(body_b64.encode("ascii"), validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
            raise ConversionFailed("invalid ARC body_base64 payload") from exc
        records.append({
            "url": str(item.get("url", "")),
            "ip": str(item.get("ip", "0.0.0.0")),
            "timestamp": str(item.get("timestamp", "00000000000000")),
            "content_type": str(item.get("content_type", "application/http")),
            "body": body,
        })
    if not records:
        raise ConversionFailed("no ARC records to write")
    return records


def _write_arc(records: list[dict[str, Any]]) -> bytes:
    chunks: list[bytes] = []
    for record in records:
        body = record.get("body")
        if body is None:
            try:
                body = base64.b64decode(
                    str(record.get("body_base64", "")).encode("ascii"), validate=True
                )
            except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
                raise ConversionFailed("invalid ARC body_base64 payload") from exc
        header = (
            f"{record.get('url','')} {record.get('ip','0.0.0.0')} "
            f"{record.get('timestamp','00000000000000')} "
            f"{record.get('content_type','application/http')} {len(body)}"
        )
        chunks.append(header.encode("utf-8") + b"\n" + body + b"\n")
    return b"".join(chunks)


class ArcConverter(Converter):
    name = "arc-convert"
    sources = frozenset({"arc", "json"})
    targets = frozenset({"arc", "json"})
    cost = 3
    note = "Convert Internet Archive ARC records to/from JSON (headers and base64 bodies)"
    pairs = frozenset({("arc", "json"), ("json", "arc")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "arc":
            records = _parse_arc(source.read_bytes())
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            records = _arc_records_from_json(value)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "arc":
            target.write_bytes(_write_arc(records))
        elif dst == "json":
            serializable = [
                {
                    "url": record["url"],
                    "ip": record["ip"],
                    "timestamp": record["timestamp"],
                    "content_type": record["content_type"],
                    "body_base64": record["body_base64"]
                    if "body_base64" in record
                    else base64.b64encode(record["body"]).decode("ascii"),
                }
                for record in records
            ]
            _write_text(target, json.dumps(serializable, ensure_ascii=False, indent=2) + "\n")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Raw HTTP/1.x messages ------------------------------------------------

def _parse_http(text: str) -> dict[str, Any]:
    normalized = text.replace("\r\n", "\n").replace("\r", "")
    head, body = normalized.split("\n\n", 1) if "\n\n" in normalized else (normalized, "")
    lines = head.strip("\n").split("\n")
    if not lines or not lines[0].strip():
        raise ConversionFailed("empty HTTP start line")
    start = lines[0].strip()
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip()] = value.strip()
    parts = start.split()
    if start.startswith("HTTP/"):
        if len(parts) < 2 or not parts[1].isdigit():
            raise ConversionFailed(f"invalid HTTP status line: {start}")
        document: dict[str, Any] = {
            "kind": "response",
            "version": parts[0],
            "status": int(parts[1]),
            "reason": " ".join(parts[2:]),
        }
    else:
        if len(parts) < 3:
            raise ConversionFailed(f"invalid HTTP request line: {start}")
        document = {
            "kind": "request",
            "method": parts[0],
            "target": parts[1],
            "version": parts[2],
        }
    document["headers"] = headers
    document["body"] = body
    return {"format": "http", **document}


def _write_http(document: dict[str, Any]) -> bytes:
    if document.get("kind") == "response":
        start = " ".join(
            str(part)
            for part in (
                document.get("version", "HTTP/1.1"),
                document.get("status", 200),
                document.get("reason", "OK"),
            )
            if part != ""
        )
    else:
        start = " ".join(
            str(document.get(key, ""))
            for key in ("method", "target", "version")
        )
    headers = document.get("headers", {})
    if not isinstance(headers, dict):
        raise ConversionFailed("invalid HTTP headers")
    lines = [start] + [f"{key}: {value}" for key, value in headers.items()] + ["", str(document.get("body", ""))]
    return ("\r\n".join(lines)).encode("utf-8")


class HttpMessageConverter(Converter):
    name = "http-message"
    sources = frozenset({"http", "json"})
    targets = frozenset({"http", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Parse raw HTTP/1.x requests and responses to JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("http", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "http")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "http":
            document = _parse_http(_read_text(source))
        elif src == "json":
            document = _report.read_json(source, "HTTP JSON")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "http":
            target.write_bytes(_write_http(document))
        else:
            _report.write_report(target, document, dst, title="HTTP message")


for _converter in (MhtmlConverter(), WarcConverter(), ArcConverter(), HttpMessageConverter()):
    register(_converter)
