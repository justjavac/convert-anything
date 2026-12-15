"""System and directory configuration formats: crontab, fstab, LDIF and desktop entries.

These line-oriented formats are parsed into JSON/CSV/TSV records so system
configuration can be inspected, diffed and regenerated. Parsers are standard
library only and declare explicit ``pairs``; malformed input raises
ConversionFailed instead of emitting a syntactically invalid file.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path

from ..errors import ConversionFailed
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


for _converter in (CrontabConverter(), FstabConverter(), LdifConverter(), DesktopConverter()):
    register(_converter)
