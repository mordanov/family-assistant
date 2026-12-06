from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.api.v1 import admin, member, probe
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, request_context_middleware
from app.infrastructure.db import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    db = Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await db.dispose()

    app = FastAPI(title="Miveralta Assistant API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.middleware("http")(request_context_middleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(member.router)
    app.include_router(admin.router)
    if settings.probe_enabled:
        app.include_router(probe.router)
    return app
