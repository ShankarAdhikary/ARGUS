"""Case route boundary checks with real Postgres RLS and two synthetic districts."""

import os
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

if not os.getenv("ARGUS_LIVE_TESTS"):
    pytest.skip("Set ARGUS_LIVE_TESTS=1 for the disposable live stack.", allow_module_level=True)

from auth_security import create_access_token, create_case_share_token
from main import app


def _headers(jurisdiction: str, role: str = "investigator") -> dict:
    user = {"user_id": str(uuid.uuid4()), "employee_id": f"synthetic-{jurisdiction}",
            "full_name": f"Synthetic {jurisdiction} Officer", "role": role, "jurisdiction": jurisdiction}
    return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture(scope="module")
def cases():
    client = TestClient(app)
    central = _headers("Central District")
    harbor = _headers("Harbor Division")
    national = _headers("National", "admin")
    all_cases = client.get("/api/v1/cases", headers=national)
    assert all_cases.status_code == 200
    central_case = next(c for c in all_cases.json() if c["jurisdiction"] == "Central District" and not c["is_sensitive"])
    harbor_case = next(c for c in all_cases.json() if c["jurisdiction"] == "Harbor Division")
    assert client.get(f"/api/v1/cases/{central_case['case_id']}", headers=central).status_code == 200
    assert client.get(f"/api/v1/cases/{harbor_case['case_id']}", headers=harbor,
                      params={"justification": "Synthetic boundary check"}).status_code == 200
    return client, central, harbor, national, central_case, harbor_case


@pytest.mark.parametrize("suffix", ["", "/timeline", "/related", "/deadlines", "/diary", "/merge"])
def test_foreign_case_reads_are_hidden(cases, suffix):
    client, central, harbor, _, own, foreign = cases
    own_response = client.get(f"/api/v1/cases/{own['case_id']}{suffix}", headers=central)
    assert own_response.status_code == 200, (suffix, own_response.text)
    hidden = client.get(f"/api/v1/cases/{foreign['case_id']}{suffix}", headers=central,
                        params={"justification": "Synthetic boundary check"})
    assert hidden.status_code in (403, 404), (suffix, hidden.text)


@pytest.mark.parametrize("method,suffix,body", [
    ("post", "/notes", {"content": "Synthetic boundary probe"}),
    ("post", "/entities", {"entity_type": "person", "entity_value": "Synthetic Person"}),
    ("post", "/qr", {"justification": "Synthetic boundary probe"}),
    ("patch", "", {"priority": "high"}),
    ("post", "/deadlines", {"kind": "other", "title": "Synthetic deadline", "due_on": (date.today() + timedelta(days=7)).isoformat()}),
    ("post", "/diary", {"entry_date": date.today().isoformat(), "content": "Synthetic diary"}),
    ("post", "/merge", {"primary_suspect_id": "Synthetic A", "duplicate_suspect_id": "Synthetic B", "reason": "Synthetic probe"}),
])
def test_foreign_case_writes_are_refused(cases, method, suffix, body):
    client, central, _, _, _, foreign = cases
    response = getattr(client, method)(f"/api/v1/cases/{foreign['case_id']}{suffix}", headers=central,
                                       params={"justification": "Synthetic boundary check"}, json=body)
    assert response.status_code in (403, 404), (method, suffix, response.text)


def test_foreign_share_ticket_does_not_reveal_provenance(cases):
    client, central, _, _, _, foreign = cases
    issuer = {"user_id": str(uuid.uuid4()), "employee_id": "synthetic-issuer",
              "full_name": "Synthetic Issuer", "role": "supervisor", "jurisdiction": "Harbor Division"}
    token, _ = create_case_share_token(issuer, foreign["case_id"], 30)
    response = client.get(f"/api/v1/cases/{foreign['case_id']}/share/check", headers=central, params={"token": token})
    assert response.status_code in (403, 404), response.text
    assert "Synthetic Issuer" not in response.text


@pytest.mark.parametrize("role", ["admin", "supervisor", "analyst"])
def test_district_assigned_privileged_roles_are_still_scoped(cases, role):
    client, _, _, _, own, foreign = cases
    headers = _headers("Central District", role)
    assert client.get(f"/api/v1/cases/{own['case_id']}", headers=headers).status_code == 200
    denied = client.get(f"/api/v1/cases/{foreign['case_id']}", headers=headers,
                        params={"justification": "Synthetic boundary check"})
    assert denied.status_code in (403, 404), denied.text
    search = client.get("/api/v1/search/firs", params={"q": "Police"}, headers=headers)
    assert search.status_code == 200
    assert all(row.get("jurisdiction") == "Central District" for row in search.json().get("results", []))


def test_foreign_case_cannot_feed_watchlist_or_deadline_edit(cases):
    client, central, _, _, own, foreign = cases
    watchlist = client.post("/api/v1/watchlists", headers=central,
                            json={"name": f"Synthetic boundary {uuid.uuid4()}"})
    assert watchlist.status_code == 200, watchlist.text
    list_id = watchlist.json()["watchlist_id"]
    denied = client.post(f"/api/v1/watchlists/{list_id}/items/from-case/{foreign['case_id']}",
                         headers=central, params={"justification": "Synthetic boundary check"})
    assert denied.status_code in (403, 404), denied.text
    own_deadline = client.post(f"/api/v1/cases/{own['case_id']}/deadlines", headers=central,
                               json={"kind": "other", "title": "Synthetic deadline scope", "due_on":
                                     (date.today() + timedelta(days=7)).isoformat()})
    assert own_deadline.status_code == 201, own_deadline.text
    deadline_id = own_deadline.json()["deadline_id"]
    denied = client.patch(f"/api/v1/cases/{foreign['case_id']}/deadlines/{deadline_id}",
                          headers=central, json={"status": "done", "reason": "Synthetic boundary check"})
    assert denied.status_code in (403, 404), denied.text


def test_officer_directory_and_new_upload_routes_keep_district_scope(cases):
    client, central, _, _, own, foreign = cases
    central_supervisor = _headers("Central District", "supervisor")
    directory = client.get("/api/v1/officers", headers=central_supervisor)
    assert directory.status_code == 200, directory.text
    if not directory.json().get("managed_externally"):
        assert all(row["jurisdiction"] == "Central District" for row in directory.json()["officers"])
    assert client.get("/api/v1/officers", headers=central_supervisor,
                      params={"case_id": foreign["case_id"]}).status_code in (403, 404)

    scan = client.post("/api/v1/ingest/ocr", headers=central,
                       data={"case_id": foreign["case_id"]}, files={"file": ("synthetic.png", b"not-a-real-scan", "image/png")})
    assert scan.status_code in (403, 404), scan.text
    csv = b"Caller,Receiver,Timestamp\n9876543210,9123456789,2026-12-28\n"
    imported = client.post("/api/v1/import/cdr", headers=central_supervisor,
                           data={"case_id": own["case_id"]}, files={"file": ("synthetic.csv", csv, "text/csv")})
    assert imported.status_code == 403, imported.text


def test_district_supervisor_cannot_read_foreign_case_access_log(cases):
    client, _, _, _, own, foreign = cases
    supervisor = _headers("Central District", "supervisor")
    own_log = client.get(f"/api/v1/cases/{own['case_id']}/access-log", headers=supervisor)
    assert own_log.status_code == 200, own_log.text
    denied = client.get(f"/api/v1/cases/{foreign['case_id']}/access-log", headers=supervisor)
    assert denied.status_code in (403, 404), denied.text


@pytest.mark.parametrize("path", ["/api/v1/analytics/centrality", "/api/v1/analytics/communities",
                                  "/api/v1/analytics/risk-forecast?jurisdiction=Harbor%20Division"])
def test_graph_wide_analytics_require_state_scope(cases, path):
    client, central, _, _, _, _ = cases
    response = client.get(path, headers=central)
    assert response.status_code == 403, response.text


def test_district_admin_cannot_open_global_administration(cases):
    client, _, _, _, _, _ = cases
    district_admin = _headers("Central District", "admin")
    for path in ("/api/v1/audit", "/api/v1/admin/users", "/api/v1/admin/audit/search"):
        denied = client.get(path, headers=district_admin)
        assert denied.status_code == 403, (path, denied.text)


def test_foreign_ingestion_job_is_hidden(cases):
    import json
    from main import redis_client

    client, central, harbor, _, _, _ = cases
    job_id = str(uuid.uuid4())
    key = f"argus:jobs:{job_id}"
    redis_client.set(key, json.dumps({"job_id": job_id, "status": "failed", "jurisdiction": "Harbor Division",
                                      "filename": "synthetic_foreign_fir.json"}), ex=120)
    try:
        denied = client.get(f"/api/v1/jobs/{job_id}", headers=central)
        assert denied.status_code == 404, denied.text
        assert client.get(f"/api/v1/jobs/{job_id}", headers=harbor).status_code == 200
        retry = client.post(f"/api/v1/jobs/{job_id}/retry", headers=_headers("Central District", "supervisor"))
        assert retry.status_code == 404, retry.text
    finally:
        redis_client.delete(key)


@pytest.mark.parametrize("path", ["/api/v1/accounts/link", "/api/v1/accounts/unlink"])
def test_district_supervisor_cannot_change_graph_wide_account_links(cases, path):
    client, _, _, _, _, _ = cases
    response = client.post(path, headers=_headers("Central District", "supervisor"),
                           json={"account_id": "SYNTHETIC-ACCOUNT", "suspect_id": "Synthetic Person"})
    assert response.status_code == 403, response.text


def test_district_supervisor_merge_queue_is_scoped(cases):
    client, _, _, _, _, _ = cases
    response = client.get("/api/v1/merge-requests", params={"status": "all"},
                          headers=_headers("Central District", "supervisor"))
    assert response.status_code == 200, response.text
    assert all(row["case_jurisdiction"] == "Central District" for row in response.json())


def test_dashboard_counts_are_limited_to_district(cases):
    client, _, harbor, national, _, _ = cases
    scoped = client.get("/api/v1/dashboard/summary", headers=harbor)
    full = client.get("/api/v1/dashboard/summary", headers=national)
    assert scoped.status_code == full.status_code == 200
    own, all_data = scoped.json(), full.json()
    assert 0 < own["firs"] < all_data["firs"]
    assert all(0 <= own[key] <= all_data[key] for key in own)


def test_district_user_cannot_bulk_ingest_global_record_ids(cases):
    client, central, _, _, _, _ = cases
    response = client.post("/api/v1/ingest", headers=central,
                           files={"file": ("synthetic_fir.json", b"[]", "application/json")})
    assert response.status_code == 403, response.text
