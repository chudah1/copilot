export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface Holding {
  id: string;
  ticker: string;
  canonical_ticker?: string;
  name: string;
  exchange: string | null;
  quantity: number;
  average_cost_basis: number;        // per-share cost in the selected portfolio currency
  average_cost_native: number | null; // per-share cost in the instrument's native currency
  currency: string;                   // instrument's native currency (e.g. USD)
  current_price: number | null;       // latest price per share, native currency
  current_value: number | null;       // market value in the selected portfolio currency
  portfolio_currency?: string;         // currency actually used for portfolio values
  preferred_currency?: string;         // user's requested currency
  fx_unavailable?: boolean;
  sector: string | null;
  geography: string | null;
  asset_class: string | null;
  last_updated_at: string;
}

export interface Thesis {
  id: string;
  holding_id: string;
  status: "draft" | "active" | "needs_review" | "invalidated";
  thesis_kind: "company" | "portfolio_role" | "plan";
  why_own_it: string;
  must_remain_true: string | null;
  what_would_change_my_mind: string | null;
  confidence: "high" | "medium" | "low";
  review_cadence_days: number;
  ai_summary: string | null;
  interpretation: Record<string, unknown> | null;
  source: "user" | "ai_assisted";
  created_at: string;
  updated_at: string;
  case_changed_at?: string | null;
  invalidated_at: string | null;
  invalidation_reason: string | null;
}

export interface StressTestResult {
  ticker: string;
  bear_case: string;
  key_risks: string[];
  risk_groups: Array<{
    category: string;
    items: string[];
  }>;
  blind_spots: string[];
  what_to_watch: string[];
  current_price: number | null;
  currency: string | null;
  cached: boolean;
  source_notes: Array<{
    label: string;
    detail: string;
    source: string;
    url: string | null;
  }>;
  candidate_signals: CandidateSignal[];
}

export interface ThesisAssistResponse {
  why_own_it: string;
  must_remain_true: string;
  what_would_change_my_mind: string;
  ai_summary: string;
  interpretation: Record<string, unknown>;
  source: "ai_assisted";
}

export interface ThesisDecompositionSignal {
  id: string;
  signal_type: string;
  signal_label: string | null;
  signal_config_json: Record<string, unknown> | null;
  rationale: string | null;
  confidence: number | null;
  confirmation_required: boolean;
  user_confirmed: boolean | null;
  active: boolean;
  created_at: string;
}

export interface ThesisDecompositionEntity {
  id: string;
  entity_name: string;
  entity_ticker: string | null;
  entity_type: string | null;
  relation_type: string | null;
  rationale: string | null;
  confidence: number | null;
  confirmation_required: boolean;
  user_confirmed: boolean | null;
  created_at: string;
  signals: ThesisDecompositionSignal[];
}

export interface ThesisDecompositionClaim {
  id: string;
  claim_text: string;
  claim_type: string | null;
  confidence: number | null;
  position: number;
  created_at: string;
  entities: ThesisDecompositionEntity[];
}

export interface ThesisDecomposition {
  id: string;
  thesis_id: string;
  version: number;
  status: "draft" | "confirmed" | "partially_confirmed" | "rejected" | "pending" | "failed";
  reason_type: string | null;
  monitorability: string | null;
  decomposition_confidence: number | null;
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  created_at: string;
  claims: ThesisDecompositionClaim[];
}

export interface ThesisDecompositionEnvelope {
  status: "draft" | "confirmed" | "partially_confirmed" | "rejected" | "pending" | "failed";
  message: string | null;
  decomposition: ThesisDecomposition | null;
}

export interface ConfirmDecompositionRequest {
  decomposition_id: string;
  entities: Array<{
    id: string;
    user_confirmed: boolean;
  }>;
  signals: Array<{
    id: string;
    user_confirmed: boolean;
    active: boolean;
  }>;
}

export interface CalculationReceipt {
  version: 1;
  basis?: number | null;
  scale?: number | null;
  unit_label?: string | null;
  condition: string;
  threshold: string;
  operator: "<" | "<=" | ">" | ">=" | "==";
  kind: "level" | "increase" | "decrease";
  unit: string; // "number", "%", "points", or the verified source currency (code or symbol).
  results: string[];
  inputs: { metric: string; quantity: string; period: string; quote: string }[];
  plan: {
    steps: {
      operation: "add" | "subtract" | "multiply" | "divide" | "percentage" | "change"
        | "points" | "average" | "rolling_sum" | "rolling_average";
      inputs: string[];
    }[];
    outputs: string[];
  };
}

export interface MonitoringEvent {
  id: string;
  holding_id: string;
  thesis_id: string;
  event_type: string;
  severity: "info" | "warning" | "thesis_breaking";
  title: string;
  summary: string;
  source_url: string | null;
  ai_analysis: string | null;
  review_action: "reaffirmed" | "ignored" | "lowered_confidence" | "weakened" | "rewrite" | "invalidated" | "not_relevant" | null;
  review_notes: string | null;
  claim_id: string | null;
  signal_id: string | null;
  signal_label: string | null;
  matched_signal_ids?: string[];
  evidence_type: string | null;
  evidence_summary: string | null;
  calculation?: CalculationReceipt | null;
  verdict: "supports" | "threatens" | "neutral" | "review" | null;
  created_at: string;
}

export interface ClaimEvidenceItem {
  id: string;
  calculation?: CalculationReceipt | null;
  event_type: string;
  severity: "info" | "warning" | "thesis_breaking";
  verdict: "supports" | "threatens" | "neutral" | "review" | null;
  title: string;
  summary: string;
  ai_analysis: string | null;
  source_url: string | null;
  created_at: string;
}

export interface ClaimCheckInState {
  prior_decision?: import("@/lib/decision-journal").PriorClaimDecision | null;
  claim_id: string | null;
  label: string;
  case_section: "why_own_it" | "must_remain_true" | "what_would_change_my_mind" | null;
  status: "holds" | "weakened" | "broken";
  last_reviewed_at: string | null;
  needs_review: boolean;
  needs_review_reason: string;
  supports: ClaimEvidenceItem[];
  threatens: ClaimEvidenceItem[];
  neutral: ClaimEvidenceItem[];
}

export interface ThesisCheckIn {
  thesis_id: string;
  thesis_confidence?: string;
  claims: ClaimCheckInState[];
  needs_review_count: number;
}

export interface SubmitClaimReviewsResponse {
  session_id: string;
  thesis_status: string;
  thesis_confidence: string;
}

export interface MonitoringGap {
  id: string;
  thesis_id: string | null;
  source: string;
  error_message: string;
  run_id: string;
  failed_at: string;
}

export interface HistoricalAuditResultItem {
  description: string;
  severity: "thesis_breaking" | "warning" | "info";
  verdict: "supports" | "threatens" | "review" | "neutral" | null;
  event_type: string;
  event_date: string | null;
  signal_label: string | null;
  claim_text: string | null;
  analysis: string | null;
  evidence: Record<string, unknown> | null;
}

export interface HistoricalAuditResponse {
  status: "pending" | "ready" | "empty" | "partial" | "failed";
  results: HistoricalAuditResultItem[] | null;
}

export interface ConvictionLogEntry {
  id: string;
  thesis_id: string;
  holding_id: string;
  entry_type: string;
  content: string;
  metadata_json: Record<string, unknown> | null;
  claim_id: string | null;
  signal_id: string | null;
  created_at: string;
  event_title: string | null;
  event_severity: string | null;
  what_would_change_my_mind: string | null;
  outcome: "broke" | "held" | null;
  resolution_read: string | null;
  received_at: string | null;
  bucket: string | null; // held | exited | dismissed (decision mirror grouping)
  bet_text: string | null;
  follow_up_at: string | null;
}

export interface ConvictionLogResponse {
  entries: ConvictionLogEntry[];
  reason_age_days: number | null;
  review_count: number;
}

export interface QuarterlyReviewHolding {
  holding_id: string;
  thesis_id: string;
  ticker: string;
  name: string;
  currency: string;
  current_price: number | null;
  reason_age_days: number;
  why_own_it: string;
  response: "yes_absolutely" | "probably" | "not_sure" | "no" | null;
  response_notes: string | null;
  reviewed_at: string | null;
}

export interface QuarterlyReviewCurrent {
  review_id: string;
  quarter: string;
  status: "pending" | "completed" | "skipped";
  total_holdings: number;
  completed_count: number;
  pending_count: number;
  holdings: QuarterlyReviewHolding[];
}

export interface QuarterlyReviewSubmission {
  review_id: string;
  holding_id: string;
  thesis_id: string;
  response: "yes_absolutely" | "probably" | "not_sure" | "no";
  notes: string | null;
  price_at_review: number | null;
  created_at: string;
  thesis_status: Thesis["status"];
  pending_count: number;
}

export interface PortfolioSummary {
  total_value: number;
  total_cost: number;
  total_pnl: number;
  total_pnl_pct: number;
  portfolio_currency: string;
  preferred_currency: string;
  fx_unavailable: boolean;
  holdings_count: number;
  theses_active: number;
  theses_need_review: number;
  theses_missing: number;
  top_3_concentration_pct: number;
  thesis_coverage_pct: number;
  monitorable_thesis_coverage_pct: number;
  stale_theses_count: number;
  unmonitored_holdings_count: number;
  conviction_mismatch_count: number;
  monitoring_ready: boolean;
  monitoring_message: string;
  sector_breakdown: Record<string, number>;
  geography_breakdown: Record<string, number>;
  attention_queue: Array<{
    holding_id: string;
    ticker: string;
    name: string;
    reason: string;
    priority: "critical" | "high" | "medium";
  }>;
}

export interface DigestAction {
  action_key: string;
  kind: "follow_up" | "evidence" | "refresh" | "write" | string;
  ticker: string;
  title: string;
  detail: string;
  cta_label: string;
  cta_href: string;
  priority: number;
  carried_forward: boolean;
}

export interface Digest {
  id: string;
  sent_at: string | null;
  reviewed_at: string | null;
  period_start: string;
  period_end: string;
  content: {
    html?: string;
    digest_mode?: "events" | "quiet_week" | "filing_updates" | "following" | "incomplete_check";
    following_count?: number;
    following_updated_count?: number;
    idea_count?: number;
    company_count?: number;
    story?: { slug: string; title: string; reason: string } | null;
    subject_line?: string;
    events_count?: number;
    holdings_count?: number;
    stable_holdings_count?: number;
    headline?: string;
    summary_points?: string[];
    missing_theses_count?: number;
    stale_theses_count?: number;
    open_loops_count?: number;
    open_loops?: Array<{
      loop_key: string;
      loop_type: string;
      holding_id: string;
      thesis_id: string | null;
      ticker: string;
      name: string;
      title: string;
      detail: string;
      opened_at: string;
      age_days: number;
      priority: number;
      cta_label: string;
      cta_href: string;
    }>;
    action_queue?: DigestAction[];
    next_action?: DigestAction | null;
    concentration_warning?: string;
    monitoring_receipt?: string;
    quiet_nudge?: string | null;
    consecutive_quiet_weeks?: number;
    investor_profile?: "thesis_driven" | "hearsay_driven" | null;
    next_earnings?: {
      ticker: string;
      report_date: string;
      days_until: number;
    } | null;
  };
  status: string;
}

export type CoverageStatus = "complete" | "partial" | "unavailable";

export interface HoldingPulse {
  holding_id: string;
  ticker: string;
  name: string;
  pulse_status: "intact" | "watch" | "review";
  pulse_basis: "evidence" | "case_review" | "missing_case" | "none";
  reason: string;
  assumption_label: string | null;
  latest_event_summary: string | null;
  days_since_thesis_update: number | null;
  has_thesis: boolean;
  latest_event_at: string | null;
  urgency_score: number;
  pnl_pct: number | null;
  last_checked_at: string | null;
  recent_event_count: number;
  unresolved_event_count: number;
  sources_count: number | null;
  coverage_status?: CoverageStatus | null;
  last_check_now_at?: string | null;
  last_check_now_status?: CoverageStatus | null;
  last_check_now_events?: number | null;
}

export interface PortfolioPulse {
  pulses: HoldingPulse[];
  next_digest_at: string | null;
}

export interface DashboardSummaryMetrics {
  total_value: number;
  total_cost: number;
  total_pnl: number;
  total_pnl_pct: number;
  portfolio_currency: string;
  preferred_currency: string;
  fx_unavailable: boolean;
  holdings_count: number;
  monitored_count: number;
  needs_decision_count: number;
  changed_count: number;
  needs_written_case_count: number;
  drafts_ready_count: number;
  drafts_pending_count: number;
}

export interface DashboardPortfolioState {
  kind: "needs_decision" | "changed" | "needs_written_case" | "calm";
  primary_holding_id: string | null;
  primary_ticker: string | null;
  assumption_label: string | null;
  needs_decision_count: number;
  changed_count: number;
  needs_written_case_count: number;
}

export interface DashboardWorkspaceItem {
  holding: Holding;
  thesis_id: string | null;
  decision_state: "needs_decision" | "changed" | "needs_written_case" | "calm";
  case_quality: "missing" | "weak" | "review_overdue" | "workable" | "sharp";
  pulse_status: "intact" | "watch" | "review" | null;
  pulse_basis: "evidence" | "case_review" | "missing_case" | "none" | null;
  assumption_label: string | null;
  reason: string;
  latest_event_summary: string | null;
  urgency_score: number;
  days_since_thesis_update: number | null;
  review_cadence_days: number | null;
}

export interface DashboardBlindSpot {
  holding: Holding;
  thesis_id: string | null;
  blind_spot_kind: "missing" | "weak" | "review_overdue" | "workable";
  reason: string;
  review_cadence_days: number | null;
  days_since_thesis_update: number | null;
}

export interface DashboardRecentDecision {
  holding_id: string;
  thesis_id: string;
  ticker: string;
  name: string;
  entry_type: string;
  action: string | null;
  assumption_label: string | null;
  content: string;
  created_at: string;
}

export interface DashboardDecisionPattern {
  kind: string;
  tone: "warning" | "calm" | "neutral" | string;
  headline: string;
  detail: string;
  instances: number;
  hits: number;
}

export interface DashboardDecisionMemory {
  resolved_count: number;
  open_followups_count: number;
  has_pattern: boolean;
  primary_pattern: DashboardDecisionPattern | null;
  secondary_patterns: DashboardDecisionPattern[];
}

export interface DashboardCoachModeStats {
  presented_count: number;
  acted_count: number;
  skipped_count: number;
  resolved_count: number;
  helpful_count: number;
  hurt_count: number;
}

export interface DashboardCoachMemory {
  total_presented: number;
  acted_count: number;
  skipped_count: number;
  last_feedback: "presented" | "acted" | "skipped" | null;
  last_mode: string | null;
  mode_stats: Record<string, DashboardCoachModeStats>;
}

export interface DashboardOpenLoop {
  loop_key: string;
  loop_type: "claim_review" | "quarterly_unsure" | "review_overdue" | "weak_thesis" | "draft_unreviewed" | string;
  holding_id: string;
  thesis_id: string | null;
  ticker: string;
  name: string;
  title: string;
  detail: string;
  opened_at: string;
  age_days: number;
  priority: number;
  cta_label: string;
  cta_href: string;
}

export interface DashboardCommandCenterHolding {
  holding: Holding;
  thesis_id: string | null;
  workflow_state: "no_thesis" | "draft_ready" | "signals_unconfirmed" | "calm" | "review_due" | "pressure_building" | "decision_needed" | string;
  workflow_label: string;
  workflow_reason: string;
  primary_cta_label: string;
  primary_cta_href: string;
  pulse_status: "intact" | "watch" | "review" | null;
  pulse_basis: "evidence" | "case_review" | "missing_case" | "none" | null;
  assumption_label: string | null;
  case_quality: "missing" | "weak" | "review_overdue" | "workable" | "sharp" | string | null;
  days_since_thesis_update: number | null;
  latest_event_summary: string | null;
  supporting_title: string | null;
  supporting_summary: string | null;
  supporting_created_at: string | null;
  open_loop_count: number;
  open_loop_title: string | null;
  open_loop_detail: string | null;
}

export interface DashboardCommandCenterSection {
  kind: "needs_review" | "held_up" | "unclear_theses" | "decision_debt" | string;
  title: string;
  count: number;
  empty_copy: string;
  items: DashboardCommandCenterHolding[];
}

export interface DashboardCommandCenter {
  investor_profile?: "thesis_driven" | "hearsay_driven" | null;
  summary: {
    needs_review_count: number;
    held_up_count: number;
    unclear_theses_count: number;
    decision_debt_count: number;
  };
  sections: DashboardCommandCenterSection[];
}

export interface DashboardWorkspace {
  investor_profile: "thesis_driven" | "hearsay_driven" | null;
  portfolio_state: DashboardPortfolioState;
  summary_metrics: DashboardSummaryMetrics;
  top_decision: DashboardWorkspaceItem | null;
  watchlist: DashboardWorkspaceItem[];
  blind_spots: DashboardBlindSpot[];
  recent_decisions: DashboardRecentDecision[];
  decision_memory: DashboardDecisionMemory;
}

export interface DashboardOverview {
  workspace: DashboardWorkspace;
  command_center: DashboardCommandCenter;
  pulse: PortfolioPulse;
  open_loops: DashboardOpenLoop[];
}

export interface UpcomingEarnings {
  holding_id: string;
  ticker: string;
  name: string;
  report_date: string;
  days_until: number;
}

export interface PricePoint {
  date: string;
  close: number;
}

export interface PriceHistoryEvent {
  date: string;
  title: string;
  verdict: "supports" | "threatens" | "review" | "neutral" | null;
  severity: "info" | "warning" | "thesis_breaking";
}

export interface PriceHistoryResponse {
  ticker: string;
  currency: string;
  thesis_anchored: boolean;
  start_date: string;
  points: PricePoint[];
  events: PriceHistoryEvent[];
  average_cost: number | null;
}

export interface UserPreferences {
  display_name: string;
  digest_frequency: string;
  digest_day: string;
  digest_time: string;
  earnings_alerts: boolean;
  following_alerts: boolean;
  following_digest: boolean;
  idea_email: "app" | "changes" | "digest";
  quarterly_review_reminders: boolean;
  email_enabled: boolean;
  notification_sensitivity: string;
  portfolio_currency: string;
}


export interface PortfolioTrend {
  snapshot_date: string | null;
  new_event_count: number;
  top_3_concentration_pct: number | null;
  thesis_coverage_pct: number | null;
  monitorable_pct: number | null;
  unmonitored_count: number | null;
  holdings_count: number | null;
}

export interface HealthCheckCandidate {
  event_type: string;
  description: string;
  severity: string | null;
  ai_analysis: string | null;
}

export interface WatchHintStatus {
  metric: string;
  operator: string;
  threshold: number;
  actual_value: number;
  breached: boolean;
  rationale: string;
}

export interface HealthCheckResult {
  thesis_id: string;
  ticker: string;
  current_price: number | null;
  currency: string;
  sector: string | null;
  pe_ratio: number | null;
  market_cap: number | null;
  upcoming_earnings_date: string | null;
  recent_earnings_surprise_pct: number | null;
  candidates: HealthCheckCandidate[];
  watch_hints_status: WatchHintStatus[];
  recent_news_count: number;
  coverage_status: CoverageStatus;
  thesis_assessment: "all_clear" | "watch" | "review_needed" | "partial" | "unavailable";
  checked_at: string;
}

export interface BrokerConnection {
  id: string;
  broker_type: string;
  status: string;
  last_synced_at: string | null;
  created_at: string;
}

export interface MarketSnapshot {
  current_price: number | null;
  price_change_pct: number | null;
  cost_basis: number | null;
  pnl: number | null;
  pnl_pct: number | null;
  sector: string | null;
  pe_ratio: number | null;
  market_cap: number | null;
  upcoming_earnings_date: string | null;
  recent_news_count: number;
  watch_hints_ok: number;
  watch_hints_total: number;
  checked_at: string | null;
}

export interface CheckNowResponse {
  status: "running" | "completed" | "partial" | "unavailable" | "rate_limited";
  started_at?: string | null;
  events_created: number;
  next_available_at: string | null;
  snapshot: MarketSnapshot | null;
}

export interface PortfolioSnapshot {
  total_value: number;
  total_cost: number;
  holdings_count: number;
  top_3_concentration_pct: number;
  sector_breakdown: Record<string, number>;
}

export interface SimulationWarning {
  warning_type: string;
  message: string;
}

export interface SimulateTradeResponse {
  ticker: string;
  name: string;
  simulated_quantity: number;
  simulated_price: number;
  simulated_value: number;
  simulated_currency: string;
  portfolio_currency: string;
  preferred_currency: string;
  fx_unavailable: boolean;
  before: PortfolioSnapshot;
  after: PortfolioSnapshot;
  warnings: SimulationWarning[];
}

export interface CounterThesisResponse {
  thesis_id: string;
  bear_case: string;
  key_risks: string[];
  blind_spots: string[];
  suggested_additions: string[];
  generated_at: string;
}

export interface OnboardingState {
  portfolio_connected: boolean;
  drafts_generated_at: string | null;
  drafts_reviewed_at: string | null;
  wizard_skipped_at: string | null;
  wizard_completed_at: string | null;
  reasons_written_count: number;
  investor_profile: "thesis_driven" | "hearsay_driven" | null;
}

export interface DraftItem {
  draft_id: string;
  holding_id: string;
  ticker: string;
  name: string;
  status: "pending" | "ready" | "failed" | "reviewed";
  thesis_id: string | null;
  why_own_it: string | null;
  must_remain_true: string | null;
  what_would_change_my_mind: string | null;
}

export interface DraftStatus {
  total: number;
  ready: number;
  pending: number;
  failed: number;
  reviewed: number;
  drafts: DraftItem[];
}

export interface LivePrice {
  ticker: string;
  current_price: number | null;
  current_value: number | null;
  currency: string;
  portfolio_currency: string;
  preferred_currency: string;
  fx_unavailable: boolean;
}

export interface HoldingContext {
  holding_id: string;
  ticker: string;
  canonical_ticker?: string;
  name: string;
  sector: string | null;
  current_price: number | null;
  current_value: number | null;
  quantity: number;
  average_cost_basis: number;
  portfolio_currency?: string;
  preferred_currency?: string;
  fx_unavailable?: boolean;
}

export interface CandidateSignal {
  signal_type: "price_move" | "revenue_growth" | "earnings_growth" | "news_watch";
  label: string;
  threshold_pct: number;
  rationale: string;
  operator: ">=" | "<=" | ">" | "<" | null;
  // news_watch (qualitative) only:
  watch_for?: string | null;
  direction?: "threatens" | "supports" | null;
}

export interface ClaimVerdict {
  claim_id: string;
  claim_text: string;
  verdict: "holds" | "watch" | "broken" | "unclear";
  explanation: string;
  evidence: string | null;
}

export interface EarningsReviewResult {
  thesis_id: string;
  ticker: string;
  verdicts: ClaimVerdict[];
  overall_assessment: "thesis_intact" | "watch" | "thesis_challenged";
  summary: string;
  fiscal_quarter: string | null;
  earnings_surprise_pct: number | null;
  log_entry_id: string;
  reviewed_at: string;
}

export interface ReviewedItem {
  ticker: string;
  headline: string;
  reason: string;
  source_label: string;
  url: string | null;
  published_at: string | null;
  matched_signal_labels: string[];
}

export interface SupportingItem {
  event_id: string;
  ticker: string;
  title: string;
  summary: string;
  ai_analysis: string | null;
  evidence_summary: string | null;
  severity: string;
  event_type: string;
  source_url: string | null;
  created_at: string;
  assumption_label: string | null;
}
