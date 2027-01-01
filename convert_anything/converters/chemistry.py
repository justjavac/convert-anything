"""Chemical structure formats: MDL MOL/SDF (V2000), XYZ coordinates and Tripos MOL2.

SDF records are parsed into molecules with atoms, bonds and data fields, then
emitted to/from JSON, CSV and TSV. XYZ files store atom coordinates with a
title/comment line and MOL2 files store named atoms, bond types and charges;
both convert to/from the same JSON/CSV/TSV shapes. Tabular output uses one row
per atom, bond or property, mirroring the 3D mesh exchange convention. Standard
library only; V3000 and malformed records raise ConversionFailed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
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
    sources = frozenset({"sdf", "mol", "json", "csv", "tsv"})
    targets = frozenset({"sdf", "mol", "json", "csv", "tsv"})
    cost = 3
    note = "Convert MDL MOL/SDF chemical structures to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("sdf", "mol", "json", "csv", "tsv")
        for target in ("sdf", "mol", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src in {"sdf", "mol"}:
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
        elif dst == "mol":
            if len(molecules) > 1:
                ctx.notes.append(
                    f"MOL stores a single molecule; wrote the first of {len(molecules)} records."
                )
            single = _write_sdf(molecules[:1])
            _write_text(target, single.rsplit("$$$$", 1)[0].rstrip() + "\n")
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


# -- Tripos MOL2 ---------------------------------------------------------

def _parse_mol2(text: str) -> list[dict[str, object]]:
    lines = text.splitlines()
    molecules: list[dict[str, object]] = []
    index = 0
    while index < len(lines):
        marker = lines[index].strip()
        if not marker:
            index += 1
            continue
        if marker.upper() != "@<TRIPOS>MOLECULE":
            raise ConversionFailed(f"expected @<TRIPOS>MOLECULE, got: {marker!r}")
        index += 1
        section: list[str] = []
        while index < len(lines) and not lines[index].strip().upper().startswith("@<TRIPOS>"):
            section.append(lines[index].strip())
            index += 1
        if not section or not section[0]:
            raise ConversionFailed("MOL2 molecule section has no name")
        title = section[0]
        counts = section[1].split() if len(section) > 1 else []
        try:
            atom_count = int(counts[0])
            bond_count = int(counts[1]) if len(counts) > 1 else 0
        except (ValueError, IndexError) as exc:
            raise ConversionFailed("MOL2 molecule section is missing atom/bond counts") from exc
        if atom_count <= 0 or atom_count > _MAX_ATOMS:
            raise ConversionFailed("MOL2 atom count out of range")
        if bond_count < 0:
            raise ConversionFailed("invalid MOL2 bond count")
        mol_type = section[2] if len(section) > 2 and section[2] else "SMALL"
        charge_type = section[3] if len(section) > 3 and section[3] else "NO_CHARGES"
        atoms: list[dict[str, object]] = []
        bonds: list[dict[str, object]] = []
        while index < len(lines):
            marker = lines[index].strip()
            if not marker:
                index += 1
                continue
            if not marker.upper().startswith("@<TRIPOS>"):
                raise ConversionFailed(f"unexpected MOL2 line: {marker!r}")
            section_name = marker[len("@<TRIPOS>"):].strip().upper()
            if section_name == "MOLECULE":
                break
            index += 1
            block: list[str] = []
            while index < len(lines) and not lines[index].strip().upper().startswith("@<TRIPOS>"):
                row = lines[index].strip()
                index += 1
                if row:
                    block.append(row)
            if section_name == "ATOM":
                for row in block:
                    parts = row.split()
                    if len(parts) < 6:
                        raise ConversionFailed(f"invalid MOL2 atom line: {row!r}")
                    try:
                        atom_id = int(parts[0])
                        x, y, z = float(parts[2]), float(parts[3]), float(parts[4])
                    except ValueError as exc:
                        raise ConversionFailed(f"invalid MOL2 atom fields: {row!r}") from exc
                    atom_type = parts[5]
                    element = re.split(r"[.\d]", atom_type, maxsplit=1)[0] or "C"
                    atom: dict[str, object] = {
                        "id": atom_id,
                        "name": parts[1],
                        "element": element,
                        "x": x,
                        "y": y,
                        "z": z,
                        "type": atom_type,
                    }
                    if len(parts) > 6:
                        try:
                            atom["subst_id"] = int(parts[6])
                        except ValueError:
                            pass
                    if len(parts) > 7 and parts[7]:
                        atom["subst_name"] = parts[7]
                    if len(parts) > 8:
                        try:
                            atom["charge"] = float(parts[8])
                        except ValueError:
                            pass
                    atoms.append(atom)
                    if len(atoms) > _MAX_ATOMS:
                        raise ConversionFailed("MOL2 atom limit exceeded")
            elif section_name == "BOND":
                for row in block:
                    parts = row.split()
                    if len(parts) < 4:
                        raise ConversionFailed(f"invalid MOL2 bond line: {row!r}")
                    try:
                        bond_id = int(parts[0])
                        first = int(parts[1])
                        second = int(parts[2])
                    except ValueError as exc:
                        raise ConversionFailed(f"invalid MOL2 bond fields: {row!r}") from exc
                    order_text = parts[3]
                    order: object = int(order_text) if order_text.isdigit() else order_text
                    bonds.append({"id": bond_id, "a": first, "b": second, "order": order})
        if len(atoms) != atom_count:
            raise ConversionFailed("MOL2 atom count does not match the ATOM section")
        if len(bonds) != bond_count:
            raise ConversionFailed("MOL2 bond count does not match the BOND section")
        for bond in bonds:
            if not (1 <= int(bond["a"]) <= len(atoms) and 1 <= int(bond["b"]) <= len(atoms)):
                raise ConversionFailed("MOL2 bond atom index out of range")
        molecules.append(
            {
                "title": title,
                "mol_type": mol_type,
                "charge_type": charge_type,
                "atoms": atoms,
                "bonds": bonds,
            }
        )
        if len(molecules) > _MAX_RECORDS:
            raise ConversionFailed("MOL2 molecule limit exceeded")
    if not molecules:
        raise ConversionFailed("no MOL2 molecules found")
    return molecules


def _mol2_molecules(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("molecules"), list):
            value = value["molecules"]
        elif "atoms" in value:
            value = [value]
        else:
            raise ConversionFailed("MOL2 JSON needs a molecule object or a list of molecules")
    if not isinstance(value, list):
        raise ConversionFailed("MOL2 JSON must be a list of molecules")
    molecules: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("MOL2 molecule must be an object")
        raw_atoms = item.get("atoms")
        if not isinstance(raw_atoms, list) or not raw_atoms:
            raise ConversionFailed("MOL2 molecule requires a non-empty atoms list")
        atoms: list[dict[str, object]] = []
        for atom_index, raw in enumerate(raw_atoms, start=1):
            if not isinstance(raw, dict):
                raise ConversionFailed("MOL2 atom must be an object")
            atom_type = _stringify(raw.get("type", "")).strip()
            element = _stringify(raw.get("element", "")).strip()
            if not element and atom_type:
                element = re.split(r"[.\d]", atom_type, maxsplit=1)[0]
            if not element or len(element) > 3:
                raise ConversionFailed(f"invalid MOL2 element symbol: {element!r}")
            try:
                x = float(raw.get("x", 0.0))
                y = float(raw.get("y", 0.0))
                z = float(raw.get("z", 0.0))
                atom_id = int(raw.get("id", atom_index))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("MOL2 atom coordinates must be numeric") from exc
            atom: dict[str, object] = {
                "id": atom_id,
                "name": _stringify(raw.get("name", "")).strip() or f"{element}{atom_id}",
                "element": element,
                "x": x,
                "y": y,
                "z": z,
                "type": atom_type or element,
            }
            if raw.get("subst_id") not in (None, ""):
                try:
                    atom["subst_id"] = int(raw["subst_id"])  # type: ignore[arg-type]
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("MOL2 subst_id must be an integer") from exc
            if raw.get("subst_name") not in (None, ""):
                atom["subst_name"] = _stringify(raw["subst_name"]).strip()
            if raw.get("charge") not in (None, ""):
                try:
                    atom["charge"] = float(raw["charge"])  # type: ignore[arg-type]
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("MOL2 charge must be numeric") from exc
            atoms.append(atom)
        raw_bonds = item.get("bonds", [])
        if raw_bonds is None:
            raw_bonds = []
        if not isinstance(raw_bonds, list):
            raise ConversionFailed("MOL2 bonds must be a list")
        bonds: list[dict[str, object]] = []
        for bond_index, raw in enumerate(raw_bonds, start=1):
            if not isinstance(raw, dict):
                raise ConversionFailed("MOL2 bond must be an object")
            try:
                bond_id = int(raw.get("id", bond_index))
                first = int(raw.get("a", 0))
                second = int(raw.get("b", 0))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("MOL2 bond fields must be integers") from exc
            if not (1 <= first <= len(atoms) and 1 <= second <= len(atoms)):
                raise ConversionFailed("MOL2 bond atom index out of range")
            raw_order = raw.get("order", 1)
            order: object = int(raw_order) if str(raw_order).isdigit() else str(raw_order)
            bonds.append({"id": bond_id, "a": first, "b": second, "order": order})
        molecules.append(
            {
                "title": _stringify(item.get("title", "")).strip() or "MOL",
                "mol_type": _stringify(item.get("mol_type", "")).strip() or "SMALL",
                "charge_type": _stringify(item.get("charge_type", "")).strip() or "NO_CHARGES",
                "atoms": atoms,
                "bonds": bonds,
            }
        )
    if not molecules:
        raise ConversionFailed("no MOL2 molecules to write")
    return molecules


def _mol2_to_rows(molecules: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for record, molecule in enumerate(molecules, start=1):
        title = molecule.get("title", "")
        atoms = molecule.get("atoms", [])
        if isinstance(atoms, list):
            for atom in atoms:
                if isinstance(atom, dict):
                    rows.append(
                        {
                            "record": record,
                            "title": title,
                            "kind": "atom",
                            "a": atom.get("element", ""),
                            "b": atom.get("x", ""),
                            "c": atom.get("y", ""),
                            "d": atom.get("z", ""),
                            "id": atom.get("id", ""),
                            "name": atom.get("name", ""),
                            "type": atom.get("type", ""),
                            "subst_id": atom.get("subst_id", ""),
                            "subst_name": atom.get("subst_name", ""),
                            "charge": atom.get("charge", ""),
                        }
                    )
        bonds = molecule.get("bonds", [])
        if isinstance(bonds, list):
            for bond in bonds:
                if isinstance(bond, dict):
                    rows.append(
                        {
                            "record": record,
                            "title": title,
                            "kind": "bond",
                            "a": bond.get("a", ""),
                            "b": bond.get("b", ""),
                            "c": bond.get("order", ""),
                            "d": "",
                            "id": bond.get("id", ""),
                            "name": "",
                            "type": "",
                            "subst_id": "",
                            "subst_name": "",
                            "charge": "",
                        }
                    )
    return rows


def _mol2_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        key = _stringify(row.get("record", "1")).strip() or "1"
        if key not in grouped:
            grouped[key] = {
                "title": _stringify(row.get("title", "")).strip() or "MOL",
                "mol_type": "SMALL",
                "charge_type": "NO_CHARGES",
                "atoms": [],
                "bonds": [],
            }
            order.append(key)
        molecule = grouped[key]
        kind = _stringify(row.get("kind", "")).strip().lower()
        if kind == "atom":
            atoms = molecule["atoms"]
            if isinstance(atoms, list):
                element = _stringify(row.get("element", row.get("a", ""))).strip()
                atom: dict[str, object] = {
                    "id": _stringify(row.get("id", "")).strip() or len(atoms) + 1,
                    "name": _stringify(row.get("name", "")).strip(),
                    "element": element,
                    "x": _stringify(row.get("x", row.get("b", ""))).strip(),
                    "y": _stringify(row.get("y", row.get("c", ""))).strip(),
                    "z": _stringify(row.get("z", row.get("d", ""))).strip(),
                    "type": _stringify(row.get("type", "")).strip(),
                }
                if _stringify(row.get("subst_id", "")).strip():
                    atom["subst_id"] = _stringify(row.get("subst_id", "")).strip()
                if _stringify(row.get("subst_name", "")).strip():
                    atom["subst_name"] = _stringify(row.get("subst_name", "")).strip()
                if _stringify(row.get("charge", "")).strip():
                    atom["charge"] = _stringify(row.get("charge", "")).strip()
                atoms.append(atom)
        elif kind == "bond":
            bonds = molecule["bonds"]
            if isinstance(bonds, list):
                bonds.append(
                    {
                        "id": _stringify(row.get("id", "")).strip() or len(bonds) + 1,
                        "a": _stringify(row.get("a", "")).strip(),
                        "b": _stringify(row.get("b", "")).strip(),
                        "order": _stringify(row.get("order", row.get("c", ""))).strip() or "1",
                    }
                )
        elif kind:
            raise ConversionFailed(f"unknown MOL2 row kind: {kind!r}")
    if not order:
        raise ConversionFailed("no MOL2 rows found")
    return _mol2_molecules([grouped[key] for key in order])


def _write_mol2(molecules: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for molecule in molecules:
        atoms = molecule.get("atoms", [])
        bonds = molecule.get("bonds", [])
        if not isinstance(atoms, list) or not atoms:
            raise ConversionFailed("MOL2 molecule has no atoms")
        if not isinstance(bonds, list):
            raise ConversionFailed("MOL2 bonds must be a list")
        lines.append("@<TRIPOS>MOLECULE")
        lines.append(str(molecule.get("title", "") or "MOL"))
        lines.append(f"{len(atoms)} {len(bonds)} 0 0 0")
        lines.append(str(molecule.get("mol_type", "") or "SMALL"))
        lines.append(str(molecule.get("charge_type", "") or "NO_CHARGES"))
        lines.append("")
        lines.append("@<TRIPOS>ATOM")
        for atom_index, atom in enumerate(atoms, start=1):
            if not isinstance(atom, dict):
                raise ConversionFailed("MOL2 atom must be an object")
            element = _stringify(atom.get("element", "")).strip() or "C"
            atom_type = _stringify(atom.get("type", "")).strip() or element
            try:
                atom_id = int(atom.get("id", atom_index))
                x = float(atom.get("x", 0.0))
                y = float(atom.get("y", 0.0))
                z = float(atom.get("z", 0.0))
                subst_id = int(atom.get("subst_id", 1) or 1)
                charge = float(atom.get("charge", 0.0) or 0.0)
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("MOL2 atom numeric fields must be valid") from exc
            name = _stringify(atom.get("name", "")).strip() or f"{element}{atom_id}"
            subst_name = _stringify(atom.get("subst_name", "")).strip() or "MOL"
            lines.append(
                f"{atom_id:7d} {name:<8s} {x:10.4f} {y:10.4f} {z:10.4f} "
                f"{atom_type:<6s} {subst_id:4d} {subst_name:<8s} {charge:8.4f}"
            )
        lines.append("@<TRIPOS>BOND")
        for bond_index, bond in enumerate(bonds, start=1):
            if not isinstance(bond, dict):
                raise ConversionFailed("MOL2 bond must be an object")
            try:
                bond_id = int(bond.get("id", bond_index))
                first = int(bond.get("a", 0))
                second = int(bond.get("b", 0))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("MOL2 bond fields must be integers") from exc
            lines.append(f"{bond_id:6d} {first:5d} {second:5d} {bond.get('order', 1)}")
        lines.append("")
    if not lines:
        raise ConversionFailed("no MOL2 molecules to write")
    return "\n".join(lines).rstrip() + "\n"


class Mol2Converter(Converter):
    name = "mol2-convert"
    sources = frozenset({"mol2", "json", "csv", "tsv"})
    targets = frozenset({"mol2", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Tripos MOL2 molecules to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("mol2", "json", "csv", "tsv")
        for target in ("mol2", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "mol2":
            molecules = _parse_mol2(_read_text(source))
        elif src == "json":
            try:
                molecules = _mol2_molecules(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            molecules = _mol2_from_rows(rows)
        if dst == "mol2":
            _write_text(target, _write_mol2(molecules))
        elif dst == "json":
            _write_text(target, json.dumps(molecules, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_mol2_to_rows(molecules), "\t" if dst == "tsv" else ","))


# -- CML (Chemical Markup Language) --------------------------------------

def _cml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _cml_bond_order(value: object) -> int:
    if value is None or not str(value).strip():
        return 1
    text = str(value).strip()
    mapping = {
        "s": "1", "single": "1", "d": "2", "double": "2",
        "t": "3", "triple": "3", "a": "4", "aromatic": "4",
    }
    text = mapping.get(text.lower(), text)
    try:
        order = int(text)
    except ValueError as exc:
        raise ConversionFailed(f"invalid CML bond order: {value!r}") from exc
    if order < 1:
        raise ConversionFailed("CML bond order must be positive")
    return order


def _parse_cml(text: str) -> list[dict[str, object]]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid CML XML: {exc}") from exc
    root_name = _cml_local(root.tag).lower()
    if root_name == "molecule":
        molecule_elements = [root]
    elif root_name == "cml":
        molecule_elements = [
            child for child in root if _cml_local(child.tag).lower() == "molecule"
        ]
    else:
        raise ConversionFailed("CML XML root must be molecule or cml")
    molecules: list[dict[str, object]] = []
    for element in molecule_elements:
        title = element.get("title", "")
        if not title:
            for child in element:
                if _cml_local(child.tag).lower() == "title" and child.text:
                    title = child.text.strip()
                    break
        atoms: list[dict[str, object]] = []
        atom_ids: dict[str, int] = {}
        bonds: list[dict[str, object]] = []
        for child in element:
            name = _cml_local(child.tag).lower()
            if name == "atomarray":
                for atom_el in child:
                    if _cml_local(atom_el.tag).lower() != "atom":
                        continue
                    element_type = atom_el.get("elementType", "").strip()
                    if not element_type:
                        raise ConversionFailed("CML atom is missing elementType")
                    try:
                        x = float(atom_el.get("x3", atom_el.get("x2", "0")) or 0.0)
                        y = float(atom_el.get("y3", atom_el.get("y2", "0")) or 0.0)
                        z = float(atom_el.get("z3", "0") or 0.0)
                    except ValueError as exc:
                        raise ConversionFailed("CML atom coordinates must be numeric") from exc
                    index = len(atoms) + 1
                    atom_id = atom_el.get("id", "")
                    if atom_id:
                        if atom_id in atom_ids:
                            raise ConversionFailed(f"duplicate CML atom id: {atom_id!r}")
                        atom_ids[atom_id] = index
                    atoms.append({"element": element_type, "x": x, "y": y, "z": z})
                    if len(atoms) > _MAX_ATOMS:
                        raise ConversionFailed("CML atom limit exceeded")
            elif name == "bondarray":
                for bond_el in child:
                    if _cml_local(bond_el.tag).lower() != "bond":
                        continue
                    refs = bond_el.get(
                        "atomRefs2", bond_el.get("atomRefs", "")
                    ).split()
                    if len(refs) != 2:
                        raise ConversionFailed("CML bond needs two atom references")
                    try:
                        first, second = atom_ids[refs[0]], atom_ids[refs[1]]
                    except KeyError as exc:
                        raise ConversionFailed(
                            f"unknown CML atom reference: {exc.args[0]!r}"
                        ) from exc
                    bonds.append(
                        {
                            "a": first,
                            "b": second,
                            "order": _cml_bond_order(bond_el.get("order")),
                        }
                    )
        if not atoms:
            raise ConversionFailed("CML molecule has no atoms")
        molecules.append(
            _normalize_molecule({"title": title, "atoms": atoms, "bonds": bonds})
        )
        if len(molecules) > _MAX_RECORDS:
            raise ConversionFailed("CML molecule limit exceeded")
    if not molecules:
        raise ConversionFailed("no CML molecules found")
    return molecules


def _write_cml(molecules: list[dict[str, object]]) -> str:
    import xml.etree.ElementTree as ET

    if not molecules:
        raise ConversionFailed("no CML molecules to write")
    root = ET.Element("cml", {"xmlns": "http://www.xml-cml.org/schema"})
    for molecule in molecules:
        if not isinstance(molecule, dict):
            raise ConversionFailed("CML molecule must be an object")
        mol_el = ET.SubElement(
            root, "molecule", {"title": _stringify(molecule.get("title", ""))}
        )
        atom_array = ET.SubElement(mol_el, "atomArray")
        atoms = molecule.get("atoms", [])
        if not isinstance(atoms, list) or not atoms:
            raise ConversionFailed("CML molecule has no atoms")
        atom_ids: list[str] = []
        for index, atom in enumerate(atoms, start=1):
            if not isinstance(atom, dict):
                raise ConversionFailed("CML atom must be an object")
            atom_id = f"a{index}"
            atom_ids.append(atom_id)
            element = _stringify(atom.get("element", "")).strip()
            if not element:
                raise ConversionFailed("CML atom needs an element symbol")
            try:
                x = float(atom.get("x", 0.0))
                y = float(atom.get("y", 0.0))
                z = float(atom.get("z", 0.0))
            except (ValueError, TypeError) as exc:
                raise ConversionFailed("CML atom coordinates must be numeric") from exc
            ET.SubElement(
                atom_array,
                "atom",
                {
                    "id": atom_id,
                    "elementType": element,
                    "x3": repr(x),
                    "y3": repr(y),
                    "z3": repr(z),
                },
            )
        bonds = molecule.get("bonds", [])
        if bonds is None:
            bonds = []
        if not isinstance(bonds, list):
            raise ConversionFailed("CML bonds must be a list")
        if bonds:
            bond_array = ET.SubElement(mol_el, "bondArray")
            for bond in bonds:
                if not isinstance(bond, dict):
                    raise ConversionFailed("CML bond must be an object")
                try:
                    first = int(bond.get("a", 0))
                    second = int(bond.get("b", 0))
                    order = int(bond.get("order", 1))
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("CML bond fields must be integers") from exc
                if not (1 <= first <= len(atom_ids) and 1 <= second <= len(atom_ids)):
                    raise ConversionFailed("CML bond atom index out of range")
                if order < 1:
                    raise ConversionFailed("CML bond order must be positive")
                ET.SubElement(
                    bond_array,
                    "bond",
                    {
                        "atomRefs2": f"{atom_ids[first - 1]} {atom_ids[second - 1]}",
                        "order": str(order),
                    },
                )
    try:
        ET.indent(root, space="  ")
    except AttributeError:  # pragma: no cover - Python < 3.9
        pass
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + ET.tostring(root, encoding="unicode")
        + "\n"
    )


class CmlConverter(Converter):
    name = "cml-convert"
    sources = frozenset({"cml", "json", "csv", "tsv", "xyz"})
    targets = frozenset({"cml", "json", "csv", "tsv", "xyz"})
    cost = 3
    note = "Convert Chemical Markup Language molecules to/from JSON, CSV, TSV and XYZ"
    pairs = frozenset(
        (source, target)
        for source in ("cml", "json", "csv", "tsv")
        for target in ("cml", "json", "csv", "tsv")
        if source != target
    ) | {("cml", "xyz"), ("xyz", "cml")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "cml":
            molecules = _parse_cml(_read_text(source))
        elif src == "xyz":
            molecules = _parse_xyz(_read_text(source))
        elif src == "json":
            try:
                molecules = _molecules_from_data(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            molecules = _molecules_from_rows(rows)
        if dst == "cml":
            _write_text(target, _write_cml(molecules))
        elif dst == "xyz":
            _write_text(target, _write_xyz(molecules))
        elif dst == "json":
            _write_text(target, json.dumps(molecules, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_molecules_to_rows(molecules), "\t" if dst == "tsv" else ","))


# -- SMILES --------------------------------------------------------------

_SMILES_CHARS = re.compile(r"^[A-Za-z0-9@+\-\[\]\(\)=#$:/\\.%*]+$")


def _validate_smiles(smiles: str) -> None:
    if not smiles or not _SMILES_CHARS.fullmatch(smiles):
        raise ConversionFailed(f"invalid SMILES string: {smiles!r}")
    parens = 0
    brackets = 0
    for char in smiles:
        if char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
            if parens < 0:
                raise ConversionFailed(f"unbalanced parentheses in SMILES: {smiles!r}")
        elif char == "[":
            brackets += 1
        elif char == "]":
            brackets -= 1
            if brackets < 0:
                raise ConversionFailed(f"unbalanced brackets in SMILES: {smiles!r}")
    if parens or brackets:
        raise ConversionFailed(f"unbalanced SMILES string: {smiles!r}")


def _parse_smiles(text: str) -> dict[str, object]:
    molecules: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s+", line)
        smiles = parts[0]
        name = " ".join(parts[1:]) if len(parts) > 1 else ""
        _validate_smiles(smiles)
        molecules.append({"smiles": smiles, "name": name})
        if len(molecules) > _MAX_RECORDS:
            raise ConversionFailed("SMILES molecule limit exceeded")
    if not molecules:
        raise ConversionFailed("no SMILES strings found")
    return {"molecules": molecules}


def _smiles_document(value: object) -> dict[str, object]:
    if isinstance(value, dict) and isinstance(value.get("molecules"), list):
        raw = value["molecules"]
    elif isinstance(value, list):
        raw = value
    else:
        raise ConversionFailed("SMILES JSON must be an object with molecules or a list")
    molecules: list[dict[str, object]] = []
    for item in raw:
        if isinstance(item, str):
            smiles, name = item, ""
        elif isinstance(item, dict):
            smiles = str(item.get("smiles", "")).strip()
            name = _stringify(item.get("name", ""))
        else:
            raise ConversionFailed("SMILES molecule must be a string or an object")
        _validate_smiles(smiles)
        molecules.append({"smiles": smiles, "name": name})
    if not molecules:
        raise ConversionFailed("no SMILES molecules to write")
    return {"molecules": molecules}


def _smiles_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    return _smiles_document(
        [
            {"smiles": row.get("smiles", ""), "name": row.get("name", "")}
            for row in rows
        ]
    )


def _write_smiles(doc: dict[str, object]) -> str:
    lines: list[str] = []
    for item in doc["molecules"]:
        if item["name"]:
            lines.append(f"{item['smiles']}\t{item['name']}")
        else:
            lines.append(str(item["smiles"]))
    if not lines:
        raise ConversionFailed("no SMILES molecules to write")
    return "\n".join(lines) + "\n"


class SmilesConverter(Converter):
    name = "smiles-convert"
    sources = frozenset({"smiles", "json", "csv", "tsv"})
    targets = frozenset({"smiles", "json", "csv", "tsv"})
    cost = 3
    note = "Convert SMILES molecular strings to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("smiles", "json", "csv", "tsv")
        for target in ("smiles", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "smiles":
            doc = _parse_smiles(_read_text(source))
        elif src == "json":
            try:
                doc = _smiles_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            doc = _smiles_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "smiles":
            _write_text(target, _write_smiles(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(doc["molecules"], "\t" if dst == "tsv" else ","))


# -- AutoDock PDBQT ------------------------------------------------------

def _parse_pdbqt(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not (line.startswith("ATOM  ") or line.startswith("HETATM")):
            continue
        if len(line) < 54:
            raise ConversionFailed(f"truncated PDBQT atom record: {line!r}")
        record = line[0:6].strip()
        try:
            serial = int(line[6:11].strip() or "0")
            res_seq = int(line[22:26].strip() or "0")
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
            occupancy = float(line[54:60]) if len(line) >= 60 and line[54:60].strip() else 1.0
            bfactor = float(line[60:66]) if len(line) >= 66 and line[60:66].strip() else 0.0
        except ValueError as exc:
            raise ConversionFailed(f"invalid PDBQT numeric field: {line!r}") from exc
        tail = line[66:].split()
        charge = 0.0
        atom_type = ""
        if len(tail) >= 2:
            try:
                charge = float(tail[0])
            except ValueError:
                charge = 0.0
            atom_type = tail[-1]
        elif len(tail) == 1:
            atom_type = tail[0]
        atom = line[12:16].strip()
        if not atom_type:
            letters = "".join(char for char in atom if char.isalpha())
            atom_type = letters[:1].upper() if letters else "C"
        rows.append({
            "record": record,
            "serial": serial,
            "atom": atom,
            "residue": line[17:20].strip() or "UNK",
            "chain": line[21:22].strip(),
            "res_seq": res_seq,
            "x": x,
            "y": y,
            "z": z,
            "occupancy": occupancy,
            "bfactor": bfactor,
            "charge": charge,
            "atom_type": atom_type,
        })
        if len(rows) > _MAX_ATOMS:
            raise ConversionFailed("PDBQT atom limit exceeded")
    if not rows:
        raise ConversionFailed("no PDBQT atom records found")
    return rows


def _pdbqt_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_rows(value) if isinstance(value, (list, dict)) else []
    if isinstance(value, dict):
        raw_rows = _as_rows(value.get("atoms", [value]))
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        record = _stringify(item.get("record", "ATOM")).strip().upper() or "ATOM"
        if record not in {"ATOM", "HETATM"}:
            raise ConversionFailed(f"invalid PDBQT record type: {record!r}")
        atom = _stringify(item.get("atom", item.get("name", "C"))).strip()
        if not atom:
            raise ConversionFailed("PDBQT atom requires an atom name")
        residue = _stringify(item.get("residue", "UNK")).strip() or "UNK"
        chain = _stringify(item.get("chain", "")).strip()
        try:
            serial = int(item.get("serial", len(rows) + 1))
            res_seq = int(item.get("res_seq", 1))
            x = float(item.get("x", 0.0))
            y = float(item.get("y", 0.0))
            z = float(item.get("z", 0.0))
            occupancy = float(item.get("occupancy", 1.0) if item.get("occupancy") not in (None, "") else 1.0)
            bfactor = float(item.get("bfactor", 0.0) if item.get("bfactor") not in (None, "") else 0.0)
            charge = float(item.get("charge", 0.0) if item.get("charge") not in (None, "") else 0.0)
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("PDBQT numeric fields must be valid numbers") from exc
        atom_type = _stringify(item.get("atom_type", "")).strip()
        if not atom_type:
            letters = "".join(char for char in atom if char.isalpha())
            atom_type = letters[:1].upper() if letters else "C"
        rows.append({
            "record": record, "serial": serial, "atom": atom, "residue": residue,
            "chain": chain, "res_seq": res_seq, "x": x, "y": y, "z": z,
            "occupancy": occupancy, "bfactor": bfactor, "charge": charge,
            "atom_type": atom_type,
        })
    if not rows:
        raise ConversionFailed("no PDBQT atoms to write")
    return rows


def _write_pdbqt(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        record = str(row.get("record", "ATOM"))
        serial = int(row.get("serial", 0))
        atom = str(row.get("atom", "C"))
        residue = str(row.get("residue", "UNK"))
        chain = str(row.get("chain", "") or "")
        res_seq = int(row.get("res_seq", 1))
        x, y, z = float(row.get("x", 0.0)), float(row.get("y", 0.0)), float(row.get("z", 0.0))
        occupancy = float(row.get("occupancy", 1.0) if row.get("occupancy") not in (None, "") else 1.0)
        bfactor = float(row.get("bfactor", 0.0) if row.get("bfactor") not in (None, "") else 0.0)
        charge = float(row.get("charge", 0.0) if row.get("charge") not in (None, "") else 0.0)
        atom_type = str(row.get("atom_type", "C") or "C")
        lines.append(
            f"{record:<6s}{serial:5d} {atom:^4s} {residue:>3s} {chain[:1]:1s}{res_seq:4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{occupancy:6.2f}{bfactor:6.2f}    "
            f"{charge:6.3f} {atom_type:<2s}"
        )
    return "\n".join(lines) + "\n"


class PdbqtConverter(Converter):
    name = "pdbqt-convert"
    sources = frozenset({"pdbqt", "json", "csv", "tsv"})
    targets = frozenset({"pdbqt", "json", "csv", "tsv"})
    cost = 3
    note = "Convert AutoDock PDBQT ligand atom records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("pdbqt", "json", "csv", "tsv")
        for target in ("pdbqt", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pdbqt":
            rows = _parse_pdbqt(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            rows = _pdbqt_rows(value)
        else:
            rows = _pdbqt_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "pdbqt":
            _write_text(target, _write_pdbqt(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- GROMACS gro ---------------------------------------------------------

def _parse_gro(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if len(lines) < 3:
        raise ConversionFailed("GRO file needs a title, atom count and coordinates")
    try:
        count = int(lines[1].strip())
    except ValueError as exc:
        raise ConversionFailed("invalid GRO atom count") from exc
    atoms: list[dict[str, object]] = []
    for line in lines[2:2 + count]:
        if not line.strip():
            continue
        residue_id = line[:5].strip()
        residue = line[5:10].strip()
        atom = line[10:15].strip()
        serial = line[15:20].strip()
        tail = line[20:].split()
        if len(tail) < 3:
            raise ConversionFailed("truncated GRO atom line")
        try:
            coords = [float(value) for value in tail[:3]]
        except ValueError as exc:
            raise ConversionFailed(f"invalid GRO coordinate: {exc}") from exc
        atoms.append(
            {
                "residue_id": residue_id,
                "residue": residue,
                "atom": atom,
                "index": serial,
                "x": coords[0],
                "y": coords[1],
                "z": coords[2],
            }
        )
    return {"format": "gro", "title": lines[0].strip(), "atoms": atoms}


def _gro_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "gro", "title": "", "atoms": value}
    if not isinstance(value, dict):
        raise ConversionFailed("GRO document must be an object")
    atoms = value.get("atoms")
    if not isinstance(atoms, list):
        raise ConversionFailed("GRO document has no atoms array")
    normalized: list[dict[str, object]] = []
    for index, item in enumerate(atoms):
        if not isinstance(item, dict):
            continue
        try:
            normalized.append(
                {
                    "residue_id": str(item.get("residue_id", "1")),
                    "residue": str(item.get("residue", "UNK")),
                    "atom": str(item.get("atom", "C")),
                    "index": str(item.get("index", index + 1)),
                    "x": float(item.get("x", 0)),
                    "y": float(item.get("y", 0)),
                    "z": float(item.get("z", 0)),
                }
            )
        except (TypeError, ValueError) as exc:
            raise ConversionFailed(f"invalid GRO atom {index + 1}: {exc}") from exc
    return {"format": "gro", "title": str(value.get("title", "")), "atoms": normalized}


def _gro_rows(document: dict[str, object]) -> list[dict[str, object]]:
    atoms = document.get("atoms")
    assert isinstance(atoms, list)
    return [
        {
            "residue_id": atom["residue_id"], "residue": atom["residue"],
            "atom": atom["atom"], "index": atom["index"],
            "x": atom["x"], "y": atom["y"], "z": atom["z"],
        }
        for atom in atoms if isinstance(atom, dict)
    ]


def _gro_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    return _gro_document({"format": "gro", "title": "", "atoms": rows})


def _write_gro(document: dict[str, object]) -> str:
    normalized = _gro_document(document)
    atoms = normalized["atoms"]
    assert isinstance(atoms, list)
    lines = [str(normalized["title"]), f"{len(atoms):5d}"]
    for atom in atoms:
        assert isinstance(atom, dict)
        lines.append(
            f"{atom['residue_id']:>5s}{atom['residue']:<5s}{atom['atom']:>5s}"
            f"{atom['index']:>5s}{atom['x']:8.3f}{atom['y']:8.3f}{atom['z']:8.3f}"
        )
    lines.append("END")
    return "\n".join(lines) + "\n"


class GroConverter(Converter):
    name = "gro-convert"
    sources = frozenset({"gro", "json", "csv", "tsv"})
    targets = frozenset({"gro", "json", "csv", "tsv"})
    cost = 3
    note = "Convert GROMACS structure files to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("gro", "json", "csv", "tsv")
        for target in ("gro", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gro":
            document = _parse_gro(_read_text(source))
        elif src == "json":
            try:
                document = _gro_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _gro_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "gro":
            _write_text(target, _write_gro(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_gro_rows(document), "\t" if dst == "tsv" else ","))


# -- PQR ------------------------------------------------------------------

_PQR_FIELDS = ("serial", "atom", "residue", "chain", "residue_id", "x", "y", "z", "charge", "radius")


def _parse_pqr(text: str) -> dict[str, object]:
    rows: list[dict[str, object]] = []
    for line in text.splitlines():
        if not line.startswith(("ATOM", "HETATM")):
            continue
        tokens = line.split()
        if len(tokens) < 10:
            continue
        try:
            values = [float(value) for value in tokens[-5:]]
        except ValueError:
            continue
        rows.append(
            {
                "record": tokens[0],
                "serial": tokens[1],
                "atom": tokens[2],
                "residue": tokens[3],
                "chain": tokens[4],
                "residue_id": tokens[5],
                "x": values[0], "y": values[1], "z": values[2],
                "charge": values[3], "radius": values[4],
            }
        )
    if not rows:
        raise ConversionFailed("no PQR atom records found")
    return {"format": "pqr", "atoms": rows}


def _pqr_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "pqr", "atoms": value}
    if not isinstance(value, dict):
        raise ConversionFailed("PQR document must be an object")
    atoms = value.get("atoms")
    if not isinstance(atoms, list):
        raise ConversionFailed("PQR document has no atoms array")
    normalized: list[dict[str, object]] = []
    for index, item in enumerate(atoms):
        if not isinstance(item, dict):
            continue
        try:
            normalized.append(
                {
                    "record": str(item.get("record", "ATOM")),
                    "serial": str(item.get("serial", index + 1)),
                    "atom": str(item.get("atom", "C")),
                    "residue": str(item.get("residue", "UNK")),
                    "chain": str(item.get("chain", "A")),
                    "residue_id": str(item.get("residue_id", "1")),
                    "x": float(item.get("x", 0)), "y": float(item.get("y", 0)),
                    "z": float(item.get("z", 0)),
                    "charge": float(item.get("charge", 0)),
                    "radius": float(item.get("radius", 0)),
                }
            )
        except (TypeError, ValueError) as exc:
            raise ConversionFailed(f"invalid PQR atom {index + 1}: {exc}") from exc
    return {"format": "pqr", "atoms": normalized}


def _pqr_rows(document: dict[str, object]) -> list[dict[str, object]]:
    atoms = document.get("atoms")
    assert isinstance(atoms, list)
    return [
        {key: atom[key] for key in ("record", *_PQR_FIELDS) if key in atom}
        for atom in atoms if isinstance(atom, dict)
    ]


def _pqr_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    return _pqr_document({"format": "pqr", "atoms": rows})


def _write_pqr(document: dict[str, object]) -> str:
    atoms = document["atoms"]
    assert isinstance(atoms, list)
    lines = []
    for atom in atoms:
        assert isinstance(atom, dict)
        lines.append(
            f"{atom['record']:<6s}{atom['serial']:>5s} {atom['atom']:<4s}"
            f"{atom['residue']:>3s} {atom['chain']:1s}{atom['residue_id']:>4s}    "
            f"{atom['x']:8.3f}{atom['y']:8.3f}{atom['z']:8.3f}"
            f"{atom['charge']:8.4f}{atom['radius']:7.4f}"
        )
    lines.append("END")
    return "\n".join(lines) + "\n"


class PqrConverter(Converter):
    name = "pqr-convert"
    sources = frozenset({"pqr", "json", "csv", "tsv"})
    targets = frozenset({"pqr", "json", "csv", "tsv"})
    cost = 3
    note = "Convert PQR atom charge/radius records to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("pqr", "json", "csv", "tsv")
        for target in ("pqr", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pqr":
            document = _parse_pqr(_read_text(source))
        elif src == "json":
            try:
                document = _pqr_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _pqr_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "pqr":
            _write_text(target, _write_pqr(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_pqr_rows(document), "\t" if dst == "tsv" else ","))


# -- Gaussian input (GJF) --------------------------------------------------

def _is_int_token(token: str) -> bool:
    try:
        int(float(token))
        return True
    except ValueError:
        return False


def _parse_gjf(text: str) -> dict[str, object]:
    """Parse a Gaussian input file: route section, title, charge/multiplicity and atoms."""
    lines = text.splitlines()
    document: dict[str, object] = {
        "format": "gjf", "route": [], "title": "", "charge": 0, "multiplicity": 1, "atoms": [],
    }
    index = 0
    # Skip leading blank lines.
    while index < len(lines) and not lines[index].strip():
        index += 1
    # Route section starts with # and may span continuation lines until blank.
    if index < len(lines) and lines[index].lstrip().startswith("#"):
        while index < len(lines) and lines[index].strip():
            # A charge/multiplicity line ends the route section even if the
            # author omitted the customary blank separator line.
            fields = lines[index].split()
            if len(fields) <= 2 and all(_is_int_token(token) for token in fields):
                break
            document["route"].append(lines[index].strip())  # type: ignore[union-attr]
            index += 1
        while index < len(lines) and not lines[index].strip():
            index += 1
    if index < len(lines):
        document["title"] = lines[index].strip()
        index += 1
    if index < len(lines):
        parts = lines[index].split()
        if parts:
            try:
                document["charge"] = int(float(parts[0]))
                if len(parts) > 1:
                    document["multiplicity"] = int(float(parts[1]))
            except ValueError:
                pass
        index += 1
    atoms: list[dict[str, object]] = []
    for line in lines[index:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            continue
        atoms.append({"element": parts[0], "x": x, "y": y, "z": z})
    document["atoms"] = atoms
    return document


def _write_gjf(document: dict[str, object]) -> str:
    lines: list[str] = []
    route = document.get("route", [])
    assert isinstance(route, list)
    if route:
        lines.append(route[0] if str(route[0]).lstrip().startswith("#") else "# " + str(route[0]))
        lines.extend(str(item) for item in route[1:])
        lines.append("")
    lines.append(str(document.get("title", "")))
    lines.append(f"{document.get('charge', 0)} {document.get('multiplicity', 1)}")
    atoms = document.get("atoms", [])
    assert isinstance(atoms, list)
    for atom in atoms:
        assert isinstance(atom, dict)
        lines.append(
            f"{atom.get('element','')} {atom.get('x',0):.6f} {atom.get('y',0):.6f} {atom.get('z',0):.6f}"
        )
    return "\n".join(lines) + "\n"


class GjfConverter(Converter):
    name = "gjf-convert"
    sources = frozenset({"gjf", "json", "xyz"})
    targets = frozenset({"gjf", "json", "xyz", "txt"})
    cost = 3
    note = "Convert Gaussian GJF inputs to/from JSON and XYZ coordinates"
    pairs = frozenset(
        (source, target)
        for source in ("gjf", "json", "xyz")
        for target in ("gjf", "json", "xyz", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gjf":
            document = _parse_gjf(_read_text(source))
        elif src == "json":
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            molecules = _parse_xyz(_read_text(source))
            first = molecules[0] if molecules else {"title": "", "atoms": []}
            atoms = first.get("atoms", [])
            assert isinstance(atoms, list)
            document = {
                "format": "gjf", "route": [], "title": first.get("title", ""),
                "charge": 0, "multiplicity": 1, "atoms": atoms,
            }
        if dst == "gjf":
            _write_text(target, _write_gjf(document))
        elif dst == "xyz":
            atoms = document.get("atoms", [])
            assert isinstance(atoms, list)
            _write_text(target, _write_xyz([{"title": document.get("title", ""), "atoms": atoms}]))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            atoms = document.get("atoms", [])
            assert isinstance(atoms, list)
            _write_text(target, "\n".join(f"{a.get('element','')} {a.get('x',0)} {a.get('y',0)} {a.get('z',0)}" for a in atoms if isinstance(a, dict)) + "\n")


def _parse_inchi(text: str) -> dict[str, object]:
    value = text.strip()
    if not value.startswith("InChI="):
        raise ConversionFailed("invalid InChI: missing InChI= prefix")
    parts = value[6:].split("/")
    version = parts[0]
    if not re.fullmatch(r"1[SFT]?", version):
        raise ConversionFailed(f"unsupported InChI version: {version}")
    if len(parts) < 2 or not re.fullmatch(r"[A-Za-z0-9.*]+", parts[1]):
        raise ConversionFailed("invalid InChI: missing molecular formula")
    formula = parts[1]
    layers: list[dict[str, str]] = []
    for segment in parts[2:]:
        match = re.match(r"^([a-z]+)(.*)$", segment)
        if not match:
            raise ConversionFailed(f"invalid InChI layer: {segment}")
        layers.append({"prefix": match.group(1), "value": match.group(2)})
    rows = [{"layer": "formula", "prefix": "", "value": formula}]
    rows.extend({"layer": item["prefix"], "prefix": item["prefix"], "value": item["value"]} for item in layers)
    return {
        "format": "inchi",
        "version": version,
        "formula": formula,
        "layers": layers,
        "rows": rows,
        "inchi": value,
    }


class InchiConverter(Converter):
    name = "inchi-convert"
    sources = frozenset({"inchi"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Parse InChI identifiers into molecular formula and layer reports (input only)"
    pairs = frozenset(("inchi", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_inchi(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="InChI")


def _parse_inchikey(text: str) -> dict[str, object]:
    key = text.strip()
    if not re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[NS]", key):
        raise ConversionFailed("invalid InChIKey: expected 14-10-1 uppercase blocks")
    first, second, flag = key.split("-")
    rows = [
        {"block": "connectivity", "value": first},
        {"block": "stereochemistry", "value": second},
        {"block": "flag", "value": flag},
    ]
    return {
        "format": "inchikey",
        "key": key,
        "connectivity": first,
        "stereochemistry": second,
        "flag": flag,
        "rows": rows,
    }


class InchikeyConverter(Converter):
    name = "inchikey-convert"
    sources = frozenset({"inchikey"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Parse InChIKey hashes into connectivity/stereochemistry blocks (input only)"
    pairs = frozenset(("inchikey", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_inchikey(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="InChIKey")


register(InchikeyConverter())
register(InchiConverter())
register(GroConverter())
register(PqrConverter())
register(SdfConverter())
register(XyzConverter())
register(Mol2Converter())
register(CmlConverter())
register(SmilesConverter())
register(PdbqtConverter())
register(GjfConverter())


# ---------------------------------------------------------------------------
# Round 17: VASP POSCAR structure files
# ---------------------------------------------------------------------------

def _poscar_floats(line: str) -> list[float] | None:
    tokens = line.split()
    if not tokens:
        return None
    values: list[float] = []
    for token in tokens:
        try:
            values.append(float(token))
        except ValueError:
            return None
    return values


def _parse_poscar(text: str) -> dict[str, object]:
    lines = [line for line in text.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if len(lines) < 7:
        raise ConversionFailed("truncated VASP POSCAR file")
    comment = lines[0].strip()
    scale_values = _poscar_floats(lines[1])
    if not scale_values or len(scale_values) != 1:
        raise ConversionFailed("invalid POSCAR scale factor line")
    scale = scale_values[0]
    lattice_lines = _poscar_floats(lines[2])
    document: dict[str, object] = {"comment": comment, "scale": scale}
    if lattice_lines and len(lattice_lines) == 3:
        lattice: list[list[float]] = [lattice_lines]
        for offset in (3, 4):
            values = _poscar_floats(lines[offset])
            if not values or len(values) != 3:
                raise ConversionFailed("invalid POSCAR lattice vector line")
            lattice.append(values)
        document["lattice"] = lattice
        document["coordinate_system"] = "vectors"
        cursor = 5
    elif lattice_lines and len(lattice_lines) == 6:
        document["cell"] = dict(zip(("a", "b", "c", "alpha", "beta", "gamma"), lattice_lines))
        document["coordinate_system"] = "parameters"
        cursor = 3
    else:
        raise ConversionFailed("invalid POSCAR lattice block")
    species: list[str] = []
    counts: list[int] = []
    first_values = _poscar_floats(lines[cursor])
    if first_values is None:
        species = [token for token in lines[cursor].split() if re.fullmatch(r"[A-Z][a-z]?", token)]
        cursor += 1
    count_values = _poscar_floats(lines[cursor])
    if not count_values:
        raise ConversionFailed("invalid POSCAR species counts line")
    counts = [int(value) for value in count_values]
    if species and len(species) != len(counts):
        species = species[:len(counts)]
    cursor += 1
    selective = False
    if lines[cursor].strip().lower().startswith("s"):
        selective = True
        cursor += 1
    mode = "direct"
    mode_line = lines[cursor].strip().lower()
    if mode_line.startswith(("d", "f")):
        mode = "direct"
    elif mode_line.startswith("c") or mode_line.startswith("k"):
        mode = "cartesian"
    else:
        raise ConversionFailed("invalid POSCAR coordinate mode line")
    cursor += 1
    atoms: list[dict[str, object]] = []
    total = sum(counts)
    for atom_index in range(total):
        if cursor + atom_index >= len(lines):
            break
        coords: list[float] = []
        flags: list[str] = []
        for token in lines[cursor + atom_index].split():
            try:
                coords.append(float(token))
            except ValueError:
                flags.append(token)
        if len(coords) < 3:
            continue
        species_name = species[atom_index] if atom_index < len(species) else ""
        atom: dict[str, object] = {
            "species": species_name,
            "x": coords[0],
            "y": coords[1],
            "z": coords[2],
        }
        if selective:
            atom["flags"] = "".join(flag.upper() for flag in flags[:3]) or "TTT"
        atoms.append(atom)
    if not atoms:
        raise ConversionFailed("no POSCAR atomic positions found")
    document["species"] = species
    document["counts"] = counts
    document["selective_dynamics"] = selective
    document["coordinates"] = mode
    document["atoms"] = atoms
    return document


class PoscarConverter(Converter):
    name = "poscar-convert"
    sources = frozenset({"poscar"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect VASP POSCAR/CONTCAR crystal structures as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("poscar", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_poscar(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("atoms",), title="VASP POSCAR")


register(PoscarConverter())
