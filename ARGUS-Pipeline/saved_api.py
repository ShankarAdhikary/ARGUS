"""Saved searches and watchlists. Both are private to their owner.

A saved search re-runs its query on a schedule AS ITS OWNER (so only their jurisdiction's records) and alerts when results appear that were not
there before; the first run only records a baseline. A watchlist is a named set of people, phones, accounts and so on: when one of them appears in
newly ingested data (platform_api.check_and_fire_alerts) the owner is alerted.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

import inbox
import search_core
from audit import log_action
from auth_security import get_current_user
from db import get_cursor
from platform_api import _assert_case_scope, _es, _fetch_case_detail, search_scope

logger = logging.getLogger("argus.saved")
router = APIRouter(prefix="/api/v1", tags=["saved"])
MAX_SEARCHES, MAX_LISTS, MAX_ITEMS, MAX_SEEN = 50, 50, 500, 2000
ENTITY_TYPES = ("person", "phone", "financial_account", "vehicle", "fir", "organization", "location", "event")


class SavedSearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    query: str = Field(min_length=1, max_length=300)
    notify: bool = False


class SavedSearchPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    notify: Optional[bool] = None


class ListCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=300)


class ItemCreate(BaseModel):
    entity_type: str = Field(max_length=30)
    entity_value: str = Field(min_length=1, max_length=200)
    note: Optional[str] = Field(default=None, max_length=300)


def _refuse(code: int, detail: str):
    raise HTTPException(status_code=code, detail=detail)


def _search_public(r: dict) -> dict:
    return {"search_id": str(r["search_id"]), "name": r["name"], "query": r["query"], "notify": r["notify"], "last_count": r["last_count"],
            "last_run_at": r["last_run_at"].isoformat() if r["last_run_at"] else None, "created_at": r["created_at"].isoformat()}


def _hash_ids(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:24]


def _cap(seen: list[str]) -> list[str]:
    return seen[-MAX_SEEN:]


def run_search(owner: dict, query: str) -> list[dict]:
    return search_core.search_ids(_es, query, search_scope(owner))


def advance(row: dict, current: list[dict]) -> tuple[list[str], list[str]]:
    """(new ids, updated seen list) for a saved search given its current results. Pure."""
    seen = list(row.get("seen_ids") or [])
    seen_set = set(seen)
    ids = [r["id"] for r in current]
    new = [i for i in ids if i not in seen_set]
    return new, _cap(seen + new)


# ---------------------------------------------------------------------------------------------------------------------------------
# Saved searches
# ---------------------------------------------------------------------------------------------------------------------------------

@router.get("/saved-searches")
async def list_saved_searches(current_user: dict = Depends(get_current_user)):
    with get_cursor() as cur:
        cur.execute("SELECT * FROM saved_searches WHERE owner_id = %s ORDER BY created_at DESC", (str(current_user["user_id"]),))
        return [_search_public(r) for r in cur.fetchall()]


@router.post("/saved-searches")
async def create_saved_search(payload: SavedSearchCreate, current_user: dict = Depends(get_current_user)):
    owner = str(current_user["user_id"])
    query = payload.query.strip()
    if not query:
        _refuse(422, "Enter something to search for.")
    try:
        baseline = await run_in_threadpool(run_search, current_user, query)        # what exists now is the baseline: only later arrivals alert
    except Exception:
        logger.warning("baseline search failed", exc_info=True)
        _refuse(503, "The search service is unavailable; try again shortly.")
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT count(*) AS n FROM saved_searches WHERE owner_id = %s", (owner,))
        if cur.fetchone()["n"] >= MAX_SEARCHES:
            _refuse(409, f"You can save at most {MAX_SEARCHES} searches.")
        cur.execute(
            "INSERT INTO saved_searches (owner_id, owner_role, owner_jurisdiction, name, query, notify, seen_ids, last_run_at, last_count) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, now(), %s) RETURNING *",
            (owner, current_user["role"], current_user["jurisdiction"], payload.name.strip(), query, payload.notify, json.dumps([r["id"] for r in baseline]), len(baseline)),
        )
        row = cur.fetchone()
    log_action(current_user, action="create_saved_search", resource=f"saved-search:{row['search_id']}", extra={"notify": payload.notify})
    return _search_public(row)


@router.patch("/saved-searches/{search_id}")
async def update_saved_search(search_id: str, patch: SavedSearchPatch, current_user: dict = Depends(get_current_user)):
    fields = patch.model_fields_set
    if not fields:
        _refuse(422, "Nothing to change.")
    sets, vals = [], []
    if "name" in fields and patch.name:
        sets.append("name = %s"); vals.append(patch.name.strip())
    if "notify" in fields and patch.notify is not None:
        sets.append("notify = %s"); vals.append(patch.notify)
    if not sets:
        _refuse(422, "Nothing to change.")
    try:
        with get_cursor(commit=True) as cur:
            cur.execute(f"UPDATE saved_searches SET {', '.join(sets)} WHERE search_id = %s AND owner_id = %s RETURNING *", [*vals, search_id, str(current_user["user_id"])])
            row = cur.fetchone()
    except Exception:
        row = None
    if not row:
        _refuse(404, "Saved search not found.")
    log_action(current_user, action="update_saved_search", resource=f"saved-search:{search_id}", extra={"fields": sorted(fields)})
    return _search_public(row)


@router.delete("/saved-searches/{search_id}")
async def delete_saved_search(search_id: str, current_user: dict = Depends(get_current_user)):
    try:
        with get_cursor(commit=True) as cur:
            cur.execute("DELETE FROM saved_searches WHERE search_id = %s AND owner_id = %s RETURNING search_id", (search_id, str(current_user["user_id"])))
            gone = cur.fetchone()
    except Exception:
        gone = None
    if not gone:
        _refuse(404, "Saved search not found.")
    log_action(current_user, action="delete_saved_search", resource=f"saved-search:{search_id}")
    return {"deleted": True}


@router.post("/saved-searches/{search_id}/run")
async def run_saved_search(search_id: str, current_user: dict = Depends(get_current_user)):
    """Run it now: the current results, which of them are new since it last ran, and mark them as seen."""
    try:
        with get_cursor() as cur:
            cur.execute("SELECT * FROM saved_searches WHERE search_id = %s AND owner_id = %s", (search_id, str(current_user["user_id"])))
            row = cur.fetchone()
    except Exception:
        row = None
    if not row:
        _refuse(404, "Saved search not found.")
    try:
        current = await run_in_threadpool(run_search, current_user, row["query"])
    except Exception:
        logger.warning("saved search run failed", exc_info=True)
        _refuse(503, "The search service is unavailable; try again shortly.")
    new, seen = advance(row, current)
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE saved_searches SET seen_ids = %s::jsonb, last_run_at = now(), last_count = %s WHERE search_id = %s", (json.dumps(seen), len(current), search_id))
    log_action(current_user, action="run_saved_search", resource=f"saved-search:{search_id}", extra={"results": len(current), "new": len(new)})
    new_set = set(new)
    return {"count": len(current), "new_count": len(new), "results": [{**r, "is_new": r["id"] in new_set} for r in current[:20]]}


async def evaluate_saved_searches() -> dict:
    """Scheduled pass (rules_engine.run_once): each notify-enabled search runs as its owner; new results alert the owner once per distinct set."""
    from rules_engine import owner_context
    summary = {"searches": 0, "alerts": 0, "errors": 0}
    with get_cursor() as cur:
        cur.execute("SELECT * FROM saved_searches WHERE notify")
        rows = cur.fetchall()
    for row in rows:
        try:
            owner = await run_in_threadpool(owner_context, {"owner_id": row["owner_id"], "owner_role": row["owner_role"], "owner_jurisdiction": row["owner_jurisdiction"]})
            if owner is None:
                continue
            current = await run_in_threadpool(run_search, owner, row["query"])
            new, seen = advance(row, current)
            summary["searches"] += 1
            with get_cursor(commit=True) as cur:
                if new:
                    made = inbox.create_alert(cur, owner_id=row["owner_id"], kind="saved_search", title="New results for a saved search",
                                              message=f'Saved search "{row["name"]}" has {len(new)} new result(s).', link=f"/search?q={row['query']}",
                                              dedupe_key=f"ss:{row['search_id']}:{_hash_ids(new)}")
                    summary["alerts"] += 1 if made else 0
                cur.execute("UPDATE saved_searches SET seen_ids = %s::jsonb, last_run_at = now(), last_count = %s WHERE search_id = %s", (json.dumps(seen), len(current), row["search_id"]))
        except Exception:
            summary["errors"] += 1
            logger.warning("saved search %s failed", row.get("search_id"), exc_info=True)
    return summary


# ---------------------------------------------------------------------------------------------------------------------------------
# Watchlists
# ---------------------------------------------------------------------------------------------------------------------------------

def _owned_list(cur, list_id: str, user: dict) -> dict:
    try:
        cur.execute("SELECT * FROM watchlists WHERE watchlist_id = %s AND owner_id = %s", (list_id, str(user["user_id"])))
        row = cur.fetchone()
    except Exception:
        row = None
    if not row:
        _refuse(404, "Watchlist not found.")                        # also what someone else's list answers
    return row


def _item_public(i: dict) -> dict:
    return {"item_id": str(i["item_id"]), "entity_type": i["entity_type"], "entity_value": i["entity_value"], "note": i["note"], "added_at": i["added_at"].isoformat()}


@router.get("/watchlists")
async def list_watchlists(current_user: dict = Depends(get_current_user)):
    with get_cursor() as cur:
        cur.execute(
            "SELECT w.*, (SELECT count(*) FROM watchlist_items i WHERE i.watchlist_id = w.watchlist_id) AS items FROM watchlists w WHERE w.owner_id = %s ORDER BY w.created_at DESC",
            (str(current_user["user_id"]),),
        )
        return [{"watchlist_id": str(r["watchlist_id"]), "name": r["name"], "description": r["description"], "items": r["items"], "created_at": r["created_at"].isoformat()} for r in cur.fetchall()]


@router.post("/watchlists")
async def create_watchlist(payload: ListCreate, current_user: dict = Depends(get_current_user)):
    owner = str(current_user["user_id"])
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT count(*) AS n FROM watchlists WHERE owner_id = %s", (owner,))
        if cur.fetchone()["n"] >= MAX_LISTS:
            _refuse(409, f"You can have at most {MAX_LISTS} watchlists.")
        cur.execute("SELECT 1 FROM watchlists WHERE owner_id = %s AND lower(name) = lower(%s)", (owner, payload.name.strip()))
        if cur.fetchone():
            _refuse(409, "You already have a watchlist with that name.")
        cur.execute("INSERT INTO watchlists (owner_id, name, description) VALUES (%s, %s, %s) RETURNING *", (owner, payload.name.strip(), (payload.description or "").strip() or None))
        row = cur.fetchone()
    log_action(current_user, action="create_watchlist", resource=f"watchlist:{row['watchlist_id']}")
    return {"watchlist_id": str(row["watchlist_id"]), "name": row["name"], "description": row["description"], "items": 0, "created_at": row["created_at"].isoformat()}


@router.delete("/watchlists/{list_id}")
async def delete_watchlist(list_id: str, current_user: dict = Depends(get_current_user)):
    with get_cursor(commit=True) as cur:
        _owned_list(cur, list_id, current_user)
        cur.execute("DELETE FROM watchlists WHERE watchlist_id = %s", (list_id,))
    log_action(current_user, action="delete_watchlist", resource=f"watchlist:{list_id}")
    return {"deleted": True}


@router.get("/watchlists/{list_id}")
async def get_watchlist(list_id: str, current_user: dict = Depends(get_current_user)):
    with get_cursor() as cur:
        w = _owned_list(cur, list_id, current_user)
        cur.execute("SELECT * FROM watchlist_items WHERE watchlist_id = %s ORDER BY added_at DESC", (list_id,))
        items = [_item_public(i) for i in cur.fetchall()]
    return {"watchlist_id": str(w["watchlist_id"]), "name": w["name"], "description": w["description"], "items": items}


def _add_items(cur, list_id: str, items: list[tuple[str, str, Optional[str]]]) -> int:
    cur.execute("SELECT count(*) AS n FROM watchlist_items WHERE watchlist_id = %s", (list_id,))
    room = MAX_ITEMS - cur.fetchone()["n"]
    if room <= 0:
        _refuse(409, f"A watchlist can hold at most {MAX_ITEMS} items.")
    added = 0
    for entity_type, value, note in items[:room]:
        cur.execute("INSERT INTO watchlist_items (watchlist_id, entity_type, entity_value, note) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING item_id",
                    (list_id, entity_type, value, note))
        added += 1 if cur.fetchone() else 0
    return added


@router.post("/watchlists/{list_id}/items")
async def add_watchlist_item(list_id: str, payload: ItemCreate, current_user: dict = Depends(get_current_user)):
    if payload.entity_type not in ENTITY_TYPES:
        _refuse(422, "Unknown entity type.")
    value = payload.entity_value.strip()
    if not value:
        _refuse(422, "Enter a value to watch.")
    with get_cursor(commit=True) as cur:
        _owned_list(cur, list_id, current_user)
        added = _add_items(cur, list_id, [(payload.entity_type, value, (payload.note or "").strip() or None)])
    if not added:
        _refuse(409, "That entity is already on this watchlist.")
    log_action(current_user, action="add_watchlist_item", resource=f"watchlist:{list_id}", extra={"type": payload.entity_type})
    return {"added": added}


@router.delete("/watchlists/{list_id}/items/{item_id}")
async def remove_watchlist_item(list_id: str, item_id: str, current_user: dict = Depends(get_current_user)):
    with get_cursor(commit=True) as cur:
        _owned_list(cur, list_id, current_user)
        try:
            cur.execute("DELETE FROM watchlist_items WHERE item_id = %s AND watchlist_id = %s RETURNING item_id", (item_id, list_id))
            gone = cur.fetchone()
        except Exception:
            gone = None
    if not gone:
        _refuse(404, "Item not found.")
    log_action(current_user, action="remove_watchlist_item", resource=f"watchlist:{list_id}")
    return {"deleted": True}


@router.post("/watchlists/{list_id}/items/from-case/{case_id}")
async def add_case_entities(list_id: str, case_id: str, justification: Optional[str] = Query(default=None, max_length=500), current_user: dict = Depends(get_current_user)):
    """Copy a case's pinned entities onto a watchlist. Needs access to the case (and a justification if it is sensitive)."""
    detail = _fetch_case_detail(case_id)
    _assert_case_scope(detail, current_user)
    if detail["is_sensitive"] and not (justification or "").strip():
        log_action(current_user, action="denied_sensitive_case_access", resource=f"case:{case_id}:watchlist")
        _refuse(428, "This case is marked sensitive. Provide ?justification= to copy its entities; the access will be audited.")
    entities = [(e["entity_type"], e["entity_value"], f"from case {detail['fir_number']}") for e in detail["entities"] if e["entity_type"] in ENTITY_TYPES]
    with get_cursor(commit=True) as cur:
        _owned_list(cur, list_id, current_user)
        added = _add_items(cur, list_id, entities)
    log_action(current_user, action="watchlist_from_case", resource=f"case:{case_id}", justification=(justification or None) if detail["is_sensitive"] else None, extra={"watchlist": list_id, "added": added})
    return {"added": added, "skipped": len(entities) - added}
