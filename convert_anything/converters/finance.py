"""Personal-finance interchange formats: QIF and OFX.

QIF (Quicken Interchange Format) is a line-oriented transaction ledger; OFX
(Open Financial Exchange) is an XML statement. Both convert to/from JSON and
CSV so transaction data can flow into the wider graph. Every direction is
declared explicitly via ``pairs``. Parsing is standard-library only and
malformed ledgers raise ConversionFailed.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_TRANSACTIONS = 200_000

# QIF single-character field codes used in transaction bodies.
_QIF_FIELDS = {
    "D": "date", "T": "amount", "P": "payee", "M": "memo",
    "N": "number", "A": "address", "C": "cleared", "L": "category",
    "F": "type", "S": "splitCategory", "Q": "splitAmount",
}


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
        for key in ("transactions", "rows", "items"):
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


# -- QIF -----------------------------------------------------------------

def _parse_qif(text: str) -> list[dict[str, object]]:
    account_type = ""
    transactions: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip("\r")
        if not line:
            continue
        if line.startswith("!Type:"):
            account_type = line[6:].strip()
            continue
        if line == "^":
            if current is not None:
                transactions.append(current)
                current = None
            if len(transactions) > _MAX_TRANSACTIONS:
                raise ConversionFailed("QIF transaction limit exceeded")
            continue
        code, value = line[:1], line[1:]
        if code not in _QIF_FIELDS:
            continue
        if current is None:
            current = {}
        key = _QIF_FIELDS[code]
        if key == "amount":
            try:
                current[key] = float(value.replace(",", ""))
            except ValueError as exc:
                raise ConversionFailed(f"invalid QIF amount: {value!r}") from exc
        else:
            current[key] = value
    if current is not None:
        transactions.append(current)
    if not transactions:
        raise ConversionFailed("no QIF transactions found")
    for item in transactions:
        item.setdefault("type", account_type)
    return transactions


def _write_qif(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no transactions to write")
    codes = {v: k for k, v in _QIF_FIELDS.items()}
    order = ("date", "amount", "payee", "memo", "number", "category", "cleared")
    account_type = str(rows[0].get("type", "Bank"))
    lines = ["!Type:" + account_type]
    for row in rows:
        for key in order:
            if key not in row or row[key] in (None, ""):
                continue
            code = codes.get(key)
            if code is None:
                continue
            value = row[key]
            if key == "amount":
                try:
                    value = f"{float(value):.2f}"
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed("QIF amount must be numeric") from exc
            lines.append(code + _stringify(value))
        lines.append("^")
    return "\n".join(lines) + "\n"


# -- OFX -----------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].upper()


def _parse_ofx(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid OFX XML: {exc}") from exc
    rows: list[dict[str, object]] = []
    # TRNTYPE is a transaction kind (DEBIT/CREDIT), not a QIF account type.
    # Keep it under a distinct key so QIF output does not emit "!Type:DEBIT".
    transaction_kind_key = "transactionType"
    for element in root.iter():
        if _local(element.tag) != "STMTTRN":
            continue
        row: dict[str, object] = {}
        for child in element:
            key = _local(child.tag)
            value = (child.text or "").strip()
            if key in {"DTPOSTED", "DTUSER", "DTAVAIL"}:
                row["date"] = value[:8]
            elif key == "TRNAMT":
                try:
                    row["amount"] = float(value)
                except ValueError as exc:
                    raise ConversionFailed(f"invalid OFX amount: {value!r}") from exc
            elif key == "NAME":
                row["payee"] = value
            elif key in {"MEMO", "DESC"}:
                row["memo"] = value
            elif key == "CHECKNUM":
                row["number"] = value
            elif key == "TRNTYPE":
                row[transaction_kind_key] = value
        rows.append(row)
        if len(rows) > _MAX_TRANSACTIONS:
            raise ConversionFailed("OFX transaction limit exceeded")
    if not rows:
        raise ConversionFailed("no OFX transactions found")
    return rows


def _write_ofx(rows: list[dict[str, object]]) -> str:
    if not rows:
        raise ConversionFailed("no transactions to write")
    lines = [
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>",
        "<OFX>",
        "<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS></SONRS></SIGNONMSGSRSV1>",
        "<BANKMSGSRSV1><STMTTRNRS><STMTRS>",
        "<BANKTRANLIST>",
    ]
    for row in rows:
        lines.append("<STMTTRN>")
        lines.append(f"<TRNTYPE>{_stringify(row.get('type', 'OTHER'))}</TRNTYPE>")
        date = _stringify(row.get("date", "")).replace("-", "")[:8] or "20000101"
        lines.append(f"<DTPOSTED>{date}</DTPOSTED>")
        try:
            amount = f"{float(row.get('amount', 0)):.2f}"
        except (ValueError, TypeError) as exc:
            raise ConversionFailed("OFX amount must be numeric") from exc
        lines.append(f"<TRNAMT>{amount}</TRNAMT>")
        lines.append(f"<NAME>{_stringify(row.get('payee', ''))}</NAME>")
        if row.get("memo"):
            lines.append(f"<MEMO>{_stringify(row['memo'])}</MEMO>")
        lines.append("</STMTTRN>")
    lines.extend(["</BANKTRANLIST>", "</STMTRS>", "</STMTTRNRS>", "</BANKMSGSRSV1>", "</OFX>"])
    return "\n".join(lines) + "\n"


# -- converters ----------------------------------------------------------

class QifConverter(Converter):
    name = "qif-convert"
    sources = frozenset({"qif", "ofx", "json", "csv", "tsv"})
    targets = frozenset({"qif", "ofx", "json", "csv", "tsv"})
    cost = 3
    note = "Convert QIF ledgers to/from OFX, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("qif", "json", "csv", "tsv")
        for target in ("qif", "json", "csv", "tsv")
        if source != target
    ) | {("ofx", "qif")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source)
        _emit(rows, dst, target)


class OfxConverter(Converter):
    name = "ofx-convert"
    sources = frozenset({"ofx", "qif", "json", "csv", "tsv"})
    targets = frozenset({"ofx", "qif", "json", "csv", "tsv"})
    cost = 3
    note = "Convert OFX statements to/from QIF, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ofx", "json", "csv", "tsv")
        for target in ("ofx", "json", "csv", "tsv")
        if source != target
    ) | {("qif", "ofx")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        rows = _load(src, source)
        _emit(rows, dst, target)


def _load(src: str, source: Path) -> list[dict[str, object]]:
    if src == "json":
        return _as_rows(json.loads(_read_text(source)))
    if src in {"csv", "tsv"}:
        return _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
    if src == "ofx":
        return _parse_ofx(_read_text(source))
    return _parse_qif(_read_text(source))


def _emit(rows: list[dict[str, object]], dst: str, target: Path) -> None:
    if dst == "json":
        _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    elif dst in {"csv", "tsv"}:
        _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
    elif dst == "qif":
        _write_text(target, _write_qif(rows))
    elif dst == "ofx":
        _write_text(target, _write_ofx(rows))
    else:
        raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (QifConverter(), OfxConverter()):
    register(_converter)
