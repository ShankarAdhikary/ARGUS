// Unit checks for src/lib/dashboardFilters.ts (the project has no test framework). Run: npm run test:unit
// The module is transpiled with Vite's transformer (already a dependency), so this works on any Node version.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const {
  NO_FILTERS, activeFilterCount, filterAlerts, filterCases, filterPatterns, isIsoDate, loadFilters, sanitizeFilters, saveFilters, validateFilters,
} = await loadTs("dashboardFilters");

const f = (over = {}) => ({ ...NO_FILTERS, ...over });
const kase = (id, status, opened_at, over = {}) => ({ case_id: id, title: id, fir_number: "F", jurisdiction: "Central District", status, is_sensitive: false, opened_at, ...over });
const pat = (id, type, confidence, status = "new") => ({ pattern_id: id, pattern_type: type, confidence, status });
const alert = (id, triggered_at) => ({ alert_id: id, triggered_at, read_status: false, message: id, entity_value: id, rule_id: "r" });
const ids = (rows) => rows.map((r) => r.case_id ?? r.pattern_id ?? r.alert_id);

const CASES = [
  kase("jan-open", "open", "2026-01-10T12:00:00Z"),
  kase("jun-review", "under_review", "2026-06-15T12:00:00Z"),
  kase("jun-closed", "closed", "2026-06-20T12:00:00Z"),
  kase("dec-open", "open", "2026-12-05T12:00:00Z"),
  kase("bad-date", "open", "not a date"),
];

test("no filters keeps the original behaviour: every case that is not closed", () => {
  assert.deepEqual(ids(filterCases(CASES, NO_FILTERS)), ["jan-open", "jun-review", "dec-open", "bad-date"]);
});

test("date range is inclusive and combined with status using AND", () => {
  assert.deepEqual(ids(filterCases(CASES, f({ fromDate: "2026-01-10", toDate: "2026-06-15" }))), ["jan-open", "jun-review"]);
  assert.deepEqual(ids(filterCases(CASES, f({ fromDate: "2026-06-01", status: "closed" }))), ["jun-closed"]);
  assert.deepEqual(ids(filterCases(CASES, f({ fromDate: "2026-06-01", toDate: "2026-06-30", status: "open" }))), []);     // empty result set is fine
});

test("an unparseable date never satisfies a date filter", () => {
  assert.ok(!ids(filterCases(CASES, f({ fromDate: "2000-01-01" }))).includes("bad-date"));
});

test("an invalid or inverted range is reported and ignored, never silently emptying the list", () => {
  assert.equal(validateFilters(f({ fromDate: "2026-06-02", toDate: "2026-06-01" })), "range_inverted");
  assert.equal(validateFilters(f({ fromDate: "2026-02-31" })), "from_invalid");
  assert.equal(validateFilters(f({ toDate: "yesterday" })), "to_invalid");
  assert.equal(validateFilters(f({ fromDate: "2026-06-01", toDate: "2026-06-01" })), null);
  assert.equal(filterCases(CASES, f({ fromDate: "2026-06-02", toDate: "2026-06-01" })).length, 4);
});

test("isIsoDate accepts real calendar days only", () => {
  for (const ok of ["2026-02-28", "2028-02-29"]) assert.ok(isIsoDate(ok), ok);
  for (const bad of ["2026-02-29", "2026-13-01", "2026-1-1", "", "2026-06-01T00:00"]) assert.ok(!isIsoDate(bad), bad);
});

test("patterns: default bar is 75% and new only; confidence and types narrow it with AND", () => {
  const P = [pat("a", "phone_cluster_hub", 0.9), pat("b", "financial_structuring", 0.8), pat("c", "phone_cluster_hub", 0.6), pat("d", "phone_cluster_hub", 0.95, "dismissed")];
  assert.deepEqual(ids(filterPatterns(P, NO_FILTERS)), ["a", "b"]);
  assert.deepEqual(ids(filterPatterns(P, f({ minConfidence: 50 }))), ["a", "b", "c"]);
  assert.deepEqual(ids(filterPatterns(P, f({ minConfidence: 85 }))), ["a"]);
  assert.deepEqual(ids(filterPatterns(P, f({ minConfidence: 50, patternTypes: ["phone_cluster_hub"] }))), ["a", "c"]);
  assert.deepEqual(ids(filterPatterns(P, f({ patternTypes: ["no_such_type"] }))), []);
});

test("patterns ignore the date filter (detected_at is when it was computed)", () => {
  const P = [{ ...pat("a", "x", 0.9), detected_at: "2026-10-01T00:00:00Z" }];
  assert.equal(filterPatterns(P, f({ toDate: "2026-01-01" })).length, 1);
});

test("alerts honour the date range", () => {
  const A = [alert("early", "2026-03-01T12:00:00Z"), alert("late", "2026-09-01T12:00:00Z")];
  assert.deepEqual(ids(filterAlerts(A, f({ fromDate: "2026-06-01" }))), ["late"]);
  assert.deepEqual(ids(filterAlerts(A, NO_FILTERS)), ["early", "late"]);
});

test("filters only ever remove rows from what the API returned (jurisdiction isolation is preserved)", () => {
  const given = [kase("mine", "open", "2026-06-01T12:00:00Z")];
  for (const filters of [NO_FILTERS, f({ status: "open" }), f({ fromDate: "2020-01-01", toDate: "2030-01-01" })]) {
    for (const row of filterCases(given, filters)) assert.ok(given.includes(row));
  }
});

test("sanitizeFilters repairs whatever was stored", () => {
  assert.deepEqual(sanitizeFilters(null), NO_FILTERS);
  assert.deepEqual(sanitizeFilters("junk"), NO_FILTERS);
  assert.deepEqual(
    sanitizeFilters({ fromDate: "garbage", toDate: "2026-06-01", status: "hacked", minConfidence: 250, patternTypes: ["a", 3, null] }),
    f({ toDate: "2026-06-01", minConfidence: 100, patternTypes: ["a"] }),
  );
  assert.equal(sanitizeFilters({ minConfidence: "high" }).minConfidence, null);
});

test("storage round-trips, clears when empty, and survives being unavailable", () => {
  const store = new Map();
  globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
  const chosen = f({ status: "closed", minConfidence: 60, patternTypes: ["x"] });
  saveFilters(chosen);
  assert.deepEqual(loadFilters(), chosen);
  saveFilters(NO_FILTERS);
  assert.equal(store.size, 0);
  store.set("argus.dashboardFilters", "{not json");
  assert.deepEqual(loadFilters(), NO_FILTERS);
  globalThis.localStorage = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
  assert.deepEqual(loadFilters(), NO_FILTERS);
  assert.doesNotThrow(() => saveFilters(chosen));
  assert.equal(activeFilterCount(chosen), 3);
});
