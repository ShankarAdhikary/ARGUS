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
cat > /etc/nginx/conf.d/argus-csp.conf <<CONF
add_header Content-Security-Policy "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src ${CONNECT}; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'" always;
CONF

# Compose may publish HTTPS on a non-standard local port. Preserve that port in
# the HTTP redirect without accepting arbitrary text in the nginx directive.
HTTPS_PORT_VALUE="${HTTPS_PORT:-443}"
case "$HTTPS_PORT_VALUE" in ''|*[!0-9]*) echo "20-csp.sh: invalid HTTPS_PORT" >&2; exit 1;; esac
if [ "$HTTPS_PORT_VALUE" -lt 1 ] || [ "$HTTPS_PORT_VALUE" -gt 65535 ]; then
  echo "20-csp.sh: HTTPS_PORT is outside 1..65535" >&2
  exit 1
fi
if [ "$HTTPS_PORT_VALUE" = 443 ]; then
  REDIRECT_AUTHORITY='$host'
else
  REDIRECT_AUTHORITY="\$host:$HTTPS_PORT_VALUE"
fi
cat > /etc/nginx/conf.d/argus-redirect.conf <<CONF
return 301 https://${REDIRECT_AUTHORITY}\$request_uri;
CONF
