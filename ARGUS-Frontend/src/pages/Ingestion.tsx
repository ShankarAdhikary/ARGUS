import { ChangeEvent, FormEvent, useCallback, useEffect, useState } from "react";
import PageHeader from "../components/PageHeader";
import VoiceFir from "../components/VoiceFir";
import { ApiError, getJob, health, importCaseCsv, ingestDataset, ingestText, ocrCaseScan, reviewFirFields, resolveCheck, resolveDecision } from "../lib/api";
import type { FirReviewedLine } from "../lib/api";
import type { ResolveCandidate } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { ApiRecord } from "../types";
import { useT } from "../i18n";

export default function Ingestion() {
  const t = useT();
  const { user } = useAuth();
  // Scans can be reviewed by case investigators. Shared-index batch writes need state-level scope.
  const canIngest = user?.role !== "analyst";
  const canBatchIngest = Boolean(user && ["admin", "supervisor"].includes(user.role) && ["National", "State HQ"].includes(user.jurisdiction));
  const [status, setStatus] = useState<{ status: string; dependencies: Record<string, boolean> } | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [caseId, setCaseId] = useState("");
  const [caseJustification, setCaseJustification] = useState("");
  const [scanFile, setScanFile] = useState<File | null>(null);
  const [scanLanguage, setScanLanguage] = useState("eng+hin+ben");
  const [reviewLines, setReviewLines] = useState<FirReviewedLine[]>([]);
  const [reviewConfirmed, setReviewConfirmed] = useState(false);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvKind, setCsvKind] = useState<"cdr" | "bank">("cdr");
  const [sourceId, setSourceId] = useState("");
  const [text, setText] = useState("");
  const [jobId, setJobId] = useState("");
  const [resolveName, setResolveName] = useState("");
  const [candidates, setCandidates] = useState<ResolveCandidate[] | null>(null);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const [result, setResult] = useState<ApiRecord | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const checkHealth = useCallback(async () => {
    try {
      setStatus(await health());
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => { void checkHealth(); }, [checkHealth]);

  async function run(action: () => Promise<ApiRecord>) {
    setBusy(true);
    setError("");
    try {
      const data = await action();
      setResult(data);
      if (Array.isArray(data.lines) && typeof data.source_file_id === "string") {
        setReviewLines((data.lines as Array<{ page: number; line: number; text: string }>).map((line) =>
          ({ page: line.page, line: line.line, text: line.text, field: null })));
        setReviewConfirmed(false);
      }
      const returnedJob = data.job_id;
      if (typeof returnedJob === "string") setJobId(returnedJob);
    } catch (err) {
      const rows = err instanceof ApiError && Array.isArray(err.detail?.errors) ? err.detail.errors as Array<{ line: number; error: string }> : [];
      setError(`${err instanceof Error ? err.message : "Request failed"}${rows.length ? ` ${rows.map((r) => `Row ${r.line}: ${r.error}`).join("; ")}` : ""}`);
    } finally {
      setBusy(false);
    }
  }

  function uploadDataset(event: FormEvent) {
    event.preventDefault();
    if (!file) { setError("Choose a FIR or CDR JSON file first."); return; }
    void run(() => ingestDataset(file, caseId || undefined, caseJustification || undefined));
  }

  function extractText(event: FormEvent) {
    event.preventDefault();
    void run(() => ingestText(sourceId, text));
  }

  function updateReview(index: number, patch: Partial<FirReviewedLine>) {
    setReviewLines((current) => current.map((line, i) => i === index ? { ...line, ...patch } : line));
  }

  function submitReview(event: FormEvent) {
    event.preventDefault();
    if (!reviewConfirmed || !result || typeof result.source_file_id !== "string" || typeof result.file_sha256 !== "string") return;
    void run(() => reviewFirFields(caseId, result.source_file_id as string, result.file_sha256 as string, reviewLines, caseJustification || undefined));
  }

  async function checkResolve(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      setCandidates(await resolveCheck(resolveName));
      setDecided({});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    }
  }

  async function decide(candidate: ResolveCandidate, decision: "confirm_merge" | "reject") {
    setError("");
    try {
      const res = await resolveDecision(resolveName, candidate.candidate, decision, candidate.similarity);
      setDecided((prev) => ({
        ...prev,
        [candidate.candidate]: decision === "reject" ? "Rejected" : res.graph_linked ? "Confirmed — alias linked in graph" : "Confirmed — recorded (no matching graph node)",
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    }
  }

  return (
    <main>
      <PageHeader eyebrow={t("ingestion.eyebrow")} title={t("ingestion.title")}>
        Upload structured FIR/CDR batches or extract entities from unstructured narrative. Every candidate is confidence-scored before it reaches the graph.
      </PageHeader>

      {!canIngest && (
        <p className="login-notice warn" role="status">
          Analysts can check aliases and job status. Ask an investigator, supervisor or admin to review source material.
        </p>
      )}

      {/* Pipeline status bar */}
      <div className="status-card">
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span className={`dot ${status?.status === "healthy" ? "ok" : "warn"}`} />
          <span style={{ fontWeight: 700, fontSize: "0.875rem" }}>
            Pipeline {status?.status === "healthy" ? "healthy" : "degraded or unreachable"}
          </span>
        </div>
        <div className="dependencies">
          {status
            ? Object.entries(status.dependencies).map(([name, ready]) => (
                <span key={name} className={ready ? "ready" : "down"}>{name}: {ready ? "ready" : "down"}</span>
              ))
            : <span className="down">Start the API with Docker Compose.</span>}
        </div>
      </div>

      <div className="grid">
        <section className="card">
          <span className="section-label">Case attachment</span>
          <label>Case ID<input value={caseId} onChange={(event) => setCaseId(event.target.value)} placeholder="Existing case ID" /></label>
          <label>Access reason for sensitive case (if required)<input value={caseJustification} onChange={(event) => setCaseJustification(event.target.value)} maxLength={1000} /></label>
          <p className="hint">Scans and CSV statements are attached to an accessible case. Review OCR against the original scan before using it.</p>
        </section>
        <section className="card">
          <span className="section-label">Offline OCR</span>
          <h2>Read a scanned FIR</h2>
          <form onSubmit={(event) => { event.preventDefault(); if (scanFile && caseId) void run(() => ocrCaseScan(scanFile, caseId, scanLanguage, caseJustification || undefined)); }}>
            <fieldset disabled={!canIngest || busy} className="bare-fieldset">
              <input aria-label="FIR scan" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" onChange={(event) => setScanFile(event.target.files?.[0] ?? null)} />
              <label>OCR language<select value={scanLanguage} onChange={(event) => setScanLanguage(event.target.value)}>
                <option value="eng+hin+ben">English, Hindi and Bangla</option><option value="eng">English</option><option value="hin">Hindi</option><option value="ben">Bangla</option>
              </select></label>
              <button disabled={!scanFile || !caseId || busy}>Extract for review</button>
            </fieldset>
          </form>
        </section>
        <section className="card">
          <span className="section-label">Statement import</span>
          <h2>Import CDR or bank CSV</h2>
          <form onSubmit={(event) => { event.preventDefault(); if (csvFile && caseId) void run(() => importCaseCsv(csvFile, caseId, csvKind, caseJustification || undefined)); }}>
            <fieldset disabled={!canBatchIngest || busy} className="bare-fieldset">
              <input aria-label="CDR or bank CSV" type="file" accept=".csv,text/csv" onChange={(event) => setCsvFile(event.target.files?.[0] ?? null)} />
              <label>Format<select value={csvKind} onChange={(event) => setCsvKind(event.target.value as "cdr" | "bank")}><option value="cdr">Call detail records</option><option value="bank">Bank transactions</option></select></label>
              <button disabled={!csvFile || !caseId || busy}>Validate and queue</button>
            </fieldset>
          </form>
          <p className="hint">State HQ or National supervisor/admin only. Up to 10,000 rows; invalid rows reject the whole file.</p>
        </section>
        {/* Structured data */}
        <section className="card">
          <span className="section-label">01 · Structured data</span>
          <h2>Queue FIR or CDR JSON</h2>
          <form onSubmit={uploadDataset}><fieldset disabled={!canBatchIngest || busy} className="bare-fieldset">
            <input
              aria-label="FIR or CDR JSON file"
              type="file"
              accept="application/json,.json"
              onChange={(event: ChangeEvent<HTMLInputElement>) => setFile(event.target.files?.[0] ?? null)}
            />
            <button disabled={busy || !file}>Queue dataset</button>
          </fieldset></form>
          <p className="hint">Upload a JSON array (100 MB default limit). Include FIR, CDR, financial or surveillance in the filename. State HQ or National supervisor/admin only.</p>
        </section>

        {/* Zero-shot extraction */}
        <section className="card">
          <span className="section-label">02 · Zero-shot extraction</span>
          <h2>Extract messy narrative</h2>
          {canIngest && <VoiceFir onUseTranscript={(t) => setText(t)} />}
          <form onSubmit={extractText}><fieldset disabled={!canBatchIngest || busy} className="bare-fieldset">
            <label>Source ID<input value={sourceId} onChange={(event) => setSourceId(event.target.value)} required /></label>
            <label>Investigative text<textarea rows={4} value={text} onChange={(event) => setText(event.target.value)} required /></label>
            <button disabled={busy}>Extract candidates</button>
          </fieldset></form>
          <p className="hint" style={{ marginTop: 8 }}>Uses Groq when configured; otherwise deterministic regex fallback.</p>
        </section>

        {/* Entity resolution */}
        <section className="card">
          <span className="section-label">03 · Entity resolution check</span>
          <h2>Fuzzy alias match</h2>
          <form onSubmit={checkResolve}>
            <label>Candidate name<input value={resolveName} onChange={(event) => setResolveName(event.target.value)} required /></label>
            <button disabled={busy}>Check for aliases</button>
          </form>
          {candidates && (
            <div style={{ marginTop: 12 }}>
              {candidates.length === 0 && <p className="hint">No similar identities found.</p>}
              {candidates.map((c) => (
                <div className="candidate-row" key={c.candidate}>
                  <span className="candidate-name">{c.candidate}</span>
                  <span className="hint">{Math.round(c.similarity * 100)}%{c.suggested === "merge" ? " · likely same person" : ""}</span>
                  {decided[c.candidate]
                    ? <span className="hint">{decided[c.candidate]}</span>
                    : <>
                        <button type="button" onClick={() => void decide(c, "confirm_merge")}>Confirm same person</button>
                        <button type="button" className="secondary" onClick={() => void decide(c, "reject")}>Not a match</button>
                      </>}
                </div>
              ))}
            </div>
          )}
          <p className="hint" style={{ marginTop: 8 }}>Identities are never merged automatically — an analyst must confirm each link. Confirmed links are reversible aliases.</p>
        </section>

        {/* Job status */}
        <section className="card">
          <span className="section-label">04 · Pipeline status</span>
          <h2>Check a queued job</h2>
          <form onSubmit={(event) => { event.preventDefault(); if (jobId) void run(() => getJob(jobId)); }}>
            <label>Job ID<input placeholder="Created after queueing" value={jobId} onChange={(event) => setJobId(event.target.value)} /></label>
            <button disabled={busy || !jobId}>Check status</button>
          </form>
        </section>
      </div>

      {error && <p className="error" role="alert" style={{ marginTop: 14 }}>{error}</p>}
      {result && (
        <section className="result" style={{ marginTop: 16 }}>
          <h3>Pipeline response</h3>
          {Array.isArray(result.lines) ? <form onSubmit={submitReview}>
            <p className="hint">Compare every OCR line with the scan. Correct its text and choose a field only when the line contains that field. Suggestions are unverified.</p>
            <ol>{(result.lines as Array<{ page: number; line: number; text: string; confidence: number }>).map((line, index) => {
              const suggestion = (result.field_suggestions as Array<{ field: string | null; score: number }> | undefined)?.[index];
              return <li key={`${line.page}-${line.line}`} style={{ marginBottom: 12 }}>
                <span>Page {line.page}, line {line.line} · OCR confidence {Math.round(line.confidence * 100)}%</span>
                {suggestion?.field && <span className="hint"> · Unverified model suggestion: {suggestion.field.replace("_", " ")}</span>}
                <label>Corrected text<input value={reviewLines[index]?.text ?? ""} onChange={(event) => updateReview(index, { text: event.target.value })} maxLength={500} required /></label>
                <label>Verified field<select value={reviewLines[index]?.field ?? ""} onChange={(event) => updateReview(index, { field: event.target.value || null })}>
                  <option value="">Other / no target field</option><option value="police_station">Police station</option>
                  <option value="year">Year</option><option value="statutes">Statutes</option><option value="complainant">Complainant</option>
                </select></label>
              </li>;
            })}</ol>
            <label><input type="checkbox" checked={reviewConfirmed} onChange={(event) => setReviewConfirmed(event.target.checked)} /> I checked every line against the scan</label>
            <button disabled={!canIngest || busy || !reviewConfirmed || reviewLines.some((line) => !line.text.trim())}>Save review and evaluate model update</button>
          </form> : <pre>{JSON.stringify(result, null, 2)}</pre>}
        </section>
      )}
    </main>
  );
}
