"""Citation and bibliography formats: BibTeX and RIS.

BibTeX entries (``@article{key, title = {...}}``) and RIS records
(``TY  - JOUR`` ... ``ER  - ``) are parsed into a shared entry structure with
``type``, ``key`` and ``fields``, then emitted to/from JSON, CSV and TSV.
Standard library only; malformed input raises ConversionFailed instead of
writing a partially valid bibliography.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_ENTRIES = 100_000

_RIS_LINE = re.compile(r"^([A-Z0-9]{2})  -(?: (.*))?$")

_RIS_TO_BIB_TYPE = {
    "JOUR": "article",
    "JF": "article",
    "BOOK": "book",
    "CHAP": "incollection",
    "CONF": "inproceedings",
    "CPAPER": "inproceedings",
    "THES": "phdthesis",
    "RPRT": "techreport",
    "GEN": "misc",
    "ELEC": "misc",
    "WEB": "misc",
    "PAT": "misc",
    "UNPB": "unpublished",
    "MANSCPT": "manual",
}
_BIB_TO_RIS_TYPE = {
    "article": "JOUR",
    "book": "BOOK",
    "incollection": "CHAP",
    "inproceedings": "CONF",
    "conference": "CONF",
    "phdthesis": "THES",
    "mastersthesis": "THES",
    "techreport": "RPRT",
    "unpublished": "UNPB",
    "manual": "MANSCPT",
    "booklet": "BOOK",
    "proceedings": "BOOK",
    "misc": "GEN",
}
_RIS_SINGLE_FIELDS = {
    "TI": "title",
    "T1": "title",
    "JO": "journal",
    "JF": "journal",
    "T2": "journal",
    "JA": "journal",
    "VL": "volume",
    "IS": "number",
    "DO": "doi",
    "UR": "url",
    "L2": "url",
    "AB": "abstract",
    "N2": "abstract",
    "PB": "publisher",
    "ET": "edition",
    "LA": "language",
    "M3": "type",
}


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "; ".join(_stringify(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _field_text(key: str, value: object) -> str:
    if isinstance(value, list):
        if key == "author":
            return " and ".join(_stringify(item) for item in value)
        return "; ".join(_stringify(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return _stringify(value)


def _delimited(rows: list[dict[str, object]], delimiter: str) -> str:
    import csv
    import io

    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    fields = fields or ["type", "key"]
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


# -- BibTeX --------------------------------------------------------------

def _find_top_level(text: str, start: int, target: str) -> int:
    depth = 0
    in_quote = False
    index = start
    while index < len(text):
        char = text[index]
        if in_quote:
            if char == "\\" and index + 1 < len(text):
                index += 2
                continue
            if char == '"':
                in_quote = False
        elif char == '"' and depth == 0:
            in_quote = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == target and depth == 0:
            return index
        index += 1
    return -1


def _parse_bib_atom(text: str, index: int, macros: dict[str, str]) -> tuple[str, int]:
    length = len(text)
    while index < length and text[index].isspace():
        index += 1
    if index >= length:
        raise ConversionFailed("unexpected end of BibTeX value")
    char = text[index]
    if char == "{":
        depth = 1
        cursor = index + 1
        chunks: list[str] = []
        while cursor < length and depth:
            current = text[cursor]
            if current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    break
            chunks.append(current)
            cursor += 1
        if depth:
            raise ConversionFailed("unclosed brace in BibTeX value")
        return "".join(chunks), cursor + 1
    if char == '"':
        cursor = index + 1
        chunks = []
        while cursor < length:
            current = text[cursor]
            if current == "\\" and cursor + 1 < length:
                chunks.append(current)
                chunks.append(text[cursor + 1])
                cursor += 2
                continue
            if current == '"':
                return "".join(chunks), cursor + 1
            chunks.append(current)
            cursor += 1
        raise ConversionFailed("unclosed quote in BibTeX value")
    cursor = index
    while cursor < length and not text[cursor].isspace() and text[cursor] not in {",", "#"}:
        cursor += 1
    token = text[index:cursor]
    return macros.get(token.lower(), token), cursor


def _parse_bib_value(text: str, index: int, macros: dict[str, str]) -> tuple[str, int]:
    parts: list[str] = []
    while True:
        part, index = _parse_bib_atom(text, index, macros)
        parts.append(part)
        while index < len(text) and text[index].isspace():
            index += 1
        if index < len(text) and text[index] == "#":
            index += 1
            continue
        return "".join(parts), index


def _parse_bib_fields(text: str, macros: dict[str, str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    index = 0
    length = len(text)
    while index < length:
        while index < length and (text[index].isspace() or text[index] == ","):
            index += 1
        if index >= length:
            break
        match = re.match(r"[A-Za-z][A-Za-z0-9_\-:.]*", text[index:])
        if not match:
            raise ConversionFailed(f"invalid BibTeX field near: {text[index:index + 24]!r}")
        name = match.group(0).lower()
        index += match.end()
        while index < length and text[index].isspace():
            index += 1
        if index >= length or text[index] != "=":
            raise ConversionFailed(f"missing '=' after BibTeX field {name!r}")
        index += 1
        value, index = _parse_bib_value(text, index, macros)
        fields[name] = value.strip()
    return fields


def _parse_bibtex(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    macros: dict[str, str] = {}
    position = 0
    length = len(text)
    while True:
        at = text.find("@", position)
        if at < 0:
            break
        cursor = at + 1
        while cursor < length and (text[cursor].isalpha() or text[cursor] == "_"):
            cursor += 1
        entry_type = text[at + 1:cursor].strip().lower()
        while cursor < length and text[cursor].isspace():
            cursor += 1
        if cursor >= length or text[cursor] not in "{(":
            position = at + 1
            continue
        opener = text[cursor]
        closer = "}" if opener == "{" else ")"
        start = cursor + 1
        scan = start
        brace_depth = 0
        paren_depth = 1 if opener == "(" else 0
        end = -1
        while scan < length:
            char = text[scan]
            if char == "{":
                brace_depth += 1
            elif char == "}":
                if brace_depth == 0 and closer == "}":
                    end = scan
                    break
                brace_depth -= 1
            elif opener == "(" and brace_depth == 0 and char == "(":
                paren_depth += 1
            elif opener == "(" and brace_depth == 0 and char == ")":
                paren_depth -= 1
                if paren_depth == 0:
                    end = scan
                    break
            scan += 1
        if end < 0:
            raise ConversionFailed(f"unclosed BibTeX entry @{entry_type}")
        body = text[start:end]
        position = end + 1
        if not entry_type or entry_type in {"comment", "preamble"}:
            continue
        if entry_type == "string":
            match = re.match(r"\s*([A-Za-z][A-Za-z0-9_\-:.]*)\s*=", body)
            if not match:
                continue
            name = match.group(1).lower()
            value, _ = _parse_bib_value(body, match.end(), macros)
            macros[name] = value.strip()
            continue
        comma = _find_top_level(body, 0, ",")
        if comma < 0:
            key = body.strip()
            rest = ""
        else:
            key = body[:comma].strip()
            rest = body[comma + 1:]
        fields = _parse_bib_fields(rest, macros)
        entries.append({"type": entry_type, "key": key, "fields": fields})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("BibTeX entry limit exceeded")
    if not entries:
        raise ConversionFailed("no BibTeX entries found")
    return entries


def _write_bibtex(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    lines: list[str] = []
    for index, entry in enumerate(entries):
        entry_type = _stringify(entry.get("type", "misc")).strip().lower() or "misc"
        if not re.fullmatch(r"[a-z][a-z0-9_]*", entry_type):
            raise ConversionFailed(f"invalid BibTeX entry type: {entry_type!r}")
        key = _stringify(entry.get("key", "")).strip()
        if not key:
            key = f"entry{index + 1}"
        key = re.sub(r"[\s,{}()]", "_", key)
        fields = entry.get("fields")
        if not isinstance(fields, dict):
            raise ConversionFailed("BibTeX entry fields must be an object")
        lines.append(f"@{entry_type}{{{key},")
        for name, value in fields.items():
            if value in (None, ""):
                continue
            field_name = re.sub(r"[^A-Za-z0-9_\-:.]", "", str(name)).lower()
            if not field_name:
                continue
            text = _field_text(field_name, value)
            if text.count("{") != text.count("}"):
                text = text.replace("{", "(").replace("}", ")")
            lines.append(f"  {field_name} = {{{text}}},")
        lines.append("}")
    return "\n".join(lines) + "\n"


# -- RIS -----------------------------------------------------------------

def _parse_ris(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    current: dict[str, list[str]] | None = None
    last_tag = ""
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        match = _RIS_LINE.match(line)
        if not match:
            if current is not None and last_tag:
                values = current[last_tag]
                values[-1] = (values[-1] + " " + line.strip()).strip()
                continue
            raise ConversionFailed(f"invalid RIS line: {line!r}")
        tag = match.group(1)
        value = (match.group(2) or "").strip()
        if tag == "TY":
            if current is not None:
                entries.append(_ris_entry(current))
            current = {"TY": [value]}
            last_tag = "TY"
        elif tag == "ER":
            if current is not None:
                entries.append(_ris_entry(current))
                current = None
            last_tag = ""
        elif current is None:
            raise ConversionFailed("RIS record does not start with TY")
        else:
            current.setdefault(tag, []).append(value)
            last_tag = tag
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("RIS record limit exceeded")
    if current is not None:
        entries.append(_ris_entry(current))
    if not entries:
        raise ConversionFailed("no RIS records found")
    return entries


def _ris_entry(tags: dict[str, list[str]]) -> dict[str, object]:
    code = (tags.get("TY") or ["GEN"])[0].upper() or "GEN"
    bib_type = _RIS_TO_BIB_TYPE.get(code, "misc")
    fields: dict[str, object] = {}
    authors: list[str] = []
    pages_start = ""
    pages_end = ""
    for tag, values in tags.items():
        if tag in {"TY", "ER"}:
            continue
        if tag in {"AU", "A1"}:
            authors.extend(value for value in values if value)
            continue
        if tag == "PY":
            year = values[0]
            match = re.search(r"\d{4}", year)
            fields["year"] = match.group(0) if match else year
            continue
        if tag == "Y1":
            match = re.search(r"\d{4}", values[0])
            fields["year"] = match.group(0) if match else values[0]
            continue
        if tag == "DA":
            match = re.search(r"\d{4}", values[0])
            fields["year"] = match.group(0) if match else values[0]
            continue
        if tag == "SP":
            pages_start = values[0]
            continue
        if tag == "EP":
            pages_end = values[0]
            continue
        if tag == "KW":
            fields["keywords"] = ", ".join(value for value in values if value)
            continue
        if tag == "SN":
            fields["issn" if bib_type == "article" else "isbn"] = values[0]
            continue
        key = _RIS_SINGLE_FIELDS.get(tag)
        if key:
            fields[key] = values[0]
        else:
            fields[f"ris_{tag.lower()}"] = " ".join(value for value in values if value)
    if authors:
        fields["author"] = " and ".join(authors)
    if pages_start:
        fields["pages"] = f"{pages_start}--{pages_end}" if pages_end else pages_start
    return {"type": bib_type, "key": "", "fields": fields}


def _write_ris(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    lines: list[str] = []
    for entry in entries:
        entry_type = _stringify(entry.get("type", "misc")).strip().lower()
        code = _BIB_TO_RIS_TYPE.get(entry_type, "GEN")
        lines.append(f"TY  - {code}")
        fields = entry.get("fields")
        if not isinstance(fields, dict):
            raise ConversionFailed("RIS entry fields must be an object")
        for name, value in fields.items():
            if value in (None, ""):
                continue
            key = str(name).lower()
            text = _field_text(key, value)
            if key == "author":
                for author in re.split(r"\s+and\s+", text):
                    if author.strip():
                        lines.append(f"AU  - {author.strip()}")
            elif key in {"title", "journal", "volume", "number", "doi", "url", "abstract", "publisher", "edition", "language", "type"}:
                tag = {
                    "title": "TI", "journal": "JO", "volume": "VL", "number": "IS",
                    "doi": "DO", "url": "UR", "abstract": "AB", "publisher": "PB",
                    "edition": "ET", "language": "LA", "type": "M3",
                }[key]
                lines.append(f"{tag}  - {text}")
            elif key == "year":
                lines.append(f"PY  - {text}")
            elif key in {"isbn", "issn"}:
                lines.append(f"SN  - {text}")
            elif key == "keywords":
                for keyword in re.split(r"[,;]", text):
                    if keyword.strip():
                        lines.append(f"KW  - {keyword.strip()}")
            elif key == "pages":
                parts = re.split(r"\s*--?\s*", text, maxsplit=1)
                lines.append(f"SP  - {parts[0]}")
                if len(parts) > 1 and parts[1]:
                    lines.append(f"EP  - {parts[1]}")
            elif key == "editor":
                lines.append(f"A2  - {text}")
            elif key == "note":
                lines.append(f"N1  - {text}")
            elif key.startswith("ris_") and len(key) == 6:
                lines.append(f"{key[4:].upper()}  - {text}")
        lines.append("ER  - ")
    return "\n".join(lines) + "\n"


# -- shared serialization ------------------------------------------------

def _normalize_entry(item: object) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ConversionFailed("bibliography entry must be an object")
    entry_type = _stringify(item.get("type", "misc")).strip().lower() or "misc"
    key = _stringify(item.get("key", "")).strip()
    raw_fields = item.get("fields")
    if isinstance(raw_fields, dict):
        fields = {str(name): value for name, value in raw_fields.items() if value not in (None, "")}
    else:
        fields = {
            str(name): value
            for name, value in item.items()
            if name not in {"type", "key"} and value not in (None, "")
        }
    return {"type": entry_type, "key": key, "fields": fields}


def _entries_from_data(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        for name in ("entries", "records", "items"):
            nested = value.get(name)
            if isinstance(nested, list):
                value = nested
                break
        else:
            value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("bibliography JSON must be a list or object with entries")
    entries = [_normalize_entry(item) for item in value]
    if not entries:
        raise ConversionFailed("no bibliography entries found")
    return entries


def _entries_from_rows(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for row in rows:
        if not any(str(value).strip() for value in row.values() if value is not None):
            continue
        item = _normalize_entry({str(key): value for key, value in row.items() if key is not None})
        entries.append(item)
    if not entries:
        raise ConversionFailed("no bibliography entries found")
    return entries


def _entries_to_rows(entries: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for entry in entries:
        row: dict[str, object] = {"type": entry.get("type", "misc"), "key": entry.get("key", "")}
        fields = entry.get("fields", {})
        if isinstance(fields, dict):
            for name, value in fields.items():
                row[str(name)] = _field_text(str(name), value)
        rows.append(row)
    return rows


def _load(src: str, source: Path) -> list[dict[str, object]]:
    if src == "bib":
        return _parse_bibtex(_read_text(source))
    if src == "ris":
        return _parse_ris(_read_text(source))
    if src == "json":
        try:
            value = json.loads(_read_text(source))
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid JSON: {exc}") from exc
        return _entries_from_data(value)
    if src in {"csv", "tsv"}:
        return _entries_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
    raise ConversionFailed(f"unsupported source format: {src}")


def _emit(entries: list[dict[str, object]], dst: str, target: Path) -> None:
    if dst == "bib":
        _write_text(target, _write_bibtex(entries))
    elif dst == "ris":
        _write_text(target, _write_ris(entries))
    elif dst == "json":
        _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
    elif dst in {"csv", "tsv"}:
        _write_text(target, _delimited(_entries_to_rows(entries), "\t" if dst == "tsv" else ","))
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


class BibConverter(Converter):
    name = "bib-convert"
    sources = frozenset({"bib", "ris", "json", "csv", "tsv"})
    targets = frozenset({"bib", "ris", "json", "csv", "tsv"})
    cost = 3
    note = "Convert BibTeX bibliographies to/from RIS, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("bib", "json", "csv", "tsv")
        for target in ("bib", "json", "csv", "tsv")
        if source != target
    ) | {("ris", "bib")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        entries = _load(ctx.source_ext(source), source)
        _emit(entries, ctx.target_ext(target), target)


class RisConverter(Converter):
    name = "ris-convert"
    sources = frozenset({"ris", "bib", "json", "csv", "tsv"})
    targets = frozenset({"ris", "bib", "json", "csv", "tsv"})
    cost = 3
    note = "Convert RIS records to/from BibTeX, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ris", "json", "csv", "tsv")
        for target in ("ris", "json", "csv", "tsv")
        if source != target
    ) | {("bib", "ris")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        entries = _load(ctx.source_ext(source), source)
        _emit(entries, ctx.target_ext(target), target)


for _converter in (BibConverter(), RisConverter()):
    register(_converter)
