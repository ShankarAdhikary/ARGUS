"""Evidence ledger endpoints (phase 5)."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

import case_events
import evidence
import platform_api
from auth_security import get_current_user
from config import BUCKET_NAME
from db import get_cursor
from request_context import may_cross_jurisdiction

logger = logging.getLogger("argus.evidence")
router = APIRouter(prefix="/api/v1/evidence", tags=["evidence"])

def _fail(exc: Exception) -> HTTPException:
    logger.exception("evidence endpoint failure: %s", exc)
    return HTTPException(status_code=503, detail="An internal error occurred. Contact your system administrator.")


def _authorize_case(case_id: str, justification: Optional[str], user: dict) -> None:
    detail = platform_api._fetch_case_detail(case_id)
    platform_api._assert_case_scope(detail, user)
    if detail["is_sensitive"] and not justification:
        platform_api.log_action(user, action="denied_sensitive_case_access", resource=f"case:{case_id}:evidence")
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide ?justification= to view its evidence.")


def _public(row: dict) -> dict:
    return {
        "ledger_id": str(row["ledger_id"]), "file_id": row["file_id"], "file_name": row.get("file_name"),
        "file_sha256": row["file_sha256"], "case_id": str(row["case_id"]) if row["case_id"] else None,
        "uploaded_by": row["uploaded_by"], "uploaded_at": row["uploaded_at"].isoformat(),
        "size_bytes": row.get("size_bytes"), "prev_hash": row["prev_hash"], "row_hash": row["row_hash"],
        "row_ok": row.get("row_ok"),
    }


def _read_minio(file_id: str) -> Optional[bytes]:
    from minio.error import S3Error

    client = platform_api_minio()
    try:
        response = client.get_object(BUCKET_NAME, file_id)
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchBucket"}:
            return None
        raise
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def platform_api_minio():
    import main  # the API's shared MinIO client

    return main.minio_client


@router.get("/ledger")
async def get_ledger(case_id: str, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    """Full ledger for a case, each row marked intact/tampered by re-deriving its hash from the whole chain."""
    try:
        await run_in_threadpool(_authorize_case, case_id, justification, current_user)
        chain = await run_in_threadpool(evidence.load_chain)
    except HTTPException:
        raise
    except Exception as exc:
        raise _fail(exc) from exc
    status = evidence.check_chain(chain)
    rows = [_public(r) for r in chain if r["case_id"] and str(r["case_id"]) == case_id]
    platform_api.log_action(current_user, action="view_evidence_ledger", resource=f"case:{case_id}:evidence",
                            justification=justification, extra={"rows": len(rows), "chain_valid": status["valid"]})
    return {"status": "success", "case_id": case_id, "entries": rows, "chain": status}


@router.get("/verify/{file_id:path}")
async def verify_file(file_id: str, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    """Re-hash the file currently in MinIO and compare it with the ledger entry recorded at upload."""
    def load() -> Optional[dict]:
        with get_cursor() as cur:
            cur.execute("SELECT * FROM evidence_ledger WHERE file_id = %s ORDER BY seq DESC LIMIT 1", (file_id,))
            return cur.fetchone()

    try:
        entry = await run_in_threadpool(load)
        if not entry:
            raise HTTPException(status_code=404, detail="No ledger entry for that file.")
        if entry["case_id"]:
            await run_in_threadpool(_authorize_case, str(entry["case_id"]), justification, current_user)
        elif not may_cross_jurisdiction(current_user) and entry["uploaded_by"] != current_user["full_name"]:
            raise HTTPException(status_code=403, detail="Not permitted to verify this file.")
        data = await run_in_threadpool(_read_minio, file_id)
        chain = evidence.check_chain(await run_in_threadpool(evidence.load_chain))
    except HTTPException:
        raise
    except Exception as exc:
        raise _fail(exc) from exc
    computed = evidence.sha256_hex(data) if data is not None else None
    intact = computed == entry["file_sha256"] and chain["valid"]
    platform_api.log_action(current_user, action="verify_evidence", resource=f"file:{file_id[:150]}",
                            extra={"intact": intact, "file_matches": computed == entry["file_sha256"], "chain_valid": chain["valid"]})
    if entry["case_id"]:
        case_events.record(str(entry["case_id"]), "evidence_verified", current_user,
                           {"file_id": file_id, "file_name": entry.get("file_name"), "intact": intact, "file_matches": computed == entry["file_sha256"], "chain_valid": chain["valid"]})
    return {
        "intact": intact,
        "file_id": file_id,
        "stored_hash": entry["file_sha256"],
        "computed_hash": computed,
        "delta_message": evidence.verify_delta(entry["file_sha256"], computed)
        + ("" if chain["valid"] else " The ledger chain itself has been altered."),
        "ledger_id": str(entry["ledger_id"]),
        "chain_valid": chain["valid"],
    }


def build_custody(entry: dict, chain_rows: list[dict], verifications: list[dict], exports: list[dict]) -> dict:
    """The custody record of one file, oldest event first. Pure: the endpoint supplies the rows.

    `chain_rows` is the whole ledger (oldest first, already marked by evidence.check_chain); it gives this entry's neighbours so the screen can
    show how it is linked into the chain."""
    idx = next((i for i, r in enumerate(chain_rows) if str(r["ledger_id"]) == str(entry["ledger_id"])), None)
    prev_row = chain_rows[idx - 1] if idx else None
    next_row = chain_rows[idx + 1] if idx is not None and idx + 1 < len(chain_rows) else None
    events = [{"kind": "uploaded", "at": entry["uploaded_at"].isoformat(), "by": entry["uploaded_by"], "detail": {"sha256": entry["file_sha256"], "size_bytes": entry.get("size_bytes"), "content_type": entry.get("content_type")}}]
    for v in verifications:
        events.append({"kind": "verified", "at": v["occurred_at"].isoformat(), "by": v["actor"], "detail": {"intact": bool(v["detail"].get("intact")), "file_matches": v["detail"].get("file_matches"), "chain_valid": v["detail"].get("chain_valid")}})
    for e in exports:
        if e["exported_at"] >= entry["uploaded_at"]:
            events.append({"kind": "included_in_report", "at": e["exported_at"].isoformat(), "by": e["exported_by"], "detail": {"export_id": str(e["export_id"]), "template": e["template"], "format": e["format"]}})
    events.sort(key=lambda e: e["at"])
    return {
        "entry": _public({**entry, "row_ok": entry.get("row_ok")}),
        "position": {"seq": entry.get("seq"), "previous_file": (prev_row or {}).get("file_name") or (prev_row or {}).get("file_id"), "previous_row_ok": (prev_row or {}).get("row_ok") if prev_row else None,
                     "next_file": (next_row or {}).get("file_name") or (next_row or {}).get("file_id"), "link_to_previous_ok": (entry.get("prev_hash") or None) == ((prev_row or {}).get("row_hash") or None)},
        "events": events,
        "last_verified": next((e for e in reversed(events) if e["kind"] == "verified"), None),
    }


@router.get("/custody")
async def custody(case_id: str, file_id: str, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    """Who handled this evidence file and when: the upload, how it is linked into the hash chain, every verification and every report that included it."""
    try:
        await run_in_threadpool(_authorize_case, case_id, justification, current_user)

        def load():
            chain = evidence.load_chain()
            evidence.check_chain(chain)
            mine = [r for r in chain if r["case_id"] and str(r["case_id"]) == case_id and r["file_id"] == file_id]
            if not mine:
                return None
            with get_cursor() as cur:
                cur.execute("SELECT actor, detail, occurred_at FROM case_events WHERE case_id = %s AND event_type = 'evidence_verified' AND detail->>'file_id' = %s ORDER BY occurred_at", (case_id, file_id))
                verifications = cur.fetchall()
                cur.execute("SELECT export_id, exported_by, exported_at, template, format FROM report_exports WHERE case_id = %s AND sections ? 'Evidence' ORDER BY exported_at", (case_id,))
                exports = cur.fetchall()
            return build_custody(mine[-1], chain, verifications, exports)

        result = await run_in_threadpool(load)
    except HTTPException:
        raise
    except Exception as exc:
        raise _fail(exc) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="No ledger entry for that file in this case.")
    platform_api.log_action(current_user, action="view_custody", resource=f"file:{file_id[:150]}", justification=justification)
    return result
