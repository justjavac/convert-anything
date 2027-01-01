"""Financial and trading message formats: QIF, OFX, MT940, Ledger, CAMT, Beancount, FIX, BAI2 and NACHA.

QIF (Quicken Interchange Format), Ledger and Beancount journals are
line-oriented transaction ledgers; OFX, MT940 and ISO 20022 CAMT.053 are bank
statement interchange formats; FIX is a tag=value trading protocol. All convert
to/from JSON and CSV so transaction data can flow into the wider graph. Every
direction is declared explicitly via ``pairs``. Parsing is standard-library
only and malformed input raises ConversionFailed.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ConversionFailed
from . import report as _report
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


# -- MT940 (SWIFT bank statements) ---------------------------------------

_MT940_TAG = re.compile(r"^:(\d{2}[A-Z]?):(.*)$")
_MT940_LINE = re.compile(
    r"^(?P<vdate>\d{6})(?P<edate>\d{4})?(?P<mark>RC|RD|C|D)"
    r"(?P<funds>[A-Z])?(?P<amount>\d+(?:,\d+)?)(?P<type>[A-Z0-9]{3,4})(?P<rest>.*)$"
)
_MT940_BALANCE = re.compile(r"^([CD])(\d{6})([A-Z]{3})(\d+(?:,\d+)?)$")


def _mt940_date(token: str) -> str:
    if len(token) == 6 and token.isdigit():
        year = int(token[:2])
        century = 1900 if year >= 70 else 2000
        return f"{century + year:04d}-{token[2:4]}-{token[4:6]}"
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", token)
    if match:
        return token
    raise ConversionFailed(f"invalid MT940 date: {token!r}")


def _mt940_amount(token: str) -> float:
    try:
        return float(token.replace(",", "."))
    except ValueError as exc:
        raise ConversionFailed(f"invalid MT940 amount: {token!r}") from exc


def _parse_mt940_balance(value: str) -> dict[str, object]:
    match = _MT940_BALANCE.match(value.strip())
    if not match:
        raise ConversionFailed(f"invalid MT940 balance: {value!r}")
    return {
        "mark": match.group(1),
        "date": _mt940_date(match.group(2)),
        "currency": match.group(3),
        "amount": _mt940_amount(match.group(4)),
    }


def _parse_mt940_line(value: str) -> dict[str, object]:
    match = _MT940_LINE.match(value.strip())
    if not match:
        raise ConversionFailed(f"invalid MT940 :61: statement line: {value!r}")
    date = _mt940_date(match.group("vdate"))
    entry_date = ""
    if match.group("edate"):
        entry = match.group("edate")
        entry_date = f"{date[:4]}-{entry[:2]}-{entry[2:4]}"
    mark = match.group("mark")
    rest = match.group("rest").strip()
    if "//" in rest:
        reference, bank_reference = rest.split("//", 1)
    else:
        reference, bank_reference = rest, ""
    return {
        "date": date,
        "entry_date": entry_date,
        "mark": mark,
        "credit": mark in {"C", "RC"},
        "amount": _mt940_amount(match.group("amount")),
        "type": match.group("type"),
        "reference": reference.strip(),
        "bank_reference": bank_reference.strip(),
        "details": "",
    }


def _parse_mt940(text: str) -> list[dict[str, object]]:
    tags: list[list[str]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        match = _MT940_TAG.match(line)
        if match:
            tags.append([match.group(1), match.group(2)])
        elif line.strip() == "-":
            continue
        elif line.strip():
            if not tags:
                raise ConversionFailed("MT940 content before the first tag")
            tags[-1][1] = (tags[-1][1] + " " + line.strip()).strip()
    statements: list[dict[str, object]] = []
    current = {"reference": "", "account": "", "number": "", "opening": None, "closing": None, "transactions": []}
    pending: dict[str, object] | None = None
    started = False
    for tag, value in tags:
        if tag == "20":
            if started:
                statements.append(current)
                current = {"reference": "", "account": "", "number": "", "opening": None, "closing": None, "transactions": []}
            current["reference"] = value.strip()
            started = True
        elif tag == "25":
            current["account"] = value.strip()
            started = True
        elif tag == "28C":
            current["number"] = value.strip()
        elif tag in {"60F", "60M"}:
            current["opening"] = _parse_mt940_balance(value)
            started = True
        elif tag in {"62F", "62M"}:
            current["closing"] = _parse_mt940_balance(value)
        elif tag == "61":
            transaction = _parse_mt940_line(value)
            transactions = current["transactions"]
            if isinstance(transactions, list):
                transactions.append(transaction)
            pending = transaction
        elif tag == "86":
            if pending is not None:
                details = str(pending.get("details", ""))
                pending["details"] = (details + " " + value.strip()).strip() if details else value.strip()
        elif tag in {"64", "65"}:
            continue
    if started or current["transactions"]:
        statements.append(current)
    rows: list[dict[str, object]] = []
    for statement in statements:
        transactions = statement.get("transactions", [])
        if not isinstance(transactions, list):
            continue
        opening = statement.get("opening")
        currency = opening.get("currency", "") if isinstance(opening, dict) else ""
        for transaction in transactions:
            if not isinstance(transaction, dict):
                continue
            amount = float(transaction.get("amount", 0.0))
            credit = bool(transaction.get("credit", True))
            rows.append({
                "date": transaction.get("date", ""),
                "entry_date": transaction.get("entry_date", ""),
                "amount": amount if credit else -amount,
                "credit": credit,
                "mark": transaction.get("mark", "C" if credit else "D"),
                "type": transaction.get("type", "NTRF"),
                "reference": transaction.get("reference", ""),
                "details": transaction.get("details", ""),
                "account": statement.get("account", ""),
                "currency": currency,
                "statement": statement.get("reference", ""),
            })
            if len(rows) > _MAX_TRANSACTIONS:
                raise ConversionFailed("MT940 transaction limit exceeded")
    if not rows:
        raise ConversionFailed("no MT940 transactions found")
    return rows


def _mt940_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        date_raw = _stringify(item.get("date", "")).strip()
        if not date_raw:
            raise ConversionFailed("MT940 row requires a date")
        date = _mt940_date(date_raw.replace("/", "-") if "/" in date_raw else date_raw)
        amount_raw = item.get("amount", "")
        try:
            amount = float(str(amount_raw).replace(",", "."))
        except (ValueError, TypeError) as exc:
            raise ConversionFailed(f"invalid MT940 amount: {amount_raw!r}") from exc
        mark = _stringify(item.get("mark", "")).strip().upper()
        if mark not in {"C", "D", "RC", "RD"}:
            mark = "C" if amount >= 0 else "D"
        entry_raw = _stringify(item.get("entry_date", "")).strip()
        entry_date = _mt940_date(entry_raw) if entry_raw else ""
        transaction_type = _stringify(item.get("type", "NTRF")).strip().upper() or "NTRF"
        if not re.fullmatch(r"[A-Z0-9]{3,4}", transaction_type):
            raise ConversionFailed(f"invalid MT940 transaction type: {transaction_type!r}")
        rows.append({
            "date": date,
            "entry_date": entry_date,
            "amount": amount,
            "credit": mark in {"C", "RC"},
            "mark": mark,
            "type": transaction_type,
            "reference": _stringify(item.get("reference", "")).strip(),
            "details": _stringify(item.get("details", "")).strip(),
            "account": _stringify(item.get("account", "")).strip(),
            "currency": (_stringify(item.get("currency", "")).strip().upper() or "EUR"),
            "statement": _stringify(item.get("statement", "")).strip(),
        })
    if not rows:
        raise ConversionFailed("no MT940 transactions to write")
    return rows


def _mt940_compact_date(iso: str, month_day_only: bool = False) -> str:
    parts = iso.split("-")
    if len(parts) != 3:
        raise ConversionFailed(f"invalid MT940 date: {iso!r}")
    if month_day_only:
        return parts[1] + parts[2]
    return parts[0][2:] + parts[1] + parts[2]


def _mt940_format_amount(value: float) -> str:
    return f"{abs(value):.2f}".replace(".", ",")


def _write_mt940(rows: list[dict[str, object]]) -> str:
    groups: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for row in rows:
        key = (
            str(row.get("statement", "") or "STMT001"),
            str(row.get("account", "") or "ACCOUNT"),
            str(row.get("currency", "") or "EUR"),
        )
        groups.setdefault(key, []).append(row)
    lines: list[str] = []
    for (statement, account, currency), items in groups.items():
        opening_date = _mt940_compact_date(str(items[0]["date"]))
        closing_date = _mt940_compact_date(str(items[-1]["date"]))
        total = sum(float(item.get("amount", 0.0)) for item in items)
        lines.append(f":20:{statement}")
        lines.append(f":25:{account}")
        lines.append(":28C:1/1")
        lines.append(f":60F:C{opening_date}{currency}0,00")
        for item in items:
            amount = float(item.get("amount", 0.0))
            mark = str(item.get("mark", "")).upper()
            if mark not in {"C", "D", "RC", "RD"}:
                mark = "C" if amount >= 0 else "D"
            value_date = _mt940_compact_date(str(item["date"]))
            entry_date = ""
            if item.get("entry_date"):
                entry_date = _mt940_compact_date(str(item["entry_date"]), month_day_only=True)
            transaction_type = str(item.get("type", "NTRF"))
            reference = str(item.get("reference", "")).replace("\n", " ").replace("//", "/").strip()
            bank_reference = str(item.get("bank_reference", "")).strip()
            suffix = f"//{bank_reference}" if bank_reference else ""
            lines.append(
                f":61:{value_date}{entry_date}{mark}{_mt940_format_amount(amount)}"
                f"{transaction_type}{reference}{suffix}"
            )
            details = str(item.get("details", "")).replace("\n", " ").strip()
            if details:
                lines.append(f":86:{details}")
        closing_mark = "C" if total >= 0 else "D"
        lines.append(f":62F:{closing_mark}{closing_date}{currency}{_mt940_format_amount(total)}")
        lines.append("-")
    if not lines:
        raise ConversionFailed("no MT940 statements to write")
    return "\n".join(lines) + "\n"


class Mt940Converter(Converter):
    name = "mt940-convert"
    sources = frozenset({"mt940", "json", "csv", "tsv"})
    targets = frozenset({"mt940", "json", "csv", "tsv", "qif"})
    cost = 3
    note = "Convert SWIFT MT940 bank statements to/from JSON, CSV, TSV and QIF"
    pairs = frozenset(
        (source, target)
        for source in ("mt940", "json", "csv", "tsv")
        for target in ("mt940", "json", "csv", "tsv")
        if source != target
    ) | {("mt940", "qif")}

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "mt940":
            rows = _parse_mt940(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            rows = _mt940_rows(value)
        else:
            rows = _mt940_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        elif dst in {"csv", "tsv"}:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))
        elif dst == "mt940":
            _write_text(target, _write_mt940(rows))
        elif dst == "qif":
            qif_rows = [
                {
                    "date": row.get("date", ""),
                    "amount": row.get("amount", 0),
                    "payee": row.get("reference") or row.get("details") or "",
                    "memo": row.get("details", ""),
                    "type": "Bank",
                }
                for row in rows
            ]
            _write_text(target, _write_qif(qif_rows))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Ledger / hledger journal --------------------------------------------

_LEDGER_HEADER = re.compile(
    r"^(?P<date>\d{4}[-/]\d{1,2}[-/]\d{1,2})"
    r"(?:=(?P<edate>\d{4}[-/]\d{1,2}[-/]\d{1,2}))?\s+(?P<rest>.*)$"
)
_LEDGER_NUMBER = re.compile(r"[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)")


def _iso_date(text: str) -> str:
    value = text.strip().replace("/", "-")
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value)
    if not match:
        raise ConversionFailed(f"invalid date: {text!r}")
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        raise ConversionFailed(f"invalid date: {text!r}")
    return f"{year:04d}-{month:02d}-{day:02d}"


def _parse_ledger_amount(text: str) -> tuple[float, str]:
    value = re.split(r"\s+[@=]\s+", text, maxsplit=1)[0].strip()
    if not value:
        raise ConversionFailed("ledger posting amount is empty")
    sign = 1.0
    body = value
    if body[:1] in "+-":
        sign = -1.0 if body[0] == "-" else 1.0
        body = body[1:].strip()
    match = _LEDGER_NUMBER.search(body)
    if not match:
        raise ConversionFailed(f"invalid ledger amount: {text!r}")
    number = float(match.group(0).replace(",", ""))
    if body[:1] in "+-":
        number = abs(number)
    number *= sign
    commodity = (body[:match.start()] + " " + body[match.end():]).strip()
    commodity = " ".join(commodity.split())
    return number, commodity


def _parse_ledger(text: str) -> list[dict[str, object]]:
    transactions: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith((";", "#")):
            continue
        if line[:1].isspace():
            if current is None:
                raise ConversionFailed("ledger posting before any transaction header")
            posting_text = stripped.split(";", 1)[0].strip()
            if not posting_text:
                continue
            parts = re.split(r"\s{2,}|\t", posting_text, maxsplit=1)
            account = parts[0].strip()
            amount: float | None = None
            commodity = ""
            if len(parts) > 1 and parts[1].strip():
                amount, commodity = _parse_ledger_amount(parts[1].strip())
            postings = current.get("postings")
            if isinstance(postings, list):
                postings.append({"account": account, "amount": amount, "commodity": commodity})
            continue
        header = _LEDGER_HEADER.match(stripped)
        if not header:
            raise ConversionFailed(f"invalid ledger line: {stripped!r}")
        rest = header.group("rest").split(";", 1)[0].strip()
        status = ""
        if rest[:1] in {"*", "!"}:
            status = rest[0]
            rest = rest[1:].strip()
        current = {
            "date": _iso_date(header.group("date")),
            "status": status,
            "payee": rest,
            "postings": [],
        }
        transactions.append(current)
        if len(transactions) > _MAX_TRANSACTIONS:
            raise ConversionFailed("ledger transaction limit exceeded")
    transactions = [
        transaction
        for transaction in transactions
        if isinstance(transaction.get("postings"), list) and transaction["postings"]
    ]
    if not transactions:
        raise ConversionFailed("no ledger transactions found")
    return transactions


def _ledger_rows(transactions: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, transaction in enumerate(transactions, start=1):
        postings = transaction.get("postings", [])
        if not isinstance(postings, list) or not postings:
            raise ConversionFailed("ledger transaction has no postings")
        for posting in postings:
            if not isinstance(posting, dict):
                raise ConversionFailed("ledger posting must be an object")
            rows.append(
                {
                    "transaction": index,
                    "date": transaction.get("date", ""),
                    "status": transaction.get("status", ""),
                    "payee": transaction.get("payee", ""),
                    "account": posting.get("account", ""),
                    "amount": "" if posting.get("amount") is None else posting.get("amount"),
                    "commodity": posting.get("commodity", ""),
                }
            )
    return rows


def _ledger_transactions(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict) and isinstance(value.get("transactions"), list):
        value = value["transactions"]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("ledger JSON must be a list of transactions")
    transactions: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("ledger transaction must be an object")
        date = _iso_date(_stringify(item.get("date", "")))
        status = _stringify(item.get("status", "")).strip()
        if status and status not in {"*", "!"}:
            raise ConversionFailed(f"invalid ledger transaction status: {status!r}")
        payee = _stringify(item.get("payee", "")).strip()
        raw_postings = item.get("postings", [])
        if not isinstance(raw_postings, list) or not raw_postings:
            raise ConversionFailed("ledger transaction requires at least one posting")
        postings: list[dict[str, object]] = []
        for raw_posting in raw_postings:
            if not isinstance(raw_posting, dict):
                raise ConversionFailed("ledger posting must be an object")
            account = _stringify(raw_posting.get("account", "")).strip()
            if not account:
                raise ConversionFailed("ledger posting requires an account")
            raw_amount = raw_posting.get("amount")
            amount: float | None = None
            if raw_amount not in (None, ""):
                if isinstance(raw_amount, bool):
                    raise ConversionFailed("ledger posting amount must be numeric")
                try:
                    amount = float(str(raw_amount).replace(",", ""))
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed(f"invalid ledger amount: {raw_amount!r}") from exc
            commodity = _stringify(raw_posting.get("commodity", "")).strip()
            postings.append({"account": account, "amount": amount, "commodity": commodity})
        transactions.append({"date": date, "status": status, "payee": payee, "postings": postings})
    if not transactions:
        raise ConversionFailed("no ledger transactions to write")
    return transactions


def _ledger_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        date = _iso_date(_stringify(row.get("date", "")))
        status = _stringify(row.get("status", "")).strip()
        if status and status not in {"*", "!"}:
            raise ConversionFailed(f"invalid ledger transaction status: {status!r}")
        payee = _stringify(row.get("payee", "")).strip()
        account = _stringify(row.get("account", "")).strip()
        if not account:
            raise ConversionFailed("ledger posting requires an account")
        raw_amount = _stringify(row.get("amount", "")).strip()
        amount: float | None = None
        if raw_amount:
            try:
                amount = float(raw_amount.replace(",", ""))
            except ValueError as exc:
                raise ConversionFailed(f"invalid ledger amount: {raw_amount!r}") from exc
        commodity = _stringify(row.get("commodity", "")).strip()
        key = _stringify(row.get("transaction", "")).strip() or f"{date}|{status}|{payee}"
        if key not in grouped:
            grouped[key] = {"date": date, "status": status, "payee": payee, "postings": []}
            order.append(key)
        postings = grouped[key]["postings"]
        if isinstance(postings, list):
            postings.append({"account": account, "amount": amount, "commodity": commodity})
    if not order:
        raise ConversionFailed("no ledger rows found")
    return [grouped[key] for key in order]


def _ledger_format_amount(value: float) -> str:
    if abs(value - round(value, 2)) < 1e-9:
        return f"{value:.2f}"
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _write_ledger(transactions: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for transaction in transactions:
        header = str(transaction["date"])
        if transaction.get("status"):
            header += f" {transaction['status']}"
        if transaction.get("payee"):
            header += f" {transaction['payee']}"
        lines.append(header)
        postings = transaction.get("postings", [])
        if not isinstance(postings, list):
            raise ConversionFailed("invalid ledger postings")
        for posting in postings:
            if not isinstance(posting, dict):
                raise ConversionFailed("invalid ledger posting")
            line = f"    {posting.get('account', '')}"
            amount = posting.get("amount")
            if amount is not None:
                commodity = str(posting.get("commodity", "") or "").strip()
                rendered = _ledger_format_amount(float(amount))
                if commodity:
                    if len(commodity) == 1 and not commodity.isalnum():
                        rendered = f"{commodity}{rendered}"
                    else:
                        rendered = f"{rendered} {commodity}"
                line += f"    {rendered}"
            lines.append(line)
        lines.append("")
    if not lines:
        raise ConversionFailed("no ledger transactions to write")
    return "\n".join(lines).rstrip() + "\n"


class LedgerConverter(Converter):
    name = "ledger-convert"
    sources = frozenset({"ledger", "json", "csv", "tsv"})
    targets = frozenset({"ledger", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Ledger/hledger journal transactions to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ledger", "json", "csv", "tsv")
        for target in ("ledger", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ledger":
            transactions = _parse_ledger(_read_text(source))
        elif src == "json":
            try:
                transactions = _ledger_transactions(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            transactions = _ledger_from_rows(rows)
        if dst == "ledger":
            _write_text(target, _write_ledger(transactions))
        elif dst == "json":
            _write_text(target, json.dumps(transactions, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_ledger_rows(transactions), "\t" if dst == "tsv" else ","))


# -- ISO 20022 CAMT.053 bank statements ----------------------------------

def _camt_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _camt_first_text(element: ET.Element, name: str) -> str:
    for child in element.iter():
        if _camt_local(child.tag) == name:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return ""


def _camt_date(text: str) -> str:
    value = text.strip()
    if "T" in value:
        value = value.split("T", 1)[0]
    if re.fullmatch(r"\d{8}", value):
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return _iso_date(value) if value else ""


def _camt_date_from(entry: ET.Element, container: str) -> str:
    for child in entry.iter():
        if _camt_local(child.tag) != container:
            continue
        for sub in child.iter():
            if _camt_local(sub.tag) in {"Dt", "DtTm"}:
                text = (sub.text or "").strip()
                if text:
                    return _camt_date(text)
    return ""


def _camt_party(entry: ET.Element) -> str:
    for child in entry.iter():
        if _camt_local(child.tag) in {"Cdtr", "Dbtr"}:
            for sub in child.iter():
                if _camt_local(sub.tag) == "Nm":
                    text = (sub.text or "").strip()
                    if text:
                        return text
    return ""


def _parse_camt(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid CAMT XML: {exc}") from exc
    entries = [element for element in root.iter() if _camt_local(element.tag) == "Ntry"]
    if not entries:
        raise ConversionFailed("no CAMT entries found")
    account = _camt_first_text(root, "IBAN")
    statement = ""
    for element in root.iter():
        if _camt_local(element.tag) == "Stmt":
            for child in element:
                if _camt_local(child.tag) == "Id":
                    statement = (child.text or "").strip()
                    break
            break
    rows: list[dict[str, object]] = []
    for entry in entries:
        amount_text = _camt_first_text(entry, "Amt")
        if not amount_text:
            raise ConversionFailed("CAMT entry has no amount")
        try:
            amount = float(amount_text)
        except ValueError as exc:
            raise ConversionFailed(f"invalid CAMT amount: {amount_text!r}") from exc
        currency = "EUR"
        for child in entry.iter():
            if _camt_local(child.tag) == "Amt" and child.get("Ccy"):
                currency = str(child.get("Ccy")).upper()
                break
        direction = _camt_first_text(entry, "CdtDbtInd").upper()
        if direction == "DBIT" or amount < 0:
            signed = -abs(amount)
            credit = False
        else:
            signed = abs(amount)
            credit = True
        date = _camt_date_from(entry, "BookgDt") or _camt_date_from(entry, "ValDt")
        if not date:
            raise ConversionFailed("CAMT entry has no booking date")
        reference = (
            _camt_first_text(entry, "AcctSvcrRef")
            or _camt_first_text(entry, "EndToEndId")
            or _camt_first_text(entry, "TxId")
            or _camt_first_text(entry, "InstrId")
        )
        description = _camt_first_text(entry, "Ustrd") or _camt_first_text(entry, "AddtlNtryInf")
        payee = _camt_party(entry)
        rows.append(
            {
                "date": date,
                "entry_date": "",
                "amount": signed,
                "credit": credit,
                "mark": "C" if credit else "D",
                "type": direction if direction in {"CRDT", "DBIT"} else ("CRDT" if credit else "DBIT"),
                "reference": reference,
                "details": description,
                "account": account,
                "currency": currency,
                "statement": statement,
                "payee": payee or description,
                "memo": description,
            }
        )
        if len(rows) > _MAX_TRANSACTIONS:
            raise ConversionFailed("CAMT entry limit exceeded")
    if not rows:
        raise ConversionFailed("no CAMT entries found")
    return rows


def _camt_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        date_raw = _stringify(item.get("date", "")).strip()
        if not date_raw:
            raise ConversionFailed("CAMT row requires a date")
        date = _camt_date(date_raw)
        amount_raw = item.get("amount", "")
        try:
            amount = float(str(amount_raw).replace(",", "."))
        except (ValueError, TypeError) as exc:
            raise ConversionFailed(f"invalid CAMT amount: {amount_raw!r}") from exc
        currency = _stringify(item.get("currency", "")).strip().upper() or "EUR"
        direction = _stringify(item.get("type", "")).strip().upper()
        if direction not in {"CRDT", "DBIT"}:
            direction = "CRDT" if amount >= 0 else "DBIT"
        details = _stringify(item.get("details", item.get("memo", ""))).strip()
        payee = _stringify(item.get("payee", "")).strip() or details
        rows.append(
            {
                "date": date,
                "entry_date": _stringify(item.get("entry_date", "")).strip(),
                "amount": amount,
                "credit": amount >= 0,
                "mark": "C" if amount >= 0 else "D",
                "type": direction,
                "reference": _stringify(item.get("reference", "")).strip(),
                "details": details,
                "account": _stringify(item.get("account", "")).strip(),
                "currency": currency,
                "statement": _stringify(item.get("statement", "")).strip(),
                "payee": payee,
                "memo": _stringify(item.get("memo", details)).strip(),
            }
        )
    if not rows:
        raise ConversionFailed("no CAMT entries to write")
    return rows


def _write_camt(rows: list[dict[str, object]]) -> str:
    uri = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"
    ns = "{" + uri + "}"
    ET.register_namespace("", uri)
    root = ET.Element(ns + "Document")
    report = ET.SubElement(root, ns + "BkToCstmrStmt")
    statement = ET.SubElement(report, ns + "Stmt")
    ET.SubElement(statement, ns + "Id").text = str(rows[0].get("statement", "") or "STMT001")
    account = str(rows[0].get("account", "") or "").strip()
    if account:
        acct = ET.SubElement(statement, ns + "Acct")
        acct_id = ET.SubElement(acct, ns + "Id")
        ET.SubElement(acct_id, ns + "IBAN").text = account
    for row in rows:
        entry = ET.SubElement(statement, ns + "Ntry")
        amount = float(row.get("amount", 0.0))
        currency = str(row.get("currency", "") or "EUR")
        ET.SubElement(entry, ns + "Amt", {"Ccy": currency}).text = f"{abs(amount):.2f}"
        ET.SubElement(entry, ns + "CdtDbtInd").text = "CRDT" if amount >= 0 else "DBIT"
        booking = ET.SubElement(entry, ns + "BookgDt")
        ET.SubElement(booking, ns + "Dt").text = str(row["date"])
        details_el = ET.SubElement(entry, ns + "NtryDtls")
        tx = ET.SubElement(details_el, ns + "TxDtls")
        refs = ET.SubElement(tx, ns + "Refs")
        ET.SubElement(refs, ns + "AcctSvcrRef").text = str(row.get("reference", ""))
        if row.get("payee"):
            parties = ET.SubElement(tx, ns + "RltdPties")
            creditor = ET.SubElement(parties, ns + "Cdtr")
            ET.SubElement(creditor, ns + "Nm").text = str(row["payee"])
        description = str(row.get("details", "") or "")
        if description:
            remittance = ET.SubElement(tx, ns + "RmtInf")
            ET.SubElement(remittance, ns + "Ustrd").text = description
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class CamtConverter(Converter):
    name = "camt-convert"
    sources = frozenset({"camt", "json", "csv", "tsv"})
    targets = frozenset({"camt", "json", "csv", "tsv"})
    cost = 3
    note = "Convert ISO 20022 CAMT.053 statements to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("camt", "json", "csv", "tsv")
        for target in ("camt", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "camt":
            rows = _parse_camt(_read_text(source))
        elif src == "json":
            try:
                rows = _camt_rows(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _camt_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "camt":
            _write_text(target, _write_camt(rows))
        elif dst == "json":
            _write_text(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(rows, "\t" if dst == "tsv" else ","))


# -- Beancount journal ---------------------------------------------------

_BEANCOUNT_HEADER = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<flag>[*!]|txn)(?:\s+(?P<rest>.*))?$",
    re.IGNORECASE,
)
_BEANCOUNT_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


def _beancount_unquote(value: str) -> str:
    return re.sub(r"\\(.)", lambda match: match.group(1), value)


def _parse_beancount_posting(text: str) -> dict[str, object]:
    parts = re.split(r"\s{2,}|\t", text.strip(), maxsplit=1)
    account = parts[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._-]*", account):
        raise ConversionFailed(f"invalid Beancount account: {account!r}")
    amount: float | None = None
    currency = ""
    if len(parts) > 1 and parts[1].strip():
        tokens = parts[1].strip().split()
        try:
            amount = float(tokens[0].replace(",", ""))
        except ValueError as exc:
            raise ConversionFailed(f"invalid Beancount amount: {tokens[0]!r}") from exc
        if len(tokens) > 1:
            currency = tokens[1].strip()
    return {"account": account, "amount": amount, "currency": currency}


def _parse_beancount(text: str) -> list[dict[str, object]]:
    transactions: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if line[:1].isspace():
            if current is None:
                raise ConversionFailed("Beancount posting before any transaction header")
            posting_text = stripped.split(";", 1)[0].strip()
            if not posting_text:
                continue
            postings = current.get("postings")
            if isinstance(postings, list):
                postings.append(_parse_beancount_posting(posting_text))
            continue
        header = _BEANCOUNT_HEADER.match(stripped)
        if not header:
            if re.match(r"^\d{4}-\d{2}-\d{2}\s+", stripped):
                current = None
                continue
            if stripped.startswith(("option ", "include ", "plugin ", "pushtag ", "poptag ")):
                current = None
                continue
            raise ConversionFailed(f"invalid Beancount line: {stripped!r}")
        rest = (header.group("rest") or "").strip()
        strings = [_beancount_unquote(item) for item in _BEANCOUNT_STRING.findall(rest)]
        if len(strings) >= 2:
            payee, narration = strings[0], strings[1]
        elif len(strings) == 1:
            payee, narration = "", strings[0]
        else:
            payee, narration = "", rest.split("#", 1)[0].strip()
        flag = header.group("flag")
        if flag.lower() == "txn":
            flag = "*"
        current = {
            "date": _iso_date(header.group("date")),
            "flag": flag,
            "payee": payee,
            "narration": narration,
            "postings": [],
        }
        transactions.append(current)
        if len(transactions) > _MAX_TRANSACTIONS:
            raise ConversionFailed("Beancount transaction limit exceeded")
    transactions = [
        transaction
        for transaction in transactions
        if isinstance(transaction.get("postings"), list) and transaction["postings"]
    ]
    if not transactions:
        raise ConversionFailed("no Beancount transactions found")
    return transactions


def _beancount_rows(transactions: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, transaction in enumerate(transactions, start=1):
        postings = transaction.get("postings", [])
        if not isinstance(postings, list) or not postings:
            raise ConversionFailed("Beancount transaction has no postings")
        for posting in postings:
            if not isinstance(posting, dict):
                raise ConversionFailed("Beancount posting must be an object")
            rows.append(
                {
                    "transaction": index,
                    "date": transaction.get("date", ""),
                    "flag": transaction.get("flag", "*"),
                    "payee": transaction.get("payee", ""),
                    "narration": transaction.get("narration", ""),
                    "account": posting.get("account", ""),
                    "amount": "" if posting.get("amount") is None else posting.get("amount"),
                    "currency": posting.get("currency", ""),
                }
            )
    return rows


def _beancount_transactions(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict) and isinstance(value.get("transactions"), list):
        value = value["transactions"]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ConversionFailed("Beancount JSON must be a list of transactions")
    transactions: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("Beancount transaction must be an object")
        date = _iso_date(_stringify(item.get("date", "")))
        flag = _stringify(item.get("flag", "*")).strip() or "*"
        if flag not in {"*", "!"}:
            raise ConversionFailed(f"invalid Beancount transaction flag: {flag!r}")
        payee = _stringify(item.get("payee", "")).strip()
        narration = _stringify(item.get("narration", "")).strip()
        raw_postings = item.get("postings", [])
        if not isinstance(raw_postings, list) or not raw_postings:
            raise ConversionFailed("Beancount transaction requires at least one posting")
        postings: list[dict[str, object]] = []
        for raw_posting in raw_postings:
            if not isinstance(raw_posting, dict):
                raise ConversionFailed("Beancount posting must be an object")
            account = _stringify(raw_posting.get("account", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._-]*", account):
                raise ConversionFailed(f"invalid Beancount account: {account!r}")
            raw_amount = raw_posting.get("amount")
            amount: float | None = None
            if raw_amount not in (None, ""):
                if isinstance(raw_amount, bool):
                    raise ConversionFailed("Beancount posting amount must be numeric")
                try:
                    amount = float(str(raw_amount).replace(",", ""))
                except (ValueError, TypeError) as exc:
                    raise ConversionFailed(f"invalid Beancount amount: {raw_amount!r}") from exc
            currency = _stringify(raw_posting.get("currency", "")).strip()
            postings.append({"account": account, "amount": amount, "currency": currency})
        transactions.append(
            {"date": date, "flag": flag, "payee": payee, "narration": narration, "postings": postings}
        )
    if not transactions:
        raise ConversionFailed("no Beancount transactions to write")
    return transactions


def _beancount_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in rows:
        if not any(_stringify(value).strip() for value in row.values()):
            continue
        date = _iso_date(_stringify(row.get("date", "")))
        flag = _stringify(row.get("flag", "*")).strip() or "*"
        if flag not in {"*", "!"}:
            raise ConversionFailed(f"invalid Beancount transaction flag: {flag!r}")
        payee = _stringify(row.get("payee", "")).strip()
        narration = _stringify(row.get("narration", "")).strip()
        account = _stringify(row.get("account", "")).strip()
        if not account:
            raise ConversionFailed("Beancount posting requires an account")
        raw_amount = _stringify(row.get("amount", "")).strip()
        amount: float | None = None
        if raw_amount:
            try:
                amount = float(raw_amount.replace(",", ""))
            except ValueError as exc:
                raise ConversionFailed(f"invalid Beancount amount: {raw_amount!r}") from exc
        currency = _stringify(row.get("currency", "")).strip()
        key = _stringify(row.get("transaction", "")).strip() or f"{date}|{flag}|{payee}|{narration}"
        if key not in grouped:
            grouped[key] = {
                "date": date,
                "flag": flag,
                "payee": payee,
                "narration": narration,
                "postings": [],
            }
            order.append(key)
        postings = grouped[key]["postings"]
        if isinstance(postings, list):
            postings.append({"account": account, "amount": amount, "currency": currency})
    if not order:
        raise ConversionFailed("no Beancount rows found")
    return [grouped[key] for key in order]


def _write_beancount(transactions: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for transaction in transactions:
        flag = str(transaction.get("flag", "*") or "*")
        payee = str(transaction.get("payee", "") or "").replace('"', '\\"')
        narration = str(transaction.get("narration", "") or "").replace('"', '\\"')
        header = f"{transaction['date']} {flag}"
        if payee:
            header += f' "{payee}"'
        if narration or not payee:
            header += f' "{narration}"'
        lines.append(header)
        postings = transaction.get("postings", [])
        if not isinstance(postings, list):
            raise ConversionFailed("invalid Beancount postings")
        for posting in postings:
            if not isinstance(posting, dict):
                raise ConversionFailed("invalid Beancount posting")
            line = f"  {posting.get('account', '')}"
            amount = posting.get("amount")
            if amount is not None:
                currency = str(posting.get("currency", "") or "").strip()
                rendered = _ledger_format_amount(float(amount))
                line += f"  {rendered}" + (f" {currency}" if currency else "")
            lines.append(line)
        lines.append("")
    if not lines:
        raise ConversionFailed("no Beancount transactions to write")
    return "\n".join(lines).rstrip() + "\n"


class BeancountConverter(Converter):
    name = "beancount-convert"
    sources = frozenset({"beancount", "json", "csv", "tsv"})
    targets = frozenset({"beancount", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Beancount journal transactions to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("beancount", "json", "csv", "tsv")
        for target in ("beancount", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "beancount":
            transactions = _parse_beancount(_read_text(source))
        elif src == "json":
            try:
                transactions = _beancount_transactions(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            transactions = _beancount_from_rows(rows)
        if dst == "beancount":
            _write_text(target, _write_beancount(transactions))
        elif dst == "json":
            _write_text(target, json.dumps(transactions, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(_beancount_rows(transactions), "\t" if dst == "tsv" else ","),
            )


# -- FIX protocol --------------------------------------------------------

_FIX_FIELD = re.compile(r"^(\d+)=(.*)$", re.DOTALL)


def _parse_fix(text: str) -> list[dict[str, object]]:
    if "\x01" in text:
        delimiter = "\x01"
    elif "|" in text:
        delimiter = "|"
    else:
        raise ConversionFailed("FIX data must use SOH (\\x01) or pipe delimiters")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", delimiter)
    tokens = [token.strip() for token in normalized.split(delimiter) if token.strip()]
    messages: list[dict[str, object]] = []
    pairs: list[tuple[int, str]] = []
    for token in tokens:
        match = _FIX_FIELD.match(token)
        if not match:
            raise ConversionFailed(f"invalid FIX field: {token!r}")
        tag = int(match.group(1))
        value = match.group(2)
        if not pairs and tag != 8:
            raise ConversionFailed("FIX message must start with tag 8 (BeginString)")
        pairs.append((tag, value))
        if tag == 10:
            messages.append(_fix_message_dict(pairs))
            pairs = []
            if len(messages) > _MAX_TRANSACTIONS:
                raise ConversionFailed("FIX message limit exceeded")
    if pairs:
        raise ConversionFailed("FIX message is missing checksum field 10")
    if not messages:
        raise ConversionFailed("no FIX messages found")
    return messages


def _fix_message_dict(pairs: list[tuple[int, str]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for tag, value in pairs:
        key = str(tag)
        if key in fields:
            existing = fields[key]
            if isinstance(existing, list):
                existing.append(value)
            else:
                fields[key] = [existing, value]
        else:
            fields[key] = value
    checksum_ok = False
    length_ok = False
    checksum_index = next((i for i, (tag, _) in enumerate(pairs) if tag == 10), -1)
    length_index = next((i for i, (tag, _) in enumerate(pairs) if tag == 9), -1)
    if checksum_index > 0:
        before = "".join(f"{tag}={value}\x01" for tag, value in pairs[:checksum_index])
        try:
            checksum_ok = int(pairs[checksum_index][1]) == sum(before.encode("utf-8")) % 256
        except ValueError:
            checksum_ok = False
        if 0 < length_index < checksum_index:
            body = "".join(f"{tag}={value}\x01" for tag, value in pairs[length_index + 1:checksum_index])
            try:
                length_ok = int(pairs[length_index][1]) == len(body.encode("utf-8"))
            except ValueError:
                length_ok = False
    return {
        "msg_type": str(fields.get("35", "")),
        "fields": fields,
        "checksum_ok": checksum_ok,
        "length_ok": length_ok,
    }


def _fix_messages(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("messages"), list):
            value = value["messages"]
        elif "fields" in value:
            value = [value]
        else:
            raise ConversionFailed("FIX JSON needs a message object or a list of messages")
    if not isinstance(value, list):
        raise ConversionFailed("FIX JSON must be a list of messages")
    messages: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("FIX message must be an object")
        raw_fields = item.get("fields", item)
        if not isinstance(raw_fields, dict):
            raise ConversionFailed("FIX fields must be an object")
        fields: dict[str, object] = {}
        for key, field_value in raw_fields.items():
            if key in {"msg_type", "checksum_ok", "length_ok"} and "fields" in item:
                continue
            tag = str(key).strip()
            if not tag.isdigit():
                raise ConversionFailed(f"invalid FIX tag: {key!r}")
            if isinstance(field_value, list):
                fields[tag] = ["" if element is None else str(element) for element in field_value]
            elif field_value is None:
                fields[tag] = ""
            elif isinstance(field_value, dict):
                raise ConversionFailed(f"FIX tag {tag!r} cannot hold an object")
            else:
                fields[tag] = str(field_value)
        if "8" not in fields or "35" not in fields:
            raise ConversionFailed("FIX message requires tags 8 (BeginString) and 35 (MsgType)")
        messages.append({"fields": fields})
    if not messages:
        raise ConversionFailed("no FIX messages to write")
    return messages


def _write_fix(messages: list[dict[str, object]]) -> str:
    rendered: list[str] = []
    for message in messages:
        fields = message.get("fields", {})
        if not isinstance(fields, dict):
            raise ConversionFailed("invalid FIX fields")
        begin = fields.get("8")
        if isinstance(begin, list):
            begin = begin[0] if begin else ""
        ordered: list[tuple[str, str]] = []
        for tag, field_value in fields.items():
            if tag in {"8", "9", "10"}:
                continue
            if isinstance(field_value, list):
                ordered.extend((str(tag), str(element)) for element in field_value)
            else:
                ordered.append((str(tag), str(field_value)))
        if not any(tag == "35" for tag, _ in ordered):
            raise ConversionFailed("FIX message requires tag 35 (MsgType)")
        body = "".join(f"{tag}={value}\x01" for tag, value in ordered)
        header = f"8={begin}\x01"
        with_length = header + f"9={len(body.encode('utf-8'))}\x01" + body
        checksum = sum(with_length.encode("utf-8")) % 256
        rendered.append(with_length + f"10={checksum:03d}\x01")
    if not rendered:
        raise ConversionFailed("no FIX messages to write")
    return "\n".join(rendered) + "\n"


class FixConverter(Converter):
    name = "fix-convert"
    sources = frozenset({"fix", "json"})
    targets = frozenset({"fix", "json"})
    cost = 3
    note = "Convert FIX protocol tag=value messages to/from JSON"
    pairs = frozenset({("fix", "json"), ("json", "fix")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "fix":
            messages = _parse_fix(_read_text(source))
        elif src == "json":
            try:
                messages = _fix_messages(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(messages, ensure_ascii=False, indent=2) + "\n")
        elif dst == "fix":
            _write_text(target, _write_fix(messages))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (
    QifConverter(), OfxConverter(), Mt940Converter(), LedgerConverter(),
    CamtConverter(), BeancountConverter(), FixConverter(),
):
    register(_converter)


_FINANCE_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_BAI2_LABELS = {
    "01": "file_header", "02": "group_header", "03": "account_identifier",
    "16": "transaction_detail", "49": "account_trailer", "88": "continuation",
    "98": "group_trailer", "99": "file_trailer",
}


def _parse_bai2(text: str) -> dict[str, object]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        code = parts[0]
        if code not in _BAI2_LABELS:
            raise ConversionFailed(f"unknown BAI2 record code: {code}")
        row: dict[str, object] = {
            "code": code,
            "type": _BAI2_LABELS[code],
            "identifier": parts[1] if len(parts) > 1 else "",
        }
        if code == "16":
            row["amount"] = parts[2] if len(parts) > 2 else ""
            row["funds_type"] = parts[4] if len(parts) > 4 else ""
            row["transaction_type"] = parts[5] if len(parts) > 5 else ""
        elif code in {"01", "02"}:
            row["physical_record_length"] = parts[2] if len(parts) > 2 else ""
            row["version"] = parts[4] if len(parts) > 4 else ""
        elif code == "03":
            row["currency"] = parts[2] if len(parts) > 2 else ""
            row["account_number"] = parts[3] if len(parts) > 3 else ""
            row["summary"] = parts[4] if len(parts) > 4 else ""
        rows.append(row)
    if not rows or rows[0]["code"] != "01":
        raise ConversionFailed("BAI2 input must start with a 01 file header record")
    return {"records": rows}


class Bai2Converter(Converter):
    name = "bai2-convert"
    sources = frozenset({"bai2"})
    targets = _FINANCE_REPORTS
    cost = 3
    note = "Inspect BAI2 cash-management statements as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("bai2", target) for target in _FINANCE_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_bai2(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("records",), title="BAI2 Statement")


def _parse_nacha(text: str) -> dict[str, object]:
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith("101"):
        raise ConversionFailed("NACHA input must start with a 101 file header record")
    records: list[dict[str, object]] = []
    for line in lines:
        code = line[0]
        if code == "1":
            kind = "file_header"
            fields = {
                "immediate_destination": line[3:13].strip(),
                "immediate_origin": line[13:23].strip(),
                "file_creation_date": line[23:29].strip(),
                "file_creation_time": line[29:33].strip(),
                "destination_name": line[53:73].strip(),
                "origin_name": line[73:93].strip(),
            }
        elif code == "5":
            kind = "batch_header"
            fields = {
                "service_class_code": line[1:4].strip(),
                "company_name": line[4:20].strip(),
                "company_id": line[20:31].strip(),
                "service_class_name": line[31:34].strip(),
                "company_entry_description": line[34:63].strip(),
                "effective_entry_date": line[69:75].strip(),
            }
        elif code == "6":
            kind = "entry_detail"
            amount = line[29:39].strip()
            fields = {
                "transaction_code": line[1:3].strip(),
                "rdfi_identification": line[3:12].strip(),
                "dfi_account_number": line[12:29].strip(),
                "amount": f"{amount[:-2]}.{amount[-2:]}" if amount.isdigit() and len(amount) >= 3 else amount,
                "individual_name": line[39:54].strip(),
                "trace_number": line[87:94].strip(),
            }
        elif code == "7":
            kind = "addenda"
            fields = {"addenda_type_code": line[1:3].strip(), "payment_detail": line[3:76].strip()}
        elif code == "8":
            kind = "batch_control"
            fields = {
                "service_class_code": line[1:4].strip(),
                "entry_count": line[4:10].strip(),
                "batch_debit": line[10:20].strip(),
                "batch_credit": line[20:30].strip(),
            }
        elif code == "9":
            kind = "file_control"
            fields = {
                "batch_count": line[1:7].strip(),
                "block_count": line[7:13].strip(),
                "entry_count": line[13:21].strip(),
                "file_debit": line[21:31].strip(),
                "file_credit": line[31:41].strip(),
            }
        else:
            raise ConversionFailed(f"unknown NACHA record code: {code}")
        records.append({"code": code, "type": kind, **fields})
    return {"records": records}


class NachaConverter(Converter):
    name = "nacha-convert"
    sources = frozenset({"nacha"})
    targets = _FINANCE_REPORTS
    cost = 3
    note = "Inspect NACHA ACH files as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("nacha", target) for target in _FINANCE_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_nacha(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("records",), title="NACHA ACH File")


register(Bai2Converter())
register(NachaConverter())
