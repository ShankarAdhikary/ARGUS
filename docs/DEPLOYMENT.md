# ARGUS production deployment runbook

Single-host Docker Compose deployment. For multi-node high availability see "Not covered" at the end.

## 1. Host prerequisites
- Linux host, Docker Engine with Compose v2.24+, 8 vCPU / 16 GB RAM / SSD (the API alone is limited to 5 GB).
- **Encryption at rest is a host responsibility.** Put `/var/lib/docker` (or at least the Docker volumes) and the backup
  directory on a LUKS/dm-crypt volume or an encrypted cloud disk. The containers do not encrypt their own files.
- Firewall: allow only 443 (and 80 for the redirect). Nothing else is published; `scripts/preflight.py` enforces this.
- NTP enabled (JWT expiry, TOTP and the audit chain depend on correct time).

## 2. First deployment
1. `python3 ARGUS-Pipeline/scripts/init_env.py`, then edit `ARGUS-Pipeline/.env`:
   `ARGUS_ENV=production`, `SEED_DEMO_USERS=false`, `MFA_REQUIRED_ROLES=admin,supervisor,analyst,investigator`,
   `CORS_ORIGINS` and `PUBLIC_API_BASE_URL` set to your real https origin, `TLS_CERT_DIR` set to a directory holding
   `tls.crt` and `tls.key` from your CA. Set `GROQ_API_KEY`/`GEMINI_API_KEY` only if sending text to that provider is permitted;
   otherwise leave both empty (regex extraction only).
2. `(cd ARGUS-Frontend && npm ci && npm run build)`
3. `cd ARGUS-Pipeline && python scripts/preflight.py && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`
4. The first start prints `VAULT_UNSEAL_KEY` once. Store it in your organisation's secret store (not only on this host), put
   it in `.env`, restart. Without it a sealed Vault cannot be recovered. Then remove migrated secrets from `.env`.
5. Create the accounts with `scripts/bootstrap_admin.py` (the API has no user-management endpoint yet). It refuses weak or
   demo passwords and demo IDs, and in production refuses a role that is not in `MFA_REQUIRED_ROLES`:
   `docker compose exec api python scripts/bootstrap_admin.py --employee-id NCRB-ADM-0001 --name "A. Kumar" --generate-password`
   (the generated password is printed once: hand it over securely). Other officers:
   `--role investigator --jurisdiction "Central District"`. Each account enrols an authenticator app at its first sign-in. The API
   refuses to start if any stored account still has a published demo password.
6. Replace `jurisdictions.py` with your police-station master (it is synthetic demo data): unlisted stations are
   "Unassigned" and visible only to unscoped roles.

## 3. Operations
- **Backups:** `BACKUP_DIR=/srv/argus-backups ARGUS_ENV=production ./scripts/backup.sh` nightly from cron, outside working
  hours (Neo4j Community is stopped for about a minute during its dump). Encrypt and copy off-host; keep the Vault unseal key
  separate from the backups. **Test a restore (`scripts/restore.sh <dir> --yes`) on a spare host before go-live and quarterly.**
- **Integrity:** call `GET /api/v1/audit/verify` (admin) regularly; a broken hash chain means the audit table was tampered with.
- **Rotation:** rotate the TLS certificate by replacing the files and `docker compose restart nginx`. Rotate other secrets in
  Vault; restart api and worker. Changing `MFA_ENCRYPTION_KEY` locks MFA users out; changing `VICTIM_HASH_PEPPER` orphans
  victim nodes: do neither without a migration.
- **Logs:** json-file with rotation (50 MB x 10) per service. Ship them to your SIEM; the audit log in Postgres is the
  authoritative record of who saw what.
- **Updates:** images are pinned (Neo4j by version, MinIO by digest). Bump deliberately, back up first, and read the
  Neo4j/Elasticsearch upgrade notes: Neo4j store format changes are one-way.

## 3a. After a host reboot (Vault comes back sealed)
Vault always restarts **sealed**, and the one-shot `vault-init` job that unseals it does not run again by itself, so after a reboot Postgres,
Neo4j and the API cannot read their passwords and restart-loop (`/vault/secrets/postgres_password: No such file`). Fix: from
`ARGUS-Pipeline/`, with `VAULT_UNSEAL_KEY` in `.env`, run `docker compose up -d` (production: add `-f docker-compose.prod.yml`). Plan this into
your reboot procedure (or put the unseal in a boot unit); it is the main thing an on-call person must know.

## 3b. Face-model weights
DeepFace's ArcFace and RetinaFace weights (~250 MB) are not in the image. They are stored in the `deepface_weights` volume and downloaded
from GitHub the first time only. **An air-gapped host cannot do that**: download them once on a connected machine
(`https://github.com/serengil/deepface_models/releases/download/v1.0/arcface_weights.h5` and `retinaface.h5`) and place them in that volume under
`weights/`.

## 3c. Rolling back an upgrade
Before upgrading: take a backup (`scripts/backup.sh`) and tag the running images, e.g.
`docker tag argus-pipeline-api:latest argus-pipeline-api:rollback-YYYYMMDD` (same for `worker`). To go back: retag them to `:latest`,
`docker compose up -d --no-build`, and if the data changed incompatibly, `scripts/restore.sh <backup> --yes`. Backups and restores were run on real
data and verified (row counts and graph counts identical after restore).

## 4. Go-live checklist
- [ ] `preflight.py` passes with `ARGUS_ENV=production`; it verifies ports, demo-account seeding, MFA coverage, HTTPS public URL, and TLS files
- [ ] MFA enforced for every role; no demo accounts; admin password policy agreed
- [ ] Real TLS certificate; HSTS served; port scan from outside shows only 80/443
- [ ] Disk encryption verified on data and backup volumes
- [ ] Backup taken **and restored** on a test host; `audit/verify` passes after restore
- [ ] Police-station/jurisdiction master loaded; an investigator in one district cannot see another's cases, people, phones
- [ ] Voice biometrics left disabled; fingerprint engine acceptance-tested on licensed real prints
- [ ] Legal basis, data-protection assessment and retention policy approved for the data you will load
- [ ] Independent security audit (CERT-In empanelled auditor) completed and findings closed

The preflight check intentionally fails before Compose starts when `TLS_CERT_DIR`
does not contain `tls.crt` and `tls.key`, when local HTTP is configured as the
public API URL, or when all locally-managed roles are not covered by
`MFA_REQUIRED_ROLES`. If Keycloak is configured, MFA policy is managed and
audited in Keycloak instead.

For email/SMS setup and delivery verification, see
[NOTIFICATIONS.md](NOTIFICATIONS.md).

For the ownership, adapter contract, and acceptance evidence required before connecting
external systems, see [EXTERNAL_READINESS.md](EXTERNAL_READINESS.md).

## Single sign-on
Optional; see [SSO.md](SSO.md). If officers sign in through Keycloak, skip `bootstrap_admin.py` (accounts live in the directory) and enforce
two-step verification in Keycloak.

## Not covered by this repo (needs your infrastructure or external parties)
Multi-node high availability or Kubernetes (Neo4j Community and single-node Elasticsearch are single points of failure),
automatic Vault unseal (HSM/KMS) and multi-key-share unseal, real CCTNS/ICJS/NATGRID
connectors (need agreements and credentials), the Hindi UI, and the CERT-In/STQC audits.


## Vault restarts (auto-unseal)

Vault comes back **sealed** after every container, Docker or machine restart, and while it is sealed the databases cannot read their passwords.
The `vault-unsealer` service checks every few seconds and unseals it when it can: in development it uses `VAULT_UNSEAL_KEY` or the key kept in
the `vault_init` volume; in production only if you supply `VAULT_UNSEAL_KEY`. With no key available it logs `unseal it manually` and a person must
run `vault operator unseal`. Tested: restarting the Vault container recovered in about 8 seconds with no manual step. If you move the key out of
`.env` for production, expect to unseal by hand after a restart (or provide it through your secrets tooling).
