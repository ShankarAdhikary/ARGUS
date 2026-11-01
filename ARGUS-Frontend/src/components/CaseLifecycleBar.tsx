import { FormEvent, useEffect, useMemo, useState } from "react";
import { listOfficers, updateCase, type CaseChanges } from "../lib/api";
import {
  allowedPriorities, allowedStatuses, canAssignOthers, canEditCases, dueState, localToday, needsReason, type Priority, type Status,
} from "../lib/caseLifecycle";
import type { AuthUser, CaseSummary, Officer } from "../types";
import { useT } from "../i18n";

interface Props { caseRecord: CaseSummary; user: AuthUser; onChanged: (c: CaseSummary) => void }

/** Status, priority, due date and assignment for one case. The server enforces the rules; this only offers what is allowed. */
export default function CaseLifecycleBar({ caseRecord, user, onChanged }: Props) {
  const t = useT();
  const editable = canEditCases(user.role);
  const status = caseRecord.status;
  const priority = (caseRecord.priority ?? "normal") as Priority;
  const [newStatus, setNewStatus] = useState<Status>(status);
  const [newPriority, setNewPriority] = useState<Priority>(priority);
  const [due, setDue] = useState(caseRecord.due_date ?? "");
  const [assignee, setAssignee] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [officers, setOfficers] = useState<{ external: boolean; list: Officer[] }>({ external: false, list: [] });

  useEffect(() => { setNewStatus(caseRecord.status); setNewPriority((caseRecord.priority ?? "normal") as Priority); setDue(caseRecord.due_date ?? ""); setAssignee(""); setReason(""); }, [caseRecord]);
  useEffect(() => {
    if (!canAssignOthers(user.role)) return;
    listOfficers(caseRecord.case_id).then((r) => setOfficers({ external: r.managed_externally, list: r.officers })).catch(() => undefined);
  }, [caseRecord.case_id, user.role]);

  const due_ = dueState({ due_date: caseRecord.due_date ?? null, status }, localToday());
  const dueText = due_.kind === "overdue" ? t("lifecycle.due_overdue", { n: Math.abs(due_.days) }) : due_.kind === "today" ? t("lifecycle.due_today")
    : due_.kind === "soon" ? t("lifecycle.due_soon", { n: due_.days }) : due_.kind === "later" ? t("lifecycle.due_later", { date: caseRecord.due_date ?? "" })
    : due_.kind === "done" ? t("lifecycle.due_done") : t("lifecycle.due_none");
  const mine = caseRecord.assigned_to_id === user.user_id;
  const reasonNeeded = needsReason(status, newStatus);
  const changes = useMemo<CaseChanges>(() => {
    const c: CaseChanges = {};
    if (newStatus !== status) c.status = newStatus;
    if (newPriority !== priority) c.priority = newPriority;
    if ((due || null) !== (caseRecord.due_date ?? null)) c.due_date = due || null;
    if (assignee) c.assigned_to = assignee;
    if (reasonNeeded) c.reason = reason.trim();
    return c;
  }, [newStatus, newPriority, due, assignee, reason, reasonNeeded, status, priority, caseRecord.due_date]);
  const dirty = Object.keys(changes).filter((k) => k !== "reason").length > 0;

  async function send(c: CaseChanges) {
    setBusy(true); setMessage(null);
    try {
      onChanged(await updateCase(caseRecord.case_id, c));
      setMessage({ ok: true, text: t("lifecycle.saved") });
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "Could not save." });
    } finally {
      setBusy(false);
    }
  }
  function save(e: FormEvent) {
    e.preventDefault();
    if (!dirty) { setMessage({ ok: true, text: t("lifecycle.nothing") }); return; }
    if (reasonNeeded && reason.trim().length < 3) { setMessage({ ok: false, text: t("lifecycle.reason_required") }); return; }
    void send(changes);
  }

  return (
    <section className="card lifecycle-bar" aria-labelledby="lifecycle-h" style={{ marginBottom: 16 }}>
      <div className="card-title">
        <h2 id="lifecycle-h" className="card-heading">{t("lifecycle.title")}</h2>
        <span className={`due-pill due-${due_.kind}`}>{dueText}</span>
      </div>
      <form onSubmit={save} className="lifecycle-grid">
        <label>{t("lifecycle.status")}
          <select value={newStatus} disabled={!editable} onChange={(e) => setNewStatus(e.target.value as Status)}>
            {allowedStatuses(user.role, status).map((s) => <option key={s} value={s}>{t(`lifecycle.status_${s}` as "lifecycle.status_open")}</option>)}
          </select>
        </label>
        <label>{t("lifecycle.priority")}
          <select value={newPriority} disabled={!editable} onChange={(e) => setNewPriority(e.target.value as Priority)}>
            {allowedPriorities(user.role, priority).map((p) => <option key={p} value={p}>{t(`lifecycle.priority_${p}` as "lifecycle.priority_low")}</option>)}
          </select>
        </label>
        <label>{t("lifecycle.due")}
          <span className="due-input">
            <input type="date" value={due} disabled={!editable} onChange={(e) => setDue(e.target.value)} />
            {due && editable && <button type="button" className="link-btn" onClick={() => setDue("")}>{t("lifecycle.clear_due")}</button>}
          </span>
        </label>
        <div className="lifecycle-assignee">
          <span className="label-text">{t("lifecycle.assignee")}</span>
          <strong>{caseRecord.assigned_to ?? t("lifecycle.unassigned")}</strong>
          {editable && user.role === "investigator" && !caseRecord.assigned_to && <button type="button" className="secondary" disabled={busy} onClick={() => void send({ assigned_to: user.employee_id })}>{t("lifecycle.assign_me")}</button>}
          {editable && user.role === "investigator" && mine && <button type="button" className="secondary" disabled={busy} onClick={() => void send({ assigned_to: null })}>{t("lifecycle.release")}</button>}
          {canAssignOthers(user.role) && (officers.external
            ? <input aria-label={t("lifecycle.assign_ext")} placeholder={t("lifecycle.assign_ext")} value={assignee} onChange={(e) => setAssignee(e.target.value)} maxLength={100} />
            : <select aria-label={t("lifecycle.assignee")} value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value="">{t("lifecycle.keep")}</option>
                {officers.list.map((o) => <option key={o.employee_id} value={o.employee_id}>{o.full_name} ({o.role})</option>)}
              </select>)}
        </div>
        {reasonNeeded && (
          <label className="lifecycle-reason">{t("lifecycle.reason")} *
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} required />
          </label>
        )}
        {editable && <button disabled={busy || !dirty}>{t("lifecycle.save")}</button>}
      </form>
      {!editable && <p className="hint">{t("lifecycle.read_only")}</p>}
      {message && <p className={message.ok ? "hint" : "error"} role={message.ok ? "status" : "alert"}>{message.text}</p>}
    </section>
  );
}
