#!/usr/bin/env bash
# Restore a backup made by backup.sh into a STOPPED stack.  DESTRUCTIVE: replaces current data.
#   ./scripts/restore.sh /srv/argus-backups/20260930T020000Z --yes
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:?backup directory}"; [ "${2:-}" = "--yes" ] || { echo "Add --yes to confirm: this overwrites all ARGUS data." >&2; exit 1; }
( cd "$SRC" && sha256sum -c SHA256SUMS )
COMPOSE=(docker compose -f docker-compose.yml)
[ -f docker-compose.prod.yml ] && [ "${ARGUS_ENV:-}" = production ] && COMPOSE+=(-f docker-compose.prod.yml)
[ -n "${ARGUS_COMPOSE_OVERRIDE:-}" ] && COMPOSE+=(-f "$ARGUS_COMPOSE_OVERRIDE")
RESTORE_UNSEAL_KEY="${VAULT_UNSEAL_KEY:-}"
set -a; [ -f .env ] && . ./.env; set +a
if [ -n "$RESTORE_UNSEAL_KEY" ]; then export VAULT_UNSEAL_KEY="$RESTORE_UNSEAL_KEY"; fi
PROJECT=$("${COMPOSE[@]}" config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])')
"${COMPOSE[@]}" down
for v in es_data minio_data vault_data vault_auth; do
  docker run --rm -v "${PROJECT}_${v}:/dst" -v "$SRC:/in:ro" alpine sh -c "rm -rf /dst/* /dst/.[!.]* 2>/dev/null; tar xzf /in/${v}.tar.gz -C /dst"
done
mkdir -p uploads
docker run --rm -v "$PWD/uploads:/work/uploads" -v "$SRC:/in:ro" alpine sh -c 'cd /work && tar xzf /in/uploads.tar.gz'
NEO_IMAGE="$(grep -E '^\s+image: neo4j' docker-compose.yml | head -1 | awk '{print $2}')"
docker rm -f argus-restore-neo4j >/dev/null 2>&1 || true
docker create --name argus-restore-neo4j --user neo4j -v "${PROJECT}_neo4j_data:/data" --entrypoint neo4j-admin "$NEO_IMAGE" database load neo4j --from-path=/tmp --overwrite-destination=true >/dev/null
# Stream the (private, mode 600) dump in with the store owner's uid, so the neo4j user can read it and the host file stays private.
tar --owner=7474 --group=7474 -cf - -C "$SRC" neo4j.dump | docker cp - argus-restore-neo4j:/tmp/
docker start -a argus-restore-neo4j
docker rm argus-restore-neo4j >/dev/null
"${COMPOSE[@]}" up -d postgres vault vault-init vault-agent
until "${COMPOSE[@]}" exec -T postgres pg_isready >/dev/null 2>&1; do sleep 2; done
# On a new host the restricted role does not exist yet; the dump grants to it, so create it first (the API re-applies its policies at start).
"${COMPOSE[@]}" exec -T postgres sh -c 'PGPASSWORD="$(cat /vault/secrets/postgres_password)" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' <<'SQL'
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'argus_rls') THEN CREATE ROLE argus_rls NOLOGIN NOINHERIT; END IF; END $$;
SQL
"${COMPOSE[@]}" exec -T postgres sh -c 'PGPASSWORD="$(cat /vault/secrets/postgres_password)" pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < "$SRC/postgres.dump"
"${COMPOSE[@]}" up -d
echo "[restore] done. Check GET /api/v1/audit/verify (hash chain) and /health."
