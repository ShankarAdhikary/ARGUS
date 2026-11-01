import { useEffect, useState } from "react";
import { accessReport, loginActivity, notificationHealth, type AccessReport, type LoginActivity, type NotificationHealth } from "../lib/api";
import { useT } from "../i18n";

const when = (v: string | null) => (v ? new Date(v).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" }) : "—");

/** Login activity, jurisdiction-access report and notification delivery health. Counts only; never content. */
export default function AdminActivity() {
  const t = useT();
  const [days, setDays] = useState(7);
  const [login, setLogin] = useState<LoginActivity | null>(null);
  const [access, setAccess] = useState<AccessReport | null>(null);
  const [notif, setNotif] = useState<NotificationHealth | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    const fail = (e: unknown) => setError(e instanceof Error ? e.message : t("adminrep.load_failed"));
    loginActivity(days).then(setLogin).catch(fail);
    accessReport(days * 4).then(setAccess).catch(fail);
    notificationHealth().then(setNotif).catch(() => undefined);
  }, [days, t]);

  const maxDay = Math.max(1, ...(login?.daily.map((d) => d.successes + d.failures) ?? [1]));

  return (
    <div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 12 }}>
        <label className="hint">{t("adminrep.period")}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ marginLeft: 6 }}>
            {[1, 7, 30, 90].map((d) => <option key={d} value={d}>{t("adminrep.days", { n: d })}</option>)}
          </select>
        </label>
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <section className="card" style={{ marginBottom: 16 }}>
        <div className="card-title"><span>{t("adminrep.login_title")}</span></div>
        {login && <>
          <div role="img" aria-label={t("adminrep.login_chart")} style={{ display: "flex", alignItems: "flex-end", gap: 4, height: 90, marginBottom: 12 }}>
            {login.daily.map((d) => (
              <div key={d.day} title={`${d.day}: ${d.successes} / ${d.failures}`} style={{ flex: 1, maxWidth: 56, display: "flex", flexDirection: "column", justifyContent: "flex-end", height: "100%" }}>
                <div style={{ height: `${(d.failures / maxDay) * 100}%`, background: "var(--red)" }} />
                <div style={{ height: `${(d.successes / maxDay) * 100}%`, background: "var(--green)" }} />
              </div>
            ))}
            {!login.daily.length && <span className="hint">{t("adminrep.none")}</span>}
          </div>
          <p className="hint"><span style={{ color: "var(--green)" }}>■</span> {t("adminrep.successes")} &nbsp; <span style={{ color: "var(--red)" }}>■</span> {t("adminrep.failures")}</p>
          <h4>{t("adminrep.failing")}</h4>
          <table className="audit-table"><thead><tr><th>{t("adminrep.account")}</th><th>{t("adminrep.failed")}</th><th>{t("adminrep.lockouts")}</th><th>{t("adminrep.mfa_failed")}</th><th>{t("adminrep.last_attempt")}</th></tr></thead>
            <tbody>
              {login.failing_accounts.map((a) => <tr key={a.account}><td>{a.account}</td><td>{a.failed}</td><td>{a.lockouts}</td><td>{a.mfa_failed}</td><td>{when(a.last_attempt)}</td></tr>)}
              {!login.failing_accounts.length && <tr><td colSpan={5} className="hint">{t("adminrep.none")}</td></tr>}
            </tbody></table>
          <h4>{t("adminrep.dormant", { n: login.dormant_days })}</h4>
          <table className="audit-table"><thead><tr><th>{t("adminrep.account")}</th><th>{t("adminrep.role")}</th><th>{t("adminrep.jurisdiction")}</th><th>{t("adminrep.last_login")}</th></tr></thead>
            <tbody>
              {login.dormant.map((u) => <tr key={u.employee_id}><td>{u.full_name} ({u.employee_id})</td><td>{u.role}</td><td>{u.jurisdiction || "—"}</td><td>{u.last_login_at ? when(u.last_login_at) : t("adminrep.never")}</td></tr>)}
              {!login.dormant.length && <tr><td colSpan={4} className="hint">{t("adminrep.none")}</td></tr>}
            </tbody></table>
        </>}
      </section>

      <section className="card" style={{ marginBottom: 16 }}>
        <div className="card-title"><span>{t("adminrep.access_title")}</span><span className="hint">{t("adminrep.days", { n: access?.days ?? days * 4 })}</span></div>
        {access && <>
          {access.investigators_without_jurisdiction > 0 && <p className="error" role="alert">{t("adminrep.unscoped", { n: access.investigators_without_jurisdiction })}</p>}
          <table className="audit-table"><thead><tr><th>{t("adminrep.user")}</th><th>{t("adminrep.role")}</th><th>{t("adminrep.out_of_jur")}</th><th>{t("adminrep.sens_denied")}</th><th>{t("adminrep.sens_views")}</th><th>{t("adminrep.exports")}</th></tr></thead>
            <tbody>
              {access.by_user.map((u) => <tr key={u.user + u.role}><td>{u.user}</td><td>{u.role}</td><td>{u.out_of_jurisdiction}</td><td>{u.sensitive_denied}</td><td>{u.sensitive_views}</td><td>{u.exports}</td></tr>)}
              {!access.by_user.length && <tr><td colSpan={6} className="hint">{t("adminrep.none")}</td></tr>}
            </tbody></table>
          <h4>{t("adminrep.matrix")}</h4>
          <table className="audit-table"><thead><tr><th>{t("adminrep.jurisdiction")}</th><th>{t("adminrep.role")}</th><th>{t("adminrep.active_users")}</th></tr></thead>
            <tbody>{access.jurisdiction_matrix.map((m) => <tr key={m.jurisdiction + m.role}><td>{m.jurisdiction}</td><td>{m.role}</td><td>{m.active_users}</td></tr>)}</tbody></table>
          <h4>{t("adminrep.recent_denials")}</h4>
          <table className="audit-table"><tbody>
            {access.recent_denials.map((d, i) => <tr key={i}><td>{when(d.occurred_at)}</td><td>{d.user}</td><td>{d.action}</td><td>{d.resource}</td></tr>)}
            {!access.recent_denials.length && <tr><td className="hint">{t("adminrep.none")}</td></tr>}
          </tbody></table>
        </>}
      </section>

      {notif && (
        <section className="card">
          <div className="card-title"><span>{t("adminrep.notif_title")}</span></div>
          <div className="stat-row">
            {notif.counts.map((c) => <div key={c.channel + c.status} className={`stat-tile ${c.status === "failed" ? "stat-warn" : ""}`}><span className="stat-value">{c.count}</span><span className="stat-label">{c.channel} · {c.status}</span></div>)}
            {!notif.counts.length && <span className="hint">{t("adminrep.none")}</span>}
          </div>
          {notif.recent_errors.map((e, i) => <p key={i} className="hint">{e.channel} ×{e.count}: {e.error}</p>)}
        </section>
      )}
    </div>
  );
}
