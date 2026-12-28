"""Print comparable counts from the four durable case stores in a live stack."""

import json

from elasticsearch import Elasticsearch
from minio import Minio
from neo4j import GraphDatabase

from config import (BUCKET_NAME, ELASTICSEARCH_URL, ES_AUTH_KWARGS, MINIO_ACCESS_KEY,
                    MINIO_ENDPOINT, MINIO_SECRET_KEY, MINIO_SECURE, NEO4J_PASSWORD,
                    NEO4J_URI, NEO4J_USER)
from db import get_cursor


def counts() -> dict:
    with get_cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM cases")
        cases = cur.fetchone()["n"]
        cur.execute("SELECT count(*) AS n FROM audit_log")
        audit = cur.fetchone()["n"]
    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    try:
        with driver.session() as session:
            fir_nodes = session.run("MATCH (f:FIR) RETURN count(f) AS n").single()["n"]
    finally:
        driver.close()
    es = Elasticsearch(ELASTICSEARCH_URL, **ES_AUTH_KWARGS)
    fir_docs = es.count(index="argus-firs")["count"]
    minio = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY, secret_key=MINIO_SECRET_KEY, secure=MINIO_SECURE)
    objects = sum(1 for _ in minio.list_objects(BUCKET_NAME, recursive=True))
    return {"postgres_cases": cases, "postgres_audit": audit, "neo4j_firs": fir_nodes,
            "elasticsearch_firs": fir_docs, "minio_objects": objects}


if __name__ == "__main__":
    print(json.dumps(counts(), sort_keys=True))
