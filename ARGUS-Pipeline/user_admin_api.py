"""User management for administrators: create, edit, deactivate, reset a password, unlock. Local accounts only.

Safety rules (enforced in `check_user_change`, which is pure and tested exhaustively):
  * you cannot change your own role or deactivate yourself;
  * the last active administrator cannot be demoted or deactivated;
  * an investigator must have a jurisdiction (it is what limits what they can see).
Changing a role, jurisdiction or active flag, or resetting a password, ends that person's existing sessions. Temporary passwords are shown
once and must be changed at first sign-in. Nothing sensitive (passwords, hashes, MFA secrets) is ever returned or written to the audit log.
"""

from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import account_policy
import jurisdictions
import revocation
from audit import log_action
from auth_security import hash_password, oidc_enabled, require_role
from db import get_cursor
from request_context import CROSS_JURISDICTION_ROLES

logger = logging.getLogger("argus.users")
router = APIRouter(prefix="/api/v1/admin", tags=["user-management"])
ADMIN = ("admin",)
Role = Literal["admin", "supervisor", "analyst", "investigator"]


class UserCreate(BaseModel):
    employee_id: str = Field(min_length=3, max_length=64)
    full_name: str = Field(min_length=2, max_length=100)
    role: Role
    jurisdiction: str = Field(default="", max_length=100)
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=30)


class UserPatch(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    role: Optional[Role] = None
    jurisdiction: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=30)
    active: Optional[bool] = None


def _refuse(code: int, detail: str):
    raise HTTPException(status_code=code, detail=detail)


def _local_only() -> None:
    if oidc_enabled():
        _refuse(409, "Accounts are managed in the identity provider (single sign-on is on), not here.")


def public(row: dict) -> dict:
    return {
        "employee_id": row["employee_id"], "full_name": row["full_name"], "role": row["role"], "jurisdiction": row["jurisdiction"],
        "email": row.get("email"), "phone": row.get("phone"), "active": row.get("active", True), "mfa_enabled": bool(row.get("mfa_enabled")),
        "must_change_password": bool(row.get("must_change_password")),
        "last_login_at": row["last_login_at"].isoformat() if row.get("last_login_at") else None,
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


def check_user_change(actor: dict, target: dict, patch: UserPatch, other_active_admins: int) -> dict:
    """The column updates for `patch`, or an HTTPException. `target` is the current row; `other_active_admins` excludes the target."""
    fields = patch.model_fields_set
    if not fields:
        _refuse(422, "Nothing to change.")
    self_edit = str(actor["user_id"]) == str(target["user_id"])
    updates: dict = {}
    new_role = patch.role if "role" in fields and patch.role else target["role"]
    new_active = patch.active if "active" in fields and patch.active is not None else target.get("active", True)
    if self_edit and (new_role != target["role"] or new_active is False):
        _refuse(409, "You cannot change your own role or deactivate your own account; ask another administrator.")
    if target["role"] == "admin" and target.get("active", True) and (new_role != "admin" or new_active is False) and other_active_admins < 1:
        _refuse(409, "This is the last active administrator: it cannot be demoted or deactivated.")
    if "full_name" in fields and patch.full_name:
        updates["full_name"] = patch.full_name.strip()
    if "role" in fields and patch.role:
        updates["role"] = patch.role
    jurisdiction = (patch.jurisdiction or "").strip() if "jurisdiction" in fields else target["jurisdiction"]
    if new_role not in CROSS_JURISDICTION_ROLES and not jurisdiction:
        _refuse(422, "An investigator needs a jurisdiction: it is what limits what they can see.")
    if "jurisdiction" in fields:
        updates["jurisdiction"] = jurisdiction
    try:
        if "email" in fields:
            updates["email"] = account_policy.normalise_email(patch.email)
        if "phone" in fields:
            updates["phone"] = account_policy.normalise_phone(patch.phone)
    except account_policy.PolicyError as exc:
        _refuse(422, str(exc))
    if "active" in fields and patch.active is not None and patch.active != target.get("active", True):
        updates["active"] = patch.active
    # drop no-ops so "nothing changed" is reported honestly
    updates = {k: v for k, v in updates.items() if v != target.get(k)}
    if not updates:
        _refuse(409, "That is already how the account is set.")
    return updates


def _find(cur, employee_id: str) -> dict:
    cur.execute("SELECT * FROM users WHERE employee_id = %s FOR UPDATE", (employee_id,))
    row = cur.fetchone()
    if not row:
        _refuse(404, "No such user.")
    return row


def _other_active_admins(cur, user_id) -> int:
    cur.execute("SELECT count(*) AS n FROM users WHERE role = 'admin' AND active AND user_id <> %s", (user_id,))
    return cur.fetchone()["n"]


@router.get("/users")
async def list_users(q: Optional[str] = Query(default=None, max_length=100), role: Optional[Role] = None, active: Optional[bool] = None,
                     limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                     current_user: dict = Depends(require_role(*ADMIN))):
    _local_only()
    where, params = [], []
    if q:
        where.append("(employee_id ILIKE %s OR full_name ILIKE %s OR email ILIKE %s)")
        like = f"%{q.strip()}%"
        params += [like, like, like]
    if role:
        where.append("role = %s"); params.append(role)
    if active is not None:
        where.append("active = %s"); params.append(active)
    with get_cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM users{' WHERE ' + ' AND '.join(where) if where else ''}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"SELECT * FROM users{' WHERE ' + ' AND '.join(where) if where else ''} ORDER BY active DESC, role, employee_id LIMIT %s OFFSET %s", [*params, limit, offset])
        rows = cur.fetchall()
    log_action(current_user, action="list_users", resource="users", extra={"returned": len(rows)})
    return {"total": total, "users": [public(r) for r in rows]}


@router.get("/jurisdictions")
async def known_jurisdictions(current_user: dict = Depends(require_role(*ADMIN))):
    """Names to suggest when assigning a jurisdiction: configured districts plus any already used by a case or an account."""
    with get_cursor() as cur:
        cur.execute("SELECT jurisdiction FROM cases WHERE jurisdiction <> '' UNION SELECT jurisdiction FROM users WHERE jurisdiction <> ''")
        used = {r["jurisdiction"] for r in cur.fetchall()}
    return sorted(set(jurisdictions._DISTRICTS) | used)


@router.post("/users", status_code=201)
async def create_user(payload: UserCreate, current_user: dict = Depends(require_role(*ADMIN))):
    _local_only()
    try:
        account_policy.validate_identity(payload.employee_id, payload.full_name, {"admin@demo.com", "INV001", "ANL001", "SUP001", "ADM001"})
        email, phone = account_policy.normalise_email(payload.email), account_policy.normalise_phone(payload.phone)
    except account_policy.PolicyError as exc:
        _refuse(422, str(exc))
    jurisdiction = payload.jurisdiction.strip()
    if payload.role not in CROSS_JURISDICTION_ROLES and not jurisdiction:
        _refuse(422, "An investigator needs a jurisdiction: it is what limits what they can see.")
    temporary = account_policy.generate_password()
    password_hash, salt = hash_password(temporary)
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT 1 FROM users WHERE lower(employee_id) = lower(%s)", (payload.employee_id,))
        if cur.fetchone():
            _refuse(409, "An account with that employee ID already exists.")
        cur.execute(
            "INSERT INTO users (employee_id, password_hash, salt, full_name, role, jurisdiction, email, phone, must_change_password) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, true) RETURNING *",
            (payload.employee_id, password_hash, salt, payload.full_name.strip(), payload.role, jurisdiction, email, phone),
        )
        row = cur.fetchone()
    log_action(current_user, action="create_user", resource=f"user:{row['employee_id']}", extra={"role": row["role"], "jurisdiction": row["jurisdiction"]})
    unknown = bool(jurisdiction) and jurisdiction not in jurisdictions._DISTRICTS
    return {"user": public(row), "temporary_password": temporary, "unknown_jurisdiction": unknown}


@router.patch("/users/{employee_id}")
async def update_user(employee_id: str, patch: UserPatch, current_user: dict = Depends(require_role(*ADMIN))):
    _local_only()
    with get_cursor(commit=True) as cur:
        target = _find(cur, employee_id)
        updates = check_user_change(current_user, target, patch, _other_active_admins(cur, target["user_id"]))
        sets = ", ".join(f"{k} = %s" for k in updates)
        extra_sets = ""
        if updates.get("active") is False:
            extra_sets = ", deactivated_at = now(), deactivated_by = %s"
        elif updates.get("active") is True:
            extra_sets = ", deactivated_at = NULL, deactivated_by = NULL"
        params = [*updates.values()] + ([current_user["full_name"]] if updates.get("active") is False else [])
        cur.execute(f"UPDATE users SET {sets}{extra_sets} WHERE user_id = %s RETURNING *", [*params, target["user_id"]])
        row = cur.fetchone()
    ended = False
    if {"role", "jurisdiction", "active"} & set(updates):
        ended = revocation.revoke_user(str(row["user_id"]))             # their open sessions carry the OLD role / jurisdiction
    log_action(current_user, action="update_user", resource=f"user:{employee_id}",
               extra={"changed": {k: {"from": target.get(k), "to": v} for k, v in updates.items()}, "sessions_ended": ended})
    return {"user": public(row), "sessions_ended": ended}


@router.post("/users/{employee_id}/reset-password")
async def reset_password(employee_id: str, current_user: dict = Depends(require_role(*ADMIN))):
    _local_only()
    temporary = account_policy.generate_password()
    password_hash, salt = hash_password(temporary)
    with get_cursor(commit=True) as cur:
        target = _find(cur, employee_id)
        if str(target["user_id"]) == str(current_user["user_id"]):
            _refuse(409, "Use Security > Change password for your own account.")
        cur.execute("UPDATE users SET password_hash = %s, salt = %s, must_change_password = true, password_changed_at = now() WHERE user_id = %s", (password_hash, salt, target["user_id"]))
    revocation.revoke_user(str(target["user_id"]))
    _clear_lockout(employee_id)
    log_action(current_user, action="reset_user_password", resource=f"user:{employee_id}")
    return {"employee_id": employee_id, "temporary_password": temporary, "must_change_password": True}


@router.post("/users/{employee_id}/unlock")
async def unlock(employee_id: str, current_user: dict = Depends(require_role(*ADMIN))):
    """Clear the failed-sign-in lockout for an account (after the person has been identified)."""
    _local_only()
    with get_cursor() as cur:
        _find(cur, employee_id)
    _clear_lockout(employee_id)
    log_action(current_user, action="unlock_user", resource=f"user:{employee_id}")
    return {"employee_id": employee_id, "unlocked": True}


def _clear_lockout(employee_id: str) -> None:
    from platform_api import _clear_failures
    _clear_failures({"employee_id": employee_id})
