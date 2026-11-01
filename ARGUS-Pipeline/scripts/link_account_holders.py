"""Link existing financial accounts to the suspects named as their holders (idempotent; exact name match only).

Run once after upgrading, and again after loading FIRs that name people whose accounts were ingested earlier:

    docker compose exec api python scripts/link_account_holders.py            # report what would be linked
    docker compose exec api python scripts/link_account_holders.py --apply    # create the links

Until an account is linked, jurisdiction-scoped officers cannot see it or the financial patterns that involve it.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from neo4j import GraphDatabase

import account_links
from config import NEO4J_PASSWORD, NEO4J_URI, NEO4J_USER


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="create the links (default: only report)")
    args = ap.parse_args()
    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    try:
        with driver.session() as session:
            if args.apply:
                out = account_links.backfill(session)
                print(f"linked {out['newly_linked']} account(s)")
                print("before:", out["before"])
                print("after: ", out["after"])
            else:
                now = account_links.summary(session)
                would = session.run(
                    "MATCH (a:FinancialAccount) WHERE a.holder_name IS NOT NULL AND NOT EXISTS { (:Suspect)-[:HOLDS_ACCOUNT]->(a) } "
                    "MATCH (:Suspect {id: a.holder_name}) RETURN count(DISTINCT a) AS n").single()["n"]
                print("now:", now)
                print(f"would link {would} account(s); run with --apply to do it")
    finally:
        driver.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
