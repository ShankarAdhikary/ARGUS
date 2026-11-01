import type { PatternTimelinePoint } from "../types";

export const TIMELINE_TYPES = ["phone_cluster_hub", "financial_structuring", "repeat_offender_recurrence", "co_accused_cluster"] as const;
export type TimelineType = (typeof TIMELINE_TYPES)[number];

const DAY_MS = 86_400_000;

export type Bucket = "week" | "month";
export type TrendDirection = "rising" | "falling" | "stable" | "new" | "insufficient_data";
export interface Trend { direction: TrendDirection; change_pct: number | null; last_count: number; previous_count: number; last_period: string; previous_period: string }

/** The Sunday that ends the ISO week starting on `weekStart` (YYYY-MM-DD). Calendar arithmetic in UTC, so DST cannot shift it. */
export function weekEnd(weekStart: string): string {
  const [y, m, d] = weekStart.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d) + 6 * DAY_MS).toISOString().slice(0, 10);
}

/** The last day of the period that starts on `start` (YYYY-MM-DD): the Sunday of that week, or the last day of that month. */
export function periodEnd(start: string, bucket: Bucket): string {
  if (bucket === "week") return weekEnd(start);
  const [y, m] = start.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);              // day 0 of the next month = last day of this one
}

/** Short x-axis label for a period: MM-DD for a week, YYYY-MM for a month. */
export function periodLabel(start: string, bucket: Bucket): string {
  return bucket === "month" ? start.slice(0, 7) : start.slice(5);
}

/** "+50%" / "-33%" / "" (when there is no percentage), for display next to a trend. */
export function pctText(t: Pick<Trend, "change_pct">): string {
  if (t.change_pct === null || t.change_pct === undefined) return "";
  return t.change_pct > 0 ? `+${t.change_pct}%` : `${t.change_pct}%`;
}

/** A round axis maximum at or above `max` and whole-number ticks from 0 to it (the axis counts events, so never 0.5). */
export function niceScale(max: number, ticks = 4): { max: number; ticks: number[] } {
  if (!(max > 0)) return { max: 1, ticks: [0, 1] };
  const raw = max / ticks;
  const pow = Math.max(1, 10 ** Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((f) => f * pow).find((s) => s >= raw) ?? 10 * pow;
  const top = Math.ceil(max / step) * step;
  return { max: top, ticks: Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step) };
}

/** Indexes of the x-axis labels to draw so they never collide: at most `limit`, always including the first. */
export function labelIndexes(count: number, limit = 8): number[] {
  if (count <= 0) return [];
  const every = Math.max(1, Math.ceil(count / limit));
  return Array.from({ length: Math.ceil(count / every) }, (_, i) => i * every);
}

export function totalEvents(points: PatternTimelinePoint[]): number {
  return points.reduce((n, p) => n + p.count, 0);
}
