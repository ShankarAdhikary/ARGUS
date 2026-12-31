#!/usr/bin/env bash
# Launch a clean, synthetic ARGUS demo for a presentation or hackathon.
#
# Usage:
#   bash hackathon-demo.sh
#
# Prerequisites: Docker Compose v2 and Node.js 18+.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIPELINE_DIR="${ROOT_DIR}/ARGUS-Pipeline"
FRONTEND_DIR="${ROOT_DIR}/ARGUS-Frontend"

command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "Node.js and npm are required." >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "curl is required." >&2; exit 1; }

cleanup_on_failure() {
  local code=$?
  if [[ "$code" -ne 0 ]]; then
    echo "" >&2
    echo "Demo startup failed. Collect safe diagnostics with:" >&2
    echo "  bash scripts/demo-diagnostics.sh" >&2
  fi
  exit "$code"
}
trap cleanup_on_failure EXIT

if [[ ! -f "${PIPELINE_DIR}/.env" ]]; then
  echo "[1/5] Creating local demo secrets..."
  python3 "${PIPELINE_DIR}/scripts/init_env.py"
else
  echo "[1/5] Using existing ARGUS-Pipeline/.env"
fi

if [[ ! -f "${FRONTEND_DIR}/.env.local" ]]; then
  cat > "${FRONTEND_DIR}/.env.local" <<'EOF'
VITE_API_BASE_URL=
EOF
  echo "Created ARGUS-Frontend/.env.local for the synthetic demo."
fi

echo "[2/5] Building the presentation frontend..."
(cd "${FRONTEND_DIR}" && npm ci && VITE_API_BASE_URL= npm run build)

echo "[3/5] Starting ARGUS..."
(cd "${ROOT_DIR}" && docker compose up -d --build)
published="$(docker compose --project-directory "${ROOT_DIR}" -f "${ROOT_DIR}/docker-compose.yml" port nginx 443)"
port="${published##*:}"
DEMO_URL="https://localhost"
if [[ "${port}" =~ ^[0-9]+$ && "${port}" != "443" ]]; then DEMO_URL="https://localhost:${port}"; fi

echo "[4/5] Waiting for the API..."
for attempt in {1..60}; do
  if curl -ksf "${DEMO_URL}/health" >/dev/null 2>&1; then
    break
  fi
  if [[ "${attempt}" -eq 60 ]]; then
    echo "ARGUS did not become healthy. Check: docker compose logs api nginx" >&2
    exit 1
  fi
  sleep 5
done

echo "[5/5] Loading the deterministic synthetic dataset..."
(cd "${PIPELINE_DIR}" && bash scripts/seed_demo.sh)

echo "Running live readiness checks..."
(cd "${ROOT_DIR}" && ARGUS_BASE_URL="${DEMO_URL}" bash scripts/demo-readiness.sh)

cat <<EOF

ARGUS is ready for demonstration.

Open:        ${DEMO_URL}
Investigator: INV001 / demo123
Analyst:      ANL001 / demo123
Supervisor:   SUP001 / demo123
Admin:        admin@demo.com / password123

All records are synthetic. Do not upload real case data.
EOF
