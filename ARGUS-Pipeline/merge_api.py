"""Suspect-merge approval queue.

An officer proposes (platform_api: POST /cases/{id}/merge); a supervisor decides here. Approval writes ONE reversible
`(duplicate)-[:ALIAS_OF {merge_id}]->(primary)` edge in the graph: nothing is deleted or rewritten, and a later revert removes exactly that
edge. The proposer cannot decide their own proposal (segregation of duties).
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from rapidfuzz import fuzz

import case_events
import inbox
from audit import log_action
from auth_security import require_role
from db import get_cursor
from platform_api import _neo4j, search_scope

logger = logging.getLogger("argus.merge")
router = APIRouter(prefix="/api/v1/merge-requests", tags=["merge"])

STATUSES = ("pending_approval", "approved", "rejected", "reverted")
VIEWERS = ("supervisor", "admin")            # who can see the whole queue
DECIDERS = ("supervisor",)                   # who can decide (admin oversees, but does not run investigations)


class OptionalNote(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


class RequiredNote(BaseModel):
    note: str = Field(min_length=3, max_length=500)

    @field_validator("note")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("a short reason is required")
        return v


def _iso(v) -> Optional[str]:
    return v.isoformat() if v else None


def _public(r: dict, *, with_case: bool = True) -> dict:
    out = {
        "merge_id": str(r["merge_id"]), "case_id": str(r["case_id"]),
        "primary_suspect_id": r["primary_suspect_id"], "duplicate_suspect_id": r["duplicate_suspect_id"],
        "reason": r["reason"], "status": r["status"], "created_by": r["created_by"], "created_at": _iso(r["created_at"]),
        "decided_by": r.get("decided_by"), "decided_at": _iso(r.get("decided_at")), "decision_note": r.get("decision_note"),
        "reverted_by": r.get("reverted_by"), "reverted_at": _iso(r.get("reverted_at")), "revert_note": r.get("revert_note"),
    }
    if with_case:
        out.update(case_title=r.get("title"), case_fir=r.get("fir_number"), case_jurisdiction=r.get("jurisdiction"))
    return out


def _tell_proposer(done: dict, decider: dict, outcome: str) -> None:
    """The person who proposed the merge hears how it ended (in the app; the message names only the two records)."""
    proposer = done.get("created_by_id")
    if proposer and proposer != str(decider["user_id"]):
        inbox.notify_user(proposer, kind="merge_decided", title=f"Merge {outcome}", message=f"Your proposal to merge {done['duplicate_suspect_id']} into {done['primary_suspect_id']} was {outcome} by {decider['full_name']}.",
                          link=f"/cases/{done['case_id']}", dedupe_key=f"merge:{done['merge_id']}:{outcome}")


def _uuid(merge_id: str) -> str:
    try:
        return str(uuid.UUID(merge_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Merge request not found.")


def _is_proposer(row: dict, user: dict) -> bool:
    if row.get("created_by_id"):
        return row["created_by_id"] == str(user["user_id"])
    return row["created_by"] == user["full_name"]          # rows created before ids were stored


def _profile(session, suspect_id: str) -> dict:
    row = session.run(
        """
        MATCH (s:Suspect {id: $id})
        OPTIONAL MATCH (s)-[:LINKED_TO_FIR]->(f:FIR)
        OPTIONAL MATCH (s)-[:USES_PHONE]->(p:Phone)
        RETURN count(DISTINCT f) AS firs, collect(DISTINCT f.id)[..100] AS fir_ids, collect(DISTINCT f.jurisdiction) AS jurisdictions,
               collect(DISTINCT p.id)[..20] AS phones
        """,
        id=suspect_id,
    ).single()
    if not row:
        return {"firs": 0, "fir_ids": [], "jurisdictions": [], "phones": []}
    return {"firs": row["firs"], "fir_ids": row["fir_ids"], "jurisdictions": sorted(j for j in row["jurisdictions"] if j), "phones": row["phones"]}


def _evidence(session, primary: str, duplicate: str) -> dict:
    """What a supervisor needs to decide: how much each record has, and what they share."""
    a, b = _profile(session, primary), _profile(session, duplicate)
    return {
        "primary": {k: a[k] for k in ("firs", "jurisdictions", "phones")},
        "duplicate": {k: b[k] for k in ("firs", "jurisdictions", "phones")},
        "shared_phones": sorted(set(a["phones"]) & set(b["phones"])),
        "shared_firs": sorted(set(a["fir_ids"]) & set(b["fir_ids"]))[:20],
        "name_similarity": round(fuzz.ratio(primary.lower(), duplicate.lower()) / 100, 2),
    }


@router.get("")
async def list_queue(status: str = Query(default="pending_approval"), limit: int = Query(default=50, ge=1, le=100),
                     current_user: dict = Depends(require_role(*VIEWERS))):
    """The queue (default: pending). Pending items carry an evidence summary so the decision can be made from this list."""
    if status != "all" and status not in STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status.")
    sql = "SELECT m.*, c.title, c.fir_number, c.jurisdiction FROM merge_requests m JOIN cases c ON c.case_id = m.case_id"
    params: list = []
    if status != "all":
        sql += " WHERE m.status = %s"
        params.append(status)
    scope = search_scope(current_user)
    if scope is not None:
        sql += (" AND" if params else " WHERE") + " c.jurisdiction = %s"
        params.append(scope)
    sql += " ORDER BY m.created_at DESC LIMIT %s"
    params.append(limit)
    with get_cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    out = [_public(r) for r in rows]
    pending = [o for o in out if o["status"] == "pending_approval"]
    if pending:
        with _neo4j.session() as session:
            for o in pending:
                o["evidence"] = _evidence(session, o["primary_suspect_id"], o["duplicate_suspect_id"])
    log_action(current_user, action="view_merge_queue", resource="merge-requests", extra={"status": status, "returned": len(out)})
    return out


@router.get("/mine")
async def my_proposals(current_user: dict = Depends(require_role("investigator", "analyst", "supervisor"))):
    """The caller's own proposals and what became of them."""
    with get_cursor() as cur:
        cur.execute(
            "SELECT m.*, c.title, c.fir_number, c.jurisdiction FROM merge_requests m JOIN cases c ON c.case_id = m.case_id "
            "WHERE (m.created_by_id = %s OR (m.created_by_id IS NULL AND m.created_by = %s)) "
            "AND (%s IS NULL OR c.jurisdiction = %s) ORDER BY m.created_at DESC LIMIT 100",
            (str(current_user["user_id"]), current_user["full_name"], search_scope(current_user), search_scope(current_user)),
        )
        return [_public(r) for r in cur.fetchall()]


def _lock(cur, merge_id: str, current_user: dict) -> dict:
    scope = search_scope(current_user)
    cur.execute(
        "SELECT m.* FROM merge_requests m JOIN cases c ON c.case_id = m.case_id "
        "WHERE m.merge_id = %s AND (%s IS NULL OR c.jurisdiction = %s) FOR UPDATE OF m",
        (merge_id, scope, scope),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Merge request not found.")      # also what RLS answers for a case you cannot see
    return row


@router.post("/{merge_id}/approve")
async def approve(merge_id: str, payload: OptionalNote = OptionalNote(), current_user: dict = Depends(require_role(*DECIDERS))):
    merge_id = _uuid(merge_id)
    with get_cursor(commit=True) as cur:
        row = _lock(cur, merge_id, current_user)
        if row["status"] != "pending_approval":
            raise HTTPException(status_code=409, detail=f"This proposal is already {row['status'].replace('_', ' ')}.")
        if _is_proposer(row, current_user):
            log_action(current_user, action="denied_self_approval", resource=f"merge:{merge_id}")
            raise HTTPException(status_code=403, detail="You cannot decide your own proposal; another supervisor must.")
        # The graph write happens inside the database transaction: if it fails nothing is marked approved.
        with _neo4j.session() as session:
            state = session.run(
                """
                MATCH (p:Suspect {id: $p}), (d:Suspect {id: $d})
                RETURN EXISTS { (p)-[:ALIAS_OF]->(d) } AS reverse
                """,
                p=row["primary_suspect_id"], d=row["duplicate_suspect_id"],
            ).single()
            if state is None:
                raise HTTPException(status_code=409, detail="One of the suspect records no longer exists.")
            if state["reverse"]:
                raise HTTPException(status_code=409, detail="The primary is already recorded as an alias of the duplicate; approving would create a loop.")
            session.run(
                """
                MATCH (p:Suspect {id: $p}), (d:Suspect {id: $d})
                MERGE (d)-[r:ALIAS_OF]->(p)
                  ON CREATE SET r.merge_id = $mid, r.confirmed_by = $by, r.confirmed_at = datetime(), r.reason = $reason
                """,
                p=row["primary_suspect_id"], d=row["duplicate_suspect_id"], mid=merge_id, by=current_user["full_name"], reason=row["reason"],
            ).consume()
        cur.execute(
            """
            UPDATE merge_requests SET status = 'approved', approved_by = %s, approved_at = now(),
                   decided_by = %s, decided_by_id = %s, decided_at = now(), decision_note = %s
            WHERE merge_id = %s RETURNING *
            """,
            (current_user["full_name"], current_user["full_name"], str(current_user["user_id"]), (payload.note or "").strip() or None, merge_id),
        )
        done = cur.fetchone()
    _tell_proposer(done, current_user, "approved")
    case_events.record(done["case_id"], "merge_approved", current_user, {"primary": done["primary_suspect_id"], "duplicate": done["duplicate_suspect_id"]})
    log_action(current_user, action="approve_merge", resource=f"case:{done['case_id']}",
               extra={"merge_id": merge_id, "primary": done["primary_suspect_id"], "duplicate": done["duplicate_suspect_id"], "proposed_by": done["created_by"]})
    return _public(done, with_case=False)


@router.post("/{merge_id}/reject")
async def reject(merge_id: str, payload: RequiredNote, current_user: dict = Depends(require_role(*DECIDERS))):
    merge_id = _uuid(merge_id)
    with get_cursor(commit=True) as cur:
        row = _lock(cur, merge_id, current_user)
        if row["status"] != "pending_approval":
            raise HTTPException(status_code=409, detail=f"This proposal is already {row['status'].replace('_', ' ')}.")
        if _is_proposer(row, current_user):
            raise HTTPException(status_code=403, detail="You cannot decide your own proposal; another supervisor must.")
        cur.execute(
            "UPDATE merge_requests SET status = 'rejected', decided_by = %s, decided_by_id = %s, decided_at = now(), decision_note = %s WHERE merge_id = %s RETURNING *",
            (current_user["full_name"], str(current_user["user_id"]), payload.note, merge_id),
        )
        done = cur.fetchone()
    _tell_proposer(done, current_user, "rejected")
    case_events.record(done["case_id"], "merge_rejected", current_user, {"primary": done["primary_suspect_id"], "duplicate": done["duplicate_suspect_id"]})
    log_action(current_user, action="reject_merge", resource=f"case:{done['case_id']}", extra={"merge_id": merge_id, "proposed_by": done["created_by"]})
    return _public(done, with_case=False)


@router.post("/{merge_id}/revert")
async def revert(merge_id: str, payload: RequiredNote, current_user: dict = Depends(require_role(*DECIDERS))):
    """Undo an approved merge: removes exactly the ALIAS_OF edge that approval created (never one made another way)."""
    merge_id = _uuid(merge_id)
    with get_cursor(commit=True) as cur:
        row = _lock(cur, merge_id, current_user)
        if row["status"] != "approved":
            raise HTTPException(status_code=409, detail="Only an approved merge can be reverted.")
        with _neo4j.session() as session:
            session.run("MATCH (:Suspect)-[r:ALIAS_OF {merge_id: $mid}]->(:Suspect) DELETE r", mid=merge_id).consume()
        cur.execute(
            "UPDATE merge_requests SET status = 'reverted', reverted_by = %s, reverted_at = now(), revert_note = %s WHERE merge_id = %s RETURNING *",
            (current_user["full_name"], payload.note, merge_id),
        )
        done = cur.fetchone()
    _tell_proposer(done, current_user, "reverted")
    case_events.record(done["case_id"], "merge_reverted", current_user, {"primary": done["primary_suspect_id"], "duplicate": done["duplicate_suspect_id"]})
    log_action(current_user, action="revert_merge", resource=f"case:{done['case_id']}", extra={"merge_id": merge_id})
    return _public(done, with_case=False)
