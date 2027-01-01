"""EDI, healthcare and financial-reporting interchange formats.

Covers ANSI X12 interchanges, UN/EDIFACT interchanges, HL7 v2 messages and
XBRL/iXBRL fact documents. Parsers are standard library only, input-only and
declare explicit ``pairs``; malformed input raises ConversionFailed instead of
emitting a syntactically invalid file.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_EDI_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


# ---------------------------------------------------------------------------
# ANSI X12
# ---------------------------------------------------------------------------

def _split_x12(text: str) -> list[list[str]]:
    # Strip line breaks only: the ISA segment is fixed-width and its padding
    # spaces are significant, so blanket \s+ removal would shift offsets.
    data = text.strip()
    data = re.sub(r"[\r\n]+", "", data)
    if not data.startswith("ISA"):
        raise ConversionFailed("not an X12 interchange: missing ISA segment")
    # The ISA segment is fixed-width (105 characters + terminator); the
    # segment terminator follows it and the element separator is the fourth
    # character.
    terminator = data[105] if len(data) > 105 else "~"
    segments: list[list[str]] = []
    for raw in data.split(terminator):
        raw = raw.strip()
        if raw:
            segments.append(raw.split(data[3] if len(data) > 3 else "*"))
    if len(segments) < 2:
        raise ConversionFailed("no X12 segments found")
    return segments


def _parse_x12(text: str) -> dict[str, object]:
    segments = _split_x12(text)
    isa = segments[0]
    doc: dict[str, object] = {
        "format": "X12",
        "sender_id": isa[6] if len(isa) > 6 else "",
        "receiver_id": isa[8] if len(isa) > 8 else "",
        "control_number": isa[13] if len(isa) > 13 else "",
        "segment_count": len(segments),
        "groups": [],
    }
    groups: list[dict[str, object]] = []
    transactions: list[dict[str, object]] | None = None
    current: dict[str, object] | None = None
    for seg in segments:
        tag = seg[0]
        if tag == "GS":
            transactions = []
            groups.append({
                "functional_id": seg[1] if len(seg) > 1 else "",
                "control_number": seg[6] if len(seg) > 6 else "",
                "transactions": transactions,
            })
        elif tag == "ST" and transactions is not None:
            current = {
                "type": seg[1] if len(seg) > 1 else "",
                "control_number": seg[2] if len(seg) > 2 else "",
                "segments": [],
            }
            transactions.append(current)
        elif tag in {"GE", "SE", "IEA"}:
            current = None
            continue
        elif current is not None:
            current["segments"].append("*".join(seg))  # type: ignore[union-attr]
    doc["groups"] = groups
    return doc


def _x12_rows(document: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    index = 0
    for group in document.get("groups", []) or []:
        if not isinstance(group, dict):
            continue
        for tx in group.get("transactions", []) or []:
            if not isinstance(tx, dict):
                continue
            for segment in tx.get("segments", []) or []:
                parts = str(segment).split("*")
                index += 1
                rows.append({
                    "group": group.get("functional_id", ""),
                    "transaction": tx.get("type", ""),
                    "index": index,
                    "tag": parts[0],
                    "elements": "*".join(parts[1:]),
                })
    return rows


class X12Converter(Converter):
    name = "x12-convert"
    sources = frozenset({"x12"})
    targets = _EDI_REPORTS
    cost = 3
    note = "Inspect ANSI X12 interchanges (ISA/GS/ST envelopes and segments) as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("x12", target) for target in _EDI_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_x12(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("segments",), title="X12 Interchange")


# ---------------------------------------------------------------------------
# UN/EDIFACT
# ---------------------------------------------------------------------------

def _split_edifact(text: str) -> list[list[str]]:
    data = text.strip()
    release = False
    start = 0
    if data.startswith("UNA"):
        if len(data) < 9:
            raise ConversionFailed("truncated EDIFACT UNA service string advice")
        comp, unrelease, _dec, _esc, seg_term = data[3], data[4], data[5], data[6], data[8]
        data = data[9:].lstrip()
        release = unrelease == "?"
        terminator = seg_term
        component = comp
    else:
        if not data.startswith("UNB"):
            raise ConversionFailed("not an EDIFACT interchange: missing UNB segment")
        terminator = "'"
        component = "+"
        release = True
    elements: list[str] = []
    current = []
    buf = ""
    for char in data:
        if release and char == "?":
            buf += char
            release = False
            continue
        release = False
        if char == "?":
            release = True
            continue
        if char == component:
            current.append(buf)
            buf = ""
            continue
        if char == terminator:
            current.append(buf)
            elements.append("+".join(current))
            current = []
            buf = ""
            continue
        buf += char
    if buf or current:
        current.append(buf)
        elements.append("+".join(current))
    segments = [element.split("+") for element in elements if element]
    if not segments:
        raise ConversionFailed("no EDIFACT segments found")
    return segments


def _parse_edifact(text: str) -> dict[str, object]:
    segments = _split_edifact(text)
    unb = segments[0]
    doc: dict[str, object] = {
        "format": "EDIFACT",
        "sender": unb[2].split(":")[0] if len(unb) > 2 else "",
        "recipient": unb[3].split(":")[0] if len(unb) > 3 else "",
        "control_reference": unb[5] if len(unb) > 5 else "",
        "segment_count": len(segments),
        "messages": [],
    }
    messages: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for seg in segments:
        tag = seg[0]
        if tag == "UNH":
            current = {
                "type": seg[2].split(":")[0] if len(seg) > 2 and ":" in seg[2] else "",
                "reference": seg[1] if len(seg) > 1 else "",
                "segments": [],
            }
            messages.append(current)
        elif tag == "UNT":
            current = None
        elif current is not None:
            current["segments"].append("+".join(seg))  # type: ignore[union-attr]
    doc["messages"] = messages
    return doc


def _edifact_rows(document: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    index = 0
    for message in document.get("messages", []) or []:
        if not isinstance(message, dict):
            continue
        for segment in message.get("segments", []) or []:
            parts = str(segment).split("+")
            index += 1
            rows.append({
                "message": message.get("reference", ""),
                "index": index,
                "tag": parts[0],
                "elements": "+".join(parts[1:]),
            })
    return rows


class EdifactConverter(Converter):
    name = "edifact-convert"
    sources = frozenset({"edifact"})
    targets = _EDI_REPORTS
    cost = 3
    note = "Inspect UN/EDIFACT interchanges (UNB/UNH envelopes and segments) as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("edifact", target) for target in _EDI_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_edifact(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("segments",), title="EDIFACT Interchange")


# ---------------------------------------------------------------------------
# HL7 v2
# ---------------------------------------------------------------------------

def _parse_hl7(text: str) -> dict[str, object]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith("MSH"):
        raise ConversionFailed("not an HL7 v2 message: missing MSH segment")
    segments: list[dict[str, object]] = []
    msh_fields: list[str] = []
    for line in lines:
        fields = line.split("|")
        if line.startswith("MSH"):
            msh_fields = fields
            segments.append({"tag": "MSH", "fields": fields[1:]})
        else:
            segments.append({"tag": fields[0], "fields": fields[1:]})
    doc: dict[str, object] = {
        "format": "HL7",
        "version": msh_fields[11] if len(msh_fields) > 11 else "",
        "message_type": msh_fields[8] if len(msh_fields) > 8 else "",
        "sending_application": msh_fields[2] if len(msh_fields) > 2 else "",
        "receiving_application": msh_fields[4] if len(msh_fields) > 4 else "",
        "segment_count": len(segments),
        "segments": segments,
    }
    return doc


def _hl7_rows(document: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, segment in enumerate(document.get("segments", []) or [], 1):
        if not isinstance(segment, dict):
            continue
        fields = segment.get("fields", [])
        rows.append({
            "index": index,
            "segment": segment.get("tag", ""),
            "fields": "|".join(str(field) for field in fields),
        })
    return rows


class Hl7Converter(Converter):
    name = "hl7-convert"
    sources = frozenset({"hl7"})
    targets = _EDI_REPORTS
    cost = 3
    note = "Inspect HL7 v2 pipe-delimited messages as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("hl7", target) for target in _EDI_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_hl7(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("segments",), title="HL7 Message")


# ---------------------------------------------------------------------------
# XBRL / iXBRL
# ---------------------------------------------------------------------------

def _xbrl_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_xbrl(text: str) -> dict[str, object]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid XBRL XML: {exc}") from exc

    contexts: dict[str, dict[str, str]] = {}
    for element in root.iter():
        tag = _xbrl_local(element.tag)
        if tag == "context":
            cid = element.get("id", "")
            entity = element.find(".//{*}identifier")
            start = element.find(".//{*}startDate")
            end = element.find(".//{*}endDate")
            instant = element.find(".//{*}instant")
            contexts[cid] = {
                "entity": (entity.text or "").strip() if entity is not None else "",
                "start": (start.text or "").strip() if start is not None else "",
                "end": (end.text or "").strip() if end is not None else "",
                "instant": (instant.text or "").strip() if instant is not None else "",
            }

    facts: list[dict[str, object]] = []
    for element in root.iter():
        tag = _xbrl_local(element.tag)
        if tag in {"context", "period", "entity", "identifier", "startDate", "endDate", "instant", "unit", "measure", "scenario"}:
            continue
        if element.tag.startswith("{") and "xbrli" in element.tag:
            continue
        if element.tag.startswith("{") and "xhtml" in element.tag:
            continue
        text_value = "".join(element.itertext()).strip()
        if not text_value and not element.attrib:
            continue
        facts.append({
            "name": tag,
            "value": text_value,
            "context": element.get("contextRef", element.get("contextref", "")),
            "unit": element.get("unitRef", element.get("unitref", "")),
            "decimals": element.get("decimals", element.get("scale", "")),
            "sign": element.get("sign", ""),
        })
    if not facts:
        raise ConversionFailed("no XBRL facts found")
    return {
        "format": "XBRL",
        "facts": facts,
        "contexts": [
            {"id": cid, **values}
            for cid, values in contexts.items()
        ],
    }


class XbrlConverter(Converter):
    name = "xbrl-convert"
    sources = frozenset({"xbrl"})
    targets = _EDI_REPORTS
    cost = 3
    note = "Extract XBRL/iXBRL facts and contexts as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("xbrl", target) for target in _EDI_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_xbrl(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("facts",), title="XBRL Facts")


register(X12Converter())
register(EdifactConverter())
register(Hl7Converter())
register(XbrlConverter())
