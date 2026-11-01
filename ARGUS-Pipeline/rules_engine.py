"""Evaluating alert rules and reminders. Runs on a schedule (run_forever, started by the API) and on demand (preview / 'run now').

Each rule is evaluated AS ITS OWNER: a scoped officer's rule only ever sees what that officer is allowed to see (their jurisdiction), and a rule
whose owner is deactivated is skipped. Alerts are created idempotently (inbox.create_alert dedupe keys), so re-evaluating never repeats an alert.
Only one process evaluates at a time (a Postgres advisory lock), so running several API workers is safe.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi.concurrency import run_in_threadpool

import config
import delivery
import inbox
from auth_security import oidc_enabled
from db import get_cursor
from request_context import CROSS_JURISDICTION_ROLES
from scoping import SUSPECT_IN_SCOPE

logger = logging.getLogger("argus.rules")
LOCK_ID = 724003
RULE_TYPES = ("entity", "burner_phone", "pattern")

BURNER_QUERY = f"""
MATCH (c:Phone)-[call:CALLED]->(p:Phone)
WHERE call.timestamp >= $since
WITH p, count(DISTINCT c) AS callers
WHERE callers >= $min
  AND ($scope IS NULL OR EXISTS {{ (s:Suspect)-[:USES_PHONE]->(p) WHERE {SUSPECT_IN_SCOPE} }})
RETURN p.id AS phone, callers ORDER BY callers DESC, phone LIMIT 50
"""

DEFAULT_PARAMS = {
    "burner_phone": {"min_callers": 10, "window_days": 7, "severity": "normal"},
    "pattern": {"min_confidence": 0.8, "pattern_type": None, "severity": "normal"},
}


MAX_ALERTS_PER_RULE = 10


def cap_matches(found: list[dict], limit: int = MAX_ALERTS_PER_RULE) -> tuple[list[dict], int]:
    """Only the first `limit` matches (the query orders strongest first) raise their own alert; the rest are summarised, so a broad rule
    cannot bury the inbox. Returns (matches that alert, how many were held back)."""
    return found[:limit], max(0, len(found) - limit)


def validate_params(rule_type: str, params: dict) -> dict:
    """Normalised, bounded parameters for a rule type (raises ValueError with a message fit to show the user)."""
    p = {**DEFAULT_PARAMS.get(rule_type, {}), **{k: v for k, v in (params or {}).items() if v is not None}}
    if rule_type == "burner_phone":
        min_callers, window = int(p["min_callers"]), int(p["window_days"])
        if not 3 <= min_callers <= 1000:
            raise ValueError("min_callers must be between 3 and 1000.")
        if not 1 <= window <= 365:
            raise ValueError("window_days must be between 1 and 365.")
        out = {"min_callers": min_callers, "window_days": window}
    elif rule_type == "pattern":
        conf = float(p["min_confidence"])
        if not 0.5 <= conf <= 1.0:
            raise ValueError("min_confidence must be between 0.5 and 1.0.")
        ptype = p.get("pattern_type")
        known = ("phone_cluster_hub", "financial_structuring", "central_network_hub", "repeat_offender_recurrence", "co_accused_cluster")
        if ptype and ptype not in known:
            raise ValueError("Unknown pattern type.")
        out = {"min_confidence": round(conf, 2), "pattern_type": ptype or None}
    else:
        return {}
    if p.get("severity", "normal") not in inbox.SEVERITIES:
        raise ValueError("severity must be 'normal' or 'high'.")
    out["severity"] = p.get("severity", "normal")
    return out


def owner_context(rule: dict) -> Optional[dict]:
    """The user a rule runs as, from current account data (so role/jurisdiction changes apply), or None to skip the rule."""
    if not rule.get("owner_id"):
        return None
    if oidc_enabled():
        return {"user_id": rule["owner_id"], "employee_id": rule["owner_id"], "full_name": "", "role": rule.get("owner_role") or "investigator", "jurisdiction": rule.get("owner_jurisdiction") or ""}
    with get_cursor() as cur:
        cur.execute("SELECT user_id, employee_id, full_name, role, jurisdiction, active FROM users WHERE user_id::text = %s", (rule["owner_id"],))
        u = cur.fetchone()
    if not u or not u["active"]:
        return None
    return {"user_id": str(u["user_id"]), "employee_id": u["employee_id"], "full_name": u["full_name"], "role": u["role"], "jurisdiction": u["jurisdiction"]}


def _scope_of(owner: dict) -> Optional[str]:
    return None if owner["role"] in CROSS_JURISDICTION_ROLES else owner["jurisdiction"]


def match_burner_phones(owner: dict, params: dict, now: Optional[datetime] = None) -> list[dict]:
    from platform_api import _neo4j
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=params["window_days"])).strftime("%Y-%m-%dT%H:%M:%S")
    week = (now or datetime.now(timezone.utc)).strftime("%G-W%V")
    with _neo4j.session() as session:
        rows = session.run(BURNER_QUERY, since=since, min=params["min_callers"], scope=_scope_of(owner)).data()
    return [{"key": f"burner:{r['phone']}:{week}", "entity": r["phone"], "title": "Phone with many callers",
             "message": f"Phone {r['phone']} received calls from {r['callers']} different numbers in the last {params['window_days']} day(s).",
             "link": f"/entity/phone/{r['phone']}", "detail": {"phone": r["phone"], "callers": r["callers"]}} for r in rows]


async def match_patterns(owner: dict, params: dict) -> list[dict]:
    from platform_api import list_patterns
    out = []
    for p in await list_patterns(owner):
        if p.get("status") == "new" and p["confidence"] >= params["min_confidence"] and (not params.get("pattern_type") or p["pattern_type"] == params["pattern_type"]):
            out.append({"key": f"pattern:{p['pattern_id']}", "entity": None, "title": "New pattern detected", "message": p["description"],
                        "link": f"/patterns/{p['pattern_id']}", "detail": {"pattern_id": p["pattern_id"], "confidence": p["confidence"], "type": p["pattern_type"]}})
    return out


async def matches_for(rule_type: str, owner: dict, params: dict, now: Optional[datetime] = None) -> list[dict]:
    if rule_type == "burner_phone":
        return await run_in_threadpool(match_burner_phones, owner, params, now)
    if rule_type == "pattern":
        return await match_patterns(owner, params)
    return []


async def evaluate_rule(rule: dict, now: Optional[datetime] = None) -> dict:
    """Run one rule as its owner and create any new alerts. Returns {matches, created}."""
    owner = await run_in_threadpool(owner_context, rule)
    if owner is None:
        return {"matches": 0, "created": 0, "skipped": "owner unavailable"}
    params = validate_params(rule["rule_type"], rule.get("params") or {})
    found = await matches_for(rule["rule_type"], owner, params, now)
    channels = [c for c, on in (("email", rule.get("notify_email")), ("sms", rule.get("notify_sms"))) if on]
    created = 0
    if found:
        with get_cursor(commit=True) as cur:
            shown, held_back = cap_matches(found)
            for m in shown:
                if inbox.create_alert(cur, owner_id=rule["owner_id"], kind=rule["rule_type"], title=m["title"], message=m["message"], link=m["link"],
                                      severity=params.get("severity", "normal"), rule_id=str(rule["rule_id"]), entity_value=m["entity"],
                                      dedupe_key=f"{rule['rule_id']}:{m['key']}", rule_channels=channels):
                    created += 1
            if held_back:
                day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
                inbox.create_alert(cur, owner_id=rule["owner_id"], kind=rule["rule_type"], title="More matches",
                                   message=f"{held_back} further match(es) from this rule are not shown as separate alerts. Open the rule and use Preview to see them all.",
                                   link="/alerts", severity="normal", rule_id=str(rule["rule_id"]), dedupe_key=f"{rule['rule_id']}:more:{day}")
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE alert_rules SET last_evaluated_at = now() WHERE rule_id = %s", (rule["rule_id"],))
    return {"matches": len(found), "created": created}


def due_reminders(today=None) -> int:
    """Tell assignees about cases due within a day (or overdue). One reminder per case per due date and state."""
    today = today or datetime.now(timezone.utc).date()
    made = 0
    with get_cursor(commit=True) as cur:
        cur.execute(
            "SELECT case_id, title, assigned_to_id, due_date FROM cases WHERE status <> 'closed' AND assigned_to_id IS NOT NULL AND due_date IS NOT NULL AND due_date <= %s",
            (today + timedelta(days=1),),
        )
        for c in cur.fetchall():
            days = (c["due_date"] - today).days
            state, title, severity = ("overdue", "Case overdue", "high") if days < 0 else ("today", "Case due today", "high") if days == 0 else ("tomorrow", "Case due tomorrow", "normal")
            if inbox.create_alert(cur, owner_id=c["assigned_to_id"], kind="case_due", title=title, message=f"{title}: {c['title']}", link=f"/cases/{c['case_id']}",
                                  severity=severity, dedupe_key=f"due:{c['case_id']}:{c['due_date']}:{state}"):
                made += 1
    return made


def deadline_reminders(today=None) -> int:
    """Remind the case's assignee (or whoever opened it) about pending deadlines 7, 3 and 1 day(s) ahead, on the day, and once overdue.
    One alert per deadline per stage, so re-running never repeats one."""
    from case_planning_api import reminder_state  # local import: planning imports platform code that imports this module's siblings
    today = today or datetime.now(timezone.utc).astimezone().date()
    made = 0
    with get_cursor(commit=True) as cur:
        cur.execute(
            """SELECT d.deadline_id, d.title, d.kind, d.due_on, d.case_id, c.title AS case_title, coalesce(c.assigned_to_id, d.created_by_id) AS owner
               FROM case_deadlines d JOIN cases c ON c.case_id = d.case_id
               WHERE d.status = 'pending' AND c.status <> 'closed' AND d.due_on <= %s""",
            (today + timedelta(days=7),),
        )
        for d in cur.fetchall():
            days = (d["due_on"] - today).days
            state = reminder_state(days)
            if not state or not d["owner"]:
                continue
            when = "is overdue" if days < 0 else "is due today" if days == 0 else f"is due in {days} day(s)"
            if inbox.create_alert(cur, owner_id=d["owner"], kind="deadline", title="Deadline overdue" if days < 0 else "Deadline approaching",
                                  message=f"{d['title']} {when} ({d['case_title']}).", link=f"/cases/{d['case_id']}",
                                  severity="high" if days <= 1 else "normal", dedupe_key=f"deadline:{d['deadline_id']}:{state}"):
                made += 1
    return made


async def run_once(now: Optional[datetime] = None) -> dict:
    """One evaluation pass over every active rule plus reminders. Skips (returns locked=True) if another process is already doing it."""
    summary = {"locked": False, "rules": 0, "created": 0, "reminders": 0, "errors": 0}
    with get_cursor(commit=True) as lock:
        lock.execute("SELECT pg_try_advisory_xact_lock(%s) AS got", (LOCK_ID,))
        if not lock.fetchone()["got"]:
            summary["locked"] = True
            return summary
        with get_cursor() as cur:
            cur.execute("SELECT * FROM alert_rules WHERE active AND rule_type IN ('burner_phone', 'pattern') AND owner_id IS NOT NULL")
            rules = cur.fetchall()
        for rule in rules:
            try:
                out = await evaluate_rule(rule, now)
                summary["rules"] += 1
                summary["created"] += out["created"]
            except Exception:
                summary["errors"] += 1
                logger.warning("rule %s failed", rule.get("rule_id"), exc_info=True)
        try:
            from saved_api import evaluate_saved_searches
            out = await evaluate_saved_searches()
            summary["created"] += out["alerts"]
            summary["errors"] += out["errors"]
        except Exception:
            summary["errors"] += 1
            logger.warning("saved search evaluation failed", exc_info=True)
        try:
            summary["reminders"] = await run_in_threadpool(due_reminders) + await run_in_threadpool(deadline_reminders)
        except Exception:
            summary["errors"] += 1
            logger.warning("due reminders failed", exc_info=True)
    return summary


async def run_forever() -> None:
    """Background loop: deliver pending email/SMS often, evaluate rules less often. Started once per API process."""
    last_rules = 0.0
    while True:
        try:
            await run_in_threadpool(delivery.process_outbox)
            if time.monotonic() - last_rules >= config.RULES_INTERVAL_SECONDS:
                last_rules = time.monotonic()
                await run_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("notification loop iteration failed", exc_info=True)
        await asyncio.sleep(config.NOTIFY_INTERVAL_SECONDS)
