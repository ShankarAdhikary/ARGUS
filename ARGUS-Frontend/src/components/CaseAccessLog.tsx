import { useEffect, useState } from "react";
import { caseAccessLog, type CaseAccessLog as Log } from "../lib/api";
import { useT } from "../i18n";

/** Who opened, exported or tried to open this case (administrators and supervisors). */
export default function CaseAccessLog({ caseId }: { caseId: string }) {
  const t = useT();
  const [log, setLog] = useState<Log | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { caseAccessLog(caseId).then(setLog).catch((e: unknown) => setError(e instanceof Error ? e.message : t("adminrep.load_failed"))); }, [caseId, t]);
  if (error) return <p className="error" role="alert">{error}</p>;
  if (!log) return <p className="hint">…</p>;
  return (
    <section className="card">
      <div className="card-title"><span>{t("adminrep.who_viewed")}</span>{log.is_sensitive && <span className="hint">{t("adminrep.sensitive")}</span>}</div>
      <table className="audit-table"><thead><tr><th>{t("adminrep.user")}</th><th>{t("adminrep.role")}</th><th>{t("adminrep.events")}</th><th>{t("adminrep.denied")}</th><th>{t("adminrep.last_seen")}</th></tr></thead>
        <tbody>
          {log.viewers.map((v) => <tr key={v.user + v.role}><td>{v.user}</td><td>{v.role}</td><td>{v.events}</td><td>{v.denied}</td><td>{new Date(v.last_at).toLocaleString("en-IN")}</td></tr>)}
          {!log.viewers.length && <tr><td colSpan={5} className="hint">{t("adminrep.none")}</td></tr>}
        </tbody></table>
      <h4>{t("adminrep.history")}</h4>
      <table className="audit-table"><thead><tr><th>{t("adminrep.when")}</th><th>{t("adminrep.user")}</th><th>{t("adminrep.action")}</th><th>{t("adminrep.justification")}</th></tr></thead>
        <tbody>
          {log.events.map((e, i) => <tr key={i}><td>{new Date(e.occurred_at).toLocaleString("en-IN")}</td><td>{e.user}</td><td style={{ fontFamily: "var(--mono, monospace)", fontSize: "0.75rem" }}>{e.action}</td><td>{e.justification ?? "—"}</td></tr>)}
        </tbody></table>
    </section>
  );
}
