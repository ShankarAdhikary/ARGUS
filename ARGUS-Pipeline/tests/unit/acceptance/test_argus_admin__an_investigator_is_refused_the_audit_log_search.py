"""ARGUS-ADMIN: An investigator is refused the audit-log search"""


def test_an_investigator_is_refused_the_audit_log_search():
    from fastapi.testclient import TestClient
    from main import app
    from tests.unit.test_platform_critical_path import _auth_headers
    for role in ("investigator", "analyst", "supervisor"):
        assert TestClient(app).get("/api/v1/admin/audit/search", headers=_auth_headers(role=role)).status_code == 403, role
