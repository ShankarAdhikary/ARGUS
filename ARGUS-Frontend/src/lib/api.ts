import type {
  AlertRecord,
  AlertRule,
  AuditEntry,
  AuthUser,
  CaseDetail,
  CaseEntityLink,
  CaseSummary,
  CentralityRow,
  GraphElements,
  EntityType,
  IngestionHealth,
  PatternRecord,
  PatternTimeline,
  MergeRequestRecord,
  MergeStatus,
  RelatedCase,
  Officer,
  BulkResult,
  AccountHolder,
  ManagedUser,
  AlertRuleType,
  NotificationPrefs,
  RulePreview,
  SavedSearch,
  EvidenceCustody,
  SavedSearchRun,
  Watchlist,
  WatchlistItem,
  RepeatVictimsResponse,
  WsrsBreakdown,
  HotspotCollection,
  LedgerResponse,
  EvidenceVerification,
  VoiceResult,
  FingerprintMatchResult,
  FingerprintEnrollResult,
  FingerprintStatus,
  RiskForecastResponse,
  WsrsLeaderboardResponse,
  VoiceprintStatus,
  VoiceprintMatchResult,
  VoiceprintEnrollResult,
  ResolutionDecision,
  Role,
} from "../types";

import { API_BASE_URL, TOKEN_KEY, USER_KEY } from "./session";
import { clearOidcSession, ensureFreshToken, oidcSessionActive, refreshAccessToken } from "./oidcSession";

export { API_BASE_URL };

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): AuthUser | null {
  const raw = localStorage.getItem(USER_KEY);
  return raw ? (JSON.parse(raw) as AuthUser) : null;
}

export function storeSession(token: string, user: AuthUser): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  clearOidcSession();
}

const REQUEST_TIMEOUT_MS = 30_000;
// Face-model inference on CPU can take a while, especially on the first call after a restart.
const BIOMETRIC_TIMEOUT_MS = 120_000;

async function request<T>(path: string, options: RequestInit = {}, retried = false): Promise<T> {
  await ensureFreshToken();                      // single sign-on sessions renew shortly before the access token expires
  const token = getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), path.startsWith("/api/v1/biometric") || path.startsWith("/api/v1/ingest/voice") ? BIOMETRIC_TIMEOUT_MS : REQUEST_TIMEOUT_MS);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      signal: options.signal ?? controller.signal,
    });
  } catch (err) {
    clearTimeout(timeoutId);
    if (err instanceof Error && err.name === "AbortError") {
      throw new ApiError("Request timed out. The server may be slow — please try again.", 408);
    }
    throw new ApiError("Network error — is the server running?", 0);
  }
  clearTimeout(timeoutId);

  // Session expired — redirect to login without throwing a cryptic error
  // Wrong passwords / wrong MFA codes are 401s too, but they are form errors, not an expired session.
  if (response.status === 401 && !path.startsWith("/api/v1/auth/login") && !path.startsWith("/api/v1/auth/mfa/")) {
    // A single sign-on session may only have an expired access token: renew once and repeat the call before giving up.
    if (!retried && oidcSessionActive() && (await refreshAccessToken())) return request<T>(path, options, true);
    clearSession();
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.replace(`/login?expired=1&next=${next}`);
    throw new ApiError("Session expired. Redirecting to sign-in…", 401);
  }

  const contentType = response.headers.get("content-type") ?? "";
  const body = contentType.includes("application/json")
    ? await response.json().catch(() => ({}))
    : await response.text();

  if (!response.ok) {
    const detail = typeof body === "object" && body && "detail" in body ? (body as Record<string, unknown>).detail : undefined;
    const message =
      detail !== undefined
        // Structured errors (e.g. a fingerprint that is too poor to enrol) carry their text in detail.message.
        ? Array.isArray(detail)
          // FastAPI validation errors (422) arrive as a list of {msg, loc, ...}.
          ? detail.map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg).replace(/^Value error, /, "") : String(d))).join("; ")
          : typeof detail === "object" && detail && "message" in detail ? String((detail as Record<string, unknown>).message) : String(detail)
        : typeof body === "object" && body && "message" in body
        ? String((body as Record<string, unknown>).message)
        : `Request failed (${response.status})`;
    throw new ApiError(message, response.status, detail && typeof detail === "object" ? (detail as Record<string, unknown>) : undefined);
  }
  return body as T;
}

async function requestBlob(path: string, options: RequestInit = {}): Promise<{ blob: Blob; headers: Headers }> {
  await ensureFreshToken();
  const token = getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  if (!response.ok) {
    const text = await response.text();
    let message = text;
    try { const d = (JSON.parse(text) as { detail?: unknown }).detail; if (typeof d === "string") message = d; } catch { /* not JSON */ }
    throw new ApiError(message || `Request failed (${response.status})`, response.status);
  }
  return { blob: await response.blob(), headers: response.headers };
}

export class ApiError extends Error {
  status: number;
  /** The structured `detail` object when the API sent one (e.g. quality_check for a fingerprint that was refused). */
  detail?: Record<string, unknown>;
  constructor(message: string, status: number, detail?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

// ---------------------------------------------------------------------------
// Live endpoints (already implemented on the backend)
// ---------------------------------------------------------------------------

export function health() {
  return request<{ status: string; dependencies: Record<string, boolean> }>("/health");
}

export function ingestDataset(file: File, caseId?: string, justification?: string) {
  const form = new FormData();
  form.append("file", file);
  if (caseId) form.append("case_id", caseId);
  if (justification) form.append("justification", justification);
  return request<Record<string, unknown>>("/api/v1/ingest", { method: "POST", body: form });
}

export function ocrCaseScan(file: File, caseId: string, language = "eng+hin+ben", justification?: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("case_id", caseId);
  form.append("language", language);
  if (justification) form.append("justification", justification);
  return request<Record<string, unknown>>("/api/v1/ingest/ocr", { method: "POST", body: form });
}

export type FirReviewedLine = { page: number; line: number; text: string; field: string | null };

export function reviewFirFields(caseId: string, sourceFileId: string, fileSha256: string, lines: FirReviewedLine[], justification?: string) {
  return request<Record<string, unknown>>("/api/v1/fir-fields/review", {
    method: "POST",
    body: JSON.stringify({ case_id: caseId, source_file_id: sourceFileId, file_sha256: fileSha256, lines, justification }),
  });
}

export function importCaseCsv(file: File, caseId: string, kind: "cdr" | "bank", justification?: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("case_id", caseId);
  if (justification) form.append("justification", justification);
  return request<Record<string, unknown>>(`/api/v1/import/${kind}`, { method: "POST", body: form });
}

export function ingestVoice(audio: Blob, filename: string, language?: string) {
  const form = new FormData();
  form.append("file", audio, filename);
  if (language) form.append("language", language);
  return request<VoiceResult>("/api/v1/ingest/voice", { method: "POST", body: form });
}

export function ingestText(sourceId: string, text: string, sourceType = "fir") {
  return request<Record<string, unknown>>("/api/v1/ingest/text", {
    method: "POST",
    body: JSON.stringify({ source_id: sourceId, text, source_type: sourceType }),
  });
}

export function getJob(jobId: string) {
  return request<Record<string, unknown>>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
}

export function searchFirs(q: string) {
  return request<{ status: string; count: number; results: ApiRecordList }>(`/api/v1/search/firs?q=${encodeURIComponent(q)}`);
}

export function searchMasterDossier(query: string) {
  return request<{ status: string; total_matches: number; dossier_records: ApiRecordList }>(
    `/api/v1/search/master-dossier?query=${encodeURIComponent(query)}`
  );
}

export function searchJudgesView(prison = "All") {
  return request<{ status: string; count: number; results: ApiRecordList }>(
    `/api/v1/search/judges-view?prison=${encodeURIComponent(prison)}`
  );
}

export function networkAccused(accusedName: string, caseId?: string, justification?: string, before?: string) {
  const params = new URLSearchParams({ accused_name: accusedName });
  if (caseId) params.set("case_id", caseId);
  if (justification) params.set("justification", justification);
  if (before) params.set("before", before);
  return request<Record<string, unknown>>(`/api/v1/network/accused?${params}`);
}

export function networkPath(source: string, target: string, caseId?: string, justification?: string) {
  const params = new URLSearchParams({ source, target });
  if (caseId) params.set("case_id", caseId);
  if (justification) params.set("justification", justification);
  return request<{ status: string; nodes: GraphElements["nodes"]; edges: GraphElements["edges"] }>(
    `/api/v1/network/path?${params}`,
  );
}

export function networkPhone(phoneNumber: string, caseId?: string, justification?: string) {
  const params = new URLSearchParams({ phone_number: phoneNumber });
  if (caseId) params.set("case_id", caseId);
  if (justification) params.set("justification", justification);
  return request<Record<string, unknown>>(`/api/v1/network/phone?${params}`);
}

export function networkFinancial(accountId: string, caseId?: string, justification?: string) {
  const params = new URLSearchParams({ account_id: accountId });
  if (caseId) params.set("case_id", caseId);
  if (justification) params.set("justification", justification);
  return request<Record<string, unknown>>(`/api/v1/network/financial?${params}`);
}

export function burners(threshold = 2) {
  return request<{ status: string; total_flagged: number; burners: Array<{ phone: string; calls: number }> }>(
    `/api/v1/analytics/burners?threshold=${threshold}`
  );
}

export function biometricEnroll(name: string, file: File) {
  const form = new FormData();
  form.append("name", name);
  form.append("file", file);
  return request<Record<string, unknown>>("/api/v1/biometric/enroll", { method: "POST", body: form });
}

export function biometricHunt(file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<{ status: string; match_found: boolean; confidence_score?: number; suspect_data?: Record<string, unknown> }>(
    "/api/v1/biometric/hunt",
    { method: "POST", body: form }
  );
}

export function biometricUnifiedEnroll(fields: Record<string, string>, file: File) {
  const form = new FormData();
  Object.entries(fields).forEach(([key, value]) => form.append(key, value));
  form.append("file", file);
  return request<Record<string, unknown>>("/api/v1/biometric/unified-enroll", { method: "POST", body: form });
}

export function fingerprintStatus() {
  return request<FingerprintStatus>("/api/v1/biometric/fingerprint/status");
}

export function fingerprintMatch(file: File, printType: "rolled" | "latent" = "rolled", caseId?: string, justification?: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("print_type", printType);
  if (caseId) form.append("case_id", caseId);
  if (justification) form.append("justification", justification);
  return request<FingerprintMatchResult>("/api/v1/biometric/fingerprint/match", { method: "POST", body: form });
}

export function fingerprintEnroll(fields: { name: string; fir_id: string }, file: File) {
  const form = new FormData();
  form.append("name", fields.name);
  form.append("fir_id", fields.fir_id);
  form.append("file", file);
  return request<FingerprintEnrollResult>("/api/v1/biometric/fingerprint/enroll", { method: "POST", body: form });
}

/**
 * Voice biometrics. The routes only exist when the deployment has switched the feature on (VOICEPRINT_ENABLED); until the
 * evaluation has been run they answer 404. That is an expected state, not an error, so it maps to `available: false`.
 */
export async function voiceprintStatus(): Promise<VoiceprintStatus> {
  try {
    const s = await request<{ available: boolean; calibrated: boolean; enrolled: number; message: string | null; label: string }>("/api/v1/biometric/voice/status");
    return { available: s.available, enabled: true, calibrated: s.calibrated, enrolled: s.enrolled, reason: s.message ?? undefined, label: s.label };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return { available: false, enabled: false, calibrated: false, enrolled: 0,
               reason: "Speaker identification is switched off on this deployment until it has been evaluated on real recordings." };
    }
    throw err;
  }
}

export function voiceprintMatch(file: File, lawfulInterceptionRef: string, caseId?: string, justification?: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("lawful_interception_ref", lawfulInterceptionRef);
  if (caseId) form.append("case_id", caseId);
  if (justification) form.append("justification", justification);
  return request<VoiceprintMatchResult>("/api/v1/biometric/voice/match", { method: "POST", body: form });
}

export function voiceprintEnroll(fields: { name: string; fir_id: string; lawful_interception_ref: string }, file: File) {
  const form = new FormData();
  form.append("name", fields.name);
  form.append("fir_id", fields.fir_id);
  form.append("lawful_interception_ref", fields.lawful_interception_ref);
  form.append("file", file);
  return request<VoiceprintEnrollResult>("/api/v1/biometric/voice/enroll", { method: "POST", body: form });
}

export interface SightingAlert { type: string; suspect: string; explanation: string; sources: string[] }
export interface SightingInput { suspect_name: string; camera_id: string; zone: string; timestamp: string }

/** Log a manually entered sighting. `timestamp` must carry a UTC offset (toISOString() does). */
export function logSighting(input: SightingInput) {
  return request<{ status: string; suspect: string; alerts: SightingAlert[] }>("/api/v1/surveillance/event", {
    method: "POST",
    body: JSON.stringify({ ...input, match_confidence: 0 }),
  });
}

export function biometricBulkZip(file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<Record<string, unknown>>("/api/v1/biometric/bulk-upload-zip", { method: "POST", body: form });
}

export function deleteByFir(firId: string) {
  return request<Record<string, unknown>>(`/api/v1/target/delete-by-fir?fir_id=${encodeURIComponent(firId)}`, {
    method: "DELETE",
  });
}

type ApiRecordList = Array<Record<string, unknown>>;

// ---------------------------------------------------------------------------
// Platform endpoints. Errors are intentionally propagated to the UI.
// ---------------------------------------------------------------------------

interface RawSession {
  access_token: string; role: Role; full_name: string; user_id: string; employee_id: string; jurisdiction: string;
  recovery_codes?: string[]; recovery_codes_left?: number;
}

export type LoginResult =
  | { kind: "session"; token: string; user: AuthUser }
  | { kind: "mfa"; mfaToken: string; enrollment: boolean }
  | { kind: "password_change"; changeToken: string };

export interface MfaSession { token: string; user: AuthUser; recoveryCodes?: string[]; recoveryCodesLeft?: number }

function toSession(r: RawSession): MfaSession {
  return {
    token: r.access_token,
    user: { user_id: r.user_id, employee_id: r.employee_id, full_name: r.full_name, role: r.role, jurisdiction: r.jurisdiction },
    recoveryCodes: r.recovery_codes,
    recoveryCodesLeft: r.recovery_codes_left,
  };
}

export function login(employeeId: string, password: string): Promise<LoginResult> {
  return request<RawSession | { mfa_required: true; enrollment_required: boolean; mfa_token: string } | { password_change_required: true; change_token: string }>(
    "/api/v1/auth/login",
    { method: "POST", body: JSON.stringify({ employee_id: employeeId, password }) }
  ).then((r) =>
    "password_change_required" in r
      ? { kind: "password_change" as const, changeToken: r.change_token }
      : "mfa_required" in r
      ? { kind: "mfa" as const, mfaToken: r.mfa_token, enrollment: r.enrollment_required }
      : { kind: "session" as const, ...toSession(r) }
  );
}

const post = <T,>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const mfaVerify = (mfaToken: string, code: string) =>
  post<RawSession>("/api/v1/auth/mfa/verify", { mfa_token: mfaToken, code }).then(toSession);
export const mfaEnrollBegin = (mfaToken: string) =>
  post<{ secret: string; otpauth_uri: string }>("/api/v1/auth/mfa/enroll/begin", { mfa_token: mfaToken });
export const mfaEnrollComplete = (mfaToken: string, code: string) =>
  post<RawSession>("/api/v1/auth/mfa/enroll/complete", { mfa_token: mfaToken, code }).then(toSession);
export const mfaStatus = () => request<{ enabled: boolean; required: boolean; recovery_codes_left: number }>("/api/v1/auth/mfa/status");
export const mfaSetup = () => post<{ secret: string; otpauth_uri: string }>("/api/v1/auth/mfa/setup", {});
export const mfaEnable = (code: string) => post<{ enabled: boolean; recovery_codes: string[] }>("/api/v1/auth/mfa/enable", { code });
export const mfaDisable = (code: string) => post<{ enabled: boolean }>("/api/v1/auth/mfa/disable", { code });
export const adminMfaReset = (employeeId: string) =>
  post<{ employee_id: string; mfa_enabled: boolean }>(`/api/v1/admin/users/${encodeURIComponent(employeeId)}/mfa-reset`, {});

export function me() {
  return request<AuthUser>("/api/v1/auth/me");
}

export interface CaseFilters { status?: string; assigned_to?: string; priority?: string; overdue?: boolean; sort?: string }

export function listCases(filters: CaseFilters = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) if (v !== undefined && v !== "" && v !== false) q.set(k, String(v));
  return request<CaseSummary[]>(`/api/v1/cases${q.size ? `?${q}` : ""}`);
}

export function createCase(payload: Omit<CaseSummary, "case_id" | "opened_at" | "status">) {
  return request<CaseSummary>("/api/v1/cases", { method: "POST", body: JSON.stringify(payload) });
}

export function getCase(caseId: string, justification?: string) {
  const qs = justification ? `?justification=${encodeURIComponent(justification)}` : "";
  return request<CaseDetail>(`/api/v1/cases/${encodeURIComponent(caseId)}${qs}`);
}

export interface CaseShare { share_url: string; token_expires_at: string; scope: "read" }
export interface CaseShareCheck { valid: true; shared_by: string; expires_at: string; scope: "read" }

export function createCaseShare(caseId: string, justification?: string) {
  return request<CaseShare>(`/api/v1/cases/${encodeURIComponent(caseId)}/qr`, { method: "POST", body: JSON.stringify({ justification: justification || null }) });
}

export function checkCaseShare(caseId: string, token: string) {
  return request<CaseShareCheck>(`/api/v1/cases/${encodeURIComponent(caseId)}/share/check?token=${encodeURIComponent(token)}`);
}

export function addCaseEntity(caseId: string, link: Omit<CaseEntityLink, "linked_at" | "linked_by">, actor: string) {
  void actor;
  return request<CaseDetail>(`/api/v1/cases/${encodeURIComponent(caseId)}/entities`, {
    method: "POST",
    body: JSON.stringify(link),
  });
}

export function addCaseNote(caseId: string, content: string, author: string) {
  void author;
  return request<CaseDetail>(`/api/v1/cases/${encodeURIComponent(caseId)}/notes`, {
    method: "POST",
    body: JSON.stringify({ content }),
  });
}

export function listPatterns() {
  return request<PatternRecord[]>("/api/v1/patterns");
}

export function patternTimeline(patternType: string, fromDate?: string, toDate?: string, bucket: "week" | "month" = "week") {
  const q = new URLSearchParams({ pattern_type: patternType, bucket });
  if (fromDate) q.set("from_date", fromDate);
  if (toDate) q.set("to_date", toDate);
  return request<PatternTimeline>(`/api/v1/patterns/timeline?${q}`);
}

export const patternTrends = (bucket: "week" | "month" = "month") =>
  request<{ bucket: string; types: { pattern_type: string; events: number; trend: NonNullable<PatternTimeline["trend"]> }[] }>(`/api/v1/patterns/trends?bucket=${bucket}`);

export function patternFeedback(patternId: string, verdict: "useful" | "false_positive" | "escalated", note = "") {
  return request<PatternRecord>(`/api/v1/patterns/${encodeURIComponent(patternId)}/feedback`, {
    method: "POST",
    body: JSON.stringify({ verdict, note }),
  });
}

export function centrality() {
  return request<CentralityRow[]>("/api/v1/analytics/centrality");
}

export function repeatVictims() {
  return request<RepeatVictimsResponse>("/api/v1/analytics/repeat-victims");
}

export function personWsrs(person: string) {
  return request<{ person: string; wsrs: WsrsBreakdown | null }>(`/api/v1/analytics/wsrs?person_name=${encodeURIComponent(person)}`);
}

export function wsrsLeaderboard(options: number | { limit?: number; tier?: string; jurisdiction?: string } = 5) {
  const o = typeof options === "number" ? { limit: options } : options;
  const q = new URLSearchParams({ limit: String(o.limit ?? 50) });
  if (o.tier) q.set("tier", o.tier);
  if (o.jurisdiction) q.set("jurisdiction", o.jurisdiction);
  return request<WsrsLeaderboardResponse>(`/api/v1/analytics/wsrs-leaderboard?${q}`);
}

export function hotspots(category = "WOMEN_SAFETY") {
  return request<HotspotCollection>(`/api/v1/analytics/hotspots?category=${encodeURIComponent(category)}`);
}

export function riskForecast(jurisdiction: string) {
  return request<RiskForecastResponse>(`/api/v1/analytics/risk-forecast?jurisdiction=${encodeURIComponent(jurisdiction)}`);
}

export function evidenceLedger(caseId: string, justification?: string) {
  const q = new URLSearchParams({ case_id: caseId });
  if (justification) q.set("justification", justification);
  return request<LedgerResponse>(`/api/v1/evidence/ledger?${q}`);
}

export function verifyEvidence(fileId: string, justification?: string) {
  const q = justification ? `?justification=${encodeURIComponent(justification)}` : "";
  return request<EvidenceVerification>(`/api/v1/evidence/verify/${fileId.split("/").map(encodeURIComponent).join("/")}${q}`);
}

export interface ResolveCandidate {
  candidate: string;
  similarity: number;
  match_type?: string;
  /** Script-independent form of the candidate ("Ramesh", "रमेश" and "RAMESH" all give "ramesh"). */
  canonical?: string;
  resolution?: string;
  suggested?: "merge" | "possible_match";
  label?: string;
}

export function resolutionDecisions(limit = 10) {
  return request<ResolutionDecision[]>(`/api/v1/resolve/decisions?limit=${limit}`);
}

export function resolveCheck(name: string) {
  return request<ResolveCandidate[]>(`/api/v1/resolve/check?name=${encodeURIComponent(name)}`);
}

export function resolveDecision(name: string, candidate: string, decision: "confirm_merge" | "reject", similarity?: number) {
  return request<{ decision_id: string; decision: string; graph_linked: boolean }>("/api/v1/resolve/decision", {
    method: "POST",
    body: JSON.stringify({ name, candidate, decision, similarity }),
  });
}

export function listAlerts() {
  return request<AlertRecord[]>("/api/v1/alerts");
}

export const markAlertRead = (alertId: string) =>
  request<{ alert_id: string; read_status: boolean }>(`/api/v1/alerts/${encodeURIComponent(alertId)}/read`, { method: "POST" });
export const markAllAlertsRead = () => request<{ updated: number }>("/api/v1/alerts/read-all", { method: "POST" });

export interface DashboardSummary {
  firs: number; suspects: number; phones: number; accounts: number; calls: number; transactions: number; sightings: number;
}
export const dashboardSummary = () => request<DashboardSummary>("/api/v1/dashboard/summary");

export function listAlertRules() {
  return request<AlertRule[]>("/api/v1/alerts/rules");
}

export function createAlertRule(entityValue: string) {
  return request<AlertRule>("/api/v1/alerts/rules", { method: "POST", body: JSON.stringify({ rule_type: "entity", entity_value: entityValue }) });
}

export interface NewRule { rule_type: AlertRuleType; name?: string; entity_value?: string; params?: Record<string, unknown>; notify_email?: boolean; notify_sms?: boolean }
export const createRule = (r: NewRule) => request<AlertRule>("/api/v1/alerts/rules", { method: "POST", body: JSON.stringify(r) });
export const updateRule = (id: string, patch: { active?: boolean; name?: string; params?: Record<string, unknown>; notify_email?: boolean; notify_sms?: boolean }) =>
  request<AlertRule>(`/api/v1/alerts/rules/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(patch) });
export const deleteRule = (id: string) => request<{ deleted: boolean }>(`/api/v1/alerts/rules/${encodeURIComponent(id)}`, { method: "DELETE" });
export const previewRule = (rule_type: "burner_phone" | "pattern", params: Record<string, unknown>) =>
  request<RulePreview>("/api/v1/alerts/rules/preview", { method: "POST", body: JSON.stringify({ rule_type, params }) });
export const runRule = (id: string) => request<{ matches: number; created: number }>(`/api/v1/alerts/rules/${encodeURIComponent(id)}/run`, { method: "POST" });
export const alertsUnreadCount = () => request<{ unread: number; high: number }>("/api/v1/alerts/unread-count");
export const getNotificationPrefs = () => request<NotificationPrefs>("/api/v1/notifications/preferences");
export const setNotificationPrefs = (notify_email: boolean, notify_sms: boolean) =>
  request<{ notify_email: boolean; notify_sms: boolean }>("/api/v1/notifications/preferences", { method: "PUT", body: JSON.stringify({ notify_email, notify_sms }) });

export function auditLog() {
  return request<AuditEntry[]>("/api/v1/audit");
}

/**
 * Audit records are written by the backend on every protected operation.
 * Kept as a compatibility shim for pages that previously emitted client-only
 * audit entries; it never creates or stores local data.
 */
export function logAudit(_action: string, _resource: string, _user: AuthUser, _justification?: string): void {
  return;
}

export function ingestionHealth() {
  return request<IngestionHealth>("/api/v1/admin/ingestion-health");
}

export type ReportFormat = "pdf" | "docx";

export type ReportTemplate = "brief" | "dossier" | "custom";

export interface ReportExportResult {
  mode: ReportFormat;
  blob: Blob;
  exportId: string | null;
  sha256: string | null;
}

export async function exportReport(caseRecord: CaseDetail, template: ReportTemplate, sections: string[], justification?: string, format: ReportFormat = "pdf"): Promise<ReportExportResult> {
  const { blob, headers } = await requestBlob(`/api/v1/reports/export?format=${format}`, {
    method: "POST",
    body: JSON.stringify({ case_id: caseRecord.case_id, template, sections, justification }),
  });
  return { mode: format, blob, exportId: headers.get("X-Report-Export-Id"), sha256: headers.get("X-Report-Sha256") };
}

export interface ReportExportRecord { export_id: string; exported_by: string; exported_at: string; template: string; format: string; sections: string[]; sha256: string; size_bytes: number; justification: string | null }
export interface ReportVerification {
  match: boolean; sha256: string; message?: string; signature_valid?: boolean; export_id?: string; case_id?: string; case_title?: string; fir_number?: string;
  exported_by?: string; exported_at?: string; template?: string; format?: string;
}
export const reportTemplates = () => request<{ sections: string[]; templates: { key: string; label: string; sections: string[] }[] }>("/api/v1/reports/templates");
export const reportExports = (caseId: string, justification?: string) =>
  request<ReportExportRecord[]>(`/api/v1/reports/exports?case_id=${encodeURIComponent(caseId)}${justification ? `&justification=${encodeURIComponent(justification)}` : ""}`);
export function verifyReport(file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<ReportVerification>("/api/v1/reports/verify", { method: "POST", body: form });
}

export function entityTypeGuess(value: string): EntityType {
  const trimmed = value.trim();
  if (/^[+]?\d[\d\s-]{6,}$/.test(trimmed)) return "phone";
  if (/^[A-Z]{2}[- ]?\d{1,2}[- ]?[A-Z]{0,2}[- ]?\d{3,4}$/i.test(trimmed)) return "vehicle";
  return "person";
}


// ---- Suspect merge proposals and the supervisor queue
export function proposeMerge(caseId: string, primary: string, duplicate: string, reason: string) {
  return request<{ merge_id: string; status: MergeStatus }>(`/api/v1/cases/${encodeURIComponent(caseId)}/merge`, {
    method: "POST", body: JSON.stringify({ primary_suspect_id: primary, duplicate_suspect_id: duplicate, reason }),
  });
}

export function caseMergeProposals(caseId: string) {
  return request<MergeRequestRecord[]>(`/api/v1/cases/${encodeURIComponent(caseId)}/merge`);
}

export function mergeQueue(status: MergeStatus | "all" = "pending_approval") {
  return request<MergeRequestRecord[]>(`/api/v1/merge-requests?status=${status}`);
}

export function decideMerge(mergeId: string, action: "approve" | "reject" | "revert", note: string) {
  return request<MergeRequestRecord>(`/api/v1/merge-requests/${encodeURIComponent(mergeId)}/${action}`, { method: "POST", body: JSON.stringify({ note }) });
}


// ---- Case management
export type CaseChanges = { status?: CaseSummary["status"]; priority?: string; due_date?: string | null; assigned_to?: string | null; reason?: string };

export function updateCase(caseId: string, changes: CaseChanges) {
  return request<CaseSummary>(`/api/v1/cases/${encodeURIComponent(caseId)}`, { method: "PATCH", body: JSON.stringify(changes) });
}

export function bulkUpdateCases(caseIds: string[], changes: CaseChanges) {
  return request<BulkResult>("/api/v1/cases/bulk", { method: "POST", body: JSON.stringify({ case_ids: caseIds, changes }) });
}

export function caseTimeline(caseId: string, justification?: string) {
  const qs = justification ? `?justification=${encodeURIComponent(justification)}` : "";
  return request<{ event_id: string; event_type: string; actor: string; detail: Record<string, unknown>; occurred_at: string }[]>(`/api/v1/cases/${encodeURIComponent(caseId)}/timeline${qs}`);
}

export function relatedCases(caseId: string) {
  return request<RelatedCase[]>(`/api/v1/cases/${encodeURIComponent(caseId)}/related`);
}

export function listOfficers(caseId: string) {
  return request<{ managed_externally: boolean; officers: Officer[] }>(`/api/v1/officers?case_id=${encodeURIComponent(caseId)}`);
}


// ---- Financial account holders
export function accountHolders(accountId: string) {
  return request<AccountHolder[]>(`/api/v1/accounts/${encodeURIComponent(accountId)}/holders`);
}

export function linkAccountHolder(accountId: string, suspectId: string, note?: string) {
  return request<{ source: string }>("/api/v1/accounts/link", { method: "POST", body: JSON.stringify({ account_id: accountId, suspect_id: suspectId, note: note || null }) });
}

export function unlinkAccountHolder(accountId: string, suspectId: string) {
  return request<{ unlinked: boolean }>("/api/v1/accounts/unlink", { method: "POST", body: JSON.stringify({ account_id: accountId, suspect_id: suspectId }) });
}


// ---- Passwords and user management
export function changeOwnPassword(currentPassword: string, newPassword: string) {
  return request<{ changed: boolean }>("/api/v1/auth/password", { method: "POST", body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }) });
}

export function changeRequiredPassword(changeToken: string, newPassword: string) {
  return request<{ changed: boolean }>("/api/v1/auth/password/change-required", { method: "POST", body: JSON.stringify({ change_token: changeToken, new_password: newPassword }) });
}

export interface NewUser { employee_id: string; full_name: string; role: Role; jurisdiction: string; email?: string; phone?: string }

export function listUsers(params: { q?: string; role?: string; active?: boolean } = {}) {
  const q = new URLSearchParams();
  if (params.q) q.set("q", params.q);
  if (params.role) q.set("role", params.role);
  if (params.active !== undefined) q.set("active", String(params.active));
  return request<{ total: number; users: ManagedUser[] }>(`/api/v1/admin/users${q.size ? `?${q}` : ""}`);
}

export const createUser = (u: NewUser) => request<{ user: ManagedUser; temporary_password: string; unknown_jurisdiction: boolean }>("/api/v1/admin/users", { method: "POST", body: JSON.stringify(u) });
export const updateUser = (id: string, changes: Partial<Omit<ManagedUser, "employee_id">>) => request<{ user: ManagedUser; sessions_ended: boolean }>(`/api/v1/admin/users/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(changes) });
export const resetUserPassword = (id: string) => request<{ temporary_password: string }>(`/api/v1/admin/users/${encodeURIComponent(id)}/reset-password`, { method: "POST" });
export const unlockUser = (id: string) => request<{ unlocked: boolean }>(`/api/v1/admin/users/${encodeURIComponent(id)}/unlock`, { method: "POST" });
export const knownJurisdictions = () => request<string[]>("/api/v1/admin/jurisdictions");


// ---- Saved searches and watchlists
export const listSavedSearches = () => request<SavedSearch[]>("/api/v1/saved-searches");
export const createSavedSearch = (name: string, query: string, notify: boolean) => request<SavedSearch>("/api/v1/saved-searches", { method: "POST", body: JSON.stringify({ name, query, notify }) });
export const updateSavedSearch = (id: string, patch: { name?: string; notify?: boolean }) => request<SavedSearch>(`/api/v1/saved-searches/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(patch) });
export const deleteSavedSearch = (id: string) => request<{ deleted: boolean }>(`/api/v1/saved-searches/${encodeURIComponent(id)}`, { method: "DELETE" });
export const runSavedSearch = (id: string) => request<SavedSearchRun>(`/api/v1/saved-searches/${encodeURIComponent(id)}/run`, { method: "POST" });

export const listWatchlists = () => request<Watchlist[]>("/api/v1/watchlists");
export const createWatchlist = (name: string, description?: string) => request<Watchlist>("/api/v1/watchlists", { method: "POST", body: JSON.stringify({ name, description: description || null }) });
export const deleteWatchlist = (id: string) => request<{ deleted: boolean }>(`/api/v1/watchlists/${encodeURIComponent(id)}`, { method: "DELETE" });
export const getWatchlist = (id: string) => request<{ watchlist_id: string; name: string; description: string | null; items: WatchlistItem[] }>(`/api/v1/watchlists/${encodeURIComponent(id)}`);
export const addWatchlistItem = (id: string, entity_type: string, entity_value: string, note?: string) =>
  request<{ added: number }>(`/api/v1/watchlists/${encodeURIComponent(id)}/items`, { method: "POST", body: JSON.stringify({ entity_type, entity_value, note: note || null }) });
export const removeWatchlistItem = (id: string, itemId: string) => request<{ deleted: boolean }>(`/api/v1/watchlists/${encodeURIComponent(id)}/items/${encodeURIComponent(itemId)}`, { method: "DELETE" });
export const addCaseToWatchlist = (id: string, caseId: string, justification?: string) =>
  request<{ added: number; skipped: number }>(`/api/v1/watchlists/${encodeURIComponent(id)}/items/from-case/${encodeURIComponent(caseId)}${justification ? `?justification=${encodeURIComponent(justification)}` : ""}`, { method: "POST" });

export function evidenceCustody(caseId: string, fileId: string, justification?: string) {
  const q = new URLSearchParams({ case_id: caseId, file_id: fileId });
  if (justification) q.set("justification", justification);
  return request<EvidenceCustody>(`/api/v1/evidence/custody?${q}`);
}

// ---- Admin dashboards ----
export interface AuditSearch { user?: string; role?: string; action?: string[]; resource?: string; q?: string; start?: string; end?: string }
export interface AuditRow { audit_id: string; user: string; role: string; action: string; resource: string; justification: string | null; occurred_at: string; record_hash: string | null }
export interface LoginActivity {
  days: number; dormant_days: number;
  daily: { day: string; successes: number; failures: number }[];
  failing_accounts: { account: string; failed: number; lockouts: number; mfa_failed: number; last_attempt: string }[];
  last_logins: { employee_id: string; full_name: string; role: string; jurisdiction: string; active: boolean; last_login_at: string | null }[];
  dormant: { employee_id: string; full_name: string; role: string; jurisdiction: string; last_login_at: string | null }[];
}
export interface AccessReport {
  days: number;
  by_user: { user: string; role: string; out_of_jurisdiction: number; sensitive_denied: number; sensitive_views: number; exports: number }[];
  recent_denials: { occurred_at: string; user: string; role: string; action: string; resource: string }[];
  jurisdiction_matrix: { jurisdiction: string; role: string; active_users: number }[];
  investigators_without_jurisdiction: number;
}
export interface NotificationHealth { counts: { channel: string; status: string; count: number }[]; recent_errors: { channel: string; error: string; count: number; latest: string }[] }
export interface CaseAccessLog {
  case_id: string; is_sensitive: boolean;
  viewers: { user: string; role: string; events: number; denied: number; last_at: string }[];
  events: { occurred_at: string; user: string; role: string; action: string; resource: string; justification: string | null }[];
}

function auditQuery(f: AuditSearch, extra: Record<string, string | number> = {}) {
  const q = new URLSearchParams();
  for (const k of ["user", "role", "resource", "q", "start", "end"] as const) if (f[k]) q.set(k, f[k] as string);
  for (const a of f.action ?? []) q.append("action", a);
  for (const [k, v] of Object.entries(extra)) q.set(k, String(v));
  return q.toString();
}
export const searchAudit = (f: AuditSearch, limit: number, offset: number) =>
  request<{ total: number; items: AuditRow[] }>(`/api/v1/admin/audit/search?${auditQuery(f, { limit, offset })}`);
export const exportAuditCsv = async (f: AuditSearch) => (await requestBlob(`/api/v1/admin/audit/export?${auditQuery(f)}`)).blob;
export const auditActions = () => request<{ action: string; count: number }[]>("/api/v1/admin/audit/actions");
export const loginActivity = (days = 7) => request<LoginActivity>(`/api/v1/admin/login-activity?days=${days}`);
export const accessReport = (days = 30) => request<AccessReport>(`/api/v1/admin/access-report?days=${days}`);
export const notificationHealth = () => request<NotificationHealth>("/api/v1/admin/notification-health");
export const caseAccessLog = (caseId: string) => request<CaseAccessLog>(`/api/v1/cases/${encodeURIComponent(caseId)}/access-log`);

// ---- Hotspots at exact places ----
export interface HotspotPlace {
  lat: number; lon: number; name: string | null; count: number; tier: "high" | "medium" | "low";
  types: { type: string; count: number }[]; jurisdictions: string[]; precision: "point" | "station" | "district"; precision_note: string; latest: string | null;
}
export interface HotspotPoints { properties: { category: string; places: number; firs: number; explanation?: string; jurisdiction_filter?: string | null }; places: HotspotPlace[] }
export const hotspotPoints = (category = "WOMEN_SAFETY") => request<HotspotPoints>(`/api/v1/analytics/hotspot-points?category=${encodeURIComponent(category)}`);
export const hotspotCategories = () => request<{ category: string; count: number }[]>("/api/v1/analytics/hotspot-categories");

// ---- Deadlines, diary, my day ----
export interface Deadline { deadline_id: string; case_id: string; kind: string; title: string; due_on: string; status: "pending" | "done" | "cancelled"; note: string | null; created_by: string; closed_by: string | null; closed_at: string | null; days_left: number; state: "overdue" | "today" | "soon" | "later" }
export interface DeadlineList { deadlines: Deadline[]; presets: Record<string, { days: number; due_on: string }[]>; preset_note: string }
export interface DiaryEntry { entry_id: string; entry_date: string; content: string; author: string; created_at: string }
export interface MyDay {
  date: string; scope: "assigned" | "all_visible"; open_cases: number;
  deadlines: (Deadline & { case_title: string; fir_number: string })[];
  overdue_cases: { case_id: string; title: string; fir_number: string; due_date: string; days_overdue: number; priority: string }[];
  changed_by_others: { case_id: string; title: string; events: number; by: string[]; latest: string }[];
  unread_alerts: number; merges_waiting: { merge_id: string; primary: string; duplicate: string }[];
  unassigned?: { case_id: string; title: string; fir_number: string; priority: string }[];
}
const jq = (j?: string) => (j ? `?justification=${encodeURIComponent(j)}` : "");
export const listDeadlines = (caseId: string, j?: string) => request<DeadlineList>(`/api/v1/cases/${encodeURIComponent(caseId)}/deadlines${jq(j)}`);
export const addDeadline = (caseId: string, body: { kind: string; title: string; due_on: string; note?: string }, j?: string) =>
  request<Deadline>(`/api/v1/cases/${encodeURIComponent(caseId)}/deadlines${jq(j)}`, { method: "POST", body: JSON.stringify(body) });
export const updateDeadline = (caseId: string, id: string, body: { status?: string; due_on?: string; reason?: string }, j?: string) =>
  request<Deadline>(`/api/v1/cases/${encodeURIComponent(caseId)}/deadlines/${encodeURIComponent(id)}${jq(j)}`, { method: "PATCH", body: JSON.stringify(body) });
export const listDiary = (caseId: string, j?: string) => request<DiaryEntry[]>(`/api/v1/cases/${encodeURIComponent(caseId)}/diary${jq(j)}`);
export const addDiaryEntry = (caseId: string, body: { entry_date: string; content: string }, j?: string) =>
  request<DiaryEntry>(`/api/v1/cases/${encodeURIComponent(caseId)}/diary${jq(j)}`, { method: "POST", body: JSON.stringify(body) });
export const myDay = () => request<MyDay>("/api/v1/me/today");
