from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OfficialState(str, enum.Enum):
    UNKNOWN = "UNKNOWN"
    ACTIVE = "ACTIVE"  # x1XYxc -> [1] notBanned
    APPEALABLE_SUSPENDED = "APPEALABLE_SUSPENDED"  # x1XYxc -> [2] appealForm
    FAMILY_MANAGER_RESTRICTED = "FAMILY_MANAGER_RESTRICTED"  # x1XYxc -> [3]
    CHECK_ERROR = "CHECK_ERROR"


class AppealState(str, enum.Enum):
    NOT_SUBMITTED = "NOT_SUBMITTED"
    ACCEPTED_PENDING_REVIEW = "ACCEPTED_PENDING_REVIEW"  # UA1Goc -> [1] submitted
    APPROVED_ACKNOWLEDGED = "APPROVED_ACKNOWLEDGED"  # UA1Goc -> [3] approved
    ALREADY_ACTIVE_ACKNOWLEDGED = "ALREADY_ACTIVE_ACKNOWLEDGED"  # UA1Goc -> [2] notBanned
    SUBMIT_FAILED = "SUBMIT_FAILED"
    RESOLVED_ACTIVE = "RESOLVED_ACTIVE"  # Confirmed ACTIVE by subsequent x1XYxc -> [1]


class TaskStatus(str, enum.Enum):
    IDLE = "IDLE"
    QUEUED = "QUEUED"
    RUNNING_HTTP = "RUNNING_HTTP"
    RUNNING_BROWSER = "RUNNING_BROWSER"
    WAITING_CAPTCHA = "WAITING_CAPTCHA"
    ERROR = "ERROR"


class ScreenshotPolicy(str, enum.Enum):
    EVERY_CHECK = "every_check"
    KEY_EVENTS = "key_events"
    OFF = "off"


class AppealMode(str, enum.Enum):
    BROWSER_HYBRID = "browser_hybrid"
    HTTP = "http"


class ProxyStatus(str, enum.Enum):
    UNTESTED = "UNTESTED"
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    DEAD = "DEAD"


class TakeoverStatus(str, enum.Enum):
    WAITING = "WAITING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AccountGroup(Base):
    __tablename__ = "account_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    recheck_interval_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    appeal_cooldown_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    screenshot_policy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    appeal_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    auto_appeal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    accounts: Mapped[list["Account"]] = relationship("Account", back_populates="group")


class ProxyEndpoint(Base):
    __tablename__ = "proxy_endpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    proxy_url_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    proxy_url_masked: Mapped[str] = mapped_column(String(255), nullable=False)
    protocol: Mapped[str] = mapped_column(String(16), default="http")
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    max_accounts: Mapped[int] = mapped_column(Integer, default=5)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), default=ProxyStatus.UNTESTED.value)
    last_egress_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    accounts: Mapped[list["Account"]] = relationship("Account", back_populates="proxy")

    __table_args__ = (
        UniqueConstraint("host", "port", "name", name="uq_proxy_host_port_name"),
    )


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    totp_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_totp_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_secret_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Encrypted browser/http cookie jar (sticky per account)
    cookies_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    session_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Authoritative official state vs local appeal tracking (never conflate!)
    official_state: Mapped[str] = mapped_column(String(48), default=OfficialState.UNKNOWN.value, index=True)
    appeal_state: Mapped[str] = mapped_column(String(48), default=AppealState.NOT_SUBMITTED.value, index=True)
    task_status: Mapped[str] = mapped_column(String(32), default=TaskStatus.IDLE.value, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    # Sticky proxy & group
    group_id: Mapped[int | None] = mapped_column(ForeignKey("account_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxy_endpoints.id", ondelete="SET NULL"), nullable=True, index=True)
    custom_proxy_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    custom_proxy_masked: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_egress_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Per-account overrides (fall back to group -> global)
    recheck_interval_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    appeal_cooldown_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    screenshot_policy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    appeal_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    auto_appeal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # Timestamps & counters
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_appeal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_appeal_eligible_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    appeal_count: Mapped[int] = mapped_column(Integer, default=0)
    consecutive_errors: Mapped[int] = mapped_column(Integer, default=0)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    group: Mapped[AccountGroup | None] = relationship("AccountGroup", back_populates="accounts")
    proxy: Mapped[ProxyEndpoint | None] = relationship("ProxyEndpoint", back_populates="accounts")
    runs: Mapped[list["CheckRun"]] = relationship("CheckRun", back_populates="account", cascade="all, delete-orphan")
    appeals: Mapped[list["AppealEvent"]] = relationship("AppealEvent", back_populates="account", cascade="all, delete-orphan")
    screenshots: Mapped[list["ScreenshotEvidence"]] = relationship("ScreenshotEvidence", back_populates="account", cascade="all, delete-orphan")
    takeovers: Mapped[list["ManualTakeoverSession"]] = relationship("ManualTakeoverSession", back_populates="account", cascade="all, delete-orphan")


class CheckRun(Base):
    __tablename__ = "check_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)  # check | check_and_appeal | appeal_only | login_only
    trigger: Mapped[str] = mapped_column(String(32), default="manual")  # manual | scheduled | batch | takeover_resume
    engine: Mapped[str] = mapped_column(String(32), default="http")  # http | browser_hybrid | novnc_manual
    status: Mapped[str] = mapped_column(String(32), default="RUNNING", index=True)  # RUNNING | SUCCEEDED | WAITING_CAPTCHA | FAILED

    official_state_before: Mapped[str | None] = mapped_column(String(48), nullable=True)
    official_state_after: Mapped[str | None] = mapped_column(String(48), nullable=True)
    appeal_state_after: Mapped[str | None] = mapped_column(String(48), nullable=True)
    rpc_state_raw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpc_outcome_raw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpc_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)

    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxy_endpoints.id", ondelete="SET NULL"), nullable=True)
    egress_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    used_browser_login: Mapped[bool] = mapped_column(Boolean, default=False)
    captcha_triggered: Mapped[bool] = mapped_column(Boolean, default=False)

    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_lines: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped[Account] = relationship("Account", back_populates="runs")
    screenshots: Mapped[list["ScreenshotEvidence"]] = relationship("ScreenshotEvidence", back_populates="run")


class AppealEvent(Base):
    __tablename__ = "appeal_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("check_runs.id", ondelete="SET NULL"), nullable=True)
    mode: Mapped[str] = mapped_column(String(32), default=AppealMode.BROWSER_HYBRID.value)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    outcome_raw: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1=submitted, 2=notBanned, 3=approved
    outcome_ui: Mapped[str] = mapped_column(String(32), default="unknown")
    rpc_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxy_endpoints.id", ondelete="SET NULL"), nullable=True)
    egress_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    screenshot_id: Mapped[int | None] = mapped_column(ForeignKey("screenshot_evidences.id", ondelete="SET NULL"), nullable=True)
    next_eligible_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_response_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped[Account] = relationship("Account", back_populates="appeals")


class ScreenshotEvidence(Base):
    __tablename__ = "screenshot_evidences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("check_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    page_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    account: Mapped[Account] = relationship("Account", back_populates="screenshots")
    run: Mapped[CheckRun | None] = relationship("CheckRun", back_populates="screenshots")


class ManualTakeoverSession(Base):
    __tablename__ = "manual_takeover_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("check_runs.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=TakeoverStatus.WAITING.value, index=True)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    vnc_display: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vnc_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ws_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    novnc_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    proxy_masked: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    screenshot_id: Mapped[int | None] = mapped_column(ForeignKey("screenshot_evidences.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped[Account] = relationship("Account", back_populates="takeovers")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


Index("ix_accounts_schedule", Account.enabled, Account.next_check_at)
