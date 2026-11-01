# Notifications operations

ARGUS always stores alerts in the application inbox. Email and SMS are optional
delivery channels and never include names, phone numbers, case details, or
report contents. A delivery message only tells the recipient how many new
alerts are waiting and directs them to sign in.

## Configuration

Set these values in `ARGUS-Pipeline/.env`, then restart the API and worker:

| Variable | Purpose |
|---|---|
| `SMTP_HOST` | SMTP server hostname. Empty disables email delivery. |
| `SMTP_PORT` | SMTP submission port, normally `587`. |
| `SMTP_USER` / `SMTP_PASSWORD` | SMTP credentials, when required. |
| `SMTP_FROM` | Sender address. Use an address authorised by the SMTP server. |
| `SMTP_STARTTLS` | Use STARTTLS on the SMTP connection; keep `true` unless the server requires otherwise. |
| `SMS_WEBHOOK_URL` | HTTPS endpoint for the approved SMS gateway. Empty disables SMS delivery. |
| `SMS_WEBHOOK_TOKEN` | Bearer token for the SMS gateway. Keep it in Vault in production. |
| `NOTIFY_DIGEST_MINUTES` | Minimum interval between messages to one person on one channel. |
| `NOTIFY_INTERVAL_SECONDS` | Worker polling interval for pending deliveries. |

Configure a person's email address, phone number, and channel opt-in from the
Security page or the administrator account workflow. Do not put recipient
addresses or gateway credentials in source code.

## Verification

1. Configure a test recipient and enable exactly one channel.
2. Create a test alert or watch rule in a disposable environment.
3. Confirm the message contains only the alert count and sign-in instruction.
4. Confirm the notification appears as `sent` in Admin > Activity & access.
5. Test an invalid recipient or unavailable gateway and confirm the record is
   marked `failed` and later retried with backoff.
6. Review `GET /api/v1/admin/notification-health` as an administrator.

Do not run delivery tests against live case data. Delivery records are
operational evidence and should be retained under the organisation's approved
retention policy.
