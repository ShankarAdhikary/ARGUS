import { KeyboardEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useI18n } from "../i18n";
import { useAuth } from "../lib/auth";
import { SECTIONS } from "./Nav";

type Result = { to: string; label: string; group: string; icon?: ReactNode; search?: boolean };

export default function QuickSwitcher({ open, onOpen, onClose }: { open: boolean; onOpen: () => void; onClose: () => void }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (open) onClose(); else onOpen();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onOpen, onClose]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      previousFocus.current = document.activeElement as HTMLElement;
      setQuery("");
      setSelected(0);
      element.showModal();
      input.current?.focus();
    } else if (element.open) {
      element.close();
      previousFocus.current?.focus();
    }
  }, [open]);

  const routes = useMemo(() => SECTIONS.flatMap((section) => section.links
    .filter((link) => !("roles" in link) || (link.roles as readonly string[]).includes(user?.role ?? ""))
    .map((link) => ({ to: link.to, label: t(link.label), group: t(section.label), icon: link.icon }))), [t, user?.role]);
  const term = query.trim();
  const results: Result[] = routes.filter((route) => !term || `${route.label} ${route.group}`.toLocaleLowerCase().includes(term.toLocaleLowerCase()));
  if (term) results.push({ to: `/search?q=${encodeURIComponent(term)}`, label: t("quick.search_for", { query: term }), group: t("nav.search"), search: true });

  useEffect(() => {
    if (open) dialog.current?.querySelector<HTMLElement>(`#quick-result-${selected}`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, selected]);

  function choose(result: Result) {
    navigate(result.to);
    onClose();
  }

  function handleInputKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") { event.preventDefault(); setSelected((value) => Math.min(value + 1, results.length - 1)); }
    if (event.key === "ArrowUp") { event.preventDefault(); setSelected((value) => Math.max(value - 1, 0)); }
    if (event.key === "Enter" && results[selected]) { event.preventDefault(); choose(results[selected]); }
  }

  return (
    <dialog ref={dialog} className="quick-switcher" aria-label={t("quick.title")} onClose={onClose}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="quick-switcher-panel">
        <div className="quick-switcher-header">
          <svg viewBox="0 0 20 20" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5"/><path d="m12 12 5 5"/></svg>
          <input ref={input} type="search" role="combobox" aria-controls="quick-switcher-results" aria-expanded={open}
            aria-activedescendant={results[selected] ? `quick-result-${selected}` : undefined}
            aria-label={t("quick.input_label")} placeholder={t("quick.placeholder")}
            value={query} onChange={(event) => { setQuery(event.target.value); setSelected(0); }} onKeyDown={handleInputKey} />
          <button type="button" className="quick-switcher-close" onClick={onClose} aria-label={t("common.close")}>Esc</button>
        </div>
        <div className="quick-switcher-list" id="quick-switcher-results" role="listbox" aria-label={t("quick.results")}>
          {results.map((result, index) => (
            <button type="button" role="option" aria-selected={selected === index} id={`quick-result-${index}`}
              className={`quick-switcher-option${selected === index ? " is-selected" : ""}`}
              key={`${result.to}-${index}`} onMouseEnter={() => setSelected(index)} onClick={() => choose(result)}>
              <span className="quick-switcher-option-icon" aria-hidden="true">{result.icon ?? "⌕"}</span>
              <span className="quick-switcher-option-label">{result.label}</span>
              <span className="quick-switcher-option-group">{result.search ? t("quick.press_enter") : result.group}</span>
            </button>
          ))}
        </div>
        <div className="quick-switcher-footer"><span>{t("quick.hint")}</span><span>↑ ↓ · Enter · Esc</span></div>
      </div>
    </dialog>
  );
}
