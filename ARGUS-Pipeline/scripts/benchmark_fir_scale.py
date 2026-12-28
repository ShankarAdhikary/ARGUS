"""Time real API/worker ingestion, search and graph at synthetic FIR counts.

Run only inside a disposable Compose API container with a running worker:
  python scripts/benchmark_fir_scale.py --run-id pilot-ci-001 --output /tmp/scale.json
The script refuses a run ID that already exists and never deletes records.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

from fastapi.testclient import TestClient

from main import app, es_client, neo4j_driver


def _count(prefix: str) -> tuple[int, int]:
    es_client.indices.refresh(index="argus-firs")
    search_count = es_client.count(index="argus-firs", query={"prefix": {"fir_id.keyword": prefix}})["count"]
    with neo4j_driver.session() as session:
        graph_count = session.run("MATCH (f:FIR) WHERE f.id STARTS WITH $prefix RETURN count(f) AS n", prefix=prefix).single()["n"]
    return search_count, graph_count


def _percentiles(values: list[float]) -> dict:
    ordered = sorted(values)
    return {"p50_ms": round(statistics.median(ordered), 2),
            "p95_ms": round(ordered[max(0, int(0.95 * len(ordered) + 0.9999) - 1)], 2),
            "samples": len(ordered)}


def _wait(client: TestClient, headers: dict, job_id: str, timeout: float) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        response = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        response.raise_for_status()
        job = response.json()
        if job["status"] == "processed":
            return
        if job["status"] in {"failed", "quarantined"}:
            raise RuntimeError(f"Job {job_id} ended {job['status']}: {job.get('failure_reason', '')}")
        time.sleep(1)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout} seconds")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, help="Unique synthetic run label; letters, digits and hyphens only")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scales", type=int, nargs="+", default=[1000, 10000, 100000])
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--samples", type=int, default=20)
    args = parser.parse_args()
    if not args.run_id.replace("-", "").isalnum() or args.batch_size < 1 or args.samples < 2:
        parser.error("Use an alphanumeric/hyphen run ID, positive batch size and at least two samples")
    if sorted(set(args.scales)) != args.scales or any(scale < 1 for scale in args.scales):
        parser.error("Scales must be unique, ascending positive integers")
    prefix = f"SYNLOAD-{args.run_id}-"
    if _count(prefix) != (0, 0):
        parser.error("Run ID already has indexed FIRs; choose a new ID on a disposable stack")
    client = TestClient(app)
    auth = client.post("/api/v1/auth/login", json={"employee_id": "admin@demo.com", "password": "password123"})
    auth.raise_for_status()
    headers = {"Authorization": f"Bearer {auth.json()['access_token']}"}
    rows = []
    previous = 0
    for target in args.scales:
        started = time.perf_counter()
        for first in range(previous, target, args.batch_size):
            batch = [{"fir_id": f"{prefix}{index:06d}", "accused": f"Synthetic Pilot {index % 1000:04d}",
                      "description": f"Synthetic load measurement {prefix}{index:06d}",
                      "station": "Central Police Station", "jurisdiction": "Central District", "date": "2026-01-01"}
                     for index in range(first, min(first + args.batch_size, target))]
            content = json.dumps(batch).encode("utf-8")
            upload = client.post("/api/v1/ingest", headers=headers,
                                 files={"file": (f"synthetic_fir_{args.run_id}_{first}.json", content, "application/json")})
            upload.raise_for_status()
            if upload.json()["status"] != "queued":
                raise RuntimeError(f"Unexpected upload status: {upload.json()['status']}")
            _wait(client, headers, upload.json()["job_id"], timeout=300)
        ingestion_seconds = time.perf_counter() - started
        search_count, graph_count = _count(prefix)
        if (search_count, graph_count) != (target, target):
            raise RuntimeError(f"Count mismatch at {target}: Elasticsearch={search_count}, Neo4j={graph_count}")
        timings = {"search": [], "graph": []}
        for sample in range(args.samples):
            query = f"{prefix}{sample:06d}"
            begin = time.perf_counter()
            response = client.get("/api/v1/search/firs", params={"q": query}, headers=headers)
            response.raise_for_status()
            timings["search"].append((time.perf_counter() - begin) * 1000)
            begin = time.perf_counter()
            response = client.get("/api/v1/network/accused", params={"accused_name": f"Synthetic Pilot {sample:04d}"}, headers=headers)
            response.raise_for_status()
            timings["graph"].append((time.perf_counter() - begin) * 1000)
        rows.append({"fir_count": target, "new_firs": target - previous,
                     "ingestion_seconds": round(ingestion_seconds, 2),
                     "ingestion_records_per_second": round((target - previous) / ingestion_seconds, 2),
                     "search": _percentiles(timings["search"]), "graph": _percentiles(timings["graph"]),
                     "elasticsearch_count": search_count, "neo4j_count": graph_count})
        previous = target
        print(json.dumps(rows[-1]))
    args.output.write_text(json.dumps({"run_id": args.run_id, "batch_size": args.batch_size, "results": rows}, indent=2) + "\n")


if __name__ == "__main__":
    main()
