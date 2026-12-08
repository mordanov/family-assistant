import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.domains.capture import attachment_models as _attachment_models  # noqa: F401
from app.domains.capture import models as _capture_models  # noqa: F401
from app.domains.google import models as _google_models  # noqa: F401
from app.domains.ideas import models as _idea_models  # noqa: F401
from app.domains.identity import models as _identity_models  # noqa: F401
from app.domains.jobs import models as _jobs_models  # noqa: F401
from app.domains.knowledge import models as _knowledge_models  # noqa: F401
from app.domains.movies import models as _movie_models  # noqa: F401
from app.domains.notifications import models as _notification_models  # noqa: F401
from app.domains.privacy import models as _privacy_models  # noqa: F401
from app.domains.probe import models as _probe_models  # noqa: F401
from app.domains.recipes import models as _recipe_models  # noqa: F401
from app.domains.shopping import models as _shopping_models  # noqa: F401
from app.domains.tasks import models as _task_models  # noqa: F401
from app.domains.trips import models as _trip_models  # noqa: F401
from app.infrastructure.db import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    return config.attributes.get("database_url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
