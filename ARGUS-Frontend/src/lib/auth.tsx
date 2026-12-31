import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { clearSession, getStoredUser, getToken, login as apiLogin, storeSession } from "./api";
import type { LoginResult } from "./api";
import { loadAuthConfig, oidcLogoutUrl, startSso as startSsoRedirect, type AuthConfig } from "./oidcSession";
import type { AuthUser, Role } from "../types";
import StatusPage from "../components/StatusPage";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  /** Resolves with `null` when signed in, or the pending second-factor step. */
  login: (employeeId: string, password: string) => Promise<Exclude<LoginResult, { kind: "session" }> | null>;
  /** Store a session obtained through the MFA flow. */
  completeSession: (token: string, user: AuthUser) => void;
  /** Returns true when the browser is being sent to the identity provider to end that session too (do not navigate elsewhere). */
  logout: () => boolean;
  /** How this deployment signs people in; null until the API has answered. */
  authConfig: AuthConfig | null;
  /** Begin single sign-on (redirects the browser to Keycloak); `next` is where to land afterwards. */
  startSso: (next: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(() => (getToken() ? getStoredUser() : null));
  const [loading] = useState(false);
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null);
  useEffect(() => { void loadAuthConfig().then(setAuthConfig); }, []);

  const login = useCallback(async (employeeId: string, password: string) => {
    const result = await apiLogin(employeeId, password);
    if (result.kind !== "session") return result;
    storeSession(result.token, result.user);
    setUser(result.user);
    return null;
  }, []);

  const completeSession = useCallback((token: string, loggedInUser: AuthUser) => {
    storeSession(token, loggedInUser);
    setUser(loggedInUser);
  }, []);

  const logout = useCallback((): boolean => {
    const endSession = oidcLogoutUrl();               // read before the session is cleared
    clearSession();
    setUser(null);
    if (endSession) { window.location.assign(endSession); return true; }
    return false;
  }, []);

  const startSso = useCallback(async (next: string) => {
    if (authConfig?.mode === "oidc") await startSsoRedirect(authConfig, next);
  }, [authConfig]);

  useEffect(() => {
    // Keep tabs in sync if a session is cleared elsewhere.
    function onStorage() {
      setUser(getToken() ? getStoredUser() : null);
    }
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const value = useMemo(() => ({ user, loading, login, completeSession, logout, authConfig, startSso }), [user, loading, login, completeSession, logout, authConfig, startSso]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

export function ProtectedRoute({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { user } = useAuth();
  const location = useLocation();
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />;
  if (roles && !roles.includes(user.role)) return <StatusPage code={403} />;
  return <>{children}</>;
}
