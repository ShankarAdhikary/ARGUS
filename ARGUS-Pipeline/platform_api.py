"""ARGUS platform track: auth, cases, audit, entity resolution, centrality,
patterns, alerts, reports, and admin — the API-contract endpoints frozen in
WORK_PLAN_24H.md that the frontend calls with a mock fallback until these
ship. Wired into `main.py` via `app.include_router(platform_router)`.
"""

import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

import networkx as nx
from elasticsearch import Elasticsearch, helpers as es_helpers
import redis
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from neo4j import GraphDatabase
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from rapidfuzz import fuzz

import account_policy
import config
import case_events
import inbox
import revocation
from audit import log_action, verify_chain
from indic_text import canonical_name
from resolve_scoring import score_name_candidate
from scoping import SUSPECT_IN_SCOPE, node_in_scope
from wsrs import WS_NETWORKS, WS_TERMS
from request_context import may_cross_jurisdiction
from auth_security import (
    create_access_token,
    create_case_share_token,
    decode_case_share_token,
    create_purpose_token,
    decode_purpose_token,
    decrypt_secret,
    encrypt_secret,
    get_current_user,
    hash_password,
    hash_recovery_code,
    oidc_enabled,
    public_auth_config,
    new_recovery_codes,
    new_totp_secret,
    provisioning_uri,
    require_role,
    verify_password,
    verify_totp,
)
from config import SHARE_TOKEN_MINUTES, ELASTICSEARCH_URL, ES_AUTH_KWARGS, LOGIN_LOCKOUT_SECONDS, MFA_REQUIRED_ROLES, LOGIN_MAX_FAILURES, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USER, REDIS_HOST, REDIS_PASSWORD, REDIS_PORT
from db import get_cursor

router = APIRouter(prefix="/api/v1")

_redis = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0, password=REDIS_PASSWORD)
_neo4j = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))


# ---------------------------------------------------------------------------
# Alerts helper — called from here and from main.py's ingestion endpoints so
# every newly extracted entity is checked against active watch rules.
# ---------------------------------------------------------------------------

def check_and_fire_alerts(entity_values: list[str]) -> None:
    """Called after new data is ingested: alert the owner of every active watch rule whose entity just appeared.
    One alert per rule and entity per day, so repeated uploads do not flood the inbox. Legacy rules (no owner) alert cross-jurisdiction roles."""
    values = {v.strip().lower(): v.strip() for v in entity_values if v and v.strip()}
    if not values:
        return
    today = datetime.now(timezone.utc).date().isoformat()
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT rule_id, entity_value, owner_id, notify_email, notify_sms FROM alert_rules WHERE active AND rule_type = 'entity' AND entity_value IS NOT NULL")
        for rule in cur.fetchall():
            key = rule["entity_value"].strip().lower()
            if key in values:
                inbox.create_alert(
                    cur, owner_id=rule["owner_id"], kind="watch", title="Watched entity appeared",
                    message=f'Watched entity "{values[key]}" appeared in newly ingested data.', link=f"/search?q={values[key]}",
                    rule_id=str(rule["rule_id"]), entity_value=values[key], dedupe_key=f"{rule['rule_id']}:{key}:{today}",
                    rule_channels=[c for c, on in (("email", rule["notify_email"]), ("sms", rule["notify_sms"])) if on],
                )
        # Entities on someone's watchlists (private lists; the owner is alerted, once per item per day).
        cur.execute(
            "SELECT i.item_id, i.entity_key, i.entity_value, w.owner_id, w.name FROM watchlist_items i JOIN watchlists w ON w.watchlist_id = i.watchlist_id WHERE i.entity_key = ANY(%s)",
            (list(values),),
        )
        for item in cur.fetchall():
            shown = values.get(item["entity_key"], item["entity_value"])
            inbox.create_alert(cur, owner_id=item["owner_id"], kind="watch", title="Watchlist match",
                               message=f'"{shown}" from your watchlist "{item["name"]}" appeared in newly ingested data.', link=f"/search?q={shown}",
                               entity_value=shown, dedupe_key=f"wl:{item['item_id']}:{today}")


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class LoginRequest(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


_login_redis = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=1, password=REDIS_PASSWORD)


def _lockout_key(employee_id: str) -> str:
    return f"argus:login_fail:{employee_id.lower()}"


def _local_auth_only() -> None:
    if oidc_enabled():
        raise HTTPException(status_code=400, detail="Sign-in is handled by the organisation's identity provider.")


@router.get("/auth/config")
async def auth_config():
    """Public: tells the web app whether to show the password form or start single sign-on (and where)."""
    return public_auth_config()


@router.post("/auth/login")
async def login(payload: LoginRequest):
    _local_auth_only()
    # Brute-force protection. Police mode fails closed if Redis cannot enforce the limit.
    key = _lockout_key(payload.employee_id)
    try:
        failures = int(_login_redis.get(key) or 0)
    except Exception as exc:
        if config.POLICE_MODE:
            raise HTTPException(status_code=503, detail="Sign-in temporarily unavailable.") from exc
        failures = 0
    if failures >= LOGIN_MAX_FAILURES:
        log_action({"full_name": payload.employee_id, "role": "anonymous"}, action="login_locked_out", resource="auth")
        raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")
    with get_cursor() as cur:
        cur.execute("SELECT * FROM users WHERE employee_id = %s", (payload.employee_id,))
        user = cur.fetchone()
    if not user or not verify_password(payload.password, user["password_hash"], user["salt"]):
        try:
            if _login_redis.incr(key) == 1:
                _login_redis.expire(key, LOGIN_LOCKOUT_SECONDS)
        except Exception as exc:
            if config.POLICE_MODE:
                raise HTTPException(status_code=503, detail="Sign-in temporarily unavailable.") from exc
        log_action({"full_name": payload.employee_id, "role": "anonymous"}, action="login_failed", resource="auth")
        raise HTTPException(status_code=401, detail="Invalid employee ID or password.")
    try:
        _login_redis.delete(key)
    except Exception:
        pass
    # The password was right, so it is safe to say why the account cannot be used (nothing is revealed to someone guessing).
    if not user.get("active", True):
        log_action({"full_name": user["full_name"], "role": user["role"]}, action="login_blocked_inactive", resource="auth")
        raise HTTPException(status_code=403, detail="This account is disabled. Contact your administrator.")
    if user.get("must_change_password"):
        # A temporary password (set by an administrator) can only be used to choose a new one, before anything else, including MFA.
        log_action({"full_name": user["full_name"], "role": user["role"]}, action="login_password_change_required", resource="auth")
        return {"password_change_required": True, "change_token": create_purpose_token(str(user["user_id"]), "pwd_change", minutes=10)}
    if user["mfa_enabled"] or user["role"] in MFA_REQUIRED_ROLES:
        # Password accepted; a second factor is still needed before any session token is issued.
        log_action({"full_name": user["full_name"], "role": user["role"]}, action="login_password_ok_mfa_pending", resource="auth")
        return {
            "mfa_required": True,
            "enrollment_required": not user["mfa_enabled"],
            "mfa_token": create_purpose_token(str(user["user_id"]), "mfa"),
        }
    return _issue_session(user, action="login")


def _user_dict(user: dict) -> dict:
    return {
        "user_id": str(user["user_id"]),
        "employee_id": user["employee_id"],
        "full_name": user["full_name"],
        "role": user["role"],
        "jurisdiction": user["jurisdiction"],
    }


def _issue_session(user: dict, action: str, extra: Optional[dict] = None) -> dict:
    user_dict = _user_dict(user)
    token = create_access_token(user_dict)
    try:
        with get_cursor(commit=True) as cur:
            cur.execute("UPDATE users SET last_login_at = now() WHERE user_id = %s", (user["user_id"],))
    except Exception:
        logging.getLogger("argus.auth").warning("could not record last sign-in", exc_info=True)
    log_action(user_dict, action=action, resource="auth")
    return {"access_token": token, **user_dict, **(extra or {})}


# ---------------------------------------------------------------------------
# Password change (own password; and the forced change after an administrator set a temporary one)
# ---------------------------------------------------------------------------

class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class ForcedPasswordChange(BaseModel):
    change_token: str
    new_password: str = Field(min_length=1, max_length=200)


def _check_new_password(user: dict, new_password: str) -> None:
    from demo_guard import demo_passwords

    banned = demo_passwords() | {"password", "changeme", "admin123", "letmein"}
    problems = account_policy.password_problems(new_password, user["employee_id"], user["full_name"], banned)
    if problems:
        raise HTTPException(status_code=422, detail="The new password " + "; ".join(problems) + ".")
    if verify_password(new_password, user["password_hash"], user["salt"]):
        raise HTTPException(status_code=422, detail="The new password must be different from the current one.")


def _set_password(user: dict, new_password: str) -> None:
    password_hash, salt = hash_password(new_password)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE users SET password_hash = %s, salt = %s, must_change_password = false, password_changed_at = now() WHERE user_id = %s",
            (password_hash, salt, user["user_id"]),
        )
    revocation.revoke_user(str(user["user_id"]))           # every existing session ends; the person signs in again with the new password


@router.post("/auth/password")
async def change_own_password(payload: PasswordChange, current_user: dict = Depends(get_current_user)):
    _local_auth_only()
    user = _load_user(current_user["user_id"])
    if not verify_password(payload.current_password, user["password_hash"], user["salt"]):
        log_action(_user_dict(user), action="password_change_failed", resource="auth")
        raise HTTPException(status_code=403, detail="The current password is not correct.")
    _check_new_password(user, payload.new_password)
    _set_password(user, payload.new_password)
    log_action(_user_dict(user), action="password_changed", resource="auth")
    return {"changed": True, "sign_in_again": True}


@router.post("/auth/password/change-required")
async def change_required_password(payload: ForcedPasswordChange):
    """Complete the sign-in of an account whose password an administrator set: choose a permanent one (single use)."""
    _local_auth_only()
    user = _load_user(decode_purpose_token(payload.change_token, "pwd_change"))
    if not user.get("must_change_password"):
        raise HTTPException(status_code=409, detail="This password has already been changed.")
    _check_new_password(user, payload.new_password)
    _set_password(user, payload.new_password)
    log_action(_user_dict(user), action="password_changed_after_reset", resource="auth")
    return {"changed": True, "sign_in_again": True}


# ---------------------------------------------------------------------------
# Multi-factor authentication (authenticator-app TOTP)
# ---------------------------------------------------------------------------

class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=16)


class MfaEnrollBeginRequest(BaseModel):
    mfa_token: str


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


def _load_user(user_id: str) -> dict:
    _local_auth_only()
    with get_cursor() as cur:
        cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
        user = cur.fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="Account no longer exists.")
    if not user.get("active", True):
        raise HTTPException(status_code=403, detail="This account is disabled. Contact your administrator.")
    return user


def _mfa_guard(user: dict) -> str:
    """Shared brute-force limiter for second-factor attempts; returns the Redis key."""
    key = _lockout_key(user["employee_id"])
    try:
        if int(_login_redis.get(key) or 0) >= LOGIN_MAX_FAILURES:
            log_action(_user_dict(user), action="mfa_locked_out", resource="auth")
            raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")
    except HTTPException:
        raise
    except Exception:
        pass
    return key


def _mfa_failed(user: dict, key: str) -> None:
    try:
        if _login_redis.incr(key) == 1:
            _login_redis.expire(key, LOGIN_LOCKOUT_SECONDS)
    except Exception:
        pass
    log_action(_user_dict(user), action="mfa_failed", resource="auth")
    raise HTTPException(status_code=401, detail="Invalid verification code.")


def _check_second_factor(user: dict, code: str) -> str:
    """Accept a current TOTP code or a one-time recovery code. Returns 'totp' or 'recovery'."""
    key = _mfa_guard(user)
    step = verify_totp(decrypt_secret(user["mfa_secret"]), code, user["mfa_last_step"]) if user["mfa_secret"] else None
    if step is not None:
        with get_cursor(commit=True) as cur:
            # Only advances the step (rejects replays even across workers).
            cur.execute(
                "UPDATE users SET mfa_last_step = %s WHERE user_id = %s AND (mfa_last_step IS NULL OR mfa_last_step < %s) RETURNING 1",
                (step, user["user_id"], step),
            )
            if not cur.fetchone():
                _mfa_failed(user, key)
        return "totp"
    digest = hash_recovery_code(code)
    remaining = [h for h in (user["mfa_recovery"] or []) if h != digest]
    if len(remaining) != len(user["mfa_recovery"] or []):
        with get_cursor(commit=True) as cur:
            cur.execute("UPDATE users SET mfa_recovery = %s::jsonb WHERE user_id = %s", (json.dumps(remaining), user["user_id"]))
        return "recovery"
    _mfa_failed(user, key)
    raise AssertionError("unreachable")  # _mfa_failed always raises


def _clear_failures(user: dict) -> None:
    try:
        _login_redis.delete(_lockout_key(user["employee_id"]))
    except Exception:
        pass


def _begin_enrollment(user: dict) -> dict:
    secret = new_totp_secret()
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE users SET mfa_secret = %s, mfa_enabled = false, mfa_last_step = NULL WHERE user_id = %s",
            (encrypt_secret(secret), user["user_id"]),
        )
    return {"secret": secret, "otpauth_uri": provisioning_uri(secret, user["employee_id"])}


def _complete_enrollment(user: dict, code: str) -> list[str]:
    if not user["mfa_secret"]:
        raise HTTPException(status_code=400, detail="Start enrolment first.")
    key = _mfa_guard(user)
    step = verify_totp(decrypt_secret(user["mfa_secret"]), code)
    if step is None:
        _mfa_failed(user, key)
    codes = new_recovery_codes()
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE users SET mfa_enabled = true, mfa_last_step = %s, mfa_recovery = %s::jsonb WHERE user_id = %s",
            (step, json.dumps([hash_recovery_code(c) for c in codes]), user["user_id"]),
        )
    return codes


@router.post("/auth/mfa/verify")
async def mfa_verify(payload: MfaVerifyRequest):
    user = _load_user(decode_purpose_token(payload.mfa_token, "mfa"))
    if not user["mfa_enabled"]:
        raise HTTPException(status_code=400, detail="MFA is not enrolled for this account.")
    method = _check_second_factor(user, payload.code)
    _clear_failures(user)
    return _issue_session(user, action="login_mfa_recovery_code" if method == "recovery" else "login_mfa",
                          extra={"recovery_codes_left": len(user["mfa_recovery"] or []) - (1 if method == "recovery" else 0)})


@router.post("/auth/mfa/enroll/begin")
async def mfa_enroll_begin(payload: MfaEnrollBeginRequest):
    """First-time enrolment for a role that must use MFA (called with the password-step token)."""
    user = _load_user(decode_purpose_token(payload.mfa_token, "mfa"))
    if user["mfa_enabled"]:
        raise HTTPException(status_code=409, detail="MFA is already enrolled.")
    return _begin_enrollment(user)


@router.post("/auth/mfa/enroll/complete")
async def mfa_enroll_complete(payload: MfaVerifyRequest):
    user = _load_user(decode_purpose_token(payload.mfa_token, "mfa"))
    if user["mfa_enabled"]:
        raise HTTPException(status_code=409, detail="MFA is already enrolled.")
    codes = _complete_enrollment(user, payload.code)
    _clear_failures(user)
    return _issue_session(user, action="mfa_enrolled_login", extra={"recovery_codes": codes})


@router.get("/auth/mfa/status")
async def mfa_status(current_user: dict = Depends(get_current_user)):
    user = _load_user(current_user["user_id"])
    return {
        "enabled": user["mfa_enabled"],
        "required": user["role"] in MFA_REQUIRED_ROLES,
        "recovery_codes_left": len(user["mfa_recovery"] or []),
    }


@router.post("/auth/mfa/setup")
async def mfa_setup(current_user: dict = Depends(get_current_user)):
    user = _load_user(current_user["user_id"])
    if user["mfa_enabled"]:
        raise HTTPException(status_code=409, detail="MFA is already enabled. Disable it first to re-enrol.")
    return _begin_enrollment(user)


@router.post("/auth/mfa/enable")
async def mfa_enable(payload: MfaCodeRequest, current_user: dict = Depends(get_current_user)):
    user = _load_user(current_user["user_id"])
    if user["mfa_enabled"]:
        raise HTTPException(status_code=409, detail="MFA is already enabled.")
    codes = _complete_enrollment(user, payload.code)
    log_action(current_user, action="mfa_enabled", resource="auth")
    return {"enabled": True, "recovery_codes": codes}


@router.post("/auth/mfa/disable")
async def mfa_disable(payload: MfaCodeRequest, current_user: dict = Depends(get_current_user)):
    user = _load_user(current_user["user_id"])
    if user["role"] in MFA_REQUIRED_ROLES:
        raise HTTPException(status_code=403, detail="MFA is mandatory for your role and cannot be disabled.")
    if not user["mfa_enabled"]:
        raise HTTPException(status_code=409, detail="MFA is not enabled.")
    _check_second_factor(user, payload.code)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE users SET mfa_enabled = false, mfa_secret = NULL, mfa_last_step = NULL, mfa_recovery = '[]'::jsonb WHERE user_id = %s",
            (user["user_id"],),
        )
    log_action(current_user, action="mfa_disabled", resource="auth")
    return {"enabled": False}


@router.post("/admin/users/{employee_id}/mfa-reset")
async def admin_mfa_reset(employee_id: str, current_user: dict = Depends(require_role("admin"))):
    """Recover an officer who lost their authenticator and recovery codes. Audited; they must re-enrol."""
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE users SET mfa_enabled = false, mfa_secret = NULL, mfa_last_step = NULL, mfa_recovery = '[]'::jsonb "
            "WHERE employee_id = %s RETURNING employee_id",
            (employee_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found.")
    _clear_failures({"employee_id": employee_id})
    log_action(current_user, action="mfa_reset_by_admin", resource=f"user:{employee_id}")
    return {"employee_id": employee_id, "mfa_enabled": False}


@router.get("/auth/me")
async def me(current_user: dict = Depends(get_current_user)):
    if oidc_enabled():
        return {k: current_user[k] for k in ("user_id", "employee_id", "full_name", "role", "jurisdiction")}
    with get_cursor() as cur:
        cur.execute("SELECT * FROM users WHERE user_id = %s", (current_user["user_id"],))
        user = cur.fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="Session no longer valid.")
    return {
        "user_id": str(user["user_id"]),
        "employee_id": user["employee_id"],
        "full_name": user["full_name"],
        "role": user["role"],
        "jurisdiction": user["jurisdiction"],
    }


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------

class CaseCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    fir_number: str = Field(min_length=1, max_length=64)
    jurisdiction: str = Field(min_length=1, max_length=100)
    is_sensitive: bool = False
    sensitivity_reason: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = Field(default=None, max_length=60)


class CaseEntityRequest(BaseModel):
    entity_type: str = Field(min_length=1, max_length=40)
    entity_value: str = Field(min_length=1, max_length=200)


MAX_NOTE_CHARS = 5000


class CaseNoteRequest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_NOTE_CHARS)


def _case_summary_row(row: dict) -> dict:
    return {
        "case_id": str(row["case_id"]),
        "title": row["title"],
        "fir_number": row["fir_number"],
        "jurisdiction": row["jurisdiction"],
        "status": row["status"],
        "is_sensitive": row["is_sensitive"],
        "sensitivity_reason": row["sensitivity_reason"],
        "category": row["category"],
        "opened_at": row["opened_at"].isoformat(),
        "priority": row.get("priority") or "normal",
        "assigned_to": row.get("assigned_to"),
        "assigned_to_id": row.get("assigned_to_id"),
        "due_date": row["due_date"].isoformat() if row.get("due_date") else None,
        "closed_at": row["closed_at"].isoformat() if row.get("closed_at") else None,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
        "overdue": bool(row.get("due_date") and row["status"] != "closed" and row["due_date"] < datetime.now(timezone.utc).date()),
    }


# Roles with cross-jurisdiction oversight; everyone else is limited to their own jurisdiction (FR-10).


def search_scope(current_user: dict) -> Optional[str]:
    """Jurisdiction that search and graph results must be limited to, or None for roles that see everything.

    Uses the same role split as case access, so an officer sees the same slice of the system everywhere.
    """
    if may_cross_jurisdiction(current_user):
        return None
    return current_user["jurisdiction"]


def _assert_case_scope(detail: dict, current_user: dict) -> None:
    if may_cross_jurisdiction(current_user) or detail["jurisdiction"] == current_user["jurisdiction"]:
        return
    log_action(current_user, action="denied_out_of_jurisdiction", resource=f"case:{detail['case_id']}")
    raise HTTPException(status_code=403, detail="This case belongs to another jurisdiction.")


@router.get("/cases")
async def list_cases(
    status: Optional[Literal["open", "under_review", "closed"]] = Query(default=None),
    assigned_to: Optional[str] = Query(default=None, description="'me', 'unassigned' or an assignee's user id"),
    priority: Optional[Literal["low", "normal", "high", "urgent"]] = Query(default=None),
    overdue: bool = Query(default=False),
    sort: Literal["opened", "due", "priority", "updated"] = Query(default="opened"),
    current_user: dict = Depends(get_current_user),
):
    where, params = [], []
    if not may_cross_jurisdiction(current_user):
        where.append("jurisdiction = %s"); params.append(current_user["jurisdiction"])
    if status:
        where.append("status = %s"); params.append(status)
    if priority:
        where.append("priority = %s"); params.append(priority)
    if assigned_to == "me":
        where.append("assigned_to_id = %s"); params.append(str(current_user["user_id"]))
    elif assigned_to == "unassigned":
        where.append("assigned_to_id IS NULL")
    elif assigned_to:
        where.append("assigned_to_id = %s"); params.append(assigned_to)
    if overdue:
        where.append("due_date < CURRENT_DATE AND status <> 'closed'")
    order = {"opened": "opened_at DESC", "due": "due_date ASC NULLS LAST, opened_at DESC", "updated": "updated_at DESC",
             "priority": "CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, opened_at DESC"}[sort]
    with get_cursor() as cur:
        cur.execute(f"SELECT * FROM cases{' WHERE ' + ' AND '.join(where) if where else ''} ORDER BY {order}", params)
        rows = cur.fetchall()
    log_action(current_user, action="list_cases", resource="cases")
    return [_case_summary_row(r) for r in rows]


@router.post("/cases")
async def create_case(payload: CaseCreateRequest, current_user: dict = Depends(get_current_user)):
    if not may_cross_jurisdiction(current_user) and payload.jurisdiction != current_user["jurisdiction"]:
        raise HTTPException(status_code=403, detail="You can only open cases in your own jurisdiction.")
    # An investigator who opens a case owns it from the start (it shows under "Assigned to me" and in their day view, and its deadlines remind them).
    # A supervisor opening a case for the team leaves it unassigned, to be given to someone.
    owner = current_user if current_user["role"] == "investigator" else None
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO cases (title, fir_number, jurisdiction, is_sensitive, sensitivity_reason, category, assigned_to_id, assigned_to)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (payload.title, payload.fir_number, payload.jurisdiction, payload.is_sensitive, payload.sensitivity_reason, payload.category,
             str(owner["user_id"]) if owner else None, owner["full_name"] if owner else None),
        )
        row = cur.fetchone()
    log_action(current_user, action="create_case", resource=f"case:{row['case_id']}")
    case_events.record(row["case_id"], "created", current_user, {"fir_number": payload.fir_number, "sensitive": payload.is_sensitive, "assigned_to": owner["full_name"] if owner else None})
    return _case_summary_row(row)


def _fetch_case_detail(case_id: str) -> dict:
    with get_cursor() as cur:
        cur.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,))
        case_row = cur.fetchone()
        if not case_row:
            raise HTTPException(status_code=404, detail="Case not found.")
        cur.execute("SELECT * FROM case_entity_links WHERE case_id = %s ORDER BY linked_at", (case_id,))
        entity_rows = cur.fetchall()
        cur.execute("SELECT * FROM case_notes WHERE case_id = %s ORDER BY created_at", (case_id,))
        note_rows = cur.fetchall()
    detail = _case_summary_row(case_row)
    detail["entities"] = [
        {
            "entity_type": r["entity_type"],
            "entity_value": r["entity_value"],
            "linked_by": r["linked_by"],
            "linked_at": r["linked_at"].isoformat(),
        }
        for r in entity_rows
    ]
    detail["notes"] = [
        {
            "note_id": str(r["note_id"]),
            "author": r["author"],
            "content": r["content"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in note_rows
    ]
    return detail


def enforce_case_access(case_id: Optional[str], justification: Optional[str], current_user: dict) -> None:
    if not case_id:
        return
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, current_user)
    if detail["is_sensitive"] and not justification:
        log_action(
            current_user,
            action="denied_sensitive_case_access",
            resource=f"case:{case_id}:graph",
        )
        raise HTTPException(
            status_code=428,
            detail="This case is marked sensitive. Provide ?justification= to access its graph.",
        )
    log_action(
        current_user,
        action="SENSITIVE_GRAPH_VIEW" if detail["is_sensitive"] else "view_case_graph",
        resource=f"case:{case_id}:graph",
        justification=justification,
    )


@router.get("/cases/{case_id}")
async def get_case(case_id: str, justification: Optional[str] = Query(default=None), current_user: dict = Depends(get_current_user)):
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, current_user)
    if detail["is_sensitive"] and not justification:
        log_action(current_user, action="denied_sensitive_case_access", resource=f"case:{case_id}")
        raise HTTPException(
            status_code=428,
            detail="This case is marked sensitive. Provide ?justification= to access it; the access will be audited.",
        )
    log_action(
        current_user,
        action="SENSITIVE_VIEW" if detail["is_sensitive"] else "view_case",
        resource=f"case:{case_id}",
        justification=justification,
    )
    return detail


class CaseShareRequest(BaseModel):
    justification: Optional[str] = Field(default=None, max_length=500)


@router.post("/cases/{case_id}/qr")
async def create_case_share(case_id: str, payload: CaseShareRequest = CaseShareRequest(), current_user: dict = Depends(get_current_user)):
    """A link (for a QR code) that opens this case, valid for SHARE_TOKEN_MINUTES. It carries no case data and grants no access:
    whoever opens it must still sign in and pass the usual jurisdiction and sensitive-case checks."""
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, current_user)
    if detail["is_sensitive"] and not (payload.justification or "").strip():
        log_action(current_user, action="denied_sensitive_case_share", resource=f"case:{case_id}")
        raise HTTPException(status_code=428, detail="This case is marked sensitive. Provide a justification to share it; the share will be audited.")
    token, expires = create_case_share_token(current_user, case_id, SHARE_TOKEN_MINUTES)
    base = os.getenv("PUBLIC_API_BASE_URL", "https://localhost").rstrip("/")
    case_events.record(case_id, "share_created", current_user, {"expires_at": expires.isoformat()})
    log_action(current_user, action="create_case_share", resource=f"case:{case_id}", justification=payload.justification,
               extra={"expires_at": expires.isoformat(), "sensitive": detail["is_sensitive"]})
    return {"share_url": f"{base}/cases/{case_id}?share={token}", "token_expires_at": expires.isoformat(), "scope": "read"}


@router.get("/cases/{case_id}/share/check")
async def check_case_share(case_id: str, token: str = Query(min_length=1, max_length=2000), current_user: dict = Depends(get_current_user)):
    """Validate a share ticket for the signed-in officer opening the link. Returns provenance only; the case itself is still
    fetched through GET /cases/{id}, which applies every normal check."""
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    try:
        claims = decode_case_share_token(token, case_id)
    except HTTPException:
        log_action(current_user, action="case_share_rejected", resource=f"case:{case_id}")
        raise
    log_action(current_user, action="open_case_share", resource=f"case:{case_id}", extra={"shared_by": claims["shared_by"]})
    return {"valid": True, "shared_by": claims["shared_by"], "expires_at": datetime.fromtimestamp(claims["exp"], timezone.utc).isoformat(), "scope": "read"}


@router.post("/cases/{case_id}/entities")
async def add_case_entity(case_id: str, payload: CaseEntityRequest, current_user: dict = Depends(get_current_user)):
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO case_entity_links (case_id, entity_type, entity_value, linked_by)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (case_id, entity_type, entity_value) DO NOTHING
            """,
            (case_id, payload.entity_type, payload.entity_value, current_user["full_name"]),
        )
    log_action(current_user, action="pin_entity", resource=f"case:{case_id}")
    case_events.record(case_id, "entity_pinned", current_user, {"entity_type": payload.entity_type, "entity_value": payload.entity_value})
    return _fetch_case_detail(case_id)


@router.post("/cases/{case_id}/notes")
async def add_case_note(case_id: str, payload: CaseNoteRequest, current_user: dict = Depends(get_current_user)):
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO case_notes (case_id, author, content) VALUES (%s, %s, %s)",
            (case_id, current_user["full_name"], payload.content),
        )
    log_action(current_user, action="add_note", resource=f"case:{case_id}")
    case_events.record(case_id, "note_added", current_user)
    return _fetch_case_detail(case_id)


# ---------------------------------------------------------------------------
# Entity resolution
# ---------------------------------------------------------------------------

@router.get("/resolve/check")
async def resolve_check(name: str, current_user: dict = Depends(get_current_user)):
    # Candidates are limited to people (and phones) tied to a FIR in the caller's jurisdiction: fuzzy-matching against the whole
    # graph would let a scoped officer enumerate other jurisdictions' suspects by typing near-misses of their names.
    scope = search_scope(current_user)
    normalized = normalise_phone_identifier(name)
    if is_phone_identifier(name):
        with _neo4j.session() as session:
            exact_phone = session.run(
                "MATCH (p:Phone {id: $phone}) RETURN p.id AS value LIMIT 1",
                phone=normalized,
            ).single()
            if exact_phone and not node_in_scope(session, normalized, scope):
                exact_phone = None
        if exact_phone:
            return [{
                "candidate": exact_phone["value"],
                "similarity": 1.0,
                "match_type": "exact_phone",
                "resolution": "review",
                "suggested": "merge",
            }]

    with _neo4j.session() as session:
        result = session.run(f"MATCH (s:Suspect) WHERE $scope IS NULL OR {SUSPECT_IN_SCOPE} RETURN DISTINCT s.id AS name", scope=scope)
        candidates = [row["name"] for row in result if row["name"]]
    scored = []
    # Names are compared on their script-independent canonical form first ("रमेश" == "Ramesh" == "RAMESH"), and on the
    # raw lowercase spelling as well so plain Latin behaviour is never worse than before.
    for candidate in candidates:
        suggestion = score_name_candidate(name, candidate)
        if suggestion is not None:
            scored.append(suggestion)
    scored.sort(key=lambda x: x["similarity"], reverse=True)
    log_action(current_user, action="resolve_check", resource=f"name:{name}")
    return scored[:10]


class ResolutionDecisionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    candidate: str = Field(min_length=1, max_length=200)
    decision: str = Field(pattern="^(confirm_merge|reject)$")
    similarity: Optional[float] = None
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/resolve/decision")
async def resolve_decision(payload: ResolutionDecisionRequest, current_user: dict = Depends(require_role("investigator", "analyst", "supervisor", "admin"))):
    """Human-in-the-loop confirmation (FR-03). Confirming links the two identities
    with a reversible ALIAS_OF edge; nothing is ever destructively merged."""
    linked = False
    scope = search_scope(current_user)
    if scope is not None:
        # A scoped officer can only decide on names they can see; anything else answers like an unknown name.
        with _neo4j.session() as session:
            visible = node_in_scope(session, payload.name, scope) and node_in_scope(session, payload.candidate, scope)
        if not visible:
            raise HTTPException(status_code=404, detail="Unknown name.")
    if payload.decision == "confirm_merge":
        with _neo4j.session() as session:
            record = session.run(
                """
                MATCH (a:Suspect {id: $name}), (b:Suspect {id: $candidate})
                MERGE (a)-[r:ALIAS_OF]->(b)
                SET r.confirmed_by = $by, r.confirmed_at = datetime(), r.similarity = $sim
                RETURN count(r) AS n
                """,
                name=payload.name, candidate=payload.candidate, by=current_user["full_name"], sim=payload.similarity,
            ).single()
            linked = bool(record and record["n"])
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO resolution_decisions (name, candidate, similarity, decision, decided_by, note)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING decision_id, decided_at
            """,
            (payload.name, payload.candidate, payload.similarity, payload.decision, current_user["full_name"], payload.note),
        )
        row = cur.fetchone()
    log_action(current_user, action=f"resolve_{payload.decision}", resource=f"name:{payload.name}->{payload.candidate}")
    return {
        "decision_id": str(row["decision_id"]),
        "decision": payload.decision,
        "graph_linked": linked,
        "decided_at": row["decided_at"].isoformat(),
    }


@router.get("/resolve/decisions")
async def list_resolution_decisions(limit: int = Query(default=50, ge=1, le=100), current_user: dict = Depends(get_current_user)):
    """Recent resolution decisions. Jurisdiction-scoped officers see only their own (the table records no jurisdiction)."""
    own_only = search_scope(current_user) is not None
    with get_cursor() as cur:
        if own_only:
            cur.execute("SELECT * FROM resolution_decisions WHERE decided_by = %s ORDER BY decided_at DESC LIMIT %s", (current_user["full_name"], limit))
        else:
            cur.execute("SELECT * FROM resolution_decisions ORDER BY decided_at DESC LIMIT %s", (limit,))
        rows = cur.fetchall()
    return [
        {
            "decision_id": str(r["decision_id"]), "name": r["name"], "candidate": r["candidate"],
            "similarity": r["similarity"], "decision": r["decision"], "decided_by": r["decided_by"],
            "note": r["note"], "decided_at": r["decided_at"].isoformat(),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Suspect merge proposals (a case-level request; approval is a separate, later step)
# ---------------------------------------------------------------------------

class MergeRequest(BaseModel):
    primary_suspect_id: str = Field(min_length=1, max_length=200)
    duplicate_suspect_id: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("primary_suspect_id", "duplicate_suspect_id", "reason")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class MergeResponse(BaseModel):
    merge_id: str
    status: str
    merged_at: Optional[str] = None
    created_by: str


@router.post("/cases/{case_id}/merge", response_model=MergeResponse)
async def propose_merge(case_id: str, payload: MergeRequest, current_user: dict = Depends(require_role("investigator", "analyst", "supervisor"))):
    """Propose that two suspect records are the same person. Only records the proposal (pending approval): no graph change."""
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    if payload.primary_suspect_id == payload.duplicate_suspect_id:
        raise HTTPException(status_code=422, detail="A suspect cannot be merged with itself.")
    scope = search_scope(current_user)
    with _neo4j.session() as session:
        ids = [payload.primary_suspect_id, payload.duplicate_suspect_id]
        found = session.run("MATCH (s:Suspect) WHERE s.id IN $ids RETURN count(s) AS n", ids=ids).single()
        # Unknown and out-of-jurisdiction answer identically, so the endpoint cannot be used to probe other jurisdictions.
        visible = bool(found) and found["n"] == 2 and all(node_in_scope(session, i, scope) for i in ids)
    if not visible:
        raise HTTPException(status_code=404, detail="Unknown suspect.")
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT 1 FROM merge_requests WHERE case_id = %s AND status = 'pending_approval'
              AND ((primary_suspect_id = %s AND duplicate_suspect_id = %s) OR (primary_suspect_id = %s AND duplicate_suspect_id = %s))
            """,
            (case_id, payload.primary_suspect_id, payload.duplicate_suspect_id, payload.duplicate_suspect_id, payload.primary_suspect_id),
        )
        if cur.fetchone():
            raise HTTPException(status_code=409, detail="A merge proposal for these suspects is already pending.")
        cur.execute(
            """
            INSERT INTO merge_requests (case_id, primary_suspect_id, duplicate_suspect_id, reason, created_by, created_by_id)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING merge_id, status, approved_at, created_by
            """,
            (case_id, payload.primary_suspect_id, payload.duplicate_suspect_id, payload.reason, current_user["full_name"], str(current_user["user_id"])),
        )
        row = cur.fetchone()
    case_events.record(case_id, "merge_proposed", current_user, {"primary": payload.primary_suspect_id, "duplicate": payload.duplicate_suspect_id})
    log_action(current_user, action="propose_merge", resource=f"case:{case_id}",
               extra={"primary": payload.primary_suspect_id, "duplicate": payload.duplicate_suspect_id, "merge_id": str(row["merge_id"])})
    return MergeResponse(merge_id=str(row["merge_id"]), status=row["status"], merged_at=None, created_by=row["created_by"])


@router.get("/cases/{case_id}/merge")
async def list_merge_proposals(case_id: str, current_user: dict = Depends(require_role("investigator", "analyst", "supervisor"))):
    """Proposals on a case. Reasons are private: officers see only their own proposals, supervisors see all."""
    _assert_case_scope(_fetch_case_detail(case_id), current_user)
    with get_cursor() as cur:
        if current_user["role"] == "supervisor":
            cur.execute("SELECT * FROM merge_requests WHERE case_id = %s ORDER BY created_at DESC", (case_id,))
        else:
            cur.execute(
                "SELECT * FROM merge_requests WHERE case_id = %s AND (created_by_id = %s OR (created_by_id IS NULL AND created_by = %s)) ORDER BY created_at DESC",
                (case_id, str(current_user["user_id"]), current_user["full_name"]),
            )
        rows = cur.fetchall()
    return [
        {
            "merge_id": str(r["merge_id"]), "primary_suspect_id": r["primary_suspect_id"], "duplicate_suspect_id": r["duplicate_suspect_id"],
            "reason": r["reason"], "status": r["status"], "created_by": r["created_by"], "created_at": r["created_at"].isoformat(),
            "approved_by": r["approved_by"], "merged_at": r["approved_at"].isoformat() if r["approved_at"] else None,
            "decided_by": r.get("decided_by"), "decided_at": r["decided_at"].isoformat() if r.get("decided_at") else None,
            "decision_note": r.get("decision_note"), "reverted_at": r["reverted_at"].isoformat() if r.get("reverted_at") else None,
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Centrality
# ---------------------------------------------------------------------------

def _pagerank(graph: "nx.Graph") -> dict:
    """networkx's default PageRank requires scipy. Fall back to its pure-Python
    solver so the analytics endpoints stay available on installs where the
    scipy wheel is unavailable."""
    try:
        return nx.pagerank(graph)
    except ModuleNotFoundError:
        from networkx.algorithms.link_analysis.pagerank_alg import _pagerank_python

        return _pagerank_python(graph)


_CENTRALITY_TTL = float(os.getenv("CENTRALITY_CACHE_SECONDS", "300"))
_BETWEENNESS_SAMPLE = int(os.getenv("BETWEENNESS_SAMPLE", "150"))
_centrality_cache: dict = {"at": 0.0, "rows": []}
_centrality_lock = threading.Lock()


def _compute_centrality() -> list[dict]:
    """Cached wrapper: the graph scan + centrality is expensive, so reuse it for a few minutes."""
    with _centrality_lock:
        if time.monotonic() - _centrality_cache["at"] < _CENTRALITY_TTL and _centrality_cache["rows"]:
            return _centrality_cache["rows"]
        rows = _compute_centrality_uncached()
        _centrality_cache.update(at=time.monotonic(), rows=rows)
        return rows


def _compute_centrality_uncached() -> list[dict]:
    graph = nx.Graph()
    with _neo4j.session() as session:
        for row in session.run("MATCH (s:Suspect)-[:LINKED_TO_FIR]->(f:FIR) RETURN s.id AS suspect, f.id AS fir"):
            if row["suspect"] and row["fir"]:
                graph.add_node(row["suspect"], entity_type="person")
                graph.add_node(f"FIR:{row['fir']}", entity_type="fir")
                graph.add_edge(row["suspect"], f"FIR:{row['fir']}")
        for row in session.run("MATCH (p1:Phone)-[:CALLED]->(p2:Phone) RETURN p1.id AS a, p2.id AS b"):
            if row["a"] and row["b"]:
                graph.add_node(row["a"], entity_type="phone")
                graph.add_node(row["b"], entity_type="phone")
                graph.add_edge(row["a"], row["b"])
        # Joins the two halves: without this the person/FIR records and the call
        # graph are separate components, and PageRank over people degenerates
        # into "who appears in the most FIRs".
        for row in session.run("MATCH (s:Suspect)-[:USES_PHONE]->(p:Phone) RETURN s.id AS suspect, p.id AS phone"):
            if row["suspect"] and row["phone"]:
                graph.add_node(row["suspect"], entity_type="person")
                graph.add_node(row["phone"], entity_type="phone")
                graph.add_edge(row["suspect"], row["phone"])

    if graph.number_of_nodes() == 0:
        return []

    pagerank = _pagerank(graph)
    # Exact betweenness is O(V*E); sample source nodes on large graphs (fixed seed = stable ranks).
    sample = _BETWEENNESS_SAMPLE if graph.number_of_nodes() > _BETWEENNESS_SAMPLE else None
    betweenness = nx.betweenness_centrality(graph, k=sample, seed=42)

    rows = []
    for node, attrs in graph.nodes(data=True):
        entity_type = attrs.get("entity_type")
        if entity_type not in ("person", "phone"):
            continue
        rows.append(
            {
                "entity_value": node,
                "entity_type": entity_type,
                "pagerank": round(pagerank.get(node, 0.0), 4),
                "betweenness": round(betweenness.get(node, 0.0), 4),
            }
        )
    rows.sort(key=lambda r: r["pagerank"], reverse=True)
    return rows


@router.get("/analytics/centrality")
async def analytics_centrality(current_user: dict = Depends(get_current_user)):
    if search_scope(current_user) is not None:
        raise HTTPException(status_code=403, detail="State-level scope is required for graph-wide analytics.")
    rows = await run_in_threadpool(_compute_centrality)
    log_action(current_user, action="view_centrality", resource="analytics")
    return rows[:25]


# ---------------------------------------------------------------------------
# Communities (Louvain) and surveillance correlation
# ---------------------------------------------------------------------------

PHONE_PREFIXES = ("phone:", "phone/", "tel:", "msisdn:")


def normalise_phone_identifier(identifier: str) -> str:
    """Strips any source-system prefix and separators from a phone identifier.

    Ingested graph nodes carry bare numbers, but identifiers arriving from
    other systems may be namespaced ("phone:9999988888"). Comparing those two
    forms as raw strings silently fails to match, so normalise before use.
    """
    value = (identifier or "").strip()
    lowered = value.lower()
    for prefix in PHONE_PREFIXES:
        if lowered.startswith(prefix):
            value = value[len(prefix):]
            break
    return "".join(ch for ch in value if ch.isdigit())


def is_phone_identifier(identifier: str) -> bool:
    """True when the identifier denotes a phone rather than a person. Detection
    is by prefix or by the value being all digits — never by substring search,
    which both misses bare numbers and misclassifies names containing 'phone'."""
    value = (identifier or "").strip()
    if value.lower().startswith(PHONE_PREFIXES):
        return True
    digits = normalise_phone_identifier(value)
    return bool(digits) and digits == "".join(value.split())


def _compute_communities() -> list[dict]:
    """Louvain modularity over the phone-call graph, to surface cells that talk
    to each other far more than they talk to the rest of the network."""
    graph = nx.Graph()
    with _neo4j.session() as session:
        for row in session.run("MATCH (p1:Phone)-[:CALLED]->(p2:Phone) RETURN p1.id AS a, p2.id AS b"):
            if row["a"] and row["b"]:
                graph.add_edge(row["a"], row["b"])

    if graph.number_of_nodes() == 0:
        return []

    communities = nx.community.louvain_communities(graph, seed=42)
    ranked = sorted(communities, key=len, reverse=True)
    return [
        {
            "cluster_id": index,
            "size": len(members),
            "members": sorted(members),
            "explanation": (
                f"Cluster {index} groups {len(members)} numbers that call each other far more "
                "than they call the rest of the network, consistent with a single operating cell."
            ),
        }
        for index, members in enumerate(ranked)
    ]


@router.get("/analytics/communities")
async def analytics_communities(current_user: dict = Depends(get_current_user)):
    if search_scope(current_user) is not None:
        raise HTTPException(status_code=403, detail="State-level scope is required for graph-wide analytics.")
    clusters = await run_in_threadpool(_compute_communities)
    log_action(current_user, action="view_communities", resource="analytics")
    return clusters


class SurveillanceEvent(BaseModel):
    suspect_name: str = Field(min_length=1, max_length=200)
    camera_id: str = Field(min_length=1, max_length=100)
    zone: str = Field(min_length=1, max_length=200)
    timestamp: str = Field(min_length=1, max_length=64)
    match_confidence: float = Field(default=0.0, ge=0, le=1)

    @field_validator("timestamp")
    @classmethod
    def _timestamp_is_utc_iso(cls, value: str) -> str:
        """Cross-zone movement compares timestamps as strings, so they must all share one sortable format.
        Accepts ISO-8601 with an explicit offset (or Z) and stores UTC; a bare local time is ambiguous and refused."""
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be ISO-8601, e.g. 2026-10-01T14:30:00+05:30") from exc
        if parsed.tzinfo is None:
            raise ValueError("timestamp must include a timezone offset (e.g. +05:30) or Z")
        utc = parsed.astimezone(timezone.utc)
        if utc > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("timestamp is in the future")
        return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _record_surveillance_event(event: SurveillanceEvent, current_user: dict) -> list[dict]:
    """Records a camera sighting and evaluates two alerts: the suspect being on
    an FIR watchlist, and the suspect appearing in a different zone earlier."""
    query = """
    MATCH (s:Suspect {id: $suspect_id})
    WHERE $scope IS NULL OR %s
    MERGE (c:Camera {id: $camera_id})
      ON CREATE SET c.zone = $zone
      ON MATCH SET c.zone = $zone
    CREATE (s)-[obs:SEEN_AT {
        timestamp: $timestamp,
        source_id: 'SURV-' + $camera_id,
        confidence: $confidence,
        evidence: 'Sighting logged by ' + $entered_by + ' at ' + $zone,
        entered_by: $entered_by
    }]->(c)
    WITH s, c, obs
    OPTIONAL MATCH (s)-[:LINKED_TO_FIR]->(f:FIR)
      WHERE $scope IS NULL OR f.jurisdiction = $scope
    OPTIONAL MATCH (s)-[prev:SEEN_AT]->(prev_c:Camera)
      WHERE prev_c.id <> c.id AND prev_c.zone <> c.zone AND prev.timestamp < obs.timestamp
    RETURN s.id AS suspect, c.zone AS current_zone, obs.timestamp AS current_time,
           collect(DISTINCT f.id) AS firs,
           collect(DISTINCT {zone: prev_c.zone, at: prev.timestamp}) AS previous
    """
    query = query % SUSPECT_IN_SCOPE
    with _neo4j.session() as session:
        record = session.run(
            query,
            scope=search_scope(current_user),
            entered_by=current_user["full_name"],
            camera_id=event.camera_id,
            zone=event.zone,
            suspect_id=event.suspect_name,
            timestamp=event.timestamp,
            confidence=event.match_confidence,
        ).single()

    if record is None:
        # Same answer for "no such suspect" and "suspect outside your jurisdiction": a scoped officer must not be able to
        # probe which names exist elsewhere, and a typo must not silently create a new person in the graph.
        raise HTTPException(status_code=404, detail="Unknown suspect.")

    alerts: list[dict] = []
    firs = [f for f in record["firs"] if f]
    if firs:
        alerts.append(
            {
                "type": "WATCHLIST_MATCH",
                "suspect": record["suspect"],
                "explanation": (
                    f"{record['suspect']} was seen in {record['current_zone']} and is named in "
                    f"{len(firs)} active FIR(s)."
                ),
                "sources": [*firs[:3], f"SURV-{event.camera_id}"],
            }
        )

    prior = [p for p in record["previous"] if p and p.get("zone")]
    if prior:
        latest = max(prior, key=lambda p: p["at"] or "")
        alerts.append(
            {
                "type": "CROSS_ZONE_MOVEMENT",
                "suspect": record["suspect"],
                "explanation": (
                    f"{record['suspect']} moved from {latest['zone']} ({latest['at']}) to "
                    f"{record['current_zone']} ({record['current_time']})."
                ),
                "sources": [f"SURV-{event.camera_id}"],
            }
        )
    return alerts


@router.post("/surveillance/event")
async def surveillance_event(
    event: SurveillanceEvent, current_user: dict = Depends(get_current_user)
):
    alerts = _record_surveillance_event(event, current_user)
    log_action(
        current_user,
        action="record_surveillance_event",
        resource=f"camera:{event.camera_id}",
        extra={"suspect": event.suspect_name, "zone": event.zone, "seen_at": event.timestamp},
    )
    return {"status": "recorded", "suspect": event.suspect_name, "alerts": alerts}


@router.get("/surveillance/sightings")
async def surveillance_sightings(current_user: dict = Depends(get_current_user)):
    query = """
    MATCH (s:Suspect)-[o:SEEN_AT]->(c:Camera)
    WHERE $scope IS NULL OR %s
    RETURN s.id AS suspect, c.id AS camera, c.zone AS zone,
           o.timestamp AS timestamp, o.confidence AS confidence, o.entered_by AS entered_by
    ORDER BY o.timestamp DESC
    LIMIT 200
    """ % SUSPECT_IN_SCOPE
    with _neo4j.session() as session:
        rows = [dict(r) for r in session.run(query, scope=search_scope(current_user))]
    log_action(current_user, action="view_sightings", resource="surveillance")
    return rows


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

BURNER_PERCENTILE = float(os.getenv("BURNER_PERCENTILE", "0.95"))
BURNER_MIN_CALLS = int(os.getenv("BURNER_MIN_CALLS", "5"))


def burner_cutoff(call_counts: list[int]) -> int:
    """Adaptive burner threshold: the top (1 - BURNER_PERCENTILE) of callers by outgoing volume,
    never below BURNER_MIN_CALLS. A fixed "2+ calls" rule flags every phone in a real CDR set."""
    if not call_counts:
        return BURNER_MIN_CALLS
    ordered = sorted(call_counts)
    index = min(len(ordered) - 1, int(BURNER_PERCENTILE * len(ordered)))
    return max(BURNER_MIN_CALLS, ordered[index])


_PATTERNS_TTL = float(os.getenv("PATTERNS_CACHE_SECONDS", "60"))
_patterns_cache: dict = {"at": 0.0, "rows": []}


def _pattern_feedback_map() -> dict:
    with get_cursor() as cur:
        cur.execute("SELECT pattern_id, verdict FROM pattern_feedback")
        return {r["pattern_id"]: r["verdict"] for r in cur.fetchall()}


def _pattern_review_map() -> dict:
    with get_cursor() as cur:
        cur.execute("SELECT pattern_id, review_note, reviewed_by, reviewed_at FROM pattern_feedback")
        return {
            r["pattern_id"]: {
                "review_note": r["review_note"],
                "reviewed_by": r["reviewed_by"],
                "reviewed_at": r["reviewed_at"].isoformat() if r["reviewed_at"] else None,
            }
            for r in cur.fetchall()
        }


def _verdict_to_status(verdict: Optional[str]) -> str:
    return {"useful": "confirmed", "false_positive": "dismissed", "escalated": "escalated"}.get(verdict, "new")


async def _base_patterns(feedback: dict) -> list[dict]:
    if time.monotonic() - _patterns_cache["at"] < _PATTERNS_TTL and _patterns_cache["rows"]:
        # Graph scan is cached briefly; analyst verdicts are always applied fresh.
        return [{**p, "status": _verdict_to_status(feedback.get(p["pattern_id"]))} for p in _patterns_cache["rows"]]
    now = datetime.now(timezone.utc).isoformat()
    patterns: list[dict] = []

    with _neo4j.session() as session:
        call_rows = [
            (row["phone"], row["call_count"])
            for row in session.run(
                """
                MATCH (p:Phone)-[c:CALLED]->(:Phone)
                WITH p, count(c) AS call_count
                RETURN p.id AS phone, call_count
                ORDER BY call_count DESC
                """
            )
        ]
        cutoff = burner_cutoff([n for _, n in call_rows])
        top_calls = call_rows[0][1] if call_rows else 1
        hubs = [(phone, n) for phone, n in call_rows if n >= cutoff]
        # FIRs of the people who use each hub phone, to see whether the phone sits inside trafficking-type cases.
        hub_firs = {
            row["phone"]: row["firs"]
            for row in session.run(
                "MATCH (p:Phone)<-[:USES_PHONE]-(:Suspect)-[:LINKED_TO_FIR]->(f:FIR) WHERE p.id IN $ids "
                "RETURN p.id AS phone, collect(DISTINCT f.id) AS firs",
                ids=[phone for phone, _ in hubs],
            )
        }
        relevant_firs = await run_in_threadpool(_women_safety_fir_ids)
        for phone, call_count in hubs:
            pattern_id = f"burner-{phone}"  # id prefix kept so existing analyst feedback and links stay valid
            confidence = round(min(0.6 + 0.37 * call_count / top_calls, 0.97), 2)
            flag, ws_count, ws_share = _women_safety_assessment(hub_firs.get(phone, []), relevant_firs)
            patterns.append(
                {
                    "pattern_id": pattern_id,
                    "pattern_type": "phone_cluster_hub",
                    "confidence": confidence,
                    "description": (
                        f"Phone {phone} made {call_count} outgoing calls — hub in a potential recruitment/coordination network. "
                        + (
                            "High call volume may indicate trafficker coordination or harassment campaign management."
                            if flag  # only suggest this when the people behind the phone are tied to trafficking-type FIRs
                            else "High call volume may indicate coordination activity."
                        )
                    ),
                    "explanation": (
                        f"{call_count} outgoing calls from {phone} put it in the top {round((1 - BURNER_PERCENTILE) * 100)}% of callers "
                        f"(threshold: {cutoff}+ calls out of {len(call_rows)} phones). "
                        + _women_safety_sentence(flag, ws_count, ws_share, "the people who use this phone")
                    ),
                    "entities": [phone],
                    "entity_ids": [phone],
                    "detected_at": now,
                    "status": _verdict_to_status(feedback.get(pattern_id)),
                    "source": "burner_heuristic",
                    "women_safety_flag": flag,
                    "women_safety_fir_count": ws_count,
                }
            )
        financial_result = session.run(
            """
            MATCH (source:FinancialAccount)-[t:TRANSACTED_WITH]->(target:FinancialAccount)
            WHERE t.amount >= 9000 AND t.amount < 10000
            WITH target, count(t) AS transfer_count, sum(t.amount) AS total_amount,
                 collect(source.id)[..10] AS sources
            WHERE transfer_count >= 3
            RETURN target.id AS account, transfer_count, total_amount, sources
            ORDER BY transfer_count DESC
            """
        )
        for row in financial_result:
            pattern_id = f"financial-structuring-{row['account']}"
            patterns.append(
                {
                    "pattern_id": pattern_id,
                    "pattern_type": "financial_structuring",
                    "confidence": round(min(0.95, 0.55 + row["transfer_count"] * 0.05), 2),
                    "description": f"Account {row['account']} received {row['transfer_count']} transfers just below the reporting threshold.",
                    "explanation": f"{row['transfer_count']} transfers totaling {row['total_amount']} were received from separate accounts in the 9,000–10,000 range.",
                    "entities": [row["account"], *row["sources"]],
                    "detected_at": now,
                    "status": _verdict_to_status(feedback.get(pattern_id)),
                    "source": "financial_cluster",
                }
            )

    centrality_rows = await run_in_threadpool(_compute_centrality)
    scores = sorted(r["pagerank"] for r in centrality_rows)
    median_pr = scores[len(scores) // 2] if scores else 0.0
    max_pr = scores[-1] if scores else 0.0
    # A hub is a node several times more central than the typical node; confidence is relative to the top hub.
    hubs = [r for r in centrality_rows if r["pagerank"] >= max(3 * median_pr, 1e-9)][:5]
    for row in hubs:
        pattern_id = f"centrality-{row['entity_value']}"
        confidence = round(min(0.95, 0.55 + 0.4 * (row["pagerank"] / max_pr if max_pr else 0)), 2)
        patterns.append(
            {
                "pattern_id": pattern_id,
                "pattern_type": "central_network_hub",
                "confidence": confidence,
                "description": f"{row['entity_value']} is a high-centrality hub in the network graph (PageRank {row['pagerank']}).",
                "explanation": f"PageRank {row['pagerank']} (typical node: {round(median_pr, 4)}) and betweenness {row['betweenness']} place {row['entity_value']} among the most structurally important nodes, suggesting a coordination or hub role.",
                "entities": [row["entity_value"]],
                "detected_at": now,
                "status": _verdict_to_status(feedback.get(pattern_id)),
                "source": "centrality",
            }
        )

    _patterns_cache.update(at=time.monotonic(), rows=patterns)
    return patterns


# ---------------------------------------------------------------------------
# Women-safety intelligence
# ---------------------------------------------------------------------------
#
# A pattern is flagged only when the FIRs behind it are actually trafficking / exploitation-of-persons cases,
# so the badge means something. Blanket-flagging every repeat offender would label people with no basis.

_WS_NETWORKS = WS_NETWORKS
_WS_TERMS = WS_TERMS
WS_MIN_SHARE = float(os.getenv("WOMEN_SAFETY_MIN_SHARE", "0.30"))
WS_MIN_FIRS_REPEAT = int(os.getenv("WOMEN_SAFETY_MIN_FIRS", "3"))
WS_MIN_FIRS_CLUSTER = 2
_es = Elasticsearch(ELASTICSEARCH_URL, headers={"Accept": "application/vnd.elasticsearch+json; compatible-with=8"}, **ES_AUTH_KWARGS)
_ws_cache: dict = {"at": 0.0, "ids": set()}
_ws_extra_cache: dict = {}


def _women_safety_fir_ids() -> set:
    """IDs of FIRs that concern trafficking or exploitation of persons (from the FIR's network label and text)."""
    if time.monotonic() - _ws_cache["at"] < _PATTERNS_TTL * 5 and _ws_cache["ids"]:
        return _ws_cache["ids"]
    ids = set()
    for hit in es_helpers.scan(_es, index="argus-firs", query={"query": {"match_all": {}}}, _source=["fir_id", "network", "description"]):
        src = hit["_source"]
        if (src.get("network") in _WS_NETWORKS) or _WS_TERMS.search(str(src.get("description") or "")):
            ids.add(src.get("fir_id") or hit["_id"])
    _ws_cache.update(at=time.monotonic(), ids=ids)
    return ids


def _women_safety_assessment(fir_ids, relevant: set, min_firs: int = WS_MIN_FIRS_REPEAT) -> tuple[bool, int, float]:
    unique = set(fir_ids)
    hits = len(unique & relevant)
    share = hits / len(unique) if unique else 0.0
    return (hits >= min_firs and share >= WS_MIN_SHARE), hits, share


def _women_safety_sentence(flag: bool, hits: int, share: float, subject: str) -> str:
    if flag:
        return f"Women-safety relevance: {hits} of the linked FIRs ({round(share * 100)}%) for {subject} are trafficking / exploitation-of-persons cases."
    if hits == 0:
        return f"No women-safety flag: none of the linked FIRs for {subject} are trafficking-type cases."
    return f"No women-safety flag: only {hits} of the linked FIRs ({round(share * 100)}%) for {subject} are trafficking-type cases."


def _women_safety_patterns(scope: Optional[str]) -> list[dict]:
    """Repeat-offender recurrence and co-accused clusters, limited to `scope` for jurisdiction-scoped callers."""
    cached = _ws_extra_cache.get(scope)
    if cached and time.monotonic() - cached[0] < _PATTERNS_TTL:
        return cached[1]
    relevant = _women_safety_fir_ids()
    now = datetime.now(timezone.utc).isoformat()
    scope_clause = "AND f.jurisdiction = $scope" if scope else ""
    out: list[dict] = []
    with _neo4j.session() as session:
        repeat = session.run(
            f"""
            MATCH (s:Suspect)-[:LINKED_TO_FIR]->(f:FIR)
            WHERE true {scope_clause}
            WITH s, collect(DISTINCT f.id) AS firs
            WHERE size(firs) >= 3
            RETURN s.id AS suspect, firs, s.wsrs_score AS wsrs_score, s.wsrs_tier AS wsrs_tier
            """,
            scope=scope,
        )
        rows = []
        for r in repeat:
            flag, hits, share = _women_safety_assessment(r["firs"], relevant)
            rows.append((flag, len(r["firs"]), r["suspect"], hits, share, r["wsrs_score"], r["wsrs_tier"]))
        # Women-safety-relevant offenders first, then by how often they recur.
        rows.sort(key=lambda x: (not x[0], -x[1], x[2]))
        for flag, fir_count, suspect, hits, share, wsrs_score, wsrs_tier in rows[:10]:
            out.append({
                "pattern_id": f"repeat-{suspect}",
                "pattern_type": "repeat_offender_recurrence",
                "confidence": round(min(0.95, 0.60 + fir_count * 0.05), 2),
                "description": f"{suspect} appears in {fir_count} FIRs — high repeat-offender risk.",
                "explanation": f"{suspect} is linked to {fir_count} separate FIRs. " + _women_safety_sentence(flag, hits, share, suspect),
                "entities": [suspect],
                "entity_ids": [suspect],
                "detected_at": now,
                "status": "new",
                "source": "graph_recurrence",
                "women_safety_flag": flag,
                "women_safety_fir_count": hits,
                # The stored WSRS (see wsrs.py) supersedes the FIR-count heuristic when the suspect has one.
                "risk_tier": wsrs_tier or ("HIGH" if fir_count >= 5 else "MEDIUM"),
                "wsrs_score": wsrs_score,
                "wsrs_tier": wsrs_tier,
            })

        pairs = session.run(
            f"""
            MATCH (a:Suspect)-[:LINKED_TO_FIR]->(f:FIR)<-[:LINKED_TO_FIR]-(b:Suspect)
            WHERE a.id < b.id {scope_clause}
            WITH a.id AS s1, b.id AS s2, collect(DISTINCT f.id) AS shared
            WHERE size(shared) >= 2
            RETURN s1, s2, shared
            ORDER BY size(shared) DESC
            LIMIT 200
            """,
            scope=scope,
        )
        crows = []
        for r in pairs:
            flag, hits, share = _women_safety_assessment(r["shared"], relevant, WS_MIN_FIRS_CLUSTER)
            crows.append((flag, len(r["shared"]), r["s1"], r["s2"], hits, share))
        crows.sort(key=lambda x: (not x[0], -x[1], x[2], x[3]))
        for flag, shared_cases, s1, s2, hits, share in crows[:10]:
            out.append({
                "pattern_id": f"cluster-{s1}-{s2}",
                "pattern_type": "co_accused_cluster",
                "confidence": round(min(0.92, 0.70 + shared_cases * 0.06), 2),
                "description": f"{s1} and {s2} appear together in {shared_cases} cases — possible organized network.",
                "explanation": f"{s1} and {s2} are both named in the same {shared_cases} FIRs. " + _women_safety_sentence(flag, hits, share, "these shared cases"),
                "entities": [s1, s2],
                "entity_ids": [s1, s2],
                "detected_at": now,
                "status": "new",
                "source": "co_accused",
                "women_safety_flag": flag,
                "women_safety_fir_count": hits,
                "risk_tier": "HIGH" if shared_cases >= 4 else "MEDIUM",
            })
    _ws_extra_cache[scope] = (time.monotonic(), out)
    return out


def _patterns_in_scope(patterns: list[dict], scope: Optional[str]) -> list[dict]:
    """Keep only patterns whose every entity lies in `scope` (fail closed: a hub phone called by an out-of-jurisdiction
    suspect, or a structuring cluster with a source account elsewhere, is hidden rather than partly shown)."""
    if scope is None:
        return patterns
    seen: dict[str, bool] = {}
    with _neo4j.session() as session:
        def visible(entity: str) -> bool:
            if entity not in seen:
                seen[entity] = node_in_scope(session, entity, scope)
            return seen[entity]
        return [p for p in patterns if p.get("entities") and all(visible(e) for e in p["entities"])]


@router.get("/patterns")
async def list_patterns(current_user: dict = Depends(get_current_user)):
    feedback = _pattern_feedback_map()
    scope = search_scope(current_user)
    base = await run_in_threadpool(_patterns_in_scope, await _base_patterns(feedback), scope)
    extra = await run_in_threadpool(_women_safety_patterns, scope)
    rows = base + [{**p, "status": _verdict_to_status(feedback.get(p["pattern_id"]))} for p in extra]
    reviews = _pattern_review_map() if rows else {}
    rows = [{**p, **reviews.get(p["pattern_id"], {})} for p in rows]
    log_action(current_user, action="list_patterns", resource="patterns",
               extra={"jurisdiction_filter": scope, "women_safety_flagged": sum(1 for p in rows if p.get("women_safety_flag"))})
    return rows



# ---------------------------------------------------------------------------
# Pattern timeline: when the activity behind each pattern type actually happened
# ---------------------------------------------------------------------------

# Pattern types whose evidence is dated. central_network_hub is structural (a graph property), so it has no time series.
TIMELINE_TYPES = ("phone_cluster_hub", "financial_structuring", "repeat_offender_recurrence", "co_accused_cluster")
_MAX_TIMELINE_WEEKS = 520


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())          # ISO weeks: Monday


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _next_period(start: date, bucket: str) -> date:
    if bucket == "month":
        return (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start + timedelta(days=7)


def _period_start(day: date, bucket: str) -> date:
    return _month_start(day) if bucket == "month" else _week_start(day)


def _parse_day(value) -> Optional[date]:
    """The calendar day of a stored ISO date or timestamp, or None when it is missing or unparseable."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")).date()
    except ValueError:
        return None


TREND_MIN_EVENTS = 5          # fewer events than this across the two periods: too little to call a direction
TREND_THRESHOLD = 0.20        # +/-20 percent counts as rising / falling


def trend_of(points: list[dict], bucket: str, as_of: Optional[date] = None) -> dict:
    """Rising / falling / stable, from the last two COMPLETE periods before `as_of` (the current period is still filling up, so it is ignored).

    `points` are the zero-filled buckets from bucket_timeline. direction is one of: rising, falling, stable, new (activity where there was none),
    insufficient_data (fewer than TREND_MIN_EVENTS across both periods)."""
    as_of = as_of or datetime.now(timezone.utc).date()
    current = _period_start(as_of, bucket)
    last_start = _period_start(current - timedelta(days=1), bucket)
    prev_start = _period_start(last_start - timedelta(days=1), bucket)
    count = {p["date"]: p["count"] for p in points}
    last, prev = count.get(last_start.isoformat(), 0), count.get(prev_start.isoformat(), 0)
    base = {"last_period": last_start.isoformat(), "last_count": last, "previous_period": prev_start.isoformat(), "previous_count": prev, "change_pct": None}
    if last + prev < TREND_MIN_EVENTS:
        return {**base, "direction": "insufficient_data"}
    if prev == 0:
        return {**base, "direction": "new"}
    change = (last - prev) / prev
    return {**base, "change_pct": round(change * 100), "direction": "rising" if change >= TREND_THRESHOLD else "falling" if change <= -TREND_THRESHOLD else "stable"}


def bucket_timeline(events: list[tuple[str, Optional[date]]], confidence: dict[str, float], start: Optional[date], end: Optional[date], bucket: str = "week") -> dict:
    """Counts of dated events per week (default) or calendar month. events: (pattern_id, day). Periods with no events inside the span are kept as
    zero so the chart shows quiet periods. `confidence_avg` is the mean confidence of the patterns that had activity in that period."""
    counts: dict[date, int] = {}
    pats: dict[date, set[str]] = {}
    undated = 0
    for pattern_id, day in events:
        if day is None:
            undated += 1
            continue
        if (start and day < start) or (end and day > end):
            continue
        period = _period_start(day, bucket)
        counts[period] = counts.get(period, 0) + 1
        pats.setdefault(period, set()).add(pattern_id)
    data = []
    if counts:
        first, last = min(counts), max(counts)
        period = first
        while period <= last and len(data) < _MAX_TIMELINE_WEEKS:
            ids = pats.get(period, set())
            data.append({
                "date": period.isoformat(),
                "count": counts.get(period, 0),
                "patterns": len(ids),
                "confidence_avg": round(sum(confidence[i] for i in ids) / len(ids), 2) if ids else None,
            })
            period = _next_period(period, bucket)
    return {"data": data, "undated_events": undated}


def _timeline_events(session, pattern_type: str, patterns: list[dict], scope: Optional[str]) -> list[tuple[str, Optional[date]]]:
    """(pattern_id, day) for every dated event behind the given patterns. The patterns are already limited to `scope`; FIR
    reads are limited again so a scoped officer only ever counts FIRs from their own jurisdiction."""
    events: list[tuple[str, Optional[date]]] = []
    by_entity: dict[str, list[str]] = {}
    for p in patterns:
        by_entity.setdefault(p["entities"][0], []).append(p["pattern_id"])
    ids = list(by_entity)
    if pattern_type == "phone_cluster_hub":
        rows = session.run("MATCH (p:Phone)-[c:CALLED]->(:Phone) WHERE p.id IN $ids RETURN p.id AS entity, c.timestamp AS ts", ids=ids)
    elif pattern_type == "financial_structuring":
        rows = session.run(
            "MATCH (:FinancialAccount)-[t:TRANSACTED_WITH]->(a:FinancialAccount) "
            "WHERE a.id IN $ids AND t.amount >= 9000 AND t.amount < 10000 RETURN a.id AS entity, t.timestamp AS ts", ids=ids)
    elif pattern_type == "repeat_offender_recurrence":
        rows = session.run(
            "MATCH (s:Suspect)-[:LINKED_TO_FIR]->(f:FIR) WHERE s.id IN $ids AND ($scope IS NULL OR f.jurisdiction = $scope) "
            "RETURN s.id AS entity, f.date AS ts", ids=ids, scope=scope)
    else:  # co_accused_cluster: the FIRs both people are named in
        rows = session.run(
            "UNWIND $pairs AS pair MATCH (a:Suspect {id: pair[0]})-[:LINKED_TO_FIR]->(f:FIR)<-[:LINKED_TO_FIR]-(b:Suspect {id: pair[1]}) "
            "WHERE $scope IS NULL OR f.jurisdiction = $scope RETURN pair[0] AS entity, f.date AS ts",
            pairs=[[p["entities"][0], p["entities"][1]] for p in patterns], scope=scope)
    for row in rows:
        for pattern_id in by_entity.get(row["entity"], []):
            events.append((pattern_id, _parse_day(row["ts"])))
    return events


async def _timeline_for(pattern_type: str, current_user: dict, start: Optional[date], end: Optional[date], bucket: str) -> dict:
    scope = search_scope(current_user)
    result = {"pattern_type": pattern_type, "bucket": bucket, "supported": pattern_type in TIMELINE_TYPES, "data": [], "undated_events": 0, "trend": None}
    if result["supported"]:
        patterns = [p for p in await list_patterns(current_user) if p["pattern_type"] == pattern_type and p.get("entities")]
        events: list[tuple[str, Optional[date]]] = []
        if patterns:
            def run() -> list[tuple[str, Optional[date]]]:
                with _neo4j.session() as session:
                    return _timeline_events(session, pattern_type, patterns, scope)
            events = await run_in_threadpool(run)
            result.update(bucket_timeline(events, {p["pattern_id"]: p["confidence"] for p in patterns}, start, end, bucket))
        # The trend always looks at the full history (a narrow date filter must not change what "last month vs the month before" means).
        full = bucket_timeline(events, {p["pattern_id"]: p["confidence"] for p in patterns}, None, None, bucket) if patterns else {"data": []}
        result["trend"] = trend_of(full["data"], bucket)
    return result


@router.get("/patterns/timeline")
async def pattern_timeline(
    pattern_type: Literal["phone_cluster_hub", "financial_structuring", "repeat_offender_recurrence", "co_accused_cluster", "central_network_hub"],
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    bucket: Literal["week", "month"] = "week",
    current_user: dict = Depends(get_current_user),
):
    """Weekly or monthly activity behind one pattern type (calls, structuring transfers, FIR dates), for the patterns the caller can see,
    with a rising / falling / stable verdict for the last complete period against the one before.

    Without from_date/to_date the whole span of the data is returned; there is no fixed look-back window."""
    if from_date and to_date and from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must not be after to_date.")
    result = await _timeline_for(pattern_type, current_user, from_date, to_date, bucket)
    log_action(current_user, action="view_pattern_timeline", resource=f"patterns:timeline:{pattern_type}",
               extra={"jurisdiction_filter": search_scope(current_user), "weeks": len(result["data"]), "bucket": bucket})
    return result


@router.get("/patterns/trends")
async def pattern_trends(bucket: Literal["week", "month"] = "month", current_user: dict = Depends(get_current_user)):
    """One line per pattern type: is its activity rising or falling (last complete period vs the one before), for what the caller can see."""
    out = []
    for ptype in TIMELINE_TYPES:
        r = await _timeline_for(ptype, current_user, None, None, bucket)
        out.append({"pattern_type": ptype, "trend": r["trend"], "events": sum(d["count"] for d in r["data"])})
    log_action(current_user, action="view_pattern_trends", resource="patterns:trends", extra={"jurisdiction_filter": search_scope(current_user), "bucket": bucket})
    return {"bucket": bucket, "types": out}


class PatternFeedbackRequest(BaseModel):
    verdict: Literal["useful", "false_positive", "escalated"]
    note: str = Field(default="", max_length=2000)


@router.post("/patterns/{pattern_id}/feedback")
async def pattern_feedback(pattern_id: str, payload: PatternFeedbackRequest, current_user: dict = Depends(get_current_user)):
    # A verdict can only be recorded on a pattern the caller can see: unknown and out-of-jurisdiction answer the same.
    if not any(p["pattern_id"] == pattern_id for p in await list_patterns(current_user)):
        raise HTTPException(status_code=404, detail="Pattern not found.")
    if payload.verdict != "useful" and not payload.note.strip():
        raise HTTPException(status_code=422, detail="A review note is required when dismissing or escalating a pattern.")
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO pattern_feedback (pattern_id, verdict, updated_at)
            VALUES (%s, %s, now())
            ON CONFLICT (pattern_id) DO UPDATE SET verdict = EXCLUDED.verdict, updated_at = now()
            """,
            (pattern_id, payload.verdict),
        )
        cur.execute(
            """
            UPDATE pattern_feedback
            SET review_note = %s, reviewed_by = %s, reviewed_at = now()
            WHERE pattern_id = %s
            """,
            (payload.note.strip() or None, current_user["full_name"], pattern_id),
        )
    log_action(current_user, action="pattern_feedback", resource=f"pattern:{pattern_id}")
    match = next((p for p in await list_patterns(current_user) if p["pattern_id"] == pattern_id), None)
    if not match:
        raise HTTPException(status_code=404, detail="Pattern not found.")
    return match


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------

# (Alert rules, the inbox and notification preferences live in alerts_api.py.)


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------

_summary_cache: dict = {}
_SUMMARY_TTL = float(os.getenv("SUMMARY_CACHE_SECONDS", "60"))


def _compute_summary(scope: Optional[str] = None) -> dict:
    with _neo4j.session() as session:
        if scope is None:
            labels = {r["l"]: r["c"] for r in session.run("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c")}
            rels = {r["t"]: r["c"] for r in session.run("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c")}
        else:
            def count(query: str) -> int:
                return session.run(query, scope=scope).single()["n"]

            suspect_scope = "EXISTS { (s)-[:LINKED_TO_FIR]->(:FIR {jurisdiction: $scope}) }"
            phone_scope = f"EXISTS {{ MATCH (s:Suspect)-[:USES_PHONE]->(p) WHERE {suspect_scope} }}"
            account_scope = f"EXISTS {{ MATCH (s:Suspect)-[:HOLDS_ACCOUNT]->(a) WHERE {suspect_scope} }}"
            labels = {
                "FIR": count("MATCH (f:FIR {jurisdiction: $scope}) RETURN count(f) AS n"),
                "Suspect": count(f"MATCH (s:Suspect) WHERE {suspect_scope} RETURN count(s) AS n"),
                "Phone": count(f"MATCH (p:Phone) WHERE {phone_scope} RETURN count(p) AS n"),
                "FinancialAccount": count(f"MATCH (a:FinancialAccount) WHERE {account_scope} RETURN count(a) AS n"),
            }
            rels = {
                "CALLED": count(f"MATCH (p:Phone)-[r:CALLED]->(q:Phone) WHERE {phone_scope} AND "
                                f"EXISTS {{ MATCH (s:Suspect)-[:USES_PHONE]->(q) WHERE {suspect_scope} }} RETURN count(r) AS n"),
                "TRANSACTED_WITH": count(f"MATCH (a:FinancialAccount)-[r:TRANSACTED_WITH]->(b:FinancialAccount) "
                                         f"WHERE {account_scope} AND EXISTS {{ MATCH (s:Suspect)-[:HOLDS_ACCOUNT]->(b) "
                                         f"WHERE {suspect_scope} }} RETURN count(r) AS n"),
                "SEEN_AT": count(f"MATCH (s:Suspect)-[r:SEEN_AT]->(:Camera) WHERE {suspect_scope} RETURN count(r) AS n"),
            }
    return {
        "firs": labels.get("FIR", 0),
        "suspects": labels.get("Suspect", 0),
        "phones": labels.get("Phone", 0),
        "accounts": labels.get("FinancialAccount", 0),
        "calls": rels.get("CALLED", 0),
        "transactions": rels.get("TRANSACTED_WITH", 0),
        "sightings": rels.get("SEEN_AT", 0),
    }


@router.get("/dashboard/summary")
async def dashboard_summary(current_user: dict = Depends(get_current_user)):
    """Real dataset counts for the dashboard (cached briefly; the graph scan is not free)."""
    scope = search_scope(current_user)
    cached = _summary_cache.get(scope)
    if cached is None or time.monotonic() - cached["at"] > _SUMMARY_TTL:
        cached = {"at": time.monotonic(), "data": await run_in_threadpool(_compute_summary, scope)}
        _summary_cache[scope] = cached
    return cached["data"]


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

# (Report export, signing and verification live in reports_api.py.)


async def _case_patterns(case: dict, current_user: dict) -> list[dict]:
    """Detected patterns that involve this case's pinned entities (not every pattern in the system)."""
    pinned = {e["entity_value"] for e in case["entities"]}
    if not pinned:
        return []
    return [p for p in await list_patterns(current_user) if pinned & set(p["entities"])]


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

@router.get("/audit")
async def get_audit_log(
    user: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    start: Optional[str] = Query(default=None),
    end: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_role("admin")),
):
    with get_cursor() as cur:
        filters = []
        params: list[str] = []
        if user:
            filters.append("user_full_name ILIKE %s")
            params.append(f"%{user}%")
        if action:
            filters.append("action = %s")
            params.append(action)
        if start:
            filters.append("occurred_at >= %s")
            params.append(start)
        if end:
            filters.append("occurred_at <= %s")
            params.append(end)
        where = f"WHERE {' AND '.join(filters)}" if filters else ""
        cur.execute(
            f"SELECT * FROM audit_log {where} ORDER BY occurred_at DESC LIMIT 500",
            params,
        )
        rows = cur.fetchall()
    return [
        {
            "audit_id": str(r["audit_id"]),
            "user": r["user_full_name"],
            "role": r["role"],
            "action": r["action"],
            "resource": r["resource"],
            "justification": r["justification"],
            "occurred_at": r["occurred_at"].isoformat(),
            "record_hash": r["record_hash"],
            "previous_hash": r["previous_hash"],
            "details": r.get("details"),
        }
        for r in rows
    ]


@router.get("/audit/verify")
async def verify_audit_chain(current_user: dict = Depends(require_role("admin"))):
    result = verify_chain()
    log_action(current_user, action="verify_audit_chain", resource="audit")
    return result


@router.get("/admin/ingestion-health")
async def ingestion_health(current_user: dict = Depends(require_role("admin", "supervisor"))):
    if search_scope(current_user) is not None:
        raise HTTPException(status_code=403, detail="State-level scope is required for ingestion health.")
    counts = {"queued": 0, "processing": 0, "processed": 0, "quarantined": 0}
    last_run = None
    for key in _redis.scan_iter("argus:jobs:*"):
        raw = _redis.get(key)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
            status = payload.get("status", "")
            if payload.get("updated_at") and (last_run is None or payload["updated_at"] > last_run):
                last_run = payload["updated_at"]
        except Exception:
            continue
        if status in ("pending", "queued", "queued_for_graph"):
            counts["queued"] += 1
        elif status == "processing":
            counts["processing"] += 1
        elif status == "processed":
            counts["processed"] += 1
        elif status in ("failed", "quarantined"):
            counts["quarantined"] += 1
    return {
        **counts,
        "status": "healthy" if counts["processing"] == 0 and counts["quarantined"] == 0 else "degraded",
        "lastRun": last_run,
    }
