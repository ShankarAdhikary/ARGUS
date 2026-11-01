"""ARGUS-CASES: A supervisor closing a case with a reason is recorded as a timeline event"""


def test_a_supervisor_closing_a_case_with_a_reason_is_rec():
    from datetime import date
    import case_lifecycle_api as cl
    sup = {"user_id": "s1", "employee_id": "SUP1", "full_name": "D. Iyer", "role": "supervisor", "jurisdiction": "State HQ"}
    case = {"case_id": "c1", "status": "open", "priority": "normal", "due_date": None, "assigned_to_id": None, "assigned_to": None, "jurisdiction": "Central District"}
    updates, events = cl.plan_changes(sup, case, cl.CasePatch(status="closed", reason="All accused charged"), date(2026, 10, 1), None)
    assert updates.get("status") == "closed"
    assert any(kind == "status_changed" for kind, _ in events)
