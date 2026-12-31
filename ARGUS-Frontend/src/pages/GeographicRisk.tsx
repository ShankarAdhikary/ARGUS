import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { GeoJSON, MapContainer, Marker, Popup, ScaleControl, useMap, ZoomControl } from "react-leaflet";
import { divIcon } from "leaflet";
import "leaflet/dist/leaflet.css";
import districts from "../assets/india_districts.geojson?url";
import ErrorBoundary from "../components/ErrorBoundary";
import LeadNotice from "../components/LeadNotice";
import PageHeader from "../components/PageHeader";
import Skeleton from "../components/Skeleton";
import { hotspotCategories, hotspotPoints, hotspots, riskForecast, type HotspotPlace } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useAsync } from "../lib/useAsync";
import { usePageTitle } from "../lib/usePageTitle";
import type { FeatureCollection } from "geojson";
import { useT } from "../i18n";

function useDistrictLayer() {
  return useAsync<FeatureCollection>(() => fetch(districts).then((r) => {
    if (!r.ok) throw new Error(`District map failed to load (${r.status})`);
    return r.json();
  }));
}

const TYPE_LABEL = (c: string) => (c === "WOMEN_SAFETY" ? "Women safety (all types)" : c.replace(/_/g, " ").toLowerCase().replace(/^\w/, (m) => m.toUpperCase()));

const INDIA_BOUNDS: [[number, number], [number, number]] = [[6.5, 68], [37.5, 98]];

function FitTo({ places, focus, resetKey, ready }: { places: HotspotPlace[]; focus: HotspotPlace | null; resetKey: number; ready: boolean }) {
  const map = useMap();
  useEffect(() => {
    if (!ready) return;
    let frame = 0;
    const fit = () => {
      if (!map.getContainer().clientWidth) return;
      map.invalidateSize({ pan: false, animate: false });
      const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      if (focus) {
        if (reduceMotion) map.setView([focus.lat, focus.lon], Math.max(map.getZoom(), 12), { animate: false });
        else map.flyTo([focus.lat, focus.lon], Math.max(map.getZoom(), 12), { duration: 0.6 });
      } else if (places.length === 1) {
        map.setView([places[0].lat, places[0].lon], 7, { animate: !reduceMotion });
      } else {
        map.fitBounds(places.length ? places.map((p) => [p.lat, p.lon] as [number, number]) : INDIA_BOUNDS,
          { padding: [32, 32], maxZoom: 9, animate: !reduceMotion });
      }
    };
    const schedule = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(fit); };
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(schedule);
    observer?.observe(map.getContainer());
    schedule();
    return () => { cancelAnimationFrame(frame); observer?.disconnect(); };
  }, [map, places, focus, resetKey, ready]);
  return null;
}

function HotspotMap() {
  const t = useT();
  const [category, setCategory] = useState("ALL");
  const [focus, setFocus] = useState<HotspotPlace | null>(null);
  const [layerMode, setLayerMode] = useState<"zones" | "points">("zones");
  const [resetKey, setResetKey] = useState(0);
  const previousCategory = useRef(category);
  const hs = useAsync(() => hotspotPoints(category));
  const density = useAsync(() => hotspots(category));
  const cats = useAsync(hotspotCategories);
  const base = useDistrictLayer();
  const colour = useMemo(() => ({ high: "#c74b42", medium: "#c58b3d", low: "#337f93" }), []);
  const pinIcons = useMemo(() => Object.fromEntries((["high", "medium", "low"] as const).map((tier) => [tier, {
    exact: divIcon({ className: `geo-pin geo-tier-${tier}`, html: '<span class="geo-pin-shape"></span><span class="geo-pin-dot"></span>', iconSize: [24, 30], iconAnchor: [12, 29], popupAnchor: [0, -27] }),
    approximate: divIcon({ className: `geo-pin geo-pin-approx geo-tier-${tier}`, html: '<span class="geo-pin-shape"></span><span class="geo-pin-dot"></span>', iconSize: [24, 30], iconAnchor: [12, 29], popupAnchor: [0, -27] }),
  }])) as Record<"high" | "medium" | "low", { exact: ReturnType<typeof divIcon>; approximate: ReturnType<typeof divIcon> }>, []);
  const outline = useMemo(() => ({ color: "#557681", weight: 0.8, fillColor: "#183642", fillOpacity: 0.8, className: "geo-district" }), []);
  const currentData = !hs.loading && !hs.error && hs.data?.properties.category === category ? hs.data : null;
  const places = useMemo(() => currentData?.places ?? [], [currentData]);
  const empty = currentData && places.length === 0;
  const currentZones = !density.loading && !density.error && density.data?.properties.category === category ? density.data : null;
  const zoneFeatures = useMemo(() => [...(currentZones?.features ?? [])].sort((a, b) =>
    ({ low: 0, medium: 1, high: 2 })[a.properties.level] - ({ low: 0, medium: 1, high: 2 })[b.properties.level]), [currentZones]);
  const showZones = layerMode === "zones" && zoneFeatures.length > 0;

  useEffect(() => {
    if (previousCategory.current !== category) {
      previousCategory.current = category;
      hs.reload();
      density.reload();
    }
  }, [category, hs.reload, density.reload]);
  function pick(c: string) { setCategory(c); setFocus(null); }
  function resetView() { setFocus(null); setResetKey((key) => key + 1); }

  return (
    <section className="card geo-map-card" aria-labelledby="geo-map-h">
      <div className="geo-map-heading">
        <div><span className="eyebrow">{t("geographic.map_eyebrow")}</span><h2 id="geo-map-h" className="card-heading">{t("geographic.map_title")}</h2></div>
        {currentData && <div className="geo-map-summary" aria-live="polite"><strong>{currentData.properties.places}</strong> {t(currentData.properties.places === 1 ? "geographic.place" : "geographic.places")} <span>·</span> <strong>{currentData.properties.firs}</strong> {t(currentData.properties.firs === 1 ? "geographic.fir" : "geographic.firs")}</div>}
      </div>
      <div className="geo-map-filters">
        <label className="geo-map-filter">{t("shell.geo_type")}
        <select value={category} onChange={(e) => pick(e.target.value)} aria-label={t("shell.geo_type")}>
          {(!cats.error && cats.data?.length ? cats.data : [{ category: "ALL", count: 0 }]).map((c) => <option key={c.category} value={c.category}>{c.category === "ALL" ? t("geographic.all_firs") : TYPE_LABEL(c.category)} ({c.count})</option>)}
        </select>
        </label>
        {cats.error && <button type="button" className="link-btn" onClick={cats.reload}>{t("geographic.retry_categories")}</button>}
      </div>
      <div className="geo-layer-switch" role="group" aria-label={t("geographic.layer_mode")}>
        <button type="button" aria-pressed={showZones} disabled={!zoneFeatures.length} onClick={() => setLayerMode("zones")}>{t("geographic.density_zones")}</button>
        <button type="button" aria-pressed={!showZones} onClick={() => setLayerMode("points")}>{t("geographic.filing_points")}</button>
      </div>
      <div className="geo-map" role="application" aria-label={t("geographic.map_title")}>
        <MapContainer center={[22.5, 79]} zoom={5} zoomControl={false} scrollWheelZoom={false} minZoom={3} maxZoom={14} style={{ height: "100%", width: "100%" }}>
          {base.data && <GeoJSON data={base.data} style={() => outline} />}
          {showZones && zoneFeatures.map((feature) => <GeoJSON key={`${category}-${feature.properties.level}`} data={feature}
            style={() => ({ color: colour[feature.properties.level], fillColor: colour[feature.properties.level], fillOpacity: feature.properties.level === "low" ? 0.12 : feature.properties.level === "medium" ? 0.2 : 0.29, weight: 1.3, opacity: 0.75, className: `geo-zone geo-zone-${feature.properties.level}` })}
            onEachFeature={(_feature, layer) => layer.bindTooltip(`${t(`geographic.${feature.properties.level}_density`)} · ${t("geographic.filing_locations_short")}`)} />)}
          <FitTo places={places} focus={focus} resetKey={resetKey} ready={!!currentData} />
          <ZoomControl position="topright" />
          <ScaleControl position="bottomright" imperial={false} />
          {/* A point is a filing location. Only the KDE layer represents an estimated area. */}
          {[...places].sort((a, b) => b.count - a.count).map((p) => (
            <Marker key={`${p.lat},${p.lon}`} position={[p.lat, p.lon]} title={`${p.name ?? `${p.lat.toFixed(3)}, ${p.lon.toFixed(3)}`} · ${p.count} ${t(p.count === 1 ? "geographic.fir" : "geographic.firs")}`} icon={pinIcons[p.tier][p.precision === "district" ? "approximate" : "exact"]}>
              <Popup className="geo-popup">
                <span className={`geo-popup-tier geo-tier-${p.tier}`}>{t("geographic.filing_point")} · {t(`geographic.${p.tier}_activity`)}</span>
                <strong>{p.name ?? `${p.lat.toFixed(3)}, ${p.lon.toFixed(3)}`}</strong>
                <span>{p.count} {t(p.count === 1 ? "geographic.fir" : "geographic.firs")} · {p.jurisdictions.join(", ")}</span>
                <span>{p.types.map((type) => `${TYPE_LABEL(type.type)} ×${type.count}`).join(", ") || t("geographic.type_unknown")}</span>
                {p.latest && <span>{t("geographic.latest")}: {p.latest}</span>}
                <small>{p.precision_note}</small>
              </Popup>
            </Marker>
          ))}
        </MapContainer>
        <div className="geo-map-reference" aria-hidden="true">{t("geographic.reference_map")}</div>
        <button type="button" className="geo-map-reset" onClick={resetView}>{t("geographic.reset_view")}</button>
        {(hs.loading || hs.error || empty || base.error) && (
          <div className="geo-map-state" role={hs.error || base.error ? "alert" : "status"}>
            <span className="geo-map-state-icon" aria-hidden="true">{hs.error || base.error ? "!" : hs.loading ? "…" : "○"}</span>
            <strong>{hs.error ? t("geographic.unavailable") : base.error ? t("geographic.outlines_unavailable") : hs.loading ? t("geographic.loading") : t("geographic.no_places")}</strong>
            <p>{hs.error ? t("geographic.unavailable_hint") : base.error ? t("geographic.outlines_hint") : hs.loading ? t("geographic.loading_hint") : t("shell.geo_none")}</p>
            {(hs.error || base.error) && <button type="button" className="btn-link secondary" onClick={hs.error ? hs.reload : base.reload}>{t("common.retry")}</button>}
          </div>
        )}
        <div className="geo-map-legend" aria-label={t("geographic.legend")}>
          {(["high", "medium", "low"] as const).map((level) => <span key={level}><i className={`geo-legend-dot${showZones ? " geo-legend-zone" : ""} geo-tier-${level}`} />{t(`geographic.${level}_${showZones ? "density" : "activity"}`)}</span>)}
          <span className="geo-legend-note">{t("geographic.filing_locations")}</span>
        </div>
      </div>
      {currentData && !empty && !zoneFeatures.length && <p className="geo-zone-note" role="status">{density.error ? t("geographic.zone_unavailable") : density.loading ? t("geographic.zone_loading") : currentZones && currentZones.properties.points < 3 ? t("geographic.zone_needs_points") : t("geographic.zone_not_estimated")}{density.error && <button type="button" className="link-btn" onClick={density.reload}>{t("common.retry")}</button>}</p>}
      {currentData && !empty && (
        <>
          <p className="geo-map-explanation">{currentData.properties.explanation}</p>
          <h3 className="geo-place-heading">{t("shell.geo_busiest")}</h3>
          <ol className="geo-place-list" aria-label={t("shell.geo_busiest")}>
            {places.slice(0, 8).map((p, index) => (
              <li key={`${p.lat},${p.lon}`}>
                <button type="button" className={`geo-place-row${focus === p ? " is-focused" : ""}`} onClick={() => setFocus(p)}>
                  <span className="geo-place-rank">{String(index + 1).padStart(2, "0")}</span>
                  <span className={`geo-legend-dot geo-tier-${p.tier}`} aria-hidden="true" />
                  <span className="geo-place-copy"><strong>{p.name ?? `${p.lat.toFixed(3)}, ${p.lon.toFixed(3)}`}</strong><small>{p.jurisdictions.join(", ")}{p.precision === "district" ? ` · ${t("geographic.approximate")}` : ""}</small></span>
                  <span className="geo-place-count">{p.count} {t(p.count === 1 ? "geographic.fir" : "geographic.firs")}</span>
                  <span className="geo-place-arrow" aria-hidden="true">↗</span>
                </button>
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
      <div className={`geo-layout${canForecast ? "" : " geo-layout-single"}`}>
        <ErrorBoundary label="the hotspot map"><HotspotMap /></ErrorBoundary>
        {canForecast && <aside className="dash-col">
            <ErrorBoundary label="the forecast"><ForecastPanel initial="" /></ErrorBoundary>
        </aside>}
      </div>
      {!canForecast && <p className="geo-role-note">{t("shell.geo_forecast_locked")}</p>}
    </main>
  );
}
