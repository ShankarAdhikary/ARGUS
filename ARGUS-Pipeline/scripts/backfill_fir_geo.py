"""Fill the spatial FIR table (what the Geographic Risk map reads) from the FIRs already in Elasticsearch.

New FIRs are geocoded at ingest. Records loaded another way (the demo loader, older uploads) never reached the spatial table,
so the map shows few or no places. This geocodes each FIR from its police station / district / text with the bundled offline
tables and records its offence categories. Safe to re-run (upserts by FIR id).

    docker compose exec api python scripts/backfill_fir_geo.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from elasticsearch import Elasticsearch, helpers  # noqa: E402

import geo_risk  # noqa: E402
import geo_store  # noqa: E402
import wsrs  # noqa: E402
from config import ELASTICSEARCH_URL, ES_AUTH_KWARGS  # noqa: E402
from jurisdictions import jurisdiction_for_station  # noqa: E402
from legal_graph import charges_for_record  # noqa: E402

INDEX = "argus-firs"


def main() -> None:
    es = Elasticsearch(ELASTICSEARCH_URL, headers={"Accept": "application/vnd.elasticsearch+json; compatible-with=8"}, **ES_AUTH_KWARGS)
    done = located = 0
    levels: dict[str, int] = {}
    for hit in helpers.scan(es, index=INDEX, query={"query": {"match_all": {}}}):
        record = dict(hit["_source"])
        record.setdefault("fir_id", hit["_id"])
        record.setdefault("jurisdiction", jurisdiction_for_station(record.get("station")))
        geo = geo_risk.geocode_record(record)
        try:
            cats = [c["offense_category"] for c in charges_for_record(record)]
        except Exception:  # a record with no charge text still belongs on the map
            cats = []
        geo_store.upsert_fir(record, geo, geo_store.categories_for(record, cats), geo_store.ws_categories(cats) or wsrs.is_ws_text(record))
        done += 1
        if geo:
            located += 1
            levels[geo["level"]] = levels.get(geo["level"], 0) + 1
    print(f"{done} FIRs processed, {located} placed on the map ({levels}), {done - located} could not be located.")


if __name__ == "__main__":
    main()
