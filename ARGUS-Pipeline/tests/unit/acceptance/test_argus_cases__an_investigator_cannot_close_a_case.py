"""ARGUS-CASES: An investigator cannot close a case"""


def test_an_investigator_cannot_close_a_case():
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
