"""Bioinformatics text formats: FASTA, FASTQ, BED, GFF/GTF and GenBank.

Parsers are intentionally small and dependency-free. They handle the common
plain-text dialects used in day-to-day sequence and feature work, and convert
records to/from JSON, CSV and TSV so the data can enter the rest of the graph.
Every converter declares explicit ``pairs``; malformed input raises
ConversionFailed rather than writing a syntactically valid-looking but empty
file.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_RECORDS = 200_000


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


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


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _as_rows(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("records", "features", "rows", "items"):
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


def _require_records(rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ConversionFailed("no records found in source data")


# -- FASTA ---------------------------------------------------------------

def _parse_fasta(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    header: str | None = None
    chunks: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            if header is not None:
                records.append(_fasta_record(header, "".join(chunks)))
                if len(records) > _MAX_RECORDS:
                    raise ConversionFailed("FASTA record limit exceeded")
            header = line[1:].strip()
            chunks = []
        else:
            if header is None:
                raise ConversionFailed("FASTA sequence line before any header")
            chunks.append("".join(line.split()))
    if header is not None:
        records.append(_fasta_record(header, "".join(chunks)))
    _require_records(records)
    return records


def _fasta_record(header: str, sequence: str) -> dict[str, object]:
    parts = header.split(None, 1)
    return {
        "id": parts[0] if parts else "",
        "description": parts[1] if len(parts) > 1 else "",
        "sequence": sequence,
    }


def _write_fasta(rows: list[dict[str, object]], width: int = 60) -> str:
    _require_records(rows)
    lines: list[str] = []
    for row in rows:
        identifier = _stringify(row.get("id", ""))
        description = _stringify(row.get("description", ""))
        header = ">" + identifier + ((" " + description) if description else "")
        lines.append(header)
        sequence = "".join(str(row.get("sequence", "")).split()).upper()
        if not sequence:
            raise ConversionFailed("FASTA record has an empty sequence")
        for start in range(0, len(sequence), width):
            lines.append(sequence[start:start + width])
    return "\n".join(lines) + "\n"


# -- FASTQ ---------------------------------------------------------------

def _parse_fastq(text: str) -> list[dict[str, object]]:
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip() != ""]
    if len(lines) % 4:
        raise ConversionFailed("FASTQ records must use four lines each")
    records: list[dict[str, object]] = []
    for index in range(0, len(lines), 4):
        header, sequence, plus, quality = lines[index:index + 4]
        if not header.startswith("@") or not plus.startswith("+"):
            raise ConversionFailed(f"invalid FASTQ record at line {index + 1}")
        if len(sequence) != len(quality):
            raise ConversionFailed("FASTQ sequence and quality lengths differ")
        parts = header[1:].strip().split(None, 1)
        records.append(
            {
                "id": parts[0] if parts else "",
                "description": parts[1] if len(parts) > 1 else "",
                "sequence": sequence,
                "quality": quality,
            }
        )
        if len(records) > _MAX_RECORDS:
            raise ConversionFailed("FASTQ record limit exceeded")
    _require_records(records)
    return records


def _write_fastq(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    lines: list[str] = []
    for row in rows:
        identifier = _stringify(row.get("id", ""))
        description = _stringify(row.get("description", ""))
        header = "@" + identifier + ((" " + description) if description else "")
        sequence = "".join(str(row.get("sequence", "")).split())
        quality = str(row.get("quality", ""))
        if not sequence or len(sequence) != len(quality):
            raise ConversionFailed("FASTQ needs a sequence and equal-length quality")
        lines.extend([header, sequence, "+", quality])
    return "\n".join(lines) + "\n"


# -- BED -----------------------------------------------------------------

_BED_FIELDS = (
    "chrom", "start", "end", "name", "score", "strand",
    "thickStart", "thickEnd", "itemRgb", "blockCount", "blockSizes", "blockStarts",
)


def _parse_bed(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "track", "browser")):
            continue
        values = line.split("\t") if "\t" in line else line.split()
        if len(values) < 3:
            raise ConversionFailed(f"BED line needs at least 3 columns: {line!r}")
        try:
            int(values[1])
            int(values[2])
        except ValueError as exc:
            raise ConversionFailed(f"BED coordinates must be integers: {line!r}") from exc
        row: dict[str, object] = {
            "chrom": values[0],
            "start": int(values[1]),
            "end": int(values[2]),
        }
        for index, key in enumerate(_BED_FIELDS[3:], start=3):
            if index < len(values):
                row[key] = values[index]
        rows.append(row)
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("BED record limit exceeded")
    _require_records(rows)
    return rows


def _write_bed(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    lines: list[str] = []
    for row in rows:
        values: list[str] = []
        for key in _BED_FIELDS:
            if key not in row:
                break
            values.append(_stringify(row[key]))
        if len(values) < 3:
            raise ConversionFailed("BED row needs chrom, start and end")
        lines.append("\t".join(values))
    return "\n".join(lines) + "\n"


# -- GFF -----------------------------------------------------------------

_GFF_FIELDS = ("seqid", "source", "type", "start", "end", "score", "strand", "phase", "attributes")


def _parse_gff(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        values = line.split("\t")
        if len(values) != 9:
            raise ConversionFailed(f"GFF lines need 9 tab-separated columns: {line!r}")
        row: dict[str, object] = dict(zip(_GFF_FIELDS, values))
        row["attributes"] = _parse_attributes(values[8])
        rows.append(row)
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("GFF record limit exceeded")
    _require_records(rows)
    return rows


def _parse_attributes(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for pair in value.rstrip(";").split(";"):
        if not pair:
            continue
        if "=" in pair:
            key, _, item = pair.partition("=")
        elif " " in pair:
            key, _, item = pair.partition(" ")
        else:
            continue
        result[key.strip()] = item.strip()
    return result


def _write_attributes(value: object) -> str:
    if isinstance(value, dict):
        return ";".join(f"{key}={_stringify(item)}" for key, item in value.items())
    return _stringify(value).rstrip(";")


def _write_gff(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    lines = ["##gff-version 3"]
    for row in rows:
        values: list[str] = []
        for index, key in enumerate(_GFF_FIELDS):
            raw = row.get(key, ".")
            value = _write_attributes(raw) if key == "attributes" else _stringify(raw)
            values.append(value if value else ".")
        lines.append("\t".join(values))
    return "\n".join(lines) + "\n"


# -- GenBank -------------------------------------------------------------

_LOCUS_FIELDS = ("name", "length", "type", "topology", "division", "date")


def _parse_genbank(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    sequence: list[str] = []
    in_origin = False
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if line.startswith("LOCUS"):
            if current is not None:
                records.append(current)
            tokens = line.split()
            meta = dict(zip(_LOCUS_FIELDS, tokens[1:]))
            current = {"locus": meta, "features": [], "sequence": ""}
            in_origin = False
        elif current is None:
            continue
        elif line.startswith("FEATURES"):
            in_origin = False
        elif line.startswith("ORIGIN"):
            in_origin = True
        elif line.strip() == "//":
            if current is not None:
                current["sequence"] = "".join(sequence)
                records.append(current)
                current = None
            sequence = []
            in_origin = False
        elif in_origin:
            sequence.extend("".join(line.split()[1:]))
        elif line.startswith("     ") and line.strip() and not line.startswith("/"):
            parts = line.strip().split(None, 1)
            key = parts[0].lower()
            if key in {"source", "gene", "cds", "exon", "misc_feature"}:
                current["features"].append({"type": key, "location": parts[1] if len(parts) > 1 else ""})
    if current is not None:
        current["sequence"] = "".join(sequence)
        records.append(current)
    _require_records(records)
    return records


def _write_genbank(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    blocks: list[str] = []
    for row in rows:
        locus = row.get("locus") if isinstance(row.get("locus"), dict) else {}
        name = _stringify(locus.get("name", row.get("id", "sequence")))
        sequence = "".join(str(row.get("sequence", "")).split()).upper()
        if not sequence:
            raise ConversionFailed("GenBank record has an empty sequence")
        lines = [
            f"LOCUS       {name} {len(sequence)} bp    DNA     linear   UNK 01-JAN-2000",
            "FEATURES             Location/Qualifiers",
        ]
        features = row.get("features", [])
        if isinstance(features, list):
            for feature in features:
                if isinstance(feature, dict):
                    kind = _stringify(feature.get("type", "misc_feature"))
                    location = _stringify(feature.get("location", "1.." + str(len(sequence))))
                    lines.append(f"     {kind:16}{location}")
        lines.append("ORIGIN")
        for start in range(0, len(sequence), 60):
            chunk = sequence[start:start + 60]
            groups = " ".join(chunk[i:i + 10].lower() for i in range(0, len(chunk), 10))
            lines.append(f"{start + 1:9} {groups}")
        lines.append("//")
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + "\n"


# -- converters ----------------------------------------------------------

class FastaConverter(Converter):
    name = "fasta-convert"
    sources = frozenset({"fasta", "fastq", "genbank", "json", "csv", "tsv"})
    targets = frozenset({"fasta", "json", "csv", "tsv"})
    cost = 3
    note = "Convert FASTA sequences to/from records, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("fasta", "json", "csv", "tsv")
        for target in ("fasta", "json", "csv", "tsv")
        if source != target
    ) | {("fastq", "fasta"), ("genbank", "fasta")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "fastq":
            rows = _parse_fastq(_read_text(source))
        elif src == "genbank":
            rows = _genbank_to_rows(_parse_genbank(_read_text(source)))
        else:
            rows = _parse_fasta(_read_text(source))
        _emit(rows, dst, target)


def _genbank_to_rows(records: list[dict[str, object]]) -> list[dict[str, object]]:
    return [{"id": record.get("locus", {}).get("name", ""), "sequence": record.get("sequence", "")} for record in records]


class FastqConverter(Converter):
    name = "fastq-convert"
    sources = frozenset({"fastq", "fasta", "json", "csv", "tsv"})
    targets = frozenset({"fastq", "json", "csv", "tsv"})
    cost = 3
    note = "Convert FASTQ reads, including quality scores, to/from records"
    pairs = frozenset(
        (source, target)
        for source in ("fastq", "json", "csv", "tsv")
        for target in ("fastq", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "fasta":
            rows = [
                {"id": row.get("id", ""), "description": row.get("description", ""),
                 "sequence": row.get("sequence", ""), "quality": "I" * len(str(row.get("sequence", "")))}
                for row in _parse_fasta(_read_text(source))
            ]
            ctx.notes.append("FASTA has no quality scores; FASTQ quality was synthesized with 'I'.")
        else:
            rows = _parse_fastq(_read_text(source))
        _emit(rows, dst, target)


class BedConverter(Converter):
    name = "bed-convert"
    sources = frozenset({"bed", "gff", "json", "csv", "tsv"})
    targets = frozenset({"bed", "gff", "json", "csv", "tsv"})
    cost = 3
    note = "Convert BED intervals to/from GFF, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("bed", "gff", "json", "csv", "tsv")
        for target in ("bed", "gff", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "gff":
            rows = _gff_to_bed(_parse_gff(_read_text(source)))
        else:
            rows = _parse_bed(_read_text(source))
        if dst == "gff":
            rows = _bed_to_gff(rows)
        _emit(rows, dst, target)


def _gff_to_bed(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for row in rows:
        attributes = row.get("attributes", {})
        name = ""
        if isinstance(attributes, dict):
            name = str(attributes.get("ID") or attributes.get("Name") or "")
        try:
            start = int(str(row.get("start", "1"))) - 1
            end = int(str(row.get("end", "1")))
        except ValueError as exc:
            raise ConversionFailed("GFF coordinates must be integers") from exc
        result.append(
            {
                "chrom": row.get("seqid", ""),
                "start": start,
                "end": end,
                "name": name,
                "score": row.get("score", "."),
                "strand": row.get("strand", "."),
            }
        )
    return result


def _bed_to_gff(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for row in rows:
        try:
            start = int(str(row.get("start", "0"))) + 1
            end = int(str(row.get("end", "0")))
        except ValueError as exc:
            raise ConversionFailed("BED coordinates must be integers") from exc
        attributes = {"ID": str(row.get("name", "region"))}
        result.append(
            {
                "seqid": row.get("chrom", ""),
                "source": "convert-anything",
                "type": "region",
                "start": start,
                "end": end,
                "score": row.get("score", "."),
                "strand": row.get("strand", "."),
                "phase": ".",
                "attributes": attributes,
            }
        )
    return result


class GffConverter(Converter):
    name = "gff-convert"
    sources = frozenset({"gff", "bed", "json", "csv", "tsv"})
    targets = frozenset({"gff", "bed", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GFF/GTF annotations to/from BED, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gff", "bed", "json", "csv", "tsv")
        for target in ("gff", "bed", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "bed":
            rows = _bed_to_gff(_parse_bed(_read_text(source)))
        else:
            rows = _parse_gff(_read_text(source))
        if dst == "bed":
            rows = _gff_to_bed(rows)
        _emit(rows, dst, target)


# -- GTF (Gene Transfer Format) ------------------------------------------

_GTF_ATTRIBUTE = re.compile(r'([A-Za-z0-9_.:-]+)\s+(?:"([^"]*)"|([^;\s]+))\s*;?')


def _parse_gtf_attributes(value: str) -> dict[str, str]:
    attributes: dict[str, str] = {}
    for match in _GTF_ATTRIBUTE.finditer(value):
        key = match.group(1)
        item = match.group(2) if match.group(2) is not None else match.group(3)
        attributes[key] = item or ""
    return attributes


def _parse_gtf(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        values = line.split("\t")
        if len(values) != 9:
            raise ConversionFailed(f"GTF lines need 9 tab-separated columns: {line!r}")
        row: dict[str, object] = dict(zip(_GFF_FIELDS, values))
        row["attributes"] = _parse_gtf_attributes(values[8])
        rows.append(row)
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("GTF record limit exceeded")
    _require_records(rows)
    return rows


def _write_gtf(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    lines: list[str] = []
    for row in rows:
        values: list[str] = []
        for key in _GFF_FIELDS:
            if key == "attributes":
                attributes = row.get("attributes", {})
                if isinstance(attributes, dict):
                    rendered = " ".join(
                        f'{name} "{_stringify(value).replace(chr(34), chr(92) + chr(34))}";'
                        for name, value in attributes.items()
                    )
                else:
                    rendered = _stringify(attributes)
                values.append(rendered if rendered else ".")
            else:
                rendered = _stringify(row.get(key, "."))
                values.append(rendered if rendered else ".")
        lines.append("\t".join(values))
    return "\n".join(lines) + "\n"


class GtfConverter(Converter):
    name = "gtf-convert"
    sources = frozenset({"gtf", "gff", "json", "csv", "tsv"})
    targets = frozenset({"gtf", "gff", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GTF annotations to/from GFF, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gtf", "gff", "json", "csv", "tsv")
        for target in ("gtf", "gff", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "gff":
            rows = _parse_gff(_read_text(source))
        else:
            rows = _parse_gtf(_read_text(source))
        if dst == "gtf":
            _write_text(target, _write_gtf(rows))
        elif dst == "gff":
            _write_text(target, _write_gff(rows))
        else:
            _emit(rows, dst, target)


class GenbankConverter(Converter):
    name = "genbank-convert"
    sources = frozenset({"genbank", "fasta", "json", "csv", "tsv"})
    targets = frozenset({"genbank", "fasta", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GenBank records to/from FASTA, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("genbank", "fasta", "json", "csv", "tsv")
        for target in ("genbank", "fasta", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "fasta":
            rows = [
                {
                    "locus": {"name": row.get("id", "sequence")},
                    "sequence": row.get("sequence", ""),
                    "features": [],
                }
                for row in _parse_fasta(_read_text(source))
            ]
        else:
            rows = _parse_genbank(_read_text(source))
        if dst == "fasta":
            rows = _genbank_to_rows(rows)
        _emit(rows, dst, target)


# -- PDB (Protein Data Bank) ---------------------------------------------

def _optional_float(text: str) -> float | None:
    value = text.strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_pdb(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not (line.startswith("ATOM  ") or line.startswith("HETATM")):
            continue
        if len(line) < 54:
            raise ConversionFailed(f"truncated PDB atom record: {line!r}")
        record = line[0:6].strip()
        try:
            serial = int(line[6:11].strip() or "0")
            res_seq = int(line[22:26].strip() or "0")
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
        except ValueError as exc:
            raise ConversionFailed(f"invalid PDB numeric field: {line!r}") from exc
        atom = line[12:16].strip()
        residue = line[17:20].strip()
        chain = line[21:22].strip()
        element = line[76:78].strip() if len(line) >= 78 else ""
        if not element:
            letters = "".join(char for char in atom if char.isalpha())
            element = letters[:1] if letters else ""
        rows.append({
            "record": record,
            "serial": serial,
            "atom": atom,
            "residue": residue,
            "chain": chain,
            "res_seq": res_seq,
            "x": x,
            "y": y,
            "z": z,
            "occupancy": _optional_float(line[54:60]) if len(line) >= 60 else None,
            "bfactor": _optional_float(line[60:66]) if len(line) >= 66 else None,
            "element": element,
        })
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("PDB atom limit exceeded")
    if not rows:
        raise ConversionFailed("no PDB atom records found")
    return rows


def _pdb_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        record = _stringify(item.get("record", "ATOM")).strip().upper() or "ATOM"
        if record not in {"ATOM", "HETATM"}:
            raise ConversionFailed(f"invalid PDB record type: {record!r}")
        atom = _stringify(item.get("atom", item.get("name", "C"))).strip()
        if not atom:
            raise ConversionFailed("PDB atom requires an atom name")
        residue = _stringify(item.get("residue", "UNK")).strip() or "UNK"
        chain = _stringify(item.get("chain", "A")).strip() or "A"
        if len(chain) > 1 or len(residue) > 3:
            raise ConversionFailed("PDB chain or residue name is too long")
        try:
            serial = int(item.get("serial", len(rows) + 1))
            res_seq = int(item.get("res_seq", 1))
            x = float(item.get("x", 0.0))
            y = float(item.get("y", 0.0))
            z = float(item.get("z", 0.0))
            occupancy = float(item.get("occupancy", 1.0) if item.get("occupancy") not in (None, "") else 1.0)
            bfactor = float(item.get("bfactor", 0.0) if item.get("bfactor") not in (None, "") else 0.0)
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("PDB numeric fields must be valid numbers") from exc
        element = _stringify(item.get("element", "")).strip()
        if not element:
            letters = "".join(char for char in atom if char.isalpha())
            element = letters[:1] if letters else "C"
        if len(element) > 2:
            raise ConversionFailed("PDB element symbol is too long")
        rows.append({
            "record": record, "serial": serial, "atom": atom, "residue": residue,
            "chain": chain, "res_seq": res_seq, "x": x, "y": y, "z": z,
            "occupancy": occupancy, "bfactor": bfactor, "element": element,
        })
    if not rows:
        raise ConversionFailed("no PDB atoms to write")
    return rows


def _write_pdb(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        record = str(row.get("record", "ATOM"))
        serial = int(row.get("serial", 0))
        atom = str(row.get("atom", "C"))
        residue = str(row.get("residue", "UNK"))
        chain = str(row.get("chain", "A")) or "A"
        res_seq = int(row.get("res_seq", 1))
        x, y, z = float(row.get("x", 0.0)), float(row.get("y", 0.0)), float(row.get("z", 0.0))
        occupancy = float(row.get("occupancy", 1.0) if row.get("occupancy") not in (None, "") else 1.0)
        bfactor = float(row.get("bfactor", 0.0) if row.get("bfactor") not in (None, "") else 0.0)
        element = str(row.get("element", "") or "C")
        lines.append(
            f"{record:<6s}{serial:5d} {atom:^4s} {residue:>3s} {chain:1s}{res_seq:4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{occupancy:6.2f}{bfactor:6.2f}          {element:>2s}"
        )
    lines.append("END")
    return "\n".join(lines) + "\n"


class PdbConverter(Converter):
    name = "pdb-convert"
    sources = frozenset({"pdb", "json", "csv", "tsv"})
    targets = frozenset({"pdb", "json", "csv", "tsv"})
    cost = 3
    note = "Convert PDB protein structure atom records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("pdb", "json", "csv", "tsv")
        for target in ("pdb", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pdb":
            rows = _parse_pdb(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            rows = _pdb_rows(value)
        else:
            rows = _pdb_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "pdb":
            _write_text(target, _write_pdb(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- SAM (Sequence Alignment/Map) ---------------------------------------

def _parse_sam(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip() or line.startswith("@"):
            continue
        parts = line.split("\t")
        if len(parts) < 11:
            raise ConversionFailed(f"SAM alignment line needs at least 11 tab-separated fields: {line!r}")
        qname, flag_s, rname, pos_s, mapq_s, cigar, rnext, pnext_s, tlen_s, seq, qual = parts[:11]
        try:
            flag = int(flag_s)
            pos = int(pos_s)
            mapq = int(mapq_s)
            pnext = int(pnext_s)
            tlen = int(tlen_s)
        except ValueError as exc:
            raise ConversionFailed(f"invalid SAM numeric field: {line!r}") from exc
        rows.append({
            "qname": qname, "flag": flag, "rname": rname, "pos": pos,
            "mapq": mapq, "cigar": cigar, "rnext": rnext, "pnext": pnext,
            "tlen": tlen, "seq": seq, "qual": qual, "tags": parts[11:],
        })
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("SAM record limit exceeded")
    if not rows:
        raise ConversionFailed("no SAM alignment records found")
    return rows


def _sam_rows(value: object) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for item in _as_rows(value):
        qname = _stringify(item.get("qname", "")).strip()
        if not qname:
            raise ConversionFailed("SAM record requires a qname")
        try:
            flag = int(item.get("flag", 0) or 0)
            pos = int(item.get("pos", 1) or 1)
            mapq = int(item.get("mapq", 0) or 0)
            pnext = int(item.get("pnext", 0) or 0)
            tlen = int(item.get("tlen", 0) or 0)
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("SAM numeric fields must be integers") from exc
        raw_tags = item.get("tags", [])
        if isinstance(raw_tags, str):
            text = raw_tags.strip()
            if not text:
                tags: list[str] = []
            elif text.startswith("["):
                try:
                    loaded = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ConversionFailed(f"invalid SAM tags JSON: {exc}") from exc
                tags = [_stringify(tag) for tag in loaded] if isinstance(loaded, list) else [text]
            else:
                tags = [part.strip() for part in text.split(";") if part.strip()]
        elif isinstance(raw_tags, list):
            tags = [_stringify(tag) for tag in raw_tags]
        elif raw_tags in (None, ""):
            tags = []
        else:
            raise ConversionFailed("SAM tags must be a list or string")
        row = {
            "qname": qname,
            "flag": flag,
            "rname": _stringify(item.get("rname", "*")).strip() or "*",
            "pos": pos,
            "mapq": mapq,
            "cigar": _stringify(item.get("cigar", "*")).strip() or "*",
            "rnext": _stringify(item.get("rnext", "*")).strip() or "*",
            "pnext": pnext,
            "tlen": tlen,
            "seq": _stringify(item.get("seq", "*")).strip() or "*",
            "qual": _stringify(item.get("qual", "*")).strip() or "*",
            "tags": tags,
        }
        for key in ("qname", "rname", "cigar", "rnext", "seq", "qual"):
            if any(char in str(row[key]) for char in ("\t", "\n", "\r")):
                raise ConversionFailed(f"SAM field {key} must not contain tabs or newlines")
        for tag in tags:
            if any(char in tag for char in ("\t", "\n", "\r")):
                raise ConversionFailed("SAM tags must not contain tabs or newlines")
        if row["seq"] != "*" and row["qual"] != "*" and len(str(row["seq"])) != len(str(row["qual"])):
            raise ConversionFailed("SAM SEQ and QUAL lengths differ")
        rows.append(row)
    if not rows:
        raise ConversionFailed("no SAM records to write")
    return rows


def _write_sam(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        fields = [
            row["qname"], row["flag"], row["rname"], row["pos"], row["mapq"],
            row["cigar"], row["rnext"], row["pnext"], row["tlen"],
            row["seq"], row["qual"],
        ]
        tags = row.get("tags", [])
        if isinstance(tags, list):
            fields.extend(str(tag) for tag in tags)
        lines.append("\t".join(str(field) for field in fields))
    return "\n".join(lines) + "\n"


class SamConverter(Converter):
    name = "sam-convert"
    sources = frozenset({"sam", "json", "csv", "tsv"})
    targets = frozenset({"sam", "json", "csv", "tsv"})
    cost = 3
    note = "Convert SAM alignment records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("sam", "json", "csv", "tsv")
        for target in ("sam", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sam":
            rows = _parse_sam(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            rows = _sam_rows(value)
        else:
            rows = _sam_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "sam":
            _write_text(target, _write_sam(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- Newick phylogenetic trees ------------------------------------------

class _NewickParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def skip(self) -> None:
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char.isspace():
                self.pos += 1
            elif char == "[":
                end = self.text.find("]", self.pos + 1)
                if end < 0:
                    raise ConversionFailed("unterminated Newick comment")
                self.pos = end + 1
            else:
                break

    def parse_name(self) -> str:
        self.skip()
        if self.pos >= len(self.text):
            return ""
        char = self.text[self.pos]
        if char in {"'", '"'}:
            quote = char
            self.pos += 1
            chunks: list[str] = []
            while self.pos < len(self.text):
                current = self.text[self.pos]
                if current == quote:
                    if self.pos + 1 < len(self.text) and self.text[self.pos + 1] == quote:
                        chunks.append(quote)
                        self.pos += 2
                        continue
                    self.pos += 1
                    return "".join(chunks)
                chunks.append(current)
                self.pos += 1
            raise ConversionFailed("unterminated quoted Newick label")
        start = self.pos
        while self.pos < len(self.text) and self.text[self.pos] not in "(),:;[]" and not self.text[self.pos].isspace():
            self.pos += 1
        return self.text[start:self.pos]

    def parse_node(self, depth: int) -> dict[str, object]:
        if depth > 500:
            raise ConversionFailed("Newick nesting limit exceeded")
        self.skip()
        if self.pos >= len(self.text):
            raise ConversionFailed("unexpected end of Newick input")
        if self.text[self.pos] == "(":
            self.pos += 1
            children = [self.parse_node(depth + 1)]
            self.skip()
            while self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1
                children.append(self.parse_node(depth + 1))
                self.skip()
            if self.pos >= len(self.text) or self.text[self.pos] != ")":
                raise ConversionFailed("unbalanced parentheses in Newick input")
            self.pos += 1
            name = self.parse_name()
            node: dict[str, object] = {"name": name, "length": None, "children": children}
        else:
            name = self.parse_name()
            if not name:
                raise ConversionFailed("empty Newick leaf label")
            node = {"name": name, "length": None, "children": []}
        self.skip()
        if self.pos < len(self.text) and self.text[self.pos] == ":":
            self.pos += 1
            self.skip()
            start = self.pos
            while self.pos < len(self.text) and self.text[self.pos] not in "(),;[]" and not self.text[self.pos].isspace():
                self.pos += 1
            token = self.text[start:self.pos]
            if not token:
                raise ConversionFailed("missing Newick branch length")
            try:
                node["length"] = float(token)
            except ValueError as exc:
                raise ConversionFailed(f"invalid Newick branch length: {token!r}") from exc
        return node


def _parse_newick(text: str) -> dict[str, object]:
    parser = _NewickParser(text)
    parser.skip()
    if parser.pos >= len(parser.text):
        raise ConversionFailed("empty Newick input")
    tree = parser.parse_node(0)
    parser.skip()
    if parser.pos < len(parser.text) and parser.text[parser.pos] == ";":
        parser.pos += 1
    parser.skip()
    if parser.pos != len(parser.text):
        raise ConversionFailed("trailing characters after Newick tree")
    return tree


def _newick_node(value: object, depth: int = 0) -> dict[str, object]:
    if depth > 500:
        raise ConversionFailed("Newick nesting limit exceeded")
    if not isinstance(value, dict):
        raise ConversionFailed("Newick JSON node must be an object")
    name = _stringify(value.get("name", ""))
    raw_length = value.get("length")
    length: float | None
    if raw_length in (None, ""):
        length = None
    else:
        try:
            length = float(raw_length)
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("Newick branch length must be numeric") from exc
    raw_children = value.get("children", [])
    if raw_children is None:
        raw_children = []
    if not isinstance(raw_children, list):
        raise ConversionFailed("Newick children must be a list")
    children = [_newick_node(child, depth + 1) for child in raw_children]
    if not children and not name:
        raise ConversionFailed("Newick leaf requires a name")
    return {"name": name, "length": length, "children": children}


def _format_newick_name(name: str) -> str:
    if not name:
        return ""
    if any(char.isspace() or char in "(),:;[]'" for char in name):
        return "'" + name.replace("'", "''") + "'"
    return name


def _format_newick_node(node: dict[str, object]) -> str:
    children = node.get("children", [])
    if not isinstance(children, list):
        raise ConversionFailed("Newick children must be a list")
    name = _stringify(node.get("name", ""))
    if children:
        body = "(" + ",".join(_format_newick_node(child) for child in children) + ")" + _format_newick_name(name)
    else:
        body = _format_newick_name(name)
    length = node.get("length")
    if length not in (None, ""):
        try:
            number = float(length)
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("Newick branch length must be numeric") from exc
        body += ":" + format(number, ".15g")
    return body


def _write_newick(tree: dict[str, object]) -> str:
    return _format_newick_node(tree) + ";\n"


class NewickConverter(Converter):
    name = "newick-convert"
    sources = frozenset({"newick", "json"})
    targets = frozenset({"newick", "json"})
    cost = 3
    note = "Convert Newick phylogenetic trees to/from JSON"
    pairs = frozenset({("newick", "json"), ("json", "newick")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "newick":
            tree = _parse_newick(_read_text(source))
        else:
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            tree = _newick_node(value)
        if dst == "newick":
            _write_text(target, _write_newick(tree))
        else:
            _write_text(target, json.dumps(tree, ensure_ascii=False, indent=2) + "\n")


def _emit(rows: list[dict[str, object]], dst: str, target: Path) -> None:
    if dst == "json":
        _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    elif dst in {"csv", "tsv"}:
        _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
    elif dst == "fasta":
        _write_text(target, _write_fasta(rows))
    elif dst == "fastq":
        _write_text(target, _write_fastq(rows))
    elif dst == "bed":
        _write_text(target, _write_bed(rows))
    elif dst == "gff":
        _write_text(target, _write_gff(rows))
    elif dst == "genbank":
        _write_text(target, _write_genbank(rows))
    elif dst == "paf":
        _write_text(target, _write_paf(rows))
    elif dst == "embl":
        _write_text(target, _write_embl(rows))
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


# -- Multiple sequence alignments: Clustal and Stockholm ----------------

def _parse_clustal(text: str) -> list[dict[str, object]]:
    lines = text.splitlines()
    header_index = -1
    for index, raw in enumerate(lines):
        if raw.strip():
            header_index = index
            break
    if header_index < 0:
        raise ConversionFailed("empty Clustal alignment")
    header = lines[header_index].strip().upper()
    if not header.startswith(("CLUSTAL", "MUSCLE", "MAFFT")):
        raise ConversionFailed("Clustal alignment must start with a CLUSTAL header")
    sequences: dict[str, list[str]] = {}
    order: list[str] = []
    for raw in lines[header_index + 1:]:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[0]
        chunks = parts[1:]
        if chunks and chunks[-1].isdigit():
            chunks = chunks[:-1]
        chunk = "".join(chunks)
        if not chunk:
            continue
        if not re.fullmatch(r"[A-Za-z*.\-]+", chunk):
            raise ConversionFailed(f"invalid Clustal sequence characters: {chunk!r}")
        if name not in sequences:
            sequences[name] = []
            order.append(name)
        sequences[name].append(chunk.upper())
    if not order:
        raise ConversionFailed("Clustal alignment contains no sequences")
    rows = [
        {"id": name, "description": "", "sequence": "".join(sequences[name])}
        for name in order
    ]
    max_length = max(len(str(row["sequence"])) for row in rows)
    for row in rows:
        row["sequence"] = str(row["sequence"]).ljust(max_length, "-")
    return rows


def _write_clustal(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    sequences: list[tuple[str, str]] = []
    for row in rows:
        name = _stringify(row.get("id", "")).strip()
        sequence = "".join(str(row.get("sequence", "")).split()).upper()
        if not name or not sequence:
            raise ConversionFailed("Clustal row requires an id and a sequence")
        if any(char.isspace() for char in name):
            raise ConversionFailed(f"invalid Clustal sequence id: {name!r}")
        sequences.append((name, sequence))
    max_length = max(len(sequence) for _, sequence in sequences)
    padded = [(name, sequence.ljust(max_length, "-")) for name, sequence in sequences]
    width = max(len(name) for name, _ in sequences) + 4
    lines = ["CLUSTAL W (1.83) multiple sequence alignment", ""]
    for start in range(0, max_length, 60):
        for name, sequence in padded:
            lines.append(f"{name:<{width}s}{sequence[start:start + 60]}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


class ClustalConverter(Converter):
    name = "clustal-convert"
    sources = frozenset({"clustal", "json", "csv", "tsv"})
    targets = frozenset({"clustal", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Clustal multiple sequence alignments to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("clustal", "json", "csv", "tsv")
        for target in ("clustal", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "clustal":
            rows = _parse_clustal(_read_text(source))
        elif src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "clustal":
            _write_text(target, _write_clustal(rows))
        else:
            _emit(rows, dst, target)


def _stockholm_add(container: dict[str, object], key: str, value: str) -> None:
    if key in container:
        existing = container[key]
        if isinstance(existing, list):
            existing.append(value)
        else:
            container[key] = [existing, value]
    else:
        container[key] = value


def _parse_stockholm(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    order: list[str] = []
    sequences: dict[str, list[str]] = {}
    gf: dict[str, object] = {}
    gs: dict[str, dict[str, object]] = {}
    gc: dict[str, object] = {}
    seen_header = False

    def flush() -> None:
        nonlocal order, sequences, gf, gs, gc
        if not order:
            return
        rows = [
            {"id": name, "sequence": "".join(sequences[name]).upper()}
            for name in order
        ]
        max_length = max(len(str(row["sequence"])) for row in rows)
        for row in rows:
            row["sequence"] = str(row["sequence"]).ljust(max_length, "-")
        records.append({"sequences": rows, "gf": gf, "gs": gs, "gc": gc})
        order = []
        sequences = {}
        gf = {}
        gs = {}
        gc = {}

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# STOCKHOLM"):
            seen_header = True
            flush()
            continue
        if line == "//":
            flush()
            continue
        if line.startswith("#=GF "):
            rest = line[5:].strip()
            key, _, value = rest.partition(" ")
            if not key:
                raise ConversionFailed(f"invalid Stockholm GF line: {line!r}")
            _stockholm_add(gf, key, value.strip())
            continue
        if line.startswith("#=GS "):
            rest = line[5:].strip()
            parts = rest.split(None, 2)
            if len(parts) < 3:
                raise ConversionFailed(f"invalid Stockholm GS line: {line!r}")
            sequence_id, key, value = parts
            _stockholm_add(gs.setdefault(sequence_id, {}), key, value.strip())
            continue
        if line.startswith("#=GC "):
            rest = line[5:].strip()
            key, _, value = rest.partition(" ")
            if not key:
                raise ConversionFailed(f"invalid Stockholm GC line: {line!r}")
            _stockholm_add(gc, key, value.strip())
            continue
        if line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            raise ConversionFailed(f"invalid Stockholm sequence line: {line!r}")
        name, chunk = parts[0], "".join(parts[1].split())
        if name not in sequences:
            sequences[name] = []
            order.append(name)
        sequences[name].append(chunk)
    flush()
    if not seen_header and not records:
        raise ConversionFailed("Stockholm alignment must start with # STOCKHOLM")
    if not records:
        raise ConversionFailed("Stockholm alignment contains no sequences")
    return records


def _stockholm_value_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if value is None:
        return []
    return [str(value)]


def _stockholm_records(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("records"), list):
            value = value["records"]
        elif "sequences" in value:
            value = [value]
        else:
            raise ConversionFailed("Stockholm JSON needs a record with sequences")
    if not isinstance(value, list):
        raise ConversionFailed("Stockholm JSON must be a list of records")
    records: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("Stockholm record must be an object")
        raw_sequences = item.get("sequences", [])
        if not isinstance(raw_sequences, list) or not raw_sequences:
            raise ConversionFailed("Stockholm record requires a non-empty sequences list")
        rows: list[dict[str, object]] = []
        for raw_row in raw_sequences:
            if not isinstance(raw_row, dict):
                raise ConversionFailed("Stockholm sequence must be an object")
            name = _stringify(raw_row.get("id", "")).strip()
            sequence = "".join(str(raw_row.get("sequence", "")).split()).upper()
            if not name or not sequence:
                raise ConversionFailed("Stockholm sequence requires id and sequence")
            if any(char.isspace() for char in name):
                raise ConversionFailed(f"invalid Stockholm sequence id: {name!r}")
            rows.append({"id": name, "sequence": sequence})
        max_length = max(len(str(row["sequence"])) for row in rows)
        for row in rows:
            row["sequence"] = str(row["sequence"]).ljust(max_length, "-")

        def feature_map(raw_map: object, label: str) -> dict[str, object]:
            if raw_map is None:
                return {}
            if not isinstance(raw_map, dict):
                raise ConversionFailed(f"Stockholm {label} must be an object")
            result: dict[str, object] = {}
            for key, feature_value in raw_map.items():
                values = _stockholm_value_list(feature_value)
                if values:
                    result[str(key)] = values if isinstance(feature_value, list) else values[0]
            return result

        raw_gs = item.get("gs", {})
        if raw_gs is None:
            raw_gs = {}
        if not isinstance(raw_gs, dict):
            raise ConversionFailed("Stockholm gs must be an object")
        gs: dict[str, dict[str, object]] = {}
        for sequence_id, raw_features in raw_gs.items():
            if not isinstance(raw_features, dict):
                raise ConversionFailed("Stockholm GS features must be an object")
            features: dict[str, object] = {}
            for key, feature_value in raw_features.items():
                values = _stockholm_value_list(feature_value)
                if values:
                    features[str(key)] = values if isinstance(feature_value, list) else values[0]
            gs[str(sequence_id)] = features
        records.append(
            {
                "sequences": rows,
                "gf": feature_map(item.get("gf", {}), "gf"),
                "gs": gs,
                "gc": feature_map(item.get("gc", {}), "gc"),
            }
        )
    if not records:
        raise ConversionFailed("no Stockholm records to write")
    return records


def _write_stockholm(records: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for record in records:
        lines.append("# STOCKHOLM 1.0")
        gf = record.get("gf", {})
        if isinstance(gf, dict):
            for key, value in gf.items():
                for item in _stockholm_value_list(value):
                    lines.append(f"#=GF {key} {item}")
        gs = record.get("gs", {})
        if isinstance(gs, dict):
            for sequence_id, features in gs.items():
                if not isinstance(features, dict):
                    continue
                for key, value in features.items():
                    for item in _stockholm_value_list(value):
                        lines.append(f"#=GS {sequence_id} {key} {item}")
        gc = record.get("gc", {})
        if isinstance(gc, dict):
            for key, value in gc.items():
                for item in _stockholm_value_list(value):
                    lines.append(f"#=GC {key} {item}")
        rows = record.get("sequences", [])
        if not isinstance(rows, list):
            raise ConversionFailed("invalid Stockholm sequences")
        for row in rows:
            if not isinstance(row, dict):
                raise ConversionFailed("invalid Stockholm sequence")
            lines.append(f"{row.get('id', '')} {row.get('sequence', '')}")
        lines.append("//")
        lines.append("")
    if not lines:
        raise ConversionFailed("no Stockholm records to write")
    return "\n".join(lines).rstrip() + "\n"


class StockholmConverter(Converter):
    name = "stockholm-convert"
    sources = frozenset({"stockholm", "json", "csv", "tsv"})
    targets = frozenset({"stockholm", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Stockholm multiple sequence alignments to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("stockholm", "json", "csv", "tsv")
        for target in ("stockholm", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "stockholm":
            records = _parse_stockholm(_read_text(source))
        elif src == "json":
            try:
                records = _stockholm_records(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            grouped: dict[str, dict[str, object]] = {}
            order: list[str] = []
            for row in rows:
                if not any(str(value).strip() for value in row.values()):
                    continue
                record_key = str(row.get("record", "1")).strip() or "1"
                if record_key not in grouped:
                    grouped[record_key] = {"sequences": [], "gf": {}, "gs": {}, "gc": {}}
                    order.append(record_key)
                sequences = grouped[record_key]["sequences"]
                if isinstance(sequences, list):
                    sequences.append({"id": row.get("id", ""), "sequence": row.get("sequence", "")})
            records = _stockholm_records([grouped[key] for key in order])
        if dst == "stockholm":
            _write_text(target, _write_stockholm(records))
        elif dst == "json":
            _write_text(target, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        else:
            rows = []
            for index, record in enumerate(records, start=1):
                sequences = record.get("sequences", [])
                if isinstance(sequences, list):
                    for row in sequences:
                        if isinstance(row, dict):
                            rows.append(
                                {
                                    "record": index,
                                    "id": row.get("id", ""),
                                    "sequence": row.get("sequence", ""),
                                }
                            )
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- PHYLIP alignments ---------------------------------------------------

_PHYLIP_SEQUENCE = re.compile(r"^[A-Za-z*?.\-]+$")


def _phylip_sequence(text: str) -> str:
    sequence = "".join(text.split()).upper()
    if not sequence or not _PHYLIP_SEQUENCE.fullmatch(sequence):
        raise ConversionFailed(f"invalid PHYLIP sequence characters: {text[:40]!r}")
    return sequence


def _parse_phylip(text: str) -> list[dict[str, object]]:
    lines = [line.rstrip("\r") for line in text.splitlines()]
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        raise ConversionFailed("empty PHYLIP alignment")
    header = lines[index].split()
    if len(header) != 2 or not all(part.isdigit() for part in header):
        raise ConversionFailed("PHYLIP first line must contain taxon and site counts")
    ntaxa, nchar = int(header[0]), int(header[1])
    if ntaxa <= 0 or nchar <= 0:
        raise ConversionFailed("PHYLIP taxon and site counts must be positive")
    if ntaxa > _MAX_RECORDS:
        raise ConversionFailed("PHYLIP taxon limit exceeded")
    index += 1
    names: list[str] = []
    sequences: list[str] = []
    first_block: list[str] = []
    while index < len(lines) and len(first_block) < ntaxa:
        line = lines[index]
        index += 1
        if not line.strip():
            continue
        first_block.append(line)
    if len(first_block) < ntaxa:
        raise ConversionFailed("PHYLIP alignment is missing taxa")
    for line in first_block:
        stripped = line.strip()
        parts = stripped.split(None, 1)
        if len(parts) == 2:
            name, rest = parts[0], parts[1]
        else:
            if len(line) <= 10:
                raise ConversionFailed(f"invalid PHYLIP taxon line: {line!r}")
            name, rest = line[:10].strip(), line[10:]
            if not name:
                raise ConversionFailed(f"invalid PHYLIP taxon line: {line!r}")
        if name in names:
            raise ConversionFailed(f"duplicate PHYLIP taxon name: {name!r}")
        names.append(name)
        sequences.append(_phylip_sequence(rest))
    remaining = [line for line in lines[index:] if line.strip()]
    position = 0
    while position < len(remaining):
        block = remaining[position:position + ntaxa]
        if len(block) < ntaxa:
            raise ConversionFailed("truncated PHYLIP interleaved block")
        for taxon_index, line in enumerate(block):
            stripped = line.strip()
            parts = stripped.split(None, 1)
            if len(parts) == 2 and parts[0] == names[taxon_index]:
                chunk = parts[1]
            else:
                chunk = stripped
            sequences[taxon_index] += _phylip_sequence(chunk)
        position += ntaxa
    for name, sequence in zip(names, sequences):
        if len(sequence) != nchar:
            raise ConversionFailed(
                f"PHYLIP sequence {name!r} has {len(sequence)} sites, expected {nchar}"
            )
    return [
        {"id": name, "sequence": sequence}
        for name, sequence in zip(names, sequences)
    ]


def _phylip_records(value: object) -> list[dict[str, object]]:
    rows = _as_rows(value)
    records: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in rows:
        name = _stringify(row.get("id", row.get("name", ""))).strip()
        if not name or any(ch.isspace() for ch in name):
            raise ConversionFailed(f"invalid PHYLIP taxon name: {name!r}")
        if name in seen:
            raise ConversionFailed(f"duplicate PHYLIP taxon name: {name!r}")
        seen.add(name)
        records.append(
            {"id": name, "sequence": _phylip_sequence(_stringify(row.get("sequence", "")))}
        )
    if not records:
        raise ConversionFailed("no PHYLIP records found")
    lengths = {len(str(record["sequence"])) for record in records}
    if len(lengths) != 1:
        raise ConversionFailed("PHYLIP sequences must have equal length")
    return records


def _write_phylip(records: list[dict[str, object]]) -> str:
    if not records:
        raise ConversionFailed("no PHYLIP records to write")
    length = len(str(records[0]["sequence"]))
    lines = [f"{len(records)} {length}"]
    lines.extend(f"{record['id']} {record['sequence']}" for record in records)
    return "\n".join(lines) + "\n"


class PhylipConverter(Converter):
    name = "phylip-convert"
    sources = frozenset({"phylip", "json", "csv", "tsv"})
    targets = frozenset({"phylip", "json", "csv", "tsv"})
    cost = 3
    note = "Convert PHYLIP alignments to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("phylip", "json", "csv", "tsv")
        for target in ("phylip", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "phylip":
            records = _parse_phylip(_read_text(source))
        elif src == "json":
            try:
                records = _phylip_records(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            records = _phylip_records(rows)
        if dst == "phylip":
            _write_text(target, _write_phylip(records))
        elif dst == "json":
            _write_text(target, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(records, "\t" if dst == "tsv" else ","))


# -- Wiggle genome tracks ------------------------------------------------

def _wig_attrs(text: str) -> dict[str, str]:
    import shlex

    attrs: dict[str, str] = {}
    try:
        tokens = shlex.split(text)
    except ValueError as exc:
        raise ConversionFailed(f"invalid WIG header: {text!r}") from exc
    for token in tokens:
        if "=" not in token:
            raise ConversionFailed(f"invalid WIG header token: {token!r}")
        key, _, value = token.partition("=")
        attrs[key.strip()] = value.strip()
    return attrs


def _wig_number(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return format(float(value), ".15g")


def _wig_quote(value: object) -> str:
    text = _stringify(value)
    if not text or any(ch.isspace() for ch in text) or any(ch in text for ch in '"\\='):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def _parse_wig(text: str) -> dict[str, object]:
    track: dict[str, str] = {}
    blocks: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    saw_track = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line == "track" or line.startswith("track "):
            if saw_track:
                raise ConversionFailed("multiple WIG track lines are not supported")
            saw_track = True
            track = _wig_attrs(line[5:].strip())
            continue
        if line == "variableStep" or line.startswith("variableStep "):
            attrs = _wig_attrs(line[12:].strip())
            chrom = attrs.get("chrom", "").strip()
            if not chrom:
                raise ConversionFailed("WIG variableStep declaration needs chrom")
            block: dict[str, object] = {"mode": "variableStep", "chrom": chrom, "points": []}
            if "span" in attrs:
                try:
                    span = int(attrs["span"])
                except ValueError as exc:
                    raise ConversionFailed("WIG span must be an integer") from exc
                if span <= 0:
                    raise ConversionFailed("WIG span must be positive")
                block["span"] = span
            blocks.append(block)
            current = block
            continue
        if line == "fixedStep" or line.startswith("fixedStep "):
            attrs = _wig_attrs(line[9:].strip())
            chrom = attrs.get("chrom", "").strip()
            if not chrom:
                raise ConversionFailed("WIG fixedStep declaration needs chrom")
            try:
                start = int(attrs.get("start", ""))
                step = int(attrs.get("step", ""))
            except ValueError as exc:
                raise ConversionFailed("WIG fixedStep needs integer start and step") from exc
            if start < 0 or step <= 0:
                raise ConversionFailed("WIG fixedStep start/step out of range")
            block = {
                "mode": "fixedStep",
                "chrom": chrom,
                "start": start,
                "step": step,
                "points": [],
            }
            if "span" in attrs:
                try:
                    span = int(attrs["span"])
                except ValueError as exc:
                    raise ConversionFailed("WIG span must be an integer") from exc
                if span <= 0:
                    raise ConversionFailed("WIG span must be positive")
                block["span"] = span
            blocks.append(block)
            current = block
            continue
        if current is None:
            raise ConversionFailed("WIG data line appears before a step declaration")
        parts = line.split()
        points = current["points"]
        if not isinstance(points, list):
            raise ConversionFailed("invalid WIG block state")
        if current["mode"] == "variableStep":
            if len(parts) != 2:
                raise ConversionFailed(f"invalid WIG variableStep data line: {line[:80]!r}")
            try:
                position = int(parts[0])
                value = float(parts[1])
            except ValueError as exc:
                raise ConversionFailed(f"invalid WIG data value: {line[:80]!r}") from exc
        else:
            if len(parts) != 1:
                raise ConversionFailed(f"invalid WIG fixedStep data line: {line[:80]!r}")
            try:
                value = float(parts[0])
            except ValueError as exc:
                raise ConversionFailed(f"invalid WIG data value: {line[:80]!r}") from exc
            position = int(current["start"]) + len(points) * int(current["step"])
        points.append({"position": position, "value": value})
        if len(points) > _MAX_RECORDS:
            raise ConversionFailed("WIG point limit exceeded")
    if not blocks:
        raise ConversionFailed("no WIG data blocks found")
    for block in blocks:
        if not block["points"]:
            raise ConversionFailed("WIG block has no data points")
    return {"track": track, "blocks": blocks}


def _wig_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and "blocks" in value:
        raw_track = value.get("track", {}) or {}
        raw_blocks = value.get("blocks")
        if not isinstance(raw_track, dict):
            raise ConversionFailed("WIG track must be an object")
        track: dict[str, str] = {}
        for key, val in raw_track.items():
            key_text = str(key).strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_text):
                raise ConversionFailed(f"invalid WIG track attribute: {key_text!r}")
            text = _stringify(val)
            if "\n" in text or "\r" in text:
                raise ConversionFailed("WIG track values must be single-line")
            track[key_text] = text
        if not isinstance(raw_blocks, list) or not raw_blocks:
            raise ConversionFailed("WIG JSON needs a non-empty blocks list")
        blocks: list[dict[str, object]] = []
        for raw_block in raw_blocks:
            if not isinstance(raw_block, dict):
                raise ConversionFailed("WIG block must be an object")
            mode = _stringify(raw_block.get("mode", "variableStep")).strip()
            if mode not in {"variableStep", "fixedStep"}:
                raise ConversionFailed(f"invalid WIG block mode: {mode!r}")
            chrom = _stringify(raw_block.get("chrom", "")).strip()
            if not chrom or any(ch.isspace() for ch in chrom):
                raise ConversionFailed(f"invalid WIG chromosome: {chrom!r}")
            block: dict[str, object] = {"mode": mode, "chrom": chrom, "points": []}
            if raw_block.get("span") is not None:
                try:
                    span = int(raw_block["span"])
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("WIG span must be an integer") from exc
                if span <= 0:
                    raise ConversionFailed("WIG span must be positive")
                block["span"] = span
            if mode == "fixedStep":
                try:
                    start = int(raw_block.get("start", 0))
                    step = int(raw_block.get("step", 1))
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("WIG fixedStep needs integer start and step") from exc
                if start < 0 or step <= 0:
                    raise ConversionFailed("WIG fixedStep start/step out of range")
                block["start"] = start
                block["step"] = step
            raw_points = raw_block.get("points")
            if not isinstance(raw_points, list) or not raw_points:
                raise ConversionFailed("WIG block needs at least one point")
            points: list[dict[str, object]] = []
            for point_index, raw_point in enumerate(raw_points):
                if not isinstance(raw_point, dict):
                    raise ConversionFailed("WIG point must be an object")
                raw_value = raw_point.get("value")
                if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
                    raise ConversionFailed("WIG point value must be numeric")
                if mode == "variableStep":
                    try:
                        position = int(raw_point.get("position"))
                    except (TypeError, ValueError) as exc:
                        raise ConversionFailed(
                            "WIG variableStep point needs an integer position"
                        ) from exc
                else:
                    position = start + point_index * step
                points.append({"position": position, "value": float(raw_value)})
            block["points"] = points
            blocks.append(block)
        return {"track": track, "blocks": blocks}
    if isinstance(value, list):
        by_chrom: dict[str, dict[str, object]] = {}
        order: list[str] = []
        for row in value:
            if not isinstance(row, dict):
                raise ConversionFailed("WIG rows must be objects")
            chrom = _stringify(row.get("chrom", "")).strip()
            if not chrom or any(ch.isspace() for ch in chrom):
                raise ConversionFailed(f"invalid WIG chromosome: {chrom!r}")
            raw_position = _stringify(row.get("position", "")).strip()
            try:
                position = int(raw_position)
            except ValueError as exc:
                raise ConversionFailed("WIG row position must be an integer") from exc
            raw_value = row.get("value", "")
            try:
                value = float(raw_value)
            except (TypeError, ValueError) as exc:
                raise ConversionFailed("WIG row value must be numeric") from exc
            block = by_chrom.get(chrom)
            if block is None:
                block = {"mode": "variableStep", "chrom": chrom, "points": []}
                span_text = _stringify(row.get("span", "")).strip()
                if span_text and span_text != "1":
                    try:
                        span = int(span_text)
                    except ValueError as exc:
                        raise ConversionFailed("WIG span must be an integer") from exc
                    if span <= 0:
                        raise ConversionFailed("WIG span must be positive")
                    block["span"] = span
                by_chrom[chrom] = block
                order.append(chrom)
            points = block["points"]
            if isinstance(points, list):
                points.append({"position": position, "value": value})
        blocks = [by_chrom[chrom] for chrom in order]
        if not blocks:
            raise ConversionFailed("no WIG rows found")
        return {"track": {}, "blocks": blocks}
    raise ConversionFailed("WIG JSON must be an object with blocks or a list of rows")


def _write_wig(doc: dict[str, object]) -> str:
    track = doc.get("track", {})
    blocks = doc.get("blocks", [])
    if not isinstance(track, dict) or not isinstance(blocks, list) or not blocks:
        raise ConversionFailed("WIG document needs blocks")
    lines: list[str] = []
    if track:
        attrs = " ".join(
            f"{key}={_wig_quote(value)}" for key, value in track.items()
        )
        lines.append("track " + attrs)
    for block in blocks:
        if not isinstance(block, dict):
            raise ConversionFailed("WIG block must be an object")
        mode = block.get("mode", "variableStep")
        points = block.get("points", [])
        if not isinstance(points, list) or not points:
            raise ConversionFailed("WIG block needs points")
        if mode == "variableStep":
            parts = [f"chrom={_wig_quote(block['chrom'])}"]
            if "span" in block:
                parts.append(f"span={int(block['span'])}")
            lines.append("variableStep " + " ".join(parts))
            for point in points:
                lines.append(
                    f"{int(point['position'])} {_wig_number(point['value'])}"
                )
        elif mode == "fixedStep":
            parts = [
                f"chrom={_wig_quote(block['chrom'])}",
                f"start={int(block['start'])}",
                f"step={int(block['step'])}",
            ]
            if "span" in block:
                parts.append(f"span={int(block['span'])}")
            lines.append("fixedStep " + " ".join(parts))
            for point in points:
                lines.append(_wig_number(point["value"]))
        else:
            raise ConversionFailed(f"invalid WIG block mode: {mode!r}")
    return "\n".join(lines) + "\n"


def _wig_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    blocks = doc.get("blocks", [])
    if not isinstance(blocks, list):
        raise ConversionFailed("WIG document needs blocks")
    for block in blocks:
        if not isinstance(block, dict):
            raise ConversionFailed("WIG block must be an object")
        span = block.get("span", 1)
        points = block.get("points", [])
        if not isinstance(points, list):
            raise ConversionFailed("WIG block needs points")
        for point in points:
            if not isinstance(point, dict):
                continue
            rows.append(
                {
                    "chrom": block.get("chrom", ""),
                    "position": point.get("position", 0),
                    "value": point.get("value", 0),
                    "span": span,
                }
            )
    return rows


class WigConverter(Converter):
    name = "wig-convert"
    sources = frozenset({"wig", "json", "csv", "tsv"})
    targets = frozenset({"wig", "json", "csv", "tsv"})
    cost = 3
    note = "Convert UCSC Wiggle genome tracks to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("wig", "json", "csv", "tsv")
        for target in ("wig", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "wig":
            doc = _parse_wig(_read_text(source))
        elif src == "json":
            try:
                doc = _wig_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            doc = _wig_document(rows)
        if dst == "wig":
            _write_text(target, _write_wig(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_wig_rows(doc), "\t" if dst == "tsv" else ","))


# -- NEXUS alignments ----------------------------------------------------

_NEXUS_TAXON = re.compile(r"[^\s;=]+")


def _parse_nexus(text: str) -> dict[str, object]:
    cleaned = re.sub(r"\[[^\]]*\]", " ", text)
    if not cleaned.lstrip().upper().startswith("#NEXUS"):
        raise ConversionFailed("NEXUS file must start with #NEXUS")
    matrix_match = re.search(r"(?is)\bmatrix\b(.*?);", cleaned)
    if not matrix_match:
        raise ConversionFailed("NEXUS file has no MATRIX section")
    matrix_text = matrix_match.group(1)
    ntax = nchar = None
    dim_match = re.search(
        r"(?is)\bdimensions\b[^;]*?ntax\s*=\s*(\d+)[^;]*?nchar\s*=\s*(\d+)", cleaned
    )
    if dim_match:
        ntax, nchar = int(dim_match.group(1)), int(dim_match.group(2))
    else:
        dim_match = re.search(
            r"(?is)\bdimensions\b[^;]*?nchar\s*=\s*(\d+)[^;]*?ntax\s*=\s*(\d+)", cleaned
        )
        if dim_match:
            nchar, ntax = int(dim_match.group(1)), int(dim_match.group(2))
    fmt_match = re.search(r"(?is)\bformat\b[^;]*", cleaned)
    fmt_text = fmt_match.group(0) if fmt_match else ""

    def format_value(key: str, default: str) -> str:
        match = re.search(rf"(?i)\b{key}\s*=\s*([^\s;]+)", fmt_text)
        if not match:
            return default
        return match.group(1).strip("'\"")

    datatype = format_value("datatype", "DNA").upper()
    missing = format_value("missing", "?")
    gap = format_value("gap", "-")
    interleave = format_value("interleave", "NO").upper() in {"YES", "TRUE", "1"}
    taxa: list[dict[str, object]] = []
    by_name: dict[str, dict[str, object]] = {}
    last_name: str | None = None
    for raw_line in matrix_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and _NEXUS_TAXON.fullmatch(parts[0]):
            name, sequence = parts[0], re.sub(r"\s+", "", parts[1])
            if name in by_name:
                by_name[name]["sequence"] = str(by_name[name]["sequence"]) + sequence
            else:
                entry: dict[str, object] = {"name": name, "sequence": sequence}
                by_name[name] = entry
                taxa.append(entry)
            last_name = name
        elif len(parts) == 1 and last_name is not None:
            by_name[last_name]["sequence"] = (
                str(by_name[last_name]["sequence"]) + re.sub(r"\s+", "", parts[0])
            )
        else:
            raise ConversionFailed(f"invalid NEXUS matrix line: {line!r}")
        if len(taxa) > _MAX_RECORDS:
            raise ConversionFailed("NEXUS taxon limit exceeded")
    if not taxa:
        raise ConversionFailed("NEXUS MATRIX contains no taxa")
    if ntax is not None and len(taxa) != ntax:
        raise ConversionFailed(f"NEXUS declares NTAX={ntax} but lists {len(taxa)} taxa")
    lengths = {len(str(entry["sequence"])) for entry in taxa}
    if len(lengths) != 1:
        raise ConversionFailed("NEXUS sequences have different lengths")
    if nchar is not None and next(iter(lengths)) != nchar:
        raise ConversionFailed(f"NEXUS declares NCHAR={nchar} but sequences have length {next(iter(lengths))}")
    return {
        "datatype": datatype,
        "missing": missing,
        "gap": gap,
        "interleave": interleave,
        "taxa": taxa,
    }


def _nexus_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("taxa"), list):
        raw_taxa = value["taxa"]
        meta = value
    elif isinstance(value, list):
        raw_taxa = value
        meta = {}
    else:
        raise ConversionFailed("NEXUS JSON must be an object with taxa or a list")
    if not raw_taxa:
        raise ConversionFailed("no NEXUS taxa to write")
    taxa: list[dict[str, object]] = []
    for item in raw_taxa:
        if not isinstance(item, dict):
            raise ConversionFailed("NEXUS taxon must be an object")
        name = str(item.get("name", "")).strip()
        if not name or not _NEXUS_TAXON.fullmatch(name):
            raise ConversionFailed(f"invalid NEXUS taxon name: {name!r}")
        sequence = re.sub(r"\s+", "", str(item.get("sequence", "")))
        if not sequence or not re.fullmatch(r"[A-Za-z*?.\-]+", sequence):
            raise ConversionFailed(f"invalid NEXUS sequence for {name!r}")
        taxa.append({"name": name, "sequence": sequence})
    lengths = {len(str(entry["sequence"])) for entry in taxa}
    if len(lengths) != 1:
        raise ConversionFailed("NEXUS sequences must have equal length")
    datatype = str(meta.get("datatype", "DNA")).strip().upper() or "DNA"
    if not re.fullmatch(r"[A-Z0-9_]+", datatype):
        raise ConversionFailed(f"invalid NEXUS datatype: {datatype!r}")
    missing = str(meta.get("missing", "?")) or "?"
    gap = str(meta.get("gap", "-")) or "-"
    if len(missing) != 1 or len(gap) != 1:
        raise ConversionFailed("NEXUS missing/gap characters must be single characters")
    return {
        "datatype": datatype,
        "missing": missing,
        "gap": gap,
        "interleave": bool(meta.get("interleave", False)),
        "taxa": taxa,
    }


def _nexus_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    taxa = [
        {"name": row.get("name", ""), "sequence": row.get("sequence", "")}
        for row in rows
        if str(row.get("name", "")).strip()
    ]
    return _nexus_document({"taxa": taxa})


def _write_nexus(doc: dict[str, object]) -> str:
    taxa = doc["taxa"]
    length = len(str(taxa[0]["sequence"])) if taxa else 0
    lines = [
        "#NEXUS",
        "BEGIN DATA;",
        f"  DIMENSIONS NTAX={len(taxa)} NCHAR={length};",
        f"  FORMAT DATATYPE={doc['datatype']} MISSING={doc['missing']} GAP={doc['gap']} "
        f"INTERLEAVE={'YES' if doc['interleave'] else 'NO'};",
        "  MATRIX",
    ]
    for entry in taxa:
        lines.append(f"    {entry['name']} {entry['sequence']}")
    lines.extend(["  ;", "END;", ""])
    return "\n".join(lines)


class NexusConverter(Converter):
    name = "nexus-convert"
    sources = frozenset({"nexus", "json", "csv", "tsv"})
    targets = frozenset({"nexus", "json", "csv", "tsv"})
    cost = 3
    note = "Convert NEXUS sequence alignments to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("nexus", "json", "csv", "tsv")
        for target in ("nexus", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "nexus":
            doc = _parse_nexus(_read_text(source))
        elif src == "json":
            try:
                doc = _nexus_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _nexus_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "nexus":
            _write_text(target, _write_nexus(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(doc["taxa"], "\t" if dst == "tsv" else ","))


# -- mmCIF / PDBx --------------------------------------------------------

_MMCIF_TAG = re.compile(r"^_[A-Za-z0-9_]+\.[A-Za-z0-9_.\[\]-]+$")


def _mmcif_tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        if line.startswith(";"):
            content: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].startswith(";"):
                content.append(lines[index])
                index += 1
            if index >= len(lines):
                raise ConversionFailed("unterminated semicolon text field in mmCIF")
            index += 1
            tokens.append(("value", "\n".join(content)))
            continue
        position = 0
        length = len(line)
        while position < length:
            char = line[position]
            if char in " \t":
                position += 1
                continue
            if char == "#":
                break
            if char in "'\"":
                quote = char
                position += 1
                buffer: list[str] = []
                while position < length:
                    if line[position] == quote and (
                        position + 1 >= length or line[position + 1] in " \t"
                    ):
                        position += 1
                        break
                    buffer.append(line[position])
                    position += 1
                else:
                    raise ConversionFailed("unterminated quote in mmCIF")
                tokens.append(("value", "".join(buffer)))
                continue
            start = position
            while position < length and line[position] not in " \t":
                position += 1
            word = line[start:position]
            lower = word.lower()
            if word.startswith("_"):
                tokens.append(("tag", word))
            elif lower == "loop_":
                tokens.append(("loop", word))
            elif lower.startswith("data_"):
                tokens.append(("data", word[len("data_"):]))
            elif lower in {"stop_", "global_"}:
                tokens.append(("keyword", word))
            else:
                tokens.append(("value", word))
        index += 1
    return tokens


def _parse_mmcif(text: str) -> dict[str, object]:
    tokens = _mmcif_tokens(text)
    blocks: list[dict[str, object]] = []
    index = 0
    current: dict[str, object] | None = None
    while index < len(tokens):
        kind, value = tokens[index]
        if kind == "data":
            current = {"name": value, "items": {}, "loops": []}
            blocks.append(current)
            index += 1
            continue
        if current is None:
            raise ConversionFailed("mmCIF content appears before a data_ block")
        if kind == "loop":
            index += 1
            columns: list[str] = []
            while index < len(tokens) and tokens[index][0] == "tag":
                columns.append(tokens[index][1])
                index += 1
            if not columns:
                raise ConversionFailed("mmCIF loop_ has no column tags")
            values: list[str] = []
            while index < len(tokens) and tokens[index][0] == "value":
                values.append(tokens[index][1])
                index += 1
            if len(values) % len(columns) != 0:
                raise ConversionFailed(
                    f"mmCIF loop row is incomplete ({len(values)} values for {len(columns)} columns)"
                )
            rows = [
                dict(zip(columns, values[start:start + len(columns)]))
                for start in range(0, len(values), len(columns))
            ]
            current["loops"].append({"columns": columns, "rows": rows})
            if len(rows) > _MAX_RECORDS:
                raise ConversionFailed("mmCIF loop row limit exceeded")
            continue
        if kind == "tag":
            if index + 1 >= len(tokens) or tokens[index + 1][0] != "value":
                raise ConversionFailed(f"mmCIF tag {value!r} is missing a value")
            current["items"][value] = tokens[index + 1][1]
            index += 2
            continue
        if kind == "keyword":
            index += 1
            continue
        raise ConversionFailed(f"unexpected mmCIF token: {value!r}")
    if not blocks:
        raise ConversionFailed("no mmCIF data blocks found")
    return {"data_blocks": blocks}


def _mmcif_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("data_blocks"), list):
        raw_blocks = value["data_blocks"]
    elif isinstance(value, dict) and ("items" in value or "loops" in value):
        raw_blocks = [value]
    elif isinstance(value, list):
        raw_blocks = value
    else:
        raise ConversionFailed("mmCIF JSON must be an object with data_blocks or a list")
    if not raw_blocks:
        raise ConversionFailed("no mmCIF data blocks to write")
    blocks: list[dict[str, object]] = []
    for raw in raw_blocks:
        if not isinstance(raw, dict):
            raise ConversionFailed("mmCIF data block must be an object")
        name = str(raw.get("name", "model")).strip() or "model"
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ConversionFailed(f"invalid mmCIF data block name: {name!r}")
        raw_items = raw.get("items", {})
        if not isinstance(raw_items, dict):
            raise ConversionFailed("mmCIF items must be an object")
        items: dict[str, str] = {}
        for tag, item in raw_items.items():
            tag_text = str(tag).strip()
            if not _MMCIF_TAG.fullmatch(tag_text):
                raise ConversionFailed(f"invalid mmCIF tag: {tag_text!r}")
            items[tag_text] = _stringify(item)
        raw_loops = raw.get("loops", [])
        if not isinstance(raw_loops, list):
            raise ConversionFailed("mmCIF loops must be a list")
        loops: list[dict[str, object]] = []
        for raw_loop in raw_loops:
            if not isinstance(raw_loop, dict):
                raise ConversionFailed("mmCIF loop must be an object")
            raw_columns = raw_loop.get("columns", [])
            if not isinstance(raw_columns, list) or not raw_columns:
                raise ConversionFailed("mmCIF loop requires columns")
            columns = [str(column).strip() for column in raw_columns]
            for column in columns:
                if not _MMCIF_TAG.fullmatch(column):
                    raise ConversionFailed(f"invalid mmCIF loop column: {column!r}")
            raw_rows = raw_loop.get("rows", [])
            if not isinstance(raw_rows, list):
                raise ConversionFailed("mmCIF loop rows must be a list")
            rows: list[dict[str, str]] = []
            for raw_row in raw_rows:
                if not isinstance(raw_row, dict):
                    raise ConversionFailed("mmCIF loop row must be an object")
                rows.append(
                    {column: _stringify(raw_row.get(column, "")) for column in columns}
                )
            loops.append({"columns": columns, "rows": rows})
        if not items and not loops:
            raise ConversionFailed("mmCIF data block is empty")
        blocks.append({"name": name, "items": items, "loops": loops})
    return {"data_blocks": blocks}


def _mmcif_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    for block in doc["data_blocks"]:
        if block["loops"]:
            return [dict(row) for row in block["loops"][0]["rows"]]
    for block in doc["data_blocks"]:
        if block["items"]:
            return [dict(block["items"])]
    raise ConversionFailed("mmCIF document has no rows")


def _mmcif_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    if not rows:
        raise ConversionFailed("no mmCIF rows to write")
    columns: list[str] = []
    for row in rows:
        for key in row:
            if str(key) not in columns:
                columns.append(str(key))
    if not columns:
        raise ConversionFailed("mmCIF rows have no columns")
    if all(column.startswith("_") for column in columns):
        tags = columns
    else:
        tags = [f"_atom_site.{column}" for column in columns]
    loop_rows = [
        {tag: _stringify(row.get(column, "")) for tag, column in zip(tags, columns)}
        for row in rows
    ]
    return {
        "data_blocks": [
            {"name": "model", "items": {}, "loops": [{"columns": tags, "rows": loop_rows}]}
        ]
    }


def _mmcif_atom(value: str) -> str:
    if value == "":
        return "''"
    if any(char in value for char in " \t'\"#") or value.startswith(("_", ";", "[", "]")):
        if "'" not in value:
            return "'" + value + "'"
        if '"' not in value:
            return '"' + value + '"'
        raise ConversionFailed("mmCIF value contains both quote types and whitespace")
    return value


def _write_mmcif(doc: dict[str, object]) -> str:
    lines: list[str] = []
    for block in doc["data_blocks"]:
        lines.append(f"data_{block['name']}")
        lines.append("#")
        for tag, value in block["items"].items():
            if "\n" in value:
                lines.append(tag)
                lines.append(";")
                lines.extend(value.split("\n"))
                lines.append(";")
            else:
                lines.append(f"{tag} {_mmcif_atom(value)}")
        if block["items"]:
            lines.append("#")
        for loop in block["loops"]:
            lines.append("loop_")
            lines.extend(loop["columns"])
            for row in loop["rows"]:
                values = [row[column] for column in loop["columns"]]
                if any("\n" in value for value in values):
                    for value in values:
                        if "\n" in value:
                            lines.append(";")
                            lines.extend(value.split("\n"))
                            lines.append(";")
                        else:
                            lines.append(_mmcif_atom(value))
                else:
                    lines.append(" ".join(_mmcif_atom(value) for value in values))
            lines.append("#")
    if not lines:
        raise ConversionFailed("no mmCIF data blocks to write")
    return "\n".join(lines) + "\n"


class MmcifConverter(Converter):
    name = "mmcif-convert"
    sources = frozenset({"mmcif", "json", "csv", "tsv"})
    targets = frozenset({"mmcif", "json", "csv", "tsv"})
    cost = 3
    note = "Convert mmCIF/PDBx macromolecular data to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("mmcif", "json", "csv", "tsv")
        for target in ("mmcif", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "mmcif":
            doc = _parse_mmcif(_read_text(source))
        elif src == "json":
            try:
                doc = _mmcif_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _mmcif_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "mmcif":
            _write_text(target, _write_mmcif(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_mmcif_rows(doc), "\t" if dst == "tsv" else ","))


# -- PAF (Pairwise mApping Format) ---------------------------------------

_PAF_FIELDS = (
    "query", "query_length", "query_start", "query_end", "strand",
    "target", "target_length", "target_start", "target_end",
    "matches", "block_length", "mapq",
)
_PAF_INT_FIELDS = frozenset(_PAF_FIELDS) - {"query", "strand", "target"}


def _paf_row(values: list[str], line: str) -> dict[str, object]:
    row: dict[str, object] = {}
    for index, key in enumerate(_PAF_FIELDS):
        raw = values[index].strip()
        if key in _PAF_INT_FIELDS:
            try:
                row[key] = int(raw)
            except ValueError as exc:
                raise ConversionFailed(f"PAF {key} must be an integer: {raw!r}") from exc
        else:
            row[key] = raw
    if not row["query"] or not row["target"]:
        raise ConversionFailed(f"PAF record is missing a query or target name: {line[:60]!r}")
    if row["strand"] not in {"+", "-"}:
        raise ConversionFailed(f"PAF strand must be '+' or '-': {row['strand']!r}")
    if len(values) > 12:
        row["tags"] = [value for value in values[12:] if value]
    return row


def _parse_paf(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        values = line.split("\t")
        if len(values) < 12:
            raise ConversionFailed(f"PAF lines need at least 12 tab-separated columns: {line[:60]!r}")
        rows.append(_paf_row(values, line))
        if len(rows) > _MAX_RECORDS:
            raise ConversionFailed("PAF record limit exceeded")
    _require_records(rows)
    return rows


def _write_paf(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    lines: list[str] = []
    for row in rows:
        values: list[str] = []
        for key in _PAF_FIELDS:
            raw = row.get(key, "")
            if key in _PAF_INT_FIELDS:
                try:
                    value = str(int(raw))  # type: ignore[arg-type]
                except (TypeError, ValueError) as exc:
                    raise ConversionFailed(f"PAF {key} must be an integer: {raw!r}") from exc
            else:
                value = _stringify(raw).strip()
            if not value:
                raise ConversionFailed(f"PAF record is missing {key}")
            values.append(value)
        if values[4] not in {"+", "-"}:
            raise ConversionFailed(f"PAF strand must be '+' or '-': {values[4]!r}")
        tags = row.get("tags", [])
        if isinstance(tags, str):
            tags = [part.strip() for part in tags.split(";") if part.strip()]
        elif isinstance(tags, list):
            tags = [_stringify(tag).strip() for tag in tags if _stringify(tag).strip()]
        else:
            tags = []
        lines.append("\t".join(values + [str(tag) for tag in tags]))
    return "\n".join(lines) + "\n"


class PafConverter(Converter):
    name = "paf-convert"
    sources = frozenset({"paf", "json", "csv", "tsv"})
    targets = frozenset({"paf", "json", "csv", "tsv"})
    cost = 3
    note = "Convert PAF pairwise alignment records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("paf", "json", "csv", "tsv")
        for target in ("paf", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "paf":
            rows = _parse_paf(_read_text(source))
        elif src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        _emit(rows, dst, target)


# -- GFA (Graphical Fragment Assembly) -----------------------------------

def _gfa_tags(value: object) -> list[str]:
    if isinstance(value, list):
        return [_stringify(tag) for tag in value if _stringify(tag)]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _parse_gfa(text: str) -> dict[str, object]:
    document: dict[str, object] = {
        "headers": [], "segments": [], "links": [], "paths": [], "comments": [],
    }
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        if line.startswith("#"):
            document["comments"].append(line[1:].strip())  # type: ignore[union-attr]
            continue
        values = line.split("\t")
        kind = values[0]
        if kind == "H":
            document["headers"].extend(values[1:])  # type: ignore[union-attr]
        elif kind == "S":
            if len(values) < 3 or not values[1]:
                raise ConversionFailed(f"GFA segment line needs a name and sequence: {line[:60]!r}")
            segment: dict[str, object] = {"name": values[1], "sequence": values[2]}
            if len(values) > 3:
                segment["tags"] = values[3:]
            document["segments"].append(segment)  # type: ignore[union-attr]
        elif kind == "L":
            if len(values) < 6:
                raise ConversionFailed(f"GFA link line needs six columns: {line[:60]!r}")
            link: dict[str, object] = {
                "from": values[1], "from_orient": values[2],
                "to": values[3], "to_orient": values[4], "overlap": values[5],
            }
            if len(values) > 6:
                link["tags"] = values[6:]
            document["links"].append(link)  # type: ignore[union-attr]
        elif kind == "P":
            if len(values) < 4:
                raise ConversionFailed(f"GFA path line needs four columns: {line[:60]!r}")
            path_entry: dict[str, object] = {
                "name": values[1], "segments": values[2], "overlaps": values[3],
            }
            if len(values) > 4:
                path_entry["tags"] = values[4:]
            document["paths"].append(path_entry)  # type: ignore[union-attr]
        elif kind == "C":
            document.setdefault("containments", []).append(values[1:])
        else:
            raise ConversionFailed(f"unsupported GFA line type: {kind!r}")
        total = sum(
            len(document[key])  # type: ignore[arg-type]
            for key in ("segments", "links", "paths")
        )
        if total > _MAX_RECORDS:
            raise ConversionFailed("GFA record limit exceeded")
    if not any(document[key] for key in ("headers", "segments", "links", "paths")):
        raise ConversionFailed("no GFA records found")
    return document


def _gfa_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"segments": value}
    if not isinstance(value, dict):
        raise ConversionFailed("GFA JSON must be an object or a list of segments")
    document: dict[str, object] = {
        "headers": list(value.get("headers", []) or []),
        "segments": list(value.get("segments", []) or []),
        "links": list(value.get("links", []) or []),
        "paths": list(value.get("paths", []) or []),
        "comments": list(value.get("comments", []) or []),
    }
    if not any(document[key] for key in ("headers", "segments", "links", "paths")):
        raise ConversionFailed("GFA JSON needs segments, links, paths or headers")
    return document


def _write_gfa(document: dict[str, object]) -> str:
    lines: list[str] = []
    for comment in document.get("comments", []):  # type: ignore[union-attr]
        lines.append(f"# {comment}")
    headers = document.get("headers", [])
    if headers:
        if isinstance(headers, str):
            headers = [headers]
        flat: list[str] = []
        for header in headers:  # type: ignore[union-attr]
            if isinstance(header, list):
                flat.extend(_stringify(item) for item in header)
            else:
                flat.append(_stringify(header))
        if flat:
            lines.append("H\t" + "\t".join(flat))
    for segment in document.get("segments", []):  # type: ignore[union-attr]
        if not isinstance(segment, dict):
            raise ConversionFailed("GFA segment must be an object")
        name = _stringify(segment.get("name", "")).strip()
        sequence = _stringify(segment.get("sequence", "")).strip() or "*"
        if not name:
            raise ConversionFailed("GFA segment requires a name")
        lines.append("\t".join(["S", name, sequence] + _gfa_tags(segment.get("tags", []))))
    for link in document.get("links", []):  # type: ignore[union-attr]
        if not isinstance(link, dict):
            raise ConversionFailed("GFA link must be an object")
        fields = [
            _stringify(link.get(key, "")).strip()
            for key in ("from", "from_orient", "to", "to_orient", "overlap")
        ]
        if not all(fields):
            raise ConversionFailed("GFA link requires from, from_orient, to, to_orient and overlap")
        lines.append("\t".join(["L"] + fields + _gfa_tags(link.get("tags", []))))
    for path_entry in document.get("paths", []):  # type: ignore[union-attr]
        if not isinstance(path_entry, dict):
            raise ConversionFailed("GFA path must be an object")
        fields = [
            _stringify(path_entry.get(key, "")).strip()
            for key in ("name", "segments", "overlaps")
        ]
        if not all(fields):
            raise ConversionFailed("GFA path requires name, segments and overlaps")
        lines.append("\t".join(["P"] + fields + _gfa_tags(path_entry.get("tags", []))))
    if not lines:
        raise ConversionFailed("no GFA records to write")
    return "\n".join(lines) + "\n"


class GfaConverter(Converter):
    name = "gfa-convert"
    sources = frozenset({"gfa", "json"})
    targets = frozenset({"gfa", "json", "fasta", "csv", "tsv"})
    cost = 3
    note = "Convert GFA assembly graphs to/from JSON and FASTA segments"
    pairs = frozenset(
        {
            ("gfa", "json"), ("json", "gfa"), ("gfa", "fasta"),
            ("gfa", "csv"), ("gfa", "tsv"),
        }
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gfa":
            document = _parse_gfa(_read_text(source))
        else:
            try:
                document = _gfa_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        if dst == "gfa":
            _write_text(target, _write_gfa(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "fasta":
            rows = [
                {
                    "id": segment.get("name", ""),
                    "description": "",
                    "sequence": segment.get("sequence", ""),
                }
                for segment in document["segments"]  # type: ignore[union-attr]
                if isinstance(segment, dict)
                and segment.get("sequence") not in (None, "", "*")
            ]
            if not rows:
                raise ConversionFailed("GFA graph has no sequences to export")
            _write_text(target, _write_fasta(rows))
        else:
            rows = [
                {
                    "name": segment.get("name", ""),
                    "sequence": segment.get("sequence", ""),
                    "length": 0 if segment.get("sequence") == "*" else len(_stringify(segment.get("sequence", ""))),
                }
                for segment in document["segments"]  # type: ignore[union-attr]
                if isinstance(segment, dict)
            ]
            _require_records(rows)
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- EMBL flat-file nucleotide records -----------------------------------

def _parse_embl(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    sequence: list[str] = []
    in_sequence = False
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if line.startswith("ID   "):
            if current is not None:
                raise ConversionFailed("EMBL record is missing its // terminator")
            body = line[5:].strip()
            accession = body.split(";", 1)[0].strip()
            current = {"id": accession, "description": "", "organism": "", "sequence": ""}
            sequence = []
            in_sequence = False
        elif current is None:
            continue
        elif line.startswith("DE   "):
            value = line[5:].strip()
            current["description"] = (str(current["description"]) + " " + value).strip()
        elif line.startswith("OS   "):
            value = line[5:].strip()
            current["organism"] = (str(current["organism"]) + " " + value).strip()
        elif line.startswith("SQ   "):
            in_sequence = True
        elif line.startswith("//"):
            current["sequence"] = "".join(sequence).upper()
            records.append(current)
            current = None
            sequence = []
            in_sequence = False
        elif in_sequence:
            sequence.extend(token for token in line.split() if not token.isdigit())
    if current is not None:
        raise ConversionFailed("EMBL record is missing its // terminator")
    if not records:
        raise ConversionFailed("no EMBL records found")
    if not any(record["sequence"] for record in records):
        raise ConversionFailed("EMBL records contain no sequence data")
    return records


def _write_embl(rows: list[dict[str, object]]) -> str:
    _require_records(rows)
    blocks: list[str] = []
    for index, row in enumerate(rows):
        identifier = _stringify(row.get("id", "")).strip() or f"SEQ{index + 1}"
        description = _stringify(row.get("description", "")).strip()
        organism = _stringify(row.get("organism", "")).strip()
        sequence = "".join(str(row.get("sequence", "")).split()).upper()
        if not sequence:
            raise ConversionFailed("EMBL record has an empty sequence")
        lines = [
            f"ID   {identifier}; SV 1; linear; genomic DNA; STD; UNC; {len(sequence)} BP.",
            f"AC   {identifier};",
        ]
        if description:
            lines.append(f"DE   {description}")
        if organism:
            lines.append(f"OS   {organism}")
        lines.append(f"SQ   Sequence {len(sequence)} BP;")
        for start in range(0, len(sequence), 60):
            chunk = sequence[start:start + 60]
            groups = " ".join(chunk[i:i + 10].lower() for i in range(0, len(chunk), 10))
            lines.append(f"     {groups:<66} {min(start + 60, len(sequence))}")
        lines.append("//")
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + "\n"


class EmblConverter(Converter):
    name = "embl-convert"
    sources = frozenset({"embl", "fasta", "json", "csv", "tsv"})
    targets = frozenset({"embl", "fasta", "json", "csv", "tsv"})
    cost = 3
    note = "Convert EMBL flat-file records to/from FASTA, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("embl", "fasta", "json", "csv", "tsv")
        for target in ("embl", "fasta", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        elif src in {"csv", "tsv"}:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        elif src == "fasta":
            rows = [
                {
                    "id": row.get("id", ""),
                    "description": row.get("description", ""),
                    "organism": "",
                    "sequence": row.get("sequence", ""),
                }
                for row in _parse_fasta(_read_text(source))
            ]
        else:
            rows = _parse_embl(_read_text(source))
        _emit(rows, dst, target)


# -- bedGraph and MAF ------------------------------------------------------

def _parse_bedgraph(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("track", "browser", "#")):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            start, end = int(parts[1]), int(parts[2])
            value = float(parts[3])
        except ValueError as exc:
            raise ConversionFailed(f"invalid bedGraph record: {line}") from exc
        rows.append({"chrom": parts[0], "start": start, "end": end, "value": value})
    return rows


def _write_bedgraph(rows: list[dict[str, object]]) -> str:
    lines = ["track type=bedGraph"]
    for row in rows:
        lines.append(f"{row.get('chrom', '')} {row.get('start', 0)} {row.get('end', 0)} {row.get('value', 0)}")
    return "\n".join(lines) + "\n"


class BedgraphConverter(Converter):
    name = "bedgraph-convert"
    sources = frozenset({"bedgraph", "json", "csv", "tsv"})
    targets = frozenset({"bedgraph", "json", "csv", "tsv"})
    cost = 3
    note = "Convert bedGraph signal tracks to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("bedgraph", "json", "csv", "tsv")
        for target in ("bedgraph", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "bedgraph":
            rows = _parse_bedgraph(_read_text(source))
        elif src == "json":
            rows = _as_rows(json.loads(_read_text(source)))
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "bedgraph":
            _write_text(target, _write_bedgraph(rows))
        else:
            _emit(rows, dst, target)


def _parse_maf(text: str) -> list[dict[str, object]]:
    """Parse a Multiple Alignment Format document into alignment blocks."""
    blocks: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("##maf") or line.startswith("#"):
            continue
        if not line:
            continue
        if line == "a" or line.startswith("a "):
            if current is not None:
                blocks.append(current)
            current = {"params": line[1:].strip(), "sequences": []}
        elif line.startswith("s ") and current is not None:
            fields = line.split()
            if len(fields) >= 6:
                seqs = current.get("sequences")
                assert isinstance(seqs, list)
                seqs.append({
                    "name": fields[1],
                    "start": int(fields[2]) if fields[2].lstrip("-").isdigit() else fields[2],
                    "size": fields[3],
                    "strand": fields[4],
                    "aligned_size": fields[5],
                    "text": fields[6] if len(fields) > 6 else "",
                })
    if current is not None:
        blocks.append(current)
    return blocks


def _write_maf(blocks: list[dict[str, object]]) -> str:
    lines = ["##maf version=1"]
    for block in blocks:
        params = str(block.get("params", ""))
        lines.append("a " + params if params else "a")
        seqs = block.get("sequences", [])
        assert isinstance(seqs, list)
        for seq in seqs:
            assert isinstance(seq, dict)
            lines.append(
                f"s {seq.get('name','')} {seq.get('start',0)} {seq.get('size',0)} "
                f"{seq.get('strand','+')} {seq.get('aligned_size',0)} {seq.get('text','')}"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


class MafConverter(Converter):
    name = "maf-convert"
    sources = frozenset({"maf", "json"})
    targets = frozenset({"maf", "json", "txt", "md"})
    cost = 3
    note = "Convert MAF multiple-alignment blocks to/from JSON and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("maf", "json")
        for target in ("maf", "json", "txt", "md")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "maf":
            blocks = _parse_maf(_read_text(source))
        else:
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            blocks = value if isinstance(value, list) else [value]
        document = {"format": "maf", "blocks": blocks}
        if dst == "maf":
            _write_text(target, _write_maf(blocks))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            lines = [f"MAF alignments: {len(blocks)} blocks", ""]
            for index, block in enumerate(blocks, 1):
                seqs = block.get("sequences", [])
                assert isinstance(seqs, list)
                lines.append(f"## Block {index}")
                for seq in seqs:
                    assert isinstance(seq, dict)
                    lines.append(f"  {seq.get('name','')}: {seq.get('text','')}")
                lines.append("")
            if dst == "md":
                lines = ["# MAF alignments", ""] + lines[2:]
            _write_text(target, "\n".join(lines) + "\n")


# -- GFF3 and BEDPE -------------------------------------------------------

def _parse_gff3(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 9:
            continue
        attributes: dict[str, str] = {}
        for field in parts[8].split(";"):
            if "=" in field:
                key, value = field.split("=", 1)
                attributes[key] = value
        rows.append({
            "seqid": parts[0], "source": parts[1], "type": parts[2],
            "start": parts[3], "end": parts[4], "score": parts[5],
            "strand": parts[6], "phase": parts[7], "attributes": attributes,
        })
    return rows


def _write_gff3(rows: list[dict[str, object]]) -> str:
    lines = ["##gff-version 3"]
    for row in rows:
        attrs = row.get("attributes", {})
        attr_text = ";".join(f"{k}={v}" for k, v in attrs.items()) if isinstance(attrs, dict) else str(attrs)
        lines.append("\t".join([
            str(row.get("seqid", "")), str(row.get("source", ".")), str(row.get("type", ".")),
            str(row.get("start", "1")), str(row.get("end", "1")), str(row.get("score", ".")),
            str(row.get("strand", ".")), str(row.get("phase", ".")), attr_text,
        ]))
    return "\n".join(lines) + "\n"


class Gff3Converter(Converter):
    name = "gff3-convert"
    sources = frozenset({"gff3", "json", "csv", "tsv"})
    targets = frozenset({"gff3", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GFF3 annotations to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gff3", "json", "csv", "tsv")
        for target in ("gff3", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gff3":
            rows = _parse_gff3(_read_text(source))
        elif src == "json":
            value = json.loads(_read_text(source))
            rows = value if isinstance(value, list) else [value]
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "gff3":
            _write_text(target, _write_gff3(rows))
        else:
            _emit(rows, dst, target)


def _parse_bedpe(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "track", "browser")):
            continue
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        row: dict[str, object] = {
            "chrom1": parts[0], "start1": parts[1], "end1": parts[2],
            "chrom2": parts[3], "start2": parts[4], "end2": parts[5],
        }
        names = ["name", "score", "strand1", "strand2"]
        for index, name in enumerate(names):
            if len(parts) > 6 + index:
                row[name] = parts[6 + index]
        rows.append(row)
    return rows


class BedpeConverter(Converter):
    name = "bedpe-convert"
    sources = frozenset({"bedpe", "json", "csv", "tsv"})
    targets = frozenset({"bedpe", "json", "csv", "tsv"})
    cost = 3
    note = "Convert paired-end BED (BEDPE) records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("bedpe", "json", "csv", "tsv")
        for target in ("bedpe", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "bedpe":
            rows = _parse_bedpe(_read_text(source))
        elif src == "json":
            value = json.loads(_read_text(source))
            rows = value if isinstance(value, list) else [value]
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
        if dst == "bedpe":
            columns = ["chrom1", "start1", "end1", "chrom2", "start2", "end2", "name", "score", "strand1", "strand2"]
            lines = []
            for row in rows:
                assert isinstance(row, dict)
                lines.append("\t".join(str(row.get(column, "")) for column in columns).rstrip())
            _write_text(target, "\n".join(lines) + "\n")
        else:
            _emit(rows, dst, target)


# -- OBO ontologies -------------------------------------------------------

def _parse_obo(text: str) -> dict[str, object]:
    header: dict[str, str] = {}
    stanzas: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("!"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = {"type": line[1:-1], "fields": {}}
            stanzas.append(current)
            continue
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        if current is None:
            header[key] = value
        else:
            fields = current["fields"]
            assert isinstance(fields, dict)
            fields.setdefault(key, []).append(value)
    rows: list[dict[str, object]] = [
        {"field": key, "value": value} for key, value in header.items()
    ]
    for stanza in stanzas:
        fields = stanza.get("fields", {})
        assert isinstance(fields, dict)
        row: dict[str, object] = {"type": stanza.get("type", "")}
        for key, values in fields.items():
            assert isinstance(values, list)
            row[key] = "; ".join(values)
        rows.append(row)
    return {
        "format": "obo",
        "header": header,
        "stanzas": stanzas,
        "rows": rows,
        "document": {"header": header, "stanzas": stanzas},
    }


def _write_obo(document: dict[str, object]) -> str:
    raw = document.get("document")
    if not isinstance(raw, dict):
        raw = {"header": document.get("header", {}), "stanzas": document.get("stanzas", [])}
    header = raw.get("header", {})
    lines: list[str] = []
    if isinstance(header, dict):
        for key, value in header.items():
            lines.append(f"{key}: {_report.stringify(value)}")
    stanzas = raw.get("stanzas", [])
    assert isinstance(stanzas, list)
    for stanza in stanzas:
        if not isinstance(stanza, dict):
            continue
        lines.append("")
        lines.append(f"[{_report.stringify(stanza.get('type', 'Term'))}]")
        fields = stanza.get("fields", {})
        if isinstance(fields, dict):
            for key, values in fields.items():
                values = values if isinstance(values, list) else [values]
                for value in values:
                    lines.append(f"{key}: {_report.stringify(value)}")
    return "\n".join(lines).rstrip() + "\n"


class OboConverter(Converter):
    name = "obo-convert"
    sources = frozenset({"obo", "json"})
    targets = frozenset({"obo", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert OBO ontology stanzas to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("obo", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "obo")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_obo(_read_text(source)) if src == "obo" else _report.read_json(source, "OBO JSON")
        if dst == "obo":
            _write_text(target, _write_obo(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="OBO ontology")


# -- phyloXML -------------------------------------------------------------

def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _xml_child_text(node: "ET.Element", name: str) -> str:
    for child in node:
        if _local_name(child.tag) == name:
            return "".join(child.itertext()).strip()
    return ""


def _parse_phyloxml(text: str) -> dict[str, object]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid phyloXML: {exc}") from exc
    clades: list[dict[str, object]] = []

    def walk(node: "ET.Element", parent: str, depth: int) -> None:
        name = _xml_child_text(node, "name")
        clades.append(
            {
                "parent": parent,
                "depth": depth,
                "name": name,
                "branch_length": node.attrib.get("branch_length", ""),
                "confidence": _xml_child_text(node, "confidence"),
                "taxonomy": _xml_child_text(node, "taxonomy"),
                "description": _xml_child_text(node, "description"),
            }
        )
        for child in node:
            if _local_name(child.tag) == "clade":
                walk(child, name, depth + 1)

    phylogenies = [
        node for node in root.iter() if _local_name(node.tag) == "phylogeny"
    ] or [root]
    for phylogeny in phylogenies:
        for child in phylogeny:
            if _local_name(child.tag) == "clade":
                walk(child, "", 0)
    return {
        "format": "phyloxml",
        "clades": clades,
        "rows": clades,
    }


def _write_phyloxml(document: dict[str, object]) -> str:
    from xml.sax.saxutils import escape as xml_escape

    rows = document.get("rows")
    if not isinstance(rows, list):
        rows = document.get("clades", [])
    assert isinstance(rows, list)
    children: dict[str, list[dict[str, object]]] = {}
    roots: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        parent = str(row.get("parent", ""))
        name = str(row.get("name", ""))
        if parent:
            children.setdefault(parent, []).append(row)
        else:
            roots.append(row)
    lines = ['<phyloxml>', '  <phylogeny rooted="true">']

    def emit(row: dict[str, object], indent: str, seen: set[str]) -> None:
        name = str(row.get("name", ""))
        if name in seen:
            return
        seen.add(name)
        branch = str(row.get("branch_length", ""))
        attrs = f' branch_length="{xml_escape(branch)}"' if branch else ""
        lines.append(f"{indent}<clade{attrs}>")
        if name:
            lines.append(f"{indent}  <name>{xml_escape(name)}</name>")
        confidence = str(row.get("confidence", ""))
        if confidence:
            lines.append(f"{indent}  <confidence>{xml_escape(confidence)}</confidence>")
        for child in children.get(name, []):
            emit(child, indent + "  ", seen)
        lines.append(f"{indent}</clade>")

    seen: set[str] = set()
    for row in roots:
        emit(row, "    ", seen)
    for row in rows:
        if isinstance(row, dict) and str(row.get("name", "")) not in seen:
            emit(row, "    ", seen)
    lines.extend(["  </phylogeny>", "</phyloxml>"])
    return "\n".join(lines) + "\n"


class PhyloxmlConverter(Converter):
    name = "phyloxml-convert"
    sources = frozenset({"phyloxml", "json"})
    targets = frozenset({"phyloxml", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert phyloXML phylogenies to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("phyloxml", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "phyloxml")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_phyloxml(_read_text(source)) if src == "phyloxml" else _report.read_json(source, "phyloXML JSON")
        if dst == "phyloxml":
            _write_text(target, _write_phyloxml(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="phyloXML clades")


# -- PLINK PED / BIM ------------------------------------------------------

_PED_COLUMNS = ("fid", "iid", "pat", "mat", "sex", "phenotype")


def _parse_ped(text: str) -> dict[str, object]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 6:
            raise ConversionFailed(f"invalid PED line (need 6 columns): {line[:80]}")
        rows.append(dict(zip(_PED_COLUMNS, parts[:6])))
    if not rows:
        raise ConversionFailed("no PED records found")
    return {"format": "ped", "records": rows, "rows": rows}


def _write_ped(document: dict[str, object]) -> str:
    rows = document.get("records", document.get("rows", []))
    assert isinstance(rows, list)
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        lines.append(" ".join(str(row.get(column, "0")) for column in _PED_COLUMNS))
    return "\n".join(lines) + ("\n" if lines else "")


class PedConverter(Converter):
    name = "ped-convert"
    sources = frozenset({"ped", "json"})
    targets = frozenset({"ped", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert PLINK PED pedigree records to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("ped", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "ped")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_ped(_read_text(source)) if src == "ped" else _report.read_json(source, "PED JSON")
        if dst == "ped":
            _write_text(target, _write_ped(document))
        else:
            _report.write_report(target, document, dst, keys=("rows", "records"), title="PLINK PED")


_BIM_COLUMNS = ("chrom", "snp", "cm", "bp", "allele1", "allele2")


def _parse_bim(text: str) -> dict[str, object]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 6:
            parts = line.split()
        if len(parts) < 6:
            raise ConversionFailed(f"invalid BIM line (need 6 columns): {line[:80]}")
        rows.append(dict(zip(_BIM_COLUMNS, parts[:6])))
    if not rows:
        raise ConversionFailed("no BIM records found")
    return {"format": "bim", "markers": rows, "rows": rows}


def _write_bim(document: dict[str, object]) -> str:
    rows = document.get("markers", document.get("rows", []))
    assert isinstance(rows, list)
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        lines.append("\t".join(str(row.get(column, "0")) for column in _BIM_COLUMNS))
    return "\n".join(lines) + ("\n" if lines else "")


class BimConverter(Converter):
    name = "bim-convert"
    sources = frozenset({"bim", "json"})
    targets = frozenset({"bim", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert PLINK BIM marker records to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("bim", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "bim")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_bim(_read_text(source)) if src == "bim" else _report.read_json(source, "BIM JSON")
        if dst == "bim":
            _write_text(target, _write_bim(document))
        else:
            _report.write_report(target, document, dst, keys=("rows", "markers"), title="PLINK BIM")


for _converter in (
    FastaConverter(),
    FastqConverter(),
    BedConverter(),
    GffConverter(),
    GtfConverter(),
    GenbankConverter(),
    PdbConverter(),
    SamConverter(),
    NewickConverter(),
    ClustalConverter(),
    StockholmConverter(),
    PhylipConverter(),
    WigConverter(),
    NexusConverter(),
    MmcifConverter(),
    PafConverter(),
    GfaConverter(),
    EmblConverter(),
    BedgraphConverter(),
    MafConverter(),
    Gff3Converter(),
    BedpeConverter(),
    OboConverter(),
    PhyloxmlConverter(),
    PedConverter(),
    BimConverter(),
):
    register(_converter)


_REPORT_TARGETS = frozenset({"json", "csv", "tsv", "md", "txt"})


def _parse_agp(text: str) -> dict[str, object]:
    version = "2.0"
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(?i)^AGP VERSION (\d+(?:\.\d+)?)", line)
        if m:
            version = m.group(1)
            continue
        cols = line.split("\t") if "\t" in line else line.split()
        if cols[0].lower() == "object":
            continue
        if len(cols) < 5:
            raise ConversionFailed(f"invalid AGP row: {line[:80]}")
        row: dict[str, object] = {
            "object": cols[0],
            "obj_start": int(cols[1]),
            "obj_end": int(cols[2]),
            "part_num": int(cols[3]),
            "part_type": cols[4],
        }
        if len(cols) >= 9:
            row.update({
                "component": cols[5],
                "comp_start": int(cols[6]),
                "comp_end": int(cols[7]),
                "orientation": cols[8],
            })
        rows.append(row)
    if not rows:
        raise ConversionFailed("no AGP assembly rows found")
    return {"version": version, "rows": rows}


class AgpConverter(Converter):
    name = "agp-convert"
    sources = frozenset({"agp"})
    targets = _REPORT_TARGETS
    cost = 3
    note = "Inspect NCBI AGP assembly contigs and gaps as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("agp", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_agp(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="NCBI AGP Assembly")


_PSL_FIELDS = (
    "matches", "misMatches", "repMatches", "nCount", "qNumInsert", "qBaseInsert",
    "tNumInsert", "tBaseInsert", "strand", "qName", "qSize", "qStart", "qEnd",
    "tName", "tSize", "tStart", "tEnd", "blockCount", "blockSizes", "qStarts", "tStarts",
)


def _parse_psl(text: str) -> dict[str, object]:
    version = None
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(?i)^psLayout version (\d+(?:\.\d+)?)", line)
        if m:
            version = m.group(1)
            continue
        if line.startswith(("match", "mis-match", "rep-match", "N-count", "q-gap", "t-gap")):
            continue
        cols = line.split("\t")
        if len(cols) < 17 or not cols[9] or not cols[13]:
            continue
        row: dict[str, object] = {}
        for i, key in enumerate(_PSL_FIELDS):
            if i >= len(cols):
                break
            value = cols[i]
            if key in {"qName", "tName", "strand", "blockSizes", "qStarts", "tStarts"}:
                row[key] = value
            else:
                try:
                    row[key] = int(value)
                except ValueError:
                    row[key] = value
        rows.append(row)
    if not rows:
        raise ConversionFailed("no PSL alignment rows found")
    return {"version": version, "rows": rows}


class PslConverter(Converter):
    name = "psl-convert"
    sources = frozenset({"psl"})
    targets = _REPORT_TARGETS
    cost = 3
    note = "Inspect UCSC BLAT PSL alignments as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("psl", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_psl(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="BLAT PSL Alignments")


_ABIF_DIR_ENTRY = struct.Struct(">4sihhiiiI")


def _abif_tag_value(data: bytes, elem_type: int, elem_size: int, count: int, raw: bytes) -> object:
    if elem_type in (2, 18, 19):
        if elem_type == 18 and raw:
            length = min(raw[0], len(raw) - 1)
            return raw[1:1 + length].decode("ascii", errors="replace")
        return raw.rstrip(b"\x00").decode("ascii", errors="replace")
    if elem_type == 1:
        return list(raw[:count]) if count > 1 else (raw[0] if raw else 0)
    if elem_type in (3, 4, 5, 10, 11, 12, 13, 1023):
        fmt = {3: ">H", 4: ">h", 5: ">i", 10: ">h", 13: ">h"}.get(elem_type)
        if fmt and elem_size == struct.calcsize(fmt):
            values = list(struct.unpack_from(f"{count}{fmt}", raw, 0)) if count else []
            return values if count > 1 else (values[0] if values else 0)
    if elem_type == 7 and elem_size == 4 and count:
        values = list(struct.unpack_from(f"{count}>f", raw, 0))
        return values if count > 1 else values[0]
    return raw.hex() if len(raw) <= 32 else f"<{len(raw)} binary bytes>"


def _parse_ab1(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    if len(data) < 34 or data[:4] != b"ABIF":
        raise ConversionFailed("invalid ABIF chromatogram: missing ABIF signature")
    version = int.from_bytes(data[4:6], "big")
    root = _ABIF_DIR_ENTRY.unpack_from(data, 6)
    if root[0] != b"tdir" or root[3] != 28:
        raise ConversionFailed("invalid ABIF chromatogram: missing tdir root entry")
    count = min(root[4], 100_000)
    offset = root[6]
    if offset + count * 28 > len(data):
        raise ConversionFailed("invalid ABIF chromatogram: directory out of bounds")
    tags: dict[str, object] = {}
    for i in range(count):
        name, number, elem_type, elem_size, num_elements, data_size, data_offset, _ = (
            _ABIF_DIR_ENTRY.unpack_from(data, offset + i * 28)
        )
        tag = name.decode("ascii", errors="replace").strip() + str(number)
        if data_size <= 4:
            raw = data_offset.to_bytes(4, "big")[:data_size]
        else:
            if data_offset + data_size > len(data):
                continue
            raw = data[data_offset:data_offset + data_size]
        if elem_size > 0 and num_elements * elem_size > 0:
            tags[tag] = _abif_tag_value(raw, elem_type, elem_size, num_elements, raw[:num_elements * elem_size])
    bases = tags.get("PBAS2") or tags.get("PBAS1")
    sequence = str(bases).strip() if bases is not None else ""
    if not sequence:
        raise ConversionFailed("ABIF chromatogram contains no called bases")
    qualities = tags.get("PCON2") or tags.get("PCON1")
    q_values = qualities if isinstance(qualities, list) else []
    return {
        "version": version,
        "name": path.stem,
        "dye_order": tags.get("FWO_1", "ACGT"),
        "sequence": sequence,
        "qualities": q_values,
        "tags": tags,
    }


class Ab1Converter(Converter):
    name = "ab1-convert"
    sources = frozenset({"ab1"})
    targets = frozenset({"fasta", "fastq", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Extract Sanger base calls, quality scores and ABIF tags from ABI chromatograms (input only)"
    pairs = frozenset(("ab1", target) for target in targets)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        doc = _parse_ab1(source)
        dst = ctx.target_ext(target)
        sequence = str(doc["sequence"])
        qualities = doc["qualities"]
        if dst == "fasta":
            _write_text(target, _write_fasta([{"id": doc["name"], "sequence": sequence}]))
        elif dst == "fastq":
            q = "".join(chr(min(max(int(v), 0), 93) + 33) for v in qualities) if qualities else "I" * len(sequence)
            _write_text(target, _write_fastq([{"id": doc["name"], "sequence": sequence, "quality": q}]))
        elif dst == "json":
            _write_text(target, _report.dump_json(doc))
        else:
            rows = [{"name": key, "value": value} for key, value in doc["tags"].items()]
            rows.insert(0, {"name": "sequence", "value": sequence})
            _report.write_report(target, rows, dst, title="ABI Chromatogram")


register(AgpConverter())
register(PslConverter())
register(Ab1Converter())


# ---------------------------------------------------------------------------
# Round 17: UCSC AXT pairwise alignments and chain files
# ---------------------------------------------------------------------------

def _parse_axt(text: str) -> dict[str, object]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    rows: list[dict[str, object]] = []
    index = 0
    while index < len(lines):
        fields = lines[index].split()
        if len(fields) != 9 or not fields[1].isdigit() or not fields[2].isdigit():
            index += 1
            continue
        t_start = int(fields[1])
        t_end = int(fields[2])
        q_start = int(fields[4])
        q_end = int(fields[5])
        chain_id = fields[7]
        score = fields[8]
        index += 1
        t_seq_parts: list[str] = []
        q_seq_parts: list[str] = []
        while index < len(lines) and re.fullmatch(r"[ACGTNacgtn\-]+", lines[index]):
            t_seq_parts.append(lines[index])
            index += 1
            if index < len(lines):
                q_seq_parts.append(lines[index])
                index += 1
        t_seq = "".join(t_seq_parts)
        q_seq = "".join(q_seq_parts)
        rows.append({
            "tName": fields[0],
            "tStart": t_start,
            "tEnd": t_end,
            "qName": fields[3],
            "qStart": q_start,
            "qEnd": q_end,
            "strand": fields[6],
            "chain": chain_id,
            "score": score,
            "tSeq": t_seq,
            "qSeq": q_seq,
        })
    if not rows:
        raise ConversionFailed("no UCSC AXT alignment blocks found")
    return {"rows": rows}


class AxtConverter(Converter):
    name = "axt-convert"
    sources = frozenset({"axt"})
    targets = _REPORT_TARGETS
    cost = 3
    note = "Inspect UCSC AXT pairwise alignment blocks as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("axt", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_axt(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="UCSC AXT")


def _parse_chain(text: str) -> dict[str, object]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    rows: list[dict[str, object]] = []
    index = 0
    while index < len(lines):
        fields = lines[index].split()
        if fields[0] != "chain" or len(fields) < 13:
            index += 1
            continue
        try:
            score = float(fields[1])
            t_size = int(fields[3])
            t_start = int(fields[5])
            t_end = int(fields[6])
            q_size = int(fields[8])
            q_start = int(fields[10])
            q_end = int(fields[11])
        except ValueError:
            index += 1
            continue
        index += 1
        gap_data: list[list[int]] = []
        size_total = 0
        while index < len(lines):
            tokens = lines[index].split()
            if len(tokens) == 1:
                size_total += int(tokens[0])
                index += 1
                continue
            if len(tokens) == 3:
                gap_data.append([int(tokens[0]), int(tokens[1]), int(tokens[2])])
                size_total += int(tokens[0])
                index += 1
                continue
            break
        rows.append({
            "score": score,
            "tName": fields[2],
            "tSize": t_size,
            "tStart": t_start,
            "tEnd": t_end,
            "qName": fields[7],
            "qSize": q_size,
            "qStart": q_start,
            "qEnd": q_end,
            "qStrand": fields[9],
            "chainId": fields[12],
            "ungapped_size": size_total,
            "gap_lines": len(gap_data),
        })
    if not rows:
        raise ConversionFailed("no UCSC chain blocks found")
    return {"rows": rows}


class ChainConverter(Converter):
    name = "chain-convert"
    sources = frozenset({"chain"})
    targets = _REPORT_TARGETS
    cost = 3
    note = "Inspect UCSC chain (liftOver) blocks and gap statistics as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("chain", target) for target in _REPORT_TARGETS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_chain(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="UCSC Chain")


register(AxtConverter())
register(ChainConverter())
