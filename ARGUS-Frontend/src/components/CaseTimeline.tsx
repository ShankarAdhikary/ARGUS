import { describeEvent, type CaseEvent } from "../lib/caseLifecycle";
import { caseTimeline } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import { useT, type TKey } from "../i18n";
import { useMemo, useState } from "react";

/** Everything that happened on the case, newest first. Event text never contains note content. */
export default function CaseTimeline({ caseId, justification, refreshKey }: { caseId: string; justification?: string; refreshKey?: number }) {
  const t = useT();
  const [eventFilter, setEventFilter] = useState("all");
  const [actorFilter, setActorFilter] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [selectedEvent, setSelectedEvent] = useState<CaseEvent | null>(null);
  const events = useAsync(() => caseTimeline(caseId, justification).then((r) => (void refreshKey, r)));
  const rows = (events.data ?? []) as CaseEvent[];
  const eventTypes = [...new Set(rows.map((event) => event.event_type))].sort();
  const filtered = useMemo(() => rows.filter((event) => {
    const date = event.occurred_at.slice(0, 10);
    return (eventFilter === "all" || event.event_type === eventFilter)
      && (!actorFilter.trim() || event.actor.toLowerCase().includes(actorFilter.trim().toLowerCase()))
      && (!fromDate || date >= fromDate)
      && (!toDate || date <= toDate);
  }), [rows, eventFilter, actorFilter, fromDate, toDate]);
  if (events.loading && !events.data) return <div className="skeleton-row" style={{ height: 120 }} aria-busy="true" />;
  if (events.error) return <p className="error" role="alert">{events.error} <button type="button" className="link-btn" onClick={events.reload}>{t("common.retry")}</button></p>;
  if (!rows.length) return <p className="hint">{t("lifecycle.timeline_empty")}</p>;

  function resetFilters() {
    setEventFilter("all");
    setActorFilter("");
    setFromDate("");
    setToDate("");
  }

  return (
    <div className="unified-timeline">
      <div className="timeline-intro">
        <div>
          <p className="section-label">Unified investigation timeline</p>
          <p className="hint">Case actions, evidence, decisions, deadlines and analyst activity in one chronological view.</p>
        </div>
        <span className="timeline-count">{filtered.length} of {rows.length} events</span>
      </div>
      <div className="timeline-filters" role="search" aria-label="Filter timeline">
        <label>Event type
          <select value={eventFilter} onChange={(e) => setEventFilter(e.target.value)}>
            <option value="all">All activity</option>
            {eventTypes.map((type) => <option key={type} value={type}>{formatEventType(type)}</option>)}
          </select>
        </label>
        <label>Actor
          <input value={actorFilter} onChange={(e) => setActorFilter(e.target.value)} placeholder="Search officer" />
        </label>
        <label>From
          <input type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
        </label>
        <label>To
          <input type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
        </label>
        {(eventFilter !== "all" || actorFilter || fromDate || toDate) && <button type="button" className="link-btn timeline-clear" onClick={resetFilters}>Clear filters</button>}
      </div>
      <p className="timeline-lead-notice">Investigative record · verify findings against the original source before taking action.</p>
      {!filtered.length ? <p className="hint timeline-empty-filter">No timeline events match these filters.</p> : (
      <ol className="timeline-list" aria-label={t("lifecycle.tab_timeline")}>
      {filtered.map((e) => {
        const { key, params } = describeEvent(e);
        const label = (v: string) => (v === "open" || v === "under_review" || v === "closed" ? t(`lifecycle.status_${v}` as TKey) : ["low", "normal", "high", "urgent"].includes(v) ? t(`lifecycle.priority_${v}` as TKey) : v);
        const text = t(key as TKey, { ...params, from: label(params.from ?? ""), to: label(params.to ?? "") });
        return (
          <li key={e.event_id}>
            <div className="timeline-marker" aria-hidden="true" />
            <div className="timeline-event">
              <div className="timeline-event-head">
                <span className={`timeline-kind timeline-kind-${eventGroup(e.event_type)}`}>{formatEventType(e.event_type)}</span>
                <time dateTime={e.occurred_at} className="hint">{new Date(e.occurred_at).toLocaleString()}</time>
              </div>
              <span><strong>{e.actor}</strong> · {text}{params.reason ? ` — ${params.reason}` : ""}</span>
              <button type="button" className="timeline-source-btn" onClick={() => setSelectedEvent(e)}>
                {Object.keys(e.detail ?? {}).length ? "View source details" : "View event record"} →
              </button>
            </div>
          </li>
        );
      })}
    </ol>
      )}
      {selectedEvent && <SourceDrawer event={selectedEvent} onClose={() => setSelectedEvent(null)} />}
    </div>
  );
}

function SourceDrawer({ event, onClose }: { event: CaseEvent; onClose: () => void }) {
  const { key, params } = describeEvent(event);
  const detailEntries = Object.entries(event.detail ?? {}).filter(([, value]) => value !== null && value !== "");
  const rawSourceId = event.detail?.source_record_id ?? event.detail?.file_id ?? event.detail?.fir_number ?? event.detail?.transaction_id;
  const sourceId = rawSourceId === undefined || rawSourceId === null || rawSourceId === "" ? "" : String(rawSourceId);
  const sourceType = String(event.detail?.source_type ?? inferSourceType(event.event_type));
  return (
    <aside className="source-drawer" aria-label="Source details">
      <div className="source-drawer-head">
        <div>
          <p className="section-label">Source record</p>
          <h2>{formatEventType(event.event_type)}</h2>
        </div>
        <button type="button" className="link-btn" onClick={onClose} aria-label="Close source details">Close</button>
      </div>
      <p className="timeline-lead-notice">Investigative lead — verify against the original source before use.</p>
      <dl className="source-summary">
        <div><dt>Recorded</dt><dd>{new Date(event.occurred_at).toLocaleString()}</dd></div>
        <div><dt>Recorded by</dt><dd>{event.actor}</dd></div>
        <div><dt>Event</dt><dd>{key.replace("lifecycle.", "").replaceAll("_", " ")}{params.reason ? ` · ${params.reason}` : ""}</dd></div>
        {sourceType && <div><dt>Source type</dt><dd>{String(sourceType).replaceAll("_", " ")}</dd></div>}
        {sourceId && <div><dt>Source ID</dt><dd><code>{String(sourceId)}</code></dd></div>}
      </dl>
      <h3>Recorded fields</h3>
      {detailEntries.length ? (
        <dl className="source-fields">
          {detailEntries.map(([name, value]) => <div key={name}><dt>{formatField(name)}</dt><dd>{formatDetailValue(value)}</dd></div>)}
        </dl>
      ) : <p className="hint">No additional source fields were recorded for this event.</p>}
      <p className="hint source-drawer-foot">Opening this record does not confirm the finding. Use the original FIR, CDR, transaction, surveillance record, or evidence file for verification.</p>
    </aside>
  );
}

function formatEventType(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatField(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function eventGroup(value: string): string {
  if (value.startsWith("evidence")) return "evidence";
  if (value.startsWith("deadline") || value === "diary_entry") return "planning";
  if (value.startsWith("merge") || value === "entity_pinned") return "analysis";
  if (value === "note_added" || value === "report_exported") return "review";
  return "case";
}

function inferSourceType(eventType: string): string {
  if (eventType.startsWith("evidence")) return "evidence file";
  if (eventType.startsWith("deadline") || eventType === "diary_entry") return "case planning";
  if (eventType === "note_added") return "investigative note";
  if (eventType === "report_exported") return "generated report";
  return "case event";
}

function formatDetailValue(value: unknown): string {
  if (typeof value === "object") {
    try { return JSON.stringify(value); } catch { return String(value); }
  }
  return String(value);
}
