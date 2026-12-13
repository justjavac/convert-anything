"""Operations text formats: syslog, Apache/Nginx access logs and hosts files.

All parsers use the Python standard library and convert records to/from JSON,
CSV and TSV so log/host data can enter the wider graph. Every converter
declares explicit ``pairs``. Malformed input raises ConversionFailed instead
of writing an empty or invalid file.
"""

from __future__ import annotations

import json
import re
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


def _load(src: str, source: Path, kind: str) -> list[dict[str, object]]:
    if src == "json":
        return _as_rows(json.loads(_read_text(source)))
    if src in {"csv", "tsv"}:
        return _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
    parsers = {"syslog": _parse_syslog, "accesslog": _parse_accesslog, "hosts": _parse_hosts}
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
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (SyslogConverter(), AccessLogConverter(), HostsConverter()):
    register(_converter)
