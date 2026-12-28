#!/usr/bin/env bash
# Consistent backup of every ARGUS datastore into $BACKUP_DIR/<timestamp>/.  Run from ARGUS-Pipeline/ on the host:
#   BACKUP_DIR=/srv/argus-backups ./scripts/backup.sh
# Covers Postgres (cases, users, audit chain), Neo4j (graph), Elasticsearch (snapshot to a repo volume), MinIO (raw files),
# uploads/ (face and fingerprint indexes) and Vault storage. Encrypt the result before it leaves the host (see DEPLOYMENT.md).
# Neo4j is stopped briefly for an offline dump (Community edition has no online backup); schedule outside working hours.
set -euo pipefail
cd "$(dirname "$0")/.."
BACKUP_DIR="${BACKUP_DIR:?set BACKUP_DIR}"
COMPOSE=(docker compose -f docker-compose.yml)
[ -f docker-compose.prod.yml ] && [ "${ARGUS_ENV:-}" = production ] && COMPOSE+=(-f docker-compose.prod.yml)
[ -n "${ARGUS_COMPOSE_OVERRIDE:-}" ] && COMPOSE+=(-f "$ARGUS_COMPOSE_OVERRIDE")
TS=$(date -u +%Y%m%dT%H%M%SZ); OUT="$BACKUP_DIR/$TS"; mkdir -p "$OUT"; umask 077
set -a; [ -f .env ] && . ./.env; set +a
PROJECT=$("${COMPOSE[@]}" config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])')

echo "[backup] postgres"
"${COMPOSE[@]}" exec -T postgres sh -c 'PGPASSWORD="$(cat /vault/secrets/postgres_password)" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$OUT/postgres.dump"

echo "[backup] neo4j (offline dump)"
"${COMPOSE[@]}" stop neo4j
trap '"${COMPOSE[@]}" start neo4j' EXIT
# Run as the image's own user (it owns the store); the dump goes to the container's /tmp and is copied out, so file permissions on the
# host (umask 077) never matter.
NEO_IMAGE="$(docker inspect "$("${COMPOSE[@]}" ps -aq neo4j)" --format '{{.Config.Image}}')"
docker rm -f argus-backup-neo4j >/dev/null 2>&1 || true
docker create --name argus-backup-neo4j --user neo4j -v "${PROJECT}_neo4j_data:/data" --entrypoint neo4j-admin "$NEO_IMAGE" database dump neo4j --to-path=/tmp >/dev/null
docker start -a argus-backup-neo4j
docker cp argus-backup-neo4j:/tmp/neo4j.dump "$OUT/neo4j.dump"
docker rm argus-backup-neo4j >/dev/null
"${COMPOSE[@]}" start neo4j; trap - EXIT

echo "[backup] volumes (elasticsearch data, minio, vault storage, uploads)"
for v in es_data minio_data vault_data vault_auth; do
  # tar runs as root inside the container (volume files belong to other users): hand the archive back to the caller, private.
  docker run --rm -v "${PROJECT}_${v}:/src:ro" -v "$OUT:/out" alpine sh -c "tar czf /out/${v}.tar.gz -C /src . && chown $(id -u):$(id -g) /out/${v}.tar.gz && chmod 600 /out/${v}.tar.gz"
done
tar czf "$OUT/uploads.tar.gz" uploads

chmod 600 "$OUT"/* 2>/dev/null || true
( cd "$OUT" && sha256sum * > SHA256SUMS && chmod 600 SHA256SUMS )
echo "[backup] done: $OUT  (Vault unseal key is NOT included: store it separately)"
