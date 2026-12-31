import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import ConfidencePill from "../components/ConfidencePill";
import { exportReport, getCase, listPatterns, logAudit, reportExports, verifyReport } from "../lib/api";
import type { ReportExportRecord, ReportFormat, ReportTemplate, ReportVerification } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { CaseDetail, PatternRecord } from "../types";
import { useT, type TKey } from "../i18n";

const ALL_SECTIONS = ["Summary", "Entity List", "Network Snapshot", "Timeline", "Notes", "Pattern Findings", "Evidence", "Source Citations"];
const TEMPLATE_SECTIONS: Record<ReportTemplate, string[]> = {
  brief: ["Summary", "Entity List", "Pattern Findings"],
  dossier: ALL_SECTIONS,
  custom: [],
};
const secKey = (s: string) => `reports.sec_${s.replace(/ /g, "_")}` as TKey;

export default function ReportBuilder() {
  const t = useT();
  const { id = "" } = useParams();
  const { user } = useAuth();
  const [caseRecord, setCaseRecord] = useState<CaseDetail | null>(null);
  const [patterns, setPatterns] = useState<PatternRecord[]>([]);
  const [template, setTemplate] = useState<ReportTemplate>("dossier");
  const [custom, setCustom] = useState<string[]>(["Summary", "Entity List", "Notes", "Pattern Findings"]);
  const sections = template === "custom" ? ALL_SECTIONS.filter((s) => custom.includes(s)) : TEMPLATE_SECTIONS[template];
  const [done, setDone] = useState<{ exportId: string | null; sha256: string | null } | null>(null);
  const [history, setHistory] = useState<ReportExportRecord[]>([]);
  const [verifyFile, setVerifyFile] = useState<File | null>(null);
  const [verdict, setVerdict] = useState<{ ok: boolean; text: string } | null>(null);
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [justification, setJustification] = useState("");
  const [busy, setBusy] = useState(false);
  const [format, setFormat] = useState<ReportFormat>("pdf");
  // Same rule as the export: only patterns that involve entities pinned to this case.
  const casePatterns = patterns.filter((p) => caseRecord?.entities.some((e) => p.entities.includes(e.entity_value)));
  const [status, setStatus] = useState("");

  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    // A sensitive case is refused with 428 until a justification is supplied.
    // The workspace records one in sessionStorage when the analyst proceeds;
    // reuse it here so the report screen does not dead-end on "Loading".
    const stored = sessionStorage.getItem(`justification:${id}`) ?? undefined;
    getCase(id, stored)
      .then(setCaseRecord)
      .catch((err: unknown) => {
        const message = err instanceof Error ? err.message : "Could not load case.";
        setLoadError(
          message.toLowerCase().includes("justif")
            ? "This case is access-restricted. Open it from the case workspace and state your justification first."
            : message
        );
      });
    listPatterns().then(setPatterns).catch((err: unknown) => {
      setLoadError(err instanceof Error ? err.message : "Could not load live patterns.");
    });
  }, [id]);

  function toggleSection(s: string) {
    setCustom((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  }

  const loadHistory = () => { reportExports(id, sessionStorage.getItem(`justification:${id}`) ?? undefined).then(setHistory).catch(() => setHistory([])); };
  useEffect(() => { if (caseRecord) loadHistory(); }, [caseRecord?.case_id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function doVerify() {
    if (!verifyFile) return;
    setVerdict(null);
    try {
      const r: ReportVerification = await verifyReport(verifyFile);
      if (!r.match) setVerdict({ ok: false, text: t("reports.verify_nomatch") });
      else if (!r.signature_valid) setVerdict({ ok: false, text: t("reports.verify_badsig") });
      else setVerdict({ ok: true, text: t("reports.verify_match", { by: r.exported_by ?? "", when: new Date(r.exported_at ?? "").toLocaleString(), fir: r.fir_number ?? "", template: r.template ?? "", format: (r.format ?? "").toUpperCase(), id: r.export_id ?? "" }) });
    } catch (e) {
      setVerdict({ ok: false, text: t("reports.verify_err", { error: e instanceof Error ? e.message : "" }) });
    }
  }

  async function doExport() {
    if (!caseRecord || !user) return;
    if (caseRecord.is_sensitive && !justification.trim()) {
      setStatus("Justification is required to export a sensitive case.");
      return;
    }
    setBusy(true);
    try {
      const result = await exportReport(caseRecord, template, sections, justification || undefined, format);
      setDone({ exportId: result.exportId, sha256: result.sha256 });
      loadHistory();
      logAudit("export_report", caseRecord.title, user, justification || undefined);
      const url = URL.createObjectURL(result.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = format === "docx" ? `argus-report-${caseRecord.case_id}.docx` : `${caseRecord.fir_number}-report.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      setStatus(t("reports.exported"));
    } finally {
      setBusy(false);
    }
  }

  if (loadError) {
    return (
      <main>
        <p className="error">{loadError}</p>
        <Link className="btn-link" to={`/cases/${id}`}>Open case workspace →</Link>
      </main>
    );
  }
  if (!caseRecord) return <main><p className="hint">Loading…</p></main>;

  return (
    <main>
      <PageHeader eyebrow={caseRecord.fir_number} title={`${t("report.title")} — ${caseRecord.title}`}>
        Every AI-derived claim is confidence-tagged and cited. This is an investigative aid, not a final determination.
      </PageHeader>

      <div className="wizard-steps">
        {[1, 2, 3].map((n) => (
          <div key={n} className={`wizard-step ${step === n ? "wizard-step-active" : ""}`}>{n}. {n === 1 ? t("reports.step_template") : n === 2 ? t("reports.step_sections") : t("reports.step_export")}</div>
        ))}
      </div>

      {step === 1 && (
        <section className="card">
          <p className="section-label">{t("reports.choose_template")}</p>
          <p>{caseRecord.title} ({caseRecord.entities.length} pinned entities, {caseRecord.notes.length} notes)</p>
          <div className="template-grid" role="radiogroup" aria-label={t("reports.choose_template")}>
            {(["brief", "dossier", "custom"] as const).map((k) => (
              <label key={k} className={`template-card ${template === k ? "template-active" : ""}`}>
                <input type="radio" name="report-template" value={k} checked={template === k} onChange={() => setTemplate(k)} />
                <strong>{t(`reports.tpl_${k}` as TKey)}</strong>
                <span className="hint">{t(`reports.tpl_${k}_desc` as TKey)}</span>
              </label>
            ))}
          </div>
          <button onClick={() => setStep(2)}>{t("reports.next_sections")}</button>
        </section>
      )}

      {step === 2 && (
        <section className="card">
          <p className="section-label">{template === "custom" ? t("reports.sections_pick") : t("reports.sections_fixed")}</p>
          {ALL_SECTIONS.map((s) => (
            <label key={s} className="checkbox-row">
              <input type="checkbox" checked={sections.includes(s)} disabled={template !== "custom"} onChange={() => toggleSection(s)} />
              {t(secKey(s))}
            </label>
          ))}
          {sections.includes("Network Snapshot") && <p className="hint">{t("reports.snapshot_note")}</p>}
          <div className="page-actions" style={{ marginTop: 16 }}>
            <button className="secondary" onClick={() => setStep(1)}>{t("reports.back")}</button>
            <button onClick={() => setStep(3)} disabled={!sections.length}>{t("reports.next_export")}</button>
          </div>
        </section>
      )}

      {step === 3 && (
        <section className="card">
          <p className="section-label">Preview</p>
          {sections.includes("Summary") && <div className="report-section"><h3>{t("reports.sec_Summary")}</h3><p className="hint">{caseRecord.fir_number} · {caseRecord.jurisdiction} · {caseRecord.status.replace("_", " ")}{caseRecord.assigned_to ? ` · ${caseRecord.assigned_to}` : ""}</p></div>}
          {sections.includes("Entity List") && (
            <div className="report-section">
              <h3>Entity list</h3>
              <ul>{caseRecord.entities.map((e) => <li key={e.entity_value}>{e.entity_value} <span className="source-chip">{e.entity_type}</span></li>)}</ul>
            </div>
          )}
          {sections.includes("Notes") && (
            <div className="report-section">
              <h3>Notes</h3>
              <ul>{caseRecord.notes.map((n) => <li key={n.note_id}>{n.content} — <em>{n.author}</em></li>)}</ul>
            </div>
          )}
          {sections.includes("Pattern Findings") && (
            <div className="report-section">
              <h3>Pattern findings</h3>
              {casePatterns.length
                ? <ul>{casePatterns.map((p) => <li key={p.pattern_id}>{p.description} <ConfidencePill confidence={p.confidence} /> <span className="hint">AI-derived lead — verify before use</span></li>)}</ul>
                : <p className="hint">No detected patterns involve this case's pinned entities.</p>}
            </div>
          )}
          {sections.includes("Source Citations") && (
            <div className="report-section">
              <h3>Source citations</h3>
              <ul>{caseRecord.entities.map((e) => <li key={e.entity_value}><span className="source-chip">{caseRecord.fir_number}</span> {e.entity_value}</li>)}</ul>
            </div>
          )}

          {caseRecord.is_sensitive && (
            <label style={{ display: "block", marginTop: 18 }}>
              {t("reports.justification")}
              <input value={justification} onChange={(e) => setJustification(e.target.value)} />
            </label>
          )}

          <fieldset className="format-picker">
            <legend>{t("reports.format")}</legend>
            {(["pdf", "docx"] as const).map((f) => (
              <label key={f} className="checkbox-row">
                <input type="radio" name="report-format" value={f} checked={format === f} onChange={() => setFormat(f)} />
                {f === "pdf" ? t("reports.fmt_pdf") : t("reports.fmt_docx")}
              </label>
            ))}
          </fieldset>

          <div className="page-actions" style={{ marginTop: 16 }}>
            <button className="secondary" onClick={() => setStep(2)}>{t("reports.back")}</button>
            <button onClick={doExport} disabled={busy}>{busy ? t("reports.exporting") : t("reports.export", { fmt: format.toUpperCase() })}</button>
          </div>
          {status && <p className="hint" role="status">{status}</p>}
          {done?.exportId && (
            <div className="card" style={{ marginTop: 12 }} role="status">
              <p><strong>{t("reports.export_id")}:</strong> <code>{done.exportId}</code></p>
              <p><strong>{t("reports.sha")}:</strong> <code style={{ wordBreak: "break-all" }}>{done.sha256}</code></p>
              <p className="hint">{t("reports.keep_unchanged")}</p>
              <Link to={`/cases/${id}`} className="btn-link" style={{ marginTop: 12 }}>Return to case workspace →</Link>
            </div>
          )}
        </section>
      )}

      <section className="grid-2" style={{ marginTop: 18 }}>
        <div className="card">
          <p className="section-label">{t("reports.history")}</p>
          {!history.length && <p className="hint">{t("reports.history_none")}</p>}
          <ul className="timeline-list">
            {history.map((h) => <li key={h.export_id}><span>{t("reports.history_row", { template: h.template, format: h.format.toUpperCase(), by: h.exported_by, when: new Date(h.exported_at).toLocaleString() })}</span><code className="hint" style={{ wordBreak: "break-all" }}>{h.sha256.slice(0, 24)}…</code></li>)}
          </ul>
        </div>
        <div className="card">
          <p className="section-label">{t("reports.verify_title")}</p>
          <p className="hint">{t("reports.verify_hint")}</p>
          <input type="file" aria-label={t("reports.verify_pick")} accept=".pdf,.docx" onChange={(e) => { setVerifyFile(e.target.files?.[0] ?? null); setVerdict(null); }} />
          <button type="button" disabled={!verifyFile} onClick={() => void doVerify()} style={{ marginTop: 8 }}>{t("reports.verify_go")}</button>
          {verdict && <p className={verdict.ok ? "success-msg" : "error"} role={verdict.ok ? "status" : "alert"}>{verdict.text}</p>}
        </div>
      </section>
    </main>
  );
}
