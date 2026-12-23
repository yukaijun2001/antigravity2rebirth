from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import accounts, groups, proxies, screenshots, settings as settings_api, takeovers, tasks
from app.config import get_settings
from app.database import init_db
from app.services.headed_browser import detect_chrome_executable
from app.services.orchestrator import get_orchestrator


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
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

    app.include_router(settings_api.router)
    app.include_router(accounts.router)
    app.include_router(groups.router)
    app.include_router(proxies.router)
    app.include_router(tasks.router)
    app.include_router(takeovers.router)
    app.include_router(screenshots.router)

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
