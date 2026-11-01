"""Tamper evidence for exported reports.

Every export gets an id; the SHA-256 of the exact bytes handed to the officer and an HMAC-SHA256 over (id, case, hash, time) are recorded on the
server. Later, anyone holding a copy can upload it to /reports/verify: if its hash is on record the file is byte-for-byte what ARGUS produced, for
that case, for that person, at that time; if even one byte differs there is no match. The HMAC key is derived from the server's JWT secret, so only
this deployment can produce a signature that verifies. (This is tamper evidence, not a public-key signature: a third party cannot verify it
without asking this server.)
"""

from __future__ import annotations

import hashlib
import hmac

from config import JWT_SECRET

_PURPOSE = b"argus-report-signature-v1"


def _key() -> bytes:
    return hmac.new(JWT_SECRET.encode("utf-8"), _PURPOSE, hashlib.sha256).digest()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _message(export_id: str, case_id: str, sha256: str, exported_at: str) -> bytes:
    return "|".join((export_id, case_id, sha256, exported_at)).encode("utf-8")


def sign(export_id: str, case_id: str, sha256: str, exported_at: str) -> str:
    return hmac.new(_key(), _message(export_id, case_id, sha256, exported_at), hashlib.sha256).hexdigest()


def verify(signature: str, export_id: str, case_id: str, sha256: str, exported_at: str) -> bool:
    return hmac.compare_digest(sign(export_id, case_id, sha256, exported_at), signature or "")
