import { FormEvent, useCallback, useEffect, useState } from "react";
import { addDeadline, addDiaryEntry, listDeadlines, listDiary, updateDeadline, type Deadline, type DeadlineList, type DiaryEntry } from "../lib/api";
import { addDays, canEditPlanning, countdownText, DEADLINE_KINDS, orderDeadlines, toneOf, todayIso } from "../lib/planning";
import { useT, type TKey } from "../i18n";

const msg = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/** Deadlines (charge-sheet, hearings, notices, bank-freeze requests) and the append-only case diary for one case. */
export default function CaseDeadlines({ caseId, role, justification }: { caseId: string; role?: string; justification?: string }) {
  const t = useT();
  const edit = canEditPlanning(role);
  const [list, setList] = useState<DeadlineList | null>(null);
  const [diary, setDiary] = useState<DiaryEntry[] | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ kind: "chargesheet", title: "", due_on: addDays(todayIso(), 7), note: "" });
  const [start, setStart] = useState(todayIso());
  const [entry, setEntry] = useState({ entry_date: todayIso(), content: "" });
  const [acting, setActing] = useState<{ id: string; mode: "move" | "reopen"; reason: string; due_on: string } | null>(null);

  const load = useCallback(() => {
    setError("");
    listDeadlines(caseId, justification).then(setList).catch((e) => setError(msg(e, t("common.retry"))));
    listDiary(caseId, justification).then(setDiary).catch(() => setDiary([]));
  }, [caseId, justification, t]);
  useEffect(load, [load]);

  async function add(e: FormEvent) {
    e.preventDefault();
    try { await addDeadline(caseId, { kind: form.kind, title: form.title.trim(), due_on: form.due_on, note: form.note.trim() || undefined }, justification); setForm({ ...form, title: "", note: "" }); load(); }
    catch (err) { setError(msg(err, "")); }
  }
  async function change(d: Deadline, body: { status?: string; due_on?: string; reason?: string }) {
    try { await updateDeadline(caseId, d.deadline_id, body, justification); setActing(null); load(); } catch (err) { setError(msg(err, "")); }
  }
  async function addEntry(e: FormEvent) {
    e.preventDefault();
    try { await addDiaryEntry(caseId, { entry_date: entry.entry_date, content: entry.content.trim() }, justification); setEntry({ ...entry, content: "" }); load(); } catch (err) { setError(msg(err, "")); }
  }

  const presets = list?.presets?.[form.kind] ?? [];
  return (
    <div className="grid-2">
      <section className="card" aria-labelledby="dl-h">
        <h2 id="dl-h" className="card-heading">{t("plan.deadlines")}</h2>
        {error && <p className="error" role="alert">{error}</p>}
        {!edit && <p className="hint">{t("plan.readonly")}</p>}
        {list && !list.deadlines.length && <p className="hint">{t("plan.none")}</p>}
        <ul className="plain-list">
          {orderDeadlines(list?.deadlines ?? []).map((d) => {
            const cd = countdownText(d.state, d.days_left);
            const tone = toneOf(d.state, d.status);
            return (
              <li key={d.deadline_id} className="deadline-row" style={{ opacity: d.status === "pending" ? 1 : 0.65 }}>
                <div>
                  <strong>{d.title}</strong> <span className="hint">· {t(`plan.kind_${d.kind}` as TKey)} · {d.due_on}</span>
                  {d.note && <div className="hint">{d.note}</div>}
                  {d.status !== "pending" && <div className="hint">{t("plan.closed_by", { status: t(`plan.status_${d.status}` as TKey), name: d.closed_by ?? "" })}</div>}
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  {d.status === "pending" && <span className={`status-pill dl-${tone}`}>{t(cd.key as TKey, cd.params)}</span>}
                  {edit && d.status === "pending" && <>
                    <button type="button" className="secondary" onClick={() => void change(d, { status: "done" })}>{t("plan.done")}</button>
                    <button type="button" className="link-btn" onClick={() => setActing({ id: d.deadline_id, mode: "move", reason: "", due_on: d.due_on })}>{t("plan.reschedule")}</button>
                    <button type="button" className="link-btn" onClick={() => void change(d, { status: "cancelled" })}>{t("plan.cancel")}</button>
                  </>}
                  {edit && d.status !== "pending" && <button type="button" className="link-btn" onClick={() => setActing({ id: d.deadline_id, mode: "reopen", reason: "", due_on: d.due_on })}>{t("plan.reopen")}</button>}
                </div>
                {acting?.id === d.deadline_id && (
                  <form className="deadline-act" onSubmit={(e) => { e.preventDefault(); void change(d, acting.mode === "move" ? { due_on: acting.due_on, reason: acting.reason || undefined } : { status: "pending", reason: acting.reason }); }}>
                    {acting.mode === "move" && <label>{t("plan.due")}<input type="date" value={acting.due_on} onChange={(e) => setActing({ ...acting, due_on: e.target.value })} /></label>}
                    <label>{t("plan.reason")}<input value={acting.reason} maxLength={300} onChange={(e) => setActing({ ...acting, reason: e.target.value })} placeholder={t("plan.reason_needed")} /></label>
                    <button>{t("plan.apply")}</button>
                    <button type="button" className="link-btn" onClick={() => setActing(null)}>{t("common.cancel")}</button>
                  </form>
                )}
              </li>
            );
          })}
        </ul>
        {edit && (
          <form onSubmit={add} className="deadline-form" aria-label={t("plan.add")}>
            <label>{t("plan.type")}
              <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{DEADLINE_KINDS.map((k) => <option key={k} value={k}>{t(`plan.kind_${k}` as TKey)}</option>)}</select>
            </label>
            <label>{t("plan.title")}<input value={form.title} maxLength={200} required onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
            <label>{t("plan.due")}<input type="date" value={form.due_on} required onChange={(e) => setForm({ ...form, due_on: e.target.value })} /></label>
            <label>{t("plan.note")}<input value={form.note} maxLength={500} onChange={(e) => setForm({ ...form, note: e.target.value })} /></label>
            {presets.length > 0 && (
              <div className="hint" style={{ gridColumn: "1 / -1" }}>
                {t("plan.preset_hint")}{" "}
                <label style={{ display: "inline" }}>{t("plan.preset_from")} <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>{" "}
                {presets.map((p) => <button key={p.days} type="button" className="secondary" onClick={() => setForm({ ...form, due_on: addDays(start, p.days), title: form.title || t(`plan.kind_${form.kind}` as TKey) })}>{t("plan.preset_use", { n: String(p.days), date: addDays(start, p.days) })}</button>)}
              </div>
            )}
            <button disabled={!form.title.trim()}>{t("plan.add")}</button>
          </form>
        )}
      </section>

      <section className="card" aria-labelledby="dy-h">
        <h2 id="dy-h" className="card-heading">{t("plan.diary")}</h2>
        <p className="hint">{t("plan.diary_locked")}</p>
        {edit && (
          <form onSubmit={addEntry} className="diary-form" aria-label={t("plan.diary_add")}>
            <label>{t("plan.diary_date")}<input type="date" max={todayIso()} value={entry.entry_date} onChange={(e) => setEntry({ ...entry, entry_date: e.target.value })} /></label>
            <label>{t("plan.diary_text")}<textarea rows={3} maxLength={5000} value={entry.content} onChange={(e) => setEntry({ ...entry, content: e.target.value })} /></label>
            <button disabled={!entry.content.trim()}>{t("plan.diary_save")}</button>
          </form>
        )}
        {diary && !diary.length && <p className="hint">{t("plan.none")}</p>}
        <ol className="timeline-list" aria-label={t("plan.diary")}>
          {(diary ?? []).map((d) => (
            <li key={d.entry_id}><time dateTime={d.entry_date} className="hint">{d.entry_date}</time><span><strong>{d.author}</strong> · <span style={{ whiteSpace: "pre-wrap" }}>{d.content}</span></span></li>
          ))}
        </ol>
      </section>
    </div>
  );
}
