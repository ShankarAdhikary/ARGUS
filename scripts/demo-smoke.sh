#!/usr/bin/env bash
# Run lightweight live smoke checks against a running synthetic ARGUS demo.
#
# Usage:
#   bash scripts/demo-smoke.sh
#   ARGUS_BASE_URL=https://localhost bash scripts/demo-smoke.sh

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
CURL_ARGS=(-ksS --connect-timeout 5 --max-time 15)
failures=0

check() {
  local label="$1"
  local url="$2"
  local expected="$3"
  local body
  if ! body="$(curl "${CURL_ARGS[@]}" --fail "${BASE_URL}${url}")"; then
    printf 'FAIL  %s (%s)\n' "$label" "$url" >&2
    failures=$((failures + 1))
    return
  fi
  if ! grep -Fq "$expected" <<<"$body"; then
    printf 'FAIL  %s: expected "%s"\n' "$label" "$expected" >&2
    failures=$((failures + 1))
    return
  fi
  printf 'PASS  %s\n' "$label"
}

echo "ARGUS live smoke checks: ${BASE_URL}"
check "health endpoint" "/health" '"status"'
check "frontend shell" "/" "ARGUS"
check "API documentation route" "/docs" "swagger"

health_body="$(curl "${CURL_ARGS[@]}" --fail "${BASE_URL}/health" 2>/dev/null || true)"
if [[ -n "${health_body}" ]] && grep -Fq '"status":"healthy"' <<<"${health_body}"; then
  printf 'PASS  dependency readiness\n'
elif [[ -n "${health_body}" ]]; then
  printf 'FAIL  dependency readiness: /health is not fully ready\n' >&2
  failures=$((failures + 1))
fi

if [[ "$failures" -gt 0 ]]; then
  echo "Smoke checks failed: ${failures}. Run: bash scripts/demo-diagnostics.sh" >&2
  exit 1
fi

echo "All smoke checks passed."
