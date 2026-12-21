"""Software project metadata formats: Dockerfiles, pkg-config, gettext PO and SPDX.

Dockerfiles are parsed into ordered instruction records (comments and line
continuations handled); pkg-config ``.pc`` files keep variables and fields;
gettext ``.po`` catalogs preserve entries, plural forms and comments; SPDX
tag-value documents keep their blank-line separated stanzas. All four formats
convert to/from JSON (and CSV/TSV where records are tabular). Standard library
only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_ROWS = 200_000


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


# -- Dockerfile ----------------------------------------------------------

_DOCKER_INSTRUCTIONS = frozenset(
    {
        "FROM", "RUN", "CMD", "LABEL", "MAINTAINER", "EXPOSE", "ENV", "ADD",
        "COPY", "ENTRYPOINT", "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD",
        "STOPSIGNAL", "HEALTHCHECK", "SHELL",
    }
)


def _parse_dockerfile(text: str) -> dict[str, object]:
    logical: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not buffer:
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.endswith("\\"):
                buffer = stripped[:-1].rstrip()
                continue
            logical.append(stripped)
        else:
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.endswith("\\"):
                buffer += " " + stripped[:-1].rstrip()
                continue
            buffer += " " + stripped
            logical.append(buffer)
            buffer = ""
    if buffer:
        logical.append(buffer)
    instructions: list[dict[str, str]] = []
    for line in logical:
        parts = line.split(None, 1)
        if not parts:
            continue
        instruction = parts[0].upper()
        if instruction not in _DOCKER_INSTRUCTIONS:
            raise ConversionFailed(f"unknown Dockerfile instruction: {parts[0]!r}")
        arguments = parts[1].strip() if len(parts) > 1 else ""
        if not arguments:
            raise ConversionFailed(f"Dockerfile {instruction} instruction needs arguments")
        instructions.append({"instruction": instruction, "arguments": arguments})
        if len(instructions) > _MAX_ROWS:
            raise ConversionFailed("Dockerfile instruction limit exceeded")
    if not instructions:
        raise ConversionFailed("no Dockerfile instructions found")
    return {"instructions": instructions}


def _dockerfile_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and "instructions" in value:
        raw = value["instructions"]
    elif isinstance(value, list):
        raw = value
    else:
        raise ConversionFailed("Dockerfile JSON must contain an instructions list")
    if not isinstance(raw, list) or not raw:
        raise ConversionFailed("Dockerfile JSON needs a non-empty instructions list")
    instructions: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, str):
            parts = item.strip().split(None, 1)
            instruction = parts[0].upper() if parts else ""
            arguments = parts[1].strip() if len(parts) > 1 else ""
        elif isinstance(item, dict):
            instruction = _stringify(item.get("instruction", "")).strip().upper()
            arguments = _stringify(item.get("arguments", item.get("args", ""))).strip()
        else:
            raise ConversionFailed("Dockerfile instruction must be an object or string")
        if instruction not in _DOCKER_INSTRUCTIONS:
            raise ConversionFailed(f"unknown Dockerfile instruction: {instruction!r}")
        if not arguments:
            raise ConversionFailed(f"Dockerfile {instruction} instruction needs arguments")
        instructions.append({"instruction": instruction, "arguments": arguments})
    return {"instructions": instructions}


def _write_dockerfile(doc: dict[str, object]) -> str:
    instructions = doc.get("instructions", [])
    if not isinstance(instructions, list) or not instructions:
        raise ConversionFailed("no Dockerfile instructions to write")
    lines = []
    for item in instructions:
        if not isinstance(item, dict):
            raise ConversionFailed("Dockerfile instruction must be an object")
        lines.append(f"{item['instruction']} {item['arguments']}")
    return "\n".join(lines) + "\n"


class DockerfileConverter(Converter):
    name = "dockerfile-convert"
    sources = frozenset({"dockerfile", "json", "csv", "tsv"})
    targets = frozenset({"dockerfile", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Dockerfiles to/from JSON, CSV and TSV instruction records"
    pairs = frozenset(
        (source, target)
        for source in ("dockerfile", "json", "csv", "tsv")
        for target in ("dockerfile", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dockerfile":
            doc = _parse_dockerfile(_read_text(source))
        elif src == "json":
            try:
                doc = _dockerfile_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _dockerfile_document(rows)
        if dst == "dockerfile":
            _write_text(target, _write_dockerfile(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(doc["instructions"], "\t" if dst == "tsv" else ","))


# -- pkg-config ----------------------------------------------------------

_PC_VAR = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_PC_FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9_.-]*)\s*:\s*(.*)$")


def _parse_pkgconfig(text: str) -> dict[str, object]:
    variables: dict[str, str] = {}
    fields: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _PC_VAR.match(line)
        if match:
            name = match.group(1)
            if name in variables:
                raise ConversionFailed(f"duplicate pkg-config variable: {name}")
            variables[name] = match.group(2).strip()
            continue
        match = _PC_FIELD.match(line)
        if match:
            name = match.group(1)
            if name in fields:
                raise ConversionFailed(f"duplicate pkg-config field: {name}")
            fields[name] = match.group(2).strip()
            continue
        raise ConversionFailed(f"invalid pkg-config line: {line[:80]!r}")
    if not fields:
        raise ConversionFailed("pkg-config file has no fields")
    return {"variables": variables, "fields": fields}


def _pkgconfig_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and ("variables" in value or "fields" in value):
        raw_vars = value.get("variables", {}) or {}
        raw_fields = value.get("fields", {}) or {}
        if not isinstance(raw_vars, dict) or not isinstance(raw_fields, dict):
            raise ConversionFailed("pkg-config variables and fields must be objects")
        variables = {str(key): _stringify(val) for key, val in raw_vars.items()}
        fields = {str(key): _stringify(val) for key, val in raw_fields.items()}
    elif isinstance(value, list):
        variables, fields = {}, {}
        for row in value:
            if not isinstance(row, dict):
                raise ConversionFailed("pkg-config rows must be objects")
            kind = _stringify(row.get("kind", "field")).strip().lower() or "field"
            name = _stringify(row.get("name", "")).strip()
            val = _stringify(row.get("value", ""))
            if not name:
                raise ConversionFailed("pkg-config row needs a name")
            if kind == "variable":
                variables[name] = val
            elif kind == "field":
                fields[name] = val
            else:
                raise ConversionFailed(f"unknown pkg-config row kind: {kind!r}")
    elif isinstance(value, dict):
        variables = {}
        fields = {str(key): _stringify(val) for key, val in value.items()}
    else:
        raise ConversionFailed("pkg-config JSON must be an object or a list of rows")
    for name in variables:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ConversionFailed(f"invalid pkg-config variable name: {name!r}")
    for name in fields:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", name):
            raise ConversionFailed(f"invalid pkg-config field name: {name!r}")
    if not fields:
        raise ConversionFailed("pkg-config document needs at least one field")
    return {"variables": variables, "fields": fields}


def _pkgconfig_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    variables = doc.get("variables", {})
    fields = doc.get("fields", {})
    if isinstance(variables, dict):
        rows.extend(
            {"kind": "variable", "name": name, "value": value}
            for name, value in variables.items()
        )
    if isinstance(fields, dict):
        rows.extend(
            {"kind": "field", "name": name, "value": value}
            for name, value in fields.items()
        )
    return rows


def _write_pkgconfig(doc: dict[str, object]) -> str:
    variables = doc.get("variables", {})
    fields = doc.get("fields", {})
    if not isinstance(variables, dict) or not isinstance(fields, dict) or not fields:
        raise ConversionFailed("pkg-config document needs fields")
    lines = [f"{name}={value}" for name, value in variables.items()]
    if lines:
        lines.append("")
    lines.extend(f"{name}: {value}" for name, value in fields.items())
    return "\n".join(lines) + "\n"


class PkgConfigConverter(Converter):
    name = "pkgconfig-convert"
    sources = frozenset({"pkgconfig", "json", "csv", "tsv"})
    targets = frozenset({"pkgconfig", "json", "csv", "tsv"})
    cost = 3
    note = "Convert pkg-config .pc files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("pkgconfig", "json", "csv", "tsv")
        for target in ("pkgconfig", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pkgconfig":
            doc = _parse_pkgconfig(_read_text(source))
        elif src == "json":
            try:
                doc = _pkgconfig_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _pkgconfig_document(rows)
        if dst == "pkgconfig":
            _write_text(target, _write_pkgconfig(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_pkgconfig_rows(doc), "\t" if dst == "tsv" else ","))


# -- gettext PO ----------------------------------------------------------

_PO_KEYWORD = re.compile(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)\s+(".*")\s*$')
_PO_COMMENT_FIELDS = (
    ("#.", "extracted"),
    ("#:", "references"),
    ("#,", "flags"),
    ("#", "comments"),
)
_PO_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
    "a": "\a", "b": "\b", "f": "\f", "v": "\v",
}


def _po_decode(token: str) -> str:
    token = token.strip()
    if len(token) < 2 or token[0] != '"' or token[-1] != '"':
        raise ConversionFailed(f"invalid PO string: {token[:60]!r}")
    body = token[1:-1]
    result: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            if index >= len(body):
                raise ConversionFailed("dangling backslash in PO string")
            result.append(_PO_ESCAPES.get(body[index], body[index]))
            index += 1
        elif char == '"':
            raise ConversionFailed("unescaped quote in PO string")
        else:
            result.append(char)
            index += 1
    return "".join(result)


def _po_encode(value: object) -> str:
    text = _stringify(value)
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    text = text.replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    return f'"{text}"'


def _new_po_entry() -> dict[str, object]:
    return {
        "msgctxt": None,
        "msgid": None,
        "msgid_plural": None,
        "msgstr": None,
        "msgstr_plural": {},
        "comments": [],
        "extracted": [],
        "references": [],
        "flags": [],
    }


def _finish_po_entry(entry: dict[str, object], entries: list[dict[str, object]]) -> None:
    if entry["msgid"] is None:
        has_other = any(
            entry[key] is not None
            for key in ("msgctxt", "msgid_plural", "msgstr")
        ) or any(entry[key] for key in ("msgstr_plural", "comments", "extracted", "references", "flags"))
        if has_other:
            raise ConversionFailed("PO entry has no msgid")
        return
    item: dict[str, object] = {"msgid": entry["msgid"]}
    if entry["msgctxt"] is not None:
        item["msgctxt"] = entry["msgctxt"]
    if entry["msgid_plural"] is not None:
        item["msgid_plural"] = entry["msgid_plural"]
    plural = entry["msgstr_plural"]
    if isinstance(plural, dict) and plural:
        item["msgstr_plural"] = {
            str(index): plural[index]
            for index in sorted(plural)
        }
    else:
        item["msgstr"] = entry["msgstr"] if entry["msgstr"] is not None else ""
    for key in ("comments", "extracted", "references", "flags"):
        values = entry[key]
        if isinstance(values, list) and values:
            item[key] = list(values)
    entries.append(item)


def _parse_po(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    entry = _new_po_entry()
    has_entry = False
    current_target: tuple[str, int | None] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if has_entry:
                _finish_po_entry(entry, entries)
                entry = _new_po_entry()
                has_entry = False
                current_target = None
            continue
        if line.startswith("#"):
            if line.startswith("#~"):
                continue
            if line.startswith("#|"):
                continue
            for prefix, field in _PO_COMMENT_FIELDS:
                if line.startswith(prefix):
                    content = line[len(prefix):].strip()
                    entry[field].append(content)
                    has_entry = True
                    break
            continue
        if line.startswith('"'):
            if current_target is None:
                raise ConversionFailed("PO continuation string without a keyword")
            value = _po_decode(line)
            kind, index = current_target
            if kind == "msgstr_plural":
                plural = entry["msgstr_plural"]
                if isinstance(plural, dict) and index is not None:
                    plural[index] = str(plural.get(index, "")) + value
            else:
                entry[kind] = str(entry[kind] or "") + value
            continue
        match = _PO_KEYWORD.match(line)
        if not match:
            raise ConversionFailed(f"invalid PO line: {line[:80]!r}")
        keyword, token = match.group(1), match.group(2)
        value = _po_decode(token)
        if keyword in {"msgid", "msgctxt"} and entry["msgid"] is not None:
            _finish_po_entry(entry, entries)
            entry = _new_po_entry()
            has_entry = False
        has_entry = True
        if keyword == "msgid":
            entry["msgid"] = value
            current_target = ("msgid", None)
        elif keyword == "msgctxt":
            entry["msgctxt"] = value
            current_target = ("msgctxt", None)
        elif keyword == "msgid_plural":
            entry["msgid_plural"] = value
            current_target = ("msgid_plural", None)
        elif keyword == "msgstr":
            entry["msgstr"] = value
            current_target = ("msgstr", None)
        else:
            index_match = re.search(r"\[(\d+)\]", keyword)
            if not index_match:
                raise ConversionFailed(f"invalid PO plural keyword: {keyword!r}")
            index = int(index_match.group(1))
            plural = entry["msgstr_plural"]
            if isinstance(plural, dict):
                plural[index] = value
            current_target = ("msgstr_plural", index)
        if len(entries) > _MAX_ROWS:
            raise ConversionFailed("PO entry limit exceeded")
    if has_entry:
        _finish_po_entry(entry, entries)
    if not entries:
        raise ConversionFailed("no PO entries found")
    return entries


def _po_entries(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("entries"), list):
            value = value["entries"]
        elif "msgid" in value:
            value = [value]
        else:
            raise ConversionFailed("PO JSON needs an entries list or an entry object")
    if not isinstance(value, list):
        raise ConversionFailed("PO JSON must be a list of entries")
    entries: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("PO entry must be an object")
        if "msgid" not in item:
            raise ConversionFailed("PO entry requires msgid")
        normalized: dict[str, object] = {"msgid": _stringify(item["msgid"])}
        if item.get("msgctxt") is not None:
            normalized["msgctxt"] = _stringify(item["msgctxt"])
        if item.get("msgid_plural") is not None:
            normalized["msgid_plural"] = _stringify(item["msgid_plural"])
        plural = item.get("msgstr_plural")
        if isinstance(plural, dict) and plural:
            normalized["msgstr_plural"] = {
                str(key): _stringify(val) for key, val in plural.items()
            }
        else:
            normalized["msgstr"] = _stringify(item.get("msgstr", ""))
        for key in ("comments", "extracted", "references", "flags"):
            values = item.get(key)
            if values is None:
                continue
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, list):
                raise ConversionFailed(f"PO {key} must be a list of strings")
            if values:
                normalized[key] = [_stringify(value) for value in values]
        entries.append(normalized)
    if not entries:
        raise ConversionFailed("no PO entries to write")
    return entries


def _write_po(entries: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for item in entries:
        if not isinstance(item, dict) or "msgid" not in item:
            raise ConversionFailed("PO entry requires msgid")
        lines: list[str] = []
        for key, prefix in (
            ("comments", "# "),
            ("extracted", "#. "),
            ("references", "#: "),
            ("flags", "#, "),
        ):
            values = item.get(key, [])
            if isinstance(values, str):
                values = [values]
            if isinstance(values, list):
                for value in values:
                    lines.append(prefix + _stringify(value))
        if item.get("msgctxt") is not None:
            lines.append("msgctxt " + _po_encode(item["msgctxt"]))
        lines.append("msgid " + _po_encode(item.get("msgid", "")))
        if item.get("msgid_plural") is not None:
            lines.append("msgid_plural " + _po_encode(item["msgid_plural"]))
        plural = item.get("msgstr_plural")
        if isinstance(plural, dict) and plural:
            ordered = sorted(
                plural,
                key=lambda value: (0, int(value)) if str(value).isdigit() else (1, str(value)),
            )
            for index in ordered:
                lines.append(f"msgstr[{index}] " + _po_encode(plural[index]))
        else:
            lines.append("msgstr " + _po_encode(item.get("msgstr", "")))
        blocks.append("\n".join(lines))
    if not blocks:
        raise ConversionFailed("no PO entries to write")
    return "\n\n".join(blocks) + "\n"


def _po_rows(entries: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for item in entries:
        msgstr = item.get("msgstr")
        if msgstr is None:
            plural = item.get("msgstr_plural", {})
            if isinstance(plural, dict):
                msgstr = plural.get("0", plural.get(0, ""))
            else:
                msgstr = ""
        rows.append(
            {
                "msgctxt": item.get("msgctxt", ""),
                "msgid": item.get("msgid", ""),
                "msgstr": msgstr,
            }
        )
    return rows


def _po_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        entry: dict[str, object] = {
            "msgid": _stringify(row.get("msgid", "")),
            "msgstr": _stringify(row.get("msgstr", "")),
        }
        msgctxt = _stringify(row.get("msgctxt", ""))
        if msgctxt:
            entry["msgctxt"] = msgctxt
        entries.append(entry)
    if not entries:
        raise ConversionFailed("no PO rows found")
    return entries


class PoConverter(Converter):
    name = "po-convert"
    sources = frozenset({"po", "json", "csv", "tsv"})
    targets = frozenset({"po", "json", "csv", "tsv"})
    cost = 3
    note = "Convert gettext PO catalogs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("po", "json", "csv", "tsv")
        for target in ("po", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "po":
            entries = _parse_po(_read_text(source))
        elif src == "json":
            try:
                entries = _po_entries(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            entries = _po_from_rows(rows)
        if dst == "po":
            _write_text(target, _write_po(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_po_rows(entries), "\t" if dst == "tsv" else ","))


# -- SPDX tag-value ------------------------------------------------------

_SPDX_TAG = re.compile(r"^[A-Za-z][A-Za-z0-9.-]*$")


def _spdx_add(stanza: dict[str, object], tag: str, value: str) -> None:
    if tag not in stanza:
        stanza[tag] = value
        return
    existing = stanza[tag]
    if isinstance(existing, list):
        existing.append(value)
    else:
        stanza[tag] = [existing, value]


def _parse_spdx(text: str) -> dict[str, object]:
    stanzas: list[dict[str, object]] = []
    current: dict[str, object] = {}
    pending: tuple[str, list[str]] | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if pending is not None:
            tag, lines = pending
            lines.append(line)
            if "</text>" in line:
                _spdx_add(current, tag, "\n".join(lines))
                pending = None
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            if current:
                stanzas.append(current)
                current = {}
            continue
        if ":" not in line:
            raise ConversionFailed(f"invalid SPDX line: {line[:80]!r}")
        tag, _, value = line.partition(":")
        tag, value = tag.strip(), value.strip()
        if not _SPDX_TAG.fullmatch(tag):
            raise ConversionFailed(f"invalid SPDX tag: {tag!r}")
        if value.startswith("<text>") and "</text>" not in value:
            pending = (tag, [value])
            continue
        _spdx_add(current, tag, value)
    if pending is not None:
        raise ConversionFailed("unterminated SPDX <text> block")
    if current:
        stanzas.append(current)
    if not stanzas:
        raise ConversionFailed("no SPDX stanzas found")
    if "SPDXVersion" not in stanzas[0]:
        raise ConversionFailed("SPDX document is missing SPDXVersion in the first stanza")
    return {"stanzas": stanzas}


def _spdx_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("stanzas"), list):
        raw_stanzas = value["stanzas"]
    elif isinstance(value, dict):
        raw_stanzas = [value]
    elif isinstance(value, list):
        raw_stanzas = value
    else:
        raise ConversionFailed("SPDX JSON must be an object or a list of stanzas")
    stanzas: list[dict[str, object]] = []
    for raw in raw_stanzas:
        if not isinstance(raw, dict):
            raise ConversionFailed("SPDX stanza must be an object")
        stanza: dict[str, object] = {}
        for tag, val in raw.items():
            tag = str(tag).strip()
            if not _SPDX_TAG.fullmatch(tag):
                raise ConversionFailed(f"invalid SPDX tag: {tag!r}")
            values = val if isinstance(val, list) else [val]
            for item in values:
                text = _stringify(item)
                if "\n" in text and not (
                    text.startswith("<text>") and text.rstrip().endswith("</text>")
                ):
                    raise ConversionFailed(
                        "SPDX multi-line values must be wrapped in <text>...</text>"
                    )
                _spdx_add(stanza, tag, text)
        if stanza:
            stanzas.append(stanza)
    if not stanzas:
        raise ConversionFailed("no SPDX stanzas to write")
    if "SPDXVersion" not in stanzas[0]:
        raise ConversionFailed("SPDX document is missing SPDXVersion in the first stanza")
    return {"stanzas": stanzas}


def _write_spdx(doc: dict[str, object]) -> str:
    stanzas = doc.get("stanzas", [])
    if not isinstance(stanzas, list) or not stanzas:
        raise ConversionFailed("no SPDX stanzas to write")
    blocks: list[str] = []
    for stanza in stanzas:
        if not isinstance(stanza, dict):
            raise ConversionFailed("SPDX stanza must be an object")
        lines: list[str] = []
        for tag, value in stanza.items():
            values = value if isinstance(value, list) else [value]
            for item in values:
                lines.append(f"{tag}: {_stringify(item)}")
        if lines:
            blocks.append("\n".join(lines))
    if not blocks:
        raise ConversionFailed("no SPDX stanzas to write")
    return "\n\n".join(blocks) + "\n"


class SpdxConverter(Converter):
    name = "spdx-convert"
    sources = frozenset({"spdx", "json"})
    targets = frozenset({"spdx", "json"})
    cost = 3
    note = "Convert SPDX tag-value SBOM documents to/from JSON stanzas"
    pairs = frozenset({("spdx", "json"), ("json", "spdx")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "spdx":
            doc = _parse_spdx(_read_text(source))
        elif src == "json":
            try:
                doc = _spdx_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "spdx":
            _write_text(target, _write_spdx(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- TAP (Test Anything Protocol) ----------------------------------------

_TAP_TEST = re.compile(r"^(not )?ok(?:\s+(\d+))?(?:\s*-?\s*(.*))?$")
_TAP_PLAN = re.compile(r"^1\.\.(\d+)(?:\s*#\s*(SKIP|TODO)\b\s*(.*))?$", re.IGNORECASE)
_TAP_BAIL = re.compile(r"^Bail out!\s*(.*)$", re.IGNORECASE)
_TAP_DIRECTIVE = re.compile(r"(?:^|\s)#\s*(TODO|SKIP)\b\s*(.*)$", re.IGNORECASE)


def _tap_value(text: str) -> object:
    lowered = text.lower()
    if lowered in {"true", "yes"}:
        return True
    if lowered in {"false", "no"}:
        return False
    if lowered in {"null", "~", ""}:
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text.strip("'\"")


def _tap_diagnostics(lines: list[str]) -> dict[str, object]:
    if not lines:
        return {}
    cleaned = [line for line in lines if line.strip() not in {"---", "..."}]
    if not cleaned:
        return {}
    lines = cleaned
    indent = min(len(line) - len(line.lstrip()) for line in lines if line.strip())
    stripped = [line[indent:] if len(line) >= indent else line for line in lines]
    result: dict[str, object] = {}
    current_key: str | None = None
    ok = True
    for line in stripped:
        if not line.strip():
            continue
        if line.lstrip().startswith("- "):
            if current_key is None:
                ok = False
                break
            item = _tap_value(line.lstrip()[2:].strip())
            existing = result.get(current_key)
            if not isinstance(existing, list):
                existing = [] if existing is None else [existing]
                result[current_key] = existing
            existing.append(item)
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            if not key or " " in key:
                ok = False
                break
            current_key = key
            value = value.strip()
            result[key] = _tap_value(value) if value else []
            continue
        ok = False
        break
    if not ok:
        return {"raw": "\n".join(stripped).strip()}
    return result


def _parse_tap(text: str) -> dict[str, object]:
    document: dict[str, object] = {
        "version": None,
        "plan": None,
        "tests": [],
        "comments": [],
        "bail_out": None,
    }
    tests: list[dict[str, object]] = document["tests"]  # type: ignore[assignment]
    comments: list[str] = document["comments"]  # type: ignore[assignment]
    pending: list[str] = []
    expected = 1

    def flush_pending() -> None:
        if pending and tests:
            diagnostics = _tap_diagnostics(pending)
            if diagnostics:
                tests[-1]["diagnostics"] = diagnostics
        pending.clear()

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if raw.startswith((" ", "\t")):
            if raw.strip():
                pending.append(raw)
            continue
        flush_pending()
        line = raw.strip()
        if not line:
            continue
        version_match = re.match(r"^TAP version\s+(\d+)\s*$", line, re.IGNORECASE)
        if version_match:
            document["version"] = int(version_match.group(1))
            continue
        plan_match = _TAP_PLAN.match(line)
        if plan_match:
            plan: dict[str, object] = {"start": 1, "end": int(plan_match.group(1))}
            if plan_match.group(2):
                plan["directive"] = plan_match.group(2).upper()
                plan["reason"] = (plan_match.group(3) or "").strip()
            document["plan"] = plan
            continue
        bail_match = _TAP_BAIL.match(line)
        if bail_match:
            document["bail_out"] = bail_match.group(1).strip()
            continue
        test_match = _TAP_TEST.match(line)
        if test_match:
            if test_match.group(2):
                number = int(test_match.group(2))
            else:
                number = expected
            expected = max(expected, number) + 1
            rest = (test_match.group(3) or "").strip()
            if rest.startswith("-"):
                rest = rest[1:].strip()
            directive = None
            reason = ""
            directive_match = _TAP_DIRECTIVE.search(rest)
            if directive_match:
                directive = directive_match.group(1).upper()
                reason = directive_match.group(2).strip()
                rest = rest[:directive_match.start()].strip()
            entry: dict[str, object] = {
                "number": number,
                "ok": test_match.group(1) is None,
                "description": rest,
                "directive": directive,
                "reason": reason,
                "skip": directive == "SKIP",
                "todo": directive == "TODO",
            }
            tests.append(entry)
            continue
        if line.startswith("#"):
            comments.append(line[1:].strip())
            continue
        # Unknown unindented line: keep as a comment for lossless-ish handling.
        comments.append(line)
    flush_pending()
    if document["plan"] is None and not tests:
        raise ConversionFailed("no TAP test lines or plan found")
    return document


def _tap_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("tests"), list):
        document: dict[str, object] = {
            "version": value.get("version"),
            "plan": value.get("plan"),
            "tests": [],
            "comments": list(value.get("comments", [])) if isinstance(value.get("comments"), list) else [],
            "bail_out": value.get("bail_out"),
        }
        for index, raw in enumerate(value["tests"], 1):
            if not isinstance(raw, dict):
                raise ConversionFailed("TAP test entries must be objects")
            entry = _tap_normalize_test(raw, index)
            document["tests"].append(entry)  # type: ignore[union-attr]
        return document
    if isinstance(value, list):
        tests = [_tap_normalize_test(raw, index) for index, raw in enumerate(value, 1)]
        return {"version": None, "plan": None, "tests": tests, "comments": [], "bail_out": None}
    raise ConversionFailed("TAP JSON must be an object with a 'tests' list or a list of tests")


def _tap_normalize_test(raw: dict[str, object], index: int) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise ConversionFailed("TAP test entries must be objects")
    try:
        number = int(raw.get("number", index))
    except (TypeError, ValueError) as exc:
        raise ConversionFailed("TAP test number must be an integer") from exc
    ok_value = raw.get("ok", True)
    if isinstance(ok_value, str):
        ok = ok_value.strip().lower() in {"1", "true", "yes", "ok", "pass"}
    else:
        ok = bool(ok_value)
    directive = raw.get("directive")
    directive = str(directive).upper() if directive else None
    if directive not in {None, "TODO", "SKIP"}:
        raise ConversionFailed(f"invalid TAP directive: {directive!r}")
    entry: dict[str, object] = {
        "number": number,
        "ok": ok,
        "description": _stringify(raw.get("description", "")),
        "directive": directive,
        "reason": _stringify(raw.get("reason", "")),
        "skip": directive == "SKIP",
        "todo": directive == "TODO",
    }
    diagnostics = raw.get("diagnostics")
    if isinstance(diagnostics, str) and diagnostics.strip():
        try:
            diagnostics = json.loads(diagnostics)
        except json.JSONDecodeError:
            diagnostics = {"raw": diagnostics}
    if diagnostics:
        entry["diagnostics"] = diagnostics
    return entry


def _tap_rows(document: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for entry in document.get("tests", []):
        assert isinstance(entry, dict)
        rows.append(
            {
                "number": entry.get("number"),
                "ok": entry.get("ok"),
                "description": entry.get("description", ""),
                "directive": entry.get("directive") or "",
                "reason": entry.get("reason", ""),
                "skip": entry.get("skip", False),
                "todo": entry.get("todo", False),
                "diagnostics": json.dumps(entry["diagnostics"], ensure_ascii=False)
                if entry.get("diagnostics")
                else "",
            }
        )
    return rows


def _tap_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    if not rows:
        raise ConversionFailed("TAP CSV/TSV has no test rows")
    tests: list[dict[str, object]] = []
    for index, row in enumerate(rows, 1):
        diagnostics_text = (row.get("diagnostics") or "").strip()
        diagnostics = None
        if diagnostics_text:
            try:
                diagnostics = json.loads(diagnostics_text)
            except json.JSONDecodeError as exc:
                raise ConversionFailed("TAP diagnostics column must contain JSON") from exc
        directive = (row.get("directive") or "").strip().upper() or None
        if directive not in {None, "TODO", "SKIP"}:
            raise ConversionFailed(f"invalid TAP directive: {directive!r}")
        ok_text = (row.get("ok") or "").strip().lower()
        ok = ok_text in {"1", "true", "yes", "ok", "pass"} if ok_text else True
        entry: dict[str, object] = {
            "number": int(float(row.get("number") or index)),
            "ok": ok,
            "description": row.get("description") or "",
            "directive": directive,
            "reason": row.get("reason") or "",
            "skip": directive == "SKIP",
            "todo": directive == "TODO",
        }
        if diagnostics:
            entry["diagnostics"] = diagnostics
        tests.append(entry)
    return {"version": None, "plan": None, "tests": tests, "comments": [], "bail_out": None}


def _tap_line(entry: dict[str, object]) -> str:
    prefix = "ok" if entry.get("ok") else "not ok"
    number = entry.get("number")
    line = f"{prefix} {number}" if number is not None else prefix
    description = _stringify(entry.get("description", ""))
    if description:
        line += f" - {description}"
    directive = entry.get("directive")
    if directive:
        reason = _stringify(entry.get("reason", ""))
        line += f" # {directive}" + (f" {reason}" if reason else "")
    return line


def _tap_diagnostic_lines(value: object, indent: str = "  ") -> list[str]:
    if not isinstance(value, dict):
        return [f"{indent}{value}"]
    if "raw" in value and len(value) == 1:
        return [f"{indent}{line}" for line in str(value["raw"]).splitlines()]
    lines: list[str] = []
    for key, item in value.items():
        if isinstance(item, list):
            lines.append(f"{indent}{key}:")
            for entry in item:
                lines.append(f"{indent}  - {_stringify(entry)}")
        elif isinstance(item, dict):
            lines.append(f"{indent}{key}: {json.dumps(item, ensure_ascii=False)}")
        else:
            lines.append(f"{indent}{key}: {_stringify(item)}")
    return lines


def _write_tap(document: dict[str, object]) -> str:
    tests = document.get("tests", [])
    if not isinstance(tests, list):
        raise ConversionFailed("TAP document requires a tests list")
    lines: list[str] = []
    version = document.get("version")
    if version is not None:
        lines.append(f"TAP version {int(version)}")
    plan = document.get("plan")
    if isinstance(plan, dict) and plan.get("end") is not None:
        plan_line = f"1..{int(plan['end'])}"
        if plan.get("directive"):
            plan_line += f" # {plan['directive']}"
            if plan.get("reason"):
                plan_line += f" {plan['reason']}"
        lines.append(plan_line)
    for comment in document.get("comments", []) or []:
        lines.append(f"# {comment}")
    for entry in tests:
        if not isinstance(entry, dict):
            raise ConversionFailed("TAP test entries must be objects")
        lines.append(_tap_line(entry))
        diagnostics = entry.get("diagnostics")
        if diagnostics:
            lines.extend(_tap_diagnostic_lines(diagnostics))
    bail = document.get("bail_out")
    if bail:
        lines.append(f"Bail out! {bail}")
    if not tests and plan is None and not bail:
        raise ConversionFailed("no TAP tests to write")
    return "\n".join(lines) + "\n"


def _write_tap_markdown(document: dict[str, object]) -> str:
    tests = document.get("tests", [])
    if not isinstance(tests, list):
        raise ConversionFailed("TAP document requires a tests list")
    passed = sum(1 for entry in tests if isinstance(entry, dict) and entry.get("ok"))
    plan = document.get("plan")
    title = "TAP test results"
    lines = [f"# {title}", ""]
    if plan:
        lines.append(f"- **Plan:** 1..{plan.get('end')}")
    lines.append(f"- **Tests:** {len(tests)}")
    lines.append(f"- **Passed:** {passed}")
    lines.append(f"- **Failed:** {len(tests) - passed}")
    if document.get("bail_out"):
        lines.append(f"- **Bail out:** {document['bail_out']}")
    lines += ["", "| # | Result | Description | Directive |", "| --- | --- | --- | --- |"]
    for entry in tests:
        if not isinstance(entry, dict):
            continue
        status = "ok" if entry.get("ok") else "not ok"
        directive = entry.get("directive") or ""
        if directive and entry.get("reason"):
            directive = f"{directive}: {entry['reason']}"
        description = _stringify(entry.get("description", "")).replace("|", "\\|")
        lines.append(
            f"| {entry.get('number')} | {status} | {description} | {directive} |"
        )
    return "\n".join(lines) + "\n"


def _write_tap_text(document: dict[str, object]) -> str:
    tests = document.get("tests", [])
    if not isinstance(tests, list):
        raise ConversionFailed("TAP document requires a tests list")
    lines = [_tap_line(entry) for entry in tests if isinstance(entry, dict)]
    if not lines:
        raise ConversionFailed("no TAP tests to write")
    return "\n".join(lines) + "\n"


class TapConverter(Converter):
    name = "tap-convert"
    sources = frozenset({"tap", "json", "csv", "tsv"})
    targets = frozenset({"tap", "json", "csv", "tsv", "txt", "md"})
    cost = 3
    note = "Convert Test Anything Protocol (TAP) test results to/from JSON, CSV, TSV, text and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("tap", "json", "csv", "tsv")
        for target in ("tap", "json", "csv", "tsv", "txt", "md")
        if source != target
        and (source == "tap" or target in {"tap", "json", "csv", "tsv"})
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "tap":
            document = _parse_tap(_read_text(source))
        elif src == "json":
            try:
                document = _tap_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = _tap_from_rows(rows)
        if dst == "tap":
            _write_text(target, _write_tap(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "txt":
            _write_text(target, _write_tap_text(document))
        elif dst == "md":
            _write_text(target, _write_tap_markdown(document))
        else:
            _write_text(target, _delimited(_tap_rows(document), "\t" if dst == "tsv" else ","))


# -- SARIF ---------------------------------------------------------------

_SARIF_FIELDS = ("rule_id", "level", "message", "file", "line", "column", "tool")


def _sarif_results(document: dict[str, object]) -> list[dict[str, object]]:
    results = document.get("results")
    if not isinstance(results, list):
        raise ConversionFailed("SARIF document has no results array")
    rows: list[dict[str, object]] = []
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        location = item.get("locations")
        place: dict[str, object] = {}
        if isinstance(location, list) and location and isinstance(location[0], dict):
            physical = location[0].get("physicalLocation")
            if isinstance(physical, dict):
                address = physical.get("artifactLocation")
                if isinstance(address, dict):
                    place["file"] = address.get("uri", "")
                region = physical.get("region")
                if isinstance(region, dict):
                    place["line"] = region.get("startLine", "")
                    place["column"] = region.get("startColumn", "")
        message = item.get("message")
        rows.append(
            {
                "rule_id": item.get("ruleId", f"result-{index + 1}"),
                "level": item.get("level", "warning"),
                "message": message.get("text", "") if isinstance(message, dict) else str(message or ""),
                "file": place.get("file", ""),
                "line": place.get("line", ""),
                "column": place.get("column", ""),
                "tool": str(document.get("tool", "")),
            }
        )
    return rows


def _sarif_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "sarif", "version": "2.1.0", "results": value}
    if not isinstance(value, dict):
        raise ConversionFailed("SARIF document must be an object")
    document = dict(value)
    document.setdefault("format", "sarif")
    document.setdefault("version", "2.1.0")
    if "results" not in document:
        raise ConversionFailed("SARIF document has no results array")
    return document


def _sarif_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    results: list[dict[str, object]] = []
    tool = ""
    for row in rows:
        tool = tool or str(row.get("tool", ""))
        location: dict[str, object] = {}
        if row.get("file"):
            location["artifactLocation"] = {"uri": row["file"]}
        region: dict[str, object] = {}
        if row.get("line"):
            region["startLine"] = int(row["line"])
        if row.get("column"):
            region["startColumn"] = int(row["column"])
        if region:
            location["region"] = region
        result: dict[str, object] = {
            "ruleId": row.get("rule_id") or "unknown",
            "level": row.get("level") or "warning",
            "message": {"text": row.get("message", "")},
        }
        if location:
            result["locations"] = [{"physicalLocation": location}]
        results.append(result)
    return _sarif_document(
        {
            "format": "sarif",
            "version": "2.1.0",
            "tool": tool,
            "results": results,
        }
    )


def _write_sarif_text(document: dict[str, object]) -> str:
    lines = [f"SARIF {document.get('version', '2.1.0')}"]
    if document.get("tool"):
        lines.append(f"Tool: {document['tool']}")
    lines.append("")
    for row in _sarif_results(document):
        location = f"{row['file']}:{row['line']}" if row["file"] else "-"
        lines.append(
            f"[{str(row['level']).upper()}] {row['rule_id']} {location} - {row['message']}"
        )
    return "\n".join(lines) + "\n"


def _write_sarif_markdown(document: dict[str, object]) -> str:
    lines = ["# SARIF results", ""]
    rows = _sarif_results(document)
    if not rows:
        return "\n".join(lines) + "\n"
    lines.append("| Level | Rule | Location | Message |")
    lines.append("| --- | --- | --- | --- |")
    for row in rows:
        location = f"{row['file']}:{row['line']}" if row["file"] else "-"
        message = str(row["message"]).replace("|", "\\|")
        lines.append(
            f"| {row['level']} | {row['rule_id']} | {location} | {message} |"
        )
    return "\n".join(lines) + "\n"


class SarifConverter(Converter):
    name = "sarif-convert"
    sources = frozenset({"sarif", "json", "csv", "tsv"})
    targets = frozenset({"sarif", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert SARIF static-analysis results to/from JSON, CSV, TSV and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("sarif", "json", "csv", "tsv")
        for target in ("sarif", "json", "csv", "tsv", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src in {"sarif", "json"}:
            try:
                document = _sarif_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _sarif_from_rows(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "sarif":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "json":
            _write_text(target, json.dumps(_sarif_results(document), ensure_ascii=False, indent=2) + "\n")
        elif dst == "md":
            _write_text(target, _write_sarif_markdown(document))
        elif dst == "txt":
            _write_text(target, _write_sarif_text(document))
        else:
            _write_text(target, _delimited(_sarif_results(document), "\t" if dst == "tsv" else ","))


# -- Gherkin / Cucumber ---------------------------------------------------

_CUCUMBER_KEYWORDS = ("Feature", "Rule", "Background", "Scenario", "Scenario Outline", "Examples", "Given", "When", "Then", "And", "But")


def _parse_cucumber(text: str) -> dict[str, object]:
    document: dict[str, object] = {
        "format": "cucumber",
        "feature": "",
        "description": [],
        "scenarios": [],
    }
    scenario: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            continue
        step_keywords = {"Given", "When", "Then", "And", "But"}
        matched = next(
            (
                keyword
                for keyword in _CUCUMBER_KEYWORDS
                if line == keyword
                or line.startswith(keyword + ":")
                or (keyword in step_keywords and line.startswith(keyword + " "))
            ),
            None,
        )
        if matched is None:
            if scenario is not None:
                steps = scenario.get("steps")
                assert isinstance(steps, list) and steps
                last = steps[-1]
                assert isinstance(last, dict)
                last["docstring"] = str(last.get("docstring", "")) + line + "\n"
            else:
                assert isinstance(document["description"], list)
                document["description"].append(line)
            continue
        if line.startswith(matched + ":"):
            value = line.split(":", 1)[1].strip()
        elif matched in {"Given", "When", "Then", "And", "But"}:
            value = line[len(matched):].strip()
        else:
            value = ""
        if matched == "Feature":
            document["feature"] = value or "Feature"
        elif matched in {"Scenario", "Scenario Outline"}:
            scenario = {"keyword": matched, "name": value, "steps": []}
            assert isinstance(document["scenarios"], list)
            document["scenarios"].append(scenario)
        elif matched in {"Given", "When", "Then", "And", "But"}:
            if scenario is None:
                scenario = {"keyword": "Scenario", "name": "", "steps": []}
                assert isinstance(document["scenarios"], list)
                document["scenarios"].append(scenario)
            steps = scenario["steps"]
            assert isinstance(steps, list)
            steps.append({"keyword": matched, "text": value, "docstring": ""})
        elif matched == "Rule" and scenario is not None:
            scenario["rule"] = value
    return document


def _cucumber_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "cucumber", "feature": "Features", "scenarios": value}
    if not isinstance(value, dict):
        raise ConversionFailed("Cucumber document must be an object")
    document = dict(value)
    document.setdefault("format", "cucumber")
    scenarios = document.get("scenarios")
    if not isinstance(scenarios, list):
        raise ConversionFailed("Cucumber document has no scenarios array")
    return document


def _cucumber_rows(document: dict[str, object]) -> list[dict[str, object]]:
    scenarios = document.get("scenarios")
    assert isinstance(scenarios, list)
    rows: list[dict[str, object]] = []
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        for step in scenario.get("steps", []):
            if not isinstance(step, dict):
                continue
            rows.append(
                {
                    "feature": document.get("feature", ""),
                    "scenario": scenario.get("name", ""),
                    "keyword": step.get("keyword", ""),
                    "step": step.get("text", ""),
                    "docstring": step.get("docstring", ""),
                }
            )
    return rows


def _cucumber_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    scenarios: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    feature = ""
    for row in rows:
        feature = feature or row.get("feature", "")
        if not current or current.get("name") != row.get("scenario"):
            current = {"keyword": "Scenario", "name": row.get("scenario", ""), "steps": []}
            scenarios.append(current)
        steps = current["steps"]
        assert isinstance(steps, list)
        steps.append(
            {
                "keyword": row.get("keyword") or "Given",
                "text": row.get("step", ""),
                "docstring": row.get("docstring", ""),
            }
        )
    return _cucumber_document({"format": "cucumber", "feature": feature or "Features", "scenarios": scenarios})


def _write_cucumber(document: dict[str, object]) -> str:
    lines = [f"Feature: {document.get('feature', 'Features')}"]
    description = document.get("description")
    if isinstance(description, list):
        lines.extend(str(item) for item in description if item)
    scenarios = document.get("scenarios")
    assert isinstance(scenarios, list)
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        lines.append("")
        keyword = scenario.get("keyword") or "Scenario"
        name = scenario.get("name", "")
        lines.append(f"{keyword}: {name}" if name else f"{keyword}:")
        if scenario.get("rule"):
            lines.append(f"  Rule: {scenario['rule']}")
        for step in scenario.get("steps", []):
            if not isinstance(step, dict):
                continue
            lines.append(f"  {step.get('keyword', 'Given')} {step.get('text', '')}")
            if step.get("docstring"):
                lines.append('    """')
                lines.append(str(step["docstring"]).rstrip("\n"))
                lines.append('    """')
    return "\n".join(lines) + "\n"


def _write_cucumber_markdown(document: dict[str, object]) -> str:
    lines = [f"# {document.get('feature', 'Features')}", ""]
    scenarios = document.get("scenarios")
    assert isinstance(scenarios, list)
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        lines.append(f"## {scenario.get('name') or 'Scenario'}")
        for step in scenario.get("steps", []):
            if isinstance(step, dict):
                lines.append(f"- **{step.get('keyword', 'Given')}** {step.get('text', '')}")
        lines.append("")
    return "\n".join(lines) + "\n"


class CucumberConverter(Converter):
    name = "cucumber-convert"
    sources = frozenset({"cucumber", "json", "csv", "tsv"})
    targets = frozenset({"cucumber", "json", "csv", "tsv", "md"})
    cost = 3
    note = "Convert Gherkin feature files to/from JSON, CSV, TSV and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("cucumber", "json", "csv", "tsv")
        for target in ("cucumber", "json", "csv", "tsv", "md")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "cucumber":
            document = _parse_cucumber(_read_text(source))
        elif src == "json":
            try:
                document = _cucumber_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _cucumber_from_rows(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "cucumber":
            _write_text(target, _write_cucumber(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "md":
            _write_text(target, _write_cucumber_markdown(document))
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(_cucumber_rows(document), "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- XML test reports: TestNG and NUnit ------------------------------------

def _xml_test_rows(root: "ET.Element", kind: str) -> list[dict[str, object]]:
    """Flatten test cases from a TestNG or NUnit XML report."""
    rows: list[dict[str, object]] = []
    if kind == "testng":
        for case in root.iter():
            if _local_xml(case.tag) != "test-method":
                continue
            rows.append({
                "suite": case.attrib.get("name", ""),
                "name": case.attrib.get("name", ""),
                "status": case.attrib.get("status", ""),
                "duration_ms": case.attrib.get("duration-ms", ""),
                "class": case.attrib.get("class", ""),
                "message": _first_child_text(case, "exception"),
            })
    else:  # nunit
        for case in root.iter():
            if _local_xml(case.tag) not in {"test-case", "testcase"}:
                continue
            rows.append({
                "suite": case.attrib.get("classname", case.attrib.get("className", "")),
                "name": case.attrib.get("name", ""),
                "status": case.attrib.get("result", case.attrib.get("status", "")),
                "duration_ms": _numeric(case.attrib.get("duration", case.attrib.get("time", ""))),
                "class": case.attrib.get("classname", case.attrib.get("className", "")),
                "message": _first_child_text(case, "message"),
            })
    return rows


def _local_xml(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first_child_text(node: "ET.Element", local: str) -> str:
    for child in node.iter():
        if _local_xml(child.tag) == local:
            return "".join(child.itertext()).strip()[:500]
    return ""


def _numeric(value: str) -> str:
    try:
        return str(round(float(value.replace(",", "")) * 1000))
    except (ValueError, TypeError):
        return value


def _xml_test_summary(kind: str, rows: list[dict[str, object]]) -> dict[str, object]:
    totals: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", "")).lower() or "unknown"
        totals[status] = totals.get(status, 0) + 1
    return {
        "format": kind,
        "total": len(rows),
        "counts": totals,
        "cases": rows,
    }


def _write_xml_test_report(document: dict[str, object], dst: str) -> str:
    cases = document.get("cases", [])
    assert isinstance(cases, list)
    if dst == "json":
        return json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if dst in {"csv", "tsv"}:
        return _delimited(cases, "\t" if dst == "tsv" else ",")
    lines = [f"Format: {document['format']}", f"Total: {document['total']}"]
    counts = document.get("counts", {})
    assert isinstance(counts, dict)
    for status, count in counts.items():
        lines.append(f"{status}: {count}")
    lines.append("Cases:")
    for row in cases[:500]:
        assert isinstance(row, dict)
        lines.append(f"  [{row.get('status', '')}] {row.get('name', '')} ({row.get('duration_ms', '')} ms)")
    if dst == "md":
        lines = [f"# {str(document['format']).upper()} report", ""] + [
            f"- **{line.strip()}**" if line.startswith("  ") else f"- {line}" for line in lines[1:]
        ]
    return "\n".join(lines) + "\n"


class XmlTestReportConverter(Converter):
    name = "xml-test-report"
    sources = frozenset({"testng", "nunit"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 4
    note = "Convert TestNG and NUnit XML test reports to JSON, CSV, TSV and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("testng", "nunit")
        for target in ("json", "csv", "tsv", "md", "txt")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from xml.etree import ElementTree as ET
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        try:
            root = ET.parse(source).getroot()
        except ET.ParseError as exc:
            raise ConversionFailed(f"invalid XML: {exc}") from exc
        document = _xml_test_summary(src, _xml_test_rows(root, src))
        _write_text(target, _write_xml_test_report(document, dst))


# -- Code-quality and coverage reports ------------------------------------

_QUALITY_XML_FORMATS = frozenset({"cobertura", "trx", "xunit", "checkstyle", "pmd", "clover"})


def _quality_case(fmt: str, node: "ET.Element") -> dict[str, object]:
    """Flatten one checkstyle testcase / violation / coverage metric node."""
    local = _local_xml(node.tag)
    if fmt == "checkstyle":
        return {
            "kind": "file" if local == "file" else "error",
            "name": node.attrib.get("name", ""),
            "status": node.attrib.get("severity", ""),
            "detail": node.attrib.get("message", ""),
            "line": node.attrib.get("line", ""),
            "source": node.attrib.get("source", ""),
        }
    if fmt == "pmd":
        return {
            "kind": "file" if local == "file" else "violation",
            "name": node.attrib.get("name", ""),
            "status": node.attrib.get("priority", ""),
            "detail": "".join(node.itertext()).strip()[:500],
            "line": node.attrib.get("beginline", ""),
            "source": node.attrib.get("rule", ""),
        }
    if fmt == "cobertura":
        return {
            "kind": local,
            "name": node.attrib.get("name", node.attrib.get("filename", "")),
            "status": "",
            "detail": "",
            "line": node.attrib.get("line-rate", node.attrib.get("branch-rate", "")),
            "source": node.attrib.get("hits", ""),
        }
    if fmt == "clover":
        return {
            "kind": local,
            "name": node.attrib.get("name", ""),
            "status": "",
            "detail": "",
            "line": node.attrib.get("num", ""),
            "source": node.attrib.get("count", ""),
        }
    if fmt == "trx":
        return {
            "kind": local,
            "name": node.attrib.get("testName", node.attrib.get("name", "")),
            "status": node.attrib.get("outcome", ""),
            "detail": _first_child_text(node, "Message"),
            "line": "",
            "source": node.attrib.get("className", ""),
        }
    # xunit
    return {
        "kind": local,
        "name": node.attrib.get("name", ""),
        "status": node.attrib.get("result", ""),
        "detail": _first_child_text(node, "failure"),
        "line": "",
        "source": node.attrib.get("type", ""),
    }


def _quality_rows_from_xml(fmt: str, root: "ET.Element") -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if fmt == "checkstyle":
        targets = ("file", "error")
    elif fmt == "pmd":
        targets = ("file", "violation")
    elif fmt in {"cobertura", "clover"}:
        targets = ("class", "line", "package", "method", "project", "file", "metrics")
    elif fmt == "trx":
        targets = ("UnitTestResult",)
    else:
        targets = ("test", "testcase", "collection", "assembly")
    for node in root.iter():
        if _local_xml(node.tag) in targets:
            rows.append(_quality_case(fmt, node))
    return rows


def _parse_lcov(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    current: dict[str, object] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line == "end_of_record":
            if current:
                rows.append(current)
                current = {}
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key == "SF":
            current["source"] = value
        elif key == "FN":
            current.setdefault("functions", []).append(value)  # type: ignore[union-attr]
        elif key == "FNDA":
            parts = value.split(",", 1)
            current.setdefault("function_hits", []).append(  # type: ignore[union-attr]
                {"name": parts[0], "hits": parts[1] if len(parts) > 1 else ""}
            )
        elif key == "DA":
            parts = value.split(",")
            current.setdefault("lines", []).append(  # type: ignore[union-attr]
                {"line": parts[0], "hits": parts[1] if len(parts) > 1 else ""}
            )
        elif key == "BRDA":
            parts = value.split(",")
            current.setdefault("branches", []).append(  # type: ignore[union-attr]
                {"line": parts[0] if parts else "", "taken": parts[-1] if parts else ""}
            )
        elif key in {"LF", "LH", "FNF", "FNH", "BRF", "BRH"}:
            current[key.lower()] = value
    if current:
        rows.append(current)
    if not rows:
        raise ConversionFailed("no LCOV records found")
    return rows


def _quality_document(fmt: str, rows: list[dict[str, object]]) -> dict[str, object]:
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", "")).lower() or "record"
        counts[status] = counts.get(status, 0) + 1
    return {"format": fmt, "total": len(rows), "counts": counts, "cases": rows}


def _write_quality_report(document: dict[str, object], dst: str) -> str:
    cases = document.get("cases", [])
    assert isinstance(cases, list)
    if dst == "json":
        return json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if dst in {"csv", "tsv"}:
        return _delimited(cases, "\t" if dst == "tsv" else ",")
    lines = [f"Format: {document['format']}", f"Total: {document['total']}"]
    for row in cases[:500]:
        assert isinstance(row, dict)
        lines.append(
            f"  [{row.get('status','')}] {row.get('name','')} "
            f"{row.get('detail','')} (line {row.get('line','')})"
        )
    if dst == "md":
        lines = [f"# {str(document['format']).upper()} report", ""] + [
            f"- **{line.strip()}**" if line.startswith("  ") else f"- {line}" for line in lines[1:]
        ]
    return "\n".join(lines) + "\n"


class QualityReportConverter(Converter):
    name = "quality-report"
    sources = frozenset(_QUALITY_XML_FORMATS | {"lcov"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 4
    note = "Convert Cobertura/TRX/xUnit/Checkstyle/PMD/LCOV/Clover reports to JSON, CSV, TSV and Markdown"
    pairs = frozenset(
        (source, target)
        for source in (_QUALITY_XML_FORMATS | {"lcov"})
        for target in ("json", "csv", "tsv", "md", "txt")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from xml.etree import ElementTree as ET
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "lcov":
            rows = _parse_lcov(_read_text(source))
        elif src in _QUALITY_XML_FORMATS:
            try:
                root = ET.parse(source).getroot()
            except ET.ParseError as exc:
                raise ConversionFailed(f"invalid XML: {exc}") from exc
            rows = _quality_rows_from_xml(src, root)
            if not rows:
                raise ConversionFailed(f"no {src} records found")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        _write_text(target, _write_quality_report(_quality_document(src, rows), dst))


for _converter in (
    DockerfileConverter(), PkgConfigConverter(), PoConverter(), SpdxConverter(), TapConverter(),
    SarifConverter(), CucumberConverter(), XmlTestReportConverter(), QualityReportConverter(),
):
    register(_converter)
