"""ARGUS-PLANNING: A deadline moved later needs a reason, and one moved earlier does not"""


def test_a_deadline_moved_later_needs_a_reason_and_one_mo():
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
