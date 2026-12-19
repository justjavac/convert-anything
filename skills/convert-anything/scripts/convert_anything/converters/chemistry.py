"""Chemical structure formats: MDL MOL/SDF (V2000) and XYZ coordinates.

SDF records are parsed into molecules with atoms, bonds and data fields, then
emitted to/from JSON, CSV and TSV. XYZ files store atom coordinates with a
title/comment line and convert to/from the same JSON/CSV/TSV shapes. Tabular
output uses one row per atom, bond or property (``record,title,kind,a,b,c,d``),
mirroring the 3D mesh exchange convention. Standard library only; V3000 and
malformed records raise ConversionFailed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_RECORDS = 100_000
_MAX_ATOMS = 50_000

_PROPERTY_HEADER = re.compile(r"^>\s*<([^>]+)>")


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


def _parse_record(lines: list[str]) -> dict[str, object]:
    counts_index = -1
    for index, line in enumerate(lines[:12]):
        upper = line.upper()
        if "V3000" in upper:
            raise ConversionFailed("SDF V3000 records are not supported")
        if "V2000" in upper or re.match(r"^\s*\d+\s+\d+\s", line):
            counts_index = index
            break
    if counts_index < 0:
        raise ConversionFailed("SDF record has no V2000 counts line")
    counts = lines[counts_index].split()
    if len(counts) < 2:
        raise ConversionFailed("invalid SDF counts line")
    try:
        atom_count = int(counts[0])
        bond_count = int(counts[1])
    except ValueError as exc:
        raise ConversionFailed("invalid atom or bond count in SDF counts line") from exc
    if atom_count < 0 or bond_count < 0:
        raise ConversionFailed("negative atom or bond count in SDF record")
    if atom_count > _MAX_ATOMS:
        raise ConversionFailed("SDF atom limit exceeded")
    cursor = counts_index + 1
    if len(lines) < cursor + atom_count + bond_count:
        raise ConversionFailed("truncated SDF atom or bond block")
    title = lines[0].strip() if counts_index > 0 else ""
    atoms: list[dict[str, object]] = []
    for offset in range(atom_count):
        parts = lines[cursor + offset].split()
        if len(parts) < 4:
            raise ConversionFailed(f"invalid SDF atom line: {lines[cursor + offset]!r}")
        try:
            x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
        except ValueError as exc:
            raise ConversionFailed("invalid SDF atom coordinates") from exc
        element = parts[3]
        if not element or len(element) > 3:
            raise ConversionFailed(f"invalid SDF element symbol: {element!r}")
        atoms.append({"element": element, "x": x, "y": y, "z": z})
    cursor += atom_count
    bonds: list[dict[str, object]] = []
    for offset in range(bond_count):
        parts = lines[cursor + offset].split()
        if len(parts) < 3:
            raise ConversionFailed(f"invalid SDF bond line: {lines[cursor + offset]!r}")
        try:
            first, second, order = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError as exc:
            raise ConversionFailed("invalid SDF bond fields") from exc
        if not (1 <= first <= atom_count and 1 <= second <= atom_count):
            raise ConversionFailed("SDF bond atom index out of range")
        bonds.append({"a": first, "b": second, "order": order})
    cursor += bond_count
    if atom_count == 0:
        raise ConversionFailed("SDF record has no atoms")
    end_index = len(lines)
    for index in range(cursor, len(lines)):
        if lines[index].strip().upper().startswith("M  END"):
            cursor = index + 1
            break
    properties: dict[str, str] = {}
    while cursor < end_index:
        line = lines[cursor]
        if not line.strip():
            cursor += 1
            continue
        match = _PROPERTY_HEADER.match(line)
        if not match:
            cursor += 1
            continue
        name = match.group(1).strip()
        cursor += 1
        value_lines: list[str] = []
        while cursor < end_index and lines[cursor].strip():
            if _PROPERTY_HEADER.match(lines[cursor]):
                break
            value_lines.append(lines[cursor].strip())
            cursor += 1
        properties[name] = "\n".join(value_lines)
    return {"title": title, "atoms": atoms, "bonds": bonds, "properties": properties}


def _parse_sdf(text: str) -> list[dict[str, object]]:
    lines = [line.rstrip("\r") for line in text.splitlines()]
    records: list[dict[str, object]] = []
    current: list[str] = []
    saw_separator = False
    for line in lines:
        if line.strip() == "$$$$":
            saw_separator = True
            if any(item.strip() for item in current):
                records.append(_parse_record(current))
            current = []
        else:
            current.append(line)
    if current and any(item.strip() for item in current):
        records.append(_parse_record(current))
    if not records:
        raise ConversionFailed("no SDF records found")
    if not saw_separator and len(records) > 1:
        raise ConversionFailed("invalid SDF record boundaries")
    if len(records) > _MAX_RECORDS:
        raise ConversionFailed("SDF record limit exceeded")
    return records


def _normalize_molecule(item: object) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ConversionFailed("SDF molecule must be an object")
    title = _stringify(item.get("title", "")).replace("\r", " ").replace("\n", " ").strip()
    raw_atoms = item.get("atoms")
    if not isinstance(raw_atoms, list) or not raw_atoms:
        raise ConversionFailed("SDF molecule requires a non-empty atoms list")
    atoms: list[dict[str, object]] = []
    for raw in raw_atoms:
        if not isinstance(raw, dict):
            raise ConversionFailed("SDF atom must be an object")
        element = _stringify(raw.get("element", "")).strip()
        if not element or len(element) > 3:
            raise ConversionFailed(f"invalid SDF element symbol: {element!r}")
        try:
            x, y, z = float(raw.get("x", 0.0)), float(raw.get("y", 0.0)), float(raw.get("z", 0.0))
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("SDF atom coordinates must be numeric") from exc
        atoms.append({"element": element, "x": x, "y": y, "z": z})
    if len(atoms) > _MAX_ATOMS:
        raise ConversionFailed("SDF atom limit exceeded")
    bonds: list[dict[str, object]] = []
    raw_bonds = item.get("bonds", [])
    if raw_bonds is None:
        raw_bonds = []
    if not isinstance(raw_bonds, list):
        raise ConversionFailed("SDF bonds must be a list")
    for raw in raw_bonds:
        if not isinstance(raw, dict):
            raise ConversionFailed("SDF bond must be an object")
        try:
            first = int(raw.get("a", 0))
            second = int(raw.get("b", 0))
            order = int(raw.get("order", 1))
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("SDF bond fields must be integers") from exc
        if not (1 <= first <= len(atoms) and 1 <= second <= len(atoms)):
            raise ConversionFailed("SDF bond atom index out of range")
        if order < 1:
            raise ConversionFailed("SDF bond order must be positive")
        bonds.append({"a": first, "b": second, "order": order})
    properties: dict[str, str] = {}
    raw_properties = item.get("properties", {})
    if raw_properties is None:
        raw_properties = {}
    if not isinstance(raw_properties, dict):
        raise ConversionFailed("SDF properties must be an object")
    for name, value in raw_properties.items():
        if not str(name).strip():
            raise ConversionFailed("SDF property name must not be empty")
        properties[str(name).strip()] = _stringify(value)
    return {"title": title, "atoms": atoms, "bonds": bonds, "properties": properties}


def _molecules_from_data(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        for key in ("molecules", "records", "items", "mols"):
            nested = value.get(key)
            if isinstance(nested, list):
                value = nested
                break
        else:
            value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("SDF JSON must be a list of molecules")
    molecules = [_normalize_molecule(item) for item in value]
    if not molecules:
        raise ConversionFailed("no SDF molecules found")
    return molecules


def _molecules_to_rows(molecules: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for record_index, molecule in enumerate(molecules):
        record = record_index + 1
        title = molecule.get("title", "")
        atoms = molecule.get("atoms", [])
        if isinstance(atoms, list):
            for atom in atoms:
                if isinstance(atom, dict):
                    rows.append({
                        "record": record, "title": title, "kind": "atom",
                        "a": atom.get("element", ""), "b": atom.get("x", 0),
                        "c": atom.get("y", 0), "d": atom.get("z", 0),
                    })
        bonds = molecule.get("bonds", [])
        if isinstance(bonds, list):
            for bond in bonds:
                if isinstance(bond, dict):
                    rows.append({
                        "record": record, "title": title, "kind": "bond",
                        "a": bond.get("a", ""), "b": bond.get("b", ""),
                        "c": bond.get("order", 1), "d": "",
                    })
        properties = molecule.get("properties", {})
        if isinstance(properties, dict):
            for name, value in properties.items():
                rows.append({
                    "record": record, "title": title, "kind": "property",
                    "a": name, "b": value, "c": "", "d": "",
                })
    return rows


def _molecules_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        record = _stringify(row.get("record", "1")).strip() or "1"
        if record not in grouped:
            grouped[record] = {
                "title": _stringify(row.get("title", "")).strip(),
                "atoms": [],
                "bonds": [],
                "properties": {},
            }
            order.append(record)
        molecule = grouped[record]
        kind = _stringify(row.get("kind", "")).strip().lower()
        if kind == "atom":
            molecule["atoms"].append({
                "element": _stringify(row.get("a", "")).strip(),
                "x": _stringify(row.get("b", "")),
                "y": _stringify(row.get("c", "")),
                "z": _stringify(row.get("d", "")),
            })
        elif kind == "bond":
            molecule["bonds"].append({
                "a": _stringify(row.get("a", "")),
                "b": _stringify(row.get("b", "")),
                "c": _stringify(row.get("c", "")),
                "order": _stringify(row.get("c", "")),
            })
        elif kind == "property":
            name = _stringify(row.get("a", "")).strip()
            if name:
                molecule["properties"][name] = _stringify(row.get("b", ""))
        elif kind:
            raise ConversionFailed(f"unknown SDF row kind: {kind!r}")
    if not grouped:
        raise ConversionFailed("no SDF molecules found")
    molecules: list[dict[str, object]] = []
    for key in order:
        raw = grouped[key]
        bonds = []
        for bond in raw["bonds"]:  # type: ignore[index]
            if isinstance(bond, dict):
                bonds.append({"a": bond.get("a"), "b": bond.get("b"), "order": bond.get("order", bond.get("c"))})
        molecules.append(_normalize_molecule({
            "title": raw["title"],
            "atoms": raw["atoms"],
            "bonds": bonds,
            "properties": raw["properties"],
        }))
    return molecules


def _write_sdf(molecules: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for molecule in molecules:
        title = _stringify(molecule.get("title", "")).replace("\r", " ").replace("\n", " ").strip()
        atoms = molecule.get("atoms", [])
        bonds = molecule.get("bonds", [])
        if not isinstance(atoms, list) or not isinstance(bonds, list):
            raise ConversionFailed("SDF molecule atoms and bonds must be lists")
        lines.append(title)
        lines.append("  convert-anything")
        lines.append("")
        lines.append(f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000")
        for atom in atoms:
            if not isinstance(atom, dict):
                raise ConversionFailed("SDF atom must be an object")
            element = _stringify(atom.get("element", "")).strip()
            try:
                x, y, z = float(atom.get("x", 0.0)), float(atom.get("y", 0.0)), float(atom.get("z", 0.0))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("SDF atom coordinates must be numeric") from exc
            lines.append(
                f"{x:10.4f}{y:10.4f}{z:10.4f} {element:<3s} 0  0  0  0  0  0  0  0  0  0  0  0"
            )
        for bond in bonds:
            if not isinstance(bond, dict):
                raise ConversionFailed("SDF bond must be an object")
            try:
                first = int(bond.get("a", 0))
                second = int(bond.get("b", 0))
                order = int(bond.get("order", 1))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("SDF bond fields must be integers") from exc
            lines.append(f"{first:3d}{second:3d}{order:3d}  0  0  0  0")
        lines.append("M  END")
        properties = molecule.get("properties", {})
        if isinstance(properties, dict):
            for name, value in properties.items():
                lines.append(f">  <{name}>")
                for value_line in _stringify(value).splitlines() or [""]:
                    lines.append(value_line)
                lines.append("")
        lines.append("$$$$")
    if not lines:
        raise ConversionFailed("no SDF molecules to write")
    return "\n".join(lines) + "\n"


class SdfConverter(Converter):
    name = "sdf-convert"
    sources = frozenset({"sdf", "json", "csv", "tsv"})
    targets = frozenset({"sdf", "json", "csv", "tsv"})
    cost = 3
    note = "Convert MDL MOL/SDF chemical structures to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("sdf", "json", "csv", "tsv")
        for target in ("sdf", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sdf":
            molecules = _parse_sdf(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            molecules = _molecules_from_data(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            molecules = _molecules_from_rows(rows)
        if dst == "sdf":
            _write_text(target, _write_sdf(molecules))
        elif dst == "json":
            _write_text(target, json.dumps(molecules, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_molecules_to_rows(molecules), "\t" if dst == "tsv" else ","))


# -- XYZ coordinates -----------------------------------------------------

def _parse_xyz(text: str) -> list[dict[str, object]]:
    lines = text.splitlines()
    molecules: list[dict[str, object]] = []
    index = 0
    while index < len(lines):
        while index < len(lines) and not lines[index].strip():
            index += 1
        if index >= len(lines):
            break
        try:
            count = int(lines[index].strip())
        except ValueError as exc:
            raise ConversionFailed(f"invalid XYZ atom count: {lines[index]!r}") from exc
        if count <= 0 or count > _MAX_ATOMS:
            raise ConversionFailed("XYZ atom count out of range")
        index += 1
        if index >= len(lines):
            raise ConversionFailed("XYZ file is missing the comment line")
        title = lines[index].strip()
        index += 1
        atoms: list[dict[str, object]] = []
        for _ in range(count):
            if index >= len(lines):
                raise ConversionFailed("XYZ file is truncated")
            parts = lines[index].split()
            index += 1
            if len(parts) < 4:
                raise ConversionFailed(f"invalid XYZ atom line: {' '.join(parts)!r}")
            element = parts[0]
            if not re.fullmatch(r"[A-Za-z]{1,3}", element):
                raise ConversionFailed(f"invalid XYZ element symbol: {element!r}")
            try:
                x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
            except ValueError as exc:
                raise ConversionFailed("XYZ atom coordinates must be numeric") from exc
            atoms.append({"element": element, "x": x, "y": y, "z": z})
        molecules.append({"title": title, "atoms": atoms})
        if len(molecules) > _MAX_RECORDS:
            raise ConversionFailed("XYZ molecule limit exceeded")
    if not molecules:
        raise ConversionFailed("no XYZ molecules found")
    return molecules


def _xyz_atoms(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list) or not value:
        raise ConversionFailed("XYZ molecule requires a non-empty atoms list")
    atoms: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("XYZ atom must be an object")
        element = _stringify(item.get("element", "")).strip()
        if not re.fullmatch(r"[A-Za-z]{1,3}", element):
            raise ConversionFailed(f"invalid XYZ element symbol: {element!r}")
        try:
            x, y, z = float(item.get("x", 0.0)), float(item.get("y", 0.0)), float(item.get("z", 0.0))
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("XYZ atom coordinates must be numeric") from exc
        atoms.append({"element": element, "x": x, "y": y, "z": z})
    return atoms


def _xyz_molecules(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("molecules"), list):
            value = value["molecules"]
        elif "atoms" in value:
            value = [value]
        else:
            raise ConversionFailed("XYZ JSON needs a molecule object or a list of molecules")
    if not isinstance(value, list):
        raise ConversionFailed("XYZ JSON must be a list of molecules")
    molecules: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("XYZ molecule must be an object")
        atoms = _xyz_atoms(item.get("atoms"))
        title = _stringify(item.get("title", item.get("comment", ""))).replace("\n", " ").strip()
        molecules.append({"title": title, "atoms": atoms})
    if not molecules:
        raise ConversionFailed("no XYZ molecules to write")
    return molecules


def _xyz_to_rows(molecules: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, molecule in enumerate(molecules, start=1):
        atoms = molecule.get("atoms", [])
        if not isinstance(atoms, list):
            continue
        for atom in atoms:
            if not isinstance(atom, dict):
                continue
            rows.append(
                {
                    "molecule": index,
                    "title": molecule.get("title", ""),
                    "element": atom.get("element", ""),
                    "x": atom.get("x", 0.0),
                    "y": atom.get("y", 0.0),
                    "z": atom.get("z", 0.0),
                }
            )
    return rows


def _xyz_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        key = _stringify(row.get("molecule", "1")).strip() or "1"
        if key not in grouped:
            grouped[key] = {"title": _stringify(row.get("title", "")).strip(), "atoms": []}
            order.append(key)
        atoms = grouped[key]["atoms"]
        if isinstance(atoms, list):
            atoms.append(
                {
                    "element": _stringify(row.get("element", "")).strip(),
                    "x": row.get("x", ""),
                    "y": row.get("y", ""),
                    "z": row.get("z", ""),
                }
            )
    if not order:
        raise ConversionFailed("no XYZ rows found")
    molecules: list[dict[str, object]] = []
    for key in order:
        raw = grouped[key]
        molecules.append({"title": raw["title"], "atoms": _xyz_atoms(raw["atoms"])})
    return molecules


def _write_xyz(molecules: list[dict[str, object]]) -> str:
    frames: list[str] = []
    for molecule in molecules:
        atoms = molecule.get("atoms", [])
        if not isinstance(atoms, list) or not atoms:
            raise ConversionFailed("XYZ molecule has no atoms")
        lines = [str(len(atoms)), str(molecule.get("title", "") or "")]
        for atom in atoms:
            if not isinstance(atom, dict):
                raise ConversionFailed("XYZ atom must be an object")
            element = _stringify(atom.get("element", "")).strip()
            try:
                x = float(atom.get("x", 0.0))
                y = float(atom.get("y", 0.0))
                z = float(atom.get("z", 0.0))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("XYZ atom coordinates must be numeric") from exc
            lines.append(f"{element:<2s} {x:12.6f} {y:12.6f} {z:12.6f}")
        frames.append("\n".join(lines))
    if not frames:
        raise ConversionFailed("no XYZ molecules to write")
    return "\n".join(frames) + "\n"


class XyzConverter(Converter):
    name = "xyz-convert"
    sources = frozenset({"xyz", "json", "csv", "tsv"})
    targets = frozenset({"xyz", "json", "csv", "tsv"})
    cost = 3
    note = "Convert XYZ molecular coordinates to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("xyz", "json", "csv", "tsv")
        for target in ("xyz", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "xyz":
            molecules = _parse_xyz(_read_text(source))
        elif src == "json":
            try:
                molecules = _xyz_molecules(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            molecules = _xyz_from_rows(rows)
        if dst == "xyz":
            _write_text(target, _write_xyz(molecules))
        elif dst == "json":
            _write_text(target, json.dumps(molecules, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_xyz_to_rows(molecules), "\t" if dst == "tsv" else ","))


register(SdfConverter())
register(XyzConverter())
