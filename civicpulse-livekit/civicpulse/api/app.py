from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from civicpulse.api.routes import router as complaints_router
from civicpulse.config import Settings
from civicpulse.container import CivicPulseContainer, build_container

ADMIN_DIR = Path(__file__).resolve().parent.parent.parent / "admin"


def create_fastapi_app(
    container: CivicPulseContainer | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    app = FastAPI(
        title="CivicPulse Grievance Management API",
        version="1.0.0",
        description="Agentic citizen grievance intake, tracking, department routing, and admin dashboard API.",
    )
    app.state.container = container or build_container(settings)
    app.include_router(complaints_router)

    @app.get("/health", tags=["Health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    if ADMIN_DIR.is_dir():
        app.mount("/admin/static", StaticFiles(directory=str(ADMIN_DIR)), name="admin-static")

        @app.get("/admin", include_in_schema=False)
        async def admin_index() -> FileResponse:
            return FileResponse(ADMIN_DIR / "index.html")

        @app.get("/", include_in_schema=False)
        async def root_redirect() -> RedirectResponse:
            return RedirectResponse(url="/admin")

    return app
