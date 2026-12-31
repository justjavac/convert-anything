"""Shared text-report helpers for format-specific converters."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed

MAX_ROWS = 200_000
DEFAULT_ROW_KEYS = (
    "rows", "records", "items", "entries", "stanzas", "endpoints",
    "types", "boards", "events", "streams", "clades", "submodules",
)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def read_json(path: Path, label: str = "JSON") -> Any:
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConversionFailed(f"invalid {label}: {exc}") from exc


def dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def rows_of(
    value: Any,
    keys: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Extract a flat list of row dictionaries from a parsed document."""
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return [{"value": value}]
    candidates = keys + DEFAULT_ROW_KEYS
    for key in candidates:
        nested = value.get(key)
        if isinstance(nested, list):
            return [row for row in nested if isinstance(row, dict)]
    return [
        {"field": key, "value": item}
        for key, item in value.items()
        if key not in {"format"}
    ]


def delimited(rows: list[dict[str, Any]], delimiter: str) -> str:
    rows = rows[:MAX_ROWS]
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
        writer.writerow({key: stringify(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def from_delimited(text: str, delimiter: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def markdown(rows: list[dict[str, Any]], title: str = "") -> str:
    rows = rows[:MAX_ROWS]
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    fields = fields or ["value"]
    lines = [f"# {title}", ""] if title else []
    lines.append("| " + " | ".join(fields) + " |")
    lines.append("| " + " | ".join("---" for _ in fields) + " |")
    for row in rows:
        lines.append(
            "| " + " | ".join(stringify(row.get(key, "")).replace("|", "\\|").replace("\n", " ") for key in fields) + " |"
        )
    return "\n".join(lines) + "\n"


def plain(rows: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for row in rows[:MAX_ROWS]:
        lines.append(
            " | ".join(f"{key}={stringify(value)}" for key, value in row.items())
        )
    return "\n".join(lines) + ("\n" if lines else "")


def write_report(
    target: Path,
    value: Any,
    dst: str,
    keys: tuple[str, ...] = (),
    title: str = "",
) -> None:
    """Write a parsed document to one of the generic report targets."""
    if dst == "json":
        write_text(target, dump_json(value))
    elif dst in {"csv", "tsv"}:
        write_text(target, delimited(rows_of(value, keys), "\t" if dst == "tsv" else ","))
    elif dst == "md":
        write_text(target, markdown(rows_of(value, keys), title))
    elif dst in {"txt", "log"}:
        write_text(target, plain(rows_of(value, keys)))
    else:
        raise ConversionFailed(f"unsupported report target: {dst}")
