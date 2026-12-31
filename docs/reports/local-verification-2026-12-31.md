# Local verification — 31 December 2026

This records the current workspace, including uncommitted changes. It uses synthetic fixtures and is not validation on real police records.

## Completed locally

- `ARGUS_ENV=local python3 -m pytest tests/unit -q`: **594 passed, 3 skipped**. The skips are optional FAISS checks in the stubbed unit environment.
- `cd ARGUS-Frontend && npm run build`: passed localization key check, frontend tests, TypeScript, and production bundle generation. The localization checker still flags **743 Hindi strings for editorial review**.
- `cd ARGUS-Frontend && npm audit --audit-level=high`: **0 vulnerabilities** reported, including development dependencies.
- `docker compose config --quiet` and `bash -n` on the demo scripts: passed static validation.
- `git diff --check`: passed.
- The offline synthetic evaluator used development rows for changes and a separate identity-disjoint holdout for reporting. On the **30-FIR, 60-pair holdout**, person extraction had precision **1.0**, recall **0.9375**, F1 **0.9677**; labelled account extraction had precision/recall/F1 **1.0**; name merge suggestions had precision **1.0**, recall **0.6**, F1 **0.75**, with **0 false merge suggestions and 12 missed same-person suggestions**. The change intentionally sends high-similarity names with different canonical forms for review.

These are clean synthetic templates. The account rule requires an explicit bank-account label and a 9–18 digit value; it has no OCR or real-document accuracy claim. `financial_account` is now a validated extraction candidate. The normalized graph queue is a separate pipeline and was not live-tested here.

## Checks still needed

- Live Compose integration, demo readiness, role-specific forms, and browser task testing. The local Docker daemon was inactive and `sudo -n` required a password, so a disposable stack could not be started in this session.
- Manual screen-reader, full keyboard, Safari/Edge and real-device checks; Hindi editorial review.
- Independently labelled FIR/OCR and identity evaluation, including false merges, account false positives and scan quality.
- Agency-owned connectors, identity/jurisdiction acceptance, privacy notice, retention policy, trusted production TLS, security assessment, backup/restore and written sign-off. See [external readiness](../EXTERNAL_READINESS.md).

Do not use these local scores as police-pilot acceptance evidence.
