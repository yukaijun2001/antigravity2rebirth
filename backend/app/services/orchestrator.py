from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto import get_vault
from app.database import get_session_factory
from app.models import (
    Account,
    AppealEvent,
    AppealMode,
    AppealState,
    CheckRun,
    ManualTakeoverSession,
    OfficialState,
    ScreenshotEvidence,
    ScreenshotPolicy,
    TakeoverStatus,
    TaskStatus,
    utcnow,
)
from app.services.antigravity_http import (
    APPEAL_URL,
    AntigravityHttpClient,
    SessionExpiredError,
)
from app.services.captcha_solver import CaptchaSolverConfig
from app.services.headed_browser import (
    capture_status_screenshot_browser,
    login_google_headed,
    submit_appeal_in_headed_browser,
)
from app.services.lock_service import get_lock_manager
from app.services.novnc_manager import DisplaySlot, get_novnc_manager
from app.services.proxy_service import check_proxy_health, resolve_account_proxy
from app.services.settings_service import get_runtime_settings, resolve_account_policy


def _record_screenshot(
    db: Session,
    account_id: int,
    run_id: int | None,
    event_type: str,
    file_path: str,
    page_url: str | None = None,
    note: str | None = None,
) -> ScreenshotEvidence:
    p = Path(file_path)
    size = p.stat().st_size if p.exists() else 0
    ev = ScreenshotEvidence(
        account_id=account_id,
        run_id=run_id,
        event_type=event_type,
        file_name=p.name,
        file_path=str(p),
        page_url=page_url,
        note=note,
        file_size_bytes=size,
    )
    db.add(ev)
    db.flush()
    return ev


class TaskOrchestrator:
    """
    Manages HTTP vitality checks, headed Chrome login & appeal workers,
    noVNC manual takeover sessions, and periodic 24h (configurable) recheck scheduling.
    """

    def __init__(self) -> None:
        settings = get_settings()
        self._executor = ThreadPoolExecutor(
            max_workers=max(8, settings.http_concurrency + settings.browser_concurrency),
            thread_name_prefix="ag-worker",
        )
        self._browser_sem = threading.Semaphore(max(1, settings.browser_concurrency))
        self._stop_event = threading.Event()
        self._scheduler_thread: threading.Thread | None = None

    def start_scheduler(self) -> None:
        if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
            return
        self._stop_event.clear()
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop,
            name="ag-scheduler",
            daemon=True,
        )
        self._scheduler_thread.start()

    def stop_scheduler(self) -> None:
        self._stop_event.set()
        if self._scheduler_thread is not None:
            self._scheduler_thread.join(timeout=3)
            self._scheduler_thread = None

    def _scheduler_loop(self) -> None:
        settings = get_settings()
        poll = max(5, settings.scheduler_poll_seconds)
        while not self._stop_event.wait(poll):
            try:
                self.dispatch_due_accounts()
            except Exception:
                pass

    def dispatch_due_accounts(self) -> list[int]:
        session_factory = get_session_factory()
        dispatched: list[int] = []
        with session_factory() as db:
            runtime_cfg = get_runtime_settings(db)
            if not runtime_cfg.get("scheduler_enabled", False):
                return dispatched
            now = utcnow()
            due_accounts = (
                db.query(Account)
                .filter(
                    Account.enabled.is_(True),
                    Account.task_status == TaskStatus.IDLE.value,
                    (Account.next_check_at.is_(None) | (Account.next_check_at <= now)),
                )
                .order_by(Account.next_check_at.asc())
                .limit(int(runtime_cfg.get("http_concurrency", 20)))
                .all()
            )
            pending_dispatches: list[tuple[int, str]] = []
            for acc in due_accounts:
                policy = resolve_account_policy(acc, runtime_cfg)
                action = "check_and_appeal" if policy["auto_appeal"] else "check"
                acc.task_status = TaskStatus.QUEUED.value
                dispatched.append(acc.id)
                pending_dispatches.append((acc.id, action))
            db.commit()
            # Submit only after QUEUED is committed so fast workers cannot be
            # overwritten back to QUEUED by this transaction.
            for account_id, action in pending_dispatches:
                self._executor.submit(
                    self.execute_account_task,
                    account_id,
                    action,
                    "scheduled",
                    False,
                    False,
                )
        return dispatched

    def enqueue_accounts(
        self,
        account_ids: list[int] | None = None,
        action: str = "check_and_appeal",
        trigger: str = "manual",
        force_appeal: bool = False,
        force_browser_login: bool = False,
    ) -> list[int]:
        session_factory = get_session_factory()
        queued: list[int] = []
        with session_factory() as db:
            query = db.query(Account)
            if account_ids is not None:
                query = query.filter(Account.id.in_(account_ids))
            accounts = query.order_by(Account.id.asc()).all()
            pending_ids: list[int] = []
            for acc in accounts:
                if acc.task_status in (
                    TaskStatus.QUEUED.value,
                    TaskStatus.RUNNING_HTTP.value,
                    TaskStatus.RUNNING_BROWSER.value,
                    TaskStatus.WAITING_CAPTCHA.value,
                ):
                    continue
                acc.task_status = TaskStatus.QUEUED.value
                queued.append(acc.id)
                pending_ids.append(acc.id)
            db.commit()
            for account_id in pending_ids:
                self._executor.submit(
                    self.execute_account_task,
                    account_id,
                    action,
                    trigger,
                    force_appeal,
                    force_browser_login,
                )
        return queued

    def execute_account_task(
        self,
        account_id: int,
        action: str = "check_and_appeal",
        trigger: str = "manual",
        force_appeal: bool = False,
        force_browser_login: bool = False,
    ) -> None:
        lock_mgr = get_lock_manager()
        with lock_mgr.acquire(account_id) as acquired:
            if not acquired:
                session_factory = get_session_factory()
                with session_factory() as db:
                    acc = db.get(Account, account_id)
                    if acc is not None and acc.task_status == TaskStatus.QUEUED.value:
                        acc.task_status = TaskStatus.IDLE.value
                        db.commit()
                return
            self._run_locked(account_id, action, trigger, force_appeal, force_browser_login)

    def _run_locked(
        self,
        account_id: int,
        action: str,
        trigger: str,
        force_appeal: bool,
        force_browser_login: bool,
    ) -> None:
        session_factory = get_session_factory()
        vault = get_vault()
        settings = get_settings()
        logs: list[str] = []
        run_id: int | None = None

        with session_factory() as db:
            account = db.get(Account, account_id)
            if account is None:
                return
            runtime_cfg = get_runtime_settings(db)
            policy = resolve_account_policy(account, runtime_cfg)
            proxy_url, proxy_masked, proxy_id = resolve_account_proxy(account, runtime_cfg)

            run = CheckRun(
                account_id=account.id,
                run_type=action,
                trigger=trigger,
                engine="http",
                status="RUNNING",
                official_state_before=account.official_state,
                proxy_id=proxy_id,
            )
            db.add(run)
            account.task_status = TaskStatus.RUNNING_HTTP.value
            db.commit()
            db.refresh(run)
            run_id = run.id

            email = account.email
            password = vault.decrypt(account.password_encrypted) or ""
            totp_secret = vault.decrypt(account.totp_secret_encrypted)
            cookies: list[dict[str, Any]] | None = vault.decrypt_json(account.cookies_encrypted)
            novnc_base = runtime_cfg.get("novnc_public_base_url") or settings.novnc_public_base_url
            captcha_solver = CaptchaSolverConfig.from_runtime_settings(runtime_cfg)

        logs.append(f"[START] account={email} action={action} trigger={trigger} proxy={proxy_masked}")

        egress_ip: str | None = None
        used_browser_login = False
        captcha_triggered = False
        login_screenshot_path: str | None = None

        try:
            # Best-effort egress IP probe (non-blocking if external IP endpoint unreachable)
            probe = check_proxy_health(proxy_url, timeout_seconds=8)
            if probe.get("ok"):
                egress_ip = probe.get("egress_ip")
                logs.append(f"[PROXY] Egress IP verified: {egress_ip} ({probe.get('latency_ms')}ms)")

            # Step 1: Attempt pure-HTTP status check if we have saved cookies & login not forced
            status_res = None
            need_login = force_browser_login or not cookies or action == "login_only"

            if not need_login and cookies:
                client = AntigravityHttpClient(cookies=cookies, proxy_url=proxy_url)
                try:
                    logs.append("[HTTP] Checking Antigravity status via x1XYxc using stored cookies")
                    status_res = client.check_status()
                    refreshed = client.export_cookies()
                    if refreshed:
                        cookies = refreshed
                    logs.append(
                        f"[HTTP] x1XYxc -> state={status_res.official_state.value} (raw={status_res.rpc_state_raw})"
                    )
                except SessionExpiredError as exc:
                    logs.append(f"[HTTP] Stored session expired ({exc}); escalating to headed Chrome login")
                    need_login = True
                finally:
                    client.close()

            # Step 2: Headed Chrome login when session missing/expired
            if need_login:
                with session_factory() as db:
                    acc = db.get(Account, account_id)
                    run = db.get(CheckRun, run_id)
                    if acc:
                        acc.task_status = TaskStatus.RUNNING_BROWSER.value
                    if run:
                        run.engine = "browser_hybrid"
                        run.used_browser_login = True
                    db.commit()

                def on_takeover(reason: str, current_url: str, slot: DisplaySlot, shot_path: str | None) -> str:
                    nonlocal captcha_triggered
                    captcha_triggered = True
                    novnc_mgr = get_novnc_manager()
                    novnc_url = novnc_mgr.expose_novnc(slot, public_base_url=novnc_base)
                    with session_factory() as tdb:
                        shot_id = None
                        if shot_path:
                            ev = _record_screenshot(
                                tdb,
                                account_id=account_id,
                                run_id=run_id,
                                event_type="captcha_gate",
                                file_path=shot_path,
                                page_url=current_url,
                                note=reason[:240],
                            )
                            shot_id = ev.id
                        takeover = ManualTakeoverSession(
                            account_id=account_id,
                            run_id=run_id,
                            status=TakeoverStatus.WAITING.value,
                            reason=reason[:250],
                            vnc_display=slot.display_num if slot.uses_virtual_display else None,
                            vnc_port=slot.vnc_port if slot.uses_virtual_display else None,
                            ws_port=slot.ws_port if slot.uses_virtual_display else None,
                            novnc_url=novnc_url,
                            proxy_masked=proxy_masked,
                            current_url=current_url[:500],
                            screenshot_id=shot_id,
                            expires_at=utcnow() + timedelta(seconds=settings.manual_takeover_timeout_seconds),
                        )
                        tdb.add(takeover)
                        acc = tdb.get(Account, account_id)
                        run_row = tdb.get(CheckRun, run_id)
                        if acc:
                            acc.task_status = TaskStatus.WAITING_CAPTCHA.value
                        if run_row:
                            run_row.status = "WAITING_CAPTCHA"
                            run_row.captcha_triggered = True
                        tdb.commit()
                        tdb.refresh(takeover)
                        tid = takeover.id

                    handle = novnc_mgr.register_takeover(tid, account_id)
                    try:
                        signaled = handle.event.wait(timeout=settings.manual_takeover_timeout_seconds)
                        decision = handle.decision if signaled else "timeout"
                    finally:
                        novnc_mgr.unregister_takeover(tid)

                    with session_factory() as tdb:
                        takeover = tdb.get(ManualTakeoverSession, tid)
                        if takeover:
                            if decision == "resume":
                                takeover.status = TakeoverStatus.COMPLETED.value
                            elif decision == "cancel":
                                takeover.status = TakeoverStatus.CANCELLED.value
                            else:
                                takeover.status = TakeoverStatus.EXPIRED.value
                            takeover.resolved_at = utcnow()
                        acc = tdb.get(Account, account_id)
                        run_row = tdb.get(CheckRun, run_id)
                        if acc and decision == "resume":
                            acc.task_status = TaskStatus.RUNNING_BROWSER.value
                        if run_row and decision == "resume":
                            run_row.status = "RUNNING"
                        tdb.commit()
                    return decision

                with self._browser_sem:
                    used_browser_login = True
                    capture_shot = policy["screenshot_policy"] != ScreenshotPolicy.OFF.value
                    login_res = login_google_headed(
                        account_id=account_id,
                        email=email,
                        password=password,
                        totp_secret=totp_secret,
                        proxy_url=proxy_url,
                        capture_screenshot=capture_shot,
                        takeover_cb=on_takeover,
                        log=logs,
                        public_novnc_base_url=novnc_base,
                        captcha_solver=captcha_solver,
                    )
                    cookies = login_res.cookies
                    login_screenshot_path = login_res.screenshot_path
                    captcha_triggered = captcha_triggered or login_res.captcha_triggered

                # Persist newly acquired cookies immediately
                with session_factory() as db:
                    acc = db.get(Account, account_id)
                    if acc:
                        acc.cookies_encrypted = vault.encrypt_json(cookies)
                        acc.session_valid = True
                        acc.session_updated_at = utcnow()
                    if login_screenshot_path:
                        _record_screenshot(
                            db,
                            account_id=account_id,
                            run_id=run_id,
                            event_type="login_appeal_page",
                            file_path=login_screenshot_path,
                            page_url=APPEAL_URL,
                            note="Headed Chrome login landed on /appeal",
                        )
                    db.commit()

                # Authoritative HTTP status check right after login
                client = AntigravityHttpClient(cookies=cookies, proxy_url=proxy_url)
                try:
                    status_res = client.check_status()
                    logs.append(
                        f"[HTTP] Post-login x1XYxc -> state={status_res.official_state.value} (raw={status_res.rpc_state_raw})"
                    )
                finally:
                    client.close()

            assert status_res is not None

            # Step 3: Screenshot evidence on scheduled/manual check if policy requires it
            should_capture_status_shot = (
                policy["screenshot_policy"] == ScreenshotPolicy.EVERY_CHECK.value
                and not login_screenshot_path
            ) or (
                policy["screenshot_policy"] == ScreenshotPolicy.KEY_EVENTS.value
                and status_res.official_state == OfficialState.ACTIVE
                and not login_screenshot_path
            )
            if should_capture_status_shot and cookies:
                with self._browser_sem:
                    shot_path, shot_url = capture_status_screenshot_browser(
                        account_id=account_id,
                        cookies=cookies,
                        proxy_url=proxy_url,
                        event_type="status_active" if status_res.official_state == OfficialState.ACTIVE else "scheduled_check",
                    )
                    if shot_path:
                        with session_factory() as db:
                            _record_screenshot(
                                db,
                                account_id=account_id,
                                run_id=run_id,
                                event_type="status_active" if status_res.official_state == OfficialState.ACTIVE else "scheduled_check",
                                file_path=shot_path,
                                page_url=shot_url,
                                note=f"Official state: {status_res.official_state.value}",
                            )
                            db.commit()
                        logs.append(f"[SCREENSHOT] Captured evidence: {Path(shot_path).name}")

            # Step 4: Evaluate authoritative official state & decide appeal submission
            appeal_outcome_raw: int | None = None
            now = utcnow()

            with session_factory() as db:
                acc = db.get(Account, account_id)
                assert acc is not None
                previous_appeal_state = acc.appeal_state
                acc.official_state = status_res.official_state.value
                acc.last_checked_at = now
                acc.next_check_at = now + timedelta(hours=policy["recheck_interval_hours"])
                acc.last_egress_ip = egress_ip or acc.last_egress_ip
                acc.consecutive_errors = 0
                acc.last_error_code = None
                acc.last_error_message = None

                if status_res.official_state == OfficialState.ACTIVE:
                    if previous_appeal_state in (
                        AppealState.ACCEPTED_PENDING_REVIEW.value,
                        AppealState.APPROVED_ACKNOWLEDGED.value,
                        AppealState.SUBMIT_FAILED.value,
                    ):
                        acc.appeal_state = AppealState.RESOLVED_ACTIVE.value
                    logs.append("[STATE] Authoritative x1XYxc=[1] ACTIVE; no appeal needed")
                elif status_res.official_state == OfficialState.FAMILY_MANAGER_RESTRICTED:
                    logs.append("[STATE] Authoritative x1XYxc=[3] FAMILY_MANAGER_RESTRICTED; skipping appeal")

                # Manual clicks ("验活并自动申诉" / batch button) are an explicit
                # user intent: never silently skip them because of the local
                # cooldown.  The cooldown still protects scheduled checks from
                # re-submitting UA1Goc every recheck interval.
                manual_trigger = (
                    trigger in ("manual", "batch") or trigger.startswith("all-")
                )
                next_appeal_at = acc.next_appeal_eligible_at
                if next_appeal_at is not None and next_appeal_at.tzinfo is None:
                    # SQLite (tests/dev) drops tzinfo; Postgres returns aware.
                    next_appeal_at = next_appeal_at.replace(tzinfo=timezone.utc)
                eligible_for_appeal = (
                    action in ("check_and_appeal", "appeal_only")
                    and status_res.official_state == OfficialState.APPEALABLE_SUSPENDED
                    and (
                        force_appeal
                        or manual_trigger
                        or next_appeal_at is None
                        or next_appeal_at <= now
                    )
                )
                db.commit()

            if eligible_for_appeal and cookies:
                appeal_mode = policy["appeal_mode"]
                logs.append(f"[APPEAL] Account suspended and eligible -> submitting via mode={appeal_mode}")
                req_ts = utcnow()
                next_eligible = req_ts + timedelta(hours=policy["appeal_cooldown_hours"])

                if appeal_mode == AppealMode.BROWSER_HYBRID.value:
                    with self._browser_sem:
                        res = submit_appeal_in_headed_browser(
                            account_id=account_id,
                            cookies=cookies,
                            proxy_url=proxy_url,
                            log=logs,
                        )
                    appeal_outcome_raw = res.outcome_raw
                    with session_factory() as db:
                        acc = db.get(Account, account_id)
                        assert acc is not None
                        shot_id = None
                        if res.screenshot_path:
                            ev = _record_screenshot(
                                db,
                                account_id=account_id,
                                run_id=run_id,
                                event_type="appeal_submitted",
                                file_path=res.screenshot_path,
                                page_url=res.page_url,
                                note=f"UA1Goc outcome={res.outcome_raw} ({res.outcome_ui})",
                            )
                            shot_id = ev.id
                        if res.cookies:
                            acc.cookies_encrypted = vault.encrypt_json(res.cookies)
                            acc.session_updated_at = utcnow()
                        acc.appeal_state = res.appeal_state.value
                        acc.last_appeal_at = utcnow()
                        acc.next_appeal_eligible_at = next_eligible
                        acc.appeal_count += 1
                        event = AppealEvent(
                            account_id=account_id,
                            run_id=run_id,
                            mode=AppealMode.BROWSER_HYBRID.value,
                            trigger=trigger,
                            outcome_raw=res.outcome_raw,
                            outcome_ui=res.outcome_ui,
                            rpc_http_status=res.http_status,
                            proxy_id=proxy_id,
                            egress_ip=egress_ip,
                            screenshot_id=shot_id,
                            next_eligible_at=next_eligible,
                            raw_response_excerpt=res.raw_excerpt,
                            requested_at=req_ts,
                            finished_at=utcnow(),
                        )
                        db.add(event)
                        db.commit()
                    logs.append(
                        f"[APPEAL] UA1Goc receipt outcome={res.outcome_raw} ({res.outcome_ui}), screenshot saved"
                    )
                else:
                    client = AntigravityHttpClient(cookies=cookies, proxy_url=proxy_url)
                    try:
                        http_res = client.submit_appeal()
                    finally:
                        client.close()
                    appeal_outcome_raw = http_res.outcome_raw
                    with session_factory() as db:
                        acc = db.get(Account, account_id)
                        assert acc is not None
                        acc.appeal_state = http_res.appeal_state.value
                        acc.last_appeal_at = utcnow()
                        acc.next_appeal_eligible_at = next_eligible
                        acc.appeal_count += 1
                        event = AppealEvent(
                            account_id=account_id,
                            run_id=run_id,
                            mode=AppealMode.HTTP.value,
                            trigger=trigger,
                            outcome_raw=http_res.outcome_raw,
                            outcome_ui=http_res.outcome_ui,
                            rpc_http_status=http_res.http_status,
                            proxy_id=proxy_id,
                            egress_ip=egress_ip,
                            screenshot_id=None,
                            next_eligible_at=next_eligible,
                            raw_response_excerpt=str(http_res.raw_payload)[:500],
                            requested_at=req_ts,
                            finished_at=utcnow(),
                        )
                        db.add(event)
                        db.commit()
                    logs.append(
                        f"[APPEAL] Pure-HTTP UA1Goc receipt outcome={http_res.outcome_raw} ({http_res.outcome_ui})"
                    )
            elif action in ("check_and_appeal", "appeal_only") and status_res.official_state == OfficialState.APPEALABLE_SUSPENDED:
                logs.append("[APPEAL] Cooldown active; skipping duplicate UA1Goc submission until next_appeal_eligible_at")

            # Finalize CheckRun as SUCCEEDED
            with session_factory() as db:
                acc = db.get(Account, account_id)
                run = db.get(CheckRun, run_id)
                if acc:
                    acc.task_status = TaskStatus.IDLE.value
                if run and acc:
                    run.status = "SUCCEEDED"
                    run.official_state_after = acc.official_state
                    run.appeal_state_after = acc.appeal_state
                    run.rpc_state_raw = status_res.rpc_state_raw
                    run.rpc_outcome_raw = appeal_outcome_raw
                    run.rpc_http_status = status_res.http_status
                    run.egress_ip = egress_ip
                    run.used_browser_login = used_browser_login
                    run.captcha_triggered = captcha_triggered
                    run.log_lines = "\n".join(logs)
                    run.finished_at = utcnow()
                db.commit()

        except Exception as exc:
            err_code = getattr(exc, "code", exc.__class__.__name__)
            err_msg = str(exc)
            logs.append(f"[ERROR] {err_code}: {err_msg}")
            with session_factory() as db:
                acc = db.get(Account, account_id)
                run = db.get(CheckRun, run_id)
                if acc:
                    acc.task_status = TaskStatus.IDLE.value
                    acc.consecutive_errors += 1
                    acc.last_error_code = str(err_code)[:60]
                    acc.last_error_message = err_msg[:1000]
                    if isinstance(exc, SessionExpiredError):
                        acc.session_valid = False
                    if acc.official_state == OfficialState.UNKNOWN.value:
                        acc.official_state = OfficialState.CHECK_ERROR.value
                    # Backoff retry: 15 min * consecutive errors (capped at 6h)
                    backoff_mins = min(360, 15 * acc.consecutive_errors)
                    acc.next_check_at = utcnow() + timedelta(minutes=backoff_mins)
                if run:
                    run.status = "FAILED"
                    run.egress_ip = egress_ip
                    run.used_browser_login = used_browser_login
                    run.captcha_triggered = captcha_triggered
                    run.error_code = str(err_code)[:60]
                    run.error_message = err_msg[:1000]
                    run.log_lines = "\n".join(logs)
                    run.finished_at = utcnow()
                db.commit()


_orchestrator: TaskOrchestrator | None = None


def get_orchestrator() -> TaskOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = TaskOrchestrator()
    return _orchestrator
