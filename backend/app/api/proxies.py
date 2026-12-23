from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.crypto import get_vault
from app.database import get_db
from app.models import Account, ProxyEndpoint
from app.schemas import ProxyBulkImport, ProxyCreate, ProxyOut
from app.services.proxy_service import (
    assign_least_loaded_proxy,
    parse_proxy_url,
    probe_and_update_proxy,
)

router = APIRouter(prefix="/api/proxies", tags=["proxies"])


def _serialize_proxy(db: Session, p: ProxyEndpoint) -> ProxyOut:
    bound = db.query(Account).filter(Account.proxy_id == p.id).count()
    return ProxyOut(
        id=p.id,
        name=p.name,
        proxy_url_masked=p.proxy_url_masked,
        protocol=p.protocol,
        host=p.host,
        port=p.port,
        region=p.region,
        max_accounts=p.max_accounts,
        bound_accounts=bound,
        enabled=p.enabled,
        status=p.status,
        last_egress_ip=p.last_egress_ip,
        last_latency_ms=p.last_latency_ms,
        last_checked_at=p.last_checked_at,
        last_error=p.last_error,
        created_at=p.created_at,
    )


@router.get("", response_model=list[ProxyOut])
def list_proxies(db: Session = Depends(get_db)) -> list[ProxyOut]:
    rows = db.query(ProxyEndpoint).order_by(ProxyEndpoint.id.desc()).all()
    return [_serialize_proxy(db, p) for p in rows]


@router.post("", response_model=ProxyOut)
def create_proxy(payload: ProxyCreate, db: Session = Depends(get_db)) -> ProxyOut:
    try:
        info = parse_proxy_url(payload.proxy_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    vault = get_vault()
    name = (payload.name or f"{info['host']}:{info['port']}").strip()
    proxy = ProxyEndpoint(
        name=name,
        proxy_url_encrypted=vault.encrypt(info["normalized"]) or "",
        proxy_url_masked=info["masked"],
        protocol=info["protocol"],
        host=info["host"],
        port=info["port"],
        region=payload.region,
        max_accounts=payload.max_accounts,
        enabled=payload.enabled,
    )
    db.add(proxy)
    db.commit()
    db.refresh(proxy)
    return _serialize_proxy(db, proxy)


@router.post("/bulk-import")
def bulk_import_proxies(payload: ProxyBulkImport, db: Session = Depends(get_db)) -> dict[str, Any]:
    vault = get_vault()
    lines = [ln.strip() for ln in payload.raw_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    created = 0
    errors: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        try:
            info = parse_proxy_url(line)
            name = f"{info['host']}:{info['port']}-{idx}"
            proxy = ProxyEndpoint(
                name=name,
                proxy_url_encrypted=vault.encrypt(info["normalized"]) or "",
                proxy_url_masked=info["masked"],
                protocol=info["protocol"],
                host=info["host"],
                port=info["port"],
                region=payload.default_region,
                max_accounts=payload.default_max_accounts,
                enabled=True,
            )
            db.add(proxy)
            db.flush()
            created += 1
        except Exception as exc:
            errors.append({"line": idx, "raw": line[:80], "error": str(exc)})
    db.commit()
    return {"created": created, "errors": errors}


@router.post("/{proxy_id}/probe", response_model=ProxyOut)
def probe_proxy(proxy_id: int, db: Session = Depends(get_db)) -> ProxyOut:
    proxy = db.get(ProxyEndpoint, proxy_id)
    if not proxy:
        raise HTTPException(status_code=404, detail="Proxy not found")
    probe_and_update_proxy(db, proxy)
    return _serialize_proxy(db, proxy)


@router.post("/auto-assign")
def auto_assign_sticky_proxies(db: Session = Depends(get_db)) -> dict[str, int]:
    unassigned = (
        db.query(Account)
        .filter(Account.proxy_id.is_(None), Account.custom_proxy_encrypted.is_(None))
        .order_by(Account.id.asc())
        .all()
    )
    assigned = 0
    for acc in unassigned:
        candidate = assign_least_loaded_proxy(db)
        if candidate is None:
            break
        acc.proxy_id = candidate.id
        db.flush()
        assigned += 1
    db.commit()
    return {"assigned": assigned, "remaining_unassigned": max(0, len(unassigned) - assigned)}


@router.delete("/{proxy_id}")
def delete_proxy(proxy_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    proxy = db.get(ProxyEndpoint, proxy_id)
    if not proxy:
        raise HTTPException(status_code=404, detail="Proxy not found")
    db.delete(proxy)
    db.commit()
    return {"deleted": True}
