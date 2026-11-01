"""The committed API contract must match the code: change an endpoint, regenerate the file (scripts/export_openapi.py)."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("export_openapi", ROOT / "scripts" / "export_openapi.py")
export_openapi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_openapi)


def test_contract_file_matches_the_running_app():
    from main import app

    committed = json.loads(export_openapi.CONTRACT.read_text(encoding="utf-8"))
    fresh = app.openapi()
    missing = sorted(set(fresh["paths"]) - set(committed["paths"]))
    stale = sorted(p for p in fresh["paths"] if p in committed["paths"] and fresh["paths"][p] != committed["paths"][p])
    removed = sorted(set(committed["paths"]) - set(fresh["paths"]))
    assert not (missing or stale or removed), (
        f"openapi-mvp-v1.json is out of date. Missing: {missing}. Changed: {stale}. No longer in the app: {removed}. "
        "Run `python scripts/export_openapi.py` and commit the result."
    )
    assert committed["components"] == fresh["components"]


def test_new_endpoints_are_documented():
    committed = json.loads(export_openapi.CONTRACT.read_text(encoding="utf-8"))["paths"]
    for path in ("/api/v1/cases/{case_id}/merge", "/api/v1/cases/{case_id}/qr", "/api/v1/cases/{case_id}/share/check", "/api/v1/patterns/timeline"):
        assert path in committed, path
