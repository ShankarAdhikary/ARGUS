"""Account rules shared by the API (user management, password change) and scripts/bootstrap_admin.py.

Pure functions: no database, no configuration, so they are cheap to test exhaustively.
"""

from __future__ import annotations

import re
import secrets
import string

ROLES = ("admin", "supervisor", "analyst", "investigator")
MIN_PASSWORD_LENGTH = 14
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{2,63}$")
_SYMBOLS = "!@#$%^&*()-_=+[]{}:,.?"


class PolicyError(Exception):
    """A refusal the caller can act on; the message is shown as is."""


def password_problems(password: str, employee_id: str, name: str, banned: set[str]) -> list[str]:
    problems = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"must be at least {MIN_PASSWORD_LENGTH} characters")
    classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if classes < 3:
        problems.append("must mix at least three of: lower case, upper case, digits, symbols")
    lowered = password.lower()
    if password in banned or lowered in {b.lower() for b in banned}:
        problems.append("is a published demo password")
    if employee_id.lower() in lowered:
        problems.append("must not contain the employee ID")
    for part in re.split(r"\W+", name.lower()):
        if len(part) >= 4 and part in lowered:
            problems.append("must not contain part of the person's name")
            break
    if len(set(password)) < 6:
        problems.append("is too repetitive")
    return problems


def generate_password(length: int = 20) -> str:
    """Random, with at least one character of every class, drawn with `secrets`."""
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, _SYMBOLS]
    chars = [secrets.choice(p) for p in pools] + [secrets.choice("".join(pools)) for _ in range(length - len(pools))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def validate_identity(employee_id: str, name: str, demo_ids: set[str]) -> None:
    if not _ID_RE.fullmatch(employee_id):
        raise PolicyError("Employee ID must be 3-64 characters: letters, digits, '.', '_', '@' or '-', starting with a letter or digit.")
    if employee_id.lower() in {d.lower() for d in demo_ids}:
        raise PolicyError(f"{employee_id!r} is a published demo account ID; choose a real one.")
    if not 2 <= len(name.strip()) <= 100:
        raise PolicyError("Full name must be 2-100 characters.")


_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
_PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")


def normalise_email(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if len(v) > 254 or not _EMAIL_RE.match(v):
        raise PolicyError("That is not a valid email address.")
    return v.lower()


def normalise_phone(value: str | None) -> str | None:
    """Digits with an optional leading +, 7-15 of them (spaces, dashes and brackets are tolerated and removed)."""
    v = re.sub(r"[\s\-()]", "", (value or "").strip())
    if not v:
        return None
    if not _PHONE_RE.match(v):
        raise PolicyError("That is not a valid phone number (use digits, with an optional leading +).")
    return v
