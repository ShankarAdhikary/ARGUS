"""ARGUS-PLANNING: Reminders go out 7, 3 and 1 day before, on the day, and when overdue"""


def test_reminders_go_out_7_3_and_1_day_before_on_the_day():
    import case_planning_api as cp
    assert [cp.reminder_state(d) for d in (7, 3, 1, 0, -1)] == ["d7", "d3", "d1", "today", "overdue"]
    assert all(cp.reminder_state(d) is None for d in (2, 4, 5, 6, 8, 30))
