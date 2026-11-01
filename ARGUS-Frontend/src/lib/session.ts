// Constants shared by the API client and the sign-in code (kept here so neither has to import the other).
export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export const TOKEN_KEY = "argus_token";
export const USER_KEY = "argus_user";
/** Refresh/ID tokens of a single-sign-on session. sessionStorage: per tab, gone when the tab closes. */
export const OIDC_SESSION_KEY = "argus_oidc";
