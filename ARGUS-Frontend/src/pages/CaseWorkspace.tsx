import { FormEvent, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import Skeleton from "../components/Skeleton";
import LeadNotice from "../components/LeadNotice";
import SensitiveBanner from "../components/SensitiveBanner";
import NetworkGraph from "../components/NetworkGraph";
import EvidenceTab from "../components/EvidenceTab";
import QrCode from "../components/QrCode";
import CaseMergePanel from "../components/CaseMergePanel";
import CaseLifecycleBar from "../components/CaseLifecycleBar";
import CaseTimeline from "../components/CaseTimeline";
import RelatedCases from "../components/RelatedCases";
import AddToWatchlist from "../components/AddToWatchlist";
import CaseAccessLog from "../components/CaseAccessLog";
import CaseDeadlines from "../components/CaseDeadlines";
import { addCaseNote, checkCaseShare, createCaseShare, getCase, logAudit, networkAccused, networkPhone } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { CaseShare } from "../lib/api";
import type { AuditEntry, CaseDetail, EntityType, GraphElements } from "../types";
import { useT } from "../i18n";

type Tab = "overview" | "planning" | "timeline" | "related" | "network" | "evidence" | "report" | "access";

export default function CaseWorkspace() {
  const t = useT();
  const { id = "" } = useParams();
  const { user } = useAuth();
  const [caseRecord, setCaseRecord] = useState<CaseDetail | null>(null);
  const [needsJustification, setNeedsJustification] = useState(false);
  const [justification, setJustification] = useState("");
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [note, setNote] = useState("");
  const [graph, setGraph] = useState<GraphElements>({ nodes: [], edges: [] });
  const [timelineKey, setTimelineKey] = useState(0);
  const [params, setParams] = useSearchParams();
  const [shareBanner, setShareBanner] = useState<{ ok: boolean; by?: string; until?: string } | null>(null);
  const [share, setShare] = useState<CaseShare | null>(null);
  const [shareState, setShareState] = useState<"idle" | "creating" | "copied">("idle");
  const [shareError, setShareError] = useState("");

  async function load(withJustification?: string) {
    setError("");
    try {
      const justificationToSend =
        withJustification ?? sessionStorage.getItem(`justification:${id}`) ?? undefined;
      const record = await getCase(id, justificationToSend);
      setCaseRecord(record);
      setNeedsJustification(false);
      if (user) logAudit("view_case", record.title, user, justificationToSend);
    } catch (err) {
      if (err instanceof Error && err.message.toLowerCase().includes("justif")) {
        setNeedsJustification(true);
      } else {
        setError(err instanceof Error ? err.message : "Could not load case.");
      }
    }
  }

  useEffect(() => {
    load();
    // Admin-only endpoint: don't call it for other roles.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // Opened from a share link: validate the ticket once, then drop it from the address bar (history, referrers, screenshots).
  useEffect(() => {
    const ticket = params.get("share");
    if (!ticket || !user) return;
    checkCaseShare(id, ticket)
      .then((r) => setShareBanner({ ok: true, by: r.shared_by, until: new Date(r.expires_at).toLocaleString() }))
      .catch(() => setShareBanner({ ok: false }))
      .finally(() => setParams((p) => { p.delete("share"); return p; }, { replace: true }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, user]);

  async function makeShare() {
    setShareError("");
    setShareState("creating");
    try {
      setShare(await createCaseShare(id, sessionStorage.getItem(`justification:${id}`) ?? undefined));
    } catch (err) {
      setShareError(t("case_share.error", { error: err instanceof Error ? err.message : "" }));
    } finally {
      setShareState("idle");
    }
  }

  async function copyShare() {
    if (!share) return;
    try {
      await navigator.clipboard.writeText(share.share_url);
      setShareState("copied");
    } catch {
      setShareState("idle");                                   // clipboard blocked: the link is still shown for manual copy
    }
  }

  // Covers the case where the record loads but is flagged sensitive and no
  // justification has been given yet; the server-side 428 is handled in load().
  useEffect(() => {
    if (caseRecord?.is_sensitive && !justification && !sessionStorage.getItem(`justified:${id}`)) {
      setNeedsJustification(true);
    }
  }, [caseRecord, id, justification]);

  async function confirmJustification(event: FormEvent) {
    event.preventDefault();
    if (!justification.trim()) return;
    sessionStorage.setItem(`justified:${id}`, "1");
    sessionStorage.setItem(`justification:${id}`, justification);
    // Re-fetch with the justification: the first request was refused with 428,
    // so the record still has to be retrieved before the workspace can render.
    await load(justification);
    if (user) logAudit("access_sensitive_case", caseRecord?.title ?? id, user, justification);
  }

  useEffect(() => {
    if (!caseRecord || tab !== "network") return;
    const primary = caseRecord.entities[0];
    if (!primary) return;
    const storedJustification = sessionStorage.getItem(`justification:${id}`) ?? undefined;
    const call = primary.entity_type === "phone"
      ? networkPhone(primary.entity_value, caseRecord.case_id, storedJustification)
      : networkAccused(primary.entity_value, caseRecord.case_id, storedJustification);
    call.then((network) => setGraph(buildGraph(caseRecord.entities, network as Record<string, unknown>)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseRecord, tab]);

  async function addNote(event: FormEvent) {
    event.preventDefault();
    if (!note.trim() || !user || !caseRecord) return;
    const updated = await addCaseNote(caseRecord.case_id, note, user.full_name);
    setCaseRecord(updated);
    setNote("");
  }

  if (error) return <main><div className="panel-error" role="alert"><span>{error}</span><Link to="/cases">Back to cases</Link></div></main>;

  // The gate is checked before the loading guard: a 428 means the record was
  // never returned, so waiting for `caseRecord` here would hang on "Loading".
  if (needsJustification) {
    return (
      <main>
        <PageHeader eyebrow={t("case_workspace.sensitive_banner")} title={caseRecord?.title ?? t("dashboard.sensitive_cases")} />
        <section className="card" style={{ maxWidth: 520 }}>
          <SensitiveBanner reason={caseRecord?.sensitivity_reason} />
          <p className="hint">{t("case_workspace.justification_prompt")}</p>
          <form onSubmit={confirmJustification}>
            <label>{t("case_workspace.justification_label")}<textarea rows={3} value={justification} onChange={(e) => setJustification(e.target.value)} required /></label>
            <button>{t("common.submit")}</button>
          </form>
        </section>
      </main>
    );
  }

  if (!caseRecord) return <main><section className="card" aria-label="Loading case"><Skeleton rows={5} /></section></main>;

  return (
    <main>
      <PageHeader
        eyebrow={`${caseRecord.fir_number} · ${caseRecord.jurisdiction}`}
        title={caseRecord.title}
        actions={<>
          <button type="button" className="secondary" onClick={() => void makeShare()} disabled={shareState === "creating"}>
            {shareState === "creating" ? t("case_share.creating") : t("case_share.button")}
          </button>
          <Link className="btn-link" to={`/cases/${caseRecord.case_id}/report`}>{t("report.title")} →</Link>
        </>}
      >
        <span className={`status-pill status-${caseRecord.status}`}>{caseRecord.status.replace("_", " ")}</span>
      </PageHeader>
      <LeadNotice />

      {shareBanner && (
        <p className={shareBanner.ok ? "hint" : "error"} role={shareBanner.ok ? "status" : "alert"}>
          {shareBanner.ok ? t("case_share.banner_ok", { name: shareBanner.by ?? "", time: shareBanner.until ?? "" }) : t("case_share.banner_bad")}
        </p>
      )}
      {shareError && <p className="error" role="alert">{shareError}</p>}
      {share && (
        <section className="card share-card" aria-labelledby="share-h" style={{ marginBottom: 16 }}>
          <div className="card-title">
            <h2 id="share-h" className="card-heading">{t("case_share.title")}</h2>
            <button type="button" className="link-btn" onClick={() => { setShare(null); setShareState("idle"); }}>{t("case_share.close")}</button>
          </div>
          <div className="share-body">
            <QrCode value={share.share_url} size={180} alt={t("case_share.qr_alt")} />
            <div>
              <p className="hint">{t("case_share.hint", { minutes: Math.max(1, Math.round((new Date(share.token_expires_at).getTime() - Date.now()) / 60000)) })}</p>
              <p><strong>{t("case_share.expires", { time: new Date(share.token_expires_at).toLocaleString() })}</strong></p>
              <input readOnly value={share.share_url} aria-label={t("case_share.title")} onFocus={(e) => e.currentTarget.select()} />
              <div className="page-actions" style={{ marginTop: 8 }}>
                <button type="button" className="secondary" onClick={() => void copyShare()}>{shareState === "copied" ? t("case_share.copied") : t("case_share.copy")}</button>
              </div>
              <p className="hint">{t("case_share.warn")}</p>
            </div>
          </div>
        </section>
      )}

      {caseRecord.is_sensitive && <SensitiveBanner reason={caseRecord.sensitivity_reason} />}

      {user && (
        <CaseLifecycleBar
          caseRecord={caseRecord}
          user={user}
          onChanged={(c) => { setCaseRecord((prev) => (prev ? { ...prev, ...c } : prev)); setTimelineKey((k) => k + 1); }}
        />
      )}

      <div className="tab-bar">
        {(["overview", "planning", "timeline", "related", "network", "evidence", "report", "access"] as Tab[]).filter((tb) => tb !== "access" || user?.role === "admin" || user?.role === "supervisor").map((tb) => (
          <button key={tb} className={`tab ${tab === tb ? "tab-active" : ""}`} onClick={() => setTab(tb)}>{tb === "overview" ? t("case_workspace.overview") : tb === "planning" ? t("plan.tab") : tb === "timeline" ? t("lifecycle.tab_timeline") : tb === "related" ? t("lifecycle.tab_related") : tb === "report" ? t("case_workspace.report") : tb === "evidence" ? t("case_workspace.evidence") : tb === "network" ? t("nav.network") : tb === "access" ? t("adminrep.who_viewed") : tb}</button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="grid-2">
          <section className="card">
            <p className="section-label">{t("case_workspace.entities")}</p>
            <div className="case-list">
              {caseRecord.entities.map((e) => (
                <Link key={e.entity_value} to={`/entity/${e.entity_type}/${encodeURIComponent(e.entity_value)}`} className="case-row">
                  <span className={`type-dot type-${e.entity_type}`} />
                  <strong>{e.entity_value}</strong>
                  <span className="hint">{e.entity_type}</span>
                </Link>
              ))}
              {!caseRecord.entities.length && <p className="hint">{t("case_workspace.no_entities")}</p>}
              {caseRecord.entities.length > 0 && <p style={{ marginTop: 8 }}><AddToWatchlist caseId={caseRecord.case_id} /></p>}
            </div>
          </section>
          <section className="card">
            <p className="section-label">{t("case_workspace.notes")}</p>
            <div className="note-list">
              {caseRecord.notes.map((n) => (
                <div key={n.note_id} className="note-item">
                  <p>{n.content}</p>
                  <span className="hint">{n.author} &middot; {new Date(n.created_at).toLocaleString()}</span>
                </div>
              ))}
              {!caseRecord.notes.length && <p className="hint">{t("case_workspace.no_notes")}</p>}
            </div>
            <form className="inline-form" onSubmit={addNote} style={{ marginTop: 12 }}>
              <input aria-label="Investigative note" maxLength={5000} placeholder={t("case_workspace.note_placeholder")} value={note} onChange={(e) => setNote(e.target.value)} />
              <button>{t("common.add")}</button>
            </form>
          </section>
        </div>
      )}
      {tab === "overview" && user?.role !== "admin" && <CaseMergePanel caseId={caseRecord.case_id} entities={caseRecord.entities} />}

      {tab === "planning" && <CaseDeadlines caseId={id} role={user?.role} justification={sessionStorage.getItem(`justification:${id}`) ?? undefined} />}
      {tab === "timeline" && <section className="card"><CaseTimeline caseId={id} justification={sessionStorage.getItem(`justification:${id}`) ?? undefined} refreshKey={timelineKey} /></section>}
      {tab === "related" && <RelatedCases caseId={id} />}

      {tab === "network" && (
        <section className="card">
          {graph.nodes.length ? <NetworkGraph elements={graph} height={420} /> : <p className="hint">Pin an entity to see its network here.</p>}
        </section>
      )}

      {tab === "evidence" && (
        <EvidenceTab caseId={id} justification={sessionStorage.getItem(`justification:${id}`) ?? undefined} />
      )}

      {tab === "report" && (
        <section className="card">
          <p className="hint">Open the full Report Builder to select sections and export.</p>
          <Link className="btn-link" to={`/cases/${caseRecord.case_id}/report`}>Go to Report Builder →</Link>
        </section>
      )}

      {tab === "access" && <CaseAccessLog caseId={id} />}
    </main>
  );
}

function buildGraph(entities: CaseDetail["entities"], network: Record<string, unknown>): GraphElements {
  const nodes: GraphElements["nodes"] = entities.map((e) => ({ data: { id: `${e.entity_type}:${e.entity_value}`, label: e.entity_value, type: e.entity_type as EntityType } }));
  const edges: GraphElements["edges"] = [];
  const primary = entities[0];
  if (!primary) return { nodes, edges };
  const centerId = `${primary.entity_type}:${primary.entity_value}`;

  if (Array.isArray(network.phones)) {
    (network.phones as string[]).forEach((phone, i) => {
      const phoneId = `phone:${phone}`;
      if (!nodes.find((n) => n.data.id === phoneId)) {
        nodes.push({ data: { id: phoneId, label: phone, type: "phone" } });
      }
      edges.push({ data: { id: `pe${i}`, source: centerId, target: phoneId, label: "uses", direct: true } });
    });
  }
  if (Array.isArray(network.phone_contacts)) {
    (network.phone_contacts as Array<Record<string, unknown>>).forEach((contact, i) => {
      const source = `phone:${String(contact.source)}`;
      const target = `phone:${String(contact.target)}`;
      if (!nodes.find((n) => n.data.id === source)) {
        nodes.push({ data: { id: source, label: String(contact.source), type: "phone" } });
      }
      if (!nodes.find((n) => n.data.id === target)) {
        nodes.push({ data: { id: target, label: String(contact.target), type: "phone" } });
      }
      edges.push({ data: { id: `pc${i}`, source, target, label: "called", direct: true } });
    });
  }
  if (Array.isArray(network.connections)) {
    (network.connections as Array<Record<string, unknown>>).forEach((c, i) => {
      const otherId = `phone:${c.connected_phone}`;
      if (!nodes.find((n) => n.data.id === otherId)) nodes.push({ data: { id: otherId, label: String(c.connected_phone), type: "phone" } });
      edges.push({ data: { id: `ce${i}`, source: centerId, target: otherId, label: "called", direct: true } });
    });
  }
  if (Array.isArray(network.linked_firs)) {
    (network.linked_firs as string[]).forEach((firId, i) => {
      const otherId = `fir:${firId}`;
      if (!nodes.find((n) => n.data.id === otherId)) nodes.push({ data: { id: otherId, label: String(firId), type: "fir" } });
      edges.push({ data: { id: `fe${i}`, source: centerId, target: otherId, label: "linked to", direct: true } });
    });
  }
  return { nodes, edges };
}
