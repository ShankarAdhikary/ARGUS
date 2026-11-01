import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import LeadNotice from "../components/LeadNotice";
import NetworkGraph from "../components/NetworkGraph";
import WsrsProfile from "../components/WsrsProfile";
import AccountHolders from "../components/AccountHolders";
import AddToWatchlist from "../components/AddToWatchlist";
import { addCaseEntity, createAlertRule, getCase, listCases, listPatterns, logAudit, networkAccused, networkFinancial, networkPhone, searchMasterDossier } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useT } from "../i18n";
import type { CaseDetail, CaseSummary, EntityType, GraphElements, PatternRecord } from "../types";

type Tab = "overview" | "relationships" | "cases" | "notes";

export default function EntityDetail() {
  const { type = "person", value = "" } = useParams<{ type: EntityType; value: string }>();
  const decodedValue = decodeURIComponent(value);
  const { user } = useAuth();
  const t = useT();
  const [tab, setTab] = useState<Tab>("overview");
  const [record, setRecord] = useState<Record<string, unknown> | null>(null);
  const [summary, setSummary] = useState<{ firs: number; phones: string[]; contacts: string[] } | null>(null);
  const [graph, setGraph] = useState<GraphElements>({ nodes: [], edges: [] });
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [caseDetails, setCaseDetails] = useState<CaseDetail[]>([]);
  const [patterns, setPatterns] = useState<PatternRecord[]>([]);
  const [selectedCase, setSelectedCase] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    setStatus("");
    logAudit("view_entity", `${type}:${decodedValue}`, user!);
    Promise.all([
    searchMasterDossier(decodedValue),
    type === "phone" ? networkPhone(decodedValue) : type === "financial_account" ? networkFinancial(decodedValue) : networkAccused(decodedValue),
    listCases(),
    listPatterns(),
    ]).then(([dossier, network, caseList, patternList]) => {
      if (dossier?.dossier_records?.length) setRecord(dossier.dossier_records[0]);
      setGraph(buildGraph(type as EntityType, decodedValue, network));
      const n = (network ?? {}) as { total_firs?: number; phones?: string[]; phone_contacts?: { target: string }[] };
      setSummary(type === "person" && (n.total_firs || n.phones?.length) ? { firs: n.total_firs ?? 0, phones: n.phones ?? [], contacts: [...new Set((n.phone_contacts ?? []).map((c) => c.target))].slice(0, 5) } : null);
      setCases(caseList);
      setPatterns(patternList.filter((pattern) => pattern.entities.includes(decodedValue)));
      // Sensitive cases need a justification, so never open them implicitly from here
      // (it would only trigger a 428 and a "denied" audit entry per case).
      Promise.all(caseList.filter((c) => !c.is_sensitive).map((c) => getCase(c.case_id).catch(() => null))).then((details) =>
        setCaseDetails(details.filter((d): d is CaseDetail => Boolean(d)))
      );
      setLoading(false);
    }).catch((err: unknown) => {
      setStatus(err instanceof Error ? err.message : "Could not load the live entity profile.");
      setLoading(false);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type, decodedValue]);

  const linkedCases = useMemo(
    () => caseDetails.filter((c) => c.entities.some((e) => e.entity_value === decodedValue)),
    [caseDetails, decodedValue]
  );
  const linkedPatterns = useMemo(
    () => patterns.slice().sort((a, b) => b.confidence - a.confidence),
    [patterns]
  );

  async function pinToCase() {
    if (!selectedCase || !user) return;
    await addCaseEntity(selectedCase, { entity_type: type as EntityType, entity_value: decodedValue }, user.full_name);
    logAudit("pin_entity_to_case", `${type}:${decodedValue} -> ${selectedCase}`, user);
    setStatus(`Pinned to case.`);
  }

  async function watchEntity() {
    await createAlertRule(decodedValue);
    if (user) logAudit("create_alert_rule", `${type}:${decodedValue}`, user);
    setStatus("Watch rule created — you'll be alerted when this entity appears in new records.");
  }

  return (
    <main>
      <PageHeader eyebrow={(type as string).replace("_", " ")} title={decodedValue}>
        {loading ? "Loading profile…" : record ? "Source-confirmed profile with linked network." : "No structured source record found — showing graph relationships only."}
      </PageHeader>
      <LeadNotice />

      <div className="page-actions" style={{ marginBottom: 18 }}>
        <select aria-label="Add this entity to a case" value={selectedCase} onChange={(e) => setSelectedCase(e.target.value)}>
          <option value="">Add to case…</option>
          {cases.map((c) => (
            <option key={c.case_id} value={c.case_id}>{c.title}</option>
          ))}
        </select>
        <button className="secondary" onClick={pinToCase} disabled={!selectedCase}>Add to case</button>
        <button className="secondary" onClick={watchEntity}>Add to watchlist</button>
        <Link className="secondary btn-link" to={`/network?focus=${encodeURIComponent(decodedValue)}&type=${type}`}>Explore in network view</Link>
      </div>
      {status && <p className="hint">{status}</p>}

      {type === "person" && <WsrsProfile person={decodedValue} />}

      <div className="tab-bar">
        {(["overview", "relationships", "cases", "notes"] as Tab[]).map((tb) => (
          <button key={tb} className={`tab ${tab === tb ? "tab-active" : ""}`} onClick={() => setTab(tb)}>{tb}</button>
        ))}
      </div>

      {tab === "overview" && summary && (
        <section className="card" style={{ marginBottom: 14 }} aria-labelledby="glance-h">
          <h2 id="glance-h" className="card-heading">{t("ux.glance")}</h2>
          <dl className="glance">
            <div><dt>{t("ux.glance_firs")}</dt><dd>{summary.firs}</dd></div>
            <div><dt>{t("ux.glance_cases")}</dt><dd>{linkedCases.length}</dd></div>
            <div><dt>{t("ux.glance_phones")}</dt><dd>{summary.phones.length ? summary.phones.map((p, i) => <span key={p}>{i ? ", " : ""}<Link to={`/entity/phone/${encodeURIComponent(p)}`}>{p}</Link></span>) : t("ux.glance_none")}</dd></div>
            <div><dt>{t("ux.glance_contacts")}</dt><dd>{summary.contacts.length ? summary.contacts.map((p, i) => <span key={p}>{i ? ", " : ""}<Link to={`/entity/phone/${encodeURIComponent(p)}`}>{p}</Link></span>) : t("ux.glance_none")}</dd></div>
          </dl>
          <p className="hint">{t("ux.glance_in_scope")}</p>
        </section>
      )}

      {tab === "overview" && (
        <section className="card entity-activity-card" aria-labelledby="activity-h">
          <div className="entity-activity-heading">
            <div>
              <span className="section-label">Unified activity</span>
              <h2 id="activity-h" className="card-heading">What ARGUS has connected</h2>
            </div>
            <span className="hint">{linkedPatterns.length} lead{linkedPatterns.length === 1 ? "" : "s"}</span>
          </div>
          {linkedPatterns.length ? (
            <div className="entity-activity-list">
              {linkedPatterns.slice(0, 4).map((pattern) => (
                <Link key={pattern.pattern_id} to={`/patterns/${pattern.pattern_id}`} className="entity-activity-row">
                  <span>
                    <strong>{pattern.pattern_type.replace(/_/g, " ")}</strong>
                    <small>{pattern.description}</small>
                  </span>
                  <span className={`status-pill status-${pattern.status === "new" ? "open" : pattern.status}`}>{Math.round(pattern.confidence * 100)}%</span>
                </Link>
              ))}
              {linkedPatterns.length > 4 && <Link className="link-btn" to="/patterns">View all pattern leads →</Link>}
            </div>
          ) : (
            <p className="hint">No analytical pattern currently includes this exact entity. This is not evidence that the entity is unrelated.</p>
          )}
          <p className="entity-activity-disclaimer">Analytical leads are hypotheses. Verify each result against the source record before taking action.</p>
        </section>
      )}

      {tab === "overview" && (
        <section className="card">
          {record && summary && <h2 className="card-heading">{t("ux.latest_record")}</h2>}
          {record ? (
            <dl className="kv-grid">
              {Object.entries(record)
                .filter(([k]) => k !== "Image")
                .map(([k, v]) => (
                  <div key={k} className={/description|text/i.test(k) ? "kv-wide" : undefined}>
                    <dt>{k.replace(/_/g, " ")}</dt>
                    <dd>{String(v)}</dd>
                  </div>
                ))}
            </dl>
          ) : (
            <p className="hint">No indexed FIR record for this exact value yet. Try searching a variant, or check the graph tab for inferred connections.</p>
          )}
        </section>
      )}

      {tab === "overview" && <p style={{ marginTop: 12 }}><AddToWatchlist entity={{ type, value: decodedValue }} /></p>}
      {tab === "overview" && type === "financial_account" && <AccountHolders accountId={decodedValue} />}

      {tab === "relationships" && (
        <section className="card">
          {graph.nodes.length > 1 ? (
            <NetworkGraph elements={graph} height={380} />
          ) : (
            <p className="hint">No relationships found in the graph for this entity yet.</p>
          )}
        </section>
      )}

      {tab === "cases" && (
        <section className="card">
          {linkedCases.length ? (
            <div className="case-list">
              {linkedCases.map((c) => (
                <Link key={c.case_id} to={`/cases/${c.case_id}`} className="case-row">
                  <strong>{c.title}</strong>
                  <span className={`status-pill status-${c.status}`}>{c.status}</span>
                </Link>
              ))}
            </div>
          ) : (
            <p className="hint">Not pinned to any case yet.</p>
          )}
        </section>
      )}

      {tab === "notes" && (
        <section className="card">
          <p className="hint">Notes live at the case level. Open a linked case to add investigator notes about this entity.</p>
        </section>
      )}
    </main>
  );
}

function buildGraph(type: EntityType, value: string, network: Record<string, unknown> | null): GraphElements {
  const centerId = `${type}:${value}`;
  const nodes: GraphElements["nodes"] = [{ data: { id: centerId, label: value, type } }];
  const edges: GraphElements["edges"] = [];

  if (!network) return { nodes, edges };

  if (type === "financial_account" && Array.isArray(network.transactions)) {
    const seen = new Set<string>([centerId]);
    (network.transactions as Array<Record<string, unknown>>).forEach((t, i) => {
      const partnerId = String(t.partner_id ?? "");
      if (!partnerId) return;
      const otherId = `financial_account:${partnerId}`;
      if (!seen.has(otherId)) {
        seen.add(otherId);
        nodes.push({ data: { id: otherId, label: partnerId, type: "financial_account" } });
      }
      edges.push({ data: { id: `ft${i}`, source: centerId, target: otherId, label: `₹${t.amount ?? ""}`, direct: true } });
    });
    return { nodes, edges };
  }

  if (type === "phone" && (Array.isArray(network.connections) || Array.isArray(network.users))) {
    const seenPhone = new Set<string>([centerId]);
    (network.connections as Array<Record<string, unknown>> | undefined)?.forEach((conn, i) => {
      const otherId = `phone:${conn.connected_phone}`;
      if (seenPhone.has(otherId)) return;
      seenPhone.add(otherId);
      nodes.push({ data: { id: otherId, label: String(conn.connected_phone), type: "phone" } });
      edges.push({ data: { id: `e${i}`, source: centerId, target: otherId, label: "called", direct: true } });
    });
    // Suspects attributed to this handset — without these a phone with no call
    // records renders as an isolated node even when its owner is known.
    (network.users as string[] | undefined)?.forEach((person, i) => {
      const personId = `person:${person}`;
      if (seenPhone.has(personId)) return;
      seenPhone.add(personId);
      nodes.push({ data: { id: personId, label: person, type: "person" } });
      edges.push({ data: { id: `usr${i}`, source: personId, target: centerId, label: "uses", direct: true } });
    });
  } else {
    const seen = new Set<string>([centerId]);
    const addNode = (id: string, label: string, nodeType: EntityType) => {
      if (seen.has(id)) return;
      seen.add(id);
      nodes.push({ data: { id, label, type: nodeType } });
    };

    if (Array.isArray(network.linked_firs)) {
      (network.linked_firs as string[]).forEach((firId, i) => {
        const otherId = `fir:${firId}`;
        addNode(otherId, String(firId), "fir");
        edges.push({ data: { id: `f${i}`, source: centerId, target: otherId, label: "linked to", direct: true } });
      });
    }

    // The suspect's own handsets, plus who those handsets call — this is what
    // turns the person view from a list of FIRs into an actual network.
    if (Array.isArray(network.phones)) {
      (network.phones as string[]).forEach((phone, i) => {
        const phoneId = `phone:${phone}`;
        addNode(phoneId, String(phone), "phone");
        edges.push({ data: { id: `u${i}`, source: centerId, target: phoneId, label: "uses", direct: true } });
      });
    }

    if (Array.isArray(network.phone_contacts)) {
      (network.phone_contacts as Array<Record<string, unknown>>).forEach((c, i) => {
        const sourceId = `phone:${c.source}`;
        const targetId = `phone:${c.target}`;
        addNode(sourceId, String(c.source), "phone");
        addNode(targetId, String(c.target), "phone");
        edges.push({
          data: {
            id: `c${i}`,
            source: sourceId,
            target: targetId,
            label: `${c.calls} calls`,
            direct: true,
          },
        });
      });
    }
  }

  return { nodes, edges };
}
