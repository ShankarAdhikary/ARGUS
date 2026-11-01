// Checks for src/lib/planning.ts: countdown wording, tones, local-date helpers and ordering.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const P = await loadTs("planning");

test("countdown wording covers overdue, today and days left", () => {
  assert.deepEqual(P.countdownText("overdue", -3), { key: "plan.cd_overdue", params: { n: "3" } });
  assert.deepEqual(P.countdownText("today", 0), { key: "plan.cd_today", params: { n: "0" } });
  assert.deepEqual(P.countdownText("soon", 2), { key: "plan.cd_left", params: { n: "2" } });
});

test("tones: closed is calm-done, overdue and today alert, soon warns", () => {
  assert.equal(P.toneOf("overdue", "done"), "done");
  assert.equal(P.toneOf("overdue"), "alert");
  assert.equal(P.toneOf("today"), "alert");
  assert.equal(P.toneOf("soon"), "warn");
  assert.equal(P.toneOf("later"), "calm");
});

test("today uses the local date, not UTC", () => {
  assert.equal(P.todayIso(new Date(2026, 9, 3, 23, 59)), "2026-10-03");
  assert.equal(P.todayIso(new Date(2026, 0, 5, 0, 1)), "2026-01-05");
});

test("addDays crosses month and year ends and handles leap days", () => {
  assert.equal(P.addDays("2026-10-01", 60), "2026-11-30");
  assert.equal(P.addDays("2026-12-30", 3), "2027-01-02");
  assert.equal(P.addDays("2028-02-28", 1), "2028-02-29");
  assert.equal(P.addDays("2026-03-01", -1), "2026-02-28");
});

test("pending deadlines come first, by date; closed ones after", () => {
  const rows = [{ status: "done", due_on: "2026-10-01" }, { status: "pending", due_on: "2026-10-09" }, { status: "pending", due_on: "2026-10-02" }];
  assert.deepEqual(P.orderDeadlines(rows).map((r) => r.due_on), ["2026-10-02", "2026-10-09", "2026-10-01"]);
});

test("only investigators and supervisors may edit", () => {
  assert.equal(P.canEditPlanning("investigator"), true);
  assert.equal(P.canEditPlanning("supervisor"), true);
  assert.equal(P.canEditPlanning("analyst"), false);
  assert.equal(P.canEditPlanning("admin"), false);
  assert.equal(P.canEditPlanning(undefined), false);
});
