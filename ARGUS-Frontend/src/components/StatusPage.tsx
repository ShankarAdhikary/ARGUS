import { Link } from "react-router-dom";
import { useT } from "../i18n";
import { usePageTitle } from "../lib/usePageTitle";

type StatusCode = 403 | 404 | 500;

export default function StatusPage({ code, onRetry }: { code: StatusCode; onRetry?: () => void }) {
  const t = useT();
  const key = code === 403 ? "forbidden" : code === 404 ? "not_found" : "page_error";
  const title = t(`status.${key}.title`);
  usePageTitle(title);

  return (
    <main className="status-page">
      <section className="status-content" role={code === 500 ? "alert" : undefined}>
        <span className="status-code" aria-hidden="true">{code}</span>
        <span className="eyebrow">{t(`status.${key}.eyebrow`)}</span>
        <h1>{title}</h1>
        <p className="page-subtitle">{t(`status.${key}.description`)}</p>
        <div className="page-actions">
          {onRetry && <button type="button" className="btn-link primary-link" onClick={onRetry}>{t("common.retry")}</button>}
          <Link className={`btn-link ${onRetry ? "secondary" : "primary-link"}`} to="/">{t("status.dashboard")}</Link>
          {code === 404 && <Link className="btn-link secondary" to="/search">{t("status.search")}</Link>}
        </div>
      </section>
    </main>
  );
}
