import { lazy, Suspense, useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import Nav from "./components/Nav";
import GeographicRisk from "./pages/GeographicRisk";
import { AuthProvider, ProtectedRoute, useAuth } from "./lib/auth";
import Home from "./pages/Home";
import Login from "./pages/Login";
import AuthCallback from "./pages/AuthCallback";
import WorkspaceBar from "./components/WorkspaceBar";
import NotFound from "./pages/NotFound";
import ErrorBoundary from "./components/ErrorBoundary";
import QuickSwitcher from "./components/QuickSwitcher";
import { useT } from "./i18n";

const Saved = lazy(() => import("./pages/Saved"));
const MergeQueue = lazy(() => import("./pages/MergeQueue"));
const FingerprintHunt = lazy(() => import("./pages/FingerprintHunt"));
const VoiceprintHunt = lazy(() => import("./pages/VoiceprintHunt"));
const WsrsLeaderboard = lazy(() => import("./pages/WsrsLeaderboard"));
const EntityResolution = lazy(() => import("./pages/EntityResolution"));
const Dashboard    = lazy(() => import("./pages/Dashboard"));
const Search       = lazy(() => import("./pages/Search"));
const EntityDetail = lazy(() => import("./pages/EntityDetail"));
const NetworkExplorer = lazy(() => import("./pages/NetworkExplorer"));
const Cases        = lazy(() => import("./pages/Cases"));
const CaseWorkspace = lazy(() => import("./pages/CaseWorkspace"));
const ReportBuilder = lazy(() => import("./pages/ReportBuilder"));
const Patterns     = lazy(() => import("./pages/Patterns"));
const PatternDetail = lazy(() => import("./pages/PatternDetail"));
const Alerts       = lazy(() => import("./pages/Alerts"));
const Admin        = lazy(() => import("./pages/Admin"));
const Hunt         = lazy(() => import("./pages/Hunt"));
const Ingestion    = lazy(() => import("./pages/Ingestion"));
const Security     = lazy(() => import("./pages/Security"));

function RedirectToLogin() {
  const { pathname, search } = useLocation();
  return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />;
}

function AppShell() {
  const { user } = useAuth();
  const t = useT();
  const location = useLocation();
  const [quickSwitcherOpen, setQuickSwitcherOpen] = useState(false);
  const [sidebarHidden, setSidebarHidden] = useState(() => {
    try { return localStorage.getItem("argus.sidebar.hidden") === "true"; }
    catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem("argus.sidebar.hidden", String(sidebarHidden)); }
    catch { /* The choice still works for this tab when storage is unavailable. */ }
  }, [sidebarHidden]);
  if (!user) {
    return (
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/login" element={<Login />} />
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route path="*" element={<RedirectToLogin />} />
      </Routes>
    );
  }
  return (
    <div className={`app-shell${sidebarHidden ? " sidebar-hidden" : ""}`}>
      <a className="skip-link" href="#workspace-content">{t("nav.skip_content")}</a>
      <Nav hidden={sidebarHidden} />
      <div className="main-area">
        <WorkspaceBar sidebarHidden={sidebarHidden} onToggleSidebar={() => setSidebarHidden((value) => !value)} onOpenQuickSwitcher={() => setQuickSwitcherOpen(true)} />
        <div id="workspace-content" tabIndex={-1}>
        <ErrorBoundary key={location.pathname} label="this page" fullPage>
        <Suspense fallback={<main><div className="card" aria-busy="true"><div className="skeleton-row" /><div className="skeleton-row" /></div></main>}>
          <Routes>
            <Route path="/login" element={<Navigate to="/" replace />} />
            <Route path="/" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />
            <Route path="/search" element={<ProtectedRoute><Search /></ProtectedRoute>} />
            <Route path="/entity/:type/:value" element={<ProtectedRoute><EntityDetail /></ProtectedRoute>} />
            <Route path="/network" element={<ProtectedRoute><NetworkExplorer /></ProtectedRoute>} />
            <Route path="/cases" element={<ProtectedRoute><Cases /></ProtectedRoute>} />
            <Route path="/cases/:id" element={<ProtectedRoute><CaseWorkspace /></ProtectedRoute>} />
            <Route path="/cases/:id/report" element={<ProtectedRoute><ReportBuilder /></ProtectedRoute>} />
            <Route path="/patterns" element={<ProtectedRoute><Patterns /></ProtectedRoute>} />
            <Route path="/patterns/:id" element={<ProtectedRoute><PatternDetail /></ProtectedRoute>} />
            <Route path="/geo-risk" element={<ProtectedRoute><GeographicRisk /></ProtectedRoute>} />
            <Route path="/alerts" element={<ProtectedRoute><Alerts /></ProtectedRoute>} />
            <Route path="/analytics/wsrs" element={<ProtectedRoute roles={["supervisor", "admin"]}><WsrsLeaderboard /></ProtectedRoute>} />
            <Route path="/biometric/voiceprint" element={<ProtectedRoute><VoiceprintHunt /></ProtectedRoute>} />
            <Route path="/saved" element={<ProtectedRoute><Saved /></ProtectedRoute>} />
            <Route path="/merges" element={<ProtectedRoute roles={["supervisor", "admin"]}><MergeQueue /></ProtectedRoute>} />
            <Route path="/resolve" element={<ProtectedRoute><EntityResolution /></ProtectedRoute>} />
            <Route path="/biometric/fingerprint" element={<ProtectedRoute><FingerprintHunt /></ProtectedRoute>} />
            <Route path="/hunt" element={<ProtectedRoute><Hunt /></ProtectedRoute>} />
            <Route path="/ingestion" element={<ProtectedRoute><Ingestion /></ProtectedRoute>} />
            <Route path="/security" element={<ProtectedRoute><Security /></ProtectedRoute>} />
            <Route path="/admin" element={<ProtectedRoute roles={["admin"]}><Admin /></ProtectedRoute>} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
        </ErrorBoundary>
        </div>
      </div>
      <QuickSwitcher open={quickSwitcherOpen} onOpen={() => setQuickSwitcherOpen(true)} onClose={() => setQuickSwitcherOpen(false)} />
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppShell />
    </AuthProvider>
  );
}
