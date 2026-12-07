from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import admin, chat, files, health, me, reports, templates


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="InsightForge — Governed AI Analyst & Branded Report Generator API",
    )

    # Strict CORS limited to configured frontend origin(s)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Demo-User"],
    )

    app.include_router(health.router)
    app.include_router(me.router)
    app.include_router(chat.router)
    app.include_router(files.router)
    app.include_router(templates.router)
    app.include_router(reports.router)
    app.include_router(admin.router)

    return app


app = create_app()
