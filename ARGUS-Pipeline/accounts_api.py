"""Who holds a financial account: view, and (supervisors) link or unlink by hand. Every change is audited."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from audit import log_action
from auth_security import get_current_user, require_role
from platform_api import _neo4j, search_scope
from scoping import SUSPECT_IN_SCOPE, node_in_scope

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


class AccountLink(BaseModel):
    account_id: str = Field(min_length=1, max_length=100)
    suspect_id: str = Field(min_length=1, max_length=200)
    note: Optional[str] = Field(default=None, max_length=300)


@router.get("/{account_id}/holders")
async def holders(account_id: str, current_user: dict = Depends(get_current_user)):
    """The suspects recorded as holding this account. A scoped officer only sees holders (and so only accounts) in their jurisdiction."""
    scope = search_scope(current_user)
    with _neo4j.session() as session:
        rows = session.run(
            f"""
            MATCH (s:Suspect)-[l:HOLDS_ACCOUNT]->(:FinancialAccount {{id: $id}})
            WHERE $scope IS NULL OR {SUSPECT_IN_SCOPE}
            RETURN s.id AS suspect, l.source AS source, toString(l.linked_at) AS linked_at, l.linked_by AS linked_by, l.note AS note ORDER BY s.id
            """,
            id=account_id, scope=scope,
        )
        out = [dict(r) for r in rows]
    log_action(current_user, action="view_account_holders", resource=f"account:{account_id}", extra={"jurisdiction_filter": scope, "returned": len(out)})
    return out


@router.post("/link")
async def link(payload: AccountLink, current_user: dict = Depends(require_role("supervisor"))):
    """Record that a suspect holds an account (supervisor). Both must exist; the link is marked as manual with who made it."""
    if search_scope(current_user) is not None:
        raise HTTPException(status_code=403, detail="State-level scope is required for manual account links.")
    with _neo4j.session() as session:
        row = session.run(
            """
            MATCH (s:Suspect {id: $s}), (a:FinancialAccount {id: $a})
            MERGE (s)-[l:HOLDS_ACCOUNT]->(a)
              ON CREATE SET l.source = 'manual', l.linked_at = datetime(), l.linked_by = $by, l.note = $note
            RETURN l.source AS source
            """,
            s=payload.suspect_id, a=payload.account_id, by=current_user["full_name"], note=payload.note,
        ).single()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown suspect or account.")
    log_action(current_user, action="link_account_holder", resource=f"account:{payload.account_id}", extra={"suspect": payload.suspect_id, "note": payload.note})
    return {"account_id": payload.account_id, "suspect_id": payload.suspect_id, "source": row["source"]}


@router.post("/unlink")
async def unlink(payload: AccountLink, current_user: dict = Depends(require_role("supervisor"))):
    if search_scope(current_user) is not None:
        raise HTTPException(status_code=403, detail="State-level scope is required for manual account links.")
    with _neo4j.session() as session:
        deleted = session.run(
            "MATCH (:Suspect {id: $s})-[l:HOLDS_ACCOUNT]->(:FinancialAccount {id: $a}) DELETE l RETURN count(*) AS n",
            s=payload.suspect_id, a=payload.account_id,
        ).single()["n"]
    if not deleted:
        raise HTTPException(status_code=404, detail="No such link.")
    log_action(current_user, action="unlink_account_holder", resource=f"account:{payload.account_id}", extra={"suspect": payload.suspect_id, "note": payload.note})
    return {"account_id": payload.account_id, "suspect_id": payload.suspect_id, "unlinked": True}
