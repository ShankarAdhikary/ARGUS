"""Saved searches and watchlists: baseline/new-result logic, ownership, limits."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import saved_api as sa
import search_core
from tests.unit.test_platform_critical_path import _auth_headers


def user(uid="u-1"):
    return {"user_id": uid, "employee_id": "E1", "full_name": "T", "role": "investigator", "jurisdiction": "Central District"}


# ---- one query, shared ------------------------------------------------------------------------------------------------

def test_the_live_search_and_saved_searches_build_the_same_query():
    import main
    src = open(main.__file__).read()
    assert "search_core.firs_text_query(q)" in src and "_scoped = search_core.scoped" in src            # the live endpoint uses the shared builder
    q = search_core.firs_text_query("Ramesh")
    assert "multi_match" in str(q) and "accused_canonical" in str(q)


def test_scoping_adds_the_jurisdiction_filter_only_for_scoped_callers():
    base = {"match_all": {}}
    assert search_core.scoped(base, None) is base
    assert search_core.scoped(base, "Central District")["bool"]["filter"] == [{"term": {"jurisdiction.keyword": "Central District"}}]


def test_search_ids_maps_hits_and_asks_for_few_fields():
    es = MagicMock()
    es.search.return_value = {"hits": {"hits": [{"_id": "x1", "_source": {"fir_id": "F-1", "accused": "A", "station": "S", "date": "2026-09-01"}}, {"_id": "x2", "_source": {}}]}}
    out = search_core.search_ids(es, "alpha", "West Range", size=5)
    assert [o["id"] for o in out] == ["F-1", "x2"] and out[0]["accused"] == "A"
    kw = es.search.call_args.kwargs
    assert kw["size"] == 5 and kw["_source"] == ["fir_id", "accused", "station", "date"] and "West Range" in str(kw["query"])


# ---- new-result detection ---------------------------------------------------------------------------------------------

def test_only_unseen_results_are_new_and_the_seen_list_grows():
    row = {"seen_ids": ["F-1", "F-2"]}
    new, seen = sa.advance(row, [{"id": "F-2"}, {"id": "F-3"}, {"id": "F-4"}])
    assert new == ["F-3", "F-4"] and seen == ["F-1", "F-2", "F-3", "F-4"]
    assert sa.advance({"seen_ids": []}, [])[0] == []
    assert sa.advance({"seen_ids": None}, [{"id": "A"}])[0] == ["A"]


def test_the_seen_list_is_capped_keeping_the_newest():
    row = {"seen_ids": [str(i) for i in range(sa.MAX_SEEN)]}
    new, seen = sa.advance(row, [{"id": "fresh"}])
    assert len(seen) == sa.MAX_SEEN and seen[-1] == "fresh" and seen[0] == "1"


def test_the_alert_dedupe_hash_is_order_independent_and_set_specific():
    assert sa._hash_ids(["b", "a"]) == sa._hash_ids(["a", "b"]) and sa._hash_ids(["a"]) != sa._hash_ids(["a", "b"])


# ---- ownership and validation -----------------------------------------------------------------------------------------

def _cur(monkeypatch, row=None):
    cur = MagicMock(); cur.fetchone.return_value = row; cur.fetchall.return_value = []
    monkeypatch.setattr(sa, "get_cursor", lambda **kw: MagicMock(__enter__=MagicMock(return_value=cur), __exit__=MagicMock(return_value=False)))
    monkeypatch.setattr(sa, "log_action", MagicMock())
    return cur


def test_everything_is_filtered_by_owner_in_sql(monkeypatch):
    cur = _cur(monkeypatch)
    asyncio.run(sa.list_saved_searches(current_user=user("u-7")))
    assert "owner_id = %s" in cur.execute.call_args.args[0] and cur.execute.call_args.args[1] == ("u-7",)
    asyncio.run(sa.list_watchlists(current_user=user("u-7")))
    assert "w.owner_id = %s" in cur.execute.call_args.args[0]


@pytest.mark.parametrize("call", [
    lambda: sa.update_saved_search("11111111-1111-1111-1111-111111111111", sa.SavedSearchPatch(notify=True), current_user=user()),
    lambda: sa.delete_saved_search("11111111-1111-1111-1111-111111111111", current_user=user()),
    lambda: sa.run_saved_search("11111111-1111-1111-1111-111111111111", current_user=user()),
    lambda: sa.get_watchlist("11111111-1111-1111-1111-111111111111", current_user=user()),
    lambda: sa.delete_watchlist("11111111-1111-1111-1111-111111111111", current_user=user()),
    lambda: sa.add_watchlist_item("11111111-1111-1111-1111-111111111111", sa.ItemCreate(entity_type="person", entity_value="X"), current_user=user()),
])
def test_someone_elses_search_or_list_is_a_404(monkeypatch, call):
    _cur(monkeypatch, row=None)                       # the owner-filtered lookup finds nothing
    with pytest.raises(HTTPException) as err:
        asyncio.run(call())
    assert err.value.status_code == 404


def test_item_validation_over_http():
    client = TestClient(__import__("main").app)
    h = _auth_headers("investigator")
    lid = "11111111-1111-1111-1111-111111111111"
    assert client.post(f"/api/v1/watchlists/{lid}/items", json={"entity_type": "spaceship", "entity_value": "x"}, headers=h).status_code in (404, 422)
    assert client.post(f"/api/v1/watchlists/{lid}/items", json={"entity_type": "person", "entity_value": ""}, headers=h).status_code == 422
    assert client.post("/api/v1/saved-searches", json={"name": "", "query": "x"}, headers=h).status_code == 422
    assert client.post("/api/v1/saved-searches", json={"name": "n", "query": "x" * 301}, headers=h).status_code == 422
    assert client.post("/api/v1/watchlists", json={"name": "x" * 101}, headers=h).status_code == 422
    assert client.get("/api/v1/saved-searches").status_code in (401, 403)
    assert client.get("/api/v1/watchlists").status_code in (401, 403)
