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
    skipped_run = client.get(
        f"/api/tasks/runs?account_id={acc_id}&run_type=check_and_appeal&trigger=scheduled"
    ).json()
    assert skipped_run[0]["status"] == "SUCCEEDED", skipped_run[0]
    assert skipped_run[0]["appeal_submitted"] is False
    assert skipped_run[0]["appeal_skip_reason"] == "cooldown"

    # Run 3: Manual "一键验活并申诉" batch token inside cooldown must still submit UA1Goc
    orch.execute_account_task(acc_id, action="check_and_appeal", trigger="all-testbatch")
    d3 = client.get(f"/api/accounts/{acc_id}").json()["account"]
    assert d3["official_state"] == OfficialState.APPEALABLE_SUSPENDED.value
    assert d3["appeal_state"] == AppealState.ACCEPTED_PENDING_REVIEW.value
    assert d3["appeal_count"] == 2
    assert appeal_calls["count"] == 2
    manual_run = client.get(
        f"/api/tasks/runs?account_id={acc_id}&run_type=check_and_appeal&trigger=all-testbatch"
    ).json()[0]
    assert manual_run["appeal_submitted"] is True
    assert manual_run["rpc_outcome_raw"] == 1
    assert manual_run["appeal_skip_reason"] is None

    # Run 4: Official flips to ACTIVE -> local appeal_state transitions to RESOLVED_ACTIVE
    orch.execute_account_task(acc_id, action="check_and_appeal", trigger="scheduled")
    d4 = client.get(f"/api/accounts/{acc_id}").json()["account"]
    assert d4["official_state"] == OfficialState.ACTIVE.value
    assert d4["appeal_state"] == AppealState.RESOLVED_ACTIVE.value
    assert d4["appeal_count"] == 2


def test_build_novnc_url_direct_and_single_port_proxy():
    from app.services.novnc_manager import build_novnc_url

    direct = build_novnc_url("http://1.2.3.4:6080", 6080)
    assert direct == "http://1.2.3.4:6080/vnc.html?autoconnect=1&resize=scale&reconnect=1"

    proxied = build_novnc_url("http://1.2.3.4:10006", 6080)
    assert proxied == (
        "/novnc/6080/vnc.html"
        "?autoconnect=1&resize=scale&reconnect=1&path=novnc/6080/websockify"
    )

    with_subpath = build_novnc_url("https://example.com/ag/", 6081)
    assert with_subpath.startswith("/ag/novnc/6081/vnc.html?")
    assert "path=ag/novnc/6081/websockify" in with_subpath


def test_antigravity_url_helpers_ignore_continue_query_param():
    """Google 登录页的 continue 参数里也含 antigravity.google.com，不能被误判为已到 /appeal。"""
    from app.services.headed_browser import (
        _is_antigravity_appeal,
        _is_google_accounts,
    )

    google_login_url = (
        "https://accounts.google.com/v3/signin/challenge/pwd"
        "?TL=abc&continue=https%3A%2F%2Fantigravity.google.com%2Fappeal"
    )
    assert not _is_antigravity_appeal(google_login_url)
    assert _is_google_accounts(google_login_url)

    assert _is_antigravity_appeal("https://antigravity.google.com/appeal")
    assert _is_antigravity_appeal("https://antigravity.google.com/appeal?hl=en")
    assert not _is_antigravity_appeal("https://antigravity.google.com/")
    assert not _is_google_accounts("https://antigravity.google.com/appeal")


def test_evidence_cleanup_endpoints(client: TestClient):
    """截图/流水/申诉回执/人工接管历史均可按条或批量清理，活跃记录保持受保护。"""
    from datetime import datetime, timedelta, timezone

    from app import config, database
    from app.models import (
        AppealEvent,
        CheckRun,
        ManualTakeoverSession,
        ScreenshotEvidence,
        TakeoverStatus,
    )

    imp = client.post(
        "/api/accounts/batch-import",
        json={"raw_text": "cleanup@gmail.com----pass1234", "delimiter": "----"},
    )
    assert imp.status_code == 200
    account_id = client.get("/api/accounts").json()["items"][0]["id"]

    shots_dir = Path(config.get_settings().screenshots_dir)
    shots_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    db = database.get_session_factory()()
    try:
        shot_files: list[Path] = []
        shot_rows: list[ScreenshotEvidence] = []
        for i in range(3):
            path = shots_dir / f"shot_{i}.png"
            path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([i]))
            shot_files.append(path)
            row = ScreenshotEvidence(
                account_id=account_id,
                event_type=f"event_{i}",
                file_name=path.name,
                file_path=str(path),
                file_size_bytes=path.stat().st_size,
                created_at=now + timedelta(seconds=i),
            )
            db.add(row)
            shot_rows.append(row)

        run_ok = CheckRun(
            account_id=account_id,
            run_type="check",
            engine="http",
            status="SUCCEEDED",
            started_at=now,
        )
        run_active = CheckRun(
            account_id=account_id,
            run_type="check",
            engine="http",
            status="RUNNING",
            started_at=now + timedelta(seconds=1),
        )
        db.add_all([run_ok, run_active])
        db.flush()

        appeals = [
            AppealEvent(
                account_id=account_id,
                outcome_ui="submitted",
                screenshot_id=shot_rows[0].id,
                requested_at=now + timedelta(seconds=i),
            )
            for i in range(2)
        ]
        waiting = ManualTakeoverSession(
            account_id=account_id,
            status=TakeoverStatus.WAITING.value,
            reason="captcha",
            screenshot_id=shot_rows[0].id,
        )
        cancelled = ManualTakeoverSession(
            account_id=account_id,
            status=TakeoverStatus.CANCELLED.value,
            reason="captcha",
        )
        expired = ManualTakeoverSession(
            account_id=account_id,
            status=TakeoverStatus.EXPIRED.value,
            reason="captcha",
        )
        db.add_all([*appeals, waiting, cancelled, expired])
        db.commit()
        shot_ids = [r.id for r in shot_rows]
        run_ok_id, run_active_id = run_ok.id, run_active.id
        appeal_ids = [a.id for a in appeals]
        waiting_id, cancelled_id = waiting.id, cancelled.id
    finally:
        db.close()

    # 截图列表标注归属邮箱，按时间倒序
    listed = client.get("/api/screenshots?limit=10")
    assert listed.status_code == 200
    assert [s["id"] for s in listed.json()] == [shot_ids[2], shot_ids[1], shot_ids[0]]
    assert all(s["account_email"] == "cleanup@gmail.com" for s in listed.json())

    # 单条删除：同时清理磁盘文件并解除回执/接管记录引用
    deleted = client.delete(f"/api/screenshots/{shot_ids[0]}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": 1, "id": shot_ids[0], "files_removed": 1}
    assert not shot_files[0].exists()
    assert client.delete(f"/api/screenshots/{shot_ids[0]}").status_code == 404

    # keep_latest 保留最新一张，其余清理
    cleared = client.post("/api/screenshots/clear", json={"keep_latest": 1})
    assert cleared.status_code == 200
    assert cleared.json() == {"deleted": 1, "files_removed": 1}
    assert [s["id"] for s in client.get("/api/screenshots").json()] == [shot_ids[2]]

    cleared_all = client.post("/api/screenshots/clear", json={})
    assert cleared_all.json() == {"deleted": 1, "files_removed": 1}
    assert client.get("/api/screenshots").json() == []
    assert not any(p.exists() for p in shot_files)

    # 执行流水：活跃任务不可删除、批量清理跳过活跃任务
    runs_list = client.get("/api/tasks/runs")
    assert len(runs_list.json()) == 2
    assert all(r["account_email"] == "cleanup@gmail.com" for r in runs_list.json())
    assert client.delete(f"/api/tasks/runs/{run_active_id}").status_code == 409
    run_clear = client.post("/api/tasks/runs/clear", json={})
    assert run_clear.status_code == 200
    assert run_clear.json() == {"deleted": 1}
    remaining_runs = client.get("/api/tasks/runs").json()
    assert [r["id"] for r in remaining_runs] == [run_active_id]
    assert client.delete(f"/api/tasks/runs/{run_ok_id}").status_code == 404

    # 申诉回执：逐条删除 + 清空
    assert client.delete(f"/api/tasks/appeals/{appeal_ids[0]}").status_code == 200
    appeal_clear = client.post("/api/tasks/appeals/clear", json={})
    assert appeal_clear.json() == {"deleted": 1}
    assert client.get("/api/tasks/appeals").json() == []

    # 人工接管：只清理历史记录，活跃会话删除返回 409
    takeovers_list = client.get("/api/takeovers")
    assert len(takeovers_list.json()) == 3
    assert all(t["account_email"] == "cleanup@gmail.com" for t in takeovers_list.json())
    assert client.delete(f"/api/takeovers/{waiting_id}").status_code == 409
    tk_clear = client.post("/api/takeovers/clear", json={})
    assert tk_clear.status_code == 200
    assert tk_clear.json() == {"deleted": 2}
    remaining_tk = client.get("/api/takeovers").json()
    assert [t["id"] for t in remaining_tk] == [waiting_id]
    assert client.delete(f"/api/takeovers/{cancelled_id}").status_code == 404

    # 引用已解除
    db = database.get_session_factory()()
    try:
        from sqlalchemy import text

        assert db.execute(text("select screenshot_id from appeal_events order by id")).all() == []
        waiting_row = db.get(ManualTakeoverSession, waiting_id)
        assert waiting_row is not None and waiting_row.screenshot_id is None
    finally:
        db.close()


def test_trigger_baselines_and_run_watch_filters(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """批量派发返回基线 run id，并按账号/最小 id/类型/触发方式过滤轮询结果。"""
    from datetime import datetime, timedelta, timezone

    from app import database
    from app.api import tasks as tasks_api
    from app.models import (
        Account,
        CheckRun,
        ManualTakeoverSession,
        TaskStatus,
        TakeoverStatus,
    )

    imported = client.post(
        "/api/accounts/batch-import",
        json={
            "raw_text": (
                "watch-a@gmail.com----passA\n"
                "watch-b@gmail.com----passB\n"
            ),
            "delimiter": "----",
        },
    )
    assert imported.status_code == 200
    accounts = {
        row["email"]: row
        for row in client.get("/api/accounts").json()["items"]
    }
    acc_a = accounts["watch-a@gmail.com"]["id"]
    acc_b = accounts["watch-b@gmail.com"]["id"]

    now = datetime.now(timezone.utc)
    db = database.get_session_factory()()
    try:
        run_a_old = CheckRun(
            account_id=acc_a,
            run_type="check",
            trigger="manual",
            engine="http",
            status="SUCCEEDED",
            started_at=now,
        )
        run_a_batch = CheckRun(
            account_id=acc_a,
            run_type="check_and_appeal",
            trigger="batch",
            engine="http",
            status="SUCCEEDED",
            started_at=now + timedelta(seconds=1),
        )
        run_b = CheckRun(
            account_id=acc_b,
            run_type="check",
            trigger="manual",
            engine="http",
            status="SUCCEEDED",
            started_at=now + timedelta(seconds=2),
        )
        run_waiting = CheckRun(
            account_id=acc_a,
            run_type="login_only",
            trigger="manual",
            engine="browser_hybrid",
            status="WAITING_CAPTCHA",
            started_at=now + timedelta(seconds=3),
        )
        db.add_all([run_a_old, run_a_batch, run_b, run_waiting])
        db.flush()
        waiting_takeover = ManualTakeoverSession(
            account_id=acc_a,
            run_id=run_waiting.id,
            status=TakeoverStatus.WAITING.value,
            reason="captcha",
        )
        db.add(waiting_takeover)
        acc_b_row = db.get(Account, acc_b)
        assert acc_b_row is not None
        acc_b_row.task_status = TaskStatus.WAITING_CAPTCHA.value
        db.commit()
        run_a_old_id = run_a_old.id
        run_a_batch_id = run_a_batch.id
        run_b_id = run_b.id
        run_waiting_id = run_waiting.id
        takeover_id = waiting_takeover.id
    finally:
        db.close()

    # 列表过滤：多账号、min_id、run_type、trigger
    all_a = client.get(
        "/api/tasks/runs",
        params=[("account_ids", acc_a), ("limit", 20)],
    )
    assert all_a.status_code == 200
    assert {row["id"] for row in all_a.json()} == {
        run_a_old_id,
        run_a_batch_id,
        run_waiting_id,
    }
    after_old = client.get(
        "/api/tasks/runs",
        params=[
            ("account_ids", acc_a),
            ("min_id", run_a_old_id),
            ("run_type", "check_and_appeal"),
            ("trigger", "batch"),
        ],
    )
    assert after_old.status_code == 200
    assert [row["id"] for row in after_old.json()] == [run_a_batch_id]

    waiting_rows = client.get(
        "/api/tasks/runs",
        params=[("status", "WAITING_CAPTCHA"), ("account_ids", acc_a)],
    )
    assert waiting_rows.status_code == 200
    assert waiting_rows.json()[0]["takeover_id"] == takeover_id

    # 派发响应带基线 id，并解释被跳过的账号
    called: dict[str, object] = {}

    class FakeOrchestrator:
        def enqueue_accounts(
            self,
            account_ids: list[int],
            action: str = "check_and_appeal",
            trigger: str = "manual",
            force_appeal: bool = False,
            force_browser_login: bool = False,
        ) -> list[int]:
            called.update(
                {
                    "account_ids": account_ids,
                    "action": action,
                    "trigger": trigger,
                    "force_appeal": force_appeal,
                    "force_browser_login": force_browser_login,
                }
            )
            return [acc_a]

    monkeypatch.setattr(tasks_api, "get_orchestrator", lambda: FakeOrchestrator())
    trigger = client.post(
        "/api/tasks/trigger",
        json={"account_ids": [acc_a, acc_b], "action": "check_and_appeal"},
    )
    assert trigger.status_code == 200
    body = trigger.json()
    assert body["queued_account_ids"] == [acc_a]
    assert body["queued_count"] == 1
    assert body["baseline_run_ids"][str(acc_a)] == run_waiting_id
    assert "人工验证" in body["skipped_reasons"][str(acc_b)]
    assert called["account_ids"] == [acc_a, acc_b]
    assert called["trigger"] == "batch"
    assert body["baseline_run_ids"][str(acc_b)] == run_b_id


def test_trigger_all_accounts_and_delta_poll(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """一键验活并申诉：对全部账号派发，并用轻量 delta 接口增量轮询。"""
    from datetime import datetime, timedelta, timezone

    from app import database
    from app.api import tasks as tasks_api
    from app.models import Account, CheckRun, TaskStatus

    imported = client.post(
        "/api/accounts/batch-import",
        json={
            "raw_text": (
                "all-a@gmail.com----passA\n"
                "all-b@gmail.com----passB\n"
                "all-c@gmail.com----passC\n"
            ),
            "delimiter": "----",
        },
    )
    assert imported.status_code == 200
    assert imported.json()["created"] == 3
    accounts = {
        row["email"]: row
        for row in client.get("/api/accounts").json()["items"]
    }
    acc_a = accounts["all-a@gmail.com"]["id"]
    acc_b = accounts["all-b@gmail.com"]["id"]
    acc_c = accounts["all-c@gmail.com"]["id"]

    # Seed statuses so skipped reasons can be derived for busy accounts.
    db = database.get_session_factory()()
    try:
        db.get(Account, acc_b).task_status = TaskStatus.WAITING_CAPTCHA.value
        db.get(Account, acc_c).task_status = TaskStatus.QUEUED.value
        db.commit()
    finally:
        db.close()

    called: dict[str, object] = {}

    class FakeAllOrchestrator:
        def enqueue_accounts(
            self,
            account_ids: list[int] | None = None,
            action: str = "check_and_appeal",
            trigger: str = "manual",
            force_appeal: bool = False,
            force_browser_login: bool = False,
        ) -> list[int]:
            called.update(
                {
                    "account_ids": account_ids,
                    "action": action,
                    "trigger": trigger,
                }
            )
            return [acc_a]

    monkeypatch.setattr(tasks_api, "get_orchestrator", lambda: FakeAllOrchestrator())
    resp = client.post(
        "/api/tasks/trigger-all",
        json={"action": "check_and_appeal"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert called["account_ids"] is None
    assert called["action"] == "check_and_appeal"
    batch_trigger = body["batch_trigger"]
    assert batch_trigger.startswith("all-")
    assert called["trigger"] == batch_trigger
    assert body["total_count"] == 3
    assert body["queued_count"] == 1
    assert body["queued_account_ids"] == [acc_a]
    assert {row["email"] for row in body["accounts"]} == {
        "all-a@gmail.com",
        "all-b@gmail.com",
        "all-c@gmail.com",
    }
    assert "人工验证" in body["skipped_reasons"][str(acc_b)]
    assert "已有任务" in body["skipped_reasons"][str(acc_c)]
    assert body["baseline_run_id"] == 0

    # Invalid action is rejected explicitly.
    assert (
        client.post("/api/tasks/trigger-all", json={"action": "nope"}).status_code
        == 400
    )

    now = datetime.now(timezone.utc)
    db = database.get_session_factory()()
    try:
        run_running = CheckRun(
            account_id=acc_a,
            run_type="check_and_appeal",
            trigger=batch_trigger,
            engine="http",
            status="RUNNING",
            started_at=now,
            finished_at=None,
        )
        run_fresh = CheckRun(
            account_id=acc_b,
            run_type="check_and_appeal",
            trigger=batch_trigger,
            engine="http",
            status="SUCCEEDED",
            official_state_after="ACTIVE",
            started_at=now,
            finished_at=now + timedelta(seconds=1),
        )
        run_stale = CheckRun(
            account_id=acc_c,
            run_type="check_and_appeal",
            trigger=batch_trigger,
            engine="http",
            status="SUCCEEDED",
            official_state_after="ACTIVE",
            started_at=now - timedelta(seconds=30),
            finished_at=now - timedelta(seconds=10),
        )
        other_run = CheckRun(
            account_id=acc_c,
            run_type="check_and_appeal",
            trigger="manual",
            engine="http",
            status="SUCCEEDED",
            started_at=now,
            finished_at=now + timedelta(seconds=2),
        )
        db.add_all([run_running, run_fresh, run_stale, other_run])
        db.commit()
        run_running_id = run_running.id
        run_fresh_id = run_fresh.id
    finally:
        db.close()

    # Active runs are always included; finished runs only when finished >= since.
    delta = client.get(
        "/api/tasks/runs/delta",
        params={
            "trigger": batch_trigger,
            "since": now.isoformat(),
            "run_type": "check_and_appeal",
        },
    )
    assert delta.status_code == 200
    delta_body = delta.json()
    assert "server_time" in delta_body
    assert {row["id"] for row in delta_body["runs"]} == {
        run_running_id,
        run_fresh_id,
    }
    assert delta_body["has_more"] is False
    assert delta_body["runs"][0]["account_email"] == "all-a@gmail.com"

    paged = client.get(
        "/api/tasks/runs/delta",
        params={
            "trigger": batch_trigger,
            "since": now.isoformat(),
            "limit": 1,
        },
    )
    assert paged.status_code == 200
    assert len(paged.json()["runs"]) == 1
    assert paged.json()["has_more"] is True

    # Advancing since drops the already-finished run; active run stays.
    later = client.get(
        "/api/tasks/runs/delta",
        params={
            "trigger": batch_trigger,
            "since": (now + timedelta(seconds=5)).isoformat(),
        },
    )
    assert {row["id"] for row in later.json()["runs"]} == {run_running_id}

    # min_id skips old runs.
    after_running = client.get(
        "/api/tasks/runs/delta",
        params={
            "trigger": batch_trigger,
            "since": (now + timedelta(seconds=5)).isoformat(),
            "min_id": run_running_id,
        },
    )
    assert after_running.json()["runs"] == []


def test_trigger_all_rejects_empty_inventory(client: TestClient):
    resp = client.post("/api/tasks/trigger-all", json={"action": "check_and_appeal"})
    assert resp.status_code == 400
    assert "暂无已导入账号" in resp.json()["detail"]


def test_enqueue_all_accounts_commits_before_submit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    from app.database import get_session_factory
    from app.models import Account, TaskStatus
    from app.services.orchestrator import TaskOrchestrator

    imported = client.post(
        "/api/accounts/batch-import",
        json={
            "raw_text": (
                "enqueue-a@gmail.com----passA\n"
                "enqueue-b@gmail.com----passB\n"
            ),
            "delimiter": "----",
        },
    )
    assert imported.status_code == 200

    orch = TaskOrchestrator()
    old_executor = orch._executor
    calls: list[tuple[object, ...]] = []

    class InspectingExecutor:
        def submit(self, _fn, *args):
            # The QUEUED state must already be committed when workers start.
            with get_session_factory()() as db:
                acc = db.get(Account, args[0])
                assert acc is not None
                assert acc.task_status == TaskStatus.QUEUED.value
            calls.append(args)

    old_executor.shutdown(wait=False)
    orch._executor = InspectingExecutor()  # type: ignore[assignment]

    queued = orch.enqueue_accounts(
        account_ids=None,
        action="check_and_appeal",
        trigger="all-commit-test",
    )
    assert len(queued) == 2
    assert len(calls) == 2
    assert all(call[2] == "all-commit-test" for call in calls)


def test_captcha_solver_settings_persist(client: TestClient):
    """打码器默认关闭；开关、User-Token 与超时可通过全局配置持久化。"""
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    defaults = initial.json()
    assert defaults["captcha_solver_enabled"] is False
    assert defaults["captcha_solver_api_key"] == ""
    assert defaults["captcha_solver_timeout_seconds"] == 180

    defaults.update(
        {
            "captcha_solver_enabled": True,
            "captcha_solver_api_key": "nocaptcha-user-token",
            "captcha_solver_timeout_seconds": 240,
        }
    )
    updated = client.put("/api/settings", json=defaults)
    assert updated.status_code == 200
    assert updated.json()["captcha_solver_enabled"] is True
    assert updated.json()["captcha_solver_api_key"] == "nocaptcha-user-token"
    assert updated.json()["captcha_solver_timeout_seconds"] == 240

    persisted = client.get("/api/settings").json()
    assert persisted["captcha_solver_enabled"] is True
    assert persisted["captcha_solver_api_key"] == "nocaptcha-user-token"
    assert persisted["captcha_solver_timeout_seconds"] == 240
