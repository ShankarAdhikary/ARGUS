"""Strict adapters for common CDR and bank CSV exports. An invalid row rejects the whole file."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 10_000
_IST = ZoneInfo("Asia/Kolkata")


class ImportErrorRows(ValueError):
    def __init__(self, errors: list[dict]):
        super().__init__("CSV contains invalid rows")
        self.errors = errors


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def _pick(row: dict, *aliases: str) -> str:
    return next((str(row[a]).strip() for a in aliases if a in row and row[a] is not None and str(row[a]).strip()), "")


def _timestamp(row: dict) -> str:
    value = _pick(row, "timestamp", "datetime", "calldatetime", "transactiondatetime", "transactiondate", "calldate", "date")
    clock = _pick(row, "calltime", "transactiontime", "time")
    if value and clock and "T" not in value and " " not in value:
        value += " " + clock
    for pattern in (None, "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if pattern is None else datetime.strptime(value, pattern)
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=_IST)).isoformat()
        except ValueError:
            continue
    raise ValueError("missing or invalid date/time (use ISO or DD/MM/YYYY)")


def _phone(value: str, field: str) -> str:
    digits = re.sub(r"[\s+()\-]", "", value)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        raise ValueError(f"{field} must be a 10-digit Indian mobile number")
    return digits


def _account(value: str, field: str) -> str:
    compact = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{6,34}", compact):
        raise ValueError(f"{field} must be 6 to 34 letters/digits")
    return compact


def _cdr(row: dict, number: int) -> dict:
    caller = _phone(_pick(row, "caller", "callingnumber", "anumber", "fromnumber", "source"), "caller")
    receiver = _phone(_pick(row, "receiver", "callednumber", "bnumber", "tonumber", "destination"), "receiver")
    timestamp = _timestamp(row)
    duration = _pick(row, "durationsec", "durationseconds", "duration", "callduration") or "0"
    if not duration.isdecimal() or int(duration) > 86_400:
        raise ValueError("duration must be 0 to 86400 seconds")
    call_id = _pick(row, "callid", "recordid", "cdrid") or hashlib.sha256(f"{number}|{caller}|{receiver}|{timestamp}".encode()).hexdigest()[:24]
    return {"call_id": call_id, "caller": caller, "receiver": receiver, "timestamp": timestamp,
            "duration_sec": int(duration), "source_line": number}


def _bank(row: dict, number: int) -> dict:
    account = _account(_pick(row, "accountid", "accountnumber", "accountno", "fromaccount"), "account")
    counterparty = _account(_pick(row, "counterpartyaccount", "beneficiaryaccount", "payeeaccount", "toaccount"), "counterparty account")
    timestamp = _timestamp(row)
    debit = _pick(row, "debit", "withdrawal")
    credit = _pick(row, "credit", "deposit")
    amount_text = _pick(row, "amount", "transactionamount")
    direction = _pick(row, "direction", "type").lower()
    if debit and credit:
        raise ValueError("both debit and credit are populated")
    if debit or credit:
        amount_text, direction = (debit, "outgoing") if debit else (credit, "incoming")
    if direction in {"dr", "debit", "withdrawal"}:
        direction = "outgoing"
    if direction in {"cr", "credit", "deposit"}:
        direction = "incoming"
    if direction not in {"incoming", "outgoing"}:
        raise ValueError("direction must be debit/credit or incoming/outgoing")
    try:
        amount = Decimal(amount_text.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError("amount is missing or invalid") from exc
    if not amount.is_finite() or amount <= 0 or amount > 1_000_000_000_000:
        raise ValueError("amount must be positive and within the import limit")
    transaction_id = _pick(row, "transactionid", "txnid", "utr", "referenceno", "reference")
    if not transaction_id:
        transaction_id = hashlib.sha256(f"{number}|{account}|{counterparty}|{timestamp}|{amount}".encode()).hexdigest()[:24]
    return {"transaction_id": transaction_id, "account_id": account, "counterparty_account": counterparty,
            "timestamp": timestamp, "amount": float(amount), "direction": direction,
            "currency": _pick(row, "currency") or "INR", "bank": _pick(row, "bank", "bankname") or None,
            "holder_name": _pick(row, "holdername", "accountholder") or None, "source_line": number}


def parse_csv(data: bytes, kind: str) -> list[dict]:
    if kind not in {"cdr", "bank"}:
        raise ValueError("Unknown import type")
    if not data or len(data) > MAX_BYTES:
        raise ImportErrorRows([{"line": 0, "error": "CSV must be nonempty and at most 10 MB"}])
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportErrorRows([{"line": 0, "error": "CSV must be UTF-8"}]) from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames or len(reader.fieldnames) != len(set(_key(h) for h in reader.fieldnames)):
        raise ImportErrorRows([{"line": 1, "error": "CSV headers are missing or duplicated"}])
    rows, errors = [], []
    convert = _cdr if kind == "cdr" else _bank
    for number, raw in enumerate(reader, 2):
        if number - 1 > MAX_ROWS:
            errors.append({"line": number, "error": f"maximum {MAX_ROWS} data rows"})
            break
        if None in raw:
            errors.append({"line": number, "error": "too many columns"})
            continue
        normalized = {_key(header): value for header, value in raw.items()}
        try:
            rows.append(convert(normalized, number))
        except ValueError as exc:
            errors.append({"line": number, "error": str(exc)})
    if not rows and not errors:
        errors.append({"line": 2, "error": "CSV has no data rows"})
    if errors:
        raise ImportErrorRows(errors[:100])
    return rows
