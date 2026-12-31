import { FormEvent, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useI18n } from "../i18n";

const ROUTES = [
  { path: "/", key: "nav.dashboard" },
  { path: "/cases", key: "nav.cases" },
  { path: "/search", key: "nav.search" },
  { path: "/network", key: "nav.network" },
  { path: "/patterns", key: "nav.patterns" },
  { path: "/geo-risk", key: "nav.geographic_risk" },
  { path: "/alerts", key: "nav.alerts" },
  { path: "/ingestion", key: "nav.ingestion" },
  { path: "/admin", key: "nav.admin" },
] as const;

export default function WorkspaceBar({ sidebarHidden = false, onToggleSidebar, onOpenQuickSwitcher }: { sidebarHidden?: boolean; onToggleSidebar?: () => void; onOpenQuickSwitcher?: () => void }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const route = ROUTES.find(({ path }) => path === pathname) ?? ROUTES.find(({ path }) => path !== "/" && pathname.startsWith(`${path}/`));
  const inCase = pathname.startsWith("/cases/");

  function search(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) { inputRef.current?.focus(); return; }
    navigate(`/search?q=${encodeURIComponent(query.trim())}`);
    setQuery("");
  }

  return (
    <div className="workspace-bar">
      <div className="workspace-leading">
        {onToggleSidebar && <button type="button" className="workspace-sidebar-toggle" aria-label={t(sidebarHidden ? "nav.show_sidebar" : "nav.hide_sidebar")}
          aria-controls="main-nav" aria-expanded={!sidebarHidden} onClick={onToggleSidebar}>
          <span aria-hidden="true" className="workspace-sidebar-icon" />
          <span>{t(sidebarHidden ? "nav.show_sidebar" : "nav.hide_sidebar")}</span>
        </button>}
        <div className="workspace-crumbs" aria-label="Current location">
          <Link to="/">ARGUS</Link>
          <span aria-hidden="true">/</span>
          {inCase ? <Link to="/cases">{t("nav.cases")}</Link> : null}
          {inCase ? <span aria-hidden="true">/</span> : null}
          <strong>{inCase ? (pathname.endsWith("/report") ? "Report builder" : "Case workspace") : route ? t(route.key) : "Workspace"}</strong>
        </div>
      </div>
      <div className="workspace-tools">
      {onOpenQuickSwitcher && <button type="button" className="quick-switcher-trigger" onClick={onOpenQuickSwitcher} aria-label={t("quick.open")} aria-haspopup="dialog">
        <svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" aria-hidden="true"><rect x="2" y="2" width="7" height="7" rx="1.5"/><rect x="11" y="2" width="7" height="7" rx="1.5"/><rect x="2" y="11" width="7" height="7" rx="1.5"/><rect x="11" y="11" width="7" height="7" rx="1.5"/></svg>
        <span>{t("quick.open")}</span><kbd>Ctrl K</kbd>
      </button>}
      <form className="workspace-search" role="search" onSubmit={search}>
        <span aria-hidden="true" className="workspace-search-icon" />
        <input ref={inputRef} aria-label="Search FIR records" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search FIRs and names…" />
        <button type="submit" aria-label={query.trim() ? "Run search" : "Open search"}>↗</button>
      </form>
      </div>
    </div>
  );
}
