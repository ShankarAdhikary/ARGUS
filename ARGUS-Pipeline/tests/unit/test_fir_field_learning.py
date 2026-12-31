"""Review-gated FIR learning must preserve document splits and reject bad labels."""

from pathlib import Path
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

import fir_field_model
import scan_api


def test_public_split_keeps_all_fields_from_one_scan_together():
    rows = [{"document": f"scan-{i}.jpg", "text": f"sample-{i}-{label}", "label": label}
            for i in range(100) for label in fir_field_model.LABELS]
    train, holdout = fir_field_model.split_documents(rows)
    assert not {row["document"] for row in train} & {row["document"] for row in holdout}
    assert {row["label"] for row in holdout} == set(fir_field_model.LABELS)


def test_review_requires_every_original_line_and_known_labels():
    source = {"lines": [{"page": 1, "line": 1}, {"page": 1, "line": 2}]}
    base = {"case_id": "00000000-0000-0000-0000-000000000001", "source_file_id": "ocr/source",
            "file_sha256": "a" * 64}
    incomplete = scan_api.FirReview(**base, lines=[{"page": 1, "line": 1, "text": "checked", "field": "year"}])
    with pytest.raises(HTTPException, match="Review every OCR line"):
        scan_api._save_review(incomplete, {"employee_id": "A1"}, source, "Central")
    unknown = scan_api.FirReview(**base, lines=[{"page": 1, "line": 1, "text": "checked", "field": "accused"},
                                                {"page": 1, "line": 2, "text": "checked", "field": None}])
    with pytest.raises(HTTPException, match="Unknown FIR field"):
        scan_api._save_review(unknown, {"employee_id": "A1"}, source, "Central")


def test_review_insert_uses_case_scope_and_preserves_other_label(monkeypatch):
    source = {"lines": [{"page": 1, "line": 1}, {"page": 1, "line": 2}]}
    payload = scan_api.FirReview(case_id="00000000-0000-0000-0000-000000000001",
                                 source_file_id="ocr/source", file_sha256="a" * 64,
                                 lines=[{"page": 1, "line": 1, "text": " 2019 ", "field": "year"},
                                        {"page": 1, "line": 2, "text": "Other text", "field": None}])

    class Cursor:
        def execute(self, query, params):
            assert "RETURNING review_id" in query
            assert params[3] == "Central"
            assert '"label": null' in params[5]

        def fetchone(self):
            return {"review_id": "review-1"}

    @contextmanager
    def fake_cursor(commit=False):
        assert commit
        yield Cursor()

    monkeypatch.setattr(scan_api, "get_cursor", fake_cursor)
    review_id, fields = scan_api._save_review(payload, {"employee_id": "A1"}, source, "Central")
    assert review_id == "review-1"
    assert fields[0]["text"] == "2019" and fields[1]["label"] is None


def test_public_parser_rejects_wrong_dataset_shape(tmp_path: Path):
    source = tmp_path / "FIR_details.json"
    source.write_text('{"not": "annotations"}', encoding="utf-8")
    with pytest.raises(ValueError, match="must be a list"):
        fir_field_model.public_rows(source)


def test_suggestions_abstain_without_trained_baseline(monkeypatch):
    monkeypatch.setattr(fir_field_model, "load", lambda jurisdiction=None: None)
    assert fir_field_model.suggest([{"page": 1, "line": 1, "text": "Unknown"}], "Central") == []


def test_review_source_keeps_same_content_uploads_distinct():
    case_id = "00000000-0000-0000-0000-000000000001"
    checksum = "a" * 64
    first = scan_api._review_source_key(case_id, checksum, "ocr/aaaaaaaa-first.pdf")
    second = scan_api._review_source_key(case_id, checksum, "ocr/aaaaaaaa-second.pdf")
    assert first != second
    assert first == scan_api._review_source_key(case_id, checksum, "ocr/aaaaaaaa-first.pdf")
