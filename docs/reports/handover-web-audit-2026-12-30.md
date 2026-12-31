# Private web handover audit — 30 December 2026

Scope: the local ARGUS stack at `https://localhost:18443`, built from this workspace. The owner confirmed that ARGUS remains a **private application with no public domain**. This report covers the web surface; it is not approval for operational police data or biometric use.

| # | Check | Result | Evidence / remaining action |
|---:|---|---|---|
| 1 | Canonical URLs | Intentionally not applicable | No public origin is assigned. Do not publish `localhost` as a canonical URL. Add one only if a public site is later approved. |
| 2 | Open Graph | Intentionally not applicable | Private, `noindex` workspace; no social sharing metadata or public preview is promised. |
| 3 | Security headers | Pass with limitation | HTTPS responses include HSTS, `nosniff`, `DENY` framing, `no-referrer`, CSP, Permissions-Policy and `X-Robots-Tag`. CSP still permits inline styles because the app uses inline React styles. |
| 4 | `robots.txt` | Pass | `/robots.txt` returns 200 with `Disallow: /`. `X-Robots-Tag: noindex, nofollow, noarchive` reinforces this on responses. |
| 5 | `sitemap.xml` | Intentionally not applicable | A private app has no public sitemap. `/sitemap.xml` returns 404 instead of the SPA shell. |
| 6 | Page titles | Pass | Home, login and 15 authenticated/error routes checked. Search received its missing route title. |
| 7 | Meta description | Pass for private shell | A concise global description is present in `index.html`. Per-route SEO descriptions are unnecessary while indexing is blocked. |
| 8 | Alt text | Pass in audited views | All three `<img>` usages have alt text: authenticator/case QR, fingerprint preview and face preview. Decorative icons should remain hidden from assistive technology. |
| 9 | Internal links | Pass in tested paths | All five public home links resolve to home, login or the workflow anchor. Fifteen authenticated routes opened without an error boundary or horizontal overflow. |
| 10 | Custom 404 | Pass with SPA limitation | Unknown app routes render the custom 404 screen and title. Nginx serves the SPA document with HTTP 200 for unknown client routes; this is acceptable for a private noindex app but should change if a public site is introduced. |
| 11 | Privacy policy | **Owner action required** | No approved policy exists in the repo. The agency/deployment owner must provide the controller/contact, retention and deletion schedule, processing/hosting details and approved notice before any real data handover. Do not publish an invented legal policy. See `docs/EXTERNAL_READINESS.md`. |
| 12 | HTTPS | Local pass; production action required | HTTP on port 18080 now redirects to `https://localhost:18443/`. TLS 1.2/1.3 and HSTS are configured. The local certificate is self-signed; deployment needs a trusted certificate for its actual host. |
| 13 | Exposed secrets | No tracked secret found in scoped scan | Tracked files had no private-key block or common cloud/API token pattern. Local `.env` and TLS key are untracked with mode 600. `/.env` and `/.git/config` return 404. This is not a substitute for a full secret review, credential rotation and deployment vault check. Published local demo passwords must not be used with real data. |
| 14 | Mobile responsive | Pass in tested routes | 390 px route sweep: 15 routes, no document-width overflow; Chrome and Firefox mobile-size home/login/dashboard/404 opened. |
| 15 | Page speed | Pass on local public entry pages | Lighthouse mobile simulation: home performance **98**, accessibility **100**, best practices **100**; login **100/100/100**. Home FCP/LCP 1.9 s, TBT 20 ms, CLS 0.001; login FCP/LCP 0.9 s. These local scores do not predict deployment network latency. Gzip and hashed-asset caching are enabled. |
| 16 | Working forms | Partial | Live invalid/valid login and search form passed. Empty case form failed native validation; analyst bulk upload controls were disabled as expected. Other role-specific write forms need an acceptance pass with approved test accounts and data. |
| 17 | Form feedback | Partial | Invalid login displayed an error; search returned its query/result state. Other write paths expose success/error states in code but were not all exercised live. |
| 18 | Clear CTAs | Pass in audited entry pages | Home opens the workspace or workflow; login has a prominent sign-in action. |
| 19 | Accessibility | Automated pass, manual review pending | axe WCAG A/AA scan reported **zero violations** across 15 authenticated routes after fixing loading labels, 404 contrast and map pin names. Keyboard-focusable file inputs and focus indicators were improved. Screen-reader and full keyboard task testing remain open. |
| 20 | Browser testing | Partial | Headless Chromium and Firefox passed home, login, dashboard and 404 at desktop/mobile widths. Safari, Edge and real mobile devices were not available in this workspace. |

## Reproduction notes

- `cd ARGUS-Frontend && npm run build` passed, including frontend tests and TypeScript.
- `docker compose exec -T nginx nginx -t` passed; local HTTPS and HTTP redirect were checked after recreation.
- The home/login Lighthouse JSON reports were produced locally at `/tmp/argus-home-lighthouse-final.json` and `/tmp/argus-login-lighthouse-final.json`.
- The local development certificate was explicitly accepted by automated browsers. Do not read the browser test as proof of a trusted production TLS chain.

**Handover gate:** UI and local web checks are reviewable. Real-data handover remains blocked by the approved privacy notice, production certificate, role-specific form acceptance and external governance items in `docs/EXTERNAL_READINESS.md`.
