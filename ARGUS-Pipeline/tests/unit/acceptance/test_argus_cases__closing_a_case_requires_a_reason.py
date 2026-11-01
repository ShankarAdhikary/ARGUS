"""ARGUS-CASES: Closing a case requires a reason"""


def test_closing_a_case_requires_a_reason():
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
