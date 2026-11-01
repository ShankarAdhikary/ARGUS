"""Create the first real administrator (or any officer account) on a production database.

Production has no demo accounts (SEED_DEMO_USERS must be false) and the API has no user-management endpoint yet, so this is how
accounts are created. Run it inside the api container, where the database credentials already are:

    docker compose exec api python scripts/bootstrap_admin.py --employee-id NCRB-ADM-0001 --name "A. Kumar" --generate-password
    docker compose exec -it api python scripts/bootstrap_admin.py --employee-id NCRB-INV-0042 --name "R. Verma" \\
        --role investigator --jurisdiction "Central District"

* The password is never taken from a command-line argument or the environment (shell history, process lists). Either type it at
  the prompt, or use --generate-password: a strong random one is printed ONCE; hand it over securely and have it changed.
* Refuses weak passwords, the published demo passwords and the demo employee IDs.
* Creating an admin when one already exists needs --allow-additional.
* In production it refuses to create a role that is not in MFA_REQUIRED_ROLES: that account would otherwise sign in with a
  password alone. A required role is made to enrol an authenticator app at its first sign-in.
* Every creation is written to the tamper-evident audit log.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # app root: account_policy, config, db

from account_policy import (  # noqa: E402  (shared with the API: see account_policy.py)
    MIN_PASSWORD_LENGTH, ROLES, PolicyError, generate_password, password_problems, validate_identity,
)

BootstrapError = PolicyError


def create_account(cur, *, employee_id: str, name: str, role: str, jurisdiction: str, password: str, password_hasher) -> str:
    """Insert the user and return its id. `cur` is a database cursor (dict rows)."""
    password_hash, salt = password_hasher(password)
    cur.execute(
        "INSERT INTO users (employee_id, password_hash, salt, full_name, role, jurisdiction) VALUES (%s, %s, %s, %s, %s, %s) RETURNING user_id",
        (employee_id, password_hash, salt, name.strip(), role, jurisdiction),
    )
    return str(cur.fetchone()["user_id"])


def check_environment(role: str, *, dev_mode: bool, sso_enabled: bool, mfa_roles: list[str]) -> list[str]:
    """Raises BootstrapError for a setup that must not proceed; returns warnings for ones that may."""
    if sso_enabled:
        raise BootstrapError("Single sign-on (KEYCLOAK_URL) is on: local sign-in is disabled, so a local account could not be used. Create the user in Keycloak.")
    warnings = []
    if role not in mfa_roles:
        message = f"Role {role!r} is not in MFA_REQUIRED_ROLES, so this account could sign in with a password alone."
        if not dev_mode:
            raise BootstrapError(message + " Set MFA_REQUIRED_ROLES (e.g. admin,supervisor,analyst,investigator) and restart the api first.")
        warnings.append(message)
    return warnings


def check_existing(cur, employee_id: str, role: str, allow_additional: bool) -> None:
    cur.execute("SELECT 1 FROM users WHERE lower(employee_id) = lower(%s)", (employee_id,))
    if cur.fetchone():
        raise BootstrapError(f"An account with employee ID {employee_id!r} already exists.")
    if role == "admin" and not allow_additional:
        cur.execute("SELECT employee_id FROM users WHERE role = 'admin' ORDER BY created_at")
        admins = [r["employee_id"] for r in cur.fetchall()]
        if admins:
            raise BootstrapError("Administrator(s) already exist (" + ", ".join(admins) + "). Add --allow-additional to create another.")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--employee-id", required=True)
    p.add_argument("--name", required=True, help="full name as it should appear in the audit log")
    p.add_argument("--role", choices=ROLES, default="admin")
    p.add_argument("--jurisdiction", default=None, help="default: National for admin, otherwise required")
    p.add_argument("--generate-password", action="store_true", help="generate a strong password and print it once")
    p.add_argument("--allow-additional", action="store_true", help="create an administrator even though one already exists")
    args = p.parse_args(argv)
    if args.jurisdiction is None:
        if args.role == "admin":
            args.jurisdiction = "National"
        else:
            p.error("--jurisdiction is required for non-admin roles (it limits what the officer can see)")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Run as `python scripts/bootstrap_admin.py`, only scripts/ is on the path: add the app root so `config` and `db` import.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    # Imported here so the helpers above can be tested without a database or the API's configuration.
    import config
    import db
    from audit import log_action
    from auth_security import hash_password
    from demo_guard import demo_passwords

    try:
        validate_identity(args.employee_id, args.name, {u[0] for u in db.DEMO_USERS})
        for warning in check_environment(args.role, dev_mode=config._DEV_MODE, sso_enabled=bool(config.KEYCLOAK_URL), mfa_roles=config.MFA_REQUIRED_ROLES):
            print(f"warning: {warning}", file=sys.stderr)
        banned = demo_passwords() | {"password", "changeme", "admin123", "letmein"}
        if args.generate_password:
            password = generate_password()
        else:
            if not sys.stdin.isatty():
                raise BootstrapError("No terminal for the password prompt: run with `exec -it`, or use --generate-password.")
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Repeat password: "):
                raise BootstrapError("The passwords do not match.")
            problems = password_problems(password, args.employee_id, args.name, banned)
            if problems:
                raise BootstrapError("Password " + "; ".join(problems) + ".")
        db.init_db()
        with db.get_cursor(commit=True) as cur:
            check_existing(cur, args.employee_id, args.role, args.allow_additional)
            user_id = create_account(cur, employee_id=args.employee_id, name=args.name, role=args.role,
                                     jurisdiction=args.jurisdiction, password=password, password_hasher=hash_password)
        log_action({"full_name": f"bootstrap_admin.py (operator {os.getenv('USER') or 'unknown'})", "role": "system"}, action="bootstrap_account",
                   resource=f"user:{args.employee_id}", extra={"role": args.role, "jurisdiction": args.jurisdiction, "user_id": user_id})
    except BootstrapError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"Created {args.role} {args.employee_id!r} ({args.name.strip()}), jurisdiction {args.jurisdiction!r}.", file=sys.stderr)
    if args.generate_password:
        print("Generated password (shown once; deliver it securely and have it changed):", file=sys.stderr)
        print(password)
    if args.role in config.MFA_REQUIRED_ROLES:
        print("At first sign-in this account must enrol an authenticator app and save the recovery codes.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
