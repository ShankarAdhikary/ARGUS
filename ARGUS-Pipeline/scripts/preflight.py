"""Refuse to bring the stack up in production with debug ports published or demo accounts enabled.

    python scripts/preflight.py && docker compose up -d

With ARGUS_ENV=production (environment or .env) it inspects the merged compose config and exits 1 if
  * any service publishes a debug/datastore port to the host (Neo4j browser 7474, MinIO console 9001, the API's 8000, ...);
    the only ports production may publish are nginx's 80 and 443, or
  * the api would seed the demo accounts (SEED_DEMO_USERS resolves to true; compose defaults it to true, so it must be set
    to false explicitly). The API itself also refuses to start if any stored account still has a published demo password
    (demo_guard.py), which covers accounts created earlier or restored from a dev database.
In any other ARGUS_ENV it just reports.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN = {
    7474: "Neo4j browser", 7687: "Neo4j bolt", 9001: "MinIO console", 9000: "MinIO API", 8000: "API (must go through nginx TLS)",
    5432: "PostgreSQL", 6379: "Redis", 9200: "Elasticsearch", 8200: "Vault",
}


def published_ports(config: dict) -> list[tuple[str, int]]:
    """[(service, host_port)] for every port a service publishes on the host."""
    out = []
    for name, svc in (config.get("services") or {}).items():
        for p in svc.get("ports") or []:
            published = p.get("published") if isinstance(p, dict) else str(p).split(":")[-2] if ":" in str(p) else None
            if published:
                out.append((name, int(str(published).split("-")[0])))
    return out


def violations(config: dict) -> list[str]:
    return [f"{svc} publishes {port} ({FORBIDDEN[port]})" for svc, port in published_ports(config) if port in FORBIDDEN]


def seed_violations(config: dict) -> list[str]:
    """Services whose environment resolves SEED_DEMO_USERS to true (the demo passwords are published in the README)."""
    out = []
    for name, svc in (config.get("services") or {}).items():
        env = svc.get("environment") or {}
        if isinstance(env, list):
            env = dict(item.split("=", 1) for item in env if "=" in item)
        if str(env.get("SEED_DEMO_USERS", "")).strip().lower() == "true":
            out.append(f"{name} seeds the demo accounts (SEED_DEMO_USERS=true); their passwords are public")
    return out


def _env_value(name: str) -> str:
    value = os.getenv(name)
    if value is not None:
        return value.strip()
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def production_violations(config: dict) -> list[str]:
    """Return production settings that are unsafe or incomplete before startup."""
    problems = []
    roles = {role.strip() for role in _env_value("MFA_REQUIRED_ROLES").split(",") if role.strip()}
    required_roles = {"admin", "supervisor", "analyst", "investigator"}
    if not _env_value("KEYCLOAK_URL") and roles != required_roles:
        problems.append("MFA_REQUIRED_ROLES must include admin, supervisor, analyst and investigator")

    public_url = _env_value("PUBLIC_API_BASE_URL")
    if not public_url.startswith("https://") or "localhost" in public_url:
        problems.append("PUBLIC_API_BASE_URL must be a non-local https:// URL")

    tls_dir = _env_value("TLS_CERT_DIR")
    if not tls_dir:
        problems.append("TLS_CERT_DIR must point to a directory containing the production certificate and key")
    else:
        path = Path(tls_dir)
        if not (path / "tls.crt").is_file() or not (path / "tls.key").is_file():
            problems.append(f"TLS_CERT_DIR must contain readable tls.crt and tls.key: {path}")
    return problems


def env_name() -> str:
    value = os.getenv("ARGUS_ENV")
    if value is None:
        env_file = Path(".env")
        if env_file.exists():
            m = re.search(r"^ARGUS_ENV=(\S+)", env_file.read_text(), flags=re.M)
            value = m.group(1) if m else None
    return (value or "development").lower()


def main() -> int:
    raw = subprocess.run(["docker", "compose", "config", "--format", "json"], capture_output=True, text=True)
    if raw.returncode != 0:
        print(raw.stderr, file=sys.stderr)
        return 2
    config = json.loads(raw.stdout)
    env = env_name()
    found = violations(config)
    seeds = seed_violations(config)
    production = production_violations(config) if env == "production" else []
    if env == "production" and (found or seeds or production):
        print("Refusing to start: ARGUS_ENV=production is unsafe:", *found, *seeds, sep="\n  - ", file=sys.stderr)
        if production:
            print(*production, sep="\n  - ", file=sys.stderr)
        if found:
            print("Remove docker-compose.debug.yml from the compose command.", file=sys.stderr)
        if seeds:
            print("Set SEED_DEMO_USERS=false in .env and change or delete any existing demo account.", file=sys.stderr)
        return 1
    print(f"preflight ok (ARGUS_ENV={env}); published host ports: {sorted({p for _, p in published_ports(config)})}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
