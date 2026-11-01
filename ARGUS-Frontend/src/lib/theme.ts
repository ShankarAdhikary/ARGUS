/**
 * Colour theme: "auto" follows the operating system, "light" and "dark" override it. The choice is a per-browser convenience
 * kept in localStorage; the resolved theme is written to <html data-theme>, which the stylesheet's token blocks key off.
 * public/theme-init.js applies the same rule before first paint.
 */
export type ThemePref = "auto" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

export const THEME_KEY = "argus.theme";
const CYCLE: ThemePref[] = ["auto", "light", "dark"];

export function sanitizePref(value: unknown): ThemePref {
  return value === "light" || value === "dark" ? value : "auto";
}

export function resolveTheme(pref: ThemePref, systemDark: boolean): ResolvedTheme {
  return pref === "auto" ? (systemDark ? "dark" : "light") : pref;
}

/** The next preference when the toggle is pressed: auto -> light -> dark -> auto. */
export function nextPref(pref: ThemePref): ThemePref {
  return CYCLE[(CYCLE.indexOf(pref) + 1) % CYCLE.length];
}

export function loadPref(): ThemePref {
  try {
    return sanitizePref(localStorage.getItem(THEME_KEY));
  } catch {
    return "auto";
  }
}

export function savePref(pref: ThemePref): void {
  try {
    if (pref === "auto") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, pref);
  } catch {
    /* storage unavailable (private mode): the choice lasts until the page is closed */
  }
}

export function systemPrefersDark(): boolean {
  try {
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  } catch {
    return true;                                  // the app has always been dark: keep that when the browser cannot say
  }
}

/** Write the theme onto <html> and return what was applied. */
export function applyTheme(pref: ThemePref, systemDark = systemPrefersDark()): ResolvedTheme {
  const resolved = resolveTheme(pref, systemDark);
  const root = document.documentElement;
  root.setAttribute("data-theme", resolved);
  root.setAttribute("data-theme-pref", pref);
  return resolved;
}
