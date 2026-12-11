"""FastAPI application entrypoint: `uvicorn app.main:app`."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routers import (admin, assistant_reports, auth, cameras, cases, detectors, evidence, experimental_x3d,
                         fight, investigation, verification)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Police Investigation Platform API", version="1.0.0",
                  docs_url=None if s.is_production else "/api/docs",
                  openapi_url=None if s.is_production else "/api/openapi.json", redoc_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        # Never leak stack traces or internal paths to clients.
        import logging
        logging.getLogger("app").exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    from app.services.jobs import DuplicateJob

    @app.exception_handler(DuplicateJob)
    async def duplicate_job(request: Request, exc: DuplicateJob):
        # roadmap Phase 3: the unique index stopped a second identical job; nothing from this request was saved
        return JSONResponse({"detail": "Already queued or running", "job_id": str(exc.existing_id) if exc.existing_id else None},
                            status_code=409)

    for r in (auth, cases, evidence, investigation, cameras, assistant_reports, admin, experimental_x3d, fight, detectors, verification):
        app.include_router(r.router)

    @app.get("/api/health")
    def health():
        """Unauthenticated: up, database reachable, schema matches the code (503 otherwise). No version details."""
        from app import version
        from app.db import get_engine
        from sqlalchemy.orm import Session
        with Session(get_engine()) as db:
            ok = version.schema_status(db)["schema_current"]
        return JSONResponse({"status": "ok" if ok else "schema_out_of_date"}, status_code=200 if ok else 503)

    from fastapi import Depends

    from app.security.deps import AuthContext, require_password_current

    @app.get("/api/version")
    def version_info(auth: AuthContext = Depends(require_password_current)):
        """Signed-in users: the code this API process runs, when it started, and the database schema revision."""
        from app import version
        from app.db import get_engine
        from sqlalchemy.orm import Session
        with Session(get_engine()) as db:
            return version.info(db)

    return app


app = create_app()
