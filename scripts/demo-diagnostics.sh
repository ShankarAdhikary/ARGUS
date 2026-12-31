#!/usr/bin/env bash
# Collect safe diagnostics for a synthetic ARGUS demo.
#
# This command is read-only. It does not print environment files or credentials.
#
# Usage:
#   bash scripts/demo-diagnostics.sh
#   ARGUS_BASE_URL=https://localhost bash scripts/demo-diagnostics.sh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${ARGUS_BASE_URL:-}" ]]; then
  BASE_URL="${ARGUS_BASE_URL}"
else
  published="$(docker compose --project-directory "${ROOT_DIR}" -f "${ROOT_DIR}/docker-compose.yml" port nginx 443 2>/dev/null || true)"
  port="${published##*:}"
  BASE_URL="https://localhost"
  if [[ "${port}" =~ ^[0-9]+$ && "${port}" != "443" ]]; then BASE_URL="https://localhost:${port}"; fi
fi

echo "ARGUS demo diagnostics"
echo "Base URL: ${BASE_URL}"
echo

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "== Compose services =="
  (cd "${ROOT_DIR}" && docker compose ps) || true
else
  echo "Docker Compose is unavailable on this host."
fi

echo
echo "== API health =="
if ! curl -ksS --connect-timeout 5 --max-time 15 --fail "${BASE_URL}/health"; then
  echo
  echo "Health request failed."
fi
echo
echo "== Safe recovery commands =="
echo "  docker compose ps"
echo "  docker compose logs --tail=120 api nginx"
echo "  bash scripts/demo-smoke.sh"
