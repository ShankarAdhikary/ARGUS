#!/usr/bin/env bash
# Verify both services and the synthetic search/graph/map presentation data.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bash "${ROOT_DIR}/scripts/demo-smoke.sh"
docker compose --project-directory "${ROOT_DIR}" -f "${ROOT_DIR}/docker-compose.yml" exec -T api python scripts/check_demo_readiness.py
