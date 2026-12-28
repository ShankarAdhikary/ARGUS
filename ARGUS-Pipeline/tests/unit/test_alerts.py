"""Alerts, rules, preferences and delivery: ownership, validation, and what is (not) sent."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import alerts_api as aa
import delivery
import inbox
import rules_engine as re_
from tests.unit.test_platform_critical_path import _auth_headers


def user(role="investigator", uid="u-1"):
    return {"user_id": uid, "employee_id": "E1", "full_name": "T", "role": role,
            "jurisdiction": "State HQ" if role in {"admin", "supervisor", "analyst"} else "Central District"}


# ---- ownership -----------------------------------------------------------------------------------------------------------

def test_scoped_roles_only_ever_match_their_own_rows():
    cond, params = aa._mine(user("investigator", "u-1"))
    assert cond == "owner_id = %s" and params == ["u-1"]                       # no OR owner_id IS NULL for scoped roles


def test_cross_jurisdiction_roles_also_see_legacy_ownerless_rows():
    for role in ("analyst", "supervisor", "admin"):
        cond, params = aa._mine(user(role, "u-9"), alias="a.")
        assert cond == "(a.owner_id = %s OR a.owner_id IS NULL)" and params == ["u-9"]


def test_endpoints_filter_by_owner_in_sql(monkeypatch):
    cur = MagicMock(); cur.fetchall.return_value = []; cur.fetchone.return_value = {"n": 0, "high": 0}
    monkeypatch.setattr(aa, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    monkeypatch.setattr(aa, "log_action", MagicMock())
    asyncio.run(aa.list_alerts(unread=True, kind=None, limit=10, current_user=user()))
    sql, params = cur.execute.call_args.args
    assert "owner_id = %s" in sql and "read_status = false" in sql and params[0] == "u-1"
    asyncio.run(aa.mark_all_alerts_read(current_user=user()))
    sql, params = cur.execute.call_args.args
    assert "owner_id = %s" in sql and params == ["u-1"]                          # "mark all read" never touches anyone else's alerts
    asyncio.run(aa.list_alert_rules(current_user=user()))
    assert "owner_id = %s" in cur.execute.call_args.args[0]


def test_marking_someone_elses_alert_read_is_a_404(monkeypatch):
    cur = MagicMock(); cur.fetchone.return_value = None
    monkeypatch.setattr(aa, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    with pytest.raises(HTTPException) as err:
        asyncio.run(aa.mark_alert_read("11111111-1111-1111-1111-111111111111", current_user=user()))
    assert err.value.status_code == 404


# ---- rule validation --------------------------------------------------------------------------------------------------

def test_burner_rule_parameters_are_bounded_and_defaulted():
    assert re_.validate_params("burner_phone", {}) == {"min_callers": 10, "window_days": 7, "severity": "normal"}
    assert re_.validate_params("burner_phone", {"min_callers": "12", "window_days": 30, "severity": "high"}) == {"min_callers": 12, "window_days": 30, "severity": "high"}
    for bad in ({"min_callers": 2}, {"min_callers": 1001}, {"window_days": 0}, {"window_days": 366}, {"severity": "urgent"}, {"min_callers": "many"}):
        with pytest.raises((ValueError, TypeError)):
            re_.validate_params("burner_phone", bad)


def test_pattern_rule_parameters():
    assert re_.validate_params("pattern", {"min_confidence": 0.9, "pattern_type": "phone_cluster_hub"})["pattern_type"] == "phone_cluster_hub"
    for bad in ({"min_confidence": 0.4}, {"min_confidence": 1.1}, {"pattern_type": "made_up"}):
        with pytest.raises(ValueError):
            re_.validate_params("pattern", bad)


def test_rule_creation_over_http_validates():
    client = TestClient(__import__("main").app)
    h = _auth_headers("investigator")
    assert client.post("/api/v1/alerts/rules", json={"rule_type": "entity"}, headers=h).status_code == 422                    # nothing to watch
    assert client.post("/api/v1/alerts/rules", json={"rule_type": "burner_phone", "params": {"min_callers": 1}}, headers=h).status_code == 422
    assert client.post("/api/v1/alerts/rules", json={"rule_type": "nonsense"}, headers=h).status_code == 422
    assert client.post("/api/v1/alerts/rules/preview", json={"rule_type": "entity"}, headers=h).status_code == 422
    assert client.get("/api/v1/alerts").status_code in (401, 403)
    assert client.put("/api/v1/notifications/preferences", json={"notify_email": True}, headers=h).status_code == 422


# ---- who gets an email / SMS ------------------------------------------------------------------------------------------

def contact(**kw):
    return {"active": True, "email": "a@b.co", "phone": "+911234567", "notify_email": True, "notify_sms": True, **kw}


def test_channels_need_opt_in_contact_and_a_reason():
    assert inbox.channels_for(contact(), severity="normal") == []                                       # nothing asked for, not urgent
    assert inbox.channels_for(contact(), severity="normal", rule_channels=["email"]) == ["email"]
    assert inbox.channels_for(contact(), severity="high") == ["email", "sms"]                           # high severity reaches every opted-in channel
    assert inbox.channels_for(contact(notify_email=False), severity="high") == ["sms"]                  # not opted in
    assert inbox.channels_for(contact(email=None), severity="high") == ["sms"]                          # no contact on file
    assert inbox.channels_for(contact(active=False), severity="high") == []
    assert inbox.channels_for(contact(), severity="normal", rule_channels=["sms"]) == ["sms"]


def test_alerts_reject_unknown_kinds_and_severities():
    with pytest.raises(ValueError):
        inbox.create_alert(MagicMock(), owner_id="u", kind="bogus", title="t", message="m")
    with pytest.raises(ValueError):
        inbox.create_alert(MagicMock(), owner_id="u", kind="watch", title="t", message="m", severity="critical")


# ---- delivery: privacy, digests, retries --------------------------------------------------------------------------------

def test_messages_never_contain_alert_content():
    subject, body = delivery.digest_text(3, "https://argus.example")
    sms = delivery.sms_text(3)
    for text in (subject, body, sms):
        assert "3" in text and "alert" in text.lower()
    assert "https://argus.example/alerts" in body
    assert delivery.digest_text(1, "x")[0] == "ARGUS: you have 1 new alert" and delivery.sms_text(1) == "ARGUS: 1 new alert. Sign in to view."


def test_the_digest_functions_take_only_a_count():
    import inspect
    assert list(inspect.signature(delivery.digest_text).parameters) == ["n", "base_url"]
    assert list(inspect.signature(delivery.sms_text).parameters) == ["n"]


def test_retry_back_off_doubles_and_is_capped():
    assert [delivery.retry_delay(a).total_seconds() / 60 for a in (1, 2, 3, 4, 5, 9)] == [1, 2, 4, 8, 16, 30]


def _outbox(monkeypatch, rows, user_row, last_sent=None, email_ok=True, sms_ok=True):
    cur = MagicMock()
    state = {"sql": []}
    def execute(sql, params=None):
        state["sql"].append((sql, params)); cur._sql = sql
    cur.execute.side_effect = execute
    def fetchall(): return rows
    def fetchone():
        if "FROM users" in cur._sql: return user_row
        if "max(sent_at)" in cur._sql: return {"last": last_sent}
        return None
    cur.fetchall.side_effect = fetchall; cur.fetchone.side_effect = fetchone
    monkeypatch.setattr(delivery, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    monkeypatch.setattr(delivery, "email_configured", lambda: email_ok); monkeypatch.setattr(delivery, "sms_configured", lambda: sms_ok)
    sent = {"email": [], "sms": []}
    monkeypatch.setattr(delivery, "send_email", lambda to, subject, body: sent["email"].append((to, subject, body)))
    monkeypatch.setattr(delivery, "send_sms", lambda to, msg: sent["sms"].append((to, msg)))
    return state, sent


def note(i, channel="email", attempts=0):
    return {"notification_id": f"n{i}", "user_id": "u-1", "channel": channel, "attempts": attempts}


NOW = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)


def test_pending_messages_for_one_person_become_one_digest(monkeypatch):
    _, sent = _outbox(monkeypatch, [note(1), note(2), note(3)], contact())
    out = delivery.process_outbox(now=NOW)
    assert out["sent"] == 3 and len(sent["email"]) == 1 and sent["email"][0][0] == "a@b.co" and "3 new alerts" in sent["email"][0][1]


def test_a_recent_message_defers_the_next_one(monkeypatch):
    _, sent = _outbox(monkeypatch, [note(1)], contact(), last_sent=NOW - timedelta(minutes=2))
    assert delivery.process_outbox(now=NOW) == {"sent": 0, "failed": 0, "skipped": 0, "deferred": 1} and not sent["email"]


def test_unconfigured_or_unreachable_recipients_are_skipped_not_retried(monkeypatch):
    _, sent = _outbox(monkeypatch, [note(1)], contact(), email_ok=False)
    assert delivery.process_outbox(now=NOW)["skipped"] == 1 and not sent["email"]
    _, sent = _outbox(monkeypatch, [note(1)], contact(notify_email=False))                  # opted out after it was queued
    assert delivery.process_outbox(now=NOW)["skipped"] == 1 and not sent["email"]
    _, sent = _outbox(monkeypatch, [note(1)], contact(active=False))
    assert delivery.process_outbox(now=NOW)["skipped"] == 1


def test_failures_back_off_then_give_up(monkeypatch):
    state, _ = _outbox(monkeypatch, [note(1, attempts=0)], contact())
    monkeypatch.setattr(delivery, "send_email", MagicMock(side_effect=ConnectionError("smtp down")))
    assert delivery.process_outbox(now=NOW)["deferred"] == 1
    update = [p for s, p in state["sql"] if s.startswith("UPDATE") and "next_attempt_at" in s][0]
    assert update[0] == 1 and update[1] == "ConnectionError" and update[2] == NOW + timedelta(minutes=1)      # only the exception TYPE is stored
    state, _ = _outbox(monkeypatch, [note(1, attempts=4)], contact())
    monkeypatch.setattr(delivery, "send_email", MagicMock(side_effect=ConnectionError("smtp down")))
    assert delivery.process_outbox(now=NOW)["failed"] == 1


def test_sms_goes_to_the_phone_number(monkeypatch):
    _, sent = _outbox(monkeypatch, [note(1, "sms"), note(2, "sms")], contact())
    assert delivery.process_outbox(now=NOW)["sent"] == 2 and sent["sms"] == [("+911234567", "ARGUS: 2 new alerts. Sign in to view.")]


def test_cap_matches_limits_individual_alerts_and_counts_the_rest():
    import rules_engine
    shown, held = rules_engine.cap_matches([{"k": i} for i in range(50)])
    assert len(shown) == rules_engine.MAX_ALERTS_PER_RULE and held == 40 and shown[0] == {"k": 0}
    assert rules_engine.cap_matches([{"k": 1}]) == ([{"k": 1}], 0)
    assert rules_engine.cap_matches([]) == ([], 0)
