"""Suspect merge proposals: validated, jurisdiction-scoped, private, and proposal-only (no graph change)."""

import asyncio
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import platform_api as pa
from tests.unit.test_platform_critical_path import _auth_headers

CASE = "dddddddd-0000-0000-0000-000000000009"


def user(role="investigator", jurisdiction="Central District", name="Rahul Verma"):
    return {"user_id": f"id-{name}", "full_name": name, "role": role, "jurisdiction": jurisdiction}


@pytest.fixture
def env(monkeypatch):
    state = {"found": 2, "in_scope": True, "pending": None, "case_jurisdiction": "Central District"}
    session = MagicMock()
    session.run.side_effect = lambda q, **kw: MagicMock(single=MagicMock(return_value={"n": state["found"]}))
    driver = MagicMock(); driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(pa, "_neo4j", driver)
    monkeypatch.setattr(pa, "node_in_scope", lambda s, node, scope: state["in_scope"])
    monkeypatch.setattr(pa, "log_action", MagicMock())
    monkeypatch.setattr(pa.case_events, "record", MagicMock())
    monkeypatch.setattr(pa, "_fetch_case_detail", lambda cid: {"case_id": cid, "jurisdiction": state["case_jurisdiction"]})
    cur = MagicMock()
    cur.fetchone.side_effect = lambda: state["pending"] if cur.execute.call_args.args[0].lstrip().startswith("SELECT 1") else {
        "merge_id": "m-1", "status": "pending_approval", "approved_at": None, "created_by": "Rahul Verma"}
    cur.fetchall.return_value = []
    monkeypatch.setattr(pa, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    return state, session, cur


def req(**kw):
    return pa.MergeRequest(**{"primary_suspect_id": "Ramesh Kumar", "duplicate_suspect_id": "Ramesh Kumaar", "reason": "Same phone and photo", **kw})


def test_proposal_is_recorded_as_pending_and_never_touches_the_graph(env):
    _, session, cur = env
    out = asyncio.run(pa.propose_merge(CASE, req(), current_user=user()))
    assert out.model_dump() == {"merge_id": "m-1", "status": "pending_approval", "merged_at": None, "created_by": "Rahul Verma"}
    assert pa.log_action.call_args.kwargs["action"] == "propose_merge"
    queries = " ".join(str(c) for c in session.run.call_args_list)
    assert "MERGE" not in queries and "ALIAS_OF" not in queries and "DELETE" not in queries      # read-only against Neo4j


def test_merging_a_suspect_with_itself_is_refused(env):
    with pytest.raises(HTTPException) as err:
        asyncio.run(pa.propose_merge(CASE, req(duplicate_suspect_id="  Ramesh Kumar "), current_user=user()))
    assert err.value.status_code == 422


@pytest.mark.parametrize("bad", [{"reason": ""}, {"reason": "x" * 501}, {"reason": "   "}, {"primary_suspect_id": ""}, {"duplicate_suspect_id": " "}])
def test_request_validation(bad):
    with pytest.raises(ValidationError):
        req(**bad)


def test_unknown_and_out_of_jurisdiction_suspects_are_indistinguishable(env):
    state, _, _ = env
    state["found"] = 1                                                    # one of the two does not exist
    with pytest.raises(HTTPException) as unknown:
        asyncio.run(pa.propose_merge(CASE, req(), current_user=user()))
    state["found"], state["in_scope"] = 2, False                          # both exist, but outside the officer's jurisdiction
    with pytest.raises(HTTPException) as outside:
        asyncio.run(pa.propose_merge(CASE, req(), current_user=user()))
    assert (unknown.value.status_code, unknown.value.detail) == (outside.value.status_code, outside.value.detail) == (404, "Unknown suspect.")


def test_unscoped_supervisor_is_not_limited_by_jurisdiction(env, monkeypatch):
    seen = []
    monkeypatch.setattr(pa, "node_in_scope", lambda s, node, scope: seen.append(scope) or (scope is None))
    assert asyncio.run(pa.propose_merge(CASE, req(), current_user=user("supervisor", "State HQ"))).status == "pending_approval"
    assert seen == [None, None]


def test_case_in_another_jurisdiction_is_forbidden(env):
    state, _, cur = env
    state["case_jurisdiction"] = "West Range"
    with pytest.raises(HTTPException) as err:
        asyncio.run(pa.propose_merge(CASE, req(), current_user=user()))
    assert err.value.status_code == 403
    assert not any("INSERT" in str(c) for c in cur.execute.call_args_list)


def test_duplicate_pending_proposal_in_either_order_conflicts(env):
    state, _, cur = env
    state["pending"] = {"?column?": 1}
    with pytest.raises(HTTPException) as err:
        asyncio.run(pa.propose_merge(CASE, req(primary_suspect_id="Ramesh Kumaar", duplicate_suspect_id="Ramesh Kumar"), current_user=user()))
    assert err.value.status_code == 409
    assert not any("INSERT" in str(c) for c in cur.execute.call_args_list)


def test_reasons_are_private_to_their_author_except_for_supervisors(env):
    _, _, cur = env
    asyncio.run(pa.list_merge_proposals(CASE, current_user=user(name="Rahul Verma")))
    sql, params = cur.execute.call_args.args
    assert "created_by_id = %s" in sql and params == (CASE, "id-Rahul Verma", "Rahul Verma")
    asyncio.run(pa.list_merge_proposals(CASE, current_user=user("supervisor", name="D. Iyer")))
    sql, params = cur.execute.call_args.args
    assert "created_by" not in sql and params == (CASE,)


def test_roles_are_enforced_over_http(env):
    client = TestClient(__import__("main").app)
    body = {"primary_suspect_id": "A", "duplicate_suspect_id": "B", "reason": "r"}
    assert client.post(f"/api/v1/cases/{CASE}/merge", json=body, headers=_auth_headers("admin")).status_code == 403
    assert client.post(f"/api/v1/cases/{CASE}/merge", json=body).status_code in (401, 403)
    assert client.post(f"/api/v1/cases/{CASE}/merge", json={**body, "reason": "x" * 501}, headers=_auth_headers("analyst")).status_code == 422
    assert client.post(f"/api/v1/cases/{CASE}/merge", json=body, headers=_auth_headers("analyst")).status_code == 200


def test_schema_has_the_table_its_constraints_and_row_level_security():
    import db
    assert "CREATE TABLE IF NOT EXISTS merge_requests" in db.SCHEMA
    assert "CHECK (primary_suspect_id <> duplicate_suspect_id)" in db.SCHEMA and "REFERENCES cases(case_id)" in db.SCHEMA
    sql = db._rls_sql()
    assert "ALTER TABLE merge_requests FORCE ROW LEVEL SECURITY" in sql and "merge_requests_scope" in sql
