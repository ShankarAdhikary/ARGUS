import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { TKey, useI18n } from "../i18n";
import { useTheme } from "../lib/useTheme";
import { alertsUnreadCount } from "../lib/api";

const Icons = {
  dashboard: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect x="1.5" y="1.5" width="5" height="5" rx="1.5"/><rect x="9.5" y="1.5" width="5" height="5" rx="1.5"/>
      <rect x="1.5" y="9.5" width="5" height="5" rx="1.5"/><rect x="9.5" y="9.5" width="5" height="5" rx="1.5"/>
    </svg>
  ),
  search: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
      <circle cx="6.5" cy="6.5" r="4"/><path d="M10 10l3.5 3.5"/>
    </svg>
  ),
  network: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
      <circle cx="8" cy="3.5" r="1.5"/><circle cx="3" cy="12.5" r="1.5"/><circle cx="13" cy="12.5" r="1.5"/>
      <path d="M8 5v3.5M6.6 10.8l-2 1.2M9.4 10.8l2 1.2"/>
    </svg>
  ),
  cases: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4.5 3h7a1 1 0 0 1 1 1v8.5a1 1 0 0 1-1 1h-7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/>
      <path d="M5.5 6.5h5M5.5 9h3.5"/>
    </svg>
  ),
  patterns: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="1.5,12 4.5,7.5 7.5,9.5 10.5,4.5 14,7"/>
      <path d="M10.5 4.5h3v3"/>
    </svg>
  ),
  alerts: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 1.5L1.5 13.5h13L8 1.5z"/><line x1="8" y1="6" x2="8" y2="9"/><circle cx="8" cy="11.5" r=".5" fill="currentColor"/>
    </svg>
  ),
  biometric: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
      <circle cx="8" cy="5.5" r="2.5"/><path d="M2 14c0-3 2.7-5.5 6-5.5s6 2.5 6 5.5"/>
    </svg>
  ),
  ingestion: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 1.5v9M5 7.5l3 3 3-3"/><path d="M2.5 13.5h11"/>
    </svg>
  ),
  admin: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="8" cy="8" r="2"/>
      <path d="M8 1.5v1M8 13.5v1M1.5 8h1M13.5 8h1M3.4 3.4l.7.7M11.9 11.9l.7.7M3.4 12.6l.7-.7M11.9 4.1l.7-.7"/>
    </svg>
  ),
  logout: (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 13.5H3.5a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1H6M10.5 11l3-3-3-3M13.5 8H6.5"/>
    </svg>
  ),
};

const ArgusLogo = () => (
  <svg className="sidebar-brand-eye" viewBox="0 0 28 28" fill="none">
    <circle cx="14" cy="14" r="12" stroke="currentColor" strokeOpacity=".25" strokeWidth="1"/>
    <circle cx="14" cy="14" r="8"  stroke="currentColor" strokeOpacity=".5" strokeWidth="1"/>
    <circle cx="14" cy="14" r="4"  stroke="currentColor" strokeWidth="1.2"/>
    <circle cx="14" cy="14" r="2"  fill="currentColor"/>
    <line x1="14" y1="2"  x2="14" y2="5"  stroke="currentColor" strokeOpacity=".5" strokeWidth="1"/>
    <line x1="14" y1="23" x2="14" y2="26" stroke="currentColor" strokeOpacity=".5" strokeWidth="1"/>
    <line x1="2"  y1="14" x2="5"  y2="14" stroke="currentColor" strokeOpacity=".5" strokeWidth="1"/>
    <line x1="23" y1="14" x2="26" y2="14" stroke="currentColor" strokeOpacity=".5" strokeWidth="1"/>
  </svg>
);

export const SECTIONS = [
  {
    id: "investigate",
    label: "nav.section_investigate" as TKey,
    links: [
      { to: "/",        label: "nav.dashboard" as TKey,       icon: Icons.dashboard, end: true },
      { to: "/search",  label: "nav.search" as TKey,          icon: Icons.search },
      { to: "/resolve", label: "nav.entity_resolution" as TKey, icon: Icons.search },
      { to: "/network", label: "nav.network" as TKey,     icon: Icons.network },
      { to: "/cases",   label: "nav.cases" as TKey,           icon: Icons.cases },
      { to: "/saved",   label: "nav.saved" as TKey,           icon: Icons.search },
    ],
  },
  {
    id: "intelligence",
    label: "nav.section_intelligence" as TKey,
    links: [
      { to: "/patterns", label: "nav.patterns" as TKey,       icon: Icons.patterns },
      { to: "/geo-risk", label: "nav.geographic_risk" as TKey, icon: Icons.network },
      { to: "/merges", label: "nav.merge_queue" as TKey, icon: Icons.search, roles: ["supervisor", "admin"] },
      { to: "/alerts",   label: "nav.alerts" as TKey,         icon: Icons.alerts },
      { to: "/analytics/wsrs", label: "nav.wsrs_leaderboard" as TKey, icon: Icons.patterns, roles: ["supervisor", "admin"] },
    ],
  },
  {
    id: "biometrics",
    label: "nav.biometrics" as TKey,
    links: [
      { to: "/hunt",     label: "nav.hunt" as TKey, icon: Icons.biometric },
      { to: "/biometric/fingerprint", label: "nav.fingerprint" as TKey, icon: Icons.biometric },
      { to: "/biometric/voiceprint", label: "nav.voiceprint" as TKey, icon: Icons.biometric },
    ],
  },
  {
    id: "operations",
    label: "nav.section_operations" as TKey,
    links: [
      { to: "/ingestion", label: "nav.ingestion" as TKey,     icon: Icons.ingestion, roles: ["investigator", "supervisor", "admin"] },
      { to: "/security", label: "nav.security" as TKey, icon: Icons.admin },
      { to: "/admin", label: "nav.admin" as TKey, icon: Icons.admin, roles: ["admin"] },
    ],
  },
];

const sectionForPath = (pathname: string) => SECTIONS.find((section) => section.links.some(({ to }) =>
  to === "/" ? pathname === "/" : pathname === to || pathname.startsWith(`${to}/`)))?.id;

export default function Nav({ hidden = false }: { hidden?: boolean }) {
  const { user, logout } = useAuth();
  const { t, lang, setLang } = useI18n();
  const { pref, cycle } = useTheme();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>(() => ({ [sectionForPath(location.pathname) ?? "investigate"]: true }));
  const [isMobile, setIsMobile] = useState(() => typeof window.matchMedia === "function" && window.matchMedia("(max-width: 768px)").matches);
  const menuButton = useRef<HTMLButtonElement>(null);
  const nav = useRef<HTMLElement>(null);
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(max-width: 768px)");
    const sync = () => setIsMobile(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  // Unread alert count for the badge; refreshed every minute and when you navigate (e.g. after reading them).
  useEffect(() => {
    if (!user) return;
    let alive = true;
    const load = () => alertsUnreadCount().then((r) => { if (alive) setUnread(r.unread); }).catch(() => undefined);
    load();
    const id = window.setInterval(load, 60_000);
    return () => { alive = false; window.clearInterval(id); };
  }, [user, location.pathname]);
  // Phones get a slide-in menu: close it after navigating, or on Escape.
  useEffect(() => {
    if (isMobile && open) menuButton.current?.focus();
    setOpen(false);
    const active = sectionForPath(location.pathname);
    if (active) setExpanded((current) => current[active] ? current : { ...current, [active]: true });
    // Close the menu after navigation; opening it does not change the route.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);
  useEffect(() => {
    if (nav.current) nav.current.inert = isMobile ? !open : hidden;
  }, [isMobile, open, hidden]);
  useEffect(() => {
    if (!isMobile || !open) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    nav.current?.querySelector<HTMLElement>(".sidebar-section-toggle")?.focus();
    return () => { document.body.style.overflow = previousOverflow; };
  }, [isMobile, open]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        menuButton.current?.focus();
      }
      if (e.key !== "Tab") return;
      const controls = Array.from(nav.current?.querySelectorAll<HTMLElement>("a[href], button:not([disabled])") ?? []);
      const first = controls[0], last = controls[controls.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
      if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  function signOut() {
    if (!logout()) window.location.replace("/"); // Leave the protected route before its pending requests can redirect to sign-in.
  }
  if (!user) return null;

  const initials = user.full_name
    .split(" ")
    .slice(0, 2)
    .map((n) => n[0])
    .join("")
    .toUpperCase();

  const roleColor: Record<string, string> = {
    admin: "var(--red)",
    supervisor: "var(--amber)",
    analyst: "var(--green)",
    investigator: "var(--accent-2)",
  };

  return (
    <>
      <div className="mobile-bar">
        <button ref={menuButton} type="button" className="mobile-menu-btn" aria-label={open ? t("nav.close_menu") : t("nav.open_menu")} aria-expanded={open} aria-controls="main-nav" onClick={() => setOpen((v) => !v)}>
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            {open ? <path d="M4 4l12 12M16 4L4 16" /> : <path d="M3 5h14M3 10h14M3 15h14" />}
          </svg>
        </button>
        <span className="mobile-brand">ARGUS</span>
      </div>
      {open && <div className="sidebar-backdrop" onClick={() => { setOpen(false); menuButton.current?.focus(); }} aria-hidden="true" />}
    <nav ref={nav} id="main-nav" className={`sidebar ${open ? "sidebar-open" : ""}`} aria-label="Main" aria-hidden={isMobile ? !open : hidden}>
      {/* Brand */}
      <div className="sidebar-brand">
        <div className="sidebar-brand-logo">
          <ArgusLogo />
          <div>
            <div className="sidebar-brand-mark">ARGUS</div>
            <span className="sidebar-brand-sub">Investigation workspace</span>
          </div>
        </div>
      </div>

      {/* Nav sections */}
      {SECTIONS.map((section) => {
        const visible = section.links.filter(
          (l) => !("roles" in l) || (l as { roles?: string[] }).roles?.includes(user.role)
        );
        if (!visible.length) return null;
        return (
          <div key={section.label} className="sidebar-section">
            <button type="button" className="sidebar-section-toggle" aria-expanded={Boolean(expanded[section.id])}
              aria-controls={`sidebar-${section.id}-links`}
              onClick={() => setExpanded((current) => ({ ...current, [section.id]: !current[section.id] }))}>
              <span>{t(section.label)}</span><span className="sidebar-section-chevron" aria-hidden="true" />
            </button>
            <div id={`sidebar-${section.id}-links`} className="sidebar-links" hidden={!expanded[section.id]}>
              {visible.map((l) => (
                <NavLink
                  key={l.to}
                  to={l.to}
                  end={"end" in l ? l.end : false}
                  className={({ isActive }) => isActive ? "sidebar-link active" : "sidebar-link"}
                >
                  {l.icon}
                  {t(l.label)}
                  {l.to === "/alerts" && unread > 0 && <span className="nav-badge" aria-label={`${unread} unread`}>{unread > 99 ? "99+" : unread}</span>}
                </NavLink>
              ))}
            </div>
          </div>
        );
      })}

      <div className="sidebar-section">
        <button type="button" className="sidebar-section-toggle" aria-expanded={Boolean(expanded.preferences)}
          aria-controls="sidebar-preferences-options"
          onClick={() => setExpanded((current) => ({ ...current, preferences: !current.preferences }))}>
          <span>{t("nav.preferences")}</span><span className="sidebar-section-chevron" aria-hidden="true" />
        </button>
        <div id="sidebar-preferences-options" className="sidebar-preferences" hidden={!expanded.preferences}>
      {/* Language: English is the default, Hindi is opt-in */}
      <button
        type="button"
        className="lang-toggle"
        onClick={() => setLang(lang === "en" ? "hi" : "en")}
        aria-label={t(lang === "en" ? "nav.switch_to_hindi" : "nav.switch_to_english")}
        title={t(lang === "en" ? "nav.switch_to_hindi" : "nav.switch_to_english")}
      >
        {t(lang === "en" ? "nav.switch_to_hindi" : "nav.switch_to_english")}
      </button>

      {/* Theme: follows the system until the officer picks one */}
      <button
        type="button"
        className="lang-toggle theme-toggle"
        onClick={cycle}
        aria-label={t("nav.theme_switch", { current: t(`nav.theme_${pref}` as "nav.theme_auto") })}
        title={t("nav.theme_switch", { current: t(`nav.theme_${pref}` as "nav.theme_auto") })}
      >
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {pref === "light" && <><circle cx="8" cy="8" r="3" /><path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M12.6 3.4l-1 1M4.4 11.6l-1 1" /></>}
          {pref === "dark" && <path d="M13 9.5A5.5 5.5 0 116.5 3 4.5 4.5 0 0013 9.5z" />}
          {pref === "auto" && <><circle cx="8" cy="8" r="5.5" /><path d="M8 2.5v11" /><path d="M8 2.5a5.5 5.5 0 010 11z" fill="currentColor" /></>}
        </svg>
        {t(`nav.theme_${pref}` as "nav.theme_auto")}
      </button>
        </div>
      </div>

      {/* User */}
      <div className="sidebar-user">
        <div className="sidebar-user-inner">
          <div className="sidebar-avatar">{initials}</div>
          <div>
            <div className="sidebar-user-name">{user.full_name}</div>
            <div className="sidebar-user-meta" style={{ color: roleColor[user.role] ?? "var(--text-3)" }}>
              {user.role}
            </div>
          </div>
        </div>
        <button className="sidebar-logout" onClick={signOut}>
          {Icons.logout}
          {t("nav.sign_out")}
        </button>
      </div>
    </nav>
    </>
  );
}
