from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Account,
    AppealEvent,
    AppealState,
    ManualTakeoverSession,
    OfficialState,
    ProxyEndpoint,
    ProxyStatus,
    TakeoverStatus,
    TaskStatus,
)
from app.schemas import DashboardSummary, SystemSettingsSchema
from app.services.settings_service import get_runtime_settings, update_runtime_settings

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/dashboard/summary", response_model=DashboardSummary)
def get_dashboard_summary(db: Session = Depends(get_db)) -> DashboardSummary:
    runtime_cfg = get_runtime_settings(db)
    total_accounts = db.query(Account).count()
    active_accounts = db.query(Account).filter(Account.official_state == OfficialState.ACTIVE.value).count()
    suspended_pending_appeal = (
        db.query(Account)
        .filter(
            Account.official_state == OfficialState.APPEALABLE_SUSPENDED.value,
            Account.appeal_state.in_([AppealState.NOT_SUBMITTED.value, AppealState.SUBMIT_FAILED.value]),
        )
        .count()
    )
    appeal_pending_review = (
        db.query(Account)
        .filter(
            Account.official_state == OfficialState.APPEALABLE_SUSPENDED.value,
            Account.appeal_state.in_(
                [
                    AppealState.ACCEPTED_PENDING_REVIEW.value,
                    AppealState.APPROVED_ACKNOWLEDGED.value,
                ]
            ),
        )
        .count()
    )
    family_restricted = (
        db.query(Account)
        .filter(Account.official_state == OfficialState.FAMILY_MANAGER_RESTRICTED.value)
        .count()
    )
    unknown_accounts = db.query(Account).filter(Account.official_state == OfficialState.UNKNOWN.value).count()
    error_accounts = db.query(Account).filter(Account.official_state == OfficialState.CHECK_ERROR.value).count()
    waiting_captcha = db.query(Account).filter(Account.task_status == TaskStatus.WAITING_CAPTCHA.value).count()
    active_takeovers = (
        db.query(ManualTakeoverSession)
        .filter(ManualTakeoverSession.status.in_([TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value]))
        .count()
    )
    total_proxies = db.query(ProxyEndpoint).count()
    healthy_proxies = db.query(ProxyEndpoint).filter(ProxyEndpoint.status == ProxyStatus.HEALTHY.value).count()
    total_appeals_submitted = db.query(AppealEvent).count()

    return DashboardSummary(
        total_accounts=total_accounts,
        active_accounts=active_accounts,
        suspended_pending_appeal=suspended_pending_appeal,
        appeal_pending_review=appeal_pending_review,
        family_restricted=family_restricted,
        unknown_accounts=unknown_accounts,
        error_accounts=error_accounts,
        waiting_captcha=waiting_captcha,
        active_takeovers=active_takeovers,
        total_proxies=total_proxies,
        healthy_proxies=healthy_proxies,
        total_appeals_submitted=total_appeals_submitted,
        scheduler_enabled=bool(runtime_cfg.get("scheduler_enabled", False)),
    )


@router.get("/settings", response_model=SystemSettingsSchema)
def read_settings(db: Session = Depends(get_db)) -> SystemSettingsSchema:
    return SystemSettingsSchema(**get_runtime_settings(db))


@router.put("/settings", response_model=SystemSettingsSchema)
def write_settings(payload: SystemSettingsSchema, db: Session = Depends(get_db)) -> SystemSettingsSchema:
    updated = update_runtime_settings(db, payload.model_dump())
    return SystemSettingsSchema(**updated)
