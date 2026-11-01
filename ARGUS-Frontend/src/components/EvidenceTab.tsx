import { ChangeEvent, Fragment, useState } from "react";
import { evidenceCustody, evidenceLedger, ingestDataset, verifyEvidence } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import type { EvidenceCustody, EvidenceVerification, LedgerEntry } from "../types";
import ErrorBoundary from "./ErrorBoundary";
import Skeleton from "./Skeleton";
import { useT } from "../i18n";

type Result = { state: "checking" } | { state: "done"; v: EvidenceVerification } | { state: "error"; message: string };
type Custody = { state: "loading" } | { state: "done"; c: EvidenceCustody } | { state: "error"; message: string };

function Badge({ entry, result }: { entry: LedgerEntry; result?: Result }) {
  const t = useT();
  if (result?.state === "checking") return <span className="tier-pill">{t("custody.checking")}</span>;
  if (result?.state === "error") return <span className="tier-pill tier-medium" title={result.message}>{t("custody.could_not")}</span>;
  if (result?.state === "done") {
    return result.v.intact
      ? <span className="wsrs-badge wsrs-low" title={result.v.delta_message}>{t("custody.verified_badge")}</span>
      : <span className="wsrs-badge wsrs-high" title={result.v.delta_message}>{t("custody.tampered_badge")}</span>;
  }
  return entry.row_ok === false
    ? <span className="wsrs-badge wsrs-high">{t("custody.ledger_altered")}</span>
    : <span className="tier-pill">{t("custody.unverified")}</span>;
}

function CustodyTimeline({ c }: { c: EvidenceCustody }) {
  const t = useT();
  const p = c.position;
  return (
    <div className="custody-box">
      <p className="hint">
        {t("custody.position")}: {p.seq ? t("custody.position_seq", { seq: p.seq }) : ""} · {p.previous_file ? t("custody.position_prev", { file: p.previous_file }) : t("custody.position_prev_none")}
        {p.next_file ? ` · ${t("custody.position_next", { file: p.next_file })}` : ""}
      </p>
      <p className={p.link_to_previous_ok ? "hint" : "error"} role={p.link_to_previous_ok ? undefined : "alert"}>{p.link_to_previous_ok ? t("custody.position_link_ok") : t("custody.position_link_bad")}</p>
      <p className="hint">{c.last_verified
        ? t("custody.last_verified", { when: new Date(c.last_verified.at).toLocaleString(), by: c.last_verified.by, result: c.last_verified.detail.intact ? t("custody.intact") : t("custody.failed") })
        : t("custody.never_verified")}</p>
      <ol className="timeline-list">
        {c.events.map((e, i) => (
          <li key={i}>
            <time dateTime={e.at} className="hint">{new Date(e.at).toLocaleString()}</time>
            <span>
              {e.kind === "uploaded" && <>{t("custody.ev_uploaded", { by: e.by })} <code title={String(e.detail.sha256)}>{t("custody.hash_line", { hash: String(e.detail.sha256).slice(0, 16) + "…" })}</code>{e.detail.size_bytes ? ` · ${t("custody.size_line", { n: Number(e.detail.size_bytes) })}` : ""}</>}
              {e.kind === "verified" && (e.detail.intact ? t("custody.ev_verified_ok", { by: e.by }) : <strong className="error">{t("custody.ev_verified_bad", { by: e.by })}</strong>)}
              {e.kind === "included_in_report" && t("custody.ev_report", { template: String(e.detail.template), format: String(e.detail.format).toUpperCase(), by: e.by })}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Inner({ caseId, justification }: { caseId: string; justification?: string }) {
  const t = useT();
  const ledger = useAsync(() => evidenceLedger(caseId, justification));
  const [results, setResults] = useState<Record<string, Result>>({});
  const [custody, setCustody] = useState<Record<string, Custody>>({});
  const [openId, setOpenId] = useState<string | null>(null);
  const [uploadMsg, setUploadMsg] = useState("");

  async function loadCustody(entry: LedgerEntry) {
    setCustody((c) => ({ ...c, [entry.ledger_id]: { state: "loading" } }));
    try {
      const full = await evidenceCustody(caseId, entry.file_id, justification);
      setCustody((c) => ({ ...c, [entry.ledger_id]: { state: "done", c: full } }));
    } catch (err) {
      setCustody((c) => ({ ...c, [entry.ledger_id]: { state: "error", message: err instanceof Error ? err.message : "Could not load custody" } }));
    }
  }
  async function toggle(entry: LedgerEntry) {
    if (openId === entry.ledger_id) { setOpenId(null); return; }
    setOpenId(entry.ledger_id);
    await loadCustody(entry);
  }

  async function verify(entry: LedgerEntry) {
    setResults((r) => ({ ...r, [entry.ledger_id]: { state: "checking" } }));
    try {
      const v = await verifyEvidence(entry.file_id, justification);
      setResults((r) => ({ ...r, [entry.ledger_id]: { state: "done", v } }));
      if (openId === entry.ledger_id) void loadCustody(entry);                     // the new verification is part of the custody
    } catch (err) {
      setResults((r) => ({ ...r, [entry.ledger_id]: { state: "error", message: err instanceof Error ? err.message : "Verification failed" } }));
    }
  }
  async function verifyAll() { for (const e of ledger.data?.entries ?? []) await verify(e); }

  async function upload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadMsg(t("custody.uploading", { name: file.name }));
    try {
      const res = await ingestDataset(file, caseId, justification);
      setUploadMsg(res.status === "duplicate" ? t("custody.duplicate") : t("custody.recorded", { name: file.name }));
      ledger.reload();
    } catch (err) {
      setUploadMsg(err instanceof Error ? err.message : "Upload failed");
    }
    e.target.value = "";
  }

  if (ledger.loading && !ledger.data) return <section className="card"><Skeleton rows={4} /></section>;
  if (ledger.error) {
    return (
      <div className="panel-error" role="alert">
        <span>{ledger.error}</span>
        <button type="button" className="link-btn" onClick={ledger.reload}>{t("common.retry")}</button>
      </div>
    );
  }
  const data = ledger.data!;
  return (
    <section className="card">
      <div className="card-title">
        <h2 className="card-heading">{t("custody.title")}</h2>
        <span className={`wsrs-badge ${data.chain.valid ? "wsrs-low" : "wsrs-high"}`}>
          {data.chain.valid ? t("custody.chain_ok", { n: data.chain.checked }) : t("custody.chain_broken")}
        </span>
      </div>
      {!data.chain.valid && data.chain.first_break && (
        <p className="panel-error" role="alert">{data.chain.first_break.reason} ({data.chain.first_break.ledger_id})</p>
      )}
      <div className="page-actions" style={{ marginBottom: 12 }}>
        <label className="secondary btn-link" style={{ cursor: "pointer" }}>
          {t("custody.attach")}
          <input type="file" onChange={upload} style={{ display: "none" }} />
        </label>
        <button type="button" className="secondary" onClick={() => void verifyAll()} disabled={!data.entries.length}>{t("custody.verify_all")}</button>
      </div>
      {uploadMsg && <p className="hint" role="status">{uploadMsg}</p>}
      <div className="table-wrap">
        <table className="audit-table">
          <thead><tr><th>{t("custody.col_file")}</th><th>{t("custody.col_hash")}</th><th>{t("custody.col_by")}</th><th>{t("custody.col_when")}</th><th>{t("custody.col_status")}</th><th /></tr></thead>
          <tbody>
            {data.entries.map((e) => {
              const cu = custody[e.ledger_id];
              return (
                <Fragment key={e.ledger_id}>
                  <tr>
                    <td title={e.file_id}>{e.file_name ?? e.file_id}</td>
                    <td><code title={e.file_sha256}>{e.file_sha256.slice(0, 12)}…</code></td>
                    <td>{e.uploaded_by}</td>
                    <td>{new Date(e.uploaded_at).toLocaleString()}</td>
                    <td><Badge entry={e} result={results[e.ledger_id]} /></td>
                    <td className="user-actions">
                      <button type="button" className="link-btn" onClick={() => void verify(e)}>{t("custody.verify")}</button>
                      <button type="button" className="link-btn" aria-expanded={openId === e.ledger_id} onClick={() => void toggle(e)}>{openId === e.ledger_id ? t("custody.hide") : t("custody.custody")}</button>
                    </td>
                  </tr>
                  {openId === e.ledger_id && (
                    <tr><td colSpan={6}>
                      {(!cu || cu.state === "loading") && <p className="hint">{t("custody.loading_custody")}</p>}
                      {cu?.state === "error" && <p className="error" role="alert">{cu.message}</p>}
                      {cu?.state === "done" && cu.c && <CustodyTimeline c={cu.c} />}
                    </td></tr>
                  )}
                </Fragment>
              );
            })}
            {!data.entries.length && <tr><td colSpan={6} className="hint">{t("custody.none")}</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="lead-note">{t("custody.note")}</p>
    </section>
  );
}

export default function EvidenceTab(props: { caseId: string; justification?: string }) {
  return (
    <ErrorBoundary label="the evidence ledger">
      <Inner {...props} />
    </ErrorBoundary>
  );
}
