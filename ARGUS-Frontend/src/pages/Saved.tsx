import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import {
  addWatchlistItem, createWatchlist, deleteSavedSearch, deleteWatchlist, getWatchlist, listSavedSearches, listWatchlists, removeWatchlistItem, runSavedSearch, updateSavedSearch,
} from "../lib/api";
import { relativeTime } from "../lib/format";
import { usePageTitle } from "../lib/usePageTitle";
import type { SavedSearch, SavedSearchRun, Watchlist, WatchlistItem } from "../types";
import { useT } from "../i18n";

const TYPES = ["person", "phone", "financial_account", "vehicle", "fir", "organization", "location"];

export default function Saved() {
  const t = useT();
  usePageTitle(t("saved.title"));
  const [tab, setTab] = useState<"searches" | "lists">("searches");
  const [searches, setSearches] = useState<SavedSearch[]>([]);
  const [runs, setRuns] = useState<Record<string, SavedSearchRun>>({});
  const [lists, setLists] = useState<Watchlist[]>([]);
  const [open, setOpen] = useState<{ id: string; name: string; items: WatchlistItem[] } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [listName, setListName] = useState("");
  const [listDesc, setListDesc] = useState("");
  const [item, setItem] = useState({ type: "person", value: "", note: "" });
  const fail = (e: unknown) => setMsg({ ok: false, text: e instanceof Error ? e.message : "Request failed." });

  const loadSearches = useCallback(() => { listSavedSearches().then(setSearches).catch(fail); }, []);
  const loadLists = useCallback(() => { listWatchlists().then(setLists).catch(fail); }, []);
  useEffect(() => { loadSearches(); loadLists(); }, [loadSearches, loadLists]);
  const openList = (id: string) => getWatchlist(id).then((w) => setOpen({ id: w.watchlist_id, name: w.name, items: w.items })).catch(fail);

  return (
    <main>
      <PageHeader eyebrow={t("nav.section_investigate")} title={t("saved.title")}>{t("saved.subtitle")}</PageHeader>
      <div className="tab-bar">
        {(["searches", "lists"] as const).map((k) => <button key={k} type="button" className={`tab ${tab === k ? "tab-active" : ""}`} onClick={() => { setTab(k); setOpen(null); }}>{t(k === "searches" ? "saved.tab_searches" : "saved.tab_lists")}</button>)}
      </div>
      {msg && <p className={msg.ok ? "hint" : "error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}

      {tab === "searches" && (
        <section className="card">
          {!searches.length && <p className="hint">{t("saved.none_searches")}</p>}
          <div className="case-list">
            {searches.map((s) => {
              const run = runs[s.search_id];
              return (
                <div key={s.search_id} className="case-row" style={{ cursor: "default", flexWrap: "wrap" }}>
                  <div className="case-row-info">
                    <Link className="case-row-title" to={`/search?q=${encodeURIComponent(s.query)}`}>{s.name}</Link>
                    <span className="case-row-meta">“{s.query}” · {s.last_run_at ? t("saved.last_run", { when: relativeTime(s.last_run_at), n: s.last_count ?? 0 }) : t("saved.never")}</span>
                    {run && <span className="hint" role="status">{t("saved.run_result", { n: run.count, new: run.new_count })}{run.results.filter((r) => r.is_new).slice(0, 5).map((r) => ` · ${r.fir_id}`).join("")}</span>}
                  </div>
                  <div className="user-actions">
                    <label className="checkbox-row" style={{ margin: 0 }}><input type="checkbox" checked={s.notify} onChange={(e) => void updateSavedSearch(s.search_id, { notify: e.target.checked }).then(loadSearches).catch(fail)} />{s.notify ? t("saved.notify_on") : t("saved.notify_off")}</label>
                    <button type="button" className="link-btn" onClick={() => void runSavedSearch(s.search_id).then((r) => { setRuns((x) => ({ ...x, [s.search_id]: r })); loadSearches(); }).catch(fail)}>{t("saved.run")}</button>
                    <button type="button" className="link-btn" onClick={() => { if (window.confirm(t("saved.confirm_delete"))) void deleteSavedSearch(s.search_id).then(loadSearches).catch(fail); }}>{t("saved.delete")}</button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {tab === "lists" && !open && (
        <section className="grid-2">
          <div className="card">
            <h2 className="card-heading">{t("saved.new_list")}</h2>
            <form onSubmit={(e: FormEvent) => { e.preventDefault(); setMsg(null); void createWatchlist(listName.trim(), listDesc.trim()).then(() => { setListName(""); setListDesc(""); loadLists(); }).catch(fail); }}>
              <label>{t("saved.list_name")}<input value={listName} onChange={(e) => setListName(e.target.value)} required maxLength={100} /></label>
              <label>{t("saved.list_desc")}<input value={listDesc} onChange={(e) => setListDesc(e.target.value)} maxLength={300} /></label>
              <button>{t("saved.create_list")}</button>
            </form>
            <p className="hint">{t("saved.watchlist_hint")}</p>
          </div>
          <div className="card">
            {!lists.length && <p className="hint">{t("saved.none_lists")}</p>}
            <div className="case-list">
              {lists.map((l) => (
                <div key={l.watchlist_id} className="case-row" style={{ cursor: "default" }}>
                  <div className="case-row-info"><button type="button" className="link-btn case-row-title" onClick={() => void openList(l.watchlist_id)}>{l.name}</button><span className="case-row-meta">{t("saved.items", { n: l.items })}{l.description ? ` · ${l.description}` : ""}</span></div>
                  <button type="button" className="link-btn" onClick={() => { if (window.confirm(t("saved.confirm_delete"))) void deleteWatchlist(l.watchlist_id).then(loadLists).catch(fail); }}>{t("saved.delete")}</button>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {tab === "lists" && open && (
        <section className="card">
          <div className="card-title"><h2 className="card-heading">{open.name}</h2><button type="button" className="link-btn" onClick={() => { setOpen(null); loadLists(); }}>{t("saved.back")}</button></div>
          <form className="merge-form" onSubmit={(e: FormEvent) => { e.preventDefault(); setMsg(null); void addWatchlistItem(open.id, item.type, item.value.trim(), item.note.trim()).then(() => { setItem({ ...item, value: "", note: "" }); return openList(open.id); }).catch(fail); }}>
            <label>{t("saved.entity_type")}<select value={item.type} onChange={(e) => setItem({ ...item, type: e.target.value })}>{TYPES.map((x) => <option key={x} value={x}>{x.replace("_", " ")}</option>)}</select></label>
            <label>{t("saved.entity_value")}<input value={item.value} onChange={(e) => setItem({ ...item, value: e.target.value })} required maxLength={200} /></label>
            <label>{t("saved.note")}<input value={item.note} onChange={(e) => setItem({ ...item, note: e.target.value })} maxLength={300} /></label>
            <button>{t("saved.add_item")}</button>
          </form>
          {!open.items.length && <p className="hint">{t("saved.no_items")}</p>}
          <div className="case-list">
            {open.items.map((i) => (
              <div key={i.item_id} className="case-row" style={{ cursor: "default" }}>
                <span className={`type-dot type-${i.entity_type}`} />
                <div className="case-row-info"><Link className="case-row-title" to={`/entity/${i.entity_type}/${encodeURIComponent(i.entity_value)}`}>{i.entity_value}</Link><span className="case-row-meta">{i.entity_type.replace("_", " ")}{i.note ? ` · ${i.note}` : ""}</span></div>
                <button type="button" className="link-btn" onClick={() => void removeWatchlistItem(open.id, i.item_id).then(() => openList(open.id)).catch(fail)}>{t("saved.remove")}</button>
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
