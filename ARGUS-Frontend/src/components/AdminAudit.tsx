import { useCallback, useEffect, useState } from "react";
import { auditActions, exportAuditCsv, searchAudit, type AuditRow, type AuditSearch } from "../lib/api";
import { useT } from "../i18n";

const PAGE = 50;
const ROLES = ["admin", "supervisor", "analyst", "investigator", "anonymous"];

/** Audit-log search: free text, user, role, action, resource and date filters, paging, and CSV export of the same filter. */
export default function AdminAudit() {
  const t = useT();
  const [f, setF] = useState<AuditSearch>({});
  const [applied, setApplied] = useState<AuditSearch>({});
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: AuditRow[] } | null>(null);
  const [actions, setActions] = useState<{ action: string; count: number }[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setError("");
    searchAudit(applied, PAGE, offset).then(setData).catch((e: unknown) => setError(e instanceof Error ? e.message : t("adminrep.load_failed")));
  }, [applied, offset, t]);
  useEffect(load, [load]);
  useEffect(() => { auditActions().then(setActions).catch(() => undefined); }, []);

  const set = (patch: Partial<AuditSearch>) => setF((p) => ({ ...p, ...patch }));
  const day = (v: string, end: boolean) => (v ? (end ? `${v}T23:59:59` : `${v}T00:00:00`) : undefined);
  const apply = (e: React.FormEvent) => { e.preventDefault(); setOffset(0); setApplied({ ...f, start: day(f.start ?? "", false), end: day(f.end ?? "", true) }); };
  const clear = () => { setF({}); setOffset(0); setApplied({}); };
  async function download() {
    try {
      const blob = await exportAuditCsv(applied);
      const url = URL.createObjectURL(blob); const a = document.createElement("a");
      a.href = url; a.download = "argus-audit-log.csv"; a.click(); URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : t("adminrep.load_failed")); }
  }
  const total = data?.total ?? 0;

  return (
    <section className="card">
      <div className="card-title"><span>{t("adminrep.audit_title")}</span><span className="hint">{t("adminrep.matches", { n: total })}</span></div>
      <form className="filter-row" onSubmit={apply} style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
        <input aria-label={t("adminrep.search")} placeholder={t("adminrep.search")} value={f.q ?? ""} onChange={(e) => set({ q: e.target.value })} style={{ flex: 2, minWidth: 200 }} />
        <input aria-label={t("adminrep.user")} placeholder={t("adminrep.user")} value={f.user ?? ""} onChange={(e) => set({ user: e.target.value })} style={{ flex: 1, minWidth: 130 }} />
        <select aria-label={t("adminrep.role")} value={f.role ?? ""} onChange={(e) => set({ role: e.target.value })}>
          <option value="">{t("adminrep.any_role")}</option>{ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <select aria-label={t("adminrep.action")} value={f.action?.[0] ?? ""} onChange={(e) => set({ action: e.target.value ? [e.target.value] : [] })}>
          <option value="">{t("adminrep.any_action")}</option>{actions.map((a) => <option key={a.action} value={a.action}>{a.action} ({a.count})</option>)}
        </select>
        <input aria-label={t("adminrep.resource")} placeholder={t("adminrep.resource")} value={f.resource ?? ""} onChange={(e) => set({ resource: e.target.value })} style={{ flex: 1, minWidth: 130 }} />
        <label className="hint">{t("adminrep.from")} <input type="date" value={f.start ?? ""} onChange={(e) => set({ start: e.target.value })} /></label>
        <label className="hint">{t("adminrep.to")} <input type="date" value={f.end ?? ""} onChange={(e) => set({ end: e.target.value })} /></label>
        <button>{t("adminrep.apply")}</button>
        <button type="button" className="secondary" onClick={clear}>{t("adminrep.clear")}</button>
        <button type="button" className="secondary" onClick={download} disabled={!total}>{t("adminrep.export_csv")}</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="audit-scroll">
        <table className="audit-table">
          <thead><tr><th>{t("adminrep.user")}</th><th>{t("adminrep.role")}</th><th>{t("adminrep.action")}</th><th>{t("adminrep.resource")}</th><th>{t("adminrep.justification")}</th><th>{t("adminrep.when")}</th></tr></thead>
          <tbody>
            {data?.items.map((a) => (
              <tr key={a.audit_id}>
                <td style={{ fontWeight: 600 }}>{a.user}</td><td>{a.role}</td>
                <td style={{ fontFamily: "var(--mono, monospace)", fontSize: "0.75rem" }}>{a.action}</td>
                <td style={{ color: "var(--text-3)", maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={a.resource}>{a.resource}</td>
                <td style={{ color: "var(--text-3)", maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis" }} title={a.justification ?? ""}>{a.justification ?? "—"}</td>
                <td style={{ whiteSpace: "nowrap" }}>{new Date(a.occurred_at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}</td>
              </tr>
            ))}
            {data && !data.items.length && <tr><td colSpan={6} className="hint" style={{ textAlign: "center", padding: 20 }}>{t("adminrep.none")}</td></tr>}
          </tbody>
        </table>
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 10 }}>
        <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{t("adminrep.prev")}</button>
        <span className="hint">{total ? `${offset + 1}–${Math.min(offset + PAGE, total)} / ${total}` : "0"}</span>
        <button className="secondary" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>{t("adminrep.next")}</button>
      </div>
    </section>
  );
}
