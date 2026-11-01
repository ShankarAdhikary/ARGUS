import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { clearSession, me } from "../lib/api";
import { useAuth } from "../lib/auth";
import { completeSso } from "../lib/oidcSession";
import { usePageTitle } from "../lib/usePageTitle";
import { useT } from "../i18n";

/** Where Keycloak sends the browser back: swap the one-time code for tokens, fetch the profile, enter the app. */
export default function AuthCallback() {
  const t = useT();
  usePageTitle(t("auth.sso_completing"));
  const { authConfig, completeSession, startSso } = useAuth();
  const { search } = useLocation();
  const navigate = useNavigate();
  const [error, setError] = useState("");

  useEffect(() => {
    if (!authConfig) return;                                   // wait until the API has said how sign-in works
    if (authConfig.mode !== "oidc") { navigate("/login", { replace: true }); return; }
    let cancelled = false;
    completeSso(search, authConfig)
      .then(async ({ token, next }) => {
        const user = await me();                               // the API verifies the access token and maps its claims
        if (cancelled) return;
        completeSession(token, user);
        navigate(next, { replace: true });
      })
      .catch((e: unknown) => {
        clearSession();                                        // tokens may already be stored (e.g. the profile was refused): leave nothing behind
        if (!cancelled) setError(e instanceof Error ? e.message : t("auth.sso_failed"));
      });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authConfig, search]);

  return (
    <div className="login-page">
      <main className="login-main">
        <div className="login-card">
          {error ? (
            <>
              <div className="login-card-header"><h1>{t("auth.sso_failed")}</h1><p className="login-notice error" role="alert">{error}</p></div>
              <button type="button" className="login-submit" onClick={() => void startSso("/")}>{t("auth.sso_retry")}</button>
              <p style={{ marginTop: 12 }}><Link to="/login">{t("auth.sso_back")}</Link></p>
            </>
          ) : (
            <div className="login-card-header"><h1>{t("auth.sso_completing")}</h1><p className="hint" aria-busy="true"><span className="spinner" /></p></div>
          )}
        </div>
      </main>
    </div>
  );
}
