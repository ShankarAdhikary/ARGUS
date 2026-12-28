"""CSV source coordinates must survive the asynchronous graph write."""

import json
from unittest.mock import MagicMock

import pytest

import worker


@pytest.mark.parametrize("kind,record,relationship", [
    ("cdr", {"call_id": "SYN-C1", "caller": "9876543210", "receiver": "9123456789",
             "timestamp": "2026-12-28T10:00:00+05:30", "duration_sec": 4, "source_line": 3}, "CALLED"),
    ("financial", {"transaction_id": "SYN-T1", "account_id": "SYNTH001", "counterparty_account": "SYNTH002",
                   "timestamp": "2026-12-28T10:00:00+05:30", "amount": 10.0, "direction": "outgoing",
                   "source_line": 4}, "TRANSACTED_WITH"),
])
def test_worker_keeps_source_file_and_row_on_relationship(monkeypatch, kind, record, relationship):
    event = {"job_id": "synthetic-job", "dataset_type": kind, "filename": "synthetic.csv",
             "storage_path": "normalized/synthetic.json", "source_file_id": "raw/synthetic.csv"}
    queue = iter([(None, json.dumps(event).encode()), KeyboardInterrupt()])

    def next_item(*_args, **_kwargs):
        item = next(queue)
        if isinstance(item, BaseException):
            raise item
        return item

    response = MagicMock()
    response.read.return_value = json.dumps([record]).encode()
    session = MagicMock()
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(worker, "neo4j_driver", driver)
    monkeypatch.setattr(worker.redis_client, "blpop", next_item)
    monkeypatch.setattr(worker.minio_client, "get_object", lambda *_: response)
    monkeypatch.setattr(worker, "ensure_schema", lambda *_: None)
    monkeypatch.setattr(worker, "update_job", lambda *_: None)
    monkeypatch.setattr(worker, "check_and_fire_alerts", lambda *_: None)
    monkeypatch.setattr(worker.time, "sleep", lambda *_: None)
    with pytest.raises(KeyboardInterrupt):
        worker.process_queue()
    query, params = session.run.call_args.args[0], session.run.call_args.kwargs
    assert relationship in query
    assert params["source_file_id"] == "raw/synthetic.csv" and params["source_line"] == record["source_line"]
