import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import AlertRulesPanel from "../components/AlertRulesPanel";
import NotificationSettings from "../components/NotificationSettings";
import { listAlerts, markAlertRead, markAllAlertsRead } from "../lib/api";
import { relativeTime } from "../lib/format";
import type { AlertRecord } from "../types";
import { useT, type TKey } from "../i18n";

export default function Alerts() {
  const t = useT();
  const [alerts, setAlerts] = useState<AlertRecord[]>([]);
  const [tab, setTab] = useState<"inbox" | "rules" | "settings">("inbox");
  const [filter, setFilter] = useState<"unread" | "all">("unread");
  const refresh = useCallback(() => { listAlerts().then(setAlerts).catch(() => undefined); }, []);
  useEffect(refresh, [refresh]);

  const unread = alerts.filter((a) => !a.read_status);
  const visible = filter === "unread" ? unread : alerts;
  const href = (a: AlertRecord) => a.link ?? (a.entity_value ? `/search?q=${encodeURIComponent(a.entity_value)}` : "/alerts");

  async function readOne(id: string) {
    setAlerts((prev) => prev.map((a) => (a.alert_id === id ? { ...a, read_status: true } : a)));
    await markAlertRead(id).catch(refresh);
  }
  async function readAll() {
    setAlerts((prev) => prev.map((a) => ({ ...a, read_status: true })));
    await markAllAlertsRead().catch(refresh);
  }

  return (
    <main>
      <PageHeader eyebrow={t("alerts.eyebrow")} title={t("alerts.title")}>
        {unread.length > 0 && <strong style={{ color: "var(--amber)" }}>{t("notif.unread", { n: unread.length })}</strong>}
      </PageHeader>
      <div className="tab-bar">
        {(["inbox", "rules", "settings"] as const).map((k) => (
          <button key={k} type="button" className={`tab ${tab === k ? "tab-active" : ""}`} onClick={() => setTab(k)}>{t(`notif.tab_${k}` as TKey)}</button>
        ))}
      </div>

      {tab === "inbox" && (
        <section className="card">
          <div className="card-title">
            <div className="filter-row" role="tablist" aria-label={t("notif.tab_inbox")}>
              {(["unread", "all"] as const).map((f) => (
                <button key={f} type="button" role="tab" aria-selected={filter === f} className={`chip ${filter === f ? "chip-active" : ""}`} onClick={() => setFilter(f)}>
                  {t(f === "unread" ? "notif.unread" : "notif.all", { n: f === "unread" ? unread.length : alerts.length })}
                </button>
              ))}
            </div>
            {unread.length > 0 ? <button type="button" className="link-btn" onClick={() => void readAll()}>{t("notif.mark_all", { n: unread.length })}</button> : <span className="hint">{t("notif.total", { n: alerts.length })}</span>}
          </div>
          <div className="alert-list">
            {visible.map((a) => (
              <div key={a.alert_id} className={`alert-row alert-row-split ${!a.read_status ? "alert-unread" : ""}`}>
                <span className={`dot ${a.read_status ? "" : a.severity === "high" ? "alert" : "warn"}`} style={{ marginTop: 6, flexShrink: 0 }} aria-hidden="true" />
                <Link to={href(a)} className="alert-row-body" style={{ flex: 1, textDecoration: "none" }}>
                  <p className="alert-row-msg">
                    <span className="chip">{t(`notif.kind_${a.kind ?? "watch"}` as TKey)}</span>{" "}
                    {a.severity === "high" && <span className="prio-pill prio-urgent">{t("notif.high")}</span>} {a.message}
                  </p>
                  <span className="hint" title={new Date(a.triggered_at).toLocaleString("en-IN")}>{relativeTime(a.triggered_at)}</span>
                </Link>
                {!a.read_status && <button type="button" className="link-btn" onClick={() => void readOne(a.alert_id)} aria-label={`${t("notif.mark_read")}: ${a.message}`}>{t("notif.mark_read")}</button>}
              </div>
            ))}
            {!visible.length && <p className="hint">{filter === "unread" && alerts.length ? t("notif.caught_up") : t("notif.empty")}</p>}
          </div>
        </section>
      )}
      {tab === "rules" && <AlertRulesPanel onAlertsChanged={refresh} />}
      {tab === "settings" && <NotificationSettings />}
    </main>
  );
}
