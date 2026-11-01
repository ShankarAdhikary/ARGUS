import { useEffect, useState } from "react";
import { getNotificationPrefs, setNotificationPrefs } from "../lib/api";
import type { NotificationPrefs } from "../types";
import { useT } from "../i18n";

/** Opt in to email / SMS. Contact details are set by an administrator, so an alert cannot be redirected to an unverified address. */
export default function NotificationSettings() {
  const t = useT();
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { getNotificationPrefs().then(setPrefs).catch((e: unknown) => setMsg({ ok: false, text: e instanceof Error ? e.message : "Could not load." })); }, []);

  async function change(next: { notify_email: boolean; notify_sms: boolean }) {
    setMsg(null);
    try { await setNotificationPrefs(next.notify_email, next.notify_sms); setPrefs((p) => (p ? { ...p, ...next } : p)); setMsg({ ok: true, text: t("notif.prefs_saved") }); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error ? e.message : "Could not save." }); }
  }
  if (!prefs) return <section className="card">{msg && <p className="error" role="alert">{msg.text}</p>}</section>;
  if (prefs.supported === false) return <section className="card"><p className="hint">{t("notif.managed_externally")}</p></section>;
  const row = (label: string, on: boolean, contact: string | null, available: boolean | undefined, key: "notify_email" | "notify_sms") => (
    <label className="checkbox-row" style={{ alignItems: "flex-start" }}>
      <input type="checkbox" checked={on} disabled={!contact || !available && !on} onChange={(e) => void change({ notify_email: key === "notify_email" ? e.target.checked : prefs.notify_email, notify_sms: key === "notify_sms" ? e.target.checked : prefs.notify_sms })} />
      <span>{label}<br /><span className="hint">{contact ? t("notif.contact_on_file", { value: contact }) : t("notif.no_contact")}{contact && !available ? ` · ${t("notif.not_configured")}` : ""}</span></span>
    </label>
  );
  return (
    <section className="card" style={{ maxWidth: 640 }} aria-labelledby="notif-h">
      <h2 id="notif-h" className="card-heading">{t("notif.settings_title")}</h2>
      <p className="hint">{t("notif.settings_hint")}</p>
      {row(t("notif.email_on"), prefs.notify_email, prefs.email, prefs.email_available, "notify_email")}
      {row(t("notif.sms_on"), prefs.notify_sms, prefs.phone, prefs.sms_available, "notify_sms")}
      {msg && <p className={msg.ok ? "hint" : "error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}
    </section>
  );
}
