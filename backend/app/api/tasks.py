from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import AppealEvent, CheckRun
from app.schemas import AppealEventOut, CheckRunOut, TaskTriggerRequest
from app.services.orchestrator import get_orchestrator

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.post("/trigger")
def trigger_tasks(payload: TaskTriggerRequest) -> dict[str, Any]:
    if payload.action not in ("check", "check_and_appeal", "appeal_only", "login_only"):
        raise HTTPException(status_code=400, detail=f"Unsupported action: {payload.action}")
    queued = get_orchestrator().enqueue_accounts(
        account_ids=payload.account_ids,
        action=payload.action,
        trigger="manual" if len(payload.account_ids) == 1 else "batch",
        force_appeal=payload.force_appeal,
        force_browser_login=payload.force_browser_login,
    )
    return {"queued_count": len(queued), "queued_account_ids": queued}


@router.post("/scheduler/run-now")
def trigger_scheduler_now() -> dict[str, Any]:
    dispatched = get_orchestrator().dispatch_due_accounts()
    return {"dispatched_count": len(dispatched), "account_ids": dispatched}


@router.get("/runs", response_model=list[CheckRunOut])
def list_runs(
    account_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[CheckRunOut]:
    query = db.query(CheckRun).options(joinedload(CheckRun.account), joinedload(CheckRun.screenshots))
    if account_id is not None:
        query = query.filter(CheckRun.account_id == account_id)
    if status:
        query = query.filter(CheckRun.status == status)
    rows = query.order_by(CheckRun.started_at.desc()).limit(limit).all()
    return [
        CheckRunOut(
            **{c.name: getattr(r, c.name) for c in CheckRun.__table__.columns},
            account_email=r.account.email if r.account else None,
            screenshot_ids=[s.id for s in r.screenshots],
        )
        for r in rows
    ]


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
