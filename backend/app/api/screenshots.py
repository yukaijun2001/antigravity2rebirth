from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import ScreenshotEvidence
from app.schemas import ScreenshotOut

router = APIRouter(prefix="/api/screenshots", tags=["screenshots"])


@router.get("", response_model=list[ScreenshotOut])
def list_screenshots(
    account_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ScreenshotOut]:
    query = db.query(ScreenshotEvidence)
    if account_id is not None:
        query = query.filter(ScreenshotEvidence.account_id == account_id)
    rows = query.order_by(ScreenshotEvidence.created_at.desc()).limit(limit).all()
    return [
        ScreenshotOut(
            **{c.name: getattr(s, c.name) for c in ScreenshotEvidence.__table__.columns},
            url=f"/api/screenshots/{s.id}/image",
        )
        for s in rows
    ]


@router.get("/{screenshot_id}/image")
def get_screenshot_image(screenshot_id: int, db: Session = Depends(get_db)) -> FileResponse:
    row = db.get(ScreenshotEvidence, screenshot_id)
    if not row:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    target = Path(row.file_path).resolve()
    allowed_root = Path(get_settings().screenshots_dir).resolve()
    if not str(target).startswith(str(allowed_root)) or not target.exists():
        raise HTTPException(status_code=404, detail="Screenshot file missing on disk")
    return FileResponse(path=str(target), media_type="image/png", filename=row.file_name)
