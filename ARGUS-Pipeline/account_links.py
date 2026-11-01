"""Linking financial accounts to the people who hold them, so jurisdiction scoping can see them.

An account has no FIR of its own. It is visible to a scoped officer only through a Suspect with a HOLDS_ACCOUNT edge to it. Links come from
(1) ingestion (worker.py, from the record's holder name), (2) `backfill` below for data loaded before that existed, and (3) a supervisor
adding or removing one by hand (accounts_api.py). Matching is exact on the suspect id: never fuzzy.
"""

from __future__ import annotations

BACKFILL_CYPHER = """
MATCH (a:FinancialAccount) WHERE a.holder_name IS NOT NULL AND NOT EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) }
MATCH (s:Suspect {id: a.holder_name})
MERGE (s)-[l:HOLDS_ACCOUNT]->(a) ON CREATE SET l.source = 'backfill', l.linked_at = datetime()
RETURN count(l) AS linked
"""

SUMMARY_CYPHER = """
MATCH (a:FinancialAccount)
RETURN count(a) AS accounts,
       count(CASE WHEN EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) } THEN 1 END) AS linked,
       count(CASE WHEN a.holder_name IS NOT NULL AND NOT EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) } THEN 1 END) AS holder_named_but_no_suspect,
       count(CASE WHEN a.holder_name IS NULL AND NOT EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) } THEN 1 END) AS no_holder_recorded
"""


def summary(session) -> dict:
    return dict(session.run(SUMMARY_CYPHER).single())


def backfill(session) -> dict:
    """Link every account whose recorded holder name matches an existing suspect. Idempotent. Returns before/after counts."""
    before = summary(session)
    linked = session.run(BACKFILL_CYPHER).single()["linked"]
    return {"newly_linked": linked, "before": before, "after": summary(session)}
