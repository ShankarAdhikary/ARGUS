import { FormEvent, useEffect, useState } from "react";
import PageHeader from "../components/PageHeader";
import QrCode from "../components/QrCode";
import RecoveryCodes from "../components/RecoveryCodes";
import { useNavigate } from "react-router-dom";
import { changeOwnPassword, mfaDisable, mfaEnable, mfaSetup, mfaStatus } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useT } from "../i18n";

type Status = { enabled: boolean; required: boolean; recovery_codes_left: number };

export default function Security() {
  const t = useT();
  const [status, setStatus] = useState<Status | null>(null);
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { authConfig, logout } = useAuth();
  const navigate = useNavigate();
  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [pwMsg, setPwMsg] = useState("");

  const refresh = () => mfaStatus().then(setStatus).catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load status."));
  useEffect(() => { void refresh(); }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); } catch (e) { setError(e instanceof Error ? e.message : "Request failed."); } finally { setBusy(false); }
  }

  const begin = () => run(async () => { const r = await mfaSetup(); setSetup({ secret: r.secret, uri: r.otpauth_uri }); setCode(""); });
  const enable = (e: FormEvent) => { e.preventDefault(); void run(async () => { const r = await mfaEnable(code.trim()); setCodes(r.recovery_codes); setSetup(null); setCode(""); await refresh(); }); };
  const disable = (e: FormEvent) => { e.preventDefault(); void run(async () => { await mfaDisable(code.trim()); setCode(""); setCodes(null); await refresh(); }); };

  async function savePassword(e: FormEvent) {
    e.preventDefault();
    setPwMsg("");
    if (pw.next !== pw.again) { setPwMsg(t("users.change_mismatch")); return; }
    setBusy(true);
    try {
      await changeOwnPassword(pw.current, pw.next);
      logout();                                           // the server ended every session of this account, including this one
      navigate("/login?changed=1", { replace: true });
    } catch (err) {
      setPwMsg(err instanceof Error ? err.message : "Could not change the password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <PageHeader eyebrow={t("security.eyebrow")} title={t("security.title")}>
{t("shell.sec_intro")}
      </PageHeader>

      <section className="card" style={{ maxWidth: 560 }}>
        <span className="section-label">{t("shell.sec_title")}</span>
        {!status && !error && <p className="hint">{t("shell.loading")}</p>}
        {status && (
          <p style={{ margin: "6px 0 14px" }}>
            {t("shell.sec_status")}:{" "}
            <strong style={{ color: status.enabled ? "var(--green)" : "var(--amber)" }}>{status.enabled ? t("shell.on") : t("shell.off")}</strong>
            {status.required && <span className="hint"> · {t("shell.sec_required")}</span>}
            {status.enabled && <span className="hint"> · {t("shell.sec_codes_left", { n: status.recovery_codes_left })}</span>}
          </p>
        )}

        {codes && (
          <div style={{ marginBottom: 16 }}>
            <p className="lead-notice" role="status"><strong>{t("shell.sec_save_codes")}</strong> {t("shell.sec_shown_once")}</p>
            <RecoveryCodes codes={codes} />
          </div>
        )}

        {status && !status.enabled && !setup && <button onClick={() => void begin()} disabled={busy}>{t("shell.sec_setup")}</button>}

        {setup && (
          <form onSubmit={enable}>
            <div className="mfa-enroll">
              <QrCode value={setup.uri} />
              <p className="hint">{t("shell.sec_scan")}</p>
              <code className="mfa-secret">{setup.secret.match(/.{1,4}/g)?.join(" ")}</code>
            </div>
            <label>{t("shell.sec_code")}
              <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" placeholder="123456" maxLength={7} autoFocus />
            </label>
            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
              <button disabled={busy || !code.trim()}>{t("shell.sec_turn_on")}</button>
              <button type="button" className="secondary" onClick={() => setSetup(null)}>{t("shell.cancel")}</button>
            </div>
          </form>
        )}

        {status?.enabled && !status.required && (
          <form onSubmit={disable} style={{ marginTop: 8 }}>
            <label>{t("shell.sec_disable_prompt")}
              <input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" placeholder="123456" maxLength={16} />
            </label>
            <button className="secondary" disabled={busy || !code.trim()} style={{ marginTop: 10 }}>{t("shell.sec_turn_off")}</button>
          </form>
        )}

        {error && <p className="error" role="alert" style={{ marginTop: 12 }}>{error}</p>}
      </section>

      {authConfig?.mode !== "oidc" && (
        <section className="card" style={{ maxWidth: 560, marginTop: 16 }} aria-labelledby="pw-h">
          <span id="pw-h" className="section-label">{t("users.change_title")}</span>
          <form onSubmit={savePassword}>
            <label>{t("users.change_current")}<input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} required /></label>
            <label>{t("users.change_new")}<input type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} required /></label>
            <label>{t("users.change_confirm")}<input type="password" autoComplete="new-password" value={pw.again} onChange={(e) => setPw({ ...pw, again: e.target.value })} required /></label>
            <p className="hint">{t("users.change_hint")}</p>
            {pwMsg && <p className="error" role="alert">{pwMsg}</p>}
            <button disabled={busy}>{t("users.change_submit")}</button>
          </form>
        </section>
      )}
    </main>
  );
}
