import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { THEME_KEY, applyTheme, loadPref, nextPref, resolveTheme, savePref, systemPrefersDark, type ResolvedTheme, type ThemePref } from "./theme";

interface ThemeValue { pref: ThemePref; resolved: ResolvedTheme; setPref: (p: ThemePref) => void; cycle: () => void }
const ThemeContext = createContext<ThemeValue | null>(null);

/** One theme state for the whole app (signed in or not). Applies instantly: no reload. */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<ThemePref>(loadPref);
  const [systemDark, setSystemDark] = useState(systemPrefersDark);

  useEffect(() => { applyTheme(pref, systemDark); }, [pref, systemDark]);

  // In "auto" the page follows the operating system as it changes (e.g. at sunset), and a choice made in another tab.
  useEffect(() => {
    let query: MediaQueryList | null = null;
    const onSystem = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    try {
      query = window.matchMedia("(prefers-color-scheme: dark)");
      query.addEventListener("change", onSystem);
    } catch { /* no matchMedia */ }
    const onStorage = (e: StorageEvent) => { if (e.key === THEME_KEY || e.key === null) setPrefState(loadPref()); };
    window.addEventListener("storage", onStorage);
    return () => { query?.removeEventListener("change", onSystem); window.removeEventListener("storage", onStorage); };
  }, []);

  const setPref = useCallback((p: ThemePref) => { savePref(p); setPrefState(p); }, []);
  const value = useMemo<ThemeValue>(
    () => ({ pref, resolved: resolveTheme(pref, systemDark), setPref, cycle: () => setPref(nextPref(pref)) }),
    [pref, systemDark, setPref],
  );
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside <ThemeProvider>");
  return ctx;
}
