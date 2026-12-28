// Shared types for the ARGUS console. These mirror the live backend API
// contract documented in WORK_PLAN_24H.md.

export type Role = "investigator" | "analyst" | "supervisor" | "admin";

export interface Session {
  token: string;
  user: AuthUser;
}

export interface AuthUser {
  user_id: string;
  employee_id: string;
  full_name: string;
  role: Role;
  jurisdiction: string;
}

export type EntityType =
  | "person"
  | "phone"
  | "vehicle"
  | "location"
  | "financial_account"
  | "organization"
  | "event"
  | "fir";

export interface CaseSummary {
  case_id: string;
  title: string;
  fir_number: string;
  jurisdiction: string;
  status: "open" | "under_review" | "closed";
  is_sensitive: boolean;
  sensitivity_reason?: string;
  category?: string;
  opened_at: string;
  priority?: "low" | "normal" | "high" | "urgent";
  assigned_to?: string | null;
  assigned_to_id?: string | null;
  due_date?: string | null;
  closed_at?: string | null;
  updated_at?: string | null;
  overdue?: boolean;
}

export interface CaseEntityLink {
  entity_type: EntityType;
  entity_value: string;
  linked_by: string;
  linked_at: string;
}

export interface CaseNote {
  note_id: string;
  author: string;
  content: string;
  created_at: string;
}

export interface CaseDetail extends CaseSummary {
  entities: CaseEntityLink[];
  notes: CaseNote[];
}

export type ConfidenceTier = "high" | "medium" | "low";

export interface PatternRecord {
  pattern_id: string;
  pattern_type: string;
  confidence: number;
  description: string;
  explanation: string;
  entities: string[];
  detected_at: string;
  status: "new" | "confirmed" | "dismissed" | "escalated";
  review_note?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  source: "burner_heuristic" | "centrality" | "co_location" | "financial_cluster" | "graph_recurrence" | "co_accused";
  /** True only when a meaningful share of the linked FIRs are trafficking / exploitation-of-persons cases. */
  women_safety_flag?: boolean;
  women_safety_fir_count?: number;
  risk_tier?: "HIGH" | "MEDIUM" | "LOW";
}

export interface CentralityRow {
  entity_value: string;
  entity_type: EntityType;
  pagerank: number;
  betweenness: number;
}

export type AlertRuleType = "entity" | "burner_phone" | "pattern";

export interface AlertRule {
  rule_id: string;
  rule_type: AlertRuleType;
  name?: string | null;
  entity_value: string | null;
  params: Record<string, unknown>;
  active: boolean;
  notify_email: boolean;
  notify_sms: boolean;
  created_at: string;
  last_evaluated_at?: string | null;
  legacy?: boolean;
}

export type AlertKind = "watch" | "burner_phone" | "pattern" | "saved_search" | "case_assigned" | "case_due" | "merge_decided" | "system";

export interface AlertRecord {
  alert_id: string;
  rule_id: string;
  entity_value: string;
  message: string;
  triggered_at: string;
  read_status: boolean;
  kind?: AlertKind;
  title?: string;
  link?: string | null;
  severity?: "normal" | "high";
}

export interface NotificationPrefs {
  supported?: boolean; reason?: string; notify_email: boolean; notify_sms: boolean; email: string | null; phone: string | null;
  email_available?: boolean; sms_available?: boolean;
}

export interface RulePreview { params: Record<string, unknown>; total: number; matches: { title: string; message: string; link: string }[] }

export interface AuditEntry {
  audit_id: string;
  user: string;
  role: Role;
  action: string;
  resource: string;
  justification?: string;
  occurred_at: string;
}

export interface IngestionHealth {
  status: "healthy" | "degraded";
  lastRun: string | null;
  queued: number;
  processing: number;
  processed: number;
  quarantined: number;
}

export interface GraphNode {
  data: {
    id: string;
    label: string;
    type: EntityType;
    confidence?: number;
  };
}

export interface GraphEdge {
  data: {
    id: string;
    source: string;
    target: string;
    label?: string;
    direct: boolean;
    source_record_id?: string | null;
    source_file_id?: string | null;
    source_line?: number | null;
    confidence?: number | null;
  };
}

export interface GraphElements {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export type ApiRecord = Record<string, unknown>;

export interface RepeatVictimsResponse {
  repeat_victim_count: number;
  offense_categories: { category: string; victims: number }[];
  explanation: string;
  label: string;
}

export type WsrsTier = "HIGH" | "MEDIUM" | "LOW";

export interface WsrsFactor {
  score: number;
  label: string;
}

export interface WsrsBreakdown {
  total: number;
  tier: WsrsTier;
  factors: Record<"recency" | "repeat" | "escalation" | "network" | "geographic", WsrsFactor>;
  weights?: Record<string, number>;
  ws_fir_count: number;
  confidence: number;
  explanation: string;
  label: string;
}

export interface WsrsLeaderboardRow {
  suspect: string;
  score: number;
  tier: WsrsTier;
  wsrs: WsrsBreakdown;
  /** All FIRs linked to this person, in any jurisdiction (wsrs.ws_fir_count is the women-safety subset). */
  fir_count: number;
  jurisdictions: string[];
  computed_at: string | null;
}

export interface WsrsLeaderboardResponse {
  suspects: WsrsLeaderboardRow[];
  computed_at: string | null;
  label: string;
}

export interface HotspotCollection {
  type: "FeatureCollection";
  features: {
    type: "Feature";
    properties: { level: "high" | "medium" | "low"; cells: number };
    geometry: GeoJSON.MultiPolygon;
  }[];
  properties: { category: string | null; points: number; reason?: string; explanation?: string; confidence?: number; label: string };
}

export interface RiskForecastRow {
  jurisdiction: string;
  score: number;
  baseline_risk: number;
  projected_risk: number;
  shared_suspects: number;
  geographic_neighbour: boolean | null;
  explanation: string;
}

export interface RiskForecastResponse {
  jurisdiction: string;
  source_risk: number;
  forecast: RiskForecastRow[];
  method: string;
  confidence: number;
  label: string;
}

export interface LedgerEntry {
  ledger_id: string;
  file_id: string;
  file_name: string | null;
  file_sha256: string;
  uploaded_by: string;
  uploaded_at: string;
  size_bytes: number | null;
  row_hash: string;
  row_ok: boolean | null;
}

export interface LedgerResponse {
  entries: LedgerEntry[];
  chain: { valid: boolean; checked: number; first_break: { ledger_id: string; reason: string } | null };
}

export interface EvidenceVerification {
  intact: boolean;
  stored_hash: string;
  computed_hash: string | null;
  delta_message: string;
  chain_valid: boolean;
}

export interface VoiceEntity {
  type: string;
  value: string;
  confidence: number;
  evidence: string;
  canonical?: string | null;
}

export interface VoiceResult {
  transcript: string;
  language: string | null;
  entities: VoiceEntity[];
  suggested_fir_fields: {
    fields: { accused: string | null; mobile: string | null; location: string | null; station: string | null; date: string | null; sections: string[]; description: string };
    confidence: Record<string, number>;
    label: string;
  };
  message: string;
}

export type FingerprintPrintType = "rolled" | "latent";

export interface FingerprintQualityCheck {
  passed: boolean;
  quality_score: number;
  /** Always null: no NFIQ/NFIQ2 is computed. `method` names the measure that produced quality_score. */
  nfiq_score: number | null;
  method?: string;
  minutiae?: number;
  minimum_minutiae?: number;
  valid_blocks?: number;
  ink_blocks?: number;
}

export interface FingerprintMatchResult {
  match_found: boolean;
  print_type?: FingerprintPrintType;
  quality_check: FingerprintQualityCheck;
  quality_too_low?: boolean;
  candidates: Array<{ rank: number; name: string; fir_id: string; score: number; confidence_label: string }>;
  disclaimer: string;
}

export interface FingerprintEnrollResult {
  suspect_id: string;
  name: string;
  fir_id: string;
  enrolled_at: string;
  message: string;
}

export interface FingerprintStatus {
  engine: string;
  available: boolean;
  match_threshold: number;
  enrolled: number;
  message: string | null;
}

/** Voice biometrics. `available: false` covers both "switched off" (the API answers 404) and "engine not ready". */
export interface VoiceprintStatus {
  available: boolean;
  enabled: boolean;
  calibrated: boolean;
  enrolled: number;
  reason?: string;
  label?: string;
}

export interface VoiceprintQuality {
  passed: boolean;
  duration_seconds?: number;
  net_speech_seconds?: number;
  snr_db?: number;
  bandwidth_hz?: number;
  narrowband?: boolean;
  quality_score?: number;
}

export interface VoiceprintMatchResult {
  /** null = no decision threshold has been measured yet (ranking only): never present it as a match or a non-match. */
  match_found: boolean | null;
  calibrated: boolean;
  quality_check: VoiceprintQuality;
  candidates: Array<{ rank: number; name: string; fir_id: string; jurisdiction?: string; score: number; confidence_label: string }>;
  lawful_interception_ref: string;
  note: string | null;
  label: string;
}

export interface VoiceprintEnrollResult {
  suspect_id: string;
  name: string;
  fir_id: string;
  lawful_interception_ref: string;
  duration_seconds: number;
  net_speech_seconds: number;
  channel_quality_score: number;
  label: string;
}

export interface ResolutionDecision {
  decision_id: string;
  name: string;
  candidate: string;
  similarity: number | null;
  decision: "confirm_merge" | "reject";
  decided_by: string;
  note: string | null;
  decided_at: string;
}

export interface PatternTimelinePoint {
  /** Monday of the ISO week (YYYY-MM-DD). */
  date: string;
  count: number;
  patterns: number;
  confidence_avg: number | null;
}

export interface PatternTimeline {
  pattern_type: string;
  bucket: "week" | "month";
  trend?: { direction: "rising" | "falling" | "stable" | "new" | "insufficient_data"; change_pct: number | null; last_count: number; previous_count: number; last_period: string; previous_period: string } | null;
  supported: boolean;
  data: PatternTimelinePoint[];
  undated_events: number;
}

export type MergeStatus = "pending_approval" | "approved" | "rejected" | "reverted";

export interface MergeEvidenceSide { firs: number; jurisdictions: string[]; phones: string[] }

export interface MergeRequestRecord {
  merge_id: string;
  case_id: string;
  primary_suspect_id: string;
  duplicate_suspect_id: string;
  reason: string;
  status: MergeStatus;
  created_by: string;
  created_at: string;
  decided_by?: string | null;
  decided_at?: string | null;
  decision_note?: string | null;
  reverted_by?: string | null;
  reverted_at?: string | null;
  revert_note?: string | null;
  case_title?: string;
  case_fir?: string;
  case_jurisdiction?: string;
  evidence?: { primary: MergeEvidenceSide; duplicate: MergeEvidenceSide; shared_phones: string[]; shared_firs: string[]; name_similarity: number };
}

export interface RelatedCase {
  case_id: string; title: string; fir_number: string; jurisdiction: string; status: CaseSummary["status"];
  priority: string; is_sensitive: boolean; shared: number; shared_entities: string[];
}

export interface Officer { employee_id: string; full_name: string; role: string; jurisdiction: string }

export interface BulkResult { requested: number; updated: number; failed: number; results: { case_id: string; ok: boolean; error?: string; status?: number }[] }

export interface AccountHolder { suspect: string; source: string | null; linked_at: string | null; linked_by: string | null; note: string | null }

export interface ManagedUser {
  employee_id: string; full_name: string; role: Role; jurisdiction: string; email: string | null; phone: string | null;
  active: boolean; mfa_enabled: boolean; must_change_password: boolean; last_login_at: string | null; created_at: string | null;
}

export interface SavedSearch { search_id: string; name: string; query: string; notify: boolean; last_count: number | null; last_run_at: string | null; created_at: string }
export interface SavedSearchRun { count: number; new_count: number; results: { id: string; fir_id: string; accused?: string; station?: string; date?: string; is_new: boolean }[] }
export interface Watchlist { watchlist_id: string; name: string; description: string | null; items: number; created_at: string }
export interface WatchlistItem { item_id: string; entity_type: string; entity_value: string; note: string | null; added_at: string }

export interface CustodyEvent { kind: "uploaded" | "verified" | "included_in_report"; at: string; by: string; detail: Record<string, unknown> }
export interface EvidenceCustody {
  entry: LedgerEntry;
  position: { seq: number | null; previous_file: string | null; previous_row_ok: boolean | null; next_file: string | null; link_to_previous_ok: boolean };
  events: CustodyEvent[];
  last_verified: CustodyEvent | null;
}
