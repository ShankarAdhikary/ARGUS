// Checks for src/lib/patternTimeline.ts (week arithmetic and axis scaling for the pattern timeline chart).
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const { TIMELINE_TYPES, labelIndexes, niceScale, totalEvents, weekEnd, periodEnd, periodLabel, pctText } = await loadTs("patternTimeline");

test("weekEnd is the Sunday six days after the Monday, across month, year and leap boundaries", () => {
  assert.equal(weekEnd("2026-09-07"), "2026-09-13");
  assert.equal(weekEnd("2026-09-28"), "2026-10-04");
  assert.equal(weekEnd("2026-12-28"), "2027-01-03");
  assert.equal(weekEnd("2028-02-28"), "2028-03-05");
});

test("niceScale: whole-number, evenly spaced ticks from 0 to a maximum that covers the data without overshooting a full step", () => {
  for (const max of [1, 2, 3, 7, 9, 10, 11, 47, 120, 999, 1000, 12345]) {
    const { max: top, ticks } = niceScale(max);
    const step = ticks[1] - ticks[0];
    assert.ok(top >= max && top - max < step, `max ${max} -> ${top}`);
    assert.equal(ticks[0], 0);
    assert.equal(ticks.at(-1), top);
    assert.ok(ticks.every((v) => Number.isInteger(v)) && ticks.every((v, i) => i === 0 || v - ticks[i - 1] === step), `ticks for ${max}: ${ticks}`);
    assert.ok(ticks.length >= 2 && ticks.length <= 7);
  }
  assert.deepEqual(niceScale(0), { max: 1, ticks: [0, 1] });                  // an all-zero chart still has an axis
  assert.deepEqual(niceScale(Number.NaN), { max: 1, ticks: [0, 1] });
});

test("labelIndexes never draws more labels than the limit and always labels the first week", () => {
  assert.deepEqual(labelIndexes(0), []);
  assert.deepEqual(labelIndexes(3), [0, 1, 2]);
  for (const n of [1, 8, 9, 26, 52, 200]) {
    const idx = labelIndexes(n);
    assert.ok(idx.length <= 8 && idx[0] === 0 && idx.every((i) => i < n), `n=${n}`);
  }
});

test("totalEvents and the supported types match the API", () => {
  assert.equal(totalEvents([{ count: 2 }, { count: 0 }, { count: 5 }]), 7);
  assert.deepEqual([...TIMELINE_TYPES], ["phone_cluster_hub", "financial_structuring", "repeat_offender_recurrence", "co_accused_cluster"]);
});

test("periodEnd: Sunday for a week, the last day for a month (30/31 days, February, leap years, December)", () => {
  assert.equal(periodEnd("2026-09-07", "week"), "2026-09-13");
  for (const [start, end] of [["2026-09-01", "2026-09-30"], ["2026-10-01", "2026-10-31"], ["2026-02-01", "2026-02-28"], ["2028-02-01", "2028-02-29"], ["2026-12-01", "2026-12-31"], ["2026-01-01", "2026-01-31"]]) {
    assert.equal(periodEnd(start, "month"), end, start);
  }
});

test("period labels and percentage text", () => {
  assert.equal(periodLabel("2026-09-07", "week"), "09-07");
  assert.equal(periodLabel("2026-09-01", "month"), "2026-09");
  assert.equal(pctText({ change_pct: 50 }), "+50%");
  assert.equal(pctText({ change_pct: -33 }), "-33%");
  assert.equal(pctText({ change_pct: 0 }), "0%");
  assert.equal(pctText({ change_pct: null }), "");
});
