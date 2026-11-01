import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { accountHolders, linkAccountHolder, unlinkAccountHolder } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { AccountHolder } from "../types";
import { useT } from "../i18n";

/** Who holds a financial account. Supervisors can add or remove a holder (audited). */
export default function AccountHolders({ accountId }: { accountId: string }) {
  const t = useT();
  const { user } = useAuth();
  const [holders, setHolders] = useState<AccountHolder[] | null>(null);
  const [suspect, setSuspect] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const load = useCallback(() => { accountHolders(accountId).then(setHolders).catch(() => setHolders([])); }, [accountId]);
  useEffect(load, [load]);

  async function add(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try { await linkAccountHolder(accountId, suspect.trim(), note.trim()); setSuspect(""); setNote(""); setMsg({ ok: true, text: t("accounts.linked") }); load(); }
    catch (err) { setMsg({ ok: false, text: err instanceof Error ? err.message : "Could not link." }); }
  }
  async function remove(s: string) {
    setMsg(null);
    try { await unlinkAccountHolder(accountId, s); setMsg({ ok: true, text: t("accounts.unlinked") }); load(); }
    catch (err) { setMsg({ ok: false, text: err instanceof Error ? err.message : "Could not unlink." }); }
  }
  const sourceText = (h: AccountHolder) => h.source === "manual" ? t("accounts.source_manual", { by: h.linked_by ?? "" }) : h.source === "backfill" ? t("accounts.source_backfill") : t("accounts.source_ingest");

  return (
    <section className="card" style={{ marginTop: 16 }} aria-labelledby="holders-h">
      <p id="holders-h" className="section-label">{t("accounts.title")}</p>
      <p className="hint">{t("accounts.hint")}</p>
      {holders && !holders.length && <p className="hint">{t("accounts.none")}</p>}
      <div className="case-list">
        {(holders ?? []).map((h) => (
          <div key={h.suspect} className="case-row">
            <div className="case-row-info">
              <Link className="case-row-title" to={`/entity/person/${encodeURIComponent(h.suspect)}`}>{h.suspect}</Link>
              <span className="case-row-meta">{sourceText(h)}{h.note ? ` · ${h.note}` : ""}</span>
            </div>
            {user?.role === "supervisor" && <button type="button" className="secondary" onClick={() => void remove(h.suspect)}>{t("accounts.unlink")}</button>}
          </div>
        ))}
      </div>
      {user?.role === "supervisor" && (
        <form onSubmit={add} className="merge-form">
          <label>{t("accounts.link_label")}<input value={suspect} onChange={(e) => setSuspect(e.target.value)} required maxLength={200} /></label>
          <label>{t("accounts.note_label")}<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
          <button>{t("accounts.link_button")}</button>
        </form>
      )}
      {msg && <p className={msg.ok ? "hint" : "error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}
    </section>
  );
}
