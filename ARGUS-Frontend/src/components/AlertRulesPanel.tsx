import { FormEvent, useCallback, useEffect, useState } from "react";
import { createRule, deleteRule, getNotificationPrefs, listAlertRules, previewRule, runRule, updateRule } from "../lib/api";
import { relativeTime } from "../lib/format";
import type { AlertRule, AlertRuleType, NotificationPrefs, RulePreview } from "../types";
import { useT, type TKey } from "../i18n";

const PATTERN_TYPES = ["phone_cluster_hub", "financial_structuring", "central_network_hub", "repeat_offender_recurrence", "co_accused_cluster"];

function summary(r: AlertRule, t: ReturnType<typeof useT>): string {
  const p = r.params as Record<string, unknown>;
  if (r.rule_type === "entity") return r.entity_value ?? "";
  if (r.rule_type === "burner_phone") return t("notif.summary_burner", { min: String(p.min_callers ?? ""), days: String(p.window_days ?? "") });
  return t("notif.summary_pattern", { conf: String(Math.round(Number(p.min_confidence ?? 0) * 100)), type: p.pattern_type ? ` · ${String(p.pattern_type).replace(/_/g, " ")}` : "" });
}

/** Create, preview, pause, run and delete your alert rules. */
export default function AlertRulesPanel({ onAlertsChanged }: { onAlertsChanged: () => void }) {
  const t = useT();
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null);
  const [type, setType] = useState<AlertRuleType>("entity");
  const [entity, setEntity] = useState("");
  const [name, setName] = useState("");
  const [minCallers, setMinCallers] = useState(10);
  const [windowDays, setWindowDays] = useState(7);
  const [minConf, setMinConf] = useState(80);
  const [patternType, setPatternType] = useState("");
  const [severity, setSeverity] = useState<"normal" | "high">("normal");
  const [email, setEmail] = useState(false);
  const [sms, setSms] = useState(false);
  const [preview, setPreview] = useState<RulePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(() => { listAlertRules().then(setRules).catch(() => undefined); }, []);
  useEffect(() => { load(); getNotificationPrefs().then(setPrefs).catch(() => undefined); }, [load]);

  const params = (): Record<string, unknown> =>
    type === "burner_phone" ? { min_callers: minCallers, window_days: windowDays, severity }
      : type === "pattern" ? { min_confidence: minConf / 100, pattern_type: patternType || null, severity } : {};
  const fail = (e: unknown) => setMsg({ ok: false, text: e instanceof Error ? e.message : "Request failed." });

  async function doPreview() {
    setMsg(null); setBusy(true);
    try { if (type !== "entity") setPreview(await previewRule(type, params())); } catch (e) { fail(e); } finally { setBusy(false); }
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); setMsg(null); setBusy(true);
    try {
      await createRule({ rule_type: type, name: name.trim() || undefined, entity_value: type === "entity" ? entity.trim() : undefined, params: params(), notify_email: email, notify_sms: sms });
      setEntity(""); setName(""); setPreview(null); setMsg({ ok: true, text: t("notif.created") }); load();
    } catch (err) { fail(err); } finally { setBusy(false); }
  }

  return (
    <section className="grid-2">
      <div className="card">
        <h2 className="card-heading">{t("notif.new_rule")}</h2>
        <p className="hint">{t("notif.rules_hint")}</p>
        <form onSubmit={submit}>
          <label>{t("notif.rule_type")}
            <select value={type} onChange={(e) => { setType(e.target.value as AlertRuleType); setPreview(null); }}>
              {(["entity", "burner_phone", "pattern"] as const).map((k) => <option key={k} value={k}>{t(`notif.type_${k}` as TKey)}</option>)}
            </select>
          </label>
          {type === "entity" && <label>{t("notif.entity_label")}<input value={entity} onChange={(e) => setEntity(e.target.value)} required maxLength={200} /></label>}
          {type === "burner_phone" && <div className="merge-form">
            <label>{t("notif.min_callers")}<input type="number" min={3} max={1000} value={minCallers} onChange={(e) => setMinCallers(Number(e.target.value))} /></label>
            <label>{t("notif.window_days")}<input type="number" min={1} max={365} value={windowDays} onChange={(e) => setWindowDays(Number(e.target.value))} /></label>
          </div>}
          {type === "pattern" && <div className="merge-form">
            <label>{t("notif.min_confidence")}: {minConf}%<input type="range" min={50} max={100} step={5} value={minConf} onChange={(e) => setMinConf(Number(e.target.value))} /></label>
            <label>{t("notif.pattern_type")}
              <select value={patternType} onChange={(e) => setPatternType(e.target.value)}><option value="">{t("notif.any_type")}</option>{PATTERN_TYPES.map((p) => <option key={p} value={p}>{p.replace(/_/g, " ")}</option>)}</select>
            </label>
          </div>}
          {type !== "entity" && <label>{t("notif.severity")}<select value={severity} onChange={(e) => setSeverity(e.target.value as "normal" | "high")}><option value="normal">{t("notif.sev_normal")}</option><option value="high">{t("notif.sev_high")}</option></select></label>}
          <label>{t("notif.name_label")}<input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={email} disabled={!prefs?.email_available} onChange={(e) => setEmail(e.target.checked)} />{t("notif.notify_email")}</label>
          <label className="checkbox-row"><input type="checkbox" checked={sms} disabled={!prefs?.sms_available} onChange={(e) => setSms(e.target.checked)} />{t("notif.notify_sms")}</label>
          <div className="page-actions">
            {type !== "entity" && <button type="button" className="secondary" disabled={busy} onClick={() => void doPreview()}>{t("notif.preview")}</button>}
            <button disabled={busy}>{t("notif.create")}</button>
          </div>
        </form>
        {preview && (
          <div role="status" style={{ marginTop: 10 }}>
            <strong>{preview.total ? t("notif.preview_result", { n: preview.total }) : t("notif.preview_none")}</strong>
            <ul>{preview.matches.map((m, i) => <li key={i}>{m.message}</li>)}</ul>
          </div>
        )}
        {msg && <p className={msg.ok ? "hint" : "error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}
      </div>

      <div className="card">
        <h2 className="card-heading">{t("notif.rules_title")}</h2>
        {!rules.length && <p className="hint">{t("notif.no_rules")}</p>}
        <div className="case-list">
          {rules.map((r) => (
            <div key={r.rule_id} className="case-row" style={{ cursor: "default", opacity: r.active ? 1 : 0.6 }}>
              <div className="case-row-info">
                <span className="case-row-title">{r.name || t(`notif.type_${r.rule_type}` as TKey)}</span>
                <span className="case-row-meta">{summary(r, t)} · {r.legacy ? t("notif.legacy") : r.last_evaluated_at ? t("notif.last_run", { when: relativeTime(r.last_evaluated_at) }) : r.rule_type === "entity" ? "" : t("notif.never_run")}{r.notify_email ? " · ✉" : ""}{r.notify_sms ? " · SMS" : ""}</span>
              </div>
              <div className="user-actions">
                <button type="button" className="link-btn" onClick={() => void updateRule(r.rule_id, { active: !r.active }).then(load).catch(fail)}>{r.active ? t("notif.pause") : t("notif.resume")}</button>
                {r.rule_type !== "entity" && <button type="button" className="link-btn" onClick={() => void runRule(r.rule_id).then((o) => { setMsg({ ok: true, text: t("notif.run_result", { created: o.created, matches: o.matches }) }); load(); onAlertsChanged(); }).catch(fail)}>{t("notif.run_now")}</button>}
                <button type="button" className="link-btn" onClick={() => { if (window.confirm(t("notif.confirm_delete"))) void deleteRule(r.rule_id).then(() => { setMsg({ ok: true, text: t("notif.deleted") }); load(); }).catch(fail); }}>{t("notif.delete")}</button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
