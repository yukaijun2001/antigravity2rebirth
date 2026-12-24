from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import ManualTakeoverSession, TakeoverStatus, utcnow
from app.schemas import TakeoverOut
from app.services.novnc_manager import get_novnc_manager

router = APIRouter(prefix="/api/takeovers", tags=["takeovers"])

ACTIVE_STATUSES = (TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value)


class TakeoverClearRequest(BaseModel):
    account_id: int | None = None


def _serialize(row: ManualTakeoverSession) -> TakeoverOut:
    return TakeoverOut(
        **{c.name: getattr(row, c.name) for c in ManualTakeoverSession.__table__.columns},
        account_email=row.account.email if row.account else None,
    )


@router.get("", response_model=list[TakeoverOut])
def list_takeovers(
    active_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[TakeoverOut]:
    query = db.query(ManualTakeoverSession).options(joinedload(ManualTakeoverSession.account))
    if active_only:
        query = query.filter(
            ManualTakeoverSession.status.in_([TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value])
        )
    rows = query.order_by(ManualTakeoverSession.created_at.desc()).limit(limit).all()
    return [_serialize(r) for r in rows]


@router.post("/clear")
def clear_takeovers(payload: TakeoverClearRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    query = db.query(ManualTakeoverSession).filter(~ManualTakeoverSession.status.in_(ACTIVE_STATUSES))
    if payload.account_id is not None:
        query = query.filter(ManualTakeoverSession.account_id == payload.account_id)
    rows = query.all()
    for row in rows:
        db.delete(row)
    db.commit()
    return {"deleted": len(rows)}


@router.post("/{takeover_id}/resume")
def resume_takeover(takeover_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    row = db.get(ManualTakeoverSession, takeover_id)
    if not row:
        raise HTTPException(status_code=404, detail="Takeover session not found")
    ok = get_novnc_manager().resolve_takeover(takeover_id, "resume")
    if not ok:
        row.status = TakeoverStatus.EXPIRED.value
        row.resolved_at = utcnow()
        db.commit()
        raise HTTPException(status_code=409, detail="Takeover session is no longer active in worker memory")
    return {"resumed": True}


@router.post("/{takeover_id}/cancel")
def cancel_takeover(takeover_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    row = db.get(ManualTakeoverSession, takeover_id)
    if not row:
        raise HTTPException(status_code=404, detail="Takeover session not found")
    ok = get_novnc_manager().resolve_takeover(takeover_id, "cancel")
    if not ok:
        row.status = TakeoverStatus.CANCELLED.value
        row.resolved_at = utcnow()
        db.commit()
    return {"cancelled": True}


@router.delete("/{takeover_id}")
def delete_takeover(takeover_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    row = db.get(ManualTakeoverSession, takeover_id)
    if not row:
        raise HTTPException(status_code=404, detail="Takeover session not found")
    if row.status in ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="Takeover session is still active; cancel it before deleting")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": takeover_id}
