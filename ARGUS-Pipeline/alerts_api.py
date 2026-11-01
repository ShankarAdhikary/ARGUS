"""The inbox, alert rules and notification preferences. Everything here belongs to the signed-in person.

Visibility: a person sees their own alerts and rules. Rows created before ownership existed (owner_id NULL) are visible only to the
cross-jurisdiction roles. Nobody can read, change or mark read another person's alert or rule.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import inbox
import rules_engine
from audit import log_action
from auth_security import get_current_user, oidc_enabled
from db import get_cursor
from request_context import CROSS_JURISDICTION_ROLES

router = APIRouter(prefix="/api/v1", tags=["alerts"])
MAX_RULES_PER_USER = 50
RuleType = Literal["entity", "burner_phone", "pattern"]


def _mine(user: dict, alias: str = "") -> tuple[str, list]:
    """SQL condition limiting rows to the caller's (plus, for cross-jurisdiction roles, legacy ownerless rows)."""
    col = f"{alias}owner_id"
    if user["role"] in CROSS_JURISDICTION_ROLES:
        return f"({col} = %s OR {col} IS NULL)", [str(user["user_id"])]
    return f"{col} = %s", [str(user["user_id"])]


class RuleCreate(BaseModel):
    rule_type: RuleType = "entity"
    name: Optional[str] = Field(default=None, max_length=100)
    entity_value: Optional[str] = Field(default=None, max_length=200)
    params: dict = Field(default_factory=dict)
    notify_email: bool = False
    notify_sms: bool = False


class RulePatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)
    params: Optional[dict] = None
    active: Optional[bool] = None
    notify_email: Optional[bool] = None
    notify_sms: Optional[bool] = None


class PreviewRequest(BaseModel):
    rule_type: Literal["burner_phone", "pattern"]
    params: dict = Field(default_factory=dict)


class Preferences(BaseModel):
    notify_email: bool
    notify_sms: bool


def rule_public(r: dict) -> dict:
    return {
        "rule_id": str(r["rule_id"]), "rule_type": r["rule_type"], "name": r.get("name"), "entity_value": r.get("entity_value"), "params": r.get("params") or {},
        "active": r["active"], "notify_email": r["notify_email"], "notify_sms": r["notify_sms"], "created_at": r["created_at"].isoformat(),
        "last_evaluated_at": r["last_evaluated_at"].isoformat() if r.get("last_evaluated_at") else None, "legacy": r.get("owner_id") is None,
    }


def _bad(detail: str):
    raise HTTPException(status_code=422, detail=detail)


# ---------------------------------------------------------------------------------------------------------------------------------
# Inbox
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/alerts")
async def list_alerts(unread: bool = Query(default=False), kind: Optional[str] = Query(default=None, max_length=30),
                      limit: int = Query(default=200, ge=1, le=500), current_user: dict = Depends(get_current_user)):
    cond, params = _mine(current_user)
    where = [cond]
    if unread:
        where.append("read_status = false")
    if kind:
        where.append("kind = %s"); params.append(kind)
    with get_cursor() as cur:
        cur.execute(f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY triggered_at DESC LIMIT %s", [*params, limit])
        rows = cur.fetchall()
    log_action(current_user, action="list_alerts", resource="alerts")
    return [
        {"alert_id": str(r["alert_id"]), "rule_id": str(r["rule_id"]) if r["rule_id"] else "", "entity_value": r["entity_value"] or "", "message": r["message"],
         "triggered_at": r["triggered_at"].isoformat(), "read_status": r["read_status"], "kind": r["kind"], "title": r.get("title") or "", "link": r.get("link"), "severity": r["severity"]}
        for r in rows
    ]


@router.get("/alerts/unread-count")
async def unread_count(current_user: dict = Depends(get_current_user)):
    cond, params = _mine(current_user)
    with get_cursor() as cur:
        cur.execute(f"SELECT count(*) AS n, count(*) FILTER (WHERE severity = 'high') AS high FROM alerts WHERE {cond} AND read_status = false", params)
        row = cur.fetchone()
    return {"unread": row["n"], "high": row["high"]}


@router.post("/alerts/read-all")
async def mark_all_alerts_read(current_user: dict = Depends(get_current_user)):
    cond, params = _mine(current_user)
    with get_cursor(commit=True) as cur:
        cur.execute(f"UPDATE alerts SET read_status = true WHERE read_status = false AND {cond}", params)
        updated = cur.rowcount
    log_action(current_user, action="alerts_mark_all_read", resource="alerts")
    return {"updated": updated}


@router.post("/alerts/{alert_id}/read")
async def mark_alert_read(alert_id: str, current_user: dict = Depends(get_current_user)):
    cond, params = _mine(current_user)
    try:
        with get_cursor(commit=True) as cur:
            cur.execute(f"UPDATE alerts SET read_status = true WHERE alert_id = %s AND {cond} RETURNING alert_id", [alert_id, *params])
            found = cur.fetchone()
    except Exception:                                      # a malformed id is simply "not found"
        found = None
    if not found:
        raise HTTPException(status_code=404, detail="Alert not found.")             # also what someone else's alert answers
    return {"alert_id": alert_id, "read_status": True}


# ---------------------------------------------------------------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/alerts/rules")
async def list_alert_rules(current_user: dict = Depends(get_current_user)):
    cond, params = _mine(current_user)
    with get_cursor() as cur:
        cur.execute(f"SELECT * FROM alert_rules WHERE {cond} ORDER BY created_at DESC", params)
        return [rule_public(r) for r in cur.fetchall()]


@router.post("/alerts/rules")
async def create_alert_rule(payload: RuleCreate, current_user: dict = Depends(get_current_user)):
    name = (payload.name or "").strip() or None
    entity = (payload.entity_value or "").strip() or None
    if payload.rule_type == "entity":
        if not entity:
            _bad("Say which person, phone or account to watch.")
        params = {}
    else:
        entity = None
        try:
            params = rules_engine.validate_params(payload.rule_type, payload.params)
        except (ValueError, TypeError) as exc:
            _bad(str(exc))
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT count(*) AS n FROM alert_rules WHERE owner_id = %s", (str(current_user["user_id"]),))
        if cur.fetchone()["n"] >= MAX_RULES_PER_USER:
            raise HTTPException(status_code=409, detail=f"You can have at most {MAX_RULES_PER_USER} rules.")
        cur.execute(
            """
            INSERT INTO alert_rules (rule_type, name, entity_value, params, created_by, owner_id, owner_role, owner_jurisdiction, notify_email, notify_sms)
            VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s) RETURNING *
            """,
            (payload.rule_type, name, entity, __import__("json").dumps(params), current_user["full_name"], str(current_user["user_id"]),
             current_user["role"], current_user["jurisdiction"], payload.notify_email, payload.notify_sms),
        )
        row = cur.fetchone()
    log_action(current_user, action="create_alert_rule", resource=f"rule:{row['rule_id']}", extra={"type": payload.rule_type})
    return rule_public(row)


@router.patch("/alerts/rules/{rule_id}")
async def update_alert_rule(rule_id: str, patch: RulePatch, current_user: dict = Depends(get_current_user)):
    cond, mine = _mine(current_user)
    fields = patch.model_fields_set
    if not fields:
        _bad("Nothing to change.")
    with get_cursor(commit=True) as cur:
        try:
            cur.execute(f"SELECT * FROM alert_rules WHERE rule_id = %s AND {cond} FOR UPDATE", [rule_id, *mine])
        except Exception:
            raise HTTPException(status_code=404, detail="Rule not found.")
        rule = cur.fetchone()
        if not rule:
            raise HTTPException(status_code=404, detail="Rule not found.")
        sets, vals = [], []
        if "name" in fields:
            sets.append("name = %s"); vals.append((patch.name or "").strip() or None)
        if "params" in fields and patch.params is not None:
            if rule["rule_type"] == "entity":
                _bad("A watch rule has no parameters.")
            try:
                sets.append("params = %s::jsonb"); vals.append(__import__("json").dumps(rules_engine.validate_params(rule["rule_type"], {**(rule["params"] or {}), **patch.params})))
            except (ValueError, TypeError) as exc:
                _bad(str(exc))
        for f in ("active", "notify_email", "notify_sms"):
            if f in fields and getattr(patch, f) is not None:
                sets.append(f"{f} = %s"); vals.append(getattr(patch, f))
        if not sets:
            _bad("Nothing to change.")
        cur.execute(f"UPDATE alert_rules SET {', '.join(sets)} WHERE rule_id = %s RETURNING *", [*vals, rule_id])
        row = cur.fetchone()
    log_action(current_user, action="update_alert_rule", resource=f"rule:{rule_id}", extra={"fields": sorted(fields)})
    return rule_public(row)


@router.delete("/alerts/rules/{rule_id}")
async def delete_alert_rule(rule_id: str, current_user: dict = Depends(get_current_user)):
    cond, mine = _mine(current_user)
    try:
        with get_cursor(commit=True) as cur:
            cur.execute(f"DELETE FROM alert_rules WHERE rule_id = %s AND {cond} RETURNING rule_id", [rule_id, *mine])
            gone = cur.fetchone()
    except Exception:
        gone = None
    if not gone:
        raise HTTPException(status_code=404, detail="Rule not found.")
    log_action(current_user, action="delete_alert_rule", resource=f"rule:{rule_id}")
    return {"deleted": True}


@router.post("/alerts/rules/preview")
async def preview_rule(payload: PreviewRequest, current_user: dict = Depends(get_current_user)):
    """What this rule would match right now, as you (limited to what you may see). Creates nothing."""
    try:
        params = rules_engine.validate_params(payload.rule_type, payload.params)
    except (ValueError, TypeError) as exc:
        _bad(str(exc))
    owner = {k: current_user[k] for k in ("user_id", "employee_id", "full_name", "role", "jurisdiction")}
    found = await rules_engine.matches_for(payload.rule_type, owner, params)
    log_action(current_user, action="preview_alert_rule", resource=f"rule:{payload.rule_type}", extra={"matches": len(found)})
    return {"params": params, "total": len(found), "matches": [{"title": m["title"], "message": m["message"], "link": m["link"]} for m in found[:20]]}


@router.post("/alerts/rules/{rule_id}/run")
async def run_rule_now(rule_id: str, current_user: dict = Depends(get_current_user)):
    """Evaluate one of your rules immediately (new matches become alerts)."""
    cond, mine = _mine(current_user)
    try:
        with get_cursor() as cur:
            cur.execute(f"SELECT * FROM alert_rules WHERE rule_id = %s AND {cond}", [rule_id, *mine])
            rule = cur.fetchone()
    except Exception:
        rule = None
    if not rule or rule["rule_type"] == "entity":
        raise HTTPException(status_code=404, detail="Rule not found.")
    result = await rules_engine.evaluate_rule(rule)
    log_action(current_user, action="run_alert_rule", resource=f"rule:{rule_id}", extra=result)
    return result


# ---------------------------------------------------------------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/notifications/preferences")
async def get_preferences(current_user: dict = Depends(get_current_user)):
    """Whether to also receive email / SMS. Contact details are set by an administrator (never self-declared), so an alert cannot be
    redirected to an address the organisation did not verify."""
    if oidc_enabled():
        return {"supported": False, "reason": "Accounts are managed in the identity provider; alerts stay in the app.", "notify_email": False, "notify_sms": False, "email": None, "phone": None}
    import delivery
    with get_cursor() as cur:
        cur.execute("SELECT notify_email, notify_sms, email, phone FROM users WHERE user_id::text = %s", (str(current_user["user_id"]),))
        u = cur.fetchone()
    if not u:
        raise HTTPException(status_code=404, detail="Account not found.")
    mask = lambda s: None if not s else (s[:2] + "…" + s[-3:] if len(s) > 6 else "…")
    return {"supported": True, "notify_email": u["notify_email"], "notify_sms": u["notify_sms"], "email": mask(u["email"]), "phone": mask(u["phone"]),
            "email_available": bool(u["email"]) and delivery.email_configured(), "sms_available": bool(u["phone"]) and delivery.sms_configured()}


@router.put("/notifications/preferences")
async def set_preferences(payload: Preferences, current_user: dict = Depends(get_current_user)):
    if oidc_enabled():
        raise HTTPException(status_code=409, detail="Accounts are managed in the identity provider.")
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT email, phone FROM users WHERE user_id::text = %s FOR UPDATE", (str(current_user["user_id"]),))
        u = cur.fetchone()
        if not u:
            raise HTTPException(status_code=404, detail="Account not found.")
        if payload.notify_email and not u["email"]:
            _bad("No email address is on file for you: ask an administrator to add one.")
        if payload.notify_sms and not u["phone"]:
            _bad("No phone number is on file for you: ask an administrator to add one.")
        cur.execute("UPDATE users SET notify_email = %s, notify_sms = %s WHERE user_id::text = %s", (payload.notify_email, payload.notify_sms, str(current_user["user_id"])))
    log_action(current_user, action="set_notification_preferences", resource="notifications", extra=payload.model_dump())
    return {"notify_email": payload.notify_email, "notify_sms": payload.notify_sms}
