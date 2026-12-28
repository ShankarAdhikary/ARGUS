"""Review-first OCR of case-attached FIR scans."""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

import evidence
import ocr_fir
from auth_security import require_role
from evidence_api import _authorize_case
from platform_api import log_action

router = APIRouter(prefix="/api/v1", tags=["ingestion"])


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
    log_action(current_user, action="ocr_case_scan", resource=f"case:{case_id}", justification=justification,
               extra={"file_sha256": checksum, "pages": result["pages"], "lines": len(result["lines"]),
                      "ledger_row_hash": ledger["row_hash"]})
    return {**result, "source_file_id": file_id, "file_sha256": checksum,
            "message": "Machine OCR may contain errors. Review every line against the scan before using it as evidence."}
