import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import Skeleton from "../components/Skeleton";
import { bulkUpdateCases, createCase, listCases, type CaseChanges } from "../lib/api";
import { useAuth } from "../lib/auth";
import { canEditCases, dueState, localToday } from "../lib/caseLifecycle";
import type { BulkResult, CaseSummary } from "../types";
import { useT } from "../i18n";

export default function Cases() {
  const t = useT();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [cases, setCases]         = useState<CaseSummary[]>([]);
  const [view, setView] = useState<"all" | "mine" | "unassigned" | "overdue">(() => (new URLSearchParams(window.location.search).get("view") as "mine" | "overdue" | null) ?? "all");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [sort, setSort] = useState("opened");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkMsg, setBulkMsg] = useState<{ ok: boolean; text: string; failures?: string[] } | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkReason, setBulkReason] = useState("");
  const [bulkClosing, setBulkClosing] = useState(false);
  const canBulk = canEditCases(user?.role);
  const [loading, setLoading]     = useState(true);
  const [searchParams, setSearchParams] = useSearchParams();
  const [showForm, setShowForm]   = useState(searchParams.get("new") === "1");
  const [busy, setBusy]           = useState(false);
  const [error, setError]         = useState("");
  const [title, setTitle]         = useState("");
  const [firNumber, setFirNumber] = useState("");
  const { user: me } = useAuth();
  const locked = me?.role === "investigator";             // investigators can only open cases in their own jurisdiction
  const [jurisdiction, setJurisdiction] = useState(me?.role === "investigator" ? me.jurisdiction : "");
  const [isSensitive, setIsSensitive]   = useState(false);
  const [sensitivityReason, setSensitivityReason] = useState("");

  function refresh() {
    setLoading(true);
    listCases({
      assigned_to: view === "mine" ? "me" : view === "unassigned" ? "unassigned" : undefined,
      overdue: view === "overdue", priority: priorityFilter || undefined, sort,
    })
      .then((rows) => { setCases(rows); setSelected((prev) => new Set([...prev].filter((id) => rows.some((r) => r.case_id === id)))); })
      .catch(() => setError("Could not load cases."))
      .finally(() => setLoading(false));
  }

  useEffect(refresh, [view, priorityFilter, sort]);

  const toggle = (id: string) => setSelected((prev) => { const n = new Set(prev); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  async function bulk(changes: CaseChanges) {
    setBulkBusy(true); setBulkMsg(null);
    try {
      const out: BulkResult = await bulkUpdateCases([...selected], changes);
      const failures = out.results.filter((r) => !r.ok).map((r) => `${cases.find((c) => c.case_id === r.case_id)?.title ?? r.case_id}: ${r.error}`);
      setBulkMsg({ ok: out.failed === 0, text: t("lifecycle.bulk_result", { ok: out.updated, failed: out.failed }), failures });
      setBulkClosing(false); setBulkReason("");
      refresh();
    } catch (err) {
      setBulkMsg({ ok: false, text: err instanceof Error ? err.message : "Bulk update failed." });
    } finally {
      setBulkBusy(false);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const created = await createCase({ title, fir_number: firNumber, jurisdiction, is_sensitive: isSensitive, sensitivity_reason: isSensitive ? sensitivityReason : undefined });
      setTitle(""); setFirNumber(""); setJurisdiction(""); setIsSensitive(false); setSensitivityReason("");
      setShowForm(false);
      if (searchParams.has("new")) setSearchParams({}, { replace: true });
      navigate(`/cases/${encodeURIComponent(created.case_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create case.");
    } finally {
      setBusy(false);
    }
  }

  const open   = cases.filter((c) => c.status === "open");
  const review = cases.filter((c) => c.status === "under_review");
  const closed = cases.filter((c) => c.status === "closed");

  return (
    <main>
      <PageHeader eyebrow={t("cases.eyebrow")} title={t("cases.title")} actions={
        <button onClick={() => setShowForm((v) => !v)}>
          {showForm ? `✕ ${t("common.cancel")}` : `+ ${t("cases.new_case")}`}
        </button>
      }>
        Manage active investigations. Sensitive cases require justification to access and log every view to the audit trail.
      </PageHeader>

      {/* New case form */}
      {showForm && (
        <div className="card" style={{ marginBottom: 18 }}>
          <span className="section-label">Create new case</span>
          <form onSubmit={submit}>
            <div className="form-row">
              <label>
                {t("cases.case_title")} *
                <input required value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Trafficking Ring — Central District" />
              </label>
              <label>
                {t("cases.fir_number")} *
                <input required value={firNumber} onChange={(e) => setFirNumber(e.target.value)} placeholder="FIR-2026-XXX" />
              </label>
            </div>
            <label>
              {t("cases.jurisdiction")} *
              <input required value={jurisdiction} readOnly={locked} aria-readonly={locked} onChange={(e) => setJurisdiction(e.target.value)} placeholder={t("ux.jur_ph")} />
              {locked && <span className="hint">{t("ux.jur_locked")}</span>}
            </label>
            <label className="checkbox-row">
              <input type="checkbox" checked={isSensitive} onChange={(e) => setIsSensitive(e.target.checked)} />
              {t("cases.sensitive")}
            </label>
            {isSensitive && (
              <label>
                {t("cases.sensitivity_reason")}
                <input value={sensitivityReason} onChange={(e) => setSensitivityReason(e.target.value)} placeholder="e.g. minor victim, witness protection" />
              </label>
            )}
            <div className="page-actions" style={{ marginTop: 4 }}>
              <button disabled={busy}>{busy ? t("common.loading") : t("cases.create")}</button>
              <button type="button" className="secondary" onClick={() => setShowForm(false)}>{t("common.cancel")}</button>
            </div>
          </form>
          {error && <p className="error" style={{ marginTop: 10 }}>{error}</p>}
        </div>
      )}

      <div className="card sticky-filter" style={{ marginBottom: 14 }}>
        <div className="filter-chips" style={{ marginTop: 0 }}>
          {(["all", "mine", "unassigned", "overdue"] as const).map((v) => (
            <button key={v} type="button" className={`chip ${view === v ? "chip-active" : ""}`} aria-pressed={view === v} onClick={() => setView(v)}>{t(`lifecycle.filter_${v}` as "lifecycle.filter_all")}</button>
          ))}
          <select aria-label={t("lifecycle.priority")} value={priorityFilter} onChange={(e) => setPriorityFilter(e.target.value)} style={{ width: "auto" }}>
            <option value="">{t("lifecycle.priority_any")}</option>
            {(["urgent", "high", "normal", "low"] as const).map((p) => <option key={p} value={p}>{t(`lifecycle.priority_${p}` as "lifecycle.priority_low")}</option>)}
          </select>
          <select aria-label={t("lifecycle.sort_label")} value={sort} onChange={(e) => setSort(e.target.value)} style={{ width: "auto" }}>
            {(["opened", "due", "priority", "updated"] as const).map((k) => <option key={k} value={k}>{t(`lifecycle.sort_${k}` as "lifecycle.sort_opened")}</option>)}
          </select>
        </div>
      </div>

      {canBulk && selected.size > 0 && (
        <div className="card bulk-bar" role="region" aria-label={t("lifecycle.bulk_selected", { n: selected.size })}>
          <strong>{t("lifecycle.bulk_selected", { n: selected.size })}</strong>
          <select aria-label={t("lifecycle.bulk_priority")} defaultValue="" onChange={(e) => { if (e.target.value) void bulk({ priority: e.target.value }); e.target.value = ""; }} disabled={bulkBusy}>
            <option value="">{t("lifecycle.bulk_priority")}</option>
            {(user?.role === "supervisor" ? ["urgent", "high", "normal", "low"] : ["high", "normal", "low"]).map((p) => <option key={p} value={p}>{t(`lifecycle.priority_${p}` as "lifecycle.priority_low")}</option>)}
          </select>
          <button type="button" className="secondary" disabled={bulkBusy} onClick={() => void bulk({ status: "under_review" })}>{t("lifecycle.bulk_review")}</button>
          {user?.role === "investigator" && <button type="button" className="secondary" disabled={bulkBusy} onClick={() => void bulk({ assigned_to: user.employee_id })}>{t("lifecycle.bulk_claim")}</button>}
          {user?.role === "supervisor" && (bulkClosing
            ? <><input aria-label={t("lifecycle.reason")} placeholder={t("lifecycle.reason")} value={bulkReason} onChange={(e) => setBulkReason(e.target.value)} maxLength={500} />
                <button type="button" disabled={bulkBusy || bulkReason.trim().length < 3} onClick={() => void bulk({ status: "closed", reason: bulkReason.trim() })}>{t("lifecycle.bulk_apply")}</button></>
            : <button type="button" className="secondary" disabled={bulkBusy} onClick={() => setBulkClosing(true)}>{t("lifecycle.bulk_close")}</button>)}
          <button type="button" className="link-btn" onClick={() => setSelected(new Set())}>{t("lifecycle.bulk_clear")}</button>
        </div>
      )}
      {bulkMsg && (
        <div role={bulkMsg.ok ? "status" : "alert"} className={bulkMsg.ok ? "hint" : "error"} style={{ marginBottom: 12 }}>
          <p>{bulkMsg.text}</p>
          {bulkMsg.failures?.length ? <ul>{bulkMsg.failures.map((f) => <li key={f}>{f}</li>)}</ul> : null}
        </div>
      )}

      {error && !showForm && <div className="panel-error" role="alert" style={{ marginBottom: 16 }}><span>{error}</span><button type="button" onClick={refresh}>Try again</button></div>}
      {loading && <div className="card" style={{ marginBottom: 16 }}><Skeleton rows={4} /></div>}

      {[
        { label: t("cases.open"), items: open,   status: "open" },
        { label: "Under Review", items: review, status: "under_review" },
        { label: t("cases.closed"), items: closed, status: "closed" },
      ].filter((g) => g.items.length > 0).map((group) => (
        <div key={group.status} style={{ marginBottom: 22 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
            <span className={`status-pill status-${group.status}`}>{group.label}</span>
            <span className="hint">{group.items.length} case{group.items.length === 1 ? "" : "s"}</span>
          </div>
          <div className="case-list">
            {group.items.map((c) => {
              const due = dueState({ due_date: c.due_date ?? null, status: c.status }, localToday());
              return (
                <div key={c.case_id} className="case-row-wrap">
                  {canBulk && <input type="checkbox" className="case-select" aria-label={t("lifecycle.select_case", { title: c.title })} checked={selected.has(c.case_id)} onChange={() => toggle(c.case_id)} />}
                  <Link to={`/cases/${c.case_id}`} className="case-row">
                    <div className="case-row-info">
                      <span className="case-row-title">{c.title}</span>
                      <span className="case-row-meta">
                        {c.fir_number} · {c.jurisdiction} · {new Date(c.opened_at).toLocaleDateString("en-IN")}
                        {c.assigned_to ? ` · ${t("lifecycle.assigned_to_name", { name: c.assigned_to })}` : ""}
                      </span>
                    </div>
                    <div style={{ display: "flex", gap: 6, alignItems: "center", flexShrink: 0, flexWrap: "wrap", justifyContent: "flex-end" }}>
                      {c.priority && c.priority !== "normal" && <span className={`prio-pill prio-${c.priority}`}>{t(`lifecycle.priority_${c.priority}` as "lifecycle.priority_low")}</span>}
                      {due.kind === "overdue" && <span className="due-pill due-overdue">{t("lifecycle.due_overdue", { n: Math.abs(due.days) })}</span>}
                      {(due.kind === "today" || due.kind === "soon") && <span className="due-pill due-soon">{due.kind === "today" ? t("lifecycle.due_today") : t("lifecycle.due_soon", { n: due.days })}</span>}
                      {c.is_sensitive && <span className="sensitive-tag">sensitive</span>}
                      {c.category && <span className="source-chip">{c.category}</span>}
                    </div>
                  </Link>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      {!loading && !cases.length && (
        <div className="card" style={{ textAlign: "center", padding: "48px 20px" }}>
          <p style={{ fontSize: "1.05rem", fontWeight: 700, marginBottom: 8 }}>{t("cases.no_cases")}</p>
          <p className="hint" style={{ marginBottom: 16 }}>Create your first investigation case to start pinning entities and building evidence.</p>
          <button onClick={() => setShowForm(true)}>+ Create first case</button>
        </div>
      )}
    </main>
  );
}
