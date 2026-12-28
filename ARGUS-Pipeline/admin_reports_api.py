"""Administrator dashboards: audit-log search and export, login activity, jurisdiction-access report, and 'who viewed this case'.

Everything here reads the append-only audit log (and the users / notifications tables). Only counts and audit metadata are returned; no
password, token or case content is ever included. Viewing these reports is itself audited.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from audit import log_action
from auth_security import require_role
from db import get_cursor
from platform_api import _assert_case_scope, _fetch_case_detail

router = APIRouter(prefix="/api/v1", tags=["admin-reports"])

MAX_PAGE = 200
MAX_EXPORT = 10000
LOGIN_SUCCESS = ("login", "login_mfa", "login_mfa_recovery_code", "mfa_enrolled_login")
LOGIN_FAILURE = ("login_failed", "login_locked_out", "mfa_failed", "mfa_locked_out", "login_blocked_inactive")
DENIED = ("denied_out_of_jurisdiction", "denied_sensitive_case_access", "denied_sensitive_case_share", "voiceprint_denied")
CASE_ACCESS = (
    "view_case", "SENSITIVE_VIEW", "view_case_timeline", "view_evidence_ledger", "view_custody", "view_related_cases",
    "export_report", "view_export_history", "update_case", "approve_merge", "reject_merge", "revert_merge", "propose_merge",
    "watchlist_from_case", "face_hunt", "fingerprint_match", "voiceprint_match",
) + DENIED
CSV_COLUMNS = ["occurred_at", "user", "role", "action", "resource", "justification", "audit_id", "record_hash"]


def _like(text: str) -> str:
    """Escape LIKE wildcards so a search for '50%' matches literally."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def build_audit_filter(user=None, role=None, actions=None, resource=None, q=None, start=None, end=None) -> tuple[str, list]:
    """WHERE clause + params for the audit search. Pure, so the combinations are unit-tested."""
    where, params = [], []
    if user:
        where.append("user_full_name ILIKE %s ESCAPE '\\'"); params.append(_like(user))
    if role:
        where.append("role = %s"); params.append(role)
    if actions:
        where.append("action = ANY(%s)"); params.append(list(actions))
    if resource:
        where.append("resource ILIKE %s ESCAPE '\\'"); params.append(_like(resource))
    if q:
        where.append("(resource ILIKE %s ESCAPE '\\' OR justification ILIKE %s ESCAPE '\\' OR action ILIKE %s ESCAPE '\\' OR user_full_name ILIKE %s ESCAPE '\\')")
        params.extend([_like(q)] * 4)
    if start:
        where.append("occurred_at >= %s"); params.append(start)
    if end:
        where.append("occurred_at <= %s"); params.append(end)
    return (" WHERE " + " AND ".join(where)) if where else "", params


def _parse_ts(value: Optional[str], name: str) -> Optional[str]:
    if not value:
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be an ISO date or timestamp.")
    return value


def _row(r: dict) -> dict:
    return {
        "audit_id": str(r["audit_id"]), "user": r["user_full_name"], "role": r["role"], "action": r["action"],
        "resource": r["resource"], "justification": r["justification"], "occurred_at": r["occurred_at"].isoformat(),
        "record_hash": r["record_hash"], "details": r.get("details"),
    }


def _csv_cell(value) -> str:
    """Neutralise spreadsheet formula injection: audit text is user-influenced (names, justifications)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for r in rows:
        writer.writerow([_csv_cell(r.get(c)) for c in CSV_COLUMNS])
    return out.getvalue()


@router.get("/admin/audit/search")
async def search_audit(
    user: Optional[str] = None, role: Optional[str] = None, action: list[str] = Query(default=[]),
    resource: Optional[str] = None, q: Optional[str] = Query(default=None, max_length=200),
    start: Optional[str] = None, end: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=MAX_PAGE), offset: int = Query(default=0, ge=0, le=1_000_000),
    current_user: dict = Depends(require_role("admin")),
):
    where, params = build_audit_filter(user, role, action, resource, q, _parse_ts(start, "start"), _parse_ts(end, "end"))
    with get_cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM audit_log{where}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"SELECT * FROM audit_log{where} ORDER BY occurred_at DESC, audit_id DESC LIMIT %s OFFSET %s", params + [limit, offset])
        rows = cur.fetchall()
    return {"total": total, "limit": limit, "offset": offset, "items": [_row(r) for r in rows]}


@router.get("/admin/audit/export")
async def export_audit(
    user: Optional[str] = None, role: Optional[str] = None, action: list[str] = Query(default=[]),
    resource: Optional[str] = None, q: Optional[str] = Query(default=None, max_length=200),
    start: Optional[str] = None, end: Optional[str] = None,
    current_user: dict = Depends(require_role("admin")),
):
    where, params = build_audit_filter(user, role, action, resource, q, _parse_ts(start, "start"), _parse_ts(end, "end"))
    with get_cursor() as cur:
        cur.execute(f"SELECT * FROM audit_log{where} ORDER BY occurred_at DESC, audit_id DESC LIMIT %s", params + [MAX_EXPORT])
        rows = [_row(r) for r in cur.fetchall()]
    log_action(current_user, action="export_audit_log", resource="audit", extra={"rows": len(rows), "truncated": len(rows) >= MAX_EXPORT})
    return Response(to_csv(rows), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="argus-audit-log.csv"'})


@router.get("/admin/audit/actions")
async def audit_actions(current_user: dict = Depends(require_role("admin"))):
    with get_cursor() as cur:
        cur.execute("SELECT action, count(*) AS n FROM audit_log GROUP BY action ORDER BY n DESC")
        return [{"action": r["action"], "count": r["n"]} for r in cur.fetchall()]


@router.get("/admin/login-activity")
async def login_activity(days: int = Query(default=7, ge=1, le=90), dormant_days: int = Query(default=30, ge=7, le=365),
                         current_user: dict = Depends(require_role("admin"))):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with get_cursor() as cur:
        cur.execute(
            """SELECT date_trunc('day', occurred_at)::date AS day,
                      count(*) FILTER (WHERE action = ANY(%s)) AS successes,
                      count(*) FILTER (WHERE action = ANY(%s)) AS failures
               FROM audit_log WHERE occurred_at >= %s AND action = ANY(%s) GROUP BY 1 ORDER BY 1""",
            (list(LOGIN_SUCCESS), list(LOGIN_FAILURE), since, list(LOGIN_SUCCESS + LOGIN_FAILURE)),
        )
        daily = [{"day": r["day"].isoformat(), "successes": r["successes"], "failures": r["failures"]} for r in cur.fetchall()]
        cur.execute(
            """SELECT user_full_name AS account, count(*) FILTER (WHERE action IN ('login_failed','login_blocked_inactive')) AS failed,
                      count(*) FILTER (WHERE action IN ('login_locked_out','mfa_locked_out')) AS lockouts,
                      count(*) FILTER (WHERE action = 'mfa_failed') AS mfa_failed, max(occurred_at) AS last_attempt
               FROM audit_log WHERE occurred_at >= %s AND action = ANY(%s)
               GROUP BY 1 HAVING count(*) > 0 ORDER BY failed DESC, lockouts DESC LIMIT 25""",
            (since, list(LOGIN_FAILURE)),
        )
        failing = [{"account": r["account"], "failed": r["failed"], "lockouts": r["lockouts"], "mfa_failed": r["mfa_failed"],
                    "last_attempt": r["last_attempt"].isoformat()} for r in cur.fetchall()]
        cur.execute(
            """SELECT employee_id, full_name, role, jurisdiction, active, last_login_at FROM users
               ORDER BY last_login_at DESC NULLS LAST, full_name LIMIT 500"""
        )
        users = cur.fetchall()
    cutoff = datetime.now(timezone.utc) - timedelta(days=dormant_days)
    last_logins = [{"employee_id": u["employee_id"], "full_name": u["full_name"], "role": u["role"], "jurisdiction": u["jurisdiction"],
                    "active": u["active"], "last_login_at": u["last_login_at"].isoformat() if u["last_login_at"] else None} for u in users]
    dormant = [u for u, raw in zip(last_logins, users) if raw["active"] and (raw["last_login_at"] is None or raw["last_login_at"] < cutoff)]
    log_action(current_user, action="view_login_activity", resource="audit")
    return {"days": days, "dormant_days": dormant_days, "daily": daily, "failing_accounts": failing, "last_logins": last_logins, "dormant": dormant}


@router.get("/admin/access-report")
async def access_report(days: int = Query(default=30, ge=1, le=365), current_user: dict = Depends(require_role("admin"))):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with get_cursor() as cur:
        cur.execute(
            """SELECT * FROM (SELECT user_full_name AS "user", role,
                      count(*) FILTER (WHERE action = 'denied_out_of_jurisdiction') AS out_of_jurisdiction,
                      count(*) FILTER (WHERE action LIKE 'denied_sensitive%%') AS sensitive_denied,
                      count(*) FILTER (WHERE action = 'SENSITIVE_VIEW') AS sensitive_views,
                      count(*) FILTER (WHERE action = 'export_report') AS exports
               FROM audit_log WHERE occurred_at >= %s AND action IN ('denied_out_of_jurisdiction','denied_sensitive_case_access','denied_sensitive_case_share','SENSITIVE_VIEW','export_report')
               GROUP BY 1, 2) t ORDER BY out_of_jurisdiction + sensitive_denied DESC, sensitive_views DESC LIMIT 100""",
            (since,),
        )
        by_user = [dict(r) for r in cur.fetchall()]
        cur.execute(
            """SELECT occurred_at, user_full_name, role, action, resource FROM audit_log
               WHERE occurred_at >= %s AND action = ANY(%s) ORDER BY occurred_at DESC LIMIT 50""",
            (since, list(DENIED)),
        )
        recent_denials = [{"occurred_at": r["occurred_at"].isoformat(), "user": r["user_full_name"], "role": r["role"], "action": r["action"], "resource": r["resource"]} for r in cur.fetchall()]
        cur.execute(
            """SELECT coalesce(nullif(jurisdiction, ''), '(none)') AS jurisdiction, role, count(*) FILTER (WHERE active) AS active_users
               FROM users GROUP BY 1, 2 ORDER BY 1, 2"""
        )
        matrix = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT count(*) AS n FROM users WHERE active AND role = 'investigator' AND coalesce(jurisdiction, '') = ''")
        unscoped = cur.fetchone()["n"]
    log_action(current_user, action="view_access_report", resource="audit")
    return {"days": days, "by_user": by_user, "recent_denials": recent_denials, "jurisdiction_matrix": matrix, "investigators_without_jurisdiction": unscoped}


@router.get("/admin/notification-health")
async def notification_health(current_user: dict = Depends(require_role("admin"))):
    with get_cursor() as cur:
        cur.execute("SELECT channel, status, count(*) AS n FROM notifications GROUP BY 1, 2 ORDER BY 1, 2")
        counts = [{"channel": r["channel"], "status": r["status"], "count": r["n"]} for r in cur.fetchall()]
        cur.execute(
            """SELECT channel, last_error, count(*) AS n, max(created_at) AS latest FROM notifications
               WHERE status = 'failed' AND last_error IS NOT NULL GROUP BY 1, 2 ORDER BY latest DESC LIMIT 10"""
        )
        errors = [{"channel": r["channel"], "error": (r["last_error"] or "")[:200], "count": r["n"], "latest": r["latest"].isoformat()} for r in cur.fetchall()]
    return {"counts": counts, "recent_errors": errors}


@router.get("/cases/{case_id}/access-log")
async def case_access_log(case_id: str, limit: int = Query(default=100, ge=1, le=500), current_user: dict = Depends(require_role("admin", "supervisor"))):
    """Who opened, exported or tried to open this case. Reading it does not reveal the case itself, only who touched it."""
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    with get_cursor() as cur:
        cur.execute("SELECT case_id, is_sensitive FROM cases WHERE case_id = %s", (case_id,))
        case = cur.fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found.")
        cur.execute(
            """SELECT occurred_at, user_full_name, role, action, resource, justification FROM audit_log
               WHERE (resource = %s OR resource LIKE %s) AND action = ANY(%s) ORDER BY occurred_at DESC, audit_id DESC LIMIT %s""",
            (f"case:{case_id}", f"case:{case_id}:%", list(CASE_ACCESS), limit),
        )
        rows = cur.fetchall()
    viewers: dict[tuple, dict] = {}
    for r in rows:
        v = viewers.setdefault((r["user_full_name"], r["role"]), {"user": r["user_full_name"], "role": r["role"], "events": 0, "denied": 0, "last_at": r["occurred_at"].isoformat()})
        v["events"] += 1
        v["denied"] += r["action"] in DENIED
    log_action(current_user, action="view_case_access_log", resource=f"case:{case_id}:access")
    return {
        "case_id": str(case["case_id"]), "is_sensitive": case["is_sensitive"], "viewers": sorted(viewers.values(), key=lambda v: -v["events"]),
        "events": [{"occurred_at": r["occurred_at"].isoformat(), "user": r["user_full_name"], "role": r["role"], "action": r["action"],
                    "resource": r["resource"], "justification": r["justification"]} for r in rows],
    }
