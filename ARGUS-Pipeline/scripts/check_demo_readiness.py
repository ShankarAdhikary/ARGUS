"""Check that the synthetic presentation has searchable FIRs, a graph and map locations.

Run inside the API container after seed_demo.sh. This reads counts only and changes no data.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from elasticsearch import Elasticsearch
from neo4j import GraphDatabase

from config import ELASTICSEARCH_URL, ES_AUTH_KWARGS, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USER
from db import get_cursor


def main() -> int:
    es = Elasticsearch(ELASTICSEARCH_URL, **ES_AUTH_KWARGS)
    firs = es.count(index="argus-firs")["count"]
    anchor = es.search(index="argus-firs", query={"term": {"accused.keyword": "Vikram Singh"}}, size=0)["hits"]["total"]["value"]

    with GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver:
        with driver.session() as session:
            graph_firs = session.run("MATCH (f:FIR) RETURN count(f) AS n").single()["n"]

    with get_cursor() as cur:
        cur.execute("SELECT count(*) AS firs, count(DISTINCT location) AS places FROM firs WHERE location IS NOT NULL")
        row = cur.fetchone()
    places = row["places"]

    print(f"Demo data: {firs} searchable FIRs, {graph_firs} graph FIRs, {places} geographic places, {anchor} anchor FIRs")
    if firs < 100 or graph_firs < 100 or places < 3 or anchor < 1:
        print("Demo data is incomplete. Run: bash ARGUS-Pipeline/scripts/seed_demo.sh", file=sys.stderr)
        return 1
    print("Demo data readiness passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
