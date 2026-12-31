"""Citation and bibliography formats: BibTeX, RIS, CSL JSON, MEDLINE and EndNote.

BibTeX entries (``@article{key, title = {...}}``), RIS records
(``TY  - JOUR`` ... ``ER  - ``), CSL JSON items, PubMed MEDLINE (``PMID-``),
EndNote tagged (``%0``) records and MODS XML are parsed into a shared entry
structure with ``type``, ``key`` and ``fields``, then emitted to/from JSON,
CSV and TSV. Standard library only; malformed input raises ConversionFailed
instead of writing a partially valid bibliography.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from ..errors import ConversionFailed
from . import report as _report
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


# -- CSL JSON ------------------------------------------------------------

_CSL_TO_BIB_TYPE = {
    "article": "article",
    "article-journal": "article",
    "article-magazine": "article",
    "article-newspaper": "article",
    "book": "book",
    "chapter": "incollection",
    "paper-conference": "inproceedings",
    "thesis": "phdthesis",
    "report": "techreport",
    "manuscript": "unpublished",
    "webpage": "misc",
    "post": "misc",
    "entry": "misc",
    "dataset": "misc",
    "software": "misc",
    "document": "misc",
}
_BIB_TO_CSL_TYPE = {
    "article": "article-journal",
    "book": "book",
    "incollection": "chapter",
    "inproceedings": "paper-conference",
    "conference": "paper-conference",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "techreport": "report",
    "unpublished": "manuscript",
    "manual": "book",
    "booklet": "book",
    "proceedings": "book",
    "misc": "article",
}


def _csl_author_text(authors: object) -> list[str]:
    names: list[str] = []
    if isinstance(authors, list):
        for item in authors:
            if isinstance(item, dict):
                literal = _stringify(item.get("literal", "")).strip()
                if literal:
                    names.append(literal)
                    continue
                given = _stringify(item.get("given", "")).strip()
                family = _stringify(item.get("family", "")).strip()
                name = " ".join(part for part in (given, family) if part)
                if name:
                    names.append(name)
            elif item not in (None, ""):
                names.append(_stringify(item).strip())
    elif isinstance(authors, str):
        names = [part.strip() for part in authors.split(" and ") if part.strip()]
    return names


def _csl_year(item: dict[str, object]) -> str:
    issued = item.get("issued")
    if isinstance(issued, dict):
        parts = issued.get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            year = parts[0][0]
            if year not in (None, ""):
                return _stringify(year)
    for key in ("issued", "year", "date"):
        value = item.get(key)
        if value not in (None, ""):
            match = re.search(r"\d{4}", _stringify(value))
            if match:
                return match.group(0)
    return ""


def _parse_csljson(text: str) -> list[dict[str, object]]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConversionFailed(f"invalid CSL JSON: {exc}") from exc
    if isinstance(value, dict):
        nested = value.get("items")
        value = nested if isinstance(nested, list) else [value]
    if not isinstance(value, list):
        raise ConversionFailed("CSL JSON must be an array of items or an object with items")
    entries: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        csl_type = _stringify(item.get("type", "article-journal")).strip().lower()
        entry_type = _CSL_TO_BIB_TYPE.get(csl_type, "misc")
        fields: dict[str, object] = {}

        def put(key: str, raw: object) -> None:
            if raw not in (None, ""):
                fields[key] = raw

        put("title", _stringify(item.get("title", "")).strip())
        author = _csl_author_text(item.get("author"))
        if author:
            fields["author"] = " and ".join(author)
        editor = _csl_author_text(item.get("editor"))
        if editor:
            fields["editor"] = " and ".join(editor)
        put("journal", _stringify(item.get("container-title", "")).strip())
        for source_key, target_key in (
            ("volume", "volume"),
            ("issue", "number"),
            ("page", "pages"),
            ("DOI", "doi"),
            ("URL", "url"),
            ("publisher", "publisher"),
            ("publisher-place", "address"),
            ("edition", "edition"),
            ("abstract", "abstract"),
            ("language", "language"),
            ("ISBN", "isbn"),
            ("ISSN", "issn"),
            ("note", "note"),
            ("number", "number"),
        ):
            raw = item.get(source_key)
            if isinstance(raw, list):
                raw = ", ".join(_stringify(part) for part in raw)
            if raw not in (None, ""):
                fields[target_key] = _stringify(raw).strip()
        year = _csl_year(item)
        if year:
            fields["year"] = year
        keywords = item.get("keyword")
        if keywords:
            if isinstance(keywords, list):
                keywords = ", ".join(_stringify(part) for part in keywords)
            fields["keywords"] = _stringify(keywords).strip()
        key = _stringify(item.get("id", item.get("citation-key", ""))).strip()
        entries.append({"type": entry_type, "key": key, "fields": fields})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("CSL JSON entry limit exceeded")
    if not entries:
        raise ConversionFailed("no CSL JSON entries found")
    return entries


def _split_author_names(value: object) -> list[dict[str, str]]:
    names: list[dict[str, str]] = []
    if isinstance(value, list):
        value = " and ".join(_stringify(item) for item in value)
    for name in re.split(r"\s+and\s+", _stringify(value)):
        name = name.strip()
        if not name:
            continue
        if "," in name:
            family, _, given = name.partition(",")
            entry = {"family": family.strip()}
            if given.strip():
                entry["given"] = given.strip()
            names.append(entry)
        else:
            parts = name.split()
            if len(parts) == 1:
                names.append({"family": parts[0]})
            else:
                names.append({"given": " ".join(parts[:-1]), "family": parts[-1]})
    return names


def _write_csljson(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    items: list[dict[str, object]] = []
    for index, entry in enumerate(entries):
        entry_type = _stringify(entry.get("type", "misc")).strip().lower() or "misc"
        fields = entry.get("fields") if isinstance(entry.get("fields"), dict) else {}
        item: dict[str, object] = {
            "id": _stringify(entry.get("key", "")).strip() or f"item{index + 1}",
            "type": _BIB_TO_CSL_TYPE.get(entry_type, "article"),
        }
        if fields.get("title") not in (None, ""):
            item["title"] = _field_text("title", fields["title"])
        authors = _split_author_names(fields.get("author"))
        if authors:
            item["author"] = authors
        editors = _split_author_names(fields.get("editor"))
        if editors:
            item["editor"] = editors
        container = fields.get("journal") or fields.get("booktitle")
        if container not in (None, ""):
            item["container-title"] = _field_text("journal", container)
        for key, csl_key in (
            ("volume", "volume"),
            ("number", "issue"),
            ("pages", "page"),
            ("doi", "DOI"),
            ("url", "URL"),
            ("publisher", "publisher"),
            ("address", "publisher-place"),
            ("edition", "edition"),
            ("abstract", "abstract"),
            ("language", "language"),
            ("isbn", "ISBN"),
            ("issn", "ISSN"),
            ("note", "note"),
        ):
            if fields.get(key) not in (None, ""):
                item[csl_key] = _field_text(key, fields[key])
        year = _stringify(fields.get("year", "")).strip()
        if year:
            match = re.search(r"\d{4}", year)
            value: object = int(match.group(0)) if match else year
            item["issued"] = {"date-parts": [[value]]}
        keywords = fields.get("keywords")
        if keywords not in (None, ""):
            item["keyword"] = _field_text("keywords", keywords)
        items.append(item)
    return json.dumps(items, ensure_ascii=False, indent=2) + "\n"


# -- MEDLINE / NBIB ------------------------------------------------------

_NBIB_LINE = re.compile(r"^([A-Z]{2,4})\s*- ?(.*)$")


def _nbib_entry(tags: dict[str, list[str]]) -> dict[str, object]:
    pub_types = [value.lower() for value in tags.get("PT", []) if value]
    entry_type = "misc"
    if any("book" in item for item in pub_types) and not any("article" in item for item in pub_types):
        entry_type = "book"
    elif any(
        token in item
        for item in pub_types
        for token in ("journal article", "review", "clinical trial", "editorial", "letter")
    ) or "JT" in tags or "TA" in tags:
        entry_type = "article"
    elif any("conference" in item for item in pub_types):
        entry_type = "inproceedings"
    elif any("thesis" in item for item in pub_types):
        entry_type = "phdthesis"

    def first(*keys: str) -> str:
        for key in keys:
            values = tags.get(key)
            if values and values[0]:
                return values[0]
        return ""

    fields: dict[str, object] = {}
    title = first("TI", "BTI")
    if title:
        fields["title"] = title
    raw_authors = tags.get("AU") or tags.get("FAU") or []
    authors = []
    for value in raw_authors:
        if not value:
            continue
        if "," not in value:
            match = re.match(r"^(.*?)\s+([A-Z]{1,4})$", value)
            if match:
                value = f"{match.group(1)}, {match.group(2)}"
        authors.append(value)
    if authors:
        fields["author"] = " and ".join(authors)
    journal = first("JT", "TA", "T2")
    if journal:
        fields["journal"] = journal
    year = first("DP", "DEP")
    match = re.search(r"\d{4}", year)
    if match:
        fields["year"] = match.group(0)
    for tag, key in (
        ("VI", "volume"), ("IP", "number"), ("PG", "pages"),
        ("AB", "abstract"), ("LA", "language"),
    ):
        value = first(tag)
        if value:
            fields[key] = value
    doi = ""
    for tag in ("LID", "AID"):
        for value in tags.get(tag, []):
            if "[doi]" in value.lower():
                doi = value.split("[", 1)[0].strip()
                break
        if doi:
            break
    if not doi:
        doi = first("DOI")
    if doi:
        fields["doi"] = doi
    keywords = [
        value for value in tags.get("MH", []) + tags.get("OT", []) + tags.get("KW", [])
        if value
    ]
    if keywords:
        fields["keywords"] = ", ".join(keywords)
    if tags.get("IS"):
        fields["issn" if entry_type == "article" else "isbn"] = tags["IS"][0]
    if tags.get("ISBN"):
        fields["isbn"] = tags["ISBN"][0]
    key = first("PMID")
    return {"type": entry_type, "key": key, "fields": fields}


def _parse_nbib(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    current: dict[str, list[str]] | None = None
    last_tag = ""

    def flush() -> None:
        nonlocal current, last_tag
        if current is not None:
            entries.append(_nbib_entry(current))
            current = None
        last_tag = ""

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        match = _NBIB_LINE.match(line)
        if match:
            tag = match.group(1)
            value = match.group(2).strip()
            if tag == "PMID" and current is not None and "PMID" in current:
                flush()
            if current is None:
                current = {}
            current.setdefault(tag, []).append(value)
            last_tag = tag
            if tag == "ER":
                flush()
        elif current is not None and last_tag and raw.startswith("      "):
            current[last_tag][-1] = (current[last_tag][-1] + " " + line.strip()).strip()
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("MEDLINE/NBIB record limit exceeded")
    flush()
    if not entries:
        raise ConversionFailed("no MEDLINE/NBIB records found")
    return entries


def _write_nbib(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    blocks: list[str] = []
    for index, entry in enumerate(entries):
        fields = entry.get("fields") if isinstance(entry.get("fields"), dict) else {}
        lines: list[str] = []
        key = _stringify(entry.get("key", "")).strip()
        lines.append(f"PMID- {key if key.isdigit() else index + 1}")
        if fields.get("title") not in (None, ""):
            lines.append(f"TI  - {_field_text('title', fields['title'])}")
        authors = fields.get("author")
        if authors not in (None, ""):
            for author in re.split(r"\s+and\s+", _field_text("author", authors)):
                if author.strip():
                    lines.append(f"AU  - {author.strip()}")
        if fields.get("journal") not in (None, ""):
            lines.append(f"JT  - {_field_text('journal', fields['journal'])}")
        if fields.get("year") not in (None, ""):
            lines.append(f"DP  - {_field_text('year', fields['year'])}")
        for tag, key_name in (
            ("VI", "volume"), ("IP", "number"), ("PG", "pages"),
            ("AB", "abstract"), ("LA", "language"),
        ):
            if fields.get(key_name) not in (None, ""):
                lines.append(f"{tag}  - {_field_text(key_name, fields[key_name])}")
        if fields.get("doi") not in (None, ""):
            lines.append(f"LID - {_field_text('doi', fields['doi'])} [doi]")
        keywords = fields.get("keywords")
        if keywords not in (None, ""):
            for keyword in re.split(r"[,;]", _field_text("keywords", keywords)):
                if keyword.strip():
                    lines.append(f"MH  - {keyword.strip()}")
        for tag, key_name in (("IS", "issn"), ("ISBN", "isbn")):
            if fields.get(key_name) not in (None, ""):
                lines.append(f"{tag} - {_field_text(key_name, fields[key_name])}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


# -- EndNote tagged ------------------------------------------------------

_ENDNOTE_TO_BIB_TYPE = {
    "journal article": "article",
    "magazine article": "article",
    "newspaper article": "article",
    "book": "book",
    "edited book": "book",
    "book section": "incollection",
    "conference paper": "inproceedings",
    "conference proceedings": "inproceedings",
    "thesis": "phdthesis",
    "report": "techreport",
    "unpublished work": "unpublished",
    "manuscript": "manual",
    "web page": "misc",
    "electronic source": "misc",
    "patent": "misc",
    "computer program": "misc",
    "generic": "misc",
}
_BIB_TO_ENDNOTE_TYPE = {
    "article": "Journal Article",
    "book": "Book",
    "incollection": "Book Section",
    "inproceedings": "Conference Paper",
    "conference": "Conference Paper",
    "phdthesis": "Thesis",
    "mastersthesis": "Thesis",
    "techreport": "Report",
    "unpublished": "Unpublished Work",
    "manual": "Manuscript",
    "misc": "Generic",
}


def _endnote_entry(tags: dict[str, list[str]]) -> dict[str, object]:
    kind = _stringify((tags.get("0") or ["Generic"])[0]).strip().lower()
    entry_type = _ENDNOTE_TO_BIB_TYPE.get(kind, "misc")
    fields: dict[str, object] = {}

    def first(*keys: str) -> str:
        for key in keys:
            values = tags.get(key)
            if values and values[0]:
                return values[0].strip()
        return ""

    title = first("T")
    if title:
        fields["title"] = title
    authors = [value.strip() for value in tags.get("A", []) if value.strip()]
    if authors:
        fields["author"] = " and ".join(authors)
    journal = first("J", "B")
    if journal:
        fields["journal"] = journal
    year = first("D")
    match = re.search(r"\d{4}", year)
    if match:
        fields["year"] = match.group(0)
    for tag, key in (
        ("V", "volume"), ("N", "number"), ("P", "pages"), ("R", "doi"),
        ("U", "url"), ("X", "abstract"), ("I", "publisher"), ("7", "edition"),
        ("G", "language"), ("@", "isbn"),
    ):
        value = first(tag)
        if value:
            fields[key] = value
    editors = [value.strip() for value in tags.get("E", []) if value.strip()]
    if editors:
        fields["editor"] = " and ".join(editors)
    keywords = [value.strip() for value in tags.get("K", []) if value.strip()]
    if keywords:
        fields["keywords"] = ", ".join(keywords)
    return {"type": entry_type, "key": "", "fields": fields}


def _parse_endnote(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    current: dict[str, list[str]] | None = None
    last_tag = ""
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        if line.startswith("%") and len(line) >= 2:
            tag = line[1]
            value = line[2:].strip()
            if tag == "0":
                if current is not None:
                    entries.append(_endnote_entry(current))
                current = {"0": [value]}
            elif current is None:
                raise ConversionFailed("EndNote record must start with %0")
            else:
                current.setdefault(tag, []).append(value)
            last_tag = tag
        elif current is not None and last_tag:
            current[last_tag][-1] = (current[last_tag][-1] + " " + line.strip()).strip()
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("EndNote record limit exceeded")
    if current is not None:
        entries.append(_endnote_entry(current))
    if not entries:
        raise ConversionFailed("no EndNote records found")
    return entries


def _write_endnote(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    blocks: list[str] = []
    for entry in entries:
        fields = entry.get("fields") if isinstance(entry.get("fields"), dict) else {}
        entry_type = _stringify(entry.get("type", "misc")).strip().lower() or "misc"
        lines = [f"%0 {_BIB_TO_ENDNOTE_TYPE.get(entry_type, 'Generic')}"]
        if fields.get("title") not in (None, ""):
            lines.append(f"%T {_field_text('title', fields['title'])}")
        authors = fields.get("author")
        if authors not in (None, ""):
            for author in re.split(r"\s+and\s+", _field_text("author", authors)):
                if author.strip():
                    lines.append(f"%A {author.strip()}")
        editors = fields.get("editor")
        if editors not in (None, ""):
            for editor in re.split(r"\s+and\s+", _field_text("editor", editors)):
                if editor.strip():
                    lines.append(f"%E {editor.strip()}")
        journal = fields.get("journal") or fields.get("booktitle")
        if journal not in (None, ""):
            lines.append(f"%J {_field_text('journal', journal)}")
        if fields.get("year") not in (None, ""):
            lines.append(f"%D {_field_text('year', fields['year'])}")
        for key, tag in (
            ("volume", "V"), ("number", "N"), ("pages", "P"), ("doi", "R"),
            ("url", "U"), ("abstract", "X"), ("publisher", "I"),
            ("edition", "7"), ("language", "G"), ("isbn", "@"),
        ):
            if fields.get(key) not in (None, ""):
                lines.append(f"%{tag} {_field_text(key, fields[key])}")
        keywords = fields.get("keywords")
        if keywords not in (None, ""):
            for keyword in re.split(r"[,;]", _field_text("keywords", keywords)):
                if keyword.strip():
                    lines.append(f"%K {keyword.strip()}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


# -- MODS XML ------------------------------------------------------------

def _mods_children(element: ET.Element, name: str) -> list[ET.Element]:
    return [
        child for child in list(element)
        if child.tag.rsplit("}", 1)[-1].lower() == name
    ]


def _mods_text(element: ET.Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _parse_mods(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid MODS XML: {exc}") from exc
    nodes: list[ET.Element] = []

    def walk(element: ET.Element) -> None:
        for child in list(element):
            if child.tag.rsplit("}", 1)[-1].lower() == "mods":
                nodes.append(child)
            else:
                walk(child)

    if root.tag.rsplit("}", 1)[-1].lower() == "mods":
        nodes.append(root)
    else:
        walk(root)
    entries: list[dict[str, object]] = []
    for node in nodes:
        fields: dict[str, object] = {}
        genres = [_mods_text(item).lower() for item in _mods_children(node, "genre")]
        related = _mods_children(node, "relateditem")
        host = next(
            (item for item in related if (item.get("type") or "").lower() == "host"),
            None,
        )
        entry_type = "misc"
        if any("article" in genre for genre in genres) or host is not None:
            entry_type = "article"
        elif any("book" in genre for genre in genres):
            entry_type = "book"
        elif any("thesis" in genre for genre in genres):
            entry_type = "phdthesis"
        elif any("report" in genre for genre in genres):
            entry_type = "techreport"
        elif any("conference" in genre for genre in genres):
            entry_type = "inproceedings"
        title_parts: list[str] = []
        for info in _mods_children(node, "titleinfo"):
            if (info.get("type") or "").lower() == "alternative":
                continue
            for part in ("title", "subtitle"):
                for element in _mods_children(info, part):
                    value = _mods_text(element)
                    if value:
                        title_parts.append(value)
            if title_parts:
                break
        if title_parts:
            fields["title"] = ": ".join(title_parts[:2])
        authors: list[str] = []
        for name in _mods_children(node, "name"):
            kind = (name.get("type") or "").lower()
            if kind not in ("", "personal"):
                continue
            family = ""
            given = ""
            plain: list[str] = []
            for part in _mods_children(name, "namepart"):
                value = _mods_text(part)
                if not value:
                    continue
                part_type = (part.get("type") or "").lower()
                if part_type == "family":
                    family = value
                elif part_type == "given":
                    given = value
                else:
                    plain.append(value)
            if family or given:
                authors.append(" ".join(item for item in (given, family) if item))
            elif plain:
                authors.append(" ".join(plain))
        if authors:
            fields["author"] = " and ".join(authors)
        for origin in _mods_children(node, "origininfo"):
            date = next(
                (value for value in (_mods_text(item) for item in _mods_children(origin, "dateissued")) if value),
                "",
            )
            if date:
                match = re.search(r"\d{4}", date)
                if match:
                    fields.setdefault("year", match.group(0))
            for tag, key in (("publisher", "publisher"), ("edition", "edition")):
                value = next(
                    (item for item in (_mods_text(el) for el in _mods_children(origin, tag)) if item),
                    "",
                )
                if value:
                    fields.setdefault(key, value)
        for identifier in _mods_children(node, "identifier"):
            kind = (identifier.get("type") or "").lower()
            value = _mods_text(identifier)
            if not value:
                continue
            if kind == "doi":
                fields.setdefault("doi", value)
            elif kind in {"uri", "url"}:
                fields.setdefault("url", value)
            elif kind in {"isbn", "issn"}:
                fields.setdefault(kind, value)
        key = next(
            (value for value in (_mods_text(item) for item in _mods_children(node, "recordidentifier")) if value),
            "",
        )
        if host is not None:
            host_title = ""
            for info in _mods_children(host, "titleinfo"):
                for element in _mods_children(info, "title"):
                    host_title = _mods_text(element)
                    if host_title:
                        break
                if host_title:
                    break
            if host_title:
                fields["journal"] = host_title
            for part in _mods_children(host, "part"):
                for detail in _mods_children(part, "detail"):
                    kind = (detail.get("type") or "").lower()
                    number = next(
                        (value for value in (_mods_text(item) for item in _mods_children(detail, "number")) if value),
                        "",
                    )
                    if kind == "volume" and number:
                        fields["volume"] = number
                    elif kind == "issue" and number:
                        fields["number"] = number
                extent = next(
                    (value for value in (_mods_text(item) for item in _mods_children(part, "extent")) if value),
                    "",
                )
                if extent and "pages" not in fields:
                    fields["pages"] = extent
        abstract = next(
            (value for value in (_mods_text(item) for item in _mods_children(node, "abstract")) if value),
            "",
        )
        if abstract:
            fields["abstract"] = abstract
        for language in _mods_children(node, "language"):
            term = next(
                (value for value in (_mods_text(item) for item in _mods_children(language, "languageterm")) if value),
                "",
            )
            if term:
                fields["language"] = term
                break
        topics: list[str] = []
        for subject in _mods_children(node, "subject"):
            topics.extend(
                _mods_text(item) for item in _mods_children(subject, "topic") if _mods_text(item)
            )
        if topics:
            fields["keywords"] = ", ".join(topics)
        entries.append({"type": entry_type, "key": key, "fields": fields})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("MODS record limit exceeded")
    if not entries:
        raise ConversionFailed("no MODS records found")
    return entries


def _write_mods(entries: list[dict[str, object]]) -> str:
    if not entries:
        raise ConversionFailed("no entries to write")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<modsCollection xmlns="http://www.loc.gov/mods/v3">',
    ]
    for entry in entries:
        fields = entry.get("fields") if isinstance(entry.get("fields"), dict) else {}
        entry_type = _stringify(entry.get("type", "misc")).strip().lower() or "misc"
        lines.append("  <mods>")
        if fields.get("title") not in (None, ""):
            lines.append(
                f"    <titleInfo><title>{_xml_escape(_field_text('title', fields['title']))}</title></titleInfo>"
            )
        authors = fields.get("author")
        if authors not in (None, ""):
            for author in re.split(r"\s+and\s+", _field_text("author", authors)):
                author = author.strip()
                if not author:
                    continue
                parts = author.split()
                if len(parts) >= 2:
                    given = _xml_escape(" ".join(parts[:-1]))
                    family = _xml_escape(parts[-1])
                    lines.append(
                        f'    <name type="personal"><namePart type="given">{given}</namePart>'
                        f'<namePart type="family">{family}</namePart></name>'
                    )
                else:
                    lines.append(
                        f'    <name type="personal"><namePart>{_xml_escape(author)}</namePart></name>'
                    )
        genre = {
            "article": "article",
            "book": "book",
            "incollection": "book chapter",
            "inproceedings": "conference paper",
            "phdthesis": "thesis",
            "techreport": "report",
        }.get(entry_type, "document")
        lines.append(f"    <genre>{_xml_escape(genre)}</genre>")
        origin_parts: list[str] = []
        if fields.get("publisher") not in (None, ""):
            origin_parts.append(
                f"<publisher>{_xml_escape(_field_text('publisher', fields['publisher']))}</publisher>"
            )
        if fields.get("year") not in (None, ""):
            origin_parts.append(
                f"<dateIssued>{_xml_escape(_field_text('year', fields['year']))}</dateIssued>"
            )
        if fields.get("edition") not in (None, ""):
            origin_parts.append(
                f"<edition>{_xml_escape(_field_text('edition', fields['edition']))}</edition>"
            )
        if origin_parts:
            lines.append("    <originInfo>" + "".join(origin_parts) + "</originInfo>")
        for key, kind in (("doi", "doi"), ("url", "uri"), ("isbn", "isbn"), ("issn", "issn")):
            if fields.get(key) not in (None, ""):
                lines.append(
                    f'    <identifier type="{kind}">{_xml_escape(_field_text(key, fields[key]))}</identifier>'
                )
        if entry.get("key"):
            lines.append(f"    <recordIdentifier>{_xml_escape(_stringify(entry['key']))}</recordIdentifier>")
        host_bits: list[str] = []
        journal = fields.get("journal") or fields.get("booktitle")
        if journal not in (None, ""):
            host_bits.append(
                f"<titleInfo><title>{_xml_escape(_field_text('journal', journal))}</title></titleInfo>"
            )
        part_bits: list[str] = []
        if fields.get("volume") not in (None, ""):
            part_bits.append(
                f'<detail type="volume"><number>{_xml_escape(_field_text("volume", fields["volume"]))}</number></detail>'
            )
        if fields.get("number") not in (None, ""):
            part_bits.append(
                f'<detail type="issue"><number>{_xml_escape(_field_text("number", fields["number"]))}</number></detail>'
            )
        if fields.get("pages") not in (None, ""):
            part_bits.append(
                f'<extent unit="pages">{_xml_escape(_field_text("pages", fields["pages"]))}</extent>'
            )
        if part_bits:
            host_bits.append("<part>" + "".join(part_bits) + "</part>")
        if host_bits:
            lines.append('    <relatedItem type="host">' + "".join(host_bits) + "</relatedItem>")
        if fields.get("abstract") not in (None, ""):
            lines.append(
                f"    <abstract>{_xml_escape(_field_text('abstract', fields['abstract']))}</abstract>"
            )
        if fields.get("language") not in (None, ""):
            lines.append(
                f"    <language><languageTerm>{_xml_escape(_field_text('language', fields['language']))}</languageTerm></language>"
            )
        keywords = fields.get("keywords")
        if keywords not in (None, ""):
            topics = [
                item.strip()
                for item in re.split(r"[,;]", _field_text("keywords", keywords))
                if item.strip()
            ]
            if topics:
                lines.append(
                    "    <subject>"
                    + "".join(f"<topic>{_xml_escape(topic)}</topic>" for topic in topics)
                    + "</subject>"
                )
        lines.append("  </mods>")
    lines.append("</modsCollection>")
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
    if src == "csljson":
        return _parse_csljson(_read_text(source))
    if src == "nbib":
        return _parse_nbib(_read_text(source))
    if src == "endnote":
        return _parse_endnote(_read_text(source))
    if src == "mods":
        return _parse_mods(_read_text(source))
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
    elif dst == "csljson":
        _write_text(target, _write_csljson(entries))
    elif dst == "nbib":
        _write_text(target, _write_nbib(entries))
    elif dst == "endnote":
        _write_text(target, _write_endnote(entries))
    elif dst == "mods":
        _write_text(target, _write_mods(entries))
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


_CITATION_NEW = frozenset({"csljson", "nbib", "endnote", "mods"})
_CITATION_ALL = ("bib", "ris", "csljson", "nbib", "endnote", "mods", "json", "csv", "tsv")


class CitationConverter(Converter):
    name = "citation-convert"
    sources = frozenset(_CITATION_ALL)
    targets = frozenset(_CITATION_ALL)
    cost = 3
    note = (
        "Convert CSL JSON, MEDLINE/NBIB, EndNote and MODS citations to/from "
        "BibTeX, RIS, JSON, CSV and TSV"
    )
    pairs = frozenset(
        (source, target)
        for source in _CITATION_ALL
        for target in _CITATION_ALL
        if source != target and (source in _CITATION_NEW or target in _CITATION_NEW)
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        entries = _load(ctx.source_ext(source), source)
        _emit(entries, ctx.target_ext(target), target)


def _parse_cff(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not (
        "cff-version" in value or "cff_version" in value
    ):
        raise ConversionFailed("CITATION.cff requires a cff-version key")
    raw = dict(value)
    if "cff_version" in raw and "cff-version" not in raw:
        raw["cff-version"] = raw.pop("cff_version")
    authors = raw.get("authors", [])
    if not isinstance(authors, list):
        authors = []
    rows: list[dict[str, object]] = [
        {"field": key, "value": item}
        for key, item in raw.items()
        if key != "authors"
    ]
    for author in authors:
        if isinstance(author, dict):
            rows.append(
                {
                    "name": author.get("name", author.get("family-names", "")),
                    "given-names": author.get("given-names", ""),
                    "family-names": author.get("family-names", ""),
                    "orcid": author.get("orcid", ""),
                    "affiliation": author.get("affiliation", ""),
                }
            )
        else:
            rows.append({"name": str(author)})
    return {
        "format": "cff",
        "cff_version": str(raw.get("cff-version", "")),
        "title": str(raw.get("title", "")),
        "authors": authors,
        "rows": rows,
        "document": raw,
    }


def _write_cff(document: dict[str, object]) -> str:
    from .text import obj_to_yaml

    raw = document.get("document")
    if isinstance(raw, dict) and "cff-version" in raw:
        ordered = {"cff-version": raw["cff-version"]}
        ordered.update({key: item for key, item in raw.items() if key != "cff-version"})
        return obj_to_yaml(ordered)
    raw = {
        "cff-version": str(document.get("cff_version", "1.2.0")),
        "message": "If you use this software, please cite it as below.",
        "title": str(document.get("title", "")),
        "authors": document.get("authors", []),
    }
    return obj_to_yaml(raw)


class CffConverter(Converter):
    name = "cff-convert"
    sources = frozenset({"cff", "json", "yaml"})
    targets = frozenset({"cff", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert CITATION.cff metadata to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("cff", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "cff"), ("yaml", "cff")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from .text import obj_to_yaml, yaml_to_obj

        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = _report.read_text(source)
        if src == "json":
            value = _report.read_json(source, "CITATION.cff JSON")
        elif src == "yaml":
            try:
                value = yaml_to_obj(text)
            except Exception as exc:
                raise ConversionFailed(f"invalid CITATION.cff YAML: {exc}") from exc
        else:
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                try:
                    value = yaml_to_obj(text)
                except Exception as exc:
                    raise ConversionFailed(f"invalid CITATION.cff: {exc}") from exc
        document = _parse_cff(value)
        if dst == "cff":
            _report.write_text(target, _write_cff(document))
        elif dst == "yaml":
            _report.write_text(target, obj_to_yaml(document["document"]))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="CITATION.cff")


for _converter in (BibConverter(), RisConverter(), CitationConverter(), CffConverter()):
    register(_converter)
