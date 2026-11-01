"""Case reports: templates, a network picture, and tamper-evident exports.

Templates: brief (one page: summary, key entities, top patterns), dossier (everything, with the network picture, timeline and evidence chain),
custom (the sections you pick). A report contains only what the exporting officer may see: the case checks, the patterns are the officer's own
scoped list, and the network picture is drawn from the officer's scope. Each export is recorded with the SHA-256 and HMAC of the exact bytes,
so any copy can later be checked (POST /reports/verify).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

import case_events
import graph_snapshot
import report_signing
from audit import log_action
from auth_security import get_current_user
from db import get_cursor
from platform_api import _assert_case_scope, _case_patterns, _fetch_case_detail, _neo4j, search_scope
from report_docx import build_case_docx
from report_pdf import build_case_pdf

logger = logging.getLogger("argus.reports")
router = APIRouter(prefix="/api/v1", tags=["reports"])

SECTIONS = ("Summary", "Entity List", "Network Snapshot", "Timeline", "Notes", "Pattern Findings", "Evidence", "Source Citations")
TEMPLATES = {
    "brief": {"label": "Brief", "sections": ["Summary", "Entity List", "Pattern Findings"], "limits": {"entities": 8, "patterns": 3}},
    "dossier": {"label": "Dossier", "sections": list(SECTIONS), "limits": {}},
}
MAX_VERIFY_BYTES = 25 * 1024 * 1024


class ReportExportRequest(BaseModel):
    case_id: str
    template: Literal["brief", "dossier", "custom"] = "custom"
    sections: list[str] = Field(default_factory=list)
    justification: Optional[str] = None


def resolve_template(template: str, sections: list[str]) -> tuple[str, list[str], dict]:
    """(label, ordered sections, limits). Unknown section names are refused rather than silently dropped."""
    if template in TEMPLATES:
        t = TEMPLATES[template]
        return t["label"], list(t["sections"]), dict(t["limits"])
    unknown = [s for s in sections if s not in SECTIONS]
    if unknown:
        raise HTTPException(status_code=422, detail="Unknown report section: " + ", ".join(unknown))
    return "Custom", [s for s in SECTIONS if s in set(sections)], {}


def summary_of(case: dict) -> dict:
    return {
        "Case": f"{case['fir_number']} - {case['title']}", "Jurisdiction": case["jurisdiction"], "Status": case["status"].replace("_", " "),
        "Priority": case.get("priority") or "normal", "Assigned to": case.get("assigned_to") or "unassigned", "Due date": case.get("due_date") or "none",
        "Opened": case["opened_at"][:10], "Entities pinned": len(case["entities"]), "Notes": len(case["notes"]),
        "Sensitive": f"yes - {case.get('sensitivity_reason') or 'reason not recorded'}" if case["is_sensitive"] else "no",
    }


def _events(case_id: str, limit: int = 100) -> list[dict]:
    with get_cursor() as cur:
        cur.execute("SELECT event_type, actor, detail, occurred_at FROM case_events WHERE case_id = %s ORDER BY occurred_at DESC LIMIT %s", (case_id, limit))
        return [{"occurred_at": r["occurred_at"].isoformat(), "actor": r["actor"], "text": case_events.event_text(r["event_type"], r["detail"])} for r in cur.fetchall()]


def _ledger(case_id: str) -> list[dict]:
    with get_cursor() as cur:
        cur.execute("SELECT * FROM evidence_ledger WHERE case_id = %s ORDER BY seq", (case_id,))
        return cur.fetchall()


def _graph(case: dict, scope: Optional[str]) -> Optional[bytes]:
    try:
        with _neo4j.session() as session:
            nodes, edges = graph_snapshot.collect(session, case["entities"], scope)
        return graph_snapshot.render_png(nodes, edges)
    except Exception:
        logger.warning("network snapshot failed", exc_info=True)
        return None


@router.get("/reports/templates")
async def list_templates(current_user: dict = Depends(get_current_user)):
    return {"sections": list(SECTIONS), "templates": [{"key": k, "label": v["label"], "sections": v["sections"]} for k, v in TEMPLATES.items()]}


@router.post("/reports/export")
async def export_report(
    payload: ReportExportRequest,
    format: Literal["pdf", "docx"] = Query(default="pdf", description="Report file format"),
    current_user: dict = Depends(get_current_user),
):
    case = _fetch_case_detail(payload.case_id)
    _assert_case_scope(case, current_user)
    if case["is_sensitive"] and not (payload.justification or "").strip():
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide a justification to export it.")
    label, sections, limits = resolve_template(payload.template, payload.sections)
    scope = search_scope(current_user)

    patterns = await _case_patterns(case, current_user) if "Pattern Findings" in sections else []
    patterns = sorted(patterns, key=lambda p: -p["confidence"])
    events = await run_in_threadpool(_events, payload.case_id) if "Timeline" in sections else None
    ledger = await run_in_threadpool(_ledger, payload.case_id) if "Evidence" in sections else None
    graph_png = await run_in_threadpool(_graph, case, scope) if "Network Snapshot" in sections else None

    export_id = str(uuid.uuid4())
    exported_at = datetime.now(timezone.utc)
    extras = dict(template_label=label, summary=summary_of(case), events=events, ledger=ledger, graph_png=graph_png, export_id=export_id, limits=limits)
    if format == "docx":
        content = build_case_docx(case, sections, patterns, current_user["full_name"], exported_at, payload.justification, **extras)
        media, filename = "application/vnd.openxmlformats-officedocument.wordprocessingml.document", f"argus-report-{payload.case_id}.docx"
    else:
        content = build_case_pdf(case, sections, patterns, current_user["full_name"], exported_at, payload.justification, **extras)
        media, filename = "application/pdf", f"{case['fir_number']}-report.pdf"

    digest = report_signing.sha256_hex(content)
    signature = report_signing.sign(export_id, payload.case_id, digest, exported_at.isoformat())
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO report_exports (export_id, case_id, exported_by, exported_by_id, exported_at, template, format, sections, sha256, signature, size_bytes, justification) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)",
            (export_id, payload.case_id, current_user["full_name"], str(current_user["user_id"]), exported_at, payload.template, format,
             __import__("json").dumps(sections), digest, signature, len(content), (payload.justification or None)),
        )
    log_action(current_user, action="export_report", resource=f"case:{payload.case_id}:{filename}", justification=payload.justification,
               extra={"format": format, "template": payload.template, "sections": sections, "export_id": export_id, "sha256": digest})
    case_events.record(payload.case_id, "report_exported", current_user, {"template": label, "format": format, "export_id": export_id})
    return Response(content=content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "X-Report-Export-Id": export_id, "X-Report-Sha256": digest, "X-Report-Signature": signature,
        "Access-Control-Expose-Headers": "X-Report-Export-Id, X-Report-Sha256, X-Report-Signature, Content-Disposition",
    })


@router.post("/reports/verify")
async def verify_report(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    """Is this file exactly a report ARGUS produced? Matches on the SHA-256 of the bytes; only exports of cases you may see are revealed."""
    data = await file.read(MAX_VERIFY_BYTES + 1)
    if len(data) > MAX_VERIFY_BYTES:
        raise HTTPException(status_code=413, detail="That file is too large to be a report.")
    digest = report_signing.sha256_hex(data)
    with get_cursor() as cur:                                  # row-level security hides exports of cases in other jurisdictions
        cur.execute("SELECT r.*, c.title, c.fir_number FROM report_exports r JOIN cases c ON c.case_id = r.case_id WHERE r.sha256 = %s ORDER BY r.exported_at LIMIT 1", (digest,))
        row = cur.fetchone()
    log_action(current_user, action="verify_report", resource=f"sha256:{digest[:16]}", extra={"match": bool(row), "size": len(data)})
    if not row:
        return {"match": False, "sha256": digest, "message": "No export on record matches this file. It was altered after export, or it did not come from this system."}
    ok = report_signing.verify(row["signature"], str(row["export_id"]), str(row["case_id"]), digest, row["exported_at"].isoformat())
    return {"match": True, "sha256": digest, "signature_valid": ok, "export_id": str(row["export_id"]), "case_id": str(row["case_id"]), "case_title": row["title"], "fir_number": row["fir_number"],
            "exported_by": row["exported_by"], "exported_at": row["exported_at"].isoformat(), "template": row["template"], "format": row["format"]}


@router.get("/reports/exports")
async def export_history(case_id: str, justification: Optional[str] = Query(default=None, max_length=500), current_user: dict = Depends(get_current_user)):
    """Who exported what from this case, when, and the hash of each file."""
    case = _fetch_case_detail(case_id)
    _assert_case_scope(case, current_user)
    if case["is_sensitive"] and not (justification or "").strip():
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide ?justification= to view its export history.")
    with get_cursor() as cur:
        cur.execute("SELECT * FROM report_exports WHERE case_id = %s ORDER BY exported_at DESC LIMIT 100", (case_id,))
        rows = cur.fetchall()
    log_action(current_user, action="view_export_history", resource=f"case:{case_id}")
    return [{"export_id": str(r["export_id"]), "exported_by": r["exported_by"], "exported_at": r["exported_at"].isoformat(), "template": r["template"], "format": r["format"],
             "sections": r["sections"], "sha256": r["sha256"], "size_bytes": r["size_bytes"], "justification": r["justification"]} for r in rows]
