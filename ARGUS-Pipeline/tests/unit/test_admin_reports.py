"""Admin dashboards: audit search filter building, CSV safety, and role gates."""

import pytest
from fastapi.testclient import TestClient

import admin_reports_api as ar
from tests.unit.test_platform_critical_path import _auth_headers


def test_empty_filter_has_no_where():
    assert ar.build_audit_filter() == ("", [])


def test_filters_combine_with_and_and_bind_values():
    where, params = ar.build_audit_filter(user="rahul", role="investigator", actions=["login", "login_failed"], start="2026-09-01")
    assert where.startswith(" WHERE ") and where.count(" AND ") == 3
    assert "action = ANY(%s)" in where
    assert params == ["%rahul%", "investigator", ["login", "login_failed"], "2026-09-01"]


def test_like_wildcards_are_escaped():
    _, params = ar.build_audit_filter(q="50%_off\\")
    assert params[0] == "%50\\%\\_off\\\\%"


def test_free_text_searches_four_columns():
    where, params = ar.build_audit_filter(q="abc")
    assert where.count("ILIKE") == 4 and len(params) == 4


@pytest.mark.parametrize("text", ["=cmd|' /C calc'!A0", "+1", "-1", "@SUM(A1)"])
def test_csv_neutralises_formulas(text):
    out = ar.to_csv([{"user": text, "action": "x"}])
    assert "'" + text in out.replace('"', "")


def test_csv_header_and_plain_values():
    out = ar.to_csv([{"occurred_at": "t", "user": "A", "role": "admin", "action": "login", "resource": "auth", "justification": None, "audit_id": "1", "record_hash": "h"}])
    lines = out.strip().splitlines()
    assert lines[0].split(",")[0] == "occurred_at" and "A,admin,login,auth,,1,h" in lines[1]


def test_bad_timestamp_rejected():
    with pytest.raises(Exception) as e:
        ar._parse_ts("yesterday", "start")
    assert e.value.status_code == 422
    assert ar._parse_ts("2026-09-01T00:00:00Z", "start")


@pytest.mark.parametrize("path", ["/api/v1/admin/audit/search", "/api/v1/admin/audit/export", "/api/v1/admin/login-activity", "/api/v1/admin/access-report", "/api/v1/admin/notification-health"])
@pytest.mark.parametrize("role", ["investigator", "analyst", "supervisor"])
def test_admin_only(path, role):
    from main import app
    r = TestClient(app).get(path, headers=_auth_headers(role=role))
    assert r.status_code == 403


def test_access_log_closed_to_investigators_and_analysts():
    from main import app
    for role in ("investigator", "analyst"):
        r = TestClient(app).get("/api/v1/cases/00000000-0000-0000-0000-000000000001/access-log", headers=_auth_headers(role=role))
        assert r.status_code == 403
