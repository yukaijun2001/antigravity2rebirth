from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import (
    accounts,
    auth as auth_api,
    groups,
    proxies,
    resources,
    screenshots,
    settings as settings_api,
    takeovers,
    tasks,
)
from app.config import get_settings
from app.database import get_session_factory, init_db
from app.services.headed_browser import detect_chrome_executable
from app.services.auth_service import (
    authenticated_admin_from_request,
    verify_internal_api_token,
)
from app.services.orchestrator import get_orchestrator
from app.services import resource_service
from app.services.settings_service import get_runtime_settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = get_session_factory()()
    try:
        resource_service.ensure_resource_files(get_runtime_settings(db))
    finally:
        db.close()
    orchestrator = get_orchestrator()
    orchestrator.start_scheduler()
    try:
        yield
    finally:
        orchestrator.stop_scheduler()


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title=cfg.app_name,
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def require_console_auth(request, call_next):
        path = request.url.path
        public_api = (
            request.method == "OPTIONS"
            or not path.startswith("/api/")
            or path == "/api/health"
            or path.startswith("/api/auth/")
        )
        if cfg.auth_required and not public_api:
            if not verify_internal_api_token(request.headers.get("x-internal-token")):
                if authenticated_admin_from_request(request) is None:
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "请先登录管理控制台"},
                    )
        return await call_next(request)

    app.include_router(auth_api.router)
    app.include_router(settings_api.router)
    app.include_router(accounts.router)
    app.include_router(groups.router)
    app.include_router(proxies.router)
    app.include_router(tasks.router)
    app.include_router(takeovers.router)
    app.include_router(screenshots.router)
    app.include_router(resources.router)

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "chrome_detected": bool(detect_chrome_executable()),
            "chrome_path": detect_chrome_executable(),
        }

    # Serve built React frontend if present (useful for single-container / production preview)
    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            candidate = frontend_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(frontend_dist / "index.html"))

    return app


app = create_app()
