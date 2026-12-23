from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, AccountGroup
from app.schemas import AccountGroupCreate, AccountGroupOut, AccountGroupUpdate

router = APIRouter(prefix="/api/groups", tags=["groups"])


def _serialize_group(db: Session, grp: AccountGroup) -> AccountGroupOut:
    count = db.query(Account).filter(Account.group_id == grp.id).count()
    return AccountGroupOut(
        id=grp.id,
        name=grp.name,
        description=grp.description,
        recheck_interval_hours=grp.recheck_interval_hours,
        appeal_cooldown_hours=grp.appeal_cooldown_hours,
        screenshot_policy=grp.screenshot_policy,
        appeal_mode=grp.appeal_mode,
        auto_appeal=grp.auto_appeal,
        account_count=count,
        created_at=grp.created_at,
    )


@router.get("", response_model=list[AccountGroupOut])
def list_groups(db: Session = Depends(get_db)) -> list[AccountGroupOut]:
    groups = db.query(AccountGroup).order_by(AccountGroup.id.asc()).all()
    return [_serialize_group(db, g) for g in groups]


@router.post("", response_model=AccountGroupOut)
def create_group(payload: AccountGroupCreate, db: Session = Depends(get_db)) -> AccountGroupOut:
    if db.query(AccountGroup).filter(AccountGroup.name == payload.name.strip()).first():
        raise HTTPException(status_code=409, detail="Group name already exists")
    grp = AccountGroup(
        name=payload.name.strip(),
        description=payload.description,
        recheck_interval_hours=payload.recheck_interval_hours,
        appeal_cooldown_hours=payload.appeal_cooldown_hours,
        screenshot_policy=payload.screenshot_policy,
        appeal_mode=payload.appeal_mode,
        auto_appeal=payload.auto_appeal,
    )
    db.add(grp)
    db.commit()
    db.refresh(grp)
    return _serialize_group(db, grp)


@router.patch("/{group_id}", response_model=AccountGroupOut)
def update_group(group_id: int, payload: AccountGroupUpdate, db: Session = Depends(get_db)) -> AccountGroupOut:
    grp = db.get(AccountGroup, group_id)
    if not grp:
        raise HTTPException(status_code=404, detail="Group not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(grp, field, value)
    db.commit()
    db.refresh(grp)
    return _serialize_group(db, grp)


@router.delete("/{group_id}")
def delete_group(group_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    grp = db.get(AccountGroup, group_id)
    if not grp:
        raise HTTPException(status_code=404, detail="Group not found")
    db.delete(grp)
    db.commit()
    return {"deleted": True}
