"""Deadlines, the case diary and 'my day': the rules, and who may do what."""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import case_planning_api as cp
from tests.unit.test_platform_critical_path import _auth_headers

TODAY = date(2026, 10, 3)


def test_countdown_states():
    assert cp.countdown(TODAY - timedelta(days=1), TODAY) == {"days_left": -1, "state": "overdue"}
    assert cp.countdown(TODAY, TODAY)["state"] == "today"
    assert cp.countdown(TODAY + timedelta(days=7), TODAY)["state"] == "soon"
    assert cp.countdown(TODAY + timedelta(days=8), TODAY)["state"] == "later"


def test_reminders_fire_only_at_the_agreed_stages():
    assert [cp.reminder_state(d) for d in (-5, -1, 0, 1, 2, 3, 4, 7, 8)] == ["overdue", "overdue", "today", "d1", None, "d3", None, "d7", None]


def test_charge_sheet_presets_are_shortcuts_from_the_start_date():
    out = cp.preset_dates("chargesheet", date(2026, 10, 1))
    assert [p["days"] for p in out] == [60, 90] and out[0]["due_on"] == "2026-11-30" and out[1]["due_on"] == "2026-12-30"
    assert cp.preset_dates("notice", TODAY) == []


def test_deadline_input_limits():
    with pytest.raises(ValidationError):
        cp.DeadlineCreate(kind="notice", title="", due_on=TODAY)
    with pytest.raises(ValidationError):
        cp.DeadlineCreate(kind="made_up", title="x", due_on=TODAY)
    with pytest.raises(HTTPException) as e:
        cp.check_deadline_create(cp.DeadlineCreate(kind="notice", title="x", due_on=date(2040, 1, 1)), TODAY)
    assert e.value.status_code == 422
    cp.check_deadline_create(cp.DeadlineCreate(kind="court_hearing", title="Bail hearing", due_on=TODAY + timedelta(days=10)), TODAY)


def current(**kw):
    return {"status": "pending", "due_on": TODAY + timedelta(days=5), **kw}


def test_marking_done_and_moving_earlier_are_free_but_moving_later_needs_a_reason():
    assert cp.check_deadline_patch(current(), cp.DeadlinePatch(status="done"), TODAY) == {"status": "done"}
    assert cp.check_deadline_patch(current(), cp.DeadlinePatch(due_on=TODAY + timedelta(days=2)), TODAY) == {"due_on": TODAY + timedelta(days=2)}
    with pytest.raises(HTTPException) as e:
        cp.check_deadline_patch(current(), cp.DeadlinePatch(due_on=TODAY + timedelta(days=9)), TODAY)
    assert e.value.status_code == 422
    assert cp.check_deadline_patch(current(), cp.DeadlinePatch(due_on=TODAY + timedelta(days=9), reason="Court adjourned"), TODAY)["due_on"] == TODAY + timedelta(days=9)


def test_reopening_needs_a_reason_and_closed_ones_cannot_be_rescheduled():
    with pytest.raises(HTTPException):
        cp.check_deadline_patch(current(status="done"), cp.DeadlinePatch(status="pending"), TODAY)
    assert cp.check_deadline_patch(current(status="done"), cp.DeadlinePatch(status="pending", reason="Done in error"), TODAY) == {"status": "pending"}
    with pytest.raises(HTTPException) as e:
        cp.check_deadline_patch(current(status="done"), cp.DeadlinePatch(due_on=TODAY + timedelta(days=1)), TODAY)
    assert e.value.status_code == 409


def test_noop_patches_are_refused():
    for patch in (cp.DeadlinePatch(), cp.DeadlinePatch(status="pending")):
        with pytest.raises(HTTPException):
            cp.check_deadline_patch(current(), patch, TODAY)


def test_diary_entries_cannot_be_future_dated_or_empty_or_huge():
    cp.check_diary_date(TODAY, TODAY)
    with pytest.raises(HTTPException):
        cp.check_diary_date(TODAY + timedelta(days=1), TODAY)
    with pytest.raises(HTTPException):
        cp.check_diary_date(date(2020, 1, 1), TODAY)
    with pytest.raises(ValidationError):
        cp.DiaryCreate(entry_date=TODAY, content="")
    with pytest.raises(ValidationError):
        cp.DiaryCreate(entry_date=TODAY, content="x" * (cp.MAX_DIARY_CHARS + 1))


@pytest.mark.parametrize("role", ["analyst", "admin"])
def test_read_only_roles_cannot_add_deadlines_or_diary(role):
    from main import app
    c = TestClient(app)
    case = "11111111-1111-1111-1111-111111111111"
    r = c.post(f"/api/v1/cases/{case}/deadlines", headers=_auth_headers(role=role), json={"kind": "notice", "title": "x", "due_on": "2026-10-10"})
    assert r.status_code in (403, 404)
    r = c.post(f"/api/v1/cases/{case}/diary", headers=_auth_headers(role=role), json={"entry_date": "2026-10-01", "content": "x"})
    assert r.status_code in (403, 404)


def test_bad_case_ids_are_404_not_500():
    from main import app
    r = TestClient(app).get("/api/v1/cases/not-a-uuid/deadlines", headers=_auth_headers(role="investigator"))
    assert r.status_code == 404


class _Cur:
    def __init__(self, row): self.row, self.calls = row, []
    def execute(self, sql, params=None): self.calls.append((sql, params))
    def fetchone(self): return self.row
    def __enter__(self): return self
    def __exit__(self, *a): return False


def _create(monkeypatch, user):
    import asyncio, datetime
    import platform_api as pa
    row = {"case_id": "aaaaaaaa-0000-0000-0000-000000000001", "title": "T", "fir_number": "F", "jurisdiction": user["jurisdiction"], "status": "open", "is_sensitive": False,
           "sensitivity_reason": None, "category": None, "opened_at": datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)}
    cur = _Cur(row)
    monkeypatch.setattr(pa, "get_cursor", lambda **kw: cur)
    monkeypatch.setattr(pa, "log_action", lambda *a, **k: None)
    monkeypatch.setattr(pa.case_events, "record", lambda *a, **k: None)
    asyncio.run(pa.create_case(pa.CaseCreateRequest(title="T", fir_number="F", jurisdiction=user["jurisdiction"]), current_user=user))
    return cur.calls[0][1]


def test_an_investigator_who_opens_a_case_owns_it(monkeypatch):
    params = _create(monkeypatch, {"user_id": "u-inv", "full_name": "Rahul Verma", "role": "investigator", "jurisdiction": "Central District"})
    assert params[-2:] == ("u-inv", "Rahul Verma")


def test_a_supervisor_opening_a_case_leaves_it_unassigned(monkeypatch):
    params = _create(monkeypatch, {"user_id": "u-sup", "full_name": "D. Iyer", "role": "supervisor", "jurisdiction": "State HQ"})
    assert params[-2:] == (None, None)
