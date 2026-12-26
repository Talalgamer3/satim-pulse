export type HealthStatus = "healthy" | "watch" | "at_risk";
export type TriageBand = "P1" | "P2" | "P3";
export type TriageStatus = "open" | "acknowledged" | "in_progress" | "resolved" | "dismissed";
export type DataSplit = "train" | "test";

export interface ProblemDetail {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance?: string;
  request_id?: string;
}

export interface HealthResponse {
  status: string;
  merchants_count: number;
  triage_count: number;
  threshold: number | null;
  wording_clean: boolean;
  pan_clean: boolean;
}

export interface NetworkKpis {
  total_merchants: number;
  healthy_count: number;
  watch_count: number;
  at_risk_count: number;
  total_tx: number;
  total_amount_dzd: number;
  avg_reject_rate: number;
  test_anomaly_days: number;
  open_p1_incidents: number;
}

export interface DailyNetworkPoint {
  date: string;
  tx_count: number;
  amount_sum: number;
  reject_rate: number;
  anomaly_count: number;
}

export interface CategoryBreakdownItem {
  category: string;
  merchant_count: number;
  total_tx: number;
  total_amount_dzd: number;
  anomaly_days: number;
  avg_health_score: number;
}

export interface AnomalyTypeBreakdownItem {
  anomaly_type: string;
  count: number;
  share: number;
}

export interface TriageCounts {
  P1: number;
  P2: number;
  P3: number;
  total: number;
}

export interface OverviewResponse {
  network_kpis: NetworkKpis;
  daily_network_series: DailyNetworkPoint[];
  category_breakdown: CategoryBreakdownItem[];
  anomaly_type_breakdown: AnomalyTypeBreakdownItem[];
  triage_counts: TriageCounts;
  threshold: number | null;
  test_window: string[];
  forecast_window: string[];
}

export interface ModelMetricsRow {
  model_name: string;
  selected: boolean;
  threshold: number;
  episode_precision: number;
  episode_recall: number;
  episode_f1: number;
  day_precision: number;
  day_recall: number;
  day_f1: number;
  pr_auc: number;
  false_alarm_rate: number;
  mean_detection_delay_days: number;
  n_true_days: number;
  n_pred_days: number;
  n_true_episodes: number;
  n_pred_episodes: number;
  passes_precision_guardrail: boolean;
}

export interface ModelComparisonResponse {
  selected_model: string;
  threshold: number | null;
  models: ModelMetricsRow[];
}

export interface RunSummaryResponse {
  rows: Record<string, unknown>;
  test_window: string[];
  forecast_window: string[];
  forecast_rows: number;
  threshold: number;
  train: Record<string, unknown>;
  test: Record<string, unknown>;
  triage_counts: TriageCounts;
  ypred_rows: number;
  input_sha256: Record<string, string>;
  runtime_sec: number;
  wording_clean: boolean;
  pan_clean: boolean;
}

export interface MerchantSummary {
  merchant_id: string;
  category: string;
  value_tier: string;
  health_score: number;
  health_status: HealthStatus;
  total_tx_30d: number;
  total_amount_30d: number;
  avg_reject_rate: number;
  anomaly_days_count: number;
  open_p1_count: number;
  last_anomaly_date: string;
  last_anomaly_type: string;
  first_seen?: string;
  last_seen?: string;
  history_days_at_test_start?: number;
  is_new_in_test?: boolean;
}

export interface MerchantListResponse {
  total: number;
  items: MerchantSummary[];
}

export interface MerchantDailyPoint {
  merchant_id: string;
  day: string;
  split: DataSplit;
  tx_count: number;
  amount_sum: number;
  avg_ticket: number;
  reject_rate: number;
  cancel_rate: number;
  max_gap_hours: number;
  base_tx_count: number;
  base_amount_sum: number;
  anomaly_score: number;
  pred_anomaly: number;
  anomaly_type: string;
  severity: string;
  primary_signal: string;
  explanation_summary?: string;
  recommended_action?: string;
  top_drivers_json?: string;
}

export interface MerchantHourlyPoint {
  merchant_id: string;
  day: string;
  hour: number;
  tx_count: number;
  rejected: number;
  cancelled: number;
  amount_sum: number;
}

export interface ForecastPoint {
  merchant_id: string;
  date: string;
  day_of_week: number;
  is_weekend: boolean;
  is_holiday: boolean;
  expected_tx_count: number;
  tx_lower: number;
  tx_upper: number;
  expected_amount_sum: number;
  amount_lower: number;
  amount_upper: number;
  forecast_source: "own_history" | "peer_blend";
}

export interface ForecastListResponse {
  total: number;
  items: ForecastPoint[];
}

export interface MerchantDetailResponse {
  profile: Record<string, unknown>;
  health: MerchantSummary;
  daily_series: MerchantDailyPoint[];
  hourly_series: MerchantHourlyPoint[];
  anomalies: MerchantDailyPoint[];
  forecasts: ForecastPoint[];
}

export interface TriageItem {
  triage_id: string;
  priority_score: number;
  priority_band: TriageBand;
  sla_hours: number;
  status: TriageStatus;
  assignee: string | null;
  note: string | null;
  updated_at: string | null;
  episode_id: string;
  episode_length: number;
  merchant_id: string;
  date: string;
  split: DataSplit;
  category: string;
  value_tier: string;
  anomaly_type: string;
  severity: string;
  anomaly_score: number;
  primary_signal: string;
  playbook_title: string;
  explanation_summary: string;
  recommended_action: string;
  top_drivers_json: string;
}

export interface TriageQueueResponse {
  total: number;
  counts: { P1: number; P2: number; P3: number };
  items: TriageItem[];
}

export interface TriageUpdatePayload {
  status: TriageStatus;
  assignee?: string | null;
  note?: string | null;
}

export interface AuditLogEntry {
  id: number;
  triage_id: string;
  action: string;
  old_status: string | null;
  new_status: string | null;
  assignee: string | null;
  note: string | null;
  created_at: string;
}

export interface AuditLogResponse {
  total: number;
  items: AuditLogEntry[];
}

export interface PlaybookEntry {
  title: string;
  recommended_action: string;
  checklist: string[];
  sla_hours: number;
}

export interface PlaybooksResponse {
  total: number;
  items: Record<string, PlaybookEntry>;
}

export interface ThresholdSimTrainMetrics {
  day_precision: number;
  day_recall: number;
  day_f1: number;
  false_alarm_rate: number;
  n_pred_days: number;
  n_true_days: number;
  episode_precision: number;
  episode_recall: number;
  episode_f1: number;
  n_pred_episodes: number;
  n_true_episodes: number;
  passes_precision_guardrail: boolean;
}

export interface ThresholdSimTestSummary {
  total_rows: number;
  n_pred_days: number;
  pct_flagged: number;
  n_pred_episodes: number;
}

export interface ThresholdSimulationResponse {
  threshold: number;
  train_metrics: ThresholdSimTrainMetrics;
  test_summary: ThresholdSimTestSummary;
}

export interface AskCitation {
  source: string;
  ref: string;
  label: string;
}

export interface AskHighlight {
  label: string;
  value: string;
}

export interface AskRequest {
  question: string;
}

export interface AskResponse {
  question: string;
  intent: string;
  answer: string;
  highlights: AskHighlight[];
  citations: AskCitation[];
  suggested_followups: string[];
  grounded: boolean;
}
