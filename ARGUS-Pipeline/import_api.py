"""Case-attached CSV adapters for CDR and bank exports."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

import evidence
from auth_security import require_role
from evidence_api import _authorize_case
from platform_api import log_action
from request_context import may_cross_jurisdiction
from tabular_import import ImportErrorRows, MAX_BYTES, parse_csv

router = APIRouter(prefix="/api/v1/import", tags=["ingestion"])


@router.post("/{kind}")
async def import_case_csv(
    kind: Literal["cdr", "bank"],
    file: UploadFile = File(...),
    case_id: str = Form(...),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(require_role("admin", "supervisor")),
):
    """Validate every row before queuing. Imports are state-level until district record ownership is enforced."""
    if not may_cross_jurisdiction(current_user):
        raise HTTPException(status_code=403, detail="State-level scope is required for CDR and bank imports.")
    await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
    raw = await file.read(MAX_BYTES + 1)
    try:
        rows = parse_csv(raw, kind)
    except ImportErrorRows as exc:
        raise HTTPException(status_code=422, detail={"message": "CSV rejected; no rows were imported.", "errors": exc.errors}) from exc
    import main  # use the same local MinIO and Redis connections as the existing ingestion route

    original_hash = hashlib.sha256(raw).hexdigest()
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "statement.csv").name)[:100] or "statement.csv"
    source_file_id = f"raw/{kind}/{original_hash[:16]}-{filename}"
    normalized = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    normalized_hash = hashlib.sha256(normalized).hexdigest()
    storage_path = f"normalized/{kind}/{normalized_hash}.json"
    main._put_object(source_file_id, raw, "text/csv")
    ledger = await asyncio.to_thread(evidence.record_upload, source_file_id, raw, current_user["full_name"], case_id,
                                     filename, "text/csv")
    main._put_object(storage_path, normalized, "application/json")
    job_id = str(uuid.uuid4())
    main._queue_job({"job_id": job_id, "dataset_type": "cdr" if kind == "cdr" else "financial",
                     "filename": filename, "storage_path": storage_path, "sha256": normalized_hash,
                     "record_count": len(rows), "jurisdiction": current_user["jurisdiction"],
                     "case_id": case_id, "source_file_id": source_file_id})
    log_action(current_user, action=f"import_{kind}_csv", resource=f"case:{case_id}", justification=justification,
               extra={"source_file_id": source_file_id, "file_sha256": original_hash,
                      "ledger_row_hash": ledger["row_hash"], "rows": len(rows), "job_id": job_id})
    return {"status": "queued", "job_id": job_id, "rows": len(rows), "source_file_id": source_file_id,
            "message": "All CSV rows validated and queued. Confirm imported records against the source statement."}
