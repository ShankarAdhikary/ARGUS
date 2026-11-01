import { useState } from "react";
import { Link } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import LeadNotice from "../components/LeadNotice";
import { decideMerge, mergeQueue } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useAsync } from "../lib/useAsync";
import { usePageTitle } from "../lib/usePageTitle";
import type { MergeRequestRecord, MergeStatus } from "../types";
import { useT } from "../i18n";

export default function MergeQueue() {
  const t = useT();
  usePageTitle(t("merge.title"));
  const { user } = useAuth();
  const canDecide = user?.role === "supervisor";
  const [tab, setTab] = useState<"pending" | "decided">("pending");
  const queue = useAsync(() => mergeQueue("all"));
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function act(m: MergeRequestRecord, action: "approve" | "reject" | "revert") {
    const note = (notes[m.merge_id] ?? "").trim();
    if (action !== "approve" && note.length < 3) { setMessage({ ok: false, text: t("merge.note_required") }); return; }
    setBusy(m.merge_id); setMessage(null);
    try {
      await decideMerge(m.merge_id, action, note);
      setMessage({ ok: true, text: t(action === "approve" ? "merge.approved_ok" : action === "reject" ? "merge.rejected_ok" : "merge.reverted_ok") });
      setNotes((n) => ({ ...n, [m.merge_id]: "" }));
      queue.reload();
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "Could not record the decision." });
    } finally {
      setBusy(null);
    }
  }

  const rows = (queue.data ?? []).filter((m) => (tab === "pending" ? m.status === "pending_approval" : m.status !== "pending_approval"));

  return (
    <main>
      <PageHeader eyebrow={t("nav.section_intelligence")} title={t("merge.title")}>{t("merge.subtitle")}</PageHeader>
      <LeadNotice />
      {!canDecide && <p className="hint">{t("merge.read_only")}</p>}
      <div className="tab-bar">
        {(["pending", "decided"] as const).map((k) => (
          <button key={k} type="button" className={`tab ${tab === k ? "tab-active" : ""}`} onClick={() => setTab(k)}>{t(k === "pending" ? "merge.tab_pending" : "merge.tab_decided")}</button>
        ))}
      </div>
      {message && <p className={message.ok ? "hint" : "error"} role={message.ok ? "status" : "alert"}>{message.text}</p>}
      {queue.loading && !queue.data && <div className="skeleton-row" style={{ height: 120 }} aria-busy="true" />}
      {queue.error && <p className="error" role="alert">{queue.error} <button type="button" className="link-btn" onClick={queue.reload}>{t("common.retry")}</button></p>}
      {!queue.loading && !queue.error && rows.length === 0 && <p className="hint">{t("merge.none")}</p>}
      <div className="pattern-list">
        {rows.map((m) => {
          const own = m.created_by === user?.full_name;
          const ev = m.evidence;
          return (
            <section key={m.merge_id} className="card merge-card">
              <div className="pattern-card-top">
                <div style={{ minWidth: 0 }}>
                  <span className="section-label">{t("merge.duplicate")} → {t("merge.keep")}</span>
                  <p className="merge-pair"><strong>{m.duplicate_suspect_id}</strong> → <strong>{m.primary_suspect_id}</strong></p>
                  <p className="hint">{t("merge.reason")}: {m.reason}</p>
                  <p className="hint">{t("merge.proposed_by", { name: m.created_by })} · {new Date(m.created_at).toLocaleString()} · {t("merge.case")}: <Link to={`/cases/${m.case_id}`}>{m.case_title ?? m.case_id}</Link></p>
                </div>
                <span className={`status-pill status-${m.status === "approved" ? "closed" : m.status === "pending_approval" ? "open" : "under_review"}`}>{t(`merge.status_${m.status}` as "merge.status_approved")}</span>
              </div>
              {ev && (
                <div className="merge-evidence">
                  <span className="section-label">{t("merge.evidence")}</span>
                  <ul>
                    <li><strong>{m.primary_suspect_id}</strong>: {t("merge.firs", { count: ev.primary.firs })}, {t("merge.phones", { count: ev.primary.phones.length })}</li>
                    <li><strong>{m.duplicate_suspect_id}</strong>: {t("merge.firs", { count: ev.duplicate.firs })}, {t("merge.phones", { count: ev.duplicate.phones.length })}</li>
                    {ev.shared_phones.length > 0 && <li>{t("merge.shared_phones", { list: ev.shared_phones.join(", ") })}</li>}
                    {ev.shared_firs.length > 0 && <li>{t("merge.shared_firs", { list: ev.shared_firs.join(", ") })}</li>}
                    {!ev.shared_phones.length && !ev.shared_firs.length && <li className="hint">{t("merge.nothing_shared")}</li>}
                    <li>{t("merge.similarity", { pct: Math.round(ev.name_similarity * 100) })}</li>
                  </ul>
                </div>
              )}
              {m.status !== "pending_approval" && (
                <p className="hint">
                  {t("merge.decided_by", { status: t(`merge.status_${m.status}` as "merge.status_approved"), name: (m.status === "reverted" ? m.reverted_by : m.decided_by) ?? "" })}
                  {(m.status === "reverted" ? m.revert_note : m.decision_note) ? ` · ${m.status === "reverted" ? m.revert_note : m.decision_note}` : ""}
                </p>
              )}
              {canDecide && (m.status === "pending_approval" || m.status === "approved") && (
                own && m.status === "pending_approval" ? <p className="hint">{t("merge.own_proposal")}</p> : (
                  <div className="merge-actions">
                    <input aria-label={t("merge.note")} placeholder={t("merge.note")} value={notes[m.merge_id] ?? ""} maxLength={500} onChange={(e) => setNotes((n) => ({ ...n, [m.merge_id]: e.target.value }))} />
                    {m.status === "pending_approval" && <>
                      <button type="button" disabled={busy === m.merge_id} onClick={() => void act(m, "approve")}>{t("merge.approve")}</button>
                      <button type="button" className="secondary" disabled={busy === m.merge_id} onClick={() => void act(m, "reject")}>{t("merge.reject")}</button>
                    </>}
                    {m.status === "approved" && <button type="button" className="secondary" disabled={busy === m.merge_id} onClick={() => void act(m, "revert")}>{t("merge.revert")}</button>}
                  </div>
                )
              )}
            </section>
          );
        })}
      </div>
    </main>
  );
}
