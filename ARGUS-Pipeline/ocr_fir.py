"""Offline OCR for reviewed FIR scans. No model downloads or network calls."""

from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import tempfile
from pathlib import Path

MAX_SCAN_BYTES = 20 * 1024 * 1024
MAX_PAGES = 10
LANGUAGES = {"eng", "hin", "ben", "eng+hin", "eng+ben", "hin+ben", "eng+hin+ben"}


class OcrError(ValueError):
    pass


class OcrUnavailable(RuntimeError):
    pass


def _kind(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    raise OcrError("Upload a PDF, PNG or JPEG scan.")


def _run(args: list[str], timeout: int) -> str:
    try:
        completed = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False,
                                   env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise OcrUnavailable("Offline OCR tools are unavailable or timed out.") from exc
    if completed.returncode:
        raise OcrUnavailable("Offline OCR could not process this scan. Check the installed language packs.")
    return completed.stdout


def _lines(tsv: str, page: int) -> list[dict]:
    grouped: dict[tuple[str, str, str], list[tuple[str, float]]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        word = (row.get("text") or "").strip()
        if not word or row.get("level") != "5":
            continue
        try:
            confidence = float(row["conf"])
        except (TypeError, ValueError):
            continue
        if confidence < 0:
            continue
        key = (row.get("block_num", ""), row.get("par_num", ""), row.get("line_num", ""))
        grouped.setdefault(key, []).append((word, confidence))
    return [{"page": page, "line": index, "text": " ".join(word for word, _ in words),
             "confidence": round(sum(score for _, score in words) / len(words) / 100, 2)}
            for index, words in enumerate(grouped.values(), 1)]


def extract_scan(data: bytes, language: str = "eng+hin+ben") -> dict:
    if not data or len(data) > MAX_SCAN_BYTES:
        raise OcrError("Scan must be nonempty and at most 20 MB.")
    if language not in LANGUAGES:
        raise OcrError("Choose English, Hindi, Bangla or a supported combination.")
    kind = _kind(data)
    with tempfile.TemporaryDirectory(prefix="argus-ocr-") as directory:
        source = Path(directory) / f"scan.{kind}"
        source.write_bytes(data)
        pages: list[Path] = []
        if kind == "pdf":
            info = _run(["pdfinfo", str(source)], 15)
            match = re.search(r"^Pages:\s*(\d+)\s*$", info, re.MULTILINE)
            if not match or not 1 <= int(match.group(1)) <= MAX_PAGES:
                raise OcrError(f"PDF must have 1 to {MAX_PAGES} pages.")
            for page in range(1, int(match.group(1)) + 1):
                output = Path(directory) / f"page-{page}"
                _run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-scale-to", "2500",
                      "-png", str(source), str(output)], 30)
                pages.append(output.with_suffix(".png"))
        else:
            pages.append(source)
        lines = [line for page, image in enumerate(pages, 1)
                 for line in _lines(_run(["tesseract", str(image), "stdout", "-l", language, "--psm", "6", "tsv"], 30), page)]
    if not lines:
        raise OcrError("No readable text found. Review the scan quality or language choice.")
    return {"text": "\n".join(line["text"] for line in lines), "lines": lines, "pages": len(pages),
            "language": language, "review_required": True}
