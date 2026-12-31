"""Face biometrics: every action is audit-logged and every search is jurisdiction-scoped.

The FaceIndex tests use the real module with real FAISS (conftest stubs both, so real_libs swaps them in); the endpoint tests
use a small fake index and the suite's stubs for DeepFace / OpenCV.
"""

import importlib.util
import zipfile
import io
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import platform_api as pa
from tests.unit.real_libs import real_libs
from tests.unit.test_platform_critical_path import _auth_headers

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# The real FaceIndex
# ---------------------------------------------------------------------------

@pytest.fixture
def real_index(tmp_path):
    with real_libs(scipy=False, faiss=True):
        import numpy as np

        spec = importlib.util.spec_from_file_location("real_face_index", ROOT / "face_index.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        unit = lambda i: np.eye(8, dtype=np.float32)[i]                 # orthogonal unit vectors: similarity 1.0 only with themselves
        yield module.FaceIndex(8, str(tmp_path / "faces")), unit, module


def test_scoped_search_only_sees_the_callers_jurisdiction(real_index):
    idx, unit, _ = real_index
    idx.add(unit(0), {"hash_id": "a", "name": "Central Person", "fir_id": "F1", "jurisdiction": "Central District"})
    idx.add(unit(1), {"hash_id": "b", "name": "West Person", "fir_id": "F2", "jurisdiction": "West Range"})
    idx.add(unit(2), {"hash_id": "c", "name": "Legacy Person", "fir_id": "F3"})                 # enrolled before jurisdictions existed
    assert idx.search(unit(1))[1]["name"] == "West Person"                                     # unscoped: best face overall
    assert idx.search(unit(1), scope="Central District") is None or idx.search(unit(1), scope="Central District")[0] < 0.5
    hit = idx.search(unit(0), scope="Central District")
    assert hit and hit[1]["name"] == "Central Person" and hit[0] > 0.99
    assert idx.search(unit(2), scope="Central District") is None or idx.search(unit(2), scope="Central District")[0] < 0.5   # legacy = Unassigned
    assert idx.search(unit(2))[1]["name"] == "Legacy Person"                                   # ...but unscoped roles still see it
    assert idx.search(unit(2), scope="Unassigned")[1]["name"] == "Legacy Person"


def test_scoped_search_looks_past_closer_out_of_scope_faces(real_index):
    idx, unit, _ = real_index
    import numpy as np

    for i in range(4):                                                      # four out-of-scope faces all nearer the probe than the in-scope one
        idx.add(unit(0) * 0.99 + unit(i + 1) * 0.01 * (i + 1), {"hash_id": f"w{i}", "name": f"W{i}", "fir_id": "F", "jurisdiction": "West Range"})
    idx.add(unit(0) * 0.6 + unit(6) * 0.8, {"hash_id": "c", "name": "Central Person", "fir_id": "F", "jurisdiction": "Central District"})
    probe = unit(0)
    assert idx.search(probe)[1]["name"].startswith("W")                     # top-1 overall is out of scope
    hit = idx.search(probe, scope="Central District")
    assert hit and hit[1]["name"] == "Central Person"                       # a naive "top-1 then filter" would have returned nothing


def test_backfill_dry_run_apply_and_remove_where(real_index):
    idx, unit, _ = real_index
    idx.add(unit(0), {"hash_id": "a", "name": "A", "fir_id": "F-CENTRAL"})
    idx.add(unit(1), {"hash_id": "b", "name": "B", "fir_id": "N/A"})
    idx.add(unit(2), {"hash_id": "c", "name": "C", "fir_id": "F-WEST", "jurisdiction": "West Range"})
    resolve = lambda meta: {"F-CENTRAL": "Central District"}.get(meta["fir_id"])
    dry = idx.backfill_jurisdiction(resolve, apply=False)
    assert dry == {"already": 1, "resolved": 1, "unassigned": 1, "by_jurisdiction": {"Central District": 1, "Unassigned": 1}}
    assert "jurisdiction" not in idx._registry[0]                            # dry run wrote nothing
    idx.backfill_jurisdiction(resolve, apply=True)
    assert [m["jurisdiction"] for m in idx._registry] == ["Central District", "Unassigned", "West Range"]
    assert idx.backfill_jurisdiction(resolve)["resolved"] == 0               # idempotent
    assert idx.search(unit(0), scope="Central District")[1]["name"] == "A"
    assert idx.remove_where(lambda m: m["name"] == "B") == 1 and idx.ntotal == 2


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

class FakeFaces:
    """Stands in for FaceIndex: a registry list, scope-aware search, add() recording what was stamped on each face."""
    def __init__(self):
        self.registry = []
        self.ntotal = 0

    def add(self, embedding, meta):
        self.registry.append(meta)
        self.ntotal += 1

    def search(self, embedding, scope=None):
        for meta in self.registry:
            if scope is None or meta.get("jurisdiction", "Unassigned") == scope:
                return 0.91, meta
        return None


@pytest.fixture
def api(monkeypatch, tmp_path):
    import main

    monkeypatch.chdir(tmp_path)                                  # unified-enroll / zip write scratch files relative to the cwd
    (tmp_path / "uploads").mkdir()
    faces = FakeFaces()
    monkeypatch.setattr(main, "face_index", faces)
    monkeypatch.setattr(main, "_represent", lambda img: [{"embedding": [0.1] * 512}])
    # The suite stubs numpy/cv2/faiss as near-empty modules; these endpoints only pass images and vectors through them.
    for name in ("np", "cv2", "faiss"):
        monkeypatch.setattr(main, name, MagicMock())
    monkeypatch.setattr(main, "log_action", MagicMock())
    monkeypatch.setattr(main, "_authorize_case", MagicMock())
    return TestClient(main.app), faces, main


def hunt(client, role, **form):
    return client.post("/api/v1/biometric/hunt", data=form, files={"file": ("p.jpg", b"\xff\xd8\xffFACEBYTES", "image/jpeg")}, headers=_auth_headers(role))


def enroll(client, role, name="Ramesh Kumar"):
    return client.post("/api/v1/biometric/enroll", data={"name": name}, files={"file": ("p.jpg", b"\xff\xd8\xffFACEBYTES", "image/jpeg")}, headers=_auth_headers(role))


def test_enroll_stamps_jurisdiction_and_audits(api):
    client, faces, main = api
    assert enroll(client, "investigator").json()["status"] == "success"      # test tokens carry jurisdiction "Test"
    assert enroll(client, "admin", name="Admin Enrolled").json()["status"] == "success"
    assert [m["jurisdiction"] for m in faces.registry] == ["Test", "Unassigned"]            # scoped: own; unscoped roles: Unassigned
    entries = [c.kwargs for c in main.log_action.call_args_list]
    assert [e["action"] for e in entries] == ["face_enroll", "face_enroll"]
    assert entries[0]["extra"]["jurisdiction"] == "Test" and len(entries[0]["extra"]["image_sha256"]) == 64 and entries[0]["extra"]["suspect_hash"]
    assert "Ramesh" not in json.dumps(entries)                               # the audit row carries hashes and ids, not the person's name


def test_hunt_is_scoped_and_every_search_is_audited(api):
    client, faces, main = api
    faces.add(None, {"hash_id": "w", "name": "West Person", "fir_id": "F2", "jurisdiction": "West Range"})
    faces.add(None, {"hash_id": "t", "name": "Test Person", "fir_id": "F1", "jurisdiction": "Test"})
    r = hunt(client, "investigator").json()                                  # scoped to "Test": the West Range face must not surface
    assert r["match_found"] is True and r["suspect_data"]["name"] == "Test Person"
    r = hunt(client, "admin").json()                                         # unscoped: nearest overall
    assert r["match_found"] is True and r["suspect_data"]["name"] == "West Person"
    faces.registry.clear(); faces.registry.append({"hash_id": "w", "name": "West Person", "fir_id": "F2", "jurisdiction": "West Range"})
    assert hunt(client, "investigator").json() == {"status": "success", "match_found": False}    # only an out-of-scope face exists: a clean miss
    calls = [c.kwargs for c in main.log_action.call_args_list]
    assert [c["action"] for c in calls] == ["face_hunt"] * 3
    assert calls[0]["extra"] | {"match_found": True} == calls[0]["extra"] and calls[0]["extra"]["jurisdiction_filter"] == "Test"
    assert calls[0]["extra"]["top_name"] == "Test Person" and len(calls[0]["extra"]["probe_sha256"]) == 64
    assert calls[1]["extra"]["jurisdiction_filter"] is None and calls[2]["extra"]["match_found"] is False and calls[2]["extra"]["top_name"] is None


def test_failed_hunt_is_still_audited_and_case_access_is_enforced(api, monkeypatch):
    client, faces, main = api
    monkeypatch.setattr(main, "_represent", MagicMock(side_effect=RuntimeError("no face detected")))
    r = hunt(client, "investigator")
    assert r.status_code == 503 and r.json()["detail"] == "Face search failed. No match result is available."
    failed = main.log_action.call_args.kwargs
    assert failed["action"] == "face_hunt" and failed["extra"]["error"] is True and failed["extra"]["match_found"] is False
    monkeypatch.setattr(main, "_represent", lambda img: [{"embedding": [0.1] * 512}])
    hunt(client, "investigator", case_id="C-1", justification="witness lead")
    main._authorize_case.assert_called_once()
    assert main.log_action.call_args.kwargs["resource"] == "case:C-1" and main.log_action.call_args.kwargs["justification"] == "witness lead"
    from fastapi import HTTPException
    main._authorize_case.side_effect = HTTPException(status_code=428, detail="sensitive case: justification required")
    assert hunt(client, "investigator", case_id="C-2").status_code == 428    # not swallowed into a 200 "error" body


def test_unreadable_face_image_is_rejected(api, monkeypatch):
    client, _, main = api
    main.cv2.imdecode.return_value = None
    assert hunt(client, "investigator").status_code == 422


def test_unified_enroll_and_bulk_enrolments_stamp_jurisdiction_and_audit(api):
    client, faces, main = api
    fields = {"fir_id": "FIR-9", "accused": "Ramesh Kumar", "mobile": "9876543210", "aadhaar": "x", "dob": "1990-01-01", "history": "h", "prison": "p"}
    r = client.post("/api/v1/biometric/unified-enroll", data=fields, files={"file": ("f.jpg", b"\xff\xd8\xffIMG", "image/jpeg")}, headers=_auth_headers("investigator"))
    assert r.status_code == 403  # global FIR identifiers must not be written by a district token
    r = client.post("/api/v1/biometric/unified-enroll", data=fields, files={"file": ("f.jpg", b"\xff\xd8\xffIMG", "image/jpeg")}, headers=_auth_headers("admin"))
    assert r.json()["status"] == "success" and faces.registry[-1]["jurisdiction"] == "Unassigned" and faces.registry[-1]["fir_id"] == "FIR-9"
    assert main.log_action.call_args.kwargs["action"] == "unified_enroll" and main.log_action.call_args.kwargs["extra"]["jurisdiction"] == "Unassigned"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a__x.jpg", b"\xff\xd8\xffA")
    r = client.post("/api/v1/biometric/bulk-upload-zip", files={"file": ("p.zip", buf.getvalue(), "application/zip")}, headers=_auth_headers("investigator"))
    assert r.json()["status"] == "success" and faces.registry[-1]["jurisdiction"] == "Test"
    last = main.log_action.call_args.kwargs
    assert last["action"] == "face_bulk_enroll" and last["extra"]["enrolled"] == 1 and len(last["extra"]["zip_sha256"]) == 64


def test_unified_enroll_failure_does_not_report_success(api, monkeypatch):
    client, _, main = api
    monkeypatch.setattr(main.face_index, "add", MagicMock(side_effect=RuntimeError("index unavailable")))
    fields = {"fir_id": "FIR-9", "accused": "Ramesh Kumar", "mobile": "9876543210", "aadhaar": "x", "dob": "1990-01-01", "history": "h", "prison": "p"}
    response = client.post("/api/v1/biometric/unified-enroll", data=fields,
                           files={"file": ("f.jpg", b"\xff\xd8\xffIMG", "image/jpeg")}, headers=_auth_headers("admin"))
    assert response.status_code == 503


def test_face_zip_rejects_oversized_archive_and_skips_unsafe_entries(api, monkeypatch):
    client, faces, main = api
    monkeypatch.setattr(main, "MAX_REQUEST_BYTES", 16)
    response = client.post("/api/v1/biometric/bulk-upload-zip",
                           files={"file": ("large.zip", b"x" * 17, "application/zip")},
                           headers=_auth_headers("investigator"))
    assert response.status_code == 413
    monkeypatch.setattr(main, "MAX_REQUEST_BYTES", 1024 * 1024)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("../outside.txt", "ignored")
        zipped.writestr("nested/person.jpg", b"\xff\xd8\xffA")
    response = client.post("/api/v1/biometric/bulk-upload-zip",
                           files={"file": ("faces.zip", archive.getvalue(), "application/zip")},
                           headers=_auth_headers("investigator"))
    assert response.status_code == 200
    assert response.json()["total_indexed"] == 1
    assert response.json()["failed"] == 1
    assert faces.registry[-1]["jurisdiction"] == "Test"


def test_face_image_upload_has_size_limit(api, monkeypatch):
    client, faces, main = api
    monkeypatch.setattr(main, "_FACE_MAX_IMAGE_BYTES", 8)
    response = client.post("/api/v1/biometric/enroll", data={"name": "Person"},
                           files={"file": ("face.jpg", b"x" * 9, "image/jpeg")},
                           headers=_auth_headers("investigator"))
    assert response.status_code == 413
    assert faces.registry == []


def test_unified_enroll_rejects_active_content_extension(api):
    client, faces, _ = api
    fields = {"fir_id": "FIR-10", "accused": "Person", "mobile": "9876543210", "aadhaar": "x",
              "dob": "1990-01-01", "history": "h", "prison": "p"}
    response = client.post("/api/v1/biometric/unified-enroll", data=fields,
                           files={"file": ("face.html", b"<script></script>", "text/html")},
                           headers=_auth_headers("admin"))
    assert response.status_code == 422
    assert faces.registry == []


def test_portal_enroll_rejects_path_outside_enrollment_root(api, tmp_path, monkeypatch):
    client, faces, main = api
    root = tmp_path / "enroll"
    root.mkdir()
    monkeypatch.setattr(main, "_ENROLL_BASE_DIR", root)
    response = client.post("/api/v1/biometric/bulk-portal-enroll",
                           data={"folder_path": "../outside"}, headers=_auth_headers("investigator"))
    assert response.status_code == 400
    assert faces.registry == []


# ---------------------------------------------------------------------------
# Authenticated photo endpoint: filename strictness and containment
# ---------------------------------------------------------------------------

IMG = "8bc906ba-0b4d-49e2-b1be-5f4e89d9a883.jpeg"


class FakeEs:
    """Stands in for the argus-firs index: `records` are (image_filename, jurisdiction); search() applies the real query's filters."""
    def __init__(self, records=(), fail=False):
        self.records, self.fail, self.queries = list(records), fail, []

    def search(self, **kw):
        if self.fail:
            raise RuntimeError("es down")
        self.queries.append(kw)
        must = kw["query"]["bool"]["must"][0]["wildcard"]["Image.keyword"]["value"]
        want = kw["query"]["bool"]["filter"][0]["term"]["jurisdiction.keyword"]
        name = must.rsplit("/", 1)[1]
        return {"hits": {"hits": [{"_id": "x"}] if (name, want) in self.records else []}}


@pytest.fixture
def photo_api(api, monkeypatch):
    client, faces, main = api
    es = FakeEs([(IMG, "Test")])                                     # the test tokens carry jurisdiction "Test"
    monkeypatch.setattr(main, "es_client", es)
    (Path("uploads") / IMG).write_bytes(b"\xff\xd8\xffPIXELS")
    return client, main, es


def test_scoped_officer_sees_a_photo_only_when_a_record_in_their_jurisdiction_points_at_it(photo_api):
    client, main, es = photo_api
    assert client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("investigator")).status_code == 200
    q = es.queries[-1]["query"]["bool"]
    assert q["filter"] == [{"term": {"jurisdiction.keyword": "Test"}}]                      # the officer's own jurisdiction, from the token
    assert q["must"][0]["wildcard"]["Image.keyword"]["value"] == f"*/biometric/image/{IMG}"


def test_another_jurisdictions_photo_looks_exactly_like_a_missing_one(photo_api):
    client, main, es = photo_api
    es.records = [(IMG, "West Range")]                                                      # enrolled by a West Range officer
    other = client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("investigator"))        # investigators are the scoped role
    missing = client.get("/api/v1/biometric/image/00000000-0000-0000-0000-000000000000.jpeg", headers=_auth_headers("investigator"))
    assert other.status_code == missing.status_code == 404 and other.json() == missing.json() == {"detail": "Image not found."}
    main.log_action.assert_not_called()                                                     # no audit entry for a view that never happened


def test_an_orphan_photo_no_record_points_at_is_hidden_from_scoped_officers_but_not_admins(photo_api):
    client, main, es = photo_api
    es.records = []
    assert client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("investigator")).status_code == 404
    assert client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("admin")).status_code == 200


def test_unscoped_roles_never_query_elasticsearch_for_a_photo(photo_api):
    client, main, es = photo_api
    for role in ("admin", "supervisor"):
        assert client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers(role)).status_code == 200
    assert es.queries == []


def test_an_elasticsearch_failure_refuses_scoped_officers_and_does_not_leak(photo_api):
    client, main, es = photo_api
    es.fail = True
    r = client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("investigator"))
    assert r.status_code == 404 and "es down" not in r.text


def test_biometric_image_serves_a_valid_upload_and_audits(photo_api):
    client, main, _ = photo_api
    r = client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("investigator"))
    assert r.status_code == 200 and r.content == b"\xff\xd8\xffPIXELS"
    assert main.log_action.call_args.kwargs["action"] == "view_biometric_image"


@pytest.mark.parametrize("name", [
    "..%2F..%2F..%2Fetc%2Fpasswd", "%2e%2e%2f%2e%2e%2fetc%2fpasswd", f"{IMG}%0A", f"sub%2F{IMG}",
    f"..%5C{IMG}", "passwd", f"{IMG[:-1]}", "8bc906ba-0b4d-49e2-b1be-5f4e89d9a883.jpeg.php",
])
def test_biometric_image_rejects_traversal_and_malformed_names(api, name):
    client, _, main = api
    (Path("uploads") / IMG).write_bytes(b"x")
    r = client.get(f"/api/v1/biometric/image/{name}", headers=_auth_headers("admin"))
    assert r.status_code == 404 and "passwd" not in r.text and "root:" not in r.text      # handler or router 404, never file contents
    main.log_action.assert_not_called()


def test_biometric_image_does_not_follow_a_symlink_out_of_uploads(api, tmp_path):
    client, _, main = api
    secret = tmp_path / "secret.txt"; secret.write_text("top secret")
    (Path("uploads") / IMG).symlink_to(secret)
    r = client.get(f"/api/v1/biometric/image/{IMG}", headers=_auth_headers("admin"))
    assert r.status_code == 404 and b"top secret" not in r.content


def test_biometric_image_requires_authentication(api):
    client, _, _ = api
    assert client.get(f"/api/v1/biometric/image/{IMG}").status_code in (401, 403)
