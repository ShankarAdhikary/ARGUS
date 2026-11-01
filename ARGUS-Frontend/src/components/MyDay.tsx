import { Link } from "react-router-dom";
import { myDay } from "../lib/api";
import { countdownText, toneOf } from "../lib/planning";
import { useAsync } from "../lib/useAsync";
import { useT, type TKey } from "../i18n";

/** The morning view: what needs this person today. Counts and titles only. */
export default function MyDay() {
  const t = useT();
  const day = useAsync(myDay);
  const d = day.data;
  if (day.loading && !d) return <section className="card" style={{ marginBottom: 18 }}><div className="skeleton-row" style={{ height: 80 }} aria-busy="true" /></section>;
  if (day.error || !d) return null;               // the dashboard still works without it
  const unassigned = d.unassigned ?? [];
  const nothing = !unassigned.length && !d.deadlines.length && !d.overdue_cases.length && !d.changed_by_others.length && !d.unread_alerts && !d.merges_waiting.length;
  return (
    <section className="card my-day" style={{ marginBottom: 18 }} aria-labelledby="myday-h">
      <div className="card-title">
        <h2 id="myday-h" className="card-heading">{t("plan.my_title")}</h2>
        <span className="hint">{t(d.scope === "assigned" ? "plan.my_hint_assigned" : "plan.my_hint_all")} · {t(d.scope === "assigned" ? "ux.my_assigned_count" : "plan.my_open", { n: String(d.open_cases) })}</span>
      </div>
      {nothing && <p className="hint">{t("plan.my_clear")}</p>}
      {unassigned.length > 0 && <>
        <h3 className="section-label">{t("ux.my_unassigned")}</h3>
        <p className="hint" style={{ margin: "0 0 6px" }}>{t("ux.my_unassigned_hint")}</p>
        <ul className="plain-list">{unassigned.slice(0, 5).map((c) => (
          <li key={c.case_id} className="deadline-row"><Link to={`/cases/${c.case_id}`}><strong>{c.title}</strong> <span className="hint">· {c.fir_number}</span></Link></li>))}
        </ul>
      </>}
      {d.deadlines.length > 0 && <>
        <h3 className="section-label">{t("plan.my_deadlines")}</h3>
        <ul className="plain-list">
          {d.deadlines.slice(0, 6).map((x) => { const cd = countdownText(x.state, x.days_left); return (
            <li key={x.deadline_id} className="deadline-row">
              <Link to={`/cases/${x.case_id}`}><strong>{x.title}</strong> <span className="hint">· {x.case_title}</span></Link>
              <span className={`status-pill dl-${toneOf(x.state)}`}>{t(cd.key as TKey, cd.params)}</span>
            </li>); })}
        </ul>
      </>}
      {d.overdue_cases.length > 0 && <>
        <h3 className="section-label">{t("plan.my_overdue")}</h3>
        <ul className="plain-list">{d.overdue_cases.slice(0, 5).map((c) => (
          <li key={c.case_id} className="deadline-row"><Link to={`/cases/${c.case_id}`}>{c.title}</Link><span className="status-pill dl-alert">{t("plan.days_overdue", { n: String(c.days_overdue) })}</span></li>))}
        </ul>
      </>}
      {d.changed_by_others.length > 0 && <>
        <h3 className="section-label">{t("plan.my_changed")}</h3>
        <ul className="plain-list">{d.changed_by_others.slice(0, 5).map((c) => (
          <li key={c.case_id} className="deadline-row"><Link to={`/cases/${c.case_id}`}>{c.title}</Link><span className="hint">{t("plan.my_events", { n: String(c.events) })} · {t("plan.my_by", { names: c.by.join(", ") })}</span></li>))}
        </ul>
      </>}
      <div className="hint" style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 8 }}>
        {d.unread_alerts > 0 && <Link to="/alerts">{t("plan.my_alerts")}: {d.unread_alerts}</Link>}
        {d.merges_waiting.length > 0 && <span>{t("plan.my_merges")}: {d.merges_waiting.length}</span>}
      </div>
    </section>
  );
}
