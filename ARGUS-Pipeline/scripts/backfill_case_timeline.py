"""Give cases that pre-date the timeline a starting history: when each was opened, each note, and each pinned entity, at their
original times and by their original authors. Only cases with no timeline events at all are touched, and every row is marked
`backfilled`, so nothing is invented. Safe to re-run.

    docker compose exec api python scripts/backfill_case_timeline.py
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db import get_cursor  # noqa: E402

MARK = {"backfilled": True}


def main() -> None:
    cases = notes = pins = 0
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT case_id, fir_number, opened_at FROM cases c WHERE NOT EXISTS (SELECT 1 FROM case_events e WHERE e.case_id = c.case_id)")
        todo = cur.fetchall()
        for c in todo:
            cid = str(c["case_id"])
            def add(kind, actor, when, detail):
                cur.execute("INSERT INTO case_events (case_id, event_type, actor, actor_id, detail, occurred_at) VALUES (%s, %s, %s, '', %s::jsonb, %s)",
                            (cid, kind, actor or "system", json.dumps({**MARK, **detail}, sort_keys=True, default=str), when))
            add("created", "system", c["opened_at"], {"fir_number": c["fir_number"]}); cases += 1
            cur.execute("SELECT author, created_at FROM case_notes WHERE case_id = %s", (cid,))
            for n in cur.fetchall():
                add("note_added", n["author"], n["created_at"], {}); notes += 1
            cur.execute("SELECT entity_type, entity_value, linked_by, linked_at FROM case_entity_links WHERE case_id = %s", (cid,))
            for l in cur.fetchall():
                add("entity_pinned", l["linked_by"], l["linked_at"], {"entity_type": l["entity_type"], "entity_value": l["entity_value"]}); pins += 1
    print(f"{cases} case(s) given a starting timeline ({notes} notes, {pins} pinned entities).")


if __name__ == "__main__":
    main()
