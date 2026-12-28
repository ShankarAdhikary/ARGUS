"""Offline OCR keeps page and line provenance and never auto-ingests case text."""

import asyncio
import subprocess
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import ocr_fir
import scan_api


TSV = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tconf\ttext\n"
       "5\t1\t1\t1\t1\t1\t90\tঅভিযুক্ত\n"
       "5\t1\t1\t1\t1\t2\t80\tরমেশ\n"
       "5\t1\t1\t1\t2\t1\t70\tधारा\n"
       "5\t1\t1\t1\t2\t2\t90\t३७६\n")


def test_png_ocr_returns_reviewable_source_lines(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, TSV, "")

    monkeypatch.setattr(ocr_fir.subprocess, "run", fake_run)
    result = ocr_fir.extract_scan(b"\x89PNG\r\n\x1a\nsynthetic", "hin+ben")
    assert result["review_required"] is True and result["pages"] == 1
    assert result["lines"] == [
        {"page": 1, "line": 1, "text": "অভিযুক্ত রমেশ", "confidence": 0.85},
        {"page": 1, "line": 2, "text": "धारा ३७६", "confidence": 0.8},
    ]
    assert calls[0][0] == "tesseract" and calls[0][calls[0].index("-l") + 1] == "hin+ben"


def test_pdf_page_limit_and_invalid_type_are_rejected(monkeypatch):
    monkeypatch.setattr(ocr_fir, "_run", lambda args, timeout: "Pages: 11\n")
    with pytest.raises(ocr_fir.OcrError, match="1 to 10"):
        ocr_fir.extract_scan(b"%PDF-synthetic")
    with pytest.raises(ocr_fir.OcrError, match="PDF, PNG or JPEG"):
        ocr_fir.extract_scan(b"TIFF-synthetic")


def test_missing_offline_engine_is_reported_without_network_fallback(monkeypatch):
    monkeypatch.setattr(ocr_fir.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(ocr_fir.OcrUnavailable, match="Offline OCR"):
        ocr_fir.extract_scan(b"\xff\xd8\xffsynthetic")


def test_case_access_is_checked_before_reading_scan(monkeypatch):
    monkeypatch.setattr(scan_api, "_authorize_case", lambda *a: (_ for _ in ()).throw(HTTPException(403, "Foreign case")))
    extractor = MagicMock()
    monkeypatch.setattr(scan_api.ocr_fir, "extract_scan", extractor)

    class UnreadFile:
        async def read(self, _limit):
            raise AssertionError("Case access must be checked first")

    with pytest.raises(HTTPException) as denied:
        asyncio.run(scan_api.ocr_case_scan(file=UnreadFile(), case_id="synthetic-foreign-case", language="eng",
                                            justification=None, current_user={"role": "investigator", "jurisdiction": "Central District"}))
    assert denied.value.status_code == 403 and not extractor.called
