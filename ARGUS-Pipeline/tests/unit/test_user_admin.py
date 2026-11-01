"""User management: the rules, session revocation, and the sign-in behaviour they drive."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import account_policy
import revocation
import user_admin_api as ua
from tests.unit.test_platform_critical_path import _auth_headers, _make_cursor_ctx

@pytest.fixture(autouse=True)
def no_audit_writes(monkeypatch):
    monkeypatch.setattr("platform_api.log_action", MagicMock())
    monkeypatch.setattr("audit.log_action", MagicMock())


ADMIN = {"user_id": "u-admin", "employee_id": "ADM1", "full_name": "Admin One", "role": "admin", "jurisdiction": "National"}


def row(**kw):
    return {"user_id": "u-target", "employee_id": "INV1", "full_name": "Rahul Verma", "role": "investigator", "jurisdiction": "Central District", "active": True, **kw}


def change(target=None, others=1, actor=None, **fields):
    return ua.check_user_change(actor or ADMIN, target or row(), ua.UserPatch(**fields), others)


def refused(code, **kw):
    with pytest.raises(HTTPException) as err:
        change(**kw)
    assert err.value.status_code == code, err.value.detail
    return err.value.detail


# ---- the rules ---------------------------------------------------------------------------------------------------------

def test_role_jurisdiction_and_active_changes_are_applied():
    assert change(role="supervisor") == {"role": "supervisor"}
    assert change(jurisdiction=" West Range ") == {"jurisdiction": "West Range"}
    assert change(active=False) == {"active": False}
    assert change(email=" Rahul@Example.COM ", phone="+91 98765-43210") == {"email": "rahul@example.com", "phone": "+919876543210"}


def test_nothing_to_change_and_no_ops_are_reported():
    refused(422)
    refused(409, role="investigator")
    refused(409, active=True)


def test_an_investigator_must_keep_a_jurisdiction():
    assert "jurisdiction" in refused(422, jurisdiction="  ")
    assert "jurisdiction" in refused(422, target=row(role="admin", jurisdiction=""), role="investigator")
    assert change(target=row(role="analyst", jurisdiction="X"), jurisdiction="")["jurisdiction"] == ""        # cross-jurisdiction roles do not need one


def test_you_cannot_demote_or_deactivate_yourself():
    me = row(user_id="u-admin", role="admin", employee_id="ADM1")
    assert "own" in refused(409, target=me, role="supervisor")
    assert "own" in refused(409, target=me, active=False)
    assert change(target=me, full_name="Admin Renamed")["full_name"] == "Admin Renamed"               # other self-edits are fine


def test_the_last_active_administrator_is_protected():
    last = row(user_id="u-other-admin", role="admin")
    assert "last active administrator" in refused(409, target=last, others=0, role="supervisor")
    assert "last active administrator" in refused(409, target=last, others=0, active=False)
    assert change(target=last, others=1, active=False) == {"active": False}                           # another admin exists
    assert change(target=row(user_id="x", role="admin", active=False), others=0, role="supervisor")     # an already-inactive admin does not count


def test_bad_contact_details_are_refused():
    for bad in ("not-an-email", "a@b", "x y@z.com"):
        refused(422, email=bad)
    for bad in ("12345", "abc", "+1234567890123456"):
        refused(422, phone=bad)
    assert change(target=row(email="a@b.co", phone="+911234567"), email="", phone="") == {"email": None, "phone": None}      # blank clears


def test_email_and_phone_normalisation():
    assert account_policy.normalise_email("  A.B@Ex.COM ") == "a.b@ex.com" and account_policy.normalise_email("") is None
    assert account_policy.normalise_phone("(+91) 98765 43210") == "+919876543210" and account_policy.normalise_phone(None) is None


def test_public_view_never_contains_secrets():
    full = row(password_hash="HASH", salt="SALT", mfa_secret="SECRET", mfa_recovery=["x"], mfa_enabled=True, email="a@b.co")
    out = ua.public(full)
    assert "HASH" not in str(out) and "SALT" not in str(out) and "SECRET" not in str(out) and "mfa_recovery" not in out and out["mfa_enabled"] is True


# ---- revocation -------------------------------------------------------------------------------------------------------

def test_revocation_marks_and_checks_by_issue_time(monkeypatch):
    store = {}
    client = MagicMock()
    client.set.side_effect = lambda k, v, ex=None: store.__setitem__(k, str(v).encode())
    client.get.side_effect = lambda k: store.get(k)
    monkeypatch.setattr(revocation, "_client", client)
    assert not revocation.is_revoked("u1", 1000)
    assert revocation.revoke_user("u1", now=2000)
    assert revocation.is_revoked("u1", 1999) and revocation.is_revoked("u1", 2000)          # issued before (or at) the marker: ended
    assert not revocation.is_revoked("u1", 2001)                                              # signed in afterwards: fine
    assert not revocation.is_revoked("someone-else", 1500)
    assert client.set.call_args.kwargs["ex"] > 60                                              # the marker expires with the longest token


def test_revocation_fails_open_when_redis_is_down(monkeypatch):
    broken = MagicMock(); broken.get.side_effect = ConnectionError("down"); broken.set.side_effect = ConnectionError("down")
    monkeypatch.setattr(revocation, "_client", broken)
    assert revocation.is_revoked("u1", 1) is False
    assert revocation.revoke_user("u1") is False                                              # the caller learns the sessions may not have ended


def test_a_revoked_session_token_is_rejected_over_http(monkeypatch):
    monkeypatch.setattr(revocation, "is_revoked", lambda uid, iat: True)
    client = TestClient(__import__("main").app)
    r = client.get("/api/v1/cases", headers=_auth_headers("admin"))
    assert r.status_code == 401 and "ended" in r.json()["detail"]


# ---- sign-in behaviour ------------------------------------------------------------------------------------------------

def _login(monkeypatch, **userfields):
    import platform_api as pa
    user = {"user_id": "00000000-0000-0000-0000-000000000009", "employee_id": "T9", "full_name": "Tess Nine", "role": "investigator", "jurisdiction": "Central",
            "password_hash": "h", "salt": "s", "mfa_enabled": False, "mfa_secret": None, "mfa_last_step": None, "mfa_recovery": [], "active": True, "must_change_password": False, **userfields}
    ctx, _ = _make_cursor_ctx(single_row=user)
    monkeypatch.setattr(pa, "get_cursor", lambda **kw: ctx)
    monkeypatch.setattr(pa, "verify_password", lambda pw, ph, s: pw == "right")
    return TestClient(__import__("main").app)


def test_an_inactive_account_is_refused_only_after_the_password_is_right(monkeypatch):
    client = _login(monkeypatch, active=False)
    wrong = client.post("/api/v1/auth/login", json={"employee_id": "T9", "password": "wrong"})
    right = client.post("/api/v1/auth/login", json={"employee_id": "T9", "password": "right"})
    assert wrong.status_code == 401 and "Invalid" in wrong.json()["detail"]                    # a guesser learns nothing about the account
    assert right.status_code == 403 and "disabled" in right.json()["detail"] and "access_token" not in right.text


def test_a_temporary_password_only_leads_to_a_password_change(monkeypatch):
    client = _login(monkeypatch, must_change_password=True)
    r = client.post("/api/v1/auth/login", json={"employee_id": "T9", "password": "right"})
    assert r.status_code == 200 and r.json()["password_change_required"] is True and "access_token" not in r.json() and r.json()["change_token"]


def test_the_change_token_cannot_be_used_as_a_session_or_mfa_token(monkeypatch):
    client = _login(monkeypatch, must_change_password=True)
    token = client.post("/api/v1/auth/login", json={"employee_id": "T9", "password": "right"}).json()["change_token"]
    assert client.get("/api/v1/cases", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post("/api/v1/auth/mfa/verify", json={"mfa_token": token, "code": "123456"}).status_code == 401


def test_forced_change_enforces_policy_and_is_single_use(monkeypatch):
    client = _login(monkeypatch, must_change_password=True)
    token = client.post("/api/v1/auth/login", json={"employee_id": "T9", "password": "right"}).json()["change_token"]
    weak = client.post("/api/v1/auth/password/change-required", json={"change_token": token, "new_password": "short"})
    assert weak.status_code == 422 and "at least" in weak.json()["detail"]
    same = client.post("/api/v1/auth/password/change-required", json={"change_token": token, "new_password": "right"})
    assert same.status_code == 422
    done_client = _login(monkeypatch, must_change_password=False)                              # after a successful change the flag is cleared
    assert done_client.post("/api/v1/auth/password/change-required", json={"change_token": token, "new_password": "Tr1cky-Horse-Staple!"}).status_code == 409


def test_own_password_change_needs_the_current_password(monkeypatch):
    client = _login(monkeypatch)
    h = _auth_headers("investigator")
    assert client.post("/api/v1/auth/password", json={"current_password": "wrong", "new_password": "Tr1cky-Horse-Staple!"}, headers=h).status_code in (403, 404)
    assert client.post("/api/v1/auth/password", json={"current_password": "x", "new_password": "y"}).status_code in (401, 403)


# ---- HTTP: administrators only ----------------------------------------------------------------------------------------

def test_user_management_is_admin_only_over_http():
    client = TestClient(__import__("main").app)
    body = {"employee_id": "NEW-0001", "full_name": "New Person", "role": "analyst"}
    for role in ("investigator", "analyst", "supervisor"):
        h = _auth_headers(role)
        assert client.get("/api/v1/admin/users", headers=h).status_code == 403, role
        assert client.post("/api/v1/admin/users", json=body, headers=h).status_code == 403, role
        assert client.patch("/api/v1/admin/users/INV1", json={"active": False}, headers=h).status_code == 403, role
        assert client.post("/api/v1/admin/users/INV1/reset-password", headers=h).status_code == 403, role
        assert client.post("/api/v1/admin/users/INV1/unlock", headers=h).status_code == 403, role
    assert client.get("/api/v1/admin/users").status_code in (401, 403)
    h = _auth_headers("admin")
    assert client.post("/api/v1/admin/users", json={**body, "role": "overlord"}, headers=h).status_code == 422
    assert client.post("/api/v1/admin/users", json={**body, "employee_id": "ab"}, headers=h).status_code == 422
    assert client.get("/api/v1/admin/users?limit=0", headers=h).status_code == 422
