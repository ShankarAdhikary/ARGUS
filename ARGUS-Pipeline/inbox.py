"""The in-app inbox (the `alerts` table) and the decision to also send an email or SMS.

Every alert belongs to one person (owner_id). Creating one is idempotent per (owner, dedupe_key), so a rule that keeps matching does not
flood the inbox. An email/SMS is queued only when the person opted in (users.notify_email / notify_sms), has a contact on file, and either
the rule asked for that channel or the alert is high severity. What is sent is generic text (delivery.py).
"""

from __future__ import annotations

import logging
from typing import Iterable, Optional

from db import get_cursor

logger = logging.getLogger("argus.inbox")
KINDS = ("watch", "burner_phone", "pattern", "saved_search", "case_assigned", "case_due", "deadline", "merge_decided", "system")
SEVERITIES = ("normal", "high")


def channels_for(user: dict, *, severity: str, rule_channels: Iterable[str] = ()) -> list[str]:
    """Which of 'email'/'sms' to use for this alert: opted in + contact on file + (asked for by the rule, or high severity)."""
    wanted = set(rule_channels)
    out = []
    if user.get("active", True):
        if user.get("notify_email") and user.get("email") and ("email" in wanted or severity == "high"):
            out.append("email")
        if user.get("notify_sms") and user.get("phone") and ("sms" in wanted or severity == "high"):
            out.append("sms")
    return out


def create_alert(cur, *, owner_id: Optional[str], kind: str, title: str, message: str, link: Optional[str] = None, severity: str = "normal",
                 rule_id: Optional[str] = None, entity_value: Optional[str] = None, dedupe_key: Optional[str] = None,
                 rule_channels: Iterable[str] = ()) -> Optional[str]:
    """Insert an alert and queue its email/SMS. Returns the alert id, or None when it was a duplicate. Runs in the caller's transaction."""
    if kind not in KINDS or severity not in SEVERITIES:
        raise ValueError("unknown alert kind or severity")
    cur.execute(
        """
        INSERT INTO alerts (owner_id, rule_id, kind, title, message, entity_value, link, severity, dedupe_key)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (owner_id, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
        RETURNING alert_id
        """,
        (owner_id, rule_id, kind, title, message, entity_value, link, severity, dedupe_key),
    )
    row = cur.fetchone()
    if not row:
        return None
    alert_id = str(row["alert_id"])
    if owner_id:
        cur.execute("SELECT active, email, phone, notify_email, notify_sms FROM users WHERE user_id::text = %s", (owner_id,))
        user = cur.fetchone()
        for channel in channels_for(user, severity=severity, rule_channels=rule_channels) if user else []:
            cur.execute("INSERT INTO notifications (user_id, channel, alert_id) VALUES (%s, %s, %s)", (owner_id, channel, alert_id))
    return alert_id


def notify_user(user_id: Optional[str], *, kind: str, title: str, message: str, link: Optional[str] = None, severity: str = "normal",
                dedupe_key: Optional[str] = None) -> None:
    """Best-effort notification for something that happened to a person (assigned a case, merge decided...). Never raises."""
    if not user_id:
        return
    try:
        with get_cursor(commit=True) as cur:
            create_alert(cur, owner_id=str(user_id), kind=kind, title=title, message=message, link=link, severity=severity, dedupe_key=dedupe_key)
    except Exception:
        logger.warning("could not notify %s (%s)", user_id, kind, exc_info=True)
