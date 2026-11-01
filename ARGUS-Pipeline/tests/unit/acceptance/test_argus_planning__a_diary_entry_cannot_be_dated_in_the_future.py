"""ARGUS-PLANNING: A diary entry cannot be dated in the future"""


def test_a_diary_entry_cannot_be_dated_in_the_future():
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
