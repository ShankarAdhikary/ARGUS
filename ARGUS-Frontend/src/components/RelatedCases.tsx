import { Link } from "react-router-dom";
import { relatedCases } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import { useT } from "../i18n";

/** Other cases that pin the same entities. The API only returns cases the caller may see. */
export default function RelatedCases({ caseId }: { caseId: string }) {
  const t = useT();
  const rel = useAsync(() => relatedCases(caseId));
  if (rel.loading && !rel.data) return <div className="skeleton-row" style={{ height: 100 }} aria-busy="true" />;
  if (rel.error) return <p className="error" role="alert">{rel.error}</p>;
  const rows = rel.data ?? [];
  return (
    <section className="card">
      <p className="hint">{t("lifecycle.related_hint")}</p>
      {!rows.length && <p className="hint">{t("lifecycle.related_empty")}</p>}
      <div className="case-list">
        {rows.map((c) => (
          <Link key={c.case_id} to={`/cases/${c.case_id}`} className="case-row">
            <div className="case-row-info">
              <span className="case-row-title">{c.title}</span>
              <span className="case-row-meta">{c.fir_number} · {c.jurisdiction} · {c.shared_entities.join(", ")}</span>
            </div>
            <span className="chip chip-active">{t("lifecycle.related_shared", { n: c.shared })}</span>
          </Link>
        ))}
      </div>
    </section>
  );
}
