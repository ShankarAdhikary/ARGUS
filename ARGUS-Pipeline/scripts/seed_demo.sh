#!/usr/bin/env bash
# seed_demo.sh — generate + load the trafficking-network demo dataset.
#
# Usage (from the ARGUS-Pipeline directory):
#   bash scripts/seed_demo.sh
#
# Or from the repo root:
#   bash ARGUS-Pipeline/scripts/seed_demo.sh
#
# Requires the Docker Compose stack to be running:
#   docker compose up -d
# The commands run inside the API container, so a host Python installation is not required.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIPELINE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ROOT_DIR="$(cd "${PIPELINE_DIR}/.." && pwd)"
COMPOSE=(docker compose --project-directory "${ROOT_DIR}" -f "${ROOT_DIR}/docker-compose.yml")

echo "=== ARGUS Demo Seed ==="
echo "[1/4] Generating synthetic trafficking-network dataset..."
"${COMPOSE[@]}" exec -T api python generate_demo_dataset.py --firs-per-network 24

echo "[2/4] Loading dataset directly into Neo4j + Elasticsearch..."
"${COMPOSE[@]}" exec -T api python load_demo.py
echo "[3/4] Syncing FIR filing locations to the geographic map..."
"${COMPOSE[@]}" exec -T api python scripts/backfill_fir_geo.py
echo "[4/4] Seeding demo cases, notes and watch rules..."
"${COMPOSE[@]}" exec -T api python seed_demo_cases.py

echo ""
echo "=== Done ==="
echo "Demo accounts:"
echo "  admin@demo.com  / password123  (admin)"
echo "  INV001          / demo123       (investigator)"
echo "  ANL001          / demo123       (analyst)"
echo "  SUP001          / demo123       (supervisor)"
echo ""
echo "Start searching: 'Vikram Singh' (kingpin) or '9999988888' (his primary number)"
