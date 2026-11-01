#!/bin/sh
# Writes the Content-Security-Policy header nginx includes. Only difference from a fixed policy: when single sign-on is configured,
# the Keycloak origin is allowed in connect-src (the browser exchanges the sign-in code with Keycloak directly).
# The origin is taken from the environment, so it is validated strictly before it can reach a header.
set -eu
origin_of() { printf '%s' "$1" | sed -nE 's#^(https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?)(/.*)?$#\1#p'; }
SSO_ORIGIN="$(origin_of "${KEYCLOAK_ISSUER:-}")"
[ -n "$SSO_ORIGIN" ] || SSO_ORIGIN="$(origin_of "${KEYCLOAK_URL:-}")"
if [ -z "$SSO_ORIGIN" ] && { [ -n "${KEYCLOAK_ISSUER:-}" ] || [ -n "${KEYCLOAK_URL:-}" ]; }; then
  echo "20-csp.sh: KEYCLOAK_URL / KEYCLOAK_ISSUER is not a plain http(s) origin; single sign-on will be blocked by the CSP" >&2
fi
CONNECT="'self'${SSO_ORIGIN:+ $SSO_ORIGIN}"
# OpenStreetMap tiles are the only third-party resource (Geographic Risk map). Point the map at an internal tile server and drop
# that host from img-src for an air-gapped deployment.
cat > /etc/nginx/conf.d/argus-csp.conf <<CONF
add_header Content-Security-Policy "default-src 'self'; img-src 'self' data: blob: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src ${CONNECT}; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'" always;
CONF
