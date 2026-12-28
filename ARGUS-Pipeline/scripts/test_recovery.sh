#!/usr/bin/env bash
# Destructive recovery drill for a disposable synthetic Compose project only.
# Run from ARGUS-Pipeline with COMPOSE_PROJECT_NAME=argus-test-<unique> and a healthy seeded stack.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "${COMPOSE_PROJECT_NAME:-}" == argus-test-* ]] || { echo "Use a disposable COMPOSE_PROJECT_NAME=argus-test-*" >&2; exit 2; }
[[ -f .env ]] || { echo "A synthetic test .env is required" >&2; exit 2; }
COMPOSE=(docker compose -f docker-compose.yml)
[ -n "${ARGUS_COMPOSE_OVERRIDE:-}" ] && COMPOSE+=(-f "$ARGUS_COMPOSE_OVERRIDE")
WORK=$(mktemp -d)
DRILL_OK=0
trap 'if [[ "$DRILL_OK" == 1 ]]; then rm -rf "$WORK"; else echo "Recovery drill artifacts retained at $WORK" >&2; fi' EXIT
"${COMPOSE[@]}" exec -T api python -m scripts.count_stack | tail -n 1 > "$WORK/before.json"
BACKUP_DIR="$WORK/backups" bash scripts/backup.sh
BACKUP=$(find "$WORK/backups" -mindepth 1 -maxdepth 1 -type d | head -n 1)
[[ -n "$BACKUP" ]] || { echo "Backup was not created" >&2; exit 1; }
# The unseal key is deliberately absent from the backup; keep it only in this process during the drill.
export VAULT_UNSEAL_KEY
PROJECT=$("${COMPOSE[@]}" config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])')
VAULT_UNSEAL_KEY=$(docker run --rm -v "${PROJECT}_vault_init:/src:ro" alpine cat /src/unseal_key | tr -d '\r\n')
[[ -n "$VAULT_UNSEAL_KEY" ]] || { echo "Test Vault unseal key is missing" >&2; exit 1; }
printf '%s' "$VAULT_UNSEAL_KEY" > "$WORK/unseal_key"
chmod 600 "$WORK/unseal_key"
"${COMPOSE[@]}" down -v --remove-orphans
bash scripts/restore.sh "$BACKUP" --yes
"${COMPOSE[@]}" exec -T api python -m scripts.count_stack | tail -n 1 > "$WORK/after.json"
python3 - "$WORK/before.json" "$WORK/after.json" <<'PY'
import json, sys
before, after = (json.load(open(path)) for path in sys.argv[1:])
print("before:", before)
print("after: ", after)
if before != after:
    raise SystemExit("Recovery count mismatch")
print("Recovery counts match")
PY
DRILL_OK=1
