from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AccountGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    recheck_interval_hours: int | None = Field(default=None, ge=1, le=720)
    appeal_cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    screenshot_policy: str | None = None
    appeal_mode: str | None = None
    auto_appeal: bool | None = None


class AccountGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    recheck_interval_hours: int | None = Field(default=None, ge=1, le=720)
    appeal_cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    screenshot_policy: str | None = None
    appeal_mode: str | None = None
    auto_appeal: bool | None = None


class AccountGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    recheck_interval_hours: int | None
    appeal_cooldown_hours: int | None
    screenshot_policy: str | None
    appeal_mode: str | None
    auto_appeal: bool | None
    account_count: int = 0
    created_at: datetime


class ProxyCreate(BaseModel):
    name: str | None = None
    proxy_url: str = Field(min_length=5, max_length=512)
    region: str | None = None
    max_accounts: int = Field(default=5, ge=1, le=500)
    enabled: bool = True


class ProxyBulkImport(BaseModel):
    raw_text: str = Field(min_length=1)
    default_region: str | None = None
    default_max_accounts: int = Field(default=5, ge=1, le=500)


class ProxyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    proxy_url_masked: str
    protocol: str
    host: str
    port: int
    region: str | None
    max_accounts: int
    bound_accounts: int = 0
    enabled: bool
    status: str
    last_egress_ip: str | None
    last_latency_ms: int | None
    last_checked_at: datetime | None
    last_error: str | None
    created_at: datetime


class AccountCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=512)
    totp_secret: str | None = None
    group_id: int | None = None
    proxy_id: int | None = None
    custom_proxy_url: str | None = None
    recheck_interval_hours: int | None = Field(default=None, ge=1, le=720)
    appeal_cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    screenshot_policy: str | None = None
    appeal_mode: str | None = None
    auto_appeal: bool | None = None
    notes: str | None = None


class AccountUpdate(BaseModel):
    password: str | None = None
    totp_secret: str | None = None
    clear_totp_secret: bool = False
    group_id: int | None = None
    clear_group: bool = False
    proxy_id: int | None = None
    clear_proxy: bool = False
    custom_proxy_url: str | None = None
    clear_custom_proxy: bool = False
    recheck_interval_hours: int | None = Field(default=None, ge=1, le=720)
    appeal_cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    screenshot_policy: str | None = None
    appeal_mode: str | None = None
    auto_appeal: bool | None = None
    enabled: bool | None = None
    notes: str | None = None


class AccountBatchImportRequest(BaseModel):
    raw_text: str = Field(min_length=1)
    delimiter: str = "----"
    group_id: int | None = None
    auto_assign_proxy: bool = False
    overwrite_existing: bool = True
    recheck_interval_hours: int | None = Field(default=None, ge=1, le=720)


class AccountBatchImportResult(BaseModel):
    total_lines: int
    created: int
    updated: int
    skipped: int
    errors: list[dict[str, Any]]


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    has_totp_secret: bool
    totp_secret_masked: str | None
    session_valid: bool
    session_updated_at: datetime | None
    official_state: str
    appeal_state: str
    display_status: str
    task_status: str
    enabled: bool
    group_id: int | None
    group_name: str | None = None
    proxy_id: int | None
    proxy_label: str | None = None
    custom_proxy_masked: str | None = None
    last_egress_ip: str | None
    effective_recheck_interval_hours: int
    effective_appeal_cooldown_hours: int
    effective_screenshot_policy: str
    effective_appeal_mode: str
    effective_auto_appeal: bool
    recheck_interval_hours: int | None
    appeal_cooldown_hours: int | None
    screenshot_policy: str | None
    appeal_mode: str | None
    auto_appeal: bool | None
    last_checked_at: datetime | None
    next_check_at: datetime | None
    last_appeal_at: datetime | None
    next_appeal_eligible_at: datetime | None
    appeal_count: int
    consecutive_errors: int
    last_error_code: str | None
    last_error_message: str | None
    notes: str | None
    latest_screenshot_id: int | None = None
    active_takeover_id: int | None = None
    created_at: datetime
    updated_at: datetime


class AccountListResponse(BaseModel):
    items: list[AccountOut]
    total: int
    page: int
    page_size: int


class TotpPreviewRequest(BaseModel):
    secret: str = Field(min_length=4)


class TotpPreviewResponse(BaseModel):
    code: str
    remaining_seconds: int
    interval: int
    normalized_secret: str


class TaskTriggerRequest(BaseModel):
    account_ids: list[int] = Field(min_length=1)
    action: str = Field(default="check_and_appeal")  # check | check_and_appeal | appeal_only | login_only
    force_appeal: bool = False
    force_browser_login: bool = False


class TaskTriggerAllRequest(BaseModel):
    action: str = Field(default="check_and_appeal")  # check | check_and_appeal | appeal_only | login_only
    force_appeal: bool = False
    force_browser_login: bool = False


class RunScreenshotOut(BaseModel):
    id: int
    event_type: str
    note: str | None = None


class CheckRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account_email: str | None = None
    run_type: str
    trigger: str
    engine: str
    status: str
    official_state_before: str | None
    official_state_after: str | None
    appeal_state_after: str | None
    rpc_state_raw: int | None
    rpc_outcome_raw: int | None
    rpc_http_status: int | None
    proxy_id: int | None
    egress_ip: str | None
    used_browser_login: bool
    captcha_triggered: bool
    error_code: str | None
    error_message: str | None
    log_lines: str | None
    screenshot_ids: list[int] = []
    screenshots: list[RunScreenshotOut] = []
    appeal_submitted: bool = False
    appeal_skip_reason: str | None = None
    takeover_id: int | None = None
    started_at: datetime
    finished_at: datetime | None


class BatchRunsDeltaOut(BaseModel):
    server_time: datetime
    runs: list[CheckRunOut]
    has_more: bool = False


class AppealEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account_email: str | None = None
    run_id: int | None
    mode: str
    trigger: str
    outcome_raw: int | None
    outcome_ui: str
    rpc_http_status: int | None
    proxy_id: int | None
    egress_ip: str | None
    screenshot_id: int | None
    next_eligible_at: datetime | None
    requested_at: datetime
    finished_at: datetime | None


class ScreenshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account_email: str | None = None
    run_id: int | None
    event_type: str
    file_name: str
    page_url: str | None
    note: str | None
    file_size_bytes: int
    url: str
    created_at: datetime


class TakeoverOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account_email: str | None = None
    run_id: int | None
    status: str
    reason: str
    vnc_display: int | None
    vnc_port: int | None
    ws_port: int | None
    novnc_url: str | None
    proxy_masked: str | None
    current_url: str | None
    screenshot_id: int | None
    created_at: datetime
    expires_at: datetime | None
    resolved_at: datetime | None


class SystemSettingsSchema(BaseModel):
    default_recheck_interval_hours: int = Field(ge=1, le=720)
    default_appeal_cooldown_hours: int = Field(ge=1, le=720)
    default_screenshot_policy: str
    default_appeal_mode: str
    default_auto_appeal: bool
    default_proxy_url: str = ""
    http_concurrency: int = Field(ge=1, le=200)
    browser_concurrency: int = Field(ge=1, le=20)
    scheduler_enabled: bool
    novnc_public_base_url: str
    # Resource autoscaling policy: all have defaults so older clients that only
    # send legacy settings fields keep working.
    resource_autoscale_enabled: bool = True
    resource_check_interval_seconds: int = Field(default=60, ge=30, le=3600)
    resource_memory_base_mb: int = Field(default=3072, ge=2048, le=65536)
    resource_memory_per_1000_accounts_mb: int = Field(default=2048, ge=0, le=65536)
    resource_browser_memory_mb: int = Field(default=512, ge=128, le=8192)
    resource_max_host_memory_percent: int = Field(default=70, ge=20, le=90)
    resource_disk_high_watermark_percent: int = Field(default=80, ge=50, le=95)
    resource_disk_target_percent: int = Field(default=65, ge=30, le=90)
    resource_disk_expand_step_gb: int = Field(default=10, ge=1, le=4096)
    captcha_solver_enabled: bool = False
    captcha_solver_api_key: str = Field(default="", max_length=512)
    captcha_solver_timeout_seconds: int = Field(default=180, ge=10, le=600)


class ResourceHostOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    total_bytes: int = 0
    available_bytes: int = 0
    used_percent: float = 0.0
    memory_budget_bytes: int = 0
    memory_percent_limit: int = 0


class ResourceContainerOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    service: str = ""
    container_id: str | None = None
    current_mb: float = 0.0
    target_mb: float = 0.0
    target_applied_mb: float = 0.0
    state: str = "unknown"
    message: str = ""


class ResourceMemoryOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    raw_target_total_mb: float = 0.0
    target_total_mb: float = 0.0
    applied_total_mb: float = 0.0
    budget_capped: bool = False
    state: str = "standby"
    message: str = ""
    containers: list[ResourceContainerOut] = Field(default_factory=list)


class ResourceShmOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    current_gb: float = 0.0
    desired_gb: float = 0.0
    state: str = "standby"
    message: str = ""


class ResourceFilesystemOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = ""
    path: str = ""
    mountpoint: str = ""
    source: str = ""
    fs_type: str = ""
    total_bytes: int = 0
    used_bytes: int = 0
    free_bytes: int = 0
    used_percent: float = 0.0
    status: str = "unknown"
    expanded: bool = False
    added_bytes: int = 0
    message: str = ""


class ResourceStorageOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    state: str = "standby"
    message: str = ""
    high_watermark_percent: float = 0.0
    target_percent: float = 0.0
    expand_step_gb: float = 0.0
    filesystems: list[ResourceFilesystemOut] = Field(default_factory=list)


class ResourceEventOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    time: str = ""
    level: str = "info"
    message: str = ""


class ResourceStatusOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 1
    available: bool = False
    stale: bool = False
    mode: str = "standby"
    state: str = "standby"
    message: str = ""
    hostname: str | None = None
    generated_at: str | None = None
    next_check_at: str | None = None
    account_count: int | None = None
    dry_run: bool = False
    host: ResourceHostOut = Field(default_factory=ResourceHostOut)
    memory: ResourceMemoryOut = Field(default_factory=ResourceMemoryOut)
    shm: ResourceShmOut = Field(default_factory=ResourceShmOut)
    storage: ResourceStorageOut = Field(default_factory=ResourceStorageOut)
    policy: dict[str, Any] = Field(default_factory=dict)
    actions: list[str] = Field(default_factory=list)
    events: list[ResourceEventOut] = Field(default_factory=list)


class ResourceReconcileResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    requested: bool
    message: str


class ResourceActivityOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    active_task_count: int
    queued_count: int
    running_count: int
    waiting_captcha_count: int
    active_takeover_count: int
    safe_to_recreate: bool


class DashboardSummary(BaseModel):
    total_accounts: int
    active_accounts: int
    suspended_pending_appeal: int
    appeal_pending_review: int
    family_restricted: int
    unknown_accounts: int
    error_accounts: int
    waiting_captcha: int
    active_takeovers: int
    total_proxies: int
    healthy_proxies: int
    total_appeals_submitted: int
    scheduler_enabled: bool
