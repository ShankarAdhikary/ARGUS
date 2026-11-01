import { FormEvent, useEffect, useMemo, useState } from "react";
import { CircleMarker, GeoJSON, MapContainer, Popup, TileLayer, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import districts from "../assets/india_districts.geojson?url";
import ErrorBoundary from "../components/ErrorBoundary";
import LeadNotice from "../components/LeadNotice";
import PageHeader from "../components/PageHeader";
import Skeleton from "../components/Skeleton";
import { hotspotCategories, hotspotPoints, riskForecast, type HotspotPlace } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useAsync } from "../lib/useAsync";
import { usePageTitle } from "../lib/usePageTitle";
import type { FeatureCollection } from "geojson";
import { useT } from "../i18n";

/** Leaflet paints with colour strings, so resolve the theme's CSS variables at render time (dark-mode safe). */
function themeColour(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function useDistrictLayer() {
  return useAsync<FeatureCollection>(() => fetch(districts).then((r) => {
    if (!r.ok) throw new Error(`District map failed to load (${r.status})`);
    return r.json();
  }));
}

const TYPE_LABEL = (c: string) => (c === "WOMEN_SAFETY" ? "Women safety (all types)" : c.replace(/_/g, " ").toLowerCase().replace(/^\w/, (m) => m.toUpperCase()));

function FitTo({ places, focus }: { places: HotspotPlace[]; focus: HotspotPlace | null }) {
  const map = useMap();
  useEffect(() => {
    if (focus) { map.flyTo([focus.lat, focus.lon], Math.max(map.getZoom(), 12), { duration: 0.6 }); return; }
    if (!places.length) return;
    map.fitBounds(places.map((p) => [p.lat, p.lon] as [number, number]), { padding: [40, 40], maxZoom: 11 });
  }, [map, places, focus]);
  return null;
}

function HotspotMap() {
  const t = useT();
  const [category, setCategory] = useState("WOMEN_SAFETY");
  const [focus, setFocus] = useState<HotspotPlace | null>(null);
  const hs = useAsync(() => hotspotPoints(category));
  const cats = useAsync(hotspotCategories);
  const base = useDistrictLayer();
  const colour = useMemo(() => ({ high: themeColour("--red", "#ef4444"), medium: themeColour("--amber", "#f59e0b"), low: themeColour("--blue", "#38bdf8") }), []);
  const outline = useMemo(() => ({ color: themeColour("--border-2", "#888"), weight: 0.5, fillOpacity: 0 }), []);
  const places = hs.data?.places ?? [];
  const empty = hs.data && places.length === 0;
  const peak = Math.max(1, ...places.map((p) => p.count));
  const radius = (n: number) => 5 + 11 * Math.sqrt(n / peak);

  useEffect(() => { hs.reload(); }, [category]); // eslint-disable-line react-hooks/exhaustive-deps
  function pick(c: string) { setCategory(c); setFocus(null); }

  return (
    <section className="card geo-map-card" aria-labelledby="geo-map-h">
      <div className="card-title">
        <h2 id="geo-map-h" className="card-heading">{t("shell.geo_hotspots")}</h2>
        <span className="geo-legend" aria-label="Legend">
          {(["high", "medium", "low"] as const).map((l) => (
            <span key={l} className="chip"><span className="geo-swatch" style={{ background: colour[l], borderRadius: "50%" }} /> {l}</span>
          ))}
        </span>
      </div>
      <label className="hint" style={{ display: "inline-block", marginBottom: 8 }}>{t("shell.geo_type")}{" "}
        <select value={category} onChange={(e) => pick(e.target.value)} aria-label="Offence type">
          {(cats.data ?? [{ category: "WOMEN_SAFETY", count: 0 }]).map((c) => <option key={c.category} value={c.category}>{TYPE_LABEL(c.category)} ({c.count})</option>)}
        </select>
      </label>
      {(hs.loading && !hs.data) && <Skeleton rows={6} />}
      {hs.error && (
        <div className="panel-error" role="alert">
          <span>Couldn't load hotspots: {hs.error}</span>
          <button type="button" className="link-btn" onClick={hs.reload}>{t("shell.retry")}</button>
        </div>
      )}
      {empty && <p className="hint">{t("shell.geo_none")}</p>}
      <div className="geo-map" role="application" aria-label="Map of FIR hotspots by place">
        <MapContainer center={[22.5, 79]} zoom={5} scrollWheelZoom style={{ height: "100%", width: "100%" }}>
          <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {base.data && <GeoJSON data={base.data} style={() => outline} />}
          <FitTo places={places} focus={focus} />
          {/* draw small places last so a busy place never hides a quiet one beneath it */}
          {[...places].sort((a, b) => b.count - a.count).map((p) => (
            <CircleMarker key={`${p.lat},${p.lon}`} center={[p.lat, p.lon]} radius={radius(p.count)}
              pathOptions={{ color: colour[p.tier], fillColor: colour[p.tier], fillOpacity: p.precision === "district" ? 0.25 : 0.6, weight: p.precision === "district" ? 2 : 1, dashArray: p.precision === "district" ? "4 3" : undefined }}>
              <Popup>
                <strong>{p.name ?? `${p.lat.toFixed(3)}, ${p.lon.toFixed(3)}`}</strong><br />
                {p.count} FIR{p.count === 1 ? "" : "s"} · {p.tier} hotspot<br />
                {p.types.map((t) => `${TYPE_LABEL(t.type)} ×${t.count}`).join(", ") || "type not recorded"}<br />
                {p.jurisdictions.join(", ")}{p.latest ? ` · latest ${p.latest}` : ""}<br />
                <em>{p.precision_note}</em>
              </Popup>
            </CircleMarker>
          ))}
        </MapContainer>
      </div>
      {hs.data && !empty && (
        <>
          <p className="lead-note">{hs.data.properties.firs} geocoded FIRs at {hs.data.properties.places} places. {hs.data.properties.explanation}</p>
          <ol className="geo-forecast-list" aria-label={t("shell.geo_busiest")}>
            {places.slice(0, 8).map((p) => (
              <li key={`${p.lat},${p.lon}`}>
                <button type="button" className="link-btn" onClick={() => setFocus(p)}>
                  <strong>{p.name ?? `${p.lat.toFixed(3)}, ${p.lon.toFixed(3)}`}</strong>
                </button>{" "}
                <span className="hint">{p.count} FIR{p.count === 1 ? "" : "s"} · {p.tier} · {p.types.slice(0, 2).map((t) => TYPE_LABEL(t.type)).join(", ")}{p.precision === "district" ? " · approximate" : ""}</span>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function ForecastPanel({ initial }: { initial: string }) {
  const t = useT();
  const [input, setInput] = useState(initial);
  const [target, setTarget] = useState(initial);
  const forecast = useAsync(() => (target ? riskForecast(target) : Promise.resolve(null)));
  // Re-run when the submitted jurisdiction changes.
  const [lastTarget, setLastTarget] = useState(target);
  if (lastTarget !== target) {
    setLastTarget(target);
    forecast.reload();
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    setTarget(input.trim());
  }
  return (
    <section className="card" aria-labelledby="geo-forecast-h">
      <h2 id="geo-forecast-h" className="card-heading">{t("shell.geo_forecast")}</h2>
      <form onSubmit={submit} className="quick-search-bar" role="search">
        <input aria-label="Jurisdiction" value={input} onChange={(e) => setInput(e.target.value)} placeholder="Jurisdiction, e.g. Central District" />
        <button disabled={!input.trim()}>{t("shell.geo_forecast_btn")}</button>
      </form>
      {!target && <p className="hint" style={{ marginTop: 10 }}>{t("shell.geo_forecast_hint")}</p>}
      {forecast.loading && target && <Skeleton rows={4} />}
      {forecast.error && (
        <div className="panel-error" role="alert" style={{ marginTop: 10 }}>
          <span>{/^No data/.test(forecast.error) ? t("shell.geo_forecast_none", { name: target }) : forecast.error}</span>
          <button type="button" className="link-btn" onClick={forecast.reload}>Retry</button>
        </div>
      )}
      {forecast.data && !forecast.error && (
        <>
          <p className="hint" style={{ margin: "10px 0" }}>
            {forecast.data.jurisdiction} baseline risk {forecast.data.source_risk} · confidence {Math.round(forecast.data.confidence * 100)}%
          </p>
          {forecast.data.forecast.length === 0 && <p className="hint">No neighbouring jurisdiction shares suspects with this one.</p>}
          <ol className="geo-forecast-list">
            {forecast.data.forecast.map((r) => (
              <li key={r.jurisdiction}>
                <div className="wsrs-bar-head">
                  <strong>{r.jurisdiction}</strong>
                  <span className="wsrs-bar-score">+{r.score}</span>
                </div>
                <div className="wsrs-bar-track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={r.score} aria-label={`${r.jurisdiction} diffused risk`}>
                  <div className="wsrs-bar-fill" style={{ width: `${Math.min(r.score, 100)}%` }} />
                </div>
                <span className="hint">{r.explanation}</span>
              </li>
            ))}
          </ol>
          <p className="lead-note">Investigative lead — verify before use. {forecast.data.method}</p>
        </>
      )}
    </section>
  );
}

export default function GeographicRisk() {
  const t = useT();
  usePageTitle(t("geographic.title"));
  const { user } = useAuth();
  const canForecast = user?.role !== "investigator"; // the forecast names other jurisdictions
  return (
    <main>
      <PageHeader eyebrow={t("geographic.eyebrow")} title={t("geographic.title")}>
        {t("shell.geo_intro")}
      </PageHeader>
      <LeadNotice />
      <div className="geo-layout">
        <ErrorBoundary label="the hotspot map"><HotspotMap /></ErrorBoundary>
        <aside className="dash-col">
          {canForecast ? (
            <ErrorBoundary label="the forecast"><ForecastPanel initial="" /></ErrorBoundary>
          ) : (
            <section className="card"><p className="hint">{t("shell.geo_forecast_locked")}</p></section>
          )}
        </aside>
      </div>
    </main>
  );
}
