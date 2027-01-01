"""Telemetry, log and network capture formats.

Covers Prometheus exposition text, logfmt and LTSV key/value logs, StatsD and
Graphite metrics, InfluxDB line protocol, ArcSight CEF events, classic PCAP
and PCAPNG captures. Structured formats convert to/from JSON, CSV and TSV
while keeping names, labels, values and timestamps. Packet captures are
decoded into packet summary rows (Ethernet/raw IP, IPv4/IPv6, TCP/UDP/ICMP and
ARP). Standard library only; explicit ``pairs`` declare every direction.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_ROWS = 500_000

_METRIC_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_METRIC_PREFIX = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*")
_LABEL_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_LABEL_PREFIX = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_PROM_TYPES = {"counter", "gauge", "histogram", "summary", "untyped"}
_PCAP_MAGIC = {
    b"\xd4\xc3\xb2\xa1": ("<", 1_000_000),
    b"\xa1\xb2\xc3\xd4": (">", 1_000_000),
    b"\x4d\x3c\xb2\xa1": ("<", 1_000_000_000),
    b"\xa1\xb2\x3c\x4d": (">", 1_000_000_000),
}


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


# -- Prometheus text exposition ------------------------------------------

def _parse_label_block(text: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    index = 0
    length = len(text)
    while index < length:
        while index < length and text[index] in " \t":
            index += 1
        if index >= length:
            break
        match = _LABEL_PREFIX.match(text, index)
        if not match:
            raise ConversionFailed(f"invalid Prometheus label near: {text[index:index + 24]!r}")
        name = match.group(0)
        index = match.end()
        while index < length and text[index] in " \t":
            index += 1
        if index >= length or text[index] != "=":
            raise ConversionFailed(f"Prometheus label {name!r} is missing '='")
        index += 1
        while index < length and text[index] in " \t":
            index += 1
        if index >= length or text[index] != '"':
            raise ConversionFailed(f"Prometheus label {name!r} value must be quoted")
        index += 1
        chunks: list[str] = []
        closed = False
        while index < length:
            char = text[index]
            if char == "\\" and index + 1 < length:
                nxt = text[index + 1]
                if nxt == "n":
                    chunks.append("\n")
                elif nxt in {'"', "\\"}:
                    chunks.append(nxt)
                else:
                    chunks.append("\\" + nxt)
                index += 2
                continue
            if char == '"':
                index += 1
                closed = True
                break
            chunks.append(char)
            index += 1
        if not closed:
            raise ConversionFailed("unterminated Prometheus label value")
        labels[name] = "".join(chunks)
        while index < length and text[index] in " \t":
            index += 1
        if index < length:
            if text[index] != ",":
                raise ConversionFailed(f"unexpected character after Prometheus label: {text[index]!r}")
            index += 1
    return labels


def _find_label_end(line: str, start: int) -> int:
    index = start + 1
    in_quote = False
    while index < len(line):
        char = line[index]
        if in_quote:
            if char == "\\" and index + 1 < len(line):
                index += 2
                continue
            if char == '"':
                in_quote = False
        elif char == '"':
            in_quote = True
        elif char == "}":
            return index
        index += 1
    raise ConversionFailed("unterminated Prometheus label block")


def _parse_prom_value(token: str) -> object:
    if token in {"NaN", "nan"}:
        return "NaN"
    if token in {"+Inf", "Inf", "+inf", "inf"}:
        return "+Inf"
    if token in {"-Inf", "-inf"}:
        return "-Inf"
    try:
        value = float(token)
    except ValueError as exc:
        raise ConversionFailed(f"invalid Prometheus sample value: {token!r}") from exc
    return value


def _parse_prometheus(text: str) -> list[dict[str, object]]:
    metadata: dict[str, dict[str, str]] = {}
    samples: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            match = re.match(r"^#\s+(HELP|TYPE)\s+(\S+)(?:\s+(.*))?$", line)
            if match:
                kind = match.group(1).lower()
                name = match.group(2)
                metadata.setdefault(name, {})[kind] = (match.group(3) or "").strip()
            continue
        match = _METRIC_PREFIX.match(line)
        if not match:
            raise ConversionFailed(f"invalid Prometheus sample line: {line!r}")
        name = match.group(0)
        index = match.end()
        labels: dict[str, str] = {}
        if index < len(line) and line[index] == "{":
            end = _find_label_end(line, index)
            labels = _parse_label_block(line[index + 1:end])
            index = end + 1
        rest = line[index:].strip()
        if not rest:
            raise ConversionFailed(f"Prometheus sample {name!r} has no value")
        parts = rest.split()
        if len(parts) > 2:
            raise ConversionFailed(f"unexpected trailing tokens in Prometheus sample: {line!r}")
        value = _parse_prom_value(parts[0])
        timestamp: object = ""
        if len(parts) == 2:
            try:
                timestamp = int(parts[1])
            except ValueError as exc:
                raise ConversionFailed(f"invalid Prometheus timestamp: {parts[1]!r}") from exc
        meta = metadata.get(name, {})
        samples.append({
            "name": name,
            "labels": labels,
            "value": value,
            "timestamp": timestamp,
            "type": meta.get("type", ""),
            "help": meta.get("help", ""),
        })
        if len(samples) > _MAX_ROWS:
            raise ConversionFailed("Prometheus sample limit exceeded")
    if not samples:
        raise ConversionFailed("no Prometheus samples found")
    return samples


def _prom_samples(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if "samples" in value or "metrics" in value or "rows" in value or "items" in value:
            for key in ("samples", "metrics", "rows", "items"):
                if isinstance(value.get(key), list):
                    value = value[key]
                    break
            else:
                raise ConversionFailed("Prometheus JSON container has no sample list")
        elif "name" in value:
            value = [value]
        else:
            raise ConversionFailed("Prometheus JSON must be a list of samples")
    if not isinstance(value, list):
        raise ConversionFailed("Prometheus JSON must be a list of samples")
    samples: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("Prometheus sample must be an object")
        name = _stringify(item.get("name", "")).strip()
        if not _METRIC_NAME.match(name):
            raise ConversionFailed(f"invalid Prometheus metric name: {name!r}")
        raw_labels = item.get("labels", {})
        if isinstance(raw_labels, str):
            text = raw_labels.strip()
            if text:
                try:
                    raw_labels = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed(f"invalid Prometheus labels JSON: {exc}") from exc
            else:
                raw_labels = {}
        if not isinstance(raw_labels, dict):
            raise ConversionFailed("Prometheus labels must be an object")
        labels: dict[str, str] = {}
        for key, label_value in raw_labels.items():
            if not _LABEL_NAME.match(str(key)):
                raise ConversionFailed(f"invalid Prometheus label name: {key!r}")
            labels[str(key)] = _stringify(label_value)
        value_obj = item.get("value", "")
        if isinstance(value_obj, str):
            token = value_obj.strip()
            if token in {"NaN", "+Inf", "-Inf"}:
                value_out: object = token
            else:
                value_out = _parse_prom_value(token)
        elif isinstance(value_obj, (int, float)) and not isinstance(value_obj, bool):
            value_out = float(value_obj)
        else:
            raise ConversionFailed(f"invalid Prometheus sample value: {value_obj!r}")
        timestamp_raw = item.get("timestamp", "")
        timestamp: object = ""
        if timestamp_raw not in (None, ""):
            try:
                timestamp = int(timestamp_raw)
            except (ValueError, TypeError) as exc:
                raise ConversionFailed(f"invalid Prometheus timestamp: {timestamp_raw!r}") from exc
        sample_type = _stringify(item.get("type", "")).strip().lower()
        if sample_type and sample_type not in _PROM_TYPES:
            raise ConversionFailed(f"invalid Prometheus metric type: {sample_type!r}")
        samples.append({
            "name": name,
            "labels": labels,
            "value": value_out,
            "timestamp": timestamp,
            "type": sample_type,
            "help": _stringify(item.get("help", "")).strip(),
        })
    if not samples:
        raise ConversionFailed("no Prometheus samples to write")
    return samples


def _format_prom_value(value: object) -> str:
    if isinstance(value, str):
        token = value.strip()
        if token in {"NaN", "+Inf", "-Inf"}:
            return token
        try:
            number = float(token)
        except ValueError as exc:
            raise ConversionFailed(f"invalid Prometheus value: {value!r}") from exc
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        raise ConversionFailed(f"invalid Prometheus value: {value!r}")
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "+Inf" if number > 0 else "-Inf"
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    return format(number, ".15g")


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _write_prometheus(samples: list[dict[str, object]]) -> str:
    lines: list[str] = []
    announced: set[str] = set()
    for sample in samples:
        name = str(sample["name"])
        if name not in announced:
            announced.add(name)
            help_text = str(sample.get("help", "") or "")
            if help_text:
                lines.append(f"# HELP {name} {help_text}")
            sample_type = str(sample.get("type", "") or "")
            if sample_type:
                lines.append(f"# TYPE {name} {sample_type}")
        labels = sample.get("labels", {})
        if not isinstance(labels, dict):
            raise ConversionFailed("Prometheus labels must be an object")
        if labels:
            rendered = ",".join(
                f'{key}="{_escape_prom_label(_stringify(value))}"'
                for key, value in labels.items()
            )
            head = f"{name}{{{rendered}}}"
        else:
            head = name
        value = _format_prom_value(sample.get("value", ""))
        timestamp = sample.get("timestamp", "")
        if timestamp not in (None, ""):
            head = f"{head} {value} {timestamp}"
        else:
            head = f"{head} {value}"
        lines.append(head)
    if not lines:
        raise ConversionFailed("no Prometheus samples to write")
    return "\n".join(lines) + "\n"


class PrometheusConverter(Converter):
    name = "prometheus-convert"
    sources = frozenset({"prometheus", "json", "csv", "tsv"})
    targets = frozenset({"prometheus", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Prometheus text metrics to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("prometheus", "json", "csv", "tsv")
        for target in ("prometheus", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "prometheus":
            samples = _parse_prometheus(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            samples = _prom_samples(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            samples = _prom_samples(rows)
        if dst == "prometheus":
            _write_text(target, _write_prometheus(samples))
        elif dst == "json":
            _write_text(target, json.dumps(samples, ensure_ascii=False, indent=2) + "\n")
        else:
            rows = [
                {
                    "name": sample["name"],
                    "labels": sample.get("labels", {}),
                    "value": sample.get("value", ""),
                    "timestamp": sample.get("timestamp", ""),
                    "type": sample.get("type", ""),
                    "help": sample.get("help", ""),
                }
                for sample in samples
            ]
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- classic PCAP --------------------------------------------------------

def _ip_text(version: int, raw: bytes) -> str:
    try:
        if version == 4:
            return str(ipaddress.IPv4Address(raw))
        return str(ipaddress.IPv6Address(raw))
    except ValueError:
        return raw.hex()


def _decode_transport(
    protocol: str,
    packet: bytes,
    offset: int,
    end: int,
) -> dict[str, object]:
    result: dict[str, object] = {
        "protocol": protocol,
        "src_port": "",
        "dst_port": "",
    }
    if protocol in {"TCP", "UDP"} and end - offset >= 4:
        result["src_port"] = struct.unpack_from(">H", packet, offset)[0]
        result["dst_port"] = struct.unpack_from(">H", packet, offset + 2)[0]
    return result


def _decode_ip(packet: bytes, offset: int, version: int) -> dict[str, object]:
    if version == 4:
        if len(packet) - offset < 20:
            return {"protocol": "IPv4", "src": "", "dst": "", "src_port": "", "dst_port": "", "payload_len": 0}
        ihl = (packet[offset] & 0x0F) * 4
        if ihl < 20 or offset + ihl > len(packet):
            raise ConversionFailed("invalid IPv4 header length in PCAP packet")
        total_length = struct.unpack_from(">H", packet, offset + 2)[0]
        proto = packet[offset + 9]
        src = _ip_text(4, packet[offset + 12:offset + 16])
        dst = _ip_text(4, packet[offset + 16:offset + 20])
        payload_offset = offset + ihl
        packet_end = min(len(packet), offset + total_length) if total_length >= ihl else len(packet)
        payload_len = max(0, packet_end - payload_offset)
        names = {6: "TCP", 17: "UDP", 1: "ICMP", 58: "ICMPv6"}
        protocol = names.get(proto, f"IPv4-{proto}")
    else:
        if len(packet) - offset < 40:
            return {"protocol": "IPv6", "src": "", "dst": "", "src_port": "", "dst_port": "", "payload_len": 0}
        payload_field = struct.unpack_from(">H", packet, offset + 4)[0]
        next_header = packet[offset + 6]
        src = _ip_text(6, packet[offset + 8:offset + 24])
        dst = _ip_text(6, packet[offset + 24:offset + 40])
        payload_offset = offset + 40
        packet_end = min(len(packet), payload_offset + payload_field) if payload_field else len(packet)
        payload_len = max(0, packet_end - payload_offset)
        names = {6: "TCP", 17: "UDP", 58: "ICMPv6", 1: "ICMP"}
        protocol = names.get(next_header, f"IPv6-{next_header}")
    transport = _decode_transport(protocol, packet, payload_offset, payload_offset + payload_len)
    result: dict[str, object] = {
        "protocol": transport["protocol"],
        "src": src,
        "dst": dst,
        "src_port": transport["src_port"],
        "dst_port": transport["dst_port"],
        "payload_len": payload_len,
    }
    return result


def _decode_packet(packet: bytes, linktype: int) -> dict[str, object]:
    empty: dict[str, object] = {
        "protocol": "unknown",
        "src": "",
        "dst": "",
        "src_port": "",
        "dst_port": "",
        "payload_len": 0,
    }
    if linktype == 1:
        if len(packet) < 14:
            return empty
        ethertype = struct.unpack_from(">H", packet, 12)[0]
        offset = 14
        while ethertype in {0x8100, 0x88A8} and len(packet) >= offset + 4:
            ethertype = struct.unpack_from(">H", packet, offset + 2)[0]
            offset += 4
        if ethertype == 0x0800:
            return _decode_ip(packet, offset, 4)
        if ethertype == 0x86DD:
            return _decode_ip(packet, offset, 6)
        if ethertype == 0x0806 and len(packet) >= offset + 28:
            sender_ip = _ip_text(4, packet[offset + 14:offset + 18])
            target_ip = _ip_text(4, packet[offset + 24:offset + 28])
            return {
                "protocol": "ARP",
                "src": sender_ip,
                "dst": target_ip,
                "src_port": "",
                "dst_port": "",
                "payload_len": 0,
            }
        return {**empty, "protocol": f"ethertype-0x{ethertype:04x}"}
    if linktype in {101, 228, 229}:
        if not packet:
            return empty
        version = packet[0] >> 4
        if version == 4:
            return _decode_ip(packet, 0, 4)
        if version == 6:
            return _decode_ip(packet, 0, 6)
        return empty
    return empty


def _parse_pcap(data: bytes) -> list[dict[str, object]]:
    if len(data) < 24:
        raise ConversionFailed("truncated PCAP global header")
    magic = data[:4]
    if magic not in _PCAP_MAGIC:
        raise ConversionFailed("not a classic libpcap file")
    endian, fraction = _PCAP_MAGIC[magic]
    _major, _minor, _thiszone, _sigfigs, _snaplen, linktype = struct.unpack(
        endian + "HHiIII", data[4:24]
    )
    rows: list[dict[str, object]] = []
    position = 24
    while position < len(data):
        if position + 16 > len(data):
            raise ConversionFailed("truncated PCAP packet header")
        ts_sec, ts_frac, incl_len, orig_len = struct.unpack(
            endian + "IIII", data[position:position + 16]
        )
        position += 16
        if position + incl_len > len(data):
            raise ConversionFailed("truncated PCAP packet data")
        packet = data[position:position + incl_len]
        position += incl_len
        decoded = _decode_packet(packet, linktype)
        rows.append({
            "number": len(rows) + 1,
            "timestamp": round(ts_sec + ts_frac / fraction, 6),
            "ts_sec": ts_sec,
            "ts_usec": ts_frac,
            "incl_len": incl_len,
            "orig_len": orig_len,
            **decoded,
        })
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("PCAP packet limit exceeded")
    if not rows:
        raise ConversionFailed("PCAP capture contains no packets")
    return rows


class PcapConverter(Converter):
    name = "pcap-convert"
    sources = frozenset({"pcap"})
    targets = frozenset({"json", "csv", "tsv"})
    cost = 4
    note = "Inspect classic libpcap captures as JSON, CSV or TSV packet summaries"
    pairs = frozenset({("pcap", "json"), ("pcap", "csv"), ("pcap", "tsv")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "pcap":
            raise ConversionFailed(f"unsupported source format: {src}")
        rows = _parse_pcap(source.read_bytes())
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- logfmt --------------------------------------------------------------

def _as_rows(value: object, keys: tuple[str, ...] = ("rows", "records", "items", "points")) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in keys:
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    raise ConversionFailed("expected a list of records")


def _parse_logfmt_quoted(line: str, position: int) -> tuple[str, int]:
    position += 1
    chunks: list[str] = []
    while position < len(line):
        char = line[position]
        if char == '"':
            return "".join(chunks), position + 1
        if char == "\\" and position + 1 < len(line):
            nxt = line[position + 1]
            chunks.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt))
            position += 2
        else:
            chunks.append(char)
            position += 1
    raise ConversionFailed("unterminated quoted value in logfmt line")


def _parse_logfmt(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        row: dict[str, object] = {}
        position = 0
        length = len(line)
        while position < length:
            while position < length and line[position].isspace():
                position += 1
            if position >= length:
                break
            start = position
            while position < length and not line[position].isspace() and line[position] != "=":
                position += 1
            key = line[start:position]
            if not key:
                raise ConversionFailed(f"invalid logfmt key in line: {raw!r}")
            if position < length and line[position] == "=":
                position += 1
                if position < length and line[position] == '"':
                    value, position = _parse_logfmt_quoted(line, position)
                else:
                    value_start = position
                    while position < length and not line[position].isspace():
                        position += 1
                    value = line[value_start:position]
                row[key] = value
            else:
                row[key] = ""
        if not row:
            raise ConversionFailed("empty logfmt line")
        rows.append(row)
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("logfmt row limit exceeded")
    if not rows:
        raise ConversionFailed("no logfmt rows found")
    return rows


def _logfmt_value(value: object) -> str:
    text = _stringify(value)
    if text == "" or any(char.isspace() or char in '"=' for char in text):
        escaped = (
            text.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    return text


def _write_logfmt(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ConversionFailed("logfmt row must be an object")
        pairs: list[str] = []
        for key, value in row.items():
            name = str(key)
            if not name or any(char.isspace() or char in '="' for char in name):
                raise ConversionFailed(f"invalid logfmt key: {name!r}")
            pairs.append(f"{name}={_logfmt_value(value)}")
        if not pairs:
            continue
        lines.append(" ".join(pairs))
    if not lines:
        raise ConversionFailed("no logfmt rows to write")
    return "\n".join(lines) + "\n"


class LogfmtConverter(Converter):
    name = "logfmt-convert"
    sources = frozenset({"logfmt", "json", "csv", "tsv"})
    targets = frozenset({"logfmt", "json", "csv", "tsv"})
    cost = 3
    note = "Convert logfmt key=value logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("logfmt", "json", "csv", "tsv")
        for target in ("logfmt", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "logfmt":
            rows = _parse_logfmt(_read_text(source))
        elif src == "json":
            try:
                rows = _as_rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raw_rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            rows = [
                {key: value for key, value in row.items() if value != ""}
                for row in raw_rows
            ]
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
        elif dst == "logfmt":
            _write_text(target, _write_logfmt(rows))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- InfluxDB line protocol ----------------------------------------------

def _influx_split(text: str, separators: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    in_quote = False
    escape = False
    for char in text:
        if escape:
            current.append(char)
            escape = False
            continue
        if char == "\\":
            current.append(char)
            escape = True
            continue
        if char == '"':
            in_quote = not in_quote
            current.append(char)
            continue
        if not in_quote and char in separators:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return parts


def _influx_segments(line: str) -> list[str]:
    segments: list[str] = []
    current: list[str] = []
    in_quote = False
    escape = False
    for char in line:
        if escape:
            current.append(char)
            escape = False
            continue
        if char == "\\":
            current.append(char)
            escape = True
            continue
        if char == '"':
            in_quote = not in_quote
            current.append(char)
            continue
        if char == " " and not in_quote:
            if current:
                segments.append("".join(current))
                current = []
            continue
        current.append(char)
    if current:
        segments.append("".join(current))
    return segments


def _influx_unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda match: match.group(1), text)


def _influx_split_pair(text: str) -> tuple[str, str]:
    escape = False
    for index, char in enumerate(text):
        if escape:
            escape = False
            continue
        if char == "\\":
            escape = True
            continue
        if char == "=":
            return text[:index], text[index + 1:]
    raise ConversionFailed(f"InfluxDB token is missing '=': {text!r}")


def _influx_parse_field_value(raw: str) -> object:
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return re.sub(
            r"\\(.)",
            lambda match: {"n": "\n", "t": "\t", "r": "\r"}.get(match.group(1), match.group(1)),
            raw[1:-1],
        )
    lowered = raw.lower()
    if lowered in {"t", "true"}:
        return True
    if lowered in {"f", "false"}:
        return False
    if re.fullmatch(r"[-+]?\d+i", raw):
        return int(raw[:-1])
    if re.fullmatch(r"\d+u", raw):
        return int(raw[:-1])
    try:
        return float(raw)
    except ValueError as exc:
        raise ConversionFailed(f"invalid InfluxDB field value: {raw!r}") from exc


def _parse_influx(text: str) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        segments = _influx_segments(line)
        if len(segments) < 2 or len(segments) > 3:
            raise ConversionFailed(f"invalid InfluxDB line protocol line: {line!r}")
        head = _influx_split(segments[0], ",")
        measurement = _influx_unescape(head[0]).strip()
        if not measurement:
            raise ConversionFailed("InfluxDB point is missing a measurement name")
        tags: dict[str, str] = {}
        for token in head[1:]:
            key, value = _influx_split_pair(token)
            key = _influx_unescape(key).strip()
            value = _influx_unescape(value).strip()
            if not key or not value:
                raise ConversionFailed(f"invalid InfluxDB tag: {token!r}")
            tags[key] = value
        fields: dict[str, object] = {}
        for token in _influx_split(segments[1], ","):
            if not token:
                continue
            key, value = _influx_split_pair(token)
            key = _influx_unescape(key).strip()
            if not key:
                raise ConversionFailed(f"invalid InfluxDB field key: {token!r}")
            fields[key] = _influx_parse_field_value(value)
        if not fields:
            raise ConversionFailed("InfluxDB point has no fields")
        timestamp: int | None = None
        if len(segments) == 3:
            try:
                timestamp = int(segments[2])
            except ValueError as exc:
                raise ConversionFailed(f"invalid InfluxDB timestamp: {segments[2]!r}") from exc
        points.append(
            {"measurement": measurement, "tags": tags, "fields": fields, "timestamp": timestamp}
        )
        if len(points) > _MAX_ROWS:
            raise ConversionFailed("InfluxDB point limit exceeded")
    if not points:
        raise ConversionFailed("no InfluxDB points found")
    return points


def _influx_coerce_csv(raw: str) -> object:
    if raw == "":
        return ""
    if raw.lower() in {"true", "false"}:
        return raw.lower() == "true"
    if re.fullmatch(r"[-+]?\d+", raw):
        return int(raw)
    if re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", raw):
        return float(raw)
    return raw


def _influx_points_from_value(value: object) -> list[dict[str, object]]:
    raw_points = _as_rows(value, ("points", "rows", "items", "records"))
    points: list[dict[str, object]] = []
    for item in raw_points:
        if not isinstance(item, dict):
            raise ConversionFailed("InfluxDB point must be an object")
        measurement = _stringify(item.get("measurement", item.get("measure", ""))).strip()
        if not measurement:
            raise ConversionFailed("InfluxDB point requires a measurement")
        raw_tags = item.get("tags", {})
        if not isinstance(raw_tags, dict):
            raise ConversionFailed("InfluxDB tags must be an object")
        tags = {str(key): _stringify(value) for key, value in raw_tags.items()}
        raw_fields = item.get("fields", {})
        if not isinstance(raw_fields, dict):
            raise ConversionFailed("InfluxDB fields must be an object")
        fields: dict[str, object] = {}
        for key, value in raw_fields.items():
            if isinstance(value, bool):
                fields[str(key)] = value
            elif isinstance(value, (int, float)):
                if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
                    raise ConversionFailed("InfluxDB fields cannot store NaN or Infinity")
                fields[str(key)] = value
            elif value is None:
                raise ConversionFailed("InfluxDB field values cannot be null")
            else:
                fields[str(key)] = str(value)
        if not fields:
            raise ConversionFailed("InfluxDB point has no fields")
        raw_timestamp = item.get("timestamp")
        timestamp: int | None = None
        if raw_timestamp not in (None, ""):
            timestamp_text = str(raw_timestamp).strip()
            try:
                timestamp = int(timestamp_text)
            except ValueError:
                try:
                    timestamp = int(float(timestamp_text))
                except ValueError as exc:
                    raise ConversionFailed(f"invalid InfluxDB timestamp: {raw_timestamp!r}") from exc
        points.append({"measurement": measurement, "tags": tags, "fields": fields, "timestamp": timestamp})
    if not points:
        raise ConversionFailed("no InfluxDB points to write")
    return points


def _influx_points_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    for row in rows:
        measurement = _stringify(row.get("measurement", "")).strip()
        if not measurement:
            continue
        tags: dict[str, str] = {}
        fields: dict[str, object] = {}
        for key, value in row.items():
            if key.startswith("tag:"):
                text_value = _stringify(value)
                if text_value != "":
                    tags[key[4:]] = text_value
            elif key.startswith("field:"):
                text_value = _stringify(value)
                if text_value != "":
                    fields[key[6:]] = _influx_coerce_csv(text_value)
        raw_timestamp = _stringify(row.get("timestamp", "")).strip()
        timestamp: int | None = None
        if raw_timestamp:
            try:
                timestamp = int(raw_timestamp)
            except ValueError:
                try:
                    timestamp = int(float(raw_timestamp))
                except ValueError as exc:
                    raise ConversionFailed(f"invalid InfluxDB timestamp: {raw_timestamp!r}") from exc
        if not fields:
            raise ConversionFailed("InfluxDB row has no field: columns")
        points.append({"measurement": measurement, "tags": tags, "fields": fields, "timestamp": timestamp})
    if not points:
        raise ConversionFailed("no InfluxDB rows found")
    return points


def _influx_rows(points: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for point in points:
        row: dict[str, object] = {"measurement": point["measurement"]}
        tags = point.get("tags", {})
        if isinstance(tags, dict):
            for key, value in tags.items():
                row[f"tag:{key}"] = value
        fields = point.get("fields", {})
        if isinstance(fields, dict):
            for key, value in fields.items():
                row[f"field:{key}"] = value
        row["timestamp"] = "" if point.get("timestamp") is None else point["timestamp"]
        rows.append(row)
    return rows


def _influx_escape(text: str) -> str:
    output: list[str] = []
    for char in text:
        if char in ", =\\":
            output.append("\\" + char)
        else:
            output.append(char)
    return "".join(output)


def _influx_field_token(key: str, value: object) -> str:
    name = _influx_escape(key)
    if isinstance(value, bool):
        rendered = "true" if value else "false"
    elif isinstance(value, int):
        rendered = f"{value}i"
    elif isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ConversionFailed("InfluxDB fields cannot store NaN or Infinity")
        rendered = repr(value)
    else:
        escaped = (
            str(value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\t", "\\t")
        )
        rendered = f'"{escaped}"'
    return f"{name}={rendered}"


def _write_influx(points: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for point in points:
        measurement = _influx_escape(str(point["measurement"]))
        tags = point.get("tags", {})
        head = measurement
        if isinstance(tags, dict):
            for key, value in tags.items():
                head += f",{_influx_escape(str(key))}={_influx_escape(str(value))}"
        fields = point.get("fields", {})
        if not isinstance(fields, dict) or not fields:
            raise ConversionFailed("InfluxDB point has no fields")
        field_text = ",".join(_influx_field_token(str(key), value) for key, value in fields.items())
        line = f"{head} {field_text}"
        timestamp = point.get("timestamp")
        if timestamp is not None:
            line += f" {int(timestamp)}"
        lines.append(line)
    if not lines:
        raise ConversionFailed("no InfluxDB points to write")
    return "\n".join(lines) + "\n"


class InfluxConverter(Converter):
    name = "influx-convert"
    sources = frozenset({"influx", "json", "csv", "tsv"})
    targets = frozenset({"influx", "json", "csv", "tsv"})
    cost = 3
    note = "Convert InfluxDB line protocol points to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("influx", "json", "csv", "tsv")
        for target in ("influx", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "influx":
            points = _parse_influx(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            points = _influx_points_from_value(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            points = _influx_points_from_rows(rows)
        if dst == "influx":
            _write_text(target, _write_influx(points))
        elif dst == "json":
            _write_text(target, json.dumps(points, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_influx_rows(points), "\t" if dst == "tsv" else ","))


# -- StatsD line protocol ------------------------------------------------

_STATSD_TYPES = {"c", "g", "ms", "h", "s"}


def _trim_number(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return format(value, ".15g")


def _statsd_value(value: object) -> object:
    if isinstance(value, bool):
        raise ConversionFailed("StatsD values cannot be boolean")
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    try:
        number = float(text)
    except ValueError as exc:
        raise ConversionFailed(f"invalid StatsD value: {value!r}") from exc
    if number.is_integer() and "." not in text and "e" not in text.lower():
        return int(number)
    return number


def _parse_statsd(text: str) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 2:
            raise ConversionFailed(f"invalid StatsD line: {line!r}")
        metric, separator, value_text = parts[0].rpartition(":")
        if not separator or not metric or not value_text:
            raise ConversionFailed(f"invalid StatsD metric: {parts[0]!r}")
        kind = parts[1].strip().lower()
        if kind not in _STATSD_TYPES:
            raise ConversionFailed(f"invalid StatsD metric type: {kind!r}")
        sample_rate: float | None = None
        tags: dict[str, str] = {}
        for extra in parts[2:]:
            extra = extra.strip()
            if not extra:
                continue
            if extra.startswith("@"):
                try:
                    sample_rate = float(extra[1:])
                except ValueError as exc:
                    raise ConversionFailed(f"invalid StatsD sample rate: {extra!r}") from exc
                if sample_rate <= 0:
                    raise ConversionFailed("StatsD sample rate must be positive")
            elif extra.startswith("#"):
                for pair in extra[1:].split(","):
                    if not pair:
                        continue
                    key, sep, tag_value = pair.partition(":")
                    if not key:
                        raise ConversionFailed(f"invalid StatsD tag: {pair!r}")
                    tags[key] = tag_value if sep else ""
            else:
                raise ConversionFailed(f"unexpected StatsD modifier: {extra!r}")
        if kind == "s":
            value: object = value_text
            relative = False
        else:
            try:
                number = float(value_text)
            except ValueError as exc:
                raise ConversionFailed(f"invalid StatsD value: {value_text!r}") from exc
            relative = kind == "g" and value_text[:1] in "+-"
            if number.is_integer() and "." not in value_text and "e" not in value_text.lower():
                value = int(number)
            else:
                value = number
        points.append(
            {
                "metric": metric,
                "value": value,
                "type": kind,
                "sample_rate": sample_rate,
                "tags": tags,
                "relative": relative,
            }
        )
        if len(points) > _MAX_ROWS:
            raise ConversionFailed("StatsD metric limit exceeded")
    if not points:
        raise ConversionFailed("no StatsD metrics found")
    return points


def _statsd_points(value: object) -> list[dict[str, object]]:
    raw_points = _as_rows(value, ("points", "metrics", "rows", "items"))
    points: list[dict[str, object]] = []
    for item in raw_points:
        if not isinstance(item, dict):
            raise ConversionFailed("StatsD point must be an object")
        metric = _stringify(item.get("metric", "")).strip()
        if not metric:
            raise ConversionFailed("StatsD point requires a metric name")
        kind = _stringify(item.get("type", "g")).strip().lower() or "g"
        if kind not in _STATSD_TYPES:
            raise ConversionFailed(f"invalid StatsD metric type: {kind!r}")
        raw_value = item.get("value", "")
        if kind == "s":
            point_value: object = _stringify(raw_value)
        else:
            point_value = _statsd_value(raw_value)
        raw_rate = item.get("sample_rate")
        sample_rate: float | None = None
        if raw_rate not in (None, ""):
            try:
                sample_rate = float(str(raw_rate))
            except ValueError as exc:
                raise ConversionFailed(f"invalid StatsD sample rate: {raw_rate!r}") from exc
            if sample_rate <= 0:
                raise ConversionFailed("StatsD sample rate must be positive")
        raw_tags = item.get("tags", {})
        if isinstance(raw_tags, str):
            text_value = raw_tags.strip()
            if not text_value:
                raw_tags = {}
            else:
                try:
                    raw_tags = json.loads(text_value)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed("invalid StatsD tags JSON") from exc
        if not isinstance(raw_tags, dict):
            raise ConversionFailed("StatsD tags must be an object")
        tags = {str(key): _stringify(val) for key, val in raw_tags.items()}
        raw_relative = item.get("relative", False)
        relative = str(raw_relative).strip().lower() in {"1", "true", "yes"} if not isinstance(raw_relative, bool) else raw_relative
        points.append(
            {
                "metric": metric,
                "value": point_value,
                "type": kind,
                "sample_rate": sample_rate,
                "tags": tags,
                "relative": relative,
            }
        )
    if not points:
        raise ConversionFailed("no StatsD metrics to write")
    return points


def _write_statsd(points: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for point in points:
        metric = str(point["metric"])
        if not metric or any(char.isspace() or char in ":|" for char in metric):
            raise ConversionFailed(f"invalid StatsD metric name: {metric!r}")
        kind = str(point["type"])
        value = point["value"]
        if kind == "s":
            rendered = str(value)
        else:
            number = float(value)  # type: ignore[arg-type]
            rendered = _trim_number(number)
            if kind == "g" and point.get("relative") and number >= 0:
                rendered = "+" + rendered
        line = f"{metric}:{rendered}|{kind}"
        rate = point.get("sample_rate")
        if rate not in (None, ""):
            rate_value = float(str(rate))
            if rate_value <= 0:
                raise ConversionFailed("StatsD sample rate must be positive")
            line += f"|@{_trim_number(rate_value)}"
        tags = point.get("tags", {})
        if isinstance(tags, dict) and tags:
            line += "|#" + ",".join(
                f"{key}:{value}" if str(value) != "" else str(key)
                for key, value in tags.items()
            )
        lines.append(line)
    if not lines:
        raise ConversionFailed("no StatsD metrics to write")
    return "\n".join(lines) + "\n"


class StatsdConverter(Converter):
    name = "statsd-convert"
    sources = frozenset({"statsd", "json", "csv", "tsv"})
    targets = frozenset({"statsd", "json", "csv", "tsv"})
    cost = 3
    note = "Convert StatsD metrics to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("statsd", "json", "csv", "tsv")
        for target in ("statsd", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "statsd":
            points = _parse_statsd(_read_text(source))
        elif src == "json":
            try:
                points = _statsd_points(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            points = _statsd_points(
                [{key: value for key, value in row.items() if value != ""} for row in rows]
            )
        if dst == "statsd":
            _write_text(target, _write_statsd(points))
        elif dst == "json":
            _write_text(target, json.dumps(points, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(points, "\t" if dst == "tsv" else ","))


# -- Graphite plaintext protocol -----------------------------------------

def _parse_graphite(text: str) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) not in {2, 3}:
            raise ConversionFailed(f"invalid Graphite line: {line!r}")
        metric = parts[0]
        try:
            value = float(parts[1])
        except ValueError as exc:
            raise ConversionFailed(f"invalid Graphite value: {parts[1]!r}") from exc
        timestamp: int | None = None
        if len(parts) == 3:
            try:
                timestamp = int(parts[2])
            except ValueError as exc:
                raise ConversionFailed(f"invalid Graphite timestamp: {parts[2]!r}") from exc
        points.append({"metric": metric, "value": value, "timestamp": timestamp})
        if len(points) > _MAX_ROWS:
            raise ConversionFailed("Graphite metric limit exceeded")
    if not points:
        raise ConversionFailed("no Graphite metrics found")
    return points


def _graphite_points(value: object) -> list[dict[str, object]]:
    raw_points = _as_rows(value, ("points", "metrics", "rows", "items"))
    points: list[dict[str, object]] = []
    for item in raw_points:
        if not isinstance(item, dict):
            raise ConversionFailed("Graphite point must be an object")
        metric = _stringify(item.get("metric", item.get("path", ""))).strip()
        if not metric:
            raise ConversionFailed("Graphite point requires a metric path")
        try:
            number = float(str(item.get("value", "")).strip())
        except ValueError as exc:
            raise ConversionFailed(f"invalid Graphite value: {item.get('value')!r}") from exc
        raw_timestamp = item.get("timestamp")
        timestamp: int | None = None
        if raw_timestamp not in (None, ""):
            try:
                timestamp = int(str(raw_timestamp).strip())
            except ValueError as exc:
                raise ConversionFailed(f"invalid Graphite timestamp: {raw_timestamp!r}") from exc
        points.append({"metric": metric, "value": number, "timestamp": timestamp})
    if not points:
        raise ConversionFailed("no Graphite metrics to write")
    return points


def _write_graphite(points: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for point in points:
        metric = str(point["metric"])
        if not metric or any(char.isspace() for char in metric):
            raise ConversionFailed(f"invalid Graphite metric path: {metric!r}")
        number = float(point["value"])  # type: ignore[arg-type]
        if math.isnan(number) or math.isinf(number):
            raise ConversionFailed("Graphite values cannot be NaN or Infinity")
        line = f"{metric} {_trim_number(number)}"
        if point.get("timestamp") is not None:
            line += f" {int(point['timestamp'])}"
        lines.append(line)
    if not lines:
        raise ConversionFailed("no Graphite metrics to write")
    return "\n".join(lines) + "\n"


class GraphiteConverter(Converter):
    name = "graphite-convert"
    sources = frozenset({"graphite", "json", "csv", "tsv"})
    targets = frozenset({"graphite", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Graphite plaintext metrics to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("graphite", "json", "csv", "tsv")
        for target in ("graphite", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "graphite":
            points = _parse_graphite(_read_text(source))
        elif src == "json":
            try:
                points = _graphite_points(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            points = _graphite_points(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "graphite":
            _write_text(target, _write_graphite(points))
        elif dst == "json":
            _write_text(target, json.dumps(points, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(points, "\t" if dst == "tsv" else ","))


# -- ArcSight CEF --------------------------------------------------------

def _cef_split_header(text: str) -> tuple[list[str], str]:
    fields: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(text) and len(fields) < 7:
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            nxt = text[index + 1]
            current.append({"n": "\n", "r": "\r"}.get(nxt, nxt))
            index += 2
            continue
        if char == "|":
            fields.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    if len(fields) < 7:
        raise ConversionFailed("CEF message requires 7 header fields")
    return fields, text[index:]


def _cef_unescape(text: str) -> str:
    return re.sub(
        r"\\(.)",
        lambda match: {"n": "\n", "r": "\r"}.get(match.group(1), match.group(1)),
        text,
    )


def _cef_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace("|", "\\|")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def _parse_cef_extension(text: str) -> dict[str, str]:
    stripped = text.strip()
    if not stripped:
        return {}
    chunks = re.split(r"(?<!\\)\s+(?=[A-Za-z0-9_.-]+=)", stripped)
    extension: dict[str, str] = {}
    for chunk in chunks:
        if "=" not in chunk:
            raise ConversionFailed(f"invalid CEF extension field: {chunk!r}")
        key, _, value = chunk.partition("=")
        if not key:
            raise ConversionFailed("CEF extension key is empty")
        extension[key] = _cef_unescape(value)
    return extension


def _parse_cef(text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("CEF:"):
            raise ConversionFailed(f"invalid CEF line: {line!r}")
        fields, extension_text = _cef_split_header(line[4:])
        try:
            version = int(fields[0].strip())
        except ValueError as exc:
            raise ConversionFailed(f"invalid CEF version: {fields[0]!r}") from exc
        events.append(
            {
                "cef_version": version,
                "vendor": fields[1],
                "product": fields[2],
                "version": fields[3],
                "event_id": fields[4],
                "name": fields[5],
                "severity": fields[6],
                "extension": _parse_cef_extension(extension_text),
            }
        )
        if len(events) > _MAX_ROWS:
            raise ConversionFailed("CEF event limit exceeded")
    if not events:
        raise ConversionFailed("no CEF events found")
    return events


def _cef_events(value: object) -> list[dict[str, object]]:
    raw_events = _as_rows(value, ("events", "rows", "items", "records"))
    events: list[dict[str, object]] = []
    for item in raw_events:
        if not isinstance(item, dict):
            raise ConversionFailed("CEF event must be an object")
        try:
            version = int(str(item.get("cef_version", 0)).strip() or "0")
        except ValueError as exc:
            raise ConversionFailed(f"invalid CEF version: {item.get('cef_version')!r}") from exc
        raw_extension = item.get("extension", {})
        if isinstance(raw_extension, str):
            text_value = raw_extension.strip()
            if not text_value:
                raw_extension = {}
            else:
                try:
                    raw_extension = json.loads(text_value)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed("invalid CEF extension JSON") from exc
        if not isinstance(raw_extension, dict):
            raise ConversionFailed("CEF extension must be an object")
        extension = {str(key): _stringify(val) for key, val in raw_extension.items()}
        events.append(
            {
                "cef_version": version,
                "vendor": _stringify(item.get("vendor", "")),
                "product": _stringify(item.get("product", "")),
                "version": _stringify(item.get("version", "")),
                "event_id": _stringify(item.get("event_id", "")),
                "name": _stringify(item.get("name", "")),
                "severity": _stringify(item.get("severity", "")),
                "extension": extension,
            }
        )
    if not events:
        raise ConversionFailed("no CEF events to write")
    return events


def _write_cef(events: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for event in events:
        header = "|".join(
            _cef_escape(str(value))
            for value in (
                event.get("cef_version", 0),
                event.get("vendor", ""),
                event.get("product", ""),
                event.get("version", ""),
                event.get("event_id", ""),
                event.get("name", ""),
                event.get("severity", ""),
            )
        )
        extension = event.get("extension", {})
        if not isinstance(extension, dict):
            raise ConversionFailed("CEF extension must be an object")
        extension_text = " ".join(
            f"{_cef_escape(str(key))}={_cef_escape(str(value))}"
            for key, value in extension.items()
        )
        lines.append(f"CEF:{header}|{extension_text}".rstrip())
    if not lines:
        raise ConversionFailed("no CEF events to write")
    return "\n".join(lines) + "\n"


class CefConverter(Converter):
    name = "cef-convert"
    sources = frozenset({"cef", "json", "csv", "tsv"})
    targets = frozenset({"cef", "json", "csv", "tsv"})
    cost = 3
    note = "Convert ArcSight Common Event Format logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("cef", "json", "csv", "tsv")
        for target in ("cef", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "cef":
            events = _parse_cef(_read_text(source))
        elif src == "json":
            try:
                events = _cef_events(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            events = _cef_events(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "cef":
            _write_text(target, _write_cef(events))
        elif dst == "json":
            _write_text(target, json.dumps(events, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(events, "\t" if dst == "tsv" else ","))


# -- LTSV (Labeled Tab-Separated Values) --------------------------------

def _parse_ltsv(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        row: dict[str, object] = {}
        for field in line.split("\t"):
            if ":" not in field:
                raise ConversionFailed(f"invalid LTSV field: {field!r}")
            key, _, value = field.partition(":")
            key = key.strip()
            if not key:
                raise ConversionFailed("empty LTSV label")
            row[key] = value
        if not row:
            raise ConversionFailed("empty LTSV line")
        rows.append(row)
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("LTSV row limit exceeded")
    if not rows:
        raise ConversionFailed("no LTSV rows found")
    return rows


def _write_ltsv(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ConversionFailed("LTSV row must be an object")
        parts: list[str] = []
        for key, value in row.items():
            name = str(key)
            if not name or any(char in name for char in ":\t\r\n"):
                raise ConversionFailed(f"invalid LTSV label: {name!r}")
            text_value = _stringify(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")
            parts.append(f"{name}:{text_value}")
        if parts:
            lines.append("\t".join(parts))
    if not lines:
        raise ConversionFailed("no LTSV rows to write")
    return "\n".join(lines) + "\n"


class LtsvConverter(Converter):
    name = "ltsv-convert"
    sources = frozenset({"ltsv", "json", "csv", "tsv"})
    targets = frozenset({"ltsv", "json", "csv", "tsv"})
    cost = 3
    note = "Convert LTSV labeled tab-separated logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ltsv", "json", "csv", "tsv")
        for target in ("ltsv", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ltsv":
            rows = _parse_ltsv(_read_text(source))
        elif src == "json":
            try:
                rows = _as_rows(json.loads(_read_text(source)), ("rows", "records", "items"))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raw_rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            rows = [
                {key: value for key, value in row.items() if value != ""}
                for row in raw_rows
            ]
        if dst == "ltsv":
            _write_text(target, _write_ltsv(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- PCAPNG --------------------------------------------------------------

def _pcapng_options(body: bytes, endian: str, offset: int) -> dict[int, bytes]:
    options: dict[int, bytes] = {}
    while offset + 4 <= len(body):
        code, length = struct.unpack(endian + "HH", body[offset:offset + 4])
        offset += 4
        if code == 0:
            break
        value = body[offset:offset + length]
        if len(value) < length:
            break
        options.setdefault(code, value)
        offset += (length + 3) & ~3
    return options


def _pcapng_row(
    number: int,
    ticks: int,
    resolution: float,
    packet: bytes,
    orig_len: int,
    linktype: int,
) -> dict[str, object]:
    seconds = ticks / resolution if resolution else 0.0
    ts_sec = int(seconds)
    ts_usec = int(round((seconds - ts_sec) * 1_000_000))
    decoded = _decode_packet(packet, linktype)
    return {
        "number": number,
        "timestamp": round(seconds, 6),
        "ts_sec": ts_sec,
        "ts_usec": ts_usec,
        "incl_len": len(packet),
        "orig_len": orig_len,
        **decoded,
    }


def _parse_pcapng(data: bytes) -> list[dict[str, object]]:
    if len(data) < 28:
        raise ConversionFailed("truncated PCAPNG file")
    position = 0
    endian = "<"
    seen_section = False
    interfaces: list[tuple[int, float]] = []
    rows: list[dict[str, object]] = []
    while position + 12 <= len(data):
        if data[position:position + 4] == b"\x0a\x0d\x0d\x0a":
            if position + 12 > len(data):
                raise ConversionFailed("truncated PCAPNG section header block")
            magic = data[position + 8:position + 12]
            if magic == b"\x4d\x3c\x2b\x1a":
                endian = "<"
            elif magic == b"\x1a\x2b\x3c\x4d":
                endian = ">"
            else:
                raise ConversionFailed("invalid PCAPNG byte-order magic")
            seen_section = True
        block_type, block_length = struct.unpack(endian + "II", data[position:position + 8])
        if block_length < 12 or block_length % 4 != 0 or position + block_length > len(data):
            raise ConversionFailed("invalid PCAPNG block length")
        trailing = struct.unpack(
            endian + "I", data[position + block_length - 4:position + block_length]
        )[0]
        if trailing != block_length:
            raise ConversionFailed("PCAPNG block length mismatch")
        body = data[position + 8:position + block_length - 4]
        if block_type == 0x0A0D0D0A:
            pass
        elif block_type == 1:
            if len(body) < 8:
                raise ConversionFailed("truncated PCAPNG interface block")
            linktype, _reserved, _snaplen = struct.unpack(endian + "HHI", body[:8])
            options = _pcapng_options(body, endian, 8)
            resolution = 1_000_000.0
            if 9 in options and len(options[9]) >= 1:
                raw = options[9][0]
                resolution = float(2 ** (raw & 0x7F)) if raw & 0x80 else float(10 ** raw)
            interfaces.append((linktype, resolution))
        elif block_type in {2, 6}:
            if len(body) < 20:
                raise ConversionFailed("truncated PCAPNG packet block")
            if block_type == 6:
                interface_id, ts_high, ts_low, captured_len, original_len = struct.unpack(
                    endian + "IIIII", body[:20]
                )
            else:
                interface_id, _drops, ts_high, ts_low, captured_len, original_len = struct.unpack(
                    endian + "HHIIII", body[:20]
                )
            if len(body) < 20 + captured_len:
                raise ConversionFailed("truncated PCAPNG packet data")
            if interface_id >= len(interfaces):
                raise ConversionFailed("PCAPNG packet references an unknown interface")
            linktype, resolution = interfaces[interface_id]
            packet = body[20:20 + captured_len]
            ticks = (ts_high << 32) | ts_low
            rows.append(
                _pcapng_row(len(rows) + 1, ticks, resolution, packet, original_len, linktype)
            )
        elif block_type == 3:
            if len(body) < 4 or not interfaces:
                raise ConversionFailed("invalid PCAPNG simple packet block")
            original_len = struct.unpack(endian + "I", body[:4])[0]
            linktype, resolution = interfaces[0]
            packet = body[4:4 + original_len]
            rows.append(
                _pcapng_row(len(rows) + 1, 0, resolution, packet, original_len, linktype)
            )
        position += block_length
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("PCAPNG packet limit exceeded")
    if not seen_section:
        raise ConversionFailed("PCAPNG file has no section header block")
    if not rows:
        raise ConversionFailed("PCAPNG capture contains no packets")
    return rows


class PcapngConverter(Converter):
    name = "pcapng-convert"
    sources = frozenset({"pcapng"})
    targets = frozenset({"json", "csv", "tsv"})
    cost = 4
    note = "Inspect PCAPNG captures as JSON, CSV or TSV packet summaries"
    pairs = frozenset({("pcapng", "json"), ("pcapng", "csv"), ("pcapng", "tsv")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "pcapng":
            raise ConversionFailed(f"unsupported source format: {src}")
        rows = _parse_pcapng(source.read_bytes())
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- systemd journal export ------------------------------------------------

def _parse_journal(text: str) -> list[dict[str, object]]:
    """Parse ``journalctl -o export`` records (FIELD=value lines, blank-separated)."""
    entries: list[dict[str, object]] = []
    current: dict[str, object] = {}
    for raw in text.splitlines():
        if raw == "":
            if current:
                entries.append(current)
                current = {}
            continue
        if "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        current[key] = value
    if current:
        entries.append(current)
    if not entries:
        raise ConversionFailed("no journal export entries found")
    return entries


def _write_journal(entries: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        lines = [f"{key}={value}" for key, value in entry.items() if not key.startswith("_")]
        if lines:
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class JournalConverter(Converter):
    name = "journal-convert"
    sources = frozenset({"journal", "json", "csv", "tsv"})
    targets = frozenset({"journal", "json", "csv", "tsv"})
    cost = 3
    note = "Convert systemd journal export entries to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("journal", "json", "csv", "tsv")
        for target in ("journal", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "journal":
            entries = _parse_journal(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            entries = value if isinstance(value, list) else [value]
        else:
            entries = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "journal":
            _write_text(target, _write_journal(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- GELF and OpenTelemetry ------------------------------------------------

def _parse_gelf(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid GELF JSON line: {exc}") from exc
        if not isinstance(value, dict):
            raise ConversionFailed("GELF message must be a JSON object")
        if "short_message" not in value and "full_message" not in value:
            raise ConversionFailed("GELF message is missing short_message/full_message")
        entry: dict[str, object] = {
            "version": value.get("version", "1.1"),
            "host": value.get("host", ""),
            "short_message": value.get("short_message", ""),
            "timestamp": value.get("timestamp", ""),
            "level": value.get("level", ""),
            "facility": value.get("facility", ""),
        }
        if "full_message" in value:
            entry["full_message"] = value["full_message"]
        for key, item in value.items():
            if key.startswith("_"):
                entry[key] = item
        entries.append(entry)
    if not entries:
        raise ConversionFailed("no GELF messages found")
    return entries


def _parse_otel(value: object) -> list[dict[str, object]]:
    if not isinstance(value, dict):
        raise ConversionFailed("OpenTelemetry JSON must be an object")
    rows: list[dict[str, object]] = []
    # OTLP/JSON trace, metrics and logs shapes.
    for group in value.get("resourceSpans", []) or []:
        if not isinstance(group, dict):
            continue
        for scope in group.get("scopeSpans", []) or []:
            if not isinstance(scope, dict):
                continue
            for span in scope.get("spans", []) or []:
                if not isinstance(span, dict):
                    continue
                rows.append({
                    "signal": "span",
                    "name": span.get("name", ""),
                    "trace_id": span.get("traceId", ""),
                    "span_id": span.get("spanId", ""),
                    "kind": span.get("kind", ""),
                    "start_time": span.get("startTimeUnixNano", ""),
                    "end_time": span.get("endTimeUnixNano", ""),
                    "status": (span.get("status") or {}).get("code", "") if isinstance(span.get("status"), dict) else "",
                })
    for group in value.get("resourceMetrics", []) or []:
        if not isinstance(group, dict):
            continue
        for scope in group.get("scopeMetrics", []) or []:
            if not isinstance(scope, dict):
                continue
            for metric in scope.get("metrics", []) or []:
                if not isinstance(metric, dict):
                    continue
                rows.append({
                    "signal": "metric", "name": metric.get("name", ""),
                    "description": metric.get("description", ""), "unit": metric.get("unit", ""),
                })
    for group in value.get("resourceLogs", []) or []:
        if not isinstance(group, dict):
            continue
        for scope in group.get("scopeLogs", []) or []:
            if not isinstance(scope, dict):
                continue
            for record in scope.get("logRecords", []) or []:
                if not isinstance(record, dict):
                    continue
                body = record.get("body") or {}
                rows.append({
                    "signal": "log",
                    "name": str(body.get("stringValue", "")) if isinstance(body, dict) else str(body),
                    "trace_id": record.get("traceId", ""),
                    "span_id": record.get("spanId", ""),
                    "severity": record.get("severityText", ""),
                    "start_time": record.get("timeUnixNano", ""),
                })
    if not rows:
        raise ConversionFailed("no OpenTelemetry signals found")
    return rows


class GelfConverter(Converter):
    name = "gelf-convert"
    sources = frozenset({"gelf", "json", "csv", "tsv"})
    targets = frozenset({"gelf", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GELF log messages to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gelf", "json", "csv", "tsv")
        for target in ("gelf", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gelf":
            entries = _parse_gelf(_read_text(source))
        elif src == "json":
            value = json.loads(_read_text(source))
            entries = value if isinstance(value, list) else [value]
        else:
            entries = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "gelf":
            _write_text(target, "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n")
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


class OtelConverter(Converter):
    name = "otel-convert"
    sources = frozenset({"otel", "json"})
    targets = frozenset({"otel", "json", "csv", "tsv"})
    cost = 3
    note = "Convert OpenTelemetry OTLP/JSON traces, metrics and logs to JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("otel", "json")
        for target in ("otel", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        try:
            value = json.loads(_read_text(source))
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid JSON: {exc}") from exc
        rows = _parse_otel(value)
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst == "otel":
            _write_text(target, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- Linux auditd ---------------------------------------------------------

_AUDIT_LINE = re.compile(
    r"^type=([A-Z0-9_]+)\s+msg=audit\((\d+(?:\.\d+)?):(\d+)\):\s*(.*)$"
)
_KV = re.compile(r"([A-Za-z_][\w.-]*)=(\"[^\"]*\"|'[^']*'|[^\s]+)")


def _parse_audit(text: str) -> dict[str, object]:
    events: list[dict[str, object]] = []
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _AUDIT_LINE.match(line)
        if not match:
            raise ConversionFailed(f"invalid audit line: {line[:80]}")
        kind, timestamp, serial, payload = match.groups()
        fields: dict[str, str] = {}
        for key, value in _KV.findall(payload):
            fields[key] = value.strip("\"'")
        events.append({"type": kind, "timestamp": timestamp, "serial": serial, "fields": fields})
        rows.append({"type": kind, "timestamp": timestamp, "serial": serial, **fields})
    return {"format": "audit", "events": events, "rows": rows}


def _write_audit(document: dict[str, object]) -> str:
    events = document.get("events")
    if not isinstance(events, list):
        events = document.get("rows", [])
    assert isinstance(events, list)
    lines: list[str] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        fields = event.get("fields", {})
        if not isinstance(fields, dict):
            fields = {key: value for key, value in event.items() if key not in {"type", "timestamp", "serial", "format"}}
        pairs = " ".join(f"{key}={_report.stringify(value)}" for key, value in fields.items())
        header = f"type={event.get('type', 'SYSCALL')} msg=audit({event.get('timestamp', '0')}:{event.get('serial', '0')}):"
        lines.append((header + (" " + pairs if pairs else "")).rstrip())
    return "\n".join(lines) + ("\n" if lines else "")


class AuditConverter(Converter):
    name = "audit-convert"
    sources = frozenset({"audit", "json"})
    targets = frozenset({"audit", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Linux auditd event logs to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("audit", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "audit")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_audit(_read_text(source)) if src == "audit" else _report.read_json(source, "audit JSON")
        if dst == "audit":
            _write_text(target, _write_audit(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Linux audit events")


# -- Grafana Loki ---------------------------------------------------------

def _parse_loki(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not isinstance(value.get("streams"), list):
        raise ConversionFailed("Loki payload requires a streams array")
    streams = value["streams"]
    rows: list[dict[str, object]] = []
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        labels = stream.get("stream", {})
        labels = labels if isinstance(labels, dict) else {}
        values = stream.get("values", [])
        if not isinstance(values, list):
            continue
        for entry in values:
            if not isinstance(entry, list) or len(entry) < 2:
                raise ConversionFailed("invalid Loki stream value pair")
            row: dict[str, object] = {
                "labels": json.dumps(labels, ensure_ascii=False, sort_keys=True),
                "timestamp": str(entry[0]),
                "line": str(entry[1]),
            }
            for key, label in labels.items():
                row.setdefault(str(key), str(label))
            rows.append(row)
    return {"format": "loki", "streams": streams, "rows": rows}


def _write_loki(document: dict[str, object]) -> str:
    streams = document.get("streams")
    if isinstance(streams, list) and streams:
        return json.dumps({"streams": streams}, ensure_ascii=False, indent=2) + "\n"
    rows = document.get("rows", [])
    assert isinstance(rows, list)
    grouped: dict[str, dict[str, object]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        labels_text = str(row.get("labels", "{}"))
        try:
            labels = json.loads(labels_text)
        except json.JSONDecodeError:
            labels = {}
        if not isinstance(labels, dict):
            labels = {}
        key = json.dumps(labels, ensure_ascii=False, sort_keys=True)
        stream = grouped.setdefault(
            key,
            {"stream": labels, "values": []},
        )
        values = stream["values"]
        assert isinstance(values, list)
        values.append([str(row.get("timestamp", "0")), str(row.get("line", ""))])
    return json.dumps({"streams": list(grouped.values())}, ensure_ascii=False, indent=2) + "\n"


class LokiConverter(Converter):
    name = "loki-convert"
    sources = frozenset({"loki", "json"})
    targets = frozenset({"loki", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Grafana Loki push streams to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("loki", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "loki")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        value = _report.read_json(source, "Loki JSON") if src in {"loki", "json"} else None
        document = _parse_loki(value)
        if dst == "loki":
            _write_text(target, _write_loki(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Grafana Loki streams")


# -- Elastic Common Schema ------------------------------------------------

def _nested(value: object, *keys: str) -> object:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return ""
        current = current.get(key, "")
    return current


def _parse_ecs(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        raise ConversionFailed("ECS input must be a JSON object or array")
    rows: list[dict[str, object]] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "timestamp": item.get("@timestamp", ""),
                "dataset": _nested(item, "event", "dataset"),
                "kind": _nested(item, "event", "kind"),
                "category": _nested(item, "event", "category"),
                "action": _nested(item, "event", "action"),
                "level": _nested(item, "log", "level"),
                "host": _nested(item, "host", "name"),
                "message": item.get("message", ""),
            }
        )
    if not rows:
        raise ConversionFailed("no ECS events found")
    return {"format": "ecs", "events": rows, "rows": rows}


def _write_ecs(document: dict[str, object]) -> str:
    rows = document.get("events", document.get("rows", []))
    assert isinstance(rows, list)
    events = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        events.append(
            {
                "@timestamp": row.get("timestamp", ""),
                "ecs.version": "8.11.0",
                "event": {
                    "dataset": row.get("dataset", ""),
                    "kind": row.get("kind", ""),
                    "category": row.get("category", ""),
                    "action": row.get("action", ""),
                },
                "log": {"level": row.get("level", "")},
                "host": {"name": row.get("host", "")},
                "message": row.get("message", ""),
            }
        )
    payload = events[0] if len(events) == 1 else events
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


class EcsConverter(Converter):
    name = "ecs-convert"
    sources = frozenset({"ecs", "json"})
    targets = frozenset({"ecs", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Elastic Common Schema events to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("ecs", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "ecs")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        value = _report.read_json(source, "ECS JSON")
        document = _parse_ecs(value)
        if dst == "ecs":
            _write_text(target, _write_ecs(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Elastic Common Schema events")


# -- Windows Sysmon XML ---------------------------------------------------

def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _parse_sysmon(text: str) -> dict[str, object]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid Sysmon XML: {exc}") from exc
    events = [root] if _local_name(root.tag) == "Event" else [
        node for node in root.iter() if _local_name(node.tag) == "Event"
    ]
    if not events:
        raise ConversionFailed("no Sysmon Event elements found")
    rows: list[dict[str, object]] = []
    for event in events:
        system = next((child for child in event if _local_name(child.tag) == "System"), None)
        data_node = next((child for child in event if _local_name(child.tag) == "EventData"), None)
        event_id = computer = time_created = provider = ""
        if system is not None:
            for child in system:
                name = _local_name(child.tag)
                if name == "EventID":
                    event_id = (child.text or "").strip()
                elif name == "Computer":
                    computer = (child.text or "").strip()
                elif name == "TimeCreated":
                    time_created = child.attrib.get("SystemTime", "")
                elif name == "Provider":
                    provider = child.attrib.get("Name", "")
        data: dict[str, str] = {}
        if data_node is not None:
            for child in data_node:
                if _local_name(child.tag) == "Data":
                    key = child.attrib.get("Name", "")
                    if key:
                        data[key] = (child.text or "").strip()
        row: dict[str, object] = {
            "event_id": event_id,
            "computer": computer,
            "time": time_created,
            "provider": provider,
        }
        row.update(data)
        rows.append(row)
    return {"format": "sysmon", "events": rows, "rows": rows}


class SysmonConverter(Converter):
    name = "sysmon-convert"
    sources = frozenset({"sysmon"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract Windows Sysmon XML events to JSON, CSV, TSV, Markdown and text (input only)"
    pairs = frozenset(("sysmon", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_sysmon(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="Windows Sysmon events")


for _converter in (
    PrometheusConverter(), PcapConverter(), LogfmtConverter(), InfluxConverter(),
    StatsdConverter(), GraphiteConverter(), CefConverter(), LtsvConverter(),
    PcapngConverter(), JournalConverter(), GelfConverter(), OtelConverter(),
    AuditConverter(), LokiConverter(), EcsConverter(), SysmonConverter(),
):
    register(_converter)


_WINLOG_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _winlog_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_winlog(text: str) -> dict[str, object]:
    stripped = text.lstrip()
    blocks = []
    if stripped.startswith("<Events"):
        try:
            root = ET.fromstring(stripped)
        except ET.ParseError as exc:
            raise ConversionFailed(f"invalid Windows Event Log XML: {exc}") from exc
        blocks = [child for child in root if _winlog_local(child.tag) == "Event"]
    else:
        decoder = ET.XMLPullParser(events=("end",))
        decoder.feed(text)
        for event, element in decoder.read_events():
            if event == "end" and _winlog_local(element.tag) == "Event":
                blocks.append(element)
    rows: list[dict[str, object]] = []
    for element in blocks:
        row: dict[str, object] = {}
        for child in element:
            tag = _winlog_local(child.tag)
            if tag == "System":
                for field in child:
                    name = _winlog_local(field.tag)
                    if name in {"Provider", "TimeCreated", "Correlation", "Execution", "Security"}:
                        for key, value in field.attrib.items():
                            row[f"{name}.{key}"] = value
                    elif field.text and field.text.strip():
                        row[name] = field.text.strip()
            elif tag in {"EventData", "UserData"}:
                for field in child.iter():
                    name = _winlog_local(field.tag)
                    if name == "Data" and field.text and field.text.strip():
                        key = field.attrib.get("Name")
                        row[key or f"Data{len(rows) + 1}"] = field.text.strip()
        if row:
            rows.append(row)
    if not rows:
        raise ConversionFailed("no Windows Event Log events found")
    return {"rows": rows}


class WinlogConverter(Converter):
    name = "winlog-convert"
    sources = frozenset({"winlog"})
    targets = _WINLOG_REPORTS
    cost = 3
    note = "Inspect Windows Event Log XML (EVTX exports) as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("winlog", target) for target in _WINLOG_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_winlog(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="Windows Event Log")


register(WinlogConverter())


# ---------------------------------------------------------------------------
# Round 17: dmesg kernel log, strace syscall traces
# ---------------------------------------------------------------------------

_DMESG17_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})

_DMESG_LINE = re.compile(r"^\[\s*(?P<ts>\d+\.\d+)\]\s*(?P<rest>.*)$")


def _parse_dmesg(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        match = _DMESG_LINE.match(raw.strip())
        if not match:
            continue
        rest = match.group("rest").strip()
        level = ""
        level_match = re.match(r"^\[([A-Za-z][^\]]*)\]\s*(.*)$", rest)
        if level_match:
            level = level_match.group(1).strip()
            rest = level_match.group(2).strip()
        facility = ""
        subsystem = ""
        colon = rest.find(": ")
        if colon > 0:
            prefix = rest[:colon]
            if re.fullmatch(r"[\w.\-]+(?:\[\d+\])?(?: \d+-\d+)?", prefix):
                if "/" in prefix:
                    facility, subsystem = prefix.split("/", 1)
                else:
                    subsystem = prefix
                rest = rest[colon + 2:].strip()
        rows.append({
            "timestamp": float(match.group("ts")),
            "level": level,
            "facility": facility,
            "subsystem": subsystem,
            "message": rest,
        })
    if not rows:
        raise ConversionFailed("no dmesg kernel log entries found")
    return rows


class DmesgConverter(Converter):
    name = "dmesg-convert"
    sources = frozenset({"dmesg"})
    targets = _DMESG17_REPORTS
    cost = 3
    note = "Inspect kernel dmesg ring-buffer entries as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("dmesg", target) for target in _DMESG17_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_dmesg(_read_text(source))
        _report.write_report(target, rows, ctx.target_ext(target), title="Kernel Log")


_STRACE_LINE = re.compile(
    r"^\[?pid\s+(?P<pid>\d+)\]?\.?\s*"
    r"|^(?P<ts>\d+(?:\.\d+)?)\s+"
    r"|^(?P<call>[A-Za-z_][A-Za-z0-9_]*|SIG[A-Z0-9_]+)\((?P<args>.*)\)\s*=\s*(?P<ret>-?\d+|0x[0-9a-fA-F]+|\?)"
)


def _parse_strace(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("---", "+++", "strace:")):
            continue
        match = _STRACE_LINE.match(line)
        if not match or not match.group("call"):
            continue
        errno = ""
        ret = match.group("ret")
        tail_match = re.search(r"=\s*-?\d+\s+(?P<errno>[A-Z][A-Z0-9_]+)", line)
        if tail_match:
            errno = tail_match.group("errno")
        rows.append({
            "pid": "",
            "call": match.group("call"),
            "args": match.group("args"),
            "return": ret,
            "errno": errno,
        })
    if not rows:
        raise ConversionFailed("no strace syscall entries found")
    return rows


class StraceConverter(Converter):
    name = "strace-convert"
    sources = frozenset({"strace"})
    targets = _DMESG17_REPORTS
    cost = 3
    note = "Inspect strace syscall traces as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("strace", target) for target in _DMESG17_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_strace(_read_text(source))
        _report.write_report(target, rows, ctx.target_ext(target), title="strace Calls")


register(DmesgConverter())
register(StraceConverter())
