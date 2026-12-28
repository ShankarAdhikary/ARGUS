"""Synthetic CDR and bank exports; invalid rows reject the whole import with line numbers."""

import pytest
import asyncio
from io import BytesIO
from unittest.mock import MagicMock
from fastapi import HTTPException, UploadFile

from tabular_import import ImportErrorRows, parse_csv
import import_api


def test_common_cdr_columns_and_indian_local_time():
    csv = ("A Number,B Number,Call Date,Call Time,Duration (sec),Record ID\n"
           "+91 98765 43210,9123456789,28/12/2026,09:15:30,45,SYN-CDR-1\n")
    assert parse_csv(csv.encode(), "cdr") == [{"call_id": "SYN-CDR-1", "caller": "9876543210",
        "receiver": "9123456789", "timestamp": "2026-12-28T09:15:30+05:30", "duration_sec": 45, "source_line": 2}]


def test_bank_debit_credit_and_utr_mapping():
    csv = ("Account No,Beneficiary Account,Transaction Date,Debit,Credit,UTR,Bank Name\n"
           "SYNTH001,SYNTH002,28/12/2026 11:00,1250.50,,SYN-UTR-1,Synthetic Bank\n")
    row = parse_csv(csv.encode(), "bank")[0]
    assert (row["account_id"], row["counterparty_account"], row["transaction_id"]) == ("SYNTH001", "SYNTH002", "SYN-UTR-1")
    assert row["direction"] == "outgoing" and row["amount"] == 1250.5 and row["source_line"] == 2


def test_bad_rows_are_numbered_and_nothing_is_returned():
    csv = ("Caller,Receiver,Timestamp,Duration\n"
           "9876543210,9123456789,2026-12-28T09:00:00+05:30,5\n"
           "123,9123456789,2026-12-28,5\n"
           "9876543210,9123456789,not-a-date,5\n")
    with pytest.raises(ImportErrorRows) as bad:
        parse_csv(csv.encode(), "cdr")
    assert [e["line"] for e in bad.value.errors] == [3, 4]
    assert "caller" in bad.value.errors[0]["error"]


def test_bank_rejects_ambiguous_debit_and_credit():
    csv = ("Account No,Beneficiary Account,Transaction Date,Debit,Credit\n"
           "SYNTH001,SYNTH002,28/12/2026,100,200\n")
    with pytest.raises(ImportErrorRows) as bad:
        parse_csv(csv.encode(), "bank")
    assert bad.value.errors == [{"line": 2, "error": "both debit and credit are populated"}]


def test_utf8_bom_and_empty_file():
    csv = "Caller,Receiver,Timestamp\n9876543210,9123456789,2026-12-28\n"
    assert len(parse_csv(b"\xef\xbb\xbf" + csv.encode(), "cdr")) == 1
    with pytest.raises(ImportErrorRows) as bad:
        parse_csv(b"", "cdr")
    assert bad.value.errors[0]["line"] == 0


def test_api_rejects_bad_rows_before_storing_or_queueing(monkeypatch):
    import main
    monkeypatch.setattr(import_api, "_authorize_case", lambda *a: None)
    put = MagicMock()
    queue = MagicMock()
    monkeypatch.setattr(main, "_put_object", put)
    monkeypatch.setattr(main, "_queue_job", queue)
    file = UploadFile(filename="synthetic_cdr.csv", file=BytesIO(b"Caller,Receiver,Timestamp\n123,9123456789,2026-12-28\n"))
    user = {"role": "admin", "jurisdiction": "State HQ", "full_name": "Synthetic Officer"}
    with pytest.raises(HTTPException) as bad:
        asyncio.run(import_api.import_case_csv("cdr", file, "synthetic-case", None, user))
    assert bad.value.status_code == 422 and bad.value.detail["errors"][0]["line"] == 2
    assert not put.called and not queue.called


def test_api_queues_validated_rows_with_source_file(monkeypatch):
    import main
    monkeypatch.setattr(import_api, "_authorize_case", lambda *a: None)
    monkeypatch.setattr(import_api.evidence, "record_upload", lambda *a: {"row_hash": "synthetic-ledger-hash"})
    monkeypatch.setattr(import_api, "log_action", MagicMock())
    put = MagicMock()
    queue = MagicMock()
    monkeypatch.setattr(main, "_put_object", put)
    monkeypatch.setattr(main, "_queue_job", queue)
    csv = b"Caller,Receiver,Timestamp\n9876543210,9123456789,2026-12-28\n"
    file = UploadFile(filename="synthetic_cdr.csv", file=BytesIO(csv))
    user = {"role": "admin", "jurisdiction": "State HQ", "full_name": "Synthetic Officer"}
    result = asyncio.run(import_api.import_case_csv("cdr", file, "synthetic-case", None, user))
    assert result["status"] == "queued" and result["rows"] == 1
    assert put.call_count == 2 and queue.call_count == 1
    event = queue.call_args.args[0]
    assert event["source_file_id"] == result["source_file_id"] and event["jurisdiction"] == "State HQ"
