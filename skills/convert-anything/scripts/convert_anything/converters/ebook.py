"""E-book and document containers: MOBI/AZW3, Apple Mail EMLX and AbiWord ABW.

MOBI/AZW3 files are PalmDB databases whose first records hold a PalmDOC header,
a MOBI header (encoding, full name, EXTH metadata) and a PalmDOC-compressed text
stream. EMLX is Apple Mail's length-prefixed RFC 822 message. ABW is AbiWord's
XML document, optionally gzip-compressed. All three expose plain text, Markdown
and structured JSON through the standard library.
"""

from __future__ import annotations

import gzip
import html
import json
import re
import xml.etree.ElementTree as ET
from email import policy
from email.parser import BytesParser
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _html_to_text(fragment: str) -> str:
    text = re.sub(
        r"(?i)<(?:br|/p|/div|/h[1-6]|/li|/tr|/section|/article)[^>]*>",
        "\n",
        fragment,
    )
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    collapsed: list[str] = []
    for line in lines:
        if line or (collapsed and collapsed[-1]):
            collapsed.append(line)
    return "\n".join(collapsed).strip()


# -- MOBI / AZW3 ---------------------------------------------------------

def _palm_records(data: bytes) -> list[bytes]:
    if len(data) < 78:
        raise ConversionFailed("MOBI/AZW3 file is truncated")
    count = int.from_bytes(data[76:78], "big")
    if count == 0 or 78 + count * 8 > len(data):
        raise ConversionFailed("MOBI/AZW3 record table is invalid")
    offsets = [
        int.from_bytes(data[78 + index * 8:82 + index * 8], "big")
        for index in range(count)
    ]
    records: list[bytes] = []
    for index, start in enumerate(offsets):
        end = offsets[index + 1] if index + 1 < count else len(data)
        if start < 78 or start > len(data) or end > len(data) or end < start:
            raise ConversionFailed("MOBI/AZW3 record offsets are invalid")
        records.append(data[start:end])
    return records


def _palmdoc_decompress(data: bytes) -> bytes:
    out = bytearray()
    index = 0
    length = len(data)
    while index < length:
        byte = data[index]
        index += 1
        if 1 <= byte <= 8:
            out.extend(data[index:index + byte])
            index += byte
        elif byte < 0x80:
            out.append(byte)
        elif byte >= 0xC0:
            out.append(byte ^ 0x80)
        else:
            if index >= length:
                break
            pair = (byte << 8) | data[index]
            index += 1
            distance = (pair >> 3) & 0x07FF
            count = (pair & 0x07) + 3
            if distance == 0 or distance > len(out):
                raise ConversionFailed("invalid PalmDOC back-reference")
            for _ in range(count):
                out.append(out[-distance])
    return bytes(out)


def _parse_mobi(path: Path, fmt: str) -> dict[str, object]:
    records = _palm_records(path.read_bytes())
    if not records or len(records[0]) < 16:
        raise ConversionFailed("MOBI/AZW3 header record is missing")
    first = records[0]
    compression = int.from_bytes(first[0:2], "big")
    text_length = int.from_bytes(first[4:8], "big")
    text_records = int.from_bytes(first[8:10], "big")
    encryption = int.from_bytes(first[12:14], "big")
    if encryption != 0:
        raise ConversionFailed("encrypted MOBI/AZW3 files are not supported")
    if compression not in (1, 2):
        raise ConversionFailed(
            f"unsupported MOBI text compression ({compression}); "
            "only uncompressed and PalmDOC streams can be read"
        )
    if text_records <= 0 or text_records >= len(records):
        raise ConversionFailed("MOBI/AZW3 text record count is invalid")
    encoding = "cp1252"
    title = ""
    authors: list[str] = []
    if len(first) >= 24 and first[16:20] == b"MOBI":
        mobi_length = int.from_bytes(first[20:24], "big")
        if len(first) >= 32:
            codepage = int.from_bytes(first[28:32], "big")
            if codepage == 65001:
                encoding = "utf-8"
            elif codepage == 1252:
                encoding = "cp1252"
        if len(first) >= 92:
            name_offset = int.from_bytes(first[84:88], "big")
            name_length = int.from_bytes(first[88:92], "big")
            if name_offset and name_length and name_offset + name_length <= len(first):
                title = first[name_offset:name_offset + name_length].decode(
                    encoding, "replace"
                ).strip("\x00 ")
        exth_offset = 16 + mobi_length
        if (
            exth_offset + 12 <= len(first)
            and first[exth_offset:exth_offset + 4] == b"EXTH"
        ):
            count = int.from_bytes(first[exth_offset + 8:exth_offset + 12], "big")
            position = exth_offset + 12
            for _ in range(min(count, 1000)):
                if position + 8 > len(first):
                    break
                record_type = int.from_bytes(first[position:position + 4], "big")
                record_length = int.from_bytes(first[position + 4:position + 8], "big")
                if record_length < 8 or position + record_length > len(first):
                    break
                payload = first[position + 8:position + record_length]
                if record_type == 100:
                    value = payload.decode(encoding, "replace").strip("\x00 ")
                    if value:
                        authors.append(value)
                elif record_type == 503 and not title:
                    title = payload.decode(encoding, "replace").strip("\x00 ")
                position += record_length
    chunks: list[bytes] = []
    for index in range(1, text_records + 1):
        raw = records[index]
        chunks.append(_palmdoc_decompress(raw) if compression == 2 else raw)
    text_bytes = b"".join(chunks)
    if 0 < text_length <= len(text_bytes):
        text_bytes = text_bytes[:text_length]
    raw_text = text_bytes.decode(encoding, "replace").replace("\x00", "")
    text = _html_to_text(raw_text)
    if not text:
        raise ConversionFailed("MOBI/AZW3 file contains no readable text")
    return {
        "type": fmt,
        "title": title,
        "authors": authors,
        "text": text,
    }


# -- EMLX ----------------------------------------------------------------

def _parse_emlx(path: Path) -> dict[str, object]:
    raw = path.read_bytes()
    newline = raw.find(b"\n")
    if newline <= 0:
        raise ConversionFailed("EMLX file is missing its length header")
    header = raw[:newline].strip()
    if not header.isdigit():
        raise ConversionFailed("EMLX first line must be the message byte length")
    length = int(header)
    start = newline + 1
    if start >= len(raw):
        raise ConversionFailed("EMLX file contains no message body")
    message = raw[start:start + length] if 0 < length and start + length <= len(raw) else raw[start:]
    try:
        parsed = BytesParser(policy=policy.default).parsebytes(message)
    except Exception as exc:  # pragma: no cover - parser is defensive
        raise ConversionFailed(f"invalid EMLX message: {exc}") from exc
    subject = str(parsed.get("Subject", "") or "")
    sender = str(parsed.get("From", "") or "")
    to = str(parsed.get("To", "") or "")
    cc = str(parsed.get("Cc", "") or "")
    bcc = str(parsed.get("Bcc", "") or "")
    date = str(parsed.get("Date", "") or "")
    bodies: list[str] = []
    html_body = ""
    attachments: list[dict[str, object]] = []
    if parsed.is_multipart():
        for part in parsed.walk():
            disposition = part.get_content_disposition()
            if disposition == "attachment":
                payload = part.get_payload(decode=True) or b""
                attachments.append(
                    {"name": part.get_filename() or "", "size": len(payload)}
                )
                continue
            content_type = part.get_content_type()
            if content_type == "text/plain":
                try:
                    bodies.append(str(part.get_content()))
                except Exception:
                    pass
            elif content_type == "text/html":
                try:
                    html_body = str(part.get_content())
                except Exception:
                    pass
    else:
        try:
            content = str(parsed.get_content())
        except Exception:
            content = ""
        if parsed.get_content_type() == "text/html":
            html_body = content
        else:
            bodies.append(content)
    body = "\n".join(chunk.strip() for chunk in bodies if chunk.strip())
    if not body and html_body:
        body = _html_to_text(html_body)
    if not any((subject, sender, body, html_body, attachments)):
        raise ConversionFailed("EMLX file contains no readable message")
    return {
        "type": "emlx",
        "subject": subject,
        "from": sender,
        "to": to,
        "cc": cc,
        "bcc": bcc,
        "date": date,
        "body": body,
        "attachments": attachments,
    }


# -- AbiWord ABW ---------------------------------------------------------

def _parse_abw(path: Path) -> dict[str, object]:
    raw = path.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise ConversionFailed(f"invalid gzip-compressed ABW file: {exc}") from exc
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid AbiWord XML: {exc}") from exc

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    paragraphs: list[str] = []
    for element in root.iter():
        if local(element.tag) not in {"p", "h"}:
            continue
        content = "".join(element.itertext())
        content = re.sub(r"[ \t\r\f\v]+", " ", content).strip()
        if content:
            paragraphs.append(content)
    if not paragraphs:
        content = re.sub(r"[ \t\r\f\v]+", " ", "".join(root.itertext())).strip()
        if content:
            paragraphs = [content]
    if not paragraphs:
        raise ConversionFailed("AbiWord file contains no readable paragraphs")
    return {
        "type": "abw",
        "paragraphs": paragraphs,
        "text": "\n\n".join(paragraphs),
    }


# -- converters ----------------------------------------------------------

class MobiConverter(Converter):
    name = "mobi-text"
    sources = frozenset({"mobi", "azw3"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract text and metadata from MOBI and AZW3 e-books"
    pairs = frozenset(
        (source, target)
        for source in ("mobi", "azw3")
        for target in ("txt", "md", "json")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_mobi(source, src)
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "md":
            lines: list[str] = []
            if document["title"]:
                lines.extend([f"# {document['title']}", ""])
            if document["authors"]:
                lines.extend([f"*By {', '.join(document['authors'])}*", ""])
            lines.append(str(document["text"]))
            _write_text(target, "\n".join(lines).rstrip() + "\n")
        else:
            _write_text(target, str(document["text"]) + "\n")


class EmlxConverter(Converter):
    name = "emlx-text"
    sources = frozenset({"emlx"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract headers, body and attachments from Apple Mail EMLX messages"
    pairs = frozenset(
        ("emlx", target) for target in ("txt", "md", "json")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        dst = ctx.target_ext(target)
        document = _parse_emlx(source)
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "md":
            lines: list[str] = []
            if document["subject"]:
                lines.extend([f"# {document['subject']}", ""])
            for label, key in (
                ("From", "from"), ("To", "to"), ("Cc", "cc"),
                ("Bcc", "bcc"), ("Date", "date"),
            ):
                if document[key]:
                    lines.append(f"- **{label}:** {document[key]}")
            if document["attachments"]:
                names = ", ".join(
                    str(item.get("name") or "unnamed")
                    for item in document["attachments"]  # type: ignore[union-attr]
                )
                lines.append(f"- **Attachments:** {names}")
            if lines:
                lines.append("")
            lines.append(str(document["body"]))
            _write_text(target, "\n".join(lines).rstrip() + "\n")
        else:
            lines = [f"Subject: {document['subject']}", f"From: {document['from']}", f"To: {document['to']}"]
            for label, key in (("Cc", "cc"), ("Bcc", "bcc"), ("Date", "date")):
                if document[key]:
                    lines.append(f"{label}: {document[key]}")
            attachments = document["attachments"]
            if attachments:
                names = ", ".join(
                    str(item.get("name") or "unnamed")
                    for item in attachments  # type: ignore[union-attr]
                )
                lines.append(f"Attachments: {names}")
            lines.extend(["", str(document["body"])])
            _write_text(target, "\n".join(lines).rstrip() + "\n")


class AbwConverter(Converter):
    name = "abw-text"
    sources = frozenset({"abw"})
    targets = frozenset({"txt", "md", "json"})
    cost = 6
    note = "Extract paragraphs from AbiWord ABW documents"
    pairs = frozenset(
        ("abw", target) for target in ("txt", "md", "json")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        dst = ctx.target_ext(target)
        document = _parse_abw(source)
        if dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, str(document["text"]) + "\n")


for _converter in (MobiConverter(), EmlxConverter(), AbwConverter()):
    register(_converter)
