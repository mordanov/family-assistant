import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import admin_web, health
from app.api.v1 import admin, google, member, movies, notifications, probe
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, request_context_middleware
from app.core.ratelimit import RateLimiter
from app.domains.capture.attachments import UploadLimitMiddleware
from app.domains.identity.bootstrap import ensure_admin
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.startup")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    db = Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            async with db.sessionmaker() as session:
                await ensure_admin(session, settings)
        except Exception:
            # Keep serving; /health/ready reports the database, and the next start retries.
            logger.exception("administrator bootstrap failed")
        yield
        await db.dispose()

    app = FastAPI(title="Miveralta Assistant API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.rate_limiter = RateLimiter()
    app.add_middleware(UploadLimitMiddleware, max_bytes=settings.attachment_max_bytes)
    app.middleware("http")(request_context_middleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(member.router)
    app.include_router(google.router)
    app.include_router(movies.router)
    app.include_router(notifications.router)
    app.include_router(admin.router)
    if settings.probe_enabled:
        app.include_router(probe.router)
    if settings.admin_static_dir is not None:
        app.include_router(admin_web.router(settings.admin_static_dir))
    return app
