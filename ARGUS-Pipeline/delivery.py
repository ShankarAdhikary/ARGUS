"""Sending the email / SMS queued by inbox.create_alert.

PRIVACY: email and SMS cross networks and phones the organisation does not control, so a message only says that something needs attention
("You have 2 new alerts in ARGUS. Sign in to view them.") and never names a person, phone, case or place. Details stay inside the app.

One message per person per channel per NOTIFY_DIGEST_MINUTES: everything pending for them is folded into a single digest. Failures are retried
with exponential back-off, then marked failed. A channel that is not configured marks its messages 'skipped' (visible to administrators).
"""

from __future__ import annotations

import json
import logging
import smtplib
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Optional

import config
from db import get_cursor

logger = logging.getLogger("argus.delivery")
MAX_ATTEMPTS = 5


def retry_delay(attempts: int) -> timedelta:
    """Wait before attempt number attempts+1: 1, 2, 4, 8 minutes (capped at 30)."""
    return timedelta(minutes=min(2 ** max(attempts - 1, 0), 30))


def digest_text(n: int, base_url: str) -> tuple[str, str]:
    """(subject, body). Deliberately contentless."""
    noun = "alert" if n == 1 else "alerts"
    return (f"ARGUS: you have {n} new {noun}", f"You have {n} new {noun} in ARGUS. Sign in to view {'it' if n == 1 else 'them'}: {base_url}/alerts")


def sms_text(n: int) -> str:
    return f"ARGUS: {n} new alert{'s' if n != 1 else ''}. Sign in to view."


def email_configured() -> bool:
    return bool(config.SMTP_HOST) and not config.POLICE_MODE


def sms_configured() -> bool:
    return bool(config.SMS_WEBHOOK_URL) and not config.POLICE_MODE


def send_email(to: str, subject: str, body: str) -> None:
    if config.POLICE_MODE:
        raise RuntimeError("Outbound email is disabled in police mode")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, to, subject
    msg.set_content(body)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as smtp:
        if config.SMTP_STARTTLS:
            smtp.starttls(context=ssl.create_default_context())
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)


def send_sms(to: str, message: str) -> None:
    if config.POLICE_MODE:
        raise RuntimeError("Outbound SMS is disabled in police mode")
    req = urllib.request.Request(config.SMS_WEBHOOK_URL, data=json.dumps({"to": to, "message": message}).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    if config.SMS_WEBHOOK_TOKEN:
        req.add_header("Authorization", f"Bearer {config.SMS_WEBHOOK_TOKEN}")
    with urllib.request.urlopen(req, timeout=15) as resp:        # noqa: S310  (operator-configured URL)
        if resp.status >= 300:
            raise RuntimeError(f"SMS gateway answered {resp.status}")


def process_outbox(limit: int = 200, now: Optional[datetime] = None) -> dict:
    """Send what is due. Returns counts {sent, failed, skipped, deferred}. Safe to run from several processes (SKIP LOCKED)."""
    now = now or datetime.now(timezone.utc)
    counts = {"sent": 0, "failed": 0, "skipped": 0, "deferred": 0}
    with get_cursor(commit=True) as cur:
        cur.execute(
            "SELECT * FROM notifications WHERE status = 'pending' AND next_attempt_at <= %s ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED",
            (now, limit),
        )
        rows = cur.fetchall()
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in rows:
            groups.setdefault((r["user_id"], r["channel"]), []).append(r)
        window = timedelta(minutes=config.NOTIFY_DIGEST_MINUTES)
        for (user_id, channel), items in groups.items():
            ids = [r["notification_id"] for r in items]
            configured = email_configured() if channel == "email" else sms_configured()
            if not configured:
                cur.execute("UPDATE notifications SET status = 'skipped', last_error = %s WHERE notification_id = ANY(%s::uuid[])", (f"{channel} is not configured", ids))
                counts["skipped"] += len(ids)
                continue
            cur.execute("SELECT active, email, phone, notify_email, notify_sms FROM users WHERE user_id::text = %s", (user_id,))
            user = cur.fetchone()
            target = (user or {}).get("email" if channel == "email" else "phone")
            opted = (user or {}).get("notify_email" if channel == "email" else "notify_sms")
            if not user or not user.get("active") or not target or not opted:           # preferences changed since it was queued
                cur.execute("UPDATE notifications SET status = 'skipped', last_error = 'recipient no longer reachable on this channel' WHERE notification_id = ANY(%s::uuid[])", (ids,))
                counts["skipped"] += len(ids)
                continue
            cur.execute("SELECT max(sent_at) AS last FROM notifications WHERE user_id = %s AND channel = %s AND status = 'sent'", (user_id, channel))
            last = cur.fetchone()["last"]
            if last and now - last < window:
                counts["deferred"] += len(ids)                                           # folded into the next digest
                continue
            try:
                if channel == "email":
                    send_email(target, *digest_text(len(ids), config.PUBLIC_BASE_URL))
                else:
                    send_sms(target, sms_text(len(ids)))
            except Exception as exc:                                        # only the SEND is guarded: a database error must surface, not be retried
                logger.warning("delivery to %s via %s failed: %s", user_id, channel, type(exc).__name__)
                for r in items:
                    attempts = r["attempts"] + 1
                    if attempts >= MAX_ATTEMPTS:
                        cur.execute("UPDATE notifications SET status = 'failed', attempts = %s, last_error = %s WHERE notification_id = %s", (attempts, type(exc).__name__, r["notification_id"]))
                        counts["failed"] += 1
                    else:
                        cur.execute("UPDATE notifications SET attempts = %s, last_error = %s, next_attempt_at = %s WHERE notification_id = %s",
                                    (attempts, type(exc).__name__, now + retry_delay(attempts), r["notification_id"]))
                        counts["deferred"] += 1
            else:
                cur.execute("UPDATE notifications SET status = 'sent', sent_at = %s, attempts = attempts + 1, last_error = NULL WHERE notification_id = ANY(%s::uuid[])", (now, ids))
                counts["sent"] += len(ids)
    return counts
