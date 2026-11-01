# External readiness matrix

ARGUS is code-complete for synthetic demonstrations, but external deployment requires
organisation-owned systems, approvals, credentials, and acceptance tests. This matrix
keeps those claims explicit.

| Area | ARGUS boundary | External owner | Required acceptance evidence | Status |
|---|---|---|---|---|
| Identity and MFA | JWT auth, local TOTP, optional OIDC/PKCE and Keycloak claim validation | Police IT / identity team | Keycloak or LDAP test realm; role and jurisdiction claims; MFA and logout test; rejected-token test | Adapter documented; live directory not verified |
| Jurisdiction master | `jurisdictions.py` mapping and row-level access checks | Agency data steward | Approved station/unit master; cross-jurisdiction negative tests; change-control owner | Synthetic mapping only |
| Agency feeds | Upload validation, quarantine, provenance and worker ingestion | Data-owning agency | CCTNS/ICJS/NATGRID schema mapping; service account; replay and duplicate tests; signed sample files | No live connector |
| Notifications | Inbox is authoritative; optional SMTP and HTTPS SMS gateway | Infrastructure / communications team | Test recipient; content-redaction check; failure and retry evidence; delivery health review | Local delivery path documented |
| Source retention | MinIO, Postgres audit chain, evidence ledger and backup scripts | Security/legal/data-protection team | Retention schedule; deletion/legal-hold procedure; restore drill; access review | Policy approval required |
| Compliance | Justification gates, audit logging, synthetic-data boundary | Legal, DPO, agency governance | DPIA/legal basis; purpose limitation; disclosure and correction process; approved SOP | Not an approval claim |
| Security | Preflight, TLS checks, MFA coverage and hardened defaults | Independent security assessor | Threat model; penetration test; dependency scan; remediation sign-off; CERT-In/STQC decision | External review required |
| Availability and recovery | Compose health checks, diagnostics, backup/restore and demo reset | Platform operations | RTO/RPO; outage drill; Vault recovery; quarterly restore evidence; monitoring alerts | Single-host runbook |

## Adapter contract

Every external connector should implement the same operational boundary before it is
allowed to write into ARGUS:

1. Authenticate with an organisation-managed service identity.
2. Accept only an approved schema version and reject unknown required fields.
3. Validate jurisdiction and source-record identifiers before persistence.
4. Preserve source ID, source system, received time, file/message hash, and connector version.
5. Make retries idempotent using the source system's record ID plus schema version.
6. Quarantine invalid or ambiguous records without silently dropping them.
7. Emit health, lag, last-success, and last-error metrics.
8. Provide a disposable fixture and a negative test for unauthorised or out-of-scope data.

The connector must not bypass the existing worker, audit, jurisdiction, or evidence
provenance paths. Real agency data must not be used in a hackathon or local demo.

The neutral envelope can be checked offline before an adapter is wired to the
ingestion queue:

```bash
python ARGUS-Pipeline/scripts/validate_adapter_fixture.py fixture.json \
  --jurisdiction "Central District" \
  --schema-version "2026-01"
```

The checker rejects missing provenance, invalid payload hashes, out-of-scope
jurisdictions, and duplicate `(source_system, source_record_id, schema_version)`
keys. The optional schema-version flag makes the deployment's approved version
explicit. It is a contract test, not a live connector.

The corresponding regression tests are in
`ARGUS-Pipeline/tests/unit/test_adapter_fixture.py` and cover acceptance,
tamper detection, jurisdiction rejection, and duplicate delivery handling.

## Go-live gate

External readiness is complete only when the relevant row has a named owner, an
approved test environment, recorded evidence for every acceptance item, and written
sign-off. A configured URL or successful local mock is not evidence of production
approval.
