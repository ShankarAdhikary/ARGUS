# Operations features: what they do and how they are limited

**Accounts.** Admins create, edit, deactivate and unlock accounts and reset passwords or two-step verification (Admin > Accounts).
Temporary passwords are shown once and must be changed at first sign-in. You cannot change your own role or deactivate yourself, and the
last active admin is protected. Changing role, jurisdiction or active status ends the person's sessions. Not available in SSO mode
(accounts are managed in Keycloak).

**Merge approval.** Investigators propose that two records are the same person; supervisors approve, reject or revert in the Merge queue.
Approval adds an `ALIAS_OF` link to the graph; revert removes only that link. A proposer cannot approve their own proposal.

**Case lifecycle.** Status, assignee, priority, due date, bulk actions (up to 50) and an append-only timeline. Closing or reopening needs a
reason. Investigators may move cases between open and under review and claim or release their own; supervisors do everything else.

**Alerts and notifications.** Rules (for example "a phone with more than 10 callers in 7 days") run in the background every
`RULES_INTERVAL_SECONDS`, as the person who owns the rule, so they only see what that person may see. Alerts always appear in the app; email and
SMS are optional per person and contain only a count, never names or case details. Delivery failures retry with backoff (Admin > Activity & access).

**Financial accounts.** Accounts are linked to suspects by exact name (existing suspects only). Scoped officers see an account only when a
suspect in their jurisdiction holds it. Run `scripts/link_account_holders.py` once for existing data.

**Saved searches and watchlists.** Re-run on a schedule as their owner; new results raise an alert.

**Reports.** Brief, dossier or custom templates, PDF or DOCX, with a network snapshot. Each export is recorded with a SHA-256 and an HMAC
signature keyed from the server secret. This proves a file is unchanged since export; it is not a public-key signature, and anyone holding
the server secret could forge one. Labels in non-Latin scripts show as "?" in the snapshot image.

**Admin dashboards.** Audit search and CSV export (10 000 rows max, spreadsheet-formula-safe, and the export is itself audited), login
activity, dormant accounts, refusal counts per officer, a jurisdiction-by-role matrix, and per-case "who viewed this" for admins and supervisors.

**Deadlines, diary and My day.** Each case has a "Deadlines & diary" tab. Add the dates that must not be missed (charge-sheet, court hearing,
notice or summons, bank-freeze request) and get reminders 7, 3 and 1 day before, on the day, and when overdue. The 60/90-day buttons are
shortcuts counted from a date you choose, such as the date of arrest: confirm the date that applies to the offence, because ARGUS does not
decide it. The case diary is for dated entries; once saved they cannot be edited or deleted. The dashboard's "My day" panel lists what needs
you: deadlines due soon or overdue, overdue cases, changes others made on your cases, unread alerts, and merge proposals still waiting.
