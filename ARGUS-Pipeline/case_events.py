"""The case timeline: one row per thing that happened on a case. Recording is best-effort for incidental events (a failure to log
must not undo the action itself) and transactional for lifecycle changes (record_in_cursor)."""

from __future__ import annotations

import json
import logging
from typing import Optional

from db import get_cursor

logger = logging.getLogger("argus.case_events")

# event_type -> short human label (the UI translates these keys; unknown types still render with their raw name)
EVENT_TYPES = (
    "created", "status_changed", "assigned", "unassigned", "due_date_changed", "priority_changed",
    "note_added", "entity_pinned", "merge_proposed", "merge_approved", "merge_rejected", "merge_reverted",
    "share_created", "report_exported", "evidence_uploaded", "evidence_verified",
    "deadline_added", "deadline_done", "deadline_cancelled", "deadline_reopened", "deadline_moved", "diary_entry",
)


def record_in_cursor(cur, case_id: str, event_type: str, user: dict, detail: Optional[dict] = None) -> None:
    cur.execute(
        "INSERT INTO case_events (case_id, event_type, actor, actor_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)",
        (case_id, event_type, user["full_name"], str(user.get("user_id") or ""), json.dumps(detail or {}, default=str, sort_keys=True)),
    )


def record(case_id: str, event_type: str, user: dict, detail: Optional[dict] = None) -> None:
    """Best-effort: the timeline is a convenience, so a failure here is logged, never raised."""
    try:
        with get_cursor(commit=True) as cur:
            record_in_cursor(cur, str(case_id), event_type, user, detail)
    except Exception:
        logger.warning("could not record case event %s on %s", event_type, case_id, exc_info=True)


def event_text(event_type: str, detail: dict) -> str:
    """One English line for an event, used in exported reports (the web app words them itself, in the user's language)."""
    d = detail or {}
    g = lambda k: str(d.get(k) or "")
    return {
        "created": f"Case opened ({g('fir_number')})",
        "status_changed": f"Status {g('from')} -> {g('to')}" + (f" ({g('reason')})" if d.get("reason") else ""),
        "priority_changed": f"Priority {g('from')} -> {g('to')}",
        "due_date_changed": f"Due date set to {g('to')}" if d.get("to") else "Due date cleared",
        "assigned": f"Assigned to {g('to')}",
        "unassigned": f"Unassigned (was {g('from')})",
        "note_added": "Added a note",
        "entity_pinned": f"Pinned {g('entity_type')}: {g('entity_value')}",
        "merge_proposed": f"Proposed merging {g('duplicate')} into {g('primary')}",
        "merge_approved": f"Merge approved: {g('duplicate')} into {g('primary')}",
        "merge_rejected": f"Merge rejected: {g('duplicate')} into {g('primary')}",
        "merge_reverted": f"Merge reverted: {g('duplicate')} from {g('primary')}",
        "share_created": "Created a share link",
        "report_exported": f"Exported a report ({g('template')}, {g('format')})",
        "evidence_uploaded": f"Evidence uploaded: {g('file_name')}",
        "deadline_added": f"Deadline added: {g('title')} ({g('due_on')})",
        "deadline_done": f"Deadline done: {g('title')}",
        "deadline_cancelled": f"Deadline cancelled: {g('title')}",
        "deadline_reopened": f"Deadline reopened: {g('title')}",
        "deadline_moved": f"Deadline moved: {g('title')} {g('from')} -> {g('to')}",
        "diary_entry": f"Diary entry for {g('entry_date')}",
        "evidence_verified": f"Evidence {'verified intact' if d.get('intact') else 'FAILED verification'}: {g('file_name')}",
    }.get(event_type, event_type)
