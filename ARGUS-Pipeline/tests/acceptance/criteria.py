"""Acceptance criteria for ARGUS, as tickets, each bound to an executable check.

The SDLC agent suite's TestingAgent writes one test per criterion; `CHECKS` supplies the body for each. A criterion with no check
here becomes a deliberately failing test, so a requirement nobody verified shows up as missing coverage instead of silently passing.
"""

from __future__ import annotations

# criterion text -> test body (indented source of one test function body; module imports are added by the author)
CHECKS: dict[str, str] = {
    # ---- accounts
    "An administrator cannot deactivate their own account": """
import user_admin_api as ua
from fastapi import HTTPException
actor = {"user_id": "a1", "role": "admin"}
target = {"user_id": "a1", "role": "admin", "jurisdiction": "National", "active": True, "employee_id": "ADM1", "full_name": "Admin One"}
try:
    ua.check_user_change(actor, target, ua.UserPatch(active=False), other_active_admins=2)
    raise AssertionError("self-deactivation was allowed")
except HTTPException as e:
    assert e.status_code in (400, 403, 409, 422)
""",
    "The last active administrator cannot be demoted": """
import user_admin_api as ua
from fastapi import HTTPException
actor = {"user_id": "a2", "role": "admin"}
target = {"user_id": "a1", "role": "admin", "jurisdiction": "National", "active": True, "employee_id": "ADM1", "full_name": "Admin One"}
try:
    ua.check_user_change(actor, target, ua.UserPatch(role="analyst"), other_active_admins=0)
    raise AssertionError("the last admin was demoted")
except HTTPException as e:
    assert e.status_code in (400, 403, 409, 422)
""",
    "An investigator account must have a jurisdiction": """
import user_admin_api as ua
from fastapi import HTTPException
actor = {"user_id": "a2", "role": "admin"}
target = {"user_id": "u9", "role": "analyst", "jurisdiction": "", "active": True, "employee_id": "ANL9", "full_name": "An Analyst"}
try:
    ua.check_user_change(actor, target, ua.UserPatch(role="investigator"), other_active_admins=2)
    raise AssertionError("an unscoped investigator was created")
except HTTPException as e:
    assert e.status_code in (400, 422)
""",
    "Published demo passwords and weak passwords are rejected": """
import account_policy as ap
for weak in ("demo123", "password123", "short1A!", "aaaaaaaaaaaaaaaa"):
    assert ap.password_problems(weak, "ARGUS-ADM-1", "Argus Admin", {"demo123", "password123"}), weak
""",
    "Generated temporary passwords satisfy the password policy": """
import account_policy as ap
for _ in range(25):
    pw = ap.generate_password()
    assert ap.password_problems(pw, "ARGUS-ADM-1", "Argus Admin", set()) == [], pw
""",
    # ---- case lifecycle
    "An investigator cannot close a case": """
from datetime import date
import case_lifecycle_api as cl
from fastapi import HTTPException
user = {"user_id": "u1", "employee_id": "INV1", "full_name": "Rahul Verma", "role": "investigator", "jurisdiction": "Central District"}
case = {"case_id": "c1", "status": "open", "priority": "normal", "due_date": None, "assigned_to_id": None, "assigned_to": None, "jurisdiction": "Central District"}
try:
    cl.plan_changes(user, case, cl.CasePatch(status="closed", reason="done"), date(2026, 10, 1), None)
    raise AssertionError("an investigator closed a case")
except HTTPException as e:
    assert e.status_code in (400, 403)
""",
    "Closing a case requires a reason": """
from datetime import date
import case_lifecycle_api as cl
from fastapi import HTTPException
sup = {"user_id": "s1", "employee_id": "SUP1", "full_name": "D. Iyer", "role": "supervisor", "jurisdiction": "State HQ"}
case = {"case_id": "c1", "status": "open", "priority": "normal", "due_date": None, "assigned_to_id": None, "assigned_to": None, "jurisdiction": "Central District"}
try:
    cl.plan_changes(sup, case, cl.CasePatch(status="closed"), date(2026, 10, 1), None)
    raise AssertionError("closed without a reason")
except HTTPException as e:
    assert e.status_code in (400, 422)
""",
    "A supervisor closing a case with a reason is recorded as a timeline event": """
from datetime import date
import case_lifecycle_api as cl
sup = {"user_id": "s1", "employee_id": "SUP1", "full_name": "D. Iyer", "role": "supervisor", "jurisdiction": "State HQ"}
case = {"case_id": "c1", "status": "open", "priority": "normal", "due_date": None, "assigned_to_id": None, "assigned_to": None, "jurisdiction": "Central District"}
updates, events = cl.plan_changes(sup, case, cl.CasePatch(status="closed", reason="All accused charged"), date(2026, 10, 1), None)
assert updates.get("status") == "closed"
assert any(kind == "status_changed" for kind, _ in events)
""",
    # ---- alerts
    "A broad alert rule raises at most ten individual alerts": """
import rules_engine
shown, held = rules_engine.cap_matches([{"k": i} for i in range(50)])
assert len(shown) == 10 and held == 40
""",
    # ---- reports
    "A report that changes by a single byte no longer verifies": """
import report_signing as rs
data = b"%PDF-1.4 report body " * 50
sha = rs.sha256_hex(data)
sig = rs.sign("exp-1", "case-1", sha, "2026-10-01T10:00:00Z")
assert rs.verify(sig, "exp-1", "case-1", sha, "2026-10-01T10:00:00Z")
tampered = bytearray(data); tampered[10] ^= 1
assert not rs.verify(sig, "exp-1", "case-1", rs.sha256_hex(bytes(tampered)), "2026-10-01T10:00:00Z")
""",
    "A forged or reused signature is rejected": """
import report_signing as rs
sha = rs.sha256_hex(b"x")
sig = rs.sign("exp-1", "case-1", sha, "t")
assert not rs.verify("0" * 64, "exp-1", "case-1", sha, "t")
assert not rs.verify(sig, "exp-2", "case-1", sha, "t")
assert not rs.verify("", "exp-1", "case-1", sha, "t")
""",
    # ---- geography
    "Hotspots are grouped by exact place with their offence types": """
import datetime, geo_risk
rows = [
    {"lat": 28.6139, "lon": 77.2090, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 1), "offense_categories": ["STALKING"], "geocode_level": "station"},
    {"lat": 28.61392, "lon": 77.20904, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 5), "offense_categories": ["STALKING", "HARASSMENT"], "geocode_level": "station"},
]
out = geo_risk.hotspot_points(rows, "WOMEN_SAFETY")
assert len(out["places"]) == 1 and out["places"][0]["count"] == 2 and out["places"][0]["types"][0]["type"] == "STALKING"
""",
    "A district-centre location is marked approximate": """
import geo_risk
rows = [{"lat": 28.5, "lon": 77.3, "station": None, "jurisdiction": "East", "filed_on": None, "offense_categories": ["ASSAULT"], "geocode_level": "district"}]
place = geo_risk.hotspot_points(rows)["places"][0]
assert place["precision"] == "district" and "approximate" in place["precision_note"]
""",
    "A place with one FIR is not a high hotspot beside a busy place": """
import geo_risk
assert geo_risk.tier_for(1, [9, 1, 1, 1]) == "low"
assert geo_risk.tier_for(1, [5, 1, 1, 1, 1, 1, 1, 1]) == "low"   # many single-FIR places: the top-15% cut falls on 1, which must still not be "high"
assert geo_risk.tier_for(1, [1, 1, 1]) == "high"                  # but when every place has one FIR there is nothing to separate
assert geo_risk.tier_for(9, [9, 5, 1, 1, 1, 1]) == "high"
""",
    "A FIR without section numbers still gets an offence type": """
import geo_store
assert geo_store.categories_for({"network": "narcotics"}, []) == ["NARCOTICS"]
assert geo_store.categories_for({"network": "narcotics"}, ["STALKING"]) == ["STALKING"]
""",
    # ---- deadlines and diary
    "A deadline moved later needs a reason, and one moved earlier does not": """
from datetime import date, timedelta
import case_planning_api as cp
from fastapi import HTTPException
today = date(2026, 10, 3)
cur = {"status": "pending", "due_on": today + timedelta(days=5)}
assert cp.check_deadline_patch(cur, cp.DeadlinePatch(due_on=today + timedelta(days=2)), today)
try:
    cp.check_deadline_patch(cur, cp.DeadlinePatch(due_on=today + timedelta(days=9)), today)
    raise AssertionError("moved later without a reason")
except HTTPException as e:
    assert e.status_code == 422
""",
    "Reminders go out 7, 3 and 1 day before, on the day, and when overdue": """
import case_planning_api as cp
assert [cp.reminder_state(d) for d in (7, 3, 1, 0, -1)] == ["d7", "d3", "d1", "today", "overdue"]
assert all(cp.reminder_state(d) is None for d in (2, 4, 5, 6, 8, 30))
""",
    "A diary entry cannot be dated in the future": """
from datetime import date, timedelta
import case_planning_api as cp
from fastapi import HTTPException
today = date(2026, 10, 3)
cp.check_diary_date(today, today)
try:
    cp.check_diary_date(today + timedelta(days=1), today)
    raise AssertionError("future-dated entry accepted")
except HTTPException as e:
    assert e.status_code == 422
""",
    "Analysts and admins cannot change deadlines or the diary": """
from fastapi.testclient import TestClient
from main import app
from tests.unit.test_platform_critical_path import _auth_headers
case = "11111111-1111-1111-1111-111111111111"
for role in ("analyst", "admin"):
    h = _auth_headers(role=role)
    assert TestClient(app).post(f"/api/v1/cases/{case}/deadlines", headers=h, json={"kind": "notice", "title": "x", "due_on": "2026-10-10"}).status_code in (403, 404), role
    assert TestClient(app).post(f"/api/v1/cases/{case}/diary", headers=h, json={"entry_date": "2026-10-01", "content": "x"}).status_code in (403, 404), role
""",
    "An investigator who opens a case is assigned to it": """
import asyncio, datetime
import platform_api as pa
class Cur:
    def __init__(self, row): self.row, self.calls = row, []
    def execute(self, sql, params=None): self.calls.append(params)
    def fetchone(self): return self.row
    def __enter__(self): return self
    def __exit__(self, *a): return False
user = {"user_id": "u-inv", "full_name": "Rahul Verma", "role": "investigator", "jurisdiction": "Central District"}
row = {"case_id": "aaaaaaaa-0000-0000-0000-000000000001", "title": "T", "fir_number": "F", "jurisdiction": "Central District", "status": "open", "is_sensitive": False,
       "sensitivity_reason": None, "category": None, "opened_at": datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)}
cur = Cur(row)
pa.get_cursor = lambda **kw: cur
pa.log_action = lambda *a, **k: None
pa.case_events.record = lambda *a, **k: None
asyncio.run(pa.create_case(pa.CaseCreateRequest(title="T", fir_number="F", jurisdiction="Central District"), current_user=user))
assert cur.calls[0][-2:] == ("u-inv", "Rahul Verma")
""",
    # ---- administration and audit
    "An investigator is refused the audit-log search": """
from fastapi.testclient import TestClient
from main import app
from tests.unit.test_platform_critical_path import _auth_headers
for role in ("investigator", "analyst", "supervisor"):
    assert TestClient(app).get("/api/v1/admin/audit/search", headers=_auth_headers(role=role)).status_code == 403, role
""",
    "Audit CSV export neutralises spreadsheet formulas": """
import admin_reports_api as ar
out = ar.to_csv([{"user": "=cmd|' /C calc'!A0", "action": "x"}, {"user": "+1", "action": "y"}])
assert "'=cmd" in out.replace('"', "") and "'+1" in out.replace('"', "")
""",
    "Audit search treats percent and underscore as plain text": """
import admin_reports_api as ar
_, params = ar.build_audit_filter(q="50%_off")
assert params[0] == "%50\\\\%\\\\_off%"
""",
}

# ticket key -> (title, criteria)
TICKETS: dict[str, tuple[str, list[str]]] = {
    "ARGUS-USERS": ("Account management is safe", [
        "An administrator cannot deactivate their own account",
        "The last active administrator cannot be demoted",
        "An investigator account must have a jurisdiction",
        "Published demo passwords and weak passwords are rejected",
        "Generated temporary passwords satisfy the password policy"]),
    "ARGUS-CASES": ("Case lifecycle rules are enforced", [
        "An investigator cannot close a case",
        "Closing a case requires a reason",
        "A supervisor closing a case with a reason is recorded as a timeline event"]),
    "ARGUS-ALERTS": ("Alert rules cannot flood the inbox", ["A broad alert rule raises at most ten individual alerts"]),
    "ARGUS-REPORTS": ("Exported reports are tamper-evident", [
        "A report that changes by a single byte no longer verifies",
        "A forged or reused signature is rejected"]),
    "ARGUS-GEO": ("Geographic risk shows exact places", [
        "Hotspots are grouped by exact place with their offence types",
        "A district-centre location is marked approximate",
        "A place with one FIR is not a high hotspot beside a busy place",
        "A FIR without section numbers still gets an offence type"]),
    "ARGUS-PLANNING": ("Deadlines and the case diary are dependable", [
        "A deadline moved later needs a reason, and one moved earlier does not",
        "Reminders go out 7, 3 and 1 day before, on the day, and when overdue",
        "A diary entry cannot be dated in the future",
        "Analysts and admins cannot change deadlines or the diary",
        "An investigator who opens a case is assigned to it"]),
    "ARGUS-ADMIN": ("Audit tools are admin-only and safe", [
        "An investigator is refused the audit-log search",
        "Audit CSV export neutralises spreadsheet formulas",
        "Audit search treats percent and underscore as plain text"]),
    # Deliberate gaps, to prove the suite refuses to pass what nobody verified:
    "ARGUS-GAP-1": ("A ticket with no acceptance criteria", []),
    "ARGUS-GAP-2": ("A requirement nobody wrote a check for", ["Officers can recover a lost authenticator without an administrator"]),
}
