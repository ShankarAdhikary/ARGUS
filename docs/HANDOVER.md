# ARGUS handover and hackathon runbook

Last local verification: 31 December 2026. This is a synthetic-data demonstration handover. It is not approval for live police records or a claim of measured field accuracy. See the [latest local verification](reports/local-verification-2026-12-31.md); live Compose checks were blocked by the inactive Docker daemon.

The [private web handover audit](reports/handover-web-audit-2026-12-30.md) records the 20-point URL, metadata, security, privacy, speed, forms, accessibility and browser checks. Its unresolved owner actions must be closed before a real-data handover.

## Start and check the demo

1. On a host with Docker Compose, Node.js and enough free memory, run `bash hackathon-demo.sh` from the repository root. It builds the web app, starts the stack, generates synthetic records, loads the graph and search index, backfills filing locations for the map, and runs smoke checks.
2. Open the URL printed by the launcher and sign in with `ANL001` / `demo123`. This workspace currently exposes `https://localhost:18443`; another host may use port 443. The local certificate may need browser acceptance. These published credentials are for the demo only.
3. Run `bash scripts/demo-readiness.sh`. It checks the frontend, API docs, dependency readiness and that search, graph and map contain synthetic presentation data. Run `bash scripts/demo-diagnostics.sh` if any check fails.
4. If a presentation changed synthetic records, `ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh` restores the seeded demo. This deletes and recreates demo records, so use it only on a demo stack.

For an existing stack that already has generated FIRs in Elasticsearch but has an empty Geographic Risk map, run `docker compose exec -T api python scripts/backfill_fir_geo.py`. This is an idempotent spatial mirror of those FIRs, not extra invented incidents. At least three distinct geocoded filing locations are needed for the estimated density-zone layer.

## Five-minute presentation path

A short spoken path is:

1. **Dashboard → case:** explain how a synthetic lead is assigned and reviewed.
2. **Search `Vikram Singh` → network:** open the source FIR and trace a linked phone or person. Explain that inferred links are leads requiring verification.
3. **Patterns:** show the signal cards and source context for a detected pattern.
4. **Geographic Risk:** switch offence type and density/filing layers. Pins are filing locations; zones are statistical concentrations of filings, not crime boundaries or predicted incident locations.
5. **Security/audit:** show role controls and the audit trail. End on the human review requirement.

The presentation dataset is synthetic. Do not upload real FIRs, biometric samples or case documents to a demo stack.

## Verification evidence

| Check | Latest local result | Limit |
|---|---|---|
| Backend unit suite (`ARGUS_ENV=local python3 -m pytest tests/unit -q`) | 594 passed, 3 skipped | Synthetic fixtures and mocked services dominate |
| Frontend `npm run build` | Passed, including localization key check, unit tests and TypeScript | 743 Hindi strings remain flagged for editorial review; no complete screen-reader or cross-browser pass |
| [Public voice research pilot](reports/biometric-voice-librispeech-2026-12-30/librispeech_voice_report.md) | Held-out exploratory EER 5.708%; target audit `insufficient_data` | Read English speech only; no operational validation or threshold change |
| `bash scripts/demo-smoke.sh` | Passed on 30 December; not rerun after latest changes | Docker daemon inactive on 31 December; does not exercise every workflow |
| `bash scripts/demo-readiness.sh` | Passed on 30 December: 175 searchable FIRs, 175 graph FIRs, 23 mapped places; not rerun after latest changes | Requires at least 100 FIRs and three mapped places |
| Geographic map browser check | Desktop/mobile fit and layer switching checked | Real demo density depends on at least three distinct locations |
| Mobile route sweep | 15 analyst routes loaded without a page crash or horizontal overflow; custom 403 and 404 rendered | A route-load sweep does not test every button or screen reader |

The [model test report](reports/model-tests-2026-12-30/REPORT.md) preserves the previous baseline; the [31 December verification](reports/local-verification-2026-12-31.md) records the current offline synthetic holdout after fallback changes. There is no honest single accuracy percentage for ARGUS. The current holdout has zero false name-merge suggestions but misses 12 same-person suggestions; real FIR/OCR and biometric operating targets remain unvalidated on approved field data.

## Transfer package

- Repository and this runbook; record the exact commit and release image digests when transferring.
- `ARGUS-Pipeline/.env` template and secret-generation procedure. Transfer actual secrets and the Vault unseal key only through the receiving organisation's secret manager, never in Git or chat.
- [Deployment](DEPLOYMENT.md), [testing](TESTING.md), [external readiness](EXTERNAL_READINESS.md), [model report](reports/model-tests-2026-12-30/REPORT.md), and [biometric validation](BIOMETRIC_VALIDATION.md).
- A named owner for the application, data, identity, security, backup/restore, and incident response.

## Gates before a police pilot

Use the [external readiness matrix](EXTERNAL_READINESS.md) as the acceptance list. The highest-priority evidence still missing is: independently labelled FIR/OCR and identity evaluation; licensed subject-disjoint biometric calibration; agency-approved jurisdiction and identity integrations; cross-jurisdiction negative tests on the final deployment; retention and restore drills; an independent security assessment; and written legal/operational sign-off. Keep unvalidated voice identification disabled.
