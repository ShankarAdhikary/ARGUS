import { useEffect, useId, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { patternTimeline } from "../lib/api";
import { isIsoDate } from "../lib/dashboardFilters";
import { TIMELINE_TYPES, labelIndexes, niceScale, pctText, periodEnd, periodLabel, totalEvents, type Bucket, type TimelineType } from "../lib/patternTimeline";
import type { PatternTimeline as Timeline, PatternTimelinePoint } from "../types";
import { useT, type TKey } from "../i18n";

const W = 720, H = 220, PAD = { l: 36, r: 8, t: 10, b: 26 };
const PLOT_W = W - PAD.l - PAD.r, PLOT_H = H - PAD.t - PAD.b;

/** Weekly activity behind one pattern type. A single series, so one hue and no legend; the title and type selector name it. */
export default function PatternTimeline({ pick }: { pick?: TimelineType | null }) {
  const t = useT();
  const navigate = useNavigate();
  const id = useId();
  const [type, setType] = useState<TimelineType>("phone_cluster_hub");
  const [bucket, setBucket] = useState<Bucket>("week");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [state, setState] = useState<{ loading: boolean; error: string; data: Timeline | null }>({ loading: true, error: "", data: null });
  const [table, setTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => { if (pick && (TIMELINE_TYPES as readonly string[]).includes(pick)) setType(pick); }, [pick]);

  const rangeError = from && to && isIsoDate(from) && isIsoDate(to) && from > to;
  const dateOk = (v: string) => v === "" || isIsoDate(v);

  useEffect(() => {
    if (rangeError || !dateOk(from) || !dateOk(to)) return;      // never send a request the API would reject
    let stale = false;
    setState((s) => ({ ...s, loading: true, error: "" }));
    patternTimeline(type, from || undefined, to || undefined, bucket)
      .then((data) => { if (!stale) setState({ loading: false, error: "", data }); })
      .catch((e: unknown) => { if (!stale) setState({ loading: false, error: e instanceof Error ? e.message : "Could not load the timeline.", data: null }); });
    setActive(null);
    return () => { stale = true; };
  }, [type, from, to, bucket, reload, rangeError]);

  const points = state.data?.data ?? [];
  const scale = useMemo(() => niceScale(Math.max(0, ...points.map((p) => p.count))), [points]);
  const step = points.length ? PLOT_W / points.length : PLOT_W;
  const barW = Math.max(2, Math.min(28, step - 2));              // 2px gap between neighbouring bars
  const labels = useMemo(() => new Set(labelIndexes(points.length)), [points.length]);
  const y = (v: number) => PAD.t + PLOT_H - (v / scale.max) * PLOT_H;
  const open = (p: PatternTimelinePoint) => navigate(`/network?asof=${periodEnd(p.date, bucket)}`);
  const hovered = active !== null ? points[active] : null;

  return (
    <section className="card pattern-timeline" aria-labelledby={`${id}-h`} style={{ marginBottom: 16 }}>
      <div className="card-title">
        <h2 id={`${id}-h`} className="card-heading">{t("pattern_timeline.title")}</h2>
        {points.length > 0 && (
          <button type="button" className="link-btn" onClick={() => setTable((v) => !v)}>
            {table ? t("pattern_timeline.show_chart") : t("pattern_timeline.show_table")}
          </button>
        )}
      </div>
      <p className="hint">{t("pattern_timeline.subtitle")}</p>

      <div className="filter-grid" style={{ marginTop: 10 }}>
        <label>{t("pattern_timeline.type_label")}
          <select value={type} onChange={(e) => setType(e.target.value as TimelineType)}>
            {TIMELINE_TYPES.map((k) => <option key={k} value={k}>{t(`pattern_timeline.type_${k}` as "pattern_timeline.type_phone_cluster_hub")}</option>)}
          </select>
        </label>
        <label>{t("trends.bucket")}
          <select value={bucket} onChange={(e) => setBucket(e.target.value as Bucket)}>
            <option value="week">{t("trends.weekly")}</option><option value="month">{t("trends.monthly")}</option>
          </select>
        </label>
        <label>{t("pattern_timeline.from")}<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>{t("pattern_timeline.to")}<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      {state.data?.trend && state.data.trend.direction !== "insufficient_data" && (
        <p className={`trend-line trend-${state.data.trend.direction}`} role="status">
          <strong>{t(`trends.${state.data.trend.direction}` as TKey)}</strong> {pctText(state.data.trend)} · {t("trends.vs", { last: state.data.trend.last_count, prev: state.data.trend.previous_count, period: t(bucket === "month" ? "trends.period_month" : "trends.period_week") })}
        </p>
      )}
      {rangeError && <p className="panel-error" role="alert">{t("pattern_timeline.range_error")}</p>}

      {state.loading && <div className="skeleton-row" style={{ height: 160, marginTop: 8 }} aria-busy="true" aria-label={t("common.loading")} />}
      {state.error && (
        <div className="panel-error" role="alert">
          <span>{state.error}</span>
          <button type="button" className="link-btn" onClick={() => setReload((n) => n + 1)}>{t("common.retry")}</button>
        </div>
      )}
      {!state.loading && !state.error && state.data && points.length === 0 && (
        <p className="hint" style={{ marginTop: 10 }}>{state.data.supported ? t("pattern_timeline.empty") : t("pattern_timeline.unsupported")}</p>
      )}

      {!state.loading && !state.error && points.length > 0 && !table && (
        <div className="timeline-wrap">
          <svg viewBox={`0 0 ${W} ${H}`} className="timeline-svg" role="group" aria-label={t("pattern_timeline.chart_label")}>
            {scale.ticks.map((v) => (
              <g key={v}>
                <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "tl-baseline" : "tl-grid"} />
                <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="tl-axis">{v}</text>
              </g>
            ))}
            {points.map((p, i) => {
              const cx = PAD.l + step * i + step / 2;
              const h = (p.count / scale.max) * PLOT_H;
              const r = Math.min(4, barW / 2, h);                // rounded data end only; the base sits flat on the axis
              const x0 = cx - barW / 2, top = y(p.count);
              return (
                <g key={p.date}>
                  {p.count > 0 && (
                    <path
                      className={`tl-bar ${active === i ? "tl-bar-active" : ""}`}
                      d={`M${x0},${PAD.t + PLOT_H} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + barW - r} Q${x0 + barW},${top} ${x0 + barW},${top + r} V${PAD.t + PLOT_H} Z`}
                    />
                  )}
                  {labels.has(i) && <text x={cx} y={H - 8} textAnchor="middle" className="tl-axis">{periodLabel(p.date, bucket)}</text>}
                  {/* The hit target is the whole column, far larger than the bar, and is keyboard-focusable. */}
                  <rect
                    x={PAD.l + step * i} y={PAD.t} width={step} height={PLOT_H} className="tl-hit" tabIndex={0} role="button"
                    aria-label={`${t("pattern_timeline.bar_label", { date: p.date, count: p.count })}. ${t("pattern_timeline.open_network", { date: periodEnd(p.date, bucket) })}`}
                    onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}
                    onFocus={() => setActive(i)} onBlur={() => setActive(null)}
                    onClick={() => open(p)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(p); } }}
                  />
                </g>
              );
            })}
          </svg>
          {hovered && (
            <div className="timeline-tip" role="status" style={{ left: `${((PAD.l + step * (active ?? 0) + step / 2) / W) * 100}%` }}>
              <strong>{t("pattern_timeline.week_of", { date: hovered.date })}</strong>
              <span>{t("pattern_timeline.events", { count: hovered.count })} · {t("pattern_timeline.patterns_active", { count: hovered.patterns })}</span>
              {hovered.confidence_avg !== null && <span>{t("pattern_timeline.avg_conf", { value: Math.round(hovered.confidence_avg * 100) })}</span>}
              <span className="hint">{t("pattern_timeline.click_hint")}</span>
            </div>
          )}
        </div>
      )}

      {!state.loading && !state.error && points.length > 0 && table && (
        <div className="table-wrap">
          <table>
            <thead><tr>
              <th>{t("pattern_timeline.col_week")}</th><th>{t("pattern_timeline.col_events")}</th><th>{t("pattern_timeline.col_patterns")}</th><th>{t("pattern_timeline.col_conf")}</th>
            </tr></thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.date}>
                  <td>{p.date}</td><td>{p.count}</td><td>{p.patterns}</td><td>{p.confidence_avg === null ? "–" : `${Math.round(p.confidence_avg * 100)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {points.length > 0 && <p className="hint">{totalEvents(points)} {t("pattern_timeline.col_events").toLowerCase()}</p>}
      {(state.data?.undated_events ?? 0) > 0 && <p className="hint">{t("pattern_timeline.undated", { count: state.data?.undated_events ?? 0 })}</p>}
    </section>
  );
}
