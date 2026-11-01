#!/usr/bin/env python3
"""Validate the neutral envelope emitted by a future external ARGUS adapter.

This is an offline contract check. It does not connect to ARGUS or any agency
system and it never writes accepted records into the platform.

Input is a JSON array of envelopes:
{
  "source_system": "agency-feed",
  "source_record_id": "FIR-123",
  "schema_version": "2026-01",
  "jurisdiction": "Central District",
  "received_at": "2026-11-03T10:00:00Z",
  "record_hash": "<sha256>",
  "payload": {...}
}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REQUIRED = (
    "source_system",
    "source_record_id",
    "schema_version",
    "jurisdiction",
    "received_at",
    "record_hash",
    "payload",
)


def _payload_hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def validate(
    records: Any,
    jurisdiction: str | None = None,
    schema_version: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    accepted: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    if not isinstance(records, list):
        return [], ["fixture must be a JSON array"]

    for index, record in enumerate(records):
        prefix = f"record {index}"
        if not isinstance(record, dict):
            errors.append(f"{prefix}: envelope must be an object")
            continue
        missing = [key for key in REQUIRED if key not in record]
        if missing:
            errors.append(f"{prefix}: missing {', '.join(missing)}")
            continue
        values = {key: record[key] for key in REQUIRED}
        if any(not isinstance(values[key], str) or not values[key].strip() for key in REQUIRED if key != "payload"):
            errors.append(f"{prefix}: envelope identifiers and metadata must be non-empty strings")
            continue
        if not isinstance(values["payload"], dict):
            errors.append(f"{prefix}: payload must be an object")
            continue
        if jurisdiction and values["jurisdiction"] != jurisdiction:
            errors.append(f"{prefix}: jurisdiction is outside the requested scope")
            continue
        if schema_version and values["schema_version"] != schema_version:
            errors.append(f"{prefix}: unsupported schema_version {values['schema_version']!r}")
            continue
        expected_hash = _payload_hash(values["payload"])
        if values["record_hash"].lower() != expected_hash:
            errors.append(f"{prefix}: record_hash does not match the canonical payload")
            continue
        key = (values["source_system"], values["source_record_id"], values["schema_version"])
        if key in seen:
            errors.append(f"{prefix}: duplicate idempotency key {':'.join(key)}")
            continue
        seen.add(key)
        accepted.append(record)
    return accepted, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--jurisdiction", help="Reject envelopes outside this jurisdiction.")
    parser.add_argument("--schema-version", help="Require this approved adapter schema version.")
    args = parser.parse_args()
    try:
        records = json.loads(args.fixture.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Unable to read fixture: {exc}", file=sys.stderr)
        return 2
    accepted, errors = validate(records, args.jurisdiction, args.schema_version)
    print(json.dumps({"accepted": len(accepted), "rejected": len(errors), "errors": errors}, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
