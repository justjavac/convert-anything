"""Telemetry and network capture formats: Prometheus exposition text and classic PCAP.

Prometheus metrics convert to/from JSON, CSV and TSV while keeping metric
names, labels, sample values and optional timestamps. Classic libpcap captures
are decoded into packet summary rows (Ethernet/raw IP, IPv4/IPv6, TCP/UDP/ICMP
and ARP). Standard library only; explicit ``pairs`` declare every direction.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
import struct
from pathlib import Path

from ..errors import ConversionFailed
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


for _converter in (PrometheusConverter(), PcapConverter()):
    register(_converter)
