"""scripts/bootstrap_admin.py: the pieces that decide whether an account may be created."""

import importlib.util
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bootstrap_admin", ROOT / "scripts" / "bootstrap_admin.py")
ba = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ba)

BANNED = {"password123", "demo123"}


def problems(pw, eid="NCRB-ADM-0001", name="Anil Kumar"):
    return ba.password_problems(pw, eid, name, BANNED)


def test_a_strong_password_passes():
    assert problems("Tr1cky-Horse-Staple!") == []


@pytest.mark.parametrize("weak,fragment", [
    ("Short1!", "at least 14"),
    ("alllowercaseletters", "three of"),
    ("password123", "published demo"),
    ("Demo123", "published demo"),
    ("Contains-NCRB-ADM-0001-id1!", "employee ID"),
    ("Hello-anil-Is-Here-1!", "name"),
    ("aaaaaaaaaaaaaaA1!aaa", "repetitive"),
])
def test_weak_passwords_are_refused_with_a_reason(weak, fragment):
    assert any(fragment in p for p in problems(weak)), problems(weak)


def test_demo_passwords_are_refused_case_insensitively():
    assert any("demo password" in p for p in ba.password_problems("PASSWORD123", "x-1234", "Zed Zed", BANNED))


def test_generated_passwords_are_long_varied_unique_and_always_acceptable():
    seen = set()
    for _ in range(200):
        pw = ba.generate_password()
        assert len(pw) == 20 and ba.password_problems(pw, "NCRB-ADM-0001", "Anil Kumar", BANNED) == [], pw
        assert all(re.search(p, pw) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
        seen.add(pw)
    assert len(seen) == 200


@pytest.mark.parametrize("eid,name", [("ab", "Anil Kumar"), ("bad id", "Anil Kumar"), ("-lead", "Anil Kumar"), ("x" * 65, "Anil Kumar"), ("ok-1234", "A"), ("ok-1234", " ")])
def test_bad_identities_are_refused(eid, name):
    with pytest.raises(ba.BootstrapError):
        ba.validate_identity(eid, name, set())


def test_demo_ids_are_refused_in_any_case():
    for demo in ("admin@demo.com", "ADMIN@DEMO.COM", "INV001", "inv001"):
        with pytest.raises(ba.BootstrapError, match="demo account"):
            ba.validate_identity(demo, "Anil Kumar", {"admin@demo.com", "INV001"})
    ba.validate_identity("NCRB-ADM-0001", "Anil Kumar", {"admin@demo.com", "INV001"})


def test_production_refuses_a_role_that_is_not_mfa_required_but_dev_only_warns():
    with pytest.raises(ba.BootstrapError, match="MFA_REQUIRED_ROLES"):
        ba.check_environment("admin", dev_mode=False, sso_enabled=False, mfa_roles=["supervisor"])
    assert ba.check_environment("admin", dev_mode=False, sso_enabled=False, mfa_roles=["admin"]) == []
    assert len(ba.check_environment("admin", dev_mode=True, sso_enabled=False, mfa_roles=[])) == 1


def test_it_refuses_while_single_sign_on_is_on():
    with pytest.raises(ba.BootstrapError, match="Keycloak"):
        ba.check_environment("admin", dev_mode=True, sso_enabled=True, mfa_roles=["admin"])


def cursor(rows_by_query):
    cur = MagicMock()
    cur.execute.side_effect = lambda sql, *a: setattr(cur, "_sql", sql)
    cur.fetchone.side_effect = lambda: rows_by_query.get("one", {}).get(("lower" if "lower(employee_id)" in cur._sql else "x"))
    cur.fetchall.side_effect = lambda: rows_by_query.get("admins", [])
    return cur


def test_duplicate_employee_ids_are_refused():
    cur = cursor({"one": {"lower": {"?": 1}}})
    with pytest.raises(ba.BootstrapError, match="already exists"):
        ba.check_existing(cur, "NCRB-ADM-0001", "admin", False)


def test_a_second_admin_needs_an_explicit_flag():
    cur = cursor({"admins": [{"employee_id": "NCRB-ADM-0001"}]})
    with pytest.raises(ba.BootstrapError, match="--allow-additional"):
        ba.check_existing(cur, "NCRB-ADM-0002", "admin", False)
    ba.check_existing(cur, "NCRB-ADM-0002", "admin", True)
    ba.check_existing(cur, "NCRB-INV-0001", "investigator", False)            # other roles are never limited by existing admins


def test_the_account_is_stored_hashed_never_in_clear():
    cur = MagicMock()
    cur.fetchone.return_value = {"user_id": "u-1"}
    uid = ba.create_account(cur, employee_id="NCRB-ADM-0001", name=" Anil Kumar ", role="admin", jurisdiction="National",
                            password="Tr1cky-Horse-Staple!", password_hasher=lambda p: ("HASH", "SALT"))
    sql, params = cur.execute.call_args.args
    assert uid == "u-1" and params == ("NCRB-ADM-0001", "HASH", "SALT", "Anil Kumar", "admin", "National")
    assert "Tr1cky" not in str(cur.execute.call_args)


def test_non_admin_roles_must_name_a_jurisdiction():
    with pytest.raises(SystemExit):
        ba.parse_args(["--employee-id", "NCRB-INV-1", "--name", "R Verma", "--role", "investigator"])
    assert ba.parse_args(["--employee-id", "NCRB-ADM-1", "--name", "A Kumar"]).jurisdiction == "National"
    assert ba.parse_args(["--employee-id", "NCRB-INV-1", "--name", "R Verma", "--role", "investigator", "--jurisdiction", "Central District"]).jurisdiction == "Central District"
