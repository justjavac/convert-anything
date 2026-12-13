"""Bioinformatics text formats: FASTA, FASTQ, BED, GFF and GenBank.

Parsers are intentionally small and dependency-free. They handle the common
plain-text dialects used in day-to-day sequence and feature work, and convert
records to/from JSON, CSV and TSV so the data can enter the rest of the graph.
Every converter declares explicit ``pairs``; malformed input raises
ConversionFailed rather than writing a syntactically valid-looking but empty
file.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import ConversionFailed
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
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (
    FastaConverter(),
    FastqConverter(),
    BedConverter(),
    GffConverter(),
    GenbankConverter(),
):
    register(_converter)
