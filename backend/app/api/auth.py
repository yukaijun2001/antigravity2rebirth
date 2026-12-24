from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AdminUser
from app.services.auth_service import (
    SESSION_COOKIE,
    AdminAlreadyExistsError,
    AuthRateLimitError,
    admin_exists,
    check_login_rate_limit,
    clear_login_failures,
    create_admin,
    create_session_token,
    get_admin,
    record_login_failure,
    session_admin_from_request,
    validate_new_admin_credentials,
    verify_admin_credentials,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginPayload(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=512)
    remember: bool = True


class SetupPayload(LoginPayload):
    pass


class AuthStatusResponse(BaseModel):
    required: bool
    setup_required: bool
    authenticated: bool
    username: str | None = None


def _status_for(
    db: Session,
    request: Request,
    *,
    username_override: str | None = None,
    force_logged_out: bool = False,
) -> AuthStatusResponse:
    settings = get_settings()
    admin = get_admin(db)
    setup_required = admin is None
    session_admin = None if force_logged_out else session_admin_from_request(request, db)
    authenticated = username_override is not None or session_admin is not None or (
        not settings.auth_required and admin is not None
    )
    username = username_override
    if username is None and authenticated:
        username = (session_admin or admin).username if (session_admin or admin) else None
    return AuthStatusResponse(
        required=settings.auth_required,
        setup_required=setup_required,
        authenticated=authenticated,
        username=username,
    )


def _set_session_cookie(
    response: Response,
    admin: AdminUser,
    *,
    remember: bool,
) -> None:
    settings = get_settings()
    token, ttl_seconds = create_session_token(
        admin.id,
        admin.username,
        remember=remember,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=ttl_seconds if remember else None,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/me", response_model=AuthStatusResponse)
def auth_me(request: Request, db: Session = Depends(get_db)) -> AuthStatusResponse:
    return _status_for(db, request)


@router.post("/setup", response_model=AuthStatusResponse)
def auth_setup(
    payload: SetupPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthStatusResponse:
    if admin_exists(db):
        raise HTTPException(status_code=409, detail="管理员已初始化，请直接登录")

    validation_error = validate_new_admin_credentials(
        payload.username,
        payload.password,
    )
    if validation_error:
        raise HTTPException(status_code=422, detail=validation_error)

    try:
        admin = create_admin(db, payload.username, payload.password)
    except AdminAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _set_session_cookie(response, admin, remember=payload.remember)
    return _status_for(db, request, username_override=admin.username)


@router.post("/login", response_model=AuthStatusResponse)
def auth_login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthStatusResponse:
    if not admin_exists(db):
        raise HTTPException(status_code=409, detail="请先完成管理员账号初始化")

    try:
        check_login_rate_limit(request)
    except AuthRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    valid, admin, error = verify_admin_credentials(
        db,
        payload.username,
        payload.password,
    )
    if not valid or admin is None:
        record_login_failure(request)
        raise HTTPException(status_code=401, detail=error or "账号或密码错误")

    clear_login_failures(request)
    _set_session_cookie(response, admin, remember=payload.remember)
    return _status_for(db, request, username_override=admin.username)


@router.post("/logout", response_model=AuthStatusResponse)
def auth_logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthStatusResponse:
    settings = get_settings()
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return _status_for(db, request, username_override=None, force_logged_out=True)
