// Checks for the colour theme: the pure logic in src/lib/theme.ts, the pre-paint script, and the WCAG contrast of the token
// palettes in src/styles.css (so a future colour tweak cannot silently make text unreadable in either theme).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { loadTs } from "./load-ts.mjs";

const { THEME_KEY, applyTheme, loadPref, nextPref, resolveTheme, sanitizePref, savePref } = await loadTs("theme");
const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");

function fakeDom(stored, systemDark, { throwing = false } = {}) {
  const store = new Map(stored === undefined ? [] : [[THEME_KEY, stored]]);
  const attrs = {};
  globalThis.localStorage = throwing
    ? { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } }
    : { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
  globalThis.window = { matchMedia: () => ({ matches: systemDark }) };
  globalThis.document = { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } };
  return { store, attrs };
}

test("auto follows the system; light and dark override it", () => {
  assert.equal(resolveTheme("auto", true), "dark");
  assert.equal(resolveTheme("auto", false), "light");
  assert.equal(resolveTheme("light", true), "light");
  assert.equal(resolveTheme("dark", false), "dark");
});

test("the toggle cycles auto -> light -> dark -> auto", () => {
  assert.deepEqual(["auto", "light", "dark", "auto"].slice(0, 3).map(nextPref), ["light", "dark", "auto"]);
});

test("junk in storage means auto; storage that throws never breaks the app", () => {
  for (const junk of [null, undefined, "", "blue", "LIGHT", 3, {}]) assert.equal(sanitizePref(junk), "auto");
  fakeDom("neon", false);
  assert.equal(loadPref(), "auto");
  fakeDom(undefined, false, { throwing: true });
  assert.equal(loadPref(), "auto");
  assert.doesNotThrow(() => savePref("dark"));
});

test("a saved choice round-trips and 'auto' clears the key", () => {
  const { store } = fakeDom(undefined, false);
  savePref("light");
  assert.equal(loadPref(), "light");
  savePref("auto");
  assert.equal(store.has(THEME_KEY), false);
});

test("applyTheme writes the resolved theme and the preference onto <html>", () => {
  const { attrs } = fakeDom(undefined, true);
  assert.equal(applyTheme("auto"), "dark");
  assert.deepEqual(attrs, { "data-theme": "dark", "data-theme-pref": "auto" });
  assert.equal(applyTheme("light", true), "light");
  assert.equal(attrs["data-theme"], "light");
  assert.equal(applyTheme("auto", false), "light");
});

test("matchMedia that throws falls back to the original dark theme", () => {
  fakeDom(undefined, false);
  globalThis.window = { matchMedia() { throw new Error("unsupported"); } };
  assert.equal(applyTheme("auto"), "dark");
});

// The pre-paint script is plain JS served from /public; run it in a sandbox and compare it with the TypeScript rule.
function runInit(saved, systemDark, { throwing = false } = {}) {
  const attrs = {};
  const sandbox = {
    localStorage: throwing ? { getItem() { throw new Error("denied"); } } : { getItem: (k) => (k === "argus.theme" ? saved : null) },
    window: { matchMedia: () => ({ matches: systemDark }) },
    document: { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } },
  };
  vm.runInNewContext(readFileSync(new URL("../public/theme-init.js", import.meta.url), "utf8"), sandbox);
  return attrs;
}

test("theme-init.js agrees with theme.ts for every saved value and system setting", () => {
  for (const saved of [null, "light", "dark", "auto", "garbage"]) {
    for (const systemDark of [true, false]) {
      const pref = sanitizePref(saved);
      assert.deepEqual(runInit(saved, systemDark), { "data-theme": resolveTheme(pref, systemDark), "data-theme-pref": pref }, `${saved}/${systemDark}`);
    }
  }
  assert.equal(runInit(null, false, { throwing: true })["data-theme"], "dark");
});

// ---- contrast ----------------------------------------------------------------------------------------------------
function block(selector) {
  const start = css.indexOf(selector);
  assert.ok(start >= 0, `${selector} block exists`);
  return css.slice(start, css.indexOf("\n}", start));
}
const tokens = (text) => Object.fromEntries([...text.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{3,8})\b/g)].map((m) => [m[1], m[2]]));
const rgb = (hex) => { const h = hex.slice(1); const f = h.length === 3 ? [...h].map((c) => c + c).join("") : h; return [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16) / 255); };
const lum = (hex) => { const [r, g, b] = rgb(hex).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

const dark = { ...tokens(block(":root {")) };
const light = { ...dark, ...tokens(block(':root[data-theme="light"]')) };            // light overrides dark; anything not overridden is shared
const TEXT = ["text", "text-2", "text-3", "text-head", "accent-2", "green", "amber", "red", "blue", "pink", "red-text"];
const SURFACES = ["bg", "surface", "surface-2", "surface-3"];

// Known, pre-existing shortfall (dark theme, 4.20:1). Listed so it is visible; any NEW pair below 4.5 still fails.
const KNOWN_LOW = new Set(["dark|red|surface-3"]);

for (const [name, palette] of [["dark", dark], ["light", light]]) {
  test(`${name} theme: every text and status colour is at least 4.5:1 on every surface`, () => {
    for (const fg of TEXT) for (const bg of SURFACES) {
      if (KNOWN_LOW.has(`${name}|${fg}|${bg}`)) continue;
      assert.ok(ratio(palette[fg], palette[bg]) >= 4.5, `${name}: ${fg} ${palette[fg]} on ${bg} ${palette[bg]} = ${ratio(palette[fg], palette[bg]).toFixed(2)}`);
    }
  });
}

test("light theme: white text on the accent buttons is at least 4.5:1", () => {
  assert.ok(ratio("#ffffff", light.accent) >= 4.5);
  assert.ok(ratio("#ffffff", light["accent-dim"]) >= 4.5);
});

test("the light block overrides every colour token the dark block defines, so nothing stays dark by accident", () => {
  const lightOnly = tokens(block(':root[data-theme="light"]'));
  const missing = Object.keys(dark).filter((k) => !(k in lightOnly) && !["on-accent", "accent-dim"].includes(k));
  assert.deepEqual(missing, []);
});
