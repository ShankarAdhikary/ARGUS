# Testing and verification

Run commands from the repository root unless a command explicitly changes
directory. The backend unit suite uses synthetic fixtures and mocked external
services; live checks require a disposable Compose stack.

| Layer | Command | What it covers |
|---|---|---|
| Backend unit tests | `cd ARGUS-Pipeline && set -a && . ./.env && set +a && python -m pytest tests/unit -q` | Rules, scoping, signing, geography, admin tools, and adapter contract validation. External services are stubbed. |
| Frontend tests | `cd ARGUS-Frontend && npm run build` | Hindi/English key check, unit tests (filters, timeline, theme, SSO, lifecycle, graph layout), type check. |
| Demo smoke checks | `bash scripts/demo-smoke.sh` | Checks the live health endpoint, frontend shell and API documentation route without adding test data. |
| Demo data readiness | `bash scripts/demo-readiness.sh` | Runs smoke checks, then verifies synthetic FIRs in search/graph and at least three mapped filing locations in the repository-root Compose stack. |
| Demo diagnostics | `bash scripts/demo-diagnostics.sh` | Read-only Compose status and health output plus safe recovery commands; never prints `.env` files. |
| Demo reset | `ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh` | Explicitly restores the running stack to deterministic synthetic records, then reruns smoke checks. |
| Adapter fixture contract | `python ARGUS-Pipeline/scripts/validate_adapter_fixture.py fixture.json --jurisdiction "Central District" --schema-version "2026-01"` | Offline validation of external-feed provenance, payload hashes, approved schema version, jurisdiction scope, and idempotency keys. |
| Acceptance (agent suite) | `python tests/acceptance/run_agent_suite.py` | One test per written acceptance criterion, run through the SDLC agent suite. |
| Mutation check | `python tests/acceptance/mutation_check.py` | Breaks the code on purpose in a temporary copy; every break must fail a test. |
| Live checks, integration | See the live-check section below | Require a disposable stack; these checks write audit rows that cannot be deleted. |

## Phase 3 pilot verification

CI now has a disposable Compose integration job that starts real Postgres/PostGIS, Neo4j, Elasticsearch, Redis and MinIO (with Vault), seeds synthetic records, then runs **all** `tests/integration` modules. It cleans its project volumes afterward. The expanded local isolated-stack suite passed **58 tests**. The CI job has not yet produced a GitHub Actions run in this workspace.

Local unit tests cover login lockout and police-mode fail-closed behavior, upload length without a `Content-Length` header, SQL, Cypher and Elasticsearch query binding, OCR error handling, CSV row validation, and asynchronous CSV source coordinates on graph writes. The frontend build runs component tests for login, search, network exploration, link evidence and supervisor merge approval.

The route inventory test checks that every `/api/v1` operation declares authentication or appears in the reviewed public allowlist. Live district tests cover case routes, search, graph, administration, analytics and ingestion job ownership. A subsequent code review tightened the officer directory, fingerprint and voice enrolment FIR checks; those changes have unit tests but have **not** been rerun against a live isolated stack. These checks do **not** yet prove district isolation for every parameter combination of every endpoint. Complete that review before a police pilot.
Bulk dataset and graph text ingestion require state or national scope because their record IDs are global. District uploads need collision-safe record ownership checks before those APIs can be enabled for district officers.

For load timing, run [`benchmark_fir_scale.py`](../ARGUS-Pipeline/scripts/benchmark_fir_scale.py) inside a **disposable** seeded API/worker stack with `httpx2` installed. It ingests synthetic batches through the API and worker, verifies Elasticsearch and Neo4j counts, then writes p50/p95 search and graph latency plus ingestion throughput. Local measurements (20 timing samples per search and graph cell):

| Synthetic FIRs | New FIRs ingested | Ingestion time | Rate (FIRs/s) | Search p50/p95 (ms) | Graph p50/p95 (ms) |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 1,000 | 54.79 s | 18.25 | 41.21 / 53.67 | 38.91 / 68.49 |
| 10,000 | 10,000 | 432.92 s | 23.1 | 26.25 / 42.91 | 28.43 / 45.28 |
| 100,000 | 90,000 more | 5,834.57 s | 15.43 | 33.05 / 48.21 | 18.84 / 33.55 |

The 1,000 run and larger run used distinct synthetic prefixes on the same host; these numbers are not portable capacity guarantees. Elasticsearch and Neo4j each matched the target count at every measured scale.
The raw benchmark outputs are in [`phase3-1k.json`](benchmarks/phase3-1k.json) and [`phase3-10k-100k.json`](benchmarks/phase3-10k-100k.json).

For the destructive recovery drill, use a disposable project named `argus-test-*`, then run [`test_recovery.sh`](../ARGUS-Pipeline/scripts/test_recovery.sh). It takes `scripts/backup.sh` output, wipes the project volumes, restores them, and compares Postgres cases/audit, Neo4j FIRs, Elasticsearch FIRs and MinIO object counts. The backup now includes Vault AppRole credentials, needed to restart the agent after a complete volume wipe. The Vault unseal key is still kept separately. Redis queue state is ephemeral and is not compared. The local end-to-end drill passed after a full wipe: before and after both had 3 Postgres cases, 0 audit rows, 5 Neo4j FIRs, 5 Elasticsearch FIRs and 0 MinIO objects.

Dependency audit on 2026-12-28: `npm audit --audit-level=high` reported **0 vulnerabilities** after updating the test dependencies. `pip-audit -r requirements.txt` initially reported 14 advisories across `cryptography 45.0.7` and `pillow 13.0.0`; after raising the cryptography minimum, it reported **1 remaining advisory**, `CVE-2026-137940` in Pillow 13.0.0, with no fix version supplied by the scanner. Treat that finding as unresolved for a police pilot.

The latest local backend unit run on 2026-12-31 passed **594 tests**, with **3 skipped**; the frontend `npm run build` passed. See the [local verification record](reports/local-verification-2026-12-31.md). The Docker daemon was inactive, so current live Compose integration and demo readiness were not rerun. The earlier **58** live integration tests and recovery/load measurements predate these latest changes and must be rerun on a disposable stack before a pilot claim. No real Tesseract OCR result is claimed.

## Acceptance criteria and the agent suite

`ARGUS-Pipeline/tests/acceptance/criteria.py` lists acceptance criteria as tickets (accounts, case lifecycle, alerts, reports, geography,
admin) and binds each to an executable check. The runner uses the open-source
[SDLC Agent Suite](https://github.com/zubertaj123/sdlc-agent-suite) (clone it to `~/tools/sdlc-agent-suite`, or set `SDLC_AGENT_SUITE`;
it has no dependencies). Its TestingAgent writes one test per criterion to `tests/unit/acceptance/`, runs them through pytest, and
completes a ticket only if every one passed.

Two deliberate "gap" tickets prove the safeguards: a ticket with no criteria and a criterion with no check must both come out BLOCKED.
To add a requirement, add its sentence to a ticket and a check body to `CHECKS`; a criterion without a check fails visibly.

What the suite does not do: it contains no AI model. It does not write code or invent tests. The checks are written by people, and the
agent supplies the traceability (every criterion has a test, none passes unverified) and the CI gate.

## Live demo recovery

After starting the stack with `bash hackathon-demo.sh`, run `bash scripts/demo-smoke.sh` before presenting.
If it fails, do not continue the walkthrough. Run `docker compose ps` and
`docker compose logs --tail=120 api nginx`, correct the reported service, then rerun the smoke checks.
For a single safe summary, use `bash scripts/demo-diagnostics.sh`; it does not print credentials or environment files.
After a walkthrough changes the demo state, use the opt-in reset command to return to a known-good presentation state.
