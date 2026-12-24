from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Account,
    AppealEvent,
    CheckRun,
    ManualTakeoverSession,
    OfficialState,
    TaskStatus,
    TakeoverStatus,
    utcnow,
)
from app.schemas import (
    AppealEventOut,
    BatchRunsDeltaOut,
    CheckRunOut,
    RunScreenshotOut,
    TaskTriggerAllRequest,
    TaskTriggerRequest,
)
from app.services.orchestrator import get_orchestrator

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

ACTIVE_RUN_STATUSES = ("RUNNING", "WAITING_CAPTCHA")


class RunClearRequest(BaseModel):
    account_id: int | None = None
    keep_latest: int = Field(default=0, ge=0, le=200)
    include_active: bool = False


class AppealClearRequest(BaseModel):
    account_id: int | None = None
    keep_latest: int = Field(default=0, ge=0, le=200)


@router.post("/trigger")
def trigger_tasks(
    payload: TaskTriggerRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if payload.action not in ("check", "check_and_appeal", "appeal_only", "login_only"):
        raise HTTPException(status_code=400, detail=f"Unsupported action: {payload.action}")
    requested_ids = list(dict.fromkeys(payload.account_ids))
    accounts = {
        acc.id: acc
        for acc in db.query(Account).filter(Account.id.in_(requested_ids)).all()
    }
    baseline_rows = (
        db.query(CheckRun.account_id, func.max(CheckRun.id))
        .filter(CheckRun.account_id.in_(requested_ids))
        .group_by(CheckRun.account_id)
        .all()
    )
    baseline_run_ids = {
        str(account_id): int(max_run_id)
        for account_id, max_run_id in baseline_rows
        if max_run_id is not None
    }
    queued = get_orchestrator().enqueue_accounts(
        account_ids=requested_ids,
        action=payload.action,
        trigger="manual" if len(requested_ids) == 1 else "batch",
        force_appeal=payload.force_appeal,
        force_browser_login=payload.force_browser_login,
    )
    queued_set = set(queued)
    busy_statuses = {
        TaskStatus.QUEUED.value,
        TaskStatus.RUNNING_HTTP.value,
        TaskStatus.RUNNING_BROWSER.value,
        TaskStatus.WAITING_CAPTCHA.value,
    }
    skipped_reasons: dict[str, str] = {}
    for account_id in requested_ids:
        if account_id in queued_set:
            continue
        account = accounts.get(account_id)
        if account is None:
            reason = "账号不存在或已被删除"
        elif account.task_status == TaskStatus.WAITING_CAPTCHA.value:
            reason = "当前正在等待人工验证，请先完成接管"
        elif account.task_status in busy_statuses:
            reason = "当前已有任务在执行，本次未重复派发"
        else:
            reason = "任务暂时未能入队，请稍后重试"
        skipped_reasons[str(account_id)] = reason
    return {
        "queued_count": len(queued),
        "queued_account_ids": queued,
        "baseline_run_ids": baseline_run_ids,
        "skipped_reasons": skipped_reasons,
    }


@router.post("/trigger-all")
def trigger_all_tasks(
    payload: TaskTriggerAllRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run one operation across every imported account (ignoring filters/pages)."""
    if payload.action not in ("check", "check_and_appeal", "appeal_only", "login_only"):
        raise HTTPException(status_code=400, detail=f"Unsupported action: {payload.action}")

    account_rows = (
        db.query(Account.id, Account.email, Account.task_status)
        .order_by(Account.id.asc())
        .all()
    )
    if not account_rows:
        raise HTTPException(status_code=400, detail="暂无已导入账号")

    accounts = [{"id": row.id, "email": row.email} for row in account_rows]
    baseline_run_id = int(db.query(func.max(CheckRun.id)).scalar() or 0)
    # Unique trigger token lets the frontend track this batch incrementally
    # without sending thousands of account ids in every poll request.
    batch_trigger = f"all-{secrets.token_hex(5)}"
    server_time = utcnow()
    queued = get_orchestrator().enqueue_accounts(
        account_ids=None,
        action=payload.action,
        trigger=batch_trigger,
        force_appeal=payload.force_appeal,
        force_browser_login=payload.force_browser_login,
    )
    queued_set = set(queued)
    busy_statuses = {
        TaskStatus.QUEUED.value,
        TaskStatus.RUNNING_HTTP.value,
        TaskStatus.RUNNING_BROWSER.value,
        TaskStatus.WAITING_CAPTCHA.value,
    }
    skipped_reasons: dict[str, str] = {}
    for row in account_rows:
        if row.id in queued_set:
            continue
        if row.task_status == TaskStatus.WAITING_CAPTCHA.value:
            reason = "当前正在等待人工验证，请先完成接管"
        elif row.task_status in busy_statuses:
            reason = "当前已有任务在执行，本次未重复派发"
        else:
            reason = "任务暂时未能入队，请稍后重试"
        skipped_reasons[str(row.id)] = reason

    return {
        "batch_trigger": batch_trigger,
        "action": payload.action,
        "server_time": server_time.isoformat(),
        "baseline_run_id": baseline_run_id,
        "total_count": len(account_rows),
        "queued_count": len(queued),
        "queued_account_ids": queued,
        "skipped_reasons": skipped_reasons,
        "accounts": accounts,
    }


@router.post("/scheduler/run-now")
def trigger_scheduler_now() -> dict[str, Any]:
    dispatched = get_orchestrator().dispatch_due_accounts()
    return {"dispatched_count": len(dispatched), "account_ids": dispatched}


@router.get("/runs", response_model=list[CheckRunOut])
def list_runs(
    account_id: int | None = Query(default=None),
    account_ids: list[int] | None = Query(default=None),
    min_id: int | None = Query(default=None),
    run_type: str | None = Query(default=None),
    trigger: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[CheckRunOut]:
    query = db.query(CheckRun).options(joinedload(CheckRun.account), joinedload(CheckRun.screenshots))
    if account_id is not None:
        query = query.filter(CheckRun.account_id == account_id)
    if account_ids:
        query = query.filter(CheckRun.account_id.in_(account_ids))
    if min_id is not None:
        query = query.filter(CheckRun.id > min_id)
    if run_type:
        query = query.filter(CheckRun.run_type == run_type)
    if trigger:
        query = query.filter(CheckRun.trigger == trigger)
    if status:
        query = query.filter(CheckRun.status == status)
    rows = query.order_by(CheckRun.started_at.desc()).limit(limit).all()
    takeover_by_run: dict[int, int] = {}
    run_ids = [row.id for row in rows if row.status == "WAITING_CAPTCHA"]
    if run_ids:
        takeover_rows = (
            db.query(ManualTakeoverSession.run_id, func.max(ManualTakeoverSession.id))
            .filter(
                ManualTakeoverSession.run_id.in_(run_ids),
                ManualTakeoverSession.status.in_(
                    (TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value)
                ),
            )
            .group_by(ManualTakeoverSession.run_id)
            .all()
        )
        takeover_by_run = {
            int(run_id): int(takeover_id)
            for run_id, takeover_id in takeover_rows
            if run_id is not None and takeover_id is not None
        }
    return [_serialize_run(r, takeover_by_run.get(r.id)) for r in rows]


@router.get("/runs/delta", response_model=BatchRunsDeltaOut)
def list_runs_delta(
    trigger: str = Query(min_length=1, max_length=32),
    since: datetime | None = Query(default=None),
    min_id: int = Query(default=0, ge=0),
    run_type: str | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> BatchRunsDeltaOut:
    """Incremental batch progress: active runs + runs finished after `since`.

    `server_time` is captured before querying so a run that finishes right
    after the query is guaranteed to be returned on the next poll.
    """
    now = utcnow()
    query = (
        db.query(CheckRun)
        .options(joinedload(CheckRun.account), joinedload(CheckRun.screenshots))
        .filter(CheckRun.trigger == trigger, CheckRun.id > min_id)
    )
    if run_type:
        query = query.filter(CheckRun.run_type == run_type)
    if since is not None:
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        query = query.filter(
            or_(CheckRun.finished_at.is_(None), CheckRun.finished_at >= since)
        )
    rows = query.order_by(CheckRun.id.asc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]

    takeover_by_run: dict[int, int] = {}
    run_ids = [row.id for row in rows if row.status == "WAITING_CAPTCHA"]
    if run_ids:
        takeover_rows = (
            db.query(ManualTakeoverSession.run_id, func.max(ManualTakeoverSession.id))
            .filter(
                ManualTakeoverSession.run_id.in_(run_ids),
                ManualTakeoverSession.status.in_(
                    (TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value)
                ),
            )
            .group_by(ManualTakeoverSession.run_id)
            .all()
        )
        takeover_by_run = {
            int(run_id): int(takeover_id)
            for run_id, takeover_id in takeover_rows
            if run_id is not None and takeover_id is not None
        }

    return BatchRunsDeltaOut(
        server_time=now,
        runs=[_serialize_run(r, takeover_by_run.get(r.id)) for r in rows],
        has_more=has_more,
    )


def _serialize_run(run: CheckRun, takeover_id: int | None) -> CheckRunOut:
    """Attach derived fields so the UI never mistakes a historical appeal state
    for an appeal filed during this run."""
    shots = sorted(run.screenshots, key=lambda s: s.id)
    submitted = run.rpc_outcome_raw is not None
    skip_reason: str | None = None
    if (
        not submitted
        and run.status == "SUCCEEDED"
        and run.run_type in ("check_and_appeal", "appeal_only")
        and run.official_state_after == OfficialState.APPEALABLE_SUSPENDED.value
    ):
        skip_reason = (
            "cooldown"
            if run.log_lines and "Cooldown active" in run.log_lines
            else "not_submitted"
        )
    return CheckRunOut(
        **{c.name: getattr(run, c.name) for c in CheckRun.__table__.columns},
        account_email=run.account.email if run.account else None,
        screenshot_ids=[s.id for s in shots],
        screenshots=[
            RunScreenshotOut(id=s.id, event_type=s.event_type, note=s.note)
            for s in shots
        ],
        appeal_submitted=submitted,
        appeal_skip_reason=skip_reason,
        takeover_id=takeover_id,
    )


@router.get("/appeals", response_model=list[AppealEventOut])
def list_appeals(
    account_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[AppealEventOut]:
    query = db.query(AppealEvent).options(joinedload(AppealEvent.account))
    if account_id is not None:
        query = query.filter(AppealEvent.account_id == account_id)
    rows = query.order_by(AppealEvent.requested_at.desc()).limit(limit).all()
    return [
        AppealEventOut(
            **{c.name: getattr(a, c.name) for c in AppealEvent.__table__.columns},
            account_email=a.account.email if a.account else None,
        )
        for a in rows
    ]


@router.post("/runs/clear")
def clear_runs(payload: RunClearRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    query = db.query(CheckRun)
    if payload.account_id is not None:
        query = query.filter(CheckRun.account_id == payload.account_id)
    if not payload.include_active:
        query = query.filter(~CheckRun.status.in_(ACTIVE_RUN_STATUSES))
    rows = query.order_by(CheckRun.started_at.desc(), CheckRun.id.desc()).all()
    doomed = rows[payload.keep_latest :] if payload.keep_latest else rows
    for row in doomed:
        db.delete(row)
    db.commit()
    return {"deleted": len(doomed)}


@router.delete("/runs/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    row = db.get(CheckRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    if row.status in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="Run is still in progress and cannot be deleted")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": run_id}


@router.post("/appeals/clear")
def clear_appeals(payload: AppealClearRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    query = db.query(AppealEvent)
    if payload.account_id is not None:
        query = query.filter(AppealEvent.account_id == payload.account_id)
    rows = query.order_by(AppealEvent.requested_at.desc(), AppealEvent.id.desc()).all()
    doomed = rows[payload.keep_latest :] if payload.keep_latest else rows
    for row in doomed:
        db.delete(row)
    db.commit()
    return {"deleted": len(doomed)}


@router.delete("/appeals/{appeal_id}")
def delete_appeal(appeal_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    row = db.get(AppealEvent, appeal_id)
    if not row:
        raise HTTPException(status_code=404, detail="Appeal event not found")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": appeal_id}
