# Testing and verification

Run commands from the repository root unless a command explicitly changes
directory. The backend unit suite uses synthetic fixtures and mocked external
services; live checks require a disposable Compose stack.

| Layer | Command | What it covers |
|---|---|---|
| Backend unit tests | `cd ARGUS-Pipeline && set -a && . ./.env && set +a && python -m pytest tests/unit -q` | Rules, scoping, signing, geography, admin tools, and adapter contract validation. External services are stubbed. |
| Frontend tests | `cd ARGUS-Frontend && npm run build` | Hindi/English key check, unit tests (filters, timeline, theme, SSO, lifecycle, graph layout), type check. |
| Demo smoke checks | `bash scripts/demo-smoke.sh` | Checks the live health endpoint, frontend shell and API documentation route without adding test data. |
| Demo diagnostics | `bash scripts/demo-diagnostics.sh` | Read-only Compose status and health output plus safe recovery commands; never prints `.env` files. |
| Demo reset | `ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh` | Explicitly restores the running stack to deterministic synthetic records, then reruns smoke checks. |
| Adapter fixture contract | `python ARGUS-Pipeline/scripts/validate_adapter_fixture.py fixture.json --jurisdiction "Central District" --schema-version "2026-01"` | Offline validation of external-feed provenance, payload hashes, approved schema version, jurisdiction scope, and idempotency keys. |
| Acceptance (agent suite) | `python tests/acceptance/run_agent_suite.py` | One test per written acceptance criterion, run through the SDLC agent suite. |
| Mutation check | `python tests/acceptance/mutation_check.py` | Breaks the code on purpose in a temporary copy; every break must fail a test. |
| Live checks, integration | See the live-check section below | Require a disposable stack; these checks write audit rows that cannot be deleted. |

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
