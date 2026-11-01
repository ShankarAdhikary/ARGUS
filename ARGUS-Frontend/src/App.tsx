import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import Nav from "./components/Nav";
import GeographicRisk from "./pages/GeographicRisk";
import { AuthProvider, ProtectedRoute, useAuth } from "./lib/auth";
import Home from "./pages/Home";
import Login from "./pages/Login";
import AuthCallback from "./pages/AuthCallback";
import DemoWalkthrough from "./components/DemoWalkthrough";
import DemoScenario from "./components/DemoScenario";
import DemoReadiness from "./components/DemoReadiness";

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
    <div className="app-shell">
      <Nav />
      <div className="main-area">
        {import.meta.env.VITE_DEMO_MODE === "true" && (
          <>
            <div className="demo-banner" role="status">
              <strong>Hackathon demo</strong>
              <span>All records shown here are synthetic. ARGUS surfaces investigative leads; officers verify every result against source records.</span>
            </div>
            <DemoScenario />
            <DemoReadiness />
          </>
        )}
        <Suspense fallback={<main><p className="hint" style={{ marginTop: 60, textAlign: "center" }}>Loading…</p></main>}>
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
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </div>
      <DemoWalkthrough />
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
