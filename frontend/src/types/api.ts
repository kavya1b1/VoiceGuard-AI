export interface User {
  id: string;
  tenant_id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface ConversationSummary {
  id: string;
  tenant_id: string;
  agent_id: string | null;
  external_agent_id: string | null;
  external_call_id: string | null;
  idempotency_key: string | null;
  source: string;
  language: string;
  duration_seconds: number | null;
  is_synthetic: boolean;
  transcription_provider: string | null;
  transcription_simulated: boolean | null;
  outcome_reasons: string[];
  audit_status: string;
  compliance_outcome: string;
  risk_score: number;
  violation_count: number;
  verified_violation_count: number;
  unverified_finding_count: number;
  highest_severity: string | null;
  policy_version_bundle: string | null;
  evaluator_version: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  audited_at: string | null;
}

export interface TranscriptSegment {
  id: string;
  segment_index: number;
  speaker: string;
  text: string;
  start_time: number | null;
  end_time: number | null;
  confidence: number | null;
}

export interface ConversationDetail extends ConversationSummary {
  raw_transcript: string;
  normalized_transcript: string;
  file_sha256: string | null;
  metadata_json: Record<string, unknown>;
  segments: TranscriptSegment[];
}

export interface PaginatedConversations {
  items: ConversationSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface VerificationResult {
  id: string;
  evidence_matched: boolean;
  policy_ref_valid: boolean;
  timestamp_valid: boolean;
  confidence_valid: boolean;
  contradiction_detected: boolean;
  verification_status: string;
  rejection_reason: string | null;
  verified_at: string;
}

export interface AuditFinding {
  id: string;
  conversation_id: string;
  audit_job_id: string;
  policy_id: string | null;
  policy_version_id: string | null;
  policy_code: string;
  policy_version: number;
  category: string;
  severity: string;
  confidence: number;
  explanation: string;
  evidence_quote: string;
  speaker: string;
  timestamp_start: number | null;
  timestamp_end: number | null;
  source_engine: string;
  verification_status: string;
  created_at: string;
  verification_result: VerificationResult | null;
}

export interface AuditEvent {
  id: string;
  tenant_id: string;
  conversation_id: string;
  audit_job_id: string | null;
  event_type: string;
  status: string;
  policy_version_bundle: string | null;
  evaluator_version: string | null;
  verifier_version: string | null;
  duration_ms: number | null;
  retry_count: number;
  error_message: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PaginatedAuditEvents {
  items: AuditEvent[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface PolicyVersion {
  id: string;
  policy_id: string;
  version: number;
  code: string;
  name: string;
  description: string;
  category: string;
  severity: string;
  detection_method: string;
  rule_config: Record<string, unknown>;
  criticality_weight: number;
  enabled: boolean;
  created_at: string;
}

export interface Policy {
  id: string;
  tenant_id: string;
  code: string;
  name: string;
  description: string;
  category: string;
  severity: string;
  detection_method: string;
  rule_config: Record<string, unknown>;
  criticality_weight: number;
  enabled: boolean;
  current_version: number;
  created_at: string;
  updated_at: string;
  versions: PolicyVersion[];
}

export interface AnalyticsOverview {
  total_conversations: number;
  completed_conversations: number;
  compliant_conversations: number;
  flagged_conversations: number;
  review_required_conversations: number;
  indeterminate_conversations: number;
  critical_violations: number;
  processing_failures: number;
  pending_or_incomplete: number;
  compliance_rate_pct: number;
  avg_risk_score: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  p99_latency_ms: number;
  daily_trends: {
    date: string;
    total: number;
    compliant: number;
    flagged: number;
    review_required: number;
    failed: number;
  }[];
  window_start: string | null;
  window_end: string | null;
  severity_distribution: { severity: string; count: number }[];
  category_distribution: { category: string; count: number; verified_count: number }[];
}

export interface AnalyticsViolations {
  category_distribution: { category: string; count: number; verified_count: number }[];
  policy_performance: {
    policy_code: string;
    policy_name: string;
    category: string;
    severity: string;
    total_triggers: number;
    verified_triggers: number;
    rejected_triggers: number;
  }[];
  policy_performance_total: number;
  page: number;
  page_size: number;
  risk_distribution: { bucket: string; count: number }[];
  failure_count: number;
  indeterminate_count: number;
  review_required_count: number;
  latency_percentiles: Record<string, number>;
}

export interface SystemHealth {
  status: string;
  version: string;
  environment: string;
  components: {
    name: string;
    status: string;
    latency_ms: number | null;
    details: string | null;
  }[];
  queue_depth: number;
  active_workers: number;
  ai_provider: string;
  whisper_provider: string;
  stt_simulated: boolean;
  evaluator_is_demo: boolean;
}

export interface PublicConfig {
  environment: string;
  demo_mode: boolean;
  show_demo_credentials: boolean;
  ai_provider: string;
  stt_simulated: boolean;
}

export interface SystemMetrics {
  total_jobs: number;
  queued_jobs: number;
  running_jobs: number;
  completed_jobs: number;
  failed_jobs: number;
  dead_letter_jobs: number;
  avg_total_ms: number;
  avg_policy_ms: number;
  avg_ai_ms: number;
  avg_verification_ms: number;
  throughput_per_minute: number;
  window_hours: number;
  provider_status: Record<string, string>;
}
