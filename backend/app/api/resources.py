from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    ResourceActivityOut,
    ResourceReconcileResponse,
    ResourceStatusOut,
)
from app.services import resource_service
from app.services.settings_service import get_runtime_settings

router = APIRouter(prefix="/api/resources", tags=["resources"])


@router.get("/status", response_model=ResourceStatusOut)
def get_resource_status(db: Session = Depends(get_db)) -> ResourceStatusOut:
    runtime_cfg = get_runtime_settings(db)
    return resource_service.load_resource_status(runtime_cfg)


@router.post("/reconcile", response_model=ResourceReconcileResponse)
def request_resource_reconcile(db: Session = Depends(get_db)) -> ResourceReconcileResponse:
    runtime_cfg = get_runtime_settings(db)
    # Keep the policy file fresh before poking the host agent.
    resource_service.write_resource_policy(runtime_cfg)
    resource_service.write_reconcile_trigger("manual", runtime=runtime_cfg)
    return ResourceReconcileResponse(
        requested=True,
        message="已请求宿主机资源代理立即巡检",
    )


@router.get("/activity", response_model=ResourceActivityOut)
def get_resource_activity(db: Session = Depends(get_db)) -> ResourceActivityOut:
    return resource_service.compute_resource_activity(db)
