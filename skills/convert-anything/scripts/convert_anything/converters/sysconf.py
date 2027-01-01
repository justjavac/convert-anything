"""System and network configuration formats.

Covers crontab, fstab, LDIF, desktop entries, systemd units, SSH client
configuration, DNS zone files and Windows Registry exports. These formats are
parsed into JSON/CSV/TSV records so configuration can be inspected, diffed and
regenerated. Parsers are standard library only and declare explicit ``pairs``;
malformed input raises ConversionFailed instead of emitting a syntactically
invalid file.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import shlex
import struct
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_ROWS = 200_000

_CRON_ENV = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_CRON_MACROS = {
    "@reboot", "@yearly", "@annually", "@monthly", "@weekly",
    "@daily", "@midnight", "@hourly",
}
_LDIF_ATTR = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(?:;[A-Za-z0-9-]+)*$")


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


def _as_list(value: object, keys: tuple[str, ...]) -> list[object]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in keys:
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
    raise ConversionFailed("expected a list of records")


# -- crontab -------------------------------------------------------------

def _parse_crontab(text: str) -> dict[str, object]:
    env: dict[str, str] = {}
    jobs: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        env_match = _CRON_ENV.match(line)
        if env_match and not line.startswith("@"):
            name = env_match.group(1)
            value = env_match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            env[name] = value
            continue
        if line.startswith("@"):
            parts = line.split(None, 1)
            if len(parts) < 2:
                raise ConversionFailed(f"crontab macro is missing a command: {line!r}")
            schedule, command = parts[0].lower(), parts[1].strip()
        else:
            parts = line.split(None, 5)
            if len(parts) < 6:
                raise ConversionFailed(f"crontab line must have 5 time fields and a command: {line!r}")
            schedule = " ".join(parts[:5])
            command = parts[5].strip()
        if not command:
            raise ConversionFailed("crontab job has an empty command")
        jobs.append({"schedule": schedule, "command": command})
        if len(jobs) > _MAX_ROWS:
            raise ConversionFailed("crontab job limit exceeded")
    if not jobs and not env:
        raise ConversionFailed("no crontab entries found")
    return {"env": env, "jobs": jobs}


def _crontab_data(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        env_raw = value.get("env", {})
        if env_raw is None:
            env_raw = {}
        if not isinstance(env_raw, dict):
            raise ConversionFailed("crontab env must be an object")
        env = {str(key): _stringify(item) for key, item in env_raw.items()}
        if "jobs" in value or "rows" in value or "entries" in value or "items" in value:
            raw_jobs = _as_list(value, ("jobs", "rows", "entries", "items"))
        elif "schedule" in value or "command" in value:
            raw_jobs = [value]
        else:
            raw_jobs = []
    else:
        env = {}
        raw_jobs = _as_list(value, ("jobs",))
    jobs: list[dict[str, object]] = []
    for item in raw_jobs:
        if not isinstance(item, dict):
            raise ConversionFailed("crontab job must be an object")
        schedule = _stringify(item.get("schedule", "")).strip()
        command = _stringify(item.get("command", "")).strip()
        if not schedule or not command:
            raise ConversionFailed("crontab job requires schedule and command")
        if "\n" in schedule or "\n" in command:
            raise ConversionFailed("crontab fields must be single-line")
        if schedule.startswith("@"):
            if schedule.lower() not in _CRON_MACROS:
                raise ConversionFailed(f"unknown crontab macro: {schedule!r}")
        elif len(schedule.split()) != 5:
            raise ConversionFailed(f"crontab schedule must have 5 fields: {schedule!r}")
        jobs.append({"schedule": schedule, "command": command})
    if not jobs and not env:
        raise ConversionFailed("no crontab entries to write")
    return {"env": env, "jobs": jobs}


def _write_crontab(data: dict[str, object]) -> str:
    lines: list[str] = []
    env = data.get("env", {})
    if isinstance(env, dict):
        for name, value in env.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
                raise ConversionFailed(f"invalid crontab variable name: {name!r}")
            lines.append(f"{name}={_stringify(value)}")
    jobs = data.get("jobs", [])
    if not isinstance(jobs, list):
        raise ConversionFailed("crontab jobs must be a list")
    for job in jobs:
        if not isinstance(job, dict):
            raise ConversionFailed("crontab job must be an object")
        schedule = _stringify(job.get("schedule", "")).strip()
        command = _stringify(job.get("command", "")).strip()
        lines.append(f"{schedule} {command}")
    if not lines:
        raise ConversionFailed("no crontab entries to write")
    return "\n".join(lines) + "\n"


class CrontabConverter(Converter):
    name = "crontab-convert"
    sources = frozenset({"crontab", "json", "csv", "tsv"})
    targets = frozenset({"crontab", "json", "csv", "tsv"})
    cost = 3
    note = "Convert crontab schedules and environment settings to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("crontab", "json", "csv", "tsv")
        for target in ("crontab", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "crontab":
            data = _parse_crontab(_read_text(source))
        elif src == "json":
            try:
                data = _crontab_data(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            data = _crontab_data(rows)
        if dst == "crontab":
            _write_text(target, _write_crontab(data))
        elif dst == "json":
            _write_text(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        else:
            jobs = data.get("jobs", [])
            if not isinstance(jobs, list) or not jobs:
                raise ConversionFailed("no crontab jobs to write")
            _write_text(target, _delimited(jobs, "\t" if dst == "tsv" else ","))


# -- fstab ---------------------------------------------------------------

def _parse_fstab(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 4 or len(parts) > 6:
            raise ConversionFailed(f"invalid fstab line: {raw!r}")
        device, mountpoint, fstype, options = parts[:4]
        dump = parts[4] if len(parts) > 4 else "0"
        passno = parts[5] if len(parts) > 5 else "0"
        rows.append({
            "device": device,
            "mountpoint": mountpoint,
            "fstype": fstype,
            "options": options,
            "dump": dump,
            "pass": passno,
        })
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("fstab row limit exceeded")
    if not rows:
        raise ConversionFailed("no fstab entries found")
    return rows


def _fstab_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_list(value, ("entries", "rows", "items", "mounts"))
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            raise ConversionFailed("fstab entry must be an object")
        aliases = {
            "device": ("device", "fs_spec", "spec"),
            "mountpoint": ("mountpoint", "fs_file", "dir"),
            "fstype": ("fstype", "fs_vfstype", "type"),
            "options": ("options", "fs_mntops", "mntops"),
            "dump": ("dump", "fs_freq", "freq"),
            "pass": ("pass", "fs_passno", "passno"),
        }
        row: dict[str, object] = {}
        for name, keys in aliases.items():
            for key in keys:
                if key in item and _stringify(item[key]).strip():
                    row[name] = _stringify(item[key]).strip()
                    break
        if not all(row.get(name) for name in ("device", "mountpoint", "fstype")):
            raise ConversionFailed("fstab entry requires device, mountpoint and fstype")
        row.setdefault("options", "defaults")
        row.setdefault("dump", "0")
        row.setdefault("pass", "0")
        for name in ("device", "mountpoint", "fstype", "options", "dump", "pass"):
            if any(char.isspace() for char in str(row[name])) or "\n" in str(row[name]):
                raise ConversionFailed(f"fstab {name} must not contain whitespace")
        rows.append(row)
    if not rows:
        raise ConversionFailed("no fstab entries to write")
    return rows


def _write_fstab(rows: list[dict[str, object]]) -> str:
    lines = [
        f"{row['device']} {row['mountpoint']} {row['fstype']} {row['options']} {row['dump']} {row['pass']}"
        for row in rows
    ]
    return "\n".join(lines) + "\n"


class FstabConverter(Converter):
    name = "fstab-convert"
    sources = frozenset({"fstab", "json", "csv", "tsv"})
    targets = frozenset({"fstab", "json", "csv", "tsv"})
    cost = 3
    note = "Convert fstab mount tables to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("fstab", "json", "csv", "tsv")
        for target in ("fstab", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "fstab":
            rows = _parse_fstab(_read_text(source))
        elif src == "json":
            try:
                rows = _fstab_rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _fstab_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "fstab":
            _write_text(target, _write_fstab(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- LDIF ----------------------------------------------------------------

def _ldif_unfold(text: str) -> list[list[str]]:
    entries: list[list[str]] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            if current:
                entries.append(current)
                current = []
            continue
        if line.startswith(" ") and current:
            current[-1] += line[1:]
            continue
        if line.startswith("#"):
            continue
        current.append(line)
    if current:
        entries.append(current)
    return entries


def _parse_ldif(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for lines in _ldif_unfold(text):
        entry: dict[str, object] = {}
        for line in lines:
            if ":" not in line:
                raise ConversionFailed(f"invalid LDIF line: {line!r}")
            name, rest = line.split(":", 1)
            name = name.strip()
            if not name or not _LDIF_ATTR.match(name):
                raise ConversionFailed(f"invalid LDIF attribute name: {name!r}")
            if rest.startswith(":"):
                payload = rest[1:].strip()
                try:
                    raw = base64.b64decode(payload.encode("ascii"), validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ConversionFailed(f"invalid LDIF base64 value for {name}") from exc
                value = raw.decode("utf-8", errors="replace")
            elif rest.startswith("<"):
                raise ConversionFailed("LDIF URL values are not supported")
            else:
                value = rest[1:] if rest.startswith(" ") else rest
            if name.lower() == "version" and len(lines) == 1:
                entry = {}
                break
            if name.lower() == "dn":
                if "dn" in entry:
                    raise ConversionFailed("LDIF entry has more than one dn")
                entry["dn"] = value
            else:
                existing = entry.get(name)
                if isinstance(existing, list):
                    existing.append(value)
                else:
                    entry[name] = [value]
        if not entry:
            continue
        if "dn" not in entry:
            raise ConversionFailed("LDIF entry is missing a dn")
        records.append(entry)
        if len(records) > _MAX_ROWS:
            raise ConversionFailed("LDIF entry limit exceeded")
    if not records:
        raise ConversionFailed("no LDIF entries found")
    return records


def _ldif_records(value: object) -> list[dict[str, object]]:
    raw_entries = _as_list(value, ("entries", "records", "items"))
    records: list[dict[str, object]] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ConversionFailed("LDIF entry must be an object")
        dn = _stringify(item.get("dn", "")).strip()
        if not dn:
            raise ConversionFailed("LDIF entry requires a dn")
        record: dict[str, object] = {"dn": dn}
        for name, raw_value in item.items():
            if str(name).lower() == "dn":
                continue
            attr = str(name)
            if not _LDIF_ATTR.match(attr):
                raise ConversionFailed(f"invalid LDIF attribute name: {attr!r}")
            if isinstance(raw_value, list):
                values = [_stringify(entry) for entry in raw_value]
            elif raw_value is None:
                values = []
            else:
                values = [_stringify(raw_value)]
            if values:
                record[attr] = values
        records.append(record)
    if not records:
        raise ConversionFailed("no LDIF entries to write")
    return records


def _ldif_encode_value(value: str) -> str:
    raw = value.encode("utf-8")
    needs_base64 = (
        not value
        or value[0] in {" ", ":", "<"}
        or any(byte < 0x20 or byte >= 0x7F for byte in raw)
        or value != value.strip()
    )
    if needs_base64:
        return ":: " + base64.b64encode(raw).decode("ascii")
    return ": " + value


def _write_ldif(records: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for record in records:
        lines = ["dn" + _ldif_encode_value(_stringify(record.get("dn", "")))]
        for name, raw_value in record.items():
            if str(name).lower() == "dn":
                continue
            values = raw_value if isinstance(raw_value, list) else [raw_value]
            for value in values:
                lines.append(str(name) + _ldif_encode_value(_stringify(value)))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _ldif_rows(records: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for record in records:
        row: dict[str, object] = {"dn": record.get("dn", "")}
        for name, value in record.items():
            if str(name).lower() == "dn":
                continue
            if isinstance(value, list):
                row[str(name)] = "; ".join(_stringify(item) for item in value)
            else:
                row[str(name)] = _stringify(value)
        rows.append(row)
    return rows


def _ldif_records_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for row in rows:
        item = dict(row)
        dn = _stringify(item.pop("dn", "")).strip()
        if not dn:
            raise ConversionFailed("LDIF row requires a dn column")
        record: dict[str, object] = {"dn": dn}
        for name, value in item.items():
            if value in (None, ""):
                continue
            record[str(name)] = [_stringify(value)]
        records.append(record)
    if not records:
        raise ConversionFailed("no LDIF entries to write")
    return records


class LdifConverter(Converter):
    name = "ldif-convert"
    sources = frozenset({"ldif", "json", "csv", "tsv"})
    targets = frozenset({"ldif", "json", "csv", "tsv"})
    cost = 3
    note = "Convert LDIF directory entries to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ldif", "json", "csv", "tsv")
        for target in ("ldif", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ldif":
            records = _parse_ldif(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            records = _ldif_records(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            records = _ldif_records_from_rows(rows)
        if dst == "ldif":
            _write_text(target, _write_ldif(records))
        elif dst == "json":
            _write_text(target, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_ldif_rows(records), "\t" if dst == "tsv" else ","))


# -- desktop entries -----------------------------------------------------

def _parse_desktop(text: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            if not name:
                raise ConversionFailed("empty desktop section name")
            current = sections.setdefault(name, {})
            continue
        if current is None:
            raise ConversionFailed("desktop entry key outside a section")
        if "=" not in line:
            raise ConversionFailed(f"invalid desktop entry line: {line!r}")
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            raise ConversionFailed("empty desktop entry key")
        current[key] = value.strip()
    if not sections:
        raise ConversionFailed("no desktop entries found")
    if "Desktop Entry" not in sections:
        raise ConversionFailed("desktop file is missing [Desktop Entry]")
    return sections


def _desktop_sections(value: object) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        raise ConversionFailed("desktop JSON must be an object of sections")
    sections: dict[str, dict[str, str]] = {}
    for section, fields in value.items():
        if not isinstance(fields, dict):
            raise ConversionFailed(f"desktop section {section!r} must be an object")
        bucket: dict[str, str] = {}
        for key, item in fields.items():
            if "\n" in str(key) or "=" in str(key) or not str(key).strip():
                raise ConversionFailed(f"invalid desktop key: {key!r}")
            text = _stringify(item)
            if "\n" in text:
                raise ConversionFailed(f"desktop value for {key!r} must be single-line")
            bucket[str(key).strip()] = text
        sections[str(section).strip()] = bucket
    if "Desktop Entry" not in sections:
        raise ConversionFailed("desktop file is missing [Desktop Entry]")
    return sections


def _desktop_rows(sections: dict[str, dict[str, str]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for section, fields in sections.items():
        for key, value in fields.items():
            rows.append({"section": section, "key": key, "value": value})
    return rows


def _desktop_from_rows(rows: list[dict[str, object]]) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    for row in rows:
        section = _stringify(row.get("section", "")).strip()
        key = _stringify(row.get("key", "")).strip()
        if not section or not key:
            raise ConversionFailed("desktop row requires section and key")
        value = _stringify(row.get("value", ""))
        sections.setdefault(section, {})[key] = value
    if not sections:
        raise ConversionFailed("no desktop entries to write")
    if "Desktop Entry" not in sections:
        raise ConversionFailed("desktop file is missing [Desktop Entry]")
    return sections


def _write_desktop(sections: dict[str, dict[str, str]]) -> str:
    blocks: list[str] = []
    for section, fields in sections.items():
        lines = [f"[{section}]"]
        for key, value in fields.items():
            lines.append(f"{key}={value}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class DesktopConverter(Converter):
    name = "desktop-convert"
    sources = frozenset({"desktop", "json", "csv", "tsv"})
    targets = frozenset({"desktop", "json", "csv", "tsv"})
    cost = 3
    note = "Convert freedesktop .desktop entries to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("desktop", "json", "csv", "tsv")
        for target in ("desktop", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "desktop":
            sections = _parse_desktop(_read_text(source))
        elif src == "json":
            try:
                sections = _desktop_sections(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            sections = _desktop_from_rows(rows)
        if dst == "desktop":
            _write_text(target, _write_desktop(sections))
        elif dst == "json":
            _write_text(target, json.dumps(sections, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_desktop_rows(sections), "\t" if dst == "tsv" else ","))


# -- systemd units -------------------------------------------------------

_SYSTEMD_SECTION = re.compile(r"^\[([^\[\]]+)\]$")
_SYSTEMD_ASSIGN = re.compile(r"^([A-Za-z0-9_.@-]+)\s*=\s*(.*)$")


def _systemd_add(section: dict[str, object], key: str, value: str) -> None:
    if key in section:
        existing = section[key]
        if isinstance(existing, list):
            existing.append(value)
        else:
            section[key] = [existing, value]
    else:
        section[key] = value


def _parse_systemd(text: str) -> dict[str, dict[str, object]]:
    logical: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        line = raw.rstrip("\r").strip()
        buffer = f"{buffer} {line}".strip() if buffer else line
        if buffer.endswith("\\"):
            buffer = buffer[:-1].rstrip()
            continue
        logical.append(buffer)
        buffer = ""
    if buffer:
        logical.append(buffer)
    sections: dict[str, dict[str, object]] = {}
    current: dict[str, object] | None = None
    for line in logical:
        if not line or line.startswith(("#", ";")):
            continue
        section_match = _SYSTEMD_SECTION.match(line)
        if section_match:
            name = section_match.group(1).strip()
            current = sections.setdefault(name, {})
            continue
        assign = _SYSTEMD_ASSIGN.match(line)
        if not assign:
            raise ConversionFailed(f"invalid systemd unit line: {line!r}")
        if current is None:
            raise ConversionFailed("systemd assignment before the first section")
        _systemd_add(current, assign.group(1), assign.group(2))
    if not sections:
        raise ConversionFailed("no systemd sections found")
    return sections


def _systemd_sections(value: object) -> dict[str, dict[str, object]]:
    if not isinstance(value, dict):
        raise ConversionFailed("systemd JSON must be an object of sections")
    sections: dict[str, dict[str, object]] = {}
    for section, fields in value.items():
        if not isinstance(fields, dict):
            raise ConversionFailed(f"systemd section {section!r} must be an object")
        normalized: dict[str, object] = {}
        for key, item in fields.items():
            if isinstance(item, list):
                normalized[str(key)] = ["" if element is None else str(element) for element in item]
            elif item is None:
                normalized[str(key)] = ""
            elif isinstance(item, dict):
                raise ConversionFailed(f"systemd key {key!r} cannot hold an object")
            else:
                normalized[str(key)] = str(item)
        sections[str(section)] = normalized
    if not sections:
        raise ConversionFailed("no systemd sections to write")
    return sections


def _systemd_rows(sections: dict[str, dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for section, fields in sections.items():
        for key, value in fields.items():
            if isinstance(value, list):
                for item in value:
                    rows.append({"section": section, "key": key, "value": item})
            else:
                rows.append({"section": section, "key": key, "value": value})
    return rows


def _systemd_from_rows(rows: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    sections: dict[str, dict[str, object]] = {}
    for row in rows:
        section = _stringify(row.get("section", "")).strip()
        key = _stringify(row.get("key", "")).strip()
        if not section or not key:
            continue
        value = _stringify(row.get("value", ""))
        _systemd_add(sections.setdefault(section, {}), key, value)
    if not sections:
        raise ConversionFailed("no systemd rows found")
    return sections


def _write_systemd(sections: dict[str, dict[str, object]]) -> str:
    blocks: list[str] = []
    for section, fields in sections.items():
        lines = [f"[{section}]"]
        for key, value in fields.items():
            if isinstance(value, list):
                for item in value:
                    lines.append(f"{key}={item}")
            else:
                lines.append(f"{key}={value}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class SystemdConverter(Converter):
    name = "systemd-convert"
    sources = frozenset({"systemd", "json", "csv", "tsv"})
    targets = frozenset({"systemd", "json", "csv", "tsv"})
    cost = 3
    note = "Convert systemd unit files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("systemd", "json", "csv", "tsv")
        for target in ("systemd", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "systemd":
            sections = _parse_systemd(_read_text(source))
        elif src == "json":
            try:
                sections = _systemd_sections(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            sections = _systemd_from_rows(rows)
        if dst == "systemd":
            _write_text(target, _write_systemd(sections))
        elif dst == "json":
            _write_text(target, json.dumps(sections, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_systemd_rows(sections), "\t" if dst == "tsv" else ","))


# -- SSH client configuration --------------------------------------------

def _parse_sshconfig(text: str) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^(\S+)(?:\s*=\s*|\s+)(.*)$", line)
        if match:
            keyword, rest = match.group(1), match.group(2).strip()
        else:
            keyword, rest = line, ""
        lowered = keyword.lower()
        if lowered in {"host", "match"}:
            patterns = rest.split()
            if lowered == "host" and not patterns:
                raise ConversionFailed("SSH config Host requires at least one pattern")
            if lowered == "match" and not patterns:
                raise ConversionFailed("SSH config Match requires a criterion")
            current = {
                "match": "Host" if lowered == "host" else "Match",
                "patterns": patterns,
                "options": {},
            }
            blocks.append(current)
            continue
        if current is None:
            current = {"match": "Global", "patterns": [], "options": {}}
            blocks.append(current)
        value = rest.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        options = current["options"]
        if isinstance(options, dict):
            if keyword in options:
                existing = options[keyword]
                if isinstance(existing, list):
                    existing.append(value)
                else:
                    options[keyword] = [existing, value]
            else:
                options[keyword] = value
    if not blocks:
        raise ConversionFailed("no SSH config blocks found")
    return blocks


def _sshconfig_blocks(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("blocks"), list):
            value = value["blocks"]
        elif "options" in value or "match" in value:
            value = [value]
        else:
            raise ConversionFailed("SSH config JSON needs a list of blocks")
    if not isinstance(value, list):
        raise ConversionFailed("SSH config JSON must be a list of blocks")
    blocks: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("SSH config block must be an object")
        match = str(item.get("match", "Host")).strip() or "Global"
        normalized = {"host": "Host", "match": "Match", "global": "Global"}.get(match.lower())
        if normalized is None:
            raise ConversionFailed(f"invalid SSH config block kind: {match!r}")
        raw_patterns = item.get("patterns", [])
        if isinstance(raw_patterns, str):
            raw_patterns = raw_patterns.split()
        if not isinstance(raw_patterns, list):
            raise ConversionFailed("SSH config patterns must be a list")
        patterns = [str(pattern).strip() for pattern in raw_patterns if str(pattern).strip()]
        if normalized == "Host" and not patterns:
            raise ConversionFailed("SSH config Host block requires patterns")
        raw_options = item.get("options", {})
        if not isinstance(raw_options, dict):
            raise ConversionFailed("SSH config options must be an object")
        options: dict[str, object] = {}
        for key, option in raw_options.items():
            name = str(key).strip()
            if not name:
                continue
            if isinstance(option, list):
                options[name] = ["" if element is None else str(element) for element in option]
            elif option is None:
                options[name] = ""
            else:
                options[name] = str(option)
        blocks.append({"match": normalized, "patterns": patterns, "options": options})
    if not blocks:
        raise ConversionFailed("no SSH config blocks to write")
    return blocks


def _write_sshconfig(blocks: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for index, block in enumerate(blocks):
        match = str(block.get("match", "Global"))
        if match != "Global":
            patterns = block.get("patterns", [])
            if not isinstance(patterns, list) or not patterns:
                raise ConversionFailed(f"SSH config {match} block requires patterns")
            lines.append(f"{match} {' '.join(str(pattern) for pattern in patterns)}")
        options = block.get("options", {})
        if not isinstance(options, dict):
            raise ConversionFailed("invalid SSH config options")
        for key, value in options.items():
            if isinstance(value, list):
                for item in value:
                    lines.append(f"    {key} {item}")
            else:
                lines.append(f"    {key} {value}")
        if index != len(blocks) - 1:
            lines.append("")
    if not lines:
        raise ConversionFailed("no SSH config blocks to write")
    return "\n".join(lines).strip("\n") + "\n"


class SshConfigConverter(Converter):
    name = "sshconfig-convert"
    sources = frozenset({"sshconfig", "json"})
    targets = frozenset({"sshconfig", "json"})
    cost = 3
    note = "Convert OpenSSH client configuration to/from JSON"
    pairs = frozenset({("sshconfig", "json"), ("json", "sshconfig")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sshconfig":
            blocks = _parse_sshconfig(_read_text(source))
        elif src == "json":
            try:
                blocks = _sshconfig_blocks(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(blocks, ensure_ascii=False, indent=2) + "\n")
        elif dst == "sshconfig":
            _write_text(target, _write_sshconfig(blocks))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- DNS zone files ------------------------------------------------------

_DNS_TTL_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_DNS_RR_NAME_TYPES = {"CNAME", "NS", "PTR", "DNAME"}


def _dns_ttl(token: str) -> int:
    value = token.strip().lower()
    if value.isdigit():
        return int(value)
    total = 0
    position = 0
    for match in re.finditer(r"(\d+)([smhdw])", value):
        if match.start() != position:
            raise ConversionFailed(f"invalid DNS TTL: {token!r}")
        total += int(match.group(1)) * _DNS_TTL_UNITS[match.group(2)]
        position = match.end()
    if position != len(value) or position == 0:
        raise ConversionFailed(f"invalid DNS TTL: {token!r}")
    return total


def _dns_strip(text: str) -> str:
    output: list[str] = []
    in_quote = False
    in_comment = False
    escape = False
    depth = 0
    for char in text:
        if in_comment:
            if char == "\n":
                in_comment = False
                if depth == 0:
                    output.append("\n")
            continue
        if escape:
            output.append(char)
            escape = False
            continue
        if char == "\\":
            output.append(char)
            escape = True
            continue
        if char == '"':
            in_quote = not in_quote
            output.append(char)
            continue
        if not in_quote:
            if char == ";":
                in_comment = True
                continue
            if char == "(":
                depth += 1
                output.append(" ")
                continue
            if char == ")":
                depth = max(depth - 1, 0)
                output.append(" ")
                continue
            if char == "\r":
                continue
            if char == "\n":
                output.append(" " if depth > 0 else "\n")
                continue
        output.append(char)
    return "".join(output)


def _dns_fqdn(name: str, origin: str) -> str:
    if name == "@":
        return origin or "@"
    if name.endswith(".") or not origin:
        return name
    return f"{name}.{origin}"


def _dns_qualify(name: str, origin: str) -> str:
    if name == "@":
        return origin or "@"
    if name.endswith(".") or not origin:
        return name
    return f"{name}.{origin}"


def _dns_rdata(rtype: str, tokens: list[str], origin: str) -> str:
    if rtype == "TXT":
        return " ".join(tokens)
    if rtype in _DNS_RR_NAME_TYPES and tokens:
        return _dns_qualify(tokens[0], origin)
    if rtype == "MX" and len(tokens) >= 2:
        return f"{tokens[0]} {_dns_qualify(tokens[1], origin)}"
    if rtype == "SRV" and len(tokens) >= 4:
        return f"{tokens[0]} {tokens[1]} {tokens[2]} {_dns_qualify(tokens[3], origin)}"
    if rtype == "SOA" and len(tokens) >= 2:
        qualified = [_dns_qualify(tokens[0], origin), _dns_qualify(tokens[1], origin)]
        return " ".join(qualified + tokens[2:])
    return " ".join(tokens)


def _parse_dns(text: str) -> list[dict[str, object]]:
    origin = ""
    default_ttl: int | None = None
    last_name = ""
    records: list[dict[str, object]] = []
    for line in _dns_strip(text).splitlines():
        if not line.strip():
            continue
        try:
            tokens = shlex.split(line, comments=False, posix=True)
        except ValueError as exc:
            raise ConversionFailed(f"invalid DNS zone line: {line!r}") from exc
        if not tokens:
            continue
        if tokens[0].startswith("$"):
            directive = tokens[0].upper()
            if directive == "$ORIGIN" and len(tokens) >= 2:
                origin = tokens[1] if tokens[1].endswith(".") else tokens[1] + "."
            elif directive == "$TTL" and len(tokens) >= 2:
                default_ttl = _dns_ttl(tokens[1])
            elif directive == "$INCLUDE":
                raise ConversionFailed("$INCLUDE is not supported in DNS zone files")
            else:
                raise ConversionFailed(f"unsupported DNS zone directive: {tokens[0]!r}")
            continue
        inherited = line[:1].isspace()
        index = 0
        if inherited:
            if not last_name:
                raise ConversionFailed("DNS record inherits an owner before any record")
            name = last_name
        else:
            name = tokens[index]
            index += 1
        ttl: int | None = None
        rclass = "IN"
        for _ in range(2):
            if index >= len(tokens):
                break
            token = tokens[index]
            if re.fullmatch(r"\d+[smhdwSMHDW]?(?:\d+[smhdwSMHDW]?)*", token):
                ttl = _dns_ttl(token)
                index += 1
            elif token.upper() in {"IN", "CH", "HS", "CS"}:
                rclass = token.upper()
                index += 1
            else:
                break
        if index >= len(tokens):
            raise ConversionFailed(f"DNS record is missing a record type: {line!r}")
        rtype = tokens[index].upper()
        index += 1
        if not re.fullmatch(r"[A-Z][A-Z0-9]*", rtype):
            raise ConversionFailed(f"invalid DNS record type: {rtype!r}")
        rdata = tokens[index:]
        if not rdata:
            raise ConversionFailed(f"DNS record {rtype} has no data: {line!r}")
        if ttl is None:
            ttl = default_ttl
        name = _dns_fqdn(name, origin)
        records.append(
            {
                "name": name,
                "ttl": ttl,
                "class": rclass,
                "type": rtype,
                "data": _dns_rdata(rtype, rdata, origin),
            }
        )
        last_name = name
        if len(records) > _MAX_ROWS:
            raise ConversionFailed("DNS record limit exceeded")
    if not records:
        raise ConversionFailed("no DNS records found")
    return records


def _dns_records(value: object) -> list[dict[str, object]]:
    raw_rows = _as_list(value, ("records", "rows", "items"))
    records: list[dict[str, object]] = []
    for row in raw_rows:
        if not isinstance(row, dict):
            raise ConversionFailed("DNS record must be an object")
        name = _stringify(row.get("name", "")).strip()
        rtype = _stringify(row.get("type", "")).strip().upper()
        data = _stringify(row.get("data", "")).strip()
        if not name or not rtype or not data:
            raise ConversionFailed("DNS record requires name, type and data")
        if not re.fullmatch(r"[A-Z][A-Z0-9]*", rtype):
            raise ConversionFailed(f"invalid DNS record type: {rtype!r}")
        raw_ttl = row.get("ttl")
        ttl: int | None = None
        if raw_ttl not in (None, ""):
            try:
                ttl = _dns_ttl(str(raw_ttl))
            except ConversionFailed:
                raise
        rclass = _stringify(row.get("class", "")).strip().upper() or "IN"
        if rclass not in {"IN", "CH", "HS", "CS"}:
            raise ConversionFailed(f"invalid DNS class: {rclass!r}")
        records.append({"name": name, "ttl": ttl, "class": rclass, "type": rtype, "data": data})
    if not records:
        raise ConversionFailed("no DNS records to write")
    return records


def _write_dns(records: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for record in records:
        parts = [str(record["name"])]
        if record.get("ttl") is not None:
            parts.append(str(int(record["ttl"])))
        parts.append(str(record.get("class", "IN")))
        rtype = str(record["type"])
        data = str(record["data"])
        parts.append(rtype)
        if rtype == "TXT":
            escaped = data.replace("\\", "\\\\").replace('"', '\\"')
            parts.append(f'"{escaped}"')
        elif rtype == "CAA":
            fields = data.split(None, 2)
            if len(fields) == 3:
                value = fields[2]
                if not (len(value) >= 2 and value[0] == value[-1] == '"'):
                    value = '"' + value.replace('"', '\\"') + '"'
                parts.extend(fields[:2])
                parts.append(value)
            else:
                parts.append(data)
        else:
            parts.append(data)
        lines.append(" ".join(parts))
    return "\n".join(lines) + "\n"


class DnsConverter(Converter):
    name = "dns-convert"
    sources = frozenset({"dns", "json", "csv", "tsv"})
    targets = frozenset({"dns", "json", "csv", "tsv"})
    cost = 3
    note = "Convert DNS zone files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("dns", "json", "csv", "tsv")
        for target in ("dns", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dns":
            records = _parse_dns(_read_text(source))
        elif src == "json":
            try:
                records = _dns_records(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            records = _dns_records(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "dns":
            _write_text(target, _write_dns(records))
        elif dst == "json":
            _write_text(target, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(records, "\t" if dst == "tsv" else ","))


# -- Windows Registry (.reg) ---------------------------------------------

_REG_HEADER = re.compile(r"^(?:Windows Registry Editor Version 5\.00|REGEDIT4)$", re.IGNORECASE)
_REG_SECTION = re.compile(r"^\[(-?[^\]]+)\]$")
_REG_VALUE = re.compile(r'^(?:"((?:[^"\\]|\\.)*)"|(@))\s*=\s*(.+)$')
_REG_TYPES = {"sz", "expand_sz", "multi_sz", "dword", "qword", "hex"}


def _reg_unescape(text: str) -> str:
    return re.sub(
        r"\\(.)",
        lambda match: {"n": "\n", "r": "\r", "t": "\t", "0": "\0"}.get(
            match.group(1), match.group(1)
        ),
        text,
    )


def _reg_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _reg_bytes(raw: str) -> bytes:
    items = [item.strip() for item in raw.split(",") if item.strip()]
    values: list[int] = []
    for item in items:
        try:
            value = int(item, 16)
        except ValueError as exc:
            raise ConversionFailed(f"invalid registry hex byte: {item!r}") from exc
        if not 0 <= value <= 255:
            raise ConversionFailed(f"registry hex byte out of range: {item!r}")
        values.append(value)
    return bytes(values)


def _reg_parse_data(raw: str) -> dict[str, object]:
    data = raw.strip()
    if data.startswith('"'):
        match = re.match(r'^"((?:[^"\\]|\\.)*)"$', data)
        if not match:
            raise ConversionFailed(f"invalid registry string value: {raw!r}")
        return {"type": "sz", "data": _reg_unescape(match.group(1))}
    if data.lower().startswith("dword:"):
        try:
            value = int(data[6:].strip(), 16)
        except ValueError as exc:
            raise ConversionFailed(f"invalid registry dword: {raw!r}") from exc
        return {"type": "dword", "data": value & 0xFFFFFFFF}
    if data.lower().startswith("hex:"):
        return {"type": "hex", "data": data[4:].strip().lower()}
    hex_match = re.match(r"^hex\(([0-9a-fA-F]+)\):(.*)$", data, re.IGNORECASE)
    if hex_match:
        subtype = hex_match.group(1).lower()
        payload = _reg_bytes(hex_match.group(2))
        if subtype == "b":
            if len(payload) != 8:
                raise ConversionFailed("registry qword requires 8 bytes")
            return {"type": "qword", "data": struct.unpack("<Q", payload)[0]}
        text_value = payload.decode("utf-16-le", errors="replace")
        if subtype == "1":
            return {"type": "sz", "data": text_value.rstrip("\x00")}
        if subtype == "2":
            return {"type": "expand_sz", "data": text_value.rstrip("\x00")}
        if subtype == "7":
            parts = text_value.split("\x00")
            while parts and parts[-1] == "":
                parts.pop()
            return {"type": "multi_sz", "data": parts}
        return {"type": "hex", "data": hex_match.group(2).strip().lower()}
    raise ConversionFailed(f"unsupported registry value data: {raw!r}")


def _parse_reg(text: str) -> dict[str, dict[str, dict[str, object]]]:
    logical: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        line = raw.rstrip("\r").strip()
        if not line or line.startswith(";"):
            if buffer:
                raise ConversionFailed("dangling registry line continuation")
            continue
        buffer = f"{buffer}{line}" if buffer else line
        if buffer.endswith("\\"):
            buffer = buffer[:-1]
            continue
        logical.append(buffer)
        buffer = ""
    if buffer:
        logical.append(buffer)
    if not logical:
        raise ConversionFailed("empty Windows Registry file")
    if not _REG_HEADER.match(logical[0].strip()):
        raise ConversionFailed("not a Windows Registry export (missing version header)")
    sections: dict[str, dict[str, dict[str, object]]] = {}
    current: dict[str, dict[str, object]] | None = None
    for line in logical[1:]:
        if line.startswith("["):
            match = _REG_SECTION.match(line)
            if not match:
                raise ConversionFailed(f"invalid registry key section: {line!r}")
            current = sections.setdefault(match.group(1).strip(), {})
            continue
        value_match = _REG_VALUE.match(line)
        if not value_match:
            raise ConversionFailed(f"invalid registry value line: {line!r}")
        if current is None:
            raise ConversionFailed("registry value before any key section")
        name = "@" if value_match.group(2) == "@" else _reg_unescape(value_match.group(1))
        current[name] = _reg_parse_data(value_match.group(3))
    if not sections:
        raise ConversionFailed("no registry key sections found")
    return sections


def _reg_value(name: str, item: object) -> dict[str, object]:
    if isinstance(item, dict) and "type" in item:
        kind = str(item.get("type", "")).strip().lower()
        if kind not in _REG_TYPES:
            raise ConversionFailed(f"invalid registry value type for {name!r}: {kind!r}")
        data = item.get("data")
    elif isinstance(item, str):
        kind, data = "sz", item
    elif isinstance(item, bool):
        raise ConversionFailed(f"registry value {name!r} cannot be boolean")
    elif isinstance(item, int):
        kind, data = "dword", item
    elif isinstance(item, list):
        kind, data = "multi_sz", item
    else:
        raise ConversionFailed(f"registry value {name!r} has an unsupported JSON shape")
    if kind in {"dword", "qword"}:
        if isinstance(data, bool) or data in (None, ""):
            raise ConversionFailed(f"registry {kind} value {name!r} requires an integer")
        try:
            number = int(str(data), 0) if not isinstance(data, int) else data
        except ValueError as exc:
            raise ConversionFailed(f"registry {kind} value {name!r} must be an integer") from exc
        limit = 0xFFFFFFFF if kind == "dword" else 0xFFFFFFFFFFFFFFFF
        if not 0 <= number <= limit:
            raise ConversionFailed(f"registry {kind} value {name!r} is out of range")
        data = number
    elif kind == "multi_sz":
        if isinstance(data, str):
            data = [data]
        if not isinstance(data, list):
            raise ConversionFailed(f"registry multi_sz value {name!r} must be a list")
        data = [str(item) for item in data]
    else:
        data = "" if data is None else str(data)
    return {"type": kind, "data": data}


def _reg_sections(value: object) -> dict[str, dict[str, dict[str, object]]]:
    if not isinstance(value, dict):
        raise ConversionFailed("registry JSON must be an object of key sections")
    sections: dict[str, dict[str, dict[str, object]]] = {}
    for section, values in value.items():
        if not isinstance(values, dict):
            raise ConversionFailed(f"registry key {section!r} must be an object")
        normalized: dict[str, dict[str, object]] = {}
        for name, item in values.items():
            normalized[str(name)] = _reg_value(str(name), item)
        sections[str(section)] = normalized
    if not sections:
        raise ConversionFailed("no registry key sections to write")
    return sections


def _reg_rows(sections: dict[str, dict[str, dict[str, object]]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for section, values in sections.items():
        for name, item in values.items():
            rows.append(
                {
                    "section": section,
                    "name": name,
                    "type": item["type"],
                    "data": item["data"],
                }
            )
    return rows


def _reg_from_rows(rows: list[dict[str, object]]) -> dict[str, dict[str, dict[str, object]]]:
    sections: dict[str, dict[str, dict[str, object]]] = {}
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        section = _stringify(row.get("section", "")).strip()
        name = _stringify(row.get("name", "")).strip()
        if not section or not name:
            raise ConversionFailed("registry row requires section and name")
        kind = _stringify(row.get("type", "sz")).strip().lower() or "sz"
        if kind not in _REG_TYPES:
            raise ConversionFailed(f"invalid registry value type: {kind!r}")
        raw_data = _stringify(row.get("data", ""))
        if kind in {"dword", "qword"}:
            data: object = raw_data
        elif kind == "multi_sz":
            text = raw_data.strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed("invalid registry multi_sz JSON") from exc
                data = parsed
            else:
                data = [raw_data] if raw_data else []
        else:
            data = raw_data
        sections.setdefault(section, {})[name] = _reg_value(name, {"type": kind, "data": data})
    if not sections:
        raise ConversionFailed("no registry rows found")
    return sections


def _reg_format_data(item: dict[str, object]) -> str:
    kind = str(item["type"])
    data = item.get("data")
    if kind == "sz":
        return '"' + _reg_escape(str(data)) + '"'
    if kind == "dword":
        return f"dword:{int(data):08x}"
    if kind == "qword":
        payload = struct.pack("<Q", int(data))
        return "hex(b):" + ",".join(f"{byte:02x}" for byte in payload)
    if kind == "hex":
        return "hex:" + str(data)
    if kind == "expand_sz":
        payload = (str(data) + "\x00").encode("utf-16-le")
        return "hex(2):" + ",".join(f"{byte:02x}" for byte in payload)
    if kind == "multi_sz":
        items = data if isinstance(data, list) else [str(data)]
        payload = "".join(str(element) + "\x00" for element in items).encode("utf-16-le") + b"\x00\x00"
        return "hex(7):" + ",".join(f"{byte:02x}" for byte in payload)
    raise ConversionFailed(f"unsupported registry type: {kind!r}")


def _write_reg(sections: dict[str, dict[str, dict[str, object]]]) -> str:
    lines = ["Windows Registry Editor Version 5.00", ""]
    for section, values in sections.items():
        lines.append(f"[{section}]")
        for name, item in values.items():
            key = "@" if name == "@" else '"' + _reg_escape(name) + '"'
            lines.append(f"{key}={_reg_format_data(item)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


class RegConverter(Converter):
    name = "reg-convert"
    sources = frozenset({"reg", "json", "csv", "tsv"})
    targets = frozenset({"reg", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Windows Registry exports to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("reg", "json", "csv", "tsv")
        for target in ("reg", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "reg":
            sections = _parse_reg(_read_text(source))
        elif src == "json":
            try:
                sections = _reg_sections(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            sections = _reg_from_rows(rows)
        if dst == "reg":
            _write_text(target, _write_reg(sections))
        elif dst == "json":
            _write_text(target, json.dumps(sections, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_reg_rows(sections), "\t" if dst == "tsv" else ","))


# -- Xresources ----------------------------------------------------------

_XRES_DEFINE = re.compile(r"^#define\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(.*))?$")
_XRES_RESOURCE = re.compile(r"^([A-Za-z0-9_.*-]+)\s*:\s*(.*)$")
_XRES_KEY = re.compile(r"^[A-Za-z0-9_.*-]+$")


def _parse_xresources(text: str) -> dict[str, object]:
    defines: dict[str, str] = {}
    resources: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("!"):
            continue
        if line.startswith("#"):
            if line.startswith("#include"):
                raise ConversionFailed("Xresources #include directives are not supported")
            match = _XRES_DEFINE.match(line)
            if not match:
                raise ConversionFailed(f"invalid Xresources directive: {line[:80]!r}")
            defines[match.group(1)] = (match.group(2) or "").strip()
            continue
        match = _XRES_RESOURCE.match(line)
        if not match:
            raise ConversionFailed(f"invalid Xresources line: {line[:80]!r}")
        resources.append({"key": match.group(1), "value": match.group(2).strip()})
        if len(resources) > _MAX_ROWS:
            raise ConversionFailed("Xresources entry limit exceeded")
    if not defines and not resources:
        raise ConversionFailed("no Xresources entries found")
    return {"defines": defines, "resources": resources}


def _xresources_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and ("resources" in value or "defines" in value):
        raw_defines = value.get("defines", {}) or {}
        raw_resources = value.get("resources", []) or []
        if not isinstance(raw_defines, dict) or not isinstance(raw_resources, list):
            raise ConversionFailed("Xresources defines must be an object and resources a list")
        defines = {str(key): _stringify(val) for key, val in raw_defines.items()}
        resources: list[dict[str, str]] = []
        for item in raw_resources:
            if isinstance(item, dict):
                key = _stringify(item.get("key", item.get("name", ""))).strip()
                val = _stringify(item.get("value", ""))
            elif isinstance(item, str) and ":" in item:
                key, _, val = item.partition(":")
                key, val = key.strip(), val.strip()
            else:
                raise ConversionFailed("Xresources resource must be an object or 'key: value'")
            resources.append({"key": key, "value": val})
    elif isinstance(value, list):
        defines = {}
        resources = []
        for row in value:
            if not isinstance(row, dict):
                raise ConversionFailed("Xresources rows must be objects")
            kind = _stringify(row.get("kind", "resource")).strip().lower() or "resource"
            key = _stringify(row.get("key", row.get("name", ""))).strip()
            val = _stringify(row.get("value", ""))
            if not key:
                raise ConversionFailed("Xresources row needs a key")
            if kind == "define":
                defines[key] = val
            elif kind == "resource":
                resources.append({"key": key, "value": val})
            else:
                raise ConversionFailed(f"unknown Xresources row kind: {kind!r}")
    else:
        raise ConversionFailed("Xresources JSON must be an object or a list of rows")
    for name in defines:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ConversionFailed(f"invalid Xresources define name: {name!r}")
    for item in resources:
        if not _XRES_KEY.fullmatch(item["key"]):
            raise ConversionFailed(f"invalid Xresources resource key: {item['key']!r}")
    if not defines and not resources:
        raise ConversionFailed("no Xresources entries to write")
    return {"defines": defines, "resources": resources}


def _xresources_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    defines = doc.get("defines", {})
    if isinstance(defines, dict):
        rows.extend(
            {"kind": "define", "key": name, "value": value}
            for name, value in defines.items()
        )
    resources = doc.get("resources", [])
    if isinstance(resources, list):
        rows.extend(
            {
                "kind": "resource",
                "key": item.get("key", ""),
                "value": item.get("value", ""),
            }
            for item in resources
            if isinstance(item, dict)
        )
    return rows


def _write_xresources(doc: dict[str, object]) -> str:
    lines = [
        f"#define {name} {value}".rstrip()
        for name, value in doc.get("defines", {}).items()
    ]
    lines.extend(
        f"{item['key']}: {item['value']}".rstrip()
        for item in doc.get("resources", [])
        if isinstance(item, dict)
    )
    if not lines:
        raise ConversionFailed("no Xresources entries to write")
    return "\n".join(lines) + "\n"


class XresourcesConverter(Converter):
    name = "xresources-convert"
    sources = frozenset({"xresources", "json", "csv", "tsv"})
    targets = frozenset({"xresources", "json", "csv", "tsv"})
    cost = 3
    note = "Convert X11 Xresources files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("xresources", "json", "csv", "tsv")
        for target in ("xresources", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "xresources":
            doc = _parse_xresources(_read_text(source))
        elif src == "json":
            try:
                doc = _xresources_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _xresources_document(rows)
        if dst == "xresources":
            _write_text(target, _write_xresources(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(_xresources_rows(doc), "\t" if dst == "tsv" else ","),
            )


# -- WireGuard -----------------------------------------------------------

_WG_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def _parse_wireguard(text: str) -> dict[str, object]:
    interface: dict[str, str] = {}
    peers: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    seen_interface = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            if section == "interface":
                if seen_interface:
                    raise ConversionFailed("multiple WireGuard [Interface] sections")
                seen_interface = True
                current = interface
            elif section == "peer":
                peer: dict[str, str] = {}
                peers.append(peer)
                current = peer
            else:
                raise ConversionFailed(f"unknown WireGuard section: {line!r}")
            continue
        if current is None:
            raise ConversionFailed("WireGuard key/value line outside a section")
        if "=" not in line:
            raise ConversionFailed(f"invalid WireGuard line: {line[:80]!r}")
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not _WG_KEY.fullmatch(key):
            raise ConversionFailed(f"invalid WireGuard key: {key!r}")
        if key in current:
            raise ConversionFailed(f"duplicate WireGuard key: {key}")
        current[key] = value
    if not interface:
        raise ConversionFailed("WireGuard config is missing an [Interface] section")
    return {"interface": interface, "peers": peers}


def _wireguard_section(raw: object, label: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ConversionFailed(f"WireGuard {label} must be an object")
    section: dict[str, str] = {}
    for key, value in raw.items():
        key_text = str(key).strip()
        if not _WG_KEY.fullmatch(key_text):
            raise ConversionFailed(f"invalid WireGuard key: {key_text!r}")
        text = _stringify(value)
        if "\n" in text or "\r" in text:
            raise ConversionFailed("WireGuard values must be single-line")
        section[key_text] = text
    return section


def _wireguard_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        interface: dict[str, str] = {}
        peers_by_index: dict[str, dict[str, str]] = {}
        peer_order: list[str] = []
        for row in value:
            if not isinstance(row, dict):
                raise ConversionFailed("WireGuard rows must be objects")
            section = _stringify(row.get("section", "interface")).strip().lower() or "interface"
            key = _stringify(row.get("key", "")).strip()
            val = _stringify(row.get("value", ""))
            if not key or not _WG_KEY.fullmatch(key):
                raise ConversionFailed(f"invalid WireGuard key: {key!r}")
            if section == "interface":
                if key in interface:
                    raise ConversionFailed(f"duplicate WireGuard key: {key}")
                interface[key] = val
            elif section == "peer":
                index = _stringify(row.get("index", row.get("peer", "1"))).strip() or "1"
                if index not in peers_by_index:
                    peers_by_index[index] = {}
                    peer_order.append(index)
                if key in peers_by_index[index]:
                    raise ConversionFailed(f"duplicate WireGuard key: {key}")
                peers_by_index[index][key] = val
            else:
                raise ConversionFailed(f"unknown WireGuard row section: {section!r}")
        peers = [peers_by_index[index] for index in peer_order]
    elif isinstance(value, dict):
        interface = _wireguard_section(value.get("interface", {}), "interface")
        raw_peers = value.get("peers", [])
        if not isinstance(raw_peers, list):
            raise ConversionFailed("WireGuard peers must be a list")
        peers = [_wireguard_section(peer, "peer") for peer in raw_peers]
    else:
        raise ConversionFailed("WireGuard JSON must be an object or a list of rows")
    if not interface:
        raise ConversionFailed("WireGuard document needs an interface object")
    return {"interface": interface, "peers": peers}


def _wireguard_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    interface = doc.get("interface", {})
    if isinstance(interface, dict):
        rows.extend(
            {"section": "interface", "index": 0, "key": key, "value": value}
            for key, value in interface.items()
        )
    peers = doc.get("peers", [])
    if isinstance(peers, list):
        for index, peer in enumerate(peers, start=1):
            if isinstance(peer, dict):
                rows.extend(
                    {"section": "peer", "index": index, "key": key, "value": value}
                    for key, value in peer.items()
                )
    return rows


def _write_wireguard(doc: dict[str, object]) -> str:
    interface = doc.get("interface", {})
    peers = doc.get("peers", [])
    if not isinstance(interface, dict) or not interface:
        raise ConversionFailed("WireGuard document needs an interface object")
    if not isinstance(peers, list):
        raise ConversionFailed("WireGuard peers must be a list")
    lines = ["[Interface]"]
    lines.extend(f"{key} = {value}" for key, value in interface.items())
    for peer in peers:
        if not isinstance(peer, dict):
            raise ConversionFailed("WireGuard peer must be an object")
        lines.append("")
        lines.append("[Peer]")
        lines.extend(f"{key} = {value}" for key, value in peer.items())
    return "\n".join(lines) + "\n"


class WireguardConverter(Converter):
    name = "wireguard-convert"
    sources = frozenset({"wireguard", "json", "csv", "tsv"})
    targets = frozenset({"wireguard", "json", "csv", "tsv"})
    cost = 3
    note = "Convert WireGuard interface/peer configs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("wireguard", "json", "csv", "tsv")
        for target in ("wireguard", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "wireguard":
            doc = _parse_wireguard(_read_text(source))
        elif src == "json":
            try:
                doc = _wireguard_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _wireguard_document(rows)
        if dst == "wireguard":
            _write_text(target, _write_wireguard(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(_wireguard_rows(doc), "\t" if dst == "tsv" else ","),
            )


# -- robots.txt ----------------------------------------------------------

_ROBOTS_DIRECTIVES = {
    "disallow": "Disallow",
    "allow": "Allow",
    "crawl-delay": "Crawl-delay",
    "clean-param": "Clean-param",
    "request-rate": "Request-rate",
    "visit-time": "Visit-time",
    "noindex": "Noindex",
    "host": "Host",
}
_ROBOTS_VALUES = frozenset(_ROBOTS_DIRECTIVES.values())


def _parse_robots(text: str) -> dict[str, object]:
    sitemaps: list[str] = []
    groups: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise ConversionFailed(f"invalid robots.txt line: {line[:80]!r}")
        directive, _, value = line.partition(":")
        directive, value = directive.strip().lower(), value.strip()
        if directive == "sitemap":
            if not value:
                raise ConversionFailed("robots.txt Sitemap needs a URL")
            sitemaps.append(value)
            continue
        if directive == "user-agent":
            if not value:
                raise ConversionFailed("robots.txt User-agent needs a value")
            if current is None or current["rules"]:
                current = {"user_agents": [], "rules": []}
                groups.append(current)
            agents = current["user_agents"]
            if isinstance(agents, list):
                agents.append(value)
            continue
        canonical = _ROBOTS_DIRECTIVES.get(directive)
        if canonical is None:
            raise ConversionFailed(f"unknown robots.txt directive: {directive!r}")
        if current is None:
            raise ConversionFailed("robots.txt rule appears before any User-agent")
        rules = current["rules"]
        if isinstance(rules, list):
            rules.append({"directive": canonical, "value": value})
    if not groups and not sitemaps:
        raise ConversionFailed("no robots.txt rules found")
    return {"sitemaps": sitemaps, "groups": groups}


def _robots_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        sitemaps_raw, groups_raw = [], value
    elif isinstance(value, dict):
        sitemaps_raw = value.get("sitemaps", []) or []
        groups_raw = value.get("groups", []) or []
    else:
        raise ConversionFailed("robots.txt JSON must be an object or a list of groups")
    if not isinstance(sitemaps_raw, list) or not isinstance(groups_raw, list):
        raise ConversionFailed("robots.txt sitemaps and groups must be lists")
    sitemaps: list[str] = []
    for item in sitemaps_raw:
        text = _stringify(item).strip()
        if not text:
            raise ConversionFailed("robots.txt sitemap URL must not be empty")
        sitemaps.append(text)
    groups: list[dict[str, object]] = []
    for raw_group in groups_raw:
        if not isinstance(raw_group, dict):
            raise ConversionFailed("robots.txt group must be an object")
        agents_raw = raw_group.get("user_agents", [])
        rules_raw = raw_group.get("rules", [])
        if not isinstance(agents_raw, list) or not isinstance(rules_raw, list):
            raise ConversionFailed("robots.txt user_agents and rules must be lists")
        agents = [_stringify(agent).strip() for agent in agents_raw]
        agents = [agent for agent in agents if agent]
        if not agents:
            raise ConversionFailed("robots.txt group needs at least one user agent")
        rules: list[dict[str, str]] = []
        for raw_rule in rules_raw:
            if not isinstance(raw_rule, dict):
                raise ConversionFailed("robots.txt rule must be an object")
            directive = _stringify(raw_rule.get("directive", "")).strip()
            if directive not in _ROBOTS_VALUES:
                raise ConversionFailed(f"invalid robots.txt directive: {directive!r}")
            rules.append({"directive": directive, "value": _stringify(raw_rule.get("value", ""))})
        groups.append({"user_agents": agents, "rules": rules})
    if not groups and not sitemaps:
        raise ConversionFailed("no robots.txt rules to write")
    return {"sitemaps": sitemaps, "groups": groups}


def _write_robots(doc: dict[str, object]) -> str:
    sitemaps = doc.get("sitemaps", [])
    groups = doc.get("groups", [])
    if not isinstance(sitemaps, list) or not isinstance(groups, list):
        raise ConversionFailed("invalid robots.txt document")
    lines: list[str] = [f"Sitemap: {sitemap}" for sitemap in sitemaps]
    if sitemaps and groups:
        lines.append("")
    for index, group in enumerate(groups):
        if index:
            lines.append("")
        if not isinstance(group, dict):
            raise ConversionFailed("robots.txt group must be an object")
        for agent in group.get("user_agents", []):
            lines.append(f"User-agent: {agent}")
        for rule in group.get("rules", []):
            if not isinstance(rule, dict):
                raise ConversionFailed("robots.txt rule must be an object")
            lines.append(f"{rule['directive']}: {rule['value']}")
    if not lines:
        raise ConversionFailed("no robots.txt rules to write")
    return "\n".join(lines) + "\n"


class RobotsConverter(Converter):
    name = "robots-convert"
    sources = frozenset({"robots", "json"})
    targets = frozenset({"robots", "json"})
    cost = 3
    note = "Convert robots.txt crawler rules to/from JSON"
    pairs = frozenset({("robots", "json"), ("json", "robots")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "robots":
            doc = _parse_robots(_read_text(source))
        elif src == "json":
            try:
                doc = _robots_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "robots":
            _write_text(target, _write_robots(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (
    CrontabConverter(), FstabConverter(), LdifConverter(), DesktopConverter(),
    SystemdConverter(), SshConfigConverter(), DnsConverter(), RegConverter(),
    XresourcesConverter(), WireguardConverter(), RobotsConverter(),
):
    register(_converter)


_SYSCONF_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_KEYFILE_SOURCES = frozenset({"osrelease", "json", "csv", "tsv"})
_PROCFILE_SOURCES = frozenset({"procfile", "json", "csv", "tsv"})


def _parse_passwd(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != 7:
            raise ConversionFailed(f"invalid passwd entry: {line[:80]}")
        rows.append(dict(zip(
            ("name", "password", "uid", "gid", "gecos", "home", "shell"),
            parts,
        )))
    if not rows:
        raise ConversionFailed("no passwd entries found")
    return rows


class PasswdConverter(Converter):
    name = "passwd-convert"
    sources = frozenset({"passwd"})
    targets = _SYSCONF_REPORTS
    cost = 3
    note = "Inspect Unix passwd entries as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("passwd", target) for target in _SYSCONF_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_passwd(_read_text(source))
        _report.write_report(target, rows, ctx.target_ext(target), title="Unix Passwd")


def _parse_osrelease(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip().strip('"').strip("'")
    if not result:
        raise ConversionFailed("no os-release key=value pairs found")
    return result


def _write_osrelease(value: object, dst: str = "osrelease") -> str:
    if isinstance(value, dict) and "rows" in value and isinstance(value["rows"], list):
        rows = value["rows"]
    elif isinstance(value, list):
        rows = value
    elif isinstance(value, dict):
        rows = [{"field": key, "value": item} for key, item in value.items()]
    else:
        raise ConversionFailed(f"cannot render {dst} from this structure")
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("field") or row.get("key") or row.get("name") or "").strip()
        item = row.get("value", "")
        if key:
            lines.append(f'{key}="{_stringify(item).replace(chr(34), chr(92) + chr(34))}"')
    if not lines:
        raise ConversionFailed(f"no usable entries to write as {dst}")
    return "\n".join(lines) + "\n"


class OsReleaseConverter(Converter):
    name = "osrelease-convert"
    sources = _KEYFILE_SOURCES
    targets = _SYSCONF_REPORTS | {"osrelease"}
    cost = 3
    note = "Convert /etc/os-release KEY=VALUE files to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _KEYFILE_SOURCES
        for target in (_SYSCONF_REPORTS | {"osrelease"})
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "osrelease":
            document = _parse_osrelease(_read_text(source))
        elif src == "json":
            loaded = _report.read_json(source, "JSON")
            document = loaded if isinstance(loaded, dict) else {"rows": loaded}
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "osrelease":
            _write_text(target, _write_osrelease(document))
        else:
            _report.write_report(target, document, dst, title="OS Release")


def _parse_procfile(text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        name, command = line.split(":", 1)
        if not name.strip() or not command.strip():
            raise ConversionFailed(f"invalid Procfile entry: {line[:80]}")
        rows.append({"process": name.strip(), "command": command.strip()})
    if not rows:
        raise ConversionFailed("no Procfile process entries found")
    return rows


def _write_procfile(value: object) -> str:
    if isinstance(value, dict):
        rows = value.get("rows") if isinstance(value.get("rows"), list) else [
            {"process": key, "command": item} for key, item in value.items()
        ]
    else:
        rows = value
    lines = [
        f"{row['process']}: {row['command']}"
        for row in rows
        if isinstance(row, dict) and row.get("process") and row.get("command")
    ]
    if not lines:
        raise ConversionFailed("no process entries to write as Procfile")
    return "\n".join(lines) + "\n"


class ProcfileConverter(Converter):
    name = "procfile-convert"
    sources = _PROCFILE_SOURCES
    targets = _SYSCONF_REPORTS | {"procfile"}
    cost = 3
    note = "Convert Heroku Procfile process definitions to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _PROCFILE_SOURCES
        for target in (_SYSCONF_REPORTS | {"procfile"})
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "procfile":
            document = _parse_procfile(_read_text(source))
        elif src == "json":
            loaded = _report.read_json(source, "JSON")
            document = loaded if isinstance(loaded, list) else loaded.get("rows", loaded)
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "procfile":
            _write_text(target, _write_procfile(document))
        else:
            _report.write_report(target, document, dst, title="Procfile")


register(PasswdConverter())
register(OsReleaseConverter())
register(ProcfileConverter())


# ---------------------------------------------------------------------------
# Round 17: Unix group, NFS exports, iptables-save
# ---------------------------------------------------------------------------

def _parse_group(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split(":")
        if len(fields) != 4:
            continue
        rows.append({
            "group": fields[0],
            "password": fields[1],
            "gid": int(fields[2]) if fields[2].isdigit() else fields[2],
            "members": [member for member in fields[3].split(",") if member],
        })
    if not rows:
        raise ConversionFailed("no Unix group entries found")
    return rows


class GroupConverter(Converter):
    name = "group-convert"
    sources = frozenset({"group"})
    targets = _SYSCONF_REPORTS
    cost = 3
    note = "Inspect Unix group entries as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("group", target) for target in _SYSCONF_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_group(_read_text(source))
        _report.write_report(target, rows, ctx.target_ext(target), title="Unix Groups")


def _parse_exports(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        clients: list[dict[str, str]] = []
        for token in tokens[1:]:
            match = re.match(r"^(\S+?)\((.*)\)$", token)
            if match:
                clients.append({"host": match.group(1), "options": match.group(2)})
            else:
                clients.append({"host": token, "options": ""})
        rows.append({"path": tokens[0], "clients": clients})
    if not rows:
        raise ConversionFailed("no NFS exports found")
    return rows


def _write_exports(value: object) -> str:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("cannot render NFS exports from this structure")
    lines: list[str] = []
    for row in value:
        if not isinstance(row, dict):
            continue
        path = str(row.get("path") or row.get("directory") or "").strip()
        if not path:
            continue
        tokens = [path]
        clients = row.get("clients", [])
        if isinstance(clients, list):
            for client in clients:
                if isinstance(client, dict):
                    host = str(client.get("host", "")).strip()
                    options = str(client.get("options", "")).strip()
                    tokens.append(f"{host}({options})" if options else host)
                else:
                    tokens.append(str(client))
        lines.append(" ".join(tokens))
    if not lines:
        raise ConversionFailed("no usable entries to write as exports")
    return "\n".join(lines) + "\n"


_EXPORTS_SOURCES = frozenset({"exports", "json", "csv", "tsv"})


class ExportsConverter(Converter):
    name = "exports-convert"
    sources = _EXPORTS_SOURCES
    targets = _SYSCONF_REPORTS | {"exports"}
    cost = 3
    note = "Convert NFS /etc/exports entries to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _EXPORTS_SOURCES
        for target in (_SYSCONF_REPORTS | {"exports"})
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "exports":
            document = _parse_exports(_read_text(source))
        elif src == "json":
            document = _report.read_json(source, "JSON")
        else:
            document = _report.from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "exports":
            _write_text(target, _write_exports(document))
        else:
            _report.write_report(target, document, dst, title="NFS Exports")


def _parse_iptables(text: str) -> dict[str, object]:
    tables: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("*"):
            current = {"table": line[1:], "chains": [], "rules": []}
            tables.append(current)
            continue
        if line.startswith(":") and current is not None:
            body = line[1:]
            name, _, policy = body.partition(" ")
            current["chains"].append({"chain": name, "policy": policy.strip() or "-"})
            continue
        if line.startswith(("-A ", "-I ", "-N ", "-P ")) and current is not None:
            current["rules"].append(line)
    total_rules = sum(len(table.get("rules", [])) for table in tables)
    if not tables or total_rules == 0:
        raise ConversionFailed("no iptables rules found")
    return {"tables": tables, "rule_count": total_rules}


class IptablesConverter(Converter):
    name = "iptables-convert"
    sources = frozenset({"iptables"})
    targets = _SYSCONF_REPORTS
    cost = 3
    note = "Inspect iptables-save firewall dumps as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("iptables", target) for target in _SYSCONF_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_iptables(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rules",), title="iptables Rules")


register(GroupConverter())
register(ExportsConverter())
register(IptablesConverter())


# -- nftables rulesets ---------------------------------------------------------

_NFT_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _parse_nftables(text: str) -> dict[str, Any]:
    tables: list[dict[str, Any]] = []
    current_table: dict[str, Any] | None = None
    current_chain: dict[str, Any] | None = None
    flush_ruleset = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("flush ruleset"):
            flush_ruleset = True
            continue
        table_match = re.match(r"^table\s+(ip|ip6|inet|bridge|arp|netdev)\s+(\S+)\s*\{", stripped)
        if table_match:
            current_table = {
                "family": table_match.group(1),
                "name": table_match.group(2),
                "chains": [],
            }
            tables.append(current_table)
            current_chain = None
            continue
        if stripped == "}":
            if current_chain is not None:
                current_chain = None
            else:
                current_table = None
            continue
        chain_match = re.match(r"^chain\s+(\S+)\s*\{", stripped)
        if chain_match and current_table is not None:
            current_chain = {"name": chain_match.group(1), "rules": []}
            current_table["chains"].append(current_chain)
            continue
        if stripped.startswith("type ") and current_chain is not None:
            hook = re.search(r"hook\s+(\S+)", stripped)
            priority = re.search(r"priority\s+(\S+)", stripped)
            policy = re.search(r"policy\s+(\S+)", stripped)
            current_chain["hook"] = hook.group(1).rstrip(";") if hook else ""
            current_chain["priority"] = priority.group(1).rstrip(";") if priority else ""
            current_chain["policy"] = policy.group(1).rstrip(";") if policy else ""
        elif stripped.startswith(("add rule", "insert rule", "replace rule")) and current_chain is not None:
            current_chain["rules"].append(stripped)
    chain_count = sum(len(table["chains"]) for table in tables)
    rule_count = sum(len(chain["rules"]) for table in tables for chain in table["chains"])
    return {
        "format": "nftables",
        "flush_ruleset": flush_ruleset,
        "table_count": len(tables),
        "chain_count": chain_count,
        "rule_count": rule_count,
        "tables": tables,
    }


class NftablesConverter(Converter):
    name = "nftables-convert"
    sources = frozenset({"nftables"})
    targets = _NFT_REPORTS
    cost = 2
    note = (
        "Convert nftables rulesets: tables, chains, hooks, policies and rules "
        "as JSON, CSV, TSV, Markdown or text (input only)"
    )
    pairs = frozenset(("nftables", target) for target in _NFT_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_nftables(_report.read_text(source))
        if not document["tables"] and not document["flush_ruleset"]:
            raise ConversionFailed("no nftables tables or ruleset directives found")
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("tables",), title="nftables ruleset"
        )


register(NftablesConverter())
