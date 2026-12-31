#!/usr/bin/env bash
# Reset the running ARGUS stack to its deterministic synthetic demo state.
#
# This is intentionally opt-in because it deletes and recreates demo records.
#
# Usage:
#   ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIPELINE_DIR="${ROOT_DIR}/ARGUS-Pipeline"

if [[ "${ARGUS_DEMO_RESET:-}" != "I_UNDERSTAND" ]]; then
  echo "Refusing to reset demo data." >&2
  echo "This deletes and recreates synthetic records. To continue, run:" >&2
  echo "  ARGUS_DEMO_RESET=I_UNDERSTAND bash scripts/demo-reset.sh" >&2
  exit 2
fi

command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 1; }

echo "Resetting ARGUS to the deterministic synthetic dataset..."
(cd "${PIPELINE_DIR}" && bash scripts/seed_demo.sh)
(cd "${ROOT_DIR}" && bash scripts/demo-readiness.sh)
echo "Demo reset complete."
