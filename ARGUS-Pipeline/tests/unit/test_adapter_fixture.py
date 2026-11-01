import hashlib
import json

from scripts.validate_adapter_fixture import validate


def envelope(payload=None, **overrides):
    payload = payload or {"fir_id": "FIR-001", "station": "Central Police Station"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    record = {
        "source_system": "fixture",
        "source_record_id": "FIR-001",
        "schema_version": "2026-01",
        "jurisdiction": "Central District",
        "received_at": "2026-11-03T10:00:00Z",
        "record_hash": hashlib.sha256(encoded).hexdigest(),
        "payload": payload,
    }
    return {**record, **overrides}


def test_valid_envelope_is_accepted():
    accepted, errors = validate([envelope()], jurisdiction="Central District")

    assert len(accepted) == 1
    assert errors == []


def test_tampered_payload_hash_is_rejected():
    accepted, errors = validate([envelope(record_hash="0" * 64)])

    assert accepted == []
    assert "record_hash" in errors[0]


def test_out_of_scope_jurisdiction_is_rejected():
    accepted, errors = validate([envelope(jurisdiction="North District")], jurisdiction="Central District")

    assert accepted == []
    assert "outside the requested scope" in errors[0]


def test_duplicate_source_key_is_rejected():
    accepted, errors = validate([envelope(), envelope()])

    assert len(accepted) == 1
    assert "duplicate idempotency key" in errors[0]


def test_unapproved_schema_version_is_rejected():
    accepted, errors = validate([envelope()], schema_version="2027-01")

    assert accepted == []
    assert "unsupported schema_version" in errors[0]
