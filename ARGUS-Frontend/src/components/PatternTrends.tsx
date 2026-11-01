import { useEffect, useState } from "react";
import { patternTrends } from "../lib/api";
import { pctText, type Bucket } from "../lib/patternTimeline";
import { useT, type TKey } from "../i18n";

type Row = Awaited<ReturnType<typeof patternTrends>>["types"][number];

/** One card per pattern type: rising, falling or stable, from the last two complete periods. */
export default function PatternTrends({ onPick }: { onPick?: (type: string) => void }) {
  const t = useT();
  const [bucket, setBucket] = useState<Bucket>("month");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    setRows(null); setError("");
    patternTrends(bucket).then((r) => { if (alive) setRows(r.types); }).catch((e: unknown) => { if (alive) setError(e instanceof Error ? e.message : "Could not load trends."); });
    return () => { alive = false; };
  }, [bucket]);
  const periodWord = t(bucket === "month" ? "trends.period_month" : "trends.period_week");

  return (
    <section className="card" style={{ marginBottom: 16 }} aria-labelledby="trends-h">
      <div className="card-title">
        <h2 id="trends-h" className="card-heading">{t("trends.title")}</h2>
        <select aria-label={t("trends.bucket")} value={bucket} onChange={(e) => setBucket(e.target.value as Bucket)} style={{ width: "auto" }}>
          <option value="month">{t("trends.monthly")}</option><option value="week">{t("trends.weekly")}</option>
        </select>
      </div>
      <p className="hint">{t("trends.subtitle", { period: periodWord })}</p>
      {error && <p className="error" role="alert">{error}</p>}
      {!rows && !error && <div className="skeleton-row" style={{ height: 70 }} aria-busy="true" />}
      <div className="trend-grid">
        {(rows ?? []).map((r) => (
          <button key={r.pattern_type} type="button" className={`trend-card trend-${r.trend.direction}`} onClick={() => onPick?.(r.pattern_type)} title={t("trends.open_chart")}>
            <span className="trend-name">{t(`trends.type_${r.pattern_type}` as TKey)}</span>
            <span className="trend-verdict">{t(`trends.${r.trend.direction}` as TKey)} <strong>{pctText(r.trend)}</strong></span>
            {r.trend.direction !== "insufficient_data" && <span className="hint">{t("trends.vs", { last: r.trend.last_count, prev: r.trend.previous_count, period: periodWord })}</span>}
            {r.events === 0 && <span className="hint">{t("trends.none")}</span>}
          </button>
        ))}
      </div>
      <p className="hint">{t("trends.caveat")}</p>
    </section>
  );
}
