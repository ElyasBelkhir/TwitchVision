"""
TwitchVision FastAPI Application Entry Point.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.db import init_db
from api.routers import auth, billing, clips, jobs, vods, watchlist
from core.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="TwitchVision SaaS API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.FRONTEND_URL, "http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(vods.router)
    app.include_router(jobs.router)
    app.include_router(clips.router)
    app.include_router(billing.router)
    app.include_router(watchlist.router)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        origin = request.headers.get("origin")
        headers = {}
        if origin and origin in (settings.FRONTEND_URL, "http://localhost:3000"):
            headers["Access-Control-Allow-Origin"] = origin
            headers["Access-Control-Allow-Credentials"] = "true"
        return JSONResponse(
            status_code=500,
            content={"detail": f"Internal server error: {exc}"},
            headers=headers,
        )

    @app.get("/health")
    async def health():
        from sqlalchemy import text

        from api.db import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
        return {"status": "ok", "service": "twitchvision-api", "database": "connected"}

    return app


app = create_app()
