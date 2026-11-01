"""ARGUS-PLANNING: Analysts and admins cannot change deadlines or the diary"""


def test_analysts_and_admins_cannot_change_deadlines_or_t():
    from fastapi.testclient import TestClient
    from main import app
    from tests.unit.test_platform_critical_path import _auth_headers
    case = "11111111-1111-1111-1111-111111111111"
    for role in ("analyst", "admin"):
        h = _auth_headers(role=role)
        assert TestClient(app).post(f"/api/v1/cases/{case}/deadlines", headers=h, json={"kind": "notice", "title": "x", "due_on": "2026-10-10"}).status_code in (403, 404), role
        assert TestClient(app).post(f"/api/v1/cases/{case}/diary", headers=h, json={"entry_date": "2026-10-01", "content": "x"}).status_code in (403, 404), role
