"""Merge approval queue: who may decide, segregation of duties, and what is (not) written."""

import asyncio
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import merge_api as ma
from tests.unit.test_platform_critical_path import _auth_headers

MID = str(uuid.uuid4())
NOW = datetime(2026, 9, 30, tzinfo=timezone.utc)


def user(role="supervisor", uid="sup-1", name="D Iyer"):
    return {"user_id": uid, "employee_id": "S1", "full_name": name, "role": role, "jurisdiction": "State HQ"}


def row(**kw):
    base = {"merge_id": MID, "case_id": "c-1", "primary_suspect_id": "Alpha", "duplicate_suspect_id": "Alpha K", "reason": "same phone",
            "status": "pending_approval", "created_by": "Rahul Verma", "created_by_id": "inv-1", "created_at": NOW}
    return {**base, **kw}


@pytest.fixture
def env(monkeypatch):
    state = {"row": row(), "reverse": False, "graph_exists": True, "updates": []}
    cur = MagicMock()
    cur.execute.side_effect = lambda sql, *a: (state["updates"].append(sql) if sql.lstrip().startswith("UPDATE") else None) or setattr(cur, "_sql", sql)
    cur.fetchone.side_effect = lambda: (state["row"] if cur._sql.lstrip().startswith("SELECT") else {**state["row"], "status": "approved", "decided_by": "D Iyer"})
    monkeypatch.setattr(ma, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    session = MagicMock()
    def run(q, **kw):
        res = MagicMock()
        res.single.return_value = {"reverse": state["reverse"]} if state["graph_exists"] else None
        return res
    session.run.side_effect = run
    driver = MagicMock(); driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(ma, "_neo4j", driver)
    monkeypatch.setattr(ma, "log_action", MagicMock())
    state["session"], state["cur"] = session, cur
    return state


def approve(u=None, note=None):
    return asyncio.run(ma.approve(MID, ma.OptionalNote(note=note), current_user=u or user()))


def test_approval_marks_approved_and_writes_one_alias_edge(env):
    out = approve(note="same handset")
    assert out["status"] == "approved"
    writes = [str(c) for c in env["session"].run.call_args_list if "MERGE" in str(c)]
    assert len(writes) == 1 and "ALIAS_OF" in writes[0] and "ON CREATE SET" in writes[0]       # reversible, never overwrites an existing edge
    assert ma.log_action.call_args.kwargs["action"] == "approve_merge"


def test_a_proposer_cannot_decide_their_own_proposal_by_id_even_with_the_right_role(env):
    with pytest.raises(HTTPException) as err:
        approve(user(uid="inv-1", name="Someone Else"))               # same id as the proposer, different display name
    assert err.value.status_code == 403
    assert not any("MERGE" in str(c) for c in env["session"].run.call_args_list)
    assert not env["updates"]
    assert ma.log_action.call_args.kwargs["action"] == "denied_self_approval"


def test_legacy_rows_without_an_id_fall_back_to_the_name():
    legacy = row(created_by_id=None, created_by="D Iyer")
    assert ma._is_proposer(legacy, user(uid="anything", name="D Iyer"))
    assert not ma._is_proposer(legacy, user(uid="anything", name="Other Person"))
    assert not ma._is_proposer(row(), user(uid="sup-9"))


@pytest.mark.parametrize("status", ["approved", "rejected", "reverted"])
def test_a_decided_proposal_cannot_be_decided_again(env, status):
    env["row"] = row(status=status)
    with pytest.raises(HTTPException) as err:
        approve()
    assert err.value.status_code == 409 and not env["updates"]


def test_an_alias_loop_is_refused_before_anything_is_written(env):
    env["reverse"] = True
    with pytest.raises(HTTPException) as err:
        approve()
    assert err.value.status_code == 409 and "loop" in err.value.detail
    assert not any("MERGE" in str(c) for c in env["session"].run.call_args_list) and not env["updates"]


def test_a_missing_suspect_is_refused(env):
    env["graph_exists"] = False
    with pytest.raises(HTTPException) as err:
        approve()
    assert err.value.status_code == 409 and not env["updates"]


def test_rejection_and_revert_need_a_reason():
    for bad in ("", "  ", "ab", None):
        with pytest.raises(ValidationError):
            ma.RequiredNote(note=bad)
    assert ma.RequiredNote(note="  Different DOB  ").note == "Different DOB"


def test_revert_only_applies_to_an_approved_merge(env):
    with pytest.raises(HTTPException) as err:
        asyncio.run(ma.revert(MID, ma.RequiredNote(note="mistake"), current_user=user()))
    assert err.value.status_code == 409


def test_malformed_ids_are_a_404():
    with pytest.raises(HTTPException) as err:
        asyncio.run(ma.approve("not-a-uuid", ma.OptionalNote(), current_user=user()))
    assert err.value.status_code == 404


def test_queue_rejects_an_unknown_status():
    with pytest.raises(HTTPException) as err:
        asyncio.run(ma.list_queue(status="bogus", limit=10, current_user=user()))
    assert err.value.status_code == 422


def test_roles_are_enforced_over_http():
    client = TestClient(__import__("main").app)
    body = {"note": "reason here"}
    for role in ("investigator", "analyst"):
        assert client.get("/api/v1/merge-requests", headers=_auth_headers(role)).status_code == 403
    for role in ("investigator", "analyst", "admin"):                      # admin oversees the queue but does not decide
        for action in ("approve", "reject", "revert"):
            assert client.post(f"/api/v1/merge-requests/{MID}/{action}", json=body, headers=_auth_headers(role)).status_code == 403, (role, action)
    assert client.get("/api/v1/merge-requests").status_code in (401, 403)
    assert client.post(f"/api/v1/merge-requests/{MID}/approve", json={}).status_code in (401, 403)
    assert client.post(f"/api/v1/merge-requests/{MID}/reject", json={"note": "x"}, headers=_auth_headers("supervisor")).status_code == 422     # reason too short
    assert client.post("/api/v1/merge-requests/not-a-uuid/approve", json={}, headers=_auth_headers("supervisor")).status_code == 404
    assert client.get("/api/v1/merge-requests/mine", headers=_auth_headers("admin")).status_code == 403
