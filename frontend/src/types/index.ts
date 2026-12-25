export interface AuthStatus {
  required: boolean;
  setup_required: boolean;
  authenticated: boolean;
  username: string | null;
}

export interface DashboardSummary {
  total_accounts: number;
  active_accounts: number;
  suspended_pending_appeal: number;
  appeal_pending_review: number;
  family_restricted: number;
  unknown_accounts: number;
  error_accounts: number;
  waiting_captcha: number;
  active_takeovers: number;
  total_proxies: number;
  healthy_proxies: number;
  total_appeals_submitted: number;
  scheduler_enabled: boolean;
}

export interface AccountItem {
  id: number;
  email: string;
  has_totp_secret: boolean;
  totp_secret_masked: string | null;
  session_valid: boolean;
  session_updated_at: string | null;
  official_state: string;
  appeal_state: string;
  display_status: string;
  task_status: string;
  enabled: boolean;
  group_id: number | null;
  group_name: string | null;
  proxy_id: number | null;
  proxy_label: string | null;
  custom_proxy_masked: string | null;
  last_egress_ip: string | null;
  effective_recheck_interval_hours: number;
  effective_appeal_cooldown_hours: number;
  effective_screenshot_policy: string;
  effective_appeal_mode: string;
  effective_auto_appeal: boolean;
  recheck_interval_hours: number | null;
  appeal_cooldown_hours: number | null;
  screenshot_policy: string | null;
  appeal_mode: string | null;
  auto_appeal: boolean | null;
  last_checked_at: string | null;
  next_check_at: string | null;
  last_appeal_at: string | null;
  next_appeal_eligible_at: string | null;
  appeal_count: number;
  consecutive_errors: number;
  last_error_code: string | null;
  last_error_message: string | null;
  notes: string | null;
  latest_screenshot_id: number | null;
  active_takeover_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface AccountListResponse {
  items: AccountItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface AccountGroup {
  id: number;
  name: string;
  description: string | null;
  recheck_interval_hours: number | null;
  appeal_cooldown_hours: number | null;
  screenshot_policy: string | null;
  appeal_mode: string | null;
  auto_appeal: boolean | null;
  account_count: number;
  created_at: string;
}

export interface ProxyEndpoint {
  id: number;
  name: string;
  proxy_url_masked: string;
  protocol: string;
  host: string;
  port: number;
  region: string | null;
  max_accounts: number;
  bound_accounts: number;
  enabled: boolean;
  status: string;
  last_egress_ip: string | null;
  last_latency_ms: number | null;
  last_checked_at: string | null;
  last_error: string | null;
  created_at: string;
}

export interface CheckRun {
  id: number;
  account_id: number;
  account_email: string | null;
  run_type: string;
  trigger: string;
  engine: string;
  status: string;
  official_state_before: string | null;
  official_state_after: string | null;
  appeal_state_after: string | null;
  rpc_state_raw: number | null;
  rpc_outcome_raw: number | null;
  rpc_http_status: number | null;
  proxy_id: number | null;
  egress_ip: string | null;
  used_browser_login: boolean;
  captcha_triggered: boolean;
  error_code: string | null;
  error_message: string | null;
  log_lines: string | null;
  screenshot_ids: number[];
  screenshots?: Array<{
    id: number;
    event_type: string;
    note: string | null;
  }>;
  appeal_submitted?: boolean;
  appeal_skip_reason?: string | null;
  takeover_id: number | null;
  started_at: string;
  finished_at: string | null;
}

export interface TriggerTasksResponse {
  queued_count: number;
  queued_account_ids: number[];
  baseline_run_ids: Record<string, number>;
  skipped_reasons: Record<string, string>;
}

export interface TriggerAllTasksResponse {
  batch_trigger: string;
  action: string;
  server_time: string;
  baseline_run_id: number;
  total_count: number;
  queued_count: number;
  queued_account_ids: number[];
  skipped_reasons: Record<string, string>;
  accounts: Array<{ id: number; email: string }>;
}

export interface BatchRunsDeltaResponse {
  server_time: string;
  runs: CheckRun[];
  has_more: boolean;
}

export interface AppealEvent {
  id: number;
  account_id: number;
  account_email: string | null;
  run_id: number | null;
  mode: string;
  trigger: string;
  outcome_raw: number | null;
  outcome_ui: string;
  rpc_http_status: number | null;
  proxy_id: number | null;
  egress_ip: string | null;
  screenshot_id: number | null;
  next_eligible_at: string | null;
  requested_at: string;
  finished_at: string | null;
}

export interface ScreenshotItem {
  id: number;
  account_id: number;
  account_email: string | null;
  run_id: number | null;
  event_type: string;
  file_name: string;
  page_url: string | null;
  note: string | null;
  file_size_bytes: number;
  url: string;
  created_at: string;
}

export interface TakeoverSession {
  id: number;
  account_id: number;
  account_email: string | null;
  run_id: number | null;
  status: string;
  reason: string;
  vnc_display: number | null;
  vnc_port: number | null;
  ws_port: number | null;
  novnc_url: string | null;
  proxy_masked: string | null;
  current_url: string | null;
  screenshot_id: number | null;
  created_at: string;
  expires_at: string | null;
  resolved_at: string | null;
}

export interface SystemSettings {
  default_recheck_interval_hours: number;
  default_appeal_cooldown_hours: number;
  default_screenshot_policy: string;
  default_appeal_mode: string;
  default_auto_appeal: boolean;
  default_proxy_url: string;
  http_concurrency: number;
  browser_concurrency: number;
  scheduler_enabled: boolean;
  novnc_public_base_url: string;
  resource_autoscale_enabled: boolean;
  resource_check_interval_seconds: number;
  resource_memory_base_mb: number;
  resource_memory_per_1000_accounts_mb: number;
  resource_browser_memory_mb: number;
  resource_max_host_memory_percent: number;
  resource_disk_high_watermark_percent: number;
  resource_disk_target_percent: number;
  resource_disk_expand_step_gb: number;
  captcha_solver_enabled: boolean;
  captcha_solver_api_key: string;
  captcha_solver_timeout_seconds: number;
}

export interface TotpPreview {
  code: string;
  remaining_seconds: number;
  interval: number;
  normalized_secret: string;
}

export interface AccountDetail {
  account: AccountItem;
  runs: CheckRun[];
  appeals: AppealEvent[];
  screenshots: ScreenshotItem[];
}

export interface ResourceHostStatus {
  total_bytes: number;
  available_bytes: number | null;
  used_percent: number | null;
  memory_budget_bytes: number;
  memory_percent_limit: number;
}

export type ResourceContainerState =
  | "ok"
  | "expanded"
  | "planned"
  | "failed"
  | "missing"
  | "unmanaged"
  | "stable"
  | string;

export interface ResourceContainerStatus {
  service: string;
  container_id: string | null;
  current_mb: number;
  target_mb: number;
  target_applied_mb: number;
  state: ResourceContainerState;
  message: string;
}

export interface ResourceMemoryStatus {
  raw_target_total_mb: number;
  target_total_mb: number;
  applied_total_mb: number;
  budget_capped: boolean;
  state: string;
  message: string;
  containers: ResourceContainerStatus[];
}

export interface ResourceShmStatus {
  current_gb: number;
  desired_gb: number;
  state: string;
  message: string;
}

export interface ResourceFilesystemStatus {
  name: string;
  path: string;
  mountpoint: string;
  source: string;
  fs_type: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  used_percent: number;
  status: string;
  expanded: boolean;
  added_bytes: number;
  message: string;
}

export interface ResourceStorageStatus {
  state: string;
  message: string;
  high_watermark_percent: number;
  target_percent: number;
  expand_step_gb: number;
  filesystems: ResourceFilesystemStatus[];
}

export interface ResourceEvent {
  time: string;
  level: string;
  message: string;
}

export interface ResourceStatus {
  schema_version: number;
  available: boolean;
  stale: boolean;
  mode: string;
  state: string;
  message: string;
  hostname: string | null;
  generated_at: string | null;
  next_check_at: string | null;
  account_count: number | null;
  dry_run: boolean;
  host: ResourceHostStatus;
  memory: ResourceMemoryStatus;
  shm: ResourceShmStatus;
  storage: ResourceStorageStatus;
  policy: Record<string, string | number | boolean>;
  actions: string[];
  events: ResourceEvent[];
}
