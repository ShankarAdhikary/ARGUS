"""Postgres access layer for the ARGUS platform track (auth, cases, audit,
alerts, pattern feedback). Uses a small psycopg2 connection pool and plain
SQL — no ORM, matching the rest of the codebase's lightweight style.
"""

import os
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import psycopg2.extras
from psycopg2.pool import SimpleConnectionPool

from auth_security import hash_password
from request_context import CROSS_JURISDICTION_ROLES, STATEWIDE_JURISDICTIONS, get_request_user
from config import (
    POSTGRES_DB,
    POSTGRES_HOST,
    POSTGRES_PASSWORD,
    POSTGRES_PORT,
    POSTGRES_USER,
)

_pool: SimpleConnectionPool | None = None
# Set once init_db has created the restricted role and policies; until then requests run without the role switch.
_rls_ready = False
RLS_ROLE = "argus_rls"


def get_pool() -> SimpleConnectionPool:
    global _pool
    if _pool is None:
        _pool = SimpleConnectionPool(
            1,
            10,
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            dbname=POSTGRES_DB,
        )
    return _pool


@contextmanager
def get_cursor(commit: bool = False):
    """Yields a RealDictCursor from a pooled connection, returning it on exit.

    Every call ends its transaction (commit or rollback) so nothing is left open on a pooled connection.
    For an authenticated request, the transaction runs as the restricted `argus_rls` role with the caller's
    role and jurisdiction set, so the row-level-security policies decide which cases are visible. Work with no
    request behind it (start-up, login, the ingest worker) runs as the trusted service user.
    """
    pool = get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            caller = get_request_user()
            if caller is not None and _rls_ready:
                # LOCAL settings vanish at commit/rollback, so they cannot leak to the next request on this connection.
                cur.execute(f"SET LOCAL ROLE {RLS_ROLE}")
                cur.execute(
                    "SELECT set_config('app.role', %s, true), set_config('app.jurisdiction', %s, true)",
                    (caller["role"], caller["jurisdiction"]),
                )
            yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('investigator', 'analyst', 'supervisor', 'admin')),
    jurisdiction TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_secret TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_last_step BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_recovery JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS cases (
    case_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    fir_number TEXT NOT NULL,
    jurisdiction TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'under_review', 'closed')),
    is_sensitive BOOLEAN NOT NULL DEFAULT FALSE,
    sensitivity_reason TEXT,
    category TEXT,
    opened_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Case management: assignment, due date, priority (case_lifecycle_api.py).
ALTER TABLE cases ADD COLUMN IF NOT EXISTS assigned_to_id TEXT;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS assigned_to TEXT;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS due_date DATE;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high', 'urgent'));
ALTER TABLE cases ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS cases_assigned_idx ON cases (assigned_to_id) WHERE assigned_to_id IS NOT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS deactivated_by TEXT;

CREATE TABLE IF NOT EXISTS case_entity_links (
    id SERIAL PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    linked_by TEXT NOT NULL,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, entity_type, entity_value)
);

CREATE TABLE IF NOT EXISTS case_notes (
    note_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    author TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- What happened on a case, in order. Append-only for the application role (see the REVOKE in the RLS block).
CREATE TABLE IF NOT EXISTS case_events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    actor_id TEXT,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS case_events_case_idx ON case_events (case_id, occurred_at DESC);

-- Dates that must not be missed on a case (charge-sheet, hearings, notices, bank-freeze requests).
CREATE TABLE IF NOT EXISTS case_deadlines (
    deadline_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('chargesheet', 'court_hearing', 'notice', 'bank_freeze', 'other')),
    title TEXT NOT NULL,
    due_on DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'cancelled')),
    note TEXT,
    created_by TEXT NOT NULL,
    created_by_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_by TEXT,
    closed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS case_deadlines_case_idx ON case_deadlines (case_id, due_on);
CREATE INDEX IF NOT EXISTS case_deadlines_pending_idx ON case_deadlines (due_on) WHERE status = 'pending';

-- The case diary: dated entries that are never edited or deleted once written.
CREATE TABLE IF NOT EXISTS case_diary (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    entry_date DATE NOT NULL,
    content TEXT NOT NULL,
    author TEXT NOT NULL,
    author_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS case_diary_case_idx ON case_diary (case_id, entry_date DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource TEXT NOT NULL,
    justification TEXT,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    previous_hash TEXT,
    record_hash TEXT
);

ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS previous_hash TEXT;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS record_hash TEXT;
CREATE INDEX IF NOT EXISTS audit_log_occurred_at_idx ON audit_log (occurred_at);

ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS details JSONB;

-- Audit log is append-only: the only permitted UPDATE fills a NULL record_hash.
CREATE OR REPLACE FUNCTION audit_log_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND OLD.record_hash IS NULL AND NEW.record_hash IS NOT NULL
       AND (OLD.audit_id, OLD.user_full_name, OLD.role, OLD.action, OLD.resource, OLD.justification, OLD.occurred_at, OLD.previous_hash, OLD.details)
           IS NOT DISTINCT FROM
           (NEW.audit_id, NEW.user_full_name, NEW.role, NEW.action, NEW.resource, NEW.justification, NEW.occurred_at, NEW.previous_hash, NEW.details)
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'audit_log is append-only (% blocked)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_row_guard ON audit_log;
CREATE TRIGGER audit_log_row_guard BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_guard();
DROP TRIGGER IF EXISTS audit_log_truncate_guard ON audit_log;
CREATE TRIGGER audit_log_truncate_guard BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_guard();

CREATE TABLE IF NOT EXISTS resolution_decisions (
    decision_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    candidate TEXT NOT NULL,
    similarity DOUBLE PRECISION,
    decision TEXT NOT NULL CHECK (decision IN ('confirm_merge', 'reject')),
    decided_by TEXT NOT NULL,
    note TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Proposals to treat two Suspect graph nodes (keyed by name) as one person. Proposal only: nothing is merged here.
CREATE TABLE IF NOT EXISTS merge_requests (
    merge_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    primary_suspect_id TEXT NOT NULL,
    duplicate_suspect_id TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 500),
    status TEXT NOT NULL DEFAULT 'pending_approval' CHECK (status IN ('pending_approval', 'approved', 'rejected')),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    CHECK (primary_suspect_id <> duplicate_suspect_id)
);
CREATE INDEX IF NOT EXISTS merge_requests_case_idx ON merge_requests (case_id, created_at DESC);
-- Approval workflow (merge_api.py): who proposed (by id, so a person cannot approve their own), who decided, and reversal.
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS created_by_id TEXT;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS decided_by TEXT;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS decided_by_id TEXT;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS decided_at TIMESTAMPTZ;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS decision_note TEXT;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS reverted_by TEXT;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS reverted_at TIMESTAMPTZ;
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS revert_note TEXT;
ALTER TABLE merge_requests DROP CONSTRAINT IF EXISTS merge_requests_status_check;
ALTER TABLE merge_requests ADD CONSTRAINT merge_requests_status_check CHECK (status IN ('pending_approval', 'approved', 'rejected', 'reverted'));

CREATE TABLE IF NOT EXISTS alert_rules (
    rule_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_value TEXT NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id UUID REFERENCES alert_rules(rule_id) ON DELETE CASCADE,
    entity_value TEXT NOT NULL,
    message TEXT NOT NULL,
    triggered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_status BOOLEAN NOT NULL DEFAULT FALSE
);

-- Alerts and rules belong to a person (alerts_api.py). Rows from before ownership existed have owner_id NULL: only cross-jurisdiction roles see them.
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS name TEXT;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS rule_type TEXT NOT NULL DEFAULT 'entity';
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS params JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS owner_id TEXT;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS owner_role TEXT;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS owner_jurisdiction TEXT;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS notify_email BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS notify_sms BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE alert_rules ADD COLUMN IF NOT EXISTS last_evaluated_at TIMESTAMPTZ;
ALTER TABLE alert_rules ALTER COLUMN entity_value DROP NOT NULL;
ALTER TABLE alert_rules DROP CONSTRAINT IF EXISTS alert_rules_rule_type_check;
ALTER TABLE alert_rules ADD CONSTRAINT alert_rules_rule_type_check CHECK (rule_type IN ('entity', 'burner_phone', 'pattern', 'saved_search'));
CREATE INDEX IF NOT EXISTS alert_rules_owner_idx ON alert_rules (owner_id);
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS owner_id TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'watch';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS title TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS link TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS severity TEXT NOT NULL DEFAULT 'normal';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS dedupe_key TEXT;
ALTER TABLE alerts ALTER COLUMN entity_value DROP NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS alerts_dedupe_idx ON alerts (owner_id, dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS alerts_owner_idx ON alerts (owner_id, triggered_at DESC);
ALTER TABLE users ADD COLUMN IF NOT EXISTS notify_email BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS notify_sms BOOLEAN NOT NULL DEFAULT false;

-- Outbox for email / SMS. Content is generic by design (delivery.py): a message says THAT something needs attention, never WHAT.
CREATE TABLE IF NOT EXISTS notifications (
    notification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('email', 'sms')),
    alert_id UUID,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed', 'skipped')),
    attempts INT NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS notifications_pending_idx ON notifications (next_attempt_at) WHERE status = 'pending';

-- Saved searches re-run on a schedule (as their owner, limited to the owner's jurisdiction) and alert when NEW results appear.
CREATE TABLE IF NOT EXISTS saved_searches (
    search_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id TEXT NOT NULL,
    owner_role TEXT,
    owner_jurisdiction TEXT,
    name TEXT NOT NULL,
    query TEXT NOT NULL,
    notify BOOLEAN NOT NULL DEFAULT false,
    seen_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_run_at TIMESTAMPTZ,
    last_count INT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS saved_searches_owner_idx ON saved_searches (owner_id);

-- Private lists of entities to watch. An item appearing in newly ingested data alerts the list's owner.
CREATE TABLE IF NOT EXISTS watchlists (
    watchlist_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (owner_id, name)
);
CREATE TABLE IF NOT EXISTS watchlist_items (
    item_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    watchlist_id UUID NOT NULL REFERENCES watchlists(watchlist_id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    entity_key TEXT GENERATED ALWAYS AS (lower(entity_value)) STORED,
    note TEXT,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (watchlist_id, entity_type, entity_key)
);
CREATE INDEX IF NOT EXISTS watchlist_items_key_idx ON watchlist_items (entity_key);

-- Every report handed to an officer: who, when, which template, and the SHA-256 + HMAC of the exact bytes (report_signing.py). Append-only.
CREATE TABLE IF NOT EXISTS report_exports (
    export_id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    exported_by TEXT NOT NULL,
    exported_by_id TEXT,
    exported_at TIMESTAMPTZ NOT NULL,
    template TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('pdf', 'docx')),
    sections JSONB NOT NULL DEFAULT '[]'::jsonb,
    sha256 TEXT NOT NULL,
    signature TEXT NOT NULL,
    size_bytes INT NOT NULL,
    justification TEXT
);
CREATE INDEX IF NOT EXISTS report_exports_case_idx ON report_exports (case_id, exported_at DESC);
CREATE INDEX IF NOT EXISTS report_exports_sha_idx ON report_exports (sha256);

CREATE TABLE IF NOT EXISTS pattern_feedback (
    pattern_id TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    review_note TEXT,
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

DEMO_USERS = [
    # employee_id, password, full_name, role, jurisdiction
    ("admin@demo.com", "password123", "Demo Administrator", "admin", "National"),
    ("INV001", "demo123", "Rahul Verma", "investigator", "Central District"),
    ("ANL001", "demo123", "Ayesha Khan", "analyst", "State HQ"),
    ("SUP001", "demo123", "D. Iyer", "supervisor", "State HQ"),
    ("ADM001", "demo123", "System Admin", "admin", "National"),
]


def _rls_sql() -> str:
    roles = ", ".join(f"'{r}'" for r in CROSS_JURISDICTION_ROLES)
    scopes = ", ".join(f"'{j}'" for j in STATEWIDE_JURISDICTIONS)
    caller_may_see = f"(jurisdiction = current_setting('app.jurisdiction', true) OR (current_setting('app.role', true) IN ({roles}) AND current_setting('app.jurisdiction', true) IN ({scopes})))"
    child = "EXISTS (SELECT 1 FROM cases c WHERE c.case_id = {table}.case_id)"  # inherits the cases policy
    return f"""
SELECT pg_advisory_xact_lock(724002);  -- API workers start together; apply the policies one at a time
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RLS_ROLE}') THEN
        CREATE ROLE {RLS_ROLE} NOLOGIN NOINHERIT;
    END IF;
END $$;
-- The service user may switch into the restricted role (a superuser can already; this covers ordinary owners).
GRANT {RLS_ROLE} TO CURRENT_USER;
GRANT USAGE ON SCHEMA public TO {RLS_ROLE};
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {RLS_ROLE};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {RLS_ROLE};
-- Tables with auto-numbered ids (e.g. case_entity_links) insert through a sequence.
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {RLS_ROLE};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {RLS_ROLE};
REVOKE DELETE, TRUNCATE ON audit_log FROM {RLS_ROLE};

-- Fail closed: with no app.role / app.jurisdiction set, current_setting(..., true) is NULL and no row matches.
ALTER TABLE cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE cases FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS cases_jurisdiction ON cases;
CREATE POLICY cases_jurisdiction ON cases USING {caller_may_see} WITH CHECK {caller_may_see};

ALTER TABLE case_entity_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_entity_links FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_entity_links_scope ON case_entity_links;
CREATE POLICY case_entity_links_scope ON case_entity_links USING ({child.format(table='case_entity_links')}) WITH CHECK ({child.format(table='case_entity_links')});

ALTER TABLE case_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_notes FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_notes_scope ON case_notes;
CREATE POLICY case_notes_scope ON case_notes USING ({child.format(table='case_notes')}) WITH CHECK ({child.format(table='case_notes')});

ALTER TABLE case_deadlines ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_deadlines FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_deadlines_scope ON case_deadlines;
CREATE POLICY case_deadlines_scope ON case_deadlines USING ({child.format(table='case_deadlines')}) WITH CHECK ({child.format(table='case_deadlines')});
REVOKE DELETE, TRUNCATE ON case_deadlines FROM {RLS_ROLE};

ALTER TABLE case_diary ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_diary FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_diary_scope ON case_diary;
CREATE POLICY case_diary_scope ON case_diary USING ({child.format(table='case_diary')}) WITH CHECK ({child.format(table='case_diary')});
REVOKE UPDATE, DELETE, TRUNCATE ON case_diary FROM {RLS_ROLE};

ALTER TABLE case_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_events_scope ON case_events;
CREATE POLICY case_events_scope ON case_events USING ({child.format(table='case_events')}) WITH CHECK ({child.format(table='case_events')});
REVOKE UPDATE, DELETE, TRUNCATE ON case_events FROM {RLS_ROLE};

ALTER TABLE fir_field_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE fir_field_reviews FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fir_field_reviews_scope ON fir_field_reviews;
CREATE POLICY fir_field_reviews_scope ON fir_field_reviews USING ({child.format(table='fir_field_reviews')}) WITH CHECK ({child.format(table='fir_field_reviews')});
REVOKE UPDATE, DELETE, TRUNCATE ON fir_field_reviews FROM {RLS_ROLE};

ALTER TABLE report_exports ENABLE ROW LEVEL SECURITY;
ALTER TABLE report_exports FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS report_exports_scope ON report_exports;
CREATE POLICY report_exports_scope ON report_exports USING ({child.format(table='report_exports')}) WITH CHECK ({child.format(table='report_exports')});
REVOKE UPDATE, DELETE, TRUNCATE ON report_exports FROM {RLS_ROLE};

ALTER TABLE merge_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE merge_requests FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS merge_requests_scope ON merge_requests;
CREATE POLICY merge_requests_scope ON merge_requests USING ({child.format(table='merge_requests')}) WITH CHECK ({child.format(table='merge_requests')});
"""


MIGRATIONS_DIR = Path(__file__).parent / "migrations"
SPLIT_MARKER = "-- migrate:split"


def apply_migrations() -> list[str]:
    """Apply migrations/NNN_*.sql in order (rollback files are skipped). Every file is idempotent, so this runs at each start.

    Runs on its own autocommit connection so `CREATE INDEX CONCURRENTLY` works. A file that fails (e.g. PostGIS is not
    installed in the database image) is logged and skipped so the rest of the platform still starts.
    """
    applied = []
    conn = psycopg2.connect(host=POSTGRES_HOST, port=POSTGRES_PORT, user=POSTGRES_USER, password=POSTGRES_PASSWORD, dbname=POSTGRES_DB)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(724003)")  # API workers start together
            try:
                for path in sorted(p for p in MIGRATIONS_DIR.glob("[0-9]*_*.sql") if not p.name.endswith(".rollback.sql")):
                    try:
                        for chunk in path.read_text().split(SPLIT_MARKER):
                            if any(line.strip() and not line.lstrip().startswith("--") for line in chunk.splitlines()):
                                cur.execute(chunk)
                        applied.append(path.name)
                    except Exception as exc:
                        print(f"[!] Migration {path.name} failed and was skipped: {exc}")
            finally:
                cur.execute("SELECT pg_advisory_unlock(724003)")
    finally:
        conn.close()
    return applied


INIT_LOCK = 724000


def init_db() -> None:
    """Runs `_init_db` while holding one session-level advisory lock.

    The API starts several uvicorn workers at once and each calls this. Without one lock around the whole thing their
    DDL (schema, migrations, RLS policies) deadlocks; with it the second worker simply waits and finds every step
    already done (all of them are idempotent).
    """
    import time

    conn = psycopg2.connect(host=POSTGRES_HOST, port=POSTGRES_PORT, user=POSTGRES_USER, password=POSTGRES_PASSWORD, dbname=POSTGRES_DB)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            # A blocking pg_advisory_lock call keeps a transaction snapshot open while it waits. CREATE INDEX
            # CONCURRENTLY in the first worker then waits for that snapshot, while the second worker waits for
            # the first worker's lock. Polling ends each statement before the next attempt and breaks that cycle.
            while True:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (INIT_LOCK,))
                if cur.fetchone()[0]:
                    break
                time.sleep(0.2)
            try:
                _init_db()
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", (INIT_LOCK,))
    finally:
        conn.close()


def _init_db() -> None:
    """Creates the platform schema and optionally seeds demo users.

    Demo user seeding only runs when the SEED_DEMO_USERS environment variable
    is explicitly set to "true". This prevents demo credentials from being
    created in production deployments that do not set the flag.
    """
    global _rls_ready
    _seed_demos = os.getenv("SEED_DEMO_USERS", "false").lower() == "true"
    with get_cursor(commit=True) as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")
        cur.execute(SCHEMA)
    apply_migrations()  # spatial + evidence tables; before the RLS grants below so the restricted role covers them
    with get_cursor(commit=True) as cur:
        if os.getenv("ENABLE_DB_RLS", "true").lower() == "true":
            cur.execute(_rls_sql())
            _rls_ready = True
        if _seed_demos:
            for employee_id, password, full_name, role, jurisdiction in DEMO_USERS:
                cur.execute("SELECT 1 FROM users WHERE employee_id = %s", (employee_id,))
                if cur.fetchone():
                    continue
                password_hash, salt = hash_password(password)
                cur.execute(
                    """
                    INSERT INTO users (employee_id, password_hash, salt, full_name, role, jurisdiction)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (employee_id, password_hash, salt, full_name, role, jurisdiction),
                )
