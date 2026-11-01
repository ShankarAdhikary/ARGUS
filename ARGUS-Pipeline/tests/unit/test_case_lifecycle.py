"""Case management rules: who may change what, enforced server-side."""

import asyncio
from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import case_lifecycle_api as cl
from tests.unit.test_platform_critical_path import _auth_headers

TODAY = date(2026, 10, 1)
CASE_ID = "11111111-1111-1111-1111-111111111111"


def user(role="investigator", uid="u-inv", emp="INV1", name="Rahul Verma", jur="Central District"):
    return {"user_id": uid, "employee_id": emp, "full_name": name, "role": role, "jurisdiction": jur}


def case(**kw):
    return {"case_id": CASE_ID, "status": "open", "priority": "normal", "due_date": None, "assigned_to_id": None, "assigned_to": None, "jurisdiction": "Central District", **kw}


def plan(u, c=None, assignee=None, **fields):
    return cl.plan_changes(u, c or case(), cl.CasePatch(**fields), TODAY, assignee)


def refused(code, u, c=None, assignee=None, **fields):
    with pytest.raises(HTTPException) as err:
        plan(u, c, assignee, **fields)
    assert err.value.status_code == code, err.value.detail
    return err.value.detail


# ---- status -----------------------------------------------------------------------------------------------------------

def test_investigator_moves_a_case_between_open_and_under_review():
    updates, events = plan(user(), status="under_review")
    assert updates["status"] == "under_review" and events == [("status_changed", {"from": "open", "to": "under_review", "reason": None})]
    assert plan(user(), case(status="under_review"), status="open")[0]["status"] == "open"


@pytest.mark.parametrize("current,new", [("open", "closed"), ("under_review", "closed"), ("closed", "open"), ("closed", "under_review")])
def test_only_a_supervisor_can_close_or_reopen(current, new):
    assert "supervisor" in refused(403, user(), case(status=current), status=new, reason="because")


def test_a_supervisor_closes_with_a_reason_and_closed_at_is_set():
    sup = user("supervisor", "u-sup", "SUP1", "D Iyer")
    refused(422, sup, status="closed")
    refused(422, sup, status="closed", reason="ok")                       # too short to be a reason
    updates, events = plan(sup, status="closed", reason="Chargesheet filed")
    assert updates["status"] == "closed" and updates["closed_at"] is not None and events[0][1]["reason"] == "Chargesheet filed"
    reopened, _ = plan(sup, case(status="closed"), status="open", reason="New evidence")
    assert reopened["closed_at"] is None


def test_setting_the_same_status_is_reported_not_silently_accepted():
    refused(409, user(), status="open")


# ---- priority / due date ----------------------------------------------------------------------------------------------

def test_urgent_is_supervisor_only_in_both_directions():
    refused(403, user(), priority="urgent")
    refused(403, user(), case(priority="urgent"), priority="normal")
    assert plan(user("supervisor", "s", "S1", "Sup"), priority="urgent")[0]["priority"] == "urgent"
    assert plan(user(), priority="high")[0]["priority"] == "high"


def test_due_date_can_be_set_cleared_and_is_bounded():
    assert plan(user(), due_date=date(2026, 11, 1))[0]["due_date"] == date(2026, 11, 1)
    cleared, events = plan(user(), case(due_date=date(2026, 11, 1)), due_date=None)
    assert cleared["due_date"] is None and events[0][1] == {"from": "2026-11-01", "to": None}
    refused(422, user(), due_date=date(2100, 1, 1))
    assert plan(user(), due_date=date(2026, 9, 1))                       # a past date is allowed (recording what was agreed)


# ---- assignment -------------------------------------------------------------------------------------------------------

def test_an_investigator_can_claim_for_themselves_only():
    updates, events = plan(user(), assigned_to="INV1")
    assert updates == {"assigned_to_id": "u-inv", "assigned_to": "Rahul Verma"} and events[0][0] == "assigned"
    assert "supervisor" in refused(403, user(), assigned_to="INV2")


def test_a_claimed_case_cannot_be_taken_by_another_investigator_but_can_be_released_by_its_owner():
    taken = case(assigned_to_id="u-other", assigned_to="Rita Sen")
    refused(409, user(), taken, assigned_to="INV1")
    refused(403, user(), taken, assigned_to=None)                       # not yours to release
    mine = case(assigned_to_id="u-inv", assigned_to="Rahul Verma")
    updates, events = plan(user(), mine, assigned_to=None)
    assert updates == {"assigned_to_id": None, "assigned_to": None} and events[0][0] == "unassigned"


def test_a_supervisor_assigns_anyone_valid_and_the_directory_rules_apply():
    sup = user("supervisor", "u-sup", "SUP1", "D Iyer")
    ok = {"user_id": "u-rita", "employee_id": "INV2", "full_name": "Rita Sen", "role": "investigator", "jurisdiction": "Central District", "active": True}
    assert plan(sup, assigned_to="INV2", assignee=ok)[0] == {"assigned_to_id": "u-rita", "assigned_to": "Rita Sen"}
    refused(422, sup, assigned_to="INV2", assignee={**ok, "active": False})
    refused(422, sup, assigned_to="INV2", assignee={**ok, "role": "analyst"})
    refused(422, sup, assigned_to="INV2", assignee={**ok, "jurisdiction": "West Range"})
    assert plan(sup, assigned_to="SUP2", assignee={**ok, "role": "supervisor", "jurisdiction": "State HQ"})        # supervisors are cross-jurisdiction


def test_reassigning_to_the_same_person_is_a_409():
    refused(409, user(), case(assigned_to_id="u-inv"), assigned_to="INV1")


# ---- general ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["analyst", "admin"])
def test_read_only_roles_cannot_change_cases(role):
    refused(403, user(role), status="under_review")


def test_an_empty_patch_and_null_status_are_refused():
    refused(422, user())
    with pytest.raises(HTTPException):
        plan(user(), status=None)


def test_several_fields_produce_one_event_each():
    _, events = plan(user("supervisor", "s", "S1", "Sup"), priority="high", due_date=date(2026, 10, 20), status="under_review")
    assert sorted(e for e, _ in events) == ["due_date_changed", "priority_changed", "status_changed"]


# ---- over HTTP -------------------------------------------------------------------------------------------------------

def test_roles_and_validation_over_http():
    client = TestClient(__import__("main").app)
    url = f"/api/v1/cases/{CASE_ID}"
    assert client.patch(url, json={"status": "closed"}).status_code in (401, 403)
    for role in ("analyst", "admin"):
        assert client.patch(url, json={"status": "under_review"}, headers=_auth_headers(role)).status_code == 403
        assert client.post("/api/v1/cases/bulk", json={"case_ids": [CASE_ID], "changes": {"priority": "high"}}, headers=_auth_headers(role)).status_code == 403
    h = _auth_headers("investigator")
    assert client.patch(url, json={"status": "archived"}, headers=h).status_code == 422
    assert client.patch(url, json={"due_date": "not-a-date"}, headers=h).status_code == 422
    assert client.patch("/api/v1/cases/not-a-uuid", json={"priority": "high"}, headers=h).status_code == 404
    assert client.post("/api/v1/cases/bulk", json={"case_ids": [], "changes": {"priority": "high"}}, headers=h).status_code == 422
    assert client.post("/api/v1/cases/bulk", json={"case_ids": [CASE_ID] * 51, "changes": {"priority": "high"}}, headers=h).status_code in (200, 422)   # de-duplicated only after validation
    assert client.get("/api/v1/officers", headers=h).status_code == 403
    assert client.get("/api/v1/cases?status=bogus", headers=h).status_code == 422


def test_bulk_isolates_failures_and_reports_each_case(monkeypatch):
    sup = user("supervisor", "u-sup", "SUP1", "D Iyer")
    calls = []
    def fake_apply(cur, u, cid, patch):
        calls.append(cid)
        if cid.endswith("2"):
            raise HTTPException(status_code=403, detail="nope")
        if cid.endswith("3"):
            raise RuntimeError("db exploded")
        return {"case": {}, "events": ["priority_changed"]}
    monkeypatch.setattr(cl, "_apply", fake_apply)
    monkeypatch.setattr(cl, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=MagicMock()), __exit__=MagicMock(return_value=False)))
    monkeypatch.setattr(cl, "log_action", MagicMock())
    ids = [f"00000000-0000-0000-0000-00000000000{i}" for i in (1, 2, 3, 1)]               # one duplicate
    out = asyncio.run(cl.bulk_update(cl.BulkRequest(case_ids=ids, changes=cl.CasePatch(priority="high")), current_user=sup))
    assert (out["requested"], out["updated"], out["failed"]) == (3, 1, 2) and len(calls) == 3
    assert [r["ok"] for r in out["results"]] == [True, False, False]
    assert out["results"][1]["status"] == 403 and out["results"][2]["status"] == 500 and "exploded" not in str(out)      # internals are not echoed
    assert cl.log_action.call_args.kwargs["extra"] == {"requested": 3, "updated": 1, "fields": ["priority"]}
