"""Deadlines, the case diary and the 'my day' summary.

* Deadlines (charge-sheet, court hearing, notice, bank-freeze request, other) belong to a case. Officers who can edit the case add them and
  mark them done; nothing is deleted (a cancelled deadline stays on record). Reminders go to the case's assignee, or whoever opened it.
* The case diary is dated entries that can never be edited or deleted: the database role cannot update or delete them.
* `/me/today` gathers what needs the caller: deadlines due soon or overdue, overdue cases, unread alerts, merge proposals awaiting a decision, and
  what other people did on the caller's cases in the last day.

Charge-sheet "typical period" presets (60 or 90 days) are shortcuts only. The law that applies depends on the offence and the arrest: the officer
confirms the date; ARGUS never decides it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import case_events
from audit import log_action
from auth_security import get_current_user
from db import get_cursor
from platform_api import _assert_case_scope, _fetch_case_detail

logger = logging.getLogger("argus.planning")
router = APIRouter(prefix="/api/v1", tags=["planning"])

EDITORS = ("investigator", "supervisor")
Kind = Literal["chargesheet", "court_hearing", "notice", "bank_freeze", "other"]
SOON_DAYS = 7
MAX_DIARY_CHARS = 5000
PRESET_DAYS = {"chargesheet": (60, 90)}


# ---------------------------------------------------------------------------------------------------------------------------------
# Pure rules (tested without a database)
# ---------------------------------------------------------------------------------------------------------------------------------

def countdown(due_on: date, today: date) -> dict:
    """{days_left, state}: overdue (past), today, soon (within SOON_DAYS) or later."""
    days = (due_on - today).days
    state = "overdue" if days < 0 else "today" if days == 0 else "soon" if days <= SOON_DAYS else "later"
    return {"days_left": days, "state": state}


def preset_dates(kind: str, start: date) -> list[dict]:
    """Shortcut dates counted from `start` (e.g. the date of arrest). Labelled as typical: the officer must confirm them."""
    return [{"days": d, "due_on": (start + timedelta(days=d)).isoformat()} for d in PRESET_DAYS.get(kind, ())]


def reminder_state(days_left: int) -> Optional[str]:
    """Which reminder (if any) is due for a pending deadline: 7, 3, 1 day(s) before, the day itself, or overdue."""
    if days_left < 0:
        return "overdue"
    return {0: "today", 1: "d1", 3: "d3", 7: "d7"}.get(days_left)


class DeadlineCreate(BaseModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=200)
    due_on: date
    note: Optional[str] = Field(default=None, max_length=500)


class DeadlinePatch(BaseModel):
    status: Optional[Literal["pending", "done", "cancelled"]] = None
    due_on: Optional[date] = None
    reason: Optional[str] = Field(default=None, max_length=300)


class DiaryCreate(BaseModel):
    entry_date: date
    content: str = Field(min_length=1, max_length=MAX_DIARY_CHARS)


def check_deadline_create(payload: DeadlineCreate, today: date) -> None:
    if payload.due_on < today - timedelta(days=365) or payload.due_on > today + timedelta(days=365 * 5):
        raise HTTPException(status_code=422, detail="The date must be within the last year and the next five years.")


def check_deadline_patch(current: dict, patch: DeadlinePatch, today: date) -> dict:
    """Column updates for a patch. Reopening or moving a closed deadline, and moving one later, need a reason."""
    fields = patch.model_fields_set - {"reason"}
    if not fields:
        raise HTTPException(status_code=422, detail="Nothing to change.")
    updates: dict = {}
    if "status" in fields and patch.status is not None and patch.status != current["status"]:
        if current["status"] != "pending" and patch.status == "pending" and len((patch.reason or "").strip()) < 3:
            raise HTTPException(status_code=422, detail="Say why you are reopening it (a few words).")
        updates["status"] = patch.status
    if "due_on" in fields and patch.due_on is not None and patch.due_on != current["due_on"]:
        if patch.due_on > current["due_on"] and len((patch.reason or "").strip()) < 3:
            raise HTTPException(status_code=422, detail="Say why the date is being moved later (a few words).")
        if current["status"] != "pending":
            raise HTTPException(status_code=409, detail="Only a pending deadline can be rescheduled.")
        updates["due_on"] = patch.due_on
    if not updates:
        raise HTTPException(status_code=422, detail="That is already the current value.")
    return updates


def check_diary_date(entry_date: date, today: date) -> None:
    if entry_date > today:
        raise HTTPException(status_code=422, detail="A diary entry cannot be dated in the future.")
    if entry_date < today - timedelta(days=366 * 3):
        raise HTTPException(status_code=422, detail="That date is too far in the past.")


# ---------------------------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------------------------

def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Not found.")


def _gate(case_id: str, user: dict, justification: Optional[str], what: str) -> dict:
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, user)
    if detail["is_sensitive"] and not justification:
        log_action(user, action="denied_sensitive_case_access", resource=f"case:{case_id}:{what}")
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide ?justification= to open it; the access is audited.")
    return detail


def _may_edit(user: dict) -> None:
    if user["role"] not in EDITORS:
        raise HTTPException(status_code=403, detail="Your role cannot change deadlines or the diary.")


def _today() -> date:
    return datetime.now(timezone.utc).astimezone().date()


def _deadline_row(r: dict, today: date) -> dict:
    return {
        "deadline_id": str(r["deadline_id"]), "case_id": str(r["case_id"]), "kind": r["kind"], "title": r["title"], "due_on": r["due_on"].isoformat(),
        "status": r["status"], "note": r["note"], "created_by": r["created_by"], "closed_by": r["closed_by"],
        "closed_at": r["closed_at"].isoformat() if r["closed_at"] else None, **countdown(r["due_on"], today),
    }


# ---------------------------------------------------------------------------------------------------------------------------------
# Deadlines
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/cases/{case_id}/deadlines")
async def list_deadlines(case_id: str, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    case_id = _uuid(case_id)
    _gate(case_id, current_user, justification, "deadlines")
    today = _today()
    with get_cursor() as cur:
        cur.execute("SELECT * FROM case_deadlines WHERE case_id = %s ORDER BY (status <> 'pending'), due_on", (case_id,))
        rows = cur.fetchall()
    return {"deadlines": [_deadline_row(r, today) for r in rows], "presets": {k: preset_dates(k, today) for k in PRESET_DAYS},
            "preset_note": "Typical periods only: confirm the date that applies to this offence and arrest."}


@router.post("/cases/{case_id}/deadlines", status_code=201)
async def add_deadline(case_id: str, payload: DeadlineCreate, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    case_id = _uuid(case_id)
    _may_edit(current_user)
    _gate(case_id, current_user, justification, "deadlines")
    today = _today()
    check_deadline_create(payload, today)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO case_deadlines (case_id, kind, title, due_on, note, created_by, created_by_id) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (case_id, payload.kind, payload.title.strip(), payload.due_on, (payload.note or "").strip() or None, current_user["full_name"], str(current_user["user_id"])),
        )
        row = cur.fetchone()
        case_events.record_in_cursor(cur, case_id, "deadline_added", current_user, {"kind": payload.kind, "title": payload.title.strip(), "due_on": payload.due_on.isoformat()})
    log_action(current_user, action="add_deadline", resource=f"case:{case_id}", extra={"kind": payload.kind, "due_on": payload.due_on.isoformat()})
    return _deadline_row(row, today)


@router.patch("/cases/{case_id}/deadlines/{deadline_id}")
async def update_deadline(case_id: str, deadline_id: str, patch: DeadlinePatch, justification: Optional[str] = Query(default=None),
                          current_user: dict = Depends(get_current_user)):
    case_id, deadline_id = _uuid(case_id), _uuid(deadline_id)
    _may_edit(current_user)
    _gate(case_id, current_user, justification, "deadlines")
    today = _today()
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM case_deadlines WHERE deadline_id = %s AND case_id = %s FOR UPDATE", (deadline_id, case_id))
        current = cur.fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Deadline not found.")
        updates = check_deadline_patch(current, patch, today)
        sets, params = [], []
        for col, val in updates.items():
            sets.append(f"{col} = %s"); params.append(val)
        if "status" in updates:
            closing = updates["status"] != "pending"
            sets += ["closed_by = %s", "closed_at = %s"]; params += [current_user["full_name"] if closing else None, datetime.now(timezone.utc) if closing else None]
        cur.execute(f"UPDATE case_deadlines SET {', '.join(sets)} WHERE deadline_id = %s RETURNING *", params + [deadline_id])
        row = cur.fetchone()
        detail = {"title": current["title"], "reason": (patch.reason or "").strip() or None}
        if "status" in updates:
            case_events.record_in_cursor(cur, case_id, "deadline_" + ("done" if updates["status"] == "done" else "cancelled" if updates["status"] == "cancelled" else "reopened"), current_user, detail)
        if "due_on" in updates:
            case_events.record_in_cursor(cur, case_id, "deadline_moved", current_user, {**detail, "from": current["due_on"].isoformat(), "to": updates["due_on"].isoformat()})
    log_action(current_user, action="update_deadline", resource=f"case:{case_id}", extra={"deadline": deadline_id, "changed": sorted(updates)})
    return _deadline_row(row, today)


# ---------------------------------------------------------------------------------------------------------------------------------
# Diary
# ---------------------------------------------------------------------------------------------------------------------------------

def _diary_row(r: dict) -> dict:
    return {"entry_id": str(r["entry_id"]), "entry_date": r["entry_date"].isoformat(), "content": r["content"], "author": r["author"], "created_at": r["created_at"].isoformat()}


@router.get("/cases/{case_id}/diary")
async def list_diary(case_id: str, limit: int = Query(default=100, ge=1, le=500), justification: Optional[str] = Query(default=None),
                     current_user: dict = Depends(get_current_user)):
    case_id = _uuid(case_id)
    detail = _gate(case_id, current_user, justification, "diary")
    with get_cursor() as cur:
        cur.execute("SELECT * FROM case_diary WHERE case_id = %s ORDER BY entry_date DESC, created_at DESC LIMIT %s", (case_id, limit))
        rows = cur.fetchall()
    log_action(current_user, action="view_case_diary", resource=f"case:{case_id}", justification=justification if detail["is_sensitive"] else None)
    return [_diary_row(r) for r in rows]


@router.post("/cases/{case_id}/diary", status_code=201)
async def add_diary_entry(case_id: str, payload: DiaryCreate, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    case_id = _uuid(case_id)
    _may_edit(current_user)
    _gate(case_id, current_user, justification, "diary")
    check_diary_date(payload.entry_date, _today())
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO case_diary (case_id, entry_date, content, author, author_id) VALUES (%s, %s, %s, %s, %s) RETURNING *",
            (case_id, payload.entry_date, payload.content.strip(), current_user["full_name"], str(current_user["user_id"])),
        )
        row = cur.fetchone()
        case_events.record_in_cursor(cur, case_id, "diary_entry", current_user, {"entry_date": payload.entry_date.isoformat()})
    log_action(current_user, action="add_diary_entry", resource=f"case:{case_id}")
    return _diary_row(row)


# ---------------------------------------------------------------------------------------------------------------------------------
# My day
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/me/today")
async def my_day(current_user: dict = Depends(get_current_user)):
    """What needs the caller today. Investigators see their assigned cases; supervisors, analysts and admins see every case they may open."""
    today = _today()
    uid = str(current_user["user_id"])
    mine_only = current_user["role"] == "investigator"
    scope_sql = "AND c.assigned_to_id = %(uid)s" if mine_only else ""
    params = {"uid": uid, "soon": today + timedelta(days=SOON_DAYS), "today": today, "since": datetime.now(timezone.utc) - timedelta(days=1), "name": current_user["full_name"]}
    with get_cursor() as cur:
        cur.execute(
            f"""SELECT d.*, c.title AS case_title, c.fir_number FROM case_deadlines d JOIN cases c ON c.case_id = d.case_id
                WHERE d.status = 'pending' AND d.due_on <= %(soon)s AND c.status <> 'closed' {scope_sql} ORDER BY d.due_on LIMIT 30""", params)
        deadlines = [{**_deadline_row(r, today), "case_title": r["case_title"], "fir_number": r["fir_number"]} for r in cur.fetchall()]
        cur.execute(
            f"""SELECT c.case_id, c.title, c.fir_number, c.due_date, c.priority FROM cases c
                WHERE c.status <> 'closed' AND c.due_date IS NOT NULL AND c.due_date < %(today)s {scope_sql} ORDER BY c.due_date LIMIT 20""", params)
        overdue_cases = [{"case_id": str(r["case_id"]), "title": r["title"], "fir_number": r["fir_number"], "due_date": r["due_date"].isoformat(), "days_overdue": (today - r["due_date"]).days, "priority": r["priority"]} for r in cur.fetchall()]
        cur.execute(
            f"""SELECT e.case_id, c.title, count(*) AS n, max(e.occurred_at) AS latest, array_agg(DISTINCT e.actor) AS actors
                FROM case_events e JOIN cases c ON c.case_id = e.case_id
                WHERE e.occurred_at >= %(since)s AND e.actor <> %(name)s AND c.status <> 'closed' {scope_sql}
                GROUP BY e.case_id, c.title ORDER BY latest DESC LIMIT 10""", params)
        changed = [{"case_id": str(r["case_id"]), "title": r["title"], "events": r["n"], "by": [a for a in r["actors"] if a][:3], "latest": r["latest"].isoformat()} for r in cur.fetchall()]
        cur.execute("SELECT count(*) AS n FROM alerts WHERE owner_id = %s AND read_status = false", (uid,))
        unread = cur.fetchone()["n"]
        cur.execute("SELECT merge_id, primary_suspect_id, duplicate_suspect_id, status FROM merge_requests WHERE created_by_id = %s AND status = 'pending_approval' ORDER BY created_at DESC LIMIT 10", (uid,))
        waiting = [{"merge_id": str(r["merge_id"]), "primary": r["primary_suspect_id"], "duplicate": r["duplicate_suspect_id"]} for r in cur.fetchall()]
        cur.execute(f"SELECT count(*) AS n FROM cases c WHERE c.status <> 'closed' {scope_sql}", params)
        open_cases = cur.fetchone()["n"]
        # Cases nobody owns yet (in the caller's own jurisdiction, because of row-level security): the things a new officer can pick up.
        unassigned = []
        if current_user["role"] in EDITORS:
            cur.execute("SELECT case_id, title, fir_number, priority FROM cases WHERE status <> 'closed' AND assigned_to_id IS NULL ORDER BY (priority = 'urgent') DESC, (priority = 'high') DESC, opened_at DESC LIMIT 10")
            unassigned = [{"case_id": str(r["case_id"]), "title": r["title"], "fir_number": r["fir_number"], "priority": r["priority"]} for r in cur.fetchall()]
    log_action(current_user, action="view_my_day", resource="me:today")
    return {"date": today.isoformat(), "scope": "assigned" if mine_only else "all_visible", "open_cases": open_cases, "deadlines": deadlines, "overdue_cases": overdue_cases,
            "changed_by_others": changed, "unread_alerts": unread, "merges_waiting": waiting, "unassigned": unassigned}
