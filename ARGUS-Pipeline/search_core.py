"""The one place the FIR text search query is built, so the live search and a saved search that re-runs it later cannot drift apart."""

from __future__ import annotations

from typing import Optional

from indic_text import canonical_name

FIRS_INDEX = "argus-firs"
MAX_SAVED_RESULTS = 200


def firs_text_query(q: str) -> dict:
    """multi_match over the FIR text fields, plus the canonical (script-independent) name key, so 'रमेश', 'Ramesh' and 'RAMESH' all match."""
    text_query = {"multi_match": {"query": q, "fields": ["station", "complainant", "accused", "accused_aliases", "description"]}}
    canonical_q = canonical_name(q)
    if canonical_q:
        return {"bool": {"should": [text_query, {"match": {"accused_canonical": {"query": canonical_q, "operator": "and"}}}], "minimum_should_match": 1}}
    return text_query


def scoped(query: dict, scope: Optional[str]) -> dict:
    """Restrict an Elasticsearch query to one jurisdiction (None = no restriction)."""
    if scope is None:
        return query
    return {"bool": {"must": [query], "filter": [{"term": {"jurisdiction.keyword": scope}}]}}


def search_ids(es, q: str, scope: Optional[str], size: int = MAX_SAVED_RESULTS) -> list[dict]:
    """[{id, fir_id, accused, station, date}] for the first `size` hits of a search as someone limited to `scope`."""
    resp = es.search(index=FIRS_INDEX, query=scoped(firs_text_query(q), scope), size=size, _source=["fir_id", "accused", "station", "date"])
    out = []
    for hit in resp["hits"]["hits"]:
        src = hit.get("_source") or {}
        out.append({"id": str(src.get("fir_id") or hit["_id"]), "fir_id": src.get("fir_id") or hit["_id"], "accused": src.get("accused"), "station": src.get("station"), "date": src.get("date")})
    return out
