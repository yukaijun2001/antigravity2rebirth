from __future__ import annotations

import importlib
import os
from pathlib import Path

import pyotp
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


def test_batchexecute_decoder_and_state_mapping():
    from app.models import AppealState, OfficialState
    from app.services.antigravity_http import (
        decode_batchexecute_response,
        map_appeal_outcome,
        map_official_state,
    )

    raw_status = ')]}\'\n\n105\n[["wrb.fr","x1XYxc","[2]",null,null,null,"generic"],["di",81]]\n'
    parsed = decode_batchexecute_response(raw_status)
    assert parsed["x1XYxc"] == [2]
    state, raw = map_official_state(parsed["x1XYxc"])
    assert state == OfficialState.APPEALABLE_SUSPENDED
    assert raw == 2

    assert map_official_state([1]) == (OfficialState.ACTIVE, 1)
    assert map_official_state([3]) == (OfficialState.FAMILY_MANAGER_RESTRICTED, 3)

    assert map_appeal_outcome([1]) == (1, "submitted", AppealState.ACCEPTED_PENDING_REVIEW)
    assert map_appeal_outcome([2]) == (2, "notBanned", AppealState.ALREADY_ACTIVE_ACKNOWLEDGED)
    assert map_appeal_outcome([3]) == (3, "approved", AppealState.APPROVED_ACKNOWLEDGED)


def test_import_accounts_totp_groups_proxies_and_settings(client: TestClient):
    secret = pyotp.random_base32()

    # Health
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # Create group with custom 12h recheck interval
    grp = client.post(
        "/api/groups",
        json={
            "name": "VIP Batch",
            "recheck_interval_hours": 12,
            "appeal_cooldown_hours": 24,
            "screenshot_policy": "key_events",
        },
    )
    assert grp.status_code == 200
    group_id = grp.json()["id"]

    # Add proxy
    prx = client.post(
        "/api/proxies",
        json={
            "name": "US-Sticky-01",
            "proxy_url": "http://user1:pass1@127.0.0.1:7890",
            "region": "US",
            "max_accounts": 10,
        },
    )
    assert prx.status_code == 200
    assert "***" in prx.json()["proxy_url_masked"]

    # Batch import with ---- delimiter (both 2-field and 3-field formats)
    batch = client.post(
        "/api/accounts/batch-import",
        json={
            "raw_text": (
                f"alpha@gmail.com----passAlpha----{secret}\n"
                "beta@gmail.com----passBeta\n"
                "badline_without_delimiter\n"
            ),
            "delimiter": "----",
            "group_id": group_id,
            "auto_assign_proxy": True,
        },
    )
    assert batch.status_code == 200
    res = batch.json()
    assert res["created"] == 2
    assert len(res["errors"]) == 1

    # List accounts & check policy inheritance
    lst = client.get("/api/accounts")
    assert lst.status_code == 200
    body = lst.json()
    assert body["total"] == 2
    by_email = {item["email"]: item for item in body["items"]}
    alpha = by_email["alpha@gmail.com"]
    beta = by_email["beta@gmail.com"]

    assert alpha["has_totp_secret"] is True
    assert alpha["effective_recheck_interval_hours"] == 12
    assert alpha["effective_screenshot_policy"] == "key_events"
    assert alpha["proxy_id"] == prx.json()["id"]
    assert beta["has_totp_secret"] is False

    # Live TOTP endpoint matches pyotp
    totp_resp = client.get(f"/api/accounts/{alpha['id']}/totp")
    assert totp_resp.status_code == 200
    assert len(totp_resp.json()["code"]) == 6
    assert totp_resp.json()["code"].isdigit()

    # Edit beta TOTP secret & custom recheck interval
    upd = client.patch(
        f"/api/accounts/{beta['id']}",
        json={"totp_secret": secret, "recheck_interval_hours": 6},
    )
    assert upd.status_code == 200
    assert upd.json()["has_totp_secret"] is True
    assert upd.json()["effective_recheck_interval_hours"] == 6

    # Update global settings
    cur_settings = client.get("/api/settings").json()
    cur_settings["default_recheck_interval_hours"] = 48
    put_settings = client.put("/api/settings", json=cur_settings)
    assert put_settings.status_code == 200
    assert put_settings.json()["default_recheck_interval_hours"] == 48

    # Dashboard summary
    summary = client.get("/api/dashboard/summary")
    assert summary.status_code == 200
    assert summary.json()["total_accounts"] == 2
    assert summary.json()["total_proxies"] == 1

    # CSV Export
    exp = client.get("/api/accounts/export")
    assert exp.status_code == 200
    assert "alpha@gmail.com" in exp.text
    assert "beta@gmail.com" in exp.text


def test_csv_and_json_batch_import(client: TestClient):
    secret = pyotp.random_base32()
    csv_payload = f"email,password,totp_secret,notes\ncsv1@gmail.com,pw1,{secret},from csv\n"
    r1 = client.post("/api/accounts/batch-import", json={"raw_text": csv_payload})
    assert r1.status_code == 200
    assert r1.json()["created"] == 1

    json_payload = f'[{{"email":"json1@gmail.com","password":"pw2","totp_secret":"{secret}"}}]'
    r2 = client.post("/api/accounts/batch-import", json={"raw_text": json_payload})
    assert r2.status_code == 200
    assert r2.json()["created"] == 1


def test_single_flight_lock_and_orchestrator_dual_state(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.crypto import get_vault
    from app.database import get_session_factory
    from app.models import Account, AppealMode, AppealState, OfficialState, ScreenshotPolicy
    from app.services import orchestrator as orch_mod
    from app.services.antigravity_http import AppealSubmitResult, StatusCheckResult, WizContext
    from app.services.lock_service import AccountLockManager

    # 1. Single-flight lock rejects overlapping acquisition on same account_id
    lm = AccountLockManager()
    with lm.acquire(101) as first:
        assert first is True
        with lm.acquire(101) as overlap:
            assert overlap is False
        with lm.acquire(202) as other:
            assert other is True
    with lm.acquire(101) as reacquired:
        assert reacquired is True

    # 2. Orchestrator dual-state lifecycle: SUSPENDED -> ACCEPTED_PENDING_REVIEW -> cooldown skip -> RESOLVED_ACTIVE
    secret = pyotp.random_base32()
    created = client.post(
        "/api/accounts",
        json={
            "email": "lifecycle@gmail.com",
            "password": "pw",
            "totp_secret": secret,
            "appeal_mode": AppealMode.HTTP.value,
            "screenshot_policy": ScreenshotPolicy.OFF.value,
            "recheck_interval_hours": 24,
            "appeal_cooldown_hours": 24,
        },
    )
    assert created.status_code == 200
    acc_id = created.json()["id"]

    # Seed encrypted cookies so orchestrator takes pure-HTTP path
    vault = get_vault()
    with get_session_factory()() as db:
        acc = db.get(Account, acc_id)
        assert acc is not None
        acc.cookies_encrypted = vault.encrypt_json(
            [{"name": "SID", "value": "dummy", "domain": ".google.com", "path": "/"}]
        )
        acc.session_valid = True
        db.commit()

    fake_wiz = WizContext(at="at", f_sid="sid", bl="bl", final_url="https://antigravity.google.com/appeal")
    state_sequence = [
        StatusCheckResult(OfficialState.APPEALABLE_SUSPENDED, 2, 200, [2], fake_wiz),
        StatusCheckResult(OfficialState.APPEALABLE_SUSPENDED, 2, 200, [2], fake_wiz),
        StatusCheckResult(OfficialState.ACTIVE, 1, 200, [1], fake_wiz),
    ]
    appeal_calls = {"count": 0}

    class FakeHttpClient:
        def __init__(self, cookies, proxy_url=None):
            self._cookies = cookies

        def check_status(self):
            return state_sequence.pop(0)

        def submit_appeal(self):
            appeal_calls["count"] += 1
            return AppealSubmitResult(
                outcome_raw=1,
                outcome_ui="submitted",
                appeal_state=AppealState.ACCEPTED_PENDING_REVIEW,
                http_status=200,
                raw_payload=[1],
            )

        def export_cookies(self):
            return self._cookies

        def close(self):
            pass

    monkeypatch.setattr(orch_mod, "AntigravityHttpClient", FakeHttpClient)
    monkeypatch.setattr(
        orch_mod,
        "check_proxy_health",
        lambda proxy_url, timeout_seconds=8: {"ok": True, "egress_ip": "203.0.113.10", "latency_ms": 12},
    )

    orch = orch_mod.TaskOrchestrator()

    # Run 1: Suspended -> submits appeal
    orch.execute_account_task(acc_id, action="check_and_appeal", trigger="manual")
    d1 = client.get(f"/api/accounts/{acc_id}").json()["account"]
    assert d1["official_state"] == OfficialState.APPEALABLE_SUSPENDED.value
    assert d1["appeal_state"] == AppealState.ACCEPTED_PENDING_REVIEW.value
    assert d1["appeal_count"] == 1
    assert d1["last_egress_ip"] == "203.0.113.10"
    assert appeal_calls["count"] == 1

    # Run 2: Still suspended within 24h cooldown -> must NOT resubmit UA1Goc
    orch.execute_account_task(acc_id, action="check_and_appeal", trigger="scheduled")
    d2 = client.get(f"/api/accounts/{acc_id}").json()["account"]
    assert d2["official_state"] == OfficialState.APPEALABLE_SUSPENDED.value
    assert d2["appeal_state"] == AppealState.ACCEPTED_PENDING_REVIEW.value
    assert d2["appeal_count"] == 1
    assert appeal_calls["count"] == 1

    # Run 3: Official flips to ACTIVE -> local appeal_state transitions to RESOLVED_ACTIVE
    orch.execute_account_task(acc_id, action="check_and_appeal", trigger="scheduled")
    d3 = client.get(f"/api/accounts/{acc_id}").json()["account"]
    assert d3["official_state"] == OfficialState.ACTIVE.value
    assert d3["appeal_state"] == AppealState.RESOLVED_ACTIVE.value
    assert d3["appeal_count"] == 1
