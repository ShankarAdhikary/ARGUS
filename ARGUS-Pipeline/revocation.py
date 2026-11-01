"""Ending a person's existing sessions (deactivation, role change, password reset/change).

Session tokens are self-contained JWTs, so "log this person out" needs a marker: Redis holds, per user, the time before which tokens no
longer count. The marker lives only as long as the longest token could (JWT lifetime + a minute). If Redis is unreachable the check FAILS
OPEN (a sign-in outage is worse than a short delay in ending an old session); the account change itself is always recorded in the
database, and a deactivated account cannot sign in again.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import redis

from config import JWT_EXPIRE_MINUTES, REDIS_HOST, REDIS_PASSWORD, REDIS_PORT

logger = logging.getLogger("argus.revocation")
_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=1, password=REDIS_PASSWORD, socket_connect_timeout=1, socket_timeout=1)


def _key(user_id: str) -> str:
    return f"argus:revoked:{user_id}"


def revoke_user(user_id: str, now: Optional[int] = None) -> bool:
    """Invalidate every token issued to this user up to now. Returns False if Redis could not be reached."""
    try:
        _client.set(_key(str(user_id)), int(now if now is not None else time.time()), ex=JWT_EXPIRE_MINUTES * 60 + 60)
        return True
    except Exception:
        logger.warning("could not record the revocation of %s (Redis unreachable)", user_id, exc_info=True)
        return False


def is_revoked(user_id: str, issued_at: float) -> bool:
    """True when the token was issued at or before the user's revocation marker."""
    try:
        marker = _client.get(_key(str(user_id)))
    except Exception:
        return False                                  # fail open: see the module docstring
    if not isinstance(marker, (bytes, str, int, float)):
        return False
    try:
        return float(issued_at) <= float(marker)
    except (TypeError, ValueError):
        return False
