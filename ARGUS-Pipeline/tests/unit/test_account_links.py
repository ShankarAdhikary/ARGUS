"""Financial accounts are scoped through the suspect who holds them."""

import asyncio
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import account_links
import accounts_api as aa
import scoping
from tests.unit.test_platform_critical_path import _auth_headers

ROOT = Path(__file__).resolve().parents[2]


def test_scoping_uses_the_holder_link_and_not_the_old_name_heuristic():
    assert "HOLDS_ACCOUNT" in scoping._NODE_IN_SCOPE
    assert "CONTAINS" not in scoping._NODE_IN_SCOPE                    # the heuristic that could never match
    assert "SUSPECT_IN_SCOPE"[:7] and scoping.SUSPECT_IN_SCOPE in scoping._NODE_IN_SCOPE


def test_ingestion_links_by_exact_match_only_and_keeps_the_name():
    src = (ROOT / "worker.py").read_text()
    cypher = src[src.index("FINANCIAL_UPSERT_CYPHER = "):src.index("def update_job(")]
    assert "OPTIONAL MATCH (h:Suspect {id: $holder})" in cypher          # exact id, never fuzzy and never creates a suspect
    assert "MERGE (h)-[l:HOLDS_ACCOUNT]->(a)" in cypher and "ON CREATE SET" in cypher
    assert "coalesce($holder, a.holder_name)" in cypher                 # a later record without a holder must not erase it
    assert "toLower" not in cypher and "fuzz" not in cypher.lower()
    assert "MERGE (h:Suspect" not in cypher and "CREATE (h" not in cypher


def test_backfill_only_touches_unlinked_accounts_with_a_named_holder():
    q = account_links.BACKFILL_CYPHER
    assert "NOT EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) }" in q and "MATCH (s:Suspect {id: a.holder_name})" in q and "ON CREATE SET" in q


def test_the_backfill_script_reports_by_default_and_writes_only_with_apply():
    spec = importlib.util.spec_from_file_location("link_account_holders", ROOT / "scripts" / "link_account_holders.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    src = (ROOT / "scripts" / "link_account_holders.py").read_text()
    assert "if args.apply:" in src and src.index("if args.apply:") < src.index("account_links.backfill(")
    assert hasattr(mod, "main")


@pytest.fixture
def graph(monkeypatch):
    session = MagicMock()
    driver = MagicMock(); driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(aa, "_neo4j", driver)
    monkeypatch.setattr(aa, "log_action", MagicMock())
    return session


def sup():
    return {"user_id": "u", "full_name": "D Iyer", "role": "supervisor", "jurisdiction": "State HQ"}


def test_link_to_an_unknown_node_is_a_404_and_is_not_audited(graph):
    graph.run.return_value.single.return_value = None
    with pytest.raises(HTTPException) as err:
        asyncio.run(aa.link(aa.AccountLink(account_id="A1", suspect_id="Nobody"), current_user=sup()))
    assert err.value.status_code == 404 and not aa.log_action.called


def test_link_records_who_and_why_as_parameters(graph):
    graph.run.return_value.single.return_value = {"source": "manual"}
    out = asyncio.run(aa.link(aa.AccountLink(account_id="A1", suspect_id="Alpha", note="bank letter"), current_user=sup()))
    assert out["source"] == "manual"
    _, kw = graph.run.call_args
    assert kw == {"s": "Alpha", "a": "A1", "by": "D Iyer", "note": "bank letter"}            # parameters, never string-built
    assert aa.log_action.call_args.kwargs["action"] == "link_account_holder"


def test_unlinking_a_missing_link_is_a_404(graph):
    graph.run.return_value.single.return_value = {"n": 0}
    with pytest.raises(HTTPException) as err:
        asyncio.run(aa.unlink(aa.AccountLink(account_id="A1", suspect_id="Alpha"), current_user=sup()))
    assert err.value.status_code == 404


def test_roles_over_http():
    client = TestClient(__import__("main").app)
    body = {"account_id": "A1", "suspect_id": "Alpha"}
    for role in ("investigator", "analyst", "admin"):
        for path in ("link", "unlink"):
            assert client.post(f"/api/v1/accounts/{path}", json=body, headers=_auth_headers(role)).status_code == 403, (role, path)
    assert client.post("/api/v1/accounts/link", json=body).status_code in (401, 403)
    assert client.get("/api/v1/accounts/A1/holders").status_code in (401, 403)
    assert client.post("/api/v1/accounts/link", json={"account_id": "", "suspect_id": "x"}, headers=_auth_headers("supervisor")).status_code == 422
