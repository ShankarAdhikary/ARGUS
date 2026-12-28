# Single sign-on (Keycloak, with LDAP / Active Directory behind it)

ARGUS signs people in through a Keycloak realm using the OpenID Connect **authorization code flow with PKCE** from a public client
(no client secret in the browser). Keycloak holds the password check and the second factor; the directory (LDAP / Active Directory)
is configured **inside Keycloak** as user federation, so ARGUS only ever sees OIDC tokens and works the same for any directory.

```
browser ──PKCE──> Keycloak ──LDAP bind──> directory
   │  access token (Bearer)
   └──> ARGUS API ── verifies signature, issuer, audience, expiry against Keycloak's keys on every request
```

In this mode ARGUS's own password sign-in, its built-in TOTP and `MFA_REQUIRED_ROLES` are **off**: enforce two-step verification in
Keycloak (below). Accounts are not stored in ARGUS, so `scripts/bootstrap_admin.py` refuses to run.

## 1. ARGUS settings (`ARGUS-Pipeline/.env`)

| Variable | Meaning |
|---|---|
| `KEYCLOAK_URL` | Keycloak base URL the **API container** can reach (used to fetch the signing keys). Setting it turns SSO on. |
| `KEYCLOAK_REALM` | Realm name (default `argus`). |
| `KEYCLOAK_ISSUER` | Only if the address officers' browsers use differs from `KEYCLOAK_URL` (it must equal the token's `iss`). Default `<KEYCLOAK_URL>/realms/<realm>`. |
| `KEYCLOAK_AUDIENCE` | Audience the API requires in access tokens (default `argus-api`). |
| `KEYCLOAK_CLIENT_ID` | The web app's public client (default `argus-web`). |

Restart the stack. nginx adds the Keycloak origin to the Content-Security-Policy `connect-src` by itself (the browser exchanges the
sign-in code with Keycloak directly). The login page then shows a single "Sign in with single sign-on" button.

## 2. Keycloak realm

1. **Realm roles**: create `admin`, `supervisor`, `analyst`, `investigator`. A user's most privileged role wins.
2. **Client** `argus-web`: *Client authentication OFF* (public), *Standard flow ON*, *Direct access grants OFF*.
   * Valid redirect URIs: `https://<argus-host>/auth/callback`
   * Web origins: `https://<argus-host>` (without it the browser's token request is blocked by CORS)
   * Valid post-logout redirect URIs: `https://<argus-host>/*`
   * Advanced > *Proof Key for Code Exchange Code Challenge Method*: `S256` (makes PKCE mandatory)
3. **Audience**: Client scopes > `argus-web-dedicated` > add mapper *Audience*, included custom audience `argus-api`, **add to access
   token ON**. Without it the API rejects every token (wrong audience).
4. **Jurisdiction** (decides what each user may see): add a mapper *User Attribute*, attribute `jurisdiction`, claim `jurisdiction`,
   add to access token and ID token.
   **Trap (Keycloak 24+):** the attribute must also be **declared in Realm settings > User profile** (add attribute `jurisdiction`,
   admin can edit). Keycloak silently drops undeclared attributes, so every token would carry no jurisdiction. ARGUS refuses a
   sign-in when a token has none ("Your account has no jurisdiction assigned") rather than guess.
   Only admin, supervisor and analyst accounts explicitly assigned `State HQ` or `National` have cross-jurisdiction access.
   The same roles assigned to a district remain scoped to that district.
5. **Second factor**: Authentication > Flows > *browser* > make *Conditional OTP / OTP Form* **Required** (or require the "Configure
   OTP" required action for all users). ARGUS no longer asks for a code itself in this mode.
6. Token lifetimes: access token 5 minutes (default) is right; the web app renews it silently with the refresh token until the
   Keycloak session ends (*SSO Session Idle/Max*). Choose these to match your policy: they set how long a stolen laptop stays signed in.

## 3. LDAP / Active Directory (in Keycloak)

User federation > *Add LDAP provider*: vendor, connection URL (`ldaps://...`), bind DN/credential, users DN, username attribute
(`sAMAccountName` for AD), sync settings. Then add mappers on the provider:

* **Roles**: *group-ldap-mapper* or *role-ldap-mapper* mapping directory groups (e.g. `ARGUS-Investigators`) to the four realm roles.
* **Jurisdiction**: *user-attribute-ldap-mapper* from a directory attribute that holds the officer's district/unit
  (e.g. `physicalDeliveryOfficeName` or `departmentNumber`) to the user attribute `jurisdiction`. The value must equal the jurisdiction
  names used in ARGUS cases (`jurisdictions.py`, e.g. `Central District`) exactly.
* Full name: *full-name-ldap-mapper* (the `name` claim shows in the audit log).

Use `ldaps://` or StartTLS; give the bind account read-only rights.

## 4. What was verified, and what was not

Verified end to end in a real browser against a real Keycloak 26 (local realm users): sign-in with PKCE, deep-link preservation,
the profile and jurisdiction coming from the verified token, silent token renewal, recovery from a rejected token, logout ending the
Keycloak session, forged and replayed callbacks refused, a user with no ARGUS role or no jurisdiction refused, and no CSP violations.

**Not verified:** a live LDAP/AD directory behind Keycloak (the claims it produces are standard, but the LDAP mappers above are
Keycloak configuration you must test with your directory), and Keycloak behind a reverse proxy or with a custom hostname.

## 5. Troubleshooting

| Symptom | Cause |
|---|---|
| Browser console: "Refused to connect ... Content Security Policy" | `KEYCLOAK_URL`/`KEYCLOAK_ISSUER` empty in the **nginx** environment, or not a plain `https://host[:port]` origin. |
| Token request blocked by CORS | Client *Web origins* missing. |
| Every API call 401 right after signing in | Audience mapper missing, or `KEYCLOAK_ISSUER` differs from the token's `iss`. |
| "Your account has no ARGUS role assigned" | The user has none of the four realm roles (check the group-to-role mapper). |
| "Your account has no jurisdiction assigned" | Attribute not declared in the user profile, no mapper, or the directory attribute is empty. |
| "Invalid redirect uri" at Keycloak | Redirect URI not exactly `https://<host>/auth/callback`. |
