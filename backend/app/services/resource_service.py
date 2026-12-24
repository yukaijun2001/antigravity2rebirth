"""Resource policy & status helpers.

The backend owns the resource policy (persisted in SystemSetting) and writes it
to ``${DATA_DIR}/resource-policy.json`` for a host-side systemd resource agent.
The agent writes ``${DATA_DIR}/resource-status.json`` and watches
``${DATA_DIR}/resource-reconcile.trigger`` for immediate reconcile requests.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, ManualTakeoverSession, TakeoverStatus, TaskStatus
from app.schemas import ResourceActivityOut, ResourceStatusOut

SCHEMA_VERSION = 1
POLICY_FILENAME = "resource-policy.json"
STATUS_FILENAME = "resource-status.json"
TRIGGER_FILENAME = "resource-reconcile.trigger"

MIN_STALE_SECONDS = 120.0

# Inclusive bounds mirror SystemSettingsSchema so values loaded from older DB
# rows are always normalized into a sane policy for the host agent.
POLICY_BOUNDS: dict[str, tuple[int, int]] = {
    "check_interval_seconds": (30, 3600),
    "memory_base_mb": (2048, 65536),
    "memory_per_1000_accounts_mb": (0, 65536),
    "browser_memory_mb": (128, 8192),
    "max_host_memory_percent": (20, 90),
    "disk_high_watermark_percent": (50, 95),
    "disk_target_percent": (30, 90),
    "disk_expand_step_gb": (1, 4096),
    "browser_concurrency": (1, 20),
    "http_concurrency": (1, 200),
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso_utc(value: datetime | None = None) -> str:
    dt = (value or utcnow()).astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _resource_data_dir() -> Path:
    data_dir = Path(get_settings().data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def policy_path() -> Path:
    return _resource_data_dir() / POLICY_FILENAME


def status_path() -> Path:
    return _resource_data_dir() / STATUS_FILENAME


def trigger_path() -> Path:
    return _resource_data_dir() / TRIGGER_FILENAME


def atomic_write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def atomic_write_json(path: Path, payload: Any) -> Path:
    return atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _clamp(key: str, value: Any, default: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        num = default
    low, high = POLICY_BOUNDS.get(key, (num, num))
    return max(low, min(high, num))


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return default


def _policy_values_from_runtime(runtime: dict[str, Any]) -> dict[str, Any]:
    cfg = get_settings()
    return {
        "enabled": _as_bool(
            runtime.get("resource_autoscale_enabled", cfg.resource_autoscale_enabled),
            cfg.resource_autoscale_enabled,
        ),
        "check_interval_seconds": _clamp(
            "check_interval_seconds",
            runtime.get("resource_check_interval_seconds", cfg.resource_check_interval_seconds),
            cfg.resource_check_interval_seconds,
        ),
        "memory_base_mb": _clamp(
            "memory_base_mb",
            runtime.get("resource_memory_base_mb", cfg.resource_memory_base_mb),
            cfg.resource_memory_base_mb,
        ),
        "memory_per_1000_accounts_mb": _clamp(
            "memory_per_1000_accounts_mb",
            runtime.get(
                "resource_memory_per_1000_accounts_mb",
                cfg.resource_memory_per_1000_accounts_mb,
            ),
            cfg.resource_memory_per_1000_accounts_mb,
        ),
        "browser_memory_mb": _clamp(
            "browser_memory_mb",
            runtime.get("resource_browser_memory_mb", cfg.resource_browser_memory_mb),
            cfg.resource_browser_memory_mb,
        ),
        "max_host_memory_percent": _clamp(
            "max_host_memory_percent",
            runtime.get(
                "resource_max_host_memory_percent",
                cfg.resource_max_host_memory_percent,
            ),
            cfg.resource_max_host_memory_percent,
        ),
        "disk_high_watermark_percent": _clamp(
            "disk_high_watermark_percent",
            runtime.get(
                "resource_disk_high_watermark_percent",
                cfg.resource_disk_high_watermark_percent,
            ),
            cfg.resource_disk_high_watermark_percent,
        ),
        "disk_target_percent": _clamp(
            "disk_target_percent",
            runtime.get("resource_disk_target_percent", cfg.resource_disk_target_percent),
            cfg.resource_disk_target_percent,
        ),
        "disk_expand_step_gb": _clamp(
            "disk_expand_step_gb",
            runtime.get("resource_disk_expand_step_gb", cfg.resource_disk_expand_step_gb),
            cfg.resource_disk_expand_step_gb,
        ),
        "browser_concurrency": _clamp(
            "browser_concurrency",
            runtime.get("browser_concurrency", cfg.browser_concurrency),
            cfg.browser_concurrency,
        ),
        "http_concurrency": _clamp(
            "http_concurrency",
            runtime.get("http_concurrency", cfg.http_concurrency),
            cfg.http_concurrency,
        ),
    }


def build_policy_payload(
    runtime: dict[str, Any],
    *,
    updated_at: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": updated_at or to_iso_utc(),
    }
    payload.update(_policy_values_from_runtime(runtime))
    return payload


def write_resource_policy(
    runtime: dict[str, Any],
    *,
    updated_at: str | None = None,
) -> dict[str, Any]:
    payload = build_policy_payload(runtime, updated_at=updated_at)
    atomic_write_json(policy_path(), payload)
    return payload


def write_reconcile_trigger(
    reason: str = "manual",
    runtime: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = to_iso_utc()
    payload = {
        "schema_version": SCHEMA_VERSION,
        "requested_at": now,
        "reason": reason,
    }
    atomic_write_json(trigger_path(), payload)
    return payload


def sync_policy_and_trigger(
    runtime: dict[str, Any],
    *,
    reason: str = "settings_updated",
) -> dict[str, Any]:
    now = to_iso_utc()
    policy = write_resource_policy(runtime, updated_at=now)
    trigger = {
        "schema_version": SCHEMA_VERSION,
        "requested_at": now,
        "reason": reason,
        "policy_updated_at": policy["updated_at"],
    }
    atomic_write_json(trigger_path(), trigger)
    return {"policy": policy, "trigger": trigger}


def ensure_resource_files(runtime: dict[str, Any]) -> dict[str, Any]:
    """Create the policy file on startup when it is missing or unreadable."""
    path = policy_path()
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and existing.get("schema_version") == SCHEMA_VERSION:
                desired = build_policy_payload(runtime, updated_at=str(existing.get("updated_at") or ""))
                comparable_existing = {
                    k: v for k, v in existing.items() if k in desired
                }
                if comparable_existing == desired:
                    return existing
        except (OSError, json.JSONDecodeError):
            pass
    return write_resource_policy(runtime)


def _default_status_template() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "available": False,
        "stale": False,
        "mode": "standby",
        "state": "standby",
        "message": "",
        "hostname": None,
        "generated_at": None,
        "next_check_at": None,
        "account_count": None,
        "dry_run": False,
        "host": {
            "total_bytes": 0,
            "available_bytes": 0,
            "used_percent": 0.0,
            "memory_budget_bytes": 0,
            "memory_percent_limit": 0,
        },
        "memory": {
            "raw_target_total_mb": 0.0,
            "target_total_mb": 0.0,
            "applied_total_mb": 0.0,
            "budget_capped": False,
            "state": "standby",
            "message": "",
            "containers": [],
        },
        "shm": {
            "current_gb": 0.0,
            "desired_gb": 0.0,
            "state": "standby",
            "message": "",
        },
        "storage": {
            "state": "standby",
            "message": "",
            "high_watermark_percent": 0.0,
            "target_percent": 0.0,
            "expand_step_gb": 0.0,
            "filesystems": [],
        },
        "policy": {},
        "actions": [],
        "events": [],
    }


_LIST_ITEM_TEMPLATES: dict[str, Any] = {
    "containers": {
        "service": "",
        "container_id": None,
        "current_mb": 0.0,
        "target_mb": 0.0,
        "target_applied_mb": 0.0,
        "state": "unknown",
        "message": "",
    },
    "filesystems": {
        "name": "",
        "path": "",
        "mountpoint": "",
        "source": "",
        "fs_type": "",
        "total_bytes": 0,
        "used_bytes": 0,
        "free_bytes": 0,
        "used_percent": 0.0,
        "status": "unknown",
        "expanded": False,
        "added_bytes": 0,
        "message": "",
    },
    "events": {
        "time": "",
        "level": "info",
        "message": "",
    },
    "actions": "",
}


def _as_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float, bool)):
        return str(value)
    return default


def _as_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


# Lookup tables used by _coerce_against for fields whose template default is a
# plain scalar but the actual schema uses a different scalar type.
_FIELD_INT_KEYS = {
    "total_bytes",
    "available_bytes",
    "memory_budget_bytes",
    "memory_percent_limit",
    "added_bytes",
    "used_bytes",
    "free_bytes",
}
_FIELD_FLOAT_KEYS = {
    "used_percent",
    "current_mb",
    "target_mb",
    "target_applied_mb",
    "raw_target_total_mb",
    "target_total_mb",
    "applied_total_mb",
    "current_gb",
    "desired_gb",
    "high_watermark_percent",
    "target_percent",
    "expand_step_gb",
}
_FIELD_BOOL_KEYS = {
    "available",
    "stale",
    "dry_run",
    "budget_capped",
    "expanded",
}
_FIELD_OPTIONAL_STR_KEYS = {"hostname", "generated_at", "next_check_at", "container_id"}
_FIELD_OPTIONAL_INT_KEYS = {"account_count"}


def _coerce_against(template: Any, value: Any, key: str = "") -> Any:
    if isinstance(template, dict):
        if not isinstance(value, dict):
            return copy.deepcopy(template)
        out: dict[str, Any] = {}
        for k, tv in template.items():
            if k in value:
                out[k] = _coerce_against(tv, value[k], k)
            else:
                out[k] = copy.deepcopy(tv)
        # Preserve unknown extra keys supplied by newer host agents.
        for k, v in value.items():
            if k not in template:
                out[k] = v
        return out

    if isinstance(template, list):
        if not isinstance(value, list):
            return copy.deepcopy(template)
        item_template = _LIST_ITEM_TEMPLATES.get(key, template[0] if template else "")
        return [
            _coerce_against(item_template, item, key)
            for item in value
            if item is not None
        ]

    # Scalars: use explicit key tables first, then template runtime type.
    if key in _FIELD_BOOL_KEYS:
        return _as_bool(value, bool(template))
    if key in _FIELD_OPTIONAL_INT_KEYS:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if key in _FIELD_OPTIONAL_STR_KEYS:
        if value is None:
            return None
        return value if isinstance(value, str) else str(value)
    if key in _FIELD_INT_KEYS:
        return _as_int(value, int(template) if isinstance(template, (int, float)) else 0)
    if key in _FIELD_FLOAT_KEYS:
        return _as_float(value, float(template) if isinstance(template, (int, float)) else 0.0)
    if isinstance(template, bool):
        return _as_bool(value, template)
    if isinstance(template, int):
        return _as_int(value, template)
    if isinstance(template, float):
        return _as_float(value, template)
    if isinstance(template, str):
        return _as_str(value, template)
    return value


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _stale_threshold_seconds(runtime: dict[str, Any]) -> float:
    policy = _policy_values_from_runtime(runtime)
    interval = float(policy["check_interval_seconds"])
    return max(MIN_STALE_SECONDS, interval * 3.0)


def standby_status(
    runtime: dict[str, Any],
    *,
    message: str | None = None,
    state: str = "standby",
) -> ResourceStatusOut:
    template = _default_status_template()
    template["policy"] = build_policy_payload(runtime)
    template["message"] = message or "资源代理尚未上报状态"
    template["state"] = state
    template["available"] = False
    template["stale"] = False
    return ResourceStatusOut.model_validate(template)


def normalize_resource_status(
    raw: Any,
    runtime: dict[str, Any],
    *,
    file_age_seconds: float = 0.0,
    now: datetime | None = None,
) -> ResourceStatusOut:
    template = _default_status_template()
    merged = _coerce_against(template, raw if isinstance(raw, dict) else {})
    merged["schema_version"] = _as_int(merged.get("schema_version"), SCHEMA_VERSION) or SCHEMA_VERSION
    merged["policy"] = build_policy_payload(runtime)
    # Host agents intentionally omit `available`/`stale`; those are backend
    # presentation fields. Infer liveness for agent-written files, while still
    # honoring an explicit value supplied by another writer.
    if not isinstance(raw, dict) or "available" not in raw:
        mode = _as_str(merged.get("mode"), "standby")
        merged["available"] = (
            mode in {"systemd", "manual", "active"}
            and not _as_bool(merged.get("dry_run"), False)
            and bool(merged.get("generated_at"))
        )

    # Ensure list fields are actually lists of models after coercion.
    model = ResourceStatusOut.model_validate(merged)

    current = now or utcnow()
    threshold = _stale_threshold_seconds(runtime)
    ages: list[float] = []
    if file_age_seconds and file_age_seconds > 0:
        ages.append(float(file_age_seconds))
    generated_dt = _parse_iso(model.generated_at)
    if generated_dt is not None:
        ages.append(max(0.0, (current - generated_dt).total_seconds()))
    # If the agent reported generated_at but it cannot be parsed, treat the
    # report as untrustworthy and fall back to the file mtime age only.

    if ages and max(ages) > threshold:
        age = max(ages)
        original_state = model.state or "unknown"
        original_message = model.message or ""
        model.stale = True
        model.available = False
        model.state = "stale"
        detail = f"资源状态已过期：最近更新 {int(age)} 秒前，阈值 {int(threshold)} 秒"
        if original_state and original_state not in {"stale", "standby"}:
            detail += f"（原状态: {original_state}）"
        if original_message:
            detail += f"；{original_message}"
        model.message = detail
    else:
        model.stale = False

    return model


def _file_age(path: Path, now: datetime) -> float:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return 0.0
    return max(0.0, now.timestamp() - mtime)


def load_resource_status(
    runtime: dict[str, Any],
    *,
    now: datetime | None = None,
) -> ResourceStatusOut:
    path = status_path()
    current = now or utcnow()
    if not path.is_file():
        return standby_status(runtime)
    try:
        raw_text = path.read_text(encoding="utf-8")
        raw = json.loads(raw_text)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return standby_status(
            runtime,
            message="资源状态文件损坏或不可读，等待资源代理重新上报",
        )
    if not isinstance(raw, dict):
        return standby_status(
            runtime,
            message="资源状态文件格式无效，等待资源代理重新上报",
        )
    try:
        return normalize_resource_status(
            raw,
            runtime,
            file_age_seconds=_file_age(path, current),
            now=current,
        )
    except Exception:
        # Never let a malformed legacy status file break the dashboard.
        return standby_status(
            runtime,
            message="资源状态文件解析失败，等待资源代理重新上报",
        )


ACTIVE_TASK_STATUSES = (
    TaskStatus.QUEUED.value,
    TaskStatus.RUNNING_HTTP.value,
    TaskStatus.RUNNING_BROWSER.value,
    TaskStatus.WAITING_CAPTCHA.value,
)
RUNNING_TASK_STATUSES = (
    TaskStatus.RUNNING_HTTP.value,
    TaskStatus.RUNNING_BROWSER.value,
)
ACTIVE_TAKEOVER_STATUSES = (
    TakeoverStatus.WAITING.value,
    TakeoverStatus.IN_PROGRESS.value,
)


def compute_resource_activity(db: Session) -> ResourceActivityOut:
    active_task_count = (
        db.query(Account).filter(Account.task_status.in_(ACTIVE_TASK_STATUSES)).count()
    )
    queued_count = (
        db.query(Account).filter(Account.task_status == TaskStatus.QUEUED.value).count()
    )
    running_count = (
        db.query(Account).filter(Account.task_status.in_(RUNNING_TASK_STATUSES)).count()
    )
    waiting_captcha_count = (
        db.query(Account)
        .filter(Account.task_status == TaskStatus.WAITING_CAPTCHA.value)
        .count()
    )
    active_takeover_count = (
        db.query(ManualTakeoverSession)
        .filter(ManualTakeoverSession.status.in_(ACTIVE_TAKEOVER_STATUSES))
        .count()
    )
    safe_to_recreate = all(
        count == 0
        for count in (
            active_task_count,
            queued_count,
            running_count,
            waiting_captcha_count,
            active_takeover_count,
        )
    )
    return ResourceActivityOut(
        active_task_count=active_task_count,
        queued_count=queued_count,
        running_count=running_count,
        waiting_captcha_count=waiting_captcha_count,
        active_takeover_count=active_takeover_count,
        safe_to_recreate=safe_to_recreate,
    )
