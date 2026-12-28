"""Pattern scoping and the weekly pattern timeline."""

import asyncio
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import platform_api as pa
from tests.unit.test_platform_critical_path import _auth_headers


def user(role="investigator", jurisdiction="Central District"):
    scope = "State HQ" if role in {"admin", "supervisor", "analyst"} and jurisdiction == "Central District" else jurisdiction
    return {"full_name": "T", "role": role, "jurisdiction": scope}


def pattern(pid, ptype="phone_cluster_hub", entities=("9999988888",), confidence=0.9):
    return {"pattern_id": pid, "pattern_type": ptype, "entities": list(entities), "confidence": confidence}


# ---- bucketing (pure) ------------------------------------------------------

def test_events_are_bucketed_by_iso_week_with_quiet_weeks_kept_as_zero():
    ev = [("a", date(2026, 9, 7)), ("a", date(2026, 9, 13)),      # Mon + Sun of the same ISO week
          ("b", date(2026, 9, 28))]                               # two weeks later; the week between has no events
    out = pa.bucket_timeline(ev, {"a": 0.8, "b": 0.6}, None, None)
    assert out["data"] == [
        {"date": "2026-09-07", "count": 2, "patterns": 1, "confidence_avg": 0.8},
        {"date": "2026-09-14", "count": 0, "patterns": 0, "confidence_avg": None},
        {"date": "2026-09-21", "count": 0, "patterns": 0, "confidence_avg": None},
        {"date": "2026-09-28", "count": 1, "patterns": 1, "confidence_avg": 0.6},
    ]


def test_confidence_average_is_over_the_patterns_active_that_week():
    out = pa.bucket_timeline([("a", date(2026, 9, 8)), ("a", date(2026, 9, 9)), ("b", date(2026, 9, 10))], {"a": 0.9, "b": 0.7}, None, None)
    assert out["data"] == [{"date": "2026-09-07", "count": 3, "patterns": 2, "confidence_avg": 0.8}]


def test_range_filter_is_inclusive_and_undated_events_are_counted_not_dropped_silently():
    ev = [("a", date(2026, 9, 1)), ("a", date(2026, 9, 10)), ("a", date(2026, 9, 20)), ("a", None)]
    out = pa.bucket_timeline(ev, {"a": 0.5}, date(2026, 9, 10), date(2026, 9, 20))
    assert [d["count"] for d in out["data"]] == [1, 1] and out["undated_events"] == 1


def test_empty_timeline():
    assert pa.bucket_timeline([], {}, None, None) == {"data": [], "undated_events": 0}
    assert pa.bucket_timeline([("a", date(2026, 1, 1))], {"a": 1}, date(2027, 1, 1), None)["data"] == []


@pytest.mark.parametrize("raw,expected", [("2026-09-09T09:00:00", date(2026, 9, 9)), ("2026-09-08", date(2026, 9, 8)), ("2026-09-09T09:00:00Z", date(2026, 9, 9)),
                                           ("garbage", None), ("", None), (None, None)])
def test_parse_day(raw, expected):
    assert pa._parse_day(raw) == expected


# ---- jurisdiction scoping of patterns --------------------------------------

@pytest.fixture
def neo(monkeypatch):
    state = {"visible": set(), "rows": [], "queries": []}
    session = MagicMock()

    def run(query, **kw):
        state["queries"].append((query, kw))
        return iter(state["rows"])
    session.run.side_effect = run
    driver = MagicMock(); driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(pa, "_neo4j", driver)
    monkeypatch.setattr(pa, "node_in_scope", lambda s, node, scope: node in state["visible"])
    monkeypatch.setattr(pa, "log_action", MagicMock())
    return state


def test_scoped_officers_only_see_patterns_whose_every_entity_is_in_scope(neo):
    neo["visible"] = {"P1", "A1"}
    pats = [pattern("ok", entities=["P1"]), pattern("mixed", "financial_structuring", ["A1", "A-elsewhere"]), pattern("out", entities=["P2"]), pattern("none", entities=[])]
    assert [p["pattern_id"] for p in pa._patterns_in_scope(pats, "Central District")] == ["ok"]
    assert pa._patterns_in_scope(pats, None) == pats                            # unscoped roles see everything


def test_each_entity_is_checked_once_per_request(neo, monkeypatch):
    calls = []
    monkeypatch.setattr(pa, "node_in_scope", lambda s, node, scope: calls.append(node) or True)
    pa._patterns_in_scope([pattern("a", entities=["X"]), pattern("b", entities=["X"])], "Central District")
    assert calls == ["X"]


def test_list_patterns_applies_scope_to_the_base_patterns(neo, monkeypatch):
    neo["visible"] = {"P1"}
    async def base(feedback): return [pattern("ok", entities=["P1"]), pattern("hidden", entities=["P2"])]
    monkeypatch.setattr(pa, "_base_patterns", base)
    monkeypatch.setattr(pa, "_pattern_feedback_map", lambda: {})
    monkeypatch.setattr(pa, "_pattern_review_map", lambda: {})
    monkeypatch.setattr(pa, "_women_safety_patterns", lambda scope: [])
    assert [p["pattern_id"] for p in asyncio.run(pa.list_patterns(current_user=user()))] == ["ok"]
    assert [p["pattern_id"] for p in asyncio.run(pa.list_patterns(current_user=user("admin")))] == ["ok", "hidden"]


def test_feedback_on_an_out_of_jurisdiction_pattern_is_a_404_and_writes_nothing(neo, monkeypatch):
    neo["visible"] = {"P1"}
    async def base(feedback): return [pattern("hidden", entities=["P2"])]
    monkeypatch.setattr(pa, "_base_patterns", base)
    monkeypatch.setattr(pa, "_pattern_feedback_map", lambda: {})
    monkeypatch.setattr(pa, "_women_safety_patterns", lambda scope: [])
    cursor = MagicMock(); monkeypatch.setattr(pa, "get_cursor", cursor)
    with pytest.raises(HTTPException) as err:
        asyncio.run(pa.pattern_feedback("hidden", pa.PatternFeedbackRequest(verdict="useful"), current_user=user()))
    assert err.value.status_code == 404
    cursor.assert_not_called()


def test_feedback_persists_review_note_and_reviewer(neo, monkeypatch):
    async def listing(current_user):
        return [{**pattern("visible", entities=["P1"]), "status": "new"}]

    monkeypatch.setattr(pa, "list_patterns", listing)
    cursor_ctx = MagicMock()
    cursor = cursor_ctx.__enter__.return_value
    monkeypatch.setattr(pa, "get_cursor", MagicMock(return_value=cursor_ctx))
    monkeypatch.setattr(pa, "log_action", MagicMock())

    result = asyncio.run(
        pa.pattern_feedback(
            "visible",
            pa.PatternFeedbackRequest(verdict="escalated", note="Confirm with the duty officer"),
            current_user=user(),
        )
    )

    assert result["pattern_id"] == "visible"
    assert cursor.execute.call_count == 2
    assert cursor.execute.call_args_list[1].args[1] == (
        "Confirm with the duty officer",
        "T",
        "visible",
    )


def test_feedback_requires_note_when_dismissing_or_escalating(monkeypatch):
    async def listing(current_user):
        return [{**pattern("visible"), "status": "new"}]

    monkeypatch.setattr(pa, "list_patterns", listing)
    with pytest.raises(HTTPException) as err:
        asyncio.run(
            pa.pattern_feedback(
                "visible",
                pa.PatternFeedbackRequest(verdict="false_positive"),
                current_user=user(),
            )
        )
    assert err.value.status_code == 422


# ---- the endpoint ----------------------------------------------------------

@pytest.fixture
def timeline(neo, monkeypatch):
    async def listing(current_user): return neo.get("patterns", [])
    monkeypatch.setattr(pa, "list_patterns", listing)
    return neo


def call(ptype="phone_cluster_hub", role="investigator", **kw):
    return asyncio.run(pa.pattern_timeline(pattern_type=ptype, from_date=kw.get("from_date"), to_date=kw.get("to_date"), current_user=user(role)))


def test_burner_timeline_counts_calls_per_week(timeline):
    timeline["patterns"] = [pattern("burner-1", entities=["9999988888"], confidence=0.9), pattern("other", "financial_structuring", ["ACCT-1"])]
    timeline["rows"] = [{"entity": "9999988888", "ts": "2026-09-09T09:00:00"}, {"entity": "9999988888", "ts": "2026-09-10T10:00:00"}, {"entity": "9999988888", "ts": "bad"}]
    out = call()
    assert out["supported"] and out["bucket"] == "week" and out["undated_events"] == 1
    assert out["data"] == [{"date": "2026-09-07", "count": 2, "patterns": 1, "confidence_avg": 0.9}]
    query, kw = timeline["queries"][-1]
    assert "CALLED" in query and kw["ids"] == ["9999988888"]                  # Cypher parameters, no string building


def test_fir_based_timelines_pass_the_callers_scope_to_the_query(timeline):
    timeline["patterns"] = [pattern("repeat-A", "repeat_offender_recurrence", ["A"]), pattern("cluster-A-B", "co_accused_cluster", ["A", "B"])]
    timeline["rows"] = [{"entity": "A", "ts": "2026-09-08"}]
    call("repeat_offender_recurrence")
    assert timeline["queries"][-1][1]["scope"] == "Central District"
    call("co_accused_cluster")
    assert timeline["queries"][-1][1]["pairs"] == [["A", "B"]] and timeline["queries"][-1][1]["scope"] == "Central District"
    call("co_accused_cluster", role="supervisor")
    assert timeline["queries"][-1][1]["scope"] is None


def test_hub_centrality_has_no_time_series_and_no_patterns_means_no_query(timeline):
    out = call("central_network_hub")
    assert out["supported"] is False and out["data"] == []
    out = call("phone_cluster_hub")                                           # no visible patterns of this type
    assert out["data"] == [] and not timeline["queries"]


def test_every_view_is_audited(timeline):
    call("phone_cluster_hub")
    assert pa.log_action.call_args.kwargs["action"] == "view_pattern_timeline"


def test_inverted_range_is_rejected(timeline):
    with pytest.raises(HTTPException) as err:
        call(from_date=date(2026, 9, 2), to_date=date(2026, 9, 1))
    assert err.value.status_code == 422


def test_http_validation_and_auth(timeline):
    client = TestClient(__import__("main").app)
    url = "/api/v1/patterns/timeline"
    assert client.get(url, params={"pattern_type": "phone_cluster_hub"}).status_code in (401, 403)
    h = _auth_headers("analyst")
    assert client.get(url, params={"pattern_type": "nonsense"}, headers=h).status_code == 422
    assert client.get(url, params={"pattern_type": "phone_cluster_hub", "from_date": "2026-13-45"}, headers=h).status_code == 422
    assert client.get(url, params={"pattern_type": "phone_cluster_hub"}, headers=h).status_code == 200


# ---- monthly buckets and trends ---------------------------------------------------------------------------------------

def months(counts: dict):
    """zero-filled monthly points from {'2026-07': 3, ...}"""
    ev = [("p", date(int(k[:4]), int(k[5:]), 15)) for k, n in counts.items() for _ in range(n)]
    return pa.bucket_timeline(ev, {"p": 0.8}, None, None, "month")["data"]


def test_monthly_buckets_start_on_the_first_and_fill_gaps_across_year_ends():
    data = pa.bucket_timeline([("a", date(2026, 11, 20)), ("a", date(2026, 11, 3)), ("b", date(2027, 2, 1))], {"a": 0.9, "b": 0.7}, None, None, "month")["data"]
    assert [(d["date"], d["count"]) for d in data] == [("2026-11-01", 2), ("2026-12-01", 0), ("2027-01-01", 0), ("2027-02-01", 1)]
    assert data[0]["confidence_avg"] == 0.9 and data[1]["confidence_avg"] is None


def test_the_period_helpers_handle_month_lengths_and_leap_years():
    assert pa._next_period(date(2028, 2, 1), "month") == date(2028, 3, 1) and pa._next_period(date(2026, 12, 1), "month") == date(2027, 1, 1)
    assert pa._period_start(date(2026, 9, 30), "month") == date(2026, 9, 1) and pa._period_start(date(2026, 9, 30), "week") == date(2026, 9, 28)
    assert pa._next_period(date(2026, 9, 28), "week") == date(2026, 10, 5)


def trend(counts, as_of=date(2026, 10, 15), bucket="month"):
    return pa.trend_of(months(counts) if bucket == "month" else counts, bucket, as_of)


def test_rising_falling_and_stable_use_the_last_two_complete_months():
    r = trend({"2026-08": 10, "2026-09": 15})
    assert (r["direction"], r["change_pct"], r["last_period"], r["previous_period"]) == ("rising", 50, "2026-09-01", "2026-08-01")
    assert trend({"2026-08": 20, "2026-09": 10})["direction"] == "falling" and trend({"2026-08": 20, "2026-09": 10})["change_pct"] == -50
    assert trend({"2026-08": 10, "2026-09": 11})["direction"] == "stable"
    assert trend({"2026-08": 10, "2026-09": 12})["direction"] == "rising" and trend({"2026-08": 10, "2026-09": 8})["direction"] == "falling"      # exactly +/-20% counts


def test_the_current_month_is_ignored_because_it_is_still_filling_up():
    r = trend({"2026-08": 10, "2026-09": 10, "2026-10": 1}, as_of=date(2026, 10, 2))
    assert r["direction"] == "stable" and r["last_period"] == "2026-09-01"


def test_little_data_is_not_called_a_trend():
    assert trend({"2026-08": 1, "2026-09": 3})["direction"] == "insufficient_data"
    assert trend({})["direction"] == "insufficient_data"
    assert trend({"2026-08": 1, "2026-09": 4})["direction"] == "rising"                                         # exactly TREND_MIN_EVENTS: allowed


def test_activity_appearing_from_nothing_is_new_not_infinite_percent():
    r = trend({"2026-09": 9})
    assert r["direction"] == "new" and r["change_pct"] is None and r["previous_count"] == 0
    assert trend({"2026-08": 9})["direction"] == "falling" and trend({"2026-08": 9})["change_pct"] == -100       # it stopped


def test_year_boundary_and_weekly_trends():
    assert trend({"2026-12": 10, "2027-01": 20}, as_of=date(2027, 2, 10))["last_period"] == "2027-01-01"
    weekly = [{"date": "2026-09-14", "count": 5}, {"date": "2026-09-21", "count": 10}, {"date": "2026-09-28", "count": 99}]
    r = pa.trend_of(weekly, "week", date(2026, 9, 30))                                                          # the week of the 28th is still in progress
    assert (r["last_period"], r["previous_period"], r["direction"]) == ("2026-09-21", "2026-09-14", "rising")


def test_http_validation_of_bucket_and_trends_endpoint():
    client = TestClient(__import__("main").app)
    h = _auth_headers("analyst")
    assert client.get("/api/v1/patterns/timeline", params={"pattern_type": "phone_cluster_hub", "bucket": "year"}, headers=h).status_code == 422
    assert client.get("/api/v1/patterns/trends", params={"bucket": "day"}, headers=h).status_code == 422
    assert client.get("/api/v1/patterns/trends").status_code in (401, 403)
