import { FormEvent, useCallback, useEffect, useState } from "react";
import { caseMergeProposals, proposeMerge } from "../lib/api";
import type { CaseDetail, MergeRequestRecord } from "../types";
import { useT } from "../i18n";

/** Propose that two person records are the same individual. A supervisor decides in the merge queue. */
export default function CaseMergePanel({ caseId, entities }: { caseId: string; entities: CaseDetail["entities"] }) {
  const t = useT();
  const people = [...new Set(entities.filter((e) => e.entity_type === "person").map((e) => e.entity_value))];
  const [primary, setPrimary] = useState("");
  const [duplicate, setDuplicate] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [items, setItems] = useState<MergeRequestRecord[]>([]);

  const load = useCallback(() => { caseMergeProposals(caseId).then(setItems).catch(() => setItems([])); }, [caseId]);
  useEffect(load, [load]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    if (!primary.trim() || !duplicate.trim() || primary.trim() === duplicate.trim()) { setMessage({ ok: false, text: t("merge.same_error") }); return; }
    setBusy(true);
    try {
      await proposeMerge(caseId, primary.trim(), duplicate.trim(), reason.trim());
      setMessage({ ok: true, text: t("merge.submitted") });
      setReason(""); setDuplicate("");
      load();
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "Could not send the proposal." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" style={{ marginTop: 16 }} aria-labelledby="merge-panel-h">
      <p id="merge-panel-h" className="section-label">{t("merge.panel_title")}</p>
      <p className="hint">{t("merge.panel_hint")}</p>
      {people.length > 0 && (
        <>
          <p className="hint" style={{ margin: "6px 0 0" }}>{t("ux.merge_pick")}</p>
          <div className="chip-row">
            {people.map((p) => (
              <button key={p} type="button" className="chip" aria-pressed={primary === p || duplicate === p}
                title={primary === p ? t("ux.merge_first") : duplicate === p ? t("ux.merge_second") : ""}
                onClick={() => { if (primary === p) setPrimary(""); else if (duplicate === p) setDuplicate(""); else if (!primary) setPrimary(p); else setDuplicate(p); }}>
                {p}{primary === p ? ` · ${t("ux.merge_first")}` : duplicate === p ? ` · ${t("ux.merge_second")}` : ""}
              </button>
            ))}
          </div>
        </>
      )}
      <form onSubmit={submit} className="merge-form">
        <label>{t("merge.primary_label")}
          <input list="merge-people" value={primary} placeholder={t("ux.merge_keep_ph")} onChange={(e) => setPrimary(e.target.value)} required maxLength={200} />
        </label>
        <label>{t("merge.duplicate_label")}
          <input list="merge-people" value={duplicate} placeholder={t("ux.merge_dup_ph")} onChange={(e) => setDuplicate(e.target.value)} required maxLength={200} />
        </label>
        <datalist id="merge-people">{people.map((p) => <option key={p} value={p} />)}</datalist>
        <label className="merge-reason">{t("merge.reason_label")}
          <input value={reason} onChange={(e) => setReason(e.target.value)} required maxLength={500} />
        </label>
        <button disabled={busy}>{t("merge.submit")}</button>
      </form>
      {message && <p className={message.ok ? "hint" : "error"} role={message.ok ? "status" : "alert"}>{message.text}</p>}
      {items.length > 0 && (
        <>
          <p className="section-label" style={{ marginTop: 14 }}>{t("merge.panel_list")}</p>
          <div className="case-list">
            {items.map((m) => (
              <div key={m.merge_id} className="case-row">
                <div className="case-row-info">
                  <span className="case-row-title">{m.duplicate_suspect_id} → {m.primary_suspect_id}</span>
                  <span className="case-row-meta">{m.reason}{m.decision_note ? ` · ${m.decision_note}` : ""}</span>
                </div>
                <span className={`status-pill status-${m.status === "approved" ? "closed" : m.status === "pending_approval" ? "open" : "under_review"}`}>{t(`merge.status_${m.status}` as "merge.status_approved")}</span>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
