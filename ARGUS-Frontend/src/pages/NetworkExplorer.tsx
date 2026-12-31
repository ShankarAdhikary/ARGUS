import { FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { isIsoDate } from "../lib/dashboardFilters";
import PageHeader from "../components/PageHeader";
import LeadNotice from "../components/LeadNotice";
import NetworkGraph from "../components/NetworkGraph";
import SightingForm from "../components/SightingForm";
import { addCaseEntity, API_BASE_URL, centrality, entityTypeGuess, getToken, listCases, logAudit, networkAccused, networkFinancial, networkPath, networkPhone } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { CaseSummary, CentralityRow, EntityType, GraphElements } from "../types";
import { useT } from "../i18n";

interface SurveillanceSighting {
  suspect: string;
  camera: string;
  zone: string;
  timestamp: string;
  confidence: number;
  entered_by?: string | null;
}

export default function NetworkExplorer() {
  const t = useT();
  const [params] = useSearchParams();
  const { user } = useAuth();
  const [query, setQuery] = useState(params.get("focus") ?? "");
  const [elements, setElements] = useState<GraphElements>({ nodes: [], edges: [] });
  const [selected, setSelected] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const [showIndirect, setShowIndirect] = useState(true);
  const [ranking, setRanking] = useState<CentralityRow[]>([]);
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [selectedCase, setSelectedCase] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  // ?asof=YYYY-MM-DD (from the pattern timeline) opens the network as it was on that date.
  const [timeline, setTimeline] = useState(() => {
    const asof = params.get("asof") ?? "";
    return isIsoDate(asof) ? asof : "";
  });
  const [pathStart, setPathStart] = useState<string | null>(null);
  const [sightings, setSightings] = useState<SurveillanceSighting[]>([]);
  const [history, setHistory] = useState<string[]>([]);
  const [logging, setLogging] = useState(false);
  const [sightingsVersion, setSightingsVersion] = useState(0);
  const canViewGraphRanking = Boolean(user && ["admin", "supervisor", "analyst"].includes(user.role)
    && ["National", "State HQ"].includes(user.jurisdiction));

  // Surveillance sightings: non-fatal, and re-read after the officer logs one.
  useEffect(() => {
    const token = getToken();
    fetch(`${API_BASE_URL}/api/v1/surveillance/sightings`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => r.ok ? r.json() : [])
      .then((data: SurveillanceSighting[]) => setSightings(data.slice(0, 10)))
      .catch(() => {});
  }, [sightingsVersion]);

  useEffect(() => {
    listCases().then(setCases).catch(() => setCases([]));
    const focus = params.get("focus");
    if (canViewGraphRanking) {
      centrality()
        .then((rows) => {
          setRanking(rows);
          // With state-level access, start from the highest-ranked person.
          if (!focus && rows.length) {
            const top = rows.find((r) => r.entity_type === "person") ?? rows[0];
            setQuery(top.entity_value);
            void expand(top.entity_value, top.entity_type as EntityType);
          }
        })
        .catch(() => setRanking([]));
    }
    if (focus) void expand(focus, (params.get("type") as EntityType) ?? entityTypeGuess(focus));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function expand(value: string, type: EntityType, before = timeline, replace = false) {
    setLoading(true);
    setStatus("");
    setHistory((h) => (h.includes(value) ? h : [...h.slice(-7), value]));
    try {
      const centerId = `${type}:${value}`;
      const network =
        type === "phone"
          ? await networkPhone(value)
          : type === "financial_account"
          ? await networkFinancial(value)
          : await networkAccused(value, undefined, undefined, before);
      const newNodes: GraphElements["nodes"] = [{ data: { id: centerId, label: value, type } }];
      const newEdges: GraphElements["edges"] = [];

      if (type === "financial_account" && Array.isArray((network as Record<string, unknown>).transactions)) {
        ((network as Record<string, unknown>).transactions as Array<Record<string, unknown>>).forEach((t, i) => {
          const partnerId = t.partner_id;
          if (!partnerId) return;
          const otherId = `financial_account:${partnerId}`;
          newNodes.push({ data: { id: otherId, label: String(partnerId), type: "financial_account" } });
          newEdges.push({ data: { id: `${centerId}-t${i}`, source: centerId, target: otherId, label: `₹${t.amount ?? ""}`, direct: true,
            source_record_id: String(t.source_record_id ?? t.transaction_id ?? ""), source_file_id: typeof t.source_file_id === "string" ? t.source_file_id : null,
            source_line: typeof t.source_line === "number" ? t.source_line : null, confidence: typeof t.confidence === "number" ? t.confidence : null } });
        });
      } else if (type === "phone" && Array.isArray((network as Record<string, unknown>).connections)) {
        ((network as Record<string, unknown>).connections as Array<Record<string, unknown>>).forEach((c, i) => {
          const connectedPhone = c.connected_phone ?? c.target;
          if (!connectedPhone) return;
          const otherId = `phone:${connectedPhone}`;
          newNodes.push({ data: { id: otherId, label: String(connectedPhone), type: "phone" } });
          newEdges.push({ data: { id: `${centerId}-e${i}`, source: centerId, target: otherId, label: "called", direct: true,
            source_record_id: typeof c.source_record_id === "string" ? c.source_record_id : null, source_file_id: typeof c.source_file_id === "string" ? c.source_file_id : null,
            source_line: typeof c.source_line === "number" ? c.source_line : null, confidence: typeof c.confidence === "number" ? c.confidence : null } });
        });
      } else if (Array.isArray((network as Record<string, unknown>).linked_firs)) {
        ((network as Record<string, unknown>).linked_firs as string[]).forEach((firId, i) => {
          const otherId = `fir:${firId}`;
          const sources = (network as Record<string, unknown>).linked_fir_sources as Record<string, Record<string, unknown>> | undefined;
          const evidence = sources?.[firId];
          newNodes.push({ data: { id: otherId, label: String(firId), type: "fir" } });
          newEdges.push({ data: { id: `${centerId}-e${i}`, source: centerId, target: otherId, label: "linked to", direct: true,
            source_record_id: typeof evidence?.source_record_id === "string" ? evidence.source_record_id : firId,
            source_file_id: typeof evidence?.source_file_id === "string" ? evidence.source_file_id : null,
            source_line: typeof evidence?.source_line === "number" ? evidence.source_line : null,
            confidence: typeof evidence?.confidence === "number" ? evidence.confidence : null } });
        });
        const phones = (network as Record<string, unknown>).phones;
        if (Array.isArray(phones)) {
          phones.forEach((phone, i) => {
            const otherId = `phone:${String(phone)}`;
            newNodes.push({ data: { id: otherId, label: String(phone), type: "phone" } });
            newEdges.push({ data: { id: `${centerId}-phone-${i}`, source: centerId, target: otherId, label: "uses phone", direct: true } });
          });
        }
        const contacts = (network as Record<string, unknown>).phone_contacts;
        if (Array.isArray(contacts)) {
          contacts.forEach((contact, i) => {
            const record = contact as Record<string, unknown>;
            const source = String(record.source ?? "");
            const target = String(record.target ?? "");
            if (!source || !target) return;
            newNodes.push({ data: { id: `phone:${source}`, label: source, type: "phone" } });
            newNodes.push({ data: { id: `phone:${target}`, label: target, type: "phone" } });
            newEdges.push({ data: { id: `${source}-${target}-${i}`, source: `phone:${source}`, target: `phone:${target}`, label: "called", direct: true } });
          });
        }
      }

      // Changing the snapshot date replaces the graph; ordinary expansion adds to it.
      setElements((prev) => mergeGraphs(replace ? { nodes: [], edges: [] } : prev, { nodes: newNodes, edges: newEdges }));
      setSelected(centerId);
      if (user) logAudit("expand_network", `${type}:${value}`, user);
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Could not expand this entity.");
    } finally {
      setLoading(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    void expand(query.trim(), entityTypeGuess(query.trim()), timeline);
  }

  async function findPath() {
    if (!pathStart || !selected || pathStart === selected) return;
    setLoading(true);
    try {
      const source = pathStart.split(":").slice(1).join(":");
      const target = selected.split(":").slice(1).join(":");
      const result = await networkPath(source, target);
      setElements({ nodes: result.nodes, edges: result.edges });
      setStatus(`Shortest path found: ${result.nodes.length} nodes.`);
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "No path found.");
    } finally {
      setLoading(false);
    }
  }

  function clearGraph() {
    setElements({ nodes: [], edges: [] });
    setSelected(null);
    setSelectedEdge(null);
    setPathStart(null);
    setStatus("");
  }

  function exportGraph() {
    const blob = new Blob([JSON.stringify(elements, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "argus-network-view.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  async function pinSelected() {
    if (!selected || !selectedCase || !user) return;
    const [type, ...rest] = selected.split(":");
    const value = rest.join(":");
    try {
      await addCaseEntity(selectedCase, { entity_type: type as EntityType, entity_value: value }, user.full_name);
      setStatus("Selected entity pinned to case.");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Could not pin this entity. Try again.");
    }
  }

  const displayElements: GraphElements = showIndirect
    ? elements
    : { nodes: elements.nodes, edges: elements.edges.filter((e) => e.data.direct) };

  const selectedRank = ranking.find((r) => selected?.endsWith(r.entity_value));
  const edgeEvidence = elements.edges.find((edge) => edge.data.id === selectedEdge)?.data;

  return (
    <main className="network-page">
      <PageHeader eyebrow={t("network.eyebrow")} title={t("network.title")} actions={<a href="#network-canvas" className="btn-link primary-link mobile-graph-jump">View graph ↓</a>}>
        Center on any entity, then expand to trace direct and inferred relationships.
      </PageHeader>
      <LeadNotice />

      <div className="explorer-layout">
        {/* LEFT RAIL */}
        <aside className="card explorer-rail">
          <p className="section-label">Center on entity</p>
          <form className="inline-form" onSubmit={submit}>
            <input aria-label="Entity to centre the graph on" placeholder="Name or phone…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <button disabled={loading}>{loading ? "…" : "Go"}</button>
          </form>

          {history.length > 0 && (
            <>
              <p className="section-label" style={{ marginTop: 14 }}>Recent</p>
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {[...history].reverse().map((h) => (
                  <button key={h} type="button" className="ranked-row" style={{ gridTemplateColumns: "1fr" }}
                    onClick={() => { setQuery(h); void expand(h, entityTypeGuess(h)); }}>
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{h}</span>
                  </button>
                ))}
              </div>
            </>
          )}

          <p className="section-label" style={{ marginTop: 16 }}>View options</p>
          <label className="checkbox-row">
            <input type="checkbox" checked={showIndirect} onChange={(e) => setShowIndirect(e.target.checked)} />
            Show indirect edges
          </label>

          <p className="section-label" style={{ marginTop: 16 }}>Timeline snapshot</p>
          <input type="date" aria-label="Show the network as it was on this date" value={timeline} onChange={(e) => {
            setTimeline(e.target.value);
            if (query.trim()) void expand(query.trim(), entityTypeGuess(query.trim()), e.target.value, true);
          }} />
          <p className="hint">{timeline ? "Showing records through this date." : "Showing the latest available records."}</p>

          <p className="section-label" style={{ marginTop: 16 }}>Path finding</p>
          <p className="hint" style={{ marginBottom: 6 }}>
            {pathStart
              ? `From: ${pathStart.split(":").slice(1).join(":")} — click target node then "Find Path"`
              : "Click a node to set path start"}
          </p>
          <button className="secondary" onClick={findPath} disabled={!pathStart || !selected || loading || pathStart === selected}>
            Find shortest path
          </button>

          <p className="section-label" style={{ marginTop: 16 }}>Save to case</p>
          <select aria-label="Case to save the selected node to" value={selectedCase} onChange={(e) => setSelectedCase(e.target.value)}>
            <option value="">Select a case…</option>
            {cases.map((c) => <option key={c.case_id} value={c.case_id}>{c.title}</option>)}
          </select>
          <button className="secondary" style={{ marginTop: 4 }} onClick={pinSelected} disabled={!selected || !selectedCase}>
            Pin selected node
          </button>

          <div style={{ display: "flex", gap: 6, marginTop: 14 }}>
            <button className="secondary" style={{ flex: 1, fontSize: "0.8125rem" }} onClick={exportGraph} disabled={!elements.nodes.length}>
              Export JSON
            </button>
            <button className="btn-threat" style={{ flex: 1, fontSize: "0.8125rem" }} onClick={clearGraph} disabled={!elements.nodes.length}>
              Clear
            </button>
          </div>
          {status && <p className="graph-status" role="status">{status}</p>}
        </aside>

        {/* CANVAS */}
        <section id="network-canvas" className="card explorer-canvas" style={{ padding: 0, overflow: "hidden" }} aria-label="Network graph">
          {displayElements.nodes.length > 0 && <div className="graph-summary"><strong>{displayElements.nodes.length}</strong> nodes <span>·</span> <strong>{displayElements.edges.length}</strong> links <span>·</span> Select a node to inspect its connections</div>}
          {displayElements.nodes.length ? (
            <NetworkGraph
              elements={displayElements}
              height={640}
              selectedId={selected}
              onNodeClick={(id) => {
                setSelected(id);
                setSelectedEdge(null);
                if (!pathStart) setPathStart(id);
                else if (pathStart === id) setPathStart(null);
              }}
              onEdgeClick={(id) => setSelectedEdge(id)}
              onNodeDoubleClick={(id) => {
                const [type, ...rest] = id.split(":");
                void expand(rest.join(":"), type as EntityType);
              }}
            />
          ) : (
            <div className="empty-canvas" style={{ height: 560 }}>
              <div className="empty-canvas-content">
                <span className="empty-canvas-symbol" aria-hidden="true">◎</span>
                <h2>Start with a person or phone</h2>
                <p>Enter an entity in the left panel to reveal its connections. Select a node to inspect the source behind each link.</p>
                <Link to="/search" className="btn-link">Search records →</Link>
              </div>
            </div>
          )}
        </section>

        {/* RIGHT RAIL */}
        <aside className="card explorer-rail">
          {edgeEvidence && <section aria-label="Link evidence" style={{ marginBottom: 20 }}>
            <p className="section-label">Why this link exists</p>
            <p>{edgeEvidence.label ?? "Graph relationship"}: {edgeEvidence.source} → {edgeEvidence.target}</p>
            <p className="hint">Source record: {edgeEvidence.source_record_id || "unavailable"}</p>
            <p className="hint">Source file: {edgeEvidence.source_file_id || "unavailable"}</p>
            <p className="hint">Source line: {edgeEvidence.source_line ?? "unavailable"}</p>
            <p className="hint">Confidence: {edgeEvidence.confidence == null ? "unscored; verify against source" : `${Math.round(edgeEvidence.confidence * 100)}%`}</p>
          </section>}
          <p className="section-label">Selected node</p>
          {selected ? (
            <>
              <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                <span style={{
                  width: 10, height: 10, borderRadius: "50%", flexShrink: 0,
                  background: TYPE_COLORS[selected.split(":")[0]] ?? "#64748b",
                  display: "inline-block"
                }} />
                <h3 style={{ margin: 0 }}>{selected.split(":").slice(1).join(":")}</h3>
              </div>
              <p className="hint" style={{ marginTop: 2 }}>{selected.split(":")[0].replace("_", " ")}</p>
              {selectedRank && (
                <div style={{ marginTop: 10, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <div style={{ background: "var(--surface-2)", padding: "8px 10px", borderRadius: "var(--radius-sm)", border: "1px solid var(--border)" }}>
                    <div style={{ fontSize: "0.75rem", color: "var(--text-3)", textTransform: "uppercase", letterSpacing: ".06em" }}>PageRank</div>
                    <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--accent-2)", marginTop: 2 }}>{selectedRank.pagerank.toFixed(3)}</div>
                  </div>
                  <div style={{ background: "var(--surface-2)", padding: "8px 10px", borderRadius: "var(--radius-sm)", border: "1px solid var(--border)" }}>
                    <div style={{ fontSize: "0.75rem", color: "var(--text-3)", textTransform: "uppercase", letterSpacing: ".06em" }}>Betweenness</div>
                    <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--accent-2)", marginTop: 2 }}>{selectedRank.betweenness.toFixed(3)}</div>
                  </div>
                </div>
              )}
              <Link className="btn-link" to={`/entity/${encodeURIComponent(selected.split(":")[0])}/${encodeURIComponent(selected.split(":").slice(1).join(":"))}`}>Open entity profile →</Link>
            </>
          ) : (
            <p className="hint">Select a node to inspect its connections and evidence.</p>
          )}

          {canViewGraphRanking && <>
            <p className="section-label" style={{ marginTop: 20 }}>Top influencers</p>
            <div className="ranked-list">
              {ranking.map((r, i) => (
                <button key={r.entity_value} type="button" className="ranked-row"
                  onClick={() => { setQuery(r.entity_value); void expand(r.entity_value, r.entity_type); }}>
                  <span className="ranked-num">#{i + 1}</span>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.entity_value}</span>
                  <span className="hint">{r.pagerank.toFixed(2)}</span>
                </button>
              ))}
            </div>
          </>}

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 20 }}>
            <p className="section-label" style={{ margin: 0 }}>Camera sightings</p>
            <button type="button" className="link-btn" aria-expanded={logging} onClick={() => setLogging((v) => !v)}>{t("network.log_sighting")}</button>
          </div>
          {logging && (
            <SightingForm
              initialSuspect={selected ?? ""}
              onLogged={() => setSightingsVersion((n) => n + 1)}
              onClose={() => setLogging(false)}
            />
          )}
          {sightings.length > 0 && (
            <>
              <div className="ranked-list">
                {sightings.map((s, i) => (
                  <button
                    key={`${s.suspect}-${i}`}
                    type="button"
                    className="ranked-row"
                    style={{ gridTemplateColumns: "1fr auto" }}
                    onClick={() => void expand(s.suspect, "person")}
                  >
                    <span style={{ gridColumn: "1/3", fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.suspect}</span>
                    <span className="hint" style={{ gridColumn: "1/2", fontSize: "0.75rem" }}>{s.zone}</span>
                    {s.entered_by
                      ? <span className="hint" style={{ fontSize: "0.75rem" }} title={s.entered_by}>manual</span>
                      : <span style={{ fontSize: "0.75rem", color: s.confidence > 0.8 ? "var(--green)" : "var(--amber)" }}>{Math.round(s.confidence * 100)}%</span>}
                  </button>
                ))}
              </div>
            </>
          )}
        </aside>
      </div>
    </main>
  );
}

const TYPE_COLORS: Record<string, string> = {
  person: "#f0b46c", phone: "#88c6df", fir: "#aebac0",
  financial_account: "#dcb0d4", organization: "#8bd6ac",
  location: "#ebd477", vehicle: "#a5b9c0", event: "#e99b8c",
};

function mergeGraphs(a: GraphElements, b: GraphElements): GraphElements {
  const nodeIds = new Set(a.nodes.map((n) => n.data.id));
  const nodes = [...a.nodes];
  b.nodes.forEach((n) => {
    if (!nodeIds.has(n.data.id)) {
      nodes.push(n);
      nodeIds.add(n.data.id);
    }
  });
  const edgeIds = new Set(a.edges.map((e) => e.data.id));
  const edges = [...a.edges];
  b.edges.forEach((e) => {
    if (!edgeIds.has(e.data.id)) {
      edges.push(e);
      edgeIds.add(e.data.id);
    }
  });
  return { nodes, edges };
}
