// Checks for src/lib/oidc.ts: PKCE against the RFC 7636 vector, the callback checks, token validation, refresh and logout URLs.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const O = await loadTs("oidc");
const CFG = { issuer: "https://sso.ncrb.example/realms/argus", clientId: "argus-web" };
const REDIRECT = "https://argus.example/auth/callback";
const mem = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), _m: m }; };
const b64 = (o) => Buffer.from(typeof o === "string" ? o : JSON.stringify(o)).toString("base64url");
const jwt = (claims) => `${b64({ alg: "RS256" })}.${b64(claims)}.sig`;

test("PKCE challenge matches the RFC 7636 appendix B test vector", async () => {
  assert.equal(await O.pkceChallenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"), "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
});

test("base64url is URL-safe and unpadded; random strings differ and are long enough", () => {
  assert.equal(O.base64url(new Uint8Array([251, 255, 254])), "-__-");
  const seen = new Set(Array.from({ length: 50 }, () => O.randomString()));
  assert.equal(seen.size, 50);
  for (const s of seen) assert.match(s, /^[A-Za-z0-9_-]{43}$/);                   // 32 bytes
  assert.match(O.randomString(48), /^[A-Za-z0-9_-]{64}$/);                       // verifier: 43-128 chars per RFC 7636
});

test("endpoints follow Keycloak's layout and tolerate a trailing slash", () => {
  assert.deepEqual(O.endpoints("https://sso.x/realms/a/"), { authorize: "https://sso.x/realms/a/protocol/openid-connect/auth", token: "https://sso.x/realms/a/protocol/openid-connect/token", logout: "https://sso.x/realms/a/protocol/openid-connect/logout" });
});

test("the authorization URL asks for code + S256 PKCE with state and nonce, and never carries a secret or verifier", async () => {
  const s = mem();
  const url = new URL(await O.beginLogin(CFG, REDIRECT, "/cases/c1", s));
  const q = url.searchParams;
  assert.equal(url.origin + url.pathname, "https://sso.ncrb.example/realms/argus/protocol/openid-connect/auth");
  assert.deepEqual([q.get("response_type"), q.get("client_id"), q.get("code_challenge_method"), q.get("redirect_uri"), q.get("scope")], ["code", "argus-web", "S256", REDIRECT, "openid profile"]);
  const pending = JSON.parse(s.getItem(O.PENDING_KEY));
  assert.equal(q.get("state"), pending.state);
  assert.equal(q.get("nonce"), pending.nonce);
  assert.equal(q.get("code_challenge"), await O.pkceChallenge(pending.verifier));
  assert.ok(!url.href.includes(pending.verifier) && !url.href.includes("secret"));
  assert.equal(pending.next, "/cases/c1");
});

test("safeNext only allows same-site paths", () => {
  for (const bad of ["https://evil.example", "//evil.example", "/\\evil", "javascript:alert(1)", "", null, undefined, "/login", "/auth/callback?x=1"]) assert.equal(O.safeNext(bad), "/", String(bad));
  assert.equal(O.safeNext("/cases/c1?share=abc"), "/cases/c1?share=abc");
});

test("pending login is consumed once, and expires", async () => {
  const s = mem();
  await O.beginLogin(CFG, REDIRECT, "/", s, 1_000);
  assert.equal(O.takePending(s, 2_000).next, "/");
  assert.throws(() => O.takePending(s, 2_000), /already been used|not started/);          // second use: gone
  await O.beginLogin(CFG, REDIRECT, "/", s, 1_000);
  assert.throws(() => O.takePending(s, 1_000 + O.PENDING_TTL_MS + 1), /too long/);
  s.setItem(O.PENDING_KEY, "{not json");
  assert.throws(() => O.takePending(s), /not started/);
});

test("callback: state must match; provider errors and missing codes are reported", () => {
  assert.equal(O.parseCallback("?code=abc&state=S1", "S1"), "abc");
  assert.throws(() => O.parseCallback("?code=abc&state=OTHER", "S1"), /forged/);
  assert.throws(() => O.parseCallback("?code=abc", "S1"), /forged/);
  assert.throws(() => O.parseCallback("?error=access_denied&error_description=User+disabled&state=S1", "S1"), /User disabled/);
  assert.throws(() => O.parseCallback("?state=S1", "S1"), /did not return/);
});

test("decodeJwt handles base64url padding and non-ASCII names; garbage throws", () => {
  assert.equal(O.decodeJwt(jwt({ name: "रमेश कुमार", n: 1 })).name, "रमेश कुमार");
  for (const bad of ["", "abc", "a.b", "a.%%%.c"]) assert.throws(() => O.decodeJwt(bad), /Malformed/, bad);
});

test("ID token: issuer, audience, nonce and expiry are all enforced", () => {
  const now = 1_700_000_000_000, ok = { iss: CFG.issuer, aud: "argus-web", nonce: "N", exp: now / 1000 + 60 };
  assert.equal(O.verifyIdToken(jwt(ok), CFG, "N", now).nonce, "N");
  assert.equal(O.verifyIdToken(jwt({ ...ok, aud: ["x", "argus-web"] }), CFG, "N", now).iss, CFG.issuer);
  assert.throws(() => O.verifyIdToken(jwt({ ...ok, iss: "https://evil/realms/argus" }), CFG, "N", now), /unexpected identity provider/);
  assert.throws(() => O.verifyIdToken(jwt({ ...ok, aud: "other-app" }), CFG, "N", now), /different application/);
  assert.throws(() => O.verifyIdToken(jwt(ok), CFG, "DIFFERENT", now), /replayed/);
  assert.throws(() => O.verifyIdToken(jwt({ ...ok, exp: now / 1000 - 1 }), CFG, "N", now), /expired/);
  assert.throws(() => O.verifyIdToken(jwt({ ...ok, exp: undefined }), CFG, "N", now), /expired/);
});

const fakeFetch = (res, log = []) => async (url, init) => { log.push({ url, init }); if (res instanceof Error) throw res; return { ok: res.status < 400, status: res.status, json: async () => res.body }; };

test("code exchange posts the verifier (not a secret) as a form and returns the tokens", async () => {
  const log = [];
  const t = await O.exchangeCode(CFG, { code: "C", verifier: "V", redirectUri: REDIRECT }, fakeFetch({ status: 200, body: { access_token: "A", refresh_token: "R", id_token: "I", expires_in: 300 } }, log));
  assert.equal(t.access_token, "A");
  const body = log[0].init.body;
  assert.equal(log[0].url, "https://sso.ncrb.example/realms/argus/protocol/openid-connect/token");
  assert.deepEqual([body.get("grant_type"), body.get("code"), body.get("code_verifier"), body.get("client_id"), body.get("client_secret")], ["authorization_code", "C", "V", "argus-web", null]);
});

test("token errors become friendly messages without leaking provider detail", async () => {
  await assert.rejects(O.exchangeCode(CFG, { code: "C", verifier: "V", redirectUri: REDIRECT }, fakeFetch({ status: 400, body: { error: "invalid_grant", error_description: "Code not valid" } })), /no longer valid/);
  await assert.rejects(O.exchangeCode(CFG, { code: "C", verifier: "V", redirectUri: REDIRECT }, fakeFetch({ status: 500, body: {} })), /refused/);
  await assert.rejects(O.exchangeCode(CFG, { code: "C", verifier: "V", redirectUri: REDIRECT }, fakeFetch({ status: 200, body: { access_token: "A" } })), /refused/);   // no expires_in
  await assert.rejects(O.exchangeCode(CFG, { code: "C", verifier: "V", redirectUri: REDIRECT }, fakeFetch(new TypeError("network"))), /Could not reach/);
});

test("refresh uses the refresh grant", async () => {
  const log = [];
  await O.refreshTokens(CFG, "R1", fakeFetch({ status: 200, body: { access_token: "A2", expires_in: 300 } }, log));
  assert.deepEqual([log[0].init.body.get("grant_type"), log[0].init.body.get("refresh_token")], ["refresh_token", "R1"]);
});

test("shouldRefresh fires 30 seconds before expiry", () => {
  assert.equal(O.shouldRefresh(100_000, 60_000), false);
  assert.equal(O.shouldRefresh(100_000, 70_000), true);
  assert.equal(O.shouldRefresh(100_000, 200_000), true);
});

test("singleFlight shares one call between concurrent callers, then allows a new one", async () => {
  let calls = 0;
  const f = O.singleFlight(async () => { calls++; await new Promise((r) => setTimeout(r, 10)); return calls; });
  assert.deepEqual(await Promise.all([f(), f(), f()]), [1, 1, 1]);
  assert.equal(await f(), 2);
  const g = O.singleFlight(async () => { throw new Error("boom"); });
  await assert.rejects(g(), /boom/);
  await assert.rejects(g(), /boom/);                                              // a failure does not wedge it
});

test("logout URL carries the id_token_hint and the return address", () => {
  const u = new URL(O.buildLogoutUrl(CFG, { idToken: "IDT", postLogoutRedirectUri: "https://argus.example/" }));
  assert.equal(u.pathname, "/realms/argus/protocol/openid-connect/logout");
  assert.deepEqual([u.searchParams.get("id_token_hint"), u.searchParams.get("post_logout_redirect_uri"), u.searchParams.get("client_id")], ["IDT", "https://argus.example/", "argus-web"]);
  assert.equal(new URL(O.buildLogoutUrl(CFG, { postLogoutRedirectUri: "https://argus.example/" })).searchParams.get("id_token_hint"), null);
});
