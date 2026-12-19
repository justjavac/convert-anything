"""Operations text formats: syslog, Apache/Nginx access logs and hosts files.

All parsers use the Python standard library and convert records to/from JSON,
CSV and TSV so log/host data can enter the wider graph. Every converter
declares explicit ``pairs``. Malformed input raises ConversionFailed instead
of writing an empty or invalid file.
"""

from __future__ import annotations

import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_ROWS = 200_000

_SYSLOG_LINE = re.compile(r"^<(?P<pri>\d{1,3})>(?P<rest>.*)$")
_ACCESS_LINE = re.compile(
    r'^(?P<host>\S+)\s+(?P<ident>\S+)\s+(?P<user>\S+)\s+'
    r'\[(?P<time>[^\]]+)\]\s+"(?P<request>[^"]*)"\s+'
    r'(?P<status>\d{3})\s+(?P<size>\S+)'
    r'(?:\s+"(?P<referer>[^"]*)"\s+"(?P<agent>[^"]*)")?'
)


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


def _as_rows(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("records", "rows", "items", "entries"):
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


# -- syslog --------------------------------------------------------------

_FACILITY = {
    0: "kern", 1: "user", 2: "mail", 3: "daemon", 4: "auth", 5: "syslog",
    6: "lpr", 7: "news", 8: "uucp", 9: "cron", 10: "authpriv", 11: "ftp",
    16: "local0", 17: "local1", 18: "local2", 19: "local3",
    20: "local4", 21: "local5", 22: "local6", 23: "local7",
}
_SEVERITY = {
    0: "emerg", 1: "alert", 2: "crit", 3: "err", 4: "warning",
    5: "notice", 6: "info", 7: "debug",
}
_FACILITY_CODES = {name: code for code, name in _FACILITY.items()}
_SEVERITY_CODES = {name: code for code, name in _SEVERITY.items()}


def _parse_syslog(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _SYSLOG_LINE.match(line)
        if not match:
            rows.append({"message": line})
            continue
        pri = int(match.group("pri"))
        rest = match.group("rest").strip()
        detail = re.match(
            r"^(?P<time>\S+\s+\d+\s+\S+)\s+(?P<host>\S+)\s+"
            r"(?P<tag>\S+?)(?:\[(?P<pid>\d+)\])?:\s*(?P<message>.*)$",
            rest,
        )
        row: dict[str, object] = {
            "priority": pri,
            "facility": _FACILITY.get(pri // 8, str(pri // 8)),
            "severity": _SEVERITY.get(pri % 8, str(pri % 8)),
        }
        if detail:
            row.update(
                {
                    "time": detail.group("time"),
                    "host": detail.group("host"),
                    "tag": detail.group("tag"),
                    "pid": detail.group("pid") or "",
                    "message": detail.group("message"),
                }
            )
        else:
            row["message"] = rest
        rows.append(row)
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("syslog row limit exceeded")
    if not rows:
        raise ConversionFailed("no syslog entries found")
    return rows


def _write_syslog(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no syslog entries to write")
    lines: list[str] = []
    for row in rows:
        facility = str(row.get("facility", "user"))
        severity = str(row.get("severity", "info"))
        pri = _FACILITY_CODES.get(facility, 1) * 8 + _SEVERITY_CODES.get(severity, 6)
        parts = [f"<{pri}>"]
        if row.get("time"):
            parts.append(_stringify(row["time"]))
        if row.get("host"):
            parts.append(_stringify(row["host"]))
        if row.get("tag"):
            tag = _stringify(row["tag"])
            if row.get("pid"):
                tag += "[" + _stringify(row["pid"]) + "]"
            parts.append(tag + ":")
        parts.append(_stringify(row.get("message", "")))
        lines.append(" ".join(parts))
    return "\n".join(lines) + "\n"


# -- access log ----------------------------------------------------------

def _parse_accesslog(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _ACCESS_LINE.match(line)
        if not match:
            raise ConversionFailed(f"invalid access log line: {line[:80]!r}")
        rows.append({key: match.group(key) or "" for key in (
            "host", "ident", "user", "time", "request", "status", "size", "referer", "agent",
        )})
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("access log row limit exceeded")
    if not rows:
        raise ConversionFailed("no access log entries found")
    return rows


def _write_accesslog(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no access log entries to write")
    lines: list[str] = []
    for row in rows:
        host = _stringify(row.get("host", "-"))
        ident = _stringify(row.get("ident", "-"))
        user = _stringify(row.get("user", "-"))
        time = _stringify(row.get("time", "-"))
        request = _stringify(row.get("request", "-"))
        status = _stringify(row.get("status", "200"))
        size = _stringify(row.get("size", "-"))
        base = f'{host} {ident} {user} [{time}] "{request}" {status} {size}'
        if row.get("referer") or row.get("agent"):
            base += f' "{_stringify(row.get("referer", ""))}" "{_stringify(row.get("agent", ""))}"'
        lines.append(base)
    return "\n".join(lines) + "\n"


# -- hosts ---------------------------------------------------------------

def _parse_hosts(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            raise ConversionFailed(f"hosts line needs an address and a name: {line!r}")
        rows.append({"address": parts[0], "names": parts[1:]})
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("hosts row limit exceeded")
    if not rows:
        raise ConversionFailed("no hosts entries found")
    return rows


def _write_hosts(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no hosts entries to write")
    lines: list[str] = []
    for row in rows:
        address = _stringify(row.get("address", "127.0.0.1"))
        names = row.get("names", [])
        if isinstance(names, str):
            names = [item for item in names.replace(",", " ").split() if item]
        if not isinstance(names, list):
            raise ConversionFailed("hosts names must be a list")
        lines.append(" ".join([address] + [_stringify(name) for name in names]))
    return "\n".join(lines) + "\n"


# -- error log -----------------------------------------------------------

_APACHE_ERROR = re.compile(
    r"^\[(?P<time>[^\]]+)\]\s+\[(?P<level>[A-Za-z][A-Za-z0-9_.:-]*)\]"
    r"(?:\s+\[pid (?P<pid>\d+)(?::tid (?P<tid>\d+))?\])?"
    r"(?:\s+\[client (?P<client>[^\]]+)\])?"
    r"(?:\s+(?P<message>.*))?$"
)
_NGINX_ERROR = re.compile(
    r"^(?P<time>\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})\s+"
    r"\[(?P<level>[a-zA-Z]+)\]\s+(?P<pid>\d+)#(?P<tid>\d+):\s+"
    r"(?:\*\d+\s+)?(?P<message>.*)$"
)


def _parse_errorlog(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _APACHE_ERROR.match(line)
        if not match:
            match = _NGINX_ERROR.match(line)
        if not match:
            raise ConversionFailed(f"invalid error log line: {line[:80]!r}")
        groups = match.groupdict()
        rows.append(
            {
                "time": groups.get("time") or "",
                "level": groups.get("level") or "",
                "message": groups.get("message") or "",
                "client": groups.get("client") or "",
                "pid": groups.get("pid") or "",
                "tid": groups.get("tid") or "",
            }
        )
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("error log row limit exceeded")
    if not rows:
        raise ConversionFailed("no error log entries found")
    return rows


def _write_errorlog(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no error log entries to write")
    lines: list[str] = []
    for row in rows:
        time = _stringify(row.get("time", "")).strip() or "-"
        level = _stringify(row.get("level", "error")).strip() or "error"
        parts = [f"[{time}] [{level}]"]
        pid = _stringify(row.get("pid", "")).strip()
        tid = _stringify(row.get("tid", "")).strip()
        if pid:
            parts.append(f"[pid {pid}" + (f":tid {tid}" if tid else "") + "]")
        client = _stringify(row.get("client", "")).strip()
        if client:
            parts.append(f"[client {client}]")
        message = _stringify(row.get("message", ""))
        if message:
            parts.append(message)
        lines.append(" ".join(parts))
    return "\n".join(lines) + "\n"


# -- W3C extended log ----------------------------------------------------

def _parse_w3clog(text: str) -> dict[str, object]:
    headers: dict[str, str] = {}
    fields: list[str] = []
    records: list[dict[str, str]] = []
    saw_header = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            saw_header = True
            body = line[1:].strip()
            if ":" in body:
                name, _, value = body.partition(":")
                name, value = name.strip(), value.strip()
                if name.lower() == "fields":
                    fields = value.split()
                    if not fields:
                        raise ConversionFailed("W3C log #Fields header is empty")
                else:
                    headers[name] = value
            continue
        if not fields:
            raise ConversionFailed("W3C log data line appears before #Fields header")
        values = line.split()
        if len(values) != len(fields):
            raise ConversionFailed(
                f"W3C log line has {len(values)} fields, expected {len(fields)}"
            )
        records.append(dict(zip(fields, values)))
        if len(records) > _MAX_ROWS:
            raise ConversionFailed("W3C log row limit exceeded")
    if not saw_header or not fields:
        raise ConversionFailed("W3C log is missing a #Fields header")
    if not records:
        raise ConversionFailed("no W3C log records found")
    return {"headers": headers, "fields": fields, "records": records}


def _w3c_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and "records" in value:
        headers = value.get("headers", {}) or {}
        if not isinstance(headers, dict):
            raise ConversionFailed("W3C log headers must be an object")
        fields = value.get("fields")
        records = value.get("records")
    elif isinstance(value, list):
        headers, fields, records = {}, None, value
    elif isinstance(value, dict):
        headers, fields, records = {}, None, [value]
    else:
        raise ConversionFailed("W3C log JSON must be an object or a list of records")
    if not isinstance(records, list) or not records:
        raise ConversionFailed("W3C log needs at least one record")
    if not isinstance(fields, list) or not fields:
        first = records[0]
        if not isinstance(first, dict):
            raise ConversionFailed("W3C log records must be objects")
        fields = list(first.keys())
    fields = [str(field) for field in fields]
    if not fields:
        raise ConversionFailed("W3C log needs at least one field")
    normalized: list[dict[str, str]] = []
    for item in records:
        if not isinstance(item, dict):
            raise ConversionFailed("W3C log records must be objects")
        row: dict[str, str] = {}
        for field in fields:
            value_text = _stringify(item.get(field, ""))
            if not value_text or any(ch.isspace() for ch in value_text):
                raise ConversionFailed(
                    f"W3C log field {field!r} must be a non-empty token without whitespace"
                )
            row[field] = value_text
        normalized.append(row)
    return {
        "headers": {str(key): _stringify(val) for key, val in headers.items()},
        "fields": fields,
        "records": normalized,
    }


def _write_w3clog(doc: dict[str, object]) -> str:
    headers = doc.get("headers", {})
    fields = doc.get("fields", [])
    records = doc.get("records", [])
    if not isinstance(headers, dict) or not isinstance(fields, list) or not isinstance(records, list):
        raise ConversionFailed("invalid W3C log document")
    lines = [f"#{name}: {value}" for name, value in headers.items()]
    lines.append("#Fields: " + " ".join(str(field) for field in fields))
    for row in records:
        if not isinstance(row, dict):
            raise ConversionFailed("W3C log record must be an object")
        lines.append(" ".join(_stringify(row.get(str(field), "")) for field in fields))
    return "\n".join(lines) + "\n"


# -- NetFlow v5 ----------------------------------------------------------

_NETFLOW_V5_HEADER = struct.Struct(">HHIIIIBBH")
_NETFLOW_V5_RECORD = struct.Struct(">IIIHHIIIIHHBBBBHHBBH")


def _netflow_ip(value: int) -> str:
    return ".".join(str((value >> shift) & 0xFF) for shift in (24, 16, 8, 0))


def _parse_netflow(data: bytes) -> list[dict[str, object]]:
    if len(data) < _NETFLOW_V5_HEADER.size:
        raise ConversionFailed("NetFlow data is too short for a v5 header")
    (
        version, count, sys_uptime, unix_secs, unix_nsecs, flow_sequence,
        engine_type, engine_id, sampling_interval,
    ) = _NETFLOW_V5_HEADER.unpack_from(data, 0)
    if version != 5:
        raise ConversionFailed(f"unsupported NetFlow version: {version}")
    if count > 30:
        raise ConversionFailed(f"invalid NetFlow v5 flow count: {count}")
    if len(data) < _NETFLOW_V5_HEADER.size + count * _NETFLOW_V5_RECORD.size:
        raise ConversionFailed("truncated NetFlow v5 packet")
    rows: list[dict[str, object]] = []
    offset = _NETFLOW_V5_HEADER.size
    for index in range(count):
        (
            src, dst, nexthop, input_if, output_if, packets, octets, first, last,
            src_port, dst_port, _pad1, tcp_flags, protocol, tos, src_as, dst_as,
            src_mask, dst_mask, _pad2,
        ) = _NETFLOW_V5_RECORD.unpack_from(data, offset)
        offset += _NETFLOW_V5_RECORD.size
        rows.append(
            {
                "flow": index + 1,
                "src_ip": _netflow_ip(src),
                "dst_ip": _netflow_ip(dst),
                "next_hop": _netflow_ip(nexthop),
                "src_port": src_port,
                "dst_port": dst_port,
                "protocol": protocol,
                "tcp_flags": tcp_flags,
                "packets": packets,
                "octets": octets,
                "start_time": round(unix_secs - (sys_uptime - first) / 1000.0, 3),
                "end_time": round(unix_secs - (sys_uptime - last) / 1000.0, 3),
                "first": first,
                "last": last,
                "input": input_if,
                "output": output_if,
                "src_as": src_as,
                "dst_as": dst_as,
                "src_mask": src_mask,
                "dst_mask": dst_mask,
                "tos": tos,
                "engine_type": engine_type,
                "engine_id": engine_id,
                "sampling_interval": sampling_interval,
                "flow_sequence": flow_sequence,
            }
        )
    if not rows:
        raise ConversionFailed("NetFlow v5 packet contains no flows")
    return rows


# -- Nmap XML ------------------------------------------------------------

def _nmap_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _nmap_child(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if _nmap_local(child.tag) == name:
            return child
    return None


def _parse_nmap(text: str) -> dict[str, object]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid Nmap XML: {exc}") from exc
    if _nmap_local(root.tag).lower() != "nmaprun":
        raise ConversionFailed("Nmap XML root element must be nmaprun")
    hosts: list[dict[str, object]] = []
    for host_el in root:
        if _nmap_local(host_el.tag) != "host":
            continue
        status = _nmap_child(host_el, "status")
        addresses: list[dict[str, str]] = []
        hostname = ""
        ports: list[dict[str, object]] = []
        for child in host_el:
            name = _nmap_local(child.tag)
            if name == "address":
                addresses.append(
                    {"addr": child.get("addr", ""), "type": child.get("addrtype", "")}
                )
            elif name == "hostnames":
                for host_el2 in child:
                    if _nmap_local(host_el2.tag) == "hostname" and host_el2.get("name"):
                        hostname = host_el2.get("name", "")
                        break
            elif name == "ports":
                for port_el in child:
                    if _nmap_local(port_el.tag) != "port":
                        continue
                    state_el = _nmap_child(port_el, "state")
                    service_el = _nmap_child(port_el, "service")
                    try:
                        portid = int(port_el.get("portid", "0") or 0)
                    except ValueError as exc:
                        raise ConversionFailed("invalid Nmap portid") from exc
                    ports.append(
                        {
                            "protocol": port_el.get("protocol", ""),
                            "port": portid,
                            "state": state_el.get("state", "") if state_el is not None else "",
                            "service": service_el.get("name", "") if service_el is not None else "",
                            "product": service_el.get("product", "") if service_el is not None else "",
                            "version": service_el.get("version", "") if service_el is not None else "",
                        }
                    )
        hosts.append(
            {
                "state": status.get("state", "") if status is not None else "",
                "addresses": addresses,
                "hostname": hostname,
                "ports": ports,
            }
        )
    if not hosts:
        raise ConversionFailed("Nmap XML contains no hosts")
    return {
        "scanner": root.get("scanner", ""),
        "args": root.get("args", ""),
        "hosts": hosts,
    }


def _nmap_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"hosts": value}
    if not isinstance(value, dict):
        raise ConversionFailed("Nmap JSON must be an object or a list of hosts")
    raw_hosts = value.get("hosts")
    if not isinstance(raw_hosts, list) or not raw_hosts:
        raise ConversionFailed("Nmap JSON needs a non-empty hosts list")
    hosts: list[dict[str, object]] = []
    for item in raw_hosts:
        if not isinstance(item, dict):
            raise ConversionFailed("Nmap host must be an object")
        raw_ports = item.get("ports", [])
        if not isinstance(raw_ports, list):
            raise ConversionFailed("Nmap ports must be a list")
        ports: list[dict[str, object]] = []
        for port in raw_ports:
            if not isinstance(port, dict):
                raise ConversionFailed("Nmap port must be an object")
            try:
                portid = int(port.get("port", port.get("portid", 0)))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("Nmap port number must be an integer") from exc
            if not 0 <= portid <= 65535:
                raise ConversionFailed("Nmap port number out of range")
            ports.append(
                {
                    "protocol": _stringify(port.get("protocol", "tcp")) or "tcp",
                    "port": portid,
                    "state": _stringify(port.get("state", "open")) or "open",
                    "service": _stringify(port.get("service", "")),
                    "product": _stringify(port.get("product", "")),
                    "version": _stringify(port.get("version", "")),
                }
            )
        addresses: list[dict[str, str]] = []
        raw_addresses = item.get("addresses", [])
        if isinstance(raw_addresses, list):
            for address in raw_addresses:
                if isinstance(address, dict) and address.get("addr"):
                    addresses.append(
                        {
                            "addr": _stringify(address["addr"]),
                            "type": _stringify(address.get("type", "ipv4")),
                        }
                    )
        hosts.append(
            {
                "state": _stringify(item.get("state", "up")) or "up",
                "addresses": addresses,
                "hostname": _stringify(item.get("hostname", "")),
                "ports": ports,
            }
        )
    return {
        "scanner": _stringify(value.get("scanner", "nmap")),
        "args": _stringify(value.get("args", "")),
        "hosts": hosts,
    }


def _write_nmap(doc: dict[str, object]) -> str:
    hosts = doc.get("hosts", [])
    if not isinstance(hosts, list) or not hosts:
        raise ConversionFailed("Nmap document has no hosts")
    root = ET.Element(
        "nmaprun",
        {
            "scanner": _stringify(doc.get("scanner", "nmap")),
            "args": _stringify(doc.get("args", "")),
            "xmloutputversion": "1.05",
        },
    )
    for host in hosts:
        if not isinstance(host, dict):
            raise ConversionFailed("Nmap host must be an object")
        host_el = ET.SubElement(root, "host")
        state = _stringify(host.get("state", "up")) or "up"
        ET.SubElement(
            host_el,
            "status",
            {"state": state, "reason": "syn-ack" if state == "up" else "no-response"},
        )
        for address in host.get("addresses", []):
            if isinstance(address, dict) and address.get("addr"):
                ET.SubElement(
                    host_el,
                    "address",
                    {
                        "addr": _stringify(address["addr"]),
                        "addrtype": _stringify(address.get("type", "ipv4")),
                    },
                )
        hostname = _stringify(host.get("hostname", ""))
        if hostname:
            hostnames_el = ET.SubElement(host_el, "hostnames")
            ET.SubElement(hostnames_el, "hostname", {"name": hostname, "type": "PTR"})
        ports = host.get("ports", [])
        if ports:
            ports_el = ET.SubElement(host_el, "ports")
            for port in ports:
                if not isinstance(port, dict):
                    raise ConversionFailed("Nmap port must be an object")
                port_el = ET.SubElement(
                    ports_el,
                    "port",
                    {
                        "protocol": _stringify(port.get("protocol", "tcp")) or "tcp",
                        "portid": str(port.get("port", 0)),
                    },
                )
                ET.SubElement(
                    port_el,
                    "state",
                    {"state": _stringify(port.get("state", "open")) or "open", "reason": "syn-ack"},
                )
                service_attrs: dict[str, str] = {}
                for key in ("service", "product", "version"):
                    value = _stringify(port.get(key, ""))
                    if value:
                        attr = "name" if key == "service" else key
                        service_attrs[attr] = value
                if service_attrs:
                    ET.SubElement(port_el, "service", service_attrs)
    try:
        ET.indent(root, space="  ")
    except AttributeError:  # pragma: no cover - Python < 3.9
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


# -- converters ----------------------------------------------------------

class SyslogConverter(Converter):
    name = "syslog-convert"
    sources = frozenset({"syslog", "json", "csv", "tsv"})
    targets = frozenset({"syslog", "json", "csv", "tsv"})
    cost = 3
    note = "Convert syslog entries to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("syslog", "json", "csv", "tsv")
        for target in ("syslog", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source, "syslog")
        _emit(rows, dst, target, "syslog")


class AccessLogConverter(Converter):
    name = "accesslog-convert"
    sources = frozenset({"accesslog", "json", "csv", "tsv"})
    targets = frozenset({"accesslog", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Apache/Nginx combined access logs to/from records"
    pairs = frozenset(
        (source, target)
        for source in ("accesslog", "json", "csv", "tsv")
        for target in ("accesslog", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source, "accesslog")
        _emit(rows, dst, target, "accesslog")


class HostsConverter(Converter):
    name = "hosts-convert"
    sources = frozenset({"hosts", "json", "csv", "tsv"})
    targets = frozenset({"hosts", "json", "csv", "tsv"})
    cost = 3
    note = "Convert hosts-file entries to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("hosts", "json", "csv", "tsv")
        for target in ("hosts", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source, "hosts")
        _emit(rows, dst, target, "hosts")


class ErrorLogConverter(Converter):
    name = "errorlog-convert"
    sources = frozenset({"errorlog", "json", "csv", "tsv"})
    targets = frozenset({"errorlog", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Apache/Nginx error logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("errorlog", "json", "csv", "tsv")
        for target in ("errorlog", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source, "errorlog")
        _emit(rows, dst, target, "errorlog")


class W3cLogConverter(Converter):
    name = "w3clog-convert"
    sources = frozenset({"w3clog", "json", "csv", "tsv"})
    targets = frozenset({"w3clog", "json", "csv", "tsv"})
    cost = 3
    note = "Convert W3C extended (IIS) logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("w3clog", "json", "csv", "tsv")
        for target in ("w3clog", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "w3clog":
            doc = _parse_w3clog(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            doc = _w3c_document(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _w3c_document(rows)
        if dst == "w3clog":
            _write_text(target, _write_w3clog(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(doc["records"], "\t" if dst == "tsv" else ","),
            )


class NetFlowConverter(Converter):
    name = "netflow-convert"
    sources = frozenset({"netflow"})
    targets = frozenset({"json", "csv", "tsv"})
    cost = 4
    note = "Decode NetFlow v5 export packets into JSON, CSV or TSV flow records"
    pairs = frozenset({("netflow", "json"), ("netflow", "csv"), ("netflow", "tsv")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "netflow":
            raise ConversionFailed(f"unsupported source format: {src}")
        rows = _parse_netflow(source.read_bytes())
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


class NmapConverter(Converter):
    name = "nmap-convert"
    sources = frozenset({"nmap", "json"})
    targets = frozenset({"nmap", "json"})
    cost = 3
    note = "Convert Nmap XML scan results to/from JSON"
    pairs = frozenset({("nmap", "json"), ("json", "nmap")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "nmap":
            doc = _parse_nmap(_read_text(source))
        elif src == "json":
            try:
                doc = _nmap_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "nmap":
            _write_text(target, _write_nmap(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


def _load(src: str, source: Path, kind: str) -> list[dict[str, object]]:
    if src == "json":
        return _as_rows(json.loads(_read_text(source)))
    if src in {"csv", "tsv"}:
        return _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
    parsers = {
        "syslog": _parse_syslog,
        "accesslog": _parse_accesslog,
        "hosts": _parse_hosts,
        "errorlog": _parse_errorlog,
    }
    return parsers[kind](_read_text(source))


def _emit(rows: list[dict[str, object]], dst: str, target: Path, kind: str) -> None:
    if dst == "json":
        _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    elif dst in {"csv", "tsv"}:
        _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
    elif kind == "syslog":
        _write_text(target, _write_syslog(rows))
    elif kind == "accesslog":
        _write_text(target, _write_accesslog(rows))
    elif kind == "hosts":
        _write_text(target, _write_hosts(rows))
    elif kind == "errorlog":
        _write_text(target, _write_errorlog(rows))
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (
    SyslogConverter(), AccessLogConverter(), HostsConverter(),
    ErrorLogConverter(), W3cLogConverter(), NetFlowConverter(),
    NmapConverter(),
):
    register(_converter)


# -- IBM QRadar LEEF -----------------------------------------------------

_LEEF_HEADER_FIELDS = ("leef_version", "vendor", "product", "product_version", "event_id")


def _leef_unescape(value: str, delimiter: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            nxt = value[index + 1]
            if nxt == "n":
                out.append("\n")
                index += 2
                continue
            if nxt == "r":
                out.append("\r")
                index += 2
                continue
            if nxt == "\\":
                out.append("\\")
                index += 2
                continue
            if nxt == delimiter:
                out.append(delimiter)
                index += 2
                continue
        out.append(char)
        index += 1
    return "".join(out)


def _leef_escape(value: str, delimiter: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace(delimiter, "\\" + delimiter)
    )


def _leef_split_attrs(text: str, delimiter: str) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            current.append(char)
            current.append(text[index + 1])
            index += 2
            continue
        if char == delimiter:
            chunks.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    chunks.append("".join(current))
    return chunks


def _leef_delimiter(token: str) -> str:
    token = token.strip()
    if not token:
        return "\t"
    if re.fullmatch(r"(?i)0x[0-9a-f]{2}", token):
        return chr(int(token[2:], 16))
    if token == r"\t":
        return "\t"
    if len(token) == 1:
        return token
    raise ConversionFailed(f"invalid LEEF delimiter: {token!r}")


def _parse_leef(text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        if not line.startswith("LEEF:"):
            raise ConversionFailed(f"invalid LEEF line: {line[:60]!r}")
        parts = line.split("|", 5)
        if len(parts) < 6:
            raise ConversionFailed("LEEF header requires five fields after LEEF:version")
        version = parts[0][len("LEEF:"):].strip()
        if not re.fullmatch(r"\d+\.\d+", version):
            raise ConversionFailed(f"invalid LEEF version: {version!r}")
        vendor, product, product_version, event_id = parts[1], parts[2], parts[3], parts[4]
        rest = parts[5]
        delimiter = "\t"
        if version.startswith("2."):
            if "|" in rest:
                delim_field, _, attrs = rest.partition("|")
            else:
                delim_field, attrs = rest, ""
            delimiter = _leef_delimiter(delim_field)
        else:
            attrs = rest
        attributes: dict[str, str] = {}
        if attrs:
            for chunk in _leef_split_attrs(attrs, delimiter):
                if not chunk:
                    continue
                if "=" not in chunk:
                    raise ConversionFailed(f"invalid LEEF attribute: {chunk!r}")
                key, _, value = chunk.partition("=")
                key = _leef_unescape(key.strip(), delimiter)
                if not key:
                    raise ConversionFailed("empty LEEF attribute key")
                attributes[key] = _leef_unescape(value, delimiter)
        events.append(
            {
                "leef_version": version,
                "vendor": vendor,
                "product": product,
                "product_version": product_version,
                "event_id": event_id,
                "delimiter": delimiter,
                "attributes": attributes,
            }
        )
        if len(events) > _MAX_ROWS:
            raise ConversionFailed("LEEF event limit exceeded")
    if not events:
        raise ConversionFailed("no LEEF events found")
    return events


def _leef_events(value: object) -> list[dict[str, object]]:
    raw_events = _as_rows(value)
    events: list[dict[str, object]] = []
    for item in raw_events:
        if not isinstance(item, dict):
            raise ConversionFailed("LEEF event must be an object")
        if isinstance(item.get("attributes"), dict):
            attributes = {
                str(key): _stringify(val) for key, val in item["attributes"].items()
            }
        else:
            attributes = {
                str(key): _stringify(val)
                for key, val in item.items()
                if key not in _LEEF_HEADER_FIELDS and key != "delimiter"
            }
        version = _stringify(item.get("leef_version", "1.0")).strip() or "1.0"
        if not re.fullmatch(r"\d+\.\d+", version):
            raise ConversionFailed(f"invalid LEEF version: {version!r}")
        delimiter = _stringify(item.get("delimiter", "\t"))
        if delimiter in {"", "\\t"}:
            delimiter = "\t"
        if len(delimiter) != 1:
            raise ConversionFailed("LEEF delimiter must be a single character")
        events.append(
            {
                "leef_version": version,
                "vendor": _stringify(item.get("vendor", "")),
                "product": _stringify(item.get("product", "")),
                "product_version": _stringify(item.get("product_version", "")),
                "event_id": _stringify(item.get("event_id", "")),
                "delimiter": delimiter,
                "attributes": attributes,
            }
        )
        if len(events) > _MAX_ROWS:
            raise ConversionFailed("LEEF event limit exceeded")
    if not events:
        raise ConversionFailed("no LEEF events to write")
    return events


def _leef_rows(events: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for event in events:
        row: dict[str, object] = {
            "leef_version": event["leef_version"],
            "vendor": event["vendor"],
            "product": event["product"],
            "product_version": event["product_version"],
            "event_id": event["event_id"],
            "delimiter": event["delimiter"],
        }
        for key, value in event["attributes"].items():
            row.setdefault(key, value)
        rows.append(row)
    return rows


def _write_leef(events: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for event in events:
        delimiter = event["delimiter"]
        header_fields = [
            f"LEEF:{event['leef_version']}",
            event["vendor"],
            event["product"],
            event["product_version"],
            event["event_id"],
        ]
        if any("|" in field or "\n" in field or "\r" in field for field in header_fields):
            raise ConversionFailed("LEEF header fields cannot contain '|' or newlines")
        attributes = event["attributes"]
        attr_text = delimiter.join(
            f"{_leef_escape(str(key), delimiter)}={_leef_escape(str(value), delimiter)}"
            for key, value in attributes.items()
        )
        header = "|".join(header_fields)
        if event["leef_version"].startswith("2."):
            delimiter_token = "0x09" if delimiter == "\t" else delimiter
            line = f"{header}|{delimiter_token}|{attr_text}"
        else:
            line = f"{header}|{attr_text}"
        lines.append(line.rstrip())
    if not lines:
        raise ConversionFailed("no LEEF events to write")
    return "\n".join(lines) + "\n"


class LeefConverter(Converter):
    name = "leef-convert"
    sources = frozenset({"leef", "json", "csv", "tsv"})
    targets = frozenset({"leef", "json", "csv", "tsv"})
    cost = 3
    note = "Convert IBM QRadar LEEF events to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("leef", "json", "csv", "tsv")
        for target in ("leef", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "leef":
            events = _parse_leef(_read_text(source))
        elif src == "json":
            try:
                events = _leef_events(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            events = _leef_events(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "leef":
            _write_text(target, _write_leef(events))
        elif dst == "json":
            _write_text(target, json.dumps(events, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(_leef_rows(events), "\t" if dst == "tsv" else ","),
            )


# -- Zeek TSV logs -------------------------------------------------------

def _zeek_unescape(text: str) -> str:
    return re.sub(
        r"\\x([0-9A-Fa-f]{2})",
        lambda match: chr(int(match.group(1), 16)),
        text,
    )


def _zeek_escape(text: str, separator: str) -> str:
    out: list[str] = []
    for char in text:
        if char == separator or char in "\r\n\t" or ord(char) < 32:
            out.append(f"\\x{ord(char):02x}")
        else:
            out.append(char)
    return "".join(out)


def _parse_zeek(text: str) -> dict[str, object]:
    meta = {
        "path": "",
        "separator": "\t",
        "set_separator": ",",
        "empty_field": "(empty)",
        "unset_field": "-",
    }
    fields: list[str] | None = None
    types: list[str] | None = None
    records: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line:
            continue
        if line.startswith("#"):
            body = line[1:]
            match = re.match(r"([a-z_]+)(?:[ \t]+(.*))?$", body)
            if not match:
                continue
            key = match.group(1)
            rest = (match.group(2) or "").strip()
            if key == "separator":
                meta["separator"] = _zeek_unescape(rest)
            elif key == "set_separator":
                meta["set_separator"] = _zeek_unescape(rest)
            elif key == "empty_field":
                meta["empty_field"] = rest
            elif key == "unset_field":
                meta["unset_field"] = rest
            elif key == "path":
                meta["path"] = rest
            elif key == "fields":
                separator = meta["separator"]
                if len(separator) != 1:
                    raise ConversionFailed("Zeek separator must be a single character")
                fields = rest.split(separator)
            elif key == "types":
                separator = meta["separator"]
                types = rest.split(separator)
            elif key == "close":
                break
            continue
        if fields is None:
            raise ConversionFailed("Zeek log record appears before the #fields header")
        separator = meta["separator"]
        if len(separator) != 1:
            raise ConversionFailed("Zeek separator must be a single character")
        values = line.split(separator)
        if len(values) != len(fields):
            raise ConversionFailed(
                f"Zeek record has {len(values)} fields, expected {len(fields)}"
            )
        records.append(dict(zip(fields, values)))
        if len(records) > _MAX_ROWS:
            raise ConversionFailed("Zeek record limit exceeded")
    if fields is None:
        raise ConversionFailed("Zeek log is missing the #fields header")
    if types is not None and len(types) != len(fields):
        raise ConversionFailed("Zeek #types header does not match #fields")
    return {
        "path": meta["path"],
        "separator": meta["separator"],
        "set_separator": meta["set_separator"],
        "empty_field": meta["empty_field"],
        "unset_field": meta["unset_field"],
        "fields": fields,
        "types": types or ["string"] * len(fields),
        "records": records,
    }


def _zeek_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("records"), list):
        raw_records = value["records"]
    elif isinstance(value, list):
        raw_records = value
        value = {}
    else:
        raise ConversionFailed("Zeek JSON must be an object with records or a list")
    assert isinstance(value, dict)
    raw_fields = value.get("fields")
    fields: list[str] = []
    if isinstance(raw_fields, list) and raw_fields:
        fields = [str(field) for field in raw_fields]
    else:
        for record in raw_records:
            if isinstance(record, dict):
                for key in record:
                    if str(key) not in fields:
                        fields.append(str(key))
    if not fields:
        raise ConversionFailed("Zeek output requires at least one field")
    raw_types = value.get("types")
    if isinstance(raw_types, list) and len(raw_types) == len(fields):
        types = [str(item) for item in raw_types]
    else:
        types = ["string"] * len(fields)
    separator = _stringify(value.get("separator", "\t"))
    if separator in {"", "\\t"}:
        separator = "\t"
    if len(separator) != 1:
        raise ConversionFailed("Zeek separator must be a single character")
    records: list[dict[str, object]] = []
    for raw in raw_records:
        if not isinstance(raw, dict):
            raise ConversionFailed("Zeek record must be an object")
        records.append({field: _stringify(raw.get(field, "")) for field in fields})
    return {
        "path": _stringify(value.get("path", "")),
        "separator": separator,
        "set_separator": _stringify(value.get("set_separator", ",")) or ",",
        "empty_field": _stringify(value.get("empty_field", "(empty)")) or "(empty)",
        "unset_field": _stringify(value.get("unset_field", "-")) or "-",
        "fields": fields,
        "types": types,
        "records": records,
    }


def _write_zeek(doc: dict[str, object]) -> str:
    separator = doc["separator"]
    lines = [
        "#separator " + ("\\x09" if separator == "\t" else separator),
        "#set_separator " + str(doc["set_separator"]),
        "#empty_field " + str(doc["empty_field"]),
        "#unset_field " + str(doc["unset_field"]),
    ]
    if doc["path"]:
        lines.append("#path " + str(doc["path"]))
    lines.append("#fields " + separator.join(doc["fields"]))
    lines.append("#types " + separator.join(doc["types"]))
    for record in doc["records"]:
        lines.append(
            separator.join(
                _zeek_escape(_stringify(record.get(field, "")), separator)
                for field in doc["fields"]
            )
        )
    lines.append("#close")
    return "\n".join(lines) + "\n"


class ZeekConverter(Converter):
    name = "zeek-convert"
    sources = frozenset({"zeek", "json", "csv", "tsv"})
    targets = frozenset({"zeek", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Zeek/Bro TSV network logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("zeek", "json", "csv", "tsv")
        for target in ("zeek", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "zeek":
            doc = _parse_zeek(_read_text(source))
        elif src == "json":
            try:
                doc = _zeek_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _zeek_document({"records": rows})
        if dst == "zeek":
            _write_text(target, _write_zeek(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(doc["records"], "\t" if dst == "tsv" else ","),
            )


# -- Snort / Suricata fast alerts ----------------------------------------

_SNORT_LINE = re.compile(
    r"^(?P<timestamp>\d{2}/\d{2}-\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
    r"\[\*\*\]\s+\[(?P<gid>\d+):(?P<sid>\d+):(?P<rev>\d+)\]\s+"
    r"(?P<message>.*?)\s+\[\*\*\]\s+"
    r"(?:\[Classification:\s*(?P<classification>.*?)\]\s+)?"
    r"\[Priority:\s*(?P<priority>\d+)\]\s+"
    r"\{(?P<protocol>[^}]+)\}\s+"
    r"(?P<source>\S+)\s+->\s+(?P<destination>\S+)\s*$"
)


def _snort_host_port(text: str) -> tuple[str, int]:
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            raise ConversionFailed(f"invalid Snort address: {text!r}")
        host = text[1:end]
        rest = text[end + 1:]
        if rest.startswith(":") and rest[1:].isdigit():
            return host, int(rest[1:])
        return host, 0
    if ":" in text:
        host, _, port = text.rpartition(":")
        if port.isdigit():
            return host, int(port)
    return text, 0


def _parse_snort(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _SNORT_LINE.match(line)
        if not match:
            raise ConversionFailed(f"invalid Snort alert line: {line[:80]!r}")
        data = match.groupdict()
        src_ip, src_port = _snort_host_port(data["source"])
        dst_ip, dst_port = _snort_host_port(data["destination"])
        rows.append(
            {
                "timestamp": data["timestamp"],
                "gid": int(data["gid"]),
                "sid": int(data["sid"]),
                "rev": int(data["rev"]),
                "message": data["message"],
                "classification": data["classification"] or "",
                "priority": int(data["priority"]),
                "protocol": data["protocol"],
                "src_ip": src_ip,
                "src_port": src_port,
                "dst_ip": dst_ip,
                "dst_port": dst_port,
            }
        )
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("Snort alert limit exceeded")
    if not rows:
        raise ConversionFailed("no Snort alerts found")
    return rows


def _snort_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            raise ConversionFailed("Snort alert must be an object")
        timestamp = _stringify(item.get("timestamp", "")).strip()
        if not re.fullmatch(r"\d{2}/\d{2}-\d{2}:\d{2}:\d{2}(?:\.\d+)?", timestamp):
            raise ConversionFailed(f"invalid Snort timestamp: {timestamp!r}")
        message = _stringify(item.get("message", "")).strip()
        if not message:
            raise ConversionFailed("Snort alert message is empty")
        try:
            gid = int(str(item.get("gid", 1)))
            sid = int(str(item.get("sid", 0)))
            rev = int(str(item.get("rev", 1)))
            priority = int(str(item.get("priority", 0)))
            src_port = int(str(item.get("src_port", 0)))
            dst_port = int(str(item.get("dst_port", 0)))
        except ValueError as exc:
            raise ConversionFailed(f"invalid numeric field in Snort alert: {exc}") from exc
        protocol = _stringify(item.get("protocol", "TCP")).strip() or "TCP"
        src_ip = _stringify(item.get("src_ip", "")).strip()
        dst_ip = _stringify(item.get("dst_ip", "")).strip()
        if not src_ip or not dst_ip:
            raise ConversionFailed("Snort alert requires src_ip and dst_ip")
        rows.append(
            {
                "timestamp": timestamp,
                "gid": gid,
                "sid": sid,
                "rev": rev,
                "message": message,
                "classification": _stringify(item.get("classification", "")),
                "priority": priority,
                "protocol": protocol,
                "src_ip": src_ip,
                "src_port": src_port,
                "dst_ip": dst_ip,
                "dst_port": dst_port,
            }
        )
    if not rows:
        raise ConversionFailed("no Snort alerts to write")
    return rows


def _snort_endpoint(ip: str, port: int) -> str:
    if ":" in ip:
        return f"[{ip}]:{port}"
    return f"{ip}:{port}"


def _write_snort(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        classification = f"[Classification: {row['classification']}] " if row["classification"] else ""
        lines.append(
            f"{row['timestamp']}  [**] [{row['gid']}:{row['sid']}:{row['rev']}] "
            f"{row['message']} [**] {classification}[Priority: {row['priority']}] "
            f"{{{row['protocol']}}} {_snort_endpoint(row['src_ip'], row['src_port'])} -> "
            f"{_snort_endpoint(row['dst_ip'], row['dst_port'])}"
        )
    if not lines:
        raise ConversionFailed("no Snort alerts to write")
    return "\n".join(lines) + "\n"


class SnortConverter(Converter):
    name = "snort-convert"
    sources = frozenset({"snort", "json", "csv", "tsv"})
    targets = frozenset({"snort", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Snort/Suricata fast alert logs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("snort", "json", "csv", "tsv")
        for target in ("snort", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "snort":
            rows = _parse_snort(_read_text(source))
        elif src == "json":
            try:
                rows = _snort_rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _snort_rows(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "snort":
            _write_text(target, _write_snort(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


for _converter in (LeefConverter(), ZeekConverter(), SnortConverter()):
    register(_converter)
