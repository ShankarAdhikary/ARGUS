import { useId } from "react";
import {
  DEFAULT_STRONG_CONFIDENCE,
  NO_FILTERS,
  activeFilterCount,
  validateFilters,
  type CaseStatus,
  type DashboardFilters as Filters,
} from "../lib/dashboardFilters";
import { useT } from "../i18n";

interface Props {
  filters: Filters;
  onChange: (next: Filters) => void;
  /** Pattern types present in the data, so the checkboxes only offer what exists. */
  patternTypes: string[];
}

const STATUS_LABEL = { open: "dashboard.status_open", under_review: "dashboard.status_under_review", closed: "dashboard.status_closed" } as const;

export default function DashboardFilters({ filters, onChange, patternTypes }: Props) {
  const t = useT();
  const id = useId();
  const count = activeFilterCount(filters);
  const error = validateFilters(filters);
  const set = (patch: Partial<Filters>) => onChange({ ...filters, ...patch });
  const toggleType = (type: string) =>
    set({ patternTypes: filters.patternTypes.includes(type) ? filters.patternTypes.filter((x) => x !== type) : [...filters.patternTypes, type] });
  const pretty = (s: string) => s.replace(/_/g, " ");

  const chips: { key: string; label: string; remove: () => void }[] = [];
  if (filters.fromDate) chips.push({ key: "from", label: t("dashboard.chip_from", { date: filters.fromDate }), remove: () => set({ fromDate: "" }) });
  if (filters.toDate) chips.push({ key: "to", label: t("dashboard.chip_to", { date: filters.toDate }), remove: () => set({ toDate: "" }) });
  if (filters.status) chips.push({ key: "status", label: t(STATUS_LABEL[filters.status]), remove: () => set({ status: "" }) });
  if (filters.minConfidence !== null) chips.push({ key: "conf", label: t("dashboard.chip_confidence", { value: filters.minConfidence }), remove: () => set({ minConfidence: null }) });
  if (filters.patternTypes.length) chips.push({ key: "types", label: t("dashboard.chip_types", { count: filters.patternTypes.length }), remove: () => set({ patternTypes: [] }) });

  return (
    <section className="card dashboard-filters" style={{ marginBottom: 18 }} aria-labelledby={`${id}-h`}>
      <div className="card-title">
        <h2 id={`${id}-h`} className="card-heading">{t("dashboard.filters")}{count > 0 ? ` (${count})` : ""}</h2>
        {count > 0 && <button type="button" className="link-btn" onClick={() => onChange(NO_FILTERS)}>{t("dashboard.filters_clear")}</button>}
      </div>

      <div className="filter-grid">
        <label>{t("dashboard.filter_from")}
          <input type="date" value={filters.fromDate} max={filters.toDate || undefined} onChange={(e) => set({ fromDate: e.target.value })} />
        </label>
        <label>{t("dashboard.filter_to")}
          <input type="date" value={filters.toDate} min={filters.fromDate || undefined} onChange={(e) => set({ toDate: e.target.value })} />
        </label>
        <label>{t("dashboard.filter_status")}
          <select value={filters.status} onChange={(e) => set({ status: e.target.value as CaseStatus | "" })}>
            <option value="">{t("dashboard.filter_status_default")}</option>
            {(Object.keys(STATUS_LABEL) as CaseStatus[]).map((s) => <option key={s} value={s}>{t(STATUS_LABEL[s])}</option>)}
          </select>
        </label>
        <label>
          {filters.minConfidence === null ? t("dashboard.filter_confidence_default") : t("dashboard.filter_confidence", { value: filters.minConfidence })}
          <input
            type="range" min={0} max={100} step={5}
            value={filters.minConfidence ?? DEFAULT_STRONG_CONFIDENCE}
            onChange={(e) => set({ minConfidence: Number(e.target.value) })}
          />
        </label>
      </div>

      {patternTypes.length > 0 && (
        <fieldset className="filter-types">
          <legend>{t("dashboard.filter_types")}</legend>
          {patternTypes.map((type) => (
            <label key={type} className="filter-check">
              <input type="checkbox" checked={filters.patternTypes.includes(type)} onChange={() => toggleType(type)} />
              {pretty(type)}
            </label>
          ))}
        </fieldset>
      )}

      <p className="hint">{t("dashboard.filter_dates_note")}</p>
      {error && <p className="panel-error" role="alert">{t(`dashboard.err_${error}` as "dashboard.err_from_invalid")}</p>}

      {chips.length > 0 && (
        <div className="suggest-group" aria-label={t("dashboard.filters_applied")}>
          {chips.map((c) => (
            <button key={c.key} type="button" className="chip chip-active" onClick={c.remove} aria-label={t("dashboard.remove_filter", { name: c.label })}>
              {c.label} ×
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
