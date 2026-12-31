"""Review-first OCR of case-attached FIR scans."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

import evidence
import fir_field_model
import ocr_fir
from auth_security import require_role
from db import get_cursor
from evidence_api import _authorize_case
from platform_api import log_action

router = APIRouter(prefix="/api/v1", tags=["ingestion"])


def _case_jurisdiction(case_id: str) -> str:
    with get_cursor() as cur:
        cur.execute("SELECT jurisdiction FROM cases WHERE case_id = %s::uuid", (case_id,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    return row["jurisdiction"]


def _review_source_key(case_id: str, checksum: str, file_id: str) -> str:
    # A case can upload identical bytes under different filenames. Keep each
    # OCR record tied to the file ID returned for that particular upload.
    file_id_digest = hashlib.sha256(file_id.encode()).hexdigest()[:20]
    return f"ocr-review/{case_id}/{checksum}-{file_id_digest}.json"


@router.post("/ingest/ocr")
async def ocr_case_scan(
    file: UploadFile = File(...),
    case_id: str = Form(...),
    language: str = Form(default="eng+hin+ben"),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor")),
):
    """Extract text and source lines locally. The officer must review the result; this never queues graph ingestion."""
    await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
    jurisdiction = await asyncio.to_thread(_case_jurisdiction, case_id)
    data = await file.read(ocr_fir.MAX_SCAN_BYTES + 1)
    try:
        result = await asyncio.to_thread(ocr_fir.extract_scan, data, language)
    except ocr_fir.OcrError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ocr_fir.OcrUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    checksum = hashlib.sha256(data).hexdigest()
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "scan").name)[:100] or "scan"
    file_id = f"ocr/{checksum[:16]}-{filename}"
    import main  # reuse the local MinIO client without creating a second connection at import time

    main._put_object(file_id, data, file.content_type or "application/octet-stream")
    ledger = await asyncio.to_thread(evidence.record_upload, file_id, data, current_user["full_name"], case_id,
                                     filename, file.content_type)
    review_source = _review_source_key(case_id, checksum, file_id)
    main._put_object(review_source, json.dumps({"source_file_id": file_id, "file_sha256": checksum,
                                               "lines": result["lines"]}).encode(), "application/json")
    suggestions = await asyncio.to_thread(fir_field_model.suggest, result["lines"], jurisdiction)
    log_action(current_user, action="ocr_case_scan", resource=f"case:{case_id}", justification=justification,
               extra={"file_sha256": checksum, "pages": result["pages"], "lines": len(result["lines"]),
                      "ledger_row_hash": ledger["row_hash"]})
    return {**result, "source_file_id": file_id, "file_sha256": checksum, "field_suggestions": suggestions,
            "message": "Machine OCR may contain errors. Review every line against the scan before using it as evidence."}


class ReviewedLine(BaseModel):
    page: int = Field(ge=1, le=ocr_fir.MAX_PAGES)
    line: int = Field(ge=1, le=1000)
    text: str = Field(min_length=1, max_length=500)
    field: str | None = None


class FirReview(BaseModel):
    case_id: str
    source_file_id: str
    file_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    justification: str | None = Field(default=None, max_length=1000)
    lines: list[ReviewedLine] = Field(min_length=1, max_length=1000)


def _save_review(payload: FirReview, user: dict, source: dict, jurisdiction: str) -> tuple[str, list[dict]]:
    expected = {(row["page"], row["line"]) for row in source["lines"]}
    received = [(row.page, row.line) for row in payload.lines]
    if len(received) != len(expected) or set(received) != expected:
        raise HTTPException(status_code=422, detail="Review every OCR line exactly once.")
    if any(row.field is not None and row.field not in fir_field_model.LABELS for row in payload.lines):
        raise HTTPException(status_code=422, detail="Unknown FIR field label.")
    fields = [{"page": row.page, "line": row.line, "text": row.text.strip(), "label": row.field}
              for row in payload.lines]
    if any(not row["text"] for row in fields):
        raise HTTPException(status_code=422, detail="Reviewed lines cannot be blank.")
    with get_cursor(commit=True) as cur:
        cur.execute("""INSERT INTO fir_field_reviews
            (case_id, source_file_id, source_sha256, jurisdiction, reviewed_by, fields)
            VALUES (%s::uuid, %s, %s, %s, %s, %s::jsonb)
            RETURNING review_id""",
            (payload.case_id, payload.source_file_id, payload.file_sha256, jurisdiction,
             user["employee_id"], json.dumps(fields)))
        row = cur.fetchone()
    return str(row["review_id"]), fields


def _retrain(jurisdiction: str) -> dict:
    annotations = fir_field_model.MODEL_DIR / "FIR_details.json"
    if not annotations.is_file():
        return {"status": "waiting_for_public_annotations"}
    if fir_field_model.load() is None:
        fir_field_model.train_public(annotations)
    with get_cursor() as cur:
        cur.execute("""SELECT DISTINCT ON (case_id, source_sha256) review_id, fields
            FROM fir_field_reviews WHERE jurisdiction = %s
            ORDER BY case_id, source_sha256, reviewed_at DESC, review_id DESC""", (jurisdiction,))
        rows = cur.fetchall()
    reviewed = [{"document": str(row["review_id"]), **field}
                for row in rows for field in row["fields"]]
    return fir_field_model.retrain_from_reviews(annotations, jurisdiction, reviewed)


@router.post("/fir-fields/review")
async def review_fir_fields(
    payload: FirReview,
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor")),
):
    """Save officer-corrected OCR labels, then train and gate a local candidate automatically."""
    await asyncio.to_thread(_authorize_case, payload.case_id, payload.justification, current_user)
    jurisdiction = await asyncio.to_thread(_case_jurisdiction, payload.case_id)
    import main
    key = _review_source_key(payload.case_id, payload.file_sha256, payload.source_file_id)
    try:
        response = main.minio_client.get_object(main.BUCKET_NAME, key)
        try:
            source = json.loads(response.read())
        finally:
            response.close()
            response.release_conn()
    except Exception as exc:
        raise HTTPException(status_code=404, detail="OCR source not found for this case.") from exc
    if source.get("source_file_id") != payload.source_file_id or source.get("file_sha256") != payload.file_sha256:
        raise HTTPException(status_code=422, detail="OCR source does not match the review.")
    review_id, fields = await asyncio.to_thread(_save_review, payload, current_user, source, jurisdiction)
    log_action(current_user, action="fir_field_review", resource=f"case:{payload.case_id}", justification=payload.justification,
               extra={"review_id": review_id, "source_sha256": payload.file_sha256,
                      "labelled_fields": sum(bool(row["label"]) for row in fields)})
    try:
        training = await asyncio.to_thread(_retrain, jurisdiction)
    except Exception:
        training = {"status": "training_failed", "message": "Review saved; model training needs administrator attention."}
    log_action(current_user, action="fir_model_update", resource=f"case:{payload.case_id}",
               extra={"review_id": review_id, "training_status": training["status"],
                      "holdout_macro_f1": training.get("holdout", {}).get("macro_f1")})
    return {"status": "review_saved", "review_id": review_id, "training": training,
            "message": "Reviewed labels saved. Suggestions remain unverified until an officer checks each FIR."}
