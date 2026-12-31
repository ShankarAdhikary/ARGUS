import { useEffect, useState } from "react";
import PageHeader from "../components/PageHeader";
import AdminUsers from "../components/AdminUsers";
import AdminAudit from "../components/AdminAudit";
import AdminActivity from "../components/AdminActivity";
import { adminMfaReset, health, ingestionHealth } from "../lib/api";
import type { IngestionHealth } from "../types";
import { useT } from "../i18n";

export default function Admin() {
  const t = useT();
  const [ingestion, setIngestion] = useState<IngestionHealth | null>(null);
  const [deps, setDeps] = useState<Record<string, boolean> | null>(null);
  const [resetId, setResetId] = useState("");
  const [resetMsg, setResetMsg] = useState("");
  const [tab, setTab] = useState<"overview" | "users" | "audit" | "activity">("overview");

  useEffect(() => {
    ingestionHealth().then(setIngestion).catch(() => {});
    health().then((h) => setDeps(h.dependencies)).catch(() => setDeps(null));
  }, []);

  return (
    <main>
      <PageHeader eyebrow={t("admin.eyebrow")} title={t("admin.title")}>
        {t("shell.adm_intro")}
      </PageHeader>

      <div className="tab-bar">
        {(["overview", "users", "audit", "activity"] as const).map((k) => (
          <button key={k} type="button" className={`tab ${tab === k ? "tab-active" : ""}`} onClick={() => setTab(k)}>{t(`adminrep.tab_${k}`)}</button>
        ))}
      </div>
      {tab === "users" && <AdminUsers />}
      {tab === "audit" && <AdminAudit />}
      {tab === "activity" && <AdminActivity />}

      {tab === "overview" && <>
      {/* Infrastructure status */}
      <span className="section-label">{t("shell.adm_infra")}</span>
      <div className="infra-grid" style={{ marginBottom: 24 }}>
        {deps
          ? Object.entries(deps).map(([name, ready]) => (
              <div key={name} className={`infra-tile ${ready ? "ok" : "down"}`}>
                <span className={`dot ${ready ? "ok" : "alert"}`} />
                <span className={`infra-status ${ready ? "" : ""}`} style={{ color: ready ? "var(--green)" : "var(--red)" }}>
                  {ready ? t("shell.adm_online") : t("shell.adm_down")}
                </span>
                <span className="infra-name">{name}</span>
              </div>
            ))
          : <p className="hint">{t("shell.adm_infra_hint")}</p>}
      </div>

      {/* Ingestion health */}
      <span className="section-label">{t("shell.adm_pipeline")}</span>
      {ingestion && (
        <div className="status-card" style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className={`dot ${ingestion.status === "healthy" ? "ok" : "warn"}`} />
            <span style={{ fontWeight: 700, fontSize: "0.875rem", color: ingestion.status === "healthy" ? "var(--green)" : "var(--amber)" }}>
              {ingestion.status === "healthy" ? t("shell.adm_healthy") : t("shell.adm_attention")}
            </span>
            {ingestion.lastRun && (
              <span className="hint">{t("shell.adm_last_run", { when: new Date(ingestion.lastRun).toLocaleString("en-IN") })}</span>
            )}
          </div>
        </div>
      )}
      <div className="stat-row" style={{ marginBottom: 24 }}>
        <div className="stat-tile"><span className="stat-value">{ingestion?.queued ?? "—"}</span><span className="stat-label">{t("shell.adm_queued")}</span></div>
        <div className="stat-tile"><span className="stat-value">{ingestion?.processing ?? "—"}</span><span className="stat-label">{t("shell.adm_processing")}</span></div>
        <div className="stat-tile stat-success"><span className="stat-value">{ingestion?.processed ?? "—"}</span><span className="stat-label">{t("shell.adm_processed")}</span></div>
        <div className="stat-tile stat-warn"><span className="stat-value">{ingestion?.quarantined ?? "—"}</span><span className="stat-label">{t("shell.adm_quarantined")}</span></div>
      </div>

      {/* Account recovery */}
      <span className="section-label">{t("shell.adm_recovery")}</span>
      <form
        className="status-card"
        style={{ marginBottom: 24, gap: 10, flexWrap: "wrap" }}
        onSubmit={(e) => {
          e.preventDefault();
          if (!resetId.trim() || !window.confirm(`Reset two-step verification for ${resetId.trim()}? They will have to enrol again.`)) return;
          adminMfaReset(resetId.trim())
            .then(() => setResetMsg(`Two-step verification reset for ${resetId.trim()}.`))
            .catch((err: unknown) => setResetMsg(err instanceof Error ? err.message : "Reset failed."));
        }}
      >
        <label className="sr-only" htmlFor="admin-mfa-reset-id">{t("shell.adm_mfa_placeholder")}</label>
        <input id="admin-mfa-reset-id" value={resetId} onChange={(e) => setResetId(e.target.value)} placeholder={t("shell.adm_mfa_placeholder")} style={{ flex: 1, minWidth: 240 }} />
        <button className="secondary" disabled={!resetId.trim()}>{t("shell.adm_mfa_button")}</button>
        {resetMsg && <span className="hint" role="status">{resetMsg}</span>}
      </form>

      </>}
    </main>
  );
}
