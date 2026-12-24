from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.crypto import (
    generate_totp_code,
    get_vault,
    mask_secret,
    validate_totp_secret,
)
from app.database import get_db
from app.models import (
    Account,
    AppealEvent,
    CheckRun,
    ManualTakeoverSession,
    ScreenshotEvidence,
    TakeoverStatus,
)
from app.schemas import (
    AccountBatchImportRequest,
    AccountBatchImportResult,
    AccountCreate,
    AccountListResponse,
    AccountOut,
    AccountUpdate,
    AppealEventOut,
    CheckRunOut,
    ScreenshotOut,
    TotpPreviewRequest,
    TotpPreviewResponse,
)
from app.services.import_service import import_accounts_batch
from app.services.proxy_service import parse_proxy_url
from app.services.settings_service import (
    compute_display_status,
    get_runtime_settings,
    resolve_account_policy,
)

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


def serialize_account(db: Session, acc: Account, runtime_cfg: dict[str, Any]) -> AccountOut:
    policy = resolve_account_policy(acc, runtime_cfg)
    latest_shot = (
        db.query(ScreenshotEvidence.id)
        .filter(ScreenshotEvidence.account_id == acc.id)
        .order_by(ScreenshotEvidence.created_at.desc())
        .first()
    )
    active_takeover = (
        db.query(ManualTakeoverSession.id)
        .filter(
            ManualTakeoverSession.account_id == acc.id,
            ManualTakeoverSession.status.in_([TakeoverStatus.WAITING.value, TakeoverStatus.IN_PROGRESS.value]),
        )
        .order_by(ManualTakeoverSession.created_at.desc())
        .first()
    )
    proxy_label = None
    if acc.custom_proxy_masked:
        proxy_label = f"自定义: {acc.custom_proxy_masked}"
    elif acc.proxy:
        proxy_label = f"{acc.proxy.name} ({acc.proxy.proxy_url_masked})"
    else:
        proxy_label = "服务器出口 (直连/全局默认)"

    return AccountOut(
        id=acc.id,
        email=acc.email,
        has_totp_secret=acc.has_totp_secret,
        totp_secret_masked=acc.totp_secret_masked,
        session_valid=acc.session_valid,
        session_updated_at=acc.session_updated_at,
        official_state=acc.official_state,
        appeal_state=acc.appeal_state,
        display_status=compute_display_status(acc.official_state, acc.appeal_state, acc.task_status),
        task_status=acc.task_status,
        enabled=acc.enabled,
        group_id=acc.group_id,
        group_name=acc.group.name if acc.group else None,
        proxy_id=acc.proxy_id,
        proxy_label=proxy_label,
        custom_proxy_masked=acc.custom_proxy_masked,
        last_egress_ip=acc.last_egress_ip,
        effective_recheck_interval_hours=policy["recheck_interval_hours"],
        effective_appeal_cooldown_hours=policy["appeal_cooldown_hours"],
        effective_screenshot_policy=policy["screenshot_policy"],
        effective_appeal_mode=policy["appeal_mode"],
        effective_auto_appeal=policy["auto_appeal"],
        recheck_interval_hours=acc.recheck_interval_hours,
        appeal_cooldown_hours=acc.appeal_cooldown_hours,
        screenshot_policy=acc.screenshot_policy,
        appeal_mode=acc.appeal_mode,
        auto_appeal=acc.auto_appeal,
        last_checked_at=acc.last_checked_at,
        next_check_at=acc.next_check_at,
        last_appeal_at=acc.last_appeal_at,
        next_appeal_eligible_at=acc.next_appeal_eligible_at,
        appeal_count=acc.appeal_count,
        consecutive_errors=acc.consecutive_errors,
        last_error_code=acc.last_error_code,
        last_error_message=acc.last_error_message,
        notes=acc.notes,
        latest_screenshot_id=latest_shot[0] if latest_shot else None,
        active_takeover_id=active_takeover[0] if active_takeover else None,
        created_at=acc.created_at,
        updated_at=acc.updated_at,
    )


@router.get("", response_model=AccountListResponse)
def list_accounts(
    q: str | None = Query(default=None),
    official_state: str | None = Query(default=None),
    appeal_state: str | None = Query(default=None),
    task_status: str | None = Query(default=None),
    group_id: int | None = Query(default=None),
    has_totp: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> AccountListResponse:
    query = db.query(Account).options(joinedload(Account.group), joinedload(Account.proxy))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(Account.email.ilike(like), Account.notes.ilike(like)))
    if official_state:
        query = query.filter(Account.official_state == official_state)
    if appeal_state:
        query = query.filter(Account.appeal_state == appeal_state)
    if task_status:
        query = query.filter(Account.task_status == task_status)
    if group_id is not None:
        query = query.filter(Account.group_id == group_id)
    if has_totp is not None:
        query = query.filter(Account.has_totp_secret.is_(has_totp))

    total = query.count()
    rows = (
        query.order_by(Account.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    runtime_cfg = get_runtime_settings(db)
    return AccountListResponse(
        items=[serialize_account(db, row, runtime_cfg) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=AccountOut)
def create_account(payload: AccountCreate, db: Session = Depends(get_db)) -> AccountOut:
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email format")
    if db.query(Account).filter(Account.email == email).first():
        raise HTTPException(status_code=409, detail="Account email already exists")

    vault = get_vault()
    totp_clean = None
    if payload.totp_secret:
        ok, norm_or_err = validate_totp_secret(payload.totp_secret)
        if not ok:
            raise HTTPException(status_code=400, detail=norm_or_err)
        totp_clean = norm_or_err

    custom_proxy_enc = None
    custom_proxy_masked = None
    if payload.custom_proxy_url:
        try:
            pinfo = parse_proxy_url(payload.custom_proxy_url)
            custom_proxy_enc = vault.encrypt(pinfo["normalized"])
            custom_proxy_masked = pinfo["masked"]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    acc = Account(
        email=email,
        password_encrypted=vault.encrypt(payload.password) or "",
        totp_secret_encrypted=vault.encrypt(totp_clean) if totp_clean else None,
        has_totp_secret=bool(totp_clean),
        totp_secret_masked=mask_secret(totp_clean) if totp_clean else None,
        group_id=payload.group_id,
        proxy_id=payload.proxy_id,
        custom_proxy_encrypted=custom_proxy_enc,
        custom_proxy_masked=custom_proxy_masked,
        recheck_interval_hours=payload.recheck_interval_hours,
        appeal_cooldown_hours=payload.appeal_cooldown_hours,
        screenshot_policy=payload.screenshot_policy,
        appeal_mode=payload.appeal_mode,
        auto_appeal=payload.auto_appeal,
        notes=payload.notes,
    )
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return serialize_account(db, acc, get_runtime_settings(db))


@router.post("/batch-import", response_model=AccountBatchImportResult)
def batch_import_accounts(payload: AccountBatchImportRequest, db: Session = Depends(get_db)) -> AccountBatchImportResult:
    res = import_accounts_batch(
        db=db,
        raw_text=payload.raw_text,
        delimiter=payload.delimiter,
        group_id=payload.group_id,
        auto_assign_proxy=payload.auto_assign_proxy,
        overwrite_existing=payload.overwrite_existing,
        recheck_interval_hours=payload.recheck_interval_hours,
    )
    return AccountBatchImportResult(**res)


@router.get("/export")
def export_accounts(
    official_state: str | None = Query(default=None),
    appeal_state: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    query = db.query(Account).options(joinedload(Account.group), joinedload(Account.proxy))
    if official_state:
        query = query.filter(Account.official_state == official_state)
    if appeal_state:
        query = query.filter(Account.appeal_state == appeal_state)
    rows = query.order_by(Account.id.asc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "email",
            "official_state",
            "appeal_state",
            "has_totp_secret",
            "session_valid",
            "group",
            "proxy",
            "last_egress_ip",
            "appeal_count",
            "last_checked_at",
            "next_check_at",
            "last_appeal_at",
            "last_error_code",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.id,
                r.email,
                r.official_state,
                r.appeal_state,
                r.has_totp_secret,
                r.session_valid,
                r.group.name if r.group else "",
                r.custom_proxy_masked or (r.proxy.proxy_url_masked if r.proxy else "direct"),
                r.last_egress_ip or "",
                r.appeal_count,
                r.last_checked_at.isoformat() if r.last_checked_at else "",
                r.next_check_at.isoformat() if r.next_check_at else "",
                r.last_appeal_at.isoformat() if r.last_appeal_at else "",
                r.last_error_code or "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="antigravity_accounts.csv"'},
    )


@router.post("/totp-preview", response_model=TotpPreviewResponse)
def preview_totp_code(payload: TotpPreviewRequest) -> TotpPreviewResponse:
    ok, norm_or_err = validate_totp_secret(payload.secret)
    if not ok or not norm_or_err:
        raise HTTPException(status_code=400, detail=norm_or_err or "Invalid TOTP secret")
    info = generate_totp_code(norm_or_err)
    return TotpPreviewResponse(
        code=info["code"],
        remaining_seconds=info["remaining_seconds"],
        interval=info["interval"],
        normalized_secret=norm_or_err,
    )


@router.get("/{account_id}")
def get_account_detail(account_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    acc = (
        db.query(Account)
        .options(joinedload(Account.group), joinedload(Account.proxy))
        .filter(Account.id == account_id)
        .first()
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    runtime_cfg = get_runtime_settings(db)
    runs = (
        db.query(CheckRun)
        .filter(CheckRun.account_id == account_id)
        .order_by(CheckRun.started_at.desc())
        .limit(20)
        .all()
    )
    appeals = (
        db.query(AppealEvent)
        .filter(AppealEvent.account_id == account_id)
        .order_by(AppealEvent.requested_at.desc())
        .limit(20)
        .all()
    )
    shots = (
        db.query(ScreenshotEvidence)
        .filter(ScreenshotEvidence.account_id == account_id)
        .order_by(ScreenshotEvidence.created_at.desc())
        .limit(30)
        .all()
    )
    return {
        "account": serialize_account(db, acc, runtime_cfg).model_dump(),
        "runs": [
            CheckRunOut(
                **{c.name: getattr(r, c.name) for c in CheckRun.__table__.columns},
                account_email=acc.email,
                screenshot_ids=[s.id for s in r.screenshots],
            ).model_dump()
            for r in runs
        ],
        "appeals": [
            AppealEventOut(
                **{c.name: getattr(a, c.name) for c in AppealEvent.__table__.columns},
                account_email=acc.email,
            ).model_dump()
            for a in appeals
        ],
        "screenshots": [
            ScreenshotOut(
                **{c.name: getattr(s, c.name) for c in ScreenshotEvidence.__table__.columns},
                account_email=acc.email,
                url=f"/api/screenshots/{s.id}/image",
            ).model_dump()
            for s in shots
        ],
    }


@router.get("/{account_id}/totp", response_model=TotpPreviewResponse)
def get_account_totp(account_id: int, db: Session = Depends(get_db)) -> TotpPreviewResponse:
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    if not acc.totp_secret_encrypted:
        raise HTTPException(status_code=404, detail="Account has no TOTP secret configured")
    secret = get_vault().decrypt(acc.totp_secret_encrypted)
    if not secret:
        raise HTTPException(status_code=500, detail="Unable to decrypt TOTP secret")
    info = generate_totp_code(secret)
    return TotpPreviewResponse(
        code=info["code"],
        remaining_seconds=info["remaining_seconds"],
        interval=info["interval"],
        normalized_secret=mask_secret(secret) or "***",
    )


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: int, payload: AccountUpdate, db: Session = Depends(get_db)) -> AccountOut:
    acc = (
        db.query(Account)
        .options(joinedload(Account.group), joinedload(Account.proxy))
        .filter(Account.id == account_id)
        .first()
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    vault = get_vault()
    if payload.password:
        acc.password_encrypted = vault.encrypt(payload.password) or ""
        acc.session_valid = False
    if payload.clear_totp_secret:
        acc.totp_secret_encrypted = None
        acc.has_totp_secret = False
        acc.totp_secret_masked = None
    elif payload.totp_secret is not None and payload.totp_secret.strip() != "":
        ok, norm_or_err = validate_totp_secret(payload.totp_secret)
        if not ok or not norm_or_err:
            raise HTTPException(status_code=400, detail=norm_or_err or "Invalid TOTP secret")
        acc.totp_secret_encrypted = vault.encrypt(norm_or_err)
        acc.has_totp_secret = True
        acc.totp_secret_masked = mask_secret(norm_or_err)

    if payload.clear_group:
        acc.group_id = None
    elif payload.group_id is not None:
        acc.group_id = payload.group_id

    if payload.clear_proxy:
        acc.proxy_id = None
    elif payload.proxy_id is not None:
        acc.proxy_id = payload.proxy_id

    if payload.clear_custom_proxy:
        acc.custom_proxy_encrypted = None
        acc.custom_proxy_masked = None
    elif payload.custom_proxy_url is not None and payload.custom_proxy_url.strip() != "":
        try:
            pinfo = parse_proxy_url(payload.custom_proxy_url)
            acc.custom_proxy_encrypted = vault.encrypt(pinfo["normalized"])
            acc.custom_proxy_masked = pinfo["masked"]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if payload.recheck_interval_hours is not None:
        acc.recheck_interval_hours = payload.recheck_interval_hours
    if payload.appeal_cooldown_hours is not None:
        acc.appeal_cooldown_hours = payload.appeal_cooldown_hours
    if payload.screenshot_policy is not None:
        acc.screenshot_policy = payload.screenshot_policy or None
    if payload.appeal_mode is not None:
        acc.appeal_mode = payload.appeal_mode or None
    if payload.auto_appeal is not None:
        acc.auto_appeal = payload.auto_appeal
    if payload.enabled is not None:
        acc.enabled = payload.enabled
    if payload.notes is not None:
        acc.notes = payload.notes

    db.commit()
    db.refresh(acc)
    return serialize_account(db, acc, get_runtime_settings(db))


@router.delete("/{account_id}")
def delete_account(account_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    db.delete(acc)
    db.commit()
    return {"deleted": True, "id": account_id}
