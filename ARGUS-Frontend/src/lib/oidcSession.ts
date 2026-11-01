import {
  OidcError, beginLogin, exchangeCode, buildLogoutUrl, parseCallback, refreshTokens, shouldRefresh, singleFlight, takePending, verifyIdToken,
  type OidcConfig, type TokenSet,
} from "./oidc";
import { API_BASE_URL, OIDC_SESSION_KEY, TOKEN_KEY } from "./session";

/** What GET /api/v1/auth/config says: the password form (local) or single sign-on through Keycloak. */
export type AuthConfig = { mode: "local" } | { mode: "oidc"; issuer: string; client_id: string };

interface StoredSession { refresh_token?: string; id_token?: string; expires_at: number; issuer: string; client_id: string }

export async function loadAuthConfig(): Promise<AuthConfig> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/auth/config`);
    const data = (await res.json()) as Partial<AuthConfig>;
    if (res.ok && data.mode === "oidc" && "issuer" in data && "client_id" in data && data.issuer && data.client_id) return data as AuthConfig;
  } catch { /* unreachable or malformed: fall back to the password form, which reports its own errors */ }
  return { mode: "local" };
}

const toCfg = (c: Extract<AuthConfig, { mode: "oidc" }>): OidcConfig => ({ issuer: c.issuer, clientId: c.client_id });
export const callbackUrl = () => `${window.location.origin}/auth/callback`;

function readSession(): StoredSession | null {
  try {
    const raw = sessionStorage.getItem(OIDC_SESSION_KEY);
    return raw ? (JSON.parse(raw) as StoredSession) : null;
  } catch { return null; }
}

export const oidcSessionActive = (): boolean => readSession() !== null;

function save(tokens: TokenSet, cfg: OidcConfig, previous?: StoredSession | null): void {
  const session: StoredSession = {
    // Keycloak rotates refresh tokens; keep the old one only if the response did not include a new one.
    refresh_token: tokens.refresh_token ?? previous?.refresh_token, id_token: tokens.id_token ?? previous?.id_token,
    expires_at: Date.now() + tokens.expires_in * 1000, issuer: cfg.issuer, client_id: cfg.clientId,
  };
  sessionStorage.setItem(OIDC_SESSION_KEY, JSON.stringify(session));
  localStorage.setItem(TOKEN_KEY, tokens.access_token);
}

export function clearOidcSession(): void {
  try { sessionStorage.removeItem(OIDC_SESSION_KEY); } catch { /* ignore */ }
}

/** Send the browser to Keycloak. `next` is where to come back to after signing in. */
export async function startSso(config: Extract<AuthConfig, { mode: "oidc" }>, next: string): Promise<void> {
  window.location.assign(await beginLogin(toCfg(config), callbackUrl(), next, sessionStorage));
}

let completing: { search: string; promise: Promise<{ token: string; next: string }> } | null = null;

/** Handle the redirect back from Keycloak. Idempotent per URL: React StrictMode runs effects twice, and a code is single-use. */
export function completeSso(search: string, config: Extract<AuthConfig, { mode: "oidc" }>): Promise<{ token: string; next: string }> {
  if (completing?.search === search) return completing.promise;
  const cfg = toCfg(config);
  const promise = (async () => {
    const pending = takePending(sessionStorage);
    const code = parseCallback(search, pending.state);
    const tokens = await exchangeCode(cfg, { code, verifier: pending.verifier, redirectUri: callbackUrl() });
    if (tokens.id_token) verifyIdToken(tokens.id_token, cfg, pending.nonce);
    else throw new OidcError("The identity provider did not return an identity token.");
    save(tokens, cfg);
    return { token: tokens.access_token, next: pending.next };
  })();
  completing = { search, promise };
  return promise;
}

const refreshOnce = singleFlight(async (): Promise<boolean> => {
  const s = readSession();
  if (!s?.refresh_token) return false;
  const cfg: OidcConfig = { issuer: s.issuer, clientId: s.client_id };
  try {
    save(await refreshTokens(cfg, s.refresh_token), cfg, s);
    return true;
  } catch {
    clearOidcSession();                                  // refresh refused (session ended at the provider): sign in again
    return false;
  }
});

/** Renew the access token (single-use refresh tokens: concurrent callers share one call). */
export const refreshAccessToken = (): Promise<boolean> => refreshOnce();

/** Called before every API request: renew shortly before the access token expires. */
export async function ensureFreshToken(): Promise<void> {
  const s = readSession();
  if (s && shouldRefresh(s.expires_at)) await refreshOnce();
}

/** Where to send the browser to end the Keycloak session too, or null for a password session. */
export function oidcLogoutUrl(): string | null {
  const s = readSession();
  return s ? buildLogoutUrl({ issuer: s.issuer, clientId: s.client_id }, { idToken: s.id_token, postLogoutRedirectUri: `${window.location.origin}/` }) : null;
}
