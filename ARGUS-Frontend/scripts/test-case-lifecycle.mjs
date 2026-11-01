// Checks for src/lib/caseLifecycle.ts: what the UI offers per role, due-date state, and timeline wording.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const L = await loadTs("caseLifecycle");

test("investigators move between open and under review only; supervisors anywhere; others see the current state", () => {
  assert.deepEqual(L.allowedStatuses("investigator", "open"), ["open", "under_review"]);
  assert.deepEqual(L.allowedStatuses("investigator", "under_review"), ["open", "under_review"]);
  assert.deepEqual(L.allowedStatuses("investigator", "closed"), ["closed"]);
  assert.deepEqual(L.allowedStatuses("supervisor", "closed"), ["open", "under_review", "closed"]);
  for (const role of ["analyst", "admin", undefined]) assert.deepEqual(L.allowedStatuses(role, "open"), ["open"]);
});

test("a reason is needed exactly when closing or reopening", () => {
  assert.equal(L.needsReason("open", "closed"), true);
  assert.equal(L.needsReason("under_review", "closed"), true);
  assert.equal(L.needsReason("closed", "open"), true);
  assert.equal(L.needsReason("open", "under_review"), false);
  assert.equal(L.needsReason("closed", "closed"), false);
});

test("urgent is a supervisor's call, in both directions", () => {
  assert.ok(!L.allowedPriorities("investigator", "normal").includes("urgent"));
  assert.deepEqual(L.allowedPriorities("investigator", "urgent"), ["urgent"]);
  assert.ok(L.allowedPriorities("supervisor", "low").includes("urgent"));
  assert.deepEqual(L.allowedPriorities("analyst", "high"), ["high"]);
});

test("role capability helpers match the server", () => {
  assert.deepEqual(["investigator", "supervisor", "analyst", "admin"].map(L.canEditCases), [true, true, false, false]);
  assert.deepEqual(["investigator", "supervisor", "analyst", "admin"].map(L.canAssignOthers), [false, true, false, false]);
});

test("daysUntil counts whole calendar days across month, year and leap boundaries", () => {
  assert.equal(L.daysUntil("2026-10-02", "2026-10-01"), 1);
  assert.equal(L.daysUntil("2026-09-30", "2026-10-01"), -1);
  assert.equal(L.daysUntil("2027-01-01", "2026-12-31"), 1);
  assert.equal(L.daysUntil("2028-03-01", "2028-02-28"), 2);
  assert.equal(L.daysUntil("2026-10-01", "2026-10-01"), 0);
});

test("due state: overdue, today, soon, later; closed cases and cases with no date are never urgent", () => {
  const today = "2026-10-01";
  const st = (due_date, status = "open") => L.dueState({ due_date, status }, today);
  assert.deepEqual(st(null), { kind: "none", days: 0 });
  assert.deepEqual(st("2026-09-20"), { kind: "overdue", days: -11 });
  assert.equal(st("2026-10-01").kind, "today");
  assert.equal(st("2026-10-04").kind, "soon");
  assert.equal(st("2026-10-05").kind, "later");
  assert.equal(st("2026-09-01", "closed").kind, "done");
});

test("localToday formats the local calendar date with zero padding", () => {
  assert.equal(L.localToday(new Date(2026, 0, 5, 23, 59)), "2026-01-05");
});

test("every event type has wording; unknown types still render", () => {
  const ev = (event_type, detail = {}) => ({ event_id: "e", event_type, actor: "A", detail, occurred_at: "2026-10-01T00:00:00Z" });
  assert.deepEqual(L.describeEvent(ev("status_changed", { from: "open", to: "closed", reason: "Filed" })), { key: "lifecycle.ev_status_changed", params: { from: "open", to: "closed", reason: "Filed" } });
  assert.equal(L.describeEvent(ev("due_date_changed", { from: "2026-10-01", to: null })).key, "lifecycle.ev_due_cleared");
  assert.equal(L.describeEvent(ev("due_date_changed", { from: null, to: "2026-10-09" })).key, "lifecycle.ev_due_set");
  for (const t of ["priority_changed", "assigned", "unassigned", "created", "note_added", "entity_pinned", "merge_proposed", "merge_approved", "merge_rejected", "merge_reverted", "share_created", "report_exported", "evidence_uploaded", "evidence_verified"]) {
    assert.match(L.describeEvent(ev(t)).key, /^lifecycle\.ev_/, t);
  }
  assert.deepEqual(L.describeEvent(ev("brand_new_thing")), { key: "lifecycle.ev_other", params: { type: "brand_new_thing" } });
  assert.deepEqual(L.describeEvent({ ...ev("assigned"), detail: undefined }).params, { to: "", from: "" });          // missing detail never throws
});
