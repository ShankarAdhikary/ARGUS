import type { CaseSummary } from "../types";

/**
 * Case-management rules as the UI should present them. The SERVER is the authority (case_lifecycle_api.py); this only decides what to
 * offer, so a person is not shown buttons that would be refused. Keep in step with the rules documented there.
 */
export type Status = CaseSummary["status"];
export type Priority = "low" | "normal" | "high" | "urgent";
export const STATUSES: Status[] = ["open", "under_review", "closed"];
export const PRIORITIES: Priority[] = ["low", "normal", "high", "urgent"];

export const canEditCases = (role: string | undefined): boolean => role === "investigator" || role === "supervisor";
export const canAssignOthers = (role: string | undefined): boolean => role === "supervisor";

/** Statuses a person may move a case to from `current` (the current one included, so a select can show it). */
export function allowedStatuses(role: string | undefined, current: Status): Status[] {
  if (!canEditCases(role)) return [current];
  if (role === "supervisor") return STATUSES;
  return current === "closed" ? ["closed"] : ["open", "under_review"];             // investigators cannot close or reopen
}

export function needsReason(from: Status, to: Status): boolean {
  return from !== to && (to === "closed" || from === "closed");
}

export function allowedPriorities(role: string | undefined, current: Priority): Priority[] {
  if (!canEditCases(role)) return [current];
  if (role === "supervisor") return PRIORITIES;
  return current === "urgent" ? ["urgent"] : PRIORITIES.filter((p) => p !== "urgent");   // only a supervisor sets or clears urgent
}

export type DueKind = "none" | "overdue" | "today" | "soon" | "later" | "done";

/** Whole calendar days from `today` to `due` (both YYYY-MM-DD). Negative when past. */
export function daysUntil(due: string, today: string): number {
  const d = (s: string) => { const [y, m, day] = s.split("-").map(Number); return Date.UTC(y, m - 1, day); };
  return Math.round((d(due) - d(today)) / 86_400_000);
}

export function dueState(c: Pick<CaseSummary, "due_date" | "status">, today: string): { kind: DueKind; days: number } {
  if (!c.due_date) return { kind: "none", days: 0 };
  if (c.status === "closed") return { kind: "done", days: 0 };
  const days = daysUntil(c.due_date, today);
  return { kind: days < 0 ? "overdue" : days === 0 ? "today" : days <= 3 ? "soon" : "later", days };
}

export const localToday = (now = new Date()): string => {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`;
};

export interface CaseEvent { event_id: string; event_type: string; actor: string; detail: Record<string, unknown>; occurred_at: string }

const str = (v: unknown): string => (v === null || v === undefined || v === "" ? "" : String(v));

/** Translation key and parameters for one timeline event. Unknown types fall back to a generic line instead of being hidden. */
export function describeEvent(e: CaseEvent): { key: string; params: Record<string, string> } {
  const d = e.detail ?? {};
  switch (e.event_type) {
    case "status_changed": return { key: "lifecycle.ev_status_changed", params: { from: str(d.from), to: str(d.to), reason: str(d.reason) } };
    case "priority_changed": return { key: "lifecycle.ev_priority_changed", params: { from: str(d.from), to: str(d.to) } };
    case "due_date_changed": return { key: d.to ? "lifecycle.ev_due_set" : "lifecycle.ev_due_cleared", params: { to: str(d.to), from: str(d.from) } };
    case "assigned": return { key: "lifecycle.ev_assigned", params: { to: str(d.to), from: str(d.from) } };
    case "unassigned": return { key: "lifecycle.ev_unassigned", params: { from: str(d.from) } };
    case "created": return { key: "lifecycle.ev_created", params: { fir: str(d.fir_number) } };
    case "note_added": return { key: "lifecycle.ev_note_added", params: {} };
    case "entity_pinned": return { key: "lifecycle.ev_entity_pinned", params: { type: str(d.entity_type), value: str(d.entity_value) } };
    case "merge_proposed": case "merge_approved": case "merge_rejected": case "merge_reverted":
      return { key: `lifecycle.ev_${e.event_type}`, params: { primary: str(d.primary), duplicate: str(d.duplicate) } };
    case "evidence_uploaded": return { key: "lifecycle.ev_evidence_uploaded", params: { file: str(d.file_name) } };
    case "evidence_verified": return { key: "lifecycle.ev_evidence_verified", params: { file: str(d.file_name) } };
    case "deadline_added": return { key: "plan.ev_added", params: { title: str(d.title), due: str(d.due_on) } };
    case "deadline_done": case "deadline_cancelled": case "deadline_reopened": return { key: `plan.ev_${e.event_type.slice(9)}`, params: { title: str(d.title), reason: str(d.reason) } };
    case "deadline_moved": return { key: "plan.ev_moved", params: { title: str(d.title), from: str(d.from), to: str(d.to), reason: str(d.reason) } };
    case "diary_entry": return { key: "plan.ev_diary", params: { date: str(d.entry_date) } };
    case "share_created": return { key: "lifecycle.ev_share_created", params: {} };
    case "report_exported": return { key: "lifecycle.ev_report_exported", params: { template: str(d.template), format: str(d.format) } };
    default: return { key: "lifecycle.ev_other", params: { type: e.event_type } };
  }
}
