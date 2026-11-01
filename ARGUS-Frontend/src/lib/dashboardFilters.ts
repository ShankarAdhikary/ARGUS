import type { AlertRecord, CaseSummary, PatternRecord } from "../types";

/**
 * Dashboard filters. They are applied in the browser to lists the API has already limited to the caller's jurisdiction, so a
 * filter can only ever narrow what the officer may see. All active filters combine with AND.
 *
 * Dates (inclusive, local calendar days) apply to cases (opened) and alerts (triggered). They are deliberately NOT applied to
 * patterns: a pattern's detected_at is when it was last computed, not when the underlying activity happened.
 */
export type CaseStatus = CaseSummary["status"];

export interface DashboardFilters {
  fromDate: string;            // YYYY-MM-DD or ""
  toDate: string;              // YYYY-MM-DD or ""
  status: CaseStatus | "";     // "" = the default view (cases that are not closed)
  minConfidence: number | null; // 0-100, null = the dashboard's built-in 75% "strong" bar
  patternTypes: string[];      // [] = every type
}

export const NO_FILTERS: DashboardFilters = { fromDate: "", toDate: "", status: "", minConfidence: null, patternTypes: [] };
export const DEFAULT_STRONG_CONFIDENCE = 75;
const STATUSES: readonly string[] = ["open", "under_review", "closed"];
const STORAGE_KEY = "argus.dashboardFilters";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export function isIsoDate(value: string): boolean {
  if (!ISO_DATE.test(value)) return false;
  const d = new Date(`${value}T00:00:00`);
  return !Number.isNaN(d.getTime()) && localDay(d) === value;       // rejects 2026-02-31, which Date would roll over
}

function localDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** The local calendar day of an ISO timestamp, or null when it does not parse. */
function dayOf(timestamp: string): string | null {
  const d = new Date(timestamp);
  return Number.isNaN(d.getTime()) ? null : localDay(d);
}

/** Why the filters cannot be applied as typed, or null. An invalid range is reported, not silently swapped. */
export function validateFilters(f: DashboardFilters): string | null {
  if (f.fromDate && !isIsoDate(f.fromDate)) return "from_invalid";
  if (f.toDate && !isIsoDate(f.toDate)) return "to_invalid";
  if (f.fromDate && f.toDate && f.fromDate > f.toDate) return "range_inverted";
  return null;
}

function inRange(timestamp: string, f: DashboardFilters): boolean {
  if (!f.fromDate && !f.toDate) return true;
  const day = dayOf(timestamp);
  if (day === null) return false;                                   // an unparseable date cannot satisfy a date filter
  return (!f.fromDate || day >= f.fromDate) && (!f.toDate || day <= f.toDate);
}

/** Filters that are invalid are ignored (the UI shows the error), so a typo never empties the dashboard silently. */
function effective(f: DashboardFilters): DashboardFilters {
  return validateFilters(f) ? { ...f, fromDate: "", toDate: "" } : f;
}

export function filterCases(cases: CaseSummary[], raw: DashboardFilters): CaseSummary[] {
  const f = effective(raw);
  return cases.filter((c) => (f.status ? c.status === f.status : c.status !== "closed") && inRange(c.opened_at, f));
}

export function filterAlerts(alerts: AlertRecord[], raw: DashboardFilters): AlertRecord[] {
  const f = effective(raw);
  return alerts.filter((a) => inRange(a.triggered_at, f));
}

/** "Strong" patterns: new, at or above the chosen confidence (default 75%), of the chosen types, best first. */
export function filterPatterns(patterns: PatternRecord[], f: DashboardFilters): PatternRecord[] {
  const bar = (f.minConfidence ?? DEFAULT_STRONG_CONFIDENCE) / 100;
  const types = new Set(f.patternTypes);
  return patterns
    .filter((p) => p.status === "new" && p.confidence >= bar && (types.size === 0 || types.has(p.pattern_type)))
    .sort((a, b) => b.confidence - a.confidence);
}

export function activeFilterCount(f: DashboardFilters): number {
  return (f.fromDate ? 1 : 0) + (f.toDate ? 1 : 0) + (f.status ? 1 : 0) + (f.minConfidence !== null ? 1 : 0) + (f.patternTypes.length ? 1 : 0);
}

/** Whatever was stored, as a valid DashboardFilters (anything malformed falls back to "no filter" field by field). */
export function sanitizeFilters(raw: unknown): DashboardFilters {
  const o = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const date = (v: unknown) => (typeof v === "string" && isIsoDate(v) ? v : "");
  const conf = typeof o.minConfidence === "number" && Number.isFinite(o.minConfidence) ? Math.min(100, Math.max(0, Math.round(o.minConfidence))) : null;
  return {
    fromDate: date(o.fromDate),
    toDate: date(o.toDate),
    status: typeof o.status === "string" && STATUSES.includes(o.status) ? (o.status as CaseStatus) : "",
    minConfidence: conf,
    patternTypes: Array.isArray(o.patternTypes) ? o.patternTypes.filter((x): x is string => typeof x === "string").slice(0, 20) : [],
  };
}

// Per-browser convenience only; nothing here is sent to the server.
export function loadFilters(): DashboardFilters {
  try {
    return sanitizeFilters(JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null"));
  } catch {
    return NO_FILTERS;
  }
}

export function saveFilters(f: DashboardFilters): void {
  try {
    if (activeFilterCount(f) === 0) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, JSON.stringify(f));
  } catch {
    /* storage unavailable (private mode): filters just do not persist */
  }
}
