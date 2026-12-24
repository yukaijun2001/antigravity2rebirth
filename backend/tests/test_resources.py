from __future__ import annotations

import importlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "test.db"
    key_path = tmp_path / "test.key"
    shots_dir = tmp_path / "screenshots"
    profiles_dir = tmp_path / "profiles"

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("SECRET_KEY_FILE", str(key_path))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SCREENSHOTS_DIR", str(shots_dir))
    monkeypatch.setenv("PROFILES_DIR", str(profiles_dir))
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    from app import config, crypto, database

    config.get_settings.cache_clear()
    crypto._vault = None
    database.reset_engine()

    from app import main as main_mod

    importlib.reload(main_mod)
    app = main_mod.create_app()
    with TestClient(app) as tc:
        yield tc

    database.reset_engine()
    config.get_settings.cache_clear()


def _base_policy_file(tmp_path: Path) -> Path:
    return tmp_path / "resource-policy.json"


def _trigger_file(tmp_path: Path) -> Path:
    return tmp_path / "resource-reconcile.trigger"


def _status_file(tmp_path: Path) -> Path:
    return tmp_path / "resource-status.json"


def _now_iso(delta_seconds: int = 0) -> str:
    dt = datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)
    return dt.isoformat().replace("+00:00", "Z")


def _full_status_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "available": True,
        "stale": False,
        "mode": "active",
        "state": "healthy",
        "message": "all good",
        "hostname": "prod-host-1",
        "generated_at": _now_iso(),
        "next_check_at": _now_iso(60),
        "account_count": 42,
        "dry_run": False,
        "host": {
            "total_bytes": 64 * 1024**3,
            "available_bytes": 32 * 1024**3,
            "used_percent": 50.0,
            "memory_budget_bytes": 8 * 1024**3,
            "memory_percent_limit": 70,
        },
        "memory": {
            "raw_target_total_mb": 5000,
            "target_total_mb": 4500,
            "applied_total_mb": 4500,
            "budget_capped": True,
            "state": "applied",
            "message": "memory applied",
            "containers": [
                {
                    "service": "backend",
                    "container_id": "abc123",
                    "current_mb": 2048,
                    "target_mb": 4096,
                    "target_applied_mb": 4096,
                    "state": "applied",
                    "message": "ok",
                }
            ],
        },
        "shm": {
            "current_gb": 2,
            "desired_gb": 4,
            "state": "applied",
            "message": "shm expanded",
        },
        "storage": {
            "state": "healthy",
            "message": "disk ok",
            "high_watermark_percent": 80,
            "target_percent": 65,
            "expand_step_gb": 10,
            "filesystems": [
                {
                    "name": "root",
                    "path": "/",
                    "mountpoint": "/",
                    "source": "/dev/sda1",
                    "fs_type": "ext4",
                    "total_bytes": 100 * 1024**3,
                    "used_bytes": 60 * 1024**3,
                    "free_bytes": 40 * 1024**3,
                    "used_percent": 60.0,
                    "status": "healthy",
                    "expanded": False,
                    "added_bytes": 0,
                    "message": "",
                }
            ],
        },
        "policy": {"memory_base_mb": 9999},  # must be overridden by DB settings
        "actions": ["noop"],
        "events": [{"time": _now_iso(), "level": "info", "message": "checked"}],
    }


def test_settings_new_fields_persist_and_write_policy_and_trigger(
    client: TestClient, tmp_path: Path
):
    # Startup lifespan created policy file
    policy_file = _base_policy_file(tmp_path)
    assert policy_file.is_file()

    # Defaults visible from GET /api/settings
    settings = client.get("/api/settings")
    assert settings.status_code == 200
    body = settings.json()
    assert body["resource_autoscale_enabled"] is True
    assert body["resource_check_interval_seconds"] == 60
    assert body["resource_memory_base_mb"] == 3072
    assert body["resource_memory_per_1000_accounts_mb"] == 2048
    assert body["resource_browser_memory_mb"] == 512
    assert body["resource_max_host_memory_percent"] == 70
    assert body["resource_disk_high_watermark_percent"] == 80
    assert body["resource_disk_target_percent"] == 65
    assert body["resource_disk_expand_step_gb"] == 10

    # Legacy-only payload still works and fills defaults
    legacy = {
        "default_recheck_interval_hours": 12,
        "default_appeal_cooldown_hours": 24,
        "default_screenshot_policy": "every_check",
        "default_appeal_mode": "browser_hybrid",
        "default_auto_appeal": True,
        "default_proxy_url": "",
        "http_concurrency": 10,
        "browser_concurrency": 2,
        "scheduler_enabled": True,
        "novnc_public_base_url": "http://127.0.0.1:6080",
    }
    legacy_resp = client.put("/api/settings", json=legacy)
    assert legacy_resp.status_code == 200
    assert legacy_resp.json()["resource_memory_base_mb"] == 3072
    assert legacy_resp.json()["resource_check_interval_seconds"] == 60

    # Update new fields -> persisted and reflected in policy/trigger files
    updated = legacy_resp.json()
    updated.update(
        {
            "resource_autoscale_enabled": True,
            "resource_check_interval_seconds": 120,
            "resource_memory_base_mb": 4096,
            "resource_memory_per_1000_accounts_mb": 1024,
            "resource_browser_memory_mb": 768,
            "resource_max_host_memory_percent": 75,
            "resource_disk_high_watermark_percent": 85,
            "resource_disk_target_percent": 60,
            "resource_disk_expand_step_gb": 20,
        }
    )
    put_resp = client.put("/api/settings", json=updated)
    assert put_resp.status_code == 200
    got = client.get("/api/settings").json()
    assert got["resource_memory_base_mb"] == 4096
    assert got["resource_check_interval_seconds"] == 120
    assert got["resource_disk_expand_step_gb"] == 20

    policy = json.loads(policy_file.read_text(encoding="utf-8"))
    expected_keys = {
        "schema_version",
        "updated_at",
        "enabled",
        "check_interval_seconds",
        "memory_base_mb",
        "memory_per_1000_accounts_mb",
        "browser_memory_mb",
        "max_host_memory_percent",
        "disk_high_watermark_percent",
        "disk_target_percent",
        "disk_expand_step_gb",
        "browser_concurrency",
        "http_concurrency",
    }
    assert expected_keys.issubset(policy.keys())
    assert policy["schema_version"] == 1
    assert policy["updated_at"].endswith("Z")
    assert policy["enabled"] is True
    assert policy["check_interval_seconds"] == 120
    assert policy["memory_base_mb"] == 4096
    assert policy["memory_per_1000_accounts_mb"] == 1024
    assert policy["browser_memory_mb"] == 768
    assert policy["max_host_memory_percent"] == 75
    assert policy["disk_high_watermark_percent"] == 85
    assert policy["disk_target_percent"] == 60
    assert policy["disk_expand_step_gb"] == 20
    assert policy["browser_concurrency"] == 2
    assert policy["http_concurrency"] == 10

    trigger_file = _trigger_file(tmp_path)
    assert trigger_file.is_file()
    trigger = json.loads(trigger_file.read_text(encoding="utf-8"))
    assert trigger["requested_at"].endswith("Z")

    # Atomic writes leave no temp files behind
    leftovers = [p for p in tmp_path.iterdir() if p.name.startswith(".resource-")]
    assert leftovers == []


def test_status_standby_when_missing_or_corrupt(client: TestClient, tmp_path: Path):
    resp = client.get("/api/resources/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is False
    assert data["stale"] is False
    assert data["mode"] == "standby"
    assert data["state"] == "standby"
    assert data["host"]["total_bytes"] == 0
    assert data["memory"]["containers"] == []
    assert data["storage"]["filesystems"] == []
    assert data["actions"] == []
    assert data["events"] == []
    # Policy comes from DB runtime settings
    assert data["policy"]["schema_version"] == 1
    assert data["policy"]["memory_base_mb"] == 3072
    assert data["policy"]["check_interval_seconds"] == 60

    # Corrupt file -> still 200 standby
    _status_file(tmp_path).write_text("{not valid json", encoding="utf-8")
    corrupt = client.get("/api/resources/status")
    assert corrupt.status_code == 200
    cdata = corrupt.json()
    assert cdata["available"] is False
    assert cdata["state"] == "standby"
    assert cdata["memory"]["target_total_mb"] == 0


def test_status_file_read_merge_and_stale(client: TestClient, tmp_path: Path):
    # Override one policy value to confirm DB policy always wins over file policy
    settings = client.get("/api/settings").json()
    settings["resource_memory_base_mb"] = 5000
    settings["resource_check_interval_seconds"] = 100
    assert client.put("/api/settings", json=settings).status_code == 200

    payload = _full_status_payload()
    payload["extra_top_level"] = "kept"
    status_file = _status_file(tmp_path)
    status_file.write_text(json.dumps(payload), encoding="utf-8")

    resp = client.get("/api/resources/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is True
    assert data["stale"] is False
    assert data["mode"] == "active"
    assert data["state"] == "healthy"
    assert data["hostname"] == "prod-host-1"
    assert data["account_count"] == 42
    assert data["host"]["memory_percent_limit"] == 70
    assert data["memory"]["containers"][0]["service"] == "backend"
    assert data["memory"]["containers"][0]["target_applied_mb"] == 4096
    assert data["shm"]["desired_gb"] == 4
    assert data["storage"]["filesystems"][0]["name"] == "root"
    assert data["storage"]["filesystems"][0]["used_percent"] == 60.0
    # DB settings override status file policy
    assert data["policy"]["memory_base_mb"] == 5000
    assert data["policy"]["check_interval_seconds"] == 100
    assert data["extra_top_level"] == "kept"
    assert data["actions"] == ["noop"]

    # Old/partial status file: missing keys defaulted safely
    partial = {
        "available": True,
        "mode": "active",
        "state": "degraded",
        "generated_at": _now_iso(),
        "memory": {"state": "applied"},
    }
    status_file.write_text(json.dumps(partial), encoding="utf-8")
    partial_resp = client.get("/api/resources/status")
    assert partial_resp.status_code == 200
    pdata = partial_resp.json()
    assert pdata["available"] is True
    assert pdata["stale"] is False
    assert pdata["state"] == "degraded"
    assert pdata["memory"]["state"] == "applied"
    assert pdata["memory"]["target_total_mb"] == 0.0
    assert pdata["memory"]["containers"] == []
    assert pdata["storage"]["filesystems"] == []
    assert pdata["events"] == []

    # Stale: generated_at older than max(120, interval*3)=300s
    stale_payload = _full_status_payload()
    stale_payload["generated_at"] = _now_iso(-400)
    status_file.write_text(json.dumps(stale_payload), encoding="utf-8")
    stale_resp = client.get("/api/resources/status")
    assert stale_resp.status_code == 200
    sdata = stale_resp.json()
    assert sdata["stale"] is True
    assert sdata["available"] is False
    assert sdata["state"] == "stale"

    # Stale by file mtime even if generated_at is fresh
    fresh_payload = _full_status_payload()
    status_file.write_text(json.dumps(fresh_payload), encoding="utf-8")
    old_ts = datetime.now(timezone.utc).timestamp() - 500
    os.utime(status_file, (old_ts, old_ts))
    mtime_resp = client.get("/api/resources/status")
    assert mtime_resp.status_code == 200
    mdata = mtime_resp.json()
    assert mdata["stale"] is True
    assert mdata["available"] is False
    assert mdata["state"] == "stale"


def test_reconcile_is_idempotent(client: TestClient, tmp_path: Path):
    trigger_file = _trigger_file(tmp_path)
    first = client.post("/api/resources/reconcile")
    assert first.status_code == 200
    assert first.json()["requested"] is True
    assert trigger_file.is_file()
    first_body = json.loads(trigger_file.read_text(encoding="utf-8"))

    second = client.post("/api/resources/reconcile")
    assert second.status_code == 200
    assert second.json()["requested"] is True
    second_body = json.loads(trigger_file.read_text(encoding="utf-8"))
    assert second_body["requested_at"] >= first_body["requested_at"]
    # Policy file also refreshed by reconcile
    assert _base_policy_file(tmp_path).is_file()


def test_activity_safe_to_recreate(client: TestClient):
    from app.database import get_session_factory
    from app.models import Account, ManualTakeoverSession, TaskStatus, TakeoverStatus

    # Clean state -> safe
    initial = client.get("/api/resources/activity")
    assert initial.status_code == 200
    body = initial.json()
    assert body == {
        "active_task_count": 0,
        "queued_count": 0,
        "running_count": 0,
        "waiting_captcha_count": 0,
        "active_takeover_count": 0,
        "safe_to_recreate": True,
    }

    created = client.post(
        "/api/accounts",
        json={"email": "res1@gmail.com", "password": "pw123456"},
    )
    assert created.status_code == 200
    account_id = created.json()["id"]

    with get_session_factory()() as db:
        acc = db.get(Account, account_id)
        assert acc is not None
        acc.task_status = TaskStatus.QUEUED.value
        db.commit()

    queued = client.get("/api/resources/activity").json()
    assert queued["queued_count"] == 1
    assert queued["active_task_count"] == 1
    assert queued["running_count"] == 0
    assert queued["safe_to_recreate"] is False

    with get_session_factory()() as db:
        acc = db.get(Account, account_id)
        assert acc is not None
        acc.task_status = TaskStatus.RUNNING_HTTP.value
        db.commit()

    running = client.get("/api/resources/activity").json()
    assert running["running_count"] == 1
    assert running["queued_count"] == 0
    assert running["active_task_count"] == 1
    assert running["safe_to_recreate"] is False

    with get_session_factory()() as db:
        acc = db.get(Account, account_id)
        assert acc is not None
        acc.task_status = TaskStatus.WAITING_CAPTCHA.value
        db.commit()

    captcha = client.get("/api/resources/activity").json()
    assert captcha["waiting_captcha_count"] == 1
    assert captcha["active_task_count"] == 1
    assert captcha["safe_to_recreate"] is False

    # Clear task status, add a waiting takeover
    with get_session_factory()() as db:
        acc = db.get(Account, account_id)
        assert acc is not None
        acc.task_status = TaskStatus.IDLE.value
        db.add(
            ManualTakeoverSession(
                account_id=account_id,
                status=TakeoverStatus.WAITING.value,
                reason="captcha",
            )
        )
        db.commit()

    takeover = client.get("/api/resources/activity").json()
    assert takeover["active_task_count"] == 0
    assert takeover["active_takeover_count"] == 1
    assert takeover["safe_to_recreate"] is False

    with get_session_factory()() as db:
        session = db.query(ManualTakeoverSession).one()
        session.status = TakeoverStatus.IN_PROGRESS.value
        db.commit()
    in_progress = client.get("/api/resources/activity").json()
    assert in_progress["active_takeover_count"] == 1
    assert in_progress["safe_to_recreate"] is False

    with get_session_factory()() as db:
        session = db.query(ManualTakeoverSession).one()
        session.status = TakeoverStatus.COMPLETED.value
        db.commit()
    done = client.get("/api/resources/activity").json()
    assert done["active_takeover_count"] == 0
    assert done["safe_to_recreate"] is True


def test_agent_status_without_available_field_is_inferred(
    client: TestClient, tmp_path: Path
):
    status_file = _status_file(tmp_path)
    agent_status = _full_status_payload()
    agent_status.pop("available")
    agent_status.pop("stale")
    agent_status["mode"] = "manual"
    agent_status["dry_run"] = False
    agent_status["generated_at"] = _now_iso()
    status_file.write_text(json.dumps(agent_status), encoding="utf-8")

    live = client.get("/api/resources/status")
    assert live.status_code == 200
    assert live.json()["available"] is True
    assert live.json()["stale"] is False

    agent_status["mode"] = "dry_run"
    agent_status["dry_run"] = True
    status_file.write_text(json.dumps(agent_status), encoding="utf-8")
    dry = client.get("/api/resources/status")
    assert dry.status_code == 200
    assert dry.json()["available"] is False
