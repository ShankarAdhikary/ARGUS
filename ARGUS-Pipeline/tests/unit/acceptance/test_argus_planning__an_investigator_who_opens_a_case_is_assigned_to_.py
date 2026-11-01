"""ARGUS-PLANNING: An investigator who opens a case is assigned to it"""


def test_an_investigator_who_opens_a_case_is_assigned_to_():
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
