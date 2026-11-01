#!/bin/sh
# Keeps Vault unsealed. Vault starts SEALED every time its container (or the Docker daemon / the machine) restarts, and while it is sealed
# Postgres, Neo4j, Redis and MinIO cannot read their passwords and the whole stack stays down. This loop checks every few seconds and
# unseals when it can.
#   * development: uses VAULT_UNSEAL_KEY, else the key kept in the vault_init volume (the same convenience vault-init already uses);
#   * production : uses VAULT_UNSEAL_KEY only if the operator supplies it. With no key it just logs, and a person must unseal by hand.
set -u
export VAULT_ADDR="${VAULT_ADDR:-http://vault:8200}"
warned=0
while :; do
  out=$(vault status -format=json 2>/dev/null | tr -d '\n ')
  case "$out" in
    *'"initialized":true'*'"sealed":true'*|*'"sealed":true'*'"initialized":true'*)
      KEY="${VAULT_UNSEAL_KEY:-}"
      if [ -z "$KEY" ] && [ "${ARGUS_ENV:-development}" != "production" ] && [ -s /vault/init/unseal_key ]; then KEY=$(cat /vault/init/unseal_key); fi
      if [ -n "$KEY" ]; then
        if vault operator unseal "$KEY" >/dev/null 2>&1; then echo "[vault-unsealer] Vault was sealed: unsealed it"; warned=0
        else echo "[vault-unsealer] unseal attempt failed" >&2; fi
      elif [ "$warned" -eq 0 ]; then echo "[vault-unsealer] Vault is sealed and no unseal key is available: unseal it manually" >&2; warned=1; fi ;;
  esac
  sleep 5
done
