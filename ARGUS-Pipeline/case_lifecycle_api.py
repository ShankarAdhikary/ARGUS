"""Case management: status, assignment, due date, priority, the case timeline, bulk changes and related cases.

Who may do what (enforced here, not in the UI):
  * investigator: move a case between open and under review; claim an unassigned case for themselves or release their own; set low/normal/
    high priority and the due date.
  * supervisor: everything, including closing and reopening (a reason is required), assigning to anyone in the case's jurisdiction and the
    urgent priority.
  * analyst and admin: read only. They do not run investigations.
Every change is recorded on the case timeline in the same transaction, and audited.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import case_events
import config
import inbox
from audit import log_action
from auth_security import get_current_user, oidc_enabled, require_role
from db import get_cursor
from platform_api import _assert_case_scope, _case_summary_row, _fetch_case_detail, search_scope

logger = logging.getLogger("argus.lifecycle")
router = APIRouter(prefix="/api/v1", tags=["case-management"])

STATUSES = ("open", "under_review", "closed")
PRIORITIES = ("low", "normal", "high", "urgent")
EDITORS = ("investigator", "supervisor")
MAX_BULK = 50
MAX_DUE_YEARS = 10


class CasePatch(BaseModel):
    """Only the fields present in the request are changed; an explicit null clears due_date / assigned_to."""
    status: Optional[Literal["open", "under_review", "closed"]] = None
    priority: Optional[Literal["low", "normal", "high", "urgent"]] = None
    due_date: Optional[date] = None
    assigned_to: Optional[str] = Field(default=None, max_length=100, description="employee ID; null releases the case")
    reason: Optional[str] = Field(default=None, max_length=500)


class BulkRequest(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=MAX_BULK)
    changes: CasePatch


# ---------------------------------------------------------------------------------------------------------------------------------
# Rules (pure: no database, so they can be tested exhaustively)
# ---------------------------------------------------------------------------------------------------------------------------------

def _refuse(code: int, detail: str):
    raise HTTPException(status_code=code, detail=detail)


def check_status(user: dict, current: str, new: str, reason: Optional[str]) -> None:
    if new == current:
        return
    closing_or_reopening = new == "closed" or current == "closed"
    if user["role"] != "supervisor":
        if closing_or_reopening:
            _refuse(403, "Only a supervisor can close or reopen a case.")
        return
    if closing_or_reopening and len((reason or "").strip()) < 3:
        _refuse(422, "A short reason is required to close or reopen a case.")


def check_priority(user: dict, current: str, new: str) -> None:
    if new != current and "urgent" in (current, new) and user["role"] != "supervisor":
        _refuse(403, "Only a supervisor can set or clear the urgent priority.")


def check_due_date(due: Optional[date], today: date) -> None:
    if due is not None and due > today + timedelta(days=365 * MAX_DUE_YEARS):
        _refuse(422, "That due date is too far in the future.")


def check_assignment(user: dict, case: dict, new_employee_id: Optional[str], assignee: Optional[dict]) -> None:
    """`assignee` is the directory record for new_employee_id (None when releasing, or when the directory is external)."""
    mine = str(user["user_id"])
    if user["role"] != "supervisor":
        claiming = new_employee_id is not None and new_employee_id == user["employee_id"]
        releasing = new_employee_id is None and case.get("assigned_to_id") == mine
        if not (claiming or releasing):
            _refuse(403, "You can claim an unassigned case for yourself or release your own; a supervisor assigns it to others.")
        if claiming and case.get("assigned_to_id") and case["assigned_to_id"] != mine:
            _refuse(409, "This case is already assigned to someone else; ask a supervisor to reassign it.")
        return
    if new_employee_id is None or assignee is None:
        return
    if not assignee.get("active", True):
        _refuse(422, "That officer's account is inactive.")
    if assignee["role"] not in ("investigator", "supervisor"):
        _refuse(422, "Cases can only be assigned to an investigator or a supervisor.")
    if assignee["role"] == "investigator" and assignee["jurisdiction"] != case["jurisdiction"]:
        _refuse(422, "That investigator works in a different jurisdiction from this case.")


def plan_changes(user: dict, case: dict, patch: CasePatch, today: date, assignee: Optional[dict]) -> tuple[dict, list[tuple[str, dict]]]:
    """(column updates, [(event_type, detail)]) for the requested change; raises HTTPException when it is not allowed or is a no-op error."""
    if user["role"] not in EDITORS:
        _refuse(403, "Your role cannot change cases.")
    fields = patch.model_fields_set - {"reason"}
    if not fields:
        _refuse(422, "Nothing to change.")
    updates: dict = {}
    events: list[tuple[str, dict]] = []
    reason = (patch.reason or "").strip() or None

    if "status" in fields:
        if patch.status is None:
            _refuse(422, "status cannot be empty.")
        check_status(user, case["status"], patch.status, reason)
        if patch.status != case["status"]:
            updates["status"] = patch.status
            updates["closed_at"] = datetime.now(timezone.utc) if patch.status == "closed" else None
            events.append(("status_changed", {"from": case["status"], "to": patch.status, "reason": reason}))
    if "priority" in fields:
        if patch.priority is None:
            _refuse(422, "priority cannot be empty.")
        check_priority(user, case["priority"], patch.priority)
        if patch.priority != case["priority"]:
            updates["priority"] = patch.priority
            events.append(("priority_changed", {"from": case["priority"], "to": patch.priority}))
    if "due_date" in fields:
        check_due_date(patch.due_date, today)
        if patch.due_date != case.get("due_date"):
            updates["due_date"] = patch.due_date
            events.append(("due_date_changed", {"from": case["due_date"].isoformat() if case.get("due_date") else None, "to": patch.due_date.isoformat() if patch.due_date else None}))
    if "assigned_to" in fields:
        new_id = (patch.assigned_to or "").strip() or None
        check_assignment(user, case, new_id, assignee)
        if new_id is None:
            if case.get("assigned_to_id"):
                updates.update(assigned_to_id=None, assigned_to=None)
                events.append(("unassigned", {"from": case.get("assigned_to")}))
        else:
            target_id = str(user["user_id"]) if new_id == user["employee_id"] else (str(assignee["user_id"]) if assignee else new_id)
            target_name = user["full_name"] if new_id == user["employee_id"] else (assignee["full_name"] if assignee else new_id)
            if target_id != case.get("assigned_to_id"):
                updates.update(assigned_to_id=target_id, assigned_to=target_name)
                events.append(("assigned", {"from": case.get("assigned_to"), "to": target_name}))
    if not events:
        _refuse(409, "That is already how the case is set.")
    return updates, events


# ---------------------------------------------------------------------------------------------------------------------------------
# Directory
# ---------------------------------------------------------------------------------------------------------------------------------

def _find_officer(cur, employee_id: str) -> Optional[dict]:
    if oidc_enabled():
        return None                                   # accounts live in the identity provider: nothing to verify against
    cur.execute("SELECT user_id, employee_id, full_name, role, jurisdiction, active FROM users WHERE employee_id = %s", (employee_id,))
    return cur.fetchone()


def _apply(cur, user: dict, case_id: str, patch: CasePatch, *, today: Optional[date] = None) -> dict:
    """Lock the case, check the rules, update and record events. Runs inside the caller's transaction."""
    cur.execute("SELECT * FROM cases WHERE case_id = %s FOR UPDATE", (case_id,))
    case = cur.fetchone()
    if not case:
        _refuse(404, "Case not found.")                # also what row-level security answers for another jurisdiction
    _assert_case_scope(_case_summary_row(case) | {"case_id": case_id}, user)
    assignee = None
    if "assigned_to" in patch.model_fields_set and (patch.assigned_to or "").strip() and patch.assigned_to.strip() != user["employee_id"]:
        assignee = _find_officer(cur, patch.assigned_to.strip())
        if assignee is None and not oidc_enabled():
            _refuse(404, "No such officer.")
    updates, events = plan_changes(user, case, patch, today or datetime.now(timezone.utc).date(), assignee)
    sets = ", ".join(f"{k} = %s" for k in updates) + ", updated_at = now()"
    cur.execute(f"UPDATE cases SET {sets} WHERE case_id = %s RETURNING *", [*updates.values(), case_id])
    row = cur.fetchone()
    for event_type, detail in events:
        case_events.record_in_cursor(cur, case_id, event_type, user, detail)
    assigned_to = updates.get("assigned_to_id") if "assigned_to_id" in updates else None
    return {"case": row, "events": [e for e, _ in events], "assigned_to_id": assigned_to}


def _tell_assignee(user: dict, result: dict) -> None:
    """After the change is committed: tell the new assignee (unless they assigned it to themselves). Best-effort."""
    target = result.get("assigned_to_id")
    if target and target != str(user["user_id"]):
        case = result["case"]
        inbox.notify_user(target, kind="case_assigned", title="Case assigned to you", message=f"{case['title']} was assigned to you by {user['full_name']}.",
                          link=f"/cases/{case['case_id']}", dedupe_key=f"assigned:{case['case_id']}:{case['updated_at'].isoformat()}")


# ---------------------------------------------------------------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------------------------------------------------------------

@router.patch("/cases/{case_id}")
async def update_case(case_id: str, patch: CasePatch, current_user: dict = Depends(require_role(*EDITORS))):
    case_id = _uuid(case_id)
    with get_cursor(commit=True) as cur:
        result = _apply(cur, current_user, case_id, patch)
    _tell_assignee(current_user, result)
    log_action(current_user, action="update_case", resource=f"case:{case_id}", extra={"changed": result["events"]})
    return _case_summary_row(result["case"])


@router.post("/cases/bulk")
async def bulk_update(payload: BulkRequest, current_user: dict = Depends(require_role(*EDITORS))):
    """Apply one change to several cases. Each case is checked separately; one refusal does not stop the others."""
    results = []
    for raw_id in dict.fromkeys(payload.case_ids):                      # de-duplicate, keep order
        try:
            case_id = _uuid(raw_id)
            with get_cursor(commit=True) as cur:
                done = _apply(cur, current_user, case_id, payload.changes)
            _tell_assignee(current_user, done)
            results.append({"case_id": case_id, "ok": True, "changed": done["events"]})
        except HTTPException as exc:
            results.append({"case_id": raw_id, "ok": False, "error": exc.detail, "status": exc.status_code})
        except Exception:                                               # a database error on one case must not hide the others
            logger.exception("bulk update failed for %s", raw_id)
            results.append({"case_id": raw_id, "ok": False, "error": "Could not update this case.", "status": 500})
    ok = sum(1 for r in results if r["ok"])
    log_action(current_user, action="bulk_update_cases", resource="cases", extra={"requested": len(results), "updated": ok, "fields": sorted(payload.changes.model_fields_set - {"reason"})})
    return {"requested": len(results), "updated": ok, "failed": len(results) - ok, "results": results}


@router.get("/cases/{case_id}/timeline")
async def timeline(case_id: str, limit: int = Query(default=200, ge=1, le=500), justification: Optional[str] = Query(default=None),
                   current_user: dict = Depends(get_current_user)):
    """Everything that happened on the case, newest first. Sensitive cases need a justification, as for the case itself."""
    case_id = _uuid(case_id)
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, current_user)
    if detail["is_sensitive"] and not justification:
        log_action(current_user, action="denied_sensitive_case_access", resource=f"case:{case_id}:timeline")
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide ?justification= to view its timeline.")
    with get_cursor() as cur:
        cur.execute("SELECT * FROM case_events WHERE case_id = %s ORDER BY occurred_at DESC LIMIT %s", (case_id, limit))
        rows = cur.fetchall()
    log_action(current_user, action="view_case_timeline", resource=f"case:{case_id}", justification=justification if detail["is_sensitive"] else None)
    return [{"event_id": str(r["event_id"]), "event_type": r["event_type"], "actor": r["actor"], "detail": r["detail"], "occurred_at": r["occurred_at"].isoformat()} for r in rows]


@router.get("/cases/{case_id}/related")
async def related_cases(case_id: str, current_user: dict = Depends(get_current_user)):
    """Other cases (that the caller may see) which pin the same people, phones, accounts or FIRs, most overlap first."""
    case_id = _uuid(case_id)
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    with get_cursor() as cur:             # row-level security hides cases in other jurisdictions from this query too
        cur.execute(
            """
            SELECT c.case_id, c.title, c.fir_number, c.jurisdiction, c.status, c.priority, c.is_sensitive,
                   count(DISTINCT (l2.entity_type, lower(l2.entity_value))) AS shared,
                   array_agg(DISTINCT l2.entity_type || ':' || l2.entity_value) AS entities
            FROM case_entity_links l1
            JOIN case_entity_links l2 ON l2.entity_type = l1.entity_type AND lower(l2.entity_value) = lower(l1.entity_value) AND l2.case_id <> l1.case_id
            JOIN cases c ON c.case_id = l2.case_id
            WHERE l1.case_id = %s
            GROUP BY c.case_id, c.title, c.fir_number, c.jurisdiction, c.status, c.priority, c.is_sensitive
            ORDER BY shared DESC, c.title LIMIT 25
            """,
            (case_id,),
        )
        rows = cur.fetchall()
    log_action(current_user, action="view_related_cases", resource=f"case:{case_id}", extra={"returned": len(rows)})
    return [{"case_id": str(r["case_id"]), "title": r["title"], "fir_number": r["fir_number"], "jurisdiction": r["jurisdiction"], "status": r["status"],
             "priority": r["priority"], "is_sensitive": r["is_sensitive"], "shared": r["shared"], "shared_entities": sorted(r["entities"])[:12]} for r in rows]


@router.get("/officers")
async def officers(case_id: Optional[str] = Query(default=None), current_user: dict = Depends(require_role("supervisor"))):
    """Who a supervisor can assign a case to. Empty (and flagged) when accounts are managed in the identity provider."""
    if oidc_enabled():
        return {"managed_externally": True, "officers": []}
    jurisdiction = search_scope(current_user)
    if case_id:
        detail = _fetch_case_detail(_uuid(case_id))
        _assert_case_scope(detail, current_user)
        jurisdiction = detail["jurisdiction"]
    with get_cursor() as cur:
        cur.execute(
            "SELECT employee_id, full_name, role, jurisdiction FROM users WHERE active AND role IN ('investigator', 'supervisor') "
            "AND (%s::text IS NULL OR jurisdiction = %s) ORDER BY role DESC, full_name",
            (jurisdiction, jurisdiction),
        )
        rows = cur.fetchall()
    return {"managed_externally": False, "officers": [dict(r) for r in rows]}


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Case not found.")
