/**
 * OpenID Connect sign-in for a Keycloak realm: authorization code flow with PKCE (RFC 7636) from a public client, no secret.
 *
 * The directory behind Keycloak (LDAP, Active Directory, ...) is configured in Keycloak itself; the browser only ever deals in OIDC.
 * Endpoints follow Keycloak's fixed layout under the issuer. Nothing here touches the DOM or the network except through the
 * `fetchImpl` / `storage` arguments, so it is unit-tested without a browser (scripts/test-oidc.mjs).
 *
 * Token validation: the API verifies every access token (signature, issuer, audience, expiry) on each request, so this module does
 * not trust the access token for anything but sending it. The ID token arrives straight from the token endpoint over TLS, which
 * OpenID Connect Core 3.1.3.7 accepts instead of a signature check; its issuer, audience, nonce and expiry are still checked here.
 */

export interface OidcConfig { issuer: string; clientId: string }
export interface TokenSet { access_token: string; refresh_token?: string; id_token?: string; expires_in: number }
export interface PendingLogin { state: string; nonce: string; verifier: string; next: string; createdAt: number }
export interface Endpoints { authorize: string; token: string; logout: string }
type KV = Pick<Storage, "getItem" | "setItem" | "removeItem">
type FetchLike = (input: string, init?: RequestInit) => Promise<Pick<Response, "ok" | "status" | "json">>

export class OidcError extends Error {}

export const PENDING_KEY = "argus_oidc_pending";
export const PENDING_TTL_MS = 10 * 60_000;

export function endpoints(issuer: string): Endpoints {
  const base = `${issuer.replace(/\/+$/, "")}/protocol/openid-connect`;
  return { authorize: `${base}/auth`, token: `${base}/token`, logout: `${base}/logout` };
}

// ---- PKCE ------------------------------------------------------------------------------------------------------

export function base64url(bytes: Uint8Array): string {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function randomString(byteLength = 32): string {
  return base64url(crypto.getRandomValues(new Uint8Array(byteLength)));
}

/** S256 code challenge: BASE64URL(SHA-256(verifier)). */
export async function pkceChallenge(verifier: string): Promise<string> {
  return base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))));
}

// ---- Starting a sign-in ----------------------------------------------------------------------------------------

/** Only same-site paths are accepted as a post-login destination, so the callback cannot be used as an open redirect. */
export function safeNext(next: string | null | undefined): string {
  const n = next ?? "";
  return n.startsWith("/") && !n.startsWith("//") && !n.startsWith("/\\") && !n.startsWith("/login") && !n.startsWith("/auth/callback") ? n : "/";
}

export function buildAuthorizationUrl(cfg: OidcConfig, p: { redirectUri: string; state: string; nonce: string; challenge: string }): string {
  const q = new URLSearchParams({
    client_id: cfg.clientId, response_type: "code", scope: "openid profile", redirect_uri: p.redirectUri,
    state: p.state, nonce: p.nonce, code_challenge: p.challenge, code_challenge_method: "S256",
  });
  return `${endpoints(cfg.issuer).authorize}?${q}`;
}

/** Create and remember the one-time values for a sign-in, and return where to send the browser. */
export async function beginLogin(cfg: OidcConfig, redirectUri: string, next: string, storage: KV, now = Date.now()): Promise<string> {
  const pending: PendingLogin = { state: randomString(), nonce: randomString(), verifier: randomString(48), next: safeNext(next), createdAt: now };
  storage.setItem(PENDING_KEY, JSON.stringify(pending));
  return buildAuthorizationUrl(cfg, { redirectUri, state: pending.state, nonce: pending.nonce, challenge: await pkceChallenge(pending.verifier) });
}

// ---- Finishing it ----------------------------------------------------------------------------------------------

/** The stored one-time values, consumed (a sign-in can be completed once). Throws when absent, expired or unreadable. */
export function takePending(storage: KV, now = Date.now()): PendingLogin {
  const raw = storage.getItem(PENDING_KEY);
  storage.removeItem(PENDING_KEY);
  let p: Partial<PendingLogin> | null = null;
  try { p = raw ? (JSON.parse(raw) as Partial<PendingLogin>) : null; } catch { p = null; }
  if (!p || !p.state || !p.nonce || !p.verifier || typeof p.createdAt !== "number") throw new OidcError("This sign-in was not started here or has already been used. Please sign in again.");
  if (now - p.createdAt > PENDING_TTL_MS) throw new OidcError("The sign-in took too long. Please sign in again.");
  return { state: p.state, nonce: p.nonce, verifier: p.verifier, next: safeNext(p.next), createdAt: p.createdAt };
}

/** The authorization code from the callback query string, after checking `state` and any error the provider reported. */
export function parseCallback(search: string, expectedState: string): string {
  const q = new URLSearchParams(search);
  const error = q.get("error");
  if (error) throw new OidcError(`Sign-in was refused by the identity provider (${q.get("error_description") || error}).`);
  if (q.get("state") !== expectedState) throw new OidcError("The sign-in response did not match the request (possible forged callback). Please sign in again.");
  const code = q.get("code");
  if (!code) throw new OidcError("The identity provider did not return a sign-in code.");
  return code;
}

export function decodeJwt(token: string): Record<string, unknown> {
  const part = token.split(".")[1];
  if (!part) throw new OidcError("Malformed token.");
  const padded = part.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (part.length % 4)) % 4);
  try {
    const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes)) as Record<string, unknown>;      // TextDecoder so non-ASCII names survive
  } catch {
    throw new OidcError("Malformed token.");
  }
}

export function verifyIdToken(idToken: string, cfg: OidcConfig, nonce: string, nowMs = Date.now()): Record<string, unknown> {
  const c = decodeJwt(idToken);
  const aud = Array.isArray(c.aud) ? c.aud : [c.aud];
  if (c.iss !== cfg.issuer.replace(/\/+$/, "")) throw new OidcError("The sign-in came from an unexpected identity provider.");
  if (!aud.includes(cfg.clientId)) throw new OidcError("The sign-in was issued for a different application.");
  if (c.nonce !== nonce) throw new OidcError("The sign-in response was replayed or did not match the request.");
  if (typeof c.exp !== "number" || c.exp * 1000 <= nowMs) throw new OidcError("The sign-in has already expired.");
  return c;
}

async function tokenRequest(cfg: OidcConfig, body: Record<string, string>, fetchImpl: FetchLike): Promise<TokenSet> {
  let res;
  try {
    res = await fetchImpl(endpoints(cfg.issuer).token, {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ client_id: cfg.clientId, ...body }),
    });
  } catch {
    throw new OidcError("Could not reach the identity provider.");
  }
  const data = (await res.json().catch(() => ({}))) as Partial<TokenSet> & { error?: string };
  if (!res.ok || !data.access_token || typeof data.expires_in !== "number") {
    throw new OidcError(data.error === "invalid_grant" ? "The sign-in is no longer valid. Please sign in again." : "The identity provider refused the sign-in.");
  }
  return data as TokenSet;
}

export function exchangeCode(cfg: OidcConfig, p: { code: string; verifier: string; redirectUri: string }, fetchImpl: FetchLike = fetch): Promise<TokenSet> {
  return tokenRequest(cfg, { grant_type: "authorization_code", code: p.code, code_verifier: p.verifier, redirect_uri: p.redirectUri }, fetchImpl);
}

export function refreshTokens(cfg: OidcConfig, refreshToken: string, fetchImpl: FetchLike = fetch): Promise<TokenSet> {
  return tokenRequest(cfg, { grant_type: "refresh_token", refresh_token: refreshToken }, fetchImpl);
}

// ---- Keeping the session alive ---------------------------------------------------------------------------------

export function shouldRefresh(expiresAtMs: number, nowMs = Date.now(), skewMs = 30_000): boolean {
  return nowMs >= expiresAtMs - skewMs;
}

/** Concurrent callers share one in-flight call (a refresh token is single-use: two parallel refreshes would invalidate each other). */
export function singleFlight<T>(fn: () => Promise<T>): () => Promise<T> {
  let inflight: Promise<T> | null = null;
  return () => (inflight ??= fn().finally(() => { inflight = null; }));
}

export function buildLogoutUrl(cfg: OidcConfig, p: { idToken?: string; postLogoutRedirectUri: string }): string {
  const q = new URLSearchParams({ client_id: cfg.clientId, post_logout_redirect_uri: p.postLogoutRedirectUri });
  if (p.idToken) q.set("id_token_hint", p.idToken);
  return `${endpoints(cfg.issuer).logout}?${q}`;
}
