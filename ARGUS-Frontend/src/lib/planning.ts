// Presentation rules for deadlines and the case diary. The SERVER decides what is allowed (case_planning_api.py); this only words things and
// picks tones, so the same date reads the same everywhere.

export type DeadlineKind = "chargesheet" | "court_hearing" | "notice" | "bank_freeze" | "other";
export const DEADLINE_KINDS: DeadlineKind[] = ["chargesheet", "court_hearing", "notice", "bank_freeze", "other"];
export type CountdownState = "overdue" | "today" | "soon" | "later";

export const canEditPlanning = (role: string | undefined): boolean => role === "investigator" || role === "supervisor";

/** i18n key and parameters for "3 days left", "due today", "2 days overdue". */
export function countdownText(state: CountdownState, daysLeft: number): { key: string; params: { n: string } } {
  if (state === "overdue") return { key: "plan.cd_overdue", params: { n: String(Math.abs(daysLeft)) } };
  if (state === "today") return { key: "plan.cd_today", params: { n: "0" } };
  return { key: "plan.cd_left", params: { n: String(daysLeft) } };
}

export function toneOf(state: CountdownState, status: string = "pending"): "done" | "alert" | "warn" | "calm" {
  if (status !== "pending") return "done";
  return state === "overdue" || state === "today" ? "alert" : state === "soon" ? "warn" : "calm";
}

const pad = (n: number) => String(n).padStart(2, "0");
/** Today's date in the person's own time zone as YYYY-MM-DD (not UTC: an evening in India is still "today"). */
export function todayIso(now: Date = new Date()): string {
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d + days);
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`;
}

/** Sort for display: pending first by date, then closed ones. */
export function orderDeadlines<T extends { status: string; due_on: string }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => Number(a.status !== "pending") - Number(b.status !== "pending") || a.due_on.localeCompare(b.due_on));
}
