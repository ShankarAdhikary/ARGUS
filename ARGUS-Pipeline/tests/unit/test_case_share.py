"""Case share links (QR): short-lived, case-bound, read-only tickets that never authenticate anyone."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import auth_security
import platform_api as pa
from config import JWT_ALGORITHM, JWT_SECRET
from tests.unit.test_platform_critical_path import _auth_headers

CASE = "dddddddd-0000-0000-0000-000000000042"
OTHER = "dddddddd-0000-0000-0000-000000000043"


def user(role="investigator", jurisdiction="Central District"):
    scope = "State HQ" if role in {"admin", "supervisor", "analyst"} and jurisdiction == "Central District" else jurisdiction
    return {"user_id": "u-1", "employee_id": "INV001", "full_name": "Rahul Verma", "role": role, "jurisdiction": scope}


@pytest.fixture
def env(monkeypatch):
    state = {"sensitive": False, "case_jurisdiction": "Central District"}
    monkeypatch.setattr(pa, "_fetch_case_detail", lambda cid: {"case_id": cid, "jurisdiction": state["case_jurisdiction"], "is_sensitive": state["sensitive"]})
    monkeypatch.setattr(pa, "log_action", MagicMock())
    return state


def actions():
    return [c.kwargs["action"] for c in pa.log_action.call_args_list]


def share(**kw):
    return asyncio.run(pa.create_case_share(CASE, pa.CaseShareRequest(**kw), current_user=user()))


def token_of(result):
    return result["share_url"].split("?share=")[1]


# ---- creating a link -------------------------------------------------------

def test_link_carries_the_case_id_and_a_token_but_no_case_data(env, monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "https://argus.example.in/")
    out = share()
    assert out["share_url"].startswith(f"https://argus.example.in/cases/{CASE}?share=") and out["scope"] == "read"
    assert "title" not in out["share_url"] and actions() == ["create_case_share"]


def test_token_is_short_lived_read_only_and_bound_to_the_case(env):
    claims = jwt.decode(token_of(share()), JWT_SECRET, algorithms=[JWT_ALGORITHM])
    assert (claims["purpose"], claims["scope"], claims["case_id"], claims["sub"]) == ("case_share", "read", CASE, "u-1")
    assert claims["exp"] - claims["iat"] == 60 * 60                                  # one hour by default
    assert share()["share_url"] != share()["share_url"]                                # every link is unique (jti)


def test_expiry_is_reported(env):
    out = share()
    assert datetime.fromisoformat(out["token_expires_at"]) > datetime.now(timezone.utc) + timedelta(minutes=59)


def test_sensitive_cases_need_a_justification_and_it_is_audited(env):
    env["sensitive"] = True
    with pytest.raises(HTTPException) as err:
        share()
    assert err.value.status_code == 428 and actions() == ["denied_sensitive_case_share"]
    with pytest.raises(HTTPException):
        share(justification="   ")
    share(justification="Briefing for the DCP")
    assert pa.log_action.call_args.kwargs["justification"] == "Briefing for the DCP"


def test_cannot_share_a_case_in_another_jurisdiction(env):
    env["case_jurisdiction"] = "West Range"
    with pytest.raises(HTTPException) as err:
        share()
    assert err.value.status_code == 403 and "create_case_share" not in actions()


# ---- redeeming a link ------------------------------------------------------

def check(token, case=CASE):
    return asyncio.run(pa.check_case_share(case, token=token, current_user=user("analyst")))


def test_valid_ticket_reports_provenance_and_is_audited(env):
    out = check(token_of(share()))
    assert out["valid"] and out["shared_by"] == "Rahul Verma" and out["scope"] == "read"
    assert actions()[-1] == "open_case_share"


def test_valid_ticket_cannot_reveal_provenance_to_another_district(env):
    ticket = token_of(share())
    env["case_jurisdiction"] = "West Range"
    with pytest.raises(HTTPException) as err:
        asyncio.run(pa.check_case_share(CASE, token=ticket, current_user=user()))
    assert err.value.status_code == 403
    assert "open_case_share" not in actions()


def expired_token():
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    return jwt.encode({"sub": "u-1", "purpose": "case_share", "case_id": CASE, "scope": "read", "shared_by": "X", "iat": past - timedelta(hours=1), "exp": past},
                      JWT_SECRET, algorithm=JWT_ALGORITHM)


@pytest.mark.parametrize("make", [
    lambda: expired_token(),                                                                         # expired
    lambda: "not-a-token",                                                                           # garbage
    lambda: jwt.encode({"sub": "u-1", "purpose": "case_share", "case_id": CASE, "scope": "read", "iat": datetime.now(timezone.utc),
                        "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, "wrong-secret-wrong-secret-0123456789", algorithm=JWT_ALGORITHM),   # forged
    lambda: auth_security.create_access_token(user()),                                              # an ordinary session token is not a ticket
    lambda: jwt.encode({"sub": "u-1", "purpose": "case_share", "case_id": CASE, "scope": "write", "iat": datetime.now(timezone.utc),
                        "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, JWT_SECRET, algorithm=JWT_ALGORITHM),                           # not read-only
])
def test_bad_tickets_are_all_refused_identically(env, make):
    with pytest.raises(HTTPException) as err:
        check(make())
    assert (err.value.status_code, err.value.detail) == (410, auth_security.SHARE_GONE)
    assert actions()[-1] == "case_share_rejected"


def test_ticket_for_one_case_does_not_open_another(env):
    with pytest.raises(HTTPException) as err:
        check(token_of(share()), case=OTHER)
    assert err.value.status_code == 410


# ---- a ticket never authenticates ------------------------------------------

def test_ticket_cannot_be_used_as_a_session_token(env):
    client = TestClient(__import__("main").app)
    ticket = token_of(share())
    r = client.get("/api/v1/cases", headers={"Authorization": f"Bearer {ticket}"})
    assert r.status_code == 401
    r = client.get(f"/api/v1/cases/{CASE}/share/check", params={"token": ticket})            # and opening the link needs a real sign-in
    assert r.status_code in (401, 403)
    assert client.post(f"/api/v1/cases/{CASE}/qr").status_code in (401, 403)
    assert client.get(f"/api/v1/cases/{CASE}/share/check", params={"token": ticket}, headers=_auth_headers("analyst")).status_code == 200
