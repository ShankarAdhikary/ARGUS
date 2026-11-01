// Applies the saved (or system) colour theme before first paint so there is no flash. Loaded from <head> as a plain script
// because the Content-Security-Policy forbids inline scripts. Keep in step with src/lib/theme.ts.
(function () {
  var theme = "dark", pref = "auto";
  try {
    var saved = localStorage.getItem("argus.theme");
    if (saved === "light" || saved === "dark") pref = saved;
    theme = pref === "auto" ? (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : pref;
  } catch (e) { /* storage or matchMedia unavailable: stay on the default dark theme */ }
  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-theme-pref", pref);
})();
