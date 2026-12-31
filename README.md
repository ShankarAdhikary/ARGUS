# ARGUS

**Investigation workspace for synthetic FIR, call, transaction and case data.** ARGUS brings records into search, graph, geographic and case views so an investigator can examine a lead and trace it back to source material. It is a decision-support tool: inferred links and identity matches require human review.

> **Current status:** Ready for controlled demonstrations with synthetic data. It has not been approved or validated for live police records, operational biometrics or automated decisions. See [current verification](docs/reports/local-verification-2026-12-31.md) and [pilot gates](docs/EXTERNAL_READINESS.md).

## Run the synthetic demo

Prerequisites: a running Docker Engine with Compose v2, Node.js 20.19+ or 22.12+ with npm, Python 3.12 and `curl`. The full stack includes several data services and optional ML packages; allow ample memory and disk space. [Deployment requirements](docs/DEPLOYMENT.md) cover a dedicated host.

```bash
git clone https://github.com/ShankarAdhikary/ARGUS.git
cd ARGUS
bash hackathon-demo.sh
```

The launcher creates a local `ARGUS-Pipeline/.env` with generated secrets if one does not exist, builds the frontend with `npm ci`, starts the Compose stack, seeds fictional records and runs [demo readiness checks](scripts/demo-readiness.sh). It prints the local HTTPS URL; the current local mapping is `https://localhost:18443`. The development certificate is self-signed.

| Demo role | Sign-in ID | Password |
| --- | --- | --- |
| Investigator | `INV001` | `demo123` |
| Analyst | `ANL001` | `demo123` |
| Supervisor | `SUP001` | `demo123` |
| Admin | `admin@demo.com` | `password123` |

These credentials are public demo credentials. Use them only on the synthetic local stack. The launcher may take time on first use because Docker builds the services and downloads dependencies. It does not overwrite an existing `.env` file.

If startup fails, run `bash scripts/demo-diagnostics.sh`. To check an already running demo, run `bash scripts/demo-readiness.sh`. To restore its fictional records after a presentation, run `ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh` **only on a demo stack**; it recreates demo data. See the [handover runbook](docs/HANDOVER.md) for a short walkthrough.

To stop the containers while keeping their volumes, run `docker compose down` from the repository root.

## What is in ARGUS

| Area | Current capabilities |
| --- | --- |
| Ingestion | FIR and other structured datasets, case-attached CDR/bank CSV, scanned-FIR review, source hashes, queued job status and quarantine paths. [Formats and limits](docs/BULK_INGESTION.md). |
| Investigation | FIR search, entity profiles, network exploration, case assignment, notes, timeline, deadlines, evidence links and report export. |
| Analysis | Pattern leads, alerts and watchlists, geographic filing-location views and statistical density zones, and women-safety scoring with source context. |
| Review | Human decisions for possible identity matches, reversible alias links, role and jurisdiction checks, sensitive-case justification and audit history. |
| Interface | English and Hindi, responsive layouts, light/dark themes, local MFA and optional Keycloak/OIDC sign-in. |

Biometric and model-backed features have separate dependencies and validation requirements. In particular, voice identification stays disabled until an approved calibration exists. Map filing pins and density zones describe recorded filing locations; they do not identify incident locations or predict where a crime will happen. See [model results and limitations](docs/reports/local-verification-2026-12-31.md) and [biometric validation](docs/BIOMETRIC_VALIDATION.md).

## How it is organised

| Path | Purpose |
| --- | --- |
| `ARGUS-Frontend/` | React, TypeScript and Vite web app; frontend tests and localization. |
| `ARGUS-Pipeline/` | FastAPI app, ingestion worker, migrations, offline extraction, tests and service Compose definition. |
| `ARGUS-Pipeline/data/` | Tracked fictional fixtures, small samples and geographic reference tables. Downloaded research datasets and runtime uploads are local only. |
| `scripts/` | Demo readiness, diagnostics and reset helpers. |
| `docs/` | Deployment, testing, handover, feature and pilot-readiness guides. |
| `docker-compose.yml` | Root Compose wrapper for `ARGUS-Pipeline/docker-compose.yml`. |

Nginx serves the built web app over HTTPS and proxies the API. The API uses PostgreSQL/PostGIS for cases and geographic records, Neo4j for links, Elasticsearch for search, Redis for queues, MinIO for source objects and Vault for service secrets. Only the Nginx edge is published by the default Compose stack.

## Development and verification

The demo launcher is the simplest way to prepare backend services. For frontend work after it starts:

```bash
cd ARGUS-Frontend
npm ci
npm run dev
```

Vite serves `http://localhost:5173` and its current proxy expects the backend at `https://localhost` on port 443. If your Compose stack publishes another HTTPS port, update the Vite proxy target for local development. For a built frontend, use `npm run build`.

Local checks from the repository root:

```bash
docker compose config --quiet
(cd ARGUS-Frontend && npm ci && npm run build)
(cd ARGUS-Pipeline && ARGUS_ENV=local python3 -m pytest tests/unit -q)
```

The backend unit suite uses mocked services. Live integration tests write records and audit entries; run them only against a disposable Compose project, as described in [Testing](docs/TESTING.md). The latest local run passed **594 backend tests with 3 skipped**, and the frontend build passed. The last recorded live demo checks predate the latest changes because the local Docker daemon was inactive on 31 December 2026. Synthetic scores are documented with their limits in the [verification report](docs/reports/local-verification-2026-12-31.md).

## Before using real data

ARGUS needs an approved agency identity and jurisdiction master, authorized source connectors, independently labelled FIR/OCR and identity evaluation, biometric calibration, retention and privacy decisions, a trusted certificate, security assessment and operational sign-off. [External readiness](docs/EXTERNAL_READINESS.md) lists the owners and acceptance evidence. [Deployment](docs/DEPLOYMENT.md) covers host configuration and backups; [Security](SECURITY.md) covers private vulnerability reports. Do not put live records, credentials or model weights in this repository or the public demo stack.

## Documentation

- [Handover and demo runbook](docs/HANDOVER.md)
- [Deployment](docs/DEPLOYMENT.md), [testing](docs/TESTING.md) and [external readiness](docs/EXTERNAL_READINESS.md)
- [Bulk ingestion](docs/BULK_INGESTION.md), [police mode](docs/POLICE_MODE.md) and [operations features](docs/OPERATIONS_FEATURES.md)
- [Model training](docs/MODEL_TRAINING.md), [FIR field learning](docs/FIR_FIELD_LEARNING.md) and [biometric validation](docs/BIOMETRIC_VALIDATION.md)
- [Security policy](SECURITY.md) and [third-party materials](THIRD_PARTY_NOTICES.md)

## License

Copyright © 2026 Shankar Adhikary. **All rights reserved.** ARGUS is proprietary; see [LICENSE](LICENSE) for the scope of the notice. Dependencies and third-party materials retain their own terms, described in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Public access to the source does not make it open source.
