from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import AppealEvent, ManualTakeoverSession, ScreenshotEvidence
from app.schemas import ScreenshotOut

router = APIRouter(prefix="/api/screenshots", tags=["screenshots"])


class ScreenshotClearRequest(BaseModel):
    account_id: int | None = None
    keep_latest: int = Field(default=0, ge=0, le=200)


def _serialize(row: ScreenshotEvidence) -> ScreenshotOut:
    return ScreenshotOut(
        **{c.name: getattr(row, c.name) for c in ScreenshotEvidence.__table__.columns},
        account_email=row.account.email if row.account else None,
        url=f"/api/screenshots/{row.id}/image",
    )


def _resolve_inside_screenshots_dir(file_path: str) -> Path | None:
    """Return the resolved path only when it stays inside the screenshots root."""
    allowed_root = Path(get_settings().screenshots_dir).resolve()
    try:
        target = Path(file_path).resolve()
        target.relative_to(allowed_root)
    except (OSError, ValueError):
        return None
    return target


def _remove_screenshot_file(row: ScreenshotEvidence) -> bool:
    target = _resolve_inside_screenshots_dir(row.file_path)
    if target is None or not target.is_file():
        return False
    try:
        target.unlink()
        return True
    except OSError:
        return False


def _detach_screenshot_references(db: Session, screenshot_ids: list[int]) -> None:
    if not screenshot_ids:
        return
    db.query(AppealEvent).filter(AppealEvent.screenshot_id.in_(screenshot_ids)).update(
        {AppealEvent.screenshot_id: None}, synchronize_session=False
    )
    db.query(ManualTakeoverSession).filter(
        ManualTakeoverSession.screenshot_id.in_(screenshot_ids)
    ).update({ManualTakeoverSession.screenshot_id: None}, synchronize_session=False)


def _delete_screenshot_rows(db: Session, rows: list[ScreenshotEvidence]) -> tuple[int, int]:
    ids = [r.id for r in rows]
    _detach_screenshot_references(db, ids)
    files_removed = sum(1 for r in rows if _remove_screenshot_file(r))
    for r in rows:
        db.delete(r)
    db.commit()
    return len(rows), files_removed


@router.get("", response_model=list[ScreenshotOut])
def list_screenshots(
    account_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ScreenshotOut]:
    query = db.query(ScreenshotEvidence).options(joinedload(ScreenshotEvidence.account))
    if account_id is not None:
        query = query.filter(ScreenshotEvidence.account_id == account_id)
    rows = query.order_by(ScreenshotEvidence.created_at.desc()).limit(limit).all()
    return [_serialize(s) for s in rows]


@router.post("/clear")
def clear_screenshots(payload: ScreenshotClearRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    query = db.query(ScreenshotEvidence)
    if payload.account_id is not None:
        query = query.filter(ScreenshotEvidence.account_id == payload.account_id)
    rows = query.order_by(ScreenshotEvidence.created_at.desc(), ScreenshotEvidence.id.desc()).all()
    doomed = rows[payload.keep_latest :] if payload.keep_latest else rows
    deleted, files_removed = _delete_screenshot_rows(db, doomed)
    return {"deleted": deleted, "files_removed": files_removed}


@router.get("/{screenshot_id}/image")
def get_screenshot_image(screenshot_id: int, db: Session = Depends(get_db)) -> FileResponse:
    row = db.get(ScreenshotEvidence, screenshot_id)
    if not row:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    target = _resolve_inside_screenshots_dir(row.file_path)
    if target is None or not target.is_file():
        raise HTTPException(status_code=404, detail="Screenshot file missing on disk")
    return FileResponse(path=str(target), media_type="image/png", filename=row.file_name)


@router.delete("/{screenshot_id}")
def delete_screenshot(screenshot_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    row = db.get(ScreenshotEvidence, screenshot_id)
    if not row:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    deleted, files_removed = _delete_screenshot_rows(db, [row])
    return {"deleted": deleted, "id": screenshot_id, "files_removed": files_removed}
