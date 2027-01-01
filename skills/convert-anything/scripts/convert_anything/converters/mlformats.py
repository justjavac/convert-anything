"""Machine-learning dataset formats: ARFF (Weka) and LIBSVM.

ARFF keeps its relation name, attribute declarations and data rows; LIBSVM
uses sparse ``label index:value ...`` lines. Both convert to/from JSON, CSV
and TSV so datasets can flow through the graph. All directions are declared
explicitly via ``pairs``. Standard library only.
"""

from __future__ import annotations

import ast
import io
import json
import re
import struct
import sys
import zipfile
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_ROWS = 500_000

_ARFF_ATTRIBUTE = re.compile(
    r"^@ATTRIBUTE\s+(?P<name>[^\s]+)\s+(?P<type>.+)$", re.IGNORECASE
)
_LIBSVM_PAIR = re.compile(r"^(\d+):([\-+0-9.eE]+)$")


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


def _as_rows(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("data", "rows", "records", "features"):
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


# -- ARFF ----------------------------------------------------------------

def _split_arff(line: str) -> list[str]:
    """Split a CSV-like ARFF data line, honouring quoted/comma values."""
    import csv
    import io

    return next(csv.reader(io.StringIO(line), delimiter=",", quotechar="'"), [])


def _parse_arff(text: str) -> dict[str, object]:
    relation = "relation"
    attributes: list[dict[str, str]] = []
    rows: list[dict[str, object]] = []
    in_data = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("%"):
            continue
        if line.upper().startswith("@RELATION"):
            relation = line.split(None, 1)[1].strip() if len(line.split(None, 1)) > 1 else relation
            continue
        if line.upper().startswith("@ATTRIBUTE"):
            match = _ARFF_ATTRIBUTE.match(line)
            if match:
                attributes.append({"name": match.group("name"), "type": match.group("type").strip()})
            continue
        if line.upper().startswith("@DATA"):
            in_data = True
            continue
        if not in_data:
            continue
        values = _split_arff(line)
        if not values:
            continue
        row: dict[str, object] = {}
        for index, value in enumerate(values):
            key = attributes[index]["name"] if index < len(attributes) else f"attr{index}"
            row[key] = value if value != "?" else None
        rows.append(row)
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("ARFF row limit exceeded")
    if not attributes or not rows:
        raise ConversionFailed("ARFF needs @ATTRIBUTE declarations and data rows")
    return {"relation": relation, "attributes": attributes, "data": rows}


def _arff_rows(value: dict[str, object]) -> list[dict[str, object]]:
    rows = value.get("data", [])
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _write_arff(dataset: dict[str, object]) -> str:
    relation = _stringify(dataset.get("relation", "relation"))
    attributes = dataset.get("attributes", [])
    rows = dataset.get("data", [])
    if not isinstance(attributes, list) or not isinstance(rows, list):
        raise ConversionFailed("ARFF needs attributes and data lists")
    if not rows:
        raise ConversionFailed("no ARFF data rows")
    names = [
        _stringify(item.get("name", f"attr{index}")) if isinstance(item, dict) else _stringify(item)
        for index, item in enumerate(attributes)
    ]
    # Infer attributes from data when only rows are provided.
    if not names:
        names = list(rows[0].keys())
    lines = ["% generated by convert-anything", "@RELATION " + relation]
    for index, name in enumerate(names):
        declared = attributes[index] if index < len(attributes) else None
        kind = declared.get("type", "REAL") if isinstance(declared, dict) else "REAL"
        lines.append(f"@ATTRIBUTE {name} {kind}")
    lines.append("@DATA")
    for row in rows:
        if not isinstance(row, dict):
            raise ConversionFailed("ARFF data rows must be objects")
        values = []
        for name in names:
            value = row.get(name)
            values.append("?" if value is None or value == "" else _stringify(value))
        lines.append(",".join(values))
    return "\n".join(lines) + "\n"


def _dataset_from_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    names = list(rows[0].keys()) if rows else []
    attributes = [{"name": name, "type": "REAL"} for name in names]
    return {"relation": "converted", "attributes": attributes, "data": rows}


# -- LIBSVM --------------------------------------------------------------

def _parse_libsvm(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        label = parts[0]
        try:
            float(label)
        except ValueError as exc:
            raise ConversionFailed(f"LIBSVM label must be numeric: {label!r}") from exc
        features: dict[str, float] = {}
        for token in parts[1:]:
            match = _LIBSVM_PAIR.match(token)
            if not match:
                raise ConversionFailed(f"invalid LIBSVM feature: {token!r}")
            features[match.group(1)] = float(match.group(2))
        rows.append({"label": label, "features": features})
        if len(rows) > _MAX_ROWS:
            raise ConversionFailed("LIBSVM row limit exceeded")
    if not rows:
        raise ConversionFailed("no LIBSVM rows found")
    return rows


def _write_libsvm(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no LIBSVM rows to write")
    lines: list[str] = []
    for row in rows:
        label = _stringify(row.get("label", "0"))
        features = row.get("features", {})
        if isinstance(features, list):
            features = {str(index): value for index, value in enumerate(features)}
        if not isinstance(features, dict):
            raise ConversionFailed("LIBSVM features must be a mapping")
        tokens = [label]
        for key in sorted(features, key=lambda value: int(value) if str(value).isdigit() else value):
            tokens.append(f"{key}:{_stringify(features[key])}")
        lines.append(" ".join(tokens))
    return "\n".join(lines) + "\n"


def _libsvm_flat(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for row in rows:
        item: dict[str, object] = {"label": row.get("label", "0")}
        features = row.get("features", {})
        if isinstance(features, dict):
            for key, value in features.items():
                item["f" + str(key)] = value
        result.append(item)
    return result


# -- converters ----------------------------------------------------------

class ArffConverter(Converter):
    name = "arff-convert"
    sources = frozenset({"arff", "json", "csv", "tsv", "libsvm"})
    targets = frozenset({"arff", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Weka ARFF datasets to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("arff", "json", "csv", "tsv")
        for target in ("arff", "json", "csv", "tsv")
        if source != target
    ) | {("libsvm", "arff")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "arff":
            dataset = _parse_arff(_read_text(source))
        elif src == "libsvm":
            dataset = _dataset_from_rows(_libsvm_flat(_parse_libsvm(_read_text(source))))
        elif src in {"csv", "tsv"}:
            dataset = _dataset_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        else:
            value = json.loads(_read_text(source))
            dataset = value if isinstance(value, dict) and "attributes" in value else _dataset_from_rows(_as_rows(value))
        _emit(dataset, dst, target)


class LibsvmConverter(Converter):
    name = "libsvm-convert"
    sources = frozenset({"libsvm", "json", "csv", "tsv", "arff"})
    targets = frozenset({"libsvm", "json", "csv", "tsv"})
    cost = 3
    note = "Convert LIBSVM sparse datasets to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("libsvm", "json", "csv", "tsv")
        for target in ("libsvm", "json", "csv", "tsv")
        if source != target
    ) | {("arff", "libsvm")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "libsvm":
            rows = _parse_libsvm(_read_text(source))
        elif src == "arff":
            rows = [
                {"label": next((v for k, v in row.items() if k == "label" or str(k).lower() == "class"), "0"),
                 "features": {str(i): value for i, (key, value) in enumerate(row.items()) if key not in {"label", "class"}}}
                for row in _arff_rows(_parse_arff(_read_text(source)))
            ]
        elif src in {"csv", "tsv"}:
            rows = _libsvm_rows_from_tabular(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        else:
            rows = _libsvm_rows_from_tabular(_as_rows(json.loads(_read_text(source))))
        if dst == "libsvm":
            _write_text(target, _write_libsvm(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_libsvm_flat(rows), "\t" if dst == "tsv" else ","))


def _libsvm_rows_from_tabular(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for row in rows:
        label = row.get("label", row.get("class", "0"))
        features = {
            str(index): value for index, (key, value) in enumerate(row.items())
            if key not in {"label", "class"}
        }
        result.append({"label": label, "features": features})
    return result


def _emit(dataset: dict[str, object], dst: str, target: Path) -> None:
    if dst == "arff":
        _write_text(target, _write_arff(dataset))
    elif dst == "json":
        _write_text(target, json.dumps(dataset, ensure_ascii=False, indent=2) + "\n")
    elif dst in {"csv", "tsv"}:
        _write_text(target, _delimited(_arff_rows(dataset), "\t" if dst == "tsv" else ","))
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


# -- NumPy .npy arrays ---------------------------------------------------

_NPY_MAGIC = b"\x93NUMPY"
_NPY_DTYPE = re.compile(r"^([<>=|])([fiub])(\d+)$")
_NPY_STRUCT = {
    ("b", 1): "?",
    ("i", 1): "b", ("i", 2): "h", ("i", 4): "i", ("i", 8): "q",
    ("u", 1): "B", ("u", 2): "H", ("u", 4): "I", ("u", 8): "Q",
    ("f", 2): "e", ("f", 4): "f", ("f", 8): "d",
}


def _npy_dtype(descr: str) -> tuple[str, str, int, str]:
    match = _NPY_DTYPE.match(descr)
    if not match:
        raise ConversionFailed(f"unsupported NumPy dtype: {descr!r}")
    endian, kind, size_text = match.group(1), match.group(2), match.group(3)
    size = int(size_text)
    code = _NPY_STRUCT.get((kind, size))
    if code is None:
        raise ConversionFailed(f"unsupported NumPy dtype: {descr!r}")
    if endian == ">":
        prefix = ">"
    elif endian == "<":
        prefix = "<"
    elif endian == "=":
        prefix = "<" if sys.byteorder == "little" else ">"
    else:
        if size > 1:
            raise ConversionFailed(f"invalid byte order for multi-byte NumPy dtype: {descr!r}")
        prefix = "<"
    return descr, prefix + code, size, kind


def _npy_reshape(values: list[object], shape: list[int]) -> object:
    if not shape:
        return values[0] if values else None
    if len(shape) == 1:
        return list(values)
    stride = 1
    for dim in shape[1:]:
        stride *= dim
    return [
        _npy_reshape(values[index * stride:(index + 1) * stride], shape[1:])
        for index in range(shape[0])
    ]


def _npy_flat(data: object, shape: list[int]) -> list[object]:
    if not shape:
        if isinstance(data, list):
            raise ConversionFailed("NumPy data has more dimensions than shape")
        return [data]
    if not isinstance(data, list):
        raise ConversionFailed("NumPy data has fewer dimensions than shape")
    if len(data) != shape[0]:
        raise ConversionFailed("NumPy data does not match shape")
    result: list[object] = []
    for item in data:
        result.extend(_npy_flat(item, shape[1:]))
    return result


def _npy_infer_shape(data: object) -> list[int]:
    if not isinstance(data, list):
        return []
    child: list[int] | None = None
    for item in data:
        shape = _npy_infer_shape(item)
        if child is None:
            child = shape
        elif shape != child:
            raise ConversionFailed("NumPy data is not rectangular")
    return [len(data)] + (child or [])


def _parse_npy(data: bytes) -> dict[str, object]:
    if not data.startswith(_NPY_MAGIC) or len(data) < 10:
        raise ConversionFailed("not a NumPy .npy file")
    major, minor = data[6], data[7]
    if major == 1:
        header_len = struct.unpack_from("<H", data, 8)[0]
        offset = 10
    elif major in (2, 3):
        if len(data) < 12:
            raise ConversionFailed("truncated .npy header")
        header_len = struct.unpack_from("<I", data, 8)[0]
        offset = 12
    else:
        raise ConversionFailed(f"unsupported .npy version: {major}.{minor}")
    end = offset + header_len
    if end > len(data):
        raise ConversionFailed("truncated .npy header")
    encoding = "utf-8" if major < 3 else "latin-1"
    header_text = data[offset:end].decode(encoding, errors="replace")
    try:
        header = ast.literal_eval(header_text.strip())
    except (ValueError, SyntaxError) as exc:
        raise ConversionFailed("invalid .npy header") from exc
    if not isinstance(header, dict) or "descr" not in header or "shape" not in header:
        raise ConversionFailed("invalid .npy header fields")
    descr = str(header["descr"])
    fortran = bool(header.get("fortran_order", False))
    shape_raw = header["shape"]
    if not isinstance(shape_raw, tuple) or not all(
        isinstance(dim, int) and dim >= 0 for dim in shape_raw
    ):
        raise ConversionFailed("invalid .npy shape")
    shape = list(shape_raw)
    normalized, fmt, itemsize, _kind = _npy_dtype(descr)
    count = 1
    for dim in shape:
        count *= dim
    payload = data[end:]
    expected = count * itemsize
    if len(payload) != expected:
        raise ConversionFailed(
            f".npy payload size mismatch: expected {expected} bytes, got {len(payload)}"
        )
    values = list(struct.unpack(f"{fmt[0]}{count}{fmt[1]}", payload)) if count else []
    if fortran and len(shape) > 1 and count:
        strides = [1] * len(shape)
        for index in range(len(shape) - 2, -1, -1):
            strides[index] = strides[index + 1] * shape[index + 1]
        reordered: list[object] = []
        for flat_index in range(count):
            remainder = flat_index
            indices = [0] * len(shape)
            for axis in range(len(shape) - 1, -1, -1):
                indices[axis] = remainder % shape[axis]
                remainder //= shape[axis]
            fortran_index = sum(indices[axis] * strides[axis] for axis in range(len(shape)))
            reordered.append(values[fortran_index])
        values = reordered
    return {
        "dtype": normalized,
        "fortran_order": fortran,
        "shape": shape,
        "data": _npy_reshape(values, shape),
    }


def _npy_document(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or "data" not in value:
        raise ConversionFailed("NumPy JSON needs a data field")
    descr = str(value.get("dtype", value.get("descr", "<f8")) or "<f8")
    normalized, fmt, _itemsize, kind = _npy_dtype(descr)
    fortran = bool(value.get("fortran_order", False))
    data = value["data"]
    raw_shape = value.get("shape")
    if raw_shape is None:
        shape = _npy_infer_shape(data)
    else:
        if not isinstance(raw_shape, list) or not all(
            isinstance(dim, int) and dim >= 0 for dim in raw_shape
        ):
            raise ConversionFailed("NumPy shape must be a list of non-negative integers")
        shape = list(raw_shape)
    expected = 1
    for dim in shape:
        expected *= dim
    flat = _npy_flat(data, shape)
    if len(flat) != expected:
        raise ConversionFailed("NumPy data does not match shape")
    for item in flat:
        if kind == "b":
            if not isinstance(item, (bool, int)):
                raise ConversionFailed("boolean NumPy arrays require boolean values")
        elif kind in {"i", "u"}:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ConversionFailed("integer NumPy arrays require integer values")
        else:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ConversionFailed("floating NumPy arrays require numeric values")
    return {
        "dtype": normalized,
        "fortran_order": fortran,
        "shape": shape,
        "data": data,
    }


def _npy_rows(doc: dict[str, object]) -> list[dict[str, object]]:
    shape = doc.get("shape", [])
    if not isinstance(shape, list):
        raise ConversionFailed("invalid NumPy shape")
    flat = _npy_flat(doc.get("data"), shape)
    return [{"index": index, "value": value} for index, value in enumerate(flat)]


class NpyConverter(Converter):
    name = "npy-convert"
    sources = frozenset({"npy", "json"})
    targets = frozenset({"npy", "json", "csv", "tsv"})
    cost = 4
    note = "Convert NumPy .npy arrays to/from JSON, CSV and TSV (dtype and shape preserved)"
    pairs = frozenset(
        {
            ("npy", "json"),
            ("npy", "csv"),
            ("npy", "tsv"),
            ("json", "npy"),
        }
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "npy":
            doc = _parse_npy(source.read_bytes())
        elif src == "json":
            try:
                doc = _npy_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "npy":
            target.write_bytes(_write_npy(doc))
        elif dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(_npy_rows(doc), "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


def _write_npy(doc: dict[str, object]) -> bytes:
    # Re-validate through the document normalizer so writer callers get the
    # same guarantees as the converter entry point.
    normalized = _npy_document(doc)
    descr = str(normalized["dtype"])
    _normalized, fmt, _itemsize, kind = _npy_dtype(descr)
    shape = normalized["shape"]
    assert isinstance(shape, list)
    flat = _npy_flat(normalized["data"], shape)
    packed: list[object] = []
    for item in flat:
        if kind == "b":
            packed.append(bool(item))
        elif kind in {"i", "u"}:
            packed.append(item)
        else:
            packed.append(float(item))
    if normalized["fortran_order"] and len(shape) > 1 and packed:
        strides = [1] * len(shape)
        for index in range(len(shape) - 2, -1, -1):
            strides[index] = strides[index + 1] * shape[index + 1]
        fortran_flat: list[object] = [0] * len(packed)
        for flat_index in range(len(packed)):
            remainder = flat_index
            indices = [0] * len(shape)
            for axis in range(len(shape) - 1, -1, -1):
                indices[axis] = remainder % shape[axis]
                remainder //= shape[axis]
            fortran_index = sum(indices[axis] * strides[axis] for axis in range(len(shape)))
            fortran_flat[fortran_index] = packed[flat_index]
        packed = fortran_flat
    try:
        payload = (
            struct.pack(f"{fmt[0]}{len(packed)}{fmt[1]}", *packed)
            if packed
            else b""
        )
    except struct.error as exc:
        raise ConversionFailed("NumPy value out of range for dtype") from exc
    header = (
        "{'descr': " + repr(descr)
        + ", 'fortran_order': " + repr(bool(normalized["fortran_order"]))
        + ", 'shape': " + repr(tuple(shape)) + ", }"
    )
    header_bytes = header.encode("latin-1")
    version = 1
    pad = (-(10 + len(header_bytes) + 1)) % 16
    if len(header_bytes) + pad + 1 > 0xFFFF:
        version = 2
        pad = (-(12 + len(header_bytes) + 1)) % 16
    header_bytes += b" " * pad + b"\n"
    if version == 1:
        prefix = _NPY_MAGIC + bytes([1, 0]) + struct.pack("<H", len(header_bytes))
    else:
        prefix = _NPY_MAGIC + bytes([2, 0]) + struct.pack("<I", len(header_bytes))
    return prefix + header_bytes + payload


# -- NPZ ------------------------------------------------------------------

_NPZ_MAX_BYTES = 256 * 1024 * 1024


def _parse_npz(data: bytes) -> dict[str, object]:
    arrays: dict[str, object] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total = 0
            for info in archive.infolist():
                if not info.filename.lower().endswith(".npy"):
                    continue
                if info.file_size > _NPZ_MAX_BYTES:
                    raise ConversionFailed("NPZ member exceeds the 256 MiB limit")
                total += info.file_size
                if total > _NPZ_MAX_BYTES:
                    raise ConversionFailed("NPZ archive exceeds the 256 MiB limit")
                arrays[info.filename[:-4]] = _parse_npy(archive.read(info))
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ConversionFailed(f"cannot read NPZ archive: {exc}") from exc
    if not arrays:
        raise ConversionFailed("NPZ archive contains no .npy members")
    return {"format": "npz", "arrays": arrays}


def _npz_document(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConversionFailed("NPZ document must be an object")
    arrays = value.get("arrays")
    if not isinstance(arrays, dict) or not arrays:
        raise ConversionFailed("NPZ document has no arrays object")
    normalized = {str(name): _npy_document(array) for name, array in arrays.items()}
    return {"format": "npz", "arrays": normalized}


def _npz_rows(document: dict[str, object]) -> list[dict[str, object]]:
    arrays = document.get("arrays")
    assert isinstance(arrays, dict)
    rows: list[dict[str, object]] = []
    for name, array in arrays.items():
        if not isinstance(array, dict):
            continue
        for index, value in enumerate(_npy_rows(array)):
            row = {"array": name, "index": index}
            row.update(value)
            rows.append(row)
    return rows


def _write_npz(document: dict[str, object]) -> bytes:
    normalized = _npz_document(document)
    arrays = normalized["arrays"]
    assert isinstance(arrays, dict)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, array in arrays.items():
            archive.writestr(f"{name}.npy", _write_npy(array))
    return buffer.getvalue()


class NpzConverter(Converter):
    name = "npz-convert"
    sources = frozenset({"npz", "json"})
    targets = frozenset({"npz", "json", "csv", "tsv"})
    cost = 4
    note = "Convert NumPy .npz archives to/from JSON, CSV and TSV"
    pairs = frozenset(
        {
            ("npz", "json"), ("npz", "csv"), ("npz", "tsv"), ("json", "npz"),
        }
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "npz":
            document = _parse_npz(source.read_bytes())
        elif src == "json":
            try:
                document = _npz_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "npz":
            target.write_bytes(_write_npz(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(_npz_rows(document), "\t" if dst == "tsv" else ","))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (ArffConverter(), LibsvmConverter(), NpyConverter(), NpzConverter()):
    register(_converter)


# ---------------------------------------------------------------------------
# Round 17: Vowpal Wabbit input format
# ---------------------------------------------------------------------------

def _parse_vw(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head = ""
        if line.startswith("|"):
            remainder = line[1:]
        else:
            parts = line.split("|", 1)
            if len(parts) != 2:
                continue
            head = parts[0].strip()
            remainder = parts[1]
        namespaces: list[dict[str, object]] = []
        for part in remainder.split("|"):
            tokens = part.strip().split()
            if not tokens:
                continue
            name = ""
            feature_tokens = tokens
            if (
                len(tokens) >= 2
                and ":" not in tokens[0]
                and re.fullmatch(r"[\w.\-]+", tokens[0])
                and any(":" in token for token in tokens[1:])
            ):
                name = tokens[0]
                feature_tokens = tokens[1:]
            features: dict[str, object] = {}
            for token in feature_tokens:
                key, sep, value = token.partition(":")
                if sep and re.fullmatch(r"[-+0-9.eE]+", value):
                    features[key] = float(value)
                elif sep:
                    features[key] = value
                else:
                    features[token] = 1.0
            namespaces.append({"name": name, "features": features})
        row: dict[str, object] = {"namespaces": namespaces}
        head_tokens = head.split()
        if head_tokens:
            try:
                row["label"] = float(head_tokens[0])
                if len(head_tokens) >= 2:
                    try:
                        row["weight"] = float(head_tokens[1])
                        if len(head_tokens) >= 3:
                            row["tag"] = head_tokens[2]
                    except ValueError:
                        row["tag"] = head_tokens[1]
            except ValueError:
                row["tag"] = head_tokens[0]
        rows.append(row)
    if not rows:
        raise ConversionFailed("no Vowpal Wabbit examples found")
    return rows


def _vw_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    flat: list[dict[str, object]] = []
    for index, row in enumerate(rows, 1):
        namespaces = row.get("namespaces", [])
        feature_count = 0
        for namespace in namespaces if isinstance(namespaces, list) else []:
            if isinstance(namespace, dict):
                features = namespace.get("features", {})
                feature_count += len(features) if isinstance(features, dict) else 0
        flat.append({
            "index": index,
            "label": row.get("label", ""),
            "weight": row.get("weight", ""),
            "tag": row.get("tag", ""),
            "namespaces": len(namespaces) if isinstance(namespaces, list) else 0,
            "features": feature_count,
        })
    return flat


class VwConverter(Converter):
    name = "vw-convert"
    sources = frozenset({"vw"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect Vowpal Wabbit examples and namespace features as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("vw", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        rows = _parse_vw(_read_text(source))
        dst = ctx.target_ext(target)
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _report.write_report(target, _vw_rows(rows), dst, title="Vowpal Wabbit Examples")


register(VwConverter())
