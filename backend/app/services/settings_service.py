from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, AppealState, OfficialState, SystemSetting

MANAGED_KEYS = (
    "default_recheck_interval_hours",
    "default_appeal_cooldown_hours",
    "default_screenshot_policy",
    "default_appeal_mode",
    "default_auto_appeal",
    "default_proxy_url",
    "http_concurrency",
    "browser_concurrency",
    "scheduler_enabled",
    "novnc_public_base_url",
)


def get_runtime_settings(db: Session) -> dict[str, Any]:
    cfg = get_settings()
    defaults: dict[str, Any] = {
        "default_recheck_interval_hours": cfg.default_recheck_interval_hours,
        "default_appeal_cooldown_hours": cfg.default_appeal_cooldown_hours,
        "default_screenshot_policy": cfg.default_screenshot_policy,
        "default_appeal_mode": cfg.default_appeal_mode,
        "default_auto_appeal": cfg.default_auto_appeal,
        "default_proxy_url": cfg.default_proxy_url,
        "http_concurrency": cfg.http_concurrency,
        "browser_concurrency": cfg.browser_concurrency,
        "scheduler_enabled": cfg.scheduler_enabled,
        "novnc_public_base_url": cfg.novnc_public_base_url,
    }
    rows = db.query(SystemSetting).filter(SystemSetting.key.in_(MANAGED_KEYS)).all()
    for row in rows:
        try:
            defaults[row.key] = json.loads(row.value)
        except json.JSONDecodeError:
            defaults[row.key] = row.value
    return defaults


def update_runtime_settings(db: Session, updates: dict[str, Any]) -> dict[str, Any]:
    for key, val in updates.items():
        if key not in MANAGED_KEYS:
            continue
        serialized = json.dumps(val, ensure_ascii=False)
        existing = db.get(SystemSetting, key)
        if existing:
            existing.value = serialized
        else:
            db.add(SystemSetting(key=key, value=serialized))
    db.commit()
    return get_runtime_settings(db)


def resolve_account_policy(account: Account, global_cfg: dict[str, Any]) -> dict[str, Any]:
    grp = account.group
    recheck_hours = (
        account.recheck_interval_hours
        if account.recheck_interval_hours is not None
        else (grp.recheck_interval_hours if grp and grp.recheck_interval_hours is not None else global_cfg["default_recheck_interval_hours"])
    )
    cooldown_hours = (
        account.appeal_cooldown_hours
        if account.appeal_cooldown_hours is not None
        else (grp.appeal_cooldown_hours if grp and grp.appeal_cooldown_hours is not None else global_cfg["default_appeal_cooldown_hours"])
    )
    screenshot_policy = (
        account.screenshot_policy
        or (grp.screenshot_policy if grp and grp.screenshot_policy else None)
        or global_cfg["default_screenshot_policy"]
    )
    appeal_mode = (
        account.appeal_mode
        or (grp.appeal_mode if grp and grp.appeal_mode else None)
        or global_cfg["default_appeal_mode"]
    )
    auto_appeal = (
        account.auto_appeal
        if account.auto_appeal is not None
        else (grp.auto_appeal if grp and grp.auto_appeal is not None else global_cfg["default_auto_appeal"])
    )
    return {
        "recheck_interval_hours": int(recheck_hours),
        "appeal_cooldown_hours": int(cooldown_hours),
        "screenshot_policy": str(screenshot_policy),
        "appeal_mode": str(appeal_mode),
        "auto_appeal": bool(auto_appeal),
    }


def compute_display_status(official_state: str, appeal_state: str, task_status: str) -> str:
    if task_status == "WAITING_CAPTCHA":
        return "待人工验证"
    if official_state == OfficialState.ACTIVE.value:
        return "已复活 (Active)" if appeal_state == AppealState.RESOLVED_ACTIVE.value else "存活 (Active)"
    if official_state == OfficialState.FAMILY_MANAGER_RESTRICTED.value:
        return "家庭管理员受限"
    if official_state == OfficialState.APPEALABLE_SUSPENDED.value:
        if appeal_state in (
            AppealState.ACCEPTED_PENDING_REVIEW.value,
            AppealState.APPROVED_ACKNOWLEDGED.value,
        ):
            return "申诉已受理·待复核"
        if appeal_state == AppealState.SUBMIT_FAILED.value:
            return "封禁·申诉失败"
        return "封禁·待申诉"
    if official_state == OfficialState.CHECK_ERROR.value:
        return "检测异常"
    return "未检测"
